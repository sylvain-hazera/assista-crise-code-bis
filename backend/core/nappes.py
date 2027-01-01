"""Niveau des nappes souterraines : relevé de Hub'Eau, copie en base (01/01/2027).

SOURCE
API « Piézométrie » de Hub'Eau (https://hubeau.eaufrance.fr/page/api-piezometrie), chroniques en
temps réel du réseau ADES (BRGM). Licence Ouverte, aucune clé, outre-mer compris là où un ouvrage
transmet. Les ouvrages envoient leurs mesures une fois par jour environ : ce n'est PAS un suivi à
l'heure, contrairement aux stations en rivière (core/hauteurs_eau.py).

CE QUE C'EST
La profondeur de l'eau sous le repère de l'ouvrage : plus elle est petite, plus la nappe est haute ;
négative, l'eau est au-dessus du repère. Un ouvrage profond suit une nappe captive, qui bouge avec
les pompages et ne dit rien d'une inondation : la profondeur de l'ouvrage est donc servie avec la
mesure. Aucune alerte n'est tirée de ces valeurs.

Mesures brutes, non validées. Seul le serveur appelle, pour la France entière.
"""
import datetime

import requests
from django.contrib.gis.geos import Point
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .hauteurs_eau import DELAI_REPONSE_S, _pages

URL = "https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/"
# Les mesures arrivent par paquets quotidiens, et sont relues quatre fois par jour : depuis la veille.
FENETRE = datetime.timedelta(days=1)
# Hub'Eau ne rend jamais plus que les 20 000 premières lignes d'une demande : une zone qui en a
# davantage est coupée en deux, autant de fois qu'il le faut.
LIGNES_MAX = 20000
DECOUPES_MAX = 8
# Hexagone et Corse ; Antilles, Guyane et Saint-Pierre-et-Miquelon ; océan Indien.
ZONES = ((-5.5, 41.0, 9.8, 51.5), (-63.5, 2.0, -51.0, 47.5), (44.5, -22.0, 56.5, -12.0))
MINIMUM_PLAUSIBLE = 100
MESURE_VALABLE = datetime.timedelta(days=3)
OUBLI_APRES = datetime.timedelta(days=30)
HISTORIQUE_GARDE = datetime.timedelta(days=9)
TOLERANCE = datetime.timedelta(hours=8)
OUVRAGES_PAR_DEMANDE = 50
# Au-delà, un ouvrage suit une nappe profonde, sans lien direct avec une inondation.
OUVRAGE_PROFOND_M = 50


def _mesures(zone, depuis, profondeur=0):
    """Les mesures d'une zone (ouest, sud, est, nord) depuis une date."""
    params = {"bbox": ",".join(f"{c:.5f}" for c in zone), "date_debut_mesure": depuis,
              "fields": "code_bss,date_mesure,niveau_eau_ngf,profondeur_nappe,longitude,latitude"}

    def lire(taille):
        reponse = requests.get(URL + "chroniques_tr", params={**params, "size": taille}, timeout=DELAI_REPONSE_S)
        reponse.raise_for_status()
        return reponse.json()
    nombre = lire(1).get("count") or 0
    if nombre == 0:
        return []
    if nombre <= LIGNES_MAX:
        return lire(LIGNES_MAX).get("data") or []
    if profondeur >= DECOUPES_MAX:
        raise ValueError("trop de mesures dans une même zone : lecture abandonnée")
    ouest, sud, est, nord = zone
    if est - ouest >= nord - sud:
        milieu = (ouest + est) / 2
        moities = (ouest, sud, milieu, nord), (milieu, sud, est, nord)
    else:
        milieu = (sud + nord) / 2
        moities = (ouest, sud, est, milieu), (ouest, milieu, est, nord)
    return [ligne for moitie in moities for ligne in _mesures(moitie, depuis, profondeur + 1)]


def analyser(lignes):
    """Mesures -> {code: {"longitude", "latitude", "mesures": {instant: (profondeur, niveau NGF)}}}."""
    ouvrages = {}
    for ligne in lignes:
        code, instant = ligne.get("code_bss"), parse_datetime(ligne.get("date_mesure") or "")
        profondeur, longitude, latitude = ligne.get("profondeur_nappe"), ligne.get("longitude"), ligne.get("latitude")
        if not code or instant is None or profondeur is None or longitude is None or latitude is None:
            continue
        ouvrage = ouvrages.setdefault(code, {"longitude": longitude, "latitude": latitude, "mesures": {}})
        ouvrage["mesures"][instant] = (float(profondeur), ligne.get("niveau_eau_ngf"))
    return ouvrages


def fusionner(historique, mesures, maintenant):
    """[[instant ISO, profondeur]…] trié, un point toutes les six heures au plus, la dernière gardée."""
    points = {parse_datetime(i): p for i, p in historique or []}
    points.update({i: p for i, (p, _ngf) in mesures.items()})
    tries = sorted((i, p) for i, p in points.items() if i is not None and i >= maintenant - HISTORIQUE_GARDE)
    gardes = []
    for instant, profondeur in tries[:-1]:
        if not gardes or instant - gardes[-1][0] >= datetime.timedelta(hours=6):
            gardes.append((instant, profondeur))
    return [[i.isoformat(), p] for i, p in gardes + tries[-1:]]


def montee_cm(historique, duree):
    """De combien de centimètres la nappe a monté (négatif : baissé) sur `duree`, None sans point
    de comparaison."""
    points = [(parse_datetime(i), p) for i, p in historique or []]
    if len(points) < 2:
        return None
    dernier, derniere = points[-1]
    instant, avant = min(points[:-1], key=lambda point: abs(point[0] - (dernier - duree)))
    return round((avant - derniere) * 100, 1) if abs(instant - (dernier - duree)) <= TOLERANCE else None


def _decrire(codes):
    """Commune et profondeur des ouvrages encore inconnus."""
    connus = {}
    codes = sorted(codes)
    for debut in range(0, len(codes), OUVRAGES_PAR_DEMANDE):
        for ligne in _pages(URL + "stations", {
                "code_bss": ",".join(codes[debut:debut + OUVRAGES_PAR_DEMANDE]), "size": 1000,
                "fields": "code_bss,nom_commune,code_departement,libelle_pe,profondeur_investigation"}):
            connus[ligne.get("code_bss")] = {
                "commune": (ligne.get("nom_commune") or "").strip()[:120],
                "departement": (ligne.get("code_departement") or "").strip()[:3],
                "nom": (ligne.get("libelle_pe") or "").strip()[:200],
                "profondeur_ouvrage_m": ligne.get("profondeur_investigation"),
            }
    return connus


def relever(maintenant=None):
    from .models import OuvrageNappe

    maintenant = maintenant or timezone.now()
    depuis = (maintenant - FENETRE).date().isoformat()
    lus = analyser(ligne for zone in ZONES for ligne in _mesures(zone, depuis))
    if len(lus) < MINIMUM_PLAUSIBLE:
        raise ValueError(f"{len(lus)} ouvrages seulement, copie précédente conservée")
    connus = {o.code: o for o in OuvrageNappe.objects.filter(code__in=lus)}
    descriptions = _decrire(set(lus) - set(connus))
    a_creer, a_modifier = [], []
    for code, lu in lus.items():
        ouvrage = connus.get(code) or OuvrageNappe(code=code, **descriptions.get(code, {}))
        historique = fusionner(ouvrage.historique, lu["mesures"], maintenant)
        if not historique:
            continue
        ouvrage.location = Point(lu["longitude"], lu["latitude"], srid=4326)
        ouvrage.historique = historique
        dernier = parse_datetime(historique[-1][0])
        ouvrage.profondeur_m, ouvrage.mesure_le = historique[-1][1], dernier
        ouvrage.niveau_ngf_m = lu["mesures"].get(dernier, (None, ouvrage.niveau_ngf_m))[1]
        ouvrage.montee_24h_cm = montee_cm(historique, datetime.timedelta(days=1))
        ouvrage.montee_7j_cm = montee_cm(historique, datetime.timedelta(days=7))
        (a_modifier if code in connus else a_creer).append(ouvrage)
    OuvrageNappe.objects.bulk_create(a_creer, batch_size=500)
    OuvrageNappe.objects.bulk_update(a_modifier, ["location", "historique", "profondeur_m", "mesure_le", "niveau_ngf_m",
                                                  "montee_24h_cm", "montee_7j_cm"], batch_size=500)
    OuvrageNappe.objects.filter(mesure_le__lt=maintenant - OUBLI_APRES).delete()
    return len(a_creer) + len(a_modifier)
