package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** La file et l'accusé radio du serveur (« ✓ A-ident », 12/12/2026). */
class AccuseRadioTest {
    private fun file() = FileAttente(MagasinEnMemoire()) { 1_000_000L }

    /** Un accusé radio n'a pas d'émetteur vérifiable : il marque, il ne retire pas (22/12/2026). */
    @Test fun lAccuseMarqueLeMessageDeTerrainDeCeCodeSansLeSortirDeLaFile() = runTest {
        val f = file()
        f.ajouter(ActionEnAttente.GENRE_MESSAGE_TERRAIN, "t1", """{"type":"ARRIVE","emis_le":"x","identifiant_client":"c0ffee"}""", "Arrivé")
        f.ajouter(ActionEnAttente.GENRE_MESSAGE_TERRAIN, "t1", """{"type":"PAUSE","emis_le":"x","identifiant_client":"0a0b0c"}""", "En pause")
        assertEquals(1, f.accuseDuServeur("c0ffee").size)
        assertEquals(listOf("Arrivé", "En pause"), f.actions.value.map { it.libelle })
        assertTrue(f.actions.value.first().accuseRadio)
        assertFalse(f.actions.value.last().accuseRadio)
        assertTrue(f.accuseDuServeur("ffffff").isEmpty())                     // l'envoi d'un autre téléphone
        // C'est la réponse du serveur par les données qui le fait sortir.
        f.vider(force = true) { Reponse.Ok(Unit) }
        assertTrue(f.actions.value.isEmpty())
    }

    @Test fun unSignalementDAnimauxResteEnFileMarqueAccuse() = runTest {
        val f = file()
        f.ajouter(ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, "s1",
            """{"id":"s1","type_signalement":"MORT","espece":"OVINS","latitude":1.0,"longitude":2.0,"identifiant_client":"abc123","_photo":"photo-1"}""", "Avec photo")
        f.ajouter(ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, "s2",
            """{"id":"s2","type_signalement":"MORT","espece":"OVINS","latitude":1.0,"longitude":2.0,"identifiant_client":"def456"}""", "Sans photo")
        f.accuseDuServeur("abc123")
        f.accuseDuServeur("def456")
        assertEquals(listOf("Avec photo", "Sans photo"), f.actions.value.map { it.libelle })
        assertTrue(f.actions.value.all { it.accuseRadio })
        // Le même accusé entendu une seconde fois (deux passerelles) ne change rien.
        assertTrue(f.accuseDuServeur("abc123").isEmpty())
        assertEquals(2, f.actions.value.size)
    }
}
