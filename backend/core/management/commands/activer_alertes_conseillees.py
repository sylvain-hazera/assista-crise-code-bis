"""Mairies dont les alertes automatiques n'ont jamais été réglées (31/12/2026).

Par défaut, les liste sans rien écrire. `--appliquer` active chez elles les valeurs conseillées
(celles du bouton « Tout activer »). Une mairie qui a déjà réglé ou coupé ses alertes n'est
jamais touchée, même visée par `--commune`."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Liste les mairies sans aucune alerte automatique réglée ; --appliquer active les valeurs conseillées."

    def add_arguments(self, parser):
        parser.add_argument("--appliquer", action="store_true", help="Activer les valeurs conseillées (sinon, lister).")
        parser.add_argument("--commune", action="append", default=[], help="Code INSEE visé (répétable).")

    def handle(self, *args, **options):
        from core.alertes_naturelles import mairies_sans_regle, regler_toutes
        from core.models import ContactInstitution

        mairies = mairies_sans_regle()
        if options["commune"]:
            mairies = mairies.filter(commune_code__in=options["commune"])
        mairies = list(mairies)
        for mairie in mairies:
            membres = ContactInstitution.objects.filter(institution=mairie, actif=True).count()
            ligne = f"{mairie.commune_code} {mairie.nom} ({mairie.environment}, {membres} membre(s))"
            if options["appliquer"]:
                ligne += f" : {regler_toutes(mairie, True, mairie.environment)} alertes activées"
            self.stdout.write(ligne)
        self.stdout.write(f"{len(mairies)} mairie(s) " + (
            "activée(s)." if options["appliquer"] else "sans alerte réglée. Rien n'a été écrit (--appliquer pour activer)."))
