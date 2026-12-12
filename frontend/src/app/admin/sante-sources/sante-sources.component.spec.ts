import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { SanteSourcesComponent, TableauSources } from './sante-sources.component';

describe('SanteSourcesComponent', () => {
  let fixture: ComponentFixture<SanteSourcesComponent>;
  let http: HttpTestingController;

  const tableau: TableauSources = {
    genere_le: '2026-12-12T10:00:00Z',
    compte: { PERIMEE: 1, JAMAIS: 0, ECHEC_RECENT: 0, OK: 1 },
    cle_meteo_france_jours: 400,
    sources: [
      { code: 'VIGILANCE_CRUES', libelle: 'Vigilance crues par tronçon', fournisseur: 'Vigicrues', en_continu: false,
        intervalle_s: 1740, perime_apres_s: 21600, dernier_succes: '2026-12-10T10:00:00Z', dernier_essai: null,
        age_s: 172800, lignes: 0, erreur: 'ConnectTimeout', etat: 'PERIMEE' },
      { code: 'VIGILANCE_METEO', libelle: 'Vigilance météorologique', fournisseur: 'Météo-France', en_continu: false,
        intervalle_s: 540, perime_apres_s: 3600, dernier_succes: '2026-12-12T09:58:00Z', dernier_essai: null,
        age_s: 120, lignes: 12, erreur: '', etat: 'OK' },
    ],
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [SanteSourcesComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    fixture = TestBed.createComponent(SanteSourcesComponent);
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
  });

  afterEach(() => fixture.destroy());

  it('affiche les sources, les périmées en évidence', () => {
    http.expectOne(r => r.url.endsWith('/sante-sources/')).flush(tableau);
    fixture.detectChanges();
    const lignes = fixture.nativeElement.querySelectorAll('tbody tr');
    expect(lignes.length).toBe(2);
    expect(lignes[0].classList).toContain('etat-PERIMEE');
    expect(lignes[0].textContent).toContain('il y a 2 j');
    expect(fixture.componentInstance.aSurveiller).toBe(1);
  });

  it('formate les durées', () => {
    const c = fixture.componentInstance;
    expect(c.duree(30)).toBe('30 s');
    expect(c.duree(600)).toBe('10 min');
    expect(c.duree(11400)).toBe('3 h 10');
    expect(c.duree(null)).toBe('—');
  });
});
