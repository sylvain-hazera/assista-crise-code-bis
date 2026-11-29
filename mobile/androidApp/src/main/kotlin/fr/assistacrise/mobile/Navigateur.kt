package fr.assistacrise.mobile

import android.speech.tts.TextToSpeech
import com.valhalla.valhalla.Valhalla
import fr.assistacrise.mobile.domaine.Fermeture
import fr.assistacrise.mobile.domaine.Itineraire
import fr.assistacrise.mobile.domaine.OptionsSecours
import fr.assistacrise.mobile.domaine.Point2
import fr.assistacrise.mobile.domaine.Trajet
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.Locale

/**
 * Le calcul des trajets sur le téléphone (28/11/2026) : Valhalla 3.9.2 (valhalla-mobile, MIT),
 * sur les tuiles de `DepotItineraire`. Un seul moteur à la fois, gardé tant que la version des
 * cartes ne change pas : le construire coûte quelques centaines de millisecondes.
 */
class Navigateur(private val app: Application) {

    /** Un trajet, ce qu'il évite et ce qu'il franchit. */
    data class Resultat(val trajet: Trajet, val deconseillesEvites: Boolean, val traverse: List<Fermeture>, val secours: OptionsSecours?)

    private val verrou = Mutex()
    private var moteur: Valhalla? = null
    private var versionMoteur: String? = null
    /** Les tuiles de niveau 2 présentes dans le dossier du moteur (voir Itineraire.fermeturesUtiles). */
    private var tuilesMoteur: Set<Long> = emptySet()

    private fun moteurPour(dossierTuiles: File): Valhalla {
        val version = dossierTuiles.absolutePath
        moteur?.let { if (versionMoteur == version) return it }
        moteur?.close()
        // La configuration construite avec les cartes (assets/valhalla-modele.json), pointée sur
        // le dossier des tuiles de ce téléphone.
        val modele = app.assets.open("valhalla-modele.json").bufferedReader().use { it.readText() }
        val config = JSONObject(modele)
        config.getJSONObject("mjolnir").put("tile_dir", dossierTuiles.absolutePath)
        val fichier = File(app.filesDir, "valhalla.json").apply { writeText(config.toString()) }
        tuilesMoteur = File(dossierTuiles, "2").walkTopDown().filter { it.isFile && it.name.endsWith(".gph") }
            .mapNotNull { Itineraire.idTuile(it.relativeTo(dossierTuiles).invariantSeparatorsPath) }.toSet()
        return Valhalla(fichier.absolutePath).also { moteur = it; versionMoteur = version }
    }

    /**
     * Calcule le trajet. Les fermetures déconseillées sont évitées si le détour reste raisonnable
     * (Itineraire.choisir). Lève une exception lisible si aucun trajet n'existe.
     */
    suspend fun calculer(depart: Point2, arrivee: Point2, fermetures: List<Fermeture>, secours: OptionsSecours?,
                         cap: Double? = null): Resultat =
        calculerDans(app.itineraire.dossierTuiles() ?: error("Pas de carte d'itinéraire sur ce téléphone."), depart, arrivee, fermetures, secours, cap)

    /** Le calcul sur un dossier de tuiles donné (aussi l'essai instrumenté sur l'émulateur). */
    suspend fun calculerDans(dossier: File, depart: Point2, arrivee: Point2, toutes: List<Fermeture>, secours: OptionsSecours?,
                             cap: Double? = null): Resultat = withContext(Dispatchers.Default) {
        verrou.withLock {
            val v = moteurPour(dossier)
            val fermetures = Itineraire.fermeturesUtiles(toutes, tuilesMoteur, depart, arrivee)
            fun trajet(eviter: Boolean): Trajet = Itineraire.lire(v.routeRaw(Itineraire.requete(depart, arrivee, fermetures, eviter, secours, cap)))
            val normal = try { trajet(false) } catch (e: Exception) {
                throw IllegalStateException("Aucun trajet par la route : départ ou arrivée hors des cartes téléchargées, ou tous les passages sont fermés." +
                    (e.message?.takeIf { it.isNotBlank() }?.let { " (moteur : ${it.take(160)})" } ?: ""), e)
            }
            val deconseillees = fermetures.filter { it.deconseillee }
            val (retenu, evites) = if (deconseillees.isEmpty()) normal to false
                else Itineraire.choisir(normal, runCatching { trajet(true) }.getOrNull())
            // Ce que le trajet franchit malgré tout : déconseillées non évitées, et en mode secours
            // les fermetures administratives qu'il ignore.
            val franchissables = fermetures.filter { (it.deconseillee && !evites) || (it.administrative && secours?.fermetures == true) }
            val traverse = Itineraire.traversees(retenu, franchissables)
            Resultat(retenu.copy(traverse = traverse), evites, traverse, secours)
        }
    }

    fun fermer() { moteur?.close(); moteur = null; versionMoteur = null }
}

/** Les annonces vocales du guidage, en français, avec la voix du téléphone. */
class Annonces(app: android.content.Context) {
    @Volatile private var pret = false
    private lateinit var voix: TextToSpeech

    init {
        // La langue se choisit une fois le moteur vocal prêt (rappel asynchrone).
        voix = TextToSpeech(app) { statut ->
            if (statut == TextToSpeech.SUCCESS) { voix.language = Locale.FRANCE; pret = true }
        }
    }

    fun dire(texte: String) {
        if (pret && texte.isNotBlank()) voix.speak(texte, TextToSpeech.QUEUE_FLUSH, null, texte.hashCode().toString())
    }

    fun arreter() { voix.stop(); voix.shutdown() }
}
