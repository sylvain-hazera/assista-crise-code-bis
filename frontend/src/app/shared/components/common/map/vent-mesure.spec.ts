import { VentMesure } from '../../../models/veille.model';
import { origineDuVent, ventMesureVersGeoJSON } from './vent-mesure';

const station = (champs: Partial<VentMesure>): VentMesure => ({
  station: '29155005', nom: 'OUESSANT-STIFF', altitude_m: 64, latitude: 48.47, longitude: -5.06,
  mesure_le: '2027-01-01T09:18:00Z', vent_kmh: 97, vent_direction: 270, rafale_kmh: 120, ...champs,
});
const proprietes = (s: VentMesure) => ventMesureVersGeoJSON([s], t => t).features[0].properties!;

describe('vent mesuré', () => {
  it('montre la rafale et pointe là où va le vent', () => {
    const p = proprietes(station({}));
    expect(p['etiquette']).toBe('120');
    expect(p['cap']).toBe(90);                                   // vent d'ouest : vers l'est
    expect(p['infobulle']).toContain('Vent moyen : 97 km/h, d’ouest');
  });

  it('sans rafale, montre le vent moyen ; par calme plat, aucune flèche', () => {
    expect(proprietes(station({ rafale_kmh: null }))['etiquette']).toBe('97');
    expect(proprietes(station({ vent_kmh: 0, vent_direction: 0, rafale_kmh: 3 }))['oriente']).toBeFalse();
  });

  it('une mesure absente n’est jamais un zéro', () => {
    expect(ventMesureVersGeoJSON([station({ vent_kmh: null })], t => t).features).toEqual([]);
  });

  it('nomme la direction d’où vient le vent', () => {
    expect([0, 44, 180, 350].map(origineDuVent)).toEqual(['nord', 'nord-est', 'sud', 'nord']);
  });
});
