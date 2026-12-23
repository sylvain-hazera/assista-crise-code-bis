package fr.assistacrise.mobile.donnees

import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.TextContent
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Les messages entendus par la radio : à part de la file, par lots, plafonnés (22/12/2026). */
class EntendusParLotsTest {
    private val enJson = headersOf(HttpHeaders.ContentType, "application/json")
    private val compte = """{"access":"A1","refresh":"R1","user":{"id":"u1","email":"c@exemple.fr","first_name":"L","last_name":"M","type":"UTIL_SIMPLE"}}"""

    private inner class Banc {
        var code = HttpStatusCode.OK
        val lots = mutableListOf<List<String>>()
        val autres = mutableListOf<HttpRequestData>()
        val magasin = MagasinEnMemoire()
        val api = ClientApi(HttpClient(MockEngine { d ->
            when {
                d.url.encodedPath.endsWith("token/") -> respond(compte, HttpStatusCode.OK, enJson)
                d.url.encodedPath.endsWith("radio/entendus/") -> {
                    if (code != HttpStatusCode.OK) respond("", code) else {
                        val recus = Json.parseToJsonElement((d.body as TextContent).text).jsonObject.getValue("messages").jsonArray
                            .map { it.jsonObject.getValue("identifiant").jsonPrimitive.content }
                        lots += recus
                        respond("""{"acceptes":[${recus.joinToString(",") { "\"$it\"" }}]}""", HttpStatusCode.OK, enJson)
                    }
                }
                else -> { autres += d; respond("[]", HttpStatusCode.OK, enJson) }
            }
        }), "https://exemple.test/api", Session(magasin))
        val entendus = DepotEntendus(api, magasin, "Android Pixel")
        fun entree(n: Int) = buildJsonObject {
            put("identifiant", JsonPrimitive("e$n")); put("protocole", JsonPrimitive("MESHCORE"))
            put("canal", JsonPrimitive("#alpha")); put("texte", JsonPrimitive("message $n"))
        }
    }

    @Test fun ilsPartentParLotsEtNonUnParUn() = runTest {
        val banc = Banc(); banc.api.connecter("c@exemple.fr", "secret")
        repeat(230) { banc.entendus.noter(banc.entree(it)) }
        banc.entendus.noter(banc.entree(0))                                   // la même trame remise deux fois
        assertEquals(230, banc.entendus.enAttente.value)
        assertTrue(banc.entendus.connu("e7")); assertFalse(banc.entendus.connu("e999"))
        assertEquals(230, banc.entendus.envoyer())
        assertEquals(listOf(100, 100, 30), banc.lots.map { it.size })
        assertEquals(0, banc.entendus.enAttente.value)
    }

    @Test fun auDelaDuPlafondLesPlusAnciensCedentLaPlace() = runTest {
        val banc = Banc()
        repeat(DepotEntendus.MAX + 20) { banc.entendus.noter(banc.entree(it)) }
        assertEquals(DepotEntendus.MAX, banc.entendus.enAttente.value)
        assertFalse(banc.entendus.connu("e19")); assertTrue(banc.entendus.connu("e20"))
    }

    @Test fun sansReponseOuServeurPasAJourToutEstGardeEtReluAuLancementSuivant() = runTest {
        val banc = Banc(); banc.api.connecter("c@exemple.fr", "secret")
        repeat(3) { banc.entendus.noter(banc.entree(it)) }
        banc.code = HttpStatusCode.ServiceUnavailable
        assertEquals(0, banc.entendus.envoyer())
        banc.code = HttpStatusCode.NotFound
        assertEquals(0, banc.entendus.envoyer())
        val relu = DepotEntendus(banc.api, banc.magasin); relu.restaurer()
        assertEquals(3, relu.enAttente.value)
        banc.code = HttpStatusCode.OK
        assertEquals(3, relu.envoyer())
    }

    /** Ils ne passent jamais devant un geste de la personne, et ne partent pas si le réseau manque. */
    @Test fun ilsPartentApresLaFileEtSeulementSiLeServeurRepond() = runTest {
        val banc = Banc(); banc.api.connecter("c@exemple.fr", "secret")
        val file = FileAttente(banc.magasin) { 1_000_000L }
        val synchro = Synchronisation(banc.api, file, DepotMissions(banc.api, banc.magasin, file), DepotEquipes(banc.api, banc.magasin, file),
            entendus = banc.entendus)
        repeat(3) { banc.entendus.noter(banc.entree(it)) }
        file.ajouter(fr.assistacrise.mobile.domaine.ActionEnAttente.GENRE_POSITION, "", "45.5,4.5", "Position")
        banc.autres.clear()
        synchro.envoyerLaFile(force = true)
        assertTrue(file.actions.value.isEmpty())
        assertEquals(1, banc.lots.size)
        assertTrue(banc.autres.isNotEmpty())                                  // la position est partie
    }
}
