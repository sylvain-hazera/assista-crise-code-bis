package fr.assistacrise.mobile.donnees

import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class BasculeServeurTest {
    private val central = "https://www.assista-crise.fr"

    @Test fun uneAdresseLocaleSeulement() {
        assertEquals("http://192.168.1.20/", Serveur.adresseLocaleValide("192.168.1.20"))
        assertEquals("http://10.0.0.5:8080/", Serveur.adresseLocaleValide("http://10.0.0.5:8080/pilotage"))
        assertEquals("http://assista-crise.local/", Serveur.adresseLocaleValide("Assista-Crise.local"))
        assertNull(Serveur.adresseLocaleValide("8.8.8.8"))
        assertNull(Serveur.adresseLocaleValide("exemple.com"))
        assertNull(Serveur.adresseLocaleValide("300.1.1.1"))
    }

    /** Un serveur qui ne fait que s'annoncer sur le Wi-Fi n'est jamais adopté seul (22/12/2026). */
    @Test fun troisEchecsPuisLeSatelliteAnnonceEnMdnsDemandeLAccordEtRetourAuCentral() = runTest {
        val magasin = MagasinEnMemoire()
        val serveur = Serveur(magasin, central)
        val session = Session(magasin)
        var centralRepond = false
        val bascule = BasculeServeur(serveur, session,
            sonde = { url -> if (url.startsWith("http://192.168.1.20")) true else centralRepond },
            decouvrir = { listOf("http://192.168.1.20/" to "Sat Porge") })
        assertFalse(bascule.noter(false)); assertFalse(bascule.noter(false))
        assertTrue(bascule.noter(false))
        assertNull(bascule.chercherEtBasculer())
        assertEquals(BasculeServeur.Etat.A_CONFIRMER, bascule.etat.value)
        assertEquals("http://192.168.1.20/", bascule.proposition.value?.url)
        assertEquals("$central/api", serveur.urlApi())                       // rien n'a bougé sans accord
        assertEquals("Sat Porge", bascule.accepterLaProposition())
        assertEquals(BasculeServeur.Etat.SATELLITE, bascule.etat.value)
        assertEquals("http://192.168.1.20/api", serveur.urlApi())
        assertFalse(bascule.verifierRetour())
        centralRepond = true
        assertTrue(bascule.verifierRetour())
        assertEquals("$central/api", serveur.urlApi())
        // Accepté une fois : la bascule suivante vers lui se fait seule.
        centralRepond = false
        assertEquals("Sat Porge", bascule.chercherEtBasculer())
        assertEquals(BasculeServeur.Etat.SATELLITE, bascule.etat.value)
    }

    @Test fun unSatelliteInconnuRefuseLaisseSurLeCentral() = runTest {
        val magasin = MagasinEnMemoire()
        val serveur = Serveur(magasin, central)
        val bascule = BasculeServeur(serveur, Session(magasin), sonde = { it.startsWith("http://192.168.1.66") },
            decouvrir = { listOf("http://192.168.1.66/" to "Mairie") })
        assertNull(bascule.chercherEtBasculer())
        bascule.abandonner()
        assertEquals(BasculeServeur.Etat.CENTRAL, bascule.etat.value)
        assertNull(bascule.proposition.value)
        assertEquals("$central/api", serveur.urlApi())
    }

    @Test fun rienTrouveAlorsLAdresseEstDemandee() = runTest {
        val magasin = MagasinEnMemoire()
        val serveur = Serveur(magasin, central)
        val bascule = BasculeServeur(serveur, Session(magasin), sonde = { it == "http://192.168.1.30/" }, decouvrir = { emptyList() })
        assertNull(bascule.chercherEtBasculer())
        assertEquals(BasculeServeur.Etat.ADRESSE_DEMANDEE, bascule.etat.value)
        assertNotNull(bascule.essayerAdresse("8.8.8.8"))
        assertNotNull(bascule.essayerAdresse("192.168.1.99"))
        assertNull(bascule.essayerAdresse("192.168.1.30"))
        assertEquals(BasculeServeur.Etat.SATELLITE, bascule.etat.value)
        assertEquals("192.168.1.30", serveur.adresseSaisie())
    }

    @Test fun lesAdressesDonneesParLeCentralServentAussi() = runTest {
        val magasin = MagasinEnMemoire()
        val serveur = Serveur(magasin, central)
        serveur.retenirConnus(listOf(SatelliteConnu("s1", "Sat B", urls = listOf("http://assista-crise.local/", "http://192.168.1.40/"))))
        val bascule = BasculeServeur(serveur, Session(magasin), sonde = { it == "http://192.168.1.40/" }, decouvrir = { emptyList() })
        assertEquals("Sat B", bascule.chercherEtBasculer())
    }

    // ── La question ne revient pas sans cesse (02/01/2027) ─────────────────────────────────

    private class Essai(val magasin: MagasinEnMemoire = MagasinEnMemoire(), var wifi: String? = "w1", var satelliteRepond: Boolean = false) {
        val serveur = Serveur(magasin, "https://www.assista-crise.fr")
        var recherches = 0
        val bascule = BasculeServeur(serveur, Session(magasin), sonde = { satelliteRepond && it == "http://192.168.1.40/" },
            decouvrir = { recherches++; emptyList() }, reseauLocal = { wifi })

        suspend fun connaitreUnSatellite() = serveur.retenirConnus(listOf(SatelliteConnu("s1", "Sat B", urls = listOf("http://192.168.1.40/"))))
        suspend fun echecs(n: Int) = repeat(n) { if (bascule.noter(false)) bascule.chercherSansDeranger() }
        val etat get() = bascule.etat.value
    }

    @Test fun enQuatreGRienNEstDemandeNiCherche() = runTest {
        val e = Essai(wifi = null); e.connaitreUnSatellite()
        e.echecs(40)
        assertEquals(BasculeServeur.Etat.CENTRAL, e.etat); assertEquals(0, e.recherches)
    }

    @Test fun uneSeuleFoisParWifiPuisDeNouveauSurUnAutre() = runTest {
        val e = Essai(); e.connaitreUnSatellite()
        e.echecs(3)
        assertEquals(BasculeServeur.Etat.ADRESSE_DEMANDEE, e.etat)
        e.bascule.abandonner()
        e.echecs(60)
        assertEquals(BasculeServeur.Etat.CENTRAL, e.etat)
        // Application relancée sur le même Wi-Fi : toujours rien.
        val relancee = Essai(magasin = e.magasin); relancee.echecs(30)
        assertEquals(BasculeServeur.Etat.CENTRAL, relancee.etat)
        e.wifi = "w2"; e.echecs(10)
        assertEquals(BasculeServeur.Etat.ADRESSE_DEMANDEE, e.etat)
    }

    @Test fun apresUnVraiRetourDuCentralLaQuestionPeutRevenir() = runTest {
        val e = Essai(); e.connaitreUnSatellite()
        e.echecs(3); e.bascule.abandonner()
        e.bascule.noter(true); e.echecs(13)                                  // un seul « oui » : pas un retour
        assertEquals(BasculeServeur.Etat.CENTRAL, e.etat)
        repeat(BasculeServeur.SEUIL_RETOUR) { e.bascule.noter(true) }
        e.echecs(3)
        assertEquals(BasculeServeur.Etat.ADRESSE_DEMANDEE, e.etat)
    }

    @Test fun laFenetreSeFermeQuandLeCentralRepondSaufOuverteALaMain() = runTest {
        val e = Essai(); e.connaitreUnSatellite()
        e.echecs(3); e.bascule.noter(true)
        assertEquals(BasculeServeur.Etat.CENTRAL, e.etat)
        e.bascule.demanderAdresse(); e.bascule.noter(true)
        assertEquals(BasculeServeur.Etat.ADRESSE_DEMANDEE, e.etat)
    }

    @Test fun unSatelliteConnuQuiRevientEstRejointSansRienDemander() = runTest {
        val e = Essai(); e.connaitreUnSatellite()
        e.echecs(3); e.bascule.abandonner()
        e.satelliteRepond = true; e.echecs(10)
        assertEquals(BasculeServeur.Etat.SATELLITE, e.etat)
    }

    @Test fun sansAucunSatelliteConnuRienNEstDemande() = runTest {
        val e = Essai(); e.echecs(40)
        assertEquals(BasculeServeur.Etat.CENTRAL, e.etat); assertTrue(e.recherches > 0)
    }

    @Test fun unServeurRefuseNEstPlusPropose() = runTest {
        val magasin = MagasinEnMemoire()
        val bascule = BasculeServeur(Serveur(magasin, central), Session(magasin), sonde = { it == "http://192.168.1.66/" },
            decouvrir = { listOf("http://192.168.1.66/" to "Mairie") }, reseauLocal = { "w1" })
        repeat(3) { if (bascule.noter(false)) bascule.chercherSansDeranger() }
        assertEquals(BasculeServeur.Etat.A_CONFIRMER, bascule.etat.value)
        bascule.abandonner()
        repeat(40) { if (bascule.noter(false)) bascule.chercherSansDeranger() }
        assertEquals(BasculeServeur.Etat.CENTRAL, bascule.etat.value)
    }
}
