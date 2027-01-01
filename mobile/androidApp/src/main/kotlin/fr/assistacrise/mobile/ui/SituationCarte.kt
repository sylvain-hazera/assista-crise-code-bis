package fr.assistacrise.mobile.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.domaine.Destination
import fr.assistacrise.mobile.domaine.MoyenEngage
import fr.assistacrise.mobile.domaine.ObjetSitac
import fr.assistacrise.mobile.domaine.SituationSitac

/*
 * La SITAC de la collectivité sous la carte du terrain (01/01/2027) : ce que la cellule a
 * dessiné et les moyens engagés, en lecture seule. Chaque crise dit de quand date sa situation.
 */

private val VERT_MOYEN = Color(0xFF0F766E)

private fun couleurDe(code: String): Color =
    runCatching { Color(android.graphics.Color.parseColor(code)) }.getOrDefault(Color(0xFF111827))

fun LazyListScope.lignesDeSituation(situations: List<SituationSitac>, surObjet: (ObjetSitac) -> Unit, surMoyen: (MoyenEngage) -> Unit) {
    situations.filter { !it.vide }.forEach { s ->
        item(key = "sitac-${s.crise.id}") {
            Column(Modifier.fillMaxWidth().padding(start = 20.dp, end = 16.dp, top = 12.dp, bottom = 4.dp)) {
                Text("Situation : ${s.crise.nom}", style = MaterialTheme.typography.titleSmall)
                instantDe(s.etablieLe)?.let {
                    Text("Relevée ${ilYA(it)}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        items(s.objets, key = { "o-${s.crise.id}-${it.id}" }) { o ->
            Ligne(couleurDe(o.couleur), o.titre, o.note.lineSequence().firstOrNull().orEmpty()) { surObjet(o) }
        }
        items(s.moyens, key = { "e-${s.crise.id}-${it.id}" }) { e ->
            Ligne(VERT_MOYEN, e.nom, e.resume() + if (e.situe) "" else " · position inconnue") { surMoyen(e) }
        }
    }
}

@Composable
private fun Ligne(couleur: Color, titre: String, detail: String, surToucher: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = surToucher).padding(start = 20.dp, end = 16.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(14.dp).clip(CircleShape).background(couleur))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(titre, style = MaterialTheme.typography.bodyLarge)
            if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
        }
    }
    HorizontalDivider()
}

@Composable
fun FicheObjetSitac(o: ObjetSitac, surAller: (Destination) -> Unit, surFermer: () -> Unit) {
    val lieu = o.repere()
    AlertDialog(onDismissRequest = surFermer, title = { Text(o.titre) },
        text = {
            Column {
                if (o.note.isNotBlank()) Text(o.note, style = MaterialTheme.typography.bodyLarge)
                if (o.responsable.isNotBlank()) Text("Responsable : ${o.responsable}", style = MaterialTheme.typography.bodyMedium)
                if (o.canal.isNotBlank()) Text("Canal : ${o.canal}", style = MaterialTheme.typography.bodyMedium)
                Text(listOfNotNull(o.institution.ifBlank { null }, instantDe(o.modifieLe)?.let { ilYA(it) }).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
        confirmButton = { if (lieu != null) TextButton(onClick = { surAller(Destination(o.titre, lieu.first, lieu.second, "Situation")) }) { Text("Aller") } },
        dismissButton = { TextButton(onClick = surFermer) { Text("Fermer") } })
}

@Composable
fun FicheMoyenEngage(e: MoyenEngage, surAller: (Destination) -> Unit, surFermer: () -> Unit) {
    AlertDialog(onDismissRequest = surFermer, title = { Text(e.nom) },
        text = {
            Column {
                Text(e.resume(), style = MaterialTheme.typography.bodyLarge)
                if (e.mission.isNotBlank()) Text("Mission : ${e.mission}", style = MaterialTheme.typography.bodyMedium)
                if (e.institution.isNotBlank()) Text(e.institution, style = MaterialTheme.typography.bodyMedium)
                // D'où vient la position, et de quand : elle n'est jamais sûre à l'instant.
                Text(listOfNotNull(e.source.ifBlank { null }?.replaceFirstChar { it.uppercase() }, e.horodatage?.let(::instantDe)?.let { ilYA(it) }).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
        confirmButton = { if (e.situe) TextButton(onClick = { surAller(Destination(e.nom, e.latitude!!, e.longitude!!, "Équipe")) }) { Text("Aller") } },
        dismissButton = { TextButton(onClick = surFermer) { Text("Fermer") } })
}
