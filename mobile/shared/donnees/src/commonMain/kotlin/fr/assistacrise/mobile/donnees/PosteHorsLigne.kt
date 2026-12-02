package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Le poste de pilotage sans le central (01/12/2026) : ce que l'APK pilotage garde pour tenir en
 * situation ultra dégradée, radio mesh en manuel, et remettre au retour de la data.
 *
 * - **Main courante locale** : chaque entrée est horodatée sur la tablette et part dans la file
 *   d'attente (dépôt `journal-collectivite/`) avec son heure réelle (`date_evenement`) et une clé
 *   tirée ici (`cle_client`) : un renvoi après coupure ne crée pas de doublon côté serveur.
 * - **Crise du poste** : celle sur laquelle on écrit, choisie tant que le réseau était là.
 * - **Dernière situation connue** : des réponses du serveur gardées telles quelles (JSON), avec
 *   leur heure, rangées dans le magasin chiffré (elles citent des personnes).
 */
class PosteHorsLigne(
    private val magasin: Magasin,
    private val file: FileAttente,
    private val horloge: () -> Long,
    private val nouvelleCle: () -> String,
) {
    @Serializable
    data class EntreeLocale(val cle: String, val texte: String, val origine: String, val categorie: String,
                            val quandMs: Long, val crise: String, val action: String? = null)

    @Serializable
    data class CriseDuPoste(val id: String, val nom: String)

    @Serializable
    data class Copie(val json: String, val leMs: Long)

    private val json = Json { ignoreUnknownKeys = true }
    private val verrou = Mutex()
    private val _entrees = MutableStateFlow<List<EntreeLocale>>(emptyList())
    val entrees: StateFlow<List<EntreeLocale>> = _entrees
    private val _crise = MutableStateFlow<CriseDuPoste?>(null)
    val crise: StateFlow<CriseDuPoste?> = _crise

    suspend fun restaurer() {
        magasin.lire(FICHIER_ENTREES)?.let { t ->
            runCatching { json.decodeFromString(ListSerializer(EntreeLocale.serializer()), t) }.getOrNull()?.let { _entrees.value = it }
        }
        magasin.lire(FICHIER_CRISE)?.let { t -> runCatching { json.decodeFromString(CriseDuPoste.serializer(), t) }.getOrNull()?.let { _crise.value = it } }
    }

    suspend fun choisirCrise(id: String, nom: String) {
        val c = CriseDuPoste(id, nom)
        _crise.value = c
        magasin.ecrire(FICHIER_CRISE, json.encodeToString(CriseDuPoste.serializer(), c))
    }

    /** Une entrée de main courante : gardée ici, et mise en file pour le serveur. null sans crise. */
    suspend fun ecrire(texte: String, origine: String = "", categorie: String = "INFORMATION"): EntreeLocale? = verrou.withLock {
        val crise = _crise.value ?: return@withLock null
        val propre = texte.trim().take(4000).ifEmpty { return@withLock null }
        val quand = horloge()
        val cle = nouvelleCle()
        val corps = buildJsonObject {
            put("contenu", propre)
            put("crise", crise.id)
            put("origine", origine.take(300))
            put("categorie", categorie)
            put("date_evenement", isoUtc(quand))
            put("cle_client", cle)
        }
        val action = file.ajouter(ActionEnAttente.GENRE_DEPOT, CHEMIN_JOURNAL, corps.toString(), "Main courante : ${propre.take(40)}")
        val entree = EntreeLocale(cle, propre, origine, categorie, quand, crise.id, action.id)
        _entrees.value = (listOf(entree) + _entrees.value).take(MAX_ENTREES)
        magasin.ecrire(FICHIER_ENTREES, json.encodeToString(ListSerializer(EntreeLocale.serializer()), _entrees.value))
        entree
    }

    /** Remise au serveur ? Vrai quand l'action n'est plus dans la file. */
    fun remise(entree: EntreeLocale): Boolean = entree.action == null || file.actions.value.none { it.id == entree.action }

    suspend fun retenir(nom: String, reponseJson: String) =
        magasin.ecrire(FICHIER_COPIE + nom, json.encodeToString(Copie.serializer(), Copie(reponseJson, horloge())))

    suspend fun copie(nom: String): Copie? =
        magasin.lire(FICHIER_COPIE + nom)?.let { runCatching { json.decodeFromString(Copie.serializer(), it) }.getOrNull() }

    companion object {
        const val CHEMIN_JOURNAL = "journal-collectivite/"
        const val MAX_ENTREES = 500
        private const val FICHIER_ENTREES = "pilotage-main-courante"
        private const val FICHIER_CRISE = "pilotage-crise"
        private const val FICHIER_COPIE = "pilotage-copie-"

        /** « 2026-12-01T20:15:03Z » : l'heure ISO UTC d'un instant en millisecondes, sans
         * bibliothèque de dates (code commun Android et iOS). */
        fun isoUtc(ms: Long): String {
            val secondes = ms.floorDiv(1000L)
            val jours = secondes.floorDiv(86_400L)
            val reste = secondes - jours * 86_400L
            // Jours depuis 1970 -> date civile (algorithme de H. Hinnant).
            val z = jours + 719_468
            val ere = z.floorDiv(146_097L)
            val doe = z - ere * 146_097
            val yoe = (doe - doe / 1460 + doe / 36524 - doe / 146_096) / 365
            val doy = doe - (365 * yoe + yoe / 4 - yoe / 100)
            val mp = (5 * doy + 2) / 153
            val jour = doy - (153 * mp + 2) / 5 + 1
            val mois = if (mp < 10) mp + 3 else mp - 9
            val annee = yoe + ere * 400 + if (mois <= 2) 1 else 0
            fun d(n: Long) = n.toString().padStart(2, '0')
            return "${annee}-${d(mois)}-${d(jour)}T${d(reste / 3600)}:${d(reste % 3600 / 60)}:${d(reste % 60)}Z"
        }
    }
}
