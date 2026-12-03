package fr.assistacrise.mobile

import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.os.ParcelUuid
import fr.assistacrise.mobile.domaine.Equipe
import fr.assistacrise.mobile.donnees.EmetteurRadio
import fr.assistacrise.mobile.lien.AdresseReseau
import fr.assistacrise.mobile.lien.CadrageFlux
import fr.assistacrise.mobile.lien.CanalRadio
import fr.assistacrise.mobile.lien.Protocole
import fr.assistacrise.mobile.lien.meshcore.MeshCore
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import java.util.UUID

/**
 * Les radios du téléphone (23/11/2026) : une Meshtastic et une MeshCore, en même temps si
 * l'intervenant a les deux. « Peux-tu prévoir que je peux avoir un nœud MeshCore et un
 * Meshtastic en même temps sur le même téléphone ? »
 *
 * Chaque protocole a sa liaison (`LiaisonRadio`), retenue et reconnectée seule. Ici : la
 * recherche Bluetooth (commune), l'aiguillage vers la bonne liaison, et l'émission vers une
 * équipe — sur **chaque** radio qui porte le canal de l'équipe, pour que les deux réseaux
 * l'entendent. Le serveur apprend ensuite par quels réseaux le message est déjà parti
 * (`deja_emis_radio`), et les ponts ne le répètent sur aucun d'eux.
 *
 * Aucun canal n'est jamais créé ici : on n'emploie que le canal de l'équipe, tel que la
 * plateforme l'installe, retrouvé par son nom. Absent de la radio, le message attend le réseau.
 */
@SuppressLint("MissingPermission")   // `LiaisonRadio.autorise` vérifiée avant chaque recherche
/** Radios par protocole sur une passerelle pilotage (02/12/2026). */
const val RADIOS_PAR_PROTOCOLE_PILOTAGE = 2

class Radios(private val app: Application) : EmetteurRadio {
    val meshtastic = LiaisonRadio(app, Protocole.MESHTASTIC)
    val meshcore = LiaisonRadio(app, Protocole.MESHCORE)
    /** Radios par protocole : une pour l'intervenant ; plusieurs pour la passerelle pilotage
     * (02/12/2026 : « Meshtastic, MeshCore, voire deux de chaque avec des paramètres radio différents »). */
    val parProtocole: Int = if (Poste.pilotage) RADIOS_PAR_PROTOCOLE_PILOTAGE else 1
    /** Les emplacements au-delà de la radio principale de chaque protocole. */
    val supplementaires: List<LiaisonRadio> = (1 until parProtocole).flatMap { r ->
        listOf(LiaisonRadio(app, Protocole.MESHTASTIC, r), LiaisonRadio(app, Protocole.MESHCORE, r))
    }
    val toutes: List<LiaisonRadio> = listOf(meshtastic, meshcore) + supplementaires

    /** L'emplacement principal d'un protocole, prêt ou non (connexion, « Oublier »). */
    fun principale(protocole: Protocole): LiaisonRadio = if (protocole == Protocole.MESHCORE) meshcore else meshtastic

    /** La radio d'un protocole pour la messagerie radio, les réglages avancés et les canaux
     * d'équipe : la principale si elle est prête, sinon une radio prête d'un emplacement
     * supplémentaire (02/12/2026 : radio Meshtastic branchée en « Meshtastic 2 » sur la
     * passerelle pilotage, principale vide), sinon la principale. */
    fun pour(protocole: Protocole): LiaisonRadio {
        val p = principale(protocole)
        if (p.etat.value.phase == LiaisonRadio.Phase.PRETE) return p
        return supplementaires.firstOrNull { it.emplacement == protocole && it.etat.value.phase == LiaisonRadio.Phase.PRETE } ?: p
    }

    fun parId(id: String): LiaisonRadio? = toutes.firstOrNull { it.id == id }

    /** Où connecter une radio : l'emplacement qui la tient déjà, sinon le premier libre de son
     * protocole, sinon la radio principale (elle est alors remplacée, comme avant). */
    fun emplacementPour(protocole: Protocole, adresse: String): LiaisonRadio {
        val candidats = toutes.filter { it.emplacement == protocole }
        return candidats.firstOrNull { it.adresseVoulue == adresse } ?: candidats.firstOrNull { !it.choisie() } ?: principale(protocole)
    }

    private val portee = CoroutineScope(SupervisorJob() + Dispatchers.Default + Garde.coroutines)

    /** L'état de toutes les liaisons, dans l'ordre de `toutes` (Meshtastic puis MeshCore, puis les supplémentaires). */
    val etats: StateFlow<List<LiaisonRadio.Etat>> = combine(toutes.map { it.etat }) { it.toList() }
        .stateIn(portee, SharingStarted.Eagerly, toutes.map { it.etat.value })

    /** Les liaisons prêtes à émettre. */
    fun pretes(): List<LiaisonRadio> = toutes.filter { it.etat.value.phase == LiaisonRadio.Phase.PRETE }

    // --- Recherche (commune aux deux protocoles) -----------------------------------------

    private val _trouvees = MutableStateFlow<List<LiaisonRadio.RadioTrouvee>>(emptyList())
    val trouvees: StateFlow<List<LiaisonRadio.RadioTrouvee>> = _trouvees
    private val _recherche = MutableStateFlow(false)
    val recherche: StateFlow<Boolean> = _recherche
    private val _erreurRecherche = MutableStateFlow<String?>(null)
    val erreurRecherche: StateFlow<String?> = _erreurRecherche
    private val adaptateur get() = app.getSystemService(BluetoothManager::class.java)?.adapter

    private val ecouteRecherche = object : ScanCallback() {
        override fun onScanResult(type: Int, resultat: ScanResult) {
            val services = resultat.scanRecord?.serviceUuids?.map { it.uuid.toString().lowercase() } ?: return
            val protocole = when {
                MeshCore.SERVICE in services -> Protocole.MESHCORE
                Meshtastic.SERVICE in services -> Protocole.MESHTASTIC
                else -> return
            }
            val radio = LiaisonRadio.RadioTrouvee(resultat.device.address, resultat.device.name ?: resultat.scanRecord?.deviceName ?: "Radio sans nom", protocole)
            if (_trouvees.value.none { it.adresse == radio.adresse }) _trouvees.value = _trouvees.value + radio
        }
    }

    fun chercher() {
        val scanner = adaptateur?.takeIf { it.isEnabled && LiaisonRadio.autorise(app) }?.bluetoothLeScanner
        if (scanner == null) {
            _erreurRecherche.value = "Le Bluetooth est éteint ou indisponible sur ce téléphone."
            return
        }
        _erreurRecherche.value = null
        _trouvees.value = emptyList()
        _recherche.value = true
        val filtres = listOf(MeshCore.SERVICE, Meshtastic.SERVICE).map {
            ScanFilter.Builder().setServiceUuid(ParcelUuid(UUID.fromString(it))).build()
        }
        scanner.startScan(filtres, ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), ecouteRecherche)
        // Une recherche qu'on oublie d'arrêter vide la batterie.
        portee.launch { delay(30_000); arreterLaRecherche() }
    }

    fun arreterLaRecherche() {
        runCatching { adaptateur?.bluetoothLeScanner?.stopScan(ecouteRecherche) }
        _recherche.value = false
    }

    // --- Connexion -----------------------------------------------------------------------

    /** Connecte la radio sur l'emplacement de son protocole ; l'autre radio, s'il y en a une, reste. */
    fun connecter(radio: LiaisonRadio.RadioTrouvee) {
        arreterLaRecherche()
        emplacementPour(radio.protocole, radio.adresse).connecter(radio)
    }

    /** L'adresse telle que l'emplacement la retient (« 172.16.1.114:4403 ») : comparée à la saisie
     * brute (« 172.16.1.114 »), elle ne correspondait jamais et la même radio partait dans le second
     * emplacement, d'où deux liaisons vers le même proxy (03/12/2026). */
    fun connecterParLeReseau(protocole: Protocole, adresse: String): String? {
        val lecture = AdresseReseau.lire(adresse, CadrageFlux.pour(protocole).portParDefaut)
        val retenue = (lecture as? AdresseReseau.Companion.Lecture.Valide)?.adresse?.toString() ?: adresse.trim()
        return emplacementPour(protocole, retenue).connecterParLeReseau(protocole, adresse)
    }
    /** Une radio branchée en USB (02/12/2026). */
    fun connecterParUsb(protocole: Protocole, appareil: UsbSerie.Appareil) =
        emplacementPour(protocole, appareil.cle).connecterParUsb(protocole, appareil)

    fun deconnecter(protocole: Protocole) = principale(protocole).deconnecter()
    fun deconnecterLiaison(id: String) = parId(id)?.deconnecter()
    fun toutDeconnecter() = toutes.forEach { it.deconnecter() }

    /** Une radio au moins est-elle choisie ? Le service de terrain reste alors en vie. */
    fun choisie(): Boolean = toutes.any { it.choisie() }

    suspend fun reprendre() { toutes.forEach { it.reprendre() }; oublierLesDoublons() }
    suspend fun reprendreSiChoisie() { toutes.forEach { it.reprendreSiChoisie() }; oublierLesDoublons() }

    /** La même radio retenue par deux emplacements d'un protocole (avant le 03/12/2026, voir
     * `connecterParLeReseau`) : le premier la garde, l'autre l'oublie. */
    private fun oublierLesDoublons() {
        val vues = HashSet<String>()
        for (l in toutes) {
            val a = l.adresseVoulue ?: continue
            if (!vues.add("${l.emplacement.name}|$a")) l.deconnecter()
        }
    }

    /** Le lien radio de l'application : vrai tant qu'une radio au moins est prête. */
    fun lienChange() = app.lien.radio(pretes().isNotEmpty())

    // --- Émission ------------------------------------------------------------------------

    /** Sur chaque radio prête qui porte le canal de l'équipe. Rend « MESHTASTIC,MESHCORE », l'un des deux, ou null. */
    override suspend fun envoyerAEquipe(equipe: Equipe, texte: String): String? =
        pretes().mapNotNull { it.envoyerAEquipe(equipe, texte) }.joinToString(",").ifEmpty { null }

    /** Le canal de cette équipe, radio par radio. */
    fun canauxPour(equipe: Equipe): List<Pair<Protocole, CanalRadio>> =
        toutes.mapNotNull { l -> l.canalPour(equipe)?.let { l.emplacement to it } }

    /**
     * En formation, la règle du serveur pour la démo (`_contenu_message_mesh_demo`) : la radio
     * est réelle et ses voisins aussi, donc le message est préfixé « [démo] » et gardé court.
     */
    fun texteSelonLaZone(texte: String): String {
        if (!app.session.enFormation) return texte
        val propre = texte.trim()
        val prefixe = if (propre.lowercase().startsWith("[démo]")) "" else "[démo] "
        val disponible = 100 - prefixe.length
        return prefixe + if (propre.length > disponible) propre.take(disponible - 1).trimEnd() + "…" else propre
    }

    /**
     * L'équipe dont ce canal est le canal radio, géré par la plateforme : le menu radio avancé
     * le signale, et demande une confirmation renforcée avant d'y toucher (23/11/2026 : « il
     * faut s'aligner sur les canaux, vu qu'on en a peu, pour éviter la perte de données »).
     */
    fun equipeDuCanal(protocole: Protocole, index: Int): Equipe? {
        val l = pour(protocole)
        return app.equipes.equipes.value.firstOrNull { l.canalPour(it)?.index == index }
    }
}
