"""Le pont MeshCore quand le serveur ou la radio ne répond pas (22/12/2026) : un message entendu
n'est pas perdu, un message émis n'est pas émis deux fois, une radio muette se voit."""
import asyncio
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import httpx

os.environ.setdefault("DJANGO_API_URL", "http://localhost:8000/api")
os.environ.setdefault("COMPAGNON_ID", "00000000-0000-0000-0000-000000000000")
os.environ.setdefault("DJANGO_BRIDGE_EMAIL", "pont-essai@example.invalid")
os.environ.setdefault("DJANGO_BRIDGE_PASSWORD", "valeur-d-essai")

import bridge  # noqa: E402
import stockage_local  # noqa: E402
from meshcore import EventType  # noqa: E402


class FauxServeur:
    """Le serveur vu par le pont : en panne (connexion refusée), en redémarrage (502) ou en
    marche. Garde ce qu'il a accepté."""

    def __init__(self):
        self.etat = "marche"
        self.recus = []            # (chemin, corps) acceptés
        self.sessions = []         # corps des ouvertures de session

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
        self.addAsyncCleanup(django.aclose)
        return django

    def ecouteurs(self, django, idx_map=None, virtuels=None):
        recus = {}
        meshcore = SimpleNamespace(subscribe=lambda genre, fonction: recus.__setitem__(genre, fonction))
        bridge.enregistrer_ecouteurs(meshcore, django, "c1", asyncio.Event(), idx_map or {}, {}, virtuels or {})
        return recus

    def messages(self, chemin):
        return [corps for c, corps in self.serveur.recus if c.endswith(chemin)]


def message_canal(texte="Léa: route coupée", horodatage=1764000000, idx=3):
    return SimpleNamespace(payload={"channel_idx": idx, "text": texte, "sender_timestamp": horodatage})


def paquet_decode(texte="Léa: route coupée", chemin="", horodatage=1764000000):
    return SimpleNamespace(payload={"chan_hash": "ab", "message": texte, "sender_timestamp": horodatage, "path": chemin},
                           attributes={"payload_type": 5})


class TestMessageEntenduServeurEnPanne(AvecPont):

    async def test_un_message_de_canal_entendu_pendant_la_panne_est_remis_au_retour(self):
        django = self.pont()
        ecouteurs = self.ecouteurs(django, virtuels={"ab": "canal-1"})
        self.serveur.etat = "panne"
        # Le même message par trois relais : une seule entrée gardée, aucune exception.
        for chemin in ("", "a1", "a1b2"):
            await ecouteurs[EventType.RX_LOG_DATA](paquet_decode(chemin=chemin))
        self.assertEqual(len(django.entrants.file), 1)
        self.assertEqual(self.serveur.recus, [])
        # Une copie tardive, toujours pendant la panne, ne l'efface pas et ne le double pas.
        await ecouteurs[EventType.RX_LOG_DATA](paquet_decode(chemin="c3"))
        self.assertEqual(len(django.entrants.file), 1)

        self.serveur.etat = "marche"
        self.assertTrue(await django.entrants.vider())
        recus = self.messages("/messages-canal-meshcore/")
        self.assertEqual([m["contenu"] for m in recus], ["Léa: route coupée"])
        self.assertEqual(recus[0]["canal"], "canal-1")
        self.assertEqual(recus[0]["cle_radio"], bridge.cle_radio(1764000000, "Léa: route coupée"))
        self.assertEqual(recus[0]["cle_pont"], "canal:canal-1:" + recus[0]["cle_radio"])
        self.assertIn("entendu_le", recus[0])
        self.assertEqual(len(django.entrants.file), 0)

    async def test_un_message_direct_entendu_pendant_un_redemarrage_est_remis(self):
        django = self.pont()
        ecouteurs = self.ecouteurs(django)
        self.serveur.etat = "redemarrage"                      # 502 du frontal
        await ecouteurs[EventType.CONTACT_MSG_RECV](SimpleNamespace(payload={
            "pubkey_prefix": "a1b2c3d4e5f6", "text": "Besoin d'aide rue du Pont", "sender_timestamp": 1764000100}))
        self.assertEqual(len(django.entrants.file), 1)
        self.serveur.etat = "marche"
        await django.entrants.vider()
        recus = self.messages("/messages-meshcore/")
        self.assertEqual([(m["contact_pubkey_hex"], m["contenu"], m["direction"]) for m in recus],
                         [("a1b2c3d4e5f6", "Besoin d'aide rue du Pont", "ENTRANT")])

    async def test_le_message_survit_a_l_arret_du_pont_pendant_la_panne(self):
        django = self.pont()
        ecouteurs = self.ecouteurs(django, idx_map={3: "canal-3"})
        self.serveur.etat = "panne"
        await ecouteurs[EventType.CHANNEL_MSG_RECV](message_canal())
        # Le pont est arrêté puis relancé : nouveau client, même fichier.
        relance = self.pont()
        self.assertEqual(len(relance.entrants.file), 1)
        self.serveur.etat = "marche"
        await relance.entrants.vider()
        self.assertEqual([m["contenu"] for m in self.messages("/messages-canal-meshcore/")], ["Léa: route coupée"])

    async def test_serveur_en_marche_le_message_part_tout_de_suite_et_une_seule_fois(self):
        django = self.pont()
        ecouteurs = self.ecouteurs(django, idx_map={3: "canal-3"})
        await ecouteurs[EventType.CHANNEL_MSG_RECV](message_canal())
        await ecouteurs[EventType.CHANNEL_MSG_RECV](message_canal())       # sa copie
        self.assertEqual(len(self.messages("/messages-canal-meshcore/")), 1)
        self.assertEqual(len(django.entrants.file), 0)

    async def test_un_message_ni_remis_ni_garde_laisse_passer_sa_copie(self):
        """Si le message n'a pu être confié à personne, la marque « déjà vu » est retirée."""
        confies = []

        class DjangoCasse:
            def logger_message_canal_entrant(self, canal_id, contenu, cle_radio=None):
                confies.append(contenu)
                if len(confies) == 1:
                    raise OSError("plus de mémoire")
                return asyncio.sleep(0)

        ecouteurs = self.ecouteurs(DjangoCasse(), virtuels={"ab": "canal-1"})
        with self.assertLogs("meshcore-bridge", level="ERROR"):
            await ecouteurs[EventType.RX_LOG_DATA](paquet_decode(chemin=""))
        await ecouteurs[EventType.RX_LOG_DATA](paquet_decode(chemin="a1"))
        self.assertEqual(len(confies), 2)

    async def test_l_ouverture_de_session_presente_toujours_le_meme_appareil(self):
        django = self.pont()
        await django.rapporter_etat("c1", "CONNECTE")
        self.assertEqual(self.serveur.sessions[0]["appareil"],
                         bridge.jeton_appareil("pont@example.invalid", "mot-de-passe-d-essai"))
        self.assertGreaterEqual(len(self.serveur.sessions[0]["appareil"]), 32)
        self.assertNotIn("mot-de-passe-d-essai", self.serveur.sessions[0]["appareil"])
        self.assertNotEqual(bridge.jeton_appareil("a@example.invalid", "x"), bridge.jeton_appareil("b@example.invalid", "x"))


class DjangoEnvoi:
    """Sert les messages sortants tant qu'ils ne sont pas marqués ; le marquage peut échouer."""

    def __init__(self, directs=None, canal=None):
        self.directs, self.canal = list(directs or []), list(canal or [])
        self.statuts = []
        self.marquage_en_panne = False

    async def messages_a_envoyer(self, compagnon_id):
        return list(self.directs)

    async def messages_canal_a_envoyer(self, compagnon_id):
        return list(self.canal)

    async def _marquer(self, liste, message_id, statut, erreur):
        if self.marquage_en_panne:
            raise httpx.ConnectError("serveur injoignable")
        self.statuts.append((message_id, statut))
        liste[:] = [m for m in liste if m["id"] != message_id]

    async def marquer_message(self, message_id, statut, erreur=None):
        await self._marquer(self.directs, message_id, statut, erreur)

    async def marquer_message_canal(self, message_id, statut, erreur=None):
        await self._marquer(self.canal, message_id, statut, erreur)

    async def signaler_brut_refuse(self, compagnon_id):
        pass


class TestEmisUneSeuleFois(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.ancien = bridge.POLL_INTERVAL_SECONDS
        bridge.POLL_INTERVAL_SECONDS = 0.01
        self.addCleanup(setattr, bridge, "POLL_INTERVAL_SECONDS", self.ancien)

    async def cycles(self, boucle, pendant=0.08):
        tache = asyncio.create_task(boucle)
        await asyncio.sleep(pendant)
        tache.cancel()

    async def test_un_message_direct_dont_le_statut_n_est_pas_parti_n_est_pas_reemis(self):
        emis = []

        async def send_msg_with_retry(pubkey, contenu, max_attempts=None):
            emis.append(contenu)
            return SimpleNamespace(type=EventType.MSG_SENT, payload={})

        radio = SimpleNamespace(commands=SimpleNamespace(send_msg_with_retry=send_msg_with_retry))
        django = DjangoEnvoi(directs=[{"id": "m1", "contact_pubkey_hex": "ab", "contenu": "Évacuez le quartier"}])
        django.marquage_en_panne = True
        dus = stockage_local.MarquagesDus()
        await self.cycles(bridge.boucle_envoi(radio, django, "c1", dus))
        self.assertEqual(emis, ["Évacuez le quartier"])                # plusieurs cycles, une émission
        django.marquage_en_panne = False
        await self.cycles(bridge.boucle_envoi(radio, django, "c1", dus))
        self.assertEqual(emis, ["Évacuez le quartier"])
        self.assertEqual(django.statuts, [("m1", "ENVOYE")])

    async def test_un_message_de_canal_dont_le_statut_n_est_pas_parti_n_est_pas_reemis(self):
        emis = []

        async def send_chan_msg(idx, contenu):
            emis.append((idx, contenu))
            return SimpleNamespace(type=EventType.OK, payload={})

        async def send_raw_packet(paquet, priority=0):
            emis.append(("brut", paquet))
            return SimpleNamespace(type=EventType.OK, payload={})

        radio = SimpleNamespace(commands=SimpleNamespace(send_chan_msg=send_chan_msg, send_raw_packet=send_raw_packet))
        django = DjangoEnvoi(canal=[{"id": "m1", "canal_idx": 2, "contenu": "Alerte crue (1/2)"},
                                    {"id": "m1", "canal_idx": 2, "contenu": "suite (2/2)"},
                                    {"id": "m2", "paquet_hex": "14aabb"}])
        django.marquage_en_panne = True
        dus = stockage_local.MarquagesDus()
        await self.cycles(bridge.boucle_envoi_canaux(radio, django, "c1", dus))
        self.assertEqual(emis, [(2, "Alerte crue (1/2)"), (2, "suite (2/2)"), ("brut", "14aabb")])
        django.marquage_en_panne = False
        await self.cycles(bridge.boucle_envoi_canaux(radio, django, "c1", dus))
        self.assertEqual(len(emis), 3)
        self.assertEqual(sorted(set(django.statuts)), [("m1", "ENVOYE"), ("m2", "ENVOYE")])


class TestBattement(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        for nom, valeur in (("BATTEMENT_INTERVALLE_S", 0.01), ("BATTEMENT_ECHECS_AVANT_REPRISE", 3)):
            self.addCleanup(setattr, bridge, nom, getattr(bridge, nom))
            setattr(bridge, nom, valeur)

    def radio(self, reponses):
        async def get_time():
            reponse = reponses.pop(0) if len(reponses) > 1 else reponses[0]
            if isinstance(reponse, Exception):
                raise reponse
            return reponse
        return SimpleNamespace(commands=SimpleNamespace(get_time=get_time))

    async def test_tant_que_la_radio_repond_le_pont_redit_connecte(self):
        etats = []

        class Django:
            async def rapporter_etat(self, compagnon_id, etat, pubkey_hex=None, erreur=None):
                etats.append((etat, pubkey_hex))

        deconnecte = asyncio.Event()
        radio = self.radio([SimpleNamespace(type=EventType.CURRENT_TIME, payload={"time": 1})])
        tache = asyncio.create_task(bridge.boucle_battement(radio, Django(), "c1", deconnecte, "cle"))
        await asyncio.sleep(0.08)
        tache.cancel()
        self.assertGreaterEqual(len(etats), 2)
        self.assertEqual(set(etats), {("CONNECTE", "cle")})
        self.assertFalse(deconnecte.is_set())

    async def test_une_radio_muette_fait_rouvrir_la_session(self):
        etats = []

        class Django:
            async def rapporter_etat(self, compagnon_id, etat, pubkey_hex=None, erreur=None):
                etats.append(etat)

        deconnecte = asyncio.Event()
        # L'erreur que la bibliothèque fabrique au bout de son délai n'a pas de code.
        radio = self.radio([SimpleNamespace(type=EventType.ERROR, payload={"reason": "no_event_received"})])
        with self.assertLogs("meshcore-bridge", level="WARNING"):
            await asyncio.wait_for(bridge.boucle_battement(radio, Django(), "c1", deconnecte), 2)
        self.assertTrue(deconnecte.is_set())
        self.assertEqual(etats, ["ERREUR"])

    async def test_un_silence_passager_ne_rouvre_rien_et_le_serveur_en_panne_non_plus(self):
        class Django:
            async def rapporter_etat(self, compagnon_id, etat, pubkey_hex=None, erreur=None):
                raise httpx.ConnectError("serveur injoignable")

        deconnecte = asyncio.Event()
        radio = self.radio([None, RuntimeError("liaison occupée"),
                            SimpleNamespace(type=EventType.ERROR, payload={"error_code": 2})])
        tache = asyncio.create_task(bridge.boucle_battement(radio, Django(), "c1", deconnecte))
        with self.assertLogs("meshcore-bridge", level="WARNING"):
            await asyncio.sleep(0.1)
        tache.cancel()
        self.assertFalse(deconnecte.is_set())        # un refus de la radio est une réponse

    def test_ce_qui_compte_comme_une_reponse_de_la_radio(self):
        self.assertFalse(bridge.radio_a_repondu(None))
        self.assertFalse(bridge.radio_a_repondu(SimpleNamespace(type=EventType.ERROR, payload={"reason": "timeout"})))
        self.assertTrue(bridge.radio_a_repondu(SimpleNamespace(type=EventType.ERROR, payload={"error_code": 1})))
        self.assertTrue(bridge.radio_a_repondu(SimpleNamespace(type=EventType.OK, payload={})))


class TestSessionSansRadio(unittest.IsolatedAsyncioTestCase):

    async def test_une_radio_qui_ne_repond_pas_a_l_ouverture_est_rapportee_en_erreur(self):
        etats = []

        class Django:
            async def lire_compagnon(self, i):
                return None

            async def lister_compagnons(self):
                return []

            async def rapporter_etat(self, compagnon_id, etat, pubkey_hex=None, erreur=None):
                etats.append((etat, erreur))

        async def aucune_radio(params=None):
            return None                                   # ce que rend la bibliothèque

        for nom, valeur in (("connecter_meshcore", aucune_radio), ("COMPAGNON_ID", "c1"),
                            ("_DERNIERE_FICHE", {"fiche": None})):
            self.addCleanup(setattr, bridge, nom, getattr(bridge, nom))
            setattr(bridge, nom, valeur)
        with self.assertLogs("meshcore-bridge", level="ERROR"):
            await bridge.executer_une_session(Django())
        self.assertEqual(etats, [("ERREUR", "la radio ne répond pas")])


if __name__ == "__main__":
    unittest.main()
