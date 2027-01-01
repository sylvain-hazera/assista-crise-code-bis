package fr.assistacrise.mobile.donnees

import fr.assistacrise.mobile.domaine.AbonnementAlerte
import fr.assistacrise.mobile.domaine.PreferencesAlertes
import fr.assistacrise.mobile.domaine.Collectivite
import fr.assistacrise.mobile.domaine.Champs
import fr.assistacrise.mobile.domaine.Commentaire
import fr.assistacrise.mobile.domaine.Compte
import fr.assistacrise.mobile.domaine.Photo
import fr.assistacrise.mobile.domaine.Profil
import fr.assistacrise.mobile.domaine.TitreDuCatalogue
import fr.assistacrise.mobile.domaine.Competence
import fr.assistacrise.mobile.domaine.Creneau
import fr.assistacrise.mobile.domaine.Defi
import fr.assistacrise.mobile.domaine.resoudreDefi
import fr.assistacrise.mobile.domaine.Dossier
import fr.assistacrise.mobile.domaine.Etape
import fr.assistacrise.mobile.domaine.Fiche
import fr.assistacrise.mobile.domaine.Grille
import fr.assistacrise.mobile.domaine.Notification
import fr.assistacrise.mobile.domaine.Titre
import fr.assistacrise.mobile.domaine.Equipe
import fr.assistacrise.mobile.domaine.MessageEquipe
import fr.assistacrise.mobile.domaine.PositionMembre
import fr.assistacrise.mobile.domaine.Inscription
import fr.assistacrise.mobile.domaine.Mission
import fr.assistacrise.mobile.domaine.Mobilisation
import fr.assistacrise.mobile.domaine.Verdict
import fr.assistacrise.mobile.domaine.StatutMission
import fr.assistacrise.mobile.domaine.AdresseEmbarquee
import fr.assistacrise.mobile.domaine.PointTournee
import fr.assistacrise.mobile.domaine.SecteurEmbarque
import fr.assistacrise.mobile.domaine.TypeBien
import io.ktor.client.HttpClient
import io.ktor.client.plugins.HttpTimeoutConfig
import io.ktor.client.plugins.timeout
import io.ktor.client.request.HttpRequestBuilder
import io.ktor.client.request.forms.MultiPartFormDataContent
import io.ktor.client.request.forms.formData
import io.ktor.client.statement.readRawBytes
import io.ktor.http.Headers
import io.ktor.http.encodeURLParameter
import io.ktor.http.content.PartData
import io.ktor.client.request.header
import io.ktor.client.request.request
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentType
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.contentType
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.add
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlin.time.Duration.Companion.minutes
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/**
 * Ce qu'un appel peut donner. Trois issues, et la distinction entre les deux dernières est
 * ce sur quoi repose la file d'attente : un `Refus` est une réponse (inutile de réessayer),
 * `Injoignable` est une absence de réponse (on réessaiera).
 */
sealed class Reponse<out T> {
    data class Ok<T>(val valeur: T) : Reponse<T>()

    /** Le serveur a répondu non. `champs` : erreurs par nom de champ de l'API. */
    data class Refus(val code: Int, val message: String, val champs: Map<String, String> = emptyMap()) : Reponse<Nothing>()

    /** Pas de réponse exploitable : pas de réseau, délai dépassé, serveur en panne. */
    data class Injoignable(val message: String) : Reponse<Nothing>()
}

/**
 * Le seul endroit qui parle au serveur. `http` est fourni par la plateforme (OkHttp sur
 * Android, un faux dans les tests) ; `urlApi` se termine par `/api`.
 */
class ClientApi(
    private val http: HttpClient,
    /** Relue à chaque appel : le serveur peut passer du central au satellite (23/11/2026). */
    private val racine: () -> String,
    private val session: Session,
) {
    constructor(http: HttpClient, urlApi: String, session: Session) : this(http, { urlApi }, session)

    internal val urlApi: String get() = racine()
    internal val clientHttp: HttpClient get() = http
    internal val sessionCourante: Session get() = session
    internal suspend fun rafraichirPourSonnette(jetonPerime: String): Reponse<String> = rafraichir(jetonPerime)

    /** Prévenu à chaque appel : vrai si le serveur a répondu (même une erreur), faux s'il est injoignable. */
    var surJoignabilite: ((Boolean) -> Unit)? = null

    /** Appelé quand le serveur a accepté une connexion, AVANT que la session s'ouvre : si le
     * téléphone change de main, ce qui reste du compte précédent est effacé avant tout envoi. */
    var avantOuverture: (suspend (Compte) -> Unit)? = null
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }
    private val verrouRafraichissement = Mutex()

    // --- Relève groupée (30/11/2026) -------------------------------------------------------
    // Le pare-feu du serveur coûte environ 1 ms de processeur par requête, quelle qu'elle soit :
    // la relève de chaque minute (une vingtaine de lectures) part donc en un seul envoi
    // (POST releve-groupee/). On ne recopie pas ici la façon dont chaque dépôt forme ses
    // chemins : on retient ceux que la relève précédente a lus et on les demande d'un coup au
    // début de la suivante. Une lecture préchargée est servie une seule fois ; ce qui ne l'a pas
    // été (nouvelle crise, nouvelle équipe, serveur plus ancien) part comme avant.
    private val verrouLot = Mutex()
    private val prechargees = mutableMapOf<String, JsonElement>()
    private var retenus: LinkedHashSet<String>? = null
    private var precedents: Pair<String, List<String>>? = null
    private var lotIndisponible: Pair<String, TimeMark>? = null

    /** Début d'une relève : les lectures qui suivent sont retenues pour la prochaine. */
    suspend fun commencerReleve() = verrouLot.withLock { retenus = LinkedHashSet(); prechargees.clear() }

    /**
     * Demande d'un coup ce que la relève précédente a lu sur ce même serveur. Renvoie le nombre
     * de lectures préchargées ; 0 si rien n'est à précharger ou si le serveur ne connaît pas la
     * relève groupée (il est alors laissé tranquille une demi-heure).
     */
    suspend fun prechargerReleve(): Int {
        val racineActuelle = urlApi
        val chemins = verrouLot.withLock {
            val (racinePrecedente, liste) = precedents ?: return 0
            if (racinePrecedente != racineActuelle || liste.isEmpty()) return 0
            lotIndisponible?.let { (racine, depuis) ->
                if (racine == racineActuelle && depuis.elapsedNow() < REESSAI_LOT) return 0
            }
            liste
        }
        var servies = 0
        for (tranche in chemins.chunked(MAX_CHEMINS_LOT)) {
            val corps = buildJsonObject { put("chemins", buildJsonArray { tranche.forEach { add(it) } }) }
            when (val r = authentifie(HttpMethod.Post, "releve-groupee/", corps)) {
                is Reponse.Ok -> {
                    val entrees = ((r.valeur as? JsonObject)?.get("reponses") as? JsonArray) ?: return servies
                    verrouLot.withLock {
                        for (entree in entrees) {
                            val o = entree as? JsonObject ?: continue
                            val chemin = (o["chemin"] as? JsonPrimitive)?.content ?: continue
                            val statut = (o["statut"] as? JsonPrimitive)?.content?.toIntOrNull() ?: continue
                            // Seules les réussites sont gardées : un refus ou une erreur repart en
                            // lecture directe, avec tout son traitement habituel (jeton, message).
                            if (statut in 200..299) {
                                prechargees["$racineActuelle/$chemin"] = o["corps"]?.takeUnless { it is kotlinx.serialization.json.JsonNull }
                                    ?: JsonObject(emptyMap())
                                servies++
                            }
                        }
                    }
                }
                is Reponse.Refus -> {
                    if (r.code == 404 || r.code == 405) verrouLot.withLock { lotIndisponible = racineActuelle to TimeSource.Monotonic.markNow() }
                    return servies
                }
                is Reponse.Injoignable -> return servies
            }
        }
        return servies
    }

    /** Fin de la relève : ce qu'elle a lu sera préchargé la prochaine fois ; le reste est jeté. */
    suspend fun finirReleve() = verrouLot.withLock {
        retenus?.let { precedents = urlApi to it.toList() }
        retenus = null
        prechargees.clear()
    }

    // --- Sans compte ---------------------------------------------------------------------

    /**
     * Première étape de la connexion : ce que demander après l'adresse. `true` = le compte
     * est protégé par un code de sécurité, à donner AVANT le mot de passe (tant qu'il ne l'a
     * pas été, le serveur ne regarde pas le mot de passe).
     *
     * Un serveur qui ne connaît pas cette étape (satellite resté sur une version plus
     * ancienne) répond 404 : on demande alors le mot de passe, comme avant.
     */
    suspend fun debutConnexion(email: String): Reponse<Boolean> {
        // Si le compte reçoit ses codes par e-mail, le serveur en envoie un à cette étape.
        // Le téléphone s'annonce : connu du compte, il a son propre quota d'envois.
        val corps = buildJsonObject { put("email", email.trim()); put("appareil", session.appareil()) }
        return when (val r = appeler(HttpMethod.Post, "connexion/debut/", corps, jeton = null)) {
            is Reponse.Ok -> Reponse.Ok((r.valeur.jsonObject["etape"] as? JsonPrimitive)?.content == "code")
            is Reponse.Refus -> if (r.code == 404) Reponse.Ok(false) else r
            is Reponse.Injoignable -> r
        }
    }

    /**
     * « Recevoir un code par e-mail », pour tout compte protégé (application d'authentification
     * ou non). Le serveur répond la même phrase pour toute adresse : il ne dit ni si le compte
     * existe, ni s'il est protégé, ni si un message part.
     */
    suspend fun renvoyerCode(email: String): Reponse<String> {
        val corps = buildJsonObject { put("email", email.trim()); put("appareil", session.appareil()) }
        return when (val r = appeler(HttpMethod.Post, "connexion/envoyer-code/", corps, jeton = null)) {
            is Reponse.Ok -> Reponse.Ok((r.valeur.jsonObject["detail"] as? JsonPrimitive)?.content.orEmpty())
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    /** Deuxième étape des comptes protégés. Rend le jeton à joindre au mot de passe. */
    suspend fun verifierCode(email: String, code: String): Reponse<String> {
        val corps = buildJsonObject {
            put("email", email.trim()); put("code", code.trim()); put("appareil", session.appareil())
        }
        return when (val r = appeler(HttpMethod.Post, "connexion/code/", corps, jeton = null)) {
            is Reponse.Ok -> Reponse.Ok(r.valeur.jsonObject.texte("jeton_etape"))
            is Reponse.Refus -> if (r.code == 401) r.copy(message = "Code incorrect.") else r
            is Reponse.Injoignable -> r
        }
    }

    suspend fun connecter(email: String, motDePasse: String, jetonEtape: String = ""): Reponse<Compte> {
        val corps = buildJsonObject {
            put("email", email.trim()); put("password", motDePasse)
            put("jeton_etape", jetonEtape); put("appareil", session.appareil())
        }
        return when (val r = appeler(HttpMethod.Post, "token/", corps, jeton = null)) {
            is Reponse.Ok -> {
                val o = r.valeur.jsonObject
                val compte = json.decodeFromJsonElement(Compte.serializer(), o.getValue("user"))
                (o["appareil"] as? JsonPrimitive)?.content?.let { session.retenirAppareil(it) }
                avantOuverture?.invoke(compte)
                session.ouvrir(o.texte("access"), o.texte("refresh"), compte)
                session.retenirDernierCompte(compte.id)
                Reponse.Ok(compte)
            }
            is Reponse.Refus -> when {
                // SimpleJWT répond 401 en anglais, sans distinguer mauvais mot de passe et
                // compte inactif. On le dit en français, en couvrant les deux cas.
                r.code == 401 -> r.copy(
                    message = "Adresse ou mot de passe incorrect. Si votre compte attend une " +
                        "validation, il ne peut pas encore se connecter.",
                )
                // Compte à responsabilités dont le délai d'activation est passé : le code se
                // met en place sur le site, où l'on peut scanner un QR code avec ce téléphone.
                r.champs["code"] == SECOND_FACTEUR_A_ACTIVER -> r.copy(
                    message = "Votre compte doit être protégé par un code de sécurité. Activez-le " +
                        "sur le site (connectez-vous-y, il vous guidera), puis revenez ici.",
                )
                else -> r
            }
            is Reponse.Injoignable -> r
        }
    }

    /** Crée un compte de particulier. Le serveur envoie ensuite un e-mail de bienvenue. */
    suspend fun inscrire(i: Inscription): Reponse<Unit> {
        val corps = buildJsonObject {
            put("username", i.email.trim())
            put(Champs.EMAIL, i.email.trim())
            put(Champs.MOT_DE_PASSE, i.motDePasse)
            put("type", Compte.TYPE_UTILISATEUR_SIMPLE)
            put(Champs.PRENOM, i.prenom.trim())
            put(Champs.NOM, i.nom.trim())
            put(Champs.TELEPHONE, i.telephone.trim())
            put(Champs.CODE_POSTAL, i.codePostal.trim())
            // N'a d'effet que sur un domaine d'association qui tient une réserve : le
            // serveur le décide d'après l'hôte appelé, jamais d'après ce champ seul.
            put("souhaite_rejoindre_reserve", i.rejoindreLaReserve)
        }
        // Le serveur demande un calcul avant de créer un compte (contrôle anti-robot) : la
        // personne n'a rien à faire. S'il juge le calcul insuffisant (428), on en demande un
        // plus long et on renvoie le même formulaire.
        var reponse: Reponse<JsonElement> = Reponse.Injoignable("")
        for (essai in 0..2) {
            val defi = defiResolu()
            val envoi = if (defi == null) corps else JsonObject(corps + ("defi" to defi))
            reponse = appeler(HttpMethod.Post, "register/", envoi, jeton = null)
            if ((reponse as? Reponse.Refus)?.code != 428) break
        }
        return reponse.sansValeur()
    }

    /**
     * Demande un défi au serveur et le résout. `null` si le serveur n'en fournit pas (satellite
     * pas encore à jour) ou ne répond pas : l'envoi part alors sans, et c'est le serveur qui
     * décide.
     */
    private suspend fun defiResolu(): JsonObject? {
        val o = (appeler(HttpMethod.Get, "inscription/defi/", null, jeton = null) as? Reponse.Ok)?.valeur as? JsonObject
            ?: return null
        val defi = runCatching {
            Defi(
                sel = o.texte("sel"), empreinte = o.texte("empreinte"),
                maximum = o.texte("maximum").toInt(), emis = o.texte("emis").toLong(),
                expire = o.texte("expire").toLong(), signature = o.texte("signature"),
            )
        }.getOrNull() ?: return null
        // Hors du fil de l'affichage : au niveau le plus dur, le calcul dure plusieurs secondes.
        val nombre = withContext(Dispatchers.Default) { resoudreDefi(defi) } ?: return null
        return buildJsonObject {
            put("sel", defi.sel); put("empreinte", defi.empreinte); put("maximum", defi.maximum)
            put("emis", defi.emis); put("expire", defi.expire); put("signature", defi.signature)
            put("nombre", nombre)
        }
    }

    /** Le serveur répond de la même façon que l'adresse existe ou non : on n'en déduit rien. */
    suspend fun demanderNouveauMotDePasse(email: String): Reponse<Unit> =
        appeler(HttpMethod.Post, "reset-password/request/", buildJsonObject { put("email", email.trim()) }, jeton = null)
            .sansValeur()

    /**
     * Soumet au serveur le jeton lu sur un QR code. **Fonctionne sans compte** : on vérifie
     * alors l'authenticité, sans apprendre ni le nom ni le lieu. Connecté, le verdict est complet.
     */
    suspend fun verifierMobilisation(jeton: String): Reponse<Verdict> {
        val chemin = "verifier-mobilisation/$jeton/donnees/"
        val r = if (session.jetonAcces != null) authentifie(HttpMethod.Get, chemin) else appeler(HttpMethod.Get, chemin, null, jeton = null)
        return r.transformer { json.decodeFromJsonElement(Verdict.serializer(), it) }
    }

    suspend fun mesMobilisations(): Reponse<List<Mobilisation>> = liste("mes-mobilisations/", Mobilisation.serializer())

    // --- Avec compte ---------------------------------------------------------------------

    /** Le territoire de l'instance (19/12/2026, Nouvelle-Calédonie) : centre des cartes, région
     * radio. Public, sans jeton : lu avant la connexion. */
    /** Le territoire : celui de ma structure si je suis connecté (sur le central, une mairie
     * calédonienne a la Nouvelle-Calédonie), celui de l'instance sinon (19/12/2026). */
    suspend fun territoire(): Reponse<JsonObject> {
        if (session.jetonAcces != null) {
            val r = authentifie(HttpMethod.Get, "territoire/").transformer { it.jsonObject }
            if (r is Reponse.Ok) return r
        }
        return appeler(HttpMethod.Get, "territoire/", null, jeton = null).transformer { it.jsonObject }
    }

    /** L'inventaire des cartes hors ligne d'un territoire hors métropole (backend/core/cartes_territoire.py). */
    suspend fun cartesTerritoire(territoire: String): Reponse<JsonObject> =
        authentifie(HttpMethod.Get, "territoire/cartes/?territoire=$territoire").transformer { it.jsonObject }

    /** Un fichier des cartes du territoire (chemin donné par l'inventaire). */
    suspend fun fichierCartesTerritoire(chemin: String): Reponse<ByteArray> =
        octets(chemin, "Cette carte n'est plus disponible : relancez le téléchargement.", volumineux = true)

    suspend fun moi(): Reponse<Compte> = authentifie(HttpMethod.Get, "me/").transformer {
        json.decodeFromJsonElement(Compte.serializer(), it).also { compte -> session.mettreAJourLeCompte(compte) }
    }

    suspend fun missions(): Reponse<List<Mission>> = authentifie(HttpMethod.Get, "missions/").transformer {
        // Liste nue par défaut ; enveloppe {results: […]} si la pagination est un jour activée.
        val liste = if (it is JsonObject) it.getValue("results") else it
        json.decodeFromJsonElement(ListSerializer(Mission.serializer()), liste)
    }

    suspend fun changerStatutMission(id: String, statut: StatutMission): Reponse<Unit> =
        authentifie(HttpMethod.Patch, "missions/$id/", buildJsonObject { put("statut", statut.name) }).sansValeur()

    suspend fun mesEquipes(): Reponse<List<Equipe>> = authentifie(HttpMethod.Get, "teams/mes-equipes/").transformer {
        val liste = if (it is JsonObject) it.getValue("results") else it
        json.decodeFromJsonElement(ListSerializer(Equipe.serializer()), liste)
    }

    /** Quitter une équipe (23/11/2026) : l'équipe et ses missions restent, seul mon compte en sort. */
    suspend fun quitterEquipe(idEquipe: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "teams/$idEquipe/quitter/").sansValeur()

    /** Le fil unique de l'équipe : salon Matrix et canaux radio, déjà fusionnés par le serveur. */
    suspend fun messagerie(idEquipe: String): Reponse<List<MessageEquipe>> =
        authentifie(HttpMethod.Get, "teams/$idEquipe/messagerie-unifiee/").transformer(::lireMessages)

    /** Le serveur diffuse sur toutes les voies de l'équipe à la fois, et rend le fil à jour. */
    suspend fun ecrireAEquipe(idEquipe: String, texte: String, dejaEmisParRadio: String? = null,
                              identifiant: String? = null): Reponse<List<MessageEquipe>> =
        authentifie(HttpMethod.Post, "teams/$idEquipe/messagerie-unifiee/", buildJsonObject {
            put("texte", texte)
            // L'identifiant du geste, le même à chaque nouvel essai : un envoi dont la réponse
            // s'est perdue ne fait pas un second message.
            if (identifiant != null) put("identifiant", identifiant)
            // Le téléphone l'a déjà émis sur le canal radio de l'équipe pendant la coupure :
            // le serveur ne doit pas le rediffuser sur ce canal une seconde fois.
            // Il dit par quel protocole : l'autre réseau, lui, reste à servir par les ponts.
            if (dejaEmisParRadio != null) put("deja_emis_radio", dejaEmisParRadio)
        }).transformer(::lireMessages)

    /** Appels du poste de pilotage (01/12/2026) : relais radio (`relais-serie/`, files des
     * messages), main courante, copie de la situation. Le chemin peut porter ses paramètres
     * (`messages-meshcore/a-envoyer/?compagnon=…`). */
    suspend fun appelPilotage(methode: String, chemin: String, corps: JsonObject? = null): Reponse<JsonElement> =
        authentifie(HttpMethod.parse(methode), chemin, corps)

    /** Ce que la radio de ce téléphone a entendu (23/11/2026) : une entrée par appel, le serveur
     * la range (équipe, cellule ou pot commun) et ignore un renvoi (même identifiant). */
    suspend fun envoyerEntendu(entree: String, appareil: String): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(entree).jsonObject }.getOrNull()
            ?: return Reponse.Refus(400, "Message radio illisible.")
        return authentifie(HttpMethod.Post, "radio/entendus/", buildJsonObject {
            put("appareil", appareil)
            put("messages", kotlinx.serialization.json.JsonArray(listOf(objet)))
        }).sansValeur()
    }

    /**
     * Les messages entendus par la radio, par lot (22/12/2026). Le serveur rend les identifiants
     * qu'il a rangés (`acceptes`) ; `null` s'il ne le dit pas (tout le lot est alors tenu pour reçu).
     */
    suspend fun envoyerEntendus(entrees: List<JsonObject>, appareil: String): Reponse<Set<String>?> =
        authentifie(HttpMethod.Post, "radio/entendus/", buildJsonObject {
            put("appareil", appareil)
            put("messages", JsonArray(entrees))
        }).transformer { e ->
            ((e as? JsonObject)?.get("acceptes") as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }?.toSet()
        }

    // --- Preuve de détention d'un nœud radio (22/12/2026) -----------------------------------
    // Le compte prouve qu'il tient le nœud relié au téléphone : par une signature de la clé du
    // nœud (MeshCore, sans rien émettre), ou par un code que le serveur lui envoie en message
    // direct radio (« AC-PREUVE <code> ») et que l'application renvoie.

    /** Demande une preuve pour ce nœud : `pubkeyHex` (MeshCore) ou `nodeNum` (Meshtastic). Le
     * serveur déclare le nœud au nom du compte s'il ne l'est pas. */
    suspend fun demanderPreuveNoeud(protocole: String, pubkeyHex: String? = null, nodeNum: Long? = null): Reponse<PreuveDemandee> =
        authentifie(HttpMethod.Post, "preuve-noeud/demander/", buildJsonObject {
            put("protocole", protocole)
            if (pubkeyHex != null) put("pubkey_hex", pubkeyHex)
            if (nodeNum != null) put("node_num", nodeNum)
        }).transformer { json.decodeFromJsonElement(PreuveDemandee.serializer(), it) }

    /** Confirme par la signature du nonce (MeshCore) ou par le code reçu en message direct.
     * Rend la méthode retenue par le serveur (`SIGNATURE`, `CODE_RADIO`). */
    suspend fun confirmerPreuveNoeud(id: String, signatureHex: String? = null, code: String? = null): Reponse<String> =
        authentifie(HttpMethod.Post, "preuve-noeud/$id/confirmer/", buildJsonObject {
            if (signatureHex != null) put("signature_hex", signatureHex)
            if (code != null) put("code", code)
        }).transformer { e ->
            val o = e.jsonObject
            if ((o["prouve"] as? JsonPrimitive)?.booleanOrNull != true) error("preuve non confirmée")
            (o["methode"] as? JsonPrimitive)?.content.orEmpty()
        }

    /** Les preuves de mon compte, faites ou en attente. */
    suspend fun preuvesNoeud(): Reponse<List<PreuveConnue>> = liste("preuve-noeud/", PreuveConnue.serializer())

    /** Les canaux radio de mes équipes, avec leurs clés (25/11/2026) : pour la radio du téléphone.
     * Gardés en mémoire seulement, jamais écrits sur le téléphone. */
    suspend fun mesCanauxRadio(): Reponse<List<fr.assistacrise.mobile.domaine.CanauxRadioEquipe>> =
        authentifie(HttpMethod.Get, "teams/mes-canaux-radio/").transformer {
            json.decodeFromJsonElement(ListSerializer(fr.assistacrise.mobile.domaine.CanauxRadioEquipe.serializer()), it)
        }

    /** Les canaux des emplacements d'urgence 5-6-7 d'une équipe (crise, équipe, commune), avec
     * leurs clés (25/11/2026). Gardés en mémoire seulement. */
    suspend fun planUrgence(equipe: String): Reponse<fr.assistacrise.mobile.domaine.PlanUrgenceServeur> =
        authentifie(HttpMethod.Get, "teams/$equipe/plan-urgence/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.PlanUrgenceServeur.serializer(), it)
        }

    /** Les manifestations de mes associations (26/11/2026). */
    suspend fun manifestations(): Reponse<List<fr.assistacrise.mobile.domaine.ManifestationAsso>> =
        authentifie(HttpMethod.Get, "manifestations/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ListeManifestations.serializer(), it).manifestations
        }

    /** Le détail d'une manifestation, avec ses postes et mon statut sur chacun. */
    suspend fun manifestation(id: String): Reponse<fr.assistacrise.mobile.domaine.ManifestationAsso> =
        authentifie(HttpMethod.Get, "manifestations/$id/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ManifestationAsso.serializer(), it)
        }

    // --- Parc de véhicules : contrôle avant départ (16/12/2026) ----------------------------

    /** Les véhicules de mes associations. */
    suspend fun vehicules(): Reponse<List<fr.assistacrise.mobile.domaine.VehiculeParc>> =
        liste("vehicules/", fr.assistacrise.mobile.domaine.VehiculeParc.serializer())

    suspend fun vehicule(id: String): Reponse<fr.assistacrise.mobile.domaine.VehiculeParc> =
        authentifie(HttpMethod.Get, "vehicules/$id/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.VehiculeParc.serializer(), it)
        }

    /** La liste de vérification en vigueur, avec ce que le stock croit à bord. */
    suspend fun formulaireControle(id: String, section: String = ""): Reponse<fr.assistacrise.mobile.domaine.FormulaireControle> =
        authentifie(HttpMethod.Get, "vehicules/$id/formulaire-controle/" +
            (if (section.isNotBlank()) "?section=" + section.encodeURLParameter() else "")).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.FormulaireControle.serializer(), it)
        }

    /** Le contrôle signé : les réponses en JSON (`donnees`), une photo par point non conforme. */
    suspend fun envoyerControle(
        id: String, reponses: Map<String, fr.assistacrise.mobile.domaine.ReponsePoint>, signeNom: String,
        kilometrage: Int?, commentaire: String, section: String = "", moment: String = "COURANT",
    ): Reponse<fr.assistacrise.mobile.domaine.BilanControle> {
        val donnees = buildJsonObject {
            put("signe_nom", signeNom)
            put("section", section)
            put("moment", moment)
            if (kilometrage != null) put("kilometrage", kilometrage)
            put("commentaire", commentaire)
            put("reponses", kotlinx.serialization.json.buildJsonArray {
                reponses.forEach { (point, r) ->
                    add(buildJsonObject {
                        put("point", point); put("resultat", r.resultat); put("commentaire", r.commentaire)
                        if (r.quantite != null) put("quantite", r.quantite)
                        if (r.scelle.isNotBlank()) put("scelle", r.scelle.trim())
                        if (r.peremption.isNotBlank()) put("peremption", r.peremption.trim())
                    })
                }
            })
        }
        return authentifie(HttpMethod.Post, "vehicules/$id/controles/", formulaire = formData {
            append("donnees", donnees.toString())
            reponses.forEach { (point, r) ->
                r.photo?.let {
                    append("photo_$point", it, Headers.build {
                        append(HttpHeaders.ContentType, "image/jpeg")
                        append(HttpHeaders.ContentDisposition, "filename=\"controle.jpg\"")
                    })
                }
            }
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.BilanControle.serializer(), it) }
    }

    /** Les protocoles d'hygiène du véhicule et leur échéance. */
    suspend fun hygieneVehicule(id: String): Reponse<fr.assistacrise.mobile.domaine.Hygiene> =
        authentifie(HttpMethod.Get, "vehicules/$id/hygiene/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.Hygiene.serializer(), it)
        }

    /** « Désinfection faite », signée. */
    suspend fun hygieneFaite(id: String, protocole: String, signeNom: String, produits: String): Reponse<fr.assistacrise.mobile.domaine.Hygiene> =
        authentifie(HttpMethod.Post, "vehicules/$id/hygiene/$protocole/", buildJsonObject {
            put("signe_nom", signeNom); put("produits", produits)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.Hygiene.serializer(), it) }

    /** Les bouteilles de gaz médical à bord. */
    suspend fun bouteilles(id: String): Reponse<fr.assistacrise.mobile.domaine.Bouteilles> =
        authentifie(HttpMethod.Get, "vehicules/$id/bouteilles/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.Bouteilles.serializer(), it)
        }

    suspend fun releverPression(id: String, bouteille: String, bar: Int): Reponse<fr.assistacrise.mobile.domaine.Bouteilles> =
        authentifie(HttpMethod.Post, "vehicules/$id/bouteilles/$bouteille/pression/", buildJsonObject { put("bar", bar) }).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.Bouteilles.serializer(), it)
        }

    /** Une anomalie vue en dehors d'un contrôle ; bloquante, le véhicule ne part plus. */
    suspend fun signalerAnomalie(id: String, libelle: String, bloquante: Boolean, zone: String = "", photo: ByteArray? = null): Reponse<Unit> =
        authentifie(HttpMethod.Post, "vehicules/$id/anomalies/", formulaire = formData {
            append("libelle", libelle)
            append("gravite", if (bloquante) "BLOQUANTE" else "MINEURE")
            if (zone.isNotBlank()) append("zone", zone)
            if (photo != null) append("photo", photo, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"anomalie.jpg\"")
            })
        }).sansValeur()

    /** Ce qui manque à bord, et ce que le local du véhicule peut fournir. */
    suspend fun rearmement(id: String): Reponse<fr.assistacrise.mobile.domaine.Rearmement> =
        authentifie(HttpMethod.Get, "vehicules/$id/rearmement/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.Rearmement.serializer(), it)
        }

    /** Remet à bord ce qui manque, depuis le local du véhicule. */
    suspend fun rearmer(id: String): Reponse<fr.assistacrise.mobile.domaine.BilanRearmement> =
        authentifie(HttpMethod.Post, "vehicules/$id/rearmement/", buildJsonObject { }).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.BilanRearmement.serializer(), it)
        }

    /** Une ligne du carnet de bord : trajet (compteurs, motif) ou plein (litres, montant). */
    suspend fun noterAuCarnet(id: String, motif: String, kmDepart: Int?, kmArrivee: Int?, litres: String, montant: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "vehicules/$id/carnet/", buildJsonObject {
            put("motif", motif)
            if (kmDepart != null) put("km_depart", kmDepart)
            if (kmArrivee != null) put("km_arrivee", kmArrivee)
            if (litres.isNotBlank()) put("litres", litres)
            if (montant.isNotBlank()) put("montant", montant)
        }).sansValeur()

    // --- « Je pars », « je rentre » et relevé kilométrique (28/11/2026) ------------------

    /** Où j'en suis : départ en cours, où je peux partir, mes véhicules. */
    suspend fun etatEngagement(): Reponse<fr.assistacrise.mobile.domaine.EtatEngagement> =
        authentifie(HttpMethod.Get, "mon-engagement/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.EtatEngagement.serializer(), it)
        }

    /** « Je pars » pour une crise (`cible` = « c:<id> ») ou une manifestation (« m:<id> »). */
    suspend fun partir(cible: String, equipe: String?, departDe: String, vehicule: String?, compteurDepart: String):
        Reponse<fr.assistacrise.mobile.domaine.EtatEngagement> =
        authentifie(HttpMethod.Post, "mon-engagement/", buildJsonObject {
            put("geste", "partir")
            if (cible.startsWith("m:")) put("manifestation", cible.drop(2))
            else { put("crise", cible.drop(2)); equipe?.takeIf { it.isNotBlank() }?.let { put("equipe", it) } }
            put("depart_de", departDe)
            if (!vehicule.isNullOrBlank()) {
                put("vehicule_personnel", vehicule)
                if (compteurDepart.isNotBlank()) put("compteur_depart", compteurDepart.filter { it.isDigit() })
            }
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.EtatEngagement.serializer(), it) }

    /** « Je rentre », avec ce que la personne dit de son déplacement. Rend le nouvel état et
     * l'identifiant de la ligne close (pour y joindre un ticket). */
    suspend fun rentrer(retourA: String, retour: fr.assistacrise.mobile.domaine.Retour):
        Reponse<Pair<fr.assistacrise.mobile.domaine.EtatEngagement, String?>> =
        authentifie(HttpMethod.Post, "mon-engagement/", buildJsonObject {
            put("geste", "rentrer")
            put("retour_a", retourA)
            retour.champs().forEach { (cle, valeur) ->
                when (valeur) { is Boolean -> put(cle, valeur); else -> put(cle, valeur.toString()) }
            }
        }).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.EtatEngagement.serializer(), it) to
                (it.jsonObject["ligne_rentree"] as? JsonPrimitive)?.content
        }

    /** Un péage, un stationnement ou un autre justificatif (sans montant) sur une de mes lignes,
     * avec sa photo. */
    suspend fun ajouterFrais(ligne: String, nature: String, montant: String, photo: ByteArray?): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mon-releve/$ligne/frais/", formulaire = formData {
            append("nature", nature)
            if (montant.isNotBlank()) append("montant", montant)
            if (photo != null) append("fichier", photo, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"ticket.jpg\"")
            })
        }).sansValeur()

    /** Mon relevé d'heures et kilométrique sur une période (28/11/2026, `mon-releve/`). */
    suspend fun monReleve(du: String? = null, au: String? = null): Reponse<fr.assistacrise.mobile.domaine.MonReleve> =
        authentifie(HttpMethod.Get, "mon-releve/" + listOfNotNull(du?.let { "du=$it" }, au?.let { "au=$it" })
            .joinToString("&").let { if (it.isEmpty()) "" else "?$it" }).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.MonReleve.serializer(), it)
        }

    // Le circuit complet du relevé dans l'application (28/11/2026) : compléter, corriger,
    // retirer, véhicules, justificatifs, renonciation, et la relecture par l'encadrement.

    private fun versJson(champs: Map<String, Any?>): JsonObject = buildJsonObject {
        champs.forEach { (cle, valeur) ->
            when (valeur) {
                null -> put(cle, kotlinx.serialization.json.JsonNull)
                is Boolean -> put(cle, valeur)
                is Number -> put(cle, valeur)
                else -> put(cle, valeur.toString())
            }
        }
    }

    private fun lireLigne(e: JsonElement) = json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.LigneReleve.serializer(), e)

    /** Ajoute une sortie oubliée (départ ET retour). */
    suspend fun completerSortie(champs: Map<String, Any?>): Reponse<fr.assistacrise.mobile.domaine.LigneReleve> =
        authentifie(HttpMethod.Post, "mon-releve/", versJson(champs)).transformer(::lireLigne)

    /** Corrige une de mes sorties (tant qu'elle n'est pas validée). */
    suspend fun corrigerSortie(id: String, champs: Map<String, Any?>): Reponse<fr.assistacrise.mobile.domaine.LigneReleve> =
        authentifie(HttpMethod.Patch, "mon-releve/$id/", versJson(champs)).transformer(::lireLigne)

    /** Retire une sortie ajoutée à la main. */
    suspend fun retirerSortie(id: String): Reponse<Unit> = authentifie(HttpMethod.Delete, "mon-releve/$id/").sansValeur()

    suspend fun retirerFrais(ligne: String, frais: String): Reponse<Unit> =
        authentifie(HttpMethod.Delete, "mon-releve/$ligne/frais/$frais/").sansValeur()

    suspend fun ajouterVehicule(genre: String, libelle: String, immatriculation: String, puissanceCv: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mes-vehicules/", buildJsonObject {
            put("genre", genre); put("libelle", libelle.trim()); put("immatriculation", immatriculation.trim()); put("puissance_cv", puissanceCv.trim())
        }).sansValeur()

    suspend fun retirerVehicule(id: String): Reponse<Unit> = authentifie(HttpMethod.Delete, "mes-vehicules/$id/").sansValeur()

    /** Je renonce au remboursement de mes frais validés de l'année (reçu fiscal). */
    suspend fun renoncer(institution: String, annee: Int, adresse: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mon-releve/abandon/", buildJsonObject {
            put("institution", institution); put("annee", annee); put("adresse", adresse.trim())
        }).sansValeur()

    suspend fun recuFiscal(abandon: String): Reponse<ByteArray> =
        octets("benevolat/abandons/$abandon/recu/", "Le reçu n'est pas disponible.")

    /** Les relevés que j'encadre (mes équipes, mon bureau, ma mairie). */
    suspend fun relevesEquipe(du: String? = null, au: String? = null): Reponse<fr.assistacrise.mobile.domaine.RelevesEquipe> =
        authentifie(HttpMethod.Get, "releves-equipe/" + listOfNotNull(du?.let { "du=$it" }, au?.let { "au=$it" })
            .joinToString("&").let { if (it.isEmpty()) "" else "?$it" }).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.RelevesEquipe.serializer(), it)
        }

    /** Valider une ligne, ou la renvoyer avec ce qui est à revoir. */
    suspend fun relire(ligne: String, geste: String, remarque: String = ""): Reponse<Unit> =
        authentifie(HttpMethod.Post, "releves-equipe/", buildJsonObject {
            put("ligne", ligne); put("geste", geste); put("remarque", remarque.trim())
        }).sansValeur()

    /** Mon relevé kilométrique imprimable (PDF) pour une association et une période. */
    suspend fun releveKmPdf(institution: String, du: String, au: String): Reponse<ByteArray> =
        octets("mon-releve/kilometrique/?institution=$institution&du=$du&au=$au", "Le relevé n'a pas pu être obtenu.")

    /** Le justificatif d'un frais (photo ou PDF). */
    suspend fun justificatif(idFrais: String): Reponse<ByteArray> =
        octets("frais-deplacement/$idFrais/justificatif/", "Ce justificatif n'est pas accessible.")

    /** Octets d'une ressource authentifiée (PDF, image), avec un rafraîchissement du jeton au besoin. */
    private suspend fun octets(chemin: String, refus: String, volumineux: Boolean = false): Reponse<ByteArray> {
        suspend fun lire(jeton: String): Reponse<ByteArray> = try {
            val reponse = http.request("$urlApi/$chemin") {
                header(HttpHeaders.Authorization, "Bearer $jeton"); header("X-Environment", session.environnement.value)
                // Un bloc de cartes pèse des dizaines de mégaoctets : pas de durée totale imposée,
                // seulement un silence maximal entre deux paquets.
                if (volumineux) timeout { requestTimeoutMillis = HttpTimeoutConfig.INFINITE_TIMEOUT_MS; socketTimeoutMillis = SILENCE_MAX_MS }
            }
            val code = reponse.status.value
            when {
                code in 200..299 -> Reponse.Ok(reponse.readRawBytes())
                code >= 500 || code == 408 || code == 429 -> Reponse.Injoignable("Le serveur ne répond pas correctement pour le moment (erreur $code).")
                else -> Reponse.Refus(code, refus)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Reponse.Injoignable("Le serveur est injoignable. Vérifiez votre connexion.")
        }
        val jeton = session.jetonAcces ?: return Reponse.Refus(401, SESSION_EXPIREE)
        val premiere = lire(jeton)
        if (premiere !is Reponse.Refus || premiere.code != 401) return premiere
        return when (val r = rafraichir(jeton)) {
            is Reponse.Ok -> lire(r.valeur)
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    /** Le périmètre de ma carte : crise en cours, sinon crises de ma commune (27/11/2026). */
    suspend fun perimetreCarte(): Reponse<fr.assistacrise.mobile.domaine.PerimetreCarte> =
        authentifie(HttpMethod.Get, "carte-terrain/perimetre/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.PerimetreCarte.serializer(), it)
        }

    /** La mini veille du territoire de la crise ou de la manifestation en cours (27/11/2026). */
    suspend fun veilleTerrain(position: Pair<Double, Double>? = null): Reponse<fr.assistacrise.mobile.domaine.VeilleTerrain> =
        // La position, arrondie à une centaine de mètres, sert aux stations les plus proches ; le
        // serveur ne la garde pas.
        authentifie(HttpMethod.Get, "carte-terrain/veille/" + (position?.let { (la, lo) ->
            "?lat=${kotlin.math.round(la * 1000) / 1000}&lon=${kotlin.math.round(lo * 1000) / 1000}" } ?: "")).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.VeilleTerrain.serializer(), it)
        }

    /** L'épisode pluvieux d'un département, commune par commune ; sans lui, celui de ma structure. */
    suspend fun episodePluie(departement: String? = null): Reponse<fr.assistacrise.mobile.domaine.EpisodePluie> =
        authentifie(HttpMethod.Get, "cumuls-pluie/episode/" + (departement?.let { "?departement=$it" } ?: "")).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.EpisodePluie.serializer(), it)
        }

    // --- Navigateur hors ligne (28/11/2026, backend/core/itineraire.py) ---------------------

    /** Les tuiles d'itinéraire à télécharger pour ma position (arrondie à une centaine de mètres,
     * le serveur ne la garde pas) : département + crises et manifestations + 30 km. */
    suspend fun couvertureItineraire(latitude: Double, longitude: Double): Reponse<fr.assistacrise.mobile.domaine.CouvertureItineraire> =
        authentifie(HttpMethod.Get, "itineraire/couverture/?lat=${kotlin.math.round(latitude * 1000) / 1000}&lon=${kotlin.math.round(longitude * 1000) / 1000}")
            .transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.CouvertureItineraire.serializer(), it) }

    /** Une tuile compressée (gzip). */
    suspend fun tuileItineraire(version: String, chemin: String): Reponse<ByteArray> =
        octets("itineraire/tuile/$version/$chemin", "Cette carte d'itinéraire n'est plus disponible : relancez le téléchargement.", volumineux = true)

    /** Les fermetures connues dans un cadre (ouest, sud, est, nord). */
    suspend fun fermeturesItineraire(cadre: List<Double>): Reponse<fr.assistacrise.mobile.domaine.FermeturesItineraire> =
        authentifie(HttpMethod.Get, "itineraire/fermetures/?cadre=" + cadre.joinToString(",") { (kotlin.math.round(it * 10000) / 10000).toString() })
            .transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.FermeturesItineraire.serializer(), it) }

    /** Trace un trajet calculé en mode véhicule de secours. */
    suspend fun tracerSecours(destination: String, options: List<String>, crise: String?, calculeLe: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "itineraire/secours/", buildJsonObject {
            put("destination", destination.take(120)); put("calcule_le", calculeLe)
            if (crise != null) put("crise", crise)
            put("options", kotlinx.serialization.json.JsonArray(options.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        }).sansValeur()

    /** Les marqueurs terrain actifs que je vois, toutes crises et manifestations (27/11/2026). */
    suspend fun marqueursTerrain(): Reponse<List<fr.assistacrise.mobile.domaine.MarqueurCentral>> =
        liste("marqueurs-terrain/", fr.assistacrise.mobile.domaine.MarqueurCentral.serializer())

    /** Pose un marqueur sur une crise ou une manifestation. `dejaParRadio` : le protocole sur le
     * canal de crise duquel le téléphone l'a déjà émis (le serveur sert l'autre réseau). */
    suspend fun poserMarqueur(m: fr.assistacrise.mobile.domaine.MarqueursRadio.Marqueur, crise: String?, manifestation: String?,
                              dejaParRadio: String?): Reponse<fr.assistacrise.mobile.domaine.MarqueurCentral> =
        authentifie(HttpMethod.Post, "marqueurs-terrain/", buildJsonObject {
            put("emoji", m.emoji); put("latitude", m.latitude); put("longitude", m.longitude); put("note", m.note ?: "")
            if (crise != null) put("crise", crise)
            if (manifestation != null) put("manifestation", manifestation)
            put("source", "APPLICATION")
            if (dejaParRadio != null) put("deja_par_radio", dejaParRadio)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.MarqueurCentral.serializer(), it) }

    /** Nouvel état d'une route (« ROUTE_COUPEE », « ROUTE_UNE_VOIE », « ROUTE_LIBEREE »). */
    suspend fun etatRoute(id: String, etat: String, dejaParRadio: String?): Reponse<fr.assistacrise.mobile.domaine.MarqueurCentral> =
        authentifie(HttpMethod.Patch, "marqueurs-terrain/$id/", buildJsonObject {
            put("etat_route", etat); put("source", "APPLICATION")
            if (dejaParRadio != null) put("deja_par_radio", dejaParRadio)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.MarqueurCentral.serializer(), it) }

    /** S'inscrire sur un poste (ou en liste d'attente s'il est complet), ou s'en désister. */
    /** `utilisateur` : le bureau inscrit ou désinscrit un membre (17/12/2026). */
    suspend fun inscriptionPoste(poste: String, inscrire: Boolean, utilisateur: String? = null): Reponse<fr.assistacrise.mobile.domaine.ManifestationAsso> =
        authentifie(HttpMethod.Post, "manifestations/postes/$poste/", buildJsonObject {
            put("geste", if (inscrire) "inscrire" else "desister")
            if (utilisateur != null) put("utilisateur", utilisateur)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ManifestationAsso.serializer(), it) }

    /** Le bureau corrige un poste : intitulé, horaires, places, remarque (17/12/2026). */
    suspend fun modifierPoste(poste: String, intitule: String, debut: String, fin: String, places: Int, remarque: String):
        Reponse<fr.assistacrise.mobile.domaine.ManifestationAsso> =
        authentifie(HttpMethod.Patch, "manifestations/postes/$poste/", buildJsonObject {
            put("intitule", intitule); put("debut", debut); put("fin", fin); put("places", places); put("remarque", remarque)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ManifestationAsso.serializer(), it) }

    /** Le bureau pointe une inscription, présent ou absent. */
    suspend fun pointerInscription(inscription: String, present: Boolean): Reponse<fr.assistacrise.mobile.domaine.ManifestationAsso> =
        authentifie(HttpMethod.Post, "manifestations/inscriptions/$inscription/pointer/", buildJsonObject {
            put("present", present)
        }).transformer { json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ManifestationAsso.serializer(), it) }

    /** Une connexion à part pour la page web du poste (17/12/2026) : partager celle de
     * l'application faisait renouveler le même jeton à usage unique par les deux, et la seconde
     * se faisait déconnecter. */
    suspend fun jetonsPage(): Reponse<Pair<String, String>> =
        authentifie(HttpMethod.Post, "token/page/").transformer {
            val o = it.jsonObject
            o["access"]!!.jsonPrimitive.content to o["refresh"]!!.jsonPrimitive.content
        }

    /** Mes radios et les plans de canaux de mes structures (17/12/2026). */
    suspend fun mesRadios(): Reponse<fr.assistacrise.mobile.domaine.MesRadios> =
        authentifie(HttpMethod.Get, "mes-radios/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.MesRadios.serializer(), it)
        }

    /** La fiche d'un matériel radio, ouverte par son étiquette QR (17/12/2026). */
    suspend fun ficheRadio(id: String): Reponse<fr.assistacrise.mobile.domaine.MaterielRadio> =
        authentifie(HttpMethod.Get, "parc-radio/radios/$id/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.MaterielRadio.serializer(), it)
        }

    /** Les emplacements mesh d'un plan, rôles remplis pour moi, clés comprises si j'y ai droit. */
    suspend fun planMesh(plan: String, radio: String?): Reponse<fr.assistacrise.mobile.domaine.PlanMeshServeur> =
        authentifie(HttpMethod.Get, "parc-radio/plans/$plan/mesh/" + (radio?.let { "?radio=$it" } ?: "")).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.PlanMeshServeur.serializer(), it)
        }

    suspend fun radioProgrammee(id: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "parc-radio/radios/$id/programmee/").transformer { }

    suspend fun panneRadio(id: String, commentaire: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "parc-radio/radios/$id/panne/", buildJsonObject { put("commentaire", commentaire) }).transformer { }

    /** Ce qu'il y a dans un local, ouvert par son étiquette QR (17/12/2026). */
    suspend fun contenuLocal(id: String): Reponse<fr.assistacrise.mobile.domaine.ContenuLocal> =
        authentifie(HttpMethod.Get, "vehicules/locaux/$id/contenu/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ContenuLocal.serializer(), it)
        }

    /** Un nœud dédié de l'équipe vient d'être configuré par Bluetooth (25/11/2026). */
    suspend fun noeudDedieConfigure(equipe: String, protocole: String, identifiant: String, nom: String, version: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "teams/$equipe/noeuds/", buildJsonObject {
            put("protocole", protocole); put("identifiant", identifiant); put("nom", nom)
            put("configure", true); put("version", version); put("moyen", "BLUETOOTH")
        }).sansValeur()

    /** Le plan de canaux de la crise (23/11/2026) : clés publiques seulement. */
    suspend fun planRadio(crise: String): Reponse<fr.assistacrise.mobile.domaine.PlanRadio> =
        authentifie(HttpMethod.Get, "radio/plan/?crise=$crise").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.PlanRadio.serializer(), it)
        }

    /** Un message de terrain (22/11/2026). Le serveur le reconnaît s'il l'a déjà reçu par radio. */
    suspend fun envoyerMessageTerrain(corps: String): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(corps).jsonObject }.getOrNull()
            ?: return Reponse.Refus(400, "Message illisible.")
        return authentifie(HttpMethod.Post, "messages-terrain/", JsonObject(objet.filterKeys { it != "equipe" })).sansValeur()
    }

    suspend fun positionsEquipes(): Reponse<List<PositionMembre>> = authentifie(HttpMethod.Get, "positions-equipes/").transformer {
        val liste = if (it is JsonObject) it.getValue("results") else it
        json.decodeFromJsonElement(ListSerializer(PositionMembre.serializer()), liste)
    }

    /** Le serveur ne garde que ma dernière position, visible de mes équipes pendant trois heures. */
    suspend fun declarerMaPosition(latitude: Double, longitude: Double): Reponse<Unit> =
        authentifie(HttpMethod.Post, "ma-position/", buildJsonObject { put("latitude", latitude); put("longitude", longitude) })
            .sansValeur()

    /** Une liste du serveur, nue ou paginée, dans la forme demandée. */
    suspend fun <T> liste(chemin: String, forme: kotlinx.serialization.KSerializer<T>): Reponse<List<T>> =
        authentifie(HttpMethod.Get, chemin).transformer {
            val elements = if (it is JsonObject) it.getValue("results") else it
            json.decodeFromJsonElement(ListSerializer(forme), elements)
        }

    /** Dépose un corps JSON déjà formé (un dépôt citoyen sorti de la file). */
    suspend fun deposer(chemin: String, corps: String, photo: ByteArray? = null, identifiant: String? = null): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(corps).jsonObject }.getOrNull()
            ?: return Reponse.Refus(400, "Dépôt illisible.")
        // Les clés en « _ » sont des notes de la file (où attend la photo) : elles ne partent pas.
        // L'identifiant du geste part avec : une demande renvoyée ne fait pas deux dossiers.
        val champs = JsonObject(objet.filterKeys { !it.startsWith("_") } +
            (if (identifiant != null && IDENTIFIANT_CLIENT !in objet) mapOf(IDENTIFIANT_CLIENT to JsonPrimitive(identifiant)) else emptyMap()))
        if (photo == null) return authentifie(HttpMethod.Post, chemin, champs).sansValeur()
        // Avec une photo, le serveur attend un formulaire : les mêmes champs, en texte, et le fichier.
        return authentifie(HttpMethod.Post, chemin, formulaire = formData {
            champs.forEach { (cle, valeur) -> (valeur as? JsonPrimitive)?.takeIf { it !is kotlinx.serialization.json.JsonNull }?.let { append(cle, it.content) } }
            append("photo", photo, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"photo.jpg\"")
            })
        }).sansValeur()
    }

    // --- Évaluation des dégâts à pied (personnel municipal et élus) ---------------------

    /** Les points à évaluer autour de moi, du plus proche au plus lointain. */
    suspend fun tournee(crise: String, latitude: Double, longitude: Double, rayonM: Int = 150): Reponse<List<PointTournee>> =
        authentifie(HttpMethod.Get, "habitations/tournee/?crise=$crise&latitude=$latitude&longitude=$longitude&rayon_m=$rayonM")
            .transformer { e -> (e.jsonObject["points"] ?: JsonArray(emptyList())).let { json.decodeFromJsonElement(ListSerializer(PointTournee.serializer()), it) } }

    /** Ce qu'il faut pour évaluer hors réseau autour d'un point (adresses, biens, dossiers, cercles). */
    suspend fun secteurEmbarque(crise: String, latitude: Double, longitude: Double, rayonM: Int,
                                toutLaCommune: Boolean = false): Reponse<SecteurEmbarque> =
        authentifie(HttpMethod.Get, "habitations/secteur/?crise=$crise&latitude=$latitude&longitude=$longitude&rayon_m=$rayonM" +
            if (toutLaCommune) "&perimetre=commune" else "")
            .transformer { e ->
                val o = e.jsonObject
                // Les adresses arrivent compactes : [identifiant, libellé, latitude, longitude].
                val adresses = (o["adresses"] as? JsonArray).orEmpty().mapNotNull { ligne ->
                    val l = ligne as? JsonArray ?: return@mapNotNull null
                    runCatching { AdresseEmbarquee(l[0].jsonPrimitive.content, l[1].jsonPrimitive.content,
                                                   l[2].jsonPrimitive.content.toDouble(), l[3].jsonPrimitive.content.toDouble()) }.getOrNull()
                }
                json.decodeFromJsonElement(SecteurEmbarque.serializer(), JsonObject(o + ("adresses" to JsonArray(emptyList()))))
                    .copy(adresses = adresses)
            }

    /** Les satellites complets de mon institution et où joindre leur site (23/11/2026). */
    suspend fun satellitesLocaux(): Reponse<List<SatelliteConnu>> =
        authentifie(HttpMethod.Get, "satellites/acces-local/")
            .transformer { e -> json.decodeFromJsonElement(ListSerializer(SatelliteConnu.serializer()), e.jsonObject["satellites"] ?: JsonArray(emptyList())) }

    /** Un serveur Assista-Crise répond-il à cette adresse ? `/api/sonde/` doit rendre sa réponse
     * (`{"ok": true}`) : une box, un portail Wi-Fi ou un autre service web qui répond à tout ne
     * passe pas pour un serveur. */
    suspend fun sonde(urlSite: String): Boolean = try {
        val reponse = http.request("${urlSite.trimEnd('/')}/api/sonde/") {
            method = HttpMethod.Get
            header(HttpHeaders.Accept, "application/json")
        }
        reponse.status.value in 200..299 &&
            (runCatching { json.parseToJsonElement(reponse.bodyAsText()) }.getOrNull() as? JsonObject)
                ?.get("ok")?.let { (it as? JsonPrimitive)?.booleanOrNull } == true
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        false
    }

    suspend fun typesBien(): Reponse<List<TypeBien>> = liste("types-bien/", TypeBien.serializer())

    /** Envoie un constat (son identifiant est tiré sur le téléphone : un renvoi ne double rien). */
    suspend fun envoyerConstat(charge: String): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(charge).jsonObject }.getOrNull() ?: return Reponse.Refus(400, "Constat illisible.")
        return authentifie(HttpMethod.Post, "habitations/constat/", objet).sansValeur()
    }

    /** Joint une photo à un constat déjà reçu ; la réponse porte l'empreinte calculée par le serveur. */
    suspend fun envoyerPhotoConstat(constat: String, octets: ByteArray, commentaire: String): Reponse<String?> =
        authentifie(HttpMethod.Post, "habitations/constat-photo/", formulaire = formData {
            append("constat", constat)
            append("commentaire", commentaire)
            append("fichier", octets, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"photo.jpg\"")
            })
        }).transformer { (it.jsonObject["empreinte"] as? JsonPrimitive)?.content }

    // --- Météo pour la carte (27/11/2026) -----------------------------------------------
    // Données publiques du serveur (radar, rafales, orages, foudre) : sans jeton, et sans rien
    // dire de la joignabilité, pour qu'une couche météo ne fasse jamais basculer de serveur.

    suspend fun meteo(chemin: String): Reponse<JsonElement> =
        appeler(HttpMethod.Get, chemin, null, jeton = null, signaler = false)

    suspend fun imageMeteo(chemin: String): Reponse<ByteArray> = try {
        val reponse = http.request("$urlApi/$chemin")
        val code = reponse.status.value
        if (code in 200..299) Reponse.Ok(reponse.readRawBytes()) else Reponse.Refus(code, "Image météo indisponible (erreur $code).")
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Reponse.Injoignable("Le serveur est injoignable. Vérifiez votre connexion.")
    }

    // --- Points d'eau incendie (24/11/2026) --------------------------------------------

    /** Les points d'eau autour d'un lieu (comptes connectés seulement). */
    suspend fun pointsEau(latitude: Double, longitude: Double, rayonKm: Int): Reponse<List<fr.assistacrise.mobile.domaine.PointEau>> =
        authentifie(HttpMethod.Get, "points-eau/?lat=$latitude&lon=$longitude&rayon_km=$rayonKm").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ReponsePointsEau.serializer(), it).resultats
        }

    suspend fun envoyerSignalementPei(charge: String): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(charge).jsonObject }.getOrNull() ?: return Reponse.Refus(400, "Signalement illisible.")
        return authentifie(HttpMethod.Post, "points-eau/signalements/", objet).sansValeur()
    }

    /** Joint une photo à un signalement déjà reçu ; la réponse porte l'empreinte calculée par le serveur. */
    suspend fun envoyerPhotoSignalementPei(signalement: String, octets: ByteArray, commentaire: String): Reponse<String?> =
        authentifie(HttpMethod.Post, "points-eau/signalements/photo/", formulaire = formData {
            append("signalement", signalement)
            append("commentaire", commentaire)
            append("fichier", octets, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"photo.jpg\"")
            })
        }).transformer { (it.jsonObject["sha256"] as? JsonPrimitive)?.content }

    /** Circuit feu : l'état d'un point d'eau déclaré par le binôme. */
    suspend fun envoyerEtatPointEau(activation: String, charge: String): Reponse<Unit> {
        val objet = runCatching { json.parseToJsonElement(charge).jsonObject }.getOrNull() ?: return Reponse.Refus(400, "État illisible.")
        return authentifie(HttpMethod.Post, "circuit-eau/$activation/etat/", objet).sansValeur()
    }

    suspend fun mesSignalementsPei(): Reponse<List<fr.assistacrise.mobile.domaine.SuiviSignalementPei>> =
        liste("points-eau/signalements/", fr.assistacrise.mobile.domaine.SuiviSignalementPei.serializer())

    // --- Animaux d'élevage (12/12/2026) ---------------------------------------------------

    /** Les listes de choix (espèces, types de signalement…), pour les formulaires. */
    suspend fun referenceAnimaux(): Reponse<fr.assistacrise.mobile.domaine.ReferenceAnimaux> =
        authentifie(HttpMethod.Get, "animaux/lots/reference/").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.ReferenceAnimaux.serializer(), it)
        }

    /** Les voyages en cours que je peux voir : ceux de mes équipes, de mes offres, de mon périmètre. */
    suspend fun transfertsAnimauxEnCours(): Reponse<List<fr.assistacrise.mobile.domaine.TransfertAnimaux>> =
        liste("animaux/transferts/?en_cours=1", fr.assistacrise.mobile.domaine.TransfertAnimaux.serializer())

    /** Une étape d'un voyage (chargé, en route, arrivé) ; rend le transfert à jour. */
    suspend fun avancerTransfert(id: String, charge: String): Reponse<fr.assistacrise.mobile.domaine.TransfertAnimaux> {
        val objet = runCatching { json.parseToJsonElement(charge).jsonObject }.getOrNull() ?: return Reponse.Refus(400, "Étape illisible.")
        return authentifie(HttpMethod.Post, "animaux/transferts/$id/avancer/", objet).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.TransfertAnimaux.serializer(), it)
        }
    }

    /** Les rotations de noria en cours que je peux voir (mon équipe, ma citerne, mon périmètre). */
    suspend fun livraisonsAnimauxEnCours(): Reponse<List<fr.assistacrise.mobile.domaine.LivraisonAnimaux>> =
        liste("animaux/livraisons/?en_cours=1", fr.assistacrise.mobile.domaine.LivraisonAnimaux.serializer())

    /** Une étape d'une rotation (en route, livrée) ; rend la livraison à jour. */
    suspend fun avancerLivraison(id: String, charge: String): Reponse<fr.assistacrise.mobile.domaine.LivraisonAnimaux> {
        val objet = runCatching { json.parseToJsonElement(charge).jsonObject }.getOrNull() ?: return Reponse.Refus(400, "Étape illisible.")
        return authentifie(HttpMethod.Post, "animaux/livraisons/$id/avancer/", objet).transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.LivraisonAnimaux.serializer(), it)
        }
    }

    /** Un signalement d'animaux : formulaire, avec la photo s'il y en a une. */
    suspend fun envoyerSignalementAnimaux(champs: Map<String, String>, photo: ByteArray?): Reponse<Unit> =
        authentifie(HttpMethod.Post, "animaux/signalements/", formulaire = formData {
            champs.forEach { (cle, valeur) -> append(cle, valeur) }
            if (photo != null) append("photo", photo, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"photo.jpg\"")
            })
        }).sansValeur()

    /** Un troupeau trouvé sur le terrain, déclaré au registre (`declare_par` TERRAIN). */
    suspend fun declarerLotAnimaux(lot: fr.assistacrise.mobile.domaine.NouveauLotAnimaux): Reponse<Unit> {
        val corps = Json { encodeDefaults = true }.encodeToJsonElement(fr.assistacrise.mobile.domaine.NouveauLotAnimaux.serializer(), lot).jsonObject
        return authentifie(HttpMethod.Post, "animaux/lots/", corps).sansValeur()
    }

    // --- Notifications ------------------------------------------------------------------

    /** Le téléphone se présente : c'est ce qui le rend joignable par une campagne. Rend vrai si
     * le serveur ordonne d'effacer le coffre (tablette déclarée perdue, 04/12/2026). */
    suspend fun presenterAppareil(installation: String, plateforme: String, version: String, notificationsAutorisees: Boolean,
                                  application: String = ""): Reponse<Boolean> =
        authentifie(HttpMethod.Post, "mon-appareil/", buildJsonObject {
            put("installation", installation)
            put("plateforme", plateforme)
            put("version", version)
            put("notifications_autorisees", notificationsAutorisees)
            // « assista-crise.pilotage » (05/12/2026) : la page des tablettes distingue les deux APK.
            if (application.isNotEmpty()) put("application", application)
        }).transformer { ((it as? JsonObject)?.get("effacer") as? JsonPrimitive)?.booleanOrNull == true }

    // --- Coffre de la collectivité (04/12/2026, core/coffre_collectivite.py) ---------------

    /** Le plan de la collectivité à garder hors ligne ; `version` connue : « inchangé » possible. */
    suspend fun monCoffre(installation: String, version: String?): Reponse<JsonObject> =
        authentifie(HttpMethod.Get, "mon-coffre/?installation=$installation" + (version?.let { "&version=$it" } ?: ""))
            .transformer { it as JsonObject }

    /** Messages de canal reçus par le serveur (MQTT, observateurs) sur les canaux de ma radio
     * (04/12/2026) : la messagerie radio les montre « via Internet ». */
    suspend fun radioParInternet(protocole: String, canaux: List<String>, depuisMs: Long): Reponse<RadioParInternet> =
        authentifie(HttpMethod.Get, "radio-par-internet/?protocole=$protocole&depuis_ms=$depuisMs&canaux=" +
            canaux.joinToString(",").encodeURLParameter())
            .transformer { json.decodeFromJsonElement(RadioParInternet.serializer(), it) }

    /** La tablette confirme avoir effacé son coffre. */
    suspend fun coffreEfface(installation: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mon-coffre/efface/", buildJsonObject { put("installation", installation) }).sansValeur()

    /** À la déconnexion : ce téléphone ne joint plus ce compte. */
    suspend fun oublierAppareil(installation: String): Reponse<Unit> =
        authentifie(HttpMethod.Delete, "mon-appareil/?installation=$installation").sansValeur()

    suspend fun notifications(): Reponse<List<Notification>> = liste("mes-notifications/", Notification.serializer())

    // ── Alertes de la commune : je m'abonne et me désabonne pour moi-même. ──

    suspend fun mesAbonnementsAlerte(): Reponse<List<AbonnementAlerte>> =
        liste("alertes-population/abonnement/", AbonnementAlerte.serializer())

    /** Communes et intercommunalités dont le nom contient `recherche` (deux lettres au moins). */
    suspend fun collectivitesPourAlerte(recherche: String): Reponse<List<Collectivite>> =
        liste("alertes-population/collectivites/?q=${recherche.encodeURLParameter()}", Collectivite.serializer())

    suspend fun sAbonnerAuxAlertes(idCollectivite: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "alertes-population/abonnement/", buildJsonObject { put("institution", idCollectivite) }).sansValeur()

    suspend fun seDesabonnerDesAlertes(idCollectivite: String): Reponse<Unit> =
        authentifie(HttpMethod.Delete, "alertes-population/abonnement/?institution=$idCollectivite").sansValeur()

    // ── Alertes automatiques : ce que je reçois, canal par canal (18/12/2026). ──

    suspend fun mesPreferencesAlertes(): Reponse<PreferencesAlertes> =
        authentifie(HttpMethod.Get, "mes-preferences-alertes/").transformer {
            json.decodeFromJsonElement(PreferencesAlertes.serializer(), it)
        }

    /** `canal` : application, courriel ou radio ; `niveau` : TOUT, EXCEPTIONNEL ou RIEN. */
    suspend fun reglerPreferenceAlertes(canal: String, niveau: String): Reponse<PreferencesAlertes> =
        authentifie(HttpMethod.Post, "mes-preferences-alertes/", buildJsonObject { put(canal, niveau) }).transformer {
            json.decodeFromJsonElement(PreferencesAlertes.serializer(), it)
        }

    /** Dit au serveur où en sont ces notifications. Lire la liste, seul, n'accuse rien. */
    suspend fun accuser(etape: Etape, ids: Collection<String>): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mes-notifications/accuser/", buildJsonObject {
            put("etape", etape.name)
            put("ids", buildJsonArray { ids.forEach { add(it) } })
        }).sansValeur()

    // --- Le bénévole : disponibilités, fiche, titres, dossiers --------------------------------

    /** Ma grille. Avec une campagne, elle porte SA période : c'est la question posée. */
    suspend fun grille(campagne: String? = null): Reponse<Grille> =
        authentifie(HttpMethod.Get, "mes-disponibilites/" + (campagne?.let { "?campagne=$it" } ?: "")).transformer {
            json.decodeFromJsonElement(Grille.serializer(), it)
        }

    /** `creneau == null` : toute la journée. Rattaché à une campagne, le geste lui vaut réponse. */
    suspend fun declarerCreneau(date: String, creneau: Creneau?, disponible: Boolean, campagne: String? = null): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mes-disponibilites/", buildJsonObject {
            put("date", date)
            put("disponible", disponible)
            if (creneau != null) put("creneau", creneau.name)
            if (campagne != null) put("campagne", campagne)
        }).sansValeur()

    /** « Je ne suis pas disponible sur cette période » : une réponse, elle aussi. */
    suspend fun repondreIndisponible(campagne: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "mes-disponibilites/indisponible/", buildJsonObject { put("campagne", campagne) }).sansValeur()

    suspend fun maFiche(): Reponse<Fiche> = authentifie(HttpMethod.Get, "ma-fiche-benevole/").transformer {
        json.decodeFromJsonElement(Fiche.serializer(), it)
    }

    /** Le secteur n'est pas envoyé : le serveur le déduit de l'adresse, et lui seul. */
    suspend fun enregistrerFiche(f: Fiche): Reponse<Fiche> =
        authentifie(HttpMethod.Patch, "ma-fiche-benevole/", buildJsonObject {
            put("adresse", f.adresse.trim())
            put("code_postal", f.codePostal.trim())
            put("ville", f.ville.trim())
            // Une date ou rien : le serveur refuse une chaîne vide.
            put("date_naissance", f.dateNaissance?.takeIf { it.isNotBlank() })
            put("metier", f.metier.trim())
            put("situation", f.situation)
            put("frequence_engagement", f.frequence)
            put("message", f.message.trim())
            put("diplome_premier_secours", f.premiersSecours)
            put("competences", buildJsonArray { f.competences.forEach { add(JsonPrimitive(it.id)) } })
        }).transformer { json.decodeFromJsonElement(Fiche.serializer(), it) }

    // --- Mon compte ----------------------------------------------------------------------------

    suspend fun modifierProfil(p: Profil): Reponse<Compte> =
        authentifie(HttpMethod.Patch, "me/", buildJsonObject {
            put("first_name", p.prenom.trim()); put("last_name", p.nom.trim()); put("phone_number", p.telephone.trim())
        }).transformer { json.decodeFromJsonElement(Compte.serializer(), it).also { compte -> session.mettreAJourLeCompte(compte) } }

    /** `ancien == null` : le compte n'a pas encore de mot de passe (créé par import), il en choisit un. */
    suspend fun changerMotDePasse(ancien: String?, nouveau: String): Reponse<Unit> =
        if (ancien == null) authentifie(HttpMethod.Post, "definir-mon-mot-de-passe/", buildJsonObject { put("nouveau_mot_de_passe", nouveau) }).sansValeur()
        else authentifie(HttpMethod.Post, "change-password/", buildJsonObject { put("old_password", ancien); put("new_password", nouveau) }).sansValeur()

    suspend fun catalogueDesTitres(): Reponse<List<TitreDuCatalogue>> = liste("qualifications/", TitreDuCatalogue.serializer())

    /** Le catalogue des compétences, le même que celui de « Proposer mon aide ». */
    suspend fun catalogueDesCompetences(): Reponse<List<Competence>> = liste("competences/", Competence.serializer())

    /**
     * Dépose la pièce d'un titre. `idTitreDeclare` : la déclaration existe déjà (pièce refusée,
     * ou titre saisi par l'encadrement) et l'on remplace sa pièce ; sinon on déclare le titre.
     */
    suspend fun deposerJustificatif(
        idCatalogue: String, idTitreDeclare: String?, octets: ByteArray, nomFichier: String, typeMime: String, dateObtention: String?,
    ): Reponse<Unit> = authentifie(
        if (idTitreDeclare == null) HttpMethod.Post else HttpMethod.Patch,
        if (idTitreDeclare == null) "qualifications-membres/" else "qualifications-membres/$idTitreDeclare/",
        formulaire = formData {
            if (idTitreDeclare == null) append("qualification", idCatalogue)
            if (idTitreDeclare == null && !dateObtention.isNullOrBlank()) append("date_obtention", dateObtention)
            append("justificatif", octets, Headers.build {
                append(HttpHeaders.ContentType, typeMime)
                append(HttpHeaders.ContentDisposition, "filename=\"${nomFichier.replace('"', '_')}\"")
            })
        },
    ).sansValeur()

    suspend fun mesTitres(idCompte: String): Reponse<List<Titre>> = liste("qualifications-membres/?utilisateur=$idCompte", Titre.serializer())

    suspend fun dossiers(): Reponse<List<Dossier>> = liste("dossiers/", Dossier.serializer())

    /** Les consignes d'accès laissées par l'habitant : rendues par la fiche seule, jamais par la
     * liste, et seulement à qui intervient (backend/core/consignes_acces.py). Vide : aucune. */
    suspend fun consignesAcces(idDossier: String): Reponse<String> =
        authentifie(HttpMethod.Get, "dossiers/$idDossier/").transformer {
            (it.jsonObject["consignes_acces"] as? JsonPrimitive)?.takeIf { v -> v.isString }?.content ?: ""
        }

    /** La SITAC d'une crise : le dessin de la cellule et les moyens engagés. */
    suspend fun situation(crise: String): Reponse<fr.assistacrise.mobile.domaine.SituationSitac> =
        authentifie(HttpMethod.Get, "sitac/?crise=$crise").transformer {
            json.decodeFromJsonElement(fr.assistacrise.mobile.domaine.SituationSitac.serializer(), it)
        }

    suspend fun definirStatutDossier(id: String, statut: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "dossiers/$id/definir-statut/", buildJsonObject { put("statut", statut) }).sansValeur()

    // --- Dossiers : commentaires et photos ----------------------------------------------------

    suspend fun commentaires(idDossier: String): Reponse<List<Commentaire>> =
        liste("dossier-commentaires/?dossier=$idDossier", Commentaire.serializer())

    /** `identifiant` : celui du geste, le même à chaque nouvel essai, pour que le serveur ne
     * garde qu'un commentaire si la réponse du premier envoi s'est perdue. */
    suspend fun commenter(idDossier: String, texte: String, identifiant: String? = null): Reponse<Unit> =
        authentifie(HttpMethod.Post, "dossier-commentaires/", buildJsonObject {
            put("dossier", idDossier); put("commentaire", texte)
            if (identifiant != null) put(IDENTIFIANT_CLIENT, identifiant)
        }).sansValeur()

    /** `charge` : une `SaisieBesoin` en JSON. Le même `identifiant` renvoyé ne crée qu'un besoin. */
    suspend fun declarerBesoin(idDossier: String, charge: String, identifiant: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "dossiers/$idDossier/besoins/", buildJsonObject {
            (kotlinx.serialization.json.Json.parseToJsonElement(charge) as JsonObject).forEach { (cle, valeur) -> put(cle, valeur) }
            put(IDENTIFIANT_CLIENT, identifiant)
        }).sansValeur()

    suspend fun terminerDossier(idDossier: String): Reponse<Unit> =
        authentifie(HttpMethod.Post, "dossiers/$idDossier/terminer-terrain/", buildJsonObject { }).sansValeur()

    suspend fun photos(idDossier: String): Reponse<List<Photo>> = liste("documents/?dossier=$idDossier", Photo.serializer())

    /**
     * Verse une photo au dossier. Le serveur calcule l'empreinte des octets reçus, lit la
     * position inscrite dans la photo, et journalise le dépôt : la réponse porte les deux.
     */
    suspend fun deposerPhoto(idDossier: String, octets: ByteArray, commentaire: String, identifiant: String? = null): Reponse<Photo> =
        authentifie(HttpMethod.Post, "documents/", formulaire = formData {
            append("dossier", idDossier)
            append("commentaire", commentaire)
            if (identifiant != null) append(IDENTIFIANT_CLIENT, identifiant)
            append("fichier", octets, Headers.build {
                append(HttpHeaders.ContentType, "image/jpeg")
                append(HttpHeaders.ContentDisposition, "filename=\"photo.jpg\"")
            })
        }).transformer { json.decodeFromJsonElement(Photo.serializer(), it) }

    /** Les octets d'une photo du dossier. Chaque lecture est journalisée par le serveur. */
    suspend fun octetsDePhoto(idPhoto: String): Reponse<ByteArray> {
        suspend fun lire(jeton: String): Reponse<ByteArray> = try {
            val reponse = http.request("$urlApi/documents/$idPhoto/preview/") {
                header(HttpHeaders.Authorization, "Bearer $jeton"); header("X-Environment", session.environnement.value)
            }
            val code = reponse.status.value
            when {
                code in 200..299 -> Reponse.Ok(reponse.readRawBytes())
                code >= 500 || code == 408 || code == 429 -> Reponse.Injoignable("Le serveur ne répond pas correctement pour le moment (erreur $code).")
                else -> Reponse.Refus(code, "Cette photo n'est pas accessible.")
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Reponse.Injoignable("Le serveur est injoignable. Vérifiez votre connexion.")
        }
        val jeton = session.jetonAcces ?: return Reponse.Refus(401, SESSION_EXPIREE)
        val premiere = lire(jeton)
        if (premiere !is Reponse.Refus || premiere.code != 401) return premiere
        return when (val r = rafraichir(jeton)) {
            is Reponse.Ok -> lire(r.valeur)
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    private fun lireMessages(e: JsonElement): List<MessageEquipe> =
        json.decodeFromJsonElement(ListSerializer(MessageEquipe.serializer()), e.jsonObject.getValue("messages"))

    /** Révoque le jeton côté serveur si on peut, et oublie la session dans tous les cas. */
    suspend fun deconnecter() {
        session.jetonRafraichissement?.let { jeton ->
            appeler(HttpMethod.Post, "token/blacklist/", buildJsonObject { put("refresh", jeton) }, jeton = null)
        }
        // La session de l'autre espace (central ou satellite) part avec celle-ci.
        session.fermer(partout = true)
    }

    // --- Mécanique -----------------------------------------------------------------------

    private suspend fun authentifie(
        methode: HttpMethod, chemin: String, corps: JsonObject? = null, formulaire: List<PartData>? = null,
    ): Reponse<JsonElement> {
        val jeton = session.jetonAcces ?: return Reponse.Refus(401, SESSION_EXPIREE)
        if (methode == HttpMethod.Get && corps == null && formulaire == null) {
            val cle = "$urlApi/$chemin"
            verrouLot.withLock {
                retenus?.let { if (it.size < MAX_RETENUS) it.add(chemin) }
                prechargees.remove(cle)
            }?.let { return Reponse.Ok(it) }
        }
        val premiere = appeler(methode, chemin, corps, jeton, formulaire)
        if (premiere !is Reponse.Refus || premiere.code != 401) return premiere
        // Jeton d'accès périmé (il vit une heure) : un rafraîchissement, puis un seul nouvel essai.
        return when (val r = rafraichir(jeton)) {
            is Reponse.Ok -> appeler(methode, chemin, corps, r.valeur, formulaire)
            is Reponse.Refus -> r
            is Reponse.Injoignable -> r
        }
    }

    /**
     * Un seul rafraîchissement à la fois : le serveur fait tourner le jeton, donc deux
     * échanges simultanés du même jeton en tueraient un — et la session avec.
     */
    private suspend fun rafraichir(jetonPerime: String): Reponse<String> = verrouRafraichissement.withLock {
        session.jetonAcces?.let { actuel -> if (actuel != jetonPerime) return@withLock Reponse.Ok(actuel) }
        val rafraichissement = session.jetonRafraichissement ?: return@withLock Reponse.Refus(401, SESSION_EXPIREE)
        when (val r = appeler(HttpMethod.Post, "token/refresh/", buildJsonObject { put("refresh", rafraichissement) }, jeton = null)) {
            is Reponse.Ok -> {
                val o = r.valeur.jsonObject
                val acces = o.texte("access")
                session.renouveler(acces, (o["refresh"] as? JsonPrimitive)?.content)
                Reponse.Ok(acces)
            }
            is Reponse.Refus -> if (r.code == 401 || r.code == 400) {
                // Le serveur ne veut plus de ce jeton (sept jours passés, ou révoqué) :
                // seule une nouvelle connexion en donnera un autre.
                session.fermer()
                Reponse.Refus(401, SESSION_EXPIREE)
            } else {
                // Tout autre refus ne dit rien du jeton (pare-feu, serveur pas à jour) : la
                // session reste ouverte, l'appel sera retenté.
                Reponse.Injoignable("Le serveur n'a pas pu renouveler la session pour le moment (erreur ${r.code}).")
            }
            is Reponse.Injoignable -> r
        }
    }

    private suspend fun appeler(
        methode: HttpMethod, chemin: String, corps: JsonObject?, jeton: String?, formulaire: List<PartData>? = null,
        signaler: Boolean = true,
    ): Reponse<JsonElement> {
        val reponse: HttpResponse
        val texte: String
        try {
            reponse = http.request("$urlApi/$chemin") {
                method = methode
                header(HttpHeaders.Accept, "application/json")
                jeton?.let { header(HttpHeaders.Authorization, "Bearer $it") }
                // Zone de travail, comme le site : PROD, ou DEMO en formation.
                header("X-Environment", session.environnement.value)
                corps?.let { poserCorps(it) }
                formulaire?.let {
                    val contenu = MultiPartFormDataContent(it)
                    setBody(contenu)
                    // Une photo ne tient pas dans le délai commun sur un réseau faible : la durée
                    // permise suit la taille, et seul un long silence coupe l'envoi.
                    timeout {
                        requestTimeoutMillis = delaiDEnvoi(contenu.contentLength)
                        socketTimeoutMillis = SILENCE_MAX_MS
                    }
                }
            }
            texte = reponse.bodyAsText()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (signaler) surJoignabilite?.invoke(false)
            return Reponse.Injoignable("Le serveur est injoignable. Vérifiez votre connexion.")
        }
        val code = reponse.status.value
        if (signaler) surJoignabilite?.invoke(code < 500)
        val element = runCatching { json.parseToJsonElement(texte) }.getOrNull()
        return when {
            // Un « oui » qui n'est pas du JSON ne vient pas de notre serveur (portail Wi-Fi,
            // autre service à cette adresse) : rien n'est tenu pour reçu.
            code in 200..299 && element == null && texte.isNotBlank() ->
                Reponse.Injoignable("La réponse reçue n'est pas celle du serveur. Vérifiez votre connexion (portail Wi-Fi ?).")
            code in 200..299 -> Reponse.Ok(element ?: JsonObject(emptyMap()))
            // Une panne du serveur n'est pas un refus : la même demande passera plus tard.
            // « Trop d'essais » à la connexion (appels sans jeton) est une réponse du serveur,
            // pas une panne : il dit combien attendre, et c'est ce message qu'il faut montrer.
            // Partout ailleurs, 429 veut dire « plus tard » : l'action reste en file.
            code == 429 && jeton == null && (element as? JsonObject)?.containsKey("detail") == true -> lireRefus(code, element)
            code >= 500 || code == 408 || code == 429 ->
                Reponse.Injoignable("Le serveur ne répond pas correctement pour le moment (erreur $code).")
            else -> lireRefus(code, element)
        }
    }

    private fun HttpRequestBuilder.poserCorps(corps: JsonObject) {
        contentType(ContentType.Application.Json)
        setBody(corps.toString())
    }

    /** DRF répond `{"champ": ["message"]}`, `{"detail": "…"}`, et nos vues parfois `{"error": "…"}`. */
    private fun lireRefus(code: Int, element: JsonElement?): Reponse.Refus {
        val champs = mutableMapOf<String, String>()
        var message: String? = null
        (element as? JsonObject)?.forEach { (cle, valeur) ->
            val texte = when (valeur) {
                is JsonPrimitive -> valeur.content
                is JsonArray -> valeur.firstOrNull()?.let { (it as? JsonPrimitive)?.content }
                else -> null
            } ?: return@forEach
            if (cle in CLES_GENERALES) message = message ?: texte else champs[cle] = texte
        }
        return Reponse.Refus(
            code,
            message ?: champs.values.firstOrNull() ?: when (code) {
                401 -> SESSION_EXPIREE
                403 -> "Votre compte n'a pas le droit de faire cela."
                404 -> "Cet élément n'existe plus."
                else -> "La demande a été refusée (erreur $code)."
            },
            champs,
        )
    }

    private fun JsonObject.texte(cle: String): String = getValue(cle).jsonPrimitive.content

    private fun Reponse<JsonElement>.sansValeur(): Reponse<Unit> = transformer { }

    private inline fun <T> Reponse<JsonElement>.transformer(f: (JsonElement) -> T): Reponse<T> = when (this) {
        is Reponse.Ok -> try {
            Reponse.Ok(f(valeur))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // Réponse 200 que l'on ne sait pas lire : le serveur a changé de format. On ne
            // peut rien en faire, mais on ne plante pas l'application pour autant.
            Reponse.Injoignable("La réponse du serveur est illisible. L'application doit peut-être être mise à jour.")
        }
        is Reponse.Refus -> this
        is Reponse.Injoignable -> this
    }

    companion object {
        /** Au plus 40 chemins par envoi, comme le serveur. */
        const val MAX_CHEMINS_LOT = 40
        private const val MAX_RETENUS = 120
        private val REESSAI_LOT = 30.minutes
        const val SESSION_EXPIREE = "Votre session a expiré. Reconnectez-vous."
        /** Silence maximal entre deux paquets d'un envoi ou d'un téléchargement volumineux. */
        const val SILENCE_MAX_MS = 60_000L
        /** Débit montant tenu pour le pire utilisable (4 ko/s, de l'EDGE faible). */
        private const val DEBIT_PLANCHER_OCTETS_S = 4_000L
        private const val DELAI_ENVOI_MAX_MS = 15 * 60_000L

        /** La durée laissée à un envoi de fichier : 30 s, plus le temps de faire passer ses octets
         * au débit plancher ; un quart d'heure au plus. Taille inconnue : comptée 2 Mo. */
        fun delaiDEnvoi(octets: Long?): Long =
            (30_000L + (octets ?: 2_000_000L) * 1000L / DEBIT_PLANCHER_OCTETS_S).coerceAtMost(DELAI_ENVOI_MAX_MS)
        private val CLES_GENERALES = setOf("detail", "error", "non_field_errors", "message")
        const val SECOND_FACTEUR_A_ACTIVER = "SECOND_FACTEUR_A_ACTIVER"
        /** Le champ qui porte l'identifiant d'un geste rejoué (commentaire, photo, dépôt), comme
         * pour les messages de terrain. */
        const val IDENTIFIANT_CLIENT = "identifiant_client"
    }
}
