import { TestBed } from '@angular/core/testing';

import { AuthService } from './auth.service';
import { CollectiviteConsulteeService } from '../../core/collectivite-consultee.service';
import { fournisseursDeTest } from '../../testing/test-providers';

describe('AuthService', () => {
  let service: AuthService;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    service = TestBed.inject(AuthService);
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  describe('zone de formation', () => {
    const cles = ['access_token', 'refresh_token', 'current_user', 'active_environment'];
    beforeEach(() => cles.forEach((c) => localStorage.removeItem(c)));
    afterEach(() => cles.forEach((c) => localStorage.removeItem(c)));

    it('n\'existe pas pour un visiteur sans session, même si le navigateur y était resté', () => {
      localStorage.setItem('active_environment', 'DEMO');
      expect(service.getEnvironment()).toBe('PROD');
    });

    it('n\'existe pas pour un compte à qui elle n\'a pas été ouverte', () => {
      localStorage.setItem('active_environment', 'DEMO');
      localStorage.setItem('access_token', 'jeton');
      localStorage.setItem('current_user', JSON.stringify({ id: 'u1', type: 'AUT_LOCALE' }));
      expect(service.getEnvironment()).toBe('PROD');
    });

    it('vaut pour le compte qui y a accès, et cesse à la déconnexion', () => {
      localStorage.setItem('active_environment', 'DEMO');
      localStorage.setItem('access_token', 'jeton');
      localStorage.setItem('current_user', JSON.stringify({ id: 'u1', type: 'AUT_LOCALE', demo_role: 'AUT_LOCALE' }));
      expect(service.getEnvironment()).toBe('DEMO');
      service.logout();
      expect(localStorage.getItem('active_environment')).toBeNull();
      expect(service.getEnvironment()).toBe('PROD');
    });
  });

  describe('changement de compte dans un autre onglet', () => {
    const compte = (id: string) => JSON.stringify({ id, type: 'AUT_LOCALE', first_name: 'A' });

    it('est un changement : un autre compte, ou plus personne', () => {
      expect(AuthService.compteAChange(compte('u1'), compte('u2'))).toBeTrue();
      expect(AuthService.compteAChange(compte('u1'), null)).toBeTrue();
    });

    it('n\'en est pas un : le même compte dont le profil est réécrit, ou un onglet anonyme', () => {
      expect(AuthService.compteAChange(compte('u1'), JSON.stringify({ id: 'u1', first_name: 'B' }))).toBeFalse();
      expect(AuthService.compteAChange(null, compte('u1'))).toBeFalse();
      expect(AuthService.compteAChange('illisible', compte('u1'))).toBeFalse();
    });
  });

  describe('déconnexion', () => {
    it('oublie la commune consultée : le compte suivant sur ce poste n\'en hérite pas', () => {
      localStorage.setItem('assista.collectivite-consultee', '29026');
      const consultee = TestBed.inject(CollectiviteConsulteeService);
      consultee.choisir('29026');
      service.logout();
      expect(consultee.communeChoisie).toBeNull();
      expect(localStorage.getItem('assista.collectivite-consultee')).toBeNull();
    });
  });
});
