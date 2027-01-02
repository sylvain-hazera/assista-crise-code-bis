"""Une crise déclarée pour des départements, une région ou le pays (02/01/2027) : son contour et son
lieu se déduisent, et cette étendue ne donne aucun droit de plus à une commune."""
import json

import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core import adhesion_association, cloture_crise, referentiel_adresses, territoire_crise
from core.besoins_ecoute import besoins_a_lecoute
from core.models import (
    Besoin, Commune, ContactInstitution, Crisis, Departement, ImplicationInstitution, Institution, InstitutionType,
)

pytestmark = pytest.mark.django_db
MORIZES, LEGE, BORDEAUX, LILLE = "33294", "33236", "33063", "59350"


@pytest.fixture(autouse=True)
def communes(db):
    territoire_crise._regions.cache_clear()
    for code, nom, lat, lon, region in ((MORIZES, "Morizès", 44.61, -0.09, "75"), (LEGE, "Lège-Cap-Ferret", 44.79, -1.15, "75"),
                                        (BORDEAUX, "Bordeaux", 44.84, -0.58, "75"), (LILLE, "Lille", 50.63, 3.06, "32")):
        Commune.objects.update_or_create(code=code, defaults=dict(
            nom=nom, centre_latitude=lat, centre_longitude=lon, departement_code=code[:2], region_code=region))


def _client(create_user, nom, type_="AUT_LOCALE", institution=None):
    user = create_user(username=f"{nom}@t.fr", email=f"{nom}@t.fr", type=type_)
    if institution is not None:
        ContactInstitution.objects.create(institution=institution, utilisateur=user, actif=True)
        type(user).objects.filter(pk=user.pk).update(institution=institution)
        user.refresh_from_db()
    client = APIClient()
    client.force_authenticate(user=user)
    client.compte = user
    return client


def _institution(code_type, commune, niveau="commune", public=True):
    t, _ = InstitutionType.objects.get_or_create(code=code_type, defaults={"libelle": code_type, "est_public": public})
    i = Institution.objects.create(nom=f"{code_type} {commune}", type=t, commune_code=commune, departement_code=commune[:2], region_code="75")
    Institution.objects.filter(pk=i.pk).update(secteur_niveau_effectif=niveau)
    i.refresh_from_db()
    return i


@pytest.fixture
def admin(create_user):
    return _client(create_user, "admin", "ADMIN")


def _declarer(client, departements, **plus):
    # Comme le formulaire : multipart, liste en JSON, sans lieu.
    return client.post("/api/crises/", {"name": "Tempête Éric", "type": "INONDATION",
                                        "zone_departements": json.dumps(departements), **plus})


def _crise(admin, departements):
    r = _declarer(admin, departements)
    assert r.status_code == 201, r.data
    return Crisis.objects.get(pk=r.data["id"])


def _rejoindre(client, crise, institution, besoin):
    r = client.post("/api/implications-crises/", {
        "crise": str(crise.pk), "institution": str(institution.pk), "type_implication": "ACTEUR",
        "themes": [str(besoin.pk)], "responsable": str(client.compte.pk)}, format="json")
    assert (r.status_code, r.data.get("statut")) == (201, "VALIDEE"), r.data
    crise.refresh_from_db()


def test_un_departement_suffit_a_situer_la_crise(admin):
    r = _declarer(admin, ["33"])
    assert r.status_code == 201, r.data
    assert (r.data["territoire"], r.data["commune"]) == ("Gironde", "Gironde")
    crise = Crisis.objects.get(pk=r.data["id"])
    assert crise.zone_secteurs.contains(crise.location)
    assert crise.zone_secteurs.contains(Point(-1.15, 44.79, srid=4326))
    assert not crise.zone_secteurs.contains(Point(3.06, 50.63, srid=4326))


def test_region_pays_et_noms(admin):
    region = next(r for r in admin.get("/api/crises/territoires/").data["regions"] if r["code"] == "75")
    assert len(region["departements"]) == 12
    assert _crise(admin, region["departements"]).zone_departements == region["departements"]
    assert territoire_crise.libelle(Crisis(zone_departements=region["departements"])) == "Nouvelle-Aquitaine"
    assert territoire_crise.libelle(Crisis(zone_departements=["33", "40"])) == "Gironde, Landes"
    assert territoire_crise.libelle(Crisis(zone_departements=sorted(territoire_crise.metropole()))) == "France métropolitaine"
    r = _declarer(admin, sorted(territoire_crise.DEPARTEMENTS))
    assert r.status_code == 201 and r.data["territoire"] == "Toute la France"
    assert 42 < r.data["latitude"] < 51 and -5 < r.data["longitude"] < 8      # en métropole, pas dans l'Atlantique
    assert len(json.dumps(r.data["zone_secteurs_geojson"])) < 250_000


def test_refus(admin, create_user):
    assert _declarer(admin, []).status_code == 400                 # ni lieu ni territoire
    assert _declarer(admin, ["33", "999"]).status_code == 400
    mairie = _client(create_user, "maire", institution=_institution("MAIRIE", MORIZES))
    assert _declarer(mairie, ["33"]).status_code == 403
    assert mairie.get("/api/crises/territoires/").data["peut_declarer"] is False
    assert not Crisis.objects.exists()


def test_une_mairie_n_ecoute_que_chez_elle(admin, create_user):
    crise, besoin = _crise(admin, ["33", "59"]), Besoin.objects.create(nom="Pompage du territoire")
    mairie = _institution("MAIRIE", MORIZES)
    _rejoindre(_client(create_user, "maire", institution=mairie), crise, mairie, besoin)
    assert besoin in besoins_a_lecoute(crise, MORIZES)
    assert not besoins_a_lecoute(crise, LEGE).exists() and not besoins_a_lecoute(crise, LILLE).exists()
    # Le conseil départemental, lui, écoute tout son département, et pas celui d'à côté.
    cd = _institution("CG", BORDEAUX, "departement")
    _rejoindre(_client(create_user, "cd", institution=cd), crise, cd, besoin)
    assert besoin in besoins_a_lecoute(crise, LEGE)
    assert not besoins_a_lecoute(crise, LILLE).exists()


def test_une_mairie_n_accepte_une_association_que_chez_elle(admin, create_user):
    crise, besoin = _crise(admin, ["33"]), Besoin.objects.create(nom="Accueil du territoire")
    mairie = _institution("MAIRIE", MORIZES)
    client = _client(create_user, "maire", institution=mairie)
    _rejoindre(client, crise, mairie, besoin)
    association = _institution("AASC", BORDEAUX, public=False)
    aide = ImplicationInstitution.objects.create(crise=crise, institution=association, type_implication="ACTEUR", statut="EN_ATTENTE")
    aide.themes.add(besoin)
    assert client.get(f"/api/implications-crises/{aide.pk}/zone-delegable/").data["couvre_toute_la_crise"] is False
    r = client.post(f"/api/implications-crises/{aide.pk}/valider/", {}, format="json")
    assert r.status_code == 200, r.data
    aide.refresh_from_db()
    assert (aide.statut, aide.communes) == ("VALIDEE", [MORIZES])       # jamais [] : ce serait tout le département


def test_changer_les_departements_et_fermer_pour_toutes(admin, create_user, rf):
    crise, besoin = _crise(admin, ["33", "59"]), Besoin.objects.create(nom="Secours du territoire")
    mairie, prefecture = _institution("MAIRIE", MORIZES), _institution("PREFECTURE", BORDEAUX, "departement")
    maire = _client(create_user, "maire", institution=mairie)
    _rejoindre(maire, crise, mairie, besoin)
    prefet = _client(create_user, "prefet", institution=prefecture)
    for client in (maire, prefet):
        r = client.patch(f"/api/crises/{crise.pk}/", {"zone_departements": ["33"]}, format="json")
        assert r.status_code == 403, r.data
    demande = rf.get("/")
    demande.user = prefet.compte
    assert cloture_crise.situation(demande, crise)["pour_toutes"] is False
    r = admin.patch(f"/api/crises/{crise.pk}/", {"zone_departements": ["33"]}, format="json")
    assert r.status_code == 200 and r.data["territoire"] == "Gironde"
    crise.refresh_from_db()
    assert not crise.zone_secteurs.contains(Point(3.06, 50.63, srid=4326))
    demande = rf.get("/")
    demande.user = prefet.compte
    assert cloture_crise.situation(demande, crise)["pour_toutes"] is True


def test_la_mairie_du_territoire_est_invitee_a_rejoindre(admin, create_user):
    _crise(admin, ["33"])
    maire = _client(create_user, "maire", institution=_institution("MAIRIE", LEGE))
    (ligne,) = maire.get("/api/crises/candidatures/?distance=1").data["crises"]
    assert ligne["commune"] == "Gironde"
    assert ligne["situation"]["dans_la_zone"] and not ligne["situation"]["loin"]


def test_proximite_dans_tout_le_territoire(admin, create_user):
    crise = _crise(admin, sorted(territoire_crise.metropole()))
    client = _client(create_user, "secours", "SECOURS", _institution("SDIS", LILLE, "departement"))
    r = client.get("/api/crises/proximite/?lat=50.63&lon=3.06")
    assert [c["id"] for c in r.data["crises"]] == [str(crise.pk)], r.data
    assert client.get("/api/crises/proximite/?lat=14.6&lon=-61").data["crises"] == []


def test_ni_adresses_du_pays_ni_association_ecartee():
    pays = Crisis(name="x", zone_communes=[MORIZES], zone_departements=sorted(territoire_crise.DEPARTEMENTS))
    assert referentiel_adresses.communes_de_crise(pays) == {MORIZES}
    association = _institution("AASC", BORDEAUX, public=False)
    association.echelon_intervention = "DEPARTEMENT"
    assert adhesion_association.crise_dans_etendue(association, Crisis(name="x", zone_departements=["33"]))
    assert not adhesion_association.crise_dans_etendue(association, Crisis(name="x", zone_departements=["59"]))
    association.echelon_intervention = "REGION"
    assert Departement.objects.filter(code="40", region_code="75").exists()
    assert adhesion_association.crise_dans_etendue(association, Crisis(name="x", zone_departements=["40"]))


def _dossier(crise, commune):
    from core.models import Dossier, Request, RequestType
    nature, _ = RequestType.objects.get_or_create(type="Pompage du territoire")
    demande = Request.objects.create(request_type=nature, title="Cave inondée", description="x", crisis=crise, commune_code=commune,
                                     consignes_acces="Digicode 1234", location="POINT (-0.5 44.7)")
    return Dossier.objects.create(crise=crise, demande=demande, numero=f"DOS-{demande.pk.hex[:8]}")


@pytest.mark.parametrize("etendue", [["33"], None])
def test_le_dossier_de_la_voisine_reste_chez_elle(admin, create_user, rf, etendue):
    """Par identifiant aussi, et sur une crise commune ordinaire comme sur une crise départementale."""
    from core import consignes_acces, role_crise
    besoin = Besoin.objects.create(nom="Secours chez soi")
    crise = _crise(admin, etendue) if etendue else Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-0.09 44.61)")
    a, b, cd = _institution("MAIRIE", MORIZES), _institution("MAIRIE", LEGE), _institution("CG", BORDEAUX, "departement")
    clients = {i.pk: _client(create_user, f"c{n}", institution=i) for n, i in enumerate((a, b, cd))}
    for i in (a, b, cd):
        _rejoindre(clients[i.pk], crise, i, besoin)
    chez_b, chez_a, sans_mairie = _dossier(crise, LEGE), _dossier(crise, MORIZES), _dossier(crise, BORDEAUX)

    def peut(institution, dossier):
        demande = rf.get("/")
        demande.user = clients[institution.pk].compte
        return (role_crise.peut_reguler(demande, dossier), role_crise.peut_voir_dossier(demande, dossier, lambda: False),
                consignes_acces.lisibles(demande, dossier))
    assert peut(a, chez_a) == peut(b, chez_b) == peut(cd, chez_b) == (True, True, True)
    assert peut(a, chez_b) == (False, False, False)
    # Personne n'a engagé cette commune : sur une crise locale, celles qui pilotent la suivent encore.
    assert peut(a, sans_mairie) == ((False,) * 3 if etendue else (True,) * 3)


def test_etendue_et_perimetre_de_lecture(admin, create_user, rf):
    from core import role_crise, zone_scoping
    crise, besoin = _crise(admin, ["33", "59"]), Besoin.objects.create(nom="Secours étendu")
    sdis, mairie = _institution("SDIS", BORDEAUX, "departement"), _institution("MAIRIE", MORIZES)
    for nom, institution in (("sdis", sdis), ("maire", mairie)):
        client = _client(create_user, nom, institution=institution)
        _rejoindre(client, crise, institution, besoin)
        demande = rf.get("/")
        demande.user = client.compte
        assert ("departement", "59") not in zone_scoping.viewer_perimetre(demande)
        assert role_crise.crises_suivies(demande, [crise.pk]) == []
        assert role_crise.crises_etendues(demande, [crise.pk]) == [crise.pk]
        assert client.patch(f"/api/crises/{crise.pk}/", {"name": "Autre"}, format="json").status_code == 403


def test_equipe_sans_zone_chez_elle_seulement(admin):
    from core.affectation_dossiers import team_zone_specificity
    from core.models import Team
    crise = _crise(admin, ["33", "59"])
    equipe = Team.objects.create(name="Réserve", institution=_institution("MAIRIE", MORIZES))
    assert team_zone_specificity(equipe, _dossier(crise, MORIZES).demande) == 0
    assert team_zone_specificity(equipe, _dossier(crise, LILLE).demande) is None


def test_la_derniere_mairie_ferme_une_crise_d_un_departement(admin, create_user):
    crise, besoin = _crise(admin, ["33"]), Besoin.objects.create(nom="Fin de crise")
    mairie = _institution("MAIRIE", MORIZES)
    client = _client(create_user, "maire", institution=mairie)
    _rejoindre(client, crise, mairie, besoin)
    assert client.get(f"/api/crises/{crise.pk}/mes-droits/").data["cloturer_pour_toutes"] is True
