import { Component, OnDestroy, OnInit, ViewChild, effect, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Subscription, forkJoin, of } from 'rxjs';
import { catchError } from 'rxjs/operators';

import { CrisisService } from '../../services/crisis.service';
import { Crisis } from '../../shared/models/crisis.model';
import { CelluleCriseService } from '../../services/cellule-crise.service';
import { ATraiter, CelluleCrise, MessageUrgent, PosteCellule } from '../../shared/models/cellule-crise.model';
import { TeamService } from '../../services/team.service';
import { Team, MatrixMessage, teamDisplayName } from '../../shared/models/team.model';
import { Apprentissage, DossierService } from '../../services/dossier.service';
import { AffectationCompetenceService } from '../../services/affectation-competence.service';
import { AffectationCompetence } from '../../shared/models/affectation-competence.model';
import { Dossier } from '../../shared/models/dossier.model';
import { RessourceMobilisee } from '../../shared/models/ressource-mobilisee.model';
import { OfferService } from '../../services/offer.service';
import { Offer } from '../../shared/models/offer.model';
import { DisponibiliteOffreService } from '../../services/disponibilite-offre.service';
import { DisponibiliteOffre } from '../../shared/models/disponibilite-offre.model';
import { ImplicationService } from '../../services/implication.service';
import { ImplicationInstitution } from '../../shared/models/implication.model';
import { JournalCollectiviteService } from '../../services/journal-collectivite.service';
import { JournalCollectivite, NouvelleEntree } from '../../shared/models/journal-collectivite.model';
import { FiltreMainCourante, filDeLaCellule, radioPublique } from '../../shared/utils/main-courante';
import { AuthService } from '../../auth/services/auth.service';
import { MinimapComponent } from '../../shared/components/common/minimap/minimap.component';
import { MatrixSalonChatComponent } from '../teams/matrix-salon-chat/matrix-salon-chat.component';
import { dureeDepuis } from '../../shared/utils/duree.util';
import { AVEC_COORDONNEES } from '../../services/coordonnees';
import { RequestService } from '../../services/request.service';
import { InformationService } from '../../services/information.service';
import { ZoneAcceptationModalComponent } from '../../shared/components/common/zone-acceptation-modal/zone-acceptation-modal.component';
import { SaisieMainCouranteComponent } from '../../shared/components/common/saisie-main-courante/saisie-main-courante.component';
import { ActionCellule, CellulePilotageService, EtatCellule, EtatPostes, StatutAction } from '../../services/cellule-pilotage.service';
import { PilotageService } from '../../pilotage/pilotage.service';
import { MobilisationService, MoyensMobilises } from '../../services/mobilisation.service';
import { PointOperationnelService } from '../../services/point-operationnel.service';
import { BesoinsMoyensService, TableauMoyens } from '../../services/besoins-moyens.service';
import { MoyensATrouverComponent } from './moyens-a-trouver/moyens-a-trouver.component';
import { LogementPickerModalComponent } from '../../shared/components/common/logement-picker-modal/logement-picker-modal.component';

/** Code couleur et libellés de la page Signalements (reporting.component.scss). */
export type GenreFiche = 'demande' | 'signalement' | 'offre';

type OngletLogistique = 'equipes' | 'renforts' | 'besoins' | 'materiel' | 'offres' | 'disponibilites' | 'retours';

interface EquipeAvecResume {
  team: Team;
  nbPersonnes: number;
  materielParType: { label: string; total: number }[];
}

/** Une pastille de la barre « À traiter maintenant ». */
interface Pastille { cle: string; libelle: string; nombre: number; etat: 'critique' | 'attention' | 'info'; poste: PosteCellule; }

const EN_ATTENTE = ['EN_ATTENTE_AFFECTATION', 'EN_ATTENTE_DISTRIBUTION'];
const TRANCHE = 30;
const RAFRAICHISSEMENT_MS = 60_000;

/**
 * Page « Cellule de crise » (29/11/2026, refondue à la demande de Sylvain : « rendre fluide et
 * efficace » la coordination, sur trois acteurs). Trois postes nommés comme les cellules du
 * guide PCS 2024 (annexe 7) : Coordination (le responsable des actions communales), Soutien des
 * populations, Logistique et moyens. Chacun peut être tenu par une ou plusieurs personnes, et une
 * personne peut tenir les trois : « Je tiens ce poste » ouvre son panneau, replie les autres.
 * Personne ne tient de poste : tout reste ouvert, comme pour une cellule d'une seule personne.
 *
 * Un seul appel pour la tête de page (compteurs par poste, mêmes règles que les listes), un seul
 * pour les dossiers de la crise (filtrés côté serveur), un seul pour les messages urgents. Sous
 * 720 px, les lignes deviennent des cartes avec « Affecter à <équipe suggérée> » en un geste.
 * Dans /pilotage, la crise est celle de la barre du haut.
 */
@Component({
  selector: 'app-cellule-crise',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, LogementPickerModalComponent, MinimapComponent, MatrixSalonChatComponent, ZoneAcceptationModalComponent,
            SaisieMainCouranteComponent, MoyensATrouverComponent],
  templateUrl: './cellule-crise.component.html',
  styleUrl: './cellule-crise.component.scss',
})
export class CelluleCriseComponent implements OnInit, OnDestroy {
  dureeDepuis = dureeDepuis;
  teamDisplayName = teamDisplayName;

  private readonly pilotage = inject(PilotageService);
  private readonly cellulePilotage = inject(CellulePilotageService);
  private readonly router = inject(Router);
  private readonly mobilisationService = inject(MobilisationService);
  private readonly pointService = inject(PointOperationnelService);

  private readonly besoinsService = inject(BesoinsMoyensService);

  // ── Moyens à trouver (01/01/2027) : ce que les équipes ont déclaré manquant ──
  moyens: TableauMoyens | null = null;

  get nombreBesoins(): number { return (this.moyens?.groupes ?? []).reduce((n, g) => n + g.besoins.length, 0); }
  get equipesAConfier(): { id: string; nom: string }[] { return this.equipes.map(e => ({ id: e.team.id!, nom: teamDisplayName(e.team) })); }

  chargerMoyens(): void {
    const crise = this.criseId;
    if (!crise) return;
    this.besoinsService.tableau(crise).pipe(catchError(() => of(null)))
      .subscribe(m => { if (crise === this.criseId && m) this.moyens = m; });
  }

  // ── Renforts d'associations (15/12/2026) ──
  /** Ce que les associations acceptées chez moi ont mis à disposition : équipes (avec leur
   * matériel lié) et matériel à affecter. Backend : core/mobilisations.py. */
  renforts: MoyensMobilises[] = [];
  pointsCrise: { id: string; nom: string }[] = [];
  accueilChoisi: Record<string, string> = {};
  missionSaisie: Record<string, string> = {};
  pointChoisi: Record<string, string> = {};
  /** Loger une équipe de renfort : les mêmes logements que pour les autres intervenants. */
  logementPour: string[] = [];
  cibleMateriel: Record<string, string> = {};
  messageRenforts = '';

  get nombreEquipesRenfort(): number { return this.renforts.reduce((n, r) => n + r.equipes.length, 0); }

  /** Les équipes de la crise qui peuvent accueillir un renfort : pas celles des associations. */
  equipesAccueil(renfort: MoyensMobilises): { id: string; nom: string }[] {
    const siennes = new Set(renfort.equipes.map(e => e.id));
    return this.equipes.map(e => e.team).filter(t => !siennes.has(t.id!) && !this.renforts.some(r => r.equipes.some(e => e.id === t.id)))
      .map(t => ({ id: t.id!, nom: t.name }));
  }

  chargerRenforts(): void {
    if (!this.criseId) return;
    const crise = this.criseId;
    this.mobilisationService.pool(crise).pipe(catchError(() => of([] as MoyensMobilises[])))
      .subscribe(r => { if (crise === this.criseId) this.renforts = r; });
    this.pointService.getByCrise(crise).pipe(catchError(() => of([])))
      .subscribe(pts => { if (crise === this.criseId) this.pointsCrise = pts.map(p => ({ id: p.id!, nom: p.nom })); });
  }

  private gesteRenfort(appel: ReturnType<MobilisationService['detacher']>, ok: string): void {
    this.messageRenforts = '';
    appel.subscribe({
      next: () => { this.messageRenforts = ok; this.chargerRenforts(); },
      error: e => this.messageRenforts = e?.error?.error || e?.error?.detail || "L'opération n'a pas abouti.",
    });
  }

  rattacherRenfort(r: MoyensMobilises, equipe: string): void {
    const accueil = this.accueilChoisi[equipe];
    if (accueil) this.gesteRenfort(this.mobilisationService.rattacher(r.id, equipe, accueil), 'Équipe rattachée en renfort.');
  }

  detacherRenfort(r: MoyensMobilises, equipe: string): void {
    this.gesteRenfort(this.mobilisationService.detacher(r.id, equipe), 'Équipe de nouveau séparée.');
  }

  envoyerRenfort(r: MoyensMobilises, equipe: string): void {
    const titre = (this.missionSaisie[equipe] || '').trim();
    const point = this.pointChoisi[equipe] || null;
    if (!titre && !point) return;
    this.gesteRenfort(this.mobilisationService.envoyer(r.id, equipe, titre, point),
      point ? 'Équipe envoyée au point.' : 'Mission donnée.');
    this.missionSaisie[equipe] = '';
    this.pointChoisi[equipe] = '';
  }

  logerRenfort(membres: string[]): void { this.logementPour = membres; }

  logementAffecte(): void {
    this.logementPour = [];
    this.messageRenforts = 'Logement affecté à l\'équipe.';
  }

  affecterMaterielRenfort(r: MoyensMobilises, ligne: string): void {
    const cible = this.cibleMateriel[ligne];
    if (!cible) return;
    const [genre, id] = cible.split(':');
    this.gesteRenfort(this.mobilisationService.affecterMateriel(r.id, ligne, genre === 'p' ? { point: id } : { equipe: id }),
      'Matériel affecté.');
  }
  /** Dans /pilotage, la crise vient de la barre du haut : pas de second menu. */
  readonly dansPilotage = (this.router.url || '').startsWith('/pilotage');

  @ViewChild(SaisieMainCouranteComponent) saisie?: SaisieMainCouranteComponent;

  crises: Crisis[] = [];
  criseId = '';
  cellule: CelluleCrise | null = null;
  chargementCellule = false;
  /** Le refus du serveur quand l'institution n'intervient pas sur la crise choisie. */
  erreurCellule = '';

  // --- Barre « Messages » de la cellule ---
  messagesOuvert = false;
  /** Blocs repliés à la main (urgences, affectations à confirmer, signalements…), retenus par
   * personne : ouverts par défaut, pour que rien n'échappe à qui arrive dans la cellule. */
  sousBlocsReplies = new Set<string>();
  messagesUrgents: MessageUrgent[] = [];

  // --- Posture et postes ---
  etat: EtatCellule | null = null;
  postes: EtatPostes | null = null;
  readonly POSTES: { code: PosteCellule; libelle: string; icone: string }[] = [
    { code: 'COORDINATION', libelle: 'Coordination (RAC)', icone: 'hub' },
    { code: 'SOUTIEN', libelle: 'Soutien des populations', icone: 'groups' },
    { code: 'LOGISTIQUE', libelle: 'Logistique et moyens', icone: 'inventory_2' },
  ];
  panneaux: Record<PosteCellule, boolean> = { COORDINATION: true, SOUTIEN: true, LOGISTIQUE: true };

  // --- Logistique ---
  ongletLogistique: OngletLogistique = 'equipes';
  equipes: EquipeAvecResume[] = [];
  equipesDepliees = new Set<string>();
  dossiersParEquipe: Record<string, Dossier[]> = {};
  offresDisponibles: Offer[] = [];
  seulementBenevoles = false;
  selectionBenevoles = new Set<string>();
  /** Création d'équipe depuis la cellule : à partir des bénévoles cochés, ou vide (« Nouvelle
   * équipe », 30/11/2026), éventuellement rattachée à une équipe comme sous-équipe. */
  equipeBenevoles: { nom: string; couleur: string; description: string; parente: string; avecBenevoles: boolean } | null = null;
  creationEquipeEnCours = false;
  disponibilites: DisponibiliteOffre[] = [];
  retoursExternes: Offer[] = [];

  // --- Dossiers de la crise, une seule lecture, répartis par poste ---
  dossiersEnAttente: Dossier[] = [];
  private tousLesDossiers: Dossier[] | null = null;
  nouveauxEnAttente: Dossier[] = [];
  chargementRessource = false;
  categoriesExclues = new Set<string>();
  affichees: Record<string, number> = {};

  // --- Affectation qui « apprend » (22/10/2026, apprendre_affectation côté backend) ---
  affectationsCrise: AffectationCompetence[] = [];
  equipeChoisie: Record<string, string> = {};
  selection = new Set<string>();
  equipeLot = '';
  filtreCategorie = '';
  affectationEnCours = false;
  toast: { texte: string; annuler?: () => void } | null = null;

  apercus = new Set<string>();
  photos: Record<string, string> = {};
  equipeOffre: Record<string, string> = {};
  private toastTimer?: ReturnType<typeof setTimeout>;

  // --- Coordination ---
  implicationsEnAttente: ImplicationInstitution[] = [];
  journal: JournalCollectivite[] = [];
  journalComplet = false;
  ecritureJournal = false;
  actionsCellule: ActionCellule[] = [];

  private cleStorage = '';
  private minuterie?: ReturnType<typeof setInterval>;
  private readonly surVisibilite = () => { if (document.visibilityState === 'visible') this.rafraichir(); };

  constructor(
    private crisisService: CrisisService,
    private celluleCriseService: CelluleCriseService,
    private teamService: TeamService,
    private dossierService: DossierService,
    private offerService: OfferService,
    private disponibiliteOffreService: DisponibiliteOffreService,
    private implicationService: ImplicationService,
    private journalService: JournalCollectiviteService,
    private affectationCompetenceService: AffectationCompetenceService,
    private requestService: RequestService,
    private informationService: InformationService,
    public authService: AuthService,
    private route: ActivatedRoute,
  ) {
    if (this.dansPilotage) {
      effect(() => {
        const id = this.pilotage.criseId();
        if (id && id !== this.criseId) { this.criseId = id; this.onCriseChange(); }
      });
    }
  }

  ngOnInit(): void {
    const userId = this.authService.getCurrentUser()?.id || 'anonyme';
    this.cleStorage = `cellule-crise-postes-${userId}`;
    try {
      const exclues = localStorage.getItem(`${this.cleStorage}-exclusions`);
      if (exclues) this.categoriesExclues = new Set(JSON.parse(exclues));
      const replis = localStorage.getItem(`${this.cleStorage}-sous-blocs`);
      if (replis) this.sousBlocsReplies = new Set(JSON.parse(replis));
    } catch { /* stockage indisponible : rien d'exclu, tout ouvert */ }

    if (!this.dansPilotage) {
      // La situation de l'institution sur chaque crise : sans elle, l'écran s'ouvre comme avant.
      const situations = this.crisisService.candidatures().pipe(catchError(() => of(null)));
      forkJoin({ crises: this.crisisService.getAll(), situations }).subscribe({
        next: ({ crises, situations }) => {
          this.crises = crises.filter(c => c.is_open !== false);
          if (this.crises.length > 0 && !this.criseId) {
            // `?crise=` : on arrive d'un dispositif qu'on vient d'activer, ou d'un lien.
            const demandee = this.route.snapshot.queryParamMap.get('crise');
            // À défaut, celle où l'on intervient, avant celle d'une autre collectivité.
            const miennes = new Set((situations?.crises ?? [])
              .filter(c => c.situation.acteur === 'VALIDEE' || c.situation.dans_la_zone).map(c => c.id));
            this.criseId = (this.crises.find(c => c.id === demandee)
              ?? this.crises.find(c => miennes.has(c.id)) ?? this.crises[0]).id;
            this.onCriseChange();
          }
        },
        error: () => {},
      });
    }
    this.minuterie = setInterval(() => { if (document.visibilityState === 'visible') this.rafraichir(); }, RAFRAICHISSEMENT_MS);
    document.addEventListener('visibilitychange', this.surVisibilite);
  }

  ngOnDestroy(): void {
    if (this.toastTimer) clearTimeout(this.toastTimer);
    if (this.minuterie) clearInterval(this.minuterie);
    document.removeEventListener('visibilitychange', this.surVisibilite);
    Object.values(this.photos).forEach(url => URL.revokeObjectURL(url));
  }

  // ── Chargement ──────────────────────────────────────────────────────
  onCriseChange(): void {
    if (!this.criseId) return;
    // Rien de la crise quittée ne reste à l'écran (22/12/2026) : si la nouvelle refuse l'accès,
    // les compteurs et le fil de l'ancienne restaient sous son titre, et le message écrit
    // partait dans l'ancienne.
    this.cellule = null;
    this.erreurCellule = '';
    this.messagesUrgents = [];
    this.moyens = null;
    this.dossiersEnAttente = [];
    this.tousLesDossiers = null;
    this.dossiersParEquipe = {};
    this.nouveauxEnAttente = [];
    this.affichees = {};
    this.selection.clear();
    this.chargerCellule();
    this.chargerPostesEtEtat();
    this.chargerEquipes();
    this.chargerDossiers();
    this.chargerLogistique();
    this.chargerCoordination();
    this.chargerRenforts();
    this.chargerMoyens();
  }

  /** Toutes les 60 s quand la page est visible : les compteurs, et les nouvelles arrivées
   * annoncées sans bouger la liste sous le doigt. La main courante, les institutions à valider
   * et les renforts sont relus aussi : l'écran reste ouvert des heures, à trois postes. */
  rafraichir(): void {
    if (!this.criseId || this.affectationEnCours) return;
    this.chargerCellule();
    this.chargerCoordination();
    this.chargerRenforts();
    this.chargerMoyens();
    const crise = this.criseId;
    this.dossierService.parCrise(crise, EN_ATTENTE).subscribe({
      next: (dossiers) => {
        if (crise !== this.criseId) return;       // réponse d'une crise quittée entre-temps
        const connus = new Set(this.dossiersEnAttente.map(d => d.id));
        const encore = new Set(dossiers.map(d => d.id));
        // Ce qui n'attend plus disparaît tout de suite ; ce qui arrive attend qu'on l'affiche.
        this.dossiersEnAttente = this.dossiersEnAttente.filter(d => encore.has(d.id))
          .map(d => dossiers.find(x => x.id === d.id) ?? d);
        // Une demande qui n'attend plus (prise par un autre poste) ne reste pas cochée hors de
        // vue : « Affecter la sélection » ne doit porter que sur ce qui est à l'écran.
        this.selection = new Set([...this.selection].filter(id => encore.has(id)));
        this.nouveauxEnAttente = dossiers.filter(d => !connus.has(d.id));
      },
      error: () => {},
    });
  }

  afficherNouveaux(): void {
    this.dossiersEnAttente = [...this.nouveauxEnAttente, ...this.dossiersEnAttente];
    this.nouveauxEnAttente = [];
  }

  private chargerCellule(): void {
    this.chargementCellule = true;
    const crise = this.criseId;
    this.celluleCriseService.get(crise).subscribe({
      next: (c) => {
        if (crise !== this.criseId) return;       // réponse d'une crise quittée entre-temps
        this.cellule = c; this.erreurCellule = ''; this.chargementCellule = false; this.chargerUrgences();
      },
      error: (erreur) => {
        if (crise !== this.criseId) return;
        this.chargementCellule = false;
        // Accès refusé ou crise disparue : on ne garde pas une cellule qui n'est plus la sienne,
        // et on dit pourquoi la page reste vide.
        if (erreur?.status === 403 || erreur?.status === 404) {
          this.cellule = null; this.messagesUrgents = [];
          this.erreurCellule = this.messageErreur(erreur, "Votre institution n'a pas accès à la cellule de cette crise.");
        }
      },
    });
  }

  private chargerUrgences(): void {
    const crise = this.criseId;
    this.celluleCriseService.urgences(crise).pipe(catchError(() => of([] as MessageUrgent[])))
      .subscribe(m => { if (crise === this.criseId) this.messagesUrgents = m; });
  }

  get nombreUrgences(): number { return this.messagesUrgents.length; }

  private chargerPostesEtEtat(): void {
    // Ces deux lectures demandent que l'institution tienne la cellule de cette crise : en cas
    // de refus, la page reste utilisable sans posture ni postes.
    const crise = this.criseId;
    this.cellulePilotage.etat(crise).pipe(catchError(() => of(null))).subscribe(e => { if (crise === this.criseId) this.etat = e; });
    this.cellulePilotage.postes(crise).pipe(catchError(() => of(null))).subscribe(p => {
      if (crise !== this.criseId) return;
      this.appliquerPostes(p);
      // `?onglet=besoins` : on arrive d'une notification de besoin ou de stock disponible.
      if (!this.ongletDemandeVu && this.route.snapshot.queryParamMap?.get('onglet') === 'besoins') {
        this.ongletLogistique = 'besoins';
        this.ouvrir('LOGISTIQUE');
      }
      this.ongletDemandeVu = true;
    });
  }
  private ongletDemandeVu = false;

  private appliquerPostes(p: EtatPostes | null, garderLeRepli = false): void {
    this.postes = p;
    if (!p || garderLeRepli) return;
    const manuel = this.lireRepliManuel();
    if (manuel) { this.panneaux = { ...this.panneaux, ...manuel }; return; }
    // Mes postes ouverts, les autres repliés ; personne ne tient de poste : tout ouvert.
    const mes = new Set(p.mes_postes);
    this.panneaux = mes.size
      ? { COORDINATION: mes.has('COORDINATION'), SOUTIEN: mes.has('SOUTIEN'), LOGISTIQUE: mes.has('LOGISTIQUE') }
      : { COORDINATION: true, SOUTIEN: true, LOGISTIQUE: true };
  }

  private cleRepli(): string { return `${this.cleStorage}-repli-${this.criseId}`; }

  private lireRepliManuel(): Partial<Record<PosteCellule, boolean>> | null {
    try { const brut = localStorage.getItem(this.cleRepli()); return brut ? JSON.parse(brut) : null; } catch { return null; }
  }

  basculerPanneau(poste: PosteCellule): void {
    this.panneaux[poste] = !this.panneaux[poste];
    try { localStorage.setItem(this.cleRepli(), JSON.stringify(this.panneaux)); } catch { /* ignore */ }
  }

  sousBlocOuvert(cle: string): boolean { return !this.sousBlocsReplies.has(cle); }

  basculerSousBloc(cle: string): void {
    if (this.sousBlocsReplies.has(cle)) this.sousBlocsReplies.delete(cle); else this.sousBlocsReplies.add(cle);
    try { localStorage.setItem(`${this.cleStorage}-sous-blocs`, JSON.stringify([...this.sousBlocsReplies])); } catch { /* ignore */ }
  }

  ouvrir(poste: PosteCellule, cible?: string, sousBloc?: string): void {
    this.panneaux[poste] = true;
    if (sousBloc && this.sousBlocsReplies.has(sousBloc)) this.basculerSousBloc(sousBloc);
    setTimeout(() => document.getElementById(cible || `poste-${poste}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }

  // ── Postes : qui les tient ───────────────────────────────────────────
  posteEtat(code: PosteCellule) { return this.postes?.postes.find(p => p.code === code) ?? null; }

  titulaires(code: PosteCellule): string {
    return (this.posteEtat(code)?.titulaires || []).map(t => t.nom).join(', ');
  }

  basculerTenue(code: PosteCellule, event: Event): void {
    event.stopPropagation();
    const etat = this.posteEtat(code);
    if (!etat) return;
    const appel = etat.je_tiens ? this.cellulePilotage.quitterPoste(this.criseId, code) : this.cellulePilotage.prendrePoste(this.criseId, code);
    appel.subscribe({
      next: p => {
        try { localStorage.removeItem(this.cleRepli()); } catch { /* ignore */ }
        this.appliquerPostes(p);
        this.afficherToast(etat.je_tiens ? `Vous quittez le poste ${etat.libelle}.` : `Vous tenez le poste ${etat.libelle}.`);
      },
      error: err => alert(this.messageErreur(err, 'Le poste n\'a pas pu être pris.')),
    });
  }

  get jeTiensLaCoordination(): boolean { return !!this.postes?.mes_postes.includes('COORDINATION'); }

  // ── Posture et direction des opérations ─────────────────────────────
  changerPosture(posture: string): void {
    this.cellulePilotage.changerEtat(this.criseId, { posture }).subscribe({
      next: e => { this.etat = e; this.chargerCoordination(); },
      error: err => alert(this.messageErreur(err, 'La posture n\'a pas pu être changée.')),
    });
  }

  changerDos(dos: string): void {
    const texte = dos === 'PREFET'
      ? 'Le préfet prend la direction des opérations de secours ? Le maire reste chargé des actions de sauvegarde.'
      : 'Le maire reprend la direction des opérations de secours ?';
    if (!confirm(texte)) return;
    this.cellulePilotage.changerEtat(this.criseId, { dos }).subscribe({
      next: e => { this.etat = e; this.chargerCoordination(); },
      error: err => alert(this.messageErreur(err, 'Le changement n\'a pas pu être enregistré.')),
    });
  }

  prefectureInformee(): void {
    this.cellulePilotage.changerEtat(this.criseId, { prefecture_informee: true }).subscribe({
      next: e => { this.etat = e; this.chargerCoordination(); },
      error: err => alert(this.messageErreur(err, 'Impossible d\'enregistrer.')),
    });
  }

  // ── À traiter maintenant ─────────────────────────────────────────────
  get aTraiter(): ATraiter | null { return this.cellule?.a_traiter ?? null; }

  get pastilles(): Pastille[] {
    const a = this.aTraiter;
    if (!a) return [];
    const c = a.postes.COORDINATION, s = a.postes.SOUTIEN, l = a.postes.LOGISTIQUE;
    // Les nombres de dossiers sont ceux des listes affichées (même cloisonnement par zone) : la
    // pastille, le badge et la liste disent toujours la même chose. Le reste vient du serveur.
    const soutien = this.demandesSoutien;
    const toutes: Pastille[] = [
      { cle: 'urgences', libelle: 'messages urgents', nombre: this.messagesUrgents.length, etat: 'critique', poste: 'COORDINATION' },
      { cle: 'alertes', libelle: 'alertes du terrain', nombre: c.alertes_terrain ?? 0, etat: 'critique', poste: 'COORDINATION' },
      { cle: 'urgents-soutien', libelle: 'demandes urgentes', nombre: soutien.filter(d => d.priorite === 'URGENTE' || d.important).length, etat: 'critique', poste: 'SOUTIEN' },
      { cle: 'a-confirmer', libelle: 'affectations à confirmer', nombre: this.dossiersAValider.length, etat: 'attention', poste: 'COORDINATION' },
      { cle: 'signalements', libelle: 'signalements à évaluer', nombre: this.signalementsAEvaluer.length, etat: 'attention', poste: 'COORDINATION' },
      { cle: 'soutien', libelle: 'demandes à affecter', nombre: soutien.length, etat: 'info', poste: 'SOUTIEN' },
      { cle: 'moyens', libelle: 'dossiers à servir, stock disponible', nombre: (this.moyens?.groupes ?? []).reduce((n, g) => n + g.servables, 0), etat: 'attention', poste: 'LOGISTIQUE' },
      { cle: 'besoins', libelle: 'moyens à trouver', nombre: this.nombreBesoins, etat: 'info', poste: 'LOGISTIQUE' },
      { cle: 'materiel', libelle: 'demandes de matériel', nombre: this.demandesMateriel.length, etat: 'info', poste: 'LOGISTIQUE' },
      { cle: 'retard', libelle: 'actions en retard', nombre: c.actions_en_retard + s.actions_en_retard + l.actions_en_retard, etat: 'attention', poste: 'COORDINATION' },
      { cle: 'point', libelle: 'point de situation dû', nombre: a.point_du ? 1 : 0, etat: 'attention', poste: 'COORDINATION' },
      { cle: 'releve', libelle: 'relève à reprendre', nombre: a.releves_en_attente, etat: 'info', poste: 'COORDINATION' },
    ];
    const mes = this.postes?.mes_postes ?? [];
    // Filtrées sur mes postes ; la Coordination, ou personne en poste : tout.
    const voitTout = !mes.length || mes.includes('COORDINATION');
    return toutes.filter(p => p.nombre > 0 && (voitTout || mes.includes(p.poste)));
  }

  allerA(p: Pastille): void {
    switch (p.cle) {
      case 'urgences': this.ouvrir('COORDINATION', 'bloc-urgences', 'urgences'); break;
      case 'alertes': this.router.navigate(['/pilotage/terrain']); break;
      case 'a-confirmer': this.ouvrir('COORDINATION', 'bloc-a-confirmer', 'a-confirmer'); break;
      case 'signalements': this.ouvrir('COORDINATION', 'bloc-signalements', 'signalements'); break;
      case 'urgents-soutien': case 'soutien': this.ouvrir('SOUTIEN'); break;
      case 'moyens': case 'besoins': this.ongletLogistique = 'besoins'; this.ouvrir('LOGISTIQUE'); break;
      case 'materiel': this.ongletLogistique = 'materiel'; this.ouvrir('LOGISTIQUE'); break;
      case 'retard': this.router.navigate(['/pilotage/decisions'], { queryParams: { onglet: 'actions' } }); break;
      case 'point': this.router.navigate(['/pilotage/decisions'], { queryParams: { onglet: 'points' } }); break;
      case 'releve': this.router.navigate(['/pilotage/decisions'], { queryParams: { onglet: 'releve' } }); break;
    }
  }

  /** Le badge d'un poste : ce que ses listes contiennent, à l'unité près. */
  badge(poste: PosteCellule): number {
    if (poste === 'SOUTIEN') return this.demandesSoutien.length;
    if (poste === 'LOGISTIQUE') return this.demandesMateriel.length + this.offresDisponibles.length + this.nombreBesoins;
    return this.signalementsAEvaluer.length + this.dossiersAValider.length;
  }

  // ── Dossiers de la crise : une lecture, trois postes ─────────────────
  private chargerDossiers(): void {
    this.chargementRessource = true;
    const crise = this.criseId;
    this.dossierService.parCrise(crise, EN_ATTENTE).subscribe({
      next: (dossiers) => {
        if (crise !== this.criseId) return;       // réponse d'une crise quittée entre-temps
        this.dossiersEnAttente = dossiers;
        const ids = new Set(dossiers.map(d => d.id));
        this.selection = new Set([...this.selection].filter(id => ids.has(id)));
        this.chargementRessource = false;
      },
      error: () => { this.chargementRessource = false; },
    });
    this.affectationCompetenceService.getAll().subscribe({
      next: (affectations) => {
        if (crise !== this.criseId) return;
        this.affectationsCrise = affectations.filter(a => a.crise === crise && a.active);
      },
      error: () => {},
    });
  }

  private posteDe(d: Dossier): PosteCellule {
    if (d.poste) return d.poste;
    if (d.information) return 'COORDINATION';
    return d.besoin_nature === 'MATERIEL' ? 'LOGISTIQUE' : 'SOUTIEN';
  }

  /** Urgent ou important d'abord, puis le plus ancien. */
  private trier(liste: Dossier[]): Dossier[] {
    const rang = (d: Dossier) => (d.priorite === 'URGENTE' || d.important ? 0 : 1);
    return [...liste].sort((a, b) => rang(a) - rang(b) || (a.date_creation || '').localeCompare(b.date_creation || ''));
  }

  get demandesSoutien(): Dossier[] {
    return this.trier(this.dossiersEnAttente.filter(d => this.posteDe(d) === 'SOUTIEN' && !this.estExclue(d.competence_nom)));
  }
  get demandesMateriel(): Dossier[] {
    return this.trier(this.dossiersEnAttente.filter(d => this.posteDe(d) === 'LOGISTIQUE'));
  }
  get signalementsAEvaluer(): Dossier[] {
    return this.trier(this.dossiersEnAttente.filter(d => this.posteDe(d) === 'COORDINATION' && !this.estExclue(d.competence_nom)));
  }
  get dossiersAValider(): Dossier[] {
    return this.dossiersEnAttente.filter(d => d.statut === 'EN_ATTENTE_AFFECTATION' && !!d.equipe);
  }

  /** Les 30 premières lignes, puis 30 de plus à la demande. */
  tranche(cle: string, liste: Dossier[]): Dossier[] { return liste.slice(0, this.affichees[cle] ?? TRANCHE); }
  reste(cle: string, liste: Dossier[]): number { return Math.max(0, liste.length - (this.affichees[cle] ?? TRANCHE)); }
  plus(cle: string): void { this.affichees[cle] = (this.affichees[cle] ?? TRANCHE) + TRANCHE; }

  attenteDepuis(d: Dossier): string { return d.date_creation ? dureeDepuis(d.date_creation) : ''; }

  basculerExclusion(categorie: string): void {
    if (this.categoriesExclues.has(categorie)) this.categoriesExclues.delete(categorie); else this.categoriesExclues.add(categorie);
    try { localStorage.setItem(`${this.cleStorage}-exclusions`, JSON.stringify([...this.categoriesExclues])); } catch { /* ignore */ }
  }

  estExclue(categorie: string | undefined | null): boolean { return !!categorie && this.categoriesExclues.has(categorie); }

  // ── Passage d'un poste à l'autre ─────────────────────────────────────
  autresPostes(d: Dossier) { return this.POSTES.filter(p => p.code !== this.posteDe(d)); }

  transmettre(d: Dossier, poste: string): void {
    if (!poste) return;
    this.dossierService.transmettre(d.id, poste).subscribe({
      next: (maj) => {
        this.dossiersEnAttente = this.dossiersEnAttente.map(x => x.id === maj.id ? maj : x);
        this.afficherToast(`Dossier transmis au poste ${this.POSTES.find(p => p.code === poste)?.libelle}.`);
        this.chargerCellule();
        this.chargerJournal();
      },
      error: err => alert(this.messageErreur(err, 'Le dossier n\'a pas pu être transmis.')),
    });
  }

  // ── Affecter (1 geste si une équipe est suggérée) ────────────────────
  libelleEquipe(d: Dossier): string {
    const id = this.choixPour(d);
    return id ? (this.equipesPour(d).find(e => e.id === id)?.libelle ?? '') : '';
  }

  nomEquipeOffre(id: string | undefined): string {
    const e = id ? this.equipes.find(x => x.team.id === id) : undefined;
    return e ? this.teamDisplayName(e.team) : '';
  }

  equipesPour(d: Dossier): { id: string; libelle: string }[] {
    const prennent = new Set(this.affectationsCrise.filter(a => a.competence === d.competence).map(a => a.equipe));
    const rang = (t: Team) => t.id === d.equipe ? 0 : prennent.has(t.id!) ? 1 : 2;
    return this.equipes.map(e => e.team)
      .sort((a, b) => rang(a) - rang(b) || teamDisplayName(a).localeCompare(teamDisplayName(b)))
      .map(t => ({
        id: t.id!,
        libelle: teamDisplayName(t) + (t.id === d.equipe ? ' (suggérée)' : prennent.has(t.id!) ? ` (prend ${d.competence_nom})` : ''),
      }));
  }

  /** L'équipe suggérée pour un dossier, s'il y en a une : le bouton « Affecter à … » en un geste. */
  suggestion(d: Dossier): { id: string; nom: string } | null {
    if (!d.equipe) return null;
    const e = this.equipes.find(x => x.team.id === d.equipe);
    return { id: d.equipe, nom: e ? teamDisplayName(e.team) : (d.equipe_nom || 'équipe suggérée') };
  }

  choixPour(d: Dossier): string { return this.equipeChoisie[d.id] ?? d.equipe ?? ''; }

  affecterDossier(dossier: Dossier, equipeId: string): void {
    if (!equipeId || this.affectationEnCours) return;
    this.affectationEnCours = true;
    this.dossierService.affecterEquipe(dossier.id, equipeId, true).subscribe({
      next: (res) => {
        this.affectationEnCours = false;
        delete this.equipeChoisie[dossier.id];
        this.retirer([dossier.id]);
        this.apresAffectation(1, this.nomEquipe(equipeId), res.apprentissages || [], !dossier.competence);
      },
      error: (err) => { this.affectationEnCours = false; alert(this.messageErreur(err, "Impossible d'affecter ce dossier.")); },
    });
  }

  basculerSelection(d: Dossier): void {
    if (this.selection.has(d.id)) this.selection.delete(d.id); else this.selection.add(d.id);
  }

  toutEstCoche(liste: Dossier[]): boolean { return liste.length > 0 && liste.every(d => this.selection.has(d.id)); }

  basculerTout(liste: Dossier[]): void {
    if (this.toutEstCoche(liste)) liste.forEach(d => this.selection.delete(d.id));
    else liste.forEach(d => this.selection.add(d.id));
  }

  affecterSelection(): void {
    // Seulement ce qui est encore à l'écran : une demande déjà prise ailleurs ne se réaffecte
    // pas par une case restée cochée.
    const affiches = new Set(this.dossiersEnAttente.map(d => d.id));
    const ids = [...this.selection].filter(id => affiches.has(id));
    if (!ids.length || !this.equipeLot || this.affectationEnCours) return;
    this.affectationEnCours = true;
    this.dossierService.affecterEquipeBulk(ids, this.equipeLot, true).subscribe({
      next: (res) => {
        this.affectationEnCours = false;
        this.selection.clear();
        this.retirer(ids);
        this.apresAffectation(res.affectes, this.nomEquipe(this.equipeLot), res.apprentissages || [], false);
      },
      error: (err) => { this.affectationEnCours = false; alert(this.messageErreur(err, "Impossible d'affecter la sélection.")); },
    });
  }

  confirmerAffectation(dossier: Dossier): void {
    if (dossier.equipe) this.affecterDossier(dossier, dossier.equipe);
  }

  /** Confirme toutes les affectations suggérées : une ligne d'audit par dossier (le serveur),
   * une seule entrée de main courante qui les récapitule. */
  toutConfirmer(): void {
    const liste = this.dossiersAValider.filter(d => !!d.equipe);
    if (!liste.length || this.affectationEnCours) return;
    if (!confirm(`Confirmer ${liste.length} affectation(s) suggérée(s) ?`)) return;
    this.affectationEnCours = true;
    forkJoin(liste.map(d => this.dossierService.affecterEquipe(d.id, d.equipe!, true).pipe(catchError(() => of(null)))))
      .subscribe(resultats => {
        this.affectationEnCours = false;
        const faits = liste.filter((_, i) => resultats[i] !== null);
        this.retirer(faits.map(d => d.id));
        if (faits.length) {
          this.journalService.create(`${faits.length} affectation(s) confirmée(s) depuis la cellule : `
            + faits.map(d => `${d.numero} → ${d.equipe_nom || this.nomEquipe(d.equipe!)}`).join(' ; ') + '.',
            this.criseId, { categorie: 'ACTION' }).subscribe({ next: () => this.chargerJournal(), error: () => {} });
        }
        this.chargerCellule();
        this.afficherToast(faits.length === liste.length ? `${faits.length} affectation(s) confirmée(s).`
          : `${faits.length} sur ${liste.length} confirmée(s) : les autres ont échoué, réessayez.`);
      });
  }

  /** Retire sur place ce qui vient d'être affecté : pas de rechargement de toute la page. */
  private retirer(ids: string[]): void {
    const partis = new Set(ids);
    this.dossiersEnAttente = this.dossiersEnAttente.filter(d => !partis.has(d.id));
  }

  categoriesDe(liste: Dossier[]): { nom: string; total: number }[] {
    const parNom = new Map<string, number>();
    liste.forEach(d => parNom.set(d.competence_nom || 'Sans compétence', (parNom.get(d.competence_nom || 'Sans compétence') || 0) + 1));
    return [...parNom.entries()].map(([nom, total]) => ({ nom, total })).sort((a, b) => b.total - a.total);
  }

  filtrerCategorie(liste: Dossier[]): Dossier[] {
    if (!this.filtreCategorie) return liste;
    return liste.filter(d => (d.competence_nom || 'Sans compétence') === this.filtreCategorie);
  }

  private nomEquipe(id: string): string {
    const e = this.equipes.find(x => x.team.id === id);
    return e ? teamDisplayName(e.team) : '';
  }

  private apresAffectation(nombre: number, equipe: string, appris: Apprentissage[], sansCompetence: boolean): void {
    this.chargerCellule();
    const base = nombre > 1 ? `${nombre} dossiers affectés à ${equipe}.` : `Affecté à ${equipe}.`;
    if (appris.length) {
      const a = appris[0];
      const autres = a.dossiers_resuggeres ? ` ${a.dossiers_resuggeres} dossier(s) en attente lui sont maintenant suggérés.` : '';
      // L'apprentissage change les suggestions des dossiers en attente : on les relit.
      if (a.dossiers_resuggeres) this.chargerDossiers();
      this.afficherToast(`${base} Désormais, les demandes « ${a.competence_nom} » lui seront suggérées.${autres}`,
        () => this.annulerApprentissages(appris));
    } else if (sansCompetence) {
      this.afficherToast(`${base} Ce type de demande n'a pas de compétence : pas de suggestion automatique pour les suivantes.`);
    } else {
      this.afficherToast(base);
    }
  }

  private annulerApprentissages(appris: Apprentissage[]): void {
    const appels = appris.map(a => a.cree
      ? this.affectationCompetenceService.delete(a.id)
      : this.affectationCompetenceService.patch(a.id, { active: false }));
    forkJoin(appels).subscribe({
      next: () => { this.afficherToast('Apprentissage annulé : les affectations faites sont conservées.'); this.chargerDossiers(); },
      error: (err) => alert(this.messageErreur(err, "Impossible d'annuler.")),
    });
  }

  private afficherToast(texte: string, annuler?: () => void): void {
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toast = { texte, annuler };
    this.toastTimer = setTimeout(() => { this.toast = null; }, annuler ? 12000 : 5000);
  }

  annulerDepuisToast(): void {
    const annuler = this.toast?.annuler;
    this.toast = null;
    annuler?.();
  }

  // ── Logistique : équipes, offres, disponibilités ─────────────────────
  private chargerEquipes(): void {
    const crise = this.criseId;
    forkJoin({
      teams: this.teamService.getAll(),
      ressources: this.teamService.ressourcesMobilisees().pipe(catchError(() => of([] as RessourceMobilisee[]))),
    }).subscribe(({ teams, ressources }) => {
      if (crise !== this.criseId) return;         // réponse d'une crise quittée entre-temps
      const equipesDeLaCrise = teams.filter(t => t.assigned_crisis_ids?.includes(crise));
      this.equipes = equipesDeLaCrise.map(team => this.construireResume(team, ressources));
    });
  }

  private construireResume(team: Team, ressources: RessourceMobilisee[]): EquipeAvecResume {
    const lignes = ressources.filter(r => r.equipe_id === team.id);
    const nbPersonnes = lignes.filter(r => r.type === 'personne').length;
    const parType = new Map<string, number>();
    lignes.filter(r => r.type === 'materiel').forEach(r => {
      const cle = r.detail || r.nom;
      parType.set(cle, (parType.get(cle) || 0) + 1);
    });
    return { team, nbPersonnes, materielParType: Array.from(parType.entries()).map(([label, total]) => ({ label, total })) };
  }

  /** Troncature au-delà de 4 types (sinon la carte repliée explose en hauteur). */
  materielAffiche(equipe: EquipeAvecResume): { texte: string; reste: number } {
    const items = equipe.materielParType;
    const texte = items.slice(0, 4).map(i => i.total > 1 ? `${i.total} ${i.label}` : i.label).join(', ');
    return { texte, reste: Math.max(0, items.length - 4) };
  }

  estDepliee(equipeId: string): boolean { return this.equipesDepliees.has(equipeId); }

  basculerEquipe(equipeId: string): void {
    if (this.equipesDepliees.has(equipeId)) { this.equipesDepliees.delete(equipeId); return; }
    this.equipesDepliees.add(equipeId);
    if (this.tousLesDossiers) { this.repartirParEquipe(); return; }
    // Les dossiers de la crise, tous statuts, une seule fois pour toutes les équipes.
    const crise = this.criseId;
    this.dossierService.parCrise(crise).subscribe(dossiers => {
      if (crise !== this.criseId) return;
      this.tousLesDossiers = dossiers; this.repartirParEquipe();
    });
  }

  private repartirParEquipe(): void {
    const parEquipe: Record<string, Dossier[]> = {};
    (this.tousLesDossiers || []).forEach(d => { if (d.equipe) (parEquipe[d.equipe] ||= []).push(d); });
    this.dossiersParEquipe = parEquipe;
  }

  estCadreEquipe(team: Team): boolean {
    return this.authService.isInstitutionalEffective() || team.leader === this.authService.getCurrentUser()?.id;
  }

  chargerMessagesEquipe = (equipeId: string) => () => this.teamService.getMessagerieUnifiee(equipeId, this.criseId);
  envoyerMessageEquipe = (equipeId: string) => (texte: string, urgent = false) => this.teamService.envoyerMessageUnifie(equipeId, texte, urgent, this.criseId);
  reagirMessageEquipe = (equipeId: string) => (eventId: string) => this.teamService.reagirSalonMatrix(equipeId, eventId, this.criseId);

  demarrerEngagement(team: Team): void {
    this.teamService.demarrerEngagement(team.id!).subscribe({
      next: t => { team.engagement_debut = t.engagement_debut; },
      error: err => alert(this.messageErreur(err, "Impossible de démarrer l'engagement.")),
    });
  }

  mettreAuRepos(team: Team): void {
    this.teamService.mettreAuRepos(team.id!).subscribe({
      next: t => { team.engagement_debut = t.engagement_debut; },
      error: err => alert(this.messageErreur(err, 'Impossible de mettre cette équipe au repos.')),
    });
  }

  private chargerLogistique(): void {
    const crise = this.criseId;
    this.offerService.getAll({ crisis: crise, status: 'DISPONIBLE', ...AVEC_COORDONNEES }).subscribe({
      next: (offres) => {
        if (crise !== this.criseId) return;       // réponse d'une crise quittée entre-temps
        this.offresDisponibles = offres;
        this.disponibiliteOffreService.getByOffers(offres.map(o => o.id)).subscribe({
          next: (dispos) => { if (crise === this.criseId) this.disponibilites = dispos; },
          error: () => {},
        });
      },
      error: () => {},
    });
    this.offerService.retoursExternes(crise).subscribe({
      next: (offres) => { if (crise === this.criseId) this.retoursExternes = offres; }, error: () => {} });
  }

  estBenevolat(o: Offer): boolean { return (o.offer_type_nom || '').toLowerCase().startsWith('bénévol'); }

  get offresAffichees(): Offer[] {
    return this.seulementBenevoles ? this.offresDisponibles.filter(o => this.estBenevolat(o)) : this.offresDisponibles;
  }

  basculerBenevole(o: Offer): void {
    if (this.selectionBenevoles.has(o.id!)) this.selectionBenevoles.delete(o.id!); else this.selectionBenevoles.add(o.id!);
  }

  ouvrirEquipeBenevoles(): void {
    const choisies = this.offresDisponibles.filter(o => this.selectionBenevoles.has(o.id!));
    const communes = choisies.map(o => o.commune).filter((c): c is string => !!c);
    const plusFrequente = communes.sort((a, b) => communes.filter(c => c === b).length - communes.filter(c => c === a).length)[0];
    this.equipeBenevoles = { nom: `Bénévoles${plusFrequente ? ' — ' + plusFrequente : ''}`, couleur: '#16a34a', description: '',
                             parente: '', avecBenevoles: true };
  }

  /** « Nouvelle équipe » (vide) ou « Sous-équipe » d'une équipe existante. */
  ouvrirNouvelleEquipe(parente?: Team): void {
    this.equipeBenevoles = {
      nom: parente ? `${teamDisplayName(parente)} — ` : '', couleur: parente?.color || '#3b82f6', description: '',
      parente: parente?.id || '', avecBenevoles: false,
    };
  }

  creerEquipeBenevoles(): void {
    const e = this.equipeBenevoles;
    if (!e || !e.nom.trim() || !this.criseId || this.creationEquipeEnCours) return;
    this.creationEquipeEnCours = true;
    const offres = e.avecBenevoles ? [...this.selectionBenevoles] : [];
    const parente = e.parente ? this.equipes.find(x => x.team.id === e.parente)?.team : undefined;
    this.teamService.depuisOffres({ nom: e.nom.trim(), couleur: e.couleur, description: e.description.trim(), crise: this.criseId, offres,
                                    sans_benevoles: !e.avecBenevoles })
      .subscribe({
        next: (equipe) => {
          this.creationEquipeEnCours = false;
          this.equipeBenevoles = null;
          if (e.avecBenevoles) {
            this.selectionBenevoles.clear();
            this.offresDisponibles = this.offresDisponibles.filter(o => !offres.includes(o.id!));
          }
          const cree = e.avecBenevoles
            ? `Équipe « ${teamDisplayName(equipe)} » créée avec ${offres.length} bénévole(s) : ils sont prévenus et invités à confirmer.`
            : `Équipe « ${teamDisplayName(equipe)} » créée.`;
          if (!parente) { this.afficherToast(cree); this.chargerEquipes(); return; }
          // Sous-équipe : le rattachement passe par l'action dédiée et ses contrôles (anti-boucle, droits).
          this.teamService.rattacherEquipe(parente.id!, equipe.id!).subscribe({
            next: () => { this.afficherToast(`${cree} Rattachée à « ${teamDisplayName(parente)} ».`); this.chargerEquipes(); },
            error: (err) => {
              this.chargerEquipes();
              alert(this.messageErreur(err, `L'équipe est créée, mais n'a pas pu être rattachée à « ${teamDisplayName(parente)} ».`));
            },
          });
        },
        error: (err) => {
          this.creationEquipeEnCours = false;
          alert(this.messageErreur(err, "Impossible de créer l'équipe."));
        },
      });
  }

  equipeDeLOffre(o: Offer): string {
    const e = this.equipes.find(x => (x.team.assigned_offer_ids || []).includes(o.id));
    return e ? teamDisplayName(e.team) : '';
  }

  /** Par l'action dédiée (assigner-ressource) : l'offre devient indisponible, la personne est
   * invitée, l'engagement créé et le lien de confirmation envoyé (constat du 21/11/2026). */
  affecterOffre(o: Offer): void {
    const equipe = this.equipes.find(e => e.team.id === this.equipeOffre[o.id])?.team;
    if (!equipe || this.affectationEnCours) return;
    this.affectationEnCours = true;
    this.teamService.assignerRessource(equipe.id!, o.id!).subscribe({
      next: (maj) => {
        this.affectationEnCours = false;
        const e = this.equipes.find(x => x.team.id === maj.id);
        if (e) e.team = maj;
        delete this.equipeOffre[o.id];
        this.afficherToast(`Offre « ${o.title} » affectée à ${teamDisplayName(maj)}.`);
      },
      error: (err) => { this.affectationEnCours = false; alert(this.messageErreur(err, "Impossible d'affecter cette offre.")); },
    });
  }

  // ── Coordination : institutions, main courante, actions décidées ─────
  private chargerCoordination(): void {
    const crise = this.criseId;
    // Relu toutes les minutes : une lecture ratée garde l'affichage précédent.
    this.implicationService.getByCrise(crise).subscribe({
      next: (implications) => {
        if (crise !== this.criseId) return;       // réponse d'une crise quittée entre-temps
        // `peut_valider` et pas seulement le statut : sur une crise à plusieurs communes, une
        // déclaration acceptée chez la voisine attend toujours la réponse d'ici.
        this.implicationsEnAttente = implications.filter(
          i => i.type_implication === 'ACTEUR' && (i.statut === 'EN_ATTENTE' || !!i.peut_valider));
      },
      error: () => {},
    });
    this.chargerJournal();
    this.cellulePilotage.actions(crise).pipe(catchError(() => of([] as ActionCellule[])))
      .subscribe(a => { if (crise === this.criseId) this.actionsCellule = a; });
  }

  private chargerJournal(): void {
    const crise = this.criseId;
    this.journalService.getAll(crise).subscribe({
      next: (entries) => {
        if (crise !== this.criseId) return;
        this.journal = [...entries].sort((a, b) => (b.numero ?? 0) - (a.numero ?? 0) || b.date_creation.localeCompare(a.date_creation));
      },
      error: () => {},
    });
  }

  /** Le fil de la cellule, filtré ; les canaux radio publics sont rangés à part (31/12/2026). */
  filtreJournal: FiltreMainCourante = '';
  readonly filtresJournal: { valeur: FiltreMainCourante; libelle: string }[] = [
    { valeur: '', libelle: 'Tout' }, { valeur: 'IMPORTANT', libelle: 'Important' }, { valeur: 'DECISION', libelle: 'Décisions' },
    { valeur: 'ACTION', libelle: 'Actions' }, { valeur: 'POINT', libelle: 'Points de situation' },
  ];
  get journalFiltre(): JournalCollectivite[] { return filDeLaCellule(this.journal, this.filtreJournal); }
  get nombreRadioPublique(): number { return radioPublique(this.journal).length; }
  get journalAffiche(): JournalCollectivite[] { return this.journalComplet ? this.journalFiltre : this.journalFiltre.slice(0, 10); }

  /** Les actions décidées en cellule pour ce poste (ou sans poste, pour la Coordination). */
  actionsDuPoste(poste: PosteCellule): ActionCellule[] {
    return this.actionsCellule.filter(a => (a.statut === 'A_FAIRE' || a.statut === 'EN_COURS')
      && ((a.poste || 'COORDINATION') === poste));
  }

  readonly statutsAction: { valeur: StatutAction; libelle: string }[] = [
    { valeur: 'A_FAIRE', libelle: 'À faire' }, { valeur: 'EN_COURS', libelle: 'En cours' },
    { valeur: 'FAIT', libelle: 'Fait' }, { valeur: 'ABANDONNEE', libelle: 'Abandonnée' },
  ];

  changerStatutAction(a: ActionCellule, statut: StatutAction): void {
    this.cellulePilotage.modifierAction(a.id, { statut }).subscribe({
      next: maj => { Object.assign(a, maj); this.chargerCellule(); this.chargerJournal(); },
      error: err => alert(this.messageErreur(err, 'L\'action n\'a pas pu être mise à jour.')),
    });
  }

  implicationAAccepter: ImplicationInstitution | null = null;

  validerImplication(implication: ImplicationInstitution): void { this.implicationAAccepter = implication; }

  onImplicationAcceptee(): void { this.implicationAAccepter = null; this.chargerCoordination(); this.chargerCellule(); }

  refuserImplication(implication: ImplicationInstitution): void {
    const nom = implication.institution_nom || 'cette institution';
    if (!confirm(`Refuser ${nom} sur cette crise ? Elle en sera prévenue et n'y aura pas accès.`)) return;
    this.implicationService.refuser(implication.id).subscribe({
      next: () => this.chargerCoordination(),
      error: err => alert(this.messageErreur(err, 'Impossible de refuser cette institution.')),
    });
  }

  ecrireJournal(entree: NouvelleEntree): void {
    this.ecritureJournal = true;
    this.journalService.create(entree.contenu, this.criseId, { categorie: entree.categorie, importance: entree.importance, origine: entree.origine })
      .subscribe({
        next: () => { this.ecritureJournal = false; this.saisie?.vider(); this.chargerJournal(); },
        error: (err) => { this.ecritureJournal = false; alert(this.messageErreur(err, "L'entrée n'a pas été enregistrée.")); },
      });
  }

  /** Un message porté au journal y devient une entrée datée et signée de celui qui l'y porte ;
   * l'équipe et l'auteur du message en sont l'origine. Le message reste dans le salon. */
  porterAuJournal(message: MatrixMessage, equipe: string): void {
    const heure = new Date(message.horodatage).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    this.journalService.create(`[Message de ${heure}${message.urgent ? ', urgent' : ''}] ${message.texte}`, this.criseId, {
      origine: `${message.expediteur_nom} (${equipe})`, importance: message.urgent ? 'IMPORTANTE' : 'NORMALE',
    }).subscribe({
      next: () => this.chargerJournal(),
      error: (err) => alert(this.messageErreur(err, "Le message n'a pas pu être porté au journal de bord.")),
    });
  }

  // ── Aperçu dépliable ────────────────────────────────────────────────
  genreDossier(d: Dossier): GenreFiche { return d.information ? 'signalement' : 'demande'; }

  libelleGenre(g: GenreFiche): string { return { demande: 'Demande', signalement: 'Signalement', offre: 'Offre' }[g]; }

  iconeGenre(g: GenreFiche): string { return { demande: 'help_outline', signalement: 'info', offre: 'volunteer_activism' }[g]; }

  estOuvert(cle: string): boolean { return this.apercus.has(cle); }

  /** La photo n'est chargée qu'à la première ouverture (une requête par fiche consultée). */
  basculerApercu(cle: string, genre: GenreFiche, objetId: string | null | undefined, aPhoto: boolean | undefined): void {
    if (this.apercus.has(cle)) { this.apercus.delete(cle); return; }
    this.apercus.add(cle);
    if (!objetId || !aPhoto || this.photos[objetId]) return;
    const service = genre === 'offre' ? this.offerService : genre === 'signalement' ? this.informationService : this.requestService;
    service.preview(objetId).subscribe({ next: (blob) => { this.photos[objetId] = URL.createObjectURL(blob); }, error: () => {} });
  }

  idSource(d: Dossier): string | null { return (d.information || d.demande) ?? null; }

  private messageErreur(err: any, repli: string): string { return err?.error?.error || err?.error?.detail || repli; }
}
