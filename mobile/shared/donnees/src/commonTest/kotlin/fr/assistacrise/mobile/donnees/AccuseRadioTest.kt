package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** La file et l'accusé radio du serveur (« ✓ A-ident », 12/12/2026). */
class AccuseRadioTest {
    private fun file() = FileAttente(MagasinEnMemoire()) { 1_000_000L }

    @Test fun lAccuseRetireLeMessageDeTerrainDeCeCode() = runTest {
        val f = file()
        f.ajouter(ActionEnAttente.GENRE_MESSAGE_TERRAIN, "t1", """{"type":"ARRIVE","emis_le":"x","identifiant_client":"c0ffee"}""", "Arrivé")
        f.ajouter(ActionEnAttente.GENRE_MESSAGE_TERRAIN, "t1", """{"type":"PAUSE","emis_le":"x","identifiant_client":"0a0b0c"}""", "En pause")
        assertEquals(1, f.accuseDuServeur("c0ffee").size)
        assertEquals(listOf("En pause"), f.actions.value.map { it.libelle })
        assertTrue(f.accuseDuServeur("ffffff").isEmpty())                     // l'envoi d'un autre téléphone
    }

    @Test fun unSignalementDAnimauxAvecPhotoResteEnFileMarqueAccuse() = runTest {
        val f = file()
        f.ajouter(ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, "s1",
            """{"id":"s1","type_signalement":"MORT","espece":"OVINS","latitude":1.0,"longitude":2.0,"identifiant_client":"abc123","_photo":"photo-1"}""", "Avec photo")
        f.ajouter(ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, "s2",
            """{"id":"s2","type_signalement":"MORT","espece":"OVINS","latitude":1.0,"longitude":2.0,"identifiant_client":"def456"}""", "Sans photo")
        f.accuseDuServeur("abc123")
        f.accuseDuServeur("def456")
        val restante = f.actions.value.single()
        assertEquals("Avec photo", restante.libelle)
        assertTrue(restante.accuseRadio)
        // Le même accusé entendu une seconde fois (deux passerelles) ne retire pas la photo.
        f.accuseDuServeur("abc123")
        assertEquals(1, f.actions.value.size)
    }
}
