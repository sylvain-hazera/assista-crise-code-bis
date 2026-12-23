/**
 * Le jour (AAAA-MM-JJ) d'un instant, tel qu'il se lit sur l'horloge de l'appareil, ou dans le
 * fuseau donné.
 *
 * À employer à la place de `date.toISOString().slice(0, 10)`, qui rend le jour UTC : en
 * métropole c'est la veille entre minuit et 1 h ou 2 h, à Nouméa jusqu'à 11 h, et aux Antilles
 * le lendemain dès 20 h. Une date proposée, une péremption ou une disponibilité se décalaient
 * alors d'un jour sans que rien ne le montre.
 */
export function jourLocal(date: Date = new Date(), fuseau?: string): string {
  if (fuseau) {
    try {
      // « fr-CA » écrit les dates sous la forme AAAA-MM-JJ.
      return new Intl.DateTimeFormat('fr-CA', {
        timeZone: fuseau, year: 'numeric', month: '2-digit', day: '2-digit',
      }).format(date);
    } catch { /* fuseau inconnu du navigateur : on rend le jour de l'appareil */ }
  }
  const mois = String(date.getMonth() + 1).padStart(2, '0');
  const jour = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${mois}-${jour}`;
}
