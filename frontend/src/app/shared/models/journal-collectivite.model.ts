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
  /** APK pilotage hors connexion (01/12/2026) : heure réelle de la saisie, quand l'entrée a été
   * remise au serveur plus tard (date_creation est alors l'heure de réception). */
  date_evenement?: string | null;
  /** Message d'un canal radio ouvert à tous : rangé à part du fil de la cellule. */
  radio_publique?: boolean;
}

/** L'heure qui fait foi pour une entrée : celle de la saisie si elle a été faite hors connexion. */
export function heureEntree(e: Pick<JournalCollectivite, 'date_creation' | 'date_evenement'>): string {
  return e.date_evenement || e.date_creation;
}

export type CategorieMainCourante = 'INFORMATION' | 'DECISION' | 'ACTION' | 'POINT';
export type ImportanceMainCourante = 'NORMALE' | 'IMPORTANTE' | 'CRITIQUE';

export interface NouvelleEntree {
  contenu: string;
  categorie: CategorieMainCourante;
  importance: ImportanceMainCourante;
  origine: string;
}
