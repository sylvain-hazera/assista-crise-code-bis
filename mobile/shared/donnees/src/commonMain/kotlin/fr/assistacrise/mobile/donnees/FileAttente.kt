package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.EtatAction
import fr.assistacrise.mobile.domaine.identifiantRadio
import fr.assistacrise.mobile.domaine.rangDEnvoi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlin.random.Random

/**
 * La file d'attente sortante (dossier § 5). Tout geste passe par elle, y compris en 4G.
 *
 * - **Persistée** : un redémarrage du téléphone ne perd rien.
 * - **Ordonnée** : les actions partent dans l'ordre où elles ont été déclarées, les messages de
 *   terrain d'abord et les photos ensuite (`rangDEnvoi`).
 * - **Visible** : `actions` est ce que l'écran affiche.
 * - **Purgée sur accusé seulement** : une action ne sort que si le serveur a dit oui. « Envoi
 *   tenté » ne prouve rien.
 * - **Jamais retenue par le réseau** (22/12/2026) : le verrou ne couvre que la lecture et
 *   l'écriture de la liste. Un geste s'écrit sur disque tout de suite, même pendant qu'une
 *   vidange attend une réponse du serveur.
 * - **À son propriétaire** : chaque action note le compte qui l'a faite, et ne part que sous lui.
 */
class FileAttente(
    private val magasin: Magasin,
    /** L'identifiant du compte connecté, ou null. */
    private val proprietaire: () -> String? = { null },
    private val horloge: () -> Long,
) {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }
    /** Protège la liste (mémoire et disque). Jamais tenu pendant un appel au serveur ou à la radio. */
    private val verrou = Mutex()
    /** Une seule vidange à la fois. */
    private val verrouVidange = Mutex()
    /** Les actions dont l'envoi est en cours (sous `verrou`) : une vidange et un envoi prioritaire
     * ne font jamais partir la même action en même temps. */
    private val enCours = mutableSetOf<String>()

    private val _actions = MutableStateFlow<List<ActionEnAttente>>(emptyList())
    val actions: StateFlow<List<ActionEnAttente>> = _actions

    /** Le fichier de la file n'a pas pu être relu au démarrage : il est gardé de côté, et l'écran
     * le dit (des envois qu'on croyait en attente ne partiront pas). */
    private val _illisible = MutableStateFlow(false)
    val illisible: StateFlow<Boolean> = _illisible

    suspend fun restaurer() = verrou.withLock {
        _illisible.value = magasin.lire(FICHIER_ILLISIBLE) != null
        val texte = magasin.lire(FICHIER) ?: return@withLock
        val lues = runCatching { json.decodeFromString(ListSerializer(ActionEnAttente.serializer()), texte) }.getOrNull()
        if (lues == null) {
            // Illisible n'est pas vide : le prochain ajout écraserait le fichier sans un mot.
            magasin.ecrire(FICHIER_ILLISIBLE, texte)
            magasin.effacer(FICHIER)
            _illisible.value = true
            return@withLock
        }
        _actions.value = lues
    }

    /** La personne a vu que la file précédente était illisible : la copie gardée est effacée. */
    suspend fun oublierLIllisible() = verrou.withLock {
        magasin.effacer(FICHIER_ILLISIBLE)
        _illisible.value = false
    }

    suspend fun ajouter(genre: String, cible: String, charge: String, libelle: String): ActionEnAttente = verrou.withLock {
        val action = ActionEnAttente(
            id = "${horloge()}-${Random.nextLong().toULong().toString(16)}",
            genre = genre, cible = cible, charge = charge, libelle = libelle, creeLe = horloge(), compte = proprietaire(),
        )
        enregistrer(_actions.value + action)
        action
    }

    /**
     * Comme `ajouter`, mais en remplaçant ce qui attendait déjà pour ce genre. Pour ce dont
     * seule la dernière valeur compte — une position : inutile d'envoyer dix positions
     * périmées au retour du réseau.
     */
    suspend fun remplacer(genre: String, cible: String, charge: String, libelle: String): ActionEnAttente = verrou.withLock {
        val action = ActionEnAttente(
            id = "${horloge()}-${Random.nextLong().toULong().toString(16)}",
            genre = genre, cible = cible, charge = charge, libelle = libelle, creeLe = horloge(), compte = proprietaire(),
        )
        enregistrer(_actions.value.filterNot { it.genre == genre && it.cible == cible } + action)
        action
    }

    /**
     * Note qu'une action vient de partir par la radio : le protocole, l'heure de la première
     * émission et le nombre d'émissions (un message prioritaire sans accusé est réémis).
     */
    suspend fun noterParRadio(id: String, protocole: String) = verrou.withLock {
        val maintenant = horloge()
        enregistrer(_actions.value.map {
            if (it.id != id) it
            else it.copy(radio = protocole, radioLe = if (it.radioLe > 0) it.radioLe else maintenant, emissionsRadio = it.emissionsRadio + 1)
        })
    }

    /**
     * Le serveur a accusé par radio l'envoi de code [ident] (« ✓ A-ident », 12/12/2026).
     * L'action est marquée accusée, et **reste en file** : un accusé radio n'a pas d'émetteur
     * vérifiable, donc seule la réponse du serveur par les données la fait sortir (il
     * dédoublonne par le même code). L'accusé arrête les réémissions radio et s'affiche.
     *
     * @return les actions nouvellement marquées, telles qu'elles étaient.
     */
    suspend fun accuseDuServeur(ident: String): List<ActionEnAttente> = verrou.withLock {
        val visees = _actions.value.filter { it.etat == EtatAction.EN_ATTENTE && !it.accuseRadio && identifiantRadio(it) == ident }
        if (visees.isEmpty()) return@withLock emptyList()
        val ids = visees.map { it.id }.toSet()
        enregistrer(_actions.value.map { a -> if (a.id in ids) a.copy(accuseRadio = true) else a })
        visees
    }

    suspend fun retirer(id: String) = verrou.withLock {
        enregistrer(_actions.value.filterNot { it.id == id })
    }

    /** Retire d'un coup toutes les actions d'un genre et les rend (les messages entendus par la
     * radio, que les versions précédentes rangeaient ici, passent dans leur propre dépôt). */
    suspend fun extraire(genre: String): List<ActionEnAttente> = verrou.withLock {
        val sorties = _actions.value.filter { it.genre == genre && it.id !in enCours }
        if (sorties.isNotEmpty()) enregistrer(_actions.value - sorties.toSet())
        sorties
    }

    /**
     * Une action refusée repasse en attente (la personne s'est reconnectée, ou a corrigé ce
     * qui manquait) : elle sera retentée à la prochaine vidange.
     */
    suspend fun reessayer(id: String) = verrou.withLock {
        enregistrer(_actions.value.map {
            if (it.id == id && it.etat == EtatAction.REFUSEE) it.copy(etat = EtatAction.EN_ATTENTE, erreur = null, tentatives = 0, prochainEssai = 0) else it
        })
    }

    /** Les actions écrites avant que le compte soit noté appartiennent au compte connecté au
     * moment où l'application les relit. */
    suspend fun adopter(compte: String) = verrou.withLock {
        if (_actions.value.any { it.compte == null }) enregistrer(_actions.value.map { if (it.compte == null) it.copy(compte = compte) else it })
    }

    suspend fun toutEffacer() = verrou.withLock { enregistrer(emptyList()) }

    /**
     * Tente d'envoyer ce qui attend. `force` ignore le recul progressif (geste de
     * l'utilisateur, retour du réseau).
     *
     * S'arrête au premier « injoignable » : si le serveur ne répond pas pour une action, il
     * ne répondra pas pour la suivante, et l'ordre doit être préservé — sauf pour une action
     * qui a déjà échoué `ESSAIS_BLOQUANTS` fois. Un refus, lui, ne bloque pas la suite : il
     * est noté et reste affiché. Une session expirée (401) n'est pas un refus de l'action :
     * la vidange s'arrête sans toucher à rien, tout repartira après la reconnexion.
     *
     * @return le nombre d'actions accusées.
     */
    suspend fun vider(force: Boolean = false, envoyer: suspend (ActionEnAttente) -> Reponse<Unit>): Int = verrouVidange.withLock {
        var accusees = 0
        // Tri stable : dans un même rang, l'ordre de déclaration.
        for (prevue in _actions.value.sortedBy { rangDEnvoi(it) }) {
            val action = reserver(prevue.id) ?: continue
            val suite = try {
                if (!force && enRecul(action)) {
                    // Une action qui ne retient plus les autres ne les fait pas attendre son recul.
                    if (action.tentatives <= ESSAIS_BLOQUANTS) Suite.ARRET else Suite.SUIVANTE
                } else noter(action, envoyer(action))
            } finally {
                liberer(action.id)
            }
            if (suite == Suite.ACCUSEE) accusees++
            if (suite == Suite.ARRET) break
        }
        accusees
    }

    /**
     * Envoie une seule action, tout de suite, sans attendre la vidange en cours ni son tour
     * dans la file : le premier essai d'un message de terrain ne patiente derrière rien.
     *
     * @return vrai si le serveur l'a accusée ; faux sinon (elle reste en file), ou si elle était
     * déjà en cours d'envoi.
     */
    suspend fun envoyerSeule(id: String, envoyer: suspend (ActionEnAttente) -> Reponse<Unit>): Boolean {
        val action = reserver(id) ?: return false
        return try { noter(action, envoyer(action)) == Suite.ACCUSEE } finally { liberer(id) }
    }

    private enum class Suite { ACCUSEE, SUIVANTE, ARRET }

    /** L'action, si elle est à envoyer maintenant par cet appelant : en attente, à ce compte,
     * et pas déjà en cours d'envoi. */
    private suspend fun reserver(id: String): ActionEnAttente? = verrou.withLock {
        val action = _actions.value.firstOrNull { it.id == id } ?: return@withLock null
        if (action.etat != EtatAction.EN_ATTENTE || id in enCours) return@withLock null
        // Le geste d'un autre compte (session fermée d'office, téléphone repris) ne part pas sous celui-ci.
        val moi = proprietaire()
        if (action.compte != null && moi != null && action.compte != moi) return@withLock null
        enCours += id
        action
    }

    private suspend fun liberer(id: String) = verrou.withLock { enCours -= id }

    /** Range la réponse du serveur pour cette action. */
    private suspend fun noter(action: ActionEnAttente, r: Reponse<Unit>): Suite = verrou.withLock {
        when (r) {
            is Reponse.Ok -> {
                enregistrer(_actions.value.filterNot { it.id == action.id })
                Suite.ACCUSEE
            }
            is Reponse.Refus -> if (r.code == 401) Suite.ARRET else {
                remplacer(courante(action).copy(etat = EtatAction.REFUSEE, erreur = r.message))
                Suite.SUIVANTE
            }
            is Reponse.Injoignable -> {
                val tentatives = action.tentatives + 1
                remplacer(courante(action).copy(
                    tentatives = tentatives,
                    prochainEssai = horloge() + recul(tentatives),
                    erreur = r.message,
                ))
                // Les premiers échecs arrêtent tout : c'est sans doute le réseau, et
                // l'ordre compte. Mais une action qui échoue encore et encore (le serveur
                // plante sur elle) ne doit pas retenir toutes les autres derrière elle.
                if (tentatives <= ESSAIS_BLOQUANTS) Suite.ARRET else Suite.SUIVANTE
            }
        }
    }

    /** En recul ? Une horloge du téléphone reculée entre-temps (réglage manuel, heure du réseau)
     * ne fait pas attendre au-delà du plus long recul. */
    private fun enRecul(action: ActionEnAttente): Boolean {
        val reste = action.prochainEssai - horloge()
        return reste > 0 && reste <= RECUL_MAX_MS
    }

    /** L'action telle qu'elle est maintenant : le rappel a pu la marquer entre-temps. */
    private fun courante(action: ActionEnAttente) = _actions.value.firstOrNull { it.id == action.id } ?: action

    /** Sous `verrou`. Une action retirée entre-temps (écartée, file effacée) ne revient pas. */
    private suspend fun remplacer(action: ActionEnAttente) =
        enregistrer(_actions.value.map { if (it.id == action.id) action else it })

    private suspend fun enregistrer(liste: List<ActionEnAttente>) {
        // Disque d'abord, mémoire ensuite : ce que l'écran montre est toujours déjà écrit.
        magasin.ecrire(FICHIER, json.encodeToString(ListSerializer(ActionEnAttente.serializer()), liste))
        _actions.value = liste
    }

    companion object {
        private const val FICHIER = "file-attente"
        private const val FICHIER_ILLISIBLE = "file-attente-illisible"
        const val RECUL_INITIAL_MS = 5_000L

        /** Nombre d'échecs pendant lesquels une action retient encore celles qui la suivent. */
        const val ESSAIS_BLOQUANTS = 3
        const val RECUL_MAX_MS = 5 * 60_000L

        /** 5 s, 10 s, 20 s… plafonné à 5 min. */
        fun recul(tentatives: Int): Long =
            (RECUL_INITIAL_MS shl (tentatives - 1).coerceIn(0, 10)).coerceAtMost(RECUL_MAX_MS)
    }
}
