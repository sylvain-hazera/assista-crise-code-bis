package fr.assistacrise.mobile

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.valhalla.valhalla.Valhalla
import org.json.JSONObject
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/**
 * Essai du navigateur hors ligne (28/11/2026) : Valhalla 3.9.2 sur le téléphone, avec la carte
 * d'Aquitaine construite sur le serveur (tuiles.tar copié dans le dossier de l'application).
 * Mesure le temps de calcul, et vérifie qu'une zone exclue et le contresens changent le trajet.
 */
@RunWith(AndroidJUnit4::class)
class EssaiItineraireTest {
    private fun trajet(v: Valhalla, extra: String = "", options: String = ""): JSONObject {
        val requete = """{"locations":[{"lat":44.8412,"lon":-0.5695},{"lat":44.8386,"lon":-0.6436}],
            "costing":"auto","costing_options":{"auto":{$options}},
            "directions_options":{"language":"fr-FR","units":"kilometers"}$extra}"""
        val debut = System.nanoTime()
        val r = JSONObject(v.routeRaw(requete))
        Log.i("EssaiValhalla", "calcul en ${(System.nanoTime() - debut) / 1_000_000} ms")
        return r.getJSONObject("trip")
    }

    private fun km(t: JSONObject) = t.getJSONObject("summary").getDouble("length")
    private fun forme(t: JSONObject) = t.getJSONArray("legs").getJSONObject(0).getString("shape")

    @Test fun trajetHorsLigneAvecExclusionEtContresens() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val dossier = ctx.getExternalFilesDir(null)!!
        val tar = File(dossier, "tuiles.tar")
        val modele = File(dossier, "valhalla.json")
        assumeTrue("carte absente : adb push tuiles.tar et valhalla.json", tar.exists() && modele.exists())
        // La configuration construite sur le serveur, pointée sur la carte du téléphone.
        val config = JSONObject(modele.readText())
        config.getJSONObject("mjolnir").put("tile_extract", tar.absolutePath).put("tile_dir", File(ctx.filesDir, "tuiles").absolutePath)
        val chemin = File(ctx.filesDir, "valhalla-essai.json").apply { writeText(config.toString()) }
        val debut = System.nanoTime()
        Valhalla(chemin.absolutePath).use { v ->
            Log.i("EssaiValhalla", "moteur prêt en ${(System.nanoTime() - debut) / 1_000_000} ms")
            val normal = trajet(v)
            val consignes = normal.getJSONArray("legs").getJSONObject(0).getJSONArray("maneuvers")
            Log.i("EssaiValhalla", "normal : ${km(normal)} km, ${consignes.length()} consignes")
            for (i in 0 until minOf(4, consignes.length())) Log.i("EssaiValhalla", "  " + consignes.getJSONObject(i).getString("instruction"))
            assertTrue(km(normal) in 4.0..20.0)
            // Une « route coupée » : un carré d'environ 600 m autour de la barrière de Mérignac.
            val carre = "[[-0.6150,44.8370],[-0.6070,44.8370],[-0.6070,44.8420],[-0.6150,44.8420],[-0.6150,44.8370]]"
            val evite = trajet(v, extra = ""","exclude_polygons":[$carre]""")
            Log.i("EssaiValhalla", "zone exclue : ${km(evite)} km")
            assertNotEquals(forme(normal), forme(evite))
            // Mode secours : contresens et accès réservés autorisés.
            val secours = trajet(v, options = """"ignore_oneways":true,"ignore_access":true""")
            Log.i("EssaiValhalla", "secours : ${km(secours)} km")
            assertTrue(km(secours) <= km(normal) + 0.01)
        }
    }
}
