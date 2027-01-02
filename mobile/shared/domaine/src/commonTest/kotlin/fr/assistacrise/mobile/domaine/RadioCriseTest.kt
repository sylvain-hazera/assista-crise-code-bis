package fr.assistacrise.mobile.domaine

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class RadioCriseTest {
    @Test fun referenceCommeLePont() {
        // Même calcul que bridge.cle_radio / core.accuses_radio.reference (vérifié en Python).
        assertEquals("cca5", RadioCrise.reference(1796295233L, "SH1: on arrive"))
        assertEquals(RadioCrise.reference(1L, "a: b"), RadioCrise.reference(1L, "a: b"))
        assertTrue(RadioCrise.reference(1L, "a: b") != RadioCrise.reference(2L, "a: b"))
    }

    @Test fun accuse() {
        assertEquals("✓ R-a3f2", RadioCrise.texteAccuse("a3f2"))
        assertEquals("SH1" to "a3f2", RadioCrise.lireAccuse("SH1: ✓ R-A3F2"))
        assertEquals(null to "a3f2", RadioCrise.lireAccuse("✓ R-a3f2"))
        assertNull(RadioCrise.lireAccuse("Reçu ✓ R-a3f2 merci"))
    }

    @Test fun annonceAllerRetour() {
        val a = RadioCrise.Annonce("C-ZZ99", "Feu de cuve", "Incendie", 44.8123, -0.5799, "#ac-33-crise-talence")
        val texte = RadioCrise.texteAnnonce(a)
        assertEquals("🆘 C-ZZ99 · Feu de cuve · Incendie · 44.81,-0.58 · #ac-33-crise-talence", texte)
        val lu = RadioCrise.lireAnnonce("TAB1: $texte")!!
        assertEquals("C-ZZ99", lu.code); assertEquals(44.81, lu.lat); assertEquals(-0.58, lu.lon)
        assertEquals("#ac-33-crise-talence", lu.canal)
        assertNull(RadioCrise.lireAnnonce("bonjour"))
    }

    @Test fun annonceDUnTerritoire() {
        val a = RadioCrise.Annonce("C-FNXS", "Tempête Éric", "Tempête", null, null, "#crisetempe2", "France métropolitaine")
        val texte = RadioCrise.texteAnnonce(a)
        assertEquals("🆘 C-FNXS · Tempête Éric · Tempête · France métropolitaine · #crisetempe2", texte)
        assertEquals(a, RadioCrise.lireAnnonce("Assista-Crise: $texte"))
        assertEquals("24 départements", RadioCrise.lireAnnonce("🆘 C-FNXS · Crue · Inondation · 24 départements")?.territoire)
        assertNull(RadioCrise.lireAnnonce("🆘 C-FNXS · Crue · Inondation · #crisecrue"))
    }

    @Test fun canalEtCode() {
        assertEquals("#ac-33-crise-talence", RadioCrise.canalDeCrise("33", "Talence"))
        assertEquals("#ac-33-crise-saint-medard-en-ja", RadioCrise.canalDeCrise("33", "Saint-Médard-en-Jalles"))
        assertTrue(Regex("C-[2-9A-Z]{4}").matches(RadioCrise.nouveauCode()))
        assertTrue(RadioCrise.distanceKm(44.80, -0.59, 44.81, -0.58) < 2.0)
    }

    @Test fun declarationEmetLesMarqueursCriseCaiCrm() {
        val m = RadioCrise.marqueursDeDeclaration("C-7K3Q", "Talence", RadioCrise.Lieu(44.80, -0.59),
                                                  cai = RadioCrise.Lieu(44.81, -0.60), crm = RadioCrise.Lieu(44.79, -0.58))
        assertEquals(3, m.size)
        val lus = m.map { MarqueursRadio.lire(it)!! }
        assertEquals(listOf(MarqueursRadio.CRISE, MarqueursRadio.CAI, MarqueursRadio.CRM), lus.map { it.emoji })
        assertEquals("Crise déclarée · Talence · C-7K3Q", lus[0].note)
        assertEquals(44.81, lus[1].latitude, 1e-6)
        assertEquals("CRM (regroupement des moyens)", MarqueursRadio.libelle(MarqueursRadio.CRM))
        assertEquals(1, RadioCrise.marqueursDeDeclaration("C-7K3Q", "Talence", RadioCrise.Lieu(44.8, -0.59)).size)
    }

    @Test fun lireUnLieu() {
        assertEquals(RadioCrise.Lieu(44.80512, -0.59), RadioCrise.lireLieu("44.80512, -0.59"))
        assertEquals(RadioCrise.Lieu(44.8, -0.5), RadioCrise.lireLieu("44,8 -0,5"))
        assertEquals(RadioCrise.Lieu(44.8, -0.5), RadioCrise.lireLieu("44.8,-0.5"))
        assertEquals(null, RadioCrise.lireLieu("Talence"))
        assertEquals(null, RadioCrise.lireLieu("144.8, 0"))
    }
    @Test fun etatsDeLaCriseEmisParLeCentral() {
        assertEquals(RadioCrise.EtatCrise(RadioCrise.Etat.CONFIRMEE, "C-7K3Q"), RadioCrise.lireEtat("✅ C-7K3Q confirmée"))
        assertEquals(RadioCrise.EtatCrise(RadioCrise.Etat.FUSIONNEE, "C-7K3Q", "C-2B9F", "#ac-33-crise-talence"),
                     RadioCrise.lireEtat("SH5: 🔀 C-7K3Q → C-2B9F · #ac-33-crise-talence"))
        assertEquals(RadioCrise.Etat.REJETEE, RadioCrise.lireEtat("❌ C-7K3Q rejetée")?.etat)
        assertEquals(RadioCrise.Etat.TERMINEE, RadioCrise.lireEtat("🏁 C-7K3Q terminée")?.etat)
        assertEquals(null, RadioCrise.lireEtat("S:✅:0:44.8,-0.5:axe libre"))
        assertEquals(null, RadioCrise.lireEtat("🔀 C-7K3Q rejetée"))
        assertTrue(RadioCrise.estCanalAnnonces("#ac-crises") && RadioCrise.estCanalAnnonces("AcCrises") && RadioCrise.estCanalAnnonces("fr_emcom"))
        assertTrue(!RadioCrise.estCanalAnnonces("#ac-33-cuves"))
    }
}
