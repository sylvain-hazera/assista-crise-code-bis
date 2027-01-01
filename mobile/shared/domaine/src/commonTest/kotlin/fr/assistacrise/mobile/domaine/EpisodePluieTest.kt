package fr.assistacrise.mobile.domaine

import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals

class EpisodePluieTest {
    private val e = Json { ignoreUnknownKeys = true }.decodeFromString(EpisodePluie.serializer(), """{"departement":"33","ma_commune":"33063",
        "departements":[{"code":"33","nom":"Gironde"}],"debut_prevision":"x","calcul":"x","heure_radar":"x","fins":{"24":"x"},
        "radar_depuis":"x","passe_48h_complet":false,"communes":[
        {"code":"33001","nom":"Peu","episodes":{"24":{"tombe_mm":5,"attendu_mm":10,"total_mm":15},"48":{"tombe_mm":5,"attendu_mm":null,"total_mm":null}}},
        {"code":"33251","nom":"Louchats","episodes":{"24":{"tombe_mm":36,"attendu_mm":141,"total_mm":177}}},
        {"code":"33063","nom":"Bordeaux","episodes":{"24":{"tombe_mm":0.4,"attendu_mm":0,"total_mm":0.4}}}]}""")

    @Test
    fun saCommuneDAbordPuisLesPlusTouchees() =
        assertEquals(listOf("Bordeaux", "Louchats", "Peu"), e.rangees("24").map { it.nom })

    @Test
    fun ceQuiManqueEstDit() {
        assertEquals(emptyList(), e.manques("24"))
        assertEquals(listOf("Pluie attendue indisponible sur 48 h.", "Les 48 heures passées sont incomplètes."), e.manques("48"))
        assertEquals(listOf("0,4", "0", "141", "ind."), listOf(0.4, 0.0, 141.2, null).map { PluieEpisode.texte(it) })
    }
}
