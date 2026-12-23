package fr.assistacrise.mobile.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Place
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.Column
import fr.assistacrise.mobile.R
import fr.assistacrise.mobile.domaine.EtatLien

/** Le logo, toujours sur un disque blanc : il est dessiné pour un fond clair. */
@Composable
fun Logo(taille: Dp, modifier: Modifier = Modifier) {
    Box(modifier.size(taille).clip(CircleShape).background(Color.White), contentAlignment = Alignment.Center) {
        Image(
            painter = painterResource(R.drawable.logo),
            contentDescription = stringResource(R.string.nom_application),
            modifier = Modifier.size(taille * 0.94f),
        )
    }
}

/** Un champ de saisie avec son erreur dessous — la seule façon d'afficher une erreur de champ. */
@Composable
fun Champ(
    valeur: String,
    surChangement: (String) -> Unit,
    libelle: String,
    modifier: Modifier = Modifier,
    erreur: String? = null,
    aide: String? = null,
    clavier: KeyboardOptions = KeyboardOptions.Default,
    transformation: VisualTransformation = VisualTransformation.None,
    actif: Boolean = true,
    fin: @Composable (() -> Unit)? = null,
) {
    OutlinedTextField(
        value = valeur,
        onValueChange = surChangement,
        label = { Text(libelle) },
        modifier = modifier,
        singleLine = true,
        enabled = actif,
        isError = erreur != null,
        supportingText = (erreur ?: aide)?.let { texte -> { Text(texte) } },
        keyboardOptions = clavier,
        visualTransformation = transformation,
        trailingIcon = fin,
    )
}

/**
 * L'état du lien, affiché en permanence (dossier § 4) : par où part ce que je déclare,
 * maintenant ? Une pastille et un mot — jamais la couleur seule.
 */
@Composable
fun PastilleLien(etat: EtatLien, modifier: Modifier = Modifier) {
    val (couleur, mot) = when (etat) {
        EtatLien.INTERNET -> EnLigne to "En ligne"
        EtatLien.MESH -> Attente to "Radio"
        EtatLien.AUCUN -> Refus to "Hors ligne"
    }
    Row(
        modifier
            .clip(RoundedCornerShape(50))
            .background(MaterialTheme.colorScheme.surfaceVariant)
            .padding(horizontal = 10.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(9.dp).clip(CircleShape).background(couleur))
        Spacer(Modifier.width(6.dp))
        Text(mot, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** La barre du bas. Un citoyen n'y voit que ce qui le concerne : l'aide et son compte. */
@Composable
fun BarreDuBas(ecran: fr.assistacrise.mobile.Ecran, intervenant: Boolean, nonVues: Int, aller: (fr.assistacrise.mobile.Ecran) -> Unit,
               messages: Int = 0, mentions: Int = 0) {
    val lieux = buildList {
        if (intervenant) {
            add(Triple(fr.assistacrise.mobile.Ecran.MISSIONS, "Missions", Icons.AutoMirrored.Filled.List))
            add(Triple(fr.assistacrise.mobile.Ecran.EQUIPES, "Équipes", Icons.Filled.Email))
            add(Triple(fr.assistacrise.mobile.Ecran.CARTE, "Carte", Icons.Filled.Place))
        }
        add(Triple(fr.assistacrise.mobile.Ecran.AIDE, "Aide", Icons.Filled.Info))
        add(Triple(fr.assistacrise.mobile.Ecran.COMPTE, "Compte", Icons.Filled.AccountCircle))
    }
    NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
        lieux.forEach { (lieu, nom, icone) ->
            NavigationBarItem(
                selected = ecran == lieu,
                onClick = { aller(lieu) },
                icon = {
                    // La pastille est sur « Compte » : c'est là que s'ouvrent les notifications.
                    if (lieu == fr.assistacrise.mobile.Ecran.COMPTE && nonVues > 0) {
                        BadgedBox(badge = { Badge { Text("$nonVues") } }) { Icon(icone, contentDescription = "$nonVues notification(s) non vue(s)") }
                    } else if (lieu == fr.assistacrise.mobile.Ecran.EQUIPES && messages > 0) {
                        // L'enveloppe (23/11/2026) : messages non lus, en rouge avec « @ » si l'on m'a mentionné.
                        BadgedBox(badge = { PastilleNonLus(messages, mentions) }) {
                            Icon(icone, contentDescription = "$messages message(s) non lu(s)" + if (mentions > 0) ", dont $mentions mention(s)" else "")
                        }
                    } else Icon(icone, contentDescription = null)
                },
                label = { Text(nom) },
            )
        }
    }
}

/**
 * La barre du bas de l'APK pilotage (01/12/2026), basse (02/12/2026) : la page de pilotage a déjà
 * ses propres onglets, chaque pixel de hauteur compte. Icône et petit libellé, sans la pastille
 * haute de Material.
 */
@Composable
fun BarrePilotage(ecran: fr.assistacrise.mobile.Ecran, nonVues: Int, aller: (fr.assistacrise.mobile.Ecran) -> Unit,
                  messages: Int = 0, mentions: Int = 0) {
    val lieux = listOf(
        Triple(fr.assistacrise.mobile.Ecran.PILOTAGE, "Pilotage", Icons.Filled.Home),
        Triple(fr.assistacrise.mobile.Ecran.EQUIPES, "Radio", Icons.Filled.Email),
        Triple(fr.assistacrise.mobile.Ecran.CARTE, "Carte", Icons.Filled.Place),
        Triple(fr.assistacrise.mobile.Ecran.MAIN_COURANTE, "Main courante", Icons.Filled.Edit),
        Triple(fr.assistacrise.mobile.Ecran.COMPTE, "Compte", Icons.Filled.AccountCircle),
    )
    androidx.compose.material3.Surface(color = MaterialTheme.colorScheme.surface, tonalElevation = 3.dp) {
        Row(
            Modifier.fillMaxWidth()
                .windowInsetsPadding(androidx.compose.foundation.layout.WindowInsets.navigationBars)
                .height(52.dp)
                .selectableGroup(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            lieux.forEach { (lieu, nom, icone) ->
                val choisi = ecran == lieu
                val couleur = if (choisi) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                Column(
                    Modifier.weight(1f).fillMaxHeight()
                        .selectable(selected = choisi, onClick = { aller(lieu) }, role = androidx.compose.ui.semantics.Role.Tab),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = androidx.compose.foundation.layout.Arrangement.Center,
                ) {
                    val icon: @Composable () -> Unit = {
                        Icon(icone, contentDescription = null, tint = couleur, modifier = Modifier.size(22.dp))
                    }
                    when {
                        lieu == fr.assistacrise.mobile.Ecran.COMPTE && nonVues > 0 ->
                            BadgedBox(badge = { Badge { Text("$nonVues") } }, modifier = Modifier.semantics { contentDescription = "$nonVues notification(s) non vue(s)" }) { icon() }
                        lieu == fr.assistacrise.mobile.Ecran.EQUIPES && messages > 0 ->
                            BadgedBox(badge = { PastilleNonLus(messages, mentions) }, modifier = Modifier.semantics { contentDescription = "$messages message(s) non lu(s)" }) { icon() }
                        else -> icon()
                    }
                    Text(nom, maxLines = 1, color = couleur, style = MaterialTheme.typography.labelSmall,
                        fontWeight = if (choisi) androidx.compose.ui.text.font.FontWeight.Bold else null,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                }
            }
        }
    }
}

/** L'APK pilotage ouverte avec un compte qui n'est pas de la cellule de crise. */
@Composable
fun PilotageRefuse(modele: fr.assistacrise.mobile.ModeleApplication) {
    Column(Modifier.padding(24.dp), verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(12.dp)) {
        Text("Réservée à la cellule de crise", style = MaterialTheme.typography.titleLarge)
        Text("Cette application est celle du poste de pilotage : elle s'ouvre avec un compte de mairie, de secours ou de " +
            "régulation. Pour le terrain, installez l'application des intervenants.", style = MaterialTheme.typography.bodyMedium)
        androidx.compose.material3.Button(onClick = modele::deconnecter) { Text("Changer de compte") }
    }
}

/** Une pastille de non-lus : bleue, rouge avec « @ » quand on m'a mentionné (23/11/2026). */
@Composable
fun PastilleNonLus(messages: Int, mentions: Int) {
    if (messages <= 0 && mentions <= 0) return
    Badge(
        containerColor = if (mentions > 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
        contentColor = if (mentions > 0) MaterialTheme.colorScheme.onError else MaterialTheme.colorScheme.onPrimary,
    ) { Text(if (mentions > 0) "@ $messages" else "$messages") }
}

/** « il y a 12 min », à partir d'un instant en millisecondes. */
fun ilYA(instant: Long, maintenant: Long = System.currentTimeMillis()): String {
    val minutes = ((maintenant - instant) / 60_000).coerceAtLeast(0)
    return when {
        minutes < 1 -> "à l'instant"
        minutes < 60 -> "il y a $minutes min"
        minutes < 24 * 60 -> "il y a ${minutes / 60} h"
        else -> "il y a ${minutes / (24 * 60)} j"
    }
}

/** Instant d'une date ISO du serveur, ou `null` si elle est illisible. */
fun instantDe(iso: String?): Long? =
    iso?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }

/** « 12 min », « 2 h » : une durée écoulée depuis un instant, pour une phrase en « depuis ». */
fun duree(instant: Long, maintenant: Long = System.currentTimeMillis()): String {
    val minutes = ((maintenant - instant) / 60_000).coerceAtLeast(0)
    return when {
        minutes < 1 -> "moins d'une minute"
        minutes < 60 -> "$minutes min"
        else -> "${minutes / 60} h ${minutes % 60} min"
    }
}

/**
 * APK pilotage en ligne (02/12/2026) : la barre du bas est celle de la page /pilotage. Un écran
 * natif ouvert depuis elle (radio, main courante, compte) y revient par cette ligne, ou par « retour ».
 */
@Composable
fun BarreRetourPilotage(retour: () -> Unit) {
    androidx.compose.material3.Surface(tonalElevation = 2.dp) {
        Row(
            Modifier.fillMaxWidth().height(40.dp)
                .clickable(onClick = retour)
                .padding(horizontal = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(androidx.compose.material.icons.Icons.AutoMirrored.Filled.ArrowBack, contentDescription = null)
            Spacer(Modifier.width(8.dp))
            Text("Pilotage", style = MaterialTheme.typography.titleSmall)
        }
    }
}

/**
 * Le fichier que l'appareil photo doit remplir, gardé quand l'écran est recréé pendant la prise
 * (téléphone tourné, activité reconstruite) : sans cela la photo revenait sans fichier où la lire.
 */
val GardeLaPrise: androidx.compose.runtime.saveable.Saver<java.io.File?, String> = androidx.compose.runtime.saveable.Saver(
    save = { it?.path ?: "" },
    restore = { it.takeIf { chemin -> chemin.isNotEmpty() }?.let { chemin -> java.io.File(chemin) } },
)

/** Les prises déjà faites d'un écran à plusieurs photos : elles survivent aussi à la recréation. */
val GardeLesPrises: androidx.compose.runtime.saveable.Saver<androidx.compose.runtime.snapshots.SnapshotStateList<java.io.File>, Any> =
    androidx.compose.runtime.saveable.listSaver(
        save = { liste -> liste.map { it.path } },
        restore = { chemins -> androidx.compose.runtime.mutableStateListOf<java.io.File>().apply { addAll(chemins.map { java.io.File(it) }.filter { it.exists() }) } },
    )
