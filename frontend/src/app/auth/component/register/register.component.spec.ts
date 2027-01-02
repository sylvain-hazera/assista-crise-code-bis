import { ComponentFixture, TestBed } from '@angular/core/testing';

import { RegisterComponent } from './register.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { throwError } from 'rxjs';
import { AuthService } from '../../services/auth.service';
import { UserRole } from '../../../shared/models/user.model';

describe('RegisterComponent', () => {
  let component: RegisterComponent;
  let fixture: ComponentFixture<RegisterComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [RegisterComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(RegisterComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  /** Le prenom est demande a TOUT LE MONDE depuis le 11/11/2026.
   *
   * Il n'etait requis que pour un particulier, et `toggleFieldsBasedOnUserType` l'effacait et
   * le desactivait pour les comptes institutionnels : un responsable de mairie s'inscrivait
   * donc sous un seul patronyme, dans une plateforme ou l'on se nomme pour se coordonner. */
  describe('prenom et nom', () => {

    it('les deux sont requis des l\'ouverture du formulaire', () => {
      const prenom = component.registerForm.get('firstName')!;
      const nom = component.registerForm.get('lastName')!;
      prenom.setValue('');
      nom.setValue('');
      expect(prenom.hasError('required')).toBeTrue();
      expect(nom.hasError('required')).toBeTrue();
    });

    for (const type of [UserRole.SIMPLE_USER, UserRole.LOCAL_AUTH, UserRole.RESCUE]) {
      it(`reste requis et actif pour un compte ${type}`, () => {
        component.registerForm.get('userType')!.setValue(type);
        const prenom = component.registerForm.get('firstName')!;
        // Ni efface, ni desactive : c'est exactement ce que faisait l'ancien code pour tout
        // type autre que particulier.
        expect(prenom.enabled).toBeTrue();
        prenom.setValue('');
        expect(prenom.hasError('required')).toBeTrue();
      });
    }

    it('changer de type de compte n\'efface pas un prenom deja saisi', () => {
      component.registerForm.get('firstName')!.setValue('Jean');
      component.registerForm.get('userType')!.setValue(UserRole.LOCAL_AUTH);
      expect(component.registerForm.get('firstName')!.value).toBe('Jean');
    });
  });

  it('montre le refus du serveur, qui dit quelle adresse utiliser (02/01/2027)', () => {
    const auth = TestBed.inject(AuthService);
    const inscrire = spyOn(auth, 'register');
    spyOn(auth, 'validateInstitution').and.returnValue(throwError(() => ({
      status: 400, error: { valid: false, message: "Inscrivez-vous avec l'adresse officielle de votre mairie." },
    })));
    spyOnProperty(component.registerForm, 'invalid').and.returnValue(false);
    component.registerForm.patchValue({ userType: UserRole.LOCAL_AUTH });
    component.onSubmit();
    expect(component.errorMessage).toContain('adresse officielle de votre mairie');
    expect(component.isSubmitting).toBeFalse();
    expect(inscrire).not.toHaveBeenCalled();
  });

  /** Secours organisés › AASC (14/12/2026) : l'association se choisit dans l'annuaire, ou s'inscrit. */
  describe('association AASC', () => {
    beforeEach(() => {
      component.registerForm.get('userType')!.setValue(UserRole.RESCUE);
      component.onAascChange(true);
    });

    it('le nom tapé n\'est plus demandé : il vient de l\'annuaire', () => {
      expect(component.registerForm.get('institutionName')!.enabled).toBeFalse();
      expect(component.estAasc).toBeTrue();
    });

    it('refuse l\'envoi sans association choisie ni fiche', () => {
      spyOn(component as any, 'erreurAssociation').and.callThrough();
      expect((component as any).erreurAssociation()).toContain('annuaire');
      component.associationId = 'a1';
      expect((component as any).erreurAssociation()).toBe('');
    });

    it('exige une fiche complète, agrément compris, pour inscrire son association', () => {
      component.inscrireMonAssociation(true);
      component.fiche = { nom: 'Ordre de Malte – Loire', activite: 'Secours', agrement: '', fonction: '' };
      component.choisirCommuneFiche({ code: '42218', name: 'Saint-Étienne', codesPostaux: ['42000'], codePostal: '42000', codeDepartement: '42' } as any);
      expect((component as any).erreurAssociation()).toContain('agrément');
      component.fiche.agrement = 'Types A et B';
      expect((component as any).erreurAssociation()).toBe('');
    });
  });
});
