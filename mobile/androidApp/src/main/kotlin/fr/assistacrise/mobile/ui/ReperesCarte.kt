package fr.assistacrise.mobile.ui

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style
import org.maplibre.android.style.expressions.Expression
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory.iconAnchor
import org.maplibre.android.style.layers.PropertyFactory.iconImage
import org.maplibre.android.style.layers.PropertyFactory.iconPadding
import org.maplibre.android.style.layers.PropertyFactory.lineCap
import org.maplibre.android.style.layers.PropertyFactory.lineColor
import org.maplibre.android.style.layers.PropertyFactory.lineJoin
import org.maplibre.android.style.layers.PropertyFactory.lineOpacity
import org.maplibre.android.style.layers.PropertyFactory.lineWidth
import org.maplibre.android.style.layers.PropertyFactory.symbolSortKey
import org.maplibre.android.style.layers.PropertyFactory.visibility
import org.maplibre.android.style.layers.SymbolLayer
import org.maplibre.android.style.sources.GeoJsonSource
import java.net.URI

/**
 * Repères permanents (01/01/2027), les mêmes que sur le site (carte-style.ts) : traits de côte,
 * limites des départements et principales villes, AU-DESSUS de la pluie et des rafales. Les deux
 * fichiers viennent de frontend/public/assets/reperes (build.gradle.kts) : ils sont dans
 * l'application, donc là aussi sans réseau.
 *
 * Nos fonds n'ont pas de police de caractères : chaque nom est une petite image, dessinée
 * seulement quand la carte la réclame.
 */
object ReperesCarte {
    private const val PREFIXE = "ville:"

    fun poser(style: Style, avecVilles: Boolean) {
        style.addSource(GeoJsonSource("reperes-limites", URI("asset://limites.json")))
        val cote = Expression.eq(Expression.get("genre"), "cote")
        fun trait(id: String, couleur: String, opacite: Float, deLoin: Pair<Float, Float>, dePres: Pair<Float, Float>) =
            LineLayer(id, "reperes-limites").withProperties(
                lineColor(couleur), lineOpacity(opacite), lineJoin(Property.LINE_JOIN_ROUND), lineCap(Property.LINE_CAP_ROUND),
                lineWidth(Expression.interpolate(Expression.linear(), Expression.zoom(),
                    Expression.stop(4, Expression.switchCase(cote, Expression.literal(deLoin.first), Expression.literal(deLoin.second))),
                    Expression.stop(10, Expression.switchCase(cote, Expression.literal(dePres.first), Expression.literal(dePres.second))))))
        style.addLayer(trait("reperes-limites-lisere", "#ffffff", 0.65f, 2.2f to 1.4f, 4.5f to 3.5f))
        style.addLayer(trait("reperes-limites", "#1f2937", 0.8f, 1.1f to 0.5f, 2.2f to 1.5f))
        // Le fond téléchargé (Protomaps) porte déjà les noms, au-dessus de la météo.
        if (!avecVilles) return
        style.addSource(GeoJsonSource("reperes-villes", URI("asset://villes.json")))
        // Les plus grandes en dernier : la carte place d'abord le calque du dessus.
        for ((rang, zoom) in listOf(4 to 8.6f, 3 to 7.2f, 2 to 5.6f, 1 to 0f)) {
            style.addLayer(SymbolLayer("reperes-villes-$rang", "reperes-villes").apply {
                minZoom = zoom
                maxZoom = 12.5f
                setFilter(Expression.eq(Expression.get("rang"), Expression.literal(rang)))
                setProperties(
                    visibility(Property.NONE),
                    iconImage(Expression.concat(Expression.literal(PREFIXE), Expression.get("nom"))),
                    iconAnchor(Property.ICON_ANCHOR_TOP), iconPadding(3f), symbolSortKey(Expression.get("ordre")))
            })
        }
    }

    /** Les noms de villes ne se montrent que sous une image météo, qui cache ceux du fond : toujours
     * lisibles, jamais en double. */
    fun montrerVilles(style: Style, visibles: Boolean) {
        for (rang in 1..4) {
            style.getLayer("reperes-villes-$rang")?.setProperties(visibility(if (visibles) Property.VISIBLE else Property.NONE))
        }
    }

    /** À brancher une fois sur la vue : dessine le nom d'une ville quand la carte le réclame. */
    fun fournirLesNoms(vue: MapView, style: () -> Style?) {
        val densite = vue.resources.displayMetrics.density
        vue.addOnStyleImageMissingListener { id ->
            if (id.startsWith(PREFIXE)) style()?.addImage(id, dessiner(id.removePrefix(PREFIXE), densite))
        }
    }

    /** Un point, centré sur la ville, et son nom dessous, cerné de blanc. */
    private fun dessiner(nom: String, densite: Float): Bitmap {
        val encre = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#111827"); textSize = 13f * densite; textAlign = Paint.Align.CENTER
        }
        val halo = Paint(encre).apply {
            color = Color.WHITE; style = Paint.Style.STROKE; strokeWidth = 3f * densite; strokeJoin = Paint.Join.ROUND
        }
        val marge = 3f * densite
        val rayon = 3f * densite
        val largeur = encre.measureText(nom) + 2 * marge
        val hauteur = 2 * marge + 2 * rayon + encre.textSize * 1.25f
        val image = Bitmap.createBitmap(largeur.toInt().coerceAtLeast(1), hauteur.toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
        image.density = (densite * 160).toInt()
        val toile = Canvas(image)
        val x = largeur / 2
        for (pinceau in listOf(halo, encre)) {
            toile.drawCircle(x, marge + rayon, rayon, pinceau)
            toile.drawText(nom, x, marge + 2 * rayon + encre.textSize, pinceau)
        }
        return image
    }
}
