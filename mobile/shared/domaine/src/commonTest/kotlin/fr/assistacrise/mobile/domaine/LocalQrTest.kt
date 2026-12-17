package fr.assistacrise.mobile.domaine

import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** L'étiquette QR d'un local (17/12/2026) : l'application ouvre son contenu. */
class LocalQrTest {
    private val id = "0b6a3f9e-1c2d-4e5f-8a9b-0c1d2e3f4a5b"

    @Test
    fun lit_le_local_et_ne_le_confond_pas_avec_un_vehicule() {
        assertEquals(id, localDepuisQr("https://www.assista-crise.fr/terrain/local/$id"))
        assertNull(localDepuisQr("https://www.assista-crise.fr/terrain/vehicule/$id"))
        assertNull(vehiculeDepuisQr("https://www.assista-crise.fr/terrain/local/$id"))
    }

    @Test
    fun la_quantite_se_lit_en_nombre_comme_en_texte() {
        val json = Json { ignoreUnknownKeys = true }
        val l = json.decodeFromString(ContenuLocal.serializer(),
            """{"id":"$id","nom":"Garage","articles":[{"article":"a","designation":"Gants","unite":"paire","quantite":12.0},
               {"article":"b","designation":"Eau","unite":"L","quantite":"2.500"}],"vehicules":[{"id":"v","indicatif":"VPSP 1"}]}""")
        assertEquals("12", l.articles[0].quantiteLisible())
        assertEquals("2,5", l.articles[1].quantiteLisible())
        assertEquals("VPSP 1", l.vehicules[0].indicatif)
    }
}
