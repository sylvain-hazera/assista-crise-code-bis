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

    it('une tempête se déclare pour des départements, une région ou le pays, sans adresse', () => {
      const departements = [{ code: '33', nom: 'Gironde' }, { code: '40', nom: 'Landes' }, { code: '974', nom: 'La Réunion' }];
      component.territoires = { peut_declarer: true, departements,
                                regions: [{ code: '75', nom: 'Nouvelle-Aquitaine', departements: ['33', '40'] }] };
      const creer = spyOn(service, 'create').and.returnValue(new Subject<any>());
      component.choisirLieu('departements');
      component.onSubmit();
      expect(creer).not.toHaveBeenCalled();
      expect(component.formErrors.join()).toContain('au moins un département');
      fixture.detectChanges();
      const liste: HTMLSelectElement = fixture.nativeElement.querySelector('#ajoutTerritoire');
      liste.value = '33';
      liste.dispatchEvent(new Event('change'));
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector('.territoires-choisis').textContent).toContain('Gironde');
      component.onSubmit();
      const envoi = creer.calls.mostRecent().args[0] as FormData;
      expect(envoi.get('zone_departements')).toBe('["33"]');
      expect(envoi.get('location')).toBeNull();

      component.choisirLieu('regions');
      component.ajouterTerritoire('75');
      expect(component.departementsDeLaCrise).toEqual(['33', '40']);
      component.choisirLieu('pays');
      expect(component.departementsDeLaCrise).toEqual(['33', '40', '974']);
      component.outreMer = false;
      expect(component.departementsDeLaCrise).toEqual(['33', '40']);
    });

    it('une mairie ne se voit pas proposer le pays', () => {
      spyOn(service, 'territoires').and.returnValue(of({ peut_declarer: false, departements: [], regions: [] }));
      component.ngOnInit();
      expect(component.territoires).toBeNull();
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

    it('une crise ouverte alentour se rejoint, au lieu d\'en créer une seconde', () => {
      const crise = (id: string, plus = {}, situation = {}) => ({ id, name: 'Tempête Éric', type_display: 'Inondation', commune: 'Morizès',
        start_date: '2027-01-02T06:00:00Z', nb_communes: 1, ...plus, situation: { impliquee: false, acteur: null, dans_la_zone: false, ...situation } });
      spyOn(service, 'candidatures').and.returnValue(of({ institution: { id: 'i2', nom: 'Mairie', publique: true }, aides: [],
        crises: [crise('c1'), crise('essai', { essai: true }), crise('loin', {}, { loin: true })] } as any));
      component.selectedInstitutionId = 'i2';
      component.besoins = [{ id: 't1', nom: 'Pompage' } as any, { id: 't2', nom: 'Transport' } as any];
      component.selectedThemes = ['t1'];   // « Transport » décoché
      (component as any).chargerCrisesOuvertes();
      expect(component.crisesOuvertes.map(c => c.id)).toEqual(['c1']);
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector('form')).toBeNull();
      const creer = spyOn(service, 'create');
      const impliquer = spyOn(TestBed.inject(ImplicationService), 'create').and.returnValue(of({} as any));
      const aller = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
      component.rejoindre(component.crisesOuvertes[0]);
      expect(creer).not.toHaveBeenCalled();
      expect(impliquer.calls.mostRecent().args[0] as any).toEqual(jasmine.objectContaining({ crise: 'c1', institution: 'i2', type_implication: 'ACTEUR', themes: ['t1'] }));
      expect(aller).toHaveBeenCalledWith(['/admin/crises', 'c1', 'demarrage']);
      component.autreEvenement = true;
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector('form')).not.toBeNull();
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
