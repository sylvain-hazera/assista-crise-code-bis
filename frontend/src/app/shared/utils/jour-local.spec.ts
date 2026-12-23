import { jourLocal } from './jour-local';

describe('jourLocal', () => {
  it('rend le jour de l\'horloge de l\'appareil, pas le jour UTC', () => {
    // Minuit et demi, heure de l'appareil : quel que soit le fuseau du poste qui lance les
    // essais, le jour attendu est celui qu'on a écrit.
    expect(jourLocal(new Date(2026, 2, 15, 0, 30))).toBe('2026-03-15');
    expect(jourLocal(new Date(2026, 11, 31, 23, 30))).toBe('2026-12-31');
  });

  it('rend le jour du fuseau demandé', () => {
    const instant = new Date('2026-12-22T21:30:00Z');
    expect(jourLocal(instant, 'Pacific/Noumea')).toBe('2026-12-23');
    expect(jourLocal(instant, 'America/Martinique')).toBe('2026-12-22');
    expect(jourLocal(new Date('2026-12-22T02:00:00Z'), 'America/Martinique')).toBe('2026-12-21');
  });

  it('retombe sur le jour de l\'appareil si le fuseau est inconnu', () => {
    const date = new Date(2026, 5, 1, 12, 0);
    expect(jourLocal(date, 'Nulle/Part')).toBe('2026-06-01');
  });
});
