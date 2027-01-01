import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { PointPickerComponent } from '../../shared/components/common/point-picker/point-picker.component';
import {
  AccueilAnimaux, AutonomieEvacuation, ChoixElevage, ESPECES_PAR_DEFAUT, ElevageService, EspeceElevage, LotAnimaux,
  ReferenceElevage, ReponseOrdre, SaisieLot, TransfertAnimaux, TypeAccueil, ecartTransfert, messageErreurElevage,
  AutonomieMaintien, EtatElectricite, LIBELLES_ELECTRICITE, LivraisonAnimaux, SaisieMaintien, autonomieEvacuation,
  autonomieMaintien, uniteLivraison, depuisJours, TYPES_AVEC_PRE, TYPES_AVEC_BATIMENT, estimationPre,
} from '../../services/elevage.service';
import { BadgeAutonomieComponent } from '../../shared/components/common/carte-animaux/badge-autonomie.component';

type DemandeLot = 'ravitaillement' | 'aide' | 'soins';

interface FormulaireMonLot {
  espece: EspeceElevage | '';
  nombre_tetes: number | null;
  nom: string;
  lieu_dit: string;
  latitude: number | null;
  longitude: number | null;
  detenteur_telephone: string;
  second_contact: string;
  identifiants: string;
  autonomie: AutonomieEvacuation;
  moyens_propres: string;
  destination_prevue: string;
  eau_litres_jour: number | null;
  nourriture_kg_jour: number | null;
  precisions: string;
  au_domicile: boolean;
  adresse: string;
  consignes_acces: string;
  /** Champ date et heure du navigateur, à l'heure locale. */
  seul_depuis: string;
}

interface FormulaireMonAccueil {
  nom: string;
  type_accueil: TypeAccueil;
  latitude: number | null;
  longitude: number | null;
  adresse: string;
  capacites: Record<string, number | null>;
  /** Pré : la surface en hectares, ce que le propriétaire connaît (pas un nombre de bêtes). */
  surface_ha: number | null;
  eau_sur_place: boolean;
  cloture: boolean;
  abri: boolean;
  contact_telephone: string;
  commentaire: string;
  /** Hors crise, l'accueil reste inscrit par défaut pour les crises suivantes. */
  reste_inscrit: boolean;
}

function formulaireVide(): FormulaireMonLot {
  return {
    espece: '', nombre_tetes: null, nom: '', lieu_dit: '', latitude: null, longitude: null, detenteur_telephone: '',
    second_contact: '', identifiants: '', autonomie: 'INCONNUE', moyens_propres: '', destination_prevue: '',
    eau_litres_jour: null, nourriture_kg_jour: null, precisions: '', au_domicile: false, adresse: '', consignes_acces: '', seul_depuis: '',
  };
}

function heureLocale(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function accueilVide(): FormulaireMonAccueil {
  return { nom: '', type_accueil: 'PRE', latitude: null, longitude: null, adresse: '', capacites: {}, surface_ha: null, eau_sur_place: false,
           cloture: false, abri: false, contact_telephone: '', commentaire: '', reste_inscrit: true };
}

/** Les réponses à un ordre que le détenteur donne lui-même, dans l'ordre où il les lit. */
export const REPONSES_DETENTEUR: { code: ReponseOrdre; libelle: string; icone: string }[] = [
  { code: 'AUTONOME', libelle: 'J\'évacue moi-même vers…', icone: 'local_shipping' },
  { code: 'BESOIN_AIDE', libelle: 'J\'ai besoin d\'aide', icone: 'support' },
  { code: 'NON_EVACUABLE', libelle: 'Je ne peux pas évacuer', icone: 'block' },
  { code: 'DEJA_PARTI', libelle: 'Déjà à l\'abri', icone: 'verified' },
];

/**
 * « Mes animaux d'élevage » (12/12/2026), dans le compte : l'éleveur ou le particulier déclare
 * ses lots (où, quoi, combien, peut-il les déplacer seul), demande eau et nourriture, de l'aide
 * pour évacuer ou un vétérinaire, répond à l'ordre d'évacuation de la mairie, suit ses bêtes
 * pendant les transferts, et peut proposer un pré ou un box pour en accueillir d'autres.
 */
@Component({
  selector: 'app-mes-animaux',
  standalone: true,
  imports: [CommonModule, FormsModule, PointPickerComponent, BadgeAutonomieComponent],
  templateUrl: './mes-animaux.component.html',
  styleUrl: './mes-animaux.component.scss',
})
export class MesAnimauxComponent implements OnInit {
  private service = inject(ElevageService);

  lots: LotAnimaux[] = [];
  chargement = true;
  erreur: string | null = null;
  info: string | null = null;
  enCours: string | null = null;
  reference: ReferenceElevage | null = null;

  formulaireOuvert = false;
  lotEnEdition: LotAnimaux | null = null;
  form: FormulaireMonLot = formulaireVide();

  notes: Record<string, string> = {};
  destinations: Record<string, string> = {};
  reponseChoisie: Record<string, ReponseOrdre | null> = {};
  transferts: Record<string, TransfertAnimaux[]> = {};

  mesAccueils: AccueilAnimaux[] = [];
  accueilOuvert = false;
  formAccueil: FormulaireMonAccueil = accueilVide();

  // ── Maintien sur place (12/12/2026) ──
  /** Livraisons prévues ou en route vers mes élevages. */
  livraisons: LivraisonAnimaux[] = [];
  releves: Record<string, { carburant_stock_l: number | null; eau_stock_l: number | null }> = {};
  readonly libellesElectricite = LIBELLES_ELECTRICITE;
  readonly electricites: EtatElectricite[] = ['RESEAU', 'GROUPE', 'COUPEE', 'INCONNU'];
  readonly unite = uniteLivraison;

  readonly reponsesDetenteur = REPONSES_DETENTEUR;
  readonly autonomiesParDefaut: ChoixElevage[] = [
    { code: 'AUTONOME', libelle: 'Je peux les déplacer seul' }, { code: 'AIDE_PARTIELLE', libelle: 'Avec un peu d\'aide' },
    { code: 'AIDE_TOTALE', libelle: 'Il me faut un transport' }, { code: 'NON_EVACUABLE', libelle: 'Impossible à déplacer' },
    { code: 'INCONNUE', libelle: 'Je ne sais pas' },
  ];
  readonly typesAccueilParDefaut: ChoixElevage[] = [
    { code: 'PRE', libelle: 'Pré' }, { code: 'BOX', libelle: 'Box' }, { code: 'STABULATION', libelle: 'Stabulation' },
    { code: 'MIXTE', libelle: 'Mixte' },
  ];

  get especes(): ChoixElevage[] { return this.reference?.especes ?? ESPECES_PAR_DEFAUT; }
  get autonomies(): ChoixElevage[] { return this.reference?.autonomies?.length ? this.reference.autonomies : this.autonomiesParDefaut; }
  get typesAccueil(): ChoixElevage[] { return this.reference?.types_accueil?.length ? this.reference.types_accueil : this.typesAccueilParDefaut; }

  ngOnInit(): void {
    this.service.reference().subscribe({ next: r => this.reference = r, error: () => {} });
    this.charger();
    this.service.accueils().subscribe({ next: a => this.mesAccueils = a, error: () => {} });
    this.service.livraisons({ en_cours: true }).subscribe({ next: l => this.livraisons = l, error: () => {} });
  }

  charger(): void {
    this.chargement = true;
    this.service.mesLots().subscribe({
      next: l => { this.lots = l; this.chargement = false; },
      error: e => { this.chargement = false; this.erreur = messageErreurElevage(e, 'Vos animaux n\'ont pas pu être chargés.'); },
    });
  }

  libelleEspece(code: string): string { return this.especes.find(e => e.code === code)?.libelle ?? code; }

  // ── Déclarer, modifier ──

  declarer(): void {
    this.lotEnEdition = null;
    this.form = formulaireVide();
    this.formulaireOuvert = true;
    this.erreur = null;
  }

  /** Un chien ou un chat resté chez soi : quelqu'un doit y aller (31/12/2026). */
  declarerAuDomicile(): void {
    this.declarer();
    this.form = { ...formulaireVide(), espece: 'COMPAGNIE', nombre_tetes: 1, au_domicile: true, autonomie: 'AIDE_TOTALE' };
  }

  recupere(lot: LotAnimaux): void {
    this.enCours = lot.id;
    this.erreur = null;
    this.service.animalRecupere(lot.id).subscribe({
      next: () => {
        this.enCours = null;
        this.lots = this.lots.filter(l => l.id !== lot.id);
        this.info = 'Merci : la mairie et l\'équipe sont prévenues. Vos consignes d\'accès sont effacées.';
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  modifier(lot: LotAnimaux): void {
    this.lotEnEdition = lot;
    this.form = {
      espece: lot.espece, nombre_tetes: lot.nombre_tetes, nom: lot.nom, lieu_dit: lot.lieu_dit, latitude: lot.latitude,
      longitude: lot.longitude, detenteur_telephone: lot.detenteur_telephone, second_contact: lot.second_contact,
      identifiants: lot.identifiants, autonomie: autonomieEvacuation(lot), moyens_propres: lot.moyens_propres,
      destination_prevue: lot.destination_prevue, eau_litres_jour: lot.eau_litres_jour,
      nourriture_kg_jour: lot.nourriture_kg_jour, precisions: lot.precisions, au_domicile: !!lot.au_domicile,
      adresse: lot.adresse ?? '', consignes_acces: lot.consignes_acces ?? '', seul_depuis: heureLocale(lot.seul_depuis),
    };
    this.formulaireOuvert = true;
    this.erreur = null;
  }

  placer(position: { latitude: number; longitude: number }): void {
    this.form.latitude = position.latitude;
    this.form.longitude = position.longitude;
  }

  /** Ordre de grandeur, d'après l'espèce : ce que la mairie prévoira si rien n'est saisi. */
  besoinsEstimes(): { eau: number; nourriture: number } | null {
    const espece = this.reference?.especes.find(e => e.code === this.form.espece);
    if (!espece || !this.form.nombre_tetes) return null;
    return { eau: Math.round(espece.eau_litres_tete * this.form.nombre_tetes),
             nourriture: Math.round(espece.nourriture_kg_tete * this.form.nombre_tetes) };
  }

  enregistrer(): void {
    const f = this.form;
    if (!f.espece || !f.nombre_tetes || f.nombre_tetes < 1) { this.erreur = 'Indiquez l\'espèce et le nombre de têtes.'; return; }
    if (f.latitude == null || f.longitude == null) { this.erreur = 'Placez vos animaux sur la carte : touchez le champ ou le bâtiment.'; return; }
    if (f.au_domicile && !f.adresse.trim()) { this.erreur = 'Indiquez l\'adresse où se trouve votre animal.'; return; }
    if (f.au_domicile && !f.detenteur_telephone.trim()) { this.erreur = 'Indiquez un téléphone où vous joindre.'; return; }
    const saisie: SaisieLot = {
      espece: f.espece, nombre_tetes: f.nombre_tetes, latitude: f.latitude, longitude: f.longitude, nom: f.nom.trim(),
      lieu_dit: f.lieu_dit.trim(), detenteur_telephone: f.detenteur_telephone.trim(), second_contact: f.second_contact.trim(),
      identifiants: f.identifiants.trim(), autonomie: f.autonomie, moyens_propres: f.moyens_propres.trim(),
      destination_prevue: f.destination_prevue.trim(), eau_litres_jour: f.eau_litres_jour,
      nourriture_kg_jour: f.nourriture_kg_jour, precisions: f.precisions.trim(),
      ...(f.au_domicile ? { au_domicile: true, adresse: f.adresse.trim(), consignes_acces: f.consignes_acces.trim(),
                            seul_depuis: f.seul_depuis ? new Date(f.seul_depuis).toISOString() : null } : {}),
    };
    this.erreur = null;
    this.enCours = 'formulaire';
    const envoi = this.lotEnEdition ? this.service.modifierLot(this.lotEnEdition.id, saisie) : this.service.creerLot(saisie);
    envoi.subscribe({
      next: lot => {
        this.enCours = null;
        this.lots = this.lotEnEdition ? this.lots.map(l => l.id === lot.id ? lot : l) : [...this.lots, lot];
        this.info = this.lotEnEdition ? 'Vos animaux sont à jour.' : f.au_domicile ? 'La mairie est prévenue. Vous suivrez ici ce qui est fait pour votre animal.' : 'Vos animaux sont déclarés. La mairie les connaît désormais.';
        this.formulaireOuvert = false;
        this.lotEnEdition = null;
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  confirmer(lot: LotAnimaux): void {
    this.enCours = lot.id;
    this.service.confirmerLot(lot.id).subscribe({
      next: maj => { this.enCours = null; this.remplacer(maj); this.info = 'Merci : effectifs confirmés.'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  retirer(lot: LotAnimaux): void {
    if (typeof confirm === 'function' && !confirm('Retirer ces animaux de votre déclaration ?')) return;
    this.enCours = lot.id;
    this.service.retirerLot(lot.id).subscribe({
      next: () => { this.enCours = null; this.lots = this.lots.filter(l => l.id !== lot.id); },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  // ── Demandes ──

  demander(lot: LotAnimaux, genre: DemandeLot): void {
    const note = (this.notes[lot.id] || '').trim();
    this.erreur = null;
    this.enCours = `${genre}-${lot.id}`;
    const envoi = genre === 'ravitaillement' ? this.service.demanderRavitaillement(lot.id, note)
      : genre === 'aide' ? this.service.demanderAide(lot.id, note) : this.service.demanderSoins(lot.id, note);
    envoi.subscribe({
      next: () => {
        this.enCours = null;
        this.notes[lot.id] = '';
        this.info = {
          ravitaillement: 'Demande d\'eau et de nourriture envoyée. Vous la suivez dans « Mes demandes d\'aide ».',
          aide: 'Demande d\'aide pour évacuer envoyée. Vous la suivez dans « Mes demandes d\'aide ».',
          soins: 'Demande de vétérinaire envoyée. Vous la suivez dans « Mes demandes d\'aide ».',
        }[genre];
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  // ── Ordre en cours ──

  choisirReponse(lot: LotAnimaux, reponse: ReponseOrdre): void {
    if (reponse === 'AUTONOME' && !this.reponseChoisie[lot.id]) {
      this.destinations[lot.id] ??= lot.destination_prevue || '';
    }
    this.reponseChoisie[lot.id] = reponse;
  }

  repondre(lot: LotAnimaux): void {
    const ordre = lot.ordre_en_cours;
    const reponse = this.reponseChoisie[lot.id];
    if (!ordre || !reponse) return;
    const destination = (this.destinations[lot.id] || '').trim();
    if (reponse === 'AUTONOME' && !destination) { this.erreur = 'Dites où vous emmenez vos animaux.'; return; }
    this.erreur = null;
    this.enCours = `ordre-${lot.id}`;
    this.service.repondreOrdre({ ligne: ordre.ligne, reponse, destination, commentaire: (this.notes[lot.id] || '').trim() })
      .subscribe({
        next: r => {
          this.enCours = null;
          this.reponseChoisie[lot.id] = null;
          this.remplacer({ ...lot, ordre_en_cours: { ...ordre, reponse: r.reponse, reponse_le: new Date().toISOString(), demande: r.demande } });
          this.info = r.demande ? 'Réponse envoyée : une équipe va être chargée de vous aider.' : 'Réponse envoyée à la mairie.';
        },
        error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
      });
  }

  libelleReponse(code: string | null | undefined): string {
    return this.reponsesDetenteur.find(r => r.code === code)?.libelle.replace('…', '') ?? (code === 'RECU' ? 'Message reçu' : '');
  }

  // ── Suivi ──

  suivre(lot: LotAnimaux): void {
    if (this.transferts[lot.id]) { delete this.transferts[lot.id]; return; }
    this.service.transferts({ lot: lot.id }).subscribe({
      next: t => this.transferts = { ...this.transferts, [lot.id]: t },
      error: e => this.erreur = messageErreurElevage(e),
    });
  }

  ecart(t: TransfertAnimaux): number { return ecartTransfert(t); }

  // ── Proposer un lieu d'accueil ──

  ouvrirAccueil(): void { this.formAccueil = accueilVide(); this.accueilOuvert = true; }

  placerAccueil(position: { latitude: number; longitude: number }): void {
    this.formAccueil.latitude = position.latitude;
    this.formAccueil.longitude = position.longitude;
  }

  proposerAccueil(): void {
    const f = this.formAccueil;
    if (!f.nom.trim()) { this.erreur = 'Donnez un nom au lieu (ex. « Pré derrière la ferme »).'; return; }
    if (f.latitude == null || f.longitude == null) { this.erreur = 'Placez le lieu sur la carte.'; return; }
    const capacites: Record<string, number> = {};
    if (this.avecBatiment(f.type_accueil)) {
      for (const [espece, n] of Object.entries(f.capacites)) if (n && n > 0) capacites[espece] = n;
    }
    const surface = this.avecPre(f.type_accueil) && f.surface_ha && f.surface_ha > 0 ? f.surface_ha : null;
    if (f.type_accueil === 'PRE' && !surface) { this.erreur = 'Indiquez la surface du pré, en hectares.'; return; }
    if (f.type_accueil === 'MIXTE' && !surface && !Object.keys(capacites).length) {
      this.erreur = 'Indiquez la surface du pré, ou combien de bêtes vos bâtiments peuvent recevoir.'; return;
    }
    if (!this.avecPre(f.type_accueil) && !Object.keys(capacites).length) {
      this.erreur = 'Dites combien de bêtes vos bâtiments peuvent recevoir.'; return;
    }
    this.erreur = null;
    this.enCours = 'accueil';
    this.service.creerAccueil({
      nom: f.nom.trim(), type_accueil: f.type_accueil, latitude: f.latitude, longitude: f.longitude, adresse: f.adresse.trim(),
      capacites, surface_ha: surface, eau_sur_place: f.eau_sur_place, cloture: f.cloture, abri: f.abri,
      contact_telephone: f.contact_telephone.trim(), commentaire: f.commentaire.trim(), reste_inscrit: f.reste_inscrit,
    }).subscribe({
      next: a => {
        this.enCours = null;
        this.mesAccueils = [...this.mesAccueils, a];
        this.accueilOuvert = false;
        this.info = 'Merci : la mairie va vérifier votre proposition avant de vous confier des animaux.';
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  // ── Fraîcheur de mes lieux d'accueil ──

  /** L'accueil dont on corrige les places, et les places saisies. */
  accueilAJour: string | null = null;
  placesAJour: Record<string, number | null> = {};
  surfaceAJour: number | null = null;

  avecPre(type: string): boolean { return TYPES_AVEC_PRE.includes(type); }
  avecBatiment(type: string): boolean { return TYPES_AVEC_BATIMENT.includes(type); }
  /** « environ 4 équidés, ou 20 ovins… » : ce que la commune pourra y mettre. */
  estimation(surface: number | string | null | undefined): string {
    return estimationPre(Number(surface) || 0, c => this.libelleEspece(c));
  }

  depuis(a: AccueilAnimaux): string { return depuisJours(a.fraicheur?.jours); }

  ouvrirPlaces(a: AccueilAnimaux): void {
    this.accueilAJour = a.id;
    this.placesAJour = { ...a.capacites };
    this.surfaceAJour = a.surface_ha != null ? Number(a.surface_ha) : null;
  }

  /** « Toujours disponible », « Plus disponible » ou places mises à jour. */
  confirmerAccueil(a: AccueilAnimaux, geste: 'disponible' | 'places' | 'indisponible'): void {
    const corps: { disponible?: boolean; capacites?: Record<string, number>; surface_ha?: number } = {};
    if (geste === 'indisponible') corps.disponible = false;
    if (geste === 'places') {
      const capacites: Record<string, number> = {};
      if (this.avecBatiment(a.type_accueil)) {
        for (const [espece, n] of Object.entries(this.placesAJour)) if (n != null && n >= 0) capacites[espece] = n;
        corps.capacites = capacites;
      }
      if (this.avecPre(a.type_accueil)) {
        if (!this.surfaceAJour || this.surfaceAJour <= 0) { this.erreur = 'Indiquez la surface libre, en hectares.'; return; }
        corps.surface_ha = this.surfaceAJour;
      }
    }
    this.erreur = null;
    this.enCours = 'confirmer-' + a.id;
    this.service.confirmerAccueil(a.id, corps).subscribe({
      next: maj => {
        this.enCours = null;
        this.mesAccueils = this.mesAccueils.map(x => x.id === maj.id ? maj : x);
        this.accueilAJour = null;
        this.info = geste === 'indisponible'
          ? 'C’est noté : on ne vous enverra plus d’animaux. Vous pourrez vous redéclarer disponible.'
          : 'Merci : vos places sont à jour.';
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  // ── Maintien sur place ──

  maintien(lot: LotAnimaux): AutonomieMaintien | null { return autonomieMaintien(lot); }
  livraisonsVers(lot: LotAnimaux): LivraisonAnimaux[] { return this.livraisons.filter(l => l.lot === lot.id); }

  releve(lot: LotAnimaux): { carburant_stock_l: number | null; eau_stock_l: number | null } {
    return this.releves[lot.id] ??= { carburant_stock_l: null, eau_stock_l: null };
  }

  changerElectricite(lot: LotAnimaux, electricite: EtatElectricite): void {
    this.envoyerMaintien(lot, { electricite }, electricite === 'COUPEE'
      ? 'Courant coupé noté. Sans groupe, demandez-en un ci-dessous.' : 'État de l\'électricité enregistré.');
  }

  /** Le relevé des cuves : il remet l'estimation de l'autonomie à l'heure. */
  enregistrerReleve(lot: LotAnimaux): void {
    const r = this.releve(lot);
    if (r.carburant_stock_l == null && r.eau_stock_l == null) { this.erreur = 'Indiquez ce qu\'il reste dans au moins une cuve.'; return; }
    const saisie: SaisieMaintien = {};
    if (r.carburant_stock_l != null) saisie.carburant_stock_l = r.carburant_stock_l;
    if (r.eau_stock_l != null) saisie.eau_stock_l = r.eau_stock_l;
    this.envoyerMaintien(lot, saisie, 'Relevé enregistré.', () => delete this.releves[lot.id]);
  }

  demanderGroupe(lot: LotAnimaux): void {
    this.erreur = null;
    this.enCours = `groupe-${lot.id}`;
    this.service.demanderGroupe(lot.id, (this.notes[lot.id] || '').trim()).subscribe({
      next: () => { this.enCours = null; this.info = 'Demande de groupe électrogène envoyée. Vous la suivez dans « Mes demandes d\'aide ».'; },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  private envoyerMaintien(lot: LotAnimaux, saisie: SaisieMaintien, message: string, apres?: () => void): void {
    this.erreur = null;
    this.enCours = `maintien-${lot.id}`;
    this.service.maintien(lot.id, saisie).subscribe({
      next: maj => { this.enCours = null; this.remplacer(maj); this.info = message; apres?.(); },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }

  private remplacer(maj: LotAnimaux): void {
    this.lots = this.lots.map(l => l.id === maj.id ? maj : l);
  }
}
