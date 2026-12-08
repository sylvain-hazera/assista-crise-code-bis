"""Les e-mails de Platexco, envoyes par la boite contact@platexco.fr (repli sur l'expediteur
d'Assista-Crise tant que son mot de passe n'est pas depose)."""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def _connexion_platexco():
    """Connexion SMTP de la boite contact@platexco.fr, ou None si son mot de passe n'est pas
    depose."""
    mot_de_passe = getattr(settings, "PLATEXCO_EMAIL_HOST_PASSWORD", "")
    if not mot_de_passe:
        return None
    from django.core.mail import get_connection
    return get_connection(username=settings.PLATEXCO_EMAIL_HOST_USER, password=mot_de_passe)


def envoyer(request, institution, sujet, message, adresses):
    """Envoie depuis la boite Platexco ; sans elle, par l'expediteur d'Assista-Crise aux
    couleurs de `institution`. Le garde-fou de la zone de demonstration est celui de l'appelant."""
    connexion = _connexion_platexco()
    if connexion is None:
        from core.branding import send_branded_mail_env_aware
        send_branded_mail_env_aware(request, institution, sujet, message, adresses)
        return
    from core.audit import send_mail_logged
    send_mail_logged(request, subject=sujet, message=message,
                     from_email=settings.PLATEXCO_DEFAULT_FROM_EMAIL,
                     recipient_list=adresses, connection=connexion)


def inviter_contact(request, utilisateur, collectivite, nouveau_compte):
    """Previent la personne ajoutee a l'annuaire de sa collectivite depuis Platexco : un seul
    compte ouvre Assista-Crise et Platexco. Un compte neuf recoit son lien d'activation
    (celui d'Assista-Crise, valable 7 jours) ; un compte existant, un simple avis.

    En zone de demonstration, rien ne part : un lien d'activation renvoye a la personne qui
    invite lui donnerait le compte d'un autre. Jamais bloquant."""
    from core.models import Environment
    from core.permissions import get_active_environment, nom_affichable
    if get_active_environment(request) == Environment.DEMO:
        logger.info("Platexco : invitation non envoyee (zone de demonstration).")
        return
    try:
        assista = settings.SERVER_URL.rstrip("/")
        platexco = getattr(settings, "PLATEXCO_URL", "https://platexco.fr").rstrip("/")
        qui = nom_affichable(request.user, request) or "Un agent"
        lignes = [
            f"Bonjour {utilisateur.first_name or ''},".replace(" ,", ","),
            "",
            f"{qui} vous a ajouté(e) à l'annuaire de {collectivite.nom}, comme contact pour le "
            "matériel que votre collectivité prête, échange ou donne.",
            "",
            "Un seul compte vous ouvre deux plateformes :",
            f"- Platexco, les échanges de matériel entre collectivités : {platexco}",
            f"- Assista-Crise, la gestion de crise de votre collectivité : {assista}",
            "",
        ]
        if nouveau_compte:
            from core.views import build_magic_link
            lien = build_magic_link(request, utilisateur, "activate-account")
            lignes += [
                "Votre compte est encore inactif. Activez-le avec ce lien (valable 7 jours) :",
                lien,
                "",
                "Vous vous connecterez ensuite sur l'une ou l'autre avec cette adresse e-mail.",
            ]
        else:
            lignes += ["Connectez-vous avec votre compte habituel, sur l'une ou l'autre."]
        lignes += ["", "Platexco"]
        envoyer(request, collectivite, f"[Platexco] {collectivite.nom} vous ajoute à son annuaire",
                "\n".join(lignes), [utilisateur.email])
    except Exception:  # pragma: no cover - le contact est cree meme si l'e-mail se perd
        logger.exception("Platexco : invitation non envoyee")
