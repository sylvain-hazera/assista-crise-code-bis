package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.Compte
import fr.assistacrise.mobile.domaine.Dossier
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.respondError
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Consignes d'accès et SITAC sur le téléphone (01/01/2027). */
class ConsignesEtSituationTest {
    private var panne = false
    private var refus = false
    private var texte = "Clé chez Mme Petit"
    private val lues = mutableListOf<String>()
    private val magasin = MagasinEnMemoire()
    private val session = Session(magasin)
    private val api = ClientApi(HttpClient(MockEngine { demande ->
        val chemin = demande.url.encodedPath.removePrefix("/api/")
        lues += chemin
        val entete = headersOf(HttpHeaders.ContentType, "application/json")
        when {
            panne -> respondError(HttpStatusCode.BadGateway)
            refus && (chemin == "dossiers/d1/" || chemin == "sitac/") -> respond("""{"detail":"non"}""", HttpStatusCode.Forbidden, entete)
            chemin == "dossiers/d1/" -> respond("""{"id":"d1","consignes_acces":"$texte"}""", HttpStatusCode.OK, entete)
            chemin == "dossiers/d2/" -> respond("""{"id":"d2","consignes_acces":null}""", HttpStatusCode.OK, entete)
            chemin == "carte-terrain/perimetre/" -> respond("""{"raison":"engagement","crises":[{"id":"c1","nom":"Crue","latitude":44.8,"longitude":-0.5}]}""", HttpStatusCode.OK, entete)
            chemin == "sitac/" -> respond("""{"crise":{"id":"${demande.url.parameters["crise"]}","nom":"Crue","essai":false,"close":false,"position":null},
                "etablie_le":"2027-01-01T08:00:00Z","peut_ecrire":false,"genres":[{"code":"ROUTE_BARREE"}],"points":[],"signalements":[],
                "objets":[{"id":"o1","genre":"ROUTE_BARREE","genre_libelle":"Route barrée","forme":"LIGNE","couleur":"#b91c1c",
                  "geometrie":{"type":"LineString","coordinates":[[-0.5,44.8],[-0.6,44.9]]},"libelle":"RD 10","etat":"PREVU"}],
                "moyens":[{"id":"e1","nom":"Équipe 1","effectif":4,"vehicules":["VPI 2"],"statut":"EN_INTERVENTION","position":[-0.5,44.8],
                  "source":"TELEPHONE","source_libelle":"position du téléphone","horodatage":null,"pose":null},
                  {"id":"e2","nom":"Équipe 2","effectif":1,"vehicules":[],"statut":"DISPONIBLE","position":null}]}""", HttpStatusCode.OK, entete)
            chemin == "manifestations/" -> respond("""{"manifestations":[],"associations_organisees":[]}""", HttpStatusCode.OK, entete)
            else -> respond("[]", HttpStatusCode.OK, entete)
        }
    }), "https://exemple.test/api", session)

    private fun dossiers() = DepotDossiers(api, magasin, FileAttente(magasin) { 1L }) { "cle" }
    private fun carte() = DepotCarteTerrain(api, magasin, { null }, { 0L })
    private val avec = Dossier(id = "d1", equipe = "t1", statut = "AFFECTE", consignesAcces = true)
    private val sans = Dossier(id = "d2", equipe = "t1", statut = "AFFECTE")

    @Test fun lesConsignesSontLuesDAvanceEtRelisiblesSansReseau() = runTest {
        session.ouvrir("A", "R", Compte(id = "u1"))
        dossiers().preparerConsignes(listOf(avec, sans))
        assertFalse("dossiers/d2/" in lues)                    // rien à lire : rien demandé
        panne = true
        val relu = dossiers().apply { restaurerConsignes() }
        relu.rafraichirConsignes("d1")
        assertEquals(mapOf("d1" to "Clé chez Mme Petit"), relu.consignes.value)
    }

    @Test fun ellesQuittentLeTelephoneAvecLeDossier() = runTest {
        session.ouvrir("A", "R", Compte(id = "u1"))
        val depot = dossiers()
        depot.preparerConsignes(listOf(avec))
        texte = "Digicode changé"
        depot.rafraichirConsignes("d1")
        assertEquals("Digicode changé", depot.consignes.value["d1"])
        depot.preparerConsignes(listOf(avec.copy(statut = "RESOLU")))
        assertTrue(depot.consignes.value.isEmpty() && "consignes-acces" !in magasin.contenu)
        depot.preparerConsignes(listOf(avec))
        refus = true                                           // le dossier est confié à une autre équipe
        depot.rafraichirConsignes("d1")
        assertTrue(depot.consignes.value.isEmpty() && "consignes-acces" !in magasin.contenu)
    }

    @Test fun laSituationEstGardeeHorsReseauEtRetireeSurRefus() = runTest {
        session.ouvrir("A", "R", Compte(id = "u1"))
        carte().rafraichir()
        val relue = carte().apply { restaurer() }.situations.value.single()
        val route = relue.objets.single()
        assertEquals("Route barrée : RD 10 (prévu)", route.titre)
        assertEquals(44.8 to -0.5, route.repere())
        assertTrue(route.geojson()!!.contains("\"prevu\":\"oui\"") && route.geojson()!!.contains("LineString"))
        assertEquals("4 personnes · VPI 2 · En intervention", relue.moyens[0].resume())
        assertTrue(relue.moyens[0].geojson()!!.contains("[-0.5,44.8]"))
        assertEquals(null, relue.moyens[1].geojson())
        refus = true
        val apres = carte().apply { restaurer(); rafraichir() }
        assertTrue(apres.situations.value.isEmpty())
    }
}
