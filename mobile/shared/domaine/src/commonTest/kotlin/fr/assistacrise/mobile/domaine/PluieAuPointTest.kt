package fr.assistacrise.mobile.domaine

import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class PluieAuPointTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val heure = { iso: String -> iso.substring(11, 16) }
    private fun veille(p: String) = json.decodeFromString(VeilleTerrain.serializer(), """{"zones":[],"precipitations":$p}""").precipitations!!

    @Test
    fun lesDeuxReponsesSontSeparees() {
        val p = veille("""{"autour_de":"votre position","latitude":44.8,"longitude":-0.6,
            "radar":{"heure":"2026-12-28T14:05:00Z","intensite_mmh":0.0,"en_cours":false,
              "estimation":{"cumul_mm":0.3,"max_mmh":0.8,"premiere_pluie":"2026-12-28T14:35:00Z","jusqua":"2026-12-28T15:05:00Z"}},
            "meteo_france":{"calcul":"2026-12-28T14:00:00Z","premiere_pluie":"2026-12-28T14:45:00Z","jusqua":"2026-12-28T17:00:00Z"}}""")
        assertEquals("Précipitations à votre position", p.titre)
        assertEquals("Radar (nos estimations) : pluie faible à partir de 14:35, 0,3 mm d'ici 15:05", p.ligneRadar(heure))
        assertEquals("Prévision Météo-France : pluie prévue vers 14:45", p.lignePrevision(heure))
        assertEquals("Image de 14:05 · calcul de 14:00", p.heures(heure))
    }

    @Test
    fun lesCumulsTombesEtAttendus() {
        val p = veille("""{"cumuls":{"tombe":{"heure":"2027-01-01T12:30:00Z","mm":{"1h":0.1,"3h":0.1,"24h":2.6}},
            "attendu":[{"heures":6,"debut":"x","fin":"2027-01-01T18:00:00Z","mm":0.0,"max_autour_mm":0.5},
                       {"heures":24,"debut":"x","fin":"2027-01-02T12:00:00Z","mm":17.0,"max_autour_mm":20.0}]}}""")
        assertEquals("Cumuls : 2,6 mm tombés en 24 h (radar) · 17 mm attendus d'ici 12:00 (Météo-France)", p.ligneCumuls(heure))
        assertEquals("Cumuls : pluie tombée indisponible · pluie attendue indisponible", PluieAuPoint(cumuls = CumulsAuPoint()).ligneCumuls(heure))
        assertNull(PluieAuPoint().ligneCumuls(heure))
    }

    @Test
    fun auSecEtEnCours() {
        val e = EstimationAuPoint(jusqua = "2026-12-28T15:05:00Z")
        assertEquals("Radar (nos estimations) : pas de pluie d'ici 15:05", PluieAuPoint(radar = RadarAuPoint(estimation = e)).ligneRadar(heure))
        assertEquals("Radar (nos estimations) : pluie en cours, 2 mm d'ici 15:05",
            PluieAuPoint(radar = RadarAuPoint(intensiteMmh = 5.0, enCours = true, estimation = e.copy(cumulMm = 2.0))).ligneRadar(heure))
    }

    @Test
    fun indisponibleNEstPasPasDePluie() {
        val p = veille("""{"autour_de":"Crue de la Loire","radar":null,"meteo_france":null}""")
        assertEquals("Précipitations · Crue de la Loire", p.titre)
        assertEquals("Radar : indisponible à cet endroit", p.ligneRadar(heure))
        assertEquals("Prévision Météo-France : indisponible à cet endroit", p.lignePrevision(heure))
        assertEquals("", p.heures(heure))
        // Un serveur plus ancien ne rend rien : la rubrique ne s'affiche pas.
        assertNull(json.decodeFromString(VeilleTerrain.serializer(), """{"zones":[]}""").precipitations)
    }
}
