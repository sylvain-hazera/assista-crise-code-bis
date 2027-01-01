from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import (
    DirectionMessageMesh, HistoriquePositionUtilisateur, MessageCanalMeshCore, MessageCanalMeshtastic, Notification,
    NotificationApplication,
)

JOURS_NOTIFICATIONS = 183
JOURS_RADIO_PUBLIQUE = 30
JOURS_POSITIONS = 30


def familles(maintenant, radio=False, positions=False):
    """(libellé, lignes à supprimer). Les messages radio : seulement ceux REÇUS sur un canal général,
    sans institution, équipe ni crise. Ce que la plateforme a émis, les canaux d'une structure,
    d'une équipe ou d'une crise n'y sont jamais."""
    limite = maintenant - timedelta(days=JOURS_NOTIFICATIONS)
    for modele in (Notification, NotificationApplication):
        yield (f"{modele._meta.object_name} de plus de {JOURS_NOTIFICATIONS} jours",
               modele.objects.filter(date_creation__lt=limite))
    if positions:
        # La dernière position connue (DernierePositionUtilisateur) n'est pas un historique : gardée.
        yield (f"position partagée il y a plus de {JOURS_POSITIONS} jours", HistoriquePositionUtilisateur.objects.filter(
            horodatage__lt=maintenant - timedelta(days=JOURS_POSITIONS)))
    if radio:
        limite = maintenant - timedelta(days=JOURS_RADIO_PUBLIQUE)
        for modele in (MessageCanalMeshtastic, MessageCanalMeshCore):
            yield (f"{modele._meta.object_name} public reçu il y a plus de {JOURS_RADIO_PUBLIQUE} jours",
                   modele.objects.filter(date_creation__lt=limite, direction=DirectionMessageMesh.ENTRANT,
                                         canal__institution__isnull=True, canal__equipe__isnull=True,
                                         canal__crise__isnull=True))


class Command(BaseCommand):
    help = ("Supprime les notifications de plus de six mois ; avec --radio, les messages radio publics reçus il y a "
            "plus de 30 jours ; avec --positions, le trajet des intervenants de plus de 30 jours "
            "(durées validées par Sylvain le 01/01/2027).")

    def add_arguments(self, parser):
        parser.add_argument("--radio", action="store_true", help="Supprime aussi les messages des canaux radio publics.")
        parser.add_argument("--positions", action="store_true", help="Supprime aussi l'historique des positions.")
        parser.add_argument("--dry-run", action="store_true", help="Compte sans supprimer.")

    def handle(self, *args, **options):
        for libelle, lignes in familles(timezone.now(), options["radio"], options["positions"]):
            n = lignes.count()
            if not options["dry_run"]:
                lignes.delete()
            self.stdout.write(f"{'[dry-run] ' if options['dry_run'] else ''}{libelle} : {n}")
