import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { CandidaterAssociationComponent } from './candidater-association.component';
import { AuthService } from '../../auth/services/auth.service';
import { environment } from '../../../environments/environment';

describe('CandidaterAssociationComponent', () => {
  const api = environment.apiUrl;

  function creer(jeton: string | null, connecte = true) {
    TestBed.configureTestingModule({
      imports: [CandidaterAssociationComponent],
      providers: [
        provideHttpClient(), provideHttpClientTesting(), provideRouter([]),
        { provide: AuthService, useValue: { isLoggedIn: () => connecte } },
        { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap(jeton ? { invitation: jeton } : {}) } } },
      ],
    });
    const fixture = TestBed.createComponent(CandidaterAssociationComponent);
    fixture.detectChanges();
    return { fixture, c: fixture.componentInstance, http: TestBed.inject(HttpTestingController) };
  }

  it('envoie une candidature à l\'association choisie dans l\'annuaire', () => {
    const { c, http } = creer(null);
    http.expectOne(`${api}/associations/annuaire/`).flush({ departements: [{ code: '42', nom: 'Loire', nombre: 1 }] });
    http.expectOne(`${api}/candidatures-association/`).flush([]);
    c.associationId = 'malte';
    c.message = 'PSE1';
    c.envoyer();
    const req = http.expectOne(r => r.method === 'POST' && r.url === `${api}/candidatures-association/`);
    expect(req.request.body).toEqual({ institution: 'malte', message_candidat: 'PSE1' });
    req.flush({ id: 'c1', institution: 'malte', institution_nom: 'Ordre de Malte - 42', etape: 'DEMANDE' });
    expect(c.succes).toContain('Ordre de Malte - 42');
  });

  it('dépose la candidature par le lien d\'invitation', () => {
    const { c, http } = creer('jeton-abc');
    http.expectOne(r => r.url === `${api}/associations/invitation/`).flush({ association: { id: 'malte', nom: 'Ordre de Malte - 42', commune_nom: 'Saint-Étienne' } });
    http.expectOne(`${api}/associations/annuaire/`).flush({ departements: [] });
    http.expectOne(`${api}/candidatures-association/`).flush([]);
    expect(c.invitation?.nom).toBe('Ordre de Malte - 42');
    c.envoyer();
    const req = http.expectOne(`${api}/candidatures-association/rejoindre/`);
    expect(req.request.body.jeton).toBe('jeton-abc');
  });

  it('sans compte, renvoie vers l\'inscription', () => {
    const { fixture, http } = creer(null, false);
    http.expectOne(`${api}/associations/annuaire/`).flush({ departements: [] });
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Créer mon compte');
  });
});
