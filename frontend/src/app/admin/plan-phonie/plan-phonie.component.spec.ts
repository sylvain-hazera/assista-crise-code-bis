import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';

import { PlanPhonieComponent } from './plan-phonie.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { PlanPhonie } from '../../services/phonie.service';

/**
 * Plan de canaux phonie (13/12/2026). Ce qui compte : la cellule passe par sa propre route (elle
 * n'est pas une équipe), une équipe par le PATCH de l'équipe, et un code n'est jamais envoyé
 * sans canal.
 */
describe('PlanPhonieComponent', () => {
  let composant: PlanPhonieComponent;
  let http: HttpTestingController;
  const api = environment.apiUrl;

  const vide = { pmr446: null, cb: null, libelle: '', detaille: '', avertissements: [] };
  const PLAN: PlanPhonie = {
    institutions: [{ id: 'i1', nom: 'Mairie' }],
    institution: { id: 'i1', nom: 'Mairie', commune_code: '40243' },
    peut_modifier: true,
    cellule: { ...vide },
    equipes: [{ ...vide, id: 't1', nom: 'Guidage', indicatif: 'GUID', couleur: '#000', peut_modifier: true }],
    conflits: [],
    tables: { pmr446: [{ canal: 1, frequence_mhz: 446.00625 }], ctcss: [], cb: [], modulations: [] },
  };

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()], imports: [PlanPhonieComponent] });
    composant = TestBed.createComponent(PlanPhonieComponent).componentInstance;
    http = TestBed.inject(HttpTestingController);
    composant.ngOnInit();
    http.expectOne(`${api}/phonie/plan/`).flush(PLAN);
  });

  afterEach(() => {
    http.match(() => true);
    http.verify();
  });

  it('met la cellule en tête, puis les équipes', () => {
    expect(composant.lignes.map(l => l.nom)).toEqual(['Cellule de crise', 'Guidage']);
    expect(composant.sansCanal).toBe(2);
  });

  it('enregistre la cellule par sa route, sans code quand il n’y a pas de canal', () => {
    const cellule = composant.lignes[0];
    cellule.code = 7;
    composant.enregistrer(cellule);
    const r = http.expectOne(`${api}/phonie/plan/cellule/`);
    expect(r.request.method).toBe('PATCH');
    expect(r.request.body).toEqual(jasmine.objectContaining({ institution: 'i1', phonie_pmr446_canal: null, phonie_pmr446_code: 0 }));
  });

  it("enregistre une équipe par le PATCH de l'équipe", () => {
    const equipe = composant.lignes[1];
    equipe.pmr = 5; equipe.code = 12; equipe.cb = 22;
    composant.enregistrer(equipe);
    const r = http.expectOne(`${api}/teams/t1/`);
    expect(r.request.method).toBe('PATCH');
    expect(r.request.body).toEqual({ phonie_pmr446_canal: 5, phonie_pmr446_code: 12, phonie_cb_canal: 22, phonie_cb_modulation: 'FM' });
  });

  it('propose les canaux manquants pour l’institution affichée', () => {
    composant.proposer();
    const r = http.expectOne(`${api}/phonie/plan/proposer/`);
    expect(r.request.body).toEqual({ institution: 'i1' });
  });
});
