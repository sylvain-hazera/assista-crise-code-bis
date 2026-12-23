package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.Compte
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.SignalementAnimaux
import fr.assistacrise.mobile.domaine.StatutLivraison
import fr.assistacrise.mobile.domaine.StatutTransfert
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.respondError
import io.ktor.client.request.HttpRequestData
import io.ktor.client.request.forms.MultiPartFormDataContent
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.http.headersOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

private fun transfertJson(statut: String, chargees: String = "null", arrivees: String = "null") =
    """{"id":"t1","lot":"l1","lot_resume":{"id":"l1","espece":"EQUIDES","espece_libelle":"Équidés","nombre_tetes":8,
    "nom":"","lieu_dit":"Kerlouan","latitude":48.19,"longitude":-3.98,"detenteur_nom":"M. Le Gall","detenteur_telephone":"0600000000"},
    "sens":"ALLER","tetes_prevues":6,"tetes_chargees":$chargees,"tetes_arrivees":$arrivees,"ecart":0,"accueil_nom":"Pré communal",
    "equipe":"e1","equipe_nom":"Équipe équine","statut":"$statut","statut_libelle":"","remis_par":"","recu_par":""}"""

private fun livraisonJson(statut: String, livree: String = "null", recuPar: String = "") =
    """{"id":"v1","lot":"l2","lot_resume":{"id":"l2","espece_libelle":"Porcins","nombre_tetes":1200,"nom":"Porcherie du Moulin",
    "lieu_dit":"Kerhuel","latitude":48.1,"longitude":-3.9,"detenteur_nom":"Mme Riou","detenteur_telephone":"0611111111",
    "eau_potable_requise":true},"nature":"EAU","nature_libelle":"Eau","quantite":8000.0,"quantite_livree":$livree,
    "provenance":"Borne incendie de Pleyben","equipe":"e1","statut":"$statut","statut_libelle":"","recu_par":"$recuPar"}"""

private class BancAnimaux {
    val demandes = mutableListOf<HttpRequestData>()
    var panne = false
    /** Ce que le serveur sait du transfert t1. */
    var statutServeur = "PREVU"
    var serveurAncien = false
    /** Ce que le serveur sait de la livraison v1. */
    var statutLivraison = "PREVUE"
    val magasin = MagasinEnMemoire()
    val session = Session(magasin)
    val file = FileAttente(magasin) { 1_000_000L }
    val api = ClientApi(HttpClient(MockEngine { demande ->
        demandes += demande
        val chemin = demande.url.encodedPath.removePrefix("/api/")
        val entete = headersOf(HttpHeaders.ContentType, "application/json")
        when {
            panne -> respondError(HttpStatusCode.BadGateway)
            serveurAncien && chemin.startsWith("animaux/") -> respond("""{"detail":"Not found."}""", HttpStatusCode.NotFound, entete)
            chemin == "animaux/lots/reference/" ->
                respond("""{"especes":[{"code":"EQUIDES","libelle":"Équidés","eau_litres_tete":40,"nourriture_kg_tete":10}],
                    "types_signalement":[{"code":"DIVAGANT","libelle":"Animaux en liberté"}]}""", HttpStatusCode.OK, entete)
            chemin == "animaux/transferts/" -> respond("[${transfertJson(statutServeur)}]", HttpStatusCode.OK, entete)
            chemin == "animaux/transferts/t1/avancer/" -> {
                // Le serveur refuse une étape déjà franchie.
                val ordre = listOf("PREVU", "CHARGE", "EN_ROUTE", "ARRIVE")
                val voulu = ordre.firstOrNull { (demande.body as? io.ktor.http.content.TextContent)?.text?.contains("\"$it\"") == true }
                if (voulu == null || statutServeur !in ordre || ordre.indexOf(voulu) <= ordre.indexOf(statutServeur)) {
                    respond("""{"detail":"Étape impossible depuis l'état actuel du transfert."}""", HttpStatusCode.BadRequest, entete)
                } else {
                    statutServeur = voulu
                    respond(transfertJson(voulu, chargees = "6"), HttpStatusCode.OK, entete)
                }
            }
            chemin == "animaux/livraisons/" -> respond("[${livraisonJson(statutLivraison)}]", HttpStatusCode.OK, entete)
            chemin == "animaux/livraisons/v1/avancer/" -> {
                val ordre = listOf("PREVUE", "EN_ROUTE", "LIVREE")
                val voulu = ordre.firstOrNull { (demande.body as? io.ktor.http.content.TextContent)?.text?.contains("\"$it\"") == true }
                if (voulu == null || statutLivraison !in ordre || ordre.indexOf(voulu) <= ordre.indexOf(statutLivraison)) {
                    respond("""{"detail":"Étape impossible depuis l'état actuel de la livraison."}""", HttpStatusCode.BadRequest, entete)
                } else {
                    statutLivraison = voulu
                    respond(livraisonJson(voulu, livree = if (voulu == "LIVREE") "7500.0" else "null"), HttpStatusCode.OK, entete)
                }
            }
            chemin == "animaux/signalements/" -> respond("""{"id":"s9","statut":"OUVERT"}""", HttpStatusCode.Created, entete)
            chemin == "teams/mes-equipes/" -> respond("""[{"id":"e1","name":"Équipe équine"}]""", HttpStatusCode.OK, entete)
            else -> respond("{}", HttpStatusCode.OK, entete)
        }
    }), "https://exemple.test/api", session)
    private var n = 0
    val animaux = DepotAnimaux(api, magasin, file, { session.compte.value?.id }) { "cle${n++}" }
    val equipes = DepotEquipes(api, magasin, file)
    /** Ce qui est parti sur la radio de l'équipe. */
    val radio = mutableListOf<String>()
    val synchro = Synchronisation(api, file, DepotMissions(api, magasin, file), equipes,
                                  radio = EmetteurRadio { _, texte -> radio += texte; "MESHCORE" }, animaux = animaux)

    suspend fun connecte() = apply { session.ouvrir("A", "R", Compte(id = "9c1e0b44-0000-0000-0000-000000000000")) }
    fun envoisVers(chemin: String) = demandes.filter { it.method == HttpMethod.Post && it.url.encodedPath.endsWith(chemin) }
}

private fun signalement(id: String = "s1") =
    SignalementAnimaux(id = id, type = "DIVAGANT", espece = "EQUIDES", nombre = 3, latitude = 48.19, longitude = -3.98, commentaire = "Près du pont")

class AnimauxTest {
    @Test fun laReferenceEtLesTransfertsSontGardesPourLeHorsReseau() = runTest {
        val banc = BancAnimaux().connecte()
        banc.animaux.chargerReference()
        banc.animaux.rafraichirTransferts()
        assertEquals("Équidés", banc.animaux.reference.value.especes.single().libelle)
        val t = banc.animaux.transferts.value.single()
        assertEquals("0600000000", t.lotResume?.detenteurTelephone)
        assertEquals("Pré communal", t.destination)
        // Relu du magasin par un dépôt neuf (redémarrage du téléphone), sans réseau.
        banc.panne = true
        val relu = DepotAnimaux(banc.api, banc.magasin, banc.file) { "x" }.also { it.restaurer() }
        relu.rafraichirTransferts()
        assertEquals(1, relu.transferts.value.size)
        assertEquals(1, relu.reference.value.especes.size)
    }

    @Test fun leSignalementEtSaPhotoAttendentLeReseauPuisPartentEnUnFormulaire() = runTest {
        val banc = BancAnimaux().connecte()
        banc.panne = true
        banc.animaux.signaler(signalement(), byteArrayOf(1, 2, 3), "Animaux : en liberté")
        banc.synchro.envoyerLaFile(force = true)
        val enFile = banc.animaux.signalementsEnFile().single()
        assertNotNull(enFile.clePhoto)
        assertNotNull(banc.magasin.lire(enFile.clePhoto!!))                 // la photo attend, chiffrée

        banc.panne = false
        banc.demandes.clear()
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
        val envoi = banc.envoisVers("animaux/signalements/").single()
        assertTrue(envoi.body is MultiPartFormDataContent)
        assertNull(banc.magasin.lire(enFile.clePhoto!!))                    // partie : effacée du téléphone
    }

    @Test fun unServeurPasEncoreAJourGardeLeSignalementEnFile() = runTest {
        val banc = BancAnimaux().connecte()
        banc.serveurAncien = true
        banc.animaux.signaler(signalement(), null, "Animaux")
        banc.synchro.envoyerLaFile(force = true)
        val restante = banc.file.actions.value.single()
        assertEquals(EtatAction.EN_ATTENTE, restante.etat)
    }

    @Test fun lesEtapesDuTransfertPartentDansLOrdreEtSAffichentAussitot() = runTest {
        val banc = BancAnimaux().connecte()
        banc.animaux.rafraichirTransferts()
        banc.panne = true
        banc.animaux.avancer("t1", StatutTransfert.CHARGE, 6, "M. Le Gall", "Chargé")
        banc.animaux.avancer("t1", StatutTransfert.EN_ROUTE, null, "", "En route")
        banc.synchro.envoyerLaFile(force = true)
        val affiche = banc.animaux.transfertsAffiches().single()
        assertTrue(affiche.nonConfirme)
        assertEquals("EN_ROUTE", affiche.transfert.statut)
        assertEquals("M. Le Gall", affiche.transfert.remisPar)

        banc.panne = false
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
        assertEquals("EN_ROUTE", banc.statutServeur)
        assertEquals("EN_ROUTE", banc.animaux.transfertsAffiches().single().transfert.statut)
    }

    @Test fun uneEtapeDejaRecueParLeServeurSortDeLaFileSansErreur() = runTest {
        val banc = BancAnimaux().connecte()
        banc.statutServeur = "CHARGE"                      // le premier envoi est arrivé, l'accusé s'est perdu
        banc.animaux.avancer("t1", StatutTransfert.CHARGE, 6, "", "Chargé")
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
    }

    @Test fun uneEtapeImpossibleResteVisibleCommeRefusee() = runTest {
        val banc = BancAnimaux().connecte()
        banc.statutServeur = "PREVU"
        banc.animaux.avancer("t1", StatutTransfert.ARRIVE, 5, "", "Arrivé")
        banc.statutServeur = "ANNULE"                      // annulé par la cellule entre-temps
        banc.synchro.envoyerLaFile(force = true)
        val restante = banc.file.actions.value.single()
        assertEquals(ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT, restante.genre)
        assertEquals(EtatAction.REFUSEE, restante.etat)
    }

    @Test fun lesLivraisonsSontGardeesEtLeursEtapesPartentDansLOrdre() = runTest {
        val banc = BancAnimaux().connecte()
        banc.animaux.rafraichirLivraisons()
        val l = banc.animaux.livraisons.value.single()
        assertTrue(l.lotResume!!.eauPotableRequise)
        assertEquals("8000 L", l.quantiteLisible())
        assertEquals("Borne incendie de Pleyben", l.provenance)

        banc.panne = true
        banc.animaux.avancerLivraison("v1", StatutLivraison.EN_ROUTE, null, "", "En route")
        banc.animaux.avancerLivraison("v1", StatutLivraison.LIVREE, 7500.0, "Mme Riou", "Livrée")
        banc.synchro.envoyerLaFile(force = true)
        val affichee = banc.animaux.livraisonsAffichees().single()
        assertTrue(affichee.nonConfirme)
        assertEquals("LIVREE", affichee.livraison.statut)
        assertEquals(7500.0, affichee.livraison.quantiteLivree)
        assertEquals("Mme Riou", affichee.livraison.recuPar)
        // Relue hors réseau par un dépôt neuf.
        val relu = DepotAnimaux(banc.api, banc.magasin, banc.file) { "x" }.also { it.restaurer() }
        assertEquals(1, relu.livraisons.value.size)

        banc.panne = false
        banc.demandes.clear()                                  // la tentative pendant la panne ne compte pas
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
        assertEquals("LIVREE", banc.statutLivraison)
        assertEquals(2, banc.envoisVers("animaux/livraisons/v1/avancer/").size)
    }

    @Test fun uneLivraisonDejaEnregistreeSortDeLaFileSansErreur() = runTest {
        val banc = BancAnimaux().connecte()
        banc.statutLivraison = "EN_ROUTE"                  // le premier envoi est arrivé, l'accusé s'est perdu
        banc.animaux.avancerLivraison("v1", StatutLivraison.EN_ROUTE, null, "", "En route")
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
    }

    @Test fun uneLivraisonAnnuleeEntreTempsResteVisibleCommeRefusee() = runTest {
        val banc = BancAnimaux().connecte()
        banc.animaux.avancerLivraison("v1", StatutLivraison.LIVREE, 8000.0, "", "Livrée")
        banc.statutLivraison = "ANNULEE"
        banc.synchro.envoyerLaFile(force = true)
        val restante = banc.file.actions.value.single()
        assertEquals(ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON, restante.genre)
        assertEquals(EtatAction.REFUSEE, restante.etat)
    }

    // --- Un seul flux, un seul code (12/12/2026) ---------------------------------------

    @Test fun sansReseauLeSignalementPartParRadioAvecLeMemeCodeQueParLesDonnees() = runTest {
        val banc = BancAnimaux().connecte()
        banc.equipes.rafraichir()
        banc.panne = true
        val enFile = banc.animaux.signaler(signalement().copy(equipe = "e1"), null, "Animaux : en liberté")
        val ident = enFile.identifiant
        assertTrue(Regex("[0-9a-f]{6}").matches(ident))
        assertEquals(ident, enFile.champs()["identifiant_client"])          // le code part aussi par les données
        banc.synchro.envoyerLaFile(force = true)
        banc.synchro.envoyerLaFile(force = true)
        // Une seule fois sur la radio, avec le même code, hors mission.
        val etiquette = banc.radio.single()
        assertTrue(etiquette.startsWith("⚑ANI ------.9c1e0b.$ident "), etiquette)
        assertTrue(etiquette.endsWith("DV·EQ 3 48.19000,-3.98000 Près du pont"), etiquette)
        val action = banc.file.actions.value.single()
        assertTrue(action.parRadio)                                          // reste en file pour les données
        // Le serveur l'a entendu : « ✓ A-ident » le marque accusé ; il reste en file jusqu'à la
        // réponse du serveur par les données (22/12/2026 : un accusé radio n'a pas d'émetteur vérifiable).
        assertEquals(1, banc.synchro.accuseDuServeur(ident))
        assertTrue(banc.file.actions.value.single().accuseRadio)
        banc.synchro.envoyerLaFile(force = true)
        assertEquals(1, banc.radio.size)                                     // et ne repart pas sur l'air
        banc.panne = false
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
    }

    @Test fun avecPhotoLAccuseRadioGardeLeSignalementPourQueLesDonneesApportentLaPhoto() = runTest {
        val banc = BancAnimaux().connecte()
        banc.equipes.rafraichir()
        banc.panne = true
        val enFile = banc.animaux.signaler(signalement(), byteArrayOf(4, 5, 6), "Animaux")
        banc.synchro.envoyerLaFile(force = true)
        assertEquals(1, banc.radio.size)                                     // sans équipe notée : la première de mes équipes
        banc.synchro.accuseDuServeur(enFile.identifiant)
        assertTrue(banc.file.actions.value.single().accuseRadio)
        assertNotNull(banc.magasin.lire(enFile.clePhoto!!))

        banc.panne = false
        banc.demandes.clear()
        banc.synchro.envoyerLaFile(force = true)
        assertTrue(banc.file.actions.value.isEmpty())
        assertEquals(1, banc.envoisVers("animaux/signalements/").size)      // le serveur dédoublonne et joint la photo
        assertEquals(1, banc.radio.size)                                     // rien de plus sur la radio
        assertNull(banc.magasin.lire(enFile.clePhoto!!))
    }
}
