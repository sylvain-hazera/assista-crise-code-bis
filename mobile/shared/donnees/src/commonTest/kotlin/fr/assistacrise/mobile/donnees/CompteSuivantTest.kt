package fr.assistacrise.mobile.donnees

import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Un téléphone qui change de mains, et un serveur qui se fait passer pour un autre (22/12/2026). */
class CompteSuivantTest {
    private val enJson = headersOf(HttpHeaders.ContentType, "application/json")
    private fun jetons(id: String) = """{"access":"A-$id","refresh":"R-$id","user":{"id":"$id","email":"$id@exemple.fr","first_name":"L","last_name":"M","type":"UTIL_SIMPLE"}}"""

    private fun api(magasin: Magasin, session: Session, qui: () -> String, sonde: () -> Pair<HttpStatusCode, String> = { HttpStatusCode.OK to """{"ok":true}""" }) =
        ClientApi(HttpClient(MockEngine { d ->
            when {
                d.url.encodedPath.endsWith("token/") -> respond(jetons(qui()), HttpStatusCode.OK, enJson)
                d.url.encodedPath.endsWith("sonde/") -> sonde().let { (code, corps) -> respond(corps, code, enJson) }
                d.url.encodedPath.endsWith("mes-equipes/") -> respond("<html>Portail Wi-Fi</html>", HttpStatusCode.OK, headersOf(HttpHeaders.ContentType, "text/html"))
                else -> respond("[]", HttpStatusCode.OK, enJson)
            }
        }), "https://exemple.test/api", session)

    @Test fun laSessionSatelliteDUnAutreCompteNEstPasReprise() = runTest {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        var qui = "lea"
        val client = api(magasin, session, { qui })
        // Léa se connecte au central, puis au satellite ; elle se déconnecte du central seulement
        // (session fermée d'office), et Marc prend le téléphone.
        client.connecter("lea@exemple.fr", "secret")
        session.basculerEspace(satellite = true)
        client.connecter("lea@exemple.fr", "secret")
        session.basculerEspace(satellite = false)
        session.fermer()
        qui = "marc"
        client.connecter("marc@exemple.fr", "secret")
        assertEquals("marc", session.compte.value?.id)
        // Le central tombe : la bascule ne rouvre pas la session de Léa sous les yeux de Marc.
        session.basculerEspace(satellite = true)
        assertNull(session.compte.value)
        assertNull(magasin.lire("session-satellite"))
    }

    @Test fun laDeconnexionFermeLesDeuxEspaces() = runTest {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val client = api(magasin, session, { "lea" })
        client.connecter("lea@exemple.fr", "secret")
        session.basculerEspace(satellite = true)
        client.connecter("lea@exemple.fr", "secret")
        client.deconnecter()
        assertNull(magasin.lire("session")); assertNull(magasin.lire("session-satellite"))
    }

    @Test fun leCompteQuiSOuvreEstAnnonceAvantDEtreVisible() = runTest {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val client = api(magasin, session, { "marc" })
        val vus = mutableListOf<String?>()
        client.avantOuverture = { compte -> vus += "${compte.id} (session : ${session.compte.value?.id})" }
        client.connecter("marc@exemple.fr", "secret")
        assertEquals(listOf<String?>("marc (session : null)"), vus)
        assertEquals("marc", session.dernierCompte())
    }

    @Test fun seulUnServeurAssistaCrisePasseLaSonde() = runTest {
        val magasin = MagasinEnMemoire()
        var reponse = HttpStatusCode.OK to """{"ok":true}"""
        val client = api(magasin, Session(magasin), { "lea" }, { reponse })
        assertTrue(client.sonde("http://192.168.1.20/"))
        reponse = HttpStatusCode.OK to "<html>Bienvenue sur votre box</html>"
        assertFalse(client.sonde("http://192.168.1.20/"))
        reponse = HttpStatusCode.OK to """{"ok":false}"""
        assertFalse(client.sonde("http://192.168.1.20/"))
        reponse = HttpStatusCode.Forbidden to """{"ok":true}"""
        assertFalse(client.sonde("http://192.168.1.20/"))
    }

    /** Un portail Wi-Fi qui répond 200 à tout n'accuse rien : la file garde ses actions. */
    @Test fun uneReponse200QuiNEstPasDuJsonNEstPasUnAccuse() = runTest {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val client = api(magasin, session, { "lea" })
        client.connecter("lea@exemple.fr", "secret")
        val file = FileAttente(magasin) { 1_000_000L }
        val equipes = DepotEquipes(client, magasin, file)
        assertTrue(equipes.rafraichir() is Reponse.Injoignable)
    }
}
