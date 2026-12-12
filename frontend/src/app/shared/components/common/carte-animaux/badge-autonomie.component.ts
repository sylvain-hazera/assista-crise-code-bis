import { Component, Input } from '@angular/core';
import { DatePipe } from '@angular/common';

import { NiveauAutonomie, StockMaintien, dureeLisible } from '../../../../services/elevage.service';

/** Le libellé d'un niveau d'autonomie, tel que l'écran l'affiche. */
export const LIBELLES_NIVEAU_AUTONOMIE: Record<NiveauAutonomie, string> = {
  CRITIQUE: 'Critique', BAS: 'Bas', OK: 'Correct', INCONNU: 'Inconnu',
};

/**
 * L'autonomie d'un élevage maintenu sur place (12/12/2026), d'un coup d'œil : un badge
 * CRITIQUE (rouge) ou BAS (orange), puis les heures de gazole et d'eau restantes et l'heure où
 * la cuve sera vide. Partagé par l'administration, le pilotage et le compte de l'éleveur.
 */
@Component({
  selector: 'app-badge-autonomie',
  standalone: true,
  imports: [DatePipe],
  template: `
    <span class="badge" [attr.data-niveau]="niveau">{{ libelles[niveau] }}</span>
    @if (detail) {
      @if (carburant) {
        <span class="stock" [attr.data-niveau]="carburant.niveau">
          <span class="material-icons" aria-hidden="true">local_gas_station</span>
          Gazole {{ duree(carburant.heures) }}@if (carburant.epuise_vers) { · épuisé vers {{ carburant.epuise_vers | date:'HH:mm' }} }
        </span>
      }
      @if (eau) {
        <span class="stock" [attr.data-niveau]="eau.niveau">
          <span class="material-icons" aria-hidden="true">water_drop</span>
          Eau {{ duree(eau.heures) }}@if (eau.epuise_vers) { · épuisée vers {{ eau.epuise_vers | date:'HH:mm' }} }
        </span>
      }
      @if (!carburant && !eau) { <span class="stock">Cuves non relevées</span> }
    }
  `,
  styles: [`
    :host { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
    .badge { padding: 1px 8px; border-radius: 999px; font-size: .75rem; font-weight: 700; background: #e5e7eb; color: #374151; }
    .badge[data-niveau='CRITIQUE'] { background: #dc2626; color: #fff; }
    .badge[data-niveau='BAS'] { background: #f59e0b; color: #111827; }
    .badge[data-niveau='OK'] { background: #dcfce7; color: #166534; }
    .stock { display: inline-flex; align-items: center; gap: 2px; font-size: .82rem; font-variant-numeric: tabular-nums; }
    .stock .material-icons { font-size: 16px; }
    .stock[data-niveau='CRITIQUE'] { color: #b91c1c; font-weight: 700; }
    .stock[data-niveau='BAS'] { color: #b45309; font-weight: 600; }
  `],
})
export class BadgeAutonomieComponent {
  @Input() niveau: NiveauAutonomie = 'INCONNU';
  @Input() carburant: StockMaintien | null = null;
  @Input() eau: StockMaintien | null = null;
  /** Faux : le badge seul. */
  @Input() detail = true;

  readonly libelles = LIBELLES_NIVEAU_AUTONOMIE;
  readonly duree = dureeLisible;
}
