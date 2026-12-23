import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Subject, of } from 'rxjs';

import { CelluleCriseComponent } from './cellule-crise.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { TeamService } from '../../services/team.service';
import { DossierService } from '../../services/dossier.service';
import { MobilisationService } from '../../services/mobilisation.service';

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

  // ── 16/12/2026 : les équipes d'une association acceptée, comme les siennes ──
  it("envoie une équipe de renfort à un point, avec ou sans titre de mission", () => {
    const mobilisations = TestBed.inject(MobilisationService);
    const envoyer = spyOn(mobilisations, 'envoyer').and.returnValue(of({}));
    spyOn(component, 'chargerRenforts');
    const renfort = { id: 'm1', equipes: [{ id: 't1', membres: ['u1', 'u2'] }] } as any;
    component.pointChoisi['t1'] = 'p1';
    component.envoyerRenfort(renfort, 't1');
    expect(envoyer).toHaveBeenCalledWith('m1', 't1', '', 'p1');
    envoyer.calls.reset();
    component.envoyerRenfort(renfort, 't1');
    expect(envoyer).not.toHaveBeenCalled();
  });

  it("loge une équipe de renfort : le choix du logement porte sur tous ses membres", () => {
    component.logerRenfort(['u1', 'u2']);
    expect(component.logementPour).toEqual(['u1', 'u2']);
    component.logementAffecte();
    expect(component.logementPour).toEqual([]);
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

  // ── 30/11/2026 : Coordination repliable, affectations détaillées, nouvelle équipe ──
  it('les blocs de la Coordination se replient, gardent leur bulle et rouvrent depuis la pastille', () => {
    component.criseId = 'c1';
    component.panneaux = { COORDINATION: true, SOUTIEN: false, LOGISTIQUE: false };
    component.equipes = [{ team: { id: 'eq-1', name: 'Alpha' } } as any];
    component.dossiersEnAttente = [dossier('ac', { equipe: 'eq-1', equipe_nom: 'Alpha', latitude: 45.5, longitude: 4.5 }),
                                   dossier('sig', { information: 'i1' })];
    component.messagesUrgents = [{ event_id: 'm1', equipe_nom: 'Alpha', expediteur_nom: 'Léa', horodatage: '2026-11-30T10:00:00Z', texte: 'Mur fissuré' } as any];
    (component as any).sousBlocsReplies = new Set<string>();
    fixture.detectChanges();
    const el: HTMLElement = fixture.nativeElement;
    const titres = Array.from(el.querySelectorAll('h3.sous-bloc')).map(h => h.textContent!.replace(/\s+/g, ' ').trim());
    expect(titres[0]).toContain('Messages urgents');           // les urgences en tête
    expect(titres[1]).toContain('Affectations à confirmer');
    expect(titres[1]).toContain('1');                           // la bulle du restant
    expect(el.textContent).toContain('Mur fissuré');

    component.basculerSousBloc('urgences');
    fixture.detectChanges();
    expect(el.textContent).not.toContain('Mur fissuré');
    expect(el.querySelector('#bloc-urgences .bulle')?.textContent?.trim()).toBe('1');
    component.allerA({ cle: 'urgences' } as any);
    expect(component.sousBlocOuvert('urgences')).toBeTrue();
  });

  it('une affectation à confirmer se déplie comme un signalement : détail, carte, autre équipe', () => {
    component.criseId = 'c1';
    component.panneaux = { COORDINATION: true, SOUTIEN: false, LOGISTIQUE: false };
    component.equipes = [{ team: { id: 'eq-1', name: 'Alpha' } } as any, { team: { id: 'eq-2', name: 'Bravo' } } as any];
    component.dossiersEnAttente = [dossier('ac', { equipe: 'eq-1', equipe_nom: 'Alpha', latitude: 45.5, longitude: 4.5,
                                                   description_origine: 'Cave inondée, deux personnes âgées' })];
    (component as any).sousBlocsReplies = new Set<string>();
    fixture.detectChanges();
    const bloc = () => fixture.nativeElement.querySelector('#bloc-a-confirmer')!.nextElementSibling as HTMLElement;
    const ligne = fixture.nativeElement.querySelector('#bloc-a-confirmer ~ table .ligne-fiche') as HTMLElement;
    expect(ligne.querySelector('.affecter-suggere')?.textContent).toContain('Confirmer Alpha');
    expect(Array.from(ligne.querySelectorAll('.autre-equipe option')).map(o => o.textContent)).toContain('Bravo');
    (ligne.querySelector('.cellule-titre') as HTMLElement).click();
    fixture.detectChanges();
    expect(component.estOuvert('a-confirmer:ac')).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Cave inondée, deux personnes âgées');
    expect(fixture.nativeElement.querySelector('.ligne-apercu app-minimap')).not.toBeNull();
    expect(bloc()).toBeTruthy();
  });

  it('crée une équipe vide, puis une sous-équipe rattachée à son équipe de tête', () => {
    const equipes = TestBed.inject(TeamService);
    const creer = spyOn(equipes, 'depuisOffres').and.returnValue(of({ id: 'eq-9', name: 'Alpha — binôme 1' } as any));
    const rattacher = spyOn(equipes, 'rattacherEquipe').and.returnValue(of({ id: 'eq-1' } as any));
    spyOn(component as any, 'chargerEquipes');
    component.criseId = 'crise-1';
    const alpha = { id: 'eq-1', name: 'Alpha', color: '#ff0000' } as any;
    component.equipes = [{ team: alpha } as any];
    component.selectionBenevoles.add('b1');                     // une sélection en cours n'est pas emportée
    component.ouvrirNouvelleEquipe(alpha);
    expect(component.equipeBenevoles).toEqual(jasmine.objectContaining({ parente: 'eq-1', avecBenevoles: false, couleur: '#ff0000' }));
    component.equipeBenevoles!.nom = 'Alpha — binôme 1';
    component.creerEquipeBenevoles();
    expect(creer).toHaveBeenCalledWith(jasmine.objectContaining({ crise: 'crise-1', offres: [], sans_benevoles: true }));
    expect(rattacher).toHaveBeenCalledWith('eq-1', 'eq-9');
    expect(component.selectionBenevoles.has('b1')).toBeTrue();
    expect(component.equipeBenevoles).toBeNull();
  });

  // ── 22/12/2026 : sélection et réponses d'une autre crise ──
  it("au rafraîchissement, une demande prise ailleurs sort de la sélection et n'est pas réaffectée", () => {
    const dossiers = TestBed.inject(DossierService);
    spyOn(dossiers, 'parCrise').and.returnValue(of([dossier('a')]));
    const masse = spyOn(dossiers, 'affecterEquipeBulk').and.returnValue(of({ affectes: 1, dossiers: [], apprentissages: [] }));
    spyOn(component as any, 'chargerCellule');
    spyOn(component as any, 'chargerCoordination');
    spyOn(component, 'chargerRenforts');
    component.criseId = 'c1';
    component.dossiersEnAttente = [dossier('a'), dossier('b')];
    component.selection = new Set(['a', 'b']);
    component.rafraichir();
    expect(component.dossiersEnAttente.map(d => d.id)).toEqual(['a']);
    expect([...component.selection]).toEqual(['a']);
    // Même cochée par un autre chemin, une demande absente de l'écran ne part pas.
    component.selection.add('b');
    component.equipeLot = 'eq-1';
    component.affecterSelection();
    expect(masse).toHaveBeenCalledWith(['a'], 'eq-1', true);
  });

  it("ignore la réponse d'une crise quittée entre-temps", () => {
    const dossiers = TestBed.inject(DossierService);
    const reponse = new Subject<any[]>();
    spyOn(dossiers, 'parCrise').and.returnValue(reponse.asObservable());
    spyOn(component as any, 'chargerCellule');
    spyOn(component as any, 'chargerCoordination');
    spyOn(component, 'chargerRenforts');
    component.criseId = 'crise-a';
    component.dossiersEnAttente = [dossier('a')];
    component.rafraichir();
    component.criseId = 'crise-b';
    component.dossiersEnAttente = [dossier('b')];
    reponse.next([dossier('a'), dossier('a2')]);
    expect(component.dossiersEnAttente.map(d => d.id)).toEqual(['b']);
    expect(component.nouveauxEnAttente).toEqual([]);
  });

  it('le rafraîchissement relit aussi la coordination et les renforts', () => {
    spyOn(TestBed.inject(DossierService), 'parCrise').and.returnValue(of([]));
    spyOn(component as any, 'chargerCellule');
    const coordination = spyOn(component as any, 'chargerCoordination');
    const renforts = spyOn(component, 'chargerRenforts');
    component.criseId = 'c1';
    component.rafraichir();
    expect(coordination).toHaveBeenCalled();
    expect(renforts).toHaveBeenCalled();
  });
});
