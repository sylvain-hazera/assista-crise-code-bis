"""Régénère backend/core/data/lieux_nouvelle_caledonie.json (19/12/2026) : les lieux habités
nommés de Nouvelle-Calédonie (nœuds OpenStreetMap place=*), chacun rattaché à sa commune.

    curl -L -o nc.osm.pbf https://download.geofabrik.de/australia-oceania/new-caledonia-latest.osm.pbf
    pip install osmium
    python lieux-nouvelle-caledonie.py nc.osm.pbf ../../backend/core/data/lieux_nouvelle_caledonie.json

Le rattachement interroge geo.api.gouv.fr (commune contenant le point), un appel par lieu.
Données © les contributeurs d'OpenStreetMap, licence ODbL : l'attribution doit suivre.
"""
import json
import sys
import time
import urllib.request

import osmium

TYPES = {"city", "town", "village", "hamlet", "locality", "isolated_dwelling", "suburb", "neighbourhood",
         "quarter", "island"}


def extraire(pbf):
    lieux = []

    class Lecteur(osmium.SimpleHandler):
        def node(self, n):
            if n.tags.get("place") in TYPES and n.tags.get("name"):
                lieux.append({"nom": n.tags["name"], "type": n.tags["place"], "lat": round(n.location.lat, 5),
                              "lon": round(n.location.lon, 5), "osm": f"n{n.id}"})

    Lecteur().apply_file(pbf)
    return sorted(lieux, key=lambda l: l["nom"])


def rattacher(lieux):
    for lieu in lieux:
        url = f"https://geo.api.gouv.fr/communes?lat={lieu['lat']}&lon={lieu['lon']}&fields=code"
        for _essai in range(3):
            try:
                requete = urllib.request.Request(url, headers={"User-Agent": "assista-crise-lieux"})
                reponse = json.load(urllib.request.urlopen(requete, timeout=20))
                lieu["commune"] = reponse[0]["code"] if reponse else None
                break
            except Exception:
                time.sleep(2)
        time.sleep(0.08)
    return [l for l in lieux if (l.get("commune") or "").startswith("988")]


if __name__ == "__main__":
    lieux = rattacher(extraire(sys.argv[1]))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(lieux, f, ensure_ascii=False, separators=(",", ":"))
    print(len(lieux), "lieux")
