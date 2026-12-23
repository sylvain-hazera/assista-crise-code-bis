/**
 * Une cellule d'un fichier CSV fabriqué dans le navigateur, entre guillemets.
 *
 * Deux règles, tenues ici pour tous les exports du site :
 *
 * - les guillemets du texte sont doublés, sinon un titre qui en contient décale les colonnes ;
 * - un texte qui commence par `=`, `+`, `-`, `@`, une tabulation ou un retour chariot reçoit
 *   une apostrophe devant lui : un tableur le lirait comme une formule, et ces textes viennent
 *   souvent de formulaires ouverts au public. Même règle que les exports faits par le serveur.
 *
 * Un nombre (latitude négative, quantité) est écrit tel quel : ce n'est pas un texte saisi.
 */
export function celluleCsv(valeur: unknown): string {
  if (valeur === null || valeur === undefined) return '""';
  if (typeof valeur === 'number') return `"${Number.isFinite(valeur) ? valeur : ''}"`;
  let texte = String(valeur);
  if (/^[=+\-@\t\r]/.test(texte)) texte = `'${texte}`;
  return `"${texte.replace(/"/g, '""')}"`;
}

/** Une ligne de CSV : les cellules, séparées par `separateur` (virgule par défaut). */
export function ligneCsv(valeurs: unknown[], separateur = ','): string {
  return valeurs.map(celluleCsv).join(separateur);
}
