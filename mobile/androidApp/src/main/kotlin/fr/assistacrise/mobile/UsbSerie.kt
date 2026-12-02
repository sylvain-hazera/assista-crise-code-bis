package fr.assistacrise.mobile

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull

/**
 * La radio branchée en USB (02/12/2026, APK pilotage surtout : poste fixe, nœud alimenté par la
 * tablette). Android n'a pas de port série : on parle soi-même à la puce USB-série du nœud. Trois
 * familles, qui couvrent les nœuds MeshCore et Meshtastic courants, écrites ici plutôt que tirées
 * d'une bibliothèque (pas de dépôt de dépendances en plus) :
 * - **CP210x** (Silicon Labs, VID 10C4) : Heltec V3, T-Beam, RAK… ;
 * - **CH34x** (WCH, VID 1A86, sauf le CH9102 qui parle CDC) : cartes LilyGo, clones ;
 * - **CDC-ACM** (classe standard) : USB natif de l'ESP32-S3 et du nRF52, CH9102.
 * Pas de FTDI (deux octets d'état dans chaque paquet) : aucune radio courante n'en porte.
 *
 * Les trames passent ensuite comme par le Wi-Fi (`CadrageFlux`) : MeshCore et Meshtastic parlent
 * le même cadrage en série et en TCP. 115 200 bauds, 8N1. DTR et RTS levés tous les deux : la
 * plupart des ESP32 ne redémarrent que si les deux diffèrent, et l'USB natif n'envoie rien tant
 * que DTR est bas.
 */
object UsbSerie {
    const val BAUDS = 115_200
    private const val VID_CP210X = 0x10C4
    private const val VID_WCH = 0x1A86
    private const val PID_CH9102 = 0x55D4
    private const val ACTION_PERMISSION = "fr.assistacrise.mobile.PERMISSION_USB"

    enum class Puce(val libelle: String) { CP210X("CP210x"), CH34X("CH34x"), CDC("USB série") }

    /** Une radio USB vue par le téléphone. `cle` (« usb:10c4:ea60:<n° de série> ») la retrouve au
     * rebranchement ; deux radios identiques (deux Heltec V3) se distinguent par leur n° de série,
     * lisible une fois l'accès accordé, sinon par leur place sur le bus. */
    data class Appareil(val cle: String, val nom: String, val puce: Puce, val device: UsbDevice)

    fun cle(device: UsbDevice): String {
        val serie = runCatching { device.serialNumber }.getOrNull()?.takeIf { it.isNotBlank() } ?: device.deviceName
        return "usb:%04x:%04x:%s".format(device.vendorId, device.productId, serie)
    }

    /** Les appareils ouverts par une liaison, par leur place sur le bus. */
    private val enUsage = java.util.Collections.synchronizedSet(mutableSetOf<String>())

    fun puce(device: UsbDevice): Puce? = when {
        device.vendorId == VID_CP210X -> Puce.CP210X
        device.vendorId == VID_WCH && device.productId != PID_CH9102 -> Puce.CH34X
        (0 until device.interfaceCount).any { device.getInterface(it).interfaceClass == UsbConstants.USB_CLASS_CDC_DATA } -> Puce.CDC
        else -> null
    }

    fun appareils(contexte: Context): List<Appareil> {
        val usb = contexte.getSystemService(UsbManager::class.java) ?: return emptyList()
        return usb.deviceList.values.mapNotNull { d ->
            val p = puce(d) ?: return@mapNotNull null
            val nom = listOfNotNull(d.manufacturerName, d.productName).joinToString(" ").ifBlank { "Radio USB" }
            Appareil(cle(d), "$nom (${p.libelle})", p, d)
        }
    }

    /** La radio de cette clé ; à défaut (n° de série illisible, autre place sur le bus), une radio
     * du même modèle qu'aucune autre liaison n'a ouverte. */
    fun trouver(contexte: Context, cle: String): Appareil? {
        val tous = appareils(contexte)
        tous.firstOrNull { it.cle == cle }?.let { return it }
        val modele = cle.split(":").take(3).joinToString(":")
        return tous.firstOrNull { it.cle.startsWith("$modele:") && it.device.deviceName !in enUsage }
    }

    /** L'accord de la personne pour cet appareil (Android le demande une fois par branchement). */
    suspend fun autoriser(contexte: Context, device: UsbDevice): Boolean {
        val usb = contexte.getSystemService(UsbManager::class.java) ?: return false
        if (usb.hasPermission(device)) return true
        val reponse = CompletableDeferred<Boolean>()
        val recepteur = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                if (intent.action == ACTION_PERMISSION) reponse.complete(intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false))
            }
        }
        val filtre = IntentFilter(ACTION_PERMISSION)
        if (Build.VERSION.SDK_INT >= 33) contexte.registerReceiver(recepteur, filtre, Context.RECEIVER_NOT_EXPORTED)
        else @Suppress("UnspecifiedRegisterReceiverFlag") contexte.registerReceiver(recepteur, filtre)
        try {
            val intention = Intent(ACTION_PERMISSION).setPackage(contexte.packageName)
            // MUTABLE : le système y ajoute la réponse (EXTRA_PERMISSION_GRANTED).
            val drapeaux = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            usb.requestPermission(device, PendingIntent.getBroadcast(contexte, 0, intention, drapeaux))
            return withTimeoutOrNull(120_000) { reponse.await() } ?: false
        } finally {
            runCatching { contexte.unregisterReceiver(recepteur) }
        }
    }

    /** Ouvre le port et règle la puce. null si l'appareil ne se laisse pas ouvrir. */
    fun ouvrir(contexte: Context, appareil: Appareil): Port? {
        val usb = contexte.getSystemService(UsbManager::class.java) ?: return null
        val connexion = usb.openDevice(appareil.device) ?: return null
        return runCatching {
            when (appareil.puce) {
                Puce.CP210X -> ouvrirCp210x(connexion, appareil.device)
                Puce.CH34X -> ouvrirCh34x(connexion, appareil.device)
                Puce.CDC -> ouvrirCdc(connexion, appareil.device)
            }.also { it.place = appareil.device.deviceName; enUsage += it.place!! }
        }.getOrElse { connexion.close(); null }
    }

    /** Un port série ouvert : lecture et écriture en blocs, comme une prise réseau. */
    class Port internal constructor(
        private val connexion: UsbDeviceConnection,
        private val interfaces: List<UsbInterface>,
        private val entree: UsbEndpoint,
        private val sortie: UsbEndpoint,
    ) {
        @Volatile var ouvert = true; private set
        internal var place: String? = null

        /** Lit ce qui est arrivé (bloque au plus `delaiMs`). 0 : rien pour l'instant ; -1 : fermé. */
        fun lire(tampon: ByteArray, delaiMs: Int = 200): Int {
            if (!ouvert) return -1
            val n = connexion.bulkTransfer(entree, tampon, tampon.size, delaiMs)
            return if (n < 0) (if (ouvert) 0 else -1) else n
        }

        fun ecrire(octets: ByteArray): Boolean {
            var fait = 0
            while (fait < octets.size && ouvert) {
                val bloc = octets.copyOfRange(fait, minOf(octets.size, fait + sortie.maxPacketSize.coerceAtLeast(64)))
                val n = connexion.bulkTransfer(sortie, bloc, bloc.size, 2_000)
                if (n <= 0) return false
                fait += n
            }
            return fait == octets.size
        }

        fun fermer() {
            ouvert = false
            place?.let { enUsage -= it }
            interfaces.forEach { runCatching { connexion.releaseInterface(it) } }
            runCatching { connexion.close() }
        }
    }

    private fun pointsDeVrac(i: UsbInterface): Pair<UsbEndpoint, UsbEndpoint>? {
        var entree: UsbEndpoint? = null
        var sortie: UsbEndpoint? = null
        for (k in 0 until i.endpointCount) {
            val e = i.getEndpoint(k)
            if (e.type != UsbConstants.USB_ENDPOINT_XFER_BULK) continue
            if (e.direction == UsbConstants.USB_DIR_IN) entree = e else sortie = e
        }
        return if (entree != null && sortie != null) entree to sortie else null
    }

    private fun reserver(c: UsbDeviceConnection, i: UsbInterface) =
        check(c.claimInterface(i, true)) { "Interface USB indisponible." }

    // --- CP210x (AN571 de Silicon Labs) ---------------------------------------------------------

    private fun ouvrirCp210x(c: UsbDeviceConnection, d: UsbDevice): Port {
        val i = d.getInterface(0)
        reserver(c, i)
        val (entree, sortie) = pointsDeVrac(i) ?: error("CP210x sans points de vrac.")
        val vers = 0x41   // hôte -> interface, requête « vendeur »
        fun req(requete: Int, valeur: Int, donnees: ByteArray? = null) =
            check(c.controlTransfer(vers, requete, valeur, i.id, donnees, donnees?.size ?: 0, 1_000) >= 0) { "CP210x : réglage refusé ($requete)." }
        req(0x00, 0x0001)                                                  // IFC_ENABLE
        req(0x1E, 0, le32(BAUDS))                                          // SET_BAUDRATE
        req(0x03, 0x0800)                                                  // SET_LINE_CTL : 8 bits, sans parité, 1 stop
        req(0x07, 0x0303)                                                  // SET_MHS : DTR et RTS levés
        return Port(c, listOf(i), entree, sortie)
    }

    // --- CH34x (pilote ch341 de Linux) -----------------------------------------------------------

    private fun ouvrirCh34x(c: UsbDeviceConnection, d: UsbDevice): Port {
        val i = d.getInterface(0)
        reserver(c, i)
        val (entree, sortie) = pointsDeVrac(i) ?: error("CH34x sans points de vrac.")
        fun ecrire(requete: Int, valeur: Int, index: Int) =
            check(c.controlTransfer(0x40, requete, valeur, index, null, 0, 1_000) >= 0) { "CH34x : réglage refusé ($requete)." }
        fun lire(requete: Int, valeur: Int, n: Int) { c.controlTransfer(0xC0, requete, valeur, 0, ByteArray(n), n, 1_000) }
        // 115 200 bauds : diviseur 0xCC03 et 0x0008 (table du pilote Linux et d'Android).
        fun bauds() { ecrire(0x9A, 0x1312, 0xCC03); ecrire(0x9A, 0x0F2C, 0x0008) }
        lire(0x5F, 0, 2)                                                   // version de la puce
        ecrire(0xA1, 0, 0)                                                 // initialisation
        bauds()
        ecrire(0x9A, 0x2518, 0x0050)                                       // 8N1
        ecrire(0xA1, 0x501F, 0xD90A)
        bauds()
        ecrire(0xA4, (0x20 or 0x40).inv() and 0xFFFF, 0)                   // DTR et RTS levés (logique inversée)
        return Port(c, listOf(i), entree, sortie)
    }

    // --- CDC-ACM (classe USB standard) -----------------------------------------------------------

    private fun ouvrirCdc(c: UsbDeviceConnection, d: UsbDevice): Port {
        val interfaces = (0 until d.interfaceCount).map { d.getInterface(it) }
        val donnees = interfaces.first { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA && pointsDeVrac(it) != null }
        val commande = interfaces.firstOrNull { it.interfaceClass == UsbConstants.USB_CLASS_COMM }
        val reservees = listOfNotNull(commande, donnees)
        reservees.forEach { reserver(c, it) }
        val (entree, sortie) = pointsDeVrac(donnees)!!
        val index = (commande ?: donnees).id
        // SET_LINE_CODING : 115 200 bauds, 1 stop, sans parité, 8 bits. Certains appareils
        // (USB natif) ignorent la vitesse : sans conséquence.
        c.controlTransfer(0x21, 0x20, 0, index, le32(BAUDS) + byteArrayOf(0, 0, 8), 7, 1_000)
        // SET_CONTROL_LINE_STATE : DTR et RTS levés.
        c.controlTransfer(0x21, 0x22, 0x03, index, null, 0, 1_000)
        return Port(c, reservees, entree, sortie)
    }

    private fun le32(v: Int) = byteArrayOf(v.toByte(), (v shr 8).toByte(), (v shr 16).toByte(), (v shr 24).toByte())
}
