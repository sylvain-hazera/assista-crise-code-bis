package fr.assistacrise.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication

private val LIBELLES = fr.assistacrise.mobile.domaine.PlanUrgence.LIBELLES

/**
 * Préparer ma radio (25/11/2026, simplifié le 04/12/2026) : une liste à cocher en clair —
 * alertes crises, crise en cours, mon équipe, ma commune. Les emplacements et noms techniques
 * sont repliés sous « Détails » ; ce qui est remplacé est sauvegardé et remis en fin de crise.
 */
@Composable
fun EcranPreparerRadio(modele: ModeleApplication) {
    val plan = modele.planUrgence
    val total = modele.totalEmplacements()
    // Le nom de ce qu'il y a dans chaque emplacement (25/11/2026, demande de Sylvain) : on choisit
    // un canal à remplacer, pas un numéro.
    val noms = modele.tableRadio().filter { it.actif }.associate { it.index to it.nom }
    fun libelle(i: Int) = "$i · " + (noms[i]?.ifBlank { null }?.let { "« $it »" } ?: "libre")
    var montrerQr by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (modele.preparationDedie) "Préparer un nœud de l'équipe" else "Préparer ma radio",
                 style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
            TextButton(onClick = { modele.aller(Ecran.COMPTE) }) { Text("Fermer") }
        }
        Text(
            if (modele.preparationDedie) "Nœud dédié : les canaux sont écrits sans sauvegarde, puis le nœud est enregistré auprès de l'équipe."
            else "Votre radio reçoit les canaux utiles en crise. Ce qu'ils remplacent est gardé sur ce téléphone et remis à la fin.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (plan == null) {
            Text(if (modele.preparationEnCours) "Lecture de l'équipe et de la radio…" else "Canaux indisponibles.")
            return@Column
        }
        if (modele.planHorsLigne) {
            Text(if (plan.version == "local") "Sans réseau : alertes crises et canaux de l'équipe connus du téléphone. Les canaux à clé privée viendront au retour du réseau."
                 else "Sans réseau : dernier plan reçu de l'équipe.",
                 style = MaterialTheme.typography.bodySmall, color = Attente)
        }
        var details by remember { mutableStateOf(false) }
        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                modele.propositions.forEach { p ->
                    val nom = p.entree.libelle ?: LIBELLES[p.entree.role] ?: p.entree.role
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(if (p.dejaPresent != null) "✅" else "➕", modifier = Modifier.padding(end = 10.dp))
                        Column(Modifier.weight(1f)) {
                            Text(nom, style = MaterialTheme.typography.titleSmall)
                            Text(
                                when {
                                    p.dejaPresent != null -> "Déjà sur la radio"
                                    p.remplace != null -> "Sera ajouté, à la place de « ${p.remplace?.nom} »" + if (modele.preparationDedie) "" else " (gardé)"
                                    else -> "Sera ajouté"
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = if (p.dejaPresent != null) EnLigne else MaterialTheme.colorScheme.onSurfaceVariant)
                            if (details) {
                                Text(p.entree.nom + (p.dejaPresent ?: p.emplacement)?.let { " · emplacement ${libelle(it)}" }.orEmpty(),
                                     style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                        if (details && p.dejaPresent == null) {
                            var ouvert by remember { mutableStateOf(false) }
                            TextButton(onClick = { ouvert = true }) { Text("Changer") }
                            DropdownMenu(expanded = ouvert, onDismissRequest = { ouvert = false }) {
                                val prisParAutres = modele.propositions.filter { it !== p }.mapNotNull { it.emplacement ?: it.dejaPresent }.toSet()
                                (1 until total).forEach { i ->
                                    DropdownMenuItem(
                                        text = { Text(libelle(i) + if (i in prisParAutres) " (déjà choisi)" else "") },
                                        enabled = i !in prisParAutres,
                                        onClick = { ouvert = false; modele.choisirEmplacement(p.entree.cleChoix, i) })
                                }
                            }
                        }
                    }
                }
                if (modele.propositions.none { it.entree.role == "crise" }) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("⚠️", modifier = Modifier.padding(end = 10.dp))
                        Column(Modifier.weight(1f)) {
                            Text("Crise en cours", style = MaterialTheme.typography.titleSmall)
                            Text("Aucune pour l'instant : elle s'ajoutera quand l'équipe sera engagée.",
                                 style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            }
        }
        // Canaux ouverts (03/12/2026) : clé tirée du nom, lisibles par qui connaît le nom.
        Text("Canaux ouverts : pas de nom de personne ni d'adresse sur l'air.",
             color = MaterialTheme.colorScheme.tertiary, style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = { details = !details }) { Text(if (details) "Masquer les détails" else "Détails (emplacements de la radio)") }
        if (modele.propositions.isEmpty()) Text("Aucun canal pour cette radio.", style = MaterialTheme.typography.bodySmall)
        modele.erreurPreparation()?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Button(enabled = !modele.preparationEnCours && modele.erreurPreparation() == null && modele.propositions.any { it.emplacement != null },
               onClick = modele::validerPreparation, modifier = Modifier.fillMaxWidth()) {
            Text(if (modele.preparationEnCours) "Écriture…" else if (modele.preparationDedie) "Écrire sur le nœud"
                 else if (modele.propositions.all { it.dejaPresent != null }) "Radio prête" else "Préparer ma radio")
        }
        modele.lienCanauxUrgence()?.let { lien ->
            OutlinedButton(onClick = { montrerQr = !montrerQr }, modifier = Modifier.fillMaxWidth()) {
                Text(if (montrerQr) "Masquer le QR code" else "QR code pour un boîtier sans notre application")
            }
            if (montrerQr) {
                Text("À scanner avec l'application Meshtastic officielle : elle ajoute ces canaux sans effacer les autres. Il contient la clé de l'équipe : ne le montrez qu'aux membres.",
                     style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                CodeQr(lien)
            }
        }
    }
}
