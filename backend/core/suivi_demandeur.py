"""Ce que l'habitant voit de sa demande, et ce qu'on lui dit (31/12/2026).

Sa demande restait « non traitée » dans son compte, même close par la mairie : son statut ne
suivait pas celui du dossier. Il le suit désormais, quel que soit le chemin qui change le dossier
(signal branché dans core/apps.py)."""
import logging

logger = logging.getLogger(__name__)


def poser_statut(demande, statut) -> None:
    """Écrit le statut de la demande s'il change."""
    from .models import Request
    if demande is not None and demande.status != statut:
        Request.objects.filter(pk=demande.pk).update(status=statut)
        demande.status = statut


def dossier_enregistre(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    """post_save d'un dossier : la demande d'origine prend le statut qui lui correspond."""
    if raw or not instance.demande_id or (update_fields is not None and "statut" not in update_fields):
        return
    from .affectation_dossiers import STATUTS_DOSSIER_EN_ATTENTE
    from .models import Dossier, Status

    S = Dossier.Statut
    demande = instance.demande
    if instance.statut == S.CLOTURE:
        from .consignes_acces import effacer
        if not Dossier.objects.filter(demande_id=instance.demande_id).exclude(statut=S.CLOTURE).exists():
            effacer(demande)
    if instance.statut in (S.AFFECTE, S.EN_COURS, S.EN_ATTENTE_MOYENS):
        poser_statut(demande, Status.IN_PROGRESS)
    elif instance.statut == S.CLOTURE:
        if not Dossier.objects.filter(demande_id=instance.demande_id).exclude(pk=instance.pk).exclude(
                statut__in=[S.CLOTURE, S.RESOLU]).exists():
            poser_statut(demande, Status.PROCESSED)
    elif instance.statut == S.RESOLU:
        # Terminé sur le terrain : la mairie n'a pas encore clos, l'habitant voit « en cours ».
        if demande.status == Status.UNPROCESSED:
            poser_statut(demande, Status.IN_PROGRESS)
    elif not created and instance.statut in (*STATUTS_DOSSIER_EN_ATTENTE, S.NOUVEAU):
        poser_statut(demande, Status.UNPROCESSED)


def prevenir_de_la_cloture(dossier, auteur) -> None:
    """L'habitant, puis l'équipe : un message par personne, sans rien sur l'habitant dans celui de
    l'équipe. L'auteur de la clôture n'est pas prévenu. Ne lève jamais."""
    from .models import DossierParticipant
    from .notifications_application import prevenir

    try:
        origine = dossier.demande or dossier.information
        nature = "demande" if dossier.demande_id else "signalement"
        issue = dossier.get_statut_display().lower()
        habitants = {p.utilisateur_id: p.utilisateur for p in dossier.participants.filter(
            role=DossierParticipant.Role.DEMANDEUR).select_related("utilisateur")}
        if origine is not None and origine.author_id:
            habitants.setdefault(origine.author_id, origine.author)
        equipe = {}
        if dossier.equipe_id:
            equipe = {u.pk: u for u in dossier.equipe.members.all()}
            if dossier.equipe.leader_id:
                equipe[dossier.equipe.leader_id] = dossier.equipe.leader
        institution = dossier.equipe.institution if dossier.equipe_id else None
        commun = {"institution": institution, "crise": dossier.crise, "environment": dossier.environment,
                  "dossier": dossier}
        deja = {auteur.pk}
        for pk, personne in equipe.items():
            if pk in deja or not personne.is_active:
                continue
            deja.add(pk)
            prevenir(personne, f"Dossier {dossier.numero} {issue}",
                     f"La régulation a passé ce dossier de l'équipe {dossier.equipe.name} au statut « {issue} ».",
                     lien="/terrain/dossiers", **commun)
        for pk, personne in habitants.items():
            if pk in deja or not personne.is_active:
                continue
            deja.add(pk)
            prevenir(personne, "Votre demande est traitée" if nature == "demande" else "Votre signalement est traité",
                     f"Votre {nature} (dossier {dossier.numero}) est au statut « {issue} ».",
                     lien=f"/dossier-suivi/{dossier.pk}", **commun)
    except Exception:  # noqa: BLE001
        logger.exception("Clôture du dossier %s : personnes non prévenues", dossier.pk)


def prevenir_la_regulation(dossier, titre, corps, sauf=(), *, urgent=False, lien="/admin/dossiers") -> None:
    """Ceux qui régulent ce dossier : ses participants au titre de la régulation, les régulateurs de
    son thème, à défaut les responsables de la crise. `sauf` : déjà prévenus. Ne lève jamais."""
    from .affectation_dossiers import _regulateurs_pour_dossier
    from .models import DossierParticipant
    from .notifications_application import prevenir

    try:
        personnes = {u.pk: u for u in _regulateurs_pour_dossier(dossier, dossier.equipe)}
        for p in dossier.participants.filter(role=DossierParticipant.Role.REGULATION).select_related("utilisateur"):
            personnes.setdefault(p.utilisateur_id, p.utilisateur)
        for pk, personne in personnes.items():
            if pk not in sauf and personne.is_active:
                prevenir(personne, titre, corps, urgent=urgent, lien=lien, crise=dossier.crise, dossier=dossier,
                         environment=dossier.environment)
    except Exception:  # noqa: BLE001
        logger.exception("Régulation non prévenue pour le dossier %s", dossier.pk)
