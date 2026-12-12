package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

private fun transfert(statut: String = "PREVU") = TransfertAnimaux(id = "t1", lot = "l1", tetesPrevues = 6, statut = statut)

private fun enFile(id: String, cible: String, statut: String, tetes: Int? = null, personne: String = "") = ActionEnAttente(
    id = id, genre = ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT, cible = cible,
    charge = """{"statut":"$statut","tetes":${tetes ?: "null"},"personne":"$personne"}""", libelle = "", creeLe = 0,
)

private fun lire(charge: String): AvancementTransfert? =
    runCatching { kotlinx.serialization.json.Json.decodeFromString(AvancementTransfert.serializer(), charge) }.getOrNull()

class ElevageTest {
    @Test fun leMessageRadioSuitLeFormatDuServeur() {
        // messages_terrain.ecrire_animaux("DIVAGANT", "EQUIDES", 3, 48.19, -3.98, "pres du pont")
        assertEquals("DV·EQ 3 48.19000,-3.98000 pres du pont",
                     MessageAnimaux.ecrire(TypeSignalementAnimaux.DIVAGANT, EspeceElevage.EQUIDES, 3, 48.19, -3.98, "pres du pont"))
        assertEquals("TR·BO", MessageAnimaux.ecrire(TypeSignalementAnimaux.TROUPEAU, EspeceElevage.BOVINS, null, null, null))
        val long = MessageAnimaux.ecrire(TypeSignalementAnimaux.MORT, EspeceElevage.OVINS, 0, null, null, "x".repeat(50))
        assertEquals("MO·OV " + "x".repeat(MessageAnimaux.NOTE_MAX), long)
    }

    @Test fun lesEtapesSeSuiventDansLOrdre() {
        assertEquals(StatutTransfert.CHARGE, StatutTransfert.PREVU.suivante)
        assertEquals(StatutTransfert.EN_ROUTE, StatutTransfert.CHARGE.suivante)
        assertEquals(StatutTransfert.ARRIVE, StatutTransfert.EN_ROUTE.suivante)
        assertEquals(null, StatutTransfert.ARRIVE.suivante)
    }

    @Test fun lesEtapesEnFileSAffichentNonConfirmeesAvecLEcart() {
        val file = listOf(enFile("a", "t1", "CHARGE", 6, "M. Le Gall"), enFile("b", "t1", "EN_ROUTE"), enFile("c", "t1", "ARRIVE", 5, "Mme Riou"))
        val affiche = superposerAvancements(listOf(transfert(), transfert().copy(id = "t2")), file, ::lire)
        val t1 = affiche.first { it.transfert.id == "t1" }
        assertTrue(t1.nonConfirme)
        assertEquals("ARRIVE", t1.transfert.statut)
        assertEquals(6, t1.transfert.tetesChargees)
        assertEquals(5, t1.transfert.tetesArrivees)
        assertEquals(1, t1.transfert.ecart)                       // une bête manque
        assertEquals("M. Le Gall", t1.transfert.remisPar)
        assertEquals("Mme Riou", t1.transfert.recuPar)
        assertFalse(affiche.first { it.transfert.id == "t2" }.nonConfirme)
    }

    @Test fun enRouteSansChargementCompteLesTetesPrevues() {
        val t = appliquerAvancement(transfert(), AvancementTransfert("EN_ROUTE"))
        assertEquals(6, t.tetesChargees)
        assertEquals(0, t.ecart)
    }

    @Test fun uneEtapeRefuseeNeSeSuperposePas() {
        val refusee = enFile("a", "t1", "CHARGE", 4).copy(etat = EtatAction.REFUSEE)
        val affiche = superposerAvancements(listOf(transfert()), listOf(refusee), ::lire).single()
        assertFalse(affiche.nonConfirme)
        assertEquals("PREVU", affiche.transfert.statut)
    }

    @Test fun lesEtapesDUneLivraisonSeSuperposentAvecLaQuantiteLivree() {
        val l = LivraisonAnimaux(id = "v1", nature = "GAZOLE", quantite = 1000.0)
        val file = listOf(
            ActionEnAttente(id = "a", genre = ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON, cible = "v1", charge = """{"statut":"EN_ROUTE"}""", libelle = "", creeLe = 0),
            ActionEnAttente(id = "b", genre = ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON, cible = "v1",
                            charge = """{"statut":"LIVREE","quantite":950.5,"personne":"M. Le Gall"}""", libelle = "", creeLe = 0),
        )
        val affichee = superposerLivraisons(listOf(l), file) {
            runCatching { kotlinx.serialization.json.Json.decodeFromString(AvancementLivraison.serializer(), it) }.getOrNull()
        }.single()
        assertTrue(affichee.nonConfirme)
        assertEquals("LIVREE", affichee.livraison.statut)
        assertEquals(950.5, affichee.livraison.quantiteLivree)
        assertEquals("M. Le Gall", affichee.livraison.recuPar)
        assertEquals("1000 L", l.quantiteLisible())
        assertEquals(StatutLivraison.LIVREE, StatutLivraison.EN_ROUTE.suivante)
        assertEquals(null, StatutLivraison.LIVREE.suivante)
        // Livrée sans quantité saisie : la quantité prévue, comme le serveur.
        assertEquals(1000.0, appliquerAvancementLivraison(l, AvancementLivraison("LIVREE")).quantiteLivree)
    }
}
