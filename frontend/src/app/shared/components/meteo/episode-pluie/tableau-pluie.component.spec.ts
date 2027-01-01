import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../../../environments/environment';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { TableauPluieComponent } from './tableau-pluie.component';

describe('Tableau de pluie du terrain et du pilotage (01/01/2027)', () => {
  it('ne lit rien tant qu’il est replié, puis lit le département demandé', async () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    const http = TestBed.inject(HttpTestingController);
    const url = `${environment.apiUrl}/cumuls-pluie/episode/`;
    const fixture = TestBed.createComponent(TableauPluieComponent);
    fixture.componentRef.setInput('departement', '40');
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    await new Promise(fini => setTimeout(fini, 20));
    http.expectNone(r => r.url === url);

    page.querySelector<HTMLButtonElement>('.ouvrir')!.click();
    fixture.detectChanges();
    await new Promise(fini => setTimeout(fini, 20));
    const mm = { tombe_mm: 12, attendu_mm: 30, total_mm: 42 };
    http.expectOne(r => r.url === url && r.params.get('departement') === '40').flush({
      departement: '40', ma_commune: null, departements: [{ code: '40', nom: 'Landes' }],
      debut_prevision: '2027-01-01T15:00:00Z', calcul: '2027-01-01T09:00:00Z', heure_radar: '2027-01-01T15:05:00Z',
      fins: { '24': '2027-01-02T15:00:00Z', '48': '2027-01-03T15:00:00Z' }, radar_depuis: null, passe_48h_complet: true,
      communes: [{ code: '40192', nom: 'Mont-de-Marsan', episodes: { '24': mm, '48': { ...mm, total_mm: 61 } } }] });
    fixture.detectChanges();
    expect(page.querySelector('tbody')!.textContent).toContain('42');
    page.querySelectorAll<HTMLButtonElement>('.periodes button')[1].click();
    fixture.detectChanges();
    expect(page.querySelector('tbody')!.textContent).toContain('61');
    fixture.destroy();
  });
});
