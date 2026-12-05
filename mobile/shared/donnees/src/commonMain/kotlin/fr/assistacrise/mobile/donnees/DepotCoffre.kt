package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull

/**
 * Le coffre où l'APK pilotage garde le plan de SA collectivité (04/12/2026, côté serveur
 * core/coffre_collectivite.py). L'appareil le chiffre de sorte que n'importe qui puisse y ÉCRIRE
 * (la synchro tourne sans la personne), mais que seule la personne puisse le LIRE (code ou
 * empreinte) : voir CoffreCollectivite côté Android.
 */
interface CoffreChiffre {
    /** Disponible sur cet appareil (un verrouillage d'écran existe) ? */
    fun possible(): Boolean
    suspend fun ecrire(contenu: String)
    suspend fun present(): Boolean
    /** Les fichiers, puis la clé : une copie faite avant reste illisible. */
    suspend fun effacer()
}

/**
 * Synchro, péremption et effacement du coffre. Logique pure (testée sans Android).
 *
 * - **Synchro** : la version connue part avec la demande ; « inchangé » repousse seulement
 *   l'échéance. Au plus une fois par `PERIODE_SYNCHRO`, sauf demande expresse.
 * - **Péremption** (90 jours sans contact, décision du 04/12/2026) : effacement au lancement,
 *   même sans réseau. L'heure retenue est la plus grande de la tablette et du serveur (déjà vue) :
 *   reculer l'horloge ne prolonge pas la vie du coffre.
 * - **Effacer** : ordre du serveur (tablette déclarée perdue), session refusée, déconnexion.
 *   Seul l'ordre du serveur est confirmé au serveur (et la confirmation attend le réseau).
 *
 * Les échéances et l'heure du serveur vivent dans le magasin général (`etat`) : elles servent
 * à décider d'effacer sans ouvrir le coffre.
 */
class DepotCoffre(
    private val coffre: CoffreChiffre,
    private val etat: Magasin,
    private val installation: suspend () -> String,
    private val horloge: () -> Long,
    private val demander: suspend (installation: String, version: String?) -> Reponse<JsonObject>,
    private val confirmer: suspend (installation: String) -> Reponse<Unit>,
) {
    @Serializable
    data class Etat(
        val version: String? = null,
        val genereLeMs: Long = 0,
        val expireLeMs: Long = 0,
        val serveurVuMs: Long = 0,
        val synchroMs: Long = 0,
        /** Effacé sur ordre du serveur, confirmation pas encore remise. */
        val confirmationAttendue: Boolean = false,
        /** La personne a effacé le plan de cette tablette : plus de synchro tant qu'elle ne le redemande pas. */
        val refuse: Boolean = false,
    ) {
        val present: Boolean get() = version != null
    }

    sealed class Resultat {
        data object AJour : Resultat()
        data object Inchange : Resultat()
        data object Remplace : Resultat()
        data object PasEncore : Resultat()
        data class Efface(val raison: String) : Resultat()
        data object Impossible : Resultat()
        data class Echec(val message: String) : Resultat()
    }

    private val json = Json { ignoreUnknownKeys = true }
    private val verrou = Mutex()
    private val _etat = MutableStateFlow(Etat())
    val etatCourant: StateFlow<Etat> = _etat

    suspend fun restaurer() {
        etat.lire(FICHIER_ETAT)?.let { t -> runCatching { json.decodeFromString(Etat.serializer(), t) }.getOrNull()?.let { _etat.value = it } }
        // Le coffre a disparu sans nous (clé perdue, réinstallation) : on oublie sa version.
        if (_etat.value.present && !coffre.present()) enregistrer(_etat.value.copy(version = null))
    }

    /** L'heure à retenir : jamais en deçà de la dernière heure du serveur déjà vue. */
    private fun maintenant(): Long = maxOf(horloge(), _etat.value.serveurVuMs)

    /** Au lancement, réseau ou pas. @return vrai si le coffre vient d'être effacé. */
    suspend fun verifierPeremption(): Boolean = verrou.withLock {
        val e = _etat.value
        if (!e.present || e.expireLeMs <= 0 || maintenant() < e.expireLeMs) return@withLock false
        effacerSansVerrou(confirmerAuServeur = false)
        true
    }

    suspend fun synchroniser(force: Boolean = false): Resultat = verrou.withLock {
        if (!coffre.possible()) return@withLock Resultat.Impossible
        val e = _etat.value
        val inst = installation()
        if (e.confirmationAttendue && confirmer(inst) is Reponse.Ok) enregistrer(e.copy(confirmationAttendue = false))
        if (e.refuse && !force) return@withLock Resultat.PasEncore
        if (!force && e.present && horloge() - e.synchroMs < PERIODE_SYNCHRO_MS && horloge() >= e.synchroMs) return@withLock Resultat.PasEncore
        when (val r = demander(inst, e.version.takeIf { e.present })) {
            is Reponse.Injoignable -> Resultat.Echec(r.message)
            is Reponse.Refus -> if (r.code == 401) {
                effacerSansVerrou(confirmerAuServeur = false)
                Resultat.Efface("session refusée")
            } else Resultat.Echec(r.message)
            is Reponse.Ok -> appliquer(r.valeur, inst)
        }
    }

    private suspend fun appliquer(o: JsonObject, inst: String): Resultat {
        if (o.bool("effacer")) {
            effacerSansVerrou(confirmerAuServeur = true, installationConnue = inst)
            return Resultat.Efface("tablette déclarée perdue")
        }
        val genere = o.long("genere_le_ms") ?: return Resultat.Echec("Réponse du serveur illisible.")
        val expire = o.long("expire_le_ms") ?: return Resultat.Echec("Réponse du serveur illisible.")
        val version = o.texte("version") ?: return Resultat.Echec("Réponse du serveur illisible.")
        val base = _etat.value.copy(refuse = false, genereLeMs = genere, expireLeMs = expire, serveurVuMs = maxOf(_etat.value.serveurVuMs, genere), synchroMs = horloge())
        if (o.bool("inchange") && base.present) {
            enregistrer(base)
            return Resultat.Inchange
        }
        // Le Keystore peut refuser la clé même quand un verrouillage est déclaré (04/12/2026,
        // « Secure lock screen must be enabled ») : on le dit, l'application ne tombe pas.
        try {
            coffre.ecrire(o.toString())
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            return Resultat.Impossible
        }
        enregistrer(base.copy(version = version))
        return Resultat.Remplace
    }

    /** Déconnexion ; `parLaPersonne` : « Effacer de cette tablette », qui arrête aussi la synchro. */
    suspend fun toutEffacer(parLaPersonne: Boolean = false) = verrou.withLock {
        effacerSansVerrou(confirmerAuServeur = false)
        if (parLaPersonne) enregistrer(_etat.value.copy(refuse = true))
    }

    /** Ordre du serveur reçu ailleurs (présentation de l'appareil). */
    suspend fun effacerSurOrdre() = verrou.withLock { effacerSansVerrou(confirmerAuServeur = true) }

    private suspend fun effacerSansVerrou(confirmerAuServeur: Boolean, installationConnue: String? = null) {
        coffre.effacer()
        var suite = Etat(serveurVuMs = _etat.value.serveurVuMs)
        if (confirmerAuServeur) {
            val inst = installationConnue ?: installation()
            if (confirmer(inst) !is Reponse.Ok) suite = suite.copy(confirmationAttendue = true)
        }
        enregistrer(suite)
    }

    private suspend fun enregistrer(e: Etat) {
        _etat.value = e
        etat.ecrire(FICHIER_ETAT, json.encodeToString(Etat.serializer(), e))
    }

    private fun JsonObject.bool(cle: String) = (this[cle] as? JsonPrimitive)?.booleanOrNull == true
    private fun JsonObject.long(cle: String) = (this[cle] as? JsonPrimitive)?.longOrNull
    private fun JsonObject.texte(cle: String) = (this[cle] as? JsonPrimitive)?.contentOrNull

    companion object {
        const val FICHIER_ETAT = "coffre-etat.json"
        const val PERIODE_SYNCHRO_MS = 6 * 3_600_000L
    }
}
