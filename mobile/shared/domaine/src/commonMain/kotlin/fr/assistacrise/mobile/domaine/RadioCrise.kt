package fr.assistacrise.mobile.domaine

import kotlin.math.roundToLong
import kotlin.random.Random

/**
 * Bouton « Reçu » et annonces de crise sur la radio (03/12/2026), pendants de
 * backend/core/accuses_radio.py et backend/core/crises_radio.py : mêmes formats, pour que le
 * serveur, la tablette et l'application se comprennent même sans data.
 */
object RadioCrise {

    // ── Reçu ────────────────────────────────────────────────────────────────────────────────

    /** Référence d'une trame de canal : 4 hex de SHA-256(horodatage 4 LE + « Expéditeur: texte »),
     * soit les 4 premiers caractères de la `cle_radio` du pont. Tout récepteur sait la calculer. */
    fun reference(horodatage: Long, ligne: String): String {
        val ts = ByteArray(4) { ((horodatage shr (8 * it)) and 0xff).toByte() }
        return sha256(ts + ligne.encodeToByteArray()).copyOf(2).joinToString("") { (it.toInt() and 0xff).toString(16).padStart(2, '0') }
    }

    fun texteAccuse(reference: String): String = "✓ R-$reference"

    private val FORMAT_ACCUSE = Regex("""^\s*(?:([^:\n]{1,32}):\s*)?✓\s*R-([0-9a-fA-F]{4})\s*$""")

    /** (nom radio ou null, référence) si le texte est un accusé. */
    fun lireAccuse(texte: String): Pair<String?, String>? =
        FORMAT_ACCUSE.matchEntire(texte)?.let { m -> m.groupValues[1].trim().ifEmpty { null } to m.groupValues[2].lowercase() }

    // ── Annonces de crise sur #ac-crises ────────────────────────────────────────────────────

    const val CANAL_ANNONCES = "#ac-crises"
    private const val ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

    data class Annonce(val code: String, val nom: String, val type: String, val lat: Double, val lon: Double, val canal: String?)

    fun nouveauCode(aleas: Random = Random.Default): String = "C-" + (1..4).map { ALPHABET[aleas.nextInt(ALPHABET.length)] }.joinToString("")

    private fun centieme(x: Double): String {
        val n = (x * 100).roundToLong()
        val signe = if (n < 0) "-" else ""
        val a = kotlin.math.abs(n)
        return "$signe${a / 100}.${(a % 100).toString().padStart(2, '0')}"
    }

    /** « 🆘 C-7K3Q · Feu de cuve · Incendie · 44.81,-0.58 · #ac-33-crise-talence ». */
    fun texteAnnonce(a: Annonce): String {
        val nom = a.nom.replace(Regex("[·\n]"), " ").trim().take(40).ifEmpty { "Crise" }
        return "🆘 ${a.code} · $nom · ${a.type.take(24)} · ${centieme(a.lat)},${centieme(a.lon)}" + (a.canal?.let { " · $it" } ?: "")
    }

    private val FORMAT_ANNONCE = Regex(
        """🆘\s*(C-[0-9A-Z]{4})\s*·\s*([^·]{1,40}?)\s*·\s*([^·]{1,24}?)\s*·\s*(-?\d{1,2}\.\d{1,3}),(-?\d{1,3}\.\d{1,3})\s*(?:·\s*(#[^\s·]{1,31}))?\s*$""")

    /** L'annonce contenue dans un message (préfixe d'expéditeur toléré), ou null. */
    fun lireAnnonce(texte: String): Annonce? {
        val i = texte.indexOf("🆘").takeIf { it >= 0 } ?: return null
        val m = FORMAT_ANNONCE.matchEntire(texte.substring(i).trim()) ?: return null
        val g = m.groupValues
        return Annonce(g[1], g[2].trim(), g[3].trim(), g[4].toDouble(), g[5].toDouble(), g[6].ifEmpty { null })
    }

    /** Canal MeshCore d'une crise créée hors ligne : « #ac-<dép>-crise-<commune> » (31 octets au plus). */
    fun canalDeCrise(departement: String, commune: String): String {
        val propre = commune.lowercase().map { c ->
            when (c) { in 'a'..'z', in '0'..'9' -> c; 'à', 'â', 'ä' -> 'a'; 'é', 'è', 'ê', 'ë' -> 'e'; 'î', 'ï' -> 'i'
                'ô', 'ö' -> 'o'; 'ù', 'û', 'ü' -> 'u'; 'ç' -> 'c'; else -> '-' }
        }.joinToString("").replace(Regex("-+"), "-").trim('-').ifEmpty { "locale" }
        val dep = departement.lowercase().filter { it.isLetterOrDigit() }.ifEmpty { "fr" }
        return "#ac-$dep-crise-$propre".take(31).trimEnd('-')
    }

    /** Distance approchée (km) entre deux points : assez pour classer des crises voisines. */
    fun distanceKm(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        val r = 6371.0
        val dLat = (lat2 - lat1) * kotlin.math.PI / 180
        val dLon = (lon2 - lon1) * kotlin.math.PI / 180
        val a = kotlin.math.sin(dLat / 2).let { it * it } +
            kotlin.math.cos(lat1 * kotlin.math.PI / 180) * kotlin.math.cos(lat2 * kotlin.math.PI / 180) * kotlin.math.sin(dLon / 2).let { it * it }
        return 2 * r * kotlin.math.asin(kotlin.math.sqrt(a))
    }
}
