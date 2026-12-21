"""Alertes du territoire dans tout l'outre-mer (21/12/2026) : chaque bassin a ses phases
cycloniques, la préfecture déclare dans les départements d'outre-mer, pas de cyclone en Guyane."""
from unittest import mock

import pytest
from rest_framework.test import APIClient

from core import alertes_naturelles, alertes_territoire
from core.models import Commune, ContactInstitution, Institution, InstitutionType, Notification


def _type(code):
    return InstitutionType.objects.filter(code__iexact=code).first() or \
        InstitutionType.objects.create(code=code, libelle=code)


def _commune(code, nom, dep):
    Commune.objects.update_or_create(code=code, defaults={
        "nom": nom, "departement_code": dep, "region_code": "0" + dep[-1],
        "centre_latitude": 16.0, "centre_longitude": -61.7})


def _membre(create_user, institution, nom, type_compte="AUT_LOCALE"):
    personne = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type=type_compte)
    personne.institution = institution
    personne.save()
    ContactInstitution.objects.create(institution=institution, utilisateur=personne, actif=True,
                                      contact_principal=True)
    return personne


@pytest.fixture
def guadeloupe(db, create_user):
    _commune("97105", "Basse-Terre", "971")
    _commune("97120", "Pointe-à-Pitre", "971")
    _commune("97302", "Cayenne", "973")
    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        prefecture = Institution.objects.create(nom="Préfecture de Guadeloupe essai", type=_type("prefecture"),
                                                commune_code="97105", departement_code="971")
        mairie = Institution.objects.create(nom="Mairie de Pointe-à-Pitre essai", type=_type("MAIRIE"),
                                            commune_code="97120", departement_code="971")
        guyane = Institution.objects.create(nom="Préfecture de Guyane essai", type=_type("prefecture"),
                                            commune_code="97302", departement_code="973")
    return {"prefecture": _membre(create_user, prefecture, "pref971"),
            "mairie": _membre(create_user, mairie, "pap"), "mairie_inst": mairie,
            "guyane": _membre(create_user, guyane, "pref973")}


def _client(personne):
    client = APIClient()
    client.force_authenticate(personne)
    return client


def test_chaque_bassin_a_ses_phases():
    assert list(alertes_territoire.niveaux_de("988")["CYCLONE"]) == ["PRE_ALERTE", "ALERTE_1", "ALERTE_2", "SAUVEGARDE"]
    assert list(alertes_territoire.niveaux_de("972")["CYCLONE"]) == ["JAUNE", "ORANGE", "ROUGE", "VIOLET", "GRIS"]
    assert list(alertes_territoire.niveaux_de("974")["CYCLONE"])[-2:] == ["ALERTE_VIOLETTE", "SAUVEGARDE"]
    assert set(alertes_territoire.niveaux_de("973")) == {"TSUNAMI"}
    assert set(alertes_territoire.niveaux_de("975")) == {"TSUNAMI"}
    assert alertes_territoire.niveaux_de("33") == {}
    # Même échelle pour le moteur : le rouge vaut l'alerte de niveau 2.
    assert alertes_territoire.rang("CYCLONE", "ROUGE") == alertes_territoire.rang("CYCLONE", "ALERTE_2") == 3


@pytest.mark.django_db
def test_la_prefecture_de_guadeloupe_declare_et_la_mairie_est_prevenue(guadeloupe, django_capture_on_commit_callbacks):
    client = _client(guadeloupe["prefecture"])
    donnees = client.get("/api/territoire/alertes/").data
    assert donnees["territoire"] == "971" and donnees["peut_declarer"] is True
    assert [n["code"] for n in donnees["niveaux"]["CYCLONE"]][0] == "JAUNE"
    assert {c["nom"] for c in donnees["communes"]} == {"Basse-Terre", "Pointe-à-Pitre"}
    with django_capture_on_commit_callbacks(execute=True):
        reponse = client.post("/api/territoire/alertes/", {
            "territoire": "971", "nature": "CYCLONE", "niveau": "ROUGE", "nom": "Essai"}, format="json")
    assert reponse.status_code == 201, reponse.data
    assert reponse.data["consigne"].startswith("Protégez-vous")
    notification = Notification.objects.get(utilisateur=guadeloupe["mairie"])
    assert notification.titre == "Vigilance rouge cyclone : protégez-vous : Essai"
    assert "(Guadeloupe)" in notification.message


@pytest.mark.django_db
def test_une_phase_d_un_autre_bassin_est_refusee(guadeloupe):
    reponse = _client(guadeloupe["prefecture"]).post("/api/territoire/alertes/", {
        "territoire": "971", "nature": "CYCLONE", "niveau": "ALERTE_1"}, format="json")
    assert reponse.status_code == 400
    reponse = _client(guadeloupe["prefecture"]).post("/api/territoire/alertes/", {
        "territoire": "971", "nature": "CYCLONE", "niveau": "JAUNE", "communes": ["97302"]}, format="json")
    assert reponse.status_code == 400 and "hors du territoire" in reponse.data["error"]


@pytest.mark.django_db
def test_pas_de_cyclone_en_guyane(guadeloupe):
    client = _client(guadeloupe["guyane"])
    assert set(client.get("/api/territoire/alertes/").data["niveaux"]) == {"TSUNAMI"}
    assert client.post("/api/territoire/alertes/", {
        "territoire": "973", "nature": "CYCLONE", "niveau": "JAUNE"}, format="json").status_code == 400
    assert client.post("/api/territoire/alertes/", {
        "territoire": "973", "nature": "TSUNAMI", "niveau": "VIGILANCE"}, format="json").status_code == 201


@pytest.mark.django_db
def test_ni_la_mairie_ni_la_prefecture_d_un_autre_territoire(guadeloupe):
    assert _client(guadeloupe["mairie"]).post("/api/territoire/alertes/", {
        "territoire": "971", "nature": "CYCLONE", "niveau": "JAUNE"}, format="json").status_code == 403
    assert _client(guadeloupe["guyane"]).post("/api/territoire/alertes/", {
        "territoire": "971", "nature": "CYCLONE", "niveau": "JAUNE"}, format="json").status_code == 403


@pytest.mark.django_db
def test_l_administrateur_choisit_le_territoire(guadeloupe, create_user):
    admin = create_user(username="admin-om@test.fr", email="admin-om@test.fr", type="ADMIN")
    donnees = _client(admin).get("/api/territoire/alertes/?territoire=974").data
    assert donnees["peut_declarer"] is True
    assert "ALERTE_VIOLETTE" in [n["code"] for n in donnees["niveaux"]["CYCLONE"]]
    assert {"971", "974", "988"} <= {t["code"] for t in donnees["territoires"]}
    assert _client(admin).get("/api/territoire/alertes/?territoire=33").data["peut_declarer"] is False


@pytest.mark.django_db
def test_le_catalogue_des_departements_d_outre_mer(guadeloupe):
    codes = {p.code for p in alertes_naturelles.catalogue_de(guadeloupe["mairie_inst"])}
    assert {"CYCLONE", "TSUNAMI", "VIGILANCE_METEO"} <= codes
    cayenne = Institution.objects.get(nom="Préfecture de Guyane essai")
    codes = {p.code for p in alertes_naturelles.catalogue_de(cayenne)}
    assert "TSUNAMI" in codes and "CYCLONE" not in codes


@pytest.mark.django_db
@pytest.mark.parametrize("territoire", alertes_territoire.TERRITOIRES_DECLARANTS)
def test_chaque_phase_de_chaque_territoire_s_enregistre(territoire, create_user):
    """La colonne `niveau` était trop courte pour les phases de l'océan Indien (21/12/2026)."""
    admin = create_user(username="admin-om@test.fr", email="admin-om@test.fr", type="ADMIN")
    client = _client(admin)
    for nature, phases in alertes_territoire.niveaux_de(territoire).items():
        alerte = None
        for niveau in [*phases, "LEVEE"]:
            reponse = client.post("/api/territoire/alertes/", {
                "territoire": territoire, "nature": nature, "niveau": niveau,
                **({"alerte": alerte} if alerte else {})}, format="json")
            assert reponse.status_code == 201, (territoire, niveau, reponse.data)
            alerte = reponse.data["id"]
