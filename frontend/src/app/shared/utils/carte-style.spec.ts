import { StyleSpecification } from 'maplibre-gl';

import { styleCarte } from './carte-style';

/** Les repères (côtes, départements, villes) restent au-dessus des images météo : celles-ci se
 * posent sous le premier calque de texte du style. */
describe('styleCarte', () => {
  it('place les limites et les villes au-dessus du premier calque de texte', () => {
    const calques = (styleCarte() as StyleSpecification).layers;
    const rang = (id: string) => calques.findIndex(c => c.id === id);
    const premierTexte = calques.findIndex(c => c.type === 'symbol');
    expect(rang('osm')).toBe(0);
    expect(premierTexte).toBeGreaterThan(rang('osm'));
    expect(rang('reperes-limites')).toBeGreaterThan(premierTexte);
    expect(rang('reperes-villes')).toBeGreaterThan(rang('reperes-limites'));
  });

  it('prend les repères sur notre serveur', () => {
    const sources = (styleCarte() as StyleSpecification).sources as Record<string, { data?: string }>;
    expect(sources['reperes-limites'].data).toBe(`${window.location.origin}/assets/reperes/limites.json`);
    expect(sources['reperes-villes'].data).toBe(`${window.location.origin}/assets/reperes/villes.json`);
  });
});
