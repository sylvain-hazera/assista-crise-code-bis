#!/usr/bin/env python3
"""Fabrique les repères permanents des cartes (01/01/2027) : traits de côte et limites des
départements (limites.json), principales villes (villes.json), servis avec le site depuis
frontend/public/assets/reperes/. À relancer seulement si le découpage change.

  python3 scripts/reperes-carte.py departements-100m.geojson communes.json prefectures.json SORTIE

- departements-100m.geojson : contours administratifs d'Etalab (IGN Admin Express, Licence Ouverte),
  https://etalab-datasets.geo.data.gouv.fr/contours-administratifs/latest/geojson/
- communes.json : liste [code, nom, département, population, latitude, longitude] (table Commune)
- prefectures.json : codes INSEE des chefs-lieux (@etalab/decoupage-administratif)

Une limite partagée par deux départements n'est tracée qu'une fois ; le reste est le trait de
côte ou la frontière. Simplification : 200 m environ."""
import collections, json, math, sys
src, communes, prefectures, sortie = sys.argv[1:5]
TOL = 0.002  # degrés
d = json.load(open(src))
seg = collections.Counter()
for f in d["features"]:
    g = f["geometry"]; polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
    for poly in polys:
        for ring in poly:
            pts = [(round(x, 5), round(y, 5)) for x, y in ring]
            # îlots de moins de 500 m environ : invisibles aux échelles utiles
            if max(p[0] for p in pts)-min(p[0] for p in pts) < .006 and max(p[1] for p in pts)-min(p[1] for p in pts) < .006: continue
            for a, b in zip(pts, pts[1:]):
                if a != b: seg[(a, b) if a < b else (b, a)] += 1
voisins = {1: collections.defaultdict(list), 2: collections.defaultdict(list)}
tous = collections.defaultdict(int)
for (a, b), n in seg.items():
    k = 1 if n == 1 else 2
    voisins[k][a].append(b); voisins[k][b].append(a); tous[a] += 1; tous[b] += 1
def chaines(v):
    vus = set(); res = []
    def suivre(a, b):
        l = [a, b]; vus.add((min(a, b), max(a, b)))
        while tous[b] == 2 and len(v[b]) == 2:
            c = v[b][0] if v[b][0] != a else v[b][1]
            e = (min(b, c), max(b, c))
            if e in vus: break
            vus.add(e); l.append(c); a, b = b, c
        return l
    for depart in (True, False):
        for a in list(v):
            if depart and tous[a] == 2 and len(v[a]) == 2: continue
            for b in v[a]:
                if (min(a, b), max(a, b)) not in vus: res.append(suivre(a, b))
    return res
def dp(l):
    if l[0] == l[-1] and len(l) > 3:
        m = len(l)//2; return dp(l[:m+1])[:-1] + dp(l[m:])
    garde = {0, len(l)-1}; pile = [(0, len(l)-1)]
    k = math.cos(math.radians(l[0][1]))
    while pile:
        i, j = pile.pop(); ax, ay = l[i]; bx, by = l[j]; dx, dy = (bx-ax)*k, by-ay; n = math.hypot(dx, dy); pire, r = 0, 0
        for q in range(i+1, j):
            px, py = (l[q][0]-ax)*k, l[q][1]-ay
            e = abs(px*dy-py*dx)/n if n else math.hypot(px, py)
            if e > pire: pire, r = e, q
        if pire > TOL: garde.add(r); pile += [(i, r), (r, j)]
    return [l[i] for i in sorted(garde)]
feats = []
for k, nom in ((2, "departement"), (1, "cote")):
    lignes = [[[round(x, 4), round(y, 4)] for x, y in dp(l)] for l in chaines(voisins[k])]
    feats.append({"type": "Feature", "properties": {"genre": nom}, "geometry": {"type": "MultiLineString", "coordinates": lignes}})
    print(nom, len(lignes), sum(map(len, lignes)))
ecrire = lambda n, o: open(f"{sortie}/{n}", "w").write(json.dumps(o, ensure_ascii=False, separators=(",", ":")))
ecrire("limites.json", {"type": "FeatureCollection", "features": feats})
par = collections.defaultdict(list)
for c in json.load(open(communes)): par[c[2]].append(c)
PREF = json.load(open(prefectures))
vil = []
for dep, l in par.items():
    l.sort(key=lambda c: -c[3])
    for i, c in enumerate(l):
        pref = c[0] in PREF
        if not (i < 14 or c[3] >= 20000 or pref): continue
        rang = 1 if c[3] >= 200000 else 2 if (pref or i == 0) else 3 if (i < 4 or c[3] >= 50000) else 4
        vil.append({"type": "Feature", "properties": {"nom": c[1], "rang": rang, "pop": c[3]}, "geometry": {"type": "Point", "coordinates": [round(c[5], 3), round(c[4], 3)]}})
vil.sort(key=lambda f: (f["properties"]["rang"], -f["properties"]["pop"]))
for p, f in enumerate(vil): f["properties"] = {"nom": f["properties"]["nom"], "rang": f["properties"]["rang"], "ordre": p}
ecrire("villes.json", {"type": "FeatureCollection", "features": vil})
print("villes", len(vil), collections.Counter(f["properties"]["rang"] for f in vil), sorted(k for k in par if len(k) > 2))
