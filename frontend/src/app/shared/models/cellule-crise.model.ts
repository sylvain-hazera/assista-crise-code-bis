/** Réponse de GET /api/crises/<id>/cellule/ -- un seul appel au chargement de la page Cellule
 * de crise : provisionne la cellule (Team + salon Matrix) au passage côté backend et retourne
 * les compteurs qui alimentent les badges des 3 panneaux (ressource/moyen/coordination). */
export interface CelluleCrise {
  equipe_id: string;
  salon_room_id: string | null;
  salon_pret: boolean;
  compteurs: {
    dossiers_ressource_en_attente: number;
    dossiers_moyen_en_attente: number;
    dossiers_non_qualifies_en_attente: number;
    retours_externes_non_lus: number;
    institutions_acteur_en_attente: number;
  };
  /** Par poste, avec les mêmes règles que les listes de la page (core/cellule_coordination.py). */
  a_traiter: ATraiter | null;
}

export type PosteCellule = 'SOUTIEN' | 'LOGISTIQUE' | 'COORDINATION';

export interface CompteursPoste {
  en_attente: number;
  urgents: number;
  a_confirmer: number;
  actions_en_retard: number;
  alertes_terrain?: number;
  urgences?: number;
}

export interface ATraiter {
  postes: Record<PosteCellule, CompteursPoste>;
  point_du: boolean;
  releves_en_attente: number;
}

/** GET /api/crises/<id>/cellule/urgences/ */
export interface MessageUrgent {
  event_id: string;
  texte: string;
  horodatage: number;
  expediteur_nom: string;
  equipe_nom: string;
  equipe_id: string | null;
}
