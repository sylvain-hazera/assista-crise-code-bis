"""Émission brute et emplacements de la radio (03/12/2026, bridge.envoyer_brut,
bridge.relire_emplacements, bridge.boucle_emplacements)."""
import asyncio
import hashlib
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("DJANGO_API_URL", "http://localhost:8000/api")
os.environ.setdefault("COMPAGNON_ID", "00000000-0000-0000-0000-000000000000")
os.environ.setdefault("DJANGO_BRIDGE_EMAIL", "pont-essai@example.invalid")
os.environ.setdefault("DJANGO_BRIDGE_PASSWORD", "valeur-d-essai")

import bridge  # noqa: E402
from meshcore import EventType  # noqa: E402


def evenement(type_, payload=None):
    return SimpleNamespace(type=type_, payload=payload or {})


class FauxDjango:
    def __init__(self, a_liberer=None):
        self.appels = []
        self.a_liberer = a_liberer or []

    async def marquer_message_canal(self, message_id, statut, erreur=None):
        self.appels.append(("statut", message_id, statut))

    async def signaler_brut_refuse(self, compagnon_id):
        self.appels.append(("brut_refuse",))

    async def rapporter_emplacements(self, compagnon_id, emplacements):
        self.appels.append(("releve", emplacements))

    async def emplacements_a_liberer(self, compagnon_id):
        demandes, self.a_liberer = self.a_liberer, []
        return demandes

    async def rapporter_emplacement_libere(self, compagnon_id, idx):
        self.appels.append(("libere", idx))


def radio(reponse_brute=None, canaux=None):
    envoyes, effaces = [], []

    async def send_raw_packet(data, priority=0):
        envoyes.append(data)
        return reponse_brute or evenement(EventType.OK)

    async def get_channel(idx):
        c = (canaux or {}).get(idx)
        if c is None:
            return evenement(EventType.ERROR)
        return evenement(EventType.CHANNEL_INFO, {"channel_name": c[0], "channel_secret": c[1]})

    async def set_channel(idx, nom):
        effaces.append(idx)
        return evenement(EventType.OK)

    m = SimpleNamespace(commands=SimpleNamespace(send_raw_packet=send_raw_packet, get_channel=get_channel,
                                                 set_channel=set_channel))
    return m, envoyes, effaces


class TestEnvoyerBrut(unittest.TestCase):
    def test_paquet_emis_tel_quel_puis_envoye(self):
        m, envoyes, _ = radio()
        dj = FauxDjango()
        asyncio.run(bridge.envoyer_brut(m, dj, "c", {"id": "m1", "paquet_hex": "14aabb", "empreinte": "e"}))
        self.assertEqual(envoyes, ["14aabb"])
        self.assertEqual(dj.appels, [("statut", "m1", "ENVOYE")])

    def test_firmware_sans_emission_brute_signale_et_laisse_en_attente(self):
        m, _, _ = radio(evenement(EventType.ERROR, {"error_code": 1}))
        dj = FauxDjango()
        asyncio.run(bridge.envoyer_brut(m, dj, "c", {"id": "m1", "paquet_hex": "14"}))
        self.assertEqual(dj.appels, [("brut_refuse",)])

    def test_autre_refus_en_echec(self):
        m, _, _ = radio(evenement(EventType.ERROR, {"error_code": 6}))
        dj = FauxDjango()
        asyncio.run(bridge.envoyer_brut(m, dj, "c", {"id": "m1", "paquet_hex": "14"}))
        self.assertEqual(dj.appels, [("statut", "m1", "ECHEC")])


class TestEmplacements(unittest.TestCase):
    CLE = bytes(range(16))

    def test_releve_sans_les_cles(self):
        m, _, _ = radio(canaux={1: ("Équipe Les Cuves Pompes\x00\x00", self.CLE), 2: ("", bytes(16))})
        occupes = asyncio.run(bridge.relire_emplacements(m))
        self.assertEqual(occupes, {1: ("Équipe Les Cuves Pompes", hashlib.sha256(self.CLE).hexdigest()[:16])})

    def test_liberation_verifie_la_cle(self):
        empreinte = hashlib.sha256(self.CLE).hexdigest()[:16]
        m, _, effaces = radio(canaux={2: ("orphelin", self.CLE), 3: ("autre", bytes([9] * 16))})
        dj = FauxDjango(a_liberer=[{"canal_idx": 2, "empreinte_cle": empreinte},
                                   {"canal_idx": 3, "empreinte_cle": empreinte}])   # 3 a changé de clé
        bridge_attente, bridge.EMPLACEMENTS_LIBERATION_POLL_SECONDS = bridge.EMPLACEMENTS_LIBERATION_POLL_SECONDS, 0

        async def un_tour():
            vraie_attente = asyncio.sleep

            async def attente(s):
                if s == 30:
                    return
                raise asyncio.CancelledError()
            bridge.asyncio.sleep = attente
            try:
                await bridge.boucle_emplacements(m, dj, "c")
            except asyncio.CancelledError:
                pass
            finally:
                bridge.asyncio.sleep = vraie_attente
        try:
            asyncio.run(un_tour())
        finally:
            bridge.EMPLACEMENTS_LIBERATION_POLL_SECONDS = bridge_attente
        self.assertEqual(effaces, [2])
        self.assertIn(("libere", 2), dj.appels)
        self.assertNotIn(("libere", 3), dj.appels)
        self.assertEqual(dj.appels[0][0], "releve")


if __name__ == "__main__":
    unittest.main()
