package fr.assistacrise.mobile.domaine

import kotlinx.serialization.Serializable

/**
 * Ce que je reçois des alertes automatiques (orages, séismes, crues…), canal par canal
 * (18/12/2026) : TOUT, EXCEPTIONNEL (les exceptionnelles seulement) ou RIEN. Comme sur le site,
 * dans « Mon compte ».
 */
@Serializable
data class PreferencesAlertes(
    val application: String = TOUT,
    val courriel: String = TOUT,
    val radio: String = TOUT,
) {
    fun niveau(canal: String): String = when (canal) {
        "application" -> application
        "courriel" -> courriel
        else -> radio
    }

    companion object {
        const val TOUT = "TOUT"
        const val EXCEPTIONNEL = "EXCEPTIONNEL"
        const val RIEN = "RIEN"
        val CANAUX = listOf(
            "application" to "Notifications (application et site)",
            "courriel" to "Courriel",
            "radio" to "Message radio sur ma radio",
        )
        val NIVEAUX = listOf(TOUT to "Toutes", EXCEPTIONNEL to "Exceptionnelles seulement", RIEN to "Aucune")
    }
}
