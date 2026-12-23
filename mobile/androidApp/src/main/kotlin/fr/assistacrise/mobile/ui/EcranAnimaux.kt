package fr.assistacrise.mobile.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.Photographe
import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.LivraisonAffichee
import fr.assistacrise.mobile.domaine.LivraisonAnimaux
import fr.assistacrise.mobile.domaine.SignalementAnimaux
import fr.assistacrise.mobile.domaine.StatutLivraison
import fr.assistacrise.mobile.domaine.StatutTransfert
import fr.assistacrise.mobile.domaine.TransfertAffiche
import fr.assistacrise.mobile.domaine.TransfertAnimaux
import fr.assistacrise.mobile.domaine.TypeSignalementAnimaux
import java.io.File
import java.util.UUID

/*
 * Animaux d'élevage, côté intervenant (12/12/2026). Deux parties :
 * - « Signaler » : un troupeau dans un champ, des animaux en liberté, morts ou blessés —
 *   espèce, nombre, position, photo, commentaire. Part par la file ; sans réseau de données,
 *   l'étiquette ⚑ANI part aussi par la radio de l'équipe, avec le même code unique.
 * - « Mes transferts » : les voyages de mon équipe, et leurs étapes chargé → en route →
 *   arrivé, têtes comptées au départ et à l'arrivée, avec « remis par » et « reçu par ».
 *   Dessous, « Mes livraisons » (12/12/2026 soir) : les rotations de noria (eau, gazole,
 *   fourrage, groupe) vers les élevages maintenus sur place, en route puis livrée.
 */

/** L'icône « pets » de Material, dessinée ici : le jeu d'icônes complet n'est pas embarqué. */
val IconeAnimaux: ImageVector by lazy {
    ImageVector.Builder(name = "Pets", defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .addPath(
            pathData = addPathNodes(
                "M2,9.5a2.5,2.5 0 1,0 5,0a2.5,2.5 0 1,0 -5,0z" +
                    "M6.5,5.5a2.5,2.5 0 1,0 5,0a2.5,2.5 0 1,0 -5,0z" +
                    "M12.5,5.5a2.5,2.5 0 1,0 5,0a2.5,2.5 0 1,0 -5,0z" +
                    "M17,9.5a2.5,2.5 0 1,0 5,0a2.5,2.5 0 1,0 -5,0z" +
                    "M17.34,14.86c-0.87,-1.02 -1.6,-1.89 -2.48,-2.91c-0.46,-0.54 -1.05,-1.08 -1.75,-1.32c-0.11,-0.04 -0.22,-0.07 -0.33,-0.09" +
                    "c-0.25,-0.04 -0.52,-0.04 -0.78,-0.04s-0.53,0 -0.79,0.05c-0.11,0.02 -0.22,0.05 -0.33,0.09c-0.7,0.24 -1.28,0.78 -1.75,1.32" +
                    "c-0.87,1.02 -1.6,1.89 -2.48,2.91c-1.31,1.31 -2.92,2.76 -2.62,4.79c0.29,1.02 1.02,2.03 2.33,2.32c0.73,0.15 3.06,-0.44 5.54,-0.44" +
                    "h0.18c2.48,0 4.81,0.58 5.54,0.44c1.31,-0.29 2.04,-1.31 2.33,-2.32c0.31,-2.04 -1.3,-3.49 -2.61,-4.8z"
            ),
            fill = SolidColor(Color.Black),
        )
        .build()
}

private enum class Partie(val libelle: String) { SIGNALER("Signaler"), TRANSFERTS("Mes transferts et livraisons") }

@Composable
fun EcranAnimaux(modele: ModeleApplication) {
    var partie by rememberSaveable { mutableStateOf(Partie.SIGNALER) }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Chevaux, troupeaux et basse-cour", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
            TextButton(onClick = { modele.aller(Ecran.MISSIONS) }) { Text("Retour") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 8.dp)) {
            Partie.entries.forEach { p -> FilterChip(selected = partie == p, onClick = { partie = p }, label = { Text(p.libelle) }) }
        }
        when (partie) {
            Partie.SIGNALER -> Signaler(modele)
            Partie.TRANSFERTS -> MesTransferts(modele)
        }
    }
}

// ── Signaler ─────────────────────────────────────────────────────────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Signaler(modele: ModeleApplication) {
    val contexte = LocalContext.current
    val reference by modele.referenceAnimaux.collectAsStateWithLifecycle()
    val crises by modele.crises.collectAsStateWithLifecycle()
    val file by modele.file.collectAsStateWithLifecycle()
    val (position, autorise, demanderPosition) = positionDuMoment()
    val ouvertes = crises.filter { it.ouverte }

    // Un identifiant par signalement : renouvelé après chaque envoi, le formulaire repart à zéro.
    var identifiant by remember { mutableStateOf(UUID.randomUUID().toString()) }
    var crise by remember { mutableStateOf(ouvertes.singleOrNull()?.id) }
    var type by remember(identifiant) { mutableStateOf<TypeSignalementAnimaux?>(null) }
    var espece by remember(identifiant) { mutableStateOf<String?>(null) }
    var nombre by remember(identifiant) { mutableStateOf("1") }
    var commentaire by remember(identifiant) { mutableStateOf("") }
    var photo by remember(identifiant) { mutableStateOf<File?>(null) }
    var prise by rememberSaveable(stateSaver = GardeLaPrise) { mutableStateOf<File?>(null) }
    val appareil = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { reussie ->
        val fichier = prise
        prise = null
        if (reussie && fichier == null) modele.photoPerdue()
        if (reussie && fichier != null) photo = fichier else fichier?.delete()
    }
    val tetes = nombre.toIntOrNull()?.takeIf { it > 0 }
    val pret = type != null && espece != null && tetes != null && position != null && !modele.photoEnCours
    val signalementsEnFile = file.filter { it.genre == ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX }
    val accuses = signalementsEnFile.count { it.accuseRadio }
    val parRadio = signalementsEnFile.count { it.parRadio && !it.accuseRadio }
    val enAttente = signalementsEnFile.size - accuses - parRadio

    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (enAttente > 0) {
            Text("$enAttente signalement(s) en attente d'envoi sur ce téléphone.", style = MaterialTheme.typography.labelLarge, color = Attente)
        }
        if (parRadio > 0) {
            Text("$parRadio signalement(s) parti(s) par radio, en attente de l'accusé du serveur.",
                 style = MaterialTheme.typography.labelLarge, color = Attente)
        }
        if (accuses > 0) {
            Text("$accuses signalement(s) reçu(s) par le serveur (radio) ; la photo partira avec le réseau.",
                 style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (ouvertes.size > 1) {
            Text("Crise", style = MaterialTheme.typography.titleMedium)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                ouvertes.forEach { c ->
                    FilterChip(selected = crise == c.id, onClick = { crise = if (crise == c.id) null else c.id },
                               label = { Text(c.nom.ifBlank { "Crise" }) })
                }
            }
        }
        Text("Ce que vous voyez", style = MaterialTheme.typography.titleMedium)
        TypeSignalementAnimaux.entries.forEach { t ->
            val libelle = reference.typesSignalement.firstOrNull { it.code == t.name }?.libelle ?: t.libelle
            if (type == t) Button(onClick = { type = t }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text(libelle) }
            else OutlinedButton(onClick = { type = t }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text(libelle) }
        }
        Text("Espèce", style = MaterialTheme.typography.titleMedium)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            reference.especes.forEach { e ->
                FilterChip(selected = espece == e.code, onClick = { espece = e.code }, label = { Text(e.libelle) })
            }
        }
        OutlinedTextField(value = nombre, onValueChange = { nombre = it.filter { c -> c.isDigit() }.take(5) },
                          label = { Text("Nombre d'animaux (environ)") }, singleLine = true,
                          keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
        // La position : celle du téléphone, au moment de l'envoi.
        if (!autorise) {
            Text("La position du téléphone est nécessaire pour situer les animaux.", style = MaterialTheme.typography.bodyMedium)
            Button(onClick = demanderPosition, modifier = Modifier.fillMaxWidth()) { Text("Autoriser la localisation") }
        } else {
            Text(position?.let { "Position : %.5f, %.5f".format(java.util.Locale.ROOT, it.latitude, it.longitude) +
                                   (if (it.precisionM > 0) " (à ${it.precisionM.toInt()} m près)" else "") }
                     ?: "Localisation en cours…",
                 style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        OutlinedTextField(value = commentaire, onValueChange = { commentaire = it.take(500) },
                          label = { Text("Commentaire (lieu exact, état des animaux, accès)") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedButton(onClick = {
                val (fichier, adresse) = Photographe.nouvellePrise(contexte)
                prise = fichier
                runCatching { appareil.launch(adresse) }.onFailure { prise = null; fichier.delete() }
            }, modifier = Modifier.weight(1f).height(50.dp)) { Text(if (photo == null) "Prendre une photo" else "Reprendre la photo") }
            if (photo != null) TextButton(onClick = { photo?.delete(); photo = null }) { Text("Retirer") }
        }
        if (photo != null) Text("Photo prise.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

        Button(
            enabled = pret,
            onClick = {
                val ici = position ?: return@Button
                val t = type ?: return@Button
                val s = SignalementAnimaux(
                    id = identifiant, type = t.name, espece = espece ?: return@Button, nombre = tetes ?: return@Button,
                    latitude = ici.latitude, longitude = ici.longitude, commentaire = commentaire.trim(), crise = crise,
                )
                val especeLibelle = reference.especes.firstOrNull { it.code == s.espece }?.libelle ?: s.espece
                modele.signalerAnimaux(s, "Animaux : ${t.libelle.lowercase()} ($especeLibelle)", photo) {
                    identifiant = UUID.randomUUID().toString()
                }
            },
            modifier = Modifier.fillMaxWidth().height(56.dp),
        ) {
            if (modele.photoEnCours) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
            else Text("Envoyer le signalement")
        }

        // Un seul flux (12/12/2026) : par les données, sinon par la radio de l'équipe avec le même
        // code ; le serveur dédoublonne. La personne signale, l'application choisit.
        Text("Sans réseau, le signalement part par la radio de votre équipe (sans la photo) et repart " +
             "par les données dès que possible : la cellule ne le reçoit qu'une fois.",
             style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(12.dp))
    }
}

// ── Mes transferts ───────────────────────────────────────────────────────────────────────

/** L'étape à saisir : têtes et nom pour le chargement et l'arrivée. */
private data class Saisie(val transfert: TransfertAnimaux, val statut: StatutTransfert)

@Composable
private fun MesTransferts(modele: ModeleApplication) {
    val affiches by modele.transfertsAnimaux.collectAsStateWithLifecycle()
    val equipes by modele.equipes.collectAsStateWithLifecycle()
    val miennes = equipes.map { it.id }.toSet()
    var tous by rememberSaveable { mutableStateOf(false) }
    val livraisons by modele.livraisonsAnimaux.collectAsStateWithLifecycle()
    var saisie by remember { mutableStateOf<Saisie?>(null) }
    var livraisonASaisir by remember { mutableStateOf<LivraisonAnimaux?>(null) }
    val deMonEquipe = affiches.filter { it.transfert.equipe != null && it.transfert.equipe in miennes }
    // Personne dans mes équipes (ou équipes inconnues) : tout ce que le serveur me montre.
    val montres = if (tous || deMonEquipe.isEmpty()) affiches else deMonEquipe
    val livraisonsDeMonEquipe = livraisons.filter { it.livraison.equipe != null && it.livraison.equipe in miennes }
    val livraisonsMontrees = if (tous || livraisonsDeMonEquipe.isEmpty()) livraisons else livraisonsDeMonEquipe
    val filtrable = (deMonEquipe.isNotEmpty() && deMonEquipe.size < affiches.size) ||
        (livraisonsDeMonEquipe.isNotEmpty() && livraisonsDeMonEquipe.size < livraisons.size)

    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (filtrable) {
                FilterChip(selected = !tous, onClick = { tous = false }, label = { Text("Mon équipe") })
                FilterChip(selected = tous, onClick = { tous = true }, label = { Text("Tous") })
            }
            Spacer(Modifier.weight(1f))
            TextButton(onClick = modele::rafraichirTransferts, enabled = !modele.transfertsEnCours) { Text("Actualiser") }
        }
        if (modele.transfertsHorsLigne) {
            Text("Sans réseau : la liste est celle gardée sur ce téléphone.", style = MaterialTheme.typography.labelLarge,
                 color = MaterialTheme.colorScheme.tertiary)
        }
        if (modele.transfertsEnCours && affiches.isEmpty() && livraisons.isEmpty()) CircularProgressIndicator()
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item(key = "titre-transferts") { Text("Mes transferts", style = MaterialTheme.typography.titleMedium) }
            if (!modele.transfertsEnCours && montres.isEmpty()) item(key = "aucun-transfert") {
                Text("Aucun transfert en cours pour votre équipe.", style = MaterialTheme.typography.bodyMedium)
            }
            items(montres, key = { it.transfert.id }) { a ->
                CarteTransfert(a, surEtape = { statut ->
                    if (statut == StatutTransfert.EN_ROUTE) modele.avancerTransfert(a.transfert, statut, null, "")
                    else saisie = Saisie(a.transfert, statut)
                })
            }
            item(key = "titre-livraisons") {
                Text("Mes livraisons", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
            }
            if (!modele.transfertsEnCours && livraisonsMontrees.isEmpty()) item(key = "aucune-livraison") {
                Text("Aucune livraison en cours pour votre équipe.", style = MaterialTheme.typography.bodyMedium)
            }
            items(livraisonsMontrees, key = { "livraison-" + it.livraison.id }) { l ->
                CarteLivraison(l, surEtape = { statut ->
                    if (statut == StatutLivraison.EN_ROUTE) modele.avancerLivraison(l.livraison, statut, null, "")
                    else livraisonASaisir = l.livraison
                })
            }
        }
    }
    livraisonASaisir?.let { l ->
        DialogueLivraison(l, surAnnuler = { livraisonASaisir = null }) { quantite, personne ->
            modele.avancerLivraison(l, StatutLivraison.LIVREE, quantite, personne)
            livraisonASaisir = null
        }
    }
    saisie?.let { s ->
        DialogueEtape(s, surAnnuler = { saisie = null }) { tetes, personne ->
            modele.avancerTransfert(s.transfert, s.statut, tetes, personne)
            saisie = null
        }
    }
}

@Composable
private fun CarteTransfert(a: TransfertAffiche, surEtape: (StatutTransfert) -> Unit) {
    val contexte = LocalContext.current
    val t = a.transfert
    val lot = t.lotResume
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(listOfNotNull(lot?.especeLibelle?.ifBlank { null }, lot?.nom?.ifBlank { null }).joinToString(" — ").ifBlank { "Lot d'animaux" },
                 style = MaterialTheme.typography.titleMedium)
            lot?.lieuDit?.ifBlank { null }?.let { Text("Lieu : $it", style = MaterialTheme.typography.bodyMedium) }
            Text(buildString {
                append("${t.tetesPrevues} tête(s) prévue(s)")
                t.tetesChargees?.let { append(" · $it chargée(s)") }
                t.tetesArrivees?.let { append(" · $it arrivée(s)") }
            }, style = MaterialTheme.typography.bodyMedium)
            Text((if (t.sens == "RETOUR") "Retour depuis : " else "Vers : ") + t.destination, style = MaterialTheme.typography.bodyMedium)
            t.equipeNom?.ifBlank { null }?.let { Text("Équipe : $it", style = MaterialTheme.typography.bodySmall) }
            lot?.detenteurNom?.ifBlank { null }?.let { Text("Détenteur : $it", style = MaterialTheme.typography.bodyMedium) }
            lot?.detenteurTelephone?.ifBlank { null }?.let { tel ->
                TextButton(onClick = {
                    runCatching { contexte.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + tel.filter { it.isDigit() || it == '+' }))) }
                }) { Text("Appeler le détenteur : $tel") }
            }
            t.identifiants?.ifBlank { null }?.let { Text("Animaux : $it", style = MaterialTheme.typography.bodySmall) }
            t.remisPar?.ifBlank { null }?.let { Text("Remis par : $it", style = MaterialTheme.typography.bodySmall) }
            t.recuPar?.ifBlank { null }?.let { Text("Reçu par : $it", style = MaterialTheme.typography.bodySmall) }
            val statut = t.statutConnu
            Text("État : " + (statut?.libelle ?: t.statutLibelle.ifBlank { t.statut }) + if (a.nonConfirme) " (en attente d'envoi)" else "",
                 style = MaterialTheme.typography.labelLarge, color = if (a.nonConfirme) Attente else MaterialTheme.colorScheme.onSurface)
            // L'écart entre le chargement et l'arrivée se voit, et se dit.
            val ecart = t.ecart ?: 0
            if (statut == StatutTransfert.ARRIVE && ecart != 0) {
                Text(if (ecart > 0) "Écart : $ecart tête(s) manquante(s) à l'arrivée. Prévenez la cellule de crise."
                     else "Écart : ${-ecart} tête(s) de plus qu'au chargement.",
                     style = MaterialTheme.typography.bodyMedium, color = Refus)
            }
            statut?.suivante?.let { suivante ->
                Button(onClick = { surEtape(suivante) }, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                    Text(when (suivante) {
                        StatutTransfert.CHARGE -> "Chargé"
                        StatutTransfert.EN_ROUTE -> "En route"
                        else -> "Arrivé"
                    })
                }
            }
        }
    }
}

@Composable
private fun DialogueEtape(s: Saisie, surAnnuler: () -> Unit, valider: (Int?, String) -> Unit) {
    val arrivee = s.statut == StatutTransfert.ARRIVE
    val attendues = if (arrivee) s.transfert.tetesChargees ?: s.transfert.tetesPrevues else s.transfert.tetesPrevues
    var tetes by remember { mutableStateOf(attendues.toString()) }
    var personne by remember { mutableStateOf("") }
    val nombre = tetes.toIntOrNull()
    AlertDialog(
        onDismissRequest = surAnnuler,
        title = { Text(if (arrivee) "Arrivée" else "Chargement") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = tetes, onValueChange = { tetes = it.filter { c -> c.isDigit() }.take(5) },
                                  label = { Text(if (arrivee) "Têtes arrivées" else "Têtes chargées") }, singleLine = true,
                                  keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
                if (nombre != null && nombre != attendues) {
                    Text(if (arrivee) "Écart avec le chargement : ${attendues - nombre} tête(s)."
                         else "Différent du prévu (${attendues} tête(s)).",
                         style = MaterialTheme.typography.bodySmall, color = Refus)
                }
                OutlinedTextField(value = personne, onValueChange = { personne = it.take(120) },
                                  label = { Text(if (arrivee) "Reçu par (nom)" else "Remis par (nom)") }, singleLine = true,
                                  modifier = Modifier.fillMaxWidth())
            }
        },
        confirmButton = { Button(onClick = { valider(nombre, personne) }, enabled = nombre != null) { Text("Valider") } },
        dismissButton = { TextButton(onClick = surAnnuler) { Text("Annuler") } },
    )
}

// ── Mes livraisons (norias) ──────────────────────────────────────────────────────────────

@Composable
private fun CarteLivraison(a: LivraisonAffichee, surEtape: (StatutLivraison) -> Unit) {
    val contexte = LocalContext.current
    val l = a.livraison
    val lot = l.lotResume
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(listOfNotNull(l.natureLibelle.ifBlank { l.natureConnue?.libelle ?: l.nature }, l.quantiteLisible()).joinToString(" — "),
                 style = MaterialTheme.typography.titleMedium)
            if (lot?.eauPotableRequise == true && l.natureConnue == fr.assistacrise.mobile.domaine.NatureLivraison.EAU) {
                Text("Eau potable exigée : citerne alimentaire.", style = MaterialTheme.typography.bodyMedium, color = Refus)
            }
            Text("Élevage : " + listOfNotNull(lot?.especeLibelle?.ifBlank { null }, lot?.nombreTetes?.takeIf { it > 0 }?.let { "$it têtes" },
                                                lot?.nom?.ifBlank { null }).joinToString(", ").ifBlank { "non précisé" },
                 style = MaterialTheme.typography.bodyMedium)
            lot?.lieuDit?.ifBlank { null }?.let { Text("Lieu : $it", style = MaterialTheme.typography.bodyMedium) }
            l.provenance?.ifBlank { null }?.let { Text("Remplissage : $it", style = MaterialTheme.typography.bodyMedium) }
            l.prevuePour?.ifBlank { null }?.let { Text("Prévue pour : ${it.take(16).replace('T', ' ')}", style = MaterialTheme.typography.bodySmall) }
            l.equipeNom?.ifBlank { null }?.let { Text("Équipe : $it", style = MaterialTheme.typography.bodySmall) }
            lot?.detenteurNom?.ifBlank { null }?.let { Text("Détenteur : $it", style = MaterialTheme.typography.bodyMedium) }
            lot?.detenteurTelephone?.ifBlank { null }?.let { tel ->
                TextButton(onClick = {
                    runCatching { contexte.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + tel.filter { it.isDigit() || it == '+' }))) }
                }) { Text("Appeler le détenteur : $tel") }
            }
            l.commentaire?.ifBlank { null }?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            l.recuPar?.ifBlank { null }?.let { Text("Reçu par : $it", style = MaterialTheme.typography.bodySmall) }
            val statut = l.statutConnu
            Text("État : " + (statut?.libelle ?: l.statutLibelle.ifBlank { l.statut }) + if (a.nonConfirme) " (en attente d'envoi)" else "",
                 style = MaterialTheme.typography.labelLarge, color = if (a.nonConfirme) Attente else MaterialTheme.colorScheme.onSurface)
            if (statut == StatutLivraison.LIVREE) {
                l.quantiteLisible(l.quantiteLivree)?.let { Text("Livré : $it", style = MaterialTheme.typography.bodyMedium) }
            }
            statut?.suivante?.let { suivante ->
                Button(onClick = { surEtape(suivante) }, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                    Text(if (suivante == StatutLivraison.EN_ROUTE) "En route" else "Livrée")
                }
            }
        }
    }
}

@Composable
private fun DialogueLivraison(l: LivraisonAnimaux, surAnnuler: () -> Unit, valider: (Double?, String) -> Unit) {
    val unite = l.natureConnue?.unite.orEmpty()
    var quantite by remember { mutableStateOf(l.quantite?.let { if (it % 1.0 == 0.0) it.toLong().toString() else it.toString() } ?: "") }
    var personne by remember { mutableStateOf("") }
    val nombre = quantite.replace(',', '.').toDoubleOrNull()
    AlertDialog(
        onDismissRequest = surAnnuler,
        title = { Text("Livraison faite") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = quantite, onValueChange = { quantite = it.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(9) },
                                  label = { Text(if (unite.isEmpty()) "Quantité livrée" else "Quantité livrée ($unite)") }, singleLine = true,
                                  keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())
                if (nombre != null && l.quantite != null && nombre != l.quantite) {
                    Text("Différent du prévu (${l.quantiteLisible()}).", style = MaterialTheme.typography.bodySmall, color = Attente)
                }
                OutlinedTextField(value = personne, onValueChange = { personne = it.take(120) },
                                  label = { Text("Reçu par (nom)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            }
        },
        // Quantité vide : le serveur retient la quantité prévue.
        confirmButton = { Button(onClick = { valider(nombre, personne) }, enabled = quantite.isBlank() || nombre != null) { Text("Valider") } },
        dismissButton = { TextButton(onClick = surAnnuler) { Text("Annuler") } },
    )
}
