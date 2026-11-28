package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertEquals

/** Ce qu'est devenu un message radio envoyé (28/11/2026), comme les applications officielles. */
class EtatEnvoiRadioTest {
    private fun envoye(statut: StatutEnvoiRadio = StatutEnvoiRadio.PARTI, trajets: List<TrajetRadio> = emptyList(), idRadio: Long = 1,
                       raison: String? = null, essai: Int? = null) =
        MessageConversationRadio(true, "Moi", "ok", horodatage = 1_000, statut = statut, trajets = trajets, idRadio = idRadio,
            raison = raison, essai = essai, essais = essai?.let { 4 })

    @Test fun canalMeshCoreRelayeParDesRepeteurs() {
        val m = envoye(trajets = listOf(TrajetRadio(listOf("3f")), TrajetRadio(listOf("3f", "a1")), TrajetRadio(listOf("55", "a1"))))
        // Deux répéteurs distincts entendus (a1 deux fois : une seule fois compté).
        assertEquals("relayé par 2 répéteurs", m.etatEnvoi(2_000, canal = true, meshCore = true))
        assertEquals("relayé par 1 répéteur", envoye(trajets = listOf(TrajetRadio(listOf("3f")))).etatEnvoi(2_000, true, true))
        assertEquals("envoyé", envoye().etatEnvoi(10_000, true, true))
        assertEquals("envoyé · aucun relais entendu", envoye().etatEnvoi(40_000, true, true))
    }

    @Test fun meshtasticEtMessagesDirects() {
        assertEquals("relayé dans le réseau", envoye(StatutEnvoiRadio.RELAYE).etatEnvoi(0, canal = true, meshCore = false))
        assertEquals("envoyé · aucun voisin ne l'a retransmis (trois essais)",
            envoye(StatutEnvoiRadio.ECHEC, raison = "aucun voisin ne l'a retransmis (trois essais)").etatEnvoi(0, true, false))
        assertEquals("pas d'accusé, nouvel essai 2/4", envoye(StatutEnvoiRadio.NOUVEL_ESSAI, essai = 2).etatEnvoi(0, false, true))
        assertEquals("non remis : pas d'accusé de réception après 4 essais",
            envoye(StatutEnvoiRadio.ECHEC, raison = "pas d'accusé de réception après 4 essais").etatEnvoi(0, false, true))
        assertEquals("envoyé, accusé attendu", envoye().etatEnvoi(0, false, true))
        assertEquals("reçu ✓ en 1,2 s", envoye(StatutEnvoiRadio.RECU).copy(delaiMs = 1234).etatEnvoi(0, false, true))
    }
}

class DoublonsRadioTest {
    private fun recu(auteur: String, texte: String, heureS: Long = 0, id: Long = 0, relais: List<String> = emptyList()) =
        MessageConversationRadio(false, auteur, texte, 1_000, horodatageRadio = heureS, idRadio = id,
            trajets = if (relais.isEmpty()) emptyList() else listOf(TrajetRadio(relais)))

    @Test fun lesTramesRecuesDeuxFoisSontEcartees() {
        val liste = listOf(
            recu("Pi@comp", "Moi il a pris de la hauteur", heureS = 1763100000, relais = listOf("3f")),
            recu("Pi@comp", "Moi il a pris de la hauteur", heureS = 1763100000, relais = listOf("a1")),
            recu("Pi@comp", "Moi il a pris de la hauteur", heureS = 1763100099),        // renvoyé plus tard : un autre message
            recu("!0badcafe", "ok", id = 42), recu("!0badcafe", "ok", id = 42),
            MessageConversationRadio(true, "Moi", "ok", 2_000), MessageConversationRadio(true, "Moi", "ok", 2_000),
        )
        val propre = sansDoublons(liste)
        assertEquals(5, propre.size)
        assertEquals(listOf(listOf("3f"), listOf("a1")), propre[0].trajets.map { it.relais })
    }
}
