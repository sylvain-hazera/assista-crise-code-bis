"""Heure et lieu d'un événement, écrits pour un message radio (04/12/2026).

Demande de Sylvain du 04/12/2026, après deux alertes séisme parties sur Fr_EMCOM avec 2 à 6 h de
retard (radio du bureau déconnectée) : pas d'expiration, mais **l'heure de l'événement dans le
message**, et une localisation plus précise que « près de Strasbourg ».

- `heure_radio` : « 04/12 09h52 », à l'heure légale du lieu (métropole, ou fuseau d'outre-mer).
- `lieu_radio` : « 8 km NE de Strasbourg (67), 48.621N 7.853E » : la commune la plus proche
  (moins de RAYON_KM), avec distance et direction depuis son centre, puis les coordonnées à trois
  décimales (une centaine de mètres). Hors de France, ou loin de toute commune : le libellé du
  catalogue, puis les coordonnées.

ASCII seulement : le texte part tel quel sur l'air (Meshtastic et MeshCore).
"""

import math
import unicodedata
from zoneinfo import ZoneInfo

from .meteo_france import FUSEAUX_OUTRE_MER

RAYON_KM = 30.0
FUSEAU_METROPOLE = ZoneInfo("Europe/Paris")
DIRECTIONS = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]


def ascii_radio(texte):
    return "".join(c for c in unicodedata.normalize("NFKD", texte or "") if not unicodedata.combining(c) and ord(c) < 128)


def _km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def direction(lat_depuis, lon_depuis, lat_vers, lon_vers):
    """Le point cardinal (8 secteurs, en français : O pour ouest) de `vers` vu depuis `depuis`."""
    dx = (lon_vers - lon_depuis) * math.cos(math.radians((lat_depuis + lat_vers) / 2))
    dy = lat_vers - lat_depuis
    cap = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    return DIRECTIONS[int((cap + 22.5) // 45) % 8]


def commune_la_plus_proche(lat, lon, rayon_km=RAYON_KM):
    """(commune, km) de la commune dont le centre est le plus proche, ou (None, None)."""
    from .models import Commune

    d = rayon_km / 111.0
    dlon = d / max(math.cos(math.radians(lat)), 0.2)
    meilleure, dist = None, None
    for c in Commune.objects.filter(centre_latitude__range=(lat - d, lat + d),
                                    centre_longitude__range=(lon - dlon, lon + dlon)).only(
            "code", "nom", "centre_latitude", "centre_longitude", "departement_code"):
        km = _km(lat, lon, c.centre_latitude, c.centre_longitude)
        if km <= rayon_km and (dist is None or km < dist):
            meilleure, dist = c, km
    return meilleure, dist


def coordonnees(lat, lon):
    return f"{abs(lat):.3f}{'N' if lat >= 0 else 'S'} {abs(lon):.3f}{'E' if lon >= 0 else 'O'}"


def quand_et_ou(lat, lon, quand, defaut=""):
    """« le 04/12 a 09h52, 8 km NE de Strasbourg (67), 48.621N 7.853E » (heure du lieu)."""
    commune, km = commune_la_plus_proche(lat, lon)
    heure = heure_radio(quand, commune.departement_code if commune is not None else None)
    lieu = lieu_radio(lat, lon, defaut, trouvee=(commune, km))
    if not heure:
        return lieu
    jour, hm = heure.split(" ")
    return f"le {jour} a {hm}, {lieu}"


def lieu_radio(lat, lon, defaut="", trouvee=None):
    """« 8 km NE de Strasbourg (67), 48.621N 7.853E » ; « a Talence (33), … » à moins d'un km."""
    commune, km = trouvee if trouvee is not None else commune_la_plus_proche(lat, lon)
    if commune is not None:
        nom = f"{commune.nom} ({commune.departement_code})" if commune.departement_code else commune.nom
        if km < 1:
            lieu = f"a {nom}"
        else:
            lieu = f"{km:.0f} km {direction(commune.centre_latitude, commune.centre_longitude, lat, lon)} de {nom}"
    else:
        lieu = defaut
    return ascii_radio(f"{lieu}, {coordonnees(lat, lon)}" if lieu else coordonnees(lat, lon))


def fuseau(departement_code=None):
    nom = FUSEAUX_OUTRE_MER.get(departement_code or "")
    return ZoneInfo(nom) if nom else FUSEAU_METROPOLE


def heure_radio(quand, departement_code=None):
    """« 04/12 09h52 » à l'heure légale du lieu ; chaîne vide si l'heure est inconnue."""
    if quand is None:
        return ""
    local = quand.astimezone(fuseau(departement_code))
    return f"{local:%d/%m} {local:%H}h{local:%M}"
