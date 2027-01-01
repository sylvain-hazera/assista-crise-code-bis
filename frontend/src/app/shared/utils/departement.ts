/** Le numéro du département d'un code de commune : « 33281 » -> « 33 », « 97411 » -> « 974 ». */
export function departementDe(codeCommune: string): string {
  return codeCommune.slice(0, codeCommune.startsWith('97') || codeCommune.startsWith('98') ? 3 : 2);
}
