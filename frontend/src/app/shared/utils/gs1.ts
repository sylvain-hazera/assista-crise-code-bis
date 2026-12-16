/**
 * Les codes GS1 des emballages médicaux (16/12/2026) : un même code porte le produit (GTIN),
 * la date de péremption et le numéro de lot. Lus en réception, ils remplissent la saisie.
 *
 * Deux écritures possibles : lisible « (01)03401234567890(17)271231(10)AB12 », ou brute telle
 * que la rend un lecteur, champs variables séparés par le caractère GS (0x1D), parfois précédée
 * d'un identifiant de symbologie (« ]d2 », « ]C1 », « ]Q3 »).
 */
export interface Gs1 { gtin: string; peremption: string | null; lot: string | null }

const FIXES: Record<string, number> = { '01': 14, '02': 14, '11': 6, '13': 6, '15': 6, '16': 6, '17': 6 };

function date(aammjj: string): string | null {
  if (!/^\d{6}$/.test(aammjj)) return null;
  const [a, m, j] = [aammjj.slice(0, 2), aammjj.slice(2, 4), aammjj.slice(4, 6)];
  if (+m < 1 || +m > 12) return null;
  const annee = 2000 + +a;
  // « 00 » en jour : le dernier jour du mois.
  const jour = j === '00' ? new Date(annee, +m, 0).getDate() : +j;
  return `${annee}-${m}-${String(jour).padStart(2, '0')}`;
}

export function lireGs1(texte: string): Gs1 | null {
  let t = (texte ?? '').trim().replace(/^\](d2|C1|Q3|e0)/, '');
  const champs: Record<string, string> = {};
  if (t.startsWith('(')) {
    for (const m of t.matchAll(/\((\d{2,4})\)([^(]*)/g)) { champs[m[1]] = m[2]; }
  } else {
    while (t.length >= 2) {
      const ia = t.slice(0, 2);
      if (FIXES[ia]) { champs[ia] = t.slice(2, 2 + FIXES[ia]); t = t.slice(2 + FIXES[ia]); continue; }
      if (ia === '10' || ia === '21') {
        const fin = t.indexOf('\x1d', 2);
        champs[ia] = fin < 0 ? t.slice(2) : t.slice(2, fin);
        t = fin < 0 ? '' : t.slice(fin + 1);
        continue;
      }
      break;
    }
  }
  const gtin = champs['01'];
  if (!gtin || !/^\d{14}$/.test(gtin)) return null;
  return { gtin, peremption: champs['17'] ? date(champs['17']) : null, lot: champs['10']?.trim() || null };
}

/** Le GTIN-14 et ses écritures courtes (EAN-13, UPC) : l'article peut porter l'une ou l'autre. */
export function formesDuGtin(gtin: string): string[] {
  const formes = [gtin];
  let g = gtin;
  while (g.startsWith('0') && g.length > 8) { g = g.slice(1); formes.push(g); }
  return formes;
}
