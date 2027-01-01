import { Component, Input } from '@angular/core';

import { DureeEpisode } from '../../../models/veille.model';
import { EpisodePluieComponent } from './episode-pluie.component';

/** Le tableau de l'épisode pluvieux pour le terrain et le pilotage (01/01/2027). Replié au départ :
 * un département entier ne se charge que si la personne l'ouvre. */
@Component({
  selector: 'app-tableau-pluie',
  standalone: true,
  imports: [EpisodePluieComponent],
  template: `
    <button type="button" class="ouvrir" [attr.aria-expanded]="ouvert" (click)="ouvert = !ouvert">
      <span class="material-icons" aria-hidden="true">{{ ouvert ? 'expand_less' : 'expand_more' }}</span>
      Pluie tombée et attendue par commune
    </button>
    @if (ouvert) {
      <div class="periodes" role="group" aria-label="Période du tableau">
        @for (p of PERIODES; track p.valeur) {
          <button type="button" [attr.aria-pressed]="duree === p.valeur" (click)="duree = p.valeur">{{ p.libelle }}</button>
        }
      </div>
      <app-episode-pluie [duree]="duree" [departementInitial]="departement" />
    }
  `,
  styles: [`
    :host { display: block; }
    button { font: inherit; min-height: 44px; cursor: pointer; border-radius: 8px; color: var(--ac-text, #111827);
             border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); }
    button:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    .ouvrir { display: flex; align-items: center; gap: 6px; width: 100%; padding: 6px 12px; font-weight: 600; text-align: left; }
    .periodes { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; }
    .periodes button { padding: 6px 12px; font-size: .9rem; }
    .periodes button[aria-pressed=true] { background: var(--ac-primary, #1d4ed8); color: #fff; border-color: transparent; }
  `],
})
export class TableauPluieComponent {
  @Input() departement: string | null = null;
  readonly PERIODES: { valeur: DureeEpisode; libelle: string }[] = [
    { valeur: '24', libelle: 'De −24 h à +24 h' },
    { valeur: '48', libelle: 'De −48 h à +48 h' },
  ];
  ouvert = false;
  duree: DureeEpisode = '24';
}
