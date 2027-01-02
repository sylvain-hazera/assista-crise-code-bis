import { ComponentFixture, TestBed } from '@angular/core/testing';

import { DeclareCrisisFormComponent } from './declare-crisis-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { Router } from '@angular/router';
import { Subject, of, throwError } from 'rxjs';
import { CrisisService } from '../../../services/crisis.service';
import { LocationService } from '../../../services/location.service';
import { ImplicationService } from '../../../services/implication.service';

describe('DeclareCrisisFormComponent', () => {
  let component: DeclareCrisisFormComponent;
  let fixture: ComponentFixture<DeclareCrisisFormComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [DeclareCrisisFormComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(DeclareCrisisFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  describe('envoi', () => {
    let service: CrisisService;

    beforeEach(() => {
      service = TestBed.inject(CrisisService);
      component.crisisForm.patchValue({
        eventType: 'INONDATION', title: 'Crue du Gier', description: 'Le Gier déborde au centre-ville.',
      });
      component.selectedAddress = { label: 'Mairie', latitude: 45.5, longitude: 4.6, citycode: '42186', city: 'Rive-de-Gier' } as any;
    });

    it('un second appui pendant l\'envoi ne déclare pas la crise deux fois', () => {
      const reponse = new Subject<any>();
      const creer = spyOn(service, 'create').and.returnValue(reponse);
      component.onSubmit();
      component.onSubmit();
      expect(creer).toHaveBeenCalledTimes(1);
      expect(component.envoiEnCours).toBeTrue();
      expect((creer.calls.mostRecent().args[0] as FormData).get('identifiant_client')).toBeTruthy();
    });

    it('après un échec, le bouton redevient actif et la cause est dite', () => {
      const alerte = spyOn(window, 'alert');
      spyOn(service, 'create').and.returnValue(throwError(() => ({ status: 0 })));
      component.onSubmit();
      expect(component.envoiEnCours).toBeFalse();
      expect(alerte.calls.mostRecent().args[0]).toContain('Pas de réseau');
    });

    it('une mairie déclare pour toute sa commune sans chercher d\'adresse', () => {
      const lieux = TestBed.inject(LocationService);
      spyOn(lieux, 'getCommuneName').and.returnValue(of({ code: '33294', name: 'Morizès', codePostal: '33190' }));
      spyOn(lieux, 'getCommuneCentre').and.returnValue(of({ latitude: 44.61, longitude: -0.1 }));
      const creer = spyOn(service, 'create').and.returnValue(new Subject<any>());
      component.selectedAddress = null;
      component.selectedThemes = ['t1'];
      component.myInstitutions = [{ id: 'i1', nom: 'Mairie - Morizès', commune_code: '33294' } as any];
      component.onInstitutionChange('i1');
      expect(component.lieu).toBe('commune');
      component.onSubmit();
      expect(creer).toHaveBeenCalledTimes(1);
      component.choisirLieu('adresse');
      expect(component.selectedAddress).toBeNull();
    });

    it('un lieu déjà choisi n\'est pas remplacé par la commune', () => {
      const lieux = TestBed.inject(LocationService);
      spyOn(lieux, 'getCommuneName').and.returnValue(of({ code: '33294', name: 'Morizès' }));
      spyOn(lieux, 'getCommuneCentre').and.returnValue(of({ latitude: 44.61, longitude: -0.1 }));
      component.myInstitutions = [{ id: 'i1', nom: 'Mairie', commune_code: '33294' } as any];
      component.onInstitutionChange('i1');
      expect(component.selectedAddress?.label).toBe('Mairie');
      expect(component.lieu).toBe('adresse');
    });

    it('sans thème coché, rien ne part et la cause est affichée', () => {
      const creer = spyOn(service, 'create');
      component.selectedInstitutionId = 'i1';
      component.selectedThemes = [];
      component.onSubmit();
      expect(creer).not.toHaveBeenCalled();
      expect(component.formErrors.join(' ')).toContain('au moins un thème');
    });

    it("n'annonce le succès que si la crise a un responsable", () => {
      spyOn(service, 'create').and.returnValue(of({ id: 'c1' } as any));
      const implications = spyOn(TestBed.inject(ImplicationService), 'create')
        .and.returnValue(throwError(() => ({ status: 400 })));
      const alerte = spyOn(window, 'alert');
      const succes = spyOn(window, 'confirm').and.returnValue(false);
      spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
      component.selectedInstitutionId = 'i1';
      component.selectedThemes = ['t1'];
      component.onSubmit();
      expect(succes).not.toHaveBeenCalled();
      expect(alerte.calls.mostRecent().args[0]).toContain('pas encore de responsable');
      component.envoiEnCours = false;
      implications.and.returnValue(of({} as any));
      component.onSubmit();
      expect(succes).toHaveBeenCalledTimes(1);
    });
  });
});
