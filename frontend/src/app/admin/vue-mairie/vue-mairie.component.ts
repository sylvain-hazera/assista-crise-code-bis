import { Component, OnInit, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';

import { RequestService } from '../../services/request.service';
import { InformationService } from '../../services/information.service';
import { DeclarationSecuriteService } from '../../services/declaration-securite.service';
import { OfferService } from '../../services/offer.service';
import { TeamService } from '../../services/team.service';
import { PointOperationnelService } from '../../services/point-operationnel.service';
import { DossierService } from '../../services/dossier.service';
import { JournalCollectiviteService } from '../../services/journal-collectivite.service';
import { UserService } from '../../services/user.service';
import { AuthService } from '../../auth/services/auth.service';
import { ImplicationService } from '../../services/implication.service';
import { BlocAjoutComponent, ChampInvitation } from '../../shared/components/common/bloc-ajout/bloc-ajout.component';
import { environment } from '../../../environments/environment';
import { CollectiviteConsulteeService } from '../../core/collectivite-consultee.service';
import { messageErreurServeur } from '../../shared/utils/message-erreur';

import { Request } from '../../shared/models/request.model';
import { Information } from '../../shared/models/information.model';
import { DeclarationSecurite } from '../../shared/models/declaration-securite.model';
import { Offer, OfferNationalPartial } from '../../shared/models/offer.model';
import { Team } from '../../shared/models/team.model';
import { PointOperationnel } from '../../shared/models/point-operationnel.model';
import { Dossier } from '../../shared/models/dossier.model';
import { Status } from '../../shared/models/status.model';
import { JournalCollectivite, NouvelleEntree } from '../../shared/models/journal-collectivite.model';
import { filDeLaCellule } from '../../shared/utils/main-courante';
import { SaisieMainCouranteComponent } from '../../shared/components/common/saisie-main-courante/saisie-main-courante.component';
import { ImplicationInstitution } from '../../shared/models/implication.model';

const NIVEAU_LABEL: Record<string, string> = {
  commune: 'Communal',
  epci: 'Intercommunal',
  departement: 'Départemental',
  region: 'Régional',
  national: 'National',
};

type FiltreDemande = 'total' | 'non_affectee' | 'affectee' | 'en_cours' | 'traitee' | 'maison_inondee';

type CategorieLimite = 'demandes' | 'offres' | 'benevoles' | 'signalements';

// null = "Tout" (pas de plafond). 25 par défaut pour les 4 catégories — un secteur large
// (région, national) peut charger des centaines de fiches d'un coup, en particulier l'annuaire
// de bénévoles (voir generate_benevoles_pompiers_national), inutile à charger en entier par
// défaut sur cette page.
const LIMITES_PAR_DEFAUT: Record<CategorieLimite, number | null> = {
  demandes: 25,
  offres: 25,
  benevoles: 25,
  signalements: 25,
};
const LIMITES_STORAGE_KEY = 'vueCollectivite.limites';
const OPTIONS_LIMITE: (number | null)[] = [25, 50, 100, 250, 500, null];

import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

@Component({
  selector: 'app-vue-mairie',
  standalone: true,
  imports: [TelephonePipe, CommonModule, FormsModule, RouterLink, BlocAjoutComponent, SaisieMainCouranteComponent],
  templateUrl: './vue-mairie.component.html',
  styleUrls: ['./vue-mairie.component.scss'],
})
export class VueMairieComponent implements OnInit {

  // ── Les trois gestes d'ajout (BlocAjoutComponent) ──────────────────────────
  readonly urlExemplePersonnel = `${environment.apiUrl}/imports/personnel-communal/exemple/`;
  readonly urlImportPersonnel = `${environment.apiUrl}/imports/personnel-communal/`;
  readonly urlInvitationContact = `${environment.apiUrl}/contacts-institutions/inviter/`;

  readonly champsInvitationContact: ChampInvitation[] = [
    { cle: 'email', label: 'Adresse email', type: 'email', requis: true,
      placeholder: 'prenom.nom@mairie-exemple.fr' },
    { cle: 'fonction', label: 'Fonction', placeholder: 'Maire, 1er adjoint, DGS...' },
    { cle: 'first_name', label: 'Prenom' },
    { cle: 'last_name', label: 'Nom' },
  ];

  /** Le `+` renvoie vers l'assistant de saisie, qui cree des comptes complets ligne par ligne
   * -- la page n'a pas de formulaire propre pour cela, et en ajouter un en doublon de
   * l'assistant existant ne servirait qu'a entretenir deux formulaires. */
  allerSaisirPersonnel(): void {
    this.router.navigate(['/admin/import-personnel'], { queryParams: { saisie: '1' } });
  }

  demandes: Request[] = [];
  filtreDemande: FiltreDemande = 'total';
  informations: Information[] = [];
  declarationsSecurite: DeclarationSecurite[] = [];
  offres: Offer[] = [];
  benevoles: Offer[] = [];
  franceEntierePartiel: OfferNationalPartial[] = [];
  franceEntiereChargee = false;
  franceEntiereEnCours = false;
  equipes: Team[] = [];
  points: PointOperationnel[] = [];
  dossiers: Dossier[] = [];

  journalEntries: JournalCollectivite[] = [];
  nouvelleEntree = '';
  journalEnCours = false;
  journalErreur = '';
  // Crises actives de mon institution (voir loadCrisesImplication) — une institution peut être
  // impliquée sur plusieurs à la fois, le journal est désormais rattaché à l'une d'elles.
  mesCrisesActives: ImplicationInstitution[] = [];
  criseJournalSelectionnee = '';
  monInstitutionId: string | null = null;

  maZoneNom: string | null = null;
  maZoneNiveau: string | null = null;
  risquesTerritoire: { num_risque: string; libelle_risque_long: string }[] = [];
  risquesDateMaj: string | null = null;
  risquesEnCours = false;

  isLoading = true;
  errorMessage = '';

  limites: Record<CategorieLimite, number | null> = this.chargerLimites();
  readonly optionsLimite = OPTIONS_LIMITE;

  readonly Status = Status;

  constructor(
    private requestService: RequestService,
    private informationService: InformationService,
    private declarationSecuriteService: DeclarationSecuriteService,
    private offerService: OfferService,
    private teamService: TeamService,
    private pointOperationnelService: PointOperationnelService,
    private dossierService: DossierService,
    private journalCollectiviteService: JournalCollectiviteService,
    private userService: UserService,
    private authService: AuthService,
    private implicationService: ImplicationService,
    private router: Router,
    private collectiviteService: CollectiviteConsulteeService,
  ) {}

  ngOnInit(): void {
    this.loadAll();
    this.loadMaZone();
    this.loadJournal();
  }

  loadMaZone(): void {
    // Rafraîchi depuis le serveur (pas juste localStorage) : la zone peut avoir changé
    // (rattachement d'institution, secteur_override) depuis la dernière connexion.
    this.authService.fetchMe().subscribe({
      next: (user) => {
        this.maZoneNom = user.ma_zone?.nom ?? null;
        this.maZoneNiveau = user.ma_zone?.niveau ?? null;
        this.risquesTerritoire = user.ma_zone?.risques ?? [];
        this.risquesDateMaj = user.ma_zone?.risques_date_maj ?? null;
        this.monInstitutionId = user.institution_id ?? null;
        this.loadCrisesImplication();
      },
      error: () => {},
    });
  }

  // Crises actives (ImplicationInstitution.actif=true) de mon institution — alimente le
  // sélecteur du formulaire de journal de bord, requis depuis que crise y est obligatoire.
  loadCrisesImplication(): void {
    if (!this.monInstitutionId) { this.mesCrisesActives = []; return; }
    this.implicationService.getAll({ institution: this.monInstitutionId, actif: true }).subscribe({
      next: (implications) => {
        // Une institution peut avoir plusieurs lignes ImplicationInstitution pour la même
        // crise (IMPLIQUE et ACTEUR) — dédoublonné par crise.
        const parCrise = new Map<string, ImplicationInstitution>();
        for (const imp of implications) parCrise.set(imp.crise, imp);
        this.mesCrisesActives = Array.from(parCrise.values());
        if (this.mesCrisesActives.length === 1) {
          this.criseJournalSelectionnee = this.mesCrisesActives[0].crise;
        }
      },
      error: () => {},
    });
  }

  actualiserRisques(): void {
    this.risquesEnCours = true;
    this.userService.actualiserRisques().subscribe({
      next: ({ risques, risques_date_maj }) => {
        this.risquesTerritoire = risques;
        this.risquesDateMaj = risques_date_maj;
        this.risquesEnCours = false;
      },
      error: () => { this.risquesEnCours = false; },
    });
  }

  niveauLabel(niveau: string | null): string {
    return niveau ? (NIVEAU_LABEL[niveau] ?? niveau) : '';
  }

  labelLimite(v: number | null): string {
    return v === null ? 'Tout' : String(v);
  }

  // Le récapitulatif des demandes (voir recapDemandes) est calculé sur les seules demandes
  // chargées : si un plafond est actif et pile atteint, il ne reflète alors qu'un sous-ensemble
  // du secteur, pas le total réel — averti dans le template plutôt que silencieusement inexact.
  get recapDemandesTronque(): boolean {
    return this.limites.demandes !== null && this.demandes.length === this.limites.demandes;
  }

  loadJournal(): void {
    this.journalCollectiviteService.getAll().subscribe({
      next: (entries) => { this.journalEntries = filDeLaCellule(entries); },
      error: () => {},
    });
  }

  @ViewChild(SaisieMainCouranteComponent) saisieJournal?: SaisieMainCouranteComponent;

  ajouterEntreeJournal(entree: NouvelleEntree): void {
    if (!entree.contenu || !this.criseJournalSelectionnee) return;
    this.journalEnCours = true;
    this.journalErreur = '';
    this.journalCollectiviteService.create(entree.contenu, this.criseJournalSelectionnee,
      { categorie: entree.categorie, importance: entree.importance, origine: entree.origine }).subscribe({
      next: (entry) => {
        this.journalEntries = [entry, ...this.journalEntries];
        this.saisieJournal?.vider();
        this.journalEnCours = false;
      },
      error: (err) => {
        this.journalErreur = err?.error?.error || "Impossible d'ajouter cette entrée au journal.";
        this.journalEnCours = false;
      },
    });
  }

  loadAll(): void {
    this.isLoading = true;
    this.errorMessage = '';
    forkJoin({
      demandes: this.requestService.vueSecteur({ limite: this.limites.demandes ?? undefined }),
      informations: this.informationService.vueMairie({ limite: this.limites.signalements ?? undefined }),
      declarationsSecurite: this.declarationSecuriteService.vueMairie(),
      offres: this.offerService.vueSecteur({ limite: this.limites.offres ?? undefined, excludeType: 'Bénévolat' }),
      benevoles: this.offerService.vueSecteur({ limite: this.limites.benevoles ?? undefined, type: 'Bénévolat' }),
      equipes: this.teamService.vueMairie(),
      points: this.pointOperationnelService.vueMairie(),
      dossiers: this.dossierService.vueMairie(),
    }).subscribe({
      next: ({ demandes, informations, declarationsSecurite, offres, benevoles, equipes, points, dossiers }) => {
        this.demandes = demandes;
        this.informations = informations;
        this.declarationsSecurite = declarationsSecurite;
        this.offres = offres;
        this.benevoles = benevoles;
        this.equipes = equipes;
        this.points = points;
        this.dossiers = dossiers;
        this.isLoading = false;
      },
      error: (err) => {
        // Le serveur réclame de choisir une collectivité (cas d'une association agréée, qui
        // n'a pas de territoire propre) : il NOMME les communes accordées dans son refus, ce
        // qui permet d'afficher le sélecteur sans aller-retour supplémentaire.
        if (err?.error?.choix_requis === 'commune') {
          this.communesDisponibles = err.error.communes_disponibles || [];
          this.choixCollectiviteRequis = true;
          this.errorMessage = this.communesDisponibles.length
            ? '' : (err.error.error || '');
          this.isLoading = false;
          return;
        }
        this.errorMessage = messageErreurServeur(
          err, "Impossible de charger la vue de votre collectivité.");
        this.isLoading = false;
      },
    });
  }

  /** Communes que l'utilisateur peut consulter, nommées par le serveur. */
  communesDisponibles: { code: string; nom: string }[] = [];
  choixCollectiviteRequis = false;

  get collectiviteConsultee(): string | null {
    return this.collectiviteService.communeChoisie;
  }

  get nomCollectiviteConsultee(): string | null {
    const code = this.collectiviteConsultee;
    if (!code) return null;
    return this.communesDisponibles.find(c => c.code === code)?.nom ?? code;
  }

  choisirCollectivite(communeCode: string): void {
    if (!communeCode) return;
    this.collectiviteService.choisir(communeCode);
    this.choixCollectiviteRequis = false;
    // L'intercepteur ajoutera `?commune=` : rien d'autre à transporter.
    this.loadAll();
  }

  changerDeCollectivite(): void {
    this.choixCollectiviteRequis = true;
  }

  // "Voir toute la France (partiel)" : chargé à la demande (pas dans loadAll ci-dessus), pour
  // ne pas imposer une requête nationale supplémentaire à chaque ouverture de la page — un
  // acteur communal n'en a besoin qu'occasionnellement, pour une vue d'ensemble.
  voirFranceEntiere(): void {
    if (this.franceEntiereChargee || this.franceEntiereEnCours) return;
    this.franceEntiereEnCours = true;
    this.offerService.vueSecteurNationalPartiel({ limite: 100 }).subscribe({
      next: (offres) => {
        this.franceEntierePartiel = offres;
        this.franceEntiereChargee = true;
        this.franceEntiereEnCours = false;
      },
      error: () => { this.franceEntiereEnCours = false; },
    });
  }

  private chargerLimites(): Record<CategorieLimite, number | null> {
    try {
      const brut = localStorage.getItem(LIMITES_STORAGE_KEY);
      if (brut) return { ...LIMITES_PAR_DEFAUT, ...JSON.parse(brut) };
    } catch {}
    return { ...LIMITES_PAR_DEFAUT };
  }

  changerLimite(categorie: CategorieLimite, valeur: number | null): void {
    this.limites = { ...this.limites, [categorie]: valeur };
    try {
      localStorage.setItem(LIMITES_STORAGE_KEY, JSON.stringify(this.limites));
    } catch {}
    this.loadAll();
  }

  get recapDemandes(): Record<FiltreDemande, number> {
    return {
      total: this.demandes.length,
      non_affectee: this.demandes.filter(d => !d.est_affectee).length,
      affectee: this.demandes.filter(d => !!d.est_affectee).length,
      en_cours: this.demandes.filter(d => d.status === Status.IN_PROGRESS).length,
      traitee: this.demandes.filter(d => d.status === Status.PROCESSED).length,
      maison_inondee: this.demandes.filter(d => d.request_type_code === 'INOND').length,
    };
  }

  get demandesAffichees(): Request[] {
    switch (this.filtreDemande) {
      case 'non_affectee': return this.demandes.filter(d => !d.est_affectee);
      case 'affectee':     return this.demandes.filter(d => !!d.est_affectee);
      case 'en_cours':     return this.demandes.filter(d => d.status === Status.IN_PROGRESS);
      case 'traitee':      return this.demandes.filter(d => d.status === Status.PROCESSED);
      case 'maison_inondee': return this.demandes.filter(d => d.request_type_code === 'INOND');
      default:             return this.demandes;
    }
  }

  setFiltreDemande(filtre: FiltreDemande): void {
    this.filtreDemande = filtre;
  }

  headcount(d: DeclarationSecurite): number {
    return d.nombre_adultes + d.nombre_enfants;
  }

  statusLabel(s: Status): string {
    return ({
      [Status.UNPROCESSED]:  'Non traitée',
      [Status.IN_PROGRESS]:  'En cours',
      [Status.PROCESSED]:    'Traitée',
      [Status.AVAILABLE]:    'Disponible',
      [Status.UNAVAILABLE]:  'Indisponible',
    } as Record<string, string>)[s] ?? s;
  }

  statusClass(s: Status): string {
    return ({
      [Status.UNPROCESSED]:  'stat-urgent',
      [Status.IN_PROGRESS]:  'stat-encours',
      [Status.PROCESSED]:    'stat-traitee',
      [Status.AVAILABLE]:    'stat-dispo',
      [Status.UNAVAILABLE]:  'stat-indispo',
    } as Record<string, string>)[s] ?? '';
  }

  fmtDate(d: string | null): string {
    if (!d) return '—';
    return new Date(d).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
  }

  fmtDateHeure(d: string): string {
    return new Date(d).toLocaleString('fr-FR', {
      day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
    });
  }
}
