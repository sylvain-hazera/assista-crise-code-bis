package fr.assistacrise.mobile.domaine

import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ParcRadioTest {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    @Test
    fun le_qr_d_une_radio_ouvre_sa_fiche() {
        assertEquals("0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0",
            radioDepuisQr("https://www.assista-crise.fr/terrain/materiel-radio/0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"))
        assertNull(radioDepuisQr("https://www.assista-crise.fr/terrain/local/0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"))
    }

    @Test
    fun mes_radios_se_lisent_et_se_resument() {
        val d = json.decodeFromString(MesRadios.serializer(), """
            {"radios": [{"id": "r1", "designation": "Portable 1", "radio_genre_libelle": "Portable", "plan_nom": "Plan DPS",
              "plan_version": 3, "a_jour": false, "est_radio": true, "equipe_nom": "Alpha",
              "en_sortie": {"reference": "S-2026-0001", "destinataire": "Équipe Alpha", "en_retard": true}}],
             "plans": [{"id": "p1", "nom": "Plan DPS", "version": 3, "mesh": {"meshtastic": {"region": "EU_868", "preset": "LONG_FAST", "slot": null}},
              "canaux": [{"position": 1, "nom": "PMR 3", "famille": "PMR446", "frequence": "446.03125", "canal": 3, "mode": "NFM", "tonalite_tx": "88.5"},
                         {"position": 2, "famille": "DMR", "frequence": "439.00000", "mode": "DMR", "dmr_couleur": 1, "dmr_slot": 2, "dmr_groupe": 9, "licence": true}]}],
             "avertissement_licence": ""}
        """.trimIndent())
        val r = d.radios.single()
        assertEquals("Plan DPS v3, à reprogrammer", r.etatPlan())
        assertEquals("Sortie S-2026-0001 : Équipe Alpha (retour dépassé)", r.ou())
        val (pmr, dmr) = d.plans.single().canaux
        assertEquals("PMR446 3", pmr.quoi())
        assertEquals("NFM · CTCSS 88.5", pmr.reglages())
        assertEquals("439.00000 MHz", dmr.quoi())
        assertEquals("DMR · CC1 TS2 TG9 · licence", dmr.reglages())
        assertEquals("EU_868", d.plans.single().mesh.meshtastic?.region)
    }
}
