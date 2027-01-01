# Équipes (TeamViewSet).
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Prefetch
from django.utils import timezone
import datetime
import secrets
import uuid
from .audit import audit_log
from .institution_attachment import _get_or_create_contact_institution
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institution_regardee,
    institutions_visibles,
)
from .permissions import (
    administre,
    institution_agit_sur,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
    effective_role_or_none,
    nom_affichable,
    send_mail_env_aware,
)
from .gestion_equipes import MESSAGE_REFUS, est_hierarchique, peut_gerer_equipe
from .zone_scoping import (
    SECTEUR_CHAMP_PAR_NIVEAU,
    _institution_commune_or_400,
    filter_queryset_to_viewer_zone,
)
from .views_socle import (
    _sans_matrix,
    EnvironmentScopedViewSetMixin,
    _filter_actif,
    _appartient_a_institution,
    _appartient_a_equipe,
    _peut_operer_equipe,
    _institutions_gouvernees,
    _institution_est_publique,
)
from .views_mesh_commun import message_cle_canal_meshtastic
from .liens_comptes import send_institution_account_email
from .affectation_dossiers import (
    affecter_competences_aux_crises,
    _assign_request_to_team,
    populate_dossier_participants_and_notify,
)
from .views_equipes_outils import (
    _notifier_membres_equipe,
    _notifier_contacts_institution,
    _refuser_equipe_homonyme,
    _notify_institution_referent_of_team,
    _notify_new_team_member,
    _affecter_ressource,
    _liberer_ressource,
    _synchroniser_competences_des_domaines,
    _poser_encadrement,
    _trier_personnes_affectables,
    _creneaux_choisis,
    _poser_creneaux_planning,
    _confirmer_tours_de_garde,
    _definir_mission,
    _refus_equipe_privee_sur_crise,
    _rattacher_equipe_a_crise,
    _exiger_equipe_admise,
    _assurer_implication_impliquee,
    _nom_canal_meshtastic_equipe,
    _compagnon_pour_equipe,
    _assurer_canal_meshtastic_et_notifier,
    _assurer_canal_meshcore_et_notifier,
    _institutions_liees,
    _institutions_acteurs_liees,
    _assurer_membre_salon_sans_bloquer,
)
from .crypto_fields import blind_index
from .models import (
    CampagneDisponibilite,
    Environment,
    UserRole,
    Institution,
    RoleOperationnel,
    AffectationRoleOperationnel,
    ContactInstitution,
    PointOperationnel,
    User,
    Crisis,
    Request,
    Offer,
    AffectationLogementIntervenant,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    DirectionMessageMesh,
    StatutMessageMesh,
    CanalMeshCore,
    MessageCanalMeshCore,
    CanalMeshCoreObsolete,
    MeshtasticConnexionType,
    CompagnonMeshtastic,
    NoeudUtilisateurMeshtastic,
    MessageMeshtasticLog,
    CanalMeshtastic,
    MessageCanalMeshtastic,
    TacheAdminMeshtastic,
    TypeTacheAdminMeshtastic,
    Notification,
    DossierHistorique,
    Competence,
    Dossier, Mission,
    Team,
    TeamDelegation,
    EngagementRessource,
    StatutEngagementRessource,
    Status,
    SalonMatrixEquipe,
    TypeSalonEquipe,
)
from .serializers import (
    validate_crisis_open,
    PointOperationnelSerializer,
    SalonMatrixEquipeSerializer,
    TeamSerializer,
    DossierSerializer,
)


def _refus_de_prendre_la_ressource(request, team, objet):
    """Pourquoi cette offre (ou ce signalement) ne peut pas être prise par cette équipe, ou None
    (22/12/2026). Les gestes sur les ressources vérifiaient que l'ÉQUIPE était à l'appelant,
    jamais que l'OFFRE relevait de lui : on prenait celle d'une autre collectivité, on la
    retirait à l'équipe qui la tenait, et son propriétaire recevait un courriel."""
    if getattr(objet, "environment", team.environment) != team.environment:
        return "Cette ressource n'est pas de cette zone (réel / démonstration)."
    if not institution_agit_sur(request, objet):
        return "Cette ressource ne relève pas de votre institution."
    equipes = getattr(objet, "assigned_teams", None)
    if equipes is not None and not administre(request, team):
        for autre in equipes.exclude(pk=team.pk).select_related("institution"):
            if not _peut_operer_equipe(request, autre):
                return (f"Cette ressource est déjà retenue par l'équipe « {autre.name} » : "
                        "demandez-lui de la libérer.")
    return None


class TeamViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    # TeamSerializer déréférence aussi institution/institution_delegataire/regulateur (FK) et
    # themes/competences/assigned_informations (M2M) en plus de ce qui était déjà prefetch —
    # 77 requêtes mesurées pour 13 équipes DEMO avant cet ajout. mission_active(.crise)/
    # canal_meshcore/canal_meshtastic/salon_matrix ajoutés avec les fonctionnalités du même nom
    # (voir TeamSerializer) — sans ça, chacun requêtait une fois par équipe (régression mesurée
    # par test_query_optimization.py ; salon_matrix avait été oublié ici lors de son ajout le
    # 24/09, retrouvé en creusant une lenteur signalée sur la vue équipe).
    queryset           = Team.objects.prefetch_related(
        'members',
        Prefetch('assigned_offers', queryset=Offer.objects.select_related('offer_type')),
        'assigned_crises', 'assigned_requests', 'sous_equipes',
        'themes', 'competences', 'assigned_informations',
        # `salons_matrix` est PRÉCHARGÉ et non plus select_related : depuis le 11/11/2026 une
        # équipe porte plusieurs salons (Encadrement / Intervenants), ce n'est plus un
        # OneToOne. Le préchargement reste indispensable -- c'est exactement sur ce champ
        # qu'un N+1 avait été payé (voir test_query_optimization.py).
        'salons_matrix',
        'membres_encadrement',
        Prefetch('missions', queryset=Mission.objects.select_related('crise')),
    ).select_related(
        'leader', 'equipe_parente', 'institution', 'institution_delegataire', 'regulateur',
        'mission_active', 'mission_active__crise', 'canal_meshcore', 'canal_meshtastic',
    ).all()
    serializer_class   = TeamSerializer

    def get_permissions(self):
        # AVANT ce correctif, list/create/update/destroy n'avaient aucune restriction propre :
        # n'importe quel compte authentifié pouvait lister toutes les équipes (zones, membres),
        # en créer, ou modifier n'importe laquelle — y compris se nommer soi-même leader/
        # régulateur d'une équipe à laquelle il n'appartient pas (vérifié en le reproduisant).
        # retrieve reste ouvert à tout authentifié : un bénévole doit pouvoir consulter SA
        # propre équipe (voir "vue équipe"), déjà distribuée par ID via mes-equipes/l'email
        # d'association, jamais par une liste publique.
        # La liste, aussi au bureau d'une association (16/12/2026) : il compose ses équipes
        # depuis la page Membres, quel que soit le type de son compte.
        if self.action == 'list':
            return [IsInstitutionalActorOrBureau()]
        # Composer et organiser ses équipes depuis la page Membres (16/12/2026) : le bureau d'une
        # association le fait quel que soit le type de son compte ; chaque action vérifie
        # ensuite peut_gerer_equipe sur l'équipe visée.
        if self.action in ('definir_encadrement', 'creer_equipe', 'modifier_structure', 'retirer_membres'):
            return [IsInstitutionalActorOrBureau()]
        if self.action in (
            'create', 'update', 'partial_update', 'destroy',
            'inviter_membre', 'definir_mission', 'assigner_ressource', 'retirer_ressource',
            'definir_delegation', 'retirer_delegation', 'creer_dossier',
            'lier_point', 'delier_point',
            'rattacher_equipe', 'detacher_equipe',
            'definir_statut_ressource', 'reactiver', 'vue_mairie', 'equipes_institution', 'institutions_liees',
            'ressources_mobilisees', 'assigner_crise', 'provisionner_canal_meshcore',
            'provisionner_canal_meshtastic', 'provisionner_salon_matrix', 'designer_rcsc', 'depuis_offres',
        ):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def retrieve(self, request, *args, **kwargs):
        """Une fiche d'équipe (noms, mission, canaux) : ses membres, les gens de sa structure, et
        les acteurs institutionnels hors accès limité. Tout compte connecté qui en connaissait
        l'identifiant la lisait jusqu'au 31/12/2026."""
        from . import role_crise
        from .acces_limite import Domaine, ferme_pour

        team, moi = self.get_object(), request.user
        institutionnel = IsInstitutionalActor().has_permission(request, self) and not ferme_pour(request, Domaine.DOSSIERS)
        if not (institutionnel or moi.pk in (team.leader_id, team.regulateur_id)
                or team.members.filter(pk=moi.pk).exists() or team.membres_encadrement.filter(pk=moi.pk).exists()
                or {team.institution_id, team.institution_delegataire_id} & set(role_crise.institutions_de(request))):
            raise NotFound("Équipe introuvable.")
        return Response(self.get_serializer(team).data)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action in ('reactiver', 'supprimer'):   # aussi les équipes désactivées
            return qs
        qs = _filter_actif(self.request, qs)
        if self.action == 'list':
            # retrieve reste ouvert (voir get_permissions ci-dessus : un bénévole doit pouvoir
            # consulter SA propre équipe même hors de sa zone) — seule la liste est réduite à
            # la zone de compétence de l'appelant, généralisant le filtre déjà appliqué par
            # vue_mairie (qui ne couvrait que le niveau commune) à tous les niveaux.
            dans_la_zone = filter_queryset_to_viewer_zone(
                self.request, qs,
                resolver=lambda niveau, code: Q(**{
                    f"institution__{SECTEUR_CHAMP_PAR_NIVEAU[niveau]}": code
                }),
            )
            # Les équipes de sa propre institution, toujours (21/11/2026) : une association
            # agréée n'a pas de commune à elle, et le filtre par zone ne lui montrait que les
            # équipes des mairies qui l'avaient acceptée — jamais son arborescence de
            # coordination (national, zones, régions, départements) ni ses équipes de terrain.
            # Celle dont l'appelant adopte le point de vue : pour un administrateur placé dans
            # une autre institution, celle-là et non la sienne (core/perimetre_admin.py).
            # Les équipes qu'une association a engagées sur une crise que l'appelant pilote
            # (15/12/2026) : la mairie les régule même si l'association vient d'ailleurs.
            engagees = Q(pk__in=self._equipes_engagees_chez_moi().values('pk'))
            # Et celles des associations dont il est au bureau (16/12/2026).
            engagees |= Q(institution_id__in=_institutions_gouvernees(self.request.user))
            institution = institution_regardee(self.request)
            if institution is not None:
                return qs.filter(Q(pk__in=dans_la_zone.values('pk')) | Q(institution=institution) | engagees)
            return qs.filter(Q(pk__in=dans_la_zone.values('pk')) | engagees)
        return qs

    def _equipes_engagees_chez_moi(self):
        from .mobilisations import equipes_regulees
        return Team.objects.filter(pk__in=equipes_regulees(self.request))

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reactiver(self, request, pk=None):
        """Réactive une équipe désactivée (voir perform_destroy)."""
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        team.actif = True
        team.save(update_fields=['actif'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Réactivation équipe : {team.name}",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="designer-rcsc", permission_classes=[IsInstitutionalActor])
    def designer_rcsc(self, request, pk=None):
        """Bascule est_equipe_rcsc -- réservé à l'autorité locale de l'institution de l'équipe
        (ou ADMIN) : désigner sa RCSC est une décision structurante (elle conditionne l'accès au
        registre des personnes vulnérables, voir core/vulnerabilites.py), pas une simple édition
        d'équipe ouverte à tout acteur institutionnel."""
        team = self.get_object()
        role = get_effective_role(request)
        if not administre(request, team):
            institution = getattr(request.user, 'institution', None)
            if not (role == UserRole.LOCAL_AUTHORITY and institution is not None and institution.id == team.institution_id):
                raise PermissionDenied("Seule l'autorité locale de cette institution peut désigner sa RCSC.")
        team.est_equipe_rcsc = not team.est_equipe_rcsc
        team.save(update_fields=['est_equipe_rcsc'])
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"RCSC {'désignée' if team.est_equipe_rcsc else 'retirée'} : {team.name}",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Toutes les équipes de la commune de l'institution appelante, toutes institutions
        confondues (mairie + associations/AASC locales) — alimente le tableau de bord "Vue
        collectivité", volontairement large. Pour "mes équipes au sens strict" (une seule
        institution, ex: le wizard de démarrage de crise), voir equipes_institution ci-dessous."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        queryset = self.get_queryset().filter(institution__commune_code=commune_code)
        return Response(self.get_serializer(queryset, many=True).data)

    @action(detail=False, methods=["get"], url_path='equipes-institution', permission_classes=[IsInstitutionalActor])
    def equipes_institution(self, request):
        """Équipes de la SEULE institution de l'utilisateur appelant — contrairement à
        vue_mairie (toutes les institutions de la commune) et à mes_equipes (équipes dont
        l'utilisateur est membre/chef/régulateur, tous établissements confondus), utilisé là où
        on veut retrouver strictement les équipes déjà créées PAR sa propre institution (ex:
        étape "Équipes" du wizard de démarrage de crise, pour ne proposer que les équipes
        pré-enregistrées de l'appelant, sans mélanger celles d'autres institutions). Résolue via
        ContactInstitution (actif, le premier trouvé) — même source que _resolve_institution_for_new_team
        et UserSerializer.get_institution_id, pour que "mes équipes" corresponde exactement à
        l'institution qui recevra une équipe créée à la volée depuis ce même wizard, jamais le
        FK User.institution brut qui peut diverger."""
        if _est_administrateur_plateforme(request) and not admin_sans_filtre(request, self):
            # Administrateur regardant une institution : « mes équipes » sont les siennes.
            institution = institution_regardee(request)
        else:
            contact = ContactInstitution.objects.filter(
                utilisateur=request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte : contactez un administrateur."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        queryset = self.get_queryset().filter(institution=institution)
        return Response(self.get_serializer(queryset, many=True).data)

    def perform_destroy(self, instance):
        if not peut_gerer_equipe(self.request, instance):
            raise PermissionDenied(MESSAGE_REFUS)
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="Team",
            objet_id=instance.id,
            commentaire=f"Désactivation équipe : {instance.name}",
        )

    @staticmethod
    def _verifier_crises(serializer, institution, delegataire, deja=()):
        """Les crises ajoutées depuis la fiche de l'équipe suivent la même règle que les autres
        chemins (voir _rattacher_equipe_a_crise)."""
        from types import SimpleNamespace
        equipe = SimpleNamespace(institution=institution, institution_delegataire=delegataire)
        for crise in serializer.validated_data.get('assigned_crises') or []:
            refus = None if crise.pk in deja else _refus_equipe_privee_sur_crise(equipe, crise)
            if refus:
                raise PermissionDenied(refus)

    def perform_create(self, serializer):
        parente = serializer.validated_data.get('equipe_parente')
        if parente is not None and not peut_gerer_equipe(self.request, parente):
            raise PermissionDenied(MESSAGE_REFUS)
        # Une équipe ne doit pas rester livrée à elle-même : rattachée par défaut à
        # l'institution du créateur si aucune n'est explicitement fournie — pas d'erreur si le
        # créateur lui-même n'en a pas (compte encore non rattaché), l'équipe reste alors sans
        # institution comme avant ce changement, plutôt que de bloquer sa création.
        demandee = serializer.validated_data.get('institution')
        # L'institution du payload n'était pas vérifiée (21/11/2026) : on pouvait créer une
        # équipe chez n'importe quelle institution, et y entrer par ses salons.
        if demandee is not None and not _appartient_a_institution(self.request, demandee):
            raise PermissionDenied("Vous ne pouvez créer une équipe que pour votre institution.")
        institution = demandee or getattr(self.request.user, 'institution', None)
        _refuser_equipe_homonyme(serializer.validated_data.get('name'), institution,
                                 get_active_environment(self.request))
        self._verifier_crises(serializer, institution, serializer.validated_data.get('institution_delegataire'))
        team = serializer.save(environment=get_active_environment(self.request), institution=institution)
        if 'themes' in serializer.validated_data and 'competences' not in serializer.validated_data:
            _synchroniser_competences_des_domaines(team, [])

        # Spécialités de la fiche -> affectations sur les crises de l'équipe (voir la docstring).
        affecter_competences_aux_crises(team, self.request)

        if institution is not None:
            _notify_institution_referent_of_team(team, institution, self.request)

        # Les salons de l'équipe naissent avec elle (13/11/2026) : voir
        # core/matrix.py, provisionner_salons_equipe. Les membres y sont inscrits par le pont,
        # en continu — y compris ceux qui rejoindront l'équipe demain.
        from .matrix import provisionner_salons_equipe

        provisionner_salons_equipe(team, get_active_environment(self.request), self.request)

        for membre in team.members.all():
            _notify_new_team_member(team, membre, self.request)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Création équipe : {team.name}",
        )

    def perform_update(self, serializer):
        # Un PATCH générique n'était jusqu'ici scopé par AUCUNE vérification d'appartenance :
        # tout acteur institutionnel de la plateforme (n'importe quelle institution) pouvait
        # modifier N'IMPORTE QUELLE équipe tierce (membres, chef, régulateur, couleur...) tant
        # qu'il ne touchait pas le champ `institution` lui-même (seul champ déjà gardé, voir
        # plus bas). Une équipe encore sans institution (cas normal, voir perform_create) reste
        # ouverte à tout acteur institutionnel, comme avant ce correctif.
        instance = serializer.instance
        if 'name' in serializer.validated_data:
            _refuser_equipe_homonyme(serializer.validated_data['name'],
                                     serializer.validated_data.get('institution', instance.institution),
                                     instance.environment, sauf=instance)
        if instance.institution_id and not _appartient_a_equipe(self.request, instance):
            raise PermissionDenied(
                "Vous ne pouvez modifier que les équipes de votre institution (ou de l'institution déléguée)."
            )
        if not peut_gerer_equipe(self.request, instance):
            raise PermissionDenied(MESSAGE_REFUS)

        # Changer l'institution responsable est une décision structurante : réservée à
        # l'institution ACTUELLE de l'équipe (jamais à la déléguée, ni à une institution tierce)
        # — avant ce correctif, n'importe quel acteur institutionnel pouvait réaffecter
        # n'importe quelle équipe via un PATCH générique, sans contrôle ni trace. Une équipe
        # SANS institution actuelle (cas normal, voir perform_create — c'est même le cas de
        # toutes les équipes DEMO créées jusqu'ici) est un cas à part : `_appartient_a_institution`
        # ne peut par construction jamais être vrai pour `None` (aucun ContactInstitution n'a
        # institution=NULL), ce qui bloquerait DÉFINITIVEMENT toute première affectation — donc
        # tout acteur institutionnel peut poser l'institution d'une équipe encore orpheline,
        # cohérent avec le paragraphe ci-dessus (déjà ouverte à tout acteur institutionnel tant
        # qu'elle n'a pas d'institution).
        previous_institution = instance.institution
        new_institution = serializer.validated_data.get('institution', previous_institution)
        institution_changed = new_institution != previous_institution
        if (
            institution_changed
            and previous_institution is not None
            and not _appartient_a_institution(self.request, previous_institution)
        ):
            raise PermissionDenied(
                "Seule l'institution responsable actuelle peut changer l'institution de l'équipe."
            )

        # Un membre ajouté qui appartient DÉJÀ à une institution tierce (via ContactInstitution)
        # doit que celle-ci soit "autorisée" pour cette équipe : la sienne, sa déléguée, ou une
        # institution co-impliquée avec elle sur une même crise (voir _institutions_liees/
        # institutions_liees) — jusqu'ici seul le frontend restreignait le sélecteur de
        # candidats, rien ne l'empêchait côté serveur (member_ids n'était pas validé). Un membre
        # SANS AUCUNE institution (bénévole ordinaire, cas normal — la plupart des membres
        # d'équipe, ex: l'auteur d'une offre rattaché automatiquement depuis ReportingComponent)
        # reste toujours ajoutable : seule l'affiliation à une institution tierce est bloquée.
        # Un admin plateforme n'est pas concerné par cette limite.
        previous_member_ids = set(instance.members.values_list('id', flat=True))
        if 'members' in serializer.validated_data and instance.institution_id and not administre(self.request, instance):
            added_ids = {u.id for u in serializer.validated_data['members']} - previous_member_ids
            if added_ids:
                allowed_institution_ids = {instance.institution_id}
                if instance.institution_delegataire_id:
                    allowed_institution_ids.add(instance.institution_delegataire_id)
                allowed_institution_ids.update(
                    _institutions_liees(instance).values_list('id', flat=True)
                )
                disallowed_ids = set(
                    ContactInstitution.objects.filter(utilisateur_id__in=added_ids, actif=True)
                    .exclude(institution_id__in=allowed_institution_ids)
                    .values_list('utilisateur_id', flat=True)
                )
                if disallowed_ids:
                    raise ValidationError({
                        "member_ids": "Certains membres ajoutés appartiennent à une institution tierce "
                        "non autorisée pour cette équipe (ni la sienne, ni sa déléguée, ni une "
                        "institution co-impliquée sur une même crise)."
                    })

        # Une demande ajoutée à assigned_requests via ce PATCH générique (voir teams.component,
        # onglet "Demandes assignées") doit créer son dossier de suivi exactement comme
        # RequestViewSet.assign_team/bulk_assign_mission — avant ce correctif, ce chemin
        # touchait directement le M2M (ModelSerializer.update() par défaut, aucune logique
        # dédiée) sans jamais appeler _assign_request_to_team : la demande apparaissait bien
        # dans "Demandes assignées" mais aucun dossier n'était créé, contrairement à ce que
        # documente TeamsComponent (voir son commentaire sur assignedRequests) et à ce
        # qu'affichent RequestViewSet.assign_team/bulk_assign_mission pour toute autre voie
        # d'affectation. Calculé AVANT serializer.save() : _assign_request_to_team fait son
        # propre `.add()` (idempotent), le `.set()` du serializer juste après retombe sur la
        # même liste cible, sans effet une fois la demande déjà ajoutée ici.
        self._verifier_crises(serializer, new_institution, instance.institution_delegataire,
                              deja=set(instance.assigned_crises.values_list('pk', flat=True)))
        # Offres et signalements AJOUTÉS par la fiche : même règle que par les gestes dédiés.
        for champ in ('assigned_offers', 'assigned_informations'):
            if champ in serializer.validated_data:
                deja_la = set(getattr(instance, champ).values_list('pk', flat=True))
                for objet in serializer.validated_data[champ]:
                    refus = None if objet.pk in deja_la else _refus_de_prendre_la_ressource(self.request, instance, objet)
                    if refus:
                        raise PermissionDenied(refus)
        previous_request_ids = set(instance.assigned_requests.values_list('id', flat=True))
        if 'assigned_requests' in serializer.validated_data:
            added_request_ids = {r.id for r in serializer.validated_data['assigned_requests']} - previous_request_ids
            for demande in Request.objects.filter(id__in=added_request_ids):
                _assign_request_to_team(demande, instance, self.request)

        anciens_domaine_ids = list(instance.themes.values_list('id', flat=True))

        # Ne notifier que les membres réellement NOUVEAUX (jamais ceux déjà présents avant
        # cette modification, pour ne pas ré-envoyer le mail à chaque édition de l'équipe qui
        # ne touche pas member_ids, ex: changement de couleur ou de zone).
        team = serializer.save()

        # Domaines modifiés seuls (fiche équipe) : les compétences liées suivent. Si le client
        # envoie aussi competence_ids, c'est un choix explicite, laissé tel quel.
        if 'themes' in serializer.validated_data and 'competences' not in serializer.validated_data:
            _synchroniser_competences_des_domaines(team, anciens_domaine_ids)

        # Spécialités de la fiche -> affectations sur les crises de l'équipe (voir la docstring).
        # Couvre aussi bien une compétence ajoutée qu'une crise nouvellement affectée à l'équipe.
        affecter_competences_aux_crises(team, self.request)

        if institution_changed:
            audit_log(
                request=self.request,
                action_code="MODIFICATION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=(
                    f"Institution responsable — "
                    f"{previous_institution.nom if previous_institution else 'aucune'} → "
                    f"{new_institution.nom if new_institution else 'aucune'}"
                ),
            )

        current_member_ids = set(team.members.values_list('id', flat=True))
        new_members = team.members.filter(id__in=current_member_ids - previous_member_ids)
        for membre in new_members:
            _notify_new_team_member(team, membre, self.request)
            # Chemin RÉEL d'ajout de membre utilisé par l'écran de sélection (PATCH
            # member_ids) -- contrairement à inviter_membre (action séparée), ce chemin
            # n'envoyait jusqu'ici ni les infos MeshCore/Meshtastic ni rien côté Matrix (le
            # salon, une fois provisionné, se synchronise de toute façon tout seul via
            # matrix-bridge, voir _assurer_salon_matrix). Demande explicite du 2026-10-05 :
            # "si je rajoute un intervenant à l'équipe, ça lui envoie les informations de
            # connexion mt/mc".
            _assurer_canal_meshtastic_et_notifier(self.request, team, membre)
            _assurer_canal_meshcore_et_notifier(self.request, team, membre)

        # Journalise l'ajout/retrait de membres — jusqu'ici la seule action de TeamViewSet non
        # tracée dans la main courante (voir AuditLogViewSet, onglet Historique de l'équipe).
        added = current_member_ids - previous_member_ids
        removed = previous_member_ids - current_member_ids
        if added or removed:
            # nom-reel-assume: trace de main courante -- un journal d'audit ne doit pas mentir ;
            # ses lecteurs sont administrateurs (consultation globale réservée au super-admin).
            noms = lambda ids: ", ".join(
                (f"{u.first_name} {u.last_name}".strip() or u.username)
                for u in User.objects.filter(id__in=ids)
            )
            parts = []
            if added:
                parts.append(f"ajouté(s) : {noms(added)}")
            if removed:
                parts.append(f"retiré(s) : {noms(removed)}")
            audit_log(
                request=self.request,
                action_code="MODIFICATION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=f"Membres — {' / '.join(parts)}",
            )

    @action(detail=True, methods=['post'], url_path='quitter')
    def quitter(self, request, pk=None):
        """Quitter une équipe (23/11/2026, Sylvain : « ne plus être dans ces missions sans les
        supprimer »). Seul le compte de l'appelant sort : de ses membres, de son encadrement, et
        de son rôle de chef ou de régulateur s'il l'avait. L'équipe, ses missions et ses dossiers
        restent. Main courante."""
        team = Team.objects.filter(pk=pk).first()
        if team is None:
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_404_NOT_FOUND)
        user = request.user
        roles = []
        if team.members.filter(pk=user.pk).exists():
            team.members.remove(user)
            roles.append("membre")
        if team.membres_encadrement.filter(pk=user.pk).exists():
            team.membres_encadrement.remove(user)
            roles.append("encadrement")
        champs = []
        if team.leader_id == user.id:
            team.leader = None
            champs.append("leader")
            roles.append("chef d'équipe")
        if team.regulateur_id == user.id:
            team.regulateur = None
            champs.append("regulateur")
            roles.append("régulateur")
        if champs:
            team.save(update_fields=champs)
        if not roles:
            return Response({"error": "Vous ne faites pas partie de cette équipe."}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"{nom_affichable(user, request) or user.username} a quitté l'équipe {team.name} ({', '.join(roles)})")
        return Response({"quitte": True, "roles": roles})

    @action(detail=False, methods=['get'], url_path='mes-equipes')
    def mes_equipes(self, request):
        """Équipes dont l'utilisateur connecté est membre, chef ou régulateur — point d'entrée
        de sa "vue équipe" (voir aussi le lien direct envoyé par email lors de son
        association). Inclut le rôle de chef/régulateur pour qu'un chef d'équipe de terrain
        pilotant plusieurs équipes les retrouve toutes, même sur celles où il n'est pas compté
        comme simple membre."""
        from .requetes import sans_doublons
        equipes = sans_doublons(self.get_queryset(),
                                Q(members=request.user) | Q(leader=request.user) | Q(regulateur=request.user))
        # Le canal de la crise et l'indicatif (23/11/2026) : seulement ici, où l'application les lit.
        return Response(self.get_serializer(equipes, many=True, context={**self.get_serializer_context(), "avec_canal_crise": True}).data)

    @action(detail=False, methods=['get'], url_path='mes-canaux-radio')
    def mes_canaux_radio(self, request):
        """Les canaux radio des équipes de l'utilisateur, AVEC leurs clés (25/11/2026) : son
        application les installe sur sa radio. Membres, chefs et régulateurs seulement ; rien
        n'est journalisé (core/radio_equipe.py)."""
        from .radio_equipe import canaux_pour_membre
        return Response(canaux_pour_membre(request.user, get_active_environment(request)))

    def _equipe_radio(self, request, pk, gestion=False):
        """L'équipe, si l'utilisateur en est membre, chef ou régulateur (ou la gère) ; sinon 403.
        Lu hors du filtre de zone de la liste : un intervenant voit toujours ses équipes."""
        team = Team.objects.filter(pk=pk, environment=get_active_environment(request)).first()
        if team is None:
            raise NotFound()
        membre = team.members.filter(pk=request.user.pk).exists() or request.user.pk in (team.leader_id, team.regulateur_id)
        from .mobilisations import regule_equipe
        gere = peut_gerer_equipe(request, team) or regule_equipe(request, team)
        if gestion and not gere:
            raise PermissionDenied(MESSAGE_REFUS)
        if not gestion and not (membre or gere):
            raise PermissionDenied("Réservé aux membres de l'équipe.")
        return team

    @action(detail=True, methods=['get'], url_path='plan-urgence')
    def plan_urgence(self, request, pk=None):
        """Les canaux des emplacements d'urgence 5, 6, 7 de la radio d'un intervenant (25/11/2026) :
        crise, équipe, commune, AVEC leurs clés. Membres de l'équipe et gestionnaires ; rien n'est
        journalisé (core/radio_equipe.py)."""
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk)
        return Response(plan_urgence(team, get_active_environment(request)))

    @action(detail=True, methods=['get'], url_path='lien-canaux')
    def lien_canaux(self, request, pk=None):
        """Lien de canal Meshtastic (QR code) des canaux crise, équipe et commune, en mode
        « ajouter » ; pour MeshCore, noms et clés à saisir. Gestionnaires de l'équipe : le lien
        contient la clé de l'équipe."""
        from .radio_equipe import lien_meshtastic, plan_urgence
        from .second_facteur import qr_svg
        team = self._equipe_radio(request, pk, gestion=True)
        plan = plan_urgence(team, get_active_environment(request))
        lien = lien_meshtastic([(e["nom"], e["cle_hex"]) for e in plan["meshtastic"]]) if plan["meshtastic"] else None
        return Response({
            "meshtastic_lien": lien,
            "meshtastic": [{"role": e["role"], "nom": e["nom"]} for e in plan["meshtastic"]],
            "meshcore": [{"role": e["role"], "nom": e["nom"], "cle_hex": e["cle_hex"]} for e in plan["meshcore"]],
            "crise": plan["nom_crise"],
            "qr_svg": qr_svg(lien) if lien else None,
        })

    # ── Nœuds dédiés de l'équipe (25/11/2026) ──────────────────────────────────────────
    def _noeud_en_dict(self, noeud, version_plan):
        return {
            "id": str(noeud.id), "protocole": noeud.protocole, "identifiant": noeud.identifiant, "nom": noeud.nom,
            "etat": noeud.etat, "etat_libelle": noeud.get_etat_display(),
            "confie_a": str(noeud.confie_a_id) if noeud.confie_a_id else None,
            "confie_a_nom": noeud.confie_a.get_full_name() if noeud.confie_a_id else None,
            "appareil": str(noeud.appareil_id) if noeud.appareil_id else None,
            "configure_le": noeud.configure_le, "moyen_configuration": noeud.moyen_configuration,
            "a_jour": bool(noeud.version_configuree) and noeud.version_configuree == version_plan,
            "remarque": noeud.remarque or "",
        }

    @action(detail=True, methods=['get', 'post'], url_path='noeuds')
    def noeuds(self, request, pk=None):
        """Les nœuds radio dédiés de l'équipe : liste, ou ajout / mise à jour (par identifiant).
        POST {protocole, identifiant, nom?, configure: bool, version?, moyen?} ; l'application
        l'appelle après avoir configuré un nœud par Bluetooth. Gestionnaires de l'équipe."""
        from .models import NoeudEquipe
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk, gestion=True)
        environnement = get_active_environment(request)
        version_plan = plan_urgence(team, environnement)["version"]
        if request.method == 'POST':
            protocole = (request.data.get('protocole') or '').upper()
            identifiant = (request.data.get('identifiant') or '').strip().lower().lstrip('!')
            if protocole not in ('MESHTASTIC', 'MESHCORE') or not identifiant:
                return Response({"error": "Protocole (MESHTASTIC ou MESHCORE) et identifiant du nœud requis."}, status=400)
            existant = NoeudEquipe.objects.filter(environment=environnement, protocole=protocole, identifiant=identifiant).first()
            if existant is not None and existant.equipe_id != team.pk:
                return Response({"error": f"Ce nœud est déjà dédié à l'équipe « {existant.equipe.name} »."}, status=400)
            noeud = existant or NoeudEquipe(equipe=team, protocole=protocole, identifiant=identifiant, environment=environnement)
            if request.data.get('nom') is not None:
                noeud.nom = str(request.data.get('nom'))[:40]
            if request.data.get('remarque') is not None:
                noeud.remarque = str(request.data.get('remarque'))
            if request.data.get('configure'):
                noeud.configure_le = timezone.now()
                noeud.version_configuree = str(request.data.get('version') or version_plan)[:12]
                noeud.moyen_configuration = str(request.data.get('moyen') or 'BLUETOOTH')[:12]
            noeud.save()
            audit_log(request=request, action_code="MODIFICATION" if existant else "CREATION", objet_type="NoeudEquipe",
                      objet_id=noeud.id, commentaire=f"Nœud dédié {noeud} de l'équipe « {team.name} »"
                      + (" configuré" if request.data.get('configure') else ""))
        noeuds = team.noeuds_dedies.select_related('confie_a').order_by('nom', 'identifiant')
        return Response({"version_plan": version_plan, "noeuds": [self._noeud_en_dict(n, version_plan) for n in noeuds]})

    @action(detail=True, methods=['patch', 'delete'], url_path=r'noeuds/(?P<noeud_id>[0-9a-f-]+)')
    def noeud(self, request, pk=None, noeud_id=None):
        """Confier / rendre / mettre hors service un nœud dédié (PATCH {etat, confie_a, nom,
        remarque}), ou le retirer de l'équipe (DELETE)."""
        from .models import EtatNoeudEquipe, User as _User
        team = self._equipe_radio(request, pk, gestion=True)
        noeud = team.noeuds_dedies.filter(pk=noeud_id).first()
        if noeud is None:
            raise NotFound()
        if request.method == 'DELETE':
            audit_log(request=request, action_code="SUPPRESSION", objet_type="NoeudEquipe", objet_id=noeud.id,
                      commentaire=f"Nœud dédié {noeud} retiré de l'équipe « {team.name} »")
            noeud.delete()
            return Response(status=204)
        if 'etat' in request.data:
            if request.data['etat'] not in EtatNoeudEquipe.values:
                return Response({"error": "État inconnu."}, status=400)
            noeud.etat = request.data['etat']
        if 'confie_a' in request.data:
            cible = request.data.get('confie_a')
            noeud.confie_a = _User.objects.filter(pk=cible).first() if cible else None
            noeud.etat = EtatNoeudEquipe.CONFIE if noeud.confie_a_id else EtatNoeudEquipe.EN_RESERVE
        for champ in ('nom', 'remarque'):
            if champ in request.data:
                setattr(noeud, champ, str(request.data.get(champ) or '')[:40 if champ == 'nom' else 2000])
        noeud.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="NoeudEquipe", objet_id=noeud.id,
                  commentaire=f"Nœud dédié {noeud} : {noeud.get_etat_display()}")
        from .radio_equipe import plan_urgence
        return Response(self._noeud_en_dict(noeud, plan_urgence(team, get_active_environment(request))["version"]))

    @action(detail=True, methods=['post'], url_path=r'noeuds/(?P<noeud_id>[0-9a-f-]+)/configurer-a-distance')
    def configurer_noeud_a_distance(self, request, pk=None, noeud_id=None):
        """Écrit les canaux d'urgence (5 crise, 6 équipe, 7 commune) sur un nœud Meshtastic dédié,
        par la passerelle de la structure (clé d'admin, firmware 2.5+). La clé du canal n'entre
        pas dans la tâche (voir TacheAdminMeshtasticViewSet.prendre)."""
        from .models import CanalMeshtastic as _Canal, CompagnonMeshtastic as _Compagnon
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk, gestion=True)
        noeud = team.noeuds_dedies.filter(pk=noeud_id).first()
        if noeud is None:
            raise NotFound()
        if noeud.protocole != 'MESHTASTIC':
            return Response({"error": "Un nœud MeshCore se configure par Bluetooth, depuis l'application."}, status=400)
        environnement = get_active_environment(request)
        if environnement != Environment.PROD:
            return Response({"error": "Pas d'écriture radio depuis la zone de démonstration : aucun pont ne l'exécuterait."}, status=400)
        try:
            node_num = int(noeud.identifiant, 16)
        except ValueError:
            return Response({"error": "Identifiant Meshtastic illisible (numéro de nœud en hexadécimal attendu)."}, status=400)
        # Une passerelle MQTT ne peut pas administrer (voir meshtastic-bridge/admin_meshtastic.py).
        compagnons = _Compagnon.objects.filter(actif=True).exclude(connexion_type=MeshtasticConnexionType.MQTT)
        compagnon = (compagnons.filter(institution_id=team.institution_id).order_by('-principal').first()
                     if team.institution_id else None) or compagnons.filter(principal=True).first()
        if compagnon is None:
            return Response({"error": "Aucune passerelle Meshtastic reliée à un appareil réel pour administrer ce nœud."}, status=400)
        plan = plan_urgence(team, environnement)
        par_role = {"annonces": 4, "crise": 5, "equipe": 6, "commune": 7}
        creees = 0
        for entree in plan["meshtastic"]:
            index = entree.get("emplacement") or par_role.get(entree["role"])
            canal = _Canal.objects.filter(nom=entree["nom"], actif=True, environment=environnement).first()
            if canal is None or not index:
                continue
            TacheAdminMeshtastic.objects.create(
                compagnon=compagnon, node_num_cible=node_num, type_tache=TypeTacheAdminMeshtastic.DEFINIR_CANAL,
                parametres={"index": index, "canal": str(canal.id), "role": entree["role"]},
                demande_par=request.user, environment=environnement)
            creees += 1
        noeud.configure_le = timezone.now()
        noeud.version_configuree = plan["version"]
        noeud.moyen_configuration = 'A_DISTANCE'
        noeud.save(update_fields=['configure_le', 'version_configuree', 'moyen_configuration'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="NoeudEquipe", objet_id=noeud.id,
                  commentaire=f"Configuration à distance de {noeud} par {compagnon.nom} : {creees} canal(aux)")
        return Response({"taches": creees, "passerelle": compagnon.nom,
                         "prerequis": "La clé publique de la passerelle doit figurer dans security.admin_key du nœud."})

    @action(detail=True, methods=['get'], url_path='canaux-passerelle')
    def canaux_passerelle(self, request, pk=None):
        """Les canaux déjà installés sur une passerelle de l'institution de l'équipe, qu'elle peut
        reprendre comme canal d'équipe (25/11/2026). Jamais de clé."""
        from .radio_equipe import canaux_passerelle
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            raise PermissionDenied(MESSAGE_REFUS)
        return Response(canaux_passerelle(team))

    @action(detail=True, methods=['post', 'delete'], url_path='canal-radio')
    def canal_radio(self, request, pk=None):
        """Personnaliser le canal radio de l'équipe (25/11/2026, core/radio_equipe.py) :
        POST {protocole, nom, cle?, en_clair?} (clé de la structure, ou générée si absente) ou
        {protocole, reprendre: <canal de la passerelle>} ; DELETE ?protocole= : retour au canal
        par défaut AC-<INDICATIF>. Réservé aux gestionnaires de l'équipe."""
        from . import radio_equipe as re_
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            raise PermissionDenied(MESSAGE_REFUS)
        donnees = request.data if request.method == 'POST' else request.query_params
        protocole = (donnees.get('protocole') or '').upper()
        try:
            re_.modele(protocole)
            if request.method == 'DELETE':
                canal, quoi = re_.revenir_au_defaut(team, protocole), "remis par défaut"
            elif donnees.get('reprendre'):
                canal, quoi = re_.reprendre(team, protocole, donnees.get('reprendre')), "repris de la passerelle"
            else:
                canal = re_.personnaliser(team, protocole, donnees.get('nom'), donnees.get('cle') or None,
                                          en_clair=bool(donnees.get('en_clair')))
                quoi = "personnalisé (clé de la structure)" if canal.cle_fournie else "personnalisé (clé générée)"
        except re_.CanalInvalide as erreur:
            return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type=type(canal).__name__, objet_id=canal.id,
                  commentaire=f"Canal {protocole.title()} de l'équipe « {team.name} » {quoi} : {canal.nom}")
        team.refresh_from_db()
        for champ in ('canal_meshtastic', 'canal_meshcore'):
            team._state.fields_cache.pop(champ, None)
        return Response({"canaux_radio": re_.etat(team), "indicatif": team.indicatif})

    @action(detail=True, methods=['get'], url_path='institutions-liees')
    def institutions_liees(self, request, pk=None):
        """Institutions "déjà liées" à celle de cette équipe (voir _institutions_liees) : sa
        délégataire, et toute institution co-impliquée avec elle sur une même crise — le
        périmètre dans lequel le frontend va chercher des candidats à ajouter comme membre
        externe (voir teams.component.ts, loadCandidateMembers). Réservé aux gestionnaires de
        cette équipe : ne pas révéler ce rattachement à un tiers sans lien avec elle.

        `?type=acteur` restreint aux institutions ACTEUR (voir _institutions_acteurs_liees) —
        utilisé pour le sélecteur "institution délégataire", plus étroit que le périmètre par
        défaut (recrutement de membres, IMPLIQUE compris)."""
        team = self.get_object()
        if team.institution_id and not _peut_operer_equipe(request, team) and not administre(request, team):
            raise PermissionDenied("Réservé aux gestionnaires de cette équipe.")
        if not team.institution_id:
            return Response([])
        if request.query_params.get('type') == 'acteur':
            institutions = list(_institutions_acteurs_liees(team))
        else:
            institutions = list(_institutions_liees(team))
        if team.institution_delegataire_id and team.institution_delegataire not in institutions:
            institutions.append(team.institution_delegataire)
        return Response([{"id": str(i.id), "nom": i.nom} for i in institutions])

    @action(detail=False, methods=['get'], url_path='ressources-mobilisees', permission_classes=[IsInstitutionalActor])
    def ressources_mobilisees(self, request):
        """Récapitulatif des ressources mobilisées (personnes ET matériel), avec où (zone via
        l'institution, centres rattachés) et avec quoi (compétences pour une personne, matériel
        précis pour une offre) — pour la page de récap /admin/ressources-mobilisees. Une
        personne apparaît une fois par équipe où elle est membre ; une offre de matériel (avec
        ou sans l'offreur présent) apparaît une fois par équipe qui l'a retenue — une offre de
        bénévolat pur (aucun matériel) n'apparaît PAS une seconde fois ici, la personne qui la
        porte est déjà comptée côté "personne". Équipes actives uniquement (une équipe
        désactivée n'est plus vraiment mobilisée).

        Restreint à SA PROPRE institution (responsable ou délégataire, voir
        _appartient_a_equipe) pour tout le monde sauf un administrateur plateforme — corrigé le
        2026-09-19, cette action listait auparavant les équipes de TOUTES les institutions,
        contrairement à l'action `list` (qui applique déjà filter_queryset_to_viewer_zone) :
        une mairie voyait les ressources mobilisées d'autres collectivités sans lien avec elle."""
        teams = (
            self.filter_queryset(self.get_queryset())
            .filter(actif=True)
            .prefetch_related(
                'members__affectations_roles__competence', 'members__affectations_roles__role',
                'assigned_offers__materiel_catalogue', 'assigned_crises', 'points_operationnels',
            )
        )
        if not admin_sans_filtre(request, self):
            # ContactInstitution (contact actif), pas User.institution_id : même source de
            # vérité que _appartient_a_institution/_appartient_a_equipe utilisées ailleurs pour
            # la même notion d'appartenance — jamais garanti que User.institution (FK
            # dénormalisée, posée à l'inscription) reste synchronisée avec les rattachements
            # ultérieurs. Pour un administrateur, l'institution qu'il regarde.
            mes_institutions_ids = institutions_visibles(request)
            # Plus les équipes d'association qu'il régule sur sa crise (15/12/2026) : il les
            # loge, les équipe et les envoie comme les siennes.
            from .mobilisations import equipes_regulees
            teams = teams.filter(
                Q(institution_id__in=mes_institutions_ids) | Q(institution_delegataire_id__in=mes_institutions_ids)
                | Q(pk__in=equipes_regulees(request))
            )

        teams = list(teams)

        # "Besoin hébergement" (24/09) : logement actuel de chaque personne, s'il y en a un,
        # sur la première crise de son équipe -- une seule requête groupée pour toute la page
        # plutôt qu'une par personne (même souci que le N+1 salon_matrix corrigé ce soir).
        # DISTINCT ON (Postgres) prend la ligne la plus récente par couple, cohérent avec
        # Meta.ordering = ["-date_creation"] sur AffectationLogementIntervenant.
        crise_ids = {str(c.id) for team in teams for c in team.assigned_crises.all()}
        membre_ids = {str(m.id) for team in teams for m in team.members.all()}
        logements_par_cle = {}
        if crise_ids and membre_ids:
            affectations = (
                AffectationLogementIntervenant.objects
                .filter(crise_id__in=crise_ids, intervenant_id__in=membre_ids)
                .select_related('point', 'offre')
                .order_by('intervenant_id', 'crise_id', '-date_creation')
                .distinct('intervenant_id', 'crise_id')
            )
            for aff in affectations:
                nom_cible = aff.point.nom if aff.point_id else (aff.offre.title if aff.offre_id else None)
                logements_par_cle[(str(aff.intervenant_id), str(aff.crise_id))] = {
                    "type": "point" if aff.point_id else "offre",
                    "id": str(aff.point_id or aff.offre_id),
                    "nom": nom_cible,
                }

        rows = []
        for team in teams:
            centres = [p.nom for p in team.points_operationnels.all()]
            equipe_crises = list(team.assigned_crises.all())
            crises = [c.name for c in equipe_crises]
            crise_ids_equipe = [str(c.id) for c in equipe_crises]
            premiere_crise_id = crise_ids_equipe[0] if crise_ids_equipe else None
            institution_nom = team.institution.nom if team.institution_id else None

            for membre in team.members.all():
                competences = [
                    f"{r.role.libelle} ({r.competence.nom})" if r.competence_id else r.role.libelle
                    for r in membre.affectations_roles.filter(actif=True)
                ]
                rows.append({
                    "type": "personne",
                    "nom": nom_affichable(membre, request) or membre.email,
                    "equipe_id": str(team.id),
                    "equipe_nom": team.name,
                    # Temps d'engagement sans repos (page Cellule de crise), voir
                    # Team.engagement_debut -- None si au repos/pas encore engagée.
                    "equipe_engagement_debut": team.engagement_debut.isoformat() if team.engagement_debut else None,
                    "institution": institution_nom,
                    "crises": crises,
                    "crise_ids": crise_ids_equipe,
                    "centres": centres,
                    "detail": ", ".join(competences) if competences else None,
                    "statut": None,
                    # Corrèle avec proprietaire_id d'une ligne "materiel" ci-dessous : détecte
                    # qu'un membre d'équipe a lui-même apporté du matériel (couple personne +
                    # matériel indissociable, voir Offer.presence_physique) — voir la page
                    # frontend pour le regroupement visuel.
                    "user_id": str(membre.id),
                    # Logement actuel (sur la première crise de l'équipe) -- null = personne
                    # n'a encore aucun logement réservé, voir "Besoin hébergement" côté frontend.
                    "logement": (
                        logements_par_cle.get((str(membre.id), premiere_crise_id))
                        if premiere_crise_id else None
                    ),
                })

            for offre in team.assigned_offers.all():
                est_materiel = offre.materiel_type is not None or offre.materiel_catalogue_id is not None
                if not est_materiel:
                    continue
                detail = offre.materiel_catalogue.nom if offre.materiel_catalogue_id else offre.get_materiel_type_display()
                rows.append({
                    "type": "materiel",
                    "nom": offre.title,
                    # "Fiche matériel" (24/09) : id de l'offre elle-même, absent jusqu'ici --
                    # rien ne permettait de rouvrir la fiche depuis cette liste.
                    "offre_id": str(offre.id),
                    "equipe_id": str(team.id),
                    "equipe_nom": team.name,
                    # Temps d'engagement sans repos (page Cellule de crise), voir
                    # Team.engagement_debut -- None si au repos/pas encore engagée.
                    "equipe_engagement_debut": team.engagement_debut.isoformat() if team.engagement_debut else None,
                    "institution": institution_nom,
                    "crises": crises,
                    "centres": centres,
                    "detail": detail,
                    "statut": offre.get_status_display(),
                    # Qui a déposé ce matériel — jamais évident depuis `nom` seul (le titre de
                    # l'offre, pas une personne) : indispensable pour retrouver le propriétaire
                    # d'un matériel déposé sans que son auteur reste sur place (presence_physique
                    # False/None), ou pour relier ce matériel à son apporteur quand il EST membre
                    # de l'équipe (presence_physique True, voir user_id ci-dessus).
                    "proprietaire_nom": f"{offre.first_name_offer} {offre.last_name_offer}".strip() or None,
                    "proprietaire_id": str(offre.author_id) if offre.author_id else None,
                    "proprietaire_email": offre.email_offer or None,
                    "proprietaire_telephone": offre.phone_offer,
                    # True = apporté ET exploité sur place par son propriétaire (indissociable
                    # personne/matériel) ; False = déposé, le propriétaire ne reste pas ; None =
                    # jamais renseigné (offre antérieure à ce champ).
                    "presence_physique": offre.presence_physique,
                    # Dépôt groupé (association/entreprise avec plusieurs personnes/véhicules en
                    # une seule soumission, voir Offer.groupe_id) — même groupe_id partagé par
                    # toutes les lignes (personnes ET matériel) de cette soumission.
                    "organisation_nom": offre.organisation_nom,
                    "groupe_id": str(offre.groupe_id) if offre.groupe_id else None,
                    # Personnes accompagnant le propriétaire pour exploiter CE matériel — un
                    # décompte, pas des identités individuelles (Offer ne les nomme pas une par
                    # une) : affiché tel quel plutôt qu'omis, pour ne pas laisser croire qu'une
                    # seule personne est mobilisée sur un matériel qui en occupe en réalité
                    # plusieurs (ex: camion + équipage).
                    "accompagne": offre.accompagne,
                    "nombre_accompagnants": offre.nombre_accompagnants,
                })

        return Response(rows)

    @action(detail=True, methods=['post'], url_path='inviter-membre')
    def inviter_membre(self, request, pk=None):
        """Invite un nouveau membre dans l'institution de l'équipe (nom/prénom/email/tél/rôle),
        l'ajoute directement à l'équipe, et lui donne les droits collectivité locale sur la
        plateforme — quel que soit le rôle FONCTIONNEL choisi (RoleOperationnel), qui ne décrit
        que sa place dans l'équipe, pas ses permissions applicatives. Si un compte existe déjà
        pour cet email et qu'il s'agit d'un simple utilisateur, il est promu AUT_LOCALE (même
        logique que resolve_or_invite_responsable pour REGULATEUR) : un élu ou un agent peut
        très bien s'être inscrit avec son adresse personnelle (toutes les mairies n'ont pas les
        moyens de payer des boîtes pro à leurs élus -- demande utilisateur du 2026-10-08), la
        validation de domaine institutionnel n'a alors plus lieu d'être puisque c'est
        l'institution elle-même, via un acteur déjà rattaché, qui vouche pour cette personne.
        Jamais de RÉTROGRADATION en revanche : un compte déjà ADMIN/SECOURS/AUT_LOCALE/
        REGULATEUR garde son type tel quel."""
        team = self.get_object()
        if team.institution is None:
            return Response(
                {"error": "Cette équipe n'est rattachée à aucune institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Une mairie ne doit pouvoir inviter que dans SES propres équipes (ou celles qui lui
        # sont déléguées), pas dans celles d'une institution tierce — un admin plateforme
        # n'est pas concerné par cette limite.
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez inviter des membres que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        email = (request.data.get('email') or '').strip().lower()
        first_name = (request.data.get('first_name') or '').strip()
        last_name = (request.data.get('last_name') or '').strip()
        phone_number = (request.data.get('phone_number') or '').strip()
        role_code = request.data.get('role_code')

        if not email or not first_name or not last_name or not role_code:
            return Response(
                {"error": "Prénom, nom, email et rôle sont obligatoires."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        role = RoleOperationnel.objects.filter(code=role_code).first()
        if not role:
            return Response({"error": "Rôle inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        # L'invitation écrit sur les comptes, communs aux deux zones (22/12/2026) : un rôle
        # d'administrateur prêté le temps d'une démonstration créait de vrais comptes
        # « autorité locale » et écrivait à de vraies adresses.
        if get_active_environment(request) == Environment.DEMO:
            return Response({"error": "Une invitation crée un vrai compte : elle ne se fait pas depuis la zone de démonstration."},
                            status=status.HTTP_403_FORBIDDEN)

        # Rattache le nouveau membre à l'institution de l'acteur qui invite (responsable ou
        # déléguée) plutôt qu'à team.institution en dur — un référent de l'institution
        # délégataire invite dans SA propre institution, pas dans celle du responsable qu'il ne
        # représente pas.
        target_institution = team.institution
        if team.institution_delegataire_id and _appartient_a_institution(request, team.institution_delegataire):
            target_institution = team.institution_delegataire

        # Un rôle de responsable se donne par qui répond de l'institution (bureau, contact
        # principal, responsable), pas par quiconque gère une équipe.
        from . import revue_droits
        if role.code in revue_droits.ROLES_RESPONSABLES and not revue_droits.peut_revoir(
                request.user, target_institution, get_active_environment(request)):
            return Response({"error": "Ce rôle se donne par un responsable de l'institution."},
                            status=status.HTTP_403_FORBIDDEN)
        # « Autorité locale » : seulement dans une collectivité. Le membre d'une association ou
        # d'une entreprise garde un compte simple, son rattachement lui donne ses droits.
        collectivite = target_institution is not None and _institution_est_publique(target_institution)

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        invited = False
        if user is None:
            user = User.objects.create_user(
                username=email, email=email,
                first_name=first_name, last_name=last_name, phone_number=phone_number,
                password=None, type=UserRole.LOCAL_AUTHORITY if collectivite else UserRole.SIMPLE_USER,
                institution=target_institution,
                enabled=False, is_active=False,
            )
            invited = True
        elif user.type == UserRole.SIMPLE_USER and collectivite:
            user.type = UserRole.LOCAL_AUTHORITY
            user.save(update_fields=['type'])
            audit_log(request=request, action_code="MODIFICATION", objet_type="User", objet_id=user.id,
                      commentaire=f"Compte passé « autorité locale » par invitation dans {target_institution.nom}.")

        _get_or_create_contact_institution(target_institution, user, role.libelle)
        AffectationRoleOperationnel.objects.get_or_create(
            utilisateur=user, institution=target_institution, role=role, competence=None,
            defaults={'actif': True},
        )
        team.members.add(user)
        _assurer_canal_meshtastic_et_notifier(request, team, user)

        if invited:
            # Le lien "vue équipe" de _notify_new_team_member est un lien de connexion magique :
            # inutilisable tant que le compte n'est pas activé (voir MagicLoginView). Un compte
            # tout juste invité ne reçoit donc que l'email d'activation (qui contient déjà un
            # lien de connexion pour APRÈS activation) — jamais les deux à la fois.
            send_institution_account_email(request, user)
        else:
            _notify_new_team_member(team, user, request)

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Invitation de {user.email} comme membre ({role.libelle})",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='definir-mission')
    def definir_mission(self, request, pk=None):
        """Définit (ou remplace) la mission courante de l'équipe, en texte libre et rattachée
        optionnellement à une crise — une équipe n'a qu'une seule mission active à la fois ; la
        redéfinir n'efface pas l'historique (voir AuditLog), elle change simplement ce sur quoi
        portent les prochaines ressources affectées."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez définir la mission que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        from .mobilisations import regule_equipe
        if not peut_gerer_equipe(request, team) and not regule_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        titre = (request.data.get('titre') or '').strip()
        if not titre:
            return Response({"error": "Le titre de la mission est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        crise = None
        crise_id = request.data.get('crise_id')
        if crise_id:
            try:
                crise = Crisis.objects.get(id=crise_id)
            except (Crisis.DoesNotExist, ValueError, TypeError):
                return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
            validate_crisis_open(crise, field_name="crise_id")

        # `ajouter` (01/01/2027) : une équipe mène plusieurs missions de front, chacune avec sa fin.
        _definir_mission(request, team, titre, crise, remplacer=request.data.get('ajouter') not in (True, 'true', 1, '1'))

        return Response(TeamSerializer(self.get_object(), context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='retirer-mission')
    def retirer_mission(self, request, pk=None):
        """L'équipe quitte une de ses missions ; la mission et ses autres équipes demeurent. Refusé
        tant qu'elle y a des dossiers ouverts : ils n'auraient plus personne."""
        from .mobilisations import regule_equipe
        team = self.get_object()
        if not _peut_operer_equipe(request, team) or not (peut_gerer_equipe(request, team) or regule_equipe(request, team)):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        mission = next((m for m in team.missions.all() if str(m.pk) == str(request.data.get('mission'))), None)
        if mission is None:
            return Response({"error": "Cette équipe n'a pas cette mission."}, status=status.HTTP_400_BAD_REQUEST)
        restants = Dossier.objects.filter(equipe=team, mission=mission).exclude(
            statut__in=[Dossier.Statut.RESOLU, Dossier.Statut.CLOTURE]).count()
        if restants:
            return Response({"error": f"L'équipe a encore {restants} dossier(s) ouvert(s) dans cette mission : terminez-les "
                                      "ou confiez-les à une autre équipe."}, status=status.HTTP_400_BAD_REQUEST)
        mission.equipes.remove(team)
        if team.mission_active_id == mission.pk:
            team.mission_active = Mission.objects.filter(equipes=team).exclude(
                statut=Mission.Statut.TERMINEE).order_by('date_creation').first()
            team.save(update_fields=['mission_active'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"Mission retirée à l'équipe : « {mission.titre} »")
        return Response(TeamSerializer(self.get_object(), context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='rejoindre')
    def rejoindre(self, request, pk=None):
        """Entrer soi-même dans une équipe de son institution, ou d'une institution fille.

        Le pendant de l'invitation, proposé juste après la création d'une équipe fille : celui
        qui la crée n'en est pas membre d'office (un DSI crée l'équipe de la médiathèque sans
        en faire partie), mais il peut choisir d'y entrer. Idempotent."""
        from .creation_institution import gere_institution

        team = self.get_object()
        if not gere_institution(request.user, team.institution,
                                administre(request, team)):
            return Response(
                {"error": "Vous ne pouvez rejoindre que les équipes de votre institution, ou "
                          "d'une institution qui dépend de la vôtre."},
                status=status.HTTP_403_FORBIDDEN,
            )
        team.members.add(request.user)
        audit_log(
            request=request, action_code="AFFECTATION", objet_type="Team", objet_id=team.id,
            commentaire=f"A rejoint l'équipe « {team.name} »",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='ajouter-membres')
    def ajouter_membres(self, request, pk=None):
        """Affecte plusieurs personnes à cette équipe d'un seul geste, avec sa mission.

        Demande de Sylvain du 12/11/2026 : depuis l'arborescence de l'association, cocher
        plusieurs membres puis « les affecter à une équipe d'intervention terrain avec
        missions ».

        **Elle AJOUTE, elle ne remplace pas**, et c'est la raison d'être de cette action plutôt
        qu'un `PATCH member_ids` depuis le navigateur. Un PATCH envoie la liste entière telle
        que le navigateur la connaissait : deux régulateurs qui affectent en même temps, et le
        second efface les ajouts du premier sans que personne ne le voie. Ici chaque appel est
        une addition, et l'ordre des appels n'a plus d'importance.

        Deux garde-fous qu'un PATCH n'avait pas non plus :

        - on ne peut affecter que des gens **rattachés activement à l'institution de l'équipe**
          (ou à son institution délégataire). Sans ce test, l'action serait un moyen détourné
          d'ajouter n'importe quel compte de la plateforme à n'importe quelle équipe ;
        - un membre **SORTI** est refusé nommément. Il est encore dans l'annuaire — on a besoin
          de savoir qui était là — mais l'envoyer en intervention serait une erreur, et la
          refuser en silence laisserait croire qu'il est parti sur le terrain.

        La mission est optionnelle et vaut pour l'équipe entière (une équipe n'a qu'une mission
        active) : la définir ici évite d'avoir à rouvrir la page Équipes juste après.
        """
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des membres qu'aux équipes de votre "
                          "institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        demandes = request.data.get('utilisateurs') or []
        if not isinstance(demandes, list) or not demandes:
            return Response({"error": "Aucune personne à affecter."},
                            status=status.HTTP_400_BAD_REQUEST)

        institutions = [team.institution_id]
        if team.institution_delegataire_id:
            institutions.append(team.institution_delegataire_id)

        a_ajouter, refuses = _trier_personnes_affectables(institutions, demandes)

        deja = set(team.members.values_list('id', flat=True))
        nouveaux = [u for u in a_ajouter if u not in deja]
        if nouveaux and team.mobilisation_id:
            # Équipe de mission : une personne n'est que dans une équipe par mobilisation.
            from .mobilisations import _deja_en_mission, _noms
            pris = _deja_en_mission(team.mobilisation, list(User.objects.filter(pk__in=nouveaux)), sauf=team)
            if pris:
                return Response({"error": f"Déjà dans une autre équipe de cette mobilisation : {_noms(pris)}."},
                                status=status.HTTP_400_BAD_REQUEST)
        if nouveaux:
            team.members.add(*nouveaux)

        titre = (request.data.get('mission_titre') or '').strip()
        if titre:
            crise = None
            crise_id = request.data.get('crise_id')
            if crise_id:
                try:
                    crise = Crisis.objects.get(id=crise_id)
                except (Crisis.DoesNotExist, ValueError, TypeError):
                    return Response({"error": "Crise introuvable."},
                                    status=status.HTTP_400_BAD_REQUEST)
                validate_crisis_open(crise, field_name="crise_id")
            _definir_mission(request, team, titre, crise)

        campagne = None
        campagne_id = request.data.get('campagne')
        if campagne_id:
            campagne = CampagneDisponibilite.objects.filter(
                pk=campagne_id, institution_id=team.institution_id,
                environment=get_active_environment(request),
            ).first()
            if campagne is None:
                return Response(
                    {"error": "Campagne inconnue pour l'institution de cette équipe."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        creneaux, creneaux_ignores = _creneaux_choisis(
            request.data.get('creneaux'), a_ajouter)
        creneaux_enregistres, hors_periode = _confirmer_tours_de_garde(
            request, campagne, creneaux)
        creneaux_ignores.extend(hors_periode)
        # Le planning de l'équipe est écrit DANS TOUS LES CAS, campagne ou non : c'est lui qui
        # répond à « qui tient ce créneau pour cette équipe », et la rotation ne répond qu'à
        # « qui arme ce tour de garde ».
        creneaux_planning, conflits_planning = _poser_creneaux_planning(
            request, team, creneaux)

        audit_log(
            request=request,
            action_code="AFFECTATION",
            objet_type="Team",
            objet_id=team.id,
            objets_ids=[str(u) for u in nouveaux],
            commentaire=(
                f"Affectation en masse : {len(nouveaux)} personne(s) ajoutée(s) à "
                f"l'équipe « {team.name} »"
                + (f", {len(refuses)} refusée(s)" if refuses else "")
                + (f", mission « {titre} »" if titre else "")
                # Les créneaux pointés sont tracés même quand aucune table ne les stocke
                # (hors campagne) : c'est la seule mémoire de ce qui a été décidé.
                + (f", {len(creneaux)} créneau(x) pointé(s)" if creneaux else "")
            ),
        )

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutes": len(nouveaux),
            "deja_presents": len(a_ajouter) - len(nouveaux),
            # Jamais tus : une affectation partielle qui se présente comme un succès fait
            # partir une équipe incomplète en croyant l'avoir au complet.
            "refuses": refuses,
            "creneaux_pointes": len(creneaux),
            "creneaux_enregistres": creneaux_enregistres,
            "creneaux_ignores": creneaux_ignores,
            "creneaux_planning": creneaux_planning,
            # Deux équipes qui attendent la même personne au même moment : dit, jamais tu.
            "conflits_planning": conflits_planning,
        })

    @action(detail=False, methods=['post'], url_path='creer-avec-membres')
    def creer_avec_membres(self, request):
        """Constitue une équipe d'intervention **neuve** à partir d'une sélection de personnes.

        Demande de Sylvain du 12/11/2026, depuis la grille de disponibilités : « en
        sélectionner plusieurs pour constituer une équipe d'intervention, ou les affecter à
        une équipe déjà en place ». Le second cas est `ajouter-membres` ; celui-ci est le
        premier, et il ne s'y ramène pas — on part d'une page où l'on vient de lire qui est
        libre, et l'équipe n'existe pas encore.

        **Pourquoi une action plutôt que le `POST /teams/` ordinaire.** Trois raisons, dont
        deux de sûreté :

        - `create` exige `IsInstitutionalActor`, c'est-à-dire un TYPE de compte. Un membre du
          bureau d'une association est le plus souvent `UTIL_SIMPLE` ou `SECOURS` : la
          création lui serait refusée alors que c'est exactement lui qui compose les équipes.
          On exige donc ici la qualité qui compte — être au bureau de CETTE association (voir
          `recrutement_association.peut_instruire`), ou administrateur ;
        - `POST /teams/` accepte `members` sans vérifier leur rattachement : il ajouterait
          n'importe quel compte de la plateforme. Ici la sélection passe par le même tri que
          l'affectation (`_trier_personnes_affectables`), et les refus sont **nommés** ;
        - la mission se pose dans le même geste. Créer l'équipe, puis la retrouver dans une
          autre page pour lui donner sa mission, c'est deux écrans pour une seule décision.

        L'équipe est créée **sans échelon** : c'est une équipe opérationnelle, pas un nœud de
        la hiérarchie territoriale (voir `Team.echelon`). Elle peut être rattachée à une
        équipe parente, ce qui la place dans l'arborescence de l'association sans lui donner
        d'échelon propre.
        """
        from .recrutement_association import peut_instruire

        institution_id = request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id \
            else None
        if institution is None:
            return Response({"error": "Institution inconnue."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not peut_instruire(request.user, institution):
            return Response(
                {"error": "Seul le bureau de cette association peut constituer une équipe."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({"error": "Le nom de l'équipe est obligatoire."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            _refuser_equipe_homonyme(nom, institution, get_active_environment(request))
        except ValidationError as refus:
            return Response({"error": refus.detail["name"][0]}, status=status.HTTP_400_BAD_REQUEST)

        demandes = request.data.get('utilisateurs') or []
        if not isinstance(demandes, list) or not demandes:
            return Response({"error": "Aucune personne à affecter."},
                            status=status.HTTP_400_BAD_REQUEST)

        parente = None
        parente_id = request.data.get('equipe_parente')
        if parente_id:
            parente = Team.objects.filter(pk=parente_id, institution=institution).first()
            if parente is None:
                return Response(
                    {"error": "Équipe parente inconnue pour cette association."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not peut_gerer_equipe(request, parente):
                return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        crise = None
        crise_id = request.data.get('crise_id')
        if crise_id:
            try:
                crise = Crisis.objects.get(id=crise_id)
            except (Crisis.DoesNotExist, ValueError, TypeError):
                return Response({"error": "Crise introuvable."},
                                status=status.HTTP_400_BAD_REQUEST)
            validate_crisis_open(crise, field_name="crise_id")
            from types import SimpleNamespace
            _exiger_equipe_admise(SimpleNamespace(institution=institution, institution_delegataire=None), crise)

        campagne = None
        campagne_id = request.data.get('campagne')
        if campagne_id:
            campagne = CampagneDisponibilite.objects.filter(
                pk=campagne_id, institution=institution,
                environment=get_active_environment(request),
            ).first()
            if campagne is None:
                return Response({"error": "Campagne inconnue pour cette association."},
                                status=status.HTTP_400_BAD_REQUEST)

        a_ajouter, refuses = _trier_personnes_affectables([institution.id], demandes)
        # Une équipe vide n'est pas une équipe : on ne la crée pas, et on dit pourquoi chaque
        # personne a été écartée. La créer quand même laisserait une coquille dans
        # l'arborescence, que personne ne viendrait nettoyer.
        if not a_ajouter:
            return Response(
                {"error": "Aucune des personnes sélectionnées ne peut rejoindre une équipe "
                          "de cette association.",
                 "refuses": refuses},
                status=status.HTTP_400_BAD_REQUEST,
            )

        team = Team.objects.create(
            name=nom, institution=institution, equipe_parente=parente,
            description=(request.data.get('description') or '').strip() or None,
            environment=get_active_environment(request),
        )
        team.members.add(*a_ajouter)
        # Les salons naissent avec l'équipe, ici comme dans perform_create : une équipe
        # d'intervention constituée dans l'urgence est précisément celle qui a besoin de
        # pouvoir se parler tout de suite.
        from .matrix import provisionner_salons_equipe

        provisionner_salons_equipe(team, get_active_environment(request), request)

        titre = (request.data.get('mission_titre') or '').strip()
        if titre:
            _definir_mission(request, team, titre, crise)
        elif crise is not None:
            # Rattachement à la crise même sans mission : affecter une équipe à une crise est
            # une décision à part entière, et l'exiger accompagnée d'un titre de mission
            # forcerait à inventer une phrase (même chemin que `assigner_crise`).
            _rattacher_equipe_a_crise(team, crise)

        creneaux, creneaux_ignores = _creneaux_choisis(
            request.data.get('creneaux'), a_ajouter)
        creneaux_enregistres, hors_periode = _confirmer_tours_de_garde(
            request, campagne, creneaux)
        creneaux_ignores.extend(hors_periode)
        creneaux_planning, conflits_planning = _poser_creneaux_planning(
            request, team, creneaux)

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            objets_ids=[str(u) for u in a_ajouter],
            crise=crise,
            commentaire=(
                f"Équipe d'intervention « {team.name} » constituée avec "
                f"{len(a_ajouter)} personne(s)"
                + (f", {len(refuses)} écartée(s)" if refuses else "")
                + (f", mission « {titre} »" if titre else "")
                + (f", {len(creneaux)} créneau(x) pointé(s)" if creneaux else "")
            ),
        )

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutes": len(a_ajouter),
            "deja_presents": 0,
            # Jamais tus : une équipe constituée à six quand on en a coché huit doit le dire.
            "refuses": refuses,
            "creneaux_pointes": len(creneaux),
            "creneaux_enregistres": creneaux_enregistres,
            "creneaux_ignores": creneaux_ignores,
            "creneaux_planning": creneaux_planning,
            "conflits_planning": conflits_planning,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='definir-delegation')
    def definir_delegation(self, request, pk=None):
        """Délègue l'équipe à une institution/association qui la gère au quotidien pour le
        compte de l'institution responsable — réservé à l'institution responsable elle-même
        (déléguer plus loin reste sa décision, jamais celle de la déléguée en place)."""
        team = self.get_object()
        if not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut la déléguer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        institution_id = request.data.get('institution_id')
        try:
            institution = Institution.objects.get(id=institution_id)
        except (Institution.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Institution introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if institution.id == team.institution_id:
            return Response(
                {"error": "L'institution délégataire doit être différente de l'institution responsable."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        commentaire = (request.data.get('commentaire') or '').strip()

        TeamDelegation.objects.filter(team=team, active=True).update(
            active=False, date_fin=timezone.now()
        )
        TeamDelegation.objects.create(
            team=team, institution=institution, commentaire=commentaire,
            environment=get_active_environment(request),
        )
        team.institution_delegataire = institution
        team.save(update_fields=['institution_delegataire'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Équipe déléguée à {institution.nom}",
        )
        _notifier_contacts_institution(
            request, institution, "Délégation d'équipe",
            f"Votre institution a été désignée pour gérer l'équipe « {team.name} ».",
        )
        _notifier_membres_equipe(
            request, team, "Équipe déléguée",
            f"Votre équipe est désormais gérée par {institution.nom}.",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='retirer-delegation')
    def retirer_delegation(self, request, pk=None):
        """Met fin à la délégation en cours de l'équipe — réservé à l'institution responsable."""
        team = self.get_object()
        if not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut retirer sa délégation."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not team.institution_delegataire_id:
            return Response({"error": "Cette équipe n'est pas déléguée."}, status=status.HTTP_400_BAD_REQUEST)

        ancienne = team.institution_delegataire
        TeamDelegation.objects.filter(team=team, active=True).update(
            active=False, date_fin=timezone.now()
        )
        team.institution_delegataire = None
        team.save(update_fields=['institution_delegataire'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Délégation à {ancienne.nom} retirée",
        )
        _notifier_contacts_institution(
            request, ancienne, "Fin de délégation d'équipe",
            f"Votre institution n'est plus en charge de l'équipe « {team.name} ».",
        )
        _notifier_membres_equipe(
            request, team, "Fin de délégation",
            f"{ancienne.nom} ne gère plus votre équipe.",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='assigner-ressource')
    def assigner_ressource(self, request, pk=None):
        """Ajoute une offre (bénévole seul, bénévole+matériel, ou matériel seul) comme
        ressource de l'équipe, rattachée à sa mission active s'il y en a une (facultative depuis
        le 20/10/2026, voir _affecter_ressource) — voir Team.mission_active. Ajoute
        aussi l'auteur de l'offre comme membre de l'équipe, comme le faisait déjà l'ancien
        mécanisme de "missions" assignées."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des ressources qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        refus = _refus_de_prendre_la_ressource(request, team, offer)
        if refus:
            return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)

        _affecter_ressource(request, team, offer)

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=False, methods=['post'], url_path='depuis-offres', permission_classes=[IsInstitutionalActor])
    def depuis_offres(self, request):
        """POST /api/teams/depuis-offres/ {nom, couleur?, description?, crise, offres[]} -- crée une
        équipe à partir de bénévoles spontanés (offres d'aide), en un geste depuis la cellule de
        crise (23/11/2026).

        Mêmes règles que les deux gestes qu'il enchaîne : la création d'équipe (perform_create :
        institution de l'appelant, salons, main courante) puis l'affectation de chaque offre
        (_affecter_ressource : offre retenue, bénévole invité et ajouté, lien de confirmation).
        Tout ou rien : une offre déjà retenue ailleurs fait échouer l'ensemble, sans équipe
        à moitié créée."""
        nom = (request.data.get('nom') or '').strip()[:100]
        offre_ids = request.data.get('offres') or []
        crise = Crisis.objects.filter(pk=request.data.get('crise') or None,
                                      environment=get_active_environment(request)).first()
        if not nom:
            return Response({"error": "Donnez un nom à l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        # « Nouvelle équipe » depuis le poste Logistique (30/11/2026) : une équipe sans bénévole au
        # départ, que l'on complète ensuite (ou que l'on rattache à une équipe comme sous-équipe).
        sans_benevoles = request.data.get('sans_benevoles') is True
        if not isinstance(offre_ids, list) or (not offre_ids and not sans_benevoles):
            return Response({"error": "Sélectionnez au moins un bénévole."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            offres = list(Offer.objects.filter(pk__in=offre_ids, environment=get_active_environment(request)))
        except (ValueError, DjangoValidationError):
            return Response({"error": "Identifiant d'offre invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if len(offres) != len(set(map(str, offre_ids))):
            return Response({"error": "Une ou plusieurs offres sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)
        retenues = [o for o in offres if o.status != Status.AVAILABLE or o.actif is False]
        if retenues:
            return Response({"error": f"{len(retenues)} offre(s) ne sont plus disponibles (déjà retenues ou retirées) : "
                                      "rechargez la liste."}, status=status.HTTP_409_CONFLICT)
        serializer = TeamSerializer(data={
            'name': nom, 'color': (request.data.get('couleur') or '#3b82f6')[:7],
            'description': (request.data.get('description') or '')[:2000] or None,
            'assigned_crisis_ids': [str(crise.id)],
        }, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            self.perform_create(serializer)
            team = serializer.instance
            for offre in offres:
                _affecter_ressource(request, team, offre)
            audit_log(request=request, action_code="CREATION", objet_type="Team", objet_id=team.id, crise=crise,
                      commentaire=(f"Équipe « {team.name} » constituée de {len(offres)} bénévole(s) spontané(s)" if offres
                                   else f"Équipe « {team.name} » créée depuis la cellule de crise"))
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='assigner-ressources')
    def assigner_ressources(self, request, pk=None):
        """Affecte plusieurs offres d'un coup à cette équipe existante (page Signalements,
        « Affecter à une équipe », demande utilisateur du 20/10/2026) : mêmes règles
        qu'assigner_ressource, offre par offre, mission comprise (facultative). Les offres déjà affectées à l'équipe
        sont ignorées (pas de second email de confirmation)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des ressources qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_ids = request.data.get('offer_ids') or []
        if not isinstance(offer_ids, list) or not offer_ids:
            return Response({"error": "Aucune offre sélectionnée."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            offres = list(Offer.objects.filter(pk__in=offer_ids))
        except (ValueError, DjangoValidationError):
            return Response({"error": "Identifiant d'offre invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if len(offres) != len(set(map(str, offer_ids))):
            return Response({"error": "Une ou plusieurs offres sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)

        deja_affectees = set(team.assigned_offers.filter(pk__in=[o.pk for o in offres]).values_list('pk', flat=True))
        # Tout ou rien, et avant la première écriture.
        for offer in offres:
            refus = None if offer.pk in deja_affectees else _refus_de_prendre_la_ressource(request, team, offer)
            if refus:
                return Response({"error": f"« {offer.title} » : {refus}"}, status=status.HTTP_403_FORBIDDEN)
        ajoutees = 0
        with transaction.atomic():
            for offer in offres:
                if offer.pk in deja_affectees:
                    continue
                _affecter_ressource(request, team, offer)
                ajoutees += 1

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutees": ajoutees,
            "deja_affectees": len(deja_affectees),
        })

    @action(detail=True, methods=['post'], url_path='supprimer', permission_classes=[IsInstitutionalActor])
    def supprimer(self, request, pk=None):
        """Suppression DÉFINITIVE (demande utilisateur du 20/10/2026), à côté de la désactivation
        réversible (DELETE, perform_destroy). Réservée à l'institution responsable (comme la
        délégation) ou à un administrateur. Les ressources retenues par l'équipe redeviennent
        disponibles ; dossiers, points, plans et journaux radio sont conservés, sans équipe
        (SET_NULL) ; délégations, engagements et canaux de l'équipe sont supprimés avec elle."""
        team = self.get_object()
        if team.institution_id and not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut la supprimer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            for offer in team.assigned_offers.all():
                _liberer_ressource(team, offer)
            audit_log(
                request=request,
                action_code="SUPPRESSION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=f"Suppression définitive de l'équipe : {team.name}",
            )
            team.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='retirer-ressource')
    def retirer_ressource(self, request, pk=None):
        """Retire une offre des ressources de l'équipe — ne vide le lien Offer.mission que s'il
        pointait bien vers la mission active de CETTE équipe (une offre déjà réaffectée
        ailleurs entre-temps ne doit pas se faire couper son lien par erreur)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez retirer des ressources que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if not team.assigned_offers.filter(pk=offer.pk).exists():
            return Response({"error": "Cette offre n'est pas une ressource de cette équipe."},
                            status=status.HTTP_400_BAD_REQUEST)

        team.assigned_offers.remove(offer)
        # Redevient disponible pour une autre équipe — symétrique du passage à INDISPONIBLE
        # dans assigner_ressource, sauf si l'offre a été basculée ailleurs entre-temps.
        _liberer_ressource(team, offer)

        audit_log(
            request=request,
            action_code="SUPPRESSION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Ressource retirée : « {offer.title} »",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='definir-statut-ressource')
    def definir_statut_ressource(self, request, pk=None):
        """Fait avancer manuellement le statut d'engagement d'une ressource assignée (en
        attente / confirmé / en transit / arrivé / décliné) — sans contrainte de séquence,
        contrairement au canal public (EngagementRessourcePublicView) : l'équipe peut sauter
        directement à "arrivé" si elle l'apprend par un autre biais."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez modifier le statut des ressources que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            engagement = offer.engagement
        except EngagementRessource.DoesNotExist:
            return Response({"error": "Cette offre n'a pas d'engagement à suivre."}, status=status.HTTP_400_BAD_REQUEST)
        if engagement.team_id != team.id:
            return Response({"error": "Cette offre est engagée auprès d'une autre équipe."},
                            status=status.HTTP_403_FORBIDDEN)

        statut = request.data.get('statut')
        if statut not in StatutEngagementRessource.values:
            return Response({"error": "Statut invalide."}, status=status.HTTP_400_BAD_REQUEST)

        engagement.statut = statut
        now = timezone.now()
        if statut == StatutEngagementRessource.CONFIRME and not engagement.date_confirmation:
            engagement.date_confirmation = now
        elif statut == StatutEngagementRessource.EN_TRANSIT and not engagement.date_transit:
            engagement.date_transit = now
        elif statut == StatutEngagementRessource.ARRIVE and not engagement.date_arrivee:
            engagement.date_arrivee = now
        elif statut == StatutEngagementRessource.RENTRE and not engagement.date_retour:
            engagement.date_retour = now
        engagement.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Ressource « {offer.title} » — statut : {engagement.get_statut_display()}",
        )

        # Angle mort relevé en audit : contrairement à assigner_ressource (email systématique
        # via send_engagement_confirmation_email), un changement de statut manuel ultérieur ne
        # notifiait jamais la personne/l'entreprise ayant proposé la ressource.
        destinataire_email = offer.author.email if offer.author_id else offer.email_offer
        titre = f"Ressource « {offer.title} » : statut mis à jour"
        message = f"Le statut de votre ressource « {offer.title} » est désormais : {engagement.get_statut_display()}."
        if offer.author_id:
            Notification.objects.create(
                utilisateur=offer.author, titre=titre, message=message, environment=engagement.environment,
            )
        if destinataire_email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[destinataire_email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email statut ressource : {e}")

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='creer-dossier')
    def creer_dossier(self, request, pk=None):
        """Crée un dossier directement pour l'équipe, sans demande/signalement d'origine — pour
        une mission générale (garde du feu, surveillance d'un site...). Peuple les participants
        et l'historique comme les dossiers créés par affectation d'une demande (voir
        populate_dossier_participants_and_notify), pour que Suivi/commentaires/photos
        fonctionnent identiquement."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez créer un dossier que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        titre = (request.data.get('titre') or '').strip()
        description = (request.data.get('description') or '').strip()
        if not titre or not description:
            return Response(
                {"error": "Le titre et la description du dossier sont obligatoires."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        crise_id = request.data.get('crise_id')
        try:
            crise = Crisis.objects.get(id=crise_id)
        except (Crisis.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        validate_crisis_open(crise, field_name="crise_id")

        priorite = request.data.get('priorite') or Dossier.Priorite.NORMALE
        if priorite not in Dossier.Priorite.values:
            return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)

        dossier = Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
            crise=crise,
            equipe=team,
            mission=team.mission_active,
            titre=titre,
            description=description,
            priorite=priorite,
            statut=Dossier.Statut.AFFECTE,
            environment=get_active_environment(request),
        )
        populate_dossier_participants_and_notify(dossier, equipe=team)
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Création",
            commentaire=f"Dossier créé directement pour la mission de l'équipe {team.name}",
            environment=dossier.environment,
        )

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Dossier",
            objet_id=dossier.id,
            commentaire=f"Création dossier (sans demande) : {dossier}",
        )

        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='lier-point')
    def lier_point(self, request, pk=None):
        """Rattache un point opérationnel existant (regroupement des moyens, carburant...) à
        l'équipe, pour se regrouper/se restaurer/faire le plein avant ou pendant une mission —
        voir PointOperationnel.equipe. Réservé aux points pas déjà rattachés à une AUTRE
        équipe : reprendre le point de quelqu'un d'autre depuis ce raccourci serait surprenant,
        la réaffectation manuelle reste possible depuis la fiche du point elle-même."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez lier un point qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        point_id = request.data.get('point_id')
        try:
            point = PointOperationnel.objects.get(id=point_id, environment=team.environment)
        except (PointOperationnel.DoesNotExist, ValueError, TypeError, DjangoValidationError):
            return Response({"error": "Point introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if point.equipe_id and point.equipe_id != team.id:
            return Response(
                {"error": "Ce point est déjà rattaché à une autre équipe."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Le point doit relever de l'appelant (22/12/2026) : l'équipe rattachée tient ensuite son
        # registre de présence et son stock. Le sien, celui d'une crise qu'il pilote, ou un
        # point que personne ne tient encore sur une crise où il intervient.
        if not administre(request, point):
            from . import role_crise
            from .pilotage_centres import institutions_du_point
            tenu_par = institutions_du_point(point)
            miennes = set(role_crise.institutions_de(request))
            a_moi = bool(tenu_par & miennes)
            pilote = point.crise_id is not None and role_crise.est_gestionnaire(request, point.crise)
            libre = not tenu_par and (point.crise_id is None or role_crise.est_membre(request, point.crise))
            if not (a_moi or pilote or libre):
                return Response({"error": "Ce point est tenu par une autre institution : demandez-lui de le rattacher."},
                                status=status.HTTP_403_FORBIDDEN)

        if point.crise_id:
            refus = _refus_equipe_privee_sur_crise(team, point.crise)
            if refus:
                return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)
        point.equipe = team
        point.save(update_fields=['equipe'])
        if point.crise_id:
            _rattacher_equipe_a_crise(team, point.crise)
            # Voir assigner_crise : même invariant spécialités ↔ crise.
            affecter_competences_aux_crises(team, request)
            _assurer_implication_impliquee(request, team.institution_id, point.crise)

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Point lié : « {point.nom} » ({point.type.libelle})",
        )
        _notifier_membres_equipe(
            request, team, "Point rattaché à votre équipe",
            f"Le point « {point.nom} » ({point.type.libelle}) est désormais rattaché à votre équipe.",
        )

        return Response(PointOperationnelSerializer(point, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='assigner-crise')
    def assigner_crise(self, request, pk=None):
        """Rattache l'équipe à une crise (Team.assigned_crises) — purement additif (`.add()`,
        jamais un `.set()` qui écraserait les crises déjà assignées), même geste que
        PlanViewSet.activer. Nécessaire en plus de lier_point : une équipe peut être liée à un
        point d'une crise (PointOperationnel.equipe) SANS que la crise elle-même apparaisse
        dans Team.assigned_crises — deux champs distincts, or plusieurs vues s'appuient
        spécifiquement sur ce second champ (recrutement scopé à la crise, ressources
        mobilisées, matching hébergement) : un oubli ici les laisse silencieusement vides."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez assigner une crise qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        crise_id = request.data.get('crise_id')
        try:
            crise = Crisis.objects.get(id=crise_id)
        except (Crisis.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        refus = _refus_equipe_privee_sur_crise(team, crise)
        if refus:
            return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)

        _rattacher_equipe_a_crise(team, crise)
        # Les spécialités de la fiche équipe doivent exister comme AffectationCompetence SUR
        # CETTE CRISE, sinon meilleure_equipe_pour_competence ne connaît pas l'équipe et aucune
        # demande ne lui est jamais suggérée : une équipe EXISTANTE rattachée à une nouvelle
        # crise (le cas courant du wizard de démarrage) restait muette, alors qu'une équipe
        # créée au même moment fonctionnait. Strictement additif (voir
        # affecter_competences_aux_crises).
        affecter_competences_aux_crises(team, request)
        _assurer_implication_impliquee(request, team.institution_id, crise)
        _notifier_membres_equipe(
            request, team, "Équipe rattachée à une crise",
            f"Votre équipe est désormais rattachée à la crise « {crise.name} ».",
        )

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Crise assignée : « {crise.name} »",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='provisionner-canal-meshcore')
    def provisionner_canal_meshcore(self, request, pk=None):
        """Crée (ou régénère) LE canal MeshCore privé de cette équipe, et envoie ses
        informations (nom + clé) en DM à chaque membre équipé d'un nœud MeshCore personnel
        actif — répond au problème de routage des DM (MessageMeshLog.equipe résolu via
        `expediteur.teams.first()`, arbitraire dès qu'un utilisateur appartient à plusieurs
        équipes) : un message de canal, lui, appartient sans ambiguïté à l'équipe du canal.

        `regenerer=true` génère une nouvelle clé (l'ancienne cesse de fonctionner pour qui l'a
        déjà) et la renvoie à tous les membres ACTUELS uniquement — c'est le mécanisme de
        révocation : retirer un membre problématique de l'équipe puis régénérer coupe son
        accès, sans avoir à suivre individuellement qui a reçu quelle clé.

        Ne pousse rien à distance sur les nœuds personnels (impossible : un canal MeshCore se
        configure localement sur chaque appareil, voir docstring de CanalMeshCore) — le
        destinataire du DM doit configurer le canal lui-même sur son propre nœud. Le
        service-pont, en revanche, provisionne automatiquement sa copie du canal sur le
        companion partagé (voir CompagnonMeshCoreViewSet.canaux_a_provisionner et
        boucle_provisionnement_canaux côté pont), pour pouvoir y envoyer/recevoir en son nom."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un canal MeshCore que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        regenerer = bool(request.data.get('regenerer'))
        canal = getattr(team, 'canal_meshcore', None)
        if regenerer and canal is not None and canal.cle_fournie:
            return Response({"error": "La clé de ce canal vient de votre structure : la plateforme ne la remplace pas. "
                                      "Saisissez la nouvelle clé dans « Personnaliser »."}, status=status.HTTP_400_BAD_REQUEST)
        canal_nouveau = canal is None
        if canal is None:
            canal = CanalMeshCore.objects.create(
                equipe=team, institution=team.institution,
                nom=f"Équipe {team.name}"[:32],
                cle_partagee_hex=secrets.token_hex(16),
                sur_passerelle=True, personnalise=True,   # créé à la main, comme avant le 25/11/2026
                environment=get_active_environment(request),
            )
        elif regenerer:
            # Avant d'écraser canal_idx/compagnon : si l'ancien canal était déjà provisionné
            # sur un companion, on garde une trace de CET emplacement précis pour que le pont
            # puisse le libérer lui-même 48h plus tard (voir CanalMeshCoreObsolete) -- une fois
            # canal.save() exécuté ci-dessous, cette information n'existe plus nulle part
            # ailleurs.
            # Un ancien slot par radio où le canal était installé (ProvisionCanalMeshCore).
            for provision in canal.provisions.all():
                CanalMeshCoreObsolete.objects.create(
                    canal=canal, compagnon_id=provision.compagnon_id, canal_idx=provision.canal_idx,
                    supprimer_apres=timezone.now() + datetime.timedelta(hours=48),
                    environment=get_active_environment(request),
                )
            canal.cle_partagee_hex = secrets.token_hex(16)
            canal.save(update_fields=['cle_partagee_hex'])
            # La clé change : les slots actuels ne correspondent plus à rien, chaque pont doit
            # réinstaller le canal avec la nouvelle clé (voir canaux_a_provisionner).
            canal.provisions.all().delete()

        compagnon = _compagnon_pour_equipe(CompagnonMeshCore, team)

        destinataires = []
        if compagnon is not None:
            noeuds = NoeudMeshUtilisateur.objects.filter(utilisateur__in=team.members.all(), actif=True).select_related('utilisateur')
            for noeud in noeuds:
                MessageMeshLog.objects.create(
                    compagnon=compagnon,
                    direction=DirectionMessageMesh.SORTANT,
                    contact_pubkey_hex=noeud.pubkey_hex,
                    # Clé en premier (copier-coller plus facile, demande explicite) et message
                    # volontairement court : un message plus long échoue nettement plus souvent
                    # en LoRa (temps d'antenne plus long = plus exposé aux collisions/erreurs),
                    # constaté en pratique ce soir — 0% de réussite au-delà de ~75 octets contre
                    # ~50% pour un message très court, dans les mêmes conditions radio.
                    contenu=f"{canal.cle_partagee_hex} - {canal.nom}",
                    statut=StatutMessageMesh.EN_ATTENTE,
                    expediteur=request.user,
                    equipe=team,
                    environment=get_active_environment(request),
                )
                destinataires.append(noeud.utilisateur_id)

        audit_log(
            request=request,
            action_code="CREATION" if canal_nouveau else "MODIFICATION",
            objet_type="CanalMeshCore",
            objet_id=canal.id,
            commentaire=(
                f"Canal MeshCore {'régénéré' if regenerer else 'provisionné'} pour l'équipe « {team.name} » "
                f"— clé envoyée à {len(destinataires)} membre(s) équipé(s)."
            ),
        )

        return Response({
            "canal_id": str(canal.id),
            "nom": canal.nom,
            "destinataires": len(destinataires),
            "compagnon_disponible": compagnon is not None,
        })

    @action(detail=True, methods=['post'], url_path='provisionner-salon-matrix')
    @_sans_matrix
    def provisionner_salon_matrix(self, request, pk=None):
        """Active le salon Matrix privé de cette équipe (voir SalonMatrixEquipe) -- ne crée que
        la ligne côté Django, `room_id` reste vide tant que le pont matrix-bridge ne l'a pas
        créé côté Synapse (poll périodique, voir matrix-bridge/bridge.py). Idempotent : rappeler
        cette action sur un salon déjà provisionné ne fait rien de plus (le pont resynchronise
        déjà les membres en continu, pas besoin d'un second déclenchement manuel)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un salon Matrix que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        environment = get_active_environment(request)
        # LES DEUX salons, depuis le 11/11/2026 : toute équipe a un salon Intervenants et un
        # salon Encadrement. Provisionner le seul salon général laisserait l'encadrement sans
        # endroit pour se parler, et il faudrait un second geste que personne ne devinerait.
        salons = []
        for type_salon in (TypeSalonEquipe.INTERVENANTS, TypeSalonEquipe.ENCADREMENT):
            salon, cree = SalonMatrixEquipe.objects.get_or_create(
                equipe=team, type=type_salon, crise=None, defaults={"environment": environment},
            )
            salons.append(salon)
            audit_log(
                request=request,
                action_code="CREATION" if cree else "MODIFICATION",
                objet_type="SalonMatrixEquipe",
                objet_id=salon.id,
                commentaire=(
                    f"Salon Matrix {salon.get_type_display()} "
                    f"{'provisionné' if cree else 'déjà actif'} pour l'équipe « {team.name} »."
                ),
            )

        return Response(
            SalonMatrixEquipeSerializer(salons, many=True, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='definir-encadrement')
    def definir_encadrement(self, request, pk=None):
        """Désigne les membres qui forment l'encadrement de CETTE équipe.

        Demande du 11/11/2026 : le statut d'encadrement se définit depuis la page de l'équipe.
        Il est **par équipe** — la même personne peut encadrer son département et n'être
        qu'intervenante ailleurs — ce que ni `leader` ni `regulateur` (une seule personne
        chacun) ni `AffectationRoleOperationnel` (par institution) ne pouvaient porter.

        Action dédiée plutôt qu'un champ inscriptible par PATCH, pour deux garanties qu'un
        PATCH ne donne pas : **un encadrant doit être membre de l'équipe** (l'encadrement est
        une qualité au sein de l'équipe, pas une appartenance de plus), et le changement est
        journalisé — il décide de la composition d'un salon Matrix, donc de qui lit quoi.

        Remplace la liste entière (`set`), ce qui rend l'appel idempotent et permet de retirer
        quelqu'un sans action de retrait séparée."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez définir l'encadrement que des équipes de votre "
                          "institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        ids = request.data.get('membres_encadrement')
        if ids is None:
            return Response(
                {"error": "Le champ 'membres_encadrement' est requis (liste d'identifiants, "
                          "éventuellement vide pour retirer tout l'encadrement)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(ids, list):
            return Response({"error": "'membres_encadrement' doit être une liste."},
                            status=status.HTTP_400_BAD_REQUEST)

        membres = list(team.members.filter(id__in=ids))
        hors_equipe = set(str(i) for i in ids) - {str(m.id) for m in membres}
        if hors_equipe:
            # Refus explicite plutôt qu'un filtrage silencieux : désigner quelqu'un qui n'est
            # pas de l'équipe est une erreur de saisie, et l'ignorer ferait croire que
            # l'encadrement a été posé.
            return Response(
                {"error": "Ces personnes ne sont pas membres de l'équipe : "
                          + ", ".join(sorted(hors_equipe))
                          + ". Ajoutez-les à l'équipe avant de les désigner comme encadrement.",
                 "hors_equipe": sorted(hors_equipe)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        _poser_encadrement(request, team, membres)

        return Response(TeamSerializer(team, context={'request': request}).data)

    # ── Organiser les équipes d'une association depuis la page Membres (16/12/2026) ─────────
    #
    # Demande de Sylvain : « la vue équipe doit permettre de créer des équipes, sous-équipes,
    # équipes par spécialités, et de valider qui est cadre ». Les actions existantes servaient
    # la constitution d'une équipe d'intervention à partir d'une sélection (jamais vide) ; ici on
    # bâtit l'organisation elle-même, qui peut commencer par une équipe sans personne.

    def _parente_valide(self, request, institution, parente_id, equipe=None):
        """L'équipe parente demandée, vérifiée : même institution, gérable par l'appelant, et
        pas l'équipe elle-même ni l'une de ses descendantes (sinon l'arbre boucle)."""
        if not parente_id:
            return None
        parente = Team.objects.filter(pk=parente_id, institution=institution, actif=True).first()
        if parente is None:
            raise ValidationError({"error": "Équipe parente inconnue pour cette association."})
        if equipe is not None:
            courante, vues = parente, set()
            while courante is not None and courante.pk not in vues:
                if courante.pk == equipe.pk:
                    raise ValidationError({"error": "Une équipe ne peut pas être rattachée à elle-même "
                                                    "ni à l'une de ses sous-équipes."})
                vues.add(courante.pk)
                courante = courante.equipe_parente
        if not peut_gerer_equipe(request, parente):
            raise PermissionDenied(MESSAGE_REFUS)
        return parente

    @staticmethod
    def _competences(ids):
        if ids is None:
            return None
        if not isinstance(ids, list):
            raise ValidationError({"error": "'competences' doit être une liste."})
        trouvees = list(Competence.objects.filter(id__in=ids))
        if len(trouvees) != len(set(str(i) for i in ids)):
            raise ValidationError({"error": "Spécialité inconnue."})
        return trouvees

    @action(detail=False, methods=['post'], url_path='creer-equipe')
    def creer_equipe(self, request):
        """Crée une équipe de l'association : nom, rattachement facultatif (sous-équipe),
        spécialités, et éventuellement ses premiers membres, son chef et ses cadres.

        Contrairement à `creer-avec-membres`, une équipe sans personne est permise : on pose
        d'abord l'organisation (« Secours », « Logistique », leurs sous-équipes), on la remplit
        ensuite. Le droit est celui du bureau de l'association (ou des cadres de l'équipe
        parente), quel que soit le type de compte."""
        from .recrutement_association import peut_instruire

        institution = Institution.objects.filter(pk=request.data.get('institution')).first() \
            if request.data.get('institution') else None
        if institution is None:
            return Response({"error": "Institution inconnue."}, status=status.HTTP_400_BAD_REQUEST)
        env = get_active_environment(request)
        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({"error": "Le nom de l'équipe est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            _refuser_equipe_homonyme(nom, institution, env)
        except ValidationError as refus:
            return Response({"error": refus.detail["name"][0]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            parente = self._parente_valide(request, institution, request.data.get('equipe_parente'))
            competences = self._competences(request.data.get('competences'))
        except ValidationError as refus:
            return Response(refus.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as refus:
            return Response({"error": str(refus.detail)}, status=status.HTTP_403_FORBIDDEN)
        # Sans parente, seul le bureau crée une équipe ; sous une parente, ses cadres aussi.
        if parente is None and not peut_instruire(request.user, institution) \
                and effective_role_or_none(request) != UserRole.ADMINISTRATOR:
            return Response({"error": "Seul le bureau de cette association peut créer une équipe "
                                      "à la racine de son organisation."}, status=status.HTTP_403_FORBIDDEN)

        demandes = request.data.get('membres') or []
        if not isinstance(demandes, list):
            return Response({"error": "'membres' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)
        a_ajouter, refuses = _trier_personnes_affectables([institution.id], demandes) if demandes else ([], [])
        presents = {str(u) for u in a_ajouter}
        cadres = [str(c) for c in (request.data.get('cadres') or [])]
        chef = request.data.get('chef') or None
        hors = sorted((set(cadres) | ({str(chef)} if chef else set())) - presents)
        if hors:
            return Response({"error": "Le chef et les cadres doivent faire partie des membres retenus de l'équipe.",
                             "hors_equipe": hors, "refuses": refuses}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            team = Team.objects.create(
                name=nom, institution=institution, equipe_parente=parente, environment=env,
                description=(request.data.get('description') or '').strip() or None,
                leader_id=chef,
            )
            if a_ajouter:
                team.members.add(*a_ajouter)
            if competences:
                team.competences.set(competences)
            if cadres:
                _poser_encadrement(request, team, list(User.objects.filter(id__in=cadres)))
        from .matrix import provisionner_salons_equipe
        provisionner_salons_equipe(team, env, request)
        audit_log(request=request, action_code="CREATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"Équipe « {team.name} » créée"
                              + (f" sous « {parente.name} »" if parente else "")
                              + f", {len(a_ajouter)} membre(s).")
        team.refresh_from_db()
        return Response({"team": TeamSerializer(team, context=self.get_serializer_context()).data,
                         "ajoutes": len(a_ajouter), "refuses": refuses}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='modifier-structure')
    def modifier_structure(self, request, pk=None):
        """Renomme une équipe, change son rattachement, ses spécialités ou son chef. Seuls les
        champs envoyés changent. Le chef doit être membre de l'équipe ; le retirer : `chef: null`."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team) or not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        champs = []
        donnees = request.data
        try:
            if 'nom' in donnees:
                nom = (donnees.get('nom') or '').strip()
                if not nom:
                    return Response({"error": "Le nom de l'équipe est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
                if nom != team.name:
                    _refuser_equipe_homonyme(nom, team.institution, team.environment, sauf=team)
                    team.name = nom
                    champs.append('name')
            if 'description' in donnees:
                team.description = (donnees.get('description') or '').strip() or None
                champs.append('description')
            if 'equipe_parente' in donnees:
                parente = self._parente_valide(request, team.institution, donnees.get('equipe_parente'), equipe=team)
                if parente is None and team.equipe_parente_id is not None:
                    from .recrutement_association import peut_instruire
                    if not peut_instruire(request.user, team.institution) \
                            and not administre(request, team):
                        raise PermissionDenied("Seul le bureau peut placer une équipe à la racine de l'organisation.")
                team.equipe_parente = parente
                champs.append('equipe_parente')
            if 'chef' in donnees:
                chef = donnees.get('chef') or None
                if chef and not team.members.filter(pk=chef).exists():
                    return Response({"error": "Le chef doit être membre de l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
                team.leader_id = chef
                champs.append('leader')
            competences = self._competences(donnees.get('competences')) if 'competences' in donnees else None
        except ValidationError as refus:
            detail = refus.detail
            if isinstance(detail, dict) and 'name' in detail:
                detail = {"error": detail['name'][0]}
            return Response(detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as refus:
            return Response({"error": str(refus.detail)}, status=status.HTTP_403_FORBIDDEN)
        if champs:
            team.save(update_fields=champs)
        if competences is not None:
            team.competences.set(competences)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"Équipe « {team.name} » : " + ", ".join(champs + (['spécialités'] if competences is not None else [])) + " modifié(s).")
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='retirer-membres')
    def retirer_membres(self, request, pk=None):
        """Retire des personnes de l'équipe (et donc de son encadrement et de la place de chef)."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team) or not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        ids = request.data.get('utilisateurs')
        if not isinstance(ids, list) or not ids:
            return Response({"error": "Aucune personne à retirer."}, status=status.HTTP_400_BAD_REQUEST)
        partants = list(team.members.filter(id__in=ids))
        if not partants:
            return Response({"error": "Ces personnes ne sont pas membres de l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
        team.membres_encadrement.remove(*partants)
        team.members.remove(*partants)
        if team.leader_id and any(p.pk == team.leader_id for p in partants):
            team.leader = None
            team.save(update_fields=['leader'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  objets_ids=[str(p.pk) for p in partants],
                  commentaire=f"{len(partants)} personne(s) retirée(s) de l'équipe « {team.name} ».")
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)


    def _est_cadre(self, request, team) -> bool:
        """« Cadre » (accord utilisateur du 26/09) : acteur institutionnel au sens large, OU le
        chef d'équipe lui-même -- même définition réutilisée pour le compteur d'engagement et
        pour le bouton « Vu » (accusé de réception réservé aux cadres, voir
        salon_matrix_reagir)."""
        if IsInstitutionalActor().has_permission(request, self):
            return True
        return bool(team.leader_id) and team.leader_id == request.user.id

    @action(detail=True, methods=['post'], url_path='demarrer-engagement')
    def demarrer_engagement(self, request, pk=None):
        """Pose engagement_debut=maintenant si l'équipe n'est pas déjà engagée (idempotent) --
        voir Team.engagement_debut. Réservé aux cadres (décision utilisateur du 26/09 : manuel
        dans les deux sens, aucune inférence automatique depuis l'activité)."""
        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)
        if not team.engagement_debut:
            team.engagement_debut = timezone.now()
            team.save(update_fields=['engagement_debut'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                commentaire=f"Équipe « {team.name} » engagée.",
            )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='mettre-au-repos')
    def mettre_au_repos(self, request, pk=None):
        """Repasse engagement_debut à None -- voir demarrer_engagement, même garde cadre."""
        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)
        if team.engagement_debut:
            team.engagement_debut = None
            team.save(update_fields=['engagement_debut'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                commentaire=f"Équipe « {team.name} » mise au repos.",
            )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['get', 'post'], url_path='salon-matrix-messages')
    @_sans_matrix
    def salon_matrix_messages(self, request, pk=None):
        """Chat intégré à la vue équipe (pas de fenêtre séparée / lien Element, demande
        explicite de Sylvain le 24/09). Contrairement à une première version qui tentait de
        donner à chaque utilisateur un jeton Matrix personnel (voir mémoire de session --
        impossible : l'API admin Synapse "login as user" est retirée dès que MAS gère l'auth),
        tous les messages composés ici transitent par le jeton du bot (voir core/matrix.py) --
        jamais un jeton exposé au navigateur. Accessible à un membre de l'équipe OU à un acteur
        institutionnel qui la gère (régulateur), même s'il n'est pas lui-même membre : dans ce
        second cas on le fait rejoindre le salon à la volée pour qu'il y ait un compte visible."""
        from .matrix import envoyer_message_salon, lister_messages_salon, matrix_user_id, CLE_REACTION_VU

        team = self.get_object()
        est_membre = team.members.filter(id=request.user.id).exists()
        if not est_membre and not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous devez appartenir à cette équipe (ou à son institution) pour accéder à son salon Matrix."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # TYPE EXPLICITE (13/11/2026). Depuis que chaque équipe porte DEUX salons, un
        # `.first()` sans ordre défini pouvait rendre celui d'ENCADREMENT : un simple membre
        # se serait retrouvé dans le salon de commandement de son équipe, et y aurait écrit.
        # `SalonMatrixEquipe` n'a pas d'ordonnancement par défaut, le tirage était donc
        # réellement arbitraire.
        # Le salon de la crise en cours si l'équipe y est engagée, sinon celui de tous les jours
        # (core/salons_de_crise.py). Lecture seule ici : ce chemin ne crée pas de salon.
        from .salons_de_crise import salon_du_contexte
        salon = salon_du_contexte(request, team, creer=False)
        if salon is None or not salon.room_id:
            return Response(
                {"error": "Le salon Matrix de cette équipe n'est pas encore provisionné."},
                status=status.HTTP_409_CONFLICT,
            )

        nom = nom_affichable(request.user, request) or request.user.email
        if not est_membre:
            _assurer_membre_salon_sans_bloquer(request.user, salon.room_id, nom)

        if request.method == 'POST':
            texte = (request.data.get('texte') or '').strip()
            if not texte:
                return Response({"error": "texte requis."}, status=status.HTTP_400_BAD_REQUEST)
            envoyer_message_salon(salon.room_id, request.user, nom, texte, urgent=bool(request.data.get('urgent')))

        # Table de correspondance UUID Django -> nom lisible, pour attribuer les messages postés
        # directement depuis Element (pas de préfixe de nom dans leur corps, contrairement aux
        # messages relayés par ce endpoint -- voir envoyer_message_salon).
        noms = {str(m.id): nom_affichable(m, request) or m.email for m in team.members.all()}
        noms[str(request.user.id)] = nom
        messages = lister_messages_salon(salon.room_id)
        for m in messages:
            m['expediteur_nom'] = noms.get(m['expediteur_id'], 'Compte externe')
            m['moi'] = m['expediteur_id'] == str(request.user.id)
            # "Vu" : ne fait jamais confiance à une réaction dont l'auteur n'est pas cadre au
            # moment de l'affichage (même si quelqu'un réagit depuis Element brut plutôt que le
            # bouton dédié, voir salon_matrix_reagir) -- filtre appliqué ici, pas seulement au
            # bouton d'envoi.
            vus = []
            for r in m.pop('reactions', []):
                if r.get('cle') != CLE_REACTION_VU or not r.get('expediteur_id'):
                    continue
                reacteur = User.objects.filter(pk=r['expediteur_id']).first()
                if reacteur and self._est_cadre_user(reacteur, team):
                    vus.append(noms.get(r['expediteur_id']) or nom_affichable(reacteur, request) or reacteur.email)
            m['vu_par'] = vus

        return Response({"messages": messages})

    def _resoudre_expediteur_mesh(self, message, noms_membres) -> str:
        """Nom à afficher pour un message de canal MeshCore/Meshtastic -- si `expediteur`
        (app) est posé (message SORTANT composé ici), réutilise `noms_membres` comme pour
        Matrix. Sinon (message ENTRANT reçu du pont, jamais d'`expediteur` posé par construction
        — voir MessageCanalMeshCore/MessageCanalMeshtastic), retrouve le compte à partir de
        `contact_pubkey_hex`/`contact_node_num` si son propriétaire a revendiqué ce nœud (voir
        NoeudMeshUtilisateur/NoeudUtilisateurMeshtastic), sinon reste anonyme -- même filet que
        Matrix pour un expéditeur non reconnu."""
        if message.expediteur_id:
            return noms_membres.get(str(message.expediteur_id), 'Compte externe')
        noeud = None
        if isinstance(message, MessageCanalMeshCore) and message.contact_pubkey_hex:
            noeud = NoeudMeshUtilisateur.objects.filter(
                pubkey_hex=message.contact_pubkey_hex, actif=True,
            ).select_related('utilisateur').first()
        elif isinstance(message, MessageCanalMeshtastic) and message.contact_node_num:
            noeud = NoeudUtilisateurMeshtastic.objects.filter(
                node_num=message.contact_node_num, actif=True,
            ).select_related('utilisateur').first()
        if noeud is None:
            return 'Compte externe'
        u = noeud.utilisateur
        return nom_affichable(u, self.request) or u.email

    @action(detail=True, methods=['get', 'post'], url_path='messagerie-unifiee')
    def messagerie_unifiee(self, request, pk=None):
        """Fenêtre de messagerie UNIQUE de l'équipe (05/10/2026 : « le régulateur n'a pas à se
        poser la question » du canal). Depuis le 23/11/2026 : messagerie interne
        (core/conversations.py), plus de Matrix ; l'envoi part aussi par radio, sur le canal de
        crise préfixé de l'indicatif de l'équipe (core/routage_canaux.py). Les messages directs
        radio 1-à-1 ne sont pas mélangés ici."""
        # MESSAGERIE INTERNE depuis le 23/11/2026 (Matrix arrêté, core/conversations.py) : même
        # URL et même forme de réponse, pour que l'application 0.21 continue de marcher.
        # La conversation est celle de la crise ouverte de l'équipe, sinon celle de tous les
        # jours (règle du 16/11, `?crise=` ou `crise` dans le corps pour la nommer).
        from . import conversations as conv
        from .models import SourceMessage
        from .routage_canaux import attribuer_indicatif
        team = self.get_object()
        est_membre = team.members.filter(id=request.user.id).exists()
        if not est_membre and not _peut_operer_equipe(request, team) and not conv.dans_equipe(request.user, team):
            return Response(
                {"error": "Vous devez appartenir à cette équipe (ou à son institution) pour accéder à sa messagerie."},
                status=status.HTTP_403_FORBIDDEN,
            )
        environment = get_active_environment(request)
        crise_id = request.query_params.get("crise") or (request.data.get("crise") if hasattr(request.data, "get") else None)
        conversation = conv.conversation_du_contexte(team, crise_id, environment)

        if request.method == 'POST':
            texte = (request.data.get('texte') or '').strip()
            if not texte:
                return Response({"error": "texte requis."}, status=status.HTTP_400_BAD_REQUEST)
            urgent = bool(request.data.get('urgent'))
            # Le téléphone a peut-être déjà émis ce message par sa propre radio (14/11/2026) :
            # ce protocole est enregistré DÉJÀ ENVOYÉ, le pont ne le rediffuse pas.
            deja_emis_radio = {p.strip() for p in str(request.data.get('deja_emis_radio') or '').upper().split(',') if p.strip()}
            source = SourceMessage.APPLICATION if request.data.get('source') == 'APPLICATION' or deja_emis_radio else SourceMessage.SITE
            # L'identifiant du geste (22/12/2026) : la réponse du premier envoi s'est perdue, le
            # téléphone renvoie. Le message n'est écrit qu'une fois (conv.ecrire le reconnaît) ;
            # il ne doit pas non plus repartir une seconde fois sur les ondes.
            identifiant = str(request.data.get('identifiant') or '')[:120]
            nouveau = True
            message = conv.deja_entendu(conversation, texte, request.user) if deja_emis_radio else None
            if message is None:
                message, nouveau = conv.ecrire(conversation, texte, auteur=request.user, source=source,
                                               urgent=urgent, origine=identifiant)
            elif identifiant:
                if message.origine == identifiant:
                    nouveau = False
                elif not message.origine:
                    message.origine = identifiant
                    message.save(update_fields=["origine"])
            if conversation.crise_id:
                attribuer_indicatif(team, conversation.crise)
            # TRANSITION (23/11/2026) : l'application 0.21 émet par radio sur le canal DE
            # L'ÉQUIPE ; tant qu'elle n'est pas remplacée par une version qui connaît le canal de
            # crise, on continue de le créer au premier message (une seule fois : la fonction
            # envoie la clé à chaque membre équipé, d'où la garde « n'existe pas encore »).
            if not CanalMeshtastic.objects.filter(equipe=team).exists():
                for membre in team.members.all():
                    _assurer_canal_meshtastic_et_notifier(request, team, membre)
            if not CanalMeshCore.objects.filter(equipe=team).exists():
                for membre in team.members.all():
                    _assurer_canal_meshcore_et_notifier(request, team, membre)
            if nouveau:
                conv.diffuser_radio(message, equipe=team, crise=conversation.crise, deja_emis=deja_emis_radio,
                                    auteur=request.user)

        sources = {SourceMessage.MESHTASTIC: "meshtastic", SourceMessage.MESHCORE: "meshcore",
                   SourceMessage.TELEPHONE_RADIO: "radio"}
        derniers = list(conversation.messages.select_related('auteur').order_by('-emis_le')[:200])
        derniers.reverse()
        resultat = [{
            "event_id": str(m.id), "source": sources.get(m.source, "matrix"),
            "texte": m.texte, "horodatage": int(m.emis_le.timestamp() * 1000),
            "expediteur_id": str(m.auteur_id) if m.auteur_id else None,
            "expediteur_nom": conv.nom_auteur(m, request),
            "moi": m.auteur_id == request.user.id,
            "urgent": m.urgent, "vu_par": [],
            "conversation": str(conversation.id),
        } for m in derniers]
        conv.marquer_lu(request.user, conversation)
        return Response({"messages": resultat, "conversation": str(conversation.id),
                         "indicatif": team.indicatif or None})

    def _est_cadre_user(self, user, team) -> bool:
        """Variante de _est_cadre pour un utilisateur ARBITRAIRE (pas forcément l'appelant de la
        requête courante) -- sert à filtrer, à l'affichage, quelles réactions "Vu" comptent
        vraiment (voir salon_matrix_messages)."""
        if user.type in INSTITUTIONAL_TYPES:
            return True
        return bool(team.leader_id) and team.leader_id == user.id

    @action(detail=True, methods=['post'], url_path='salon-matrix-reagir')
    @_sans_matrix
    def salon_matrix_reagir(self, request, pk=None):
        """Accusé de réception "Vu" sur un message du salon -- réservé aux cadres (voir
        _est_cadre), pose une réaction Matrix (voir envoyer_reaction_salon). Symétrique à
        l'ouverture large de l'envoi de message (tout le monde peut écrire, y compris un
        intervenant isolé) : ici au contraire on restreint, pour que "Vu" reste un vrai signal
        de prise en compte par un responsable, pas un simple like."""
        from .matrix import envoyer_reaction_salon

        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)

        event_id = request.data.get('event_id')
        if not event_id:
            return Response({"error": "event_id requis."}, status=status.HTTP_400_BAD_REQUEST)

        # TYPE EXPLICITE (13/11/2026). Depuis que chaque équipe porte DEUX salons, un
        # `.first()` sans ordre défini pouvait rendre celui d'ENCADREMENT : un simple membre
        # se serait retrouvé dans le salon de commandement de son équipe, et y aurait écrit.
        # `SalonMatrixEquipe` n'a pas d'ordonnancement par défaut, le tirage était donc
        # réellement arbitraire.
        # Même salon que celui où le message a été lu : celui de la crise en cours, sinon celui
        # de tous les jours.
        from .salons_de_crise import salon_du_contexte
        salon = salon_du_contexte(request, team, creer=False)
        if salon is None or not salon.room_id:
            return Response({"error": "Le salon Matrix de cette équipe n'est pas encore provisionné."}, status=status.HTTP_409_CONFLICT)

        envoyer_reaction_salon(salon.room_id, event_id, request.user)
        return Response({"status": "ok"})

    @action(detail=True, methods=['post'], url_path='provisionner-canal-meshtastic')
    def provisionner_canal_meshtastic(self, request, pk=None):
        """Équivalent Meshtastic de provisionner_canal_meshcore : crée (ou régénère) LE canal
        Meshtastic privé de cette équipe (PSK partagée), et envoie ses informations (clé
        d'abord, nom ensuite — copier-coller plus facile) en DM à chaque membre équipé d'un
        nœud Meshtastic personnel actif.

        Différence importante avec MeshCore : le DM lui-même est envoyé chiffré par clé
        publique (PKI) dès qu'on connaît déjà celle du destinataire (voir ContactMeshtastic.
        public_key_hex, captée passivement via son NodeInfo — voir meshtastic-bridge/
        crypto.py) — bien plus fiable et confidentiel qu'un DM chiffré par la PSK d'un canal
        partagé, repli automatique si la clé publique n'est pas encore connue (voir
        MessageMeshtasticLogViewSet.a_envoyer). Le CANAL D'ÉQUIPE annoncé dans le message,
        lui, reste toujours une PSK partagée classique : Meshtastic n'a pas d'équivalent PKI
        pour une conversation de GROUPE (le PKI n'est que point-à-point), le destinataire doit
        donc toujours configurer ce canal lui-même sur son propre appareil, exactement comme
        pour MeshCore (voir docstring de CanalMeshtastic)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un canal Meshtastic que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        regenerer = bool(request.data.get('regenerer'))
        canal = getattr(team, 'canal_meshtastic', None)
        if regenerer and canal is not None and canal.cle_fournie:
            return Response({"error": "La clé de ce canal vient de votre structure : la plateforme ne la remplace pas. "
                                      "Saisissez la nouvelle clé dans « Personnaliser »."}, status=status.HTTP_400_BAD_REQUEST)
        canal_nouveau = canal is None
        if canal is None:
            canal = CanalMeshtastic.objects.create(
                equipe=team, institution=team.institution,
                nom=_nom_canal_meshtastic_equipe(team),
                psk_hex=secrets.token_hex(16),
                environment=get_active_environment(request),
            )
        elif regenerer:
            canal.psk_hex = secrets.token_hex(16)
            canal.save(update_fields=['psk_hex'])

        compagnon = _compagnon_pour_equipe(CompagnonMeshtastic, team)

        destinataires = []
        if compagnon is not None:
            noeuds = NoeudUtilisateurMeshtastic.objects.filter(utilisateur__in=team.members.all(), actif=True).select_related('utilisateur')
            for noeud in noeuds:
                MessageMeshtasticLog.objects.create(
                    compagnon=compagnon,
                    # None : laisse le pont choisir automatiquement PKI (si la clé publique du
                    # destinataire est déjà connue) ou le canal principal en repli — voir
                    # docstring ci-dessus et MessageMeshtasticLogViewSet.a_envoyer.
                    canal=None,
                    direction=DirectionMessageMesh.SORTANT,
                    contact_node_num=noeud.node_num,
                    contenu=message_cle_canal_meshtastic(canal),
                    statut=StatutMessageMesh.EN_ATTENTE,
                    expediteur=request.user,
                    equipe=team,
                    environment=get_active_environment(request),
                )
                destinataires.append(noeud.utilisateur_id)

        audit_log(
            request=request,
            action_code="CREATION" if canal_nouveau else "MODIFICATION",
            objet_type="CanalMeshtastic",
            objet_id=canal.id,
            commentaire=(
                f"Canal Meshtastic {'régénéré' if regenerer else 'provisionné'} pour l'équipe « {team.name} » "
                f"— clé envoyée à {len(destinataires)} membre(s) équipé(s)."
            ),
        )

        return Response({
            "canal_id": str(canal.id),
            "nom": canal.nom,
            "destinataires": len(destinataires),
            "compagnon_disponible": compagnon is not None,
        })

    @action(detail=True, methods=['post'], url_path='delier-point')
    def delier_point(self, request, pk=None):
        """Détache un point de l'équipe — ne touche jamais un point déjà repris par une autre
        équipe entre-temps."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez délier un point que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        point_id = request.data.get('point_id')
        try:
            point = PointOperationnel.objects.get(id=point_id)
        except (PointOperationnel.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Point introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if point.equipe_id != team.id:
            return Response({"error": "Ce point n'est pas rattaché à cette équipe."}, status=status.HTTP_400_BAD_REQUEST)

        point.equipe = None
        point.save(update_fields=['equipe'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Point délié : « {point.nom} »",
        )
        _notifier_membres_equipe(
            request, team, "Point détaché de votre équipe",
            f"Le point « {point.nom} » n'est plus rattaché à votre équipe.",
        )

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='rattacher-equipe')
    def rattacher_equipe(self, request, pk=None):
        """Rattache une autre équipe à celle-ci comme une ressource (ex: l'équipe d'une
        entreprise avec ses camions, rattachée à une équipe de secteur) — l'équipe qui accueille
        agit sur son propre endpoint, même patron qu'assigner_ressource/lier_point. Le
        rattachement n'affecte jamais l'autonomie opérationnelle de la sous-équipe (institution,
        mission, points, dossiers restent les siens propres) ; aucune contrainte d'institution
        commune : une équipe hors de toute institution mairie doit pouvoir rejoindre une équipe
        de secteur qui, elle, en a une."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez rattacher une équipe qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        equipe_id = request.data.get('equipe_id')
        try:
            sous_equipe = Team.objects.get(id=equipe_id)
        except (Team.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.id == team.id:
            return Response({"error": "Une équipe ne peut pas se rattacher à elle-même."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.equipe_parente_id and sous_equipe.equipe_parente_id != team.id:
            return Response(
                {"error": "Cette équipe est déjà rattachée à une autre équipe : détachez-la d'abord."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Garde anti-cycle : si l'équipe à rattacher apparaît dans la lignée d'ancêtres de
        # `team`, l'attacher créerait une boucle (ex: A parente de B, on tente B parente de A).
        ancetre = team
        while ancetre is not None:
            if ancetre.id == sous_equipe.id:
                return Response(
                    {"error": "Impossible : cette équipe est déjà une équipe parente dans cette hiérarchie (créerait une boucle)."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            ancetre = ancetre.equipe_parente

        if not peut_gerer_equipe(request, team) or (
                est_hierarchique(request, sous_equipe) and not peut_gerer_equipe(request, sous_equipe)):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        sous_equipe.equipe_parente = team
        sous_equipe.save(update_fields=['equipe_parente'])

        for cible, commentaire in (
            (team, f"Équipe rattachée : « {sous_equipe.name} »"),
            (sous_equipe, f"Rattachée à l'équipe : « {team.name} »"),
        ):
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team",
                objet_id=cible.id, commentaire=commentaire,
            )

        # `team` vient de self.get_object(), dont le queryset précharge sous_equipes — le cache
        # de prefetch ne voit pas l'ajout qu'on vient de faire, d'où une relecture fraîche
        # avant de sérialiser la réponse.
        team = Team.objects.prefetch_related('sous_equipes').get(id=team.id)
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='detacher-equipe')
    def detacher_equipe(self, request, pk=None):
        """Détache une sous-équipe — ne touche jamais une équipe déjà repartie sous une autre
        équipe entre-temps."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez détacher une équipe que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        equipe_id = request.data.get('equipe_id')
        try:
            sous_equipe = Team.objects.get(id=equipe_id)
        except (Team.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.equipe_parente_id != team.id:
            return Response({"error": "Cette équipe n'est pas rattachée à cette équipe."}, status=status.HTTP_400_BAD_REQUEST)

        sous_equipe.equipe_parente = None
        sous_equipe.save(update_fields=['equipe_parente'])

        for cible, commentaire in (
            (team, f"Équipe détachée : « {sous_equipe.name} »"),
            (sous_equipe, f"Détachée de l'équipe : « {team.name} »"),
        ):
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team",
                objet_id=cible.id, commentaire=commentaire,
            )

        team = Team.objects.prefetch_related('sous_equipes').get(id=team.id)
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)
