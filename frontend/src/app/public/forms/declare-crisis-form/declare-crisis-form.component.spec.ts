import { ComponentFixture, TestBed } from '@angular/core/testing';

import { DeclareCrisisFormComponent } from './declare-crisis-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { Subject, throwError } from 'rxjs';
import { CrisisService } from '../../../services/crisis.service';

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
  });
});
