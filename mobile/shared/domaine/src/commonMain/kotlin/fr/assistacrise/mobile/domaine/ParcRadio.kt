package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Le parc radio de mes structures (17/12/2026, `mes-radios/`, `parc-radio/radios/<id>/`) : mes
 * radios, les plans de canaux à y charger, la fiche ouverte par l'étiquette QR collée dessus
 * (`…/terrain/materiel-radio/<id>`).
 */
@Serializable
data class SortieEnCours(
    val reference: String = "",
    val destinataire: String = "",
    @SerialName("en_retard") val enRetard: Boolean = false,
    val manquant: Boolean = false,
)

@Serializable
data class LigneHistorique(val date: String = "", val texte: String = "")

@Serializable
data class MaterielRadio(
    val id: String,
    val designation: String = "",
    @SerialName("institution_nom") val structure: String = "",
    val numero: String = "",
    val etat: String = "EN_SERVICE",
    @SerialName("etat_libelle") val etatLibelle: String = "",
    @SerialName("radio_genre_libelle") val genre: String = "",
    val marque: String = "",
    val modele: String = "",
    val indicatif: String = "",
    val lot: String = "",
    @SerialName("equipe_nom") val equipe: String = "",
    @SerialName("vehicule_nom") val vehicule: String = "",
    @SerialName("detenteur_nom") val detenteur: String = "",
    @SerialName("depot_nom") val local: String = "",
    @SerialName("plan_nom") val plan: String = "",
    @SerialName("plan_version") val versionPlan: Int? = null,
    @SerialName("a_jour") val aJour: Boolean? = null,
    val licence: Boolean = false,
    @SerialName("peut_programmer") val peutProgrammer: Boolean = false,
    @SerialName("est_radio") val estRadio: Boolean = true,
    @SerialName("en_sortie") val enSortie: SortieEnCours? = null,
    val historique: List<LigneHistorique> = emptyList(),
) {
    val enService: Boolean get() = etat == "EN_SERVICE"

    /** Où elle est : sortie, sinon son affectation. */
    fun ou(): String = enSortie?.let { "Sortie ${it.reference} : ${it.destinataire}" + if (it.enRetard) " (retour dépassé)" else "" }
        ?: listOf(equipe, detenteur, vehicule, local).firstOrNull { it.isNotBlank() }.orEmpty()

    /** « à jour (v3) », « à reprogrammer (v3) », ou vide sans plan. */
    fun etatPlan(): String = when {
        !estRadio || plan.isBlank() -> ""
        aJour == true -> "$plan v$versionPlan, à jour"
        else -> "$plan v$versionPlan, à reprogrammer"
    }
}

@Serializable
data class CanalPlanRadio(
    val position: Int = 0,
    val nom: String = "",
    val famille: String = "",
    val frequence: String = "",
    val canal: Int? = null,
    val duplex: String = "",
    val decalage: String? = null,
    val mode: String = "",
    @SerialName("tonalite_tx") val tonalite: String? = null,
    @SerialName("dmr_couleur") val couleur: Int? = null,
    @SerialName("dmr_slot") val slot: Int? = null,
    @SerialName("dmr_groupe") val groupe: Int? = null,
    val licence: Boolean = false,
) {
    /** « PMR446 3 », « 145.50000 MHz ». */
    fun quoi(): String = if (canal != null) "$famille $canal" else "$frequence MHz"

    /** « NFM · CTCSS 88.5 », « DMR · CC1 TS2 TG9 ». */
    fun reglages(): String = buildList {
        add(mode)
        if (duplex.isNotBlank()) add("$duplex${decalage.orEmpty()}")
        if (!tonalite.isNullOrBlank()) add("CTCSS $tonalite")
        if (couleur != null) add("CC$couleur TS${slot ?: "-"}" + (groupe?.let { " TG$it" } ?: ""))
        if (licence) add("licence")
    }.joinToString(" · ")
}

@Serializable
data class ReglageMeshtastic(val region: String = "", val preset: String = "", val slot: Int? = null)

@Serializable
data class ReglageMeshcore(val frequence: String = "", val bw: String = "", val sf: Int = 0, val cr: Int = 0)

@Serializable
data class ReglagesMeshPlan(val meshtastic: ReglageMeshtastic? = null, val meshcore: ReglageMeshcore? = null)

@Serializable
data class PlanCanauxRadio(
    val id: String,
    val nom: String = "",
    @SerialName("institution_nom") val structure: String = "",
    val description: String = "",
    val version: Int = 1,
    val mesh: ReglagesMeshPlan = ReglagesMeshPlan(),
    val canaux: List<CanalPlanRadio> = emptyList(),
)

@Serializable
data class MesRadios(
    val radios: List<MaterielRadio> = emptyList(),
    val plans: List<PlanCanauxRadio> = emptyList(),
    @SerialName("avertissement_licence") val avertissementLicence: String = "",
)

/** L'identifiant d'un matériel radio dans le texte d'une étiquette QR, ou null. */
fun radioDepuisQr(texte: String): String? =
    Regex("/terrain/materiel-radio/([0-9a-fA-F-]{36})").find(texte)?.groupValues?.get(1)
