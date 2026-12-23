package fr.assistacrise.mobile.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.BuildConfig
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.Photographe
import fr.assistacrise.mobile.domaine.EtatEngagement
import fr.assistacrise.mobile.domaine.ReleveKm
import fr.assistacrise.mobile.domaine.Retour
import kotlinx.coroutines.launch
import java.io.File

/**
 * « Je pars », « je rentre » en tête de « Mes missions » (28/11/2026), comme le bloc du site :
 * deux gestes, l'heure du serveur, et le déplacement — facultatif — pour le relevé kilométrique.
 *
 * Elle ne s'affiche qu'à un moment précis (28/11/2026, demande de Sylvain) : une autorité m'a
 * demandé de me mobiliser, ou je tiens un poste qui commence dans moins de trois heures — et
 * bien sûr pendant un départ en cours. Elle se réduit à une ligne, et le reste d'une fois sur
 * l'autre.
 */
@Composable
fun CarteDepartRetour(modele: ModeleApplication) {
    val contexte = androidx.compose.ui.platform.LocalContext.current
    // Relue toutes les cinq minutes : la carte apparaît d'elle-même trois heures avant un poste.
    LaunchedEffect(Unit) { while (true) { modele.lireEngagement(); kotlinx.coroutines.delay(300_000) } }
    val etat = modele.engagement ?: return
    if (etat.vide) return
    var retourOuvert by rememberSaveable { mutableStateOf(false) }
    val preferences = remember { contexte.getSharedPreferences("depart-retour", android.content.Context.MODE_PRIVATE) }
    var reduite by remember { mutableStateOf(preferences.getBoolean("reduite", false)) }
    val e = etat.enCours

    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(Modifier.fillMaxWidth().clickable { reduite = !reduite; preferences.edit().putBoolean("reduite", reduite).apply() },
                verticalAlignment = Alignment.CenterVertically) {
                Text(when {
                    e != null -> "Parti sur ${e.nom}" + (instantDe(e.partiLe)?.let { " · depuis ${duree(it)}" } ?: "")
                    else -> "Départ : " + etat.moments.joinToString(" · ") { it.nom }
                }, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f), maxLines = if (reduite) 1 else 3,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                Text(if (reduite) "Afficher ▾" else "Réduire ▴", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
            }
            if (reduite) {
                // Réduite, elle garde le geste du retour : on ne le cherche pas en rentrant.
                if (e != null) Button(onClick = { modele.preparerRetour(); retourOuvert = true }, enabled = !modele.engagementEnvoi,
                    modifier = Modifier.fillMaxWidth()) { Text("Je rentre") }
            } else if (e != null) {
                e.equipe?.let { Text("Avec $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                Button(onClick = { modele.preparerRetour(); retourOuvert = true }, enabled = !modele.engagementEnvoi,
                    modifier = Modifier.fillMaxWidth()) { Text("Je rentre") }
            } else {
                FormulaireDepart(modele, etat)
            }
            modele.engagementErreur?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
            modele.engagementMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
    }
    if (retourOuvert && etat.enCours != null) FeuilleRetour(modele, etat) { retourOuvert = false }
}

@Composable
private fun FormulaireDepart(modele: ModeleApplication, etat: EtatEngagement) {
    // Seulement ce que le moment justifie : la crise de ma mobilisation, la manifestation de mon poste.
    val cibles = etat.moments.map { it.cible to it.nom }
    var cible by rememberSaveable(cibles) { mutableStateOf(cibles.firstOrNull()?.first ?: "") }
    val moment = etat.moments.firstOrNull { it.cible == cible }
    var equipe by rememberSaveable { mutableStateOf(etat.equipes.singleOrNull()?.id ?: "") }
    val hebergement = etat.crises.firstOrNull { "c:${it.id}" == cible }?.hebergement.orEmpty()
    var depart by rememberSaveable(cible) { mutableStateOf(if (hebergement.isNotBlank()) "HEBERGEMENT" else "DOMICILE") }
    var vehicule by rememberSaveable { mutableStateOf(etat.vehicules.singleOrNull()?.id ?: "") }
    var compteur by rememberSaveable { mutableStateOf("") }

    Text("Déclarez votre départ : c'est ce qui compte votre temps et vos kilomètres.", style = MaterialTheme.typography.bodyMedium)
    if (cibles.size > 1) Choix("Pour", cibles, cible) { cible = it }
    moment?.let { m ->
        Text(m.detail + (m.debut?.takeIf { m.raison == "poste" }?.let { d -> instantDe(d)?.let { " · à ${java.text.SimpleDateFormat("HH:mm", java.util.Locale.FRENCH).format(java.util.Date(it))}" } } ?: ""),
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (etat.equipes.size > 1 && cible.startsWith("c:")) {
        Choix("Avec", listOf("" to "— sans équipe —") + etat.equipes.map { it.id to it.nom }, equipe) { equipe = it }
    }
    Choix("Je pars", listOf("DOMICILE" to "de mon domicile",
        "HEBERGEMENT" to ("de mon hébergement sur site" + if (hebergement.isNotBlank()) " ($hebergement)" else "")), depart) { depart = it }
    if (etat.vehicules.isNotEmpty()) {
        Choix("Véhicule", listOf("" to "— sans mon véhicule —") + etat.vehicules.map { it.id to it.designation }, vehicule) { vehicule = it }
        if (vehicule.isNotBlank()) {
            Champ(compteur, { compteur = it.filter(Char::isDigit).take(9) }, "Compteur au départ (facultatif)",
                Modifier.fillMaxWidth(), clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
        }
    }
    Button(onClick = { modele.partir(cible, equipe.ifBlank { null }, depart, vehicule.ifBlank { null }, compteur) },
        enabled = cible.isNotBlank() && !modele.engagementEnvoi, modifier = Modifier.fillMaxWidth()) { Text("Je pars") }
}

/** La feuille du retour : tout est facultatif, sauf le geste. */
@Composable
private fun FeuilleRetour(modele: ModeleApplication, etat: EtatEngagement, fermer: () -> Unit) {
    val e = etat.enCours ?: return
    val contexte = LocalContext.current
    val portee = rememberCoroutineScope()
    var retourA by rememberSaveable { mutableStateOf(e.departDe) }
    var km by rememberSaveable { mutableStateOf("") }
    var compteur by rememberSaveable { mutableStateOf("") }
    var arrivee by rememberSaveable { mutableStateOf(e.arriveePropose) }
    var motif by rememberSaveable { mutableStateOf(e.motifPropose) }
    var allerRetour by rememberSaveable { mutableStateOf(true) }
    var peage by rememberSaveable { mutableStateOf("") }
    var stationnement by rememberSaveable { mutableStateOf("") }
    var photoPeage by remember { mutableStateOf<ByteArray?>(null) }
    var photoStationnement by remember { mutableStateOf<ByteArray?>(null) }
    // Pour quel ticket l'appareil photo est ouvert, et où il écrit.
    var pourQuoi by remember { mutableStateOf("") }
    var prise by rememberSaveable(stateSaver = GardeLaPrise) { mutableStateOf<File?>(null) }
    val appareil = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { reussie ->
        val fichier = prise
        prise = null
        if (reussie && fichier == null) modele.photoPerdue()
        if (reussie && fichier != null) portee.launch {
            // Réduite, sans position : c'est un justificatif, pas un constat.
            Photographe.preparer(fichier, null, "", BuildConfig.VERSION_NAME)?.first?.let {
                if (pourQuoi == "PEAGE") photoPeage = it else photoStationnement = it
            }
        } else fichier?.delete()
    }
    val parCompteurs = ReleveKm.kmCompteurs(e.compteurDepart, compteur)

    AlertDialog(
        onDismissRequest = { if (!modele.engagementEnvoi) fermer() },
        title = { Text("Je rentre") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Choix("Je rentre", listOf("DOMICILE" to "à mon domicile", "HEBERGEMENT" to "à mon hébergement sur site"), retourA) { retourA = it }
                Text("Mon déplacement (facultatif)", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 6.dp))
                if (e.compteurDepart.isNotBlank()) {
                    Champ(compteur, { compteur = it.filter(Char::isDigit).take(9) }, "Compteur à l'arrivée",
                        Modifier.fillMaxWidth(), clavier = KeyboardOptions(keyboardType = KeyboardType.Number),
                        aide = parCompteurs?.let { "Soit $it km (départ : ${e.compteurDepart})" } ?: "Au départ : ${e.compteurDepart}")
                }
                if (parCompteurs == null) {
                    Champ(km, { km = it.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(7) }, "Kilomètres aller-retour",
                        Modifier.fillMaxWidth(), clavier = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                        aide = modele.distanceEstimee?.let { "≈ $it km d'après le GPS du téléphone" })
                    modele.distanceEstimee?.let { d ->
                        if (km.isBlank()) TextButton(onClick = { km = d.toString() }) { Text("Reprendre ≈ $d km") }
                    }
                }
                Champ(arrivee, { arrivee = it.take(200) }, "Arrivée", Modifier.fillMaxWidth())
                Champ(motif, { motif = it.take(300) }, "Motif", Modifier.fillMaxWidth())
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = allerRetour, onCheckedChange = { allerRetour = it })
                    Text("Aller-retour")
                }
                for ((nature, libelle) in listOf("PEAGE" to "Péage (€)", "STATIONNEMENT" to "Stationnement (€)")) {
                    val valeur = if (nature == "PEAGE") peage else stationnement
                    val photo = if (nature == "PEAGE") photoPeage else photoStationnement
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Champ(valeur, { v -> val t = v.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(7)
                            if (nature == "PEAGE") peage = t else stationnement = t },
                            libelle, Modifier.weight(1f), clavier = KeyboardOptions(keyboardType = KeyboardType.Decimal))
                        if (photo != null) {
                            val vignette = remember(photo) { BitmapFactory.decodeByteArray(photo, 0, photo.size)?.asImageBitmap() }
                            Box { vignette?.let { Image(it, contentDescription = "Ticket photographié", modifier = Modifier.size(44.dp)) } }
                        }
                        OutlinedButton(onClick = {
                            val (fichier, adresse) = Photographe.nouvellePrise(contexte)
                            prise = fichier; pourQuoi = nature
                            appareil.launch(adresse)
                        }, enabled = valeur.isNotBlank()) { Text(if (photo == null) "Ticket" else "Refaire") }
                    }
                }
                Text("Tout se complète ensuite dans Mon relevé, sur le site.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                modele.engagementErreur?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
            }
        },
        confirmButton = {
            Button(enabled = !modele.engagementEnvoi, onClick = {
                val retour = Retour(kilometres = if (parCompteurs != null) "" else km, compteurArrivee = compteur,
                    // Les valeurs proposées sont celles que le serveur pose de lui-même : on n'envoie que
                    // ce que la personne a changé.
                    lieuArrivee = arrivee.takeIf { it != e.arriveePropose }.orEmpty(),
                    motif = motif.takeIf { it != e.motifPropose }.orEmpty(), allerRetour = allerRetour,
                    peage = peage, stationnement = stationnement)
                modele.rentrer(retourA, retour, photoPeage?.takeIf { peage.isNotBlank() },
                    photoStationnement?.takeIf { stationnement.isNotBlank() }, fermer)
            }) { Text("Je rentre") }
        },
        dismissButton = { TextButton(onClick = fermer, enabled = !modele.engagementEnvoi) { Text("Annuler") } },
    )
}

/** Une liste déroulante : le libellé au-dessus, la valeur choisie sur le bouton. */
@Composable
private fun Choix(libelle: String, options: List<Pair<String, String>>, valeur: String, surChoix: (String) -> Unit) {
    var ouvert by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
        Text(libelle, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Box {
            OutlinedButton(onClick = { ouvert = true }, modifier = Modifier.fillMaxWidth()) {
                Text(options.firstOrNull { it.first == valeur }?.second ?: options.firstOrNull()?.second.orEmpty())
            }
            DropdownMenu(expanded = ouvert, onDismissRequest = { ouvert = false }) {
                options.forEach { (code, nom) -> DropdownMenuItem(text = { Text(nom) }, onClick = { surChoix(code); ouvert = false }) }
            }
        }
    }
}
