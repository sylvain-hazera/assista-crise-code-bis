package fr.assistacrise.mobile.lien

import fr.assistacrise.mobile.domaine.sha256
import fr.assistacrise.mobile.lien.meshcore.AesEcb
import fr.assistacrise.mobile.lien.meshcore.AesEcbChiffre
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import fr.assistacrise.mobile.lien.meshcore.hmacSha256
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNull

/**
 * Émission brute d'un paquet de canal (03/12/2026) : même trame que le firmware, octet pour
 * octet (vecteur de backend/core/tests/mesh/test_emission_meshcore.py, capturé sur FR33BORD-SH5).
 */
class PaquetCanalMeshCoreTest {
    private val chiffre = AesEcbChiffre { cle, bloc ->
        Cipher.getInstance("AES/ECB/NoPadding").apply { init(Cipher.ENCRYPT_MODE, SecretKeySpec(cle, "AES")) }.doFinal(bloc)
    }
    private val dechiffre = AesEcb { cle, bloc ->
        Cipher.getInstance("AES/ECB/NoPadding").apply { init(Cipher.DECRYPT_MODE, SecretKeySpec(cle, "AES")) }.doFinal(bloc)
    }
    private val secretTest = sha256("#test".encodeToByteArray()).copyOf(16)

    @Test fun memeTrameQueLeFirmware() {
        val paquet = OutilsMeshCore.paquetCanal(secretTest, "FR33BORD-SH5", "vecteur de test", 1796295233L, chiffre, "fr")!!
        assertEquals(
            "14b81f000040d9f3532b7836e4845595e9bc2bf93aff589fe733103ddd75ecbc1b0559cb8a651291e6359ff571bbd82d6e22f1bc94eaf19706",
            paquet.enHex())
    }

    @Test fun relisibleParLeDecodeur() {
        val paquet = OutilsMeshCore.paquetCanal(secretTest, "TAB1", "Point à 14h", 1796300000L, chiffre, null)!!
        val (ts, texte) = OutilsMeshCore.dechiffrerCanal(paquet.copyOfRange(2, paquet.size), secretTest, dechiffre)!!
        assertEquals(1796300000L, ts)
        assertEquals("TAB1: Point à 14h", texte)
    }

    @Test fun tropLongRefuse() {
        assertNull(OutilsMeshCore.paquetCanal(secretTest, "X", "a".repeat(200), 1L, chiffre))
    }

    @Test fun hmacCommeJavax() {
        val cle = "cle".encodeToByteArray()
        val m = "message".encodeToByteArray()
        val attendu = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(cle, "HmacSHA256")) }.doFinal(m)
        assertContentEquals(attendu, hmacSha256(cle, m))
    }
}
