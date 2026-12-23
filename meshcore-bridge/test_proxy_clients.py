"""Qui peut parler à la radio par le proxy, et ce qui arrive à un client qui ne lit plus
(22/12/2026)."""
import asyncio
import os
import unittest

os.environ.setdefault("MESHCORE_TCP_HOST", "127.0.0.1")
os.environ.setdefault("PROXY_MDNS_ANNONCE", "false")

import proxy  # noqa: E402


class FauxTransport:
    def __init__(self):
        self.coupe = False

    def abort(self):
        self.coupe = True


class FauxClient:
    """Un client du proxy. `endormi` : sa connexion reste ouverte mais il ne lit plus."""

    def __init__(self, ip="172.16.1.33", endormi=False):
        self.ip, self.endormi = ip, endormi
        self.trames, self.ferme = [], False
        self.transport = FauxTransport()

    def get_extra_info(self, cle):
        return (self.ip, 4242) if cle == "peername" else None

    def write(self, trame):
        self.trames.append(trame)

    async def drain(self):
        if self.endormi:
            await asyncio.Event().wait()

    def close(self):
        self.ferme = True


class TestClientsAdmis(unittest.TestCase):

    def test_sans_liste_tout_le_monde_passe_comme_avant(self):
        self.assertIsNone(proxy.lire_clients_autorises(""))
        self.assertIsNone(proxy.lire_clients_autorises("  "))
        self.assertTrue(proxy.client_autorise("172.16.1.77", None))

    def test_adresses_et_reseaux(self):
        reseaux = proxy.lire_clients_autorises("172.16.1.124, 172.18.0.0/16 ,")
        self.assertTrue(proxy.client_autorise("172.16.1.124", reseaux))
        self.assertTrue(proxy.client_autorise("172.18.4.9", reseaux))
        self.assertFalse(proxy.client_autorise("172.16.1.77", reseaux))
        self.assertFalse(proxy.client_autorise("172.19.0.1", reseaux))

    def test_la_machine_du_proxy_est_toujours_admise(self):
        reseaux = proxy.lire_clients_autorises("172.16.1.124")
        self.assertTrue(proxy.client_autorise("127.0.0.1", reseaux))
        self.assertTrue(proxy.client_autorise("::1", reseaux))
        self.assertTrue(proxy.client_autorise("::ffff:172.16.1.124", reseaux))   # IPv4 vue en IPv6

    def test_une_entree_illisible_ne_fait_pas_tout_ouvrir(self):
        with self.assertLogs("meshcore-proxy", level="ERROR"):
            reseaux = proxy.lire_clients_autorises("le-nas")
        self.assertEqual(reseaux, [])
        self.assertFalse(proxy.client_autorise("172.16.1.77", reseaux))
        self.assertTrue(proxy.client_autorise("127.0.0.1", reseaux))

    def test_une_adresse_illisible_est_refusee(self):
        reseaux = proxy.lire_clients_autorises("172.16.1.124")
        self.assertFalse(proxy.client_autorise(None, reseaux))
        self.assertFalse(proxy.client_autorise("pas-une-adresse", reseaux))


class TestProxy(unittest.IsolatedAsyncioTestCase):

    def regler(self, nom, valeur):
        self.addCleanup(setattr, proxy, nom, getattr(proxy, nom))
        setattr(proxy, nom, valeur)

    async def test_un_client_hors_liste_est_refuse_avant_d_atteindre_la_radio(self):
        self.regler("CLIENTS_AUTORISES", proxy.lire_clients_autorises("172.16.1.124"))
        p = proxy.ProxyMeshCore()
        radio = FauxClient("radio")
        p.upstream_writer = radio
        intrus = FauxClient("172.16.1.77")
        lecteur = asyncio.StreamReader()
        lecteur.feed_data(b"\x3c\x01\x00\x14")              # une commande, jamais lue
        lecteur.feed_eof()
        with self.assertLogs("meshcore-proxy", level="WARNING"):
            await p._gerer_client(lecteur, intrus)
        self.assertTrue(intrus.ferme)
        self.assertEqual(radio.trames, [])
        self.assertEqual(p.clients, set())

    async def test_un_client_qui_ne_lit_plus_est_coupe_sans_retenir_les_autres(self):
        self.regler("DELAI_ECRITURE_CLIENT_S", 0.05)
        p = proxy.ProxyMeshCore()
        endormi, eveille = FauxClient(endormi=True), FauxClient()
        p.clients = {endormi, eveille}
        annonce = bytes([0x80]) + b"annonce"                 # notification diffusée à tous
        with self.assertLogs("meshcore-proxy", level="WARNING"):
            await asyncio.wait_for(p._router_depuis_upstream(annonce), 1)
        self.assertEqual(len(eveille.trames), 1)
        self.assertTrue(endormi.transport.coupe)
        self.assertEqual(p.clients, {eveille})
        # La lecture de la radio continue : la trame suivante arrive sans délai.
        await asyncio.wait_for(p._router_depuis_upstream(annonce), 0.04)
        self.assertEqual(len(eveille.trames), 2)


if __name__ == "__main__":
    unittest.main()
