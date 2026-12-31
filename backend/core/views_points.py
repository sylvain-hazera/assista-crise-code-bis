# Points opérationnels, matériel, logements, fiches intervenant et matériel.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404 as drf_get_object_or_404
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.db import transaction
from django.db.models import Q, F
from django.contrib.gis.db.models.functions import Distance
from rest_framework.pagination import PageNumberPagination
from django.utils import timezone
from django.utils.dateparse import parse_datetime
import datetime
from . import catalogue_commun, role_crise
from .catalogue_commun import CatalogueCommunMixin
import secrets
from .audit import audit_log
from .visibilite_offres import offres_visibles
from .perimetre_admin import admin_sans_filtre, institution_regardee
from .permissions import (
    administre,
    est_administrateur_reel,
    institution_agit_sur,
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
    effective_role_or_none,
    mask_email,
    mask_phone,
    nom_affichable,
    est_son_propre_compte,
    pseudonyme,
    send_mail_env_aware,
    _peut_gerer_stock_point,
)
from .geo_lookup import commune_code_from_point
from .zone_scoping import SECTEUR_CHAMP_PAR_NIVEAU, _institution_commune_or_400, viewer_perimetre
from .views_socle import (
    logger,
    TagLikeViewSetMixin,
    EnvironmentScopedViewSetMixin,
    _peut_voir_intervenant,
    _institution_est_publique,
)
from .views_filtres import OfferSearchFilter
from .affectation_dossiers import (
    resolve_or_invite_benevole,
    send_point_volunteer_confirmation_email,
    send_benevole_validation_result_email,
    affecter_competences_aux_crises,
)
from .views_equipes_outils import (
    _creer_equipe_pour_point,
    _notify_new_team_member,
    _rattacher_equipe_a_crise,
    _exiger_equipe_admise,
    _assurer_implication_impliquee,
)
from .views_implications import _notifier_demande_validation_implication
from .models import (
    Environment,
    UserRole,
    Institution,
    AffectationRoleOperationnel,
    ContactInstitution,
    PointType,
    PointOperationnel,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    User,
    Crisis,
    Offer,
    DisponibilitePointEquipe,
    MaterielPoint,
    MaterielCatalogue,
    ContributionMateriel,
    NiveauStock,
    RegistrePresence,
    AffectationLogementIntervenant,
    SuiviMaterielEvenement,
    AffectationPointBenevole,
    StatutAffectation,
    Notification,
    AuditLog,
    Status,
    Commune,
)
from .serializers import (
    validate_crisis_open,
    PointTypeSerializer,
    PointOperationnelSerializer,
    PointOperationnelPublicSerializer,
    DisponibilitePointEquipeSerializer,
    MaterielPointSerializer,
    MaterielCatalogueSerializer,
    ContributionMaterielSerializer,
    SuiviMaterielEvenementSerializer,
    AffectationPointBenevoleSerializer,
)
from django.shortcuts import get_object_or_404


def _declarer_institution_acteur_via_point(crise, institution, point, request):
    """Crée l'ImplicationInstitution (ACTEUR) si nécessaire quand une institution devient
    responsable d'un point sur une crise — factorisé entre PointOperationnelViewSet.
    perform_create et perform_update (avant ce correctif, seule la création de point déclarait
    l'implication ; une équipe créée à la volée lors de l'ÉDITION d'un point déjà existant, ex:
    depuis le wizard de démarrage de crise, ne déclarait jamais son institution comme actrice).
    Statut aligné sur la même règle que la déclaration manuelle (ImplicationInstitutionViewSet) :
    auto-validée pour une institution publique, en attente de validation par un régulateur
    AUT_LOCALE sinon (voir _institution_est_publique)."""
    if not (crise and institution):
        return
    # Une collectivité sans rapport de territoire avec la crise n'en devient pas pilote en y
    # posant un point (22/12/2026) : elle vient en renfort, à valider par les communes.
    d_office = _institution_est_publique(institution) and not role_crise.loin_de_la_crise(crise, institution)
    implication, created = ImplicationInstitution.objects.get_or_create(
        crise=crise,
        institution=institution,
        type_implication=TypeImplication.ACTEUR,
        defaults={
            "utilisateur": request.user, "actif": True, "environment": point.environment,
            "statut": StatutImplication.VALIDEE if d_office else StatutImplication.EN_ATTENTE,
            "renfort": _institution_est_publique(institution) and not d_office,
        },
    )
    if created:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=crise,
            commentaire=f"{institution.nom} déclarée acteur sur la crise {crise.name} (gestion de {point.nom})",
        )
        if implication.statut == StatutImplication.EN_ATTENTE and implication.renfort:
            try:
                _notifier_demande_validation_implication(request, implication)
            except Exception:
                logger.exception("Demande de validation non notifiée (implication %s).", implication.id)

class PointTypeViewSet(
    viewsets.ModelViewSet
):

    queryset = (
        PointType.objects.all()
    )

    serializer_class = (
        PointTypeSerializer
    )
    # Référentiel de la plateforme : tout compte connecté pouvait l'écrire (22/12/2026).
    permission_classes = [IsAdministrateurReelOuLecture]

    def perform_destroy(self, instance):
        # PointOperationnel.type est en PROTECT : supprimer un type encore utilisé lève
        # ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb = instance.points.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.libelle} » : "
                f"{nb} point(s) opérationnel(s) l'utilisent encore."
            )
        instance.delete()

class PointOperationnelViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    # PointOperationnelSerializer déréférence type/equipe/crise/responsable (FK), le leader de
    # chaque équipe de gestion (via responsables_effectifs()), et 4 M2M (responsables,
    # competences_requises, equipes_gestion, equipes_ravitaillement) — sans ces select_related/
    # prefetch_related, ~16 requêtes SQL par point (198 requêtes mesurées pour 12 points DEMO).
    queryset = (
        PointOperationnel.objects.select_related('type', 'equipe', 'equipe__leader', 'crise', 'responsable')
        .prefetch_related(
            'responsables', 'competences_requises',
            'equipes_gestion', 'equipes_gestion__leader',
            'equipes_ravitaillement',
        )
        # Même idée que annotate_distance_from_crisis (Offer), mais la FK s'appelle `crise`
        # ici, pas `crisis` -- distance_from_crisis_km ("Logement intervenants", 24/09) en a
        # besoin pour afficher la distance d'un centre à sa crise, comme pour une offre.
        .annotate(distance_from_crisis=Distance('location', F('crise__location')))
    )

    serializer_class = (
        PointOperationnelSerializer
    )

    # crise__isnull=true : liste des centres "prévus" (créés hors contexte crise, cf. les
    # Plans) — CentresComponent, 3e mode de la liste.
    filterset_fields = {"crise": ["exact", "isnull"]}

    def get_queryset(self):
        """`?mine=true` restreint aux points dont l'utilisateur est responsable, leader ou
        membre de l'équipe — alimente la page "Mes centres" (accès direct, toutes crises
        confondues, sans repasser par la fiche de chaque crise) : reste une vue personnelle,
        jamais réduite par zone (comme TeamViewSet.get_queryset avec `retrieve`)."""
        qs = super().get_queryset()
        if self.request.query_params.get("mine") == "true":
            user = self.request.user
            # Les responsables supplémentaires (roulement jour/nuit) et les équipes de gestion
            # en plus de l'équipe principale tiennent le point eux aussi : sans eux, un
            # coordinateur ajouté en responsable ne retrouvait pas le point dans « Mes centres ».
            return qs.filter(
                Q(responsable=user) | Q(equipe__leader=user) | Q(equipe__members=user)
                | Q(responsables=user) | Q(equipes_gestion__leader=user) | Q(equipes_gestion__members=user)
            ).distinct()
        if self.action == 'list':
            qs = self._filter_points_to_viewer_zone(qs)
        return qs

    def _filter_points_to_viewer_zone(self, qs):
        """PointOperationnel n'a pas de code commune/EPCI/département/région dénormalisé
        (contrairement à Request/Offer/Information) : combine un filtre direct sur les points
        rattachés à une équipe elle-même rattachée à une institution
        (`Q(equipe__institution__{champ}=code)`, comme DossierViewSet.vue_mairie) et, pour les
        points sans équipe ou dont l'équipe n'a pas d'institution, un géocodage inverse point
        par point (`commune_code_from_point`, même mécanisme que vue_mairie) résolu au niveau
        de secteur de chaque zone de l'appelant via le référentiel Commune.

        Le périmètre est `viewer_perimetre` et non la seule zone propre (21/11/2026) : une
        association agréée n'a pas de commune à elle, et `viewer_zone_code` la laissait sans
        aucun point — « Tous les centres » et « Logement intervenants » vides, y compris sur la
        commune qui venait de l'accepter. Elle voit désormais les points des communes qui l'ont
        acceptée, et toujours ceux de ses propres équipes (son point de regroupement des moyens
        n'est rattaché à aucune commune par son équipe)."""
        if admin_sans_filtre(self.request, self):
            return qs
        zones = viewer_perimetre(self.request)
        institution = institution_regardee(self.request)
        propres = Q(equipe__institution=institution) if institution is not None else Q(pk__in=[])
        if not zones:
            return qs.filter(propres)
        if any(niveau == "national" for niveau, _code in zones):
            return qs
        direct = Q(pk__in=[])
        for niveau, code in zones:
            direct |= Q(**{f"equipe__institution__{SECTEUR_CHAMP_PAR_NIVEAU[niveau]}": code})
        sans_institution = qs.filter(
            Q(equipe__isnull=True) | Q(equipe__institution__isnull=True),
            location__isnull=False,
        )
        matching_ids = []
        for point in sans_institution:
            point_commune_code = commune_code_from_point(point.location)
            if not point_commune_code:
                continue
            commune = None
            for niveau, code in zones:
                if niveau == "commune":
                    point_code = point_commune_code
                else:
                    if commune is None:
                        commune = Commune.objects.filter(code=point_commune_code).first() or False
                    point_code = getattr(commune, SECTEUR_CHAMP_PAR_NIVEAU[niveau], None) if commune else None
                if point_code == code:
                    matching_ids.append(point.id)
                    break
        return qs.filter(direct | propres | Q(id__in=matching_ids))

    def get_permissions(self):
        # Avant ce correctif, seul `create` était restreint : n'importe quel compte connecté
        # pouvait modifier ou supprimer le point opérationnel d'une institution tierce.
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsInstitutionalActor()]
        # `centres_accueil` doit rester accessible aux visiteurs anonymes : c'est ce qui
        # alimente le choix de centre du formulaire public "je suis en sécurité". Le
        # `permission_classes=[AllowAny]` posé sur l'action elle-même (plus bas) ne suffit pas
        # à lui seul : cette méthode le remplace entièrement pour toute cette vue, il faut
        # explicitement la laisser passer ici aussi.
        if self.action in ("centres_accueil", "carte_publique"):
            return [AllowAny()]
        if self.action == "vue_mairie":
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Points opérationnels situés dans la commune de l'institution de l'utilisateur
        appelant — même patron que OfferViewSet.vue_mairie (PointOperationnel n'a pas de
        commune_code stocké, reverse-géocodage de `location`). Les points sans localisation
        sont exclus ici, sans que ça affecte leur existence par ailleurs."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code

        queryset = self.get_queryset().filter(location__isnull=False)
        matching_ids = [
            p.id for p in queryset
            if commune_code_from_point(p.location) == commune_code
        ]
        points = self.get_queryset().filter(id__in=matching_ids)
        return Response(self.get_serializer(points, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[AllowAny])
    def carte_publique(self, request):
        """Centres visibles sans authentification sur la carte ET dans le récapitulatif de la
        page d'accueil : centres d'accueil (HEBERGEMENT) et postes de secours (SECOURS) encore
        ouverts, toutes crises confondues — contrairement à centres_accueil (scopé à une seule
        crise pour le formulaire "je suis en sécurité"), cette liste alimente une vue globale,
        sans crise présélectionnée.

        « Ouvert » = actif, RATTACHÉ à une crise non terminée (Crisis.end_date, même règle que
        CrisisSerializer.is_open) et dont la date de fermeture éventuellement saisie n'est pas
        déjà passée. Un habitant ne doit jamais être envoyé vers un centre fermé : c'est la
        seule information de cette page sur laquelle il se déplace physiquement."""
        # Un centre SANS crise est un centre préparé, pas un centre ouvert : la collectivité
        # l'a créé à froid dans son travail de préparation (voir l'onglet « Centres prévus »
        # de la page Centres, et le choix de rattachement de PointModalComponent) et le
        # rattachera à une crise le jour où elle l'ouvrira. L'annoncer ici enverrait un
        # habitant vers une salle que personne n'a ouverte, ce qui est pire que de l'envoyer
        # vers un centre fermé — il n'y trouverait même pas une porte close et une affiche.
        # `PointOperationnel.crise` est en CASCADE, donc un point sans crise n'est jamais le
        # résidu d'une crise supprimée : l'absence de crise signifie bien « préparé ».
        queryset = PointOperationnel.objects.filter(
            Q(date_fermeture__isnull=True) | Q(date_fermeture__gt=timezone.now()),
            crise__isnull=False, crise__end_date__isnull=True,
            actif=True, type__code__in=["HEBERGEMENT", "SECOURS"],
            environment=get_active_environment(request),
        ).select_related("type", "crise")
        return Response(PointOperationnelPublicSerializer(queryset, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[AllowAny])
    def centres_accueil(self, request):
        """Liste publique, à champs restreints, des centres d'accueil actifs (PointType
        HEBERGEMENT) d'une crise — alimente le formulaire public "je suis en sécurité"
        (`?crise=<id>`, requis) : choix d'un centre, ou suggestions de centres disponibles."""
        crisis_id = request.query_params.get("crise")
        if not crisis_id:
            return Response({"error": "Le paramètre crise est requis."}, status=status.HTTP_400_BAD_REQUEST)
        queryset = PointOperationnel.objects.filter(
            crise_id=crisis_id, actif=True, type__code="HEBERGEMENT",
            environment=get_active_environment(request),
        ).select_related("type")
        return Response(PointOperationnelPublicSerializer(queryset, many=True).data)

    def _valider_responsable(self, serializer):
        """Le responsable (champ singulier) et les responsables (M2M) d'un point doivent être
        membres de l'institution responsable de l'équipe du point, ou de son institution
        déléguée — sauf pour un administrateur, qui peut désigner n'importe qui. Un point sans
        équipe (donc sans institution déterminable) n'est pas contraint : rien à valider
        contre. Avant ce correctif, ces deux champs acceptaient n'importe quel utilisateur de
        la plateforme, sans lien avec l'institution du point."""
        if administre(self.request, serializer.instance or serializer.validated_data.get('equipe')):
            return

        equipe = serializer.validated_data.get(
            'equipe', serializer.instance.equipe if serializer.instance else None
        )
        if not equipe or not equipe.institution_id:
            return

        allowed_institution_ids = {equipe.institution_id}
        if equipe.institution_delegataire_id:
            allowed_institution_ids.add(equipe.institution_delegataire_id)

        candidats_ids = set()
        if 'responsable' in serializer.validated_data:
            responsable = serializer.validated_data['responsable']
            if responsable:
                candidats_ids.add(responsable.id)
        if 'responsables' in serializer.validated_data:
            candidats_ids.update(u.id for u in serializer.validated_data['responsables'])

        if not candidats_ids:
            return

        membres_autorises_ids = set(
            ContactInstitution.objects.filter(
                institution_id__in=allowed_institution_ids, actif=True,
            ).values_list('utilisateur_id', flat=True)
        )
        if not candidats_ids.issubset(membres_autorises_ids):
            raise ValidationError({
                "responsable": "Le responsable d'un point doit être membre de l'institution "
                "responsable de ce point ou de son institution déléguée."
            })

    def _peut_modifier_point(self, point) -> bool:
        """Qui modifie ou supprime un point (15/12/2026) : n'importe quel compte institutionnel
        le pouvait, y compris une association étrangère à la crise. Désormais : qui le gère
        (responsable, équipe, institution qui le tient), ou la collectivité qui pilote sa crise."""
        from . import role_crise
        from .pilotage_centres import institutions_du_point
        if _peut_gerer_stock_point(self.request, point):
            return True
        if set(institutions_du_point(point)) & set(role_crise.institutions_de(self.request)):
            return True
        return bool(point.crise_id) and role_crise.est_gestionnaire(self.request, point.crise)

    def _peut_voir_point(self, point) -> bool:
        """Le détail opérationnel d'un point (équipe, stocks, vue opérationnelle) : ceux qui le
        gèrent, et les membres de sa crise."""
        from . import role_crise
        if self._peut_modifier_point(point):
            return True
        return bool(point.crise_id) and role_crise.est_membre(self.request, point.crise)

    def _exiger_vue(self, point):
        if not self._peut_voir_point(point):
            raise PermissionDenied("Le détail de ce point est réservé aux acteurs acceptés sur sa crise.")

    def perform_destroy(self, instance):
        if not self._peut_modifier_point(instance):
            raise PermissionDenied("Seuls ceux qui tiennent ce point, ou la collectivité qui pilote la crise, peuvent le supprimer.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="PointOperationnel",
                  objet_id=instance.id, crise=instance.crise,
                  commentaire=f"Suppression point opérationnel : {instance.nom}")
        instance.delete()

    def perform_update(self, serializer):
        if not self._peut_modifier_point(serializer.instance):
            raise PermissionDenied("Seuls ceux qui tiennent ce point, ou la collectivité qui pilote la crise, peuvent le modifier.")
        self._valider_responsable(serializer)
        avant, valeurs = serializer.instance, serializer.validated_data
        equipe, crise = valeurs.get('equipe', avant.equipe), valeurs.get('crise', avant.crise)
        if (equipe, crise) != (avant.equipe, avant.crise):
            _exiger_equipe_admise(equipe, crise)
        point = serializer.save()
        from . import stocks_points
        stocks_points.adopter_le_lieu(point, point.environment)
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="PointOperationnel",
            objet_id=point.id,
            crise=point.crise,
            commentaire=f"Modification point opérationnel : {point.nom}",
        )

        # Même mécanisme qu'à la création (voir perform_create) : un point déjà existant mais
        # encore sans équipe pouvait jusqu'ici seulement se voir assigner une équipe EXISTANTE
        # (select "Équipe responsable") — créer une équipe à la volée n'était possible qu'au
        # moment de la création du point, obligeant sinon un aller-retour par l'écran équipes
        # (ex: wizard de démarrage de crise, qui crée d'abord le point puis y attache une
        # équipe à l'étape suivante). Ignoré si le point a déjà une équipe : remplacer
        # l'équipe en place n'est pas le rôle de ce paramètre (utiliser le select existant).
        nouvelle_equipe_nom = (self.request.data.get('nouvelle_equipe_nom') or '').strip()
        if nouvelle_equipe_nom and not point.equipe_id:
            institution = self._resolve_institution_for_new_team()
            # Avant ce correctif, seule la création de point déclarait l'institution comme
            # actrice de la crise (voir perform_create) — une équipe créée à la volée ici
            # (édition) ne le faisait jamais, laissant le point "cadré" mais l'institution non
            # déclarée sur la crise malgré tout.
            _declarer_institution_acteur_via_point(point.crise, institution, point, self.request)
            _creer_equipe_pour_point(point, nouvelle_equipe_nom, institution, self.request)

        # Même correctif qu'en création (voir perform_create) : couvre aussi le cas d'une
        # crise ou d'une équipe ajoutée/changée après coup sur un point déjà existant.
        if point.crise_id and point.equipe_id:
            _rattacher_equipe_a_crise(point.equipe, point.crise, exiger=False)
            # Voir TeamViewSet.assigner_crise : sans AffectationCompetence sur CETTE crise,
            # l'équipe du point ne reçoit aucune suggestion automatique.
            affecter_competences_aux_crises(point.equipe, self.request)
            _assurer_implication_impliquee(self.request, point.equipe.institution_id, point.crise)

    def _resolve_institution_for_new_team(self):
        """Institution à rattacher à une équipe créée à la volée (voir perform_create/
        perform_update) : celle explicitement choisie dans le payload si l'appelant y a accès,
        sinon celle de son propre rattachement actif — jamais d'erreur si aucune des deux
        n'est disponible, l'équipe reste alors sans institution plutôt que de bloquer."""
        institution = None
        institution_id = self.request.data.get('institution')
        if institution_id:
            candidate = Institution.objects.filter(pk=institution_id).first()
            is_own = candidate and ContactInstitution.objects.filter(
                utilisateur=self.request.user, institution=candidate, actif=True
            ).exists()
            if candidate and (is_own or get_effective_role(self.request) == UserRole.ADMINISTRATOR):
                institution = candidate

        if institution is None:
            contact = ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None

        return institution

    def perform_create(self, serializer):
        _exiger_equipe_admise(serializer.validated_data.get('equipe'), serializer.validated_data.get('crise'))
        # Devenir responsable d'un point sur une crise vaut déclaration "acteur" pour
        # l'institution — pas besoin de le déclarer une seconde fois. `institution` n'est pas un
        # champ de PointOperationnel : c'est un choix fait dans le formulaire de création, lu
        # directement depuis le payload. Si l'utilisateur n'a pas le droit de déclarer pour cette
        # institution (pas contact, pas admin), on retombe sur l'ancienne heuristique (son propre
        # rattachement) plutôt que d'échouer silencieusement. Résolue même sans crise : sert
        # aussi à rattacher la nouvelle équipe créée avec le point (voir plus bas), qui n'exige
        # pas de crise.
        nouvelle_equipe_nom = (self.request.data.get('nouvelle_equipe_nom') or '').strip()
        crise = serializer.validated_data.get('crise')
        institution = None
        if crise or nouvelle_equipe_nom:
            institution = self._resolve_institution_for_new_team()

        # Une institution privée (association, entreprise, AASC) ne peut pas obtenir un mandat
        # d'acteur opérationnel par ce simple raccourci — sans quoi la validation par un
        # régulateur AUT_LOCALE (ImplicationInstitutionViewSet.valider) serait entièrement
        # contournable en créant directement un point plutôt qu'en déclarant "acteur". Vérifié
        # AVANT la création du point, pas après : le mandat doit précéder l'action, pas la
        # suivre. Une institution publique, ou déjà mandatée (implication ACTEUR VALIDEE
        # existante), n'est pas concernée.
        if crise and institution and not _institution_est_publique(institution):
            deja_mandatee = ImplicationInstitution.objects.filter(
                crise=crise, institution=institution, type_implication=TypeImplication.ACTEUR,
                statut=StatutImplication.VALIDEE, actif=True,
            ).exists()
            if not deja_mandatee:
                raise PermissionDenied(
                    "Votre institution doit être mandatée par un régulateur de cette crise "
                    "(déclaration \"acteur opérationnel\" validée, onglet Institutions de la "
                    "crise) avant de pouvoir créer un point opérationnel dessus."
                )

        point = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        # Installé dans un lieu de la commune qui tient déjà un stock : il devient le sien.
        from . import stocks_points
        stocks_points.adopter_le_lieu(point, point.environment)
        # Un centre d'accueil ouvre : la liste des interlocuteurs à prévenir à ce moment-là est
        # préparée (jamais envoyée d'office). Ne doit pas empêcher d'ouvrir le centre.
        try:
            if point.crise_id and point.type_id and point.type.code == "HEBERGEMENT":
                from .alertes_pcs import preparer_checklist_centre
                from .perimetre_admin import institution_regardee
                preparer_checklist_centre(point, institution_regardee(self.request))
        except Exception:  # noqa: BLE001
            logger.exception("Prévenance à l'ouverture du centre %s non préparée.", point.id)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="PointOperationnel",
            objet_id=point.id,
            crise=point.crise,
            commentaire=f"Création point opérationnel : {point.nom}",
        )

        # `institution`/`nouvelle_equipe_nom` déjà résolus plus haut, avant la création du
        # point, pour le contrôle de mandat ci-dessus.
        _declarer_institution_acteur_via_point(point.crise, institution, point, self.request)

        # Créer une équipe en même temps que le point, plutôt que d'obliger à en créer une
        # séparément avant de pouvoir en assigner une — seulement si aucune équipe n'a déjà
        # été choisie dans le formulaire (mutuellement exclusifs côté frontend). Même mécanisme
        # réutilisé depuis perform_update pour un point déjà existant. Indépendant du bloc
        # ci-dessus : un point sans crise (nouvelle_equipe_nom seul) doit pouvoir créer son
        # équipe malgré tout.
        if nouvelle_equipe_nom and not point.equipe_id:
            _creer_equipe_pour_point(point, nouvelle_equipe_nom, institution, self.request)

        # Doublon structurel relevé en audit : PointOperationnel.crise n'était jamais recoupé
        # avec equipe.assigned_crises — un point pouvait être lié à une crise à laquelle son
        # équipe titulaire n'était jamais formellement assignée. Couvre les deux cas : équipe
        # créée à la volée juste au-dessus, ou équipe existante choisie directement au payload.
        if point.crise_id and point.equipe_id:
            _rattacher_equipe_a_crise(point.equipe, point.crise, exiger=False)
            # Voir TeamViewSet.assigner_crise : sans AffectationCompetence sur CETTE crise,
            # l'équipe du point ne reçoit aucune suggestion automatique.
            affecter_competences_aux_crises(point.equipe, self.request)
            _assurer_implication_impliquee(self.request, point.equipe.institution_id, point.crise)

    HEURES_PAR_CRENEAU = 6  # MATIN/MIDI/SOIR/NUIT ≈ 4 créneaux de 6h sur 24h — approximation
    # affichée telle quelle (voir décision : affichage seul, pas de blocage automatique).

    @action(detail=True, methods=["get"])
    def equipe(self, request, pk=None):
        """Membres de l'équipe responsable de ce point + leurs disponibilités déclarées sur
        ce point précis, en un seul appel (évite un aller-retour Team + Dispo séparé côté
        frontend). Inclut aussi les affectations de bénévoles individuels recrutés depuis une
        offre d'aide (avec leur statut de confirmation) et le temps cumulé par membre sur CE
        point (nombre de créneaux déclarés × durée conventionnelle d'un créneau)."""
        point = self.get_object()
        self._exiger_vue(point)
        disponibilites = DisponibilitePointEquipe.objects.filter(point=point).select_related("membre", "affectation")
        affectations = point.affectations_benevoles.select_related("benevole", "offer", "point_transit")

        temps_par_membre = {}
        for d in disponibilites:
            temps_par_membre[str(d.membre_id)] = temps_par_membre.get(str(d.membre_id), 0) + self.HEURES_PAR_CRENEAU

        membres = point.equipe.members.all() if point.equipe else []

        return Response({
            "membres": [
                {
                    "id": str(m.id),
                    "nom": nom_affichable(m, request) or m.email,
                    "email": m.email,
                    "temps_total_heures": temps_par_membre.get(str(m.id), 0),
                }
                for m in membres
            ],
            "disponibilites": DisponibilitePointEquipeSerializer(disponibilites, many=True, context={'request': request}).data,
            "affectations": AffectationPointBenevoleSerializer(affectations, many=True, context={'request': request}).data,
        })

    @action(detail=True, methods=["post"], url_path="inviter-benevole")
    def inviter_benevole(self, request, pk=None):
        """Recrute un ou plusieurs bénévoles sur ce point depuis des offres d'aide (affectation
        groupée depuis le tableau de recrutement), et leur envoie à chacun un email de
        confirmation de disponibilité (lien oui/non). Nécessite que le point ait déjà une
        équipe assignée (chaque bénévole y est ajouté, condition déjà posée par
        DisponibilitePointEquipeSerializer.validate pour créer ses créneaux). Les créneaux sont
        propres à chaque bénévole (`affectations`, une entrée par offre avec ses propres
        créneaux) — avant ce correctif, une seule grille de créneaux, commune à tout le lot,
        était appliquée identiquement à tous les bénévoles sélectionnés, sans tenir compte de
        leurs disponibilités individuelles réelles. Le point de transit reste commun au lot
        (décidé une fois par le régulateur). Un échec individuel (ex: offre introuvable)
        n'annule pas les autres."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not est_administrateur_reel(request):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut recruter un bénévole."
            )

        validate_crisis_open(point.crise, field_name="crise")

        if not point.equipe:
            return Response(
                {"error": "Ce point doit d'abord avoir une équipe assignée pour pouvoir y recruter un bénévole."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        affectations_payload = request.data.get("affectations") or []
        if not affectations_payload:
            return Response({"error": "affectations est requis (au moins une entrée)."}, status=status.HTTP_400_BAD_REQUEST)

        point_transit = None
        point_transit_id = request.data.get("point_transit_id")
        if point_transit_id:
            point_transit = get_object_or_404(PointOperationnel, pk=point_transit_id, crise=point.crise)

        offer_ids = [entry.get("offer_id") for entry in affectations_payload]
        # Les offres de la zone du point seulement (23/12/2026) : un identifiant d'offre réelle
        # ne s'affecte pas à un point de formation, ni l'inverse.
        offers_by_id = {str(o.id): o for o in Offer.objects.filter(pk__in=offer_ids, environment=point.environment)}

        created = []
        errors = []

        for entry in affectations_payload:
            offer_id = entry.get("offer_id")
            offer = offers_by_id.get(str(offer_id))
            if not offer:
                errors.append({"offer_id": offer_id, "error": "Offre introuvable."})
                continue

            creneaux = entry.get("creneaux") or []
            date_attendue = parse_datetime(entry.get("date_attendue") or "")
            if not date_attendue:
                errors.append({"offer_id": offer_id, "error": "date_attendue est requis et doit être une date/heure valide (ISO 8601)."})
                continue
            if timezone.is_naive(date_attendue):
                date_attendue = timezone.make_aware(date_attendue)

            benevole, _created = resolve_or_invite_benevole(offer, request)
            if not benevole:
                errors.append({"offer_id": offer_id, "error": "Impossible de déterminer les coordonnées du bénévole depuis cette offre."})
                continue

            # Jusqu'ici ce recrutement ajoutait bien le bénévole aux membres de l'équipe, mais
            # sans jamais le prévenir ni lui donner de moyen de se connecter (compte créé par
            # resolve_or_invite_benevole avec un mot de passe inutilisable) -- il ne pouvait
            # donc ni suivre sa "vue équipe", ni accéder au salon Matrix de l'équipe (voir
            # SalonMatrixEquipe), ni activer le suivi de position. Envoyé seulement s'il n'était
            # pas déjà membre (jamais de notification redondante à chaque nouveau recrutement
            # sur un autre point de la même équipe).
            deja_membre = point.equipe.members.filter(id=benevole.id).exists()
            point.equipe.members.add(benevole)
            if not deja_membre:
                _notify_new_team_member(point.equipe, benevole, request)

            affectation = AffectationPointBenevole.objects.create(
                point=point,
                benevole=benevole,
                offer=offer,
                date_attendue=date_attendue,
                point_transit=point_transit,
                token_confirmation=secrets.token_urlsafe(32),
                affecte_par=request.user,
                environment=point.environment,
            )

            for creneau in creneaux:
                DisponibilitePointEquipe.objects.get_or_create(
                    point=point, membre=benevole, date=creneau.get("date"), creneau=creneau.get("creneau"),
                    defaults={"affectation": affectation, "environment": point.environment},
                )

            send_point_volunteer_confirmation_email(request, affectation)

            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="AffectationPointBenevole",
                objet_id=affectation.id,
                crise=point.crise,
                commentaire=f"{benevole.email} invité(e) sur le point {point.nom}",
            )

            created.append(affectation)

        if not created:
            return Response({"created": [], "errors": errors}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {"created": AffectationPointBenevoleSerializer(created, many=True, context={'request': request}).data, "errors": errors},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="valider-benevole")
    def valider_benevole(self, request, pk=None):
        """Arbitrage du régulateur sur un créneau bénévole préalablement accepté par ce dernier
        (statut EN_VALIDATION, voir ConfirmerAffectationBenevoleView) — étape intermédiaire
        ajoutée entre la réponse « oui » du bénévole et son engagement définitif, pour laisser
        le régulateur valider ou finalement écarter le créneau avant confirmation (retour
        terrain — jusqu'ici la réponse du bénévole valait confirmation immédiate)."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not est_administrateur_reel(request):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut valider un créneau bénévole."
            )

        decision = request.data.get("decision")
        if decision not in ("confirmer", "refuser"):
            return Response({"error": "decision doit être 'confirmer' ou 'refuser'."}, status=status.HTTP_400_BAD_REQUEST)

        affectation_id = request.data.get("affectation_id")
        affectation = get_object_or_404(AffectationPointBenevole, pk=affectation_id, point=point)
        if affectation.statut != StatutAffectation.EN_VALIDATION:
            return Response(
                {"error": "Ce créneau n'est pas en attente de validation."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        affectation.statut = StatutAffectation.CONFIRME if decision == "confirmer" else StatutAffectation.DECLINE
        affectation.save()

        if decision == "refuser":
            # Même traitement qu'un "non" du bénévole (voir ConfirmerAffectationBenevoleView) :
            # les créneaux liés à une affectation écartée n'ont plus lieu d'être.
            affectation.creneaux.all().delete()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="AffectationPointBenevole",
            objet_id=affectation.id,
            crise=point.crise,
            commentaire=(
                f"Créneau de {affectation.benevole.email} "
                f"{'validé' if decision == 'confirmer' else 'écarté'} par {request.user.email}"
            ),
        )

        send_benevole_validation_result_email(request, affectation, decision)

        return Response(AffectationPointBenevoleSerializer(affectation, context={'request': request}).data)

    @action(detail=True, methods=["get"], url_path="candidats-benevoles")
    def candidats_benevoles(self, request, pk=None):
        """Liste paginée/filtrable/triable des offres d'aide candidates au recrutement sur ce
        point — alimente le tableau de recrutement (recherche, disponibilité, compétences, tri
        par distance). Même permission que inviter_benevole (lecture préparatoire à cette
        action). Ne renvoie que les offres encore disponibles (Status.AVAILABLE)."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not administre(request, point):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut consulter les candidats."
            )

        queryset = offres_visibles(request, Offer.objects.filter(
            environment=get_active_environment(request), status=Status.AVAILABLE,
        )).prefetch_related("disponibilites", "competences")

        search = request.query_params.get("search", "").strip()
        if search:
            queryset = OfferSearchFilter(queryset=queryset).filter_search(queryset, "search", search)

        creneaux_param = request.query_params.getlist("creneaux")
        if creneaux_param:
            creneau_filter = Q()
            for item in creneaux_param:
                date_str, _, creneau_str = item.partition(":")
                if date_str and creneau_str:
                    creneau_filter |= Q(disponibilites__date=date_str, disponibilites__creneau=creneau_str)
            if creneau_filter:
                queryset = queryset.filter(creneau_filter).distinct()

        competences_param = request.query_params.getlist("competences")
        if competences_param:
            queryset = queryset.filter(competences__id__in=competences_param).distinct()

        has_location = point.location is not None
        if has_location:
            queryset = queryset.annotate(distance=Distance("location", point.location))

        ordering = request.query_params.get("ordering", "distance" if has_location else "nom")
        if ordering == "distance" and has_location:
            queryset = queryset.order_by("distance")
        else:
            # first_name_offer/last_name_offer sont chiffrés (voir core/crypto_fields.py) --
            # un ORDER BY SQL sur un ciphertext Fernet trierait par nonce aléatoire, pas par
            # ordre alphabétique. Tri côté Python après déchiffrement (DRF.paginate_queryset
            # accepte aussi bien une liste qu'une QuerySet, voir Django Paginator).
            queryset = sorted(queryset, key=lambda o: ((o.first_name_offer or '').lower(), (o.last_name_offer or '').lower()))

        paginator = PageNumberPagination()
        paginator.page_size = int(request.query_params.get("page_size", 25))
        page = paginator.paginate_queryset(queryset, request, view=self)

        borne_min = timezone.now().date()
        borne_max = borne_min + datetime.timedelta(days=8)

        results = []
        for offer in page:
            results.append({
                "id": str(offer.id),
                "first_name_offer": offer.first_name_offer,
                "last_name_offer": offer.last_name_offer,
                "email_offer": mask_email(offer.email_offer) if get_active_environment(request) == Environment.DEMO else offer.email_offer,
                "title": offer.title,
                "competences_libelles": [c.nom for c in offer.competences.all()],
                "distance_km": round(offer.distance.km, 1) if has_location and offer.distance is not None else None,
                "disponibilites": [
                    {"date": d.date.isoformat(), "creneau": d.creneau}
                    for d in offer.disponibilites.all()
                    if borne_min <= d.date < borne_max
                ],
            })

        return paginator.get_paginated_response(results)

    @action(detail=True, methods=["get"])
    def stocks(self, request, pk=None):
        """État du stock de CHAQUE item du catalogue matériel pour ce point, y compris ceux
        qu'il n'a encore jamais touchés (complétés à la volée avec niveau_stock=NUL, sans rien
        écrire en base) — c'est ce mécanisme qui fait qu'un item ajouté sur un centre apparaît
        immédiatement, à niveau nul, dans la liste de tous les autres centres."""
        point = self.get_object()
        self._exiger_vue(point)
        existants = {m.item_id: m for m in point.materiels.select_related("item", "responsable")}

        resultats = []
        vus = catalogue_commun.visibles(request, MaterielCatalogue).values("pk")
        for item in MaterielCatalogue.objects.filter(Q(pk__in=vus) | Q(pk__in=list(existants))).order_by("nom"):
            materiel = existants.get(item.id)
            if materiel:
                resultats.append(MaterielPointSerializer(materiel, context={'request': request}).data)
            else:
                resultats.append({
                    "id": None,
                    "point": str(point.id),
                    "item": str(item.id),
                    "item_nom": item.nom,
                    "niveau_stock": NiveauStock.NUL,
                    "niveau_stock_libelle": NiveauStock.NUL.label,
                    "nom": "",
                    "quantite": 1,
                    "unite": "unité",
                    "statut": None,
                    "statut_libelle": None,
                    "responsable": None,
                    "responsable_nom": None,
                    "commentaire": None,
                    "date_maj": None,
                })
        return Response(resultats)

    @action(detail=True, methods=["post"], url_path="demander-transfert")
    def demander_transfert(self, request, pk=None):
        """Demande de transfert de matériel depuis CE point (pk, le point source où le stock a
        été repéré comme "en trop") vers un point de destination — envoie un email et une
        notification à tous les responsables du point source (voir
        PointOperationnel.responsables_effectifs). Ne modifie aucun stock : reste une simple
        demande, à charge des responsables du point source de l'honorer sur place."""
        point_source = self.get_object()
        self._exiger_vue(point_source)
        destination_id = request.data.get("destination_point_id")
        destination = get_object_or_404(PointOperationnel, pk=destination_id)
        items = request.data.get("items") or []
        message_libre = (request.data.get("message") or "").strip()

        if not items:
            return Response({"error": "Sélectionnez au moins un article à transférer."}, status=status.HTTP_400_BAD_REQUEST)

        lignes = []
        for entry in items:
            mp = MaterielPoint.objects.filter(pk=entry.get("materiel_point_id"), point=point_source).select_related("item").first()
            if not mp:
                continue
            quantite_demandee = entry.get("quantite_demandee")
            lignes.append(f"- {mp.item.nom}" + (f" : {quantite_demandee}" if quantite_demandee else ""))

        if not lignes:
            return Response({"error": "Aucun des articles sélectionnés n'a été trouvé sur ce point."}, status=status.HTTP_400_BAD_REQUEST)

        demandeur = request.user
        demandeur_nom = nom_affichable(demandeur, request) or demandeur.email

        titre = f"Demande de transfert depuis « {point_source.nom} » vers « {destination.nom} »"
        corps = (
            f"{demandeur_nom} demande le transfert des articles suivants depuis « {point_source.nom} » "
            f"vers « {destination.nom} » :\n\n" + "\n".join(lignes)
        )
        if message_libre:
            corps += f"\n\nMessage :\n{message_libre}"

        destinataires = point_source.responsables_effectifs()
        for user in destinataires:
            Notification.objects.create(utilisateur=user, titre=titre, message=corps)
            if user.email:
                try:
                    send_mail_env_aware(
                        request, subject=titre, message=corps, from_email=None,
                        recipient_list=[user.email], fail_silently=True,
                    )
                except Exception as e:
                    print(f"Erreur envoi email demande de transfert : {e}")

        return Response({"notifies": len(destinataires)}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="vue-operationnelle")
    def vue_operationnelle(self, request, pk=None):
        """Vue opérationnelle d'un point : équipes le tenant (par spécialité), équipes de
        terrain qu'il ravitaille, et civils actuellement accueillis — pour chaque équipe,
        effectif et matériel (offres de type Matériel qui lui ont été affectées comme
        ressources, seule source de "leur matériel" existante à ce jour)."""
        point = self.get_object()
        self._exiger_vue(point)

        def equipe_info(team):
            materiel_offres = team.assigned_offers.filter(offer_type__type="Matériel")
            return {
                "id": str(team.id),
                "nom": team.name,
                "effectif": team.members.count(),
                "materiel": [
                    {
                        "titre": o.title,
                        "materiel_type": o.materiel_type,
                        "materiel_catalogue_nom": o.materiel_catalogue.nom if o.materiel_catalogue_id else None,
                        "quantite": o.quantite,
                        "unite": o.unite,
                    }
                    for o in materiel_offres
                ],
            }

        equipes_gestion = list(point.equipes_gestion.all())
        if point.equipe and point.equipe not in equipes_gestion:
            equipes_gestion.append(point.equipe)

        return Response({
            "equipes_gestion": [equipe_info(t) for t in equipes_gestion],
            "equipes_ravitaillement": [equipe_info(t) for t in point.equipes_ravitaillement.all()],
            "civils_accueillis": PointOperationnelSerializer(point, context={'request': request}).get_civils_accueillis(point),
        })


class LectureParPointMixin:
    """Ce qui se passe dans un point (créneaux nominatifs, matériel, apports) se lit par
    l'équipe du point ou par une institution membre de sa crise ; chacun garde ses propres
    lignes (22/12/2026 : tout compte connecté lisait qui tient quel centre, quel jour).
    `chemin_point` : le chemin ORM vers le point ; `champ_personnel` : le champ qui désigne
    la personne concernée, s'il y en a un."""

    chemin_point = "point"
    champ_personnel = None

    def get_queryset(self):
        qs = super().get_queryset()
        requete = self.request
        if admin_sans_filtre(requete, self):
            return qs
        cle = f"{self.chemin_point}_id"
        concernes = qs.values_list(cle, flat=True)
        if self.kwargs.get("pk"):
            concernes = qs.filter(pk=self.kwargs["pk"]).values_list(cle, flat=True)
        elif self.chemin_point == "point" and requete.query_params.get("point"):
            concernes = [requete.query_params["point"]]
        institutionnel = effective_role_or_none(requete) in INSTITUTIONAL_TYPES
        points = [p.pk for p in PointOperationnel.objects.filter(pk__in=concernes).select_related("crise", "equipe")
                  if _peut_gerer_stock_point(requete, p)
                  or (institutionnel and p.crise_id and role_crise.est_membre(requete, p.crise))]
        visibles = Q(**{f"{cle}__in": points})
        if self.champ_personnel:
            visibles |= Q(**{self.champ_personnel: requete.user})
        return qs.filter(visibles)


class DisponibilitePointEquipeViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    champ_personnel = "membre"

    """Planning de disponibilité des membres de l'équipe responsable d'un point opérationnel."""

    queryset = DisponibilitePointEquipe.objects.select_related("point", "membre").all()
    serializer_class = DisponibilitePointEquipeSerializer
    filterset_fields = ["point", "membre"]

    def _can_manage(self, request, point, membre):
        # Le membre lui-même déclare sa propre disponibilité ; le leader de l'équipe ou le
        # responsable du point peuvent la gérer pour toute l'équipe ; un admin, toujours.
        user = request.user
        if administre(request, point):
            return True
        if user.id == membre.id:
            return True
        if point.equipe and point.equipe.leader_id == user.id:
            return True
        if point.responsable_id == user.id:
            return True
        return False

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        membre = serializer.validated_data.get('membre')
        if not self._can_manage(self.request, point, membre):
            raise PermissionDenied(
                "Vous ne pouvez déclarer une disponibilité que pour vous-même, ou pour l'équipe "
                "dont vous êtes le·la leader / le·la responsable du point."
            )
        serializer.save(environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        ancienne, valeurs = serializer.instance, serializer.validated_data
        for point, membre in ((ancienne.point, ancienne.membre),
                              (valeurs.get('point', ancienne.point), valeurs.get('membre', ancienne.membre))):
            if not self._can_manage(self.request, point, membre):
                raise PermissionDenied("Vous ne pouvez modifier que vos propres disponibilités, ou celles "
                                       "de l'équipe dont vous êtes responsable.")
        serializer.save()

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point, instance.membre):
            raise PermissionDenied(
                "Vous ne pouvez retirer qu'une disponibilité vous concernant, ou celles de "
                "l'équipe dont vous êtes le·la leader / le·la responsable du point."
            )
        instance.delete()


class MaterielCatalogueViewSet(CatalogueCommunMixin, TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Vocabulaire partagé des besoins matériel — recherche/création façon hashtag, comme
    Competence/InformationType : n'importe quel centre peut ajouter un item, immédiatement
    réutilisable par tous les autres (voir PointOperationnelViewSet.stocks). AllowAny comme
    ces deux autres : recherché/créé aussi depuis propose-help-form (matériel "Autre"), un
    formulaire public sans compte requis — même correctif que CompetenceViewSet."""

    queryset = MaterielCatalogue.objects.all()
    serializer_class = MaterielCatalogueSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir docstring de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer un item du catalogue.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        queryset = super().get_queryset()
        categorie = self.request.query_params.get("categorie")
        if categorie:
            queryset = queryset.filter(categorie=categorie)
        return queryset

    def perform_create(self, serializer):
        serializer.save(**catalogue_commun.origine(self.request))

    def perform_destroy(self, instance):
        # MaterielPoint.item et BesoinMateriel.materiel sont en PROTECT : supprimer un item
        # encore utilisé lève ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb_stocks = instance.stocks.count()
        nb_besoins = instance.besoins.count()
        if nb_stocks or nb_besoins:
            messages = []
            if nb_stocks:
                messages.append(f"{nb_stocks} ligne(s) de stock")
            if nb_besoins:
                messages.append(f"{nb_besoins} correspondance(s) besoin")
            raise ValidationError(
                f"Impossible de supprimer l'item « {instance.nom} » : "
                f"{' et '.join(messages)} l'utilisent encore."
            )
        instance.delete()




def _journaliser_l_apport(request, contribution):
    """Un apport reçu à un point entre aussi au journal de stock (core/stocks_points.py), pour
    que ce qui sera distribué puisse en être déduit. Ne fait jamais échouer l'apport lui-même :
    un point sans institution garde simplement son suivi d'avant, à l'entrée seule."""
    from . import stocks_points
    from .perimetre_admin import institution_regardee
    try:
        ligne = contribution.materiel_point
        institution = stocks_points.institution_du_point(ligne.point, a_defaut=institution_regardee(request))
        if institution is None:
            return
        stocks_points.recevoir(
            point=ligne.point, item=ligne.item, quantite=contribution.quantite, institution=institution,
            environment=contribution.environment, auteur=request.user, tiers=contribution.fournisseur_nom or "",
            unite=contribution.unite, apport=contribution)
    except Exception as exc:
        logger.warning("Apport non porté au journal de stock (%s).", type(exc).__name__)


class ContributionMaterielViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    chemin_point = "materiel_point__point"

    """Apports individuels de matériel sur une ligne de stock — voir ContributionMateriel."""

    queryset = ContributionMateriel.objects.select_related(
        "materiel_point__point", "materiel_point__item", "offre", "responsable"
    ).all()
    serializer_class = ContributionMaterielSerializer
    filterset_fields = ["materiel_point"]

    def perform_create(self, serializer):
        materiel_point = serializer.validated_data.get('materiel_point')
        if not _peut_gerer_stock_point(self.request, materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer un apport."
            )
        contribution = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        _journaliser_l_apport(self.request, contribution)
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="MaterielPoint",
            objet_id=contribution.materiel_point.id,
            crise=contribution.materiel_point.point.crise,
            commentaire=(
                f"Apport reçu : {contribution.materiel_point.item.nom} "
                f"({contribution.quantite} {contribution.unite}) fourni par {contribution.fournisseur_nom or 'anonyme'}"
            ),
        )

    def perform_update(self, serializer):
        if not _peut_gerer_stock_point(self.request, serializer.instance.materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier un apport."
            )
        serializer.save()

    def perform_destroy(self, instance):
        if not _peut_gerer_stock_point(self.request, instance.materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut supprimer un apport."
            )
        instance.delete()


class MaterielPointViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """État du stock (niveau qualitatif + suivi quantitatif optionnel) d'un item du catalogue
    matériel sur un point opérationnel."""

    queryset = MaterielPoint.objects.select_related("point", "item", "responsable").all()
    serializer_class = MaterielPointSerializer
    filterset_fields = ["point", "statut", "item"]

    def _can_manage(self, request, point):
        return _peut_gerer_stock_point(request, point)

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        materiel = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="MaterielPoint",
            objet_id=materiel.id,
            crise=materiel.point.crise,
            commentaire=f"Stock « {materiel.item.nom} » ({materiel.get_niveau_stock_display()}) sur le point {materiel.point.nom}",
        )

    def perform_update(self, serializer):
        point = serializer.instance.point
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        materiel = serializer.save()
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="MaterielPoint",
            objet_id=materiel.id,
            crise=materiel.point.crise,
            commentaire=f"Stock « {materiel.item.nom} » mis à jour ({materiel.get_niveau_stock_display()})",
        )

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        instance.delete()


class LogementsDisponiblesView(generics.GenericAPIView):
    """"Besoin hébergement" (vue Ressources mobilisées, 24/09) : centres d'hébergement et
    offres de particuliers validées, triés par distance à la crise -- réunit deux sources
    distinctes (PointOperationnel type Hébergement / Offer.accueil_intervenants validée) dans
    une seule liste, même idée que candidats_benevoles pour le tri par distance."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        crise_id = request.query_params.get('crise')
        if not crise_id:
            return Response({"error": "crise est requis."}, status=status.HTTP_400_BAD_REQUEST)
        crise = get_object_or_404(Crisis, pk=crise_id)

        environment = get_active_environment(request)
        resultats = []

        points = PointOperationnel.objects.filter(
            environment=environment, type__code='HEBERGEMENT',
        )
        offres = offres_visibles(request, Offer.objects.filter(
            environment=environment, actif=True, accueil_intervenants=True,
            accueil_intervenants_valide_par__isnull=False,
        ))
        if crise.location is not None:
            points = points.annotate(distance=Distance('location', crise.location)).order_by('distance')
            offres = offres.annotate(distance=Distance('location', crise.location)).order_by('distance')

        for point in points:
            # `distance` peut être NULL même quand crise.location est renseignée : ce point-là
            # (colonie/centre saisi sans adresse géocodée) n'a lui-même pas de `location`, et
            # Distance() vaut NULL dès que l'une des deux géométries manque -- vérifier ligne
            # par ligne, pas juste une fois sur crise.location (constaté en testant, un point
            # fraîchement créé sans coordonnées faisait planter la vue).
            has_distance = crise.location is not None and getattr(point, 'distance', None) is not None
            resultats.append({
                "type": "point",
                "id": str(point.id),
                "nom": point.nom,
                "commune": point.adresse,
                "capacite_adultes": point.capacite_accueil,
                "capacite_enfants": None,
                "distance_km": round(point.distance.km, 1) if has_distance else None,
            })
        for offre in offres:
            has_distance = crise.location is not None and getattr(offre, 'distance', None) is not None
            resultats.append({
                "type": "offre",
                "id": str(offre.id),
                "nom": offre.title,
                "commune": offre.commune_code,
                "capacite_adultes": offre.capacite_adultes,
                "capacite_enfants": offre.capacite_enfants,
                "distance_km": round(offre.distance.km, 1) if has_distance else None,
            })

        if crise.location is not None:
            resultats.sort(key=lambda r: r["distance_km"] if r["distance_km"] is not None else float('inf'))

        return Response(resultats)


class AffecterLogementView(generics.GenericAPIView):
    """Affecte un logement (centre ou offre) à un ou plusieurs intervenants pour une crise --
    sélection groupée (24/09, "1 asso avec 50 intervenants, tous au même endroit") : une ligne
    AffectationLogementIntervenant créée par intervenant_id, jamais un update en place (garde
    l'historique des réaffectations, voir docstring du modèle)."""

    permission_classes = [IsInstitutionalActor]
    MAX_INTERVENANTS = 200

    def post(self, request):
        intervenant_ids = request.data.get('intervenant_ids') or []
        crise_id = request.data.get('crise_id')
        point_id = request.data.get('point_id')
        offre_id = request.data.get('offre_id')

        if not intervenant_ids or not crise_id:
            return Response(
                {"error": "intervenant_ids et crise_id sont requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if bool(point_id) == bool(offre_id):
            return Response(
                {"error": "Exactement un logement (point_id OU offre_id) est requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(intervenant_ids, list) or len(intervenant_ids) > self.MAX_INTERVENANTS:
            return Response(
                {"error": f"Pas plus de {self.MAX_INTERVENANTS} intervenants à la fois."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        zone = get_active_environment(request)
        crise = get_object_or_404(Crisis, pk=crise_id, environment=zone)
        # Loger quelqu'un sur une crise suppose d'y intervenir, et de voir déjà la personne :
        # l'affectation ouvrait sinon la fiche nominative de n'importe quel compte (22/12/2026).
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        point = get_object_or_404(PointOperationnel, pk=point_id, environment=zone) if point_id else None
        if point is not None and point.crise_id not in (None, crise.id):
            return Response({"error": "Ce point n'appartient pas à cette crise."},
                            status=status.HTTP_400_BAD_REQUEST)
        offre = get_object_or_404(Offer, pk=offre_id, environment=zone) if offre_id else None
        if offre is not None and not institution_agit_sur(request, offre):
            raise PermissionDenied("Cette offre n'est pas dans votre périmètre.")

        intervenants = list(User.objects.filter(pk__in=intervenant_ids))
        if len(intervenants) != len(set(str(i) for i in intervenant_ids)):
            return Response({"error": "Intervenant introuvable."}, status=status.HTTP_404_NOT_FOUND)
        for intervenant in intervenants:
            if not _peut_voir_intervenant(request, intervenant, sans_logement=True):
                raise PermissionDenied(
                    "Vous ne pouvez loger que des personnes de votre institution, de vos équipes "
                    "ou engagées sur une de vos crises.")
        crees = []
        with transaction.atomic():
            for intervenant in intervenants:
                crees.append(AffectationLogementIntervenant.objects.create(
                    intervenant=intervenant, crise=crise, point=point, offre=offre,
                    affecte_par=request.user, environment=zone,
                ))

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="AffectationLogementIntervenant",
            objet_id=crees[0].id if crees else None,
            crise=crise,
            commentaire=f"Logement affecté à {len(crees)} intervenant(s) : {point.nom if point else offre.title}",
        )

        nom_cible = point.nom if point else offre.title
        return Response({
            "type": "point" if point else "offre",
            "id": str(point_id or offre_id),
            "nom": nom_cible,
            "nombre_affectes": len(crees),
        })


class FicheIntervenantView(generics.GenericAPIView):
    """Fiche d'une personne mobilisée, ouverte depuis Ressources mobilisées (24/09, demande
    explicite précisée le même jour : DEUX historiques distincts, pas un seul --
    "historique_compte" = sécurité/compte (création, IP, reset mot de passe...), voir
    AuditLog objet_type=User ; "historique_activite" = tout ce que CETTE PERSONNE a fait sur la
    plateforme (AuditLog.utilisateur=personne), consultations comprises -- AuditTraceMiddleware
    journalise déjà générique­ment CHAQUE requête /api/ (LECTURE/CREATION/MODIFICATION/
    SUPPRESSION, voir middleware.py) quand aucun appel audit_log() plus riche ne l'a déjà fait,
    donc "a consulté telle fiche" / "posté tel commentaire" y sont déjà, sans rien construire
    de nouveau. Complété par les événements structurés (créneaux, affectations, présence en
    centre, logement) qui restent plus lisibles qu'une ligne d'audit générique.

    Team.members est un M2M simple, sans date d'ajout (confirmé en creusant) : "depuis quand"
    est donc une approximation best-effort (le plus ancien signal disponible -- créneau, rôle,
    affectation point --, jamais une vraie date d'entrée dans l'équipe), assumée comme telle
    plutôt que présentée à tort comme une donnée exacte. Même réserve pour le rapprochement
    RegistrePresence (texte libre `nom`, pas de FK vers User -- correspondance par nom,
    approximative par nature)."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        user_id = request.query_params.get('user')
        if not user_id:
            return Response({"error": "user est requis."}, status=status.HTTP_400_BAD_REQUEST)
        personne = drf_get_object_or_404(User, pk=user_id)
        if not _peut_voir_intervenant(request, personne):
            raise PermissionDenied("Cette personne n'intervient ni dans vos équipes ni sur vos crises.")
        environment = get_active_environment(request)
        # Adresses IP, consultations et vie du compte : à l'administrateur, comme la main courante.
        voit_le_journal = est_administrateur_reel(request)
        equipe_id = request.query_params.get('equipe')
        crise_id = request.query_params.get('crise')

        # Provenance : aucun champ structuré ne la garde (voir docstring) -- meilleur signal
        # disponible, dans cet ordre : une offre déposée par cette personne (venue du portail
        # public) prime sur un simple rattachement institution (souvent vrai des deux à la
        # fois, ex: un bénévole devenu contact officiel ensuite).
        a_depose_offre = Offer.objects.filter(author=personne).exists()
        est_contact_institution = ContactInstitution.objects.filter(utilisateur=personne, actif=True).exists()
        if a_depose_offre:
            provenance = {"type": "portail", "detail": "A déposé une offre d'aide sur le portail public."}
        elif est_contact_institution:
            institutions_noms = ", ".join(
                ContactInstitution.objects.filter(utilisateur=personne, actif=True)
                .values_list('institution__nom', flat=True)
            )
            provenance = {"type": "institution", "detail": f"Contact de : {institutions_noms}"}
        else:
            provenance = {"type": "inconnu", "detail": "Compte créé directement (invitation par une équipe, ou origine non tracée)."}

        competences = [
            {
                "role_libelle": r.role.libelle,
                "competence_nom": r.competence.nom if r.competence_id else None,
                "zone_nom": r.zone.nom if r.zone_id else None,
                "responsabilite": r.responsabilite,
                "actif": r.actif,
                "depuis": r.date_debut,
            }
            for r in AffectationRoleOperationnel.objects.filter(utilisateur=personne).select_related('role', 'competence', 'zone')
        ]

        creneaux_qs = (
            DisponibilitePointEquipe.objects.filter(membre=personne)
            .select_related('point').order_by('-date')
        )
        creneaux = [
            {
                "point_id": str(c.point_id), "point_nom": c.point.nom,
                "date": c.date, "creneau": c.creneau, "creneau_libelle": c.get_creneau_display(),
            }
            for c in creneaux_qs
        ]
        aujourdhui = timezone.now().date()
        creneaux_aujourdhui = [c for c in creneaux if c["date"] == aujourdhui]

        affectations_points = [
            {
                "point_nom": a.point.nom,
                "statut": a.statut, "statut_libelle": a.get_statut_display(),
                "date_attendue": a.date_attendue, "date_reponse": a.date_reponse,
            }
            for a in AffectationPointBenevole.objects.filter(benevole=personne).select_related('point').order_by('-date_attendue')
        ]

        # Présence en centre ("arrivé en centre à telle heure", demande explicite) --
        # RegistrePresence.nom est un texte libre saisi au secrétariat, jamais un FK vers
        # User : rapprochement par nom complet, best-effort (voir docstring).
        nom_complet = f"{personne.first_name} {personne.last_name}".strip()
        if nom_complet:
            # RegistrePresence.nom chiffré (voir core/crypto_fields.py) -- icontains
            # impossible sur un ciphertext, filtrage côté Python après déchiffrement (décision
            # utilisateur du 2026-10-06).
            terme = nom_complet.lower()
            toutes = RegistrePresence.objects.filter(environment=environment).select_related('point').order_by('-date_arrivee')
            if crise_id:
                toutes = toutes.filter(point__crise_id=crise_id)
            ids = [p.id for p in toutes if terme in (p.nom or '').lower()]
            presences = toutes.filter(id__in=ids)
        else:
            presences = RegistrePresence.objects.none()
        presences_centre = [
            {
                "point_nom": p.point.nom,
                "date_arrivee": p.date_arrivee, "date_depart": p.date_depart,
            }
            for p in presences[:20]
        ]

        logement = None
        if crise_id:
            derniere = (
                AffectationLogementIntervenant.objects
                .filter(intervenant=personne, crise_id=crise_id)
                .select_related('point', 'offre')
                .first()
            )
            if derniere:
                logement = {
                    "type": "point" if derniere.point_id else "offre",
                    "nom": derniere.point.nom if derniere.point_id else derniere.offre.title,
                    "depuis": derniere.date_creation,
                }

        # "Depuis quand" : le plus ancien signal disponible tous azimuts (voir docstring),
        # jamais None sur une simple absence de créneaux/rôle si une affectation existe.
        dates_connues = [c["date"] for c in creneaux] + [a["date_attendue"].date() for a in affectations_points if a["date_attendue"]]
        dates_connues += [comp["depuis"].date() for comp in competences if comp["depuis"]]
        depuis = min(dates_connues) if dates_connues else None
        duree_jours = (aujourdhui - depuis).days if depuis else None

        def _serialiser_audit(qs):
            return [
                {
                    "date": a.date_action,
                    "action_code": a.action.code, "action_libelle": a.action.libelle,
                    "objet_type": a.objet_type, "objet_id": str(a.objet_id) if a.objet_id else None,
                    "commentaire": a.commentaire,
                    "adresse_ip": a.adresse_ip if voit_le_journal else None,
                    "succes": a.succes,
                }
                # Une liste déjà filtrée en Python (historique d'équipe) n'a pas de select_related : la
                # fiche répondait 500 dès qu'une équipe était précisée.
                for a in (qs.select_related('action') if hasattr(qs, 'select_related') else qs)[:100]
            ]

        # Historique du compte : ce qui est arrivé À ce compte (création, activation, reset mot
        # de passe...) -- objet_type=User ciblant CETTE personne.
        historique_compte = _serialiser_audit(
            AuditLog.objects.filter(objet_type='User', objet_id=personne.id).order_by('-date_action')
        ) if voit_le_journal else []
        # Historique d'activité : tout ce que CETTE personne a fait sur la plateforme (voir
        # docstring -- inclut les simples consultations, générées automatiquement par
        # AuditTraceMiddleware). Volontairement pas filtré sur `crise` : la plupart des
        # consultations génériques n'en portent pas (seuls certains audit_log() métier
        # explicites le renseignent), filtrer perdrait l'essentiel de ce fil.
        # notification-resume : polling de la cloche de notifications (toutes les 20s côté
        # frontend, voir admin-layout.component.ts) -- pur bruit de fond, jamais une action
        # significative, exclu pour que le fil reste lisible.
        historique_activite = _serialiser_audit(
            AuditLog.objects.filter(utilisateur=personne)
            .exclude(objet_type='notification-resume')
            .order_by('-date_action')
        ) if voit_le_journal else []
        # "Affecté à telle équipe" (ajout/retrait) : c'est quelqu'un D'AUTRE (le régulateur) qui
        # agit, donc absent de historique_activite (qui ne trace QUE les actions de la personne
        # elle-même) -- seul rapprochement possible, texte libre sur le nom complet dans le
        # commentaire de l'AuditLog de l'équipe (voir docstring, views.py TeamViewSet.
        # perform_update : "Membres — ajouté(s) : Prénom Nom / retiré(s) : ...").
        historique_equipe_evenements = (
            _serialiser_audit(
                # Commentaire chiffré : rapproché en Python.
                [a for a in AuditLog.objects.filter(objet_type='Team', objet_id=equipe_id).order_by('-date_action')
                 if nom_complet.lower() in (a.commentaire or '').lower()]
            ) if equipe_id and nom_complet else []
        )

        return Response({
            # Fiche nominative complète : nom, prénom, adresse ET téléphone d'une personne
            # réelle au même endroit. En zone DEMO tout y est pseudonymisé (sauf sa propre
            # fiche) : `User` est partagé entre les deux zones, donc sans ce masquage cette
            # page affichait en démonstration les coordonnées de vraies personnes.
            "identite": _identite_personne_affichable(personne, request),
            "provenance": provenance,
            "competences": competences,
            "creneaux": creneaux,
            "creneaux_aujourdhui": creneaux_aujourdhui,
            "affectations_points": affectations_points,
            "presences_centre": presences_centre,
            "logement": logement,
            "engagement": {"depuis": depuis, "duree_jours": duree_jours},
            "historique_compte": historique_compte,
            "historique_activite": historique_activite,
            "historique_equipe_evenements": historique_equipe_evenements,
        })


class SuiviMaterielEvenementViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Suivi d'état/maintenance d'une offre de matériel ("fiche matériel", 24/09) -- voir
    SuiviMaterielEvenement.__doc__. Écriture réservée aux acteurs institutionnels (même
    logique que RegistrePresenceViewSet/AffecterLogementView : c'est le régulateur qui
    constate/déclare une panne, pas le propriétaire du matériel lui-même)."""

    queryset = SuiviMaterielEvenement.objects.select_related('offre', 'cree_par').all()
    serializer_class = SuiviMaterielEvenementSerializer
    filterset_fields = ['offre']

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """Lu par les acteurs institutionnels, et par le propriétaire du matériel pour le sien
        (22/12/2026 : tout compte connecté lisait le suivi de tout le parc)."""
        qs = super().get_queryset()
        if effective_role_or_none(self.request) in INSTITUTIONAL_TYPES:
            return qs
        return qs.filter(offre__author=self.request.user)

    def perform_create(self, serializer):
        evenement = serializer.save(cree_par=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="SuiviMaterielEvenement",
            objet_id=evenement.id,
            commentaire=f"Suivi matériel « {evenement.offre.title} » : {evenement.get_etat_display()}",
        )


class FicheMaterielView(generics.GenericAPIView):
    """Fiche d'une offre de matériel, ouverte depuis Ressources mobilisées (24/09, pendant du
    "Détail" côté personne) : infos de la source (offre de prêt), propriétaire, état actuel et
    historique de maintenance, historique d'activité. Les photos/documents ne sont PAS ici --
    déjà servis par leurs propres endpoints (OfferViewSet.preview, OfferPhotoViewSet,
    DocumentViewSet, tous déjà génériques et filtrables par offre), le frontend les appelle
    directement plutôt que de les dupliquer dans cette réponse."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        offre_id = request.query_params.get('offre')
        if not offre_id:
            return Response({"error": "offre est requis."}, status=status.HTTP_400_BAD_REQUEST)
        offre = drf_get_object_or_404(Offer, pk=offre_id, environment=get_active_environment(request))
        # L'offre visible en liste, celle d'une de mes équipes, ou d'une crise dont on est membre.
        from . import role_crise
        miennes = role_crise.institutions_de(request)
        if not (offres_visibles(request, Offer.objects.filter(pk=offre.pk)).exists()
                or offre.assigned_teams.filter(institution_id__in=miennes).exists()
                or (offre.crisis_id and role_crise.est_membre(request, offre.crisis))):
            raise PermissionDenied("Cette offre ne relève pas de votre structure.")

        evenements_qs = (
            SuiviMaterielEvenement.objects.filter(offre=offre)
            .select_related('cree_par').order_by('-date_creation')
        )
        evenements = [
            {
                "id": str(e.id),
                "etat": e.etat, "etat_libelle": e.get_etat_display(),
                "commentaire": e.commentaire,
                "reparateur_nom": e.reparateur_nom, "reparateur_contact": e.reparateur_contact,
                "lieu_reparation": e.lieu_reparation, "date_reparation": e.date_reparation,
                "cout_reparation": e.cout_reparation,
                "cree_par_nom": (
                    nom_affichable(e.cree_par, request) or e.cree_par.email
                    if e.cree_par else None
                ),
                "date_creation": e.date_creation,
            }
            for e in evenements_qs
        ]
        etat_actuel = evenements[0] if evenements else None

        historique = [
            {
                "date": a.date_action,
                "action_code": a.action.code, "action_libelle": a.action.libelle,
                "commentaire": a.commentaire,
                "succes": a.succes,
            }
            for a in AuditLog.objects.filter(objet_type='Offer', objet_id=offre.id).select_related('action').order_by('-date_action')[:100]
        ]

        return Response({
            "identite": {
                "id": str(offre.id),
                "titre": offre.title,
                "description": offre.description,
                "materiel_type": offre.materiel_type,
                "materiel_catalogue_nom": offre.materiel_catalogue.nom if offre.materiel_catalogue_id else None,
                "quantite": offre.quantite,
                "unite": offre.unite,
                "immatriculation": offre.immatriculation,
                "nombre_places_assises": offre.nombre_places_assises,
                "has_photo": bool(offre.photo),
                "status": offre.status, "status_libelle": offre.get_status_display(),
                "actif": offre.actif,
            },
            "proprietaire": {
                "nom": f"{offre.first_name_offer} {offre.last_name_offer}".strip(),
                "email": offre.email_offer,
                "telephone": offre.phone_offer,
            },
            "etat_actuel": etat_actuel,
            "evenements": evenements,
            "historique_activite": historique,
        })


def _identite_personne_affichable(personne, request):
    """Bloc d'identité d'une personne, pseudonymisé en zone DEMO.

    Le masquage porte sur les trois champs qui identifient : nom, adresse, téléphone. Il ne
    porte PAS sur le type de compte ni l'identifiant technique, qui ne désignent personne et
    sans lesquels la fiche n'aurait plus de sens.

    Sa propre fiche reste en clair (voir core/permissions.py:nom_affichable)."""
    demo = get_active_environment(request) == Environment.DEMO and not est_son_propre_compte(request, personne)
    if demo:
        prenom, patronyme = pseudonyme(personne)
    else:
        prenom, patronyme = personne.first_name, personne.last_name   # nom-reel-assume: hors DEMO
    return {
        "id": str(personne.id),
        "nom": patronyme,
        "prenom": prenom,
        "email": mask_email(personne.email) if demo else personne.email,
        "telephone": mask_phone(personne.phone_number) if demo else personne.phone_number,
        "type": personne.type,
        "type_libelle": personne.get_type_display(),
    }
