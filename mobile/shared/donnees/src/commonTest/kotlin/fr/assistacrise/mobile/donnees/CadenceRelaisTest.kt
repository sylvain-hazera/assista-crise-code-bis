package fr.assistacrise.mobile.donnees

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class CadenceRelaisTest {

    /** Le premier instant, à la seconde, où un nouvel essai est dû. */
    private fun attente(cadence: CadenceRelais, depuis: Long): Long =
        (0L..600L).first { cadence.estDu(depuis + it * 1000) }

    @Test fun leDelaiDoubleJusquAuPlafond() {
        val cadence = CadenceRelais()
        assertTrue(cadence.estDu(0))
        var heure = 1_000L
        val delais = (1..8).map {
            cadence.apres(reussi = false, maintenantMs = heure)
            attente(cadence, heure).also { s -> heure += s * 1000 }
        }
        assertEquals(listOf(20L, 40L, 80L, 160L, 300L, 300L, 300L, 300L), delais)
    }

    @Test fun unSuccesOuLeRetourDuReseauRendLeRythmeNormal() {
        val cadence = CadenceRelais()
        repeat(5) { cadence.apres(reussi = false, maintenantMs = 0) }
        assertFalse(cadence.estDu(60_000))
        cadence.apres(reussi = true, maintenantMs = 60_000)
        assertTrue(cadence.estDu(60_000))
        cadence.apres(reussi = false, maintenantMs = 60_000)
        assertEquals(20L, attente(cadence, 60_000))
        cadence.remettreAZero()
        assertTrue(cadence.estDu(60_000))
    }
}
