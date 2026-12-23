# Socle commun des vues (mixins, résolution d'institution et de zone, petits outils).
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
import logging
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
import requests
import datetime
import math
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS
from .perimetre_admin import admin_sans_filtre
from .permissions import (
    est_administrateur_reel,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
    effective_role_or_none,
    nom_affichable,
)
from .zone_scoping import apply_zone, widen_zone_from_request
from .models import (
    UserRole,
    Institution,
    ContactInstitution,
    User,
    Crisis,
    AffectationLogementIntervenant,
    AffectationPointBenevole,
    Team,
    TYPES_COLLECTIVITE_TERRITORIALE,
    Commune,
)


logger = logging.getLogger("core.views")


GPS_IFD_TAG = 0x8825  # PIL.ExifTags.IFD.GPSInfo


def extract_exif_metadata(filepath):
    """Retourne (metadata_publiques, metadata_privees) : les données de localisation GPS
    embarquées dans la photo (sous-IFD GPSInfo) vont exclusivement dans le second dict,
    jamais dans le premier — cohérent avec le reste de l'app qui traite la localisation
    précise comme une donnée sensible (voir _location_visible() sur les serializers)."""

    metadata_publiques = {}
    metadata_privees = {}

    try:

        image = Image.open(filepath)

        exif = image.getexif()

        if not exif:
            return metadata_publiques, metadata_privees

        gps_ifd = exif.get_ifd(GPS_IFD_TAG)

        if gps_ifd:
            for tag_id, value in gps_ifd.items():
                tag = GPSTAGS.get(tag_id, tag_id)
                metadata_privees[tag] = str(value)

        for tag_id, value in exif.items():

            if tag_id == GPS_IFD_TAG:
                continue

            tag = TAGS.get(tag_id, tag_id)

            metadata_publiques[tag] = str(value)

    except Exception:
        pass

    return metadata_publiques, metadata_privees


def _zones_des_roles(request) -> list:
    """Les zones dont les rôles opérationnels comptent pour cette requête (voir revue_droits)."""
    from .revue_droits import zones_valables

    return zones_valables(get_active_environment(request))


def _sans_matrix(vue):
    """Matrix est arrêté depuis le 26/11/2026 (messagerie interne à la place). Les anciens
    points d'entrée du chat Matrix intégré ne doivent plus lever une erreur 500 (et son courriel)
    quand Synapse ne répond pas : ils disent que la messagerie Matrix est arrêtée (503)."""
    import functools

    @functools.wraps(vue)
    def enveloppe(self, request, *args, **kwargs):
        try:
            return vue(self, request, *args, **kwargs)
        except requests.exceptions.RequestException:
            logger.info("Chat Matrix demandé alors que Matrix est arrêté (%s).", vue.__name__)
            return Response({"error": "La messagerie Matrix est arrêtée : utilisez la messagerie de l'équipe dans l'application.",
                             "matrix_arrete": True}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return enveloppe

class TagLikeViewSetMixin:
    """Pour les modèles qui fonctionnent comme des hashtags réutilisables (Competence.nom,
    InformationType.type) : recherche par mots-clés indépendante de l'ordre (`?q=transport
    animaux` remonte la même chose que `?q=animaux transport`) et création qui réutilise
    silencieusement une entrée existante proche (comparaison insensible à la casse) au lieu
    de dupliquer un thème déjà là sous une casse différente — cohérent avec l'usage attendu
    d'un tag : n'importe qui doit pouvoir en "créer" un sans jamais fragmenter le vocabulaire
    partagé par erreur de frappe sur la casse. Déplacée ici (avant sa première utilisatrice,
    BesoinViewSet) : une classe Python doit être définie avant d'être citée comme classe de
    base — NameError sinon, repéré en direct en ajoutant BesoinViewSet(TagLikeViewSetMixin,
    ...) alors que cette classe restait définie plus bas dans le fichier."""

    tag_field = "nom"

    def get_search_queryset(self, queryset, query):
        tokens = [t for t in query.strip().split() if t]
        for token in tokens:
            queryset = queryset.filter(**{f"{self.tag_field}__icontains": token})
        return queryset

    def list(self, request, *args, **kwargs):
        query = request.query_params.get("q", "").strip()
        if not query:
            return super().list(request, *args, **kwargs)

        queryset = self.get_search_queryset(self.filter_queryset(self.get_queryset()), query)
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return (
            self.get_paginated_response(serializer.data)
            if page is not None
            else Response(serializer.data)
        )


    #: Entrées qu'un visiteur sans compte peut ajouter par heure à un vocabulaire commun
    #: (22/12/2026) : les formulaires publics en ajoutent une ou deux, un script des milliers.
    CREATIONS_ANONYMES_PAR_HEURE = 10
    LONGUEUR_MAX_ANONYME = 60

    def create(self, request, *args, **kwargs):
        raw_value = " ".join(str(request.data.get(self.tag_field) or "").split())
        if raw_value:
            existing = self.get_queryset().filter(**{f"{self.tag_field}__iexact": raw_value}).first()
            if existing:
                return Response(self.get_serializer(existing).data, status=status.HTTP_200_OK)
        if not getattr(request.user, "is_authenticated", False):
            from django.core.cache import cache

            from .audit import get_client_ip

            if len(raw_value) > self.LONGUEUR_MAX_ANONYME:
                return Response({"detail": "Ce nom est trop long."}, status=status.HTTP_400_BAD_REQUEST)
            cle = f"vocabulaire-anonyme:{get_client_ip(request) or 'inconnue'}"
            cache.add(cle, 0, 3600)
            if cache.incr(cle) > self.CREATIONS_ANONYMES_PAR_HEURE:
                return Response(
                    {"detail": "Trop d'ajouts depuis ce réseau. Choisissez dans la liste, ou réessayez plus tard."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS)
        if raw_value:
            data = request.data.copy()
            data[self.tag_field] = raw_value
            serializer = self.get_serializer(data=data)
            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            headers = self.get_success_headers(serializer.data)
            return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

        return super().create(request, *args, **kwargs)


class EnvironmentScopedViewSetMixin:
    """Point de passage unique pour isoler PROD et DEMO sur tout modèle "de contenu"
    (EnvironmentScopedModel) : filtre automatiquement le queryset sur l'environnement actif de
    la requête, et tamponne toute création avec ce même environnement. Volontairement un mixin
    appliqué à chaque ViewSet concerné plutôt qu'un filtrage global implicite, pour rester
    explicite sur quels modèles sont isolés (voir la répartition contenu/vocabulaire du plan) —
    même choix de conception que TagLikeViewSetMixin ci-dessus."""

    # Actions servies sans filtre d'environnement : celles des ponts radio, qui relaient les
    # deux zones sur les mêmes radios physiques (voir ACTIONS_PONTS_RADIO).
    actions_tous_environnements = ()

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action in self.actions_tous_environnements:
            return qs
        return qs.filter(environment=get_active_environment(self.request))

    def perform_create(self, serializer):
        serializer.save(environment=get_active_environment(self.request))


def _nommer_pour(request):
    """`nommer(utilisateur)` pour les rapports : le nom affichable (pseudonymisé en zone de
    démonstration), à défaut l'identifiant."""
    return lambda utilisateur: (nom_affichable(utilisateur, request) or utilisateur.username) if utilisateur else ""


def _garder_le_rapport(request, nature, objet_id, pdf, crise=None, institution=None):
    """Garde la dernière édition du rapport, chiffrée, jusqu'à la clôture de la crise
    (core/cloture_crise.py). Un échec de conservation ne doit pas priver la personne du PDF
    qu'elle vient de demander : il est journalisé, le rapport part quand même."""
    from . import cloture_crise
    try:
        cloture_crise.conserver(nature, objet_id, pdf, crise=crise, institution=institution, edite_par=request.user,
                                toutes_les_photos=request.query_params.get("photos") == "toutes",
                                environment=get_active_environment(request))
    except Exception as exc:
        logger.warning("Rapport %s non conservé (%s).", nature, type(exc).__name__)


def _reponse_pdf(pdf: bytes, nom: str):
    import re

    from django.http import HttpResponse
    reponse = HttpResponse(pdf, content_type="application/pdf")
    reponse["Content-Disposition"] = f'attachment; filename="{re.sub(r"[^A-Za-z0-9_-]+", "-", nom).strip("-")}.pdf"'
    return reponse


def _crisis_zone_resolver(niveau, code):
    """Resolver Crisis pour _widen_zone_for_reporting/apply_zone : pas de code géo dénormalisé
    (zone_communes/zone_departements, une crise pouvant couvrir plusieurs secteurs) —
    approximé par containment sur ces listes pour commune/departement, même limite que
    DashboardStatsView._scope_to_zone. epci/region : par les communes et départements membres du
    référentiel (22/12/2026 ; jusque-là tout passait : une intercommunalité recevait les crises de
    tout le pays)."""
    if niveau == "commune":
        return Q(zone_communes__contains=[code])
    if niveau == "departement":
        return Q(zone_departements__contains=[code])
    champ = {"epci": "epci_code", "region": "region_code"}.get(niveau)
    if champ is None:
        return Q()
    membres = list(Commune.objects.filter(**{champ: code}).values_list("code", "departement_code"))
    filtre = Q(zone_communes__has_any_keys=[c for c, _ in membres])
    if niveau == "region":
        filtre |= Q(zone_departements__has_any_keys=sorted({d for _, d in membres if d}))
    return filtre


def _widen_zone_for_reporting(request, queryset, resolver=None):
    """Filtre `queryset` (action `list`) à la zone élargissable de l'appelant — strictement
    opt-in via `?scope=zone` (sans lui, comportement inchangé, quel que soit le rôle) : `list`
    sur Crisis/Offer/Request est un endpoint PARTAGÉ par plusieurs écrans (ex: CrisesComponent,
    qui doit lister TOUTES les crises pour permettre à une institution de candidater n'importe
    où — pas seulement dans sa zone), donc pas question de changer son comportement par défaut
    juste pour ReportingComponent (vue Signalements), seul appelant à envoyer ce paramètre.
    Avec `?scope=zone` : ADMINISTRATOR voit toujours tout ; un acteur institutionnel sans zone
    résolvable (institution sans commune) obtient .none() plutôt qu'une liste nationale par
    défaut ; un visiteur anonyme/simple utilisateur explicitement envoyant `scope=zone` (ne
    devrait pas arriver en usage normal) obtient aussi .none(), jamais un contournement vers
    plus de données. Élargissement explicite au-delà du niveau naturel via
    ?echelle=epci|departement|region|national (voir zone_scoping.widen_zone_from_request)."""
    if request.query_params.get('scope') != 'zone':
        return queryset
    role = effective_role_or_none(request)
    if admin_sans_filtre(request):
        return queryset
    if role not in INSTITUTIONAL_TYPES:
        return queryset.none()
    zone = widen_zone_from_request(request)
    if zone is None:
        return queryset.none()
    return apply_zone(queryset, zone, resolver=resolver)


def department_code_from_commune_code(commune_code):
    """Extrait le code département d'un code commune INSEE : 3 chiffres pour l'outre-mer
    (971-976/98x), 2 caractères sinon (dont '2A'/'2B' pour la Corse, déjà sous cette forme
    dans le code commune)."""
    if not commune_code:
        return None
    code = commune_code.strip().upper()
    if code[:2] in ('2A', '2B'):
        return code[:2]
    if code[:2] in ('97', '98'):
        return code[:3]
    return code[:2]


def parse_datetime_param(value):
    """Accepte aussi bien une date seule (YYYY-MM-DD, ce qu'envoie un <input type=date>) qu'un
    datetime ISO complet — parse_datetime seul renvoie None sur une date seule."""
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed:
        return parsed
    try:
        d = datetime.date.fromisoformat(value)
    except ValueError:
        return None
    return timezone.make_aware(datetime.datetime.combine(d, datetime.time.min))


def _filter_actif(request, queryset):
    """Filtre par défaut sur `actif=True` pour Offer/Request/Information/Team — masque les
    éléments désactivés (voir perform_destroy de ces ViewSets) sauf pour un acteur
    institutionnel qui demande explicitement `?actif=all` (ex: reporting/vue équipe/vue
    utilisateurs, qui doivent pouvoir retrouver et réactiver un élément désactivé). Un acteur
    non institutionnel qui passerait ce paramètre ne voit aucune différence : il ne doit de
    toute façon jamais voir le contenu désactivé d'autrui."""
    if (
        request.query_params.get('actif') == 'all'
        and request.user.is_authenticated
        and get_effective_role(request) in INSTITUTIONAL_TYPES
    ):
        return queryset
    return queryset.filter(actif=True)


def _appartient_a_institution(request, institution) -> bool:
    """Un admin plateforme n'est jamais limité par cette vérification ; sinon, l'appelant doit
    être un contact actif de l'institution donnée — même garde-fou territorial que
    approve_account/reject_account, appliqué ici aux actions qui agissent sur une équipe."""
    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return True
    from .delegation_gestion import est_delegue
    # Ou il agit pour cette collectivité par délégation de gestion (21/11/2026).
    return ContactInstitution.objects.filter(
        institution=institution, utilisateur=request.user, actif=True,
    ).exists() or est_delegue(request.user, institution)


def _appartient_a_equipe(request, team) -> bool:
    """Vrai si l'utilisateur appartient à l'institution responsable OU à l'institution
    délégataire de l'équipe — une fois une délégation active, l'institution délégataire gère
    l'équipe au quotidien à égalité avec l'institution responsable (invitations, mission,
    ressources, dossiers). Changer l'institution responsable ou la délégation elle-même reste
    en revanche réservé à l'institution responsable seule (voir perform_update,
    definir_delegation/retirer_delegation)."""
    if _appartient_a_institution(request, team.institution):
        return True
    return bool(team.institution_delegataire_id) and _appartient_a_institution(
        request, team.institution_delegataire
    )


def _peut_operer_equipe(request, team) -> bool:
    """Le travail opérationnel sur une équipe (mission, points, hébergement, ressources,
    dossiers, canaux, planning) : son institution, ou la collectivité qui a accepté chez elle
    l'association qui l'a engagée (core/mobilisations.equipes_regulees, 15/12/2026)."""
    from .mobilisations import regule_equipe
    return _appartient_a_equipe(request, team) or regule_equipe(request, team)


def _verifier_onboarding_termine(user):
    """Un compte Autorité locale est activé (is_active=True, JWT délivré) par
    AccountActivationView AVANT le rattachement effectif à son institution, qui se fait dans une
    requête séparée et plus tardive (UserViewSet.confirmer_institution/creer_mon_institution,
    voir institution_attachment.attach_user_with_role qui vide ensuite pending_institution_name)
    -- IsInstitutionalActor ne vérifie que le type de compte, pas ce rattachement, donc un
    utilisateur peut se glisser dans cette fenêtre (incident Thierry Larrivière, 15/10 : crise
    déclarée 43s avant la fin de son rattachement, checklist PCS silencieusement non générée par
    le garde existant dans CrisisViewSet.perform_create). Même condition que
    UserSerializer.get_needs_institution_setup, mais exploitée ici comme un vrai garde-fou
    bloquant plutôt qu'un simple indicateur d'affichage côté frontend."""
    if user.type == UserRole.LOCAL_AUTHORITY and user.pending_institution_name:
        raise ValidationError({
            "onboarding": "Votre inscription n'est pas encore terminée : rattachez d'abord votre "
                          "compte à votre institution (page « Finalisez votre inscription ») "
                          "avant de déclarer une crise.",
        })


def _resolve_institution_or_400(request):
    """Institution explicitement choisie dans le payload si l'appelant y a accès (ou est
    administrateur), sinon celle de son propre rattachement actif (ContactInstitution, la
    relation faisant autorité — voir UserSerializer.get_institution_id) — lève une erreur de
    validation si aucune des deux n'est disponible. Utilisé par ZoneViewSet/PlanViewSet, qui
    exigent toujours une institution (contrairement à PointOperationnel, qui peut s'en passer,
    voir PointOperationnelViewSet._resolve_institution_for_new_team)."""
    institution = None
    institution_id = request.data.get('institution')
    if institution_id:
        try:
            candidate = Institution.objects.filter(pk=institution_id).first()
        except (TypeError, ValueError, DjangoValidationError):
            candidate = None   # identifiant illisible : comme une institution inconnue, pas une panne
        is_own = candidate and _appartient_a_institution(request, candidate)
        if candidate and (is_own or get_effective_role(request) == UserRole.ADMINISTRATOR):
            institution = candidate

    # Le contexte courant d'abord (21/11/2026) : pour un délégué qui agit pour une mairie, ou
    # un compte membre de plusieurs institutions, « le premier rattachement » désignait au
    # hasard une autre institution que celle pour laquelle il travaille.
    courante = getattr(request.user, "institution", None)
    if institution is None and courante is not None and _appartient_a_institution(request, courante):
        institution = courante

    if institution is None:
        contact = ContactInstitution.objects.filter(
            utilisateur=request.user, actif=True
        ).select_related("institution").first()
        institution = contact.institution if contact else None

    if institution is None:
        raise ValidationError(
            {"institution": "Impossible de déterminer l'institution : précisez-la explicitement."}
        )
    return institution


def _lancer_ou_consulter_tache(request, commune_code, type_tache, lire_cache_fn, tache_celery, forcer):
    """Factorise le patron commun aux deux vues de simulation d'inondation (paliers et adresses,
    voir docstrings respectives) : lit le cache si prêt, sinon consulte/déclenche la tâche Celery
    correspondante -- jamais de calcul synchrone ici (voir core/inondation.py)."""
    from .models import StatutTacheInondation, TacheSimulationInondation

    environment = get_active_environment(request)

    if not forcer:
        resultat = lire_cache_fn(commune_code, environment=environment)
        if resultat is not None:
            return Response({"statut": StatutTacheInondation.TERMINEE, **resultat})

    tache = TacheSimulationInondation.objects.filter(
        commune_code=commune_code, environment=environment, type_tache=type_tache,
    ).first()
    if tache is not None and tache.statut == StatutTacheInondation.EN_COURS and not forcer:
        return Response({"statut": StatutTacheInondation.EN_COURS}, status=status.HTTP_202_ACCEPTED)
    # Un échec n'est rendu tel quel qu'une minute : au-delà, rouvrir la commune relance le calcul
    # (avant, un échec passager de l'IGN restait affiché pour toujours sans « forcer »).
    if (tache is not None and tache.statut == StatutTacheInondation.ECHEC and not forcer
            and tache.date_fin and timezone.now() - tache.date_fin < datetime.timedelta(minutes=1)):
        return Response(
            {"statut": StatutTacheInondation.ECHEC, "erreur": tache.erreur},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    TacheSimulationInondation.objects.update_or_create(
        commune_code=commune_code, environment=environment, type_tache=type_tache,
        defaults={"statut": StatutTacheInondation.EN_COURS, "date_fin": None, "erreur": None},
    )
    tache_celery.delay(commune_code, environment, forcer)
    return Response({"statut": StatutTacheInondation.EN_COURS}, status=status.HTTP_202_ACCEPTED)

def _information_zone_resolver(niveau, code):
    """Resolver pour filter_queryset_to_viewer_zone(InformationViewSet) : Information n'a,
    contrairement à Offer/Request, que commune_code (pas epci_code/departement_code/
    region_code dénormalisés) — sans ce resolver, le filtre par défaut de zone_scoping.py
    tentait `.filter(epci_code=...)` sur un champ inexistant et levait une FieldError pour
    toute institution de niveau EPCI/département/région (reproduit en appelant la liste des
    signalements avec un compte SDIS/préfecture). Résout la liste des communes membres du
    secteur via le référentiel Commune (déjà utilisé ailleurs, ex: commune_secteur_codes)
    plutôt que d'improviser une correspondance directe qui n'existe pas sur ce modèle."""
    if niveau == "commune":
        return Q(commune_code=code)
    champ_commune = {"epci": "epci_code", "departement": "departement_code", "region": "region_code"}[niveau]
    communes = Commune.objects.filter(**{champ_commune: code}).values_list("code", flat=True)
    return Q(commune_code__in=communes)


def _peut_voir_intervenant(request, personne, crise_id=None, sans_logement=False) -> bool:
    """Un membre qu'on voit déjà, une personne des équipes de son institution, ou quelqu'un mobilisé
    sur une crise dont l'institution est membre (22/12/2026 : tout compte institutionnel ouvrait la
    fiche de n'importe qui)."""
    from . import role_crise
    from .visibilite_membres import filtre_utilisateurs_visibles
    if est_administrateur_reel(request):
        return True
    if User.objects.filter(filtre_utilisateurs_visibles(request.user), pk=personne.pk).exists():
        return True
    miennes = role_crise.institutions_de(request)
    equipes = Team.objects.filter(Q(members=personne) | Q(leader=personne) | Q(regulateur=personne),
                                  environment=get_active_environment(request))
    if equipes.filter(Q(institution_id__in=miennes) | Q(institution_delegataire_id__in=miennes)).exists():
        return True
    engagements = (Q(pk__in=equipes.values('assigned_crises'))
                   | Q(pk__in=AffectationPointBenevole.objects.filter(benevole=personne).values('point__crise')))
    if not sans_logement:
        # Le logement ne compte pas quand il s'agit justement d'en affecter un.
        engagements |= Q(pk__in=AffectationLogementIntervenant.objects.filter(intervenant=personne).values('crise'))
    crises = Crisis.objects.filter(environment=get_active_environment(request)).filter(engagements)
    return any(role_crise.est_membre(request, c) for c in crises)


def _institution_est_autorite_locale(institution) -> bool:
    """Institution de type collectivité territoriale (mairie/EPCI/département/région, voir
    TYPES_COLLECTIVITE_TERRITORIALE, core/models.py), à distinguer des associations/AASC et des
    services de l'État (SDIS, préfecture...) qui partagent pourtant le même niveau de secteur
    (voir SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION, core/geo_reference.py) : seules ces dernières
    passent par le workflow d'acceptation d'une déclaration ACTEUR (voir
    ImplicationInstitutionViewSet.perform_create/valider/refuser). Élargi de mairie/EPCI à
    département/région le 15/10 (demande utilisateur) : couvre aussi la création de Zone,
    d'interlocuteur d'alerte PCS, et l'activation du module Estimation des dégâts (seuls
    appelants de cette fonction) -- un conseil départemental/régional relève du même domaine
    PCS/PICS."""
    type_code = (getattr(institution.type, 'code', '') or '').upper()
    return type_code in TYPES_COLLECTIVITE_TERRITORIALE


def _institution_est_publique(institution) -> bool:
    """Une institution est publique — pas de mandat requis pour agir sur une crise — si son
    type est explicitement marqué `est_public` (voir InstitutionType.est_public, seedé pour
    les codes connus par la migration 0141) OU s'il s'agit d'une mairie/EPCI au sens de
    `_institution_est_autorite_locale` (code non seedé, ex: créé dynamiquement depuis
    l'annuaire officiel sous une casse/orthographe différente, ou institution de test) — les
    deux critères se complètent, aucun des deux seuls ne couvre tous les cas réels."""
    return bool(getattr(institution.type, "est_public", False)) or _institution_est_autorite_locale(institution)


def _institutions_gouvernees(utilisateur):
    """Institutions où cette personne est au bureau. Un seul endroit, pour que les trois
    ViewSets ci-dessus ne divergent pas sur la définition de « mon association »."""
    return ContactInstitution.objects.filter(
        utilisateur=utilisateur, membre_bureau=True, actif=True,
    ).values_list("institution_id", flat=True)


def _haversine_km(lat1, lon1, lat2, lon2):
    rayon_terre_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * rayon_terre_km * math.asin(math.sqrt(a))


_logger_sync = logging.getLogger("core.views")
