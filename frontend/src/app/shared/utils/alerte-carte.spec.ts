import { avecEtat, calques } from './alerte-carte';

describe('Carte d’alerte : état et traîne (18/12/2026)', () => {
  it('pose l’état de l’alerte sur chacun de ses objets', () => {
    const carte: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [
      { type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { role: 'centre' } },
      { type: 'Feature', geometry: { type: 'Point', coordinates: [1, 1] }, properties: { role: 'passe' } }] };
    const grisee = avecEtat(carte, 'ancienne');
    expect(grisee.features.map(f => f.properties?.['etat'])).toEqual(['ancienne', 'ancienne']);
    expect(carte.features[0].properties?.['etat']).toBeUndefined();
    expect(avecEtat(carte, undefined)).toBe(carte);
  });

  it('la traîne des contours précédents est un calque à part', () => {
    expect(calques('a')[0]).toBe('a-passe');
  });
});
