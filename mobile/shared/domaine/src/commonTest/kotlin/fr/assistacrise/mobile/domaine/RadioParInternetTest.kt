package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Messages remis par le serveur « via Internet » (04/12/2026) : jamais deux fois le même. */
class RadioParInternetTest {
    private val t0 = 1_800_000_000_000L
    private fun recu(auteur: String, texte: String, quand: Long) = MessageConversationRadio(false, auteur, texte, quand)

    @Test fun dejaEntenduParLaRadio() {
        val liste = listOf(recu("Léa", "Oui le 23", t0))
        assertTrue(dejaDansLaConversation(liste, "Léa", "Oui le 23", t0 + 90_000))
        assertTrue(dejaDansLaConversation(liste, "", "Oui le 23", t0 + 90_000))
    }

    @Test fun autreAuteurOuTropLoin() {
        val liste = listOf(recu("Léa", "Oui", t0))
        assertFalse(dejaDansLaConversation(liste, "Paul", "Oui", t0 + 1_000))
        assertFalse(dejaDansLaConversation(liste, "Léa", "Oui", t0 + 11 * 60_000))
    }

    @Test fun leMienQuiRevientParInternet() {
        val liste = listOf(MessageConversationRadio(true, "Moi", "yip", t0))
        assertTrue(dejaDansLaConversation(liste, "Radio bureau", "yip", t0 + 30_000))
    }
}
