import { ComponentFixture, TestBed } from '@angular/core/testing';

import { OtherDeclarationFormComponent } from './other-declaration-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { AuthService } from '../../../auth/services/auth.service';
import { Router } from '@angular/router';
import { Subject, throwError } from 'rxjs';
import { DeclarationSecuriteService } from '../../../services/declaration-securite.service';

describe('OtherDeclarationFormComponent', () => {
  let component: OtherDeclarationFormComponent;
  let fixture: ComponentFixture<OtherDeclarationFormComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [OtherDeclarationFormComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(OtherDeclarationFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('préremplit les coordonnées de la personne connectée', () => {
    const auth = TestBed.inject(AuthService);
    spyOn(auth, 'getCurrentUser').and.returnValue({
      last_name: 'Perrin', first_name: 'Jeanne', email: 'jeanne@courriel.exemple', phone_number: '0612345678',
    } as any);
    component.initForm();
    expect(component.otherInformationForm.value.lastName).toBe('Perrin');
    expect(component.otherInformationForm.value.email).toBe('jeanne@courriel.exemple');
    expect(component.declareSafeForm.value.firstName).toBe('Jeanne');
  });

  it('ne redemande pas l\'adresse quand le lieu est choisi en haut', () => {
    const lieu = { label: '12 Rue de la République', latitude: 45.5, longitude: 4.6, citycode: '42186' } as any;
    component.onLieuSelectionneOther(lieu);
    expect(component.lieuChoisiEnHaut).toBeTrue();
    expect(component.hasLocationForOther()).toBeTrue();
    component.onLieuSelectionneOther(null);
    expect(component.lieuChoisiEnHaut).toBeFalse();
  });

  describe('« je suis en sécurité » : envoi', () => {
    let service: DeclarationSecuriteService;
    let naviguer: jasmine.Spy;

    beforeEach(() => {
      service = TestBed.inject(DeclarationSecuriteService);
      naviguer = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
      component.declareSafeForm.patchValue({
        crisisId: 'crise-1', lastName: 'Perrin', firstName: 'Jeanne',
        phoneNumber: '0612345678', email: 'jeanne@courriel.exemple',
      });
    });

    it('un second appui pendant l\'envoi ne crée pas une seconde déclaration', () => {
      const reponse = new Subject<any>();
      const creer = spyOn(service, 'create').and.returnValue(reponse);
      component.onSubmit();
      component.onSubmit();
      expect(creer).toHaveBeenCalledTimes(1);
      expect(component.envoiEnCours).toBeTrue();
      reponse.next({ id: 'd1' });
      expect(naviguer).toHaveBeenCalledWith(['/depot-enregistre'], { queryParams: { type: 'securite' } });
    });

    it('sans réseau, le dit, garde la saisie et renvoie le même identifiant au nouvel essai', () => {
      const identifiants: string[] = [];
      spyOn(service, 'create').and.callFake((corps: any) => {
        identifiants.push(corps.identifiant_client);
        return throwError(() => ({ status: 0 }));
      });
      component.onSubmit();
      expect(component.envoiEnCours).toBeFalse();
      expect(component.erreurEnvoi).toContain('Pas de réseau');
      expect(component.erreurEnvoi).toContain('112');
      expect(component.declareSafeForm.value.lastName).toBe('Perrin');
      component.onSubmit();
      expect(identifiants.length).toBe(2);
      expect(identifiants[0]).toBeTruthy();
      expect(identifiants[1]).toBe(identifiants[0]);
      expect(naviguer).not.toHaveBeenCalled();
    });

    it('garde le motif du serveur quand il en donne un', () => {
      spyOn(service, 'create').and.returnValue(throwError(() => ({ status: 400, error: { crise: ['Cette crise est close.'] } })));
      component.onSubmit();
      expect(component.erreurEnvoi).toBe('Cette crise est close.');
    });
  });

  it('réduit une photo lourde au lieu de la refuser', async () => {
    const reduite = new File([new Uint8Array(100)], 'cave.jpg', { type: 'image/jpeg' });
    component.alleger = jasmine.createSpy('alleger').and.resolveTo(reduite);
    const lourde = new File([new Uint8Array(6 * 1024 * 1024)], 'cave.jpg', { type: 'image/jpeg' });
    await component.onFileSelected({ target: { files: [lourde] } } as unknown as Event);
    expect(component.selectedFile).toBe(reduite);
  });
});
