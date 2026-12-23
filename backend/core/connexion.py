"""Ouverture de session : le seul endroit qui délivre des jetons à une personne.

Parcours voulu par Sylvain (15/11/2026) pour un compte protégé par un second facteur :
**adresse, puis code, puis mot de passe**. Tant que le code n'a pas été donné, le serveur ne
regarde même pas le mot de passe : un mot de passe fuité seul ne permet ni d'entrer, ni de
savoir s'il est encore bon.

Ce module sert tous les chemins qui ouvraient une session : mot de passe (`/api/token/`), lien
magique, lien d'activation. Avant lui, chacun fabriquait ses jetons de son côté, et un second
facteur posé sur le seul mot de passe aurait été contourné par un simple lien reçu par e-mail.
"""
import hashlib
import hmac

from django.conf import settings
from django.core import signing
from rest_framework import status
from rest_framework.exceptions import APIException, AuthenticationFailed

from . import frein_connexion as frein
from . import second_facteur

SEL_ETAPE = "assista.connexion.code-verifie"
SEL_ENROLEMENT = "assista.connexion.enrolement"
VALIDITE_ETAPE_S = 5 * 60
VALIDITE_ENROLEMENT_S = 15 * 60

MESSAGE_REFUS = "Identifiants incorrects."
CODE_REQUIS = "CODE_REQUIS"
MOT_DE_PASSE_REQUIS = "MOT_DE_PASSE_REQUIS"
A_ACTIVER = "SECOND_FACTEUR_A_ACTIVER"


class SecondFacteurAActiver(APIException):
    """Le délai est passé : la personne a prouvé qui elle est, mais aucune session ne s'ouvre
    tant qu'elle n'a pas activé son second facteur. Elle reçoit de quoi le faire, et rien
    d'autre."""
    status_code = status.HTTP_403_FORBIDDEN
    default_code = A_ACTIVER

    def __init__(self, utilisateur):
        super().__init__({
            "code": A_ACTIVER,
            "detail": ("Votre compte doit être protégé par un code de sécurité. "
                       "Activez-le pour continuer."),
            "jeton_enrolement": signing.dumps({"u": str(utilisateur.pk)}, salt=SEL_ENROLEMENT),
        })


class CodeRequis(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = CODE_REQUIS

    def __init__(self, detail="Saisissez le code de votre application d'authentification."):
        super().__init__({"code": CODE_REQUIS, "detail": detail})


class MotDePasseRequis(APIException):
    """Lien reçu par e-mail sur un compte dont le code arrive AUSSI par e-mail : le lien et le
    code prouveraient deux fois la même chose. Le second facteur est alors le mot de passe."""
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = MOT_DE_PASSE_REQUIS

    def __init__(self, detail="Saisissez votre mot de passe pour continuer."):
        super().__init__({"code": MOT_DE_PASSE_REQUIS, "detail": detail})


class TropDEssais(APIException):
    """Le frein est serré : rien n'est examiné avant `attendre` secondes."""
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = "TROP_D_ESSAIS"

    def __init__(self, attendre: int):
        minutes = max(1, round(attendre / 60))
        delai = f"{attendre} secondes" if attendre < 90 else f"{minutes} minutes"
        super().__init__({
            "code": "TROP_D_ESSAIS",
            "detail": f"Trop d'essais. Réessayez dans {delai}.",
            "attendre": attendre,
        })


def trouver_utilisateur(email: str):
    """Le compte actif de cette adresse, ou None. Par l'index aveugle : l'e-mail est chiffré."""
    from .crypto_fields import blind_index
    from .models import User

    adresse = (email or "").strip()
    if not adresse:
        return None
    return User.objects.filter(email_bidx=blind_index(adresse), is_active=True).first()


def _compter_echec(etape: str) -> None:
    try:
        from .metrics import CONNEXIONS_ECHOUEES
        CONNEXIONS_ECHOUEES.labels(etape=etape).inc()
    except Exception:
        pass


def exiger_libre(cle_compteur: str) -> None:
    reste = frein.attente(cle_compteur)
    if reste:
        raise TropDEssais(reste)


# ── Étape 1 : l'adresse ──────────────────────────────────────────────────────────────────────

def etape_apres_adresse(email: str, request=None, appareil: str = "") -> str:
    """« code » ou « mot_de_passe » : ce que le site demande ensuite.

    Répondre « code » aux seuls comptes protégés dirait à n'importe qui lesquels le sont, donc
    lesquels ont du pouvoir. Une adresse sur huit qui ne correspond à rien reçoit la même
    réponse, toujours la même pour une adresse donnée : « code » ne prouve plus rien.

    Si le compte reçoit ses codes par e-mail, le code part ici. La réponse ne le dit pas : le
    site annonce dans tous les cas « celui de votre application, ou celui que vous venez de
    recevoir », pour ne pas apprendre à un inconnu comment un compte est protégé.

    Un compte protégé par une application ne reçoit rien ici : il demande son code par e-mail
    s'il en veut un (`renvoyer_code`), sinon chaque connexion lui vaudrait un message."""
    utilisateur = trouver_utilisateur(email)
    if utilisateur is not None:
        facteur = second_facteur.second_facteur_actif(utilisateur)
        if facteur is None:
            return "mot_de_passe"
        second_facteur.envoyer_code_par_mail(request, utilisateur, facteur, appareil)
        return "code"
    if not second_facteur.applicable():
        return "mot_de_passe"
    empreinte = hmac.new(settings.SECRET_KEY.encode(),
                         f"etape|{(email or '').strip().lower()}".encode(),
                         hashlib.sha256).digest()
    return "code" if empreinte[0] < 32 else "mot_de_passe"


def renvoyer_code(email: str, request=None, appareil: str = "") -> None:
    """« Recevoir un code par e-mail » : pour tout compte protégé, qu'il ait une application
    d'authentification ou non, au plus une fois par minute. Ne dit rien de ce qui s'est
    passé — même réponse pour toute adresse."""
    utilisateur = trouver_utilisateur(email)
    if utilisateur is not None:
        second_facteur.envoyer_code_par_mail(request, utilisateur, appareil=appareil,
                                             a_la_demande=True)


# ── Étape 2 : le code ────────────────────────────────────────────────────────────────────────

def verifier_code_de_connexion(email: str, code: str, appareil: str = "") -> str:
    """Rend un jeton d'étape (cinq minutes) si le code est bon. Sinon lève, avec la même
    réponse que l'adresse existe ou non."""
    utilisateur = trouver_utilisateur(email)
    compteur = frein.cle(frein.ETAPE_CODE, email, utilisateur, appareil)
    exiger_libre(compteur)
    if utilisateur is None or not second_facteur.verifier_code(utilisateur, code):
        _compter_echec(frein.ETAPE_CODE)
        reste = frein.echec(compteur)
        if reste:
            raise TropDEssais(reste)
        raise AuthenticationFailed("Code incorrect.")
    frein.reussite(compteur)
    # Le code est arrivé et a servi : le quota d'envois de cet appareil repart de zéro. Seuls
    # les envois que personne n'utilise (ceux qu'un inconnu déclenche) s'accumulent.
    frein.reussite(frein.cle(second_facteur.ETAPE_ENVOI, email, utilisateur, appareil))
    return signing.dumps({"u": str(utilisateur.pk)}, salt=SEL_ETAPE)


def _jeton_valide(jeton: str, utilisateur, sel: str, validite: int) -> bool:
    if not jeton:
        return False
    try:
        contenu = signing.loads(jeton, salt=sel, max_age=validite)
    except signing.BadSignature:
        return False
    return contenu.get("u") == str(utilisateur.pk)


def code_deja_verifie(jeton_etape: str, utilisateur) -> bool:
    return _jeton_valide(jeton_etape, utilisateur, SEL_ETAPE, VALIDITE_ETAPE_S)


def utilisateur_a_enroler(jeton_enrolement: str):
    """Le compte qu'autorise ce jeton d'activation, ou None."""
    from .models import User

    try:
        contenu = signing.loads(jeton_enrolement or "", salt=SEL_ENROLEMENT,
                                max_age=VALIDITE_ENROLEMENT_S)
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=contenu.get("u"), is_active=True).first()


# ── Étape 3 : le mot de passe ────────────────────────────────────────────────────────────────

def _service_sur_le_reseau_interne(utilisateur, request) -> bool:
    """Un compte de service (pont radio, compte machine, satellite) qui se connecte depuis une
    adresse privée (23/12/2026). Ces comptes n'envoient pas d'appareil : ils partageaient le
    compteur des inconnus, et quelques échecs d'un tiers bloquaient le pont radio. Leur compteur
    est alors à part ; depuis Internet, rien ne change. L'adresse vient du relais (X-Real-IP)."""
    import ipaddress

    from .audit import get_client_ip
    from .tracabilite import est_compte_systeme

    if utilisateur is None or request is None or not est_compte_systeme(utilisateur):
        return False
    try:
        return ipaddress.ip_address(str(get_client_ip(request) or "")).is_private
    except ValueError:
        return False


def avant_mot_de_passe(email: str, jeton_etape: str, appareil: str = "", request=None):
    """À appeler AVANT de regarder le mot de passe. Rend `(utilisateur ou None, clé du compteur)`.

    Lève si le compte est freiné, ou s'il est protégé par un code qui n'a pas été donné —
    avec le message d'un mot de passe faux, et sans que le mot de passe ait été examiné."""
    utilisateur = trouver_utilisateur(email)
    protege = utilisateur is not None and second_facteur.second_facteur_actif(utilisateur)
    if protege and code_deja_verifie(jeton_etape, utilisateur):
        # Qui a donné le bon code a son propre compteur : les essais sans code d'un inconnu ne
        # peuvent pas le ralentir, même s'il se connecte depuis un appareil neuf.
        compteur = frein.cle(frein.ETAPE_MOT_DE_PASSE, email, utilisateur, appareil,
                             voie="code-verifie")
        exiger_libre(compteur)
        return utilisateur, compteur
    voie = "service-interne" if _service_sur_le_reseau_interne(utilisateur, request) else ""
    compteur = frein.cle(frein.ETAPE_MOT_DE_PASSE, email, utilisateur, appareil, voie=voie)
    exiger_libre(compteur)
    if protege:
        echec_mot_de_passe(compteur)
    return utilisateur, compteur


def echec_mot_de_passe(compteur: str):
    """Compte l'échec et lève le refus (ou l'attente, si le frein vient de se serrer)."""
    _compter_echec(frein.ETAPE_MOT_DE_PASSE)
    reste = frein.echec(compteur)
    if reste:
        raise TropDEssais(reste)
    raise AuthenticationFailed(MESSAGE_REFUS)


# ── Délivrer la session ──────────────────────────────────────────────────────────────────────

def ouvrir_session(request, utilisateur, appareil: str = "", fiche_avec_requete: bool = True) -> dict:
    """Les jetons de session de `utilisateur`, qui vient de prouver qui il est.

    Lève `SecondFacteurAActiver` si le compte est à pouvoir, sans second facteur, et que ses
    quinze jours sont passés.

    `fiche_avec_requete=False` : la fiche du compte est rendue sans la requête, comme la
    connexion par mot de passe l'a toujours fait. Avec la requête, `UserSerializer` applique le
    masquage de la zone DEMO — et, la personne n'étant pas encore « connectée » au sens de la
    requête, il lui rendrait SON PROPRE nom sous pseudonyme si son navigateur était resté en
    zone de démonstration."""
    from django.contrib.auth.models import update_last_login
    from rest_framework_simplejwt.settings import api_settings as reglages_jwt
    from rest_framework_simplejwt.tokens import RefreshToken

    from .serializers import UserSerializer

    etat = second_facteur.etat(utilisateur)
    if etat["bloquant"]:
        raise SecondFacteurAActiver(utilisateur)

    agent = request.META.get("HTTP_USER_AGENT", "") if request is not None else ""
    appareil, nouveau = frein.retenir_appareil(utilisateur, appareil, agent)
    rafraichissement = RefreshToken.for_user(utilisateur)
    if reglages_jwt.UPDATE_LAST_LOGIN:
        update_last_login(None, utilisateur)
    contexte = {"pour_soi": True}
    if fiche_avec_requete:
        contexte["request"] = request
    return {
        "refresh": str(rafraichissement),
        "access": str(rafraichissement.access_token),
        "user": UserSerializer(utilisateur, context=contexte).data,
        "appareil": appareil,
        "appareil_nouveau": nouveau,
    }


def ouvrir_session_par_lien(request, utilisateur, code: str = "", appareil: str = "",
                            mot_de_passe: str = "") -> dict:
    """Session ouverte par un lien reçu par e-mail (lien magique, lien d'activation).

    Le lien prouve l'accès à la boîte aux lettres : c'est UN facteur. Si le compte est protégé,
    il en faut un second — sinon lire les e-mails de quelqu'un suffirait à entrer chez lui.
    Ce second facteur ne peut donc pas être un code reçu par e-mail : il arriverait dans la
    même boîte que le lien.

    - compte protégé par une application : le code de l'application ou un code de secours ;
      ou, pour qui n'a pas son téléphone, le **mot de passe** (15/11/2026) ;
    - compte protégé par un code envoyé par e-mail : le **mot de passe**."""
    from .models import SecondFacteur

    facteur = second_facteur.second_facteur_actif(utilisateur)
    if facteur is None:
        return ouvrir_session(request, utilisateur, appareil)

    par_mail = facteur.mode == SecondFacteur.MODE_EMAIL
    if par_mail and not mot_de_passe:
        raise MotDePasseRequis()
    if not par_mail and not code and not mot_de_passe:
        raise CodeRequis()

    if par_mail or not code:
        compteur = frein.cle(frein.ETAPE_MOT_DE_PASSE, utilisateur.email, utilisateur, appareil,
                             voie="lien")
        exiger_libre(compteur)
        if not utilisateur.check_password(mot_de_passe):
            _compter_echec(frein.ETAPE_MOT_DE_PASSE)
            reste = frein.echec(compteur)
            if reste:
                raise TropDEssais(reste)
            raise MotDePasseRequis("Mot de passe incorrect.")
        frein.reussite(compteur)
    else:
        compteur = frein.cle(frein.ETAPE_CODE, utilisateur.email, utilisateur, appareil)
        exiger_libre(compteur)
        if not second_facteur.verifier_code(utilisateur, code, accepter_mail=False):
            _compter_echec(frein.ETAPE_CODE)
            reste = frein.echec(compteur)
            if reste:
                raise TropDEssais(reste)
            raise CodeRequis("Code incorrect.")
        frein.reussite(compteur)
    return ouvrir_session(request, utilisateur, appareil)


def session_encore_permise(utilisateur) -> bool:
    """Au renouvellement d'une session : faux si le compte aurait dû activer son second facteur
    et ne l'a pas fait. La session s'arrête alors à l'expiration de son jeton d'accès."""
    return not second_facteur.etat(utilisateur)["bloquant"]
