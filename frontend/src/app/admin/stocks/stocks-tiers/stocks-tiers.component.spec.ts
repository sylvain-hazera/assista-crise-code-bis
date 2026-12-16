import { ComponentFixture, TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';

import { StocksTiersComponent } from './stocks-tiers.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { environment } from '../../../../environments/environment';
import { TiersStock } from '../../../shared/models/stock.model';

/** Fournisseurs et partenaires : correction des fiches et mise à l'écart de ceux qui ne servent plus. */
describe('StocksTiersComponent', () => {
  let fixture: ComponentFixture<StocksTiersComponent>;
  let composant: StocksTiersComponent;
  let http: HttpTestingController;
  const api = `${environment.apiUrl}/stocks`;
  const PROTEC = {
    id: 't1', type: 'PROFESSIONNEL', nom: 'Protec SARL', contact: '', email: '', telephone: '', adresse: '', siret: '',
    notes: '', est_fournisseur: true, actif: true,
  } as TiersStock;
  const ANCIEN = { ...PROTEC, id: 't2', nom: 'Ancien fournisseur', actif: false } as TiersStock;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [StocksTiersComponent], providers: fournisseursDeTest() });
    fixture = TestBed.createComponent(StocksTiersComponent);
    composant = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
    http.expectOne(`${api}/tiers/`).flush([PROTEC, ANCIEN]);
    fixture.detectChanges();
  });

  afterEach(() => http.verify());

  it('masque par défaut ceux qui ne sont plus utilisés', () => {
    expect(composant.affiches.map(t => t.id)).toEqual(['t1']);
    expect(composant.inactifs).toBe(1);
    composant.voirInactifs = true;
    expect(composant.affiches.length).toBe(2);
  });

  it('corrige une fiche et la met de côté par PATCH', () => {
    composant.modifier(PROTEC);
    composant.fiche!.telephone = '0102030405';
    composant.fiche!.actif = false;
    composant.enregistrer();

    const envoi = http.expectOne(`${api}/tiers/t1/`);
    expect(envoi.request.method).toBe('PATCH');
    expect(envoi.request.body.telephone).toBe('0102030405');
    expect(envoi.request.body.actif).toBeFalse();
    envoi.flush({ ...PROTEC, telephone: '0102030405', actif: false });

    expect(composant.fiche).toBeNull();
    expect(composant.affiches.length).toBe(0);
    expect(composant.inactifs).toBe(2);
  });
});
