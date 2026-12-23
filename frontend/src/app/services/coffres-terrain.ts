import { CoffreChiffre } from './coffre-chiffre';

/**
 * Les coffres de l'espace terrain appartiennent à UN compte, dans UNE zone (réel ou formation).
 *
 * Jusqu'au 22/12/2026 leurs noms étaient fixes : sur un téléphone ou une tablette partagés, ce
 * qu'une personne avait saisi sans réseau partait sous le compte de la suivante, qui lisait
 * aussi ses missions gardées et héritait de son accord de partage de position ; et une saisie
 * réelle encore en attente partait en formation après une bascule. Le nom porte désormais le
 * compte et la zone : chacun retrouve les siens, et seulement les siens.
 */
export type UsageCoffreTerrain = 'copies' | 'envois' | 'photos' | 'suivi';
export type ZoneTerrain = 'PROD' | 'DEMO';

const RACINE = 'assista-crise-terrain';
export const ZONES_TERRAIN: ZoneTerrain[] = ['PROD', 'DEMO'];
/** Compte inconnu (personne de connecté) : un coffre à part, jamais celui de quelqu'un. */
export const SANS_COMPTE = 'sans-compte';

/** Le nom d'avant le 22/12/2026, sans compte ni zone. */
export function nomCoffreHerite(usage: UsageCoffreTerrain): string {
  return `${RACINE}-${usage}`;
}

export function nomCoffreTerrain(usage: UsageCoffreTerrain, compte: string | null | undefined, zone: ZoneTerrain): string {
  return `${RACINE}-${usage}-${zone.toLowerCase()}-${compte || SANS_COMPTE}`;
}

/**
 * Efface ce que l'espace terrain a GARDÉ POUR LA LECTURE (missions, alertes, dossiers) pour ce
 * compte : appelé à toute déconnexion. Les envois en attente, eux, restent : une session qui
 * expire ne doit pas détruire un constat pas encore parti ; il repartira quand la même personne
 * se reconnectera. Seule la déconnexion de l'espace terrain, qui prévient, efface tout.
 */
export function effacerCopiesTerrain(compte: string | null | undefined): void {
  if (!compte) return;
  for (const zone of ZONES_TERRAIN) {
    new CoffreChiffre(nomCoffreTerrain('copies', compte, zone)).vider().catch(() => {});
  }
}
