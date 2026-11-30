package fr.assistacrise.mobile

import fr.assistacrise.mobile.domaine.Alerte
import fr.assistacrise.mobile.donnees.CoupDeSonnette
import fr.assistacrise.mobile.donnees.Reponse
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * La sonnette, côté téléphone (30/11/2026) : la connexion est tenue tant que quelqu'un la demande
 * — l'écran (application visible) ou le service de terrain (engagement, radio) — et rouverte
 * seule après une coupure. Chaque coup de sonnette fait relire la seule partie concernée
 * (Veille.surSonnette), qui fait sonner ce qui est nouveau.
 *
 * Les coups sont numérotés : tant qu'ils se suivent, rien n'a été manqué ; un trou (numéro qui
 * saute, compteur plus loin à la reconnexion) déclenche une relève complète (`surTrou`). Sinon
 * la relève complète n'a lieu qu'une fois par heure, par sécurité (RythmeReleve).
 *
 * Pour des dizaines de milliers de téléphones : la reconnexion après une coupure du serveur est
 * étalée au hasard sur une minute, et la relecture qui suit une sonnerie de masse aussi (`etaler`).
 * Un serveur sans sonnette (satellite, central plus ancien) : on n'insiste pas avant 30 min, et
 * la relève reprend son rythme habituel.
 */
class EcouteSonnette(private val app: Application) {
    private val portee = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var tache: Job? = null
    private val demandeurs = mutableSetOf<String>()

    private val _ouverte = MutableStateFlow(false)
    val ouverte: StateFlow<Boolean> = _ouverte

    /** Ce que l'écran veut savoir d'un coup de sonnette (relève complète pour une équipe, etc.). */
    @Volatile var surCoup: (suspend (CoupDeSonnette) -> Unit)? = null
    /** Comment faire sonner une alerte : l'écran ne fait pas sonner ce qu'on a sous les yeux. */
    @Volatile var afficheur: (suspend (Alerte) -> Boolean)? = null
    /** Un coup a été manqué : relève complète (l'écran sait la faire ; sinon, la veille). */
    @Volatile var surTrou: (suspend () -> Unit)? = null

    private val numeros = fr.assistacrise.mobile.donnees.SuiteDeNumeros()

    /** Le serveur dont on sait qu'il n'a pas de sonnette, et jusqu'à quand on le laisse tranquille. */
    @Volatile private var absente: Pair<String, Long>? = null

    @Synchronized fun demander(qui: String) {
        demandeurs += qui
        if (tache?.isActive != true) tache = portee.launch { tenir() }
    }

    @Synchronized fun relacher(qui: String) {
        demandeurs -= qui
        if (demandeurs.isEmpty()) { tache?.cancel(); tache = null; _ouverte.value = false }
    }

    private suspend fun tenir() {
        var attente = 2_000L
        var fermeeDepuis: Long? = null
        while (portee.isActive) {
            val racine = app.serveur.urlApi()
            val sansSonnette = absente?.takeIf { it.first == racine && it.second > System.currentTimeMillis() }
            if (app.session.compte.value == null || sansSonnette != null) { numeros.oublier(); delay(60_000); continue }
            val debut = System.currentTimeMillis()
            val r = app.sonnette.ecouter(surOuverte = {
                _ouverte.value = true
                // Plus de 5 min sans contact data : le serveur a pu passer par la radio (relais
                // radio de la position) ; on lui redonne la position du téléphone sans attendre.
                if (fermeeDepuis?.let { System.currentTimeMillis() - it > 5 * 60_000L } == true) {
                    portee.launch { runCatching { app.suivi.envoyerLaProchaine() } }
                }
                fermeeDepuis = null
            }) { coup -> traiter(coup) }
            _ouverte.value = false
            if (fermeeDepuis == null) fermeeDepuis = System.currentTimeMillis()
            val tenue = System.currentTimeMillis() - debut
            when {
                r is Reponse.Refus && (r.code == 404 || r.code == 405) -> { absente = racine to System.currentTimeMillis() + ABSENTE_MS; numeros.oublier() }
                r is Reponse.Refus -> delay(60_000)
                // Fermée par le serveur après avoir tenu (jeton expiré, redémarrage du service) :
                // on rouvre, mais à un moment pris au hasard dans la minute — des dizaines de
                // milliers de téléphones ne doivent pas revenir dans la même seconde.
                tenue > 30_000 -> { attente = 2_000L; delay(kotlin.random.Random.nextLong(1_000, 60_000)); continue }
            }
            delay(attente + kotlin.random.Random.nextLong(0, attente))
            attente = (attente * 2).coerceAtMost(120_000L)
        }
    }

    /** Noté tout de suite (l'ordre des numéros compte), traité à part : une relecture étalée ne
     * doit pas bloquer la lecture du flux. */
    private fun traiter(coup: CoupDeSonnette) {
        val trou = numeros.noter(coup)
        portee.launch { relire(coup, trou) }
    }

    private suspend fun relire(coup: CoupDeSonnette, trou: Boolean) {
        val afficher = afficheur ?: { alerte: Alerte -> app.alertes.afficher(alerte) }
        if (coup.etaler > 0) delay(kotlin.random.Random.nextLong(0, coup.etaler * 1_000L))
        if (trou) {
            val relire = surTrou ?: { app.veille.relever { app.alertes.afficher(it) }; Unit }
            runCatching { relire() }
            return
        }
        if (coup.sujet == "etat") return
        runCatching { app.veille.surSonnette(coup, afficher) }
        runCatching { surCoup?.invoke(coup) }
    }

    private companion object {
        const val ABSENTE_MS = 30 * 60_000L
    }
}
