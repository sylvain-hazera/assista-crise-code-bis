package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** APK pilotage (01/12/2026) : relais natif et poste hors connexion. */
class PostePilotageTest {

    private class FausseRadio(override val protocole: String = "MESHCORE") : RadioRelayee {
        override val transport = "WIFI"
        val directs = mutableListOf<Pair<String, String>>()
        val canaux = mutableListOf<Pair<String, String>>()
        var decrite = true
        override fun identite(): JsonObject? = if (!decrite) null else buildJsonObject {
            if (protocole == "MESHCORE") put("pubkey_hex", "ab".repeat(32)) else put("node_num", 1234L)
            put("nom", "SH9")
        }
        override fun nomsDesCanaux() = listOf("CriseGier")
        override suspend fun envoyerDirect(destinataire: String, texte: String) = directs.add(destinataire to texte)
        override suspend fun envoyerSurCanal(nomCanal: String, texte: String) = canaux.add(nomCanal to texte)
        val bruts = mutableListOf<String>()
        override suspend fun envoyerBrut(paquetHex: String) = bruts.add(paquetHex)
        override val emissionBrute = protocole == "MESHCORE"
    }

    /** Un faux serveur : note les appels, rend ce qu'on lui a préparé par « MÉTHODE chemin ». */
    private class FauxServeur(var injoignable: Boolean = false) {
        val appels = mutableListOf<Triple<String, String, JsonObject?>>()
        val reponses = mutableMapOf<String, JsonElement>()
        suspend fun appeler(m: String, c: String, corps: JsonObject?): Reponse<JsonElement> {
            appels += Triple(m, c, corps)
            if (injoignable) return Reponse.Injoignable("hors ligne")
            return Reponse.Ok(reponses["$m $c"] ?: reponses["$m ${c.substringBefore('?')}"] ?: JsonObject(emptyMap()))
        }
    }

    private val session = buildJsonObject { put("session", "s1"); put("compagnon", "c1"); put("nom", "SH9") }

    @Test fun lesPaquetsDeCanalMeshCorePartentEnBrut() = runTest {
        val s = FauxServeur()
        s.reponses["POST relais-serie/"] = session
        s.reponses["GET messages-canal-meshcore/a-envoyer/"] = buildJsonArray {
            add(buildJsonObject { put("id", "k1"); put("contenu", "Point à 14h"); put("paquet_hex", "14aabb") })
            add(buildJsonObject { put("id", "k2"); put("contenu", "sur emplacement"); put("canal_idx", 3) })
        }
        val radio = FausseRadio()
        assertTrue(CycleRelais(s::appeler, radio).tour())
        assertEquals(listOf("14aabb"), radio.bruts)
        val marque = s.appels.single { it.first == "PATCH" && it.second.startsWith("messages-canal-meshcore/k1/") }
        assertEquals("ENVOYE", marque.third!!["statut"]!!.jsonPrimitive.content)
    }

    @Test fun unTourOuvreLaSessionDeposeLesRecusEmetLaFileEtLaMarque() = runTest {
        val s = FauxServeur()
        s.reponses["POST relais-serie/"] = session
        s.reponses["GET messages-meshcore/a-envoyer/"] = buildJsonArray {
            add(buildJsonObject { put("id", "m1"); put("contenu", "Rentrez à la base"); put("contact_pubkey_hex", "cd".repeat(32)) })
        }
        val radio = FausseRadio()
        val relais = CycleRelais(s::appeler, radio)
        relais.directRecu("ef".repeat(32), "Arrivés sur zone")
        assertTrue(relais.tour())
        val ouverture = s.appels.first()
        assertEquals("relais-serie/", ouverture.second)
        assertEquals("MESHCORE", ouverture.third!!["protocole"]!!.jsonPrimitive.content)
        assertEquals("WIFI", ouverture.third!!["transport"]!!.jsonPrimitive.content)
        val depot = s.appels.first { it.first == "POST" && it.second == "messages-meshcore/" }.third!!
        assertEquals("ENTRANT", depot["direction"]!!.jsonPrimitive.content)
        assertEquals("c1", depot["compagnon"]!!.jsonPrimitive.content)
        assertEquals(listOf("cd".repeat(32) to "Rentrez à la base"), radio.directs)
        val marque = s.appels.first { it.first == "PATCH" }
        assertEquals("messages-meshcore/m1/", marque.second)
        assertEquals("ENVOYE", marque.third!!["statut"]!!.jsonPrimitive.content)
        assertEquals(CycleRelais.Etat(compagnon = "c1", nom = "SH9", relayes = 1, emis = 1, enAttente = 0), relais.etat)
    }

    @Test fun sansReseauRienNeSePerd() = runTest {
        val s = FauxServeur(injoignable = true)
        val relais = CycleRelais(s::appeler, FausseRadio())
        relais.directRecu("ef".repeat(32), "Arrivés")
        assertFalse(relais.tour())
        assertEquals(1, relais.etat.enAttente)
        s.injoignable = false
        s.reponses["POST relais-serie/"] = session
        assertTrue(relais.tour())
        assertEquals(0, relais.etat.enAttente)
    }

    @Test fun radioPasEncoreDecriteRienNePart() = runTest {
        val s = FauxServeur()
        val radio = FausseRadio().apply { decrite = false }
        assertFalse(CycleRelais(s::appeler, radio).tour())
        assertTrue(s.appels.isEmpty())
    }

    @Test fun meshtasticCanauxEtDirectsParNumero() = runTest {
        val s = FauxServeur()
        s.reponses["POST relais-serie/"] = session
        s.reponses["GET canaux-meshtastic/"] = buildJsonArray { add(buildJsonObject { put("id", "k1"); put("nom", "CriseGier") }) }
        s.reponses["GET messages-canal-meshtastic/a-envoyer/"] = buildJsonArray { add(buildJsonObject { put("id", "x1"); put("contenu", "@ALPHA point") }) }
        val radio = FausseRadio("MESHTASTIC")
        val relais = CycleRelais(s::appeler, radio)
        relais.canalMeshtasticRecu("criseGier", 77L, "Reçu")
        assertTrue(relais.tour())
        val depot = s.appels.first { it.second.startsWith("messages-canal-meshtastic/?compagnon=c1") }.third!!
        assertEquals("k1", depot["canal"]!!.jsonPrimitive.content)
        assertEquals(listOf("CriseGier" to "@ALPHA point"), radio.canaux)
        assertTrue(s.appels.any { it.first == "PATCH" && it.second == "messages-canal-meshtastic/x1/?compagnon=c1" })
    }

    @Test fun mainCouranteHorsLigneEnFileAvecHeureEtCle() = runTest {
        val magasin = MagasinEnMemoire()
        val file = FileAttente(magasin) { 0L }
        var n = 0
        val poste = PosteHorsLigne(magasin, file, { 1_796_160_903_000L }) { "cle-${++n}" }
        assertNull(poste.ecrire("sans crise"))                            // pas de crise choisie : rien
        poste.choisirCrise("cr1", "Crue de la Garonne")
        val e = poste.ecrire("Équipe Alpha jointe par radio", origine = "radio")!!
        val action = file.actions.value.single()
        assertEquals(ActionEnAttente.GENRE_DEPOT, action.genre)
        assertEquals("journal-collectivite/", action.cible)
        val corps = kotlinx.serialization.json.Json.parseToJsonElement(action.charge).jsonObject
        assertEquals("cr1", corps["crise"]!!.jsonPrimitive.content)
        assertEquals("cle-1", corps["cle_client"]!!.jsonPrimitive.content)
        assertEquals(PosteHorsLigne.isoUtc(1_796_160_903_000L), corps["date_evenement"]!!.jsonPrimitive.content)
        assertFalse(poste.remise(e))
        // Relu après redémarrage.
        val relu = PosteHorsLigne(magasin, file, { 0L }) { "x" }.apply { restaurer() }
        assertEquals("Crue de la Garonne", relu.crise.value?.nom)
        assertEquals("Équipe Alpha jointe par radio", relu.entrees.value.single().texte)
    }

    @Test fun criseCreeeHorsLigneLesEntreesAttendentLeRattachement() = runTest {
        val magasin = MagasinEnMemoire()
        val file = FileAttente(magasin) { 0L }
        var n = 0
        val poste = PosteHorsLigne(magasin, file, { 1_796_160_903_000L }) { "cle-${++n}" }
        poste.choisirCrise(PosteHorsLigne.CriseDuPoste("local-abc", "Feu de cuve", code = "C-ZZ99", canal = "#ac-fr-crise-feu",
                                                       type = "INCENDIE", lat = 44.81, lon = -0.58))
        val e = poste.ecrire("Arrivée sur zone")!!
        assertTrue(file.actions.value.isEmpty())                          // rien ne part vers une crise inconnue
        assertFalse(poste.remise(e))
        assertEquals(1, poste.rattacher("local-abc", "srv-1", "Feu de cuve"))
        val corps = kotlinx.serialization.json.Json.parseToJsonElement(file.actions.value.single().charge).jsonObject
        assertEquals("srv-1", corps["crise"]!!.jsonPrimitive.content)
        assertEquals(PosteHorsLigne.isoUtc(1_796_160_903_000L), corps["date_evenement"]!!.jsonPrimitive.content)
        assertEquals("srv-1", poste.crise.value?.id)
        assertEquals(0, poste.rattacher("local-abc", "srv-1", "Feu de cuve"))  // une seule fois
    }

    @Test fun heureIso() {
        assertEquals("1970-01-01T00:00:00Z", PosteHorsLigne.isoUtc(0))
        assertEquals("2026-12-01T20:15:03Z", PosteHorsLigne.isoUtc(1_796_156_103_000L))
        assertEquals("2024-02-29T12:00:00Z", PosteHorsLigne.isoUtc(1_709_208_000_000L))
    }

    @Test fun copieDeSituation() = runTest {
        val poste = PosteHorsLigne(MagasinEnMemoire(), FileAttente(MagasinEnMemoire()) { 0L }, { 42L }) { "k" }
        poste.retenir("situation", """{"radio":{}}""")
        assertEquals(PosteHorsLigne.Copie("""{"radio":{}}""", 42L), poste.copie("situation"))
        assertNull(poste.copie("centres"))
    }
}
