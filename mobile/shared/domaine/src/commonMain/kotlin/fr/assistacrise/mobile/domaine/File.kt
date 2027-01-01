package fr.assistacrise.mobile.domaine

import kotlinx.serialization.Serializable

@Serializable
enum class EtatAction {
    /** Pas encore accusée par le serveur : sera retentée. */
    EN_ATTENTE,

    /** Le serveur a répondu non. Elle ne sera pas retentée, et reste visible jusqu'à ce que
     * la personne l'écarte : un refus qu'on efface en silence est un envoi qu'on croit fait. */
    REFUSEE,
}

/**
 * Un geste déclaré sur le téléphone et pas encore accusé par le serveur.
 *
 * `genre` et `charge` restent des chaînes : la file ne sait pas ce qu'elle transporte, et
 * c'est voulu — elle doit pouvoir relire après une mise à jour des actions écrites par la
 * version d'avant.
 */
@Serializable
data class ActionEnAttente(
    val id: String,
    val genre: String,
    val cible: String,
    val charge: String,
    val libelle: String,
    val creeLe: Long,
    val tentatives: Int = 0,
    val prochainEssai: Long = 0,
    val etat: EtatAction = EtatAction.EN_ATTENTE,
    val erreur: String? = null,
    /** Déjà parti par la radio, faute de réseau. Le serveur ne l'a pas encore : l'action
     * reste en file pour lui être remise, en lui disant de ne pas le rediffuser. */
    val radio: String? = null,
    /** Le serveur a accusé réception par radio (« ✓ A-ident », 12/12/2026), mais l'action reste
     * en file pour ce que la radio n'a pas porté (la photo d'un signalement d'animaux). */
    val accuseRadio: Boolean = false,
    /** Le compte qui a fait ce geste (22/12/2026) : une action ne part que sous ce compte-là.
     * `null` : écrite par une version qui ne le notait pas. */
    val compte: String? = null,
    /** Quand l'action est partie par la radio pour la première fois (ms), et combien de fois :
     * un message prioritaire resté sans accusé est réémis, voir [repetitionRadioDue]. */
    val radioLe: Long = 0,
    val emissionsRadio: Int = 0,
) {
    /** Le protocole (`MESHCORE`, `MESHTASTIC`) par lequel l'action est déjà partie, s'il y en a un. */
    val parRadio: Boolean get() = radio != null

    companion object {
        const val GENRE_STATUT_MISSION = "STATUT_MISSION"
        const val GENRE_MESSAGE_EQUIPE = "MESSAGE_EQUIPE"
        const val GENRE_POSITION = "POSITION"

        /** Un dépôt citoyen : `cible` est le chemin de l'API, `charge` le corps JSON. */
        const val GENRE_DEPOT = "DEPOT"

        /** Un commentaire de dossier : `cible` est le dossier, `charge` le texte. */
        const val GENRE_COMMENTAIRE = "COMMENTAIRE"

        /** « Il manque quelque chose » : `cible` est le dossier, `charge` une `SaisieBesoin` en JSON. */
        const val GENRE_BESOIN = "BESOIN"

        /** Intervention terminée : `cible` est le dossier. La collectivité garde la clôture. */
        const val GENRE_DOSSIER_TERMINE = "DOSSIER_TERMINE"

        /** Une photo de dossier : `cible` est le dossier, `charge` un `PhotoEnAttente` en JSON. */
        const val GENRE_PHOTO = "PHOTO"

        /** Un constat de dégâts fait à pied : `cible` est l'identifiant du constat (tiré ici),
         * `charge` le `Constat` en JSON. */
        const val GENRE_CONSTAT = "CONSTAT"

        /** Une photo prise pendant un constat : `cible` est le constat, `charge` un `PhotoEnAttente`.
         * Elle part après son constat (la file garde l'ordre) : le serveur la joint au bien. */
        const val GENRE_PHOTO_CONSTAT = "PHOTO_CONSTAT"

        /** Un message de terrain en un geste : `cible` est l'équipe (pour le canal radio),
         * `charge` un `MessageTerrainSortant` en JSON. */
        const val GENRE_MESSAGE_TERRAIN = "MESSAGE_TERRAIN"

        /** Un message que la radio de ce téléphone a entendu (canal de crise, ancien canal
         * d'équipe, EMCOM), remis au serveur au retour du réseau (23/11/2026) : rien ne se perd
         * hors de portée des passerelles. `charge` : le JSON attendu par `radio/entendus/`. */
        const val GENRE_ENTENDU_RADIO = "ENTENDU_RADIO"

        /** Un signalement de point d'eau incendie (24/11/2026) : `cible` est son identifiant
         * (tiré ici), `charge` le `SignalementPei` en JSON. */
        const val GENRE_SIGNALEMENT_PEI = "SIGNALEMENT_PEI"

        /** Une photo d'un signalement de point d'eau : `cible` est le signalement, `charge` un
         * `PhotoEnAttente`. Elle part après son signalement (la file garde l'ordre). */
        const val GENRE_PHOTO_SIGNALEMENT_PEI = "PHOTO_SIGNALEMENT_PEI"

        /** Circuit feu (24/11/2026) : l'état d'un point d'eau déclaré par le binôme. `cible` est
         * l'activation, `charge` `{"etat": "ACTIF", "observe_le": "…"}`. */
        const val GENRE_ETAT_POINT_EAU = "ETAT_POINT_EAU"

        /** Un signalement d'animaux d'élevage (12/12/2026) : `cible` est son identifiant (tiré
         * ici), `charge` le `SignalementAnimaux` en JSON ; sa photo attend chiffrée à part. */
        const val GENRE_SIGNALEMENT_ANIMAUX = "SIGNALEMENT_ANIMAUX"

        /** Une étape d'un transfert d'animaux (chargé, en route, arrivé) : `cible` est le
         * transfert, `charge` un `AvancementTransfert` en JSON. */
        const val GENRE_AVANCEMENT_TRANSFERT = "AVANCEMENT_TRANSFERT"

        /** Une étape d'une livraison de noria (en route, livrée) : `cible` est la livraison,
         * `charge` un `AvancementLivraison` en JSON. */
        const val GENRE_AVANCEMENT_LIVRAISON = "AVANCEMENT_LIVRAISON"
    }
}

/**
 * Le code unique d'un envoi étiqueté ⚑ (message de terrain, signalement d'animaux) : les six
 * hex que porte l'étiquette radio et que le serveur rend dans son accusé « ✓ A-ident ». Il
 * repart tel quel par les données (`identifiant_client`) : le serveur dédoublonne. Null pour
 * les autres actions.
 */
fun identifiantRadio(action: ActionEnAttente): String? {
    if (action.genre != ActionEnAttente.GENRE_MESSAGE_TERRAIN && action.genre != ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX) return null
    val objet = runCatching { kotlinx.serialization.json.Json.parseToJsonElement(action.charge) as? kotlinx.serialization.json.JsonObject }
        .getOrNull() ?: return null
    return (objet["identifiant_client"] as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.content?.ifBlank { null }
}

/** Après l'accusé radio du serveur, l'action reste-t-elle en file ? Oui pour un signalement
 * d'animaux avec photo : la radio n'a pas porté la photo, les données l'apporteront. */
fun resteApresAccuseRadio(action: ActionEnAttente): Boolean {
    if (action.genre != ActionEnAttente.GENRE_SIGNALEMENT_ANIMAUX) return false
    val objet = runCatching { kotlinx.serialization.json.Json.parseToJsonElement(action.charge) as? kotlinx.serialization.json.JsonObject }
        .getOrNull() ?: return false
    val photo = objet["_photo"] as? kotlinx.serialization.json.JsonPrimitive ?: return false
    return photo.isString && photo.content.isNotBlank()
}

/**
 * Rang d'envoi dans une vidange de la file (22/12/2026). Les messages de terrain d'abord : un
 * « Danger » n'attend pas derrière une photo. Les photos, lourdes, après tout ce qui est léger :
 * elles viennent toujours après le geste auquel elles se rattachent, déjà parti. Les messages
 * entendus par la radio en dernier. Dans un même rang, l'ordre de déclaration est gardé.
 */
fun rangDEnvoi(action: ActionEnAttente): Int = when (action.genre) {
    ActionEnAttente.GENRE_MESSAGE_TERRAIN -> 0
    ActionEnAttente.GENRE_PHOTO, ActionEnAttente.GENRE_PHOTO_CONSTAT, ActionEnAttente.GENRE_PHOTO_SIGNALEMENT_PEI -> 2
    ActionEnAttente.GENRE_ENTENDU_RADIO -> 3
    else -> 1
}

/** Un message de terrain prioritaire (danger, demande de premiers secours) ? */
fun estPrioritaire(action: ActionEnAttente): Boolean {
    if (action.genre != ActionEnAttente.GENRE_MESSAGE_TERRAIN) return false
    val objet = runCatching { kotlinx.serialization.json.Json.parseToJsonElement(action.charge) as? kotlinx.serialization.json.JsonObject }
        .getOrNull() ?: return false
    val type = (objet["type"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: return false
    return TypeMessageTerrain.entries.firstOrNull { it.name == type }?.prioritaire == true
}

/** Délais, depuis la première émission radio, des réémissions d'un message prioritaire que le
 * serveur n'a pas accusé : une trame LoRa unique se perd (collision, pas de relais à portée). */
val REPETITIONS_RADIO_MS = listOf(60_000L, 180_000L, 600_000L)

/**
 * Faut-il réémettre par radio cette action déjà partie une fois ? Oui pour un message
 * prioritaire, tant que le serveur ne l'a accusé ni par radio ni par les données (il est encore
 * en file), à 1, 3 puis 10 minutes de la première émission ; jamais au-delà.
 */
fun repetitionRadioDue(action: ActionEnAttente, maintenant: Long): Boolean {
    if (!action.parRadio || action.accuseRadio || action.radioLe <= 0 || !estPrioritaire(action)) return false
    val delai = REPETITIONS_RADIO_MS.getOrNull(action.emissionsRadio - 1) ?: return false
    return maintenant - action.radioLe >= delai
}

/** Superpose aux missions du serveur les changements de statut encore en file. */
fun superposerLaFile(missions: List<Mission>, file: List<ActionEnAttente>): List<MissionAffichee> {
    val derniers = file
        .filter { it.genre == ActionEnAttente.GENRE_STATUT_MISSION && it.etat == EtatAction.EN_ATTENTE }
        .associate { it.cible to it.charge }   // la dernière déclaration l'emporte
    return missions.map { mission ->
        val declare = derniers[mission.id]?.let { nom -> StatutMission.entries.firstOrNull { it.name == nom } }
        if (declare == null) MissionAffichee(mission, nonConfirme = false)
        else MissionAffichee(mission.copy(statut = declare), nonConfirme = true)
    }
}

/** État du lien, tel que le voit le reste de l'application (dossier § 4). */
enum class EtatLien { INTERNET, MESH, AUCUN }
