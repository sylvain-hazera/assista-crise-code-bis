package fr.assistacrise.mobile

import android.content.Context
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import org.maplibre.android.geometry.LatLng

/**
 * Le territoire de l'instance (19/12/2026, Nouvelle-Calédonie), lu sur GET /api/territoire/
 * (backend/core/territoires.py) et gardé dans les préférences : la carte s'ouvre au bon endroit
 * même hors réseau. La France par défaut.
 */
object Territoire {
    private const val PREFS = "territoire"

    @Volatile var code: String = "FR"; private set
    @Volatile var centre: LatLng = LatLng(46.6, 2.4); private set
    @Volatile var zoom: Double = 4.5; private set
    @Volatile var regionMeshCore: String = "fr"; private set

    val estMetropole: Boolean get() = code == "FR"

    @Volatile private var styleLocal: String? = null

    /** Où le Plan IGN existe (19/12/2026, vérifié tuile par tuile) : la métropole, les
     * départements d'outre-mer, Saint-Pierre-et-Miquelon, Saint-Barthélemy, Saint-Martin. Pas la
     * Polynésie, Wallis-et-Futuna ni la Nouvelle-Calédonie. */
    private val TERRITOIRES_PLAN_IGN = setOf("FR", "971", "972", "973", "974", "976", "975", "977", "978")
    val avecPlanIgn: Boolean get() = code in TERRITOIRES_PLAN_IGN

    /** Sans Plan IGN : le fond du territoire téléchargé sur le téléphone (CartesTerritoire),
     * sinon OpenStreetMap en ligne. */
    val styleCarte: String get() = if (avecPlanIgn) CartesHorsLigne.STYLE else styleLocal ?: CartesHorsLigne.STYLE_OSM

    /** Vrai si la carte montre le fond téléchargé, qui porte déjà les noms de villes. */
    val fondLocal: Boolean get() = !avecPlanIgn && styleLocal != null

    /** À appeler après un téléchargement ou une suppression des cartes du territoire. */
    fun relireStyle(contexte: Context) {
        styleLocal = if (avecPlanIgn) null else CartesTerritoire.styleLocal(contexte, code)
    }

    fun charger(contexte: Context) {
        val p = contexte.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        code = p.getString("code", "FR") ?: "FR"
        centre = LatLng(p.getFloat("lat", 46.6f).toDouble(), p.getFloat("lon", 2.4f).toDouble())
        zoom = p.getFloat("zoom", 4.5f).toDouble()
        regionMeshCore = p.getString("region_meshcore", "fr") ?: "fr"
        relireStyle(contexte)
    }

    fun retenir(contexte: Context, o: JsonObject) {
        val c = o["code"]?.jsonPrimitive?.content ?: return
        val centreJson = runCatching { o["centre"]!!.jsonArray }.getOrNull()
        val lat = centreJson?.getOrNull(0)?.jsonPrimitive?.doubleOrNull ?: return
        val lon = centreJson.getOrNull(1)?.jsonPrimitive?.doubleOrNull ?: return
        // Le zoom du site (5 pour la France) vaut un demi-cran de moins dans MapLibre Android.
        val z = (o["zoom"]?.jsonPrimitive?.doubleOrNull ?: 5.0) - 0.5
        val region = o["region_meshcore"]?.jsonPrimitive?.content ?: "fr"
        contexte.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("code", c).putFloat("lat", lat.toFloat()).putFloat("lon", lon.toFloat())
            .putFloat("zoom", z.toFloat()).putString("region_meshcore", region).apply()
        code = c; centre = LatLng(lat, lon); zoom = z; regionMeshCore = region
        relireStyle(contexte)
    }
}
