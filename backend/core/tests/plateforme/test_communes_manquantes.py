"""Fiches enregistrées sans commune : reprises, puis signalées une fois (31/12/2026)."""
from unittest.mock import patch

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone

from core import communes_manquantes, geo_lookup
from core.models import LotAnimaux, Notification, PointCommune, Request, RequestType, User
from core.tests.crises.test_depot_jusqu_au_responsable import monde  # noqa: F401


@pytest.fixture(autouse=True)
def sans_file_de_taches(monkeypatch):
    monkeypatch.setattr("core.tasks.prevenir_les_eleveurs_task.apply_async", lambda *a, **k: None)


def _lot(monde, lon=-0.63):  # noqa: F811
    return LotAnimaux.objects.create(espece="EQUIDES", nombre_tetes=2, location=Point(lon, 44.8, srid=4326),
                                     cree_par=monde["auteur"], environment="PROD")


def test_une_fiche_sans_commune_est_completee_et_la_mairie_prevenue(monde):  # noqa: F811
    lot = _lot(monde)
    demande = Request.objects.create(title="Eau", request_type=RequestType.objects.create(type="Eau (communes)"), location=Point(-0.63, 44.8, srid=4326), crisis=monde["crise"],
                                     environment="PROD")
    with patch("core.geo_lookup.commune_code_from_point", return_value="33318"):
        bilan = communes_manquantes.completer()
    lot.refresh_from_db(), demande.refresh_from_db()
    assert (lot.commune_code, lot.departement_code, lot.epci_code) == ("33318", "33", "243300316")
    assert demande.commune_code == "33318" and bilan["completees"] == 2
    # Le récapitulatif des fiches, et l'invitation à décider pour les animaux (crise en cours).
    titres = [n.titre for n in Notification.objects.filter(utilisateur=monde["maire"])]
    assert len(titres) == 2 and titres.count("Animaux déclarés pendant la crise") == 1
    assert not Notification.objects.filter(utilisateur=monde["voisine"]).exists()
    assert communes_manquantes.completer() == {"completees": 0, "sans_commune": 0, "signalees": 0}


def test_le_nombre_d_appels_est_plafonne_et_un_point_n_est_pas_redemande(monde):  # noqa: F811
    for i in range(5):
        _lot(monde, lon=-0.6 - i / 100)
    with patch("core.geo_lookup._fetch_json", return_value={"features": [{"properties": {}}]}) as reseau:
        communes_manquantes.completer(appels=3)
        assert reseau.call_count == 3
        communes_manquantes.completer(appels=20)
        assert reseau.call_count == 5
        communes_manquantes.completer(appels=20)
        assert reseau.call_count == 5
    assert PointCommune.objects.filter(derniere_tentative__isnull=False).count() == 5
    assert geo_lookup._budget.remaining is None


def test_ce_qui_reste_est_signale_une_seule_fois(monde):  # noqa: F811
    admin = User.objects.create_user(username="adm@t.test", email="adm@t.test", password="x", type="ADMIN")
    _lot(monde)
    vues = set()
    with patch("core.geo_lookup._fetch_json", return_value={"features": []}), \
            patch("core.une_fois.premiere_fois", side_effect=lambda c, d: not (c in vues or vues.add(c))):
        assert communes_manquantes.completer()["signalees"] == 0
        demain = timezone.now() + timezone.timedelta(days=1, minutes=1)
        assert communes_manquantes.completer(maintenant=demain)["signalees"] == 1
        assert communes_manquantes.completer(maintenant=demain)["signalees"] == 0
    for personne in (monde["auteur"], admin):
        assert Notification.objects.filter(utilisateur=personne).count() == 1


def test_une_fiche_qui_attend_son_tour_n_est_pas_dite_introuvable(monde):  # noqa: F811
    for i in range(3):
        _lot(monde, lon=-0.6 - i / 100)
    demain = timezone.now() + timezone.timedelta(days=1, minutes=1)
    with patch("core.geo_lookup._fetch_json", return_value={"features": []}), \
            patch("core.une_fois.premiere_fois", return_value=True):
        bilan = communes_manquantes.completer(appels=1, maintenant=demain)
    assert bilan["sans_commune"] == bilan["signalees"] == 1


def test_une_fiche_de_demo_n_alerte_pas_les_administrateurs(monde):  # noqa: F811
    admin = User.objects.create_user(username="adm2@t.test", email="adm2@t.test", password="x", type="ADMIN")
    LotAnimaux.objects.create(espece="EQUIDES", nombre_tetes=2, location=Point(-0.63, 44.8, srid=4326), environment="DEMO")
    demain = timezone.now() + timezone.timedelta(days=1, minutes=1)
    with patch("core.geo_lookup._fetch_json", return_value={"features": []}), \
            patch("core.une_fois.premiere_fois", return_value=True):
        assert communes_manquantes.completer(maintenant=demain)["signalees"] == 1
    assert not Notification.objects.filter(utilisateur=admin).exists()


def test_des_animaux_connus_apres_l_ordre_d_evacuation_sont_signales_a_la_mairie(monde):  # noqa: F811
    from core import elevage

    ordre = elevage.emettre_ordre(monde["crise"], "EVACUER", auteur=monde["maire"], lots=[])
    lot = _lot(monde)
    with patch("core.geo_lookup.commune_code_from_point", return_value="33318"):
        communes_manquantes.completer()
    lot.refresh_from_db()
    assert _avis_d_ordre(monde["maire"]) == 1 and _avis_d_ordre(monde["voisine"]) == 0
    ordre.lots.add(lot)                       # il figure à l'ordre : plus rien à dire
    assert elevage.avertir_lot_hors_ordre(lot) is False
    elevage.emettre_ordre(monde["crise"], "RETOUR", auteur=monde["maire"], lots=[])
    assert elevage.avertir_lot_hors_ordre(_lot_place(monde)) is False and _avis_d_ordre(monde["maire"]) == 1


def _avis_d_ordre(personne):
    return sum("Animaux à ajouter" in n.titre for n in Notification.objects.filter(utilisateur=personne))


def _lot_place(monde):  # noqa: F811
    lot = _lot(monde)
    lot.commune_code = "33318"
    lot.save()
    return lot


def test_un_lot_declare_apres_l_ordre_previent_la_mairie(monde):  # noqa: F811
    from rest_framework.test import APIClient

    from core import elevage

    elevage.emettre_ordre(monde["crise"], "EVACUER", auteur=monde["maire"], lots=[])
    c = APIClient()
    c.force_authenticate(user=monde["auteur"])
    with patch("core.geo_lookup.commune_code_from_point", return_value="33318"):
        r = c.post("/api/animaux/lots/", {"espece": "EQUIDES", "nombre_tetes": 3, "latitude": 44.8, "longitude": -0.63},
                   format="json", HTTP_X_ENVIRONMENT="PROD")
    assert r.status_code == 201, r.data
    assert _avis_d_ordre(monde["maire"]) == 1
