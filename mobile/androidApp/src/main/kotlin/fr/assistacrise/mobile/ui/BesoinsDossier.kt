package fr.assistacrise.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.BesoinMoyens
import fr.assistacrise.mobile.domaine.Dossier
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.SaisieBesoin

/**
 * Ce qui manque au dossier, et « Il manque quelque chose » (01/01/2027) : tout membre de l'équipe
 * le déclare, même sans réseau. Le dossier sort de la tournée, la cellule de crise cherche.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BesoinsDuDossier(modele: ModeleApplication, d: Dossier, file: List<ActionEnAttente>) {
    var ouvert by rememberSaveable(d.id) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        d.besoins.forEach { b ->
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(b.enClair + if (b.urgent) " (urgent)" else "", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                Text(b.statutLibelle, style = MaterialTheme.typography.bodySmall, color = if (b.statut == "SERVI") MaterialTheme.colorScheme.onSurfaceVariant else Attente)
            }
        }
        file.filter { it.genre == ActionEnAttente.GENRE_BESOIN && it.cible == d.id }.forEach { a ->
            Text(
                a.libelle + if (a.etat == EtatAction.REFUSEE) ". Refusé : ${a.erreur ?: "voir la régulation"}" else ". En attente d'envoi",
                style = MaterialTheme.typography.bodySmall, color = if (a.etat == EtatAction.REFUSEE) Refus else Attente,
            )
        }
        if (!d.clos) OutlinedButton(onClick = { ouvert = true }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text("Il manque quelque chose") }
    }
    if (!ouvert) return

    var genre by rememberSaveable { mutableStateOf(BesoinMoyens.MATERIEL) }
    var libelle by rememberSaveable { mutableStateOf("") }
    var quantite by rememberSaveable { mutableStateOf("1") }
    var precision by rememberSaveable { mutableStateOf("") }
    var urgent by rememberSaveable { mutableStateOf(false) }
    val saisie = SaisieBesoin(genre, libelle.trim(), if (genre == BesoinMoyens.RENFORT) 1 else quantite.toIntOrNull() ?: 0, urgent, precision.trim())
    val fermer = { ouvert = false; libelle = ""; quantite = "1"; precision = ""; urgent = false }
    AlertDialog(
        onDismissRequest = { ouvert = false },
        title = { Text("Il manque quelque chose") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("Une vie est en danger ? Appelez le 18 ou le 112, sans attendre de matériel.", style = MaterialTheme.typography.bodyMedium, color = Refus)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                    FilterChip(genre == BesoinMoyens.MATERIEL, { genre = BesoinMoyens.MATERIEL }, { Text("Du matériel") })
                    FilterChip(genre == BesoinMoyens.RENFORT, { genre = BesoinMoyens.RENFORT }, { Text("Un renfort") })
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    BesoinMoyens.COURANTS.getValue(genre).forEach { c -> FilterChip(libelle == c, { libelle = c }, { Text(c) }) }
                }
                OutlinedTextField(libelle, { libelle = it.take(80) }, label = { Text("Quoi") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences))
                if (genre == BesoinMoyens.MATERIEL) OutlinedTextField(quantite, { quantite = it.filter(Char::isDigit).take(6) }, label = { Text("Combien") },
                    singleLine = true, modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                OutlinedTextField(precision, { precision = it.take(500) }, label = { Text("Précision (facultatif)") }, modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences))
                Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(urgent, { urgent = it }); Text("Urgent") }
                Text("Le dossier passe en attente de moyens. La cellule de crise cherche, puis confie la suite à une équipe.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
        confirmButton = { Button(onClick = { modele.declarerBesoin(d, saisie); fermer() }, enabled = saisie.valide) { Text("Déclarer le besoin") } },
        dismissButton = { TextButton(onClick = fermer) { Text("Annuler") } },
    )
}

/** L'intervention est finie : la collectivité est prévenue, et garde la clôture (comme sur /terrain). */
@Composable
fun BoutonTermine(modele: ModeleApplication, d: Dossier) {
    var demande by rememberSaveable(d.id) { mutableStateOf(false) }
    Button(onClick = { demande = true }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp).height(50.dp)) { Text("Terminé sur le terrain") }
    if (demande) AlertDialog(
        onDismissRequest = { demande = false },
        title = { Text("Dossier ${d.numero} : intervention terminée ?") },
        text = { Text("La collectivité est prévenue et clôture le dossier.") },
        confirmButton = { Button(onClick = { demande = false; modele.terminerDossier(d) }) { Text("Terminé") } },
        dismissButton = { TextButton(onClick = { demande = false }) { Text("Pas encore") } },
    )
}
