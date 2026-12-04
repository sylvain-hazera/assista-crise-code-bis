package fr.assistacrise.mobile.domaine

import kotlinx.serialization.Serializable

/** Un message de la messagerie radio (canal du nœud ou message direct), gardé sur le téléphone.
 * Depuis le 26/11/2026 : comment il est arrivé (sauts, signal), son identifiant radio (pour les
 * réponses et réactions Meshtastic) et, pour un message envoyé, ce que la radio en a dit. */
@Serializable
data class MessageConversationRadio(
    val moi: Boolean,
    val auteur: String,
    val texte: String,
    val horodatage: Long,
    val envoye: Boolean = true,
    /** Relais traversés (0 = entendu directement) ; null si inconnu. */
    val sauts: Int? = null,
    /** Signal du dernier saut (dB). */
    val snr: Float? = null,
    val rssi: Int? = null,
    /** MeshCore : arrivé par une route directe (sauts non transmis). */
    val routeDirecte: Boolean = false,
    /** Meshtastic : passé par Internet (MQTT) en chemin. */
    val parInternet: Boolean = false,
    /** Identifiant radio : paquet Meshtastic, ou identifiant local d'un message direct MeshCore. */
    val idRadio: Long = 0,
    /** Le message auquel celui-ci répond (Meshtastic `reply_id`). */
    val repondA: Long = 0,
    /** Message envoyé : ce qu'il est devenu. */
    val statut: StatutEnvoiRadio? = null,
    /** Aller-retour de l'accusé (ms), quand la radio le donne (MeshCore). */
    val delaiMs: Long? = null,
    /** Réactions posées sur ce message : émoji → auteurs. */
    val reactions: Map<String, List<String>> = emptyMap(),
    /** MeshCore : heure d'émission (secondes) que porte la trame ; avec le texte et le nom radio
     * de l'auteur, elle désigne le message dans une réaction (ReactionsRadio). */
    val horodatageRadio: Long = 0,
    /** Nom radio de l'auteur sur un canal (le mien pour un message envoyé). */
    val nomRadio: String? = null,
    /** Message envoyé : le texte tel qu'il est parti (premier morceau), s'il diffère de `texte`. */
    val texteEmis: String? = null,
    /** MeshCore (27/11/2026) : les chemins par lesquels le message a été entendu, le premier
     * étant celui que la radio a retenu ; vide si inconnu. */
    val trajets: List<TrajetRadio> = emptyList(),
    /** MeshCore : désigne la charge du message, pour y joindre les copies relayées entendues ensuite. */
    val signatureRadio: String? = null,
    /** Message envoyé (28/11/2026) : pourquoi il n'a pas été remis, en clair. */
    val raison: String? = null,
    /** Message direct MeshCore renvoyé faute d'accusé : (essai en cours, nombre d'essais). */
    val essai: Int? = null,
    val essais: Int? = null,
    /** Meshtastic (28/11/2026) : rejoué par un routeur Store & Forward, à son heure d'origine. */
    val differe: Boolean = false,
    /** Bouton « Reçu » (03/12/2026) : qui a accusé réception de mon message de canal… */
    val recuPar: List<String> = emptyList(),
    /** …et, pour un message reçu, si j'ai déjà envoyé mon « ✓ R-xxxx ». */
    val recuEnvoye: Boolean = false,
) {
    /** MeshCore, canal : la référence « Reçu » du message (RadioCrise.reference), calculable
     * par tous ceux qui l'ont reçu ; null sans heure d'émission ou sans nom radio. */
    val referenceRecu: String? get() =
        if (horodatageRadio == 0L || nomRadio.isNullOrBlank()) null
        else RadioCrise.reference(horodatageRadio, "$nomRadio: ${texteEmis ?: texte}")

    /** Mon message de canal MeshCore : les répéteurs qu'on a entendus le relayer (le dernier relais
     * de chaque copie entendue, sans doublon). */
    val repeteursEntendus: List<String> get() = trajets.mapNotNull { it.relais.lastOrNull() }.distinct()

    /**
     * Ce qu'est devenu un message que j'ai envoyé, comme les applications officielles :
     * « relayé par 3 répéteurs », « reçu ✓ en 1,2 s », « nouvel essai 2/4 », « non remis : … ».
     * `maintenant` : passé 30 s sans copie relayée, un message de canal MeshCore n'a été entendu
     * relayé par personne. `canal` : conversation de canal (sinon message direct).
     */
    fun etatEnvoi(maintenant: Long, canal: Boolean, meshCore: Boolean): String {
        if (!moi) return ""
        if (!envoye) return "non parti"
        val n = repeteursEntendus.size
        return when (statut) {
            StatutEnvoiRadio.RECU -> StatutEnvoiRadio.RECU.libelle + (delaiMs?.let { " en " + ((kotlin.math.round(it / 100.0) / 10.0).toString().replace('.', ',')) + " s" } ?: "")
            // Meshtastic, canal : personne n'a retransmis — des voisins muets l'ont peut-être entendu.
            StatutEnvoiRadio.ECHEC -> if (canal && raison?.startsWith("aucun voisin") == true) "envoyé · $raison"
                                      else "non remis" + (raison?.let { " : $it" } ?: "")
            StatutEnvoiRadio.NOUVEL_ESSAI -> "pas d'accusé, nouvel essai" + (if (essai != null && essais != null) " $essai/$essais" else "")
            StatutEnvoiRadio.RELAYE -> if (canal) "relayé dans le réseau" else "relayé, accusé du destinataire attendu"
            else -> when {
                canal && meshCore && n > 0 -> "relayé par $n répéteur" + (if (n > 1) "s" else "")
                canal && meshCore && maintenant - horodatage > 30_000 -> "envoyé · aucun relais entendu"
                !canal && idRadio != 0L -> "envoyé, accusé attendu"
                else -> StatutEnvoiRadio.PARTI.libelle
            }
        }
    }

    /** Le texte qui a circulé sur la radio. */
    val texteRadio: String get() = texteEmis ?: texte

    /** « 2 sauts · SNR 5,5 dB · −92 dBm » : ce que les applications officielles affichent. */
    fun reception(): String = listOfNotNull(
        when {
            routeDirecte -> "route directe"
            sauts == 0 -> "direct"
            sauts != null -> "$sauts saut" + if (sauts > 1) "s" else ""
            else -> null
        },
        snr?.let { "SNR " + ((kotlin.math.round(it * 10) / 10.0).toString().removeSuffix(".0").replace('.', ',')) + " dB" },
        rssi?.let { "${it} dBm".replace('-', '−') },
        if (parInternet) "via Internet" else null,
        if (differe) "en différé, rejoué par un routeur" else null,
    ).joinToString(" · ")
}

/** Un chemin entendu : les empreintes des relais (hexadécimal), de l'émetteur vers moi. */
@Serializable
data class TrajetRadio(val relais: List<String>, val snr: Float? = null, val rssi: Int? = null)

/** Ce que devient un message radio envoyé (26/11/2026). */
@Serializable
enum class StatutEnvoiRadio(val libelle: String) {
    /** Parti de la radio, sans accusé (canal : personne n'accuse réception). */
    PARTI("envoyé"),
    /** Message direct : un relais l'a pris en charge, le destinataire n'a pas encore confirmé. */
    RELAYE("relayé"),
    RECU("reçu ✓"),
    ECHEC("non remis"),
    /** Message direct MeshCore sans accusé à temps : la radio le renvoie (28/11/2026). */
    NOUVEL_ESSAI("nouvel essai"),
}

/**
 * Une conversation sans les trames reçues deux fois (28/11/2026) : même auteur, même texte, même
 * heure d'émission (MeshCore), ou même identifiant de paquet (Meshtastic). Le premier exemplaire
 * reste, avec les chemins des deux. Mes propres messages ne sont jamais touchés.
 */
fun sansDoublons(messages: List<MessageConversationRadio>): List<MessageConversationRadio> {
    val gardes = ArrayList<MessageConversationRadio>(messages.size)
    for (m in messages) {
        val i = if (m.moi) -1 else gardes.indexOfLast { g -> !g.moi && when {
            m.idRadio != 0L -> g.idRadio == m.idRadio
            m.horodatageRadio != 0L -> g.horodatageRadio == m.horodatageRadio && g.texte == m.texte && g.auteur == m.auteur
            else -> false
        } }
        if (i < 0) gardes += m
        else gardes[i] = gardes[i].copy(trajets = (gardes[i].trajets + m.trajets.filter { t -> gardes[i].trajets.none { it.relais == t.relais } }).take(16))
    }
    return gardes
}

/**
 * Un message reçu par le serveur (« via Internet », 04/12/2026) est-il déjà dans la conversation ?
 * Même texte, à moins de `ecartMs` : entendu aussi par ma radio (même auteur, ou auteur inconnu
 * d'un côté), ou c'est le mien qui revient par Internet.
 */
fun dejaDansLaConversation(liste: List<MessageConversationRadio>, auteur: String, texte: String, quandMs: Long,
                           ecartMs: Long = 10 * 60_000L): Boolean {
    val t = texte.trim()
    return liste.any { m ->
        kotlin.math.abs(m.horodatage - quandMs) <= ecartMs && (m.texte.trim() == t || m.texteEmis?.trim() == t) &&
            (m.moi || auteur.isBlank() || m.auteur.isBlank() || m.auteur == auteur)
    }
}
