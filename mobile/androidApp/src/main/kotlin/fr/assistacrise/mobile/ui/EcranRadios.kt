package fr.assistacrise.mobile.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.MaterielRadio
import fr.assistacrise.mobile.domaine.PlanCanauxRadio

private val AMBRE = Color(0xFFB45309)

/**
 * Ma radio et mes canaux (17/12/2026), comme /terrain/radios : mes radios, les plans de canaux
 * de mes structures en lecture ; la fiche d'un matériel (ouverte aussi par son QR) avec
 * « signaler une panne » et, pour qui gère le parc, « je l'ai programmée ».
 */
@Composable
fun EcranRadios(modele: ModeleApplication) {
    val r = modele.radioOuverte
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { modele.fermerRadio() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Retour") }
            Text(r?.designation ?: "Ma radio et mes canaux", style = MaterialTheme.typography.titleLarge)
        }
        modele.message?.let {
            Text(it, Modifier.padding(horizontal = 16.dp, vertical = 4.dp), color = MaterialTheme.colorScheme.primary)
        }
        if (modele.horsLigne) {
            Text("Pas de réseau : rien n'a pu être chargé.", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error)
        }
        if (r != null) FicheRadio(modele, r) else ListeRadios(modele)
    }
}

@Composable
private fun ListeRadios(modele: ModeleApplication) {
    val d = modele.mesRadios
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text("Mes radios", style = MaterialTheme.typography.titleMedium) }
        if (d != null && d.radios.isEmpty()) {
            item { Text("Aucune radio ne vous est confiée, ni à vos équipes.", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        items(d?.radios.orEmpty(), key = { it.id }) { r ->
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                modifier = Modifier.fillMaxWidth().clickable { modele.ouvrirRadio(r.id) }) {
                Column(Modifier.padding(14.dp)) {
                    Text(r.designation + if (r.indicatif.isNotBlank()) " · ${r.indicatif}" else "", style = MaterialTheme.typography.titleMedium)
                    Text(listOf(r.genre, r.etatPlan()).filter { it.isNotBlank() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = if (r.aJour == false) AMBRE else MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        if (d != null && d.avertissementLicence.isNotBlank()) {
            item { Avertissement(d.avertissementLicence) }
        }
        item { Text("Plans de canaux", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp)) }
        if (d != null && d.plans.isEmpty()) {
            item { Text("Vos structures n'ont pas encore de plan de canaux.", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        items(d?.plans.orEmpty(), key = { "plan-" + it.id }) { p -> PlanCanaux(p, ouvert = d?.plans?.size == 1) }
    }
}

@Composable
private fun PlanCanaux(p: PlanCanauxRadio, ouvert: Boolean) {
    var deplie by rememberSaveable(p.id) { mutableStateOf(ouvert) }
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(Modifier.fillMaxWidth().clickable { deplie = !deplie }, verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(p.nom, style = MaterialTheme.typography.titleMedium)
                    Text("Version ${p.version} · ${p.structure}", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text(if (deplie) "▲" else "▼")
            }
            if (deplie) {
                if (p.description.isNotBlank()) Text(p.description, style = MaterialTheme.typography.bodySmall)
                p.canaux.forEach { c ->
                    HorizontalDivider()
                    Row(verticalAlignment = Alignment.Top) {
                        Text("${c.position}", Modifier.width(28.dp), fontWeight = FontWeight.Bold)
                        Column(Modifier.weight(1f)) {
                            Text(listOf(c.nom, c.quoi()).filter { it.isNotBlank() }.joinToString(" · "),
                                color = if (c.licence) AMBRE else MaterialTheme.colorScheme.onSurface)
                            Text(c.reglages(), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                p.mesh.meshtastic?.let {
                    Text("Meshtastic : ${it.region}, ${it.preset}" + (it.slot?.let { s -> ", emplacement $s" } ?: ""))
                }
                p.mesh.meshcore?.let { Text("MeshCore : ${it.frequence} MHz, ${it.bw} kHz, SF${it.sf}, CR${it.cr}") }
            }
        }
    }
}

@Composable
private fun FicheRadio(modele: ModeleApplication, r: MaterielRadio) {
    var panne by rememberSaveable(r.id) { mutableStateOf<String?>(null) }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Text(listOf(r.genre, r.indicatif, "${r.marque} ${r.modele}".trim()).filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.titleMedium)
            Text(listOf(r.structure, r.lot, if (r.numero.isNotBlank()) "n° ${r.numero}" else "").filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            Text("État : ${r.etatLibelle}", fontWeight = FontWeight.Bold,
                color = if (r.enService) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
            r.ou().takeIf { it.isNotBlank() }?.let { Text(it) }
        }
        if (r.etatPlan().isNotBlank()) {
            item {
                Text("Plan : ${r.etatPlan()}", color = if (r.aJour == false) AMBRE else MaterialTheme.colorScheme.onSurface)
                if (r.peutProgrammer && r.aJour == false) {
                    Button(onClick = { modele.radioProgrammee() }, modifier = Modifier.padding(top = 6.dp)) { Text("Je l'ai programmée") }
                }
            }
        }
        if (r.licence) {
            item { Avertissement("Contient des fréquences réservées : seuls les opérateurs autorisés (licence radioamateur, autorisation ANFR) peuvent émettre dessus.") }
        }
        if (r.enService) {
            item {
                val texte = panne
                if (texte == null) {
                    OutlinedButton(onClick = { panne = "" }) { Text("Signaler une panne") }
                } else {
                    OutlinedTextField(texte, { panne = it }, Modifier.fillMaxWidth(), label = { Text("Ce qui ne va pas") },
                        placeholder = { Text("ne s'allume plus, antenne cassée…") })
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                        Button(onClick = { modele.signalerPanneRadio(texte.trim()); panne = null }, enabled = texte.isNotBlank(),
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)) { Text("Signaler la panne") }
                        OutlinedButton(onClick = { panne = null }) { Text("Annuler") }
                    }
                }
            }
        }
        if (r.historique.isNotEmpty()) {
            item { Text("Historique", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp)) }
            items(r.historique) { h ->
                Text("${h.date.take(10)} · ${h.texte}", style = MaterialTheme.typography.bodySmall)
            }
        }
        item {
            OutlinedButton(onClick = { modele.ouvrirRadios() }, modifier = Modifier.padding(top = 8.dp)) { Text("Mes radios et mes canaux") }
        }
    }
}

@Composable
private fun Avertissement(texte: String) {
    Text(texte, style = MaterialTheme.typography.bodySmall, color = AMBRE)
}
