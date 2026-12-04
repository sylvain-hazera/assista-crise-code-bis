package fr.assistacrise.mobile.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.Badge
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.LiaisonRadio
import fr.assistacrise.mobile.MessagerieRadio
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.lien.PiloteMeshCore
import fr.assistacrise.mobile.lien.PiloteMeshtastic
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Une ligne de la liste : un canal du nœud, ou un contact. */
private data class Entree(val cle: String, val nom: String, val detail: String)

/** Le nom en clair d'un canal (04/12/2026) : « Alertes crises », « Équipe Les Cuves »,
 * « Crise en cours » ; null pour un autre canal, affiché sous son nom technique. */
internal fun libelleCanalRadio(modele: ModeleApplication, nom: String, index: Int): String? {
    if (fr.assistacrise.mobile.domaine.RadioCrise.estCanalAnnonces(nom)) return "Alertes crises"
    modele.equipeDuCanalRadio(index)?.let { return "Équipe ${it.nom}" }
    val crise = modele.equipes.value.mapNotNull { it.canalCrise }.any { cc ->
        listOfNotNull(cc.meshcore, cc.meshtastic).any { it.removePrefix("#").equals(nom.removePrefix("#"), ignoreCase = true) } }
    return if (crise) "Crise en cours" else null
}

/**
 * La radio dans l'écran Équipes (22/11/2026), pour l'utilisateur radio avancé : tous les canaux
 * du nœud connecté, et ses contacts (recherche par nom), chacun ouvrant une conversation.
 */
@Composable
fun PanneauRadio(modele: ModeleApplication) {
    val etats by modele.radios.collectAsStateWithLifecycle()
    val etat by modele.radio.collectAsStateWithLifecycle()
    val avance by modele.radioAvance.collectAsStateWithLifecycle()
    val conversations by modele.conversationsRadio.collectAsStateWithLifecycle()
    val nonLus by modele.nonLusRadio.collectAsStateWithLifecycle()
    val mentions by modele.mentionsRadio.collectAsStateWithLifecycle()
    var onglet by rememberSaveable { mutableStateOf(0) }
    var recherche by rememberSaveable { mutableStateOf("") }
    // Toute radio connectée, plus seulement en mode avancé (23/11/2026) : ses canaux sont des
    // moyens de conversation comme les autres. Le mode avancé garde les réglages.
    if (etats.none { it.phase == LiaisonRadio.Phase.PRETE }) return
    if (etat.phase != LiaisonRadio.Phase.PRETE) {
        etats.firstOrNull { it.phase == LiaisonRadio.Phase.PRETE }?.protocole?.let { p -> LaunchedEffect(p) { modele.choisirRadio(p) } }
        return
    }
    val pilote = modele.piloteRadio ?: return
    val pr = pilote.protocole
    fun k(reste: String) = MessagerieRadio.cle(pr, reste)

    val canaux = pilote.canaux.map { c ->
        libelleCanalRadio(modele, c.nom, c.index).let { clair ->
            Entree(k("c:${c.index}"), clair ?: c.nom, if (clair != null) "${c.nom} · canal ${c.index}" else "Canal ${c.index}")
        }
    }
    val contacts = when (pilote) {
        is PiloteMeshtastic -> avance.noeuds.values.filter { it.numero != avance.monNoeud }.sortedByDescending { it.dernierContact ?: 0 }
            .map { Entree(k("d:${it.identifiant}"), it.nomLong.ifBlank { it.identifiant }, listOfNotNull(it.nomCourt.takeIf { s -> s.isNotBlank() }, it.identifiant, it.sauts?.let { s -> "$s saut(s)" }).joinToString(" · ")) }
        is PiloteMeshCore -> avance.contacts.values.sortedByDescending { it.derniereAnnonce }
            .map { Entree(k("d:${it.pubkeyHex.take(12)}"), it.nom.ifBlank { it.pubkeyHex.take(12) }, "${it.genre} · ${it.libelleChemin}") }
        else -> emptyList()
    }
    // Les conversations directes avec quelqu'un qui n'est plus dans la liste restent ouvrables.
    val orphelines = conversations.keys.filter { it.startsWith(k("d:")) && contacts.none { c -> c.cle == it } }
        .map { Entree(it, modele.nomDuContactRadio(it), "Conversation") }

    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Text("Radio ${etat.protocole?.libelle ?: ""} · ${etat.nom ?: ""}", style = MaterialTheme.typography.titleMedium)
            // Le moyen (Meshtastic, MeshCore), avec ses non-lus et ses mentions ; deux radios sur
            // le téléphone : on choisit celle qu'on regarde.
            val pretes = etats.withIndex().filter { it.value.phase == LiaisonRadio.Phase.PRETE }
            val choisie = modele.liaisonChoisie.id
            Row(Modifier.padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                pretes.forEach { (i, e) ->
                    val p = e.protocole ?: return@forEach
                    val id = modele.idLiaison(i) ?: return@forEach
                    val nonLu = nonLus.filterKeys { it.startsWith(p.name + "|") }.values.sum()
                    val mention = mentions.filterKeys { it.startsWith(p.name + "|") }.values.sum()
                    FilterChip(selected = id == choisie, onClick = { modele.choisirLiaison(id) },
                        label = { Text(modele.libelleLiaison(i)) }, trailingIcon = { PastilleNonLus(nonLu, mention) })
                }
            }
            TabRow(selectedTabIndex = onglet) {
                Tab(selected = onglet == 0, onClick = { onglet = 0 }, text = { Text("Canaux (${canaux.size})") })
                Tab(selected = onglet == 1, onClick = { onglet = 1 }, text = { Text("Contacts (${contacts.size})") })
            }
            if (onglet == 1) {
                OutlinedTextField(recherche, { recherche = it }, label = { Text("Rechercher par nom") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth().padding(top = 6.dp))
            }
            val liste = if (onglet == 0) canaux else (contacts + orphelines).filter {
                recherche.isBlank() || it.nom.contains(recherche.trim(), ignoreCase = true) || it.detail.contains(recherche.trim(), ignoreCase = true)
            }
            if (liste.isEmpty()) Text(if (onglet == 0) "Aucun canal sur cette radio." else "Aucun contact.", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(8.dp))
            liste.take(60).forEach { e ->
                Row(Modifier.fillMaxWidth().clickable { modele.ouvrirConversationRadio(e.cle) }.padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(e.nom, style = MaterialTheme.typography.bodyLarge)
                        val dernier = conversations[e.cle]?.lastOrNull()
                        Text(dernier?.let { "${if (it.moi) "Moi" else it.auteur.ifBlank { "?" }} : ${it.texte}" } ?: e.detail,
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                    }
                    PastilleNonLus(nonLus[e.cle] ?: 0, mentions[e.cle] ?: 0)
                }
                HorizontalDivider()
            }
            if (liste.size > 60) Text("… affinez la recherche (${liste.size} résultats).", style = MaterialTheme.typography.bodySmall)
        }
    }
}

/** Une conversation radio : un canal du nœud, ou un échange direct. */
@Composable
fun EcranConversationRadio(modele: ModeleApplication) {
    val cle = modele.conversationRadio ?: return
    val conversations by modele.conversationsRadio.collectAsStateWithLifecycle()
    val messages = conversations[cle].orEmpty()
    val (protocole, reste) = MessagerieRadio.lireCle(cle) ?: return
    val canal = reste.startsWith("c:")
    val pilote = modele.piloteDe(protocole)
    val titre = if (canal) pilote?.canaux?.firstOrNull { "c:${it.index}" == reste }
        ?.let { libelleCanalRadio(modele, it.nom, it.index) ?: "Canal « ${it.nom} »" } ?: "Canal ${reste.removePrefix("c:")}"
                else modele.nomDuContactRadio(cle)
    var texte by rememberSaveable(cle) { mutableStateOf("") }
    var repondreA by androidx.compose.runtime.remember(cle) { mutableStateOf<fr.assistacrise.mobile.domaine.MessageConversationRadio?>(null) }
    var trajetDe by androidx.compose.runtime.remember(cle) { mutableStateOf<fr.assistacrise.mobile.domaine.MessageConversationRadio?>(null) }
    trajetDe?.let { m ->
        val contacts = (pilote as? fr.assistacrise.mobile.lien.PiloteMeshCore)?.avance?.contacts?.values.orEmpty()
        val infos = (pilote as? fr.assistacrise.mobile.lien.PiloteMeshCore)?.avance?.infosMeshCore
        DialogueTrajet(m, contacts, infos?.let { "${it.version.ifBlank { "version ${it.codeVersion}" }} du ${it.dateConstruction}" }) { trajetDe = null }
    }
    val defilement = rememberLazyListState()
    LaunchedEffect(messages.size) { if (messages.isNotEmpty()) defilement.animateScrollToItem(messages.size - 1) }
    val heure = SimpleDateFormat("dd/MM HH:mm", Locale.FRANCE)
    // L'heure, relue toutes les cinq secondes : passé 30 s, « aucun relais entendu » (28/11/2026).
    var maintenant by androidx.compose.runtime.remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(cle) { while (true) { kotlinx.coroutines.delay(5_000); maintenant = System.currentTimeMillis() } }
    val meshCore = protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE

    Column(Modifier.fillMaxSize().imePadding()) {
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = modele::fermerConversationRadio) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Retour") }
            Column(Modifier.weight(1f)) {
                Text(titre, style = MaterialTheme.typography.titleMedium)
                Text("${protocole.libelle} · " + if (canal) "tous ceux qui ont ce canal l'entendent" else "message direct, par la radio",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            // Un canal sonne si on le demande (les messages directs sonnent toujours).
            if (canal) {
                var sonne by rememberSaveable(cle) { mutableStateOf(modele.canalRadioNotifie(cle)) }
                IconButton(onClick = { sonne = !sonne; modele.notifierCanalRadio(cle, sonne) }) {
                    // Seule l'icône « cloche » est dans la bibliothèque de base : barrée = estompée.
                    Icon(Icons.Filled.Notifications, if (sonne) "Ne plus notifier ce canal" else "Notifier les messages de ce canal",
                        tint = if (sonne) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f))
                }
            }
        }
        LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp), state = defilement, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(messages) { m ->
                Box(Modifier.fillMaxWidth(), contentAlignment = if (m.moi) Alignment.CenterEnd else Alignment.CenterStart) {
                  AvecMenuMessage(m.auteur, m.texte, m.moi, { repondreA = m }, { texte = taguer(texte, m.auteur) },
                      surReagir = if (modele.reactionRadioPossible(cle, m)) { e -> modele.reagirALaRadio(cle, m, e) } else null,
                      surTrajet = if (meshCore && (!m.moi || m.trajets.isNotEmpty())) { { trajetDe = m } } else null) {
                    Column(Modifier.widthIn(max = 300.dp).background(
                        if (m.moi) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(12.dp)).padding(10.dp)) {
                        if (!m.moi && m.auteur.isNotBlank()) Text(m.auteur, style = MaterialTheme.typography.labelMedium)
                        // Réponse native (Meshtastic reply_id) : le message visé, en bref.
                        m.repondA.takeIf { it != 0L }?.let { id -> messages.lastOrNull { it.idRadio == id } }?.let { v ->
                            Text("↪ ${if (v.moi) "Moi" else v.auteur} : ${v.texte.take(40)}${if (v.texte.length > 40) "…" else ""}",
                                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        // Un marqueur (format MeshCore SAR) se lit en clair ; il est aussi sur la carte.
                        val marqueur = fr.assistacrise.mobile.domaine.MarqueursRadio.lire(m.texte)
                        if (marqueur != null) {
                            Text("📍 ${marqueur.emoji} ${fr.assistacrise.mobile.domaine.MarqueursRadio.libelleDe(marqueur)}" +
                                (fr.assistacrise.mobile.domaine.MarqueursRadio.noteLibre(marqueur)?.let { " · $it" } ?: ""),
                                style = MaterialTheme.typography.bodyMedium)
                            Text("Marqueur sur la carte · ${"%.5f".format(java.util.Locale.ROOT, marqueur.latitude)}, ${"%.5f".format(java.util.Locale.ROOT, marqueur.longitude)}",
                                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        } else Text(m.texte, style = MaterialTheme.typography.bodyMedium)
                        if (m.reactions.isNotEmpty()) {
                            Text(m.reactions.entries.joinToString("  ") { (e, qui) -> if (qui.size > 1) "$e ${qui.size}" else e },
                                style = MaterialTheme.typography.bodyMedium,
                                modifier = Modifier.semantics { contentDescription = m.reactions.entries.joinToString(" ; ") { (e, qui) -> "$e : ${qui.joinToString(", ")}" } })
                        }
                        // Reçu : sauts et signal (comme les applications officielles) ; envoyé : ce qu'il est
                        // devenu — « relayé par 3 répéteurs », « nouvel essai 2/4 », « non remis : … » (28/11/2026).
                        val etat = if (m.moi) m.etatEnvoi(maintenant, canal, meshCore) else m.reception()
                        val nonRemis = m.moi && (!m.envoye || (m.statut == fr.assistacrise.mobile.domaine.StatutEnvoiRadio.ECHEC &&
                            !etat.startsWith("envoyé")))
                        Text(listOf(heure.format(Date(m.horodatage)), etat).filter { it.isNotBlank() }.joinToString(" · ") +
                                if (m.moi && m.trajets.isNotEmpty()) "  ›" else "",
                            style = MaterialTheme.typography.labelSmall,
                            color = if (nonRemis) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = if (m.moi && m.trajets.isNotEmpty()) Modifier.clickable { trajetDe = m } else Modifier)
                        if (nonRemis) {
                            androidx.compose.material3.TextButton(onClick = { modele.renvoyerALaRadio(cle, m) },
                                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 0.dp)) { Text("Renvoyer") }
                        }
                        // Bouton « Reçu » (03/12/2026) : discret, mais un vrai bouton.
                        if (m.moi && m.recuPar.isNotEmpty()) {
                            Text("✓ reçu par ${m.recuPar.joinToString(", ")}", style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.tertiary)
                        }
                        if (!m.moi && m.recuEnvoye) {
                            Text("✓ reçu", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        } else if (!m.moi && modele.recuPossible(cle, m)) {
                            androidx.compose.material3.TextButton(onClick = { modele.accuserALaRadio(cle, m) },
                                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 0.dp),
                                modifier = Modifier.semantics { contentDescription = "Répondre reçu sur la radio" }) { Text("✓ Reçu") }
                        }
                    }
                  }
                }
            }
        }
        repondreA?.let { r -> BandeauReponse(if (r.moi) "" else r.auteur, r.texte) { repondreA = null } }
        // Taille d'un message radio (26/11/2026) : au-delà, il part en plusieurs morceaux.
        val aEnvoyer = repondreA?.let { r -> fr.assistacrise.mobile.domaine.Mentions.reponseRadio(if (r.moi) "" else r.auteur, texte) } ?: texte.trim()
        val limite = if (protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE) (if (canal) 133 - ((pilote?.identite?.length ?: 10) + 2) else 150) else 200
        val octets = aEnvoyer.encodeToByteArray().size
        if (texte.isNotBlank()) {
            Text("$octets / $limite octets" + if (octets > limite) " · partira en ${(octets + limite - 1) / limite} messages" else "",
                Modifier.padding(horizontal = 12.dp), style = MaterialTheme.typography.labelSmall,
                color = if (octets > limite) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(texte, { texte = it }, label = { Text("Message") }, modifier = Modifier.weight(1f), maxLines = 4)
            IconButton(enabled = texte.isNotBlank(), onClick = {
                // Réponse à la manière des applications MeshCore : « @[Nom] texte » ; en Meshtastic,
                // la réponse native (reply_id) part en plus.
                modele.ecrireALaRadio(cle, aEnvoyer, repondreA?.idRadio ?: 0)
                texte = ""; repondreA = null
            }) {
                Icon(Icons.AutoMirrored.Filled.Send, "Envoyer")
            }
        }
    }
}

/**
 * Le trajet d'un message MeshCore reçu (27/11/2026) : les relais, de l'auteur jusqu'à moi, tels
 * que la radio les a entendus. Une empreinte de relais ne fait qu'un octet : plusieurs contacts
 * peuvent y répondre, on les cite tous.
 */
@Composable
private fun DialogueTrajet(m: fr.assistacrise.mobile.domaine.MessageConversationRadio,
                           contacts: Collection<fr.assistacrise.mobile.lien.meshcore.AdminMeshCore.Contact>,
                           firmware: String? = null, fermer: () -> Unit) {
    fun relais(h: String): String {
        val noms = contacts.filter { it.pubkeyHex.startsWith(h, ignoreCase = true) }.map { it.nom.ifBlank { it.pubkeyHex.take(8) } }
        return when {
            noms.isEmpty() -> "relais $h"
            noms.size == 1 -> noms[0]
            noms.size <= 3 -> noms.joinToString(" ou ") + " ($h)"
            else -> "relais $h (${noms.size} contacts possibles)"
        }
    }
    fun signal(t: fr.assistacrise.mobile.domaine.TrajetRadio) = listOfNotNull(
        t.snr?.let { "SNR " + "%.1f".format(it).removeSuffix(",0").replace('-', '−') + " dB" },
        t.rssi?.let { "$it dBm".replace('-', '−') }).joinToString(" · ")
    val auteur = if (m.moi) "Moi" else m.auteur.ifBlank { "Auteur" }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = fermer,
        title = { Text(if (m.moi) "Relayé par ${m.repeteursEntendus.size} répéteur${if (m.repeteursEntendus.size > 1) "s" else ""}" else "Trajet du message") },
        text = {
            Column(Modifier.verticalScroll(androidx.compose.foundation.rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                when {
                    // Mon message (28/11/2026) : chaque copie relayée que ma radio a entendue, et son chemin.
                    m.moi -> {
                        Text("Ce que ma radio a entendu après l'envoi : chaque copie relayée, avec les répéteurs qu'elle a traversés. " +
                            "Le dernier relais est celui que ma radio a entendu.", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        m.trajets.forEach { t ->
                            Column {
                                Text((listOf("Moi") + t.relais.map(::relais) + "ma radio").joinToString(" → "), style = MaterialTheme.typography.bodyMedium)
                                Text("${t.relais.size} relais" + signal(t).takeIf { it.isNotBlank() }?.let { " · entendu à $it" }.orEmpty(),
                                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                    m.routeDirecte -> Text("Arrivé par une route directe (chemin déjà connu entre vous) : la radio ne dit pas par quels relais.")
                    // wadamesh ne transmet en Bluetooth la trame d'un message reçu (et donc son chemin)
                    // que depuis la beta_107 du 25/11/2026 ; avant, seulement avec le journal complet.
                    m.trajets.isEmpty() -> Text("Trajet inconnu : la radio ne l'a pas transmis." +
                        (m.sauts?.let { s -> if (s == 0) " Il a été entendu directement, sans relais." else " Il est passé par $s relais." } ?: "") +
                        "\n\nCauses possibles : message reçu pendant une coupure Bluetooth, ou remis plus tard par la radio ; " +
                        "T-Deck sous wadamesh antérieur à la beta_107 (25/11/2026) : mettre à jour le firmware, ou activer " +
                        "Radio avancée › Réglages › journal radio complet." +
                        (firmware?.let { "\n\nFirmware de cette radio : $it." } ?: ""))
                    else -> m.trajets.forEachIndexed { i, t ->
                        Column {
                            Text(if (i == 0) "Chemin retenu par la radio" else "Entendu aussi par",
                                style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                            Text((listOf(auteur) + t.relais.map(::relais) + "Moi").joinToString(" → "), style = MaterialTheme.typography.bodyMedium)
                            Text((if (t.relais.isEmpty()) "entendu directement, sans relais" else "${t.relais.size} relais") +
                                signal(t).takeIf { it.isNotBlank() }?.let { " · dernier saut : $it" }.orEmpty(),
                                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            }
        },
        confirmButton = { androidx.compose.material3.TextButton(onClick = fermer) { Text("Fermer") } },
    )
}
