package fr.assistacrise.mobile.lien

import fr.assistacrise.mobile.domaine.sha256
import fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore
import fr.assistacrise.mobile.lien.meshtastic.AdminMeshtastic
import fr.assistacrise.mobile.lien.meshtastic.Conteneur
import fr.assistacrise.mobile.lien.meshtastic.Ecrivain
import fr.assistacrise.mobile.lien.meshtastic.Meshtastic
import fr.assistacrise.mobile.lien.meshtastic.champ
import fr.assistacrise.mobile.lien.meshtastic.lireChamps
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Les fonctions écartées puis faites (28/11/2026), d'après les sources : MeshCore
 * (companion_radio/MyMesh.cpp, helpers/TransportKeyStore.cpp) et Meshtastic (storeforward.proto,
 * StoreForwardModule.cpp, AdminModule.cpp).
 */
class FonctionsAvanceesRadioTest {
    // ── MeshCore ───────────────────────────────────────────────────────────────────────────

    private fun infos(mode: Int): ByteArray {
        val t = ByteArray(82)
        t[0] = 13; t[1] = 9; t[2] = 175.toByte(); t[3] = 40
        "05 Nov 2026".encodeToByteArray().copyInto(t, 8)
        "Heltec".encodeToByteArray().copyInto(t, 20)
        "v1.14.0".encodeToByteArray().copyInto(t, 60)
        t[80] = 0; t[81] = mode.toByte()
        return t
    }

    @Test fun meshCoreFicheDeLaRadioEtEmpreintesDeChemin() {
        val i = OutilsMeshCore.lireInfos(infos(1))!!
        assertEquals(350, i.contactsMax); assertEquals(40, i.canauxMax)
        assertEquals("v1.14.0", i.version); assertEquals("Heltec", i.fabricant); assertEquals("05 Nov 2026", i.dateConstruction)
        assertEquals(2, i.octetsEmpreinte)
        // Un firmware ancien répond plus court : le mode est inconnu.
        assertNull(OutilsMeshCore.lireInfos(infos(1).copyOf(80))!!.modeEmpreinte)
        assertEquals("3d0002", OutilsMeshCore.ecrireModeEmpreinte(2).enHex())
    }

    @Test fun meshCoreRegionDeDiffusion() {
        assertContentEquals(sha256("#gironde".encodeToByteArray()).copyOf(16), OutilsMeshCore.cleDeRegion("gironde"))
        assertContentEquals(OutilsMeshCore.cleDeRegion("gironde"), OutilsMeshCore.cleDeRegion("#gironde"))
        val t = OutilsMeshCore.ecrireRegion("gironde")
        assertEquals(1 + 31 + 16, t.size)
        assertEquals(63, t[0].toInt())
        assertEquals("gironde", OutilsMeshCore.lireRegion(byteArrayOf(28) + t.copyOfRange(1, t.size)))
        assertEquals("", OutilsMeshCore.lireRegion(byteArrayOf(28)))
        assertEquals("3f", OutilsMeshCore.ecrireRegion(null).enHex())               // trame courte : effacée
    }

    @Test fun meshCoreSignatureClePriveeEtLigneDeCommande() {
        val trames = OutilsMeshCore.signer(ByteArray(400) { 1 }, morceau = 160)
        assertEquals(listOf(33, 34, 34, 34, 35), trames.map { it[0].toInt() })
        assertEquals(400, trames.filter { it[0].toInt() == 34 }.sumOf { it.size - 1 })
        val p = PiloteMeshCore { 1_000L }
        p.signer("Je suis bien Léa")
        p.recevoir(byteArrayOf(20) + ByteArray(64) { 7 })
        assertEquals("Je suis bien Léa", p.avance.signature!!.first)
        assertEquals(64, p.avance.signature!!.second.size)
        // Des octets bruts (le nonce d'une preuve de détention) : signés tels quels, en une trame
        // de données, et la réponse porte l'étiquette donnée.
        val nonce = ByteArray(32) { it.toByte() }
        val pourLeNonce = p.signerOctets(nonce, "preuve:abc")
        assertNull(p.avance.signature)
        assertEquals(listOf(33, 34, 35), pourLeNonce.map { it[0].toInt() })
        assertContentEquals(nonce, pourLeNonce[1].copyOfRange(1, 33))
        p.recevoir(byteArrayOf(20) + ByteArray(64) { 5 })
        assertEquals("preuve:abc", p.avance.signature!!.first)
        // Clé privée : affichée puis effacée de la mémoire.
        p.recevoir(byteArrayOf(14) + ByteArray(64) { 9 })
        val cle = p.avance.clePrivee!!
        p.oublierClePrivee()
        assertNull(p.avance.clePrivee)
        assertTrue(cle.all { it == 0.toByte() })
        assertEquals(65, OutilsMeshCore.importerClePrivee(ByteArray(64)).size)
        // Désactivée dans le firmware : dit clairement.
        p.recevoir(byteArrayOf(15))
        assertTrue(p.avance.avertissement!!.first.contains("désactivée"))
        // Ligne de commande de ma radio.
        assertEquals("42" + "ver".encodeToByteArray().enHex(), p.commandeLocale("ver").enHex())
        p.recevoir(byteArrayOf(29) + "v1.14.0 (Build 05 Nov 2026)".encodeToByteArray())
        assertEquals(listOf(true to "ver", false to "v1.14.0 (Build 05 Nov 2026)"), p.avance.consoleLocale.map { it.moi to it.texte })
    }

    @Test fun meshCoreFicheEtRegionLuesALOuverture() {
        val p = PiloteMeshCore { 1_000L }
        p.recevoir(byteArrayOf(1))
        p.recevoir(infos(0))
        p.recevoir(byteArrayOf(28) + "gironde".encodeToByteArray().copyOf(31) + ByteArray(16))
        assertEquals(1, p.avance.infosMeshCore!!.octetsEmpreinte)
        assertEquals("gironde", p.avance.region)
    }

    // ── Meshtastic : messages en différé ────────────────────────────────────────────────────

    private fun paquet(de: Long, vers: Long, port: Int, charge: ByteArray, id: Long = 900, rxTime: Long = 0, repondA: Long = 0): ByteArray {
        val data = Ecrivain().varint(1, port.toLong()).brut(2, charge).fixe32(7, repondA)
        val p = Ecrivain().fixe32(1, de).fixe32(2, vers).varint(3, 1).message(4, data).fixe32(6, id).fixe32(7, rxTime)
        return Ecrivain().message(2, p).fin()
    }

    @Test fun meshtasticDemandeLHistoriqueAuRouteur() {
        val p = PiloteMeshtastic(horloge = { 5_000L }) { 77 }
        val d = lireChamps(lireChamps(p.demanderHistorique(0x0badcafe, 240, canal = 1)).champ(1)!!.octets!!)
        assertEquals(0x0badcafeL, d.champ(2)?.nombre)
        assertEquals(1L, d.champ(3)?.nombre)
        val data = lireChamps(d.champ(4)!!.octets!!)
        assertEquals(65L, data.champ(1)?.nombre)
        val sf = lireChamps(data.champ(2)!!.octets!!)
        assertEquals(65L, sf.champ(1)?.nombre)                                       // CLIENT_HISTORY
        assertEquals(240L, lireChamps(sf.champ(3)!!.octets!!).champ(2)?.nombre)      // fenêtre en minutes
        assertEquals("demande envoyée", p.avance.routeurs[0x0badcafe]!!.etat)
    }

    @Test fun meshtasticMessagesRejouesParLeRouteur() {
        val p = PiloteMeshtastic(horloge = { 5_000L }) { 77 }
        p.recevoir(Ecrivain().message(3, Ecrivain().varint(1, 0x22222222)).fin())  // mon nœud
        p.demanderHistorique(0x0badcafe, 240, canal = 1)
        // ROUTER_HISTORY : 2 messages, fenêtre 4 h (en millisecondes).
        p.recevoir(paquet(0x0badcafe, 0x22222222, 65, Ecrivain().varint(1, 6).message(3, Ecrivain().varint(1, 2).varint(2, 14_400_000)).fin()))
        assertEquals(2, p.avance.routeurs[0x0badcafe]!!.annonces)
        assertEquals(240, p.avance.routeurs[0x0badcafe]!!.fenetreMin)
        // ROUTER_TEXT_BROADCAST : l'expéditeur, l'identifiant et l'heure d'origine.
        val canal = p.recevoir(paquet(0x11111111, 0x22222222, 65, Ecrivain().varint(1, 9).brut(5, "Pont fermé".encodeToByteArray()).fin(),
            id = 4242, rxTime = 1763100000)).messages.single()
        assertEquals("Pont fermé", canal.texte); assertEquals("!11111111", canal.de); assertEquals(4242, canal.id)
        assertTrue(canal.differe); assertEquals(1763100000, canal.heureS); assertEquals(1, canal.canal)
        // ROUTER_TEXT_DIRECT : un message direct qui m'était adressé.
        val direct = p.recevoir(paquet(0x11111111, 0x22222222, 65, Ecrivain().varint(1, 8).brut(5, "tu es où ?".encodeToByteArray()).fin(), id = 4243)).directs.single()
        assertTrue(direct.differe)
        assertEquals(2, p.avance.routeurs[0x0badcafe]!!.rejoues)
        // Battement d'un routeur : il est connu.
        p.recevoir(paquet(0x33333333, Meshtastic.DIFFUSION, 65, Ecrivain().varint(1, 2).message(4, Ecrivain().varint(1, 900)).fin()))
        assertEquals(900, p.avance.routeurs[0x33333333]!!.periode)
    }

    // ── Meshtastic : administration à distance ──────────────────────────────────────────────

    @Test fun meshtasticAdministrationADistanceAvecCleDeSession() {
        var n = 500L
        val p = PiloteMeshtastic(horloge = { 10_000L }) { n++ }
        p.recevoir(Ecrivain().message(3, Ecrivain().varint(1, 0x22222222)).fin())
        val section = fr.assistacrise.mobile.lien.meshtastic.SchemaMeshtastic.config.first { it.numero == 6 }   // LoRa
        // Sans clé de session, pas de modification.
        assertNull(p.adminDistant(0x0badcafe, AdminMeshtastic.ecrireConfig(section, ByteArray(0)), modification = true))
        // Lecture : adressée au nœud, réponse demandée, sans clé.
        val lecture = lireChamps(lireChamps(p.adminDistant(0x0badcafe, AdminMeshtastic.demanderConfig(section), modification = false)!!).champ(1)!!.octets!!)
        assertEquals(0x0badcafeL, lecture.champ(2)?.nombre)
        assertNull(lireChamps(lireChamps(lecture.champ(4)!!.octets!!).champ(2)!!.octets!!).champ(101))
        // Sa réponse : la section LoRa, et la clé de session (101).
        val reponse = Ecrivain().message(6, Ecrivain().messageBrut(6, Ecrivain().varint(1, 3).fin())).brut(101, ByteArray(8) { 5 }).fin()
        p.recevoir(paquet(0x0badcafe, 0x22222222, 6, reponse))
        val d = p.avance.distants[0x0badcafe]!!
        assertNotNull(d.reglages[Conteneur.CONFIG to 6])
        assertContentEquals(ByteArray(8) { 5 }, p.cleSession(0x0badcafe))
        assertNull(p.avance.reglages[Conteneur.CONFIG to 6])                         // rien n'est pris pour ma radio
        // La modification porte la clé.
        val ecriture = p.adminDistant(0x0badcafe, AdminMeshtastic.redemarrer(), modification = true)!!
        val admin = lireChamps(lireChamps(lireChamps(lireChamps(ecriture).champ(1)!!.octets!!).champ(4)!!.octets!!).champ(2)!!.octets!!)
        assertContentEquals(ByteArray(8) { 5 }, admin.champ(101)!!.octets)
        // Refus : ma radio n'est pas dans ses clés d'administration.
        val id = lireChamps(lireChamps(ecriture).champ(1)!!.octets!!).champ(6)!!.nombre!!
        p.recevoir(Ecrivain().message(2, Ecrivain().fixe32(1, 0x0badcafe).fixe32(2, 0x22222222)
            .message(4, Ecrivain().varint(1, 5).brut(2, Ecrivain().varint(3, 37).fin()).fixe32(6, id)).fixe32(6, 901)).fin())
        assertTrue(p.avance.distants[0x0badcafe]!!.raison!!.contains("clés d'administration"))
    }
}

class ClesAdministrationTest {
    @Test fun lesClesDAdministrationSeReecriventSansRienPerdre() {
        val ma = ByteArray(32) { 1 }
        // public_key (1), admin_key (3), is_managed (4), un champ inconnu fixed32 (20).
        val securite = Ecrivain().brut(1, ma).brut(3, ByteArray(32) { 2 }).booleen(4, true).fixe32(20, 0x01020304).fin()
        assertContentEquals(ma, AdminMeshtastic.clePublique(securite))
        assertEquals(1, AdminMeshtastic.clesAdmin(securite).size)
        val nouvelle = AdminMeshtastic.avecClesAdmin(securite, listOf(ByteArray(32) { 2 }, ByteArray(32) { 3 }))
        val champs = lireChamps(nouvelle)
        assertEquals(listOf(1, 4, 20, 3, 3), champs.map { it.numero })
        assertEquals(0x01020304L, champs.champ(20)?.nombre)
        assertEquals(1L, champs.champ(4)?.nombre)
        assertEquals(listOf(1, 4, 20), lireChamps(AdminMeshtastic.avecClesAdmin(securite, emptyList())).map { it.numero })
    }
}

/** Régions MeshCore (28/11/2026), d'après RegionMap.cpp et CommonCLI.cpp. */
class RegionsMeshCoreTest {
    @Test fun lArbreDesRegionsDUnRepeteurSeLit() {
        // printChildRegions : « * » d'abord, une espace par niveau, « ^ » accueil, « F » diffusion.
        val r = OutilsMeshCore.lireArbreRegions("* F\n Europe F\n  France F\n   Gironde^ F\n  UK\n")!!
        assertEquals(listOf("*", "Europe", "France", "Gironde", "UK"), r.map { it.nom })
        assertEquals(listOf(null, "*", "Europe", "France", "Europe"), r.map { it.parent })
        assertEquals(listOf(true, true, true, true, false), r.map { it.diffusion })
        assertTrue(r.first { it.nom == "Gironde" }.accueil)
        assertNull(OutilsMeshCore.lireArbreRegions("OK"))
        assertEquals("Gironde", OutilsMeshCore.lireRegionParDefaut(" default scope is now Gironde"))
        assertEquals("", OutilsMeshCore.lireRegionParDefaut(" default scope is <null>"))
        assertEquals("France", OutilsMeshCore.lireRegionAccueil(" home is now France"))
        assertTrue(OutilsMeshCore.nomDeRegionValide("Gironde-33"))
        assertTrue(OutilsMeshCore.nomDeRegionValide("#Île-de-France"))
        assertTrue(!OutilsMeshCore.nomDeRegionValide("Pays basque"))              // pas d'espace
        assertTrue(!OutilsMeshCore.nomDeRegionValide("a".repeat(31)))
    }

    @Test fun leRepeteurRetientSesRegionsEtCeQuIlResteAEnregistrer() {
        val cle = "a1b2c3d4e5f6" + "11".repeat(26)
        val p = PiloteMeshCore { 1_000L }
        p.recevoir(fr.assistacrise.mobile.lien.meshcore.OutilsMeshCore.ecrireContact(fr.assistacrise.mobile.lien.meshcore.AdminMeshCore.Contact(cle, 2, 0, -1, "Relais", 0, 0.0, 0.0))
            .also { it[0] = 3 })
        p.commandeRepeteur(cle, "region put Gironde France", 1)
        assertTrue(p.avance.repeteurs[cle]!!.regionsAEnregistrer)
        // Réponse de la ligne de commande (message direct, type 1) : l'arbre.
        val reponse = ("10" + "080000" + cle.take(12) + "ff" + "01" + "60c51669").depuisHex() + "* F\n Gironde^ F".encodeToByteArray()
        p.recevoir(reponse)
        assertEquals(listOf("*", "Gironde"), p.avance.repeteurs[cle]!!.regions!!.map { it.nom })
        assertEquals("Gironde", p.avance.repeteurs[cle]!!.regionAccueil)
        p.commandeRepeteur(cle, "region save", 1)
        assertTrue(!p.avance.repeteurs[cle]!!.regionsAEnregistrer)
    }

    @Test fun porteeDeMesEnvoisPourLaSession() {
        assertEquals("3600", OutilsMeshCore.porteeSession(null).enHex())
        assertEquals("3601", OutilsMeshCore.porteeSession("*").enHex())
        assertContentEquals(byteArrayOf(54, 0) + OutilsMeshCore.cleDeRegion("Gironde"), OutilsMeshCore.porteeSession("#Gironde"))
        val p = PiloteMeshCore { 0L }
        p.porteeSession("*")                       // « sans région » n'est plus possible depuis l'appli
        assertNull(p.avance.porteeSession)
        p.porteeSession("Gironde")
        assertEquals("Gironde", p.avance.porteeSession)
    }

    private fun regionParDefaut(nom: String?) =
        if (nom == null) byteArrayOf(28) else byteArrayOf(28) + nom.encodeToByteArray().copyOf(31) + OutilsMeshCore.cleDeRegion(nom)

    @Test fun rienNePartSansRegionRadioSansRegionParDefaut() {
        val p = PiloteMeshCore { 0L }
        p.ouverture(0)
        val r = p.recevoir(regionParDefaut(null))
        assertEquals(1, r.aEcrire.size)
        assertContentEquals(byteArrayOf(54, 0) + OutilsMeshCore.cleDeRegion("fr"), r.aEcrire[0])
        assertEquals("fr", p.avance.porteeSession)
        assertEquals(0, p.recevoir(regionParDefaut(null)).aEcrire.size)   // déjà posée
    }

    @Test fun aLaConnexionLaRadioRevientASaRegionParDefaut() {
        val p = PiloteMeshCore { 0L }
        p.ouverture(0)
        assertEquals("3600", p.recevoir(regionParDefaut("fr")).aEcrire.single().enHex())  // retire un « sans région » resté
        assertEquals(0, p.recevoir(regionParDefaut("fr")).aEcrire.size)                    // une fois par connexion
        p.ouverture(0)
        assertEquals("3600", p.recevoir(regionParDefaut("fr")).aEcrire.single().enHex())
    }

    /** Radio prête avec deux canaux connus : 0 « Public », 1 « #gironde ». */
    private fun piloteAvecCanaux(region: String?): PiloteMeshCore {
        val p = PiloteMeshCore { 0L }
        p.ouverture(0)
        for ((i, nom) in listOf(0 to "Public", 1 to "#gironde")) {
            p.recevoir(byteArrayOf(18, i.toByte()) + nom.encodeToByteArray().copyOf(32) + ByteArray(16) { 1 })
        }
        p.recevoir(regionParDefaut(region))
        return p
    }

    @Test fun unCanalAvecSaRegionPartEncadreDeSaRegionPuisDeLaRegionHabituelle() {
        val p = piloteAvecCanaux("fr")
        assertEquals("Public", p.canaux.first { it.index == 0 }.nom)
        p.regionsCanaux = mapOf(cleCanal("#Gironde") to "fr-33")
        val t = p.envoyerSurCanal(1, "Bonjour", 1000)
        assertEquals(3, t.size)
        assertContentEquals(byteArrayOf(54, 0) + OutilsMeshCore.cleDeRegion("fr-33"), t[0])
        assertEquals(3, t[1][0].toInt())                                   // SEND_CHANNEL_TXT_MSG
        assertEquals("3600", t[2].enHex())                                  // retour à la région par défaut
        assertEquals(1, p.envoyerSurCanal(0, "Bonjour", 1000).size)         // Public : région par défaut, rien autour
        assertEquals(3, p.envoyerSurCanalSuivi(1, "Bonjour", 1000, 7).size)
    }

    @Test fun radioSansRegionParDefautLeRetourSeFaitSurLaRegionDeSecours() {
        val p = piloteAvecCanaux(null)                                      // la session passe en #fr
        p.regionsCanaux = mapOf("gironde" to "fr-33")
        val t = p.envoyerSurCanal(1, "Bonjour", 1000)
        assertContentEquals(byteArrayOf(54, 0) + OutilsMeshCore.cleDeRegion("fr"), t.last())
        p.regionsCanaux = mapOf("public" to "fr")                           // déjà la région en cours
        assertEquals(1, p.envoyerSurCanal(0, "Bonjour", 1000).size)
    }

    @Test fun uneRegionChoisiePourLaSessionEstGardee() {
        val p = PiloteMeshCore { 0L }
        p.ouverture(0)
        p.porteeSession("fr-33")
        assertEquals(0, p.recevoir(regionParDefaut(null)).aEcrire.size)
        assertEquals(0, p.recevoir(regionParDefaut("fr")).aEcrire.size)
    }
}

/** 0.43.0 : salons, QR de canal public, ma télémétrie, identité, test de portée, canaux à distance. */
class FonctionsRestantesTest {
    private val cle = "a1b2c3d4e5f6" + "11".repeat(26)

    @Test fun unMessageDeSalonGardeSonAuteur() {
        // V3, texte signé (2) : 4 octets de la clé de l'auteur avant le texte (pushPostToClient).
        val t = ("10" + "080000" + cle.take(12) + "02" + "02" + "60c51669" + "3fa1b2c4").depuisHex() + "Réunion à 18 h".encodeToByteArray()
        val m = fr.assistacrise.mobile.lien.meshcore.MeshCore.lireMessageRecu(t)!!
        assertEquals("3fa1b2c4", m.prefixeAuteur)
        assertEquals("Réunion à 18 h", m.texte)
        val p = PiloteMeshCore { 0L }
        assertEquals("3fa1b2c4", p.recevoir(t).directs.single().auteurSalon)
    }

    @Test fun seulUnCanalPublicSePartageEnQr() {
        val public = OutilsMeshCore.SECRET_PUBLIC.depuisHex()
        assertEquals("meshcore://channel/add?name=Public&secret=${OutilsMeshCore.SECRET_PUBLIC}", OutilsMeshCore.lienCanal("Public", public))
        val diese = sha256("#alpha".encodeToByteArray()).copyOf(16)
        assertNotNull(OutilsMeshCore.lienCanal("#alpha", diese))
        assertNull(OutilsMeshCore.lienCanal("AC-ALPHA", ByteArray(16) { 7 }))          // canal d'équipe : jamais
        assertNull(OutilsMeshCore.lienCanal("#alpha", ByteArray(16) { 7 }))            // « # » mais clé privée
        assertEquals("29" + "ble.rxlog:1".encodeToByteArray().enHex(), OutilsMeshCore.journalComplet(true).enHex())
    }

    @Test fun maTelemetrieMeshCore() {
        val p = PiloteMeshCore { 5_000L }
        val moi = ByteArray(58).also { it[0] = 5 } .also { cle.depuisHex().copyInto(it, 4) } + "Moi".encodeToByteArray()
        p.recevoir(moi)
        assertEquals("27000000", p.demanderMaTelemetrie()!!.enHex())
        p.recevoir(("8b00" + cle.take(12) + "01740186").depuisHex())
        assertEquals(3.9, p.avance.telemetries[cle]!!.mesures.single().valeur, 1e-9)
    }

    private fun paquet(de: Long, vers: Long, port: Int, charge: ByteArray, snr: Float = 0f): ByteArray {
        val data = Ecrivain().varint(1, port.toLong()).brut(2, charge)
        val p = Ecrivain().fixe32(1, de).fixe32(2, vers).message(4, data).fixe32(6, 9).fixe32(8, snr.toRawBits().toLong() and 0xffffffffL)
        return Ecrivain().message(2, p).fin()
    }

    @Test fun meshtasticIdentitePorteeEtCanauxADistance() {
        var n = 10L
        val p = PiloteMeshtastic(horloge = { 1_000L }) { n++ }
        p.recevoir(Ecrivain().message(3, Ecrivain().varint(1, 0x22222222)).fin())
        // Demande d'identité : port 4, réponse demandée, ma fiche (id, noms) sans clé si je ne la connais pas.
        val d = lireChamps(lireChamps(lireChamps(p.demanderIdentite(0x0badcafe)!!).champ(1)!!.octets!!).champ(4)!!.octets!!)
        assertEquals(4L, d.champ(1)?.nombre); assertEquals(1L, d.champ(3)?.nombre)
        assertEquals("!22222222", lireChamps(d.champ(2)!!.octets!!).champ(1)?.octets?.decodeToString())
        assertNull(lireChamps(d.champ(2)!!.octets!!).champ(8))
        // Test de portée.
        p.recevoir(paquet(0x0badcafe, Meshtastic.DIFFUSION, 66, "seq 12".encodeToByteArray(), snr = 4.5f))
        assertEquals("seq 12", p.avance.portee.single().texte); assertEquals(4.5f, p.avance.portee.single().snr)
        // Un canal lu à distance va dans la fiche du nœud, pas dans ma radio.
        val canal = Ecrivain().varint(1, 1).message(2, Ecrivain().brut(3, "Alpha".encodeToByteArray())).varint(3, 2)
        p.recevoir(paquet(0x0badcafe, 0x22222222, 6, Ecrivain().message(2, canal).fin()))
        assertEquals("Alpha", p.avance.distants[0x0badcafe]!!.canaux[1]!!.nom)
        assertTrue(p.avance.canauxMeshtastic.isEmpty())
    }
}
