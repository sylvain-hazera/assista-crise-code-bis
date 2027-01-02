"""Une crise à l'échelle d'un département, d'une région ou du pays (02/01/2027).

Une tempête ne tient pas à une adresse. La crise retient alors la liste de ses départements
(`Crisis.zone_departements`) ; d'elle se déduisent ici son contour, son centre et son nom de
territoire, sans service extérieur.

Ce que cette étendue ne donne PAS : des droits. Une mairie n'écoute, n'accepte une association et ne
voit le détail que chez elle ; seule une autorité qui couvre tous les départements de la crise décide
pour la crise entière."""
from functools import lru_cache

from django.contrib.gis.geos import GEOSGeometry, MultiPolygon

from . import contours_departements
from .geo_reference import DEPARTEMENTS, REGIONS

#: Contour affiché à l'échelle d'un pays : un kilomètre de précision suffit.
TOLERANCE_DEGRES = 0.01


@lru_cache(maxsize=1)
def _regions():
    """{code région: {codes des départements}}, d'après la table Departement."""
    from .models import Departement

    regions = {}
    for code, region in Departement.objects.values_list("code", "region_code"):
        if code in DEPARTEMENTS and region in REGIONS:
            regions.setdefault(region, set()).add(code)
    return regions


def outre_mer(code) -> bool:
    return code[:2] in ("97", "98")


def metropole() -> set:
    return {c for c in DEPARTEMENTS if not outre_mer(c)}


def catalogue() -> dict:
    """De quoi choisir : les départements, et les régions avec leurs départements."""
    return {
        "departements": [{"code": c, "nom": n} for c, n in sorted(DEPARTEMENTS.items())],
        "regions": sorted(({"code": r, "nom": REGIONS[r], "departements": sorted(d)} for r, d in _regions().items()),
                          key=lambda r: (outre_mer(r["departements"][0]), r["nom"])),
    }


def codes(crise) -> set:
    return {str(d) for d in (crise.zone_departements or []) if d}


def libelle(crise) -> str:
    """« Gironde », « Nouvelle-Aquitaine », « France métropolitaine »… Vide pour une crise locale."""
    siens = codes(crise)
    if not siens:
        return ""
    if siens >= set(DEPARTEMENTS):
        return "Toute la France"
    if siens == metropole():
        return "France métropolitaine"
    if len(siens) > 1:
        entieres = [(r, d) for r, d in _regions().items() if d <= siens]
        if entieres and set().union(*(d for _, d in entieres)) == siens and len(entieres) <= 3:
            return ", ".join(sorted(REGIONS[r] for r, _ in entieres))
    if len(siens) <= 3:
        return ", ".join(DEPARTEMENTS.get(c, c) for c in sorted(siens))
    return f"{len(siens)} départements"


@lru_cache(maxsize=32)
def _wkt(siens):
    formes = [contours_departements.contour(c) for c in siens]
    formes = [f for polygones in formes if polygones is not None
              for f in (polygones if polygones.geom_type == "MultiPolygon" else [polygones])]
    if not formes:
        return None
    union = MultiPolygon(formes, srid=4326).unary_union.simplify(TOLERANCE_DEGRES, preserve_topology=True)
    return (MultiPolygon(union, srid=4326) if union.geom_type == "Polygon" else union).wkt


def contour(siens):
    wkt = _wkt(tuple(sorted(siens)))
    return GEOSGeometry(wkt, srid=4326) if wkt else None


def centre(siens):
    """Un point à l'intérieur du territoire : le milieu de sa plus grande partie, la métropole
    quand l'outre-mer en fait partie."""
    forme = contour({c for c in siens if not outre_mer(c)} or siens)
    if forme is None:
        return None
    principale = max(forme, key=lambda p: p.area)
    milieu = principale.centroid
    return milieu if principale.contains(milieu) else principale.point_on_surface


def composer(secteurs, siens):
    """Le contour des communes ajoutées (`secteurs`, composé par l'écran) et des départements."""
    forme = contour(siens) if siens else None
    if forme is None:
        return secteurs
    if secteurs is None or secteurs.empty or forme.contains(secteurs):
        return forme
    union = forme.union(secteurs)
    return MultiPolygon(union, srid=4326) if union.geom_type == "Polygon" else union


def _institution_couvre(institution, siens) -> bool:
    niveau = institution.secteur_niveau_effectif or "commune"
    if niveau == "national":
        return True
    if niveau == "departement":
        return bool(siens) and siens <= {institution.departement_code}
    if niveau == "region":
        return bool(siens) and siens <= _regions().get(institution.region_code, set())
    return False


def couvre_toute_la_crise(request, crise) -> bool:
    """L'appelant a-t-il autorité sur tous les départements de la crise ?"""
    from .models import Institution
    from .role_crise import _est_administrateur, _publique, institutions_de

    if _est_administrateur(request):
        return True
    return any(_institution_couvre(i, codes(crise)) and _publique(i)
               for i in Institution.objects.filter(pk__in=institutions_de(request)).select_related("type"))


def peut_declarer(request) -> bool:
    """Ouvrir ou étendre une crise à des départements entiers : pas une commune ni une
    intercommunalité, qui déclarent chez elles."""
    from .models import Institution
    from .role_crise import _est_administrateur, _publique, institutions_de

    return _est_administrateur(request) or any(
        (i.secteur_niveau_effectif or "commune") in ("departement", "region", "national") and _publique(i)
        for i in Institution.objects.filter(pk__in=institutions_de(request)).select_related("type"))


def sans_commune_engagee(crise, commune_code) -> bool:
    """Cette commune n'est dans la crise que par son département : sa mairie ne l'a pas rejointe."""
    from .habitations import _departement_code

    return bool(commune_code) and commune_code not in (crise.zone_communes or []) \
        and _departement_code(commune_code) in codes(crise)
