import { estVersionPerimee, rechargerSiVersionPerimee } from './version-perimee';

describe('rechargement après une mise en ligne', () => {
  function fausseFenetre() {
    const stock: Record<string, string> = {};
    return {
      location: jasmine.createSpyObj('location', ['assign']),
      sessionStorage: { getItem: (k: string) => stock[k] ?? null, setItem: (k: string, v: string) => { stock[k] = v; } },
    } as any;
  }

  it('reconnaît un morceau de l’ancienne version introuvable', () => {
    expect(estVersionPerimee(new TypeError('Failed to fetch dynamically imported module: https://x/chunk-A.js'))).toBeTrue();
    expect(estVersionPerimee(new Error('Accès refusé'))).toBeFalse();
  });

  it('recharge la page demandée, une seule fois par minute', () => {
    const f = fausseFenetre();
    const e = new TypeError('Failed to fetch dynamically imported module');
    expect(rechargerSiVersionPerimee(e, '/admin/stocks', f)).toBeTrue();
    expect(f.location.assign).toHaveBeenCalledWith('/admin/stocks');
    expect(rechargerSiVersionPerimee(e, '/admin/stocks', f)).toBeFalse();
  });
});
