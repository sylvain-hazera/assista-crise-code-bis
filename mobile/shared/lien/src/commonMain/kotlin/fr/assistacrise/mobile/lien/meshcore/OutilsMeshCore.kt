package fr.assistacrise.mobile.lien.meshcore

import fr.assistacrise.mobile.domaine.sha256
import fr.assistacrise.mobile.lien.depuisHex
import fr.assistacrise.mobile.lien.enHex
import fr.assistacrise.mobile.lien.poserU32
import fr.assistacrise.mobile.lien.u32

/** Déchiffre un bloc AES-128 en mode ECB (16 octets). Fourni par la plate-forme (javax.crypto sur
 * Android) : le code commun n'embarque pas d'AES. */
fun interface AesEcb {
    fun dechiffrer(cle: ByteArray, bloc: ByteArray): ByteArray
}

/** Chiffre un bloc AES-128 ECB (16 octets) : pour construire un paquet de canal soi-même
 * (03/12/2026, émission brute). Fourni par la plate-forme, comme `AesEcb`. */
fun interface AesEcbChiffre {
    fun chiffrer(cle: ByteArray, bloc: ByteArray): ByteArray
}

/** HMAC-SHA256 (RFC 2104), sur le SHA-256 commun. */
fun hmacSha256(cle: ByteArray, message: ByteArray): ByteArray {
    val bloc = 64
    var k = if (cle.size > bloc) sha256(cle) else cle
    k = k.copyOf(bloc)
    val ipad = ByteArray(bloc) { (k[it].toInt() xor 0x36).toByte() }
    val opad = ByteArray(bloc) { (k[it].toInt() xor 0x5c).toByte() }
    return sha256(opad + sha256(ipad + message))
}

/**
 * Les petites fonctions des applications MeshCore (28/11/2026), d'après le firmware
 * (meshcore-dev/MeshCore : examples/companion_radio/MyMesh.cpp, src/helpers/BaseChatMesh.cpp,
 * src/Utils.cpp, src/helpers/SensorManager.h) et la bibliothèque CayenneLPP 1.6.1 qu'il utilise.
 */
object OutilsMeshCore {
    object Cmd {
        const val GET_CONTACT_BY_KEY = 30
        const val SEND_TELEMETRY_REQ = 39
        const val SEND_PATH_DISCOVERY_REQ = 52
        const val GET_STATS = 56
        const val SET_AUTOADD_CONFIG = 58
        const val GET_AUTOADD_CONFIG = 59
    }

    object Rep {
        const val STATS = 24
        const val AUTOADD_CONFIG = 25
        /** Un contact connu s'est annoncé de nouveau : clé (32). */
        const val ADVERT = 0x80
        /** Le chemin vers un contact a changé : clé (32). */
        const val PATH_UPDATED = 0x81
        const val TELEMETRY_RESPONSE = 0x8B
        const val PATH_DISCOVERY_RESPONSE = 0x8D
        /** Carnet plein : le plus ancien contact (non favori) a été remplacé — clé (32). */
        const val CONTACT_DELETED = 0x8F
        /** Carnet plein, rien n'a pu être remplacé. */
        const val CONTACTS_FULL = 0x90
    }

    // ── Contacts ──────────────────────────────────────────────────────────────────────────

    fun contactParCle(pubkeyHex: String): ByteArray = byteArrayOf(Cmd.GET_CONTACT_BY_KEY.toByte()) + pubkeyHex.depuisHex().copyOf(32)

    /** La clé (32 octets) que portent ADVERT, PATH_UPDATED et CONTACT_DELETED. */
    fun lireCle(t: ByteArray): String? = if (t.size >= 33) t.copyOfRange(1, 33).enHex() else null

    /** `CMD_ADD_UPDATE_CONTACT` : clé, type, drapeaux (bit 0 = favori), longueur et chemin (64),
     * nom (32), dernière annonce, latitude et longitude (micro-degrés). */
    fun ecrireContact(c: AdminMeshCore.Contact, drapeaux: Int = c.drapeaux): ByteArray {
        val t = ByteArray(1 + 32 + 3 + 64 + 32 + 12)
        t[0] = AdminMeshCore.Cmd.ADD_UPDATE_CONTACT.toByte()
        c.pubkeyHex.depuisHex().copyOf(32).copyInto(t, 1)
        t[33] = c.type.toByte()
        t[34] = drapeaux.toByte()
        t[35] = (if (c.longueurChemin < 0) 0xff else ((c.largeurChemin - 1).coerceIn(0, 3) shl 6) or (c.longueurChemin and 0x3f)).toByte()
        c.chemin.copyOf(minOf(c.chemin.size, 64)).copyInto(t, 36)
        c.nom.encodeToByteArray().copyOf(31).copyInto(t, 100)
        t.poserU32(132, c.derniereAnnonce)
        t.poserU32(136, kotlin.math.round(c.latitude * 1e6).toLong() and 0xffffffffL)
        t.poserU32(140, kotlin.math.round(c.longitude * 1e6).toLong() and 0xffffffffL)
        return t
    }

    const val FAVORI = 0x01
    fun estFavori(c: AdminMeshCore.Contact) = c.drapeaux and FAVORI != 0

    /** Ajout automatique des contacts (`autoadd_config`) : bit 0 remplacer le plus ancien non
     * favori quand le carnet est plein ; bits 1 à 4 compagnons, répéteurs, salons, capteurs. Les
     * types ne comptent qu'en ajout manuel (sinon tout est ajouté). */
    data class AjoutAuto(val config: Int, val sautsMax: Int) {
        val remplacerLePlusAncien: Boolean get() = config and 0x01 != 0
        fun type(t: Int): Boolean = config and (1 shl t) != 0
    }

    fun demanderAjoutAuto() = byteArrayOf(Cmd.GET_AUTOADD_CONFIG.toByte())
    fun ecrireAjoutAuto(a: AjoutAuto) = byteArrayOf(Cmd.SET_AUTOADD_CONFIG.toByte(), a.config.toByte(), a.sautsMax.coerceIn(0, 64).toByte())
    fun lireAjoutAuto(t: ByteArray): AjoutAuto? =
        if (t.size >= 3 && (t[0].toInt() and 0xff) == Rep.AUTOADD_CONFIG) AjoutAuto(t[1].toInt() and 0xff, t[2].toInt() and 0xff) else null

    // ── Carte de contact au format des applications officielles ────────────────────────────

    /** `meshcore://contact/add?name=…&public_key=…&type=…` (FAQ MeshCore § 7.5). */
    fun lienContact(nom: String, pubkeyHex: String, type: Int): String =
        "meshcore://contact/add?name=${encoder(nom)}&public_key=${pubkeyHex.lowercase()}&type=$type"

    sealed class Lien {
        data class Contact(val nom: String, val pubkeyHex: String, val type: Int) : Lien()
        data class Canal(val nom: String, val secret: ByteArray) : Lien()
    }

    /** Lit un lien `meshcore://contact/add?…` ou `meshcore://channel/add?…` ; null sinon. */
    fun lireLien(texte: String): Lien? {
        val t = texte.trim()
        val (chemin, requete) = t.removePrefix("meshcore://").split("?", limit = 2).takeIf { it.size == 2 } ?: return null
        val p = requete.split("&").mapNotNull { it.split("=", limit = 2).takeIf { kv -> kv.size == 2 } }
            .associate { (k, v) -> k to decoder(v) }
        return when (chemin.trimEnd('/')) {
            "contact/add" -> {
                val cle = p["public_key"]?.takeIf { it.length == 64 && it.all { c -> c.isDigit() || c.lowercaseChar() in 'a'..'f' } } ?: return null
                Lien.Contact(p["name"].orEmpty().take(31), cle.lowercase(), p["type"]?.toIntOrNull()?.takeIf { it in 1..4 } ?: 1)
            }
            "channel/add" -> {
                val secret = p["secret"]?.takeIf { it.length == 32 }?.depuisHex()?.takeIf { it.size == 16 } ?: return null
                Lien.Canal(p["name"].orEmpty().take(31), secret)
            }
            else -> null
        }
    }

    /** `meshcore://channel/add?name=…&secret=…` : seulement pour un canal public (clé connue de
     * tous, ou « #nom » dont la clé se déduit du nom) ; jamais pour un canal d'équipe ou de crise. */
    fun lienCanal(nom: String, secret: ByteArray): String? =
        if (!estCanalPublic(nom, secret)) null else "meshcore://channel/add?name=${encoder(nom)}&secret=${secret.enHex()}"

    const val SECRET_PUBLIC = "8b3387e9c5cdea6ac9e5edbaa115cd72"

    fun estCanalPublic(nom: String, secret: ByteArray): Boolean =
        secret.enHex() == SECRET_PUBLIC || (nom.startsWith("#") && sha256(nom.encodeToByteArray()).copyOf(16).contentEquals(secret))

    /** Ma propre télémétrie (`CMD_SEND_TELEMETRY_REQ` de 4 octets) : batterie, température, capteurs. */
    fun demanderMaTelemetrie() = byteArrayOf(Cmd.SEND_TELEMETRY_REQ.toByte(), 0, 0, 0)

    /** wadamesh (firmware du T-Deck) : demander, pour cette session, le journal radio complet en
     * Bluetooth (`CMD_SET_CUSTOM_VAR` « ble.rxlog:1 ») ; par défaut il n'en transmet qu'une partie. */
    fun journalComplet(oui: Boolean) = byteArrayOf(41) + "ble.rxlog:${if (oui) 1 else 0}".encodeToByteArray()

    /** Ajoute le contact d'un lien : chemin inconnu (le premier message partira en inondation). */
    fun ajouterDepuisLien(l: Lien.Contact): ByteArray = ecrireContact(AdminMeshCore.Contact(
        pubkeyHex = l.pubkeyHex, type = l.type, drapeaux = 0, longueurChemin = -1, nom = l.nom,
        derniereAnnonce = 0, latitude = 0.0, longitude = 0.0))

    private fun encoder(s: String): String = buildString {
        for (b in s.encodeToByteArray()) {
            val c = b.toInt() and 0xff
            if (c.toChar().let { it.isLetterOrDigit() && c < 128 } || c.toChar() in "-_.~") append(c.toChar())
            else append('%').append(c.toString(16).uppercase().padStart(2, '0'))
        }
    }

    private fun decoder(s: String): String {
        val octets = ArrayList<Byte>()
        var i = 0
        fun hex(c: Char) = c.isDigit() || c.lowercaseChar() in 'a'..'f'
        while (i < s.length) {
            val c = s[i]
            if (c == '%' && i + 2 <= s.lastIndex && hex(s[i + 1]) && hex(s[i + 2])) {
                octets.add(s.substring(i + 1, i + 3).toInt(16).toByte()); i += 3
            } else if (c == '+') {
                octets.add(' '.code.toByte()); i++
            } else {
                octets.addAll(c.toString().encodeToByteArray().toList()); i++
            }
        }
        return octets.toByteArray().decodeToString()
    }

    // ── Télémétrie d'un contact ────────────────────────────────────────────────────────────

    /** `CMD_SEND_TELEMETRY_REQ` vers un contact : code, trois octets réservés, clé (32). */
    fun demanderTelemetrie(pubkeyHex: String): ByteArray = byteArrayOf(Cmd.SEND_TELEMETRY_REQ.toByte(), 0, 0, 0) + pubkeyHex.depuisHex().copyOf(32)

    /** Une mesure Cayenne LPP : canal (1 = l'appareil lui-même, 2 et plus = capteurs), nature, valeur. */
    data class Mesure(val canal: Int, val nature: Nature, val valeur: Double, val latitude: Double? = null, val longitude: Double? = null)

    enum class Nature(val libelle: String, val unite: String) {
        TENSION("Tension", "V"), TEMPERATURE("Température", "°C"), HUMIDITE("Humidité", "%"), PRESSION("Pression", "hPa"),
        POSITION("Position", ""), ALTITUDE("Altitude", "m"), COURANT("Courant", "A"), PUISSANCE("Puissance", "W"),
        POURCENTAGE("Pourcentage", "%"), LUMINOSITE("Luminosité", "lx"), ANALOGIQUE("Valeur", ""),
    }

    /** `PUSH_CODE_TELEMETRY_RESPONSE` : code, réservé, préfixe de clé (6), puis la charge LPP. */
    fun lireTelemetrie(t: ByteArray): Pair<String, List<Mesure>>? {
        if (t.size < 8 || (t[0].toInt() and 0xff) != Rep.TELEMETRY_RESPONSE) return null
        return t.copyOfRange(2, 8).enHex() to lireLpp(t.copyOfRange(8, t.size))
    }

    /** Cayenne LPP (ElectronicCats 1.6.1) : canal, type, puis la valeur en grand-boutiste. Un type
     * inconnu arrête la lecture (sa taille n'est pas connue). */
    fun lireLpp(o: ByteArray): List<Mesure> {
        val mesures = ArrayList<Mesure>()
        fun ent(debut: Int, n: Int, signe: Boolean): Long {
            var v = 0L
            for (k in 0 until n) v = (v shl 8) or (o[debut + k].toLong() and 0xff)
            if (signe && (v and (1L shl (8 * n - 1))) != 0L) v -= (1L shl (8 * n))
            return v
        }
        var i = 0
        while (i + 2 <= o.size) {
            val canal = o[i].toInt() and 0xff
            val type = o[i + 1].toInt() and 0xff
            val d = i + 2
            val taille = when (type) { 104, 120 -> 1; 136 -> 9; 116, 103, 115, 121, 117, 128, 101, 2 -> 2; else -> return mesures }
            if (d + taille > o.size) return mesures
            mesures += when (type) {
                116 -> Mesure(canal, Nature.TENSION, ent(d, 2, false) / 100.0)
                103 -> Mesure(canal, Nature.TEMPERATURE, ent(d, 2, true) / 10.0)
                104 -> Mesure(canal, Nature.HUMIDITE, ent(d, 1, false) / 2.0)
                115 -> Mesure(canal, Nature.PRESSION, ent(d, 2, false) / 10.0)
                121 -> Mesure(canal, Nature.ALTITUDE, ent(d, 2, true).toDouble())
                117 -> Mesure(canal, Nature.COURANT, ent(d, 2, false) / 1000.0)
                128 -> Mesure(canal, Nature.PUISSANCE, ent(d, 2, false).toDouble())
                120 -> Mesure(canal, Nature.POURCENTAGE, ent(d, 1, false).toDouble())
                101 -> Mesure(canal, Nature.LUMINOSITE, ent(d, 2, false).toDouble())
                2 -> Mesure(canal, Nature.ANALOGIQUE, ent(d, 2, true) / 100.0)
                // GPS : latitude et longitude (1e-4 degré), altitude (1e-2 m), trois octets signés chacune.
                else -> Mesure(canal, Nature.POSITION, ent(d + 6, 3, true) / 100.0, ent(d, 3, true) / 10_000.0, ent(d + 3, 3, true) / 10_000.0)
            }
            i = d + taille
        }
        return mesures
    }

    // ── Statistiques de la radio connectée ─────────────────────────────────────────────────

    fun demanderStats(type: Int) = byteArrayOf(Cmd.GET_STATS.toByte(), type.toByte())

    data class Stats(
        val batterieMv: Int? = null, val enMarcheS: Long? = null, val fileEmission: Int? = null,
        val bruitDbm: Int? = null, val dernierRssi: Int? = null, val dernierSnr: Float? = null,
        val emissionS: Long? = null, val receptionS: Long? = null,
        val recus: Long? = null, val emis: Long? = null, val emisInondation: Long? = null, val emisDirect: Long? = null,
        val recusInondation: Long? = null, val recusDirect: Long? = null, val erreursReception: Long? = null,
        val luesMs: Long = 0,
    )

    /** `RESP_CODE_STATS` (24) : sous-type 0 (cœur), 1 (radio), 2 (paquets), petit-boutiste. */
    fun lireStats(t: ByteArray, avant: Stats?, maintenant: Long): Stats? {
        if (t.size < 2 || (t[0].toInt() and 0xff) != Rep.STATS) return null
        val s = avant ?: Stats()
        fun u16(i: Int) = (t[i].toInt() and 0xff) or ((t[i + 1].toInt() and 0xff) shl 8)
        return when (t[1].toInt()) {
            0 -> if (t.size < 11) null else s.copy(batterieMv = u16(2), enMarcheS = t.u32(4), fileEmission = t[10].toInt() and 0xff, luesMs = maintenant)
            1 -> if (t.size < 14) null else s.copy(bruitDbm = u16(2).toShort().toInt(), dernierRssi = t[4].toInt(), dernierSnr = t[5] / 4f,
                emissionS = t.u32(6), receptionS = t.u32(10), luesMs = maintenant)
            2 -> if (t.size < 30) null else s.copy(recus = t.u32(2), emis = t.u32(6), emisInondation = t.u32(10), emisDirect = t.u32(14),
                recusInondation = t.u32(18), recusDirect = t.u32(22), erreursReception = t.u32(26), luesMs = maintenant)
            else -> null
        }
    }

    // ── Découverte du chemin vers un contact ───────────────────────────────────────────────

    /** `CMD_SEND_PATH_DISCOVERY_REQ` : code, 0, clé (32). La radio interroge le contact en
     * inondation ; sa réponse rapporte le chemin aller et le chemin retour. */
    fun decouvrirChemin(pubkeyHex: String) = byteArrayOf(Cmd.SEND_PATH_DISCOVERY_REQ.toByte(), 0) + pubkeyHex.depuisHex().copyOf(32)

    data class CheminDecouvert(val aller: List<String>, val retour: List<String>, val ms: Long)

    /** `PUSH_CODE_PATH_DISCOVERY_RESPONSE` : code, réservé, préfixe (6), puis deux chemins, chacun
     * précédé de son octet de longueur (6 bits bas : nombre de relais ; 2 hauts : largeur − 1). */
    fun lireCheminDecouvert(t: ByteArray, maintenant: Long): Pair<String, CheminDecouvert>? {
        if (t.size < 10 || (t[0].toInt() and 0xff) != Rep.PATH_DISCOVERY_RESPONSE) return null
        var i = 8
        fun chemin(): List<String>? {
            if (i >= t.size) return null
            val octet = t[i++].toInt() and 0xff
            if (octet == 0xff) return emptyList()
            val largeur = (octet shr 6) + 1
            val n = octet and 0x3f
            if (i + n * largeur > t.size) return null
            return (0 until n).map { k -> t.copyOfRange(i + k * largeur, i + (k + 1) * largeur).enHex() }.also { i += n * largeur }
        }
        val aller = chemin() ?: return null
        val retour = chemin() ?: emptyList()
        return t.copyOfRange(2, 8).enHex() to CheminDecouvert(aller, retour, maintenant)
    }

    // ── Copies relayées de mes messages de canal ───────────────────────────────────────────

    /** L'empreinte d'un canal (premier octet de SHA-256 du secret), en tête de chaque trame. */
    fun empreinteCanal(secret: ByteArray): Int = sha256(secret).first().toInt() and 0xff

    /**
     * Le texte d'une trame de canal entendue, si elle est chiffrée avec ce secret : charge =
     * [empreinte][MAC (2)][chiffré, blocs de 16] ; clair = horodatage (4, petit-boutiste), type,
     * « Nom: texte », zéros de bourrage. Rend (horodatage, texte), ou null.
     */
    // ── Émission brute d'un paquet de canal (03/12/2026) ──────────────────────────────────
    // Pendant de backend/core/emission_meshcore.py, vérifié sur la même trame du firmware :
    // en-tête GRP_TXT en inondation à codes de transport (région), chemin vide (0x40), puis
    // hash du canal, MAC (HMAC sur clé + 16 zéros, 2 octets) et AES-128 ECB de « horodatage
    // (4 LE) + drapeaux (0) + "expéditeur: texte" » complété de zéros.

    const val CMD_SEND_RAW_PACKET = 65
    const val CHARGE_MAX = 184
    private const val TYPE_GRP_TXT = 0x05
    private const val CHEMIN_VIDE = 0x40

    fun chargeCanal(secret: ByteArray, expediteur: String, texte: String, horodatage: Long, aes: AesEcbChiffre): ByteArray {
        val cle = secret.copyOf(16)
        val corps = (if (expediteur.isNotEmpty()) "$expediteur: $texte" else texte).encodeToByteArray()
        val brut = ByteArray(5).also { it.poserU32(0, horodatage) } + corps
        val clair = brut.copyOf(brut.size + (16 - brut.size % 16) % 16)
        val chiffre = ByteArray(clair.size)
        for (b in 0 until clair.size / 16) aes.chiffrer(cle, clair.copyOfRange(b * 16, b * 16 + 16)).copyInto(chiffre, b * 16)
        val mac = hmacSha256(cle + ByteArray(16), chiffre).copyOf(2)
        return byteArrayOf(empreinteCanal(cle).toByte()) + mac + chiffre
    }

    private fun codeRegion(cleRegion: ByteArray, charge: ByteArray): ByteArray {
        var code = hmacSha256(cleRegion, byteArrayOf(TYPE_GRP_TXT.toByte()) + charge).let { (it[0].toInt() and 0xff) or ((it[1].toInt() and 0xff) shl 8) }
        if (code == 0) code = 1 else if (code == 0xffff) code = 0xfffe
        return byteArrayOf((code and 0xff).toByte(), (code shr 8).toByte())
    }

    /** Le paquet complet, prêt pour `CMD_SEND_RAW_PACKET` ; null s'il ne tient pas. */
    fun paquetCanal(secret: ByteArray, expediteur: String, texte: String, horodatage: Long, aes: AesEcbChiffre,
                    region: String? = "fr"): ByteArray? {
        val charge = chargeCanal(secret, expediteur, texte, horodatage, aes)
        if (charge.size > CHARGE_MAX) return null
        if (region.isNullOrBlank()) return byteArrayOf(((TYPE_GRP_TXT shl 2) or 0x01).toByte(), CHEMIN_VIDE.toByte()) + charge
        return byteArrayOf((TYPE_GRP_TXT shl 2).toByte()) + codeRegion(cleDeRegion(region.lowercase()), charge) +
            byteArrayOf(0, 0, CHEMIN_VIDE.toByte()) + charge
    }

    /** `[65, priorité 0, paquet…]` : la radio émet le paquet tel quel, sans emplacement. */
    fun envoyerBrut(paquet: ByteArray): ByteArray = byteArrayOf(CMD_SEND_RAW_PACKET.toByte(), 0) + paquet

    fun dechiffrerCanal(charge: ByteArray, secret: ByteArray, aes: AesEcb): Pair<Long, String>? {
        if (charge.size < 3 + 16 || (charge.size - 3) % 16 != 0) return null
        if ((charge[0].toInt() and 0xff) != empreinteCanal(secret)) return null
        val cle = secret.copyOf(16)
        val clair = ByteArray(charge.size - 3)
        for (b in 0 until clair.size / 16) {
            val bloc = runCatching { aes.dechiffrer(cle, charge.copyOfRange(3 + b * 16, 3 + (b + 1) * 16)) }.getOrNull() ?: return null
            if (bloc.size != 16) return null
            bloc.copyInto(clair, b * 16)
        }
        if ((clair[4].toInt() and 0xff) shr 2 != 0) return null
        val fin = (5 until clair.size).firstOrNull { clair[it] == 0.toByte() } ?: clair.size
        return clair.u32(0) to clair.copyOfRange(5, fin).decodeToString()
    }

    // ── Fonctions avancées (28/11/2026, examples/companion_radio/MyMesh.cpp) ────────────────

    object CmdAvancee {
        const val DEVICE_QUERY = 22
        const val EXPORT_PRIVATE_KEY = 23
        const val IMPORT_PRIVATE_KEY = 24
        const val SIGN_START = 33
        const val SIGN_DATA = 34
        const val SIGN_FINISH = 35
        const val SET_DEFAULT_FLOOD_SCOPE = 63
        const val GET_DEFAULT_FLOOD_SCOPE = 64
        const val SET_PATH_HASH_MODE = 61
        const val RUN_CLI_COMMAND = 66
    }

    object RepAvancee {
        const val DEVICE_INFO = 13
        const val PRIVATE_KEY = 14
        const val DISABLED = 15
        const val SIGN_START = 19
        const val SIGNATURE = 20
        const val DEFAULT_FLOOD_SCOPE = 28
        const val CLI_REPLY = 29
    }

    /** `RESP_CODE_DEVICE_INFO` (82 octets) : version du firmware, nombre de contacts et de canaux,
     * date de construction, fabricant, version, relais, taille des empreintes de chemin. */
    data class InfosRadio(
        val codeVersion: Int, val contactsMax: Int, val canauxMax: Int, val dateConstruction: String,
        val fabricant: String, val version: String, val relaie: Boolean?, val modeEmpreinte: Int?,
    ) {
        /** 1, 2 ou 3 octets par relais dans les chemins de mes envois en inondation. */
        val octetsEmpreinte: Int? get() = modeEmpreinte?.let { it + 1 }
    }

    fun demanderInfos(versionProtocole: Int = 3) = byteArrayOf(CmdAvancee.DEVICE_QUERY.toByte(), versionProtocole.toByte())

    fun lireInfos(t: ByteArray): InfosRadio? {
        if (t.size < 60 || (t[0].toInt() and 0xff) != RepAvancee.DEVICE_INFO) return null
        fun texte(debut: Int, n: Int) = t.copyOfRange(debut, minOf(debut + n, t.size)).let { o -> o.copyOf(o.indexOf(0).let { if (it < 0) o.size else it }) }.decodeToString().trim()
        return InfosRadio(t[1].toInt() and 0xff, (t[2].toInt() and 0xff) * 2, t[3].toInt() and 0xff, texte(8, 12), texte(20, 40),
            if (t.size >= 80) texte(60, 20) else "", if (t.size > 80) t[80].toInt() != 0 else null,
            if (t.size > 81) (t[81].toInt() and 0xff).takeIf { it < 3 } else null)
    }

    /** `CMD_SET_PATH_HASH_MODE` : 0, 1 ou 2 (empreintes de 1, 2 ou 3 octets). Firmware 1.14 et plus. */
    fun ecrireModeEmpreinte(mode: Int): ByteArray {
        require(mode in 0..2) { "Mode d'empreinte : 0, 1 ou 2." }
        return byteArrayOf(CmdAvancee.SET_PATH_HASH_MODE.toByte(), 0, mode.toByte())
    }

    /** Région donnée à ce qui partirait sans région, quand la radio n'a pas de région par défaut
     * (01/12/2026) : rien ne sort sans région, notamment sur le Public Channel. */
    const val REGION_DE_SECOURS = "fr"

    /** La clé d'une région publique : SHA-256 de « #nom », 16 premiers octets
     * (TransportKeyStore::getAutoKeyFor). */
    fun cleDeRegion(nom: String): ByteArray = sha256(("#" + nom.trim().removePrefix("#")).encodeToByteArray()).copyOf(16)

    fun demanderRegion() = byteArrayOf(CmdAvancee.GET_DEFAULT_FLOOD_SCOPE.toByte())

    /** `CMD_SET_DEFAULT_FLOOD_SCOPE` : nom (31 octets, 30 caractères au plus) et clé (16) ; une
     * trame courte efface la région. Enregistré dans la radio. */
    fun ecrireRegion(nom: String?): ByteArray {
        val n = nom?.trim()?.removePrefix("#")?.takeIf { it.isNotEmpty() } ?: return byteArrayOf(CmdAvancee.SET_DEFAULT_FLOOD_SCOPE.toByte())
        val octets = n.encodeToByteArray()
        require(octets.size in 1..30) { "Nom de région : 30 octets au plus." }
        return byteArrayOf(CmdAvancee.SET_DEFAULT_FLOOD_SCOPE.toByte()) + octets.copyOf(31) + cleDeRegion(n)
    }

    /** La région par défaut lue ; "" s'il n'y en a pas. */
    fun lireRegion(t: ByteArray): String? {
        if (t.isEmpty() || (t[0].toInt() and 0xff) != RepAvancee.DEFAULT_FLOOD_SCOPE) return null
        if (t.size < 32) return ""
        val n = t.copyOfRange(1, 32)
        return n.copyOf(n.indexOf(0).let { if (it < 0) n.size else it }).decodeToString()
    }

    /** Signer un texte avec la clé de la radio : début, morceaux (8 Ko au plus en tout), fin. */
    fun signer(donnees: ByteArray, morceau: Int = 160): List<ByteArray> {
        require(donnees.size <= 8 * 1024) { "8 Ko au plus." }
        return listOf(byteArrayOf(CmdAvancee.SIGN_START.toByte())) +
            (0 until donnees.size step morceau).map { byteArrayOf(CmdAvancee.SIGN_DATA.toByte()) + donnees.copyOfRange(it, minOf(it + morceau, donnees.size)) } +
            listOf(byteArrayOf(CmdAvancee.SIGN_FINISH.toByte()))
    }

    fun lireSignature(t: ByteArray): ByteArray? =
        if (t.size > 1 && (t[0].toInt() and 0xff) == RepAvancee.SIGNATURE) t.copyOfRange(1, t.size) else null

    fun exporterClePrivee() = byteArrayOf(CmdAvancee.EXPORT_PRIVATE_KEY.toByte())

    /** Remplace l'identité de la radio (64 octets) : la radio change de clé tout de suite. */
    fun importerClePrivee(cle: ByteArray): ByteArray {
        require(cle.size == 64) { "La clé privée MeshCore fait 64 octets (128 caractères hexadécimaux)." }
        return byteArrayOf(CmdAvancee.IMPORT_PRIVATE_KEY.toByte()) + cle
    }

    fun lireClePrivee(t: ByteArray): ByteArray? =
        if (t.size >= 65 && (t[0].toInt() and 0xff) == RepAvancee.PRIVATE_KEY) t.copyOfRange(1, 65) else null

    /** Une commande pour la ligne de commande de MA radio (« ver », « get name », « set tz.offset 1 »…). */
    fun commandeLocale(texte: String): ByteArray {
        val t = texte.trim()
        require(t.length >= 2) { "Commande trop courte." }
        return byteArrayOf(CmdAvancee.RUN_CLI_COMMAND.toByte()) + t.encodeToByteArray()
    }

    fun lireReponseLocale(t: ByteArray): String? =
        if (t.isNotEmpty() && (t[0].toInt() and 0xff) == RepAvancee.CLI_REPLY) t.copyOfRange(1, t.size).decodeToString().trimEnd('\u0000') else null

    // ── Régions (28/11/2026, helpers/RegionMap.cpp, CommonCLI.cpp, docs/cli_commands.md) ─────
    // Un répéteur (firmware 1.10 et plus) tient une arborescence de régions sous « * » (les
    // messages sans région) ; il ne relaie une diffusion que si sa région y est autorisée (F).
    // La clé d'une région se déduit de son nom (« #nom »), sauf les régions privées (« $nom »).

    /** Une région d'un répéteur : nom (sans « # »), profondeur dans l'arbre (0 = « * »), parent,
     * diffusion autorisée, région d'accueil. */
    data class RegionRepeteur(val nom: String, val profondeur: Int, val parent: String?, val diffusion: Boolean, val accueil: Boolean)

    /** Ce que la ligne de commande accepte dans un nom de région (RegionMap::is_name_char). */
    fun nomDeRegionValide(nom: String): Boolean {
        val o = nom.encodeToByteArray()
        return o.size in 1..30 && o.all { b -> val c = b.toInt() and 0xff; c == '-'.code || c == '$'.code || c == '#'.code || c in '0'.code..'9'.code || c >= 'A'.code }
    }

    /** L'arbre rendu par « region » : une ligne par région, indentée d'une espace par niveau,
     * « ^ » pour la région d'accueil, « F » si la diffusion est autorisée. Null si ce n'en est pas un. */
    fun lireArbreRegions(texte: String): List<RegionRepeteur>? {
        val lignes = texte.split('\n').filter { it.isNotBlank() }
        if (lignes.isEmpty() || !lignes[0].trimStart().startsWith("*")) return null
        val pile = ArrayList<String>()
        return lignes.map { l ->
            val profondeur = l.length - l.trimStart(' ').length
            val mots = l.trim().split(' ').filter { it.isNotEmpty() }
            val diffusion = mots.size > 1 && mots.last() == "F"
            val brut = mots.first()
            val accueil = brut.endsWith("^")
            val nom = brut.removeSuffix("^")
            while (pile.size > profondeur) pile.removeAt(pile.size - 1)
            val parent = pile.lastOrNull()
            pile.add(nom)
            RegionRepeteur(nom, profondeur, parent, diffusion, accueil)
        }
    }

    /** « default scope is X » (ou « is now X ») : la région par défaut ; "" si aucune. */
    fun lireRegionParDefaut(texte: String): String? =
        Regex("""default scope is (?:now )?(\S+)""").find(texte)?.groupValues?.get(1)?.let { if (it == "<null>") "" else it }

    /** « home is X » (ou « is now X ») : la région d'accueil ; "*" si aucune. */
    fun lireRegionAccueil(texte: String): String? = Regex("""home is (?:now )?(\S+)""").find(texte)?.groupValues?.get(1)

    /** Pour cette session seulement (`CMD_SET_FLOOD_SCOPE_KEY`, gardé en mémoire vive par la
     * radio) : `null` = revenir à la région par défaut, "*" = envoyer sans région, sinon une région. */
    fun porteeSession(region: String?): ByteArray = when (region?.trim()?.removePrefix("#")) {
        null, "" -> byteArrayOf(54, 0)
        "*" -> byteArrayOf(54, 1)
        else -> byteArrayOf(54, 0) + cleDeRegion(region)
    }
}
