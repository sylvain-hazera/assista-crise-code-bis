package fr.assistacrise.mobile.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.Dossier
import fr.assistacrise.mobile.domaine.avecLaFile

/**
 * « Mes interventions » : les dossiers confiés à mes équipes, l'urgent d'abord. Tout le monde
 * les lit, hors réseau compris ; seuls le chef et le régulateur de l'équipe en changent le statut.
 */
@Composable
fun EcranInterventions(modele: ModeleApplication) {
    val recus by modele.dossiers.collectAsStateWithLifecycle()
    val file by modele.file.collectAsStateWithLifecycle()
    val dossiers = avecLaFile(recus, file)
    val premierEnAttente = dossiers.firstOrNull { it.attendDesMoyens }?.id
    val equipes by modele.equipes.collectAsStateWithLifecycle()
    val compte by modele.compte.collectAsStateWithLifecycle()
    // Annoncées par radio (📋, 26/11/2026), en attendant le vrai dossier par le réseau.
    val parRadio by modele.interventionsRadio.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxSize()) {
        EnTeteRetour("Mes interventions", modele) { modele.aller(Ecran.COMPTE) }
        // Sans réseau, avec une radio sur le canal de l'équipe : le central redit tout par radio.
        if (modele.horsLigne && modele.majRadioPossible()) {
            OutlinedButton(onClick = { modele.demanderMajParRadio() }, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp).fillMaxWidth()) {
                Text("Demander la mise à jour par radio")
            }
        }
        when {
            modele.chargement && dossiers.isEmpty() && parRadio.isEmpty() -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
            dossiers.isEmpty() && parRadio.isEmpty() -> Text(
                when {
                    modele.horsLigne -> "Pas de réseau : les dossiers n'ont pas encore été chargés sur ce téléphone."
                    equipes.isEmpty() -> "Vous n'êtes membre d'aucune équipe pour l'instant."
                    else -> "Aucun dossier n'est confié à vos équipes."
                },
                modifier = Modifier.padding(20.dp), color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            else -> LazyColumn(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
                if (modele.horsLigne) item {
                    Text("Pas de réseau : voici les dossiers tels qu'ils étaient à la dernière lecture.", style = MaterialTheme.typography.bodySmall, color = Attente, modifier = Modifier.padding(4.dp))
                }
                items(parRadio, key = { "radio:" + it.annonce.numero }) { i -> CarteInterventionRadio(i, modele::yAller) }
                items(dossiers, key = { it.id }) { d ->
                    val jeDirige = equipes.firstOrNull { it.id == d.equipe }?.estDirigeePar(compte?.id) == true
                    if (d.id == premierEnAttente) Column(Modifier.padding(start = 4.dp, top = 16.dp)) {
                        Text("En attente de moyens", style = MaterialTheme.typography.titleMedium)
                        Text("Hors de votre tournée. La cellule de crise cherche ce qui manque.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    CarteDossier(d, jeDirige, { modele.ouvrirDossier(d.id) }, { modele.yAller(d) }) { modele.definirStatutDossier(d, it) }
                }
                item { Spacer(Modifier.height(24.dp)) }
            }
        }
    }
}

@Composable
private fun CarteInterventionRadio(i: ModeleApplication.InterventionRadio, yAller: (fr.assistacrise.mobile.domaine.Destination) -> Unit) {
    val contexte = LocalContext.current
    val a = i.annonce
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant), modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Column(Modifier.padding(16.dp)) {
            Text("📋 Dossier ${a.numero}", style = MaterialTheme.typography.titleMedium)
            Text(listOf(a.nature, a.commune).filter { it.isNotBlank() }.joinToString(" · ").ifBlank { "Nature non précisée" },
                style = MaterialTheme.typography.bodyMedium)
            Text("Reçu par radio, à compléter : le détail arrivera avec le réseau.", style = MaterialTheme.typography.bodySmall, color = Attente)
            if (a.latitude != null && a.longitude != null) {
                Button(onClick = { yAller(fr.assistacrise.mobile.domaine.Destination("Dossier ${a.numero}", a.latitude!!, a.longitude!!, "Dossier")) },
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("Y aller") }
                TextButton(onClick = {
                    runCatching { contexte.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("geo:${a.latitude},${a.longitude}?q=${a.latitude},${a.longitude}"))) }
                }) { Text("Itinéraire") }
            }
        }
    }
}

@Composable
private fun CarteDossier(d: Dossier, jeDirige: Boolean, ouvrir: () -> Unit, yAller: () -> Unit, surStatut: (String) -> Unit) {
    val contexte = LocalContext.current
    Card(onClick = ouvrir, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(d.titre.ifBlank { "Dossier ${d.numero}" }, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                if (d.priorite == "URGENTE" && !d.clos) Text("Urgent", style = MaterialTheme.typography.labelMedium, color = Refus)
            }
            Text(
                listOfNotNull(d.statutLibelle, d.equipeNom, d.commune, d.criseNom).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            d.missionTitre?.let { Text("Mission : $it", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp)) }
            d.besoins.filter { it.statut == "DEMANDE" || it.statut == "RESERVE" }.forEach {
                Text("${it.enClair} : ${it.statutLibelle.lowercase()}", style = MaterialTheme.typography.bodySmall, color = Attente)
            }
            (d.description.ifBlank { d.descriptionOrigine ?: "" }).takeIf { it.isNotBlank() }?.let {
                Spacer(Modifier.height(8.dp))
                Text(it, style = MaterialTheme.typography.bodyMedium)
            }
            d.contactNom?.takeIf { it.isNotBlank() }?.let { nom ->
                Spacer(Modifier.height(8.dp))
                Text("Sur place : $nom", style = MaterialTheme.typography.bodyMedium)
            }
            if (d.latitude != null && d.longitude != null && !d.clos) {
                Button(onClick = yAller, modifier = Modifier.fillMaxWidth().padding(top = 10.dp)) { Text("Y aller") }
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                d.contactTelephone?.takeIf { it.isNotBlank() }?.let { numero ->
                    // Ouvre le composeur, n'appelle pas : c'est la personne qui décroche le geste.
                    TextButton(onClick = { runCatching { contexte.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$numero"))) } }) { Text("Appeler") }
                }
                if (d.latitude != null && d.longitude != null) {
                    // `geo:` laisse le téléphone choisir son application de cartes, quelle qu'elle soit.
                    TextButton(onClick = {
                        runCatching { contexte.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("geo:${d.latitude},${d.longitude}?q=${d.latitude},${d.longitude}"))) }
                    }) { Text("Itinéraire") }
                }
                Spacer(Modifier.weight(1f))
                if (jeDirige && !d.clos && !d.attendDesMoyens) {
                    val suivant = if (d.statut == "EN_COURS") "AFFECTE" else "EN_COURS"
                    OutlinedButton(onClick = { surStatut(suivant) }) { Text(if (suivant == "EN_COURS") "Nous y sommes" else "Pas encore commencé") }
                    Spacer(Modifier.width(4.dp))
                }
            }
        }
    }
}
