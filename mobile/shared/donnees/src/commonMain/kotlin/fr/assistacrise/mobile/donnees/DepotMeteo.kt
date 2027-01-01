package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.PluieAuPoint
import io.ktor.http.encodeURLParameter
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.put

/**
 * Couches météo de la carte de l'application (27/11/2026), quand Internet répond : les mêmes
 * données publiques que la carte météo du site, servies par notre serveur — jamais un service
 * extérieur appelé du téléphone.
 *
 * - `PLUIE` : la dernière image du radar (Météo-France) ;
 * - `RAFALES` : les rafales prévues pour le quart d'heure en cours ;
 * - `ORAGES` : contours des cellules orageuses vues par le radar, et le couloir que NOUS
 *   estimons pour l'heure qui vient (une estimation, pas une prévision) ;
 * - `ECLAIRS` : éclairs vus par le satellite MTG sur la dernière heure ;
 * - `VENT` : vent mesuré par les stations Météo-France, mesures de moins d'une heure (01/01/2027) ;
 * - `CUMUL_TOMBE`, `CUMUL_ATTENDU` : total de pluie selon le radar, ou prévu par Météo-France.
 *
 * Rien n'est gardé pour le hors réseau : une météo périmée n'a pas sa place sur la carte.
 */
class DepotMeteo(
    private val api: ClientApi,
    /** Instant (ms) d'une date ISO du serveur, ou null. */
    private val lireInstant: (String) -> Long?,
    private val maintenant: () -> Long,
) {
    enum class Couche { PLUIE, RAFALES, ORAGES, ECLAIRS, VENT, CUMUL_TOMBE, CUMUL_ATTENDU }

    /** Une image à poser sur la carte. `coins` : haut-gauche, haut-droite, bas-droite,
     * bas-gauche, en (longitude, latitude). */
    class ImageMeteo(val octets: ByteArray, val coins: List<Pair<Double, Double>>, val heure: String)

    data class Emprise(val ouest: Double, val sud: Double, val est: Double, val nord: Double) {
        val bbox: String get() = listOf(ouest, sud, est, nord).joinToString(",") { ((it * 1000).toLong() / 1000.0).toString() }
        val centreLat: Double get() = (sud + nord) / 2
        val centreLon: Double get() = (ouest + est) / 2

        companion object {
            /** Bornée à ce que le serveur accepte. */
            fun de(ouest: Double, sud: Double, est: Double, nord: Double): Emprise? {
                val o = ouest.coerceIn(-180.0, 180.0); val e = est.coerceIn(-180.0, 180.0)
                val s = sud.coerceIn(-90.0, 90.0); val n = nord.coerceIn(-90.0, 90.0)
                return if (o < e && s < n) Emprise(o, s, e, n) else null
            }
        }
    }

    /** Une image de cumul, ou pourquoi il n'y en a pas (`note`). `duree` : celle qui est montrée. */
    class Cumul(
        val image: ImageMeteo?,
        val duree: Int,
        val durees: List<Int>,
        /** Paliers : à partir de tant de mm, telle couleur (#rrggbb). */
        val legende: List<Pair<Double, String>> = emptyList(),
        val note: String? = null,
        /** Cumul attendu : début, fin et heure du calcul. */
        val debut: String? = null, val fin: String? = null, val calcul: String? = null,
    )

    class Resultat(
        val pluie: ImageMeteo? = null,
        val rafales: ImageMeteo? = null,
        /** GeoJSON (FeatureCollection) des cellules ; `nature` vaut `cellule` ou `couloir`. */
        val orages: String? = null,
        val nombreCellules: Int = 0,
        /** GeoJSON des éclairs ; `age_min` sur chacun. */
        val eclairs: String? = null,
        val nombreEclairs: Int = 0,
        /** Attributions des sources lues, à afficher sous la carte. */
        val sources: List<String> = emptyList(),
        /** Ce qui n'a pas pu être lu, en clair. */
        val manques: List<String> = emptyList(),
        val injoignable: Boolean = false,
        /** Pluie de l'heure qui vient à la position du téléphone, avec la couche PLUIE. */
        val pluieIci: PluieAuPoint? = null,
        /** GeoJSON des stations qui mesurent le vent (voir `geojsonDuVent`). */
        val vent: String? = null,
        val stationsVent: Int = 0,
        /** La plus récente mesure de vent. */
        val ventLe: String? = null,
        val cumulTombe: Cumul? = null,
        val cumulAttendu: Cumul? = null,
    )

    private var pluieGardee: ImageMeteo? = null
    private var rafalesGardees: ImageMeteo? = null
    private var cumulGarde: Pair<String, ImageMeteo>? = null

    /** `position` (latitude, longitude) : celle du téléphone, arrondie avant l'envoi. */
    suspend fun lire(couches: Set<Couche>, emprise: Emprise, position: Pair<Double, Double>? = null,
                     heuresTombees: Int = 24, heuresAttendues: Int = 24): Resultat {
        if (couches.isEmpty()) return Resultat()
        val sources = linkedSetOf<String>()
        val manques = mutableListOf<String>()
        var injoignable = false
        fun noter(r: Reponse<*>, quoi: String) {
            if (r is Reponse.Injoignable) injoignable = true
            if (r !is Reponse.Ok) manques += quoi
        }
        fun JsonObject.source() = (this["source"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.let { sources += it }

        var pluie: ImageMeteo? = null
        if (Couche.PLUIE in couches) {
            val r = api.meteo("orages/radar/?lat=${arrondi(emprise.centreLat)}&lon=${arrondi(emprise.centreLon)}")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "pluie du radar") else {
                o.source()
                val heure = o.texte("heure")
                val coins = coins(o["coins"])
                val zone = o.texte("zone") ?: "METROPOLE"
                if (heure != null && coins != null) {
                    pluie = pluieGardee?.takeIf { it.heure == heure }
                        ?: when (val image = api.imageMeteo("orages/radar/image/?heure=${heure.encodeURLParameter()}&zone=${zone.encodeURLParameter()}")) {
                            is Reponse.Ok -> ImageMeteo(image.valeur, coins, heure).also { pluieGardee = it }
                            else -> { noter(image, "image du radar"); null }
                        }
                }
            }
        }

        var pluieIci: PluieAuPoint? = null
        if (position != null && couches.any { it in PLUIES }) {
            // Un serveur plus ancien ne connaît pas l'adresse : la ligne manque, sans avertir.
            val r = api.meteo("pluie-au-point/?lat=${arrondi(position.first)}&lon=${arrondi(position.second)}")
            pluieIci = ((r as? Reponse.Ok)?.valeur as? JsonObject)?.get("point")?.takeIf { it is JsonObject }?.let {
                runCatching { lecteur.decodeFromJsonElement(PluieAuPoint.serializer(), it) }.getOrNull()
            }
        }

        var rafales: ImageMeteo? = null
        if (Couche.RAFALES in couches) {
            val r = api.meteo("rafales-prevues/")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "rafales prévues") else {
                o.source()
                val echeances = (o["echeances"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }.orEmpty()
                val echeance = echeanceEnCours(echeances)
                val coins = coins(o["coins"])
                if (echeance != null && coins != null) {
                    rafales = rafalesGardees?.takeIf { it.heure == echeance }
                        ?: when (val image = api.imageMeteo("rafales-prevues/image/?echeance=${echeance.encodeURLParameter()}")) {
                            is Reponse.Ok -> ImageMeteo(image.valeur, coins, echeance).also { rafalesGardees = it }
                            else -> { noter(image, "image des rafales"); null }
                        }
                }
            }
        }

        var orages: String? = null
        var nombreCellules = 0
        if (Couche.ORAGES in couches) {
            val r = api.meteo("orages/?bbox=${emprise.bbox}")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "orages") else {
                o.source()
                val cellules = (o["cellules"] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }
                nombreCellules = cellules.size
                orages = geojsonDesOrages(cellules)
            }
        }

        var eclairs: String? = null
        var nombreEclairs = 0
        if (Couche.ECLAIRS in couches) {
            val r = api.meteo("foudre/?bbox=${emprise.bbox}&minutes=60")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "éclairs") else {
                o.source()
                val points = (o["features"] as? JsonArray) ?: JsonArray(emptyList())
                nombreEclairs = points.size
                eclairs = buildJsonObject { put("type", "FeatureCollection"); put("features", points) }.toString()
            }
        }

        var vent: String? = null
        var stationsVent = 0
        var ventLe: String? = null
        if (Couche.VENT in couches) {
            val r = api.meteo("observations-meteo/?vent=1&bbox=${emprise.bbox}")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "vent mesuré") else {
                o.source()
                // Une mesure absente n'est jamais un zéro : la station n'apparaît pas.
                val stations = (o["resultats"] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }.filter { it.nombre("vent_kmh") != null }
                stationsVent = stations.size
                ventLe = stations.mapNotNull { it.texte("mesure_le") }.maxOrNull()
                vent = geojsonDuVent(stations)
            }
        }
        var cumulTombe: Cumul? = null
        var cumulAttendu: Cumul? = null
        if (Couche.CUMUL_TOMBE in couches || Couche.CUMUL_ATTENDU in couches) {
            val r = api.meteo("cumuls-pluie/?bbox=${emprise.bbox}")
            val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            if (o == null) noter(r, "cumuls de pluie") else {
                val legende = (o["legende"] as? JsonArray).orEmpty().mapNotNull { p ->
                    val palier = p as? JsonObject ?: return@mapNotNull null
                    (palier.nombre("a_partir_de_mm") ?: return@mapNotNull null) to (palier.texte("couleur") ?: return@mapNotNull null)
                }
                suspend fun image(adresse: String, coins: List<Pair<Double, Double>>, heure: String): ImageMeteo? {
                    cumulGarde?.takeIf { it.first == adresse }?.let { return it.second }
                    return when (val i = api.imageMeteo("cumuls-pluie/image/?$adresse")) {
                        is Reponse.Ok -> ImageMeteo(i.valeur, coins, heure).also { cumulGarde = adresse to it }
                        else -> { noter(i, "image du cumul"); null }
                    }
                }
                if (Couche.CUMUL_TOMBE in couches) (o["tombe"] as? JsonObject)?.let { t ->
                    t.source()
                    val coins = coins(t["coins"])
                    val heure = t.texte("heure")
                    val recues = (t["images"] as? JsonObject)?.nombre("${heuresTombees}h") ?: 0.0
                    val voulues = (t["attendues"] as? JsonObject)?.nombre("${heuresTombees}h") ?: 0.0
                    val perime = (t["perime"] as? JsonPrimitive)?.content == "true"
                    val montrable = coins != null && heure != null && !perime
                    cumulTombe = Cumul(
                        if (montrable) image("tombe=${heuresTombees}h&zone=${(t.texte("zone") ?: "METROPOLE").encodeURLParameter()}&v=${heure!!.encodeURLParameter()}", coins!!, heure) else null,
                        heuresTombees, DUREES_TOMBEES, legende,
                        when {
                            coins == null -> "Pas de radar ici : cumul indisponible."
                            !montrable -> "Radar muet : cumul indisponible."
                            // Cinq minutes par image ; on le dit au-delà de 5 % de trous.
                            recues < voulues * 0.95 -> "Relevés incomplets : ${(kotlin.math.round(recues / 1.2) / 10).toString().replace('.', ',')} h reçues sur $heuresTombees."
                            else -> null
                        })
                }
                if (Couche.CUMUL_ATTENDU in couches) (o["attendu"] as? JsonObject)?.let { a ->
                    a.source()
                    val durees = (a["durees"] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }.filter { it.nombre("heures") != null }
                    val d = durees.lastOrNull { it.nombre("heures")!! <= heuresAttendues } ?: durees.firstOrNull()
                    val coins = coins(a["coins"])
                    val heures = d?.nombre("heures")?.toInt()
                    cumulAttendu = if (d == null || heures == null || coins == null)
                        Cumul(null, heuresAttendues, emptyList(), note = "Prévision indisponible pour le moment.")
                    else {
                        val debut = d.texte("debut").orEmpty()
                        val calcul = a.texte("calcul").orEmpty()
                        Cumul(image("attendu=$heures&v=${"$debut $calcul".encodeURLParameter()}", coins, debut), heures,
                            durees.map { it.nombre("heures")!!.toInt() }, legende, null, debut, d.texte("fin"), calcul)
                    }
                }
            }
        }
        return Resultat(pluie, rafales, orages, nombreCellules, eclairs, nombreEclairs, sources.toList(), manques, injoignable, pluieIci,
            vent, stationsVent, ventLe, cumulTombe, cumulAttendu)
    }

    /** Le quart d'heure en cours : la première échéance qui n'est pas passée de plus de
     * 7 min 30, sinon la dernière disponible. */
    internal fun echeanceEnCours(echeances: List<String>): String? {
        val t = maintenant()
        return echeances.firstOrNull { e -> lireInstant(e)?.let { it >= t - 450_000 } == true } ?: echeances.lastOrNull()
    }

    private fun arrondi(x: Double) = (kotlin.math.round(x * 1000) / 1000).toString()

    companion object {
        private val lecteur = Json { ignoreUnknownKeys = true }

        val DUREES_TOMBEES = listOf(1, 3, 24)
        private val PLUIES = setOf(Couche.PLUIE, Couche.CUMUL_TOMBE, Couche.CUMUL_ATTENDU)

        /** Cocher une couche : un cumul couvre toute la carte avec les couleurs de la pluie, il ne se
         * superpose ni à l'autre cumul, ni au radar, ni aux rafales prévues. */
        fun exclues(couche: Couche): Set<Couche> = when (couche) {
            Couche.CUMUL_TOMBE, Couche.CUMUL_ATTENDU -> PLUIES + Couche.RAFALES - couche
            Couche.PLUIE, Couche.RAFALES -> setOf(Couche.CUMUL_TOMBE, Couche.CUMUL_ATTENDU)
            else -> emptySet()
        }

        private fun JsonObject.texte(cle: String) = (this[cle] as? JsonPrimitive)?.takeIf { it !is JsonNull && it.isString }?.content

        private fun JsonObject.nombre(cle: String) = (this[cle] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.doubleOrNull

        private val POINTS = listOf("nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest")

        /** Un point par station. `force` : la rafale (à défaut le vent moyen), en km/h. `image` :
         * `vent:<force>:<cap>`, où le cap (au plus proche de 10°) est celui où VA le vent, comme sur
         * le site ; `calme` quand il n'y a pas de direction à montrer. */
        internal fun geojsonDuVent(stations: List<JsonObject>): String = buildJsonObject {
            put("type", "FeatureCollection")
            put("features", buildJsonArray {
                for (s in stations) {
                    val moyen = s.nombre("vent_kmh") ?: continue
                    val latitude = s.nombre("latitude") ?: continue
                    val longitude = s.nombre("longitude") ?: continue
                    val rafale = s.nombre("rafale_kmh")
                    val origine = s.nombre("vent_direction")?.takeIf { moyen >= 2 }
                    val force = kotlin.math.round(rafale ?: moyen).toInt()
                    val cap = origine?.let { ((kotlin.math.round((it + 180) / 10).toInt() * 10) % 360).toString() } ?: "calme"
                    val dou = origine?.let { POINTS[kotlin.math.round(it / 45).toInt().mod(8)] }
                        ?.let { if (it[0] in "eo") " d’$it" else " de $it" }.orEmpty()
                    add(buildJsonObject {
                        put("type", "Feature")
                        put("geometry", buildJsonObject {
                            put("type", "Point")
                            put("coordinates", buildJsonArray { add(JsonPrimitive(longitude)); add(JsonPrimitive(latitude)) })
                        })
                        put("properties", buildJsonObject {
                            put("force", force); put("image", "vent:$force:$cap")
                            put("texte", (s.texte("nom") ?: "Station") + (rafale?.let { " : rafale $force km/h, vent moyen" } ?: " : vent moyen") +
                                " ${kotlin.math.round(moyen).toInt()} km/h$dou")
                            put("mesure_le", s.texte("mesure_le").orEmpty())
                        })
                    })
                }
            })
        }.toString()

        /** `[[lon, lat] × 4]`, ou null. */
        internal fun coins(e: JsonElement?): List<Pair<Double, Double>>? {
            val liste = (e as? JsonArray)?.mapNotNull { c ->
                val a = c as? JsonArray ?: return@mapNotNull null
                val lon = (a.getOrNull(0) as? JsonPrimitive)?.doubleOrNull
                val lat = (a.getOrNull(1) as? JsonPrimitive)?.doubleOrNull
                if (lon != null && lat != null) lon to lat else null
            }
            return liste?.takeIf { it.size == 4 }
        }

        /** Les contours (relevés du radar) et les couloirs (nos estimations) en un GeoJSON. */
        internal fun geojsonDesOrages(cellules: List<JsonObject>): String = buildJsonObject {
            put("type", "FeatureCollection")
            put("features", buildJsonArray {
                for (c in cellules) {
                    val releves = c["releves"] as? JsonObject
                    val mmh = (releves?.get("intensite_max_mmh") as? JsonPrimitive)?.doubleOrNull ?: 0.0
                    val libelle = (releves?.get("libelle") as? JsonPrimitive)?.content.orEmpty()
                    (c["couloir"] as? JsonObject)?.let { g ->
                        add(buildJsonObject {
                            put("type", "Feature"); put("geometry", g)
                            put("properties", buildJsonObject { put("nature", "couloir") })
                        })
                    }
                    (c["contour"] as? JsonObject)?.let { g ->
                        add(buildJsonObject {
                            put("type", "Feature"); put("geometry", g)
                            put("properties", buildJsonObject { put("nature", "cellule"); put("mmh", mmh); put("libelle", libelle) })
                        })
                    }
                }
            })
        }.toString()
    }
}
