package fr.assistacrise.mobile

import kotlinx.coroutines.CoroutineExceptionHandler

/**
 * Les tâches de fond des radios et de la passerelle (02/12/2026, « ajouter une radio MeshCore fait
 * planter l'application ») : une erreur dans l'une d'elles est journalisée et gardée pour Compte
 * (`Application.dernierPlantage`), sans fermer l'application ni couper les autres radios.
 */
object Garde {
    @Volatile var dossier: java.io.File? = null

    val coroutines = CoroutineExceptionHandler { contexte, erreur ->
        android.util.Log.e("Garde", "erreur en tâche de fond", erreur)
        runCatching {
            val trace = java.io.StringWriter().also { erreur.printStackTrace(java.io.PrintWriter(it)) }.toString()
            dossier?.let { java.io.File(it, Application.FICHIER_PLANTAGE) }?.writeText(
                "Version ${BuildConfig.VERSION_NAME} · ${java.util.Date()} · tâche de fond (l'application a continué) $contexte\n" + trace.take(12_000))
        }
    }
}
