import maplibregl from 'maplibre-gl';

/**
 * La carte gardée avec une alerte automatique (18/12/2026, backend/core/alerte_orage.py) : le
 * couloir que l'orage balaierait en une heure, son contour, sa trace, sa direction, les communes
 * sous la pluie et celles qu'il atteindrait. Dessinée à l'identique dans la fiche de l'alerte et
 * sur la grande carte.
 *
 * Chaque objet porte `role` ; `chez_nous` distingue les communes du périmètre de la collectivité.
 */

const ROUGE = '#b91c1c';
const ORANGE = '#ea580c';
const SOMBRE = '#1e293b';
const GRIS = '#64748b';

/** Ajoute la flèche de déplacement (15 minutes de trajet) à partir du centre. */
export function avecFleche(carte: GeoJSON.FeatureCollection): GeoJSON.FeatureCollection {
  const objets = [...(carte.features ?? [])];
  const centre = objets.find(f => f.properties?.['role'] === 'centre');
  const cap = centre?.properties?.['cap_deg'];
  const vitesse = centre?.properties?.['vitesse_kmh'];
  if (centre && centre.geometry.type === 'Point' && cap != null && vitesse) {
    const [lon, lat] = centre.geometry.coordinates;
    const km = Math.max(3, vitesse / 4);
    const a = cap * Math.PI / 180;
    const fin: [number, number] = [lon + km * Math.sin(a) / (111.32 * Math.cos(lat * Math.PI / 180)), lat + km * Math.cos(a) / 111.32];
    objets.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: [[lon, lat], fin] }, properties: { role: 'fleche' } });
    objets.push({ type: 'Feature', geometry: { type: 'Point', coordinates: fin }, properties: { role: 'pointe', cap } });
  }
  return { type: 'FeatureCollection', features: objets };
}

/** Un point seul quand l'alerte n'a pas de carte (alertes d'avant le 18/12/2026, autres phénomènes). */
export function carteOuPoint(carte: GeoJSON.FeatureCollection | null | undefined, latitude: number | null,
                             longitude: number | null, titre = ''): GeoJSON.FeatureCollection | null {
  if (carte?.features?.length) return avecFleche(carte);
  if (latitude == null || longitude == null) return null;
  return { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [longitude, latitude] },
                                                   properties: { role: 'lieu', nom: titre } }] };
}

/** Les identifiants des calques posés par `poser`, pour les montrer, cacher ou retirer. */
export function calques(prefixe: string): string[] {
  return ['couloir', 'couloir-bord', 'contour', 'contour-bord', 'trace', 'fleche', 'pointe', 'perimetre', 'communes', 'lieu', 'etiquettes']
    .map(n => `${prefixe}-${n}`);
}

/** Pose (ou remplace) la carte d'alerte sous `prefixe`. */
export function poser(map: maplibregl.Map, prefixe: string, donnees: GeoJSON.FeatureCollection, avant?: string): void {
  const source = map.getSource(prefixe) as maplibregl.GeoJSONSource | undefined;
  if (source) { source.setData(donnees); return; }
  map.addSource(prefixe, { type: 'geojson', data: donnees });
  const role = (r: string | string[]): maplibregl.ExpressionSpecification =>
    Array.isArray(r) ? ['in', ['get', 'role'], ['literal', r]] : ['==', ['get', 'role'], r];
  const ajouter = (calque: maplibregl.LayerSpecification) => map.addLayer(calque, avant && map.getLayer(avant) ? avant : undefined);
  ajouter({ id: `${prefixe}-couloir`, type: 'fill', source: prefixe, filter: role('couloir'),
            paint: { 'fill-color': ORANGE, 'fill-opacity': 0.16 } });
  ajouter({ id: `${prefixe}-couloir-bord`, type: 'line', source: prefixe, filter: role('couloir'),
            paint: { 'line-color': ORANGE, 'line-width': 2, 'line-dasharray': [3, 2] } });
  ajouter({ id: `${prefixe}-contour`, type: 'fill', source: prefixe, filter: role('contour'),
            paint: { 'fill-color': ROUGE, 'fill-opacity': 0.4 } });
  ajouter({ id: `${prefixe}-contour-bord`, type: 'line', source: prefixe, filter: role('contour'),
            paint: { 'line-color': ROUGE, 'line-width': 2.5 } });
  ajouter({ id: `${prefixe}-trace`, type: 'line', source: prefixe, filter: role('trace'),
            paint: { 'line-color': SOMBRE, 'line-width': 2.5, 'line-opacity': 0.85 } });
  ajouter({ id: `${prefixe}-fleche`, type: 'line', source: prefixe, filter: role('fleche'),
            paint: { 'line-color': SOMBRE, 'line-width': 4 } });
  if (!map.hasImage('alerte-fleche') && typeof document !== 'undefined') {
    const toile = document.createElement('canvas');
    toile.width = toile.height = 32;
    const ctx = toile.getContext('2d');
    if (ctx) {
      ctx.beginPath(); ctx.moveTo(16, 2); ctx.lineTo(29, 28); ctx.lineTo(3, 28); ctx.closePath(); ctx.fill();
      map.addImage('alerte-fleche', ctx.getImageData(0, 0, 32, 32), { sdf: true });
    }
  }
  ajouter({ id: `${prefixe}-pointe`, type: 'symbol', source: prefixe, filter: role('pointe'),
            layout: { 'icon-image': 'alerte-fleche', 'icon-size': 0.6, 'icon-rotate': ['get', 'cap'],
                      'icon-rotation-alignment': 'map', 'icon-allow-overlap': true, 'icon-ignore-placement': true },
            paint: { 'icon-color': SOMBRE } });
  ajouter({ id: `${prefixe}-perimetre`, type: 'circle', source: prefixe, filter: role('perimetre'),
            paint: { 'circle-color': GRIS, 'circle-radius': 2.5, 'circle-opacity': 0.7 } });
  ajouter({ id: `${prefixe}-communes`, type: 'circle', source: prefixe, filter: role(['sous_la_pluie', 'atteinte']),
            paint: {
              'circle-color': ['case', ['==', ['get', 'role'], 'sous_la_pluie'], ROUGE, ['get', 'chez_nous'], ORANGE, GRIS],
              'circle-radius': ['case', ['get', 'chez_nous'], 6, 3.5],
              'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5,
            } });
  ajouter({ id: `${prefixe}-lieu`, type: 'circle', source: prefixe, filter: role('lieu'),
            paint: { 'circle-color': ROUGE, 'circle-radius': 8, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
  ajouter({ id: `${prefixe}-etiquettes`, type: 'symbol', source: prefixe,
            filter: ['all', role(['sous_la_pluie', 'atteinte']), ['==', ['get', 'chez_nous'], true]],
            layout: {
              'text-field': ['case', ['==', ['get', 'role'], 'atteinte'],
                             ['concat', ['get', 'nom'], ' ~', ['to-string', ['get', 'dans_min']], ' min'], ['get', 'nom']],
              'text-font': ['Noto Sans Regular'], 'text-size': 12, 'text-offset': [0.8, 0], 'text-anchor': 'left',
            },
            paint: { 'text-color': ['case', ['==', ['get', 'role'], 'atteinte'], '#9a3412', ROUGE],
                     'text-halo-color': '#ffffff', 'text-halo-width': 1.6 } });
}

/** Retire la carte d'alerte posée sous `prefixe`. */
export function retirer(map: maplibregl.Map, prefixe: string): void {
  for (const id of calques(prefixe)) if (map.getLayer(id)) map.removeLayer(id);
  if (map.getSource(prefixe)) map.removeSource(prefixe);
}

/** L'emprise de la carte, sans les communes du périmètre (trop nombreuses, et loin de l'orage). */
export function emprise(donnees: GeoJSON.FeatureCollection): maplibregl.LngLatBounds | null {
  const bornes = new maplibregl.LngLatBounds();
  let vide = true;
  const parcourir = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === 'number') { bornes.extend([c[0], c[1]] as [number, number]); vide = false; }
    else if (Array.isArray(c)) c.forEach(parcourir);
  };
  for (const f of donnees.features ?? []) {
    if (f.properties?.['role'] === 'perimetre' || f.geometry.type === 'GeometryCollection') continue;
    parcourir((f.geometry as GeoJSON.Point | GeoJSON.Polygon | GeoJSON.LineString).coordinates);
  }
  return vide ? null : bornes;
}
