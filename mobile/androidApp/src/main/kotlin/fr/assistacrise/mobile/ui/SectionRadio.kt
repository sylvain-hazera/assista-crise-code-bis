package fr.assistacrise.mobile.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.LiaisonRadio
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.lien.CadrageFlux
import fr.assistacrise.mobile.lien.Protocole

/**
 * La radio de l'intervenant : la connecter, voir ce qu'elle sait faire, la quitter.
 *
 * L'écran simple dit seulement si le canal de chaque équipe s'y trouve. « Utilisateur radio
 * avancé » (22/11/2026) ouvre l'intégralité des menus : canaux, contacts, réglages, outils.
 */
@Composable
fun SectionRadio(modele: ModeleApplication) {
    val contexte = LocalContext.current
    val etats by modele.radios.collectAsStateWithLifecycle()
    val trouvees by modele.radiosTrouvees.collectAsStateWithLifecycle()
    val erreurRecherche by modele.erreurRechercheRadio.collectAsStateWithLifecycle()
    val equipes by modele.equipes.collectAsStateWithLifecycle()
    var choix by rememberSaveable { mutableStateOf(false) }
    var parLeReseau by rememberSaveable { mutableStateOf(false) }
    var parUsb by rememberSaveable { mutableStateOf(false) }
    val demande = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { accordees ->
        if (accordees.values.all { it }) { choix = true; modele.chercherDesRadios() }
    }
    val actives = etats.filter { it.phase != LiaisonRadio.Phase.ABSENTE || it.erreur != null }
    // Un citoyen n'a pas de canal d'équipe ; le poste de pilotage, lui, est passerelle même sans équipe (02/12/2026).
    if (!fr.assistacrise.mobile.Poste.pilotage && equipes.isEmpty() && etats.all { it.phase == LiaisonRadio.Phase.ABSENTE }) return

    Spacer(Modifier.height(24.dp))
    Text("Radio", style = MaterialTheme.typography.titleMedium)
    Spacer(Modifier.height(6.dp))
    // Une radio par protocole, les deux à la fois si l'intervenant les a (23/11/2026).
    Protocole.entries.forEach { protocole ->
        // La radio principale de chaque protocole : les deux premiers emplacements.
        val etat = etats[if (protocole == Protocole.MESHCORE) 1 else 0]
        BlocRadio(modele, protocole, etat, equipes)
    }
    // Passerelle pilotage (02/12/2026) : radios supplémentaires, paramètres radio différents.
    RadiosSupplementaires(modele)
    if (etats.any { it.phase == LiaisonRadio.Phase.PRETE }) {
        if (etats.count { it.phase == LiaisonRadio.Phase.PRETE } > 1) Text(
            "Deux radios : sans réseau, chaque message d'équipe part sur les deux, pour que les deux réseaux l'entendent.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp),
        )
        // Emplacements d'urgence 5-6-7 (25/11/2026) : préparer la radio, la remettre comme avant.
        etats.filter { it.phase == LiaisonRadio.Phase.PRETE }.mapNotNull { it.protocole }.forEach { p ->
            PreparerEtRestaurer(modele, p)
        }
        // « Utilisateur radio avancé » : l'intégralité des menus de la radio (22/11/2026).
        androidx.compose.foundation.layout.Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically, modifier = Modifier.padding(top = 8.dp)) {
            Text("Utilisateur radio avancé", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            androidx.compose.material3.Switch(checked = modele.modeRadioAvance, onCheckedChange = modele::basculerModeRadioAvance)
        }
        if (modele.modeRadioAvance) {
            Button(onClick = { modele.aller(fr.assistacrise.mobile.Ecran.RADIO_AVANCEE) }, modifier = Modifier.padding(top = 4.dp)) {
                Text("Canaux, contacts, réglages de la radio")
            }
        }
    }
    // Un emplacement libre : on peut connecter une (autre) radio.
    if (etats.any { it.phase == LiaisonRadio.Phase.ABSENTE }) {
        if (actives.isEmpty()) Text(
            "Connectez votre radio MeshCore ou Meshtastic (ou une de chaque) : sans réseau, vos messages d'équipe passeront par elle.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        erreurRecherche?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Refus, modifier = Modifier.padding(top = 4.dp)) }
        Row(Modifier.padding(top = 8.dp)) {
            Button(onClick = {
                if (LiaisonRadio.autorise(contexte)) { choix = true; modele.chercherDesRadios() }
                else demande.launch(LiaisonRadio.PERMISSIONS)
            }) { Text(if (etats.any { it.phase == LiaisonRadio.Phase.PRETE }) "Connecter une seconde radio" else "Connecter une radio") }
        }
        // Une radio reliée au Wi-Fi (Heltec V3, T-Deck…) : pas de Bluetooth ni d'autorisation.
        OutlinedButton(onClick = { parLeReseau = true }, modifier = Modifier.padding(top = 4.dp)) {
            Text("Connecter par le réseau (Wi-Fi)")
        }
        // Une radio branchée au téléphone ou à la tablette par un câble (OTG), 02/12/2026.
        OutlinedButton(onClick = { parUsb = true }, modifier = Modifier.padding(top = 4.dp)) {
            Text("Connecter en USB (câble)")
        }
    }

    if (parLeReseau) DialogueRadioReseau(modele) { parLeReseau = false }
    if (parUsb) DialogueRadioUsb(modele) { parUsb = false }

    if (choix) {
        AlertDialog(
            onDismissRequest = { choix = false; modele.arreterLaRecherche() },
            title = { Text("Radios à portée") },
            text = {
                Column {
                    if (trouvees.isEmpty()) {
                        Text("Recherche… Allumez votre radio et fermez l'application qui y serait déjà connectée : une radio ne parle qu'à un téléphone à la fois.")
                    }
                    trouvees.forEachIndexed { rang, radio ->
                        if (rang > 0) HorizontalDivider()
                        Column(Modifier.fillMaxWidth().clickable { choix = false; modele.connecterLaRadio(radio) }.padding(vertical = 10.dp)) {
                            Text(radio.nom, style = MaterialTheme.typography.bodyLarge)
                            val occupe = etats.firstOrNull { it.protocole == radio.protocole && it.phase != LiaisonRadio.Phase.ABSENTE }
                            Text(radio.protocole.libelle + (occupe?.takeIf { !modele.emplacementLibre(radio.protocole) }
                                ?.let { " · remplacera ${it.nom ?: "la radio " + radio.protocole.libelle}" } ?: ""),
                                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { choix = false; modele.arreterLaRecherche() }) { Text("Fermer") } },
        )
    }
}

/** Les radios supplémentaires d'une passerelle pilotage : chacune relayée vers le serveur. */
@Composable
private fun RadiosSupplementaires(modele: ModeleApplication) {
    val liaisons = modele.radiosSupplementaires
    if (liaisons.isEmpty()) return
    val etatsSupp = liaisons.map { it.etat.collectAsStateWithLifecycle().value }
    val occupees = liaisons.zip(etatsSupp).filter { (l, e) -> l.choisie() || e.phase != LiaisonRadio.Phase.ABSENTE }
    Text("Radios supplémentaires de la passerelle", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 12.dp))
    Text("Jusqu'à ${fr.assistacrise.mobile.RADIOS_PAR_PROTOCOLE_PILOTAGE} radios par protocole, chacune avec ses propres réglages radio : " +
        "une nouvelle radio du même protocole s'ajoute ici. Chacune est relayée vers le serveur ; la messagerie radio reste celle " +
        "de la radio principale.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    occupees.forEach { (l, e) ->
        Row(Modifier.padding(top = 6.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("${e.nom ?: "Radio"} · ${l.emplacement.libelle} ${l.rang + 1}" +
                    if (e.usb) " · en USB" else if (e.reseau) " · par le réseau" else " · Bluetooth", style = MaterialTheme.typography.bodyMedium)
                Text(when (e.phase) {
                    LiaisonRadio.Phase.PRETE -> "Prête"
                    LiaisonRadio.Phase.CONNEXION, LiaisonRadio.Phase.RECHERCHE -> "Connexion…"
                    LiaisonRadio.Phase.ABSENTE -> e.erreur ?: "Reconnexion en attente"
                }, style = MaterialTheme.typography.bodySmall, color = if (e.erreur != null) Refus else MaterialTheme.colorScheme.onSurfaceVariant)
            }
            TextButton(onClick = { modele.deconnecterLiaison(l.id) }) { Text("Déconnecter") }
        }
    }
}

/** Une radio branchée en USB (02/12/2026) : les appareils reconnus, et le protocole à y parler. */
@Composable
private fun DialogueRadioUsb(modele: ModeleApplication, fermer: () -> Unit) {
    val contexte = androidx.compose.ui.platform.LocalContext.current
    var protocole by rememberSaveable { mutableStateOf(Protocole.MESHCORE) }
    var appareils by remember { mutableStateOf(fr.assistacrise.mobile.UsbSerie.appareils(contexte)) }
    AlertDialog(
        onDismissRequest = fermer,
        title = { Text("Radio en USB") },
        text = {
            Column {
                Row {
                    Protocole.entries.forEach { p ->
                        FilterChip(selected = protocole == p, onClick = { protocole = p }, label = { Text(p.libelle) },
                            modifier = Modifier.padding(end = 8.dp))
                    }
                }
                if (appareils.isEmpty()) Text("Aucune radio USB reconnue. Branchez-la avec un câble OTG (puces CP210x, CH34x ou USB natif), " +
                    "puis « Chercher à nouveau ».", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
                appareils.forEach { a ->
                    TextButton(onClick = { modele.connecterLaRadioParUsb(protocole, a); fermer() }, modifier = Modifier.fillMaxWidth()) {
                        Text(a.nom)
                    }
                }
                Text("Android demande l'accord à chaque branchement. La radio est alimentée par le câble ; " +
                    "une radio MeshCore ne parle qu'à un appareil à la fois.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 8.dp))
            }
        },
        confirmButton = { TextButton(onClick = { appareils = fr.assistacrise.mobile.UsbSerie.appareils(contexte) }) { Text("Chercher à nouveau") } },
        dismissButton = { TextButton(onClick = fermer) { Text("Fermer") } },
    )
}

/**
 * Joindre une radio par son adresse sur le réseau local. Le lien TCP n'est pas chiffré, à la
 * différence du Bluetooth appairé : seule une adresse locale est acceptée, et on le dit.
 */
@Composable
private fun DialogueRadioReseau(modele: ModeleApplication, fermer: () -> Unit) {
    var protocole by rememberSaveable { mutableStateOf(Protocole.MESHCORE) }
    var adresse by rememberSaveable { mutableStateOf("") }
    var refus by rememberSaveable { mutableStateOf<String?>(null) }
    AlertDialog(
        onDismissRequest = fermer,
        title = { Text("Radio sur le réseau") },
        text = {
            Column {
                Row {
                    Protocole.entries.forEach { p ->
                        FilterChip(
                            selected = protocole == p, onClick = { protocole = p; refus = null },
                            label = { Text(p.libelle) }, modifier = Modifier.padding(end = 8.dp),
                        )
                    }
                }
                OutlinedTextField(
                    value = adresse, onValueChange = { adresse = it; refus = null },
                    label = { Text("Adresse de la radio") },
                    placeholder = { Text("192.168.1.42") },
                    supportingText = { Text("Port ${CadrageFlux.pour(protocole).portParDefaut} par défaut ; « adresse:port » pour un autre.") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                )
                refus?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Refus, modifier = Modifier.padding(top = 4.dp)) }
                Text(
                    "Le Wi-Fi de la radio doit être activé (MeshCore : firmware « companion » Wi-Fi ; " +
                        "Meshtastic : réglage Réseau > Wi-Fi). La liaison n'est pas chiffrée : à n'utiliser que sur " +
                        "un Wi-Fi de confiance, celui de la radio ou du poste de commandement. " +
                        "Une radio MeshCore ne parle qu'à un appareil à la fois.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
        },
        confirmButton = {
            Button(onClick = {
                refus = modele.connecterLaRadioParLeReseau(protocole, adresse)
                if (refus == null) fermer()
            }) { Text("Connecter") }
        },
        dismissButton = { TextButton(onClick = fermer) { Text("Annuler") } },
    )
}

/** L'état d'une des deux radios (Meshtastic ou MeshCore), et ce qu'on peut en faire. */
@Composable
private fun BlocRadio(modele: ModeleApplication, protocole: Protocole, etat: LiaisonRadio.Etat, equipes: List<fr.assistacrise.mobile.domaine.Equipe>) {
    when (etat.phase) {
        LiaisonRadio.Phase.PRETE -> Column(Modifier.padding(bottom = 8.dp)) {
            val avance by modele.avanceDe(protocole).collectAsStateWithLifecycle()
            Text("${etat.nom ?: "Radio"} · ${protocole.libelle}${if (etat.usb) " · en USB" else if (etat.reseau) " · par le réseau" else ""}",
                 style = MaterialTheme.typography.bodyLarge)
            // Batterie de la radio (26/11/2026) : MeshCore en millivolts, Meshtastic en %.
            libelleBatterie(avance.batterieMv, avance.batteriePourcent)?.let { b ->
                Text(b, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text(
                "Sans réseau, vos messages d'équipe partent par cette radio, sur le canal de l'équipe.",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            // Un seul canal par crise (23/11/2026) : l'équipe y est adressée par son indicatif.
            equipes.mapNotNull { it.canalCrise }.distinctBy { it.crise }.forEach { cc ->
                val nom = cc.nomPour(protocole == Protocole.MESHCORE) ?: return@forEach
                val present = modele.canalDeCriseSurLaRadio(cc, protocole) != null
                Text(
                    if (present) "✅ Crise en cours : sur la radio"
                    else "⚠️ Crise en cours : pas encore sur la radio — touchez « Préparer ma radio ».",
                    style = MaterialTheme.typography.bodySmall, color = if (present) EnLigne else Attente,
                    modifier = Modifier.padding(top = 4.dp),
                )
                // Un seul geste pour tout mettre (04/12/2026) : « Préparer ma radio », plus bas.
            }
            equipes.forEach { equipe ->
                val canal = modele.canalRadioDe(equipe, protocole)
                val indicatif = equipe.canalCrise?.indicatif
                Text(
                    when {
                        canal != null && indicatif != null && canal.nom.equals(equipe.canalCrise?.nomPour(protocole == Protocole.MESHCORE), ignoreCase = true) ->
                            "${equipe.nom} : par le canal de la crise, adressée « @$indicatif »"
                        canal != null -> "${equipe.nom} : canal « ${canal.nom} » présent sur la radio"
                        else -> "${equipe.nom} : aucun canal sur cette radio — sans réseau, ses messages n'y passeront pas"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = if (canal != null) EnLigne else Attente,
                    modifier = Modifier.padding(top = 4.dp),
                )
            }
            RattachementDuNoeud(modele, protocole)
            OutlinedButton(onClick = { modele.deconnecterLaRadio(protocole) }, modifier = Modifier.padding(top = 8.dp)) {
                Text("Déconnecter la radio ${protocole.libelle}")
            }
        }
        LiaisonRadio.Phase.CONNEXION -> Column(Modifier.padding(bottom = 8.dp)) {
            Text("Connexion à ${etat.nom ?: "la radio " + protocole.libelle}…", style = MaterialTheme.typography.bodyMedium, color = Attente)
            Text(
                if (etat.reseau) "La radio et le téléphone doivent être sur le même Wi-Fi."
                else "Si la radio affiche un code, saisissez-le quand le téléphone le demande.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            TextButton(onClick = { modele.deconnecterLaRadio(protocole) }) { Text("Annuler") }
        }
        // Radio injoignable : l'application retente seule ; on peut aussi l'oublier (02/12/2026 :
        // une adresse Wi-Fi fausse restait sans aucun moyen de la retirer).
        else -> etat.erreur?.let {
            Row(Modifier.fillMaxWidth().padding(bottom = 4.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Text("${protocole.libelle} : $it", style = MaterialTheme.typography.bodySmall, color = Refus, modifier = Modifier.weight(1f))
                TextButton(onClick = { modele.deconnecterLaRadio(protocole) }) { Text("Oublier") }
            }
        }
    }
}

/**
 * Rattacher le nœud relié à mon compte (22/12/2026), sans rien saisir : l'application lit son
 * identité sur la liaison et la fait vérifier par le serveur. Trois états : pas rattaché (le
 * bouton), déclaré avec preuve en attente (le code arrive par radio, rien n'est bloqué), prouvé.
 */
@Composable
private fun RattachementDuNoeud(modele: ModeleApplication, protocole: Protocole) {
    val rattachements by modele.rattachementsNoeud.collectAsStateWithLifecycle()
    // Relu quand la radio se décrit : l'identité n'est connue qu'après les premières trames.
    val avance by modele.avanceDe(protocole).collectAsStateWithLifecycle()
    val identite = remember(avance.version) { modele.identiteDuNoeud(protocole) } ?: return
    val r = rattachements.firstOrNull { it.protocole == protocole.name && it.identite.equals(identite, ignoreCase = true) }
    val enCours = modele.rattachementEnCours == protocole
    Column(Modifier.padding(top = 8.dp)) {
        when {
            r?.prouve == true -> Text(
                "✅ Ce nœud est rattaché à votre compte" + when (r.methode) {
                    "SIGNATURE" -> " (vérifié par sa signature)."
                    "CODE_RADIO" -> " (vérifié par un code reçu par radio)."
                    else -> "."
                }, style = MaterialTheme.typography.bodySmall, color = EnLigne)
            r != null -> {
                Text(
                    when {
                        r.codeRecu != null -> "Nœud déclaré à votre nom. Le code de vérification est arrivé par radio : il partira au serveur dès que le réseau reviendra."
                        r.expire(System.currentTimeMillis()) -> "Nœud déclaré à votre nom, mais la vérification n'a pas abouti à temps. Vous pouvez la relancer."
                        r.codeParRadio -> "Nœud déclaré à votre nom, preuve en attente : un code lui arrive par radio, l'application le renverra toute seule."
                        else -> "Nœud déclaré à votre nom, preuve en attente : aucune passerelle ne peut le joindre par radio pour l'instant."
                    }, style = MaterialTheme.typography.bodySmall, color = Attente)
                r.erreur?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Refus) }
                TextButton(onClick = { modele.rattacherLeNoeud(protocole) }, enabled = !enCours) {
                    Text(if (enCours) "Vérification…" else "Relancer la vérification")
                }
            }
            else -> {
                OutlinedButton(onClick = { modele.rattacherLeNoeud(protocole) }, enabled = !enCours) {
                    Text(if (enCours) "Vérification…" else "Rattacher ce nœud à mon compte")
                }
                Text("Prouve au serveur que cette radio est la vôtre. Rien à saisir : l'application lit son identité sur la liaison.",
                     style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** Préparer la radio pour l'urgence, ou la remettre comme avant (25/11/2026). */
@androidx.compose.runtime.Composable
private fun PreparerEtRestaurer(modele: fr.assistacrise.mobile.ModeleApplication, protocole: Protocole) {
    var sauvegarde by androidx.compose.runtime.remember(protocole) { androidx.compose.runtime.mutableStateOf<fr.assistacrise.mobile.domaine.SauvegardeRadio?>(null) }
    var garderEquipe by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(true) }
    var confirmer by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(protocole, modele.preparationEnCours) { sauvegarde = modele.derniereSauvegarde(protocole) }
    Column(Modifier.padding(top = 8.dp)) {
        Button(onClick = { modele.ouvrirPreparation(protocole) }, modifier = Modifier.fillMaxWidth()) {
            Text("Préparer ma radio")
        }
        Text("Alertes crises, crise en cours, mon équipe et ma commune, en un geste. Marche aussi sans réseau ; ce qui est remplacé est gardé et remis à la fin.",
             style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        val s = sauvegarde
        if (s != null) {
            val crisePassee = s.crise != null && modele.equipes.value.none { it.canalCrise?.crise == s.crise }
            if (crisePassee) Text("La crise est close : vous pouvez remettre la radio comme avant.", color = Attente,
                                  style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
            OutlinedButton(onClick = { confirmer = true }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp)) {
                Text("Remettre la radio comme avant")
            }
        }
        TextButton(onClick = { modele.ouvrirPreparation(protocole, dedie = true) }, modifier = Modifier.padding(top = 2.dp)) {
            Text("Préparer une radio de l'équipe (nœud dédié)")
        }
    }
    val s = sauvegarde
    if (confirmer && s != null) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmer = false },
        title = { Text("Remettre la radio comme avant ?") },
        text = {
            Column {
                Text("Sauvegarde du ${java.text.DateFormat.getDateTimeInstance().format(java.util.Date(s.date))}. Emplacements remis : " +
                     s.ecrits.filter { !(garderEquipe && s.roles[it.index] == "equipe") }.joinToString { "${it.index} (${it.nom})" } + ".")
                androidx.compose.foundation.layout.Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    androidx.compose.material3.Checkbox(checked = garderEquipe, onCheckedChange = { garderEquipe = it })
                    Text("Garder le canal de l'équipe (il sert hors crise)")
                }
                Text("Un emplacement modifié à la main depuis est laissé tel quel.", style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { confirmer = false; modele.restaurerRadio(protocole, garderEquipe) }) { Text("Remettre") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { confirmer = false }) { Text("Annuler") } },
    )
}

/** « Batterie 3,92 V (~75 %) » ou « Batterie 80 % » ; « sur secteur » à 101 % (convention Meshtastic). */
internal fun libelleBatterie(mv: Int?, pourcent: Int?): String? = when {
    pourcent != null && pourcent > 100 -> "Radio sur secteur"
    pourcent != null && pourcent > 0 -> "Batterie de la radio : $pourcent %"
    mv != null && mv > 0 -> {
        // Lithium-ion : 3,0 V vide, 4,2 V pleine (estimation linéaire, comme les applications MeshCore).
        val p = ((mv - 3000) * 100 / 1200).coerceIn(0, 100)
        "Batterie de la radio : ${"%.2f".format(mv / 1000.0)} V (≈ $p %)"
    }
    else -> null
}
