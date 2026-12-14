import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { RappelConventionComponent } from './rappel-convention.component';
import { AuthService } from '../../../../auth/services/auth.service';
import { UserService } from '../../../../services/user.service';

describe('RappelConventionComponent', () => {
  const mairie = { id: 'm1', nom: 'Mairie de Test', version_acceptee: '2026-09-18' };

  function creer(conventions: typeof mairie[]) {
    const auth = { isLoggedIn: () => true, getCurrentUser: () => ({ conventions_a_renouveler: conventions }) };
    const users = jasmine.createSpyObj('UserService', ['accepterConvention']);
    users.accepterConvention.and.returnValue(of({ conventions_a_renouveler: [] }));
    TestBed.configureTestingModule({
      imports: [RappelConventionComponent],
      providers: [provideRouter([]), { provide: AuthService, useValue: auth }, { provide: UserService, useValue: users }],
    });
    const fixture = TestBed.createComponent(RappelConventionComponent);
    fixture.detectChanges();
    return { fixture, users };
  }

  it('ne montre rien quand la convention est à jour', () => {
    const { fixture } = creer([]);
    expect(fixture.nativeElement.querySelector('.rappel')).toBeNull();
  });

  it('propose d\'accepter au nom de la collectivité, puis disparaît', () => {
    const { fixture, users } = creer([mairie]);
    const bouton: HTMLButtonElement = fixture.nativeElement.querySelector('button');
    expect(bouton.textContent).toContain('Mairie de Test');
    bouton.click();
    fixture.detectChanges();
    expect(users.accepterConvention).toHaveBeenCalledWith('m1');
    expect(fixture.nativeElement.querySelector('.rappel')).toBeNull();
  });
});
