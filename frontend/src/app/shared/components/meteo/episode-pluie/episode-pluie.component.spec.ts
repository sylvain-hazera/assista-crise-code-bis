import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../../../environments/environment';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { EpisodePluie } from '../../../models/veille.model';
import { EpisodePluieComponent } from './episode-pluie.component';

const url = `${environment.apiUrl}/cumuls-pluie/episode/`;
const v = (tombe_mm: number | null, attendu_mm: number | null) =>
  ({ tombe_mm, attendu_mm, total_mm: tombe_mm === null || attendu_mm === null ? null : tombe_mm + attendu_mm });
const episode = (champs: Partial<EpisodePluie> = {}): EpisodePluie => ({
  departement: '33', ma_commune: '33063', departements: [{ code: '33', nom: 'Gironde' }, { code: '40', nom: 'Landes' }],
  debut_prevision: '2027-01-01T15:00:00Z', calcul: '2027-01-01T09:00:00Z', heure_radar: '2027-01-01T15:05:00Z',
  fins: { '24': '2027-01-02T15:00:00Z', '48': '2027-01-03T15:00:00Z' }, radar_depuis: '2026-12-31T15:00:00Z', passe_48h_complet: false,
  communes: [
    { code: '33063', nom: 'Bordeaux', episodes: { '24': v(39, 48), '48': v(41, 60) } },
    { code: '33001', nom: 'Peu touchée', episodes: { '24': v(5, 10), '48': v(5, 300) } },
    { code: '33251', nom: 'Louchats', episodes: { '24': v(36, 141), '48': v(36, 150) } },
  ], ...champs });

describe('Épisode pluvieux par commune (01/01/2027)', () => {
  let http: HttpTestingController;
  /** La première lecture part au tour suivant (pollWhileVisible). */
  const auTourSuivant = () => new Promise(fini => setTimeout(fini, 20));
  async function creer(duree: '24' | '48', e = episode()) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(EpisodePluieComponent);
    fixture.componentRef.setInput('duree', duree);
    fixture.detectChanges();
    await auTourSuivant();
    http.expectOne(url).flush(e);
    fixture.detectChanges();
    return fixture;
  }
  const noms = (page: HTMLElement) => [...page.querySelectorAll('tbody tr')].map(r => r.querySelector('td')!.textContent!.trim());

  it('sa commune d’abord, puis les totaux du plus fort au plus faible', async () => {
    const fixture = await creer('24');
    const page = fixture.nativeElement as HTMLElement;
    expect(noms(page)).toEqual(["Bordeaux (33) (commune de l'institution)", 'Louchats (33)', 'Peu touchée (33)']);
    expect([...page.querySelectorAll('tbody tr:nth-child(2) td')].map(c => c.textContent!.trim())).toEqual(['Louchats (33)', '36', '141', '177']);
    expect(page.textContent).not.toContain('incomplètes');
    fixture.componentRef.setInput('duree', '48');
    fixture.detectChanges();
    expect(noms(page)[1]).toBe('Peu touchée (33)');
    expect(page.textContent).toContain('48 heures passées sont incomplètes');
    fixture.destroy();
  });

  it('ce qui manque est dit indisponible, sans total', async () => {
    const fixture = await creer('24', episode({ heure_radar: null, communes: [
      { code: '33251', nom: 'Louchats', episodes: { '24': v(null, 141), '48': v(null, null) } }] }));
    const page = fixture.nativeElement as HTMLElement;
    expect([...page.querySelectorAll('tbody td')].map(c => c.textContent!.trim())).toEqual(['Louchats (33)', 'indisponible', '141', 'indisponible']);
    expect(page.querySelector('.attention')!.textContent).toContain('radar ne répond plus');
    fixture.destroy();
  });

  it('changer de département relit le tableau', async () => {
    const fixture = await creer('24');
    fixture.componentInstance.changer('40');
    await auTourSuivant();
    http.expectOne(r => r.url === url && r.params.get('departement') === '40').flush(episode({ departement: '40' }));
    expect(fixture.componentInstance.episode!.departement).toBe('40');
    fixture.destroy();
  });
});
