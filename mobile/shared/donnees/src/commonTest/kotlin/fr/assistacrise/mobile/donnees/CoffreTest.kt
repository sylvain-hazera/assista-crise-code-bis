package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Coffre de la collectivité dans l'APK pilotage (04/12/2026) : synchro, péremption, effacement. */
class CoffreTest {

    private class FauxCoffre(var possible: Boolean = true) : CoffreChiffre {
        var contenu: String? = null
        var effacements = 0
        var refuseLaCle = false
        override fun possible() = possible
        override suspend fun ecrire(contenu: String) {
            if (refuseLaCle) throw IllegalStateException("Secure lock screen must be enabled to create keys requiring user authentication")
            this.contenu = contenu
        }
        override suspend fun present() = contenu != null
        override suspend fun effacer() { contenu = null; effacements++ }
    }

    private val jour = 86_400_000L
    private val t0 = 1_780_000_000_000L

    private inner class Banc {
        val coffre = FauxCoffre()
        val etat = MagasinEnMemoire()
        var maintenant = t0
        val reponses = ArrayDeque<Reponse<JsonObject>>()
        val versionsDemandees = mutableListOf<String?>()
        var confirmations = 0
        var confirmationReussit = true
        val depot = DepotCoffre(coffre, etat, { "installation-de-test-0001" }, { maintenant },
            demander = { _, v -> versionsDemandees += v; reponses.removeFirst() },
            confirmer = { confirmations++; if (confirmationReussit) Reponse.Ok(Unit) else Reponse.Injoignable("pas de réseau") })
    }

    private fun contenu(version: String, genere: Long) = Reponse.Ok(buildJsonObject {
        put("version", version); put("genere_le_ms", genere); put("expire_le_ms", genere + 90 * jour)
        put("institution", buildJsonObject { put("nom", "Mairie") })
    })

    private fun inchange(version: String, genere: Long) = Reponse.Ok(buildJsonObject {
        put("inchange", true); put("version", version); put("genere_le_ms", genere); put("expire_le_ms", genere + 90 * jour)
    })

    @Test
    fun cle_refusee_par_le_keystore_sans_planter() = runTest {
        val b = Banc()
        b.coffre.refuseLaCle = true
        b.reponses += contenu("v1", t0)
        assertEquals(DepotCoffre.Resultat.Impossible, b.depot.synchroniser())
        assertEquals(null, b.coffre.contenu)
        assertEquals(null, b.depot.etatCourant.value.version)
    }

    @Test
    fun telecharge_puis_inchange_repousse_l_echeance() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        assertEquals(DepotCoffre.Resultat.Remplace, b.depot.synchroniser())
        assertTrue(b.coffre.contenu!!.contains("Mairie"))
        b.maintenant += 7 * 3_600_000L
        b.reponses += inchange("v1", b.maintenant)
        assertEquals(DepotCoffre.Resultat.Inchange, b.depot.synchroniser())
        assertEquals(listOf(null, "v1"), b.versionsDemandees)
        assertEquals(b.maintenant + 90 * jour, b.depot.etatCourant.value.expireLeMs)
    }

    @Test
    fun pas_plus_d_une_synchro_toutes_les_six_heures_sauf_demande() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        b.maintenant += 3_600_000L
        assertEquals(DepotCoffre.Resultat.PasEncore, b.depot.synchroniser())
        b.reponses += inchange("v1", b.maintenant)
        assertEquals(DepotCoffre.Resultat.Inchange, b.depot.synchroniser(force = true))
    }

    @Test
    fun perime_apres_90_jours_sans_contact_meme_hors_ligne() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        b.maintenant = t0 + 89 * jour
        assertFalse(b.depot.verifierPeremption())
        b.maintenant = t0 + 90 * jour + 1
        assertTrue(b.depot.verifierPeremption())
        assertNull(b.coffre.contenu)
        assertFalse(b.depot.etatCourant.value.present)
        assertEquals(0, b.confirmations)
    }

    @Test
    fun reculer_l_horloge_ne_prolonge_pas_le_coffre() = runTest {
        val b = Banc()
        // Le serveur a déjà dit qu'il était t0 + 30 jours ; la tablette prétend ensuite l'an passé.
        b.reponses += contenu("v1", t0 + 30 * jour)
        b.maintenant = t0 + 30 * jour
        b.depot.synchroniser()
        b.maintenant = t0 - 365 * jour
        assertFalse(b.depot.verifierPeremption())
        b.maintenant = t0 + 120 * jour + 1
        assertTrue(b.depot.verifierPeremption())
    }

    @Test
    fun ordre_du_serveur_efface_et_confirme_plus_tard_sans_reseau() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        b.confirmationReussit = false
        b.reponses += Reponse.Ok(buildJsonObject { put("effacer", true) })
        assertTrue(b.depot.synchroniser(force = true) is DepotCoffre.Resultat.Efface)
        assertNull(b.coffre.contenu)
        assertTrue(b.depot.etatCourant.value.confirmationAttendue)
        b.confirmationReussit = true
        b.reponses += Reponse.Ok(buildJsonObject { put("effacer", true) })
        b.depot.synchroniser(force = true)
        assertFalse(b.depot.etatCourant.value.confirmationAttendue)
    }

    @Test
    fun session_refusee_efface_sans_confirmer() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        b.reponses += Reponse.Refus(401, "Session expirée")
        assertTrue(b.depot.synchroniser(force = true) is DepotCoffre.Resultat.Efface)
        assertNull(b.coffre.contenu)
        assertEquals(0, b.confirmations)
    }

    @Test
    fun effacer_par_la_personne_arrete_la_synchro_jusqu_a_nouvelle_demande() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        b.depot.toutEffacer(parLaPersonne = true)
        b.maintenant += 7 * 3_600_000L
        assertEquals(DepotCoffre.Resultat.PasEncore, b.depot.synchroniser())
        b.reponses += contenu("v2", b.maintenant)
        assertEquals(DepotCoffre.Resultat.Remplace, b.depot.synchroniser(force = true))
        assertFalse(b.depot.etatCourant.value.refuse)
    }

    @Test
    fun sans_verrouillage_d_ecran_pas_de_coffre() = runTest {
        val b = Banc()
        b.coffre.possible = false
        assertEquals(DepotCoffre.Resultat.Impossible, b.depot.synchroniser())
        assertTrue(b.versionsDemandees.isEmpty())
    }

    @Test
    fun l_etat_survit_au_redemarrage() = runTest {
        val b = Banc()
        b.reponses += contenu("v1", t0)
        b.depot.synchroniser()
        val relu = DepotCoffre(b.coffre, b.etat, { "x" }, { b.maintenant }, { _, _ -> error("pas d'appel") }, { Reponse.Ok(Unit) })
        relu.restaurer()
        assertEquals("v1", relu.etatCourant.value.version)
        // Coffre disparu (clé perdue) : la version est oubliée, la prochaine synchro retélécharge.
        b.coffre.contenu = null
        relu.restaurer()
        assertNull(relu.etatCourant.value.version)
    }
}
