package fr.assistacrise.mobile.donnees

/**
 * Quand refaire un tour de relais (31/12/2026). Un serveur qui refuse ou ne répond pas était
 * sollicité toutes les 10 secondes, sans fin, par chaque tablette. Après un échec : 20 s, 40 s…
 * jusqu'à 5 minutes entre deux essais ; un tour réussi rend le rythme normal.
 *
 * Les heures sont en millisecondes d'une horloge qui ne recule pas.
 */
class CadenceRelais {
    private var echecs = 0
    private var prochain = 0L

    fun estDu(maintenantMs: Long) = maintenantMs >= prochain

    fun apres(reussi: Boolean, maintenantMs: Long) {
        if (reussi) return remettreAZero()
        echecs = (echecs + 1).coerceAtMost(10)
        prochain = maintenantMs + (RYTHME_MS shl echecs).coerceAtMost(PLAFOND_MS)
    }

    /** Réseau retrouvé : on réessaie tout de suite. */
    fun remettreAZero() { echecs = 0; prochain = 0L }

    companion object {
        /** Le rythme d'un relais qui marche. */
        const val RYTHME_MS = 10_000L
        const val PLAFOND_MS = 300_000L
    }
}
