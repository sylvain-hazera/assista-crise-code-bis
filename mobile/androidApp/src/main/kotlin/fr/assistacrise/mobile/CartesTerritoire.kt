package fr.assistacrise.mobile

import android.content.Context
import fr.assistacrise.mobile.donnees.ClientApi
import fr.assistacrise.mobile.donnees.Reponse
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipInputStream

/**
 * Les cartes hors ligne d'un territoire hors métropole (19/12/2026, Nouvelle-Calédonie).
 *
 * Le Plan IGN ne couvre pas la Nouvelle-Calédonie et le serveur public d'OpenStreetMap interdit
 * le téléchargement en masse : le serveur construit le fond vectoriel du territoire entier (un
 * fichier PMTiles de ~24 Mo, OpenStreetMap par Protomaps) et ses polices (backend/core/
 * cartes_territoire.py). Le téléphone les télécharge d'un bloc, vérifie leur empreinte, et la
 * carte se dessine ensuite sans réseau, partout sur le territoire, à tous les zooms.
 *
 * Rangement : filesDir/cartes/<territoire>/<version>/{tuiles.pmtiles, assets/, style.json}.
 */
object CartesTerritoire {
    private const val PREFS = "cartes-territoire"

    /** Le style local du territoire, s'il a été téléchargé (« file://…/style.json »), ou null. */
    fun styleLocal(contexte: Context, territoire: String): String? {
        val version = contexte.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(territoire, null) ?: return null
        val style = File(dossier(contexte, territoire, version), "style.json")
        return if (style.isFile) "file://${style.absolutePath}" else null
    }

    /** Taille sur le téléphone, pour l'écran des cartes embarquées. */
    fun octets(contexte: Context, territoire: String): Long =
        File(contexte.filesDir, "cartes/$territoire").walkTopDown().filter { it.isFile }.sumOf { it.length() }

    private fun dossier(contexte: Context, territoire: String, version: String) =
        File(contexte.filesDir, "cartes/$territoire/$version")

    /** Télécharge la version courante du territoire si elle manque. Rend un message d'erreur, ou
     * null si tout va bien. `progres(faits, attendus)` en octets. */
    suspend fun telecharger(contexte: Context, api: ClientApi, territoire: String,
                            progres: (Long, Long) -> Unit): String? {
        val manifeste = when (val r = api.cartesTerritoire(territoire)) {
            is Reponse.Ok -> r.valeur
            is Reponse.Refus -> return if (r.code == 404) "Les cartes de ce territoire ne sont pas encore prêtes sur le serveur." else r.message
            is Reponse.Injoignable -> return r.message
        }
        val version = manifeste["version"]?.jsonPrimitive?.content ?: return "Réponse du serveur illisible."
        // La version sert de nom de dossier : une date (AAAAMMJJ, parfois suivie d'un rang), rien d'autre.
        if (!Regex("^[0-9]{8}(-[0-9]{1,4})?$").matches(version)) return "Réponse du serveur illisible."
        val fichiers = manifeste["fichiers"]?.jsonObject ?: return "Réponse du serveur illisible."
        val adresses = manifeste["adresses"]?.jsonObject ?: return "Réponse du serveur illisible."
        if (styleLocal(contexte, territoire)?.contains("/$version/") == true) return null

        val attendus = fichiers.values.sumOf { (it as? JsonObject)?.get("octets")?.jsonPrimitive?.longOrNull ?: 0L }
        val cible = dossier(contexte, territoire, version).apply { deleteRecursively(); mkdirs() }
        var faits = 0L
        progres(0, attendus)
        for (nom in listOf("tuiles.pmtiles", "assets.zip")) {
            val infos = fichiers[nom] as? JsonObject ?: return "Fichier $nom absent de l'inventaire."
            val chemin = adresses[nom]?.jsonPrimitive?.content ?: return "Adresse de $nom absente."
            val octets = when (val r = api.fichierCartesTerritoire(chemin)) {
                is Reponse.Ok -> r.valeur
                is Reponse.Refus -> return r.message
                is Reponse.Injoignable -> return r.message
            }
            val attendu = infos["sha256"]?.jsonPrimitive?.content
            if (attendu != null && empreinte(octets) != attendu) {
                cible.deleteRecursively()
                return "Le fichier $nom est arrivé abîmé : relancez le téléchargement."
            }
            if (nom == "assets.zip") decompresser(octets, File(cible, "assets")) else File(cible, nom).writeBytes(octets)
            faits += octets.size
            progres(faits, attendus)
        }
        // Le style de l'appli, pointé sur les fichiers du téléphone.
        val modele = contexte.assets.open("style-protomaps.json").bufferedReader().use { it.readText() }
        File(cible, "style.json").writeText(modele
            .replace("@TUILES@", "file://${File(cible, "tuiles.pmtiles").absolutePath}")
            .replace("@ASSETS@", "file://${File(cible, "assets").absolutePath}"))
        contexte.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(territoire, version).apply()
        // Ménage : les versions précédentes.
        File(contexte.filesDir, "cartes/$territoire").listFiles()?.filter { it.name != version }?.forEach { it.deleteRecursively() }
        return null
    }

    fun supprimer(contexte: Context, territoire: String) {
        contexte.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove(territoire).apply()
        File(contexte.filesDir, "cartes/$territoire").deleteRecursively()
    }

    private fun empreinte(octets: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(octets).joinToString("") { "%02x".format(it) }

    /** Décompresse sans jamais sortir du dossier (noms en « ../ » refusés). */
    internal fun decompresser(octets: ByteArray, dossier: File) {
        val racine = dossier.canonicalFile.apply { mkdirs() }
        ZipInputStream(octets.inputStream()).use { zip ->
            while (true) {
                val entree = zip.nextEntry ?: break
                val sortie = File(racine, entree.name).canonicalFile
                require(sortie.path.startsWith(racine.path + File.separator)) { "Archive invalide." }
                if (entree.isDirectory) sortie.mkdirs()
                else { sortie.parentFile?.mkdirs(); sortie.outputStream().use { zip.copyTo(it) } }
            }
        }
    }
}
