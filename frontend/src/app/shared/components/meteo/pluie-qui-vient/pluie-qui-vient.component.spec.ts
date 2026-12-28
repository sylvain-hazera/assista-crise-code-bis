import { TestBed } from '@angular/core/testing';

import { EstimationPluie } from '../../../models/veille.model';
import { PluieQuiVientComponent } from './pluie-qui-vient.component';

describe('PluieQuiVientComponent', () => {
  function texte(estimation: EstimationPluie | null): string {
    const fixture = TestBed.createComponent(PluieQuiVientComponent);
    fixture.componentInstance.estimation = estimation;
    fixture.detectChanges();
    return fixture.nativeElement.textContent.replace(/\s+/g, ' ').trim();
  }
  const jusqua = new Date(2026, 11, 28, 15, 5).toISOString();
  const premiere_pluie = new Date(2026, 11, 28, 14, 35).toISOString();

  it('annonce la bruine et son heure', () => {
    expect(texte({ cumul_mm: 0.04, max_mmh: 0.2, intense_dans_min: null, premiere_pluie, jusqua }))
      .toBe('moins de 0,1 mm dès 14:35');
  });

  it('donne le cumul sous 0,5 mm', () => {
    expect(texte({ cumul_mm: 0.3, max_mmh: 0.8, intense_dans_min: null, premiere_pluie, jusqua })).toMatch(/^0[.,]3 mm dès 14:35$/);
  });

  it('dit jusqu\'à quand il ne pleuvrait pas', () => {
    expect(texte({ cumul_mm: 0, max_mmh: 0, intense_dans_min: null, premiere_pluie: null, jusqua })).toBe('pas de pluie d\'ici 15:05');
  });

  it('ne confond pas l\'absence d\'estimation avec l\'absence de pluie', () => {
    expect(texte(null)).toBe('—');
  });
});
