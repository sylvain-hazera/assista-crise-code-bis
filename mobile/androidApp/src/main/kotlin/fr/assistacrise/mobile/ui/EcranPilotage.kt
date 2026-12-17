package fr.assistacrise.mobile.ui

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.Ecran
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.donnees.PosteHorsLigne
import fr.assistacrise.mobile.domaine.EtatLien
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * L'onglet Pilotage de l'APK pilotage (01/12/2026).
 * - Réseau là (central ou satellite du site) : la page /pilotage du serveur, dans l'application,
 *   connectée avec le compte de l'application (jetons confiés à la page, pas de seconde connexion).
 * - Sans réseau : la dernière situation connue, en lecture seule, avec son heure ; la radio et la
 *   main courante restent utilisables dans leurs onglets, et tout repart au retour de la data.
 */
@Composable
fun EcranPilotage(modele: ModeleApplication, visible: Boolean = true) {
    val lien by modele.lien.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxSize()) {
        // La ligne d'état est dans la barre du haut (MainActivity), à la place du bandeau formation.
        // La page suit la zone de l'application (réelle ou formation) : elle est recréée à la bascule.
        val zone by modele.zone.collectAsStateWithLifecycle()
        if (lien == EtatLien.INTERNET) androidx.compose.runtime.key(zone) { PagePilotage(modele, zone, visible) } else SituationHorsLigne(modele)
    }
}

/**
 * La ligne d'état de l'onglet Pilotage (02/12/2026 : une seule ligne, en haut, sous la barre d'état) :
 * lien, formation et passerelle radio. Elle remplace le bandeau « FORMATION » sur cet onglet — la
 * page web affiche déjà le sien. Un toucher ouvre Compte, où se branchent les radios.
 */
@Composable
fun BandeauPasserelle(modele: ModeleApplication) {
    val etats by modele.postePilotage.etats.collectAsStateWithLifecycle()
    val lien by modele.lien.collectAsStateWithLifecycle()
    val enFormation = modele.zone.collectAsStateWithLifecycle().value == fr.assistacrise.mobile.donnees.Session.DEMO
    val fond = if (enFormation) androidx.compose.ui.graphics.Color(0xFFF97316) else MaterialTheme.colorScheme.surfaceVariant
    val encre = if (enFormation) androidx.compose.ui.graphics.Color.White else MaterialTheme.colorScheme.onSurfaceVariant
    val texte = when {
        etats.isEmpty() -> "Aucune radio"
        else -> etats.entries.sortedBy { it.key }.joinToString(" · ") { (id, e) ->
            // « MESHCORE-0 » -> « MeshCore », « MESHCORE-1 » -> « MeshCore 2 ».
            val protocole = fr.assistacrise.mobile.lien.Protocole.entries.firstOrNull { id.startsWith(it.name) }?.libelle ?: id
            val rang = id.substringAfterLast('-').toIntOrNull() ?: 0
            "$protocole${if (rang > 0) " ${rang + 1}" else ""} " + when {
                e.erreur != null -> e.erreur!!
                e.compagnon != null -> "${e.relayes}↓ ${e.emis}↑" + if (e.enAttente > 0) " (${e.enAttente} en attente)" else ""
                else -> "en attente du serveur"
            }
        }
    }
    val (point, mot) = when (lien) {
        EtatLien.INTERNET -> androidx.compose.ui.graphics.Color(0xFF16A34A) to "En ligne"
        EtatLien.MESH -> androidx.compose.ui.graphics.Color(0xFFF59E0B) to "Radio"
        EtatLien.AUCUN -> androidx.compose.ui.graphics.Color(0xFFDC2626) to "Hors ligne"
    }
    Row(
        Modifier.fillMaxWidth().background(fond)
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
            .clickable { modele.aller(Ecran.COMPTE) }
            .padding(horizontal = 12.dp, vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(point).border(1.dp, androidx.compose.ui.graphics.Color.White, CircleShape))
        Text(mot, style = MaterialTheme.typography.labelSmall, color = encre)
        if (enFormation) Text("FORMATION", style = MaterialTheme.typography.labelSmall, color = encre, fontWeight = FontWeight.Bold)
        Text("· Passerelle : $texte", style = MaterialTheme.typography.labelSmall, color = encre,
            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        // Déclarer une crise (03/12/2026) : toujours à portée, page web ou mode dégradé.
        Text("🚨 Déclarer une crise", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold,
            color = MaterialTheme.colorScheme.onError,
            modifier = Modifier.clip(androidx.compose.foundation.shape.RoundedCornerShape(10.dp)).background(MaterialTheme.colorScheme.error)
                .clickable { modele.aller(Ecran.CRISES_PILOTAGE) }.padding(horizontal = 8.dp, vertical = 2.dp))
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun PagePilotage(modele: ModeleApplication, zone: String, visible: Boolean) {
    // La page a sa propre connexion (17/12/2026) : on la demande avant d'ouvrir la page.
    val jetonsPage by androidx.compose.runtime.produceState<Pair<Pair<String, String>?, Boolean>>(null to false) {
        value = modele.jetonsPageSepares() to true
    }
    if (!jetonsPage.second) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { androidx.compose.material3.CircularProgressIndicator() }
        return
    }
    PagePilotageOuverte(modele, zone, visible, jetonsPage.first)
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun PagePilotageOuverte(modele: ModeleApplication, zone: String, visible: Boolean, jetons: Pair<String, String>?) {
    val base = modele.urlPilotage()
    val hote = Uri.parse(base).host
    // Hors de /pilotage (administration ouverte par le bouton du haut), le retour Android ramène
    // au poste : sans barre d'adresse, on y restait bloqué (03/12/2026).
    var horsPilotage by remember { mutableStateOf(false) }
    var vueWeb by remember { mutableStateOf<WebView?>(null) }
    androidx.activity.compose.BackHandler(enabled = visible && horsPilotage) {
        vueWeb?.loadUrl("$base/pilotage")
    }
    AndroidView(modifier = Modifier.fillMaxSize(), factory = { contexte ->
        WebView(contexte).apply {
            vueWeb = this
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            // Sans client « Chrome », la page ne peut afficher ni confirm() ni alert() : le bouton
            // Formation du haut restait sans effet (02/12/2026).
            webChromeClient = android.webkit.WebChromeClient()
            // Le lien page ↔ application : formation, écrans natifs (radio, main courante, compte).
            addJavascriptInterface(PontPage(modele), PontPage.NOM)
            var jetonsPoses = jetons == null
            webViewClient = object : WebViewClient() {
                // Navigation limitée au serveur joint ; le reste s'ouvre dans le navigateur.
                override fun shouldOverrideUrlLoading(vue: WebView, demande: WebResourceRequest): Boolean {
                    if (demande.url.host == hote) return false
                    runCatching { contexte.startActivity(Intent(Intent.ACTION_VIEW, demande.url)) }
                    return true
                }

                // Appelé aussi pour les navigations internes d'Angular (pushState).
                override fun doUpdateVisitedHistory(vue: WebView, url: String, recharge: Boolean) {
                    val chemin = Uri.parse(url).path.orEmpty()
                    horsPilotage = chemin.startsWith("/admin")
                }

                override fun onPageFinished(vue: WebView, url: String) {
                    // Première page du domaine : on y dépose les jetons de l'application (mêmes
                    // clés que auth.service.ts), puis on ouvre /pilotage, déjà connecté.
                    if (!jetonsPoses && jetons != null) {
                        jetonsPoses = true
                        val (acces, rafraichissement) = jetons
                        val js = "try{localStorage.setItem('access_token',${Json.encodeToString(String.serializer(), acces)});" +
                            "localStorage.setItem('refresh_token',${Json.encodeToString(String.serializer(), rafraichissement)});" +
                            "localStorage.setItem('active_environment',${Json.encodeToString(String.serializer(), zone)});" +
                            "localStorage.removeItem('current_user');}catch(e){}"
                        vue.evaluateJavascript(js) { vue.loadUrl("$base/pilotage") }
                    }
                }
            }
            loadUrl(if (jetons != null) "$base/robots.txt" else "$base/pilotage")
        }
    }, update = { vue -> vue.visibility = if (visible) android.view.View.VISIBLE else android.view.View.INVISIBLE })
}

/**
 * Ce que la page /pilotage peut demander à l'APK (02/12/2026) : une seule barre en bas, celle de la
 * page, qui ouvre aussi les écrans natifs ; et la bascule formation par le bouton du haut.
 * Appelé depuis le fil de la WebView : tout repasse sur le fil principal.
 */
class PontPage(private val modele: ModeleApplication) {
    private val principal = android.os.Handler(android.os.Looper.getMainLooper())

    /** Les écrans natifs que la page peut ouvrir, et rien d'autre. */
    @android.webkit.JavascriptInterface
    fun ouvrir(ecran: String) {
        val cible = when (ecran) {
            "RADIO" -> Ecran.EQUIPES
            "MAIN_COURANTE" -> Ecran.MAIN_COURANTE
            "COMPTE" -> Ecran.COMPTE
            "CARTE" -> Ecran.CARTE
            "CRISES" -> Ecran.CRISES_PILOTAGE
            "PLAN" -> Ecran.PLAN_COMMUNE
            else -> return
        }
        principal.post { modele.aller(cible) }
    }

    /** La page porte la barre du bas et ses entrées natives : l'application masque la sienne. */
    @android.webkit.JavascriptInterface
    fun presente() { principal.post { modele.barreDeLaPage = true } }

    /** Formation oui/non : la zone de l'application change, et la page est rouverte dans la nouvelle. */
    @android.webkit.JavascriptInterface
    fun formation(oui: Boolean) { principal.post { modele.basculerFormation(oui) } }

    /** Messages radio non lus et mentions, pour la pastille de l'entrée « Radio » de la page. */
    @android.webkit.JavascriptInterface
    fun etat(): String {
        val n = modele.totalMessages.value
        return "{\"messages\":${n.messages},\"mentions\":${n.mentions}}"
    }

    companion object { const val NOM = "AssistaCrisePoste" }
}

private val json = Json { ignoreUnknownKeys = true }

private fun lire(copie: PosteHorsLigne.Copie?): JsonElement? = copie?.let { runCatching { json.parseToJsonElement(it.json) }.getOrNull() }
private fun JsonElement?.obj(cle: String): JsonObject? = (this as? JsonObject)?.get(cle) as? JsonObject
private fun JsonElement?.liste(cle: String): List<JsonObject> = ((this as? JsonObject)?.get(cle) as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
private fun JsonObject.texte(cle: String): String? = (this[cle] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
private fun heure(ms: Long): String = java.text.SimpleDateFormat("dd/MM HH:mm", java.util.Locale.FRANCE).format(java.util.Date(ms))

/** Mode radio seule : la dernière situation connue, et ce qu'on peut faire sans le central. */
@Composable
private fun SituationHorsLigne(modele: ModeleApplication) {
    val crise by modele.posteHorsLigne.crise.collectAsStateWithLifecycle()
    var copies by remember { mutableStateOf<Map<String, PosteHorsLigne.Copie?>>(emptyMap()) }
    LaunchedEffect(crise?.id) {
        copies = listOf("situation", "marqueurs", "terrain", "centres", "crises").associateWith { modele.posteHorsLigne.copie(it) }
    }
    val situation = lire(copies["situation"])
    val marqueurs = lire(copies["marqueurs"])
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer), modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Text("Mode radio seule", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Text("Ni le central ni un satellite ne répondent. La radio (onglet Radio), la carte hors ligne et la main courante " +
                        "continuent. Tout ce qui est noté ici repart au serveur dès le retour de la data.", style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        item {
            Button(onClick = { modele.aller(Ecran.CRISES_PILOTAGE) }, modifier = Modifier.fillMaxWidth()) {
                Text("🚨 Déclarer ou rejoindre une crise")
            }
            Text("Crise du poste : " + (crise?.nom ?: "aucune choisie"), style = MaterialTheme.typography.titleSmall)
            copies["situation"]?.let { Text("Dernière situation connue : ${heure(it.leMs)}", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant) } ?: Text("Aucune situation copiée : elle l'est toutes les 5 minutes tant que le réseau est là.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { modele.aller(Ecran.EQUIPES) }) { Text("Messagerie radio") }
                TextButton(onClick = { modele.aller(Ecran.MAIN_COURANTE) }) { Text("Main courante") }
                TextButton(onClick = { modele.aller(Ecran.CARTE) }) { Text("Carte hors ligne") }
                TextButton(onClick = { modele.aller(Ecran.PLAN_COMMUNE) }) { Text("Plan de la commune") }
            }
        }
        val equipes = situation.obj("radio").liste("equipes")
        if (equipes.isNotEmpty()) {
            item { Titre("Équipes et leurs canaux radio") }
            situation.obj("radio")?.obj("canal_crise")?.let { cc ->
                item { Text("Canal de crise : " + listOfNotNull(cc.texte("meshcore")?.let { "MeshCore « $it »" }, cc.texte("meshtastic")?.let { "Meshtastic « $it »" })
                    .joinToString(" · ").ifBlank { "aucun" } + " — écrire « @INDICATIF texte » pour joindre une équipe.", style = MaterialTheme.typography.bodySmall) }
            }
            items(equipes) { e ->
                Text("• ${e.texte("nom") ?: "Équipe"}" + (e.texte("indicatif")?.let { " (@$it)" } ?: "") +
                    (e.texte("dernier_message_radio")?.let { " — dernier message radio : $it" } ?: ""), style = MaterialTheme.typography.bodyMedium)
            }
        }
        val centres = situation.obj("accueil").liste("centres")
        if (centres.isNotEmpty()) {
            item { Titre("Centres d'accueil") }
            items(centres) { c ->
                Text("• ${c.texte("nom")} : ${c.texte("presents") ?: "?"} présent(s)" + (c.texte("capacite")?.let { " / $it" } ?: ""),
                    style = MaterialTheme.typography.bodyMedium)
            }
        }
        val manques = situation.obj("moyens").liste("demandes_non_couvertes")
        if (manques.isNotEmpty()) {
            item { Titre("Demandes non couvertes") }
            items(manques) { m -> Text("• ${m.texte("type")} : ${m.texte("nombre")}", style = MaterialTheme.typography.bodyMedium) }
        }
        val listeMarqueurs = (marqueurs as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
        if (listeMarqueurs.isNotEmpty()) {
            item { Titre("Marqueurs de terrain") }
            items(listeMarqueurs.take(30)) { m ->
                Text("• ${m.texte("emoji") ?: ""} ${m.texte("note") ?: m.texte("libelle") ?: ""}" +
                    (m.texte("statut")?.let { " ($it)" } ?: ""), style = MaterialTheme.typography.bodyMedium)
            }
        }
        item { Column(Modifier.padding(bottom = 24.dp)) {} }
    }
}

@Composable
private fun Titre(texte: String) {
    HorizontalDivider()
    Text(texte, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 6.dp))
}

/** La main courante du poste : saisie horodatée, et ce qui a été noté tout seul hors connexion. */
@Composable
fun EcranMainCourante(modele: ModeleApplication) {
    val entrees by modele.posteHorsLigne.entrees.collectAsStateWithLifecycle()
    val crise by modele.posteHorsLigne.crise.collectAsStateWithLifecycle()
    val crises by modele.postePilotage.crises.collectAsStateWithLifecycle()
    val actions by modele.fileActions.collectAsStateWithLifecycle()
    var saisie by rememberSaveable { mutableStateOf("") }
    var categorie by rememberSaveable { mutableStateOf("INFORMATION") }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Row(Modifier.fillMaxWidth()) {
                Text("Main courante", style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(top = 8.dp).weight(1f))
                TextButton(onClick = { modele.aller(Ecran.CRISES_PILOTAGE) }) { Text("🚨 Crises") }
            }
            Text("Crise : " + (crise?.nom ?: "aucune — à choisir quand le réseau est là"), style = MaterialTheme.typography.bodySmall)
            if (crises.size > 1) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                crises.forEach { (id, nom) -> FilterChip(selected = crise?.id == id, onClick = { modele.choisirCrisePoste(id, nom) }, label = { Text(nom) }) }
            }
        }
        item {
            OutlinedTextField(saisie, { saisie = it.take(4000) }, label = { Text("Ce qui se passe, qui l'a dit") }, modifier = Modifier.fillMaxWidth(), minLines = 2)
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("INFORMATION" to "Information", "DECISION" to "Décision", "ACTION" to "Action", "POINT" to "Point de situation").forEach { (c, l) ->
                    FilterChip(selected = categorie == c, onClick = { categorie = c }, label = { Text(l) })
                }
            }
            Button(enabled = saisie.isNotBlank() && crise != null, onClick = { modele.ecrireMainCourante(saisie, categorie); saisie = "" },
                modifier = Modifier.fillMaxWidth()) { Text("Noter, avec l'heure") }
            Text("Chaque entrée garde l'heure de la tablette. Sans réseau, elle attend et part au retour de la data, sans doublon. " +
                "Hors connexion, ce que la radio émet ou reçoit s'y inscrit tout seul.", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        items(entrees, key = { it.cle }) { e ->
            val remise = e.action == null || actions.none { it.id == e.action }
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(10.dp)) {
                    Text("${heure(e.quandMs)} · ${e.origine.ifBlank { "poste" }} · " + if (remise) "remise au serveur" else "en attente du réseau",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (remise) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error)
                    Text(e.texte, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
        item { Column(Modifier.padding(bottom = 24.dp)) {} }
    }
}
