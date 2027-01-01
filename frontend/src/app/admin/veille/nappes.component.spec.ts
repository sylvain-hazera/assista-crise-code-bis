import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { NappesComponent } from './nappes.component';

describe('Niveau des nappes (01/01/2027)', () => {
  const url = `${environment.apiUrl}/nappes/`;
  const ouvrage = (champs: object) => ({ code: 'A', nom: '', commune: 'Lacanau', departement: '33', profondeur_m: 1.35, niveau_ngf_m: 12,
    mesure_le: '2027-01-01T08:00:00Z', montee_24h_cm: 12, montee_7j_cm: null, profondeur_ouvrage_m: 10, nappe_profonde: false,
    latitude: 45, longitude: -1, distance_km: 3, ...champs });

  it('ne se lit qu’à l’ouverture, suit l’étendue et dit ce qui manque', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    const http = TestBed.inject(HttpTestingController);
    const f = TestBed.createComponent(NappesComponent);
    f.componentRef.setInput('emprise', { rayon_km: 30 });
    f.detectChanges();
    http.expectNone(r => r.url === url);
    const page = f.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('.ouvrir')!.click();
    http.expectOne(r => r.url === url && r.params.get('rayon_km') === '30').flush({ source: "Hub'Eau", releve_le: null, perime: false,
      emprise_connue: true, tronque: false, centre: null, rayon_km: 30,
      resultats: [ouvrage({}), ouvrage({ code: 'B', commune: 'Bordeaux', profondeur_m: -2, nappe_profonde: true, profondeur_ouvrage_m: 250 })] });
    f.detectChanges();
    const lignes = [...page.querySelectorAll('tbody tr')].map(l => [...l.querySelectorAll('td')].map(c => c.textContent!.trim()));
    expect(lignes[0].slice(1, 4)).toEqual(['1,35 m de profondeur', '+12 cm', '—']);
    expect(lignes[1][0]).toContain('nappe profonde (250 m)');
    expect(lignes[1][1]).toBe('2,00 m au-dessus du repère');

    f.componentRef.setInput('emprise', { etendue: 'departement' });
    f.detectChanges();
    http.expectOne(r => r.url === url && r.params.get('etendue') === 'departement').flush('', { status: 500, statusText: 'Erreur' });
    f.detectChanges();
    expect(page.querySelector('[role=alert]')).not.toBeNull();
  });
});
