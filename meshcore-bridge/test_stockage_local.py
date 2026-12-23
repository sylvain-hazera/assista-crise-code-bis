"""File durable des messages entendus, rejeu, marquages dus et signe de vie (stockage_local.py).

Le même fichier d'essais existe dans meshcore-bridge/ et meshtastic-bridge/, comme le module."""
import asyncio
import json
import os
import shutil
import tempfile
import unittest

import httpx

import stockage_local
from stockage_local import FileEntrants, MarquagesDus, Remise


def erreur_http(statut, chemin="/api/messages-mesh/"):
    requete = httpx.Request("POST", f"http://serveur.invalid{chemin}")
    return httpx.HTTPStatusError(str(statut), request=requete, response=httpx.Response(statut, request=requete))


class Serveur:
    """Un serveur d'essai : répond selon `panne` (None = accepte), garde ce qu'il a accepté."""

    def __init__(self):
        self.panne = None
        self.acceptes = []
        self.presentes = []

    async def poster(self, chemin, corps):
        self.presentes.append(corps)
        panne = self.panne(corps) if callable(self.panne) else self.panne
        if panne is not None:
            raise panne
        self.acceptes.append((chemin, corps))


class AvecDossier(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)
        self.chemin = os.path.join(self.dossier, "sous-dossier", "entrants.jsonl")


class TestFileEntrants(AvecDossier):

    def test_un_message_depose_est_retrouve_apres_un_redemarrage(self):
        file = FileEntrants(self.chemin)
        file.deposer("/messages-mesh/", {"contenu": "Route coupée à Saugnac"}, cle="dm:ab:1")
        file.deposer("/messages-canal-mesh/", {"contenu": "second"})
        relue = FileEntrants(self.chemin)                     # le pont redémarre
        self.assertEqual([e["corps"]["contenu"] for e in relue.en_attente()], ["Route coupée à Saugnac", "second"])
        self.assertTrue(relue.attend("dm:ab:1"))

    def test_un_message_remis_ne_revient_pas_et_le_fichier_se_vide(self):
        file = FileEntrants(self.chemin)
        premier = file.deposer("/a/", {"contenu": "un"})
        second = file.deposer("/a/", {"contenu": "deux"})
        file.retirer(premier["id"])
        self.assertEqual([e["corps"]["contenu"] for e in FileEntrants(self.chemin).en_attente()], ["deux"])
        file.retirer(second["id"])
        self.assertEqual(len(FileEntrants(self.chemin)), 0)
        with open(self.chemin, encoding="utf-8") as journal:
            self.assertEqual(journal.read(), "")              # plus aucun texte sur le disque

    def test_le_fichier_n_est_lisible_que_par_le_compte_du_pont(self):
        FileEntrants(self.chemin).deposer("/a/", {"contenu": "x"})
        self.assertEqual(os.stat(self.chemin).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.dirname(self.chemin)).st_mode & 0o777, 0o700)

    def test_une_derniere_ligne_coupee_ne_perd_pas_les_autres(self):
        FileEntrants(self.chemin).deposer("/a/", {"contenu": "entier"})
        with open(self.chemin, "a", encoding="utf-8") as journal:
            journal.write('{"id": "abc", "chemin": "/a/", "corps": {"conte')      # arrêt brutal
        self.assertEqual([e["corps"]["contenu"] for e in FileEntrants(self.chemin).en_attente()], ["entier"])

    def test_la_copie_d_un_message_en_attente_n_est_pas_gardee_deux_fois(self):
        file = FileEntrants(self.chemin)
        self.assertIsNotNone(file.deposer("/a/", {"contenu": "x"}, cle="canal:1:k"))
        self.assertIsNone(file.deposer("/a/", {"contenu": "x"}, cle="canal:1:k"))
        self.assertEqual(len(file), 1)
        file.retirer(file.en_attente()[0]["id"])
        self.assertFalse(file.attend("canal:1:k"))

    def test_au_dela_du_plafond_le_plus_ancien_tombe(self):
        file = FileEntrants(self.chemin, plafond=2)
        for texte in ("un", "deux", "trois"):
            file.deposer("/a/", {"contenu": texte})
        self.assertEqual([e["corps"]["contenu"] for e in FileEntrants(self.chemin).en_attente()], ["deux", "trois"])

    def test_un_message_trop_ancien_est_rendu_puis_oublie(self):
        temps = [1000.0]
        file = FileEntrants(self.chemin, age_max_s=60, horloge=lambda: temps[0])
        file.deposer("/a/", {"contenu": "vieux"})
        temps[0] = 1050.0
        file.deposer("/a/", {"contenu": "récent"})
        temps[0] = 1070.0
        self.assertEqual([e["corps"]["contenu"] for e in file.perimees()], ["vieux"])
        self.assertEqual([e["corps"]["contenu"] for e in file.en_attente()], ["récent"])

    def test_sans_fichier_ou_dossier_interdit_la_file_continue_en_memoire(self):
        self.assertEqual(len(FileEntrants(None)), 0)
        file = FileEntrants("/proc/dossier-impossible/entrants.jsonl")
        with self.assertLogs("pont-stockage", level="ERROR"):
            file.deposer("/a/", {"contenu": "gardé quand même"})
        self.assertEqual(len(file), 1)

    def test_le_journal_est_une_ligne_json_par_depot(self):
        file = FileEntrants(self.chemin)
        file.deposer("/a/", {"contenu": "é"}, cle="k")
        with open(self.chemin, encoding="utf-8") as journal:
            ligne = json.loads(journal.readline())
        self.assertEqual((ligne["chemin"], ligne["corps"], ligne["cle"]), ("/a/", {"contenu": "é"}, "k"))


class TestRemise(AvecDossier, unittest.IsolatedAsyncioTestCase):

    def remise(self, serveur, **kw):
        self.temps = [0.0]
        return Remise(FileEntrants(self.chemin), serveur.poster, horloge=lambda: self.temps[0], **kw)

    async def test_serveur_en_panne_le_message_est_garde_puis_remis_une_seule_fois(self):
        serveur = Serveur()
        serveur.panne = httpx.ConnectError("serveur en redéploiement")
        remise = self.remise(serveur)
        await remise.confier("/messages-mesh/", {"contenu": "SOS"}, cle="dm:ab:1")   # ne lève pas
        self.assertEqual(len(remise.file), 1)
        self.assertTrue(remise.attend("dm:ab:1"))
        serveur.panne = None
        self.assertTrue(await remise.vider())
        self.assertTrue(await remise.vider())
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["SOS"])
        self.assertEqual(len(remise.file), 0)

    async def test_la_file_d_un_pont_arrete_pendant_la_panne_est_rejouee_au_redemarrage(self):
        serveur = Serveur()
        serveur.panne = erreur_http(503)
        await self.remise(serveur).confier("/messages-mesh/", {"contenu": "entendu avant l'arrêt"})
        serveur.panne = None
        relancee = self.remise(serveur)                       # nouveau processus, même fichier
        self.assertTrue(await relancee.vider())
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["entendu avant l'arrêt"])

    async def test_chaque_essai_porte_la_meme_cle_et_l_heure_d_ecoute(self):
        serveur = Serveur()
        serveur.panne = httpx.ReadTimeout("réponse perdue")
        remise = self.remise(serveur)
        await remise.confier("/messages-mesh/", {"contenu": "x"}, cle="dm:ab:1")
        await remise.confier("/messages-mesh/", {"contenu": "sans identité radio"})
        serveur.panne = None
        await remise.vider()
        cles = [c["cle_pont"] for c in serveur.presentes if c["contenu"] == "x"]
        self.assertEqual(cles, ["dm:ab:1", "dm:ab:1"])
        anonymes = {c["cle_pont"] for c in serveur.presentes if c["contenu"] != "x"}
        self.assertEqual(len(anonymes), 1)                    # stable d'un essai à l'autre
        self.assertRegex(serveur.acceptes[0][1]["entendu_le"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertNotIn("cle_pont", remise.file.en_attente()[0]["corps"] if len(remise.file) else {})

    async def test_les_messages_sont_remis_dans_l_ordre_d_ecoute(self):
        serveur = Serveur()
        serveur.panne = httpx.ConnectError("x")
        remise = self.remise(serveur)
        for texte in ("un", "deux", "trois"):
            await remise.confier("/a/", {"contenu": texte})
            self.temps[0] += 100
        serveur.panne = None
        await remise.vider()
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["un", "deux", "trois"])

    async def test_serveur_injoignable_le_passage_s_arrete_au_premier_essai(self):
        serveur = Serveur()
        serveur.panne = httpx.ConnectError("x")
        remise = self.remise(serveur)
        for texte in ("un", "deux", "trois"):
            remise.file.deposer("/a/", {"contenu": texte})
        self.assertFalse(await remise.vider())
        self.assertEqual(len(serveur.presentes), 1)           # pas un essai par message en attente
        # Un message qui arrive pendant la panne ne relance pas un essai avant le délai.
        await remise.confier("/a/", {"contenu": "quatre"})
        self.assertEqual(len(serveur.presentes), 1)
        self.assertEqual(len(remise.file), 4)

    async def test_un_refus_du_serveur_abandonne_ce_message_et_pas_les_suivants(self):
        serveur = Serveur()
        serveur.panne = lambda corps: erreur_http(400) if corps["contenu"] == "texte-secret" else None
        remise = self.remise(serveur)
        remise.file.deposer("/a/", {"contenu": "texte-secret"})
        remise.file.deposer("/a/", {"contenu": "bon"})
        with self.assertLogs("pont-stockage", level="ERROR") as journal:
            self.assertTrue(await remise.vider())
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["bon"])
        self.assertEqual(len(remise.file), 0)
        self.assertNotIn("texte-secret", " ".join(journal.output))  # la longueur, pas le texte

    async def test_le_refus_d_une_base_locale_de_satellite_n_abandonne_rien(self):
        serveur = Serveur()
        serveur.panne = erreur_http(400)
        remise = self.remise(serveur, est_central=lambda: False)
        remise.file.deposer("/a/", {"contenu": "le central l'acceptera"})
        await remise.vider()
        self.assertEqual(len(remise.file), 1)

    async def test_une_session_refusee_ne_fait_abandonner_aucun_message(self):
        serveur = Serveur()
        serveur.panne = erreur_http(400, "/api/token/")       # mot de passe du pont refusé
        remise = self.remise(serveur)
        remise.file.deposer("/a/", {"contenu": "x"})
        self.assertFalse(await remise.vider())
        self.assertEqual(len(remise.file), 1)

    async def test_un_message_ni_accepte_ni_refuse_ne_retient_pas_les_suivants(self):
        serveur = Serveur()
        serveur.panne = lambda corps: erreur_http(500) if corps["contenu"] == "indigeste" else None
        remise = self.remise(serveur)
        remise.file.deposer("/a/", {"contenu": "indigeste"})
        remise.file.deposer("/a/", {"contenu": "bon"})
        self.assertTrue(await remise.vider())
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["bon"])
        self.assertEqual([e["corps"]["contenu"] for e in remise.file.en_attente()], ["indigeste"])
        # Représenté après une minute, pas à chaque passage.
        avant = len(serveur.presentes)
        await remise.vider()
        self.assertEqual(len(serveur.presentes), avant)
        self.temps[0] += stockage_local.DELAI_REPRESENTATION_MIN_S + 1
        serveur.panne = None
        await remise.vider()
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["bon", "indigeste"])

    async def test_trois_messages_non_acceptes_de_suite_arretent_le_passage(self):
        serveur = Serveur()
        serveur.panne = erreur_http(403)                      # compte du pont sans droit
        remise = self.remise(serveur)
        for n in range(10):
            remise.file.deposer("/a/", {"contenu": str(n)})
        self.assertFalse(await remise.vider())
        self.assertEqual(len(serveur.presentes), stockage_local.NON_ACCEPTES_DE_SUITE)
        self.assertEqual(len(remise.file), 10)

    async def test_un_message_trop_ancien_est_abandonne_avec_une_ligne_d_erreur(self):
        serveur = Serveur()
        temps = [1000.0]
        file = FileEntrants(self.chemin, age_max_s=60, horloge=lambda: temps[0])
        remise = Remise(file, serveur.poster)
        file.deposer("/a/", {"contenu": "vieux"})
        temps[0] = 2000.0
        with self.assertLogs("pont-stockage", level="ERROR"):
            await remise.vider()
        self.assertEqual(serveur.presentes, [])

    async def test_la_boucle_rejoue_la_file_quand_le_serveur_revient(self):
        serveur = Serveur()
        serveur.panne = httpx.ConnectError("x")
        remise = Remise(FileEntrants(self.chemin), serveur.poster)
        await remise.confier("/a/", {"contenu": "en attente"})
        serveur.panne = None
        ancien = stockage_local.DELAI_REJEU_MIN_S
        stockage_local.DELAI_REJEU_MIN_S = 0.01
        remise._pas_avant = 0.0
        tache = asyncio.create_task(remise.boucle())
        try:
            for _ in range(100):
                await asyncio.sleep(0.01)
                if serveur.acceptes:
                    break
        finally:
            stockage_local.DELAI_REJEU_MIN_S = ancien
            tache.cancel()
        self.assertEqual([c["contenu"] for _, c in serveur.acceptes], ["en attente"])


class TestMarquagesDus(unittest.IsolatedAsyncioTestCase):

    async def test_un_statut_non_rendu_est_retenu_puis_solde(self):
        dus, appels, panne = MarquagesDus(), [], [True]

        async def marquer(message_id, statut, erreur=None):
            if panne[0]:
                raise httpx.ConnectError("serveur injoignable")
            appels.append((message_id, statut, erreur))

        message = {"id": "m1", "contenu": "Rendez-vous à la mairie"}
        self.assertFalse(await stockage_local.rendre_marquage(marquer, dus, "dm", message, "ENVOYE"))
        self.assertEqual(dus.du("dm", message), ("ENVOYE", None))
        panne[0] = False
        self.assertTrue(await stockage_local.rendre_marquage(marquer, dus, "dm", message, *dus.du("dm", message)))
        self.assertEqual(appels, [("m1", "ENVOYE", None)])
        self.assertIsNone(dus.du("dm", message))

    def test_les_morceaux_d_un_meme_message_ne_se_confondent_pas(self):
        dus = MarquagesDus()
        dus.noter("canal", {"id": "m1", "contenu": "début (1/2)"}, "ENVOYE")
        self.assertIsNone(dus.du("canal", {"id": "m1", "contenu": "fin (2/2)"}))
        self.assertIsNone(dus.du("dm", {"id": "m1", "contenu": "début (1/2)"}))

    def test_un_marquage_du_s_oublie_apres_dix_minutes(self):
        temps = [0.0]
        dus = MarquagesDus(horloge=lambda: temps[0])
        dus.noter("dm", {"id": "m1", "contenu": "x"}, "ENVOYE")
        temps[0] = 601.0
        self.assertIsNone(dus.du("dm", {"id": "m1", "contenu": "x"}))


class TestSigneDeVie(AvecDossier):

    def test_un_pont_fige_se_voit_a_l_age_de_son_signe_de_vie(self):
        self.assertIsNone(stockage_local.signes_de_vie_anciens(180, dossier=self.dossier))
        chemin = stockage_local.chemin_signe_de_vie("meshcore-7e94", self.dossier)
        stockage_local.toucher(chemin)
        self.assertEqual(stockage_local.signes_de_vie_anciens(180, dossier=self.dossier), [])
        dans_dix_minutes = os.path.getmtime(chemin) + 600
        self.assertEqual(stockage_local.signes_de_vie_anciens(180, dossier=self.dossier, maintenant=dans_dix_minutes),
                         ["vivant-meshcore-7e94"])
        stockage_local.retirer_signe_de_vie("meshcore-7e94", self.dossier)
        self.assertIsNone(stockage_local.signes_de_vie_anciens(180, dossier=self.dossier))

    def test_le_nom_de_fichier_ne_sort_pas_du_dossier(self):
        self.assertEqual(stockage_local.nom_de_fichier("../../etc/passwd"), "..-..-etc-passwd")
        self.assertEqual(stockage_local.nom_de_fichier(""), "pont")


class TestImage(unittest.TestCase):
    """Un module oublié dans le Dockerfile ne se voit qu'au démarrage du conteneur."""

    def test_chaque_module_du_dossier_est_copie_dans_l_image(self):
        dossier = os.path.dirname(os.path.abspath(__file__))
        dockerfile = os.path.join(dossier, "Dockerfile")
        if not os.path.exists(dockerfile):
            self.skipTest("pas de Dockerfile à côté des essais")
        with open(dockerfile, encoding="utf-8") as fichier:
            copies = {mot for ligne in fichier if ligne.startswith("COPY ") for mot in ligne.split()}
        modules = {n for n in os.listdir(dossier) if n.endswith(".py") and not n.startswith("test_")}
        self.assertEqual(modules - copies, set())


if __name__ == "__main__":
    unittest.main()
