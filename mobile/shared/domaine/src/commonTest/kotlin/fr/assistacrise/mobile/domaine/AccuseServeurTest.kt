package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** L'accusé radio du serveur (12/12/2026) : « ✓ A-ident », pendant de messages_terrain.lire_accuse_serveur. */
class AccuseServeurTest {
    @Test fun lAccuseDuServeurSeLitAvecOuSansNomRadio() {
        assertEquals("c0ffee", RadioCrise.lireAccuseServeur("✓ A-c0ffee"))
        assertEquals("c0ffee", RadioCrise.lireAccuseServeur("Assista: ✓ A-c0ffee"))
        assertEquals("c0ffee", RadioCrise.lireAccuseServeur(RadioCrise.texteAccuseServeur("c0ffee")))
        assertNull(RadioCrise.lireAccuseServeur("✓ A-C0FFEE"))                // le serveur écrit en minuscules
        assertNull(RadioCrise.lireAccuseServeur("✓ A-c0ffee merci"))
        assertNull(RadioCrise.lireAccuseServeur("✓ R-a3f2"))                  // le bouton « Reçu », pas le serveur
        assertNull(RadioCrise.lireAccuseServeur("Merci✓ A-c0ffee"))
    }

    @Test fun leCodeUniqueSeLitDansLaChargeDesEnvoisEtiquetes() {
        val terrain = ActionEnAttente("a", ActionEnAttente.GENRE_MESSAGE_TERRAIN, "t1",
            """{"type":"ARRIVE","emis_le":"x","identifiant_client":"c0ffee"}""", "Arrivé", 0)
        val animaux = ActionEnAttente("b", ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, "s1",
            """{"id":"s1","type_signalement":"MORT","espece":"OVINS","latitude":1.0,"longitude":2.0,"identifiant_client":"abc123","_photo":"photo-1"}""", "Animaux", 0)
        val autre = ActionEnAttente("c", ActionEnAttente.GENRE_CONSTAT, "k1", """{"identifiant_client":"c0ffee"}""", "Constat", 0)
        assertEquals("c0ffee", identifiantRadio(terrain))
        assertEquals("abc123", identifiantRadio(animaux))
        assertNull(identifiantRadio(autre))
        assertTrue(resteApresAccuseRadio(animaux))                             // la photo n'est pas passée par la radio
        assertFalse(resteApresAccuseRadio(animaux.copy(charge = animaux.charge.replace(""","_photo":"photo-1"""", ""))))
        assertFalse(resteApresAccuseRadio(terrain))
    }
}
