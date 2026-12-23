"""
Navigateur hors ligne de l'application (28/11/2026).

Le téléphone calcule ses trajets lui-même (Valhalla 3.9.2, valhalla-mobile) à partir de cartes
d'itinéraire construites ici chaque semaine depuis OpenStreetMap (scripts/114/construire-itineraire.sh).
Ce module dit au téléphone :

- quelles tuiles télécharger : le département où il se trouve, plus la zone de ses crises en
  cours et de ses manifestations du jour, plus 30 km (demande de Sylvain) ;
- quelles fermetures appliquer au calcul, d'après ce que sait la plateforme.

Les tuiles suivent le découpage de Valhalla (GraphTile) : niveau 0 en carrés de 4°, niveau 1 de
1°, niveau 2 de 0,25° ; l'identifiant d'une tuile est rangée × colonnes + colonne, et son chemin
découpe cet identifiant en groupes de trois chiffres (9 chiffres au niveau 2, 6 sinon).

Les tuiles et leur inventaire sont rangés dans ITINERAIRE_DIR : `courante.json`
({"version": …, "tuiles": {chemin: taille}}) et un dossier par version, tuiles compressées
(gzip). Le proxy les sert après le contrôle d'accès de l'API (X-Accel-Redirect).
"""
import json
import math
import os
import re
from pathlib import Path

DOSSIER = Path(os.environ.get("ITINERAIRE_DIR", "/srv/itineraire"))
RAYON_KM = 30
#: Marge autour des communes d'un département : leurs centres n'en touchent pas les bords.
MARGE_DEPARTEMENT_KM = 10
NIVEAUX = ((0, 4.0), (1, 1.0), (2, 0.25))
#: Une couverture plus large que ça (en degrés) est refusée : ce serait un pays entier.
CADRE_MAX_DEGRES = 6.0
FERMETURES_MAX = 400

VERSION_VALIDE = re.compile(r"^[0-9]{8}(?:-[0-9]{1,4})?$")
CHEMIN_VALIDE = re.compile(r"^[0-2]/[0-9]{3}/[0-9]{3}(?:/[0-9]{3})?\.gph\.gz$")

_cache = {"mtime": None, "manifeste": None}


def manifeste():
    """L'inventaire de la version courante, ou None tant qu'aucune carte n'est construite."""
    fichier = DOSSIER / "courante.json"
    try:
        mtime = fichier.stat().st_mtime
    except OSError:
        return None
    if _cache["mtime"] != mtime:
        try:
            donnees = json.loads(fichier.read_text())
        except (OSError, ValueError):
            return None
        if not VERSION_VALIDE.match(str(donnees.get("version", ""))) or not isinstance(donnees.get("tuiles"), dict):
            return None
        _cache.update(mtime=mtime, manifeste=donnees)
    return _cache["manifeste"]


def chemin_tuile(niveau, identifiant):
    """« 2/000/753/123.gph.gz » : l'identifiant en groupes de trois chiffres."""
    chiffres = f"{identifiant:09d}" if niveau == 2 else f"{identifiant:06d}"
    groupes = [chiffres[i:i + 3] for i in range(0, len(chiffres), 3)]
    return f"{niveau}/" + "/".join(groupes) + ".gph.gz"


def tuiles_du_cadre(cadre):
    """Les chemins des tuiles (tous niveaux) qui recouvrent le cadre (ouest, sud, est, nord)."""
    ouest, sud, est, nord = cadre
    chemins = []
    for niveau, taille in NIVEAUX:
        colonnes = int(round(360 / taille))
        for rangee in range(int((sud + 90) // taille), int((nord + 90) // taille) + 1):
            for colonne in range(int((ouest + 180) // taille), int((est + 180) // taille) + 1):
                chemins.append(chemin_tuile(niveau, rangee * colonnes + colonne))
    return chemins


def elargir(cadre, km):
    ouest, sud, est, nord = cadre
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.2, math.cos(math.radians((sud + nord) / 2))))
    return (ouest - dlon, sud - dlat, est + dlon, nord + dlat)


def cadre_des_points(points):
    """Le cadre (ouest, sud, est, nord) de points (latitude, longitude)."""
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    return (min(lons), min(lats), max(lons), max(lats))


def departement_de(latitude, longitude):
    """(code, nom de la commune la plus proche) du département où l'on se trouve, ou None."""
    from .models import Commune

    for marge in (0.15, 0.5):
        proches = list(Commune.objects.filter(
            centre_latitude__range=(latitude - marge, latitude + marge),
            centre_longitude__range=(longitude - marge, longitude + marge),
        ).exclude(departement_code=None).only("code", "nom", "centre_latitude", "centre_longitude", "departement_code"))
        if proches:
            c = min(proches, key=lambda c: (c.centre_latitude - latitude) ** 2
                    + ((c.centre_longitude - longitude) * math.cos(math.radians(latitude))) ** 2)
            return c.departement_code, c.nom or c.code
    return None


def cadre_departement(code):
    from django.db.models import Max, Min

    from .models import Commune

    a = Commune.objects.filter(departement_code=code).aggregate(
        sud=Min("centre_latitude"), nord=Max("centre_latitude"), ouest=Min("centre_longitude"), est=Max("centre_longitude"))
    if a["sud"] is None:
        return None
    return elargir((a["ouest"], a["sud"], a["est"], a["nord"]), MARGE_DEPARTEMENT_KM)


def zones_de(utilisateur, environment):
    """[(libellé, cadre)] des crises en cours et des manifestations du jour de la personne."""
    from . import veille_terrain as vt
    from .views_carte_terrain import crises_du_perimetre
    from .zones_marqueurs import contour_de_crise

    zones = []
    crises, _raison = crises_du_perimetre(utilisateur, environment)
    for crise in crises[:5]:
        contour = contour_de_crise(crise)
        if contour is not None:
            ouest, sud, est, nord = contour.extent
            zones.append((f"Crise « {crise.name} »", (ouest, sud, est, nord)))
            continue
        perimetre = vt.perimetre_de_crise(crise)
        if perimetre and perimetre.communes:
            zones.append((f"Crise « {crise.name} »", cadre_des_points([(c[2], c[3]) for c in perimetre.communes])))
    for m in vt.manifestations_du_jour(utilisateur, environment)[:5]:
        perimetre = vt.perimetre_de_manifestation(m)
        if perimetre and perimetre.communes:
            zones.append((f"Manifestation « {m.titre} »", cadre_des_points([(c[2], c[3]) for c in perimetre.communes])))
    return zones


def couverture(utilisateur, environment, latitude, longitude):
    """Ce que le téléphone doit télécharger : {version, zones, tuiles, taille}, ou None sans carte."""
    m = manifeste()
    if m is None:
        return None
    zones = []
    dep = departement_de(latitude, longitude)
    if dep:
        cadre = cadre_departement(dep[0])
        if cadre:
            zones.append((f"Département {dep[0]} (autour de {dep[1]})", cadre))
    if not zones:
        zones.append(("Autour de vous", elargir((longitude, latitude, longitude, latitude), RAYON_KM)))
    for libelle, cadre in zones_de(utilisateur, environment):
        zones.append((libelle, elargir(cadre, RAYON_KM)))
    tuiles = {}
    retenues = []
    for libelle, cadre in zones:
        ouest, sud, est, nord = cadre
        if est - ouest > CADRE_MAX_DEGRES or nord - sud > CADRE_MAX_DEGRES:
            continue                    # une crise nationale : on ne télécharge pas la France
        retenues.append({"libelle": libelle, "cadre": [round(v, 4) for v in cadre]})
        for chemin in tuiles_du_cadre(cadre):
            taille = m["tuiles"].get(chemin)
            if taille is not None:
                tuiles[chemin] = taille
    return {
        "version": m["version"],
        "zones": retenues,
        "tuiles": [{"chemin": c, "taille": t} for c, t in sorted(tuiles.items())],
        "taille": sum(tuiles.values()),
        "attribution": "© les contributeurs OpenStreetMap (ODbL)",
    }


def tuile_existe(version, chemin):
    m = manifeste()
    return bool(m and m["version"] == version and VERSION_VALIDE.match(version) and CHEMIN_VALIDE.match(chemin)
                and chemin in m["tuiles"])


# ── Fermetures ─────────────────────────────────────────────────────────────────────────────

PHYSIQUE = "PHYSIQUE"            # exclu, même pour un véhicule de secours
ADMINISTRATIF = "ADMINISTRATIF"  # exclu, sauf pour un véhicule de secours
DECONSEILLE = "DECONSEILLE"      # évité si le détour reste raisonnable

ROUTES_COUPEES = {"ROUTE_COUPEE_2S", "ROUTE_COUPEE"}
RAYON_M = {"ROUTE": 25, "INONDATION": 100, "DANGER": 50}


def _cercle(latitude, longitude, rayon_m, cotes=12):
    dlat = rayon_m / 111_000.0
    dlon = rayon_m / (111_000.0 * max(0.2, math.cos(math.radians(latitude))))
    anneau = [[round(longitude + dlon * math.cos(2 * math.pi * k / cotes), 6),
               round(latitude + dlat * math.sin(2 * math.pi * k / cotes), 6)] for k in range(cotes)]
    return anneau + [anneau[0]]


def _anneaux(geometrie, tampon_m, simplification_m):
    """Les contours extérieurs ([[lon, lat], …]) d'une géométrie élargie de `tampon_m` mètres."""
    g = geometrie.clone()
    from .territoires import epsg_de_geometrie
    g.transform(epsg_de_geometrie(geometrie))             # Lambert 93 (ou Lambert NC) : des mètres
    zone = g.buffer(tampon_m).simplify(simplification_m, preserve_topology=True)
    zone.transform(4326)
    polygones = [zone] if zone.geom_type == "Polygon" else list(zone) if zone.geom_type == "MultiPolygon" else []
    return [[[round(x, 6), round(y, 6)] for x, y in p.exterior_ring.coords] for p in polygones if not p.empty]


def fermetures(utilisateur, environment, cadre, maintenant=None, request=None):
    """Les fermetures connues dans le cadre (ouest, sud, est, nord), pour le calcul d'itinéraire.

    - Marqueur « route coupée » (deux sens, ou sens non précisé) ou « inondation », validé par la
      régulation ou posé depuis le site par la régulation : PHYSIQUE.
    - Route coupée dans un seul sens, danger, ou marqueur pas encore validé (terrain, radio) :
      DECONSEILLE.
    - Arrêté DiaLog « circulation interdite » en vigueur : ADMINISTRATIF.
    - Tronçon Vigicrues en vigilance rouge : DECONSEILLE à 300 m (l'exclure couperait tous les
      ponts de la rivière).
    """
    from django.contrib.gis.geos import Polygon
    from django.db.models import Q
    from django.utils import timezone

    from . import marqueurs_terrain as mt
    from .models import ArreteCirculation, MarqueurTerrain, TronconVigilanceCrues

    maintenant = maintenant or timezone.now()
    zone = Polygon.from_bbox(cadre)
    zone.srid = 4326
    resultat = []

    marqueurs = (mt.visibles_par(utilisateur, environment, request=request,
                                 parmi=MarqueurTerrain.objects.filter(actif=True, location__intersects=zone))
                 .exclude(decision=MarqueurTerrain.Decision.CLOS)
                 .filter(Q(genre__startswith="ROUTE_COUPEE") | Q(genre__in=["INONDATION", "DANGER"])))
    for m in marqueurs[:FERMETURES_MAX]:
        valide = m.decision == MarqueurTerrain.Decision.PRIS_EN_COMPTE or m.source == MarqueurTerrain.Source.SITE
        if m.genre in ROUTES_COUPEES or m.genre == "INONDATION":
            genre = PHYSIQUE if valide else DECONSEILLE
        else:
            genre = DECONSEILLE
        rayon = RAYON_M["INONDATION"] if m.genre == "INONDATION" else RAYON_M["DANGER"] if m.genre == "DANGER" else RAYON_M["ROUTE"]
        resultat.append({
            "id": f"m-{m.id}", "genre": genre, "libelle": mt.libelle(m),
            "source": "validé" if valide else "non validé", "depuis": m.cree_le.isoformat(),
            "anneaux": [_cercle(m.location.y, m.location.x, rayon)],
        })

    arretes = ArreteCirculation.objects.filter(categorie=ArreteCirculation.Categorie.FERMETURE, geometrie__intersects=zone).filter(
        Q(debut__isnull=True) | Q(debut__lte=maintenant)).filter(Q(fin__isnull=True) | Q(fin__gte=maintenant))
    for a in arretes[:FERMETURES_MAX]:
        anneaux = _anneaux(a.geometrie, 12, 5)
        if anneaux:
            resultat.append({
                "id": f"a-{a.reference}", "genre": ADMINISTRATIF,
                "libelle": f"Arrêté : {a.voies or a.description or 'circulation interdite'}"[:200],
                "source": a.autorite or "DiaLog", "depuis": a.debut.isoformat() if a.debut else None, "anneaux": anneaux,
            })

    for t in TronconVigilanceCrues.objects.filter(niveau__gte=4, geometrie__intersects=zone)[:50]:
        anneaux = _anneaux(t.geometrie, 300, 60)
        if anneaux:
            resultat.append({
                "id": f"c-{t.code}", "genre": DECONSEILLE, "libelle": f"Crue (vigilance rouge) : {t.nom}",
                "source": "Vigicrues", "depuis": t.publie_le.isoformat() if t.publie_le else None, "anneaux": anneaux,
            })
    return resultat[:FERMETURES_MAX]


# ── Mode « véhicule de secours » ───────────────────────────────────────────────────────────

def crises_en_secours(utilisateur, environment):
    """Les crises en cours où la personne est chef d'une équipe engagée (mission en cours) : le
    mode véhicule de secours lui est ouvert pour elles (choix de Sylvain, 28/11/2026)."""
    from .models import Crisis, Mission

    missions = Mission.objects.filter(statut=Mission.Statut.EN_COURS, crise__isnull=False, crise__end_date__isnull=True,
                                      equipes__leader=utilisateur, crise__environment=environment)
    return list(Crisis.objects.filter(id__in=missions.values("crise_id")).distinct())
