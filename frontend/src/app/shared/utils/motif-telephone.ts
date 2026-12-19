import { NUMEROS_LOCAUX_COURTS, indicatifLocalDe, territoireActif } from './territoire';
/** Numéros de téléphone acceptés à la saisie (19/12/2026, Nouvelle-Calédonie).
 *
 * - international : « + » ou « 00 », puis 6 à 15 chiffres (E.164 : +687 79 12 34, +33 6…) ;
 * - national français : dix chiffres commençant par 0 (06 12 34 56 78) ;
 * - local d'une collectivité du Pacifique ou de l'Atlantique : six chiffres (79 12 34,
 *   Nouvelle-Calédonie, Wallis-et-Futuna, Saint-Pierre-et-Miquelon) ou huit (87 12 34 56,
 *   Polynésie), complété par l'indicatif du territoire (backend/core/telephone.py).
 * Espaces, points et tirets admis entre les chiffres. */
export const MOTIF_TELEPHONE =
  /^(?:(?:\+|00)\s*[1-9](?:[\s.-]*\d){5,14}|0\s*[1-9](?:[\s.-]*\d{2}){4}|\d{2}(?:[\s.-]*\d{2}){2}|\d{2}(?:[\s.-]*\d{2}){3})$/;

/** Numéro local court (six chiffres en Nouvelle-Calédonie, à Wallis-et-Futuna et à
 * Saint-Pierre-et-Miquelon, huit en Polynésie) complété par l'indicatif à l'envoi (19/12/2026),
 * d'après la commune choisie ou, à défaut, le territoire affiché : sur le central, rien d'autre
 * ne dirait au serveur qu'il ne s'agit pas d'une saisie incomplète. Tout autre numéro est rendu
 * tel quel. */
export function completerIndicatif(numero: string | null | undefined, ...codesCommune: (string | null | undefined)[]): string {
  const brut = (numero ?? '').trim();
  const chiffres = brut.replace(/[\s.-]/g, '');
  if (!/^\d{6}(\d{2})?$/.test(chiffres)) { return brut; }
  const indicatif = codesCommune.map(c => indicatifLocalDe(c)).find(i => !!i)
    ?? (territoireActif().indicatif in NUMEROS_LOCAUX_COURTS ? territoireActif().indicatif : null);
  return indicatif && NUMEROS_LOCAUX_COURTS[indicatif] === chiffres.length ? `+${indicatif}${chiffres}` : brut;
}
