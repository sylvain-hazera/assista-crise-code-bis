package fr.assistacrise.mobile.donnees

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put

/** La radio telle que la voit le relais du poste de pilotage. */
interface RadioRelayee {
    /** « MESHCORE » ou « MESHTASTIC », comme le serveur. */
    val protocole: String
    /** « BLE », « USB » ou « WIFI » (réseau local, TCP natif compris), comme `TransportRelais`. */
    val transport: String
    /** L'identité lue sur la radio (`pubkey_hex` ou `node_num`, et `nom`), null tant qu'elle ne
     * s'est pas décrite. */
    fun identite(): JsonObject?
    /** Les noms des canaux de la radio, pour les files de canal Meshtastic. */
    fun nomsDesCanaux(): List<String>
    suspend fun envoyerDirect(destinataire: String, texte: String): Boolean
    suspend fun envoyerSurCanal(nomCanal: String, texte: String): Boolean
    /** Émet un paquet de canal MeshCore construit par le serveur (03/12/2026), sans emplacement.
     * Faux par défaut : radio qui ne sait pas faire. */
    suspend fun envoyerBrut(paquetHex: String): Boolean = false
    /** Vrai si `envoyerBrut` émet vraiment : annoncé au serveur à chaque battement. */
    val emissionBrute: Boolean get() = false
    /** (trames reçues, trames émises) depuis l'ouverture, pour le battement. */
    fun compteurs(): Pair<Int, Int> = 0 to 0
}

/**
 * Le relais de l'APK pilotage (01/12/2026) : la tablette tient UNE radio et sert de passerelle
 * pour elle, exactement comme le relais navigateur (`frontend/src/app/services/relais-serie.service.ts`,
 * `backend/core/relais_navigateur.py`) — mêmes endpoints, mêmes garde-fous côté serveur :
 * - la radio dit qui elle est, le serveur retrouve sa fiche ou la crée, et ouvre une session ;
 * - un tour : battement (même POST), messages reçus déposés, file sortante émise puis marquée ;
 * - jamais une clé de canal : la radio arrive configurée.
 *
 * Sans réseau, un tour échoue sans rien perdre : les messages reçus restent en attente jusqu'au
 * tour suivant (la main courante locale, elle, les garde aussi pour la reprise).
 */
class CycleRelais(
    private val appeler: suspend (methode: String, chemin: String, corps: JsonObject?) -> Reponse<JsonElement>,
    private val radio: RadioRelayee,
) {
    data class Etat(val compagnon: String? = null, val nom: String? = null, val erreur: String? = null,
                    val relayes: Int = 0, val emis: Int = 0, val enAttente: Int = 0)

    private sealed class Entrant {
        data class Direct(val de: String, val texte: String) : Entrant()
        data class CanalMeshtastic(val canal: String, val de: Long, val texte: String) : Entrant()
    }

    var etat = Etat(); private set
    private val entrants = ArrayDeque<Entrant>()
    private var canauxServeur: Map<String, String>? = null
    private val meshtastic get() = radio.protocole == "MESHTASTIC"
    private val chemin get() = if (meshtastic) "messages-meshtastic" else "messages-meshcore"

    fun directRecu(de: String, texte: String) = garder(Entrant.Direct(de, texte))
    fun canalMeshtasticRecu(canal: String, de: Long, texte: String) = garder(Entrant.CanalMeshtastic(canal, de, texte))

    private fun garder(e: Entrant) {
        entrants.addLast(e)
        while (entrants.size > MAX_ENTRANTS) entrants.removeFirst()
        etat = etat.copy(enAttente = entrants.size)
    }

    /** La radio a dit qui elle est : un tour peut appeler le serveur. */
    val pret: Boolean get() = radio.identite() != null

    private fun designation(): JsonObject? {
        val identite = radio.identite() ?: return null
        return buildJsonObject {
            put("protocole", radio.protocole)
            put("identite", identite)
            put("transport", radio.transport)
        }
    }

    /** Un tour de relais. @return false si le serveur n'a pas pu être joint (ou a refusé). */
    suspend fun tour(): Boolean {
        val d = designation() ?: run { etat = etat.copy(erreur = "La radio ne s'est pas encore décrite."); return false }
        val (recues, emises) = radio.compteurs()
        val ouverture = appeler("POST", "relais-serie/", JsonObject(d + mapOf(
            "trames_recues" to kotlinx.serialization.json.JsonPrimitive(recues),
            "trames_envoyees" to kotlinx.serialization.json.JsonPrimitive(emises),
            "emission_brute" to kotlinx.serialization.json.JsonPrimitive(radio.emissionBrute))))
        val reponse = (ouverture as? Reponse.Ok)?.valeur?.jsonObject ?: run {
            etat = etat.copy(erreur = when (ouverture) {
                is Reponse.Refus -> ouverture.message
                is Reponse.Injoignable -> "Serveur injoignable : la radio continue, les messages attendent."
                else -> null
            })
            return false
        }
        val compagnon = reponse["compagnon"]?.jsonPrimitive?.contentOrNull
        if (reponse["session"]?.jsonPrimitive?.contentOrNull == null || compagnon == null) {
            etat = etat.copy(erreur = reponse["avertissement"]?.jsonPrimitive?.contentOrNull ?: "Relais refusé par le serveur.")
            return false
        }
        etat = etat.copy(compagnon = compagnon, nom = reponse["nom"]?.jsonPrimitive?.contentOrNull, erreur = null)
        deposerEntrants(compagnon)
        emettreFile(compagnon)
        if (meshtastic) emettreCanaux(compagnon) else emettreCanauxMeshCore(compagnon)
        return true
    }

    private suspend fun deposerEntrants(compagnon: String) {
        while (entrants.isNotEmpty()) {
            val r = when (val e = entrants.first()) {
                is Entrant.Direct -> appeler("POST", "$chemin/", buildJsonObject {
                    put("compagnon", compagnon); put("direction", "ENTRANT"); put("contenu", e.texte)
                    if (meshtastic) put("contact_node_num", e.de.toLongOrNull() ?: 0L) else put("contact_pubkey_hex", e.de)
                })
                is Entrant.CanalMeshtastic -> {
                    val id = canaux()[e.canal.lowercase()]
                    if (id == null) Reponse.Ok(JsonObject(emptyMap()))       // canal inconnu du serveur : rien à déposer
                    else appeler("POST", "messages-canal-meshtastic/?compagnon=$compagnon", buildJsonObject {
                        put("direction", "ENTRANT"); put("canal", id); put("contact_node_num", e.de); put("contenu", e.texte)
                    })
                }
            }
            if (r is Reponse.Injoignable) break                                 // on réessaiera au tour suivant
            entrants.removeFirst()                                              // déposé, ou refusé pour de bon
            if (r is Reponse.Ok) etat = etat.copy(relayes = etat.relayes + 1)
        }
        etat = etat.copy(enAttente = entrants.size)
    }

    private suspend fun emettreFile(compagnon: String) {
        val file = (appeler("GET", "$chemin/a-envoyer/?compagnon=$compagnon", null) as? Reponse.Ok)?.valeur as? JsonArray ?: return
        for (m in file) {
            val o = m.jsonObject
            val id = o["id"]?.jsonPrimitive?.contentOrNull ?: continue
            val texte = o["contenu"]?.jsonPrimitive?.contentOrNull ?: continue
            val destinataire = if (meshtastic) o["contact_node_num"]?.jsonPrimitive?.longOrNull?.toString()
                               else o["contact_pubkey_hex"]?.jsonPrimitive?.contentOrNull
            val parti = destinataire != null && radio.envoyerDirect(destinataire, texte)
            appeler("PATCH", "$chemin/$id/", buildJsonObject {
                put("statut", if (parti) "ENVOYE" else "ECHEC")
                if (!parti) put("erreur", if (destinataire == null) "Destinataire inconnu." else "La radio n'a pas pris le message.")
            })
            if (parti) etat = etat.copy(emis = etat.emis + 1)
        }
    }

    private suspend fun canaux(): Map<String, String> {
        canauxServeur?.let { return it }
        val r = (appeler("GET", "canaux-meshtastic/", null) as? Reponse.Ok)?.valeur ?: return emptyMap()
        val liste = (r as? JsonArray) ?: (r as? JsonObject)?.get("results") as? JsonArray ?: return emptyMap()
        return liste.mapNotNull { e ->
            val o = e.jsonObject
            val nom = o["nom"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            val id = o["id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            nom.lowercase() to id
        }.toMap().also { canauxServeur = it }
    }

    private suspend fun emettreCanaux(compagnon: String) {
        val connus = canaux()
        for (nom in radio.nomsDesCanaux()) {
            val id = connus[nom.lowercase()] ?: continue
            val file = (appeler("GET", "messages-canal-meshtastic/a-envoyer/?compagnon=$compagnon&canal=$id", null) as? Reponse.Ok)
                ?.valeur as? JsonArray ?: continue
            for (m in file) {
                val o = m.jsonObject
                val idMessage = o["id"]?.jsonPrimitive?.contentOrNull ?: continue
                val texte = o["contenu"]?.jsonPrimitive?.contentOrNull ?: continue
                if (radio.envoyerSurCanal(nom, texte)) {
                    appeler("PATCH", "messages-canal-meshtastic/$idMessage/?compagnon=$compagnon", buildJsonObject { put("statut", "ENVOYE") })
                    etat = etat.copy(emis = etat.emis + 1)
                }
            }
        }
    }

    /** Canaux MeshCore (03/12/2026) : le serveur confie à cette radio des paquets déjà construits
     * (`paquet_hex`) ; elle les émet tels quels, sans emplacement. */
    private suspend fun emettreCanauxMeshCore(compagnon: String) {
        val file = (appeler("GET", "messages-canal-meshcore/a-envoyer/?compagnon=$compagnon", null) as? Reponse.Ok)
            ?.valeur as? JsonArray ?: return
        for (m in file) {
            val o = m.jsonObject
            val id = o["id"]?.jsonPrimitive?.contentOrNull ?: continue
            val paquet = o["paquet_hex"]?.jsonPrimitive?.contentOrNull ?: continue
            val parti = radio.envoyerBrut(paquet)
            appeler("PATCH", "messages-canal-meshcore/$id/?compagnon=$compagnon", buildJsonObject {
                put("statut", if (parti) "ENVOYE" else "ECHEC")
                if (!parti) put("erreur", "La radio de la tablette n'a pas émis le paquet.")
            })
            if (parti) etat = etat.copy(emis = etat.emis + 1)
        }
    }

    /** À l'arrêt de la passerelle : le serveur libère la radio tout de suite. */
    suspend fun fermer() {
        val d = designation() ?: return
        appeler("POST", "relais-serie/", JsonObject(d + ("fermer" to kotlinx.serialization.json.JsonPrimitive(true))))
        etat = Etat()
    }

    companion object {
        /** Messages reçus gardés en attente du serveur, au plus. */
        const val MAX_ENTRANTS = 500
    }
}
