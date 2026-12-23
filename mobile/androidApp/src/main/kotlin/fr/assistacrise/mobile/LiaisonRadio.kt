package fr.assistacrise.mobile

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import fr.assistacrise.mobile.domaine.Alerte
import fr.assistacrise.mobile.domaine.PlanRadio
import fr.assistacrise.mobile.domaine.Equipe
import fr.assistacrise.mobile.lien.AdresseReseau
import fr.assistacrise.mobile.lien.CadrageFlux
import fr.assistacrise.mobile.lien.CanalRadio
import fr.assistacrise.mobile.lien.PiloteMeshCore
import fr.assistacrise.mobile.lien.PiloteMeshtastic
import fr.assistacrise.mobile.lien.PiloteRadio
import fr.assistacrise.mobile.lien.Protocole
import fr.assistacrise.mobile.lien.meshcore.MeshCore
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.net.InetSocketAddress
import java.net.Socket
import java.util.UUID
import kotlin.random.Random

/**
 * La liaison Bluetooth avec la radio de l'intervenant (dossier § 4 et § 7).
 *
 * Elle ne connaît des deux protocoles que leurs identifiants Bluetooth : tout le dialogue
 * est dans les pilotes (`PiloteRadio`), qui sont testés sans radio. Ici, on transporte des
 * octets — et on fait ce que le Bluetooth d'Android exige : une seule opération à la fois,
 * chacune attendue avant la suivante.
 *
 * Elle sait aussi joindre la radio par le réseau (TCP/IP, 20/11/2026) : un nœud relié au Wi-Fi
 * ouvre un port où passent les mêmes trames, cadrées pour un flux (`CadrageFlux`, partagé avec
 * iOS). Mêmes pilotes, même reprise après coupure ; seule l'adresse doit être locale, le lien
 * n'étant pas chiffré.
 *
 * Une liaison par protocole (23/11/2026) : un téléphone peut tenir en même temps une radio
 * Meshtastic et une radio MeshCore ; `Radios` les coordonne.
 *
 * **Cette classe n'a pas pu être essayée** : l'émulateur n'a pas de Bluetooth, et il n'y
 * avait pas de radio. Elle est écrite d'après les clients de référence et le code des
 * firmwares ; le premier essai sur du matériel dira ce qui reste à corriger.
 */
@SuppressLint("MissingPermission")   // chaque entrée publique vérifie `autorise` d'abord
class LiaisonRadio(private val app: Application, val emplacement: Protocole, val rang: Int = 0) {

    /** Identifiant de l'emplacement (02/12/2026) : la passerelle pilotage tient plusieurs radios
     * d'un même protocole (paramètres radio différents). Le rang 0 est la radio principale. */
    val id: String = "${emplacement.name}-$rang"
    /** L'adresse de la radio choisie sur cet emplacement, ou null. */
    val adresseVoulue: String? get() = voulue?.adresse

    enum class Phase { ABSENTE, RECHERCHE, CONNEXION, PRETE }

    data class Etat(
        val phase: Phase = Phase.ABSENTE,
        val nom: String? = null,
        val protocole: Protocole? = null,
        val canaux: List<CanalRadio> = emptyList(),
        val erreur: String? = null,
        /** Jointe par le réseau (TCP/IP) plutôt que par le Bluetooth. */
        val reseau: Boolean = false,
        /** Branchée en USB (02/12/2026). */
        val usb: Boolean = false,
    )

    /** `adresse` : celle du Bluetooth, « hôte:port » pour une radio jointe par le réseau, ou
     * « usb:vid:pid » pour une radio branchée en USB (02/12/2026). */
    data class RadioTrouvee(val adresse: String, val nom: String, val protocole: Protocole, val reseau: Boolean = false,
                            val usb: Boolean = false)

    private val _etat = MutableStateFlow(Etat())
    val etat: StateFlow<Etat> = _etat

    /**
     * Une coupure du Bluetooth (28/11/2026, « de micro-déconnexions avec mon T-Deck ») : quand,
     * le code qu'Android en donne, depuis combien de temps la liaison tenait, et en combien de
     * temps elle est revenue. De quoi savoir si c'est la radio, le téléphone ou la distance.
     */
    data class Coupure(val heureMs: Long, val code: Int, val tenueMs: Long?, val repriseMs: Long? = null)

    private val _coupures = MutableStateFlow<List<Coupure>>(emptyList())
    val coupures: StateFlow<List<Coupure>> = _coupures
    /** Depuis quand la liaison est prête (null : elle ne l'est pas). */
    @Volatile private var preteDepuis: Long? = null

    private val portee = CoroutineScope(SupervisorJob() + Dispatchers.Default + Garde.coroutines)
    private val adaptateur get() = app.getSystemService(BluetoothManager::class.java)?.adapter

    private var gatt: BluetoothGatt? = null
    /** La prise TCP d'une radio jointe par le réseau, et son cadrage. */
    @Volatile private var prise: Socket? = null
    /** Le port d'une radio branchée en USB (02/12/2026) : même cadrage que le réseau. */
    @Volatile private var portUsb: UsbSerie.Port? = null
    /** Une liaison par flux (réseau ou USB) est-elle ouverte ? */
    private val fluxOuvert: Boolean get() = prise != null || portUsb != null
    private var cadrage: CadrageFlux? = null
    private var pilote: PiloteRadio? = null
    private var session: Job? = null
    private var operations = Channel<suspend () -> Unit>(Channel.UNLIMITED)

    /** Ce que l'opération en cours attend du Bluetooth : une seule à la fois. */
    @Volatile private var attente: CompletableDeferred<ByteArray?>? = null

    /** La radio que la personne a choisie : on y revient seul après une coupure. */
    private var voulue: RadioTrouvee? = null
    private var reconnexion: Job? = null

    // --- Connexion -----------------------------------------------------------------------

    fun connecter(radio: RadioTrouvee) {
        require(radio.protocole == emplacement)
        voulue = radio
        val genre = if (radio.usb) USB else if (radio.reseau) RESEAU else BLUETOOTH
        portee.launch { app.magasin.ecrire(FICHIER, "${radio.adresse}|${radio.protocole.name}|$genre|${radio.nom}") }
        ouvrir(radio)
        // La liaison est tenue par le service de terrain : elle survit à l'écran éteint.
        ServiceTerrain.actualiser(app)
    }

    /** Une radio jointe par le réseau : l'adresse est vérifiée (locale seulement) avant tout. */
    fun connecterParLeReseau(protocole: Protocole, adresse: String): String? {
        val lecture = AdresseReseau.lire(adresse, CadrageFlux.pour(protocole).portParDefaut)
        if (lecture is AdresseReseau.Companion.Lecture.Refusee) return lecture.motif
        val valide = (lecture as AdresseReseau.Companion.Lecture.Valide).adresse
        connecter(RadioTrouvee(valide.toString(), valide.toString(), protocole, reseau = true))
        return null
    }

    /** Une radio est-elle choisie ? Le service de terrain reste alors en vie pour elle. */
    fun choisie(): Boolean = voulue != null

    /** Au redémarrage du téléphone : relit seulement la radio choisie, sans ouvrir la liaison
     * (le service de terrain s'en charge une fois démarré). */
    suspend fun reprendreSiChoisie() {
        if (voulue != null) return
        val parties = lireChoix() ?: return
        val protocole = Protocole.entries.firstOrNull { it.name == parties.getOrNull(1) } ?: return
        val reseau = parties.getOrNull(2) == RESEAU
        val usb = parties.getOrNull(2) == USB
        val nom = if (parties.getOrNull(2) in setOf(RESEAU, BLUETOOTH, USB)) parties.getOrElse(3) { "Radio" }
                  else parties.drop(2).joinToString("|").ifEmpty { "Radio" }
        voulue = RadioTrouvee(parties[0], nom, protocole, reseau, usb)
    }

    /** Au démarrage : retrouve la radio choisie la dernière fois. */
    suspend fun reprendre() {
        voulue?.let { radio -> if (gatt == null && !fluxOuvert && _etat.value.phase == Phase.ABSENTE) ouvrir(radio); return }
        if (voulue != null) return
        val parties = lireChoix() ?: return
        val protocole = Protocole.entries.firstOrNull { it.name == parties.getOrNull(1) } ?: return
        // Ancien format « adresse|protocole|nom » : une radio Bluetooth.
        val reseau = parties.getOrNull(2) == RESEAU
        val usb = parties.getOrNull(2) == USB
        val nom = if (parties.getOrNull(2) in setOf(RESEAU, BLUETOOTH, USB)) parties.getOrElse(3) { "Radio" }
                  else parties.drop(2).joinToString("|").ifEmpty { "Radio" }
        if (!reseau && !usb && !autorise(app)) return
        voulue = RadioTrouvee(parties[0], nom, protocole, reseau, usb)
        ouvrir(voulue!!)
    }

    fun deconnecter() {
        voulue = null
        reconnexion?.cancel(); reconnexion = null
        portee.launch { app.magasin.effacer(FICHIER) }
        fermer(null)
        ServiceTerrain.actualiser(app)
    }

    /** Ancien fichier unique (avant le 23/11/2026) : l'emplacement de son protocole le reprend. */
    private suspend fun lireChoix(): List<String>? {
        app.magasin.lire(FICHIER)?.let { return it.split("|", limit = 4) }
        if (rang != 0) return null
        val ancien = app.magasin.lire(ANCIEN_FICHIER)?.split("|", limit = 4) ?: return null
        if (ancien.getOrNull(1) != emplacement.name) return null
        app.magasin.ecrire(FICHIER, ancien.joinToString("|"))
        app.magasin.effacer(ANCIEN_FICHIER)
        return ancien
    }

    /** Ouvrir et fermer ne se croisent pas (30/11/2026) : la boucle de reconnexion, le service de
     * terrain et l'écran peuvent rouvrir en même temps, et une liaison ouverte deux fois laissait
     * une connexion orpheline. */
    private val verrou = Any()

    private fun ouvrir(radio: RadioTrouvee) { synchronized(verrou) { ouvrirVerrouille(radio) } }

    private fun ouvrirVerrouille(radio: RadioTrouvee) {
        if (radio.usb) { ouvrirParUsb(radio); return }
        if (radio.reseau) { ouvrirParLeReseau(radio); return }
        val appareil = runCatching { adaptateur?.takeIf { it.isEnabled }?.getRemoteDevice(radio.adresse) }.getOrNull()
        if (appareil == null || !autorise(app)) {
            _etat.value = Etat(erreur = "Le Bluetooth est éteint ou indisponible sur ce téléphone.")
            return
        }
        fermer(null, garderVoulue = true)
        pilote = when (radio.protocole) {
            Protocole.MESHCORE -> PiloteMeshCore(AES) { System.currentTimeMillis() }.also { it.regionsCanaux = RegionsCanaux.lire(app) }
            Protocole.MESHTASTIC -> PiloteMeshtastic(horloge = { System.currentTimeMillis() }) { Random.nextLong(1, 0xffffffffL) }
        }
        operations = Channel(Channel.UNLIMITED)
        val file = operations
        session = portee.launch { for (operation in file) runCatching { operation() } }
        _etat.value = Etat(phase = Phase.CONNEXION, nom = radio.nom, protocole = radio.protocole)
        gatt = appareil.connectGatt(app, false, ecouteGatt, BluetoothDevice.TRANSPORT_LE)
    }

    private fun fermer(erreur: String?, garderVoulue: Boolean = false, rapide: Boolean = false) {
        synchronized(verrou) { fermerVerrouille(erreur, garderVoulue, rapide) }
    }

    private fun fermerVerrouille(erreur: String?, garderVoulue: Boolean, rapide: Boolean) {
        preteDepuis = null
        session?.cancel(); session = null
        operations.close()
        attente?.complete(null); attente = null
        runCatching { gatt?.disconnect(); gatt?.close() }
        gatt = null
        val ancienne = prise
        prise = null; cadrage = null
        runCatching { ancienne?.close() }
        val ancienPort = portUsb
        portUsb = null
        runCatching { ancienPort?.fermer() }
        pilote = null
        _etat.value = Etat(erreur = erreur)
        app.radio.lienChange()
        // La radio s'est éloignée ou éteinte : on y revient, sans relâche mais sans vider la
        // batterie — 10 s, 20 s, 40 s… jusqu'à 5 min entre deux essais (22/11/2026 : « ça ne
        // doit pas s'interrompre », y compris application fermée).
        // Une seule boucle à la fois : un essai qui échoue repasse ici, et ne doit pas
        // relancer le compte à rebours au début.
        if (!garderVoulue && erreur != null && reconnexion?.isActive != true) voulue?.let { radio ->
            reconnexion = portee.launch {
                // Après une micro-coupure : 1 s, puis 5 s ; sinon 10 s, 20 s, 40 s… jusqu'à 5 min.
                var attenteMs = if (rapide) 1_000L else 10_000L
                while (voulue == radio && gatt == null && !fluxOuvert) {
                    delay(attenteMs)
                    if (voulue != radio || gatt != null || fluxOuvert) break
                    ouvrir(radio)
                    // Le temps de se connecter, ou d'échouer : on regarde chaque demi-seconde
                    // plutôt que d'attendre 30 s pleines.
                    withTimeoutOrNull(30_000) { while (_etat.value.phase != Phase.PRETE && (gatt != null || fluxOuvert)) delay(500) }
                    if (_etat.value.phase == Phase.PRETE) break
                    // Échec : on laisse la pile Bluetooth se remettre avant le prochain essai.
                    if (gatt != null) fermer(null, garderVoulue = true)
                    attenteMs = if (attenteMs < 5_000L) 5_000L else (attenteMs * 2).coerceAtMost(300_000L)
                }
            }
        }
    }

    private val ecouteGatt = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, statut: Int, etat: Int) {
            if (g != gatt) return
            if (etat == BluetoothProfile.STATE_CONNECTED) {
                // MeshCore exige des trames de 155 octets au moins ; on demande large.
                if (!g.requestMtu(247)) g.discoverServices()
            } else if (etat == BluetoothProfile.STATE_DISCONNECTED) {
                val maintenant = System.currentTimeMillis()
                val tenue = preteDepuis?.let { maintenant - it }
                _coupures.value = (_coupures.value + Coupure(maintenant, statut, tenue)).takeLast(50)
                android.util.Log.i("RadioBluetooth", "coupure : code $statut (${raisonCoupure(statut)}), liaison tenue ${tenue?.div(1000)} s")
                // Une liaison qui marchait et décroche : on y revient tout de suite (1 s), sans
                // attendre les 10 s d'une radio éteinte ou éloignée.
                fermer("Liaison Bluetooth coupée (${raisonCoupure(statut)}). Reconnexion…", rapide = tenue != null)
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, statut: Int) { if (g == gatt) g.discoverServices() }

        override fun onServicesDiscovered(g: BluetoothGatt, statut: Int) {
            if (g == gatt) operations.trySend { preparer(g) }
        }

        override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, statut: Int) {
            attente?.complete(if (statut == BluetoothGatt.GATT_SUCCESS) ByteArray(0) else null)
        }

        override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, statut: Int) {
            attente?.complete(if (statut == BluetoothGatt.GATT_SUCCESS) ByteArray(0) else null)
        }

        // Android 13 et plus : la valeur arrive en paramètre.
        override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic, valeur: ByteArray, statut: Int) {
            attente?.complete(if (statut == BluetoothGatt.GATT_SUCCESS) valeur else null)
        }

        @Deprecated("Deprecated in Java")
        @Suppress("DEPRECATION")
        override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic, statut: Int) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
                attente?.complete(if (statut == BluetoothGatt.GATT_SUCCESS) c.value ?: ByteArray(0) else null)
            }
        }

        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, valeur: ByteArray) = notifie(c, valeur)

        @Deprecated("Deprecated in Java")
        @Suppress("DEPRECATION")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) notifie(c, c.value ?: ByteArray(0))
        }
    }

    private fun notifie(c: BluetoothGattCharacteristic, valeur: ByteArray) {
        when (c.uuid.toString().lowercase()) {
            // MeshCore : la notification EST la trame.
            MeshCore.TX -> operations.trySend { traiter(valeur) }
            // Meshtastic : elle dit seulement « il y a quelque chose à lire ».
            Meshtastic.FROM_NUM -> operations.trySend { lireToutMeshtastic() }
        }
    }

    /** Après la découverte des services : appairage, notifications, présentation. */
    private suspend fun preparer(g: BluetoothGatt) {
        val p = pilote ?: return
        // Le lien transporte du clair et des clés : pas de dialogue sans appairage chiffré.
        if (g.device.bondState != BluetoothDevice.BOND_BONDED) {
            g.device.createBond()
            val appairee = withTimeoutOrNull(60_000) { while (g.device.bondState != BluetoothDevice.BOND_BONDED) delay(500); true }
            if (appairee == null) { fermer("L'appairage avec la radio n'a pas abouti. Vérifiez le code affiché sur la radio."); return }
        }
        val (service, aNotifier) = when (p.protocole) {
            Protocole.MESHCORE -> MeshCore.SERVICE to MeshCore.TX
            Protocole.MESHTASTIC -> Meshtastic.SERVICE to Meshtastic.FROM_NUM
        }
        val notification = g.getService(UUID.fromString(service))?.getCharacteristic(UUID.fromString(aNotifier))
        if (notification == null) { fermer("Cette radio ne propose pas le service attendu. Son firmware est peut-être trop ancien."); return }
        g.setCharacteristicNotification(notification, true)
        notification.getDescriptor(UUID.fromString(CCCD))?.let { descripteur ->
            operation {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    g.writeDescriptor(descripteur, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE) == android.bluetooth.BluetoothStatusCodes.SUCCESS
                } else {
                    @Suppress("DEPRECATION")
                    run { descripteur.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE; g.writeDescriptor(descripteur) }
                }
            }
        }
        ecrireTout(p, p.ouverture(System.currentTimeMillis() / 1000))
        battre(p)
    }

    /**
     * Plusieurs trames à la suite. MeshCore n'a que quatre places par sens et jette ce qui déborde
     * (30/11/2026) : on laisse 80 ms entre deux trames, le temps qu'il en traite une et envoie sa
     * réponse (il en envoie une toutes les 60 ms au plus).
     */
    private suspend fun ecrireTout(p: PiloteRadio, trames: List<ByteArray>) {
        trames.forEachIndexed { i, t ->
            if (i > 0 && p.protocole == Protocole.MESHCORE) delay(ESPACEMENT_MESHCORE_MS)
            ecrire(t)
        }
    }

    /** Comme `ecrireTout`, mais s'arrête au premier échec et le dit (envois de l'utilisateur :
     * une région de canal ajoute deux trames autour du message, 01/12/2026). */
    private suspend fun ecrireToutesOuRien(p: PiloteRadio, trames: List<ByteArray>): Boolean =
        trames.withIndex().all { (i, t) ->
            if (i > 0 && p.protocole == Protocole.MESHCORE) delay(ESPACEMENT_MESHCORE_MS)
            ecrire(t)
        }

    /** La radio ne répond plus alors que la liaison tient (30/11/2026) : on la rouvre, comme
     * après une coupure, et on le note avec les coupures. */
    private fun muette(p: PiloteRadio) {
        if (pilote !== p) return
        val maintenant = System.currentTimeMillis()
        val tenue = preteDepuis?.let { maintenant - it }
        _coupures.value = (_coupures.value + Coupure(maintenant, CODE_MUETTE, tenue)).takeLast(50)
        android.util.Log.i("RadioBluetooth", "radio muette : liaison rouverte, liaison tenue ${tenue?.div(1000)} s")
        fermer("La radio ne répondait plus. Reconnexion…", rapide = true)
    }

    /** Chaque seconde (28/11/2026) : le pilote renvoie un message direct resté sans accusé, ou
     * conclut qu'il n'a pas été remis. */
    private fun tictac(p: PiloteRadio) {
        val file = operations
        portee.launch {
            while (pilote === p) {
                delay(1_000)
                file.trySend {
                    val r = p.tic(System.currentTimeMillis())
                    if (p.muette) { portee.launch { muette(p) }; return@trySend }
                    app.messagerieRadio.accuser(r.accuses)
                    ecrireTout(p, r.aEcrire)
                }
            }
        }
    }

    private fun battre(p: PiloteRadio) {
        tictac(p)
        if (p.periodeBattementMs <= 0) return
        val file = operations
        portee.launch {
            while (pilote === p) { delay(p.periodeBattementMs); p.battement()?.let { b -> file.trySend { ecrire(b) } } }
        }
    }

    // --- Par le réseau (TCP/IP) ------------------------------------------------------------

    private fun ouvrirParLeReseau(radio: RadioTrouvee) {
        val c = CadrageFlux.pour(radio.protocole)
        val adresse = (AdresseReseau.lire(radio.adresse, c.portParDefaut) as? AdresseReseau.Companion.Lecture.Valide)?.adresse
        if (adresse == null) { _etat.value = Etat(erreur = "Adresse de radio refusée : ${radio.adresse}."); return }
        fermer(null, garderVoulue = true)
        val p = when (radio.protocole) {
            Protocole.MESHCORE -> PiloteMeshCore(AES) { System.currentTimeMillis() }.also { it.regionsCanaux = RegionsCanaux.lire(app) }
            Protocole.MESHTASTIC -> PiloteMeshtastic(horloge = { System.currentTimeMillis() }) { Random.nextLong(1, 0xffffffffL) }
        }
        pilote = p
        cadrage = c
        operations = Channel(Channel.UNLIMITED)
        val file = operations
        session = portee.launch { for (operation in file) runCatching { operation() } }
        _etat.value = Etat(phase = Phase.CONNEXION, nom = radio.nom, protocole = radio.protocole, reseau = true)
        portee.launch(Dispatchers.IO) {
            val s = Socket()
            try {
                s.connect(InetSocketAddress(adresse.hote, adresse.port), 8_000)
                s.tcpNoDelay = true
                s.keepAlive = true
            } catch (e: Exception) {
                runCatching { s.close() }
                if (pilote === p) fermer("La radio ne répond pas à $adresse. Vérifiez qu'elle et le téléphone sont sur le même Wi-Fi.")
                return@launch
            }
            if (pilote !== p) { runCatching { s.close() }; return@launch }
            prise = s
            file.trySend {
                ecrireBrut(c.reveil())
                if (c.reveil().isNotEmpty()) delay(100)
                ecrireTout(p, p.ouverture(System.currentTimeMillis() / 1000))
                battre(p)
            }
            // La radio pousse ses trames d'elle-même : on lit le flux jusqu'à sa fermeture.
            val decoupeur = c.decoupeur()
            val tampon = ByteArray(1024)
            try {
                val entree = s.getInputStream()
                while (true) {
                    val lus = entree.read(tampon)
                    if (lus < 0) break
                    decoupeur.pousser(tampon, lus).forEach { trame -> file.trySend { traiter(trame) } }
                }
            } catch (_: Exception) { /* prise fermée ou réseau perdu */ }
            if (prise === s) fermer("La liaison réseau avec la radio est coupée. Nouvelle tentative dans quelques instants.")
        }
    }

    /** Une radio branchée en USB (02/12/2026) : retrouvée par sa clé « usb:vid:pid ». */
    fun connecterParUsb(protocole: Protocole, appareil: UsbSerie.Appareil) =
        connecter(RadioTrouvee(appareil.cle, appareil.nom, protocole, usb = true))

    private fun ouvrirParUsb(radio: RadioTrouvee) {
        val c = CadrageFlux.pour(radio.protocole)
        fermer(null, garderVoulue = true)
        val p = when (radio.protocole) {
            Protocole.MESHCORE -> PiloteMeshCore(AES) { System.currentTimeMillis() }.also { it.regionsCanaux = RegionsCanaux.lire(app) }
            Protocole.MESHTASTIC -> PiloteMeshtastic(horloge = { System.currentTimeMillis() }) { Random.nextLong(1, 0xffffffffL) }
        }
        pilote = p
        cadrage = c
        operations = Channel(Channel.UNLIMITED)
        val file = operations
        session = portee.launch { for (operation in file) runCatching { operation() } }
        _etat.value = Etat(phase = Phase.CONNEXION, nom = radio.nom, protocole = radio.protocole, usb = true)
        portee.launch(Dispatchers.IO) {
            val appareil = UsbSerie.trouver(app, radio.adresse)
            if (appareil == null) {
                if (pilote === p) fermer("La radio USB n'est pas branchée. Branchez-la (câble OTG) : la liaison reprendra seule.")
                return@launch
            }
            if (!UsbSerie.autoriser(app, appareil.device)) {
                if (pilote === p) fermer("Accès à la radio USB refusé. Rebranchez-la et acceptez la demande d'Android.")
                return@launch
            }
            val port = UsbSerie.ouvrir(app, appareil)
            if (port == null) {
                if (pilote === p) fermer("La radio USB ne répond pas (${appareil.puce.libelle}). Débranchez-la et rebranchez-la.")
                return@launch
            }
            if (pilote !== p) { port.fermer(); return@launch }
            portUsb = port
            file.trySend {
                ecrireBrut(c.reveil())
                if (c.reveil().isNotEmpty()) delay(100)
                ecrireTout(p, p.ouverture(System.currentTimeMillis() / 1000))
                battre(p)
            }
            // La radio pousse ses trames d'elle-même : on lit le port jusqu'à sa fermeture.
            val decoupeur = c.decoupeur()
            val tampon = ByteArray(1024)
            var silences = 0
            while (port.ouvert && portUsb === port) {
                val lus = port.lire(tampon)
                if (lus < 0) break
                if (lus > 0) { silences = 0; decoupeur.pousser(tampon, lus).forEach { trame -> file.trySend { traiter(trame) } } }
                // Débranchée : Android retire l'appareil, la lecture ne rend plus rien. On le
                // vérifie toutes les 5 secondes de silence.
                else if (++silences >= 25) { silences = 0; if (UsbSerie.trouver(app, radio.adresse) == null) break }
            }
            if (portUsb === port) fermer("La radio USB est débranchée. Nouvelle tentative dans quelques instants.")
        }
    }

    private suspend fun ecrireBrut(octets: ByteArray): Boolean {
        if (octets.isEmpty()) return true
        portUsb?.let { port -> return withContext(Dispatchers.IO) { port.ecrire(octets) } }
        val s = prise ?: return false
        return withContext(Dispatchers.IO) {
            runCatching { s.getOutputStream().apply { write(octets); flush() } }.isSuccess
        }
    }

    /** Une opération Bluetooth, et sa fin attendue. @return ce qu'elle a rendu, ou `null`. */
    private suspend fun operation(lancer: () -> Boolean): ByteArray? {
        val fin = CompletableDeferred<ByteArray?>()
        attente = fin
        if (!lancer()) { attente = null; return null }
        return withTimeoutOrNull(8_000) { fin.await() }.also { attente = null }
    }

    private suspend fun ecrire(octets: ByteArray): Boolean {
        cadrage?.let { c -> return ecrireBrut(c.encadrer(octets)) }
        val g = gatt ?: return false
        val p = pilote ?: return false
        val (service, cible) = when (p.protocole) {
            Protocole.MESHCORE -> MeshCore.SERVICE to MeshCore.RX
            Protocole.MESHTASTIC -> Meshtastic.SERVICE to Meshtastic.TO_RADIO
        }
        val c = g.getService(UUID.fromString(service))?.getCharacteristic(UUID.fromString(cible)) ?: return false
        val ecrit = operation {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                g.writeCharacteristic(c, octets, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) == android.bluetooth.BluetoothStatusCodes.SUCCESS
            } else {
                @Suppress("DEPRECATION")
                run { c.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT; c.value = octets; g.writeCharacteristic(c) }
            }
        } != null
        // Meshtastic ne pousse rien : après chaque écriture, on va lire ce qu'il répond.
        if (ecrit && p.protocole == Protocole.MESHTASTIC) lireToutMeshtastic()
        return ecrit
    }

    private suspend fun lireToutMeshtastic() {
        val g = gatt ?: return
        val c = g.getService(UUID.fromString(Meshtastic.SERVICE))?.getCharacteristic(UUID.fromString(Meshtastic.FROM_RADIO)) ?: return
        while (true) {
            val trame = operation { g.readCharacteristic(c) } ?: return
            if (trame.isEmpty()) return                      // file vide
            traiter(trame)
        }
    }

    /** Une trame de la radio : le pilote dit quoi répondre et ce qu'elle portait. */
    private suspend fun traiter(trame: ByteArray) {
        val p = pilote ?: return
        val reaction = p.recevoir(trame)
        if (p.prete && preteDepuis == null) {
            val maintenant = System.currentTimeMillis()
            preteDepuis = maintenant
            // wadamesh : le journal radio complet se redemande à chaque connexion (il ne le garde pas).
            if (p is PiloteMeshCore && app.getSharedPreferences("radio", android.content.Context.MODE_PRIVATE).getBoolean("journal-complet", false)) {
                ecrire(fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore.journalComplet(true))
            }
            // La liaison revient après une coupure : on note en combien de temps.
            _coupures.value.lastOrNull()?.takeIf { it.repriseMs == null && maintenant - it.heureMs < 600_000 }?.let { c ->
                _coupures.value = _coupures.value.dropLast(1) + c.copy(repriseMs = maintenant - c.heureMs)
            }
        }
        _etat.value = _etat.value.copy(
            phase = if (p.prete) Phase.PRETE else Phase.CONNEXION,
            nom = p.identite ?: _etat.value.nom, canaux = p.canaux, erreur = null, reseau = cadrage != null,
        )
        if (p.prete) app.radio.lienChange()
        if (p.avance.version != _avance.value.version) _avance.value = p.avance
        for (message in reaction.messages) {
            val canal = p.canaux.firstOrNull { it.index == message.canal } ?: continue
            val emetteur = message.de?.let { app.messagerieRadio.nomDuContact(MessagerieRadio.cle(p.protocole, "d:$it")) }
            val equipes = app.equipes.equipes.value
            // Canal de crise (23/11/2026) : « @ALPHA texte » est pour l'équipe Alpha.
            val parCrise = equipes.firstNotNullOfOrNull { e ->
                val cc = e.canalCrise ?: return@firstNotNullOfOrNull null
                if (p.canalNomme(cc.nomPour(p.protocole == Protocole.MESHCORE))?.index != canal.index) null
                else cc.pourMoi(message.texte)?.let { e to it }
            }
            val estCanalDeCrise = equipes.any { e -> e.canalCrise?.let { p.canalNomme(it.nomPour(p.protocole == Protocole.MESHCORE))?.index == canal.index } == true }
            val ancienCanal = equipes.firstOrNull { p.canalNomme(canalDe(it, p.protocole))?.index == canal.index }
            // Rien ne se perd hors de portée des passerelles : ce que la radio a entendu sur un
            // canal de la plateforme (ou EMCOM) est remis au serveur au retour du réseau.
            // Un message rejoué par un routeur (28/11/2026) a déjà pu remonter : on ne le renvoie pas.
            if (!message.differe && (estCanalDeCrise || ancienCanal != null || PlanRadio.normaliser(canal.nom) == "fr_emcom")) {
                remonter(p.protocole, canal.nom, emetteur, message.texte)
            }
            // Une radio supplémentaire de la passerelle (02/12/2026) relaie et remonte, mais ne
            // nourrit pas les conversations d'équipe : la radio principale du protocole s'en charge.
            if (rang != 0) continue
            val (equipe, texte) = parCrise ?: (ancienCanal?.let { it to message.texte } ?: continue)
            val quand = if (message.differe && message.heureS > 0) message.heureS * 1000 else System.currentTimeMillis()
            val nouveau = app.equipes.entenduParRadio(equipe.id, texte, quand, emetteur) ?: continue
            if (message.differe) continue                    // un message manqué ne sonne pas
            // La veille ne fait pas sonner ce que la radio a entendu : c'est ici (23/11/2026).
            // Une notification par équipe, mise à jour à chaque message ; un Danger ou une demande
            // de secours sonne en plus en urgent.
            if (!(app.premierPlan && app.equipeAffichee == equipe.id)) {
                app.alertes.conversation(idNotificationEquipe(equipe.id), "${equipe.nom} · par radio",
                    FormatNotification.ligneRadio(nouveau.auteur, nouveau.texte), Alerte.Genre.MESSAGE, equipe.id)
            }
            FormatNotification.urgenceTerrain(app, nouveau.auteur, nouveau.texte, equipe.id)
        }
        // Tous les canaux du nœud et les messages directs, pour la messagerie radio (22/11/2026).
        // APK pilotage (01/12/2026) : passerelle vers le serveur, et main courante hors connexion.
        app.postePilotage.recu(this, p, reaction.messages, reaction.directs)
        // La messagerie radio est celle de la radio principale de chaque protocole : ses clés de
        // conversation (protocole, canal) ne distinguent pas deux radios du même protocole.
        if (rang == 0) {
            app.messagerieRadio.recevoir(reaction.messages, reaction.directs, p)
            app.messagerieRadio.accuser(reaction.accuses)
            app.messagerieRadio.joindreChemins(reaction.chemins)
            app.messagerieRadio.joindreEchos(reaction.echos)
        }
        ecrireTout(p, reaction.aEcrire)
    }

    // --- Utilisateur radio avancé (22/11/2026) ---------------------------------------------

    private val _avance = MutableStateFlow(PiloteRadio.Avance())
    /** Tout ce que la radio a décrit d'elle-même : réglages, canaux complets, contacts. */
    val avance: StateFlow<PiloteRadio.Avance> = _avance

    val piloteCourant: PiloteRadio? get() = pilote

    /**
     * Envoie des trames d'administration déjà formées (le pilote sait les construire). Rend vrai
     * si toutes sont parties. Les clés et secrets ne sont jamais journalisés ici.
     */
    suspend fun envoyerAdmin(trames: List<ByteArray>): Boolean {
        val p = pilote?.takeIf { it.prete } ?: return false
        if (trames.isEmpty()) return false
        val fin = CompletableDeferred<Boolean>()
        if (operations.trySend { fin.complete(ecrireToutesOuRien(p, trames)) }.isFailure) return false
        return withTimeoutOrNull(30_000) { fin.await() } == true
    }

    /** Relit réglages, canaux et contacts (après une écriture : on vérifie ce que la radio a gardé). */
    suspend fun relireAvance(): Boolean = when (val p = pilote) {
        is PiloteMeshCore -> envoyerAdmin(p.relireTout())
        is PiloteMeshtastic -> envoyerAdmin(p.relireTout())
        else -> false
    }

    // --- Émission ------------------------------------------------------------------------

    suspend fun envoyerAEquipe(equipe: Equipe, texte: String): String? {
        val p = pilote?.takeIf { it.prete } ?: return null
        // Le canal de la crise d'abord, adressé « @INDICATIF » (23/11/2026) ; à défaut l'ancien
        // canal de l'équipe (téléphones et passerelles pas encore alignés).
        val cc = equipe.canalCrise
        val parCrise = cc?.let { p.canalNomme(it.nomPour(p.protocole == Protocole.MESHCORE)) }
        val canal = parCrise ?: p.canalNomme(canalDe(equipe, p.protocole)) ?: return null
        val contenu = if (parCrise != null && cc != null) cc.adresser(texte) else texte
        val trames = p.envoyerSurCanal(canal.index, app.radio.texteSelonLaZone(contenu), System.currentTimeMillis() / 1000)
        val fin = CompletableDeferred<Boolean>()
        // 0 : en attente de la radio ; 1 : écriture commencée ; 2 : abandonnée.
        val etape = java.util.concurrent.atomic.AtomicInteger(0)
        if (operations.trySend { if (etape.compareAndSet(0, 1)) fin.complete(ecrireToutesOuRien(p, trames)) }.isFailure) return null
        val parti = withTimeoutOrNull(20_000) { fin.await() }
            // La radio n'a pas eu la main à temps. Si l'écriture n'a pas commencé, elle est
            // annulée : sinon le message partirait plus tard sans être noté « parti », puis une
            // seconde fois au passage suivant. Si elle a commencé, on attend qu'elle finisse.
            ?: if (etape.compareAndSet(0, 2)) false else withTimeoutOrNull(30_000) { fin.await() } ?: false
        return if (parti) p.protocole.name else null
    }

    /**
     * Fait signer des octets par la clé du nœud MeshCore relié (preuve de détention, 22/12/2026).
     * C'est une commande du protocole compagnon : la radio répond au téléphone, rien n'est émis.
     * Rend la signature (64 octets), ou null si la radio n'est pas une MeshCore prête, ne connaît
     * pas la commande (firmware ancien) ou ne répond pas à temps.
     */
    suspend fun signerParLeNoeud(donnees: ByteArray, etiquette: String): ByteArray? {
        val p = (pilote as? PiloteMeshCore)?.takeIf { it.prete } ?: return null
        if (!envoyerAdmin(p.signerOctets(donnees, etiquette))) return null
        return withTimeoutOrNull(8_000) { avance.first { it.signature?.first == etiquette } }
            ?.signature?.second?.takeIf { it.size == 64 }
    }

    /** Le canal par lequel on parle à cette équipe sur la radio connectée : celui de la crise,
     * sinon l'ancien canal de l'équipe. */
    fun canalPour(equipe: Equipe): CanalRadio? = pilote?.let { p ->
        equipe.canalCrise?.let { p.canalNomme(it.nomPour(p.protocole == Protocole.MESHCORE)) } ?: p.canalNomme(canalDe(equipe, p.protocole))
    }

    /**
     * Garde, pour le serveur, un message entendu par cette radio. Rien n'attend ici : la
     * coroutine de la radio ne doit jamais être retenue par une écriture sur disque, encore
     * moins par un envoi en cours.
     */
    private fun remonter(protocole: Protocole, canal: String, auteur: String?, texte: String) {
        val maintenant = System.currentTimeMillis()
        val minute = maintenant / 60_000
        fun identifiant(m: Long) = "${protocole.name}-${canal.hashCode().toUInt().toString(16)}-${texte.hashCode().toUInt().toString(16)}-$m"
        // La même trame remise deux fois, y compris à cheval sur deux minutes, ne remonte qu'une fois.
        if (app.entendus.connu(identifiant(minute)) || app.entendus.connu(identifiant(minute - 1))) return
        val charge = kotlinx.serialization.json.buildJsonObject {
            put("identifiant", kotlinx.serialization.json.JsonPrimitive(identifiant(minute)))
            put("protocole", kotlinx.serialization.json.JsonPrimitive(protocole.name))
            put("canal", kotlinx.serialization.json.JsonPrimitive(canal))
            if (auteur != null) put("auteur", kotlinx.serialization.json.JsonPrimitive(auteur))
            put("texte", kotlinx.serialization.json.JsonPrimitive(texte))
            put("entendu_le", kotlinx.serialization.json.JsonPrimitive(java.time.Instant.ofEpochMilli(maintenant).toString()))
        }
        portee.launch { runCatching { app.entendus.noter(charge) } }
    }

    fun canalDe(equipe: Equipe, protocole: Protocole = emplacement): String? =
        if (protocole == Protocole.MESHCORE) equipe.canalMeshCore else equipe.canalMeshtastic

    private val FICHIER = "radio-${emplacement.name.lowercase()}" + if (rang == 0) "" else "-$rang"

    companion object {
        /** Ce que dit le code de coupure d'Android (BluetoothGatt, codes HCI). */
        fun raisonCoupure(code: Int): String = when (code) {
            0 -> "fermée normalement"
            8 -> "la radio ne répond plus : distance, obstacle, ou radio occupée ou figée"
            19 -> "la radio a fermé la liaison"
            22 -> "le téléphone a fermé la liaison"
            34 -> "la radio n'a pas répondu à temps"
            62 -> "connexion impossible à établir"
            133 -> "erreur Bluetooth du téléphone"
            CODE_MUETTE -> "la radio ne répondait plus, liaison rouverte"
            else -> "code $code"
        }
        /** AES-128 ECB de la plate-forme : reconnaître les copies relayées de mes messages de canal MeshCore. */
        private val AES = fr.assistacrise.mobile.lien.meshcore.AesEcb { cle, bloc ->
            javax.crypto.Cipher.getInstance("AES/ECB/NoPadding")
                .apply { init(javax.crypto.Cipher.DECRYPT_MODE, javax.crypto.spec.SecretKeySpec(cle, "AES")) }.doFinal(bloc)
        }
        fun idNotificationEquipe(equipe: String) = "equipe-radio:$equipe"
        private const val ANCIEN_FICHIER = "radio"
        private const val RESEAU = "reseau"
        private const val BLUETOOTH = "bluetooth"
        private const val USB = "usb"
        private const val CCCD = "00002902-0000-1000-8000-00805f9b34fb"
        /** Pas un code d'Android : la radio s'est tue alors que la liaison tenait (30/11/2026). */
        const val CODE_MUETTE = -1
        private const val ESPACEMENT_MESHCORE_MS = 80L

        val PERMISSIONS: Array<String> =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
            else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)

        fun autorise(contexte: Context): Boolean =
            PERMISSIONS.all { contexte.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
    }
}
