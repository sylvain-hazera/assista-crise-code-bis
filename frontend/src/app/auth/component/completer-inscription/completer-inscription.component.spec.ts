import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { CompleterInscriptionComponent } from './completer-inscription.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { UserService } from '../../../services/user.service';
import { InstitutionTypeService } from '../../../services/institution-type.service';
import { RoleOperationnelService } from '../../../services/role-operationnel.service';

describe('CompleterInscriptionComponent — commune de la mairie', () => {
  it('propose de choisir la commune quand l\'inscription ne l\'a pas donnée, et l\'exige', () => {
    TestBed.configureTestingModule({ imports: [CompleterInscriptionComponent], providers: fournisseursDeTest() });
    spyOn(TestBed.inject(RoleOperationnelService), 'getAll').and.returnValue(of([]));
    spyOn(TestBed.inject(InstitutionTypeService), 'getAll').and.returnValue(of([{ id: 't1', code: 'mairie', libelle: 'Mairie' }] as any));
    const users = TestBed.inject(UserService);
    spyOn(users, 'institutionSuggestion').and.returnValue(of({
      institution: null, convention_requise: false, pending_institution_name: 'Mairie X',
      pending_commune_name: 'Saugnac-et-Muret', pending_commune_code: '' } as any));
    const creer = spyOn(users, 'creerMonInstitution').and.returnValue(of({} as any));
    const vue = TestBed.createComponent(CompleterInscriptionComponent);
    vue.detectChanges();
    const c = vue.componentInstance;
    c.creationForm.patchValue({ type: 't1', role_code: 'RESPONSABLE', convention_acceptee: true });
    vue.detectChanges();
    expect(vue.nativeElement.querySelector('app-tag-search-input')).not.toBeNull();
    c.creer();
    expect(creer).not.toHaveBeenCalled();
    expect(c.errorMessage).toContain('commune');

    c.choisirCommune({ code: '40295', name: 'Saugnac-et-Muret' } as any);
    c.creer();
    expect(creer).toHaveBeenCalledWith(jasmine.objectContaining({ commune_code: '40295' }));
  });

  it('affiche la demande en attente quand la mairie est déjà inscrite', () => {
    TestBed.configureTestingModule({ imports: [CompleterInscriptionComponent], providers: fournisseursDeTest() });
    spyOn(TestBed.inject(RoleOperationnelService), 'getAll').and.returnValue(of([]));
    spyOn(TestBed.inject(InstitutionTypeService), 'getAll').and.returnValue(of([]));
    spyOn(TestBed.inject(UserService), 'institutionSuggestion').and.returnValue(of({
      institution: null, convention_requise: false, rattachement_en_attente: true, pending_institution_name: 'Mairie X',
      pending_commune_name: null, pending_commune_code: null }));
    const vue = TestBed.createComponent(CompleterInscriptionComponent);
    vue.detectChanges();
    expect(vue.nativeElement.textContent).toContain('Votre demande est transmise');
    expect(vue.nativeElement.querySelector('form')).toBeNull();
  });
});
