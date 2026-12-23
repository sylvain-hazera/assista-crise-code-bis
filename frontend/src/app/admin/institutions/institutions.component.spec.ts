import { ComponentFixture, TestBed } from '@angular/core/testing';

import { InstitutionsComponent } from './institutions.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { of } from 'rxjs';
import { BrouillonsEnvoiService } from '../../core/brouillons-envoi.service';
import { AuthService } from '../../auth/services/auth.service';

describe('InstitutionsComponent', () => {
  let component: InstitutionsComponent;
  let fixture: ComponentFixture<InstitutionsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [InstitutionsComponent],
      providers: fournisseursDeTest()
    })
    .compileComponents();

    fixture = TestBed.createComponent(InstitutionsComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  // ── 22/12/2026 : les textes réécrits sont ceux de l'institution ouverte ──
  it('relit les modèles de messages à chaque institution ouverte', () => {
    const brouillons = TestBed.inject(BrouillonsEnvoiService);
    spyOn(brouillons, 'catalogue').and.returnValue(of([{ cle: 'convocation', libelle: 'Convocation', sujet_defaut: 'S', corps_defaut: 'C' }] as any));
    const propres = spyOn(brouillons, 'modelesDe').and.callFake((id: string) =>
      of(id === 'mairie-a' ? [{ id: 'm1', institution: 'mairie-a', cle: 'convocation', sujet: 'A', corps: '', actif: true }] as any : []));
    const maj = spyOn(brouillons, 'majModele');
    const creer = spyOn(brouillons, 'creerModele').and.returnValue(of({} as any));

    component.openDetail({ id: 'mairie-a', nom: 'Mairie A' } as any);
    component.ouvrirOngletModeles();
    expect(component.estReecrit('convocation')).toBeTrue();

    component.openDetail({ id: 'mairie-b', nom: 'Mairie B' } as any);
    expect(component.modelesPropres).toEqual([]);
    component.ouvrirOngletModeles();
    expect(propres).toHaveBeenCalledWith('mairie-b');
    expect(component.estReecrit('convocation')).toBeFalse();

    // Enregistrer depuis B crée le modèle de B : il ne modifie pas celui de A.
    component.ouvrirModele(component.catalogue[0]);
    component.modeleSujetSaisi = 'Pour B';
    component.enregistrerModele(component.catalogue[0]);
    expect(maj).not.toHaveBeenCalled();
    expect(creer).toHaveBeenCalledWith(jasmine.objectContaining({ institution: 'mairie-b', sujet: 'Pour B' }));
  });

  it('un non-administrateur ne renvoie ni type, ni commune, ni état en modifiant sa fiche', () => {
    spyOn(TestBed.inject(AuthService), 'isAdminPlateforme').and.returnValue(false);
    const patch = spyOn((component as any).institutionService, 'patch').and.returnValue(of({} as any));
    component.selectedInstitution = { id: 'mairie-a', nom: 'Mairie A' } as any;
    component.modal = 'edit';
    component.institutionForm.patchValue({ nom: 'Mairie A', type: 't1', telephone: '0102030405', commune_code: '42218', actif: true });
    expect(component.champsReserves).toBeTrue();
    component.submitEdit();
    const corps = patch.calls.mostRecent().args[1] as Record<string, unknown>;
    expect(corps['telephone']).toBe('0102030405');
    expect('type' in corps || 'commune_code' in corps || 'actif' in corps).toBeFalse();
  });
});
