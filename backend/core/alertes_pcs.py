"""Diffusion de l'annuaire PCS/PICS lors d'une déclaration de crise -- voir le plan de
conception "Annuaire d'alerte PCS/PICS" et les docstrings de InterlocuteurAlertePCS/
NotificationAlertePCS (core/models.py).

Déroulé en deux temps, demande utilisateur du 11/10 :
1. `preparer_checklist_pcs` -- appelé automatiquement par CrisisViewSet.perform_create. Crée
   UNE ligne NotificationAlertePCS par interlocuteur actif rattaché à l'institution, mais
   N'ENVOIE RIEN : juste la checklist, prête à être relue.
2. `envoyer_notifications` -- appelé explicitement par NotificationAlertePCSViewSet.envoyer_lot
   quand l'utilisateur qui a déclenché le PCS a choisi ses destinataires et (ré)écrit le
   message, "pour cette fois uniquement" (jamais persisté comme nouveau modèle par défaut).

Même esprit que core/matrix.py/verifier_alertes_sismiques.py : un petit registre {canal:
fonction} pour que SMS/Intramuros/Facebook s'ajoutent plus tard par une fonction + une entrée,
sans toucher au reste -- un canal absent du registre (TELEPHONE/SMS/API_TIERCE/AUCUN) retombe
automatiquement sur la checklist manuelle (NotificationAlertePCSViewSet.confirmer)."""
import datetime
import logging
import secrets

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import InterlocuteurAlertePCS, ModeAlertePCS, NotificationAlertePCS, StatutNotificationPCS
from .permissions import send_mail_env_aware

logger = logging.getLogger(__name__)


def preparer_checklist_pcs(crise, institution):
    """Crée une ligne de checklist pour chaque interlocuteur actif rattaché à `institution` --
    sans rien envoyer (voir docstring du module). Chaque ligne isolée dans son propre
    try/except : un interlocuteur mal configuré ne doit jamais empêcher la création des
    suivants, ni (via l'appelant) la déclaration de la crise elle-même."""
    interlocuteurs = InterlocuteurAlertePCS.objects.filter(institutions=institution, actif=True)

    for interlocuteur in interlocuteurs:
        try:
            NotificationAlertePCS.objects.create(
                crise=crise,
                interlocuteur=interlocuteur,
                nom_snapshot=interlocuteur.nom,
                organisme_snapshot=interlocuteur.organisme,
                categorie_snapshot=interlocuteur.categorie,
                institution_nom_snapshot=institution.nom, institution=institution,
                canal_tente=interlocuteur.mode_alerte,
                token_confirmation=secrets.token_urlsafe(32),
                environment=crise.environment,
                # Tous figurent dans la liste ; ceux que l'annuaire dit de prévenir à
                # l'ouverture sont cochés d'avance. Rien ne part sans le clic de quelqu'un.
                preselectionne=interlocuteur.prevenir_ouverture_crise,
            )
        except Exception:
            logger.exception(
                "Impossible de créer la ligne de checklist PCS pour l'interlocuteur %s (crise %s).",
                interlocuteur.id, crise.id,
            )


def preparer_checklist_centre(point, institution) -> int:
    """À l'ouverture d'un centre d'accueil : prépare la liste des interlocuteurs que l'annuaire
    dit de prévenir à ce moment-là (18/11/2026). Rien n'est envoyé — même principe que
    `preparer_checklist_pcs` : la liste attend d'être relue et confirmée d'un clic.

    Rejouable : un même centre ne prépare pas deux fois la même ligne."""
    if point.crise_id is None or institution is None:
        return 0
    faites = 0
    for interlocuteur in InterlocuteurAlertePCS.objects.filter(institutions=institution, actif=True, prevenir_ouverture_centre=True):
        try:
            if NotificationAlertePCS.objects.filter(crise_id=point.crise_id, interlocuteur=interlocuteur, motif="CENTRE", point=point,
                                                    institution=institution).exists():
                continue
            with transaction.atomic():
              NotificationAlertePCS.objects.create(
                crise_id=point.crise_id, interlocuteur=interlocuteur, nom_snapshot=interlocuteur.nom,
                organisme_snapshot=interlocuteur.organisme, categorie_snapshot=interlocuteur.categorie,
                institution_nom_snapshot=institution.nom, institution=institution, canal_tente=interlocuteur.mode_alerte,
                token_confirmation=secrets.token_urlsafe(32), environment=point.environment,
                motif="CENTRE", point=point, point_nom_snapshot=point.nom[:255], preselectionne=True,
            )
            faites += 1
        except Exception:
            logger.exception("Impossible de préparer la prévenance de l'interlocuteur %s pour le centre %s.", interlocuteur.id, point.id)
    return faites


def prevenir_de_la_reponse(notification) -> int:
    """Un partenaire a répondu par son lien (31/12/2026) : les membres de la commune dont c'est la
    liste sont prévenus, en urgence s'il demande à être rappelé. Ni nom, ni numéro, ni le texte
    de son commentaire : ils se lisent dans la liste. Ne lève jamais."""
    from .alerte_population import MARQUE_EXERCICE, est_exercice
    from .models import ContactInstitution, ReponseContactPCS, User
    from .notifications_application import prevenir

    try:
        if notification.institution_id is None:
            return 0
        crise = notification.crise
        qui = notification.organisme_snapshot or notification.get_categorie_snapshot_display()
        rappeler = notification.reponse_contact == ReponseContactPCS.MERCI_RAPPELER
        titre = f"{qui} demande à être rappelé" if rappeler else f"{qui} a répondu à l'alerte"
        if est_exercice(crise):
            titre = f"{MARQUE_EXERCICE} {titre}"
        texte = (f"Crise « {crise.name} ». Réponse : {notification.get_reponse_contact_display()}."
                 + (" Un commentaire est à lire dans la liste des interlocuteurs." if notification.commentaire_contact else "")
                 + (" Son numéro est dans l'annuaire de crise." if rappeler else ""))
        personnes = User.objects.filter(is_active=True, pk__in=ContactInstitution.objects.filter(
            institution_id=notification.institution_id, actif=True).values("utilisateur_id"))
        for personne in personnes:
            prevenir(personne, titre, texte, urgent=rappeler, lien=f"/admin/crises/{crise.pk}/demarrage",
                     institution=notification.institution, crise=crise, environment=notification.environment)
        return len(personnes)
    except Exception:
        logger.exception("Réponse à l'alerte PCS %s : la commune n'a pas pu être prévenue.", notification.pk)
        return 0


def _lien_accuse_reception(notification) -> str:
    base_url = settings.SERVER_URL.rstrip('/')
    return f"{base_url}/confirmation-pcs/{notification.token_confirmation}"


def _objet(notification, quoi, crise) -> str:
    """« [PCS] Mairie de Pessac — … ». Le partenaire suit plusieurs communes : il doit lire
    laquelle écrit, et qu'une crise d'essai est un exercice (31/12/2026)."""
    from .alerte_population import MARQUE_EXERCICE
    morceaux = [m for m in (notification.institution_nom_snapshot, quoi, crise.name) if m]
    return (f"{MARQUE_EXERCICE} " if crise.essai else "") + "[PCS] " + " — ".join(morceaux)


def _envoyer_email(interlocuteur, crise, notification, message, request):
    if not interlocuteur.email:
        raise ValueError("Aucune adresse email renseignée pour ce contact.")
    sujet = _objet(notification, "Activation du plan communal de sauvegarde", crise)
    corps = (
        f"{message}\n\n"
        + (f"{notification.institution_nom_snapshot}\n\n" if notification.institution_nom_snapshot else "")
        + "---\n"
        "Pour accuser réception de cette alerte (et éviter un appel téléphonique de "
        f"relance si ce n'est pas nécessaire) : {_lien_accuse_reception(notification)}"
    )
    send_mail_env_aware(
        request, subject=sujet, message=corps, from_email=None,
        recipient_list=[interlocuteur.email], fail_silently=False,
    )


def _envoyer_application(interlocuteur, crise, notification, message, request):
    """Mode « application » (valeur stockée MATRIX, d'avant l'arrêt de Matrix le 24/11/2026) :
    notification du site et de l'application au compte lié, avec le lien d'accusé."""
    from .notifications_application import prevenir

    if not interlocuteur.utilisateur:
        raise ValueError("Aucun compte utilisateur lié -- notification dans l'application impossible.")
    texte = f"{message}\n\nAccuser réception : {_lien_accuse_reception(notification)}"
    prevenir(interlocuteur.utilisateur, _objet(notification, "", crise), texte, urgent=True, crise=crise,
             environment=notification.environment)


# Un canal absent de ce registre (TELEPHONE/SMS/API_TIERCE/AUCUN) n'est jamais sélectionnable
# depuis envoyer_notifications -- reste EN_ATTENTE, à traiter via la checklist manuelle
# (NotificationAlertePCSViewSet.confirmer). Ajouter un canal plus tard (SMS, Intramuros,
# Facebook...) : une fonction + une entrée ici, rien d'autre à changer.
_REGISTRE_ENVOI = {
    ModeAlertePCS.EMAIL: _envoyer_email,
    ModeAlertePCS.MATRIX: _envoyer_application,
}

STATUTS_CONFIRMES = {
    StatutNotificationPCS.CONFIRME_PAR_CONTACT,
    StatutNotificationPCS.CONFIRME_MANUEL,
}
#: Ce que l'envoi habituel laisse tranquille. Une ligne partie sans réponse se relance, mais
#: seulement si on le demande (`relancer`, 31/12/2026).
STATUTS_TERMINAUX = {StatutNotificationPCS.ENVOYE_AUTO, *STATUTS_CONFIRMES}

#: Entre deux envois à la même ligne : un double clic n'écrit pas deux fois au même contact.
DELAI_RELANCE = datetime.timedelta(minutes=5)


def peut_etre_relancee(notification) -> bool:
    """Partie sans réponse. Le circuit des points d'eau a ses propres messages : une relance
    d'ici enverrait au CODIS le texte d'activation du plan (core/circuit_eau.py)."""
    return (notification.statut == StatutNotificationPCS.ENVOYE_AUTO and notification.motif != "POINT_EAU"
            and notification.canal_tente in _REGISTRE_ENVOI)


def dates_des_envois(notification) -> list:
    """Les dates ISO de tous les envois ; une ligne d'avant le 31/12/2026 n'a que la dernière."""
    if notification.dates_envois:
        return list(notification.dates_envois)
    if notification.date_envoi_auto and notification.statut != StatutNotificationPCS.ECHEC_AUTO:
        return [notification.date_envoi_auto.isoformat()]
    return []


def _reserver(notification, maintenant) -> bool:
    """Prend la ligne avant d'envoyer, en une seule mise à jour conditionnelle : deux clics
    simultanés n'envoient qu'une fois. Faux si elle est déjà prise, partie depuis moins de
    `DELAI_RELANCE`, ou confirmée entre-temps."""
    lignes = NotificationAlertePCS.objects.filter(pk=notification.pk, statut=notification.statut)
    if notification.statut != StatutNotificationPCS.ECHEC_AUTO:
        lignes = lignes.filter(Q(date_envoi_auto__isnull=True) | Q(date_envoi_auto__lte=maintenant - DELAI_RELANCE))
        return bool(lignes.update(date_envoi_auto=maintenant))
    # Un échec se retente tout de suite ; EN_ATTENTE et la date disent que l'essai est en cours.
    return bool(lignes.filter(date_envoi_auto=notification.date_envoi_auto).update(
        date_envoi_auto=maintenant, statut=StatutNotificationPCS.EN_ATTENTE))


def envoyer_notifications(request, notifications, message, relancer=False):
    """Tente l'envoi (email/Matrix) pour chaque notification fournie, avec le texte `message`
    choisi/modifié par l'utilisateur pour cette fois uniquement. Ignore silencieusement les
    lignes déjà dans un statut terminal (permet de rappeler cette action sans spammer) et
    celles dont le canal n'a pas d'envoi automatique. `relancer` : réécrit aussi aux contacts
    partis sans réponse (jamais à celui qui a confirmé), au plus une fois par `DELAI_RELANCE`.
    Retourne le nombre de lignes effectivement traitées (envoyées ou en échec, pour affichage)."""
    traitees = 0
    for notification in notifications:
        if notification.statut in STATUTS_TERMINAUX and not (relancer and peut_etre_relancee(notification)):
            continue
        envoyer = _REGISTRE_ENVOI.get(notification.canal_tente)
        if envoyer is None:
            continue

        envois = dates_des_envois(notification)
        maintenant = timezone.now()
        if not _reserver(notification, maintenant):
            continue
        interlocuteur = notification.interlocuteur
        if interlocuteur is None:
            notification.statut = StatutNotificationPCS.ECHEC_AUTO
            notification.detail_erreur = "Interlocuteur retiré de l'annuaire depuis la création de la checklist."
        else:
            try:
                envoyer(interlocuteur, notification.crise, notification, message, request)
                notification.statut = StatutNotificationPCS.ENVOYE_AUTO
                notification.detail_erreur = None
                envois.append(maintenant.isoformat())
            except Exception as exc:
                logger.exception(
                    "Échec envoi alerte PCS (%s) pour la notification %s.",
                    notification.canal_tente, notification.id,
                )
                notification.statut = StatutNotificationPCS.ECHEC_AUTO
                notification.detail_erreur = str(exc)

        notification.message_envoye = message
        notification.date_envoi_auto = maintenant
        notification.dates_envois = envois
        champs = ["detail_erreur", "message_envoye", "date_envoi_auto", "dates_envois"]
        with transaction.atomic():
            actuel = NotificationAlertePCS.objects.select_for_update().values_list("statut", flat=True).get(pk=notification.pk)
            if actuel in STATUTS_CONFIRMES:   # il a répondu pendant l'envoi : sa réponse reste
                notification.statut = actuel
            else:
                champs.append("statut")
            notification.save(update_fields=champs)
        traitees += 1

    return traitees
