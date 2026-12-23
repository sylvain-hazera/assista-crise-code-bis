package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/** Ce que rend le serveur à une demande de preuve (POST preuve-noeud/demander/). */
@Serializable
data class PreuveDemandee(
    val id: String,
    @SerialName("nonce_hex") val nonceHex: String,
    @SerialName("expire_le") val expireLe: String = "",
    /** Une passerelle a pu envoyer le code au nœud par radio (« AC-PREUVE <code> »). */
    @SerialName("code_par_radio") val codeParRadio: Boolean = false,
)

/** Une preuve du compte, telle que le serveur la liste (GET preuve-noeud/). */
@Serializable
data class PreuveConnue(
    val id: String,
    val protocole: String = "",
    @SerialName("pubkey_hex") val pubkeyHex: String? = null,
    @SerialName("node_num") val nodeNum: Long? = null,
    val prouve: Boolean = false,
    val methode: String? = null,
    @SerialName("expire_le") val expireLe: String? = null,
)

/**
 * Prouver que le compte détient le nœud radio relié au téléphone (22/12/2026). Jusque-là un
 * compte « déclarait » un nœud (numéro Meshtastic, clé publique MeshCore) sans preuve.
 *
 * - **MeshCore** : le serveur donne un nonce, la radio le signe avec sa clé (commande du
 *   protocole compagnon, rien ne part sur l'air), le serveur vérifie la signature avec la clé
 *   publique du nœud.
 * - **Meshtastic**, ou MeshCore dont le firmware ne signe pas : le serveur fait envoyer au nœud,
 *   par une passerelle, un message direct « AC-PREUVE <code> ». L'application le voit arriver
 *   sur la radio reliée et renvoie le code toute seule. Sans passerelle à portée, ou hors
 *   réseau, le nœud reste « déclaré, preuve en attente » : rien n'est bloqué.
 *
 * Ce dépôt garde les demandes en cours d'un lancement à l'autre : le code peut arriver par
 * radio bien après la demande, application fermée, et partir au serveur au retour du réseau.
 */
class DepotPreuveNoeud(
    private val api: ClientApi,
    private val magasin: Magasin,
    private val horloge: () -> Long,
    /** Une date ISO du serveur en millisecondes, ou null si elle est illisible. */
    private val instantDe: (String) -> Long?,
) {
    /** Où en est le rattachement d'un nœud. `identite` : la clé publique en hexadécimal
     * (MeshCore) ou le numéro du nœud en décimal (Meshtastic). */
    @Serializable
    data class Rattachement(
        val protocole: String,
        val identite: String,
        val preuve: String,
        val nonceHex: String = "",
        val expireMs: Long = 0,
        val codeParRadio: Boolean = false,
        val prouve: Boolean = false,
        val methode: String? = null,
        /** Le code lu sur la radio, pas encore remis au serveur (pas de réseau à ce moment-là). */
        val codeRecu: String? = null,
        val erreur: String? = null,
    ) {
        fun expire(maintenant: Long): Boolean = !prouve && expireMs in 1..maintenant
    }

    private val json = Json { ignoreUnknownKeys = true }
    private val verrou = Mutex()
    private val _rattachements = MutableStateFlow<List<Rattachement>>(emptyList())
    val rattachements: StateFlow<List<Rattachement>> = _rattachements

    suspend fun restaurer() = verrou.withLock {
        _rattachements.value = magasin.lire(FICHIER)?.let { runCatching { json.decodeFromString(FORME, it) }.getOrNull() }.orEmpty()
    }

    fun pour(protocole: String, identite: String?): Rattachement? =
        identite?.let { i -> _rattachements.value.firstOrNull { it.protocole == protocole && it.identite.equals(i, ignoreCase = true) } }

    /** Une preuve attend-elle un code par radio pour ce protocole (et ce nœud, s'il est connu) ? */
    fun attendUnCode(protocole: String, identite: String? = null): Boolean = _rattachements.value.any {
        it.protocole == protocole && !it.prouve && (identite == null || it.identite.equals(identite, ignoreCase = true))
    }

    /**
     * Demande une preuve pour le nœud relié. Le serveur le déclare au nom du compte s'il ne
     * l'est pas, donne le nonce, et dit s'il a pu faire partir le code par radio. Un serveur
     * qui ne connaît pas encore cette route répond 404 : le refus est rendu tel quel.
     */
    suspend fun demander(protocole: String, pubkeyHex: String? = null, nodeNum: Long? = null): Reponse<Rattachement> {
        val identite = pubkeyHex?.lowercase() ?: nodeNum?.toString() ?: return Reponse.Refus(400, "La radio n'a pas encore donné son identité.")
        return when (val r = api.demanderPreuveNoeud(protocole, pubkeyHex?.lowercase(), nodeNum)) {
            is Reponse.Ok -> {
                val nouveau = Rattachement(protocole, identite, r.valeur.id, r.valeur.nonceHex,
                    instantDe(r.valeur.expireLe) ?: 0, r.valeur.codeParRadio)
                garder(nouveau)
                Reponse.Ok(nouveau)
            }
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    /** MeshCore : la radio a signé le nonce ; le serveur vérifie avec la clé publique du nœud. */
    suspend fun confirmerParSignature(preuve: String, signatureHex: String): Reponse<Rattachement> =
        confirmer(preuve) { api.confirmerPreuveNoeud(preuve, signatureHex = signatureHex) }

    /**
     * Un message direct vient d'arriver sur la radio reliée. Si c'est « AC-PREUVE <code> » et
     * qu'une preuve l'attend, le code est gardé puis renvoyé au serveur (tout de suite, ou au
     * retour du réseau par [reprendre]).
     *
     * @return le rattachement touché, ou null si ce message n'était pas un code attendu.
     */
    suspend fun codeRecu(protocole: String, identite: String?, texte: String): Rattachement? {
        val code = lireCode(texte) ?: return null
        val vise = verrou.withLock {
            val r = _rattachements.value.firstOrNull {
                it.protocole == protocole && !it.prouve && (identite == null || it.identite.equals(identite, ignoreCase = true))
            } ?: return null
            r.copy(codeRecu = code, erreur = null).also { ecrire(remplacer(it)) }
        }
        return (confirmer(vise.preuve) { api.confirmerPreuveNoeud(vise.preuve, code = code) } as? Reponse.Ok)?.valeur ?: pour(vise.protocole, vise.identite)
    }

    /** Au retour du réseau : renvoie les codes reçus par radio que le serveur n'a pas encore eus,
     * puis relit l'état des preuves (une preuve a pu être confirmée par un autre appareil). */
    suspend fun reprendre() {
        for (r in _rattachements.value.filter { !it.prouve && it.codeRecu != null }) {
            confirmer(r.preuve) { api.confirmerPreuveNoeud(r.preuve, code = r.codeRecu) }
        }
        if (_rattachements.value.any { !it.prouve }) rafraichir()
    }

    /** Relit les preuves du compte sur le serveur ; un serveur pas encore à jour (404) ne change rien. */
    suspend fun rafraichir(): Reponse<Unit> = when (val r = api.preuvesNoeud()) {
        is Reponse.Ok -> {
            val parId = r.valeur.associateBy { it.id }
            verrou.withLock {
                ecrire(_rattachements.value.map { local ->
                    val distant = parId[local.preuve] ?: return@map local
                    if (distant.prouve && !local.prouve) local.copy(prouve = true, methode = distant.methode, codeRecu = null, erreur = null) else local
                })
            }
            Reponse.Ok(Unit)
        }
        is Reponse.Refus -> r
        is Reponse.Injoignable -> r
    }

    suspend fun toutEffacer() = verrou.withLock {
        _rattachements.value = emptyList()
        magasin.effacer(FICHIER)
    }

    private suspend fun confirmer(preuve: String, appel: suspend () -> Reponse<String>): Reponse<Rattachement> {
        val reponse = appel()
        return verrou.withLock {
            val local = _rattachements.value.firstOrNull { it.preuve == preuve } ?: return@withLock Reponse.Refus(404, "Cette demande de preuve n'existe plus.")
            when (reponse) {
                is Reponse.Ok -> local.copy(prouve = true, methode = reponse.valeur.ifBlank { null }, codeRecu = null, erreur = null)
                    .also { ecrire(remplacer(it)) }.let { Reponse.Ok(it) }
                // Refusée : le code ou la signature ne convient pas, ou la demande a expiré. Le
                // code n'est pas rejoué ; le nœud reste déclaré, une nouvelle demande reste possible.
                is Reponse.Refus -> { ecrire(remplacer(local.copy(codeRecu = null, erreur = reponse.message))); reponse }
                // Pas de réponse : le code gardé repartira au retour du réseau.
                is Reponse.Injoignable -> reponse
            }
        }
    }

    private suspend fun garder(r: Rattachement) = verrou.withLock {
        ecrire(_rattachements.value.filterNot { it.protocole == r.protocole && it.identite == r.identite } + r)
    }

    private fun remplacer(r: Rattachement): List<Rattachement> = _rattachements.value.map { if (it.preuve == r.preuve) r else it }

    private suspend fun ecrire(liste: List<Rattachement>) {
        magasin.ecrire(FICHIER, json.encodeToString(FORME, liste))
        _rattachements.value = liste
    }

    companion object {
        private const val FICHIER = "preuves-noeud"
        private val FORME = ListSerializer(Rattachement.serializer())
        private val FORMAT_CODE = Regex("""^\s*(?:[^:\n]{1,32}:\s*)?AC-PREUVE\s+([A-Za-z0-9]{6})\s*$""")

        /** Le code d'un message « AC-PREUVE <code> » (six caractères), ou null. */
        fun lireCode(texte: String): String? = FORMAT_CODE.matchEntire(texte)?.groupValues?.get(1)
    }
}
