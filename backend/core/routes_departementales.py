"""Routes départementales coupées ou dangereuses, publiées par les départements (01/01/2027).

Bison Futé ne couvre que le réseau national : pendant la tempête du 1er janvier, des dizaines de
départementales étaient inondées ou barrées en Gironde et rien ne remontait. Aucun flux national
n'existe pour elles. Le Département de la Gironde tient la liste à la main sur sa page
« Inforoutes » ; sa carte en ligne, elle, ne les portait pas ce jour-là.

La page est un texte rédigé pour le public, pas un format d'échange. Chaque ligne se lit « Commune –
D115 : chaussée inondée… ». Si la page parle de routes barrées sans qu'aucune ligne ne soit
reconnue, le relevé ÉCHOUE et l'écran dit « relevé ancien » : jamais une liste vide à tort.

POSITION : la page donne une commune et un numéro de route, sans kilomètre. Le point est posé au
milieu de la route dans la commune (BD TOPO de l'IGN), et l'écran dit qu'il est approximatif.

Les lignes rejoignent EvenementRoutier, sous une référence « DEP33: ». Le serveur seul appelle ;
rien de ce qui part ne désigne un utilisateur.
"""
import datetime
import hashlib
import html
import logging
import re
import unicodedata
from collections import namedtuple

import requests
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

#: Début de toutes les références des départements : le relevé de Bison Futé n'y touche pas.
PREFIXE = "DEP"
Page = namedtuple("Page", "departement nom url")
GIRONDE = Page("33", "Département de la Gironde", "https://www.gironde.fr/les-mobilites/inforoutes-les-travaux-sur-nos-routes")
#: code de la source (core/sources_ouvertes.py) -> page
PAGES = {"ROUTES_GIRONDE": GIRONDE}

DELAI_REPONSE_S = 20
TAILLE_MAX = 5 * 1024 * 1024
LIGNES_MAX = 400
WFS = "https://data.geopf.fr/wfs/ows"
GARDE_TRACE_S = 30 * 24 * 3600
GARDE_ECHEC_S = 3600
APPROXIMATIF = "Position approximative : la route dans la commune."
CENTRE = "Position approximative : centre de la commune."

_LIGNE = re.compile(r"^(?P<lieu>[^:–—]{2,80}?)\s*(?:–|—|\s-\s)\s*R?D\s?(?P<numero>\d{1,4}(?:\s?E\s?\d{0,3})?)\s*:\s*(?P<texte>.{3,600})$", re.I | re.S)
#: Anciennes communes que la page nomme encore : nom -> code INSEE de la commune d'aujourd'hui.
ANCIENNES = {"33": {"saint caprais de blaye": "33380"}}

_MOTS = re.compile(r"(route|chauss[ée]e)s? (barr|coup|inond|ferm)", re.I)
_MOIS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
_DATE = re.compile(rf"\b(\d{{1,2}})(?:er)? ({'|'.join(_MOIS)}) (20\d\d),? a (\d{{1,2}}) ?h ?(\d{{2}})?")


def _sans_accent(texte):
    plat = unicodedata.normalize("NFD", texte or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plat).strip()


def _nom(texte):
    return re.sub(r"\bst\b", "saint", re.sub(r"\bste\b", "sainte", _sans_accent(texte)))


def telecharger(page):
    reponse = requests.get(page.url, timeout=DELAI_REPONSE_S, headers={"User-Agent": "Assista-Crise (veille routiere)"})
    reponse.raise_for_status()
    if len(reponse.content) > TAILLE_MAX:
        raise ValueError(f"page de {len(reponse.content)} octets, refusée")
    return reponse.content.decode("utf-8", "replace")


def _texte(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def classer(texte):
    """(catégorie, natures) d'après la phrase du Département, ou None si la route est rendue."""
    t = _sans_accent(texte)
    barree = re.search(r"\b(barree?s?|coupee?s?|fermee?s?|interdite?s?)\b", t)
    if re.search(r"\b(rouverte?s?|reouverte?s?|retablie?s?|(n est|ne sont) plus (barree|coupee|fermee|inondee)s?)\b", t):
        return None
    natures = [libelle for motif, libelle in (
        (r"\b(inond|submer|crue|eau sur)", "Inondation"), (r"\barbres?\b|\bbranches?\b", "Arbre"),
        (r"\b(poteau|cable|ligne electrique)", "Poteau ou câble"),
        (r"\b(affaisse|effondre|eboule|glissement|coulee)", "Chaussée ou talus effondré"),
        (r"\balternee?\b", "Circulation alternée"), (r"\bdeviation\b", "Déviation"),
    ) if re.search(motif, t)]
    if barree:
        return "FERMETURE", ["Route barrée", *natures]
    if "Inondation" in natures or re.search(r"sur la (chaussee|route|voie)", t):
        return "OBSTACLE", natures or ["Obstacle"]
    return "CONDITIONS", natures or ["Prudence"]


def analyser(source):
    """Page -> (heure de mise à jour annoncée ou None, [{lieu, route, texte}])."""
    corps = re.sub(r"<(script|style)\b.*?</\1>", " ", source, flags=re.S | re.I)
    lignes, debut = [], None
    for trouve in re.finditer(r"<li\b[^>]*>(.*?)</li>", corps, re.S | re.I):
        m = _LIGNE.match(_texte(trouve.group(1)))
        if m:
            debut = trouve.start() if debut is None else debut
            lignes.append({"lieu": m["lieu"].strip(), "route": "D" + re.sub(r"\s", "", m["numero"]).upper(),
                           "texte": m["texte"].strip()})
    if len(lignes) > LIGNES_MAX:
        raise ValueError(f"{len(lignes)} lignes, refusé")
    if not lignes and (_MOTS.search(_texte(corps)) or "inforoutes" not in _sans_accent(_texte(corps))):
        raise ValueError("page reconnue nulle part : sa forme a changé, relevé précédent conservé")
    publie_le = None
    if lignes:
        # La dernière date écrite avant la liste, pas celle d'un chantier plus bas.
        avant = re.sub(r"[^a-z0-9, ]+", " ", unicodedata.normalize("NFD", _texte(corps[:debut])).encode("ascii", "ignore").decode().lower())
        dates = _DATE.findall(re.sub(r" +", " ", avant))
        if dates:
            jour, mois, annee, heure, minute = dates[-1]
            try:
                publie_le = timezone.make_aware(datetime.datetime(int(annee), _MOIS.index(mois) + 1, int(jour), int(heure), int(minute or 0)),
                                                timezone.get_default_timezone())
            except ValueError:
                pass
    return publie_le, lignes


def milieu_de_la_route(route, commune):
    """(lon, lat) d'un point de la route dans la commune, None si elle n'y passe pas.
    Lève une exception réseau si l'IGN ne répond pas.

    Le cadre autour de la commune se sert de l'index de l'IGN : 0,1 s, contre 17 s en cherchant
    par code de commune."""
    if commune.centre_latitude is None or commune.centre_longitude is None:
        return None
    y, x = commune.centre_latitude, commune.centre_longitude
    cle = f"route-commune:{commune.code}:{route}"
    garde = cache.get(cle)
    if garde is not None:
        return garde or None
    reponse = requests.get(WFS, timeout=DELAI_REPONSE_S, params={
        "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:troncon_de_route",
        "OUTPUTFORMAT": "application/json", "COUNT": "1000", "PROPERTYNAME": "cpx_numero,insee_commune_gauche,insee_commune_droite,geometrie",
        "CQL_FILTER": f"cpx_numero='{route}' AND BBOX(geometrie,{y - 0.15:.4f},{x - 0.2:.4f},{y + 0.15:.4f},{x + 0.2:.4f})"})
    reponse.raise_for_status()
    points = [p[:2] for f in reponse.json().get("features", [])
              if commune.code in (f["properties"].get("insee_commune_gauche"), f["properties"].get("insee_commune_droite"))
              for p in (f.get("geometry") or {}).get("coordinates", [])]
    trouve = ()
    if points:
        x, y = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
        trouve = tuple(min(points, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2))
    cache.set(cle, trouve, GARDE_TRACE_S if trouve else GARDE_ECHEC_S)
    return trouve or None


def situer(lieu, route, communes):
    """(commune, lon, lat, précision) ou None. « Cadillac » désigne celle que la route traverse :
    Cadillac-sur-Garonne pour la D230, et non Cadillac-en-Fronsadais."""
    nom = _nom(lieu)
    ancienne = next((t[nom] for t in ANCIENNES.values() if nom in t), None)
    exactes = [c for c in communes if _nom(c.nom) == nom or c.code == ancienne]
    candidates = exactes + [c for c in communes if c not in exactes and _nom(c.nom).startswith(nom + " ")]
    for commune in candidates[:12]:
        try:
            point = milieu_de_la_route(route, commune)
        except (requests.RequestException, ValueError) as erreur:
            logger.warning("Tracé de la %s à %s indisponible : %s", route, commune.code, erreur)
            break
        if point:
            return commune, *point, APPROXIMATIF
    seule = exactes[0] if len(exactes) == 1 else candidates[0] if len(candidates) == 1 else None
    if seule is not None and seule.centre_latitude is not None:
        return seule, seule.centre_longitude, seule.centre_latitude, CENTRE
    return None


def enregistrer(page, publie_le, lignes, maintenant=None):
    """Remplace les lignes de ce département. Rend (écrites, [lignes sans position])."""
    from .models import Commune, EvenementRoutier

    maintenant = maintenant or timezone.now()
    communes = list(Commune.objects.filter(departement_code=page.departement).exclude(nom=None))
    racine, evenements, perdues = f"{PREFIXE}{page.departement}:", {}, []
    for ligne in lignes:
        classement = classer(ligne["texte"])
        if classement is None:
            continue
        place = situer(ligne["lieu"], ligne["route"], communes)
        if place is None:
            perdues.append(f"{ligne['lieu']} - {ligne['route']}")
            continue
        commune, lon, lat, precision = place
        empreinte = hashlib.sha256(f"{commune.code}|{ligne['route']}|{_sans_accent(ligne['texte'])}".encode()).hexdigest()[:20]
        evenements[racine + empreinte] = EvenementRoutier(
            reference=racine + empreinte, categorie=classement[0], natures=classement[1], route=ligne["route"],
            commune_nom=(commune.nom or "")[:120], description=ligne["texte"], localisation=precision,
            gestionnaire=page.nom, departement_code=page.departement, location=Point(lon, lat, srid=4326),
            mis_a_jour_le=publie_le, releve_le=maintenant)
    with transaction.atomic():
        EvenementRoutier.objects.filter(reference__startswith=racine).delete()
        EvenementRoutier.objects.bulk_create(evenements.values())
    if perdues:
        logger.warning("%s : %d routes sans position trouvée : %s", page.nom, len(perdues), ", ".join(perdues[:20]))
    cache.set(f"routes-sans-position:{page.departement}", perdues, 24 * 3600)
    return len(evenements), perdues


def relever_gironde():
    publie_le, lignes = analyser(telecharger(GIRONDE))
    return enregistrer(GIRONDE, publie_le, lignes)[0]


def resumes(departements):
    """Ce que l'écran dit de chaque page lue, pour les départements affichés."""
    from .models import EvenementRoutier
    from .sources_ouvertes import resume

    resultat = []
    for code, page in PAGES.items():
        if page.departement not in departements:
            continue
        lignes = EvenementRoutier.objects.filter(reference__startswith=f"{PREFIXE}{page.departement}:")
        resultat.append({**resume(code), "departement": page.departement, "nom": page.nom, "url": page.url,
                         "publie_le": lignes.values_list("mis_a_jour_le", flat=True).first(),
                         "sans_position": cache.get(f"routes-sans-position:{page.departement}") or []})
    return resultat
