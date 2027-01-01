package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.StatutMission
import fr.assistacrise.mobile.domaine.repetitionRadioDue
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** La radio de l'intervenant, vue d'ici : elle sait, ou non, porter un message à une équipe. */
fun interface EmetteurRadio {
    /** @return le ou les protocoles (`MESHCORE`, `MESHTASTIC`, ou `MESHTASTIC,MESHCORE` quand le
     * téléphone tient une radio de chaque, 23/11/2026) par lesquels le message est parti sur le
     * canal radio de cette équipe, ou `null` s'il n'est pas parti. */
    suspend fun envoyerAEquipe(equipe: fr.assistacrise.mobile.domaine.Equipe, texte: String): String?
}

/**
 * Fait partir la file d'attente. Le seul endroit qui sait traduire une action en appel au
 * serveur : la file, elle, ne sait pas ce qu'elle transporte.
 */
class Synchronisation(
    private val api: ClientApi,
    private val file: FileAttente,
    private val missions: DepotMissions,
    private val equipes: DepotEquipes,
    private val dossiers: DepotDossiers? = null,
    private val radio: EmetteurRadio? = null,
    private val degats: DepotDegats? = null,
    private val terrain: DepotTerrain? = null,
    /** Le nom de l'appareil, pour « entendu par » (un modèle de téléphone, rien de personnel). */
    private val appareil: String = "téléphone",
    private val pointsEau: DepotPointsEau? = null,
    private val animaux: DepotAnimaux? = null,
    /** Les messages entendus par la radio (22/12/2026) : à part de la file, envoyés par lots. */
    private val entendus: DepotEntendus? = null,
    private val horloge: () -> Long = { 0L },
) {
    /**
     * Envoie ce qui attend, puis relit ce qui a changé — pour que l'affichage repose sur ce
     * que le serveur a réellement enregistré.
     *
     * @return le nombre d'actions accusées.
     */
    suspend fun envoyerLaFile(force: Boolean = false): Int = passer(force, seule = null)

    /**
     * Le premier essai d'un geste urgent (message de terrain) : cette action seule, tout de
     * suite, sans attendre la vidange ou la relève en cours. Sans réponse du serveur, elle part
     * aussitôt par la radio ; elle reste en file dans tous les cas tant qu'il ne l'a pas accusée.
     */
    suspend fun envoyerEnPriorite(idAction: String): Int = passer(force = true, seule = idAction)

    private suspend fun passer(force: Boolean, seule: String?): Int {
        var missionsTouchees = false
        var injoignable = false
        val envoyer: suspend (ActionEnAttente) -> Reponse<Unit> = { action ->
            val reponse: Reponse<Unit> = when (action.genre) {
                ActionEnAttente.GENRE_STATUT_MISSION -> {
                    val statut = StatutMission.entries.firstOrNull { it.name == action.charge }
                    if (statut == null) Reponse.Refus(400, "Statut inconnu de cette version de l'application.")
                    else api.changerStatutMission(action.cible, statut).also { if (it is Reponse.Ok) missionsTouchees = true }
                }
                ActionEnAttente.GENRE_MESSAGE_EQUIPE -> when (val r = api.ecrireAEquipe(action.cible, action.charge, action.radio, action.id)) {
                    // La réponse est le fil à jour : on le garde, le message y figure déjà.
                    is Reponse.Ok -> { equipes.garderFil(action.cible, r.valeur); Reponse.Ok(Unit) }
                    is Reponse.Refus -> r
                    // Pas de réseau : le message part sur le canal radio de l'équipe, une
                    // seule fois. L'action reste en file — les coéquipiers l'ont entendu,
                    // le serveur pas encore.
                    is Reponse.Injoignable -> { repliRadio(action); r }
                }
                // Pas de réseau : l'étiquette part sur le canal radio de l'équipe ; le message
                // reste en file pour le serveur.
                ActionEnAttente.GENRE_MESSAGE_TERRAIN -> when (val r = api.envoyerMessageTerrain(action.charge)) {
                    is Reponse.Injoignable -> { repliRadio(action); r }
                    else -> r
                }
                ActionEnAttente.GENRE_POSITION -> {
                    val coordonnees = action.charge.split(",").mapNotNull { it.toDoubleOrNull() }
                    if (coordonnees.size != 2) Reponse.Refus(400, "Position illisible.")
                    else api.declarerMaPosition(coordonnees[0], coordonnees[1])
                }
                ActionEnAttente.GENRE_DEPOT -> {
                    val cle = dossiers?.clePhotoDuDepot(action)
                    val octets = cle?.let { dossiers?.lireOctets(it) }
                    if (cle != null && octets == null) Reponse.Refus(400, "La photo jointe n'est plus sur ce téléphone.")
                    else api.deposer(action.cible, action.charge, octets, action.id).also { if (it is Reponse.Ok) dossiers?.oublierLesOctets(action) }
                }
                ActionEnAttente.GENRE_COMMENTAIRE -> api.commenter(action.cible, action.charge, action.id)
                ActionEnAttente.GENRE_BESOIN -> api.declarerBesoin(action.cible, action.charge, action.id)
                ActionEnAttente.GENRE_DOSSIER_TERMINE -> api.terminerDossier(action.cible)
                ActionEnAttente.GENRE_PHOTO -> envoyerPhoto(action)
                ActionEnAttente.GENRE_CONSTAT -> api.envoyerConstat(action.charge)
                // Un serveur pas encore à jour (404) : on garde pour plus tard, rien n'est perdu.
                ActionEnAttente.GENRE_ENTENDU_RADIO -> when (val r = api.envoyerEntendu(action.charge, appareil)) {
                    is Reponse.Refus -> if (r.code == 404) Reponse.Injoignable("Serveur pas encore à jour.") else r
                    else -> r
                }
                ActionEnAttente.GENRE_PHOTO_CONSTAT -> envoyerPhotoConstat(action)
                // Points d'eau (24/11/2026) : un serveur pas encore à jour (404) garde la file.
                ActionEnAttente.GENRE_SIGNALEMENT_PEI -> when (val r = api.envoyerSignalementPei(action.charge)) {
                    is Reponse.Refus -> if (r.code == 404) Reponse.Injoignable("Serveur pas encore à jour.") else r
                    else -> r
                }
                ActionEnAttente.GENRE_PHOTO_SIGNALEMENT_PEI -> envoyerPhotoSignalementPei(action)
                ActionEnAttente.GENRE_ETAT_POINT_EAU -> {
                    missionsTouchees = true
                    when (val r = api.envoyerEtatPointEau(action.cible, action.charge)) {
                        is Reponse.Refus -> if (r.code == 404) Reponse.Injoignable("Serveur pas encore à jour.") else r
                        else -> r
                    }
                }
                // Animaux d'élevage (12/12/2026) : le dépôt sait traduire, et garde la file sur un 404.
                ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX -> when (val r = animaux?.envoyerSignalement(action)
                    ?: Reponse.Refus(400, "Action inconnue de cette version de l'application.")) {
                    // Pas de réseau : l'étiquette ⚑ANI part une fois sur le canal radio de
                    // l'équipe, avec le même code ; l'action reste en file jusqu'à l'envoi par
                    // les données (12/12/2026).
                    is Reponse.Injoignable -> { repliRadio(action); r }
                    else -> r
                }
                ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT ->
                    animaux?.envoyerAvancement(action) ?: Reponse.Refus(400, "Action inconnue de cette version de l'application.")
                ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON ->
                    animaux?.envoyerAvancementLivraison(action) ?: Reponse.Refus(400, "Action inconnue de cette version de l'application.")
                else -> Reponse.Refus(400, "Action inconnue de cette version de l'application.")
            }
            if (reponse is Reponse.Injoignable) injoignable = true
            reponse
        }
        val accusees = if (seule != null) { if (file.envoyerSeule(seule, envoyer)) 1 else 0 } else file.vider(force, envoyer)
        if (seule == null) {
            // Ce que la vidange n'a pas tenté (elle s'arrête au premier « injoignable ») ne doit
            // pas attendre son tour pour partir par la radio ; et un message prioritaire déjà
            // émis, resté sans accusé, est réémis à 1, 3 puis 10 minutes.
            for (action in file.actions.value) {
                if (action.etat != EtatAction.EN_ATTENTE) continue
                if (injoignable || action.tentatives > 0) repliRadio(action)
            }
            // Les messages entendus par la radio : par lots, après les gestes de la personne.
            if (!injoignable) entendus?.envoyer()
        }
        if (missionsTouchees) missions.rafraichir()
        terrain?.apresSynchronisation()
        // Tout ce qui a été saisi dans le secteur embarqué est parti : il s'efface (décision du 20/11/2026).
        degats?.apresSynchronisation()
        return accusees
    }

    /**
     * Le repli radio d'une action que le serveur n'a pas pu recevoir : le texte (ou l'étiquette ⚑)
     * part sur le canal radio de l'équipe. Une seule fois, sauf un message de terrain prioritaire
     * (danger, premiers secours) que le serveur n'a pas accusé : réémis à 1, 3 puis 10 minutes.
     * Sans radio prête ou sans canal pour l'équipe, rien ne part et l'action attend le réseau.
     */
    private suspend fun repliRadio(prevue: ActionEnAttente) {
        val emetteur = radio ?: return
        // Une émission à la fois : deux passages simultanés (vidange et geste prioritaire)
        // n'émettent pas deux fois la même action, la seconde la relit déjà partie.
        verrouEmission.withLock {
            val action = file.actions.value.firstOrNull { it.id == prevue.id && it.etat == EtatAction.EN_ATTENTE } ?: return
            if (action.parRadio && !repetitionRadioDue(action, horloge())) return
            val (equipe, texte) = when (action.genre) {
                ActionEnAttente.GENRE_MESSAGE_EQUIPE -> equipes.equipes.value.firstOrNull { it.id == action.cible } to action.charge
                ActionEnAttente.GENRE_MESSAGE_TERRAIN -> equipes.equipes.value.firstOrNull { it.id == action.cible } to terrain?.etiquette(action)
                ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX ->
                    (animaux?.equipeDe(action)?.let { id -> equipes.equipes.value.firstOrNull { it.id == id } }
                        ?: equipes.equipes.value.firstOrNull()) to animaux?.etiquetteRadio(action)
                else -> return
            }
            if (equipe == null || texte == null) return
            emetteur.envoyerAEquipe(equipe, texte)?.let { protocole -> file.noterParRadio(action.id, protocole) }
        }
    }

    private val verrouEmission = Mutex()

    /**
     * Le serveur a accusé par radio l'envoi de code [ident] (« ✓ A-ident ») : la file le marque
     * accusé (il y reste jusqu'à la réponse du serveur par les données), le journal le dit reçu.
     *
     * @return le nombre d'actions touchées.
     */
    suspend fun accuseDuServeur(ident: String): Int {
        val touchees = file.accuseDuServeur(ident)
        if (touchees.isNotEmpty()) terrain?.noterAccuseRadio(touchees.map { it.id }.toSet())
        return touchees.size
    }

    private suspend fun envoyerPhotoSignalementPei(action: ActionEnAttente): Reponse<Unit> {
        val depot = pointsEau ?: return Reponse.Refus(400, "Action inconnue de cette version de l'application.")
        val photo = depot.lirePhoto(action) ?: return Reponse.Refus(400, "Photo illisible.")
        val octets = depot.octets(photo) ?: return Reponse.Refus(400, "Les données de cette photo ne sont plus sur ce téléphone.")
        return when (val r = api.envoyerPhotoSignalementPei(action.cible, octets, photo.commentaire)) {
            is Reponse.Ok -> {
                val recue = r.valeur
                if (recue != null && !recue.equals(photo.empreinte, ignoreCase = true)) {
                    Reponse.Refus(409, "L'empreinte de la photo reçue par le serveur ne correspond pas à celle prise ici. Signalez-le à votre encadrement.")
                } else {
                    depot.oublierLesOctets(action)
                    Reponse.Ok(Unit)
                }
            }
            is Reponse.Refus -> if (r.code == 404) Reponse.Injoignable("Serveur pas encore à jour.") else r
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun envoyerPhotoConstat(action: ActionEnAttente): Reponse<Unit> {
        val depot = degats ?: return Reponse.Refus(400, "Action inconnue de cette version de l'application.")
        val photo = depot.lirePhoto(action) ?: return Reponse.Refus(400, "Photo illisible.")
        val octets = depot.octets(photo) ?: return Reponse.Refus(400, "Les données de cette photo ne sont plus sur ce téléphone.")
        return when (val r = api.envoyerPhotoConstat(action.cible, octets, photo.commentaire)) {
            is Reponse.Ok -> {
                val recue = r.valeur
                if (recue != null && !recue.equals(photo.empreinte, ignoreCase = true)) {
                    Reponse.Refus(409, "L'empreinte de la photo reçue par le serveur ne correspond pas à celle prise ici. Signalez-le à votre encadrement.")
                } else {
                    depot.oublierLesOctets(action)
                    Reponse.Ok(Unit)
                }
            }
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun envoyerPhoto(action: ActionEnAttente): Reponse<Unit> {
        val depot = dossiers ?: return Reponse.Refus(400, "Action inconnue de cette version de l'application.")
        val photo = depot.lirePhotoEnAttente(action) ?: return Reponse.Refus(400, "Photo illisible.")
        val octets = depot.octetsEnAttente(photo) ?: return Reponse.Refus(400, "Les données de cette photo ne sont plus sur ce téléphone.")
        return when (val r = api.deposerPhoto(action.cible, octets, photo.commentaire, action.id)) {
            is Reponse.Ok -> {
                val recue = r.valeur.empreinte
                if (recue != null && !recue.equals(photo.empreinte, ignoreCase = true)) {
                    // Le serveur n'a pas reçu les octets qui sont partis d'ici. On ne l'efface pas
                    // en silence : la photo reste visible comme refusée, avec la raison.
                    Reponse.Refus(409, "L'empreinte de la photo reçue par le serveur ne correspond pas à celle prise ici. Signalez-le à votre encadrement.")
                } else {
                    depot.oublierLesOctets(action)
                    depot.rafraichir(action.cible)
                    Reponse.Ok(Unit)
                }
            }
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }
}
