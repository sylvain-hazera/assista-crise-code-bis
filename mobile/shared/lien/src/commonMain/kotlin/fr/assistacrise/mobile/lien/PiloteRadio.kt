package fr.assistacrise.mobile.lien

import fr.assistacrise.mobile.lien.meshcore.AdminMeshCore
import fr.assistacrise.mobile.lien.meshcore.AesEcb
import fr.assistacrise.mobile.lien.meshcore.AesEcbChiffre
import fr.assistacrise.mobile.lien.meshcore.MeshCore
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import fr.assistacrise.mobile.lien.meshtastic.AdminMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.CanalMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.Conteneur
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import fr.assistacrise.mobile.lien.meshtastic.NoeudMeshtastic

/** Un canal configuré sur la radio de l'intervenant. */
data class CanalRadio(val index: Int, val nom: String)

/** Clé d'un canal pour les réglages de l'application : son nom, à la casse et au « # » près. */
fun cleCanal(nom: String): String = nom.trim().removePrefix("#").lowercase()

/**
 * Comment un message est arrivé (26/11/2026, « voir le nombre de sauts n'est pas implanté ») :
 * nombre de sauts (relais traversés), signal du dernier saut, passage par Internet. Ce que les
 * applications officielles affichent sous chaque message.
 * - MeshCore : `path_len` des trames V3 (6 bits bas = sauts ; 0xFF = arrivé par route directe) et SNR ;
 * - Meshtastic : `hop_start - hop_limit`, `rx_snr`, `rx_rssi`, `via_mqtt`.
 */
data class Reception(
    val sauts: Int? = null,
    val snr: Float? = null,
    val rssi: Int? = null,
    /** MeshCore : arrivé par une route directe connue (le nombre de sauts n'est pas transmis). */
    val routeDirecte: Boolean = false,
    /** Meshtastic : passé par un serveur MQTT (Internet) en chemin. */
    val parInternet: Boolean = false,
    /** MeshCore (27/11/2026) : les chemins par lesquels le message a été entendu, la copie
     * retenue par la radio en premier, et la signature qui reconnaîtra les copies suivantes. */
    val chemins: List<CheminEntendu> = emptyList(),
    val signature: String? = null,
)

/** Un chemin entendu : empreintes des relais (hexadécimal), de l'émetteur vers moi. */
data class CheminEntendu(val relais: List<String>, val snr: Float? = null, val rssi: Int? = null)

/** Un message entendu par la radio sur un canal. */
/** `de` : l'émetteur quand le protocole le dit (Meshtastic : « !1a2b3c4d ») ; MeshCore l'écrit dans le texte (« Nom: … »).
 * `id` : identifiant Meshtastic du paquet (0 en MeshCore) ; `repondA` : le message auquel il répond (Meshtastic `reply_id`) ;
 * `reaction` : vrai si le texte est un émoji posé sur `repondA` (Meshtastic `emoji`). */
data class MessageRadio(
    val canal: Int, val texte: String, val de: String? = null, val reception: Reception? = null,
    val id: Long = 0, val repondA: Long = 0, val reaction: Boolean = false,
    /** MeshCore : heure d'émission (secondes Unix) portée par la trame ; sert aux réactions. */
    val horodatageS: Long = 0,
    /** Meshtastic (28/11/2026) : rejoué par un routeur Store & Forward ; `heureS` : son heure d'origine. */
    val differe: Boolean = false,
    val heureS: Long = 0,
    /** MeshCore (03/12/2026) : entendu sur un canal écouté SANS emplacement (journal brut), ce
     * canal-là (« #ac-crises »…) ; `canal` vaut alors -1 et `texte` est la ligne complète. */
    val canalEcoute: String? = null,
)

/** Un message direct reçu (22/11/2026). `de` : « !1a2b3c4d » (Meshtastic) ou le préfixe de clé (MeshCore). */
data class MessageDirect(
    val de: String, val texte: String, val reception: Reception? = null,
    val id: Long = 0, val repondA: Long = 0, val reaction: Boolean = false,
    val horodatageS: Long = 0,
    val differe: Boolean = false,
    val heureS: Long = 0,
    /** MeshCore (28/11/2026) : message d'un salon, posté par l'auteur dont voici le début de clé. */
    val auteurSalon: String? = null,
)

/** Ce que devient un message envoyé (26/11/2026). ESSAI (28/11/2026) : pas d'accusé à temps,
 * la radio le renvoie (`tentative` : numéro de l'essai, à partir de 1). */
enum class StatutAccuse { RELAYE, RECU, ECHEC, ESSAI }

/** Un accusé pour un message envoyé : `id` est celui donné à l'envoi (paquet Meshtastic, ou
 * identifiant local d'un message direct MeshCore). `delaiMs` : aller-retour, quand la radio le dit. */
data class Accuse(val id: Long, val statut: StatutAccuse, val delaiMs: Long? = null, val raison: String? = null,
                  val tentative: Int? = null, val tentatives: Int? = null)

enum class Protocole(val libelle: String) { MESHCORE("MeshCore"), MESHTASTIC("Meshtastic") }

/**
 * Le dialogue avec une radio, sans rien savoir du Bluetooth.
 *
 * Un pilote est **passif** : on lui donne ce que la radio a dit, il rend ce qu'il faut lui
 * répondre. Aucune attente, aucun fil d'exécution — donc tout se teste sans radio, et la
 * couche Bluetooth n'a qu'à transporter des octets dans les deux sens.
 *
 * C'est aussi ici que s'arrête ce que l'application sait des deux protocoles : au-dessus,
 * on ne parle plus que de canaux et de messages (dossier § 4).
 */
abstract class PiloteRadio(val protocole: Protocole) {
    /** Le nom ou le numéro que la radio donne d'elle-même. */
    var identite: String? = null; protected set

    /** Vrai quand la radio a fini de se décrire : ses canaux sont connus. */
    var prete: Boolean = false; protected set

    protected val canauxConnus = LinkedHashMap<Int, String>()
    val canaux: List<CanalRadio> get() = canauxConnus.map { CanalRadio(it.key, it.value) }

    /** Ce qu'il faut écrire à la radio juste après la connexion. */
    abstract fun ouverture(secondesUnix: Long): List<ByteArray>

    /** Une trame arrive : ce qu'il faut répondre, et les messages de canal qu'elle porte. */
    abstract fun recevoir(trame: ByteArray): Reaction

    /** Appelé chaque seconde par la liaison (28/11/2026) : nouveaux essais et délais dépassés. */
    open fun tic(maintenant: Long): Reaction = Reaction()

    /** La radio ne répond plus alors que la liaison semble tenir (30/11/2026) : la liaison doit
     * être rouverte. Vu par la liaison après chaque `tic`. */
    open val muette: Boolean get() = false

    /** À écrire toutes les `periodeBattementMs`, ou rien si le protocole n'en veut pas. */
    open fun battement(): ByteArray? = null
    open val periodeBattementMs: Long get() = 0

    /** Les trames qui portent ce texte sur ce canal. Plusieurs si le texte est long. */
    abstract fun envoyerSurCanal(index: Int, texte: String, secondesUnix: Long): List<ByteArray>

    /** Le canal de la radio qui porte ce nom, à la casse et au « # » près. */
    fun canalNomme(nom: String?): CanalRadio? {
        val cherche = nom?.trim()?.removePrefix("#")?.lowercase()?.takeIf { it.isNotEmpty() } ?: return null
        return canaux.firstOrNull { it.nom.trim().removePrefix("#").lowercase() == cherche }
    }

    class Reaction(
        val aEcrire: List<ByteArray> = emptyList(),
        val messages: List<MessageRadio> = emptyList(),
        val directs: List<MessageDirect> = emptyList(),
        val accuses: List<Accuse> = emptyList(),
        /** MeshCore : une copie relayée d'un message déjà reçu (signature, chemin). */
        val chemins: List<Pair<String, CheminEntendu>> = emptyList(),
        /** MeshCore (28/11/2026) : une copie de MON message de canal, relayée par un répéteur et
         * entendue par ma radio (id local du message, chemin). */
        val echos: List<Pair<Long, CheminEntendu>> = emptyList(),
    )

    /**
     * « Utilisateur radio avancé » (22/11/2026) : tout ce que la radio a décrit d'elle-même,
     * réglages, canaux complets, contacts. `version` augmente à chaque nouveauté : la liaison
     * s'en sert pour rafraîchir l'écran.
     */
    data class Avance(
        val version: Int = 0,
        // Meshtastic
        val monNoeud: Long? = null,
        val reglages: Map<Pair<Conteneur, Int>, ByteArray> = emptyMap(),
        val canauxMeshtastic: Map<Int, CanalMeshtastic> = emptyMap(),
        val noeuds: Map<Long, NoeudMeshtastic> = emptyMap(),
        val proprietaire: Pair<String, String>? = null,
        // MeshCore
        val moi: AdminMeshCore.Moi? = null,
        val canauxMeshCore: Map<Int, AdminMeshCore.CanalComplet> = emptyMap(),
        val contacts: Map<String, AdminMeshCore.Contact> = emptyMap(),
        val carte: ByteArray? = null,
        /** Batterie de la radio connectée, en millivolts (MeshCore : demandée ; Meshtastic : fiche de mon nœud). */
        val batterieMv: Int? = null,
        /** Meshtastic : niveau de batterie de mon nœud, en % (101 = sur secteur). */
        val batteriePourcent: Int? = null,
        /** Meshtastic : dernières routes tracées, par nœud (26/11/2026). */
        val trajets: Map<Long, Meshtastic.Evenement.Trajet> = emptyMap(),
        /** MeshCore : dernières traces de chemin, par clé publique du contact (26/11/2026). */
        val tracesMeshCore: Map<String, TraceMeshCore> = emptyMap(),
        /** MeshCore : répéteurs et salons administrés à distance, par clé publique (26/11/2026). */
        val repeteurs: Map<String, SessionRepeteur> = emptyMap(),
        /** Dernière réponse à une commande (« OK », « refusée par la radio »). */
        val derniereReponse: String? = null,
        /** Ce que la radio signale (carnet plein, file pleine, avertissement) : texte et heure. */
        val avertissement: Pair<String, Long>? = null,
        // MeshCore (28/11/2026)
        val carnetPlein: Boolean = false,
        val ajoutAuto: OutilsMeshCore.AjoutAuto? = null,
        val statsMeshCore: OutilsMeshCore.Stats? = null,
        val telemetries: Map<String, TelemetrieContact> = emptyMap(),
        val cheminsDecouverts: Map<String, OutilsMeshCore.CheminDecouvert> = emptyMap(),
        /** Découverte de chemin demandée : clé du contact → heure. */
        val decouvertesDemandees: Map<String, Long> = emptyMap(),
        /** MeshCore : région de mes envois pour cette session seulement (null = celle par défaut,
         * "*" = sans région) ; la radio l'oublie à son redémarrage. */
        val porteeSession: String? = null,
        /** MeshCore, fonctions avancées (28/11/2026) : fiche de la radio, région de diffusion (""
         * = aucune, null = non lue), dernière signature (texte, signature), clé privée exportée —
         * gardée en mémoire le temps de l'afficher, jamais écrite —, ligne de commande locale. */
        val infosMeshCore: OutilsMeshCore.InfosRadio? = null,
        val region: String? = null,
        val signature: Pair<String, ByteArray>? = null,
        val clePrivee: ByteArray? = null,
        val consoleLocale: List<LigneConsole> = emptyList(),
        // Meshtastic (28/11/2026)
        val statsLocales: Meshtastic.StatsLocales? = null,
        val reperes: Map<Long, Meshtastic.Repere> = emptyMap(),
        val voisins: Map<Long, Pair<List<Pair<Long, Float?>>, Long>> = emptyMap(),
        /** Position ou télémétrie demandée à un nœud : (nœud, « position »/« telemetrie ») → heure. */
        val demandes: Map<Pair<Long, String>, Long> = emptyMap(),
        /** Routeurs Store & Forward entendus ou interrogés (28/11/2026). */
        val routeurs: Map<Long, RouteurDiffere> = emptyMap(),
        /** Nœuds administrés à distance (28/11/2026). */
        val distants: Map<Long, AdminDistant> = emptyMap(),
        /** Paquets du test de portée reçus (les 100 derniers). */
        val portee: List<MesurePortee> = emptyList(),
        /** Fiche (identité) demandée à un nœud : nœud → heure. */
        val identitesDemandees: Map<Long, Long> = emptyMap(),
    )

    /** Un paquet du test de portée : qui, quoi (« seq 12 »), signal, heure de réception (ms). */
    data class MesurePortee(val de: Long, val texte: String, val snr: Float?, val rssi: Int?, val recuMs: Long)

    /** Un routeur Store & Forward : dernier signe de vie, période de son battement, fenêtre qu'il
     * accepte, messages annoncés pour la dernière demande et messages rejoués reçus. */
    data class RouteurDiffere(val vuMs: Long, val periode: Int? = null, val fenetreMin: Int? = null, val annonces: Int? = null,
                              val rejoues: Int = 0, val demandeMs: Long? = null, val etat: String? = null)

    /** Un nœud Meshtastic administré à distance : ce qu'il a décrit, et la clé de session à
     * renvoyer avec chaque modification (valable 300 s après la lecture). */
    data class AdminDistant(
        val reglages: Map<Pair<Conteneur, Int>, ByteArray> = emptyMap(), val proprietaire: Pair<String, String>? = null,
        val cleSession: ByteArray? = null, val cleSessionMs: Long? = null, val demandeMs: Long? = null, val raison: String? = null,
        val reponseMs: Long? = null,
        /** Ses canaux, lus à distance. */
        val canaux: Map<Int, CanalMeshtastic> = emptyMap(),
    )

    /** MeshCore : la télémétrie demandée à un contact, et ce qu'il a répondu. */
    data class TelemetrieContact(val demandeeMs: Long, val mesures: List<OutilsMeshCore.Mesure> = emptyList(), val recueMs: Long? = null)

    /** Une trace MeshCore demandée : où elle en est, et ce qu'elle a rapporté. `jusquALaCible` :
     * faux pour un compagnon (il ne relaie pas) — la trace s'arrête alors à son dernier relais. */
    data class TraceMeshCore(
        val etat: EtatTrace, val demandeeMs: Long, val jusquALaCible: Boolean,
        val delaiEstimeMs: Long? = null, val resultat: AdminMeshCore.Trace? = null, val raison: String? = null,
    )

    enum class EtatTrace { DEMANDEE, PARTIE, REVENUE, ECHEC }

    /** Une session d'administration d'un répéteur MeshCore : connexion, dernier statut, console. */
    data class SessionRepeteur(
        val etat: EtatSession, val depuisMs: Long, val admin: Boolean = false, val role: Int? = null,
        val statut: AdminMeshCore.StatutRepeteur? = null, val statutDemandeMs: Long? = null,
        val console: List<LigneConsole> = emptyList(), val raison: String? = null,
        /** Régions du répéteur (28/11/2026), lues par « region » ; `regionsTronquees` : la
         * réponse a atteint 160 caractères, la fin de l'arbre peut manquer. */
        val regions: List<OutilsMeshCore.RegionRepeteur>? = null, val regionsTronquees: Boolean = false,
        val regionParDefaut: String? = null, val regionAccueil: String? = null,
        /** Une région a été modifiée depuis le dernier « region save » (perdue au redémarrage sinon). */
        val regionsAEnregistrer: Boolean = false,
    )

    enum class EtatSession { CONNEXION, CONNECTEE, REFUSEE, FERMEE }

    /** Une ligne de la console : commande envoyée (`moi`) ou réponse du répéteur. */
    data class LigneConsole(val moi: Boolean, val texte: String, val ms: Long)

    var avance: Avance = Avance(); protected set

    protected fun noter(maj: (Avance) -> Avance) { avance = maj(avance).let { it.copy(version = it.version + 1) } }
}

/**
 * `aes` (28/11/2026) : de quoi déchiffrer un bloc AES-128 (fourni par la plate-forme), pour
 * reconnaître dans le journal radio les copies de mes messages de canal relayées par les
 * répéteurs. Sans lui, ces copies ne sont pas comptées.
 */
class PiloteMeshCore(private val aes: AesEcb? = null, private val horloge: () -> Long = { 0L }) : PiloteRadio(Protocole.MESHCORE) {
    /** Messages directs envoyés, dans l'ordre, en attente de leur `MSG_SENT` : (id local, heure). */
    private val directsEnAttente = ArrayDeque<Pair<Long, Long>>()
    /** Code d'accusé attendu → id local du message direct. Chaque essai a son code : un accusé
     * tardif d'un essai précédent compte encore. */
    private val accusesAttendus = LinkedHashMap<Long, Long>()

    /**
     * Un message direct qui attend son accusé (28/11/2026). Comme l'application officielle (FAQ
     * MeshCore § 5.3) : sans accusé dans le délai que la radio estime, il repart ; au dernier essai,
     * le chemin connu est oublié et il part en inondation. Le firmware ne réessaie pas de lui-même.
     */
    private data class EnvoiDirect(val id: Long, val pubkeyHex: String, val texte: String, val secondes: Long,
                                   val tentative: Int, val envoyeMs: Long, val echeanceMs: Long? = null, val inondation: Boolean = false)
    private val envoisDirects = LinkedHashMap<Long, EnvoiDirect>()

    /** Un message direct : la trame, et l'id local qu'on retrouvera dans l'accusé de réception. */
    fun envoyerDirect(pubkeyHex: String, texte: String, secondesUnix: Long, idLocal: Long): ByteArray {
        directsEnAttente.addLast(idLocal to horloge())
        envoisDirects[idLocal] = EnvoiDirect(idLocal, pubkeyHex, texte, secondesUnix, 0, horloge())
        while (envoisDirects.size > 32) envoisDirects.remove(envoisDirects.keys.first())
        return MeshCore.envoyerMessage(pubkeyHex, texte, secondesUnix)
    }

    // --- Liaison figée (30/11/2026) ---------------------------------------------------------
    // « Reconnecté, mais les messages restaient sur le T-Deck » : le firmware n'a que quatre places
    // par sens (SerialBLEInterface, FRAME_QUEUE_SIZE) et jette en silence ce qui déborde, réponse
    // ou signal « message en attente » (0x83). Une demande de canal perdue figeait la lecture des
    // canaux, un signal perdu laissait les messages dans la radio. On relance donc la demande
    // restée sans réponse, on vide la file de la radio toutes les 30 s, et une radio qui ne dit
    // plus rien rend la liaison « muette » : elle est rouverte.

    /** Dernière trame reçue de la radio. */
    private var derniereTrameMs = 0L
    /** L'emplacement de canal demandé pendant la lecture d'ouverture, et depuis quand. */
    private var canalDemande: Int? = null
    private var canalDemandeMs = 0L
    private var relancesCanal = 0
    /** La réponse au réglage de l'heure n'est pas encore venue : un refus la concerne. */
    private var heureEnAttente = false
    private var dernierVidageMs = 0L
    private var _muette = false
    override val muette: Boolean get() = _muette

    private fun demanderCanal(index: Int, maintenant: Long = horloge()): ByteArray {
        canalDemande = index; canalDemandeMs = maintenant
        return MeshCore.demanderCanal(index)
    }

    /** La liaison vit-elle ? Relance de la lecture des canaux, vidage régulier, radio muette. */
    private fun veiller(maintenant: Long, ecrire: MutableList<ByteArray>) {
        if (!prete) {
            val index = canalDemande ?: return
            if (maintenant - canalDemandeMs < RELANCE_CANAL_MS) return
            if (++relancesCanal > RELANCES_CANAL) { _muette = true; return }
            ecrire += demanderCanal(index, maintenant)
            return
        }
        if (maintenant - derniereTrameMs > SILENCE_MAX_MS) { _muette = true; return }
        if (maintenant - dernierVidageMs >= PERIODE_VIDAGE_MS) { dernierVidageMs = maintenant; ecrire += suivant() }
    }

    override fun tic(maintenant: Long): Reaction {
        val ecrire = ArrayList<ByteArray>()
        val accuses = ArrayList<Accuse>()
        veiller(maintenant, ecrire)
        for (e in envoisDirects.values.toList()) {
            // Sans `MSG_SENT` (radio muette), on attend quinze secondes avant de conclure.
            if (maintenant < (e.echeanceMs ?: (e.envoyeMs + 15_000))) continue
            val suivante = e.tentative + 1
            if (suivante >= TENTATIVES) {
                envoisDirects.remove(e.id)
                accuses += Accuse(e.id, StatutAccuse.ECHEC, raison = "pas d'accusé de réception après $TENTATIVES essais")
                continue
            }
            if (suivante == TENTATIVES - 1 && !e.inondation) ecrire += AdminMeshCore.reinitialiserChemin(e.pubkeyHex)
            ecrire += MeshCore.envoyerMessage(e.pubkeyHex, e.texte, e.secondes, tentative = suivante)
            directsEnAttente.addLast(e.id to maintenant)
            envoisDirects[e.id] = e.copy(tentative = suivante, envoyeMs = maintenant, echeanceMs = null)
            accuses += Accuse(e.id, StatutAccuse.ESSAI, tentative = suivante + 1, tentatives = TENTATIVES)
        }
        while (envoisCanal.isNotEmpty() && maintenant - envoisCanal.first().ms > 120_000) envoisCanal.removeFirst()
        return if (ecrire.isEmpty() && accuses.isEmpty()) Reaction() else Reaction(ecrire, accuses = accuses)
    }

    // --- Copies relayées de mes messages de canal (28/11/2026) --------------------------------
    // Le firmware journalise (0x88) chaque trame reçue avant d'écarter les doublons
    // (Dispatcher::checkRecv) : les copies de mon message, relayées par les répéteurs, y passent.
    // On les reconnaît en déchiffrant la trame avec le secret du canal : même heure d'émission,
    // même texte. Toutes les copies portent ensuite la même charge (signature).

    private class EnvoiCanal(val id: Long, val index: Int, val texte: String, val secondes: Long, val ms: Long) {
        var signature: String? = null
    }
    private val envoisCanal = ArrayDeque<EnvoiCanal>()

    /** Comme `envoyerSurCanal`, en retenant le message pour reconnaître ses copies relayées. */
    fun envoyerSurCanalSuivi(index: Int, texte: String, secondesUnix: Long, idLocal: Long): List<ByteArray> {
        val m = morceaux(texte)
        m.firstOrNull()?.let { envoisCanal.addLast(EnvoiCanal(idLocal, index, it, secondesUnix, horloge())) }
        while (envoisCanal.size > 16) envoisCanal.removeFirst()
        return avecRegionDuCanal(index, m.map { MeshCore.envoyerSurCanal(index, it, secondesUnix) })
    }

    private fun echo(t: MeshCore.TrameEntendue): Pair<Long, CheminEntendu>? {
        if (!t.inondation || t.typeCharge != MeshCore.CHARGE_GRP_TXT || t.relais.isEmpty() || envoisCanal.isEmpty()) return null
        val sig = t.signature
        val chemin = CheminEntendu(t.relais, t.snr, t.rssi)
        envoisCanal.firstOrNull { it.signature == sig }?.let { return it.id to chemin }
        val a = aes ?: return null
        for (e in envoisCanal) {
            if (e.signature != null) continue
            val secret = avance.canauxMeshCore[e.index]?.secret?.takeIf { it.size == 16 } ?: continue
            val (secondes, texte) = OutilsMeshCore.dechiffrerCanal(t.charge, secret, a) ?: continue
            if (secondes != e.secondes || !texte.endsWith(": " + e.texte)) continue
            e.signature = sig
            // Cette charge est la mienne : elle ne sera pas prise pour celle d'un message reçu.
            signaturesAttribuees[sig] = horloge()
            while (signaturesAttribuees.size > 64) signaturesAttribuees.remove(signaturesAttribuees.keys.first())
            return e.id to chemin
        }
        return null
    }

    // --- Télémétrie, découverte de chemin, statistiques, favoris (28/11/2026) -----------------

    /** La télémétrie d'un contact (réponse : `avance.telemetries[clé]`). */
    fun demanderTelemetrie(pubkeyHex: String): ByteArray {
        marquer(pubkeyHex, GENRE_TELEMETRIE)
        noter { it.copy(telemetries = it.telemetries + (pubkeyHex to (it.telemetries[pubkeyHex]?.copy(demandeeMs = horloge()) ?: TelemetrieContact(horloge())))) }
        return OutilsMeshCore.demanderTelemetrie(pubkeyHex)
    }

    /** Découvre le chemin aller et retour vers un contact (réponse : `avance.cheminsDecouverts[clé]`). */
    fun decouvrirChemin(pubkeyHex: String): ByteArray {
        marquer(pubkeyHex, GENRE_DECOUVERTE)
        noter { it.copy(decouvertesDemandees = it.decouvertesDemandees + (pubkeyHex to horloge())) }
        return OutilsMeshCore.decouvrirChemin(pubkeyHex)
    }

    fun demanderStats(): List<ByteArray> = (0..2).map { OutilsMeshCore.demanderStats(it) }

    /** La télémétrie de MA radio (réponse : `avance.telemetries[ma clé]`). */
    fun demanderMaTelemetrie(): ByteArray? {
        val moi = avance.moi?.pubkeyHex ?: return null
        noter { it.copy(telemetries = it.telemetries + (moi to (it.telemetries[moi]?.copy(demandeeMs = horloge()) ?: TelemetrieContact(horloge())))) }
        return OutilsMeshCore.demanderMaTelemetrie()
    }

    // --- Fonctions avancées (28/11/2026) --------------------------------------------------------

    private var texteASigner: String? = null

    /** Signe un texte avec la clé de la radio (réponse : `avance.signature`). */
    fun signer(texte: String): List<ByteArray> {
        texteASigner = texte
        noter { it.copy(signature = null) }
        return OutilsMeshCore.signer(texte.encodeToByteArray())
    }

    /**
     * Signe des octets bruts avec la clé de la radio (22/12/2026 : le nonce d'une preuve de
     * détention). La radio rend une signature Ed25519 de ces octets, vérifiable avec sa clé
     * publique ; rien ne part sur l'air. `etiquette` : ce qui permettra de reconnaître la réponse
     * dans `avance.signature`.
     */
    fun signerOctets(donnees: ByteArray, etiquette: String): List<ByteArray> {
        texteASigner = etiquette
        noter { it.copy(signature = null) }
        return OutilsMeshCore.signer(donnees)
    }

    fun exporterClePrivee(): ByteArray = OutilsMeshCore.exporterClePrivee()

    /** Efface de la mémoire la clé privée affichée. */
    fun oublierClePrivee() { avance.clePrivee?.fill(0); noter { it.copy(clePrivee = null) } }

    fun importerClePrivee(cle: ByteArray): List<ByteArray> =
        listOf(OutilsMeshCore.importerClePrivee(cle), MeshCore.appStart(), AdminMeshCore.demanderContacts())

    /** Une commande pour la ligne de commande de ma radio (réponse dans `avance.consoleLocale`). */
    fun commandeLocale(texte: String): ByteArray {
        noter { it.copy(consoleLocale = (it.consoleLocale + LigneConsole(true, texte.trim(), horloge())).takeLast(100)) }
        return OutilsMeshCore.commandeLocale(texte)
    }

    fun ecrireRegion(nom: String?): List<ByteArray> = listOf(OutilsMeshCore.ecrireRegion(nom), OutilsMeshCore.demanderRegion())

    /** Région de mes envois pour cette session seulement (voir `OutilsMeshCore.porteeSession`). */
    fun porteeSession(region: String?): ByteArray {
        // « Sans région » n'est plus proposé : rien ne doit partir sans région (01/12/2026).
        val r = region?.trim()?.removePrefix("#")?.takeIf { it.isNotEmpty() && it != "*" }
        noter { it.copy(porteeSession = r) }
        return OutilsMeshCore.porteeSession(r)
    }

    fun ecrireModeEmpreinte(mode: Int): List<ByteArray> = listOf(OutilsMeshCore.ecrireModeEmpreinte(mode), OutilsMeshCore.demanderInfos())

    /** Favori : la radio ne l'écrase jamais quand le carnet est plein. */
    fun favori(c: AdminMeshCore.Contact, oui: Boolean): List<ByteArray> = listOf(
        OutilsMeshCore.ecrireContact(c, if (oui) c.drapeaux or OutilsMeshCore.FAVORI else c.drapeaux and OutilsMeshCore.FAVORI.inv()),
        OutilsMeshCore.contactParCle(c.pubkeyHex))

    /** Tension de la batterie de la radio (réponse : `batterieMv`). */
    fun demanderBatterie() = MeshCore.commandeSimple(MeshCore.Cmd.GET_BATT_AND_STORAGE)

    /** Repères dans la file des envois en attente de `RESP_CODE_SENT` : ces commandes y répondent
     * comme un message direct, mais n'attendent pas d'accusé. (marque, clé du contact). */
    private val marques = LinkedHashMap<Long, String>()
    private val genres = LinkedHashMap<Long, String>()
    private var prochaineMarque = -1L
    private fun marquer(pubkeyHex: String, genre: String = GENRE_SESSION): Long {
        val m = prochaineMarque--
        if (prochaineMarque < -1_000_000) prochaineMarque = -1
        marques[m] = pubkeyHex
        genres[m] = genre
        while (genres.size > 32) genres.remove(genres.keys.first())
        while (marques.size > 32) marques.remove(marques.keys.first())
        directsEnAttente.addLast(m to horloge())
        return m
    }

    private fun session(pubkeyHex: String, maj: (SessionRepeteur?) -> SessionRepeteur) =
        noter { it.copy(repeteurs = it.repeteurs + (pubkeyHex to maj(it.repeteurs[pubkeyHex]))) }

    // --- Trajet des messages reçus (27/11/2026) ---------------------------------------------
    // La radio rapporte chaque trame entendue (0x88) avec son chemin, puis livre le message
    // déchiffré avec la seule longueur du chemin. On rapproche les deux : même type, même
    // `path_len`, la plus récente pas encore attribuée (et, pour un message direct, la même
    // empreinte d'expéditeur) ; ses copies relayées portent la même charge.
    private val entendues = ArrayDeque<MeshCore.TrameEntendue>()
    private val signaturesAttribuees = LinkedHashMap<String, Long>()

    // --- Canaux écoutés sans emplacement (03/12/2026) ------------------------------------------
    // #ac-crises et le canal de la crise rejointe : la radio les entend (journal 0x88) même sans
    // les avoir dans un emplacement ; on les déchiffre ici, comme le pont côté serveur.
    private val ecoutes = LinkedHashMap<String, ByteArray>()
    private val vusEcoute = LinkedHashMap<String, Long>()

    fun ecouter(nom: String, secret: ByteArray) { ecoutes[nom] = secret.copyOf(16) }
    fun oublierEcoute(nom: String) { ecoutes.remove(nom) }
    fun canauxEcoutes(): Set<String> = ecoutes.keys.toSet()

    private fun ecoute(t: MeshCore.TrameEntendue): MessageRadio? {
        if (t.typeCharge != MeshCore.CHARGE_GRP_TXT || ecoutes.isEmpty() || t.charge.isEmpty()) return null
        val a = aes ?: return null
        val sig = t.signature
        if (sig in vusEcoute || sig in signaturesAttribuees) return null
        val hash = t.charge[0].toInt() and 0xff
        for ((nom, secret) in ecoutes) {
            if (OutilsMeshCore.empreinteCanal(secret) != hash) continue
            // Déjà dans un emplacement : le firmware le livrera lui-même.
            if (avance.canauxMeshCore.values.any { it.secret.contentEquals(secret) }) return null
            val (secondes, ligne) = OutilsMeshCore.dechiffrerCanal(t.charge, secret, a) ?: continue
            vusEcoute[sig] = horloge()
            while (vusEcoute.size > 128) vusEcoute.remove(vusEcoute.keys.first())
            return MessageRadio(canal = -1, texte = ligne, reception = Reception(chemins = listOf(CheminEntendu(t.relais, t.snr, t.rssi)), signature = sig),
                                horodatageS = secondes, canalEcoute = nom)
        }
        return null
    }

    /** `[65, 0, paquet]` : un message sur un canal sans emplacement, construit ici (03/12/2026). */
    fun envoyerSurCanalBrut(secret: ByteArray, texte: String, secondesUnix: Long, chiffre: AesEcbChiffre, region: String? = "fr"): ByteArray? {
        val nom = avance.moi?.nom.orEmpty()
        val paquet = OutilsMeshCore.paquetCanal(secret, nom, texte, secondesUnix, chiffre, region) ?: return null
        return OutilsMeshCore.envoyerBrut(paquet)
    }

    private fun entendre(t: MeshCore.TrameEntendue): Reaction {
        echo(t)?.let { return Reaction(echos = listOf(it)) }
        ecoute(t)?.let { return Reaction(messages = listOf(it)) }
        entendues.addLast(t)
        while (entendues.size > 64 || (entendues.isNotEmpty() && t.heureMs - entendues.first().heureMs > 120_000)) entendues.removeFirst()
        val sig = t.signature
        if (t.inondation && sig in signaturesAttribuees) return Reaction(chemins = listOf(sig to CheminEntendu(t.relais, t.snr, t.rssi)))
        return Reaction()
    }

    /** La réception complétée de ses chemins ; inchangée si rien ne correspond (route directe,
     * message arrivé quand l'application n'écoutait pas). */
    internal fun avecChemins(r: Reception?, typeCharge: Int, octetChemin: Int, prefixeSource: String? = null): Reception? {
        if (r == null || octetChemin == 0xff) return r
        val retenue = entendues.lastOrNull { t ->
            t.inondation && t.typeCharge == typeCharge && t.octetChemin == octetChemin && t.signature !in signaturesAttribuees &&
                (prefixeSource == null || t.empreinteSource?.let { prefixeSource.startsWith(it, ignoreCase = true) } == true)
        } ?: return r
        val sig = retenue.signature
        signaturesAttribuees[sig] = horloge()
        while (signaturesAttribuees.size > 64) signaturesAttribuees.remove(signaturesAttribuees.keys.first())
        // La copie retenue d'abord, puis les autres déjà entendues.
        val copies = listOf(retenue) + entendues.filter { it !== retenue && it.inondation && it.signature == sig }
        return r.copy(chemins = copies.map { CheminEntendu(it.relais, it.snr, it.rssi) }, signature = sig)
    }

    private fun parPrefixe(prefixeHex: String): String? =
        avance.contacts.keys.firstOrNull { it.startsWith(prefixeHex, ignoreCase = true) }

    /** Connexion à un répéteur ou un salon (mot de passe d'administration ou d'invité). Le mot de
     * passe n'est gardé nulle part : il part dans la trame, la radio le chiffre. */
    fun seConnecter(pubkeyHex: String, motDePasse: String): ByteArray {
        marquer(pubkeyHex)
        session(pubkeyHex) { (it ?: SessionRepeteur(EtatSession.CONNEXION, horloge())).copy(etat = EtatSession.CONNEXION, depuisMs = horloge(), raison = null) }
        return AdminMeshCore.connexion(pubkeyHex, motDePasse)
    }

    fun demanderStatutRepeteur(pubkeyHex: String): ByteArray {
        marquer(pubkeyHex)
        session(pubkeyHex) { (it ?: SessionRepeteur(EtatSession.FERMEE, horloge())).copy(statutDemandeMs = horloge()) }
        return AdminMeshCore.demanderStatut(pubkeyHex)
    }

    /** Une commande pour la ligne de commande du répéteur (il faut y être connecté en administrateur). */
    fun commandeRepeteur(pubkeyHex: String, texte: String, secondesUnix: Long): ByteArray {
        marquer(pubkeyHex)
        // Une région modifiée reste à enregistrer jusqu'au prochain « region save ».
        val mots = texte.trim().split(' ')
        val modifie = mots.size >= 3 && mots[0] == "region" && mots[1] in setOf("put", "remove", "allowf", "denyf", "home")
        val enregistre = mots.size >= 2 && mots[0] == "region" && mots[1] == "save"
        session(pubkeyHex) { s -> (s ?: SessionRepeteur(EtatSession.FERMEE, horloge())).let { it.copy(console = (it.console + LigneConsole(true, texte, horloge())).takeLast(100),
            regionsAEnregistrer = if (enregistre) false else it.regionsAEnregistrer || modifie) } }
        return MeshCore.envoyerMessage(pubkeyHex, texte, secondesUnix, typeTexte = 1)
    }

    fun seDeconnecter(pubkeyHex: String): ByteArray {
        session(pubkeyHex) { (it ?: SessionRepeteur(EtatSession.FERMEE, horloge())).copy(etat = EtatSession.FERMEE, depuisMs = horloge()) }
        return AdminMeshCore.deconnexion(pubkeyHex)
    }

    /** Trace en cours : (tag, clé du contact). Une seule à la fois, comme dans meshcore-open. */
    private var traceEnCours: Pair<Long, String>? = null

    /**
     * Trace le chemin vers un contact (réponse : `avance.tracesMeshCore[clé]`). Un répéteur ou
     * un salon est tracé jusqu'à lui ; un compagnon, jusqu'à son dernier relais. Null si le chemin
     * n'est pas connu (contact joint en inondation) ou contient un relais inconnu.
     */
    fun tracer(pubkeyHex: String): ByteArray? {
        val cible = avance.contacts[pubkeyHex] ?: return null
        val jusquALaCible = cible.type == 2 || cible.type == 3
        val (chemin, largeur) = AdminMeshCore.cheminDeTrace(cible, avance.contacts.values, jusquALaCible) ?: return null
        val tag = ((horloge() / 1000) and 0xffffffffL).takeIf { it != 0L } ?: 1L
        traceEnCours = tag to pubkeyHex
        noter { it.copy(tracesMeshCore = it.tracesMeshCore + (pubkeyHex to TraceMeshCore(EtatTrace.DEMANDEE, horloge(), jusquALaCible))) }
        return AdminMeshCore.traceroute(tag, chemin, largeur)
    }

    private fun majTrace(maj: (TraceMeshCore) -> TraceMeshCore) {
        val cle = traceEnCours?.second ?: return
        noter { a -> a.tracesMeshCore[cle]?.let { a.copy(tracesMeshCore = a.tracesMeshCore + (cle to maj(it))) } ?: a }
    }

    /** Rien ne part SANS région (01/12/2026) : le Public Channel et les autres envois en inondation
     * prennent la région par défaut de la radio, et `OutilsMeshCore.REGION_DE_SECOURS` (#fr) si
     * elle n'en a pas. Une région précise choisie pour la session est gardée. Une fois par
     * connexion, la radio revient aussi à sa région par défaut : un « sans région » posé avant
     * (par une autre application, ou une ancienne version) resterait sinon jusqu'à son redémarrage. */
    private var regionVerifiee = false

    private fun regionDEnvoi(parDefaut: String): List<ByteArray> {
        val session = avance.porteeSession
        if (session != null && session != "*") return emptyList()
        if (parDefaut.isEmpty()) { regionVerifiee = true; return listOf(porteeSession(OutilsMeshCore.REGION_DE_SECOURS)) }
        if (regionVerifiee && session == null) return emptyList()
        regionVerifiee = true
        return listOf(porteeSession(null))
    }

    override fun ouverture(secondesUnix: Long): List<ByteArray> {
        derniereTrameMs = horloge(); relancesCanal = 0; heureEnAttente = true; regionVerifiee = false
        return listOf(MeshCore.appStart(), MeshCore.reglerHeure(secondesUnix), demanderCanal(0))
    }

    override fun recevoir(trame: ByteArray): Reaction {
        if (trame.isEmpty()) return Reaction()
        derniereTrameMs = horloge()
        return when (trame[0].toInt() and 0xff) {
            MeshCore.Rep.SELF_INFO -> {
                identite = MeshCore.lireSelfInfo(trame)?.nom
                AdminMeshCore.lireMoi(trame)?.let { moi -> noter { it.copy(moi = moi) } }
                Reaction()
            }
            AdminMeshCore.Rep.CONTACT_START -> { noter { it.copy(contacts = emptyMap()) }; Reaction() }
            AdminMeshCore.Rep.CONTACT, AdminMeshCore.Rep.NEW_ADVERT -> {
                val nouveau = (trame[0].toInt() and 0xff) == AdminMeshCore.Rep.NEW_ADVERT
                AdminMeshCore.lireContact(trame)?.let { c ->
                    // Un nouveau contact a trouvé sa place : le carnet n'est plus plein.
                    noter { it.copy(contacts = it.contacts + (c.pubkeyHex to c), carnetPlein = it.carnetPlein && !nouveau) }
                }
                Reaction()
            }
            // Un contact connu s'annonce de nouveau, ou son chemin change : on relit sa fiche (28/11/2026).
            OutilsMeshCore.Rep.ADVERT, OutilsMeshCore.Rep.PATH_UPDATED ->
                OutilsMeshCore.lireCle(trame)?.takeIf { prete }?.let { Reaction(listOf(OutilsMeshCore.contactParCle(it))) } ?: Reaction()
            OutilsMeshCore.Rep.CONTACT_DELETED -> {
                val cle = OutilsMeshCore.lireCle(trame) ?: return Reaction()
                val nom = avance.contacts[cle]?.nom?.ifBlank { null } ?: cle.take(8)
                noter { it.copy(contacts = it.contacts - cle,
                    avertissement = "Carnet de contacts plein : « $nom » a été remplacé par un nouveau contact." to horloge()) }
                Reaction()
            }
            OutilsMeshCore.Rep.CONTACTS_FULL -> {
                noter { it.copy(carnetPlein = true, avertissement = ("Carnet de contacts plein : les nouveaux nœuds ne sont plus ajoutés. " +
                    "Retirez des contacts, ou autorisez le remplacement du plus ancien (Réglages).") to horloge()) }
                Reaction()
            }
            OutilsMeshCore.Rep.TELEMETRY_RESPONSE -> {
                val (prefixe, mesures) = OutilsMeshCore.lireTelemetrie(trame) ?: return Reaction()
                // Ma propre télémétrie revient avec le début de MA clé (28/11/2026).
                val cle = avance.moi?.pubkeyHex?.takeIf { it.startsWith(prefixe, ignoreCase = true) } ?: parPrefixe(prefixe) ?: return Reaction()
                noter { it.copy(telemetries = it.telemetries + (cle to TelemetrieContact(it.telemetries[cle]?.demandeeMs ?: horloge(), mesures, horloge()))) }
                Reaction()
            }
            OutilsMeshCore.Rep.PATH_DISCOVERY_RESPONSE -> {
                val (prefixe, chemin) = OutilsMeshCore.lireCheminDecouvert(trame, horloge()) ?: return Reaction()
                val cle = parPrefixe(prefixe) ?: return Reaction()
                noter { it.copy(cheminsDecouverts = it.cheminsDecouverts + (cle to chemin), decouvertesDemandees = it.decouvertesDemandees - cle) }
                Reaction()
            }
            OutilsMeshCore.Rep.STATS -> {
                OutilsMeshCore.lireStats(trame, avance.statsMeshCore, horloge())?.let { st -> noter { it.copy(statsMeshCore = st) } }
                Reaction()
            }
            OutilsMeshCore.RepAvancee.DEVICE_INFO -> { OutilsMeshCore.lireInfos(trame)?.let { i -> noter { it.copy(infosMeshCore = i) } }; Reaction() }
            OutilsMeshCore.RepAvancee.DEFAULT_FLOOD_SCOPE -> {
                val r = OutilsMeshCore.lireRegion(trame) ?: return Reaction()
                noter { it.copy(region = r) }
                Reaction(regionDEnvoi(r))
            }
            OutilsMeshCore.RepAvancee.SIGN_START -> Reaction()
            OutilsMeshCore.RepAvancee.SIGNATURE -> {
                OutilsMeshCore.lireSignature(trame)?.let { sig -> noter { it.copy(signature = (texteASigner ?: "") to sig) } }
                texteASigner = null
                Reaction()
            }
            OutilsMeshCore.RepAvancee.PRIVATE_KEY -> { OutilsMeshCore.lireClePrivee(trame)?.let { k -> noter { it.copy(clePrivee = k) } }; Reaction() }
            OutilsMeshCore.RepAvancee.DISABLED -> {
                noter { it.copy(derniereReponse = "Fonction désactivée dans le firmware de cette radio",
                    avertissement = "Cette radio refuse : la fonction est désactivée dans son firmware (export ou import de clé privée)." to horloge()) }
                Reaction()
            }
            OutilsMeshCore.RepAvancee.CLI_REPLY -> {
                OutilsMeshCore.lireReponseLocale(trame)?.let { r ->
                    noter { it.copy(consoleLocale = (it.consoleLocale + LigneConsole(false, r.ifBlank { "(pas de réponse)" }, horloge())).takeLast(100)) }
                }
                Reaction()
            }
            OutilsMeshCore.Rep.AUTOADD_CONFIG -> {
                OutilsMeshCore.lireAjoutAuto(trame)?.let { a -> noter { it.copy(ajoutAuto = a) } }
                Reaction()
            }
            AdminMeshCore.Rep.CONTACT_URI -> { AdminMeshCore.lireCarte(trame)?.let { c -> noter { it.copy(carte = c) } }; Reaction() }
            MeshCore.Rep.OK -> { if (!prete) heureEnAttente = false; if (prete) noter { it.copy(derniereReponse = "OK") }; Reaction() }
            MeshCore.Rep.CHANNEL_INFO -> {
                val canal = MeshCore.lireCanal(trame) ?: return Reaction()
                AdminMeshCore.lireCanalComplet(trame)?.let { c ->
                    noter { it.copy(canauxMeshCore = if (c.nom.isBlank()) it.canauxMeshCore - c.index else it.canauxMeshCore + (c.index to c)) }
                }
                if (canal.nom.isNotBlank()) canauxConnus[canal.index] = canal.nom else canauxConnus.remove(canal.index)
                // Après l'ouverture, une relecture isolée d'un emplacement ne relance pas le balayage.
                if (prete) return Reaction()
                // La réponse à l'heure vient avant celle d'un canal : perdue, elle ne viendra plus.
                heureEnAttente = false
                // Une réponse en double (demande relancée alors que la première n'était que lente)
                // ne relance pas le balayage une seconde fois.
                if (canalDemande != null && canal.index != canalDemande) return Reaction()
                relancesCanal = 0
                // On lit les emplacements un par un : un emplacement vide n'arrête rien, les
                // canaux ne sont pas forcément rangés à la suite.
                if (canal.index + 1 < MeshCore.EMPLACEMENTS) Reaction(listOf(demanderCanal(canal.index + 1)))
                else finDeLecture()
            }
            // Pendant l'ouverture, un refus juste après le réglage de l'heure le concerne : la
            // radio refuse de reculer son horloge (MyMesh, CMD_SET_DEVICE_TIME), ce qui arrive dès
            // qu'elle avance d'une seconde sur le téléphone (heure GPS du T-Deck). Ce refus
            // terminait la lecture des canaux avant le premier : connectée, mais sourde aux canaux
            // d'équipe (30/11/2026). Sinon, la radio refuse l'emplacement suivant : elle en a moins.
            MeshCore.Rep.ERROR -> if (!prete && heureEnAttente) { heureEnAttente = false; Reaction() }
            else if (!prete) finDeLecture() else {
                noter { it.copy(derniereReponse = "Refusée par la radio") }
                // Un refus juste après une demande de trace la concerne (chemin trop long, file pleine).
                val cle = traceEnCours?.second
                val t = cle?.let { avance.tracesMeshCore[it] }
                if (t != null && t.etat == EtatTrace.DEMANDEE && horloge() - t.demandeeMs < 5_000) {
                    majTrace { it.copy(etat = EtatTrace.ECHEC, raison = "refusée par la radio") }
                    traceEnCours = null
                    return Reaction()
                }
                // Un refus juste après un message direct le concerne (contact inconnu, file pleine).
                val envoi = directsEnAttente.firstOrNull()?.takeIf { horloge() - it.second < 5_000 }
                if (envoi != null && envoi.first < 0 && genres[envoi.first].let { it != null && it != GENRE_SESSION }) {
                    directsEnAttente.removeFirst()
                    val cle = marques.remove(envoi.first)
                    when (genres.remove(envoi.first)) {
                        GENRE_TELEMETRIE -> if (cle != null) noter { it.copy(telemetries = it.telemetries - cle) }
                        GENRE_DECOUVERTE -> if (cle != null) noter { it.copy(decouvertesDemandees = it.decouvertesDemandees - cle) }
                    }
                    Reaction()
                }
                else if (envoi != null && envoi.first < 0) {
                    directsEnAttente.removeFirst()
                    genres.remove(envoi.first)
                    marques.remove(envoi.first)?.let { cle ->
                        session(cle) { s -> (s ?: SessionRepeteur(EtatSession.FERMEE, horloge())).let {
                            if (it.etat == EtatSession.CONNEXION) it.copy(etat = EtatSession.REFUSEE, raison = "refusée par la radio (contact inconnu ou file pleine)")
                            else it.copy(statutDemandeMs = null, raison = "commande refusée par la radio") } }
                    }
                    Reaction()
                }
                else if (envoi != null) {
                    directsEnAttente.removeFirst()
                    envoisDirects.remove(envoi.first)
                    Reaction(accuses = listOf(Accuse(envoi.first, StatutAccuse.ECHEC, raison = "refusé par la radio")))
                }
                else Reaction()
            }
            MeshCore.Rep.MESSAGES_WAITING -> Reaction(listOf(suivant()))
            MeshCore.Rep.LOG_RX_DATA -> MeshCore.lireJournal(trame, horloge())?.let { entendre(it) } ?: Reaction()
            MeshCore.Rep.CHANNEL_MSG_RECV, MeshCore.Rep.CHANNEL_MSG_RECV_V3 -> {
                val m = MeshCore.lireMessageCanal(trame)
                Reaction(listOf(suivant()), listOfNotNull(m?.let { MessageRadio(it.canal, it.texte,
                    reception = avecChemins(it.reception, MeshCore.CHARGE_GRP_TXT, it.octetChemin), horodatageS = it.horodatageS) }))
            }
            // Un message direct : il entre dans la messagerie radio, et on continue de vider.
            MeshCore.Rep.CONTACT_MSG_RECV, MeshCore.Rep.CONTACT_MSG_RECV_V3 -> {
                val m = MeshCore.lireMessageRecu(trame)
                // Réponse de la ligne de commande d'un répéteur : dans sa console, pas dans la messagerie.
                if (m != null && m.typeTexte == 1) {
                    val cle = parPrefixe(m.prefixeExpediteurHex)
                    if (cle != null) session(cle) { s -> (s ?: SessionRepeteur(EtatSession.CONNECTEE, horloge())).let {
                        // Les réponses sur les régions se lisent aussi en clair (28/11/2026).
                        val arbre = OutilsMeshCore.lireArbreRegions(m.texte)
                        it.copy(console = (it.console + LigneConsole(false, m.texte, horloge())).takeLast(100),
                            regions = arbre ?: it.regions, regionsTronquees = if (arbre != null) m.texte.length >= 150 else it.regionsTronquees,
                            regionParDefaut = OutilsMeshCore.lireRegionParDefaut(m.texte) ?: it.regionParDefaut,
                            regionAccueil = OutilsMeshCore.lireRegionAccueil(m.texte) ?: arbre?.firstOrNull { r -> r.accueil }?.nom ?: it.regionAccueil)
                    } }
                    return Reaction(listOf(suivant()))
                }
                Reaction(listOf(suivant()), directs = listOfNotNull(m?.let { MessageDirect(it.prefixeExpediteurHex, it.texte,
                    avecChemins(it.reception, MeshCore.CHARGE_TXT_MSG, it.octetChemin, it.prefixeExpediteurHex), horodatageS = it.horodatageS,
                    auteurSalon = it.prefixeAuteur) }))
            }
            // Message direct parti : la radio donne le code d'accusé attendu (26/11/2026).
            MeshCore.Rep.MSG_SENT -> {
                // La même réponse sert à la trace : on la reconnaît à son tag.
                traceEnCours?.let { (tag, _) ->
                    if (trame.size >= 10 && trame.u32(2) == tag) {
                        majTrace { it.copy(etat = EtatTrace.PARTIE, delaiEstimeMs = trame.u32(6)) }
                        return Reaction()
                    }
                }
                val envoi = directsEnAttente.removeFirstOrNull() ?: return Reaction()
                // Connexion, statut, commande : partis, rien d'autre à attendre ici.
                if (envoi.first < 0) { marques.remove(envoi.first); genres.remove(envoi.first); return Reaction() }
                MeshCore.lireEnvoi(trame)?.let { e ->
                    if (e.codeAccuse != 0L) accusesAttendus[e.codeAccuse] = envoi.first
                    envoisDirects[envoi.first]?.let { d ->
                        envoisDirects[envoi.first] = d.copy(echeanceMs = horloge() + maxOf(e.delaiEstimeMs, 3_000) + 2_000, inondation = e.inondation)
                    }
                }
                if (accusesAttendus.size > 64) accusesAttendus.remove(accusesAttendus.keys.first())
                Reaction()
            }
            // Le destinataire a accusé réception, avec l'aller-retour.
            MeshCore.Rep.SEND_CONFIRMED -> {
                val (code, delai) = MeshCore.lireConfirmation(trame) ?: return Reaction()
                val id = accusesAttendus.remove(code) ?: return Reaction()
                envoisDirects.remove(id)
                accusesAttendus.entries.removeAll { it.value == id }
                Reaction(accuses = listOf(Accuse(id, StatutAccuse.RECU, delai)))
            }
            AdminMeshCore.Rep.LOGIN_SUCCESS, AdminMeshCore.Rep.LOGIN_FAIL -> {
                val c = AdminMeshCore.lireConnexion(trame) ?: return Reaction()
                val cle = parPrefixe(c.prefixeHex) ?: return Reaction()
                session(cle) { s -> (s ?: SessionRepeteur(EtatSession.CONNEXION, horloge())).copy(
                    etat = if (c.reussie) EtatSession.CONNECTEE else EtatSession.REFUSEE, depuisMs = horloge(),
                    admin = c.admin, role = c.role, raison = if (c.reussie) null else "mot de passe refusé") }
                Reaction()
            }
            AdminMeshCore.Rep.STATUS_RESPONSE -> {
                val st = AdminMeshCore.lireStatut(trame) ?: return Reaction()
                val cle = parPrefixe(st.prefixeHex) ?: return Reaction()
                session(cle) { s -> (s ?: SessionRepeteur(EtatSession.FERMEE, horloge())).copy(statut = st, statutDemandeMs = null, raison = null) }
                Reaction()
            }
            AdminMeshCore.Rep.TRACE_DATA -> {
                val r = AdminMeshCore.lireTrace(trame) ?: return Reaction()
                if (traceEnCours?.first == r.tag) {
                    majTrace { it.copy(etat = EtatTrace.REVENUE, resultat = r) }
                    traceEnCours = null
                }
                Reaction()
            }
            MeshCore.Rep.BATTERIE -> { MeshCore.lireBatterie(trame)?.let { mv -> noter { it.copy(batterieMv = mv) } }; Reaction() }
            else -> Reaction()
        }
    }

    /** Les canaux sont connus : on vide ce que la radio a reçu pendant qu'on n'écoutait pas. */
    private fun finDeLecture(): Reaction {
        prete = true
        canalDemande = null
        dernierVidageMs = horloge()
        return Reaction(listOf(suivant(), AdminMeshCore.demanderContacts(), demanderBatterie(), OutilsMeshCore.demanderAjoutAuto(),
            OutilsMeshCore.demanderInfos(), OutilsMeshCore.demanderRegion()))
    }

    private fun suivant() = MeshCore.commandeSimple(MeshCore.Cmd.SYNC_NEXT_MESSAGE)

    /** Relit tout ce que l'écran avancé affiche : identité et réglages, canaux, contacts. */
    fun relireTout(): List<ByteArray> =
        listOf(MeshCore.appStart(), AdminMeshCore.demanderContacts(), demanderBatterie(), OutilsMeshCore.demanderAjoutAuto(),
            OutilsMeshCore.demanderInfos(), OutilsMeshCore.demanderRegion()) +
            (0 until MeshCore.EMPLACEMENTS).map { MeshCore.demanderCanal(it) }

    override fun envoyerSurCanal(index: Int, texte: String, secondesUnix: Long): List<ByteArray> =
        avecRegionDuCanal(index, morceaux(texte).map { MeshCore.envoyerSurCanal(index, it, secondesUnix) })

    /** Région par canal (01/12/2026), réglée dans l'application : nom du canal (à la casse et au
     * « # » près) → région, sans « # ». Le firmware n'en connaît qu'une pour tous les envois (« TODO:
     * have per-channel send_scope », companion v1.16 à v1.18) : on pose donc la région du canal
     * juste avant ses messages, puis on remet la région habituelle. Un canal absent d'ici prend la
     * région par défaut de la radio (ou celle de la session). */
    var regionsCanaux: Map<String, String> = emptyMap()

    fun regionDuCanal(index: Int): String? {
        val nom = canaux.firstOrNull { it.index == index }?.nom ?: avance.canauxMeshCore[index]?.nom ?: return null
        return regionsCanaux[cleCanal(nom)]
    }

    /** La région de mes envois hors canal réglé : celle de la session, sinon la région par défaut
     * (null), sinon `REGION_DE_SECOURS` si la radio n'en a pas. */
    private fun regionHabituelle(): String? =
        avance.porteeSession ?: if (avance.region == "") OutilsMeshCore.REGION_DE_SECOURS else null

    private fun avecRegionDuCanal(index: Int, trames: List<ByteArray>): List<ByteArray> {
        val r = regionDuCanal(index) ?: return trames
        val habituelle = regionHabituelle()
        if (r == habituelle || (habituelle == null && r == avance.region)) return trames
        return listOf(OutilsMeshCore.porteeSession(r)) + trames + listOf(OutilsMeshCore.porteeSession(habituelle))
    }

    /** Les morceaux d'un texte de canal : 7 octets d'en-tête, et de la marge pour le nom que la radio ajoute. */
    fun morceaux(texte: String): List<String> = Meshtastic.decouper(texte, MeshCore.TRAME_MAX - 7 - 40)

    companion object {
        /** Un essai puis trois nouveaux essais, le dernier en inondation (FAQ MeshCore § 5.3). */
        const val TENTATIVES = 4
        /** Une demande de canal sans réponse repart au bout de 4 s, cinq fois au plus. */
        const val RELANCE_CANAL_MS = 4_000L
        const val RELANCES_CANAL = 5
        /** La file de la radio est vidée toutes les 30 s, même sans signal « message en attente ». */
        const val PERIODE_VIDAGE_MS = 30_000L
        /** Deux vidages et demi sans aucune réponse : la radio n'écoute plus. */
        const val SILENCE_MAX_MS = 75_000L
        private const val GENRE_SESSION = "session"
        private const val GENRE_TELEMETRIE = "telemetrie"
        private const val GENRE_DECOUVERTE = "decouverte"
    }
}

class PiloteMeshtastic(private val horloge: () -> Long = { 0L }, private val identifiant: () -> Long) : PiloteRadio(Protocole.MESHTASTIC) {
    private var nonce = Meshtastic.PREMIER_NONCE_BATTEMENT
    /** Paquets de messages directs envoyés avec accusé : id → destinataire (26/11/2026). */
    private val directsEnvoyes = LinkedHashMap<Long, Long>()
    /** Paquets de messages de canal envoyés avec accusé (28/11/2026) : la radio dit quand un
     * voisin les a retransmis (accusé implicite), ou qu'aucun ne l'a fait après trois essais. */
    private val canauxEnvoyes = LinkedHashSet<Long>()

    /** Demande sa position à un nœud ; la réponse met sa fiche à jour (`avance.noeuds`). */
    fun demanderPosition(noeud: Long): ByteArray {
        noter { it.copy(demandes = it.demandes + ((noeud to "position") to horloge())) }
        return Meshtastic.demanderPosition(noeud, identifiant(), horloge() / 1000, avance.noeuds[noeud]?.canal ?: 0)
    }

    /** Demande sa télémétrie (batterie, tension, occupation du canal) à un nœud. */
    fun demanderTelemetrie(noeud: Long): ByteArray {
        noter { it.copy(demandes = it.demandes + ((noeud to "telemetrie") to horloge())) }
        return Meshtastic.demanderTelemetrie(noeud, identifiant(), avance.noeuds[noeud]?.canal ?: 0)
    }

    /** Partage un point de repère sur un canal ; il apparaît aussitôt dans `avance.reperes`. */
    fun partagerRepere(nom: String, description: String, latitude: Double, longitude: Double, heures: Int, canal: Int = 0, icone: Long = 0x1F4CD): ByteArray {
        val r = Meshtastic.Repere((1L..0x7fffffffL).random(), latitude, longitude, horloge() / 1000 + heures * 3600L, nom, description,
            icone, de = avance.monNoeud ?: 0, recuMs = horloge())
        noter { it.copy(reperes = it.reperes + (r.id to r)) }
        return Meshtastic.repere(r, identifiant(), canal)
    }

    // --- Messages en différé (Store & Forward) et administration à distance (28/11/2026) -------

    private var routeurInterroge: Long? = null

    /** Demande à un routeur les messages manqués des `minutes` dernières, pour ce canal. */
    fun demanderHistorique(routeur: Long, minutes: Int, canal: Int): ByteArray {
        routeurInterroge = routeur
        noter { a -> a.copy(routeurs = a.routeurs + (routeur to ((a.routeurs[routeur] ?: RouteurDiffere(0)).copy(
            demandeMs = horloge(), annonces = null, rejoues = 0, etat = "demande envoyée")))) }
        return Meshtastic.demanderHistorique(routeur, minutes, canal, identifiant())
    }

    fun demanderStatsRouteur(routeur: Long, canal: Int): ByteArray {
        noter { a -> a.copy(routeurs = a.routeurs + (routeur to ((a.routeurs[routeur] ?: RouteurDiffere(0)).copy(etat = "statistiques demandées")))) }
        return Meshtastic.demanderStatsRouteur(routeur, canal, identifiant())
    }

    /** Demande sa fiche à un nœud ; la nôtre part avec (voir `Meshtastic.demanderIdentite`). */
    fun demanderIdentite(noeud: Long): ByteArray? {
        val moi = avance.monNoeud ?: return null
        val (long, court) = avance.proprietaire ?: ("" to "")
        val cle = avance.reglages[Conteneur.CONFIG to 8]?.let { AdminMeshtastic.clePublique(it) }?.takeIf { it.size == 32 }
        noter { it.copy(identitesDemandees = it.identitesDemandees + (noeud to horloge())) }
        return Meshtastic.demanderIdentite(noeud, "!" + moi.toString(16).padStart(8, '0'), long, court, cle, identifiant(), avance.noeuds[noeud]?.canal ?: 0)
    }

    private val adminDistantIds = LinkedHashMap<Long, Long>()

    /** La clé de session de ce nœud, si elle vaut encore (marge de 20 s sur les 300 s). */
    fun cleSession(noeud: Long): ByteArray? = avance.distants[noeud]?.let { d ->
        d.cleSession?.takeIf { (d.cleSessionMs ?: 0) + 280_000 > horloge() }
    }

    /**
     * Un message d'administration pour un autre nœud. Une modification (`modification`) exige une
     * clé de session valide : null sinon (il faut d'abord relire un réglage du nœud).
     */
    fun adminDistant(noeud: Long, message: ByteArray, modification: Boolean): ByteArray? {
        val cle = if (modification) cleSession(noeud) ?: return null else null
        val id = identifiant()
        adminDistantIds[id] = noeud
        while (adminDistantIds.size > 64) adminDistantIds.remove(adminDistantIds.keys.first())
        noter { a -> a.copy(distants = a.distants + (noeud to (a.distants[noeud] ?: AdminDistant()).copy(demandeMs = horloge(), raison = null))) }
        return AdminMeshtastic.paquetDistant(noeud, message, id, cle)
    }

    /** Ignorer un nœud (ses messages ne sont plus remis) ; la fiche le montre aussitôt. */
    fun ignorer(noeud: Long, oui: Boolean): ByteArray? {
        noter { a -> a.noeuds[noeud]?.let { a.copy(noeuds = a.noeuds + (noeud to it.copy(ignore = oui))) } ?: a }
        return admin(AdminMeshtastic.ignorer(noeud, oui))
    }

    /** Rendre muet un nœud, ou lui rendre la parole (bascule). */
    fun basculerMuet(noeud: Long): ByteArray? {
        noter { a -> a.noeuds[noeud]?.let { a.copy(noeuds = a.noeuds + (noeud to it.copy(muet = !it.muet))) } ?: a }
        return admin(AdminMeshtastic.basculerMuet(noeud))
    }

    /** Met à jour (ou crée) la fiche d'un nœud d'après un paquet reçu en direct. */
    private fun fiche(de: Long, entendu: Meshtastic.Entendu?, maj: (NoeudMeshtastic) -> NoeudMeshtastic) = noter { a ->
        val avant = a.noeuds[de] ?: NoeudMeshtastic(de, "", "")
        val vu = entendu?.let { e -> avant.copy(dernierContact = e.heure ?: avant.dernierContact, snr = e.snr ?: avant.snr,
            sauts = e.sauts ?: avant.sauts, parInternet = e.parInternet, canal = e.canal) } ?: avant
        val n = maj(vu)
        a.copy(noeuds = a.noeuds + (de to n), batteriePourcent = if (de == a.monNoeud) n.batterie ?: a.batteriePourcent else a.batteriePourcent)
    }

    /** Un message direct avec accusé ; `repondA` : id du message auquel on répond (réponse
     * native, affichée comme telle par l'application Meshtastic). Rend (id, trames). */
    fun envoyerDirect(destinataire: Long, texte: String, repondA: Long = 0, reaction: Boolean = false): Pair<Long, List<ByteArray>> {
        val morceaux = Meshtastic.decouper(texte)
        val ids = morceaux.map { identifiant() }
        ids.forEach { directsEnvoyes[it] = destinataire }
        while (directsEnvoyes.size > 64) directsEnvoyes.remove(directsEnvoyes.keys.first())
        // L'accusé suivi est celui du dernier morceau : le message est reçu quand tout l'est.
        return ids.last() to morceaux.mapIndexed { i, m -> Meshtastic.texte(destinataire, m, ids[i], repondA = if (i == 0) repondA else 0, emoji = reaction && i == 0) }
    }

    /** Trace la route vers un nœud (réponse : `avance.trajets[noeud]`). */
    fun traceroute(noeud: Long): ByteArray = Meshtastic.traceroute(noeud, identifiant())

    /** Sur un canal, en réponse à un message (`repondA`) ou en réaction émoji (`reaction`). Rend
     * (id suivi, trames) : un message (pas une réaction) part avec accusé, comme dans les
     * applications officielles, et l'id du dernier morceau en reçoit le sort. */
    fun envoyerSurCanal(index: Int, texte: String, repondA: Long, reaction: Boolean = false): Pair<Long, List<ByteArray>> {
        val morceaux = Meshtastic.decouper(texte)
        val ids = morceaux.map { identifiant() }
        if (!reaction) { canauxEnvoyes.addAll(ids); while (canauxEnvoyes.size > 64) canauxEnvoyes.remove(canauxEnvoyes.first()) }
        return ids.last() to morceaux.mapIndexed { i, m ->
            Meshtastic.texte(Meshtastic.DIFFUSION, m, ids[i], canal = index, accuse = !reaction,
                             repondA = if (i == 0) repondA else 0, emoji = reaction && i == 0)
        }
    }

    override fun ouverture(secondesUnix: Long): List<ByteArray> = listOf(Meshtastic.veutConfig(Meshtastic.NONCE_CONFIG))

    override fun recevoir(trame: ByteArray): Reaction {
        // Réponse d'administration d'un AUTRE nœud (28/11/2026) : elle va dans sa fiche distante.
        AdminMeshtastic.enveloppe(trame)?.let { (de, cle) ->
            val moi = avance.monNoeud
            if (de != 0L && moi != null && de != moi) {
                val lu = AdminMeshtastic.lire(trame)
                noter { a ->
                    val d = a.distants[de] ?: AdminDistant()
                    val maj = when (lu) {
                        is AdminMeshtastic.Lu.Config -> d.copy(reglages = d.reglages + ((lu.conteneur to lu.numero) to lu.contenu))
                        is AdminMeshtastic.Lu.Proprietaire -> d.copy(proprietaire = lu.nomLong to lu.nomCourt)
                        is AdminMeshtastic.Lu.Canal -> d.copy(canaux = d.canaux + (lu.canal.index to lu.canal))
                        else -> d
                    }
                    a.copy(distants = a.distants + (de to maj.copy(
                        cleSession = cle ?: maj.cleSession, cleSessionMs = if (cle != null) horloge() else maj.cleSessionMs,
                        reponseMs = horloge(), raison = null)))
                }
                return Reaction()
            }
        }
        when (val lu = AdminMeshtastic.lire(trame)) {
            is AdminMeshtastic.Lu.Config -> noter { it.copy(reglages = it.reglages + ((lu.conteneur to lu.numero) to lu.contenu)) }
            is AdminMeshtastic.Lu.Canal -> noter { it.copy(canauxMeshtastic = it.canauxMeshtastic + (lu.canal.index to lu.canal)) }
            is AdminMeshtastic.Lu.Noeud -> noter {
                val moi = lu.noeud.numero == it.monNoeud
                it.copy(noeuds = it.noeuds + (lu.noeud.numero to lu.noeud),
                        batteriePourcent = if (moi) lu.noeud.batterie ?: it.batteriePourcent else it.batteriePourcent)
            }
            is AdminMeshtastic.Lu.Proprietaire -> noter { it.copy(proprietaire = lu.nomLong to lu.nomCourt) }
            null -> Unit
        }
        val evenement = runCatching { Meshtastic.lire(trame) }.getOrNull() ?: return Reaction()
        return when (evenement) {
            is Meshtastic.Evenement.MonNoeud -> {
                identite = "!" + evenement.numero.toString(16).padStart(8, '0')
                noter { it.copy(monNoeud = evenement.numero) }
                Reaction()
            }
            is Meshtastic.Evenement.Canal -> {
                // Le canal primaire n'a souvent pas de nom : c'est celui du préréglage radio.
                if (evenement.role != 0) canauxConnus[evenement.index] = evenement.nom.ifBlank { "Primaire" }
                Reaction()
            }
            is Meshtastic.Evenement.ConfigTerminee -> when (evenement.identifiant) {
                // Deux temps, un battement entre les deux, et jamais deux fois la même demande.
                Meshtastic.NONCE_CONFIG -> Reaction(listOf(battement(), Meshtastic.veutConfig(Meshtastic.NONCE_NOEUDS)))
                Meshtastic.NONCE_NOEUDS -> { prete = true; Reaction() }
                else -> Reaction()
            }
            is Meshtastic.Evenement.Texte -> {
                val e = evenement
                val de = "!" + e.de.toString(16).padStart(8, '0')
                val r = Reception(sauts = e.sauts, snr = e.snr, rssi = e.rssi, parInternet = e.parInternet)
                if (e.vers == Meshtastic.DIFFUSION) Reaction(messages = listOf(MessageRadio(e.canal, e.texte, de, r, e.id, e.repondA, e.emoji)))
                // Adressé à mon nœud : un message direct.
                else if (e.vers == avance.monNoeud) Reaction(directs = listOf(MessageDirect(de, e.texte, r, e.id, e.repondA, e.emoji)))
                else Reaction()
            }
            is Meshtastic.Evenement.Trajet -> { noter { it.copy(trajets = it.trajets + (evenement.de to evenement)) }; Reaction() }
            // La liste des nœuds tenue à jour en direct (28/11/2026).
            is Meshtastic.Evenement.Position -> {
                val e = evenement
                fiche(e.de, e.entendu) { n -> if (e.latitude == null || e.longitude == null) n
                    else n.copy(latitude = e.latitude, longitude = e.longitude, altitude = e.altitude ?: n.altitude, positionMs = horloge()) }
                noter { it.copy(demandes = it.demandes - (e.de to "position")) }
                Reaction()
            }
            is Meshtastic.Evenement.Identite -> {
                val e = evenement
                fiche(e.de, e.entendu) { n -> n.copy(nomLong = e.nomLong.ifBlank { n.nomLong }, nomCourt = e.nomCourt.ifBlank { n.nomCourt }) }
                noter { it.copy(identitesDemandees = it.identitesDemandees - e.de) }
                Reaction()
            }
            is Meshtastic.Evenement.Portee -> {
                val e = evenement
                noter { it.copy(portee = (it.portee + MesurePortee(e.de, e.texte.take(40), e.snr, e.rssi, horloge())).takeLast(100)) }
                Reaction()
            }
            is Meshtastic.Evenement.Telemetrie -> {
                val e = evenement
                e.locales?.let { l -> noter { it.copy(statsLocales = l.copy(recuesMs = horloge())) }; return Reaction() }
                fiche(e.de, e.entendu) { n -> n.copy(
                    batterie = e.batterie ?: n.batterie, tension = e.tension ?: n.tension, occupationCanal = e.occupationCanal ?: n.occupationCanal,
                    emissionPourcent = e.emissionPourcent ?: n.emissionPourcent, enMarcheS = e.enMarcheS ?: n.enMarcheS,
                    temperature = e.temperature ?: n.temperature, humidite = e.humidite ?: n.humidite, pression = e.pression ?: n.pression,
                    telemetrieMs = horloge()) }
                noter { it.copy(demandes = it.demandes - (e.de to "telemetrie")) }
                Reaction()
            }
            is Meshtastic.Evenement.RepereRecu -> {
                val r = evenement.repere.copy(recuMs = horloge())
                // Un point expiré (ou effacé par son auteur, qui le renvoie déjà expiré) disparaît.
                val expire = r.expire != 0L && r.expire < horloge() / 1000
                noter { it.copy(reperes = if (expire) it.reperes - r.id else it.reperes + (r.id to r)) }
                Reaction()
            }
            is Meshtastic.Evenement.Voisins -> {
                val e = evenement
                noter { it.copy(voisins = it.voisins + (e.noeud to (e.voisins to horloge()))) }
                Reaction()
            }
            is Meshtastic.Evenement.Notification -> {
                noter { it.copy(avertissement = "La radio signale : ${evenement.message.take(200)}" to horloge()) }
                Reaction()
            }
            is Meshtastic.Evenement.Differe -> {
                val e = evenement
                val de = "!" + e.de.toString(16).padStart(8, '0')
                routeurInterroge?.let { r -> noter { a -> a.routeurs[r]?.let { a.copy(routeurs = a.routeurs + (r to it.copy(rejoues = it.rejoues + 1))) } ?: a } }
                val heure = e.heure ?: 0
                if (e.vers == Meshtastic.DIFFUSION) Reaction(messages = listOf(MessageRadio(e.canal, e.texte, de, Reception(), e.id, e.repondA, e.emoji,
                    differe = true, heureS = heure)))
                else Reaction(directs = listOf(MessageDirect(de, e.texte, Reception(), e.id, e.repondA, e.emoji, differe = true, heureS = heure)))
            }
            is Meshtastic.Evenement.Routeur -> {
                val e = evenement
                noter { a ->
                    val r = a.routeurs[e.de] ?: RouteurDiffere(horloge())
                    val maj = when (e.genre) {
                        2, 4 -> r.copy(periode = e.periode ?: r.periode)
                        6 -> r.copy(annonces = e.messages, fenetreMin = e.fenetreMin ?: r.fenetreMin, etat = "envoie ${e.messages ?: 0} message(s)")
                        7 -> r.copy(fenetreMin = e.fenetreMin ?: r.fenetreMin, etat = "${e.enregistres ?: 0} message(s) gardé(s)")
                        5 -> r.copy(etat = "occupé : réessayer plus tard")
                        else -> r.copy(etat = "erreur du routeur")
                    }
                    a.copy(routeurs = a.routeurs + (e.de to maj.copy(vuMs = horloge())))
                }
                Reaction()
            }
            is Meshtastic.Evenement.FileRadio -> {
                if (evenement.libres == 0 && evenement.taille > 0) {
                    noter { it.copy(avertissement = "File d'envoi de la radio pleine : les messages attendent qu'elle se vide." to horloge()) }
                }
                Reaction()
            }
            // Accusé d'un paquet envoyé avec accusé (message direct) : du destinataire = reçu ;
            // d'un autre nœud sans erreur = relayé dans le réseau ; avec erreur = échec.
            is Meshtastic.Evenement.Accuse -> {
                val e = evenement
                // Un refus d'administration à distance : la raison va dans la fiche du nœud.
                adminDistantIds[e.requete]?.let { noeud ->
                    if (e.erreur != 0) {
                        adminDistantIds.remove(e.requete)
                        noter { a -> a.copy(distants = a.distants + (noeud to (a.distants[noeud] ?: AdminDistant()).copy(raison = Meshtastic.raisonErreur(e.erreur)))) }
                    }
                    return Reaction()
                }
                // Message de canal : un voisin l'a retransmis (accusé implicite, venu de mon nœud),
                // ou personne après trois essais (MAX_RETRANSMIT).
                if (e.requete in canauxEnvoyes) {
                    canauxEnvoyes.remove(e.requete)
                    return Reaction(accuses = listOf(when (e.erreur) {
                        0 -> Accuse(e.requete, StatutAccuse.RELAYE)
                        5 -> Accuse(e.requete, StatutAccuse.ECHEC, raison = "aucun voisin ne l'a retransmis (trois essais)")
                        else -> Accuse(e.requete, StatutAccuse.ECHEC, raison = Meshtastic.raisonErreur(e.erreur))
                    }))
                }
                val destinataire = directsEnvoyes[e.requete] ?: return Reaction()
                val statut = when {
                    e.erreur != 0 -> StatutAccuse.ECHEC
                    e.de == destinataire -> StatutAccuse.RECU
                    else -> StatutAccuse.RELAYE
                }
                if (statut != StatutAccuse.RELAYE) directsEnvoyes.remove(e.requete)
                Reaction(accuses = listOf(Accuse(e.requete, statut, raison = Meshtastic.raisonErreur(e.erreur))))
            }
            else -> Reaction()
        }
    }

    /** Un message d'administration pour la radio connectée, enveloppé pour le nœud local. */
    fun admin(message: ByteArray): ByteArray? = avance.monNoeud?.let { AdminMeshtastic.paquet(it, message, identifiant()) }

    /** Écrire des réglages : encadré par « début / validation d'édition », comme les applications officielles. */
    fun adminGroupe(messages: List<ByteArray>): List<ByteArray> =
        (listOf(AdminMeshtastic.commencerEdition()) + messages + AdminMeshtastic.validerEdition()).mapNotNull(::admin)

    /** Relit toute la configuration (la radio la redécrit, nœuds compris). */
    fun relireTout(): List<ByteArray> = listOf(Meshtastic.veutConfig(Meshtastic.NONCE_CONFIG))

    override fun battement(): ByteArray = Meshtastic.battement(nonce).also { nonce = Meshtastic.nonceSuivant(nonce) }
    override val periodeBattementMs: Long get() = Meshtastic.PERIODE_BATTEMENT_MS

    override fun envoyerSurCanal(index: Int, texte: String, secondesUnix: Long): List<ByteArray> =
        Meshtastic.decouper(texte).map { Meshtastic.texte(Meshtastic.DIFFUSION, it, identifiant(), canal = index, accuse = false) }
}
