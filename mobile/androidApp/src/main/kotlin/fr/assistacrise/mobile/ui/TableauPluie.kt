package fr.assistacrise.mobile.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.PluieEpisode

private const val PREMIERES = 15

/** La pluie tombée et attendue par commune (01/01/2027), repliée au départ : un département entier
 * ne se télécharge que si la personne l'ouvre. */
@Composable
internal fun TableauPluie(modele: ModeleApplication) {
    var ouvert by remember { mutableStateOf(false) }
    var duree by remember { mutableStateOf("24") }
    var toutes by remember { mutableStateOf(false) }
    var choix by remember { mutableStateOf(false) }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        TextButton(onClick = { ouvert = !ouvert; if (ouvert) modele.lireEpisodePluie() }) {
            Text(if (ouvert) "Fermer le tableau de pluie" else "Pluie tombée et attendue par commune")
        }
        if (!ouvert) return@Column
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (d in listOf("24", "48")) FilterChip(selected = duree == d, onClick = { duree = d }, label = { Text("De −$d h à +$d h") })
        }
        modele.episodeErreur?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        val e = modele.episodePluie
        if (e == null) {
            if (modele.episodeErreur == null) Text("Lecture du tableau…", style = MaterialTheme.typography.bodySmall)
            return@Column
        }
        Box {
            TextButton(onClick = { choix = true }) {
                Text(e.departements.find { it.code == e.departement }?.let { "Département : ${it.nom} (${it.code})" } ?: "Choisir un département")
            }
            DropdownMenu(expanded = choix, onDismissRequest = { choix = false }) {
                e.departements.forEach { d ->
                    DropdownMenuItem(text = { Text("${d.nom} (${d.code})") }, onClick = { choix = false; toutes = false; modele.lireEpisodePluie(d.code) })
                }
            }
        }
        if (e.departement == null) return@Column
        e.manques(duree).forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        Ligne("Commune (mm)", "Tombée", "Attendue", "Total", FontWeight.SemiBold)
        val rangees = e.rangees(duree)
        (if (toutes) rangees else rangees.take(PREMIERES)).forEach { c ->
            val v = c.episodes[duree]
            Ligne(c.nom, PluieEpisode.texte(v?.tombe), PluieEpisode.texte(v?.attendu), PluieEpisode.texte(v?.total),
                if (c.code == e.maCommune) FontWeight.SemiBold else null)
        }
        if (rangees.size > PREMIERES) Text(
            if (toutes) "Réduire aux $PREMIERES premières" else "Afficher les ${rangees.size} communes",
            modifier = Modifier.clickable { toutes = !toutes }.padding(vertical = 12.dp),
            style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
        Text("Tombée : estimation du radar" + (e.debutPrevision?.let { ", jusqu'à ${jourHeureIso(it)}" } ?: "") +
            ". Attendue : prévision Météo-France" + (e.fins[duree]?.let { ", jusqu'à ${jourHeureIso(it)}" } ?: "") +
            ". L'endroit exact des plus fortes pluies reste incertain.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Ligne(commune: String, tombee: String, attendue: String, total: String, graisse: FontWeight?) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(commune, Modifier.weight(2f), style = MaterialTheme.typography.bodySmall, fontWeight = graisse)
        for (v in listOf(tombee, attendue, total))
            Text(v, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, fontWeight = graisse, textAlign = TextAlign.End)
    }
}
