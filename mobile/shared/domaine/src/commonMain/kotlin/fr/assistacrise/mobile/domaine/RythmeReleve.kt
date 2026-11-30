package fr.assistacrise.mobile.domaine

/**
 * Le rythme de la relève du serveur (30/11/2026). Jusqu'ici, toutes les minutes pour chaque
 * téléphone, qu'il serve ou non : c'était, de loin, la plus grosse charge du serveur. Or la
 * plupart des téléphones, la plupart du temps, ne sont ni à l'écran ni engagés, et les alertes
 * leur arrivent par la veille (toutes les 5 min, service de terrain) et par la radio.
 *
 * - quelque chose attend d'être envoyé, ou le dernier échange a échoué : tout de suite (15 s) ;
 * - la sonnette est ouverte (le serveur prévient de ce qui change, coups numérotés : un coup
 *   manqué déclenche une relève) : relève de sécurité une fois par heure seulement ; le reste du
 *   temps, on relit à la demande (ouverture, Actualiser) ;
 * - sans sonnette (satellite, serveur plus ancien), engagé (suivi de mission en cours) : toutes les minutes, même écran éteint ;
 * - à l'écran pendant une crise de son périmètre : toutes les minutes ;
 * - à l'écran, sans crise : toutes les 2 min ;
 * - en arrière-plan, rien en cours : toutes les 5 min.
 * Le retour à l'écran relit aussitôt (ModeleApplication.auPremierPlan).
 */
object RythmeReleve {
    const val TOUR_MS = 15_000L

    /** Nombre de tours de 15 s entre deux relèves. */
    fun tours(enAttente: Boolean, enDoute: Boolean, aLEcran: Boolean, engage: Boolean, criseOuverte: Boolean,
              sonnette: Boolean = false): Int = when {
        enAttente || enDoute -> 1
        sonnette -> 240
        engage -> 4
        aLEcran && criseOuverte -> 4
        aLEcran -> 8
        else -> 20
    }
}
