/** Du HTML dont chaque valeur insérée a été échappée. Seule la fonction `html` en produit. */
export class FragmentHtml {
  constructor(private readonly texte: string) {}
  toString(): string { return this.texte; }
}

export function echapperHtml(valeur: unknown): string {
  return String(valeur ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
}

/** Gabarit pour les bulles de carte (22/12/2026) : `setHTML` interprète ce qu'on lui donne, et
 * ces textes viennent du public (demandes, offres) ou des radios. Toute valeur `${…}` est
 * échappée ; seul un autre `html\`…\`` (ou un tableau de ceux-ci) passe tel quel.
 *
 *   popup.setHTML(html`<strong>${titre}</strong>${date ? html`<br>${date}` : ''}`.toString()) */
export function html(morceaux: TemplateStringsArray, ...valeurs: unknown[]): FragmentHtml {
  const rendre = (v: unknown): string => v instanceof FragmentHtml ? v.toString()
    : Array.isArray(v) ? v.map(rendre).join('') : echapperHtml(v);
  return new FragmentHtml(morceaux.reduce((sortie, m, i) => sortie + rendre(valeurs[i - 1]) + m));
}
