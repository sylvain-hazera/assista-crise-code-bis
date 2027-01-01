package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * L'épisode pluvieux par commune (01/01/2027), servi par `cumuls-pluie/episode/` : pluie tombée
 * (radar), attendue (Météo-France) et total, sur 24 h + 24 h ou 48 h + 48 h. Une valeur absente est
 * « indisponible », jamais zéro. Mêmes règles que le site (episode-pluie.component.ts).
 */
@Serializable
data class EpisodePluie(
    val departement: String? = null,
    @SerialName("ma_commune") val maCommune: String? = null,
    val departements: List<DepartementEpisode> = emptyList(),
    @SerialName("debut_prevision") val debutPrevision: String? = null,
    @SerialName("heure_radar") val heureRadar: String? = null,
    val fins: Map<String, String> = emptyMap(),
    @SerialName("passe_48h_complet") val passe48hComplet: Boolean = false,
    val communes: List<CommuneEpisode> = emptyList(),
) {
    /** Sa commune d'abord, puis les plus touchées. */
    fun rangees(duree: String): List<CommuneEpisode> = communes.sortedWith(
        compareByDescending<CommuneEpisode> { it.code == maCommune }
            .thenByDescending { c -> c.episodes[duree]?.let { it.total ?: it.attendu ?: it.tombe } ?: -1.0 }
            .thenBy { it.nom })

    /** Ce qui manque au tableau, en clair ; vide si tout est là. */
    fun manques(duree: String): List<String> = listOfNotNull(
        "Pluie tombée indisponible : le radar ne répond plus.".takeIf { heureRadar == null },
        "Pluie attendue indisponible sur $duree h.".takeIf { fins[duree] == null },
        "Les 48 heures passées sont incomplètes.".takeIf { duree == "48" && heureRadar != null && !passe48hComplet })
}

@Serializable
data class DepartementEpisode(val code: String, val nom: String)

@Serializable
data class CommuneEpisode(val code: String, val nom: String, val episodes: Map<String, PluieEpisode> = emptyMap())

@Serializable
data class PluieEpisode(
    @SerialName("tombe_mm") val tombe: Double? = null,
    @SerialName("attendu_mm") val attendu: Double? = null,
    @SerialName("total_mm") val total: Double? = null,
) {
    companion object {
        /** « 3,4 », « 41 », « ind. » : au dixième sous 10 mm, comme sur le site. */
        fun texte(mm: Double?): String = when {
            mm == null -> "ind."
            mm < 10 -> (kotlin.math.round(mm * 10) / 10).toString().removeSuffix(".0").replace('.', ',')
            else -> kotlin.math.round(mm).toInt().toString()
        }
    }
}
