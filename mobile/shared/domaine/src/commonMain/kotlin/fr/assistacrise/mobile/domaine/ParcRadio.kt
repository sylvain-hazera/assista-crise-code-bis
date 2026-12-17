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
    val institution: String = "",
    @SerialName("plan_canaux") val planId: String? = null,
    @SerialName("radio_familles") val familles: List<String> = emptyList(),
) {
    /** Les réseaux mesh que porte la radio. */
    val meshtastic: Boolean get() = "MESHTASTIC" in familles
    val meshcore: Boolean get() = "MESHCORE" in familles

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
    val institution: String = "",
    @SerialName("par_defaut") val parDefaut: Boolean = false,
    @SerialName("nb_emplacements_mesh") val nbEmplacementsMesh: Int = 0,
    @SerialName("emplacements_mesh") val emplacementsMesh: EmplacementsMeshRadio = EmplacementsMeshRadio(),
)

/**
 * Un emplacement de canal mesh d'un plan (17/12/2026) : Meshtastic 0 à 7 (0 = primaire),
 * MeshCore 0 à 39. `cleHex` n'arrive que pour qui gère le parc ou détient une radio du plan.
 */
@Serializable
data class EmplacementMeshRadio(
    val emplacement: Int,
    val genre: String = "",
    val role: String = "",
    val nom: String = "",
    val libelle: String = "",
    @SerialName("cle_hex") val cleHex: String? = null,
    val empreinte: String? = null,
    val ouvert: Boolean = false,
    @SerialName("a_remplir") val aRemplir: Boolean = false,
    val lien: String? = null,
) {
    /** Ce que porte l'emplacement, en clair. */
    fun quoi(): String = when {
        genre == "ROLE" && aRemplir -> "$libelle (selon la personne, pas encore de canal)"
        genre == "ROLE" -> "${nom.ifBlank { libelle }} ($libelle)"
        else -> {
            val n = nom.ifBlank { libelle.ifBlank { "Canal par défaut" } }
            if (libelle.isNotBlank() && libelle != n) "$n · $libelle" else n
        }
    }
}

@Serializable
data class EmplacementsMeshRadio(
    val meshtastic: List<EmplacementMeshRadio> = emptyList(),
    val meshcore: List<EmplacementMeshRadio> = emptyList(),
)

@Serializable
data class LiensMesh(val meshtastic: String? = null, @SerialName("meshtastic_decale") val decale: Boolean = false)

/** Les emplacements tels qu'ils s'écrivent sur la radio, rôles remplis pour la personne. */
@Serializable
data class PlanMeshServeur(
    val plan: String,
    val nom: String = "",
    val version: Int = 1,
    val mesh: ReglagesMeshPlan = ReglagesMeshPlan(),
    val cles: Boolean = false,
    @SerialName("equipe_nom") val equipe: String = "",
    val liens: LiensMesh? = null,
    val meshtastic: List<EmplacementMeshRadio> = emptyList(),
    val meshcore: List<EmplacementMeshRadio> = emptyList(),
)

/** Un emplacement à écrire : ce qui s'y trouve aujourd'hui sera sauvegardé puis remplacé. */
data class EcriturePlan(val emplacement: Int, val nom: String, val cleHex: String, val remplace: CanalComplet?)

/** Programmer une radio avec un plan (17/12/2026), sans rien qui dépende du téléphone. */
object ProgrammationPlan {

    /** Les emplacements qui diffèrent de la radio. Un emplacement « libre » du plan n'est pas
     * touché ; un rôle sans canal (pas de crise, pas d'équipe) non plus. */
    fun ecritures(entrees: List<EmplacementMeshRadio>, table: List<CanalComplet>, total: Int): List<EcriturePlan> =
        entrees.filter { it.cleHex != null && it.emplacement in 0 until total }.mapNotNull { e ->
            val actuel = table.firstOrNull { it.index == e.emplacement && it.actif }
            val pareil = actuel != null && PlanRadio.normaliser(actuel.nom) == PlanRadio.normaliser(e.nom) &&
                actuel.cleHex.equals(e.cleHex, ignoreCase = true)
            if (pareil) null else EcriturePlan(e.emplacement, e.nom, e.cleHex!!, actuel)
        }

    /** Le plan d'une radio : le sien, sinon le plan de sa structure. */
    fun planDe(radio: MaterielRadio, plans: List<PlanCanauxRadio>): PlanCanauxRadio? =
        radio.planId?.let { id -> plans.firstOrNull { it.id == id } }
            ?: plans.firstOrNull { it.parDefaut && it.institution == radio.institution }

    /** Région et préréglage Meshtastic → valeurs des énumérations du firmware. */
    val REGIONS = mapOf("EU_433" to 2L, "EU_868" to 3L)
    val PRESETS = mapOf("LONG_FAST" to 0L, "LONG_SLOW" to 1L, "VERY_LONG_SLOW" to 2L, "MEDIUM_SLOW" to 3L, "MEDIUM_FAST" to 4L,
                        "SHORT_SLOW" to 5L, "SHORT_FAST" to 6L, "LONG_MODERATE" to 7L, "SHORT_TURBO" to 8L)
}

@Serializable
data class MesRadios(
    val radios: List<MaterielRadio> = emptyList(),
    val plans: List<PlanCanauxRadio> = emptyList(),
    @SerialName("avertissement_licence") val avertissementLicence: String = "",
)

/** L'identifiant d'un matériel radio dans le texte d'une étiquette QR, ou null. */
fun radioDepuisQr(texte: String): String? =
    Regex("/terrain/materiel-radio/([0-9a-fA-F-]{36})").find(texte)?.groupValues?.get(1)
