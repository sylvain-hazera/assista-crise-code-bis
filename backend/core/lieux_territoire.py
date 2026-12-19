"""Le répertoire des lieux habités de Nouvelle-Calédonie (19/12/2026) : tribus, villages,
lieux-dits, quartiers, îles.

La Géoplateforme et la Base Adresse Nationale couvrent les adresses du Grand Nouméa (Nouméa,
Dumbéa, Le Mont-Dore, Païta) et de Koné, et rien ailleurs : en brousse et dans les îles, on
ne donne pas une adresse mais une tribu ou un lieu-dit (« tribu de Gohapin, Poya »). Ce
répertoire comble ce manque, pour la recherche (le champ d'adresse) comme pour le géocodage
inverse (le lieu nommé le plus proche d'un point).

**Source** : OpenStreetMap (© les contributeurs d'OpenStreetMap, licence ODbL), nœuds
`place=*` nommés de l'extrait Geofabrik du territoire, chaque lieu rattaché à sa commune par
geo.api.gouv.fr. Fichier figé dans core/data/lieux_nouvelle_caledonie.json, régénéré par
scripts/territoire/lieux-nouvelle-caledonie.py. L'attribution accompagne chaque résultat.
"""
import functools
import json
import math
import os
import unicodedata

FICHIER = os.path.join(os.path.dirname(__file__), "data", "lieux_nouvelle_caledonie.json")
ATTRIBUTION = "© les contributeurs d'OpenStreetMap (ODbL)"
#: Au-delà, un point n'a pas de lieu nommé « proche » : on ne dit rien plutôt qu'un lieu faux.
RAYON_MAX_KM = 8.0
LIBELLES = {"locality": "lieu-dit", "hamlet": "tribu ou hameau", "village": "village", "town": "ville",
            "city": "ville", "suburb": "quartier", "neighbourhood": "quartier", "quarter": "quartier",
            "isolated_dwelling": "habitation isolée", "island": "île"}


def _norme(texte):
    texte = unicodedata.normalize("NFD", texte or "")
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn").lower()
    for signe in "'’-,.":
        texte = texte.replace(signe, " ")
    return " ".join(texte.split())


@functools.lru_cache(maxsize=1)
def lieux():
    try:
        with open(FICHIER, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


@functools.lru_cache(maxsize=1)
def _noms_communes():
    from .territoires import COMMUNES_PAR_TERRITOIRE
    return {code: nom for lignes in COMMUNES_PAR_TERRITOIRE.values() for code, nom, *_ in lignes}


def en_feature(lieu):
    """Un lieu au format d'une réponse de la Géoplateforme (ce que lit l'interface)."""
    commune = _noms_communes().get(lieu.get("commune") or "", "")
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lieu["lon"], lieu["lat"]]},
        "properties": {
            "label": f"{lieu['nom']}, {commune}" if commune and commune != lieu["nom"] else lieu["nom"],
            "name": lieu["nom"], "city": commune, "citycode": lieu.get("commune"),
            "postcode": None, "type": "locality", "context": "988, Nouvelle-Calédonie",
            "nature": LIBELLES.get(lieu.get("type"), "lieu"), "attribution": ATTRIBUTION,
        },
    }


_MOTS_VIDES = {"tribu", "de", "du", "des", "la", "le", "les", "l", "d"}


def rechercher(question, limite=5):
    """Les lieux dont le nom correspond à la question (« tribu de Gohapin », « gohapin poya »),
    les plus précis d'abord. Vide si rien ne correspond vraiment."""
    mots = [m for m in _norme(question).split() if m not in _MOTS_VIDES]
    if not mots:
        return []
    communes = {code: _norme(nom) for code, nom in _noms_communes().items()}
    trouves = []
    for lieu in lieux():
        nom = _norme(lieu["nom"])
        commune = communes.get(lieu.get("commune") or "", "")
        texte = f"{nom} {commune}"
        if not all(m in texte for m in mots):
            continue
        # Le nom lui-même doit être visé : « Poya » seul ne rend pas toutes les tribus de Poya.
        if not any(m in nom for m in mots):
            continue
        exact = nom == " ".join(m for m in mots if m not in commune.split()) or nom in mots
        trouves.append((0 if exact else 1, len(nom), lieu))
    trouves.sort(key=lambda t: (t[0], t[1]))
    return [en_feature(lieu) for _e, _l, lieu in trouves[:limite]]


def le_plus_proche(latitude, longitude, rayon_km=RAYON_MAX_KM):
    """Le lieu nommé le plus proche d'un point, sous forme de feature, ou None au-delà du rayon."""
    meilleur, distance = None, None
    for lieu in lieux():
        dlat = math.radians(lieu["lat"] - latitude)
        dlon = math.radians(lieu["lon"] - longitude) * math.cos(math.radians(latitude))
        d = 6371.0 * math.hypot(dlat, dlon)
        if distance is None or d < distance:
            meilleur, distance = lieu, d
    if meilleur is None or distance > rayon_km:
        return None
    feature = en_feature(meilleur)
    feature["properties"]["distance"] = round(distance * 1000)
    return feature
