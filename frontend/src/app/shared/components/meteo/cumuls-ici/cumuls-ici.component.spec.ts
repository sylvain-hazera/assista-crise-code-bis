import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { CumulsIciComponent } from './cumuls-ici.component';
import { VeilleService } from '../../../../services/veille.service';

describe('CumulsIciComponent', () => {
  const base = {
    legende: [], tombe: { images: { '24h': 288 }, attendues: { '1h': 12, '3h': 36, '24h': 288 } },
    attendu: { calcul: '2027-01-01T06:00:00Z', durees: [] },
  };
  const ici = {
    commune: 'Bordeaux', tombe: { heure: '2027-01-01T12:00:00Z', mm: { '1h': 5.5, '3h': 16.1, '24h': 30.7 } },
    attendu: [
      { heures: 6, debut: '2027-01-01T12:00:00Z', fin: '2027-01-01T18:00:00Z', mm: 0.4, max_autour_mm: 3.1 },
      { heures: 24, debut: '2027-01-01T12:00:00Z', fin: '2027-01-02T12:00:00Z', mm: 64.1, max_autour_mm: 82.4 }],
    total: { mm: 95, tombe_mm: 31, attendu_mm: 64, debut: '2027-01-01T12:00:00Z', fin: '2027-01-02T12:00:00Z' },
  };
  const texte = async (reponse: unknown) => {
    TestBed.configureTestingModule({
      imports: [CumulsIciComponent],
      providers: [{ provide: VeilleService, useValue: { cumulsPluie: () => of(reponse) } }],
    });
    const f = TestBed.createComponent(CumulsIciComponent);
    f.detectChanges();
    await new Promise(fini => setTimeout(fini, 20));      // le premier relevé part au tour suivant
    f.detectChanges();
    const t = (f.nativeElement.textContent as string).replace(/\s+/g, ' ').trim();
    f.destroy();
    return t;
  };

  it('met le tombé et l’attendu côte à côte', async () => {
    const t = await texte({ ...base, ici });
    expect(t).toContain('Bordeaux');
    expect(t).toMatch(/en 24 h\s?30[,.]7 mm/);
    expect(t).toContain('64 mm jusqu\'à 82 à moins de 10 km');
    expect(t).toMatch(/0[,.]4 mm/);
    expect(t).not.toContain('jusqu\'à 3');
    expect(t).not.toContain('incomplet');
    expect(t).toMatch(/Total de l'épisode : 95 mm ?31 mm tombés en 24 h jusqu'à \d\d:00, 64 mm attendus/);
  });

  it('dit indisponible, jamais zéro', async () => {
    const t = await texte({ ...base, ici: { commune: 'Cayenne', tombe: null, attendu: [] } });
    expect(t).toContain('Indisponible : le radar');
    expect(t).not.toContain('Total');
    expect(t).toContain('Indisponible pour votre commune');
    expect(t).not.toContain('0 mm');
  });

  it('ne montre rien sans commune', async () => { expect(await texte({ ...base, ici: null })).toBe(''); });
});
