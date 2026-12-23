import { Component, OnInit, effect, inject, untracked } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { Observable, finalize } from 'rxjs';

import { PilotageService } from '../pilotage.service';
import { AuthService } from '../../auth/services/auth.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import {
  ActionCellule, ApercuFRAlert, CellulePilotageService, DecisionCellule, EtatPoints, InjectExercice, InstantaneReleve,
  JalonChronologie, MesureRetex, MoyensDisponibles, NouvelleAction, PosteCellule, PrioriteAction, RecueilFaits, ReleveCellule,
  Retex, SectionsPoint, SituationEnvisageable, StatutAction,
} from '../../services/cellule-pilotage.service';

type Onglet = 'decisions' | 'actions' | 'releve' | 'chronologie' | 'points' | 'retex' | 'alerte' | 'anticipation' | 'exercice';

const SECTIONS_VIDES = (): SectionsPoint => ({
  participants: '', contexte: '', bilan: '', situation: '', evolution: '', actions_en_cours: '', actions_a_prevoir: '',
  difficultes: '', besoins: '', communication: '', texte: '',
});
const RECUEIL_VIDE = (): RecueilFaits => ({
  appelant: '', fonction_appelant: '', quoi: '', qui: '', quand: '', ou: '', comment: '', mesures_prises: '', impact_humain: '',
  impact_activites: '', impact_image: '', presents_internes: '', presents_externes: '', sources_incertitudes: '',
});
const SITUATION_VIDE = (): SituationEnvisageable => ({
  situation: '', consequences: '', idee_manoeuvre: '', avantages: '', inconvenients: '', moyens_necessaires: '',
});

/**
 * Décisions, actions, relève, points de situation, chronologie, RETEX de la cellule
 * (23/11/2026), mis en conformité avec les guides le 29/11/2026 :
 * - actions avec priorité, moyens et poste chargé (tableau de suivi du guide PCS 2024, annexe 8) ;
 * - point de situation = compte rendu d'actions communales numéroté, à sections, avec les
 *   décisions de la réunion (relevé de décision de l'instruction Justice), en PDF, en message
 *   « je suis, je vois, je prévois, je fais, je demande » (guide des pompiers) et envoyé aux
 *   partenaires de l'annuaire ;
 * - recueil des faits et demande FR-Alert (onglet Alerte), anticipation, fiche d'animation
 *   d'exercice (crise d'essai), RETEX à chaud puis à froid avec son plan d'action ;
 * - relève d'un poste de la cellule.
 */
@Component({
  selector: 'app-pilotage-decisions',
  standalone: true,
  imports: [DatePipe, FormsModule],
  templateUrl: './pilotage-decisions.component.html',
  styleUrl: './pilotage-decisions.component.scss',
})
export class PilotageDecisionsComponent implements OnInit {
  readonly pilotage = inject(PilotageService);
  private readonly service = inject(CellulePilotageService);
  private readonly auth = inject(AuthService);
  private readonly contacts = inject(ContactInstitutionService);
  private readonly route = inject(ActivatedRoute);

  onglet: Onglet = 'decisions';
  decisions: DecisionCellule[] = [];
  actions: ActionCellule[] = [];
  seulementMiennes = false;
  releves: ReleveCellule[] = [];
  apercu: InstantaneReleve | null = null;
  pointsVigilance = '';
  posteReleve: PosteCellule | '' = '';
  membres: { id: string; nom: string }[] = [];
  erreur = '';
  message = '';

  chronologie: JalonChronologie[] = [];
  nouveauJalon = '';
  points: EtatPoints | null = null;
  apercuPoint: Record<string, any> | null = null;
  sections: SectionsPoint = SECTIONS_VIDES();
  decisionsDuPoint = new Set<string>();
  cadence: number | null = null;
  messageCompteRendu: { id: string; texte: string } | null = null;
  destinataires: { id: string; nom: string; categorie: string }[] = [];
  envoiPoint: { id: string; choisis: Set<string> } | null = null;

  retex: Retex | null = null;
  retexSaisie: Record<string, string> = { ce_qui_a_marche: '', ce_qui_a_manque: '', ameliorations: '', chaud_participants: '',
                                          chaud_appreciation: '', chaud_observations: '', vecu_equipe: '' };
  mesures: MesureRetex[] = [];
  nouvelleMesure: MesureRetex = { intitule: '', nature: 'CORRECTIVE', responsable: '', echeance: null };

  recueils: RecueilFaits[] = [];
  recueil: RecueilFaits = RECUEIL_VIDE();
  fr: (ApercuFRAlert & { nature: string; zone: string; consignes: string[]; vecteurs: string[]; message: string }) | null = null;

  situations: SituationEnvisageable[] = [];
  moyens: MoyensDisponibles | null = null;
  situation: SituationEnvisageable = SITUATION_VIDE();
  actionsRetenues: Record<string, NouvelleAction[]> = {};

  injects: InjectExercice[] = [];
  nouvelInject: InjectExercice = { heure_prevue: '', vecteur: 'Téléphone', destinataire: '', contenu: '', reaction_attendue: '', observation: '' };

  texte = '';
  nouvelles: NouvelleAction[] = [];
  envoi = false;

  readonly statuts: { valeur: StatutAction; libelle: string }[] = [
    { valeur: 'A_FAIRE', libelle: 'À faire' }, { valeur: 'EN_COURS', libelle: 'En cours' },
    { valeur: 'FAIT', libelle: 'Fait' }, { valeur: 'ABANDONNEE', libelle: 'Abandonnée' },
  ];
  readonly priorites: { valeur: PrioriteAction; libelle: string }[] = [
    { valeur: 'P1', libelle: 'P1 — immédiat' }, { valeur: 'P2', libelle: "P2 — dans l'heure" }, { valeur: 'P3', libelle: 'P3 — à programmer' },
  ];
  readonly postesCellule: { valeur: PosteCellule | ''; libelle: string }[] = [
    { valeur: '', libelle: 'Poste : —' }, { valeur: 'COORDINATION', libelle: 'Coordination' },
    { valeur: 'SOUTIEN', libelle: 'Soutien des populations' }, { valeur: 'LOGISTIQUE', libelle: 'Logistique et moyens' },
  ];
  /** Les sections du compte rendu d'actions communales (guide PCS 2024, annexe 8). */
  readonly champsPoint: { cle: keyof SectionsPoint; libelle: string; aide: string }[] = [
    { cle: 'participants', libelle: 'Participants', aide: 'Maire, responsables de poste…' },
    { cle: 'contexte', libelle: 'Contexte de la réunion', aide: 'Point programmé, ou ce qui a motivé la réunion' },
    { cle: 'bilan', libelle: 'Bilan humain et matériel', aide: 'Victimes, évacués, dégâts' },
    { cle: 'situation', libelle: 'Situation actuelle', aide: 'Ce que l\'on voit (je vois)' },
    { cle: 'evolution', libelle: 'Évolution possible', aide: 'Ce que l\'on prévoit (je prévois)' },
    { cle: 'actions_en_cours', libelle: 'Actions en cours', aide: 'Ce que l\'on fait (je fais)' },
    { cle: 'actions_a_prevoir', libelle: 'Actions à prévoir', aide: '' },
    { cle: 'difficultes', libelle: 'Difficultés', aide: 'Points bloquants' },
    { cle: 'besoins', libelle: 'Besoins', aide: 'Ce que l\'on demande (je demande)' },
    { cle: 'communication', libelle: 'Communication — éléments de langage', aide: 'Messages à tenir, harmonisés avec la préfecture' },
    { cle: 'texte', libelle: 'Observations', aide: '' },
  ];
  readonly champsRecueil: { cle: keyof RecueilFaits; libelle: string }[] = [
    { cle: 'appelant', libelle: 'Appelant' }, { cle: 'fonction_appelant', libelle: 'Fonction' },
    { cle: 'quoi', libelle: 'Quoi ? Nature de l\'évènement' }, { cle: 'qui', libelle: 'Qui ? Entités concernées' },
    { cle: 'quand', libelle: 'Quand ?' }, { cle: 'ou', libelle: 'Où ? Localisation' },
    { cle: 'comment', libelle: 'Comment ? Origine, causes' }, { cle: 'mesures_prises', libelle: 'Mesures déjà prises' },
    { cle: 'impact_humain', libelle: 'Premier impact humain' }, { cle: 'impact_activites', libelle: 'Premier impact sur les activités' },
    { cle: 'impact_image', libelle: 'Premier impact image' }, { cle: 'presents_internes', libelle: 'Présents sur site (internes)' },
    { cle: 'presents_externes', libelle: 'Présents sur site (secours, forces de l\'ordre, médias)' },
    { cle: 'sources_incertitudes', libelle: 'Sources et incertitudes' },
  ];
  readonly genres: Record<string, string> = {
    JALON: 'Jalon', DECISION: 'Décision', CENTRE: 'Centre', MISSION: 'Mission', POINT: 'Point', RELEVE: 'Relève', CRISE: 'Crise',
    POSTURE: 'Posture', DOS: 'Direction', RECUEIL: 'Alerte', FR_ALERTE: 'FR-Alert', MESURE: 'RETEX', INJECT: 'Exercice',
    POSTE: 'Poste', ANTICIPATION: 'Anticipation',
  };

  /** La crise pour laquelle cet écran est chargé ; `undefined` tant que rien n'a été lu. */
  private criseChargee: string | null | undefined = undefined;
  /** Les envois en vol, par bouton : un second toucher n'envoie pas deux fois. */
  private readonly envois = new Set<string>();

  constructor() {
    // À l'ouverture, puis à chaque autre crise choisie dans l'en-tête. Tout ce qui a été lu ou
    // prérempli pour la crise quittée est remis à zéro avant de relire : un compte rendu ou une
    // demande FR-Alert ne part jamais sous une crise avec les chiffres d'une autre.
    effect(() => {
      const crise = this.pilotage.criseId();
      untracked(() => {
        if (crise === this.criseChargee) return;
        const changement = this.criseChargee !== undefined;
        this.criseChargee = crise;
        if (changement) this.remettreAZero();
        if (!crise) return;
        this.charger();
        this.changerOnglet(this.onglet);
      });
    });
  }

  /** Vide ce qui vient du serveur ou en a été prérempli. Les textes en cours de frappe (une
   * décision, un jalon, une fiche de recueil) restent : la personne les a sous les yeux. */
  private remettreAZero(): void {
    this.erreur = ''; this.message = '';
    this.decisions = []; this.actions = []; this.releves = []; this.apercu = null;
    this.chronologie = [];
    this.points = null; this.apercuPoint = null; this.sections = SECTIONS_VIDES(); this.decisionsDuPoint.clear();
    this.cadence = null; this.messageCompteRendu = null; this.destinataires = []; this.envoiPoint = null;
    this.retex = null; Object.keys(this.retexSaisie).forEach(k => this.retexSaisie[k] = ''); this.mesures = [];
    this.recueils = []; this.fr = null;
    this.situations = []; this.moyens = null; this.actionsRetenues = {};
    this.injects = [];
  }

  /** Vrai pendant l'envoi de ce bouton (voir `envoyer`). */
  occupe(geste: string): boolean { return this.envois.has(geste); }

  /** Lance un envoi une seule fois : tant qu'il est en vol, un nouveau toucher ne fait rien. */
  private envoyer<T>(geste: string, appel: Observable<T>, suite: (reponse: T) => void): void {
    if (this.envois.has(geste)) return;
    this.envois.add(geste);
    appel.pipe(finalize(() => this.envois.delete(geste)))
      .subscribe({ next: suite, error: e => this.erreur = this.texteErreur(e) });
  }

  ngOnInit(): void {
    const demande = this.route.snapshot?.queryParamMap?.get('onglet') as Onglet | null;
    // Si la crise n'est pas encore lue, l'effet chargera l'onglet demandé avec elle.
    if (demande) { if (this.criseChargee) this.changerOnglet(demande); else this.onglet = demande; }
    const institution = this.auth.getCurrentUser()?.institution_id;
    if (institution) {
      this.contacts.getForInstitution(institution).subscribe({
        next: cs => this.membres = cs.filter(c => c.actif && c.utilisateur)
          .map(c => ({ id: c.utilisateur, nom: c.utilisateur_nom || c.utilisateur_email || 'Membre' }))
          .sort((a, b) => a.nom.localeCompare(b.nom)),
        error: () => { this.membres = []; },
      });
    }
  }

  get crise(): string | null { return this.pilotage.criseId(); }
  get essai(): boolean { return !!this.pilotage.crise()?.essai; }

  charger(): void {
    const crise = this.crise;
    if (!crise) return;
    this.erreur = '';
    const pour = this.pourLaCrise(crise);
    this.service.decisions(crise).subscribe({ next: pour(d => this.decisions = d), error: pour(e => this.erreur = this.texteErreur(e)) });
    this.service.actions(crise, this.seulementMiennes).subscribe({ next: pour(a => this.actions = a), error: () => {} });
    this.service.releves(crise).subscribe({ next: pour(r => this.releves = r), error: () => {} });
  }

  /** Enveloppe le traitement d'une réponse : arrivée après un changement de crise, elle est ignorée. */
  private pourLaCrise(crise: string): <T>(traiter: (valeur: T) => void) => (valeur: T) => void {
    return traiter => valeur => { if (this.crise === crise) traiter(valeur); };
  }

  changerOnglet(o: Onglet): void {
    this.onglet = o;
    this.message = '';
    const crise = this.crise;
    if (!crise) return;
    const pour = this.pourLaCrise(crise);
    const erreur = pour((e: any) => this.erreur = this.texteErreur(e));
    if (o === 'releve') this.service.apercuReleve(crise).subscribe({ next: pour(a => this.apercu = a), error: () => {} });
    if (o === 'chronologie') this.service.chronologie(crise).subscribe({ next: pour(c => this.chronologie = c), error: erreur });
    if (o === 'points') {
      this.service.points(crise).subscribe({ next: pour(p => { this.points = p; this.cadence = p.cadence_h; }), error: erreur });
      this.service.apercuPoint(crise).subscribe({ next: pour(a => { this.apercuPoint = a; this.preremplir(a); }), error: () => {} });
      this.service.destinatairesCompteRendu(crise).subscribe({ next: pour(d => this.destinataires = d), error: () => {} });
    }
    if (o === 'retex') {
      this.service.retex(crise).subscribe({
        next: pour(r => {
          this.retex = r;
          if (r.retex) Object.keys(this.retexSaisie).forEach(k => this.retexSaisie[k] = (r.retex as any)[k] || '');
        }),
        error: erreur,
      });
      this.service.mesures(crise).subscribe({ next: pour(m => this.mesures = m), error: () => {} });
    }
    if (o === 'alerte') {
      this.service.recueils(crise).subscribe({ next: pour(r => this.recueils = r), error: erreur });
      this.service.apercuFRAlert(crise).subscribe({
        next: pour(a => this.fr = { ...a, nature: a.type_evenement.toUpperCase(), zone: '', consignes: ['', '', ''], vecteurs: ['DIFFUSION_CELLULAIRE'], message: '' }),
        error: () => {},
      });
    }
    if (o === 'anticipation') {
      this.service.situations(crise).subscribe({ next: pour(r => { this.situations = r.situations; this.moyens = r.moyens_disponibles; }), error: erreur });
    }
    if (o === 'exercice') this.service.injects(crise).subscribe({ next: pour(i => this.injects = i), error: erreur });
  }

  // ── Décisions et actions ─────────────────────────────────────────────
  ajouterAction(): void { this.nouvelles.push({ intitule: '', responsable: null, responsable_libre: '', echeance: null, priorite: 'P2', moyens: '', poste: '' }); }
  retirerAction(i: number): void { this.nouvelles.splice(i, 1); }

  private actionsSaisies(liste: NouvelleAction[]): NouvelleAction[] {
    return liste.filter(a => a.intitule.trim()).map(a => ({
      intitule: a.intitule.trim(), responsable: a.responsable || null,
      responsable_libre: a.responsable ? '' : (a.responsable_libre || '').trim(),
      echeance: a.echeance ? new Date(a.echeance).toISOString() : null,
      priorite: a.priorite || 'P2', moyens: (a.moyens || '').trim(), poste: a.poste || '',
    }));
  }

  decider(): void {
    const crise = this.crise;
    if (!crise || !this.texte.trim() || this.envoi) return;
    this.envoi = true;
    const actions = this.actionsSaisies(this.nouvelles);
    this.service.decider(crise, this.texte.trim(), actions).subscribe({
      next: d => {
        this.decisions = [d, ...this.decisions];
        this.texte = ''; this.nouvelles = []; this.envoi = false;
        this.message = `Décision enregistrée${actions.length ? `, ${actions.length} action(s)` : ''}, inscrite à la main courante.`;
        this.service.actions(crise, this.seulementMiennes).subscribe(a => this.actions = a);
      },
      error: e => { this.envoi = false; this.erreur = this.texteErreur(e); },
    });
  }

  changerStatut(a: ActionCellule, statut: StatutAction): void {
    this.service.modifierAction(a.id, { statut }).subscribe({
      next: maj => {
        Object.assign(a, maj);
        this.decisions.forEach(d => d.actions.forEach(x => { if (x.id === maj.id) Object.assign(x, maj); }));
      },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  basculerMiennes(): void {
    this.seulementMiennes = !this.seulementMiennes;
    if (this.crise) this.service.actions(this.crise, this.seulementMiennes).subscribe(a => this.actions = a);
  }

  /** Tableau de suivi : priorité, puis échéance. */
  get actionsTriees(): ActionCellule[] {
    const rang = (a: ActionCellule) => (a.statut === 'FAIT' || a.statut === 'ABANDONNEE' ? 9 : 0) + Number((a.priorite || 'P2').slice(1));
    return [...this.actions].sort((a, b) => rang(a) - rang(b) || (a.echeance || '9').localeCompare(b.echeance || '9'));
  }

  get enRetard(): number { return this.actions.filter(a => a.en_retard).length; }

  // ── Relève ───────────────────────────────────────────────────────────
  rediger(): void {
    if (!this.crise) return;
    this.envoyer('releve', this.service.rediger(this.crise, this.pointsVigilance, this.posteReleve),
      r => { this.releves = [r, ...this.releves]; this.pointsVigilance = ''; this.message = 'Relève rédigée : elle attend d’être reprise par la personne qui arrive.'; });
  }

  reprendre(r: ReleveCellule): void {
    this.service.reprendre(r.id).subscribe({
      next: maj => { Object.assign(r, maj); this.message = r.poste ? `Relève reprise : vous tenez le poste ${r.poste_libelle}.` : 'Relève reprise.'; },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  // ── Points de situation = comptes rendus d'actions communales ─────────
  /** Les sections se préremplissent de ce que l'application sait déjà ; on corrige. */
  private preremplir(a: Record<string, any>): void {
    if (this.sections.bilan || this.sections.actions_en_cours) return;
    const c = a['chiffres'] || {};
    const accueil = a['accueil'];
    this.sections.bilan = [
      `${c.dossiers_ouverts ?? 0} dossiers ouverts dont ${c.dossiers_urgents ?? 0} urgents`,
      accueil ? `${accueil.presents ?? 0} personnes accueillies` : '',
      a['degats'] ? `${a['degats'].evalues ?? 0} biens évalués` : '',
    ].filter(Boolean).join(' ; ') + '.';
    const ouvertes: any[] = a['actions_ouvertes_detail'] || [];
    if (ouvertes.length) this.sections.actions_en_cours = ouvertes.map(x => `${x.intitule} (${x.responsable || '—'}, ${x.statut})`).join('\n');
  }

  get decisionsSansPoint(): DecisionCellule[] { return this.decisions.filter(d => !d.point).slice(0, 15); }

  basculerDecisionDuPoint(id: string): void {
    if (this.decisionsDuPoint.has(id)) this.decisionsDuPoint.delete(id); else this.decisionsDuPoint.add(id);
  }

  diffuserPoint(): void {
    const crise = this.crise;
    if (!crise) return;
    this.envoyer('point', this.service.diffuserPoint(crise, this.sections, [...this.decisionsDuPoint]), p => {
      this.pilotage.rafraichirTerrain();
      if (this.crise !== crise) return;   // une autre crise a été choisie pendant l'envoi
      this.sections = SECTIONS_VIDES(); this.decisionsDuPoint.clear();
      this.charger(); this.changerOnglet('points');
      this.message = `Compte rendu n° ${p.numero} diffusé et inscrit à la main courante.`;
    });
  }

  fixerCadence(): void {
    if (!this.crise) return;
    this.service.cadence(this.crise, this.cadence || null).subscribe({
      next: r => { this.message = r.cadence_h ? `Rappel d’un point de situation toutes les ${r.cadence_h} h.` : 'Plus de rappel de point de situation.';
                   this.pilotage.rafraichirTerrain(); this.changerOnglet('points'); },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  telechargerCompteRendu(id: string, numero: number | null): void {
    this.service.pdfCompteRendu(id).subscribe({
      next: b => this.enregistrer(b, `compte-rendu-${numero ?? 'x'}.pdf`),
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  afficherMessage(id: string): void {
    this.service.messageCompteRendu(id).subscribe({ next: r => this.messageCompteRendu = { id, texte: r.message }, error: e => this.erreur = this.texteErreur(e) });
  }

  copierMessage(): void {
    if (this.messageCompteRendu) navigator.clipboard?.writeText(this.messageCompteRendu.texte).then(() => this.message = 'Message copié.').catch(() => {});
  }

  ouvrirEnvoi(id: string): void { this.envoiPoint = { id, choisis: new Set() }; }

  basculerDestinataire(id: string): void {
    if (!this.envoiPoint) return;
    if (this.envoiPoint.choisis.has(id)) this.envoiPoint.choisis.delete(id); else this.envoiPoint.choisis.add(id);
  }

  envoyerCompteRendu(): void {
    if (!this.envoiPoint?.choisis.size) return;
    this.envoyer('envoi', this.service.envoyerCompteRendu(this.envoiPoint.id, [...this.envoiPoint.choisis]),
      r => { this.message = `Compte rendu envoyé à : ${r.envoye_a}.`; this.envoiPoint = null; });
  }

  // ── Chronologie ──────────────────────────────────────────────────────
  ajouterJalon(): void {
    if (!this.crise || !this.nouveauJalon.trim()) return;
    this.envoyer('jalon', this.service.ajouterJalon(this.crise, this.nouveauJalon.trim()),
      () => { this.nouveauJalon = ''; this.changerOnglet('chronologie'); });
  }

  // ── Alerte : recueil des faits, FR-Alert ─────────────────────────────
  enregistrerRecueil(): void {
    const crise = this.crise;
    if (!crise || !this.recueil.quoi.trim()) return;
    this.envoyer('recueil', this.service.ajouterRecueil(crise, this.recueil), r => {
      if (this.crise === crise) this.recueils = [r, ...this.recueils];
      this.recueil = RECUEIL_VIDE(); this.message = 'Recueil des faits enregistré et inscrit à la main courante.';
    });
  }

  composerMessageFR(): void {
    const crise = this.crise;
    if (!crise || !this.fr) return;
    this.service.messageFRAlert(crise, { nature: this.fr.nature, commune: this.fr.commune, zone: this.fr.zone, consignes: this.fr.consignes })
      .subscribe({ next: r => { if (this.fr && this.crise === crise) this.fr.message = r.message; }, error: e => this.erreur = this.texteErreur(e) });
  }

  get limiteFR(): number {
    if (!this.fr) return 600;
    return this.fr.vecteurs.includes('SMS') ? this.fr.limites.SMS : this.fr.limites.DIFFUSION_CELLULAIRE;
  }

  basculerVecteur(v: string): void {
    if (!this.fr) return;
    this.fr.vecteurs = this.fr.vecteurs.includes(v) ? this.fr.vecteurs.filter(x => x !== v) : [...this.fr.vecteurs, v];
  }

  telechargerFR(): void {
    if (!this.crise || !this.fr) return;
    const { limites, prefecture, consignes, nature, zone, commune, ...donnees } = this.fr;
    this.service.pdfFRAlert(this.crise, donnees).subscribe({
      next: b => this.enregistrer(b, 'demande-fr-alert.pdf'),
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  get mailtoFR(): string {
    if (!this.fr) return '';
    const a = this.fr.prefecture.map(p => p.email).join(',');
    const sujet = encodeURIComponent(`Demande de déclenchement FR-Alert — ${this.fr.commune}`);
    const corps = encodeURIComponent(`Madame, Monsieur,\n\nVeuillez trouver ci-jointe la fiche de demande de déclenchement de FR-Alert.\n\n${this.fr.message}\n\nJe vous appelle pour confirmer la réception.\n\n${this.fr.demandeur}`);
    return `mailto:${a}?subject=${sujet}&body=${corps}`;
  }

  frEnvoyee(): void {
    if (!this.crise || !this.fr) return;
    this.envoyer('fr', this.service.frAlertEnvoyee(this.crise, this.fr.message),
      r => this.message = `Demande FR-Alert inscrite à la main courante (n° ${r.numero}).`);
  }

  // ── Anticipation ─────────────────────────────────────────────────────
  ajouterSituation(): void {
    if (!this.crise || !this.situation.situation.trim()) return;
    this.service.ajouterSituation(this.crise, this.situation).subscribe({
      next: s => { this.situations = [s, ...this.situations]; this.situation = SITUATION_VIDE(); },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  actionsDe(s: SituationEnvisageable): NouvelleAction[] {
    return this.actionsRetenues[s.id!] ||= [{ intitule: '', responsable_libre: '', priorite: 'P2', poste: '', moyens: '' }];
  }

  retenir(s: SituationEnvisageable): void {
    this.envoyer('retenir:' + s.id, this.service.retenirSituation(s.id!, this.actionsSaisies(this.actionsDe(s))),
      maj => { Object.assign(s, maj); this.message = 'Situation retenue : décision et actions créées, inscrites à la main courante.'; this.charger(); });
  }

  // ── RETEX ────────────────────────────────────────────────────────────
  enregistrerRetex(): void {
    if (!this.crise) return;
    this.service.enregistrerRetex(this.crise, this.retexSaisie).subscribe({
      next: () => { this.message = 'Retour d’expérience enregistré.'; this.changerOnglet('retex'); },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  ajouterMesure(): void {
    if (!this.crise || !this.nouvelleMesure.intitule.trim()) return;
    this.service.ajouterMesure(this.crise, { ...this.nouvelleMesure, echeance: this.nouvelleMesure.echeance || null }).subscribe({
      next: m => { this.mesures = [...this.mesures, m]; this.nouvelleMesure = { intitule: '', nature: 'CORRECTIVE', responsable: '', echeance: null }; },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  changerStatutMesure(m: MesureRetex, statut: string): void {
    this.service.modifierMesure(m.id!, { statut: statut as MesureRetex['statut'] }).subscribe({ next: maj => Object.assign(m, maj), error: e => this.erreur = this.texteErreur(e) });
  }

  integrerMesure(m: MesureRetex): void {
    this.service.integrerMesure(m.id!).subscribe({
      next: maj => { Object.assign(m, maj); this.message = 'Mesure intégrée au plan : une ligne est ajoutée au tableau des mises à jour du PCS.'; },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  // ── Exercice ─────────────────────────────────────────────────────────
  ajouterInject(): void {
    if (!this.crise || !this.nouvelInject.contenu.trim() || !this.nouvelInject.heure_prevue) return;
    this.service.ajouterInject(this.crise, { ...this.nouvelInject, heure_prevue: new Date(this.nouvelInject.heure_prevue).toISOString() }).subscribe({
      next: i => { this.injects = [...this.injects, i].sort((a, b) => a.heure_prevue.localeCompare(b.heure_prevue));
                   this.nouvelInject = { ...this.nouvelInject, contenu: '', reaction_attendue: '', destinataire: '' }; },
      error: e => this.erreur = this.texteErreur(e),
    });
  }

  jouer(i: InjectExercice): void {
    this.service.jouerInject(i.id!).subscribe({ next: maj => Object.assign(i, maj), error: e => this.erreur = this.texteErreur(e) });
  }

  noterObservation(i: InjectExercice): void {
    this.service.modifierInject(i.id!, { observation: i.observation }).subscribe({ next: () => this.message = 'Observation enregistrée.', error: e => this.erreur = this.texteErreur(e) });
  }

  // ── Outils ───────────────────────────────────────────────────────────
  duree(min: number | null): string {
    if (min === null || min === undefined) return '—';
    return min >= 60 ? `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, '0')}` : `${min} min`;
  }

  imprimer(): void { window.print(); }

  private enregistrer(blob: Blob, nom: string): void {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = nom; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  /** Le motif donné par le serveur, sinon ce qui s'est passé (réseau, serveur, session finie). */
  private texteErreur(e: { error?: { error?: string; detail?: string } }): string {
    return e?.error?.error || e?.error?.detail || this.pilotage.motif(e);
  }
}
