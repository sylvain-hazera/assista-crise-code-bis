"""Aligne les canaux radio par défaut des équipes sur la règle du 03/12/2026 : nom
`#ac-<dép>-<indicatif>` (MeshCore) / `ac<dép><indicatif>` (Meshtastic), clé tirée du nom. Les
canaux personnalisés ou repris ne bougent pas. Sans effet sur un canal déjà aligné : peut être
relancé. Lancé par le script de déploiement après la migration."""
from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help = "Aligne les canaux radio par défaut des équipes (nom et clé tirée du nom)."

    def handle(self, *args, **options):
        from core.models import Team
        from core.radio_equipe import PROTOCOLES, assurer_canaux, canal_de, version

        changes = 0
        for equipe in Team.objects.select_related("institution").iterator():
            avant = {p: version(canal_de(equipe, p)) for p in PROTOCOLES}
            with transaction.atomic():
                assurer_canaux(equipe)
            for p in PROTOCOLES:
                for champ in ("canal_meshtastic", "canal_meshcore"):
                    equipe._state.fields_cache.pop(champ, None)
            if {p: version(canal_de(equipe, p)) for p in PROTOCOLES} != avant:
                changes += 1
        self.stdout.write(f"{changes} équipe(s) alignée(s).")
