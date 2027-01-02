"""Permissions DRF réutilisables liées au type de compte (User.type)."""
import hashlib

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import Environment, UserRole

INSTITUTIONAL_TYPES = {
    UserRole.LOCAL_AUTHORITY,
    UserRole.ORGANIZED_RESCUE,
    UserRole.ADMINISTRATOR,
    UserRole.REGULATEUR,
}


class DenyInDemo(BasePermission):
    """Refuse toute action en zone DEMO — pour les écritures sur des ressources dont la
    configuration/affectation ne doit jamais être modifiable depuis la démo (ex: companion/
    nœud personnel MeshCore, voir CompagnonMeshCoreViewSet/NoeudMeshUtilisateurViewSet,
    demande explicite du 14/09). La LECTURE (list/retrieve) de ces mêmes ressources reste
    volontairement possible mais masquée au niveau du serializer (même principe que
    UserSerializer.to_representation pour email/téléphone) : jamais cette permission sur
    list/retrieve, qui doivent continuer à alimenter la carte et la messagerie en démo."""
    message = "Indisponible depuis la zone de démonstration."

    def has_permission(self, request, view):
        return get_active_environment(request) != Environment.DEMO


def get_active_environment(request):
    """Zone active de la requête (PROD par défaut), choisie par le frontend via l'en-tête
    X-Environment (bascule "kill switch"). Cette valeur ne fait que sélectionner laquelle de
    deux configurations déjà décidées par un admin (type/demo_role) s'applique — elle ne peut
    jamais accorder plus de droits que ce que l'admin a explicitement réglé pour cet
    utilisateur, et sert aussi de filtre sur les données (voir EnvironmentScopedViewSetMixin
    dans views.py), donc pas de scénario où on "prétend" un environnement pour lire les
    données d'un autre."""
    value = request.META.get("HTTP_X_ENVIRONMENT", Environment.PROD)
    if value not in (Environment.PROD, Environment.DEMO):
        raise ValidationError({"environment": "Environnement invalide (PROD ou DEMO attendu)."})
    if value == Environment.DEMO and _visiteur_anonyme(request):
        # La formation n'existe que pour un compte à qui elle a été ouverte (22/12/2026). Un
        # navigateur resté en « formation » après une déconnexion montrait au visiteur suivant
        # des crises fictives, et rangeait sa demande d'aide là où personne ne la verrait.
        return Environment.PROD
    return value


def _visiteur_anonyme(request) -> bool:
    """Une requête d'API dont l'appelant n'est pas connecté. Seulement pour une requête DRF :
    sur une requête Django brute, `user` ne dit rien d'un jeton que DRF n'a pas encore lu."""
    from rest_framework.request import Request

    if not isinstance(request, Request):
        return False
    try:
        return not getattr(request.user, "is_authenticated", False)
    except Exception:  # noqa: BLE001 — une authentification en échec est traitée ailleurs
        return False


def send_mail_env_aware(request, subject, message, from_email, recipient_list, **kwargs):
    """Enveloppe django.core.mail.send_mail pour les notifications opérationnelles
    (affectation, confirmation de création...) : en zone DEMO, redirige systématiquement vers
    l'utilisateur connecté à l'origine de l'action plutôt que vers le destinataire enregistré
    (souvent fictif/de repli en démo, ex: contact anonyme du formulaire "Autre information") —
    pour que les comptes de démonstration voient concrètement ce que l'appli aurait envoyé,
    sans jamais spammer une adresse tierce. Sans effet en PROD. Ne concerne pas les emails de
    cycle de vie de compte (inscription, activation, validation) : structurellement propres à
    PROD, la démo ne crée jamais de compte."""
    from .audit import send_mail_logged

    if get_active_environment(request) == Environment.DEMO and getattr(request.user, "is_authenticated", False):
        recipient_list = [request.user.email]
        subject = f"[DEMO] {subject}"
    return send_mail_logged(request, subject, message, from_email, recipient_list, **kwargs)


def get_effective_role(request):
    """Rôle appliqué pour CETTE requête : `user.type` en PROD, `user.demo_role` en DEMO.
    À utiliser à la place de tout accès direct à `request.user.type` dans les contrôles de
    permission, pour que la bascule démo/prod soit respectée uniformément partout.

    Dans une vue d'un domaine fermé à sa structure (accès limité, core/acces_limite.py), un
    compte institutionnel est traité comme un compte simple : il garde ce que tout le monde a."""
    role = _role_effectif_brut(request)
    if (getattr(request, "_acces_ferme", None) and role in INSTITUTIONAL_TYPES
            and role != UserRole.ADMINISTRATOR):
        return UserRole.SIMPLE_USER
    return role


def _role_effectif_brut(request):
    """Le rôle effectif, avant la limite par domaine."""
    if get_active_environment(request) == Environment.DEMO:
        if not request.user.demo_role:
            raise PermissionDenied("Vous n'avez pas accès à la zone de démonstration.")
        return request.user.demo_role
    role = request.user.type
    if role == UserRole.ADMINISTRATOR or not getattr(request.user, "is_authenticated", False):
        return role
    memo = getattr(request, "_role_effectif_memo", None)
    if memo is not None:
        return memo
    from .delegation_gestion import contexte_delegue, utilisateur_en_export_seul
    if utilisateur_en_export_seul(request.user):
        # Convention rompue avec l'AASC qui fournissait l'accès : plus aucun droit
        # institutionnel, seul l'export reste (vue dédiée, contrôle propre).
        role = UserRole.SIMPLE_USER
    elif contexte_delegue(request) is not None:
        # Agir pour une collectivité par délégation de gestion, c'est agir avec ses droits
        # (21/11/2026). Le registre des personnes vulnérables reste fermé : il exige une
        # habilitation nominative, qu'un délégué ne peut pas se donner (voir
        # HabilitationRegistreVulnerablesViewSet._collectivite_du_designant).
        role = UserRole.LOCAL_AUTHORITY
    try:
        request._role_effectif_memo = role
    except AttributeError:
        pass
    return role


def effective_role_or_none(request):
    """Variante non-bloquante de get_effective_role, pour les vérifications de visibilité
    "douces" (ex: masquer un champ de localisation) qui ne doivent jamais faire échouer toute
    une réponse à cause d'un client qui prétend être en DEMO sans y avoir droit — contrairement
    à un vrai contrôle de permission, où l'échec explicite (403) est voulu."""
    try:
        return get_effective_role(request)
    except PermissionDenied:
        return None


def is_regulateur_aut_locale_de_la_crise(request, crise) -> bool:
    """L'utilisateur courant est-il un compte AUT_LOCALE (rôle effectif, prod/démo) rattaché à
    une institution elle-même impliquée (validée, active) sur `crise` ? — condition
    d'autorisation pour valider/refuser une déclaration ACTEUR en attente d'une institution
    tierce (ImplicationInstitutionViewSet.valider/refuser), et pour piloter l'affichage des
    boutons correspondants côté ImplicationInstitutionSerializer.peut_valider. Défini ici (et
    pas dans serializers.py/views.py) pour être appelable depuis les deux sans import
    circulaire — même raison que _peut_gerer_stock_point."""
    if not request.user or not request.user.is_authenticated:
        return False
    role = effective_role_or_none(request)
    # L'administrateur aussi (oubli constaté le 22/10/2026 en démo sur la cellule de crise :
    # bouton Valider refusé en 403 pour un compte ADMIN), comme partout ailleurs dans l'appli.
    if role == UserRole.ADMINISTRATOR:
        return administre(request, crise)
    if role != UserRole.LOCAL_AUTHORITY:
        return False

    # ContactInstitution (rattachement institutionnel), pas User.institution (FK direct
    # distinct, réservé à la "Vue Ma collectivité" — voir UserSerializer.get_ma_zone) : c'est
    # ContactInstitution que ImplicationInstitutionViewSet utilise déjà partout ailleurs
    # (perform_create/_can_manage) pour déterminer "l'institution de l'appelant".
    from .models import ContactInstitution, ImplicationInstitution, StatutImplication

    institution_ids = ContactInstitution.objects.filter(
        utilisateur=request.user, actif=True,
    ).values_list('institution_id', flat=True)
    from .delegation_gestion import collectivites_deleguees
    institution_ids = list(institution_ids) + [c.id for c in collectivites_deleguees(request.user)]
    return ImplicationInstitution.objects.filter(
        crise=crise, institution_id__in=institution_ids, statut=StatutImplication.VALIDEE, actif=True,
    ).exists()


class IsInstitutionalActor(BasePermission):
    """Autorise les comptes institutionnels (autorité locale, secours organisés, admin) —
    au sens du rôle EFFECTIF de la requête (prod ou démo selon la bascule active)."""

    message = "Cette action est réservée aux acteurs institutionnels."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and get_effective_role(request) in INSTITUTIONAL_TYPES
        )


def institution_agit_sur(request, obj) -> bool:
    """Une demande, une offre ou un signalement que l'institution de l'appelant peut traiter : dans
    sa zone, rattaché à une crise où elle intervient, déposé pour elle, ou confié à l'une de ses
    équipes. Un objet sans commune ni crise reste ouvert : rien ne dit de qui il relève."""
    from . import role_crise
    from .zone_scoping import object_in_viewer_zone_via_commune

    if effective_role_or_none(request) == UserRole.ADMINISTRATOR:
        return administre(request, obj)
    crise = getattr(obj, "crisis", None)
    if crise is None and not getattr(obj, "commune_code", None):
        return True
    if object_in_viewer_zone_via_commune(request, obj):
        return True
    if crise is not None and role_crise.est_membre(request, crise) and not role_crise.releve_d_une_autre(
            request, crise, getattr(obj, "commune_code", None)):
        return True
    miennes = role_crise.institutions_de(request)
    if getattr(obj, "institution_id", None) in miennes:
        return True
    equipes = getattr(obj, "assigned_teams", None)
    return equipes is not None and equipes.filter(
        Q(institution_id__in=miennes) | Q(institution_delegataire_id__in=miennes)
        | Q(regulateur=request.user) | Q(leader=request.user)).exists()


def peut_gerer_depot(request, depot) -> bool:
    """Une demande ou une offre, avec ses photos et ses créneaux : son auteur, ou une institution
    qu'elle concerne. L'offre qui appartient à une institution (un bénévole d'association) ne
    relève que d'elle ; les autres suivent la règle des dépôts, fermée aux structures à accès
    limité (31/12/2026)."""
    from . import role_crise
    from .acces_limite import Domaine, ferme_pour

    user = request.user
    if not (user and user.is_authenticated):
        return False
    if depot.author_id == user.id:
        return True
    if effective_role_or_none(request) not in INSTITUTIONAL_TYPES:
        return False
    institution_id = getattr(depot, "institution_id", None)
    if institution_id and institution_id in role_crise.institutions_de(request):
        return True
    if institution_id and effective_role_or_none(request) != UserRole.ADMINISTRATOR:
        return False
    return not ferme_pour(request, Domaine.DEMANDES) and institution_agit_sur(request, depot)


def peut_completer_depot(request, depot) -> bool:
    """Joindre une photo ou un créneau à un dépôt. Sans compte, il n'y a pas d'auteur à
    reconnaître : le déposant présente le jeton reçu à la création (core/jeton_depot.py)."""
    from .jeton_depot import prouve

    if depot.author_id is None and prouve(request, depot):
        return True
    return peut_gerer_depot(request, depot)


class IsOwnerOrInstitutional(BasePermission):
    """Autorise l'auteur (compte lié, `obj.author`) d'un contenu public à le modifier ou le
    supprimer lui-même, en plus des acteurs institutionnels. Offer/Request/Information sont en
    `permission_classes = [AllowAny]` pour permettre la création publique (y compris anonyme) —
    sans `get_permissions()` dédié pour update/partial_update/destroy, cette même permission
    s'appliquait à CES actions aussi : n'importe qui, même anonyme, pouvait modifier ou
    supprimer le contenu de n'importe qui d'autre (vérifié en le reproduisant). La suppression
    anonyme reste possible par ailleurs via le lien à jeton envoyé par email
    (delete-offer/delete-request/delete-information), qui ne passe pas par ce ViewSet."""

    message = "Vous ne pouvez modifier ou supprimer que votre propre contenu."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if obj.author_id == request.user.id:
            return True
        # Une institution, seulement chez elle ou sur ses crises (22/12/2026).
        return IsInstitutionalActor().has_permission(request, view) and institution_agit_sur(request, obj)


class IsOfferOwnerOrInstitutional(BasePermission):
    """Même principe que IsOwnerOrInstitutional, pour les objets qui n'ont pas d'auteur direct
    mais dépendent d'une Offer (ex: DisponibiliteOffre) — l'auteur de l'offre parente fait
    autorité. DisponibiliteOffreViewSet était en `permission_classes = [AllowAny]` sur toute la
    classe, sans aucune restriction : n'importe qui, même anonyme, pouvait créer/modifier/
    supprimer les créneaux de disponibilité de n'importe quel bénévole sur n'importe quelle
    offre (vérifié en le reproduisant)."""

    message = "Vous ne pouvez modifier ou supprimer que les disponibilités de votre propre offre."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        return peut_gerer_depot(request, obj.offer)


class IsInstitutionMemberOrAdministrator(BasePermission):
    """Seul un membre actif de CETTE institution précise (ContactInstitution), ou un
    administrateur plateforme, peut la modifier — contrairement à IsInstitutionalActor
    (n'importe quel acteur institutionnel, de n'importe quelle institution), qui laissait
    n'importe quel compte authentifié institutionnel éditer l'institution de quelqu'un d'autre
    (InstitutionViewSet n'avait aucune restriction de permission sur update/partial_update)."""

    message = "Seul un membre de cette institution peut la modifier."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        # En démonstration, les vraies institutions sont montrées mais ne s'écrivent pas : un
        # rôle de démonstration n'a aucun droit sur elles (22/12/2026).
        if getattr(obj, "environment", None) == Environment.PROD \
                and get_active_environment(request) == Environment.DEMO:
            return est_administrateur_reel(request)
        if get_effective_role(request) == UserRole.ADMINISTRATOR:
            return True
        from .delegation_gestion import est_delegue
        from .institution_attachment import est_type_associatif
        from .models import ContactInstitution
        contacts = ContactInstitution.objects.filter(
            institution=obj, utilisateur=request.user, actif=True,
            environment=get_active_environment(request),
        )
        # Une association est gouvernée par son bureau (16/12/2026) : un simple bénévole ne
        # modifie pas sa fiche, ses coordonnées ni ses réglages.
        if est_type_associatif(getattr(getattr(obj, "type", None), "code", None)):
            contacts = contacts.filter(membre_bureau=True)
        return contacts.exists() or est_delegue(request.user, obj)


class IsSelfOrInstitutional(BasePermission):
    """Pour UserViewSet : un compte ne peut modifier/supprimer que lui-même, en plus des
    acteurs institutionnels — sans permission dédiée, UserViewSet (permission par défaut
    IsAuthenticated, aucun get_permissions()) laissait n'importe quel compte authentifié
    modifier ou supprimer le compte de n'importe qui d'autre par son UUID (vérifié en le
    reproduisant)."""

    message = "Vous ne pouvez modifier ou supprimer que votre propre compte."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if IsInstitutionalActor().has_permission(request, view):
            return True
        return obj.pk == request.user.pk


class IsOwnDeclarationOrInstitutional(BasePermission):
    """Autorise l'auteur d'une déclaration de sécurité ("je suis en sécurité") à modifier sa
    propre situation (arrivée/départ d'un centre d'accueil, relogement...), en plus des
    acteurs institutionnels qui peuvent modifier n'importe quelle déclaration."""

    message = "Vous ne pouvez modifier que vos propres déclarations."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if IsInstitutionalActor().has_permission(request, view):
            return True
        return obj.declare_par_id == request.user.id


class IsAdministrator(BasePermission):
    """Autorise uniquement les comptes administrateur, au sens du rôle effectif de la requête."""

    message = "Cette action est réservée aux administrateurs."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and get_effective_role(request) == UserRole.ADMINISTRATOR
        )


def est_administrateur_reel(request) -> bool:
    """Administrateur en PROD (`User.type`), jamais par le rôle de démonstration ni par une
    délégation (21/12/2026). À exiger pour ce qui touche aux comptes : `User` est commun aux
    deux zones, un `demo_role` ne doit donc rien pouvoir y changer."""
    utilisateur = getattr(request, "user", None)
    return bool(utilisateur and utilisateur.is_authenticated and utilisateur.type == UserRole.ADMINISTRATOR)


def administre(request, objet=None) -> bool:
    """Ce compte agit-il en administrateur sur cet objet ? Sur un objet de production (ou sans
    zone : comptes, institutions réelles montrées dans les deux zones), seul l'administrateur
    réel ; le rôle « administrateur » prêté pour la formation ne vaut que sur les objets de la
    zone de formation (22/12/2026)."""
    if est_administrateur_reel(request):
        return True
    if objet is None or getattr(objet, "environment", Environment.PROD) != Environment.DEMO:
        return False
    return get_active_environment(request) == Environment.DEMO and get_effective_role(request) == UserRole.ADMINISTRATOR


class IsAdministrateurReelOuLecture(BasePermission):
    """Lecture à tout compte connecté, écriture au seul administrateur réel."""

    message = "Cette action est réservée aux administrateurs."

    def has_permission(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return bool(request.user and request.user.is_authenticated)
        return est_administrateur_reel(request)


class PeutAgirPourCompagnon(BasePermission):
    """Écrire dans la file d'un companion radio, ou la lire.

    **Ferme un trou préexistant**, constaté le 13/11/2026 : `MessageMeshLogViewSet` accordait
    `create`, `partial_update` et `a-envoyer` à `IsAuthenticated` seul, en supposant dans un
    commentaire que l'appelant était « un compte de service, pas un acteur institutionnel
    humain » — sans jamais le vérifier. Conséquences concrètes :

    - `/messages-meshcore/a-envoyer/` **sans paramètre `compagnon`** rendait la file sortante
      de TOUS les companions de la plateforme, à tout compte inscrit — contenu des messages
      compris ;
    - n'importe qui pouvait déposer un **faux message entrant** attribué à une radio.

    Trois familles d'appelants légitimes :

    1. le **compte de service d'un pont** ou d'un satellite approuvé, comme aujourd'hui — c'est
       lui qui tient la radio dans le cas nominal ;
    2. un **relais navigateur** avec une session vivante sur CE companion (voir
       `core/relais_navigateur.py`) : le poste verrouillé où l'on ne peut rien installer ;
    3. un **administrateur au sens du rôle RÉEL**, pour le diagnostic. Jamais le rôle effectif :
       un `demo_role=ADMIN` prêté pour une démonstration ne donne pas la main sur une radio
       réelle — même raisonnement que `EstComptePont`.

    **Le companion doit être nommé.** Une requête qui n'en désigne aucun est refusée aux
    appelants de la famille 2 : c'est précisément la forme qui faisait fuiter toutes les files.
    Les comptes de service, eux, interrogent parfois sans filtre et gardent ce droit.

    **Ne s'applique PAS à la création d'un message sortant**, et la nuance a coûté 15 tests le
    13/11/2026 : un message SORTANT est écrit par un HUMAIN — le régulateur qui compose dans le
    chat radio — et déposé en file pour que le pont l'émette plus tard. Seuls sont des gestes
    de passerelle : déposer un message ENTRANT (ce que la radio a entendu), lire la file
    sortante, et marquer un envoi abouti ou échoué. Voir `PeutEcrireMessageMesh`.
    """

    message = ("Vous ne pouvez agir que pour une radio dont vous relayez activement la "
               "liaison, ou avec un compte de service de passerelle.")

    def has_permission(self, request, view):
        from .relais_navigateur import compagnon_par_id, protocole_de, session_active

        utilisateur = request.user
        if not getattr(utilisateur, "is_authenticated", False):
            return False

        # 1. Compte de service d'un pont / satellite, et 3. administrateur réel : inchangé.
        if getattr(utilisateur, "compte_service_pont", False):
            return True
        if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
            return True
        # Import tardif : models importe permissions indirectement par ailleurs. Même
        # vérification que EstComptePont — un satellite approuvé tient une radio.
        from .models import Satellite, StatutEnrolementSatellite
        if Satellite.objects.filter(
                compte_service=utilisateur,
                statut_enrolement=StatutEnrolementSatellite.APPROUVE).exists():
            return True

        # 2. Relais navigateur : le companion doit être identifié, et la session vivante.
        compagnon_id = self._compagnon_designe(request, view)
        if not compagnon_id:
            return False
        compagnon = compagnon_par_id(compagnon_id)
        if compagnon is None:
            return False
        # Le companion doit être du protocole de CET endpoint : une session MeshCore ne donne
        # pas la main sur la file Meshtastic, même si un identifiant traînait d'une table à
        # l'autre.
        attendu = getattr(view, "protocole_relais", "MESHCORE")
        if protocole_de(compagnon) != attendu:
            return False
        return session_active(utilisateur, compagnon) is not None

    @staticmethod
    def _compagnon_designe(request, view):
        """Le companion visé par la requête.

        Nommé dans le corps ou dans l'URL — ou, pour un `PATCH /<id>/`, **lu sur le message
        lui-même**. Correction du 14/11/2026 : un relais marque un envoi par
        `PATCH /messages-meshcore/<id>/ {statut}`, sans répéter son companion. La permission le
        refusait donc toujours, et en situation le navigateur aurait renvoyé le même message à
        chaque cycle, indéfiniment, faute de pouvoir le marquer envoyé."""
        # Une lecture (les files `a-envoyer`) ne se filtre que par l'URL (23/12/2026) : nommer
        # sa radio dans le corps et une autre dans `?compagnon=` livrait la file de l'autre.
        if request.method in SAFE_METHODS:
            return request.query_params.get("compagnon")
        # L'objet d'abord (22/12/2026) : nommer SA radio dans le corps donnait la main sur le
        # message d'une autre.
        pk = getattr(view, "kwargs", {}).get("pk")
        queryset = getattr(view, "queryset", None)
        if pk and queryset is not None:
            try:
                de_l_objet = queryset.model.objects.filter(pk=pk).values_list(
                    "compagnon_id", flat=True).first()
            except Exception:  # identifiant mal formé, ou objet sans radio attitrée
                de_l_objet = None
            if de_l_objet:
                return de_l_objet
            # Un message de canal ne vise en général aucune radio : le relais nomme la sienne
            # dans l'URL. Sans cela il ne pouvait plus le marquer envoyé, et le réémettait à
            # chaque cycle.
        return (request.data.get("compagnon") if hasattr(request, "data") else None) \
            or request.query_params.get("compagnon")


class PeutEcrireMessageMesh(BasePermission):
    """Créer un message mesh : la règle dépend de la DIRECTION, pas de l'action.

    Distinction apprise de force le 13/11/2026, après avoir bloqué le chat radio en serrant la
    vis sur l'ensemble de `create` :

    - **SORTANT** : un humain compose. C'est le régulateur qui écrit « rentrez à la base » dans
      le chat ; le message part en file et le pont l'émettra. Droit d'acteur institutionnel,
      comme avant.
    - **ENTRANT** : c'est un geste de passerelle — on dépose ce que la radio a entendu. Droit
      réservé à qui tient la radio (voir `PeutAgirPourCompagnon`), sans quoi n'importe qui
      fabrique un faux message attribué à un intervenant de terrain.

    Serrer les deux de la même façon casse le chat ; les laisser ouverts tous les deux laisse
    fabriquer de faux messages. Il fallait les séparer.
    """

    message = PeutAgirPourCompagnon.message

    def has_permission(self, request, view):
        from .models import DirectionMessageMesh

        direction = (request.data.get("direction") if hasattr(request, "data") else None) or ""
        if direction == DirectionMessageMesh.ENTRANT:
            return PeutAgirPourCompagnon().has_permission(request, view)
        return IsInstitutionalActor().has_permission(request, view)


class PeutEcrireMessageCanal(BasePermission):
    """Créer un message de CANAL : même séparation par direction que `PeutEcrireMessageMesh`,
    mais le sortant garde la règle historique des canaux (tout compte connecté).

    Durcir le sortant de canal n'était pas l'objet du 14/11/2026 et casserait peut-être un usage
    du chat d'équipe qu'on n'a pas inventorié. L'entrant, lui, ne se discute pas : déposer « ce
    que la radio a entendu » est un geste de passerelle, sinon n'importe qui fabrique un faux
    message attribué à un intervenant de terrain."""

    message = PeutAgirPourCompagnon.message

    def has_permission(self, request, view):
        from .models import DirectionMessageMesh

        direction = (request.data.get("direction") if hasattr(request, "data") else None) or ""
        if direction == DirectionMessageMesh.ENTRANT:
            return PeutAgirPourCompagnon().has_permission(request, view)
        return bool(request.user and request.user.is_authenticated)


class EstComptePont(BasePermission):
    """Lecture des endpoints qui exposent un SECRET mesh en clair.

    Ces endpoints existent parce qu'un pont radio ne peut pas faire autrement : il lui faut le
    mot de passe MQTT du broker, la clé privée X25519 du companion et les PSK de canal pour
    parler le protocole (voir meshtastic-bridge/crypto.py). Mais jusqu'au 07/11/2026 ils se
    contentaient de `IsAuthenticated` : **n'importe quel compte citoyen inscrit pouvait lire ces
    secrets**, donc se faire passer pour une passerelle de l'institution et déchiffrer son
    trafic radio.

    Trois familles d'appelants légitimes, et pas une de plus :

    1. le compte de service d'un pont, marqué explicitement (`User.compte_service_pont`, posé
       par `manage.py marquer_compte_pont`) ;
    2. le compte de service d'un satellite APPROUVÉ — son pont local lit les mêmes endpoints ;
    3. un administrateur au sens du rôle **RÉEL**, pour le diagnostic. Pas le rôle effectif : un
       `demo_role=ADMIN` prêté le temps d'une démonstration ne doit pas donner les clés du
       réseau radio réel, même raisonnement que core/grafana.py:IsAdministrator.

    Le marquage est volontairement manuel et hors API : un compte qui peut lire tous les secrets
    radio ne doit pas pouvoir être fabriqué par une requête HTTP."""

    message = (
        "Cet endpoint expose des secrets radio : il est réservé aux comptes de service des "
        "ponts (manage.py marquer_compte_pont <email>), aux satellites approuvés et aux "
        "administrateurs."
    )

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if getattr(user, 'compte_service_pont', False):
            return True
        # Rôle RÉEL, pas le rôle effectif : voir la docstring.
        if user.type == UserRole.ADMINISTRATOR:
            return True
        # Import tardif : models importe permissions indirectement par ailleurs.
        from .models import Satellite, StatutEnrolementSatellite
        return Satellite.objects.filter(
            compte_service=user, statut_enrolement=StatutEnrolementSatellite.APPROUVE,
        ).exists()


def _peut_gerer_stock_point(request, point) -> bool:
    """Admin, responsable du point (champ `responsable` singulier — pas le M2M `responsables`,
    même limite que le contrôle d'origine), ou chef/membre de son équipe. Utilisé à la fois
    pour l'autorisation réelle (RegistrePresenceViewSet, ContributionMaterielViewSet,
    MaterielPointViewSet dans views.py) et pour le champ calculé `peut_gerer` exposé par
    PointOperationnelSerializer, afin que les boutons Secrétariat/Stock du frontend reflètent
    exactement les mêmes droits que ceux réellement appliqués par l'API."""
    user = request.user
    if administre(request, point):
        return True
    if point.responsable_id == user.id:
        return True
    if point.equipe:
        if point.equipe.leader_id == user.id:
            return True
        if point.equipe.members.filter(id=user.id).exists():
            return True
    # La cellule de crise de l'institution qui tient le centre (23/11/2026) : sans cela, elle ne
    # pouvait pas enregistrer une arrivée depuis le poste de pilotage.
    if get_effective_role(request) in INSTITUTIONAL_TYPES and getattr(user, "institution_id", None):
        from .pilotage_centres import institutions_du_point
        if user.institution_id in institutions_du_point(point):
            return True
    # Le prestataire à qui la collectivité a ouvert CE point (22/12/2026, core/acces_limite.py).
    from .acces_limite import tient_le_point
    return tient_le_point(request, point)


def mask_email(value):
    """Email factice mais stable (la même vraie adresse donne toujours le même masque), pour
    ne jamais exposer une vraie adresse pendant une démonstration en zone DEMO."""
    if not value:
        return value
    digest = hashlib.sha256(value.encode()).hexdigest()[:10]
    return f"{digest}@zone.demo"


def mask_phone(value):
    """Numéro factice mais stable, au format +33 x xx xx xx xx — même principe que mask_email."""
    if not value:
        return value
    digest = "".join(c for c in hashlib.sha256(value.encode()).hexdigest() if c.isdigit())
    digits = (digest + "0123456789")[:9]
    return f"+33 {digits[0]} {digits[1:3]} {digits[3:5]} {digits[5:7]} {digits[7:9]}"


# Prénoms neutres et courants : un pseudonyme doit rester lisible dans un tableau et dans une
# conversation pendant une démonstration. Le patronyme, lui, est toujours « Démo-XXXX » : on ne
# fabrique PAS un faux nom de famille crédible, qui pourrait être pris pour une vraie personne
# (voire coïncider avec l'une).
PRENOMS_DEMO = (
    "Alex", "Camille", "Charlie", "Claude", "Dominique", "Eden", "Gabriel", "Jules",
    "Lou", "Louise", "Maé", "Marie", "Max", "Morgan", "Noa", "Pascal",
    "Robin", "Sacha", "Sam", "Solal", "Swann", "Thomas", "Yaël", "Zoé",
)


def pseudonyme(user):
    """(prénom, patronyme) factices mais STABLES pour un utilisateur donné.

    Stable, parce qu'une démonstration doit rester cohérente : la même personne doit porter le
    même pseudonyme d'une page à l'autre et d'une session à l'autre, sinon on ne peut pas suivre
    un scénario (« c'est bien le même chef d'équipe que sur l'écran précédent ? »).

    Dérivé de l'identifiant, pas du nom : deux homonymes restent distincts, et le pseudonyme ne
    permet pas de remonter au nom réel."""
    graine = str(getattr(user, 'id', None) or getattr(user, 'username', '') or '')
    digest = hashlib.sha256(graine.encode()).hexdigest()
    prenom = PRENOMS_DEMO[int(digest[:4], 16) % len(PRENOMS_DEMO)]
    return prenom, f"Démo-{digest[4:8].upper()}"


def est_son_propre_compte(request, user):
    """Vrai si `user` est l'appelant — seul cas où ses données personnelles restent en clair en
    zone DEMO (voir nom_affichable)."""
    appelant = getattr(request, 'user', None) if request is not None else None
    return bool(
        appelant is not None and getattr(appelant, 'id', None)
        and appelant.id == getattr(user, 'id', None)
    )


def nom_affichable(user, request=None):
    """Nom lisible d'un utilisateur **pour l'affichage**, pseudonymisé en zone DEMO.

    Point de passage unique, ajouté le 07/11/2026. Il y avait jusque-là une soixantaine de
    `f"{u.first_name} {u.last_name}"` dispersés dans `serializers.py` et `views.py`, et **aucun**
    ne masquait quoi que ce soit : la zone de démonstration affichait donc les noms des vraies
    personnes de la production. `User` est en effet partagé entre les deux zones (un seul compte,
    un `demo_role`), contrairement à tout le contenu, qui est cloisonné par
    `EnvironmentScopedModel`. Les adresses et téléphones étaient déjà masqués (`mask_email`,
    `mask_phone`) — les noms, non.

    **Jamais pour le contenu d'un email.** Un message envoyé à une vraie personne doit porter son
    vrai nom : les `send_mail` de `views.py` lisent volontairement `first_name`/`last_name` en
    direct, et ne doivent pas passer par ici.

    **L'utilisateur voit toujours son propre nom en clair.** Se masquer à soi-même ne protège
    personne et rend la démonstration incompréhensible (« qui suis-je ? »).

    **Aucun repli sur l'email ou l'identifiant**, volontairement : la fonction remplace
    exactement `f"{u.first_name} {u.last_name}".strip()` et rend donc une chaîne VIDE pour un
    compte sans nom. Les appelants gardent ainsi leur propre repli (`or u.email`), inchangé en
    production — et en zone DEMO le pseudonyme est toujours non vide, donc ce repli ne s'applique
    jamais et aucune adresse ne fuit par ce chemin. Un repli interne aurait fait apparaître des
    emails là où le code renvoyait délibérément None."""
    if user is None:
        return None
    reel = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    if request is None or get_active_environment(request) != Environment.DEMO:
        return reel
    if est_son_propre_compte(request, user):
        return reel

    prenom, patronyme = pseudonyme(user)
    return f"{prenom} {patronyme}"


def strip_masked_fields_in_demo(request, validated_data, fields):
    """Retire `fields` de `validated_data` en zone DEMO — un formulaire d'édition affiche la
    version masquée (mask_email/mask_phone, voir to_representation des serializers concernés)
    et la renvoie telle quelle au save, même si un tout autre champ a changé : sans ce garde-
    fou, éditer une fiche en DEMO écrase silencieusement une vraie adresse email/téléphone par
    son masque affiché. Reproduit et corrigé en direct (comptes GRUISSAN/NICOLAS sur .114,
    voir UserSerializer.update) puis généralisé à Request/Offer/Information, qui suivent le
    même schéma de masquage."""
    if request is not None and get_active_environment(request) == Environment.DEMO:
        for field in fields:
            validated_data.pop(field, None)
    return validated_data


def user_can_view_photo(request, obj, *, author_field='author', teams_field=None, dossiers_field=None):
    """Détermine si l'utilisateur de `request` peut voir la photo d'un objet (Crisis/Offer/
    Request/Information/RecherchePersonne) : l'auteur, un acteur institutionnel (au sens du
    rôle effectif prod/démo), un membre d'une équipe affectée à l'objet, ou un participant
    d'un dossier lié à l'objet."""
    user = request.user
    if not user or not user.is_authenticated:
        return False

    if effective_role_or_none(request) in INSTITUTIONAL_TYPES:
        return True

    author = getattr(obj, author_field, None)
    if author and author == user:
        return True

    if teams_field and getattr(obj, teams_field).filter(
        Q(members=user) | Q(leader=user)
    ).exists():
        return True

    if dossiers_field and getattr(obj, dossiers_field).filter(
        participants__utilisateur=user
    ).exists():
        return True

    return False


class PeutAccederRadio(BasePermission):
    """Accès au domaine radio : un acteur institutionnel, ou un opérateur radio.

    Remplace `IsInstitutionalActor` sur les endpoints radio, et c'est un ÉLARGISSEMENT, pas un
    verrou : le propriétaire d'un nœud personnel n'a aucune raison d'être institutionnel pour
    lire l'état du réseau sur lequel son matériel émet, régler ce matériel et simuler une
    couverture. C'était jusqu'au 10/11/2026 la seule chose qui lui manquait.

    Le filtrage de ce que chacun VOIT reste celui des endpoints (zone, institution, secrets
    réservés aux ponts par EstComptePont). Cette permission ne dit que « cette personne a
    affaire au domaine radio »."""

    message = (
        "Le domaine radio est réservé aux acteurs institutionnels et aux opérateurs radio "
        "(voir /admin/radio pour demander le droit)."
    )

    def has_permission(self, request, view):
        from .acces_radio import a_acces_radio

        user = request.user
        if not (user and user.is_authenticated):
            return False
        if get_effective_role(request) in INSTITUTIONAL_TYPES:
            return True
        return a_acces_radio(user)


def est_bureau_association(user) -> bool:
    """Membre actif du bureau d'une association active (AASC, réserve communale).

    Décision de Sylvain du 16/12/2026 : pour gérer son association (membres, mobilisations), le
    bureau suffit, quel que soit le type de son compte. Un président inscrit en simple bénévole
    n'a pas à devenir « acteur institutionnel » de la plateforme pour cela. Le périmètre reste
    celui de SES associations (peut_instruire, querysets).
    """
    if not getattr(user, "is_authenticated", False):
        return False
    from .institution_attachment import filtre_associatif
    from .models import ContactInstitution
    return ContactInstitution.objects.filter(
        filtre_associatif(), utilisateur=user, actif=True, membre_bureau=True, institution__actif=True,
    ).exists()


def associations_du_bureau(user) -> list:
    """Identifiants des associations actives dont `user` est au bureau."""
    if not getattr(user, "is_authenticated", False):
        return []
    from .institution_attachment import filtre_associatif
    from .models import ContactInstitution
    return list(ContactInstitution.objects.filter(
        filtre_associatif(), utilisateur=user, actif=True, membre_bureau=True, institution__actif=True,
    ).values_list("institution_id", flat=True))


def bureau_seul(request) -> bool:
    """Un membre du bureau d'une association SANS rôle institutionnel (16/12/2026) : il gère
    ses associations, et rien d'autre. Chaque vue ouverte au bureau réduit alors son périmètre
    à `associations_du_bureau` -- jamais à toutes les institutions dont il est simple membre."""
    return (getattr(request.user, "is_authenticated", False)
            and get_effective_role(request) not in INSTITUTIONAL_TYPES
            and est_bureau_association(request.user))


def institution_du_bureau(request, demandee=None):
    """L'association pour laquelle un bureau sur compte simple agit : celle demandée si elle
    en est, sinon la sienne (`User.institution`) si elle en est, sinon la première."""
    from .models import Institution
    ids = associations_du_bureau(request.user)
    if demandee:
        choisie = next((i for i in ids if str(i) == str(demandee)), None)
    else:
        propre = getattr(request.user, "institution_id", None)
        choisie = propre if propre in ids else (ids[0] if ids else None)
    return Institution.objects.filter(pk=choisie).first() if choisie else None


class IsInstitutionalActorOrBureau(BasePermission):
    """Acteur institutionnel, ou membre du bureau d'une association (voir est_bureau_association).
    Chaque vue garde son propre cloisonnement par institution."""

    message = "Cette action est réservée aux acteurs institutionnels et au bureau d'une association."

    def has_permission(self, request, view):
        return IsInstitutionalActor().has_permission(request, view) or est_bureau_association(request.user)


class PeutAccederRadioOuPont(BasePermission):
    """Le domaine radio, ou le compte de service d'un pont ou d'un satellite."""

    message = PeutAccederRadio.message

    def has_permission(self, request, view):
        return PeutAccederRadio().has_permission(request, view) or EstComptePont().has_permission(request, view)
