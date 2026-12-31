import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';

import { AuthService } from '../../auth/services/auth.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import { UserService } from '../../services/user.service';
import { PersonnelComponent } from './personnel.component';

describe('PersonnelComponent', () => {
  let contacts: jasmine.SpyObj<ContactInstitutionService>;
  let users: jasmine.SpyObj<UserService>;

  function creer(params: Record<string, string> = {}) {
    contacts = jasmine.createSpyObj('ContactInstitutionService', ['getForInstitution', 'inviter']);
    contacts.getForInstitution.and.returnValue(of([
      { id: '1', institution: 'i', utilisateur: 'u1', utilisateur_nom: 'Anne', utilisateur_email: 'anne@m.fr', contact_principal: true, actif: true, compte_active: true },
      { id: '2', institution: 'i', utilisateur: 'u2', utilisateur_nom: 'zoe@m.fr', utilisateur_email: 'zoe@m.fr', contact_principal: false, actif: true, compte_active: false },
    ]));
    users = jasmine.createSpyObj('UserService', ['renvoyerActivation']);
    TestBed.configureTestingModule({
      imports: [PersonnelComponent],
      providers: [
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap(params) } } },
        { provide: ContactInstitutionService, useValue: contacts },
        { provide: UserService, useValue: users },
        { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: 'i', institution_nom: 'Mairie' }), getEnvironment: () => 'PROD' } },
      ],
    });
    const f = TestBed.createComponent(PersonnelComponent);
    f.detectChanges();
    return f;
  }

  it('montre en premier les comptes à activer, et relance', () => {
    const f = creer();
    expect(f.componentInstance.personnes[0].utilisateur).toBe('u2');
    users.renvoyerActivation.and.returnValue(of({ message: '' }));
    f.componentInstance.relancer(f.componentInstance.personnes[0]);
    expect(users.renvoyerActivation).toHaveBeenCalledOnceWith('u2');
  });

  it('invite chaque adresse et garde celles qui ont échoué', () => {
    const c = creer().componentInstance;
    contacts.inviter.and.callFake((_i: string, email: string) =>
      email === 'b@m.fr' ? throwError(() => ({ status: 400, error: { error: 'Déjà membre' } })) : of({}));
    c.adresses = 'A@m.fr\nb@m.fr; a@m.fr';
    c.fonction = 'Élu';
    c.inviter();
    expect(contacts.inviter.calls.allArgs()).toEqual([['i', 'a@m.fr', undefined, 'Élu'], ['i', 'b@m.fr', undefined, 'Élu']]);
    expect(c.envois.map(e => e.ok)).toEqual([true, false]);
    expect(c.adresses).toBe('b@m.fr');
  });

  it('bloque une adresse mal écrite', () => {
    const c = creer().componentInstance;
    c.adresses = 'a@m.fr, pas-une-adresse';
    expect(c.peutInviter).toBeFalse();
    c.inviter();
    expect(contacts.inviter).not.toHaveBeenCalled();
  });

  it("accueille celui qui vient de créer son institution", () => {
    expect(creer({ bienvenue: '1' }).nativeElement.textContent).toContain('Invitez maintenant vos collègues');
  });
});
