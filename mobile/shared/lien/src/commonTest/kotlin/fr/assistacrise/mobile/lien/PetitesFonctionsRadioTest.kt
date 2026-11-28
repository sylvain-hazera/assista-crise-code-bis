package fr.assistacrise.mobile.lien

import fr.assistacrise.mobile.lien.meshcore.AdminMeshCore
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import fr.assistacrise.mobile.lien.meshtastic.AdminMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.Ecrivain
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import fr.assistacrise.mobile.lien.meshtastic.lireChamps
import fr.assistacrise.mobile.lien.meshtastic.champ
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Les petites fonctions des applications officielles (28/11/2026), d'après les sources des
 * firmwares : MeshCore (companion_radio/MyMesh.cpp, BaseChatMesh.cpp, CayenneLPP 1.6.1) et
 * Meshtastic (mesh.proto, telemetry.proto, admin.proto, ReliableRouter.cpp, NodeDB.cpp).
 */
class PetitesFonctionsRadioTest {
    private val cle = "a1b2c3d4e5f60708" + "11".repeat(24)

    // ── MeshCore : messages directs ─────────────────────────────────────────────────────────

    @Test fun meshCoreReessaieSansAccuseEtFinitEnInondation() {
        var t = 1_000L
        val p = PiloteMeshCore { t }
        val premiere = p.envoyerDirect(cle, "rdv au pont", 1763100000, idLocal = 42)
        assertEquals(0, premiere[2].toInt())                                   // essai 0
        // MSG_SENT : route directe, code 0x11223344, délai estimé 4 s.
        p.recevoir("060044332211a00f0000".depuisHex())
        t += 5_000
        assertTrue(p.tic(t).accuses.isEmpty())                                 // pas encore : 4 s + 2 s de marge
        t += 2_000
        val r1 = p.tic(t)
        assertEquals(Accuse(42, StatutAccuse.ESSAI, tentative = 2, tentatives = 4), r1.accuses.single())
        assertEquals(1, r1.aEcrire.single()[2].toInt())                        // essai 1, même texte, même heure
        // Pas de MSG_SENT pour l'essai 1 : la liaison attend 15 s avant de conclure.
        t += 15_000
        val r2 = p.tic(t)
        assertEquals(3, r2.accuses.single().tentative)
        t += 15_000
        // Dernier essai : le chemin est oublié, puis le message repart (en inondation).
        val r3 = p.tic(t)
        assertEquals(2, r3.aEcrire.size)
        assertEquals(AdminMeshCore.Cmd.RESET_PATH, r3.aEcrire[0][0].toInt())
        assertEquals(3, r3.aEcrire[1][2].toInt())
        t += 15_000
        val fin = p.tic(t).accuses.single()
        assertEquals(StatutAccuse.ECHEC, fin.statut)
        assertTrue(fin.raison!!.contains("4 essais"))
        assertTrue(p.tic(t + 60_000).accuses.isEmpty())
    }

    @Test fun meshCoreUnAccuseTardifDUnEssaiPrecedentCompte() {
        var t = 0L
        val p = PiloteMeshCore { t }
        p.envoyerDirect(cle, "x", 1763100000, idLocal = 7)
        p.recevoir("06004433221100000000".depuisHex())                         // code 0x11223344, délai 0
        t = 6_000
        p.tic(t)                                                              // essai 2 parti
        // L'accusé du premier essai arrive enfin : reçu, et plus aucun essai.
        assertEquals(StatutAccuse.RECU, p.recevoir("8244332211d2040000".depuisHex()).accuses.single().statut)
        assertTrue(p.tic(t + 100_000).accuses.isEmpty())
    }

    // ── MeshCore : carnet, favoris, mises à jour en direct ──────────────────────────────────

    @Test fun meshCoreTientLeCarnetAJourEtSignaleQuIlEstPlein() {
        val p = PiloteMeshCore { 5_000L }
        p.recevoir(byteArrayOf(1))                                            // fin de lecture : prête
        // Un contact connu s'annonce de nouveau, ou son chemin change : on relit sa fiche.
        val relire = p.recevoir(byteArrayOf(0x81.toByte()) + cle.depuisHex()).aEcrire.single()
        assertEquals(OutilsMeshCore.Cmd.GET_CONTACT_BY_KEY, relire[0].toInt())
        assertEquals(cle, relire.copyOfRange(1, 33).enHex())
        assertEquals(1, p.recevoir(byteArrayOf(0x80.toByte()) + cle.depuisHex()).aEcrire.size)
        // Carnet plein, puis le plus ancien remplacé.
        p.recevoir(byteArrayOf(0x90.toByte()))
        assertTrue(p.avance.carnetPlein)
        assertTrue(p.avance.avertissement!!.first.contains("plein"))
        p.recevoir(byteArrayOf(0x8f.toByte()) + cle.depuisHex())
        assertTrue(p.avance.avertissement!!.first.contains("remplacé"))
    }

    @Test fun meshCoreFicheDeContactAllerRetour() {
        val c = AdminMeshCore.Contact(cle, 2, 0, 2, "Relais Haillan", 1763100000, 44.85, -0.66, byteArrayOf(0x3f, 0xa1.toByte()), 1)
        val trame = OutilsMeshCore.ecrireContact(c, OutilsMeshCore.FAVORI)
        assertEquals(144, trame.size)
        val relu = AdminMeshCore.lireContact(trame.copyOf().also { it[0] = AdminMeshCore.Rep.CONTACT.toByte() })!!
        assertEquals(c.copy(drapeaux = 1), relu)
        assertTrue(OutilsMeshCore.estFavori(relu))
        // Chemin inconnu : 0xFF.
        val inconnu = OutilsMeshCore.ajouterDepuisLien(OutilsMeshCore.Lien.Contact("Léa", cle, 1))
        assertEquals(0xff, inconnu[35].toInt() and 0xff)
    }

    @Test fun meshCoreAjoutAutomatique() {
        val a = OutilsMeshCore.lireAjoutAuto(byteArrayOf(25, 0x05, 3))!!
        assertTrue(a.remplacerLePlusAncien)
        assertTrue(a.type(2)); assertFalse(a.type(1))
        assertEquals(3, a.sautsMax)
        assertEquals("3a0540", OutilsMeshCore.ecrireAjoutAuto(a.copy(sautsMax = 99)).enHex())    // 64 sauts au plus
    }

    // ── MeshCore : liens des applications officielles ───────────────────────────────────────

    @Test fun meshCoreLienDeContactEtDeCanal() {
        val lien = OutilsMeshCore.lienContact("Léa Dupré", cle, 1)
        assertEquals("meshcore://contact/add?name=L%C3%A9a%20Dupr%C3%A9&public_key=$cle&type=1", lien)
        assertEquals(OutilsMeshCore.Lien.Contact("Léa Dupré", cle, 1), OutilsMeshCore.lireLien(lien))
        val canal = OutilsMeshCore.lireLien("meshcore://channel/add?name=Public&secret=8b3387e9c5cdea6ac9e5edbaa115cd72") as OutilsMeshCore.Lien.Canal
        assertEquals("Public", canal.nom)
        assertEquals("8b3387e9c5cdea6ac9e5edbaa115cd72", canal.secret.enHex())
        assertNull(OutilsMeshCore.lireLien("meshcore://contact/add?name=x&public_key=abc"))
        assertNull(OutilsMeshCore.lireLien("https://exemple.fr"))
    }

    // ── MeshCore : télémétrie, statistiques, découverte de chemin ──────────────────────────

    @Test fun meshCoreTelemetrieCayenneLpp() {
        // Canal 1 : 3,90 V, 21,5 °C, GPS 44,8378 / -0,5792 / 12,34 m ; canal 2 : humidité 55 %.
        val lpp = "0174" + "0186" + "0167" + "00d7" + "0188" + "06d77a" + "ffe960" + "0004d2" + "0268" + "6e"
        val (prefixe, m) = OutilsMeshCore.lireTelemetrie(("8b00" + "a1b2c3d4e5f6" + lpp).depuisHex())!!
        assertEquals("a1b2c3d4e5f6", prefixe)
        assertEquals(3.9, m[0].valeur, 1e-9); assertEquals(OutilsMeshCore.Nature.TENSION, m[0].nature)
        assertEquals(21.5, m[1].valeur, 1e-9)
        assertEquals(44.8378, m[2].latitude!!, 1e-9); assertEquals(-0.5792, m[2].longitude!!, 1e-9); assertEquals(12.34, m[2].valeur, 1e-9)
        assertEquals(2, m[3].canal); assertEquals(55.0, m[3].valeur, 1e-9)
        // Un type inconnu arrête la lecture sans rien inventer.
        assertEquals(1, OutilsMeshCore.lireLpp("0174018601ff0102".depuisHex()).size)
    }

    @Test fun meshCoreTelemetrieDemandeeEtRecue() {
        val p = PiloteMeshCore { 9_000L }
        p.recevoir(contactTrame())
        val demande = p.demanderTelemetrie(cle)
        assertEquals("27000000$cle", demande.enHex())
        p.recevoir("06000100000088130000".depuisHex())                        // RESP_SENT : marque consommée
        p.recevoir(("8b00" + cle.take(12) + "01740186").depuisHex())
        assertEquals(3.9, p.avance.telemetries[cle]!!.mesures.single().valeur, 1e-9)
        assertEquals(9_000L, p.avance.telemetries[cle]!!.recueMs)
    }

    @Test fun meshCoreStatistiques() {
        var s = OutilsMeshCore.lireStats(("1800" + "6810" + "10270000" + "0000" + "02").depuisHex(), null, 1)!!
        assertEquals(4200, s.batterieMv); assertEquals(10000L, s.enMarcheS); assertEquals(2, s.fileEmission)
        s = OutilsMeshCore.lireStats(("1801" + "8aff" + "a5" + "16" + "3c000000" + "58020000").depuisHex(), s, 2)!!
        assertEquals(-118, s.bruitDbm); assertEquals(-91, s.dernierRssi); assertEquals(5.5f, s.dernierSnr)
        assertEquals(60L, s.emissionS); assertEquals(600L, s.receptionS)
        s = OutilsMeshCore.lireStats(("1802" + (1..7).joinToString("") { "0${it}000000" }).depuisHex(), s, 3)!!
        assertEquals(1L, s.recus); assertEquals(7L, s.erreursReception); assertEquals(4200, s.batterieMv)
    }

    @Test fun meshCoreCheminDecouvert() {
        val (prefixe, c) = OutilsMeshCore.lireCheminDecouvert("8d00a1b2c3d4e5f6023fa1013f".depuisHex(), 5)!!
        assertEquals("a1b2c3d4e5f6", prefixe)
        assertEquals(listOf("3f", "a1"), c.aller)
        assertEquals(listOf("3f"), c.retour)
    }

    private fun contactTrame() = OutilsMeshCore.ecrireContact(AdminMeshCore.Contact(cle, 1, 0, -1, "Léa", 0, 0.0, 0.0))
        .also { it[0] = AdminMeshCore.Rep.CONTACT.toByte() }

    // ── Meshtastic ─────────────────────────────────────────────────────────────────────────

    private fun paquet(de: Long, vers: Long, port: Int, charge: ByteArray, id: Long = 900, requete: Long = 0, canal: Int = 0,
                       rxTime: Long = 0, depart: Int = 0, restant: Int = 0): ByteArray {
        val data = Ecrivain().varint(1, port.toLong()).brut(2, charge).fixe32(6, requete)
        val p = Ecrivain().fixe32(1, de).fixe32(2, vers).varint(3, canal.toLong()).message(4, data).fixe32(6, id)
            .fixe32(7, rxTime).varint(9, restant.toLong()).varint(15, depart.toLong())
        return Ecrivain().message(2, p).fin()
    }

    private fun flottant(f: Float) = f.toRawBits().toLong() and 0xffffffffL

    @Test fun meshtasticMessageDeCanalAvecAccuseImplicite() {
        var n = 300L
        val p = PiloteMeshtastic { n++ }
        val (id, trames) = p.envoyerSurCanal(0, "point de rassemblement", repondA = 0)
        assertEquals(300, id)
        val mp = lireChamps(lireChamps(trames.single()).champ(1)!!.octets!!)
        assertEquals(1L, mp.champ(10)?.nombre)                                // want_ack
        // Un voisin l'a retransmis : l'accusé vient de mon propre nœud (ReliableRouter).
        val ok = Ecrivain().zero(3).fin()
        assertEquals(Accuse(300, StatutAccuse.RELAYE), p.recevoir(paquet(0x22222222, 0x22222222, 5, ok, requete = 300)).accuses.single())
        // Personne ne l'a retransmis après trois essais.
        val (id2, _) = p.envoyerSurCanal(0, "allô ?", repondA = 0)
        val echec = p.recevoir(paquet(0x22222222, 0x22222222, 5, Ecrivain().varint(3, 5).fin(), requete = id2)).accuses.single()
        assertEquals(StatutAccuse.ECHEC, echec.statut)
        assertTrue(echec.raison!!.contains("aucun voisin"))
        // Une réaction ne demande pas d'accusé.
        val (_, reaction) = p.envoyerSurCanal(0, "👍", repondA = 300, reaction = true)
        assertNull(lireChamps(lireChamps(reaction.single()).champ(1)!!.octets!!).champ(10))
    }

    @Test fun meshtasticRaisonsDEchecEnClair() {
        assertEquals("message trop long", Meshtastic.raisonErreur(7))
        assertTrue(Meshtastic.raisonErreur(9)!!.contains("temps d'émission"))
        assertTrue(Meshtastic.raisonErreur(38)!!.contains("débit"))
        assertEquals("canal inconnu du destinataire", Meshtastic.raisonErreur(6))
    }

    @Test fun meshtasticNoeudsTenusAJourEnDirect() {
        val p = PiloteMeshtastic(horloge = { 77_000L }) { 9 }
        // Position (port 3) : 44,85 / -0,66, altitude 30 m.
        val pos = Ecrivain().fixe32(1, (448_500_000L)).fixe32(2, (-6_600_000L) and 0xffffffffL).varint(3, 30).fixe32(4, 1763100000).fin()
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 3, pos, rxTime = 1763100001, depart = 3, restant = 2))
        val n = p.avance.noeuds[0x0badcafe]!!
        assertEquals(44.85, n.latitude!!, 1e-7); assertEquals(-0.66, n.longitude!!, 1e-7); assertEquals(30, n.altitude)
        assertEquals(1, n.sauts); assertEquals(1763100001L, n.dernierContact); assertEquals(77_000L, n.positionMs)
        // Identité (port 4).
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 4, Ecrivain().brut(2, "Léa terrain".encodeToByteArray()).brut(3, "LEA".encodeToByteArray()).fin()))
        assertEquals("Léa terrain", p.avance.noeuds[0x0badcafe]!!.nomLong)
        // Télémétrie d'appareil (port 67) : 87 %, 3,95 V, canal occupé à 12,5 %.
        val app = Ecrivain().varint(1, 87).fixe32(2, flottant(3.95f)).fixe32(3, flottant(12.5f))
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 67, Ecrivain().fixe32(1, 1763100002).message(2, app).fin()))
        val t = p.avance.noeuds[0x0badcafe]!!
        assertEquals(87, t.batterie); assertEquals(3.95f, t.tension); assertEquals(12.5f, t.occupationCanal)
        assertEquals("Léa terrain", t.nomLong); assertEquals(44.85, t.latitude!!, 1e-7)    // rien d'autre n'est perdu
        // Statistiques de ma radio (LocalStats, variante 6) : bruit -112 dBm, 4 nœuds en ligne.
        val loc = Ecrivain().varint(1, 3600).fixe32(2, flottant(8f)).varint(7, 4).varint(10, 12).varint(15, -112)
        p.recevoir(paquet(0x22222222, Meshtastic.DIFFUSION, 67, Ecrivain().message(6, loc).fin()))
        val s = p.avance.statsLocales!!
        assertEquals(-112, s.bruitDbm); assertEquals(4, s.enLigne); assertEquals(12L, s.relayes); assertEquals(8f, s.occupationCanal)
    }

    @Test fun meshtasticDemandesSansPublierMaPosition() {
        var n = 40L
        val p = PiloteMeshtastic(horloge = { 1763100000_000L }) { n++ }
        val d = lireChamps(lireChamps(p.demanderPosition(0x0badcafe)).champ(1)!!.octets!!)
        val data = lireChamps(d.champ(4)!!.octets!!)
        assertEquals(3L, data.champ(1)?.nombre)
        assertEquals(1L, data.champ(3)?.nombre)                               // want_response
        val position = lireChamps(data.champ(2)!!.octets!!)
        assertEquals(listOf(4), position.map { it.numero })                   // l'heure seule, pas de lat/lon
        assertNotNull(p.avance.demandes[0x0badcafeL to "position"])
        val tele = lireChamps(lireChamps(lireChamps(lireChamps(p.demanderTelemetrie(0x0badcafe)).champ(1)!!.octets!!).champ(4)!!.octets!!).champ(2)!!.octets!!)
        assertEquals(2, tele.single().numero)                                  // device_metrics, vide
        assertEquals(0, tele.single().octets!!.size)
    }

    @Test fun meshtasticPointsDeRepereVoisinsEtAvertissements() {
        val p = PiloteMeshtastic(horloge = { 1763100000_000L }) { 9 }
        val w = Ecrivain().varint(1, 12).fixe32(2, 448_500_000L).fixe32(3, (-6_600_000L) and 0xffffffffL).varint(4, 1763200000)
            .brut(6, "PC avancé".encodeToByteArray()).fixe32(8, 0x1F6A9)
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 8, w.fin()))
        val r = p.avance.reperes[12]!!
        assertEquals("PC avancé", r.nom); assertEquals(-0.66, r.longitude, 1e-7); assertEquals("🚩", r.emoji)
        // Renvoyé déjà expiré par son auteur : il disparaît.
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 8, Ecrivain().varint(1, 12).fixe32(2, 448_500_000L).fixe32(3, 1).varint(4, 5).fin()))
        assertNull(p.avance.reperes[12])
        // Partager un point : il apparaît aussitôt.
        p.partagerRepere("Point d'eau", "", 44.8, -0.6, 24)
        assertEquals("Point d'eau", p.avance.reperes.values.single().nom)
        // Voisins (port 71).
        val v = Ecrivain().varint(1, 0x0badcafe).message(4, Ecrivain().varint(1, 0x11111111).fixe32(2, flottant(6.5f)))
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 71, v.fin()))
        assertEquals(listOf(0x11111111L to 6.5f), p.avance.voisins[0x0badcafe]!!.first)
        // Avertissement de la radio, file d'envoi pleine.
        p.recevoir(Ecrivain().message(16, Ecrivain().varint(3, 30).brut(4, "Duty cycle limit".encodeToByteArray())).fin())
        assertTrue(p.avance.avertissement!!.first.contains("Duty cycle limit"))
        p.recevoir(Ecrivain().message(11, Ecrivain().varint(1, 0).varint(2, 0).varint(3, 16)).fin())
        assertTrue(p.avance.avertissement!!.first.contains("File d'envoi"))
    }

    @Test fun meshtasticFicheDuNoeudEtAdministration() {
        val noeud = Ecrivain().varint(1, 0x0badcafe).booleen(11, true).booleen(13, true).varint(7, 2)
        val lu = AdminMeshtastic.lire(Ecrivain().message(4, noeud).fin()) as AdminMeshtastic.Lu.Noeud
        assertTrue(lu.noeud.ignore); assertTrue(lu.noeud.muet); assertEquals(2, lu.noeud.canal)
        assertEquals(47, lireChamps(AdminMeshtastic.ignorer(5, true)).single().numero)
        assertEquals(48, lireChamps(AdminMeshtastic.ignorer(5, false)).single().numero)
        assertEquals(49, lireChamps(AdminMeshtastic.basculerMuet(5)).single().numero)
        val fixe = lireChamps(lireChamps(AdminMeshtastic.positionFixe(44.85, -0.66, 30)).champ(41)!!.octets!!)
        assertEquals(448_500_000, fixe.champ(1)!!.nombre!!.toInt())
        assertEquals(-6_600_000, fixe.champ(2)!!.nombre!!.toInt())
        assertEquals(42, lireChamps(AdminMeshtastic.retirerPositionFixe()).single().numero)
    }
}
