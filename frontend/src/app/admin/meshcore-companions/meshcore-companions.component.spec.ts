import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';

import { MeshcoreCompanionsComponent } from './meshcore-companions.component';
import { AuthService } from '../../auth/services/auth.service';
import { environment } from '../../../environments/environment';

const API = environment.apiUrl;

/** Structure d'une passerelle : seule la structure d'une passerelle peut s'en servir pour
 * administrer des répéteurs. Le composant est testé sans ngOnInit (il charge dix listes). */
describe('MeshcoreCompanionsComponent : structure des passerelles', () => {
  let http: HttpTestingController;
  let admin = false;

  beforeEach(() => {
    admin = false;
    TestBed.configureTestingModule({
      imports: [MeshcoreCompanionsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([]),
        { provide: AuthService, useValue: {
          isAdmin: () => admin,
          getCurrentUser: () => ({ id: 'u1', institution_id: 'i-olivier' }),
        } }],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('rattache une passerelle orpheline à ma structure', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const composant = TestBed.createComponent(MeshcoreCompanionsComponent).componentInstance;
    const passerelle: any = { id: 'c7', nom: 'Passerelle Olivier', institution: null };
    composant.rattacherAMaStructure(passerelle);
    const req = http.expectOne(`${API}/compagnons-meshcore/c7/`);
    expect(req.request.method).toBe('PATCH');
    expect(req.request.body).toEqual({ institution: 'i-olivier' });
    req.flush({ institution: 'i-olivier', institution_nom: "Mairie d'Olivier" });
    expect(passerelle.institution_nom).toBe("Mairie d'Olivier");
  });

  it('dit pourquoi le serveur refuse', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const composant = TestBed.createComponent(MeshcoreCompanionsComponent).componentInstance;
    composant.rattacherAMaStructure({ id: 'c8', nom: 'Bureau', institution: null } as any);
    http.expectOne(`${API}/compagnons-meshcore/c8/`).flush(
      { detail: "Vous ne pouvez rattacher une passerelle qu'à votre propre structure." },
      { status: 403, statusText: 'Forbidden' });
    expect(composant.errorMessage).toContain('votre propre structure');
  });

  it('seul un administrateur peut choisir une autre structure', () => {
    const composant = TestBed.createComponent(MeshcoreCompanionsComponent).componentInstance;
    expect(composant.estAdmin).toBeFalse();
    admin = true;
    expect(composant.estAdmin).toBeTrue();
  });
});
