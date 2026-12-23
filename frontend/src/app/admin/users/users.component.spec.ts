import { ComponentFixture, TestBed } from '@angular/core/testing';

import { UsersComponent } from './users.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { of, throwError } from 'rxjs';
import { UserService } from '../../services/user.service';
import { AuthService } from '../../auth/services/auth.service';
import { User, UserRole } from '../../shared/models/user.model';

describe('UsersComponent', () => {
  let component: UsersComponent;
  let fixture: ComponentFixture<UsersComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [UsersComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(UsersComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  const compte = (partiel: Partial<User> = {}): User => ({
    id: 'u9', username: 'agent', email: 'agent@exemple.invalid', first_name: 'Agent', last_name: 'Essai',
    type: UserRole.LOCAL_AUTH, enabled: true, phone_number: null, ...partiel,
  } as unknown as User);

  /** Lit un FormData comme un simple dictionnaire. */
  const champs = (donnees: FormData): Record<string, FormDataEntryValue> => {
    const lus: Record<string, FormDataEntryValue> = {};
    donnees.forEach((valeur, cle) => { lus[cle] = valeur; });
    return lus;
  };

  it('envoie le téléphone saisi, sous le nom que le serveur attend', () => {
    const comptes = TestBed.inject(UserService);
    const creer = spyOn(comptes, 'create').and.returnValue(of(compte()));
    component.openCreateModal();
    component.userForm.patchValue({
      username: 'astreinte', email: 'astreinte@exemple.invalid', first_name: 'Ana', last_name: 'Essai',
      telephone_utilisateur: '06 12 34 56 78',
    });

    component.saveUser();

    expect(champs(creer.calls.mostRecent().args[0] as FormData)['phone_number']).toBe('06 12 34 56 78');
  });

  it('après un refus du serveur, la page n\'est plus figée sur le chargement', () => {
    const comptes = TestBed.inject(UserService);
    spyOn(comptes, 'create').and.returnValue(throwError(() => ({ status: 400, error: { email: ['Adresse déjà prise.'] } })));
    component.openCreateModal();
    component.userForm.patchValue({ username: 'astreinte', email: 'pris@exemple.invalid', first_name: 'Ana', last_name: 'Essai' });

    component.saveUser();

    expect(component.isLoading).toBeFalse();
    expect(component.userForm.get('email')?.errors?.['backend']).toBe('Adresse déjà prise.');
  });

  describe('pour un compte qui n\'est pas l\'administrateur de la plateforme', () => {
    beforeEach(() => {
      const auth = TestBed.inject(AuthService);
      spyOn(auth, 'isAdminPlateforme').and.returnValue(false);
      spyOn(auth, 'getCurrentUser').and.returnValue({ id: 'moi', type: UserRole.LOCAL_AUTH } as unknown as User);
    });

    it('la bascule d\'activation ne part pas et le dit', () => {
      const modifier = spyOn(TestBed.inject(UserService), 'update');
      const cible = compte({ enabled: false });

      component.toggleUserStatus(cible);

      expect(modifier).not.toHaveBeenCalled();
      expect(cible.enabled).toBeFalse();
      expect(component.errorMessage).toContain('administrateur de la plateforme');
    });

    it('une modification n\'envoie ni rôle, ni accès démonstration, ni adresse d\'autrui', () => {
      const modifier = spyOn(TestBed.inject(UserService), 'update').and.returnValue(of(compte()));
      component.openEditModal(compte());
      component.userForm.patchValue({ telephone_utilisateur: '06 12 34 56 78', type: UserRole.ADMIN });

      component.saveUser();

      const envoyes = champs(modifier.calls.mostRecent().args[1] as FormData);
      expect(Object.keys(envoyes).sort()).toEqual(['first_name', 'last_name', 'phone_number']);
    });
  });

  it('l\'administrateur de la plateforme n\'envoie le rôle que s\'il l\'a changé', () => {
    const auth = TestBed.inject(AuthService);
    spyOn(auth, 'isAdminPlateforme').and.returnValue(true);
    const modifier = spyOn(TestBed.inject(UserService), 'update').and.returnValue(of(compte()));

    component.openEditModal(compte());
    component.saveUser();
    expect(Object.keys(champs(modifier.calls.mostRecent().args[1] as FormData))).not.toContain('type');

    component.openEditModal(compte());
    component.userForm.patchValue({ type: UserRole.RESCUE });
    component.saveUser();
    expect(champs(modifier.calls.mostRecent().args[1] as FormData)['type']).toBe(UserRole.RESCUE);
  });
});
