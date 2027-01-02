"""Consignes d'accès à un domicile (31/12/2026) : digicode, alarme, voisin qui a la clé, chien qui
garde. L'habitant les laisse avec sa demande ; elles ouvrent sa porte, donc :

- lues dans la fiche ouverte d'un dossier seulement, jamais dans une liste, une notification, un
  e-mail, la radio ou la description ;
- par l'habitant, la collectivité qui pilote la crise et l'équipe chargée du dossier ;
- effacées dès que le dossier est clos."""


def lisibles(request, dossier) -> bool:
    from . import role_crise
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated) or dossier.demande_id is None:
        return False
    if dossier.demande.author_id == user.pk:
        return True
    equipe = dossier.equipe
    if equipe is not None and dossier.statut not in ("RESOLU", "CLOTURE") and (
            user.pk in (equipe.leader_id, equipe.regulateur_id) or equipe.members.filter(pk=user.pk).exists()):
        return True
    return dossier.crise is not None and role_crise.est_gestionnaire(request, dossier.crise) \
        and not role_crise.releve_d_une_autre(request, dossier.crise, dossier.demande.commune_code)


def effacer(demande) -> None:
    """À la clôture : sur la demande et sur la fiche des animaux qu'elle concerne."""
    from .models import LotAnimaux, Request
    if demande is None:
        return
    if demande.consignes_acces:
        Request.objects.filter(pk=demande.pk).update(consignes_acces="")
        demande.consignes_acces = ""
    if demande.lot_animaux_id:
        LotAnimaux.objects.filter(pk=demande.lot_animaux_id).update(consignes_acces="")
