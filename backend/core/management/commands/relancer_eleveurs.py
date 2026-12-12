from django.core.management.base import BaseCommand
from django.utils import timezone

from core import elevage


class Command(BaseCommand):
    help = (
        "Animaux d'élevage (core/elevage.py) : relance UNE FOIS PAR AN le détenteur de chaque lot "
        "non confirmé depuis un an, pour qu'il confirme effectifs, lieu et autonomie (registre "
        "permanent). Par l'application s'il l'a, sinon par e-mail ; sans ni l'un ni l'autre, le lot "
        "reste dans « à vérifier » chez la mairie. Relance aussi les lieux d'accueil recensés hors crise "
        "ou restés inscrits : tous les 15 jours pendant la saison des feux, une fois par an sinon. "
        "À planifier une fois par jour."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        from core.models import Environment
        aujourd_hui = timezone.localdate()
        total = 0
        accueils = 0
        for env in Environment.values:
            total += elevage.relancer(env, aujourd_hui, simuler=options["dry_run"])
            accueils += elevage.relancer_accueils(env, simuler=options["dry_run"])
        self.stdout.write(f"{total} détenteur(s) et {accueils} accueil(s) relancé(s)"
                          f"{' (simulation)' if options['dry_run'] else ''}.")
