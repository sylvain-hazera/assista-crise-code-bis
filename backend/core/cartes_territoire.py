"""Les cartes hors ligne d'un territoire hors métropole (19/12/2026, Nouvelle-Calédonie).

Le Plan IGN ne couvre pas la Nouvelle-Calédonie, et le serveur public d'OpenStreetMap interdit
le téléchargement en masse. Le fond vectoriel Protomaps (OpenStreetMap) du territoire entier
tient en un fichier PMTiles de 24 Mo jusqu'au zoom 15 : le téléphone le télécharge d'un bloc,
avec les polices et les icônes (assets.zip), et dessine la carte sans réseau.

Fichiers construits sur .114 par scripts/114/construire-cartes-territoire.sh, rangés à côté
des cartes d'itinéraire (même dossier, même circuit) :
    <ITINERAIRE_DIR>/cartes/<territoire>/courante.json   {"version", "fichiers": {nom: {octets, sha256}}}
    <ITINERAIRE_DIR>/cartes/<territoire>/<version>/tuiles.pmtiles, assets.zip
Servis après contrôle de l'API par le proxy (X-Accel-Redirect vers /itineraire-interne/).
"""
import json
import re

from .itineraire import DOSSIER

FICHIERS = ("tuiles.pmtiles", "assets.zip")
MOTIF_VERSION = re.compile(r"^[0-9]{8}(?:-[0-9]{1,4})?$")
MOTIF_TERRITOIRE = re.compile(r"^9[78][0-9]$")
ATTRIBUTION = "© les contributeurs d'OpenStreetMap, Protomaps"


def manifeste(territoire):
    """L'inventaire des cartes du territoire, ou None s'il n'y en a pas encore."""
    if not MOTIF_TERRITOIRE.match(str(territoire or "")):
        return None
    try:
        with open(DOSSIER / "cartes" / territoire / "courante.json", encoding="utf-8") as f:
            donnees = json.load(f)
    except (OSError, ValueError):
        return None
    version = str(donnees.get("version") or "")
    if not MOTIF_VERSION.match(version):
        return None
    fichiers = {nom: infos for nom, infos in (donnees.get("fichiers") or {}).items() if nom in FICHIERS}
    if set(fichiers) != set(FICHIERS):
        return None
    return {"territoire": territoire, "version": version, "fichiers": fichiers, "attribution": ATTRIBUTION}


def fichier_servi(territoire, version, nom):
    """Le chemin interne du proxy pour ce fichier, s'il appartient à la version courante."""
    m = manifeste(territoire)
    if m is None or m["version"] != version or nom not in FICHIERS:
        return None
    return f"/itineraire-interne/cartes/{territoire}/{version}/{nom}"
