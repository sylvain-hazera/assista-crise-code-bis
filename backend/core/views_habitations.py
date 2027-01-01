# Habitations, dégâts, rattachements, relogement.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse, HttpResponse
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Count
from django.utils import timezone
import io
from decimal import Decimal, InvalidOperation
import datetime
from . import role_crise
from .acces_limite import AccesParDomaineMixin, Domaine
import uuid
import hashlib
from .audit import audit_log
from .perimetre_admin import admin_sans_filtre, institutions_visibles
from .permissions import (
    administre,
    IsInstitutionalActor,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
)
from .geo_lookup import commune_code_from_point
from .views_socle import (
    extract_exif_metadata,
    EnvironmentScopedViewSetMixin,
    _nommer_pour,
    _appartient_a_institution,
    _resolve_institution_or_400,
    _institution_est_autorite_locale,
    _logger_sync,
)
from .liens_comptes import build_magic_link
from .views_journaux import _CsvSansFormule
from .affectation_dossiers import populate_dossier_participants_and_notify
from .views_dossiers import _habitations_de_ma_zone
from .crypto_fields import blind_index
from .models import (
    UserRole,
    Institution,
    User,
    Crisis,
    DossierRelogement,
    StatutDossierRelogement,
    TitreOccupation,
    TypeSolutionRelogement,
    Document,
    Competence,
    Dossier,
    AuditLog,
    Zone,
    Habitation,
    HabitationCommentaire,
    HabitationHistorique,
    PointageTerrain,
    StatutPointageTerrain,
    RattachementHabitation,
    StatutRattachementHabitation,
    StatutEvaluationHabitation,
    StatutChantierHabitation,
    ModuleDegatsCrise,
)
from .branding import send_branded_mail_env_aware
from .serializers import (
    DossierRelogementSerializer,
    SolutionRelogementSerializer,
    HabitationSerializer,
    HabitationCommentaireSerializer,
    HabitationHistoriqueSerializer,
    RattachementHabitationSerializer,
    ModuleDegatsCriseSerializer,
)
from django.shortcuts import get_object_or_404


def _dossier_pour_habitation(habitation, request):
    """Récupère (ou crée) l'unique Dossier lié à une Habitation -- déclenché soit par
    l'acceptation d'un rattachement (RattachementHabitationViewSet._traiter), soit par une
    évaluation constatant des dégâts (HabitationViewSet.evaluer). Sans équipe/demandeur
    d'origine à la création (mêmes que _instancier_mission_modele/TeamViewSet.creer_dossier) --
    populate_dossier_participants_and_notify s'occupe séparément d'ajouter le demandeur et de
    notifier les régulateurs."""
    dossier = Dossier.objects.filter(habitation=habitation).first()
    if dossier is not None:
        return dossier

    from .habitations import NOM_COMPETENCE_EVALUATION_DEGATS
    dossier = Dossier.objects.create(
        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
        crise=habitation.crise,
        habitation=habitation,
        competence=Competence.objects.filter(nom=NOM_COMPETENCE_EVALUATION_DEGATS).first(),
        titre=f"Dégâts — {habitation.adresse}",
        description=f"Dossier ouvert automatiquement pour l'habitation « {habitation.adresse} ».",
        statut=Dossier.Statut.NOUVEAU,
        environment=habitation.environment,
    )
    audit_log(
        request=request, action_code="CREATION", objet_type="Dossier", objet_id=dossier.id,
        crise=habitation.crise,
        commentaire=f"Dossier {dossier.numero} créé automatiquement depuis l'habitation « {habitation.adresse} »",
    )
    return dossier


class ModuleDegatsCriseViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Activation du module "Estimation des dégâts" par crise (voir ModuleDegatsCrise.__doc__)
    -- désactivé par défaut, une mairie/EPCI (même règle que ZoneViewSet, ce dispositif relève
    du même domaine PCS/PICS) doit explicitement créer une ligne ici pour rendre le
    référencement des dégâts accessible sur une crise. Lecture AllowAny : la page publique doit
    pouvoir savoir si le module est actif sur une crise sans être authentifiée."""

    queryset = ModuleDegatsCrise.objects.select_related('institution', 'crise', 'zone').all()
    serializer_class = ModuleDegatsCriseSerializer
    filterset_fields = ['crise', 'institution', 'actif']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        return [IsInstitutionalActor()]

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "L'activation du référencement des dégâts est réservée aux mairies et intercommunalités."
            )
        module = serializer.save(
            institution=institution, active_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="ModuleDegatsCrise",
            objet_id=module.id,
            commentaire=f"Module dégâts activé : {institution.nom} / {module.crise.name}",
        )

    def _exiger_le_mien(self, module):
        if not administre(self.request, module) \
                and not _appartient_a_institution(self.request, module.institution):
            raise PermissionDenied("Ce module a été activé par une autre collectivité.")

    def perform_destroy(self, instance):
        self._exiger_le_mien(instance)
        instance.delete()

    def perform_update(self, serializer):
        self._exiger_le_mien(serializer.instance)
        etait_actif = serializer.instance.actif
        module = serializer.save()
        if etait_actif and not module.actif:
            module.date_desactivation = timezone.now()
            module.save(update_fields=['date_desactivation'])
        elif not etait_actif and module.actif:
            module.date_desactivation = None
            module.save(update_fields=['date_desactivation'])
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="ModuleDegatsCrise",
            objet_id=module.id,
            commentaire=f"Module dégâts {'activé' if module.actif else 'désactivé'} : {module.institution.nom} / {module.crise.name}",
        )


def _nombre_fr(valeur):
    """Nombre pour un tableur français (virgule décimale), vide si absent."""
    if valeur is None:
        return ''
    return f"{float(valeur):g}".replace('.', ',')


def _resume_releve(habitation):
    def m2(valeur):
        return f"{valeur:g} m²" if valeur is not None else "?"
    texte = (
        f"Habitable : {m2(habitation.surface_habitable_impactee)} impactés sur {m2(habitation.surface_habitable_totale)} ; "
        f"non habitable : {m2(habitation.surface_non_habitable_impactee)} impactés sur {m2(habitation.surface_non_habitable_totale)}"
    )
    if habitation.valeur_estimee is not None:
        texte += f" ; valeur indicative : {float(habitation.valeur_estimee):,.0f} €".replace(',', ' ')
        if habitation.valeur_source:
            texte += f" ({habitation.valeur_source})"
    return texte


class HabitationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Référencement des dégâts par bâtiment (voir Habitation.__doc__). Lecture publique
    (AllowAny) -- la carte et la recherche d'adresse pour le rattachement propriétaire/locataire
    doivent rester consultables sans compte, comme le reste des calques carte publics de
    l'appli (voir GlobalMapComponent) ; seules la création/modification/évaluation sont
    réservées à une collectivité locale ou une association déléguée (voir habitations.py)."""

    queryset = Habitation.objects.select_related('zone', 'crise', 'evalue_par').all()
    serializer_class = HabitationSerializer
    filterset_fields = ['crise', 'zone', 'commune_code', 'statut_evaluation', 'statut_chantier']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        est_admin = self.request.user.is_authenticated and get_effective_role(self.request) == UserRole.ADMINISTRATOR
        if self.action == 'list':
            # La liste se demande pour une crise, une commune ou une zone (22/12/2026) : sans
            # borne, et sans compte, elle rendait toutes les habitations de la plateforme, et la
            # recherche déchiffrait chaque adresse de la table. L'administrateur garde la vue entière.
            params = self.request.query_params
            bornes = {champ: params.get(champ) for champ in ('crise', 'commune_code', 'zone') if params.get(champ)}
            if not bornes and not est_admin:
                return qs.none()
            try:
                qs = qs.filter(**bornes)
            except (ValueError, DjangoValidationError):
                return qs.none()
            # Un bien rapproché d'un autre (le même, vu deux fois) n'est montré qu'à travers lui.
            qs = qs.filter(fusionne_dans__isnull=True)
            qs = qs.annotate(nb_en_attente=Count(
                'rattachements', filter=Q(rattachements__statut=StatutRattachementHabitation.EN_ATTENTE), distinct=True))
            recherche = params.get('recherche')
            if recherche:
                # adresse chiffrée (voir core/crypto_fields.py) -- icontains impossible sur un
                # ciphertext, filtrage côté Python après déchiffrement, dans les bornes ci-dessus.
                recherche_lower = recherche.lower()
                ids = [h.id for h in qs.select_related(None).only('id', 'adresse')
                       if recherche_lower in (h.adresse or '').lower()]
                qs = qs.filter(id__in=ids)
        if self.action in ('list', 'retrieve') and not est_admin:
            # Le module est désactivé par défaut (voir ModuleDegatsCrise.__doc__) : une
            # habitation rattachée à une crise sans module actif pour aucune institution ne doit
            # pas apparaître au public. Les habitations historiques (crise=null, avant ce
            # module) restent visibles -- comportement inchangé pour elles.
            qs = qs.exclude(
                Q(crise__isnull=False) & ~Q(crise__modules_degats__actif=True)
            )
        return qs

    def _refuser_si_non_accede(self, commune_code, crise=None):
        from .habitations import institution_accede_commune
        if not institution_accede_commune(self.request, commune_code, crise=crise):
            raise PermissionDenied(
                "Vous n'avez pas de délégation pour gérer les habitations de cette commune, ou "
                "le module d'estimation des dégâts n'est pas activé sur cette crise."
            )

    def perform_create(self, serializer):
        crise = serializer.validated_data.get('crise')
        if crise is None:
            raise ValidationError({"crise": "Obligatoire : une habitation doit être rattachée à une crise."})
        commune_code = serializer.validated_data.get('commune_code')
        location = serializer.validated_data.get('location')
        if not commune_code and location:
            commune_code = commune_code_from_point(location)
            serializer.validated_data['commune_code'] = commune_code
        self._refuser_si_non_accede(commune_code, crise=crise)

        from .habitations import commune_dans_zone_module
        from .models import ModuleDegatsCrise
        module = ModuleDegatsCrise.objects.filter(
            crise=crise, institution=self.request.user.institution, actif=True,
        ).first()
        if module and not commune_dans_zone_module(commune_code, location, module):
            raise PermissionDenied("Ce point est hors de la zone définie pour le module d'estimation des dégâts.")

        habitation = serializer.save(environment=get_active_environment(self.request))
        HabitationHistorique.objects.create(
            habitation=habitation, auteur=self.request.user, evenement="Habitation référencée",
            environment=habitation.environment,
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="Habitation",
            objet_id=habitation.id, commentaire=f"Référencement : {habitation.adresse}",
        )

    def perform_update(self, serializer):
        self._refuser_si_non_accede(serializer.instance.commune_code, crise=serializer.instance.crise)
        habitation = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="Habitation",
            objet_id=habitation.id, commentaire=f"Modification : {habitation.adresse}",
        )

    def perform_destroy(self, instance):
        self._refuser_si_non_accede(instance.commune_code, crise=instance.crise)
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="Habitation",
            objet_id=instance.id, commentaire=f"Suppression : {instance.adresse}",
        )
        instance.delete()

    #: En deçà, un point posé sur le terrain désigne la maison déjà référencée, pas une nouvelle.
    RAYON_MEME_MAISON_M = 15

    @action(detail=False, methods=['post'], url_path='pointer')
    def pointer(self, request):
        """POST /api/habitations/pointer/ {crise, latitude, longitude[, adresse]} -- l'agent de
        terrain pointe la maison devant laquelle il se trouve.

        Si une habitation de cette crise est déjà référencée à cet endroit (même adresse, ou à
        moins de quinze mètres), c'est elle qui est rendue : la tournée ne crée pas de doublon
        des maisons déjà relevées par la Base Adresse Nationale. Sinon elle est créée, avec la
        position du téléphone et l'adresse la plus proche (cherchée par NOTRE serveur ; la
        position d'un bâtiment, pas celle d'une personne). L'adresse reste modifiable : un
        hangar, une grange ou un lieu-dit n'ont pas toujours de numéro.

        L'évaluation se fait ensuite par `evaluer`, sur la fiche rendue."""
        from django.contrib.gis.geos import Point
        from django.contrib.gis.measure import D

        from .habitations import commune_dans_zone_module
        from .views_adresses import _flottant, _interroger

        crise = Crisis.objects.filter(pk=request.data.get('crise')).first()
        if crise is None:
            return Response({"error": "crise est obligatoire : le suivi des dégâts se fait crise par crise."}, status=status.HTTP_400_BAD_REQUEST)
        latitude = _flottant(request.data.get('latitude'), -90, 90)
        longitude = _flottant(request.data.get('longitude'), -180, 180)
        if latitude is None or longitude is None:
            return Response({"error": "Position attendue (latitude, longitude)."}, status=status.HTTP_400_BAD_REQUEST)
        point = Point(longitude, latitude, srid=4326)
        commune_code = commune_code_from_point(point)
        from .habitations import institution_accede_commune
        gere = institution_accede_commune(request, commune_code, crise=crise)
        if gere:
            modules = list(ModuleDegatsCrise.objects.filter(crise=crise, institution=request.user.institution, actif=True))
        else:
            # Un intervenant (équipe engagée sur la crise) peut pointer, mais son pointage reste
            # une PROPOSITION tant que la commune ne l'a pas validé (voir PointageTerrain).
            if not self._intervient_sur(request.user, crise):
                self._refuser_si_non_accede(commune_code, crise=crise)
            modules = list(ModuleDegatsCrise.objects.filter(crise=crise, actif=True))
            if not modules:
                raise PermissionDenied("Le suivi des dégâts n'est pas activé sur cette crise : demandez à la commune de l'activer.")
        if modules and not any(commune_dans_zone_module(commune_code, point, module) for module in modules):
            raise PermissionDenied("Ce point est hors de la zone définie pour le suivi des dégâts.")

        environment = get_active_environment(request)
        adresse = " ".join(str(request.data.get('adresse') or "").split())[:300]
        ban_id = parcelle = commune_nom = None
        if not adresse:
            # Le référentiel local d'abord (core/referentiel_adresses.py) : aucune question ne
            # sort. Le service de géocodage seulement si la commune n'y est pas encore.
            from .models import AdresseBAN
            from .referentiel_adresses import la_plus_proche

            locale = la_plus_proche(latitude, longitude)
            if locale is not None:
                adresse, ban_id, commune_nom = locale.libelle, locale.ban_id, locale.commune_nom
            elif not AdresseBAN.objects.filter(commune_code=commune_code).exists():
                reponse = _interroger("reverse", {"lat": round(latitude, 5), "lon": round(longitude, 5), "limit": 1, "index": "address"})
                trouve = ((reponse or {}).get("features") or [{}])[0].get("properties") or {}
                # Au-delà de 60 m, « l'adresse la plus proche » est celle d'un voisin, pas la sienne.
                if trouve and (trouve.get("distance") is None or trouve.get("distance") <= 60):
                    adresse = trouve.get("label") or ""
                    ban_id = trouve.get("id")
                    commune_nom = trouve.get("city")
        deja = self.get_queryset().filter(crise=crise, environment=environment)
        existante = (deja.filter(ban_id=ban_id).first() if ban_id else None) or (
            deja.filter(location__distance_lte=(point, D(m=self.RAYON_MEME_MAISON_M))).first())
        if not gere:
            return self._proposer_un_pointage(request, crise, environment, point, existante, adresse, ban_id,
                                              commune_code, commune_nom)
        if existante is not None:
            return Response({**HabitationSerializer(existante, context={'request': request}).data, "existante": True})

        habitation = Habitation.objects.create(
            crise=crise, environment=environment, location=point, commune_code=commune_code, commune_nom=commune_nom,
            adresse=adresse or f"Sans adresse — {latitude:.5f}, {longitude:.5f}", ban_id=ban_id, parcelle_cadastrale=parcelle,
        )
        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user, evenement="Habitation pointée sur le terrain",
            environment=environment)
        audit_log(request=request, action_code="CREATION", objet_type="Habitation", objet_id=habitation.id,
                  commentaire=f"Pointage terrain : {habitation.adresse}")
        return Response({**HabitationSerializer(habitation, context={'request': request}).data, "existante": False},
                        status=status.HTTP_201_CREATED)

    # ── Évaluation à pied depuis l'application (lot C, core/evaluation_terrain.py) ─────────

    @action(detail=False, methods=['get'], url_path='tournee')
    def tournee(self, request):
        """GET /api/habitations/tournee/?crise=&latitude=&longitude=[&rayon_m=] -- les points à
        évaluer autour de moi, du plus proche au plus lointain : adresses du référentiel (avec
        l'état du bien s'il est déjà référencé) et biens sans adresse de la crise. Calculé chez
        nous : la position ne sort pas."""
        from django.contrib.gis.geos import Point

        from . import evaluation_terrain as terrain
        from .views_adresses import _flottant

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        latitude = _flottant(request.query_params.get('latitude'), -90, 90)
        longitude = _flottant(request.query_params.get('longitude'), -180, 180)
        if crise is None or latitude is None or longitude is None:
            return Response({"error": "crise, latitude et longitude sont obligatoires."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = commune_code_from_point(Point(longitude, latitude, srid=4326))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        rayon = _flottant(request.query_params.get('rayon_m'), 1, terrain.RAYON_TOURNEE_MAX_M) or terrain.RAYON_TOURNEE_M
        return Response({"points": terrain.tournee(crise, get_active_environment(request), latitude, longitude, rayon)})

    @action(detail=False, methods=['post'], url_path='constat')
    def constat(self, request):
        """POST /api/habitations/constat/ -- un constat fait à pied, depuis l'application.

        Corps : `id` (identifiant tiré sur le téléphone : un renvoi ne crée jamais deux
        constats), `crise`, `statut_evaluation`, et soit `ban_id` (une adresse du référentiel ;
        `latitude`/`longitude` avec `position_corrigee` si le point a été replacé), soit
        `latitude`/`longitude` d'un point nouveau avec `description`. Facultatifs :
        `type_bien` (identifiant) ou `type_bien_libre` (ajouté au catalogue), `nature_degats`,
        `dangers`, `personne_sur_place`, `a_reloger`, `ouvrir_dossier`, `commentaire`,
        `constate_le` (heure du téléphone). Un point nouveau proche d'un bien du même type est
        PROPOSÉ au rapprochement, jamais fusionné."""
        from django.contrib.gis.geos import Point

        from . import evaluation_terrain as terrain
        from .habitations import commune_dans_zone_module
        from .models import AdresseBAN, ConstatTerrain, NatureDegatsHabitation
        from .views_adresses import _flottant

        try:
            identifiant = uuid.UUID(str(request.data.get('id')))
        except (TypeError, ValueError, AttributeError):
            return Response({"error": "id : identifiant (UUID) tiré sur le téléphone attendu."}, status=status.HTTP_400_BAD_REQUEST)
        deja = ConstatTerrain.objects.filter(pk=identifiant).select_related('habitation').first()
        if deja is not None:
            return Response({**HabitationSerializer(deja.habitation, context={'request': request}).data,
                             "constat": str(identifiant), "deja_recu": True, "rapprochements_proposes": 0})

        crise = Crisis.objects.filter(pk=request.data.get('crise') or None).first()
        if crise is None:
            return Response({"error": "crise est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        statut_evaluation = request.data.get('statut_evaluation')
        if statut_evaluation not in StatutEvaluationHabitation.values:
            return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
        nature = request.data.get('nature_degats') or NatureDegatsHabitation.pour_la_crise(crise)
        if nature and nature not in NatureDegatsHabitation.values:
            return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            nature = ""

        ban_id = (request.data.get('ban_id') or "").strip() or None
        # Un bien déjà référencé, sans adresse (une voiture vue la veille) : réévalué, pas doublé.
        existant = None
        if request.data.get('habitation'):
            try:
                existant = Habitation.objects.filter(pk=uuid.UUID(str(request.data['habitation'])), crise=crise,
                                                     fusionne_dans__isnull=True).first()
            except (TypeError, ValueError):
                existant = None
            if existant is None:
                return Response({"error": "Bien inconnu pour cette crise."}, status=status.HTTP_400_BAD_REQUEST)
            ban_id = existant.ban_id or ban_id
        latitude = _flottant(request.data.get('latitude'), -90, 90)
        longitude = _flottant(request.data.get('longitude'), -180, 180)
        lieu = Point(longitude, latitude, srid=4326) if latitude is not None and longitude is not None else None
        adresse_ban = AdresseBAN.objects.filter(pk=ban_id, retiree_le__isnull=True).first() if ban_id else None
        if ban_id and adresse_ban is None:
            return Response({"error": "Adresse inconnue du référentiel."}, status=status.HTTP_400_BAD_REQUEST)
        if adresse_ban is None and lieu is None and existant is None:
            return Response({"error": "ban_id, ou latitude et longitude d'un point nouveau."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = (existant.commune_code if existant else None) or (
            adresse_ban.commune_code if adresse_ban else commune_code_from_point(lieu))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        modules = list(ModuleDegatsCrise.objects.filter(crise=crise, institution=request.user.institution, actif=True)) \
            if getattr(request.user, 'institution', None) else []
        position = lieu or (adresse_ban.location if adresse_ban else existant.location)
        if modules and not any(commune_dans_zone_module(commune_code, position, m) for m in modules):
            raise PermissionDenied("Ce point est hors de la zone définie pour le suivi des dégâts.")
        try:
            type_bien = terrain.type_de_bien(request.data.get('type_bien'), request.data.get('type_bien_libre'), request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        environment = get_active_environment(request)
        constate_le = terrain.heure_du_constat(request.data.get('constate_le'))
        description = " ".join(str(request.data.get('description') or "").split())[:200]
        with transaction.atomic():
            nouveau = adresse_ban is None and existant is None
            habitation = existant or (None if nouveau else Habitation.objects.filter(
                crise=crise, environment=environment, ban_id=ban_id, fusionne_dans__isnull=True).first())
            if habitation is None:
                if nouveau:
                    libelle = " — ".join(p for p in ((type_bien.nom if type_bien else ""), description) if p) \
                        or f"Point sans adresse — {latitude:.5f}, {longitude:.5f}"
                else:
                    libelle = adresse_ban.libelle
                habitation = Habitation.objects.create(
                    crise=crise, environment=environment, location=position, commune_code=commune_code,
                    commune_nom=adresse_ban.commune_nom if adresse_ban else None, adresse=libelle, ban_id=ban_id,
                    parcelle_cadastrale=(adresse_ban.parcelles.split("|")[0] if adresse_ban and adresse_ban.parcelles else None),
                    type_bien=type_bien)
                HabitationHistorique.objects.create(
                    habitation=habitation, auteur=request.user, environment=environment,
                    evenement="Point ajouté sur le terrain" if nouveau else "Habitation pointée sur le terrain")
            if not nouveau and lieu is not None and request.data.get('position_corrigee'):
                habitation.location, habitation.position_corrigee = lieu, True
                HabitationHistorique.objects.create(habitation=habitation, auteur=request.user, environment=environment,
                                                    evenement="Position replacée sur le terrain (l'adresse ne change pas)")
            if type_bien is not None:
                habitation.type_bien = type_bien
            habitation.dangers = [d for d in (request.data.get('dangers') or []) if d in terrain.DANGERS]
            for champ in ('personne_sur_place', 'a_reloger'):
                if request.data.get(champ) is not None:
                    setattr(habitation, champ, bool(request.data.get(champ)))
            habitation.save(update_fields=['location', 'position_corrigee', 'type_bien', 'dangers', 'personne_sur_place',
                                           'a_reloger', 'modifie_le'])
            self._appliquer_le_constat(habitation, statut_evaluation, None, nature, request.data.get('commentaire'))
            Habitation.objects.filter(pk=habitation.pk).update(date_derniere_evaluation=constate_le)
            ConstatTerrain.objects.create(id=identifiant, crise=crise, habitation=habitation, auteur=request.user,
                                          constate_le=constate_le, statut_evaluation=statut_evaluation,
                                          nature_degats=nature or "", nouveau_bien=nouveau, environment=environment)
            if request.data.get('ouvrir_dossier') or habitation.a_reloger or habitation.personne_sur_place:
                _dossier_pour_habitation(habitation, request)
            propositions = terrain.proposer_rapprochements(habitation) if nouveau else []
        habitation.refresh_from_db()
        return Response({**HabitationSerializer(habitation, context={'request': request}).data,
                         "constat": str(identifiant), "deja_recu": False, "rapprochements_proposes": len(propositions)},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='constat-photo')
    def constat_photo(self, request):
        """POST /api/habitations/constat-photo/ (multipart : constat, fichier, commentaire) -- une
        photo prise pendant un constat. Elle vise le CONSTAT (identifiant tiré sur le téléphone),
        pas le bien : un point nouveau n'a de fiche qu'une fois son constat reçu. Même traitement
        que les photos de dossier : empreinte, position lue dans l'image et réservée."""
        from .models import ConstatTerrain

        try:
            identifiant = uuid.UUID(str(request.data.get('constat')))
        except (TypeError, ValueError):
            identifiant = None
        constat = ConstatTerrain.objects.select_related('habitation', 'crise').filter(pk=identifiant).first() if identifiant else None
        if constat is None:
            return Response({"error": "Constat inconnu : il doit être reçu avant ses photos."}, status=status.HTTP_404_NOT_FOUND)
        from . import evaluation_terrain as terrain
        if constat.auteur_id != request.user.id and not terrain.peut_evaluer(request, constat.habitation.commune_code, constat.crise):
            raise PermissionDenied("Cette photo ne peut être jointe que par l'auteur du constat ou la commune.")
        fichier = request.FILES.get('fichier')
        if fichier is None:
            return Response({"error": "fichier manquant."}, status=status.HTTP_400_BAD_REQUEST)
        document = Document.objects.create(fichier=fichier, auteur=request.user, habitation=constat.habitation,
                                           commentaire=" ".join(str(request.data.get('commentaire') or "").split())[:500],
                                           environment=constat.environment)
        try:
            with open(document.fichier.path, "rb") as flux:
                document.sha256 = hashlib.sha256(flux.read()).hexdigest()
            document.metadata_publiques, document.metadata_privees = extract_exif_metadata(document.fichier.path)
            document.save()
        except Exception:   # noqa: BLE001 - même tolérance que les photos de dossier
            _logger_sync.exception("Photo de constat : empreinte ou métadonnées illisibles")
        HabitationHistorique.objects.create(habitation=constat.habitation, auteur=request.user, environment=constat.environment,
                                            evenement="Photo ajoutée sur le terrain")
        audit_log(request=request, action_code="CREATION", objet_type="Document", objet_id=document.id,
                  crise=constat.crise, commentaire="Photo d'un constat de terrain")
        return Response({"id": str(document.id), "empreinte": document.sha256, "habitation": str(constat.habitation_id)},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path='secteur')
    def secteur(self, request):
        """GET /api/habitations/secteur/?crise=&latitude=&longitude=[&rayon_m=] -- ce que
        l'application embarque pour évaluer hors ligne autour d'un point : les adresses du
        référentiel, les biens déjà référencés de la crise, ses dossiers ouverts sur ces biens, et
        les cercles des personnes vulnérables (sans identité). Effacé du téléphone dès la
        synchronisation de ce qui y a été saisi (décision du 20/11/2026)."""
        import math

        from django.contrib.gis.geos import Point, Polygon

        from . import evaluation_terrain as terrain
        from .models import AdresseBAN, PersonneVulnerable
        from .views_adresses import _flottant

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        latitude = _flottant(request.query_params.get('latitude'), -90, 90)
        longitude = _flottant(request.query_params.get('longitude'), -180, 180)
        if crise is None or latitude is None or longitude is None:
            return Response({"error": "crise, latitude et longitude sont obligatoires."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = commune_code_from_point(Point(longitude, latitude, srid=4326))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        # 23/11/2026 : « un rayon plus large, réglable, jusqu'à 20 km — ou une zone prédéfinie :
        # mon territoire communal au maximum ». `perimetre=commune` : toute la commune du point.
        # Sinon un rayon, et pour un compte de mairie le rayon est rogné à sa commune : on
        # n'embarque pas des adresses qu'on n'a pas le droit d'évaluer.
        environment = get_active_environment(request)
        toute_la_commune = request.query_params.get('perimetre') == 'commune' and bool(commune_code)
        rogner = toute_la_commune or (not administre(request, crise) and bool(commune_code))
        adresses_qs = AdresseBAN.objects.filter(retiree_le__isnull=True)
        biens_qs = Habitation.objects.filter(crise=crise, environment=environment, fusionne_dans__isnull=True)
        if toute_la_commune:
            rayon = None
        else:
            rayon = _flottant(request.query_params.get('rayon_m'), 100, self.RAYON_SECTEUR_MAX_M) or self.RAYON_SECTEUR_M
            ecart_lat = rayon / 111_320
            ecart_lon = rayon / (111_320 * max(0.1, math.cos(math.radians(latitude))))
            emprise = Polygon.from_bbox((longitude - ecart_lon, latitude - ecart_lat, longitude + ecart_lon, latitude + ecart_lat))
            adresses_qs = adresses_qs.filter(location__within=emprise)
            biens_qs = biens_qs.filter(location__within=emprise)
        if rogner:
            adresses_qs = adresses_qs.filter(commune_code=commune_code)
            biens_qs = biens_qs.filter(commune_code=commune_code)
        adresses = [[a.ban_id, a.libelle, round(a.location.y, 6), round(a.location.x, 6)]
                    for a in adresses_qs[:self.ADRESSES_SECTEUR_MAX + 1]]
        tronque = len(adresses) > self.ADRESSES_SECTEUR_MAX
        adresses = adresses[:self.ADRESSES_SECTEUR_MAX]
        biens = list(biens_qs.select_related('type_bien'))
        dossiers = Dossier.objects.filter(crise=crise, environment=environment, habitation__in=biens).exclude(
            statut__in=[Dossier.Statut.RESOLU, Dossier.Statut.CLOTURE])
        cercles = []
        if commune_code:
            from . import secteurs_vulnerables
            personnes = list(PersonneVulnerable.objects.filter(commune_code=commune_code, actif=True, environment=environment))
            resultat = secteurs_vulnerables.secteurs(personnes, commune_code, environment, request)
            fiches = resultat.pop("_fiches")
            cercles = [f["geometry"]["coordinates"][0] for f in resultat["features"]]
            if fiches:
                audit_log(request=request, action_code="LECTURE", objet_type="PersonneVulnerable", objet_id=None,
                          exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=fiches,
                          commentaire=f"Secteur embarqué pour l'évaluation des dégâts, commune {commune_code} : {len(cercles)} cercle(s)")
        return Response({
            "crise": str(crise.id), "latitude": latitude, "longitude": longitude, "rayon_m": rayon or 0,
            "perimetre": "commune" if toute_la_commune else "rayon", "commune_code": commune_code or "",
            "limite_a_la_commune": rogner, "tronque": tronque,
            "genere_le": timezone.now().isoformat(),
            "adresses": adresses,
            "biens": [{"id": str(b.id), "ban_id": b.ban_id, "adresse": b.adresse, "latitude": round(b.location.y, 6),
                       "longitude": round(b.location.x, 6), "statut_evaluation": b.statut_evaluation,
                       "type_bien": b.type_bien.nom if b.type_bien else None, "position_corrigee": b.position_corrigee}
                      for b in biens],
            "dossiers": [{"id": str(d.id), "numero": d.numero, "titre": d.titre, "statut": d.statut,
                          "habitation": str(d.habitation_id)} for d in dossiers],
            "cercles": cercles,
        })

    #: Rayon embarqué par défaut et au plus (20 km depuis le 23/11/2026), et plafond d'adresses
    #: (une grande commune entière : Bordeaux compte quelque 40 000 adresses).
    RAYON_SECTEUR_M, RAYON_SECTEUR_MAX_M, ADRESSES_SECTEUR_MAX = 1000, 20000, 60000

    @action(detail=True, methods=['post'], url_path='rapprocher')
    def rapprocher(self, request, pk=None):
        """POST /api/habitations/<id>/rapprocher/ {autre} -- « c'est le même bien » : `autre` est
        rattaché à cette fiche, sans rien effacer."""
        from . import evaluation_terrain as terrain

        garde = self.get_object()
        self._refuser_si_non_accede(garde.commune_code, crise=garde.crise)
        autre = Habitation.objects.filter(pk=request.data.get('autre') or None, environment=garde.environment).first()
        if autre is None:
            return Response({"error": "autre : la fiche à rattacher."}, status=status.HTTP_400_BAD_REQUEST)
        self._refuser_si_non_accede(autre.commune_code, crise=autre.crise)
        try:
            terrain.rapprocher_a_la_main(garde, autre, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(HabitationSerializer(garde, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='separer')
    def separer(self, request, pk=None):
        """POST /api/habitations/<id>/separer/ -- deux biens rapprochés par erreur : cette fiche
        redevient un bien à part entière."""
        from . import evaluation_terrain as terrain

        rattache = self.get_object()
        self._refuser_si_non_accede(rattache.commune_code, crise=rattache.crise)
        try:
            terrain.separer(rattache, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(HabitationSerializer(rattache, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def evaluer(self, request, pk=None):
        """Pose statut_evaluation (obligatoire) et statut_chantier (optionnel, pertinent
        seulement si dégâts constatés) en un seul appel, avec traçabilité systématique dans
        l'historique -- plutôt qu'un simple PATCH, pour ne jamais perdre le "qui/quand" d'une
        évaluation terrain au profit d'un champ modifié en silence."""
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code, crise=habitation.crise)

        statut_evaluation = request.data.get('statut_evaluation')
        if statut_evaluation not in StatutEvaluationHabitation.values:
            return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
        statut_chantier = request.data.get('statut_chantier') or None
        if statut_chantier and statut_chantier not in StatutChantierHabitation.values:
            return Response({"error": "statut_chantier invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation in (StatutEvaluationHabitation.NON_EVALUEE, StatutEvaluationHabitation.PAS_DE_DEGATS):
            statut_chantier = None  # pas de chantier sans dégâts constatés
        # La cause du dommage (eau, feu, vent…) : le suivi sert pour tout sinistre. À défaut de
        # précision, celle que suggère le type de la crise ; aucune sans dégâts constatés.
        from .models import NatureDegatsHabitation
        nature = request.data.get('nature_degats')
        if nature is None:
            nature = habitation.nature_degats or NatureDegatsHabitation.pour_la_crise(habitation.crise)
        if nature and nature not in NatureDegatsHabitation.values:
            return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            nature = ""

        self._appliquer_le_constat(habitation, statut_evaluation, statut_chantier, nature,
                                   request.data.get('commentaire'))
        return Response(HabitationSerializer(habitation, context={'request': request}).data)

    def _appliquer_le_constat(self, habitation, statut_evaluation, statut_chantier, nature, commentaire,
                              constate_par=None):
        """Pose une évaluation DÉJÀ VÉRIFIÉE sur la fiche, avec sa trace. `constate_par` : l'
        intervenant dont on valide le pointage -- la commune qui valide reste celle qui évalue
        (`evalue_par`), l'historique dit de qui vient le constat."""
        request = self.request
        habitation.statut_evaluation = statut_evaluation
        habitation.statut_chantier = statut_chantier
        habitation.nature_degats = nature or ""
        habitation.evalue_par = request.user
        habitation.date_derniere_evaluation = timezone.now()
        habitation.save(update_fields=[
            'statut_evaluation', 'statut_chantier', 'nature_degats', 'evalue_par', 'date_derniere_evaluation', 'modifie_le',
        ])

        if commentaire:
            HabitationCommentaire.objects.create(
                habitation=habitation, auteur=constate_par or request.user, commentaire=commentaire,
                environment=habitation.environment,
            )

        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user,
            evenement=(f"Évaluation : {habitation.get_statut_evaluation_display()}"
                       + (f" ({habitation.get_nature_degats_display()})" if habitation.nature_degats else "")
                       + (f" — {habitation.get_statut_chantier_display()}" if statut_chantier else "")
                       + (f" — constat de terrain de {_nommer_pour(request)(constate_par)}, validé" if constate_par else ""))[:255],
            environment=habitation.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Habitation",
            objet_id=habitation.id,
            commentaire=f"Évaluation : {habitation.adresse} -> {statut_evaluation}",
        )

        if statut_evaluation in StatutEvaluationHabitation.avec_degats():
            _dossier_pour_habitation(habitation, request)

    # ── Pointage des intervenants : une proposition que la commune valide ──────────────────

    @staticmethod
    def _intervient_sur(user, crise) -> bool:
        """Membre, chef ou régulateur d'une équipe engagée sur cette crise (par une mission ou
        par une affectation directe)."""
        from .models import Team
        return Team.objects.filter(
            Q(members=user) | Q(leader=user) | Q(regulateur=user),
        ).filter(Q(missions__crise=crise) | Q(assigned_crises=crise)).exists()

    def _peut_valider(self, commune_code, crise) -> bool:
        """« Validé par du personnel municipal ou élu » : un compte de la collectivité qui gère
        la commune (ou l'administrateur). Une association délégataire pointe et évalue, par la
        délégation qu'elle a reçue, mais ne valide pas le pointage d'autrui."""
        from .habitations import institution_accede_commune
        return (get_effective_role(self.request) in (UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY)
                and institution_accede_commune(self.request, commune_code, crise=crise))

    def _decrire_pointage(self, pointage, validable=None) -> dict:
        nommer = _nommer_pour(self.request)
        return {
            "id": str(pointage.id), "a_valider": pointage.statut == StatutPointageTerrain.A_VALIDER,
            "statut": pointage.statut, "statut_libelle": pointage.get_statut_display(),
            "crise": str(pointage.crise_id), "adresse": pointage.adresse, "commune_nom": pointage.commune_nom,
            "latitude": pointage.location.y, "longitude": pointage.location.x,
            "statut_evaluation": pointage.statut_evaluation, "nature_degats": pointage.nature_degats,
            "commentaire": pointage.commentaire, "auteur": nommer(pointage.auteur),
            "le_mien": pointage.auteur_id == self.request.user.id,
            "date_creation": pointage.date_creation, "existante": pointage.habitation_id is not None,
            "habitation": str(pointage.habitation_id) if pointage.habitation_id else None,
            "motif_refus": pointage.motif_refus,
            "peut_valider": self._peut_valider(pointage.commune_code, pointage.crise) if validable is None else validable,
        }

    def _proposer_un_pointage(self, request, crise, environment, point, existante, adresse, ban_id, commune_code, commune_nom):
        from django.contrib.gis.measure import D
        # Revenir pointer la même maison complète sa proposition au lieu d'en empiler une autre.
        pointage = PointageTerrain.objects.filter(
            crise=crise, environment=environment, auteur=request.user, statut=StatutPointageTerrain.A_VALIDER,
            location__distance_lte=(point, D(m=self.RAYON_MEME_MAISON_M))).first()
        cree = pointage is None
        if cree:
            pointage = PointageTerrain.objects.create(
                crise=crise, environment=environment, auteur=request.user, location=point, habitation=existante,
                adresse=(existante.adresse if existante else adresse) or f"Sans adresse — {point.y:.5f}, {point.x:.5f}",
                ban_id=ban_id, commune_code=commune_code, commune_nom=commune_nom,
            )
            audit_log(request=request, action_code="CREATION", objet_type="PointageTerrain", objet_id=pointage.id,
                      commentaire="Pointage terrain proposé, à valider par la commune")
        erreur = self._noter_le_constat(pointage, request.data)
        if erreur:
            return erreur
        return Response(self._decrire_pointage(pointage, validable=False),
                        status=status.HTTP_202_ACCEPTED if cree else status.HTTP_200_OK)

    def _noter_le_constat(self, pointage, donnees):
        """Le constat proposé (état, cause, commentaire), s'il est donné. Rend une réponse
        d'erreur, ou None."""
        from .models import NatureDegatsHabitation
        champs = []
        if 'statut_evaluation' in donnees:
            if donnees['statut_evaluation'] not in StatutEvaluationHabitation.values:
                return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
            pointage.statut_evaluation = donnees['statut_evaluation']
            champs.append('statut_evaluation')
        if 'nature_degats' in donnees:
            nature = donnees['nature_degats'] or ""
            if nature and nature not in NatureDegatsHabitation.values:
                return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
            pointage.nature_degats = nature
            champs.append('nature_degats')
        if 'commentaire' in donnees:
            pointage.commentaire = " ".join(str(donnees['commentaire'] or "").split())[:1000]
            champs.append('commentaire')
        if pointage.statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            pointage.nature_degats = ""
        elif not pointage.nature_degats:
            pointage.nature_degats = NatureDegatsHabitation.pour_la_crise(pointage.crise) or ""
        if champs:
            pointage.save(update_fields=list({*champs, 'nature_degats'}))
        return None

    def _pointage(self, pointage_id):
        pointage = PointageTerrain.objects.select_related('crise', 'auteur', 'habitation').filter(
            pk=pointage_id, environment=get_active_environment(self.request)).first()
        if pointage is None:
            raise NotFound("Pointage introuvable.")
        return pointage

    @action(detail=False, methods=['get'], url_path='pointages')
    def pointages(self, request):
        """GET /api/habitations/pointages/?crise=&statut= -- pour la commune : les pointages de
        ses intervenants (à valider par défaut) ; pour un intervenant : les siens, pour savoir
        ce qu'ils sont devenus."""
        qs = PointageTerrain.objects.select_related('crise', 'auteur').filter(environment=get_active_environment(request))
        if request.query_params.get('crise'):
            qs = qs.filter(crise_id=request.query_params['crise'])
        statut = request.query_params.get('statut')
        if statut in StatutPointageTerrain.values:
            qs = qs.filter(statut=statut)
        droits, rendus = {}, []
        for pointage in qs[:500]:
            cle = (pointage.commune_code, pointage.crise_id)
            if cle not in droits:
                droits[cle] = self._peut_valider(pointage.commune_code, pointage.crise)
            if droits[cle] and (statut or pointage.statut == StatutPointageTerrain.A_VALIDER):
                rendus.append(self._decrire_pointage(pointage, validable=True))
            elif pointage.auteur_id == request.user.id:
                rendus.append(self._decrire_pointage(pointage, validable=droits[cle]))
        return Response(rendus)

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/constater')
    def constater(self, request, pointage_id=None):
        """L'intervenant dit ce qu'il constate sur la maison qu'il vient de pointer."""
        pointage = self._pointage(pointage_id)
        if pointage.auteur_id != request.user.id:
            raise PermissionDenied("Ce pointage n'est pas le vôtre.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité par la commune."}, status=status.HTTP_409_CONFLICT)
        erreur = self._noter_le_constat(pointage, request.data)
        return erreur or Response(self._decrire_pointage(pointage, validable=False))

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/valider')
    def valider_pointage(self, request, pointage_id=None):
        """La commune valide : le pointage devient une habitation (ou complète celle qui existe
        à cet endroit) et le constat devient son évaluation. Elle peut le corriger au passage
        (statut_evaluation, nature_degats, adresse)."""
        from django.contrib.gis.measure import D

        pointage = self._pointage(pointage_id)
        if not self._peut_valider(pointage.commune_code, pointage.crise):
            raise PermissionDenied("La validation d'un pointage revient au personnel ou aux élus de la commune.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité."}, status=status.HTTP_409_CONFLICT)
        if 'adresse' in request.data and " ".join(str(request.data['adresse'] or "").split()):
            pointage.adresse = " ".join(str(request.data['adresse']).split())[:300]
        erreur = self._noter_le_constat(pointage, {c: request.data[c] for c in ('statut_evaluation', 'nature_degats') if c in request.data})
        if erreur:
            return erreur

        deja = Habitation.objects.filter(crise=pointage.crise, environment=pointage.environment)
        habitation = pointage.habitation or (deja.filter(ban_id=pointage.ban_id).first() if pointage.ban_id else None) or (
            deja.filter(location__distance_lte=(pointage.location, D(m=self.RAYON_MEME_MAISON_M))).first())
        if habitation is None:
            habitation = Habitation.objects.create(
                crise=pointage.crise, environment=pointage.environment, location=pointage.location,
                commune_code=pointage.commune_code, commune_nom=pointage.commune_nom, adresse=pointage.adresse,
                ban_id=pointage.ban_id)
            HabitationHistorique.objects.create(
                habitation=habitation, auteur=request.user, environment=pointage.environment,
                evenement=f"Habitation pointée sur le terrain par {_nommer_pour(request)(pointage.auteur)}, validée"[:255])
        if pointage.statut_evaluation != StatutEvaluationHabitation.NON_EVALUEE or pointage.commentaire:
            self._appliquer_le_constat(
                habitation, pointage.statut_evaluation, habitation.statut_chantier
                if pointage.statut_evaluation in StatutEvaluationHabitation.avec_degats() else None,
                pointage.nature_degats, pointage.commentaire, constate_par=pointage.auteur)
        pointage.statut, pointage.habitation = StatutPointageTerrain.VALIDE, habitation
        pointage.traite_par, pointage.traite_le = request.user, timezone.now()
        pointage.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PointageTerrain", objet_id=pointage.id,
                  commentaire=f"Pointage terrain validé : {habitation.adresse}")
        return Response({"pointage": self._decrire_pointage(pointage, validable=True),
                         "habitation": HabitationSerializer(habitation, context={'request': request}).data})

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/refuser')
    def refuser_pointage(self, request, pointage_id=None):
        pointage = self._pointage(pointage_id)
        if not self._peut_valider(pointage.commune_code, pointage.crise):
            raise PermissionDenied("Le refus d'un pointage revient au personnel ou aux élus de la commune.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité."}, status=status.HTTP_409_CONFLICT)
        pointage.statut = StatutPointageTerrain.REFUSE
        pointage.motif_refus = " ".join(str(request.data.get('motif') or "").split())[:300]
        pointage.traite_par, pointage.traite_le = request.user, timezone.now()
        pointage.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PointageTerrain", objet_id=pointage.id,
                  commentaire="Pointage terrain refusé")
        return Response(self._decrire_pointage(pointage, validable=True))

    CHAMPS_RELEVE = (
        'surface_habitable_totale', 'surface_habitable_impactee',
        'surface_non_habitable_totale', 'surface_non_habitable_impactee',
    )

    @action(detail=True, methods=['post'])
    def releve(self, request, pk=None):
        """Relevé des surfaces (totales / impactées) et de la valeur du bien. Chaque relevé est
        une ligne d'historique avec les valeurs du moment : le référencement peut être complété
        en plusieurs passages au fil de la crise sans perdre les relevés précédents."""
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code, crise=habitation.crise)

        valeurs = {}
        for champ in self.CHAMPS_RELEVE:
            if champ not in request.data:
                continue
            brut = request.data.get(champ)
            if brut in (None, ''):
                valeurs[champ] = None
                continue
            try:
                valeurs[champ] = float(brut)
            except (TypeError, ValueError):
                return Response({"error": f"{champ} : nombre attendu."}, status=status.HTTP_400_BAD_REQUEST)
            if valeurs[champ] < 0:
                return Response({"error": f"{champ} : valeur négative."}, status=status.HTTP_400_BAD_REQUEST)

        if 'valeur_estimee' in request.data:
            brut = request.data.get('valeur_estimee')
            if brut in (None, ''):
                valeurs['valeur_estimee'] = None
            else:
                try:
                    valeurs['valeur_estimee'] = Decimal(str(brut)).quantize(Decimal('0.01'))
                except (InvalidOperation, ValueError):
                    return Response({"error": "valeur_estimee : nombre attendu."}, status=status.HTTP_400_BAD_REQUEST)
                if valeurs['valeur_estimee'] < 0:
                    return Response({"error": "valeur_estimee : valeur négative."}, status=status.HTTP_400_BAD_REQUEST)
            valeurs['valeur_source'] = (request.data.get('valeur_source') or '').strip()[:40] or (
                "Saisie manuelle" if valeurs['valeur_estimee'] is not None else None
            )

        if not valeurs:
            return Response({"error": "Aucune valeur à enregistrer."}, status=status.HTTP_400_BAD_REQUEST)

        for prefixe in ('surface_habitable', 'surface_non_habitable'):
            totale = valeurs.get(f'{prefixe}_totale', getattr(habitation, f'{prefixe}_totale'))
            impactee = valeurs.get(f'{prefixe}_impactee', getattr(habitation, f'{prefixe}_impactee'))
            if totale is not None and impactee is not None and impactee > totale:
                libelle = "habitable" if prefixe == 'surface_habitable' else "non habitable"
                return Response(
                    {"error": f"La surface {libelle} impactée dépasse la surface {libelle} totale."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        for champ, valeur in valeurs.items():
            setattr(habitation, champ, valeur)
        habitation.save(update_fields=[*valeurs.keys(), 'modifie_le'])

        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user, evenement="Relevé des surfaces et de la valeur",
            commentaire=_resume_releve(habitation), environment=habitation.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Habitation", objet_id=habitation.id,
            commentaire=f"Relevé : {habitation.adresse}",
        )
        return Response(HabitationSerializer(habitation, context={'request': request}).data)

    @action(detail=True, methods=['get'])
    def dvf(self, request, pk=None):
        """Valeurs foncières indicatives (voir core/dvf.py) : prix médian communal, ventes de la
        parcelle, valeur indicative si la surface habitable totale est connue."""
        from .dvf import estimation_habitation
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code)
        return Response(estimation_habitation(habitation))

    @action(detail=False, methods=['get'], url_path='prix-dvf')
    def prix_dvf(self, request):
        """Prix médian au m² d'une commune (DVF), rappel communal du référencement."""
        from .dvf import prix_commune
        commune_code = (request.query_params.get('commune_code') or '').strip()
        if not commune_code:
            return Response({"error": "commune_code est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(prix_commune(commune_code))

    @action(detail=False, methods=['get'], url_path='export-csv')
    def export_csv(self, request):
        """Adresses impactées d'une crise (dégâts constatés ou surface impactée), en CSV pour un
        tableur. `toutes=1` : toutes les adresses référencées de la crise. Limité aux communes
        que l'appelant gère (même règle que la modification)."""
        from .habitations import institution_accede_commune

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        if crise is None:
            return Response({"error": "crise est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        qs = Habitation.objects.filter(crise=crise, environment=get_active_environment(request),
                                       fusionne_dans__isnull=True).select_related('zone')
        commune_code = request.query_params.get('commune_code')
        if commune_code:
            qs = qs.filter(commune_code=commune_code)
        if request.query_params.get('toutes') != '1':
            qs = qs.filter(
                Q(statut_evaluation__in=list(StatutEvaluationHabitation.avec_degats()))
                | Q(surface_habitable_impactee__gt=0) | Q(surface_non_habitable_impactee__gt=0)
            )

        acces = {}
        lignes = []
        for h in qs.order_by('commune_code', 'id'):
            if h.commune_code not in acces:
                acces[h.commune_code] = institution_accede_commune(request, h.commune_code)
            if acces[h.commune_code]:
                lignes.append(h)
        if not lignes and not any(acces.values()) and acces:
            raise PermissionDenied("Vous ne gérez aucune des communes de cette crise.")

        sortie = io.StringIO()
        sortie.write('\ufeff')   # Excel reconnaît l'UTF-8
        ecrivain = _CsvSansFormule(sortie, delimiter=';')
        ecrivain.writerow([
            "Adresse", "Commune", "Code INSEE", "Zone", "Parcelle cadastrale", "Latitude", "Longitude",
            "Évaluation", "Chantier", "Surface habitable totale (m²)", "Surface habitable impactée (m²)",
            "Surface non habitable totale (m²)", "Surface non habitable impactée (m²)",
            "Valeur indicative (€)", "Source de la valeur", "Dernière évaluation",
        ])
        for h in sorted(lignes, key=lambda x: (x.commune_code or '', x.adresse or '')):
            ecrivain.writerow([
                h.adresse, h.commune_nom or '', h.commune_code or '', h.zone.nom if h.zone else '',
                h.parcelle_cadastrale or '',
                f"{h.location.y:.6f}" if h.location else '', f"{h.location.x:.6f}" if h.location else '',
                h.get_statut_evaluation_display(), h.get_statut_chantier_display() if h.statut_chantier else '',
                *(_nombre_fr(getattr(h, c)) for c in self.CHAMPS_RELEVE),
                _nombre_fr(h.valeur_estimee), h.valeur_source or '',
                timezone.localtime(h.date_derniere_evaluation).strftime('%d/%m/%Y %H:%M') if h.date_derniere_evaluation else '',
            ])

        audit_log(
            request=request, action_code="EXPORT", objet_type="Habitation", objet_id=None,
            crise=crise, exposition=AuditLog.Exposition.EXPORT, objets_ids=[h.id for h in lignes],
            commentaire=f"Export CSV des adresses {'référencées' if request.query_params.get('toutes') == '1' else 'impactées'} "
                        f"de la crise « {crise.name} » : {len(lignes)} ligne(s)",
        )
        reponse = HttpResponse(sortie.getvalue(), content_type="text/csv; charset=utf-8")
        reponse['Content-Disposition'] = f'attachment; filename="adresses-impactees-{timezone.localdate():%Y%m%d}.csv"'
        return reponse

    @action(detail=False, methods=['post'], url_path='estimation-ban')
    def estimation_ban(self, request):
        """Référence automatiquement toutes les adresses d'UNE commune via la BAN (voir
        habitations.scanner_ban_commune) -- pas de CSV nécessaire. Périmètre plafonné à cette
        commune quoi qu'il arrive ; si `crise` est fournie et a une zone dessinée
        (Crisis.zone_secteurs), elle restreint encore le résultat. `zone` (optionnelle) désigne
        une Zone nommée du catalogue de l'institution (ex: "Quartier Nord") pour restreindre
        encore À L'INTÉRIEUR de la commune -- les deux se combinent, aucune n'élargit jamais."""
        from .habitations import commune_dans_zone_module, perimetre_scan, scanner_ban_commune

        commune_code = (request.data.get('commune_code') or '').strip()
        if not commune_code:
            return Response({"error": "commune_code est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        crise_id = request.data.get('crise')
        if not crise_id:
            return Response({"error": "crise est obligatoire : le module d'estimation des dégâts est activé par crise."}, status=status.HTTP_400_BAD_REQUEST)
        environment = get_active_environment(request)
        crise = Crisis.objects.filter(pk=crise_id, environment=environment).first()
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        self._refuser_si_non_accede(commune_code, crise=crise)

        module = ModuleDegatsCrise.objects.filter(
            crise=crise, institution=request.user.institution, actif=True,
        ).first()
        if module and not commune_dans_zone_module(commune_code, None, module):
            return Response(
                {"error": "Cette commune est hors de la zone définie pour le module d'estimation des dégâts."},
                status=status.HTTP_403_FORBIDDEN,
            )

        zone = None
        zone_id = request.data.get('zone')
        if zone_id:
            zone = Zone.objects.filter(pk=zone_id, environment=environment).first()
            if zone is None:
                return Response({"error": "Zone introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        limite = perimetre_scan(crise, zone)

        # Option : ne garder que les adresses situées dans les zones de débordement officielles
        # Géorisques (demande utilisateur du 20/10/2026) -- se combine avec les autres filtres.
        couche_georisques = (request.data.get('georisques') or '').strip()
        libelle_georisques = None
        if couche_georisques:
            from .habitations import COUCHES_DEBORDEMENT_GEORISQUES, zones_georisques
            libelle_georisques = COUCHES_DEBORDEMENT_GEORISQUES.get(couche_georisques)
            if libelle_georisques is None:
                return Response({"error": "Scénario Géorisques inconnu."}, status=status.HTTP_400_BAD_REQUEST)
            zones = zones_georisques(commune_code, couche_georisques)
            if zones["erreur"]:
                return Response({"error": zones["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)
            if zones["polygone"] is None:
                return Response(
                    {"error": "Aucune zone de débordement Géorisques sur cette commune : les zones officielles "
                              "ne couvrent que les Territoires à Risque Important d'Inondation (TRI). "
                              "Relancez sans ce filtre."},
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )
            limite = zones["polygone"] if limite is None else limite.intersection(zones["polygone"])

        resultat = scanner_ban_commune(commune_code, polygone_limite=limite)
        if resultat["erreur"]:
            return Response({"error": resultat["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)

        from django.contrib.gis.geos import Point

        # Déjà référencées POUR CETTE CRISE, dans cette zone (22/12/2026) : le relevé d'une crise
        # passée, ou un essai en démonstration, laissait la crise réelle sans aucune habitation.
        deja_connus = set(
            Habitation.objects.filter(commune_code=commune_code, ban_id__isnull=False,
                                      crise=crise, environment=environment)
            .values_list('ban_id', flat=True)
        )
        nouvelles = []
        for adresse in resultat["adresses"]:
            if adresse["ban_id"] and adresse["ban_id"] in deja_connus:
                continue  # déjà référencée lors d'un précédent scan -- pas de doublon
            if adresse["ban_id"]:
                deja_connus.add(adresse["ban_id"])
            nouvelles.append(Habitation(
                adresse=adresse["adresse"],
                location=Point(adresse["lon"], adresse["lat"], srid=4326),
                commune_code=commune_code,
                parcelle_cadastrale=adresse["parcelle_cadastrale"],
                ban_id=adresse["ban_id"],
                crise=crise,
                zone=zone,
                environment=environment,
            ))
        # En une transaction et par lots : des milliers de lignes écrites une à une tenaient la
        # requête, et une coupure en laissait la moitié.
        with transaction.atomic():
            Habitation.objects.bulk_create(nouvelles, batch_size=500)
        creees = len(nouvelles)

        audit_log(
            request=request, action_code="IMPORT_LISTE", objet_type="Habitation", objet_id=None,
            commentaire=(
                f"Estimation BAN commune {commune_code}"
                + (f" (zones Géorisques : {libelle_georisques})" if libelle_georisques else "")
                + f" : {creees} habitation(s) créée(s) sur "
                f"{len(resultat['adresses'])} adresse(s) trouvée(s) ({resultat['voies_totales']} voie(s), "
                f"{resultat['voies_en_echec']} en échec)"
            ),
        )
        return Response({
            "creees": creees,
            "adresses_trouvees": len(resultat["adresses"]),
            "voies_totales": resultat["voies_totales"],
            "voies_en_echec": resultat["voies_en_echec"],
            "filtre_georisques": libelle_georisques,
        })


class HabitationCommentaireViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Fil d'échange régulateur <-> propriétaire/locataire -- accès en lecture/écriture
    conditionné soit à la délégation sur la commune (agent), soit à un rattachement ACCEPTE
    pour cette habitation précise (particulier/entreprise), voir _accede."""

    queryset = HabitationCommentaire.objects.select_related('auteur', 'habitation').all()
    serializer_class = HabitationCommentaireSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ['habitation']
    # Un fil d'échange se lit et se complète (22/12/2026) : chacun modifiait ou supprimait les
    # messages de l'autre, et déplaçait un message vers une autre habitation.
    http_method_names = ['get', 'post', 'head', 'options']

    def _accede(self, habitation):
        from .habitations import institution_accede_commune
        if institution_accede_commune(self.request, habitation.commune_code):
            return True
        return RattachementHabitation.objects.filter(
            habitation=habitation, utilisateur=self.request.user,
            statut=StatutRattachementHabitation.ACCEPTE,
        ).exists()

    def get_queryset(self):
        qs = super().get_queryset()
        habitation_id = self.request.query_params.get('habitation')
        if not habitation_id:
            return qs.none()
        habitation = get_object_or_404(Habitation, pk=habitation_id)
        if not self._accede(habitation):
            return qs.none()
        return qs.filter(habitation=habitation)

    def perform_create(self, serializer):
        habitation = serializer.validated_data.get('habitation')
        if not self._accede(habitation):
            raise PermissionDenied("Vous n'avez pas accès à cette habitation.")
        serializer.save(auteur=self.request.user, environment=get_active_environment(self.request))


class HabitationHistoriqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Chronologie d'un bien, écrite par le serveur seul, lue par qui accède au bien
    (22/12/2026 : tout compte connecté la lisait et la réécrivait)."""
    queryset = HabitationHistorique.objects.select_related('auteur').all()
    serializer_class = HabitationHistoriqueSerializer
    filterset_fields = ['habitation']

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        rattachees = RattachementHabitation.objects.filter(
            utilisateur=self.request.user, statut=StatutRattachementHabitation.ACCEPTE).values('habitation_id')
        visible = Q(habitation_id__in=rattachees)
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            visible |= Q(habitation__in=_habitations_de_ma_zone(self.request))
        return qs.filter(visible)


class RattachementHabitationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Demande de rattachement propriétaire/locataire -- création en libre-service, SANS compte
    obligatoire (voir RattachementHabitation.__doc__), suivi ensuite par magic-link ou compte
    classique une fois acceptée."""

    queryset = RattachementHabitation.objects.select_related('habitation', 'utilisateur', 'traite_par').all()
    serializer_class = RattachementHabitationSerializer
    # Ni modification ni suppression (22/12/2026) : le demandeur déplaçait son rattachement
    # ACCEPTÉ vers une autre habitation par un simple PATCH. Une demande se dépose, puis la
    # commune l'accepte ou la refuse ; aucun écran ne fait autre chose.
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        from .habitations import institution_accede_commune
        qs = super().get_queryset()
        habitation_id = self.request.query_params.get('habitation')
        if habitation_id:
            qs = qs.filter(habitation_id=habitation_id)
        if admin_sans_filtre(self.request, self):
            return qs
        mes_communes = [
            h.commune_code for h in Habitation.objects.filter(
                pk__in=qs.values_list('habitation_id', flat=True)
            ).distinct()
            if institution_accede_commune(self.request, h.commune_code, crise=h.crise)
        ]
        return qs.filter(
            Q(habitation__commune_code__in=mes_communes) | Q(utilisateur=self.request.user)
        )

    def perform_create(self, serializer):
        email = (serializer.validated_data.get('email_demandeur') or '').strip().lower()
        if not email:
            raise ValidationError({"email_demandeur": "Obligatoire."})
        utilisateur = self.request.user if self.request.user.is_authenticated else None
        statut_existant = RattachementHabitation.objects.filter(
            habitation=serializer.validated_data.get('habitation'),
            # email_demandeur chiffré (voir core/crypto_fields.py) -- recherche exacte par
            # index aveugle.
            email_demandeur_bidx=blind_index(email),
            type_lien=serializer.validated_data.get('type_lien'),
            statut=StatutRattachementHabitation.EN_ATTENTE,
        ).exists()
        if statut_existant:
            raise ValidationError("Une demande identique est déjà en attente de traitement.")
        rattachement = serializer.save(
            utilisateur=utilisateur, email_demandeur=email,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="RattachementHabitation",
            objet_id=rattachement.id,
            commentaire=f"Demande de rattachement {rattachement.type_lien} : {email} -> {rattachement.habitation.adresse}",
        )
        self._prevenir_la_commune(rattachement)

    def _prevenir_la_commune(self, rattachement):
        """La demande attendait sans que personne le sache (31/12/2026). Sans nom, adresse ni
        courriel : la notification peut s'afficher sur un écran verrouillé."""
        from .circuit_eau import MARQUE_ESSAI
        from .contacts_mairie import contacts_de_la_mairie
        from .notifications_application import prevenir
        habitation = rattachement.habitation
        essai = f"{MARQUE_ESSAI} " if habitation.crise_id and habitation.crise.essai else ""
        try:
            for utilisateur, mairie in contacts_de_la_mairie(habitation.commune_code, rattachement.environment,
                                                             sauf=rattachement.utilisateur):
                prevenir(utilisateur, f"{essai}Rattachement à une habitation à valider",
                         f"Une personne se déclare {rattachement.get_type_lien_display().lower()} d'une habitation "
                         "de votre commune : acceptez ou refusez sa demande sur la fiche de l'habitation.",
                         lien=f"/referencement-degats?commune={habitation.commune_code}"
                              + (f"&crise={habitation.crise_id}" if habitation.crise_id else ""), institution=mairie,
                         crise=habitation.crise, environment=rattachement.environment)
        except Exception:  # noqa: BLE001 -- la demande est enregistrée
            _logger_sync.exception("Commune non prévenue du rattachement %s", rattachement.pk)

    def _prevenir_le_demandeur(self, rattachement):
        """En plus du courriel, pour qui a un compte."""
        from .notifications_application import prevenir
        if rattachement.utilisateur is None:
            return
        accepte = rattachement.statut == StatutRattachementHabitation.ACCEPTE
        prevenir(rattachement.utilisateur,
                 "Rattachement à une habitation accepté" if accepte else "Rattachement à une habitation refusé",
                 "La commune a accepté votre demande. Vous pouvez suivre l'état de l'habitation." if accepte
                 else "La commune n'a pas accepté votre demande. Le courriel reçu en donne le motif s'il a été indiqué.",
                 lien=f"/habitation-suivi/{rattachement.habitation_id}" if accepte else "",
                 crise=rattachement.habitation.crise, environment=rattachement.environment)

    def _traiter(self, request, pk, accepter: bool):
        from .habitations import institution_accede_commune
        rattachement = self.get_object()
        if not institution_accede_commune(request, rattachement.habitation.commune_code, crise=rattachement.habitation.crise):
            raise PermissionDenied("Vous n'avez pas de délégation pour gérer cette commune.")
        if rattachement.statut != StatutRattachementHabitation.EN_ATTENTE:
            return Response({"error": "Cette demande a déjà été traitée."}, status=status.HTTP_400_BAD_REQUEST)

        rattachement.statut = StatutRattachementHabitation.ACCEPTE if accepter else StatutRattachementHabitation.REFUSE
        rattachement.traite_par = request.user
        rattachement.date_traitement = timezone.now()
        if not accepter:
            rattachement.motif_refus = request.data.get('motif_refus') or None
        rattachement.save(update_fields=['statut', 'traite_par', 'date_traitement', 'motif_refus'])

        # L'institution qui TRAITE ce rattachement (voir institution_accede_commune ci-dessus,
        # qui a déjà vérifié que request.user.institution a bien les droits -- direct ou par
        # délégation -- sur cette commune) : jamais spéculatif, c'est la même institution que
        # le contrôle d'accès vient de valider.
        institution = getattr(request.user, 'institution', None)

        if accepter:
            utilisateur = rattachement.utilisateur
            if utilisateur is None:
                # Compare directement les deux index aveugles déjà calculés (même clé HMAC,
                # voir core/crypto_fields.py) -- évite de recalculer celui de email_demandeur.
                utilisateur = User.objects.filter(email_bidx=rattachement.email_demandeur_bidx).first()
            if utilisateur is None:
                # Le prénom est un CHAMP depuis le 11/11/2026 ; voir
                # RattachementHabitation.noms_pour_compte pour le repli des demandes
                # antérieures, qui n'en ont pas.
                prenom, patronyme = rattachement.noms_pour_compte
                utilisateur = User.objects.create_user(
                    username=rattachement.email_demandeur, email=rattachement.email_demandeur,
                    password=None, first_name=prenom, last_name=patronyme,
                    phone_number=rattachement.telephone_demandeur or None,
                    type=UserRole.SIMPLE_USER, is_active=True,
                )
            rattachement.utilisateur = utilisateur
            rattachement.save(update_fields=['utilisateur'])

            dossier = _dossier_pour_habitation(rattachement.habitation, request)
            populate_dossier_participants_and_notify(
                dossier, demandeur=utilisateur,
                notification_titre="Rattachement accepté sur un dossier dégâts",
                notification_message=(
                    f"Le rattachement de {rattachement.identite_demandeur} "
                    f"({rattachement.get_type_lien_display()}) "
                    f"à « {rattachement.habitation.adresse} » a été accepté : le dossier {dossier.numero} "
                    "nécessite une affectation."
                ),
            )

            suivi_link = build_magic_link(
                request, utilisateur, "magic-login", next_url=f"/habitation-suivi/{rattachement.habitation.id}",
                destinataire=rattachement.email_demandeur,
            )
            try:
                send_branded_mail_env_aware(
                    request, institution,
                    subject="Votre rattachement à une habitation a été accepté",
                    message=(
                        f"Bonjour {rattachement.salutation_demandeur},\n\n"
                        f"Votre demande de rattachement ({rattachement.get_type_lien_display()}) à "
                        f"l'habitation « {rattachement.habitation.adresse} » a été acceptée.\n\n"
                        f"Vous pouvez suivre son état et échanger avec le référent en charge du dossier ici :\n{suivi_link}\n\n"
                        "{signature}"
                    ),
                    recipient_list=[rattachement.email_demandeur],
                    fail_silently=True,
                )
            except Exception:
                pass
        else:
            try:
                send_branded_mail_env_aware(
                    request, institution,
                    subject="Votre demande de rattachement n'a pas été acceptée",
                    message=(
                        f"Bonjour {rattachement.salutation_demandeur},\n\n"
                        f"Votre demande de rattachement ({rattachement.get_type_lien_display()}) à "
                        f"l'habitation « {rattachement.habitation.adresse} » n'a pas été acceptée."
                        + (f"\n\nMotif : {rattachement.motif_refus}" if rattachement.motif_refus else "")
                        + "\n\n{signature}"
                    ),
                    recipient_list=[rattachement.email_demandeur],
                    fail_silently=True,
                )
            except Exception:
                pass

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="RattachementHabitation",
            objet_id=rattachement.id,
            commentaire=f"Rattachement {'accepté' if accepter else 'refusé'} : {rattachement.email_demandeur}",
        )
        self._prevenir_le_demandeur(rattachement)
        return Response(RattachementHabitationSerializer(rattachement, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def accepter(self, request, pk=None):
        return self._traiter(request, pk, accepter=True)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        return self._traiter(request, pk, accepter=False)

    @action(detail=True, methods=['get'])
    def preview(self, request, pk=None):
        from .habitations import institution_accede_commune
        rattachement = self.get_object()
        if not rattachement.justificatif:
            return Response(status=404)
        accede = institution_accede_commune(
            request, rattachement.habitation.commune_code, crise=rattachement.habitation.crise,
        ) or (request.user.is_authenticated and rattachement.utilisateur_id == request.user.id)
        if not accede:
            return Response(status=403)
        return FileResponse(open(rattachement.justificatif.path, "rb"))


class DossierRelogementViewSet(AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py
    """Suivi des familles à reloger après une crise.

    Pendant de la page « Logement intervenants », pour les sinistrés cette fois. Demande de
    Sylvain du 12/11/2026 : suivre « tout ce qui est nécessaire pour assurer le suivi de
    personnes ayant bénéficié d'un relogement », et pouvoir en tirer un bilan.

    **Les données les plus sensibles du produit.** Des personnes sinistrées, nommées, avec
    l'adresse où elles dorment et des notes d'accompagnement social. Trois conséquences :

    - tout ce qui est nominatif est chiffré au repos (voir les modèles) ;
    - la lecture est réservée aux acteurs institutionnels, et bornée aux crises où leur
      institution est impliquée. Un acteur d'une autre crise n'a pas à lire ces fiches ;
    - l'ouverture d'une fiche est tracée comme le reste (AuditTraceMiddleware). On doit
      pouvoir répondre à « qui a consulté les coordonnées de cette famille ».
    """

    queryset = DossierRelogement.objects.select_related(
        "crise", "institution", "demande", "habitation",
    ).prefetch_related("solutions").all()
    serializer_class = DossierRelogementSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Les crises où l'institution de l'appelant est impliquée, au sens déjà retenu
        # ailleurs : son institution suit le dossier, ou elle a une équipe sur la crise.
        institutions = list(institutions_visibles(self.request))
        return qs.filter(
            Q(institution_id__in=institutions)
            | Q(crise__assigned_teams__institution_id__in=institutions)
        ).distinct()

    def _peut_ecrire(self, dossier) -> bool:
        """Écrire sur un dossier de relogement : son institution, ou l'administrateur (réel, ou de
        formation sur un dossier de formation). Les autres structures de la crise le lisent
        seulement (23/12/2026) : notes d'accompagnement et coordonnées d'une famille ne se
        corrigent pas depuis une autre collectivité."""
        if administre(self.request, dossier):
            return True
        return dossier.institution_id is not None and dossier.institution_id in role_crise.institutions_de(self.request)

    def _exiger_ecriture(self, dossier):
        if not self._peut_ecrire(dossier):
            raise PermissionDenied("Seule l'institution qui suit ce dossier peut le modifier.")

    def perform_create(self, serializer):
        # L'institution n'est pas prise du client : c'est celle de l'appelant, sauf à être
        # administrateur. Sinon n'importe qui pourrait déposer un dossier au nom d'une autre
        # collectivité, et le faire disparaître de sa propre liste.
        # 23/12/2026 : l'institution de travail d'abord (et non un rattachement pris au hasard),
        # jamais celle du client pour qui n'a aucun rattachement, et une crise de la zone où l'on
        # travaille, que l'appelant peut lire.
        environnement = get_active_environment(self.request)
        institution = serializer.validated_data.get("institution")
        if institution is None or not administre(self.request):
            miennes = role_crise.institutions_de(self.request)
            if not miennes:
                raise PermissionDenied("Un dossier de relogement s'ouvre au nom de votre institution.")
            prefere = getattr(self.request.user, "institution_id", None)
            choisie = institution.id if institution is not None and institution.id in miennes else (
                prefere if prefere in miennes else miennes[0])
            institution = Institution.objects.get(pk=choisie)
        crise = serializer.validated_data.get("crise")
        if crise is not None and getattr(crise, "environment", environnement) != environnement:
            raise ValidationError({"crise": "Cette crise n'est pas dans la zone où vous travaillez."})
        if crise is not None and not administre(self.request) and not (
                role_crise.est_membre(self.request, crise)
                or crise.assigned_teams.filter(institution_id=institution.id).exists()):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        dossier = serializer.save(
            institution=institution, cree_par=self.request.user,
            environment=environnement,
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DossierRelogement",
            objet_id=dossier.id, crise=dossier.crise,
            commentaire=(f"Dossier de relogement ouvert : {dossier.nombre_personnes} "
                         f"personne(s)"),
        )

    def perform_update(self, serializer):
        self._exiger_ecriture(serializer.instance)
        # L'institution et la crise d'un dossier ne changent plus après son ouverture
        # (23/12/2026) : les changer le ferait sortir de la liste de qui le suit.
        for champ in ("institution", "crise"):
            if champ in serializer.validated_data and serializer.validated_data[champ] != getattr(serializer.instance, champ):
                raise ValidationError({champ: "Ne se change pas après l'ouverture du dossier."})
        dossier = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="DossierRelogement", objet_id=dossier.id, crise=dossier.crise,
            commentaire=f"Dossier de relogement mis à jour ({dossier.get_statut_display()})",
        )

    def perform_destroy(self, instance):
        # Suppression : institution du dossier ou administrateur, et toujours tracée (23/12/2026).
        self._exiger_ecriture(instance)
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="DossierRelogement",
            objet_id=instance.id, crise=instance.crise,
            commentaire=f"Dossier de relogement supprimé ({instance.nombre_personnes} personne(s))",
        )
        instance.delete()

    @action(detail=True, methods=["post"], url_path="ajouter-solution")
    def ajouter_solution(self, request, pk=None):
        """Enregistre un nouvel hébergement pour ce foyer, et clôt le précédent.

        **Une ligne de plus, jamais une mise à jour en place.** Un foyer passe du gymnase à
        l'hôtel puis au logement communal : écraser la ligne précédente effacerait le parcours,
        c'est-à-dire exactement ce que le bilan de fin de crise demande.

        La solution en cours est close automatiquement à la veille de la nouvelle : laisser
        deux hébergements ouverts pour la même famille ferait compter deux fois la même ligne
        dans la synthèse, et personne ne saurait où elle dort."""
        dossier = self.get_object()
        self._exiger_ecriture(dossier)   # 23/12/2026 : lecture seule pour les autres structures
        serializer = SolutionRelogementSerializer(
            data={**request.data, "dossier_relogement": str(dossier.id)},
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)

        nouvelle_debut = serializer.validated_data["date_debut"]
        courante = dossier.solution_courante
        if courante is not None:
            # `max` et non la date brute : une solution saisie en retard peut commencer AVANT
            # celle qui est ouverte, et la clore à une date antérieure à son propre début
            # produirait un hébergement de durée négative dans le parcours.
            courante.date_fin_effective = max(nouvelle_debut, courante.date_debut)
            if not courante.motif_fin:
                courante.motif_fin = "Remplacée par une nouvelle solution"
            courante.save(update_fields=["date_fin_effective", "motif_fin"])

        solution = serializer.save(
            cree_par=request.user, environment=get_active_environment(request),
        )

        # Le statut du dossier suit la solution : une famille qui entre dans un bail n'est plus
        # « en recherche », et le laisser à la main produirait des listes fausses au premier
        # oubli.
        if solution.type_solution == TypeSolutionRelogement.DEFINITIVE:
            dossier.statut = (
                StatutDossierRelogement.RETOUR_DOMICILE
                if solution.titre_occupation == TitreOccupation.RETOUR
                else StatutDossierRelogement.RELOGEE
            )
        else:
            dossier.statut = StatutDossierRelogement.HEBERGE
        dossier.save(update_fields=["statut"])

        audit_log(
            request=request, action_code="CREATION", objet_type="SolutionRelogement",
            objet_id=solution.id, crise=dossier.crise,
            commentaire=(f"Hébergement enregistré : {solution.get_type_solution_display()} "
                         f"({solution.get_titre_occupation_display()})"),
        )
        dossier.refresh_from_db()
        return Response(
            DossierRelogementSerializer(
                dossier, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="cloturer-solution")
    def cloturer_solution(self, request, pk=None):
        """Marque la fin effective de l'hébergement en cours, sans en ouvrir un autre.

        Le foyer repasse « en recherche » : il n'a plus de solution, et c'est le chiffre que
        la page doit faire remonter en haut."""
        dossier = self.get_object()
        self._exiger_ecriture(dossier)   # 23/12/2026 : lecture seule pour les autres structures
        courante = dossier.solution_courante
        if courante is None:
            return Response({"error": "Ce foyer n'a aucun hébergement en cours."},
                            status=status.HTTP_400_BAD_REQUEST)

        brute = request.data.get("date_fin_effective")
        try:
            fin = datetime.date.fromisoformat(str(brute)) if brute else timezone.localdate()
        except (TypeError, ValueError):
            return Response({"error": "Date de fin illisible."},
                            status=status.HTTP_400_BAD_REQUEST)

        courante.date_fin_effective = fin
        courante.motif_fin = (request.data.get("motif_fin") or "").strip()
        courante.save(update_fields=["date_fin_effective", "motif_fin"])

        # Une solution DÉFINITIVE close ne renvoie pas le foyer « en recherche » : s'il est
        # parti de lui-même, le dossier se clôt ; sinon c'est une rupture, à dire.
        if dossier.statut not in (StatutDossierRelogement.RELOGEE,
                                  StatutDossierRelogement.RETOUR_DOMICILE):
            dossier.statut = StatutDossierRelogement.EN_RECHERCHE
            dossier.save(update_fields=["statut"])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="SolutionRelogement",
            objet_id=courante.id, crise=dossier.crise,
            commentaire=f"Hébergement clos le {fin}" + (
                f" — {courante.motif_fin}" if courante.motif_fin else ""),
        )
        dossier.refresh_from_db()
        return Response(DossierRelogementSerializer(
            dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], url_path="synthese")
    def synthese(self, request):
        """Les chiffres du bilan, pour une crise : foyers, personnes, et ce qui tient.

        Calculée sur TOUTE la crise et non sur les lignes affichées — c'est la différence
        entre un chiffre de rapport et un affichage. Voir `core/relogement.py`."""
        from .relogement import synthese as construire_synthese

        crise_id = request.query_params.get("crise")
        if not crise_id:
            return Response({"error": "Paramètre `crise` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise inconnue."}, status=status.HTTP_404_NOT_FOUND)
        # Le même périmètre que la liste : on ne compte pas ce qu'on n'aurait pas le droit de
        # lire ligne à ligne.
        if not self.get_queryset().filter(crise=crise).exists() \
                and not administre(request, crise):
            # Aucun foyer encore suivi sur cette crise, par personne : ce n'est pas une erreur,
            # c'est un bilan à zéro, et il n'y a rien à cacher. La page s'ouvrait sur un refus
            # tant que le premier foyer n'était pas créé (vu le 18/11/2026).
            from .models import DossierRelogement
            if not DossierRelogement.objects.filter(
                    crise=crise, environment=get_active_environment(request)).exists():
                return Response(construire_synthese(crise, get_active_environment(request)))
            return Response({"error": "Aucun dossier de relogement accessible sur cette "
                                      "crise."}, status=status.HTTP_404_NOT_FOUND)
        return Response(construire_synthese(crise, get_active_environment(request)))
