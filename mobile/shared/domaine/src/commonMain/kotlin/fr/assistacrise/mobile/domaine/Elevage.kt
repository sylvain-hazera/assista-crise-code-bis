package fr.assistacrise.mobile.domaine

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/*
 * Les animaux d'élevage (12/12/2026), côté intervenant : signaler ce qu'on voit sur le terrain
 * (troupeau dans un champ, animaux en liberté, morts, blessés) et faire avancer les voyages
 * confiés à mon équipe (chargé, en route, arrivé), têtes comptées au départ et à l'arrivée.
 * Le serveur : backend/core/views_elevage.py. Les listes ci-dessous doivent rester identiques
 * à celles de backend/core/models.py et messages_terrain.py.
 */

/** Les espèces, avec leur code radio (messages_terrain.CODE_ESPECE). */
enum class EspeceElevage(val libelle: String, val codeRadio: String) {
    EQUIDES("Équidés (chevaux, poneys, ânes)", "EQ"),
    BOVINS("Bovins", "BO"),
    OVINS("Ovins", "OV"),
    CAPRINS("Caprins", "CA"),
    PORCINS("Porcins", "PO"),
    VOLAILLES("Volailles", "VO"),
    LAPINS("Lapins", "LA"),
    CAMELIDES("Camélidés (lamas, alpagas)", "CM"),
    APICULTURE("Ruches", "AP"),
    COMPAGNIE("Chien, chat, petit animal", "CO"),
    AUTRES("Autres animaux", "AU"),
}

/** Ce qu'on signale, avec son code radio (messages_terrain.CODE_SIGNALEMENT_ANIMAUX). */
enum class TypeSignalementAnimaux(val libelle: String, val codeRadio: String) {
    TROUPEAU("Troupeau repéré dans un champ", "TR"),
    DIVAGANT("Animaux en liberté / échappés", "DV"),
    MORT("Animaux morts (enlèvement)", "MO"),
    BLESSE("Animaux blessés (soins)", "BL"),
}

enum class StatutTransfert(val libelle: String) {
    PREVU("Prévu"), CHARGE("Chargé"), EN_ROUTE("En route"), ARRIVE("Arrivé"), ANNULE("Annulé");

    /** L'étape d'après sur le terrain : chargé, puis en route, puis arrivé. */
    val suivante: StatutTransfert?
        get() = when (this) {
            PREVU -> CHARGE
            CHARGE -> EN_ROUTE
            EN_ROUTE -> ARRIVE
            else -> null
        }

    companion object {
        fun de(code: String?): StatutTransfert? = entries.firstOrNull { it.name == code }
    }
}

@Serializable
data class ChoixAnimaux(val code: String, val libelle: String)

@Serializable
data class EspeceReference(
    val code: String,
    val libelle: String,
    @SerialName("eau_litres_tete") val eauLitresTete: Double = 0.0,
    @SerialName("nourriture_kg_tete") val nourritureKgTete: Double = 0.0,
)

/** GET animaux/lots/reference/ : les listes de choix, gardées pour servir hors réseau. */
@Serializable
data class ReferenceAnimaux(
    val especes: List<EspeceReference> = emptyList(),
    val autonomies: List<ChoixAnimaux> = emptyList(),
    @SerialName("types_accueil") val typesAccueil: List<ChoixAnimaux> = emptyList(),
    @SerialName("types_signalement") val typesSignalement: List<ChoixAnimaux> = emptyList(),
    @SerialName("reponses_ordre") val reponsesOrdre: List<ChoixAnimaux> = emptyList(),
    @SerialName("niveaux_ordre") val niveauxOrdre: List<ChoixAnimaux> = emptyList(),
) {
    companion object {
        /** Avant la première lecture du serveur : les listes connues de cette version. */
        val PAR_DEFAUT = ReferenceAnimaux(
            especes = EspeceElevage.entries.map { EspeceReference(it.name, it.libelle) },
            typesSignalement = TypeSignalementAnimaux.entries.map { ChoixAnimaux(it.name, it.libelle) },
        )
    }
}

/** Un lot (troupeau), tel que le résume un transfert (`lot_resume`). */
@Serializable
data class LotAnimauxResume(
    val id: String,
    val espece: String = "",
    @SerialName("espece_libelle") val especeLibelle: String = "",
    @SerialName("nombre_tetes") val nombreTetes: Int = 0,
    val nom: String? = null,
    @SerialName("lieu_dit") val lieuDit: String? = null,
    val latitude: Double? = null,
    val longitude: Double? = null,
    @SerialName("detenteur_nom") val detenteurNom: String? = null,
    @SerialName("detenteur_telephone") val detenteurTelephone: String? = null,
    /** Livraisons seulement : l'élevage veut de l'eau potable (une citerne alimentaire). */
    @SerialName("eau_potable_requise") val eauPotableRequise: Boolean = false,
)

/** Un voyage d'une partie d'un lot (GET animaux/transferts/). */
@Serializable
data class TransfertAnimaux(
    val id: String,
    val lot: String = "",
    @SerialName("lot_resume") val lotResume: LotAnimauxResume? = null,
    val crise: String? = null,
    val sens: String = "ALLER",
    @SerialName("sens_libelle") val sensLibelle: String = "",
    @SerialName("tetes_prevues") val tetesPrevues: Int = 0,
    @SerialName("tetes_chargees") val tetesChargees: Int? = null,
    @SerialName("tetes_arrivees") val tetesArrivees: Int? = null,
    /** Chargées moins arrivées : plus de zéro, il manque des bêtes. */
    val ecart: Int? = null,
    val identifiants: String? = null,
    val accueil: String? = null,
    @SerialName("accueil_nom") val accueilNom: String? = null,
    @SerialName("destination_libre") val destinationLibre: String? = null,
    val equipe: String? = null,
    @SerialName("equipe_nom") val equipeNom: String? = null,
    val conducteur: String? = null,
    val vehicule: String? = null,
    val statut: String = "PREVU",
    @SerialName("statut_libelle") val statutLibelle: String = "",
    @SerialName("charge_le") val chargeLe: String? = null,
    @SerialName("remis_par") val remisPar: String? = null,
    @SerialName("arrive_le") val arriveLe: String? = null,
    @SerialName("recu_par") val recuPar: String? = null,
    val commentaire: String? = null,
    @SerialName("date_creation") val dateCreation: String? = null,
) {
    val statutConnu: StatutTransfert? get() = StatutTransfert.de(statut)

    /** Où vont les bêtes : le lieu d'accueil, ou la solution du détenteur. */
    val destination: String
        get() = accueilNom?.ifBlank { null } ?: destinationLibre?.ifBlank { null } ?: "Destination à préciser"
}

/** Une étape déclarée sur le téléphone (POST animaux/transferts/{id}/avancer/). */
@Serializable
data class AvancementTransfert(
    val statut: String,
    val tetes: Int? = null,
    /** « Remis par » au chargement, « reçu par » à l'arrivée. */
    val personne: String = "",
)

/** Un transfert à l'écran : celui du serveur, avec par-dessus les étapes encore en file. */
data class TransfertAffiche(val transfert: TransfertAnimaux, val nonConfirme: Boolean)

/** Applique une étape à un transfert, comme le serveur (core/elevage.avancer_transfert). */
fun appliquerAvancement(t: TransfertAnimaux, a: AvancementTransfert): TransfertAnimaux {
    val statut = StatutTransfert.de(a.statut) ?: return t
    var r = t.copy(statut = statut.name, statutLibelle = statut.libelle)
    if (statut == StatutTransfert.CHARGE || (statut == StatutTransfert.EN_ROUTE && t.tetesChargees == null)) {
        r = r.copy(tetesChargees = a.tetes ?: t.tetesPrevues, remisPar = a.personne.ifBlank { null } ?: t.remisPar)
    }
    if (statut == StatutTransfert.ARRIVE) {
        val chargees = r.tetesChargees ?: t.tetesPrevues
        r = r.copy(tetesChargees = chargees, tetesArrivees = a.tetes ?: chargees, recuPar = a.personne.ifBlank { null } ?: t.recuPar)
    }
    val ecart = if (r.tetesChargees != null && r.tetesArrivees != null) r.tetesChargees!! - r.tetesArrivees!! else 0
    return r.copy(ecart = ecart)
}

/**
 * Superpose aux transferts du serveur les étapes encore en file (la file garde l'ordre : chargé
 * puis en route puis arrivé). Ce qui est affiché ainsi est marqué « non confirmé ».
 */
fun superposerAvancements(transferts: List<TransfertAnimaux>, file: List<ActionEnAttente>, lire: (String) -> AvancementTransfert?): List<TransfertAffiche> {
    val enFile = file.filter { it.genre == ActionEnAttente.GENRE_AVANCEMENT_TRANSFERT && it.etat == EtatAction.EN_ATTENTE }
        .groupBy { it.cible }
    return transferts.map { t ->
        val etapes = enFile[t.id].orEmpty().mapNotNull { lire(it.charge) }
        if (etapes.isEmpty()) TransfertAffiche(t, nonConfirme = false)
        else TransfertAffiche(etapes.fold(t) { acc, a -> appliquerAvancement(acc, a) }, nonConfirme = true)
    }
}

/** Le signalement tel qu'il attend dans la file. `id` est tiré ici, pour la file seulement. */
@Serializable
data class SignalementAnimaux(
    val id: String,
    @SerialName("type_signalement") val type: String,
    val espece: String,
    val nombre: Int = 1,
    val latitude: Double,
    val longitude: Double,
    val commentaire: String = "",
    val crise: String? = null,
    /** La clé des octets de la photo, chiffrés sur ce téléphone. Ne part pas telle quelle. */
    @SerialName("_photo") val clePhoto: String? = null,
    /** Le code unique (6 hex) : le même par radio (étiquette ⚑ANI) et par les données. */
    @SerialName("identifiant_client") val identifiant: String = "",
    /** L'équipe dont le canal radio porte le signalement sans réseau. Ne part pas au serveur. */
    val equipe: String? = null,
) {
    /** Les champs du formulaire envoyé au serveur (multipart). */
    fun champs(): Map<String, String> = buildMap {
        put("type_signalement", type)
        put("espece", espece)
        put("nombre", nombre.toString())
        put("latitude", latitude.toString())
        put("longitude", longitude.toString())
        if (commentaire.isNotBlank()) put("commentaire", commentaire)
        crise?.let { put("crise", it) }
        if (identifiant.isNotBlank()) put("identifiant_client", identifiant)
    }
}

/** Ce qu'un intervenant déclare d'un troupeau trouvé sur le terrain (POST animaux/lots/). */
@Serializable
data class NouveauLotAnimaux(
    val espece: String,
    @SerialName("nombre_tetes") val nombreTetes: Int,
    val latitude: Double,
    val longitude: Double,
    val nom: String = "",
    val precisions: String = "",
    @SerialName("lieu_dit") val lieuDit: String = "",
    @SerialName("detenteur_nom") val detenteurNom: String = "",
    @SerialName("detenteur_telephone") val detenteurTelephone: String = "",
    val autonomie: String = "INCONNUE",
    @SerialName("declare_par") val declarePar: String = "TERRAIN",
    @SerialName("pour_autrui") val pourAutrui: Boolean = true,
)

/**
 * Le corps d'un message de terrain ANI, lu par le serveur (messages_terrain.lire_animaux) :
 * `DV·EQ 3 48.19000,-3.98000 quelques mots`. Type, espèce, nombre, position, note courte.
 */
object MessageAnimaux {
    const val NOTE_MAX = 30

    fun ecrire(type: TypeSignalementAnimaux, espece: EspeceElevage, nombre: Int?, latitude: Double?, longitude: Double?,
               note: String = ""): String {
        val morceaux = mutableListOf("${type.codeRadio}·${espece.codeRadio}")
        if (nombre != null && nombre > 0) morceaux += nombre.toString()
        if (latitude != null && longitude != null) morceaux += "${cinq(latitude)},${cinq(longitude)}"
        note.trim().take(NOTE_MAX).trimEnd().takeIf { it.isNotEmpty() }?.let { morceaux += it }
        return morceaux.joinToString(" ")
    }

    /** Cinq décimales, sans dépendre de la langue du téléphone. */
    private fun cinq(x: Double): String {
        val signe = if (x < 0) "-" else ""
        val v = kotlin.math.round(kotlin.math.abs(x) * 100000).toLong()
        return "$signe${v / 100000}.${(v % 100000).toString().padStart(5, '0')}"
    }
}

// ── Livraisons : les norias vers les élevages maintenus sur place (12/12/2026 soir) ─────────
// Cas réel : un élevage porcin pendant une tempête, groupe électrogène, gazole et eau potable
// apportés par rotations de camions-citernes.

enum class NatureLivraison(val libelle: String, val unite: String) {
    EAU("Eau", "L"),
    GAZOLE("Gazole (groupe électrogène)", "L"),
    FOURRAGE("Fourrage", "kg"),
    ALIMENT("Aliment", "kg"),
    GROUPE("Pose d'un groupe électrogène", ""),
    ;

    companion object {
        fun de(code: String?): NatureLivraison? = entries.firstOrNull { it.name == code }
    }
}

enum class StatutLivraison(val libelle: String) {
    PREVUE("Prévue"), EN_ROUTE("En route"), LIVREE("Livrée"), ANNULEE("Annulée");

    /** L'étape d'après sur le terrain : en route, puis livrée. */
    val suivante: StatutLivraison?
        get() = when (this) {
            PREVUE -> EN_ROUTE
            EN_ROUTE -> LIVREE
            else -> null
        }

    companion object {
        fun de(code: String?): StatutLivraison? = entries.firstOrNull { it.name == code }
    }
}

/** Une rotation de noria (GET animaux/livraisons/). Quantités en litres (eau, gazole) ou en kg. */
@Serializable
data class LivraisonAnimaux(
    val id: String,
    val lot: String = "",
    @SerialName("lot_resume") val lotResume: LotAnimauxResume? = null,
    val crise: String? = null,
    val nature: String = "",
    @SerialName("nature_libelle") val natureLibelle: String = "",
    val quantite: Double? = null,
    @SerialName("quantite_livree") val quantiteLivree: Double? = null,
    @SerialName("prevue_pour") val prevuePour: String? = null,
    val equipe: String? = null,
    @SerialName("equipe_nom") val equipeNom: String? = null,
    val conducteur: String? = null,
    val vehicule: String? = null,
    /** Où le camion se remplit. */
    val provenance: String? = null,
    val statut: String = "PREVUE",
    @SerialName("statut_libelle") val statutLibelle: String = "",
    @SerialName("parti_le") val partiLe: String? = null,
    @SerialName("livree_le") val livreeLe: String? = null,
    @SerialName("recu_par") val recuPar: String? = null,
    val commentaire: String? = null,
    @SerialName("date_creation") val dateCreation: String? = null,
) {
    val statutConnu: StatutLivraison? get() = StatutLivraison.de(statut)
    val natureConnue: NatureLivraison? get() = NatureLivraison.de(nature)

    /** « 8 000 L », « 500 kg », ou rien (pose d'un groupe, quantité non dite). */
    fun quantiteLisible(q: Double? = quantite): String? {
        val v = q ?: return null
        val nombre = if (v % 1.0 == 0.0) v.toLong().toString() else v.toString()
        return listOf(nombre, natureConnue?.unite.orEmpty()).filter { it.isNotEmpty() }.joinToString(" ")
    }
}

/** Une étape déclarée sur le téléphone (POST animaux/livraisons/{id}/avancer/). */
@Serializable
data class AvancementLivraison(
    val statut: String,
    /** La quantité livrée, à l'arrivée. */
    val quantite: Double? = null,
    /** « Reçu par », à la livraison. */
    val personne: String = "",
)

data class LivraisonAffichee(val livraison: LivraisonAnimaux, val nonConfirme: Boolean)

/** Applique une étape à une livraison, comme le serveur (core/elevage.avancer_livraison). */
fun appliquerAvancementLivraison(l: LivraisonAnimaux, a: AvancementLivraison): LivraisonAnimaux {
    val statut = StatutLivraison.de(a.statut) ?: return l
    var r = l.copy(statut = statut.name, statutLibelle = statut.libelle)
    if (statut == StatutLivraison.LIVREE) {
        r = r.copy(quantiteLivree = a.quantite ?: l.quantite, recuPar = a.personne.ifBlank { null } ?: l.recuPar)
    }
    return r
}

/** Superpose aux livraisons du serveur les étapes encore en file, marquées « non confirmées ». */
fun superposerLivraisons(livraisons: List<LivraisonAnimaux>, file: List<ActionEnAttente>,
                         lire: (String) -> AvancementLivraison?): List<LivraisonAffichee> {
    val enFile = file.filter { it.genre == ActionEnAttente.GENRE_AVANCEMENT_LIVRAISON && it.etat == EtatAction.EN_ATTENTE }
        .groupBy { it.cible }
    return livraisons.map { l ->
        val etapes = enFile[l.id].orEmpty().mapNotNull { lire(it.charge) }
        if (etapes.isEmpty()) LivraisonAffichee(l, nonConfirme = false)
        else LivraisonAffichee(etapes.fold(l) { acc, a -> appliquerAvancementLivraison(acc, a) }, nonConfirme = true)
    }
}
