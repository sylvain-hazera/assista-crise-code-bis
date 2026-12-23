import { TestBed } from '@angular/core/testing';
import { HttpErrorResponse } from '@angular/common/http';
import { CanActivateFn, UrlTree } from '@angular/router';
import { Observable, firstValueFrom, throwError } from 'rxjs';

import { adminGuard, adminPlateformeGuard, institutionalEffectiveGuard, profilConnuSuffit } from './admin.guard';
import { AuthService } from '../../auth/services/auth.service';
import { fournisseursDeTest } from '../../testing/test-providers';

describe('adminGuard', () => {
  const executeGuard: CanActivateFn = (...guardParameters) => 
      TestBed.runInInjectionContext(() => adminGuard(...guardParameters));

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
  });

  it('should be created', () => {
    expect(executeGuard).toBeTruthy();
  });
});

describe('gardes de l\'administration quand le profil ne peut pas être relu', () => {
  const CLES = ['access_token', 'refresh_token', 'current_user', 'active_environment'];
  let auth: AuthService;

  const passer = (garde: CanActivateFn): Promise<boolean | UrlTree> => {
    const rendu = TestBed.runInInjectionContext(() => garde({} as any, {} as any));
    return firstValueFrom(rendu as Observable<boolean | UrlTree>);
  };
  const echec = (statut: number) => spyOn(auth, 'fetchMe').and.returnValue(throwError(() => new HttpErrorResponse({ status: statut })));

  beforeEach(() => {
    CLES.forEach(c => localStorage.removeItem(c));
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    auth = TestBed.inject(AuthService);
    localStorage.setItem('access_token', 'jeton');
    localStorage.setItem('current_user', JSON.stringify({ id: 'u1', type: 'ADMIN' }));
  });
  afterEach(() => CLES.forEach(c => localStorage.removeItem(c)));

  it('coupure réseau ou serveur en redémarrage : le profil déjà connu décide', async () => {
    echec(0);
    expect(await passer(adminPlateformeGuard)).toBeTrue();
    expect(await passer(institutionalEffectiveGuard)).toBeTrue();
    (auth.fetchMe as jasmine.Spy).and.returnValue(throwError(() => new HttpErrorResponse({ status: 502 })));
    expect(await passer(adminGuard)).toBeTrue();
  });

  it('coupure réseau : celui qui n\'avait pas le droit ne l\'obtient pas pour autant', async () => {
    localStorage.setItem('current_user', JSON.stringify({ id: 'u2', type: 'UTIL_SIMPLE' }));
    echec(0);
    expect((await passer(adminPlateformeGuard)) instanceof UrlTree).toBeTrue();
    expect((await passer(institutionalEffectiveGuard)) instanceof UrlTree).toBeTrue();
  });

  it('un refus du serveur (401, 403) reste un refus', async () => {
    echec(403);
    expect((await passer(adminPlateformeGuard)) instanceof UrlTree).toBeTrue();
    expect(profilConnuSuffit(new HttpErrorResponse({ status: 401 }), auth)).toBeFalse();
    expect(profilConnuSuffit(new HttpErrorResponse({ status: 429 }), auth)).toBeTrue();
  });

  it('sans profil connu, rien ne permet de statuer : refus', () => {
    localStorage.removeItem('current_user');
    expect(profilConnuSuffit(new HttpErrorResponse({ status: 0 }), auth)).toBeFalse();
  });
});
