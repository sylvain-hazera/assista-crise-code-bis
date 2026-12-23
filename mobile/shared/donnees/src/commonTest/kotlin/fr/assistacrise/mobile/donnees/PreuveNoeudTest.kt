package fr.assistacrise.mobile.donnees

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
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Prouver qu'on détient le nœud radio relié au téléphone (22/12/2026). */
class PreuveNoeudTest {
    private val enJson = headersOf(HttpHeaders.ContentType, "application/json")
    private val compte = """{"access":"A1","refresh":"R1","user":{"id":"u1","email":"c@exemple.fr","first_name":"L","last_name":"M","type":"UTIL_SIMPLE"}}"""
    private val cle = "ab".repeat(32)

    private inner class Banc(val routeConnue: Boolean = true) {
        var reseau = true
        var codeAttendu = "K7P2QX"
        var prouveAilleurs = false
        val demandes = mutableListOf<HttpRequestData>()
        val magasin = MagasinEnMemoire()
        val api = ClientApi(HttpClient(MockEngine { d ->
            demandes += d
            val chemin = d.url.encodedPath
            val corps = (d.body as? TextContent)?.text.orEmpty()
            when {
                chemin.endsWith("token/") -> respond(compte, HttpStatusCode.OK, enJson)
                !reseau -> respond("", HttpStatusCode.ServiceUnavailable)
                !routeConnue -> respond("""{"detail":"Not found."}""", HttpStatusCode.NotFound, enJson)
                chemin.endsWith("preuve-noeud/demander/") -> respond(
                    """{"id":"p1","nonce_hex":"${"0f".repeat(32)}","expire_le":"2026-12-22T10:10:00Z","code_par_radio":true}""", HttpStatusCode.Created, enJson)
                chemin.endsWith("preuve-noeud/p1/confirmer/") ->
                    if ("\"signature_hex\":\"${"5a".repeat(64)}\"" in corps) respond("""{"prouve":true,"methode":"SIGNATURE"}""", HttpStatusCode.OK, enJson)
                    else if ("\"code\":\"$codeAttendu\"" in corps) respond("""{"prouve":true,"methode":"CODE_RADIO"}""", HttpStatusCode.OK, enJson)
                    else respond("""{"detail":"Code incorrect."}""", HttpStatusCode.BadRequest, enJson)
                d.method == HttpMethod.Get && chemin.endsWith("preuve-noeud/") -> respond(
                    """[{"id":"p1","protocole":"MESHTASTIC","node_num":305419896,"prouve":$prouveAilleurs,"methode":${if (prouveAilleurs) "\"CODE_RADIO\"" else "null"}}]""",
                    HttpStatusCode.OK, enJson)
                else -> respond("[]", HttpStatusCode.OK, enJson)
            }
        }), "https://exemple.test/api", Session(magasin))
        val preuves = DepotPreuveNoeud(api, magasin, { 1_000_000L }, { 2_000_000L })
        suspend fun pret() { api.connecter("c@exemple.fr", "secret"); demandes.clear() }
    }

    @Test fun leCodeEstLuTelQuIlArriveEtRienDAutre() {
        assertEquals("K7P2QX", DepotPreuveNoeud.lireCode("AC-PREUVE K7P2QX"))
        assertEquals("k7p2qx", DepotPreuveNoeud.lireCode("  AC-PREUVE  k7p2qx "))
        assertEquals("K7P2QX", DepotPreuveNoeud.lireCode("Passerelle: AC-PREUVE K7P2QX"))       // MeshCore préfixe l'auteur
        assertNull(DepotPreuveNoeud.lireCode("AC-PREUVE K7P2"))
        assertNull(DepotPreuveNoeud.lireCode("voici AC-PREUVE K7P2QX pour toi"))
        assertNull(DepotPreuveNoeud.lireCode("AC-PREUVE K7P2QX1"))
    }

    @Test fun meshCoreLaSignatureDuNonceProuveLeNoeud() = runTest {
        val banc = Banc(); banc.pret()
        val demande = (banc.preuves.demander("MESHCORE", pubkeyHex = cle.uppercase()) as Reponse.Ok).valeur
        val corps = (banc.demandes.single().body as TextContent).text
        assertTrue("\"protocole\":\"MESHCORE\"" in corps && "\"pubkey_hex\":\"$cle\"" in corps && "node_num" !in corps)
        assertEquals("0f".repeat(32), demande.nonceHex)
        assertFalse(demande.prouve)
        assertTrue(banc.preuves.attendUnCode("MESHCORE", cle))
        val r = banc.preuves.confirmerParSignature(demande.preuve, "5a".repeat(64)) as Reponse.Ok
        assertTrue(r.valeur.prouve)
        assertEquals("SIGNATURE", r.valeur.methode)
        assertFalse(banc.preuves.attendUnCode("MESHCORE", cle))
        // Gardé d'un lancement à l'autre.
        val relu = DepotPreuveNoeud(banc.api, banc.magasin, { 1_000_000L }, { null }); relu.restaurer()
        assertTrue(relu.pour("MESHCORE", cle)!!.prouve)
    }

    @Test fun meshtasticLeCodeRecuParRadioEstRenvoyeToutSeul() = runTest {
        val banc = Banc(); banc.pret()
        banc.preuves.demander("MESHTASTIC", nodeNum = 305419896)
        assertTrue("\"node_num\":305419896" in (banc.demandes.single().body as TextContent).text)
        // Un message direct ordinaire n'est pas un code ; le code d'un autre protocole non plus.
        assertNull(banc.preuves.codeRecu("MESHTASTIC", "305419896", "Bien reçu, on arrive"))
        assertNull(banc.preuves.codeRecu("MESHCORE", null, "AC-PREUVE K7P2QX"))
        val r = banc.preuves.codeRecu("MESHTASTIC", "305419896", "AC-PREUVE K7P2QX")!!
        assertTrue(r.prouve)
        assertEquals("CODE_RADIO", r.methode)
    }

    @Test fun horsReseauLeCodeEstGardePuisPartAuRetour() = runTest {
        val banc = Banc(); banc.pret()
        banc.preuves.demander("MESHTASTIC", nodeNum = 305419896)
        banc.reseau = false
        val garde = banc.preuves.codeRecu("MESHTASTIC", "305419896", "AC-PREUVE K7P2QX")!!
        assertFalse(garde.prouve)
        assertEquals("K7P2QX", garde.codeRecu)
        banc.reseau = true
        banc.preuves.reprendre()
        assertTrue(banc.preuves.pour("MESHTASTIC", "305419896")!!.prouve)
    }

    @Test fun unCodeRefuseLaisseLeNoeudDeclareSansBoucler() = runTest {
        val banc = Banc(); banc.pret()
        banc.preuves.demander("MESHTASTIC", nodeNum = 305419896)
        val r = banc.preuves.codeRecu("MESHTASTIC", "305419896", "AC-PREUVE ZZZZZZ")!!
        assertFalse(r.prouve)
        assertNull(r.codeRecu)
        assertEquals("Code incorrect.", r.erreur)
        banc.demandes.clear()
        banc.preuves.reprendre()
        assertTrue(banc.demandes.none { it.url.encodedPath.endsWith("confirmer/") })
        // La preuve faite depuis un autre appareil se voit à la relecture.
        banc.prouveAilleurs = true
        banc.preuves.reprendre()
        assertTrue(banc.preuves.pour("MESHTASTIC", "305419896")!!.prouve)
    }

    @Test fun unServeurPasEncoreAJourRepond404SansRienGarder() = runTest {
        val banc = Banc(routeConnue = false); banc.pret()
        val r = banc.preuves.demander("MESHCORE", pubkeyHex = cle)
        assertEquals(404, (r as Reponse.Refus).code)
        assertTrue(banc.preuves.rattachements.value.isEmpty())
        assertEquals(404, (banc.preuves.rafraichir() as Reponse.Refus).code)
    }
}
