package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * Ce que la radio du téléphone a entendu sur un canal de la plateforme (ou sur le canal
 * d'urgence communautaire), gardé pour le serveur jusqu'au retour du réseau (23/11/2026) :
 * rien ne se perd hors de portée des passerelles.
 *
 * À part de la file d'attente (22/12/2026) : des heures hors réseau sur un canal bavard
 * donnent des centaines de messages, qui n'ont pas à passer devant les gestes de la personne
 * ni à partir un par un. Ils partent ici par lots, après la file, et leur nombre est plafonné
 * (les plus anciens cèdent la place).
 */
class DepotEntendus(
    private val api: ClientApi,
    private val magasin: Magasin,
    /** Le nom de l'appareil, pour « entendu par » (un modèle de téléphone, rien de personnel). */
    private val appareil: String = "téléphone",
) {
    private val json = Json { ignoreUnknownKeys = true }
    /** Protège la liste ; jamais tenu pendant un appel au serveur. */
    private val verrou = Mutex()
    /** Un seul envoi à la fois. */
    private val verrouEnvoi = Mutex()
    @kotlin.concurrent.Volatile private var entrees: List<JsonObject> = emptyList()

    private val _enAttente = MutableStateFlow(0)
    /** Combien de messages entendus attendent le réseau. */
    val enAttente: StateFlow<Int> = _enAttente

    suspend fun restaurer() = verrou.withLock {
        entrees = magasin.lire(FICHIER)
            ?.let { runCatching { (json.parseToJsonElement(it) as JsonArray).filterIsInstance<JsonObject>() }.getOrNull() }
            .orEmpty()
        _enAttente.value = entrees.size
    }

    /** L'identifiant est-il déjà gardé ici ? (La radio remet parfois deux fois la même trame.) */
    fun connu(identifiant: String): Boolean = entrees.any { identifiantDe(it) == identifiant }

    /** Garde une entrée (le JSON attendu par `radio/entendus/`). Un identifiant déjà là est ignoré. */
    suspend fun noter(entree: JsonObject) = verrou.withLock {
        val identifiant = identifiantDe(entree)
        if (identifiant != null && entrees.any { identifiantDe(it) == identifiant }) return@withLock
        enregistrer((entrees + entree).takeLast(MAX))
    }

    /** Comme [noter], pour une entrée déjà en texte (reprise de la file des versions précédentes). */
    suspend fun noter(entree: String) {
        runCatching { json.parseToJsonElement(entree) as? JsonObject }.getOrNull()?.let { noter(it) }
    }

    /**
     * Envoie ce qui attend, par lots. S'arrête au premier lot sans réponse ; un serveur pas
     * encore à jour (404) ou une session à rouvrir (401) garde tout pour plus tard.
     *
     * @return le nombre de messages remis au serveur.
     */
    suspend fun envoyer(): Int {
        if (!verrouEnvoi.tryLock()) return 0
        try {
            var remis = 0
            while (true) {
                val lot = verrou.withLock { entrees.take(LOT) }
                if (lot.isEmpty()) return remis
                val partis = when (val r = api.envoyerEntendus(lot, appareil)) {
                    // Le serveur dit lesquels il a rangés ; un serveur qui ne le dit pas a tout pris.
                    is Reponse.Ok -> r.valeur?.let { acceptes -> lot.filter { (identifiantDe(it) ?: "") in acceptes } } ?: lot
                    // Un lot que le serveur juge mal formé ne passera jamais : il ne retient pas les suivants.
                    is Reponse.Refus -> if (r.code == 400 || r.code == 413) lot else return remis
                    is Reponse.Injoignable -> return remis
                }
                if (partis.isEmpty()) return remis
                verrou.withLock { enregistrer(entrees - partis.toSet()) }
                remis += partis.size
            }
        } finally {
            verrouEnvoi.unlock()
        }
    }

    suspend fun toutEffacer() = verrou.withLock {
        entrees = emptyList()
        _enAttente.value = 0
        magasin.effacer(FICHIER)
    }

    private suspend fun enregistrer(liste: List<JsonObject>) {
        magasin.ecrire(FICHIER, JsonArray(liste).toString())
        entrees = liste
        _enAttente.value = liste.size
    }

    private fun identifiantDe(entree: JsonObject): String? = (entree["identifiant"] as? JsonPrimitive)?.content

    companion object {
        private const val FICHIER = "entendus-radio"
        /** Au plus ce que le serveur accepte en un envoi (500) : au-delà, les plus anciens sortent. */
        const val MAX = 500
        const val LOT = 100
    }
}
