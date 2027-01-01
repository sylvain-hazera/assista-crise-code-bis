import maplibregl, { LayerSpecification, SourceSpecification, StyleSpecification } from 'maplibre-gl';
import { Protocol } from 'pmtiles';
import { layers, namedFlavor } from '@protomaps/basemaps';
import { configInstance } from './config-instance';

/**
 * Repères permanents (01/01/2027, demande de Sylvain) : traits de côte, limites des départements
 * et principales villes. Ils font partie du style, donc de toutes les cartes, et restent AU-DESSUS
 * de la pluie, des rafales et des autres images : celles-ci se posent sous le premier calque de
 * texte, qui est `reperes-ancre` en ligne et les noms du fond Protomaps sur un satellite.
 * Données : scripts/reperes-carte.py (IGN Admin Express, Licence Ouverte).
 */
function sourcesReperes(): Record<string, SourceSpecification> {
  const dossier = `${window.location.origin}/assets/reperes`;
  return {
    'reperes-limites': { type: 'geojson', data: `${dossier}/limites.json`, tolerance: 0.2, attribution: 'Limites : IGN' },
    'reperes-villes': { type: 'geojson', data: `${dossier}/villes.json` },
  };
}

const ANCRE_REPERES: LayerSpecification = {
  id: 'reperes-ancre', type: 'symbol', source: 'reperes-villes', layout: { visibility: 'none' },
};

/** Un liseré blanc sous un trait foncé : lisible sur le fond clair comme sous une pluie violette. */
const LIMITES: LayerSpecification[] = [
  {
    id: 'reperes-limites-lisere', type: 'line', source: 'reperes-limites',
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: {
      'line-color': '#ffffff', 'line-opacity': 0.65,
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, ['match', ['get', 'genre'], 'cote', 2.2, 1.4], 10, ['match', ['get', 'genre'], 'cote', 4.5, 3.5]],
    },
  },
  {
    id: 'reperes-limites', type: 'line', source: 'reperes-limites',
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: {
      'line-color': '#1f2937', 'line-opacity': ['match', ['get', 'genre'], 'cote', 0.9, 0.7],
      'line-width': ['interpolate', ['linear'], ['zoom'], 4, ['match', ['get', 'genre'], 'cote', 1.1, 0.5], 10, ['match', ['get', 'genre'], 'cote', 2.2, 1.5]],
    },
  },
];

/** Masqué au départ : le fond porte déjà ses noms. La carte le montre dès qu'une image le recouvre
 * (MapComponent.montrerVilles). Un point et un nom, d'autant plus de villes qu'on zoome ; les plus grandes gagnent la place. */
const VILLES: LayerSpecification = {
  id: 'reperes-villes', type: 'symbol', source: 'reperes-villes', maxzoom: 12.5,
  filter: ['<=', ['get', 'rang'], ['step', ['zoom'], 1, 5.6, 2, 7.2, 3, 8.6, 4]],
  layout: {
    visibility: 'none',
    'text-field': ['format', '•', { 'font-scale': 1.5 }, '\n', {}, ['get', 'nom'], {}],
    'text-font': ['Noto Sans Regular'],
    'text-size': ['interpolate', ['linear'], ['zoom'], 4, 11, 10, ['match', ['get', 'rang'], 1, 16, 2, 14, 12]],
    'text-line-height': 0.95, 'text-anchor': 'top', 'text-offset': [0, -0.75], 'text-padding': 3,
    'symbol-sort-key': ['get', 'ordre'],
  },
  paint: { 'text-color': '#111827', 'text-halo-color': '#ffffff', 'text-halo-width': 1.8 },
};

/**
 * Fond de carte en ligne (central) : les tuiles d'OpenStreetMap.
 *
 * Décrit ici, dans le site. Il était lu à chaque ouverture de carte dans le dépôt GitHub d'un
 * tiers : si ce dépôt changeait ou disparaissait, ou si le réseau d'une collectivité filtrait
 * GitHub, plus aucune carte ne s'affichait. Le contenu est le même (un seul calque de tuiles).
 * Un objet neuf à chaque appel : chaque carte reçoit le sien.
 */
function styleEnLigne(): StyleSpecification {
  return {
    version: 8,
    sources: {
      osm: {
        type: 'raster',
        tiles: ['https://a.tile.openstreetmap.org/{z}/{x}/{y}.png'],
        tileSize: 256,
        attribution: '&copy; OpenStreetMap Contributors',
        maxzoom: 19,
      },
      ...sourcesReperes(),
    },
    layers: [{ id: 'osm', type: 'raster', source: 'osm' }, ANCRE_REPERES, ...LIMITES, VILLES],
  };
}

let protocoleEnregistre = false;

/** Style à passer à `new maplibregl.Map({ style })` : fond en ligne sur le central, fond hors
 * ligne (PMTiles téléchargé par le satellite, schéma Protomaps) sur un satellite. */
export function styleCarte(): string | StyleSpecification {
  const config = configInstance();
  if (!config.tuiles) return styleEnLigne();
  if (!protocoleEnregistre) {
    maplibregl.addProtocol('pmtiles', new Protocol().tile);
    protocoleEnregistre = true;
  }
  const origine = window.location.origin;
  const assets = `${origine}${config.assetsCarte ?? '/tuiles/assets'}`;
  // Ce fond porte déjà les noms de villes, au-dessus de la météo : seules les limites s'ajoutent.
  const { 'reperes-limites': limites } = sourcesReperes();
  return {
    version: 8,
    glyphs: `${assets}/fonts/{fontstack}/{range}.pbf`,
    sprite: `${assets}/sprites/v4/light`,
    sources: {
      protomaps: {
        type: 'vector',
        url: `pmtiles://${origine}${config.tuiles}`,
        attribution: '© <a href="https://openstreetmap.org">OpenStreetMap</a>, Protomaps',
      },
      'reperes-limites': limites,
    },
    layers: [...layers('protomaps', namedFlavor('light'), { lang: 'fr' }), ...LIMITES],
  } as StyleSpecification;
}
