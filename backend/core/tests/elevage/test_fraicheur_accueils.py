"""Fraîcheur des lieux d'accueil (12/12/2026, décision de Sylvain) : recensés hors crise ou
restés inscrits, ils mettent à jour leurs places — ou confirment au moins qu'ils sont toujours
disponibles — tous les 15 jours pendant la saison des feux, une fois par an sinon."""
import datetime
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core import elevage
from core.models import AccueilAnimaux, Crisis, LotAnimaux

ETE = timezone.make_aware(datetime.datetime(2027, 7, 15, 10, 0))
HIVER = timezone.make_aware(datetime.datetime(2027, 1, 15, 10, 0))


@pytest.fixture(autouse=True)
def geo():
    with mock.patch("core.geo_lookup.commune_code_from_point", return_value="29026"), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value={}):
        yield


def _accueil(personne, confirme_il_y_a_j, maintenant, **kw):
    a = AccueilAnimaux.objects.create(nom="Pré du Moulin", location=Point(-3.98, 48.19, srid=4326),
                                      type_accueil="BOX", capacites={"EQUIDES": 6}, cree_par=personne, valide_le=maintenant,
                                      confirme_le=maintenant - datetime.timedelta(days=confirme_il_y_a_j), **kw)
    return a


@pytest.mark.django_db
class TestRelance:

    def test_saison_des_feux(self):
        assert elevage.saison_des_feux(datetime.date(2027, 7, 15))
        assert not elevage.saison_des_feux(datetime.date(2027, 1, 15))

    def test_tous_les_15_jours_en_ete(self, create_user):
        p = create_user(username="pre@acc.fr", email="pre@acc.fr")
        _accueil(p, 16, ETE)
        _accueil(p, 10, ETE)
        with mock.patch("core.notifications_application.notifier") as notif:
            assert elevage.relancer_accueils("PROD", ETE) == 1
            assert elevage.relancer_accueils("PROD", ETE + datetime.timedelta(days=1)) == 0  # déjà relancé
            assert elevage.relancer_accueils("PROD", ETE + datetime.timedelta(days=16)) == 2
        assert "Saison des feux" in notif.call_args_list[0].args[2]

    def test_une_fois_par_an_hors_saison(self, create_user):
        p = create_user(username="box@acc.fr", email="box@acc.fr")
        _accueil(p, 100, HIVER)
        with mock.patch("core.notifications_application.notifier"):
            assert elevage.relancer_accueils("PROD", HIVER) == 0

    def test_un_accueil_de_crise_seulement_n_est_pas_relance(self, create_user):
        p = create_user(username="crise@acc.fr", email="crise@acc.fr")
        crise = Crisis.objects.create(name="Feu", type="INCENDIE", location="POINT (-3.9 48.2)")
        _accueil(p, 30, ETE, crise=crise)
        _accueil(p, 30, ETE, crise=crise, reste_inscrit=True)
        with mock.patch("core.notifications_application.notifier"):
            assert elevage.relancer_accueils("PROD", ETE) == 1

    def test_sans_nouvelles_depuis_deux_periodes_a_reconfirmer(self, create_user):
        p = create_user(username="vieux@acc.fr", email="vieux@acc.fr")
        f = elevage.fraicheur(_accueil(p, 31, ETE), ETE)
        assert f["a_mettre_a_jour"] and f["a_confirmer"] and f["saison_des_feux"]


@pytest.mark.django_db
class TestConfirmer:

    def test_d_un_geste_ou_avec_les_places(self, create_user):
        p = create_user(username="geste@acc.fr", email="geste@acc.fr")
        a = _accueil(p, 20, timezone.now())
        c = APIClient()
        c.force_authenticate(user=p)
        r = c.post(f"/api/animaux/accueils/{a.id}/confirmer/", {}, format="json")
        assert r.status_code == 200 and r.data["fraicheur"]["jours"] == 0 and r.data["disponible"]
        r = c.post(f"/api/animaux/accueils/{a.id}/confirmer/", {"capacites": {"EQUIDES": 2, "OVINS": 10}}, format="json")
        assert r.data["capacites"] == {"EQUIDES": 2, "OVINS": 10}

    def test_plus_disponible_ne_recoit_plus_d_animaux(self, create_user):
        p = create_user(username="plus@acc.fr", email="plus@acc.fr")
        a = _accueil(p, 1, timezone.now())
        c = APIClient()
        c.force_authenticate(user=p)
        c.post(f"/api/animaux/accueils/{a.id}/confirmer/", {"disponible": False}, format="json")
        lot = LotAnimaux.objects.create(espece="EQUIDES", nombre_tetes=2, location=Point(-3.98, 48.19, srid=4326),
                                        commune_code="29026", detenteur=p)
        r = c.post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 2, "accueil": str(a.id)}, format="json")
        assert r.status_code == 400 and "indisponible" in str(r.data)

    def test_un_tiers_ne_confirme_pas(self, create_user):
        p = create_user(username="proprio@acc.fr", email="proprio@acc.fr")
        tiers = create_user(username="tiers@acc.fr", email="tiers@acc.fr")
        a = _accueil(p, 1, timezone.now())
        c = APIClient()
        c.force_authenticate(user=tiers)
        assert c.post(f"/api/animaux/accueils/{a.id}/confirmer/", {}, format="json").status_code == 404
