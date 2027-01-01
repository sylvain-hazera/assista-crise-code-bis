/** Ce qui manque à un dossier pour être traité (core/besoins_moyens.py, 01/01/2027). */
export interface BesoinMoyens {
  id: string;
  genre: 'MATERIEL' | 'RENFORT';
  libelle: string;
  /** « #sacs-de-sable » */
  etiquette: string;
  quantite: number;
  urgent: boolean;
  precision: string;
  statut: 'DEMANDE' | 'RESERVE' | 'SERVI' | 'ANNULE';
  statut_libelle: string;
  declare_le: string;
}

export interface Dossier {
  id: string;

  numero: string;

  crise: string;
  crise_nom: string;

  competence: string;
  competence_nom: string;
  /** Classement « quoi + pour qui » de la demande (27/11/2026). */
  demande_type?: string | null;
  demande_type_nom?: string | null;
  demande_beneficiaire?: string | null;
  demande_categorie_animaux?: string | null;
  /** Nature du Besoin capturé à la création (COMPETENCE/MATERIEL/MIXTE) -- classe le dossier
   * ressource/matériel sur la page Cellule de crise, voir Dossier.besoin. */
  besoin_nature?: 'COMPETENCE' | 'MATERIEL' | 'MIXTE' | null;

  equipe?: string;
  equipe_nom?: string;
  /** Je suis le chef ou le régulateur de l'équipe affectée. */
  je_dirige?: boolean;
  besoins_moyens?: BesoinMoyens[];

  mission?: string | null;
  /** Dossier générique : ouvert pour une mission d'intérêt général, à la demande d'une
   * institution et non d'une personne. Il n'a donc ni demande ni signalement d'origine. */
  generique?: boolean;
  institution_demandeuse?: string | null;
  institution_demandeuse_nom?: string | null;
  mission_titre?: string | null;

  demande?: string | null;
  information?: string | null;
  information_titre?: string | null;

  latitude?: number | null;
  longitude?: number | null;
  has_photo?: boolean;
  commune?: string | null;

  contact_nom?: string | null;
  contact_telephone?: string | null;
  contact_email?: string | null;
  description_origine?: string | null;
  /** Dans la fiche ouverte seulement, pour qui intervient ; effacées à la clôture. */
  consignes_acces?: string | null;
  a_consignes_acces?: boolean;

  titre: string;
  description: string;

  statut: string;
  priorite: 'URGENTE' | 'NORMALE' | 'BASSE';
  priorite_libelle?: string;
  ordre: number;

  date_creation: string;
  date_affectation?: string;
  date_resolution?: string;
  date_cloture?: string;

  unread_count?: number;
  has_updates?: boolean;

  important?: boolean;                  // lecture seule, voir DossierService.marquerImportant
  date_signalement_important?: string | null;

  regulateurs?: { id: string; nom: string; email: string; telephone: string | null }[];

  /** Poste de la cellule à qui revient le dossier (core/cellule_coordination.py, 29/11/2026). */
  poste?: 'SOUTIEN' | 'LOGISTIQUE' | 'COORDINATION';
  poste_cellule?: string;
  poste_transmis_par_nom?: string | null;
  poste_transmis_le?: string | null;
}
