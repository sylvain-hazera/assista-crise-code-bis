import { Component, EventEmitter, Input, Output } from '@angular/core';

export const ZONES_VEHICULE: { code: string; libelle: string }[] = [
  { code: 'AVANT', libelle: 'Avant' }, { code: 'ARRIERE', libelle: 'Arrière' },
  { code: 'GAUCHE', libelle: 'Côté gauche' }, { code: 'DROITE', libelle: 'Côté droit' },
  { code: 'TOIT', libelle: 'Toit' }, { code: 'CABINE', libelle: 'Cabine' },
  { code: 'CELLULE', libelle: 'Cellule, coffres' }, { code: 'MECANIQUE', libelle: 'Mécanique' },
];

/**
 * Le véhicule vu de dessus (16/12/2026) : on touche l'endroit du dégât (carrosserie, cabine,
 * cellule) ; « Mécanique » est à part, sous le schéma. L'avant est en haut.
 */
@Component({
  selector: 'app-schema-vehicule',
  standalone: true,
  template: `
    <div class="schema" role="group" aria-label="Où est le défaut ?">
      <svg viewBox="0 0 200 300" width="150" height="225" aria-hidden="true">
        <rect x="40" y="10" width="120" height="280" rx="26" class="caisse" />
        <rect x="40" y="10" width="120" height="42" rx="20" class="zone" [class.choisie]="zone === 'AVANT'" (click)="choisir('AVANT')" />
        <rect x="52" y="56" width="96" height="58" rx="8" class="zone" [class.choisie]="zone === 'CABINE'" (click)="choisir('CABINE')" />
        <rect x="58" y="120" width="84" height="124" rx="4" class="zone" [class.choisie]="zone === 'TOIT' || zone === 'CELLULE'" (click)="choisir('CELLULE')" />
        <rect x="28" y="56" width="22" height="188" rx="6" class="zone" [class.choisie]="zone === 'GAUCHE'" (click)="choisir('GAUCHE')" />
        <rect x="150" y="56" width="22" height="188" rx="6" class="zone" [class.choisie]="zone === 'DROITE'" (click)="choisir('DROITE')" />
        <rect x="40" y="248" width="120" height="42" rx="20" class="zone" [class.choisie]="zone === 'ARRIERE'" (click)="choisir('ARRIERE')" />
        <text x="100" y="36" text-anchor="middle">Avant</text>
        <text x="100" y="274" text-anchor="middle">Arrière</text>
      </svg>
      <div class="boutons">
        @for (z of zones; track z.code) {
          <button type="button" [class.actif]="zone === z.code" [attr.aria-pressed]="zone === z.code" (click)="choisir(z.code)">{{ z.libelle }}</button>
        }
      </div>
    </div>
  `,
  styles: [`
    .schema { display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; }
    .caisse { fill: var(--ac-surface-2, #eef1f6); stroke: var(--ac-border, #9aa3b5); stroke-width: 2; }
    .zone { fill: transparent; stroke: var(--ac-border, #9aa3b5); stroke-dasharray: 4 3; cursor: pointer; }
    .zone:hover { fill: rgba(37, 99, 235, .12); }
    .zone.choisie { fill: rgba(180, 35, 24, .25); stroke: var(--ac-danger, #b42318); stroke-dasharray: none; }
    text { font: 600 13px sans-serif; fill: var(--ac-text-muted, #5b6275); pointer-events: none; }
    .boutons { display: flex; flex-wrap: wrap; gap: .3rem; flex: 1 1 10rem;
      button { border: 1px solid var(--ac-border, #d6dae3); background: var(--ac-surface, #fff); color: inherit; border-radius: 999px;
        padding: .3rem .65rem; font: inherit; font-size: .85rem; cursor: pointer; min-height: 36px; }
      button.actif { border-color: var(--ac-danger, #b42318); color: var(--ac-danger, #b42318); font-weight: 700; } }
  `],
})
export class SchemaVehiculeComponent {
  @Input() zone = '';
  @Output() zoneChange = new EventEmitter<string>();
  readonly zones = ZONES_VEHICULE;

  choisir(code: string): void {
    this.zone = this.zone === code ? '' : code;
    this.zoneChange.emit(this.zone);
  }
}
