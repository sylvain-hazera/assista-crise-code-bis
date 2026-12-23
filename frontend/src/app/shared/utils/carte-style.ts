import maplibregl, { StyleSpecification } from 'maplibre-gl';
import { Protocol } from 'pmtiles';
import { layers, namedFlavor } from '@protomaps/basemaps';
import { configInstance } from './config-instance';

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
    },
    layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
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
    },
    layers: layers('protomaps', namedFlavor('light'), { lang: 'fr' }),
  } as StyleSpecification;
}
