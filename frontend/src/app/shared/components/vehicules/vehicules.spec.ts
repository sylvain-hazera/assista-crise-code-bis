import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { fournisseursDeTest } from '../../../testing/test-providers';
import { ControleVehiculeComponent } from './controle-vehicule.component';
import { ChecklistEditeurComponent } from './checklist-editeur.component';
import { FormulaireControle } from '../../../services/dispositif.service';

/**
 * Le contrôle avant départ (16/12/2026) : on ne signe qu'après avoir vu chaque point, la
 * quantité est pré-remplie avec ce que le stock croit à bord, et la liste se versionne.
 */
describe('Parc de véhicules', () => {
  let http: HttpTestingController;

  const formulaire = {
    checklist: 'c1', version: 2, signe_nom: 'Jean Équipier',
    vehicule: { id: 'v1', indicatif: 'VPSP 1' },
    points: [
      { id: 'p1', section: 'Cabine', libelle: 'Gilets', type: 'PRESENCE', article: null, quantite_attendue: null, bloquant: false },
      { id: 'p2', section: 'Sac', libelle: 'Compresses', type: 'QUANTITE', article: 'a1', quantite_attendue: 10, bloquant: false, a_bord: 8 },
    ],
  } as unknown as FormulaireControle;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.match(() => true));

  it('le contrôle attend chaque point, puis part signé', () => {
    const c = TestBed.createComponent(ControleVehiculeComponent).componentInstance;
    c.vehiculeId = 'v1';
    c.ngOnChanges();
    http.expectOne(r => r.url.endsWith('/vehicules/v1/formulaire-controle/')).flush(formulaire);
    expect(c.signeNom).toBe('Jean Équipier');
    expect(c.reponses['p2'].quantite).toBe(8);

    c.envoyer();
    http.expectNone(r => r.url.endsWith('/vehicules/v1/controles/'));

    c.choisir(formulaire.points[0], 'ABSENT');
    c.choisir(formulaire.points[1], 'OK');
    let fini: { anomalies: number; bloquantes: number } | null = null;
    c.termine.subscribe(r => fini = r);
    c.envoyer();
    const req = http.expectOne(r => r.url.endsWith('/vehicules/v1/controles/'));
    const donnees = JSON.parse((req.request.body as FormData).get('donnees') as string);
    expect(donnees.signe_nom).toBe('Jean Équipier');
    expect(donnees.reponses).toEqual([
      { point: 'p1', resultat: 'ABSENT', quantite: null, commentaire: '' },
      { point: 'p2', resultat: 'OK', quantite: 8, commentaire: '' },
    ]);
    req.flush({ controle: {}, anomalies: 1, bloquantes: 0 });
    expect(fini).toEqual({ anomalies: 1, bloquantes: 0, recales: [] } as never);
  });

  it('l\'éditeur refuse une quantité sans valeur attendue et enregistre une nouvelle version', () => {
    const e = TestBed.createComponent(ChecklistEditeurComponent).componentInstance;
    e.modele = { id: 'mv1', nom: 'VPSP' } as never;
    e.ngOnChanges();
    http.expectOne(r => r.url.endsWith('/modeles-vehicule/mv1/checklist/'))
      .flush({ modele: 'mv1', version: null, points: [], versions: [], articles: [] });
    e.ajouter();
    e.points[0].libelle = 'Compresses';
    e.points[0].type = 'QUANTITE';
    expect(e.pret).toBeFalse();
    e.points[0].quantite_attendue = 10;
    expect(e.pret).toBeTrue();
    e.enregistrer();
    const req = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/modeles-vehicule/mv1/checklist/'));
    expect(req.request.body.points[0].libelle).toBe('Compresses');
    req.flush({ modele: 'mv1', version: 1, points: [req.request.body.points[0]], versions: [], articles: [] });
    expect(e.checklist?.version).toBe(1);
  });
});
