import { Component } from '@angular/core';

/**
 * Rappel des numéros d'urgence EN TÊTE des formulaires publics de demande et de signalement
 * (demande du 14/12/2026, présentation au SDIS 40). Le pied de page le disait déjà, mais on ne
 * le lit qu'après avoir rempli le formulaire : une personne en danger doit lire « 18 / 112 »
 * avant la première case. La plateforme est faite pour ce qui ne relève PAS de l'urgence
 * vitale, et c'est ainsi qu'elle soulage le 18 au lieu de le court-circuiter.
 */
@Component({
  selector: 'app-bandeau-urgence',
  standalone: true,
  template: `
    <aside class="bandeau-urgence" role="note" aria-label="Numéros d'urgence">
      <span class="material-icons" aria-hidden="true">emergency</span>
      <p>
        <strong>Danger immédiat, personne blessée, départ de feu&nbsp;:</strong>
        appelez le <a href="tel:18">18</a> ou le <a href="tel:112">112</a>.
        Ce formulaire n'alerte pas les secours.
      </p>
    </aside>
  `,
  styles: [`
    .bandeau-urgence {
      display: flex; gap: 10px; align-items: flex-start;
      margin: 0 0 16px; padding: 10px 14px; border-radius: 8px;
      background: var(--ac-red-bg, #fdecea); color: var(--ac-red-text, #8a1c13);
      border: 1px solid var(--ac-red-border, #f5c2bd);
    }
    .bandeau-urgence p { margin: 0; line-height: 1.4; }
    .bandeau-urgence a { color: inherit; font-weight: 700; font-size: 1.1em; text-decoration: underline; }
    .bandeau-urgence .material-icons { flex-shrink: 0; }
  `],
})
export class BandeauUrgenceComponent {}
