import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { EtendueInterventionComponent } from './etendue-intervention.component';
import { environment } from '../../../../../environments/environment';

describe('EtendueInterventionComponent', () => {
  const url = `${environment.apiUrl}/associations/a1/echelon/`;
  const reponse = (echelon: string, rayon: number | null) => ({
    institution: 'a1', nom: 'Ordre de Malte - 42', echelon, rayon_km: rayon, rayon_min_km: 1, rayon_max_km: 500,
    modifiable: true, concernee: true,
    echelons: [
      { code: 'COMMUNE', libelle: 'Commune du siège', territoire: 'Saint-Étienne' },
      { code: 'RAYON', libelle: 'Rayon autour du siège', territoire: rayon ? `${rayon} km autour de Saint-Étienne` : '' },
      { code: 'DEPARTEMENT', libelle: 'Département', territoire: 'Loire' },
    ],
  });

  function creer() {
    TestBed.configureTestingModule({
      imports: [EtendueInterventionComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(EtendueInterventionComponent);
    const http = TestBed.inject(HttpTestingController);
    fixture.componentInstance.institution = 'a1';
    fixture.componentInstance.ngOnChanges();
    return { fixture, http, c: fixture.componentInstance };
  }

  it('envoie le rayon choisi et refuse un rayon hors bornes', () => {
    const { fixture, http, c } = creer();
    http.expectOne(url).flush(reponse('COMMUNE', null));
    fixture.detectChanges();
    c.choisir('RAYON');
    http.expectNone(url);                       // pas encore de distance : rien d'envoyé
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).querySelector('.rayon input')).not.toBeNull();
    c.rayonKm = 900;
    c.enregistrer();
    expect(c.erreur).toContain('entre 1 et 500');
    c.rayonKm = 30;
    c.enregistrer();
    const req = http.expectOne(url);
    expect(req.request.method).toBe('PUT');
    expect(req.request.body).toEqual({ echelon: 'RAYON', rayon_km: 30 });
    req.flush(reponse('RAYON', 30));
    expect(c.choix).toBe('RAYON');
    expect(c.message).toContain('enregistrée');
  });

  it('enregistre aussitôt un échelon fixe', () => {
    const { http, c } = creer();
    http.expectOne(url).flush(reponse('RAYON', 20));
    c.choisir('DEPARTEMENT');
    expect(http.expectOne(url).request.body).toEqual({ echelon: 'DEPARTEMENT' });
  });
});
