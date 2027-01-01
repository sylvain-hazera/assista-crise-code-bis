import type { FeatureCollection, Point } from 'geojson';
import type { Map as CarteMaplibre, LayerSpecification } from 'maplibre-gl';

import { VentMesure } from '../../../models/veille.model';

/**
 * Vent mesuré par les stations Météo-France (01/01/2027, demande de Sylvain) : une flèche dans le
 * sens où va le vent, et la rafale en km/h. De loin, les stations les plus ventées gagnent la place.
 */
export const COUCHE_VENT_MESURE = 'vent-mesure-layer';

/** En dessous, la girouette ne dit rien : la valeur seule, sans flèche. */
const VENT_CALME_KMH = 2;

const POINTS = ['nord', 'nord-est', 'est', 'sud-est', 'sud', 'sud-ouest', 'ouest', 'nord-ouest'];

/** « ouest » pour 270° : d'où vient le vent. */
export function origineDuVent(degres: number): string {
  return POINTS[Math.round((((degres % 360) + 360) % 360) / 45) % 8];
}

function deLOrigine(degres: number): string {
  const origine = origineDuVent(degres);
  return /^[eo]/.test(origine) ? `d’${origine}` : `de ${origine}`;
}

export function ventMesureVersGeoJSON(stations: VentMesure[], echapper: (texte: string) => string): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: stations.filter(s => s.vent_kmh != null).map(s => {
      const vent = Math.round(s.vent_kmh!);
      const rafale = s.rafale_kmh == null ? null : Math.round(s.rafale_kmh);
      const oriente = s.vent_direction != null && s.vent_kmh! >= VENT_CALME_KMH;
      const heure = s.mesure_le
        ? new Date(s.mesure_le).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '';
      return {
        type: 'Feature' as const,
        geometry: { type: 'Point' as const, coordinates: [s.longitude, s.latitude] },
        properties: {
          force: rafale ?? vent,
          etiquette: `${rafale ?? vent}`,
          // Météo-France donne d'où vient le vent ; la flèche montre où il va, comme l'animation.
          cap: oriente ? (s.vent_direction! + 180) % 360 : 0,
          oriente,
          infobulle: `<strong>${echapper(s.nom || s.station)}</strong>`
            + (s.altitude_m != null ? ` (${s.altitude_m} m)` : '')
            + (rafale != null ? `<br>Rafale : ${rafale} km/h` : '')
            + `<br>Vent moyen : ${vent} km/h${oriente ? `, ${deLOrigine(s.vent_direction!)}` : ''}`
            + `<br><small>Mesuré à ${heure} — source : Météo-France</small>`,
        },
      };
    }),
  };
}

export const PALIERS_VENT_MESURE = [
  { des: 0, couleur: '#334155' }, { des: 60, couleur: '#b45309' }, { des: 80, couleur: '#dc2626' },
  { des: 100, couleur: '#9d174d' }, { des: 120, couleur: '#581c87' },
];

export function calqueVentMesure(): LayerSpecification {
  const couleur = ['step', ['get', 'force'], PALIERS_VENT_MESURE[0].couleur,
    ...PALIERS_VENT_MESURE.slice(1).flatMap(p => [p.des, p.couleur])];
  return {
    id: COUCHE_VENT_MESURE, type: 'symbol', source: 'vent-mesure',
    layout: {
      'icon-image': 'vent-fleche', 'icon-rotate': ['get', 'cap'], 'icon-rotation-alignment': 'map',
      'icon-size': ['case', ['get', 'oriente'], ['interpolate', ['linear'], ['get', 'force'], 0, 0.4, 120, 0.75], 0.001],
      'text-field': ['get', 'etiquette'], 'text-font': ['Noto Sans Regular'], 'text-size': 13,
      'text-anchor': 'top', 'text-offset': [0, 0.9], 'symbol-sort-key': ['-', 0, ['get', 'force']],
    },
    paint: {
      'icon-color': couleur, 'icon-halo-color': '#ffffff', 'icon-halo-width': 2,
      'text-color': couleur, 'text-halo-color': '#ffffff', 'text-halo-width': 1.8,
    },
  } as unknown as LayerSpecification;
}

/** La flèche, pointe vers le nord : une seule image, teintée et tournée par la carte. */
export function poserFleche(carte: CarteMaplibre): void {
  if (carte.hasImage('vent-fleche') || typeof document === 'undefined') return;
  const toile = document.createElement('canvas');
  toile.width = toile.height = 48;
  const ctx = toile.getContext('2d');
  if (!ctx) return;
  ctx.beginPath();
  ctx.moveTo(24, 3); ctx.lineTo(37, 21); ctx.lineTo(28, 21); ctx.lineTo(28, 45);
  ctx.lineTo(20, 45); ctx.lineTo(20, 21); ctx.lineTo(11, 21); ctx.closePath();
  ctx.fill();
  carte.addImage('vent-fleche', ctx.getImageData(0, 0, 48, 48), { sdf: true });
}
