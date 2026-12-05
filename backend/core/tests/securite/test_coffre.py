"""Le coffre (05/12/2026, coffre_fort/ et core/coffre.py) : le registre des personnes vulnérables
et les pièces d'identité ne se relisent qu'en passant par un service à part, seul à détenir la
clé privée, qui compte les fiches ouvertes et refuse au-delà de ses plafonds.

Ce que ces tests garantissent : la base ne contient rien de lisible sans la clé privée ; le
backend écrit sans pouvoir relire ; une valeur oubliée ne fuit pas ; les plafonds tiennent même
si l'on invoque des milliers de comptes ; le coffre en conteneur (HTTP) se comporte comme le
coffre en mémoire ; et le service reste utilisable quand le coffre manque (503 clair, carte
toujours servie pour les fiches rattachées).
"""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest
from django.apps import apps as django_apps
from django.core.files.base import ContentFile
from django.db import connection
from rest_framework.test import APIClient

from coffre_fort import noyau
from coffre_fort.serveur import fabriquer_gestionnaire
from core import coffre
from core.models import PersonneVulnerable, PieceIdentiteReserve
from core.tests.institutions.test_vulnerabilites import (  # noqa: F401 (fixtures)
    COMMUNE_CODE, _agent, _designer, _signer, maire, mairie,
)

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


# ── Le noyau : enveloppes et plafonds, sans Django ─────────────────────────────────────────

class TestNoyau:
    def setup_method(self):
        self.privee, self.publique = noyau.nouvelle_paire()

    def _ouvrir_sur_place(self, scelle, usage, privee=None):
        enveloppe, reste = noyau.decouper(scelle)
        cle = noyau.ouvrir_enveloppe(enveloppe, noyau.cle_privee(privee or self.privee), usage)
        return noyau.dechiffrer(reste, cle, usage)

    def test_aller_retour(self):
        scelle = noyau.sceller_texte("Jeanne Dupont", noyau.cle_publique(self.publique), "PersonneVulnerable.nom")
        assert scelle.startswith("cf1:") and "Dupont" not in scelle
        assert self._ouvrir_sur_place(scelle, "PersonneVulnerable.nom") == "Jeanne Dupont".encode()

    def test_deux_scellements_du_meme_texte_different(self):
        publique = noyau.cle_publique(self.publique)
        assert noyau.sceller_texte("Dupont", publique, "u") != noyau.sceller_texte("Dupont", publique, "u")

    def test_une_valeur_recopiee_dans_un_autre_champ_ne_s_ouvre_pas(self):
        scelle = noyau.sceller_texte("06 00 00 00 00", noyau.cle_publique(self.publique), "PersonneVulnerable.telephone")
        with pytest.raises(Exception):
            self._ouvrir_sur_place(scelle, "PersonneVulnerable.nom")

    def test_une_autre_cle_privee_n_ouvre_rien(self):
        autre_privee, _ = noyau.nouvelle_paire()
        scelle = noyau.sceller_texte("Dupont", noyau.cle_publique(self.publique), "u")
        with pytest.raises(Exception):
            self._ouvrir_sur_place(scelle, "u", privee=autre_privee)

    def test_fichier(self):
        scelle = noyau.sceller_fichier(PNG, noyau.cle_publique(self.publique), "f")
        assert noyau.est_scelle(scelle) and PNG not in scelle
        assert self._ouvrir_sur_place(scelle, "f") == PNG

    def test_le_coffre_compte_les_fiches_et_refuse_au_dela_du_plafond_du_compte(self):
        lignes = []
        c = noyau.Coffre(self.privee, noyau.Plafonds(par_compte=3, global_=100), journal=lignes.append)
        publique = noyau.cle_publique(self.publique)

        def demande(ids, qui="7"):
            elements = []
            for i in ids:
                for champ in ("nom", "prenom"):          # deux champs, une seule fiche
                    env, _ = noyau.decouper(noyau.sceller_texte("x", publique, champ))
                    elements.append({"objet_id": i, "usage": champ, "enveloppe": noyau._b64(env)})
            return {"utilisateur": qui, "motif": "test", "objet_type": "PersonneVulnerable", "elements": elements}

        assert len(c.ouvrir(demande(["a", "b"]))["cles"]) == 4
        with pytest.raises(noyau.Refus) as refus:
            c.ouvrir(demande(["c", "d"]))
        assert refus.value.attente > 0
        assert c.ouvrir(demande(["c"]))["cles"][0]               # 3e fiche : encore permise
        assert c.ouvrir(demande(["x", "y"], qui="8"))["cles"][0]  # un autre compte a son propre plafond
        assert [l["resultat"] for l in lignes] == ["ouvert", "refuse", "ouvert", "ouvert"]
        assert lignes[0]["fiches"] == 2 and lignes[0]["utilisateur"] == "7" and lignes[0]["motif"] == "test"
        assert c.ouvertes == 5 and c.refus == 1

    def test_le_plafond_global_tient_quel_que_soit_le_nombre_de_comptes_invoques(self):
        """Un intrus maître du backend peut se dire n'importe qui : c'est le plafond global qui
        borne ce qui sort."""
        c = noyau.Coffre(self.privee, noyau.Plafonds(par_compte=10, global_=25))
        publique = noyau.cle_publique(self.publique)
        env = noyau._b64(noyau.decouper(noyau.sceller_texte("x", publique, "u"))[0])
        accordees = 0
        for compte in range(100):
            try:
                c.ouvrir({"utilisateur": str(compte), "motif": "m", "objet_type": "P",
                          "elements": [{"objet_id": f"{compte}-{i}", "usage": "u", "enveloppe": env} for i in range(5)]})
                accordees += 5
            except noyau.Refus:
                pass
        assert accordees == 25

    def test_la_fenetre_glisse(self):
        compteur = noyau.Compteur()
        assert compteur.accorder({"k": 10}, 10, maintenant=1000)[0]
        assert not compteur.accorder({"k": 10}, 1, maintenant=2000)[0]
        assert compteur.accorder({"k": 10}, 10, maintenant=1000 + 3601)[0]

    def test_une_demande_sans_compte_ni_motif_est_refusee(self):
        c = noyau.Coffre(self.privee)
        with pytest.raises(noyau.Refus):
            c.ouvrir({"utilisateur": "1", "motif": "", "objet_type": "P", "elements": []})

    def test_plafonds_reglables_par_l_environnement(self):
        p = noyau.Plafonds.depuis_environnement({"COFFRE_PLAFOND_COMPTE": "12", "COFFRE_PLAFOND_GLOBAL": "oups"})
        assert p.par_compte == 12 and p.global_ == noyau.Plafonds.global_


# ── Le champ scellé ────────────────────────────────────────────────────────────────────────

def _inscrire(mairie, nom="Dupont", adresse="1 rue du Bourg", **kw):
    return PersonneVulnerable.objects.create(
        institution_declarante=mairie, commune_code=COMMUNE_CODE, nom=nom, prenom="Jeanne",
        adresse=adresse, telephone="06 11 22 33 44", mode_consentement="VOLONTAIRE", **kw)


def _colonne(pk, champ):
    with connection.cursor() as curseur:
        curseur.execute(f"SELECT {champ} FROM core_personnevulnerable WHERE id = %s", [pk])
        return curseur.fetchone()[0]


@pytest.mark.django_db
class TestChampScelle:
    def test_la_base_ne_contient_que_des_valeurs_scellees(self, mairie):
        fiche = _inscrire(mairie)
        for champ in ("nom", "prenom", "adresse", "telephone"):
            brut = _colonne(fiche.pk, champ)
            assert brut.startswith("cf1:"), champ
        assert "Dupont" not in _colonne(fiche.pk, "nom")

    def test_le_backend_relit_un_scelle_et_doit_l_ouvrir(self, mairie):
        fiche = PersonneVulnerable.objects.get(pk=_inscrire(mairie).pk)
        assert isinstance(fiche.nom, coffre.Scelle)
        with pytest.raises(coffre.NonOuvert):
            str(fiche.nom)
        with pytest.raises(coffre.NonOuvert):
            f"{fiche.prenom}"
        assert coffre.ouvrir([fiche], motif="test") == 1
        assert (fiche.nom, fiche.prenom, fiche.telephone) == ("Dupont", "Jeanne", "06 11 22 33 44")
        assert coffre.ouvrir([fiche], motif="test") == 0          # déjà ouverte : rien redemandé

    def test_enregistrer_sans_ouvrir_n_efface_rien(self, mairie):
        fiche = PersonneVulnerable.objects.get(pk=_inscrire(mairie).pk)
        avant = _colonne(fiche.pk, "nom")
        fiche.actif = False
        fiche.save()
        assert _colonne(fiche.pk, "nom") == avant

    def test_hors_pytest_un_oubli_rend_vide_sans_rien_divulguer(self, mairie, monkeypatch):
        import sys
        fiche = PersonneVulnerable.objects.get(pk=_inscrire(mairie).pk)
        monkeypatch.delitem(sys.modules, "pytest")
        try:
            assert str(fiche.nom) == "" and fiche.nom.strip() == ""
        finally:
            sys.modules["pytest"] = pytest

    def test_sans_coffre_configure_les_valeurs_restent_chiffrees_comme_avant(self, mairie, settings):
        """Satellites et postes sans coffre : Fernet, relu sans rien demander."""
        settings.COFFRE_CLE_PUBLIQUE = ""
        fiche = _inscrire(mairie, nom="Satellite")
        assert not _colonne(fiche.pk, "nom").startswith("cf1:")
        assert PersonneVulnerable.objects.get(pk=fiche.pk).nom == "Satellite"

    def test_une_ancienne_valeur_fernet_se_relit_puis_se_scelle_a_l_ecriture(self, mairie, settings):
        cle = settings.COFFRE_CLE_PUBLIQUE
        settings.COFFRE_CLE_PUBLIQUE = ""
        fiche = _inscrire(mairie, nom="Ancien")
        settings.COFFRE_CLE_PUBLIQUE = cle
        relue = PersonneVulnerable.objects.get(pk=fiche.pk)
        assert relue.nom == "Ancien"
        relue.save()
        assert _colonne(fiche.pk, "nom").startswith("cf1:")

    def test_la_migration_scelle_l_existant_et_rattache_les_adresses_exactes(self, mairie, settings):
        import importlib
        from django.contrib.gis.geos import Point
        from core.models import AdresseSimuleeInondation
        migration = importlib.import_module("core.migrations.0416_coffre_registre_pieces")

        AdresseSimuleeInondation.objects.create(commune_code=COMMUNE_CODE, adresse="1 Rue du Bourg 38185 Grenoble",
                                                ban_id="38185_0001_00001", location=Point(5.72, 45.18, srid=4326))
        cle = settings.COFFRE_CLE_PUBLIQUE
        settings.COFFRE_CLE_PUBLIQUE = ""
        fiche = _inscrire(mairie, nom="Avant")
        settings.COFFRE_CLE_PUBLIQUE = cle

        migration.sceller(django_apps, None)

        assert all(_colonne(fiche.pk, c).startswith("cf1:") for c in ("nom", "prenom", "adresse", "telephone"))
        relue = PersonneVulnerable.objects.get(pk=fiche.pk)
        assert relue.adresse_ban_id == "38185_0001_00001"
        coffre.ouvrir([relue], motif="test")
        assert relue.nom == "Avant"

    def test_la_main_courante_ne_lit_plus_les_noms_du_registre(self, mairie):
        from core.main_courante import libelles
        fiche = _inscrire(mairie, nom="Nomtressecret")
        libelle = libelles([("PersonneVulnerable", str(fiche.pk))])
        assert "Nomtressecret" not in str(libelle)


# ── Le registre par l'API ──────────────────────────────────────────────────────────────────

def _teneur(create_user, mairie, maire, nom="teneur-coffre@test.fr"):
    user = _agent(create_user, mairie, nom)
    _designer(mairie, user, maire)
    _signer(user)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


def _plafonds(**kw):
    coffre._local = (coffre.settings.COFFRE_CLE_PRIVEE, noyau.Coffre(coffre.settings.COFFRE_CLE_PRIVEE, noyau.Plafonds(**kw)))
    return coffre._local[1]


@pytest.mark.django_db
class TestRegistreParLAPI:
    def test_la_liste_rend_les_noms_ouverts_en_une_demande(self, create_user, mairie, maire):
        client, user = _teneur(create_user, mairie, maire)
        for nom in ("Alpha", "Bravo", "Charlie"):
            _inscrire(mairie, nom=nom)
        local = _plafonds()
        reponse = client.get("/api/personnes-vulnerables/")
        assert reponse.status_code == 200
        noms = {f["nom"] for f in (reponse.data["results"] if isinstance(reponse.data, dict) else reponse.data)}
        assert noms == {"Alpha", "Bravo", "Charlie"}
        assert local.ouvertes == 3 and local.compteur.utilise(f"c:{user.pk}") == 3

    def test_creation_et_detail(self, create_user, mairie, maire):
        client, _ = _teneur(create_user, mairie, maire)
        cree = client.post("/api/personnes-vulnerables/", {
            "nom": "Dupont", "prenom": "Jeanne", "adresse": "1 rue du Test, 38185",
            "commune_code": COMMUNE_CODE, "mode_consentement": "VOLONTAIRE"}, format="json")
        assert cree.status_code == 201, cree.data
        assert cree.data["nom"] == "Dupont"
        detail = client.get(f"/api/personnes-vulnerables/{cree.data['id']}/")
        assert detail.status_code == 200 and detail.data["adresse"] == "1 rue du Test, 38185"
        modifie = client.patch(f"/api/personnes-vulnerables/{cree.data['id']}/", {"telephone": "0600"}, format="json")
        assert modifie.status_code == 200 and modifie.data["nom"] == "Dupont" and modifie.data["telephone"] == "0600"

    def test_au_dela_du_plafond_le_registre_repond_429(self, create_user, mairie, maire):
        client, _ = _teneur(create_user, mairie, maire)
        for nom in ("Alpha", "Bravo", "Charlie"):
            _inscrire(mairie, nom=nom)
        _plafonds(par_compte=2)
        reponse = client.get("/api/personnes-vulnerables/")
        assert reponse.status_code == 429
        assert "Alpha" not in str(reponse.data)

    def test_le_pdf_ouvre_le_registre(self, create_user, mairie, maire):
        client, _ = _teneur(create_user, mairie, maire)
        _inscrire(mairie, nom="Pdfnom")
        local = _plafonds()
        reponse = client.get("/api/personnes-vulnerables/pdf/", {"commune_code": COMMUNE_CODE})
        assert reponse.status_code == 200
        assert local.ouvertes == 1

    def test_creer_une_fiche_a_une_adresse_exacte_du_releve_la_rattache_aussitot(self, create_user, mairie, maire):
        from django.contrib.gis.geos import Point
        from core.models import AdresseSimuleeInondation
        AdresseSimuleeInondation.objects.create(commune_code=COMMUNE_CODE, adresse="4 Rue du Bourg 38185 Grenoble",
                                                ban_id="38185_0001_00004", location=Point(5.72, 45.18, srid=4326))
        client, _ = _teneur(create_user, mairie, maire)
        cree = client.post("/api/personnes-vulnerables/", {
            "nom": "Lien", "prenom": "J", "adresse": "4, rue du Bourg", "commune_code": COMMUNE_CODE,
            "mode_consentement": "VOLONTAIRE"}, format="json")
        assert cree.status_code == 201, cree.data
        assert PersonneVulnerable.objects.get(pk=cree.data["id"]).adresse_ban_id == "38185_0001_00004"

    def test_la_carte_situe_les_fiches_rattachees_sans_rien_ouvrir(self, create_user, mairie, maire):
        from django.contrib.gis.geos import Point
        from core.models import AdresseSimuleeInondation
        for i in range(6):
            AdresseSimuleeInondation.objects.create(
                commune_code=COMMUNE_CODE, adresse=f"{i + 1} Rue du Bourg 38185 Grenoble",
                ban_id=f"38185_0001_0000{i + 1}", location=Point(5.72 + i * 0.0001, 45.18, srid=4326))
        _inscrire(mairie, adresse="ne correspond à rien", adresse_ban_id="38185_0001_00002")
        client, _ = _teneur(create_user, mairie, maire)
        local = _plafonds()
        reponse = client.get("/api/personnes-vulnerables/secteurs/", {"commune_code": COMMUNE_CODE})
        assert reponse.status_code == 200 and reponse.data["situees"] == 1
        assert local.ouvertes == 0


# ── Le coffre en conteneur : le même, par HTTP ─────────────────────────────────────────────

@pytest.fixture
def serveur_coffre(settings, tmp_path):
    privee, publique = noyau.nouvelle_paire()
    journal = tmp_path / "coffre.jsonl"
    c = noyau.Coffre(privee, noyau.Plafonds(par_compte=2), noyau.Journal(str(journal)))
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), fabriquer_gestionnaire(c, "jeton-de-test", str(journal)))
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    settings.COFFRE_CLE_PUBLIQUE = publique
    settings.COFFRE_CLE_PRIVEE = ""                      # le backend de production n'a pas la clé privée
    settings.COFFRE_URL = f"http://127.0.0.1:{serveur.server_address[1]}"
    settings.COFFRE_JETON = "jeton-de-test"
    yield c, serveur, journal
    serveur.shutdown()
    serveur.server_close()


@pytest.mark.django_db
class TestCoffreHTTP:
    def test_ouverture_par_le_service(self, serveur_coffre, create_user, mairie, maire):
        c, _, journal = serveur_coffre
        client, user = _teneur(create_user, mairie, maire)
        _inscrire(mairie, nom="Parhttp")
        reponse = client.get("/api/personnes-vulnerables/")
        assert reponse.status_code == 200 and "Parhttp" in str(reponse.data)
        ligne = json.loads(journal.read_text().splitlines()[-1])
        assert ligne["resultat"] == "ouvert" and ligne["utilisateur"] == str(user.pk) and ligne["fiches"] == 1
        assert "Parhttp" not in journal.read_text()

    def test_plafond_par_http(self, serveur_coffre, create_user, mairie, maire):
        client, _ = _teneur(create_user, mairie, maire)
        for nom in ("A", "B", "C"):
            _inscrire(mairie, nom=nom)
        assert client.get("/api/personnes-vulnerables/").status_code == 429

    def test_mauvais_jeton(self, serveur_coffre, settings, create_user, mairie, maire):
        settings.COFFRE_JETON = "faux"
        client, _ = _teneur(create_user, mairie, maire)
        _inscrire(mairie)
        assert client.get("/api/personnes-vulnerables/").status_code == 503

    def test_coffre_arrete_503_mais_la_carte_reste_servie(self, serveur_coffre, create_user, mairie, maire):
        from django.contrib.gis.geos import Point
        from core.models import AdresseSimuleeInondation
        _, serveur, _ = serveur_coffre
        for i in range(6):
            AdresseSimuleeInondation.objects.create(
                commune_code=COMMUNE_CODE, adresse=f"{i + 1} Rue du Bourg 38185 Grenoble",
                ban_id=f"38185_0001_0000{i + 1}", location=Point(5.72 + i * 0.0001, 45.18, srid=4326))
        _inscrire(mairie, adresse="x", adresse_ban_id="38185_0001_00003")
        client, _ = _teneur(create_user, mairie, maire)
        serveur.shutdown()
        serveur.server_close()
        reponse = client.get("/api/personnes-vulnerables/")
        assert reponse.status_code == 503 and "PDF" in str(reponse.data)
        carte = client.get("/api/personnes-vulnerables/secteurs/", {"commune_code": COMMUNE_CODE})
        assert carte.status_code == 200 and carte.data["situees"] == 1

    def test_sante_et_metriques(self, serveur_coffre):
        import urllib.request
        from django.conf import settings
        c, _, _ = serveur_coffre
        with urllib.request.urlopen(settings.COFFRE_URL + "/sante") as r:
            assert r.status == 200
        with urllib.request.urlopen(settings.COFFRE_URL + "/metrics") as r:
            texte = r.read().decode()
        assert "coffre_fiches_ouvertes_total 0" in texte and "coffre_plafond_global" in texte


# ── Pièces d'identité ──────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestPiecesIdentite:
    def _piece(self, create_user, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        candidat = create_user(username="candidat-coffre@test.fr", email="candidat-coffre@test.fr")
        piece = PieceIdentiteReserve(utilisateur=candidat)
        piece.permis_recto.save("recto.png", ContentFile(PNG), save=False)
        piece.save()
        return candidat, piece

    def test_le_fichier_est_scelle_sur_le_disque(self, create_user, settings, tmp_path):
        _, piece = self._piece(create_user, settings, tmp_path)
        with open(piece.permis_recto.path, "rb") as f:
            brut = f.read()
        assert brut.startswith(b"CF1\n") and PNG not in brut

    def test_le_titulaire_telecharge_son_fichier_en_clair(self, create_user, settings, tmp_path):
        candidat, piece = self._piece(create_user, settings, tmp_path)
        client = APIClient()
        client.force_authenticate(user=candidat)
        reponse = client.get(f"/api/pieces-identite-reserve/{piece.id}/telecharger-recto/")
        assert reponse.status_code == 200
        assert b"".join(reponse.streaming_content) == PNG

    def test_hors_contexte_le_stockage_refuse(self, create_user, settings, tmp_path):
        _, piece = self._piece(create_user, settings, tmp_path)
        with pytest.raises(coffre.CoffreRefus):
            PieceIdentiteReserve.objects.get(pk=piece.pk).permis_recto.open("rb")

    def test_plafond_de_fichiers(self, create_user, settings, tmp_path):
        candidat, piece = self._piece(create_user, settings, tmp_path)
        _plafonds(fichiers_par_compte=2)
        client = APIClient()
        client.force_authenticate(user=candidat)
        url = f"/api/pieces-identite-reserve/{piece.id}/telecharger-recto/"
        assert [client.get(url).status_code for _ in range(3)] == [200, 200, 429]
