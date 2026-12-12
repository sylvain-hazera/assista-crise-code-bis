"""Maintien sur place (12/12/2026) — le cas de Châteauneuf-du-Faou pendant la tempête : un
élevage porcin qu'on ne déplace pas, tenu par un groupe électrogène (donc du gazole) et de l'eau
potable, apportés par des norias de camions-citernes."""
import datetime
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core import elevage
from core.models import (
    Crisis, Institution, InstitutionType, LivraisonAnimaux, LotAnimaux, Request, RequestType,
)

A = "29026"


@pytest.fixture(autouse=True)
def geo():
    with mock.patch("core.geo_lookup.commune_code_from_point", return_value=A), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value={}):
        yield


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Tempête", type="TEMPETE", location="POINT (-3.81 48.19)", zone_communes=[A])


@pytest.fixture
def maire(create_user):
    mairie = Institution.objects.create(nom="Mairie de Châteauneuf-du-Faou", commune_code=A,
                                        type=InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "M"})[0])
    u = create_user(username="maire@faou.fr", email="maire@faou.fr", type="AUT_LOCALE")
    u.institution = mairie
    u.save()
    c = APIClient()
    c.force_authenticate(user=u)
    return c


@pytest.fixture
def porcherie(crise):
    # 1 200 porcs : 18 000 L d'eau par jour, soit 750 L/h.
    return LotAnimaux.objects.create(espece="PORCINS", nombre_tetes=1200, location=Point(-3.81, 48.19, srid=4326),
                                     commune_code=A, crise=crise, autonomie="NON_EVACUABLE",
                                     detenteur_nom="GAEC de Niko", detenteur_telephone="0298000000")


@pytest.mark.django_db
class TestAutonomie:

    def test_heures_restantes_gazole_et_eau(self, porcherie):
        t0 = timezone.now()
        porcherie.electricite = "GROUPE"
        porcherie.groupe_conso_l_h = 10
        porcherie.save()
        elevage.releve(porcherie, carburant_l=200, eau_l=9000, maintenant=t0)
        a = elevage.autonomie(porcherie, t0 + datetime.timedelta(hours=4))
        assert (a["carburant"]["stock_l"], a["carburant"]["heures"]) == (160, 16.0)
        assert (a["eau"]["stock_l"], a["eau"]["heures"]) == (6000, 8.0)
        assert a["niveau"] == "BAS" and a["heures_min"] == 8.0

    def test_une_rotation_livree_remonte_le_stock(self, porcherie):
        t0 = timezone.now() - datetime.timedelta(hours=2)
        elevage.releve(porcherie, eau_l=3000, maintenant=t0)
        assert elevage.autonomie(porcherie)["eau"]["niveau"] == "CRITIQUE"
        l = LivraisonAnimaux.objects.create(lot=porcherie, nature="EAU", quantite=12000)
        elevage.avancer_livraison(l, "EN_ROUTE")
        elevage.avancer_livraison(l, "LIVREE", quantite=10000, personne="Niko")
        a = elevage.autonomie(porcherie)
        assert 11400 < a["eau"]["stock_l"] <= 11500  # 3 000 - 2 h x 750 + 10 000
        assert a["eau"]["niveau"] == "OK" and 15 < a["eau"]["heures"] < 15.5  # 11 450 L à 750 L/h

    def test_courant_coupe_sans_groupe_est_critique(self, porcherie):
        porcherie.electricite = "COUPEE"
        porcherie.save()
        assert elevage.autonomie(porcherie)["niveau"] == "CRITIQUE"

    def test_la_pose_du_groupe_bascule_l_electricite(self, porcherie):
        porcherie.electricite = "COUPEE"
        porcherie.save()
        l = LivraisonAnimaux.objects.create(lot=porcherie, nature="GROUPE")
        elevage.avancer_livraison(l, "LIVREE")
        porcherie.refresh_from_db()
        assert porcherie.electricite == "GROUPE"

    def test_une_livraison_faite_ne_s_annule_pas(self, porcherie):
        l = LivraisonAnimaux.objects.create(lot=porcherie, nature="GAZOLE", quantite=500)
        elevage.avancer_livraison(l, "LIVREE")
        with pytest.raises(elevage.LivraisonRefusee):
            elevage.avancer_livraison(l, "ANNULEE")


@pytest.mark.django_db
class TestCellule:

    def test_la_cellule_voit_les_elevages_du_plus_presse_au_moins_presse(self, crise, maire, porcherie):
        r = maire.post(f"/api/animaux/lots/{porcherie.id}/maintien/", {
            "electricite": "GROUPE", "groupe_puissance_kva": 60, "groupe_conso_l_h": 12, "carburant_stock_l": 60,
            "eau_stock_l": 40000, "eau_potable_requise": True}, format="json")
        assert r.status_code == 200, r.data
        assert r.data["etat"] == "MIS_A_L_ABRI" and r.data["autonomie_maintien"]["heures_min"] == 5.0
        tranquille = LotAnimaux.objects.create(espece="VOLAILLES", nombre_tetes=1000, location=Point(-3.8, 48.2, srid=4326),
                                               commune_code=A, crise=crise, electricite="GROUPE", groupe_conso_l_h=5,
                                               carburant_stock_l=500, carburant_releve_le=timezone.now())
        s = maire.get(f"/api/animaux/synthese/?crise={crise.id}").data
        assert [m["lot"] for m in s["maintenus"]] == [str(porcherie.id), str(tranquille.id)]
        assert s["maintenus"][0]["niveau"] == "CRITIQUE"

    def test_la_noria_et_son_bilan(self, crise, maire, porcherie):
        for _ in range(2):
            r = maire.post("/api/animaux/livraisons/", {"lot": str(porcherie.id), "nature": "EAU", "quantite": 12000,
                                                        "conducteur": "Citerne SDIS", "provenance": "Borne de Landeleau"},
                           format="json")
            assert r.status_code == 201, r.data
            maire.post(f"/api/animaux/livraisons/{r.data['id']}/avancer/", {"statut": "LIVREE", "quantite": 11000}, format="json")
        s = maire.get(f"/api/animaux/synthese/?crise={crise.id}").data
        assert (s["livraisons"]["eau_livree_l"], s["livraisons"]["rotations"]) == (22000, 2)

    def test_demande_de_groupe_electrogene(self, crise, maire, porcherie):
        RequestType.objects.filter(code="MAT").update(code=None)
        RequestType.objects.create(type="Matériel test", code="MAT")
        porcherie.groupe_puissance_kva = 60
        porcherie.save()
        r = maire.post(f"/api/animaux/lots/{porcherie.id}/groupe/", {}, format="json")
        assert r.status_code == 201, r.data
        d = Request.objects.get(lot_animaux=porcherie)
        assert "60 kVA" in d.title and d.beneficiaire is None and d.crisis == crise

    def test_un_citoyen_n_organise_pas_de_noria(self, create_user, porcherie):
        u = create_user(username="voisin@faou.fr", email="voisin@faou.fr")
        c = APIClient()
        c.force_authenticate(user=u)
        assert c.post("/api/animaux/livraisons/", {"lot": str(porcherie.id), "nature": "EAU"},
                      format="json").status_code == 403
