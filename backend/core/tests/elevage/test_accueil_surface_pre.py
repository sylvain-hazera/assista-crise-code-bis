"""Un pré se décrit par sa surface (Sylvain, 12/12/2026) : le propriétaire connaît ses hectares,
pas le nombre de bêtes que la commune peut y mettre. La surface se partage entre espèces."""
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core import elevage
from core.models import AccueilAnimaux, LotAnimaux, StatutTransfert, TransfertAnimaux

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def geo():
    with mock.patch("core.geo_lookup.commune_code_from_point", return_value="29026"), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value={}):
        yield


@pytest.fixture
def particulier(create_user):
    return create_user(username="pre@example.org", email="pre@example.org")


def _client(u):
    c = APIClient(); c.force_authenticate(u); return c


def _arrivee(accueil, espece, n):
    lot = LotAnimaux.objects.create(espece=espece, nombre_tetes=n, location=Point(-3.98, 48.19, srid=4326))
    TransfertAnimaux.objects.create(lot=lot, accueil=accueil, tetes_prevues=n, tetes_chargees=n,
                                    tetes_arrivees=n, statut=StatutTransfert.ARRIVE)


def test_un_pre_se_declare_par_sa_surface(particulier):
    r = _client(particulier).post("/api/animaux/accueils/", {"nom": "Pré du Moulin", "latitude": 48.19,
                                                              "longitude": -3.98, "type_accueil": "PRE",
                                                              "surface_ha": 2}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["occupation"]["estimation_pre"]["EQUIDES"] == 4
    assert r.data["occupation"]["estimation_pre"]["OVINS"] == 20
    assert "PORCINS" not in r.data["occupation"]["estimation_pre"]   # pas dans un pré ordinaire


def test_un_pre_sans_surface_est_refuse(particulier):
    r = _client(particulier).post("/api/animaux/accueils/", {"nom": "Pré", "latitude": 48.19, "longitude": -3.98,
                                                              "type_accueil": "PRE",
                                                              "capacites": {"EQUIDES": 6}}, format="json")
    assert r.status_code == 400 and "surface_ha" in r.data


def test_des_box_se_declarent_en_tetes(particulier):
    c = _client(particulier)
    r = c.post("/api/animaux/accueils/", {"nom": "Écuries", "latitude": 48.19, "longitude": -3.98,
                                          "type_accueil": "BOX"}, format="json")
    assert r.status_code == 400 and "capacites" in r.data
    r = c.post("/api/animaux/accueils/", {"nom": "Écuries", "latitude": 48.19, "longitude": -3.98,
                                          "type_accueil": "BOX", "capacites": {"EQUIDES": 6}}, format="json")
    assert r.status_code == 201 and r.data["occupation"]["places_libres"] == {"EQUIDES": 6}


def test_la_surface_se_partage_entre_especes():
    a = AccueilAnimaux.objects.create(nom="Pré", location=Point(-3.98, 48.19, srid=4326), type_accueil="PRE",
                                      surface_ha=3)
    _arrivee(a, "EQUIDES", 2)     # 1 ha
    _arrivee(a, "OVINS", 10)      # 1 ha
    occ = elevage.occupation(a)
    assert occ["surface_libre_ha"] == 1.0
    assert occ["places_libres"]["EQUIDES"] == 2 and occ["places_libres"]["OVINS"] == 10


def test_mixte_remplit_les_batiments_puis_le_pre():
    a = AccueilAnimaux.objects.create(nom="Haras", location=Point(-3.98, 48.19, srid=4326), type_accueil="MIXTE",
                                      surface_ha=1, capacites={"EQUIDES": 4})
    _arrivee(a, "EQUIDES", 5)     # 4 au box, 1 au pré (0,5 ha)
    occ = elevage.occupation(a)
    assert occ["surface_libre_ha"] == 0.5
    assert occ["places_libres"]["EQUIDES"] == 1


def test_mise_a_jour_de_la_surface_en_saison(particulier):
    a = AccueilAnimaux.objects.create(nom="Pré", location=Point(-3.98, 48.19, srid=4326), type_accueil="PRE",
                                      surface_ha=4, cree_par=particulier)
    r = _client(particulier).post(f"/api/animaux/accueils/{a.id}/confirmer/", {"surface_ha": 1.5}, format="json")
    assert r.status_code == 200 and r.data["surface_ha"] == 1.5 and r.data["confirme_le"]
    assert elevage.description_places(AccueilAnimaux.objects.get(id=a.id)) == "pré de 1.5 ha"
