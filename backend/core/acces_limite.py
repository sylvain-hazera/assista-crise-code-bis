"""L'accès institutionnel limité (Sylvain, 22/12/2026).

Une association non agréée, une entreprise, une ONG, un collectif s'inscrivent seuls : personne
ne vérifie qui ils sont. Ils gardent un compte d'institution (leur fiche, leurs membres, leurs
équipes, leur stock, proposer leur aide), mais ce qui touche aux crises des autres et aux
données des personnes leur est fermé tant que personne ne leur a ouvert.

Trois façons d'ouvrir, de la plus courante à la plus rare :

1. la commune ACCEPTE leur aide sur une crise (`ImplicationInstitution` validée) : demandes,
   dossiers et personnes de cette crise leur deviennent lisibles, dans les limites habituelles ;
2. le responsable d'une collectivité, ou l'administrateur, leur ouvre un POINT précis (centre
   d'accueil, stock, présences) dont ils sont le prestataire : `OuvertureAcces` avec `point` ;
3. l'administrateur leur ouvre un domaine entier (`OuvertureAcces` sans point).

`MATRICE` est la référence : c'est elle que montre la page « Accès limité », et elle que lisent
les contrôles. Un domaine absent de la matrice n'est pas limité."""
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Famille(models.TextChoices):
    PUBLIQUE = "PUBLIQUE", "Collectivités et services publics"
    AGREEE = "AGREEE", "Associations agréées de sécurité civile"
    RESERVE = "RESERVE", "Réserves communales"
    LIMITEE = "LIMITEE", "Associations non agréées, entreprises, autres structures"


class Domaine(models.TextChoices):
    SA_STRUCTURE = "SA_STRUCTURE", "Sa fiche, ses membres, ses équipes, son stock, proposer son aide"
    DECLARER_CRISE = "DECLARER_CRISE", "Déclarer une crise"
    DEMANDES = "DEMANDES", "Demandes d'aide et coordonnées des demandeurs"
    DOSSIERS = "DOSSIERS", "Dossiers de régulation"
    PERSONNES = "PERSONNES", "Personnes recherchées, déclarations « en sécurité », relogement"
    POINT = "POINT", "Tenir un point précis : centre d'accueil, stock, présences"
    PCS = "PCS", "Plan communal de sauvegarde et alertes aux habitants"
    REGISTRE = "REGISTRE", "Registre des personnes vulnérables"


class Niveau(models.TextChoices):
    OUI = "OUI", "Ouvert"
    ACCORD = "ACCORD", "Sur accord"
    NON = "NON", "Fermé"


#: Ce que la structure à accès limité peut faire. Les autres familles gardent leurs règles
#: habituelles (territoire, crise, convention) : la colonne « autres » de la page le rappelle.
LIMITES = {
    Domaine.SA_STRUCTURE: (Niveau.OUI, ""),
    Domaine.DECLARER_CRISE: (Niveau.ACCORD, "Ouvert par l'administrateur de la plateforme."),
    Domaine.DEMANDES: (Niveau.ACCORD, "Ouvert, crise par crise, quand la commune accepte son aide ; "
                                      "ou par l'administrateur."),
    Domaine.DOSSIERS: (Niveau.ACCORD, "Ouvert, crise par crise, quand la commune accepte son aide ; "
                                      "ou par l'administrateur."),
    Domaine.PERSONNES: (Niveau.ACCORD, "Ouvert, crise par crise, quand la commune accepte son aide ; "
                                       "ou par l'administrateur."),
    Domaine.POINT: (Niveau.ACCORD, "Ouvert point par point, par le responsable de la collectivité qui "
                                   "tient le point ou par l'administrateur : le prestataire d'un centre "
                                   "d'accueil en tient le stock et les présences, rien d'autre."),
    Domaine.PCS: (Niveau.NON, "Réservé à la collectivité."),
    Domaine.REGISTRE: (Niveau.NON, "Réservé à la mairie et à son CCAS ou CIAS, pour toutes les familles."),
}

#: Domaines que l'acceptation d'une aide par une commune suffit à ouvrir.
OUVERTS_PAR_UNE_IMPLICATION = {Domaine.DEMANDES, Domaine.DOSSIERS, Domaine.PERSONNES}

#: Types d'institution que l'on choisit soi-même à l'inscription, sans contrôle de personne.
TYPES_LIMITES = {"ASSOCIATION", "ENTREPRISE", "AUTRE", "AUTRES", "ONG", "COLLECTIF", "DFCI", "CCFF"}

MESSAGE = ("Cette fonction n'est pas ouverte aux structures à accès limité (association non agréée, "
           "entreprise, autre structure). Elle s'ouvre quand une commune accepte votre aide sur une "
           "crise, ou sur accord de la collectivité pour laquelle vous intervenez ou de "
           "l'administrateur de la plateforme.")


def _code(institution) -> str:
    return (getattr(getattr(institution, "type", None), "code", "") or "").strip().upper()


def famille_de(institution) -> str:
    """La famille d'une institution, au sens de la matrice."""
    from .creation_institution import est_association_agreee
    from .views import _institution_est_publique

    if institution is None:
        return Famille.LIMITEE
    if _institution_est_publique(institution) or _code(institution) in {"CCAS", "CIAS"}:
        return Famille.PUBLIQUE
    if est_association_agreee(institution):
        return Famille.AGREEE
    if _code(institution) == "RCSC":
        return Famille.RESERVE
    if _code(institution) in TYPES_LIMITES:
        return Famille.LIMITEE
    # Un type que seul l'administrateur a pu créer : pas d'inscription libre, pas de limite.
    return Famille.PUBLIQUE


def est_limitee(institution) -> bool:
    return institution is not None and famille_de(institution) == Famille.LIMITEE


def institutions_limitees_de(request) -> list:
    """Les institutions de l'appelant, si TOUTES sont à accès limité ; liste vide sinon (pas de
    rattachement, ou au moins une institution d'une autre famille : il agit alors pour elle)."""
    from .models import Institution
    from .role_crise import institutions_de

    memo = getattr(request, "_institutions_limitees_memo", None)
    if memo is not None:
        return memo
    ids = institutions_de(request)
    siennes = list(Institution.objects.filter(pk__in=ids).select_related("type", "institution_parente__type"))
    resultat = siennes if siennes and all(est_limitee(i) for i in siennes) else []
    try:
        request._institutions_limitees_memo = resultat
    except AttributeError:
        pass
    return resultat


def ouvertures_actives(institutions, domaine=None, environment="PROD"):
    from .models import OuvertureAcces

    qs = OuvertureAcces.objects.filter(institution__in=institutions, active=True, environment=environment).filter(
        Q(date_fin__isnull=True) | Q(date_fin__gte=timezone.localdate()))
    return qs.filter(domaine=domaine) if domaine else qs


def ferme_pour(request, domaine) -> bool:
    """Ce domaine est-il fermé à l'appelant parce que sa structure est à accès limité ?"""
    from .models import ImplicationInstitution, StatutImplication, UserRole
    from .permissions import INSTITUTIONAL_TYPES, _role_effectif_brut

    if not domaine or domaine not in LIMITES or LIMITES[domaine][0] == Niveau.OUI:
        return False
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return False
    try:
        role = _role_effectif_brut(request)
    except Exception:  # noqa: BLE001 — pas d'accès à la zone : le contrôle habituel le dira
        return False
    if role == UserRole.ADMINISTRATOR or role not in INSTITUTIONAL_TYPES:
        return False
    limitees = institutions_limitees_de(request)
    if not limitees:
        return False
    if LIMITES[domaine][0] == Niveau.NON:
        return True
    from .permissions import get_active_environment
    if ouvertures_actives(limitees, domaine, get_active_environment(request)).filter(point__isnull=True).exists():
        return False
    if domaine in OUVERTS_PAR_UNE_IMPLICATION and ImplicationInstitution.objects.filter(
            institution__in=limitees, actif=True, statut=StatutImplication.VALIDEE,
            crise__end_date__isnull=True).exists():
        return False
    return True


def tient_le_point(request, point) -> bool:
    """L'appelant est-il membre d'une structure à qui ce point a été ouvert ?"""
    from .role_crise import institutions_de

    from .permissions import get_active_environment

    ids = institutions_de(request)
    return bool(ids) and ouvertures_actives(ids, Domaine.POINT, get_active_environment(request)).filter(
        point=point).exists()


def domaines_fermes(request) -> list:
    return [d.value for d in Domaine if ferme_pour(request, d)]


def matrice() -> list:
    """La matrice, prête à afficher : une ligne par domaine."""
    return [{"domaine": d.value, "libelle": d.label, "niveau": LIMITES[d][0].value,
             "niveau_libelle": LIMITES[d][0].label, "comment": LIMITES[d][1]} for d in Domaine]


class AccesParDomaineMixin:
    """Vue d'un domaine de la matrice. Pour une structure à accès limité à qui le domaine n'est
    pas ouvert, la requête est traitée comme celle d'un compte simple : les actions
    institutionnelles sont refusées avec un message qui dit comment faire ouvrir, les autres
    (déposer une demande, voir les siennes) restent celles de tout un chacun.

    `domaine_acces` vaut pour toute la vue ; `domaines_par_action` le précise action par action
    (une action absente n'est alors pas limitée, si `domaine_acces` est vide)."""

    domaine_acces = None
    domaines_par_action = {}

    def initial(self, request, *args, **kwargs):
        domaine = self.domaines_par_action.get(getattr(self, "action", None), self.domaine_acces)
        if domaine and ferme_pour(request, domaine):
            for cible in (request, getattr(request, "_request", None)):
                if cible is not None:
                    cible._acces_ferme = domaine
                    cible._role_effectif_memo = None
        super().initial(request, *args, **kwargs)

    def permission_denied(self, request, message=None, code=None):
        if getattr(request, "_acces_ferme", None) and getattr(request.user, "is_authenticated", False):
            message = MESSAGE
        super().permission_denied(request, message=message, code=code)
