from django.core.management.base import BaseCommand

from core import partage_manifestation


class Command(BaseCommand):
    help = (
        "Partage commune-association (core/partage_manifestation.py) : retire les « interventions "
        "sur une crise » ouvertes pour une manifestation dont la fenêtre est passée (lendemain de "
        "la fin). L'association cesse d'être acteur de la crise pour la commune. "
        "À planifier une fois par jour."
    )

    def handle(self, *args, **options):
        retirees = partage_manifestation.retirer_les_interventions_echues()
        self.stdout.write(f"{retirees} intervention(s) retirée(s).")
