/** Un en-tête ou un nom de champ, ramené à des mots simples : « E-mail » et « e_mail » → « e mail ». */
function motsDe(texte: string): string {
  return texte.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
}

/**
 * Propose, pour chaque champ attendu par un import, la colonne du fichier dont l'en-tête lui
 * ressemble. Ce n'est qu'une proposition : l'écran la laisse modifier.
 *
 * Trois passes, de la plus sûre à la plus large, et une colonne retenue n'est jamais reproposée :
 * l'en-tête EST le champ ; il commence par lui ; il le contient comme mot entier. Chercher
 * seulement « contient » associait le champ « nom » à la colonne « Prénom » (qui contient
 * « nom ») et « adresse » à « Adresse email » : tout un annuaire importé avec le prénom à la
 * place du nom.
 */
export function preselectionnerColonnes<C extends string>(champs: readonly C[], colonnes: readonly string[]): Partial<Record<C, string>> {
  const choix: Partial<Record<C, string>> = {};
  const prises = new Set<string>();
  const sansEspace = (s: string) => s.replace(/ /g, '');
  const passes: ((colonne: string, champ: string) => boolean)[] = [
    (colonne, champ) => colonne === champ || sansEspace(colonne) === sansEspace(champ),
    (colonne, champ) => colonne.startsWith(champ + ' '),
    (colonne, champ) => ` ${colonne} `.includes(` ${champ} `),
  ];
  for (const correspond of passes) {
    for (const champ of champs) {
      if (choix[champ]) { continue; }
      const cible = motsDe(champ);
      const trouvee = colonnes.find(c => !prises.has(c) && !!motsDe(c) && correspond(motsDe(c), cible));
      if (trouvee) { choix[champ] = trouvee; prises.add(trouvee); }
    }
  }
  return choix;
}
