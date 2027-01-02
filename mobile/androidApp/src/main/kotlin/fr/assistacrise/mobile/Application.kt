package fr.assistacrise.mobile

import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

import fr.assistacrise.mobile.donnees.ClientApi
import fr.assistacrise.mobile.donnees.DepotBenevole
import fr.assistacrise.mobile.donnees.DepotCitoyen
import fr.assistacrise.mobile.donnees.DepotDegats
import fr.assistacrise.mobile.donnees.DepotDossiers
import fr.assistacrise.mobile.donnees.DepotNotifications
import fr.assistacrise.mobile.donnees.Veille
import fr.assistacrise.mobile.donnees.DepotEquipes
import fr.assistacrise.mobile.donnees.DepotMissions
import fr.assistacrise.mobile.donnees.DepotSuivi
import fr.assistacrise.mobile.donnees.DepotTerrain
import fr.assistacrise.mobile.donnees.FileAttente
import fr.assistacrise.mobile.donnees.Session
import fr.assistacrise.mobile.donnees.Synchronisation
import fr.assistacrise.mobile.lien.IndicateurLien
import io.ktor.client.HttpClient
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.request.get
import io.ktor.client.statement.bodyAsText
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.io.File
import java.util.UUID

/**
 * Les pièces de l'application, assemblées une fois. Pas de bibliothèque d'injection : il y
 * a une dizaine d'objets, et les voir câblés à la main sur une page vaut mieux qu'une magie de plus.
 */
private const val FICHIER_DISTANCE = "distance-depart"

class Application : android.app.Application() {
    val magasin by lazy { MagasinChiffre(File(filesDir, "magasin")) }
    val session by lazy { Session(magasin) }
    val file by lazy { FileAttente(magasin, proprietaire = { session.compte.value?.id }) { System.currentTimeMillis() } }
    val http by lazy {
        HttpClient(OkHttp) {
            // Garde-fou (23/11/2026) : la configuration réseau permet le http en clair pour joindre
            // le satellite du site ; ici, on le refuse pour toute adresse qui n'est pas locale
            // (IP privée, nom en .local, ou machine de développement). Le reste est https.
            engine {
                addInterceptor { chaine ->
                    val url = chaine.request().url
                    if (url.scheme == "http" && !adresseLocale(url.host)) {
                        throw java.io.IOException("Connexion en clair refusée vers ${url.host} : https obligatoire hors du réseau local.")
                    }
                    chaine.proceed(chaine.request())
                }
            }
            install(HttpTimeout) {
                connectTimeoutMillis = 10_000
                requestTimeoutMillis = 20_000
                socketTimeoutMillis = 20_000
            }
        }
    }
    /** Le central, ou le satellite du site quand le central ne répond plus (23/11/2026). */
    val serveur by lazy { fr.assistacrise.mobile.donnees.Serveur(magasin, BuildConfig.URL_SITE) }
    val api: ClientApi by lazy {
        ClientApi(http, { serveur.urlApi() }, session).also { client ->
            client.surJoignabilite = { repondu -> if (bascule.noter(repondu)) lancerLaRecherche(alaMain = false) }
            client.avantOuverture = { compte -> accueillir(compte) }
        }
    }
    /** Couches météo de la carte (27/11/2026), lues sur notre serveur quand Internet répond. */
    val meteo by lazy {
        fr.assistacrise.mobile.donnees.DepotMeteo(api,
            { runCatching { java.time.OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }, System::currentTimeMillis)
    }
    val bascule: fr.assistacrise.mobile.donnees.BasculeServeur by lazy {
        fr.assistacrise.mobile.donnees.BasculeServeur(serveur, session, { api.sonde(it) }, { DecouverteSatellite(this).decouvrir() },
            reseauLocal = { reseau.local })
    }
    private val porteeBascule = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.SupervisorJob() + kotlinx.coroutines.Dispatchers.IO)
    @Volatile private var rechercheEnCours = false

    override fun onCreate() {
        super.onCreate()
        Garde.dossier = filesDir
        retenirLesPlantages()
        alertes.mesNoms = ::mesNoms
        surveillerPourNotifier()
        // APK pilotage (01/12/2026) : passerelle, copie de la situation, main courante hors ligne.
        postePilotage.demarrer()
        // Territoire de l'instance (19/12/2026) : le dernier connu tout de suite, puis le serveur.
        Territoire.charger(this)
        // Relu à chaque changement de compte : sur le central, c'est la structure qui décide.
        porteeBascule.launch {
            session.compte.map { it?.id }.distinctUntilChanged().collect {
                (api.territoire() as? fr.assistacrise.mobile.donnees.Reponse.Ok)?.let { Territoire.retenir(this@Application, it.valeur) }
            }
        }
    }

    /** Les noms sous lesquels on peut me mentionner : mon prénom, mon nom complet, le nom (long et
     * court) de chacun de mes nœuds radio (23/11/2026). */
    fun mesNoms(): Set<String> = buildSet {
        session.compte.value?.let { c ->
            if (c.prenom.isNotBlank()) add(c.prenom)
            add(listOf(c.prenom, c.nom).filter { it.isNotBlank() }.joinToString(" "))
        }
        radio.toutes.forEach { l ->
            val p = l.piloteCourant ?: return@forEach
            p.identite?.let(::add)
            val a = p.avance
            a.monNoeud?.let { a.noeuds[it] }?.let { n -> add(n.nomLong); add(n.nomCourt) }
            a.moi?.nom?.let(::add)
        }
    }.filter { it.trim().length >= 2 }.toSet()

    /**
     * Notifications d'état (23/11/2026, POC hors réseau) : au retour du réseau, « vos envois en
     * attente sont partis » ; un envoi refusé par le serveur ; la radio perdue puis retrouvée.
     * Rien quand l'application est à l'écran pour l'envoi : le bandeau de l'écran le dit déjà.
     */
    private fun surveillerPourNotifier() {
        porteeBascule.launch {
            var attente = -1
            var refusees = -1
            file.actions.collect { actions ->
                val n = actions.count { it.etat == fr.assistacrise.mobile.domaine.EtatAction.EN_ATTENTE &&
                    it.genre != fr.assistacrise.mobile.domaine.ActionEnAttente.GENRE_ENTENDU_RADIO }
                val r = actions.count { it.etat == fr.assistacrise.mobile.domaine.EtatAction.REFUSEE }
                if (attente > 0 && n == 0 && !premierPlan) {
                    alertes.etat("envois-partis", "Synchronisation faite",
                        "Les $attente envoi(s) qui attendaient le réseau sont arrivés au serveur.")
                }
                if (refusees >= 0 && r > refusees) {
                    alertes.etat("envois-refuses", "${r} envoi(s) refusé(s) par le serveur",
                        "Ouvrez l'application (Compte) pour voir lesquels et pourquoi.")
                }
                attente = n; refusees = r
            }
        }
        porteeBascule.launch {
            val prete = mutableMapOf<Int, Boolean>()
            radio.etats.collect { etats ->
                etats.forEachIndexed { i, e ->
                    val liaison = radio.toutes[i]
                    val maintenant = e.phase == LiaisonRadio.Phase.PRETE
                    val avant = prete[i]
                    val id = "radio-perdue-${liaison.emplacement.name}"
                    if (avant == true && !maintenant && liaison.choisie()) {
                        alertes.etat(id, "Radio ${liaison.emplacement.libelle} perdue",
                            "La liaison avec la radio est coupée : reconnexion automatique en cours. Vérifiez qu'elle est allumée et à portée.")
                    } else if (maintenant && avant == false) {
                        alertes.retirerEtat(id)
                    }
                    prete[i] = maintenant
                }
            }
        }
    }

    /** Le central ne répond plus : chercher le satellite (une seule recherche à la fois). */
    fun lancerLaRecherche(alaMain: Boolean) {
        if (rechercheEnCours) return
        rechercheEnCours = true
        porteeBascule.launch { try { if (alaMain) bascule.chercherEtBasculer() else bascule.chercherSansDeranger() } finally { rechercheEnCours = false } }
    }

    /** La version publiée sur le site (/mobile/version.json), ou null hors réseau. */
    suspend fun versionPubliee(): fr.assistacrise.mobile.domaine.VersionPubliee? = runCatching {
        val texte = http.get("${BuildConfig.URL_SITE}/mobile/version.json").bodyAsText()
        kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
            .decodeFromString(fr.assistacrise.mobile.domaine.VersionPubliee.serializer(), texte)
    }.getOrNull()
    val depot by lazy { DepotMissions(api, magasin, file) { if (equipes.connues) equipes.equipes.value.map { it.id }.toSet() else null } }
    val equipes by lazy { DepotEquipes(api, magasin, file) }
    val suivi by lazy { DepotSuivi(magasin, file) { System.currentTimeMillis() } }

    // Distance parcourue depuis « je pars » (relevé kilométrique, 28/11/2026). Le fichier n'existe
    // qu'entre le départ et le retour déclarés dans l'application ; il ne garde que la distance
    // et la dernière position, jamais la trace.
    private val verrouDistance = kotlinx.coroutines.sync.Mutex()

    suspend fun commencerDistance() = verrouDistance.withLock {
        magasin.ecrire(FICHIER_DISTANCE, fr.assistacrise.mobile.domaine.DistanceParcourue().enTexte())
    }

    suspend fun noterPourDistance(r: fr.assistacrise.mobile.domaine.Releve) = verrouDistance.withLock {
        val texte = magasin.lire(FICHIER_DISTANCE) ?: return@withLock
        val d = fr.assistacrise.mobile.domaine.DistanceParcourue.depuis(texte)
        d.ajouter(r)
        magasin.ecrire(FICHIER_DISTANCE, d.enTexte())
    }

    suspend fun distanceDepuisLeDepart(): Int? =
        magasin.lire(FICHIER_DISTANCE)?.let { fr.assistacrise.mobile.domaine.DistanceParcourue.depuis(it).kilometres }

    suspend fun oublierDistance() = verrouDistance.withLock { magasin.effacer(FICHIER_DISTANCE) }
    val citoyen by lazy { DepotCitoyen(api, magasin, file) }
    val radio by lazy { Radios(this) }
    /** APK pilotage (01/12/2026) : main courante locale, crise du poste, dernière situation connue. */
    val posteHorsLigne by lazy {
        fr.assistacrise.mobile.donnees.PosteHorsLigne(magasin, file, { System.currentTimeMillis() }) { UUID.randomUUID().toString() }
    }
    val postePilotage by lazy { PostePilotage(this) }
    /** Tablette de pilotage autonome (03/12/2026) : crises à proximité, créer, rejoindre, rattacher. */
    val crisesPilotage by lazy { CrisesPilotage(this) }
    val dossiers by lazy { DepotDossiers(api, magasin, file) { UUID.randomUUID().toString() } }
    val degats by lazy { DepotDegats(api, magasin, file) { UUID.randomUUID().toString() } }
    val terrain by lazy {
        DepotTerrain(magasin, file, { session.compte.value?.id }, { System.currentTimeMillis() },
            { java.time.Instant.now().toString() })
    }
    val points by lazy { fr.assistacrise.mobile.donnees.DepotPoints(api, magasin) }
    val pointsEau by lazy { fr.assistacrise.mobile.donnees.DepotPointsEau(api, magasin, file) { UUID.randomUUID().toString() } }
    /** Animaux d'élevage (12/12/2026) : signalements et transferts de mon équipe. */
    val animaux by lazy { fr.assistacrise.mobile.donnees.DepotAnimaux(api, magasin, file, { session.compte.value?.id }) { UUID.randomUUID().toString() } }
    val cartes by lazy { CartesHorsLigne(this) }
    /** Ce que la radio a entendu, gardé pour le serveur à part de la file (22/12/2026). */
    val entendus by lazy { fr.assistacrise.mobile.donnees.DepotEntendus(api, magasin, "Android ${android.os.Build.MODEL}") }
    /** Preuve de détention du nœud radio relié (22/12/2026). */
    val preuves by lazy {
        fr.assistacrise.mobile.donnees.DepotPreuveNoeud(api, magasin, { System.currentTimeMillis() },
            { runCatching { java.time.OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() })
    }
    val synchro by lazy {
        Synchronisation(api, file, depot, equipes, dossiers, radio, degats, terrain, "Android ${android.os.Build.MODEL}", pointsEau, animaux,
            entendus) { System.currentTimeMillis() }
    }
    val lien by lazy { IndicateurLien() }
    val reseau by lazy { ObservateurReseau(this) }
    val notifications by lazy { DepotNotifications(api, magasin) { UUID.randomUUID().toString() } }

    /** Coffre de la collectivité (04/12/2026) : le plan communal, lisible seulement après le code
     * ou l'empreinte de la personne ; APK pilotage seulement. */
    val coffre by lazy { CoffreCollectivite(this, File(filesDir, "coffre")) }
    val depotCoffre by lazy {
        fr.assistacrise.mobile.donnees.DepotCoffre(coffre, magasin, { notifications.installation() }, { System.currentTimeMillis() },
            demander = { installation, version -> api.monCoffre(installation, version) },
            confirmer = { installation -> api.coffreEfface(installation) })
    }
    val benevole by lazy { DepotBenevole(api, magasin) }
    val veille by lazy {
        Veille(magasin, notifications, equipes, depot) { relire ->
            if (relire && equipes.equipes.value.isNotEmpty()) benevole.chargerLesDossiers(equipes.equipes.value.map { it.id }.toSet())
            benevole.dossiers.value
        }
    }
    val alertes by lazy { Alertes(this) }
    /** La sonnette (30/11/2026) : prévenu de ce qui me concerne, au lieu de tout relire chaque minute. */
    val sonnette by lazy { fr.assistacrise.mobile.donnees.Sonnette(api) }
    val ecouteSonnette by lazy { EcouteSonnette(this) }
    val chef by lazy { ChefDeMission(this) }
    /** La carte du terrain hors réseau (27/11/2026) : marqueurs du central, manifestations du jour. */
    val carteTerrain by lazy {
        fr.assistacrise.mobile.donnees.DepotCarteTerrain(api, magasin, { fr.assistacrise.mobile.ui.instantDe(it) }, { System.currentTimeMillis() })
    }

    /**
     * Mes présences en manifestation, vues comme des engagements (27/11/2026, décision de Sylvain :
     * la position est partagée du pointage « présent » à la fin du créneau). Le suivi les traite
     * comme l'engagement d'une équipe : même consentement, même avertissement, arrêt à la fin.
     */
    fun engagementsDeManifestation(): List<fr.assistacrise.mobile.domaine.Equipe> =
        carteTerrain.presencesEnCours().map { (m, p, _) ->
            fr.assistacrise.mobile.domaine.Equipe(id = "manif:${p.id}", nom = "Manifestation « ${m.titre} »", engagementDebut = p.debut)
        }

    /** Les engagements que le suivi considère : mes équipes, plus mes présences en manifestation.
     * `connues` à null (pas de réseau) : on ne sait rien des équipes, sauf qu'un créneau de
     * manifestation terminé arrête le suivi sans attendre le réseau. */
    fun engagementsPourLeSuivi(connues: List<fr.assistacrise.mobile.domaine.Equipe>?): List<fr.assistacrise.mobile.domaine.Equipe>? = when {
        connues != null -> connues + engagementsDeManifestation()
        carteTerrain.presenceTermineeRecemment() && equipes.equipes.value.none { it.engagee } -> engagementsDeManifestation()
        else -> null
    }
    val messagerieRadio by lazy { MessagerieRadio(this) }
    /** Navigateur hors ligne (28/11/2026) : cartes d'itinéraire, fermetures, calcul sur le téléphone. */
    val itineraire by lazy { DepotItineraire(this) }
    val navigateur by lazy { Navigateur(this) }

    /** L'application est-elle à l'écran, et quel fil y est ouvert ? Ce qu'on lit déjà ne sonne pas. */
    @Volatile var premierPlan = false
    @Volatile var equipeAffichee: String? = null

    private val verrouRestauration = Mutex()
    @Volatile private var restaure = false
    /** L'état a-t-il déjà été relu du disque dans ce processus ? (Faux dans un processus neuf.) */
    val estRestaure: Boolean get() = restaure

    /**
     * Relit du disque ce que le lancement précédent a laissé. Une seule fois par processus,
     * qui que ce soit qui le demande en premier — l'écran, ou la tâche de fond réveillée
     * alors que l'application est fermée. Relire deux fois écraserait l'état en mémoire.
     */
    suspend fun restaurer() = verrouRestauration.withLock {
        if (restaure) return@withLock
        serveur.restaurer()
        // Sur un satellite au dernier lancement : sa session à lui, pas celle du central.
        if (serveur.satellite.value != null) session.basculerEspace(satellite = true) else session.restaurer()
        bascule.reprendre()
        file.restaurer()
        // Les actions écrites avant que le compte soit noté sont à la personne connectée.
        session.compte.value?.id?.let { id ->
            if (session.dernierCompte() == null) session.retenirDernierCompte(id)
            file.adopter(id)
        }
        // Les messages entendus par la radio ne sont plus dans la file : ceux qu'une version
        // précédente y a laissés passent dans leur dépôt.
        entendus.restaurer()
        file.extraire(fr.assistacrise.mobile.domaine.ActionEnAttente.GENRE_ENTENDU_RADIO).forEach { entendus.noter(it.charge) }
        preuves.restaurer()
        depot.restaurer()
        equipes.restaurer()
        suivi.restaurer()
        citoyen.restaurer()
        degats.restaurer()
        notifications.restaurer()
        benevole.restaurer()
        itineraire.restaurer()
        terrain.restaurer()
        points.restaurer()
        pointsEau.restaurer()
        animaux.restaurer()
        carteTerrain.restaurer()
        dossiers.restaurerConsignes()
        messagerieRadio.restaurer()
        if (Poste.pilotage) {
            depotCoffre.restaurer()
            // 90 jours sans contact : le coffre s'efface, réseau ou pas.
            depotCoffre.verifierPeremption()
            notifications.quandEffacer = { depotCoffre.effacerSurOrdre() }
        }
        restaure = true
    }

    /**
     * Une connexion vient d'être acceptée par le serveur, la session n'est pas encore ouverte. Si
     * ce n'est pas le compte qui s'était connecté en dernier sur ce téléphone (session précédente
     * tombée sans déconnexion, téléphone de service repris par un collègue), tout ce qui reste du
     * précédent est effacé d'abord : ses envois en attente ne partent pas sous le nouveau compte,
     * et ses dossiers, messages et journaux ne s'affichent pas.
     */
    private suspend fun accueillir(compte: fr.assistacrise.mobile.domaine.Compte) {
        restaurer()
        val precedent = session.dernierCompte()
        val restes = file.actions.value.any { it.compte != null && it.compte != compte.id }
        if ((precedent != null && precedent != compte.id) || restes) {
            if (Poste.pilotage) depotCoffre.toutEffacer()
            effacerLesDonneesLocales()
            session.oublierLAutreEspace()
        }
        file.adopter(compte.id)
    }

    /**
     * Efface du téléphone tout ce qui appartient au compte : à la déconnexion, et quand un autre
     * compte se connecte. Chaque dépôt vide sa mémoire et ses fichiers ; puis le magasin est
     * nettoyé de tout ce qui n'est pas propre au téléphone, pour que rien n'y reste par oubli
     * (photos en attente, plans d'urgence et sauvegardes de radio avec leurs clés, copies de la
     * situation du poste, fils d'équipes quittées).
     */
    suspend fun effacerLesDonneesLocales() {
        radio.toutDeconnecter()
        depot.toutEffacer()
        equipes.toutEffacer()
        suivi.toutEffacer()
        terrain.toutEffacer()
        points.toutEffacer(); pointsEau.toutEffacer(); carteTerrain.toutEffacer()
        animaux.toutEffacer(file.actions.value)
        messagerieRadio.toutEffacer()
        itineraire.oublier()
        citoyen.toutEffacer()
        alertes.toutRetirer()
        veille.toutEffacer()
        dossiers.toutEffacer(file.actions.value)
        benevole.toutEffacer()
        degats.effacerSecteur()
        posteHorsLigne.toutEffacer()
        entendus.toutEffacer()
        preuves.toutEffacer()
        file.toutEffacer()
        file.oublierLIllisible()
        magasin.effacerSauf { nom -> nom in GARDES_A_LA_DECONNEXION || nom.startsWith("session") || nom.startsWith("radio-m") }
    }

    /**
     * Un plantage (02/12/2026, « ajouter une radio MeshCore fait planter l'application ») : sa
     * trace est gardée dans un fichier, et Compte l'affiche au prochain démarrage pour la copier.
     * Rien ne part seul vers le serveur.
     */
    private fun retenirLesPlantages() {
        val precedent = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { fil, erreur ->
            runCatching {
                val trace = java.io.StringWriter().also { erreur.printStackTrace(java.io.PrintWriter(it)) }.toString()
                java.io.File(filesDir, FICHIER_PLANTAGE).writeText(
                    "Version ${BuildConfig.VERSION_NAME} · ${java.util.Date()} · fil ${fil.name}\n" + trace.take(12_000))
            }
            precedent?.uncaughtException(fil, erreur)
        }
    }

    /** La trace du dernier plantage, ou null. */
    fun dernierPlantage(): String? = runCatching { java.io.File(filesDir, FICHIER_PLANTAGE).takeIf { it.exists() }?.readText() }.getOrNull()
    fun oublierLePlantage() { runCatching { java.io.File(filesDir, FICHIER_PLANTAGE).delete() } }

    companion object Plantage {
        const val FICHIER_PLANTAGE = "dernier-plantage.txt"
        /** Ce qui est au téléphone et non au compte : son jeton d'appareil et son identifiant
         * d'installation, le dernier compte connecté, le serveur du moment et l'adresse du
         * satellite saisie ou acceptée, la mise à jour reportée, l'état du coffre (géré à part). */
        private val GARDES_A_LA_DECONNEXION = setOf("appareil", "installation", "dernier-compte", "zone", "serveur-satellite",
            "satellite-adresse-saisie", "satellites-acceptes", "mise-a-jour-reportee", "coffre-etat.json")
    }
}

/** Une adresse du réseau local : IP privée (RFC 1918), nom en .local, ou la machine de développement. */
internal fun adresseLocale(hote: String): Boolean {
    val h = hote.lowercase()
    if (h == "localhost" || h == "10.0.2.2" || h.endsWith(".local")) return true
    val o = h.split('.').mapNotNull { it.toIntOrNull() }
    if (o.size != 4 || h.count { it == '.' } != 3) return false
    return o[0] == 10 || (o[0] == 192 && o[1] == 168) || (o[0] == 172 && o[1] in 16..31)
}
