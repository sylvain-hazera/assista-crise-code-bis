"""Le pont MeshCore d'un satellite reçoit les réglages de l'observateur MQTT (29/12/2026) : sans eux,
une radio reprise au central par un satellite disparaissait de la carte communautaire."""
import re
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "meshcore-bridge"))

import observateur_mqtt  # noqa: E402

VARIABLES = ("HOTE", "PORT", "UTILISATEUR", "MOT_DE_PASSE", "IATA", "TLS")


def _environnement_du_pont(env):
    """L'environnement du service meshcore-bridge, avec les défauts `${X:-défaut}` résolus."""
    texte = (ICI / "docker-compose.yml").read_text(encoding="utf-8")
    bloc = re.search(r"^  meshcore-bridge:\n(.*?)(?=^  \S)", texte, re.M | re.S).group(1)
    lignes = re.findall(r"^      - (OBSERVATEUR_MQTT_\w+)=\$\{(\w+):-(.*?)\}$", bloc, re.M)
    return {nom: env.get(source) or defaut for nom, source, defaut in lignes}


def test_toutes_les_variables_arrivent_au_pont():
    env = {f"OBSERVATEUR_MQTT_{v}": v.lower() for v in VARIABLES}
    assert _environnement_du_pont(env) == env


def test_sans_reglage_rien_n_est_publie():
    assert observateur_mqtt.config_depuis_env(_environnement_du_pont({})) is None


def test_hote_et_zone_suffisent():
    config = observateur_mqtt.config_depuis_env(_environnement_du_pont(
        {"OBSERVATEUR_MQTT_HOTE": "broker.exemple", "OBSERVATEUR_MQTT_IATA": "bod"}))
    assert (config["hote"], config["port"], config["iata"], config["tls"]) == ("broker.exemple", 1883, "BOD", False)
