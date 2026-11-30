package fr.assistacrise.mobile.donnees

import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.HttpTimeoutConfig
import io.ktor.client.plugins.pluginOrNull
import io.ktor.client.plugins.timeout
import io.ktor.client.request.header
import io.ktor.client.request.prepareGet
import io.ktor.client.statement.bodyAsChannel
import io.ktor.http.HttpHeaders
import io.ktor.utils.io.readUTF8Line
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

/**
 * Un coup de sonnette : ce qui a changé pour moi, et où (30/11/2026). `n` : son numéro, par
 * personne (un numéro qui saute = un coup manqué) ; le sujet « etat », envoyé à l'ouverture, ne
 * porte que le dernier numéro. `etaler` : secondes sur lesquelles étaler la relecture (sonnerie
 * envoyée à beaucoup de monde).
 */
data class CoupDeSonnette(
    val sujet: String, val equipe: String? = null, val dossier: String? = null, val mission: String? = null,
    val n: Long? = null, val etaler: Int = 0,
)

/**
 * La sonnette (30/11/2026) : une connexion silencieuse vers le serveur, qui prévient de ce qui
 * me concerne (message d'équipe, mission, notification, dossier, équipe) au lieu de relire tout
 * le serveur chaque minute. Le serveur n'y met que le sujet et un identifiant, jamais de texte.
 *
 * `ecouter` tient la connexion jusqu'à sa fin : `Ok` quand le serveur la ferme (jeton expiré,
 * redémarrage) — l'appelant rouvre aussitôt ; `Refus` 404/405 : serveur sans sonnette (satellite,
 * central plus ancien) ; `Injoignable` : coupure réseau.
 */
class Sonnette(private val api: ClientApi) {
    private val json = Json { ignoreUnknownKeys = true }

    suspend fun ecouter(surOuverte: () -> Unit, surCoup: suspend (CoupDeSonnette) -> Unit): Reponse<Unit> {
        val jeton = api.sessionCourante.jetonAcces ?: return Reponse.Refus(401, "Session expirée.")
        val premiere = essayer(jeton, surOuverte, surCoup)
        if (premiere !is Reponse.Refus || premiere.code != 401) return premiere
        return when (val r = api.rafraichirPourSonnette(jeton)) {
            is Reponse.Ok -> essayer(r.valeur, surOuverte, surCoup)
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun essayer(jeton: String, surOuverte: () -> Unit, surCoup: suspend (CoupDeSonnette) -> Unit): Reponse<Unit> = try {
        val http = api.clientHttp
        http.prepareGet("${api.urlApi}/sonnette/") {
            header(HttpHeaders.Authorization, "Bearer $jeton")
            header(HttpHeaders.Accept, "text/event-stream")
            // La connexion dure ; un battement arrive toutes les 25 s : 60 s sans rien, elle est morte.
            if (http.pluginOrNull(HttpTimeout) != null) timeout {
                requestTimeoutMillis = HttpTimeoutConfig.INFINITE_TIMEOUT_MS
                socketTimeoutMillis = 60_000
            }
        }.execute { reponse ->
            val code = reponse.status.value
            if (code != 200) return@execute if (code in 400..499 && code != 408 && code != 429) Reponse.Refus(code, "Sonnette refusée ($code).")
                                            else Reponse.Injoignable("Sonnette indisponible ($code).")
            surOuverte()
            val canal = reponse.bodyAsChannel()
            var evenement: String? = null
            val donnees = StringBuilder()
            while (true) {
                val ligne = canal.readUTF8Line() ?: break
                when {
                    ligne.isEmpty() -> {
                        val e = evenement
                        evenement = null
                        val d = donnees.toString(); donnees.clear()
                        if (e == "jeton-expire") break
                        if (e != null) lire(e, d)?.let { surCoup(it) }
                    }
                    ligne.startsWith("event:") -> evenement = ligne.substringAfter(':').trim()
                    ligne.startsWith("data:") -> donnees.append(ligne.substringAfter(':').trim())
                    else -> Unit                                  // battement, « retry: »
                }
            }
            Reponse.Ok(Unit)
        }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Reponse.Injoignable("Sonnette coupée.")
    }

    private fun lire(evenement: String, donnees: String): CoupDeSonnette? {
        val o = runCatching { json.parseToJsonElement(donnees).jsonObject }.getOrNull() ?: JsonObject(emptyMap())
        fun champ(nom: String) = (o[nom] as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }
        return CoupDeSonnette(champ("sujet") ?: evenement, champ("equipe"), champ("dossier"), champ("mission"),
                              n = champ("n")?.toLongOrNull(), etaler = champ("etaler")?.toIntOrNull()?.coerceIn(0, 120) ?: 0)
    }
}

/**
 * Les numéros des coups de sonnette (30/11/2026) : tant qu'ils se suivent, le téléphone sait
 * qu'il n'a rien manqué et n'a pas besoin de relire tout le serveur. Un numéro qui saute, ou un
 * compteur retrouvé plus loin à la reconnexion (« etat »), signale un trou : relève complète.
 */
class SuiteDeNumeros {
    private var dernier: Long? = null

    /** @return vrai s'il manque au moins un coup avant celui-ci. */
    fun noter(coup: CoupDeSonnette): Boolean {
        val n = coup.n ?: return false
        val avant = dernier
        dernier = if (avant == null || n > avant) n else avant
        if (avant == null) return false
        return if (coup.sujet == "etat") n > avant else n > avant + 1
    }

    /** Session fermée, autre serveur : on repart de zéro (le prochain « etat » sert de repère). */
    fun oublier() { dernier = null }
}
