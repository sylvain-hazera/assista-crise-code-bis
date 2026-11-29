package fr.assistacrise.mobile.domaine

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Navigateur hors ligne (28/11/2026) : requête Valhalla, lecture du trajet, suivi de la position. */
class ItineraireTest {
    private val bourse = Point2(44.8412, -0.5695)
    private val merignac = Point2(44.8386, -0.6436)
    private val physique = Fermeture("m-1", Fermeture.PHYSIQUE, anneaux = listOf(Itineraire.cercle(44.84, -0.60, 25.0)))
    private val arrete = Fermeture("a-1", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(44.84, -0.61, 25.0)))
    private val radio = Fermeture.radio("r-1", "Route coupée (radio)", 44.84, -0.62)

    private fun exclusions(requete: String) =
        Json.parseToJsonElement(requete).jsonObject["exclude_polygons"]?.jsonArray?.size ?: 0

    @Test fun lesFermeturesExcluesSelonLeMode() {
        val toutes = listOf(physique, arrete, radio)
        // Normal : physique + administrative ; les déconseillées seulement si on les évite.
        assertEquals(2, exclusions(Itineraire.requete(bourse, merignac, toutes, eviterDeconseillees = false)))
        assertEquals(3, exclusions(Itineraire.requete(bourse, merignac, toutes, eviterDeconseillees = true)))
        // Secours : l'arrêté ne compte plus, l'obstacle physique toujours.
        val secours = Itineraire.requete(bourse, merignac, toutes, false, OptionsSecours(fermetures = true, acces = true, sensUniques = true))
        assertEquals(1, exclusions(secours))
        val auto = Json.parseToJsonElement(secours).jsonObject["costing_options"]!!.jsonObject["auto"]!!.jsonObject
        assertEquals("true", auto["ignore_oneways"]!!.jsonPrimitive.content)
        assertEquals("true", auto["ignore_access"]!!.jsonPrimitive.content)
        // Sans fermeture, pas de clé du tout ; consignes en français.
        val simple = Json.parseToJsonElement(Itineraire.requete(bourse, merignac, emptyList(), false)).jsonObject
        assertNull(simple["exclude_polygons"])
        assertEquals("fr-FR", simple["directions_options"]!!.jsonObject["language"]!!.jsonPrimitive.content)
    }

    @Test fun polylineDecodee() {
        // L'exemple de référence de l'algorithme, précision 5.
        val p = Itineraire.decoderPolyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5)
        assertEquals(3, p.size)
        assertEquals(38.5, p[0].latitude, 1e-6); assertEquals(-120.2, p[0].longitude, 1e-6)
        assertEquals(43.252, p[2].latitude, 1e-6); assertEquals(-126.453, p[2].longitude, 1e-6)
    }

    private fun reponse(): String {
        // Trois points vers l'est (≈ 80 m chacun), deux consignes.
        val forme = encoder(listOf(Point2(44.84, -0.60), Point2(44.84, -0.599), Point2(44.84, -0.598)))
        return """{"trip":{"summary":{"length":0.16,"time":30},"legs":[{"shape":"$forme","maneuvers":[
            {"type":1,"instruction":"Conduisez vers l'est.","verbal_pre_transition_instruction":"Conduisez vers l'est.","length":0.16,"time":30,"begin_shape_index":0,"end_shape_index":2,"street_names":["Cours d'Albret"]},
            {"type":4,"instruction":"Vous êtes arrivé.","verbal_pre_transition_instruction":"Vous êtes arrivé.","length":0,"time":0,"begin_shape_index":2,"end_shape_index":2}]}]}}"""
    }

    private fun encoder(points: List<Point2>): String {
        val sb = StringBuilder(); var lat0 = 0L; var lon0 = 0L
        fun ecrire(v: Long) { var x = if (v < 0) (v shl 1).inv() else v shl 1
            while (x >= 0x20) { sb.append(((0x20 or (x and 0x1f).toInt()) + 63).toChar()); x = x shr 5 }
            sb.append((x.toInt() + 63).toChar()) }
        for (p in points) {
            val lat = kotlin.math.round(p.latitude * 1e6).toLong(); val lon = kotlin.math.round(p.longitude * 1e6).toLong()
            ecrire(lat - lat0); ecrire(lon - lon0); lat0 = lat; lon0 = lon
        }
        return sb.toString()
    }

    @Test fun trajetLuEtSuivi() {
        val t = Itineraire.lire(reponse())
        assertEquals(3, t.forme.size)
        assertEquals("Cours d'Albret", t.manoeuvres[0].rues.single())
        assertTrue(t.manoeuvres[1].arrivee)
        // Au départ, sur le trajet : prochaine consigne = l'arrivée, à ≈ 160 m.
        val p0 = Itineraire.progression(t, Point2(44.84, -0.60))
        assertFalse(p0.horsTrajet); assertFalse(p0.arrive)
        assertEquals(1, p0.manoeuvre)
        assertTrue(p0.distanceManoeuvreM in 140.0..180.0, "${p0.distanceManoeuvreM}")
        // 150 m au nord du trajet : hors trajet, il faut recalculer.
        assertTrue(Itineraire.progression(t, Point2(44.8414, -0.599)).horsTrajet)
        // Au bout : arrivé.
        assertTrue(Itineraire.progression(t, Point2(44.84, -0.5981), indexPrecedent = 1).arrive)
    }

    @Test fun uneReponseSansTrajetLeDit() {
        val erreur = runCatching { Itineraire.lire("""{"error":"No path could be found for input"}""") }.exceptionOrNull()
        assertEquals("No path could be found for input", erreur?.message)
    }

    @Test fun detourRaisonnablePourEviterUnSignalementNonVerifie() {
        val normal = Trajet(10.0, 600.0, emptyList(), emptyList())
        assertTrue(Itineraire.choisir(normal, Trajet(11.0, 700.0, emptyList(), emptyList())).second)        // +100 s
        assertFalse(Itineraire.choisir(normal, Trajet(20.0, 1200.0, emptyList(), emptyList())).second)      // ×2
        assertFalse(Itineraire.choisir(Trajet(100.0, 6000.0, emptyList(), emptyList()), Trajet(110.0, 7200.0, emptyList(), emptyList())).second) // +20 min
        assertFalse(Itineraire.choisir(normal, null).second)
    }

    @Test fun fermeturesTraverseesEtCouverture() {
        val t = Itineraire.lire(reponse())
        assertEquals(listOf("m-1"), Itineraire.traversees(t, listOf(physique, arrete)).map { it.id })
        val c = CouvertureItineraire("20261128", listOf(ZoneCouverture("Département 33", listOf(-1.3, 44.2, 0.4, 45.6))))
        assertTrue(c.couvre(44.84, -0.58)); assertFalse(c.couvre(48.85, 2.35))
        assertEquals("2/000/753/123.gph", TuileItineraire("2/000/753/123.gph.gz").cheminLocal)
    }

    @Test fun lisible() {
        assertEquals("1,2 km", Itineraire.distanceLisible(1234.0))
        assertEquals("350 m", Itineraire.distanceLisible(340.0))
        assertEquals("40 m", Itineraire.distanceLisible(42.0))
        assertEquals("1 h 05", Itineraire.dureeLisible(3900.0))
        assertEquals("12 min", Itineraire.dureeLisible(720.0))
        assertEquals(20.0, Itineraire.ecartCap(350.0, 10.0), 1e-9)
    }

    @Test fun leContourDesTuilesTelechargees() {
        // Bordeaux : rangée 539, colonne 717 (0,25°), soit -0,75..-0,5 / 44,75..45.
        val une = Itineraire.contourTuiles(listOf("2/000/776/877.gph.gz", "1/048/780.gph.gz", "0/003/015.gph.gz"))
        assertEquals(4, une.size)
        assertTrue(listOf(listOf(-0.75, 44.75), listOf(-0.75, 45.0)) in une)
        assertTrue(listOf(listOf(-0.75, 44.75), listOf(-0.5, 44.75)) in une)
        // Deux voisines d'est en ouest : le côté commun disparaît.
        val deux = Itineraire.contourTuiles(listOf("2/000/776/877.gph.gz", "2/000/776/878.gph.gz"))
        assertEquals(6, deux.size)
        assertFalse(listOf(listOf(-0.5, 44.75), listOf(-0.5, 45.0)) in deux)
    }

    @Test fun seulesLesFermeturesSurLesTuilesEtPresDuTrajet() {
        val bordeaux = Itineraire.tuileNiveau2(-0.58, 44.84)
        assertEquals(776877L, bordeaux)
        assertEquals(bordeaux, Itineraire.idTuile("2/000/776/877.gph"))
        val tuiles = setOf(bordeaux)
        val ici = Fermeture("a-1", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(44.84, -0.60, 25.0)))
        // Hors des tuiles téléchargées (Charente) : Valhalla planterait.
        val ailleurs = Fermeture("a-2", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(45.71, 0.05, 25.0)))
        // À cheval sur une tuile absente (bord ouest à -0,75°).
        val aCheval = Fermeture("a-3", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(44.84, -0.75, 50.0)))
        val gardees = Itineraire.fermeturesUtiles(listOf(ici, ailleurs, aCheval), tuiles, bourse, merignac)
        assertEquals(listOf("a-1"), gardees.map { it.id })
        // Loin du trajet (plus de 15 km), même sur une tuile présente : inutile.
        val loin = Fermeture("a-4", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(44.80, -0.55, 25.0)))
        assertEquals(1, Itineraire.fermeturesUtiles(listOf(loin), tuiles, bourse, merignac).size)
        assertTrue(Itineraire.fermeturesUtiles(listOf(loin), tuiles, Point2(44.99, -0.74), Point2(44.99, -0.73)).isEmpty())
    }
}
