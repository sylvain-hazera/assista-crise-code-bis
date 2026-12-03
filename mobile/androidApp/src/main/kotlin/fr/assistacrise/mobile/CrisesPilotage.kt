package fr.assistacrise.mobile

import fr.assistacrise.mobile.donnees.PosteHorsLigne
import fr.assistacrise.mobile.donnees.Reponse
import fr.assistacrise.mobile.domaine.EtatLien
import fr.assistacrise.mobile.domaine.RadioCrise
import fr.assistacrise.mobile.domaine.sha256
import fr.assistacrise.mobile.lien.MessageRadio
import fr.assistacrise.mobile.lien.PiloteMeshCore
import fr.assistacrise.mobile.lien.Protocole
import fr.assistacrise.mobile.lien.meshcore.AesEcbChiffre
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * La tablette de pilotage autonome (03/12/2026, décision de Sylvain : sans data, « se renseigner :
 * y a-t-il une crise à proximité, en créer une ou en rejoindre une, voire en rejoindre une quand
 * la data revient, et fusionner, compléter ses données »).
 *
 * - **Écoute sans emplacement** : la radio MeshCore entend `#ac-crises` (annonces des crises,
 *   backend/core/crises_radio.py) et le canal de la crise du poste ; le pilote les déchiffre dans
 *   le journal brut (`PiloteMeshCore.ecouter`). Rien n'est écrit dans les emplacements.
 * - **Crises à proximité** : en ligne, `crises/proximite/` ; hors ligne, les annonces entendues.
 * - **Rejoindre** : la crise devient la crise du poste (main courante), son canal est écouté et
 *   on y écrit en brut.
 * - **Créer hors ligne** : code radio et identifiant local tirés ici, crise annoncée sur
 *   `#ac-crises` ; la main courante attend le rattachement.
 * - **Retour du réseau** : `crises/rattacher/` (création idempotente, ou fusion avec une crise
 *   voisine choisie), puis les entrées en attente partent avec leur heure réelle.
 */
class CrisesPilotage(private val app: Application) {

    data class Entendue(val annonce: RadioCrise.Annonce, val heureMs: Long)

    /** Une crise proche, du serveur (`id`) ou seulement entendue sur la radio. */
    data class Proche(val id: String?, val nom: String, val type: String, val code: String?, val canal: String?,
                      val lat: Double?, val lon: Double?, val distanceKm: Double?, val essai: Boolean = false,
                      val entendueMs: Long? = null)

    private val _entendues = MutableStateFlow<Map<String, Entendue>>(emptyMap())
    val entendues: StateFlow<Map<String, Entendue>> = _entendues
    private val _proches = MutableStateFlow<List<Proche>>(emptyList())
    /** Dernier résultat du serveur (en ligne). */
    val proches: StateFlow<List<Proche>> = _proches
    private val _fil = MutableStateFlow<List<Pair<Long, String>>>(emptyList())
    /** Ce qui s'est dit sur le canal de la crise du poste, entendu par la radio. */
    val fil: StateFlow<List<Pair<Long, String>>> = _fil

    private val enLigne get() = app.lien.etat.value == EtatLien.INTERNET
    private val chiffre = AesEcbChiffre { cle, bloc ->
        javax.crypto.Cipher.getInstance("AES/ECB/NoPadding")
            .apply { init(javax.crypto.Cipher.ENCRYPT_MODE, javax.crypto.spec.SecretKeySpec(cle, "AES")) }.doFinal(bloc)
    }

    private fun cleDuNom(nom: String): ByteArray = sha256(("#" + nom.removePrefix("#")).encodeToByteArray()).copyOf(16)

    private fun piloteMeshCore(): Pair<LiaisonRadio, PiloteMeshCore>? = app.radio.toutes.firstNotNullOfOrNull { l ->
        (l.piloteCourant as? PiloteMeshCore)?.takeIf { it.prete }?.let { l to it }
    }

    /** Appelé à chaque tour du poste : écouter #ac-crises et le canal de la crise du poste. */
    fun preparerEcoutes() {
        val canal = app.posteHorsLigne.crise.value?.canal
        for (l in app.radio.toutes) {
            val p = (l.piloteCourant as? PiloteMeshCore)?.takeIf { it.prete } ?: continue
            p.ecouter(RadioCrise.CANAL_ANNONCES, cleDuNom(RadioCrise.CANAL_ANNONCES))
            for (ancien in p.canauxEcoutes()) if (ancien != RadioCrise.CANAL_ANNONCES && ancien != canal) p.oublierEcoute(ancien)
            if (canal != null) p.ecouter(canal, cleDuNom(canal))
        }
    }

    /** Messages entendus sur les canaux écoutés (appelé par `PostePilotage.recu`). */
    fun recu(messages: List<MessageRadio>) {
        val maintenant = System.currentTimeMillis()
        for (m in messages) {
            val canal = m.canalEcoute ?: continue
            if (canal == RadioCrise.CANAL_ANNONCES) {
                RadioCrise.lireAnnonce(m.texte)?.let { a -> _entendues.value = _entendues.value + (a.code to Entendue(a, maintenant)) }
            } else if (canal == app.posteHorsLigne.crise.value?.canal) {
                _fil.value = (_fil.value + (maintenant to m.texte)).takeLast(200)
            }
        }
    }

    /** Les crises proches à montrer : celles du serveur, puis les annonces entendues inconnues de lui. */
    fun liste(position: Pair<Double, Double>?): List<Proche> {
        val serveur = _proches.value
        val connus = serveur.mapNotNull { it.code }.toSet()
        val radio = _entendues.value.values.filter { it.annonce.code !in connus }.map { e ->
            val a = e.annonce
            Proche(null, a.nom, a.type, a.code, a.canal, a.lat, a.lon,
                   position?.let { RadioCrise.distanceKm(it.first, it.second, a.lat, a.lon) }, entendueMs = e.heureMs)
        }.sortedBy { it.distanceKm ?: Double.MAX_VALUE }
        return serveur + radio
    }

    /** En ligne : les crises ouvertes à moins de 50 km. Rend un message d'erreur, ou null. */
    suspend fun chercher(position: Pair<Double, Double>): String? {
        if (!enLigne) return "Pas de réseau : seules les annonces entendues sur la radio sont listées."
        val r = app.api.appelPilotage("GET", "crises/proximite/?lat=${position.first}&lon=${position.second}&rayon_km=50")
        val o = (r as? Reponse.Ok)?.valeur as? JsonObject ?: return "Le serveur n'a pas répondu."
        _proches.value = (o["crises"] as? JsonArray).orEmpty().mapNotNull { e ->
            val c = e.jsonObject
            Proche(c.s("id"), c.s("nom") ?: "Crise", c.s("type") ?: "", c.s("code_radio"), c.s("canal_meshcore"),
                   c.d("lat"), c.d("lon"), c.d("distance_km"), c["essai"]?.jsonPrimitive?.booleanOrNull == true)
        }
        (o["annonces_inconnues"] as? JsonArray).orEmpty().forEach { e ->
            val c = e.jsonObject
            val code = c.s("code") ?: return@forEach
            if (code !in _entendues.value) _entendues.value = _entendues.value + (code to Entendue(
                RadioCrise.Annonce(code, c.s("nom") ?: "Crise", c.s("type") ?: "", c.d("lat") ?: 0.0, c.d("lon") ?: 0.0, c.s("canal")),
                System.currentTimeMillis()))
        }
        return null
    }

    /** Rejoindre une crise : elle devient la crise du poste, son canal est écouté. */
    suspend fun rejoindre(p: Proche) {
        val id = p.id ?: (PosteHorsLigne.PREFIXE_RADIO + (p.code ?: return))
        app.posteHorsLigne.choisirCrise(PosteHorsLigne.CriseDuPoste(id, p.nom, code = p.code, canal = p.canal, type = p.type,
                                                                     lat = p.lat, lon = p.lon))
        _fil.value = emptyList()
        preparerEcoutes()
    }

    /**
     * Déclarer une crise depuis la tablette (03/12/2026), avec ou sans réseau : identifiant local,
     * code radio, canal `#ac-<dép>-crise-<commune>` ; annoncée tout de suite sur la radio
     * (annonce + marqueurs crise, CAI, CRM). Avec du réseau, elle est aussitôt créée sur le
     * serveur ; sinon au retour de la data (créée, ou fondue dans une crise voisine).
     */
    suspend fun declarer(commune: String, nom: String, type: String, position: Pair<Double, Double>,
                         cai: RadioCrise.Lieu?, crm: RadioCrise.Lieu?): String? {
        val code = RadioCrise.nouveauCode()
        val ville = commune.trim().take(40)
        val canal = RadioCrise.canalDeCrise(departement(), ville.ifEmpty { nom })
        val libelle = nom.trim().ifEmpty { "$type $ville".trim() }.take(100).ifEmpty { "Crise" }
        val c = PosteHorsLigne.CriseDuPoste(PosteHorsLigne.PREFIXE_LOCALE + java.util.UUID.randomUUID(), libelle,
                                            code = code, canal = canal, type = type, lat = position.first, lon = position.second,
                                            commune = ville.ifEmpty { null }, caiLat = cai?.lat, caiLon = cai?.lon,
                                            crmLat = crm?.lat, crmLon = crm?.lon)
        app.posteHorsLigne.choisirCrise(c)
        app.posteHorsLigne.ecrire("Crise déclarée sur la tablette : ${c.nom}" + (c.commune?.let { ", commune $it" } ?: "") +
                                  " ($code), canal radio $canal.", origine = "poste")
        cai?.let { app.posteHorsLigne.ecrire("CAI ouvert : ${coord(it)}.", origine = "poste") }
        crm?.let { app.posteHorsLigne.ecrire("CRM ouvert : ${coord(it)}.", origine = "poste") }
        _fil.value = emptyList()
        preparerEcoutes()
        val erreur = annoncer()
        if (enLigne) rattacher()?.let { return listOfNotNull(erreur, "Serveur : $it").joinToString(" ") }
        return erreur
    }

    private fun coord(l: RadioCrise.Lieu) = "%.5f, %.5f".format(java.util.Locale.ROOT, l.lat, l.lon)

    /** Annonce la crise du poste sur #ac-crises, puis ses marqueurs (crise, CAI, CRM) sur
     * #ac-crises et sur son canal. Rend une erreur, ou null. */
    suspend fun annoncer(): String? {
        val c = app.posteHorsLigne.crise.value ?: return "Aucune crise sur ce poste."
        val code = c.code ?: return "Cette crise n'a pas de code radio : elle est annoncée par les passerelles."
        val texte = RadioCrise.texteAnnonce(RadioCrise.Annonce(code, c.nom, c.type ?: "Crise", c.lat ?: 0.0, c.lon ?: 0.0, c.canal))
        if (!emettre(RadioCrise.CANAL_ANNONCES, texte)) return "La radio MeshCore n'a pas émis l'annonce (radio absente ?)."
        val lat = c.lat ?: return null
        val lon = c.lon ?: return null
        val marqueurs = RadioCrise.marqueursDeDeclaration(code, c.commune ?: c.nom, RadioCrise.Lieu(lat, lon),
            c.caiLat?.let { a -> c.caiLon?.let { RadioCrise.Lieu(a, it) } },
            c.crmLat?.let { a -> c.crmLon?.let { RadioCrise.Lieu(a, it) } })
        var rates = 0
        for (canal in listOfNotNull(RadioCrise.CANAL_ANNONCES, c.canal)) for (m in marqueurs) {
            // Un paquet à la fois sur l'air : sinon les répéteurs en perdent.
            kotlinx.coroutines.delay(ESPACEMENT_MS)
            if (!emettre(canal, m)) rates++
        }
        return if (rates == 0) null else "$rates marqueur(s) non émis par la radio."
    }

    /** Écrit sur le canal de la crise du poste, sans emplacement. */
    suspend fun ecrireSurLeCanal(texte: String): Boolean {
        val canal = app.posteHorsLigne.crise.value?.canal ?: return false
        val ok = emettre(canal, texte)
        if (ok) {
            _fil.value = (_fil.value + (System.currentTimeMillis() to "Moi : $texte")).takeLast(200)
            app.postePilotage.emis("sur « $canal »", texte)
        }
        return ok
    }

    private suspend fun emettre(canal: String, texte: String): Boolean {
        val (liaison, p) = piloteMeshCore() ?: return false
        val trame = p.envoyerSurCanalBrut(cleDuNom(canal), app.radio.texteSelonLaZone(texte), System.currentTimeMillis() / 1000, chiffre)
            ?: return false
        return liaison.envoyerAdmin(listOf(trame))
    }

    /** Le département pour nommer un canal : celui d'un canal « #ac-XX-… » de la radio, sinon « fr ». */
    private fun departement(): String {
        val p = piloteMeshCore()?.second ?: return "fr"
        return p.canaux.firstNotNullOfOrNull { Regex("^#ac-([0-9a-z]{2,3})-").find(it.nom.lowercase())?.groupValues?.get(1) } ?: "fr"
    }

    /**
     * Au retour du réseau : rattache la crise locale ou entendue à celle du serveur. `fusionnerAvec` :
     * id d'une crise voisine choisie par la cellule (sinon création, ou crise retrouvée par son
     * code). Rend une erreur, ou null.
     */
    suspend fun rattacher(fusionnerAvec: String? = null): String? {
        val c = app.posteHorsLigne.crise.value?.takeIf { it.aRattacher } ?: return null
        if (!enLigne) return "Pas de réseau."
        val corps = buildJsonObject {
            put("cle_client", c.id)
            c.code?.let { put("code_radio", it) }
            if (fusionnerAvec != null) put("fusionner_avec", fusionnerAvec)
            else if (c.id.startsWith(PosteHorsLigne.PREFIXE_LOCALE)) {
                put("nom", c.nom); put("type", typeServeur(c.type)); put("lat", c.lat ?: 0.0); put("lon", c.lon ?: 0.0)
            }
        }
        val r = app.api.appelPilotage("POST", "crises/rattacher/", corps)
        val o = (r as? Reponse.Ok)?.valeur as? JsonObject
            ?: return (r as? Reponse.Refus)?.message ?: "Le serveur n'a pas pris le rattachement."
        val id = o.s("id") ?: return "Réponse du serveur illisible."
        val n = app.posteHorsLigne.rattacher(c.id, id, o.s("nom") ?: c.nom)
        // La déclaration (commune, CAI, CRM) reste attachée : « Annoncer » la réémet.
        app.posteHorsLigne.choisirCrise(c.copy(id = id, nom = o.s("nom") ?: c.nom, code = o.s("code_radio") ?: c.code,
                                               canal = o.s("canal_meshcore") ?: c.canal))
        app.posteHorsLigne.ecrire("Crise rattachée au serveur : $n entrée(s) de main courante remises avec leur heure.", origine = "poste")
        preparerEcoutes()
        return null
    }

    private fun typeServeur(type: String?): String = TYPES.firstOrNull { (code, libelle) ->
        type.equals(code, ignoreCase = true) || type.equals(libelle, ignoreCase = true) }?.first ?: "AUTRE"

    companion object {
        const val ESPACEMENT_MS = 2500L
        /** Les types de crise du serveur (core.models.TypeCrise) : code → libellé annoncé. */
        val TYPES = listOf("INONDATION" to "Inondation", "INCENDIE" to "Incendie", "ACCIDENT" to "Accident",
                           "CATASTROPHE_NATURELLE" to "Catastrophe naturelle", "AUTRE" to "Autre")
    }

    private fun JsonObject.s(cle: String) = this[cle]?.jsonPrimitive?.contentOrNull
    private fun JsonObject.d(cle: String) = this[cle]?.jsonPrimitive?.doubleOrNull
}
