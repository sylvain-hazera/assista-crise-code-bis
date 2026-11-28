package fr.assistacrise.mobile.lien.meshtastic

/**
 * L'interface « téléphone » de Meshtastic, réduite à ce que l'application en dit : se
 * présenter, rester en vie, envoyer et recevoir du texte.
 *
 * Porté de `frontend/src/app/shared/mesh/meshtastic-trames.ts`, vérifié octet pour octet
 * contre les messages générés par la bibliothèque officielle (2.7.11). Les tests reprennent
 * les mêmes vecteurs. L'administration de la radio (canaux, clés) n'est pas portée :
 * l'application utilise une radio déjà configurée (dossier § 2).
 */
object Meshtastic {
    const val SERVICE = "6ba1b218-15a8-461f-9fa8-5dcae273eafd"
    const val TO_RADIO = "f75c76d2-129e-4dad-a1dd-7866124401e7"
    const val FROM_RADIO = "2c55e69e-4993-11ed-b878-0242ac120002"
    const val FROM_NUM = "ed9da18c-a800-4f66-a670-aa7547e34453"

    const val DIFFUSION = 0xffffffffL
    const val PORT_TEXTE = 1
    /** ROUTING_APP : accusés de réception et erreurs de routage. */
    const val PORT_ROUTAGE = 5
    /** TRACEROUTE_APP : la route aller et retour vers un nœud, avec le signal à chaque saut. */
    const val PORT_TRACEROUTE = 70
    /** Ports lus en direct (28/11/2026), d'après portnums.proto : position, identité, point de
     * repère, télémétrie, voisins. */
    const val PORT_POSITION = 3
    const val PORT_IDENTITE = 4
    const val PORT_REPERE = 8
    const val PORT_TELEMETRIE = 67
    const val PORT_VOISINS = 71
    /** Messages en différé (Store & Forward, storeforward.proto ; StoreForwardModule.cpp). */
    const val PORT_DIFFERE = 65
    /** Test de portée (RangeTestModule.cpp) : « seq N », en direct seulement (hop_limit 0). */
    const val PORT_PORTEE = 66
    /** Port réservé aux applications privées : c'est là que voyage la trame de position. */
    const val PORT_PRIVE = 256
    const val CHARGE_MAX = 200

    /** La poignée de main se fait en deux temps, avec ces deux identifiants que le firmware
     * reconnaît : la configuration, puis la liste des nœuds. Jamais d'identifiant au hasard. */
    const val NONCE_CONFIG = 69420L
    const val NONCE_NOEUDS = 69421L

    /** Les battements comptent à partir de 2 : un firmware récent jette une écriture
     * identique à la précédente, et lit le nonce 1 comme « diffuse ta fiche ». */
    const val PREMIER_NONCE_BATTEMENT = 2L
    const val PERIODE_BATTEMENT_MS = 30_000L

    fun veutConfig(identifiant: Long): ByteArray = Ecrivain().varint(3, identifiant).fin()

    fun battement(nonce: Long): ByteArray = Ecrivain().message(7, Ecrivain().varint(1, nonce)).fin()

    fun nonceSuivant(nonce: Long): Long = if (nonce >= 0xffffffffL) PREMIER_NONCE_BATTEMENT else nonce + 1

    /** Message texte : direct (avec accusé) ou sur un canal (`destinataire = DIFFUSION`). */
    fun texte(destinataire: Long, contenu: String, identifiant: Long, canal: Int = 0, accuse: Boolean = true,
              repondA: Long = 0, emoji: Boolean = false): ByteArray =
        paquet(destinataire, PORT_TEXTE, contenu.encodeToByteArray(), identifiant, canal, accuse, repondA, emoji)

    /** Demande de traceroute (RouteDiscovery vide, réponse demandée) : la réponse revient sur le
     * même port, avec `request_id` = `identifiant` (26/11/2026). */
    fun traceroute(destinataire: Long, identifiant: Long): ByteArray =
        paquet(destinataire, PORT_TRACEROUTE, ByteArray(0), identifiant, 0, accuse = false, veutReponse = true)

    /** Charge binaire sur le port privé — la trame de position de seize octets. */
    fun prive(charge: ByteArray, identifiant: Long, canal: Int): ByteArray =
        paquet(DIFFUSION, PORT_PRIVE, charge, identifiant, canal, accuse = false)

    /** Demande sa position à un nœud (28/11/2026). La demande ne porte que l'heure : le firmware
     * (NodeDB::updatePosition) ne met alors à jour que l'heure de notre fiche chez lui, sans
     * effacer ni publier notre position. Il répond au plus une fois toutes les trois minutes. */
    fun demanderPosition(destinataire: Long, identifiant: Long, secondesUnix: Long, canal: Int = 0): ByteArray =
        paquet(destinataire, PORT_POSITION, Ecrivain().fixe32(4, secondesUnix).fin(), identifiant, canal, accuse = false, veutReponse = true)

    /** Demande sa télémétrie d'appareil (batterie, tension, occupation du canal) : une Telemetry
     * dont la variante `device_metrics` (2) est posée, vide. */
    fun demanderTelemetrie(destinataire: Long, identifiant: Long, canal: Int = 0): ByteArray =
        paquet(destinataire, PORT_TELEMETRIE, Ecrivain().messageBrut(2, ByteArray(0)).fin(), identifiant, canal, accuse = false, veutReponse = true)

    /** Partage un point de repère (Waypoint) sur un canal : la carte des applications officielles
     * l'affiche. `expire` : secondes Unix. */
    fun repere(r: Repere, identifiant: Long, canal: Int = 0): ByteArray {
        val w = Ecrivain().varint(1, r.id).fixe32(2, kotlin.math.round(r.latitude * 1e7).toLong()).fixe32(3, kotlin.math.round(r.longitude * 1e7).toLong())
            .varint(4, r.expire).brut(6, r.nom.take(30).encodeToByteArray())
            .brut(7, r.description.take(100).encodeToByteArray()).fixe32(8, r.icone)
        return paquet(DIFFUSION, PORT_REPERE, w.fin(), identifiant, canal, accuse = false)
    }

    /** Demande à un routeur Store & Forward les messages des `minutes` dernières (CLIENT_HISTORY,
     * fenêtre en minutes). Le routeur refuse sur le canal public par défaut, et plafonne la
     * fenêtre (4 heures par défaut). Il rejoue chaque message avec son expéditeur, son identifiant
     * et son heure d'origine. */
    fun demanderHistorique(routeur: Long, minutes: Int, canal: Int, identifiant: Long): ByteArray =
        paquet(routeur, PORT_DIFFERE, Ecrivain().varint(1, 65).message(3, Ecrivain().varint(2, minutes.toLong())).fin(), identifiant, canal, accuse = false)

    /** Demande sa fiche (User) à un nœud : la nôtre part avec, comme le font les applications
     * officielles ; sans notre clé publique, un nœud qui la connaît ignore la mise à jour
     * (NodeDB::updateUser) sans rien effacer. Il répond au plus toutes les 12 heures au même nœud. */
    fun demanderIdentite(destinataire: Long, monId: String, nomLong: String, nomCourt: String, clePublique: ByteArray?, identifiant: Long, canal: Int = 0): ByteArray {
        val u = Ecrivain().brut(1, monId.encodeToByteArray()).brut(2, nomLong.encodeToByteArray()).brut(3, nomCourt.encodeToByteArray())
            .brut(8, clePublique ?: ByteArray(0))
        return paquet(destinataire, PORT_IDENTITE, u.fin(), identifiant, canal, accuse = false, veutReponse = true)
    }

    /** Statistiques d'un routeur Store & Forward (CLIENT_STATS). */
    fun demanderStatsRouteur(routeur: Long, canal: Int, identifiant: Long): ByteArray =
        paquet(routeur, PORT_DIFFERE, Ecrivain().varint(1, 66).fin(), identifiant, canal, accuse = false)

    private fun paquet(destinataire: Long, port: Int, charge: ByteArray, identifiant: Long, canal: Int, accuse: Boolean,
                       repondA: Long = 0, emoji: Boolean = false, veutReponse: Boolean = false): ByteArray {
        require(charge.size <= CHARGE_MAX) { "Charge trop longue pour un paquet Meshtastic." }
        // Data : 7 reply_id, 8 emoji (1 = la charge est une réaction posée sur reply_id).
        val donnees = Ecrivain().varint(1, port.toLong()).brut(2, charge).booleen(3, veutReponse)
            .fixe32(7, repondA).fixe32(8, if (emoji) 1 else 0)
        val paquet = Ecrivain()
            .fixe32(2, destinataire)
            .varint(3, canal.toLong())
            .message(4, donnees)
            .fixe32(6, identifiant)
            .booleen(10, accuse)
        return Ecrivain().message(1, paquet).fin()
    }

    /** Découpe un texte sans jamais couper un caractère en deux. */
    fun decouper(contenu: String, maximum: Int = CHARGE_MAX): List<String> {
        val morceaux = ArrayList<String>()
        val courant = StringBuilder()
        var taille = 0
        var i = 0
        while (i < contenu.length) {
            // Un caractère hors du plan de base tient sur deux unités : on les garde ensemble.
            val fin = if (contenu[i].isHighSurrogate() && i + 1 < contenu.length) i + 2 else i + 1
            val caractere = contenu.substring(i, fin)
            val n = caractere.encodeToByteArray().size
            if (taille + n > maximum && courant.isNotEmpty()) { morceaux.add(courant.toString()); courant.clear(); taille = 0 }
            courant.append(caractere); taille += n
            i = fin
        }
        if (courant.isNotEmpty() || morceaux.isEmpty()) morceaux.add(courant.toString())
        return morceaux
    }

    /** `repeated fixed32` : empaqueté (un bloc d'octets) ou non. */
    private fun fixes32(champs: List<Champ>, numero: Int): List<Long> = champs.filter { it.numero == numero }.flatMap { c ->
        c.octets?.toList()?.chunked(4)?.filter { it.size == 4 }?.map { o -> o.foldIndexed(0L) { i, acc, b -> acc or ((b.toLong() and 0xff) shl (8 * i)) } }
            ?: listOfNotNull(c.nombre)
    }

    /** `repeated int32` (SNR × 4, INT8_MIN = inconnu), empaqueté ou non. */
    private fun snrs(champs: List<Champ>, numero: Int): List<Float?> = champs.filter { it.numero == numero }.flatMap { c ->
        val valeurs = c.octets?.let { o ->
            val l = ArrayList<Long>(); var i = 0
            while (i < o.size) { var v = 0L; var n = 0
                while (i < o.size) { val b = o[i++].toLong() and 0xff; v = v or ((b and 0x7f) shl (7 * n)); n++; if (b and 0x80 == 0L) break }
                l.add(v) }
            l
        } ?: listOfNotNull(c.nombre)
        valeurs.map { it.toInt() }.map { if (it == -128) null else it / 4f }
    }

    /** Ce qu'une erreur de routage veut dire pour l'intervenant (null si remis), d'après
     * Routing.Error (mesh.proto). */
    fun raisonErreur(code: Int): String? = when (code) {
        0 -> null
        1 -> "aucune route"
        2 -> "refusé par le destinataire"
        3 -> "pas de réponse à temps"
        4 -> "aucune interface pour l'envoyer"
        5 -> "trop de réémissions sans accusé"
        6 -> "canal inconnu du destinataire"
        7 -> "message trop long"
        8 -> "pas de réponse"
        9 -> "temps d'émission légal dépassé : la radio attend avant d'émettre"
        32 -> "demande mal formée"
        33 -> "non autorisé"
        36 -> "clé de session expirée : relisez les réglages de ce nœud, puis recommencez"
        37 -> "ma radio n'est pas autorisée à l'administrer (sa clé publique n'est pas dans ses clés d'administration)"
        34, 35, 39 -> "chiffrement direct impossible (clé du destinataire inconnue)"
        38 -> "trop de messages : la radio limite le débit"
        else -> "erreur de routage $code"
    }

    /** Un point de repère Meshtastic (Waypoint, mesh.proto). `icone` : un émoji (point de code). */
    data class Repere(
        val id: Long, val latitude: Double, val longitude: Double, val expire: Long, val nom: String,
        val description: String = "", val icone: Long = 0, val verrouillePar: Long = 0, val de: Long = 0, val recuMs: Long = 0,
    ) {
        val emoji: String get() = if (icone in 1..0x10FFFF) runCatching {
            if (icone < 0x10000) icone.toInt().toChar().toString()
            else { val v = icone - 0x10000; charArrayOf((0xD800 + (v shr 10)).toInt().toChar(), (0xDC00 + (v and 0x3FF)).toInt().toChar()).concatToString() }
        }.getOrDefault("📍") else "📍"
    }

    /** Les statistiques de la radio connectée (LocalStats, telemetry.proto), poussées par la
     * radio au téléphone toutes les quinze minutes. */
    data class StatsLocales(
        val enMarcheS: Long, val occupationCanal: Float?, val emissionPourcent: Float?, val emis: Long, val recus: Long,
        val recusErrones: Long, val enLigne: Int, val total: Int, val doublons: Long, val relayes: Long, val relaisAnnules: Long,
        val emissionsPerdues: Long, val bruitDbm: Int?, val recuesMs: Long = 0,
    )

    private fun flottant(c: Champ?): Float? = c?.nombre?.let { Float.fromBits(it.toInt()) }
    private fun signe32(c: Champ?): Int? = c?.nombre?.toInt()

    /** Pour les tests : la fin de configuration que la radio renvoie à une demande (`ToRadio`
     * champ 3 → `FromRadio` champ 7, même identifiant). */
    fun lireEcho(veutConfig: ByteArray): ByteArray = veutConfig.copyOf().also { it[0] = 0x38 }

    /** Comment un paquet a été entendu : heure (rx_time), SNR, sauts, passage par Internet. */
    data class Entendu(val heure: Long?, val snr: Float?, val sauts: Int?, val parInternet: Boolean, val canal: Int)

    sealed class Evenement {
        data class MonNoeud(val numero: Long) : Evenement()
        data class ConfigTerminee(val identifiant: Long) : Evenement()
        /** Un emplacement de canal de la radio. `role` : 0 désactivé, 1 primaire, 2 secondaire. */
        data class Canal(val index: Int, val nom: String, val role: Int) : Evenement()
        /** `sauts` : hop_start - hop_limit (null sur un firmware trop ancien pour le dire). */
        data class Texte(
            val de: Long, val vers: Long, val canal: Int, val texte: String, val id: Long,
            val sauts: Int? = null, val snr: Float? = null, val rssi: Int? = null, val parInternet: Boolean = false,
            val repondA: Long = 0, val emoji: Boolean = false,
        ) : Evenement()
        /** Réponse de traceroute : nœuds relais à l'aller et au retour, SNR (dB) de chaque saut
         * (le dernier est celui de l'arrivée). Un SNR inconnu vaut null. */
        data class Trajet(val de: Long, val requete: Long, val aller: List<Long>, val snrAller: List<Float?>,
                          val retour: List<Long>, val snrRetour: List<Float?>) : Evenement()
        /** Accusé (port ROUTING) du paquet `requete` ; `erreur` 0 = remis. */
        data class Accuse(val de: Long, val requete: Long, val erreur: Int) : Evenement()
        data class Prive(val de: Long, val canal: Int, val charge: ByteArray) : Evenement()
        /** Position d'un nœud (port 3) ; `latitude` nulle si elle n'est pas donnée. */
        data class Position(val de: Long, val latitude: Double?, val longitude: Double?, val altitude: Int?, val heure: Long,
                            val entendu: Entendu) : Evenement()
        /** Identité d'un nœud (port 4, User). */
        data class Identite(val de: Long, val nomLong: String, val nomCourt: String, val entendu: Entendu) : Evenement()
        /** Télémétrie (port 67) : métriques d'appareil, d'environnement, ou statistiques locales. */
        data class Telemetrie(val de: Long, val batterie: Int?, val tension: Float?, val occupationCanal: Float?,
                              val emissionPourcent: Float?, val enMarcheS: Long?, val temperature: Float?, val humidite: Float?,
                              val pression: Float?, val locales: StatsLocales?, val entendu: Entendu) : Evenement()
        data class RepereRecu(val repere: Repere) : Evenement()
        /** Les voisins qu'un nœud entend (port 71, NeighborInfo) : (nœud, SNR). */
        data class Voisins(val noeud: Long, val voisins: List<Pair<Long, Float?>>) : Evenement()
        /** Un avertissement de la radio (FromRadio.clientNotification). `niveau` : LogRecord.Level. */
        data class Notification(val niveau: Int, val message: String) : Evenement()
        /** Un message rejoué par un routeur Store & Forward (ROUTER_TEXT_BROADCAST / _DIRECT) :
         * expéditeur, identifiant et heure d'origine. */
        data class Differe(val de: Long, val vers: Long, val canal: Int, val texte: String, val id: Long, val repondA: Long,
                           val emoji: Boolean, val heure: Long?) : Evenement()
        /** Ce qu'un routeur Store & Forward dit de lui : battement (période), historique annoncé
         * (nombre de messages, fenêtre en minutes), statistiques, occupé ou en erreur. */
        data class Routeur(val de: Long, val genre: Int, val periode: Int? = null, val messages: Int? = null, val fenetreMin: Int? = null,
                           val enregistres: Int? = null, val retourMax: Int? = null) : Evenement()
        /** Un paquet du test de portée : son texte (« seq 12 »), le signal, l'heure. */
        data class Portee(val de: Long, val texte: String, val snr: Float?, val rssi: Int?, val heure: Long?) : Evenement()
        /** État de la file d'envoi de la radio (FromRadio.queueStatus). */
        data class FileRadio(val resultat: Int, val libres: Int, val taille: Int, val paquet: Long) : Evenement()
        /** Une trame de la poignée de main : elle prouve que la radio parle encore. */
        data object Progression : Evenement()
        data object Autre : Evenement()
    }

    /** Lève `IllegalArgumentException` sur une trame tronquée. */
    fun lire(octets: ByteArray): Evenement {
        val racine = lireChamps(octets)
        racine.champ(3)?.octets?.let { return Evenement.MonNoeud(lireChamps(it).champ(1)?.nombre ?: 0) }
        racine.champ(7)?.nombre?.let { return Evenement.ConfigTerminee(it) }
        racine.champ(10)?.octets?.let { canal ->
            val c = lireChamps(canal)
            val reglages = c.champ(2)?.octets?.let(::lireChamps) ?: emptyList()
            return Evenement.Canal(
                index = (c.champ(1)?.nombre ?: 0).toInt(),
                nom = reglages.champ(3)?.octets?.decodeToString() ?: "",
                role = (c.champ(3)?.nombre ?: 0).toInt(),
            )
        }
        racine.champ(11)?.octets?.let { q ->
            val c = lireChamps(q)
            return Evenement.FileRadio((c.champ(1)?.nombre ?: 0).toInt(), (c.champ(2)?.nombre ?: 0).toInt(),
                (c.champ(3)?.nombre ?: 0).toInt(), c.champ(4)?.nombre ?: 0)
        }
        racine.champ(16)?.octets?.let { n ->
            val c = lireChamps(n)
            val texte = c.champ(4)?.octets?.decodeToString().orEmpty()
            return if (texte.isBlank()) Evenement.Autre else Evenement.Notification((c.champ(3)?.nombre ?: 0).toInt(), texte)
        }
        if (racine.any { it.numero in setOf(4, 5, 9, 13, 15, 17) || it.numero >= 19 }) return Evenement.Progression
        val paquet = racine.champ(2)?.octets ?: return Evenement.Autre
        val p = lireChamps(paquet)
        val decode = p.champ(4)?.octets ?: return Evenement.Autre      // chiffré pour quelqu'un d'autre
        val d = lireChamps(decode)
        val de = p.champ(1)?.nombre ?: 0
        val canal = (p.champ(3)?.nombre ?: 0).toInt()
        val charge = d.champ(2)?.octets ?: ByteArray(0)
        return when ((d.champ(1)?.nombre ?: 0).toInt()) {
            PORT_TEXTE -> {
                val depart = p.champ(15)?.nombre?.toInt() ?: 0
                val restant = p.champ(9)?.nombre?.toInt() ?: 0
                Evenement.Texte(
                    de, p.champ(2)?.nombre ?: 0, canal, charge.decodeToString(), p.champ(6)?.nombre ?: 0,
                    sauts = if (depart > 0 && depart >= restant) depart - restant else null,
                    snr = p.champ(8)?.nombre?.let { Float.fromBits(it.toInt()) }?.takeIf { it != 0f },
                    rssi = p.champ(12)?.nombre?.toInt()?.takeIf { it != 0 },
                    parInternet = (p.champ(14)?.nombre ?: 0) != 0L,
                    repondA = d.champ(7)?.nombre ?: 0, emoji = (d.champ(8)?.nombre ?: 0) != 0L,
                )
            }
            PORT_TRACEROUTE -> {
                val requete = d.champ(6)?.nombre?.takeIf { it != 0L } ?: return Evenement.Autre   // une demande, pas une réponse
                val r = lireChamps(charge)
                Evenement.Trajet(de, requete, fixes32(r, 1), snrs(r, 2), fixes32(r, 3), snrs(r, 4))
            }
            PORT_ROUTAGE -> {
                val routage = lireChamps(charge)
                val requete = d.champ(6)?.nombre ?: return Evenement.Autre
                Evenement.Accuse(de, requete, (routage.champ(3)?.nombre ?: 0).toInt())
            }
            PORT_PRIVE -> Evenement.Prive(de, canal, charge)
            PORT_POSITION, PORT_IDENTITE, PORT_TELEMETRIE, PORT_REPERE, PORT_VOISINS -> lireDonnee(p, de, canal, (d.champ(1)?.nombre ?: 0).toInt(), charge)
            PORT_DIFFERE -> lireDiffere(p, d, de, canal, charge)
            PORT_PORTEE -> Evenement.Portee(de, charge.decodeToString(), p.champ(8)?.nombre?.let { Float.fromBits(it.toInt()) }?.takeIf { it != 0f },
                p.champ(12)?.nombre?.toInt()?.takeIf { it != 0 }, p.champ(7)?.nombre?.takeIf { it != 0L })
            else -> Evenement.Autre
        }
    }

    /** Les paquets lus en direct (28/11/2026) : la liste des nœuds se tient à jour sans relire. */
    private fun lireDonnee(p: List<Champ>, de: Long, canal: Int, port: Int, charge: ByteArray): Evenement {
        val depart = p.champ(15)?.nombre?.toInt() ?: 0
        val restant = p.champ(9)?.nombre?.toInt() ?: 0
        val entendu = Entendu(
            heure = p.champ(7)?.nombre?.takeIf { it != 0L },
            snr = flottant(p.champ(8))?.takeIf { it != 0f },
            sauts = if (depart > 0 && depart >= restant) depart - restant else null,
            parInternet = (p.champ(14)?.nombre ?: 0) != 0L, canal = canal,
        )
        val c = lireChamps(charge)
        return when (port) {
            PORT_POSITION -> {
                val lat = c.champ(1)?.nombre?.toInt()?.takeIf { it != 0 }?.let { it / 1e7 }
                val lon = c.champ(2)?.nombre?.toInt()?.takeIf { it != 0 }?.let { it / 1e7 }
                Evenement.Position(de, lat, lon, signe32(c.champ(3)), c.champ(4)?.nombre ?: 0, entendu)
            }
            PORT_IDENTITE -> Evenement.Identite(de, c.champ(2)?.octets?.decodeToString().orEmpty(), c.champ(3)?.octets?.decodeToString().orEmpty(), entendu)
            PORT_TELEMETRIE -> {
                val app = c.champ(2)?.octets?.let(::lireChamps)
                val env = c.champ(3)?.octets?.let(::lireChamps)
                val loc = c.champ(6)?.octets?.let(::lireChamps)
                Evenement.Telemetrie(
                    de, app?.champ(1)?.nombre?.toInt(), flottant(app?.champ(2)), flottant(app?.champ(3)), flottant(app?.champ(4)),
                    app?.champ(5)?.nombre, flottant(env?.champ(1)), flottant(env?.champ(2)), flottant(env?.champ(3)),
                    loc?.let { l ->
                        fun n(i: Int) = l.champ(i)?.nombre ?: 0L
                        StatsLocales(n(1), flottant(l.champ(2)), flottant(l.champ(3)), n(4), n(5), n(6), n(7).toInt(), n(8).toInt(),
                            n(9), n(10), n(11), n(14), signe32(l.champ(15))?.takeIf { it != 0 })
                    }, entendu)
            }
            PORT_REPERE -> {
                val lat = c.champ(2)?.nombre?.toInt()?.let { it / 1e7 }
                val lon = c.champ(3)?.nombre?.toInt()?.let { it / 1e7 }
                if (lat == null || lon == null) Evenement.Autre
                else Evenement.RepereRecu(Repere(c.champ(1)?.nombre ?: 0, lat, lon, c.champ(4)?.nombre ?: 0,
                    c.champ(6)?.octets?.decodeToString().orEmpty(), c.champ(7)?.octets?.decodeToString().orEmpty(),
                    c.champ(8)?.nombre ?: 0, c.champ(5)?.nombre ?: 0, de))
            }
            PORT_VOISINS -> Evenement.Voisins(c.champ(1)?.nombre ?: de,
                c.filter { it.numero == 4 }.mapNotNull { v -> v.octets?.let(::lireChamps) }
                    .map { v -> (v.champ(1)?.nombre ?: 0L) to flottant(v.champ(2)) }.filter { it.first != 0L })
            else -> Evenement.Autre
        }
    }

    /** StoreAndForward : rr (1), stats (2), history (3), heartbeat (4), text (5). */
    private fun lireDiffere(p: List<Champ>, d: List<Champ>, de: Long, canal: Int, charge: ByteArray): Evenement {
        val sf = lireChamps(charge)
        val rr = (sf.champ(1)?.nombre ?: 0).toInt()
        return when (rr) {
            8, 9 -> {
                val texte = sf.champ(5)?.octets?.decodeToString() ?: return Evenement.Autre
                Evenement.Differe(de, if (rr == 9) DIFFUSION else (p.champ(2)?.nombre ?: 0), canal, texte, p.champ(6)?.nombre ?: 0,
                    d.champ(7)?.nombre ?: 0, (d.champ(8)?.nombre ?: 0) != 0L, p.champ(7)?.nombre?.takeIf { it != 0L })
            }
            1, 2, 4, 5, 6, 7 -> {
                val h = sf.champ(3)?.octets?.let(::lireChamps)
                val b = sf.champ(4)?.octets?.let(::lireChamps)
                val st = sf.champ(2)?.octets?.let(::lireChamps)
                Evenement.Routeur(de, rr, periode = b?.champ(1)?.nombre?.toInt(),
                    messages = h?.champ(1)?.nombre?.toInt(),
                    // ROUTER_HISTORY donne la fenêtre en millisecondes ; les statistiques, en minutes.
                    fenetreMin = h?.champ(2)?.nombre?.let { (it / 60_000).toInt() } ?: st?.champ(9)?.nombre?.toInt(),
                    enregistres = st?.champ(2)?.nombre?.toInt(), retourMax = st?.champ(8)?.nombre?.toInt())
            }
            else -> Evenement.Autre
        }
    }
}
