package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Une manifestation d'association (26/11/2026, `manifestations/`) : course à baliser, dispositif
 * de signalisation radio, exercice, formation. Le bénévole s'inscrit sur un poste ; complet, il
 * passe en liste d'attente.
 */
@Serializable
data class ManifestationAsso(
    val id: String,
    @SerialName("institution_nom") val association: String = "",
    @SerialName("type_libelle") val type: String = "",
    val titre: String,
    val lieu: String = "",
    val organisateur: String = "",
    val debut: String,
    val fin: String,
    val statut: String = "PUBLIEE",
    @SerialName("statut_libelle") val statutLibelle: String = "",
    val places: Int = 0,
    val occupes: Int = 0,
    @SerialName("je_suis_inscrit") val inscrit: Boolean = false,
    /** Le lieu de la manifestation, s'il est connu (27/11/2026) : la carte hors ligne le couvre. */
    val latitude: Double? = null,
    val longitude: Double? = null,
    val consignes: String = "",
    val postes: List<PosteManifestation> = emptyList(),
    /** Ce que chaque commune traversée a ouvert à l'association (26/11/2026). */
    val partages: List<PartageCommune> = emptyList(),
    /** L'annuaire de la manifestation (14/12/2026) : bureau et inscrits seulement, vide sinon. */
    val contacts: List<ContactManifestation> = emptyList(),
    /** Où l'application peut poser un marqueur (28/11/2026) : autour de ces points [lat, lon]. */
    @SerialName("zone_points") val zonePoints: List<List<Double>> = emptyList(),
    @SerialName("zone_rayon_km") val zoneRayonKm: Double = 5.0,
    /** Je suis au bureau de l'association qui organise (17/12/2026) : je gère les postes. */
    val organise: Boolean = false,
    /** Les membres actifs que le bureau peut inscrire lui-même (détail, bureau seulement). */
    val membres: List<MembreAsso> = emptyList(),
) {
    /** Les membres que le bureau peut encore inscrire sur ce poste : ceux qui n'y sont pas déjà. */
    fun membresAInscrire(poste: PosteManifestation): List<MembreAsso> =
        membres.filter { m -> poste.inscrits.none { it.utilisateur == m.id } }

    /** Ce point est-il près de la manifestation ? Sans `zone_points` (serveur ancien), le lieu et
     * les postes placés. */
    fun pres(latitude: Double, longitude: Double): Boolean {
        val points = zonePoints.mapNotNull { if (it.size >= 2) it[0] to it[1] else null }.ifEmpty {
            listOfNotNull(if (this.latitude != null && this.longitude != null) this.latitude to this.longitude else null) +
                postes.mapNotNull { if (it.latitude != null && it.longitude != null) it.latitude to it.longitude else null }
        }
        return points.any { (la, lo) -> ZoneMarquage.distanceKm(latitude, longitude, la, lo) <= zoneRayonKm }
    }
}

@Serializable
data class PartageCommune(
    val id: String,
    @SerialName("commune_code") val commune: String = "",
    val mairie: String? = null,
    val ouvert: OuvertParLaCommune = OuvertParLaCommune(),
)

/** Seulement ce que la mairie a accepté, et seulement pendant la manifestation. */
@Serializable
data class OuvertParLaCommune(
    val contact: ContactMairie? = null,
    val consignes: String? = null,
    val crises: List<CriseOuverte> = emptyList(),
    /** Répertoire de la commune (14/12/2026) : l'astreinte sur les dates, les élus. Bureau et inscrits. */
    val repertoire: List<NumeroCommune> = emptyList(),
)

/** Une ligne du répertoire de la commune : « Astreinte du 12/12 au 19/12 », « Élu ou personnel communal ». */
@Serializable
data class NumeroCommune(
    val categorie: String = "",
    val nom: String = "",
    val organisme: String = "",
    val telephone: String = "",
    val email: String = "",
)

/** Un contact de l'annuaire de la manifestation : organisateur, poste de secours, sono… */
@Serializable
data class ContactManifestation(
    val id: String = "",
    val role: String = "",
    val nom: String = "",
    val organisme: String = "",
    val telephone: String = "",
    val email: String = "",
    val note: String = "",
)

@Serializable
data class ContactMairie(val nom: String = "", val telephone: String = "")

@Serializable
data class CriseOuverte(val id: String, val nom: String)

@Serializable
data class PosteManifestation(
    val id: String,
    val intitule: String,
    val debut: String,
    val fin: String,
    val places: Int = 1,
    val occupes: Int = 0,
    val attente: Int = 0,
    val remarque: String = "",
    @SerialName("mon_statut") val monStatut: String? = null,
    @SerialName("mon_rang_attente") val monRangAttente: Int? = null,
    /** Type de point (PC de manifestation, point de signalisation…) et position, si le bureau l'a placé. */
    @SerialName("type_point_libelle") val typePointLibelle: String = "",
    val latitude: Double? = null,
    val longitude: Double? = null,
    /** Qui est inscrit, en attente, pointé (bureau seulement, 17/12/2026). */
    val inscrits: List<InscritPoste> = emptyList(),
) {
    val complet: Boolean get() = occupes >= places
    /** Inscrit ou en liste d'attente : on peut se désister. */
    val engage: Boolean get() = monStatut == "INSCRIT" || monStatut == "LISTE_ATTENTE"

    /** Ce que le bénévole lit à côté du poste. */
    fun etat(): String = when (monStatut) {
        "INSCRIT" -> "Vous êtes inscrit"
        "LISTE_ATTENTE" -> "Liste d'attente" + (monRangAttente?.let { ", n° $it" } ?: "")
        "PRESENT" -> "Présent"
        "ABSENT" -> "Absent"
        else -> if (complet) "Complet ($occupes/$places)" + (if (attente > 0) ", $attente en attente" else "") else "$occupes/$places inscrit(s)"
    }
}

/** Un membre de l'association, tel que le bureau le choisit pour l'inscrire. */
@Serializable
data class MembreAsso(val id: String, val nom: String = "")

/** Une inscription sur un poste, vue par le bureau. */
@Serializable
data class InscritPoste(
    val id: String,
    val utilisateur: String = "",
    val nom: String = "",
    val statut: String = "INSCRIT",
    @SerialName("pointe_le") val pointeLe: String? = null,
) {
    fun statutLisible(): String = when (statut) {
        "INSCRIT" -> "inscrit"
        "LISTE_ATTENTE" -> "en attente"
        "PRESENT" -> "présent"
        "ABSENT" -> "absent"
        else -> statut.lowercase()
    }
    /** Encore sur le poste : on peut le désinscrire. */
    val actif: Boolean get() = statut == "INSCRIT" || statut == "LISTE_ATTENTE"
}

@Serializable
data class ListeManifestations(val manifestations: List<ManifestationAsso> = emptyList())
