"""Pluie en un point (core/pluie_au_point.py, 28/12/2026) : relevé et estimations du radar d'un côté,
prévision de Météo-France de l'autre, et « indisponible » jamais confondu avec « pas de pluie »."""
import datetime
import io

import numpy
import pytest
from django.utils import timezone

from core import orages, pluie, pluie_au_point
from core.models import ImagePluie, ImageRadarEstimee, ImageRadarOrage
from core.tests.test_orages import PROJDEF, geo, image_hdf5

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def prevision_sur_la_grille_d_essai(monkeypatch):
    """La grille d'essai est au coin nord-ouest de la mosaïque, hors de l'emprise de la prévision."""
    monkeypatch.setattr(pluie, "EMPRISE", (-12.0, 49.0, 3.5, 55.0))


@pytest.fixture
def maintenant():
    return timezone.now().replace(microsecond=0)


@pytest.fixture
def grille():
    return orages.lire(image_hdf5())


def poser_radar(grille, base, observee=0.0, debut=None):
    """Une image observée (intensité partout) et ses douze estimées, pluvieuses à partir de `debut` min."""
    h, w = grille.forme
    commun = {"largeur": w, "hauteur": h, "projdef": PROJDEF, "x0": grille.x0, "y0": grille.y0, "releve_le": base}
    vue = numpy.where(numpy.isnan(grille.taux), numpy.nan, observee)
    ImageRadarOrage.objects.create(heure=base, grille=orages.compacter(vue), **commun)
    for m in range(5, 65, 5):
        mmh = 0.6 if debut is not None and m >= debut else 0.0
        ImageRadarEstimee.objects.create(minutes=m, heure_base=base, grille=orages.compacter(numpy.full((h, w), mmh)), **commun)


def poser_prevision(maintenant, pluvieuses=(), opacite=252, age_h=0):
    from PIL import Image
    for rang in range(5):
        tampon = io.BytesIO()
        Image.new("RGBA", (155, 152), (128, 0, 253, opacite if rang in pluvieuses else 0)).save(tampon, format="PNG")
        ImagePluie.objects.create(echeance=maintenant + rang * pluie.PAS, image=tampon.getvalue(), releve_le=maintenant,
                                  calcul=maintenant - datetime.timedelta(hours=age_h))


def au_point(grille, maintenant, ligne=150, colonne=150):
    lon, lat = geo(grille, ligne, colonne)
    return pluie_au_point.au_point(lat, lon, maintenant)


def test_les_deux_reponses_sont_separees(grille, maintenant):
    base = maintenant - datetime.timedelta(minutes=7)
    poser_radar(grille, base, debut=30)
    poser_prevision(maintenant, pluvieuses=(3, 4))
    r = au_point(grille, maintenant)
    assert r["radar"]["en_cours"] is False
    assert r["radar"]["estimation"]["premiere_pluie"] == base + datetime.timedelta(minutes=30)
    assert r["meteo_france"]["premiere_pluie"] == maintenant + 3 * pluie.PAS
    assert r["meteo_france"]["jusqua"] == maintenant + 4 * pluie.PAS


def test_pluie_en_cours_et_rien_de_prevu(grille, maintenant):
    poser_radar(grille, maintenant - datetime.timedelta(minutes=7), observee=0.3)
    poser_prevision(maintenant)
    r = au_point(grille, maintenant)
    assert r["radar"]["en_cours"] is True and r["radar"]["intensite_mmh"] == 0.3
    assert r["radar"]["estimation"]["premiere_pluie"] is None
    assert r["meteo_france"]["premiere_pluie"] is None


def test_indisponible_n_est_pas_pas_de_pluie(grille, maintenant):
    assert au_point(grille, maintenant) == {**au_point(grille, maintenant), "radar": None, "meteo_france": None}
    poser_radar(grille, maintenant - datetime.timedelta(minutes=7))
    poser_prevision(maintenant, age_h=5)
    assert au_point(grille, maintenant, colonne=4)["radar"] is None               # bande que le radar ne voit pas
    r = au_point(grille, maintenant)
    assert r["radar"] is not None and r["meteo_france"] is None                   # calcul trop ancien
    assert au_point(grille, maintenant + datetime.timedelta(minutes=30))["radar"] is None      # image dépassée


def test_un_bord_presque_transparent_n_est_pas_une_pluie_prevue(grille, maintenant):
    poser_prevision(maintenant, pluvieuses=(1,), opacite=14)
    assert au_point(grille, maintenant)["meteo_france"]["premiere_pluie"] is None


def test_outre_mer_sans_mosaique(maintenant):
    poser_prevision(maintenant, pluvieuses=(0,))
    r = pluie_au_point.au_point(4.92, -52.31, maintenant)                          # Cayenne
    assert r["radar"] is None and r["meteo_france"] is None


def test_la_vue(client, grille, maintenant):
    poser_radar(grille, maintenant - datetime.timedelta(minutes=7), debut=20)
    lon, lat = geo(grille, 150, 150)
    r = client.get("/api/pluie-au-point/", {"lat": lat, "lon": lon})
    assert r.status_code == 200 and r.json()["commune"] is None
    assert r.json()["point"]["radar"]["estimation"]["premiere_pluie"]
    assert client.get("/api/pluie-au-point/").json() == {"point": None, "commune": None}
    assert client.get("/api/pluie-au-point/", {"lat": 95, "lon": 0}).status_code == 400


def test_les_estimations_precedentes_servent_en_attendant_les_nouvelles(grille, maintenant):
    """L'image observée arrive avant ses estimations : pas de trou à chaque nouvelle image."""
    avant = maintenant - datetime.timedelta(minutes=7)
    poser_radar(grille, avant, debut=30)
    derniere = ImageRadarOrage.objects.get()
    derniere.pk, derniere.heure = None, maintenant - datetime.timedelta(minutes=2)
    derniere.save()
    r = au_point(grille, maintenant)["radar"]
    assert r["heure"] == derniere.heure
    assert r["estimation"]["premiere_pluie"] == avant + datetime.timedelta(minutes=30)
