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

    // ── Accusé du serveur (12/12/2026) ──────────────────────────────────────────────────────
    // Le serveur qui enregistre une étiquette ⚑ entendue sur un canal y répond « ✓ A-ident »
    // (éventuellement « Assista: ✓ A-ident ») : le téléphone retire l'envoi de sa file.
    // Pendant de messages_terrain.FORMAT_ACCUSE_SERVEUR.

    private val FORMAT_ACCUSE_SERVEUR = Regex("""(?:^|\s)✓\s*A-([0-9a-f]{6})\s*$""")

    fun texteAccuseServeur(ident: String): String = "✓ A-$ident"

    /** L'identifiant accusé par le serveur, ou null si le texte n'est pas un accusé du serveur. */
    fun lireAccuseServeur(texte: String): String? = FORMAT_ACCUSE_SERVEUR.find(texte)?.groupValues?.get(1)

    // ── Annonces de crise sur #ac-crises ────────────────────────────────────────────────────

    const val CANAL_ANNONCES = "#ac-crises"
    /** Côté Meshtastic (04/12/2026) : Fr_EMCOM, le canal d'urgence de la communauté Gaulix, que
     * beaucoup de radios ont déjà (2e canal du QR officiel, clé par défaut « 01 »). Il faut un
     * emplacement : Meshtastic ne sait pas écouter sans. */
    const val CANAL_ANNONCES_MESHTASTIC = "Fr_EMCOM"
    const val CLE_FR_EMCOM_HEX = "01"
    /** Le canal du 03/12 (APK 0.46.2), encore reconnu. */
    const val ANCIEN_CANAL_MESHTASTIC = "accrises"

    /** Le canal d'annonces, de l'un ou l'autre protocole (casse et « # » ignorés). */
    fun estCanalAnnonces(nom: String?): Boolean =
        nom?.trim()?.removePrefix("#")?.lowercase() in
            setOf(CANAL_ANNONCES.removePrefix("#"), CANAL_ANNONCES_MESHTASTIC.lowercase(), ANCIEN_CANAL_MESHTASTIC)

    // ── États d'une crise, émis par le central (03/12/2026) ─────────────────────────────────
    //   ✅ C-7K3Q confirmée · 🔀 C-7K3Q → C-2B9F · #canal · ❌ C-7K3Q rejetée · 🏁 C-7K3Q terminée

    enum class Etat(val emoji: String, val libelle: String) {
        CONFIRMEE("✅", "confirmée par la cellule"), FUSIONNEE("🔀", "fondue dans une autre crise"),
        REJETEE("❌", "rejetée par la cellule"), TERMINEE("🏁", "terminée")
    }

    data class EtatCrise(val etat: Etat, val code: String, val cible: String? = null, val canal: String? = null)

    private val FORMAT_ETAT = Regex(
        """(✅|🔀|❌|🏁)\s*(C-[0-9A-Z]{4})\s*(?:(?:→|->)\s*(C-[0-9A-Z]{4})(?:\s*·\s*(#[^\s·]{1,31}))?|(confirmée|rejetée|terminée))\s*$""")

    /** L'état contenu dans un message (préfixe d'expéditeur toléré), ou null. */
    fun lireEtat(texte: String): EtatCrise? {
        val i = Etat.entries.mapNotNull { e -> texte.indexOf(e.emoji).takeIf { it >= 0 } }.minOrNull() ?: return null
        val m = FORMAT_ETAT.matchEntire(texte.substring(i).trim()) ?: return null
        val g = m.groupValues
        val etat = Etat.entries.first { it.emoji == g[1] }
        if ((etat == Etat.FUSIONNEE) != g[3].isNotEmpty()) return null
        return EtatCrise(etat, g[2], g[3].ifEmpty { null }, g[4].ifEmpty { null })
    }
    private const val ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

    /** `territoire` (02/01/2027) : une crise départementale, régionale ou nationale n'a pas de position. */
    data class Annonce(val code: String, val nom: String, val type: String, val lat: Double?, val lon: Double?, val canal: String?,
                       val territoire: String? = null)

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
        val ou = a.territoire?.ifBlank { null } ?: "${centieme(a.lat ?: 0.0)},${centieme(a.lon ?: 0.0)}"
        return "🆘 ${a.code} · $nom · ${a.type.take(24)} · $ou" + (a.canal?.let { " · $it" } ?: "")
    }

    private val FORMAT_ANNONCE = Regex(
        """🆘\s*(C-[0-9A-Z]{4})\s*·\s*([^·]{1,40}?)\s*·\s*([^·]{1,24}?)\s*·\s*(?:(-?\d{1,2}\.\d{1,3}),(-?\d{1,3}\.\d{1,3})|([^·#\d\s][^·]{0,39}?|\d+ départements))\s*(?:·\s*(#[^\s·]{1,31}))?\s*$""")

    /** L'annonce contenue dans un message (préfixe d'expéditeur toléré), ou null. */
    fun lireAnnonce(texte: String): Annonce? {
        val i = texte.indexOf("🆘").takeIf { it >= 0 } ?: return null
        val m = FORMAT_ANNONCE.matchEntire(texte.substring(i).trim()) ?: return null
        val g = m.groupValues
        return Annonce(g[1], g[2].trim(), g[3].trim(), g[4].toDoubleOrNull(), g[5].toDoubleOrNull(), g[7].ifEmpty { null }, g[6].ifEmpty { null })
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

    /** Un lieu d'une déclaration de crise (CAI, CRM), en degrés. */
    data class Lieu(val lat: Double, val lon: Double)

    /**
     * Déclarer une crise (03/12/2026) : les marqueurs radio (format MeshCore SAR, lus par toutes
     * les applications) — « telle commune : crise déclarée », puis le CAI et le CRM s'ils sont
     * connus. Le code radio permet de les rattacher à la crise.
     */
    fun marqueursDeDeclaration(code: String, commune: String, lieu: Lieu, cai: Lieu? = null, crm: Lieu? = null): List<String> {
        val c = commune.trim().take(30)
        return listOfNotNull(
            MarqueursRadio.ecrire(MarqueursRadio.Marqueur(MarqueursRadio.CRISE, lieu.lat, lieu.lon, "Crise déclarée · $c · $code", couleur = 1)),
            cai?.let { MarqueursRadio.ecrire(MarqueursRadio.Marqueur(MarqueursRadio.CAI, it.lat, it.lon, "CAI · $c · $code", couleur = 4)) },
            crm?.let { MarqueursRadio.ecrire(MarqueursRadio.Marqueur(MarqueursRadio.CRM, it.lat, it.lon, "CRM · $c · $code", couleur = 2)) },
        )
    }

    /** « 44.80512, -0.59 » ou « 44,80512 -0,59 » → un lieu ; null si illisible ou hors bornes. */
    fun lireLieu(texte: String): Lieu? {
        val t = texte.trim()
        val nombres = Regex("""-?\d+(?:[.,]\d+)?""").findAll(t).map { it.value.replace(',', '.') }.toList()
        // « 44,8 -0,5 » : la virgule est décimale ; « 44.8,-0.5 » : la virgule sépare.
        if (nombres.size != 2) return null
        val lat = nombres[0].toDoubleOrNull() ?: return null
        val lon = nombres[1].toDoubleOrNull() ?: return null
        if (lat !in -90.0..90.0 || lon !in -180.0..180.0) return null
        return Lieu(lat, lon)
    }
}
