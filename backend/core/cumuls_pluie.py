"""Cumuls de pluie, tombés et attendus (01/01/2027) : deux couches de la carte, et les deux côte à
côte pour une commune ou un point.

TOMBÉ — selon les relevés du radar
Les cumuls par commune sur 1 h, 3 h et 24 h que tient core/orages.cumuler_pluie, toutes les cinq
minutes. L'image donne à chaque point la valeur de la commune la plus proche : la carte et le tableau
disent ainsi la même chose. Une estimation du radar, pas une mesure de pluviomètre.

ATTENDU — prévision de Météo-France
Le modèle AROME (2,5 km) publie des cumuls tout faits, à chaque heure et jusqu'à 51 heures, calculés
toutes les trois heures. On en copie trois : 6, 12 et 24 heures à partir de l'heure en cours. Un
calcul paraît quatre à six heures après son heure, et n'atteint donc pas 48 heures : la seconde
journée vient du modèle ARPEGE (10 km), ajoutée à la première. Le total sur 48 heures ne peut donc
jamais être plus petit que celui sur 24. Métropole et Corse. Pluie et neige fondue, en mm.

Les quatre durées sont écrites ENSEMBLE ou pas du tout : deux calculs mélangés pourraient donner plus
de pluie en six heures qu'en vingt-quatre. Cinq grilles par heure, 8 Mo ; même clé et même règle que
le reste de la veille : seul le serveur appelle.

Une valeur absente n'est jamais rendue comme un zéro : l'écran dit alors « indisponible ».
"""
import datetime
import io
import logging
import math
import time
import zlib

import requests
from django.db import transaction
from django.utils import timezone

from . import meteo_france, pluie, rafales

logger = logging.getLogger(__name__)

URL_AROME = ("https://public-api.meteofrance.fr/public/arome/1.0/wcs/"
             "MF-NWP-HIGHRES-AROME-0025-FRANCE-WCS/GetCoverage")
URL_ARPEGE = ("https://public-api.meteofrance.fr/public/arpege/1.0/wcs/"
              "MF-NWP-GLOBAL-ARPEGE-01-EUROPE-WCS/GetCoverage")
COUVERTURE = "TOTAL_PRECIPITATION__GROUND_OR_WATER_SURFACE"
DELAI_REPONSE_S = 60
PAUSE_ENTRE_GRILLES_S = 1

EMPRISE = pluie.EMPRISE
OUEST, SUD, EST, NORD = EMPRISE
PAS_AROME, PAS_ARPEGE = 0.025, 0.1
LARGEUR, HAUTEUR = 621, 421
RAPPORT = 4                                  # points AROME par point ARPEGE
EMPRISE_IMAGE = (OUEST - PAS_AROME / 2, SUD - PAS_AROME / 2, EST + PAS_AROME / 2, NORD + PAS_AROME / 2)

#: Durées attendues, et le nom que le service donne à celles d'AROME.
DUREES_AROME = {6: "PT6H", 12: "PT12H", 24: "P1D"}
DUREES = (6, 12, 24, 48)
#: Durées des cumuls tombés.
FENETRES = ("1h", "3h", "24h")
CALCULS_ESSAYES_AROME, CALCULS_ESSAYES_ARPEGE = 5, 4
#: Au-delà, une durée qui commençait il y a trop longtemps n'est plus « à venir ».
RETARD_MAX = datetime.timedelta(hours=3)
#: Rayon où l'on cherche le plus fort cumul attendu : un modèle place rarement une averse au
#: kilomètre près.
RAYON_AUTOUR_KM = 10

#: En dessous, rien de notable n'est attendu : un gros cumul déjà tombé n'annonce plus rien.
ATTENDU_MIN_MM = 10

ABSENT = 65535
CUMUL_MAX_PLAUSIBLE_MM = 2000

#: Paliers (mm, à partir de) et teintes : les couleurs de la pluie du radar, étirées aux cumuls.
PALIERS = (
    (0.2, "#a9b8c9"), (1, "#bfdbfe"), (5, "#60a5fa"), (10, "#2563eb"), (20, "#16a34a"), (30, "#facc15"),
    (50, "#f97316"), (80, "#dc2626"), (120, "#a21caf"), (200, "#4a044e"),
)
OPACITE = 210

#: Au-delà de cette distance de toute commune (mer, pays voisins), l'image du tombé reste vide.
DISTANCE_MAX_KM = 9
#: Côté d'un point de l'image du tombé, en km environ.
MAILLE_TOMBE_KM = 1.2

_IMAGES = {}
IMAGES_EN_MEMOIRE = 16
_COMMUNES_PAR_POINT = {}


def legende():
    return [{"a_partir_de_mm": seuil, "couleur": couleur} for seuil, couleur in PALIERS]


# ── Attendu : relevé ─────────────────────────────────────────────────────────

def heure_en_cours(maintenant):
    return maintenant.astimezone(datetime.timezone.utc).replace(minute=0, second=0, microsecond=0)


def calculs_candidats(maintenant, pas_h, nombre):
    """Heures des derniers calculs possibles d'un modèle lancé toutes les `pas_h` heures."""
    heure = heure_en_cours(maintenant)
    dernier = heure - datetime.timedelta(hours=heure.hour % pas_h)
    return [dernier - datetime.timedelta(hours=pas_h * rang) for rang in range(nombre)]


def telecharger(url, duree, calcul, fin):
    """TIFF du cumul de la `duree` qui s'achève à `fin`, ou None si ce calcul ne le propose pas."""
    cle = meteo_france.lire_cle()
    if cle is None:
        raise meteo_france.CleAbsente()
    reponse = meteo_france.avec_reprise(lambda: requests.get(
        url, headers={"apikey": cle}, timeout=DELAI_REPONSE_S, params=[
            ("service", "WCS"), ("version", "2.0.1"),
            ("coverageid", f"{COUVERTURE}___{calcul:%Y-%m-%dT%H.%M.%SZ}_{duree}"),
            ("subset", f"time({pluie._instant_api(fin)})"),
            ("subset", f"lat({SUD},{NORD})"), ("subset", f"long({OUEST},{EST})"), ("format", "image/tiff"),
        ]))
    if reponse.status_code in (400, 404):
        return None
    reponse.raise_for_status()
    return reponse.content if reponse.content[:4] in (b"II*\x00", b"MM\x00*") else None


def lire(octets, pas):
    """Grille en mm, NaN là où la valeur manque ; ValueError si elle n'est pas celle demandée."""
    import numpy

    grille, ouest, nord, pas_lu = rafales.lire_grille_tiff(octets)
    attendue = (HAUTEUR, LARGEUR) if pas == PAS_AROME else ((HAUTEUR - 1) // RAPPORT + 1, (LARGEUR - 1) // RAPPORT + 1)
    if grille.shape != attendue or abs(pas_lu - pas) > 1e-6 or abs(ouest - OUEST) > 1e-6 or abs(nord - NORD) > 1e-6:
        raise ValueError("grille de cumuls posée ailleurs que sur l'emprise demandée")
    valide = numpy.isfinite(grille) & (grille > -0.1) & (grille < CUMUL_MAX_PLAUSIBLE_MM)
    return numpy.where(valide, numpy.maximum(grille, 0), numpy.nan)


def affiner(grille):
    """Grille ARPEGE ramenée aux points d'AROME (interpolation entre ses points)."""
    import numpy
    from scipy import ndimage

    lignes, colonnes = numpy.mgrid[0:HAUTEUR, 0:LARGEUR] / RAPPORT
    return ndimage.map_coordinates(grille, [lignes, colonnes], order=1, mode="nearest")


def coder(grille):
    """Dixièmes de mm sur 16 bits, compressés."""
    import numpy

    dixiemes = numpy.where(numpy.isfinite(grille), numpy.round(numpy.nan_to_num(grille) * 10), ABSENT)
    return zlib.compress(dixiemes.astype("<u2").tobytes(), 6)


def decoder(donnees):
    """L'inverse de `coder` : mm, NaN là où la valeur manque."""
    import numpy

    dixiemes = numpy.frombuffer(zlib.decompress(bytes(donnees)), dtype="<u2").reshape(HAUTEUR, LARGEUR)
    return numpy.where(dixiemes == ABSENT, numpy.nan, dixiemes / 10)


def _seconde_journee(debut, maintenant):
    """Cumul ARPEGE de la 24e à la 48e heure, aux points d'AROME, ou None."""
    for calcul in calculs_candidats(maintenant, 6, CALCULS_ESSAYES_ARPEGE):
        time.sleep(PAUSE_ENTRE_GRILLES_S)
        contenu = telecharger(URL_ARPEGE, "P1D", calcul, debut + datetime.timedelta(hours=48))
        if contenu is not None:
            return affiner(lire(contenu, PAS_ARPEGE))
    return None


def relever(maintenant=None):
    """Copie les cumuls attendus à partir de l'heure en cours, depuis le calcul le plus récent. Ne
    redemande rien tant que ni l'heure ni le calcul n'ont changé. Rend le nombre de durées en base."""
    from .models import CumulPluiePrevu

    maintenant = maintenant or timezone.now()
    debut = heure_en_cours(maintenant)
    connues = {c.heures: (c.debut, c.calcul) for c in CumulPluiePrevu.objects.defer("grille")}
    calcul, grilles = None, {}
    for candidat in calculs_candidats(maintenant, 3, CALCULS_ESSAYES_AROME):
        if all(connues.get(h) == (debut, candidat) for h in DUREES_AROME):
            if 48 in connues:
                return len(connues)
            calcul = candidat                # il ne manquait que la seconde journée
            break
        contenu = telecharger(URL_AROME, DUREES_AROME[6], candidat, debut + datetime.timedelta(hours=6))
        if contenu is not None:
            calcul, grilles[6] = candidat, lire(contenu, PAS_AROME)
            break
    if calcul is None:
        raise ValueError("aucun calcul du modèle AROME ne répond pour les cumuls de pluie")

    if grilles:
        for heures in (12, 24):
            time.sleep(PAUSE_ENTRE_GRILLES_S)
            contenu = telecharger(URL_AROME, DUREES_AROME[heures], calcul, debut + datetime.timedelta(hours=heures))
            if contenu is None:
                raise ValueError(f"cumul sur {heures} h absent du calcul : rien n'est remplacé")
            grilles[heures] = lire(contenu, PAS_AROME)
        premiere = grilles[24]
    else:
        premiere = decoder(CumulPluiePrevu.objects.get(heures=24).grille)
    try:
        seconde = _seconde_journee(debut, maintenant)
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Cumuls de pluie : seconde journée non relevée (%s).", type(exc).__name__)
        seconde = None
    if seconde is not None:
        grilles[48] = premiere + seconde

    with transaction.atomic():
        # Sans seconde journée, mieux vaut aucun total sur 48 h qu'un total d'une autre heure.
        CumulPluiePrevu.objects.exclude(heures__in=[h for h in DUREES if h in grilles or connues.get(h) == (debut, calcul)]).delete()
        for heures, grille in grilles.items():
            CumulPluiePrevu.objects.update_or_create(heures=heures, defaults={
                "debut": debut, "fin": debut + datetime.timedelta(hours=heures), "calcul": calcul,
                "grille": coder(grille), "releve_le": maintenant})
    return CumulPluiePrevu.objects.count()


# ── Lecture ──────────────────────────────────────────────────────────────────

def attendus(maintenant=None, avec_grille=False):
    """Les durées encore « à venir », de la plus courte à la plus longue."""
    from .models import CumulPluiePrevu

    maintenant = maintenant or timezone.now()
    lignes = CumulPluiePrevu.objects.filter(debut__gt=maintenant - RETARD_MAX).order_by("heures")
    return list(lignes if avec_grille else lignes.defer("grille"))


def _attendu_au_point(latitude, longitude, maintenant):
    """[{heures, debut, fin, mm, max_autour_mm}] au point, liste vide s'il n'y a rien à dire."""
    import numpy

    if not (OUEST <= longitude <= EST and SUD <= latitude <= NORD):
        return []
    ligne, colonne = round((NORD - latitude) / PAS_AROME), round((longitude - OUEST) / PAS_AROME)
    dl = math.ceil(RAYON_AUTOUR_KM / (PAS_AROME * 111.2))
    dc = math.ceil(RAYON_AUTOUR_KM / (PAS_AROME * 111.2 * math.cos(math.radians(latitude))))
    l0, c0 = max(0, ligne - dl), max(0, colonne - dc)
    resultat = []
    for cumul in attendus(maintenant, avec_grille=True):
        grille = decoder(cumul.grille)
        ici = float(grille[ligne, colonne])
        if math.isnan(ici):
            continue
        carre = grille[l0:ligne + dl + 1, c0:colonne + dc + 1]
        y, x = numpy.ogrid[l0:l0 + carre.shape[0], c0:c0 + carre.shape[1]]
        proche = numpy.hypot((y - ligne) * PAS_AROME * 111.2,
                             (x - colonne) * PAS_AROME * 111.2 * math.cos(math.radians(latitude))) <= RAYON_AUTOUR_KM
        resultat.append({"heures": cumul.heures, "debut": cumul.debut, "fin": cumul.fin, "mm": round(ici, 1),
                         "max_autour_mm": round(float(numpy.nanmax(carre[proche])), 1)})
    return resultat


def _tombe_au_point(zone, latitude, longitude, maintenant):
    """{"heure", "mm": {1h, 3h, 24h}} de la commune la plus proche, ou None si le radar ne voit pas
    cet endroit ou ne répond plus."""
    from . import orages, pluie_au_point
    from .models import Commune, CumulPluieCommune

    if pluie_au_point.lire_radar(zone, latitude, longitude, maintenant) is None:
        return None
    heure = orages.derniere_image_pluie()
    if heure is None or maintenant - heure > orages.FRAICHEUR_MAX:
        return None
    cos = math.cos(math.radians(latitude))
    communes = Commune.objects.filter(
        centre_latitude__range=(latitude - 0.2, latitude + 0.2),
        centre_longitude__range=(longitude - 0.3, longitude + 0.3)).values_list("code", "centre_latitude", "centre_longitude")
    proche = min(communes, key=lambda c: math.hypot(c[1] - latitude, (c[2] - longitude) * cos), default=None)
    if proche is None:
        return None
    c = CumulPluieCommune.objects.filter(pk=proche[0]).first()
    return {"heure": heure, "mm": {"1h": c.mm_1h if c else 0, "3h": c.mm_3h if c else 0, "24h": c.mm_24h if c else 0}}


# ── L'épisode : ce qui est tombé, plus ce qui arrive ─────────────────────────

def tombe_avant(mm, debut, heure):
    """Ce qui est tombé AVANT le début de la prévision. Elle part du début de l'heure, le radar va
    jusqu'à maintenant : sans ce retrait, la même pluie serait comptée deux fois. `mm` : cumuls
    1 h, 3 h et 24 h à `heure`."""
    minutes = (heure - debut).total_seconds() / 60
    if minutes <= 0:
        return mm["24h"]
    depuis = (mm["1h"] * minutes / 60 if minutes <= 60
              else mm["1h"] + (mm["3h"] - mm["1h"]) * min(minutes - 60, 120) / 120)
    return max(0.0, mm["24h"] - depuis)


def additionner(tombe, attendu_24):
    """{"mm", "tombe_mm", "attendu_mm", "debut", "fin"} : 24 h passées et 24 h à venir, ou None s'il
    manque l'un des deux. En mm entiers, dont la somme tombe juste."""
    if tombe is None or attendu_24 is None:
        return None
    total = round(tombe_avant(tombe["mm"], attendu_24["debut"], tombe["heure"]) + attendu_24["mm"])
    a_venir = min(total, round(attendu_24["mm"]))
    return {"mm": total, "tombe_mm": total - a_venir, "attendu_mm": a_venir,
            "debut": attendu_24["debut"], "fin": attendu_24["fin"]}


def episodes(communes, maintenant, memoire=None):
    """Pour chaque commune (code, nom, latitude, longitude, …) où il est attendu au moins
    `ATTENDU_MIN_MM` en 24 h : {"commune", "tombe" (mm, None si le radar se tait), "attendu" {6, 12,
    24: mm}, "total", "debut", "fin"}. `memoire` garde les grilles lues d'un périmètre à l'autre."""
    from . import orages
    from .models import CumulPluieCommune

    memoire = {} if memoire is None else memoire
    if "cumuls" not in memoire:
        memoire["cumuls"] = {c.heures: (c, decoder(c.grille)) for c in attendus(maintenant, avec_grille=True)}
    prevus = {h: v for h, v in memoire["cumuls"].items() if h <= 24}
    if 24 not in prevus:
        return []
    heure = orages.derniere_image_pluie()
    radar = heure is not None and maintenant - heure <= orages.FRAICHEUR_MAX
    tombes = {code: {"1h": m1, "3h": m3, "24h": m24} for code, m1, m3, m24 in CumulPluieCommune.objects.filter(
        commune_code__in=[c[0] for c in communes]).values_list("commune_code", "mm_1h", "mm_3h", "mm_24h")} if radar else {}
    debut, fin = prevus[24][0].debut, prevus[24][0].fin
    resultat = []
    for commune in communes:
        latitude, longitude = commune[2], commune[3]
        if not (OUEST <= longitude <= EST and SUD <= latitude <= NORD):
            continue
        ligne, colonne = round((NORD - latitude) / PAS_AROME), round((longitude - OUEST) / PAS_AROME)
        mm = {h: float(grille[ligne, colonne]) for h, (_c, grille) in prevus.items()}
        if not mm[24] >= ATTENDU_MIN_MM:          # NaN compris
            continue
        tombe = tombe_avant(tombes.get(commune[0]) or dict.fromkeys(FENETRES, 0.0), debut, heure) if radar else None
        resultat.append({"commune": commune, "tombe": tombe, "attendu": mm, "total": (tombe or 0.0) + mm[24],
                         "debut": debut, "fin": fin})
    return resultat


_AVANT = {}


def tombe_plus_tot(heure, debut):
    """Ce qui est tombé entre 48 h avant `debut` et 24 h avant `heure` (dernière image) : ({code: mm},
    nombre d'images lues, heure de la première donnée ou None). À ajouter au cumul sur 24 h."""
    from .models import PluieCommunesHeure, PluieCommunesImage

    cle = (heure, debut)
    if cle not in _AVANT:
        depuis = debut - datetime.timedelta(hours=48)
        morceaux = [(h, v, n) for h, v, n in PluieCommunesHeure.objects.filter(heure__gte=depuis)
                    .values_list("heure", "valeurs", "images")]
        morceaux += [(h, v, 1) for h, v in PluieCommunesImage.objects.filter(
            heure__gte=depuis, heure__lte=heure - datetime.timedelta(hours=24)).values_list("heure", "valeurs")]
        sommes = {}
        for _h, valeurs, _n in morceaux:
            for code, mm in valeurs.items():
                sommes[code] = sommes.get(code, 0.0) + mm
        _AVANT.clear()
        _AVANT[cle] = (sommes, sum(n for *_, n in morceaux), min((h for h, *_ in morceaux), default=None))
    return _AVANT[cle]


#: Durées d'un épisode : autant d'heures passées que d'heures à venir.
EPISODES = (24, 48)


def tableau(communes, maintenant=None):
    """L'épisode pluvieux par commune (Sylvain, 01/01/2027) : 24 h passées et 24 h à venir, 48 et 48.
    `communes` : [(code, nom, latitude, longitude)]. Chaque valeur vaut None si elle manque, jamais 0."""
    from . import orages
    from .models import CumulPluieCommune

    maintenant = maintenant or timezone.now()
    prevus = {c.heures: (c, decoder(c.grille)) for c in attendus(maintenant, avec_grille=True) if c.heures in EPISODES}
    heure = orages.derniere_image_pluie()
    radar = heure is not None and maintenant - heure <= orages.FRAICHEUR_MAX
    # Sans prévision, le passé se compte jusqu'à la dernière image.
    debut = next(iter(prevus.values()))[0].debut if prevus else heure
    tombes, plus_tot, images_plus_tot, depuis = {}, {}, 0, None
    if radar:
        tombes = {code: {"1h": a, "3h": b, "24h": c} for code, a, b, c in CumulPluieCommune.objects.filter(
            commune_code__in=[c[0] for c in communes]).values_list("commune_code", "mm_1h", "mm_3h", "mm_24h")}
        plus_tot, images_plus_tot, depuis = tombe_plus_tot(heure, debut)
    lignes = []
    for code, nom, latitude, longitude in communes:
        en_grille = OUEST <= longitude <= EST and SUD <= latitude <= NORD
        ligne, colonne = round((NORD - latitude) / PAS_AROME), round((longitude - OUEST) / PAS_AROME)
        episodes_ = {}
        for duree in EPISODES:
            tombe = attendu = None
            if radar:
                mm = dict(tombes.get(code) or dict.fromkeys(FENETRES, 0.0))
                if duree == 48:
                    mm["24h"] += plus_tot.get(code, 0.0)
                tombe = round(tombe_avant(mm, debut, heure), 1)
            if en_grille and duree in prevus:
                lu = float(prevus[duree][1][ligne, colonne])
                attendu = None if math.isnan(lu) else round(lu, 1)
            episodes_[str(duree)] = {"tombe_mm": tombe, "attendu_mm": attendu,
                                     "total_mm": None if tombe is None or attendu is None else round(tombe + attendu, 1)}
        lignes.append({"code": code, "nom": nom, "episodes": episodes_})
    return {
        "debut_prevision": debut if prevus else None, "calcul": max((c.calcul for c, _ in prevus.values()), default=None),
        "heure_radar": heure if radar else None,
        "fins": {str(h): c.fin for h, (c, _g) in prevus.items()},
        # Première pluie connue, tant que les 48 heures passées ne sont pas complètes.
        "radar_depuis": depuis if radar and images_plus_tot < 0.95 * 288 else None,
        "passe_48h_complet": bool(radar and images_plus_tot >= 0.95 * 288),
        "communes": lignes,
    }


def au_point(zone, latitude, longitude, maintenant=None):
    maintenant = maintenant or timezone.now()
    tombe = _tombe_au_point(zone, latitude, longitude, maintenant)
    attendu = _attendu_au_point(latitude, longitude, maintenant)
    return {"tombe": tombe, "attendu": attendu,
            "total": additionner(tombe, next((a for a in attendu if a["heures"] == 24), None))}


# ── Images ───────────────────────────────────────────────────────────────────

def _peindre(valeurs):
    """PNG d'une grille de mm : une teinte par palier, transparent sous le premier et là où la
    valeur manque."""
    import numpy
    from PIL import Image

    # Au dixième : 0,2 mm en nombres à virgule ne doit pas tomber juste sous le palier de 0,2.
    dixiemes = numpy.round(numpy.nan_to_num(valeurs, nan=0.0) * 10)
    image = Image.fromarray(numpy.digitize(dixiemes, [round(s * 10) for s, _ in PALIERS]).astype(numpy.uint8))
    palette = [0, 0, 0] + [int(couleur[i:i + 2], 16) for _, couleur in PALIERS for i in (1, 3, 5)]
    image.putpalette(palette)
    tampon = io.BytesIO()
    image.save(tampon, format="PNG", optimize=True, transparency=bytes([0] + [OPACITE] * len(PALIERS)))
    return tampon.getvalue()


def _en_memoire(cle, fabriquer):
    if cle not in _IMAGES:
        image = fabriquer()
        while len(_IMAGES) >= IMAGES_EN_MEMOIRE:
            del _IMAGES[next(iter(_IMAGES))]
        _IMAGES[cle] = image
    return _IMAGES[cle]


def image_attendue(cumul):
    ouest, sud, est, nord = EMPRISE_IMAGE
    lignes = pluie.lignes_mercator(HAUTEUR, LARGEUR, sud, nord, ouest, est)
    return _en_memoire(("attendu", cumul.heures, cumul.debut, cumul.calcul, cumul.releve_le),
                       lambda: _peindre(decoder(cumul.grille)[lignes]))


def _communes_par_point(emprise):
    """(codes, rang de la commune la plus proche par point de l'image, -1 loin de toute commune).
    Calculé une fois par processus : les communes ne bougent pas."""
    if emprise in _COMMUNES_PAR_POINT:
        return _COMMUNES_PAR_POINT[emprise]

    import numpy
    from scipy.spatial import cKDTree

    from .models import Commune

    ouest, sud, est, nord = emprise
    communes = list(Commune.objects.filter(
        centre_longitude__range=(ouest, est), centre_latitude__range=(sud, nord))
        .values_list("code", "centre_longitude", "centre_latitude"))
    haut, bas = pluie._mercator(nord), pluie._mercator(sud)
    milieu = math.cos(math.radians((sud + nord) / 2))
    largeur = max(1, round(math.radians(est - ouest) * 6371 * milieu / MAILLE_TOMBE_KM))
    hauteur = max(1, round((haut - bas) / math.radians(est - ouest) * largeur))
    if not communes:
        return [], numpy.full((hauteur, largeur), -1)
    x = math.radians(ouest) + (numpy.arange(largeur) + 0.5) * math.radians(est - ouest) / largeur
    y = haut - (numpy.arange(hauteur) + 0.5) * (haut - bas) / hauteur
    arbre = cKDTree([(math.radians(lon), pluie._mercator(lat)) for _, lon, lat in communes])
    points = numpy.stack(numpy.meshgrid(x, y), axis=-1)
    distances, rangs = arbre.query(points.reshape(-1, 2))
    # Mercator étire les distances de 1/cos(latitude), soit cosh(y).
    km = distances.reshape(hauteur, largeur) * 6371 / numpy.cosh(y)[:, None]
    resultat = [c[0] for c in communes], numpy.where(km <= DISTANCE_MAX_KM, rangs.reshape(hauteur, largeur), -1)
    if len(_COMMUNES_PAR_POINT) >= 6:
        _COMMUNES_PAR_POINT.clear()
    _COMMUNES_PAR_POINT[emprise] = resultat
    return resultat


def image_tombee(emprise, fenetre, heure):
    """Image du cumul par commune sur `fenetre` (1h, 3h, 24h), à l'heure du dernier radar."""
    def fabriquer():
        import numpy

        from .models import CumulPluieCommune
        codes, rangs = _communes_par_point(emprise)
        mm = dict(CumulPluieCommune.objects.values_list("commune_code", f"mm_{fenetre}"))
        valeurs = numpy.array([mm.get(code, 0.0) for code in codes] + [0.0])      # -1 : la dernière, vide
        return _peindre(valeurs[rangs])
    return _en_memoire(("tombe", emprise, fenetre, heure), fabriquer)
