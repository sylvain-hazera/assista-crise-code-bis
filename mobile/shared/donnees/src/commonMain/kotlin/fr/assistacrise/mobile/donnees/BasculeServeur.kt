package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Basculer du central vers le satellite du site, et revenir (23/11/2026).
 *
 * « Si elle ne se connecte pas au central, elle détecte le satellite et s'y connecte, et le cas
 * échéant demande l'IP du serveur satellite. »
 *
 * 1. Le central est jugé injoignable après [SEUIL_ECHECS] échecs réseau consécutifs (un seul
 *    raté n'est pas une panne).
 * 2. On cherche : les satellites annoncés en mDNS sur le Wi-Fi ([decouvrir], fourni par la
 *    plateforme), puis les adresses que le central a données quand il répondait, puis
 *    l'adresse saisie la dernière fois. Le premier qui répond à la sonde est retenu — s'il est
 *    **connu** : une adresse donnée par le central, saisie par la personne, ou déjà acceptée
 *    par elle. Un serveur qui ne fait que s'annoncer sur le réseau n'est jamais adopté seul
 *    (22/12/2026) : [etat] passe à [Etat.A_CONFIRMER] et l'écran demande l'accord, en montrant
 *    son nom et son adresse. N'importe quel appareil du Wi-Fi peut s'annoncer « satellite ».
 * 3. Rien trouvé : [etat] passe à [Etat.ADRESSE_DEMANDEE] — l'écran demande l'IP.
 *    **Une seule fois par connexion Wi-Fi** (02/01/2027, panne de fibre : la question revenait
 *    tous les trois échecs). Elle n'est posée ni sans Wi-Fi ou câble (un satellite n'est pas
 *    joignable en 4G), ni à qui n'a aucun satellite connu ; elle peut l'être de nouveau sur un
 *    autre Wi-Fi, ou après un vrai retour du central. Entre-temps la recherche continue sans
 *    rien afficher, et un satellite connu qui revient est rejoint.
 * 4. Sur le satellite, la session est celle du satellite (mêmes identifiants : il en a la
 *    copie) ; le central est resondé régulièrement, et l'on y revient dès qu'il répond.
 */
class BasculeServeur(
    private val serveur: Serveur,
    private val session: Session,
    private val sonde: suspend (String) -> Boolean,
    private val decouvrir: suspend () -> List<Pair<String, String>>,   // (url, nom)
    /** La connexion Wi-Fi ou filaire du moment (un identifiant par connexion), ou null. */
    private val reseauLocal: () -> String? = { "local" },
) {
    enum class Etat { CENTRAL, RECHERCHE, ADRESSE_DEMANDEE, A_CONFIRMER, SATELLITE }

    /** Le serveur qui s'annonce satellite sans être connu, en attente de l'accord de la personne. */
    private val _proposition = MutableStateFlow<SatelliteActif?>(null)
    val proposition: StateFlow<SatelliteActif?> = _proposition

    private val _etat = MutableStateFlow(if (serveur.satellite.value != null) Etat.SATELLITE else Etat.CENTRAL)
    val etat: StateFlow<Etat> = _etat
    private var echecs = 0
    private var reussites = 0

    /** La connexion sur laquelle la question a déjà été posée, et les serveurs déjà refusés. */
    private var demandeeSur: String? = null
    private var demandeRelue = false
    private val refuses = mutableSetOf<String>()

    /** La fenêtre a été ouverte par la personne : elle ne se ferme pas toute seule. */
    private var ouverteALaMain = false

    /** Au démarrage, une fois le serveur relu : sur le satellite si on l'avait quitté ainsi. */
    fun reprendre() {
        _etat.value = if (serveur.satellite.value != null) Etat.SATELLITE else Etat.CENTRAL
    }

    /** Chaque appel au serveur du moment : il a répondu, ou non. Rend vrai s'il faut chercher. */
    fun noter(repondu: Boolean): Boolean {
        if (repondu && !ouverteALaMain && (_etat.value == Etat.ADRESSE_DEMANDEE || _etat.value == Etat.A_CONFIRMER)) {
            // Le central répond : la question n'a plus lieu d'être.
            _proposition.value = null
            _etat.value = Etat.CENTRAL
        }
        if (_etat.value != Etat.CENTRAL) return false
        if (repondu) {
            echecs = 0
            if (++reussites == SEUIL_RETOUR) oublierLaDemande()   // un seul « oui » n'est pas un retour
            return false
        }
        echecs++
        reussites = 0
        return echecs >= SEUIL_ECHECS && (echecs - SEUIL_ECHECS) % ESPACEMENT_RECHERCHES == 0
    }

    private fun oublierLaDemande() {
        demandeeSur = null
        demandeRelue = true
        refuses.clear()
    }

    private suspend fun dejaDemandeSur(reseau: String): Boolean {
        if (!demandeRelue) { demandeeSur = serveur.demandeSur(); demandeRelue = true }
        return demandeeSur == reseau
    }

    private suspend fun retenirLaDemande(reseau: String) {
        demandeeSur = reseau
        demandeRelue = true
        serveur.retenirDemandeSur(reseau)
    }

    /** La recherche lancée par l'application elle-même : rien à l'écran tant qu'il n'y a rien à dire. */
    suspend fun chercherSansDeranger(): String? {
        val reseau = reseauLocal() ?: return null
        if (_etat.value != Etat.CENTRAL) return null
        val (connu, inconnu) = trouver()
        // Quelques secondes ont passé : le central a pu revenir, ou la personne ouvrir la fenêtre.
        if (_etat.value != Etat.CENTRAL || echecs == 0) return null
        if (connu != null) { basculer(connu.url, connu.nom); return connu.nom }
        if (inconnu != null && inconnu.url !in refuses) {
            ouverteALaMain = false
            _proposition.value = inconnu
            _etat.value = Etat.A_CONFIRMER
            return null
        }
        if (dejaDemandeSur(reseau) || serveur.adressesConnues().isEmpty()) return null
        retenirLaDemande(reseau)
        ouverteALaMain = false
        _etat.value = Etat.ADRESSE_DEMANDEE
        return null
    }

    /** À la demande de la personne : cherche un satellite qui répond, et s'y connecte. Rend son nom,
     * ou null (l'IP est alors demandée). */
    suspend fun chercherEtBasculer(): String? {
        ouverteALaMain = true
        _etat.value = Etat.RECHERCHE
        val (connu, inconnu) = trouver()
        if (connu != null) { basculer(connu.url, connu.nom); return connu.nom }
        _proposition.value = inconnu
        _etat.value = if (inconnu != null) Etat.A_CONFIRMER else Etat.ADRESSE_DEMANDEE
        return null
    }

    /** (le premier satellite connu qui répond, sinon le premier inconnu qui répond). */
    private suspend fun trouver(): Pair<SatelliteActif?, SatelliteActif?> {
        val candidats = mutableListOf<Pair<String, String>>()
        runCatching { decouvrir() }.getOrDefault(emptyList()).forEach { candidats += it }
        serveur.connus().forEach { s -> s.urls.forEach { candidats += it to s.nom } }
        Serveur.adresseLocaleValide(serveur.adresseSaisie())?.let { candidats += it to "Satellite" }
        val connus = serveur.adressesConnues()
        var inconnu: SatelliteActif? = null
        for ((url, nom) in candidats.distinctBy { it.first }) {
            val propre = Serveur.adresseLocaleValide(url) ?: continue
            if (propre !in connus && inconnu != null) continue   // un seul inconnu sera proposé
            if (!sonde(propre)) continue
            if (propre in connus) return SatelliteActif(propre, nom) to null
            inconnu = SatelliteActif(propre, nom)
        }
        return null to inconnu
    }

    /** La personne reconnaît le serveur proposé comme le satellite de son site : il est retenu
     * (les prochaines bascules vers lui se feront seules) et l'on s'y connecte. */
    suspend fun accepterLaProposition(): String? {
        val s = _proposition.value ?: return null
        if (_etat.value != Etat.A_CONFIRMER) return null
        _proposition.value = null
        if (!sonde(s.url)) { _etat.value = Etat.ADRESSE_DEMANDEE; return null }
        serveur.retenirAccepte(s.url)
        basculer(s.url, s.nom)
        return s.nom
    }

    /** L'adresse saisie à la main. Rend un message d'erreur, ou null si la bascule est faite. */
    suspend fun essayerAdresse(saisie: String): String? {
        val url = Serveur.adresseLocaleValide(saisie) ?: return "Adresse IP privée (ex. 192.168.1.20) ou nom en .local."
        if (!sonde(url)) return "Aucun satellite ne répond à cette adresse. Le téléphone est-il sur le Wi-Fi du site ?"
        _proposition.value = null
        serveur.retenirSaisie(saisie)
        basculer(url, "Satellite")
        return null
    }

    /** Sur le satellite : le central répond-il de nouveau ? Si oui, on y revient. */
    suspend fun verifierRetour(): Boolean {
        if (_etat.value != Etat.SATELLITE) return false
        if (!sonde(serveur.urlCentral)) return false
        revenirAuCentral()
        return true
    }

    suspend fun revenirAuCentral() {
        serveur.utiliser(null)
        session.basculerEspace(satellite = false)
        echecs = 0
        oublierLaDemande()
        _etat.value = Etat.CENTRAL
    }

    /** À la main (écran Compte) : se connecter à un satellite en donnant son adresse. */
    fun demanderAdresse() {
        if (_etat.value == Etat.CENTRAL || _etat.value == Etat.A_CONFIRMER) {
            ouverteALaMain = true
            _proposition.value = null
            _etat.value = Etat.ADRESSE_DEMANDEE
        }
    }

    /** L'écran a renoncé à chercher (« continuer sans réseau ») : on reste sur le central, et la
     * question ne revient pas sur cette connexion. */
    suspend fun abandonner() {
        if (_etat.value == Etat.ADRESSE_DEMANDEE || _etat.value == Etat.RECHERCHE || _etat.value == Etat.A_CONFIRMER) {
            _proposition.value?.let { refuses += it.url }
            _proposition.value = null
            ouverteALaMain = false
            _etat.value = Etat.CENTRAL
            reseauLocal()?.let { retenirLaDemande(it) }
        }
    }

    private suspend fun basculer(url: String, nom: String) {
        serveur.utiliser(SatelliteActif(url, nom))
        session.basculerEspace(satellite = true)
        _etat.value = Etat.SATELLITE
    }

    companion object {
        const val SEUIL_ECHECS = 3
        /** Entre deux recherches discrètes, en nombre d'échecs : chaque recherche écoute le Wi-Fi quelques secondes. */
        const val ESPACEMENT_RECHERCHES = 10
        /** Réponses de suite du central avant de tenir la panne pour finie. */
        const val SEUIL_RETOUR = 5
    }
}
