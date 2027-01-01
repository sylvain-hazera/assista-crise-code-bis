import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';

import { CrisisService } from '../../services/crisis.service';
import { TeamService } from '../../services/team.service';
import { Crisis } from '../../shared/models/crisis.model';
import { Team, teamDisplayName } from '../../shared/models/team.model';
import { PointPickerComponent } from '../../shared/components/common/point-picker/point-picker.component';
import { CarteAnimauxComponent } from '../../shared/components/common/carte-animaux/carte-animaux.component';
import {
  AccueilAnimaux, AutonomieEvacuation, ChoixElevage, ESPECES_PAR_DEFAUT, ElevageService, EspeceElevage, LIBELLE_ETAPE,
  LigneOrdre, LotAnimaux, NiveauOrdre, OrdreEvacuationAnimaux, ReferenceElevage, ReponseOrdre, SaisieLot, SignalementAnimaux,
  SyntheseAnimaux, TransfertAnimaux, TypeAccueil, ecartTransfert, etapeSuivante, messageErreurElevage,
  Citerne, EtatElectricite, LIBELLES_ELECTRICITE, LIBELLES_NATURE_LIVRAISON, LIBELLE_ETAPE_LIVRAISON, LivraisonAnimaux,
  MaintenuSynthese, NatureLivraison, autonomieEvacuation, dureeLisible, etapeLivraisonSuivante, uniteLivraison,
  accueilDisponible, depuisJours, TYPES_AVEC_PRE, TYPES_AVEC_BATIMENT, estimationPre,
} from '../../services/elevage.service';
import { SuivisElevageComponent } from '../../shared/components/common/suivis-elevage/suivis-elevage.component';
import { BadgeAutonomieComponent } from '../../shared/components/common/carte-animaux/badge-autonomie.component';
import { reponsePerdue } from '../../shared/utils/reponse-perdue';

export type OngletElevage = 'registre' | 'accueils' | 'crise';

/** Le maintien sur place d'un lot, tel qu'on le règle depuis sa fiche. */
export interface FormulaireMaintien {
  electricite: EtatElectricite;
  groupe_puissance_kva: number | null;
  groupe_conso_l_h: number | null;
  carburant_capacite_l: number | null;
  eau_capacite_l: number | null;
  eau_potable_requise: boolean;
}

/** Une rotation de noria à prévoir. */
export interface FormulaireLivraison {
  lot: string;
  nature: NatureLivraison;
  quantite: number | null;
  prevue_pour: string;
  offre: string;
  equipe: string;
  conducteur: string;
  vehicule: string;
  provenance: string;
  commentaire: string;
}

export function formulaireLivraisonVide(lot = '', nature: NatureLivraison = 'EAU'): FormulaireLivraison {
  return { lot, nature, quantite: null, prevue_pour: '', offre: '', equipe: '', conducteur: '', vehicule: '', provenance: '', commentaire: '' };
}

/** Le formulaire d'un lot, déclaré par la collectivité pour un éleveur. */
export interface FormulaireLot {
  espece: EspeceElevage | '';
  nombre_tetes: number | null;
  nom: string;
  lieu_dit: string;
  latitude: number | null;
  longitude: number | null;
  detenteur_nom: string;
  detenteur_telephone: string;
  detenteur_email: string;
  second_contact: string;
  identifiants: string;
  autonomie: AutonomieEvacuation;
  moyens_propres: string;
  destination_prevue: string;
  eau_litres_jour: number | null;
  nourriture_kg_jour: number | null;
  precisions: string;
}

export interface FormulaireAccueil {
  nom: string;
  type_accueil: TypeAccueil;
  latitude: number | null;
  longitude: number | null;
  adresse: string;
  capacites: Record<string, number | null>;
  surface_ha: number | null;
  eau_sur_place: boolean;
  cloture: boolean;
  abri: boolean;
  contact_nom: string;
  contact_telephone: string;
  commentaire: string;
}

export interface FormulaireTransfert {
  lot: string;
  tetes_prevues: number | null;
  sens: 'ALLER' | 'RETOUR';
  accueil: string;
  destination_libre: string;
  equipe: string;
  conducteur: string;
  vehicule: string;
  identifiants: string;
  commentaire: string;
}

/** Ce qu'on saisit pour faire avancer un transfert : les têtes comptées et la personne. */
export interface SaisieAvancement { tetes: number | null; personne: string; }

export function formulaireLotVide(): FormulaireLot {
  return {
    espece: '', nombre_tetes: null, nom: '', lieu_dit: '', latitude: null, longitude: null, detenteur_nom: '',
    detenteur_telephone: '', detenteur_email: '', second_contact: '', identifiants: '', autonomie: 'INCONNUE',
    moyens_propres: '', destination_prevue: '', eau_litres_jour: null, nourriture_kg_jour: null, precisions: '',
  };
}

function formulaireAccueilVide(): FormulaireAccueil {
  return {
    nom: '', type_accueil: 'PRE', latitude: null, longitude: null, adresse: '', capacites: {}, surface_ha: null,
    eau_sur_place: false, cloture: false, abri: false, contact_nom: '', contact_telephone: '', commentaire: '',
  };
}

function formulaireTransfertVide(): FormulaireTransfert {
  return { lot: '', tetes_prevues: null, sens: 'ALLER', accueil: '', destination_libre: '', equipe: '', conducteur: '',
           vehicule: '', identifiants: '', commentaire: '' };
}

/** Le détenteur doit être rappelé : ni prévenu par l'application, ni réponse. */
export function aAppeler(l: LigneOrdre): boolean { return !l.prevenu_le && !l.reponse; }

/**
 * Animaux d'élevage (12/12/2026) — la page de la collectivité.
 *
 * - Registre : les lots du territoire sur une carte et en liste ; la mairie déclare pour un
 *   éleveur sans compte, confirme les effectifs (relance annuelle), retire un lot.
 * - Lieux d'accueil : prés, box, stabulations ; ceux proposés par des particuliers attendent la
 *   validation, et seuls les validés reçoivent des transferts.
 * - Pilotage de crise : chiffres par espèce, ordre d'évacuation (préparer, évacuer, retour),
 *   réponses des détenteurs et ceux à appeler, transferts (chargé → en route → arrivé, écart
 *   compté), alertes de mélange sanitaire, signalements d'animaux divagants, morts, blessés.
 */
@Component({
  selector: 'app-animaux-elevage',
  standalone: true,
  imports: [CommonModule, FormsModule, PointPickerComponent, CarteAnimauxComponent, BadgeAutonomieComponent, SuivisElevageComponent],
  templateUrl: './animaux-elevage.component.html',
  styleUrl: './animaux-elevage.component.scss',
})
export class AnimauxElevageComponent implements OnInit {
  private service = inject(ElevageService);
  private crisisService = inject(CrisisService);
  private teamService = inject(TeamService);
  private route = inject(ActivatedRoute);

  onglet: OngletElevage = 'registre';
  erreur: string | null = null;
  info: string | null = null;
  enCours: string | null = null;

  reference: ReferenceElevage | null = null;

  // ── Registre ──
  lots: LotAnimaux[] = [];
  chargementLots = false;
  filtreEspece = '';
  filtreEtat = '';
  filtreAVerifier = false;
  lotChoisi: string | null = null;
  formulaireLotOuvert = false;
  lotEnEdition: LotAnimaux | null = null;
  formLot: FormulaireLot = formulaireLotVide();

  // ── Lieux d'accueil ──
  accueils: AccueilAnimaux[] = [];
  formulaireAccueilOuvert = false;
  formAccueil: FormulaireAccueil = formulaireAccueilVide();

  // ── Pilotage de crise ──
  crises: Crisis[] = [];
  criseId: string | null = null;
  synthese: SyntheseAnimaux | null = null;
  ordres: OrdreEvacuationAnimaux[] = [];
  transferts: TransfertAnimaux[] = [];
  signalements: SignalementAnimaux[] = [];
  lotsCrise: LotAnimaux[] = [];
  equipes: Team[] = [];
  niveauOrdre: NiveauOrdre = 'PREPARER';
  messageOrdre = '';
  reponsesSaisies: Record<string, { reponse: ReponseOrdre | ''; destination: string; commentaire: string }> = {};
  formulaireTransfertOuvert = false;
  formTransfert: FormulaireTransfert = formulaireTransfertVide();
  avancements: Record<string, SaisieAvancement> = {};
  candidats: Record<string, LotAnimaux[]> = {};

  // ── Maintien sur place et norias (12/12/2026) ──
  livraisons: LivraisonAnimaux[] = [];
  /** Le lot dont on relève les cuves, et ce qu'on y lit. */
  releveOuvert: string | null = null;
  releve: { carburant_stock_l: number | null; eau_stock_l: number | null } = { carburant_stock_l: null, eau_stock_l: null };
  /** Rotation en préparation. */
  formulaireLivraisonOuvert = false;
  formLivraison: FormulaireLivraison = formulaireLivraisonVide();
  citernes: Citerne[] = [];
  avancementsLivraison: Record<string, { quantite: number | null; personne: string }> = {};
  /** Fiche lot du registre : le maintien sur place en cours de réglage. */
  maintienOuvert: string | null = null;
  formMaintien: FormulaireMaintien = { electricite: 'INCONNU', groupe_puissance_kva: null, groupe_conso_l_h: null,
                                       carburant_capacite_l: null, eau_capacite_l: null, eau_potable_requise: false };
  readonly libellesElectricite = LIBELLES_ELECTRICITE;
  readonly libellesNature = LIBELLES_NATURE_LIVRAISON;
  readonly libelleEtapeLivraison = LIBELLE_ETAPE_LIVRAISON;
  readonly electricites: EtatElectricite[] = ['RESEAU', 'GROUPE', 'COUPEE', 'INCONNU'];
  readonly natures: NatureLivraison[] = ['EAU', 'GAZOLE', 'FOURRAGE', 'ALIMENT', 'GROUPE'];
  readonly duree = dureeLisible;
  readonly unite = uniteLivraison;

  readonly etats: ChoixElevage[] = [
    { code: 'EN_PLACE', libelle: 'En place' }, { code: 'A_EVACUER', libelle: 'À évacuer' },
    { code: 'EN_COURS', libelle: 'Évacuation en cours' }, { code: 'EVACUE', libelle: 'Évacué' },
    { code: 'MIS_A_L_ABRI', libelle: 'Mis à l\'abri sur place' }, { code: 'RETOURNE', libelle: 'Retourné' },
  ];
  readonly niveaux: { code: NiveauOrdre; libelle: string }[] = [
    { code: 'PREPARER', libelle: 'Se préparer' }, { code: 'EVACUER', libelle: 'Évacuer' }, { code: 'RETOUR', libelle: 'Retour autorisé' },
  ];
  readonly reponsesParDefaut: ChoixElevage[] = [
    { code: 'AUTONOME', libelle: 'J\'évacue moi-même' }, { code: 'BESOIN_AIDE', libelle: 'Besoin d\'aide' },
    { code: 'NON_EVACUABLE', libelle: 'Ne peut pas évacuer' }, { code: 'DEJA_PARTI', libelle: 'Déjà à l\'abri' },
    { code: 'RECU', libelle: 'Message reçu' },
  ];
  readonly autonomiesParDefaut: ChoixElevage[] = [
    { code: 'AUTONOME', libelle: 'Autonome' }, { code: 'AIDE_PARTIELLE', libelle: 'Aide partielle' },
    { code: 'AIDE_TOTALE', libelle: 'Aide totale' }, { code: 'NON_EVACUABLE', libelle: 'Non évacuable' },
    { code: 'INCONNUE', libelle: 'Inconnue' },
  ];
  readonly typesAccueilParDefaut: ChoixElevage[] = [
    { code: 'PRE', libelle: 'Pré' }, { code: 'BOX', libelle: 'Box' }, { code: 'STABULATION', libelle: 'Stabulation' },
    { code: 'MIXTE', libelle: 'Mixte' },
  ];
  readonly libelleEtape = LIBELLE_ETAPE;
  readonly nomEquipe = teamDisplayName;

  get especes(): ChoixElevage[] { return this.reference?.especes ?? ESPECES_PAR_DEFAUT; }
  get autonomies(): ChoixElevage[] { return this.reference?.autonomies ?? this.autonomiesParDefaut; }
  get typesAccueil(): ChoixElevage[] { return this.reference?.types_accueil ?? this.typesAccueilParDefaut; }
  get reponses(): ChoixElevage[] { return this.reference?.reponses_ordre ?? this.reponsesParDefaut; }

  get accueilsAValider(): AccueilAnimaux[] { return this.accueils.filter(a => !a.valide); }
  get accueilsValides(): AccueilAnimaux[] { return this.accueils.filter(a => a.valide); }
  /** Filtre « à reconfirmer » du tableau des lieux validés. */
  seulementAReconfirmer = false;
  get accueilsValidesAffiches(): AccueilAnimaux[] {
    return this.seulementAReconfirmer ? this.accueilsValides.filter(a => a.fraicheur?.a_confirmer) : this.accueilsValides;
  }
  get nombreAReconfirmer(): number { return this.accueilsValides.filter(a => a.fraicheur?.a_confirmer).length; }
  get ordreCourant(): OrdreEvacuationAnimaux | null {
    return [...this.ordres].sort((a, b) => b.date_emission.localeCompare(a.date_emission))[0] ?? null;
  }
  get transfertsEnCours(): TransfertAnimaux[] {
    return this.transferts.filter(t => t.statut === 'PREVU' || t.statut === 'CHARGE' || t.statut === 'EN_ROUTE');
  }
  get maintenus(): MaintenuSynthese[] { return this.synthese?.maintenus ?? []; }
  /** L'élevage à livrer : ceux maintenus sur place, plus celui qu'on a choisi depuis son suivi. */
  get choixLivraison(): { lot: string; libelle: string }[] {
    const liste = this.maintenus.map(m => ({ lot: m.lot, libelle: `${m.nom || m.espece_libelle} · ${m.detenteur_nom}` }));
    const choisi = this.lotsCrise.find(l => l.id === this.formLivraison.lot);
    if (choisi && !liste.some(l => l.lot === choisi.id)) {
      liste.push({ lot: choisi.id, libelle: `${choisi.nom || choisi.espece_libelle} · ${choisi.detenteur_nom}` });
    }
    return liste;
  }
  get livraisonsEnCours(): LivraisonAnimaux[] {
    return this.livraisons.filter(l => l.statut === 'PREVUE' || l.statut === 'EN_ROUTE');
  }
  livraisonsDe(lot: string): LivraisonAnimaux[] { return this.livraisonsEnCours.filter(l => l.lot === lot); }

  get transfertsAvecEcart(): TransfertAnimaux[] {
    return this.transferts.filter(t => t.statut === 'ARRIVE' && ecartTransfert(t) !== 0);
  }

  ngOnInit(): void {
    const demande = this.route.snapshot?.queryParamMap?.get('onglet') as OngletElevage | null;
    if (demande === 'registre' || demande === 'accueils' || demande === 'crise') this.onglet = demande;
    const criseDemandee = this.route.snapshot?.queryParamMap?.get('crise') ?? null;
    this.service.reference().subscribe({ next: r => this.reference = r, error: () => {} });
    this.chargerLots();
    this.chargerAccueils();
    this.crisisService.getAll().subscribe({
      next: crises => {
        this.crises = crises.filter(c => c.is_open !== false);
        this.criseId = criseDemandee && this.crises.some(c => c.id === criseDemandee) ? criseDemandee
          : this.crises[0]?.id ?? null;
        if (this.onglet === 'crise') this.chargerCrise();
      },
      error: () => {},
    });
  }

  choisir(onglet: OngletElevage): void {
    this.onglet = onglet;
    this.erreur = this.info = null;
    if (onglet === 'crise') {
      this.chargerCrise();
      if (!this.equipes.length) this.teamService.getAll().subscribe({ next: e => this.equipes = e, error: () => {} });
    }
  }

  libelleEspece(code: string): string {
    return this.especes.find(e => e.code === code)?.libelle ?? code;
  }

  // ── Registre ─────────────────────────────────────────────────────────────────────────────

  chargerLots(): void {
    this.chargementLots = true;
    this.service.lots({ espece: this.filtreEspece || null, etat: this.filtreEtat || null, a_verifier: this.filtreAVerifier })
      .subscribe({
        next: l => { this.lots = l; this.chargementLots = false; },
        error: e => { this.chargementLots = false; this.erreur = messageErreurElevage(e, 'Les lots n\'ont pas pu être chargés.'); },
      });
  }

  surChoixCarte(choix: { genre: 'lot' | 'accueil'; id: string }): void {
    if (choix.genre === 'lot') {
      this.lotChoisi = choix.id;
      if (typeof document !== 'undefined') document.getElementById(`lot-${choix.id}`)?.scrollIntoView({ block: 'nearest' });
    } else {
      this.choisir('accueils');
    }
  }

  nouveauLot(): void {
    this.lotEnEdition = null;
    this.formLot = formulaireLotVide();
    this.formulaireLotOuvert = true;
    this.erreur = null;
  }

  modifierLot(lot: LotAnimaux): void {
    this.lotEnEdition = lot;
    this.formLot = {
      espece: lot.espece, nombre_tetes: lot.nombre_tetes, nom: lot.nom, lieu_dit: lot.lieu_dit, latitude: lot.latitude,
      longitude: lot.longitude, detenteur_nom: lot.detenteur_nom, detenteur_telephone: lot.detenteur_telephone,
      detenteur_email: lot.detenteur_email, second_contact: lot.second_contact, identifiants: lot.identifiants,
      autonomie: autonomieEvacuation(lot), moyens_propres: lot.moyens_propres, destination_prevue: lot.destination_prevue,
      eau_litres_jour: lot.eau_litres_jour, nourriture_kg_jour: lot.nourriture_kg_jour, precisions: lot.precisions,
    };
    this.formulaireLotOuvert = true;
    this.erreur = null;
  }

  annulerLot(): void { this.formulaireLotOuvert = false; this.lotEnEdition = null; }

  placerLot(position: { latitude: number; longitude: number }): void {
    this.formLot.latitude = position.latitude;
    this.formLot.longitude = position.longitude;
  }

  enregistrerLot(): void {
    const f = this.formLot;
    if (!f.espece || !f.nombre_tetes || f.nombre_tetes < 1) {
      this.erreur = 'Indiquez l\'espèce et le nombre de têtes.';
      return;
    }
    if (f.latitude == null || f.longitude == null) {
      this.erreur = 'Placez le champ sur la carte.';
      return;
    }
    if (!this.lotEnEdition && !f.detenteur_nom.trim()) {
      this.erreur = 'Indiquez le nom du détenteur : c\'est lui qu\'on appellera.';
      return;
    }
    const saisie: SaisieLot = {
      espece: f.espece, nombre_tetes: f.nombre_tetes, latitude: f.latitude, longitude: f.longitude,
      nom: f.nom.trim(), lieu_dit: f.lieu_dit.trim(), detenteur_nom: f.detenteur_nom.trim(),
      detenteur_telephone: f.detenteur_telephone.trim(), detenteur_email: f.detenteur_email.trim(),
      second_contact: f.second_contact.trim(), identifiants: f.identifiants.trim(), autonomie: f.autonomie,
      moyens_propres: f.moyens_propres.trim(), destination_prevue: f.destination_prevue.trim(),
      eau_litres_jour: f.eau_litres_jour, nourriture_kg_jour: f.nourriture_kg_jour, precisions: f.precisions.trim(),
    };
    this.erreur = null;
    this.enCours = 'lot';
    const envoi = this.lotEnEdition ? this.service.modifierLot(this.lotEnEdition.id, saisie)
      : this.service.creerLot({ ...saisie, pour_autrui: true });
    envoi.subscribe({
      next: () => {
        this.enCours = null;
        this.info = this.lotEnEdition ? 'Lot mis à jour.' : 'Lot ajouté au registre.';
        this.annulerLot();
        this.chargerLots();
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  confirmerLot(lot: LotAnimaux): void {
    this.enCours = lot.id;
    this.service.confirmerLot(lot.id).subscribe({
      next: maj => { this.enCours = null; this.remplacerLot(maj); this.info = 'Effectifs confirmés.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  retirerLot(lot: LotAnimaux): void {
    if (typeof confirm === 'function'
        && !confirm(`Retirer « ${lot.nom || lot.espece_libelle} » (${lot.nombre_tetes} têtes) du registre ?`)) return;
    this.enCours = lot.id;
    this.service.retirerLot(lot.id).subscribe({
      next: () => { this.enCours = null; this.lots = this.lots.filter(l => l.id !== lot.id); this.info = 'Lot retiré du registre.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  /** Vérifié il y a plus d'un an, ou jamais : à faire confirmer. */
  aVerifier(lot: LotAnimaux): boolean {
    if (!lot.date_verification) return true;
    const unAn = new Date();
    unAn.setFullYear(unAn.getFullYear() - 1);
    return new Date(lot.date_verification) < unAn;
  }

  private remplacerLot(maj: LotAnimaux): void {
    this.lots = this.lots.map(l => l.id === maj.id ? maj : l);
    this.lotsCrise = this.lotsCrise.map(l => l.id === maj.id ? maj : l);
  }

  // ── Lieux d'accueil ──────────────────────────────────────────────────────────────────────

  chargerAccueils(): void {
    this.service.accueils().subscribe({
      next: a => this.accueils = a,
      error: e => this.erreur = messageErreurElevage(e, 'Les lieux d\'accueil n\'ont pas pu être chargés.'),
    });
  }

  nouvelAccueil(): void {
    this.formAccueil = formulaireAccueilVide();
    this.formulaireAccueilOuvert = true;
  }

  placerAccueil(position: { latitude: number; longitude: number }): void {
    this.formAccueil.latitude = position.latitude;
    this.formAccueil.longitude = position.longitude;
  }

  enregistrerAccueil(): void {
    const f = this.formAccueil;
    if (!f.nom.trim()) { this.erreur = 'Donnez un nom au lieu d\'accueil.'; return; }
    if (f.latitude == null || f.longitude == null) { this.erreur = 'Placez le lieu sur la carte.'; return; }
    const capacites: Record<string, number> = {};
    if (this.avecBatiment(f.type_accueil)) {
      for (const [espece, n] of Object.entries(f.capacites)) if (n && n > 0) capacites[espece] = n;
    }
    const surface = this.avecPre(f.type_accueil) && f.surface_ha && f.surface_ha > 0 ? f.surface_ha : null;
    if (f.type_accueil === 'PRE' && !surface) { this.erreur = 'Indiquez la surface du pré, en hectares.'; return; }
    if (f.type_accueil === 'MIXTE' && !surface && !Object.keys(capacites).length) {
      this.erreur = 'Indiquez la surface du pré, ou les places dans les bâtiments.'; return;
    }
    if (!this.avecPre(f.type_accueil) && !Object.keys(capacites).length) {
      this.erreur = 'Indiquez combien de têtes il peut recevoir, pour au moins une espèce.'; return;
    }
    this.erreur = null;
    this.enCours = 'accueil';
    this.service.creerAccueil({
      nom: f.nom.trim(), type_accueil: f.type_accueil, latitude: f.latitude, longitude: f.longitude, adresse: f.adresse.trim(),
      capacites, surface_ha: surface, eau_sur_place: f.eau_sur_place, cloture: f.cloture, abri: f.abri,
      contact_nom: f.contact_nom.trim(), contact_telephone: f.contact_telephone.trim(), commentaire: f.commentaire.trim(),
      crise: this.onglet === 'crise' ? this.criseId : null,
    }).subscribe({
      next: a => { this.enCours = null; this.accueils = [...this.accueils, a]; this.formulaireAccueilOuvert = false; this.info = 'Lieu d\'accueil enregistré.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  validerAccueil(a: AccueilAnimaux): void {
    this.enCours = a.id;
    this.service.validerAccueil(a.id).subscribe({
      next: maj => { this.enCours = null; this.accueils = this.accueils.map(x => x.id === maj.id ? maj : x); this.info = 'Lieu d\'accueil validé.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  /** La collectivité confirme pour le propriétaire (après l'avoir eu au téléphone). */
  confirmerAccueil(a: AccueilAnimaux, disponible = true): void {
    this.enCours = 'confirmer-' + a.id;
    this.service.confirmerAccueil(a.id, disponible ? {} : { disponible: false }).subscribe({
      next: maj => {
        this.enCours = null;
        this.accueils = this.accueils.map(x => x.id === maj.id ? maj : x);
        this.info = disponible ? `« ${maj.nom} » confirmé disponible.` : `« ${maj.nom} » marqué indisponible.`;
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  depuis(a: AccueilAnimaux): string { return depuisJours(a.fraicheur?.jours); }

  avecPre(type: string): boolean { return TYPES_AVEC_PRE.includes(type); }
  avecBatiment(type: string): boolean { return TYPES_AVEC_BATIMENT.includes(type); }
  estimation(surface: number | string | null | undefined): string {
    return estimationPre(Number(surface) || 0, c => this.libelleEspece(c));
  }

  /** Les places libres d'un lieu, espèce par espèce. */
  placesLibres(a: AccueilAnimaux): { espece: string; libres: number }[] {
    return this.parEspece(a.occupation?.places_libres ?? {});
  }

  /** Un relevé {espèce: têtes} en liste, pour l'affichage. */
  parEspece(chiffres: Record<string, number>): { espece: string; libres: number }[] {
    return Object.entries(chiffres).map(([espece, n]) => ({ espece, libres: n }));
  }

  // ── Pilotage de crise ────────────────────────────────────────────────────────────────────

  choisirCrise(id: string | null): void {
    this.criseId = id;
    this.chargerCrise();
  }

  /** Relit aussi le suivi des élevages (composant enfant). */
  versionSuivis = 0;

  chargerCrise(): void {
    this.versionSuivis++;
    const crise = this.criseId;
    if (!crise) { this.synthese = null; this.ordres = []; this.transferts = []; this.signalements = []; return; }
    // La réponse d'une crise quittée entre-temps ne s'affiche pas sous la crise choisie.
    const courante = <T>(suite: (valeur: T) => void) => (valeur: T) => { if (crise === this.criseId) suite(valeur); };
    this.service.synthese(crise).subscribe({ next: courante(s => this.synthese = s), error: courante(e => this.erreur = messageErreurElevage(e)) });
    this.service.ordres(crise).subscribe({ next: courante(o => this.ordres = o), error: courante(() => this.ordres = []) });
    this.service.transferts({ crise }).subscribe({ next: courante(t => this.transferts = t), error: courante(() => this.transferts = []) });
    this.service.signalements({ ouverts: true, crise }).subscribe({ next: courante(s => this.signalements = s), error: courante(() => this.signalements = []) });
    this.service.lots({ crise }).subscribe({ next: courante(l => this.lotsCrise = l), error: courante(() => this.lotsCrise = []) });
    this.service.livraisons({ crise }).subscribe({ next: courante(l => this.livraisons = l), error: courante(() => this.livraisons = []) });
  }

  emettreOrdre(): void {
    if (!this.criseId) { this.erreur = 'Choisissez une crise en cours.'; return; }
    const niveau = this.niveaux.find(n => n.code === this.niveauOrdre)?.libelle ?? this.niveauOrdre;
    if (typeof confirm === 'function'
        && !confirm(`Émettre l'ordre « ${niveau} » ? Chaque détenteur des communes de la crise sera prévenu.`)) return;
    this.erreur = null;
    this.enCours = 'ordre';
    this.service.emettreOrdre({ crise: this.criseId, niveau: this.niveauOrdre, message: this.messageOrdre.trim() }).subscribe({
      next: o => {
        this.enCours = null;
        this.ordres = [o, ...this.ordres.filter(x => x.id !== o.id)];
        this.messageOrdre = '';
        this.info = `Ordre émis : ${o.bilan.lots} lot(s), ${o.bilan.prevenus} détenteur(s) prévenu(s), ${o.bilan.a_appeler} à appeler.`;
        this.chargerCrise();
      },
      error: e => {
        this.enCours = null;
        if (reponsePerdue(e)) {
          // L'ordre a pu être émis et diffusé malgré la réponse perdue : on relit la liste des
          // ordres plutôt que d'inviter à le renvoyer.
          this.erreur = "La réponse du serveur n'est pas arrivée : l'ordre a pu être émis quand même. "
            + 'Vérifiez la liste des ordres avant de recommencer.';
          this.chargerCrise();
          return;
        }
        this.erreur = messageErreurElevage(e);
      },
    });
  }

  saisieReponse(l: LigneOrdre): { reponse: ReponseOrdre | ''; destination: string; commentaire: string } {
    return this.reponsesSaisies[l.id] ??= { reponse: '', destination: '', commentaire: '' };
  }

  enregistrerReponse(l: LigneOrdre): void {
    const s = this.saisieReponse(l);
    if (!s.reponse) { this.erreur = 'Choisissez la réponse donnée par le détenteur.'; return; }
    this.erreur = null;
    this.enCours = l.id;
    this.service.repondreOrdre({ ligne: l.id, reponse: s.reponse, destination: s.destination.trim(), commentaire: s.commentaire.trim() })
      .subscribe({
        next: r => {
          this.enCours = null;
          delete this.reponsesSaisies[l.id];
          this.info = r.demande ? 'Réponse enregistrée ; une demande d\'aide à l\'évacuation est ouverte.' : 'Réponse enregistrée.';
          this.chargerCrise();
        },
        error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
      });
  }

  ouvrirTransfert(lot?: LotAnimaux): void {
    this.formTransfert = formulaireTransfertVide();
    if (lot) { this.formTransfert.lot = lot.id; this.formTransfert.tetes_prevues = lot.effectifs?.sur_place ?? lot.nombre_tetes; }
    this.formulaireTransfertOuvert = true;
    if (!this.equipes.length) this.teamService.getAll().subscribe({ next: e => this.equipes = e, error: () => {} });
  }

  get lotTransfert(): LotAnimaux | null {
    return this.lotsCrise.find(l => l.id === this.formTransfert.lot) ?? this.lots.find(l => l.id === this.formTransfert.lot) ?? null;
  }

  /** Les lieux validés qui ont de la place pour l'espèce du lot choisi (ou tous) ; un lieu
   * déclaré indisponible ne reçoit aucun aller (le serveur le refuse aussi). */
  get accueilsPourTransfert(): AccueilAnimaux[] {
    const espece = this.lotTransfert?.espece;
    const aller = this.formTransfert.sens === 'ALLER';
    return this.accueilsValides.filter(a => (!aller || accueilDisponible(a)) && (!espece || (a.occupation?.places_libres?.[espece] ?? a.capacites?.[espece] ?? 0) > 0));
  }

  creerTransfert(): void {
    const f = this.formTransfert;
    const lot = this.lotTransfert;
    if (!lot || !f.tetes_prevues || f.tetes_prevues < 1) { this.erreur = 'Choisissez le lot et le nombre de têtes.'; return; }
    if (f.tetes_prevues > lot.nombre_tetes) { this.erreur = `Le lot compte ${lot.nombre_tetes} têtes.`; return; }
    if (f.sens === 'ALLER' && !f.accueil && !f.destination_libre.trim()) { this.erreur = 'Indiquez où vont les animaux.'; return; }
    if (!f.equipe && !f.conducteur.trim()) { this.erreur = 'Indiquez l\'équipe ou le conducteur.'; return; }
    this.erreur = null;
    this.enCours = 'transfert';
    this.service.creerTransfert({
      lot: lot.id, tetes_prevues: f.tetes_prevues, sens: f.sens, accueil: f.accueil || null,
      destination_libre: f.destination_libre.trim(), equipe: f.equipe || null, conducteur: f.conducteur.trim(),
      vehicule: f.vehicule.trim(), identifiants: f.identifiants.trim(), commentaire: f.commentaire.trim(), crise: this.criseId,
    }).subscribe({
      next: t => { this.enCours = null; this.transferts = [t, ...this.transferts]; this.formulaireTransfertOuvert = false; this.info = 'Transfert prévu.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  suivante(t: TransfertAnimaux) { return etapeSuivante(t.statut); }

  saisieAvancement(t: TransfertAnimaux): SaisieAvancement {
    return this.avancements[t.id] ??= { tetes: t.statut === 'PREVU' ? t.tetes_prevues : t.tetes_chargees ?? t.tetes_prevues, personne: '' };
  }

  avancer(t: TransfertAnimaux, statut: 'CHARGE' | 'EN_ROUTE' | 'ARRIVE' | 'ANNULE'): void {
    const s = this.saisieAvancement(t);
    if ((statut === 'CHARGE' || statut === 'ARRIVE') && (s.tetes == null || s.tetes < 0)) {
      this.erreur = 'Comptez les têtes.';
      return;
    }
    if (statut === 'ANNULE' && typeof confirm === 'function'
        && !confirm(`Annuler ce transfert (${t.lot_resume?.nom || 'lot'}) ? Il ne pourra pas être repris.`)) return;
    this.erreur = null;
    this.enCours = t.id;
    const avecComptage = statut === 'CHARGE' || statut === 'ARRIVE';
    this.service.avancerTransfert(t.id, { statut, tetes: avecComptage ? s.tetes : null, personne: avecComptage ? s.personne.trim() : '' })
      .subscribe({
        next: maj => {
          this.enCours = null;
          delete this.avancements[t.id];
          this.transferts = this.transferts.map(x => x.id === maj.id ? maj : x);
          const ecart = ecartTransfert(maj);
          this.info = maj.statut === 'ARRIVE' && ecart > 0 ? `Arrivé : il manque ${ecart} tête(s) par rapport au chargement.` : null;
          if (maj.statut === 'ARRIVE') this.chargerCrise();
        },
        error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
      });
  }

  ecart(t: TransfertAnimaux): number { return ecartTransfert(t); }

  voirCandidats(s: SignalementAnimaux): void {
    this.service.candidats(s.id).subscribe({
      next: c => this.candidats = { ...this.candidats, [s.id]: c },
      error: e => this.erreur = messageErreurElevage(e),
    });
  }

  traiter(s: SignalementAnimaux, geste: { lot?: string; prendre_en_charge?: boolean; clore?: boolean }): void {
    this.enCours = s.id;
    this.service.traiterSignalement(s.id, geste).subscribe({
      next: maj => {
        this.enCours = null;
        this.signalements = maj.statut === 'CLOS' ? this.signalements.filter(x => x.id !== maj.id)
          : this.signalements.map(x => x.id === maj.id ? maj : x);
        this.info = geste.lot ? 'Rapproché du lot.' : geste.prendre_en_charge ? 'Pris en charge : une demande est ouverte.' : 'Signalement clos.';
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  // ── Maintien sur place ──────────────────────────────────────────────────────────────────

  /** Fiche lot du registre : régler électricité, groupe, cuves, eau potable. */
  ouvrirMaintien(lot: LotAnimaux): void {
    this.maintienOuvert = this.maintienOuvert === lot.id ? null : lot.id;
    this.formMaintien = {
      electricite: lot.electricite ?? 'INCONNU', groupe_puissance_kva: lot.groupe_puissance_kva ?? null,
      groupe_conso_l_h: lot.groupe_conso_l_h ?? null, carburant_capacite_l: lot.carburant_capacite_l ?? null,
      eau_capacite_l: lot.eau_capacite_l ?? null, eau_potable_requise: !!lot.eau_potable_requise,
    };
  }

  enregistrerMaintien(lot: LotAnimaux): void {
    this.enCours = `maintien-${lot.id}`;
    this.service.maintien(lot.id, { ...this.formMaintien }).subscribe({
      next: maj => { this.enCours = null; this.remplacerLot(maj); this.maintienOuvert = null; this.info = 'Maintien sur place enregistré.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  ouvrirReleve(lot: string): void {
    this.releveOuvert = this.releveOuvert === lot ? null : lot;
    this.releve = { carburant_stock_l: null, eau_stock_l: null };
  }

  /** « Relever les cuves » : un stock donné remet l'estimation à l'heure. */
  releverCuves(lot: string): void {
    const { carburant_stock_l, eau_stock_l } = this.releve;
    if (carburant_stock_l == null && eau_stock_l == null) { this.erreur = 'Indiquez au moins une cuve relevée.'; return; }
    this.erreur = null;
    this.enCours = `releve-${lot}`;
    const saisie: { carburant_stock_l?: number; eau_stock_l?: number } = {};
    if (carburant_stock_l != null) saisie.carburant_stock_l = carburant_stock_l;
    if (eau_stock_l != null) saisie.eau_stock_l = eau_stock_l;
    this.service.maintien(lot, saisie).subscribe({
      next: maj => { this.enCours = null; this.remplacerLot(maj); this.releveOuvert = null; this.info = 'Cuves relevées.'; this.chargerCrise(); },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  demanderGroupe(lot: string): void {
    this.enCours = `groupe-${lot}`;
    this.service.demanderGroupe(lot).subscribe({
      next: () => { this.enCours = null; this.info = 'Demande de groupe électrogène ouverte.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  /** Depuis le suivi des élevages : le voyage (aller ou retour) ou le ravitaillement qui manque. */
  gesteDuSuivi(g: { lot: string; code: string }): void {
    if (g.code === 'RAVITAILLER') {
      this.formLivraison = formulaireLivraisonVide(g.lot, 'FOURRAGE');
      this.formLivraison.quantite = this.lotsCrise.find(l => l.id === g.lot)?.besoins?.nourriture_kg_jour ?? null;
      this.formulaireLivraisonOuvert = true;
      if (!this.equipes.length) this.teamService.getAll().subscribe({ next: e => this.equipes = e, error: () => {} });
      return;
    }
    const lot = this.lotsCrise.find(l => l.id === g.lot);
    this.ouvrirTransfert(lot);
    this.formTransfert.lot = g.lot;
    if (g.code === 'VOYAGE_RETOUR') {
      this.formTransfert.sens = 'RETOUR';
      this.formTransfert.tetes_prevues = lot?.effectifs?.accueillis ?? null;
    }
  }

  /** « Prévoir une rotation » : la nature par défaut est ce qui manque le plus vite. */
  ouvrirLivraison(m: MaintenuSynthese): void {
    const nature: NatureLivraison = m.electricite === 'COUPEE' ? 'GROUPE'
      : m.carburant && (!m.eau || m.carburant.heures <= m.eau.heures) ? 'GAZOLE' : 'EAU';
    const stock = nature === 'GAZOLE' ? m.carburant : nature === 'EAU' ? m.eau : null;
    this.formLivraison = formulaireLivraisonVide(m.lot, nature);
    this.formLivraison.quantite = stock?.a_completer_l ?? null;
    this.formulaireLivraisonOuvert = true;
    this.chargerCiternes();
    if (!this.equipes.length) this.teamService.getAll().subscribe({ next: e => this.equipes = e, error: () => {} });
  }

  chargerCiternes(): void {
    const n = this.formLivraison.nature;
    this.citernes = [];
    if (n !== 'EAU' && n !== 'GAZOLE' && n !== 'GROUPE') return;
    this.service.citernes(n).subscribe({ next: c => this.citernes = c, error: () => this.citernes = [] });
  }

  choisirCiterne(id: string): void {
    this.formLivraison.offre = id;
    const c = this.citernes.find(x => x.id === id);
    if (c && !this.formLivraison.vehicule) this.formLivraison.vehicule = c.titre;
  }

  creerLivraison(): void {
    const f = this.formLivraison;
    if (!f.lot) { this.erreur = 'Choisissez l\'élevage à livrer.'; return; }
    if (!f.offre && !f.equipe && !f.conducteur.trim()) { this.erreur = 'Indiquez la citerne, l\'équipe ou le conducteur.'; return; }
    this.erreur = null;
    this.enCours = 'livraison';
    this.service.creerLivraison({
      lot: f.lot, nature: f.nature, quantite: f.quantite, prevue_pour: f.prevue_pour ? new Date(f.prevue_pour).toISOString() : null,
      offre: f.offre || null, equipe: f.equipe || null, conducteur: f.conducteur.trim(), vehicule: f.vehicule.trim(),
      provenance: f.provenance.trim(), commentaire: f.commentaire.trim(), crise: this.criseId,
    }).subscribe({
      next: l => { this.enCours = null; this.livraisons = [l, ...this.livraisons]; this.formulaireLivraisonOuvert = false; this.info = 'Rotation prévue.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  etapeLivraison(l: LivraisonAnimaux) { return etapeLivraisonSuivante(l.statut); }

  saisieLivraison(l: LivraisonAnimaux): { quantite: number | null; personne: string } {
    return this.avancementsLivraison[l.id] ??= { quantite: l.quantite, personne: '' };
  }

  avancerLivraison(l: LivraisonAnimaux, statut: 'EN_ROUTE' | 'LIVREE' | 'ANNULEE'): void {
    const s = this.saisieLivraison(l);
    if (statut === 'ANNULEE' && typeof confirm === 'function'
        && !confirm(`Annuler cette livraison (${l.nature_libelle}, ${l.lot_resume?.nom || 'lot'}) ? Elle ne pourra pas être reprise.`)) return;
    this.erreur = null;
    this.enCours = l.id;
    this.service.avancerLivraison(l.id, statut === 'LIVREE' ? { statut, quantite: s.quantite, personne: s.personne.trim() } : { statut })
      .subscribe({
        next: maj => {
          this.enCours = null;
          delete this.avancementsLivraison[l.id];
          this.livraisons = this.livraisons.map(x => x.id === maj.id ? maj : x);
          if (maj.statut === 'LIVREE') { this.info = 'Livraison enregistrée : l\'autonomie est recalculée.'; this.chargerCrise(); }
        },
        error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
      });
  }

  lienCarte(lat: number | null, lon: number | null): string {
    return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}`;
  }
}
