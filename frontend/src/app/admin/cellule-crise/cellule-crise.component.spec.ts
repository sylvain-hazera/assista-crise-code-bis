import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { CelluleCriseComponent } from './cellule-crise.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { TeamService } from '../../services/team.service';
import { DossierService } from '../../services/dossier.service';

describe('CelluleCriseComponent', () => {
  let component: CelluleCriseComponent;
  let fixture: ComponentFixture<CelluleCriseComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [CelluleCriseComponent],
    }).compileComponents();
    fixture = TestBed.createComponent(CelluleCriseComponent);
    component = fixture.componentInstance;
  });

  it("affecte une offre par l'action dédiée (engagement, invitation, lien de confirmation)", () => {
    const equipes = TestBed.inject(TeamService);
    const equipe = { id: 'eq-1', name: 'Services techniques', assigned_offer_ids: [], member_ids: [] } as any;
    const assigner = spyOn(equipes, 'assignerRessource').and.returnValue(of(equipe));
    const patch = spyOn(equipes, 'patch');
    component.equipes = [{ team: equipe } as any];
    component.equipeOffre = { 'offre-1': 'eq-1' } as any;
    component.affecterOffre({ id: 'offre-1', title: 'Bénévolat' } as any);
    expect(assigner).toHaveBeenCalledWith('eq-1', 'offre-1');
    expect(patch).not.toHaveBeenCalled();
    expect(component.equipeOffre['offre-1']).toBeUndefined();
  });

  it('constitue une équipe à partir des bénévoles cochés (23/11/2026)', () => {
    const equipes = TestBed.inject(TeamService);
    const creer = spyOn(equipes, 'depuisOffres').and.returnValue(of({ id: 'eq-9', name: 'Bénévoles — Rive-de-Gier' } as any));
    spyOn(component as any, 'chargerEquipes');
    component.criseId = 'crise-1';
    component.offresDisponibles = [
      { id: 'b1', title: 'Bras', offer_type_nom: 'Bénévolat', commune: 'Rive-de-Gier' },
      { id: 'b2', title: 'Bras 2', offer_type_nom: 'Bénévolat', commune: 'Rive-de-Gier' },
      { id: 'm1', title: 'Cuve', offer_type_nom: 'Matériel', commune: 'Lorette' },
    ] as any;
    component.seulementBenevoles = true;
    expect(component.offresAffichees.map(o => o.id)).toEqual(['b1', 'b2']);
    component.basculerBenevole(component.offresDisponibles[0]);
    component.basculerBenevole(component.offresDisponibles[1]);
    component.ouvrirEquipeBenevoles();
    expect(component.equipeBenevoles?.nom).toBe('Bénévoles — Rive-de-Gier');
    component.creerEquipeBenevoles();
    expect(creer).toHaveBeenCalledWith(jasmine.objectContaining({ crise: 'crise-1', offres: ['b1', 'b2'] }));
    expect(component.offresDisponibles.map(o => o.id)).toEqual(['m1']);
    expect(component.equipeBenevoles).toBeNull();
  });

  // ── 29/11/2026 : trois postes, tri, « à traiter », retrait sur place ──
  const dossier = (id: string, extra: Partial<any> = {}) => ({ id, numero: id, titre: id, statut: 'EN_ATTENTE_AFFECTATION',
    priorite: 'NORMALE', date_creation: '2026-11-29T10:00:00Z', crise: 'c1', ...extra }) as any;

  it('répartit les dossiers par poste et met l\'urgent puis le plus ancien en tête', () => {
    component.dossiersEnAttente = [
      dossier('recent', { date_creation: '2026-11-29T12:00:00Z' }),
      dossier('ancien', { date_creation: '2026-11-29T08:00:00Z' }),
      dossier('urgent', { priorite: 'URGENTE', date_creation: '2026-11-29T13:00:00Z' }),
      dossier('signalement', { information: 'i1' }),
      dossier('materiel', { besoin_nature: 'MATERIEL' }),
      dossier('transmis', { poste: 'LOGISTIQUE' }),
    ];
    expect(component.demandesSoutien.map(d => d.id)).toEqual(['urgent', 'ancien', 'recent']);
    expect(component.signalementsAEvaluer.map(d => d.id)).toEqual(['signalement']);
    expect(component.demandesMateriel.map(d => d.id).sort()).toEqual(['materiel', 'transmis']);
  });

  it('affiche 30 lignes puis 30 de plus', () => {
    const liste = Array.from({ length: 75 }, (_, i) => dossier('d' + i));
    expect(component.tranche('x', liste).length).toBe(30);
    expect(component.reste('x', liste)).toBe(45);
    component.plus('x');
    expect(component.tranche('x', liste).length).toBe(60);
  });

  it('filtre les pastilles « à traiter » sur mes postes, sauf pour la Coordination', () => {
    const vide = { en_attente: 0, urgents: 0, a_confirmer: 0, actions_en_retard: 0 };
    component.cellule = { a_traiter: { point_du: true, releves_en_attente: 0, postes: {
      COORDINATION: { ...vide, alertes_terrain: 2, urgences: 0 }, SOUTIEN: { ...vide, en_attente: 4, urgents: 1 },
      LOGISTIQUE: { ...vide, en_attente: 3 } } } } as any;
    component.dossiersEnAttente = [dossier('u', { priorite: 'URGENTE' }), dossier('n'), dossier('m', { besoin_nature: 'MATERIEL' })];
    component.postes = { postes: [], mes_postes: ['LOGISTIQUE'], personne: false };
    expect(component.pastilles.map(p => p.cle)).toEqual(['materiel']);
    component.postes = { postes: [], mes_postes: ['COORDINATION'], personne: false };
    expect(component.pastilles.map(p => p.cle)).toEqual(['alertes', 'urgents-soutien', 'soutien', 'materiel', 'point']);
    // Les nombres de dossiers sont ceux des listes affichées, pas ceux du serveur.
    expect(component.pastilles.find(p => p.cle === 'soutien')?.nombre).toBe(2);
    expect(component.badge('SOUTIEN')).toBe(2);
  });

  it('retire sur place un dossier affecté, sans recharger la liste', () => {
    const dossiers = TestBed.inject(DossierService);
    spyOn(dossiers, 'affecterEquipe').and.returnValue(of({ apprentissages: [] } as any));
    const relire = spyOn(dossiers, 'parCrise').and.returnValue(of([]));
    spyOn(component as any, 'chargerCellule');
    component.criseId = 'c1';
    component.dossiersEnAttente = [dossier('a'), dossier('b')];
    component.affecterDossier(component.dossiersEnAttente[0], 'eq-1');
    expect(component.dossiersEnAttente.map(d => d.id)).toEqual(['b']);
    expect(relire).not.toHaveBeenCalled();
  });

  it('ouvre mes postes et replie les autres ; personne en poste : tout ouvert', () => {
    component.criseId = 'c1';
    try { localStorage.removeItem((component as any).cleRepli()); } catch { /* ignore */ }
    (component as any).appliquerPostes({ postes: [], mes_postes: ['SOUTIEN'], personne: false });
    expect(component.panneaux).toEqual({ COORDINATION: false, SOUTIEN: true, LOGISTIQUE: false });
    (component as any).appliquerPostes({ postes: [], mes_postes: [], personne: true });
    expect(component.panneaux).toEqual({ COORDINATION: true, SOUTIEN: true, LOGISTIQUE: true });
  });
});
