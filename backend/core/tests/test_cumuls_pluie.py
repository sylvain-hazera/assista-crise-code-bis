"""Cumuls de pluie tombés et attendus (core/cumuls_pluie.py, 01/01/2027). Rien n'appelle l'extérieur."""
import datetime
import io
from unittest import mock

import numpy
import pytest
import requests
from django.utils import timezone

from core import cumuls_pluie as cp
from core import orages, sources_ouvertes
from core.models import Commune, CumulPluieCommune, CumulPluiePrevu, ImageRadarOrage, PluieCommunesImage
from core.tests.plateforme.test_veille_rafales import _tiff
from core.tests.test_orages import PROJDEF, geo, image_hdf5

UTC = datetime.timezone.utc
MAINTENANT = datetime.datetime(2027, 1, 1, 12, 20, tzinfo=UTC)
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def cle_et_memoire(tmp_path, monkeypatch):
    fichier = tmp_path / "cle"
    fichier.write_text("a.b.c")
    monkeypatch.setenv("METEOFRANCE_CLE_API_FILE", str(fichier))
    monkeypatch.setattr(cp, "PAUSE_ENTRE_GRILLES_S", 0)
    cp._IMAGES.clear()
    cp._COMMUNES_PAR_POINT.clear()


def service(parus=("T06.00.00Z",), mm=None, absents=(), arpege=True):
    """Faux service : 1 mm par heure de cumul pour AROME, 10 mm pour la seconde journée d'ARPEGE."""
    appels = []

    def repondre(url, params=None, **_):
        d = dict(p for p in params if p[0] != "subset")
        fin = next(v for n, v in params if n == "subset" and v.startswith("time("))
        duree = d["coverageid"].rsplit("_", 1)[1]
        appels.append((url, d["coverageid"], fin))
        est_arpege = "ARPEGE" in url
        if est_arpege and not arpege or duree in absents or not any(c in d["coverageid"] for c in parus):
            return mock.Mock(status_code=404, content=b"<x/>")
        if est_arpege:
            grille, pas = numpy.full((106, 156), 10.0), 0.1
        else:
            valeur = {"PT6H": 6.0, "PT12H": 12.0, "P1D": 24.0}[duree] if mm is None else mm
            grille, pas = numpy.full((cp.HAUTEUR, cp.LARGEUR), valeur), 0.025
            grille[0, 0] = numpy.nan
        return mock.Mock(status_code=200, content=_tiff(grille, pas=pas), raise_for_status=lambda: None)
    repondre.appels = appels
    return repondre


def relever(faux, maintenant=MAINTENANT):
    with mock.patch("core.cumuls_pluie.requests.get", side_effect=faux):
        return cp.relever(maintenant)


def valeurs():
    return {c.heures: float(cp.decoder(c.grille)[200, 300]) for c in CumulPluiePrevu.objects.all()}


def test_les_quatre_durees_partent_de_l_heure_en_cours():
    faux = service()
    assert relever(faux) == 4
    assert valeurs() == {6: 6.0, 12: 12.0, 24: 24.0, 48: 34.0}
    c = CumulPluiePrevu.objects.get(heures=24)
    assert c.debut == MAINTENANT.replace(minute=0) and c.fin == c.debut + datetime.timedelta(hours=24)
    # 12 h et 9 h TU pas encore parus : deux refus, puis celui de 6 h ; la seconde journée finit à 48 h.
    assert [a[1].split("___")[1] for a in faux.appels[:3]] == [
        "2027-01-01T12.00.00Z_PT6H", "2027-01-01T09.00.00Z_PT6H", "2027-01-01T06.00.00Z_PT6H"]
    assert "ARPEGE" in faux.appels[-1][0] and faux.appels[-1][2] == "time(2027-01-03T12:00:00Z)"
    assert numpy.isnan(cp.decoder(c.grille)[0, 0])                       # absent n'est pas zéro


def test_rien_n_est_redemande_dans_la_meme_heure_sauf_le_calcul_suivant():
    relever(service())
    faux = service()
    assert relever(faux, MAINTENANT + datetime.timedelta(minutes=20)) == 4
    assert len(faux.appels) == 2
    # Il paraît : tout est remplacé.
    relever(service(parus=("T09.00.00Z", "T06.00.00Z"), mm=3.0), MAINTENANT + datetime.timedelta(minutes=35))
    assert {c.calcul.hour for c in CumulPluiePrevu.objects.all()} == {9} and valeurs()[6] == 3.0


def test_une_duree_manquante_ne_melange_pas_deux_calculs():
    relever(service())
    with pytest.raises(ValueError, match="rien n'est remplacé"):
        relever(service(parus=("T09.00.00Z",), absents=("P1D",), mm=99.0), MAINTENANT)
    assert valeurs() == {6: 6.0, 12: 12.0, 24: 24.0, 48: 34.0}


def test_sans_seconde_journee_pas_de_total_sur_48_h_puis_il_revient():
    relever(service())
    assert relever(service(arpege=False), MAINTENANT + datetime.timedelta(hours=1)) == 3
    assert 48 not in valeurs()
    faux = service()
    assert relever(faux, MAINTENANT + datetime.timedelta(hours=1, minutes=15)) == 4
    assert valeurs()[48] == 34.0
    assert sum("AROME" in a[0] and "T06" in a[1] for a in faux.appels) == 0        # la première n'est pas relue


def test_aucun_calcul_ou_panne_reseau_est_un_echec():
    with pytest.raises(ValueError, match="aucun calcul"):
        relever(service(parus=()))
    with mock.patch("core.meteo_france.time.sleep"), pytest.raises(requests.RequestException):
        relever(mock.Mock(side_effect=requests.ConnectionError("refusée")))


def test_la_source_est_relevee_par_la_tache_planifiee():
    assert sources_ouvertes.SOURCES["CUMULS_PLUIE"].relever is cp.relever


def test_au_point_le_plus_fort_des_environs_et_les_durees_depassees():
    grille = numpy.full((cp.HAUTEUR, cp.LARGEUR), 4.0)
    ligne, colonne = round((cp.NORD - 44.84) / 0.025), round((-0.58 - cp.OUEST) / 0.025)
    grille[ligne + 2, colonne] = 31.0                                   # à 5,5 km
    grille[ligne + 6, colonne] = 90.0                                   # à 17 km : trop loin
    CumulPluiePrevu.objects.create(heures=24, debut=MAINTENANT, fin=MAINTENANT + datetime.timedelta(hours=24),
                                   calcul=MAINTENANT, grille=cp.coder(grille), releve_le=MAINTENANT)
    (r,) = cp._attendu_au_point(44.84, -0.58, MAINTENANT)
    assert (r["mm"], r["max_autour_mm"]) == (4.0, 31.0)
    assert cp._attendu_au_point(44.84, -0.58, MAINTENANT + datetime.timedelta(hours=4)) == []
    assert cp._attendu_au_point(-21.1, 55.5, MAINTENANT) == []           # La Réunion : hors du modèle


@pytest.fixture
def radar():
    """Le radar voit l'endroit d'essai ; la commune la plus proche a reçu 30,7 mm en 24 h."""
    grille = orages.lire(image_hdf5())
    heure = timezone.now().replace(microsecond=0) - datetime.timedelta(minutes=5)
    h, w = grille.forme
    vue = numpy.where(numpy.isnan(grille.taux), numpy.nan, 0.0)
    ImageRadarOrage.objects.create(heure=heure, grille=orages.compacter(vue), largeur=w, hauteur=h, projdef=PROJDEF,
                                   x0=grille.x0, y0=grille.y0, releve_le=heure, images_par_fenetre={"1h": 12, "3h": 36, "24h": 200})
    PluieCommunesImage.objects.create(heure=heure, valeurs={})
    lon, lat = geo(grille, 150, 150)
    Commune.objects.create(code="99001", nom="Essai-sur-Radar", centre_latitude=lat, centre_longitude=lon)
    Commune.objects.create(code="99002", nom="Loin", centre_latitude=lat + 0.15, centre_longitude=lon)
    CumulPluieCommune.objects.create(commune_code="99001", mm_1h=0.2, mm_3h=16.1, mm_24h=130.0, heure=heure)
    return lat, lon


def test_la_vue_donne_les_deux_natures_separees(client, radar):
    lat, lon = radar
    r = client.get("/api/cumuls-pluie/", {"lat": lat, "lon": lon}).json()
    assert r["ici"]["tombe"]["mm"] == {"1h": 0.2, "3h": 16.1, "24h": 130.0}
    assert r["ici"]["attendu"] == [] and r["attendu"]["durees"] == []      # indisponible, pas zéro
    assert r["tombe"]["images"]["24h"] == 200 and r["tombe"]["attendues"]["24h"] == 288 and not r["tombe"]["perime"]
    assert r["legende"][0]["a_partir_de_mm"] == 0.2
    # La commune voisine, sèche, est à zéro : le radar la voit.
    assert client.get("/api/cumuls-pluie/", {"lat": lat + 0.14, "lon": lon}).json()["ici"]["tombe"]["mm"]["24h"] == 0
    assert client.get("/api/cumuls-pluie/").json()["ici"] is None
    assert client.get("/api/pluie-au-point/", {"lat": lat, "lon": lon}).json()["point"]["cumuls"]["tombe"]["mm"]["24h"] == 130.0


def test_un_radar_muet_rend_le_tombe_indisponible(client, radar):
    PluieCommunesImage.objects.update(heure=timezone.now() - datetime.timedelta(hours=1))
    lat, lon = radar
    r = client.get("/api/cumuls-pluie/", {"lat": lat, "lon": lon}).json()
    assert r["ici"]["tombe"] is None and r["tombe"]["perime"] is True


def _point(png, emprise, lat, lon):
    from PIL import Image

    from core import pluie
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    ouest, sud, est, nord = emprise
    haut, bas = pluie._mercator(nord), pluie._mercator(sud)
    return image.getpixel((int((lon - ouest) / (est - ouest) * image.width),
                           int((haut - pluie._mercator(lat)) / (haut - bas) * image.height)))


def test_l_image_du_tombe_a_la_couleur_de_la_commune(client, radar):
    from core.views_veille import EMPRISES_ZONES_RADAR
    lat, lon = radar
    emprise = EMPRISES_ZONES_RADAR["METROPOLE"]
    png = client.get("/api/cumuls-pluie/image/?tombe=24h&zone=METROPOLE").content
    assert _point(png, emprise, lat, lon) == (0xa2, 0x1c, 0xaf, cp.OPACITE)              # 130 mm
    assert _point(png, emprise, lat + 0.14, lon)[3] == 0                                 # voisine sèche
    assert _point(png, emprise, lat - 0.5, lon)[3] == 0                                  # loin de toute commune
    # 0,2 mm pile : la première teinte, pas rien.
    assert _point(client.get("/api/cumuls-pluie/image/?tombe=1h").content, emprise, lat, lon)[3] == cp.OPACITE


def test_l_image_de_l_attendu_et_les_demandes_refusees(client):
    maintenant = timezone.now()
    grille = numpy.zeros((cp.HAUTEUR, cp.LARGEUR))
    ligne, colonne = round((cp.NORD - 44.84) / 0.025), round((-0.58 - cp.OUEST) / 0.025)
    grille[ligne, colonne] = 55
    CumulPluiePrevu.objects.create(heures=12, debut=maintenant, fin=maintenant + datetime.timedelta(hours=12),
                                   calcul=maintenant, grille=cp.coder(grille), releve_le=maintenant)
    png = client.get("/api/cumuls-pluie/image/?attendu=12").content
    assert _point(png, cp.EMPRISE_IMAGE, 44.85, -0.575) == (0xf9, 0x73, 0x16, cp.OPACITE)
    assert _point(png, cp.EMPRISE_IMAGE, 46, 2)[3] == 0
    for demande in ("attendu=24", "attendu=x", "tombe=2h", "tombe=1h&zone=LUNE", "tombe=1h", ""):
        assert client.get(f"/api/cumuls-pluie/image/?{demande}").status_code == 404
