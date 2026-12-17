package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Le parc de véhicules de mes associations (16/12/2026, `vehicules/`) : l'état de
 * chacun et le contrôle avant départ, signé, point par point. L'étiquette QR collée dans la
 * cabine porte `…/terrain/vehicule/<id>` : le lecteur de l'application ouvre ce contrôle.
 */
@Serializable
data class EtatVehicule(val code: String = "DISPONIBLE", val libelle: String = "Disponible")

@Serializable
data class DernierControle(val date: String, val conforme: Boolean, @SerialName("signe_nom") val signeNom: String = "")

@Serializable
data class AnomaliesOuvertes(val total: Int = 0, val bloquantes: Int = 0)

@Serializable
data class AlerteVehicule(val niveau: String = "", val texte: String = "")

@Serializable
data class VehiculeParc(
    val id: String,
    val indicatif: String,
    @SerialName("modele_nom") val modele: String = "",
    val immatriculation: String = "",
    @SerialName("base_nom") val site: String? = null,
    val actif: Boolean = true,
    val etat: EtatVehicule = EtatVehicule(),
    @SerialName("dernier_controle") val dernierControle: DernierControle? = null,
    @SerialName("anomalies_ouvertes") val anomalies: AnomaliesOuvertes = AnomaliesOuvertes(),
    val alertes: List<AlerteVehicule> = emptyList(),
)

@Serializable
data class PointControle(
    val id: String,
    val section: String = "",
    val libelle: String,
    /** PRESENCE, ETAT, QUANTITE ou KILOMETRAGE. */
    val type: String = "PRESENCE",
    @SerialName("quantite_attendue") val quantiteAttendue: Int? = null,
    val bloquant: Boolean = false,
    /** Ce que le stock croit à bord, pour un point lié à un article. */
    @SerialName("a_bord") val aBord: Double? = null,
    /** Pour un point SCELLE : le numéro du scellé posé (null = aucun connu). */
    @SerialName("scelle_attendu") val scelleAttendu: String? = null,
    /** Ce que le stock sait des dates à bord : la première (AAAA-MM-JJ), et le nombre de périmés. */
    val peremption: String? = null,
    val perime: Int = 0,
)

@Serializable
data class FormulaireControle(
    val version: Int? = null,
    val points: List<PointControle> = emptyList(),
    @SerialName("signe_nom") val signeNom: String = "",
    val section: String = "",
)

/** Ma réponse sur un point : OK, ABSENT, DEFECTUEUX (le serveur déduit INSUFFISANT d'une quantité). */
data class ReponsePoint(val resultat: String = "OK", val quantite: Int? = null, val commentaire: String = "",
                        val photo: ByteArray? = null, val vu: Boolean = false, val scelle: String = "",
                        /** Point PEREMPTION : la date la plus proche vue sur les boîtes (AAAA-MM-JJ). */
                        val peremption: String = "")

@Serializable
data class BilanControle(val anomalies: Int = 0, val bloquantes: Int = 0,
                         /** Les articles dont le comptage a remis le stock de bord à jour. */
                         val recales: List<String> = emptyList())

@Serializable
data class LigneRearmement(
    val point: String,
    val designation: String,
    val unite: String = "",
    val manque: Int = 0,
    val disponible: Int? = null,
    val quantite: Int? = null,
)

@Serializable
data class Rearmement(
    @SerialName("depuis_nom") val depuis: String? = null,
    val lignes: List<LigneRearmement> = emptyList(),
)

@Serializable
data class BilanRearmement(val transfere: List<LigneRearmement> = emptyList(), val restant: List<LigneRearmement> = emptyList(),
                           /** Les périmés retirés du bord avant de réarmer. */
                           val retire: List<LigneRetiree> = emptyList())

@Serializable
data class LigneRetiree(val designation: String, val unite: String = "", val quantite: Double = 0.0)

/** « 2026-12-31 » -> « 31/12/2026 ». */
fun dateFr(iso: String?): String = iso?.take(10)?.split("-")?.takeIf { it.size == 3 }?.reversed()?.joinToString("/") ?: ""

/** Les zones du schéma du véhicule (comme sur le site). */
val ZONES_VEHICULE = listOf(
    "AVANT" to "Avant", "ARRIERE" to "Arrière", "GAUCHE" to "Côté gauche", "DROITE" to "Côté droit",
    "TOIT" to "Toit", "CABINE" to "Cabine", "CELLULE" to "Cellule, coffres", "MECANIQUE" to "Mécanique",
)

/** La section (un sac) d'une étiquette QR de sac, sinon "". */
fun sectionDepuisQr(texte: String): String =
    Regex("/terrain/vehicule/[0-9a-fA-F-]{36}\\?section=([^&#\\s]+)").find(texte)?.groupValues?.get(1)
        ?.let { decoderUrl(it) } ?: ""

private fun decoderUrl(texte: String): String {
    val octets = ArrayList<Byte>()
    var i = 0
    while (i < texte.length) {
        val c = texte[i]
        when {
            c == '%' && i + 2 < texte.length -> {
                texte.substring(i + 1, i + 3).toIntOrNull(16)?.let { octets.add(it.toByte()); i += 3; continue }
                octets.add(c.code.toByte()); i++
            }
            c == '+' -> { octets.add(' '.code.toByte()); i++ }
            else -> { c.toString().encodeToByteArray().forEach { octets.add(it) }; i++ }
        }
    }
    return octets.toByteArray().decodeToString()
}

/** Hygiène (désinfection) : un protocole et son échéance. */
@Serializable
data class EcheanceHygiene(val dernier: String? = null, val prochain: String? = null, val etat: String = "a_jour")

@Serializable
data class ProtocoleHygiene(
    val id: String, val libelle: String, @SerialName("tous_les_jours") val tousLesJours: Int? = null,
    val consignes: String = "", val echeance: EcheanceHygiene = EcheanceHygiene(),
)

@Serializable
data class Hygiene(val protocoles: List<ProtocoleHygiene> = emptyList(), @SerialName("signe_nom") val signeNom: String = "")

/** Une bouteille de gaz médical à bord. */
@Serializable
data class Bouteille(
    val id: String, val designation: String = "", val numero: String = "",
    @SerialName("gaz_libelle") val gaz: String = "", @SerialName("pression_bar") val pression: Int? = null,
    @SerialName("pression_min") val pressionMin: Int = 50, val basse: Boolean = false,
)

@Serializable
data class Bouteilles(@SerialName("a_bord") val aBord: List<Bouteille> = emptyList())

/** L'identifiant d'un véhicule dans le texte d'une étiquette QR, sinon null. */
fun vehiculeDepuisQr(texte: String): String? =
    Regex("/terrain/vehicule/([0-9a-fA-F-]{36})").find(texte)?.groupValues?.get(1)

/** L'identifiant d'un local dans le texte de son étiquette QR (17/12/2026), sinon null. */
fun localDepuisQr(texte: String): String? =
    Regex("/terrain/local/([0-9a-fA-F-]{36})").find(texte)?.groupValues?.get(1)

/** Une ligne de ce qu'il y a au local : la quantité arrive en nombre ou en texte selon le serveur. */
@Serializable
data class ArticleLocal(
    val article: String, val designation: String = "", val unite: String = "",
    val quantite: kotlinx.serialization.json.JsonPrimitive = kotlinx.serialization.json.JsonPrimitive(""),
) {
    /** « 12 », « 2,5 » : sans les zéros inutiles. */
    fun quantiteLisible(): String {
        val n = quantite.content.toDoubleOrNull() ?: return quantite.content
        return if (n == kotlin.math.floor(n)) n.toLong().toString() else n.toString().trimEnd('0').replace('.', ',')
    }
}

@Serializable
data class VehiculeDuLocal(val id: String, val indicatif: String = "")

/** Ce qu'ouvre le QR collé au local : son contenu et les véhicules qui y stationnent. */
@Serializable
data class ContenuLocal(
    val id: String, val nom: String = "", val institution: String = "",
    val articles: List<ArticleLocal> = emptyList(), val vehicules: List<VehiculeDuLocal> = emptyList(),
)
