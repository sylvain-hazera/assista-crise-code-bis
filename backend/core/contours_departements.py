"""Contour des départements, pour regarder un département entier (01/01/2027).

`data/contours_departements.json` : {code: [anneau, ...]}, d'après les contours administratifs de l'IGN
(Admin Express, simplifiés à un kilomètre). Une marge de deux kilomètres compense cette simplification :
une route en limite ou un marégraphe au bout d'une digue ne doivent pas manquer."""
import json
from functools import lru_cache
from pathlib import Path

from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Polygon

FICHIER = Path(__file__).resolve().parent / "data" / "contours_departements.json"
MARGE_DEGRES = 0.02


@lru_cache(maxsize=1)
def _anneaux():
    with FICHIER.open(encoding="utf-8") as fichier:
        return json.load(fichier)


def connu(code):
    return bool(code) and code in _anneaux()


@lru_cache(maxsize=128)
def _wkt(code):
    forme = MultiPolygon([Polygon(anneau) for anneau in _anneaux()[code]], srid=4326)
    return forme.buffer(MARGE_DEGRES, quadsegs=2).simplify(MARGE_DEGRES / 10, preserve_topology=True).wkt


def contour(code):
    """Le département et sa marge, ou None s'il n'a pas de contour."""
    return GEOSGeometry(_wkt(code), srid=4326) if connu(code) else None
