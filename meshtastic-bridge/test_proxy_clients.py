"""Qui peut parler à la radio par le proxy, ce qui arrive à un client qui ne lit plus, et ce
que voient les clients quand la radio n'est plus là (22/12/2026)."""
import asyncio
import os
import unittest

os.environ.setdefault("MESHTASTIC_TCP_HOST", "127.0.0.1")
os.environ.setdefault("PROXY_MDNS_ANNONCE", "false")

from meshtastic.protobuf import mesh_pb2  # noqa: E402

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
        self.ecrit, self.ferme = b"", False
        self.transport = FauxTransport()

    def get_extra_info(self, cle):
        return (self.ip, 4242) if cle == "peername" else None

    def write(self, octets):
        self.ecrit += octets

    async def drain(self):
        if self.endormi:
            await asyncio.Event().wait()

    def close(self):
        self.ferme = True


def texte_a_emettre():
    demande = mesh_pb2.ToRadio()
    demande.packet.decoded.payload = b"Evacuation du quartier"
    return demande.SerializeToString()


def paquet_recu():
    recu = mesh_pb2.FromRadio()
    recu.packet.decoded.payload = b"bonjour"
    return recu.SerializeToString()


class TestClientsAdmis(unittest.TestCase):

    def test_sans_liste_tout_le_monde_passe_comme_avant(self):
        self.assertIsNone(proxy.lire_clients_autorises(""))
        self.assertTrue(proxy.client_autorise("172.16.1.77", None))

    def test_adresses_et_reseaux_et_la_machine_du_proxy(self):
        reseaux = proxy.lire_clients_autorises("172.16.1.124, 172.18.0.0/16")
        self.assertTrue(proxy.client_autorise("172.16.1.124", reseaux))
        self.assertTrue(proxy.client_autorise("172.18.4.9", reseaux))
        self.assertTrue(proxy.client_autorise("127.0.0.1", reseaux))
        self.assertFalse(proxy.client_autorise("172.16.1.77", reseaux))
        self.assertFalse(proxy.client_autorise(None, reseaux))

    def test_une_entree_illisible_ne_fait_pas_tout_ouvrir(self):
        with self.assertLogs("meshtastic-proxy", level="ERROR"):
            reseaux = proxy.lire_clients_autorises("le-nas")
        self.assertEqual(reseaux, [])
        self.assertFalse(proxy.client_autorise("172.16.1.77", reseaux))


class TestProxy(unittest.IsolatedAsyncioTestCase):

    def regler(self, nom, valeur):
        self.addCleanup(setattr, proxy, nom, getattr(proxy, nom))
        setattr(proxy, nom, valeur)

    async def test_un_client_hors_liste_est_refuse_avant_d_atteindre_la_radio(self):
        self.regler("CLIENTS_AUTORISES", proxy.lire_clients_autorises("172.16.1.124"))
        p = proxy.ProxyMeshtastic()
        radio = FauxClient("radio")
        p.upstream_writer = radio
        intrus = FauxClient("172.16.1.77")
        lecteur = asyncio.StreamReader()
        lecteur.feed_data(proxy._encadrer(texte_a_emettre()))
        lecteur.feed_eof()
        with self.assertLogs("meshtastic-proxy", level="WARNING"):
            await p._gerer_client(lecteur, intrus)
        self.assertTrue(intrus.ferme)
        self.assertEqual(radio.ecrit, b"")
        self.assertEqual(p.clients, set())

    async def test_un_client_qui_ne_lit_plus_est_coupe_sans_retenir_les_autres(self):
        self.regler("DELAI_ECRITURE_CLIENT_S", 0.05)
        p = proxy.ProxyMeshtastic()
        endormi, eveille = FauxClient(endormi=True), FauxClient()
        p.clients = {endormi, eveille}
        with self.assertLogs("meshtastic-proxy", level="WARNING"):
            await asyncio.wait_for(p._router_depuis_upstream(paquet_recu()), 1)
        self.assertTrue(eveille.ecrit)
        self.assertTrue(endormi.transport.coupe)
        self.assertEqual(p.clients, {eveille})

    async def test_sans_radio_un_envoi_coupe_le_client_au_lieu_d_etre_avale(self):
        """Avalé en silence, le texte était dit « envoyé » par le pont et perdu."""
        p = proxy.ProxyMeshtastic()
        client = FauxClient()
        p.clients = {client}
        with self.assertLogs("meshtastic-proxy", level="WARNING"):
            await p._traiter_trame_client(client, texte_a_emettre())
        self.assertTrue(client.transport.coupe)
        self.assertEqual(p.clients, set())

    async def test_sans_radio_une_nouvelle_connexion_est_refusee_et_dite_une_fois(self):
        p = proxy.ProxyMeshtastic()
        with self.assertLogs("meshtastic-proxy", level="WARNING") as journal:
            for _ in range(3):
                client = FauxClient()
                await p._gerer_client(asyncio.StreamReader(), client)
                self.assertTrue(client.ferme)
        self.assertEqual(len(journal.output), 1)
        self.assertEqual(p._refus_sans_radio, 3)

    async def test_la_perte_de_la_radio_coupe_tous_les_clients(self):
        p = proxy.ProxyMeshtastic()
        a, b = FauxClient(), FauxClient()
        p.clients = {a, b}
        with self.assertLogs("meshtastic-proxy", level="WARNING"):
            p._couper_tous("nœud réel perdu")
        self.assertTrue(a.transport.coupe and b.transport.coupe)
        self.assertEqual(p.clients, set())


if __name__ == "__main__":
    unittest.main()
