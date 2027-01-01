"""L'épisode pluvieux par commune (01/01/2027) : 24 h + 24 h, 48 h + 48 h."""
import datetime

import numpy
import pytest
from django.utils import timezone

from core import cumuls_pluie as cp
from core import orages
from core.models import (
    Commune, CumulPluieCommune, CumulPluiePrevu, Departement, PluieCommunesHeure, PluieCommunesImage,
)

pytestmark = pytest.mark.django_db
H = datetime.timedelta(hours=1)
SAUGNAC = ("40295", "Saugnac-et-Muret", 44.37, -0.86)


@pytest.fixture(autouse=True)
def _memoire_vide():
    cp._AVANT.clear()


def prevoir(debut, **mm):
    for cle, valeur in mm.items():
        heures = int(cle[1:])
        CumulPluiePrevu.objects.create(heures=heures, debut=debut, fin=debut + heures * H, calcul=debut, releve_le=debut,
                                       grille=cp.coder(numpy.full((cp.HAUTEUR, cp.LARGEUR), float(valeur))))


def test_les_vieilles_images_sont_ramassees_une_seule_fois():
    fin = datetime.datetime(2027, 1, 3, 12, tzinfo=datetime.timezone.utc)
    for minutes in (0, 5, 65):
        PluieCommunesImage.objects.create(heure=fin - 27 * H + datetime.timedelta(minutes=minutes), valeurs={"40295": 1.25})
    PluieCommunesImage.objects.create(heure=fin - 25 * H, valeurs={"40295": 9})
    PluieCommunesHeure.objects.create(heure=fin - 60 * H, valeurs={"40295": 50}, images=12)
    for _ in range(2):
        orages.ramasser_par_heure(fin)
    assert {h.heure: (h.valeurs["40295"], h.images) for h in PluieCommunesHeure.objects.all()} == {
        fin - 27 * H: (2.5, 2), fin - 26 * H: (1.25, 1)}
    assert PluieCommunesImage.objects.get().valeurs == {"40295": 9}


def test_tombe_attendu_total_sur_les_deux_durees():
    maintenant = timezone.now().replace(minute=0, second=0, microsecond=0)
    prevoir(maintenant, h24=60, h48=75)
    PluieCommunesImage.objects.create(heure=maintenant, valeurs={"40295": 1})
    CumulPluieCommune.objects.create(commune_code="40295", mm_1h=2, mm_3h=5, mm_24h=30, heure=maintenant)
    PluieCommunesImage.objects.create(heure=maintenant - 24 * H, valeurs={"40295": 4})          # juste avant les 24 h
    PluieCommunesHeure.objects.create(heure=maintenant - 40 * H, valeurs={"40295": 6}, images=12)
    PluieCommunesHeure.objects.create(heure=maintenant - 50 * H, valeurs={"40295": 99}, images=12)   # trop ancien
    t = cp.tableau([SAUGNAC], maintenant)
    assert t["communes"][0]["episodes"] == {
        "24": {"tombe_mm": 30, "attendu_mm": 60, "total_mm": 90},
        "48": {"tombe_mm": 40, "attendu_mm": 75, "total_mm": 115}}
    assert t["passe_48h_complet"] is False and t["radar_depuis"] == maintenant - 40 * H


def test_ce_qui_manque_n_est_pas_zero():
    maintenant = timezone.now()
    prevoir(maintenant.replace(minute=0, second=0, microsecond=0), h24=60)
    e = cp.tableau([SAUGNAC, ("97411", "Saint-Denis", -20.88, 55.45)], maintenant)["communes"]
    assert e[0]["episodes"]["24"] == {"tombe_mm": None, "attendu_mm": 60, "total_mm": None}
    assert e[0]["episodes"]["48"]["attendu_mm"] is None and e[1]["episodes"]["24"]["attendu_mm"] is None


def test_api(client):
    Departement.objects.update_or_create(code="40", defaults={"nom": "Landes"})
    Commune.objects.update_or_create(code="40295", defaults={"nom": SAUGNAC[1], "centre_latitude": SAUGNAC[2],
                                                             "centre_longitude": SAUGNAC[3], "departement_code": "40"})
    r = client.get("/api/cumuls-pluie/episode/", {"departement": "40"})
    assert r.status_code == 200 and "40295" in {c["code"] for c in r.json()["communes"]}
    assert client.get("/api/cumuls-pluie/episode/", {"departement": "zz"}).status_code == 400
    assert client.get("/api/cumuls-pluie/episode/").json()["communes"] == []
