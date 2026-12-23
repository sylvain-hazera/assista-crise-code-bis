package fr.assistacrise.mobile.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp
import fr.assistacrise.mobile.BuildConfig
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.Photographe
import fr.assistacrise.mobile.domaine.PointControle
import fr.assistacrise.mobile.domaine.ReponsePoint
import fr.assistacrise.mobile.domaine.VehiculeParc
import fr.assistacrise.mobile.domaine.ZONES_VEHICULE
import fr.assistacrise.mobile.domaine.dateFr
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import kotlinx.coroutines.launch
import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private val QUAND = DateTimeFormatter.ofPattern("d MMM 'à' HH'h'mm", Locale.FRANCE)
private fun quand(iso: String) =
    runCatching { OffsetDateTime.parse(iso).atZoneSameInstant(ZoneId.systemDefault()).format(QUAND) }.getOrDefault(iso)

/**
 * Les véhicules de mes associations (16/12/2026), comme /terrain/vehicules : l'état de chacun,
 * le contrôle avant départ signé point par point (ouvert aussi par l'étiquette QR de la cabine),
 * et signaler une anomalie. Le suivi (entretien, réparations) se fait sur le site.
 */
@Composable
fun EcranVehicules(modele: ModeleApplication) {
    val v = modele.vehiculeOuvert
    val f = modele.formulaireControle
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { modele.fermerVehicule() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Retour") }
            Text(v?.indicatif ?: modele.localOuvert?.nom ?: "Véhicules", style = MaterialTheme.typography.titleLarge)
        }
        modele.message?.let {
            Text(it, Modifier.padding(horizontal = 16.dp, vertical = 4.dp), color = MaterialTheme.colorScheme.primary)
        }
        if (modele.horsLigne) {
            Text("Pas de réseau : les véhicules n'ont pas pu être chargés.", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error)
        }
        when {
            v == null && modele.localOuvert != null -> LocalOuvert(modele, modele.localOuvert!!)
            v == null -> ListeVehicules(modele)
            f != null -> Controle(modele, v)
            modele.rearmementVehicule != null -> Rearmer(modele)
            modele.hygieneVehicule != null -> HygieneVehicule(modele)
            modele.bouteillesVehicule != null -> BouteillesVehicule(modele)
            else -> FicheVehicule(modele, v)
        }
    }
}

@Composable
private fun ListeVehicules(modele: ModeleApplication) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (modele.vehicules.isEmpty() && !modele.chargement) {
            item { Text("Aucun véhicule dans vos associations.", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        items(modele.vehicules, key = { it.id }) { v ->
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                modifier = Modifier.fillMaxWidth().clickable { modele.ouvrirVehicule(v.id) }) {
                Column(Modifier.padding(14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(v.indicatif, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                        Etat(v)
                    }
                    Text(listOfNotNull(v.modele.ifBlank { null }, v.site).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text((v.dernierControle?.let { "Contrôlé le ${quand(it.date)}" } ?: "Jamais contrôlé") +
                        (if (v.anomalies.total > 0) " · ${v.anomalies.total} anomalie(s)" else ""),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
private fun Etat(v: VehiculeParc) {
    Text(v.etat.libelle, style = MaterialTheme.typography.labelMedium,
        color = if (v.etat.code == "DISPONIBLE") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
}

@Composable
private fun Rearmer(modele: ModeleApplication) {
    val r = modele.rearmementVehicule ?: return
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Text("Ce qui manque à bord, pris dans ${r.depuis ?: "le local du véhicule"} :", style = MaterialTheme.typography.bodyMedium) }
        if (r.lignes.isEmpty()) item { Text("La dotation est complète.", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        items(r.lignes, key = { it.point }) { l ->
            Text("${l.designation} : il manque ${l.manque} ${l.unite}" + (l.disponible?.let { " · $it au local" } ?: ""))
        }
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (r.lignes.isNotEmpty() && r.depuis != null) {
                    Button(onClick = { modele.rearmerVehicule() }, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) { Text("Réarmer") }
                }
                if (r.lignes.isNotEmpty() && r.depuis == null) {
                    Text("Ce véhicule n'a pas de local : le bureau le précise sur sa fiche.", color = MaterialTheme.colorScheme.error)
                }
                OutlinedButton(onClick = { modele.fermerRearmement() }, modifier = Modifier.fillMaxWidth()) { Text("Retour") }
            }
        }
    }
}

@Composable
private fun FicheVehicule(modele: ModeleApplication, v: VehiculeParc) {
    var anomalie by rememberSaveable { mutableStateOf(false) }
    var carnet by rememberSaveable { mutableStateOf(false) }
    var libelle by rememberSaveable { mutableStateOf("") }
    var bloquante by rememberSaveable { mutableStateOf(false) }
    var zone by rememberSaveable { mutableStateOf("") }
    var photo by remember { mutableStateOf<ByteArray?>(null) }
    var motif by rememberSaveable { mutableStateOf("") }
    var kmDepart by rememberSaveable { mutableStateOf("") }
    var kmArrivee by rememberSaveable { mutableStateOf("") }
    var litres by rememberSaveable { mutableStateOf("") }
    var montant by rememberSaveable { mutableStateOf("") }
    val contexte = LocalContext.current
    val portee = rememberCoroutineScope()
    var prise by rememberSaveable(stateSaver = GardeLaPrise) { mutableStateOf<File?>(null) }
    val appareil = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { reussie ->
        val fichier = prise
        prise = null
        if (reussie && fichier == null) modele.photoPerdue()
        if (reussie && fichier != null) portee.launch {
            Photographe.preparer(fichier, null, "", BuildConfig.VERSION_NAME)?.first?.let { photo = it }
        } else fichier?.delete()
    }
    Column(Modifier.padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Etat(v)
            Text("  " + listOf(v.modele, v.immatriculation).filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (anomalie) {
            Text("Où ?", style = MaterialTheme.typography.titleSmall)
            ZONES_VEHICULE.chunked(2).forEach { paire ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    paire.forEach { (code, nom) ->
                        if (zone == code) Button(onClick = { zone = "" }, Modifier.weight(1f)) { Text(nom) }
                        else OutlinedButton(onClick = { zone = code }, Modifier.weight(1f)) { Text(nom) }
                    }
                }
            }
            OutlinedTextField(libelle, { libelle = it.take(300) }, label = { Text("Ce qui ne va pas") },
                modifier = Modifier.fillMaxWidth(), minLines = 3)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                photo?.let { octets ->
                    val vignette = remember(octets) { BitmapFactory.decodeByteArray(octets, 0, octets.size)?.asImageBitmap() }
                    vignette?.let { Image(it, contentDescription = "Photo du défaut", modifier = Modifier.size(56.dp)) }
                }
                OutlinedButton(onClick = {
                    val (fichier, adresse) = Photographe.nouvellePrise(contexte)
                    prise = fichier
                    appareil.launch(adresse)
                }) { Text(if (photo == null) "Prendre une photo" else "Refaire la photo") }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(bloquante, { bloquante = it })
                Text("Le véhicule ne doit pas partir")
            }
            Button(onClick = {
                modele.signalerAnomalieVehicule(libelle, bloquante, zone, photo)
                anomalie = false; libelle = ""; bloquante = false; zone = ""; photo = null
            }, enabled = libelle.isNotBlank(), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Signaler") }
            OutlinedButton(onClick = { anomalie = false }, modifier = Modifier.fillMaxWidth()) { Text("Annuler") }
        } else if (carnet) {
            Champ(motif, { motif = it.take(160) }, "Motif (DPS, transport, plein…)", Modifier.fillMaxWidth())
            Champ(kmDepart, { kmDepart = it.filter(Char::isDigit).take(7) }, "Compteur au départ", Modifier.fillMaxWidth(),
                clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
            Champ(kmArrivee, { kmArrivee = it.filter(Char::isDigit).take(7) }, "Compteur à l'arrivée", Modifier.fillMaxWidth(),
                clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
            Champ(litres, { litres = it.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(7) }, "Plein : litres",
                Modifier.fillMaxWidth(), clavier = KeyboardOptions(keyboardType = KeyboardType.Decimal))
            Champ(montant, { montant = it.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(8) }, "Montant du plein (€)",
                Modifier.fillMaxWidth(), clavier = KeyboardOptions(keyboardType = KeyboardType.Decimal))
            Button(onClick = {
                modele.noterAuCarnet(motif, kmDepart.toIntOrNull(), kmArrivee.toIntOrNull(), litres.replace(',', '.'), montant.replace(',', '.'))
                carnet = false; motif = ""; kmDepart = ""; kmArrivee = ""; litres = ""; montant = ""
            }, enabled = motif.isNotBlank() || kmArrivee.isNotBlank() || litres.isNotBlank(),
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Noter au carnet") }
            OutlinedButton(onClick = { carnet = false }, modifier = Modifier.fillMaxWidth()) { Text("Annuler") }
        } else {
            Button(onClick = { modele.commencerControle() }, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                Text("Contrôle avant départ")
            }
            OutlinedButton(onClick = { anomalie = true }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Signaler une anomalie")
            }
            OutlinedButton(onClick = { modele.ouvrirRearmement() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Réarmer après la sortie")
            }
            OutlinedButton(onClick = { carnet = true }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Carnet de bord : trajet ou plein")
            }
            OutlinedButton(onClick = { modele.ouvrirHygiene() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Désinfection faite")
            }
            OutlinedButton(onClick = { modele.ouvrirBouteilles() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Pression des bouteilles")
            }
            v.dernierControle?.let {
                Text("Dernier contrôle le ${quand(it.date)} par ${it.signeNom} : ${if (it.conforme) "conforme" else "anomalies"}.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            v.alertes.forEach { Text(it.texte, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun Controle(modele: ModeleApplication, v: VehiculeParc) {
    val f = modele.formulaireControle ?: return
    val reponses = modele.reponsesControle
    var signe by rememberSaveable { mutableStateOf(f.signeNom) }
    var km by rememberSaveable { mutableStateOf("") }
    var remarque by rememberSaveable { mutableStateOf("") }
    val contexte = LocalContext.current
    val portee = rememberCoroutineScope()
    var pourPoint by rememberSaveable { mutableStateOf<String?>(null) }
    var prise by rememberSaveable(stateSaver = GardeLaPrise) { mutableStateOf<File?>(null) }
    val appareil = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { reussie ->
        val fichier = prise
        val point = pourPoint
        prise = null
        if (reussie && fichier == null) modele.photoPerdue()
        if (reussie && fichier != null && point != null) portee.launch {
            Photographe.preparer(fichier, null, "", BuildConfig.VERSION_NAME)?.first?.let { octets ->
                reponses[point]?.let { modele.repondre(point, it.copy(photo = octets)) }
            }
        } else fichier?.delete()
    }
    val vus = reponses.values.count { it.vu }
    val aUnPointKm = f.points.any { it.type == "KILOMETRAGE" }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (f.points.isEmpty()) {
            item { Text("Ce modèle de véhicule n'a pas encore de liste de vérification. Le bureau la crée sur le site.") }
            return@LazyColumn
        }
        item {
            Text((if (modele.sectionControle.isNotBlank()) "${modele.sectionControle} seul · " else "") +
                "Liste v${f.version} · $vus / ${f.points.size} point(s) vérifié(s)",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (modele.sectionControle.isBlank()) item {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("COURANT" to "Courant", "DEPART" to "Départ renfort", "RETOUR" to "Retour renfort").forEach { (code, libelle) ->
                    if (modele.momentControle == code) {
                        Button(onClick = { }, Modifier.weight(1f).heightIn(min = 44.dp)) { Text(libelle) }
                    } else {
                        OutlinedButton(onClick = { modele.momentControle = code }, Modifier.weight(1f).heightIn(min = 44.dp)) { Text(libelle) }
                    }
                }
            }
        }
        items(f.points, key = { it.id }) { p ->
            val r = reponses[p.id] ?: ReponsePoint()
            val precedent = f.points.getOrNull(f.points.indexOf(p) - 1)
            if (p.section.isNotBlank() && p.section != precedent?.section) {
                Text(p.section, style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 6.dp))
            }
            PointCarte(p, r, { modele.repondre(p.id, it) }) {
                val (fichier, adresse) = Photographe.nouvellePrise(contexte)
                prise = fichier; pourPoint = p.id
                appareil.launch(adresse)
            }
        }
        item {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (!aUnPointKm) {
                    Champ(km, { km = it.filter(Char::isDigit).take(7) }, "Kilométrage (facultatif)", Modifier.fillMaxWidth(),
                        clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
                }
                Champ(remarque, { remarque = it.take(500) }, "Remarque", Modifier.fillMaxWidth())
                Champ(signe, { signe = it.take(150) }, "Signature : votre nom", Modifier.fillMaxWidth())
                Button(onClick = { modele.signerControle(signe, km.toIntOrNull(), remarque) },
                    enabled = !modele.envoiControle && vus == f.points.size && signe.isNotBlank(),
                    modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) { Text("Signer et valider le contrôle") }
                if (vus < f.points.size) {
                    Text("Vérifiez chaque point avant de signer.", style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun PointCarte(p: PointControle, r: ReponsePoint, changer: (ReponsePoint) -> Unit, photographier: () -> Unit) {
    val ko = r.vu && r.resultat != "OK"
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(p.libelle + if (p.bloquant) "  · bloquant" else "", style = MaterialTheme.typography.titleSmall,
                color = if (ko) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
            if (p.type == "QUANTITE") {
                Text("Attendu : ${p.quantiteAttendue ?: "?"}" + (p.aBord?.let { " · le stock dit ${it.toInt()} à bord" } ?: ""),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (p.perime > 0) {
                Text("${p.perime} périmé(s) à bord : à remplacer (Réarmer).", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error)
            } else if (p.peremption != null) {
                Text("Première péremption à bord : ${dateFr(p.peremption)}", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (p.type == "PEREMPTION") {
                // Saisie JJ/MM/AAAA, envoyée AAAA-MM-JJ : un champ simple, lisible au soleil.
                var saisie by rememberSaveable(p.id) { mutableStateOf(dateFr(r.peremption.ifBlank { null })) }
                Champ(saisie, { t ->
                    // Les chiffres seuls (le pavé numérique n'a pas de « / ») : 31122026 -> 31/12/2026.
                    val c = t.filter(Char::isDigit).take(8)
                    saisie = listOfNotNull(c.take(2), c.drop(2).take(2).ifEmpty { null }, c.drop(4).ifEmpty { null }).joinToString("/")
                    val iso = if (c.length == 8) "${c.substring(4)}-${c.substring(2, 4)}-${c.substring(0, 2)}" else ""
                    changer(r.copy(peremption = iso, resultat = "OK"))
                }, "Date la plus proche vue (JJ/MM/AAAA)", Modifier.fillMaxWidth(),
                    clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
                if (r.peremption.isNotBlank() && r.peremption < java.time.LocalDate.now().toString()) {
                    Text("Périmé : à remplacer avant de partir.", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error)
                }
            }
            if (p.type == "KILOMETRAGE" || p.type == "QUANTITE") {
                Champ(r.quantite?.toString() ?: "", { t -> changer(r.copy(quantite = t.filter(Char::isDigit).take(7).toIntOrNull(), resultat = "OK")) },
                    if (p.type == "KILOMETRAGE") "Kilométrage au compteur" else "Quantité trouvée", Modifier.fillMaxWidth(),
                    clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
            }
            if (p.type == "SCELLE") {
                Champ(r.scelle, { t -> changer(r.copy(scelle = t.take(40), resultat = "OK")) }, "N° du scellé", Modifier.fillMaxWidth())
                val attendu = p.scelleAttendu
                Text(when {
                    attendu == null -> "Aucun scellé connu : ce numéro sera enregistré comme posé."
                    r.scelle.isNotBlank() && r.scelle.trim() != attendu -> "Posé : n° $attendu. Numéro différent : le sac a été ouvert."
                    else -> "Posé : n° $attendu"
                }, style = MaterialTheme.typography.bodySmall,
                    color = if (attendu != null && r.scelle.isNotBlank() && r.scelle.trim() != attendu) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (p.type != "KILOMETRAGE") {
                val choix = when (p.type) {
                    "SCELLE" -> listOf("OK" to "Intact", "DEFECTUEUX" to "Rompu")
                    "ETAT" -> listOf("OK" to "Bon état", "DEFECTUEUX" to "À reprendre")
                    "QUANTITE" -> listOf("OK" to "Compté", "DEFECTUEUX" to "Défectueux")
                    "PEREMPTION" -> listOf("OK" to "Date relevée", "ABSENT" to "Absent")
                    else -> listOf("OK" to "Présent", "ABSENT" to "Absent", "DEFECTUEUX" to "Défectueux")
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    choix.forEach { (code, libelle) ->
                        val actif = r.vu && r.resultat == code
                        val couleur = if (code == "OK") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
                        if (actif) {
                            Button(onClick = { changer(r.copy(resultat = code)) }, Modifier.weight(1f).heightIn(min = 44.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = couleur)) { Text(libelle) }
                        } else {
                            OutlinedButton(onClick = { changer(r.copy(resultat = code)) }, Modifier.weight(1f).heightIn(min = 44.dp)) { Text(libelle) }
                        }
                    }
                }
            }
            if (ko) {
                Champ(r.commentaire, { changer(r.copy(commentaire = it.take(300))) }, "Ce qui ne va pas", Modifier.fillMaxWidth())
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    r.photo?.let { octets ->
                        val vignette = remember(octets) { BitmapFactory.decodeByteArray(octets, 0, octets.size)?.asImageBitmap() }
                        vignette?.let { Image(it, contentDescription = "Photo du défaut", modifier = Modifier.size(44.dp)) }
                    }
                    OutlinedButton(onClick = photographier) { Text(if (r.photo == null) "Photo" else "Refaire la photo") }
                }
            }
        }
    }
}


@Composable
private fun HygieneVehicule(modele: ModeleApplication) {
    val h = modele.hygieneVehicule ?: return
    var produits by rememberSaveable { mutableStateOf("") }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (h.protocoles.isEmpty()) item { Text("Aucun protocole d'hygiène pour ce véhicule.") }
        items(h.protocoles, key = { it.id }) { p ->
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(p.libelle, style = MaterialTheme.typography.titleSmall)
                    Text(if (p.echeance.etat == "du") "À faire" else "À jour",
                        color = if (p.echeance.etat == "du") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
                    if (p.consignes.isNotBlank()) Text(p.consignes, style = MaterialTheme.typography.bodySmall)
                    Button(onClick = { modele.hygieneFaite(p.id, produits) }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                        Text("Fait, je signe")
                    }
                }
            }
        }
        item { Champ(produits, { produits = it.take(200) }, "Produits utilisés (facultatif)", Modifier.fillMaxWidth()) }
    }
}

@Composable
private fun BouteillesVehicule(modele: ModeleApplication) {
    val b = modele.bouteillesVehicule ?: return
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (b.aBord.isEmpty()) item { Text("Aucune bouteille à bord.") }
        items(b.aBord, key = { it.id }) { x ->
            var bar by rememberSaveable(x.id) { mutableStateOf("") }
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("${x.gaz} ${x.numero.ifBlank { x.designation }}", style = MaterialTheme.typography.titleSmall)
                    Text((x.pression?.let { "$it bar" } ?: "jamais relevée") + " · minimum ${x.pressionMin} bar",
                        color = if (x.basse) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodySmall)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Champ(bar, { bar = it.filter(Char::isDigit).take(3) }, "Bars lus", Modifier.weight(1f),
                            clavier = KeyboardOptions(keyboardType = KeyboardType.Number))
                        Button(onClick = { bar.toIntOrNull()?.let { modele.releverPression(x.id, it); bar = "" } }, enabled = bar.isNotBlank()) {
                            Text("Noter")
                        }
                    }
                }
            }
        }
    }
}

/** Le local ouvert par son étiquette QR (17/12/2026), comme /terrain/local : ses véhicules, son stock. */
@Composable
private fun LocalOuvert(modele: ModeleApplication, l: fr.assistacrise.mobile.domaine.ContenuLocal) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (l.institution.isNotBlank()) item {
            Text(l.institution, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (l.vehicules.isNotEmpty()) {
            item { Text("Véhicules basés ici", style = MaterialTheme.typography.titleSmall) }
            items(l.vehicules, key = { "v" + it.id }) { v ->
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    modifier = Modifier.fillMaxWidth().clickable { modele.ouvrirVehicule(v.id) }) {
                    Column(Modifier.padding(14.dp)) {
                        Text(v.indicatif, style = MaterialTheme.typography.titleMedium)
                        Text("Contrôle, réarmement, désinfection", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        item { Text("Ce qu'il y a au local", style = MaterialTheme.typography.titleSmall) }
        if (l.articles.isEmpty()) item {
            Text("Rien en stock ici.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        items(l.articles, key = { "a" + it.article }) { a ->
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(a.designation, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                Text("${a.quantiteLisible()} ${a.unite}".trim(), style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}
