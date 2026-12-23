"""Le pont Meshtastic quand le serveur, le broker ou la radio ne répond pas (22/12/2026) : un
message entendu n'est pas perdu, un message impossible à émettre ne retient pas les autres, un
message n'est dit « envoyé » que s'il est parti, et une radio injoignable se voit."""
import asyncio
import json
import os
import shutil
import tempfile
import threading
import time
import unittest

import httpx

os.environ.setdefault("DJANGO_API_URL", "http://exemple.invalide/api")
os.environ.setdefault("DJANGO_BRIDGE_EMAIL", "pont@exemple.invalide")
os.environ.setdefault("DJANGO_BRIDGE_PASSWORD", "x")

from meshtastic.protobuf import mesh_pb2, mqtt_pb2, portnums_pb2  # noqa: E402

import bridge  # noqa: E402
import crypto  # noqa: E402
import stockage_local  # noqa: E402

NOUS = 0x9999
EMETTEUR = 0x1111
PSK = bytes.fromhex("ab" * 16)
COMPAGNON = {"id": "c1", "nom": "Pont", "node_num": NOUS, "chiffrement_supporte": True,
             "topic_racine": "msh/EU_868", "broker_host": "broker.invalide", "broker_port": 1883}


class FauxServeur:
    """Le serveur vu par le pont : en panne, en redémarrage (502) ou en marche."""

    def __init__(self):
        self.etat = "marche"
        self.recus = []
        self.sessions = []

    def repondre(self, requete):
        if self.etat == "panne":
            raise httpx.ConnectError("connexion refusée", request=requete)
        if self.etat == "redemarrage":
            return httpx.Response(502, request=requete)
        corps = json.loads(requete.content or b"{}")
        if requete.url.path.endswith("/token/"):
            self.sessions.append(corps)
            return httpx.Response(200, json={"access": "jeton-d-essai"}, request=requete)
        self.recus.append((requete.url.path, corps))
        return httpx.Response(201, json={}, request=requete)

    def messages(self, chemin):
        return [corps for c, corps in self.recus if c.endswith(chemin)]


def registre(psk=PSK):
    r = bridge.RegistreCanaux()
    r._par_nom = {"Equipe": {"id": "k1", "psk": psk, "principal": True}}
    return r


def enveloppe(texte, packet_id, vers=bridge.BROADCAST_NUM, passerelle="!22222222", en_clair=False, psk=PSK):
    """Ce qu'une passerelle publie sur le broker pour un texte entendu sur le canal « Equipe »."""
    data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.TEXT_MESSAGE_APP, payload=texte.encode("utf-8"))
    paquet = mesh_pb2.MeshPacket()
    setattr(paquet, "from", EMETTEUR)
    paquet.to = vers
    paquet.id = packet_id
    if en_clair:
        paquet.decoded.CopyFrom(data)
    else:
        paquet.encrypted = crypto.chiffrer(psk, packet_id, EMETTEUR, data.SerializeToString())
    env = mqtt_pb2.ServiceEnvelope(channel_id="Equipe", gateway_id=passerelle)
    env.packet.CopyFrom(paquet)
    return type("Msg", (), {"payload": env.SerializeToString(), "topic": "msh/EU_868/2/e/Equipe/" + passerelle})()


class AvecPont(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)
        self.fichier = os.path.join(self.dossier, "entrants.jsonl")
        self.serveur = FauxServeur()

    def pont(self):
        django = bridge.DjangoClient("http://serveur.invalid/api", "pont@example.invalid", "mot-de-passe-d-essai",
                                     fichier_entrants=self.fichier)
        django._client = httpx.AsyncClient(transport=httpx.MockTransport(self.serveur.repondre))
        self.addAsyncCleanup(django._client.aclose)
        return django

    def ecoute_mqtt(self, django, compagnon=COMPAGNON, canaux=None):
        """Le client MQTT du pont, jamais connecté : on lui présente les messages à la main."""
        self.a_planifier = asyncio.Queue()
        client, self.compteurs = bridge.demarrer_mqtt(
            compagnon, canaux or registre(), bridge.TamponContacts(), bridge.TamponLiaisons(), django,
            asyncio.get_running_loop(), self.a_planifier, "11" * 32, connecter=False)
        return client

    async def executer_planifie(self):
        await asyncio.sleep(0)
        while not self.a_planifier.empty():
            await self.a_planifier.get_nowait()


class TestMessageEntenduServeurEnPanne(AvecPont):

    async def test_un_message_de_canal_entendu_pendant_la_panne_est_remis_au_retour(self):
        django = self.pont()
        client = self.ecoute_mqtt(django)
        self.serveur.etat = "panne"
        # Le même paquet relayé par deux passerelles : une seule entrée gardée.
        for passerelle in ("!22222222", "!33333333"):
            client.on_message(client, None, enveloppe("Route coupée à Saugnac", 42, passerelle=passerelle))
        await self.executer_planifie()
        self.assertEqual(len(django.entrants.file), 1)
        self.assertEqual(self.serveur.recus, [])

        self.serveur.etat = "marche"
        self.assertTrue(await django.entrants.vider())
        recus = self.serveur.messages("/messages-canal-meshtastic/")
        self.assertEqual([(m["canal"], m["contact_node_num"], m["contenu"]) for m in recus],
                         [("k1", EMETTEUR, "Route coupée à Saugnac")])
        self.assertEqual(recus[0]["cle_pont"], "canal:k1:00001111:0000002a")
        self.assertEqual(recus[0]["reception"], "PSK")
        self.assertIn("entendu_le", recus[0])
        self.assertEqual(len(django.entrants.file), 0)

    async def test_un_message_direct_entendu_pendant_un_redemarrage_survit_a_l_arret_du_pont(self):
        django = self.pont()
        client = self.ecoute_mqtt(django)
        self.serveur.etat = "redemarrage"
        client.on_message(client, None, enveloppe("Besoin d'aide", 43, vers=NOUS, en_clair=True))
        await self.executer_planifie()
        relance = self.pont()                                  # le pont redémarre, même fichier
        self.assertEqual(len(relance.entrants.file), 1)
        self.serveur.etat = "marche"
        await relance.entrants.vider()
        recus = self.serveur.messages("/messages-meshtastic/")
        self.assertEqual([(m["compagnon"], m["contact_node_num"], m["contenu"]) for m in recus],
                         [("c1", EMETTEUR, "Besoin d'aide")])
        self.assertEqual(recus[0]["cle_pont"], "dm:c1:00001111:0000002b")

    async def test_serveur_en_marche_le_message_part_tout_de_suite_et_une_seule_fois(self):
        django = self.pont()
        client = self.ecoute_mqtt(django)
        for passerelle in ("!22222222", "!33333333"):
            client.on_message(client, None, enveloppe("bonjour", 44, passerelle=passerelle))
        await self.executer_planifie()
        self.assertEqual(len(self.serveur.messages("/messages-canal-meshtastic/")), 1)
        self.assertEqual(len(django.entrants.file), 0)

    async def test_un_paquet_en_clair_sur_un_canal_a_cle_est_transmis_et_signale_une_fois(self):
        """Il n'est pas écarté (une passerelle réglée sans chiffrement MQTT publie ainsi) : le
        serveur reçoit le message avec la mention « CLAIR », le journal le dit une fois."""
        django = self.pont()
        client = self.ecoute_mqtt(django)
        with self.assertLogs("meshtastic-bridge", level="WARNING") as journal:
            for packet_id in (50, 51, 52):
                client.on_message(client, None, enveloppe(f"message {packet_id}", packet_id, en_clair=True))
        await self.executer_planifie()
        recus = self.serveur.messages("/messages-canal-meshtastic/")
        self.assertEqual([m["contenu"] for m in recus], ["message 50", "message 51", "message 52"])
        self.assertEqual({m["reception"] for m in recus}, {"CLAIR"})
        self.assertEqual(len([ligne for ligne in journal.output if "EN CLAIR" in ligne]), 1)

    async def test_le_journal_dit_la_longueur_d_un_message_pas_son_texte(self):
        django = self.pont()
        client = self.ecoute_mqtt(django)
        with self.assertLogs("meshtastic-bridge", level="INFO") as journal:
            client.on_message(client, None, enveloppe("Mme Durand, 12 rue du Pont, sous oxygène", 60))
            client.on_message(client, None, enveloppe("code du portail 4512", 61, vers=NOUS, en_clair=True))
        await self.executer_planifie()
        lignes = " ".join(journal.output)
        self.assertNotIn("Durand", lignes)
        self.assertNotIn("4512", lignes)
        self.assertIn("caractères", lignes)

    async def test_une_cle_de_canal_de_longueur_invalide_ne_fait_pas_une_trace_par_paquet(self):
        django = self.pont()
        client = self.ecoute_mqtt(django, canaux=registre(psk=b"\x01\x02\x03"))
        msg = enveloppe("x", 70)
        with self.assertNoLogs("meshtastic-bridge", level="ERROR"):
            client.on_message(client, None, msg)
        self.assertEqual(self.compteurs.illisibles, 1)

    async def test_l_ouverture_de_session_presente_toujours_le_meme_appareil(self):
        django = self.pont()
        await django.rapporter_etat("c1", "CONNECTE")
        self.assertEqual(self.serveur.sessions[0]["appareil"],
                         bridge.jeton_appareil("pont@example.invalid", "mot-de-passe-d-essai"))
        self.assertGreaterEqual(len(self.serveur.sessions[0]["appareil"]), 32)


class TestCeQuiVientDeLAir(unittest.TestCase):

    def test_un_type_de_paquet_inconnu_de_la_bibliotheque_garde_son_numero(self):
        self.assertEqual(bridge._nom_portnum(portnums_pb2.PortNum.TEXT_MESSAGE_APP), "TEXT_MESSAGE_APP")
        self.assertEqual(bridge._nom_portnum(4242), "PORT_4242")

    def test_un_paquet_d_un_type_inconnu_ne_fait_pas_echouer_le_traitement(self):
        data = mesh_pb2.Data(payload=b"?")
        data.portnum = 4242
        telemetrie = bridge.TamponTelemetrie()
        coro = bridge._traiter_paquet_dechiffre(
            data.SerializeToString(), EMETTEUR, bridge.BROADCAST_NUM, "k1", "Equipe", bridge.TamponContacts(),
            bridge.TamponLiaisons(), None, {"id": "c1", "node_num": NOUS}, boucle=None, tampon_telemetrie=telemetrie)
        self.assertIsNone(coro)
        self.assertEqual([t for _, t in telemetrie.compteurs], ["PORT_4242"])

    def test_une_identite_recue_est_bornee_aux_longueurs_du_serveur(self):
        def identite(cle):
            user = mesh_pb2.User(id="!00001111", long_name="N" * 200, short_name="ABCDEFGH", public_key=cle)
            data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.NODEINFO_APP, payload=user.SerializeToString())
            tampon = bridge.TamponContacts()
            bridge._traiter_paquet_dechiffre(
                data.SerializeToString(), EMETTEUR, bridge.BROADCAST_NUM, "k1", "Equipe", tampon,
                bridge.TamponLiaisons(), None, {"id": "c1", "node_num": NOUS}, boucle=None)
            return tampon.extraire()[0]

        contact = identite(b"\x07" * 32)
        self.assertEqual(len(contact["long_name"]), 40)
        self.assertEqual(len(contact["short_name"]), 4)
        self.assertEqual(contact["public_key_hex"], "07" * 32)
        self.assertFalse(identite(b"\x07" * 500).get("public_key_hex"))     # pas une clé X25519
        self.assertFalse(identite(b"\x07" * 16).get("public_key_hex"))


class TestContactsGardes(unittest.IsolatedAsyncioTestCase):

    def test_un_lot_non_parti_revient_sans_ecraser_ce_qui_a_ete_entendu_depuis(self):
        tampon = bridge.TamponContacts()
        tampon.maj_position(1, 44.1, -0.5)
        tampon.maj_position(2, 44.2, -0.6)
        lot = tampon.extraire()
        tampon.maj_position(1, 45.0, -1.0)                      # entendu pendant la panne
        tampon.remettre(lot)
        contacts = {c["node_num"]: c for c in tampon.extraire()}
        self.assertEqual(set(contacts), {1, 2})
        self.assertEqual(contacts[1]["latitude"], 45.0)
        self.assertEqual(contacts[2]["latitude"], 44.2)

    def test_ce_qui_releve_d_une_panne_du_serveur(self):
        requete = httpx.Request("POST", "http://serveur.invalid/api/compagnons-meshtastic/c1/synchroniser-contacts/")

        def http(statut):
            return httpx.HTTPStatusError("x", request=requete, response=httpx.Response(statut, request=requete))

        self.assertTrue(bridge.serveur_indisponible(httpx.ConnectError("x")))
        self.assertTrue(bridge.serveur_indisponible(http(502)))
        self.assertTrue(bridge.serveur_indisponible(bridge.CentralInjoignable()))
        self.assertFalse(bridge.serveur_indisponible(http(400)))       # lot refusé : le renvoyer ne sert à rien
        self.assertFalse(bridge.serveur_indisponible(ValueError("x")))

    async def test_les_contacts_entendus_pendant_la_panne_partent_au_retour_du_serveur(self):
        partis, panne = [], [True]

        class Django:
            async def synchroniser_contacts(self, compagnon_id, contacts):
                if panne[0]:
                    raise httpx.ConnectError("serveur injoignable")
                partis.extend(contacts)

        tampon = bridge.TamponContacts()
        tampon.maj_position(7, 44.1, -0.5)
        self.addCleanup(setattr, bridge, "CONTACTS_FLUSH_INTERVAL_SECONDS", bridge.CONTACTS_FLUSH_INTERVAL_SECONDS)
        bridge.CONTACTS_FLUSH_INTERVAL_SECONDS = 0.01
        tache = asyncio.create_task(bridge.boucle_flush_contacts(Django(), "c1", tampon, "Pont"))
        with self.assertLogs("meshtastic-bridge", level="WARNING"):
            await asyncio.sleep(0.05)
        panne[0] = False
        await asyncio.sleep(0.05)
        tache.cancel()
        self.assertEqual([c["node_num"] for c in partis], [7])


# ── Envois ─────────────────────────────────────────────────────────────────────────────────

class DjangoEnvoi:
    """Sert les messages sortants tant qu'ils ne sont pas marqués ; le marquage peut échouer."""

    def __init__(self, directs=None, canal=None):
        self.directs, self.canal = list(directs or []), list(canal or [])
        self.statuts = []
        self.etats = []
        self.marquage_en_panne = False

    async def dm_a_envoyer(self, compagnon_id):
        return list(self.directs)

    async def canaux_a_envoyer(self, canal_ids, compagnon_id):
        return list(self.canal)

    async def canaux_avec_cle(self, compagnon_id):
        return [{"id": "canal-emcom", "nom": "Fr_EMCOM"}]

    async def _marquer(self, liste, message_id, statut, erreur):
        if self.marquage_en_panne:
            raise httpx.ConnectError("serveur injoignable")
        self.statuts.append((message_id, statut, erreur))
        liste[:] = [m for m in liste if m["id"] != message_id]

    async def marquer_dm(self, message_id, statut, erreur=None):
        await self._marquer(self.directs, message_id, statut, erreur)

    async def marquer_message_canal(self, message_id, statut, erreur=None):
        await self._marquer(self.canal, message_id, statut, erreur)

    async def rapporter_etat(self, compagnon_id, etat, erreur=None):
        self.etats.append((etat, erreur))

    def __getattr__(self, nom):
        async def rien(*a, **k):
            return []
        return rien


class Broker:
    """Client MQTT d'essai. `muet` : il prend la publication mais le broker ne l'acquitte pas."""

    def __init__(self):
        self.publies = []
        self.muet = False

    def publish(self, topic, charge):
        env = mqtt_pb2.ServiceEnvelope()
        env.ParseFromString(charge)
        broker = self

        class Info:
            def wait_for_publish(self, timeout=None):
                pass

            def is_published(self):
                if not broker.muet:
                    broker.publies.append((topic, env.packet))
                return not broker.muet
        return Info()


def lire_texte(paquet, psk=PSK):
    if paquet.HasField("decoded"):
        return paquet.decoded.payload.decode("utf-8")
    data = mesh_pb2.Data()
    data.ParseFromString(crypto.dechiffrer(psk, paquet.id, getattr(paquet, "from"), bytes(paquet.encrypted)))
    return data.payload.decode("utf-8")


class AvecCycles(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for nom, valeur in (("POLL_INTERVAL_SECONDS", 0.01), ("PUBLICATION_DELAI_S", 0.01),
                            ("MARQUAGES_DUS", stockage_local.MarquagesDus())):
            self.addCleanup(setattr, bridge, nom, getattr(bridge, nom))
            setattr(bridge, nom, valeur)

    async def cycles(self, boucle, pendant=0.1):
        tache = asyncio.create_task(boucle)
        await asyncio.sleep(pendant)
        tache.cancel()
        try:
            await tache
        except BaseException:
            pass


class TestEnvoisMqtt(AvecCycles):

    async def test_un_message_impossible_a_emettre_ne_retient_pas_les_suivants(self):
        """Avant : il restait premier de la file, en attente pour toujours, et plus rien ne
        partait derrière lui."""
        broker = Broker()
        django = DjangoEnvoi(directs=[
            {"id": "m1", "canal": None, "contact_node_num": None, "contenu": "sans destinataire"},
            {"id": "m2", "canal": "k1", "contact_node_num": 0x2222, "contenu": "Rendez-vous à la mairie"},
        ])
        with self.assertLogs("meshtastic-bridge", level="WARNING"):
            await self.cycles(bridge.boucle_envoi_dm(broker, COMPAGNON, registre(), django, "11" * 32))
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ECHEC"), ("m2", "ENVOYE")])
        self.assertIn("Destinataire", django.statuts[0][2])
        self.assertEqual([lire_texte(p) for _, p in broker.publies], ["Rendez-vous à la mairie"])

    async def test_un_message_de_canal_qui_leve_est_marque_en_echec_et_le_suivant_part(self):
        broker = Broker()
        django = DjangoEnvoi(canal=[
            {"id": "m1", "canal": "k1", "contenu": None},                     # illisible
            {"id": "m2", "canal": "k1", "contenu": "Alerte crue"},
        ])
        with self.assertLogs("meshtastic-bridge", level="ERROR"):
            await self.cycles(bridge.boucle_envoi_canaux(broker, COMPAGNON, registre(), django))
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ECHEC"), ("m2", "ENVOYE")])
        self.assertEqual([lire_texte(p) for _, p in broker.publies], ["Alerte crue"])

    async def test_un_broker_qui_n_acquitte_pas_laisse_le_message_en_attente(self):
        """`wait_for_publish` rend la main sans rien dire au bout du délai : sans vérification,
        le message était dit « envoyé » et perdu."""
        broker = Broker()
        broker.muet = True
        django = DjangoEnvoi(directs=[{"id": "m1", "canal": "k1", "contact_node_num": 0x2222, "contenu": "SOS"}],
                             canal=[{"id": "m2", "canal": "k1", "contenu": "Alerte"}])
        with self.assertLogs("meshtastic-bridge", level="WARNING"):
            await self.cycles(bridge.boucle_envoi_dm(broker, COMPAGNON, registre(), django, "11" * 32))
            await self.cycles(bridge.boucle_envoi_canaux(broker, COMPAGNON, registre(), django))
        self.assertEqual(django.statuts, [])
        self.assertEqual(len(django.directs) + len(django.canal), 2)
        broker.muet = False
        await self.cycles(bridge.boucle_envoi_dm(broker, COMPAGNON, registre(), django, "11" * 32))
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ENVOYE")])

    async def test_un_statut_non_rendu_au_serveur_ne_fait_pas_reemettre(self):
        broker = Broker()
        django = DjangoEnvoi(canal=[{"id": "m1", "canal": "k1", "contenu": "Alerte crue"}])
        django.marquage_en_panne = True
        with self.assertLogs("pont-stockage", level="WARNING"):
            await self.cycles(bridge.boucle_envoi_canaux(broker, COMPAGNON, registre(), django))
        self.assertEqual(len(broker.publies), 1)                      # plusieurs cycles, une émission
        django.marquage_en_panne = False
        await self.cycles(bridge.boucle_envoi_canaux(broker, COMPAGNON, registre(), django))
        self.assertEqual(len(broker.publies), 1)
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ENVOYE")])

    async def test_un_message_direct_trop_long_part_en_entier_en_plusieurs_paquets(self):
        broker = Broker()
        texte = " ".join(f"Évacuation du secteur {n} par la départementale {n}." for n in range(12))
        self.assertGreater(len(texte.encode("utf-8")), bridge.TEXTE_MAX_OCTETS)
        django = DjangoEnvoi(directs=[{"id": "m1", "canal": "k1", "contact_node_num": 0x2222, "contenu": texte}])
        await self.cycles(bridge.boucle_envoi_dm(broker, COMPAGNON, registre(), django, "11" * 32))
        morceaux = [lire_texte(p) for _, p in broker.publies]
        self.assertGreater(len(morceaux), 1)
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ENVOYE")])
        self.assertEqual(len({p.id for _, p in broker.publies}), len(morceaux))
        self.assertEqual({p.to for _, p in broker.publies}, {0x2222})
        sans_suffixe = [m.rsplit(" (", 1)[0] for m in morceaux]
        self.assertEqual(" ".join(sans_suffixe), texte)               # rien n'est retiré du message

    def test_decoupage_d_un_texte(self):
        self.assertEqual(bridge.decouper_texte("court"), ["court"])
        self.assertEqual(bridge.decouper_texte(""), [""])
        juste = "é" * 100                                              # 200 octets : tient en un paquet
        self.assertEqual(bridge.decouper_texte(juste), [juste])
        morceaux = bridge.decouper_texte("é" * 500)                    # sans espace, caractères de 2 octets
        self.assertTrue(all(len(m.encode("utf-8")) <= bridge.TEXTE_MAX_OCTETS for m in morceaux))
        self.assertEqual("".join(m.rsplit(" (", 1)[0] for m in morceaux), "é" * 500)
        self.assertTrue(morceaux[0].endswith(f"(1/{len(morceaux)})"))

    def test_l_identifiant_radio_d_un_paquet_est_le_meme_a_chaque_essai(self):
        self.assertEqual(bridge.identifiant_paquet("m1", "Alerte"), bridge.identifiant_paquet("m1", "Alerte"))
        self.assertNotEqual(bridge.identifiant_paquet("m1", "Alerte (1/2)"), bridge.identifiant_paquet("m1", "suite (2/2)"))
        self.assertNotEqual(bridge.identifiant_paquet("m1", "Alerte"), bridge.identifiant_paquet("m2", "Alerte"))
        self.assertTrue(0 < bridge.identifiant_paquet("m1", "Alerte") <= 0xFFFFFFFF)

    def test_ce_qui_releve_de_la_liaison_et_non_du_message(self):
        self.assertTrue(bridge.erreur_de_liaison(bridge.EnvoiDiffere("broker muet")))
        self.assertTrue(bridge.erreur_de_liaison(BrokenPipeError()))
        self.assertTrue(bridge.erreur_de_liaison(Exception("Timed out waiting for connection completion")))
        self.assertFalse(bridge.erreur_de_liaison(Exception("Data payload too big")))
        self.assertFalse(bridge.erreur_de_liaison(bridge.MessageInemettable("x")))


# ── Appareil en liaison directe ────────────────────────────────────────────────────────────

class CanalLocal:
    def __init__(self, index, nom):
        self.index = index
        self.settings = type("S", (), {"name": nom})()


class NoeudLocal:
    def __init__(self):
        self._canaux = [CanalLocal(0, ""), CanalLocal(1, "Fr_EMCOM")]

    def getChannelByName(self, nom):
        return next((c for c in self._canaux if c.settings.name == nom), None)

    def getChannelByChannelIndex(self, index):
        return next((c for c in self._canaux if c.index == index), None)


class Appareil:
    """Un appareil Meshtastic local, sans radio : ce que la bibliothèque expose au pont."""

    def __init__(self, node_num=0x1001):
        self.myInfo = type("I", (), {"my_node_num": node_num})()
        self.localNode = NoeudLocal()
        self.isConnected = threading.Event()
        self.isConnected.set()
        self.envois, self.ferme = [], False
        self.refuse = None                      # fonction(texte) -> exception à lever, ou None

    def getPublicKey(self):
        return None

    def sendText(self, texte, **destination):
        erreur = self.refuse(texte) if self.refuse else None
        if erreur is not None:
            raise erreur
        self.envois.append((texte, destination))

    def close(self):
        self.ferme = True


class AvecAppareil(AvecCycles):
    def setUp(self):
        super().setUp()
        from pubsub import pub
        self.pub = pub
        self.addCleanup(self.desabonner_tout)

    def desabonner_tout(self):
        for sujet in ("meshtastic.receive", "meshtastic.connection.established", "meshtastic.connection.lost"):
            try:
                self.pub.unsubAll(sujet)
            except Exception:                            # sujet jamais créé par cet essai
                pass

    def companion(self, django, appareil, nom="Bureau", construire=None):
        return bridge._executer_compagnon_interface_locale(
            django, {"id": nom, "nom": nom, "node_num": appareil.myInfo.my_node_num},
            construire_interface=construire or (lambda: appareil), libelle_connexion="TCP")


class TestEnvoisAppareil(AvecAppareil):

    async def test_un_texte_que_la_radio_refuse_est_marque_en_echec_et_le_suivant_part(self):
        appareil = Appareil()
        appareil.refuse = lambda texte: Exception("Data payload too big") if texte == "refusé" else None
        django = DjangoEnvoi(directs=[
            {"id": "m1", "contact_node_num": 0x2222, "contenu": "refusé"},
            {"id": "m2", "contact_node_num": 0x2222, "contenu": "Rendez-vous à la mairie"},
        ], canal=[{"id": "c1", "canal": "canal-emcom", "contenu": "Alerte crue"}])
        with self.assertLogs("meshtastic-bridge", level="ERROR"):
            await self.cycles(self.companion(django, appareil), 0.2)
        self.assertEqual(sorted((i, s) for i, s, _ in django.statuts),
                         [("c1", "ENVOYE"), ("m1", "ECHEC"), ("m2", "ENVOYE")])
        self.assertIn(("Rendez-vous à la mairie", {"destinationId": 0x2222}), appareil.envois)
        self.assertIn(("Alerte crue", {"channelIndex": 1}), appareil.envois)

    async def test_un_message_direct_trop_long_est_decoupe_pour_la_radio(self):
        appareil = Appareil()
        texte = " ".join(["Regroupement des équipes au gymnase municipal."] * 8)
        django = DjangoEnvoi(directs=[{"id": "m1", "contact_node_num": 0x2222, "contenu": texte}])
        await self.cycles(self.companion(django, appareil), 0.2)
        self.assertGreater(len(appareil.envois), 1)
        self.assertTrue(all(len(t.encode("utf-8")) <= bridge.TEXTE_MAX_OCTETS for t, _ in appareil.envois))
        self.assertEqual(" ".join(t.rsplit(" (", 1)[0] for t, _ in appareil.envois), texte)
        self.assertEqual([(i, s) for i, s, _ in django.statuts], [("m1", "ENVOYE")])

    async def test_une_liaison_en_cours_de_reouverture_ne_dit_pas_envoye(self):
        """La bibliothèque rouvre seule une liaison TCP coupée et avale ce qu'on lui confie
        pendant ce temps : rien n'est confié, le message reste en attente."""
        appareil = Appareil()
        appareil.socket = None
        django = DjangoEnvoi(directs=[{"id": "m1", "contact_node_num": 0x2222, "contenu": "SOS"}])
        with self.assertLogs("meshtastic-bridge", level="WARNING"):
            await self.cycles(self.companion(django, appareil), 0.15)
        self.assertEqual(appareil.envois, [])
        self.assertEqual(django.statuts, [])
        self.assertEqual(len(django.directs), 1)

    async def test_une_erreur_de_liaison_a_l_envoi_laisse_le_message_en_attente(self):
        appareil = Appareil()
        appareil.refuse = lambda texte: BrokenPipeError("liaison coupée")
        django = DjangoEnvoi(directs=[{"id": "m1", "contact_node_num": 0x2222, "contenu": "SOS"}])
        with self.assertLogs("meshtastic-bridge", level="WARNING"):
            await self.cycles(self.companion(django, appareil), 0.15)
        self.assertEqual(django.statuts, [])

    def test_quand_la_liaison_est_prete(self):
        appareil = Appareil()
        self.assertTrue(bridge.liaison_prete(appareil))
        appareil.myInfo = None                          # configuration pas encore rendue
        self.assertFalse(bridge.liaison_prete(appareil))
        appareil = Appareil()
        appareil.isConnected.clear()
        self.assertFalse(bridge.liaison_prete(appareil))
        appareil = Appareil()
        appareil.socket = None
        self.assertFalse(bridge.liaison_prete(appareil))


class TestDeuxAppareils(AvecAppareil):

    def texte(self, canal=1, texte="Route coupée", packet_id=7):
        return {"from": 0xBEEF, "to": bridge.BROADCAST_NUM, "channel": canal, "id": packet_id,
                "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": texte}}

    async def test_chaque_companion_ne_retient_que_ce_qu_entend_sa_radio(self):
        """Les événements de la bibliothèque sont communs au processus : avec deux radios, le
        message entendu par l'une était enregistré aussi au nom de l'autre."""
        recus = {"A": [], "B": []}

        def django(nom):
            d = DjangoEnvoi()
            d.logger_canal_entrant = lambda canal_id, node_num, contenu, cle=None, reception=None: \
                asyncio.sleep(0, recus[nom].append((contenu, cle, reception)))
            return d

        a, b = Appareil(0x1001), Appareil(0x1002)
        taches = [asyncio.create_task(self.companion(django("A"), a, "A")),
                  asyncio.create_task(self.companion(django("B"), b, "B"))]
        try:
            await asyncio.sleep(0.15)
            self.pub.sendMessage("meshtastic.receive", packet=self.texte(), interface=a)
            await asyncio.sleep(0.1)
        finally:
            for tache in taches:
                tache.cancel()
            await asyncio.gather(*taches, return_exceptions=True)
        self.assertEqual(recus["A"], [("Route coupée", "0000beef:00000007", "APPAREIL")])
        self.assertEqual(recus["B"], [])

    async def test_pendant_son_ouverture_une_radio_ne_donne_pas_son_numero_a_l_autre(self):
        """L'événement « connexion établie » arrive pendant la construction de l'interface,
        avant qu'aucun companion ne la connaisse : il ne doit aller qu'à celui qui l'ouvre."""
        a, b = Appareil(0x1001), Appareil(0x1002)
        b.myInfo = type("I", (), {"my_node_num": 0x7777})()            # numéro réel de la radio B
        directs = {"A": [], "B": []}

        def django(nom):
            d = DjangoEnvoi()
            d.logger_dm_entrant = lambda compagnon_id, canal_id, node_num, contenu, cle=None, reception=None: \
                asyncio.sleep(0, directs[nom].append(contenu))
            return d

        def construire_b():
            self.pub.sendMessage("meshtastic.connection.established", interface=b)
            return b

        tache_a = asyncio.create_task(self.companion(django("A"), a, "A"))
        await asyncio.sleep(0.05)
        tache_b = asyncio.create_task(self.companion(django("B"), b, "B", construire=construire_b))
        try:
            await asyncio.sleep(0.1)
            pour_a = {"from": 0xBEEF, "to": 0x1001, "id": 9, "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "pour A"}}
            self.pub.sendMessage("meshtastic.receive", packet=pour_a, interface=a)
            await asyncio.sleep(0.1)
        finally:
            for tache in (tache_a, tache_b):
                tache.cancel()
            await asyncio.gather(tache_a, tache_b, return_exceptions=True)
        self.assertEqual(directs["A"], ["pour A"])     # A n'a pas pris le numéro de la radio B
        self.assertEqual(directs["B"], [])


    async def test_la_fermeture_d_une_radio_n_arrete_pas_celle_qu_un_autre_companion_ouvre(self):
        """« Liaison perdue » est publié en différé par la bibliothèque : celui d'une interface
        déjà fermée peut arriver pendant qu'un autre companion ouvre la sienne."""
        ancienne, b = Appareil(0x1001), Appareil(0x1002)
        await self.cycles(self.companion(DjangoEnvoi(), ancienne, "A"), 0.05)      # A ouvre puis ferme
        self.assertTrue(ancienne.ferme)

        def construire_b():
            self.pub.sendMessage("meshtastic.connection.lost", interface=ancienne)
            return b

        tache = asyncio.create_task(self.companion(DjangoEnvoi(), b, "B", construire=construire_b))
        await asyncio.sleep(0.1)
        self.assertFalse(tache.done())                   # B n'a pas pris la perte de A pour la sienne
        tache.cancel()
        await asyncio.gather(tache, return_exceptions=True)


class TestEtatRapporte(AvecAppareil):

    async def test_l_ouverture_d_une_radio_lente_ne_fige_pas_le_pont(self):
        appareil = Appareil()
        battements = []

        def construire():
            time.sleep(0.2)                              # la bibliothèque attend l'appareil
            return appareil

        async def battre():
            while True:
                battements.append(time.monotonic())
                await asyncio.sleep(0.01)

        temoin = asyncio.create_task(battre())
        await self.cycles(self.companion(DjangoEnvoi(), appareil, construire=construire), 0.3)
        temoin.cancel()
        ecarts = [b - a for a, b in zip(battements, battements[1:])]
        self.assertLess(max(ecarts), 0.15)               # la boucle a tourné pendant l'ouverture

    async def test_un_companion_arrete_pendant_l_ouverture_referme_la_radio(self):
        appareil = Appareil()

        def construire():
            time.sleep(0.1)
            return appareil

        await self.cycles(self.companion(DjangoEnvoi(), appareil, construire=construire), 0.02)
        await asyncio.sleep(0.2)
        self.assertTrue(appareil.ferme)

    async def test_la_perte_de_liaison_est_rapportee_au_serveur(self):
        appareil = Appareil()
        django = DjangoEnvoi()
        tache = asyncio.create_task(self.companion(django, appareil))
        await asyncio.sleep(0.05)
        self.pub.sendMessage("meshtastic.connection.lost", interface=appareil)
        with self.assertRaises(ExceptionGroup):
            await asyncio.wait_for(tache, 1)
        self.assertIn(("DECONNECTE", None), django.etats)
        self.assertTrue(appareil.ferme)

    async def test_une_liaison_rouverte_sans_configuration_arrete_le_companion(self):
        for nom, valeur in (("LIAISON_SANS_CONFIG_MAX_S", 0), ("LIAISON_VERIFICATION_S", 0.02)):
            self.addCleanup(setattr, bridge, nom, getattr(bridge, nom))
            setattr(bridge, nom, valeur)
        appareil = Appareil()
        tache = asyncio.create_task(self.companion(DjangoEnvoi(), appareil))
        await asyncio.sleep(0.05)
        appareil.myInfo = None                           # la bibliothèque a rouvert la liaison
        with self.assertRaises(ExceptionGroup) as erreur:
            await asyncio.wait_for(tache, 2)
        self.assertTrue(erreur.exception.subgroup(ConnectionError))

    async def test_une_radio_injoignable_est_dite_en_erreur_au_serveur_sans_le_noyer(self):
        """Avant : la fiche restait sur son dernier état, « connectée » pendant toute la panne."""
        self.addCleanup(setattr, bridge, "RECONNECT_DELAY_SECONDS", bridge.RECONNECT_DELAY_SECONDS)
        bridge.RECONNECT_DELAY_SECONDS = 0.01
        essais = []

        async def injoignable(django, compagnon):
            essais.append(1)
            raise ExceptionGroup("tâches", [ConnectionRefusedError("radio éteinte")])

        self.addCleanup(setattr, bridge, "_executer_compagnon_tcp", bridge._executer_compagnon_tcp)
        bridge._executer_compagnon_tcp = injoignable
        django = DjangoEnvoi()
        with self.assertLogs("meshtastic-bridge", level="ERROR"):
            await self.cycles(bridge.demarrer_pour_compagnon(
                django, {"id": "c1", "nom": "Bureau", "connexion_type": "TCP"}), 0.1)
        self.assertGreater(len(essais), 2)
        self.assertEqual(django.etats, [("ERREUR", "radio éteinte")])     # une fois, pas à chaque essai

    async def test_tant_que_le_broker_est_joint_le_pont_redit_connecte(self):
        self.addCleanup(setattr, bridge, "BATTEMENT_INTERVALLE_S", bridge.BATTEMENT_INTERVALLE_S)
        bridge.BATTEMENT_INTERVALLE_S = 0.01
        django = DjangoEnvoi()
        joint = [True]
        client = type("C", (), {"is_connected": lambda self: joint[0]})()
        tache = asyncio.create_task(bridge.boucle_battement_mqtt(django, COMPAGNON, client))
        await asyncio.sleep(0.05)
        nombre = len(django.etats)
        joint[0] = False
        await asyncio.sleep(0.05)
        tache.cancel()
        self.assertGreaterEqual(nombre, 2)
        self.assertEqual(set(django.etats), {("CONNECTE", None)})
        self.assertLessEqual(len(django.etats), nombre + 1)                # plus rien une fois le broker perdu


if __name__ == "__main__":
    unittest.main()
