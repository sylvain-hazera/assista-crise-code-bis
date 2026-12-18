"""Ce qui déclenche une alerte d'orage, dit précisément, et la carte de l'orage gardée avec
l'alerte (demande de Sylvain du 18/12/2026).

« Un peu plus d'infos sur l'alerte : minimap, le type, ce qui déclenche réellement l'alerte et
pas "grêle ou rotation ou…" ».

**Les signes de violence** sont ceux que les sources ont réellement constatés ou prévus, chacun
avec sa valeur et sa source. Ce sont eux, et eux seuls, qui font passer une alerte d'orage en
« exceptionnel ». Le Doppler rend un examen de grêle pour toute cellule qu'il regarde : ce qui
compte est son verdict (`probable`), pas la présence de l'examen. Avant le 18/12/2026, l'examen
seul suffisait, et une cellule examinée sans grêle partait en « exceptionnel, grêle ou rotation »
(Lanton, 18/12/2026 à 8 h 12).

**La carte** est une copie de l'orage à l'heure de l'alerte : la cellule disparaît de la base
dès l'image radar suivante qui ne la voit plus, l'alerte doit pouvoir la montrer après.
"""
from . import orages

def _radar(nom):
    """« radar d'Ajaccio », « radar de Nîmes »."""
    nom = nom or "?"
    return f"radar d'{nom}" if nom[:1].lower() in "aeiouyhéèêâîôû" else f"radar de {nom}"


#: Au plus autant de communes du périmètre gardées sur la carte (les plus proches de l'orage).
COMMUNES_CARTE_MAX = 60


def signes_violents(cellule):
    """Les signes de violence réellement relevés sous la cellule : [texte], vide s'il n'y en a pas."""
    signes = []
    rotation = cellule.doppler_rotation or {}
    if rotation.get("vrot_ms"):
        signes.append(f"Rotation vue par le radar Doppler {_radar(rotation.get('radar')).removeprefix('radar ')} : "
                      f"{rotation['vrot_ms']:.0f} m/s sur {len(rotation.get('elevations') or [])} élévations "
                      "(signature d'un mésocyclone, pas la preuve d'une tornade)")
    polar = cellule.doppler_polarimetrie or {}
    if polar.get("debris"):
        signes.append(f"Signature de débris près de la rotation ({_radar(polar.get('radar'))}) : "
                      "une tornade touche probablement le sol")
    if polar.get("grele"):
        signes.append(f"Grêle détectée par la double polarisation du {_radar(polar.get('radar'))} "
                      f"({polar.get('portes_grele', 0)} points de mesure)")
    grele = cellule.doppler_grele or {}
    if grele.get("probable"):
        ecart = (grele["sommet_45_m"] - grele["isotherme0_m"]
                 if grele.get("sommet_45_m") is not None and grele.get("isotherme0_m") is not None else None)
        signes.append(f"Grêle probable selon le {_radar(grele.get('radar'))} : écho de 45 dBZ jusqu'à "
                      f"{grele.get('sommet_45_m')} m d'altitude"
                      + (f", {ecart} m au-dessus de l'isotherme 0 °C" if ecart is not None else "")
                      + (f" (écho maximal {grele['z_max_dbz']:.0f} dBZ)" if grele.get("z_max_dbz") is not None else ""))
    niveau = orages.niveau_grele(cellule.grele_diagnostic_kgm2)
    if cellule.grele_prevue or niveau:
        texte = "Grêle prévue par Météo-France (modèle AROME-PI)"
        if niveau:
            texte += f" : {niveau}, diagnostic de {cellule.grele_diagnostic_kgm2:.1f} kg/m²"
        signes.append(texte)
    return signes


def declencheurs(cellule, codes_perimetre=(), approche=False):
    """Tout ce qui a été relevé sous la cellule, du plus décisif au plus anecdotique : [texte]."""
    lignes = [f"Pluie de {cellule.max_mmh:.0f} mm/h au plus fort ({orages.palier(cellule.max_mmh)}), "
              f"{cellule.moyenne_mmh:.0f} mm/h en moyenne sur {cellule.surface_km2:.0f} km²"]
    lignes += signes_violents(cellule)
    rafale = cellule.rafale_mesuree or {}
    if rafale.get("kmh"):
        lignes.append(f"Rafale mesurée à {rafale.get('station', 'une station')} : {rafale['kmh']} km/h")
    if cellule.rafale_prevue_kmh:
        lignes.append(f"Rafales prévues par Météo-France : {cellule.rafale_prevue_kmh} km/h")
    divergence = cellule.doppler_divergence or {}
    if divergence.get("ms"):
        lignes.append(f"Forte divergence près du sol ({_radar(divergence.get('radar'))}, "
                      f"{divergence['ms']:.0f} m/s) : rafale descendante possible")
    if cellule.eclairs:
        lignes.append(f"{cellule.eclairs} éclair(s) vu(s) par satellite sous l'orage en 20 minutes")
    if cellule.ligne_de_grain:
        lignes.append(f"Ligne de grain d'environ {cellule.longueur_km} km")
    suivi = cellule.suivi or {}
    evolution = suivi.get("evolution")
    if evolution or cellule.tendance_mmh is not None:
        morceaux = []
        if evolution:
            morceaux.append(f"en {evolution}")
        if cellule.tendance_mmh is not None:
            morceaux.append(f"{cellule.tendance_mmh:+.0f} mm/h depuis l'image précédente")
        if suivi.get("suivie_depuis_min"):
            morceaux.append(f"suivie depuis {suivi['suivie_depuis_min']} min")
        lignes.append("Évolution : " + ", ".join(morceaux))
    if cellule.cap_deg is not None and cellule.vitesse_kmh:
        lignes.append(f"Se déplace vers {orages.vers(cellule.cap_deg)} ({cellule.cap_deg}°) à {cellule.vitesse_kmh} km/h")
    codes = set(codes_perimetre)
    from .alertes_naturelles import nom_commune

    sous = [nom_commune(c.get("nom"), c.get("code")) for c in cellule.communes_touchees or [] if c.get("code") in codes]
    if sous:
        lignes.append("Sous la pluie maintenant : " + ", ".join(sous[:12]) + (" …" if len(sous) > 12 else ""))
    atteintes = sorted((c for c in cellule.communes_estimees or [] if c.get("code") in codes),
                       key=lambda c: c.get("dans_min") or 0)
    if atteintes:
        lignes.append("Atteintes si l'orage garde sa trajectoire (notre estimation, pas une prévision) : "
                      + ", ".join(f"{nom_commune(c.get('nom'), c.get('code'))}, ~{c.get('dans_min')} min" for c in atteintes[:12])
                      + (" …" if len(atteintes) > 12 else ""))
    return lignes


def _nc(c):
    from .alertes_naturelles import nom_commune
    return nom_commune(c.get("nom"), c.get("code"))


def instantane(cellule, perimetre=None):
    """La carte de l'orage à l'heure de l'alerte, en GeoJSON (propriété `role` sur chaque objet)."""
    import json

    objets = [{"type": "Feature", "geometry": json.loads(cellule.contour.geojson),
               "properties": {"role": "contour", "mmh": round(cellule.max_mmh)}}]
    if cellule.couloir is not None:
        objets.insert(0, {"type": "Feature", "geometry": json.loads(cellule.couloir.geojson),
                          "properties": {"role": "couloir"}})
    trace = [p for p in cellule.trace or [] if len(p) >= 3]
    if len(trace) >= 2:
        objets.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[p[2], p[1]] for p in trace]},
                       "properties": {"role": "trace"}})
    objets.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [cellule.centre.x, cellule.centre.y]},
                   "properties": {"role": "centre", "cap_deg": cellule.cap_deg, "vitesse_kmh": cellule.vitesse_kmh}})
    codes = perimetre.codes if perimetre is not None else set()
    vues = set()
    for c in cellule.communes_touchees or []:
        if c.get("lat") is not None and c.get("lon") is not None:
            vues.add(c.get("code"))
            objets.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
                           "properties": {"role": "sous_la_pluie", "nom": _nc(c), "chez_nous": c.get("code") in codes}})
    for c in cellule.communes_estimees or []:
        if c.get("lat") is not None and c.get("lon") is not None and c.get("code") not in vues:
            vues.add(c.get("code"))
            objets.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
                           "properties": {"role": "atteinte", "nom": _nc(c), "dans_min": c.get("dans_min"),
                                          "chez_nous": c.get("code") in codes}})
    if perimetre is not None:
        from .alertes_naturelles import distance_km
        proches = sorted((c for c in perimetre.communes if c[0] not in vues),
                         key=lambda c: distance_km(cellule.centre.y, cellule.centre.x, c[2], c[3]))
        for code, nom, lat, lon, _dep in proches[:COMMUNES_CARTE_MAX]:
            objets.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                           "properties": {"role": "perimetre", "nom": nom}})
    return {"type": "FeatureCollection", "features": objets,
            "cellule": cellule.identifiant, "zone": cellule.zone,
            "heure_image": cellule.heure_image.isoformat() if cellule.heure_image else None}
