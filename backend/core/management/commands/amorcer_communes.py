"""Rattrapage : amorce les communes déjà inscrites qui ne l'ont jamais été (15/12/2026).

Par défaut : les mairies actives qui ont signé la convention, sans amorçage de commune, et
dont le département n'a pas déjà été amorcé en entier. `--simuler` liste sans lancer ;
`--commune CODE` vise une commune précise (même déjà amorcée)."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Amorce les communes inscrites qui ne l'ont jamais été (core/amorcage_commune.py)."

    def add_arguments(self, parser):
        parser.add_argument("--simuler", action="store_true", help="Lister sans rien lancer.")
        parser.add_argument("--commune", action="append", default=[], help="Code INSEE visé (répétable).")

    def handle(self, *args, **options):
        from core.amorcage_commune import lancer
        from core.models import AmorcageDepartement, Institution

        mairies = Institution.objects.filter(type__code__iexact="mairie", actif=True) \
            .exclude(commune_code__isnull=True).exclude(commune_code="").select_related("type")
        if options["commune"]:
            mairies = mairies.filter(commune_code__in=options["commune"])
        else:
            departements = {a.delegation.collectivite.departement_code
                            for a in AmorcageDepartement.objects.select_related("delegation__collectivite")}
            mairies = [m for m in mairies.filter(convention_sous_traitance_acceptee_le__isnull=False,
                                                  amorcages_commune__isnull=True)
                       if not any(d and m.commune_code.startswith(d) for d in departements)]
        for mairie in mairies:
            if options["simuler"]:
                self.stdout.write(f"à amorcer : {mairie.commune_code} {mairie.nom} ({mairie.environment})")
                continue
            amorcage = lancer(mairie, declenchement="RATTRAPAGE")
            self.stdout.write(f"{mairie.commune_code} {mairie.nom} : "
                              f"{'programmé' if amorcage else 'non programmé'}")
