export interface JournalCollectivite {
  id: string;
  institution: string;
  crise: string;                  // UUID de la Crisis (FK) — une institution peut être
                                   // impliquée sur plusieurs crises actives simultanément,
                                   // le journal est rattaché à une crise précise.
  crise_nom: string | null;
  auteur: string | null;
  auteur_nom: string;
  contenu: string;
  date_creation: string;
  // Main courante conforme aux guides (29/11/2026) : numéro, catégorie, importance, origine,
  // objet de la cellule qui l'a produite, et état/échéance de l'action liée.
  numero?: number | null;
  categorie?: CategorieMainCourante;
  categorie_libelle?: string;
  importance?: ImportanceMainCourante;
  importance_libelle?: string;
  origine?: string;
  lien_type?: string;
  lien_id?: string;
  automatique?: boolean;
  action_statut?: string | null;
  action_echeance?: string | null;
}

export type CategorieMainCourante = 'INFORMATION' | 'DECISION' | 'ACTION' | 'POINT';
export type ImportanceMainCourante = 'NORMALE' | 'IMPORTANTE' | 'CRITIQUE';

export interface NouvelleEntree {
  contenu: string;
  categorie: CategorieMainCourante;
  importance: ImportanceMainCourante;
  origine: string;
}
