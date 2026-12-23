package fr.assistacrise.mobile.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material3.Icon
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fr.assistacrise.mobile.BuildConfig
import fr.assistacrise.mobile.ModeleApplication
import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.Compte
import fr.assistacrise.mobile.domaine.EtatAction
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun EcranCompte(modele: ModeleApplication, compte: Compte, intervenant: Boolean) {
    val file by modele.file.collectAsStateWithLifecycle()
    val lien by modele.lien.collectAsStateWithLifecycle()
    val titres by modele.titres.collectAsStateWithLifecycle()
    var confirmer by rememberSaveable { mutableStateOf(false) }
    val enAttente = file.count { it.etat == EtatAction.EN_ATTENTE }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().padding(start = 20.dp, end = 16.dp, top = 12.dp)) {
            Text("Mon compte", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
            PastilleLien(lien)
        }

        Column(Modifier.padding(horizontal = 20.dp)) {
            Spacer(Modifier.height(8.dp))
            Text(compte.nomComplet, style = MaterialTheme.typography.headlineSmall)
            Text(compte.email, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(
                compte.institutionNom ?: if (compte.reserveAVerifier) "Candidature en cours d'examen" else "Aucun rattachement",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            Spacer(Modifier.height(20.dp))
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
                // Dans l'ordre du parcours d'un bénévole (28/11/2026) : qui je suis, quand je suis
                // disponible, ce qu'on me demande, où je m'inscris, ce que je fais, puis ce que
                // j'ai fait (le relevé).
                Entree("Mon compte", "Identité, mot de passe, mes documents", titres.any { it.refuse }, modele::ouvrirMonCompte)
                HorizontalDivider()
                Entree("Ma fiche de bénévole", "Adresse, situation, engagement", surClic = modele::ouvrirFiche)
                HorizontalDivider()
                Entree("Mes disponibilités", "Les créneaux où l'on peut compter sur vous") { modele.ouvrirDisponibilites() }
                HorizontalDivider()
                Entree("Notifications", if (modele.nonVues > 0) "${modele.nonVues} à voir" else "Demandes de votre association", modele.nonVues > 0, modele::ouvrirNotifications)
                HorizontalDivider()
                Entree("Manifestations", "Les manifestations de mon association : je m'inscris sur un poste", surClic = modele::ouvrirManifestations)
                if (intervenant) {
                    HorizontalDivider()
                    Entree("Mes interventions", "Les dossiers confiés à mes équipes", surClic = modele::ouvrirInterventions)
                }
                HorizontalDivider()
                Entree("Véhicules", "Le contrôle avant départ, signer, signaler une anomalie", surClic = modele::ouvrirVehicules)
                Entree("Ma radio et mes canaux", "Mes radios, les plans de canaux, signaler une panne", surClic = modele::ouvrirRadios)
                Entree("Mon relevé", "Mes heures et mes kilomètres : compléter, corriger, justifier, valider, signer", surClic = modele::ouvrirReleve)
            }

            Spacer(Modifier.height(24.dp))
            Text("En attente d'envoi", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(8.dp))
            val fileIllisible by modele.fileIllisible.collectAsStateWithLifecycle()
            if (fileIllisible) {
                Text("La liste des envois en attente d'un lancement précédent n'a pas pu être relue : ce qui y attendait " +
                     "n'est pas parti. Vérifiez vos derniers comptes rendus et refaites ceux qui manquent.",
                     style = MaterialTheme.typography.bodyMedium, color = Refus)
                TextButton(onClick = modele::fileIllisibleVue) { Text("J'ai compris") }
            }
            if (file.isEmpty()) {
                Text("Rien n'attend : tout ce que vous avez déclaré est arrivé au serveur.", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else {
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), modifier = Modifier.fillMaxWidth()) {
                    file.forEachIndexed { rang, action ->
                        if (rang > 0) HorizontalDivider()
                        LigneAction(action, surReessai = { modele.reessayer(action.id) }) { modele.ecarter(action.id) }
                    }
                }
                if (enAttente > 0) {
                    TextButton(onClick = modele::actualiser, enabled = !modele.synchronisation) { Text("Réessayer maintenant") }
                }
            }

            // Sans l'accord d'Android, rien ne sonne : ni mission, ni message radio (23/11/2026).
            if (!modele.notificationsAutorisees) {
                val contexteNotif = androidx.compose.ui.platform.LocalContext.current
                androidx.compose.material3.Card(
                    colors = androidx.compose.material3.CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
                    modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                ) {
                    androidx.compose.foundation.layout.Column(Modifier.padding(12.dp)) {
                        Text("Notifications désactivées", style = MaterialTheme.typography.titleSmall)
                        Text("Ce téléphone n'affichera ni les missions, ni les messages des équipes, ni les messages radio.",
                             style = MaterialTheme.typography.bodySmall)
                        OutlinedButton(onClick = {
                            runCatching {
                                contexteNotif.startActivity(android.content.Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                    .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, contexteNotif.packageName)
                                    .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                            }
                        }) { Text("Activer les notifications") }
                    }
                }
            }

            SectionPlantage(modele)
            // APK pilotage : la formation se bascule par le bouton du haut de la page (02/12/2026).
            if (!fr.assistacrise.mobile.Poste.pilotage) SectionFormation(modele)
            // APK pilotage (04/12/2026) : le plan de la commune gardé hors ligne, ouvert d'ici en ligne.
            if (fr.assistacrise.mobile.Poste.pilotage) {
                val coffre by modele.coffre.collectAsStateWithLifecycle()
                Spacer(Modifier.height(24.dp))
                Text("Plan hors ligne", style = MaterialTheme.typography.titleMedium)
                Text(if (coffre.present) "Le plan de la commune est gardé sur cette tablette, chiffré. Il s'ouvre avec votre code ou votre empreinte."
                     else "Gardez le plan de la commune sur cette tablette pour décider sans réseau.", style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(onClick = { modele.aller(fr.assistacrise.mobile.Ecran.PLAN_COMMUNE) }, modifier = Modifier.fillMaxWidth()) {
                    Text("Plan de la commune")
                }
            }
            SectionRadio(modele)

            // Serveur : le central, ou le satellite du site quand le central ne répond pas (23/11/2026).
            val etatServeur by modele.etatServeur.collectAsStateWithLifecycle()
            val satellite by modele.satelliteActif.collectAsStateWithLifecycle()
            Spacer(Modifier.height(24.dp))
            Text("Serveur", style = MaterialTheme.typography.titleMedium)
            if (etatServeur == fr.assistacrise.mobile.donnees.BasculeServeur.Etat.SATELLITE) {
                Text("Satellite « ${satellite?.nom ?: "du site"} » (${satellite?.url ?: ""}) : le central ne répondait pas. " +
                     "Le retour au central se fait seul dès qu'il répond.", style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(onClick = modele::revenirAuCentral, modifier = Modifier.fillMaxWidth()) { Text("Revenir au central maintenant") }
            } else {
                Text("Central (${BuildConfig.URL_SITE.removePrefix("https://")}). S'il ne répond pas, l'application cherche seule le " +
                     "satellite du site sur le Wi-Fi.", style = MaterialTheme.typography.bodyMedium,
                     color = MaterialTheme.colorScheme.onSurfaceVariant)
                OutlinedButton(onClick = modele::seConnecterAUnSatellite, modifier = Modifier.fillMaxWidth()) { Text("Se connecter à un satellite (adresse IP)") }
            }

            Spacer(Modifier.height(28.dp))
            OutlinedButton(onClick = { confirmer = true }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text("Se déconnecter") }
            Spacer(Modifier.height(16.dp))
            Text(
                "Version ${BuildConfig.VERSION_NAME} · ${BuildConfig.URL_SITE.removePrefix("https://")}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }

    if (confirmer) {
        AlertDialog(
            onDismissRequest = { confirmer = false },
            title = { Text("Se déconnecter ?") },
            text = {
                // On ne laisse pas partir quelqu'un sans lui dire ce qu'il abandonne.
                Text(
                    if (enAttente == 0) "Les missions gardées sur ce téléphone seront effacées."
                    else if (enAttente == 1) "1 changement n'a pas encore été envoyé : il sera perdu."
                    else "$enAttente changements n'ont pas encore été envoyés : ils seront perdus.",
                )
            },
            confirmButton = { TextButton(onClick = { confirmer = false; modele.deconnecter() }) { Text("Se déconnecter") } },
            dismissButton = { TextButton(onClick = { confirmer = false }) { Text("Annuler") } },
        )
    }
}

/** Une porte vers un écran du bénévole. `attention` : quelque chose y attend la personne. */
@Composable
private fun Entree(titre: String, detail: String, attention: Boolean = false, surClic: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = surClic).padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(titre, style = MaterialTheme.typography.bodyLarge)
            Text(detail, style = MaterialTheme.typography.bodySmall, color = if (attention) Attente else MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun LigneAction(action: ActionEnAttente, surReessai: () -> Unit, surEcart: () -> Unit) {
    val refusee = action.etat == EtatAction.REFUSEE
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 10.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(action.libelle, style = MaterialTheme.typography.bodyLarge)
            Text(
                if (refusee) "Refusé : ${action.erreur ?: "sans motif"}"
                else if (action.accuseRadio && fr.assistacrise.mobile.domaine.resteApresAccuseRadio(action)) "Reçu par le serveur (radio) · la photo partira avec le réseau"
                else if (action.accuseRadio) "Reçu par le serveur (radio) · sera confirmé au retour du réseau"
                else if (action.parRadio) "Parti par la radio à ${heure(if (action.radioLe > 0) action.radioLe else action.creeLe)}" +
                    (if (action.emissionsRadio > 1) " (${action.emissionsRadio} émissions)" else "") + " · attend le réseau pour le serveur"
                else "Déclaré à ${heure(action.creeLe)}" + if (action.tentatives > 0) " · ${action.tentatives} essai(s)" else "",
                style = MaterialTheme.typography.bodySmall,
                color = if (refusee) Refus else Attente,
            )
        }
        // Un refus n'est pas toujours définitif (droit rendu, session rouverte) : on peut le rejouer.
        if (refusee) TextButton(onClick = surReessai) { Text("Réessayer") }
        TextButton(onClick = surEcart) { Text(if (refusee) "Écarter" else "Annuler") }
    }
}

private fun heure(instant: Long): String = SimpleDateFormat("HH:mm", Locale.FRANCE).format(Date(instant))


/** Le dernier plantage de l'application (02/12/2026) : à copier pour le signaler, puis effacer. */
@Composable
private fun SectionPlantage(modele: ModeleApplication) {
    val contexte = androidx.compose.ui.platform.LocalContext.current
    val app = contexte.applicationContext as fr.assistacrise.mobile.Application
    var trace by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(app.dernierPlantage()) }
    val t = trace ?: return
    androidx.compose.material3.Card(
        colors = androidx.compose.material3.CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
        modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
    ) {
        androidx.compose.foundation.layout.Column(Modifier.padding(12.dp)) {
            Text("L'application s'est fermée sur une erreur", style = MaterialTheme.typography.titleSmall)
            Text(t.lineSequence().take(3).joinToString("\n"), style = MaterialTheme.typography.bodySmall, maxLines = 6)
            androidx.compose.foundation.layout.Row {
                TextButton(onClick = {
                    val presse = contexte.getSystemService(android.content.ClipboardManager::class.java)
                    presse?.setPrimaryClip(android.content.ClipData.newPlainText("Plantage", t))
                }) { Text("Copier l'erreur") }
                TextButton(onClick = {
                    runCatching {
                        contexte.startActivity(android.content.Intent.createChooser(
                            android.content.Intent(android.content.Intent.ACTION_SEND).setType("text/plain")
                                .putExtra(android.content.Intent.EXTRA_TEXT, t), "Envoyer l'erreur")
                            .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                    }
                }) { Text("Partager") }
                TextButton(onClick = { app.oublierLePlantage(); trace = null }) { Text("Effacer") }
            }
        }
    }
}
