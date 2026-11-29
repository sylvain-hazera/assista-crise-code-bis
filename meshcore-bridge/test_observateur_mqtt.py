"""Essais de l'observateur MQTT du pont (observateur_mqtt.py)."""
import json
import unittest
from datetime import datetime, timezone

import observateur_mqtt as om

CLE = "8ee5d04d7d71e078" + "0" * 48
HEURE = datetime(2026, 11, 29, 16, 0, tzinfo=timezone.utc)


class FauxClient:
    def __init__(self, identifiant):
        self.identifiant = identifiant
        self.publies, self.appels, self.volonte = [], [], None

    def username_pw_set(self, u, p): self.appels.append(("auth", u, p))
    def tls_set(self, **k): self.appels.append(("tls",))
    def max_queued_messages_set(self, n): pass
    def will_set(self, topic, charge, qos, retain): self.volonte = (topic, json.loads(charge), retain)
    def reconnect_delay_set(self, **k): pass
    def connect_async(self, hote, port, keepalive): self.appels.append(("connect", hote, port))
    def loop_start(self): pass
    def loop_stop(self): self.appels.append(("stop",))
    def disconnect(self): self.appels.append(("disconnect",))
    def publish(self, topic, charge, qos, retain): self.publies.append((topic, json.loads(charge), retain))


def config(**autres):
    env = {"OBSERVATEUR_MQTT_HOTE": "broker.example.invalid", "OBSERVATEUR_MQTT_IATA": "bod",
           "OBSERVATEUR_MQTT_UTILISATEUR": "essai", "OBSERVATEUR_MQTT_MOT_DE_PASSE": "valeur-d-essai"}
    env.update(autres)
    return om.config_depuis_env(env)


class TestConfig(unittest.TestCase):
    def test_absent_par_defaut(self):
        self.assertIsNone(om.config_depuis_env({}))

    def test_iata_obligatoire(self):
        with self.assertRaises(RuntimeError):
            om.config_depuis_env({"OBSERVATEUR_MQTT_HOTE": "h"})

    def test_valeurs(self):
        c = config()
        self.assertEqual((c["hote"], c["port"], c["iata"], c["tls"], c["intervalle_etat"]),
                         ("broker.example.invalid", 1883, "BOD", False, 300))


class TestMessages(unittest.TestCase):
    def test_topic(self):
        self.assertEqual(om.topic("bod", CLE, "packets"), f"meshcore/BOD/{CLE.upper()}/packets")

    def test_paquet_contrat_corescope(self):
        m = om.message_paquet({"payload": "11a0ff", "snr": 7.25, "rssi": -96, "raw_hex": "1da011a0ff",
                               "message": "texte dechiffre"}, "FR40SAUG-SH3", CLE, HEURE)
        self.assertEqual(m["raw"], "11A0FF")
        self.assertEqual((m["SNR"], m["RSSI"], m["len"], m["direction"]), ("7.25", "-96", "3", "rx"))
        self.assertEqual(m["origin_id"], CLE.upper())
        self.assertEqual(m["timestamp"], "2026-11-29T16:00:00+00:00")
        # Jamais le texte qu'un canal connu permet de déchiffrer.
        self.assertNotIn("texte dechiffre", json.dumps(m))

    def test_etat_avec_stats_au_format_corescope(self):
        m = om.message_etat("x", CLE, stats={"battery_mv": 4157, "recv": 5, "sent": 2, "queue_len": 0})
        self.assertEqual(m["stats"], {"battery_mv": 4157, "packets_recv": 5, "packets_sent": 2})
        self.assertNotIn("stats", om.message_etat("x", CLE))

    def test_paquet_sans_trame_valable(self):
        for log in (None, {}, {"payload": ""}, {"payload": "abc"}, {"payload": "zz"}):
            self.assertIsNone(om.message_paquet(log, "x", CLE))

    def test_radio(self):
        self.assertEqual(om.radio_depuis_self_info({"radio_freq": 869.618, "radio_bw": 62.5, "radio_sf": 8,
                                                     "radio_cr": 8}), "869.618,62.5,8,8")
        self.assertIsNone(om.radio_depuis_self_info({}))


class TestPublieur(unittest.TestCase):
    def setUp(self):
        self.clients = []
        self.p = om.PublieurObservateur(config(), fabrique_client=lambda i: self.clients.append(FauxClient(i))
                                        or self.clients[-1])

    def test_rien_avant_la_cle(self):
        self.assertFalse(self.p.publier_paquet({"payload": "11"}))
        self.assertFalse(self.p.identifier(None, "x"))
        self.assertEqual(self.clients, [])

    def test_connexion_et_publications(self):
        self.assertTrue(self.p.identifier(CLE, "FR40SAUG-SH3", "Heltec V3", "v1.18.0", "869.618,62.5,8,8"))
        c = self.clients[0]
        self.assertIn(("auth", "essai", "valeur-d-essai"), c.appels)
        self.assertIn(("connect", "broker.example.invalid", 1883), c.appels)
        self.assertEqual(c.volonte[1]["status"], "offline")
        self.assertFalse(c.volonte[2])
        self.p.publier_etat()
        self.p.publier_paquet({"payload": "1100", "snr": 1.5, "rssi": -80})
        (t_etat, etat, ret_etat), (t_paq, paq, _) = c.publies
        self.assertEqual(t_etat, f"meshcore/BOD/{CLE.upper()}/status")
        self.assertFalse(ret_etat)  # non retenu : sinon CoreScope ne le compte pas comme signe de vie
        self.assertEqual((etat["origin"], etat["model"], etat["firmware_version"], etat["radio"]),
                         ("FR40SAUG-SH3", "Heltec V3", "v1.18.0", "869.618,62.5,8,8"))
        self.assertEqual(t_paq, f"meshcore/BOD/{CLE.upper()}/packets")
        self.assertEqual(paq["raw"], "1100")

    def test_etat_en_ligne_a_chaque_connexion(self):
        self.p.identifier(CLE, "a")
        c = self.clients[0]
        self.assertEqual(c.publies, [])
        c.on_connect(c, None, None, 0, None)
        self.assertEqual(c.publies[-1][1]["status"], "online")

    def test_connexion_refusee_rien(self):
        class Refus:
            is_failure = True
        self.p.identifier(CLE, "a")
        c = self.clients[0]
        c.on_connect(c, None, None, Refus(), None)
        self.assertEqual(c.publies, [])

    def test_meme_cle_meme_client(self):
        self.p.identifier(CLE, "a")
        self.p.identifier(CLE, "b")
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(self.p.origine, "b")

    def test_arret_annonce_hors_ligne(self):
        self.p.identifier(CLE, "a")
        c = self.clients[0]
        self.p.arreter()
        self.assertEqual(c.publies[-1][1]["status"], "offline")
        self.assertIn(("disconnect",), c.appels)
        self.assertIsNone(self.p.client)


if __name__ == "__main__":
    unittest.main()
