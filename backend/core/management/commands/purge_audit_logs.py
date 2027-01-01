from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from core.models import AuditLog

#: Battements de machines enregistrés sous le compte d'une personne (relais série du navigateur).
OBJETS_DE_MACHINES = ("relais_serie",)
#: Par paquets : une seule suppression de plusieurs centaines de milliers de lignes tiendrait ses
#: verrous trop longtemps.
PAQUET = 20_000


def est_une_trace_de_machine():
    """Comptes de service, battements d'appareils, consultations anonymes des pages publiques."""
    return (Q(compte_systeme=True) | Q(objet_type__in=OBJETS_DE_MACHINES)
            | Q(utilisateur__isnull=True, action__code__in=("LECTURE", "VERIFICATION")))


class Command(BaseCommand):
    help = (
        "Purge la main courante (AuditLog) : les actions et consultations des personnes au-delà de "
        "AUDIT_LOG_RETENTION_DAYS (six mois, bas de la fourchette de la CNIL, délibération 2021-122), "
        "les traces de machines au-delà de AUDIT_LOG_RETENTION_MACHINES_DAYS (30 jours). "
        "Planifiée chaque nuit (retention-cleanup.sh)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true",
                            help="N'affiche que le nombre de lignes qui seraient supprimées, sans les supprimer.")

    def handle(self, *args, **options):
        machine = est_une_trace_de_machine()
        personnes, machines = settings.AUDIT_LOG_RETENTION_DAYS, settings.AUDIT_LOG_RETENTION_MACHINES_DAYS
        maintenant = timezone.now()
        for libelle, jours, lignes in (
                ("de machines", machines, AuditLog.objects.filter(machine)),
                ("de personnes", personnes, AuditLog.objects.exclude(machine))):
            limite = maintenant - timedelta(days=jours)
            lignes = lignes.filter(date_action__lt=limite)
            if options["dry_run"]:
                self.stdout.write(f"[dry-run] {lignes.count()} trace(s) {libelle} de plus de {jours} jours seraient supprimées.")
                continue
            total = 0
            while True:
                paquet = list(lignes.values_list("pk", flat=True)[:PAQUET])
                if not paquet:
                    break
                total += AuditLog.objects.filter(pk__in=paquet).delete()[0]
            self.stdout.write(self.style.SUCCESS(f"{total} trace(s) {libelle} de plus de {jours} jours supprimée(s)."))
