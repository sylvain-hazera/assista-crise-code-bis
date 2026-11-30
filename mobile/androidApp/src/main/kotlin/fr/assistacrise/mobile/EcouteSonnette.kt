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
 * Tant qu'elle est ouverte, la relève complète n'a plus lieu que toutes les 15 min, par
 * sécurité (RythmeReleve). Un serveur sans sonnette (satellite, central plus ancien) : on
 * n'insiste pas avant 30 min, et la relève reprend son rythme habituel.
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
        while (portee.isActive) {
            val racine = app.serveur.urlApi()
            val sansSonnette = absente?.takeIf { it.first == racine && it.second > System.currentTimeMillis() }
            if (app.session.compte.value == null || sansSonnette != null) { delay(60_000); continue }
            val debut = System.currentTimeMillis()
            val r = app.sonnette.ecouter(surOuverte = { _ouverte.value = true }) { coup -> traiter(coup) }
            _ouverte.value = false
            val tenue = System.currentTimeMillis() - debut
            when {
                r is Reponse.Refus && (r.code == 404 || r.code == 405) -> absente = racine to System.currentTimeMillis() + ABSENTE_MS
                r is Reponse.Refus -> delay(60_000)
                // Fermée par le serveur après avoir tenu (jeton expiré, redémarrage) : on rouvre aussitôt.
                tenue > 30_000 -> { attente = 2_000L; continue }
            }
            delay(attente)
            attente = (attente * 2).coerceAtMost(120_000L)
        }
    }

    private suspend fun traiter(coup: CoupDeSonnette) {
        val afficher = afficheur ?: { alerte: Alerte -> app.alertes.afficher(alerte) }
        runCatching { app.veille.surSonnette(coup, afficher) }
        runCatching { surCoup?.invoke(coup) }
    }

    private companion object {
        const val ABSENTE_MS = 30 * 60_000L
    }
}
