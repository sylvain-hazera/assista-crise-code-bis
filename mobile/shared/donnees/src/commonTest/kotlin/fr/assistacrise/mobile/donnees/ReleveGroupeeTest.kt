package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.Crise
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
import kotlin.test.assertIs
import kotlin.test.assertTrue

/**
 * Relève groupée (30/11/2026) : la relève de chaque minute part en un seul envoi. Ce que la
 * relève précédente a lu est préchargé d'un coup ; rien d'autre ne change pour les dépôts.
 */
class ReleveGroupeeTest {
    private val json = headersOf(HttpHeaders.ContentType, "application/json")
    private val moi = """{"id":"u1","email":"c@exemple.fr","first_name":"L","last_name":"M","type":"UTIL_SIMPLE"}"""
    private val compte = """{"access":"A1","refresh":"R1","user":$moi}"""
    private val crises = """[{"id":"c1","name":"Crue du Gier"}]"""

    private class Banc(val api: ClientApi, val demandes: MutableList<HttpRequestData>, var racine: String) {
        fun lectures() = demandes.filter { it.method == HttpMethod.Get }.map { it.url.encodedPath.substringAfter("/api/") }
        fun lots() = demandes.filter { it.url.encodedPath.endsWith("releve-groupee/") }
        fun oublier() = demandes.clear()
    }

    /** `lot` : ce que répond le serveur à la relève groupée (null = il ne la connaît pas, 404). */
    private suspend fun banc(lot: ((List<String>, String?) -> Pair<HttpStatusCode, String>)? = { chemins, _ -> HttpStatusCode.OK to toutVa(chemins) }): Banc {
        val magasin = MagasinEnMemoire()
        val session = Session(magasin)
        val demandes = mutableListOf<HttpRequestData>()
        lateinit var banc: Banc
        val api = ClientApi(HttpClient(MockEngine { d ->
            demandes += d
            val chemin = d.url.encodedPath.substringAfter("/api/")
            when {
                chemin == "token/" -> respond(compte, HttpStatusCode.OK, json)
                chemin == "token/refresh/" -> respond("""{"access":"A2","refresh":"R2"}""", HttpStatusCode.OK, json)
                chemin == "releve-groupee/" -> {
                    if (lot == null) respond("""{"detail":"Not found."}""", HttpStatusCode.NotFound, json)
                    else {
                        val texte = (d.body as TextContent).text
                        val lus = Regex("\"([^\"]+)\"").findAll(texte.substringAfter("[")).map { it.groupValues[1] }.toList()
                        val (code, corps) = lot(lus, d.headers[HttpHeaders.Authorization])
                        respond(corps, code, json)
                    }
                }
                chemin == "me/" -> respond(moi, HttpStatusCode.OK, json)
                chemin == "crises/" -> respond(crises, HttpStatusCode.OK, json)
                else -> respond("[]", HttpStatusCode.OK, json)
            }
        }), { banc.racine }, session)
        banc = Banc(api, demandes, "https://exemple.test/api")
        api.connecter("c@exemple.fr", "secret")
        return banc
    }

    private fun corpsDe(chemin: String) = when (chemin) { "me/" -> moi; "crises/" -> crises; else -> "[]" }
    private fun toutVa(chemins: List<String>) =
        """{"reponses":[${chemins.joinToString(",") { """{"chemin":"$it","statut":200,"corps":${corpsDe(it)}}""" }}]}"""

    /** Une relève comme celle de l'application : quelques lectures entre le début et la fin. */
    private suspend fun releve(b: Banc): Int {
        b.api.commencerReleve()
        val prechargees = b.api.prechargerReleve()
        assertIs<Reponse.Ok<*>>(b.api.moi())
        val r = b.api.liste("crises/", Crise.serializer())
        assertIs<Reponse.Ok<List<Crise>>>(r)
        assertEquals("Crue du Gier", r.valeur.single().nom)
        b.api.liste("types-demande/", Crise.serializer())
        b.api.finirReleve()
        return prechargees
    }

    @Test fun laSecondeReleveNePartQuEnUnEnvoi() = runTest {
        val b = banc()
        assertEquals(0, releve(b))
        assertEquals(listOf("me/", "crises/", "types-demande/"), b.lectures())
        b.oublier()

        assertEquals(3, releve(b))
        assertEquals(emptyList(), b.lectures())
        val lot = b.lots().single()
        assertEquals("""{"chemins":["me/","crises/","types-demande/"]}""", (lot.body as TextContent).text)
    }

    @Test fun uneLecturePrechargeeNeSertQuUneFois() = runTest {
        val b = banc()
        releve(b); b.oublier()
        b.api.commencerReleve(); b.api.prechargerReleve()
        b.api.moi(); b.api.moi()
        b.api.finirReleve()
        assertEquals(listOf("me/"), b.lectures())
    }

    @Test fun rienDePrechargeNeSurvitALaReleve() = runTest {
        val b = banc()
        releve(b); b.oublier()
        b.api.commencerReleve(); b.api.prechargerReleve(); b.api.finirReleve()
        b.oublier()
        b.api.moi()
        assertEquals(listOf("me/"), b.lectures())
    }

    @Test fun unServeurPlusAncienEstLuCommeAvantEtLaisseTranquille() = runTest {
        val b = banc(lot = null)
        releve(b); b.oublier()
        assertEquals(0, releve(b))
        assertEquals(1, b.lots().size)
        assertEquals(listOf("me/", "crises/", "types-demande/"), b.lectures())
        b.oublier()
        releve(b)
        assertEquals(0, b.lots().size)   // pas de nouvel essai avant une demi-heure
    }

    @Test fun unRefusDansLeLotRepartEnLectureDirecte() = runTest {
        val b = banc(lot = { chemins, _ ->
            HttpStatusCode.OK to """{"reponses":[${chemins.joinToString(",") {
                if (it == "crises/") """{"chemin":"$it","statut":403,"corps":{"detail":"non"}}"""
                else """{"chemin":"$it","statut":200,"corps":${corpsDe(it)}}"""
            }}]}"""
        })
        releve(b); b.oublier()
        assertEquals(2, releve(b))
        assertEquals(listOf("crises/"), b.lectures())
    }

    @Test fun passerSurLeSatelliteNeSertPasLesLecturesDuCentral() = runTest {
        val b = banc()
        releve(b); b.oublier()
        b.racine = "http://192.168.1.20/api"
        assertEquals(0, releve(b))
        assertEquals(0, b.lots().size)
        assertTrue(b.demandes.all { it.url.host == "192.168.1.20" })
    }

    @Test fun unJetonPerimeEstRenouveleAvantLeLot() = runTest {
        val b = banc(lot = { chemins, jeton ->
            if (jeton == "Bearer A1") HttpStatusCode.Unauthorized to """{"detail":"Token expired"}"""
            else HttpStatusCode.OK to toutVa(chemins)
        })
        releve(b); b.oublier()
        assertEquals(3, releve(b))
        assertEquals(2, b.lots().size)
        assertTrue(b.demandes.any { it.url.encodedPath.endsWith("token/refresh/") })
        assertEquals(emptyList(), b.lectures())
    }
}
