package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/*
 * La SITAC de la collectivité, lue par l'intervenant (01/01/2027) : ce que la cellule a dessiné
 * (zones, routes barrées, points) et les moyens engagés. Lecture seule : on dessine depuis la
 * cellule ; sur place, un marqueur posé sur la carte rejoint la SITAC par le serveur.
 * Le serveur : backend/core/sitac.py (`etat`).
 */

@Serializable
data class ObjetSitac(
    val id: String,
    @SerialName("genre_libelle") val genre: String = "",
    /** ZONE, LIGNE ou POINT. */
    val forme: String = "POINT",
    val couleur: String = "#111827",
    val geometrie: JsonElement? = null,
    val libelle: String = "",
    val note: String = "",
    val responsable: String = "",
    val canal: String = "",
    val etat: String = "EN_PLACE",
    val institution: String = "",
    @SerialName("modifie_le") val modifieLe: String = "",
) {
    val prevu: Boolean get() = etat == "PREVU"
    val titre: String get() = (if (libelle.isBlank()) genre else "$genre : $libelle") + if (prevu) " (prévu)" else ""

    /** Un point de l'objet, pour y cadrer la carte ou y aller : latitude, longitude. */
    fun repere(): Pair<Double, Double>? {
        var e: JsonElement? = (geometrie as? kotlinx.serialization.json.JsonObject)?.get("coordinates")
        while (e is JsonArray && e.firstOrNull() is JsonArray) e = e.first()
        val p = e as? JsonArray ?: return null
        val lon = (p.getOrNull(0) as? JsonPrimitive)?.content?.toDoubleOrNull() ?: return null
        val lat = (p.getOrNull(1) as? JsonPrimitive)?.content?.toDoubleOrNull() ?: return null
        return lat to lon
    }

    /** L'objet pour la carte, ou null si sa géométrie manque. */
    fun geojson(): String? = (geometrie as? kotlinx.serialization.json.JsonObject)?.let { g ->
        buildJsonObject {
            put("type", "Feature")
            put("properties", buildJsonObject {
                put("id", id); put("forme", forme); put("couleur", couleur); put("prevu", if (prevu) "oui" else "non")
            })
            put("geometry", g)
        }.toString()
    }
}

/** Une équipe engagée, avec sa meilleure position connue et d'où elle vient. */
@Serializable
data class MoyenEngage(
    val id: String,
    val nom: String = "",
    val institution: String = "",
    val effectif: Int = 0,
    val vehicules: List<String> = emptyList(),
    val statut: String = "",
    val mission: String = "",
    /** Longitude, latitude. */
    val position: List<Double>? = null,
    @SerialName("source_libelle") val source: String = "",
    val horodatage: String? = null,
) {
    val latitude: Double? get() = position?.getOrNull(1)
    val longitude: Double? get() = position?.getOrNull(0)
    val situe: Boolean get() = latitude != null && longitude != null
    val enIntervention: Boolean get() = statut == "EN_INTERVENTION"

    fun geojson(): String? = if (!situe) null else buildJsonObject {
        put("type", "Feature")
        put("properties", buildJsonObject { put("id", id); put("occupe", if (enIntervention) "oui" else "non") })
        put("geometry", buildJsonObject {
            put("type", "Point"); put("coordinates", buildJsonArray { add(JsonPrimitive(longitude)); add(JsonPrimitive(latitude)) })
        })
    }.toString()

    /** « 4 personnes · VPI 2 · En intervention » */
    fun resume(): String = listOfNotNull(
        effectif.takeIf { it > 0 }?.let { if (it == 1) "1 personne" else "$it personnes" },
        vehicules.joinToString(", ").ifBlank { null },
        if (enIntervention) "En intervention" else "Disponible",
    ).joinToString(" · ")
}

@Serializable
data class CriseDeSituation(val id: String = "", val nom: String = "", val essai: Boolean = false)

@Serializable
data class SituationSitac(
    val crise: CriseDeSituation = CriseDeSituation(),
    /** Quand le serveur l'a établie : ce que la carte montre hors réseau a cet âge. */
    @SerialName("etablie_le") val etablieLe: String = "",
    val objets: List<ObjetSitac> = emptyList(),
    val moyens: List<MoyenEngage> = emptyList(),
) {
    val vide: Boolean get() = objets.isEmpty() && moyens.isEmpty()
}
