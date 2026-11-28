"""Navigateur hors ligne (28/11/2026) : couverture à télécharger (département + zones + 30 km),
tuiles servies par le proxy après contrôle d'accès, fermetures pour le calcul, mode véhicule de
secours réservé aux chefs d'équipe engagés et tracé."""
import datetime
import json

import pytest
from django.contrib.gis.geos import GeometryCollection, LineString, MultiLineString, Point
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core import itineraire as it
from core.models import (
    ArreteCirculation, AuditLog, Commune, Crisis, MarqueurTerrain, Mission, Team, TronconVigilanceCrues,
)


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def cartes(tmp_path, monkeypatch):
    """Un inventaire de tuiles : celles de la Gironde au niveau 2, plus les niveaux 0 et 1."""
    tuiles = {}
    for chemin in it.tuiles_du_cadre((-1.3, 44.2, 0.4, 45.6)):
        tuiles[chemin] = 1000
    tuiles["2/000/999/999.gph.gz"] = 5       # hors de toute zone
    (tmp_path / "courante.json").write_text(json.dumps({"version": "20261128", "tuiles": tuiles}))
    monkeypatch.setattr(it, "DOSSIER", tmp_path)
    it._cache.update(mtime=None, manifeste=None)
    return tuiles


@pytest.fixture
def scene(db, create_user):
    for code, nom, lat, lon in (("33063", "Bordeaux", 44.837, -0.579), ("33281", "Mérignac", 44.842, -0.646),
                                ("33529", "Soulac-sur-Mer", 45.514, -1.124), ("33314", "Pessac", 44.806, -0.631),
                                ("40192", "Mont-de-Marsan", 43.890, -0.497)):
        Commune.objects.create(code=code, nom=nom, centre_latitude=lat, centre_longitude=lon, departement_code=code[:2])
    crise = Crisis.objects.create(name="Crue de la Garonne", location=Point(-0.58, 44.84), radius=8, environment="PROD")
    chef = create_user(username="chef-it@test.fr", email="chef-it@test.fr", type="VOLUNTEER")
    lea = create_user(username="lea-it@test.fr", email="lea-it@test.fr", type="VOLUNTEER")
    alpha = Team.objects.create(name="Alpha", leader=chef)
    alpha.members.add(lea)
    mission = Mission.objects.create(titre="Évacuation", crise=crise, statut="EN_COURS", environment="PROD")
    mission.equipes.add(alpha)
    return {"crise": crise, "chef": chef, "lea": lea}


class TestDecoupage:
    def test_chemin_d_une_tuile_comme_valhalla(self):
        assert it.chemin_tuile(2, 753123) == "2/000/753/123.gph.gz"
        assert it.chemin_tuile(0, 2) == "0/000/002.gph.gz"
        assert it.chemin_tuile(1, 12345) == "1/012/345.gph.gz"

    def test_tuiles_d_un_cadre_trois_niveaux(self):
        chemins = it.tuiles_du_cadre((-0.6, 44.8, -0.55, 44.85))            # un coin de Bordeaux
        assert sorted({c[0] for c in chemins}) == ["0", "1", "2"]
        # Bordeaux au niveau 2 : rangée (44.8+90)/0.25 = 539, colonne (−0.6+180)/0.25 = 717.
        assert it.chemin_tuile(2, 539 * 1440 + 717) in chemins

    def test_elargir_de_30_km(self):
        o, s, e, n = it.elargir((-0.6, 44.8, -0.6, 44.8), 30)
        assert round(n - 44.8, 2) == round(30 / 111, 2) and e - (-0.6) > 30 / 111


@pytest.mark.django_db
class TestCouverture:
    def test_sans_carte_le_serveur_le_dit(self, scene, tmp_path, monkeypatch):
        monkeypatch.setattr(it, "DOSSIER", tmp_path)
        it._cache.update(mtime=None, manifeste=None)
        r = _client(scene["lea"]).get(reverse("itineraire_couverture"), {"lat": 44.84, "lon": -0.58})
        assert r.status_code == 503

    def test_departement_plus_crise_plus_30_km(self, scene, cartes):
        r = _client(scene["lea"]).get(reverse("itineraire_couverture"), {"lat": 44.84, "lon": -0.60})
        assert r.status_code == 200, r.data
        libelles = [z["libelle"] for z in r.data["zones"]]
        assert libelles[0].startswith("Département 33")
        assert any("Crue de la Garonne" in l for l in libelles)
        assert r.data["version"] == "20261128"
        chemins = {t["chemin"] for t in r.data["tuiles"]}
        assert "2/000/999/999.gph.gz" not in chemins
        assert r.data["taille"] == 1000 * len(chemins)
        # Lea n'est pas chef : pas de mode secours.
        assert r.data["secours"] == []
        assert "OpenStreetMap" in r.data["attribution"]

    def test_le_chef_engage_a_le_mode_secours(self, scene, cartes):
        r = _client(scene["chef"]).get(reverse("itineraire_couverture"), {"lat": 44.84, "lon": -0.60})
        assert [c["nom"] for c in r.data["secours"]] == ["Crue de la Garonne"]


@pytest.mark.django_db
class TestTuiles:
    def test_une_tuile_connue_part_par_le_proxy(self, scene, cartes):
        chemin = next(iter(cartes))
        r = _client(scene["lea"]).get(reverse("itineraire_tuile", args=["20261128", chemin]))
        assert r.status_code == 200
        assert r["X-Accel-Redirect"] == f"/itineraire-interne/20261128/{chemin}"

    def test_une_tuile_inconnue_ou_une_autre_version_non(self, scene, cartes):
        c = _client(scene["lea"])
        assert c.get(reverse("itineraire_tuile", args=["20261127", next(iter(cartes))])).status_code == 404
        assert c.get(reverse("itineraire_tuile", args=["20261128", "2/111/222/333.gph.gz"])).status_code == 404

    def test_il_faut_etre_connecte(self, scene, cartes):
        assert APIClient().get(reverse("itineraire_tuile", args=["20261128", next(iter(cartes))])).status_code in (401, 403)


@pytest.mark.django_db
class TestFermetures:
    def _marqueur(self, scene, emoji, genre, note="", decision="A_TRAITER", source="APPLICATION", lon=-0.60):
        return MarqueurTerrain.objects.create(crise=scene["crise"], emoji=emoji, genre=genre, location=Point(lon, 44.84),
                                              note=note, source=source, decision=decision, environment="PROD")

    def test_genres_de_fermeture(self, scene):
        self._marqueur(scene, "⛔", "ROUTE_COUPEE_2S", "2 sens", decision="PRIS_EN_COMPTE", lon=-0.60)
        self._marqueur(scene, "⛔", "ROUTE_COUPEE_2S", "2 sens", lon=-0.61)                     # non validé
        self._marqueur(scene, "⛔", "ROUTE_COUPEE_1S", "1 sens", decision="PRIS_EN_COMPTE", lon=-0.62)
        self._marqueur(scene, "🌊", "INONDATION", source="SITE", lon=-0.63)
        self._marqueur(scene, "🚧", "ROUTE_FILE_1S", "1 file, 1 sens", decision="PRIS_EN_COMPTE", lon=-0.64)   # praticable
        self._marqueur(scene, "🔥", "FEU", decision="PRIS_EN_COMPTE", lon=-0.65)                  # pas une route
        maintenant = timezone.now()
        ligne = LineString((-0.57, 44.83), (-0.56, 44.835))
        ArreteCirculation.objects.create(reference="A1", categorie="FERMETURE", voies="Quai Richelieu",
                                         geometrie=GeometryCollection(ligne), location=Point(-0.57, 44.83),
                                         debut=maintenant - datetime.timedelta(days=1), releve_le=maintenant)
        ArreteCirculation.objects.create(reference="A2", categorie="FERMETURE", voies="Expiré",
                                         geometrie=GeometryCollection(ligne), location=Point(-0.57, 44.83),
                                         fin=maintenant - datetime.timedelta(days=1), releve_le=maintenant)
        ArreteCirculation.objects.create(reference="A3", categorie="ALTERNAT", voies="Alternat",
                                         geometrie=GeometryCollection(ligne), location=Point(-0.57, 44.83), releve_le=maintenant)
        TronconVigilanceCrues.objects.create(code="T1", nom="Garonne bordelaise", niveau=4, releve_le=maintenant,
                                             geometrie=MultiLineString(LineString((-0.55, 44.80), (-0.55, 44.90))))
        r = _client(scene["lea"]).get(reverse("itineraire_fermetures"), {"cadre": "-0.8,44.7,-0.4,45.0"})
        assert r.status_code == 200, r.data
        f = {x["id"].split("-")[0] + ":" + x["libelle"][:14]: x["genre"] for x in r.data["fermetures"]}
        genres = [x["genre"] for x in r.data["fermetures"]]
        assert genres.count("PHYSIQUE") == 2                  # route coupée validée, inondation du site
        assert genres.count("ADMINISTRATIF") == 1             # l'arrêté en vigueur seulement
        assert genres.count("DECONSEILLE") == 3               # non validée, 1 sens, crue rouge
        assert all(x["anneaux"] and x["anneaux"][0][0] == x["anneaux"][0][-1] for x in r.data["fermetures"])
        assert f

    def test_un_inconnu_de_la_crise_ne_voit_pas_ses_marqueurs(self, scene, create_user):
        self._marqueur(scene, "⛔", "ROUTE_COUPEE_2S", "2 sens", decision="PRIS_EN_COMPTE")
        intrus = create_user(username="intrus-it@test.fr", email="intrus-it@test.fr", type="VOLUNTEER")
        r = _client(intrus).get(reverse("itineraire_fermetures"), {"cadre": "-0.8,44.7,-0.4,45.0"})
        assert [x for x in r.data["fermetures"] if x["id"].startswith("m-")] == []

    def test_cadre_refuse(self, scene):
        c = _client(scene["lea"])
        assert c.get(reverse("itineraire_fermetures"), {"cadre": "abc"}).status_code == 400
        assert c.get(reverse("itineraire_fermetures"), {"cadre": "-10,40,10,50"}).status_code == 400


@pytest.mark.django_db
class TestSecours:
    def test_le_chef_engage_trace_son_trajet(self, scene):
        r = _client(scene["chef"]).post(reverse("itineraire_secours"),
                                        {"options": ["fermetures", "sens_uniques", "inconnu"], "destination": "12 quai Richelieu"},
                                        format="json")
        assert r.status_code == 200, r.data
        ligne = AuditLog.objects.filter(action__code="ITINERAIRE_SECOURS").get()
        assert "fermetures, sens_uniques" in ligne.commentaire and "inconnu" not in ligne.commentaire

    def test_un_equipier_n_y_a_pas_droit(self, scene):
        assert _client(scene["lea"]).post(reverse("itineraire_secours"), {"options": []}, format="json").status_code == 403
