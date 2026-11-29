package fr.assistacrise.mobile

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import fr.assistacrise.mobile.domaine.Fermeture
import fr.assistacrise.mobile.domaine.Itineraire
import fr.assistacrise.mobile.domaine.OptionsSecours
import fr.assistacrise.mobile.domaine.Point2
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/**
 * Le navigateur hors ligne sur l'émulateur (28/11/2026) : le vrai `Navigateur` de l'application
 * (modèle de configuration embarqué, requête, lecture, choix entre trajets), sur des tuiles
 * Valhalla décompressées dans le dossier privé de l'application :
 *   adb push tuiles.tar /data/local/tmp/
 *   adb shell run-as <application> sh -c 'mkdir files/tuiles-essai && tar xf /data/local/tmp/tuiles.tar -C files/tuiles-essai'
 */
@RunWith(AndroidJUnit4::class)
class NavigateurTest {
    private val bourse = Point2(44.8412, -0.5695)
    private val merignac = Point2(44.8386, -0.6436)

    @Test fun trajetsHorsLigneAvecFermeturesEtModeSecours() = runBlocking {
        val app = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext as Application
        val tuiles = File(app.filesDir, "tuiles-essai")
        assumeTrue("tuiles absentes : voir l'en-tête du test", File(tuiles, "2").isDirectory)
        val nav = app.navigateur

        var debut = System.nanoTime()
        val normal = nav.calculerDans(tuiles, bourse, merignac, emptyList(), null)
        Log.i("EssaiNavigateur", "normal : ${normal.trajet.distanceKm} km, ${normal.trajet.manoeuvres.size} consignes, " +
            "${(System.nanoTime() - debut) / 1_000_000} ms (moteur compris)")
        normal.trajet.manoeuvres.take(4).forEach { Log.i("EssaiNavigateur", "  ${it.instruction} | ${it.avant}") }
        assertTrue(normal.trajet.distanceKm in 4.0..20.0)
        assertTrue(normal.trajet.manoeuvres.last().arrivee)
        assertTrue(normal.trajet.forme.size > 10)

        // Une route coupée validée (PHYSIQUE) au milieu du trajet : elle est contournée.
        val milieu = normal.trajet.forme[normal.trajet.forme.size / 2]
        val coupure = Fermeture("m-1", Fermeture.PHYSIQUE, "Route coupée (essai)",
            anneaux = listOf(Itineraire.cercle(milieu.latitude, milieu.longitude, 60.0)))
        debut = System.nanoTime()
        val evite = nav.calculerDans(tuiles, bourse, merignac, listOf(coupure), null)
        Log.i("EssaiNavigateur", "coupure : ${evite.trajet.distanceKm} km en ${(System.nanoTime() - debut) / 1_000_000} ms")
        assertNotEquals(normal.trajet.forme, evite.trajet.forme)
        assertTrue(Itineraire.traversees(evite.trajet, listOf(coupure)).isEmpty())

        // Un arrêté (ADMINISTRATIF) sur le trajet du mode secours (accès réservés permis, il
        // diffère du trajet normal) : franchi en mode secours, évité sinon.
        val optionsSecours = OptionsSecours(fermetures = true, acces = true)
        val libre = nav.calculerDans(tuiles, bourse, merignac, emptyList(), optionsSecours).trajet
        val surSecours = libre.forme[libre.forme.size / 2]
        val arrete = Fermeture("a-1", Fermeture.ADMINISTRATIF, "Arrêté (essai)",
            anneaux = listOf(Itineraire.cercle(surSecours.latitude, surSecours.longitude, 60.0)))
        val secours = nav.calculerDans(tuiles, bourse, merignac, listOf(arrete), optionsSecours)
        Log.i("EssaiNavigateur", "secours : ${secours.trajet.distanceKm} km, franchit ${secours.traverse.map { it.id }}")
        assertEquals(listOf("a-1"), secours.traverse.map { it.id })
        assertTrue(nav.calculerDans(tuiles, bourse, merignac, listOf(arrete), null).traverse.isEmpty())

        // Un signalement non vérifié (DÉCONSEILLÉ) : évité, le détour étant court.
        val douteux = coupure.copy(id = "r-1", genre = Fermeture.DECONSEILLE, libelle = "Route coupée (radio)")
        val prudent = nav.calculerDans(tuiles, bourse, merignac, listOf(douteux), null)
        Log.i("EssaiNavigateur", "déconseillé : évité=${prudent.deconseillesEvites}, ${prudent.trajet.distanceKm} km")
        assertTrue(prudent.deconseillesEvites)
        assertFalse(prudent.traverse.any { it.id == "r-1" })

        // 29/11/2026 : 200 arrêtés (2 600 sommets, la limite d'origine était 100) et un arrêté hors
        // des tuiles téléchargées (Valhalla 3.9.2 plantait) : le calcul passe quand même.
        val nombreux = (0 until 200).map { k -> Fermeture("a-n$k", Fermeture.ADMINISTRATIF,
            anneaux = listOf(Itineraire.cercle(44.70 + (k / 20) * 0.01, -0.75 + (k % 20) * 0.02, 20.0))) }
        val horsTuiles = Fermeture("a-charente", Fermeture.ADMINISTRATIF, anneaux = listOf(Itineraire.cercle(45.71, 0.05, 25.0)))
        debut = System.nanoTime()
        val charge = nav.calculerDans(tuiles, bourse, merignac, nombreux + horsTuiles, null)
        Log.i("EssaiNavigateur", "201 arrêtés : ${charge.trajet.distanceKm} km en ${(System.nanoTime() - debut) / 1_000_000} ms")
        assertTrue(charge.trajet.distanceKm in 4.0..20.0)

        // Suivi : sur le trajet au départ, hors trajet à 300 m.
        val p = Itineraire.progression(normal.trajet, bourse)
        assertFalse(p.horsTrajet)
        assertTrue(Itineraire.progression(normal.trajet, Point2(bourse.latitude + 0.003, bourse.longitude)).horsTrajet)
    }
}
