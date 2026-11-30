package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.Compte
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertTrue

/** La sonnette (30/11/2026) : le flux est lu, chaque coup rendu ; jeton dans l'en-tête. */
class SonnetteTest {
    private class Banc(val repondre: (HttpRequestData) -> Pair<HttpStatusCode, String>) {
        val demandes = mutableListOf<HttpRequestData>()
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val api = ClientApi(HttpClient(MockEngine { d ->
            demandes += d
            val (code, corps) = repondre(d)
            respond(corps, code, headersOf(HttpHeaders.ContentType, if (d.url.encodedPath.endsWith("sonnette/")) "text/event-stream" else "application/json"))
        }), "https://exemple.test/api", session)
        val sonnette = Sonnette(api)
    }

    @Test fun lesCoupsSontRendusEtLeJetonExpireFermeLeFlux() = runTest {
        val b = Banc { HttpStatusCode.OK to "retry: 5000\n: ouverte\n\nevent: messages\ndata: {\"sujet\": \"messages\", \"equipe\": \"e1\"}\n\n: .\n\nevent: notifications\ndata: {\"sujet\": \"notifications\"}\n\nevent: jeton-expire\ndata: {}\n\nevent: missions\ndata: {}\n\n" }
        b.session.ouvrir("A1", "R1", Compte(id = "u1"))
        val coups = mutableListOf<CoupDeSonnette>()
        var ouverte = false
        val r = b.sonnette.ecouter(surOuverte = { ouverte = true }) { coups += it }
        assertIs<Reponse.Ok<Unit>>(r)
        assertTrue(ouverte)
        assertEquals(listOf(CoupDeSonnette("messages", equipe = "e1"), CoupDeSonnette("notifications")), coups)
        assertEquals("Bearer A1", b.demandes.single().headers[HttpHeaders.Authorization])
        assertTrue(!b.demandes.single().url.toString().contains("A1"))
    }

    @Test fun unServeurSansSonnetteRefuse() = runTest {
        val b = Banc { HttpStatusCode.NotFound to "inconnu" }
        b.session.ouvrir("A1", "R1", Compte(id = "u1"))
        val r = b.sonnette.ecouter(surOuverte = {}) { }
        assertIs<Reponse.Refus>(r)
        assertEquals(404, r.code)
    }

    @Test fun unJetonPerimeEstRenouveleUneFois() = runTest {
        val b = Banc { d ->
            when {
                d.url.encodedPath.endsWith("token/refresh/") -> HttpStatusCode.OK to "{\"access\":\"A2\",\"refresh\":\"R2\"}"
                d.headers[HttpHeaders.Authorization] == "Bearer A1" -> HttpStatusCode.Unauthorized to "jeton invalide"
                else -> HttpStatusCode.OK to "event: dossiers\ndata: {\"sujet\": \"dossiers\", \"dossier\": \"d1\"}\n\n"
            }
        }
        b.session.ouvrir("A1", "R1", Compte(id = "u1"))
        val coups = mutableListOf<CoupDeSonnette>()
        assertIs<Reponse.Ok<Unit>>(b.sonnette.ecouter(surOuverte = {}) { coups += it })
        assertEquals(listOf(CoupDeSonnette("dossiers", dossier = "d1")), coups)
    }
}

class SuiteDeNumerosTest {
    @Test fun desNumerosQuiSeSuiventNeSignalentRien() {
        val s = SuiteDeNumeros()
        assertEquals(false, s.noter(CoupDeSonnette("etat", n = 4)))
        assertEquals(false, s.noter(CoupDeSonnette("messages", n = 5)))
        assertEquals(false, s.noter(CoupDeSonnette("missions", n = 6)))
    }

    @Test fun unNumeroQuiSauteSignaleUnTrou() {
        val s = SuiteDeNumeros()
        s.noter(CoupDeSonnette("etat", n = 4))
        assertEquals(true, s.noter(CoupDeSonnette("messages", n = 6)))
        assertEquals(false, s.noter(CoupDeSonnette("messages", n = 7)))
    }

    @Test fun unCompteurPlusLoinALaReconnexionSignaleUnTrou() {
        val s = SuiteDeNumeros()
        s.noter(CoupDeSonnette("etat", n = 4)); s.noter(CoupDeSonnette("messages", n = 5))
        assertEquals(false, s.noter(CoupDeSonnette("etat", n = 5)))      // rien pendant la coupure
        assertEquals(true, s.noter(CoupDeSonnette("etat", n = 9)))       // quatre coups manqués
    }

    @Test fun sansNumeroOnNeConclutRien() {
        val s = SuiteDeNumeros()
        assertEquals(false, s.noter(CoupDeSonnette("etat", n = null)))
        assertEquals(false, s.noter(CoupDeSonnette("messages", n = 3)))
        assertEquals(false, s.noter(CoupDeSonnette("messages", n = 4)))
    }
}
