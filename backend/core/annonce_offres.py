"""Une nouvelle offre d'aide arrive jusqu'à la collectivité (31/12/2026).

Une demande prévenait déjà les régulateurs ; une offre n'était vue que par qui ouvrait l'écran.
Mêmes destinataires : les régulateurs des thèmes qu'elle sert, à défaut les responsables de la
crise. Les offres affluent les premières heures : pendant REGROUPEMENT, la notification déjà
déposée est complétée (« 4 nouvelles offres d'aide ») au lieu d'en ajouter une par offre."""
import datetime
import logging
import re
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

REGROUPEMENT = datetime.timedelta(minutes=30)
UNE = "Nouvelle offre d'aide"
PLUSIEURS = re.compile(r"(\d+) nouvelles offres d'aide")
LIEN = "/admin/signalements"


def _destinataires(offre) -> dict:
    from . import role_crise
    from .models import BesoinCompetence

    def vue(competence_id=None):
        # Ce que role_crise lit d'un dossier : la commune, la crise, le thème.
        return SimpleNamespace(demande=offre, information=None, crise=offre.crisis, crise_id=offre.crisis_id,
                               competence_id=competence_id, environment=offre.environment)

    personnes = {}
    if offre.offer_type_id:
        for competence_id in set(BesoinCompetence.objects.filter(
                besoin__offer_types__offer_type_id=offre.offer_type_id).values_list("competence_id", flat=True)):
            personnes.update({u.pk: u for u in role_crise.regulateurs_de(vue(competence_id)) if u.is_active})
    return personnes or {u.pk: u for u in role_crise.responsables_de(vue())}


def _completer(utilisateur, offre) -> bool:
    """Complète la notification récente de cette personne sur cette crise ; faux s'il n'y en a pas."""
    from .models import Notification
    with transaction.atomic():
        recentes = Notification.objects.select_for_update().filter(
            utilisateur=utilisateur, crise=offre.crisis, lien=LIEN, environment=offre.environment,
            date_creation__gte=timezone.now() - REGROUPEMENT).order_by("-date_creation")
        for notification in recentes:   # titre chiffré : comparé ici
            trouve = PLUSIEURS.search(notification.titre)
            if trouve is None and UNE not in notification.titre:
                continue
            nombre = int(trouve.group(1)) + 1 if trouve else 2
            notification.titre = _titre(offre, nombre)
            notification.message = _corps(offre, nombre)
            notification.lu = False
            notification.save(update_fields=["titre", "message", "lu"])
            return True
    return False


def _titre(offre, nombre) -> str:
    from .notifications_application import titre_de_crise
    return titre_de_crise(UNE if nombre == 1 else f"{nombre} nouvelles offres d'aide", offre.crisis)


def _corps(offre, nombre) -> str:
    if nombre == 1:
        nature = f" ({offre.offer_type.type})" if offre.offer_type_id else ""
        return f"Une offre d'aide{nature} vient d'être déposée pour la crise « {offre.crisis.name} »."
    return f"{nombre} offres d'aide ont été déposées pour la crise « {offre.crisis.name} » depuis moins d'une demi-heure."


def annoncer(offre, auteur=None) -> None:
    """Prévient ceux qui régulent cette offre. Rien pour une offre interne à une structure ou sans
    crise. Ne lève jamais : l'offre est déposée quoi qu'il arrive."""
    from .models import VisibiliteOffre
    from .notifications_application import prevenir

    try:
        if offre.crisis_id is None or offre.visibilite == VisibiliteOffre.INTERNE:
            return
        for pk, personne in _destinataires(offre).items():
            if pk == getattr(auteur, "pk", None) or _completer(personne, offre):
                continue
            prevenir(personne, _titre(offre, 1), _corps(offre, 1), lien=LIEN, crise=offre.crisis,
                     environment=offre.environment)
    except Exception:  # noqa: BLE001
        logger.exception("Nouvelle offre %s : régulation non prévenue", offre.pk)
