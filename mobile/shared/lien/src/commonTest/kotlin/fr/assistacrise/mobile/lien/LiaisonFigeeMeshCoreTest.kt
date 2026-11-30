package fr.assistacrise.mobile.lien

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * « Reconnecté au T-Deck, mais les messages ne remontaient plus » (30/11/2026). D'après le firmware
 * (MyMesh.cpp, SerialBLEInterface.cpp) : l'heure refusée dès que la radio avance d'une seconde, et
 * quatre places seulement par sens, le reste jeté en silence.
 */
class LiaisonFigeeMeshCoreTest {
    private fun ficheCanal(index: Int, nom: String) =
        byteArrayOf(18, index.toByte()) + nom.encodeToByteArray().copyOf(32) + ByteArray(16)
    private val refusHeure = "0106".depuisHex()          // RESP_CODE_ERR, ERR_CODE_ILLEGAL_ARG
    private val plusDeMessages = byteArrayOf(10)          // RESP_CODE_NO_MORE_MESSAGES

    @Test fun unRefusDeLHeureNInterromptPasLaLectureDesCanaux() {
        val p = PiloteMeshCore()
        p.ouverture(1763100000)
        assertTrue(p.recevoir(refusHeure).aEcrire.isEmpty())
        assertFalse(p.prete)
        assertEquals("1f01", p.recevoir(ficheCanal(0, "Public")).aEcrire.single().enHex())
        assertEquals("1f02", p.recevoir(ficheCanal(1, "#alpha")).aEcrire.single().enHex())
        // Le refus de l'emplacement 2, lui, termine la lecture.
        assertEquals("0a", p.recevoir(byteArrayOf(1)).aEcrire.first().enHex())
        assertTrue(p.prete)
        assertEquals(1, p.canalNomme("alpha")?.index)
    }

    @Test fun uneHeureAccepteeLaisseLeRefusDeFinDeLecture() {
        val p = PiloteMeshCore()
        p.ouverture(1763100000)
        p.recevoir(byteArrayOf(0))                          // OK : l'heure est réglée
        assertTrue(p.recevoir(byteArrayOf(1)).aEcrire.isNotEmpty())
        assertTrue(p.prete)
    }

    @Test fun uneDemandeDeCanalPerdueRepartEtUneReponseEnDoubleNeRelancePasLeBalayage() {
        var t = 1_000L
        val p = PiloteMeshCore { t }
        p.ouverture(1763100000)
        p.recevoir(byteArrayOf(0))
        t += 3_000
        assertTrue(p.tic(t).aEcrire.isEmpty())
        t += 1_000
        assertEquals(listOf("1f00"), p.tic(t).aEcrire.map { it.enHex() })
        assertEquals("1f01", p.recevoir(ficheCanal(0, "Public")).aEcrire.single().enHex())
        // La première demande n'était que lente : sa réponse arrive après la relance.
        assertTrue(p.recevoir(ficheCanal(0, "Public")).aEcrire.isEmpty())
        assertEquals("1f02", p.recevoir(ficheCanal(1, "")).aEcrire.single().enHex())
        assertFalse(p.muette)
    }

    @Test fun uneRadioQuiNeRepondPlusPendantLOuvertureEstMuette() {
        var t = 0L
        val p = PiloteMeshCore { t }
        p.ouverture(1763100000)
        repeat(PiloteMeshCore.RELANCES_CANAL) { t += 4_000; assertEquals("1f00", p.tic(t).aEcrire.single().enHex()) }
        assertFalse(p.muette)
        t += 4_000; p.tic(t)
        assertTrue(p.muette)
    }

    @Test fun uneFoisPreteLaFileEstVideeToutesLesTrenteSecondesEtLeSilenceSeVoit() {
        var t = 0L
        val p = PiloteMeshCore { t }
        p.ouverture(1763100000)
        p.recevoir(byteArrayOf(0)); p.recevoir(byteArrayOf(1))
        assertTrue(p.prete)
        t = 29_000; assertTrue(p.tic(t).aEcrire.isEmpty())
        t = 30_000; assertEquals(listOf("0a"), p.tic(t).aEcrire.map { it.enHex() })
        p.recevoir(plusDeMessages)                           // la radio répond : elle vit
        t = 60_000; assertEquals(listOf("0a"), p.tic(t).aEcrire.map { it.enHex() })
        t = 90_000; p.tic(t)
        t = 105_000; p.tic(t)
        assertFalse(p.muette)                                // 75 s tout juste depuis la dernière trame
        t = 105_001; p.tic(t)
        assertTrue(p.muette)
    }
}
