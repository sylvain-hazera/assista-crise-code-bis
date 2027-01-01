"""Pluie en un point pour l'heure qui vient (28/12/2026) : point choisi sur la carte météo, position
de l'intervenant dans sa veille et sur sa carte.

Deux réponses, jamais mélangées, qui peuvent se contredire :
- `radar` : pluie en cours selon la dernière image, puis NOS ESTIMATIONS sur une heure
  (core/prevision_immediate.aux_points) — elles déplacent la pluie sans la faire naître ni mourir ;
- `meteo_france` : la PRÉVISION d'AROME-PI sur trois heures, lue dans les images de la carte
  (core/pluie.py). Métropole seulement. Sans intensité : la palette de ces images n'est pas publiée.

Chacune vaut None quand elle ne peut pas répondre (hors couverture, images dépassées) : l'écran
doit alors dire « indisponible », jamais « pas de pluie ». Tout est lu dans les copies en base : la
position ne quitte pas ce serveur et n'est pas gardée.
"""
import datetime
import io

from django.utils import timezone

from . import cumuls_pluie, orages, pluie, prevision_immediate

#: Opacité (sur 255) à partir de laquelle l'image de Météo-France est peinte de façon visible : sa
#: première teinte s'éteint en fondu, et ses bords presque transparents ne se voient pas sur la carte.
OPACITE_VISIBLE = 40
#: Au-delà, le calcul de Météo-France est trop ancien pour qu'on le cite.
AGE_MAX_CALCUL = datetime.timedelta(hours=4)
#: Demi-côté du carré lu autour du point, en points d'image (environ 1 km chacun).
AUTOUR = 1


def lire_radar(zone, latitude, longitude, maintenant):
    """(image, intensité en mm/h autour du point), ou None : endroit que le radar ne voit pas, ou
    dernière image trop ancienne."""
    from .models import ImageRadarOrage
    image = ImageRadarOrage.objects.filter(zone=zone).order_by("-heure").first() if zone else None
    if image is None or maintenant - image.heure > orages.FRAICHEUR_MAX:
        return None
    grille = orages.GrilleRadar(None, image.projdef, image.x0, image.y0, image.heure, [], [])
    (ligne,), (colonne,) = grille.depuis_geo([longitude], [latitude])
    ligne, colonne = int(round(ligne)), int(round(colonne))
    if not (AUTOUR <= ligne < image.hauteur - AUTOUR and AUTOUR <= colonne < image.largeur - AUTOUR):
        return None
    valeurs = orages.decompacter(image.grille, image.largeur, image.hauteur)
    if valeurs[ligne, colonne] == orages.NODATA:
        return None
    carre = valeurs[ligne - AUTOUR:ligne + AUTOUR + 1, colonne - AUTOUR:colonne + AUTOUR + 1]
    vus = carre[carre != orages.NODATA]
    return image, round(float(vus.mean()) / 10, 1)


def _radar(zone, latitude, longitude, maintenant):
    lu = lire_radar(zone, latitude, longitude, maintenant)
    if lu is None:
        return None
    image, intensite = lu
    estimation = prevision_immediate.aux_points(
        zone, image.heure, {"point": (longitude, latitude)}, maintenant).get("point")
    return {"heure": image.heure, "intensite_mmh": intensite,
            "en_cours": intensite >= prevision_immediate.SEUIL_PLUIE_MMH, "estimation": estimation}


def _peinte(png, latitude, longitude):
    """Vrai si l'image de pluie prévue est peinte au point ou juste à côté."""
    from PIL import Image
    ouest, sud, est, nord = pluie.EMPRISE
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    haut, bas = pluie._mercator(nord), pluie._mercator(sud)
    colonne = min(image.width - 1, int((longitude - ouest) / (est - ouest) * image.width))
    ligne = min(image.height - 1, int((haut - pluie._mercator(latitude)) / (haut - bas) * image.height))
    carre = image.crop((max(0, colonne - AUTOUR), max(0, ligne - AUTOUR),
                        min(image.width, colonne + AUTOUR + 1), min(image.height, ligne + AUTOUR + 1)))
    return carre.getchannel("A").getextrema()[1] >= OPACITE_VISIBLE


def _meteo_france(zone, latitude, longitude, maintenant):
    from .models import ImagePluie
    ouest, sud, est, nord = pluie.EMPRISE
    if zone != orages.ZONE_PAR_DEFAUT or not (ouest <= longitude <= est and sud <= latitude <= nord):
        return None
    # Le quart d'heure en cours compte encore ; les échéances d'avant sont passées.
    images = [i for i in ImagePluie.objects.filter(echeance__gt=maintenant - pluie.PAS).order_by("echeance")
              if maintenant - i.calcul <= AGE_MAX_CALCUL]
    if not images:
        return None
    premiere = next((i.echeance for i in images if _peinte(bytes(i.image), latitude, longitude)), None)
    return {"calcul": max(i.calcul for i in images), "premiere_pluie": premiere, "jusqua": images[-1].echeance}


def au_point(latitude, longitude, maintenant=None):
    from .views_veille import _zone_radar_au_point
    maintenant = maintenant or timezone.now()
    zone = _zone_radar_au_point(longitude, latitude)
    return {"latitude": latitude, "longitude": longitude,
            "radar": _radar(zone, latitude, longitude, maintenant),
            "meteo_france": _meteo_france(zone, latitude, longitude, maintenant),
            # Combien il est tombé et combien on attend (01/01/2027).
            "cumuls": cumuls_pluie.au_point(zone, latitude, longitude, maintenant)}
