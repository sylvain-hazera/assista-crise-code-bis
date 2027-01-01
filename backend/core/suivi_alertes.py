"""Suivre l'événement d'une alerte automatique tant qu'il dure (18/12/2026, Sylvain : « suivre
le déplacement de l'événement et adapter les contours à mesure qu'il progresse »).

Toutes les deux minutes (verifier_alertes_sismiques, après les phénomènes rapides) :

- **orage** : si sa cellule radar est encore suivie (même identifiant), la carte de l'alerte est
  refaite sur la dernière image (contour, couloir, trace, communes sous la pluie et atteintes) ;
  l'ancien contour reste en traîne (`passe`, les douze derniers) ; `fin_le` = l'heure de l'image ;
- **feu suivi par satellite** : position et puissance au dernier passage, les positions
  successives en trace ; `fin_le` = dernier passage où il est vu.

Une cellule disparue (l'orage est passé) ou un feu plus vu : rien ne change, l'alerte vieillit
(« terminée », puis grisée deux heures après sa fin). Ne lève jamais vers l'appelant."""
import logging

from django.utils import timezone

logger = logging.getLogger(__name__)

FENETRE_H = 12
PASSES_MAX = 12
POSITIONS_MAX = 48


def suivre(maintenant=None):
    """Met à jour les alertes dont l'événement a bougé ; rend leur nombre."""
    maintenant = maintenant or timezone.now()
    n = 0
    for fonction in (_orages, _feux):
        try:
            n += fonction(maintenant)
        except Exception:
            logger.exception("Suivi des alertes : %s en échec.", fonction.__name__)
    return n


def _recentes(phenomene, maintenant):
    import datetime

    from .models import AlerteNaturelle

    return AlerteNaturelle.objects.filter(phenomene=phenomene,
                                          emise_le__gte=maintenant - datetime.timedelta(hours=FENETRE_H))


def _point(lat, lon):
    from django.contrib.gis.geos import Point
    return Point(lon, lat, srid=4326)


def _orages(maintenant):
    from . import alerte_orage, alertes_naturelles
    from .models import CelluleOrage

    cellules, perimetres, n = {}, {}, 0
    for alerte in _recentes("ORAGES", maintenant).exclude(carte=None):
        carte = alerte.carte or {}
        cle = (carte.get("cellule"), carte.get("zone") or "METROPOLE")
        if not cle[0]:
            continue
        if cle not in cellules:
            cellules[cle] = (CelluleOrage.objects.filter(identifiant=cle[0], zone=cle[1])
                             .order_by("-heure_image").first())
        cellule = cellules[cle]
        if cellule is None or cellule.heure_image.isoformat() == carte.get("heure_image"):
            continue
        cle_p = (alerte.institution_id, alerte.portee, alerte.equipe_id)
        if cle_p not in perimetres:
            perimetres[cle_p] = alertes_naturelles.perimetre_de(alerte.institution, alerte.portee, alerte.equipe)
        nouvelle = alerte_orage.instantane(cellule, perimetres[cle_p])
        passes = [f for f in carte.get("features", []) if (f.get("properties") or {}).get("role") == "passe"]
        passes += [{"type": "Feature", "geometry": f["geometry"],
                    "properties": {"role": "passe", "heure": carte.get("heure_image")}}
                   for f in carte.get("features", []) if (f.get("properties") or {}).get("role") == "contour"]
        nouvelle["features"] = passes[-PASSES_MAX:] + nouvelle["features"]
        alerte.carte = nouvelle
        alerte.fin_le = cellule.heure_image
        alerte.suivi_le = maintenant
        alerte.lieu = _point(cellule.centre.y, cellule.centre.x)
        alerte.save(update_fields=["carte", "fin_le", "suivi_le", "lieu"])
        n += 1
    return n


def _feux(maintenant):
    from .models import FeuSuivi

    feux, n = {}, 0
    for alerte in _recentes("FEU_SUIVI", maintenant):
        if not alerte.cle.startswith("feu-mtg-"):
            continue
        identifiant = alerte.cle[len("feu-mtg-"):]
        if identifiant not in feux:
            feux[identifiant] = FeuSuivi.objects.filter(identifiant=identifiant).first()
        feu = feux[identifiant]
        if feu is None or (alerte.fin_le is not None and feu.dernier_vu <= alerte.fin_le and alerte.carte):
            continue
        carte = alerte.carte or {}
        positions = list(carte.get("positions") or [])
        if alerte.lieu is not None and not positions:
            positions.append([alerte.lieu.x, alerte.lieu.y])
        position = [round(feu.centre.x, 5), round(feu.centre.y, 5)]
        if not positions or positions[-1] != position:
            positions.append(position)
        positions = positions[-POSITIONS_MAX:]
        objets = []
        if len(positions) >= 2:
            objets.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": positions},
                           "properties": {"role": "trace"}})
        objets.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": position},
                       "properties": {"role": "lieu", "nom": f"{feu.puissance_mw:.0f} MW",
                                      "mw": round(feu.puissance_mw)}})
        alerte.carte = {"type": "FeatureCollection", "features": objets, "feu": identifiant,
                        "positions": positions, "heure_image": feu.dernier_vu.isoformat()}
        alerte.fin_le = feu.dernier_vu
        alerte.suivi_le = maintenant
        alerte.lieu = _point(feu.centre.y, feu.centre.x)
        alerte.save(update_fields=["carte", "fin_le", "suivi_le", "lieu"])
        n += 1
    return n


