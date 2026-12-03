"""Annonce les crises ouvertes sur le canal radio `#ac-crises` (03/12/2026, core/crises_radio.py).
Appelée par cron toutes les 30 minutes (scripts/114/annoncer-crises-radio.sh) : ce projet n'a
pas de celery-beat. Les crises d'essai ne sont annoncées qu'avec --essai."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Annonce les crises ouvertes sur #ac-crises (émission brute par une passerelle)."

    def add_arguments(self, parser):
        parser.add_argument("--essai", action="store_true", help="Annoncer aussi les crises d'essai.")
        parser.add_argument("--environnement", default="PROD")

    def handle(self, *args, **options):
        from core.crises_radio import annoncer

        n = annoncer(options["environnement"], avec_essai=options["essai"])
        self.stdout.write(f"{n} crise(s) annoncée(s).")
