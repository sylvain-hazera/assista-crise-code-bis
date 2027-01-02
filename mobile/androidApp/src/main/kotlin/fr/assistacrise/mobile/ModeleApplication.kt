package fr.assistacrise.mobile

import fr.assistacrise.mobile.domaine.PreferencesAlertes
import fr.assistacrise.mobile.domaine.TypeMessageTerrain
import fr.assistacrise.mobile.domaine.Constat
import fr.assistacrise.mobile.donnees.DepotDegats
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import fr.assistacrise.mobile.domaine.AbonnementAlerte
import fr.assistacrise.mobile.domaine.Collectivite
import fr.assistacrise.mobile.domaine.Alerte
import fr.assistacrise.mobile.domaine.Creneau
import fr.assistacrise.mobile.domaine.Crise
import fr.assistacrise.mobile.domaine.Dossier
import fr.assistacrise.mobile.domaine.Etape
import fr.assistacrise.mobile.domaine.Fiche
import fr.assistacrise.mobile.domaine.Notification
import fr.assistacrise.mobile.domaine.Profil
import fr.assistacrise.mobile.domaine.validerMotDePasse
import fr.assistacrise.mobile.domaine.Depot
import fr.assistacrise.mobile.domaine.Equipe
import fr.assistacrise.mobile.domaine.GenreDepot
import fr.assistacrise.mobile.domaine.validerDepot
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.Inscription
import fr.assistacrise.mobile.domaine.Mission
import fr.assistacrise.mobile.domaine.Verdict
import fr.assistacrise.mobile.domaine.jetonDeMobilisation
import fr.assistacrise.mobile.domaine.MissionAffichee
import fr.assistacrise.mobile.domaine.MotifArret
import fr.assistacrise.mobile.domaine.PositionMembre
import fr.assistacrise.mobile.domaine.Releve
import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.StatutMission
import fr.assistacrise.mobile.domaine.superposerLaFile
import fr.assistacrise.mobile.domaine.validerInscription
import fr.assistacrise.mobile.donnees.Reponse
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Un formulaire en cours : envoi, erreur générale, erreurs par champ (clés de l'API). */
data class EtatFormulaire(
    val enCours: Boolean = false,
    val erreur: String? = null,
    val champs: Map<String, String> = emptyMap(),
)

/** Où en est la connexion. Le code n'est demandé qu'aux comptes qui en ont un. */
enum class EtapeConnexion { ADRESSE, CODE, MOT_DE_PASSE }

enum class Ecran {
    CONNEXION, INSCRIPTION, MISSIONS, EQUIPES, MESSAGERIE, CARTE, AIDE, DEPOT, COMPTE,
    /** APK pilotage (01/12/2026) : le pilotage (page web, ou situation hors ligne) et la main courante. */
    PILOTAGE, MAIN_COURANTE,
    /** APK pilotage (03/12/2026) : crises à proximité, créer, rejoindre, rattacher. */
    CRISES_PILOTAGE,
    /** APK pilotage (04/12/2026) : le plan de la commune, gardé hors ligne dans le coffre. */
    PLAN_COMMUNE,
    NOTIFICATIONS, NOTIFICATION, DISPONIBILITES, FICHE, INTERVENTIONS, DOSSIER,
    SCANNER, VERDICT, MOBILISATIONS, MON_COMPTE, DEGATS, RADIO_AVANCEE, RADIO_CONVERSATION, PREPARER_RADIO,
    MANIFESTATIONS, VEILLE, RELEVE,
    /** Le parc de véhicules de mes associations et le contrôle avant départ (16/12/2026). */
    VEHICULES,
    /** Animaux d'élevage (12/12/2026) : signaler, et mes transferts. */
    ANIMAUX,
    /** Ma radio et mes canaux ; la fiche d'un matériel ouverte par son QR (17/12/2026). */
    RADIOS,
}

/** Les périodes proposées par « Mon relevé » dans l'application (28/11/2026). */
enum class PeriodeReleve(val libelle: String) { TRENTE_JOURS("30 derniers jours"), CE_MOIS("Ce mois-ci"), MOIS_DERNIER("Le mois dernier"), CETTE_ANNEE("Cette année") }

/** Clé d'un point de repère Meshtastic sur la carte (28/11/2026). */
const val PREFIXE_REPERE = "repere:"

private const val SANS_RESEAU_ENGAGEMENT =
    "Sans réseau, rien n'est parti : réessayez dès que possible, ou complétez ensuite Mon relevé sur le site."

class ModeleApplication(private val app: Application) : ViewModel() {

    val compte = app.session.compte
    val lien = app.lien.etat

    // --- APK pilotage (01/12/2026) ---------------------------------------------------------
    val postePilotage get() = app.postePilotage
    val posteHorsLigne get() = app.posteHorsLigne
    val crisesPilotage get() = app.crisesPilotage
    /** Position de la tablette (dernière connue), pour les crises à proximité. */
    fun positionDuPoste(): Pair<Double, Double>? = dernierePosition()
    val fileActions get() = app.file.actions
    /** La page /pilotage du serveur joint : le central, ou le satellite du site. */
    fun urlPilotage(): String = (app.serveur.satellite.value?.url?.trimEnd('/') ?: BuildConfig.URL_SITE.trimEnd('/'))
    fun jetonsPourPage(): Pair<String, String>? = app.session.jetonsPourPage()
    fun ecrireMainCourante(texte: String, categorie: String) = viewModelScope.launch {
        if (app.posteHorsLigne.ecrire(texte, origine = "poste de pilotage", categorie = categorie) == null) {
            message = "Choisissez d'abord la crise du poste (onglet Pilotage)."
        } else if (app.lien.etat.value == fr.assistacrise.mobile.domaine.EtatLien.INTERNET) {
            app.synchro.envoyerLaFile()
        }
    }
    fun choisirCrisePoste(id: String, nom: String) = viewModelScope.launch { app.postePilotage.choisirCrise(id, nom) }
    /** La file affichée : sans les messages radio entendus en attente de remise au serveur, qui
     * ne sont pas des envois de la personne (ils partent seuls, 23/11/2026). */
    val file: StateFlow<List<fr.assistacrise.mobile.domaine.ActionEnAttente>> = app.file.actions
        .map { l -> l.filter { it.genre != fr.assistacrise.mobile.domaine.ActionEnAttente.GENRE_ENTENDU_RADIO } }
        .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())
    val equipes = app.equipes.equipes

    // --- Non-lus et mentions de la messagerie d'équipe (23/11/2026) ---------------------------
    // « Le petit chiffre sur l'enveloppe, puis le moyen (chat, Meshtastic, MeshCore), puis le
    // canal. » Ce qu'on a lu, équipe par équipe : un horodatage, rien de personnel.
    private val lecturesEquipes = app.getSharedPreferences("lectures-equipes", android.content.Context.MODE_PRIVATE)
    private val _luesEquipes = MutableStateFlow(lecturesEquipes.all.mapNotNull { (k, v) -> (v as? Long)?.let { k to it } }.toMap())

    data class NonLus(val messages: Int = 0, val mentions: Int = 0)

    /** Par équipe : messages non lus (hors les miens), et parmi eux ceux qui me mentionnent. Une
     * équipe jamais ouverte sur ce téléphone part de zéro (pas tout l'historique d'un coup). */
    val nonLusEquipes: StateFlow<Map<String, NonLus>> = combine(app.equipes.fils, _luesEquipes) { fils, lues ->
        val noms = app.mesNoms()
        fils.mapValues { (id, fil) ->
            val depuis = lues[id] ?: return@mapValues NonLus()
            val nouveaux = fil.filter { !it.moi && it.horodatage > depuis }
            NonLus(nouveaux.size, nouveaux.count { fr.assistacrise.mobile.domaine.Mentions.mentionne(it.texte, noms) })
        }
    }.stateIn(viewModelScope, SharingStarted.Eagerly, emptyMap())

    init {
        // Le point de départ d'une équipe jamais ouverte ici : son dernier message connu.
        viewModelScope.launch {
            app.equipes.fils.collect { fils ->
                val manquantes = fils.filterKeys { it !in _luesEquipes.value }
                if (manquantes.isNotEmpty()) {
                    val depart = manquantes.mapValues { (_, fil) -> fil.maxOfOrNull { it.horodatage } ?: System.currentTimeMillis() }
                    lecturesEquipes.edit().apply { depart.forEach { (k, v) -> putLong(k, v) } }.apply()
                    _luesEquipes.value = _luesEquipes.value + depart
                }
            }
        }
    }

    /** L'équipe est lue jusqu'à son dernier message. */
    fun marquerEquipeLue(id: String) {
        val dernier = app.equipes.fils.value[id]?.maxOfOrNull { it.horodatage } ?: System.currentTimeMillis()
        val t = maxOf(dernier, _luesEquipes.value[id] ?: 0L)
        lecturesEquipes.edit().putLong(id, t).apply()
        _luesEquipes.value = _luesEquipes.value + (id to t)
    }

    val mentionsRadio = app.messagerieRadio.mentions

    /** Le chiffre de l'enveloppe : tout ce qui n'est pas lu (équipes et radio), et les mentions. */
    val totalMessages: StateFlow<NonLus> = combine(nonLusEquipes, app.messagerieRadio.nonLus, app.messagerieRadio.mentions) { eq, radio, men ->
        NonLus(eq.values.sumOf { it.messages } + radio.values.sum(), eq.values.sumOf { it.mentions } + men.values.sum())
    }.stateIn(viewModelScope, SharingStarted.Eagerly, NonLus())
    val fils = app.equipes.fils
    val suivi = app.suivi.etat
    /** Les deux liaisons radio (23/11/2026) : Meshtastic puis MeshCore. */
    val radios = app.radio.etats
    val radiosTrouvees = app.radio.trouvees
    val rechercheRadio = app.radio.recherche
    val erreurRechercheRadio = app.radio.erreurRecherche
    val crises = app.citoyen.crises
    val informations = app.citoyen.informations
    val typesDemande = app.citoyen.typesDemande
    val typesInformation = app.citoyen.typesInformation
    val notifications = app.notifications.notifications
    val grille = app.benevole.grille
    val fiche = app.benevole.fiche
    val titres = app.benevole.titres
    val dossiers = app.benevole.dossiers
    val typesOffre = app.citoyen.typesOffre
    val mobilisations = app.benevole.mobilisations
    val catalogue = app.benevole.catalogue
    val catalogueCompetences = app.benevole.competences
    val commentaires = app.dossiers.commentaires
    val photos = app.dossiers.photos
    val consignesAcces = app.dossiers.consignes
    /** La SITAC des crises du périmètre, lecture seule (01/01/2027). */
    val situations = app.carteTerrain.situations
    val missions: StateFlow<List<MissionAffichee>> =
        combine(app.depot.missions, app.file.actions, ::superposerLaFile)
            .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    /** Faux tant que la session du lancement précédent n'a pas été relue du disque. */
    var pret by mutableStateOf(false); private set
    var ecran by mutableStateOf(Ecran.CONNEXION); private set
    var connexion by mutableStateOf(EtatFormulaire()); private set
    var etapeConnexion by mutableStateOf(EtapeConnexion.ADRESSE); private set
    /** Preuve que le code de sécurité a été donné, à joindre au mot de passe (cinq minutes). */
    private var jetonEtape = ""
    var inscription by mutableStateOf(EtatFormulaire()); private set
    var synchronisation by mutableStateOf(false); private set

    /** L'équipe dont la messagerie est ouverte. */
    var equipeOuverte by mutableStateOf<String?>(null); private set
    var positions by mutableStateOf<List<PositionMembre>>(emptyList()); private set

    /** Le dépôt en cours de saisie : quel geste, sur quelle crise. */
    var depotOuvert by mutableStateOf<Pair<GenreDepot, Crise>?>(null); private set
    var depot by mutableStateOf(EtatFormulaire()); private set

    /** Combien de notifications je n'ai pas encore eues sous les yeux : la pastille. */
    var nonVues by mutableStateOf(0); private set
    var notificationOuverte by mutableStateOf<String?>(null); private set

    /** Un écran du bénévole attend le serveur (grille, fiche, dossiers). */
    var chargement by mutableStateOf(false); private set
    /** Le serveur n'a pas répondu à cet écran : ce qu'il montre date, ou manque. */
    var horsLigne by mutableStateOf(false); private set
    /** La case de la grille en cours d'envoi (`date|créneau`) : elle seule est désactivée. */
    var caseEnCours by mutableStateOf<String?>(null); private set
    var formulaireFiche by mutableStateOf(EtatFormulaire()); private set

    /** Le dossier ouvert, et l'écran d'où on y est venu (pour y revenir). */
    var dossierOuvert by mutableStateOf<String?>(null); private set
    var retourDuDossier by mutableStateOf(Ecran.MISSIONS); private set
    /** Une photo est en cours de préparation (réduction, position, empreinte). */
    var photoEnCours by mutableStateOf(false); private set
    /** Vignettes déjà chargées, par identifiant de photo ou clé de photo en attente. En mémoire seulement. */
    val vignettes = mutableStateMapOf<String, ImageBitmap>()
    /** Le lieu touché sur la carte, pour le dépôt en cours. `null` : la position du moment. */
    var lieuChoisi by mutableStateOf<Releve?>(null); private set
    var retourDuDepot by mutableStateOf(Ecran.AIDE); private set

    /** Le verdict du dernier QR code lu. `null` : pas de réponse du serveur — on ne sait pas. */
    var verdict by mutableStateOf<Verdict?>(null); private set
    var verificationEnCours by mutableStateOf(false); private set
    var erreurScanner by mutableStateOf<String?>(null); private set
    private var retourDuScanner = Ecran.CONNEXION

    /** L'application est-elle à l'écran ? Ce qu'on a sous les yeux ne fait pas sonner. */
    private var visible = false

    /** Message passager, affiché une fois puis effacé par l'écran. */
    var message by mutableStateOf<String?>(null); private set

    private val verrouSynchro = Mutex()
    // Avant le bloc init (24/11/2026) : sa coroutine peut lire le mode radio sans suspendre,
    // pendant la construction, avant les propriétés déclarées plus bas (plantage constaté au
    // démarrage sur l'émulateur).
    private val preferences by lazy { app.getSharedPreferences("radio", android.content.Context.MODE_PRIVATE) }
    var modeRadioAvance by mutableStateOf(false); private set

    init {
        // La sonnette : à l'écran, ce qu'on a sous les yeux ne sonne pas ; une équipe ou une mission
        // qui change peut démarrer ou arrêter le suivi : relève complète.
        app.ecouteSonnette.afficheur = { alerte -> faireSonner(alerte).also { nonVues = app.notifications.nonVues() } }
        // Un coup de sonnette manqué : relève complète, comme à l'ouverture.
        app.ecouteSonnette.surTrou = { synchroniser(force = false, bavard = false) }
        app.ecouteSonnette.surCoup = { coup ->
            if (coup.sujet == "equipes" || coup.sujet == "missions") synchroniser(force = false, bavard = false)
        }
        viewModelScope.launch {
            app.restaurer()
            nonVues = app.notifications.nonVues()
            if (compte.value != null) Alertes.planifierLaVeille(app)
            // Le suivi était actif quand l'application a été fermée : il reprend.
            if (compte.value != null) app.radio.reprendre()
            lireModeRadioAvance()
            // Le suivi était actif, ou une radio est choisie : le service de terrain reprend.
            if (compte.value != null) ServiceTerrain.actualiser(app)
            pret = true
            if (compte.value != null) synchroniser(force = true, bavard = false)
        }
        // Bascule vers le satellite, et retour : l'écran suit, et la personne sait où elle est.
        viewModelScope.launch {
            var precedent = app.bascule.etat.value
            app.bascule.etat.collect { e ->
                if (e == precedent) return@collect
                when (e) {
                    fr.assistacrise.mobile.donnees.BasculeServeur.Etat.SATELLITE -> {
                        message = "Le central ne répond pas : vous êtes sur le satellite « ${app.serveur.satellite.value?.nom ?: "du site"} ». " +
                            "Connectez-vous avec vos identifiants habituels."
                        if (compte.value == null) aller(Ecran.CONNEXION)
                    }
                    fr.assistacrise.mobile.donnees.BasculeServeur.Etat.CENTRAL -> if (precedent == fr.assistacrise.mobile.donnees.BasculeServeur.Etat.SATELLITE) {
                        message = "Le central répond de nouveau : retour au central."
                        if (compte.value != null) { ecran = Ecran.MISSIONS; synchroniser(force = true, bavard = false) }
                    }
                    else -> Unit
                }
                precedent = e
            }
        }
        // Sur le satellite : le central est resondé chaque minute, on y revient dès qu'il répond.
        viewModelScope.launch {
            while (true) {
                delay(60_000)
                runCatching { app.bascule.verifierRetour() }
            }
        }
        viewModelScope.launch {
            app.reseau.present.collect { present ->
                app.lien.reseau(present)
                if (present) verifierLaMiseAJour()
                // Le réseau revient : c'est le moment d'envoyer ce qui attendait.
                if (present && pret && compte.value != null) synchroniser(force = true, bavard = false)
            }
        }
        viewModelScope.launch {
            // Tant que quelque chose attend, on retente au rythme du recul de la file. Sinon
            // on relit simplement le serveur de temps en temps : c'est ainsi qu'un engagement
            // décidé par un cadre arrive jusqu'au téléphone et démarre le suivi.
            // Rythme adaptatif (30/11/2026, RythmeReleve) : toutes les minutes si engagé ou à l'écran
            // pendant une crise, toutes les 5 min pour un téléphone qui dort.
            var tours = 0
            while (true) {
                delay(fr.assistacrise.mobile.domaine.RythmeReleve.TOUR_MS)
                tours++
                if (compte.value == null) continue
                val enAttente = file.value.any { it.etat == EtatAction.EN_ATTENTE }
                val attendus = fr.assistacrise.mobile.domaine.RythmeReleve.tours(
                    enAttente = enAttente, enDoute = app.lien.enDoute, aLEcran = visible,
                    engage = app.suivi.etat.value.actif,
                    criseOuverte = app.carteTerrain.perimetre.value.crises.isNotEmpty(),
                    sonnette = app.ecouteSonnette.ouverte.value,
                )
                // Un échec isolé laisse un doute : on le lève tout de suite, sans attendre le tour normal.
                if (tours >= attendus) { tours = 0; synchroniser(force = app.lien.enDoute, bavard = false) }
            }
        }
    }

    // --- Préparer la radio : emplacements d'urgence 5-6-7 (25/11/2026) --------------------------

    val preparation by lazy { PreparationRadio(app.magasin) }
    var planUrgence by mutableStateOf<fr.assistacrise.mobile.domaine.PlanUrgenceServeur?>(null); private set
    var propositions by mutableStateOf<List<fr.assistacrise.mobile.domaine.Proposition>>(emptyList()); private set
    var protocolePreparation by mutableStateOf<fr.assistacrise.mobile.lien.Protocole?>(null); private set
    /** Nœud dédié d'équipe : écrit sans sauvegarde, puis enregistré auprès du serveur. */
    var preparationDedie by mutableStateOf(false); private set
    var preparationEnCours by mutableStateOf(false); private set
    /** Plan pris sans réseau (dernier reçu ou plan local) : l'écran le dit. */
    var planHorsLigne by mutableStateOf(false); private set
    private var choixEmplacements = emptyMap<String, Int>()

    /** L'équipe pour laquelle on prépare : celle engagée sur une crise, sinon la première. */
    fun equipePourLaRadio(): Equipe? = equipes.value.firstOrNull { it.canalCrise != null } ?: equipes.value.firstOrNull()

    fun ouvrirPreparation(protocole: fr.assistacrise.mobile.lien.Protocole, dedie: Boolean = false, equipe: Equipe? = equipePourLaRadio()) {
        if (equipe == null) { message = "Il faut faire partie d'une équipe pour préparer la radio."; return }
        protocolePreparation = protocole
        preparationDedie = dedie
        choixEmplacements = emptyMap()
        planUrgence = null
        planHorsLigne = false
        propositions = emptyList()
        aller(Ecran.PREPARER_RADIO)
        viewModelScope.launch {
            preparationEnCours = true
            try {
                // Sans réseau (04/12/2026) : le dernier plan reçu, sinon le plan local (alertes crises,
                // canaux ouverts de l'équipe et de sa crise) : la radio se prépare aussi sur le terrain.
                when (val r = app.api.planUrgence(equipe.id)) {
                    is Reponse.Ok -> { planUrgence = r.valeur; preparation.garderPlan(r.valeur) }
                    is Reponse.Refus -> { message = "Plan refusé : ${r.message}"; return@launch }
                    is Reponse.Injoignable -> {
                        planUrgence = preparation.dernierPlan(equipe.id)
                            ?: fr.assistacrise.mobile.domaine.PlanUrgence.planLocal(equipe)
                        planHorsLigne = true
                    }
                }
                preparation.relire(app.radio.pour(protocole))
                recalculerPropositions()
            } finally { preparationEnCours = false }
        }
    }

    private fun recalculerPropositions() {
        val p = protocolePreparation ?: return
        val plan = planUrgence ?: return
        val pilote = app.radio.pour(p).piloteCourant ?: return
        val meshcore = p == fr.assistacrise.mobile.lien.Protocole.MESHCORE
        propositions = fr.assistacrise.mobile.domaine.PlanUrgence.proposer(
            if (meshcore) plan.meshcore else plan.meshtastic, preparation.table(pilote), meshcore, choixEmplacements, preparation.total(pilote))
    }

    /** La table des canaux de la radio en préparation (noms, pour le choix des emplacements). */
    fun tableRadio(): List<fr.assistacrise.mobile.domaine.CanalComplet> =
        protocolePreparation?.let { app.radio.pour(it).piloteCourant }?.let(preparation::table) ?: emptyList()

    fun totalEmplacements(): Int = protocolePreparation?.let { app.radio.pour(it).piloteCourant }?.let(preparation::total) ?: 8

    fun choisirEmplacement(role: String, index: Int) {
        choixEmplacements = choixEmplacements + (role to index)
        recalculerPropositions()
    }

    fun erreurPreparation(): String? = fr.assistacrise.mobile.domaine.PlanUrgence.erreur(propositions, totalEmplacements())

    fun validerPreparation() {
        val p = protocolePreparation ?: return
        val plan = planUrgence ?: return
        viewModelScope.launch {
            preparationEnCours = true
            try {
                val liaison = app.radio.pour(p)
                message = preparation.appliquer(liaison, plan, propositions, sauvegarder = !preparationDedie)
                if (preparationDedie) {
                    val pilote = liaison.piloteCourant
                    val id = pilote?.let(preparation::identite)
                    if (id != null) {
                        val nom = liaison.etat.value.nom ?: ""
                        val r = app.api.noeudDedieConfigure(plan.equipe, p.name, id, nom, plan.version)
                        if (r !is Reponse.Ok) message = (message ?: "") + " Le nœud n'a pas pu être enregistré auprès de l'équipe (réseau ?)."
                    }
                }
                recalculerPropositions()
            } finally { preparationEnCours = false }
        }
    }

    /** Le lien de canal Meshtastic (QR code) des canaux d'urgence, pour un boîtier sans notre appli. */
    fun lienCanauxUrgence(): String? = planUrgence?.meshtastic?.takeIf { it.isNotEmpty() }
        ?.let { l -> fr.assistacrise.mobile.domaine.PlanUrgence.lienMeshtastic(l.map { it.nom to it.cleHex }) }

    /** La dernière sauvegarde de la radio connectée sur ce protocole, s'il y en a une. */
    suspend fun derniereSauvegarde(protocole: fr.assistacrise.mobile.lien.Protocole): fr.assistacrise.mobile.domaine.SauvegardeRadio? {
        val pilote = app.radio.pour(protocole).piloteCourant?.takeIf { it.prete } ?: return null
        val id = preparation.identite(pilote) ?: return null
        return preparation.sauvegardes(protocole, id).firstOrNull()
    }

    fun restaurerRadio(protocole: fr.assistacrise.mobile.lien.Protocole, garderEquipe: Boolean) {
        viewModelScope.launch {
            preparationEnCours = true
            try { message = preparation.restaurer(app.radio.pour(protocole), garderEquipe) }
            finally { preparationEnCours = false }
        }
    }

    fun aller(vers: Ecran) {
        ecran = vers
        connexion = EtatFormulaire()
        inscription = EtatFormulaire()
        depot = EtatFormulaire()
    }

    fun messageLu() { message = null }

    /**
     * L'application revient à l'écran. Android a pu l'endormir entre-temps : ce qu'elle
     * affiche date, et ses connexions sont peut-être mortes. On relit tout de suite.
     */
    fun auPremierPlan() {
        visible = true
        app.premierPlan = true
        app.ecouteSonnette.demander(SONNETTE_ECRAN)
        if (pret && compte.value != null) viewModelScope.launch { synchroniser(force = true, bavard = false) }
    }

    fun enArrierePlan() { visible = false; app.premierPlan = false; app.ecouteSonnette.relacher(SONNETTE_ECRAN) }


    // --- Compte --------------------------------------------------------------------------

    /**
     * Connexion en étapes : l'adresse, puis le code de sécurité si le compte est protégé,
     * puis le mot de passe. L'ordre est voulu — tant que le code n'a pas été donné, le
     * serveur ne regarde pas le mot de passe.
     */
    fun continuerLaConnexion(email: String) {
        if (connexion.enCours) return
        if (email.isBlank()) {
            connexion = EtatFormulaire(erreur = "Indiquez votre adresse e-mail.")
            return
        }
        connexion = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            connexion = when (val r = app.api.debutConnexion(email)) {
                is Reponse.Ok -> {
                    etapeConnexion = if (r.valeur) EtapeConnexion.CODE else EtapeConnexion.MOT_DE_PASSE
                    EtatFormulaire()
                }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message)
                is Reponse.Injoignable -> EtatFormulaire(erreur = r.message)
            }
        }
    }

    fun donnerLeCode(email: String, code: String) {
        if (connexion.enCours) return
        if (code.trim().length < 6) {
            connexion = EtatFormulaire(erreur = "Saisissez les 6 chiffres de votre application d'authentification.")
            return
        }
        connexion = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            connexion = when (val r = app.api.verifierCode(email, code)) {
                is Reponse.Ok -> {
                    jetonEtape = r.valeur
                    etapeConnexion = EtapeConnexion.MOT_DE_PASSE
                    EtatFormulaire()
                }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message)
                is Reponse.Injoignable -> EtatFormulaire(erreur = r.message)
            }
        }
    }

    /** Ce que le serveur a répondu à « renvoyer le code » (la même phrase pour toute adresse). */
    var messageEnvoiCode by mutableStateOf<String?>(null); private set

    fun renvoyerLeCode(email: String) {
        if (connexion.enCours) return
        viewModelScope.launch {
            messageEnvoiCode = when (val r = app.api.renvoyerCode(email)) {
                is Reponse.Ok -> r.valeur
                is Reponse.Refus -> r.message
                is Reponse.Injoignable -> r.message
            }
        }
    }

    /** Revenir à l'adresse : ce qui a été donné ensuite est oublié. */
    fun recommencerLaConnexion() {
        jetonEtape = ""
        messageEnvoiCode = null
        etapeConnexion = EtapeConnexion.ADRESSE
        connexion = EtatFormulaire()
    }

    fun connecter(email: String, motDePasse: String) {
        if (connexion.enCours) return
        if (email.isBlank() || motDePasse.isEmpty()) {
            connexion = EtatFormulaire(erreur = "Indiquez votre adresse e-mail et votre mot de passe.")
            return
        }
        connexion = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            connexion = when (val r = app.api.connecter(email, motDePasse, jetonEtape)) {
                is Reponse.Ok -> {
                    // Ce que l'écran gardait en mémoire pour le compte précédent ne sert plus.
                    vignettes.clear(); nonVues = 0; positions = emptyList()
                    jetonEtape = ""
                    etapeConnexion = EtapeConnexion.ADRESSE
                    ouvrir()
                    EtatFormulaire()
                }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message)
                is Reponse.Injoignable -> EtatFormulaire(erreur = r.message)
            }
        }
    }

    fun inscrire(saisie: Inscription) {
        if (inscription.enCours) return
        val erreurs = validerInscription(saisie)
        if (erreurs.isNotEmpty()) {
            inscription = EtatFormulaire(erreur = "Corrigez les champs signalés.", champs = erreurs)
            return
        }
        inscription = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            when (val r = app.api.inscrire(saisie)) {
                is Reponse.Ok -> {
                    // Un compte de particulier est utilisable tout de suite : on connecte
                    // la personne plutôt que de lui faire ressaisir ce qu'elle vient de taper.
                    when (app.api.connecter(saisie.email, saisie.motDePasse)) {
                        is Reponse.Ok -> {
                            ouvrir()
                            message = "Compte créé. Un e-mail de bienvenue vous a été envoyé."
                        }
                        else -> {
                            aller(Ecran.CONNEXION)
                            message = "Compte créé. Consultez vos e-mails, puis connectez-vous."
                        }
                    }
                    inscription = EtatFormulaire()
                }
                is Reponse.Refus -> inscription = EtatFormulaire(
                    erreur = if (r.champs.isEmpty()) r.message else "Corrigez les champs signalés.",
                    champs = r.champs,
                )
                is Reponse.Injoignable -> inscription = EtatFormulaire(erreur = r.message)
            }
        }
    }

    fun demanderNouveauMotDePasse(email: String) {
        viewModelScope.launch {
            message = when (val r = app.api.demanderNouveauMotDePasse(email)) {
                is Reponse.Ok -> "Si un compte existe pour cette adresse, un e-mail vient de lui être envoyé."
                is Reponse.Refus -> r.message
                is Reponse.Injoignable -> r.message
            }
        }
    }

    // --- Formation (22/11/2026) -------------------------------------------------------------

    /** « PROD » ou « DEMO » : la zone de travail, comme la bascule « Formation » du site. */
    val zone = app.session.environnement

    /**
     * Passe en formation (données fictives de démonstration) ou revient aux données réelles.
     * Refusé tant que des envois attendent : ils appartiennent à la zone où ils ont été écrits.
     * Les copies locales de l'autre zone sont effacées, puis tout est relu ; le suivi en cours
     * est coupé (un engagement de la nouvelle zone le relancera). La radio, elle, reste : c'est
     * la même radio réelle, et ses canaux de démonstration sont déjà ceux des équipes fictives.
     */
    fun basculerFormation(oui: Boolean) {
        viewModelScope.launch {
            val zoneVoulue = if (oui) fr.assistacrise.mobile.donnees.Session.DEMO else fr.assistacrise.mobile.donnees.Session.PROD
            if (zone.value == zoneVoulue) return@launch
            if (oui && compte.value?.peutSeFormer != true) { message = "La formation n'est pas ouverte à votre compte."; return@launch }
            if (app.file.actions.value.any { it.etat == fr.assistacrise.mobile.domaine.EtatAction.EN_ATTENTE }) {
                message = "Des envois attendent encore le réseau : ils doivent partir avant de changer de zone."
                return@launch
            }
            verrouSynchro.withLock {
                app.suivi.couper()
                app.session.changerDEnvironnement(zoneVoulue)
                app.notifications.toutEffacer()
                app.depot.toutEffacer()
                app.equipes.toutEffacer()
                app.terrain.toutEffacer()
                app.points.toutEffacer(); app.pointsEau.toutEffacer(); app.carteTerrain.toutEffacer()
                app.animaux.toutEffacer(app.file.actions.value)
                app.citoyen.toutEffacer()
                app.alertes.toutRetirer()
                app.veille.toutEffacer()
                app.dossiers.toutEffacer(file.value)
                vignettes.clear()
                app.benevole.toutEffacer()
                app.file.toutEffacer()
                nonVues = 0
                positions = emptyList()
            }
            ServiceTerrain.actualiser(app)
            message = if (oui) "Formation : vous travaillez sur des données fictives." else "Retour aux données réelles."
            synchroniser(force = true, bavard = true)
        }
    }

    // --- Coffre de la collectivité (04/12/2026) -----------------------------------------------

    val coffre = app.depotCoffre.etatCourant
    var refusCoffre by mutableStateOf<String?>(null); private set

    /** APK pilotage, comptes institutionnels : au plus toutes les 6 h, ou tout de suite si demandé. */
    private suspend fun synchroniserLeCoffre(force: Boolean) {
        if (!Poste.pilotage || compte.value?.peutPiloterLesMissions != true) return
        refusCoffre = when (val r = app.depotCoffre.synchroniser(force)) {
            fr.assistacrise.mobile.donnees.DepotCoffre.Resultat.Impossible ->
                "Mettez un code de verrouillage sur la tablette pour garder le plan hors ligne."
            is fr.assistacrise.mobile.donnees.DepotCoffre.Resultat.Echec -> if (force) r.message else null
            else -> null
        }
    }

    /**
     * APK pilotage (04/12/2026) : ce que le serveur a reçu par Internet sur les canaux de la radio
     * connectée rejoint la messagerie radio, marqué « via Internet ». Premier passage : les deux
     * dernières heures seulement. Le curseur suit l'heure du serveur (jamais celle de la tablette).
     */
    private suspend fun radioParInternet() {
        if (!Poste.pilotage || compte.value?.peutPiloterLesMissions != true) return
        for (liaison in app.radio.pretes()) {
            val pilote = liaison.piloteCourant ?: continue
            val canaux = pilote.canaux.map { it.nom }.filter { it.isNotBlank() }
            if (canaux.isEmpty()) continue
            val pr = pilote.protocole
            val depuis = app.messagerieRadio.depuisParInternet(pr)
            val r = app.api.radioParInternet(pr.name, canaux, if (depuis > 0) depuis else System.currentTimeMillis() - 2 * 3_600_000L)
            if (r !is Reponse.Ok) continue
            app.messagerieRadio.recevoirParInternet(r.valeur.messages, pilote)
            // Plein (200) : on reprend après le dernier reçu ; sinon, à l'heure du serveur.
            val suite = if (r.valeur.messages.size >= 200) r.valeur.messages.last().recuLeMs else r.valeur.maintenantMs
            if (suite > 0) app.messagerieRadio.noterParInternet(pr, suite)
        }
    }

    fun garderLePlan() { viewModelScope.launch { synchroniserLeCoffre(force = true) } }

    fun effacerLePlan() { viewModelScope.launch { app.depotCoffre.toutEffacer(parLaPersonne = true) } }

    suspend fun lirePlan(): CoffreCollectivite.Lecture = app.coffre.lire()

        fun deconnecter() {
        viewModelScope.launch {
            // Tant que la session vit : dire au serveur que ce téléphone ne joint plus ce compte.
            Alertes.arreterLaVeille(app)
            if (Poste.pilotage) app.depotCoffre.toutEffacer()
            app.notifications.toutEffacer()
            app.api.deconnecter()
            ServiceTerrain.actualiser(app)
            app.effacerLesDonneesLocales()
            vignettes.clear()
            nonVues = 0
            positions = emptyList()
            aller(Ecran.CONNEXION)
        }
    }

    // --- Satellite du site, quand le central ne répond pas (23/11/2026) ---------------------

    val etatServeur = app.bascule.etat
    val satelliteActif = app.serveur.satellite
    var adresseSatellite by mutableStateOf(""); private set
    var refusAdresseSatellite by mutableStateOf<String?>(null); private set
    var essaiSatelliteEnCours by mutableStateOf(false); private set

    fun saisirAdresseSatellite(texte: String) { adresseSatellite = texte; refusAdresseSatellite = null }

    fun essayerAdresseSatellite() {
        essaiSatelliteEnCours = true
        viewModelScope.launch {
            refusAdresseSatellite = app.bascule.essayerAdresse(adresseSatellite)
            essaiSatelliteEnCours = false
        }
    }

    fun chercherLeSatellite() = app.lancerLaRecherche(alaMain = true)

    fun continuerSansReseau() { viewModelScope.launch { app.bascule.abandonner() } }

    /** Un serveur qui s'annonce satellite sans être connu du central : la personne tranche. */
    val satellitePropose = app.bascule.proposition
    fun accepterLeSatellite() { viewModelScope.launch { app.bascule.accepterLaProposition() } }

    fun seConnecterAUnSatellite() = app.bascule.demanderAdresse()

    /** Android affichera-t-il nos notifications ? (Relu à chaque affichage de l'écran Compte.) */
    val notificationsAutorisees: Boolean get() = app.alertes.autorisees

    fun revenirAuCentral() {
        viewModelScope.launch { app.bascule.revenirAuCentral() }
    }

    private suspend fun ouvrir() {
        Alertes.planifierLaVeille(app)
        ecran = Ecran.MISSIONS
        synchroniser(force = true, bavard = false)
    }

    // --- Missions ------------------------------------------------------------------------

    fun actualiser() {
        viewModelScope.launch { synchroniser(force = true, bavard = true) }
    }

    /** Les points importants des crises, embarqués pour le GPS hors ligne. */
    val pointsCrise = app.points.points
    val pointsEau = app.pointsEau.points
    val suiviPointsEau = app.pointsEau.suivi
    val cartesHorsLigne get() = app.cartes

    /** « Aller vers » a conduit jusqu'au point : on propose d'envoyer « Arrivé sur les lieux ». */
    /**
     * « Y aller » depuis un dossier ou une mission (17/12/2026) : la carte s'ouvre et lance le
     * même guidage que son bouton « Aller » (par la route si les cartes d'itinéraire couvrent le
     * trajet, sinon à vol d'oiseau, avec « Arrivé sur les lieux » à l'arrivée).
     */
    var allerDemande by mutableStateOf<fr.assistacrise.mobile.domaine.Destination?>(null); private set

    fun yAller(d: fr.assistacrise.mobile.domaine.Destination) {
        allerDemande = d
        aller(Ecran.CARTE)
    }

    fun yAller(d: Dossier) {
        val lat = d.latitude ?: return
        val lon = d.longitude ?: return
        yAller(fr.assistacrise.mobile.domaine.Destination(d.titre.ifBlank { "Dossier ${d.numero}" }, lat, lon, "Dossier", d.id))
    }

    fun allerPrise() { allerDemande = null }

    fun arriveSurLesLieux(dossierId: String?) {
        envoyerMessageTerrain(TypeMessageTerrain.ARRIVE, dossiers.value.firstOrNull { it.id == dossierId })
    }

    // --- Navigateur hors ligne (28/11/2026) ------------------------------------------------------
    // Le trajet se calcule sur le téléphone (Navigateur) ; le guidage suit la position que la
    // carte relève chaque seconde pendant la navigation, annonce les consignes et recalcule en cas
    // d'écart. Sans carte d'itinéraire pour le départ ou l'arrivée : guidage à vol d'oiseau.

    val itineraire = app.itineraire.etat

    data class EtatNavigation(
        val destination: fr.assistacrise.mobile.domaine.Destination,
        val resultat: Navigateur.Resultat? = null,
        val progression: fr.assistacrise.mobile.domaine.Progression? = null,
        val calcul: Boolean = false,
        val erreur: String? = null,
    )

    var navigation by mutableStateOf<EtatNavigation?>(null); private set
    private var annonces: Annonces? = null
    private val annoncees = HashSet<String>()
    private var horsTrajetFois = 0
    private var dernierCalculMs = 0L
    private var derniereVitesse = 0.0

    fun telechargerItineraire(latitude: Double, longitude: Double) = app.itineraire.telecharger(latitude, longitude)
    fun rafraichirFermetures() = app.itineraire.rafraichirFermetures()

    /** Le départ et l'arrivée sont-ils dans les cartes d'itinéraire téléchargées ? */
    fun navigationPossible(d: fr.assistacrise.mobile.domaine.Destination, depart: Releve?): Boolean {
        val e = itineraire.value
        val c = e.couverture ?: return false
        return e.pret && depart != null && c.couvre(depart.latitude, depart.longitude) && c.couvre(d.latitude, d.longitude)
    }

    /** Les crises où je peux prendre le mode véhicule de secours (chef d'une équipe engagée). */
    fun crisesSecours(): List<fr.assistacrise.mobile.domaine.CriseSecours> = itineraire.value.couverture?.secours.orEmpty()

    /** Les fermetures : celles du serveur, plus les « route coupée » et inondations entendues par la radio. */
    private fun fermeturesPourLeCalcul(): List<fr.assistacrise.mobile.domaine.Fermeture> {
        val serveur = itineraire.value.fermetures?.fermetures.orEmpty()
        val radio = marqueursRadio.value.filter { it.idCentral == null && it.marqueur.emoji in setOf("⛔", "🌊") }.map { r ->
            fr.assistacrise.mobile.domaine.Fermeture.radio("r-${r.marqueur.latitude}-${r.marqueur.longitude}",
                "${fr.assistacrise.mobile.domaine.MarqueursRadio.libelleDe(r.marqueur)} (radio, non vérifié)", r.marqueur.latitude, r.marqueur.longitude,
                if (r.marqueur.emoji == "🌊") 100.0 else 25.0)
        }
        return serveur + radio
    }

    fun naviguerVers(d: fr.assistacrise.mobile.domaine.Destination, depart: Releve, cap: Float?,
                     secours: fr.assistacrise.mobile.domaine.OptionsSecours? = null) {
        if (annonces == null) annonces = Annonces(app)
        annoncees.clear(); horsTrajetFois = 0
        navigation = EtatNavigation(d, navigation?.resultat?.takeIf { navigation?.destination == d }, calcul = true)
        calculerTrajet(d, depart, cap, secours, premiere = true)
    }

    private fun calculerTrajet(d: fr.assistacrise.mobile.domaine.Destination, depart: Releve, cap: Float?,
                               secours: fr.assistacrise.mobile.domaine.OptionsSecours?, premiere: Boolean) {
        dernierCalculMs = System.currentTimeMillis()
        viewModelScope.launch {
            val r = runCatching {
                app.navigateur.calculer(fr.assistacrise.mobile.domaine.Point2(depart.latitude, depart.longitude),
                    fr.assistacrise.mobile.domaine.Point2(d.latitude, d.longitude), fermeturesPourLeCalcul(), secours, cap?.toDouble())
            }
            val actuelle = navigation ?: return@launch
            if (actuelle.destination != d) return@launch
            r.onSuccess { res ->
                navigation = actuelle.copy(resultat = res, progression = null, calcul = false, erreur = null)
                annoncees.clear()
                if (secours != null) {
                    app.itineraire.tracerSecours(fr.assistacrise.mobile.domaine.TraceSecours(d.nom, secours.codes, crisesSecours().firstOrNull()?.id,
                        java.time.Instant.now().toString()))
                }
                val premiereConsigne = res.trajet.manoeuvres.firstOrNull()?.avant.orEmpty()
                annonces?.dire(if (premiere) premiereConsigne else "Nouveau trajet. $premiereConsigne")
            }.onFailure { e ->
                navigation = actuelle.copy(calcul = false, erreur = e.message ?: "Calcul impossible.")
            }
        }
    }

    /** Recalcule (après un changement de mode, ou à la demande). */
    fun recalculer(depart: Releve?, cap: Float?, secours: fr.assistacrise.mobile.domaine.OptionsSecours?) {
        val n = navigation ?: return
        if (depart == null) return
        navigation = n.copy(calcul = true, erreur = null)
        calculerTrajet(n.destination, depart, cap, secours, premiere = false)
    }

    /** Chaque position pendant la navigation : progression, annonces, recalcul en cas d'écart. */
    fun positionNavigation(r: Releve, cap: Float?, vitesse: Float?) {
        val n = navigation ?: return
        val res = n.resultat ?: return
        if (n.calcul) return
        vitesse?.let { derniereVitesse = it.toDouble() }
        val p = fr.assistacrise.mobile.domaine.Itineraire.progression(res.trajet,
            fr.assistacrise.mobile.domaine.Point2(r.latitude, r.longitude), n.progression?.indexForme ?: 0, r.precisionM.toDouble())
        navigation = n.copy(progression = p)
        if (p.arrive) {
            if (annoncees.add("arrivee")) {
                annonces?.dire(res.trajet.manoeuvres.lastOrNull()?.avant?.ifBlank { null } ?: "Vous êtes arrivé.")
                if (n.destination.dossier != null) arriveSurLesLieux(n.destination.dossier)
            }
            return
        }
        if (p.horsTrajet) {
            horsTrajetFois++
            if (horsTrajetFois >= 2 && System.currentTimeMillis() - dernierCalculMs > 10_000) {
                horsTrajetFois = 0
                navigation = n.copy(progression = p, calcul = true)
                calculerTrajet(n.destination, r, cap, res.secours, premiere = false)
            }
            return
        }
        horsTrajetFois = 0
        val m = res.trajet.manoeuvres.getOrNull(p.manoeuvre) ?: return
        // À l'approche (plus tôt si l'on roule vite), puis juste avant.
        val seuilApproche = if (derniereVitesse > 14) 800.0 else 300.0
        if (p.distanceManoeuvreM in 100.0..seuilApproche && annoncees.add("${p.manoeuvre}-approche") && m.avant.isNotBlank()) {
            annonces?.dire("Dans ${fr.assistacrise.mobile.domaine.Itineraire.distanceLisible(p.distanceManoeuvreM)}, " +
                m.avant.replaceFirstChar { it.lowercase() })
        } else if (p.distanceManoeuvreM < 60 && annoncees.add("${p.manoeuvre}-avant") && m.avant.isNotBlank()) {
            annonces?.dire(m.avant)
        }
    }

    fun arreterNavigation() {
        navigation = null
        annonces?.arreter(); annonces = null
    }

    // --- Utilisateur radio avancé (22/11/2026) -----------------------------------------------

    /**
     * La radio que les menus avancés et la messagerie radio regardent, quand le téléphone en
     * tient deux (23/11/2026). À défaut de choix, la première radio prête.
     */
    // Choix par liaison et non plus par protocole (02/12/2026) : sur la passerelle pilotage, une
    // radio Meshtastic peut tenir le second emplacement (« Meshtastic 2 ») alors que le premier
    // est vide ; choisir « Meshtastic » retombait alors sur MeshCore sans rien dire.
    var radioChoisie by mutableStateOf<String?>(null); private set
    /** La première radio prête de ce protocole (la principale d'abord). */
    fun choisirRadio(protocole: fr.assistacrise.mobile.lien.Protocole) {
        radioChoisie = (app.radio.pretes().firstOrNull { it.emplacement == protocole } ?: app.radio.pour(protocole)).id
    }
    fun choisirLiaison(id: String) { radioChoisie = id }
    /** L'identifiant de la liaison à cette place de `radios` (même ordre que `Radios.toutes`). */
    fun idLiaison(index: Int): String? = app.radio.toutes.getOrNull(index)?.id
    /** « Meshtastic », ou « Meshtastic 2 » pour un emplacement supplémentaire. */
    fun libelleLiaison(index: Int): String = app.radio.toutes.getOrNull(index)
        ?.let { l -> l.emplacement.libelle + if (l.rang > 0) " ${l.rang + 1}" else "" }.orEmpty()
    val liaisonChoisie: LiaisonRadio get() =
        radioChoisie?.let { app.radio.parId(it) }?.takeIf { it.etat.value.phase == LiaisonRadio.Phase.PRETE }
            ?: app.radio.pretes().firstOrNull() ?: app.radio.pour(fr.assistacrise.mobile.lien.Protocole.MESHTASTIC)
    val radio get() = liaisonChoisie.etat
    val radioAvance get() = liaisonChoisie.avance
    /** Les coupures du Bluetooth de la radio choisie (28/11/2026). */
    val coupuresRadio get() = liaisonChoisie.coupures
    /** Doublons de trames écartés par la messagerie radio (28/11/2026). */
    val doublonsRadio = app.messagerieRadio.doublons
    val piloteRadio get() = liaisonChoisie.piloteCourant
    fun piloteDe(protocole: fr.assistacrise.mobile.lien.Protocole) = app.radio.pour(protocole).piloteCourant
    /** Ce que la radio de ce protocole a dit d'elle-même (batterie comprise). */
    fun avanceDe(protocole: fr.assistacrise.mobile.lien.Protocole) = app.radio.pour(protocole).avance
    /** L'équipe dont ce canal (de la radio choisie) est le canal géré par la plateforme. */
    fun equipeDuCanalRadio(index: Int) = app.radio.equipeDuCanal(liaisonChoisie.emplacement, index)

    fun basculerModeRadioAvance(oui: Boolean) {
        modeRadioAvance = oui
        preferences.edit().putBoolean("avance", oui).apply()
    }

    fun lireModeRadioAvance() { modeRadioAvance = preferences.getBoolean("avance", false) }

    /**
     * Envoie à la radio des trames d'administration déjà construites, puis relit ce qu'elle a
     * gardé. `resume` dit ce qui part (sans jamais citer une clé).
     */
    fun envoyerALaRadio(trames: List<ByteArray>, resume: String, relire: Boolean = true) {
        viewModelScope.launch {
            val liaison = liaisonChoisie
            val ok = liaison.envoyerAdmin(trames)
            message = if (ok) "$resume : envoyé à la radio." else "$resume : la radio n'a pas pris la commande."
            if (ok && relire) { kotlinx.coroutines.delay(1_500); liaison.relireAvance() }
        }
    }

    // --- Messagerie radio (22/11/2026) ---------------------------------------------------------

    val conversationsRadio = app.messagerieRadio.conversations
    val nonLusRadio = app.messagerieRadio.nonLus
    var conversationRadio by mutableStateOf<String?>(null); private set

    /** Un nœud radio qui a donné sa position (26/11/2026) : contact MeshCore (annonce) ou nœud
     * Meshtastic. `vuS` : dernière nouvelle, en secondes Unix. */
    data class PositionRadio(val cleConversation: String, val nom: String, val genre: String, val latitude: Double, val longitude: Double,
                             val vuS: Long?, val protocole: fr.assistacrise.mobile.lien.Protocole, val description: String = "") {
        /** Un point de repère Meshtastic (28/11/2026) : pas de conversation derrière. */
        val estRepere: Boolean get() = cleConversation.startsWith(PREFIXE_REPERE)
    }

    /** Positions des nœuds entendus par les radios connectées, pour la carte. */
    val positionsRadio: StateFlow<List<PositionRadio>> = combine(app.radio.meshcore.avance, app.radio.meshtastic.avance) { mc, mt ->
        val pMc = mc.contacts.values.filter { it.latitude != 0.0 || it.longitude != 0.0 }.map {
            PositionRadio(MessagerieRadio.cle(fr.assistacrise.mobile.lien.Protocole.MESHCORE, "d:${it.pubkeyHex.take(12)}"),
                it.nom.ifBlank { it.pubkeyHex.take(8) }, it.genre, it.latitude, it.longitude, it.derniereAnnonce.takeIf { s -> s > 0 },
                fr.assistacrise.mobile.lien.Protocole.MESHCORE)
        }
        val pMt = mt.noeuds.values.filter { it.numero != mt.monNoeud && it.latitude != null && it.longitude != null && !(it.latitude == 0.0 && it.longitude == 0.0) }.map {
            PositionRadio(MessagerieRadio.cle(fr.assistacrise.mobile.lien.Protocole.MESHTASTIC, "d:${it.identifiant}"),
                it.nomLong.ifBlank { it.nomCourt.ifBlank { it.identifiant } }, "Nœud", it.latitude!!, it.longitude!!, it.dernierContact,
                fr.assistacrise.mobile.lien.Protocole.MESHTASTIC)
        }
        // Points de repère partagés sur les canaux Meshtastic (28/11/2026), tant qu'ils n'ont pas expiré.
        val maintenantS = System.currentTimeMillis() / 1000
        val pRep = mt.reperes.values.filter { it.expire == 0L || it.expire > maintenantS }.map {
            PositionRadio(PREFIXE_REPERE + it.id, it.nom.ifBlank { "Point de repère" }, "Point de repère ${it.emoji}", it.latitude, it.longitude,
                it.recuMs / 1000, fr.assistacrise.mobile.lien.Protocole.MESHTASTIC, it.description)
        }
        pMc + pMt + pRep
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** Un marqueur d'incident (format MeshCore SAR) : entendu par ma radio, envoyé, ou connu du
     * central (`idCentral`, 27/11/2026). `cleConversation` vide : il ne vient pas de ma radio. */
    data class MarqueurRadio(val marqueur: fr.assistacrise.mobile.domaine.MarqueursRadio.Marqueur, val auteur: String,
                             val horodatage: Long, val cleConversation: String, val idCentral: String? = null,
                             val source: String = "par la radio")

    /** Les marqueurs pour la carte : ceux de ma radio (24 heures) et ceux du central, sans doublon,
     * chaque route à son dernier état (MarqueursRadio.pourLaCarte). */
    val marqueursRadio: StateFlow<List<MarqueurRadio>> = combine(app.messagerieRadio.conversations, app.carteTerrain.marqueurs) { convs, centraux ->
        val depuis = System.currentTimeMillis() - 24 * 3600_000L
        val entendus = convs.flatMap { (cle, messages) ->
            messages.filter { it.horodatage >= depuis }.mapNotNull { m ->
                fr.assistacrise.mobile.domaine.MarqueursRadio.lire(m.texte)?.let { MarqueurRadio(it, if (m.moi) "Moi" else m.auteur.ifBlank { "?" }, m.horodatage, cle) }
            }
        }
        val duCentral = centraux.map { c ->
            MarqueurRadio(c.marqueur, c.auteur.ifBlank { "?" }, fr.assistacrise.mobile.ui.instantDe(c.creeLe) ?: 0L, "", c.id,
                          c.source.ifBlank { "plateforme" }.lowercase().let { "par $it" })
        }
        // À égalité, le marqueur du central passe devant : il porte l'identifiant qui permet de changer une route.
        fr.assistacrise.mobile.domaine.MarqueursRadio.pourLaCarte(
            (entendus + duCentral).sortedWith(compareByDescending<MarqueurRadio> { it.horodatage / 60_000 }.thenBy { if (it.idCentral != null) 0 else 1 })
        ) { it.marqueur }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** Une intervention annoncée par radio (📋, 26/11/2026) : numéro, nature, commune, position,
     * en attendant le vrai dossier par le réseau. */
    data class InterventionRadio(val annonce: fr.assistacrise.mobile.domaine.AnnoncesRadio.Annonce, val horodatage: Long)

    /** Les annonces entendues sur les canaux depuis 7 jours, la plus récente par numéro, sans celles
     * dont le dossier est déjà sur le téléphone. Les conversations radio sont gardées chiffrées :
     * elles survivent au redémarrage. */
    val interventionsRadio: StateFlow<List<InterventionRadio>> = combine(app.messagerieRadio.conversations, app.benevole.dossiers) { convs, dossiers ->
        val depuis = System.currentTimeMillis() - 7 * 24 * 3600_000L
        val entendues = convs.filterKeys { it.contains("|c:") }.values.flatten()
            .filter { it.horodatage >= depuis && !it.moi }
            .mapNotNull { m -> fr.assistacrise.mobile.domaine.AnnoncesRadio.lire(m.texte)?.let { it to m.horodatage } }
        fr.assistacrise.mobile.domaine.AnnoncesRadio.aGarder(entendues, dossiers.map { it.numero }.toSet())
            .map { (a, quand) -> InterventionRadio(a, quand) }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** Les canaux de mes équipes sur les radios prêtes : un par protocole suffit. */
    private fun canauxDEquipe(): List<String> = listOf(fr.assistacrise.mobile.lien.Protocole.MESHCORE, fr.assistacrise.mobile.lien.Protocole.MESHTASTIC).mapNotNull { pr ->
        val p = app.radio.pour(pr).piloteCourant?.takeIf { it.prete } ?: return@mapNotNull null
        p.canaux.firstOrNull { app.radio.equipeDuCanal(pr, it.index) != null }?.let { MessagerieRadio.cle(pr, "c:${it.index}") }
    }

    fun majRadioPossible(): Boolean = canauxDEquipe().isNotEmpty()

    /** « @PC MAJ » sur le canal de mon équipe : le central répond par radio (mes dossiers ouverts,
     * les marqueurs de la crise), au plus une fois toutes les 10 minutes. */
    fun demanderMajParRadio() {
        viewModelScope.launch {
            val partis = canauxDEquipe().filter { app.messagerieRadio.envoyer(it, fr.assistacrise.mobile.domaine.AnnoncesRadio.DEMANDE_MAJ) }
            message = if (partis.isNotEmpty()) "Demande envoyée par radio : la réponse arrive sur le canal de l'équipe (quelques minutes)."
                      else "Aucune radio prête sur le canal de votre équipe."
        }
    }

    fun decrireInterventionRadio(i: InterventionRadio) {
        val a = i.annonce
        message = "📋 ${a.numero} · " + listOf(a.nature, a.commune).filter { it.isNotBlank() }.joinToString(" · ") +
            " — reçu par radio, le détail arrivera avec le réseau."
    }

    /** Les points clés des manifestations du jour où je suis inscrit : postes placés (PC,
     * signalisation, transit…), pour la carte (27/11/2026). */
    data class PointManifestation(val nom: String, val genre: String, val latitude: Double, val longitude: Double, val pc: Boolean, val manifestation: String)

    val pointsManifestation: StateFlow<List<PointManifestation>> = app.carteTerrain.manifestations.map { manifs ->
        manifs.flatMap { m ->
            m.postes.filter { it.latitude != null && it.longitude != null }.map { p ->
                PointManifestation(p.intitule, p.typePointLibelle.ifBlank { "Poste" }, p.latitude!!, p.longitude!!,
                                   p.typePointLibelle.startsWith("PC"), m.titre)
            }
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** La crise d'une conversation radio : canal d'une de mes équipes, ou canal de crise de l'une d'elles. */
    private fun criseDeLaConversation(cle: String): String? {
        val (pr, reste) = MessagerieRadio.lireCle(cle) ?: return null
        val index = reste.removePrefix("c:").toIntOrNull() ?: return null
        app.radio.equipeDuCanal(pr, index)?.canalCrise?.crise?.let { return it }
        return equipeDuCanalDeCrise(pr, index)?.canalCrise?.crise
    }

    private fun equipeDuCanalDeCrise(pr: fr.assistacrise.mobile.lien.Protocole, index: Int) = piloteDe(pr)?.let { p ->
        equipes.value.firstOrNull { e -> e.canalCrise?.let { cc -> p.canalNomme(cc.nomPour(pr == fr.assistacrise.mobile.lien.Protocole.MESHCORE))?.index == index } == true }
    }

    /** Le protocole, si la conversation est le canal de crise : le serveur ne l'y réémet pas. */
    private fun protocoleSiCanalDeCrise(cle: String): String? {
        val (pr, reste) = MessagerieRadio.lireCle(cle) ?: return null
        val index = reste.removePrefix("c:").toIntOrNull() ?: return null
        return if (equipeDuCanalDeCrise(pr, index) != null) pr.name else null
    }

    /** Où rattacher un marqueur au serveur, parmi les crises ouvertes et les manifestations en
     * cours (28/11/2026) : la crise de la conversation, celle de mon équipe engagée, la
     * manifestation où je suis présent, sinon la première. Rien en dehors d'elles. */
    private fun rattachement(cle: String?): Pair<String?, String?> {
        val possibles = rattachementsMarqueur()
        val crises = possibles.mapNotNull { it.crise }.toSet()
        val crise = (cle?.let(::criseDeLaConversation)
            ?: equipes.value.firstOrNull { it.engagee && it.canalCrise != null }?.canalCrise?.crise)?.takeIf { it in crises }
        if (crise != null) return crise to null
        val presente = app.carteTerrain.presencesEnCours().firstOrNull()?.first?.id
        val choisi = possibles.firstOrNull { it.manifestation != null && it.manifestation == presente } ?: possibles.firstOrNull()
        return (choisi?.crise) to (choisi?.manifestation)
    }

    /** Les crises ouvertes et manifestations en cours auxquelles rattacher un marqueur ; avec
     * un point, seulement celles dont la zone le contient (28/11/2026). */
    fun rattachementsMarqueur(latitude: Double? = null, longitude: Double? = null): List<fr.assistacrise.mobile.domaine.Rattachement> =
        app.carteTerrain.rattachementsEnCours(latitude, longitude)

    /** Le rattachement proposé d'office dans la fenêtre « Poser un marqueur », parmi ceux dont
     * la zone contient le point. */
    fun rattachementPropose(latitude: Double, longitude: Double): fr.assistacrise.mobile.domaine.Rattachement? {
        val possibles = rattachementsMarqueur(latitude, longitude)
        val (c, m) = rattachement(destinationsMarqueur().firstOrNull()?.first)
        return possibles.firstOrNull { (c != null && it.crise == c) || (m != null && it.manifestation == m) } ?: possibles.firstOrNull()
    }

    /** Les crises du périmètre de la carte (27/11/2026). */
    val perimetreCarte = app.carteTerrain.perimetre

    /** Où chercher les points d'eau : chaque crise du périmètre et chaque manifestation du jour
     * (15 km), et ma dernière position (5 km). */
    private fun centresDesPointsEau(): List<Triple<Double, Double, Int>> {
        val zone = app.carteTerrain.perimetre.value.crises.mapNotNull { c -> if (c.latitude != null && c.longitude != null) Triple(c.latitude!!, c.longitude!!, 15) else null } +
            app.carteTerrain.manifestations.value.mapNotNull { m ->
                (if (m.latitude != null && m.longitude != null) m.latitude!! to m.longitude!!
                 else m.postes.firstOrNull { it.latitude != null && it.longitude != null }?.let { it.latitude!! to it.longitude!! })
                    ?.let { Triple(it.first, it.second, 15) }
            }
        return zone + listOfNotNull(dernierePosition()?.let { Triple(it.first, it.second, 5) })
    }

    /** La carte hors ligne de la zone en cours proposée en données mobiles : (emprise, octets). */
    var propositionZone by mutableStateOf<Pair<fr.assistacrise.mobile.domaine.CartesEmbarquees.Emprise, Long>?>(null); private set

    /**
     * La carte de la zone en cours (+15 km), embarquée d'office (27/11/2026, décision de Sylvain) :
     * en Wi-Fi elle se télécharge seule ; en données mobiles, un bandeau la propose. Une région
     * déjà embarquée pour la même zone n'est pas retéléchargée ; celles d'une autre zone, vieilles
     * de plus de 7 jours, sont supprimées pour libérer la place.
     */
    private suspend fun verifierZoneHorsLigne() {
        val cle = app.carteTerrain.cleDeLaZone()
        val emprise = fr.assistacrise.mobile.domaine.CartesEmbarquees.emprise(app.carteTerrain.lieuxDeLaZone())
        val regions = runCatching { app.cartes.nomsDesRegions() }.getOrDefault(emptyList())
        val limite = java.time.LocalDate.now().minusDays(7)
        regions.forEach { (id, nom) ->
            val date = CartesHorsLigne.dateDeZone(nom)
            // MapLibre veut le fil principal pour ses régions.
            if (date != null && CartesHorsLigne.cleDeZone(nom) != cle && date.isBefore(limite))
                kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) { app.cartes.supprimer(id) }
        }
        if (cle.isEmpty() || emprise == null || regions.any { CartesHorsLigne.cleDeZone(it.second) == cle }) { propositionZone = null; return }
        if (app.cartes.encours.value?.let { !it.termine && it.erreur == null } == true) return
        if (app.cartes.surWifi()) kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) { telechargerZone(emprise) }
        else propositionZone = emprise to fr.assistacrise.mobile.domaine.CartesEmbarquees.estimationZone(emprise).second
    }

    /** Télécharge la carte de la zone en cours (bandeau, ou d'office en Wi-Fi). */
    fun telechargerZone(emprise: fr.assistacrise.mobile.domaine.CartesEmbarquees.Emprise? = propositionZone?.first) {
        val e = emprise ?: return
        val cle = app.carteTerrain.cleDeLaZone().ifEmpty { return }
        propositionZone = null
        app.cartes.telecharger(CartesHorsLigne.nomDeZone(cle, java.time.LocalDate.now()),
            org.maplibre.android.geometry.LatLngBounds.from(e.nord, e.est, e.sud, e.ouest),
            fr.assistacrise.mobile.domaine.CartesEmbarquees.ZOOM_MAX_ZONE)
    }

    /** L'emprise de la zone en cours, pour la boîte « Télécharger pour le hors-ligne ». */
    fun empriseDeLaZone() = fr.assistacrise.mobile.domaine.CartesEmbarquees.emprise(app.carteTerrain.lieuxDeLaZone())
        ?.takeIf { app.carteTerrain.cleDeLaZone().isNotEmpty() }

    /** Peut-on poser un marqueur ? Seulement en phase de crise ou de manifestation (28/11/2026) :
     * il faut une crise ouverte ou une manifestation en cours où le rattacher. */
    fun marqueurPossible(latitude: Double, longitude: Double): Boolean = rattachementsMarqueur(latitude, longitude).isNotEmpty()

    /** Les conversations radio où l'on peut envoyer un marqueur : (clé, libellé), le canal de
     * l'équipe d'abord. */
    fun destinationsMarqueur(): List<Pair<String, String>> = listOf(fr.assistacrise.mobile.lien.Protocole.MESHCORE, fr.assistacrise.mobile.lien.Protocole.MESHTASTIC).flatMap { pr ->
        val p = app.radio.pour(pr).piloteCourant?.takeIf { it.prete } ?: return@flatMap emptyList()
        p.canaux.map { c ->
            val equipe = app.radio.equipeDuCanal(pr, c.index)
            Triple(MessagerieRadio.cle(pr, "c:${c.index}"), "« ${c.nom} » · ${pr.libelle}" + (equipe?.let { " · équipe ${it.nom}" } ?: ""), equipe != null)
        }
    }.sortedByDescending { it.third }.map { it.first to it.second }

    /**
     * Envoie un marqueur : par la radio sur la conversation choisie (s'il y en a une), et par le
     * réseau au central quand on sait où le rattacher (27/11/2026). Le central prévient la
     * régulation et le relaie sur les canaux de la crise ; hors réseau, la radio suffit, et une
     * passerelle qui l'entend le portera au central.
     */
    fun envoyerMarqueur(cles: List<String>, m: fr.assistacrise.mobile.domaine.MarqueursRadio.Marqueur,
                        rattache: fr.assistacrise.mobile.domaine.Rattachement) {
        // La crise ou la manifestation doit être encore en cours, et le point dans sa zone.
        if (rattachementsMarqueur(m.latitude, m.longitude).none { it.cle == rattache.cle }) {
            message = "« ${rattache.nom} » n'est plus en cours, ou cet endroit est hors de sa zone : le marqueur n'est pas parti."
            return
        }
        viewModelScope.launch {
            // Le même texte sur chaque canal coché, MeshCore comme Meshtastic (27/11/2026).
            val texte = fr.assistacrise.mobile.domaine.MarqueursRadio.ecrirePourLaRadio(m)
            val partis = cles.filter { app.messagerieRadio.envoyer(it, texte) }
            val parRadio = partis.isNotEmpty()
            val crise = rattache.crise
            val manifestation = rattache.manifestation
            // Déjà émis sur le canal de crise d'un protocole : le serveur ne l'y réémet pas ; des
            // deux : il ne réémet rien (« true »).
            val protocoles = partis.mapNotNull(::protocoleSiCanalDeCrise).toSet()
            // Manifestation (26/11/2026) : le central l'émet sur le canal de l'association ; déjà parti
            // par ma radio sur les canaux que j'ai cochés, il ne le réémet pas.
            val deja = when {
                protocoles.size >= 2 -> "true"; protocoles.size == 1 -> protocoles.first()
                crise == null && parRadio -> "true"; else -> null
            }
            val central = app.api.poserMarqueur(m, crise, manifestation, deja)
            if (central is Reponse.Ok) app.carteTerrain.garder(central.valeur)
            val canaux = if (partis.size > 1) "sur ${partis.size} canaux radio" else "par la radio"
            val manques = (cles.size - partis.size).takeIf { it > 0 }?.let { " ($it canal${if (it > 1) "aux" else ""} n'a pas pris le message)" } ?: ""
            message = when {
                parRadio && central is Reponse.Ok -> "Marqueur envoyé $canaux et à la plateforme.$manques"
                parRadio -> "Marqueur envoyé $canaux.$manques"
                central is Reponse.Ok -> "Marqueur envoyé à la plateforme."
                central is Reponse.Refus -> "Marqueur refusé : ${central.message}"
                else -> "Le marqueur n'est pas parti : ni radio prête, ni réseau."
            }
        }
    }

    /**
     * Change l'état d'une route (coupée totalement, une voie libérée, axe libéré) : le nouvel état
     * part par la radio (la conversation d'où vient le marqueur, sinon la première disponible) et,
     * avec le réseau, au central qui le relaie et met à jour toutes les cartes.
     */
    fun changerEtatRoute(r: MarqueurRadio, etat: fr.assistacrise.mobile.domaine.MarqueursRadio.EtatRoute) {
        viewModelScope.launch {
            // Le sens change, la note libre reste (« 1 sens · arbre » → « 1 file, 2 sens · arbre »).
            val nouveau = r.marqueur.copy(emoji = etat.emoji,
                note = fr.assistacrise.mobile.domaine.MarqueursRadio.noteDeRoute(etat.precision, fr.assistacrise.mobile.domaine.MarqueursRadio.noteLibre(r.marqueur)))
            val cle = r.cleConversation.takeIf { it.isNotBlank() && MessagerieRadio.lireCle(it)?.let { (p, _) -> piloteDe(p)?.prete } == true }
                ?: destinationsMarqueur().firstOrNull()?.first
            val parRadio = cle != null && app.messagerieRadio.envoyer(cle, fr.assistacrise.mobile.domaine.MarqueursRadio.ecrirePourLaRadio(nouveau))
            val deja = if (parRadio) cle?.let(::protocoleSiCanalDeCrise) else null
            val central = if (r.idCentral != null) app.api.etatRoute(r.idCentral, etat.code, deja)
                          else rattachement(cle).let { (c, mf) -> if (c != null || mf != null) app.api.poserMarqueur(nouveau, c, mf, deja) else null }
            if (central is Reponse.Ok) app.carteTerrain.garder(central.valeur)
            message = when {
                parRadio || central is Reponse.Ok -> "Route : ${etat.libelle.lowercase()}" + when {
                    parRadio && central is Reponse.Ok -> " (radio et plateforme)."
                    parRadio -> " (par la radio)."
                    else -> " (plateforme)."
                }
                else -> "L'état de la route n'est pas parti : ni radio prête, ni réseau."
            }
        }
    }

    // Le fil ouvert à l'écran, pour les notifications des messages radio (23/11/2026). Placé ICI,
    // après la déclaration de `conversationRadio` : viewModelScope démarre la coroutine sur-le-champ
    // (Main.immediate), et lire une propriété pas encore initialisée faisait planter l'application
    // au démarrage (0.18.0).
    init {
        viewModelScope.launch {
            androidx.compose.runtime.snapshotFlow { Triple(ecran, equipeOuverte, conversationRadio) }.collect { (e, eq, conv) ->
                app.equipeAffichee = eq.takeIf { e == Ecran.MESSAGERIE }
                app.messagerieRadio.ouverte = conv.takeIf { e == Ecran.RADIO_CONVERSATION }
            }
        }
    }

    /** L'écran d'où la conversation a été ouverte (Équipes ou Radio avancée), pour y revenir. */
    private var origineConversationRadio = Ecran.EQUIPES

    fun ouvrirConversationRadio(cle: String) {
        conversationRadio = cle
        app.messagerieRadio.marquerLue(cle)
        if (ecran != Ecran.RADIO_CONVERSATION)
            origineConversationRadio = ecran.takeIf { it in setOf(Ecran.RADIO_AVANCEE, Ecran.CARTE) } ?: Ecran.EQUIPES
        aller(Ecran.RADIO_CONVERSATION)
    }

    // --- Mini veille du territoire (27/11/2026) -------------------------------------------
    var veille by mutableStateOf<fr.assistacrise.mobile.domaine.VeilleTerrain?>(null); private set
    var veilleLueLe by mutableStateOf<Long?>(null); private set
    var veilleErreur by mutableStateOf<String?>(null); private set
    var veilleEnCours by mutableStateOf(false); private set
    private var origineVeille = Ecran.MISSIONS

    fun ouvrirVeille() {
        origineVeille = ecran.takeIf { it in setOf(Ecran.CARTE, Ecran.MISSIONS) } ?: Ecran.MISSIONS
        aller(Ecran.VEILLE)
        lireVeille()
    }

    fun fermerVeille() = aller(origineVeille)

    /** Relit la veille ; hors réseau, la dernière lue reste, avec son heure. */
    fun lireVeille() {
        if (veilleEnCours) return
        veilleEnCours = true
        viewModelScope.launch {
            when (val r = app.api.veilleTerrain(dernierePosition())) {
                is Reponse.Ok -> { veille = r.valeur; veilleLueLe = System.currentTimeMillis(); veilleErreur = null }
                is Reponse.Refus -> veilleErreur = r.message
                is Reponse.Injoignable -> veilleErreur = "Pas de réseau : veille non actualisée."
            }
            veilleEnCours = false
        }
    }

    // Tableau de pluie par commune (01/01/2027), lu seulement si la personne l'ouvre.
    var episodePluie by mutableStateOf<fr.assistacrise.mobile.domaine.EpisodePluie?>(null); private set
    var episodeErreur by mutableStateOf<String?>(null); private set
    private var lectureEpisode: kotlinx.coroutines.Job? = null

    fun lireEpisodePluie(departement: String? = episodePluie?.departement) {
        lectureEpisode?.cancel()
        lectureEpisode = viewModelScope.launch {
            when (val r = app.api.episodePluie(departement)) {
                is Reponse.Ok -> { episodePluie = r.valeur; episodeErreur = null }
                is Reponse.Refus -> episodeErreur = r.message
                is Reponse.Injoignable -> episodeErreur = "Pas de réseau : tableau non actualisé."
            }
        }
    }

    // ── « Je pars », « je rentre » et relevé kilométrique (28/11/2026) ─────────────────────
    // L'heure est celle du serveur au moment du geste : sans réseau, le geste est refusé et
    // la personne complète ensuite son relevé sur le site.

    var engagement by mutableStateOf<fr.assistacrise.mobile.domaine.EtatEngagement?>(null); private set
    var engagementErreur by mutableStateOf<String?>(null); private set
    var engagementEnvoi by mutableStateOf(false); private set
    var engagementMessage by mutableStateOf<String?>(null); private set
    /** Estimation du GPS depuis le départ, proposée au retour (null : rien de mesuré). */
    var distanceEstimee by mutableStateOf<Int?>(null); private set

    fun lireEngagement() {
        viewModelScope.launch {
            when (val r = app.api.etatEngagement()) {
                is Reponse.Ok -> { engagement = r.valeur; engagementErreur = null }
                is Reponse.Refus -> engagementErreur = r.message
                is Reponse.Injoignable -> Unit           // la carte garde le dernier état lu
            }
        }
    }

    fun partir(cible: String, equipe: String?, departDe: String, vehicule: String?, compteurDepart: String) {
        if (engagementEnvoi) return
        engagementEnvoi = true; engagementErreur = null; engagementMessage = null
        viewModelScope.launch {
            when (val r = app.api.partir(cible, equipe, departDe, vehicule, compteurDepart)) {
                is Reponse.Ok -> { engagement = r.valeur; app.commencerDistance(); engagementMessage = "Départ déclaré." }
                is Reponse.Refus -> engagementErreur = r.message
                is Reponse.Injoignable -> engagementErreur = SANS_RESEAU_ENGAGEMENT
            }
            engagementEnvoi = false
        }
    }

    fun preparerRetour() {
        viewModelScope.launch { distanceEstimee = app.distanceDepuisLeDepart() }
    }

    /** « Je rentre ». Un ticket photographié part ensuite, rattaché à la ligne close : son
     * montant n'est donc pas envoyé avec le retour, pour ne pas le compter deux fois. */
    fun rentrer(retourA: String, retour: fr.assistacrise.mobile.domaine.Retour,
                photoPeage: ByteArray?, photoStationnement: ByteArray?, fini: () -> Unit) {
        if (engagementEnvoi) return
        engagementEnvoi = true; engagementErreur = null; engagementMessage = null
        val envoye = retour.copy(peage = if (photoPeage != null) "" else retour.peage,
                                 stationnement = if (photoStationnement != null) "" else retour.stationnement)
        viewModelScope.launch {
            when (val r = app.api.rentrer(retourA, envoye)) {
                is Reponse.Ok -> {
                    val (etat, ligne) = r.valeur
                    engagement = etat
                    app.oublierDistance()
                    distanceEstimee = null
                    var tickets = true
                    if (ligne != null) {
                        for ((nature, montant, photo) in listOf(Triple("PEAGE", retour.peage, photoPeage),
                                                                Triple("STATIONNEMENT", retour.stationnement, photoStationnement))) {
                            if (photo != null && montant.isNotBlank()) {
                                tickets = app.api.ajouterFrais(ligne, nature, montant.trim(), photo) is Reponse.Ok && tickets
                            }
                        }
                    }
                    engagementMessage = if (tickets) "Retour déclaré." else
                        "Retour déclaré, mais un ticket n'est pas parti : ajoutez-le dans Mon relevé, sur le site."
                    fini()
                }
                is Reponse.Refus -> engagementErreur = r.message
                is Reponse.Injoignable -> engagementErreur = SANS_RESEAU_ENGAGEMENT
            }
            engagementEnvoi = false
        }
    }

    // ── Mon relevé (28/11/2026) : l'historique des heures et des kilomètres, les justificatifs,
    // le relevé kilométrique en PDF. Les corrections d'heures restent sur le site.

    var releve by mutableStateOf<fr.assistacrise.mobile.domaine.MonReleve?>(null); private set
    var periodeReleve by mutableStateOf(PeriodeReleve.TRENTE_JOURS); private set
    var releveEnCours by mutableStateOf(false); private set
    var releveErreur by mutableStateOf<String?>(null); private set
    var releveMessage by mutableStateOf<String?>(null); private set

    fun ouvrirReleve() {
        aller(Ecran.RELEVE)
        lireReleve()
    }

    fun choisirPeriodeReleve(p: PeriodeReleve) {
        periodeReleve = p
        lireReleve()
        if (relevesEquipe != null) lireRelevesEquipe()
    }

    /** (du, au) au format AAAA-MM-JJ, ou (null, null) pour les 30 derniers jours (défaut du serveur). */
    fun bornesReleve(p: PeriodeReleve = periodeReleve): Pair<String?, String?> {
        val aujourdhui = java.time.LocalDate.now()
        return when (p) {
            PeriodeReleve.TRENTE_JOURS -> null to null
            PeriodeReleve.CE_MOIS -> aujourdhui.withDayOfMonth(1).toString() to aujourdhui.toString()
            PeriodeReleve.MOIS_DERNIER -> aujourdhui.minusMonths(1).let { it.withDayOfMonth(1).toString() to it.withDayOfMonth(it.lengthOfMonth()).toString() }
            PeriodeReleve.CETTE_ANNEE -> aujourdhui.withDayOfYear(1).toString() to aujourdhui.toString()
        }
    }

    fun lireReleve() {
        releveEnCours = true
        releveErreur = null
        viewModelScope.launch {
            val (du, au) = bornesReleve()
            when (val r = app.api.monReleve(du, au)) {
                is Reponse.Ok -> releve = r.valeur
                is Reponse.Refus -> releveErreur = r.message
                is Reponse.Injoignable -> releveErreur = "Pas de réseau : relevé non actualisé."
            }
            releveEnCours = false
        }
    }

    /** Ajoute un péage, un stationnement ou un autre justificatif (photo) à une sortie terminée. */
    fun ajouterJustificatif(ligne: String, nature: String, montant: String, photo: ByteArray?, fini: (Boolean) -> Unit) {
        releveErreur = null
        viewModelScope.launch {
            when (val r = app.api.ajouterFrais(ligne, nature, if (nature == "AUTRE") "" else montant.trim(), photo)) {
                is Reponse.Ok -> { releveMessage = "Justificatif ajouté."; fini(true); lireReleve() }
                is Reponse.Refus -> { releveErreur = r.message; fini(false) }
                is Reponse.Injoignable -> { releveErreur = "Pas de réseau : réessayez avec le réseau."; fini(false) }
            }
        }
    }

    suspend fun octetsJustificatif(id: String) = app.api.justificatif(id)

    /** Un geste du relevé : message en cas de succès, relecture du relevé, rappel au formulaire. */
    private fun gesteReleve(succes: String, appel: suspend () -> Reponse<*>, fini: (Boolean) -> Unit = {}) {
        releveErreur = null
        releveMessage = null
        viewModelScope.launch {
            when (val r = appel()) {
                is Reponse.Ok -> { releveMessage = succes; fini(true); lireReleve(); if (relevesEquipe != null) lireRelevesEquipe() }
                is Reponse.Refus -> { releveErreur = r.message; fini(false) }
                is Reponse.Injoignable -> { releveErreur = "Pas de réseau : réessayez avec le réseau."; fini(false) }
            }
        }
    }

    /** Ajoute une sortie oubliée, ou corrige une sortie (`origine` : la ligne avant correction). */
    fun enregistrerSortie(b: fr.assistacrise.mobile.domaine.BrouillonSortie, origine: fr.assistacrise.mobile.domaine.BrouillonSortie?, fini: (Boolean) -> Unit) {
        b.manque()?.let { releveErreur = it; fini(false); return }
        val id = b.id
        if (id == null) gesteReleve("Sortie ajoutée.", { app.api.completerSortie(b.champs()) }, fini)
        else gesteReleve("Sortie corrigée.", { app.api.corrigerSortie(id, b.champs(origine)) }, fini)
    }

    fun retirerSortie(id: String) = gesteReleve("Sortie retirée.", { app.api.retirerSortie(id) })

    fun retirerFrais(ligne: String, frais: String) = gesteReleve("Justificatif retiré.", { app.api.retirerFrais(ligne, frais) })

    fun ajouterVehicule(genre: String, libelle: String, immatriculation: String, puissanceCv: String, fini: (Boolean) -> Unit) =
        gesteReleve("Véhicule enregistré.", { app.api.ajouterVehicule(genre, libelle, immatriculation, puissanceCv) }, fini)

    fun retirerVehicule(id: String) = gesteReleve("Véhicule retiré.", { app.api.retirerVehicule(id) })

    fun renoncer(a: fr.assistacrise.mobile.domaine.AssociationReleve, adresse: String, fini: (Boolean) -> Unit) =
        gesteReleve("Demande envoyée au bureau de votre association.", { app.api.renoncer(a.institution, a.annee, adresse) }, fini)

    suspend fun recuFiscal(abandon: String) = app.api.recuFiscal(abandon)

    // La relecture par l'encadrement : valider, ou renvoyer avec ce qui est à revoir.
    var relevesEquipe by mutableStateOf<fr.assistacrise.mobile.domaine.RelevesEquipe?>(null); private set

    fun lireRelevesEquipe() {
        viewModelScope.launch {
            val (du, au) = bornesReleve()
            when (val r = app.api.relevesEquipe(du, au)) {
                is Reponse.Ok -> relevesEquipe = r.valeur
                is Reponse.Refus -> releveErreur = r.message
                is Reponse.Injoignable -> releveErreur = "Pas de réseau : relevés de l'équipe non actualisés."
            }
        }
    }

    fun relire(ligne: String, geste: String, remarque: String = "", fini: (Boolean) -> Unit = {}) =
        gesteReleve(if (geste == "valider") "Ligne validée." else "Ligne renvoyée avec votre remarque.",
            { app.api.relire(ligne, geste, remarque) }, fini)

    suspend fun releveKmPdf(institution: String): Reponse<ByteArray> {
        val r = releve
        val (du, au) = if (r != null) r.du to r.au else bornesReleve().let { (d, a) -> (d ?: "") to (a ?: "") }
        return app.api.releveKmPdf(institution, du, au)
    }

    /** Couches météo de la carte : rien n'est lu si aucune n'est cochée. */
    suspend fun lireMeteo(couches: Set<fr.assistacrise.mobile.donnees.DepotMeteo.Couche>, emprise: fr.assistacrise.mobile.donnees.DepotMeteo.Emprise,
                           heuresTombees: Int, heuresAttendues: Int) =
        app.meteo.lire(couches, emprise, dernierePosition(), heuresTombees, heuresAttendues)

    fun fermerConversationRadio() {
        aller(origineConversationRadio)
    }

    fun nomDuContactRadio(cle: String) = app.messagerieRadio.nomDuContact(cle)

    /** Notifier, ou non, les messages d'un canal radio (les messages directs le sont toujours). */
    fun canalRadioNotifie(cle: String) = app.messagerieRadio.notifie(cle)
    fun notifierCanalRadio(cle: String, oui: Boolean) = app.messagerieRadio.notifier(cle, oui)

    fun ecrireALaRadio(cle: String, texte: String, repondA: Long = 0) {
        viewModelScope.launch {
            val ok = app.messagerieRadio.envoyer(cle, texte, repondA)
            if (!ok) message = "La radio n'a pas pris le message (radio déconnectée, ou contact inconnu)."
        }
    }

    fun reactionRadioPossible(cle: String, m: fr.assistacrise.mobile.domaine.MessageConversationRadio) = app.messagerieRadio.reactionPossible(cle, m)

    /** Renvoie un message radio non remis (28/11/2026). */
    /** Bouton « Reçu » (03/12/2026) : « ✓ R-xxxx » sur le canal du message. */
    fun recuPossible(cle: String, m: fr.assistacrise.mobile.domaine.MessageConversationRadio): Boolean =
        app.messagerieRadio.recuPossible(cle, m)

    fun accuserALaRadio(cle: String, m: fr.assistacrise.mobile.domaine.MessageConversationRadio) {
        viewModelScope.launch {
            if (!app.messagerieRadio.accuserReception(cle, m)) message = "La radio n'a pas pris le « reçu » (radio déconnectée ?)."
        }
    }

    fun renvoyerALaRadio(cle: String, m: fr.assistacrise.mobile.domaine.MessageConversationRadio) {
        viewModelScope.launch {
            if (!app.messagerieRadio.renvoyer(cle, m)) message = "La radio n'a pas pris le message (radio déconnectée, ou contact inconnu)."
        }
    }

    /** Un lien MeshCore (contact ou canal) lu par le scanner, à confirmer dans la radio avancée. */
    var lienRadioEnAttente by mutableStateOf<String?>(null)

    /** La position du téléphone, pour un point de repère ou une position fixe de la radio. */
    fun positionDuTelephone(): Pair<Double, Double>? = dernierePosition()

    /** Réagit d'un émoji à un message radio (26/11/2026). */
    fun reagirALaRadio(cle: String, m: fr.assistacrise.mobile.domaine.MessageConversationRadio, emoji: String) {
        viewModelScope.launch {
            if (!app.messagerieRadio.reagirA(cle, m, emoji)) message = "La radio n'a pas pris la réaction (radio déconnectée, ou contact inconnu)."
        }
    }

    fun relireLaRadio() { viewModelScope.launch { if (!liaisonChoisie.relireAvance()) message = "La radio n'est pas prête." } }

    /** Le journal des messages de terrain envoyés de ce téléphone. */
    val journalTerrain = app.terrain.journal

    /**
     * Un message de terrain en un geste (22/11/2026). Part par la file : données si le
     * serveur répond, sinon sur le canal radio de l'équipe. La position est jointe si on en
     * connaît une (celle du suivi, ou la dernière du téléphone).
     */
    fun envoyerMessageTerrain(type: TypeMessageTerrain, dossier: fr.assistacrise.mobile.domaine.Dossier?, texte: String = "", nombre: Int? = null) {
        viewModelScope.launch {
            // L'équipe du dossier porte le message par radio ; à défaut, la première de mes équipes.
            val equipe = dossier?.equipe?.let { id -> equipes.value.firstOrNull { it.id == id } } ?: equipes.value.firstOrNull()
            val position = dernierePosition()
            val envoye = try {
                app.terrain.envoyer(type, dossier?.mission, equipe?.id, texte, nombre, position?.first, position?.second, dossier?.id)
            } catch (e: IllegalArgumentException) {
                message = e.message; return@launch
            }
            message = if (type.prioritaire) "${type.libelle} : envoyé en priorité." else "${type.libelle} : envoyé."
            // Le premier essai n'attend ni la relève en cours ni le reste de la file : au serveur
            // s'il répond, sinon tout de suite sur le canal radio de l'équipe.
            runCatching { app.synchro.envoyerEnPriorite(envoye.action) }
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
        }
    }

    /**
     * Un besoin relevé sur place (27/11/2026) : famille, pour qui, animaux, quelques mots. Part
     * comme tout message de terrain (données, sinon radio de l'équipe), position comprise ; le
     * poste de commandement en fait une demande.
     */
    fun releverBesoin(dossier: fr.assistacrise.mobile.domaine.Dossier, code: String, beneficiaire: String?, categorie: String?, note: String) {
        val position = dernierePosition()
        val texte = fr.assistacrise.mobile.domaine.Classement.besoin(code, beneficiaire, categorie, position?.first, position?.second, note)
        envoyerMessageTerrain(TypeMessageTerrain.BESOIN, dossier, texte)
    }

    @android.annotation.SuppressLint("MissingPermission")   // vérifiée juste avant
    private fun dernierePosition(): Pair<Double, Double>? {
        app.suivi.etat.value.dernierEnvoi?.let { return it.latitude to it.longitude }
        if (!ServiceTerrain.positionAutorisee(app)) return null
        val lm = app.getSystemService(android.location.LocationManager::class.java) ?: return null
        return listOf(android.location.LocationManager.GPS_PROVIDER, android.location.LocationManager.NETWORK_PROVIDER)
            .mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }
            .maxByOrNull { it.time }?.let { it.latitude to it.longitude }
    }

    /**
     * Circuit feu (24/11/2026) : le binôme déclare son point d'eau (en route, pompe en place,
     * fermé). Le geste part par la file ; sans réseau, « actif » part aussi par radio sur le
     * canal de crise, que la cellule entend.
     */
    fun declarerPointEau(mission: Mission, etat: fr.assistacrise.mobile.domaine.EtatPointEau) {
        val point = mission.pointEau ?: return
        viewModelScope.launch {
            app.pointsEau.declarerEtat(point.id, etat.name, java.time.Instant.now().toString(), "Point d'eau ${point.nom} — ${etat.libelle}")
            synchroniser(force = true, bavard = false)
            val resteEnFile = file.value.any { it.genre == ActionEnAttente.GENRE_ETAT_POINT_EAU && it.cible == point.id }
            if (resteEnFile && etat != fr.assistacrise.mobile.domaine.EtatPointEau.EN_ROUTE) {
                val equipe = equipes.value.firstOrNull { it.id in mission.equipes } ?: equipes.value.firstOrNull()
                val parRadio = equipe?.let {
                    runCatching { app.radio.envoyerAEquipe(it, "Point d'eau ${point.nom} ${if (etat.name == "ACTIF") "ACTIF, remplissage possible" else "FERMÉ"}") }.getOrNull()
                }
                message = if (parRadio != null) "Pas de réseau : annoncé par radio sur le canal de crise ; l'état partira au retour du réseau."
                          else "Pas de réseau : l'état partira dès que le réseau reviendra. Prévenez la cellule par radio."
            } else if (!resteEnFile) {
                message = "Point d'eau ${point.nom} : ${etat.libelle.lowercase()}. La cellule est prévenue."
            }
        }
    }

    fun declarerStatut(mission: Mission, statut: StatutMission) {
        viewModelScope.launch {
            app.depot.declarerStatut(mission, statut)   // sur disque avant tout envoi
            synchroniser(force = true, bavard = false)
        }
    }

    fun ecarter(idAction: String) {
        viewModelScope.launch {
            // Une photo écartée ne laisse pas ses octets derrière elle.
            file.value.firstOrNull { it.id == idAction }?.let {
                app.dossiers.oublierLesOctets(it); app.degats.oublierLesOctets(it)
                app.pointsEau.oublierLesOctets(it); app.animaux.oublierLesOctets(it)
            }
            app.file.retirer(idAction)
        }
    }

    /** L'appareil photo a rendu la main, mais le fichier de la prise n'est plus connu de l'écran. */
    fun photoPerdue() { message = Photographe.PRISE_PERDUE }

    /** Une action refusée repart (après une reconnexion, ou une fois corrigé ce qui manquait). */
    fun reessayer(idAction: String) {
        viewModelScope.launch {
            app.file.reessayer(idAction)
            synchroniser(force = true, bavard = true)
        }
    }

    /** La file d'un lancement précédent n'a pas pu être relue : la personne l'a lu. */
    val fileIllisible = app.file.illisible
    fun fileIllisibleVue() { viewModelScope.launch { app.file.oublierLIllisible() } }

    /**
     * Envoie la file puis relit les missions. `bavard` : dire le résultat à la personne
     * (elle l'a demandé) ; sinon l'indicateur de lien suffit — on n'affiche pas une erreur
     * toutes les quinze secondes à quelqu'un qui est dans un tunnel.
     */
    private suspend fun synchroniser(force: Boolean, bavard: Boolean) = verrouSynchro.withLock {
        synchronisation = true
        try {
            app.synchro.envoyerLaFile(force)
            // Relève groupée (30/11/2026) : les lectures de la relève précédente partent en un
            // seul envoi, APRÈS la file pour qu'elles voient ce qui vient d'être envoyé. Le code
            // qui suit ne change pas : chaque lecture déjà préchargée est servie sans réseau.
            app.api.commencerReleve()
            app.api.prechargerReleve()
            val r = app.depot.rafraichir()
            app.lien.echange(r !is Reponse.Injoignable)
            when (r) {
                is Reponse.Ok -> {
                    app.api.moi()
                    val e = app.equipes.rafraichir()
                    // Marqueurs du central et manifestations du jour (27/11/2026) : avant le suivi,
                    // qui regarde aussi les présences en manifestation.
                    app.carteTerrain.rafraichir()
                    piloterLeSuivi(if (e is Reponse.Ok) equipes.value else null)
                    app.citoyen.rafraichir()
                    // Les points du périmètre seulement (27/11/2026) : la crise en cours, sinon celles
                    // de ma commune — plus ceux de toutes les crises ouvertes, à 359 km.
                    app.points.rafraichir(app.carteTerrain.perimetre.value.crises.map { it.id })
                    // Les points d'eau autour de la zone (15 km) et de ma position (5 km).
                    app.pointsEau.rafraichirAutour(centresDesPointsEau())
                    verifierZoneHorsLigne()
                    // Les dossiers de mes équipes : ils s'affichent sous les missions, et sur la carte.
                    if (equipes.value.isNotEmpty()) {
                        if (app.benevole.chargerLesDossiers(equipes.value.map { it.id }.toSet()) is Reponse.Ok) {
                            // Ce qui n'est plus à faire quitte le téléphone, photos et commentaires compris.
                            app.dossiers.garderSeulement(app.benevole.dossiers.value.map { it.id }.toSet())
                            app.dossiers.preparerConsignes(app.benevole.dossiers.value)
                        }
                    } else if (e is Reponse.Ok) app.dossiers.preparerConsignes(emptyList())   // plus d'équipe, plus de consignes
                    compte.value?.id?.let { app.benevole.chargerLesMobilisations(it) }
                    // Les satellites de mon institution, gardés pour le jour où le central se tait.
                    if (app.serveur.satellite.value == null) {
                        (app.api.satellitesLocaux() as? Reponse.Ok)?.let { app.serveur.retenirConnus(it.valeur) }
                    }
                    veiller()
                    synchroniserLeCoffre(force = false)
                    radioParInternet()
                    // Un code de preuve reçu par radio hors réseau part maintenant.
                    runCatching { app.preuves.reprendre() }
                }
                is Reponse.Refus -> if (r.code == 401) {
                    // Session refusée (compte désactivé, tablette déclarée perdue) : le plan gardé
                    // hors ligne part avec elle (04/12/2026).
                    if (Poste.pilotage) app.depotCoffre.toutEffacer()
                    // La session a été fermée par le client : retour à la connexion, en le disant.
                    aller(Ecran.CONNEXION)
                    message = r.message
                } else if (bavard) message = r.message
                is Reponse.Injoignable -> {
                    piloterLeSuivi(null)
                    if (bavard) message = r.message
                }
            }
        } finally {
            // Même si la relève est interrompue : rien de préchargé ne doit survivre et servir
            // plus tard une donnée vieillie.
            kotlinx.coroutines.withContext(kotlinx.coroutines.NonCancellable) { app.api.finirReleve() }
            synchronisation = false
        }
    }

    // --- Notifications --------------------------------------------------------------------

    /**
     * Se présente au serveur, puis relève ce qui est nouveau. Ce que la personne a déjà sous
     * les yeux ne sonne pas : faire vibrer le téléphone pour le message qu'elle est en train
     * de lire, c'est lui apprendre à couper les notifications.
     */
    private suspend fun veiller() {
        app.notifications.presenter("ANDROID", BuildConfig.VERSION_NAME, app.alertes.autorisees, compte.value?.id.orEmpty(),
            "${BuildConfig.CLE_APPLICATION}.${BuildConfig.POSTE}")
        app.veille.relever(relire = false) { alerte -> faireSonner(alerte) }
        nonVues = app.notifications.nonVues()
    }

    /** Ce qu'on a sous les yeux ne sonne pas : faire vibrer pour le message qu'on lit, c'est
     * apprendre à couper les notifications. */
    private suspend fun faireSonner(alerte: Alerte): Boolean {
        val sousLesYeux = visible && when (alerte.genre) {
            Alerte.Genre.MESSAGE -> ecran == Ecran.MESSAGERIE && equipeOuverte == alerte.cible
            Alerte.Genre.NOTIFICATION -> ecran == Ecran.NOTIFICATIONS
            Alerte.Genre.MISSION -> ecran == Ecran.MISSIONS
            Alerte.Genre.DOSSIER -> ecran == Ecran.DOSSIER && dossierOuvert == alerte.cible
        }
        return if (sousLesYeux) {
            if (alerte.genre == Alerte.Genre.NOTIFICATION) app.notifications.noter(Etape.VUE, listOf(alerte.cible))
            true
        } else app.alertes.afficher(alerte)
    }

    /** La personne ouvre la liste : tout ce qui y figure est désormais « vu ». */
    fun ouvrirNotifications() {
        ecran = Ecran.NOTIFICATIONS
        viewModelScope.launch {
            app.notifications.rafraichir()
            val aVoir = notifications.value.filter { it.dateVue == null }
            aVoir.forEach { app.alertes.retirer("n:${it.id}") }
            app.notifications.noter(Etape.VUE, aVoir.map { it.id })
            nonVues = app.notifications.nonVues()
        }
    }

    /** Elle en ouvre une : « lue ». */
    fun ouvrirNotification(id: String) {
        notificationOuverte = id
        ecran = Ecran.NOTIFICATION
        app.alertes.retirer("n:$id")
        viewModelScope.launch {
            app.notifications.noter(Etape.LUE, listOf(id))
            nonVues = app.notifications.nonVues()
        }
    }

    /** On a touché une notification du système : aller là où elle mène. */
    fun ouvrirDepuisAlerte(genre: String?, cible: String?) {
        if (compte.value == null || cible == null) return
        when (genre) {
            Alerte.Genre.NOTIFICATION.name -> ouvrirNotification(cible)
            Alerte.Genre.MESSAGE.name ->
                if (cible.startsWith(MessagerieRadio.CIBLE)) ouvrirConversationRadio(cible.removePrefix(MessagerieRadio.CIBLE))
                else { equipeOuverte = cible; ecran = Ecran.MESSAGERIE }
            Alerte.Genre.MISSION.name -> ecran = Ecran.MISSIONS
            Alerte.Genre.DOSSIER.name -> ouvrirDossier(cible)
        }
    }

    /** « Je ne suis pas disponible sur cette période » : une réponse, et elle exige le serveur. */
    fun repondreNon(notification: Notification) {
        val campagne = notification.campagne ?: return
        chargement = true
        viewModelScope.launch {
            when (val r = app.benevole.repondreIndisponible(campagne.id)) {
                is Reponse.Ok -> { app.notifications.rafraichir(); message = "C'est noté : vous ne serez pas relancé." }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : votre réponse n'est pas partie. Réessayez dès que vous captez."
            }
            chargement = false
        }
    }

    // --- Le bénévole : disponibilités, fiche, dossiers ------------------------------------------

    /** `campagne` : la grille s'ouvre sur SA période, et chaque case cochée lui vaut réponse. */
    fun ouvrirDisponibilites(campagne: String? = null) {
        ecran = Ecran.DISPONIBILITES
        chargerEcran { app.benevole.chargerLaGrille(campagne) }
    }

    fun basculerCreneau(date: String, creneau: Creneau?, disponible: Boolean) {
        if (caseEnCours != null) return
        caseEnCours = "$date|${creneau?.name ?: ""}"
        viewModelScope.launch {
            when (val r = app.benevole.declarer(date, creneau, disponible)) {
                is Reponse.Ok -> if (grille.value?.campagne != null) app.notifications.rafraichir()
                is Reponse.Refus -> message = r.message
                // La case n'a pas bougé, et on dit pourquoi : pas de disponibilité imaginaire.
                is Reponse.Injoignable -> message = "Pas de réseau : ce créneau n'est pas enregistré."
            }
            caseEnCours = null
        }
    }

    fun ouvrirFiche() {
        ecran = Ecran.FICHE
        formulaireFiche = EtatFormulaire()
        val id = compte.value?.id ?: return
        chargerEcran { app.benevole.chargerLaFiche(id) }
    }

    fun enregistrerFiche(saisie: Fiche) {
        formulaireFiche = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            formulaireFiche = when (val r = app.benevole.enregistrerLaFiche(saisie)) {
                is Reponse.Ok -> { message = "Fiche enregistrée."; EtatFormulaire() }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message, champs = r.champs)
                is Reponse.Injoignable -> EtatFormulaire(erreur = "Pas de réseau : votre fiche n'est pas enregistrée.")
            }
        }
    }

    // --- Manifestations d'association (26/11/2026) ----------------------------------------
    var manifestations by mutableStateOf<List<fr.assistacrise.mobile.domaine.ManifestationAsso>>(emptyList()); private set
    /** La manifestation dépliée, avec ses postes. */
    var manifestationOuverte by mutableStateOf<fr.assistacrise.mobile.domaine.ManifestationAsso?>(null); private set

    fun ouvrirManifestations() {
        ecran = Ecran.MANIFESTATIONS
        manifestationOuverte = null
        chargerEcran {
            when (val r = app.api.manifestations()) {
                is Reponse.Ok -> { manifestations = r.valeur; app.carteTerrain.gardeLaListe(r.valeur); Reponse.Ok(Unit) }
                is Reponse.Refus -> r
                is Reponse.Injoignable -> {
                    // Sans réseau (26/11/2026) : la dernière liste lue, sinon mes manifestations à venir.
                    manifestations = app.carteTerrain.liste.value.ifEmpty { app.carteTerrain.aVenir.value }
                    r
                }
            }
        }
    }

    fun deplierManifestation(id: String?) {
        if (id == null || manifestationOuverte?.id == id) { manifestationOuverte = null; return }
        viewModelScope.launch {
            when (val r = app.api.manifestation(id)) {
                is Reponse.Ok -> manifestationOuverte = r.valeur
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> app.carteTerrain.detailGarde(id)?.let {
                    manifestationOuverte = it
                    message = "Pas de réseau : détail tel qu'il était à la dernière lecture."
                } ?: run { message = "Pas de réseau : réessayez plus tard." }
            }
        }
    }

    fun inscriptionPoste(poste: fr.assistacrise.mobile.domaine.PosteManifestation, inscrire: Boolean) {
        viewModelScope.launch {
            when (val r = app.api.inscriptionPoste(poste.id, inscrire)) {
                is Reponse.Ok -> {
                    manifestationOuverte = r.valeur
                    val p = r.valeur.postes.firstOrNull { it.id == poste.id }
                    message = when {
                        !inscrire -> "Désistement enregistré."
                        p?.monStatut == "LISTE_ATTENTE" -> "Poste complet : vous êtes sur la liste d'attente${p.monRangAttente?.let { " (n° $it)" } ?: ""}."
                        else -> "Inscription enregistrée."
                    }
                    (app.api.manifestations() as? Reponse.Ok)?.let { manifestations = it.valeur }
                }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : l'inscription n'est pas partie."
            }
        }
    }

    // --- Le bureau gère ses postes depuis le téléphone (17/12/2026), comme sur le site ------

    private fun apresGesteBureau(r: Reponse<fr.assistacrise.mobile.domaine.ManifestationAsso>, ok: String) {
        when (r) {
            is Reponse.Ok -> {
                manifestationOuverte = r.valeur
                message = ok
                viewModelScope.launch { (app.api.manifestations() as? Reponse.Ok)?.let { manifestations = it.valeur } }
            }
            is Reponse.Refus -> message = r.message
            is Reponse.Injoignable -> message = "Pas de réseau : rien n'est parti."
        }
    }

    /** Le bureau inscrit un membre (en liste d'attente si le poste est complet) ou le désinscrit. */
    fun inscrireMembre(poste: fr.assistacrise.mobile.domaine.PosteManifestation, membre: String, nom: String, inscrire: Boolean) {
        viewModelScope.launch {
            val r = app.api.inscriptionPoste(poste.id, inscrire, membre)
            val statut = (r as? Reponse.Ok)?.valeur?.postes?.firstOrNull { it.id == poste.id }
                ?.inscrits?.firstOrNull { it.utilisateur == membre }?.statut
            apresGesteBureau(r, when {
                !inscrire -> "$nom est désinscrit, et prévenu."
                statut == "LISTE_ATTENTE" -> "Poste complet : $nom est en liste d'attente."
                else -> "$nom est inscrit, et prévenu."
            })
        }
    }

    fun pointer(inscrit: fr.assistacrise.mobile.domaine.InscritPoste, present: Boolean) {
        viewModelScope.launch {
            apresGesteBureau(app.api.pointerInscription(inscrit.id, present),
                "${inscrit.nom} : ${if (present) "présent" else "absent"}.")
        }
    }

    /** Horaires saisis « 8h30 » ou « 08:30 », le jour du poste gardé. Null si l'heure est illisible. */
    private fun changerHeure(iso: String, saisie: String): String? {
        val m = Regex("^\\s*(\\d{1,2})\\s*[h:H.]\\s*(\\d{0,2})\\s*$").find(saisie) ?: return null
        val h = m.groupValues[1].toInt()
        val mn = m.groupValues[2].ifBlank { "0" }.toInt()
        if (h > 23 || mn > 59) return null
        return runCatching {
            java.time.OffsetDateTime.parse(iso).atZoneSameInstant(java.time.ZoneId.systemDefault())
                .withHour(h).withMinute(mn).withSecond(0).withNano(0).toOffsetDateTime().toString()
        }.getOrNull()
    }

    /** Le bureau corrige un poste. Les inscrits sont prévenus si les horaires changent. */
    fun modifierPoste(poste: fr.assistacrise.mobile.domaine.PosteManifestation, intitule: String, debut: String, fin: String,
                      places: String, remarque: String): Boolean {
        val d = changerHeure(poste.debut, debut)
        val f = changerHeure(poste.fin, fin)
        val n = places.trim().toIntOrNull()
        when {
            intitule.isBlank() -> { message = "Donnez un intitulé au poste."; return false }
            d == null || f == null -> { message = "Heures attendues sous la forme 8h30."; return false }
            n == null || n < 1 -> { message = "Nombre de places : un entier, au moins 1."; return false }
        }
        viewModelScope.launch {
            apresGesteBureau(app.api.modifierPoste(poste.id, intitule.trim(), d!!, f!!, n!!, remarque.trim()), "Poste modifié.")
        }
        return true
    }

    // --- Le local, ouvert par son étiquette QR (17/12/2026) ---------------------------------
    var localOuvert by mutableStateOf<fr.assistacrise.mobile.domaine.ContenuLocal?>(null); private set

    // --- Parc radio (17/12/2026) -------------------------------------------------------------

    var mesRadios by mutableStateOf<fr.assistacrise.mobile.domaine.MesRadios?>(null); private set
    var radioOuverte by mutableStateOf<fr.assistacrise.mobile.domaine.MaterielRadio?>(null); private set

    fun ouvrirRadios() {
        ecran = Ecran.RADIOS
        radioOuverte = null
        message = null
        chargerEcran {
            when (val r = app.api.mesRadios()) {
                is Reponse.Ok -> { mesRadios = r.valeur; Reponse.Ok(Unit) }
                is Reponse.Refus -> r
                is Reponse.Injoignable -> r
            }
        }
    }

    fun ouvrirRadio(id: String) {
        ecran = Ecran.RADIOS
        message = null
        chargerEcran {
            when (val r = app.api.ficheRadio(id)) {
                is Reponse.Ok -> { radioOuverte = r.valeur; Reponse.Ok(Unit) }
                is Reponse.Refus -> Reponse.Refus(r.code, "Ce matériel n'appartient pas à vos structures.")
                is Reponse.Injoignable -> r
            }
        }
    }

    fun fermerRadio() {
        if (radioOuverte != null) { radioOuverte = null; if (mesRadios == null) ouvrirRadios(); return }
        aller(Ecran.COMPTE)
    }

    fun radioProgrammee() {
        val r = radioOuverte ?: return
        viewModelScope.launch {
            when (val rep = app.api.radioProgrammee(r.id)) {
                is Reponse.Ok -> { message = "Programmation notée."; ouvrirRadio(r.id) }
                is Reponse.Refus -> message = rep.message
                is Reponse.Injoignable -> message = "Pas de réseau : réessayez plus tard."
            }
        }
    }

    // --- Programmer une radio mesh avec son plan (17/12/2026) ------------------------------

    /** Le plan à écrire sur la radio connectée, et ce qui changerait. */
    data class Programmation(
        val radio: fr.assistacrise.mobile.domaine.MaterielRadio,
        val protocole: fr.assistacrise.mobile.lien.Protocole,
        val plan: fr.assistacrise.mobile.domaine.PlanMeshServeur? = null,
        val ecritures: List<fr.assistacrise.mobile.domaine.EcriturePlan> = emptyList(),
        /** Les réglages radio du plan diffèrent de ceux de la radio. */
        val reglagesDifferents: Boolean = false,
        val enCours: Boolean = false,
        val erreur: String? = null,
        val fait: String? = null,
    )
    var programmation by mutableStateOf<Programmation?>(null); private set

    /** La radio connectée à l'application pour ce protocole, prête. */
    fun radioConnectee(protocole: fr.assistacrise.mobile.lien.Protocole): Boolean =
        app.radio.pour(protocole).piloteCourant?.prete == true

    fun ouvrirProgrammation(radio: fr.assistacrise.mobile.domaine.MaterielRadio, protocole: fr.assistacrise.mobile.lien.Protocole) {
        programmation = Programmation(radio, protocole, enCours = true)
        viewModelScope.launch {
            // Ouverte par son QR code, la fiche arrive sans la liste des plans : on la lit.
            val plans = mesRadios?.plans ?: (app.api.mesRadios() as? Reponse.Ok)?.valeur?.also { mesRadios = it }?.plans.orEmpty()
            val planId = fr.assistacrise.mobile.domaine.ProgrammationPlan.planDe(radio, plans)?.id ?: radio.planId
            if (planId == null) { programmation = programmation?.copy(enCours = false, erreur = "Cette radio n'a pas de plan de canaux."); return@launch }
            when (val r = app.api.planMesh(planId, radio.id)) {
                is Reponse.Ok -> {
                    if (!r.valeur.cles) { programmation = programmation?.copy(enCours = false, erreur = "Les clés de ce plan sont réservées à qui détient la radio ou gère le parc."); return@launch }
                    val liaison = app.radio.pour(protocole)
                    if (liaison.piloteCourant?.prete != true) {
                        programmation = programmation?.copy(plan = r.valeur, enCours = false,
                            erreur = "Connectez d'abord la radio ${protocole.libelle} (Compte > Radio), puis revenez ici.")
                        return@launch
                    }
                    preparation.relire(liaison)
                    recalculerProgrammation(r.valeur)
                }
                is Reponse.Refus -> programmation = programmation?.copy(enCours = false, erreur = r.message)
                is Reponse.Injoignable -> programmation = programmation?.copy(enCours = false, erreur = "Pas de réseau : les clés du plan viennent du serveur.")
            }
        }
    }

    private fun recalculerProgrammation(plan: fr.assistacrise.mobile.domaine.PlanMeshServeur) {
        val p = programmation ?: return
        val pilote = app.radio.pour(p.protocole).piloteCourant ?: return
        val entrees = if (p.protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE) plan.meshcore else plan.meshtastic
        programmation = p.copy(plan = plan, enCours = false, erreur = null,
            ecritures = fr.assistacrise.mobile.domaine.ProgrammationPlan.ecritures(entrees, preparation.table(pilote), preparation.total(pilote)),
            reglagesDifferents = preparation.reglagesRadio(pilote, plan).isNotEmpty())
    }

    fun validerProgrammation(reglerRadio: Boolean) {
        val p = programmation ?: return
        val plan = p.plan ?: return
        programmation = p.copy(enCours = true)
        viewModelScope.launch {
            val (ok, texte) = preparation.appliquerPlan(app.radio.pour(p.protocole), plan, p.ecritures, reglerRadio)
            var fin = texte
            if (ok) {
                fin += when (val r = app.api.radioProgrammee(p.radio.id)) {
                    is Reponse.Ok -> " Programmation notée (version ${plan.version})."
                    else -> " La programmation n'a pas pu être notée auprès du serveur : touchez « Je l'ai programmée » plus tard."
                }
            }
            programmation = programmation?.copy(enCours = false, fait = if (ok) fin else null, erreur = if (ok) null else fin)
        }
    }

    fun fermerProgrammation() {
        val fait = programmation?.fait != null
        val radio = programmation?.radio
        programmation = null
        if (fait && radio != null) ouvrirRadio(radio.id)
    }

    fun signalerPanneRadio(commentaire: String) {
        val r = radioOuverte ?: return
        viewModelScope.launch {
            when (val rep = app.api.panneRadio(r.id, commentaire)) {
                is Reponse.Ok -> { message = "Panne signalée : le matériel est retiré du service."; ouvrirRadio(r.id) }
                is Reponse.Refus -> message = rep.message
                is Reponse.Injoignable -> message = "Pas de réseau : réessayez plus tard."
            }
        }
    }

    /** Une connexion à part pour la page web du poste ; à défaut (serveur ancien), celle de
     * l'application, comme avant. */
    suspend fun jetonsPageSepares(): Pair<String, String>? = when (val r = app.api.jetonsPage()) {
        is Reponse.Ok -> r.valeur
        is Reponse.Refus -> if (r.code == 404) jetonsPourPage() else null
        is Reponse.Injoignable -> jetonsPourPage()
    }

    fun ouvrirLocal(id: String) {
        ecran = Ecran.VEHICULES
        vehiculeOuvert = null
        formulaireControle = null
        chargerEcran {
            when (val r = app.api.contenuLocal(id)) {
                is Reponse.Ok -> { localOuvert = r.valeur; Reponse.Ok(Unit) }
                is Reponse.Refus -> Reponse.Refus(r.code, "Ce local n'est pas dans vos associations.")
                is Reponse.Injoignable -> r
            }
        }
    }

    fun ouvrirInterventions() {
        ecran = Ecran.INTERVENTIONS
        chargerEcran {
            // Mes équipes d'abord : affecté il y a une minute, je dois voir les dossiers tout de suite.
            app.equipes.rafraichir()
            app.benevole.chargerLesDossiers(equipes.value.map { it.id }.toSet())
        }
    }

    fun definirStatutDossier(dossier: Dossier, statut: String) {
        viewModelScope.launch {
            when (val r = app.benevole.definirStatut(dossier, statut)) {
                is Reponse.Ok -> Unit
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : le statut n'a pas changé."
            }
        }
    }

    // --- Mon compte : profil, mot de passe, documents -----------------------------------------

    var formulaireProfil by mutableStateOf(EtatFormulaire()); private set
    var formulaireMotDePasse by mutableStateOf(EtatFormulaire()); private set
    var depotDocument by mutableStateOf(EtatFormulaire()); private set

    fun ouvrirMonCompte() {
        ecran = Ecran.MON_COMPTE
        formulaireProfil = EtatFormulaire(); formulaireMotDePasse = EtatFormulaire(); depotDocument = EtatFormulaire()
        val id = compte.value?.id ?: return
        chargerEcran {
            app.benevole.chargerLaFiche(id)          // dit si le compte a déjà un mot de passe
            app.benevole.chargerMesDocuments(id)
        }
    }

    fun enregistrerProfil(profil: Profil) {
        if (profil.nom.trim().length < 2) { formulaireProfil = EtatFormulaire(champs = mapOf("last_name" to "Indiquez votre nom.")); return }
        formulaireProfil = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            formulaireProfil = when (val r = app.api.modifierProfil(profil)) {
                is Reponse.Ok -> { message = "Profil enregistré."; EtatFormulaire() }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message, champs = r.champs)
                is Reponse.Injoignable -> EtatFormulaire(erreur = "Pas de réseau : votre profil n'est pas enregistré.")
            }
        }
    }

    /** `ancien == null` : compte sans mot de passe (créé par import), qui en choisit un. */
    // ── Alertes de la commune ──────────────────────────────────────────────────────────────
    // L'abonnement est un consentement : il se donne et se retire ici, pour soi-même. Rien n'en
    // est gardé sur le téléphone — la liste se relit au serveur à chaque ouverture de l'écran.
    var abonnementsAlerte by mutableStateOf<List<AbonnementAlerte>>(emptyList()); private set
    var collectivitesTrouvees by mutableStateOf<List<Collectivite>>(emptyList()); private set
    var erreurAbonnement by mutableStateOf<String?>(null); private set
    /** Dernière recherche lancée : une réponse arrivée après une frappe plus récente est ignorée. */
    private var rechercheDeCollectivite = ""

    fun chargerAbonnementsAlerte() {
        viewModelScope.launch {
            when (val r = app.api.mesAbonnementsAlerte()) {
                is Reponse.Ok -> { abonnementsAlerte = r.valeur; erreurAbonnement = null }
                is Reponse.Refus -> erreurAbonnement = r.message
                is Reponse.Injoignable -> erreurAbonnement = "Pas de réseau : vos abonnements ne peuvent pas être lus pour l'instant."
            }
        }
    }

    fun chercherCollectivites(recherche: String) {
        val q = recherche.trim()
        rechercheDeCollectivite = q
        if (q.length < 2) { collectivitesTrouvees = emptyList(); return }
        viewModelScope.launch {
            val r = app.api.collectivitesPourAlerte(q)
            if (q != rechercheDeCollectivite) return@launch
            if (r is Reponse.Ok) {
                val deja = abonnementsAlerte.map { it.id }.toSet()
                collectivitesTrouvees = r.valeur.filter { it.id !in deja }
            }
        }
    }

    fun sAbonnerAuxAlertes(idCollectivite: String, reussi: () -> Unit) {
        viewModelScope.launch {
            when (val r = app.api.sAbonnerAuxAlertes(idCollectivite)) {
                is Reponse.Ok -> { collectivitesTrouvees = emptyList(); rechercheDeCollectivite = ""; reussi(); chargerAbonnementsAlerte() }
                is Reponse.Refus -> erreurAbonnement = r.message
                is Reponse.Injoignable -> erreurAbonnement = "Pas de réseau : l'abonnement n'est pas enregistré."
            }
        }
    }

    fun seDesabonnerDesAlertes(idCollectivite: String) {
        viewModelScope.launch {
            when (val r = app.api.seDesabonnerDesAlertes(idCollectivite)) {
                is Reponse.Ok -> chargerAbonnementsAlerte()
                is Reponse.Refus -> erreurAbonnement = r.message
                is Reponse.Injoignable -> erreurAbonnement = "Pas de réseau : vous êtes toujours abonné."
            }
        }
    }

    // ── Alertes automatiques : ce que je reçois (18/12/2026) ───────────────────────────────
    var preferencesAlertes by mutableStateOf<PreferencesAlertes?>(null); private set
    var erreurPreferencesAlertes by mutableStateOf<String?>(null); private set

    fun chargerPreferencesAlertes() {
        viewModelScope.launch {
            when (val r = app.api.mesPreferencesAlertes()) {
                is Reponse.Ok -> { preferencesAlertes = r.valeur; erreurPreferencesAlertes = null }
                is Reponse.Refus -> erreurPreferencesAlertes = r.message
                is Reponse.Injoignable -> erreurPreferencesAlertes = "Pas de réseau : vos choix ne peuvent pas être lus pour l'instant."
            }
        }
    }

    fun reglerPreferenceAlertes(canal: String, niveau: String) {
        viewModelScope.launch {
            when (val r = app.api.reglerPreferenceAlertes(canal, niveau)) {
                is Reponse.Ok -> { preferencesAlertes = r.valeur; erreurPreferencesAlertes = null }
                is Reponse.Refus -> erreurPreferencesAlertes = r.message
                is Reponse.Injoignable -> erreurPreferencesAlertes = "Pas de réseau : votre choix n'est pas enregistré."
            }
        }
    }

    fun changerMotDePasse(ancien: String?, nouveau: String, confirmation: String, reussi: () -> Unit) {
        val erreurs = validerMotDePasse(ancien, nouveau, confirmation)
        if (erreurs.isNotEmpty()) { formulaireMotDePasse = EtatFormulaire(champs = erreurs); return }
        formulaireMotDePasse = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            formulaireMotDePasse = when (val r = app.api.changerMotDePasse(ancien, nouveau)) {
                is Reponse.Ok -> {
                    message = "Mot de passe enregistré."
                    compte.value?.id?.let { app.benevole.chargerLaFiche(it) }
                    reussi(); EtatFormulaire()
                }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message, champs = r.champs)
                is Reponse.Injoignable -> EtatFormulaire(erreur = "Pas de réseau : votre mot de passe n'a pas changé.")
            }
        }
    }

    /**
     * Dépose une pièce. Elle part tout de suite ou pas du tout : une pièce d'identité n'attend
     * pas sur un téléphone, même chiffrée, qu'un réseau revienne.
     */
    fun deposerDocument(idCatalogue: String, octets: ByteArray, nomFichier: String, typeMime: String, dateObtention: String?, reussi: () -> Unit) {
        val id = compte.value?.id ?: return
        if (octets.size > 10 * 1024 * 1024) { depotDocument = EtatFormulaire(erreur = "Ce fichier dépasse 10 Mo. Photographiez le document, ou réduisez le fichier."); return }
        depotDocument = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            depotDocument = when (val r = app.benevole.deposerJustificatif(id, idCatalogue, octets, nomFichier, typeMime, dateObtention)) {
                is Reponse.Ok -> { message = "Document déposé. Votre encadrement va le vérifier."; reussi(); EtatFormulaire() }
                is Reponse.Refus -> EtatFormulaire(erreur = r.message, champs = r.champs)
                is Reponse.Injoignable -> EtatFormulaire(erreur = "Pas de réseau : le document n'est pas parti, et rien n'en est gardé sur ce téléphone. Réessayez dès que vous captez.")
            }
        }
    }

    // --- Parc de véhicules : contrôle avant départ (16/12/2026) ------------------------------
    var vehicules by mutableStateOf<List<fr.assistacrise.mobile.domaine.VehiculeParc>>(emptyList()); private set
    /** Le véhicule ouvert (par la liste ou par son étiquette QR). */
    var vehiculeOuvert by mutableStateOf<fr.assistacrise.mobile.domaine.VehiculeParc?>(null); private set
    /** Le contrôle en cours : la liste, puis mes réponses point par point. */
    var formulaireControle by mutableStateOf<fr.assistacrise.mobile.domaine.FormulaireControle?>(null); private set
    var reponsesControle by mutableStateOf<Map<String, fr.assistacrise.mobile.domaine.ReponsePoint>>(emptyMap()); private set
    var envoiControle by mutableStateOf(false); private set
    /** Un sac seul (étiquette QR du sac) : son contrôle, et lui seul. */
    var sectionControle by mutableStateOf(""); private set
    /** COURANT, DEPART (en renfort) ou RETOUR. */
    var momentControle by mutableStateOf("COURANT")
    var hygieneVehicule by mutableStateOf<fr.assistacrise.mobile.domaine.Hygiene?>(null); private set
    var bouteillesVehicule by mutableStateOf<fr.assistacrise.mobile.domaine.Bouteilles?>(null); private set

    fun ouvrirVehicules() {
        ecran = Ecran.VEHICULES
        vehiculeOuvert = null
        localOuvert = null
        formulaireControle = null
        chargerEcran {
            when (val r = app.api.vehicules()) {
                is Reponse.Ok -> { vehicules = r.valeur.filter { it.actif }; Reponse.Ok(Unit) }
                is Reponse.Refus -> r
                is Reponse.Injoignable -> r
            }
        }
    }

    fun ouvrirVehicule(id: String, section: String = "") {
        ecran = Ecran.VEHICULES
        formulaireControle = null
        hygieneVehicule = null
        bouteillesVehicule = null
        sectionControle = section
        chargerEcran {
            when (val r = app.api.vehicule(id)) {
                is Reponse.Ok -> { vehiculeOuvert = r.valeur; if (section.isNotBlank()) commencerControle(); Reponse.Ok(Unit) }
                is Reponse.Refus -> Reponse.Refus(r.code, "Ce véhicule n'est pas dans vos associations.")
                is Reponse.Injoignable -> r
            }
        }
    }

    fun fermerVehicule() {
        if (rearmementVehicule != null) { rearmementVehicule = null; return }
        if (hygieneVehicule != null) { hygieneVehicule = null; return }
        if (bouteillesVehicule != null) { bouteillesVehicule = null; return }
        if (formulaireControle != null) { formulaireControle = null; sectionControle = ""; return }
        if (vehiculeOuvert != null) { vehiculeOuvert = null; if (vehicules.isEmpty() && localOuvert == null) ouvrirVehicules(); return }
        if (localOuvert != null) { localOuvert = null; if (vehicules.isEmpty()) ouvrirVehicules(); return }
        aller(Ecran.COMPTE)
    }

    fun commencerControle() {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.formulaireControle(v.id, sectionControle)) {
                is Reponse.Ok -> {
                    formulaireControle = r.valeur
                    // La quantité à compter part de ce que le stock croit à bord.
                    reponsesControle = r.valeur.points.associate { p ->
                        p.id to fr.assistacrise.mobile.domaine.ReponsePoint(
                            quantite = if (p.type == "QUANTITE") (p.aBord?.toInt() ?: p.quantiteAttendue) else null)
                    }
                }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : le contrôle demande le serveur."
            }
        }
    }

    fun repondre(point: String, reponse: fr.assistacrise.mobile.domaine.ReponsePoint) {
        reponsesControle = reponsesControle + (point to reponse.copy(vu = true))
    }

    fun signerControle(signeNom: String, kilometrage: Int?, commentaire: String) {
        val v = vehiculeOuvert ?: return
        val f = formulaireControle ?: return
        if (envoiControle || reponsesControle.values.any { !it.vu } || signeNom.isBlank()) return
        envoiControle = true
        viewModelScope.launch {
            val ordonnees = f.points.associate { it.id to reponsesControle.getValue(it.id) }
            val section = sectionControle
            val moment = if (section.isBlank()) momentControle else "COURANT"
            when (val r = app.api.envoyerControle(v.id, ordonnees, signeNom.trim(), kilometrage, commentaire, section, moment)) {
                is Reponse.Ok -> {
                    formulaireControle = null
                    sectionControle = ""
                    momentControle = "COURANT"
                    message = when {
                        r.valeur.bloquantes > 0 -> "Contrôle signé : ${r.valeur.anomalies} anomalie(s). Le véhicule ne doit pas partir, le bureau est prévenu."
                        r.valeur.anomalies > 0 -> "Contrôle signé : ${r.valeur.anomalies} anomalie(s) signalée(s) au bureau."
                        else -> "Contrôle signé : conforme. Bonne route."
                    } + (if (r.valeur.recales.isNotEmpty()) " Stock de bord remis à votre comptage : " + r.valeur.recales.joinToString() + "." else "")
                    ouvrirVehicule(v.id)
                }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : le contrôle n'est pas parti. Réessayez dès que vous captez."
            }
            envoiControle = false
        }
    }

    /** Le réarmement ouvert : ce qui manque à bord. */
    var rearmementVehicule by mutableStateOf<fr.assistacrise.mobile.domaine.Rearmement?>(null); private set

    fun ouvrirRearmement() {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.rearmement(v.id)) {
                is Reponse.Ok -> rearmementVehicule = r.valeur
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : le réarmement demande le serveur."
            }
        }
    }

    fun fermerRearmement() { rearmementVehicule = null }

    fun rearmerVehicule() {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.rearmer(v.id)) {
                is Reponse.Ok -> {
                    rearmementVehicule = null
                    message = "Réarmé : ${r.valeur.transfere.size} article(s) remis à bord." +
                        (if (r.valeur.restant.isNotEmpty()) " Manque encore : " + r.valeur.restant.joinToString { "${it.quantite ?: it.manque} ${it.designation}" } + "." else "") +
                        (if (r.valeur.retire.isNotEmpty()) " Retiré car périmé : " + r.valeur.retire.joinToString { "${it.quantite.toInt()} ${it.designation}" } + "." else "")
                }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : rien n'a été transféré."
            }
        }
    }

    fun noterAuCarnet(motif: String, kmDepart: Int?, kmArrivee: Int?, litres: String, montant: String) {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.noterAuCarnet(v.id, motif.trim(), kmDepart, kmArrivee, litres.trim(), montant.trim())) {
                is Reponse.Ok -> { message = "Noté au carnet de bord."; ouvrirVehicule(v.id) }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : la ligne n'est pas partie."
            }
        }
    }

    fun ouvrirHygiene() {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.hygieneVehicule(v.id)) {
                is Reponse.Ok -> hygieneVehicule = r.valeur
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : l'hygiène demande le serveur."
            }
        }
    }

    fun hygieneFaite(protocole: String, produits: String) {
        val v = vehiculeOuvert ?: return
        val signe = hygieneVehicule?.signeNom?.ifBlank { null } ?: compte.value?.let { "${it.prenom} ${it.nom}".trim() } ?: "Signé"
        viewModelScope.launch {
            when (val r = app.api.hygieneFaite(v.id, protocole, signe, produits.trim())) {
                is Reponse.Ok -> { hygieneVehicule = null; message = "Désinfection signée." }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : la signature n'est pas partie."
            }
        }
    }

    fun ouvrirBouteilles() {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.bouteilles(v.id)) {
                is Reponse.Ok -> bouteillesVehicule = r.valeur
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : les bouteilles demandent le serveur."
            }
        }
    }

    fun releverPression(bouteille: String, bar: Int) {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.releverPression(v.id, bouteille, bar)) {
                is Reponse.Ok -> {
                    bouteillesVehicule = r.valeur
                    message = if (r.valeur.aBord.firstOrNull { it.id == bouteille }?.basse == true)
                        "Pression basse : échangez la bouteille au local." else "Pression notée."
                }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : le relevé n'est pas parti."
            }
        }
    }

    fun signalerAnomalieVehicule(libelle: String, bloquante: Boolean, zone: String = "", photo: ByteArray? = null) {
        val v = vehiculeOuvert ?: return
        viewModelScope.launch {
            when (val r = app.api.signalerAnomalie(v.id, libelle.trim(), bloquante, zone, photo)) {
                is Reponse.Ok -> { message = "Anomalie signalée au bureau."; ouvrirVehicule(v.id) }
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> message = "Pas de réseau : l'anomalie n'est pas partie."
            }
        }
    }

    // --- QR codes de mobilisation ------------------------------------------------------------

    /** Ouvert depuis l'écran de connexion aussi : lire un QR code ne demande pas de compte. */
    fun ouvrirScanner() {
        if (ecran !in setOf(Ecran.SCANNER, Ecran.VERDICT)) retourDuScanner = ecran
        erreurScanner = null
        ecran = Ecran.SCANNER
    }

    fun ouvrirMobilisations() {
        retourDuScanner = ecran
        ecran = Ecran.MOBILISATIONS
        // Ce qui est gardé s'affiche tout de suite ; le serveur dit ensuite si rien n'a été révoqué.
        viewModelScope.launch { compte.value?.id?.let { app.benevole.chargerLesMobilisations(it) } }
    }

    fun fermerScanner() { ecran = retourDuScanner }

    /**
     * Un QR code vient d'être lu — par la caméra de l'application, ou par celle du téléphone
     * qui nous a passé l'adresse. On n'ouvre jamais ce qu'il contient : on en tire le jeton.
     */
    fun qrLu(texte: String) {
        if (verificationEnCours) return
        // Une carte de contact ou un canal MeshCore (format des applications officielles, 28/11/2026).
        if (fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore.lireLien(texte) != null) {
            lienRadioEnAttente = texte.trim()
            erreurScanner = null
            ecran = Ecran.RADIO_AVANCEE
            return
        }
        // L'étiquette QR d'un véhicule (16/12/2026) : son contrôle avant départ.
        fr.assistacrise.mobile.domaine.vehiculeDepuisQr(texte)?.let {
            erreurScanner = null
            if (compte.value == null) { erreurScanner = "Connectez-vous pour contrôler ce véhicule."; return }
            ouvrirVehicule(it, fr.assistacrise.mobile.domaine.sectionDepuisQr(texte))
            return
        }
        // L'étiquette QR d'un local (17/12/2026) : ce qu'il contient et ses véhicules.
        fr.assistacrise.mobile.domaine.radioDepuisQr(texte)?.let {
            erreurScanner = null
            if (compte.value == null) { erreurScanner = "Connectez-vous pour ouvrir ce matériel."; return }
            ouvrirRadio(it)
            return
        }
        fr.assistacrise.mobile.domaine.localDepuisQr(texte)?.let {
            erreurScanner = null
            if (compte.value == null) { erreurScanner = "Connectez-vous pour ouvrir ce local."; return }
            ouvrirLocal(it)
            return
        }
        val jeton = jetonDeMobilisation(texte)
        if (jeton == null) {
            // Dit sur l'écran du scanner, qui continue de lire : un autre QR code traînait dans le champ.
            erreurScanner = "Ce QR code n'est pas une attestation de mobilisation."
            return
        }
        if (ecran !in setOf(Ecran.SCANNER, Ecran.VERDICT)) retourDuScanner = ecran
        verdict = null
        erreurScanner = null
        verificationEnCours = true
        ecran = Ecran.VERDICT
        viewModelScope.launch {
            when (val r = app.api.verifierMobilisation(jeton)) {
                is Reponse.Ok -> verdict = r.valeur
                is Reponse.Refus -> erreurScanner = r.message
                is Reponse.Injoignable -> erreurScanner = "Pas de réseau : la vérification demande le serveur. Ce QR code n'est donc ni confirmé ni infirmé."
            }
            verificationEnCours = false
        }
    }

    // --- Un dossier : commentaires et photos -----------------------------------------------------

    fun ouvrirDossier(id: String) {
        if (ecran != Ecran.DOSSIER) retourDuDossier = ecran
        dossierOuvert = id
        ecran = Ecran.DOSSIER
        viewModelScope.launch {
            app.dossiers.restaurer(id)                  // ce qu'on en savait, tout de suite
            app.lien.echange(app.dossiers.rafraichir(id) !is Reponse.Injoignable)
            app.dossiers.rafraichirConsignes(id)
        }
    }

    fun fermerDossier() { ecran = retourDuDossier }

    /** « Il manque quelque chose » et « Terminé » : en file d'abord, puis l'état relu au serveur. */
    private fun gesteDeDossier(enregistrer: suspend () -> Unit) {
        viewModelScope.launch {
            enregistrer()
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            app.benevole.chargerLesDossiers(equipes.value.map { it.id }.toSet())
        }
    }

    fun declarerBesoin(dossier: Dossier, saisie: fr.assistacrise.mobile.domaine.SaisieBesoin) =
        gesteDeDossier { app.dossiers.declarerBesoin(dossier, saisie) }

    fun terminerDossier(dossier: Dossier) = gesteDeDossier { app.dossiers.terminer(dossier) }

    fun commenter(dossier: Dossier, texte: String) {
        if (texte.isBlank()) return
        viewModelScope.launch {
            app.dossiers.commenter(dossier, texte)       // sur disque avant tout envoi
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            app.dossiers.rafraichir(dossier.id)
        }
    }

    /**
     * L'appareil photo vient de rendre la main. La photo est réduite, datée, située, scellée
     * par son empreinte, chiffrée — puis seulement mise en file. Sans position, elle part
     * quand même : une photo sans lieu vaut mieux que pas de photo, et l'écran dit qu'il manque.
     */
    // ── Évaluation des dégâts à pied (personnel municipal et élus) ─────────────────────────

    val secteurDegats = app.degats.secteur
    val typesBien = app.degats.types
    var tournee by mutableStateOf<DepotDegats.Tournee?>(null); private set
    var tourneeEnCours by mutableStateOf(false); private set
    var embarquementEnCours by mutableStateOf(false); private set

    fun ouvrirDegats() {
        aller(Ecran.DEGATS)
        viewModelScope.launch { app.degats.chargerTypes() }
    }

    fun chargerTournee(crise: String, ici: Releve) {
        tourneeEnCours = true
        viewModelScope.launch {
            tournee = app.degats.tournee(crise, ici.latitude, ici.longitude)
            tourneeEnCours = false
        }
    }

    /** `rayonM` : 1 à 20 km ; `toutLaCommune` : tout le territoire communal (23/11/2026). */
    fun embarquerSecteur(crise: String, ici: Releve, rayonM: Int = 1000, toutLaCommune: Boolean = false) {
        embarquementEnCours = true
        viewModelScope.launch {
            message = when (val r = app.degats.embarquer(crise, ici.latitude, ici.longitude, rayonM, toutLaCommune)) {
                is Reponse.Ok -> "Secteur embarqué : ${r.valeur.adresses.size} adresses, ${r.valeur.biens.size} biens déjà vus" +
                    (if (r.valeur.tronque) " (incomplet : réduisez le rayon)" else "") +
                    ". Appuyez maintenant sur « Commencer la tournée »."
                is Reponse.Refus -> r.message
                is Reponse.Injoignable -> "Pas de réseau : le secteur n'a pas pu être embarqué."
            }
            embarquementEnCours = false
        }
    }

    /**
     * Un signalement de point d'eau (24/11/2026) : il part en file avec ses photos, comme un
     * constat de dégâts. La commune le validera ; le SDIS reste la référence.
     */
    fun signalerPointEau(signalement: fr.assistacrise.mobile.domaine.SignalementPei, libelle: String,
                         photos: List<java.io.File>, position: Releve?, apres: () -> Unit) {
        photoEnCours = true
        viewModelScope.launch {
            app.pointsEau.signaler(signalement, libelle)
            for (prise in photos) {
                val prete = Photographe.preparer(prise, position, "", BuildConfig.VERSION_NAME)
                if (prete == null) message = "Une photo n'a pas pu être lue : elle n'est pas jointe."
                else app.pointsEau.ajouterPhoto(signalement.id, prete.first, prete.second, "Photo — $libelle")
            }
            photoEnCours = false
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            message = if (file.value.any { it.genre == ActionEnAttente.GENRE_SIGNALEMENT_PEI && it.cible == signalement.id })
                "Signalement gardé sur ce téléphone : il partira dès que le réseau reviendra."
            else "Signalement envoyé : la commune va le valider."
            apres()
        }
    }

    fun effacerSecteurDegats() { viewModelScope.launch { app.degats.effacerSecteur() } }

    // ── Animaux d'élevage (12/12/2026) ──────────────────────────────────────────────────────

    val referenceAnimaux = app.animaux.reference
    /** Les voyages à l'écran, avec par-dessus les étapes encore en file. */
    val transfertsAnimaux: StateFlow<List<fr.assistacrise.mobile.domaine.TransfertAffiche>> =
        combine(app.animaux.transferts, app.file.actions) { _, _ -> app.animaux.transfertsAffiches() }
            .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())
    /** Les rotations de noria à l'écran (12/12/2026 soir), étapes en file comprises. */
    val livraisonsAnimaux: StateFlow<List<fr.assistacrise.mobile.domaine.LivraisonAffichee>> =
        combine(app.animaux.livraisons, app.file.actions) { _, _ -> app.animaux.livraisonsAffichees() }
            .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())
    var transfertsEnCours by mutableStateOf(false); private set
    /** Le serveur n'a pas répondu : la liste est celle gardée sur le téléphone. */
    var transfertsHorsLigne by mutableStateOf(false); private set

    fun ouvrirAnimaux() {
        aller(Ecran.ANIMAUX)
        viewModelScope.launch { app.animaux.chargerReference() }
        rafraichirTransferts()
    }

    fun rafraichirTransferts() {
        transfertsEnCours = true
        viewModelScope.launch {
            when (val r = app.animaux.rafraichirTransferts()) {
                is Reponse.Ok -> transfertsHorsLigne = false
                is Reponse.Refus -> { transfertsHorsLigne = false; message = r.message }
                is Reponse.Injoignable -> transfertsHorsLigne = true
            }
            // Un serveur sans les livraisons (404) n'est pas une erreur à montrer.
            (app.animaux.rafraichirLivraisons() as? Reponse.Refus)?.takeIf { it.code != 404 }?.let { message = it.message }
            transfertsEnCours = false
        }
    }

    /**
     * Un signalement d'animaux : en file avec sa photo. Comme pour un dépôt, la position n'est
     * pas inscrite dans l'image : elle voyage dans le formulaire, où le serveur la protège.
     */
    fun signalerAnimaux(signalement: fr.assistacrise.mobile.domaine.SignalementAnimaux, libelle: String,
                        photo: java.io.File?, apres: () -> Unit) {
        photoEnCours = true
        viewModelScope.launch {
            val octets = photo?.let { prise ->
                (Photographe.preparer(prise, null, "", BuildConfig.VERSION_NAME)?.first)
                    .also { if (it == null) message = "La photo n'a pas pu être lue : elle n'est pas jointe." }
            }
            // L'équipe dont le canal radio portera le signalement si les données manquent.
            app.animaux.signaler(signalement.copy(equipe = signalement.equipe ?: equipes.value.firstOrNull()?.id), octets, libelle)
            photoEnCours = false
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            val enFile = file.value.firstOrNull { it.genre == ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX && it.cible == signalement.id }
            message = when {
                enFile == null -> "Signalement envoyé à la cellule de crise."
                enFile.parRadio -> "Pas de réseau : signalement parti par la radio de l'équipe" +
                    (if (octets != null) ", sans la photo" else "") + ". Il repartira par les données dès que possible, sans doublon."
                else -> "Signalement gardé sur ce téléphone : il partira dès que le réseau reviendra."
            }
            apres()
        }
    }

    /** Une étape d'une rotation de noria (en route, livrée) : en file, puis au serveur. */
    fun avancerLivraison(livraison: fr.assistacrise.mobile.domaine.LivraisonAnimaux,
                         statut: fr.assistacrise.mobile.domaine.StatutLivraison, quantite: Double?, personne: String) {
        viewModelScope.launch {
            val nature = livraison.natureLibelle.ifBlank { null } ?: livraison.nature
            app.animaux.avancerLivraison(livraison.id, statut, quantite, personne, "Livraison ($nature) : ${statut.libelle.lowercase()}")
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            if (file.value.any { it.genre == ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON && it.cible == livraison.id && it.etat == EtatAction.EN_ATTENTE }) {
                message = "Étape gardée sur ce téléphone : elle partira dès que le réseau reviendra."
            }
        }
    }

    /** Une étape d'un voyage (chargé, en route, arrivé) : en file, puis au serveur. */
    fun avancerTransfert(transfert: fr.assistacrise.mobile.domaine.TransfertAnimaux,
                         statut: fr.assistacrise.mobile.domaine.StatutTransfert, tetes: Int?, personne: String) {
        viewModelScope.launch {
            val lot = transfert.lotResume?.especeLibelle?.ifBlank { null } ?: "animaux"
            app.animaux.avancer(transfert.id, statut, tetes, personne, "Transfert ($lot) : ${statut.libelle.lowercase()}")
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            if (file.value.any { it.genre == ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT && it.cible == transfert.id && it.etat == EtatAction.EN_ATTENTE }) {
                message = "Étape gardée sur ce téléphone : elle partira dès que le réseau reviendra."
            }
        }
    }

    /**
     * Un constat fini : il part en file avec ses photos (chacune réduite, datée, située, scellée,
     * chiffrée), dans cet ordre — le serveur joint les photos au bien du constat.
     */
    fun constater(constat: Constat, libelle: String, photos: List<java.io.File>, position: Releve?, apres: () -> Unit) {
        photoEnCours = true
        viewModelScope.launch {
            app.degats.constater(constat, libelle)
            for (prise in photos) {
                val prete = Photographe.preparer(prise, position, "", BuildConfig.VERSION_NAME)
                if (prete == null) message = "Une photo n'a pas pu être lue : elle n'est pas jointe."
                else app.degats.ajouterPhoto(constat.id, prete.first, prete.second, "Photo — $libelle")
            }
            photoEnCours = false
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            if (file.value.any { it.genre == ActionEnAttente.GENRE_CONSTAT && it.cible == constat.id }) {
                message = "Constat gardé sur ce téléphone : il partira dès que le réseau reviendra."
            }
            apres()
        }
    }

    fun ajouterPhoto(dossier: Dossier, prise: java.io.File, position: Releve?, commentaire: String) {
        photoEnCours = true
        viewModelScope.launch {
            val prete = Photographe.preparer(prise, position, commentaire, BuildConfig.VERSION_NAME)
            if (prete == null) message = "Cette photo n'a pas pu être lue. Reprenez-la."
            else {
                app.dossiers.ajouterPhoto(dossier, prete.first, prete.second)
                photoEnCours = false
                verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
                if (file.value.any { it.genre == ActionEnAttente.GENRE_PHOTO && it.cible == dossier.id && it.etat == EtatAction.EN_ATTENTE }) {
                    message = "Photo gardée sur ce téléphone : elle partira dès que le réseau reviendra."
                }
            }
            photoEnCours = false
        }
    }

    /** Charge la vignette d'une photo du serveur, une fois. Chaque lecture est journalisée là-bas. */
    fun chargerVignette(idPhoto: String) {
        if (idPhoto in vignettes) return
        viewModelScope.launch {
            (app.api.octetsDePhoto(idPhoto) as? Reponse.Ok)?.let { r ->
                Photographe.vignette(r.valeur)?.let { vignettes[idPhoto] = it.asImageBitmap() }
            }
        }
    }

    /** La vignette d'une photo qui attend encore sur ce téléphone. */
    fun chargerVignetteEnAttente(action: ActionEnAttente) {
        if (action.id in vignettes) return
        viewModelScope.launch {
            val photo = app.dossiers.lirePhotoEnAttente(action) ?: return@launch
            app.dossiers.octetsEnAttente(photo)?.let { octets -> Photographe.vignette(octets)?.let { vignettes[action.id] = it.asImageBitmap() } }
        }
    }

    fun photoEnAttente(action: ActionEnAttente) = app.dossiers.lirePhotoEnAttente(action)

    private fun chargerEcran(charger: suspend () -> Reponse<Unit>) {
        chargement = true
        horsLigne = false
        viewModelScope.launch {
            when (val r = charger()) {
                is Reponse.Ok -> Unit
                is Reponse.Refus -> message = r.message
                is Reponse.Injoignable -> horsLigne = true
            }
            chargement = false
        }
    }

    // --- Équipes et messagerie -----------------------------------------------------------

    fun ouvrirMessagerie(equipe: Equipe) {
        app.alertes.retirerConversation(LiaisonRadio.idNotificationEquipe(equipe.id))
        marquerEquipeLue(equipe.id)
        equipeOuverte = equipe.id
        ecran = Ecran.MESSAGERIE
    }

    /** Relit le fil ouvert. Appelé en boucle par l'écran tant qu'il est affiché. */
    /** Quitter une équipe (23/11/2026) : ses missions et ses dossiers ne sont plus sur ce
     * téléphone, mais rien n'est supprimé sur le serveur. */
    fun quitterEquipe(equipe: Equipe) {
        viewModelScope.launch {
            message = when (val r = app.api.quitterEquipe(equipe.id)) {
                is Reponse.Ok -> {
                    app.equipes.rafraichir(); app.depot.rafraichir()
                    if (equipeOuverte == equipe.id) ecran = Ecran.EQUIPES
                    "Vous avez quitté « ${equipe.nom} ». L'équipe et ses missions restent."
                }
                is Reponse.Refus -> r.message
                is Reponse.Injoignable -> "Il faut le réseau pour quitter une équipe."
            }
        }
    }

    suspend fun relireLeFil() {
        val id = equipeOuverte ?: return
        val r = app.equipes.rafraichirFil(id)
        app.lien.echange(r !is Reponse.Injoignable)
    }

    fun ecrire(equipe: Equipe, texte: String) {
        if (texte.isBlank()) return
        viewModelScope.launch {
            app.equipes.ecrire(equipe, texte)          // sur disque avant tout envoi
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
        }
    }

    // --- Mise à jour de l'application (20/11/2026) ------------------------------------------

    /** La mise à jour à proposer, ou null : lue dans /mobile/version.json du site. */
    var miseAJour by mutableStateOf<fr.assistacrise.mobile.domaine.MiseAJourProposee?>(null)
        private set

    private var miseAJourVerifieeLe = 0L

    /** Au retour du réseau, une fois par heure au plus : un petit fichier, rien d'autre. */
    fun verifierLaMiseAJour(force: Boolean = false) {
        val maintenant = System.currentTimeMillis()
        if (!force && maintenant - miseAJourVerifieeLe < 3600_000L) return
        miseAJourVerifieeLe = maintenant
        viewModelScope.launch {
            if (Poste.pilotage) { verifierLaMiseAJourPilotage(); return@launch }
            val publiee = app.versionPubliee() ?: return@launch
            val report = app.magasin.lire(FICHIER_REPORT)?.split("|")
            val reporteeLe = report?.takeIf { it.firstOrNull() == publiee.version }?.getOrNull(1)?.toLongOrNull()
            miseAJour = fr.assistacrise.mobile.domaine.MisesAJour.aProposer(
                publiee, BuildConfig.VERSION_CODE, BuildConfig.CLE_APPLICATION, BuildConfig.URL_SITE,
                reporteeLe, System.currentTimeMillis(),
            )
        }
    }

    /** APK pilotage (01/12/2026) : pas de version.json public. La version se lit connecté
     * (`applications/pilotage/`, acteurs institutionnels) ; « Mettre à jour » ouvre la page de
     * l'administration où elle se télécharge. */
    private suspend fun verifierLaMiseAJourPilotage() {
        val r = app.api.appelPilotage("GET", "applications/pilotage/") as? fr.assistacrise.mobile.donnees.Reponse.Ok ?: return
        val o = r.valeur as? kotlinx.serialization.json.JsonObject ?: return
        val code = (o["code"] as? kotlinx.serialization.json.JsonPrimitive)?.content?.toIntOrNull() ?: return
        val version = (o["version"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: return
        if (code <= BuildConfig.VERSION_CODE) return
        val report = app.magasin.lire(FICHIER_REPORT)?.split("|")
        val reporteeLe = report?.takeIf { it.firstOrNull() == version }?.getOrNull(1)?.toLongOrNull()
        if (reporteeLe != null && System.currentTimeMillis() - reporteeLe < 24 * 3600_000L) return
        miseAJour = fr.assistacrise.mobile.domaine.MiseAJourProposee(fr.assistacrise.mobile.domaine.UrgenceMiseAJour.CONSEILLEE, version,
            "${BuildConfig.URL_SITE.trimEnd('/')}/admin/application-pilotage")
    }

    /** « Plus tard » : reproposée dans un jour (une heure si elle est obligatoire). */
    fun reporterLaMiseAJour() {
        val proposee = miseAJour ?: return
        miseAJour = null
        viewModelScope.launch { app.magasin.ecrire(FICHIER_REPORT, "${proposee.versionPubliee}|${System.currentTimeMillis()}") }
    }

    /** « Mettre à jour » : le téléchargement est confié au navigateur, qui ouvre l'installation. */
    fun miseAJourLancee() { miseAJour = null }

    // --- Radio ----------------------------------------------------------------------------

    fun chercherDesRadios() = app.radio.chercher()
    fun arreterLaRecherche() = app.radio.arreterLaRecherche()
    fun connecterLaRadio(radio: LiaisonRadio.RadioTrouvee) = app.radio.connecter(radio)
    /** Une radio jointe par le réseau (TCP/IP). Rend le motif d'un refus, ou null. */
    fun connecterLaRadioParLeReseau(protocole: fr.assistacrise.mobile.lien.Protocole, adresse: String): String? =
        app.radio.connecterParLeReseau(protocole, adresse)
    /** Une radio branchée en USB (02/12/2026). */
    fun connecterLaRadioParUsb(protocole: fr.assistacrise.mobile.lien.Protocole, appareil: UsbSerie.Appareil) =
        app.radio.connecterParUsb(protocole, appareil)
    fun deconnecterLaRadio(protocole: fr.assistacrise.mobile.lien.Protocole) = app.radio.deconnecter(protocole)
    /** Passerelle pilotage (02/12/2026) : les radios au-delà de la principale de chaque protocole. */
    val radiosSupplementaires get() = app.radio.supplementaires
    fun deconnecterLiaison(id: String) = app.radio.deconnecterLiaison(id)
    /** Une radio de ce protocole s'ajouterait-elle (emplacement libre) plutôt que de remplacer la principale ? */
    fun emplacementLibre(protocole: fr.assistacrise.mobile.lien.Protocole) =
        app.radio.toutes.any { it.emplacement == protocole && !it.choisie() }

    /** Le canal de cette équipe sur cette radio, s'il y est configuré. */
    fun canalRadioDe(equipe: Equipe, protocole: fr.assistacrise.mobile.lien.Protocole) = app.radio.pour(protocole).canalPour(equipe)

    // --- Alignement sur le canal de la crise (23/11/2026) -------------------------------------

    /** APK pilotage : la page /pilotage a annoncé qu'elle porte la barre du bas (02/12/2026). */
    var barreDeLaPage by mutableStateOf(false)

    var alignementEnCours by mutableStateOf(false); private set

    /** Le canal de la crise est-il sur cette radio ? */
    fun canalDeCriseSurLaRadio(cc: fr.assistacrise.mobile.domaine.CanalCrise, protocole: fr.assistacrise.mobile.lien.Protocole) =
        app.radio.pour(protocole).piloteCourant?.canalNomme(cc.nomPour(protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE))

    /**
     * Écrit sur la radio les canaux du plan de la crise qui lui manquent (Fr_Balise, Fr_EMCOM, canal
     * de la crise), dans des emplacements libres, sans toucher aux autres. Il faut le réseau pour
     * lire le plan (les clés publiques des canaux communautaires).
     */
    fun alignerRadio(protocole: fr.assistacrise.mobile.lien.Protocole, crise: String) {
        if (alignementEnCours) return
        viewModelScope.launch {
            alignementEnCours = true
            try {
                val plan = when (val r = app.api.planRadio(crise)) {
                    is Reponse.Ok -> r.valeur
                    is Reponse.Refus -> { message = "Plan radio refusé : ${r.message}"; return@launch }
                    is Reponse.Injoignable -> { message = "Il faut le réseau pour lire le plan radio de la crise."; return@launch }
                }
                val liaison = app.radio.pour(protocole)
                val pilote = liaison.piloteCourant?.takeIf { it.prete } ?: run { message = "Radio ${protocole.libelle} non connectée."; return@launch }
                val absents = plan.absents(protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE, pilote.canaux.map { it.nom })
                if (absents.isEmpty()) { message = "Radio ${protocole.libelle} déjà alignée sur la crise."; return@launch }
                var ecrits = 0
                var sansPlace = 0
                when (pilote) {
                    is fr.assistacrise.mobile.lien.PiloteMeshtastic -> {
                        liaison.relireAvance(); kotlinx.coroutines.delay(2_000)
                        val roles = pilote.avance.canauxMeshtastic.mapValues { it.value.role }.toMutableMap()
                        for (nom in absents) {
                            val c = plan.meshtastic.first { it.nom == nom }
                            val i = fr.assistacrise.mobile.domaine.PlanRadio.emplacementLibreMeshtastic(roles) ?: run { sansPlace++; null } ?: continue
                            val canal = fr.assistacrise.mobile.lien.meshtastic.CanalMeshtastic(i, c.nom, role = 2, psk = c.pskHex.hexEnOctets())
                            if (liaison.envoyerAdmin(pilote.adminGroupe(listOf(fr.assistacrise.mobile.lien.meshtastic.AdminMeshtastic.ecrireCanal(canal))))) {
                                roles[i] = 2; ecrits++
                            }
                        }
                    }
                    is fr.assistacrise.mobile.lien.PiloteMeshCore -> {
                        val occupes = pilote.canaux.map { it.index }.toMutableSet()
                        for (nom in absents) {
                            val c = plan.meshcore.first { it.nom == nom }
                            val i = fr.assistacrise.mobile.domaine.PlanRadio.emplacementLibreMeshCore(occupes) ?: run { sansPlace++; null } ?: continue
                            val trames = listOf(fr.assistacrise.mobile.lien.meshcore.AdminMeshCore.ecrireCanal(i, c.nom, c.cleHex.hexEnOctets()),
                                                fr.assistacrise.mobile.lien.meshcore.MeshCore.demanderCanal(i))
                            if (liaison.envoyerAdmin(trames)) { occupes += i; ecrits++ }
                        }
                    }
                    else -> {}
                }
                kotlinx.coroutines.delay(1_500); liaison.relireAvance()
                message = buildString {
                    append(if (ecrits > 0) "$ecrits canal(aux) ajouté(s) à la radio ${protocole.libelle}." else "Aucun canal ajouté.")
                    if (sansPlace > 0) append(" Plus d'emplacement libre pour $sansPlace : libérez-en un (Radio avancée).")
                }
            } finally {
                alignementEnCours = false
            }
        }
    }

    private fun String.hexEnOctets(): ByteArray = chunked(2).mapNotNull { it.toIntOrNull(16)?.toByte() }.toByteArray()

    // --- Rattacher le nœud relié à mon compte (22/12/2026) -------------------------------------
    // Prouver au serveur que ce compte tient bien la radio reliée au téléphone, sans rien saisir :
    // l'application lit l'identité du nœud sur la liaison. MeshCore : la radio signe un nonce avec
    // sa clé (rien n'est émis). Meshtastic, ou MeshCore qui ne signe pas : le serveur envoie un
    // code au nœud par radio, l'application le renvoie à sa réception (voir MessagerieRadio).

    val rattachementsNoeud = app.preuves.rattachements
    var rattachementEnCours by mutableStateOf<fr.assistacrise.mobile.lien.Protocole?>(null); private set

    /** L'identité du nœud relié pour ce protocole (clé publique ou numéro de nœud), ou null. */
    fun identiteDuNoeud(protocole: fr.assistacrise.mobile.lien.Protocole): String? =
        piloteDe(protocole)?.let { app.messagerieRadio.identiteDuNoeud(it) }

    fun rattacherLeNoeud(protocole: fr.assistacrise.mobile.lien.Protocole) {
        if (rattachementEnCours != null) return
        val liaison = app.radio.pour(protocole)
        val pilote = liaison.piloteCourant?.takeIf { it.prete } ?: run { message = "La radio n'est pas prête."; return }
        val identite = app.messagerieRadio.identiteDuNoeud(pilote)
            ?: run { message = "La radio n'a pas encore donné son identité. Réessayez dans un instant."; return }
        val meshcore = protocole == fr.assistacrise.mobile.lien.Protocole.MESHCORE
        rattachementEnCours = protocole
        viewModelScope.launch {
            try {
                val demande = when (val r = if (meshcore) app.preuves.demander(protocole.name, pubkeyHex = identite)
                                            else app.preuves.demander(protocole.name, nodeNum = identite.toLongOrNull())) {
                    is Reponse.Ok -> r.valeur
                    is Reponse.Refus -> {
                        message = if (r.code == 404) "Le serveur ne sait pas encore vérifier une radio : réessayez après sa prochaine mise à jour."
                                  else r.message
                        return@launch
                    }
                    is Reponse.Injoignable -> { message = "Pas de réseau : le rattachement se fera quand le serveur répondra."; return@launch }
                }
                val suite = if (demande.codeParRadio)
                    "Un code de vérification lui est envoyé par radio : dès qu'il arrive, l'application le renvoie toute seule."
                else "Preuve en attente : aucune passerelle ne peut joindre ce nœud par radio pour l'instant. Rien n'est bloqué."
                if (meshcore) {
                    // Le nonce est signé tel quel (ses octets, pas son écriture hexadécimale).
                    val nonce = demande.nonceHex.takeIf { it.length % 2 == 0 && it.isNotEmpty() && it.all { c -> c.isDigit() || c.lowercaseChar() in 'a'..'f' } }
                        ?.hexEnOctets()
                    val signature = nonce?.let { liaison.signerParLeNoeud(it, "preuve:${demande.preuve}") }
                    if (signature != null) {
                        when (val c = app.preuves.confirmerParSignature(demande.preuve, signature.joinToString("") { "%02x".format(it) })) {
                            is Reponse.Ok -> { message = "Radio rattachée à votre compte : le serveur a vérifié sa signature."; return@launch }
                            is Reponse.Refus -> { message = "Le serveur n'a pas retenu la signature de la radio (${c.message}). $suite"; return@launch }
                            is Reponse.Injoignable -> { message = "Le réseau a manqué pendant la vérification : recommencez dans un instant."; return@launch }
                        }
                    }
                }
                message = "Nœud déclaré à votre nom. $suite"
            } finally {
                rattachementEnCours = null
            }
        }
    }

    // --- Mode citoyen ---------------------------------------------------------------------

    /** `lieu` : l'endroit touché sur la carte. Sans lui, le dépôt porte la position du moment. */
    fun ouvrirDepot(genre: GenreDepot, crise: Crise, lieu: Releve? = null) {
        retourDuDepot = if (ecran == Ecran.DEPOT) retourDuDepot else ecran
        depotOuvert = genre to crise
        aller(Ecran.DEPOT)
        lieuChoisi = lieu
        photoDuDepot = null
    }

    fun fermerDepot() { aller(retourDuDepot) }

    /** La photo jointe au dépôt en cours : préparée, pas encore gardée. En mémoire seulement. */
    var photoDuDepot by mutableStateOf<Pair<ByteArray, ImageBitmap>?>(null); private set

    /**
     * Photo d'une demande, d'un signalement ou d'une offre. Contrairement à une photo de
     * dossier, **la position n'y est pas inscrite** : ces dépôts sont visibles bien au-delà
     * d'une équipe, et le lieu voyage déjà dans le formulaire, où le serveur le protège. Une
     * position cachée dans l'image y échapperait.
     */
    fun joindrePhotoAuDepot(prise: java.io.File) {
        photoEnCours = true
        viewModelScope.launch {
            val prete = Photographe.preparer(prise, null, "", BuildConfig.VERSION_NAME)
            val image = prete?.let { Photographe.vignette(it.first) }
            if (prete == null || image == null) message = "Cette photo n'a pas pu être lue. Reprenez-la."
            else photoDuDepot = prete.first to image.asImageBitmap()
            photoEnCours = false
        }
    }

    fun retirerPhotoDuDepot() { photoDuDepot = null }

    fun deposer(saisie: Depot) {
        val erreurs = validerDepot(saisie)
        if (erreurs.isNotEmpty()) {
            depot = EtatFormulaire(erreur = "Corrigez les champs signalés.", champs = erreurs)
            return
        }
        depot = EtatFormulaire(enCours = true)
        viewModelScope.launch {
            val clePhoto = photoDuDepot?.let { app.dossiers.garderOctets(it.first) }   // chiffrée, avant la file
            app.citoyen.deposer(saisie, clePhoto)       // sur disque avant tout envoi
            photoDuDepot = null
            val avant = file.value.size
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            val parti = file.value.size < avant
            // On dit la vérité sur ce qui s'est passé : « envoyé » n'est pas « enregistré ».
            message = if (parti) "Envoyé. Merci." else "Enregistré sur ce téléphone : cela partira dès que le réseau reviendra."
            aller(retourDuDepot)
        }
    }

    // --- Carte et suivi ------------------------------------------------------------------

    fun chargerLesPositions() {
        viewModelScope.launch {
            when (val r = app.api.positionsEquipes()) {
                is Reponse.Ok -> {
                    // Sans moi : ma position est déjà le point bleu clair de la carte.
                    positions = r.valeur.filter { it.latitude != null && it.longitude != null && it.utilisateur != compte.value?.id }
                    app.lien.echange(true)
                }
                is Reponse.Refus -> Unit
                is Reponse.Injoignable -> app.lien.echange(false)
            }
        }
    }

    /**
     * La carte vient de lire ma position : je la partage avec mes équipes, si j'en ai. Le
     * serveur le veut ainsi — la position se déclare à l'occasion d'un geste, jamais par un
     * traçage silencieux (`MaPositionView`). Le suivi continu, lui, est le service.
     */
    fun partagerMaPosition(releve: Releve) {
        if (equipes.value.isEmpty()) return
        viewModelScope.launch {
            app.file.remplacer(ActionEnAttente.GENRE_POSITION, "moi", "${releve.latitude},${releve.longitude}", "Ma position")
            verrouSynchro.withLock { app.synchro.envoyerLaFile(force = true) }
            chargerLesPositions()
        }
    }

    /** La personne accepte, ou retire, le suivi en mission. */
    fun consentirAuSuivi(oui: Boolean) {
        viewModelScope.launch {
            app.suivi.consentir(oui)
            if (oui) { app.suivi.reprendre(); piloterLeSuivi(equipes.value) }
            else { app.suivi.arreterALaMain(equipes.value + app.engagementsDeManifestation()); ServiceTerrain.actualiser(app) }
        }
    }

    fun arreterLeSuivi() {
        viewModelScope.launch {
            app.suivi.arreterALaMain(equipes.value + app.engagementsDeManifestation())
            ServiceTerrain.actualiser(app)
        }
    }

    fun reprendreLeSuivi() {
        viewModelScope.launch { app.suivi.reprendre(); piloterLeSuivi(equipes.value) }
    }

    /** `connues` : mes équipes telles que le serveur vient de les donner, ou `null` s'il n'a pas répondu.
     * La décision est dans `ChefDeMission`, la même application fermée (22/11/2026). */
    private suspend fun piloterLeSuivi(connues: List<Equipe>?) {
        message = when (app.chef.piloter(connues)) {
            ChefDeMission.Evenement.FIN_D_ENGAGEMENT -> "Fin d'engagement : le suivi de position est arrêté."
            ChefDeMission.Evenement.PLAFOND -> "Le suivi de position s'est arrêté après douze heures."
            ChefDeMission.Evenement.DEMARRE, ChefDeMission.Evenement.SERVICE_REFUSE ->
                if (equipes.value.any { it.engagee }) "Votre équipe est engagée : votre position est partagée."
                else "Vous êtes pointé présent sur la manifestation : votre position est partagée jusqu'à la fin du créneau."
            else -> message
        }
        // Application à l'écran : Android autorise ici le démarrage refusé en arrière-plan.
        ServiceTerrain.actualiser(app)
    }

    override fun onCleared() {
        app.ecouteSonnette.afficheur = null
        app.ecouteSonnette.surCoup = null
        app.ecouteSonnette.surTrou = null
        app.ecouteSonnette.relacher(SONNETTE_ECRAN)
        super.onCleared()
    }

    companion object {
        private const val FICHIER_REPORT = "mise-a-jour-reportee"
        private const val SONNETTE_ECRAN = "ecran"

        val Fabrique: ViewModelProvider.Factory = viewModelFactory {
            initializer {
                ModeleApplication(this[ViewModelProvider.AndroidViewModelFactory.APPLICATION_KEY] as Application)
            }
        }
    }
}
