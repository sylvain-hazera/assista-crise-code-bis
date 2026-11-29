package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Navigateur hors ligne (28/11/2026). Le téléphone calcule ses trajets lui-même (Valhalla, sur
 * des cartes téléchargées) en tenant compte des fermetures connues de la plateforme ; voir
 * backend/core/itineraire.py. Ici, ce qui ne dépend pas du téléphone : la couverture, les
 * fermetures, la requête, la lecture du trajet et le suivi de la position sur ce trajet.
 */

/** Ce que le serveur dit de télécharger : le département, les zones des crises et manifestations, + 30 km. */
@Serializable
data class CouvertureItineraire(
    val version: String,
    val zones: List<ZoneCouverture> = emptyList(),
    val tuiles: List<TuileItineraire> = emptyList(),
    val taille: Long = 0,
    val attribution: String = "",
    /** Les crises où je peux prendre le mode véhicule de secours (chef d'une équipe engagée). */
    val secours: List<CriseSecours> = emptyList(),
) {
    fun couvre(latitude: Double, longitude: Double): Boolean = zones.any { it.contient(latitude, longitude) }
}

@Serializable
data class ZoneCouverture(val libelle: String, val cadre: List<Double>) {
    /** cadre : ouest, sud, est, nord. */
    fun contient(latitude: Double, longitude: Double): Boolean =
        cadre.size == 4 && longitude in cadre[0]..cadre[2] && latitude in cadre[1]..cadre[3]
}

@Serializable
data class TuileItineraire(val chemin: String, val taille: Long = 0) {
    /** Le chemin de la tuile décompressée, tel que Valhalla la cherche dans son dossier. */
    val cheminLocal: String get() = chemin.removeSuffix(".gz")
}

@Serializable
data class CriseSecours(val id: String, val nom: String)

/** Une fermeture : PHYSIQUE (toujours évitée), ADMINISTRATIF (évitée sauf secours), DECONSEILLE. */
@Serializable
data class Fermeture(
    val id: String,
    val genre: String,
    val libelle: String = "",
    val source: String = "",
    val depuis: String? = null,
    /** Contours [[longitude, latitude], …], fermés. */
    val anneaux: List<List<List<Double>>> = emptyList(),
) {
    val physique: Boolean get() = genre == PHYSIQUE
    val administrative: Boolean get() = genre == ADMINISTRATIF
    val deconseillee: Boolean get() = genre == DECONSEILLE

    companion object {
        const val PHYSIQUE = "PHYSIQUE"
        const val ADMINISTRATIF = "ADMINISTRATIF"
        const val DECONSEILLE = "DECONSEILLE"

        /** Un marqueur « route coupée » entendu par la radio, pas encore connu du serveur : déconseillé. */
        fun radio(id: String, libelle: String, latitude: Double, longitude: Double, rayonM: Double = 25.0): Fermeture =
            Fermeture(id, DECONSEILLE, libelle, "radio", null, listOf(Itineraire.cercle(latitude, longitude, rayonM)))
    }
}

@Serializable
data class FermeturesItineraire(@SerialName("releve_le") val releveLe: String? = null, val fermetures: List<Fermeture> = emptyList())

/** Les cartes d'itinéraire installées sur le téléphone (version complète et sa couverture). */
@Serializable
data class ItineraireInstalle(val version: String, val couverture: CouvertureItineraire)

/** Un trajet calculé en mode véhicule de secours, en attente d'être tracé côté serveur. */
@Serializable
data class TraceSecours(val destination: String, val options: List<String>, val crise: String?, val calculeLe: String)

/** Le mode véhicule de secours : ce que le trajet peut ignorer. Les obstacles physiques jamais. */
data class OptionsSecours(val fermetures: Boolean = true, val acces: Boolean = true, val sensUniques: Boolean = false) {
    val codes: List<String> get() = listOfNotNull(if (fermetures) "fermetures" else null, if (acces) "acces" else null,
        if (sensUniques) "sens_uniques" else null)
}

data class Point2(val latitude: Double, val longitude: Double)

/** Une consigne : ce qu'on dit et quand (Valhalla, consignes en français). */
data class Manoeuvre(
    val type: Int,
    val instruction: String,
    /** Dite à l'approche (« Dans 500 mètres, tournez à droite… »). */
    val alerte: String,
    /** Dite juste avant (« Tournez à droite dans Cours d'Albret »). */
    val avant: String,
    /** Dite juste après (« Continuez sur 2 kilomètres »). */
    val apres: String,
    val longueurKm: Double,
    val dureeS: Double,
    val debut: Int,
    val fin: Int,
    val rues: List<String>,
) {
    val arrivee: Boolean get() = type in 4..6
}

/** Un trajet calculé. `traverse` : les fermetures (administratives ou déconseillées) qu'il franchit. */
data class Trajet(
    val distanceKm: Double,
    val dureeS: Double,
    val forme: List<Point2>,
    val manoeuvres: List<Manoeuvre>,
    val traverse: List<Fermeture> = emptyList(),
)

/** Où l'on en est sur le trajet. */
data class Progression(
    val indexForme: Int,
    val ecartM: Double,
    val manoeuvre: Int,
    val distanceManoeuvreM: Double,
    val resteM: Double,
    val resteS: Double,
    val horsTrajet: Boolean,
    val arrive: Boolean,
)

object Itineraire {
    private const val R = 6_371_000.0

    fun distanceM(a: Point2, b: Point2): Double {
        val dLat = (b.latitude - a.latitude) * PI / 180
        val dLon = (b.longitude - a.longitude) * PI / 180
        val h = sin(dLat / 2) * sin(dLat / 2) + cos(a.latitude * PI / 180) * cos(b.latitude * PI / 180) * sin(dLon / 2) * sin(dLon / 2)
        return 2 * R * atan2(sqrt(h), sqrt(1 - h))
    }

    fun cercle(latitude: Double, longitude: Double, rayonM: Double, cotes: Int = 12): List<List<Double>> {
        val dLat = rayonM / 111_000.0
        val dLon = rayonM / (111_000.0 * max(0.2, cos(latitude * PI / 180)))
        val anneau = (0 until cotes).map { k -> listOf(longitude + dLon * cos(2 * PI * k / cotes), latitude + dLat * sin(2 * PI * k / cotes)) }
        return anneau + listOf(anneau.first())
    }

    /** L'identifiant de la tuile de niveau 2 (0,25°) qui contient le point. */
    fun tuileNiveau2(longitude: Double, latitude: Double): Long =
        ((latitude + 90) / 0.25).toLong() * 1440 + ((longitude + 180) / 0.25).toLong()

    /** L'identifiant d'une tuile de niveau 2 d'après son chemin (« 2/000/776/877.gph[.gz] »). */
    fun idTuile(chemin: String): Long? =
        chemin.takeIf { it.startsWith("2/") }?.removePrefix("2/")?.substringBefore('.')?.replace("/", "")?.toLongOrNull()

    /**
     * Les fermetures à donner au moteur (29/11/2026). Valhalla 3.9.2 plante (erreur native) quand
     * une zone exclue recouvre un endroit sans tuile : on ne garde que les contours dont toutes les
     * tuiles de niveau 2 sont sur le téléphone. Et seulement ceux qui touchent le couloir du trajet
     * (cadre départ-arrivée élargi de la moitié de la distance, 15 km au moins), pour que le calcul
     * reste rapide avec des centaines d'arrêtés.
     */
    fun fermeturesUtiles(fermetures: List<Fermeture>, tuiles: Set<Long>, depart: Point2, arrivee: Point2): List<Fermeture> {
        val margeKm = max(15.0, distanceM(depart, arrivee) / 2000)
        val dLat = margeKm / 111.0
        val dLon = margeKm / (111.0 * max(0.2, cos((depart.latitude + arrivee.latitude) / 2 * PI / 180)))
        val o = min(depart.longitude, arrivee.longitude) - dLon; val e = max(depart.longitude, arrivee.longitude) + dLon
        val s = min(depart.latitude, arrivee.latitude) - dLat; val n = max(depart.latitude, arrivee.latitude) + dLat
        fun garde(anneau: List<List<Double>>): Boolean {
            if (anneau.size < 4) return false
            val ao = anneau.minOf { it[0] }; val ae = anneau.maxOf { it[0] }
            val asud = anneau.minOf { it[1] }; val an = anneau.maxOf { it[1] }
            if (ae < o || ao > e || an < s || asud > n) return false
            val c0 = ((ao + 180) / 0.25).toLong(); val c1 = ((ae + 180) / 0.25).toLong()
            val r0 = ((asud + 90) / 0.25).toLong(); val r1 = ((an + 90) / 0.25).toLong()
            for (r in r0..r1) for (c in c0..c1) if (r * 1440 + c !in tuiles) return false
            return true
        }
        return fermetures.mapNotNull { f -> f.anneaux.filter(::garde).takeIf { it.isNotEmpty() }?.let { f.copy(anneaux = it) } }
    }

    /**
     * Le contour de la zone réellement téléchargée (essais, 29/11/2026) : les tuiles de niveau 2
     * (0,25°, toutes les routes ; chemin « 2/000/776/877.gph.gz », identifiant = rangée × 1440 +
     * colonne). On garde les côtés qu'une tuile ne partage avec aucune autre. Segments
     * [[lon, lat], [lon, lat]].
     */
    fun contourTuiles(chemins: List<String>): List<List<List<Double>>> {
        val ids = chemins.mapNotNull(::idTuile).toSet()
        val segments = mutableListOf<List<List<Double>>>()
        for (id in ids) {
            val colonne = id % 1440
            val o = -180 + colonne * 0.25; val s = -90 + (id / 1440) * 0.25; val e = o + 0.25; val n = s + 0.25
            if (id - 1440 !in ids) segments += listOf(listOf(o, s), listOf(e, s))
            if (id + 1440 !in ids) segments += listOf(listOf(o, n), listOf(e, n))
            if (colonne == 0L || id - 1 !in ids) segments += listOf(listOf(o, s), listOf(o, n))
            if (colonne == 1439L || id + 1 !in ids) segments += listOf(listOf(e, s), listOf(e, n))
        }
        return segments
    }

    /**
     * La requête Valhalla. Exclus : les fermetures PHYSIQUES toujours ; les ADMINISTRATIVES sauf
     * en mode secours avec cette option ; les DÉCONSEILLÉES seulement si `eviterDeconseillees`.
     * Mode secours : accès réservés (`ignore_access`) et sens uniques (`ignore_oneways`).
     */
    fun requete(depart: Point2, arrivee: Point2, fermetures: List<Fermeture>, eviterDeconseillees: Boolean,
                secours: OptionsSecours? = null, cap: Double? = null): String {
        val exclues = fermetures.filter { f ->
            f.physique || (f.administrative && !(secours?.fermetures ?: false)) || (f.deconseillee && eviterDeconseillees)
        }
        return buildJsonObject {
            putJsonArray("locations") {
                add(buildJsonObject { put("lat", depart.latitude); put("lon", depart.longitude); put("type", "break")
                    if (cap != null) put("heading", cap.toInt()) })
                add(buildJsonObject { put("lat", arrivee.latitude); put("lon", arrivee.longitude); put("type", "break") })
            }
            put("costing", "auto")
            putJsonObject("costing_options") {
                putJsonObject("auto") {
                    if (secours?.acces == true) put("ignore_access", true)
                    if (secours?.sensUniques == true) put("ignore_oneways", true)
                }
            }
            if (exclues.isNotEmpty()) put("exclude_polygons", buildJsonArray {
                exclues.flatMap { it.anneaux }.forEach { anneau ->
                    add(buildJsonArray { anneau.forEach { p -> add(buildJsonArray { add(JsonPrimitive(p[0])); add(JsonPrimitive(p[1])) }) } })
                }
            })
            putJsonObject("directions_options") { put("language", "fr-FR"); put("units", "kilometers") }
        }.toString()
    }

    /** Lit la réponse de Valhalla (format JSON). */
    fun lire(reponse: String): Trajet {
        val racine = kotlinx.serialization.json.Json.parseToJsonElement(reponse).jsonObject
        val trip = racine["trip"]?.jsonObject ?: throw IllegalArgumentException(racine["error"]?.jsonPrimitive?.content ?: "Pas de trajet.")
        val leg = trip["legs"]!!.jsonArray[0].jsonObject
        val forme = decoderPolyline(leg["shape"]!!.jsonPrimitive.content, 6)
        val manoeuvres = leg["maneuvers"]!!.jsonArray.map { it.jsonObject }.map { m ->
            fun texte(cle: String) = m[cle]?.jsonPrimitive?.content.orEmpty()
            Manoeuvre(
                type = m["type"]?.jsonPrimitive?.int ?: 0, instruction = texte("instruction"),
                alerte = texte("verbal_transition_alert_instruction"), avant = texte("verbal_pre_transition_instruction"),
                apres = texte("verbal_post_transition_instruction"),
                longueurKm = m["length"]?.jsonPrimitive?.double ?: 0.0, dureeS = m["time"]?.jsonPrimitive?.double ?: 0.0,
                debut = m["begin_shape_index"]?.jsonPrimitive?.intOrNull ?: 0, fin = m["end_shape_index"]?.jsonPrimitive?.intOrNull ?: 0,
                rues = m["street_names"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
            )
        }
        val resume = trip["summary"]!!.jsonObject
        return Trajet(resume["length"]!!.jsonPrimitive.double, resume["time"]!!.jsonPrimitive.double, forme, manoeuvres)
    }

    /** Polyline encodée (Google), précision 6 pour Valhalla. */
    fun decoderPolyline(code: String, precision: Int = 6): List<Point2> {
        val facteur = (1..precision).fold(1.0) { a, _ -> a * 10 }
        val points = ArrayList<Point2>()
        var i = 0; var lat = 0L; var lon = 0L
        fun valeur(): Long {
            var resultat = 0L; var decalage = 0
            while (i < code.length) {
                val b = code[i++].code - 63
                resultat = resultat or ((b and 0x1f).toLong() shl decalage)
                decalage += 5
                if (b < 0x20) break
            }
            return if (resultat and 1L != 0L) (resultat shr 1).inv() else resultat shr 1
        }
        while (i < code.length) {
            lat += valeur(); lon += valeur()
            points += Point2(lat / facteur, lon / facteur)
        }
        return points
    }

    /** Les fermetures (non exclues) qu'un trajet franchit : un point du trajet dans leur contour. */
    fun traversees(trajet: Trajet, fermetures: List<Fermeture>): List<Fermeture> =
        fermetures.filter { f -> f.anneaux.any { anneau -> trajet.forme.any { p -> dansAnneau(p, anneau) } } }

    fun dansAnneau(p: Point2, anneau: List<List<Double>>): Boolean {
        var dedans = false
        var j = anneau.size - 1
        for (k in anneau.indices) {
            val xi = anneau[k][0]; val yi = anneau[k][1]; val xj = anneau[j][0]; val yj = anneau[j][1]
            if ((yi > p.latitude) != (yj > p.latitude) && p.longitude < (xj - xi) * (p.latitude - yi) / (yj - yi) + xi) dedans = !dedans
            j = k
        }
        return dedans
    }

    /**
     * Évite les fermetures déconseillées si le détour reste raisonnable : 30 % et 15 minutes au
     * plus. Rend (trajet retenu, vrai si les déconseillées sont évitées).
     */
    fun choisir(normal: Trajet, evitant: Trajet?): Pair<Trajet, Boolean> =
        if (evitant != null && evitant.dureeS <= normal.dureeS * 1.3 && evitant.dureeS - normal.dureeS <= 15 * 60) evitant to true
        else normal to false

    /** Distance (m) d'un point au segment [a, b], en projection locale. */
    private fun distanceSegment(p: Point2, a: Point2, b: Point2): Pair<Double, Double> {
        val k = cos(p.latitude * PI / 180) * 111_320.0
        val ax = a.longitude * k; val ay = a.latitude * 110_540.0
        val bx = b.longitude * k; val by = b.latitude * 110_540.0
        val px = p.longitude * k; val py = p.latitude * 110_540.0
        val dx = bx - ax; val dy = by - ay
        val t = if (dx == 0.0 && dy == 0.0) 0.0 else (((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)).coerceIn(0.0, 1.0)
        val qx = ax + t * dx; val qy = ay + t * dy
        return sqrt((px - qx) * (px - qx) + (py - qy) * (py - qy)) to t
    }

    /**
     * Où l'on en est : le segment le plus proche (cherché un peu en arrière et en avant de
     * `indexPrecedent`), l'écart au trajet, la consigne à venir et la distance jusqu'à elle.
     * Hors trajet au-delà de 50 m (ou 30 m + la précision du GPS si elle est connue).
     */
    fun progression(trajet: Trajet, position: Point2, indexPrecedent: Int = 0, precisionM: Double = 20.0): Progression {
        val f = trajet.forme
        if (f.size < 2) return Progression(0, 0.0, 0, 0.0, 0.0, 0.0, false, true)
        var meilleur = Double.MAX_VALUE; var index = indexPrecedent.coerceIn(0, f.size - 2); var fraction = 0.0
        val debut = max(0, indexPrecedent - 10)
        for (k in debut until f.size - 1) {
            val (d, t) = distanceSegment(position, f[k], f[k + 1])
            if (d < meilleur) { meilleur = d; index = k; fraction = t }
            if (k > indexPrecedent + 200 && meilleur < 30) break
        }
        val resteSegment = distanceM(position, f[index + 1]).let { if (fraction >= 1.0) 0.0 else it }
        var reste = resteSegment
        for (k in index + 1 until f.size - 1) reste += distanceM(f[k], f[k + 1])
        val m = trajet.manoeuvres.indexOfFirst { it.debut > index }.let { if (it < 0) trajet.manoeuvres.lastIndex else it }
        var jusqua = resteSegment
        val cible = trajet.manoeuvres.getOrNull(m)?.debut ?: (f.size - 1)
        for (k in index + 1 until min(cible, f.size - 1)) jusqua += distanceM(f[k], f[k + 1])
        val total = trajet.distanceKm * 1000
        val resteS = if (total > 0) trajet.dureeS * (reste / total) else 0.0
        val seuil = max(50.0, 30.0 + precisionM)
        return Progression(index, meilleur, max(0, m), jusqua, reste, resteS, meilleur > seuil, reste < 25)
    }

    /** « 1,2 km », « 350 m », « 40 m ». */
    fun distanceLisible(m: Double): String = when {
        m >= 10_000 -> "${(m / 1000).toInt()} km"
        m >= 1_000 -> "${(kotlin.math.round(m / 100) / 10.0).toString().replace('.', ',')} km"
        m >= 100 -> "${(kotlin.math.round(m / 50) * 50).toInt()} m"
        else -> "${(kotlin.math.round(m / 10) * 10).toInt()} m"
    }

    /** « 1 h 05 », « 12 min ». */
    fun dureeLisible(s: Double): String {
        val minutes = kotlin.math.round(s / 60).toInt()
        return if (minutes >= 60) "${minutes / 60} h ${(minutes % 60).toString().padStart(2, '0')}" else "${max(1, minutes)} min"
    }

    /** Écart angulaire entre deux caps (degrés, 0 à 180). */
    fun ecartCap(a: Double, b: Double): Double = abs(((a - b) % 360 + 540) % 360 - 180)
}
