package fr.assistacrise.mobile

import fr.assistacrise.mobile.domaine.CouvertureItineraire
import fr.assistacrise.mobile.domaine.FermeturesItineraire
import fr.assistacrise.mobile.domaine.ItineraireInstalle
import fr.assistacrise.mobile.domaine.TraceSecours
import fr.assistacrise.mobile.donnees.Reponse
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import java.io.File
import java.util.zip.GZIPInputStream

/**
 * Les cartes d'itinéraire du navigateur hors ligne (28/11/2026) : le département où l'on se
 * trouve, plus la zone de ses crises et manifestations, plus 30 km (backend/core/itineraire.py).
 *
 * Les tuiles (données OpenStreetMap publiques) sont rangées décompressées dans
 * `files/itineraire/<version>/`, là où Valhalla les cherche. La couverture (noms des crises) et
 * les fermetures (signalements) vont dans le magasin chiffré : rien de personnel en clair.
 * Une nouvelle version se télécharge entière à côté de l'ancienne, puis la remplace d'un coup.
 */
class DepotItineraire(private val app: Application) {

    data class Etat(
        /** La version dont toutes les tuiles sont là (null : pas de carte d'itinéraire). */
        val version: String? = null,
        val couverture: CouvertureItineraire? = null,
        /** Téléchargement en cours : (octets reçus, octets attendus). */
        val telechargement: Pair<Long, Long>? = null,
        val erreur: String? = null,
        val fermetures: FermeturesItineraire? = null,
        /** Heure (ms) de la dernière lecture des fermetures. */
        val fermeturesLuesMs: Long? = null,
    ) {
        val pret: Boolean get() = version != null && couverture != null
    }

    private val json = Json { ignoreUnknownKeys = true }
    private val portee = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val verrou = Mutex()
    private val _etat = MutableStateFlow(Etat())
    val etat: StateFlow<Etat> = _etat
    val dossier: File get() = File(app.filesDir, "itineraire")

    suspend fun restaurer() {
        val installee = app.magasin.lire(CLE_COUVERTURE)?.let { runCatching { json.decodeFromString(ItineraireInstalle.serializer(), it) }.getOrNull() }
        val fermetures = app.magasin.lire(CLE_FERMETURES)?.let { runCatching { json.decodeFromString(FermeturesItineraire.serializer(), it) }.getOrNull() }
        val luesMs = app.magasin.lire(CLE_FERMETURES_MS)?.toLongOrNull()
        val version = installee?.version?.takeIf { File(dossier, it).isDirectory }
        _etat.value = Etat(version = version, couverture = if (version != null) installee?.couverture else null,
            fermetures = fermetures, fermeturesLuesMs = luesMs)
    }

    /** Le dossier de tuiles de la version installée, pour Valhalla. */
    fun dossierTuiles(): File? = _etat.value.version?.let { File(dossier, it) }?.takeIf { it.isDirectory }

    /**
     * Télécharge (ou complète) la couverture pour cette position. Les tuiles déjà présentes ne
     * repartent pas. Rend un message d'erreur, ou null.
     */
    fun telecharger(latitude: Double, longitude: Double) {
        portee.launch {
            verrou.withLock {
                _etat.value = _etat.value.copy(erreur = null, telechargement = 0L to 0L)
                val couverture = when (val r = app.api.couvertureItineraire(latitude, longitude)) {
                    is Reponse.Ok -> r.valeur
                    is Reponse.Refus -> { echec(r.message); return@withLock }
                    is Reponse.Injoignable -> { echec("Pas de réseau, ou cartes pas encore construites sur le serveur : ${r.message}"); return@withLock }
                }
                val cible = File(dossier, couverture.version)
                val manquantes = couverture.tuiles.filter { !File(cible, it.cheminLocal).isFile }
                val total = manquantes.sumOf { it.taille }
                var recu = 0L
                _etat.value = _etat.value.copy(telechargement = 0L to total)
                for (t in manquantes) {
                    when (val r = app.api.tuileItineraire(couverture.version, t.chemin)) {
                        is Reponse.Ok -> withContext(Dispatchers.IO) {
                            val fichier = File(cible, t.cheminLocal)
                            fichier.parentFile?.mkdirs()
                            val provisoire = File(fichier.path + ".part")
                            GZIPInputStream(r.valeur.inputStream()).use { entree -> provisoire.outputStream().use { entree.copyTo(it) } }
                            if (!provisoire.renameTo(fichier)) error("Écriture impossible : ${fichier.name}")
                        }
                        is Reponse.Refus -> { echec(r.message); return@withLock }
                        is Reponse.Injoignable -> { echec("Téléchargement interrompu (réseau). Relancez : les cartes déjà reçues sont gardées."); return@withLock }
                    }
                    recu += t.taille
                    _etat.value = _etat.value.copy(telechargement = recu to total)
                }
                // Tout est là : on bascule, puis on retire les anciennes versions.
                app.magasin.ecrire(CLE_COUVERTURE, json.encodeToString(ItineraireInstalle.serializer(), ItineraireInstalle(couverture.version, couverture)))
                dossier.listFiles()?.filter { it.isDirectory && it.name != couverture.version }?.forEach { it.deleteRecursively() }
                _etat.value = _etat.value.copy(version = couverture.version, couverture = couverture, telechargement = null, erreur = null)
                rafraichirFermeturesMaintenant()
                envoyerTraces()
            }
        }
    }

    private fun echec(message: String) { _etat.value = _etat.value.copy(telechargement = null, erreur = message) }

    /** Relit les fermetures des zones couvertes (quand le réseau le permet). */
    fun rafraichirFermetures() { portee.launch { rafraichirFermeturesMaintenant(); envoyerTraces() } }

    private suspend fun rafraichirFermeturesMaintenant() {
        val zones = _etat.value.couverture?.zones ?: return
        val toutes = LinkedHashMap<String, fr.assistacrise.mobile.domaine.Fermeture>()
        var releve: String? = null
        for (z in zones) {
            when (val r = app.api.fermeturesItineraire(z.cadre)) {
                is Reponse.Ok -> { releve = r.valeur.releveLe; r.valeur.fermetures.forEach { toutes[it.id] = it } }
                else -> return                         // pas de réseau : on garde les dernières connues
            }
        }
        val f = FermeturesItineraire(releve, toutes.values.toList())
        val maintenant = System.currentTimeMillis()
        app.magasin.ecrire(CLE_FERMETURES, json.encodeToString(FermeturesItineraire.serializer(), f))
        app.magasin.ecrire(CLE_FERMETURES_MS, maintenant.toString())
        _etat.value = _etat.value.copy(fermetures = f, fermeturesLuesMs = maintenant)
    }

    // --- Traces du mode véhicule de secours : envoyées dès qu'il y a du réseau -----------------

    fun tracerSecours(t: TraceSecours) {
        portee.launch {
            val attente = lireTraces() + t
            app.magasin.ecrire(CLE_TRACES, json.encodeToString(ListSerializer(TraceSecours.serializer()), attente.takeLast(50)))
            envoyerTraces()
        }
    }

    private suspend fun lireTraces(): List<TraceSecours> =
        app.magasin.lire(CLE_TRACES)?.let { runCatching { json.decodeFromString(ListSerializer(TraceSecours.serializer()), it) }.getOrNull() } ?: emptyList()

    private suspend fun envoyerTraces() {
        val attente = lireTraces()
        if (attente.isEmpty()) return
        val restantes = attente.filter { t ->
            app.api.tracerSecours(t.destination, t.options, t.crise, t.calculeLe) is Reponse.Injoignable
        }
        app.magasin.ecrire(CLE_TRACES, json.encodeToString(ListSerializer(TraceSecours.serializer()), restantes))
    }

    /** À la déconnexion : les cartes (publiques) restent, ce qui est personnel s'efface. */
    suspend fun oublier() {
        app.magasin.effacer(CLE_FERMETURES); app.magasin.effacer(CLE_TRACES)
        _etat.value = _etat.value.copy(fermetures = null, fermeturesLuesMs = null)
    }

    companion object {
        private const val CLE_COUVERTURE = "itineraire-couverture"
        private const val CLE_FERMETURES = "itineraire-fermetures"
        private const val CLE_FERMETURES_MS = "itineraire-fermetures-ms"
        private const val CLE_TRACES = "itineraire-secours-attente"
    }
}
