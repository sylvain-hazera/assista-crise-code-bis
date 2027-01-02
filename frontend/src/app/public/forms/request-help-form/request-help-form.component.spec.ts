import { ComponentFixture, TestBed } from '@angular/core/testing';

import { RequestHelpFormComponent } from './request-help-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { Router } from '@angular/router';
import { Observable, Subject, defer, of, throwError } from 'rxjs';
import { RequestService } from '../../../services/request.service';

describe('RequestHelpFormComponent', () => {
  let component: RequestHelpFormComponent;
  let fixture: ComponentFixture<RequestHelpFormComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [RequestHelpFormComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(RequestHelpFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  describe('types proposés selon les thèmes à l\'écoute', () => {
    beforeEach(() => {
      component.typesDemandeMap = new Map([
        ['Matériel', 'id-mat'], ['Pompage', 'id-pomp'], ['Manitou', 'id-mani'], ['Transport', 'id-tr'],
      ]);
      component.needTypeOptions = [
        { value: '', label: 'Dropdown' },
        { value: 'Matériel', label: 'Matériel' }, { value: 'Transport', label: 'Transport' },
      ];
      component.childrenByParentType = new Map([
        ['Matériel', [{ value: 'Pompage', label: 'Pompage' }, { value: 'Manitou', label: 'Manitou' }]],
      ]);
    });

    it('propose le parent quand seule une sous-catégorie est à l\'écoute, et seulement elle', () => {
      component.typesDemandeAutorises = ['id-pomp'];
      expect(component.needTypeOptionsFiltrees.map(o => o.value)).toEqual(['Matériel']);
      component.needsType.at(0).setValue('Matériel');
      expect(component.childrenFor(0).map(c => c.value)).toEqual(['Pompage']);
    });

    it('garde toutes les sous-catégories quand le parent est à l\'écoute', () => {
      component.typesDemandeAutorises = ['id-mat'];
      component.needsType.at(0).setValue('Matériel');
      expect(component.childrenFor(0).map(c => c.value)).toEqual(['Pompage', 'Manitou']);
    });

    it('ne propose pas un type sans rien à l\'écoute', () => {
      component.typesDemandeAutorises = ['id-tr'];
      expect(component.needTypeOptionsFiltrees.map(o => o.value)).toEqual(['Transport']);
    });
  });

  describe('envoi', () => {
    let service: RequestService;
    let naviguer: jasmine.Spy;

    function remplir(): void {
      component.typesDemandeMap = new Map([['Transport', 'id-tr'], ['Matériel', 'id-mat']]);
      component.needsType.at(0).setValue('Transport');
      component.onAddressSelected({ label: '12 rue de la Gare', latitude: 45.5, longitude: 4.6, citycode: '42186', city: 'Rive-de-Gier' } as any);
      component.informationForm.setValue({
        lastName: 'Perrin', firstName: 'Jeanne', email: 'jeanne@courriel.exemple', phoneNumber: '0612345678',
      });
    }

    beforeEach(() => {
      service = TestBed.inject(RequestService);
      naviguer = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
      remplir();
    });

    it('un second appui pendant l\'envoi ne crée pas une seconde demande', () => {
      const reponse = new Subject<any>();
      const creer = spyOn(service, 'create').and.returnValue(reponse);
      component.onSubmit();
      expect(component.envoiEnCours).toBeTrue();
      component.onSubmit();
      component.onSubmit();
      expect(creer).toHaveBeenCalledTimes(1);

      reponse.next({ id: 'd1' });
      reponse.complete();
      expect(naviguer).toHaveBeenCalledWith(['/depot-enregistre'], { queryParams: { type: 'demande' } });
    });

    it('joint à chaque besoin un identifiant qui ne change pas d\'un essai à l\'autre', () => {
      const envoyes: string[] = [];
      spyOn(service, 'create').and.callFake((fd: any) => {
        envoyes.push(String(fd.get('identifiant_client')));
        return throwError(() => ({ status: 0 }));
      });
      component.onSubmit();
      component.onSubmit();
      expect(envoyes.length).toBe(2);
      expect(envoyes[0]).toBeTruthy();
      expect(envoyes[1]).toBe(envoyes[0]);
    });

    it('après un échec partiel, ne renvoie que le besoin qui n\'est pas passé', () => {
      component.addNeed();
      component.needsType.at(1).setValue('Matériel');
      const partis: string[] = [];
      let coupure = true;
      spyOn(service, 'create').and.callFake((fd: any): Observable<any> => defer(() => {
        const type = String(fd.get('request_type'));
        partis.push(type);
        return type === 'id-mat' && coupure ? throwError(() => ({ status: 0 })) : of({ id: 'demande-' + type });
      }));

      component.onSubmit();
      expect(partis).toEqual(['id-tr', 'id-mat']);
      expect(component.envoiEnCours).toBeFalse();
      expect(component.erreurEnvoi).toContain('Pas de réseau');
      expect(component.erreurEnvoi).toContain('déjà enregistré');
      expect(naviguer).not.toHaveBeenCalled();

      coupure = false;
      component.onSubmit();
      expect(partis).toEqual(['id-tr', 'id-mat', 'id-mat']);
      expect(component.erreurEnvoi).toBe('');
      expect(naviguer).toHaveBeenCalled();
    });

    it('dit sur l\'écran de confirmation qu\'une photo de la galerie n\'est pas partie', () => {
      const photo = (nom: string) => new File([new Uint8Array(4)], nom, { type: 'image/jpeg' });
      component.onPhotosSelected([photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]);
      spyOn(service, 'create').and.returnValue(of({ id: 'd1', jeton_depot: 'j1' } as any));
      const ajouter = spyOn(service, 'addPhoto').and.callFake((_id: string, _f: File, ordre: number) =>
        ordre === 0 ? throwError(() => ({ status: 0 })) : of(undefined));
      component.onSubmit();
      expect(naviguer).toHaveBeenCalledWith(['/depot-enregistre'],
        { queryParams: { type: 'demande', photos_manquantes: 1 } });
      // Sans compte, chaque photo porte le jeton rendu par la création (31/12/2026).
      expect(ajouter.calls.allArgs().every(args => args[3] === 'j1')).toBeTrue();
    });

    it('explique un serveur indisponible sans parler d\'erreur technique', () => {
      spyOn(service, 'create').and.returnValue(throwError(() => ({ status: 503 })));
      component.onSubmit();
      expect(component.erreurEnvoi).toContain('indisponible');
      expect(component.erreurEnvoi).toContain('112');
    });
  });

  it('demande les coordonnées avant le besoin, et garde le besoin si on revient les corriger', () => {
    const titre = () => fixture.nativeElement.querySelector('.form-title').textContent;
    expect(titre()).toContain('Vos coordonnées');
    component.onContinue();
    expect(component.state).toBe(1);
    expect(component.formErrorsStep1.length).toBe(4);
    component.informationForm.setValue({ lastName: 'Perrin', firstName: 'Jeanne', email: 'j@courriel.exemple', phoneNumber: '0612345678' });
    component.onContinue();
    fixture.detectChanges();
    expect(component.state).toBe(2);
    expect(titre()).toContain('Votre besoin');
    const bloc = fixture.nativeElement.querySelector('app-crise-lieu-theme');
    component.goBack();
    fixture.detectChanges();
    expect(titre()).toContain('Vos coordonnées');
    expect(fixture.nativeElement.querySelector('app-crise-lieu-theme')).toBe(bloc);
  });
});
