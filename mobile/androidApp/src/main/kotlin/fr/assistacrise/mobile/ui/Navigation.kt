package fr.assistacrise.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.Itineraire
import fr.assistacrise.mobile.domaine.OptionsSecours
import fr.assistacrise.mobile.domaine.Releve

/** La flèche d'une consigne Valhalla (types de manœuvre de l'API). */
private fun fleche(type: Int): String = when (type) {
    9, 23, 18, 20 -> "↗"; 10 -> "→"; 11 -> "↘"; 12 -> "↷"; 13 -> "↶"; 14 -> "↙"; 15 -> "←"
    16, 24, 19, 21 -> "↖"; 26 -> "⟳"; 27 -> "↗"; 4, 5, 6 -> "⚑"; 28, 29 -> "⛴"; else -> "↑"
}

/**
 * Le guidage par-dessus la carte (28/11/2026) : la consigne et sa distance, le temps et la
 * distance restants, ce que le trajet franchit, le mode véhicule de secours (chefs d'une équipe
 * engagée), le passage au guidage à vol d'oiseau, l'arrêt.
 */
@Composable
fun BandeauNavigation(modele: ModeleApplication, n: ModeleApplication.EtatNavigation, moi: Releve?, cap: Float?,
                      modifier: Modifier = Modifier, surVolDOiseau: () -> Unit) {
    val itineraire by modele.itineraire.collectAsStateWithLifecycle()
    var secoursOuvert by remember { mutableStateOf(false) }
    var aConfirmer by remember { mutableStateOf<OptionsSecours?>(null) }
    val res = n.resultat
    val p = n.progression
    Surface(shape = MaterialTheme.shapes.medium, shadowElevation = 4.dp, modifier = modifier.fillMaxWidth().padding(8.dp),
        color = if (res?.secours != null) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.surface) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            when {
                res == null && n.erreur == null -> Text("Calcul du trajet vers ${n.destination.nom}…", style = MaterialTheme.typography.titleMedium)
                res == null -> Text(n.erreur ?: "", color = MaterialTheme.colorScheme.error)
                else -> {
                    val consignes = res.trajet.manoeuvres
                    val index = p?.manoeuvre ?: (if (consignes.size > 1) 1 else 0)
                    val m = consignes.getOrNull(index)
                    if (p?.arrive == true) {
                        Text("Vous êtes arrivé : ${n.destination.nom}", style = MaterialTheme.typography.titleLarge)
                    } else if (m != null) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(fleche(m.type), fontSize = 40.sp, modifier = Modifier.width(56.dp))
                            Column {
                                Text(p?.let { Itineraire.distanceLisible(it.distanceManoeuvreM) } ?: "", style = MaterialTheme.typography.headlineSmall,
                                    fontWeight = FontWeight.Bold)
                                Text(m.instruction, style = MaterialTheme.typography.titleMedium)
                            }
                        }
                        consignes.getOrNull(index + 1)?.takeIf { !m.arrivee }?.let { suivante ->
                            Text("Puis : ${suivante.instruction}", style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    val resteS = p?.resteS ?: res.trajet.dureeS
                    val resteM = p?.resteM ?: (res.trajet.distanceKm * 1000)
                    Text("${n.destination.nom} : ${Itineraire.dureeLisible(resteS)} · ${Itineraire.distanceLisible(resteM)}",
                        style = MaterialTheme.typography.bodyMedium)
                    if (res.secours != null) Text("MODE VÉHICULE DE SECOURS — " + listOfNotNull(
                        if (res.secours.fermetures) "fermetures administratives franchies" else null,
                        if (res.secours.acces) "accès réservés" else null, if (res.secours.sensUniques) "contresens permis" else null).joinToString(", "),
                        style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.error, fontWeight = FontWeight.Bold)
                    if (res.deconseillesEvites) Text("Évite les signalements non vérifiés.", style = MaterialTheme.typography.bodySmall)
                    res.traverse.take(3).forEach { f ->
                        Text("⚠ Passe par : ${f.libelle}" + if (f.administrative) " (fermeture administrative)" else " (signalement non vérifié)",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                    }
                    if (n.calcul) Text("Recalcul du trajet…", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
                    n.erreur?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
                }
            }
            Text(itineraire.fermeturesLuesMs?.let { "Fermetures connues au ${java.text.SimpleDateFormat("dd/MM HH:mm", java.util.Locale.FRANCE).format(java.util.Date(it))}" }
                ?: "Fermetures pas encore lues (réseau)", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(Modifier.horizontalScroll(rememberScrollState())) {
                TextButton(onClick = modele::arreterNavigation) { Text("Arrêter") }
                TextButton(onClick = surVolDOiseau) { Text("Vol d'oiseau") }
                TextButton(enabled = !n.calcul, onClick = { modele.recalculer(moi, cap, res?.secours) }) { Text("Recalculer") }
                if (modele.crisesSecours().isNotEmpty()) {
                    if (res?.secours == null) TextButton(onClick = { secoursOuvert = true }) { Text("Mode secours") }
                    else TextButton(onClick = { modele.recalculer(moi, cap, null) }) { Text("Mode normal") }
                }
            }
            Text(itineraire.couverture?.attribution?.ifBlank { null } ?: "© les contributeurs OpenStreetMap", style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }

    if (secoursOuvert) {
        var fermetures by remember { mutableStateOf(true) }
        var acces by remember { mutableStateOf(true) }
        var sensUniques by remember { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { secoursOuvert = false }, title = { Text("Mode véhicule de secours") },
            text = {
                Column {
                    Text("Pour ${modele.crisesSecours().joinToString { it.nom }}. Les obstacles physiques signalés (route coupée, " +
                        "inondation) restent toujours évités. Le trajet est tracé dans la main courante.", style = MaterialTheme.typography.bodySmall)
                    LigneCase("Franchir les fermetures administratives (arrêtés)", fermetures) { fermetures = it }
                    LigneCase("Emprunter les accès réservés (bus, riverains, service)", acces) { acces = it }
                    LigneCase("Contresens permis (déconseillé)", sensUniques) { sensUniques = it }
                }
            },
            confirmButton = { Button(onClick = {
                val o = OptionsSecours(fermetures, acces, sensUniques)
                secoursOuvert = false
                if (sensUniques) aConfirmer = o else modele.recalculer(moi, cap, o)
            }) { Text("Calculer") } },
            dismissButton = { TextButton(onClick = { secoursOuvert = false }) { Text("Annuler") } })
    }
    // Contresens : confirmation renforcée à chaque calcul.
    aConfirmer?.let { o ->
        var compris by remember { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { aConfirmer = null }, title = { Text("Circuler à contresens ?") },
            text = {
                Column {
                    Text("Le trajet pourra prendre des sens uniques à contresens. Réservé à un véhicule de secours signalé (gyrophare, " +
                        "sirène) ou à un convoi encadré : les autres usagers ne vous attendent pas.", style = MaterialTheme.typography.bodyMedium)
                    LigneCase("Je conduis un véhicule de secours signalé, sous ma responsabilité", compris) { compris = it }
                }
            },
            confirmButton = { Button(enabled = compris, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                onClick = { modele.recalculer(moi, cap, o); aConfirmer = null }) { Text("Calculer avec contresens") } },
            dismissButton = { TextButton(onClick = { aConfirmer = null }) { Text("Annuler") } })
    }
}

@Composable
private fun LigneCase(libelle: String, valeur: Boolean, surChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = valeur, onCheckedChange = surChange)
        Text(libelle, style = MaterialTheme.typography.bodyMedium)
    }
}

/** Les cartes d'itinéraire, dans « Télécharger pour le hors-ligne ». */
@Composable
fun SectionItineraire(modele: ModeleApplication, moi: Releve?) {
    val e by modele.itineraire.collectAsStateWithLifecycle()
    Text("Cartes d'itinéraire (navigateur)", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 12.dp))
    Text("Pour calculer les trajets par la route sans réseau, en évitant les routes coupées : votre département, la zone de vos " +
        "crises et manifestations, plus 30 km.", style = MaterialTheme.typography.bodySmall)
    e.couverture?.let { c ->
        Text("Installées (version ${c.version}) : " + c.zones.joinToString(" ; ") { it.libelle } + " — " +
            fr.assistacrise.mobile.domaine.CartesEmbarquees.tailleLisible(c.taille), style = MaterialTheme.typography.bodySmall)
    }
    e.telechargement?.let { (recu, total) ->
        Text(if (total > 0) "Téléchargement : ${recu * 100 / total} % (${fr.assistacrise.mobile.domaine.CartesEmbarquees.tailleLisible(recu)} sur " +
            "${fr.assistacrise.mobile.domaine.CartesEmbarquees.tailleLisible(total)})" else "Préparation du téléchargement…",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
    }
    e.erreur?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
    Button(enabled = moi != null && e.telechargement == null, onClick = { moi?.let { modele.telechargerItineraire(it.latitude, it.longitude) } },
        modifier = Modifier.fillMaxWidth()) {
        Text(if (moi == null) "Position inconnue : activez la localisation" else if (e.pret) "Mettre à jour les cartes d'itinéraire"
            else "Télécharger les cartes d'itinéraire")
    }
}
