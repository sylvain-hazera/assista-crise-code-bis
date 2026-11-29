"""Observateur MQTT (29/11/2026) : republie vers une carte communautaire (CoreScope) ce que le
companion entend sur l'air, comme le ferait un firmware « observer ».

Le firmware du companion n'a pas de client MQTT (le MeshCore officiel n'en contient aucun) : c'est
donc le pont qui publie, à partir des trames RX_LOG_DATA qu'il reçoit déjà. Inactif tant que
OBSERVATEUR_MQTT_HOTE n'est pas défini : rien ne change pour un pont sans cette configuration.

Contrat vérifié dans l'ingesteur CoreScope (cmd/ingestor/main.go) et dans le publieur de
référence Cisien/meshcoretomqtt (bridge/mqtt_publish.py) :
  meshcore/<IATA>/<CLE>/packets  JSON ; seul "raw" (trame hex) est indispensable, SNR et RSSI
                                 sont lus en nombre ou en texte ;
  meshcore/<IATA>/<CLE>/status   JSON non retenu (un message retenu ne compte pas comme signe
                                 de vie), avec origin, model, firmware_version, radio.

Ne part que la trame telle qu'elle est passée sur l'air (chiffrée pour les messages), son SNR
et son RSSI : jamais le texte qu'un canal connu du pont permet de déchiffrer.

Variables : OBSERVATEUR_MQTT_HOTE, _PORT (1883), _UTILISATEUR, _MOT_DE_PASSE, _IATA (requis),
_TLS (0/1), _INTERVALLE_ETAT (300 s).
"""
import json
import logging
import os
import re
import ssl
from datetime import datetime, timezone

logger = logging.getLogger("meshcore-bridge.observateur")

VERSION_CLIENT = "assista-crise-pont/1"
_HEX = re.compile(r"^[0-9a-fA-F]+$")


def config_depuis_env(env=None):
    """Configuration lue dans l'environnement, ou None si l'observateur n'est pas demandé."""
    env = os.environ if env is None else env
    hote = (env.get("OBSERVATEUR_MQTT_HOTE") or "").strip()
    if not hote:
        return None
    iata = (env.get("OBSERVATEUR_MQTT_IATA") or "").strip().upper()
    if not iata:
        raise RuntimeError("OBSERVATEUR_MQTT_IATA est requis quand OBSERVATEUR_MQTT_HOTE est défini.")
    return {
        "hote": hote,
        "port": int(env.get("OBSERVATEUR_MQTT_PORT") or 1883),
        "utilisateur": env.get("OBSERVATEUR_MQTT_UTILISATEUR") or None,
        "mot_de_passe": env.get("OBSERVATEUR_MQTT_MOT_DE_PASSE") or None,
        "iata": iata,
        "tls": (env.get("OBSERVATEUR_MQTT_TLS") or "0").strip() in ("1", "true", "oui"),
        "intervalle_etat": int(env.get("OBSERVATEUR_MQTT_INTERVALLE_ETAT") or 300),
    }


def topic(iata, cle, sorte):
    return f"meshcore/{iata.upper()}/{cle.upper()}/{sorte}"


def _horodatage(maintenant=None):
    return (maintenant or datetime.now(timezone.utc)).isoformat()


def _texte(valeur):
    return None if valeur is None else str(valeur)


def message_paquet(log_data, origine, cle, maintenant=None):
    """Message `packets` pour une trame RX_LOG_DATA, ou None si elle n'a pas de trame valable."""
    trame = (log_data or {}).get("payload")
    if not isinstance(trame, str) or not trame or len(trame) % 2 or not _HEX.match(trame):
        return None
    message = {
        "origin": origine,
        "origin_id": cle.upper(),
        "timestamp": _horodatage(maintenant),
        "type": "PACKET",
        "direction": "rx",
        "len": str(len(trame) // 2),
        "raw": trame.upper(),
    }
    if log_data.get("snr") is not None:
        message["SNR"] = _texte(log_data["snr"])
    if log_data.get("rssi") is not None:
        message["RSSI"] = _texte(log_data["rssi"])
    return message


def message_etat(origine, cle, statut="online", modele=None, firmware=None, radio=None, maintenant=None,
                 stats=None):
    message = {
        "status": statut,
        "timestamp": _horodatage(maintenant),
        "origin": origine,
        "origin_id": cle.upper(),
        "model": modele or "unknown",
        "firmware_version": firmware or "unknown",
        "radio": radio or "unknown",
        "client_version": VERSION_CLIENT,
    }
    # Noms lus par CoreScope dans `stats` (battery_mv, uptime_secs, noise_floor, tx_air_secs,
    # rx_air_secs, packets_sent, packets_recv, recv_errors) : ceux du companion, renommés là où
    # ils diffèrent (recv, sent).
    if stats:
        renommes = {"recv": "packets_recv", "sent": "packets_sent"}
        message["stats"] = {renommes.get(k, k): v for k, v in stats.items()
                            if k in ("battery_mv", "uptime_secs", "noise_floor", "tx_air_secs", "rx_air_secs",
                                     "recv", "sent", "recv_errors", "last_rssi", "last_snr")}
    return message


def radio_depuis_self_info(self_info):
    """« 869.618,62.5,8,8 » (fréquence MHz, largeur kHz, SF, CR) depuis le SELF_INFO."""
    s = self_info or {}
    try:
        return f"{float(s['radio_freq']):g},{float(s['radio_bw']):g},{int(s['radio_sf'])},{int(s['radio_cr'])}"
    except (KeyError, TypeError, ValueError):
        return None


def _client_paho(identifiant):
    import paho.mqtt.client as mqtt
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=identifiant)


class PublieurObservateur:
    """Un client MQTT par pont. `identifier()` est appelé à chaque session, une fois la clé du
    companion connue : la connexion au broker n'est ouverte qu'à ce moment-là."""

    def __init__(self, config, fabrique_client=_client_paho):
        self.config = config
        self._fabrique = fabrique_client
        self.client = None
        self.cle = None
        self.origine = None
        self.modele = self.firmware = self.radio = None
        self.stats = None

    def identifier(self, cle, origine, modele=None, firmware=None, radio=None):
        if not cle:
            logger.warning("Clé du companion inconnue : observateur MQTT non démarré.")
            return False
        self.origine = origine or cle[:8]
        self.modele, self.firmware, self.radio = modele, firmware, radio
        if self.client is not None and cle == self.cle:
            return True
        self.arreter()
        self.cle = cle
        c = self.config
        client = self._fabrique(f"assista-crise-{cle[:12].lower()}")
        if c["utilisateur"]:
            client.username_pw_set(c["utilisateur"], c["mot_de_passe"])
        if c["tls"]:
            client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        client.max_queued_messages_set(1000)
        client.will_set(topic(c["iata"], cle, "status"),
                        json.dumps(message_etat(self.origine, cle, "offline")), qos=0, retain=False)
        client.reconnect_delay_set(min_delay=5, max_delay=120)
        # Un message QoS 0 publié avant la connexion est perdu : l'état « online » part donc à
        # chaque connexion établie, y compris après une reconnexion.
        client.on_connect = self._sur_connexion
        client.connect_async(c["hote"], c["port"], keepalive=60)
        client.loop_start()
        self.client = client
        logger.info("Observateur MQTT : %s:%s, région %s, clé %s…", c["hote"], c["port"], c["iata"], cle[:8])
        return True

    def _sur_connexion(self, client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", False):
            logger.warning("Broker de l'observateur : connexion refusée (%s).", reason_code)
            return
        logger.info("Observateur MQTT connecté au broker.")
        self.publier_etat("online")

    def _publier(self, sorte, message):
        if self.client is None or message is None:
            return False
        self.client.publish(topic(self.config["iata"], self.cle, sorte), json.dumps(message), qos=0, retain=False)
        return True

    def publier_paquet(self, log_data):
        if self.cle is None:
            return False
        return self._publier("packets", message_paquet(log_data, self.origine, self.cle))

    def publier_etat(self, statut="online"):
        if self.cle is None:
            return False
        return self._publier("status", message_etat(self.origine, self.cle, statut, self.modele, self.firmware,
                                                    self.radio, stats=self.stats if statut == "online" else None))

    def arreter(self):
        if self.client is None:
            return
        try:
            self.publier_etat("offline")
            self.client.disconnect()
            self.client.loop_stop()
        except Exception:
            logger.exception("Arrêt du client MQTT de l'observateur.")
        self.client = None
