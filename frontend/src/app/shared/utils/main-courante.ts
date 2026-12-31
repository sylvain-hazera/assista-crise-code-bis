import { CategorieMainCourante, JournalCollectivite } from '../models/journal-collectivite.model';

export type FiltreMainCourante = '' | CategorieMainCourante | 'IMPORTANT' | 'RADIO';

/** Messages de canaux radio ouverts à tous, recopiés par une tablette hors connexion (31/12/2026). */
export function radioPublique(entrees: JournalCollectivite[]): JournalCollectivite[] {
  return entrees.filter(e => e.radio_publique);
}

/** Le fil de la cellule : sans les canaux radio publics, sauf à les demander. */
export function filDeLaCellule(entrees: JournalCollectivite[], filtre: FiltreMainCourante = ''): JournalCollectivite[] {
  if (filtre === 'RADIO') return radioPublique(entrees);
  return entrees.filter(e => !e.radio_publique && (!filtre
    || (filtre === 'IMPORTANT' ? !!e.importance && e.importance !== 'NORMALE' : e.categorie === filtre)));
}
