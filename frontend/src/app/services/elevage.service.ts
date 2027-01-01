import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

/**
 * Animaux d'élevage (12/12/2026) : troupeaux déclarés, ravitaillement, ordres d'évacuation,
 * transferts, lieux d'accueil, retours et animaux divagants. Le serveur est dans
 * backend/core/views_elevage.py et backend/core/elevage.py ; toutes les routes sont sous
 * /api/animaux/. Identité visuelle unique : icône Material `pets`, « Animaux d'élevage ».
 */

export type EspeceElevage =
  | 'EQUIDES' | 'BOVINS' | 'OVINS' | 'CAPRINS' | 'PORCINS' | 'VOLAILLES' | 'LAPINS' | 'CAMELIDES'
  | 'APICULTURE' | 'AUTRES' | 'COMPAGNIE';
export type AutonomieEvacuation = 'AUTONOME' | 'AIDE_PARTIELLE' | 'AIDE_TOTALE' | 'NON_EVACUABLE' | 'INCONNUE';
export type EtatLot = 'EN_PLACE' | 'A_EVACUER' | 'EN_COURS' | 'EVACUE' | 'MIS_A_L_ABRI' | 'RETOURNE';
export type NiveauOrdre = 'PREPARER' | 'EVACUER' | 'RETOUR';
export type ReponseOrdre = 'AUTONOME' | 'BESOIN_AIDE' | 'NON_EVACUABLE' | 'DEJA_PARTI' | 'RECU';
export type TypeAccueil = 'PRE' | 'BOX' | 'STABULATION' | 'MIXTE';
export type SensTransfert = 'ALLER' | 'RETOUR';
export type StatutTransfert = 'PREVU' | 'CHARGE' | 'EN_ROUTE' | 'ARRIVE' | 'ANNULE';
export type TypeSignalementAnimaux = 'DIVAGANT' | 'MORT' | 'BLESSE' | 'TROUPEAU';
export type StatutSignalementAnimaux = 'OUVERT' | 'RAPPROCHE' | 'PRIS_EN_CHARGE' | 'CLOS';
export type EtatElectricite = 'RESEAU' | 'GROUPE' | 'COUPEE' | 'INCONNU';
export type NiveauAutonomie = 'OK' | 'BAS' | 'CRITIQUE' | 'INCONNU';
export type NatureLivraison = 'EAU' | 'GAZOLE' | 'FOURRAGE' | 'ALIMENT' | 'GROUPE';
export type StatutLivraison = 'PREVUE' | 'EN_ROUTE' | 'LIVREE' | 'ANNULEE';

/** Une cuve (gazole du groupe, eau) : ce qu'il reste d'après le dernier relevé, la consommation
 * et les livraisons arrivées depuis (12/12/2026, maintien sur place). */
export interface StockMaintien {
  stock_l: number;
  conso_l_h: number;
  heures: number;
  /** Heure à laquelle la cuve sera vide, au rythme actuel. */
  epuise_vers: string | null;
  a_completer_l: number | null;
  niveau: NiveauAutonomie;
}

/** L'autonomie d'un élevage tenu sur place (sur groupe, courant coupé, ou mis à l'abri). */
export interface AutonomieMaintien {
  electricite: EtatElectricite;
  /** BAS : moins de `seuil_autonomie_h` (12 h) ; CRITIQUE : moins de la moitié, ou courant coupé sans groupe. */
  niveau: NiveauAutonomie;
  heures_min: number | null;
  eau_potable_requise: boolean;
  carburant: StockMaintien | null;
  eau: StockMaintien | null;
}

export interface ChoixElevage { code: string; libelle: string; }
export interface EspeceReference extends ChoixElevage { eau_litres_tete: number; nourriture_kg_tete: number; }

export interface ReferenceElevage {
  especes: EspeceReference[];
  autonomies: ChoixElevage[];
  etats_electricite?: ChoixElevage[];
  natures_livraison?: ChoixElevage[];
  seuil_autonomie_h?: number;
  types_accueil: ChoixElevage[];
  types_signalement: ChoixElevage[];
  reponses_ordre: ChoixElevage[];
  niveaux_ordre: ChoixElevage[];
}

export interface EffectifsLot {
  total: number; sur_place: number; en_route: number; accueillis: number; revenus: number;
  morts: number; perdus: number; ecart: number;
}

export interface BesoinsLot { tetes: number; eau_litres_jour: number; nourriture_kg_jour: number; estime: boolean; }

export interface OrdreEnCours {
  ligne: string;
  niveau: NiveauOrdre;
  niveau_libelle: string;
  message: string;
  date: string;
  crise: string;
  reponse: ReponseOrdre | '' | null;
  reponse_le: string | null;
  demande: string | null;
}

export type ConduiteAnimaux = 'A_DECIDER' | 'NOURRIR' | 'EVACUER' | 'SURVEILLER';
export type CodeGeste = 'DECIDER' | 'APPELER' | 'VOYAGE' | 'VOYAGE_RETOUR' | 'RAVITAILLER' | 'ATTENDRE' | 'CLORE';

/** Ce que l'éleveur lit sur sa fiche : la décision de la collectivité et son dossier (31/12/2026). */
export interface SuiviDuLot {
  id: string; crise: string; conduite: ConduiteAnimaux; conduite_libelle: string; note: string;
  decide_le: string | null; dossier: string | null; dossier_numero: string;
}

/** Le suivi d'un élevage pendant une crise, vu de la cellule : décision, prochain geste, dossier. */
export interface SuiviAnimaux extends Omit<SuiviDuLot, 'dossier'> {
  lot: string;
  lot_resume: {
    espece_libelle: string; nom: string; lieu_dit: string; commune_code: string | null; nombre_tetes: number;
    autonomie: AutonomieEvacuation; autonomie_libelle: string; etat_libelle: string; detenteur_nom: string;
    detenteur_telephone: string; a_un_compte: boolean; au_domicile?: boolean; adresse?: string; besoins: BesoinsLot;
  };
  dossier: string | null;
  dossier_statut: string;
  equipe_nom: string | null;
  dernier_ravitaillement_le: string | null;
  prochain_geste: { code: CodeGeste; libelle: string; presse: boolean };
  date_creation: string;
}

/** Un lot d'animaux (un troupeau, une écurie, un rucher) au même endroit, chez un détenteur. */
export interface LotAnimaux {
  id: string;
  espece: EspeceElevage;
  espece_libelle: string;
  categorie_animaux: string;
  nombre_tetes: number;
  nom: string;
  precisions: string;
  latitude: number | null;
  longitude: number | null;
  parcelle: unknown | null;
  lieu_dit: string;
  commune_code: string | null;
  detenteur_nom: string;
  detenteur_telephone: string;
  detenteur_email: string;
  second_contact: string;
  identifiants: string;
  /** Autonomie d'ÉVACUATION (AUTONOME, AIDE_TOTALE…). L'autonomie du maintien sur place
   * (heures de gazole et d'eau) est `autonomie_maintien`. */
  autonomie: AutonomieEvacuation;
  autonomie_libelle: string;
  moyens_propres: string;
  destination_prevue: string;
  eau_litres_jour: number | null;
  nourriture_kg_jour: number | null;
  etat: EtatLot;
  etat_libelle: string;
  crise: string | null;
  tetes_mortes: number;
  tetes_perdues: number;
  mise_a_l_abri: string;
  declare_par: string;
  institution: string | null;
  date_creation: string;
  date_maj: string;
  date_verification: string | null;
  actif: boolean;
  effectifs: EffectifsLot;
  besoins: BesoinsLot;
  ordre_en_cours: OrdreEnCours | null;
  est_a_moi: boolean;
  suivi?: SuiviDuLot | null;
  /** Chien, chat resté chez son propriétaire absent (31/12/2026). */
  au_domicile?: boolean;
  adresse?: string;
  /** Rendues au seul propriétaire ; les autres savent seulement qu'elles existent. */
  consignes_acces?: string;
  a_consignes_acces?: boolean;
  seul_depuis?: string | null;
  // ── Maintien sur place (12/12/2026) ──
  electricite?: EtatElectricite;
  groupe_puissance_kva?: number | null;
  groupe_conso_l_h?: number | null;
  carburant_stock_l?: number | null;
  carburant_capacite_l?: number | null;
  carburant_releve_le?: string | null;
  eau_stock_l?: number | null;
  eau_capacite_l?: number | null;
  eau_releve_le?: string | null;
  eau_potable_requise?: boolean;
  /** null si l'élevage n'est pas tenu sur place. */
  autonomie_maintien?: AutonomieMaintien | null;
}

/** Le code d'autonomie d'évacuation du lot (AUTONOME, AIDE_TOTALE…), INCONNUE s'il n'est pas lisible. */
export function autonomieEvacuation(lot: Pick<LotAnimaux, 'autonomie'>): AutonomieEvacuation {
  return lot.autonomie || 'INCONNUE';
}

/** Le bloc d'autonomie du maintien sur place, ou null. */
export function autonomieMaintien(lot: Pick<LotAnimaux, 'autonomie_maintien'>): AutonomieMaintien | null {
  return lot.autonomie_maintien ?? null;
}

/** Ce qu'on envoie à /maintien/ : un stock donné vaut relevé à l'instant. */
export interface SaisieMaintien {
  electricite?: EtatElectricite;
  groupe_puissance_kva?: number | null;
  groupe_conso_l_h?: number | null;
  carburant_capacite_l?: number | null;
  eau_capacite_l?: number | null;
  eau_potable_requise?: boolean;
  note?: string;
  carburant_stock_l?: number | null;
  eau_stock_l?: number | null;
}

/** Une rotation de noria vers un élevage maintenu sur place. */
export interface LivraisonAnimaux {
  id: string;
  lot: string;
  lot_resume: {
    id: string; espece_libelle: string; nombre_tetes: number; nom: string; lieu_dit: string; latitude: number; longitude: number;
    detenteur_nom: string; detenteur_telephone: string; eau_potable_requise: boolean;
  };
  crise: string | null;
  nature: NatureLivraison;
  nature_libelle: string;
  quantite: number | null;
  quantite_livree: number | null;
  prevue_pour: string | null;
  offre: string | null;
  equipe: string | null;
  equipe_nom: string | null;
  conducteur: string;
  vehicule: string;
  provenance: string;
  statut: StatutLivraison;
  statut_libelle: string;
  parti_le: string | null;
  livree_le: string | null;
  recu_par: string;
  commentaire: string;
  date_creation: string;
}

export interface SaisieLivraison {
  lot: string;
  nature: NatureLivraison;
  quantite?: number | null;
  prevue_pour?: string | null;
  offre?: string | null;
  equipe?: string | null;
  conducteur?: string;
  vehicule?: string;
  provenance?: string;
  commentaire?: string;
  crise?: string | null;
}

export interface AvancementLivraison {
  statut: 'EN_ROUTE' | 'LIVREE' | 'ANNULEE';
  /** LIVRÉE : la quantité réellement livrée. */
  quantite?: number | null;
  /** LIVRÉE : « reçu par ». */
  personne?: string;
}

/** Une citerne (eau, carburant) ou un groupe proposé dans le périmètre, pour armer une noria. */
export interface Citerne {
  id: string; titre: string; quantite: number | null; commune_code: string | null; latitude: number | null; longitude: number | null;
}

/** Un élevage maintenu sur place, dans la synthèse : trié du plus pressé au moins pressé. */
export interface MaintenuSynthese {
  lot: string;
  espece_libelle: string;
  nombre_tetes: number;
  nom: string;
  lieu_dit: string;
  detenteur_nom: string;
  detenteur_telephone: string;
  latitude: number;
  longitude: number;
  electricite: EtatElectricite;
  carburant: StockMaintien | null;
  eau: StockMaintien | null;
  niveau: NiveauAutonomie;
  heures_min: number | null;
  eau_potable_requise: boolean;
  livraisons_en_cours: { id: string; nature: NatureLivraison; quantite: number | null; statut: StatutLivraison; prevue_pour: string | null }[];
}

export interface BilanLivraisons { en_cours: number; eau_livree_l: number; gazole_livre_l: number; rotations: number; }

export const LIBELLES_ELECTRICITE: Record<EtatElectricite, string> = {
  RESEAU: 'Sur le réseau', GROUPE: 'Sur groupe électrogène', COUPEE: 'Coupée, sans groupe', INCONNU: 'Non renseigné',
};

export const LIBELLES_NATURE_LIVRAISON: Record<NatureLivraison, string> = {
  EAU: 'Eau', GAZOLE: 'Gazole (groupe électrogène)', FOURRAGE: 'Fourrage', ALIMENT: 'Aliment', GROUPE: 'Pose d\'un groupe électrogène',
};

export const LIBELLE_ETAPE_LIVRAISON: Record<'EN_ROUTE' | 'LIVREE', string> = { EN_ROUTE: 'Départ', LIVREE: 'Livrée' };

/** Prévue → en route → livrée. */
export function etapeLivraisonSuivante(statut: StatutLivraison): 'EN_ROUTE' | 'LIVREE' | null {
  return statut === 'PREVUE' ? 'EN_ROUTE' : statut === 'EN_ROUTE' ? 'LIVREE' : null;
}

/** Litres pour l'eau et le gazole, kilos pour le fourrage et l'aliment, rien pour un groupe. */
export function uniteLivraison(nature: NatureLivraison): string {
  return nature === 'EAU' || nature === 'GAZOLE' ? 'L' : nature === 'GROUPE' ? '' : 'kg';
}

/** « 5 h 30 », « 2 j 4 h » ; « — » quand on ne sait pas. */
export function dureeLisible(heures: number | null | undefined): string {
  if (heures == null) return '—';
  if (heures < 1) return `${Math.max(0, Math.round(heures * 60))} min`;
  if (heures < 48) {
    const h = Math.floor(heures), m = Math.round((heures - h) * 60);
    return m ? `${h} h ${String(m).padStart(2, '0')}` : `${h} h`;
  }
  return `${Math.floor(heures / 24)} j ${Math.round(heures % 24)} h`;
}

/** Ce qu'on envoie pour créer ou modifier un lot. */
export interface SaisieLot {
  espece: EspeceElevage;
  nombre_tetes: number;
  latitude: number;
  longitude: number;
  nom?: string;
  precisions?: string;
  parcelle?: unknown | null;
  lieu_dit?: string;
  detenteur_nom?: string;
  detenteur_telephone?: string;
  detenteur_email?: string;
  second_contact?: string;
  identifiants?: string;
  autonomie?: AutonomieEvacuation;
  moyens_propres?: string;
  destination_prevue?: string;
  eau_litres_jour?: number | null;
  nourriture_kg_jour?: number | null;
  au_domicile?: boolean;
  adresse?: string;
  consignes_acces?: string;
  seul_depuis?: string | null;
  /** Une collectivité déclare pour un éleveur. */
  pour_autrui?: boolean;
  declare_par?: 'TERRAIN' | 'MAIRIE';
}

export interface FiltresLots {
  miens?: boolean;
  crise?: string | null;
  espece?: string | null;
  etat?: string | null;
  a_verifier?: boolean;
  actifs?: boolean;
}

export interface OccupationAccueil {
  presents: Record<string, number>;
  places_libres: Record<string, number>;
  melanges: string[];
  /** Pré : hectares encore libres (null pour des box ou une stabulation). */
  surface_libre_ha?: number | null;
  /** Pré : têtes que la surface totale peut recevoir, une seule espèce à la fois. */
  estimation_pre?: Record<string, number>;
}

/** Un pré se décrit par sa surface ; des box ou une stabulation par des places en têtes. */
export const TYPES_AVEC_PRE: readonly string[] = ['PRE', 'MIXTE'];
export const TYPES_AVEC_BATIMENT: readonly string[] = ['BOX', 'STABULATION', 'MIXTE'];

/** Mêmes densités que le serveur (elevage.DENSITE_PRE_PAR_HA) : refuge de quelques semaines, foin apporté. */
export const DENSITE_PRE_PAR_HA: Record<string, number> = { EQUIDES: 2, BOVINS: 2, OVINS: 10, CAPRINS: 10, CAMELIDES: 5 };

/** « environ 4 équidés, ou 4 bovins, ou 20 ovins… » pour une surface en hectares. */
export function estimationPre(surfaceHa: number | null | undefined, libelle: (code: string) => string): string {
  const s = Number(surfaceHa) || 0;
  const morceaux = Object.entries(DENSITE_PRE_PAR_HA)
    .map(([code, d]) => [code, Math.floor(s * d)] as const)
    .filter(([, n]) => n > 0)
    .map(([code, n]) => `${n} ${libelle(code).toLowerCase()}`);
  return morceaux.length ? 'environ ' + morceaux.join(', ou ') : '';
}

export interface AccueilAnimaux {
  id: string;
  nom: string;
  type_accueil: TypeAccueil;
  type_libelle: string;
  latitude: number | null;
  longitude: number | null;
  adresse: string;
  commune_code: string | null;
  capacites: Record<string, number>;
  surface_ha: number | string | null;
  eau_sur_place: boolean;
  cloture: boolean;
  abri: boolean;
  contact_nom: string;
  contact_telephone: string;
  commentaire: string;
  crise: string | null;
  institution: string | null;
  valide: boolean;
  valide_le: string | null;
  actif: boolean;
  date_creation: string;
  occupation: OccupationAccueil;
  /** Reste inscrit pour les crises suivantes (relancé comme un accueil recensé hors crise). */
  reste_inscrit?: boolean;
  /** Faux : le propriétaire s'est déclaré indisponible ; aucun transfert aller n'y part. */
  disponible?: boolean;
  confirme_le?: string | null;
  fraicheur?: FraicheurAccueil;
}

/** Depuis quand l'accueil n'a pas été confirmé : relance tous les 15 jours en saison des feux,
 * une fois par an hors saison. */
export interface FraicheurAccueil {
  /** L'accueil est suivi (recensé hors crise, ou resté inscrit). */
  suivi: boolean;
  confirme_le: string | null;
  jours: number | null;
  periode_j: number;
  saison_des_feux: boolean;
  /** Sans nouvelles depuis trop longtemps : à reconfirmer avant d'y envoyer des bêtes. */
  a_confirmer: boolean;
  /** Le propriétaire est invité à mettre ses places à jour. */
  a_mettre_a_jour: boolean;
}

/** « aujourd'hui », « hier », « il y a 12 jours ». */
export function depuisJours(jours: number | null | undefined): string {
  if (jours == null) return 'jamais';
  return jours <= 0 ? "aujourd'hui" : jours === 1 ? 'hier' : `il y a ${jours} jours`;
}

/** Un accueil peut recevoir un transfert aller : validé et pas déclaré indisponible. */
export function accueilDisponible(a: Pick<AccueilAnimaux, 'valide' | 'disponible'>): boolean {
  return a.valide && a.disponible !== false;
}

export interface SaisieAccueil {
  nom: string;
  type_accueil: TypeAccueil;
  latitude: number;
  longitude: number;
  adresse?: string;
  capacites: Record<string, number>;
  surface_ha?: number | null;
  eau_sur_place: boolean;
  cloture: boolean;
  abri: boolean;
  contact_nom?: string;
  contact_telephone?: string;
  commentaire?: string;
  crise?: string | null;
  reste_inscrit?: boolean;
}

export interface LotResume {
  id: string;
  espece: EspeceElevage;
  espece_libelle: string;
  nombre_tetes: number;
  nom: string;
  lieu_dit: string;
  latitude: number;
  longitude: number;
  detenteur_nom: string;
  detenteur_telephone: string;
}

export interface TransfertAnimaux {
  id: string;
  lot: string;
  lot_resume: LotResume;
  crise: string | null;
  sens: SensTransfert;
  sens_libelle: string;
  tetes_prevues: number;
  tetes_chargees: number | null;
  tetes_arrivees: number | null;
  /** Chargées moins arrivées : positif, il manque des bêtes. */
  ecart: number | null;
  identifiants: string;
  accueil: string | null;
  accueil_nom: string | null;
  destination_libre: string;
  offre_transport: string | null;
  equipe: string | null;
  equipe_nom: string | null;
  par_detenteur: boolean;
  conducteur: string;
  vehicule: string;
  statut: StatutTransfert;
  statut_libelle: string;
  charge_le: string | null;
  remis_par: string;
  arrive_le: string | null;
  recu_par: string;
  commentaire: string;
  date_creation: string;
}

export interface SaisieTransfert {
  lot: string;
  tetes_prevues: number;
  sens: SensTransfert;
  accueil?: string | null;
  destination_libre?: string;
  offre_transport?: string | null;
  equipe?: string | null;
  par_detenteur?: boolean;
  conducteur?: string;
  vehicule?: string;
  identifiants?: string;
  commentaire?: string;
  crise?: string | null;
}

export interface AvancementTransfert {
  statut: Exclude<StatutTransfert, 'PREVU'>;
  /** CHARGÉ : têtes chargées ; ARRIVÉ : têtes arrivées. */
  tetes?: number | null;
  /** CHARGÉ : « remis par » ; ARRIVÉ : « reçu par ». */
  personne?: string;
}

export interface SignalementAnimaux {
  id: string;
  type_signalement: TypeSignalementAnimaux;
  type_libelle: string;
  espece: EspeceElevage;
  espece_libelle: string;
  nombre: number;
  latitude: number | null;
  longitude: number | null;
  commune_code: string | null;
  commentaire: string;
  crise: string | null;
  lot: string | null;
  statut: StatutSignalementAnimaux;
  statut_libelle: string;
  demande: string | null;
  date_signalement: string;
  a_une_photo: boolean;
}

export interface SaisieSignalement {
  type_signalement: TypeSignalementAnimaux;
  espece: EspeceElevage;
  nombre: number;
  latitude: number;
  longitude: number;
  commentaire?: string;
  crise?: string | null;
  /** 6 à 16 caractères hex minuscules, tirés à la création : le serveur dédoublonne sur
   * (utilisateur, code), un envoi rejoué après une réponse perdue ne crée pas de doublon. */
  identifiant_client?: string;
}

/** Un code de dédoublonnage : 12 caractères hex minuscules aléatoires. */
export function identifiantClient(): string {
  const octets = new Uint8Array(6);
  crypto.getRandomValues(octets);
  return Array.from(octets, o => o.toString(16).padStart(2, '0')).join('');
}

export interface LigneOrdre {
  id: string;
  lot: string;
  espece_libelle: string;
  nombre_tetes: number;
  lieu_dit: string;
  detenteur_nom: string;
  detenteur_telephone: string;
  autonomie: AutonomieEvacuation;
  prevenu_le: string | null;
  canaux: string[] | string | null;
  reponse: ReponseOrdre | '' | null;
  reponse_libelle: string | null;
  reponse_le: string | null;
  destination: string;
  commentaire: string;
  demande: string | null;
}

export interface BilanOrdre {
  lots: number; prevenus: number; a_appeler: number; sans_reponse: number; besoin_aide: number; autonomes: number;
}

export interface OrdreEvacuationAnimaux {
  id: string;
  crise: string;
  niveau: NiveauOrdre;
  niveau_libelle: string;
  zone: string | null;
  message: string;
  date_emission: string;
  lignes: LigneOrdre[];
  bilan: BilanOrdre;
}

export interface SaisieOrdre {
  crise: string;
  niveau: NiveauOrdre;
  message?: string;
  zone?: string | null;
  perimetre?: unknown | null;
  lots?: string[];
}

export interface SaisieReponseOrdre {
  ligne: string;
  reponse: ReponseOrdre;
  destination?: string;
  commentaire?: string;
}

export interface LigneSyntheseEspece {
  espece: EspeceElevage;
  libelle: string;
  lots: number;
  tetes: number;
  sur_place: number;
  en_route: number;
  accueillis: number;
  revenus: number;
  morts: number;
  perdus: number;
  a_evacuer: number;
}

export interface AccueilSynthese {
  id: string;
  nom: string;
  presents: Record<string, number>;
  surface_libre_ha?: number | null;
  places_libres: Record<string, number>;
  melanges: string[];
  disponible?: boolean;
  a_confirmer?: boolean;
}

export interface SyntheseAnimaux {
  par_espece: LigneSyntheseEspece[];
  /** Élevages tenus sur place, du plus pressé au moins pressé (12/12/2026). */
  maintenus?: MaintenuSynthese[];
  livraisons?: BilanLivraisons;
  transferts: number;
  transferts_en_cours: number;
  tetes_transportees: number;
  accueils: AccueilSynthese[];
  melanges: AccueilSynthese[];
  signalements_ouverts: number;
}

/** La demande créée par « Demander eau et nourriture », « … aide pour évacuer », « … un vétérinaire ». */
export interface DemandeCreee { demande: string; crise: string | null; }

/** Le libellé court d'une espèce quand la référence n'est pas encore chargée. */
export const ESPECES_PAR_DEFAUT: ChoixElevage[] = [
  { code: 'EQUIDES', libelle: 'Équidés (chevaux, poneys, ânes)' }, { code: 'BOVINS', libelle: 'Bovins' },
  { code: 'OVINS', libelle: 'Ovins' }, { code: 'CAPRINS', libelle: 'Caprins' }, { code: 'PORCINS', libelle: 'Porcins' },
  { code: 'VOLAILLES', libelle: 'Volailles' }, { code: 'LAPINS', libelle: 'Lapins' },
  { code: 'CAMELIDES', libelle: 'Camélidés (lamas, alpagas)' }, { code: 'APICULTURE', libelle: 'Ruches' },
  { code: 'COMPAGNIE', libelle: 'Chien, chat, petit animal' }, { code: 'AUTRES', libelle: 'Autres animaux' },
];

/** Les étapes d'un transfert, dans l'ordre : chacune propose la suivante. */
export function etapeSuivante(statut: StatutTransfert): Exclude<StatutTransfert, 'PREVU' | 'ANNULE'> | null {
  switch (statut) {
    case 'PREVU': return 'CHARGE';
    case 'CHARGE': return 'EN_ROUTE';
    case 'EN_ROUTE': return 'ARRIVE';
    default: return null;
  }
}

export const LIBELLE_ETAPE: Record<'CHARGE' | 'EN_ROUTE' | 'ARRIVE', string> = {
  CHARGE: 'Chargé', EN_ROUTE: 'En route', ARRIVE: 'Arrivé',
};

/** L'écart chargé / arrivé, seulement une fois arrivé : positif, il manque des bêtes. */
export function ecartTransfert(t: Pick<TransfertAnimaux, 'tetes_chargees' | 'tetes_arrivees' | 'ecart'>): number {
  if (t.ecart != null) return t.ecart;
  if (t.tetes_chargees == null || t.tetes_arrivees == null) return 0;
  return t.tetes_chargees - t.tetes_arrivees;
}

/** Le message d'erreur du serveur (DRF : detail, ou le premier champ en faute). */
export function messageErreurElevage(e: unknown, defaut = 'L\'opération a échoué. Réessayez.'): string {
  const corps = (e as { error?: unknown } | null)?.error;
  if (corps && typeof corps === 'object') {
    const c = corps as Record<string, unknown>;
    if (typeof c['detail'] === 'string') return c['detail'];
    for (const valeur of Object.values(c)) {
      if (typeof valeur === 'string') return valeur;
      if (Array.isArray(valeur) && typeof valeur[0] === 'string') return valeur[0];
    }
  }
  return defaut;
}

@Injectable({ providedIn: 'root' })
export class ElevageService {
  private readonly url = `${environment.apiUrl}/animaux`;

  constructor(private http: HttpClient) {}

  // ── Référence ──
  reference(): Observable<ReferenceElevage> {
    return this.http.get<ReferenceElevage>(`${this.url}/lots/reference/`);
  }

  // ── Lots ──
  lots(filtres: FiltresLots = {}): Observable<LotAnimaux[]> {
    const params: Record<string, string> = {};
    if (filtres.miens) params['miens'] = '1';
    if (filtres.crise) params['crise'] = filtres.crise;
    if (filtres.espece) params['espece'] = filtres.espece;
    if (filtres.etat) params['etat'] = filtres.etat;
    if (filtres.a_verifier) params['a_verifier'] = '1';
    if (filtres.actifs === false) params['actifs'] = '0';
    return this.http.get<LotAnimaux[]>(`${this.url}/lots/`, { params });
  }

  mesLots(): Observable<LotAnimaux[]> { return this.lots({ miens: true }); }

  lot(id: string): Observable<LotAnimaux> {
    return this.http.get<LotAnimaux>(`${this.url}/lots/${id}/`);
  }

  creerLot(saisie: SaisieLot): Observable<LotAnimaux> {
    return this.http.post<LotAnimaux>(`${this.url}/lots/`, saisie);
  }

  modifierLot(id: string, saisie: Partial<SaisieLot>): Observable<LotAnimaux> {
    return this.http.patch<LotAnimaux>(`${this.url}/lots/${id}/`, saisie);
  }

  /** « J'ai récupéré mon animal » : clôt le suivi et prévient l'équipe et la mairie. */
  animalRecupere(id: string): Observable<unknown> {
    return this.http.post(`${this.url}/lots/${id}/recupere/`, {});
  }

  /** Retire le lot du registre (actif = false, conservé un an). */
  retirerLot(id: string): Observable<void> {
    return this.http.delete<void>(`${this.url}/lots/${id}/`);
  }

  demanderRavitaillement(id: string, note = ''): Observable<DemandeCreee> {
    return this.http.post<DemandeCreee>(`${this.url}/lots/${id}/ravitaillement/`, { note });
  }

  demanderAide(id: string, note = ''): Observable<DemandeCreee> {
    return this.http.post<DemandeCreee>(`${this.url}/lots/${id}/aide/`, { note });
  }

  demanderSoins(id: string, note = ''): Observable<DemandeCreee> {
    return this.http.post<DemandeCreee>(`${this.url}/lots/${id}/soins/`, { note });
  }

  /** Confirme les effectifs (relance annuelle). */
  confirmerLot(id: string): Observable<LotAnimaux> {
    return this.http.post<LotAnimaux>(`${this.url}/lots/${id}/confirmer/`, {});
  }

  pertes(id: string, pertes: { tetes_mortes?: number; tetes_perdues?: number }): Observable<LotAnimaux> {
    return this.http.post<LotAnimaux>(`${this.url}/lots/${id}/pertes/`, pertes);
  }

  miseALAbri(id: string, abri: boolean, note?: string): Observable<LotAnimaux> {
    return this.http.post<LotAnimaux>(`${this.url}/lots/${id}/mise-a-l-abri/`, note === undefined ? { abri } : { abri, note });
  }

  // ── Maintien sur place ──
  maintien(id: string, saisie: SaisieMaintien): Observable<LotAnimaux> {
    return this.http.post<LotAnimaux>(`${this.url}/lots/${id}/maintien/`, saisie);
  }

  /** Demande de groupe électrogène (famille Matériel). */
  demanderGroupe(id: string, note = ''): Observable<DemandeCreee> {
    return this.http.post<DemandeCreee>(`${this.url}/lots/${id}/groupe/`, { note });
  }

  // ── Livraisons (norias) ──
  livraisons(filtres: { lot?: string; crise?: string | null; en_cours?: boolean } = {}): Observable<LivraisonAnimaux[]> {
    const params: Record<string, string> = {};
    if (filtres.lot) params['lot'] = filtres.lot;
    if (filtres.crise) params['crise'] = filtres.crise;
    if (filtres.en_cours) params['en_cours'] = '1';
    return this.http.get<LivraisonAnimaux[]>(`${this.url}/livraisons/`, { params });
  }

  creerLivraison(saisie: SaisieLivraison): Observable<LivraisonAnimaux> {
    return this.http.post<LivraisonAnimaux>(`${this.url}/livraisons/`, saisie);
  }

  avancerLivraison(id: string, avancement: AvancementLivraison): Observable<LivraisonAnimaux> {
    return this.http.post<LivraisonAnimaux>(`${this.url}/livraisons/${id}/avancer/`, corpsAvancementLivraison(avancement));
  }

  citernes(nature: 'EAU' | 'GAZOLE' | 'GROUPE'): Observable<Citerne[]> {
    return this.http.get<Citerne[]>(`${this.url}/livraisons/citernes/`, { params: { nature } });
  }

  // ── Lieux d'accueil ──
  accueils(valides = false): Observable<AccueilAnimaux[]> {
    return this.http.get<AccueilAnimaux[]>(`${this.url}/accueils/`, { params: valides ? { valides: '1' } : {} });
  }

  creerAccueil(saisie: SaisieAccueil): Observable<AccueilAnimaux> {
    return this.http.post<AccueilAnimaux>(`${this.url}/accueils/`, saisie);
  }

  validerAccueil(id: string): Observable<AccueilAnimaux> {
    return this.http.post<AccueilAnimaux>(`${this.url}/accueils/${id}/valider/`, {});
  }

  /** « Toujours disponible » (corps vide), places à jour (capacites) ou « plus disponible ». */
  confirmerAccueil(id: string, confirmation: { disponible?: boolean; capacites?: Record<string, number>; surface_ha?: number } = {}): Observable<AccueilAnimaux> {
    return this.http.post<AccueilAnimaux>(`${this.url}/accueils/${id}/confirmer/`, confirmation);
  }

  // ── Transferts ──
  transferts(filtres: { lot?: string; crise?: string | null; en_cours?: boolean } = {}): Observable<TransfertAnimaux[]> {
    const params: Record<string, string> = {};
    if (filtres.lot) params['lot'] = filtres.lot;
    if (filtres.crise) params['crise'] = filtres.crise;
    if (filtres.en_cours) params['en_cours'] = '1';
    return this.http.get<TransfertAnimaux[]>(`${this.url}/transferts/`, { params });
  }

  creerTransfert(saisie: SaisieTransfert): Observable<TransfertAnimaux> {
    return this.http.post<TransfertAnimaux>(`${this.url}/transferts/`, saisie);
  }

  avancerTransfert(id: string, avancement: AvancementTransfert): Observable<TransfertAnimaux> {
    const corps: Record<string, unknown> = { statut: avancement.statut };
    if (avancement.tetes != null) corps['tetes'] = avancement.tetes;
    if (avancement.personne) corps['personne'] = avancement.personne;
    return this.http.post<TransfertAnimaux>(`${this.url}/transferts/${id}/avancer/`, corps);
  }

  // ── Signalements ──
  signalements(filtres: { ouverts?: boolean; crise?: string | null } = {}): Observable<SignalementAnimaux[]> {
    const params: Record<string, string> = {};
    if (filtres.ouverts) params['ouverts'] = '1';
    if (filtres.crise) params['crise'] = filtres.crise;
    return this.http.get<SignalementAnimaux[]>(`${this.url}/signalements/`, { params });
  }

  /** Multipart : la photo part avec le signalement. */
  signaler(saisie: SaisieSignalement, photo?: Blob | null): Observable<SignalementAnimaux> {
    return this.http.post<SignalementAnimaux>(`${this.url}/signalements/`, formulaireSignalement(saisie, photo));
  }

  candidats(signalement: string): Observable<LotAnimaux[]> {
    return this.http.get<LotAnimaux[]>(`${this.url}/signalements/${signalement}/candidats/`);
  }

  traiterSignalement(id: string, geste: { lot?: string; prendre_en_charge?: boolean; clore?: boolean }): Observable<SignalementAnimaux> {
    return this.http.post<SignalementAnimaux>(`${this.url}/signalements/${id}/traiter/`, geste);
  }

  // ── Ordres d'évacuation ──
  ordres(crise: string): Observable<OrdreEvacuationAnimaux[]> {
    return this.http.get<OrdreEvacuationAnimaux[]>(`${this.url}/ordres/`, { params: { crise } });
  }

  emettreOrdre(saisie: SaisieOrdre): Observable<OrdreEvacuationAnimaux> {
    return this.http.post<OrdreEvacuationAnimaux>(`${this.url}/ordres/`, saisie);
  }

  /** Par le détenteur, ou la mairie pour lui après l'avoir eu au téléphone. */
  repondreOrdre(saisie: SaisieReponseOrdre): Observable<{ reponse: ReponseOrdre; demande: string | null }> {
    return this.http.post<{ reponse: ReponseOrdre; demande: string | null }>(`${this.url}/reponse-ordre/`, saisie);
  }

  // ── Suivi des élevages (31/12/2026) ──
  suivis(crise: string): Observable<SuiviAnimaux[]> {
    return this.http.get<SuiviAnimaux[]>(`${this.url}/suivis/`, { params: { crise } });
  }

  ouvrirSuivi(lot: string, crise: string): Observable<SuiviAnimaux> {
    return this.http.post<SuiviAnimaux>(`${this.url}/lots/${lot}/ouvrir-suivi/`, { crise });
  }

  decider(suivi: string, conduite: ConduiteAnimaux, note = ''): Observable<SuiviAnimaux> {
    return this.http.post<SuiviAnimaux>(`${this.url}/suivis/${suivi}/decider/`, { conduite, note });
  }

  ravitaillementFait(suivi: string): Observable<SuiviAnimaux> {
    return this.http.post<SuiviAnimaux>(`${this.url}/suivis/${suivi}/ravitaille/`, {});
  }

  cloreSuivi(suivi: string, motif = ''): Observable<SuiviAnimaux> {
    return this.http.post<SuiviAnimaux>(`${this.url}/suivis/${suivi}/clore/`, { motif });
  }

  // ── Synthèse ──
  synthese(crise: string): Observable<SyntheseAnimaux> {
    return this.http.get<SyntheseAnimaux>(`${this.url}/synthese/`, { params: { crise } });
  }
}

/** Le corps multipart d'un signalement (partagé avec la file hors ligne du terrain). */
export function formulaireSignalement(saisie: SaisieSignalement, photo?: Blob | null): FormData {
  const f = new FormData();
  f.append('type_signalement', saisie.type_signalement);
  f.append('espece', saisie.espece);
  f.append('nombre', String(saisie.nombre));
  f.append('latitude', String(saisie.latitude));
  f.append('longitude', String(saisie.longitude));
  if (saisie.commentaire) f.append('commentaire', saisie.commentaire);
  if (saisie.crise) f.append('crise', saisie.crise);
  if (saisie.identifiant_client) f.append('identifiant_client', saisie.identifiant_client);
  if (photo) f.append('photo', photo, 'photo.jpg');
  return f;
}

/** Le corps de /livraisons/{id}/avancer/ (partagé avec la file hors ligne du terrain). */
export function corpsAvancementLivraison(a: AvancementLivraison): Record<string, unknown> {
  const corps: Record<string, unknown> = { statut: a.statut };
  if (a.quantite != null) corps['quantite'] = a.quantite;
  if (a.personne) corps['personne'] = a.personne;
  return corps;
}
