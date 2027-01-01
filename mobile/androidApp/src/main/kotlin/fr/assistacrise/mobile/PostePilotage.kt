package fr.assistacrise.mobile

import fr.assistacrise.mobile.donnees.CadenceRelais
import fr.assistacrise.mobile.donnees.CycleRelais
import fr.assistacrise.mobile.donnees.RadioRelayee
import fr.assistacrise.mobile.donnees.Reponse
import fr.assistacrise.mobile.domaine.EtatLien
import fr.assistacrise.mobile.lien.PiloteMeshCore
import fr.assistacrise.mobile.lien.PiloteMeshtastic
import fr.assistacrise.mobile.lien.PiloteRadio
import fr.assistacrise.mobile.lien.Protocole
import fr.assistacrise.mobile.lien.depuisHex
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** L'application est-elle l'APK « Pilotage » (01/12/2026) ? Même code que l'intervenant, autre poste. */
object Poste {
    val pilotage: Boolean get() = BuildConfig.POSTE == "pilotage"
}

/**
 * Le poste de pilotage de l'APK pilotage (01/12/2026), en arrière-plan :
 * - **passerelle** : chaque radio prête est relayée comme par le relais navigateur
 *   (`CycleRelais`), un tour toutes les 10 secondes, espacé tant qu'il échoue (`CadenceRelais`) ;
 * - **dernière situation connue** : copiée toutes les 5 minutes tant que le central répond ;
 * - **hors connexion** : ce que la radio émet ou reçoit s'inscrit dans la main courante locale,
 *   remise au serveur au retour du réseau (file d'attente).
 * Ne tourne que dans l'APK pilotage.
 */
class PostePilotage(private val app: Application) {
    private val portee = CoroutineScope(SupervisorJob() + Dispatchers.Default + Garde.coroutines)
    private val cycles = mutableMapOf<String, Pair<RadioDeLaLiaison, CycleRelais>>()
    private val cadences = mutableMapOf<String, CadenceRelais>()
    private var etaitEnLigne = false
    private val _etats = MutableStateFlow<Map<String, CycleRelais.Etat>>(emptyMap())
    /** L'état de la passerelle, par radio. */
    val etats: StateFlow<Map<String, CycleRelais.Etat>> = _etats
    private val _crises = MutableStateFlow<List<Pair<String, String>>>(emptyList())
    /** Les crises ouvertes, lues la dernière fois que le central a répondu : (id, nom). */
    val crises: StateFlow<List<Pair<String, String>>> = _crises
    private var demarre = false

    private val enLigne get() = app.lien.etat.value == EtatLien.INTERNET

    fun demarrer() {
        if (!Poste.pilotage || demarre) return
        demarre = true
        portee.launch { app.posteHorsLigne.restaurer() }
        portee.launch {
            while (true) {
                runCatching { relayer() }
                delay(CadenceRelais.RYTHME_MS)
            }
        }
        portee.launch {
            // Dès que le réseau est là, puis toutes les 5 minutes : la première copie n'attend pas.
            var derniere = 0L
            while (true) {
                if (enLigne && app.session.compte.value != null && System.currentTimeMillis() - derniere >= 5 * 60_000L) {
                    if (runCatching { copierLaSituation() }.isSuccess) derniere = System.currentTimeMillis()
                }
                delay(30_000L)
            }
        }
    }

    private suspend fun relayer() {
        // #ac-crises et le canal de la crise du poste, écoutés sans emplacement (03/12/2026).
        runCatching { app.crisesPilotage.preparerEcoutes() }
        if (enLigne && !etaitEnLigne) cadences.values.forEach { it.remettreAZero() }
        etaitEnLigne = enLigne
        for (liaison in app.radio.toutes) {
            val p = liaison.piloteCourant?.takeIf { it.prete }
            if (p == null) {
                cadences.remove(liaison.id)
                cycles.remove(liaison.id)?.let { (_, cycle) -> if (enLigne) runCatching { cycle.fermer() } }
                continue
            }
            val (_, cycle) = cycles.getOrPut(liaison.id) {
                val radio = RadioDeLaLiaison(liaison)
                radio to CycleRelais({ m, c, corps -> app.api.appelPilotage(m, c, corps) }, radio)
            }
            val cadence = cadences.getOrPut(liaison.id) { CadenceRelais() }
            // Une radio qui ne s'est pas encore décrite n'a rien demandé au serveur : pas un échec.
            if (enLigne && cycle.pret && cadence.estDu(android.os.SystemClock.elapsedRealtime())) {
                val reussi = runCatching { cycle.tour() }.getOrDefault(false)
                cadence.apres(reussi, android.os.SystemClock.elapsedRealtime())
            } else if (enLigne && !cycle.pret) cycle.tour()
        }
        _etats.value = cycles.mapValues { it.value.second.etat }
    }

    /** Ce que la radio vient de recevoir (appelé par `LiaisonRadio`). */
    fun recu(liaison: LiaisonRadio, p: PiloteRadio, messages: List<fr.assistacrise.mobile.lien.MessageRadio>,
             directs: List<fr.assistacrise.mobile.lien.MessageDirect>) {
        if (!Poste.pilotage) return
        app.crisesPilotage.recu(p, messages)
        val protocole = p.protocole
        val cycle = cycles[liaison.id]?.second
        for (d in directs) {
            if (d.reaction) continue
            val de = when (p) {
                is PiloteMeshtastic -> d.de.removePrefix("!").toLongOrNull(16)?.toString()
                is PiloteMeshCore -> p.avance.contacts.keys.firstOrNull { it.startsWith(d.de, ignoreCase = true) }
                else -> null
            }
            if (de != null) cycle?.directRecu(de, d.texte)
            horsLigne("Reçu par radio de ${nomDe(protocole, d.de)} : ${d.texte}")
        }
        for (m in messages) {
            if (m.reaction || m.differe) continue
            m.canalEcoute?.let { c -> horsLigne("Entendu par radio sur « $c » : ${m.texte}"); continue }
            val canal = p.canaux.firstOrNull { it.index == m.canal }?.nom ?: continue
            if (p is PiloteMeshtastic) m.de?.removePrefix("!")?.toLongOrNull(16)?.let { cycle?.canalMeshtasticRecu(canal, it, m.texte) }
            horsLigne("Reçu par radio sur « $canal »" + (m.de?.let { " de ${nomDe(protocole, it)}" } ?: "") + " : ${m.texte}")
        }
    }

    /** Ce que la tablette vient d'émettre par la radio (appelé par `MessagerieRadio`). */
    fun emis(ou: String, texte: String) {
        if (Poste.pilotage) horsLigne("Émis par radio $ou : $texte")
    }

    private fun nomDe(protocole: Protocole, de: String): String =
        app.messagerieRadio.nomDuContact(MessagerieRadio.cle(protocole, "d:$de")) ?: de

    /** Sans le central, tout ce qui passe par la radio est noté dans la main courante locale. */
    private fun horsLigne(texte: String) {
        if (enLigne) return
        portee.launch { app.posteHorsLigne.ecrire(texte, origine = "radio") }
    }

    /** La dernière situation connue : copiée telle que le serveur la rend. */
    suspend fun copierLaSituation() {
        // Une crise créée ou rejointe hors ligne est d'abord rattachée au serveur (03/12/2026) ;
        // tant qu'elle ne l'est pas, on ne change pas la crise du poste sous les pieds de la cellule.
        // Rejointe par annonce radio : retrouvée par son code, rattachée d'office. Créée sur la
        // tablette : la cellule choisit (écran Crises) entre la créer et la fondre dans une voisine.
        val locale = app.posteHorsLigne.crise.value
        if (locale?.aRattacher == true) {
            if (locale.id.startsWith(fr.assistacrise.mobile.donnees.PosteHorsLigne.PREFIXE_RADIO)) app.crisesPilotage.rattacher()
            if (app.posteHorsLigne.crise.value?.aRattacher == true) return
        }
        val crises = (app.api.appelPilotage("GET", "crises/") as? Reponse.Ok)?.valeur
        val liste = ((crises as? JsonArray) ?: (crises as? JsonObject)?.get("results") as? JsonArray)
            ?.mapNotNull { e ->
                val o = e.jsonObject
                if (o["is_open"]?.jsonPrimitive?.booleanOrNull == false) return@mapNotNull null
                val id = o["id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                id to (o["name"]?.jsonPrimitive?.contentOrNull ?: "Crise")
            } ?: return
        _crises.value = liste
        app.posteHorsLigne.retenir("crises", JsonArray(liste.map { (id, nom) -> buildJsonObject { put("id", id); put("name", nom) } }).toString())
        val choisie = app.posteHorsLigne.crise.value
        val crise = liste.firstOrNull { it.first == choisie?.id } ?: liste.firstOrNull() ?: return
        if (choisie?.id != crise.first || choisie.nom != crise.second) app.posteHorsLigne.choisirCrise(crise.first, crise.second)
        for ((nom, chemin) in listOf(
            "situation" to "pilotage/situation/?crise=${crise.first}",
            "marqueurs" to "marqueurs-terrain/?crise=${crise.first}",
            "terrain" to "messages-terrain/crise/?crise=${crise.first}",
            "centres" to "pilotage/centres/?crise=${crise.first}",
        )) {
            (app.api.appelPilotage("GET", chemin) as? Reponse.Ok)?.let { app.posteHorsLigne.retenir(nom, it.valeur.toString()) }
        }
    }

    suspend fun choisirCrise(id: String, nom: String) {
        app.posteHorsLigne.choisirCrise(id, nom)
        if (enLigne) runCatching { copierLaSituation() }
    }

    /** La radio d'une liaison, vue par le relais. */
    private class RadioDeLaLiaison(private val liaison: LiaisonRadio) : RadioRelayee {
        override val protocole: String = liaison.emplacement.name
        override val transport: String get() = liaison.etat.value.let { if (it.usb) "USB" else if (it.reseau) "WIFI" else "BLE" }

        override fun identite(): JsonObject? {
            val a = liaison.piloteCourant?.avance ?: return null
            return when (liaison.emplacement) {
                Protocole.MESHCORE -> a.moi?.takeIf { it.pubkeyHex.length == 64 }?.let { m ->
                    buildJsonObject { put("pubkey_hex", m.pubkeyHex.lowercase()); put("nom", m.nom) }
                }
                Protocole.MESHTASTIC -> a.monNoeud?.let { n ->
                    buildJsonObject { put("node_num", n); put("nom", a.noeuds[n]?.nomLong ?: "Meshtastic") }
                }
            }
        }

        override fun nomsDesCanaux(): List<String> = liaison.piloteCourant?.canaux?.map { it.nom }.orEmpty()

        override suspend fun envoyerDirect(destinataire: String, texte: String): Boolean {
            val p = liaison.piloteCourant?.takeIf { it.prete } ?: return false
            val trames = when (p) {
                is PiloteMeshCore -> listOf(p.envoyerDirect(destinataire, texte, System.currentTimeMillis() / 1000, (1L..Long.MAX_VALUE).random()))
                is PiloteMeshtastic -> p.envoyerDirect(destinataire.toLongOrNull() ?: return false, texte).second
                else -> return false
            }
            return liaison.envoyerAdmin(trames)
        }

        override suspend fun envoyerSurCanal(nomCanal: String, texte: String): Boolean {
            val p = liaison.piloteCourant?.takeIf { it.prete } ?: return false
            val canal = p.canalNomme(nomCanal) ?: return false
            return liaison.envoyerAdmin(p.envoyerSurCanal(canal.index, texte, System.currentTimeMillis() / 1000))
        }

        // Émission brute (03/12/2026) : le serveur construit le paquet, la radio l'émet sans
        // emplacement (commande 65). L'écho entendu par les passerelles dit s'il est parti.
        override val emissionBrute: Boolean get() = liaison.emplacement == Protocole.MESHCORE

        override suspend fun envoyerBrut(paquetHex: String): Boolean {
            liaison.piloteCourant?.takeIf { it.prete && it is PiloteMeshCore } ?: return false
            return liaison.envoyerAdmin(listOf(OutilsMeshCore.envoyerBrut(paquetHex.depuisHex())))
        }
    }
}
