package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.AvancementLivraison
import fr.assistacrise.mobile.domaine.AvancementTransfert
import fr.assistacrise.mobile.domaine.EspeceElevage
import fr.assistacrise.mobile.domaine.EtiquetteTerrain
import fr.assistacrise.mobile.domaine.MessageAnimaux
import fr.assistacrise.mobile.domaine.TypeMessageTerrain
import fr.assistacrise.mobile.domaine.TypeSignalementAnimaux
import fr.assistacrise.mobile.domaine.LivraisonAffichee
import fr.assistacrise.mobile.domaine.LivraisonAnimaux
import fr.assistacrise.mobile.domaine.NouveauLotAnimaux
import fr.assistacrise.mobile.domaine.ReferenceAnimaux
import fr.assistacrise.mobile.domaine.SignalementAnimaux
import fr.assistacrise.mobile.domaine.StatutLivraison
import fr.assistacrise.mobile.domaine.StatutTransfert
import fr.assistacrise.mobile.domaine.TransfertAffiche
import fr.assistacrise.mobile.domaine.TransfertAnimaux
import fr.assistacrise.mobile.domaine.superposerAvancements
import fr.assistacrise.mobile.domaine.superposerLivraisons
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlin.io.encoding.Base64
import kotlin.io.encoding.ExperimentalEncodingApi
import kotlin.random.Random

/**
 * Les animaux d'élevage côté intervenant (12/12/2026), comme les dégâts à pied :
 *
 * - **Signalements** (troupeau, divagants, morts, blessés) : par la file d'attente, la photo
 *   chiffrée à part dans le magasin. Rien n'est perdu sans réseau.
 * - **Mes transferts** : gardés sur le téléphone pour être lus hors réseau (téléphone du
 *   détenteur, destination). Chaque étape (chargé, en route, arrivé) part par la file, dans
 *   l'ordre ; l'écran la montre aussitôt, marquée « non confirmée ».
 * - **Mes livraisons** (12/12/2026 soir) : les rotations de noria (eau, gazole, fourrage,
 *   groupe) vers les élevages maintenus sur place ; en route puis livrée, par la file aussi.
 * - Un serveur pas encore à jour (404) garde la file pour plus tard.
 */
@OptIn(ExperimentalEncodingApi::class)
class DepotAnimaux(
    private val api: ClientApi,
    private val magasin: Magasin,
    private val file: FileAttente,
    /** Mon identifiant de compte : ses six premiers caractères signent l'étiquette radio. */
    private val auteur: () -> String? = { null },
    private val nouvelleCle: () -> String,
) {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true; encodeDefaults = true }

    private val _reference = MutableStateFlow(ReferenceAnimaux.PAR_DEFAUT)
    val reference: StateFlow<ReferenceAnimaux> = _reference
    private val _transferts = MutableStateFlow<List<TransfertAnimaux>>(emptyList())
    val transferts: StateFlow<List<TransfertAnimaux>> = _transferts
    private val _livraisons = MutableStateFlow<List<LivraisonAnimaux>>(emptyList())
    val livraisons: StateFlow<List<LivraisonAnimaux>> = _livraisons

    suspend fun restaurer() {
        magasin.lire(FICHIER_REFERENCE)?.let { t ->
            runCatching { json.decodeFromString(ReferenceAnimaux.serializer(), t) }.getOrNull()?.let { _reference.value = it }
        }
        magasin.lire(FICHIER_TRANSFERTS)?.let { t ->
            _transferts.value = runCatching { json.decodeFromString(FORME_TRANSFERTS, t) }.getOrDefault(emptyList())
        }
        magasin.lire(FICHIER_LIVRAISONS)?.let { t ->
            _livraisons.value = runCatching { json.decodeFromString(FORME_LIVRAISONS, t) }.getOrDefault(emptyList())
        }
    }

    /** Les listes de choix du serveur ; sans réponse, celles déjà gardées (ou celles de cette version). */
    suspend fun chargerReference(): Reponse<ReferenceAnimaux> = api.referenceAnimaux().also { r ->
        if (r is Reponse.Ok && r.valeur.especes.isNotEmpty()) {
            _reference.value = r.valeur
            magasin.ecrire(FICHIER_REFERENCE, json.encodeToString(ReferenceAnimaux.serializer(), r.valeur))
        }
    }

    /** Relit les voyages en cours. Hors réseau, la copie précédente reste. */
    suspend fun rafraichirTransferts(): Reponse<List<TransfertAnimaux>> = api.transfertsAnimauxEnCours().also { r ->
        if (r is Reponse.Ok) garderTransferts(r.valeur)
    }

    /** Les transferts à l'écran, avec les étapes encore en file par-dessus. */
    fun transfertsAffiches(): List<TransfertAffiche> =
        superposerAvancements(_transferts.value, file.actions.value) { lireAvancement(it) }

    // --- Signalements ------------------------------------------------------------------

    /**
     * Met un signalement en file ; la photo (déjà préparée) attend chiffrée, la file ne porte que
     * sa clé. Un seul flux (12/12/2026) : le code unique tiré ici part par les données, et par la
     * radio de l'équipe si les données manquent ; le serveur dédoublonne par ce code.
     *
     * @return le signalement tel qu'il est en file (code compris).
     */
    suspend fun signaler(signalement: SignalementAnimaux, photo: ByteArray?, libelle: String): SignalementAnimaux {
        val cle = photo?.let { octets -> "photo-${nouvelleCle()}".also { magasin.ecrire(it, Base64.encode(octets)) } }
        val ident = signalement.identifiant.ifBlank { Random.nextInt(0, 0xffffff).toString(16).padStart(6, '0') }
        val enFile = signalement.copy(clePhoto = cle, identifiant = ident)
        file.ajouter(ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX, signalement.id,
                     json.encodeToString(SignalementAnimaux.serializer(), enFile), libelle)
        return enFile
    }

    /** L'équipe dont le canal radio porte ce signalement, s'il en a une. */
    fun equipeDe(action: ActionEnAttente): String? = lireSignalement(action.charge)?.equipe

    /**
     * L'étiquette radio d'un signalement en file : « ⚑ANI ------.auteur.ident Animaux d'élevage
     * signalés : DV·EQ 3 48.19000,-3.98000 note ». Même code que par les données ; pas de photo.
     */
    fun etiquetteRadio(action: ActionEnAttente): String? {
        val s = lireSignalement(action.charge) ?: return null
        val type = TypeSignalementAnimaux.entries.firstOrNull { it.name == s.type } ?: return null
        val espece = EspeceElevage.entries.firstOrNull { it.name == s.espece } ?: return null
        if (s.identifiant.isBlank()) return null
        val texte = MessageAnimaux.ecrire(type, espece, s.nombre, s.latitude, s.longitude, s.commentaire)
        return EtiquetteTerrain.ecrire(TypeMessageTerrain.ANIMAUX, null, auteur() ?: return null, s.identifiant, texte)
    }

    fun signalementsEnFile(): List<SignalementAnimaux> = file.actions.value
        .filter { it.genre == ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX }
        .mapNotNull { lireSignalement(it.charge) }

    /** Appelé par la synchronisation. */
    suspend fun envoyerSignalement(action: ActionEnAttente): Reponse<Unit> {
        val s = lireSignalement(action.charge) ?: return Reponse.Refus(400, "Signalement illisible.")
        val octets = s.clePhoto?.let { cle -> magasin.lire(cle)?.let { runCatching { Base64.decode(it) }.getOrNull() } }
        if (s.clePhoto != null && octets == null) return Reponse.Refus(400, "La photo jointe n'est plus sur ce téléphone.")
        return when (val r = api.envoyerSignalementAnimaux(s.champs(), octets)) {
            is Reponse.Ok -> { oublierLesOctets(action); r }
            is Reponse.Refus -> if (r.code == 404) Reponse.Injoignable("Serveur pas encore à jour.") else r
            is Reponse.Injoignable -> r
        }
    }

    suspend fun oublierLesOctets(action: ActionEnAttente) {
        if (action.genre == ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX) lireSignalement(action.charge)?.clePhoto?.let { magasin.effacer(it) }
    }

    // --- Transferts --------------------------------------------------------------------

    /** Une étape du voyage : en file, puis au serveur. `tetes` et `personne` au chargement et à l'arrivée. */
    suspend fun avancer(transfert: String, statut: StatutTransfert, tetes: Int?, personne: String, libelle: String) {
        val a = AvancementTransfert(statut.name, tetes, personne.trim())
        file.ajouter(ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT, transfert, json.encodeToString(AvancementTransfert.serializer(), a), libelle)
    }

    /**
     * Appelé par la synchronisation. Le serveur refuse une étape déjà franchie (« étape
     * impossible ») : si le transfert y est déjà, ou plus loin, c'est que l'envoi précédent est
     * arrivé sans que l'accusé revienne — l'étape est faite, elle sort de la file.
     */
    suspend fun envoyerAvancement(action: ActionEnAttente): Reponse<Unit> {
        val a = lireAvancement(action.charge) ?: return Reponse.Refus(400, "Étape illisible.")
        return when (val r = api.avancerTransfert(action.cible, json.encodeToString(AvancementTransfert.serializer(), a))) {
            is Reponse.Ok -> { remplacerTransfert(r.valeur); Reponse.Ok(Unit) }
            is Reponse.Refus -> when {
                r.code == 404 && _transferts.value.none { it.id == action.cible } -> Reponse.Injoignable("Serveur pas encore à jour.")
                r.code == 400 && dejaFranchie(action.cible, a) -> Reponse.Ok(Unit)
                else -> r
            }
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun dejaFranchie(transfert: String, a: AvancementTransfert): Boolean {
        val voulu = StatutTransfert.de(a.statut) ?: return false
        if (voulu == StatutTransfert.ANNULE) return false
        rafraichirTransferts()
        // Plus dans la liste des voyages en cours : il est arrivé (ou annulé) entre-temps.
        val actuel = _transferts.value.firstOrNull { it.id == transfert }?.statutConnu ?: return voulu == StatutTransfert.ARRIVE
        val ordre = listOf(StatutTransfert.PREVU, StatutTransfert.CHARGE, StatutTransfert.EN_ROUTE, StatutTransfert.ARRIVE)
        return actuel in ordre && ordre.indexOf(actuel) >= ordre.indexOf(voulu)
    }

    // --- Livraisons (norias) -------------------------------------------------------------

    /** Relit les rotations en cours. Hors réseau, ou serveur pas encore à jour, la copie précédente reste. */
    suspend fun rafraichirLivraisons(): Reponse<List<LivraisonAnimaux>> = api.livraisonsAnimauxEnCours().also { r ->
        if (r is Reponse.Ok) garderLivraisons(r.valeur)
    }

    fun livraisonsAffichees(): List<LivraisonAffichee> =
        superposerLivraisons(_livraisons.value, file.actions.value) { lireAvancementLivraison(it) }

    /** Une étape de la rotation : en route, ou livrée (quantité livrée, « reçu par »). */
    suspend fun avancerLivraison(livraison: String, statut: StatutLivraison, quantite: Double?, personne: String, libelle: String) {
        val a = AvancementLivraison(statut.name, quantite, personne.trim())
        file.ajouter(ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON, livraison, json.encodeToString(AvancementLivraison.serializer(), a), libelle)
    }

    /** Appelé par la synchronisation ; même tolérance que pour les transferts (étape déjà reçue). */
    suspend fun envoyerAvancementLivraison(action: ActionEnAttente): Reponse<Unit> {
        val a = lireAvancementLivraison(action.charge) ?: return Reponse.Refus(400, "Étape illisible.")
        return when (val r = api.avancerLivraison(action.cible, json.encodeToString(AvancementLivraison.serializer(), a))) {
            is Reponse.Ok -> { remplacerLivraison(r.valeur); Reponse.Ok(Unit) }
            is Reponse.Refus -> when {
                r.code == 404 && _livraisons.value.none { it.id == action.cible } -> Reponse.Injoignable("Serveur pas encore à jour.")
                r.code == 400 && livraisonDejaFaite(action.cible, a) -> Reponse.Ok(Unit)
                else -> r
            }
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun livraisonDejaFaite(livraison: String, a: AvancementLivraison): Boolean {
        val voulu = StatutLivraison.de(a.statut) ?: return false
        if (voulu == StatutLivraison.ANNULEE) return false
        rafraichirLivraisons()
        // Plus dans la liste des rotations en cours : elle a été livrée (ou annulée) entre-temps.
        val actuel = _livraisons.value.firstOrNull { it.id == livraison }?.statutConnu ?: return voulu == StatutLivraison.LIVREE
        val ordre = listOf(StatutLivraison.PREVUE, StatutLivraison.EN_ROUTE, StatutLivraison.LIVREE)
        return actuel in ordre && ordre.indexOf(actuel) >= ordre.indexOf(voulu)
    }

    fun lireAvancementLivraison(charge: String): AvancementLivraison? =
        runCatching { json.decodeFromString(AvancementLivraison.serializer(), charge) }.getOrNull()

    private suspend fun remplacerLivraison(l: LivraisonAnimaux) {
        val liste = _livraisons.value
        garderLivraisons(if (liste.any { it.id == l.id }) liste.map { if (it.id == l.id) l else it } else liste + l)
    }

    private suspend fun garderLivraisons(liste: List<LivraisonAnimaux>) {
        magasin.ecrire(FICHIER_LIVRAISONS, json.encodeToString(FORME_LIVRAISONS, liste))
        _livraisons.value = liste
    }

    // --- Registre ----------------------------------------------------------------------

    /** Un troupeau trouvé sur le terrain, déclaré directement (en ligne seulement). */
    suspend fun declarerLot(lot: NouveauLotAnimaux): Reponse<Unit> = api.declarerLotAnimaux(lot.copy(declarePar = "TERRAIN"))

    /** Déconnexion, changement de zone : les photos encore en file s'effacent avec le reste. */
    suspend fun toutEffacer(actionsRestantes: List<ActionEnAttente> = emptyList()) {
        actionsRestantes.forEach { oublierLesOctets(it) }
        _transferts.value = emptyList()
        _livraisons.value = emptyList()
        _reference.value = ReferenceAnimaux.PAR_DEFAUT
        magasin.effacer(FICHIER_TRANSFERTS); magasin.effacer(FICHIER_LIVRAISONS); magasin.effacer(FICHIER_REFERENCE)
    }

    fun lireAvancement(charge: String): AvancementTransfert? =
        runCatching { json.decodeFromString(AvancementTransfert.serializer(), charge) }.getOrNull()

    private fun lireSignalement(charge: String): SignalementAnimaux? =
        runCatching { json.decodeFromString(SignalementAnimaux.serializer(), charge) }.getOrNull()

    private suspend fun remplacerTransfert(t: TransfertAnimaux) {
        val liste = _transferts.value
        garderTransferts(if (liste.any { it.id == t.id }) liste.map { if (it.id == t.id) t else it } else liste + t)
    }

    private suspend fun garderTransferts(liste: List<TransfertAnimaux>) {
        magasin.ecrire(FICHIER_TRANSFERTS, json.encodeToString(FORME_TRANSFERTS, liste))
        _transferts.value = liste
    }

    companion object {
        private const val FICHIER_REFERENCE = "animaux-reference"
        private const val FICHIER_TRANSFERTS = "animaux-transferts"
        private val FORME_TRANSFERTS = ListSerializer(TransfertAnimaux.serializer())
        private const val FICHIER_LIVRAISONS = "animaux-livraisons"
        private val FORME_LIVRAISONS = ListSerializer(LivraisonAnimaux.serializer())
    }
}
