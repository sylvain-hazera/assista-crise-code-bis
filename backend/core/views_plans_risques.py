# Plans, risques communaux, simulations d'inondation, alerte sismique, sites sensibles.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.db.models import Q, Prefetch
from django.utils import timezone
import uuid
from .alertes_pcs import envoyer_notifications, preparer_checklist_pcs, prevenir_de_la_reponse
from .audit import audit_log
from .perimetre_admin import admin_sans_filtre, institutions_visibles
from .permissions import (
    administre,
    est_administrateur_reel,
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    get_active_environment,
    get_effective_role,
    send_mail_env_aware,
)
from .geo_lookup import commune_risques, commune_risques_date_maj
from .views_socle import (
    logger,
    TagLikeViewSetMixin,
    EnvironmentScopedViewSetMixin,
    _filter_actif,
    _appartient_a_institution,
    _appartient_a_equipe,
    _verifier_onboarding_termine,
    _resolve_institution_or_400,
    _lancer_ou_consulter_tache,
    _institution_est_autorite_locale,
    _institution_est_publique,
)
from .affectation_dossiers import _regulateurs_pour_dossier
from .views_equipes_outils import _exiger_equipe_admise
from .crypto_fields import empreinte_jeton
from .models import (
    SiteSensible,
    ImportOpenData,
    SourceSiteSensible,
    SuiviSiteSensible,
    EchelonCompetence,
    ECHELON_PAR_NIVEAU_SECTEUR,
    StatutSiteSensible,
    UserRole,
    Institution,
    ContactInstitution,
    PointType,
    PointOperationnel,
    Crisis,
    Notification,
    DossierParticipant,
    DossierHistorique,
    Dossier,
    Mission,
    AuditLog,
    Team,
    ConfigurationAlerteSismique,
    InterlocuteurAlertePCS,
    NotificationAlertePCS,
    StatutNotificationPCS,
    ReponseContactPCS,
    RisqueMajeurType,
    RisqueCommunal,
    SecteurRecherche,
    Plan,
    PlanMissionModele,
)
from .serializers import (
    SiteSensibleSerializer,
    ImportOpenDataSerializer,
    PointOperationnelSerializer,
    CrisisSerializer,
    ConfigurationAlerteSismiqueSerializer,
    InterlocuteurAlertePCSSerializer,
    NotificationAlertePCSSerializer,
    RisqueMajeurTypeSerializer,
    RisqueCommunalSerializer,
    SecteurRechercheSerializer,
    PlanSerializer,
    PlanMissionModeleSerializer,
)
from django.shortcuts import get_object_or_404


def _declarer_une_crise(request, serializer, institution_du_plan=None):
    """Déclarer une crise, d'où que ce soit (22/12/2026) : le formulaire, ou « Activer le plan sur
    une nouvelle crise », qui créait la crise sans liste d'alerte PCS, sans annonce aux
    partenaires abonnés et sans le garde-fou du rattachement. Rend la crise."""
    # Garde-fou : un compte Autorité locale activé mais pas encore rattaché à son
    # institution (fenêtre entre activation et confirmer-institution/creer-mon-institution,
    # voir _verifier_onboarding_termine) ne doit pas pouvoir déclarer de crise — bloque
    # explicitement plutôt que de laisser la crise se créer sans checklist PCS associable
    # (c'est ce qui s'est passé avant l'ajout de ce garde, voir son docstring).
    _verifier_onboarding_termine(request.user)

    # Une mairie couvre un territoire bien plus resserré qu'une intercommunalité/préfecture
    # : 1 km de rayon par défaut pour la zone composée (zone_secteurs) plutôt que les 10 km
    # génériques, uniquement si l'appelant n'a pas déjà précisé le sien — demande
    # utilisateur du 2026-09-15. Reste un simple défaut : modifiable ensuite comme toujours
    # depuis la fiche crise (updateZoneRadius).
    save_kwargs = {'author': request.user, 'environment': get_active_environment(request)}
    # Un administrateur qui ouvre la crise commune d'un événement (02/01/2027) n'active le plan
    # de personne, sauf s'il nomme l'institution : sa propre mairie de rattachement aurait été
    # annoncée « PCS activé » au SDIS et à la gendarmerie.
    sans_plan = (get_effective_role(request) == UserRole.ADMINISTRATOR
                 and not request.data.get('institution') and institution_du_plan is None)
    if 'radius' not in serializer.validated_data and not sans_plan:
        institution = institution_du_plan or getattr(request.user, 'institution', None)
        if institution is not None and institution.type_id and (institution.type.code or '').upper() == 'MAIRIE':
            save_kwargs['radius'] = 1
    if serializer.validated_data.get('zone_departements'):
        from . import territoire_crise
        if not territoire_crise.peut_declarer(request):
            raise PermissionDenied("Une commune ou une intercommunalité déclare une crise sur son territoire. Une crise "
                                   "départementale, régionale ou nationale s'ouvre par une autorité de ce niveau.")
    crise = serializer.save(**save_kwargs)
    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Crisis",
        objet_id=crise.id,
        crise=crise,
        commentaire=f"Création crise : {crise.name}",
    )

    # Déclarer une crise EST l'activation du PCS/PICS dans cet outil (pas de bouton séparé,
    # voir le plan de conception "Annuaire d'alerte PCS/PICS") -- prépare juste la checklist
    # (aucun envoi ici, voir NotificationAlertePCSViewSet.envoyer_lot pour l'envoi explicite
    # après relecture par l'utilisateur). Ne doit jamais empêcher la création de la crise.
    try:
        institution_pcs = None if sans_plan else (institution_du_plan or _resolve_institution_or_400(request))
        if institution_pcs is not None:
            preparer_checklist_pcs(crise, institution_pcs)
    except Exception:
        logger.exception("Échec de préparation de la checklist PCS/PICS pour la crise %s.", crise.id)
        institution_pcs = None
    # Les partenaires abonnés (SDIS, préfecture, gendarmerie…) sont prévenus de l'activation
    # (05/12/2026, core/diffusion_pcs.py) : déclarer la crise vaut activation du plan.
    if institution_pcs is not None:
        from .diffusion_pcs import annoncer
        from .models import EvenementPCS
        annoncer(crise, institution_pcs, EvenementPCS.ACTIVATION, "Activation du plan",
                 "ACTIVATION:declaration", auteur=request.user)
    return crise


class SimulationInondationView(generics.GenericAPIView):
    """Simulation grossière du niveau d'eau par commune (grille d'altitude + paliers, voir
    core/inondation.py) -- planification préventive pour les mairies, PAS liée à une crise
    (contrairement à HabitationViewSet.estimation_ban) : utilisable en dehors de tout contexte
    de crise active.

    Volontairement SÉPARÉE du chargement des adresses (voir SimulationInondationAdressesView) :
    toujours bornée (grille plafonnée), ne dépend jamais de la taille de la commune en nombre
    d'adresses -- demande explicite du 2026-09-30, suite à l'échec du chargement complet des
    adresses sur Bordeaux, qui ne doit plus jamais empêcher la simulation du niveau d'eau de
    fonctionner. Calcul TOUJOURS asynchrone (Celery, voir core/tasks.py), réponse
    `{statut: 'EN_COURS'}` (202) tant que ce n'est pas prêt -- le frontend interroge à nouveau
    cette même URL, ce qui permet à l'utilisateur de changer de page et revenir : l'état vit en
    base (TacheSimulationInondation), jamais dans le navigateur. `?recalculer=1` force un
    nouveau calcul même si déjà en cache."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .inondation import paliers_en_cache
        from .models import TypeTacheInondation
        from .tasks import calculer_paliers_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.PALIERS, paliers_en_cache, calculer_paliers_task, forcer,
        )


class SimulationInondationAdressesView(generics.GenericAPIView):
    """Chargement des adresses BAN d'une commune et de leur seuil d'inondation simulé --
    volontairement séparé de SimulationInondationView (voir sa docstring) : appelé
    explicitement par l'utilisateur ("charger les adresses"), jamais automatiquement à la
    sélection d'une commune. Peut échouer clairement (SEUIL_VOIES_MAX dans core/inondation.py)
    sur une très grande ville sans affecter la simulation du niveau d'eau elle-même."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .inondation import adresses_en_cache
        from .models import TypeTacheInondation
        from .tasks import charger_adresses_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.ADRESSES, adresses_en_cache, charger_adresses_task, forcer,
        )


class SimulationRuissellementView(generics.GenericAPIView):
    """Simulation grossière de ruissellement (crue éclair, voir core/ruissellement.py) --
    accumulation de flux sur la même grille d'altitude que SimulationInondationView, mais
    algorithme différent (pas de curseur de niveau). Toujours bornée comme les paliers, jamais
    comme le chargement des adresses."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .models import TypeTacheInondation
        from .ruissellement import ruissellement_en_cache
        from .tasks import calculer_ruissellement_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.RUISSELLEMENT, ruissellement_en_cache, calculer_ruissellement_task, forcer,
        )


class SimulationInondationNiveauObserveView(generics.GenericAPIView):
    """Dernier niveau d'eau RÉELLEMENT mesuré (Hub'Eau, station la plus proche) sur le MÊME
    référentiel NGF que le curseur de SimulationInondationView -- repère informatif seulement,
    jamais utilisé pour piloter la simulation elle-même (qui reste calée sur la crue historique
    de référence, voir core/inondation.py). Synchrone (pas de tâche Celery) : un seul appel
    externe léger, mis en cache 5 min (voir core/hydrometrie.py), jamais bloquant -- répond
    `{disponible: false}` plutôt qu'une erreur si aucune station n'est exploitable à proximité."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .hydrometrie import niveau_observe_commune

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        resultat = niveau_observe_commune(commune_code)
        if resultat is None:
            return Response({"disponible": False})
        return Response({"disponible": True, **resultat})


class SimulationInondationPerimetreView(generics.GenericAPIView):
    """Périmètre de communes ouvert à l'appelant pour la simulation d'inondation.

    Lu une fois à l'ouverture de l'écran, pour que le sélecteur ne propose que des communes
    que l'API acceptera ensuite, et pour l'annoncer en toutes lettres. N'accorde aucun droit
    et n'en vérifie aucun au-delà de l'accès à l'outil : l'autorisation réelle reste contrôlée
    commune par commune par `peut_simuler_commune` (voir perimetre_simulation)."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        from .habitations import perimetre_simulation

        return Response(perimetre_simulation(request))


class SimulationInondationGeorisquesView(generics.GenericAPIView):
    """Zones inondables officielles Géorisques d'une commune, en GeoJSON, pour la carte de
    simulation (demande utilisateur du 20/10/2026 : les tuiles WMS, pâles et semi-transparentes,
    étaient illisibles). Mêmes zones que le filtre de l'estimation des dégâts
    (habitations.zones_georisques). Géométrie simplifiée (~5 m) pour l'affichage, et mise en
    cache 24 h -- ces zones ne changent qu'au rapportage suivant."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        import json

        from django.core.cache import cache

        from .habitations import COUCHES_GEORISQUES, motif_refus_simulation, peut_simuler_commune, zones_georisques

        if not peut_simuler_commune(request, commune_code):
            return Response({"error": motif_refus_simulation(request, commune_code)}, status=status.HTTP_403_FORBIDDEN)
        couche = request.query_params.get("couche", "")
        if couche not in COUCHES_GEORISQUES:
            return Response({"error": "Scénario Géorisques inconnu."}, status=status.HTTP_400_BAD_REQUEST)

        # Une seule mémoire pour ces zones : la base (core/zonages_officiels.py). La carte de
        # simulation, le croisement avec les enjeux, l'export et le document du plan relisent
        # tous la même ligne ; Géorisques n'est interrogé que si elle manque, en respectant
        # l'espacement commun à tout le serveur, et le résultat y est gardé.
        from . import zonages_officiels
        from .models import ZonageOfficiel

        environment = get_active_environment(request)
        zonage = ZonageOfficiel.objects.filter(commune_code=commune_code, couche=couche, environment=environment).first()
        if zonage is not None:
            # Gardée en multi-surface ; rendue comme avant en surface simple quand il n'y en a qu'une.
            polygone = zonage.polygone
            if polygone is not None and len(polygone) == 1:
                polygone = polygone[0]
            geojson = json.loads(polygone.geojson) if polygone else False
        else:
            cle = f"georisques:{couche}:{commune_code}"
            geojson = cache.get(cle)
            if geojson is None:
                zonages_officiels._attendre_son_tour()
                zones = zones_georisques(commune_code, couche)
                if zones["erreur"]:
                    return Response({"error": zones["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)
                polygone = zones["polygone"]
                geojson = json.loads(polygone.simplify(0.00005, preserve_topology=True).geojson) if polygone else False
                cache.set(cle, geojson, 24 * 3600)
                zonages_officiels.garder(commune_code, couche, environment, polygone)
        return Response({
            "couche": couche,
            "libelle": COUCHES_GEORISQUES[couche],
            "geometrie": geojson or None,
        })


class ConfigurationAlerteSismiqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Réglages de diffusion automatique d'alertes sismiques pour une institution -- voir
    docstring du modèle et core/management/commands/verifier_alertes_sismiques.py. Un seul
    enregistrement par institution (OneToOneField) : le frontend liste (toujours 0 ou 1
    résultat pour une institution donnée), crée au premier réglage, PATCH ensuite."""

    queryset = ConfigurationAlerteSismique.objects.select_related('institution').all()
    serializer_class = ConfigurationAlerteSismiqueSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        institution_id = self.request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        if institution is None:
            institution = _resolve_institution_or_400(self.request)
        visibles = institutions_visibles(self.request)
        if visibles is not None and institution.pk not in set(visibles):
            raise PermissionDenied("Vous ne pouvez configurer les alertes que de votre institution.")
        if ConfigurationAlerteSismique.objects.filter(institution=institution).exists():
            raise ValidationError("Une configuration d'alerte sismique existe déjà pour cette institution.")
        serializer.save(institution=institution, environment=get_active_environment(self.request))


class InterlocuteurAlertePCSViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Annuaire PARTAGÉ des interlocuteurs PCS/PICS -- voir docstring du modèle. PAS le patron
    `ConfigurationAlerteSismiqueViewSet` (FK unique vers une institution) : un même contact
    (ex: le SIDPC d'une préfecture) peut être rattaché par plusieurs institutions à la fois via
    `rattacher`/`detacher`, jamais par un PATCH direct sur `institutions` (voir leurs
    docstrings). Recherche par `?q=` sur `organisme` (jamais `nom`, chiffré donc non indexable
    pour une recherche floue -- même limite déjà actée pour Request/Offer), bornée par défaut
    au département de l'institution appelante pour qu'une commune ne tombe jamais par recherche
    sur un contact purement local d'une commune d'un autre département."""

    queryset = InterlocuteurAlertePCS.objects.select_related('utilisateur').prefetch_related('institutions').all()
    serializer_class = InterlocuteurAlertePCSSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'rattacher', 'detacher'):
            return [IsInstitutionalActor()]
        # Noms, téléphones et courriels d'astreinte : pas pour un compte citoyen (22/12/2026).
        return [IsInstitutionalActor()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institutions__id=institution_id)
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return qs
        # Les miens, et ceux de mon département : l'annuaire est partagé, pas national.
        from . import role_crise
        miennes = role_crise.institutions_de(self.request)
        departements = [d for d in Institution.objects.filter(pk__in=miennes).values_list('departement_code', flat=True) if d]
        return qs.filter(Q(institutions__in=miennes) | Q(departement_code__in=departements)).distinct()

    def _exiger_le_mien(self, interlocuteur):
        from . import role_crise
        if not administre(self.request, interlocuteur) and not interlocuteur.institutions.filter(
                pk__in=role_crise.institutions_de(self.request)).exists():
            raise PermissionDenied("Cette fiche est tenue par une autre collectivité : rattachez-la d'abord à la vôtre.")

    def perform_update(self, serializer):
        self._exiger_le_mien(serializer.instance)
        # Fiche partagée (23/12/2026) : l'amorçage rattache UNE fiche préfecture, SDIS… à toutes
        # les mairies du département ; une mairie qui la désactivait ou corrigeait son courriel
        # le faisait pour toutes. La modification porte sur une copie, propre à ses
        # collectivités ; les autres gardent la fiche d'origine.
        instance = serializer.instance
        if not est_administrateur_reel(self.request):
            from . import role_crise
            miennes = role_crise.institutions_de(self.request)
            if instance.institutions.exclude(pk__in=miennes).exists():
                mes = list(instance.institutions.filter(pk__in=miennes))
                copie = InterlocuteurAlertePCS.objects.get(pk=instance.pk)
                copie.pk = copie.id = uuid.uuid4()
                copie.cle_source = ""
                copie._state.adding = True
                copie.save()
                copie.institutions.add(*mes)
                instance.institutions.remove(*mes)
                serializer.instance = copie
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_le_mien(instance)
        # Fiche partagée : la supprimer la retirerait à toutes les autres collectivités.
        from . import role_crise
        miennes = role_crise.institutions_de(self.request)
        if not administre(self.request, instance) \
                and instance.institutions.exclude(pk__in=miennes).exists():
            instance.institutions.remove(*instance.institutions.filter(pk__in=miennes))
            return
        instance.delete()

    def list(self, request, *args, **kwargs):
        query = request.query_params.get('q', '').strip()
        if not query:
            return super().list(request, *args, **kwargs)

        queryset = self.filter_queryset(self.get_queryset()).filter(organisme__icontains=query)
        if get_effective_role(request) != UserRole.ADMINISTRATOR:
            try:
                institution = _resolve_institution_or_400(request)
            except ValidationError:
                institution = None
            if institution is not None and institution.departement_code:
                queryset = queryset.filter(departement_code=institution.departement_code)

        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return (
            self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)
        )

    def perform_create(self, serializer):
        institution_id = self.request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        # L'institution du payload n'était pas vérifiée (21/11/2026) : on pouvait inscrire un
        # interlocuteur dans l'annuaire de n'importe quelle collectivité.
        if institution is not None and not _appartient_a_institution(self.request, institution):
            raise PermissionDenied("Vous ne pouvez compléter que l'annuaire de votre institution.")
        if institution is None:
            institution = _resolve_institution_or_400(self.request)
        # Annuaire PCS/PICS -- réservé aux collectivités (même critère que ZoneViewSet/
        # PlanViewSet), pas aux services de l'État/associations qui ne déclarent jamais de crise.
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "L'annuaire d'alerte PCS/PICS est réservé aux mairies et intercommunalités."
            )
        interlocuteur = serializer.save(
            departement_code=institution.departement_code, environment=get_active_environment(self.request),
        )
        interlocuteur.institutions.add(institution)

    @action(detail=True, methods=['post'])
    def rattacher(self, request, pk=None):
        """Rattache l'institution appelante à un interlocuteur EXISTANT (trouvé via `?q=`) --
        jamais de doublon créé. Voir docstring de classe."""
        interlocuteur = self.get_object()
        institution = _resolve_institution_or_400(request)
        interlocuteur.institutions.add(institution)
        return Response(self.get_serializer(interlocuteur).data)

    @action(detail=True, methods=['post'])
    def detacher(self, request, pk=None):
        """Retire SEULEMENT l'institution appelante -- jamais le rattachement d'une autre
        institution. L'interlocuteur reste en base même si `institutions` devient vide (une
        autre commune pourra le retrouver/rattacher plus tard)."""
        interlocuteur = self.get_object()
        institution = _resolve_institution_or_400(request)
        interlocuteur.institutions.remove(institution)
        return Response(self.get_serializer(interlocuteur).data)


class RisqueMajeurTypeViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Catalogue partagé des types de risques majeurs -- même patron que CompetenceViewSet, mais
    création réservée aux acteurs institutionnels (contrairement à Competence/MaterielCatalogue,
    jamais consommé depuis un formulaire public) : une commune peut déclarer un risque jamais vu
    ailleurs (ex: "Incendie de forêt") sans attendre une mise à jour de l'app -- voir docstring
    du modèle, confirmé nécessaire en croisant 3 vrais PCS le 12/10."""

    queryset = RisqueMajeurType.objects.all()
    serializer_class = RisqueMajeurTypeSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsInstitutionalActor()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsAdministrateurReelOuLecture()]
        return [permissions.IsAuthenticated()]


class RisqueCommunalViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Ce qu'une institution déclare à propos d'un risque majeur -- même patron que
    ConfigurationAlerteSismiqueViewSet, mais plusieurs déclarations par institution (une par
    RisqueMajeurType, pas un seul réglage)."""

    queryset = RisqueCommunal.objects.select_related('institution', 'risque_type').all()
    serializer_class = RisqueCommunalSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        # _resolve_institution_or_400 vérifie déjà que l'institution explicitement choisie dans
        # le payload appartient bien à l'appelant (ou qu'il est administrateur) -- un lookup
        # Institution.objects.filter(pk=...) non vérifié en amont aurait permis à n'importe quel
        # acteur institutionnel de déclarer un risque pour une commune qui n'est pas la sienne.
        institution = _resolve_institution_or_400(self.request)
        serializer.save(institution=institution, environment=get_active_environment(self.request))

    @action(detail=False, methods=["get"], url_path="suggestions-georisques")
    def suggestions_georisques(self, request):
        """Pistes de risques à déclarer pour la commune d'une institution, depuis l'API
        publique Géorisques (même source/cache que la Vue Ma Collectivité, voir
        geo_lookup.commune_risques) -- une simple liste de suggestions, jamais appliquée
        automatiquement : chaque suggestion est acceptée ou ignorée une à une côté front
        (RisqueMajeurType.create, qui dédoublonne par nom exact, puis RisqueCommunal.create)."""
        institution_id = request.query_params.get('institution')
        institution = None
        if institution_id:
            qs = Institution.objects.filter(pk=institution_id)
            if get_effective_role(request) != UserRole.ADMINISTRATOR:
                mes_institutions = ContactInstitution.objects.filter(
                    utilisateur=request.user, actif=True
                ).values_list('institution_id', flat=True)
                qs = qs.filter(id__in=mes_institutions)
            institution = qs.first()
        if institution is None:
            contact = ContactInstitution.objects.filter(
                utilisateur=request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not institution.commune_code:
            return Response(
                {"error": "Aucune commune associée à cette institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        force = request.query_params.get('force') == '1'
        risques_gaspar = commune_risques(institution.commune_code, force=force)
        deja_declares = {
            nom.strip().lower() for nom in
            RisqueCommunal.objects.filter(institution=institution).values_list('risque_type__nom', flat=True)
        }

        suggestions = []
        vus = set()
        for r in risques_gaspar:
            libelle = (r.get("libelle_risque_long") or "").strip()
            num_risque = r.get("num_risque") or ""
            # La nomenclature GASPAR mêle risques de premier niveau (ex: "11" Inondation) et
            # leurs sous-types détaillés (ex: "112" Par une crue à débordement lent de cours
            # d'eau) sous le même num_risque préfixé -- vérifié en direct sur une commune réelle
            # (SDIS 38) : 16 entrées pour seulement 7 risques de premier niveau. On ne garde que
            # le premier niveau (code à 2 chiffres), seul comparable à notre catalogue
            # RisqueMajeurType (ex: "Inondation", pas "Par ruissellement et coulée de boue").
            if len(num_risque) > 2 or not libelle or libelle.lower() in vus:
                continue
            vus.add(libelle.lower())
            suggestions.append({
                "num_risque": num_risque,
                "libelle": libelle,
                "deja_declare": libelle.lower() in deja_declares,
            })

        return Response({
            "suggestions": suggestions,
            "date_maj": commune_risques_date_maj(institution.commune_code),
        })


class NotificationAlertePCSViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Checklist/suivi d'alerte PCS/PICS -- lecture + deux actions, jamais de création/
    modification directe (les lignes sont créées par core.alertes_pcs.preparer_checklist_pcs,
    voir CrisisViewSet.perform_create)."""

    queryset = NotificationAlertePCS.objects.select_related('interlocuteur', 'crise', 'confirme_par').all()
    serializer_class = NotificationAlertePCSSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        # 15/12/2026 : toute association lisait (et pouvait déclencher) la liste d'alerte PCS de
        # n'importe quelle commune. Seules les institutions qui portent l'annuaire la voient.
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR:
            from . import role_crise
            qs = qs.filter(institution_id__in=role_crise.institutions_de(self.request))
        crise_id = self.request.query_params.get('crise')
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        return qs

    @action(detail=True, methods=['post'])
    def confirmer(self, request, pk=None):
        """La mairie coche "prévenu" à la main -- typiquement après un appel téléphonique
        (canal TELEPHONE/SMS/API_TIERCE, ou un contact email/Matrix finalement relancé par
        téléphone). Distinct de CONFIRME_PAR_CONTACT (voir AccuserReceptionAlertePCSPublicView)."""
        notification = self.get_object()
        if notification.statut == StatutNotificationPCS.CONFIRME_PAR_CONTACT:
            # Il a répondu lui-même entre-temps : sa réponse reste.
            return Response(self.get_serializer(notification).data)
        notification.statut = StatutNotificationPCS.CONFIRME_MANUEL
        notification.confirme_par = request.user
        notification.date_confirmation = timezone.now()
        notification.save(update_fields=['statut', 'confirme_par', 'date_confirmation'])
        return Response(self.get_serializer(notification).data)

    @action(detail=False, methods=['post'])
    def envoyer_lot(self, request):
        """Envoi explicite (email/Matrix), déclenché par l'utilisateur après relecture --
        jamais automatique à la déclaration de la crise (voir core.alertes_pcs). Le message est
        celui fourni ici, choisi/modifié "pour cette fois uniquement" -- jamais persisté comme
        nouveau modèle par défaut ailleurs. `relancer: true` réécrit aussi aux contacts partis
        sans réponse ; `ignorees` : lignes relancées depuis moins de cinq minutes, ou confirmées."""
        crise_id = request.data.get('crise')
        notification_ids = request.data.get('notification_ids') or []
        message = (request.data.get('message') or '').strip()
        if not crise_id or not notification_ids or not message:
            return Response(
                {"detail": "crise, notification_ids et message sont requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notifications = list(self.get_queryset().filter(crise_id=crise_id, id__in=notification_ids))
        relancer = request.data.get('relancer') is True
        traitees = envoyer_notifications(request, notifications, message, relancer=relancer)
        notifications = list(self.get_queryset().filter(pk__in=[n.pk for n in notifications]))
        return Response({
            "traitees": traitees,
            "ignorees": len(notifications) - traitees,
            "notifications": self.get_serializer(notifications, many=True).data,
        })


class SecteurRechercheViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Secteurs de recherche (méthode SAR) d'une RecherchePersonne -- voir docstring du modèle.
    Visibilité alignée sur RecherchePersonneViewSet.list/retrieve (institutionnel uniquement) :
    les assignations d'équipe par secteur ne doivent pas être visibles par un simple
    déposant."""

    queryset = SecteurRecherche.objects.select_related('equipe', 'recherche_personne').all()
    serializer_class = SecteurRechercheSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        recherche_id = self.request.query_params.get('recherche_personne')
        if recherche_id:
            qs = qs.filter(recherche_personne_id=recherche_id)
        return qs

    def perform_create(self, serializer):
        serializer.save(environment=get_active_environment(self.request))


def _notifier_activation_plan_destinataire(request, user, titre, message, crise):
    Notification.objects.create(
        utilisateur=user, titre=titre, message=message, crise=crise, environment=crise.environment,
    )
    if user.email:
        try:
            send_mail_env_aware(
                request, subject=titre, message=message, from_email=None,
                recipient_list=[user.email], fail_silently=True,
            )
        except Exception as e:
            print(f"Erreur envoi email activation plan : {e}")


def _notifier_activation_plan(request, crise, equipes, points):
    """Notification + email à chaque responsable concerné (leader/régulateur d'une équipe
    activée, responsable(s) d'un point activé) — PlanViewSet.activer n'écrivait jusqu'ici qu'un
    audit_log, sans notifier personne des moyens effectivement mobilisés sur la crise."""
    titre = f"Plan activé sur la crise « {crise.name} »"

    for team in equipes:
        message = f"Votre équipe « {team.name} » a été activée sur la crise « {crise.name} »."
        destinataires = {u.id: u for u in [team.leader, team.regulateur] if u}
        for user in destinataires.values():
            _notifier_activation_plan_destinataire(request, user, titre, message, crise)

    for point in points:
        message = f"Le point « {point.nom} » dont vous êtes responsable a été activé sur la crise « {crise.name} »."
        responsables = list(point.responsables.all())
        if point.responsable:
            responsables.append(point.responsable)
        destinataires = {u.id: u for u in responsables}
        for user in destinataires.values():
            _notifier_activation_plan_destinataire(request, user, titre, message, crise)


def _instancier_mission_modele(request, modele, team, crise):
    """Instancie une Mission + un Dossier réels à partir d'un PlanMissionModele, à l'activation
    de l'équipe correspondante sur une crise — dossier sans demande/signalement d'origine
    (même principe que TeamViewSet.creer_dossier, pour une mission proactive type
    "patrouille"/"surveillance"). Seul le référent désigné (s'il y en a un) est ajouté comme
    participant équipe du dossier — PAS systématiquement tous les membres de l'équipe,
    contrairement à TeamViewSet.creer_dossier/populate_dossier_participants_and_notify : une
    mission de plan est typiquement confiée à une personne précise (ex: un élu référent), pas à
    toute l'équipe."""
    mission = Mission.objects.create(
        titre=modele.titre, description=modele.description, crise=crise,
        statut=Mission.Statut.EN_PREPARATION, environment=crise.environment,
        modele_origine=modele,
    )
    mission.equipes.add(team)

    dossier = Dossier.objects.create(
        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
        crise=crise, equipe=team, mission=mission,
        titre=modele.titre, description=modele.description or modele.titre,
        priorite=modele.priorite, statut=Dossier.Statut.AFFECTE,
        environment=crise.environment,
    )

    if modele.referent:
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=modele.referent, role=DossierParticipant.Role.EQUIPE,
            defaults={"environment": dossier.environment},
        )
        DossierHistorique.objects.create(
            dossier=dossier, auteur=modele.referent,
            evenement="Référent désigné à l'activation du plan",
            environment=dossier.environment,
        )

    for regulateur in _regulateurs_pour_dossier(dossier, team):
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=regulateur, role=DossierParticipant.Role.REGULATION,
            defaults={"environment": dossier.environment},
        )
        titre_notif = "Mission activée depuis un plan"
        message_notif = (
            f"La mission « {mission.titre} » ({team.name}) a été activée sur la crise "
            f"« {crise.name} »."
        )
        Notification.objects.create(
            utilisateur=regulateur, dossier=dossier, crise=crise,
            titre=titre_notif, message=message_notif, environment=dossier.environment,
        )
        if regulateur.email:
            try:
                send_mail_env_aware(
                    request, subject=titre_notif, message=message_notif, from_email=None,
                    recipient_list=[regulateur.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email mission de plan : {e}")

    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Dossier",
        objet_id=dossier.id,
        crise=crise,
        commentaire=(
            f"Dossier {dossier.numero} créé automatiquement à l'activation du plan "
            f"(mission : {mission.titre}, équipe : {team.name})"
        ),
    )
    return dossier


class PlanViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Dispositif pré-enregistré d'une institution (voir Plan) : sous-ensemble d'équipes/points/
    zones déjà existants, activable en un geste sur une crise réelle (voir `activer`)."""

    queryset = Plan.objects.select_related('institution').prefetch_related(
        'zones', 'equipes', 'points',
        'risques__risque_type', 'contacts_internes__utilisateur', 'interlocuteurs',
    ).all()
    serializer_class = PlanSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'activer'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = _filter_actif(self.request, super().get_queryset())
        # `?institution=` RESTREINT, il n'élargit jamais (21/11/2026) : il court-circuitait le
        # filtre, et tout acteur institutionnel pouvait alors lire, modifier ou supprimer le
        # plan ou le découpage d'une autre institution.
        institution_ids = [v for v in self.request.query_params.getlist('institution') if v]
        if institution_ids:
            qs = qs.filter(institution_id__in=institution_ids)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def _verifier_contenu(self, institution, donnees, plan=None):
        """Ce qu'on inscrit à un plan relève de son institution et de sa zone (22/12/2026) : on y
        inscrivait les équipes, les points, les contacts et les zones de n'importe quelle autre
        institution, y compris de l'autre zone (réel / démonstration), et l'activation les
        engageait. Seul ce qui est AJOUTÉ est jugé : un plan ancien reste enregistrable."""
        from .pilotage_centres import institutions_du_point
        environment = plan.environment if plan is not None else get_active_environment(self.request)
        publique = institution is not None and _institution_est_publique(institution)
        erreurs = {}

        def ajoutes(champ):
            deja = set(getattr(plan, champ).values_list("pk", flat=True)) if plan is not None else set()
            return [o for o in (donnees.get(champ) or []) if o.pk not in deja]

        def refuser(champ, objet, motif):
            erreurs.setdefault(f"{champ}_ids", []).append(f"{objet} : {motif}")

        for champ in ("zones", "equipes", "points", "risques", "contacts_internes", "interlocuteurs"):
            for objet in ajoutes(champ):
                if getattr(objet, "environment", environment) != environment:
                    refuser(champ, objet, "n'est pas de cette zone (réel / démonstration).")
        for equipe in ajoutes("equipes"):
            # Une collectivité inscrit à SON plan les équipes qu'elle accepte chez elle ; une
            # association ou une entreprise n'y inscrit que les siennes.
            if not publique and institution.id not in (equipe.institution_id, equipe.institution_delegataire_id):
                refuser("equipes", equipe, "n'est pas une équipe de votre institution.")
        for point in ajoutes("points"):
            tenu_par = institutions_du_point(point)
            if tenu_par and institution.id not in tenu_par:
                refuser("points", point, "est tenu par une autre institution.")
        for champ in ("zones", "risques", "contacts_internes"):
            for objet in ajoutes(champ):
                if getattr(objet, "institution_id", None) not in (None, institution.id):
                    refuser(champ, objet, "appartient à une autre institution.")
        if erreurs:
            raise ValidationError(erreurs)

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        self._verifier_contenu(institution, serializer.validated_data)
        plan = serializer.save(institution=institution, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Plan",
            objet_id=plan.id,
            commentaire=f"Création plan : {plan.nom} ({institution.nom})",
        )

    def perform_update(self, serializer):
        plan = serializer.instance
        self._verifier_contenu(plan.institution, serializer.validated_data, plan)
        serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="Plan", objet_id=plan.id,
                  commentaire=f"Modification du plan : {plan.nom}")

    def perform_destroy(self, instance):
        instance.actif = False
        instance.save(update_fields=['actif'])

    @action(detail=True, methods=["post"])
    def activer(self, request, pk=None):
        """Applique un sous-ensemble choisi des équipes/points du plan à une crise réelle
        (existante ou créée à la volée) : `equipes` peut ajuster les thèmes de chaque équipe
        pour cette activation précise (sinon ses thèmes actuels sont conservés tels quels),
        `points` les rattache simplement à la crise. Idempotent : ré-appeler pour ajouter une
        équipe plus tard dans la même crise ne casse rien. N'affecte jamais les équipes/points
        eux-mêmes de façon destructive — voir Plan (docstring) et le point de vigilance sur
        `cloturer()` dans le plan d'implémentation. `get_object()` s'appuie sur `get_queryset()`
        (scopé à l'institution de l'appelant, ou admin) : un plan d'une autre institution renvoie
        déjà 404 avant d'atteindre ce code, pas besoin d'un contrôle de permission distinct ici."""
        plan = self.get_object()

        crise_id = request.data.get('crise_id')
        nouvelle_crise = request.data.get('nouvelle_crise')
        # Une collectivité qui a inscrit une équipe à SON plan l'a, par là même, acceptée.
        plan_public = plan.institution is not None and _institution_est_publique(plan.institution)
        demandees = [e.get('team_id') for e in (request.data.get('equipes') or []) if e.get('team_id')]
        if crise_id:
            from . import role_crise
            crise = Crisis.objects.filter(pk=crise_id, environment=get_active_environment(request)).first()
            if not crise:
                return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
            if not role_crise.est_membre(request, crise):
                raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
            if not plan_public:
                for t in plan.equipes.filter(pk__in=demandees).select_related('institution__type'):
                    _exiger_equipe_admise(t, crise)
        elif nouvelle_crise:
            # Avant de créer la crise : refusée ensuite, chaque essai en laissait une de plus.
            if not plan_public and any(
                    t.institution is not None and not _institution_est_publique(t.institution)
                    for t in plan.equipes.filter(pk__in=demandees).select_related('institution__type')):
                raise PermissionDenied("Une association engage ses équipes sur une crise ouverte par une collectivité : "
                                       "proposez votre aide depuis la page Crises.")
            crisis_serializer = CrisisSerializer(data=nouvelle_crise, context={'request': request})
            crisis_serializer.is_valid(raise_exception=True)
            admin = get_effective_role(request) == UserRole.ADMINISTRATOR
            crise = _declarer_une_crise(request, crisis_serializer, plan.institution if admin else None)
        else:
            return Response(
                {"error": "Précisez crise_id (crise existante) ou nouvelle_crise (à créer)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        plan_team_ids = set(plan.equipes.values_list('id', flat=True))
        plan_point_ids = set(plan.points.values_list('id', flat=True))

        equipes_activees = []
        for entry in (request.data.get('equipes') or []):
            team_id = entry.get('team_id')
            team = Team.objects.filter(pk=team_id, id__in=plan_team_ids).first()
            if not team:
                continue
            team.assigned_crises.add(crise)   # admises plus haut, avant toute écriture
            themes_ids = entry.get('themes_ids')
            # Les thèmes PERMANENTS d'une équipe ne se réécrivent que par qui en répond
            # (22/12/2026) : l'activation du plan d'une mairie réécrivait ceux de l'équipe
            # d'une association inscrite à ce plan.
            if themes_ids is not None and _appartient_a_equipe(request, team):
                team.themes.set(themes_ids)
            equipes_activees.append(team)

        points_actives, points_occupes = [], []
        for point_id in (request.data.get('points') or []):
            point = PointOperationnel.objects.filter(pk=point_id, id__in=plan_point_ids).select_related('crise').first()
            if not point:
                continue
            # Un point qui sert sur une autre crise ouverte y reste : l'activer ici l'en détachait.
            if point.crise_id and point.crise_id != crise.id and point.crise.end_date is None:
                points_occupes.append(point)
                continue
            point.crise = crise
            point.save(update_fields=['crise'])
            points_actives.append(point)

        audit_log(
            request=request,
            action_code="ACTIVATION",
            objet_type="Plan",
            objet_id=plan.id,
            crise=crise,
            commentaire=(
                f"Activation du plan {plan.nom} sur la crise {crise.name} "
                f"({len(equipes_activees)} équipe(s), {len(points_actives)} point(s))"
            ),
        )

        _notifier_activation_plan(request, crise, equipes_activees, points_actives)

        # Le stock (MaterielPoint) n'a jamais besoin d'être répliqué à l'activation : il n'est
        # jamais lié à une crise (voir Plan/MaterielPoint, docstrings), donc du stock déjà
        # entré sur un point encore "prévu" reste sur ce même point une fois activé. Seules les
        # missions modélisées (PlanMissionModele) n'existent pas encore avant l'activation.
        dossiers_crees = []
        for team in equipes_activees:
            for modele in plan.missions_modeles.filter(equipe=team):
                # Idempotent, comme le reste de activer() : ne pas recréer une mission déjà
                # instanciée depuis ce modèle sur cette même crise (ex: équipe réactivée après
                # coup dans le même appel de plan).
                if Mission.objects.filter(crise=crise, modele_origine=modele).exists():
                    continue
                dossiers_crees.append(_instancier_mission_modele(request, modele, team, crise))

        return Response({
            "crise": CrisisSerializer(crise, context={'request': request}).data,
            "equipes_activees": [str(t.id) for t in equipes_activees],
            "points_actives": [str(p.id) for p in points_actives],
            "points_occupes": [{"id": str(p.id), "nom": p.nom, "crise": p.crise.name} for p in points_occupes],
            "dossiers_crees": [str(d.id) for d in dossiers_crees],
        })


class PlanMissionModeleViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Modèles de mission pré-enregistrés dans un Plan (voir PlanMissionModele) — instanciés en
    vraies Mission/Dossier à l'activation de l'équipe correspondante (PlanViewSet.activer)."""

    queryset = PlanMissionModele.objects.select_related('plan', 'equipe', 'referent').all()
    serializer_class = PlanMissionModeleSerializer
    filterset_fields = ["plan", "equipe"]

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(plan__institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        plan_id = self.request.data.get('plan')
        plan = get_object_or_404(Plan, pk=plan_id)
        if not administre(self.request, plan) and not ContactInstitution.objects.filter(
            utilisateur=self.request.user, institution=plan.institution, actif=True
        ).exists():
            raise PermissionDenied("Vous ne pouvez créer un modèle de mission que pour un plan de votre institution.")

        equipe = serializer.validated_data.get('equipe')
        if not plan.equipes.filter(pk=equipe.pk).exists():
            raise ValidationError({"equipe": "Cette équipe ne fait pas partie du plan."})

        modele = serializer.save(plan=plan, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="PlanMissionModele",
            objet_id=modele.id,
            commentaire=f"Modèle de mission « {modele.titre} » ajouté au plan {plan.nom} ({modele.equipe.name})",
        )


class AccuserReceptionAlertePCSPublicView(APIView):
    """Page publique d'accusé de réception d'une alerte PCS/PICS -- jeton opaque
    (NotificationAlertePCS.token_confirmation), pas de compte requis, même patron exact que
    EngagementRessourcePublicView. Permet au destinataire d'un mail d'alerte de confirmer
    lui-même qu'il a bien été prévenu, avec une réponse rapide ("pas besoin de me rappeler" /
    "merci de me rappeler") -- évite un appel téléphonique de relance potentiellement inutile.
    Statut CONFIRME_PAR_CONTACT (distinct de CONFIRME_MANUEL, coché à la main par la mairie
    après un appel -- voir NotificationAlertePCSViewSet.confirmer)."""
    permission_classes = [AllowAny]

    def _serialize(self, notification):
        return {
            "crise_nom": notification.crise.name,
            "institution_nom": notification.institution_nom_snapshot,
            "organisme": notification.organisme_snapshot,
            "statut": notification.statut,
            "statut_libelle": notification.get_statut_display(),
            "deja_confirme": notification.statut in (
                StatutNotificationPCS.CONFIRME_PAR_CONTACT, StatutNotificationPCS.CONFIRME_MANUEL,
            ),
            "reponse_contact": notification.reponse_contact,
            "commentaire_contact": notification.commentaire_contact,
        }

    def get(self, request, token):
        notification = get_object_or_404(NotificationAlertePCS, token_confirmation_empreinte=empreinte_jeton(token))
        return Response(self._serialize(notification))

    def post(self, request, token):
        notification = get_object_or_404(NotificationAlertePCS, token_confirmation_empreinte=empreinte_jeton(token))
        if notification.statut in (StatutNotificationPCS.CONFIRME_PAR_CONTACT, StatutNotificationPCS.CONFIRME_MANUEL):
            return Response({"detail": "Cette alerte a déjà été accusée réception."}, status=status.HTTP_400_BAD_REQUEST)

        reponse = request.data.get('reponse')
        if reponse not in ReponseContactPCS.values:
            return Response({"detail": "Réponse invalide."}, status=status.HTTP_400_BAD_REQUEST)

        # Un seul envoi l'emporte (double appui, lien rejoué) : la commune n'est prévenue qu'une fois.
        if not NotificationAlertePCS.objects.filter(pk=notification.pk).exclude(
                statut__in=(StatutNotificationPCS.CONFIRME_PAR_CONTACT, StatutNotificationPCS.CONFIRME_MANUEL),
        ).update(statut=StatutNotificationPCS.CONFIRME_PAR_CONTACT):
            return Response({"detail": "Cette alerte a déjà été accusée réception."}, status=status.HTTP_400_BAD_REQUEST)
        notification.statut = StatutNotificationPCS.CONFIRME_PAR_CONTACT
        notification.reponse_contact = reponse
        notification.commentaire_contact = (request.data.get('commentaire') or '').strip() or None
        notification.date_confirmation = timezone.now()
        notification.save(update_fields=['statut', 'reponse_contact', 'commentaire_contact', 'date_confirmation'])
        if notification.motif == "POINT_EAU":
            # Circuit points d'eau : la tâche « appeler le CODIS » se coche d'elle-même.
            from . import circuit_eau
            circuit_eau.accuse_codis(notification)
        prevenir_de_la_reponse(notification)
        return Response(self._serialize(notification))


# ── Sites sensibles : les enjeux du territoire pour le plan de sauvegarde communal ───────────
#
# Même philosophie que RisqueCommunalViewSet.suggestions_georisques, poussée d'un cran : les
# sources ouvertes nationales (écoles, FINESS, installations classées, équipements sportifs)
# proposent, la commune décide. La différence avec les risques GASPAR, qui tiennent en sept
# lignes et sont acceptés à la volée, est le volume : plusieurs dizaines de sites par commune, à
# relire sur plusieurs séances, à annoter et à corriger — donc persistés en base avec leur
# statut, et non recalculés à chaque affichage.
class SiteSensibleViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Inventaire des enjeux d'un territoire : écoles, structures de soins, sites industriels,
    élevages, équipements recevant du public, moyens d'action.

    **Une fiche par établissement, partagée par les collectivités du territoire.** Qui importe
    le premier en fait profiter les autres, dans les deux sens : si la mairie recense son
    collège, le conseil départemental le trouve ; si le département le recense, la mairie le
    trouve. Les corrections circulent de la même façon. Ce que chacun en fait reste à lui
    (`SuiviSiteSensible` : décision, commentaire, convention, point opérationnel).

    La visibilité est donc TERRITORIALE et non plus institutionnelle : une mairie voit les
    fiches de sa commune, un conseil départemental celles de son département."""

    queryset = SiteSensible.objects.all()
    serializer_class = SiteSensibleSerializer
    permission_classes = [IsInstitutionalActor]

    def _mes_institutions(self):
        # Ses rattachements actifs ; pour un administrateur qui regarde une institution, celle-là.
        visibles = institutions_visibles(self.request)
        if visibles is None:
            return ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True
            ).values_list('institution_id', flat=True)
        return visibles

    def _institution_courante(self):
        """La collectivité au nom de laquelle l'agent agit — celle dont le suivi est lu et
        écrit. Même résolution que partout ailleurs (ContactInstitution fait autorité)."""
        try:
            return _resolve_institution_or_400(self.request)
        except Exception:
            return Institution.objects.filter(id__in=self._mes_institutions()).first()

    def _communes_de_mon_territoire(self):
        """Les communes que couvrent les collectivités de l'agent. Une mairie : la sienne. Un
        conseil départemental : les 277 de son département."""
        from .geo_lookup import communes_de_secteur

        communes = set()
        for institution in Institution.objects.filter(id__in=self._mes_institutions()):
            niveau = institution.secteur_niveau_effectif or "commune"
            if niveau == "commune":
                if institution.commune_code:
                    communes.add(institution.commune_code)
                continue
            code = self._code_secteur(institution, niveau)
            if code:
                communes.update(communes_de_secteur(niveau, code) or [])
        return communes

    def get_serializer_context(self):
        contexte = super().get_serializer_context()
        contexte['institution'] = getattr(self, '_institution_cache', None) \
            or self._institution_courante()
        self._institution_cache = contexte['institution']
        return contexte

    # Du plus étroit au plus large : une collectivité peut toujours restreindre, jamais élargir.
    NIVEAUX_ORDONNES = ("commune", "epci", "departement", "region")

    @classmethod
    def _niveaux_possibles(cls, institution):
        niveau = institution.secteur_niveau_effectif or "commune"
        if niveau == "national":
            return list(cls.NIVEAUX_ORDONNES)
        if niveau not in cls.NIVEAUX_ORDONNES:
            return ["commune"]
        return list(cls.NIVEAUX_ORDONNES[: cls.NIVEAUX_ORDONNES.index(niveau) + 1])

    @staticmethod
    def _code_secteur(institution, niveau):
        return {
            "commune": institution.commune_code,
            "epci": institution.epci_code,
            "departement": institution.departement_code,
            "region": institution.region_code,
        }.get(niveau)

    @staticmethod
    def _echelon_de(institution):
        """L'échelon de compétence d'une collectivité, déduit du niveau de secteur que son type
        lui donne déjà (SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION) : une mairie répond de sa commune,
        un conseil départemental de son département."""
        niveau = institution.secteur_niveau_effectif or "commune"
        return ECHELON_PAR_NIVEAU_SECTEUR.get(niveau, EchelonCompetence.COMMUNE)

    def get_queryset(self):
        qs = super().get_queryset()
        institution = self._institution_courante()
        # Deux Prefetch sur la même relation : mon suivi d'un côté (celui qu'on lit et écrit),
        # ceux des autres collectivités de l'autre (ce qui rend le partage visible). Sans eux,
        # une liste de 945 fiches ferait 945 requêtes.
        if institution is not None:
            qs = qs.prefetch_related(
                Prefetch('suivis', to_attr='mon_suivi', queryset=SuiviSiteSensible.objects
                         .filter(institution=institution).select_related('valide_par')),
                Prefetch('suivis', to_attr='autres_suivis',
                         queryset=SuiviSiteSensible.objects.exclude(institution=institution)
                         .select_related('institution')),
            )
        for champ in ('categorie', 'source', 'echelon_competence', 'commune_code'):
            valeur = self.request.query_params.get(champ)
            if valeur:
                qs = qs.filter(**{champ: valeur})
        # `statut` est propre à la collectivité : il se filtre sur le suivi, et « PROPOSE »
        # comprend les fiches sans aucun suivi (personne n'a encore statué).
        statut = self.request.query_params.get('statut')
        if statut and institution is not None:
            avec_suivi = SuiviSiteSensible.objects.filter(
                institution=institution, statut=statut).values('site_id')
            if statut == StatutSiteSensible.PROPOSE:
                decides = SuiviSiteSensible.objects.filter(institution=institution).exclude(
                    statut=StatutSiteSensible.PROPOSE).values('site_id')
                qs = qs.exclude(id__in=decides)
            else:
                qs = qs.filter(id__in=avec_suivi)
        if admin_sans_filtre(self.request, self):
            return qs
        # Visibilité territoriale. Le filet des deux derniers Q couvre les fiches sans commune
        # (saisie manuelle d'un lieu hors référentiel) : on ne perd pas son propre travail.
        mes_institutions = list(self._mes_institutions())
        return qs.filter(
            Q(commune_code__in=self._communes_de_mon_territoire())
            | Q(institution_origine_id__in=mes_institutions)
            | Q(id__in=SuiviSiteSensible.objects.filter(
                institution_id__in=mes_institutions).values('site_id'))
        ).distinct()

    def perform_create(self, serializer):
        """Création manuelle d'un site que les bases publiques ne connaissent pas (salle des
        fêtes, camping, exploitation agricole…). Toujours marquée SAISIE et RETENU : ce qu'un
        agent prend la peine de saisir n'a pas à repasser par une file de relecture."""
        institution = _resolve_institution_or_400(self.request)
        site = serializer.save(
            institution_origine=institution,
            environment=get_active_environment(self.request),
            source=SourceSiteSensible.SAISIE,
            source_id="",
            commune_code=self.request.data.get('commune_code') or institution.commune_code,
            commune_nom=self.request.data.get('commune_nom') or institution.commune_nom,
            # Saisi à la main, donc déjà vérifié : la fiche est marquée corrigée, et un futur
            # rapprochement par une source ne la réécrira pas.
            corrige_par=self.request.user,
            corrige_le=timezone.now(),
        )
        SuiviSiteSensible.objects.create(
            site=site, institution=institution, environment=site.environment,
            statut=self.request.data.get('statut') or StatutSiteSensible.RETENU,
            valide_par=self.request.user,
        )

    def perform_update(self, serializer):
        """Trace qui a statué. Un plan de sauvegarde se relit à plusieurs sur plusieurs mois :
        savoir qui a retenu ou écarté un site évite de refaire le débat.

        Trace aussi les conventions, pour la même raison : une convention est un engagement
        entre deux personnes morales, savoir qui l'a déclarée et quand vaut mieux qu'une case
        cochée sans auteur."""
        institution = self._institution_courante()
        suivi_avant = SuiviSiteSensible.objects.filter(
            site=serializer.instance, institution=institution,
        ).first() if institution else None
        statut_avant = suivi_avant.statut if suivi_avant else StatutSiteSensible.PROPOSE
        convention_avant = (
            bool(suivi_avant and suivi_avant.convention_existe),
            suivi_avant.convention_numero if suivi_avant else None,
            bool(suivi_avant and suivi_avant.convention_document),
        )

        statut_change = serializer.validated_data.get('statut', statut_avant) != statut_avant
        site = serializer.save()
        suivi = SuiviSiteSensible.objects.filter(
            site=site, institution=institution).first() if institution else None

        # `valide_par` veut dire « a statué », pas « a touché la ligne » : seule une décision
        # retenu/écarté l'inscrit. Une convention se trace en main courante, elle ne fait pas de
        # son auteur le décideur du sort du site.
        if statut_change and suivi is not None:
            suivi.valide_par = self.request.user
            suivi.save(update_fields=['valide_par', 'modifie_le'])
            audit_log(
                request=self.request, action_code="MODIFICATION", objet_type="SiteSensible",
                objet_id=site.id,
                commentaire=f"Site « {site.nom} » : {statut_avant} → {suivi.statut}.",
            )
        convention_apres = (
            bool(suivi and suivi.convention_existe),
            suivi.convention_numero if suivi else None,
            bool(suivi and suivi.convention_document),
        )
        if convention_apres != convention_avant:
            audit_log(
                request=self.request, action_code="MODIFICATION", objet_type="SiteSensible",
                objet_id=site.id,
                commentaire=(
                    f"Convention de « {site.nom} » : "
                    + ("déclarée" if suivi and suivi.convention_existe else "retirée")
                    + (f", n° {suivi.convention_numero}"
                       if suivi and suivi.convention_numero else "")
                    + (", document joint" if suivi and suivi.convention_document else "")
                ),
            )

    @action(detail=False, methods=["get"])
    def synthese(self, request):
        """Compteurs par catégorie et par statut, plus l'état du dernier import de chaque
        source : tout ce que l'en-tête de la page a besoin de savoir en un appel."""
        from .sites_sensibles import synthese_par_categorie

        from .opendata import sirene

        institution = _resolve_institution_or_400(request)
        environment = get_active_environment(request)
        imports = ImportOpenData.objects.filter(institution=institution, environment=environment)
        echelon_propre = self._echelon_de(institution)
        # Pour une mairie, TOUT ce qui est sur sa commune la concerne : ses installations
        # classées, ses commerces, ses élevages. Borner son compteur à l'échelon « commune »
        # masquerait l'essentiel de son plan. Le bornage ne vaut que pour une collectivité qui
        # couvre plusieurs communes et doit distinguer sa compétence du reste du territoire.
        niveau = institution.secteur_niveau_effectif or "commune"
        echelon_pour_compteur = echelon_propre if niveau != "commune" else None
        return Response({
            "institution": institution.id,
            "institution_nom": institution.nom,
            "commune_code": institution.commune_code,
            "commune_nom": institution.commune_nom,
            # De quoi faire marcher le filtrage par défaut côté page : son échelon, le nom de
            # son secteur, et les périmètres qu'elle a le droit de demander.
            "niveau": niveau,
            "secteur_nom": institution.secteur_nom,
            "echelon_propre": echelon_propre,
            "perimetres_possibles": self._niveaux_possibles(institution),
            # Sur les fiches VISIBLES (le territoire), avec le statut de MON suivi : une fiche
            # retenue par la commune voisine reste « à vérifier » pour moi.
            **synthese_par_categorie(self.get_queryset(), institution, environment,
                                     echelon_pour_compteur),
            "imports": ImportOpenDataSerializer(imports, many=True).data,
            "sources": [
                {"code": code, "libelle": libelle}
                for code, libelle in SourceSiteSensible.choices
                if code != SourceSiteSensible.SAISIE
            ],
            "themes": [
                {"code": code, "libelle": theme.libelle, "categorie": theme.categorie,
                 "defaut": theme.defaut}
                for code, theme in sirene.THEMES.items()
            ],
            "echelons": [
                {"code": code, "libelle": libelle}
                for code, libelle in EchelonCompetence.choices
            ],
        })

    @action(detail=False, methods=["post"])
    def importer(self, request):
        """Lance l'import des sources demandées (toutes par défaut) sur le périmètre demandé.

        Rend la main tout de suite dès que l'import ne tient pas dans une requête HTTP : les
        deux sources lourdes (FINESS, SIRENE) quel que soit le périmètre, et TOUTE source dès
        que le périmètre dépasse la commune — un département, c'est une dizaine d'appels
        paginés par source, une région douze fois autant (voir sites_sensibles.lancer_import).
        Ces sources rendent `asynchrone: true` ; le frontend rappelle `synthese`, qui porte
        l'avancement par territoire et la liste de ce qui a été tronqué.

        `perimetre` vaut « commune » par défaut. Une collectivité ne peut pas demander plus large
        que son propre niveau de secteur : un conseil départemental interroge son département,
        une mairie sa commune. C'est la même règle que partout ailleurs dans le projet
        (SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION), appliquée ici à l'import."""
        from .opendata import CONNECTEURS
        from .sites_sensibles import construire_perimetre, lancer_import

        institution = _resolve_institution_or_400(request)
        if not institution.commune_code:
            return Response(
                {"error": "Aucune commune associée à cette institution : impossible de "
                          "rechercher ses sites sensibles."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        demandees = request.data.get('sources')
        if demandees is None:
            demandees = [code for code in CONNECTEURS]
        if not isinstance(demandees, list) or not demandees:
            return Response({"error": "`sources` doit être une liste non vide."},
                            status=status.HTTP_400_BAD_REQUEST)
        inconnues = [s for s in demandees if s not in CONNECTEURS]
        if inconnues:
            return Response({"error": f"Sources inconnues : {', '.join(map(str, inconnues))}."},
                            status=status.HTTP_400_BAD_REQUEST)

        # SIRENE est la seule source thématique : 105 établissements à Châteauneuf pour les
        # thèmes par défaut, 3 409 à Bordeaux, et 3 270 « moyens » pour le seul Finistère. La
        # collectivité choisit ce qu'elle recense, sinon la liste est inexploitable
        # (voir opendata/sirene.py).
        from .opendata import sirene

        themes = request.data.get('themes')
        if themes is not None:
            if not isinstance(themes, list) or not themes:
                return Response({"error": "`themes` doit être une liste non vide."},
                                status=status.HTTP_400_BAD_REQUEST)
            inconnues = [t for t in themes if t not in sirene.THEMES]
            if inconnues:
                return Response(
                    {"error": f"Thèmes inconnus : {', '.join(map(str, inconnues))}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        niveau_demande = request.data.get('perimetre') or "commune"
        niveaux_possibles = self._niveaux_possibles(institution)
        if niveau_demande not in niveaux_possibles:
            return Response(
                {"error": f"Périmètre « {niveau_demande} » hors de portée de cette "
                          f"collectivité. Possibles : {', '.join(niveaux_possibles)}.",
                 "perimetres": niveaux_possibles},
                status=status.HTTP_400_BAD_REQUEST,
            )
        perimetre = construire_perimetre(niveau_demande,
                                         self._code_secteur(institution, niveau_demande))
        if not perimetre.communes:
            return Response(
                {"error": "Le périmètre demandé ne renvoie aucune commune : le référentiel des "
                          "communes n'est peut-être pas encore chargé (voir import_communes)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        environment = get_active_environment(request)
        resultats = {}
        for source in demandees:
            options = ({"themes": themes}
                       if themes and source == SourceSiteSensible.SIRENE else None)
            resultat, asynchrone = lancer_import(
                institution, source, perimetre, institution.commune_nom,
                environment, options,
            )
            resultats[source] = {"asynchrone": True} if asynchrone else resultat
        # IMPORT_LISTE et pas une consultation : l'appel écrit des lignes en base. Même code
        # que l'estimation BAN des habitations, qui importe aussi depuis une API publique.
        audit_log(
            request=request, action_code="IMPORT_LISTE", objet_type="SiteSensible",
            objet_id=institution.id,
            commentaire=f"Import open data des sites sensibles de {institution.commune_nom or institution.commune_code} "
                        f"({', '.join(demandees)}).",
        )
        return Response({"resultats": resultats})

    @action(detail=True, methods=["get"], url_path="telecharger-convention")
    def telecharger_convention(self, request, pk=None):
        """Sert la convention signée, déchiffrée à la volée, et trace le téléchargement.

        Même dispositif que les pièces d'identité de la réserve : fichier chiffré au repos,
        préfixe `documents/` bloqué par nginx, jamais d'URL /media/ directe. Une convention
        porte des noms et des signatures, parfois le domicile d'un exploitant en nom propre."""
        site = self.get_object()
        institution = self._institution_courante()
        suivi = SuiviSiteSensible.objects.filter(
            site=site, institution=institution).first() if institution else None
        if suivi is None or not suivi.convention_document:
            return Response(
                {"error": "Aucune convention de votre collectivité n'est jointe à ce site."},
                status=status.HTTP_404_NOT_FOUND)
        audit_log(
            request=request, action_code="TELECHARGEMENT", objet_type="SiteSensible",
            objet_id=site.id,
            commentaire=f"Convention de « {site.nom} »"
                        + (f" (n° {suivi.convention_numero})" if suivi.convention_numero else ""),
        )
        # .open("rb") et non .path : c'est le passage par le storage qui déchiffre.
        return FileResponse(suivi.convention_document.open("rb"))

    def perform_destroy(self, instance):
        """Retire la fiche de MON plan — pas de celui des autres.

        Depuis que la fiche est partagée, une suppression qui l'effacerait vraiment ferait
        disparaître le travail d'une autre collectivité. On supprime donc son propre suivi, et
        la fiche elle-même seulement si plus personne ne s'y rattache ET qu'elle vient d'une
        saisie manuelle — une fiche issue d'une base publique reviendrait au prochain import de
        toute façon, la détruire ne sert à rien."""
        institution = self._institution_courante()
        if institution is not None:
            SuiviSiteSensible.objects.filter(site=instance, institution=institution).delete()
        reste_suivie = SuiviSiteSensible.objects.filter(site=instance).exists()
        if not reste_suivie and instance.source == SourceSiteSensible.SAISIE:
            instance.delete()
            return
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="SiteSensible",
            objet_id=instance.id,
            commentaire=(
                f"« {instance.nom} » retiré du plan de "
                f"{institution.nom if institution else '?'}"
                + (" (fiche conservée : d'autres collectivités la suivent)" if reste_suivie
                   else " (fiche conservée : issue d'une base publique)")
            ),
        )

    @action(detail=True, methods=["get"])
    def devoiler(self, request, pk=None):
        """Rend l'adresse et les coordonnées d'un site, et laisse une trace en main courante.

        Sert les lignes marquées `personne_physique` : un exploitant en nom propre est enregistré
        chez lui, son adresse ne part donc pas avec la liste. Le dévoilement est un appel serveur
        et non une bascule d'affichage — sinon la donnée serait déjà dans le navigateur et la
        trace mentirait. Une ligne en exposition FICHE est écrite à chaque consultation, de sorte
        que « qui a vu cette fiche » reste interrogeable, comme pour une personne vulnérable."""
        site = self.get_object()
        coordonnees = site.donnees_personnelles or {}
        audit_log(
            request=request, action_code="LECTURE", objet_type="SiteSensible",
            objet_id=site.id,
            exposition=AuditLog.Exposition.FICHE,
            perimetre=AuditLog.Perimetre.GENERAL,
            commentaire=f"Coordonnées dévoilées : « {site.nom} »"
                        + (" (personne en nom propre)." if site.personne_physique else "."),
        )
        return Response({
            "adresse": site.adresse,
            "latitude": coordonnees.get("latitude") if site.personne_physique
            else (site.location.y if site.location else None),
            "longitude": coordonnees.get("longitude") if site.personne_physique
            else (site.location.x if site.location else None),
        })

    @action(detail=True, methods=["post"], url_path="creer-point")
    def creer_point(self, request, pk=None):
        """Transforme un site retenu en PointOperationnel, nom, adresse et coordonnées comprises.

        C'est la réponse directe au défaut constaté en production : des centres d'accueil créés
        sans adresse ni GPS, donc inutilisables par un habitant qui cherche où aller. Un site
        déjà converti rend 400 plutôt qu'un doublon."""
        site = self.get_object()
        institution = _resolve_institution_or_400(request)
        suivi = SuiviSiteSensible.objects.filter(site=site, institution=institution).first()
        if suivi is not None and suivi.point_operationnel_id:
            return Response(
                {"error": "Ce site a déjà un point opérationnel dans votre plan.",
                 "point": suivi.point_operationnel_id},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Un PointOperationnel est montré aux habitants, sur la carte publique. Recopier
        # dedans le nom et l'adresse d'une personne en nom propre publierait son domicile :
        # tout le dispositif de masquage se viderait par cette sortie.
        if site.personne_physique:
            return Response(
                {"error": "Cette ligne désigne une personne en nom propre : son adresse est un "
                          "domicile et un point opérationnel est public. Créez le point "
                          "manuellement si le lieu est bien un équipement."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        type_id = request.data.get('type')
        point_type = PointType.objects.filter(pk=type_id).first() if type_id else None
        if point_type is None:
            return Response({"error": "Type de point obligatoire."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = None
        crise_id = request.data.get('crise')
        if crise_id:
            crise = Crisis.objects.filter(
                pk=crise_id, environment=get_active_environment(request)
            ).first()
            if crise is None:
                return Response({"error": "Crise introuvable."},
                                status=status.HTTP_400_BAD_REQUEST)

        point = PointOperationnel.objects.create(
            nom=site.nom[:255],
            type=point_type,
            crise=crise,
            adresse=site.adresse or None,
            location=site.location,
            capacite_accueil=request.data.get('capacite_accueil') or None,
            environment=get_active_environment(request),
        )
        # Le point et la décision vivent dans le suivi : une commune et un département peuvent
        # chacun ouvrir leur propre centre sur le même gymnase sans se gêner.
        SuiviSiteSensible.objects.update_or_create(
            site=site, institution=institution,
            defaults={
                "environment": site.environment,
                "point_operationnel": point,
                "statut": StatutSiteSensible.RETENU,
                "valide_par": request.user,
            },
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="PointOperationnel",
            objet_id=point.id,
            commentaire=f"Point créé depuis le site sensible « {site.nom} » ({site.get_source_display()}).",
        )
        return Response(PointOperationnelSerializer(point, context={'request': request}).data, status=status.HTTP_201_CREATED)
