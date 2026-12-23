package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.TypeMessageTerrain
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.TextContent
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

private const val COMPTE_F = """{"id":"9c1e0b44-0000-0000-0000-000000000000","email":"c@exemple.fr","first_name":"Léa","last_name":"Martin","type":"UTIL_SIMPLE"}"""

/**
 * La file ne retient jamais un geste urgent (22/12/2026) : ordre d'envoi, premier essai
 * immédiat, repli radio sans attendre son tour, réémission, session expirée, propriétaire.
 */
class FileSureTest {
    private val enJson = headersOf(HttpHeaders.ContentType, "application/json")

    private inner class Banc {
        var code = HttpStatusCode.OK
        var maintenant = 1_000_000L
        val demandes = mutableListOf<HttpRequestData>()
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val file = FileAttente(magasin, proprietaire = { session.compte.value?.id }, horloge = { maintenant })
        val api = ClientApi(HttpClient(MockEngine { d ->
            demandes += d
            val chemin = d.url.encodedPath
            when {
                chemin.endsWith("token/") -> respond("""{"access":"A1","refresh":"R1","user":$COMPTE_F}""", HttpStatusCode.OK, enJson)
                chemin.endsWith("mes-equipes/") -> respond("""[{"id":"t1","name":"Alpha","canal_meshcore_nom":"#alpha"}]""", HttpStatusCode.OK, enJson)
                d.method == HttpMethod.Post ->
                    if (code == HttpStatusCode.OK) respond("{}", HttpStatusCode.Created, enJson) else respond("", code)
                else -> respond("[]", HttpStatusCode.OK, enJson)
            }
        }), "https://exemple.test/api", session)
        val missions = DepotMissions(api, magasin, file)
        val equipes = DepotEquipes(api, magasin, file)
        val terrain = DepotTerrain(magasin, file, { session.compte.value?.id }, { maintenant }, { "2026-12-22T10:00:00Z" })
        val radio = mutableListOf<String>()
        val entendus = DepotEntendus(api, magasin, "Android Pixel")
        val synchro = Synchronisation(api, file, missions, equipes, radio = EmetteurRadio { _, texte -> radio += texte; "MESHCORE" },
            terrain = terrain, entendus = entendus, horloge = { maintenant })

        suspend fun pret() { api.connecter("c@exemple.fr", "secret"); equipes.rafraichir(); demandes.clear() }
        fun envoisAuServeur() = demandes.filter { it.method == HttpMethod.Post }.map { it.url.encodedPath.trimEnd('/').substringAfterLast('/') }
    }

    @Test fun leMessageDeTerrainPasseDevantCeQuiAttendaitEtLesPhotosEnDernier() = runTest {
        val banc = Banc(); banc.pret()
        banc.file.ajouter(ActionEnAttente.GENRE_PHOTO, "d1", "{}", "Photo")
        banc.file.ajouter(ActionEnAttente.GENRE_POSITION, "", "45.5,4.5", "Position")
        banc.terrain.envoyer(TypeMessageTerrain.PREMIERS_SECOURS, "m1", "t1", "chute")
        val ordre = mutableListOf<String>()
        banc.file.vider(force = true) { ordre += it.genre; Reponse.Ok(Unit) }
        assertEquals(listOf(ActionEnAttente.GENRE_MESSAGE_TERRAIN, ActionEnAttente.GENRE_POSITION, ActionEnAttente.GENRE_PHOTO), ordre)
    }

    /** Le cas d'origine : des envois plus anciens attendent, le réseau manque, on demande des secours. */
    @Test fun sansReseauLaDemandeDeSecoursPartParRadioMemeDerriereDAutresEnvois() = runTest {
        val banc = Banc(); banc.pret()
        banc.code = HttpStatusCode.ServiceUnavailable
        repeat(5) { banc.file.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d$it", "vu", "Commentaire $it") }
        banc.file.ajouter(ActionEnAttente.GENRE_PHOTO, "d1", "{}", "Photo")
        val envoye = banc.terrain.envoyer(TypeMessageTerrain.PREMIERS_SECOURS, "m1", "t1", "chute, cheville")
        banc.synchro.envoyerEnPriorite(envoye.action)
        assertEquals(1, banc.radio.size)
        assertTrue(banc.radio.single().startsWith("⚑PS "))
        // Un seul appel au serveur : celui du message, pas ceux qui étaient devant lui.
        assertEquals(listOf("messages-terrain"), banc.envoisAuServeur())
        // Il reste en file pour le serveur, noté parti par la radio ; la relève qui suit ne le réémet pas.
        val action = banc.file.actions.value.single { it.id == envoye.action }
        assertTrue(action.parRadio)
        banc.synchro.envoyerLaFile(force = true)
        assertEquals(1, banc.radio.size)
    }

    @Test fun unMessageDEquipeDejaEnFilePartParRadioMemeSiLaVidangeSArreteAvantLui() = runTest {
        val banc = Banc(); banc.pret()
        banc.code = HttpStatusCode.ServiceUnavailable
        banc.file.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Commentaire")
        banc.file.ajouter(ActionEnAttente.GENRE_MESSAGE_EQUIPE, "t1", "Besoin d'un groupe électrogène", "Message")
        banc.synchro.envoyerLaFile(force = true)
        // La vidange s'est arrêtée au commentaire (pas de réseau) : le message est quand même parti sur l'air.
        assertEquals(listOf("Besoin d'un groupe électrogène"), banc.radio)
        assertEquals(2, banc.file.actions.value.size)
    }

    @Test fun unMessagePrioritaireSansAccuseEstReemisAUneTroisPuisDixMinutes() = runTest {
        val banc = Banc(); banc.pret()
        banc.code = HttpStatusCode.ServiceUnavailable
        val envoye = banc.terrain.envoyer(TypeMessageTerrain.DANGER, "m1", "t1", "fuite de gaz")
        banc.synchro.envoyerEnPriorite(envoye.action)
        assertEquals(1, banc.radio.size)
        banc.maintenant += 30_000; banc.synchro.envoyerLaFile(force = true)
        assertEquals(1, banc.radio.size)
        banc.maintenant += 31_000; banc.synchro.envoyerLaFile(force = true)        // 1 min 01
        assertEquals(2, banc.radio.size)
        banc.maintenant += 60_000; banc.synchro.envoyerLaFile(force = true)        // 2 min 01
        assertEquals(2, banc.radio.size)
        banc.maintenant += 60_000; banc.synchro.envoyerLaFile(force = true)        // 3 min 01
        assertEquals(3, banc.radio.size)
        banc.maintenant += 420_000; banc.synchro.envoyerLaFile(force = true)       // 10 min 01
        assertEquals(4, banc.radio.size)
        banc.maintenant += 3_600_000; banc.synchro.envoyerLaFile(force = true)     // jamais au-delà
        assertEquals(4, banc.radio.size)
        assertEquals(4, banc.file.actions.value.single().emissionsRadio)
    }

    @Test fun lAccuseRadioArreteLesReemissionsEtLeMessageAttendLeServeur() = runTest {
        val banc = Banc(); banc.pret()
        banc.code = HttpStatusCode.ServiceUnavailable
        val envoye = banc.terrain.envoyer(TypeMessageTerrain.DANGER, "m1", "t1", "fuite de gaz")
        banc.synchro.envoyerEnPriorite(envoye.action)
        assertEquals(1, banc.synchro.accuseDuServeur(envoye.id))
        banc.maintenant += 61_000; banc.synchro.envoyerLaFile(force = true)
        assertEquals(1, banc.radio.size)
        assertTrue(banc.file.actions.value.single().accuseRadio)
        // Le serveur répond enfin par les données : là seulement le message sort de la file.
        banc.code = HttpStatusCode.OK
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
        assertEquals(DepotTerrain.RECU, banc.terrain.journal.value.single().etat)
    }

    @Test fun uneSessionExpireeNeRefuseRienEtToutRepartApresLaReconnexion() = runTest {
        val banc = Banc(); banc.pret()
        repeat(3) { banc.file.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d$it", "vu", "Commentaire $it") }
        banc.code = HttpStatusCode.Unauthorized
        banc.synchro.envoyerLaFile(force = true)
        assertEquals(3, banc.file.actions.value.size)
        assertTrue(banc.file.actions.value.all { it.etat == EtatAction.EN_ATTENTE })
        banc.code = HttpStatusCode.OK
        banc.api.connecter("c@exemple.fr", "secret")
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
    }

    @Test fun unRefusPeutEtreRejoue() = runTest {
        val f = FileAttente(MagasinEnMemoire()) { 1_000_000L }
        val a = f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Commentaire")
        f.vider(force = true) { Reponse.Refus(403, "Vous n'êtes plus sur ce dossier.") }
        assertEquals(EtatAction.REFUSEE, f.actions.value.single().etat)
        f.vider(force = true) { error("une action refusée ne repart pas seule") }
        f.reessayer(a.id)
        assertEquals(EtatAction.EN_ATTENTE, f.actions.value.single().etat)
        assertEquals(1, f.vider(force = true) { Reponse.Ok(Unit) })
    }

    @Test fun leGesteDUnCompteNePartPasSousUnAutre() = runTest {
        var compte: String? = "lea"
        val f = FileAttente(MagasinEnMemoire(), proprietaire = { compte }, horloge = { 1_000_000L })
        f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Commentaire de Léa")
        assertEquals("lea", f.actions.value.single().compte)
        compte = "marc"
        var appels = 0
        f.vider(force = true) { appels++; Reponse.Ok(Unit) }
        assertEquals(0, appels)
        assertEquals(1, f.actions.value.size)
        compte = "lea"
        assertEquals(1, f.vider(force = true) { Reponse.Ok(Unit) })
    }

    /** Un geste s'écrit pendant qu'un envoi attend le serveur : avant, il patientait derrière lui. */
    @Test fun unGesteSEcritPendantUnEnvoiEnCours() = runTest {
        val f = FileAttente(MagasinEnMemoire()) { 1_000_000L }
        f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Premier")
        f.vider(force = true) { action ->
            if (action.libelle == "Premier") f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d2", "vu", "Pendant l'envoi")
            Reponse.Injoignable("pas de réseau")
        }
        assertEquals(listOf("Premier", "Pendant l'envoi"), f.actions.value.map { it.libelle })
    }

    @Test fun uneFileIllisibleEstGardeeDeCoteEtDite() = runTest {
        val magasin = MagasinEnMemoire()
        magasin.ecrire("file-attente", "[{\"id\":")
        val f = FileAttente(magasin) { 1_000_000L }
        f.restaurer()
        assertTrue(f.illisible.value)
        f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Nouveau")
        assertNotNull(magasin.lire("file-attente-illisible"))
        // Relu au lancement suivant tant que la personne ne l'a pas vu.
        val suivant = FileAttente(magasin) { 1_000_000L }; suivant.restaurer()
        assertTrue(suivant.illisible.value)
        assertEquals(1, suivant.actions.value.size)
        suivant.oublierLIllisible()
        assertFalse(suivant.illisible.value)
    }

    @Test fun uneHorlogeReculeeNeFigePasLaFile() = runTest {
        var maintenant = 10_000_000_000L
        val f = FileAttente(MagasinEnMemoire()) { maintenant }
        f.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, "d1", "vu", "Commentaire")
        f.vider { Reponse.Injoignable("pas de réseau") }
        maintenant -= 86_400_000L                                             // l'heure du téléphone recule d'un jour
        assertEquals(1, f.vider { Reponse.Ok(Unit) })
    }

    @Test fun lesEnvoisRejouesPortentLeMemeIdentifiant() = runTest {
        val banc = Banc(); banc.pret()
        banc.code = HttpStatusCode.ServiceUnavailable
        val message = banc.file.ajouter(ActionEnAttente.GENRE_MESSAGE_EQUIPE, "t1", "Bien reçu", "Message")
        banc.synchro.envoyerLaFile(force = true)
        banc.code = HttpStatusCode.OK
        banc.synchro.envoyerLaFile(force = true)
        val corps = banc.demandes.filter { it.method == HttpMethod.Post && it.body is TextContent }.map { (it.body as TextContent).text }
            .filter { "Bien reçu" in it }
        assertEquals(2, corps.size)
        assertTrue(corps.all { "\"identifiant\":\"${message.id}\"" in it })
    }
}
