"""Charge le référentiel d'un territoire que geo.api.gouv.fr ne sert pas (19/12/2026) :
`manage.py charger_territoire 988` pour les 33 communes de Nouvelle-Calédonie, ses provinces,
ses aires coutumières et les types d'institution DSCGR, haut-commissariat et province."""
from django.core.management.base import BaseCommand, CommandError

from core.territoires import TERRITOIRES, charger_referentiel


class Command(BaseCommand):
    help = "Charge les communes et les types d'institution d'un territoire (ex. : 988)."

    def add_arguments(self, parser):
        parser.add_argument("territoire", choices=sorted(TERRITOIRES))

    def handle(self, *args, **options):
        code = options["territoire"]
        if code not in TERRITOIRES:
            raise CommandError(f"Territoire inconnu : {code}")
        n = charger_referentiel(code)
        self.stdout.write(self.style.SUCCESS(f"{TERRITOIRES[code].nom} : {n} communes chargées."))
