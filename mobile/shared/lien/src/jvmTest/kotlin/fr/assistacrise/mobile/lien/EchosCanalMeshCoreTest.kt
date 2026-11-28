package fr.assistacrise.mobile.lien

import fr.assistacrise.mobile.lien.meshcore.AesEcb
import fr.assistacrise.mobile.lien.meshcore.MeshCore
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import javax.crypto.Cipher
import javax.crypto.spec.SecretKeySpec
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * Les copies relayées de mes messages de canal MeshCore (28/11/2026). La trame est chiffrée ici
 * comme le fait le firmware (BaseChatMesh::sendGroupMessage, Utils::encryptThenMAC) : clair =
 * horodatage (4, petit-boutiste), type 0, « Nom: texte » ; AES-128 ECB avec les 16 premiers
 * octets du secret, zéros de bourrage ; charge = [empreinte][MAC (2)][chiffré].
 */
class EchosCanalMeshCoreTest {
    private val aes = AesEcb { cle, bloc ->
        Cipher.getInstance("AES/ECB/NoPadding").apply { init(Cipher.DECRYPT_MODE, SecretKeySpec(cle, "AES")) }.doFinal(bloc)
    }
    private val secret = "8b3387e9c5cdea6ac9e5edbaa115cd72".depuisHex()

    private fun chiffrer(clair: ByteArray): ByteArray {
        val bourre = clair.copyOf((clair.size + 15) / 16 * 16)
        return Cipher.getInstance("AES/ECB/NoPadding").apply { init(Cipher.ENCRYPT_MODE, SecretKeySpec(secret, "AES")) }.doFinal(bourre)
    }

    private fun charge(secondes: Long, texte: String): ByteArray {
        val clair = ByteArray(4).also { it.poserU32(0, secondes) } + byteArrayOf(0) + texte.encodeToByteArray()
        return byteArrayOf(OutilsMeshCore.empreinteCanal(secret).toByte(), 0x12, 0x34) + chiffrer(clair)
    }

    /** 0x88, SNR × 4, RSSI, en-tête (inondation, GRP_TXT), longueur du chemin, relais, charge. */
    private fun entendue(relais: List<Int>, c: ByteArray) =
        byteArrayOf(0x88.toByte(), 0x14, (-90).toByte(), ((MeshCore.CHARGE_GRP_TXT shl 2) or 1).toByte(), relais.size.toByte()) +
            ByteArray(relais.size) { relais[it].toByte() } + c

    private fun canal0() = byteArrayOf(18, 0) + "Public".encodeToByteArray().copyOf(32) + secret

    @Test fun lesCopiesRelayeesDeMonMessageSontReconnuesEtComptees() {
        val p = PiloteMeshCore(aes) { 1_000L }
        p.recevoir(canal0())
        p.envoyerSurCanalSuivi(0, "Point de rassemblement au gymnase", 1763100000, idLocal = 42)
        val ma = charge(1763100000, "Moi: Point de rassemblement au gymnase")
        // Un répéteur relaie : c'est mon message.
        val premier = p.recevoir(entendue(listOf(0x3f), ma)).echos.single()
        assertEquals(42L, premier.first)
        assertEquals(listOf("3f"), premier.second.relais)
        assertEquals(5f, premier.second.snr)
        // Un deuxième répéteur : même charge, reconnue sans déchiffrer de nouveau.
        assertEquals(listOf("3f", "a1"), p.recevoir(entendue(listOf(0x3f, 0xa1), ma)).echos.single().second.relais)
        // Le message de quelqu'un d'autre sur le même canal n'est pas compté.
        assertTrue(p.recevoir(entendue(listOf(0x3f), charge(1763100000, "Léa: Point de rassemblement au gymnase ?"))).echos.isEmpty())
        // Même texte, autre heure d'émission : ce n'est pas le mien non plus.
        assertTrue(p.recevoir(entendue(listOf(0x55), charge(1763100099, "Moi: Point de rassemblement au gymnase"))).echos.isEmpty())
    }

    @Test fun sansAesRienNEstCompte() {
        val p = PiloteMeshCore { 1_000L }
        p.recevoir(canal0())
        p.envoyerSurCanalSuivi(0, "ok", 1763100000, idLocal = 7)
        assertTrue(p.recevoir(entendue(listOf(0x3f), charge(1763100000, "Moi: ok"))).echos.isEmpty())
    }

    @Test fun leDechiffrementSuitLeFormatDuFirmware() {
        assertEquals(1763100000L to "Moi: bonjour", OutilsMeshCore.dechiffrerCanal(charge(1763100000, "Moi: bonjour"), secret, aes))
        // Mauvaise empreinte de canal : rien.
        val autre = charge(1763100000, "Moi: bonjour").also { it[0] = (it[0] + 1).toByte() }
        assertEquals(null, OutilsMeshCore.dechiffrerCanal(autre, secret, aes))
    }
}
