import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { PilotageDecisionsComponent } from './pilotage-decisions.component';
import { PilotageService } from '../pilotage.service';
import { AuthService } from '../../auth/services/auth.service';
import { fournisseursDeTest } from '../../testing/test-providers';

describe('PilotageDecisionsComponent', () => {
  it('enregistre une décision et ses actions, puis change l’état d’une action', () => {
    TestBed.configureTestingModule({
      imports: [PilotageDecisionsComponent],
      providers: [...fournisseursDeTest(), provideHttpClientTesting(),
                  { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: null }) } }],
    });
    TestBed.inject(PilotageService).choisir('c1');
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PilotageDecisionsComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/cellule/decisions/')).flush([]);
    http.expectOne(r => r.url.endsWith('/cellule/actions/')).flush([]);
    http.expectOne(r => r.url.endsWith('/cellule/releves/')).flush([]);
    const c = fixture.componentInstance;
    c.texte = 'Évacuer la rue des Saules';
    c.ajouterAction();
    c.nouvelles[0].intitule = 'Ouvrir le gymnase';
    c.nouvelles[0].responsable_libre = 'Services techniques';
    c.decider();
    const req = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/cellule/decisions/'));
    expect(req.request.body).toEqual(jasmine.objectContaining({ crise: 'c1', texte: 'Évacuer la rue des Saules' }));
    expect(req.request.body.actions[0]).toEqual(jasmine.objectContaining({ intitule: 'Ouvrir le gymnase', responsable_libre: 'Services techniques' }));
    const action = { id: 'a1', crise: 'c1', decision: 'd1', intitule: 'Ouvrir le gymnase', responsable: null, responsable_nom: 'Services techniques',
                     responsable_libre: 'Services techniques', equipe: null, equipe_nom: null, echeance: null, statut: 'A_FAIRE' as const,
                     statut_libelle: 'À faire', faite_le: null, commentaire: '', en_retard: false };
    req.flush({ id: 'd1', crise: 'c1', texte: 'Évacuer la rue des Saules', auteur_nom: 'X', decidee_le: '2026-11-23T10:00:00Z', actions: [action] });
    http.expectOne(r => r.url.endsWith('/cellule/actions/')).flush([action]);
    expect(c.decisions.length).toBe(1);
    c.changerStatut(c.actions[0], 'FAIT');
    http.expectOne(r => r.method === 'PATCH' && r.url.endsWith('/cellule/actions/a1/')).flush({ ...action, statut: 'FAIT', faite_le: '2026-11-23T11:00:00Z' });
    expect(c.actions[0].statut).toBe('FAIT');
    http.verify();
  });

  it('diffuse un compte rendu à sections avec les décisions de la réunion (29/11/2026)', () => {
    TestBed.configureTestingModule({
      imports: [PilotageDecisionsComponent],
      providers: [...fournisseursDeTest(), provideHttpClientTesting(),
                  { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: null }) } }],
    });
    TestBed.inject(PilotageService).choisir('c1');
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PilotageDecisionsComponent);
    fixture.detectChanges();
    http.match(() => true).forEach(r => r.flush([]));
    const c = fixture.componentInstance;
    c.sections.situation = 'Eau à 1,20 m';
    c.sections.besoins = 'Deux pompes';
    c.basculerDecisionDuPoint('d1');
    c.diffuserPoint();
    const req = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/cellule/points/'));
    expect(req.request.body).toEqual(jasmine.objectContaining({ crise: 'c1', situation: 'Eau à 1,20 m', besoins: 'Deux pompes', decisions: ['d1'] }));
  });

  it('au changement de crise, rien de la crise quittée ne reste ni ne part sous la nouvelle (22/12/2026)', () => {
    TestBed.configureTestingModule({
      imports: [PilotageDecisionsComponent],
      providers: [...fournisseursDeTest(), provideHttpClientTesting(),
                  { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: null }), isLoggedIn: () => true } }],
    });
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PilotageDecisionsComponent);
    fixture.detectChanges();
    const c = fixture.componentInstance;
    c.changerOnglet('points');
    const deLaCrise = (crise: string, fin: string) => http.expectOne(r => r.url.endsWith(fin) && r.params.get('crise') === crise);
    deLaCrise('c1', '/cellule/decisions/').flush([{ id: 'd1', crise: 'c1', texte: 'Évacuer', point: null, actions: [] }]);
    deLaCrise('c1', '/cellule/points/apercu/').flush({ chiffres: { dossiers_ouverts: 12, dossiers_urgents: 3 }, accueil: { presents: 40 } });
    deLaCrise('c1', '/cellule/points/').flush({ cadence_h: 2, prochain: null, du: false, points: [] });
    deLaCrise('c1', '/cellule/comptes-rendus/destinataires/').flush([{ id: 'p1', nom: 'Préfecture A', categorie: 'PREFECTURE' }]);
    expect(c.sections.bilan).toContain('12 dossiers ouverts dont 3 urgents');
    c.basculerDecisionDuPoint('d1');
    // Une lecture de c1 encore en route au moment du changement de crise.
    c.changerOnglet('alerte');
    const frDeC1 = deLaCrise('c1', '/cellule/fr-alert/apercu/');
    c.changerOnglet('points');
    http.match(() => true).forEach(r => { if (!r.cancelled && r !== frDeC1) r.flush([]); });

    pilotage.choisir('c2');
    fixture.detectChanges();
    // Avant toute réponse pour c2 : plus rien de c1, ni lu ni prérempli.
    expect(c.sections.bilan).toBe('');
    expect(c.decisions).toEqual([]);
    expect(c.decisionsDuPoint.size).toBe(0);
    expect(c.destinataires).toEqual([]);
    expect(c.cadence).toBeNull();
    // La réponse tardive de c1 est ignorée.
    frDeC1.flush({ type_evenement: 'inondation', commune: 'Commune A', prefecture: [], demandeur: 'Maire de A', limites: { SMS: 160, DIFFUSION_CELLULAIRE: 600 } });
    expect(c.fr).toBeNull();
    // L'onglet ouvert est relu pour c2, et prérempli avec ses chiffres à elle.
    deLaCrise('c2', '/cellule/decisions/').flush([]);
    deLaCrise('c2', '/cellule/points/apercu/').flush({ chiffres: { dossiers_ouverts: 2, dossiers_urgents: 0 } });
    expect(c.sections.bilan).toContain('2 dossiers ouverts dont 0 urgents');
    expect(c.sections.bilan).not.toContain('40 personnes');
    http.match(() => true);
  });

  it('un second toucher sur « Diffuser » n’envoie pas un second compte rendu (22/12/2026)', () => {
    TestBed.configureTestingModule({
      imports: [PilotageDecisionsComponent],
      providers: [...fournisseursDeTest(), provideHttpClientTesting(),
                  { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: null }), isLoggedIn: () => true } }],
    });
    TestBed.inject(PilotageService).choisir('c1');
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PilotageDecisionsComponent);
    fixture.detectChanges();
    http.match(() => true).forEach(r => r.flush([]));
    const c = fixture.componentInstance;
    c.sections.situation = 'Eau à 1,20 m';
    c.diffuserPoint();
    c.diffuserPoint();
    expect(c.occupe('point')).toBeTrue();
    const envois = http.match(r => r.method === 'POST' && r.url.endsWith('/cellule/points/'));
    expect(envois.length).toBe(1);
    envois[0].flush({ id: 'p1', numero: 4 });
    expect(c.occupe('point')).toBeFalse();
    expect(c.message).toContain('n° 4');
    expect(c.sections.situation).toBe('');

    // Un envoi refusé libère le bouton et dit pourquoi.
    c.nouveauJalon = 'Digue surveillée';
    c.ajouterJalon();
    c.ajouterJalon();
    const jalons = http.match(r => r.method === 'POST' && r.url.endsWith('/cellule/chronologie/'));
    expect(jalons.length).toBe(1);
    jalons[0].flush('', { status: 502, statusText: 'Bad Gateway' });
    expect(c.occupe('jalon')).toBeFalse();
    expect(c.erreur).toContain('indisponible');
    expect(c.nouveauJalon).toBe('Digue surveillée');
    http.match(() => true);
  });

  it('trie le tableau de suivi par priorité puis échéance', () => {
    TestBed.configureTestingModule({
      imports: [PilotageDecisionsComponent],
      providers: [...fournisseursDeTest(), provideHttpClientTesting(),
                  { provide: AuthService, useValue: { getCurrentUser: () => ({ institution_id: null }) } }],
    });
    const c = TestBed.createComponent(PilotageDecisionsComponent).componentInstance;
    c.actions = [
      { id: 'a', priorite: 'P3', statut: 'A_FAIRE', echeance: null },
      { id: 'b', priorite: 'P1', statut: 'A_FAIRE', echeance: '2026-11-29T15:00:00Z' },
      { id: 'c', priorite: 'P1', statut: 'A_FAIRE', echeance: '2026-11-29T12:00:00Z' },
      { id: 'd', priorite: 'P1', statut: 'FAIT', echeance: null },
    ] as any;
    expect(c.actionsTriees.map(a => a.id)).toEqual(['c', 'b', 'a', 'd']);
  });
});
