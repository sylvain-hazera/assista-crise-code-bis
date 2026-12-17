package fr.assistacrise.mobile

import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.layout.fillMaxWidth
import android.Manifest
import android.content.Intent
import android.net.Uri
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import fr.assistacrise.mobile.ui.DialogueMiseAJour
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.foundation.layout.size
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import fr.assistacrise.mobile.ui.BarreDuBas
import fr.assistacrise.mobile.domaine.Mode
import fr.assistacrise.mobile.ui.EcranAide
import fr.assistacrise.mobile.ui.EcranCarte
import fr.assistacrise.mobile.ui.EcranDegats
import fr.assistacrise.mobile.ui.EcranDepot
import fr.assistacrise.mobile.ui.EcranDisponibilites
import fr.assistacrise.mobile.ui.EcranDossier
import fr.assistacrise.mobile.ui.EcranMobilisations
import fr.assistacrise.mobile.ui.EcranMonCompte
import fr.assistacrise.mobile.ui.EcranScanner
import fr.assistacrise.mobile.ui.EcranVerdict
import fr.assistacrise.mobile.ui.EcranFiche
import fr.assistacrise.mobile.ui.EcranInterventions
import fr.assistacrise.mobile.ui.EcranNotification
import fr.assistacrise.mobile.ui.EcranNotifications
import fr.assistacrise.mobile.ui.EcranCompte
import fr.assistacrise.mobile.ui.EcranEquipes
import fr.assistacrise.mobile.ui.EcranMessagerie
import fr.assistacrise.mobile.ui.EcranConnexion
import fr.assistacrise.mobile.ui.EcranInscription
import fr.assistacrise.mobile.ui.EcranMissions
import fr.assistacrise.mobile.ui.ThemeApplication

class MainActivity : ComponentActivity() {
    /** La notification du système qu'on vient de toucher, à ouvrir dès que l'écran est prêt. */
    private var alerteTouchee by mutableStateOf<Pair<String?, String?>?>(null)

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        lireAlerte(intent)
    }

    /** L'adresse d'un QR code de mobilisation, passée par l'appareil photo du téléphone. */
    private var adresseRecue by mutableStateOf<String?>(null)

    private fun lireAlerte(intent: Intent?) {
        if (intent?.action == Intent.ACTION_VIEW) { intent.dataString?.let { adresseRecue = it }; intent.data = null; return }
        val cible = intent?.getStringExtra(Alertes.EXTRA_CIBLE) ?: return
        alerteTouchee = intent.getStringExtra(Alertes.EXTRA_GENRE) to cible
        // Lue une fois : une rotation d'écran ne doit pas rouvrir la même chose.
        intent.removeExtra(Alertes.EXTRA_CIBLE)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) lireAlerte(intent)
        enableEdgeToEdge()
        setContent {
            ThemeApplication {
                val modele: ModeleApplication = viewModel(factory = ModeleApplication.Fabrique)
                val compte by modele.compte.collectAsStateWithLifecycle()
                val bandeau = remember { SnackbarHostState() }

                LifecycleResumeEffect(Unit) {
                    modele.auPremierPlan()
                    onPauseOrDispose { modele.enArrierePlan() }
                }

                LaunchedEffect(alerteTouchee, modele.pret) {
                    val alerte = alerteTouchee
                    if (alerte != null && modele.pret) { modele.ouvrirDepuisAlerte(alerte.first, alerte.second); alerteTouchee = null }
                }

                LaunchedEffect(adresseRecue, modele.pret) {
                    val adresse = adresseRecue
                    if (adresse != null && modele.pret) { modele.qrLu(adresse); adresseRecue = null }
                }

                // Android 13 et suivants : sans cet accord, rien ne sonne. On le demande une fois,
                // à la première ouverture connectée — pas avant que la personne sache pourquoi.
                val demandeNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { modele.auPremierPlan() }
                LaunchedEffect(compte?.id) {
                    if (compte != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                        checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                    ) demandeNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                }

                LaunchedEffect(modele.message) {
                    modele.message?.let { bandeau.showSnackbar(it); modele.messageLu() }
                }

                // Une version plus récente est publiée sur le site : on le dit, sans jamais
                // bloquer l'application (elle doit rester utilisable sans réseau ni mise à jour).
                modele.miseAJour?.let { proposee ->
                    DialogueMiseAJour(proposee, onMettreAJour = {
                        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(proposee.adresse))) }
                        modele.miseAJourLancee()
                    }, onPlusTard = modele::reporterLaMiseAJour)
                }

                // L'écran affiché découle du compte, pas l'inverse : une session qui expire
                // ramène à la connexion sans que personne n'ait à y penser.
                val mesEquipes by modele.equipes.collectAsStateWithLifecycle()
                val intervenant = compte?.mode == Mode.INTERVENANT || mesEquipes.isNotEmpty()
                val ecran = when {
                    // Lire un QR code de mobilisation ne demande pas de compte.
                    compte == null && modele.ecran in setOf(Ecran.INSCRIPTION, Ecran.SCANNER, Ecran.VERDICT) -> modele.ecran
                    compte == null -> Ecran.CONNEXION
                    // Mode citoyen : rien de l'intervenant n'est visible (dossier § 13).
                    !intervenant && modele.ecran !in setOf(Ecran.AIDE, Ecran.DEPOT, Ecran.COMPTE, Ecran.NOTIFICATIONS, Ecran.NOTIFICATION, Ecran.DISPONIBILITES, Ecran.FICHE, Ecran.SCANNER, Ecran.VERDICT, Ecran.MOBILISATIONS, Ecran.MON_COMPTE, Ecran.MANIFESTATIONS, Ecran.RELEVE, Ecran.VEHICULES, Ecran.RADIOS) -> Ecran.AIDE
                    modele.ecran == Ecran.CONNEXION || modele.ecran == Ecran.INSCRIPTION -> if (Poste.pilotage) Ecran.PILOTAGE else Ecran.MISSIONS
                    // APK pilotage (01/12/2026) : son accueil est le pilotage, pas les missions.
                    Poste.pilotage && modele.ecran == Ecran.MISSIONS -> Ecran.PILOTAGE
                    else -> modele.ecran
                }
                BackHandler(enabled = ecran == Ecran.INSCRIPTION) { modele.aller(Ecran.CONNEXION) }
                BackHandler(enabled = ecran == Ecran.MESSAGERIE) { modele.aller(Ecran.EQUIPES) }
                BackHandler(enabled = ecran == Ecran.DEPOT) { modele.fermerDepot() }
                BackHandler(enabled = ecran == Ecran.DOSSIER) { modele.fermerDossier() }
                BackHandler(enabled = ecran == Ecran.DEGATS) { modele.aller(Ecran.MISSIONS) }
                BackHandler(enabled = ecran == Ecran.ANIMAUX) { modele.aller(Ecran.MISSIONS) }
                BackHandler(enabled = ecran in setOf(Ecran.SCANNER, Ecran.VERDICT, Ecran.MOBILISATIONS)) { modele.fermerScanner() }
                BackHandler(enabled = ecran == Ecran.VEHICULES) { modele.fermerVehicule() }
                BackHandler(enabled = ecran == Ecran.RADIOS) { modele.fermerRadio() }
                BackHandler(enabled = ecran in setOf(Ecran.NOTIFICATIONS, Ecran.FICHE, Ecran.INTERVENTIONS, Ecran.MON_COMPTE, Ecran.PREPARER_RADIO, Ecran.MANIFESTATIONS, Ecran.RELEVE)) { modele.aller(Ecran.COMPTE) }
                BackHandler(enabled = ecran == Ecran.NOTIFICATION) { modele.ouvrirNotifications() }
                // Le triangle du téléphone fait comme la flèche de l'écran (27/11/2026).
                BackHandler(enabled = ecran == Ecran.RADIO_AVANCEE) { modele.aller(Ecran.COMPTE) }
                BackHandler(enabled = ecran == Ecran.VEILLE) { modele.fermerVeille() }
                BackHandler(enabled = ecran == Ecran.RADIO_CONVERSATION) { modele.fermerConversationRadio() }
                BackHandler(enabled = ecran == Ecran.DISPONIBILITES) {
                    val ouverte = modele.notificationOuverte
                    if (ouverte != null && modele.grille.value?.campagne != null) modele.ouvrirNotification(ouverte) else modele.aller(Ecran.COMPTE)
                }
                BackHandler(enabled = ecran in setOf(Ecran.EQUIPES, Ecran.CARTE, Ecran.COMPTE, Ecran.MAIN_COURANTE, Ecran.CRISES_PILOTAGE, Ecran.PLAN_COMMUNE) || (ecran == Ecran.AIDE && intervenant)) {
                    modele.aller(if (Poste.pilotage) Ecran.PILOTAGE else if (intervenant) Ecran.MISSIONS else Ecran.AIDE)
                }

                // APK pilotage en ligne (02/12/2026) : une seule barre en bas, celle de la page
                // /pilotage, qui ouvre aussi les écrans natifs ; la page reste vivante derrière eux.
                val lienPoste by modele.lien.collectAsStateWithLifecycle()
                val pageEnLigne = Poste.pilotage && compte?.peutPiloterLesMissions == true &&
                    lienPoste == fr.assistacrise.mobile.domaine.EtatLien.INTERNET
                // Page d'avant le 02/12/2026 (sans entrées natives) : la barre de l'application reste.
                val barrePage = pageEnLigne && modele.barreDeLaPage
                Scaffold(
                    topBar = {
                        // Le premier bandeau visible prend la marge de la barre d'état ; le second
                        // ne la reprend pas (23/11/2026).
                        val surSatellite = modele.etatServeur.collectAsStateWithLifecycle().value ==
                            fr.assistacrise.mobile.donnees.BasculeServeur.Etat.SATELLITE
                        val enFormation = modele.zone.collectAsStateWithLifecycle().value == fr.assistacrise.mobile.donnees.Session.DEMO
                        androidx.compose.foundation.layout.Column {
                            fr.assistacrise.mobile.ui.BandeauSatellite(modele)
                            // APK pilotage, onglet Pilotage : une seule ligne d'état (lien, formation,
                            // passerelle) au lieu de deux bandeaux ; la page web a déjà le sien (02/12/2026).
                            val ligneEtat = Poste.pilotage && compte?.peutPiloterLesMissions == true && (ecran == Ecran.PILOTAGE || barrePage)
                            Box(if (surSatellite) Modifier.consumeWindowInsets(WindowInsets.safeDrawing) else Modifier) {
                                if (ligneEtat) fr.assistacrise.mobile.ui.BandeauPasserelle(modele)
                                else fr.assistacrise.mobile.ui.BandeauFormation(modele)
                            }
                            // Sans bandeau, la barre du haut était vide et ne réservait plus la
                            // place de la barre d'état : titres et boutons passaient sous l'heure
                            // et les icônes (écran Carte, 23/11/2026).
                            if (!surSatellite && !enFormation && !ligneEtat) {
                                androidx.compose.foundation.layout.Spacer(
                                    Modifier.fillMaxWidth().windowInsetsTopHeight(WindowInsets.safeDrawing))
                            }
                            if (barrePage && ecran != Ecran.PILOTAGE && ecran !in ECRANS_SANS_BARRE) {
                                fr.assistacrise.mobile.ui.BarreRetourPilotage { modele.aller(Ecran.PILOTAGE) }
                            }
                        }
                    },
                    snackbarHost = { SnackbarHost(bandeau) },
                    bottomBar = {
                        val messages by modele.totalMessages.collectAsStateWithLifecycle()
                        if (compte != null && modele.pret && ecran !in ECRANS_SANS_BARRE && !barrePage) {
                            if (Poste.pilotage) fr.assistacrise.mobile.ui.BarrePilotage(ecran, modele.nonVues, modele::aller, messages.messages, messages.mentions)
                            else BarreDuBas(ecran, intervenant, modele.nonVues, modele::aller, messages.messages, messages.mentions)
                        }
                    },
                ) { marges ->
                    // Le central ne répond pas : recherche du satellite, ou adresse demandée.
                    fr.assistacrise.mobile.ui.DialogueSatellite(modele)
                    Box(Modifier.fillMaxSize().padding(marges)) {
                        // La page /pilotage n'est pas rechargée à chaque aller-retour vers la radio
                        // ou le compte : elle reste composée, réduite à rien quand un autre écran s'affiche.
                        if (modele.pret && pageEnLigne) {
                            // Rendue invisible, pas réduite : une WebView réduite à 0 dp continuait de se
                            // dessiner par-dessus Radio, Compte et Main courante (02/12/2026).
                            fr.assistacrise.mobile.ui.EcranPilotage(modele, visible = ecran == Ecran.PILOTAGE)
                        }
                        when {
                            !modele.pret -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                            ecran == Ecran.CONNEXION -> EcranConnexion(modele)
                            // APK pilotage : réservée aux rôles institutionnels, comme /pilotage.
                            Poste.pilotage && compte?.peutPiloterLesMissions == false -> fr.assistacrise.mobile.ui.PilotageRefuse(modele)
                            ecran == Ecran.PILOTAGE -> if (!pageEnLigne) fr.assistacrise.mobile.ui.EcranPilotage(modele)
                            ecran == Ecran.MAIN_COURANTE -> fr.assistacrise.mobile.ui.EcranMainCourante(modele)
                            ecran == Ecran.CRISES_PILOTAGE -> fr.assistacrise.mobile.ui.EcranCrisesPilotage(modele)
                            ecran == Ecran.PLAN_COMMUNE -> fr.assistacrise.mobile.ui.EcranPlanCommune(modele)
                            ecran == Ecran.INSCRIPTION -> EcranInscription(modele)
                            ecran == Ecran.COMPTE -> EcranCompte(modele, compte!!, intervenant)
                            ecran == Ecran.EQUIPES -> EcranEquipes(modele)
                            ecran == Ecran.MESSAGERIE -> EcranMessagerie(modele)
                            ecran == Ecran.CARTE -> EcranCarte(modele)
                            ecran == Ecran.DEGATS -> EcranDegats(modele)
                            ecran == Ecran.ANIMAUX -> fr.assistacrise.mobile.ui.EcranAnimaux(modele)
                            ecran == Ecran.AIDE -> EcranAide(modele)
                            ecran == Ecran.DEPOT -> EcranDepot(modele, compte!!)
                            ecran == Ecran.NOTIFICATIONS -> EcranNotifications(modele)
                            ecran == Ecran.NOTIFICATION -> EcranNotification(modele)
                            ecran == Ecran.DISPONIBILITES -> EcranDisponibilites(modele)
                            ecran == Ecran.FICHE -> EcranFiche(modele)
                            ecran == Ecran.INTERVENTIONS -> EcranInterventions(modele)
                            ecran == Ecran.DOSSIER -> EcranDossier(modele)
                            ecran == Ecran.SCANNER -> EcranScanner(modele)
                            ecran == Ecran.VERDICT -> EcranVerdict(modele)
                            ecran == Ecran.MOBILISATIONS -> EcranMobilisations(modele)
                            ecran == Ecran.MON_COMPTE -> EcranMonCompte(modele, compte!!)
                            ecran == Ecran.RADIO_AVANCEE -> fr.assistacrise.mobile.ui.EcranRadioAvancee(modele)
                            ecran == Ecran.RADIO_CONVERSATION -> fr.assistacrise.mobile.ui.EcranConversationRadio(modele)
                            ecran == Ecran.PREPARER_RADIO -> fr.assistacrise.mobile.ui.EcranPreparerRadio(modele)
                            ecran == Ecran.MANIFESTATIONS -> fr.assistacrise.mobile.ui.EcranManifestations(modele)
                            ecran == Ecran.VEHICULES -> fr.assistacrise.mobile.ui.EcranVehicules(modele)
                            ecran == Ecran.RADIOS -> fr.assistacrise.mobile.ui.EcranRadios(modele)
                            ecran == Ecran.RELEVE -> fr.assistacrise.mobile.ui.EcranReleve(modele)
                            ecran == Ecran.VEILLE -> fr.assistacrise.mobile.ui.EcranVeille(modele)
                            else -> EcranMissions(modele, compte!!)
                        }
                    }
                }
            }
        }
    }
}

/** Les écrans qu'on ouvre depuis un autre : ils ont leur flèche de retour, pas la barre. */
private val ECRANS_SANS_BARRE = setOf(
    Ecran.MESSAGERIE, Ecran.DEPOT, Ecran.NOTIFICATIONS, Ecran.NOTIFICATION, Ecran.DISPONIBILITES, Ecran.FICHE, Ecran.INTERVENTIONS, Ecran.DOSSIER,
    Ecran.SCANNER, Ecran.VERDICT, Ecran.MOBILISATIONS, Ecran.MON_COMPTE, Ecran.RADIO_AVANCEE, Ecran.RADIO_CONVERSATION,
    Ecran.MANIFESTATIONS, Ecran.VEILLE, Ecran.RELEVE, Ecran.VEHICULES, Ecran.RADIOS,
)
