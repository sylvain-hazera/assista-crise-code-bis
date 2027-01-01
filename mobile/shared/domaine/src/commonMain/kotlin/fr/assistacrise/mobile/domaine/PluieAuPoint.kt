package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.math.round

/**
 * La pluie en un point pour l'heure qui vient (28/12/2026), servie par `pluie-au-point/` et par la
 * veille (backend/core/pluie_au_point.py). Deux réponses, jamais mélangées : le radar et NOS
 * estimations, puis la prévision de Météo-France. Absente = « indisponible », jamais « pas de
 * pluie ». Mêmes phrases que le site (pluie-au-point.component.ts).
 */
@Serializable
data class PluieAuPoint(
    @SerialName("autour_de") val autourDe: String? = null,
    val radar: RadarAuPoint? = null,
    @SerialName("meteo_france") val meteoFrance: PrevisionAuPoint? = null,
    /** Absent d'un serveur plus ancien : la ligne ne s'affiche pas. */
    val cumuls: CumulsAuPoint? = null,
) {
    val titre: String get() = if (autourDe == null || autourDe == "votre position") "Précipitations à votre position" else "Précipitations · $autourDe"

    /** `heure` : une date ISO du serveur en « 14:35 », à l'heure du téléphone. */
    fun ligneRadar(heure: (String) -> String): String {
        val r = radar ?: return "Radar : indisponible à cet endroit"
        val e = r.estimation
        return "Radar (nos estimations) : " + when {
            r.enCours -> nature(r.intensiteMmh) + " en cours" + (e?.let { ", ${quantite(it.cumulMm)} d'ici ${heure(it.jusqua)}" } ?: "")
            e == null -> "pas de pluie sur la dernière image, estimation indisponible"
            e.premierePluie != null -> "${nature(e.maxMmh)} à partir de ${heure(e.premierePluie)}, ${quantite(e.cumulMm)} d'ici ${heure(e.jusqua)}"
            else -> "pas de pluie d'ici ${heure(e.jusqua)}"
        }
    }

    fun lignePrevision(heure: (String) -> String): String = "Prévision Météo-France : " + when {
        meteoFrance == null -> "indisponible à cet endroit"
        meteoFrance.premierePluie != null -> "pluie prévue vers ${heure(meteoFrance.premierePluie)}"
        else -> "pas de pluie prévue d'ici ${heure(meteoFrance.jusqua)}"
    }

    /** Pluie tombée en 24 h et attendue dans les 24 h (01/01/2027). `jourHeure` : « sam. 13:00 ». */
    fun ligneCumuls(jourHeure: (String) -> String): String? = cumuls?.let { c ->
        val tombe = c.tombe?.mm?.get("24h")?.let { "${quantite(it)} tombés en 24 h (radar)" } ?: "pluie tombée indisponible"
        val attendu = c.attendu.find { it.heures == 24 }?.let { "${quantite(it.mm)} attendus d'ici ${jourHeure(it.fin)} (Météo-France)" } ?: "pluie attendue indisponible"
        "Cumuls : $tombe · $attendu"
    }

    /** « Image de 14:05 · calcul de 14:00 », vide si rien n'a répondu. */
    fun heures(heure: (String) -> String): String = listOfNotNull(
        radar?.let { "Image de ${heure(it.heure)}" }, meteoFrance?.let { "calcul de ${heure(it.calcul)}" }).joinToString(" · ")

    companion object {
        /** Mêmes mots que les paliers de la carte : « faible » sous 2 mm/h, « intense » dès 30. */
        internal fun nature(mmh: Double) = if (mmh >= 30) "pluie intense" else if (mmh < 2) "pluie faible" else "pluie"

        internal fun quantite(mm: Double): String =
            if (mm < 0.1) "moins de 0,1 mm" else (round(mm * 10) / 10).toString().removeSuffix(".0").replace('.', ',') + " mm"
    }
}

@Serializable
data class RadarAuPoint(
    val heure: String = "",
    @SerialName("intensite_mmh") val intensiteMmh: Double = 0.0,
    @SerialName("en_cours") val enCours: Boolean = false,
    val estimation: EstimationAuPoint? = null,
)

@Serializable
data class EstimationAuPoint(
    @SerialName("cumul_mm") val cumulMm: Double = 0.0,
    @SerialName("max_mmh") val maxMmh: Double = 0.0,
    @SerialName("premiere_pluie") val premierePluie: String? = null,
    val jusqua: String = "",
)

@Serializable
data class PrevisionAuPoint(
    val calcul: String = "",
    @SerialName("premiere_pluie") val premierePluie: String? = null,
    val jusqua: String = "",
)

@Serializable
data class CumulsAuPoint(val tombe: CumulTombe? = null, val attendu: List<CumulAttendu> = emptyList())

/** `mm` par durée : « 1h », « 3h », « 24h ». */
@Serializable
data class CumulTombe(val heure: String = "", val mm: Map<String, Double?> = emptyMap())

@Serializable
data class CumulAttendu(val heures: Int = 0, val fin: String = "", val mm: Double = 0.0)
