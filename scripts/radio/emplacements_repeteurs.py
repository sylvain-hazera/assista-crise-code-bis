"""Emplacements à privilégier pour de nouveaux répéteurs MeshCore (Gironde, 28/11/2026).

Objectif (Sylvain) : couvrir et relier le plus possible avec le moins de relais possible.

Données (toutes en Lambert 93, licence ouverte IGN) :
- relief : BD ALTI 25 m du département, ramenée à 50 m ;
- bâtiments : BD TOPO (hauteur, altitude du toit, nombre de logements) ;
- répéteurs existants et communes : exportés de la base par le script de lancement (CSV).

Candidats : châteaux d'eau ; immeubles collectifs ou non résidentiels de 15 m et plus (jamais
une maison) ; antennes, clochers, phares, cheminées et autres constructions élevées ; points
hauts du relief (mât de 10 m). Un candidat par type et par kilomètre carré (le plus haut).

Propagation : le modèle de core/relief_radio.py (réglage MeshCore France SF8 / 62,5 kHz,
seuil −130 dBm, 22 dBm, antennes 2,15 dBi, marge 6 dB, perte d'environnement 12 dB non
calibrée), espace libre + lame de couteau dominante (UIT-R P.526), terre 4/3. Indication de
relief, pas une prévision.

Choix glouton : à chaque tour, le candidat qui apporte le plus de logements nouvellement
couverts (carreaux de 500 m) + un bonus pour chaque groupe de répéteurs aujourd'hui séparés qu'il
relie ; un candidat qui ne voit aucun répéteur ne vaut que la moitié. Arrêt quand plus rien
n'apporte assez, ou à 25 relais.

Reprise : les couvertures calculées sont gardées par lots dans le dossier de travail.
"""
import csv
import glob
import json
import math
import os
import sqlite3
import sys
import time
import warnings

import numpy as np

DONNEES = sys.argv[1] if len(sys.argv) > 1 else "/data/donnees"
TRAVAIL = sys.argv[2] if len(sys.argv) > 2 else "/data/travail"
LIMITE = int(os.environ.get("LIMITE_CANDIDATS", "0"))      # essai : n'en calculer que N

# --- Radio (core/relief_radio.py, preset MESHCORE_FR) ---------------------------------------
FREQ_MHZ = 869.525
LAMBDA = 299792458 / (FREQ_MHZ * 1e6)
K_R = 4 / 3 * 6371000.0
SEUIL_DBM = -174 + 10 * math.log10(62500) + 6.0 - 10.0
BUDGET_DB = 22.0 + 2 * 2.15 - 2 * 0.75 - SEUIL_DBM - 6.0 - 12.0
HAUTEUR_MOBILE = 2.0
HAUTEUR_EXISTANT = 10.0             # hauteur supposée des répéteurs existants (inconnue)
RAYON_COUV = 30000.0
LIEN_MAX = 50000.0
PAS = 100.0
RAYONS = 360
CARREAU = 500.0                     # carreaux de demande (logements)
GRILLE = 50.0                       # relief de calcul
BONUS_LIAISON = 0.04                # relier deux groupes = 4 % des logements du département
SEUIL_ARRET = 0.004                 # moins de 0,4 % des logements et aucune liaison : on arrête
MAX_RELAIS = 25


def journal(*m):
    print(time.strftime("%H:%M:%S"), *m, flush=True)


def diffraction(v):
    v = np.asarray(v, dtype=np.float64)
    out = 6.9 + 20 * np.log10(np.sqrt((v - 0.1) ** 2 + 1) + v - 0.1)
    return np.where(v <= -0.78, 0.0, out)


def fspl(d):
    return 20 * np.log10(np.maximum(d, 1.0) / 1000) + 20 * math.log10(FREQ_MHZ) + 32.44


# --- Lambert 93 -> WGS84 (IGN, ALG0004) --------------------------------------------------------
_N, _C, _XS, _YS, _E, _L0 = 0.7256077650532670, 11754255.4261, 700000.0, 12655612.0499, 0.0818191910428158, math.radians(3)


def wgs84(x, y):
    dx, dy = x - _XS, y - _YS
    r = math.hypot(dx, dy)
    lon = _L0 + math.atan(dx / -dy) / _N
    li = -math.log(abs(r / _C)) / _N
    phi = 2 * math.atan(math.exp(li)) - math.pi / 2
    for _ in range(12):
        phi = 2 * math.atan(((1 + _E * math.sin(phi)) / (1 - _E * math.sin(phi))) ** (_E / 2) * math.exp(li)) - math.pi / 2
    return math.degrees(phi), math.degrees(lon)


# --- Relief ------------------------------------------------------------------------------------
def charger_relief():
    dalles = sorted(glob.glob(os.path.join(DONNEES, "**", "*_MNT_*.asc"), recursive=True))
    entetes = []
    for f in dalles:
        with open(f) as h:
            e = dict(h.readline().split()[:2] for _ in range(6))
        entetes.append({k.lower(): float(v) for k, v in e.items()})
    taille = entetes[0]["cellsize"]
    x0 = min(e["xllcorner"] for e in entetes)
    y0 = min(e["yllcorner"] for e in entetes)
    x1 = max(e["xllcorner"] + e["ncols"] * taille for e in entetes)
    y1 = max(e["yllcorner"] + e["nrows"] * taille for e in entetes)
    nx, ny = int(round((x1 - x0) / taille)), int(round((y1 - y0) / taille))
    fin = np.full((ny, nx), np.nan, dtype=np.float32)
    for f, e in zip(dalles, entetes):
        z = np.loadtxt(f, skiprows=6, dtype=np.float32)
        z[z <= e["nodata_value"] + 1] = np.nan
        c = int(round((e["xllcorner"] - x0) / taille))
        r = ny - int(round((e["yllcorner"] - y0) / taille)) - int(e["nrows"])
        fin[r:r + z.shape[0], c:c + z.shape[1]] = z
    f2 = int(GRILLE / taille)
    ny2, nx2 = ny // f2, nx // f2
    bloc = fin[:ny2 * f2, :nx2 * f2].reshape(ny2, f2, nx2, f2)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # blocs entièrement en mer
        z = np.nanmean(bloc, axis=(1, 3))
    terre = ~np.isnan(z)
    z = np.where(terre, z, 0.0).astype(np.float32)        # mer et hors département : niveau 0
    journal(f"relief : {len(dalles)} dalles, grille {nx2} x {ny2} à {GRILLE:.0f} m")
    return z, terre, x0, y1  # origine : coin haut gauche


class Relief:
    def __init__(self):
        self.z, self.terre, self.x0, self.ytop = charger_relief()
        self.ny, self.nx = self.z.shape

    def alt(self, x, y):
        c = ((np.asarray(x) - self.x0) / GRILLE).astype(np.int64)
        r = ((self.ytop - np.asarray(y)) / GRILLE).astype(np.int64)
        ok = (c >= 0) & (c < self.nx) & (r >= 0) & (r < self.ny)
        out = np.zeros(np.shape(c), dtype=np.float64)
        out[ok] = self.z[r[ok], c[ok]]
        return out


# --- BD TOPO -----------------------------------------------------------------------------------
def gpkg():
    f = glob.glob(os.path.join(DONNEES, "**", "*.gpkg"), recursive=True)
    return sqlite3.connect(f"file:{f[0]}?mode=ro", uri=True)


def demande(c, relief):
    """Logements par carreau de 500 m (bâtiments résidentiels ; 1 si non renseigné)."""
    req = """select (r.minx + r.maxx) / 2, (r.miny + r.maxy) / 2, coalesce(b.nombre_de_logements, 1)
             from batiment b join rtree_batiment_geometrie r on r.id = b.fid
             where b.usage_1 = 'Résidentiel' or b.usage_2 = 'Résidentiel'"""
    xs, ys, ls = [], [], []
    for x, y, l in c.execute(req):
        xs.append(x); ys.append(y); ls.append(max(1, l or 1))
    xs, ys, ls = np.array(xs), np.array(ys), np.array(ls, dtype=np.float64)
    gx = ((xs - relief.x0) // CARREAU).astype(np.int64)
    gy = ((relief.ytop - ys) // CARREAU).astype(np.int64)
    ncx = int(relief.nx * GRILLE // CARREAU) + 1
    cle = gy * ncx + gx
    uniques, inverse = np.unique(cle, return_inverse=True)
    poids = np.bincount(inverse, weights=ls)
    journal(f"demande : {int(ls.sum())} logements dans {len(uniques)} carreaux de {CARREAU:.0f} m")
    return ncx, uniques, poids


def candidats(c, relief):
    out = []

    def ajouter(type_, x, y, alt_antenne, detail):
        if alt_antenne is None or not math.isfinite(alt_antenne):
            return
        out.append((type_, float(x), float(y), float(alt_antenne), detail))

    # Châteaux d'eau.
    for x, y, toit, h in c.execute("""select (r.minx+r.maxx)/2, (r.miny+r.maxy)/2, v.altitude_maximale_toit, v.hauteur
            from reservoir v join rtree_reservoir_geometrie r on r.id = v.fid where v.nature = 'Château d''eau'"""):
        sol = relief.alt(x, y)
        ajouter("Château d'eau", x, y, (toit if toit else sol + (h or 25)) + 2, f"château d'eau{f', {h:.0f} m' if h else ''}")
    # Constructions élevées (points).
    defauts = {"Antenne": 30, "Clocher": 25, "Phare": 30, "Cheminée": 40, "Autre construction élevée": 30}
    for x, y, nature, detail, topo, h in c.execute("""select r.minx, r.miny, p.nature, p.nature_detaillee, p.toponyme, p.hauteur
            from construction_ponctuelle p join rtree_construction_ponctuelle_geometrie r on r.id = p.fid
            where p.nature in ('Antenne','Clocher','Phare','Cheminée','Autre construction élevée')"""):
        haut = h or defauts[nature]
        texte = ", ".join(t for t in (nature.lower(), detail, topo, f"{h:.0f} m" if h else None) if t)
        ajouter(nature if nature in ("Antenne", "Clocher") else "Construction élevée", x, y, relief.alt(x, y) + 0.8 * haut, texte)
    # Immeubles de 15 m et plus : collectifs (10 logements et plus) ou non résidentiels.
    for x, y, toit, h, usage, lg in c.execute("""select (r.minx+r.maxx)/2, (r.miny+r.maxy)/2, b.altitude_maximale_toit, b.hauteur,
            b.usage_1, b.nombre_de_logements from batiment b join rtree_batiment_geometrie r on r.id = b.fid
            where b.hauteur >= 15 and b.usage_1 <> 'Annexe' and (b.usage_1 <> 'Résidentiel' or coalesce(b.nombre_de_logements,0) >= 10)"""):
        sol = relief.alt(x, y)
        # « Indifférencié » : souvent une tour ou un silo plutôt qu'un immeuble.
        genre = "Bâtiment haut" if usage == "Indifférencié" else "Immeuble"
        texte = (f"bâtiment d'usage non précisé, {h:.0f} m" if usage == "Indifférencié" else f"immeuble {usage.lower()}, {h:.0f} m") + \
            (f", {lg} logements" if lg else "")
        ajouter(genre, x, y, (toit if toit else sol + h) + 3, texte)
    # Points hauts du relief : maximum de chaque carré de 1 km, s'il domine ses 8 voisins.
    b = int(1000 / GRILLE)
    ny, nx = relief.ny // b, relief.nx // b
    blocs = relief.z[:ny * b, :nx * b].reshape(ny, b, nx, b).transpose(0, 2, 1, 3).reshape(ny, nx, b * b)
    terre = relief.terre[:ny * b, :nx * b].reshape(ny, b, nx, b).transpose(0, 2, 1, 3).reshape(ny, nx, b * b)
    hauts = np.where(terre, blocs, -1e9).max(axis=2)
    arg = np.where(terre, blocs, -1e9).argmax(axis=2)
    pad = np.pad(hauts, 1, constant_values=-1e9)
    voisins = np.max([pad[1 + dy:ny + 1 + dy, 1 + dx:nx + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx], axis=0)
    for i, j in zip(*np.nonzero((hauts > voisins) & (hauts > 20))):
        r, cc = i * b + arg[i, j] // b, j * b + arg[i, j] % b
        x, y = relief.x0 + (cc + 0.5) * GRILLE, relief.ytop - (r + 0.5) * GRILLE
        ajouter("Point haut", x, y, hauts[i, j] + 10, f"point haut du relief ({hauts[i, j]:.0f} m), mât de 10 m")
    # Un par type et par kilomètre carré : le plus haut.
    garde = {}
    for k in out:
        cle = (k[0], int(k[1] // 1000), int(k[2] // 1000))
        if cle not in garde or k[3] > garde[cle][3]:
            garde[cle] = k
    res = sorted(garde.values(), key=lambda k: -k[3])
    par_type = {}
    for k in res:
        par_type[k[0]] = par_type.get(k[0], 0) + 1
    journal(f"candidats : {len(res)} ({', '.join(f'{v} {t.lower()}' for t, v in sorted(par_type.items()))})")
    return res


# --- Propagation -------------------------------------------------------------------------------
N = int(RAYON_COUV / PAS)
_d = np.arange(1, N + 1) * PAS
_K, _J = np.meshgrid(np.arange(N), np.arange(N), indexing="ij")
_MASQUE = _J < _K
_D1 = _d[_J]
_DT = _d[_K]
_D2 = np.where(_MASQUE, _DT - _D1, 1.0)
_RATIO = _D1 / _DT
_BOMBE = _D1 * _D2 / (2 * K_R)
_FAC = np.where(_MASQUE, np.sqrt(2 * _DT / (LAMBDA * _D1 * _D2)), 0.0)
_FSPL = fspl(_d)
_ANGLES = np.radians(np.arange(RAYONS) * 360.0 / RAYONS)


def couverture(relief, ncx, x, y, alt_antenne):
    """Carreaux (clé) couverts depuis un site pour un mobile à 2 m."""
    cles = []
    for debut in range(0, RAYONS, 24):
        a = _ANGLES[debut:debut + 24]
        xs = x + np.outer(np.cos(a), _d)
        ys = y + np.outer(np.sin(a), _d)
        z = relief.alt(xs, ys)
        zr = z + HAUTEUR_MOBILE
        los = alt_antenne + (zr[:, :, None] - alt_antenne) * _RATIO[None]
        h = z[:, None, :] + _BOMBE[None] - los
        v = np.where(_MASQUE[None], h * _FAC[None], -9.0).max(axis=2)
        v[:, 0] = np.minimum(v[:, 0], -9.0)
        ok = BUDGET_DB - _FSPL[None] - diffraction(v) >= 0
        gx = ((xs[ok] - relief.x0) // CARREAU).astype(np.int64)
        gy = ((relief.ytop - ys[ok]) // CARREAU).astype(np.int64)
        cles.append(gy * ncx + gx)
    return np.unique(np.concatenate(cles)) if cles else np.empty(0, np.int64)


def liaisons(relief, a, b):
    """Liaison répéteur-répéteur possible ? a : (x, y, alt) ; b : tableau (m, 3)."""
    b = np.asarray(b, dtype=np.float64)
    if len(b) == 0:
        return np.zeros(0, bool)
    dist = np.hypot(b[:, 0] - a[0], b[:, 1] - a[1])
    res = np.zeros(len(b), bool)
    proches = np.nonzero((dist <= LIEN_MAX) & (dist > 1))[0]
    for i0 in range(0, len(proches), 256):
        idx = proches[i0:i0 + 256]
        n = 200
        t = (np.arange(1, n) / n)[None]
        dt = dist[idx][:, None]
        xs = a[0] + (b[idx, 0:1] - a[0]) * t
        ys = a[1] + (b[idx, 1:2] - a[1]) * t
        z = relief.alt(xs, ys)
        d1 = dt * t
        d2 = dt - d1
        los = a[2] + (b[idx, 2:3] - a[2]) * t
        h = z + d1 * d2 / (2 * K_R) - los
        v = (h * np.sqrt(2 * dt / (LAMBDA * d1 * d2))).max(axis=1)
        res[idx] = BUDGET_DB - fspl(dist[idx]) - diffraction(v) >= 0
    return res


# --- Lecture des CSV exportés de la base ---------------------------------------------------------
def lire_csv(nom):
    f = os.path.join(TRAVAIL, nom)
    if not os.path.exists(f):
        return []
    with open(f, newline="") as h:
        return list(csv.reader(h))


def existants(relief):
    vus = []
    for source, nom, x, y in lire_csv("repeteurs.csv"):
        x, y = float(x), float(y)
        if any(math.hypot(x - a[1], y - a[2]) < 100 for a in vus):
            continue
        vus.append((nom, x, y, relief.alt(x, y) + HAUTEUR_EXISTANT, source))
    journal(f"répéteurs existants : {len(vus)}")
    return vus


def commune_proche(communes, x, y):
    if not communes:
        return ""
    return min(communes, key=lambda c: (c[1] - x) ** 2 + (c[2] - y) ** 2)[0]


# --- Programme -----------------------------------------------------------------------------------
def couvertures_en_lots(relief, ncx, sites, prefixe):
    """Couvertures de `sites` [(x, y, alt)], gardées par lots de 100 pour reprendre."""
    res = [None] * len(sites)
    for lot in range(0, len(sites), 100):
        f = os.path.join(TRAVAIL, f"{prefixe}_{lot:05d}.npz")
        if os.path.exists(f):
            with np.load(f) as d:
                for k in d.files:
                    res[lot + int(k)] = d[k]
            continue
        debut = time.time()
        tranche = {}
        for i in range(lot, min(lot + 100, len(sites))):
            x, y, alt = sites[i]
            res[i] = tranche[str(i - lot)] = couverture(relief, ncx, x, y, alt)
        np.savez_compressed(f + ".part.npz", **tranche)
        os.replace(f + ".part.npz", f)
        journal(f"{prefixe} : {min(lot + 100, len(sites))}/{len(sites)} ({time.time() - debut:.0f} s le lot)")
    return res


def main():
    os.makedirs(TRAVAIL, exist_ok=True)
    relief = Relief()
    c = gpkg()
    ncx, carreaux, poids = demande(c, relief)
    total = poids.sum()
    cands = candidats(c, relief)
    if LIMITE:
        cands = cands[:LIMITE]
    communes = [(n, float(x), float(y)) for n, x, y in lire_csv("communes.csv")]
    exist = existants(relief)

    def valeur(cles):
        i = np.searchsorted(carreaux, cles)
        i = np.clip(i, 0, len(carreaux) - 1)
        return poids[i][carreaux[i] == cles].sum()

    journal("couverture des répéteurs existants")
    cov_e = couvertures_en_lots(relief, ncx, [(e[1], e[2], e[3]) for e in exist], "existants")
    couvert = np.unique(np.concatenate(cov_e)) if cov_e else np.empty(0, np.int64)
    depart = valeur(couvert)
    journal(f"aujourd'hui : {depart / total:.1%} des logements couverts")

    journal(f"couverture des {len(cands)} candidats")
    cov_c = couvertures_en_lots(relief, ncx, [(k[1], k[2], k[3]) for k in cands], "candidats")

    # Réseau existant : groupes de répéteurs qui se voient.
    parent = list(range(len(exist)))

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pos_e = np.array([(e[1], e[2], e[3]) for e in exist]) if exist else np.zeros((0, 3))
    for i in range(len(exist)):
        for j in np.nonzero(liaisons(relief, pos_e[i], pos_e[i + 1:]))[0]:
            parent[racine(i)] = racine(i + 1 + j)
    groupes_depart = len({racine(i) for i in range(len(exist))})
    journal(f"réseau existant : {groupes_depart} groupe(s) de répéteurs qui ne se voient pas entre eux")

    journal("liaisons candidats -> répéteurs existants")
    pos_c = np.array([(k[1], k[2], k[3]) for k in cands])
    voit = [set(np.nonzero(liaisons(relief, pos_c[i], pos_e))[0].tolist()) for i in range(len(cands))]
    noeuds = list(range(len(exist)))           # indices du réseau : existants puis choisis

    choisis = []
    reste = set(range(len(cands)))
    while len(choisis) < MAX_RELAIS and reste:
        meilleur, detail = None, None
        for i in reste:
            gain = valeur(np.setdiff1d(cov_c[i], couvert, assume_unique=True))
            groupes = {racine(n) for n in voit[i]}
            score = gain / total + BONUS_LIAISON * max(0, len(groupes) - 1)
            if noeuds and not groupes:
                score *= 0.5
            if meilleur is None or score > detail[0]:
                meilleur, detail = i, (score, gain, len(groupes), len(voit[i]))
        score, gain, nb_groupes, nb_vus = detail
        if score < SEUIL_ARRET and nb_groupes <= 1:
            break
        i = meilleur
        reste.discard(i)
        # Variantes : autres candidats à moins de 5 km qui feraient presque aussi bien.
        variantes = []
        for j in reste:
            if math.hypot(pos_c[j][0] - pos_c[i][0], pos_c[j][1] - pos_c[i][1]) < 5000:
                g = valeur(np.setdiff1d(cov_c[j], couvert, assume_unique=True))
                if g >= 0.7 * gain:
                    variantes.append((g, j))
        variantes = [j for _, j in sorted(variantes, reverse=True)[:3]]
        couvert = np.union1d(couvert, cov_c[i])
        # Le nouveau relais rejoint le réseau.
        idx = len(parent)
        parent.append(idx)
        for n in voit[i]:
            parent[racine(n)] = racine(idx)
        noeuds.append(idx)
        lien = liaisons(relief, pos_c[i], pos_c)
        for j in np.nonzero(lien)[0]:
            voit[j].add(idx)
        choisis.append({"i": i, "gain": gain, "groupes": nb_groupes, "vus": nb_vus, "cumul": valeur(couvert) / total,
                        "reseau": len({racine(n) for n in noeuds}), "variantes": variantes})
        k = cands[i]
        journal(f"#{len(choisis)} {k[0]} {commune_proche(communes, k[1], k[2])} : +{gain:.0f} logements, "
                f"relie {nb_groupes} groupe(s), cumul {choisis[-1]['cumul']:.1%}")

    ecrire_resultats(cands, choisis, communes, depart / total, groupes_depart, total, len(exist))


def ecrire_resultats(cands, choisis, communes, depart, groupes_depart, total, nb_exist):
    sortie = os.path.join(TRAVAIL, "resultat")
    os.makedirs(sortie, exist_ok=True)

    def fiche(i):
        t, x, y, alt, detail = cands[i]
        lat, lon = wgs84(x, y)
        return {"type": t, "detail": detail, "commune": commune_proche(communes, x, y), "lat": round(lat, 6),
                "lon": round(lon, 6), "altitude_antenne_m": round(alt), "carte": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.6f}/{lon:.6f}"}

    lignes = []
    for rang, ch in enumerate(choisis, 1):
        f = fiche(ch["i"])
        f.update({"rang": rang, "logements_gagnes": int(ch["gain"]), "couverture_cumulee": f"{ch['cumul']:.1%}",
                  "groupes_relies": ch["groupes"], "repeteurs_en_vue": ch["vus"], "groupes_restants": ch["reseau"],
                  "variantes": " | ".join(f"{v['type']} {v['commune']} ({v['lat']}, {v['lon']})" for v in map(fiche, ch["variantes"]))})
        lignes.append(f)
    champs = ["rang", "type", "detail", "commune", "lat", "lon", "altitude_antenne_m", "logements_gagnes",
              "couverture_cumulee", "groupes_relies", "repeteurs_en_vue", "groupes_restants", "variantes", "carte"]
    with open(os.path.join(sortie, "emplacements.csv"), "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=champs, delimiter=";")
        w.writeheader()
        w.writerows(lignes)
    with open(os.path.join(sortie, "emplacements.gpx"), "w", encoding="utf-8") as h:
        h.write('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Assista-Crise" xmlns="http://www.topografix.com/GPX/1/1">\n')
        for f in lignes:
            nom = f"{f['rang']}. {f['type']} {f['commune']}".replace("&", "et").replace("<", "")
            desc = f"{f['detail']} ; +{f['logements_gagnes']} logements ; cumul {f['couverture_cumulee']}".replace("&", "et").replace("<", "")
            h.write(f'  <wpt lat="{f["lat"]}" lon="{f["lon"]}"><name>{nom}</name><desc>{desc}</desc></wpt>\n')
        h.write("</gpx>\n")
    with open(os.path.join(sortie, "emplacements.geojson"), "w", encoding="utf-8") as h:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [f["lon"], f["lat"]]}, "properties": f} for f in lignes]},
            h, ensure_ascii=False)
    fin = choisis[-1]["cumul"] if choisis else depart
    texte = [
        "Emplacements à privilégier pour de nouveaux répéteurs MeshCore — Gironde",
        "",
        f"Aujourd'hui : {nb_exist} répéteurs connus, {depart:.1%} des logements couverts ({int(total)} logements), "
        f"{groupes_depart} groupe(s) de répéteurs qui ne se voient pas entre eux.",
        f"Avec les {len(choisis)} emplacements proposés : {fin:.1%} des logements couverts, "
        f"{choisis[-1]['reseau'] if choisis else groupes_depart} groupe(s) restant(s).",
        "",
    ]
    for f in lignes:
        texte.append(f"{f['rang']:>2}. {f['type']} — {f['commune']} — {f['detail']}")
        texte.append(f"    +{f['logements_gagnes']} logements, cumul {f['couverture_cumulee']}, "
                     f"voit {f['repeteurs_en_vue']} répéteur(s), relie {f['groupes_relies']} groupe(s)")
        texte.append(f"    {f['carte']}")
        if f["variantes"]:
            texte.append(f"    Variantes proches : {f['variantes']}")
    texte += ["", "Méthode : relief IGN BD ALTI 25 m, bâtiments BD TOPO (09/2026), modèle radio de la plateforme "
              "(MeshCore France, −130 dBm, perte d'environnement 12 dB non calibrée), répéteurs existants supposés à 10 m. "
              "Indication de relief, pas une prévision : à confirmer sur place. Les immeubles sont des bâtiments "
              "collectifs ou publics, jamais des maisons ; tout hébergement se négocie avec le propriétaire.",
              "Pièces jointes : tableau (CSV), points (GPX pour OsmAnd ou une carte, GeoJSON pour uMap ou geojson.io)."]
    with open(os.path.join(sortie, "resume.txt"), "w", encoding="utf-8") as h:
        h.write("\n".join(texte) + "\n")
    journal("résultat écrit dans " + sortie)


if __name__ == "__main__":
    main()
