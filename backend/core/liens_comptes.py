# Liens magiques, refus de mot de passe, courriels de création de compte, acceptation de convention.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.exceptions import ValidationError
from .metrics import EMAILS_FAILED
from django.conf import settings
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from urllib.parse import quote
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
import datetime
import hashlib
from .audit import audit_log, send_mail_logged
from .permissions import est_administrateur_reel, get_active_environment
from .views_socle import logger
from .models import Environment, UserRole, Institution, ContactInstitution, User
from .branding import (
    resolve_institution_branding,
    branding_for_institution,
    send_branded_mail,
    send_modele_mail,
)


MAGIC_LINK_SALT = "assista-crise-magic-link"
#: Liens envoyés avant le 22/12/2026, sans usage : acceptés pour se connecter ou activer, jamais
#: pour changer un mot de passe. Ils s'éteignent d'eux-mêmes en sept jours.
MAGIC_LINK_SIGNER = TimestampSigner(salt=MAGIC_LINK_SALT)


#: Marque d'un compte refusé : « ! » en fait un mot de passe inutilisable pour Django.
MOT_DE_PASSE_REFUSE = "!REFUSE"


def marquer_refus(user):
    """Le lien d'activation d'un compte refusé (ou désactivé avant d'avoir servi) ne l'ouvre plus.
    L'ancienne empreinte reste derrière la marque : un refus se corrige."""
    if not (user.password or "").startswith(MOT_DE_PASSE_REFUSE):
        user.password = f"{MOT_DE_PASSE_REFUSE}{user.password}"[:128]


def _candidat_de_mon_territoire(validateur, candidat) -> bool:
    """Le candidat a-t-il déclaré une commune que couvre une institution du validateur ? Le code
    postal du profil, que chacun choisit, ne sert plus que pour les anciens comptes sans commune,
    et seulement à un validateur réellement rattaché (22/12/2026)."""
    from .habitations import _institution_couvre_commune

    miennes = list(Institution.objects.filter(
        contacts__utilisateur=validateur, contacts__actif=True).distinct())
    code = (candidat.pending_commune_code or "").strip()
    if code:
        return any(_institution_couvre_commune(i, code) for i in miennes)
    return bool(miennes) and bool((validateur.postal_code or "").strip()) \
        and (candidat.postal_code or "").strip() == validateur.postal_code.strip()


def _refus_d_instruire(request, candidat):
    """Pourquoi l'appelant ne peut ni valider ni refuser ce compte ; None s'il le peut.

    22/12/2026. Le contrôle tenait au rôle effectif et au code postal du profil : une autorité
    locale (ou un rôle de démonstration) coupait le compte d'un administrateur, ou activait sans
    son lien un compte « mairie » qu'elle venait d'inscrire. Désormais : l'administrateur réel
    instruit tout ; une collectivité ou le bureau d'une association n'instruit que des comptes
    « secours » EN ATTENTE, de sa commune ou candidats à son association."""
    from .notifications_admin import filtre_comptes_en_attente

    if est_administrateur_reel(request):
        return None
    validateur = request.user
    if validateur.type != UserRole.LOCAL_AUTHORITY:
        return "Permissions insuffisantes"
    if candidat.type != UserRole.ORGANIZED_RESCUE \
            or not User.objects.filter(filtre_comptes_en_attente(), pk=candidat.pk).exists():
        return "Seul un administrateur de la plateforme valide ou refuse ce compte."
    if _est_bureau_de_laasc_demandee(validateur, candidat) or _candidat_de_mon_territoire(validateur, candidat):
        return None
    return ("Vous ne pouvez instruire que les comptes de votre territoire, ou les candidatures à "
            "une association dont vous êtes au bureau.")


def _adresse_reconnue_pour(user, nom, commune_code):
    """L'adresse du compte est-elle celle d'une institution : par son domaine, ou parce que c'est
    l'adresse que l'institution publie à l'annuaire de l'administration ?

    Le second cas est celui des petites communes restées chez Orange, Wanadoo ou un autre
    fournisseur grand public (Sylvain, 22/12/2026) : là, seule l'adresse ENTIÈRE compte, jamais
    le domaine, et elle doit être celle de l'institution nommée, dans la commune indiquée."""
    from .auth_validation import InstitutionEmailValidator

    adresse = (user.email or "").strip().lower()
    if InstitutionEmailValidator.validate_email_domain(adresse)[0]:
        return True
    if "@" not in adresse or not nom:
        return False
    try:
        return bool(InstitutionEmailValidator._match_annuaire_domain(
            adresse.split("@", 1)[1], nom, "", commune_code or "", email=adresse).get("matched"))
    except Exception:
        # Annuaire injoignable : on ne reconnaît pas l'adresse, la personne nous écrit.
        logger.warning("Annuaire de l'administration injoignable pour reconnaître une adresse", exc_info=True)
        return False


#: Pas un refus définitif : devient une demande de rattachement (core/rattachements_mairie.py).
MAIRIE_DEJA_INSCRITE = "Cette mairie existe déjà : votre rattachement doit être validé."


def _refus_de_creer_son_institution(user, type_cible, commune_code="", nom=""):
    """Pourquoi ce compte ne peut pas se créer une institution de ce type en finissant son
    inscription ; None s'il le peut (22/12/2026).

    La route acceptait tout : un inscrit à l'adresse quelconque se créait une préfecture. Le
    type est celui déclaré à l'inscription ; un type du référentiel (mairie, préfecture, SDIS…)
    exige en plus une adresse d'institution, comme à l'inscription ; le statut d'association
    agréée et la réserve communale ont leurs propres chemins, avec un contrôle humain."""
    from .auth_validation import InstitutionEmailValidator
    from .creation_institution import CODE_AASC, TYPES_RESERVES_AU_REFERENTIEL

    code = (getattr(type_cible, "code", "") or "").strip().upper()
    declare = (user.pending_institution_type or "").strip().upper()
    if code in (CODE_AASC, "RCSC"):
        return ("Le statut d'association agréée de sécurité civile est attribué par l'administrateur "
                "après contrôle de l'agrément, et une réserve communale est créée par sa mairie. "
                "Écrivez-nous pour faire créer votre structure.")
    if code in TYPES_RESERVES_AU_REFERENTIEL:
        if code != declare or not _adresse_reconnue_pour(user, nom, commune_code):
            return ("Ce type d'institution fait partie du référentiel national : il ne se crée ici "
                    "qu'avec l'adresse de l'institution (son domaine, ou l'adresse qu'elle publie "
                    "à l'annuaire de l'administration) et le type déclaré à l'inscription. "
                    "Écrivez-nous pour faire ajouter l'institution manquante.")
        # La commune est celle de l'inscription : une adresse « mairie-quelque-chose », dont le
        # domaine s'achète, créait la mairie de n'importe quelle autre commune (31/12/2026).
        prevue = (user.pending_commune_code or "").strip()
        if code == "MAIRIE" and not commune_code:
            return "Indiquez la commune de la mairie."
        if code == "MAIRIE" and prevue and prevue != commune_code:
            return ("La commune ne correspond pas à celle indiquée à votre inscription. "
                    "Écrivez-nous si elle doit être corrigée.")
        # Jamais de seconde mairie pour une commune : elle lirait ce que la première tient.
        if code == "MAIRIE" and commune_code and Institution.objects.filter(
                type__code__iexact="mairie", commune_code=commune_code).exclude(environment="DEMO").exists():
            return MAIRIE_DEJA_INSCRITE
    return None


def lever_le_refus(user) -> bool:
    """Rend son mot de passe à un compte approuvé, réactivé ou réinvité. Vrai s'il était marqué."""
    if not (user.password or "").startswith(MOT_DE_PASSE_REFUSE):
        return False
    user.password = user.password[len(MOT_DE_PASSE_REFUSE):]
    return True


def _signataire_lien(user, action):
    """Un lien ne sert qu'à ce pour quoi il a été envoyé (22/12/2026) : un lien de suivi de dossier
    permettait de changer le mot de passe. Celui de réinitialisation dépend en plus du mot de
    passe actuel : il ne sert donc qu'une fois."""
    sel = f"{MAGIC_LINK_SALT}:{action}"
    if action == "reset-password":
        sel += ":" + hashlib.sha256((user.password or "").encode()).hexdigest()
    else:
        # Connexion et activation ne servent qu'une fois, elles aussi (23/12/2026) : la dernière
        # connexion entre dans la signature, et toute connexion (par ce lien ou autrement)
        # éteint les liens déjà envoyés. Un changement de mot de passe aussi.
        sel += ":" + (user.last_login.isoformat() if user.last_login else "")
        sel += ":" + hashlib.sha256((user.password or "").encode()).hexdigest()[:16]
    return TimestampSigner(salt=sel)


#: Durée de vie d'un lien (23/12/2026) : un jour pour se connecter, sept pour activer un compte
#: (une invitation attend parfois le retour de congés).
DUREE_LIEN_SECONDES = {"magic-login": 60 * 60 * 24, "activate-account": 60 * 60 * 24 * 7,
                       "reset-password": 60 * 60 * 24 * 7}
#: Les liens sans usage d'avant le 22/12/2026 ne valent plus à partir de cette date.
FIN_ANCIEN_SIGNATAIRE = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)


FRONTEND_MAGIC_LINK_PATHS = {
    "activate-account": "activate-account",
    "magic-login": "connexion-magique",
    "reset-password": "reinitialiser-mot-de-passe",
}


def _lien_destine_a_un_autre(request, user, action, destinataire):
    """Un lien porteur ne part qu'au titulaire du compte (21/12/2026). Deux cas l'envoyaient à
    quelqu'un d'autre : une demande saisie par un agent pour un appelant (le compte est celui de
    l'agent, l'adresse celle de l'appelant), et la zone DEMO, où le courriel est redirigé vers
    celui qui agit (voir send_mail_env_aware)."""
    if destinataire is not None and (destinataire or '').strip().lower() != (user.email or '').strip().lower():
        return True
    appelant = getattr(request, 'user', None)
    return bool(action != "activate-account" and appelant is not None and appelant.is_authenticated
                and appelant.pk != user.pk and hasattr(request, 'META')
                and get_active_environment(request) == Environment.DEMO)


def build_magic_link(request, user, action: str, next_url: str = None, destinataire: str = None) -> str:
    """Lien porteur d'identité : qui l'a peut agir comme `user`, une seule fois,
    pendant la durée de `DUREE_LIEN_SECONDES`.

    **Chaque lien produit est déclaré sur la requête** (`_liens_magiques`) depuis le
    11/11/2026. C'est ce qui permet à la fenêtre de relecture de masquer les liens par VALEUR et
    non par motif : un lien est masqué parce qu'on sait l'avoir créé, pas parce qu'il ressemble
    à une URL de lien magique. Reconnaître par motif laisserait passer la première forme
    d'URL à laquelle on n'aurait pas pensé — et un lien manqué, c'est un compte pris en main par
    quelqu'un d'autre (voir core/brouillons_envoi.py).

    Même motif que `audit_log`, qui dépose déjà sa ligne sur la requête."""
    if _lien_destine_a_un_autre(request, user, action, destinataire):
        # Lien ordinaire vers la page : il faudra se connecter.
        return f"{settings.SERVER_URL.rstrip('/')}{next_url or '/login'}"

    uidb64 = urlsafe_base64_encode(force_bytes(str(user.pk)))
    token = _signataire_lien(user, action).sign(uidb64)

    frontend_path = FRONTEND_MAGIC_LINK_PATHS.get(action)
    if frontend_path:
        # Doit pointer vers une page du frontend (qui appelle ensuite l'API elle-même côté
        # client), jamais directement sur l'API : sinon le clic affiche du JSON brut.
        frontend_url = settings.SERVER_URL.rstrip('/')
        url = f"{frontend_url}/{frontend_path}/{uidb64}/{token}"
        if next_url:
            url += f"?next={quote(next_url, safe='')}"
        return _declarer_lien_magique(request, url)

    base_url = settings.SERVER_URL.rstrip('/')
    return _declarer_lien_magique(request, f"{base_url}/api/{action}/{uidb64}/{token}/")


def _declarer_lien_magique(request, url):
    """Mémorise le lien sur la requête et le renvoie tel quel.

    Jamais bloquant : si la requête n'accepte pas l'attribut (objet factice dans un test, appel
    sans requête), on rend le lien quand même. Un lien non déclaré n'est pas masqué dans un
    brouillon — c'est pourquoi un test vérifie que TOUS les chemins de `build_magic_link`
    passent par ici, plutôt que de compter sur la relecture du code."""
    try:
        if request is not None:
            liens = getattr(request, '_liens_magiques', None)
            if liens is None:
                liens = []
                request._liens_magiques = liens
            if url not in liens:
                liens.append(url)
    except Exception:
        logger.debug("Lien magique non déclaré sur la requête (masquage indisponible).")
    return url


def mot_de_passe_refuse(mot_de_passe, utilisateur):
    """Le motif de refus d'un nouveau mot de passe, ou None s'il convient.

    Les règles de Django (longueur, mot de passe courant, trop proche du nom) s'appliquent à
    tous les chemins. Avant le 15/11/2026, la réinitialisation par e-mail ne vérifiait que
    « huit caractères » et le changement depuis le profil ne vérifiait rien : « 12345678 »
    passait. Un compte à pouvoir doit en outre atteindre douze caractères."""
    from django.contrib.auth.password_validation import validate_password
    from . import second_facteur

    if not mot_de_passe:
        return "Le mot de passe est requis."
    try:
        validate_password(mot_de_passe, user=utilisateur)
    except DjangoValidationError as erreur:
        return " ".join(erreur.messages)
    if second_facteur.est_a_pouvoir(utilisateur) and len(mot_de_passe) < 12:
        return ("Ce compte a des responsabilités : son mot de passe doit contenir au moins "
                "12 caractères.")
    return None


def get_user_from_magic_link(uidb64: str, token: str, action: str):
    """Le compte du lien, ou None : lien faux, expiré, prévu pour autre chose, ou compte
    désactivé depuis (un lien récent le réactivait)."""
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (ValueError, TypeError, DjangoValidationError, User.DoesNotExist):
        return None
    signataires = [_signataire_lien(user, action)]
    if action != "reset-password" and timezone.now() < FIN_ANCIEN_SIGNATAIRE:
        signataires.append(MAGIC_LINK_SIGNER)
    for signataire in signataires:
        try:
            if signataire.unsign(token, max_age=DUREE_LIEN_SECONDES.get(action, 60 * 60 * 24)) == uidb64:
                break
        except (BadSignature, SignatureExpired):
            continue
    else:
        return None
    if not user.is_active and (user.enabled or (user.password or "").startswith(MOT_DE_PASSE_REFUSE)):
        return None
    return user


def _contexte_de_formation(request, nom_plateforme):
    """Phrase d'en-tête d'un courriel réel parti de la zone de formation (23/12/2026) : le
    destinataire doit savoir qui lui écrit et que c'est dans le cadre d'une formation. Vide hors
    formation."""
    try:
        en_formation = get_active_environment(request) == Environment.DEMO
    except ValidationError:
        en_formation = False
    if not en_formation:
        return ""
    auteur = getattr(request, "user", None)
    # nom-reel-assume: l'invité doit savoir qui lui écrit ; l'auteur signe son propre envoi.
    nom = " ".join(p for p in (getattr(auteur, "first_name", ""), getattr(auteur, "last_name", "")) if p).strip()
    institution = getattr(getattr(auteur, "institution", None), "nom", "") or ""
    qui = " – ".join(p for p in (nom, institution) if p) or "Un utilisateur"
    return (
        f"Ce message vous est envoyé par {qui}, dans le cadre de sa formation à "
        f"{nom_plateforme}. Le compte dont il est question est bien réel.\n\n"
    )


def adresse_de_connexion() -> str:
    """La page de connexion ordinaire : l'adresse à garder, contrairement à un lien personnel,
    qui ne sert qu'une fois."""
    return f"{settings.SERVER_URL.rstrip('/')}/login"


#: Ce que valent vraiment le lien d'activation et la suite (31/12/2026) : les courriels
#: promettaient un lien de reconnexion permanent, valable sept jours, qui s'éteignait à la
#: première connexion.
VALIDITE_ACTIVATION = (f"Ce lien est valable {DUREE_LIEN_SECONDES['activate-account'] // 86400} jours "
                       "et ne sert qu'une fois.")


def send_institution_account_email(request, user):
    activation_link = build_magic_link(request, user, "activate-account")

    # Résolu depuis le Host de la requête d'inscription (voir core/branding.py) -- PAS depuis
    # user.institution, qui n'est pas encore rattachée à ce stade (voir institution_attachment.py :
    # le rattachement n'a lieu qu'après confirmation de l'email). Un compte créé depuis
    # cj.assista-crise.fr reçoit donc un email signé Réserve Résilience même si son
    # institution réelle n'est pas encore connue.
    institution_branding = resolve_institution_branding(request)
    branding = branding_for_institution(institution_branding)

    message = (
        "Bonjour,\n\n"
        f"{_contexte_de_formation(request, branding.nom_affichage)}"
        f"Votre compte institutionnel sur {branding.nom_affichage} a été créé.\n\n"
        "Il est encore inactif : cliquez sur le lien ci-dessous pour confirmer que vous êtes bien "
        "le propriétaire de cette adresse email et activer votre compte.\n\n"
        f"- Activation du compte : {activation_link}\n\n"
        f"{VALIDITE_ACTIVATION}\n\n"
        f"Ensuite, connectez-vous avec votre adresse email et votre mot de passe : {adresse_de_connexion()}\n\n"
        "{signature}"
    )

    send_branded_mail(
        request, institution_branding,
        subject=f"Votre accès institutionnel {branding.nom_affichage}",
        message=message,
        recipient_list=[user.email],
        fail_silently=False,
    )


def send_benevole_account_email(request, user, institution):
    """Lien d'activation d'un bénévole importé depuis la liste des membres d'une association.

    Distinct de `send_institution_account_email` pour deux raisons, et pas par goût de la
    nuance :

    1. **le texte.** Celui des comptes institutionnels annonce un « compte institutionnel » et
       un « rattachement à votre institution » ; un bénévole des Casques Jaunes n'y reconnaît
       rien de sa situation.
    2. **la destination.** Il ne reste rien à faire après l'activation d'un compte
       institutionnel ; ici il reste l'essentiel — relire la fiche que l'import a remplie à sa
       place, et déposer ses justificatifs. Le lien porte donc `next` vers cette page, sinon
       la personne atterrit sur l'accueil et ne saura jamais qu'une fiche l'attendait.

    La marque vient de **l'institution d'accueil** et non du Host de la requête : l'import est
    lancé par un membre du bureau, depuis le domaine d'administration éventuellement, et c'est
    bien l'association qui écrit à ses membres.
    """
    activation_link = build_magic_link(request, user, "activate-account",
                                       next_url="/ma-fiche-benevole")

    send_modele_mail(
        request, institution, "BENEVOLE_ACTIVATION",
        {
            # nom-reel-assume: le prénom du destinataire, dans un message qui lui est adressé.
            "PRENOM": user.first_name or "",
            "LIEN_ACTIVATION": activation_link,
            "LIEN_CONNEXION": adresse_de_connexion(),
        },
        recipient_list=[user.email],
        fail_silently=False,
    )


def envoyer_email_creation_compte(request, user):
    """Email de cycle de vie envoyé juste après la création d'un compte, selon son type.

    Centralisé ici depuis le 25/10/2026 : il existait DEUX chemins d'inscription divergents —
    `RegisterView` (/api/register/, celui réellement appelé par le formulaire public) et
    `UserViewSet.register` (/api/users/register/, jamais appelé). Seul le second envoyait les
    emails. Résultat : tout compte créé depuis le site était créé muet, sans lien d'activation
    et sans que rien ne le signale. Les deux passent désormais par cette fonction, pour qu'ils
    ne puissent plus diverger.

    - Autorité locale : lien d'activation, l'adresse fait foi (pas de validation humaine).
    - Secours organisés / administrateur : compte en attente de validation par un administrateur,
      donc pas de lien d'activation à envoyer.
    - Autres (bénévole, citoyen) : compte actif immédiatement, aucun email de cycle de vie.

    Jamais bloquant pour la création du compte : un échec est journalisé et tracé en main
    courante, pour qu'un administrateur puisse renvoyer l'email (voir
    UserViewSet.renvoyer_activation). Renvoie True si un email est effectivement parti."""
    if getattr(user, 'type', None) == UserRole.LOCAL_AUTHORITY:
        try:
            send_institution_account_email(request, user)
            return True
        except Exception as e:
            logger.exception(
                "Échec de l'envoi de l'email d'activation institutionnelle (user_id=%s, %s)",
                user.id, user.email,
            )
            EMAILS_FAILED.labels(kind="activation").inc()
            audit_log(
                request=request, action_code="ENVOI_EMAIL", objet_type="Email", objet_id=user.id,
                commentaire=f'Envoi du lien d\'activation à {user.email} : échec ({e})',
                succes=False,
            )
            return False

    if not user.enabled:
        try:
            # MARQUE BLANCHE (corrigé le 11/11/2026) : ce message signait « L'équipe
            # Assista-Crise » en dur et partait par send_mail_logged, donc hors de tout
            # branding. Quelqu'un qui s'inscrivait comme secours sur cj.assista-crise.fr
            # recevait un accusé Assista-Crise — et c'est le PREMIER message qu'il voit.
            # Résolu depuis le Host de l'inscription, comme send_institution_account_email et
            # l'accusé citoyen juste en dessous, et pas depuis user.institution qui n'est pas
            # encore rattachée à ce stade.
            institution_branding = resolve_institution_branding(request)
            send_modele_mail(
                request, institution_branding, "COMPTE_EN_ATTENTE_VALIDATION",
                {
                # nom-reel-assume: le message est adressé au TITULAIRE du compte. Un
                # pseudonyme lui enverrait un courrier au nom de quelqu'un d'autre.
                    "PRENOM": user.first_name,
                    "NOM": user.last_name,
                    "TYPE_COMPTE": user.get_type_display(),
                },
                recipient_list=[user.email],
                fail_silently=False,
            )
            return True
        except Exception:
            logger.exception("Échec de l'email de compte en attente (user_id=%s)", user.pk)
            EMAILS_FAILED.labels(kind="registration_pending").inc()
            return False

    # Bénévole / citoyen : compte actif immédiatement, donc aucun lien d'activation à envoyer
    # — mais un accusé de création, oui. Ajouté le 28/10/2026 : jusque-là ce chemin ne
    # produisait RIEN, et quelqu'un qui s'inscrivait n'avait aucune trace écrite de l'avoir
    # fait. En crise, c'est l'email qu'on retrouve dans sa boîte trois jours plus tard quand on
    # ne se souvient plus de l'adresse utilisée.
    #
    # Marque blanche : résolu depuis le Host de l'inscription (voir send_institution_account_
    # email pour la même précaution) et PAS depuis user.institution, qui n'existe pas ici.
    # Quelqu'un qui s'inscrit sur cj.assista-crise.fr doit recevoir un message signé Réserve
    # Résilience, pas Assista-Crise.
    institution_branding = resolve_institution_branding(request)
    branding = branding_for_institution(institution_branding)

    # La candidature à la réserve est annoncée DANS ce même email plutôt que dans un second :
    # du point de vue de la personne, s'inscrire et demander à rejoindre sont un seul geste, et
    # deux messages pour un geste donnent l'impression d'une erreur.
    mention_reserve = ""
    if getattr(user, 'souhaite_rejoindre_reserve', False) and user.reserve_institution_id:
        nom_reserve = (
            user.reserve_institution.nom_affichage or user.reserve_institution.nom
        )
        mention_reserve = (
            f"\n\nVous avez demandé à rejoindre la réserve « {nom_reserve} ». "
            "Votre demande a été transmise à son responsable, qui reviendra vers vous. "
            "Vous n'avez rien d'autre à faire pour l'instant.\n"
        )

    try:
        send_branded_mail(
            request, institution_branding,
            subject=f"Votre compte {branding.nom_affichage} est créé",
            message=(
                f"Bonjour{(' ' + user.first_name) if user.first_name else ''},\n\n"
                f"Votre compte sur {branding.nom_affichage} a bien été créé et il est "
                "immédiatement utilisable : aucune validation n'est nécessaire.\n\n"
                "Pour vous connecter, avec votre adresse email et votre mot de passe : "
                f"{adresse_de_connexion()}"
                f"{mention_reserve}\n"
                "Si vous n'êtes pas à l'origine de cette inscription, ignorez ce message : "
                "sans action de votre part, ce compte restera inutilisé.\n\n"
                "{signature}"
            ),
            recipient_list=[user.email],
            fail_silently=False,
        )
        return True
    except Exception:
        # Jamais bloquant : le compte est créé et utilisable, l'email n'est qu'un accusé.
        logger.exception("Échec de l'email de bienvenue (user_id=%s)", user.pk)
        EMAILS_FAILED.labels(kind="bienvenue").inc()
        return False


def _traiter_acceptation_convention(request, institution, user):
    """Appelée APRÈS avoir résolu/créé l'institution mais AVANT le rattachement effectif de
    l'utilisateur (attach_user_with_role) — voir UserViewSet.confirmer_institution/
    creer_mon_institution (ce dernier dans un bloc transaction.atomic() : lève une
    ValidationError plutôt que de renvoyer une Response, pour que Django annule aussi la
    création de l'institution qui vient d'avoir lieu si la convention est refusée — jamais
    d'institution "orpheline" créée sans qu'aucune convention n'ait été acceptée pour elle)."""
    from .convention_sous_traitance import institution_necessite_convention

    if not institution_necessite_convention(institution):
        return
    if request.data.get('convention_acceptee') is not True:
        raise ValidationError({
            "convention_acceptee": "Vous devez accepter la convention de sous-traitance (RGPD, "
                                    "article 28) pour activer un compte mairie/EPCI/service de "
                                    "secours — voir /convention-sous-traitance.",
        })

    _enregistrer_acceptation_convention(request, institution, user)
    return None


def _enregistrer_acceptation_convention(request, institution, user):
    """Pose la version acceptée, journalise et envoie le texte signé par courriel. Commun à
    l'activation et au renouvellement d'une convention acceptée dans une version antérieure."""
    from .convention_sous_traitance import CONVENTION_VERSION, construire_texte_convention

    maintenant = timezone.now()
    institution.convention_sous_traitance_acceptee_le = maintenant
    institution.convention_sous_traitance_acceptee_par = user
    institution.convention_sous_traitance_version = CONVENTION_VERSION
    institution.save(update_fields=[
        'convention_sous_traitance_acceptee_le', 'convention_sous_traitance_acceptee_par',
        'convention_sous_traitance_version',
    ])
    audit_log(
        request=request, action_code="MODIFICATION", objet_type="Institution", objet_id=institution.id,
        commentaire=f"Convention de sous-traitance RGPD (v{CONVENTION_VERSION}) acceptée par "
                    f"{user.email} au nom de {institution.nom}.",
    )

    # Une commune qui signe : ses données publiques sont rapatriées dans la foulée (annuaire de
    # crise, risques, sites sensibles, simulations), au plus une fois par mois.
    from .amorcage_commune import lancer as lancer_amorcage_commune
    try:
        lancer_amorcage_commune(institution, par=user, declenchement="CONVENTION", forcer=False)
    except Exception:  # noqa: BLE001 -- jamais bloquant pour la signature
        logger.exception("Amorçage de la commune non programmé (institution %s)", institution.pk)

    texte = construire_texte_convention(institution, user, maintenant, settings.SERVER_URL)
    send_mail_logged(
        request,
        subject=f"Convention de sous-traitance RGPD — {institution.nom}",
        message=texte,
        from_email=None,
        recipient_list=[user.email],
        fail_silently=False,
    )


def send_crisis_regulateur_invite_email(request, user, crisis, institution):
    activation_link = build_magic_link(request, user, "activate-account")
    branding = branding_for_institution(institution)

    message = (
        "Bonjour,\n\n"
        f"Vous avez été désigné(e) responsable/régulateur par {institution.nom} "
        f"pour la crise « {crisis.name} » sur {branding.nom_affichage}.\n\n"
        "Votre compte est encore inactif : cliquez sur le lien ci-dessous pour confirmer que "
        "vous êtes bien le propriétaire de cette adresse email et l'activer.\n\n"
        f"- Activation du compte : {activation_link}\n\n"
        f"{VALIDITE_ACTIVATION}\n\n"
        f"Ensuite, connectez-vous ici : {adresse_de_connexion()}\n"
        "Si vous n'avez pas encore de mot de passe, choisissez-en un par « Mot de passe oublié ».\n\n"
        "{signature}"
    )

    send_branded_mail(
        request, institution,
        subject=f"Vous avez été désigné responsable d'une crise sur {branding.nom_affichage}",
        message=message,
        recipient_list=[user.email],
        fail_silently=False,
    )


def _vue_equipe_link(request, team, membre, destinataire=None):
    """Lien magique vers la "vue équipe" du bénévole (zone, membres, missions, dossiers) —
    utilisé par toutes les notifications d'association à une équipe, quel que soit le chemin
    d'affectation (voir TeamViewSet.perform_update, OfferViewSet.bulk_create_team,
    _assign_information_to_team)."""
    return build_magic_link(request, membre, "magic-login", next_url=f"/mon-equipe/{team.id}",
                            destinataire=destinataire)


def _est_bureau_de_laasc_demandee(validateur, candidat) -> bool:
    """Le validateur est-il au bureau de l'association que ce candidat demande à rejoindre ?

    Ne contourne PAS le contrôle territorial des mairies : il l'élargit sur un seul cas
    précis, la candidature à une AASC nommément déclarée à l'inscription. Le lien est vérifié
    des deux côtés — l'association existe (jamais créée ici, voir trouver_aasc) et le
    validateur y est au bureau (ContactInstitution.membre_bureau, actif)."""
    from .institution_attachment import trouver_aasc

    if (candidat.pending_institution_type or '').strip().lower() != 'aasc':
        return False
    aasc = trouver_aasc(candidat.pending_institution_name)
    if aasc is None:
        return False
    return ContactInstitution.objects.filter(
        institution=aasc, utilisateur=validateur, membre_bureau=True, actif=True,
    ).exists()
