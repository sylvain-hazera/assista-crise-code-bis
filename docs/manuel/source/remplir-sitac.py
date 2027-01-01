# Donnees INVENTEES du manuel (01/01/2027) : SITAC de Saint-Exemple, chat reste seul au domicile.
# A lancer depuis l'hote, la pile du manuel demarree :  python3 remplir-sitac.py   (rejouable)
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from api import appel  # noqa: E402

M, H = "maire@saint-exemple.exemple", "habitante@courriel.exemple"
CRISE = next(c["id"] for c in appel("GET", "/crises/", qui=M)[1] if c["name"].startswith("Crue du Gier"))


def cree(chemin, corps, qui, quoi):
    code, d = appel("POST", chemin, corps, qui)
    print(("OK   " if code in (200, 201) else "ECHEC"), code, quoi, "" if code in (200, 201) else str(d)[:300])


def liste(d):
    return d if isinstance(d, list) else (d or {}).get("results", [])


def zone(*points):
    return {"type": "Polygon", "coordinates": [[*map(list, points), list(points[0])]]}


def ligne(*points):
    return {"type": "LineString", "coordinates": [list(p) for p in points]}


def point(lon, lat):
    return {"type": "Point", "coordinates": [lon, lat]}


situation = appel("GET", f"/sitac/?crise={CRISE}", qui=M)[1]
if not situation["objets"]:
    for genre, geometrie, plus in [
        ("ZONE_INONDEE", zone((4.6125, 45.5282), (4.6178, 45.5296), (4.6232, 45.5289), (4.6226, 45.5272), (4.6170, 45.5276), (4.6122, 45.5266)),
         {"libelle": "Rue de la Rivière"}),
        ("EVACUATION", zone((4.6180, 45.5298), (4.6236, 45.5293), (4.6240, 45.5310), (4.6186, 45.5314)), {"libelle": "Quartier de la Gare", "etat": "PREVU"}),
        ("ROUTE_COUPEE", ligne((4.6158, 45.5262), (4.6172, 45.5291)), {"libelle": "Pont de la Gare", "note": "Barrières posées des deux côtés."}),
        ("DEVIATION", ligne((4.6095, 45.5258), (4.6088, 45.5290), (4.6120, 45.5318), (4.6175, 45.5322)), {"libelle": "Par la route de la Roche"}),
        ("PC", point(4.6140, 45.5312), {"libelle": "Mairie", "responsable": "Claire Fontaine"}),
        ("ACCUEIL", point(4.6205, 45.5325), {"libelle": "Gymnase municipal"}),
        ("BARRAGE", point(4.6098, 45.5262), {"libelle": "Rond-point sud"}),
    ]:
        cree("/sitac/", {"crise": CRISE, "genre": genre, "geometrie": geometrie, **plus}, M, "SITAC : " + genre)

for n, e in enumerate(appel("GET", f"/sitac/?crise={CRISE}", qui=M)[1]["moyens"][:3]):
    if not e["position"]:
        cree("/sitac/", {"crise": CRISE, "genre": "MOYEN", "equipe": e["id"], "geometrie": point(4.6150 + n * 0.003, 45.5300 - n * 0.0011)}, M,
             "moyen pose : " + e["nom"])

if not any(x.get("au_domicile") for x in liste(appel("GET", "/animaux/lots/", qui=H)[1])):
    cree("/animaux/lots/", {"espece": "COMPAGNIE", "nombre_tetes": 1, "nom": "Moka", "au_domicile": True, "adresse": "12 rue de la Rivière, 2e étage",
                            "latitude": 45.5284, "longitude": 4.6170, "detenteur_nom": "Jeanne Perrin", "detenteur_telephone": "0600000000",
                            "consignes_acces": "Clé chez la voisine du rez-de-chaussée. Le chat se cache sous le lit.",
                            "precisions": "Chat noir, craintif."}, H, "chat reste au domicile")
