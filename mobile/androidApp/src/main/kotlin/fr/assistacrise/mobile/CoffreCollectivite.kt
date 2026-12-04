package fr.assistacrise.mobile

import android.app.KeyguardManager
import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.security.keystore.UserNotAuthenticatedException
import fr.assistacrise.mobile.donnees.CoffreChiffre
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.nio.ByteBuffer
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.PublicKey
import java.security.SecureRandom
import java.security.spec.MGF1ParameterSpec
import java.security.spec.X509EncodedKeySpec
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.OAEPParameterSpec
import javax.crypto.spec.PSource
import javax.crypto.spec.SecretKeySpec

/**
 * Le coffre de la collectivité (04/12/2026) : le plan communal, gardé sur la tablette de pilotage
 * pour décider sans réseau, et protégé du vol.
 *
 * `MagasinChiffre` protège contre la lecture des fichiers hors de l'application, mais sa clé est
 * liée au téléphone : un téléphone volé déverrouillé ouvre tout. Ici, deux clés :
 *
 * - une **paire RSA** créée dans le Keystore. La clé privée n'en sort jamais et ne sert qu'après
 *   le code ou l'empreinte de la personne (fenêtre de `FENETRE_S`) ; la clé publique, elle, sert
 *   sans condition. La synchro peut donc **écrire** à tout moment, sans la personne, mais seule
 *   la personne peut **lire** ;
 * - à chaque écriture, une **clé AES-256 neuve** chiffre le contenu (GCM, nom du fichier en
 *   données authentifiées), et c'est elle que la clé publique enveloppe (OAEP).
 *
 * Effacer = supprimer le fichier, puis la paire : une copie du fichier faite avant reste
 * illisible. Sans verrouillage d'écran sur l'appareil, pas de coffre (`possible`).
 *
 * Format : longueur de l'enveloppe (2 octets) · enveloppe · IV (12) · contenu chiffré.
 */
class CoffreCollectivite(private val contexte: Context, private val dossier: File) : CoffreChiffre {

    sealed class Lecture {
        data class Ok(val texte: String) : Lecture()
        /** La personne doit se signaler (code ou empreinte), puis relire. */
        data object Verrouille : Lecture()
        data object Absent : Lecture()
        /** Clé invalidée (verrouillage retiré, appareil réinitialisé) : le coffre a été effacé. */
        data object Perdu : Lecture()
    }

    init { dossier.mkdirs() }

    private val fichier get() = File(dossier, FICHIER)

    override fun possible(): Boolean =
        (contexte.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).isDeviceSecure

    override suspend fun present(): Boolean = withContext(Dispatchers.IO) { fichier.exists() }

    override suspend fun ecrire(contenu: String) = withContext(Dispatchers.IO) {
        check(possible()) { "Pas de verrouillage d'écran : le plan ne peut pas être gardé hors ligne." }
        val cleContenu = KeyGenerator.getInstance("AES").apply { init(256, SecureRandom()) }.generateKey()
        val iv = ByteArray(TAILLE_IV).also { SecureRandom().nextBytes(it) }
        val chiffre = Cipher.getInstance(AES_GCM).apply {
            init(Cipher.ENCRYPT_MODE, cleContenu, GCMParameterSpec(128, iv))
            updateAAD(FICHIER.toByteArray())
        }.doFinal(contenu.toByteArray(Charsets.UTF_8))
        val enveloppe = Cipher.getInstance(RSA_OAEP).apply {
            init(Cipher.ENCRYPT_MODE, clePublique(), OAEP)
        }.doFinal(cleContenu.encoded)
        val octets = ByteBuffer.allocate(2 + enveloppe.size + iv.size + chiffre.size)
            .putShort(enveloppe.size.toShort()).put(enveloppe).put(iv).put(chiffre).array()
        val provisoire = File(dossier, "$FICHIER.tmp")
        provisoire.writeBytes(octets)
        if (!provisoire.renameTo(fichier)) error("Écriture impossible : $FICHIER")
    }

    suspend fun lire(): Lecture = withContext(Dispatchers.IO) {
        if (!fichier.exists()) return@withContext Lecture.Absent
        val privee = clePrivee() ?: run { effacerSync(); return@withContext Lecture.Perdu }
        try {
            val tampon = ByteBuffer.wrap(fichier.readBytes())
            val enveloppe = ByteArray(tampon.short.toInt()).also { tampon.get(it) }
            val iv = ByteArray(TAILLE_IV).also { tampon.get(it) }
            val chiffre = ByteArray(tampon.remaining()).also { tampon.get(it) }
            val cle = Cipher.getInstance(RSA_OAEP).apply { init(Cipher.DECRYPT_MODE, privee, OAEP) }.doFinal(enveloppe)
            val texte = Cipher.getInstance(AES_GCM).apply {
                init(Cipher.DECRYPT_MODE, SecretKeySpec(cle, "AES"), GCMParameterSpec(128, iv))
                updateAAD(FICHIER.toByteArray())
            }.doFinal(chiffre)
            Lecture.Ok(String(texte, Charsets.UTF_8))
        } catch (e: UserNotAuthenticatedException) {
            Lecture.Verrouille
        } catch (e: KeyPermanentlyInvalidatedException) {
            effacerSync(); Lecture.Perdu
        } catch (e: java.security.InvalidKeyException) {
            // Selon les appareils, l'authentification manquante remonte sous cette forme.
            if (e.cause is UserNotAuthenticatedException || e.message?.contains("authenticat", ignoreCase = true) == true) Lecture.Verrouille
            else { effacerSync(); Lecture.Perdu }
        }
    }

    override suspend fun effacer() = withContext(Dispatchers.IO) { effacerSync() }

    private fun effacerSync() {
        File(dossier, "$FICHIER.tmp").delete()
        fichier.delete()
        runCatching { coffreAndroid().deleteEntry(ALIAS) }
    }

    private fun coffreAndroid() = KeyStore.getInstance(KEYSTORE).apply { load(null) }

    private fun clePrivee(): PrivateKey? = coffreAndroid().getKey(ALIAS, null) as? PrivateKey

    /** La clé publique, reprise hors du Keystore : son usage n'y est soumis à aucune condition. */
    private fun clePublique(): PublicKey {
        val coffre = coffreAndroid()
        val publique = coffre.getCertificate(ALIAS)?.publicKey ?: creerPaire()
        return KeyFactory.getInstance(publique.algorithm).generatePublic(X509EncodedKeySpec(publique.encoded))
    }

    private fun creerPaire(): PublicKey {
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_DECRYPT or KeyProperties.PURPOSE_ENCRYPT)
            .setKeySize(2048)
            .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA1)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP)
            .setUserAuthenticationRequired(true)
            .apply {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    setUserAuthenticationParameters(FENETRE_S, KeyProperties.AUTH_BIOMETRIC_STRONG or KeyProperties.AUTH_DEVICE_CREDENTIAL)
                } else {
                    @Suppress("DEPRECATION")
                    setUserAuthenticationValidityDurationSeconds(FENETRE_S)
                }
            }
            .build()
        return KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, KEYSTORE).apply { initialize(spec) }
            .generateKeyPair().public
    }

    companion object {
        private const val KEYSTORE = "AndroidKeyStore"
        private const val ALIAS = "coffre-collectivite"
        private const val FICHIER = "coffre.bin"
        private const val TAILLE_IV = 12
        private const val AES_GCM = "AES/GCM/NoPadding"
        private const val RSA_OAEP = "RSA/ECB/OAEPWithSHA-256AndMGF1Padding"
        /** Le Keystore n'accepte MGF1 qu'en SHA-1 : le même paramètre des deux côtés. */
        private val OAEP = OAEPParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA1, PSource.PSpecified.DEFAULT)
        /** Le code ou l'empreinte vaut pour 5 minutes. */
        const val FENETRE_S = 300
    }
}
