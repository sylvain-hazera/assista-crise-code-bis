package fr.assistacrise.mobile.ui

import android.app.Activity
import android.app.KeyguardManager
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.CancellationSignal
import android.view.WindowManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.CoffreCollectivite
import fr.assistacrise.mobile.ModeleApplication
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull

/**
 * Le plan de la commune, gardé hors ligne dans le coffre (04/12/2026).
 *
 * Il s'ouvre après le code ou l'empreinte de la personne, se referme quand l'application passe en
 * arrière-plan, et ne se laisse ni capturer ni apercevoir dans les applications récentes. Le
 * registre des personnes vulnérables n'y est qu'en nombres par quartier, jamais un nom.
 */
@Composable
fun EcranPlanCommune(modele: ModeleApplication) {
    val contexte = LocalContext.current
    val etat by modele.coffre.collectAsStateWithLifecycle()
    var plan by remember { mutableStateOf<JsonObject?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var confirmerEffacement by remember { mutableStateOf(false) }
    val portee = rememberCoroutineScope()

    // Pas de capture d'écran ni d'aperçu dans les applications récentes, le temps de l'écran.
    DisposableEffect(Unit) {
        val fenetre = contexte.activite()?.window
        fenetre?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { fenetre?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }
    // Arrière-plan : le plan déchiffré quitte la mémoire. Au retour, il se relit (sans code tant
    // que les 5 minutes ne sont pas écoulées).
    val cycle = LocalLifecycleOwner.current
    DisposableEffect(cycle) {
        val observateur = LifecycleEventObserver { _, evenement -> if (evenement == Lifecycle.Event.ON_STOP) plan = null }
        cycle.lifecycle.addObserver(observateur)
        onDispose { cycle.lifecycle.removeObserver(observateur) }
    }

    fun ouvrir(apresCode: Boolean = false, demanderCode: () -> Unit) {
        portee.launch {
            when (val l = modele.lirePlan()) {
                is CoffreCollectivite.Lecture.Ok -> {
                    plan = runCatching { Json.parseToJsonElement(l.texte) as JsonObject }.getOrNull()
                    message = if (plan == null) "Le plan gardé est illisible : il sera remplacé à la prochaine connexion." else null
                }
                CoffreCollectivite.Lecture.Verrouille -> if (apresCode) message = "Le code n'a pas été reconnu." else demanderCode()
                CoffreCollectivite.Lecture.Absent -> message = "Aucun plan sur cette tablette."
                CoffreCollectivite.Lecture.Perdu -> message = "Le verrouillage de la tablette a changé : le plan a été effacé. Il reviendra à la prochaine connexion."
            }
        }
    }

    val lanceurCode = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode == Activity.RESULT_OK) ouvrir(apresCode = true) {} else message = "Ouverture annulée."
    }
    val demanderCode: () -> Unit = {
        demanderCodeOuEmpreinte(contexte, { lanceurCode.launch(it) },
            succes = { ouvrir(apresCode = true) {} }, echec = { message = it })
    }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Text("Plan de la commune", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(top = 10.dp))
        }
        if (!etat.present) {
            item {
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("Pas encore de plan sur cette tablette.", fontWeight = FontWeight.Bold)
                        Text("Gardez le plan communal pour décider sans réseau : annuaire de crise, fiches réflexes, lieux d'accueil, " +
                            "moyens. Il est chiffré, s'ouvre avec votre code ou votre empreinte, et s'efface seul après 90 jours sans connexion.",
                            style = MaterialTheme.typography.bodySmall)
                        Button(onClick = { modele.garderLePlan() }) { Text("Garder le plan hors ligne") }
                        modele.refusCoffre?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
                    }
                }
            }
        } else {
            item {
                Text("À jour du ${date(etat.genereLeMs, "dd/MM HH:mm")} · s'efface le ${date(etat.expireLeMs, "dd/MM/yyyy")} sans connexion",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (plan == null) Button(onClick = { ouvrir(demanderCode = demanderCode) }) { Text("🔒 Ouvrir le plan") }
                    else OutlinedButton(onClick = { plan = null }) { Text("Refermer") }
                    TextButton(onClick = { confirmerEffacement = true }) { Text("Effacer de cette tablette", color = MaterialTheme.colorScheme.error) }
                }
            }
        }
        message?.let { m -> item { Text(m, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) } }
        plan?.let { p -> contenuDuPlan(p) { tel -> contexte.composer(tel) } }
    }

    if (confirmerEffacement) {
        AlertDialog(
            onDismissRequest = { confirmerEffacement = false },
            title = { Text("Effacer le plan de cette tablette ?") },
            text = { Text("Il ne sera plus disponible sans réseau. Vous pourrez le reprendre ici, en ligne.") },
            confirmButton = { TextButton(onClick = { confirmerEffacement = false; plan = null; modele.effacerLePlan() }) { Text("Effacer") } },
            dismissButton = { TextButton(onClick = { confirmerEffacement = false }) { Text("Annuler") } },
        )
    }
}

/** Android 11 et plus : empreinte forte ou code, dans la même invite. Avant : le code de la tablette. */
private fun demanderCodeOuEmpreinte(contexte: Context, lancer: (Intent) -> Unit, succes: () -> Unit, echec: (String) -> Unit) {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        val invite = android.hardware.biometrics.BiometricPrompt.Builder(contexte)
            .setTitle("Ouvrir le plan de la commune")
            .setSubtitle("Votre code ou votre empreinte")
            .setAllowedAuthenticators(android.hardware.biometrics.BiometricManager.Authenticators.BIOMETRIC_STRONG or
                android.hardware.biometrics.BiometricManager.Authenticators.DEVICE_CREDENTIAL)
            .build()
        invite.authenticate(CancellationSignal(), contexte.mainExecutor, object : android.hardware.biometrics.BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: android.hardware.biometrics.BiometricPrompt.AuthenticationResult) = succes()
            override fun onAuthenticationError(code: Int, texte: CharSequence) = echec(texte.toString())
        })
    } else {
        val gardien = contexte.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        @Suppress("DEPRECATION")
        val intention = gardien.createConfirmDeviceCredentialIntent("Ouvrir le plan de la commune", "Votre code de la tablette")
        if (intention == null) echec("Aucun verrouillage d'écran : le plan ne peut pas s'ouvrir.") else lancer(intention)
    }
}

private fun Context.activite(): Activity? {
    var c: Context? = this
    while (c is ContextWrapper) { if (c is Activity) return c; c = c.baseContext }
    return null
}

private fun Context.composer(telephone: String) {
    runCatching { startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + telephone.filter { it.isDigit() || it == '+' }))) }
}

private fun date(ms: Long, forme: String): String =
    if (ms <= 0) "—" else java.text.SimpleDateFormat(forme, java.util.Locale.FRANCE).format(java.util.Date(ms))

// ── Lecture du plan (JSON du serveur, core/coffre_collectivite.py) ──────────────────────────

private fun JsonElement?.o(cle: String): JsonObject? = (this as? JsonObject)?.get(cle) as? JsonObject
private fun JsonElement?.l(cle: String): List<JsonObject> = ((this as? JsonObject)?.get(cle) as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
private fun JsonObject.t(cle: String): String? = when (val v = this[cle]) {
    is JsonPrimitive -> v.contentOrNull?.takeIf { it.isNotBlank() }
    is JsonArray -> v.mapNotNull { (it as? JsonPrimitive)?.contentOrNull ?: (it as? JsonObject)?.let { o -> o.t("designation") ?: o.t("nom") } }
        .joinToString(", ").takeIf { it.isNotBlank() }
    else -> null
}
private fun JsonObject.oui(cle: String) = (this[cle] as? JsonPrimitive)?.booleanOrNull == true
/** Les rubriques rangées par catégorie : { « Écoles » : [ … ], … }. */
private fun JsonElement?.parCategorie(cle: String): List<Pair<String, List<JsonObject>>> =
    o(cle)?.entries?.map { (cat, v) -> cat to ((v as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()) }.orEmpty()

private fun LazyListScope.contenuDuPlan(plan: JsonObject, appeler: (String) -> Unit) {
    val pcs = plan["pcs"]
    plan.o("institution")?.let { i -> item { Text(i.t("nom") ?: "", style = MaterialTheme.typography.titleMedium) } }

    pcs.o("dossier")?.let { d ->
        section("Poste de commandement") {
            Ligne("Lieu", d.t("lieu_pcc"))
            Ligne("Repli", d.t("lieu_pcc_repli"))
            d.t("modalites_activation")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
    val astreintes = pcs.l("astreintes")
    if (astreintes.isNotEmpty()) section("Astreinte") {
        astreintes.forEach { a -> Personne(a.t("personne"), listOfNotNull(a.t("debut"), a.t("fin")).joinToString(" → "), a.t("telephone"), appeler) }
    }
    val organisation = pcs.l("organisation")
    if (organisation.isNotEmpty()) section("Cellule de crise") {
        organisation.forEach { c -> Personne(c.t("nom"), (c.t("fonction") ?: "") + if (c.oui("principal")) " · principal" else "", c.t("telephone"), appeler) }
    }
    pcs.parCategorie("annuaire").takeIf { it.isNotEmpty() }?.let { cats ->
        section("Annuaire de crise") {
            cats.forEach { (cat, gens) ->
                SousTitre(cat)
                gens.forEach { g -> Personne(g.t("nom"), listOfNotNull(g.t("organisme"), g.t("mode")).joinToString(" · "), g.t("telephone"), appeler) }
            }
        }
    }
    val fonctions = pcs.l("fonctions")
    if (fonctions.isNotEmpty()) section("Fonctions et fiches réflexes") {
        fonctions.forEach { f ->
            SousTitre(f.t("fonction") ?: "Fonction")
            Personne(f.t("titulaire"), "titulaire" + (f.t("equipe")?.let { " · $it" } ?: ""), f.t("titulaire_telephone"), appeler)
            f.t("suppleant")?.let { Personne(it, "suppléant", f.t("suppleant_telephone"), appeler) }
            f.t("consignes")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
    val moyens = pcs.l("moyens_alerte")
    if (moyens.isNotEmpty()) section("Alerte de la population") {
        moyens.forEach { m ->
            SousTitre(listOfNotNull(m.t("type"), m.t("zone")).joinToString(" · "))
            m.t("description")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            m.t("personne")?.let { Personne(it, "déclenche", m.t("telephone"), appeler) }
            m.t("consignes")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
    val points = pcs.l("points")
    if (points.isNotEmpty()) section("Lieux d'accueil et points") {
        points.forEach { p ->
            SousTitre(listOfNotNull(p.t("nom"), p.t("type")).joinToString(" · "))
            Ligne("Adresse", p.t("adresse"))
            Ligne("Capacité", p.t("capacite"))
            if (p.oui("animaux")) Text("Animaux acceptés", style = MaterialTheme.typography.bodySmall)
            Ligne("Matériels", p.t("materiels"))
        }
    }
    (pcs.parCategorie("ressources") + pcs.parCategorie("enjeux")).takeIf { it.isNotEmpty() }?.let { cats ->
        section("Sites sensibles et ressources") {
            cats.forEach { (cat, sites) ->
                SousTitre(cat)
                sites.forEach { s -> Personne(s.t("nom"), listOfNotNull(s.t("adresse"), s.t("effectif")?.let { "$it pers." }).joinToString(" · "), s.t("telephone"), appeler) }
            }
        }
    }
    val equipes = pcs.l("equipes")
    if (equipes.isNotEmpty()) section("Équipes") {
        equipes.forEach { e ->
            Text("• ${e.t("nom")}" + (e.t("responsable")?.let { " — $it" } ?: "") + (e.t("effectif")?.let { " · $it membre(s)" } ?: ""),
                style = MaterialTheme.typography.bodyMedium)
            e.t("competences")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
    val stock = pcs.l("stock_reel") + pcs.l("appareils")
    if (stock.isNotEmpty()) section("Stocks et matériels") {
        stock.forEach { s ->
            Text("• ${s.t("designation")}" + listOfNotNull(s.t("quantite"), s.t("numero"), s.t("etat")).joinToString(" · ", prefix = " — ").takeIf { it != " — " }.orEmpty(),
                style = MaterialTheme.typography.bodyMedium)
            listOfNotNull(s.t("lieux"), s.t("depot"), s.t("alerte"), s.t("controle")).takeIf { it.isNotEmpty() }
                ?.let { Text(it.joinToString(" · "), style = MaterialTheme.typography.bodySmall) }
        }
    }
    val risques = pcs.l("risques")
    if (risques.isNotEmpty()) section("Risques") {
        risques.forEach { r ->
            SousTitre(r.t("nom") ?: "Risque")
            listOfNotNull(r.t("etat_des_lieux"), r.t("enjeux")).forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
    val dispositifs = pcs.l("dispositifs")
    if (dispositifs.isNotEmpty()) section("Plans préparés") {
        dispositifs.forEach { d ->
            SousTitre(d.t("nom") ?: "Plan")
            d.t("description")?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            d.l("missions").forEach { m -> Text("• ${m.t("equipe")} : ${m.t("titre")}" + (m.t("referent")?.let { " ($it)" } ?: ""), style = MaterialTheme.typography.bodySmall) }
        }
    }
    val vulnerables = plan["vulnerables"]
    if (vulnerables is JsonArray) section("Personnes vulnérables (nombres)") {
        Text("Jamais de nom sur la tablette : le registre nominatif reste sur le serveur.", style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        val lignes = vulnerables.mapNotNull { it as? JsonObject }
        if (lignes.isEmpty()) Text("Aucune personne inscrite.", style = MaterialTheme.typography.bodySmall)
        lignes.groupBy { it.t("quartier") ?: "" }.forEach { (quartier, cases) ->
            SousTitre(quartier)
            cases.forEach { c -> Text("• ${c.t("categorie")} : " + (c.t("nombre") ?: "moins de ${c.t("moins_de") ?: 3}"), style = MaterialTheme.typography.bodyMedium) }
        }
    }
}

/** Une rubrique repliable : fermée au départ, pour qu'on trouve vite la sienne. */
private fun LazyListScope.section(titre: String, contenu: @Composable () -> Unit) {
    item(key = titre) {
        var ouverte by remember { mutableStateOf(false) }
        Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text((if (ouverte) "▾ " else "▸ ") + titre, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold,
                    modifier = Modifier.fillMaxWidth().clickable { ouverte = !ouverte })
                if (ouverte) { HorizontalDivider(); contenu() }
            }
        }
    }
}

@Composable
private fun SousTitre(texte: String) {
    if (texte.isNotBlank()) Text(texte, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 6.dp))
}

@Composable
private fun Ligne(libelle: String, valeur: String?) {
    if (valeur != null) Text("$libelle : $valeur", style = MaterialTheme.typography.bodySmall)
}

/** Une personne ou un service, et son téléphone : un toucher compose le numéro. */
@Composable
private fun Personne(nom: String?, detail: String, telephone: String?, appeler: (String) -> Unit) {
    if (nom == null && telephone == null) return
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Column(Modifier.weight(1f)) {
            Text(nom ?: "—", style = MaterialTheme.typography.bodyMedium)
            if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        telephone?.let { tel -> TextButton(onClick = { appeler(tel) }) { Text("📞 $tel") } }
    }
}
