"""La petite carte jointe au courriel d'une alerte automatique (18/12/2026).

Une image PNG dessinée par le serveur à partir de la carte gardée avec l'alerte
(`AlerteNaturelle.carte`, voir core/alerte_orage.instantane) : le couloir que l'orage balaierait
en une heure, sa trace, son contour, les communes sous la pluie et celles qu'il atteindrait, le
nord en haut et une échelle. Fond : le Plan IGN de l'emprise (core/cartes_pcs.fond_ign), une seule
image demandée par alerte ; si l'IGN ne répond pas, la carte part sur fond uni.

Projection : longitude et latitude à plat, la longitude resserrée par le cosinus de la latitude —
juste à l'échelle d'une commune ou d'un département, et c'est celle du Plan IGN en EPSG:4326.
"""
import io
import math

LARGEUR, HAUTEUR = 720, 480
MARGE_PX = 36

ORANGE = (234, 88, 12)
ROUGE = (185, 28, 28)
BLEU = (29, 78, 216)
GRIS = (100, 116, 139)
SOMBRE = (30, 41, 59)
BLANC = (255, 255, 255)


def _police(taille, gras=False):
    from PIL import ImageFont

    nom = "DejaVuSans-Bold.ttf" if gras else "DejaVuSans.ttf"
    for chemin in (f"/usr/share/fonts/truetype/dejavu/{nom}", nom):
        try:
            return ImageFont.truetype(chemin, taille)
        except OSError:
            continue
    return ImageFont.load_default()


def _coordonnees(geometrie):
    t, c = geometrie["type"], geometrie["coordinates"]
    if t == "Point":
        return [c]
    if t == "LineString":
        return list(c)
    if t == "Polygon":
        return [p for anneau in c for p in anneau]
    if t == "MultiPolygon":
        return [p for poly in c for anneau in poly for p in anneau]
    return []


def _emprise(objets):
    """L'emprise des objets utiles (pas des communes du périmètre, trop nombreuses), avec marge."""
    points = [p for f in objets if f["properties"].get("role") != "perimetre" for p in _coordonnees(f["geometry"])]
    if not points:
        return None
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    ouest, est, sud, nord = min(lons), max(lons), min(lats), max(lats)
    lat0 = (sud + nord) / 2
    k = max(0.2, math.cos(math.radians(lat0)))
    # Au moins 12 km de côté, et le rapport largeur/hauteur de l'image.
    largeur_km = max((est - ouest) * 111.32 * k, 12.0) * 1.25
    hauteur_km = max((nord - sud) * 111.32, 12.0) * 1.25
    rapport = (LARGEUR - 2 * MARGE_PX) / (HAUTEUR - 2 * MARGE_PX)
    if largeur_km / hauteur_km < rapport:
        largeur_km = hauteur_km * rapport
    else:
        hauteur_km = largeur_km / rapport
    clon, clat = (ouest + est) / 2, lat0
    dlon = largeur_km / 2 / (111.32 * k) * LARGEUR / (LARGEUR - 2 * MARGE_PX)
    dlat = hauteur_km / 2 / 111.32 * HAUTEUR / (HAUTEUR - 2 * MARGE_PX)
    return clon - dlon, clat - dlat, clon + dlon, clat + dlat


def dessiner(carte, titre="", fond=True):
    """Les octets PNG de la carte, ou None s'il n'y a rien à dessiner."""
    from PIL import Image, ImageDraw

    objets = (carte or {}).get("features") or []
    emprise = _emprise(objets)
    if emprise is None:
        return None
    ouest, sud, est, nord = emprise

    image = None
    if fond:
        from .cartes_pcs import fond_ign
        octets = fond_ign(ouest, sud, est, nord, LARGEUR, HAUTEUR, delai=8)
        if octets:
            try:
                image = Image.open(io.BytesIO(octets)).convert("RGB").resize((LARGEUR, HAUTEUR))
                # Fond éclairci : nos couches doivent passer devant le plan.
                image = Image.blend(image, Image.new("RGB", image.size, BLANC), 0.35)
            except Exception:
                image = None
    ign = image is not None
    if image is None:
        image = Image.new("RGB", (LARGEUR, HAUTEUR), (241, 245, 249))
    calque = Image.new("RGBA", image.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(calque)

    def px(lon, lat):
        return ((lon - ouest) / (est - ouest) * LARGEUR, (nord - lat) / (nord - sud) * HAUTEUR)

    def anneaux(g):
        if g["type"] == "Polygon":
            return g["coordinates"]
        if g["type"] == "MultiPolygon":
            return [a for p in g["coordinates"] for a in p]
        return []

    par_role = {}
    for f in objets:
        par_role.setdefault(f["properties"].get("role"), []).append(f)

    for f in par_role.get("couloir", []):
        for anneau in anneaux(f["geometry"]):
            pts = [px(*p[:2]) for p in anneau]
            d.polygon(pts, fill=ORANGE + (45,))
            for a, b in zip(pts, pts[1:]):         # tirets
                longueur = math.dist(a, b)
                for i in range(0, int(longueur), 12):
                    t0, t1 = i / longueur, min(1, (i + 7) / longueur)
                    d.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                            (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill=ORANGE + (230,), width=2)
    for f in par_role.get("contour", []):
        for anneau in anneaux(f["geometry"]):
            pts = [px(*p[:2]) for p in anneau]
            d.polygon(pts, fill=ROUGE + (110,), outline=ROUGE + (255,))
            d.line(pts + pts[:1], fill=ROUGE + (255,), width=3)
    for f in par_role.get("trace", []):
        pts = [px(*p[:2]) for p in f["geometry"]["coordinates"]]
        d.line(pts, fill=SOMBRE + (220,), width=3)
        for p in pts[:-1]:
            d.ellipse([p[0] - 3, p[1] - 3, p[0] + 3, p[1] + 3], fill=SOMBRE + (220,))
    for f in par_role.get("centre", []):
        x, y = px(*f["geometry"]["coordinates"][:2])
        cap = f["properties"].get("cap_deg")
        if cap is not None:
            a = math.radians(cap)
            fin = (x + 60 * math.sin(a), y - 60 * math.cos(a))
            d.line([(x, y), fin], fill=SOMBRE + (255,), width=4)
            for decalage in (150, -150):
                b = a + math.radians(decalage)
                d.line([fin, (fin[0] + 14 * math.sin(b), fin[1] - 14 * math.cos(b))], fill=SOMBRE + (255,), width=4)

    petite, moyenne, grasse = _police(12), _police(13), _police(15, gras=True)

    def etiquette(x, y, texte, couleur, police=petite):
        d.text((x + 7, y - 8), texte, font=police, fill=couleur + (255,), stroke_width=3, stroke_fill=BLANC + (230,))

    for f in par_role.get("perimetre", []):
        x, y = px(*f["geometry"]["coordinates"][:2])
        d.ellipse([x - 2.5, y - 2.5, x + 2.5, y + 2.5], fill=GRIS + (200,))
    places = []

    def libre(x, y, texte, police):
        """Une étiquette ne se pose que si sa boîte ne chevauche ni une autre, ni un repère."""
        g, h, dr, b = d.textbbox((x + 7, y - 8), texte, font=police)
        boite = (g - 2, h - 2, dr + 2, b + 2)
        if any(boite[0] < a[2] and a[0] < boite[2] and boite[1] < a[3] and a[1] < boite[3] for a in places):
            return False
        places.append(boite)
        return True

    # Les repères d'abord, tous ; les étiquettes ensuite, là où elles ne cachent rien.
    a_etiqueter = []
    atteintes = sorted(par_role.get("atteinte", []), key=lambda f: (not f["properties"].get("chez_nous"),
                                                                     f["properties"].get("dans_min") or 0))
    for f in par_role.get("sous_la_pluie", []) + atteintes:
        x, y = px(*f["geometry"]["coordinates"][:2])
        p = f["properties"]
        nous, pluie = p.get("chez_nous"), p.get("role") == "sous_la_pluie"
        r = (6 if pluie else 5) if nous else (4 if pluie else 3)
        couleur = ROUGE if pluie else (ORANGE if nous else GRIS)
        d.ellipse([x - r, y - r, x + r, y + r], fill=couleur + (255,), outline=BLANC + (255,), width=2 if pluie else 1)
        places.append((x - r, y - r, x + r, y + r))
        if nous:
            texte = (p.get("nom") or "") if pluie else f"{p.get('nom') or ''} ~{p.get('dans_min')} min"
            a_etiqueter.append((x, y, texte, ROUGE if pluie else ORANGE, moyenne if pluie else petite))
    for x, y, texte, couleur, police in a_etiqueter:
        propre = next(q for q in places if q[0] <= x <= q[2] and q[1] <= y <= q[3])
        places.remove(propre)
        if libre(x, y, texte, police):
            etiquette(x, y, texte, couleur, police)
        places.append(propre)

    image = Image.alpha_composite(image.convert("RGBA"), calque)
    d = ImageDraw.Draw(image)
    # Titre, nord, échelle, légende.
    if titre:
        d.rectangle([0, 0, LARGEUR, 26], fill=BLANC + (225,))
        d.text((10, 5), titre[:90], font=grasse, fill=SOMBRE)
    d.text((LARGEUR - 24, 32), "N", font=grasse, fill=SOMBRE)
    d.line([(LARGEUR - 19, 70), (LARGEUR - 19, 52)], fill=SOMBRE, width=2)
    d.polygon([(LARGEUR - 19, 48), (LARGEUR - 24, 58), (LARGEUR - 14, 58)], fill=SOMBRE)
    km_par_px = (est - ouest) * 111.32 * math.cos(math.radians((sud + nord) / 2)) / LARGEUR
    pas = next((p for p in (1, 2, 5, 10, 20, 50, 100, 200) if p / km_par_px >= 60), 200)
    longueur = pas / km_par_px
    y = HAUTEUR - 16
    largeur_legende = sum(24 + d.textlength(t, font=petite) for t in ("orage", "couloir en 1 h", "trace"))
    d.rectangle([8, HAUTEUR - 50, 16 + max(longueur + 50, largeur_legende), HAUTEUR - 4], fill=BLANC + (215,))
    d.line([(16, y), (16 + longueur, y)], fill=SOMBRE, width=3)
    d.text((16 + longueur + 6, y - 8), f"{pas} km", font=petite, fill=SOMBRE)
    legende = [(ROUGE, "orage"), (ORANGE, "couloir en 1 h"), (SOMBRE, "trace")]
    xl = 16
    for couleur, texte in legende:
        d.rectangle([xl, HAUTEUR - 44, xl + 10, HAUTEUR - 34], fill=couleur)
        d.text((xl + 14, HAUTEUR - 46), texte, font=petite, fill=SOMBRE)
        xl += 24 + d.textlength(texte, font=petite)
    if ign:
        d.text((LARGEUR - 175, HAUTEUR - 16), "Fond : Plan IGN", font=petite, fill=GRIS)
    sortie = io.BytesIO()
    image.convert("RGB").save(sortie, format="PNG", optimize=True)
    return sortie.getvalue()
