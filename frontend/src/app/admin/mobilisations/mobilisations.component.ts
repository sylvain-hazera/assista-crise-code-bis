import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { CrisisService } from '../../services/crisis.service';
import { BesoinService } from '../../services/besoin.service';
import { TeamService } from '../../services/team.service';
import { PointOperationnelService } from '../../services/point-operationnel.service';
import {
  EquipageManquant, LigneStockLibre, Mobilisation, MobilisationService, Presents, StatutMobilisation,
  VehiculeDuParc,
} from '../../services/mobilisation.service';
import { CriseACandidater } from '../../shared/models/crisis.model';
import { Besoin } from '../../shared/models/besoin.model';

/**
 * Mobiliser l'association sur une crise, de l'appel au retour (15/12/2026).
 *
 * Demande de Sylvain : « il y a telle crise, que pouvons-nous faire ? qui est là ? » — l'appel
 * part aux membres, le bureau compose ses équipes et prend son matériel dans le stock, se
 * propose ; une fois l'aide acceptée par une commune, il valide la mobilisation et les ordres
 * de départ partent. Le serveur tient l'ordre des étapes (backend core/mobilisations.py) ;
 * l'écran ne montre que celles qui ont un sens au statut courant.
 */
@Component({
  selector: 'app-mobilisations',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './mobilisations.component.html',
  styleUrl: './mobilisations.component.scss',
})
export class MobilisationsComponent implements OnInit {
  institution: { id: string; nom: string } | null = null;
  crises: CriseACandidater[] = [];
  mobilisations: Mobilisation[] = [];
  courante: Mobilisation | null = null;

  presents: Presents | null = null;
  stock: LigneStockLibre[] = [];
  themes: Besoin[] = [];
  points: { id: string; nom: string }[] = [];

  // Appel
  texteAppel = '';
  periodeDebut = new Date().toISOString().slice(0, 10);
  periodeFin = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10);
  // Équipe
  nomEquipe = '';
  selectionMembres = new Set<string>();
  chef: string | null = null;
  // Matériel
  ligneStock: LigneStockLibre | null = null;
  quantite = 1;
  equipeDuMateriel: string | null = null;
  // Véhicules du parc (16/12/2026)
  parc: VehiculeDuParc[] = [];
  vehiculeChoisi: string | null = null;
  equipeDuVehicule: string | null = null;
  // Proposition
  themesCoches = new Set<string>();
  messageProposition = '';
  // Validation
  pointRendezVous: string | null = null;
  lieuRendezVous = '';

  enCours = false;
  erreur = '';
  succes = '';

  constructor(
    private route: ActivatedRoute,
    private router: Router,
    private mobilisationService: MobilisationService,
    private crisisService: CrisisService,
    private besoinService: BesoinService,
    private teamService: TeamService,
    private pointService: PointOperationnelService,
  ) {}

  ngOnInit(): void {
    this.crisisService.candidatures().subscribe({
      next: r => { this.institution = r.institution; this.crises = r.crises ?? []; },
      error: () => this.crises = [],
    });
    this.besoinService.getAll().subscribe({
      next: b => this.themes = b.filter(t => !t.parent && t.actif !== false).sort((x, y) => x.nom.localeCompare(y.nom)),
      error: () => this.themes = [],
    });
    this.rafraichirListe();
    this.route.paramMap.subscribe(p => {
      const id = p.get('id');
      if (id) this.ouvrir(id);
      else this.courante = null;
    });
  }

  rafraichirListe(): void {
    this.mobilisationService.lister().subscribe({
      next: l => this.mobilisations = l.filter(m => m.institution === this.institution?.id || !this.institution),
      error: () => this.mobilisations = [],
    });
  }

  /** La mobilisation en cours de l'association sur cette crise, s'il y en a une. */
  mobilisationDe(crise: CriseACandidater): Mobilisation | undefined {
    return this.mobilisations.find(m => m.crise === crise.id
      && ['PREPARATION', 'PROPOSEE', 'ACCEPTEE', 'ENGAGEE'].includes(m.statut));
  }

  mobiliser(crise: CriseACandidater, motifHorsPerimetre = ''): void {
    if (!this.institution) return;
    this.executer(this.mobilisationService.creer(this.institution.id, crise.id, motifHorsPerimetre), m => {
      this.exceptionPour = null;
      this.motifException = '';
      this.rafraichirListe();
      this.router.navigate(['/admin/mobilisations', m.id]);
    });
  }

  // ── Hors périmètre, à titre exceptionnel (16/12/2026) ──
  /** La crise dont on saisit le motif d'une intervention exceptionnelle. */
  exceptionPour: string | null = null;
  motifException = '';
  readonly motifMinimum = 10;

  get crisesDansPerimetre(): CriseACandidater[] {
    return this.crises.filter(c => c.situation?.dans_perimetre !== false);
  }

  get crisesHorsPerimetre(): CriseACandidater[] {
    return this.crises.filter(c => c.situation?.dans_perimetre === false);
  }

  ouvrirException(crise: CriseACandidater): void {
    this.exceptionPour = this.exceptionPour === crise.id ? null : crise.id;
    this.motifException = '';
  }

  mobiliserException(crise: CriseACandidater): void {
    const motif = this.motifException.trim();
    if (motif.length >= this.motifMinimum) this.mobiliser(crise, motif);
  }

  ouvrir(id: string): void {
    this.mobilisationService.lire(id).subscribe({
      next: m => this.charger(m),
      error: () => this.erreur = "Cette mobilisation n'est pas accessible.",
    });
  }

  private charger(m: Mobilisation): void {
    this.courante = m;
    if (m.campagne) {
      this.mobilisationService.presents(m.id).subscribe({ next: p => this.presents = p, error: () => {} });
    }
    if (this.modifiable) {
      this.mobilisationService.stock(m.id).subscribe({ next: s => this.stock = s, error: () => this.stock = [] });
      this.mobilisationService.parc(m.id).subscribe({ next: p => this.parc = p, error: () => this.parc = [] });
    }
    if (m.statut === 'ACCEPTEE') {
      this.pointService.getByCrise(m.crise).subscribe({
        next: pts => this.points = pts.map(p => ({ id: p.id!, nom: p.nom })),
        error: () => this.points = [],
      });
    }
  }

  noms(liste: { nom: string }[]): string { return liste.map(x => x.nom).join(', '); }

  get statut(): StatutMobilisation | null { return this.courante?.statut ?? null; }
  get modifiable(): boolean { return ['PREPARATION', 'PROPOSEE', 'ACCEPTEE'].includes(this.statut ?? ''); }

  /** Les étapes, pour le fil d'Ariane : faites, en cours, à venir. */
  get etapes(): { nom: string; etat: 'faite' | 'active' | 'a-venir' }[] {
    const ordre: StatutMobilisation[] = ['PREPARATION', 'PROPOSEE', 'ACCEPTEE', 'ENGAGEE', 'DEMOBILISEE'];
    const i = ordre.indexOf(this.statut ?? 'PREPARATION');
    return ['Appel et composition', 'Aide proposée', 'Aide acceptée', 'Engagée', 'Retour'].map((nom, k) => ({
      nom, etat: k < i ? 'faite' : k === i ? 'active' : 'a-venir',
    }));
  }

  // ── Appel ──
  lancerAppel(): void {
    const m = this.courante;
    if (!m) return;
    this.executer(this.mobilisationService.appel(m.id, {
      texte: this.texteAppel.trim() || undefined, periode_debut: this.periodeDebut, periode_fin: this.periodeFin,
    }), r => this.succes = `Appel envoyé${r.bilan ? ` à ${r.bilan['envoyes'] ?? 0} membre(s)` : ''}.`);
  }

  // ── Équipes ──
  basculerMembre(id: string): void {
    if (this.selectionMembres.has(id)) {
      this.selectionMembres.delete(id);
      if (this.chef === id) this.chef = null;
    } else {
      this.selectionMembres.add(id);
    }
  }

  get peutComposer(): boolean { return !!this.nomEquipe.trim() && this.selectionMembres.size > 0 && !this.enCours; }

  composerEquipe(): void {
    const m = this.courante;
    if (!m || !this.peutComposer) return;
    this.enCours = true;
    this.erreur = '';
    this.teamService.creerAvecMembres(m.institution, this.nomEquipe.trim(), Array.from(this.selectionMembres)).subscribe({
      next: r => {
        const chef = this.chef && this.selectionMembres.has(this.chef) ? this.chef : null;
        this.enCours = false;
        this.executer(this.mobilisationService.ajouterEquipe(m.id, r.team.id!, chef), () => {
          this.nomEquipe = '';
          this.selectionMembres.clear();
          this.chef = null;
          this.succes = r.refuses.length ? `Équipe composée ; ${r.refuses.length} personne(s) écartée(s).` : 'Équipe composée.';
        });
      },
      error: e => { this.enCours = false; this.erreur = e?.error?.error || "L'équipe n'a pas pu être composée."; },
    });
  }

  retirerEquipe(equipe: string): void {
    if (this.courante) this.executer(this.mobilisationService.retirerEquipe(this.courante.id, equipe));
  }

  // ── Matériel ──
  ajouterMateriel(): void {
    const m = this.courante;
    if (!m || !this.ligneStock || this.quantite <= 0) return;
    this.executer(this.mobilisationService.ajouterMateriel(m.id, {
      article: this.ligneStock.article, depot: this.ligneStock.depot, quantite: this.quantite,
      equipe: this.equipeDuMateriel,
    }), () => { this.ligneStock = null; this.quantite = 1; this.equipeDuMateriel = null; });
  }

  retirerMateriel(ligne: string): void {
    if (this.courante) this.executer(this.mobilisationService.retirerMateriel(this.courante.id, ligne));
  }

  // ── Véhicules du parc ──
  /** Les véhicules qu'on peut encore prendre : ni déjà prévus, ni en maintenance. */
  get parcLibre(): VehiculeDuParc[] {
    return this.parc.filter(v => !v.prevu && !v.indisponible);
  }

  ajouterVehicule(): void {
    const m = this.courante;
    if (!m || !this.vehiculeChoisi || !this.equipeDuVehicule) return;
    this.executer(this.mobilisationService.ajouterVehicule(m.id, this.vehiculeChoisi, this.equipeDuVehicule), r => {
      this.vehiculeChoisi = null;
      this.mobilisationService.parc(r.id).subscribe({ next: p => this.parc = p, error: () => {} });
      if (r.equipage_manquant?.length) {
        this.erreur = "Attention, l'équipe n'a pas tout l'équipage : " + this.texteManque(r.equipage_manquant) + '.';
      }
    });
  }

  retirerVehicule(ligne: string): void {
    const m = this.courante;
    if (!m) return;
    this.executer(this.mobilisationService.retirerVehicule(m.id, ligne), r =>
      this.mobilisationService.parc(r.id).subscribe({ next: p => this.parc = p, error: () => {} }));
  }

  texteManque(manque: EquipageManquant[]): string {
    return manque.map(x => `${x.manque} ${x.role}` + (x.qualifications.length
      ? ` (${x.qualifications.map(q => q.split(' — ')[0]).join(' + ')})` : '')).join(', ');
  }

  // ── Proposition ──
  basculerTheme(id: string): void {
    if (this.themesCoches.has(id)) this.themesCoches.delete(id); else this.themesCoches.add(id);
  }

  get peutProposer(): boolean {
    return this.statut === 'PREPARATION' && !!this.courante?.equipes.length && this.themesCoches.size > 0 && !this.enCours;
  }

  proposer(): void {
    const m = this.courante;
    if (!m || !this.peutProposer) return;
    this.executer(this.mobilisationService.proposer(m.id, Array.from(this.themesCoches), this.messageProposition.trim()),
      () => this.succes = 'Aide proposée : chaque commune concernée répond chez elle.');
  }

  // ── Validation, retour ──
  valider(): void {
    const m = this.courante;
    if (!m) return;
    const membres = m.equipes.reduce((n, e) => n + e.membres.length, 0);
    if (!confirm(`Valider la mobilisation ?\n\n${membres} bénévole(s) recevront leur ordre de départ, et le matériel sortira du stock.`)) return;
    this.executer(this.mobilisationService.valider(m.id, this.pointRendezVous, this.lieuRendezVous.trim()),
      r => this.succes = `Mobilisation engagée : ${r.bilan?.['ordres'] ?? 0} ordre(s) de départ envoyé(s).`);
  }

  demobiliser(equipe?: string): void {
    const m = this.courante;
    if (!m) return;
    if (!confirm(equipe ? 'Faire revenir cette équipe ?' : 'Démobiliser toute l\'association ? Le matériel revient au stock.')) return;
    this.executer(this.mobilisationService.demobiliser(m.id, equipe));
  }

  annuler(): void {
    const m = this.courante;
    if (!m || !confirm('Abandonner cette mobilisation ? Le matériel réservé est libéré.')) return;
    this.executer(this.mobilisationService.annuler(m.id));
  }

  private executer(appel: ReturnType<MobilisationService['lire']>, ensuite?: (m: Mobilisation) => void): void {
    this.enCours = true;
    this.erreur = '';
    this.succes = '';
    appel.subscribe({
      next: m => {
        this.enCours = false;
        if (this.courante?.id === m.id || !this.courante) this.charger(m);
        this.rafraichirListe();
        ensuite?.(m);
      },
      error: e => {
        this.enCours = false;
        this.erreur = e?.error?.error || e?.error?.detail || "L'opération n'a pas abouti.";
      },
    });
  }
}
