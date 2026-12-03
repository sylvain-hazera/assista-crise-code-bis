/**
 * Le lien avec l'APK « Pilotage » (02/12/2026), quand /pilotage s'affiche dans l'application
 * Android : elle expose `window.AssistaCrisePoste`. Ailleurs (navigateur, iPad), rien ne change.
 */
export interface PontPoste {
  /** Ouvre un écran natif : RADIO, MAIN_COURANTE, COMPTE, CARTE. */
  ouvrir(ecran: string): void;
  /** Formation oui/non : l'application change de zone et rouvre la page. */
  formation(oui: boolean): void;
  /** `{"messages": n, "mentions": n}` : messages radio non lus. */
  etat(): string;
  /** La page annonce qu'elle porte la barre du bas (l'application masque alors la sienne). */
  presente?(): void;
}

export function pontPoste(): PontPoste | null {
  return (window as unknown as { AssistaCrisePoste?: PontPoste }).AssistaCrisePoste ?? null;
}

/** Posé (sessionStorage) par le bouton « Administration » de /pilotage : l'en-tête de
 * l'administration propose alors le retour au poste. */
export const RETOUR_PILOTAGE = 'retour_pilotage';
