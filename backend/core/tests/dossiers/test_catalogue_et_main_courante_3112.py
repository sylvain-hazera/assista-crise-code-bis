"""31/12/2026 : catalogue complété à la volée, et main courante sans les canaux radio publics."""
import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core.models import (
    CanalMeshCore, Commune, Competence, ContactInstitution, Crisis, Dossier, Institution, InstitutionType, JournalCollectivite,
    MaterielCatalogue, MaterielPoint, PointOperationnel, PointType, Team, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user=user)
    return c


def _mairie(nom, code, dep):
    Commune.objects.update_or_create(code=code, defaults={"nom": nom, "departement_code": dep, "region_code": "0" + dep})
    t, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie", "est_public": True})
    inst = Institution.objects.create(nom=f"Mairie {nom}", type=t, commune_code=code, environment="PROD")
    u = User.objects.create_user(username=f"{nom}@t.test", email=f"{nom}@t.test", password="x", type="AUT_LOCALE",
                                 institution=inst, enabled=True)
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True, environment="PROD")
    return inst, u


@pytest.fixture
def monde(db):
    quimper, maire = _mairie("quimper", "29232", "29")
    _pessac, autre = _mairie("pessac", "33318", "33")
    admin = User.objects.create_user(username="adm@t.test", email="adm@t.test", password="x", type="ADMIN", enabled=True)
    crise = Crisis.objects.create(name="Odet", type="INONDATION", location=Point(-4.1, 48, srid=4326),
                                  zone_communes=["29232"], environment="PROD")
    return dict(quimper=quimper, maire=maire, autre=autre, admin=admin, crise=crise)


def _noms(user, url, **params):
    return {x["nom"] for x in _client(user).get(url, params, **PROD).data}


@pytest.mark.parametrize("url", ["/api/competences/", "/api/materiels-catalogue/"])
class TestCatalogue:
    def _ajouter(self, monde, url, nom="Barque plate", qui="maire"):
        return _client(monde[qui]).post(url, {"nom": nom, "crise": str(monde["crise"].pk)}, format="json", **PROD)

    def test_sert_tout_de_suite_mais_a_sa_crise_seulement(self, monde, url):
        r = self._ajouter(monde, url)
        assert r.status_code == 201 and r.data["a_valider"] is True and "crise_origine" not in r.data
        assert "Barque plate" in _noms(monde["maire"], url) and "Barque plate" in _noms(monde["admin"], url)
        assert "Barque plate" not in _noms(monde["autre"], url)
        assert "Barque plate" not in _noms(monde["autre"], url, q="barque")
        assert "Barque plate" not in _noms(None, url)

    def test_on_ne_se_valide_pas_soi_meme(self, monde, url):
        r = _client(monde["maire"]).post(url, {"nom": "Radeau", "a_valider": False}, format="json", **PROD)
        assert r.data["a_valider"] is True
        for geste in ("garder", "retirer", "fusionner"):
            assert _client(monde["maire"]).post(f"{url}{r.data['id']}/{geste}/", {}, format="json", **PROD).status_code == 403
        assert _client(monde["maire"]).get(f"{url}a-valider/", **PROD).status_code == 403
        assert _client().get(f"{url}a-valider/", **PROD).status_code in (401, 403)

    def test_un_visiteur_ne_remplit_pas_les_listes(self, monde, url):
        r = _client().post(url, {"nom": "Nimporte quoi"}, format="json", **PROD)
        assert r.status_code == 201 and r.data["a_valider"] is True
        assert "Nimporte quoi" not in _noms(monde["maire"], url) and "Nimporte quoi" in _noms(monde["admin"], url)

    def test_l_administrateur_garde_ou_retire(self, monde, url):
        ident = self._ajouter(monde, url).data["id"]
        a = _client(monde["admin"])
        (ligne,) = [x for x in a.get(f"{url}a-valider/", **PROD).data if x["id"] == ident]
        assert ligne["crise"] == "Odet" and ligne["institution"] == "Mairie quimper" and ligne["crise_en_cours"] is True
        assert a.post(f"{url}{ident}/garder/", {}, format="json", **PROD).status_code == 200
        assert "Barque plate" in _noms(monde["autre"], url)
        assert a.post(f"{url}{ident}/retirer/", {}, format="json", **PROD).status_code == 400   # déjà gardée
        inutile = self._ajouter(monde, url, "Faute de frape").data["id"]
        assert a.post(f"{url}{inutile}/retirer/", {}, format="json", **PROD).data == {"supprimee": True}

    def test_fusion_refusee_vers_rien_ou_vers_soi(self, monde, url):
        ident = self._ajouter(monde, url).data["id"]
        for vers in ("", "pas-un-uuid", ident):
            assert _client(monde["admin"]).post(f"{url}{ident}/fusionner/", {"vers": vers}, format="json", **PROD).status_code == 400

    def test_une_crise_etrangere_n_est_pas_retenue(self, monde, url):
        r = self._ajouter(monde, url, qui="autre")
        modele = Competence if "competences" in url else MaterielCatalogue
        assert r.status_code == 201 and modele.objects.get(pk=r.data["id"]).crise_origine is None


def test_la_fusion_reporte_les_dossiers_et_les_equipes(monde):
    bonne = Competence.objects.create(nom="Barque")
    double = Competence.objects.create(nom="Barqe", a_valider=True)
    dossier = Dossier.objects.create(crise=monde["crise"], competence=double, environment="PROD")
    seule, les_deux = (Team.objects.create(name=n, institution=monde["quimper"], environment="PROD") for n in "AB")
    seule.competences.add(double)
    les_deux.competences.add(bonne, double)
    r = _client(monde["admin"]).post(f"/api/competences/{double.pk}/fusionner/", {"vers": str(bonne.pk)}, format="json", **PROD)
    assert r.status_code == 200, r.data
    dossier.refresh_from_db()
    assert dossier.competence == bonne and not Competence.objects.filter(pk=double.pk).exists()
    assert list(seule.competences.all()) == [bonne] == list(les_deux.competences.all())


def test_fusion_de_materiels_deja_suivis_au_meme_centre(monde):
    bon, double = MaterielCatalogue.objects.create(nom="Lit essai"), MaterielCatalogue.objects.create(nom="Lits essai", a_valider=True)
    centre = PointOperationnel.objects.create(nom="Gymnase", crise=monde["crise"], type=PointType.objects.first(),
                                              location=Point(-4.1, 48, srid=4326), environment="PROD")
    for item in (bon, double):
        MaterielPoint.objects.create(point=centre, item=item, environment="PROD")
    a = _client(monde["admin"])
    assert a.post(f"/api/materiels-catalogue/{double.pk}/fusionner/", {"vers": str(bon.pk)}, format="json", **PROD).status_code == 400
    assert MaterielPoint.objects.filter(item=double).count() == 1                     # rien de perdu
    assert a.post(f"/api/materiels-catalogue/{double.pk}/retirer/", {}, format="json", **PROD).data == {"supprimee": False}
    double.refresh_from_db()
    assert double.actif is False and double.a_valider is False


def test_la_main_courante_range_a_part_les_canaux_publics(monde):
    CanalMeshCore.objects.create(nom="#odet-crue", crise=monde["crise"], environment="PROD")
    attendus = {
        "Reçu par radio sur « #test » : bonjour": True, "Reçu par radio sur « Public Channel » de X : salut": True,
        "Reçu par radio sur « Fr_BlaBla » : ça passe ?": True, "Reçu par radio sur « LongFast » : test": True,
        "Reçu par radio sur « Fr_EMCOM » : alerte": False, "Reçu par radio sur « #ac-crises » : annonce": False,
        "Reçu par radio sur « #odet-crue » : pont coupé": False, "Reçu par radio sur « AC-ALPHA » : sur place": False,
        "Reçu par radio de Yann : je rentre": False, "Entendu par radio sur « #odet-crue » : ok": False,
        "Émis par radio sur #test : essai": False, "Reçu par radio sur « #test » : ⚑ D-12 digue rompue": False,
        "Reçu par radio sur « Public Channel » : SOS bloqué au moulin": False,
    }
    for n, texte in enumerate(attendus, 1):
        JournalCollectivite.objects.create(institution=monde["quimper"], crise=monde["crise"], auteur=monde["maire"], numero=n,
                                           contenu=texte, origine="radio", environment="PROD")
    JournalCollectivite.objects.create(institution=monde["quimper"], crise=monde["crise"], auteur=monde["maire"], numero=99,
                                       contenu="Reçu par radio sur « #test » : cité par la cellule", origine="", environment="PROD")
    lus = _client(monde["maire"]).get(f"/api/journal-collectivite/?crise={monde['crise'].pk}", **PROD).data
    lus = lus if isinstance(lus, list) else lus["results"]
    assert {l["contenu"]: l["radio_publique"] for l in lus} == {**attendus, "Reçu par radio sur « #test » : cité par la cellule": False}


def test_aucune_migration_oubliee(db):
    from django.core.management import call_command
    call_command("makemigrations", "core", check=True, dry_run=True, verbosity=0)
