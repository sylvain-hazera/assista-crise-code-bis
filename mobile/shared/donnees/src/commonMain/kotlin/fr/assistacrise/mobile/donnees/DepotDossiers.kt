package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.ActionEnAttente
import fr.assistacrise.mobile.domaine.Commentaire
import fr.assistacrise.mobile.domaine.Dossier
import fr.assistacrise.mobile.domaine.Photo
import fr.assistacrise.mobile.domaine.PhotoEnAttente
import fr.assistacrise.mobile.domaine.SaisieBesoin
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import kotlin.io.encoding.Base64
import kotlin.io.encoding.ExperimentalEncodingApi

/**
 * Ce que l'intervenant ajoute à un dossier depuis le terrain : des commentaires et des photos.
 *
 * Tout passe par la file d'attente — une cave inondée n'a pas de réseau, et la photo prise là
 * doit partir toute seule en remontant. Les octets d'une photo attendent dans le magasin
 * chiffré, jamais dans la galerie ni dans un fichier lisible.
 *
 * **La trace d'une photo** tient en trois choses, fixées au moment de la prise et non de
 * l'envoi : son empreinte (SHA-256 des octets exacts qui partiront), l'heure, et la position —
 * inscrite DANS la photo, là où le serveur la lit. Au retour, l'empreinte que le serveur a
 * calculée de son côté est comparée à celle du téléphone (`Synchronisation`).
 */
@OptIn(ExperimentalEncodingApi::class)
class DepotDossiers(
    private val api: ClientApi,
    private val magasin: Magasin,
    private val file: FileAttente,
    private val nouvelleCle: () -> String,
) {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true; encodeDefaults = true }

    private val _commentaires = MutableStateFlow<Map<String, List<Commentaire>>>(emptyMap())
    val commentaires: StateFlow<Map<String, List<Commentaire>>> = _commentaires
    private val _photos = MutableStateFlow<Map<String, List<Photo>>>(emptyMap())
    val photos: StateFlow<Map<String, List<Photo>>> = _photos

    /**
     * Les consignes d'accès des dossiers à faire (01/01/2027) : digicode, alarme, voisin qui a la
     * clé. Lues d'avance, chiffrées sur le téléphone — devant la porte, il n'y a pas toujours de
     * réseau — et effacées dès que le dossier est clos ou confié à d'autres.
     */
    private val _consignes = MutableStateFlow<Map<String, String>>(emptyMap())
    val consignes: StateFlow<Map<String, String>> = _consignes

    suspend fun restaurerConsignes() { _consignes.value = lire(FICHIER_CONSIGNES, FORME_CONSIGNES) ?: emptyMap() }

    /** À chaque lecture de la liste : prend celles qui manquent, oublie celles qui n'ont plus lieu d'être. */
    suspend fun preparerConsignes(dossiers: List<Dossier>) {
        val attendues = dossiers.filter { it.consignesAcces && !it.clos }.map { it.id }.toSet()
        ecrireConsignes(_consignes.value.filterKeys { it in attendues })
        attendues.filter { it !in _consignes.value }.forEach { rafraichirConsignes(it) }
    }

    /** Relit celles d'un dossier : l'habitant a pu les changer. Un refus les efface. */
    suspend fun rafraichirConsignes(idDossier: String) {
        when (val r = api.consignesAcces(idDossier)) {
            is Reponse.Ok -> ecrireConsignes(if (r.valeur.isBlank()) _consignes.value - idDossier else _consignes.value + (idDossier to r.valeur))
            is Reponse.Refus -> ecrireConsignes(_consignes.value - idDossier)
            is Reponse.Injoignable -> Unit
        }
    }

    private suspend fun ecrireConsignes(valeur: Map<String, String>) {
        if (valeur == _consignes.value) return
        _consignes.value = valeur
        if (valeur.isEmpty()) magasin.effacer(FICHIER_CONSIGNES) else garder(FICHIER_CONSIGNES, FORME_CONSIGNES, valeur)
    }

    private companion object {
        const val FICHIER_CONSIGNES = "consignes-acces"
        val FORME_CONSIGNES = MapSerializer(String.serializer(), String.serializer())
    }

    /** Relit du disque ce qu'on sait d'un dossier : il doit se lire sans réseau. */
    suspend fun restaurer(idDossier: String) {
        lire("commentaires-$idDossier", ListSerializer(Commentaire.serializer()))?.let { _commentaires.value += (idDossier to it) }
        lire("photos-$idDossier", ListSerializer(Photo.serializer()))?.let { _photos.value += (idDossier to it) }
    }

    suspend fun rafraichir(idDossier: String): Reponse<Unit> {
        (api.photos(idDossier) as? Reponse.Ok)?.let {
            garder("photos-$idDossier", ListSerializer(Photo.serializer()), it.valeur)
            _photos.value += (idDossier to it.valeur)
        }
        return when (val r = api.commentaires(idDossier)) {
            is Reponse.Ok -> {
                garder("commentaires-$idDossier", ListSerializer(Commentaire.serializer()), r.valeur)
                _commentaires.value += (idDossier to r.valeur)
                Reponse.Ok(Unit)
            }
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    suspend fun commenter(dossier: Dossier, texte: String) {
        file.ajouter(ActionEnAttente.GENRE_COMMENTAIRE, dossier.id, texte.trim(), "Commentaire sur « ${dossier.titre} »")
    }

    /** Par la file, comme un commentaire : l'équipe est souvent là où il n'y a pas de réseau. */
    suspend fun declarerBesoin(dossier: Dossier, saisie: SaisieBesoin) {
        file.ajouter(ActionEnAttente.GENRE_BESOIN, dossier.id, json.encodeToString(SaisieBesoin.serializer(), saisie),
            "${dossier.numero} : il manque ${saisie.enClair}")
    }

    suspend fun terminer(dossier: Dossier) {
        file.ajouter(ActionEnAttente.GENRE_DOSSIER_TERMINE, dossier.id, "", "Dossier ${dossier.numero} terminé")
    }

    /**
     * Met une photo en attente d'envoi. `octets` sont les octets DÉFINITIFS — position déjà
     * inscrite — et `empreinte` leur SHA-256 : rien ne les modifie plus d'ici au serveur.
     */
    suspend fun ajouterPhoto(dossier: Dossier, octets: ByteArray, photo: PhotoEnAttente) {
        val cle = "photo-${nouvelleCle()}"
        magasin.ecrire(cle, Base64.encode(octets))            // sur disque, chiffrée, avant la file
        file.ajouter(
            ActionEnAttente.GENRE_PHOTO, dossier.id,
            json.encodeToString(PhotoEnAttente.serializer(), photo.copy(cle = cle)),
            "Photo pour « ${dossier.titre} »",
        )
    }

    /** Garde chiffrés les octets d'une photo jointe à un dépôt, et rend la clé pour les retrouver. */
    suspend fun garderOctets(octets: ByteArray): String =
        "photo-${nouvelleCle()}".also { magasin.ecrire(it, Base64.encode(octets)) }

    suspend fun lireOctets(cle: String): ByteArray? = magasin.lire(cle)?.let { runCatching { Base64.decode(it) }.getOrNull() }

    /** La clé de la photo jointe à ce dépôt en file, s'il en a une. */
    fun clePhotoDuDepot(action: ActionEnAttente): String? =
        if (action.genre != ActionEnAttente.GENRE_DEPOT) null
        else runCatching { (json.parseToJsonElement(action.charge) as kotlinx.serialization.json.JsonObject)[DepotCitoyen.CLE_PHOTO] }
            .getOrNull()?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }

    fun lirePhotoEnAttente(action: ActionEnAttente): PhotoEnAttente? =
        runCatching { json.decodeFromString(PhotoEnAttente.serializer(), action.charge) }.getOrNull()

    suspend fun octetsEnAttente(photo: PhotoEnAttente): ByteArray? =
        magasin.lire(photo.cle)?.let { runCatching { Base64.decode(it) }.getOrNull() }

    /** L'action a quitté la file (envoyée, ou écartée par la personne) : les octets n'ont plus à attendre. */
    suspend fun oublierLesOctets(action: ActionEnAttente) {
        if (action.genre == ActionEnAttente.GENRE_PHOTO) lirePhotoEnAttente(action)?.let { magasin.effacer(it.cle) }
        clePhotoDuDepot(action)?.let { magasin.effacer(it) }
    }

    suspend fun toutEffacer(actionsRestantes: List<ActionEnAttente>) {
        actionsRestantes.forEach { oublierLesOctets(it) }
        (_commentaires.value.keys + _photos.value.keys).forEach { magasin.effacer("commentaires-$it"); magasin.effacer("photos-$it") }
        magasin.effacer(FICHIER_CONSIGNES)
        _commentaires.value = emptyMap(); _photos.value = emptyMap(); _consignes.value = emptyMap()
    }

    private suspend fun <T> lire(nom: String, forme: KSerializer<T>): T? =
        magasin.lire(nom)?.let { runCatching { json.decodeFromString(forme, it) }.getOrNull() }

    /** Oublie commentaires et photos en cache des dossiers qui ne sont plus à faire (23/11/2026). */
    suspend fun garderSeulement(dossiers: Set<String>) {
        (_commentaires.value.keys + _photos.value.keys).filter { it !in dossiers }.forEach {
            magasin.effacer("commentaires-$it"); magasin.effacer("photos-$it")
        }
        _commentaires.value = _commentaires.value.filterKeys { it in dossiers }
        _photos.value = _photos.value.filterKeys { it in dossiers }
    }

    private suspend fun <T> garder(nom: String, forme: KSerializer<T>, valeur: T) = magasin.ecrire(nom, json.encodeToString(forme, valeur))
}
