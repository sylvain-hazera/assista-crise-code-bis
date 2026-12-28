import { TestBed } from '@angular/core/testing';

import { PluieAuPoint } from '../../../models/veille.model';
import { PluieAuPointComponent } from './pluie-au-point.component';

describe('PluieAuPointComponent', () => {
  const a = (h: number, m: number) => new Date(2026, 11, 28, h, m).toISOString();
  function texte(p: Partial<PluieAuPoint>): string {
    const fixture = TestBed.createComponent(PluieAuPointComponent);
    fixture.componentInstance.pluie = { latitude: 44.84, longitude: -0.58, radar: null, meteo_france: null, ...p };
    fixture.detectChanges();
    return fixture.nativeElement.textContent.replace(/\s+/g, ' ').trim();
  }

  it('donne les deux réponses, séparées', () => {
    const t = texte({
      radar: { heure: a(14, 5), intensite_mmh: 0, en_cours: false,
               estimation: { cumul_mm: 0.3, max_mmh: 0.8, premiere_pluie: a(14, 35), jusqua: a(15, 5) } },
      meteo_france: { calcul: a(14, 0), premiere_pluie: a(14, 45), jusqua: a(17, 0) },
    });
    expect(t).toContain("Radar (nos estimations) : pluie faible à partir de 14:35, 0,3 mm d'ici 15:05");
    expect(t).toContain('Prévision Météo-France : pluie prévue vers 14:45');
    expect(t).toContain('Image de 14:05 · calcul de 14:00');
  });

  it('dit jusqu\'à quand il ne pleuvrait pas', () => {
    const t = texte({
      radar: { heure: a(14, 5), intensite_mmh: 0, en_cours: false,
               estimation: { cumul_mm: 0, max_mmh: 0, premiere_pluie: null, jusqua: a(15, 5) } },
      meteo_france: { calcul: a(14, 0), premiere_pluie: null, jusqua: a(17, 0) },
    });
    expect(t).toContain("pas de pluie d'ici 15:05");
    expect(t).toContain("pas de pluie prévue d'ici 17:00");
  });

  it('signale la pluie en cours', () => {
    expect(texte({ radar: { heure: a(14, 5), intensite_mmh: 5, en_cours: true,
      estimation: { cumul_mm: 0.04, max_mmh: 5, premiere_pluie: a(14, 10), jusqua: a(15, 5) } } }))
      .toContain("pluie en cours, moins de 0,1 mm d'ici 15:05");
  });

  it('dit indisponible, jamais « pas de pluie »', () => {
    const t = texte({});
    expect(t.match(/indisponible à cet endroit/g)?.length).toBe(2);
    expect(t).not.toContain('pas de pluie');
  });
});
