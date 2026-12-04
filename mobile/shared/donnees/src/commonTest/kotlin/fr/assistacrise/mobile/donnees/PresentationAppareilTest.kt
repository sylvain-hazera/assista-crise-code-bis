package fr.assistacrise.mobile.donnees

import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.respondError
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import fr.assistacrise.mobile.domaine.Compte
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.time.Duration.Companion.minutes
import kotlin.time.TestTimeSource

/**
 * Le téléphone se présente au serveur (`mon-appareil/`) seulement quand quelque chose change, ou
 * toutes les 30 min (30/11/2026) : à chaque relève, c'était une requête et une ligne de main
 * courante par minute et par téléphone pour dire la même chose.
 */
class PresentationAppareilTest {
    private class Banc {
        val demandes = mutableListOf<HttpRequestData>()
        var panne = false
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val horloge = TestTimeSource()
        val api = ClientApi(HttpClient(MockEngine { d ->
            demandes += d
            if (panne) respondError(HttpStatusCode.BadGateway)
            else respond("{}", HttpStatusCode.OK, headersOf(HttpHeaders.ContentType, "application/json"))
        }), "https://exemple.test/api", session)
        val notifications = DepotNotifications(api, magasin, horloge) { "installation-de-test-0001" }
        fun presentations() = demandes.count { it.method == HttpMethod.Post && it.url.encodedPath.endsWith("mon-appareil/") }
    }

    private suspend fun banc() = Banc().apply { session.ouvrir("A", "R", Compte(id = "u1")) }

    @Test fun rienDeNeufRienDEnvoyePendantTrenteMinutes() = runTest {
        val b = banc()
        repeat(29) { b.notifications.presenter("ANDROID", "0.44.6", true, "u1"); b.horloge += 1.minutes }
        assertEquals(1, b.presentations())
        b.horloge += 1.minutes
        b.notifications.presenter("ANDROID", "0.44.6", true, "u1")
        assertEquals(2, b.presentations())
    }

    @Test fun unChangementSePresenteToutDeSuite() = runTest {
        val b = banc()
        b.notifications.presenter("ANDROID", "0.44.6", true, "u1")
        b.notifications.presenter("ANDROID", "0.44.6", false, "u1")    // notifications coupées
        b.notifications.presenter("ANDROID", "0.44.7", false, "u1")    // nouvelle version
        b.notifications.presenter("ANDROID", "0.44.7", false, "u2")    // autre compte
        assertEquals(4, b.presentations())
    }

    @Test fun unEnvoiEchoueEstRetenteALaReleveSuivante() = runTest {
        val b = banc()
        b.panne = true
        assertIs<Reponse.Injoignable>(b.notifications.presenter("ANDROID", "0.44.6", true, "u1"))
        b.panne = false
        b.notifications.presenter("ANDROID", "0.44.6", true, "u1")
        assertEquals(2, b.presentations())
    }

    @Test fun apresLaDeconnexionLeTelephoneSePresenteDeNouveau() = runTest {
        val b = banc()
        b.notifications.presenter("ANDROID", "0.44.6", true, "u1")
        b.notifications.toutEffacer()
        b.notifications.presenter("ANDROID", "0.44.6", true, "u1")
        assertEquals(2, b.presentations())
    }

    /** Tablette déclarée perdue (04/12/2026) : l'ordre d'effacer le coffre passe par la présentation. */
    @Test fun lOrdreDEffacerArriveALaPresentation() = runTest {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin).apply { ouvrir("A", "R", Compte(id = "u1")) }
        val api = ClientApi(HttpClient(MockEngine {
            respond("""{"effacer": true}""", HttpStatusCode.OK, headersOf(HttpHeaders.ContentType, "application/json"))
        }), "https://exemple.test/api", session)
        var ordres = 0
        val notifications = DepotNotifications(api, magasin, TestTimeSource()) { "installation-de-test-0001" }
        notifications.quandEffacer = { ordres++ }
        assertIs<Reponse.Ok<Unit>>(notifications.presenter("ANDROID", "0.48.0", true, "u1"))
        assertEquals(1, ordres)
    }
}
