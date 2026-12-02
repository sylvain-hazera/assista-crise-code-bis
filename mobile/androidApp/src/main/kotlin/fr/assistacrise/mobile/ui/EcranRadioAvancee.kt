package fr.assistacrise.mobile.ui

import android.graphics.Bitmap
import android.util.Base64
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.ExposedDropdownMenuDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.MenuAnchorType
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.RechercheNoeud
import fr.assistacrise.mobile.lien.PiloteMeshtastic
import fr.assistacrise.mobile.lien.PiloteRadio
import fr.assistacrise.mobile.lien.Protocole
import fr.assistacrise.mobile.lien.depuisHex
import fr.assistacrise.mobile.lien.enHex
import fr.assistacrise.mobile.lien.meshcore.AdminMeshCore
import fr.assistacrise.mobile.lien.meshcore.MeshCore
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import fr.assistacrise.mobile.lien.meshtastic.AdminMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.CanalMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.ChampReglage
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import fr.assistacrise.mobile.lien.meshtastic.SchemaMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.SectionReglage
import fr.assistacrise.mobile.lien.meshtastic.TypeReglage
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * « Utilisateur radio avancé » (22/11/2026) : l'intégralité des menus de la radio connectée,
 * Meshtastic ou MeshCore — canaux, contacts, réglages, outils. Chaque écriture est résumée et
 * confirmée ; ce qui peut couper la radio du réseau demande une confirmation renforcée ; la
 * radio est relue après chaque écriture, pour afficher ce qu'elle a réellement gardé.
 */
@Composable
fun EcranRadioAvancee(modele: ModeleApplication) {
    val etats by modele.radios.collectAsStateWithLifecycle()
    val etat by modele.radio.collectAsStateWithLifecycle()
    val avance by modele.radioAvance.collectAsStateWithLifecycle()
    var onglet by rememberSaveable { mutableStateOf(0) }
    val pilote = modele.piloteRadio

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { modele.aller(Ecran.COMPTE) }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Retour") }
            Column(Modifier.weight(1f)) {
                Text("Radio avancée", style = MaterialTheme.typography.titleLarge)
                Text("${etat.nom ?: "Radio"} · ${etat.protocole?.libelle ?: "non connectée"}", style = MaterialTheme.typography.bodySmall)
            }
            TextButton(onClick = modele::relireLaRadio) { Text("Relire") }
        }
        if (pilote == null || !pilote.prete) {
            Text("Connectez d'abord une radio (écran Compte).", modifier = Modifier.padding(16.dp))
            return@Column
        }
        // Deux radios sur le téléphone (23/11/2026) : on choisit celle qu'on règle.
        val pretes = etats.withIndex().filter { it.value.phase == fr.assistacrise.mobile.LiaisonRadio.Phase.PRETE }
        val choisie = modele.liaisonChoisie.id
        if (pretes.size > 1) Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            pretes.forEach { (i, _) ->
                val id = modele.idLiaison(i) ?: return@forEach
                androidx.compose.material3.FilterChip(selected = id == choisie, onClick = { modele.choisirLiaison(id) }, label = { Text(modele.libelleLiaison(i)) })
            }
        }
        if (modele.zone.collectAsStateWithLifecycle().value == fr.assistacrise.mobile.donnees.Session.DEMO) {
            Text("Formation : la radio est réelle. Ce que vous modifiez ici est vraiment écrit sur la radio.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp))
        }
        avance.derniereReponse?.let { Text("Dernière réponse de la radio : $it", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(horizontal = 16.dp)) }
        // Ce que la radio signale (28/11/2026) : carnet plein, file d'envoi pleine, avertissement.
        var masque by rememberSaveable { mutableStateOf(0L) }
        avance.avertissement?.takeIf { it.second > masque }?.let { (texte, ms) ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                colors = androidx.compose.material3.CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
                Row(Modifier.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("$texte (${ilYA(ms)})", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f),
                        color = MaterialTheme.colorScheme.onErrorContainer)
                    TextButton(onClick = { masque = ms }) { Text("Masquer") }
                }
            }
        }
        LienRadioEnAttente(modele, pilote, avance)
        JournalDesCoupures(modele)
        TabRow(selectedTabIndex = onglet) {
            listOf("Canaux", "Contacts", "Réglages", "Outils").forEachIndexed { i, nom ->
                Tab(selected = onglet == i, onClick = { onglet = i }, text = { Text(nom) })
            }
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            when (pilote.protocole) {
                Protocole.MESHTASTIC -> when (onglet) {
                    0 -> CanauxMeshtastic(modele, pilote as PiloteMeshtastic, avance)
                    1 -> ContactsMeshtastic(modele, pilote as PiloteMeshtastic, avance)
                    2 -> ReglagesMeshtastic(modele, pilote as PiloteMeshtastic, avance)
                    else -> OutilsMeshtastic(modele, pilote as PiloteMeshtastic)
                }
                Protocole.MESHCORE -> when (onglet) {
                    0 -> CanauxMeshCore(modele, avance)
                    1 -> ContactsMeshCore(modele, pilote as fr.assistacrise.mobile.lien.PiloteMeshCore, avance)
                    2 -> ReglagesMeshCore(modele, avance)
                    else -> OutilsMeshCore(modele)
                }
            }
        }
    }
}

// ── Confirmations ──

@Composable
private fun Confirmer(titre: String, texte: String, sensible: Boolean, surOui: () -> Unit, surNon: () -> Unit) {
    var etape by remember { mutableStateOf(0) }
    AlertDialog(
        onDismissRequest = surNon,
        title = { Text(if (etape == 0) titre else "Êtes-vous sûr ?") },
        text = {
            Text(if (etape == 0) texte else "Ce réglage peut couper la radio du réseau de votre équipe : elle n'entendra plus ses coéquipiers tant qu'elle ne sera pas réglée comme eux. À ne faire qu'en connaissance de cause.")
        },
        confirmButton = {
            TextButton(onClick = { if (sensible && etape == 0) etape = 1 else surOui() }) { Text(if (sensible && etape == 0) "Continuer" else "Envoyer à la radio") }
        },
        dismissButton = { TextButton(onClick = surNon) { Text("Annuler") } },
    )
}

@Composable
private fun ConfirmerEffacement(titre: String, texte: String, surOui: () -> Unit, surNon: () -> Unit) {
    var saisie by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = surNon,
        title = { Text(titre) },
        text = {
            Column {
                Text(texte)
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(saisie, { saisie = it }, label = { Text("Tapez EFFACER pour confirmer") }, singleLine = true)
            }
        },
        confirmButton = { TextButton(enabled = saisie.trim() == "EFFACER", onClick = surOui) { Text("Effacer") } },
        dismissButton = { TextButton(onClick = surNon) { Text("Annuler") } },
    )
}

/**
 * Toucher au canal d'une équipe (23/11/2026) : « il faut s'aligner sur les canaux, vu qu'on en a
 * peu, pour éviter la perte de données ». Ce canal est celui que la plateforme installe pour
 * l'équipe, et que les ponts écoutent : le modifier ou le retirer coupe ce téléphone des
 * messages radio de l'équipe. Confirmation renforcée, conséquences dites.
 */
@Composable
private fun GardeCanalDEquipe(equipe: String, action: String, surOui: () -> Unit, surNon: () -> Unit) {
    var saisie by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = surNon,
        title = { Text("Canal de l'équipe $equipe") },
        text = {
            Column {
                Text("Ce canal est géré par la plateforme : c'est par lui que l'équipe $equipe, le poste de commandement " +
                    "et les ponts radio se parlent. Si vous le $action, les messages radio de l'équipe n'arriveront plus " +
                    "sur cette radio, et les vôtres ne leur parviendront plus par radio. La plateforme le réinstallera " +
                    "tel quel à la prochaine mise à jour de l'équipe.")
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(saisie, { saisie = it }, label = { Text("Tapez CONFIRMER pour continuer") }, singleLine = true)
            }
        },
        confirmButton = { TextButton(enabled = saisie.trim().uppercase() == "CONFIRMER", onClick = surOui) { Text("Continuer") } },
        dismissButton = { TextButton(onClick = surNon) { Text("Annuler") } },
    )
}

@Composable
private fun MentionCanalDEquipe(equipe: String?) {
    if (equipe != null) Text("Canal de l'équipe $equipe — géré par la plateforme", style = MaterialTheme.typography.labelMedium,
        color = MaterialTheme.colorScheme.tertiary)
}

// ── Meshtastic ──

@Composable
private fun CanauxMeshtastic(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    var edite by remember { mutableStateOf<CanalMeshtastic?>(null) }
    var garde by remember { mutableStateOf<CanalMeshtastic?>(null) }
    val presse = LocalClipboardManager.current
    Text("Huit emplacements. Le canal primaire porte le préréglage radio ; les clés ne sont jamais affichées.", style = MaterialTheme.typography.bodySmall)
    (0 until 8).forEach { i ->
        val c = avance.canauxMeshtastic[i] ?: CanalMeshtastic(i, "", 0)
        Card(Modifier.fillMaxWidth()) {
            Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("$i · ${c.nom.ifBlank { if (c.role == 1) "Primaire (sans nom)" else "—" }}", style = MaterialTheme.typography.bodyLarge)
                    Text("${listOf("Désactivé", "Primaire", "Secondaire")[c.role.coerceIn(0, 2)]} · clé ${AdminMeshtastic.pskLisible(c.psk)}", style = MaterialTheme.typography.bodySmall)
                    MentionCanalDEquipe(modele.equipeDuCanalRadio(i)?.nom)
                }
                TextButton(onClick = { if (modele.equipeDuCanalRadio(i) != null) garde = c else edite = c }) { Text("Modifier") }
            }
        }
    }
    lienDePartage(avance)?.let { lien ->
        Text("Partager les canaux (lien et QR code des applications officielles)", style = MaterialTheme.typography.titleSmall)
        CodeQr(lien)
        OutlinedButton(onClick = { presse.setText(AnnotatedString(lien)) }) { Text("Copier le lien") }
        Text("Ce lien contient les clés des canaux : ne le partagez qu'avec votre équipe.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
    }
    garde?.let { c ->
        GardeCanalDEquipe(modele.equipeDuCanalRadio(c.index)?.nom ?: "", "modifiez", { edite = c; garde = null }, { garde = null })
    }
    edite?.let { c -> EditeurCanalMeshtastic(c, { edite = null }) { nouveau ->
        modele.envoyerALaRadio(pilote.adminGroupe(listOf(AdminMeshtastic.ecrireCanal(nouveau))), "Canal ${nouveau.index}")
        edite = null
    } }
}

@Composable
private fun EditeurCanalMeshtastic(c: CanalMeshtastic, surAnnuler: () -> Unit, surEnregistrer: (CanalMeshtastic) -> Unit) {
    var nom by remember { mutableStateOf(c.nom) }
    var role by remember { mutableStateOf(c.role) }
    var cle by remember { mutableStateOf("garder") }
    var cleSaisie by remember { mutableStateOf("") }
    var montant by remember { mutableStateOf(c.montant) }
    var descendant by remember { mutableStateOf(c.descendant) }
    var precision by remember { mutableStateOf(c.precisionPosition.toString()) }
    var confirmer by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = surAnnuler,
        title = { Text("Canal ${c.index}") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                OutlinedTextField(nom, { nom = it.take(11) }, label = { Text("Nom (11 caractères au plus)") }, singleLine = true)
                Liste("Rôle", listOf(0 to "Désactivé", 1 to "Primaire", 2 to "Secondaire"), role) { role = it }
                Liste("Clé", listOf(0 to "Garder la clé actuelle", 1 to "Nouvelle clé aléatoire (256 bits)", 2 to "Clé par défaut publique", 3 to "Saisir une clé (base64)"),
                    when (cle) { "garder" -> 0; "aleatoire" -> 1; "defaut" -> 2; else -> 3 }) { cle = listOf("garder", "aleatoire", "defaut", "saisie")[it] }
                if (cle == "saisie") OutlinedTextField(cleSaisie, { cleSaisie = it }, label = { Text("Clé en base64") }, visualTransformation = PasswordVisualTransformation(), singleLine = true)
                Interrupteur("Montée MQTT", montant) { montant = it }
                Interrupteur("Descente MQTT", descendant) { descendant = it }
                OutlinedTextField(precision, { precision = it.filter(Char::isDigit).take(2) }, label = { Text("Précision de position partagée (0 = aucune, 32 = exacte)") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
            }
        },
        confirmButton = { TextButton(onClick = { confirmer = true }) { Text("Enregistrer") } },
        dismissButton = { TextButton(onClick = surAnnuler) { Text("Annuler") } },
    )
    if (confirmer) {
        val psk = when (cle) {
            "aleatoire" -> ByteArray(32).also { SecureRandom().nextBytes(it) }
            "defaut" -> byteArrayOf(1)
            "saisie" -> runCatching { Base64.decode(cleSaisie.trim(), Base64.DEFAULT) }.getOrDefault(c.psk)
            else -> c.psk
        }
        Confirmer("Écrire le canal ${c.index} ?",
            "Nom « $nom », ${listOf("désactivé", "primaire", "secondaire")[role]}, clé ${if (cle == "garder") "inchangée" else AdminMeshtastic.pskLisible(psk)}." +
                if (cle != "garder") "\nLes coéquipiers devront avoir la même clé pour s'entendre." else "",
            sensible = cle != "garder" || role != c.role,
            surOui = { confirmer = false; surEnregistrer(c.copy(nom = nom, role = role, psk = psk, montant = montant, descendant = descendant, precisionPosition = precision.toIntOrNull() ?: 0)) },
            surNon = { confirmer = false })
    }
}

@Composable
private fun ContactsMeshtastic(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    var message by remember { mutableStateOf<Long?>(null) }
    var retirer by remember { mutableStateOf<Long?>(null) }
    var administrer by remember { mutableStateOf<Long?>(null) }
    var recherche by rememberSaveable { mutableStateOf("") }
    val tous = avance.noeuds.values.filter { it.numero != avance.monNoeud }.sortedByDescending { it.dernierContact ?: 0 }
    val noeuds = tous.filter { RechercheNoeud.correspond(recherche, it.nomLong, it.nomCourt, it.identifiant) }
    ChampRechercheNoeud(recherche, "Nom, nom court ou !identifiant") { recherche = it }
    Text(if (recherche.isBlank()) "${tous.size} nœud(s) entendu(s)" else "${noeuds.size} sur ${tous.size} nœud(s) entendu(s)",
        style = MaterialTheme.typography.bodySmall)
    noeuds.forEach { n ->
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp)) {
                Text("${if (n.favori) "★ " else ""}${n.nomLong.ifBlank { n.identifiant }} (${n.nomCourt.ifBlank { "?" }})", style = MaterialTheme.typography.bodyLarge)
                Text(listOfNotNull(n.identifiant, n.snr?.let { "SNR ${"%.1f".format(it)} dB" },
                    n.sauts?.let { if (it == 0) "direct" else "$it saut(s)" }, if (n.parInternet) "via Internet" else null,
                    n.batterie?.let { if (it > 100) "secteur" else "batterie $it %" },
                    n.dernierContact?.let { "vu ${ilYA(it * 1000)}" }, n.latitude?.let { "position connue" }).joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                // Fiche tenue à jour en direct (28/11/2026) : télémétrie, environnement, voisins.
                libelleFicheMeshtastic(n, avance)?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary) }
                if (n.ignore || n.muet) Text(listOfNotNull(if (n.ignore) "ignoré : ses messages ne sont plus remis" else null,
                    if (n.muet) "muet : ses messages ne sonnent pas" else null).joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error)
                // Route tracée (26/11/2026) : relais à l'aller et au retour, signal à chaque saut.
                avance.trajets[n.numero]?.let { t ->
                    Text("Route : " + libelleTrajet(avance, n.numero, t), style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.primary)
                }
                Row(Modifier.horizontalScroll(rememberScrollState())) {
                    // La conversation garde l'historique et montre l'accusé de réception.
                    TextButton(onClick = { modele.ouvrirConversationRadio(fr.assistacrise.mobile.MessagerieRadio.cle(fr.assistacrise.mobile.lien.Protocole.MESHTASTIC, "d:${n.identifiant}")) }) { Text("Message") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.traceroute(n.numero)), "Traceroute vers ${n.nomCourt.ifBlank { n.identifiant }} (la réponse peut prendre une minute)", relire = false) }) { Text("Route") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.favori(n.numero, !n.favori))), if (n.favori) "Retrait des favoris" else "Ajout aux favoris") }) {
                        Text(if (n.favori) "Retirer des favoris" else "Favori")
                    }
                    val nom = n.nomCourt.ifBlank { n.identifiant }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.demanderPosition(n.numero)), "Position demandée à $nom (il répond au plus une fois toutes les 3 minutes)", relire = false) }) { Text("Position") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.demanderTelemetrie(n.numero)), "Télémétrie demandée à $nom", relire = false) }) { Text("Télémétrie") }
                    TextButton(onClick = { pilote.demanderIdentite(n.numero)?.let { modele.envoyerALaRadio(listOf(it), "Fiche demandée à $nom (il répond au plus toutes les 12 h)", relire = false) } }) { Text("Sa fiche") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.basculerMuet(n.numero)), if (n.muet) "$nom n'est plus muet" else "$nom rendu muet", relire = false) }) {
                        Text(if (n.muet) "Rétablir le son" else "Muet")
                    }
                    TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.ignorer(n.numero, !n.ignore)), if (n.ignore) "$nom n'est plus ignoré" else "$nom ignoré", relire = false) }) {
                        Text(if (n.ignore) "Ne plus ignorer" else "Ignorer")
                    }
                    TextButton(onClick = { administrer = if (administrer == n.numero) null else n.numero }) {
                        Text(if (administrer == n.numero) "Fermer l'administration" else "Administrer")
                    }
                    TextButton(onClick = { retirer = n.numero }) { Text("Oublier") }
                }
                if (administrer == n.numero) AdministrationDistante(modele, pilote, n, avance)
            }
        }
    }
    message?.let { num ->
        SaisieTexte("Message direct", "Texte", surAnnuler = { message = null }) { texte ->
            modele.envoyerALaRadio(Meshtastic.decouper(texte).map { Meshtastic.texte(num, it, (1L..0xffffffffL).random()) }, "Message direct", relire = false)
            message = null
        }
    }
    retirer?.let { num ->
        Confirmer("Oublier ce nœud ?", "Il disparaît de la liste de la radio jusqu'à ce qu'elle l'entende de nouveau.", false,
            { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.retirerNoeud(num))), "Nœud oublié"); retirer = null }, { retirer = null })
    }
}

@Composable
private fun ReglagesMeshtastic(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    var ouverte by remember { mutableStateOf<SectionReglage?>(null) }
    var proprietaire by remember { mutableStateOf(false) }
    OutlinedButton(onClick = { proprietaire = true }, modifier = Modifier.fillMaxWidth()) {
        Text("Identité du nœud : ${avance.proprietaire?.first ?: "à relire"}")
    }
    ClesAdministration(modele, pilote, avance)
    Text("Configuration", style = MaterialTheme.typography.titleSmall)
    SchemaMeshtastic.config.forEach { s -> LigneSection(s, avance) { ouverte = s } }
    Text("Modules", style = MaterialTheme.typography.titleSmall)
    SchemaMeshtastic.modules.forEach { s -> LigneSection(s, avance) { ouverte = s } }
    ouverte?.let { s ->
        val origine = avance.reglages[s.conteneur to s.numero]
        if (origine == null) {
            AlertDialog(onDismissRequest = { ouverte = null }, title = { Text(s.libelle) },
                text = { Text("Cette section n'a pas encore été lue. Demandez-la à la radio.") },
                confirmButton = { TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.demanderConfig(s))), "Lecture « ${s.libelle} »", relire = false); ouverte = null }) { Text("Lire") } },
                dismissButton = { TextButton(onClick = { ouverte = null }) { Text("Fermer") } })
        } else {
            EditeurSection(s, origine, { ouverte = null }) { contenu ->
                modele.envoyerALaRadio(pilote.adminGroupe(listOf(AdminMeshtastic.ecrireConfig(s, contenu))) +
                    listOfNotNull(pilote.admin(AdminMeshtastic.demanderConfig(s))), "Réglages « ${s.libelle} »", relire = false)
                ouverte = null
            }
        }
    }
    if (proprietaire) {
        var nomLong by remember { mutableStateOf(avance.proprietaire?.first ?: "") }
        var nomCourt by remember { mutableStateOf(avance.proprietaire?.second ?: "") }
        AlertDialog(onDismissRequest = { proprietaire = false }, title = { Text("Identité du nœud") },
            text = {
                Column {
                    OutlinedTextField(nomLong, { nomLong = it.take(39) }, label = { Text("Nom long") }, singleLine = true)
                    OutlinedTextField(nomCourt, { nomCourt = it.take(4) }, label = { Text("Nom court (4 caractères)") }, singleLine = true)
                }
            },
            confirmButton = { TextButton(onClick = {
                modele.envoyerALaRadio(pilote.adminGroupe(listOf(AdminMeshtastic.ecrireProprietaire(nomLong, nomCourt))) +
                    listOfNotNull(pilote.admin(AdminMeshtastic.demanderProprietaire())), "Identité du nœud", relire = false)
                proprietaire = false
            }) { Text("Enregistrer") } },
            dismissButton = { TextButton(onClick = { proprietaire = false }) { Text("Annuler") } })
    }
}

@Composable
private fun LigneSection(s: SectionReglage, avance: PiloteRadio.Avance, surClic: () -> Unit) {
    val lue = avance.reglages.containsKey(s.conteneur to s.numero)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(s.libelle, modifier = Modifier.weight(1f))
        Text(if (lue) "${s.champs.size} réglages" else "non lue", style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = surClic) { Text("Ouvrir") }
    }
    HorizontalDivider()
}

@Composable
private fun EditeurSection(s: SectionReglage, origine: ByteArray, surAnnuler: () -> Unit, surEnregistrer: (ByteArray) -> Unit) {
    val depart = remember(origine) { AdminMeshtastic.lireSection(s, origine) }
    val valeurs = remember(origine) { mutableStateMapOf<Int, Any>().also { it.putAll(depart) } }
    var confirmer by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = surAnnuler,
        title = { Text(s.libelle) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                s.champs.filter { it.numero in depart }.forEach { c -> EditeurChamp(c, valeurs[c.numero]) { valeurs[c.numero] = it } }
            }
        },
        confirmButton = { TextButton(onClick = { confirmer = true }) { Text("Enregistrer") } },
        dismissButton = { TextButton(onClick = surAnnuler) { Text("Annuler") } },
    )
    if (confirmer) {
        val changes = s.champs.filter { c -> !egal(depart[c.numero], valeurs[c.numero]) }
        if (changes.isEmpty()) { confirmer = false; surAnnuler(); return }
        Confirmer("Écrire « ${s.libelle} » ?",
            changes.joinToString("\n") { c -> "• ${c.libelle} : ${afficher(c, depart[c.numero])} → ${afficher(c, valeurs[c.numero])}" },
            sensible = changes.any { it.sensible },
            surOui = { confirmer = false; surEnregistrer(AdminMeshtastic.ecrireSection(s, origine, valeurs.toMap())) },
            surNon = { confirmer = false })
    }
}

private fun egal(a: Any?, b: Any?) = if (a is ByteArray && b is ByteArray) a.contentEquals(b) else a == b

private fun afficher(c: ChampReglage, v: Any?): String = when {
    c.secret -> "••••"
    v is Boolean -> if (v) "oui" else "non"
    c.type == TypeReglage.ENUM -> c.valeurs.firstOrNull { it.first.toLong() == (v as? Number)?.toLong() }?.second ?: v.toString()
    v is ByteArray -> "${v.size} octets"
    else -> v.toString()
}

@Composable
private fun EditeurChamp(c: ChampReglage, valeur: Any?, surChange: (Any) -> Unit) {
    when (c.type) {
        TypeReglage.BOOL -> Interrupteur(c.libelle + if (c.sensible) " ⚠" else "", valeur as? Boolean ?: false) { surChange(it) }
        TypeReglage.ENUM -> Liste(c.libelle + if (c.sensible) " ⚠" else "", c.valeurs, ((valeur as? Number)?.toInt()) ?: 0) { surChange(it.toLong()) }
        TypeReglage.TEXTE -> OutlinedTextField(valeur as? String ?: "", { surChange(it) }, label = { Text(c.libelle) }, singleLine = true,
            visualTransformation = if (c.secret) PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None)
        TypeReglage.FLOAT -> {
            var texte by remember(valeur) { mutableStateOf((valeur as? Number)?.toFloat()?.toString() ?: "0") }
            OutlinedTextField(texte, { texte = it; it.replace(',', '.').toFloatOrNull()?.let(surChange) }, label = { Text(c.libelle + if (c.sensible) " ⚠" else "") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), singleLine = true)
        }
        TypeReglage.OCTETS -> {
            // Clés : affichées masquées, remplacées seulement si l'on en saisit une (base64).
            var texte by remember { mutableStateOf("") }
            OutlinedTextField(texte, { texte = it; runCatching { Base64.decode(it.trim(), Base64.DEFAULT) }.getOrNull()?.let(surChange) },
                label = { Text("${c.libelle} (${(valeur as? ByteArray)?.size ?: 0} octets, vide = inchangé)") },
                visualTransformation = PasswordVisualTransformation(), singleLine = true)
        }
        else -> {
            var texte by remember(valeur) { mutableStateOf((valeur as? Number)?.toLong()?.toString() ?: "0") }
            OutlinedTextField(texte, { texte = it; it.toLongOrNull()?.let(surChange) }, label = { Text(c.libelle + if (c.sensible) " ⚠" else "") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
        }
    }
}

@Composable
private fun OutilsMeshtastic(modele: ModeleApplication, pilote: PiloteMeshtastic) {
    var effacer by remember { mutableStateOf<String?>(null) }
    var redemarrer by remember { mutableStateOf(false) }
    val avance by modele.radioAvance.collectAsStateWithLifecycle()
    // Statistiques de la radio (28/11/2026) : la radio les pousse au téléphone toutes les 15 minutes.
    Text("Statistiques de la radio", style = MaterialTheme.typography.titleSmall)
    Text(avance.statsLocales?.let { libelleStatsLocales(it) } ?: "Pas encore reçues : la radio les envoie toutes les quinze minutes.",
        style = MaterialTheme.typography.bodySmall)
    MessagesEnDiffere(modele, pilote, avance)
    TestDePortee(avance)
    PointsDeRepere(modele, pilote, avance)
    PositionFixe(modele, pilote)
    HorizontalDivider()
    Button(onClick = { redemarrer = true }, modifier = Modifier.fillMaxWidth()) { Text("Redémarrer la radio") }
    OutlinedButton(onClick = { effacer = "noeuds" }, modifier = Modifier.fillMaxWidth()) { Text("Réinitialiser la liste des nœuds") }
    Button(onClick = { effacer = "usine" }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error), modifier = Modifier.fillMaxWidth()) {
        Text("Retour aux réglages d'usine")
    }
    if (redemarrer) Confirmer("Redémarrer la radio ?", "Elle sera injoignable une trentaine de secondes, puis se reconnectera seule.", false,
        { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.redemarrer())), "Redémarrage", relire = false); redemarrer = false }, { redemarrer = false })
    effacer?.let { quoi ->
        ConfirmerEffacement(
            if (quoi == "usine") "Retour aux réglages d'usine" else "Réinitialiser la liste des nœuds",
            if (quoi == "usine") "Tous les réglages et canaux de la radio seront effacés : elle ne sera plus sur le réseau de votre équipe." else "La radio oubliera tous les nœuds entendus.",
            surOui = {
                modele.envoyerALaRadio(listOfNotNull(pilote.admin(if (quoi == "usine") AdminMeshtastic.retourUsine() else AdminMeshtastic.reinitialiserNoeuds())),
                    if (quoi == "usine") "Retour usine" else "Liste des nœuds réinitialisée", relire = false)
                effacer = null
            }, surNon = { effacer = null })
    }
}

/** Le lien des applications officielles (`https://meshtastic.org/e/#…`) : ChannelSet des canaux actifs + LoRa. */
private fun lienDePartage(avance: PiloteRadio.Avance): String? {
    val canaux = avance.canauxMeshtastic.values.filter { it.role != 0 }.sortedBy { it.index }
    if (canaux.isEmpty()) return null
    val octets = java.io.ByteArrayOutputStream()
    fun varint(v: Long) { var x = v; while (x >= 0x80) { octets.write(((x and 0x7f) or 0x80).toInt()); x = x ushr 7 }; octets.write(x.toInt()) }
    fun brut(numero: Int, b: ByteArray) { varint((numero.toLong() shl 3) or 2); varint(b.size.toLong()); octets.write(b) }
    for (c in canaux) {
        val r = java.io.ByteArrayOutputStream()
        fun rv(v: Long) { var x = v; while (x >= 0x80) { r.write(((x and 0x7f) or 0x80).toInt()); x = x ushr 7 }; r.write(x.toInt()) }
        if (c.psk.isNotEmpty()) { rv((2L shl 3) or 2); rv(c.psk.size.toLong()); r.write(c.psk) }
        if (c.nom.isNotEmpty()) { val n = c.nom.encodeToByteArray(); rv((3L shl 3) or 2); rv(n.size.toLong()); r.write(n) }
        brut(1, r.toByteArray())
    }
    avance.reglages[fr.assistacrise.mobile.lien.meshtastic.Conteneur.CONFIG to 6]?.let { brut(2, it) }
    return "https://meshtastic.org/e/#" + Base64.encodeToString(octets.toByteArray(), Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)
}

// ── MeshCore ──

@Composable
private fun CanauxMeshCore(modele: ModeleApplication, avance: PiloteRadio.Avance) {
    var qrCanal by remember { mutableStateOf<AdminMeshCore.CanalComplet?>(null) }
    qrCanal?.let { c ->
        val lien = OutilsMeshCore.lienCanal(c.nom, c.secret) ?: return@let
        AlertDialog(onDismissRequest = { qrCanal = null }, title = { Text("Canal « ${c.nom} »") },
            text = { Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CodeQr(lien)
                Text("Canal public : sa clé est connue de tous. Se scanne avec l'application MeshCore officielle.", style = MaterialTheme.typography.bodySmall)
            } },
            confirmButton = { TextButton(onClick = { qrCanal = null }) { Text("Fermer") } })
    }
    var edite by remember { mutableStateOf<Int?>(null) }
    var effacer by remember { mutableStateOf<Int?>(null) }
    var garde by remember { mutableStateOf<Pair<Int, Boolean>?>(null) }   // (emplacement, retirer ?)
    val pilote = modele.piloteRadio as? fr.assistacrise.mobile.lien.PiloteMeshCore
    val contexte = androidx.compose.ui.platform.LocalContext.current
    var regions by remember { mutableStateOf(fr.assistacrise.mobile.RegionsCanaux.lire(contexte)) }
    var regionEditee by remember { mutableStateOf<AdminMeshCore.CanalComplet?>(null) }
    Text("Les emplacements occupés. Un nom commençant par « # » est un canal public : sa clé se déduit du nom.", style = MaterialTheme.typography.bodySmall)
    Text("Région : chaque canal part avec la région par défaut de la radio (« " + (avance.region?.ifEmpty { OutilsMeshCore.REGION_DE_SECOURS + " », la radio n'en a pas" } ?: "…") +
        " ») ; « Région » en donne une autre à un canal. Réglage gardé dans ce téléphone ; la région par défaut se change plus bas, dans Avancé.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    avance.canauxMeshCore.values.sortedBy { it.index }.forEach { c ->
        Card(Modifier.fillMaxWidth()) {
            Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("${c.index} · ${c.nom}")
                    MentionCanalDEquipe(modele.equipeDuCanalRadio(c.index)?.nom)
                    Text("Région : " + (regions[fr.assistacrise.mobile.lien.cleCanal(c.nom)]?.let { "#$it" } ?: "par défaut"),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                val dEquipe = modele.equipeDuCanalRadio(c.index) != null
                // Partager en QR : seulement un canal public (jamais un canal d'équipe ou de crise).
                if (OutilsMeshCore.lienCanal(c.nom, c.secret) != null) TextButton(onClick = { qrCanal = c }) { Text("QR") }
                TextButton(onClick = { regionEditee = c }) { Text("Région") }
                TextButton(onClick = { if (dEquipe) garde = c.index to false else edite = c.index }) { Text("Modifier") }
                TextButton(onClick = { if (dEquipe) garde = c.index to true else effacer = c.index }) { Text("Retirer") }
            }
        }
    }
    regionEditee?.let { c ->
        var saisie by remember(c.nom) { mutableStateOf(regions[fr.assistacrise.mobile.lien.cleCanal(c.nom)] ?: "") }
        AlertDialog(onDismissRequest = { regionEditee = null }, title = { Text("Région du canal « ${c.nom} »") },
            text = {
                Column {
                    OutlinedTextField(saisie, { saisie = it.take(30) }, label = { Text("Région (vide : région par défaut)") }, singleLine = true)
                    Text("Les messages de ce canal porteront cette région ; les autres envois gardent la région par défaut.",
                        style = MaterialTheme.typography.bodySmall)
                }
            },
            confirmButton = {
                TextButton(enabled = saisie.isBlank() || OutilsMeshCore.nomDeRegionValide(saisie.trim()), onClick = {
                    regions = fr.assistacrise.mobile.RegionsCanaux.ecrire(contexte, c.nom, saisie)
                    pilote?.regionsCanaux = regions
                    regionEditee = null
                }) { Text("Enregistrer") }
            },
            dismissButton = { TextButton(onClick = { regionEditee = null }) { Text("Annuler") } })
    }
    garde?.let { (i, retirer) ->
        GardeCanalDEquipe(modele.equipeDuCanalRadio(i)?.nom ?: "", if (retirer) "retirez" else "modifiez",
            { if (retirer) effacer = i else edite = i; garde = null }, { garde = null })
    }
    val libre = (0 until MeshCore.EMPLACEMENTS).firstOrNull { it !in avance.canauxMeshCore }
    if (libre != null) OutlinedButton(onClick = { edite = libre }) { Text("Ajouter un canal (emplacement $libre)") }
    edite?.let { i ->
        val actuel = avance.canauxMeshCore[i]
        var nom by remember(i) { mutableStateOf(actuel?.nom ?: "") }
        var secret by remember(i) { mutableStateOf("") }
        var confirmer by remember(i) { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { edite = null }, title = { Text("Canal $i") },
            text = {
                Column {
                    OutlinedTextField(nom, { nom = it.take(31) }, label = { Text("Nom (« #nom » pour un canal public)") }, singleLine = true)
                    if (!nom.startsWith("#")) OutlinedTextField(secret, { secret = it }, label = { Text("Secret, 32 caractères hexadécimaux (vide = aléatoire, ou inchangé)") },
                        visualTransformation = PasswordVisualTransformation(), singleLine = true)
                }
            },
            confirmButton = { TextButton(enabled = nom.isNotBlank(), onClick = { confirmer = true }) { Text("Enregistrer") } },
            dismissButton = { TextButton(onClick = { edite = null }) { Text("Annuler") } })
        if (confirmer) {
            val cle = when {
                nom.startsWith("#") -> MessageDigest.getInstance("SHA-256").digest(nom.encodeToByteArray()).copyOf(16)
                secret.isNotBlank() -> secret.depuisHex().takeIf { it.size == 16 }
                actuel != null && actuel.secret.size == 16 -> actuel.secret
                else -> ByteArray(16).also { SecureRandom().nextBytes(it) }
            }
            if (cle == null) { modele.envoyerALaRadio(emptyList(), "Secret invalide (32 caractères hexadécimaux)", relire = false); confirmer = false }
            else Confirmer("Écrire le canal $i ?", "Nom « $nom ». Les coéquipiers devront avoir le même nom et la même clé.", sensible = actuel != null,
                surOui = { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireCanal(i, nom, cle), MeshCore.demanderCanal(i)), "Canal $i", relire = false); confirmer = false; edite = null },
                surNon = { confirmer = false })
        }
    }
    effacer?.let { i ->
        Confirmer("Retirer le canal $i ?", "La radio n'entendra plus ce canal.", true,
            { modele.envoyerALaRadio(listOf(AdminMeshCore.effacerCanal(i), MeshCore.demanderCanal(i)), "Canal $i retiré", relire = false); effacer = null }, { effacer = null })
    }
}

/** Recherche dans la liste des nœuds ou des contacts (27/11/2026). */
@Composable
private fun ChampRechercheNoeud(valeur: String, aide: String, surChange: (String) -> Unit) {
    OutlinedTextField(valeur, surChange, label = { Text("Rechercher un nœud") }, placeholder = { Text(aide) },
        singleLine = true, modifier = Modifier.fillMaxWidth(),
        trailingIcon = { if (valeur.isNotEmpty()) TextButton(onClick = { surChange("") }) { Text("Effacer") } })
}

@Composable
private fun ContactsMeshCore(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore, avance: PiloteRadio.Avance) {
    var qrContact by remember { mutableStateOf<AdminMeshCore.Contact?>(null) }
    qrContact?.let { c ->
        val lien = OutilsMeshCore.lienContact(c.nom, c.pubkeyHex, c.type.coerceIn(1, 4))
        val presse = LocalClipboardManager.current
        AlertDialog(onDismissRequest = { qrContact = null }, title = { Text(c.nom.ifBlank { c.pubkeyHex.take(8) }) },
            text = { Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CodeQr(lien)
                Text("Format des applications MeshCore officielles : nom, clé publique et genre, rien d'autre.", style = MaterialTheme.typography.bodySmall)
            } },
            confirmButton = { TextButton(onClick = { qrContact = null }) { Text("Fermer") } },
            dismissButton = { TextButton(onClick = { presse.setText(AnnotatedString(lien)) }) { Text("Copier le lien") } })
    }
    var gerer by remember { mutableStateOf<String?>(null) }
    // L'heure, rafraîchie tant qu'une trace attend sa réponse : passé le délai, « pas de réponse ».
    var maintenant by remember { mutableStateOf(System.currentTimeMillis()) }
    val enAttente = avance.tracesMeshCore.values.any { it.etat == PiloteRadio.EtatTrace.DEMANDEE || it.etat == PiloteRadio.EtatTrace.PARTIE } ||
        avance.decouvertesDemandees.isNotEmpty() || avance.telemetries.values.any { (it.recueMs ?: 0L) < it.demandeeMs }
    androidx.compose.runtime.LaunchedEffect(enAttente) {
        while (enAttente) { maintenant = System.currentTimeMillis(); kotlinx.coroutines.delay(2_000) }
    }
    var supprimer by remember { mutableStateOf<String?>(null) }
    var importer by remember { mutableStateOf(false) }
    val presse = LocalClipboardManager.current
    Row {
        OutlinedButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.demanderContacts()), "Lecture des contacts", relire = false) }) { Text("Relire les contacts") }
        Spacer(Modifier.size(8.dp))
        OutlinedButton(onClick = { importer = true }) { Text("Importer") }
    }
    avance.carte?.let { carte ->
        Text("Carte exportée : meshcore://${carte.enHex()}", style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = { presse.setText(AnnotatedString("meshcore://${carte.enHex()}")) }) { Text("Copier la carte") }
    }
    var recherche by rememberSaveable { mutableStateOf("") }
    val tous = avance.contacts.values.sortedByDescending { it.derniereAnnonce }
    val contacts = tous.filter { RechercheNoeud.correspond(recherche, it.nom, it.genre, it.pubkeyHex) }
    ChampRechercheNoeud(recherche, "Nom, genre (répéteur…) ou début de clé") { recherche = it }
    Text(if (recherche.isBlank()) "${tous.size} contact(s)" else "${contacts.size} sur ${tous.size} contact(s)",
        style = MaterialTheme.typography.bodySmall)
    contacts.forEach { c ->
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp)) {
                val favori = OutilsMeshCore.estFavori(c)
                Text((if (favori) "★ " else "") + c.nom.ifBlank { c.pubkeyHex.take(12) }, style = MaterialTheme.typography.bodyLarge)
                Text("${c.genre} · ${c.libelleChemin} · ${c.pubkeyHex.take(12)}…${if (c.latitude != 0.0) " · position connue" else ""}" +
                    (if (c.derniereAnnonce > 0) " · annonce ${ilYA(c.derniereAnnonce * 1000)}" else ""), style = MaterialTheme.typography.bodySmall)
                // Télémétrie et chemin découvert (28/11/2026).
                avance.telemetries[c.pubkeyHex]?.let { t -> Text(libelleTelemetrie(t, maintenant), style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.primary) }
                libelleDecouverte(avance, c.pubkeyHex, maintenant)?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary) }
                // Trace du chemin (26/11/2026), comme le « Ping » / « Trace » de meshcore-open.
                avance.tracesMeshCore[c.pubkeyHex]?.let { t ->
                    Text("Route : " + libelleTraceMeshCore(avance, t, maintenant), style = MaterialTheme.typography.bodySmall,
                        color = if (t.etat == PiloteRadio.EtatTrace.ECHEC) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
                }
                val tracable = AdminMeshCore.cheminDeTrace(c, avance.contacts.values, c.type == 2 || c.type == 3) != null
                Row(Modifier.horizontalScroll(rememberScrollState())) {
                    if (c.type == 2 || c.type == 3) TextButton(onClick = { gerer = if (gerer == c.pubkeyHex) null else c.pubkeyHex }) {
                        Text(if (gerer == c.pubkeyHex) "Fermer" else "Gérer")
                    }
                    if (tracable) TextButton(onClick = {
                        val trame = pilote.tracer(c.pubkeyHex)
                        if (trame != null) modele.envoyerALaRadio(listOf(trame), "Trace du chemin vers ${c.nom.ifBlank { c.pubkeyHex.take(8) }}", relire = false)
                    }) { Text("Route") }
                    // Un salon (3) se lit et s'écrit comme une conversation, une fois connecté (Gérer).
                    if (c.type == 1 || c.type == 3) TextButton(onClick = { modele.ouvrirConversationRadio(fr.assistacrise.mobile.MessagerieRadio.cle(Protocole.MESHCORE, "d:${c.pubkeyHex.take(12)}")) }) {
                        Text(if (c.type == 3) "Écrire au salon" else "Message")
                    }
                    TextButton(onClick = { qrContact = c }) { Text("QR") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.demanderTelemetrie(c.pubkeyHex)), "Télémétrie demandée à ${c.nom.ifBlank { c.pubkeyHex.take(8) }}", relire = false) }) { Text("Télémétrie") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.decouvrirChemin(c.pubkeyHex)), "Découverte du chemin vers ${c.nom.ifBlank { c.pubkeyHex.take(8) }}", relire = false) }) { Text("Découvrir le chemin") }
                    TextButton(onClick = { modele.envoyerALaRadio(pilote.favori(c, !favori), if (favori) "Retrait des favoris" else "Ajout aux favoris", relire = false) }) {
                        Text(if (favori) "Retirer des favoris" else "Favori")
                    }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.reinitialiserChemin(c.pubkeyHex)), "Chemin réinitialisé", relire = false) }) { Text("Oublier le chemin") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.partagerContact(c.pubkeyHex)), "Contact partagé sur le réseau", relire = false) }) { Text("Partager") }
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.exporterContact(c.pubkeyHex)), "Export de la carte", relire = false) }) { Text("Exporter") }
                    TextButton(onClick = { supprimer = c.pubkeyHex }) { Text("Supprimer") }
                }
                if (gerer == c.pubkeyHex) GestionRepeteur(modele, pilote, c, avance.repeteurs[c.pubkeyHex])
            }
        }
    }
    supprimer?.let { cle ->
        Confirmer("Supprimer ce contact ?", "La radio l'oubliera jusqu'à sa prochaine annonce.", false,
            { modele.envoyerALaRadio(listOf(AdminMeshCore.retirerContact(cle), AdminMeshCore.demanderContacts()), "Contact supprimé", relire = false); supprimer = null }, { supprimer = null })
    }
    if (importer) SaisieTexte("Importer un contact ou un canal", "meshcore://contact/add?…, meshcore://channel/add?… ou carte hexadécimale", surAnnuler = { importer = false }) { texte ->
        // Les liens des applications officielles passent par la confirmation (28/11/2026) ; une
        // carte exportée (hexadécimal) s'importe comme avant.
        if (OutilsMeshCore.lireLien(texte) != null) modele.lienRadioEnAttente = texte.trim()
        else {
            val carte = texte.removePrefix("meshcore://").trim().depuisHex()
            modele.envoyerALaRadio(listOf(AdminMeshCore.importerContact(carte), AdminMeshCore.demanderContacts()), "Import du contact", relire = false)
        }
        importer = false
    }
}

@Composable
private fun ReglagesMeshCore(modele: ModeleApplication, avance: PiloteRadio.Avance) {
    val moi = avance.moi ?: run { Text("Réglages non lus : touchez « Relire »."); return }
    var nom by remember(moi) { mutableStateOf(moi.nom) }
    var lat by remember(moi) { mutableStateOf(moi.latitude.toString()) }
    var lon by remember(moi) { mutableStateOf(moi.longitude.toString()) }
    var puissance by remember(moi) { mutableStateOf(moi.puissance.toString()) }
    var freq by remember(moi) { mutableStateOf(moi.frequenceMhz.toString()) }
    var bande by remember(moi) { mutableStateOf(moi.bandeKhz.toString()) }
    var sf by remember(moi) { mutableStateOf(moi.facteurEtalement.toString()) }
    var cr by remember(moi) { mutableStateOf(moi.tauxCodage.toString()) }
    var manuel by remember(moi) { mutableStateOf(moi.ajoutManuel) }
    var tBase by remember(moi) { mutableStateOf(moi.telemetrieBase) }
    var tPos by remember(moi) { mutableStateOf(moi.telemetriePosition) }
    var tEnv by remember(moi) { mutableStateOf(moi.telemetrieEnv) }
    var politique by remember(moi) { mutableStateOf(moi.politiquePosition) }
    var multi by remember(moi) { mutableStateOf(moi.multiAcks.toString()) }
    var pin by remember { mutableStateOf("") }
    var confirmerRadio by remember { mutableStateOf(false) }
    val telemetrie = listOf(0 to "Refusée", 1 to "Contacts favoris", 2 to "Tous")

    Text("Identité et position", style = MaterialTheme.typography.titleSmall)
    OutlinedTextField(nom, { nom = it.take(31) }, label = { Text("Nom annoncé") }, singleLine = true)
    Button(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireNom(nom)), "Nom") }) { Text("Enregistrer le nom") }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(lat, { lat = it }, label = { Text("Latitude") }, singleLine = true, modifier = Modifier.weight(1f))
        OutlinedTextField(lon, { lon = it }, label = { Text("Longitude") }, singleLine = true, modifier = Modifier.weight(1f))
    }
    Button(onClick = {
        val la = lat.replace(',', '.').toDoubleOrNull(); val lo = lon.replace(',', '.').toDoubleOrNull()
        if (la != null && lo != null) modele.envoyerALaRadio(listOf(AdminMeshCore.ecrirePosition(la, lo)), "Position annoncée")
    }) { Text("Enregistrer la position") }

    Text("Radio ⚠", style = MaterialTheme.typography.titleSmall)
    OutlinedTextField(puissance, { puissance = it.filter(Char::isDigit) }, label = { Text("Puissance (dBm, maximum ${moi.puissanceMax})") }, singleLine = true)
    Button(onClick = { puissance.toIntOrNull()?.takeIf { it in 1..moi.puissanceMax }?.let { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrirePuissance(it)), "Puissance") } }) { Text("Enregistrer la puissance") }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(freq, { freq = it }, label = { Text("Fréquence (MHz)") }, singleLine = true, modifier = Modifier.weight(1f))
        OutlinedTextField(bande, { bande = it }, label = { Text("Bande (kHz)") }, singleLine = true, modifier = Modifier.weight(1f))
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(sf, { sf = it.filter(Char::isDigit) }, label = { Text("Facteur d'étalement") }, singleLine = true, modifier = Modifier.weight(1f))
        OutlinedTextField(cr, { cr = it.filter(Char::isDigit) }, label = { Text("Taux de codage") }, singleLine = true, modifier = Modifier.weight(1f))
    }
    Button(onClick = { confirmerRadio = true }) { Text("Enregistrer les paramètres radio") }

    AjoutDesContacts(modele, moi, avance.ajoutAuto, tBase, tPos, tEnv, politique, multi.toIntOrNull() ?: moi.multiAcks)

    Text("Autres réglages", style = MaterialTheme.typography.titleSmall)
    Liste("Télémétrie de base", telemetrie, tBase) { tBase = it }
    Liste("Télémétrie de position", telemetrie, tPos) { tPos = it }
    Liste("Télémétrie d'environnement", telemetrie, tEnv) { tEnv = it }
    Liste("Position dans les annonces", listOf(0 to "Jamais", 1 to "Toujours", 2 to "Selon les contacts"), politique) { politique = it }
    OutlinedTextField(multi, { multi = it.filter(Char::isDigit).take(1) }, label = { Text("Accusés multiples") }, singleLine = true)
    Button(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireAutresReglages(manuel, tBase, tPos, tEnv, politique, multi.toIntOrNull() ?: 0)), "Autres réglages") }) {
        Text("Enregistrer les autres réglages")
    }

    Text("Code Bluetooth", style = MaterialTheme.typography.titleSmall)
    OutlinedTextField(pin, { pin = it.filter(Char::isDigit).take(6) }, label = { Text("Nouveau code à 6 chiffres") }, visualTransformation = PasswordVisualTransformation(), singleLine = true)
    Button(enabled = pin.length == 6, onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireCodeBluetooth(pin.toInt())), "Code Bluetooth", relire = false); pin = "" }) {
        Text("Changer le code (appairage à refaire)")
    }

    AvanceMeshCore(modele, avance)

    if (confirmerRadio) {
        val f = freq.replace(',', '.').toDoubleOrNull(); val b = bande.replace(',', '.').toDoubleOrNull()
        val s = sf.toIntOrNull(); val c = cr.toIntOrNull()
        if (f == null || b == null || s == null || c == null) { confirmerRadio = false }
        else Confirmer("Paramètres radio", "$f MHz, $b kHz, SF $s, CR $c (actuels : ${moi.frequenceMhz} MHz, ${moi.bandeKhz} kHz, SF ${moi.facteurEtalement}, CR ${moi.tauxCodage}).", true,
            { modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireRadio(f, b, s, c)), "Paramètres radio"); confirmerRadio = false }, { confirmerRadio = false })
    }
}

@Composable
private fun OutilsMeshCore(modele: ModeleApplication) {
    var effacer by remember { mutableStateOf(false) }
    var redemarrer by remember { mutableStateOf(false) }
    val avance by modele.radioAvance.collectAsStateWithLifecycle()
    val pilote = modele.piloteRadio as? fr.assistacrise.mobile.lien.PiloteMeshCore
    // Ma carte de contact au format des applications officielles (28/11/2026) : à scanner.
    avance.moi?.let { moi ->
        var carte by rememberSaveable { mutableStateOf(false) }
        OutlinedButton(onClick = { carte = !carte }, modifier = Modifier.fillMaxWidth()) { Text(if (carte) "Masquer ma carte de contact" else "Ma carte de contact (QR code)") }
        if (carte) {
            val lien = OutilsMeshCore.lienContact(moi.nom, moi.pubkeyHex, moi.typeAnnonce.coerceIn(1, 4))
            val presse = LocalClipboardManager.current
            Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                CodeQr(lien)
                Text("Se scanne avec l'application MeshCore officielle comme avec celle-ci. Il ne contient que votre nom et votre clé publique.",
                    style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { presse.setText(AnnotatedString(lien)) }) { Text("Copier le lien") }
            }
        }
    }
    // Statistiques de la radio (28/11/2026) : bruit de fond, temps d'antenne, paquets.
    if (pilote != null) {
        OutlinedButton(onClick = { modele.envoyerALaRadio(pilote.demanderStats(), "Statistiques de la radio", relire = false) }, modifier = Modifier.fillMaxWidth()) {
            Text("Statistiques de la radio")
        }
        avance.statsMeshCore?.let { Text(libelleStatsMeshCore(it), style = MaterialTheme.typography.bodySmall) }
        OutlinedButton(onClick = { pilote.demanderMaTelemetrie()?.let { modele.envoyerALaRadio(listOf(it), "Télémétrie de ma radio", relire = false) } },
            modifier = Modifier.fillMaxWidth()) { Text("Télémétrie de ma radio (batterie, capteurs)") }
        avance.moi?.pubkeyHex?.let { moi -> avance.telemetries[moi]?.let { Text(libelleTelemetrie(it, System.currentTimeMillis()), style = MaterialTheme.typography.bodySmall) } }
        HorizontalDivider()
        ConsoleLocale(modele, pilote, avance)
        SignerUnTexte(modele, pilote, avance)
        SauvegardeIdentite(modele, pilote, avance)
        HorizontalDivider()
    }
    Button(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.annoncer(false)), "Annonce (voisins)", relire = false) }, modifier = Modifier.fillMaxWidth()) { Text("S'annoncer aux voisins") }
    OutlinedButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.annoncer(true)), "Annonce (tout le réseau)", relire = false) }, modifier = Modifier.fillMaxWidth()) { Text("S'annoncer à tout le réseau") }
    OutlinedButton(onClick = { modele.envoyerALaRadio(listOf(AdminMeshCore.exporterContact()), "Export de ma carte", relire = false) }, modifier = Modifier.fillMaxWidth()) { Text("Exporter ma carte de contact") }
    Button(onClick = { redemarrer = true }, modifier = Modifier.fillMaxWidth()) { Text("Redémarrer la radio") }
    Button(onClick = { effacer = true }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error), modifier = Modifier.fillMaxWidth()) {
        Text("Retour aux réglages d'usine")
    }
    if (redemarrer) Confirmer("Redémarrer la radio ?", "Elle sera injoignable quelques secondes, puis se reconnectera seule.", false,
        { modele.envoyerALaRadio(listOf(AdminMeshCore.redemarrer()), "Redémarrage", relire = false); redemarrer = false }, { redemarrer = false })
    if (effacer) ConfirmerEffacement("Retour aux réglages d'usine",
        "Clé privée, contacts, canaux et réglages seront effacés : la radio changera d'identité et quittera le réseau de votre équipe.",
        surOui = { modele.envoyerALaRadio(listOf(AdminMeshCore.retourUsine()), "Retour usine", relire = false); effacer = false }, surNon = { effacer = false })
}

// ── Petits composants ──

@Composable
private fun Interrupteur(libelle: String, valeur: Boolean, surChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(libelle, modifier = Modifier.weight(1f))
        Switch(checked = valeur, onCheckedChange = surChange)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Liste(libelle: String, choix: List<Pair<Int, String>>, valeur: Int, surChange: (Int) -> Unit) {
    var ouvert by remember { mutableStateOf(false) }
    ExposedDropdownMenuBox(expanded = ouvert, onExpandedChange = { ouvert = it }) {
        OutlinedTextField(choix.firstOrNull { it.first == valeur }?.second ?: valeur.toString(), {}, readOnly = true, label = { Text(libelle) },
            trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(ouvert) }, modifier = Modifier.menuAnchor(MenuAnchorType.PrimaryNotEditable).fillMaxWidth())
        ExposedDropdownMenu(expanded = ouvert, onDismissRequest = { ouvert = false }) {
            choix.forEach { (v, nom) -> DropdownMenuItem(text = { Text(nom) }, onClick = { surChange(v); ouvert = false }) }
        }
    }
}

@Composable
private fun SaisieTexte(titre: String, libelle: String, surAnnuler: () -> Unit, surValider: (String) -> Unit) {
    var texte by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = surAnnuler, title = { Text(titre) },
        text = { OutlinedTextField(texte, { texte = it }, label = { Text(libelle) }) },
        confirmButton = { TextButton(enabled = texte.isNotBlank(), onClick = { surValider(texte.trim()) }) { Text("Envoyer") } },
        dismissButton = { TextButton(onClick = surAnnuler) { Text("Annuler") } })
}

@Composable
internal fun CodeQr(contenu: String) {
    val image = remember(contenu) {
        val matrice = QRCodeWriter().encode(contenu, BarcodeFormat.QR_CODE, 512, 512)
        Bitmap.createBitmap(512, 512, Bitmap.Config.RGB_565).also { b ->
            for (x in 0 until 512) for (y in 0 until 512) b.setPixel(x, y, if (matrice[x, y]) android.graphics.Color.BLACK else android.graphics.Color.WHITE)
        }.asImageBitmap()
    }
    Image(image, contentDescription = "QR code des canaux", modifier = Modifier.size(220.dp))
}

/**
 * Gérer un répéteur ou un salon MeshCore à distance (26/11/2026), comme meshcore-open : connexion
 * (mot de passe d'administration, ou vide pour un invité), statut, ligne de commande. Le mot de
 * passe n'est gardé nulle part : il part dans la trame et la radio le chiffre.
 */
@Composable
private fun GestionRepeteur(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore,
                            c: AdminMeshCore.Contact, s: PiloteRadio.SessionRepeteur?) {
    var motDePasse by remember(c.pubkeyHex) { mutableStateOf("") }
    var commande by remember(c.pubkeyHex) { mutableStateOf("") }
    val nom = c.nom.ifBlank { c.pubkeyHex.take(8) }
    Column(Modifier.fillMaxWidth().padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        HorizontalDivider()
        val etat = when (s?.etat) {
            null, PiloteRadio.EtatSession.FERMEE -> "Non connecté."
            PiloteRadio.EtatSession.CONNEXION -> "Connexion en cours…"
            PiloteRadio.EtatSession.CONNECTEE -> "Connecté" + when (s.role) {
                3 -> " en administrateur."; 2 -> " en lecture-écriture."; 1 -> " en lecture seule."; 0 -> " en invité."
                else -> if (s.admin) " en administrateur." else "."
            }
            PiloteRadio.EtatSession.REFUSEE -> "Connexion refusée : ${s.raison ?: "?"}."
        }
        Text(etat, style = MaterialTheme.typography.bodyMedium)
        if (s?.etat != PiloteRadio.EtatSession.CONNECTEE) {
            OutlinedTextField(motDePasse, { motDePasse = it }, label = { Text("Mot de passe (vide : invité)") }, singleLine = true,
                visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Password),
                modifier = Modifier.fillMaxWidth())
            OutlinedButton(enabled = s?.etat != PiloteRadio.EtatSession.CONNEXION, onClick = {
                modele.envoyerALaRadio(listOf(pilote.seConnecter(c.pubkeyHex, motDePasse)), "Connexion à $nom", relire = false)
                motDePasse = ""
            }) { Text("Se connecter") }
        } else {
            OutlinedButton(onClick = { modele.envoyerALaRadio(listOf(pilote.seDeconnecter(c.pubkeyHex)), "Déconnexion de $nom", relire = false) }) { Text("Se déconnecter") }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedButton(enabled = s?.statutDemandeMs == null, onClick = {
                modele.envoyerALaRadio(listOf(pilote.demanderStatutRepeteur(c.pubkeyHex)), "Statut de $nom", relire = false)
            }) { Text(if (s?.statutDemandeMs != null) "Statut demandé…" else "Statut") }
        }
        s?.statut?.let { st -> Text(libelleStatutRepeteur(st), style = MaterialTheme.typography.bodySmall) }
        if (s?.etat == PiloteRadio.EtatSession.CONNECTEE && s.admin) RegionsDuRepeteur(modele, pilote, c, s)
        if (s?.etat == PiloteRadio.EtatSession.CONNECTEE) {
            Text("Ligne de commande", style = MaterialTheme.typography.titleSmall)
            s.console.takeLast(20).forEach { l ->
                Text((if (l.moi) "> " else "") + l.texte, style = MaterialTheme.typography.bodySmall,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                    color = if (l.moi) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface)
            }
            // Des commandes qui ne changent rien, d'un geste ; les autres se tapent.
            Row(Modifier.horizontalScroll(rememberScrollState())) {
                listOf("ver" to "Version", "clock" to "Heure", "neighbors" to "Voisins", "get name" to "Nom", "get repeat" to "Relaie ?").forEach { (cmd, libelle) ->
                    TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.commandeRepeteur(c.pubkeyHex, cmd, System.currentTimeMillis() / 1000)), "Commande « $cmd »", relire = false) }) { Text(libelle) }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(commande, { commande = it }, label = { Text("Commande") }, singleLine = true, modifier = Modifier.weight(1f),
                    textStyle = MaterialTheme.typography.bodyMedium.copy(fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace))
                TextButton(enabled = commande.isNotBlank(), onClick = {
                    modele.envoyerALaRadio(listOf(pilote.commandeRepeteur(c.pubkeyHex, commande.trim(), System.currentTimeMillis() / 1000)), "Commande « ${commande.trim()} »", relire = false)
                    commande = ""
                }) { Text("Envoyer") }
            }
            Text("Une commande qui modifie le répéteur (set …, reboot) s'applique tout de suite, pour tout le réseau.",
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** « Batterie 4,10 V · en marche depuis 1 j 2 h · bruit −118 dBm · dernier signal −95 dBm, SNR 5,5 dB · … ». */
private fun libelleStatutRepeteur(st: AdminMeshCore.StatutRepeteur): String {
    fun duree(s: Long) = when {
        s >= 86_400 -> "${s / 86_400} j ${(s % 86_400) / 3600} h"
        s >= 3600 -> "${s / 3600} h ${(s % 3600) / 60} min"
        else -> "${s / 60} min"
    }
    val v = "%.2f".format(java.util.Locale.FRANCE, st.batterieMv / 1000.0)
    return listOf(
        "Batterie $v V", "en marche depuis ${duree(st.enMarcheS)}",
        "bruit ${st.bruitDbm} dBm".replace('-', '−'),
        "dernier signal ${st.dernierRssi} dBm, SNR ${"%.1f".format(java.util.Locale.FRANCE, st.dernierSnr)} dB".replace('-', '−'),
        "reçus ${st.paquetsRecus} (inondation ${st.recusInondation}, directs ${st.recusDirect})",
        "émis ${st.paquetsEmis} (inondation ${st.emisInondation}, directs ${st.emisDirect})",
        "temps d'émission ${duree(st.tempsEmissionS)}", "file d'attente ${st.fileEmission}",
        "doublons ${st.doublonsInondation + st.doublonsDirect}",
    ).joinToString(" · ")
}

/** MeshCore : « 1 relais · Moi → Relais Haillan (5,5 dB) → Pic (−3 dB) → Relais Haillan (2 dB) → Moi (7,5 dB) ».
 * Chaque valeur est le signal auquel ce nœud a reçu la trace ; les empreintes sont nommées
 * d'après les contacts connus (de préférence un répéteur). */
private fun libelleTraceMeshCore(avance: PiloteRadio.Avance, t: PiloteRadio.TraceMeshCore, maintenant: Long): String {
    fun snr(x: Float?) = x?.let { " (${"%.1f".format(it).removeSuffix(",0")} dB)".replace('-', '−') } ?: ""
    fun nom(h: String) = avance.contacts.values.filter { it.pubkeyHex.startsWith(h, ignoreCase = true) }
        .sortedByDescending { it.type == 2 }.firstOrNull()?.nom?.ifBlank { null } ?: h.uppercase()
    val jusqua = if (t.jusquALaCible) "" else " (jusqu'à son dernier relais : un compagnon ne relaie pas)"
    return when (t.etat) {
        PiloteRadio.EtatTrace.DEMANDEE -> "demande envoyée à la radio…"
        PiloteRadio.EtatTrace.PARTIE -> {
            val limite = t.demandeeMs + (t.delaiEstimeMs ?: 10_000) + 5_000
            if (maintenant > limite) "pas de réponse : un relais ne l'a pas renvoyée, ou le chemin a changé (« Chemin » le réinitialise)"
            else "trace partie, réponse attendue$jusqua"
        }
        PiloteRadio.EtatTrace.ECHEC -> t.raison ?: "échec"
        PiloteRadio.EtatTrace.REVENUE -> {
            val r = t.resultat ?: return "revenue"
            val relais = if (t.jusquALaCible) (r.sauts.size - 1) / 2 else (r.sauts.size + 1) / 2
            val etapes = listOf("Moi") + r.sauts.map { (h, s) -> nom(h) + snr(s) } + ("Moi" + snr(r.snrFinal))
            "${if (relais == 0) "direct" else "$relais relais"} · ${etapes.joinToString(" → ")}$jusqua"
        }
    }
}

/** « Moi → RELA (5,5 dB) → Léa (−3 dB) · retour : Léa → Moi (2 dB) ». */
private fun libelleTrajet(avance: PiloteRadio.Avance, cible: Long, t: fr.assistacrise.mobile.lien.meshtastic.Meshtastic.Evenement.Trajet): String {
    fun nom(n: Long) = if (n == avance.monNoeud) "Moi" else avance.noeuds[n]?.let { it.nomCourt.ifBlank { it.nomLong } }?.ifBlank { null } ?: "!" + n.toString(16).padStart(8, '0')
    fun snr(x: Float?) = x?.let { " (${"%.1f".format(it).removeSuffix(",0")} dB)" } ?: ""
    fun chemin(depart: Long, relais: List<Long>, arrivee: Long, snrs: List<Float?>): String =
        (listOf(nom(depart)) + (relais + arrivee).mapIndexed { i, n -> nom(n) + snr(snrs.getOrNull(i)) }).joinToString(" → ")
    val moi = avance.monNoeud ?: 0L
    val aller = chemin(moi, t.aller, cible, t.snrAller)
    val sauts = t.aller.size
    val retour = if (t.snrRetour.isNotEmpty() || t.retour.isNotEmpty()) " · retour : " + chemin(cible, t.retour, moi, t.snrRetour) else ""
    return "${if (sauts == 0) "direct" else "$sauts relais"} · $aller$retour"
}

// ── Petites fonctions des applications officielles (28/11/2026) ──

private fun nombre(x: Double, decimales: Int = 1): String =
    "%.${decimales}f".format(java.util.Locale.FRANCE, x).removeSuffix(",0").replace('-', '−')

/** Un lien MeshCore lu par le scanner ou collé (contact ou canal) : on confirme avant d'écrire. */
@Composable
private fun LienRadioEnAttente(modele: ModeleApplication, pilote: PiloteRadio, avance: PiloteRadio.Avance) {
    val texte = modele.lienRadioEnAttente ?: return
    val lien = OutilsMeshCore.lireLien(texte)
    if (lien == null || pilote.protocole != Protocole.MESHCORE) {
        AlertDialog(onDismissRequest = { modele.lienRadioEnAttente = null }, title = { Text("Lien MeshCore") },
            text = { Text(if (lien == null) "Ce lien n'est pas lisible." else "Connectez une radio MeshCore pour l'ajouter.") },
            confirmButton = { TextButton(onClick = { modele.lienRadioEnAttente = null }) { Text("Fermer") } })
        return
    }
    when (lien) {
        is OutilsMeshCore.Lien.Contact -> {
            val genre = when (lien.type) { 2 -> "répéteur"; 3 -> "salon"; 4 -> "capteur"; else -> "compagnon" }
            val connu = avance.contacts.containsKey(lien.pubkeyHex)
            Confirmer("Ajouter ce contact ?", "« ${lien.nom.ifBlank { lien.pubkeyHex.take(8) }} » ($genre, clé ${lien.pubkeyHex.take(12)}…)." +
                (if (connu) " Il est déjà dans le carnet : sa fiche sera remplacée." else "") +
                " Le premier message partira en inondation, le temps que le chemin soit connu.", sensible = false,
                surOui = {
                    modele.envoyerALaRadio(listOf(OutilsMeshCore.ajouterDepuisLien(lien), AdminMeshCore.demanderContacts()), "Contact ajouté", relire = false)
                    modele.lienRadioEnAttente = null
                }, surNon = { modele.lienRadioEnAttente = null })
        }
        is OutilsMeshCore.Lien.Canal -> {
            val libre = (0 until MeshCore.EMPLACEMENTS).firstOrNull { it !in avance.canauxMeshCore }
            if (libre == null) {
                AlertDialog(onDismissRequest = { modele.lienRadioEnAttente = null }, title = { Text("Canal « ${lien.nom} »") },
                    text = { Text("La radio n'a plus d'emplacement libre : retirez d'abord un canal.") },
                    confirmButton = { TextButton(onClick = { modele.lienRadioEnAttente = null }) { Text("Fermer") } })
            } else Confirmer("Ajouter le canal « ${lien.nom} » ?", "Il sera écrit dans l'emplacement $libre. Tous ceux qui ont ce lien lisent ce canal.", sensible = false,
                surOui = {
                    modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireCanal(libre, lien.nom, lien.secret), MeshCore.demanderCanal(libre)), "Canal ajouté", relire = false)
                    modele.lienRadioEnAttente = null
                }, surNon = { modele.lienRadioEnAttente = null })
        }
    }
}

/** « Télémétrie (il y a 2 min) : 3,9 V · 21,5 °C · position 44,8378, −0,5792 ». */
private fun libelleTelemetrie(t: PiloteRadio.TelemetrieContact, maintenant: Long): String {
    val recue = t.recueMs
    if (recue == null || recue < t.demandeeMs) {
        return if (maintenant - t.demandeeMs > 60_000) "Télémétrie : pas de réponse (le contact ne la partage peut-être pas)" else "Télémétrie demandée…"
    }
    if (t.mesures.isEmpty()) return "Télémétrie (${ilYA(recue)}) : rien de partagé"
    val parties = t.mesures.map { m ->
        when (m.nature) {
            OutilsMeshCore.Nature.POSITION -> "position ${nombre(m.latitude ?: 0.0, 4)}, ${nombre(m.longitude ?: 0.0, 4)}"
            OutilsMeshCore.Nature.TENSION -> "${nombre(m.valeur, 2)} V"
            else -> "${m.nature.libelle.lowercase()} ${nombre(m.valeur)}${if (m.nature.unite.isNotEmpty()) " " + m.nature.unite else ""}"
        } + if (m.canal > 1) " (capteur ${m.canal - 1})" else ""
    }
    return "Télémétrie (${ilYA(recue)}) : " + parties.joinToString(" · ")
}

/** « Chemin découvert : aller Moi → Relais Haillan → Léa · retour Léa → Moi ». */
private fun libelleDecouverte(avance: PiloteRadio.Avance, cle: String, maintenant: Long): String? {
    fun nom(h: String) = avance.contacts.values.filter { it.pubkeyHex.startsWith(h, ignoreCase = true) }
        .sortedByDescending { it.type == 2 }.firstOrNull()?.nom?.ifBlank { null } ?: h.uppercase()
    val cible = avance.contacts[cle]?.nom?.ifBlank { null } ?: cle.take(8)
    avance.decouvertesDemandees[cle]?.let { demandee ->
        return if (maintenant - demandee > 60_000) "Chemin : pas de réponse du contact" else "Découverte du chemin en cours…"
    }
    val c = avance.cheminsDecouverts[cle] ?: return null
    fun chemin(de: String, relais: List<String>, a: String) = (listOf(de) + relais.map(::nom) + a).joinToString(" → ")
    return "Chemin découvert (${ilYA(c.ms)}) : aller ${chemin("Moi", c.aller, cible)}" +
        (if (c.retour.isNotEmpty()) " · retour ${chemin(cible, c.retour, "Moi")}" else "")
}

/**
 * Ajout des contacts (28/11/2026) : tous les nœuds entendus, ou seulement certains types ; et que
 * faire quand le carnet est plein. Les favoris ne sont jamais remplacés.
 */
@Composable
private fun AjoutDesContacts(modele: ModeleApplication, moi: AdminMeshCore.Moi, actuel: OutilsMeshCore.AjoutAuto?,
                             tBase: Int, tPos: Int, tEnv: Int, politique: Int, multi: Int) {
    Text("Ajout des contacts", style = MaterialTheme.typography.titleSmall)
    if (actuel == null) { Text("Réglage non lu (firmware trop ancien, ou touchez « Relire »).", style = MaterialTheme.typography.bodySmall); return }
    var choisis by remember(moi, actuel) { mutableStateOf(moi.ajoutManuel) }
    var types by remember(actuel) { mutableStateOf((1..4).filter { actuel.type(it) }.toSet()) }
    var remplacer by remember(actuel) { mutableStateOf(actuel.remplacerLePlusAncien) }
    Interrupteur("N'ajouter que certains types de nœuds", choisis) { choisis = it }
    if (choisis) {
        listOf(1 to "Compagnons", 2 to "Répéteurs", 3 to "Salons", 4 to "Capteurs").forEach { (t, nom) ->
            Interrupteur(nom, t in types) { oui -> types = if (oui) types + t else types - t }
        }
    } else Text("Tous les nœuds entendus entrent dans le carnet.", style = MaterialTheme.typography.bodySmall)
    Interrupteur("Carnet plein : remplacer le plus ancien (jamais un favori)", remplacer) { remplacer = it }
    Button(onClick = {
        val config = (if (remplacer) 1 else 0) or types.fold(0) { acc, t -> acc or (1 shl t) }
        modele.envoyerALaRadio(listOf(AdminMeshCore.ecrireAutresReglages(choisis, tBase, tPos, tEnv, politique, multi),
            OutilsMeshCore.ecrireAjoutAuto(actuel.copy(config = config))), "Ajout des contacts")
    }) { Text("Enregistrer l'ajout des contacts") }
}

private fun dureeLisible(s: Long) = when {
    s >= 86_400 -> "${s / 86_400} j ${(s % 86_400) / 3600} h"
    s >= 3600 -> "${s / 3600} h ${(s % 3600) / 60} min"
    else -> "${s / 60} min"
}

/** « Bruit −118 dBm · dernier signal −91 dBm, SNR 5,5 dB · émission 1 min, réception 10 min · … ». */
private fun libelleStatsMeshCore(s: OutilsMeshCore.Stats): String = listOfNotNull(
    s.bruitDbm?.let { "bruit de fond $it dBm".replace('-', '−') },
    s.dernierRssi?.let { r -> "dernier signal $r dBm".replace('-', '−') + (s.dernierSnr?.let { ", SNR ${nombre(it.toDouble())} dB" } ?: "") },
    s.emissionS?.let { "temps d'émission ${dureeLisible(it)}" }, s.receptionS?.let { "de réception ${dureeLisible(it)}" },
    s.recus?.let { "paquets reçus $it (inondation ${s.recusInondation ?: 0}, directs ${s.recusDirect ?: 0}, erreurs ${s.erreursReception ?: 0})" },
    s.emis?.let { "émis $it (inondation ${s.emisInondation ?: 0}, directs ${s.emisDirect ?: 0})" },
    s.batterieMv?.let { "batterie ${nombre(it / 1000.0, 2)} V" }, s.enMarcheS?.let { "en marche depuis ${dureeLisible(it)}" },
    s.fileEmission?.let { "file d'envoi $it" },
).joinToString(" · ").ifEmpty { "Aucune statistique reçue." } + " (relevé ${ilYA(s.luesMs)})"

/** Meshtastic : batterie, tension, canal, environnement, position et voisins, tenus à jour en direct. */
private fun libelleFicheMeshtastic(n: fr.assistacrise.mobile.lien.meshtastic.NoeudMeshtastic, avance: PiloteRadio.Avance): String? {
    fun nom(x: Long) = avance.noeuds[x]?.let { it.nomCourt.ifBlank { it.nomLong } }?.ifBlank { null } ?: "!" + x.toString(16).padStart(8, '0')
    val demande = listOf("position", "telemetrie").filter { avance.demandes.containsKey(n.numero to it) && System.currentTimeMillis() - avance.demandes[n.numero to it]!! < 180_000 }
    val parties = listOfNotNull(
        n.tension?.let { "${nombre(it.toDouble(), 2)} V" }, n.occupationCanal?.let { "canal occupé à ${nombre(it.toDouble())} %" },
        n.emissionPourcent?.let { "émet ${nombre(it.toDouble())} % du temps" },
        n.temperature?.let { "${nombre(it.toDouble())} °C" }, n.humidite?.let { "humidité ${nombre(it.toDouble())} %" },
        n.pression?.let { "${nombre(it.toDouble())} hPa" },
        n.positionMs?.let { "position reçue ${ilYA(it)}" + (n.altitude?.let { a -> ", altitude $a m" } ?: "") },
        n.telemetrieMs?.let { "télémétrie ${ilYA(it)}" },
        avance.voisins[n.numero]?.let { (v, ms) -> "voisins (${ilYA(ms)}) : " + v.joinToString(", ") { (x, snr) -> nom(x) + (snr?.let { " ${nombre(it.toDouble())} dB" } ?: "") } },
        demande.takeIf { it.isNotEmpty() }?.let { d -> d.joinToString(" et ") { if (it == "position") "position" else "télémétrie" } + " demandée…" },
    )
    return parties.takeIf { it.isNotEmpty() }?.joinToString(" · ")
}

/** « Canal occupé à 8 % · 4 nœuds en ligne sur 37 · bruit −112 dBm · 12 relayés · … ». */
private fun libelleStatsLocales(s: fr.assistacrise.mobile.lien.meshtastic.Meshtastic.StatsLocales): String = listOfNotNull(
    s.occupationCanal?.let { "canal occupé à ${nombre(it.toDouble())} %" }, s.emissionPourcent?.let { "émission ${nombre(it.toDouble())} % du temps" },
    "${s.enLigne} nœud(s) en ligne sur ${s.total}", s.bruitDbm?.let { "bruit de fond $it dBm".replace('-', '−') },
    "reçus ${s.recus} (erronés ${s.recusErrones}, doublons ${s.doublons})", "émis ${s.emis}",
    "relayés ${s.relayes} (annulés ${s.relaisAnnules})", if (s.emissionsPerdues > 0) "émissions perdues ${s.emissionsPerdues}" else null,
    "en marche depuis ${dureeLisible(s.enMarcheS)}",
).joinToString(" · ") + " (relevé ${ilYA(s.recuesMs)})"

/** Points de repère Meshtastic (Waypoint) : ceux reçus, et en partager un depuis ma position. */
@Composable
private fun PointsDeRepere(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    var partager by remember { mutableStateOf(false) }
    Text("Points de repère", style = MaterialTheme.typography.titleSmall)
    val maintenantS = System.currentTimeMillis() / 1000
    val actifs = avance.reperes.values.filter { it.expire == 0L || it.expire > maintenantS }.sortedByDescending { it.recuMs }
    if (actifs.isEmpty()) Text("Aucun point reçu. Ceux que partagent les applications Meshtastic apparaissent ici et sur la carte.",
        style = MaterialTheme.typography.bodySmall)
    actifs.forEach { r ->
        val auteur = if (r.de == avance.monNoeud) "moi" else avance.noeuds[r.de]?.let { it.nomCourt.ifBlank { it.nomLong } }?.ifBlank { null } ?: "!" + r.de.toString(16)
        Text("${r.emoji} ${r.nom.ifBlank { "Point" }} — de $auteur" + (if (r.expire > 0) ", jusqu'à " +
            java.text.SimpleDateFormat("dd/MM HH:mm", java.util.Locale.FRANCE).format(java.util.Date(r.expire * 1000)) else "") +
            (if (r.description.isNotBlank()) " · ${r.description}" else ""), style = MaterialTheme.typography.bodySmall)
    }
    OutlinedButton(onClick = { partager = true }, modifier = Modifier.fillMaxWidth()) { Text("Partager un point de repère (ma position)") }
    if (partager) {
        var nom by remember { mutableStateOf("") }
        var description by remember { mutableStateOf("") }
        var heures by remember { mutableStateOf(24) }
        val ici = modele.positionDuTelephone()
        val canaux = avance.canauxMeshtastic.values.filter { it.role != 0 }.sortedBy { it.index }
        var canal by remember { mutableStateOf(canaux.firstOrNull()?.index ?: 0) }
        AlertDialog(onDismissRequest = { partager = false }, title = { Text("Partager un point de repère") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (ici == null) Text("Position du téléphone inconnue : activez la localisation.", color = MaterialTheme.colorScheme.error)
                    else Text("À ma position (${nombre(ici.first, 5)}, ${nombre(ici.second, 5)}). Tous ceux qui ont le canal le voient sur leur carte.",
                        style = MaterialTheme.typography.bodySmall)
                    OutlinedTextField(nom, { nom = it.take(30) }, label = { Text("Nom (30 caractères)") }, singleLine = true)
                    OutlinedTextField(description, { description = it.take(100) }, label = { Text("Description (facultative)") })
                    Liste("Durée", listOf(2 to "2 heures", 6 to "6 heures", 24 to "24 heures", 72 to "3 jours"), heures) { heures = it }
                    if (canaux.size > 1) Liste("Canal", canaux.map { it.index to it.nom.ifBlank { "Primaire" } }, canal) { canal = it }
                }
            },
            confirmButton = { TextButton(enabled = ici != null && nom.isNotBlank(), onClick = {
                val (la, lo) = ici ?: return@TextButton
                modele.envoyerALaRadio(listOf(pilote.partagerRepere(nom.trim(), description.trim(), la, lo, heures, canal)), "Point de repère partagé", relire = false)
                partager = false
            }) { Text("Partager") } },
            dismissButton = { TextButton(onClick = { partager = false }) { Text("Annuler") } })
    }
}

/** Position fixe (admin 41/42) : un relais ou une base sans GPS annonce cette position. */
@Composable
private fun PositionFixe(modele: ModeleApplication, pilote: PiloteMeshtastic) {
    var confirmer by remember { mutableStateOf<String?>(null) }
    Text("Position fixe de la radio", style = MaterialTheme.typography.titleSmall)
    Text("Pour un relais ou une base sans GPS : la radio annonce toujours cette position.", style = MaterialTheme.typography.bodySmall)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { confirmer = "poser" }) { Text("Ma position actuelle") }
        OutlinedButton(onClick = { confirmer = "retirer" }) { Text("Retirer") }
    }
    when (confirmer) {
        "poser" -> {
            val ici = modele.positionDuTelephone()
            if (ici == null) { modele.envoyerALaRadio(emptyList(), "Position du téléphone inconnue", relire = false); confirmer = null }
            else Confirmer("Fixer la position de la radio ?", "${nombre(ici.first, 5)}, ${nombre(ici.second, 5)} : elle l'annoncera à tout le réseau, " +
                "même déplacée.", sensible = false,
                surOui = { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.positionFixe(ici.first, ici.second))), "Position fixe", relire = false); confirmer = null },
                surNon = { confirmer = null })
        }
        "retirer" -> Confirmer("Retirer la position fixe ?", "La radio reprendra la position de son GPS (ou du téléphone).", sensible = false,
            surOui = { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.retirerPositionFixe())), "Position fixe retirée", relire = false); confirmer = null },
            surNon = { confirmer = null })
    }
}

// ── Fonctions avancées (28/11/2026) ──

private fun base64(o: ByteArray) = Base64.encodeToString(o, Base64.NO_WRAP)

/** MeshCore, réglages avancés : fiche de la radio, taille des empreintes de chemin, région. */
@Composable
private fun AvanceMeshCore(modele: ModeleApplication, avance: PiloteRadio.Avance) {
    val pilote = modele.piloteRadio as? fr.assistacrise.mobile.lien.PiloteMeshCore ?: return
    Text("Avancé ⚠", style = MaterialTheme.typography.titleSmall)
    // wadamesh (T-Deck) : par défaut, il ne transmet qu'une partie de son journal radio en Bluetooth.
    val contexte = androidx.compose.ui.platform.LocalContext.current
    val prefs = remember { contexte.getSharedPreferences("radio", android.content.Context.MODE_PRIVATE) }
    var journal by remember { mutableStateOf(prefs.getBoolean("journal-complet", false)) }
    Interrupteur("Journal radio complet (firmware wadamesh)", journal) { oui ->
        journal = oui
        prefs.edit().putBoolean("journal-complet", oui).apply()
        modele.envoyerALaRadio(listOf(OutilsMeshCore.journalComplet(oui)), if (oui) "Journal radio complet demandé" else "Journal radio réduit", relire = false)
    }
    Text("wadamesh (beta_107 et plus) ne transmet par défaut que la première copie de chaque message, et avant la beta_107 aucune. Le journal complet donne tous les chemins entendus, " +
        "au prix de plus de trafic Bluetooth. Redemandé à chaque connexion. Sans effet sur un autre firmware.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    avance.infosMeshCore?.let { i ->
        Text("Firmware ${i.version.ifBlank { "code ${i.codeVersion}" }} du ${i.dateConstruction} · ${i.fabricant} · " +
            "${i.contactsMax} contacts, ${i.canauxMax} canaux" + (i.relaie?.let { if (it) " · relaie les messages" else "" } ?: ""),
            style = MaterialTheme.typography.bodySmall)
    }
    // Empreintes de chemin : 1, 2 ou 3 octets par relais (firmware 1.14 et plus).
    val mode = avance.infosMeshCore?.modeEmpreinte
    if (mode == null) Text("Taille des empreintes de chemin : non réglable sur ce firmware.", style = MaterialTheme.typography.bodySmall)
    else {
        var choix by remember(mode) { mutableStateOf(mode) }
        var confirmer by remember { mutableStateOf(false) }
        Liste("Empreintes de chemin (mes envois en inondation)", listOf(0 to "1 octet (par défaut)", 1 to "2 octets", 2 to "3 octets"), choix) { choix = it }
        Text("Expérimental. Des empreintes plus longues évitent de confondre deux relais dans un réseau dense, mais un relais au firmware " +
            "ancien ne les comprend pas.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (choix != mode) Button(onClick = { confirmer = true }) { Text("Enregistrer les empreintes") }
        if (confirmer) Confirmer("Empreintes de ${choix + 1} octet(s) ?", "Vos messages en inondation porteront des empreintes de ${choix + 1} octet(s). " +
            "Vérifiez que les relais de votre secteur ont le firmware 1.14 ou plus.", sensible = true,
            surOui = { modele.envoyerALaRadio(pilote.ecrireModeEmpreinte(choix), "Empreintes de chemin", relire = false); confirmer = false },
            surNon = { confirmer = false })
    }
    // Région de diffusion : la clé se déduit du nom (« #nom »), comme un canal public.
    var region by remember(avance.region) { mutableStateOf(avance.region ?: "") }
    var confirmerRegion by remember { mutableStateOf(false) }
    Text("Région de diffusion : " + when (avance.region) { null -> "non lue (firmware ancien ?)"; "" -> "aucune"; else -> "« ${avance.region} »" },
        style = MaterialTheme.typography.bodySmall)
    if (avance.region != null) {
        OutlinedTextField(region, { region = it.take(30) }, label = { Text("Nom de région (vide : aucune)") }, singleLine = true)
        Text("Mes envois en inondation portent le code de cette région. Un répéteur réglé sur des régions (firmware 1.10 et plus) " +
            "ne les relaie que si elle est autorisée chez lui ; un répéteur sans région relaie tout. Les régions des répéteurs se règlent " +
            "dans Contacts › Gérer.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (region.trim().removePrefix("#") != avance.region) Button(onClick = { confirmerRegion = true }) { Text("Enregistrer la région") }
        // Pour cette session seulement (la radio l'oublie à son redémarrage).
        var session by remember { mutableStateOf("") }
        Text("Pour cette session : " + when (avance.porteeSession) { null -> "région par défaut"; else -> "région « ${avance.porteeSession} »" },
            style = MaterialTheme.typography.bodySmall)
        Row(Modifier.horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.porteeSession(null)), "Région par défaut pour la session", relire = false) }) { Text("Par défaut") }
            OutlinedTextField(session, { session = it.take(30) }, label = { Text("Autre région") }, singleLine = true, modifier = Modifier.width(160.dp))
            TextButton(enabled = OutilsMeshCore.nomDeRegionValide(session.trim()), onClick = {
                modele.envoyerALaRadio(listOf(pilote.porteeSession(session.trim())), "Région « ${session.trim()} » pour la session", relire = false); session = ""
            }) { Text("Utiliser") }
        }
    }
    if (confirmerRegion) Confirmer("Région de diffusion", if (region.isBlank()) "Retirer la région : vos envois porteront « ${OutilsMeshCore.REGION_DE_SECOURS} » (rien ne part sans région)."
        else "« ${region.trim().removePrefix("#")} » : vos envois en inondation porteront son code.", sensible = true,
        surOui = { modele.envoyerALaRadio(pilote.ecrireRegion(region.ifBlank { null }), "Région de diffusion", relire = false); confirmerRegion = false },
        surNon = { confirmerRegion = false })
}

/** La ligne de commande de MA radio MeshCore (« ver », « get name », « set tz.offset 1 »…). */
@Composable
private fun ConsoleLocale(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore, avance: PiloteRadio.Avance) {
    var commande by remember { mutableStateOf("") }
    Text("Ligne de commande de ma radio", style = MaterialTheme.typography.titleSmall)
    avance.consoleLocale.takeLast(12).forEach { l ->
        Text((if (l.moi) "> " else "") + l.texte, style = MaterialTheme.typography.bodySmall,
            fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
            color = if (l.moi) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface)
    }
    Row(Modifier.horizontalScroll(rememberScrollState())) {
        listOf("ver" to "Version", "board" to "Carte", "get name" to "Nom", "get tz.offset" to "Fuseau").forEach { (cmd, libelle) ->
            TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.commandeLocale(cmd)), "Commande « $cmd »", relire = false) }) { Text(libelle) }
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(commande, { commande = it }, label = { Text("Commande") }, singleLine = true, modifier = Modifier.weight(1f),
            textStyle = MaterialTheme.typography.bodyMedium.copy(fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace))
        TextButton(enabled = commande.trim().length >= 2, onClick = {
            modele.envoyerALaRadio(listOf(pilote.commandeLocale(commande)), "Commande « ${commande.trim()} »", relire = false); commande = ""
        }) { Text("Envoyer") }
    }
    Text("Firmware récent (v14 du protocole). « reboot », « set name », « set pin » s'appliquent tout de suite.",
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

/** Signer un texte avec la clé de la radio : prouver qu'un message vient bien d'elle. */
@Composable
private fun SignerUnTexte(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore, avance: PiloteRadio.Avance) {
    var ouvert by remember { mutableStateOf(false) }
    val presse = LocalClipboardManager.current
    OutlinedButton(onClick = { ouvert = true }, modifier = Modifier.fillMaxWidth()) { Text("Signer un texte avec la clé de la radio") }
    avance.signature?.let { (texte, sig) ->
        Text("Signature de « ${texte.take(40)}${if (texte.length > 40) "…" else ""} » : ${sig.enHex()}", style = MaterialTheme.typography.bodySmall,
            fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace)
        TextButton(onClick = { presse.setText(AnnotatedString(sig.enHex())) }) { Text("Copier la signature") }
    }
    if (ouvert) SaisieTexte("Texte à signer (8 Ko au plus)", "Texte", surAnnuler = { ouvert = false }) { texte ->
        if (texte.encodeToByteArray().size <= 8 * 1024) modele.envoyerALaRadio(pilote.signer(texte), "Signature", relire = false)
        ouvert = false
    }
}

/**
 * Sauvegarde de l'identité de la radio (clé privée, 64 octets) : affichée le temps de la noter ou
 * de la scanner, jamais gardée sur le téléphone ni copiée dans le presse-papiers ; effacée de la
 * mémoire dès qu'on quitte l'écran. Restaurer remplace l'identité de la radio.
 */
@Composable
private fun SauvegardeIdentite(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore, avance: PiloteRadio.Avance) {
    var exporter by remember { mutableStateOf(false) }
    var importer by remember { mutableStateOf(false) }
    var aConfirmer by remember { mutableStateOf<ByteArray?>(null) }
    var voirTexte by remember { mutableStateOf(false) }
    androidx.compose.runtime.DisposableEffect(Unit) { onDispose { pilote.oublierClePrivee() } }
    Text("Sauvegarde de l'identité", style = MaterialTheme.typography.titleSmall)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { exporter = true }) { Text("Exporter la clé privée") }
        OutlinedButton(onClick = { importer = true }) { Text("Restaurer") }
    }
    avance.clePrivee?.let { cle ->
        Card(Modifier.fillMaxWidth(), colors = androidx.compose.material3.CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
            Column(Modifier.padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Qui a cette clé se fait passer pour votre radio. Ne la photographiez pas, ne l'envoyez à personne.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onErrorContainer)
                CodeQr(cle.enHex())
                if (voirTexte) Text(cle.enHex().chunked(32).joinToString("\n"), style = MaterialTheme.typography.bodySmall,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace)
                Row {
                    TextButton(onClick = { voirTexte = !voirTexte }) { Text(if (voirTexte) "Masquer le texte" else "Afficher en texte") }
                    TextButton(onClick = { voirTexte = false; pilote.oublierClePrivee() }) { Text("Effacer de l'écran") }
                }
            }
        }
    }
    if (exporter) Confirmer("Exporter la clé privée ?", "Elle s'affichera à l'écran, le temps de la noter en lieu sûr. Elle n'est gardée nulle part sur le téléphone.",
        sensible = true, surOui = { modele.envoyerALaRadio(listOf(pilote.exporterClePrivee()), "Export de la clé privée", relire = false); exporter = false },
        surNon = { exporter = false })
    if (importer) SaisieTexte("Restaurer une identité", "Clé privée : 128 caractères hexadécimaux", surAnnuler = { importer = false }) { texte ->
        val cle = texte.depuisHex()
        if (cle.size == 64) aConfirmer = cle else modele.envoyerALaRadio(emptyList(), "Clé invalide (128 caractères hexadécimaux attendus)", relire = false)
        importer = false
    }
    aConfirmer?.let { cle ->
        ConfirmerEffacement("Remplacer l'identité de la radio",
            "La radio prendra cette identité tout de suite : ses contacts la reconnaîtront comme l'ancienne radio, plus comme celle-ci.",
            surOui = { modele.envoyerALaRadio(pilote.importerClePrivee(cle), "Identité restaurée", relire = false); cle.fill(0); aConfirmer = null },
            surNon = { cle.fill(0); aConfirmer = null })
    }
}

/** Meshtastic : les clés des radios autorisées à administrer celle-ci à distance (trois au plus). */
@Composable
private fun ClesAdministration(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    val securite = avance.reglages[fr.assistacrise.mobile.lien.meshtastic.Conteneur.CONFIG to 8]
    var ouvert by remember { mutableStateOf(false) }
    var ajout by remember { mutableStateOf(false) }
    val presse = LocalClipboardManager.current
    OutlinedButton(onClick = { ouvert = !ouvert }, modifier = Modifier.fillMaxWidth()) { Text("Administration à distance : clés autorisées") }
    if (!ouvert) return
    if (securite == null) {
        TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.admin(AdminMeshtastic.demanderConfig(SchemaMeshtastic.config.first { it.numero == 8 }))), "Lecture « Sécurité »", relire = false) }) {
            Text("Lire la section Sécurité")
        }
        return
    }
    AdminMeshtastic.clePublique(securite)?.let { k ->
        Text("Clé publique de cette radio (à donner à la radio qu'elle doit administrer) : ${base64(k)}", style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = { presse.setText(AnnotatedString(base64(k))) }) { Text("Copier ma clé publique") }
    }
    val cles = AdminMeshtastic.clesAdmin(securite)
    Text(if (cles.isEmpty()) "Aucune radio n'est autorisée à administrer celle-ci." else "Radios autorisées à administrer celle-ci :", style = MaterialTheme.typography.bodySmall)
    cles.forEach { k ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(base64(k), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
            TextButton(onClick = {
                modele.envoyerALaRadio(pilote.adminGroupe(listOf(AdminMeshtastic.ecrireConfig(SchemaMeshtastic.config.first { it.numero == 8 },
                    AdminMeshtastic.avecClesAdmin(securite, cles.filterNot { it.contentEquals(k) })))) +
                    listOfNotNull(pilote.admin(AdminMeshtastic.demanderConfig(SchemaMeshtastic.config.first { it.numero == 8 }))), "Clé retirée", relire = false)
            }) { Text("Retirer") }
        }
    }
    if (cles.size < 3) TextButton(onClick = { ajout = true }) { Text("Autoriser une radio (sa clé publique)") }
    if (ajout) SaisieTexte("Autoriser une radio à administrer celle-ci", "Clé publique (base64, 44 caractères)", surAnnuler = { ajout = false }) { texte ->
        val k = runCatching { Base64.decode(texte.trim(), Base64.DEFAULT) }.getOrNull()
        if (k == null || k.size != 32) modele.envoyerALaRadio(emptyList(), "Clé invalide (32 octets en base64 attendus)", relire = false)
        else modele.envoyerALaRadio(pilote.adminGroupe(listOf(AdminMeshtastic.ecrireConfig(SchemaMeshtastic.config.first { it.numero == 8 },
            AdminMeshtastic.avecClesAdmin(securite, cles + k)))) +
            listOfNotNull(pilote.admin(AdminMeshtastic.demanderConfig(SchemaMeshtastic.config.first { it.numero == 8 }))), "Radio autorisée", relire = false)
        ajout = false
    }
}

/** Administrer un autre nœud Meshtastic : lire et modifier ses réglages, le redémarrer. */
@Composable
private fun AdministrationDistante(modele: ModeleApplication, pilote: PiloteMeshtastic, n: fr.assistacrise.mobile.lien.meshtastic.NoeudMeshtastic,
                                   avance: PiloteRadio.Avance) {
    val d = avance.distants[n.numero]
    var ouverte by remember { mutableStateOf<SectionReglage?>(null) }
    var redemarrer by remember { mutableStateOf(false) }
    var canalEdite by remember { mutableStateOf<CanalMeshtastic?>(null) }
    var identite by remember { mutableStateOf(false) }
    var positionIci by remember { mutableStateOf(false) }
    var oublierNoeuds by remember { mutableStateOf(false) }
    val nom = n.nomCourt.ifBlank { n.identifiant }
    Column(Modifier.fillMaxWidth().padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        HorizontalDivider()
        Text("Possible si la clé publique de ma radio figure dans les clés d'administration de $nom (Réglages › Administration à distance, " +
            "sur sa radio). Chaque échange passe par le réseau : comptez de quelques secondes à une minute.", style = MaterialTheme.typography.bodySmall)
        d?.raison?.let { Text("Refusé : $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        d?.proprietaire?.let { (l, c) -> Text("Identité : $l ($c)", style = MaterialTheme.typography.bodySmall) }
        val demandee = d?.demandeMs
        if (demandee != null && (d.reponseMs ?: 0) < demandee && d.raison == null)
            Text("Demande partie ${ilYA(demandee)}, réponse attendue…", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
        TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.adminDistant(n.numero, AdminMeshtastic.demanderProprietaire(), false)), "Identité de $nom demandée", relire = false) }) {
            Text("Lire son identité")
        }
        (SchemaMeshtastic.config + SchemaMeshtastic.modules).forEach { s ->
            val lue = d?.reglages?.containsKey(s.conteneur to s.numero) == true
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(s.libelle, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { modele.envoyerALaRadio(listOfNotNull(pilote.adminDistant(n.numero, AdminMeshtastic.demanderConfig(s), false)), "Lecture « ${s.libelle} » de $nom", relire = false) }) {
                    Text(if (lue) "Relire" else "Lire")
                }
                if (lue) TextButton(onClick = { ouverte = s }) { Text("Modifier") }
            }
        }
        // Ses canaux (lecture un par un, 8 emplacements), son identité, sa position fixe, sa liste de nœuds.
        Text("Canaux", style = MaterialTheme.typography.labelLarge)
        TextButton(onClick = { modele.envoyerALaRadio((0 until 8).mapNotNull { pilote.adminDistant(n.numero, AdminMeshtastic.demanderCanal(it), false) },
            "Lecture des canaux de $nom", relire = false) }) { Text(if (d?.canaux.isNullOrEmpty()) "Lire ses canaux" else "Relire ses canaux") }
        d?.canaux?.values?.filter { it.role != 0 }?.sortedBy { it.index }?.forEach { c ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${c.index} · ${c.nom.ifBlank { "Primaire" }}${if (c.role == 1) " (primaire)" else ""}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                TextButton(onClick = { canalEdite = c }) { Text("Modifier") }
            }
        }
        Row(Modifier.horizontalScroll(rememberScrollState())) {
            TextButton(onClick = { identite = true }) { Text("Changer son identité") }
            TextButton(onClick = { positionIci = true }) { Text("Position fixe : ici") }
            TextButton(onClick = { modifierDistant(modele, pilote, n.numero, nom, AdminMeshtastic.retirerPositionFixe(), "Position fixe de $nom retirée") }) { Text("Retirer sa position fixe") }
            TextButton(onClick = { oublierNoeuds = true }) { Text("Vider sa liste de nœuds") }
        }
        Text("Sa liste de nœuds elle-même ne se lit pas à distance : le protocole ne le permet pas.", style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        OutlinedButton(onClick = { redemarrer = true }) { Text("Redémarrer $nom") }
    }
    canalEdite?.let { c ->
        EditeurCanalMeshtastic(c, { canalEdite = null }) { nouveau ->
            modifierDistant(modele, pilote, n.numero, nom, AdminMeshtastic.ecrireCanal(nouveau), "Canal ${nouveau.index} de $nom",
                relecture = AdminMeshtastic.demanderCanal(nouveau.index))
            canalEdite = null
        }
    }
    if (identite) {
        var nomLong by remember { mutableStateOf(d?.proprietaire?.first ?: n.nomLong) }
        var nomCourt by remember { mutableStateOf(d?.proprietaire?.second ?: n.nomCourt) }
        AlertDialog(onDismissRequest = { identite = false }, title = { Text("Identité de $nom") },
            text = { Column {
                OutlinedTextField(nomLong, { nomLong = it.take(39) }, label = { Text("Nom long") }, singleLine = true)
                OutlinedTextField(nomCourt, { nomCourt = it.take(4) }, label = { Text("Nom court (4 caractères)") }, singleLine = true)
            } },
            confirmButton = { TextButton(onClick = {
                modifierDistant(modele, pilote, n.numero, nom, AdminMeshtastic.ecrireProprietaire(nomLong, nomCourt), "Identité de $nom",
                    relecture = AdminMeshtastic.demanderProprietaire())
                identite = false
            }) { Text("Enregistrer") } },
            dismissButton = { TextButton(onClick = { identite = false }) { Text("Annuler") } })
    }
    if (positionIci) {
        val ici = modele.positionDuTelephone()
        if (ici == null) { modele.envoyerALaRadio(emptyList(), "Position du téléphone inconnue", relire = false); positionIci = false }
        else Confirmer("Fixer la position de $nom ici ?", "${nombre(ici.first, 5)}, ${nombre(ici.second, 5)} — à faire en étant près de la radio.", false,
            { modifierDistant(modele, pilote, n.numero, nom, AdminMeshtastic.positionFixe(ici.first, ici.second), "Position fixe de $nom"); positionIci = false },
            { positionIci = false })
    }
    if (oublierNoeuds) ConfirmerEffacement("Vider la liste de nœuds de $nom", "Elle oubliera les nœuds entendus (ses favoris restent).",
        surOui = { modifierDistant(modele, pilote, n.numero, nom, AdminMeshtastic.reinitialiserNoeuds(), "Liste de nœuds de $nom vidée"); oublierNoeuds = false },
        surNon = { oublierNoeuds = false })
    ouverte?.let { s ->
        val origine = d?.reglages?.get(s.conteneur to s.numero) ?: run { ouverte = null; return }
        EditeurSection(s, origine, { ouverte = null }) { contenu ->
            val trame = pilote.adminDistant(n.numero, AdminMeshtastic.ecrireConfig(s, contenu), true)
            if (trame == null) modele.envoyerALaRadio(emptyList(), "Clé de session expirée : relisez « ${s.libelle} » puis recommencez", relire = false)
            else modele.envoyerALaRadio(listOfNotNull(trame, pilote.adminDistant(n.numero, AdminMeshtastic.demanderConfig(s), false)),
                "Réglages « ${s.libelle} » de $nom", relire = false)
            ouverte = null
        }
    }
    if (redemarrer) Confirmer("Redémarrer $nom ?", "Il sera injoignable une trentaine de secondes.", false, {
        val trame = pilote.adminDistant(n.numero, AdminMeshtastic.redemarrer(), true)
        if (trame == null) modele.envoyerALaRadio(emptyList(), "Clé de session expirée : lisez d'abord un réglage de $nom", relire = false)
        else modele.envoyerALaRadio(listOf(trame), "Redémarrage de $nom", relire = false)
        redemarrer = false
    }, { redemarrer = false })
}

/** Meshtastic : récupérer auprès d'un routeur Store & Forward les messages manqués. */
@Composable
private fun MessagesEnDiffere(modele: ModeleApplication, pilote: PiloteMeshtastic, avance: PiloteRadio.Avance) {
    var choisir by remember { mutableStateOf(false) }
    Text("Messages manqués (Store & Forward)", style = MaterialTheme.typography.titleSmall)
    Text("Un routeur Store & Forward garde les messages des dernières heures et les rejoue à qui les demande. " +
        "Il refuse sur le canal public par défaut : demandez-les sur un canal d'équipe ou de crise.", style = MaterialTheme.typography.bodySmall)
    fun nom(x: Long) = avance.noeuds[x]?.let { it.nomCourt.ifBlank { it.nomLong } }?.ifBlank { null } ?: "!" + x.toString(16).padStart(8, '0')
    val canalSf = avance.canauxMeshtastic.values.filter { it.role != 0 }.sortedBy { it.index }.let { l -> l.firstOrNull { it.role == 2 } ?: l.firstOrNull() }?.index ?: 0
    avance.routeurs.forEach { (num, r) ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("${nom(num)} : " + listOfNotNull(if (r.vuMs > 0) "vu ${ilYA(r.vuMs)}" else null, r.fenetreMin?.let { "garde ${it / 60} h" },
                r.etat, r.annonces?.let { "${r.rejoues} sur $it reçu(s)" } ?: r.rejoues.takeIf { it > 0 }?.let { "$it reçu(s)" }).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
            TextButton(onClick = { modele.envoyerALaRadio(listOf(pilote.demanderStatsRouteur(num, canalSf)), "Statistiques de ${nom(num)} demandées", relire = false) }) { Text("Stats") }
        }
    }
    if (avance.routeurs.isEmpty()) Text("Aucun routeur entendu pour l'instant (ils s'annoncent de temps en temps).", style = MaterialTheme.typography.bodySmall)
    OutlinedButton(onClick = { choisir = true }, modifier = Modifier.fillMaxWidth()) { Text("Récupérer les messages manqués") }
    if (choisir) {
        val candidats = (avance.routeurs.keys.toList() + avance.noeuds.keys.filter { it != avance.monNoeud && it !in avance.routeurs })
        var routeur by remember { mutableStateOf(candidats.firstOrNull() ?: 0L) }
        val canaux = avance.canauxMeshtastic.values.filter { it.role != 0 }.sortedBy { it.index }
        var canal by remember { mutableStateOf(canaux.firstOrNull { it.role == 2 }?.index ?: canaux.firstOrNull()?.index ?: 0) }
        var heures by remember { mutableStateOf(4) }
        AlertDialog(onDismissRequest = { choisir = false }, title = { Text("Messages manqués") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (candidats.isEmpty()) Text("Aucun nœud connu.")
                    else Liste("Routeur", candidats.take(40).map { it.toInt() to (nom(it) + if (it in avance.routeurs) " (routeur)" else "") },
                        routeur.toInt()) { v -> routeur = candidats.first { it.toInt() == v } }
                    Liste("Canal", canaux.map { it.index to it.nom.ifBlank { "Primaire" } }, canal) { canal = it }
                    Liste("Depuis", listOf(1 to "1 heure", 4 to "4 heures", 12 to "12 heures", 24 to "24 heures"), heures) { heures = it }
                    Text("Le routeur plafonne la durée selon son réglage (4 heures par défaut). Les messages arrivent un à un, sans faire sonner le téléphone.",
                        style = MaterialTheme.typography.bodySmall)
                }
            },
            confirmButton = { TextButton(enabled = candidats.isNotEmpty(), onClick = {
                modele.envoyerALaRadio(listOf(pilote.demanderHistorique(routeur, heures * 60, canal)), "Messages manqués demandés à ${nom(routeur)}", relire = false)
                choisir = false
            }) { Text("Demander") } },
            dismissButton = { TextButton(onClick = { choisir = false }) { Text("Annuler") } })
    }
}

/**
 * Les régions d'un répéteur MeshCore (28/11/2026, firmware 1.10 et plus) : l'arbre sous « * »
 * (les messages sans région), la diffusion autorisée ou bloquée par région, la région d'accueil
 * et celle par défaut. Tout passe par sa ligne de commande ; « Enregistrer » les garde après
 * un redémarrage.
 */
@Composable
private fun RegionsDuRepeteur(modele: ModeleApplication, pilote: fr.assistacrise.mobile.lien.PiloteMeshCore,
                              c: AdminMeshCore.Contact, s: PiloteRadio.SessionRepeteur) {
    var creer by remember(c.pubkeyHex) { mutableStateOf(false) }
    var choisie by remember(c.pubkeyHex) { mutableStateOf<OutilsMeshCore.RegionRepeteur?>(null) }
    var retirer by remember(c.pubkeyHex) { mutableStateOf<String?>(null) }
    val nom = c.nom.ifBlank { c.pubkeyHex.take(8) }
    fun envoyer(vararg commandes: String, resume: String) {
        modele.envoyerALaRadio(commandes.map { pilote.commandeRepeteur(c.pubkeyHex, it, System.currentTimeMillis() / 1000) }, resume, relire = false)
    }
    Text("Régions", style = MaterialTheme.typography.titleSmall)
    Text("Le répéteur ne relaie une diffusion que si sa région est autorisée (F). « * » : les messages sans région.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Row(Modifier.horizontalScroll(rememberScrollState())) {
        TextButton(onClick = { envoyer("region", "region default", resume = "Lecture des régions de $nom") }) { Text(if (s.regions == null) "Lire les régions" else "Relire") }
        TextButton(onClick = { creer = true }) { Text("Créer une région") }
        if (s.regionParDefaut?.isNotEmpty() == true) TextButton(onClick = { envoyer("region default <null>", "region", resume = "Région par défaut retirée") }) { Text("Retirer la région par défaut") }
    }
    s.regions?.let { arbre ->
        arbre.forEach { r ->
            val details = listOfNotNull(if (r.diffusion) "diffusion autorisée" else "bloquée",
                if (r.accueil || s.regionAccueil == r.nom) "accueil" else null, if (s.regionParDefaut == r.nom) "par défaut" else null)
            Text("  ".repeat(r.profondeur) + (if (r.nom == "*") "* (sans région)" else r.nom) + " — " + details.joinToString(", "),
                style = MaterialTheme.typography.bodySmall, color = if (r.diffusion) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error,
                modifier = Modifier.fillMaxWidth().clickable { choisie = r }.padding(vertical = 2.dp))
        }
        if (s.regionsTronquees) Text("La réponse du répéteur est limitée à 160 caractères : la fin de l'arbre peut manquer.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text("Touchez une région pour la régler.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (s.regionsAEnregistrer) {
        Button(onClick = { envoyer("region save", resume = "Régions enregistrées sur $nom") }) { Text("Enregistrer les régions (sinon perdues au redémarrage)") }
    }
    // Limites de sauts (0 à 64) : sans région, en général, pour les annonces. La réponse « > N » s'affiche dans la console.
    listOf("flood.max.unscoped" to "Limite de sauts des messages sans région", "flood.max" to "Limite de sauts de toute diffusion",
        "flood.max.advert" to "Limite de sauts des annonces").forEach { (reglage, libelle) ->
        var limite by remember(c.pubkeyHex, reglage) { mutableStateOf("") }
        Text("$libelle (0 à 64) :", style = MaterialTheme.typography.bodySmall)
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { envoyer("get $reglage", resume = "Lecture : $libelle") }) { Text("Lire") }
            OutlinedTextField(limite, { limite = it.filter(Char::isDigit).take(2) }, label = { Text("Sauts") }, singleLine = true, modifier = Modifier.width(100.dp))
            TextButton(enabled = limite.toIntOrNull()?.let { it in 0..64 } == true, onClick = { envoyer("set $reglage $limite", resume = libelle); limite = "" }) { Text("Enregistrer") }
        }
    }
    // Tout un arbre en une ligne (« region def a b c|* d ») : 160 caractères au plus.
    var arbre by remember(c.pubkeyHex) { mutableStateOf("") }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(arbre, { arbre = it.take(150) }, label = { Text("Arbre en une ligne (region def)") }, singleLine = true, modifier = Modifier.weight(1f))
        TextButton(enabled = arbre.isNotBlank(), onClick = { envoyer("region def ${arbre.trim()}", resume = "Arbre de régions"); arbre = "" }) { Text("Créer") }
    }
    Text("Exemple : « Europe France Gironde|France Landes » crée Europe › France › Gironde et Landes sous France. « nom|* » remonte à la racine.",
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

    choisie?.let { r ->
        val etoile = r.nom == "*"
        AlertDialog(onDismissRequest = { choisie = null }, title = { Text(if (etoile) "Messages sans région" else "Région « ${r.nom} »") },
            text = {
                Column {
                    Text(if (r.diffusion) "Le répéteur relaie ces diffusions." else "Le répéteur ne relaie pas ces diffusions.")
                    if (!etoile) {
                        TextButton(onClick = { envoyer("region home ${r.nom}", "region", resume = "Région d'accueil : ${r.nom}"); choisie = null }) { Text("En faire la région d'accueil") }
                        TextButton(onClick = { envoyer("region default ${r.nom}", "region", resume = "Région par défaut : ${r.nom}"); choisie = null }) { Text("En faire la région par défaut") }
                        TextButton(onClick = { retirer = r.nom; choisie = null }) { Text("Retirer cette région") }
                    }
                }
            },
            confirmButton = { TextButton(onClick = {
                envoyer(if (r.diffusion) "region denyf ${r.nom}" else "region allowf ${r.nom}", "region",
                    resume = if (r.diffusion) "Diffusion bloquée : ${r.nom}" else "Diffusion autorisée : ${r.nom}")
                choisie = null
            }) { Text(if (r.diffusion) "Bloquer la diffusion" else "Autoriser la diffusion") } },
            dismissButton = { TextButton(onClick = { choisie = null }) { Text("Fermer") } })
    }
    retirer?.let { r ->
        Confirmer("Retirer « $r » ?", "Ses sous-régions doivent d'abord être retirées. Pensez à enregistrer ensuite.", false,
            { envoyer("region remove $r", "region", resume = "Région retirée : $r"); retirer = null }, { retirer = null })
    }
    if (creer) {
        var nouveau by remember { mutableStateOf("") }
        val parents = s.regions?.map { it.nom } ?: listOf("*")
        var parent by remember { mutableStateOf("*") }
        AlertDialog(onDismissRequest = { creer = false }, title = { Text("Créer une région") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(nouveau, { nouveau = it.take(30) }, label = { Text("Nom (sans espace)") }, singleLine = true)
                    if (nouveau.isNotEmpty() && !OutilsMeshCore.nomDeRegionValide(nouveau.trim()))
                        Text("Lettres, chiffres, « - », 30 caractères au plus, sans espace.", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                    Liste("Dans", parents.mapIndexed { i, n -> i to (if (n == "*") "* (racine)" else n) }, parents.indexOf(parent).coerceAtLeast(0)) { parent = parents[it] }
                    Text("Une région publique : sa clé se déduit du nom, toutes les radios qui l'emploient se comprennent. " +
                        "La diffusion y est autorisée dès sa création.", style = MaterialTheme.typography.bodySmall)
                }
            },
            confirmButton = { TextButton(enabled = OutilsMeshCore.nomDeRegionValide(nouveau.trim()), onClick = {
                val n = nouveau.trim()
                envoyer(if (parent == "*") "region put $n" else "region put $n $parent", "region", resume = "Région créée : $n")
                creer = false
            }) { Text("Créer") } },
            dismissButton = { TextButton(onClick = { creer = false }) { Text("Annuler") } })
    }
}


/**
 * Les coupures du Bluetooth depuis l'ouverture de l'application (28/11/2026) : combien, la
 * dernière avec sa cause selon Android, et le temps qu'a mis la liaison à revenir.
 */
@Composable
private fun JournalDesCoupures(modele: ModeleApplication) {
    val coupures by modele.coupuresRadio.collectAsStateWithLifecycle()
    val doublons by modele.doublonsRadio.collectAsStateWithLifecycle()
    var detail by rememberSaveable { mutableStateOf(false) }
    if (doublons > 0) Text("Messages reçus en double et écartés : $doublons depuis l'ouverture", style = MaterialTheme.typography.bodySmall,
        modifier = Modifier.padding(horizontal = 16.dp))
    // Les échecs de reconnexion (liaison jamais prête) ne sont pas des coupures.
    val vraies = coupures.filter { it.tenueMs != null }
    if (vraies.isEmpty()) return
    val heure = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.FRANCE)
    fun ligne(c: fr.assistacrise.mobile.LiaisonRadio.Coupure) = "${heure.format(java.util.Date(c.heureMs))} · " +
        fr.assistacrise.mobile.LiaisonRadio.raisonCoupure(c.code) + " (code ${c.code})" +
        (c.tenueMs?.let { " · liaison tenue " + if (it < 60_000) "${it / 1000} s" else dureeLisible(it / 1000) } ?: "") +
        (c.repriseMs?.let { " · revenue en ${it / 1000} s" } ?: " · pas encore revenue")
    Text("Coupures Bluetooth : ${vraies.size} depuis l'ouverture · dernière : ${ligne(vraies.last())}",
        style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(horizontal = 16.dp).clickable { detail = !detail })
    if (detail) Column(Modifier.padding(horizontal = 16.dp)) {
        vraies.takeLast(15).reversed().forEach { Text(ligne(it), style = MaterialTheme.typography.labelSmall) }
        Text("Code 8 : la radio ne répond plus (distance, ou radio occupée). Code 19 : la radio a fermé la liaison (son firmware). " +
            "Code 22 : le téléphone l'a fermée (économie d'énergie).", style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}


/** Une modification d'un nœud distant : avec la clé de session, sinon on dit de relire d'abord. */
private fun modifierDistant(modele: ModeleApplication, pilote: PiloteMeshtastic, noeud: Long, nom: String, message: ByteArray, resume: String,
                            relecture: ByteArray? = null) {
    val trame = pilote.adminDistant(noeud, message, true)
    if (trame == null) modele.envoyerALaRadio(emptyList(), "Clé de session expirée ou absente : lisez d'abord un réglage de $nom, puis recommencez", relire = false)
    else modele.envoyerALaRadio(listOfNotNull(trame, relecture?.let { pilote.adminDistant(noeud, it, false) }), resume, relire = false)
}

/** Le test de portée Meshtastic : les paquets « seq N » reçus, en direct seulement, avec leur signal. */
@Composable
private fun TestDePortee(avance: PiloteRadio.Avance) {
    Text("Test de portée", style = MaterialTheme.typography.titleSmall)
    if (avance.portee.isEmpty()) {
        Text("Aucun paquet reçu. Sur la radio émettrice : Réglages › Modules › range_test, activé avec une période d'envoi ; " +
            "les paquets n'arrivent qu'en direct, sans relais.", style = MaterialTheme.typography.bodySmall)
        return
    }
    val heure = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.FRANCE)
    fun nom(x: Long) = avance.noeuds[x]?.let { it.nomCourt.ifBlank { it.nomLong } }?.ifBlank { null } ?: "!" + x.toString(16).padStart(8, '0')
    avance.portee.takeLast(20).reversed().forEach { m ->
        Text("${heure.format(java.util.Date(m.recuMs))} · ${nom(m.de)} · ${m.texte}" + listOfNotNull(m.snr?.let { " · SNR ${nombre(it.toDouble())} dB" },
            m.rssi?.let { " · $it dBm".replace('-', '−') }).joinToString(""), style = MaterialTheme.typography.bodySmall)
    }
    Text("${avance.portee.size} paquet(s) reçu(s) · un numéro qui saute = un paquet perdu.", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}
