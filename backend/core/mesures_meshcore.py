"""Historique de santé radio des nœuds MeshCore (29/11/2026) : voir MesureRadioMeshCore.

Deux sources, un seul vocabulaire :
- nos companions : le pont lit `get_stats_core`, `get_stats_radio` et `get_stats_packets`
  (meshcore_py 2.3) et les rapporte (CompagnonMeshCoreViewSet.rapporter_statistiques) ;
- les observateurs MQTT : leurs messages d'état (`meshcore/<iata>/<clé>/status`), dont les
  valeurs sont au premier niveau ou dans `stats` selon le firmware (CoreScope lit les deux).
"""
import datetime

from django.utils import timezone

#: nom publié (firmware, meshcore_py, observateurs) -> champ de MesureRadioMeshCore
CHAMPS = {
    "battery_mv": "batterie_mv",
    "noise_floor": "bruit_de_fond",
    "uptime_secs": "en_marche_s",
    "tx_air_secs": "antenne_tx_s",
    "rx_air_secs": "antenne_rx_s",
    "recv": "paquets_recus",
    "packets_recv": "paquets_recus",
    "sent": "paquets_emis",
    "packets_sent": "paquets_emis",
    "recv_errors": "erreurs_reception",
    "last_rssi": "dernier_rssi",
    "last_snr": "dernier_snr",
}
ENTIERS = {"batterie_mv", "bruit_de_fond", "en_marche_s", "antenne_tx_s", "antenne_rx_s", "paquets_recus",
           "paquets_emis", "erreurs_reception", "dernier_rssi"}
#: Deux mesures du même nœud plus rapprochées que cela n'apprennent rien (un observateur bavard).
ECART_MIN = datetime.timedelta(seconds=60)
CONSERVATION = datetime.timedelta(days=30)


def valeurs_connues(donnees):
    """{champ: valeur} pour les noms qu'on sait lire, au premier niveau ou dans un sous-objet
    (« stats.battery_mv », ou un dict imbriqué). Le premier trouvé l'emporte ; le texte numérique
    est accepté, le reste ignoré."""
    trouve = {}

    def parcourir(objet, profondeur=0):
        if not isinstance(objet, dict) or profondeur > 2:
            return
        for cle, valeur in objet.items():
            if isinstance(valeur, dict):
                parcourir(valeur, profondeur + 1)
                continue
            champ = CHAMPS.get(str(cle).rsplit(".", 1)[-1])
            if champ is None or champ in trouve or isinstance(valeur, bool):
                continue
            try:
                nombre = float(valeur)
            except (TypeError, ValueError):
                continue
            if nombre != nombre or abs(nombre) > 1e15:  # NaN, valeurs absurdes
                continue
            trouve[champ] = int(nombre) if champ in ENTIERS else nombre

    parcourir(donnees)
    return trouve


def enregistrer_mesure(pubkey_hex, source, donnees, environment, maintenant=None):
    """Ajoute une mesure, ou rien si elle ne porte aucune valeur connue ou arrive trop tôt après
    la précédente. Purge au passage ce qui a plus de 30 jours, pour ce nœud."""
    from .models import MesureRadioMeshCore

    valeurs = valeurs_connues(donnees)
    if not pubkey_hex or not valeurs:
        return None
    maintenant = maintenant or timezone.now()
    cle = pubkey_hex.lower()[:64]
    deja = MesureRadioMeshCore.objects.filter(environment=environment, pubkey_hex=cle, source=source)
    if deja.filter(horodatage__gt=maintenant - ECART_MIN).exists():
        return None
    deja.filter(horodatage__lt=maintenant - CONSERVATION).delete()
    return MesureRadioMeshCore.objects.create(environment=environment, pubkey_hex=cle, source=source,
                                              horodatage=maintenant, **valeurs)
