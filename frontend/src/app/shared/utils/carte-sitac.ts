import type { Feature, FeatureCollection, Position } from 'geojson';
import type maplibregl from 'maplibre-gl';

import type { DemandeSitac, MoyenEngage, ObjetSitac, SituationSitac } from '../../services/sitac.service';

/** Ce que la SITAC pose sur une carte. Les étiquettes et les symboles sont dessinés en images :
 * pas de police à télécharger (satellite hors ligne), et ils figurent sur la carte imprimée. */

export type CalqueSitac = 'dessin' | 'moyens' | 'points' | 'signalements' | 'demandes';
export const COULEUR_MOYEN = '#1d4ed8';
export const COULEUR_MOYEN_ANCIEN = '#64748b';
export const COULEUR_DEMANDE = '#be123c';
export const COULEUR_DEMANDE_PRISE = '#0f766e';
const SOURCE = 'sitac';
export const COUCHES_CLIQUABLES = ['sitac-symboles', 'sitac-etiquettes', 'sitac-lignes', 'sitac-lignes-prevues', 'sitac-zones'];

interface Symbole { icone: string; couleur: string; texte: string; carre: boolean; prevu: boolean; }

/** Le milieu d'un tracé : sur la ligne, ou en haut de la zone (pour l'étiquette). */
export function milieu(geometrie: ObjetSitac['geometrie']): [number, number] {
  if (geometrie.type === 'Point') return geometrie.coordinates as [number, number];
  if (geometrie.type === 'LineString') {
    const c = geometrie.coordinates;
    const longueurs = c.slice(1).map((p, i) => Math.hypot(p[0] - c[i][0], p[1] - c[i][1]));
    let reste = longueurs.reduce((a, b) => a + b, 0) / 2;
    for (let i = 0; i < longueurs.length; i++) {
      if (reste <= longueurs[i] && longueurs[i] > 0) {
        const t = reste / longueurs[i];
        return [c[i][0] + t * (c[i + 1][0] - c[i][0]), c[i][1] + t * (c[i + 1][1] - c[i][1])];
      }
      reste -= longueurs[i];
    }
    return c[0] as [number, number];
  }
  // Sur le bord nord : au centre, l'étiquette passerait sous les moyens placés dans la zone.
  const c = geometrie.coordinates[0];
  let haut: [Position, Position] = [c[0], c[1]];
  for (let i = 1; i < c.length - 1; i++) if (c[i][1] + c[i + 1][1] > haut[0][1] + haut[1][1]) haut = [c[i], c[i + 1]];
  return [(haut[0][0] + haut[1][0]) / 2, (haut[0][1] + haut[1][1]) / 2];
}

function cle(s: Symbole): string { return 'sitac|' + JSON.stringify([s.icone, s.couleur, s.texte, s.carre, s.prevu]); }

function symbole(id: string, sorte: CalqueSitac, position: Position, s: Symbole, rang: number): Feature {
  return { type: 'Feature', geometry: { type: 'Point', coordinates: position },
           properties: {
             id, sorte, rang,
             ...(s.icone || s.carre ? { image: cle({ ...s, texte: '' }) } : {}),
             ...(s.texte ? { etiquette: cle({ ...s, icone: '', carre: false, prevu: false }) } : {}),
           } };
}

export function symboleDuMoyen(m: MoyenEngage): Symbole {
  return { icone: '', couleur: m.source === 'INTERVENTION' ? COULEUR_MOYEN_ANCIEN : COULEUR_MOYEN,
           texte: m.nom + (m.effectif ? ` (${m.effectif})` : ''), carre: true, prevu: m.source === 'INTERVENTION' };
}

/** Pleine : à traiter. Cerclée : une équipe s'en charge. */
export function symboleDeLaDemande(d: DemandeSitac): Symbole {
  return { icone: d.urgente ? '!!' : '?', couleur: d.prise_en_charge ? COULEUR_DEMANDE_PRISE : COULEUR_DEMANDE, texte: '', carre: false, prevu: d.prise_en_charge };
}

export function moyensEnCarte(moyens: MoyenEngage[]): Feature[] {
  return moyens.filter(m => m.position).map(m => symbole(m.id, 'moyens', m.position!, symboleDuMoyen(m), 4));
}

export function situationEnCarte(s: SituationSitac, visibles: Record<CalqueSitac, boolean>): FeatureCollection {
  const features: Feature[] = [];
  if (visibles.dessin) {
    for (const o of s.objets) {
      const prevu = o.etat === 'PREVU';
      if (o.forme !== 'POINT') {
        features.push({ type: 'Feature', geometry: o.geometrie,
                        properties: { id: o.id, sorte: 'dessin', couleur: o.couleur, prevu } });
      }
      const texte = (o.libelle || (o.forme === 'POINT' && o.sigle ? '' : o.genre_libelle)) + (prevu ? ' (prévu)' : '');
      features.push(symbole(o.id, 'dessin', milieu(o.geometrie),
        { icone: o.sigle, couleur: o.couleur, texte, carre: o.genre === 'MOYEN', prevu }, 2));
    }
  }
  if (visibles.points) {
    for (const p of s.points) {
      features.push(symbole(p.id, 'points', p.position,
        { icone: '⌂', couleur: p.ouvert ? '#15803d' : '#64748b', texte: p.nom, carre: false, prevu: !p.ouvert }, 1));
    }
  }
  if (visibles.signalements) {
    for (const m of s.signalements) {
      features.push(symbole(m.id, 'signalements', m.position,
        { icone: m.emoji, couleur: '#ffffff', texte: '', carre: false, prevu: false }, 3));
    }
  }
  if (visibles.demandes) {
    for (const d of s.demandes ?? []) features.push(symbole(d.id, 'demandes', d.position, symboleDeLaDemande(d), 3));
  }
  if (visibles.moyens) features.push(...moyensEnCarte(s.moyens));
  return { type: 'FeatureCollection', features };
}

/** Un symbole ou une étiquette, dessinés une fois puis réutilisés. */
export function dessinerSymbole(s: Symbole): ImageData | null {
  const e = 2, cote = 26, hauteur = 18;
  const toile = document.createElement('canvas');
  let c = toile.getContext('2d');
  if (!c) return null;
  const police = '600 12px system-ui, "Segoe UI", Roboto, sans-serif';
  c.font = police;
  const texte = s.texte.length > 32 ? s.texte.slice(0, 31) + '…' : s.texte;
  const largeurTexte = texte ? Math.ceil(c.measureText(texte).width) + 10 : 0;
  const avecIcone = !!s.icone || s.carre;
  const largeur = Math.max(avecIcone ? cote + 4 : 0, largeurTexte, 1);
  const haut = avecIcone ? cote + 4 : 0;
  // L'icône au centre de l'image, l'étiquette dessous : le point désigné reste le bon.
  const total = avecIcone ? haut + 2 * (texte ? hauteur : 0) : hauteur;
  toile.width = largeur * e;
  toile.height = total * e;
  c = toile.getContext('2d')!;
  c.scale(e, e);
  c.textAlign = 'center';
  c.textBaseline = 'middle';
  const cx = largeur / 2, cy = total / 2;
  if (avecIcone) {
    c.fillStyle = s.prevu ? '#ffffff' : s.couleur;
    c.strokeStyle = s.prevu ? s.couleur : s.couleur === '#ffffff' ? '#334155' : '#ffffff';
    c.lineWidth = 2;
    if (s.prevu) c.setLineDash([4, 2]);
    c.beginPath();
    if (s.carre) c.rect(cx - cote / 2, cy - cote / 2 + 3, cote, cote - 6); else c.arc(cx, cy, cote / 2, 0, 2 * Math.PI);
    c.fill();
    c.stroke();
    c.setLineDash([]);
    c.fillStyle = s.prevu ? s.couleur : '#ffffff';
    if (s.icone) {
      c.font = `700 ${s.icone.length > 2 ? 10 : 14}px system-ui, "Segoe UI Emoji", "Noto Color Emoji", sans-serif`;
      c.fillText(s.icone, cx, cy + 1);
    } else {
      // Un moyen engagé : trois personnes, comme un groupe.
      for (const x of [-7, 0, 7]) {
        c.beginPath(); c.arc(cx + x, cy - 3, 2.4, 0, 2 * Math.PI); c.fill();
        c.fillRect(cx + x - 2.6, cy + 0.5, 5.2, 5.5);
      }
    }
  }
  if (texte) {
    const y = avecIcone ? cy + cote / 2 + 2 : 0;
    c.fillStyle = 'rgba(255,255,255,0.94)';
    c.fillRect((largeur - largeurTexte) / 2, y, largeurTexte, hauteur - 2);
    c.strokeStyle = s.couleur === '#ffffff' ? '#334155' : s.couleur;
    c.lineWidth = 1;
    c.strokeRect((largeur - largeurTexte) / 2 + 0.5, y + 0.5, largeurTexte - 1, hauteur - 3);
    c.fillStyle = '#0f172a';
    c.font = police;
    c.fillText(texte, cx, y + (hauteur - 2) / 2 + 0.5);
  }
  return c.getImageData(0, 0, toile.width, toile.height);
}

/** Pose ou met à jour la SITAC sur une carte déjà chargée. */
export function poserSurLaCarte(carte: maplibregl.Map, donnees: FeatureCollection, source = SOURCE): void {
  for (const nom of donnees.features.flatMap(f => [f.properties?.['image'], f.properties?.['etiquette']])) {
    if (!nom || carte.hasImage(nom)) continue;
    const [icone, couleur, texte, carre, prevu] = JSON.parse(nom.slice(6));
    const image = dessinerSymbole({ icone, couleur, texte, carre, prevu });
    if (image) carte.addImage(nom, image, { pixelRatio: 2 });
  }
  const existante = carte.getSource(source) as maplibregl.GeoJSONSource | undefined;
  if (existante) { existante.setData(donnees); return; }
  carte.addSource(source, { type: 'geojson', data: donnees });
  const zone = ['==', ['geometry-type'], 'Polygon'], point = ['==', ['geometry-type'], 'Point'];
  const prevu = ['==', ['get', 'prevu'], true];
  carte.addLayer({ id: `${source}-zones`, type: 'fill', source, filter: zone as any,
                   paint: { 'fill-color': ['get', 'couleur'], 'fill-opacity': ['case', prevu as any, 0.07, 0.2] } });
  carte.addLayer({ id: `${source}-lignes`, type: 'line', source, filter: ['all', ['!', point], ['!', prevu]] as any,
                   layout: { 'line-cap': 'round', 'line-join': 'round' },
                   paint: { 'line-color': ['get', 'couleur'], 'line-width': ['case', zone as any, 2.5, 6] } });
  carte.addLayer({ id: `${source}-lignes-prevues`, type: 'line', source, filter: ['all', ['!', point], prevu] as any,
                   paint: { 'line-color': ['get', 'couleur'], 'line-width': 3, 'line-dasharray': [2, 1.5] } });
  // Les symboles sont toujours là ; une étiquette s'efface plutôt que d'en recouvrir une autre
  // (les moyens passent d'abord). Son nom reste dans la liste, et revient en approchant.
  carte.addLayer({ id: `${source}-etiquettes`, type: 'symbol', source, filter: ['has', 'etiquette'] as any,
                   layout: { 'icon-image': ['get', 'etiquette'], 'icon-anchor': 'top', 'icon-padding': 0,
                             'icon-offset': ['case', ['has', 'image'], ['literal', [0, 16]], ['literal', [0, -9]]] as any,
                             'symbol-sort-key': ['-', 0, ['get', 'rang']] } });
  carte.addLayer({ id: `${source}-symboles`, type: 'symbol', source, filter: ['has', 'image'] as any,
                   layout: { 'icon-image': ['get', 'image'], 'icon-allow-overlap': true, 'icon-padding': 0, 'symbol-sort-key': ['get', 'rang'] } });
}

export function etendue(s: SituationSitac): [[number, number], [number, number]] | null {
  const p: Position[] = [
    ...s.objets.flatMap(o => o.geometrie.type === 'Point' ? [o.geometrie.coordinates]
      : o.geometrie.type === 'LineString' ? o.geometrie.coordinates : o.geometrie.coordinates[0]),
    ...s.moyens.filter(m => m.position).map(m => m.position!), ...s.signalements.map(m => m.position), ...s.points.map(x => x.position),
    ...(s.demandes ?? []).map(d => d.position),
  ];
  if (!p.length) return null;
  return [[Math.min(...p.map(x => x[0])), Math.min(...p.map(x => x[1]))], [Math.max(...p.map(x => x[0])), Math.max(...p.map(x => x[1]))]];
}

/** Pour un SIG : le dessin, les moyens situés et les signalements, sans les notes ni les demandes d'aide
 * (ce sont des domiciles). */
export function exporterGeojson(s: SituationSitac): FeatureCollection {
  return { type: 'FeatureCollection', features: [
    ...s.objets.map(o => ({ type: 'Feature' as const, geometry: o.geometrie, properties: {
      categorie: 'dessin', type: o.genre_libelle, nom: o.libelle, etat: o.etat_libelle, pose_le: o.cree_le, institution: o.institution } })),
    ...s.moyens.filter(m => m.position).map(m => ({ type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: m.position! },
      properties: { categorie: 'moyen', nom: m.nom, institution: m.institution, effectif: m.effectif, position: m.source_libelle, heure: m.horodatage } })),
    ...s.points.map(p => ({ type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: p.position },
      properties: { categorie: 'point', nom: p.nom, type: p.type, ouvert: p.ouvert } })),
    ...s.signalements.map(m => ({ type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: m.position },
      properties: { categorie: 'signalement', type: m.libelle, source: m.source, heure: m.cree_le } })),
  ] };
}
