from django.core.management.base import BaseCommand

from core import communes_manquantes


class Command(BaseCommand):
    help = ("Retente la commune des fiches enregistrées sans elle (core/communes_manquantes.py). "
            "Fait à chaque passage de relever_sources_ouvertes ; cette commande sert à la main.")

    def add_arguments(self, parser):
        parser.add_argument("--appels", type=int, default=communes_manquantes.APPELS_PAR_PASSAGE,
                            help="Appels au service de géocodage, au plus.")

    def handle(self, *args, **options):
        bilan = communes_manquantes.completer(appels=options["appels"])
        self.stdout.write(f"{bilan['completees']} fiche(s) complétée(s), {bilan['sans_commune']} encore sans "
                          f"commune, {bilan['signalees']} signalée(s).")
