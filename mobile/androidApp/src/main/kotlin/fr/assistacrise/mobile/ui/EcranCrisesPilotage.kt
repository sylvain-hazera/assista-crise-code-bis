package fr.assistacrise.mobile.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.CrisesPilotage
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.donnees.PosteHorsLigne
import fr.assistacrise.mobile.domaine.EtatLien
import kotlinx.coroutines.launch

private fun heureCourte(ms: Long): String = java.text.SimpleDateFormat("HH:mm", java.util.Locale.FRANCE).format(java.util.Date(ms))
private fun km(d: Double?): String = d?.let { if (it < 10) "%.1f km".format(java.util.Locale.FRANCE, it) else "${it.toInt()} km" } ?: "distance inconnue"

/**
 * Crises à proximité (03/12/2026), APK pilotage : se renseigner, rejoindre, créer hors ligne,
 * puis rattacher au serveur quand la data revient (voir CrisesPilotage).
 */
@Composable
fun EcranCrisesPilotage(modele: ModeleApplication) {
    val crises = modele.crisesPilotage
    val lien by modele.lien.collectAsStateWithLifecycle()
    val enLigne = lien == EtatLien.INTERNET
    val crise by modele.posteHorsLigne.crise.collectAsStateWithLifecycle()
    val entendues by crises.entendues.collectAsStateWithLifecycle()
    val proches by crises.proches.collectAsStateWithLifecycle()
    val fil by crises.fil.collectAsStateWithLifecycle()
    val portee = rememberCoroutineScope()
    var info by rememberSaveable { mutableStateOf<String?>(null) }
    var nom by rememberSaveable { mutableStateOf("") }
    var type by rememberSaveable { mutableStateOf(CrisesPilotage.TYPES.first().second) }
    var ecrit by rememberSaveable { mutableStateOf("") }
    val position = modele.positionDuPoste()
    // Relu à chaque annonce entendue ou recherche (entendues, proches) : la liste en dépend.
    val liste = androidx.compose.runtime.remember(entendues, proches, position) { crises.liste(position) }

    LaunchedEffect(enLigne) {
        if (enLigne && position != null) info = crises.chercher(position)
    }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Row(Modifier.fillMaxWidth().padding(top = 8.dp)) {
                Text("Crises à proximité", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                TextButton(onClick = { modele.aller(Ecran.PILOTAGE) }) { Text("Fermer") }
            }
            Text(if (enLigne) "Crises ouvertes à moins de 50 km, et annonces entendues sur la radio (#ac-crises)."
                 else "Sans réseau : les crises annoncées sur la radio (#ac-crises), entendues sans emplacement.",
                 style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            info?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.tertiary) }
        }

        // La crise du poste, et son rattachement au retour du réseau.
        item {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Crise du poste : " + (crise?.nom ?: "aucune"), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                    crise?.code?.let { c -> Text("Code radio $c" + (crise?.canal?.let { " · canal $it" } ?: ""), style = MaterialTheme.typography.bodySmall) }
                    val c = crise
                    if (c != null && c.aRattacher) {
                        val locale = c.id.startsWith(PosteHorsLigne.PREFIXE_LOCALE)
                        Text(if (locale) "Créée sur la tablette : la main courante attend son rattachement au serveur."
                             else "Rejointe par la radio : rattachée d'office au retour du réseau.",
                             style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.tertiary)
                        if (locale && enLigne) {
                            Button(onClick = { portee.launch { info = crises.rattacher() ?: "Crise créée sur le serveur, main courante remise." } }) {
                                Text("Créer cette crise sur le serveur")
                            }
                            proches.filter { it.id != null }.take(5).forEach { p ->
                                OutlinedButton(onClick = { portee.launch { info = crises.rattacher(fusionnerAvec = p.id) ?: "Fusionnée avec « ${p.nom} »." } }) {
                                    Text("Fusionner avec « ${p.nom} » (${km(p.distanceKm)})")
                                }
                            }
                        }
                    }
                    if (c?.code != null) {
                        TextButton(onClick = { portee.launch { info = crises.annoncer() ?: "Annonce émise sur #ac-crises." } }) {
                            Text("Annoncer la crise sur la radio")
                        }
                    }
                }
            }
        }

        item { Text("Autour de vous", style = MaterialTheme.typography.titleMedium) }
        if (liste.isEmpty()) item {
            Text(if (enLigne) "Aucune crise ouverte à proximité." else "Aucune annonce entendue pour l'instant (une toutes les 30 minutes).",
                 style = MaterialTheme.typography.bodyMedium)
        }
        items(liste) { p ->
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text(p.nom + if (p.essai) " (essai)" else "", style = MaterialTheme.typography.titleSmall)
                    Text(listOfNotNull(p.type.ifBlank { null }, km(p.distanceKm), p.code,
                                       p.entendueMs?.let { "entendue à ${heureCourte(it)}" } ?: if (p.id != null) "serveur" else null)
                             .joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    val dejaLa = crise?.let { it.id == p.id || (p.code != null && it.code == p.code) } == true
                    if (dejaLa) Text("Crise du poste", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.tertiary)
                    else TextButton(onClick = { portee.launch { crises.rejoindre(p); info = "« ${p.nom} » est la crise du poste." } }) { Text("Rejoindre") }
                }
            }
        }

        // Créer une crise sans réseau.
        item {
            HorizontalDivider()
            Text("Créer une crise ici", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
            Text("Sans réseau : la tablette lui donne un code radio et un canal, l'annonce sur #ac-crises, et la main courante " +
                 "la suit. Au retour de la data, vous la créez sur le serveur ou la fondez dans une crise voisine.",
                 style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            OutlinedTextField(nom, { nom = it.take(40) }, label = { Text("Nom (pas de nom de personne)") }, modifier = Modifier.fillMaxWidth())
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                CrisesPilotage.TYPES.forEach { (_, libelle) -> FilterChip(selected = type == libelle, onClick = { type = libelle }, label = { Text(libelle) }) }
            }
            Button(enabled = nom.isNotBlank(), onClick = {
                val ici = position
                if (ici == null) info = "Position inconnue : autorisez la localisation, ou attendez le GPS."
                else portee.launch { info = crises.creerHorsLigne(nom, type, ici) ?: "Crise créée et annoncée sur la radio."; nom = "" }
            }) { Text("Créer et annoncer") }
        }

        // Le canal de la crise, sans emplacement.
        crise?.canal?.let { canal ->
            item {
                HorizontalDivider()
                Text("Canal $canal", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
                Text("Canal ouvert : pas de nom de personne ni d'adresse.", style = MaterialTheme.typography.bodySmall,
                     color = MaterialTheme.colorScheme.tertiary)
            }
            items(fil.takeLast(30)) { (ms, texte) -> Text("${heureCourte(ms)} · $texte", style = MaterialTheme.typography.bodyMedium) }
            item {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(ecrit, { ecrit = it.take(120) }, label = { Text("Message") }, modifier = Modifier.weight(1f))
                    Button(enabled = ecrit.isNotBlank(), onClick = {
                        val t = ecrit.trim()
                        portee.launch { if (crises.ecrireSurLeCanal(t)) ecrit = "" else info = "La radio MeshCore n'a pas émis (radio absente ?)." }
                    }) { Text("Émettre") }
                }
            }
        }
        item { Text("", Modifier.padding(bottom = 24.dp)) }
    }
}
