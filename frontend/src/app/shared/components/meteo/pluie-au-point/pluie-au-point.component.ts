import { Component, Input } from '@angular/core';
import { DatePipe } from '@angular/common';

import { PluieAuPoint } from '../../../models/veille.model';

/** La pluie en un point pour l'heure qui vient : le radar et nos estimations, puis la prévision de
 * Météo-France, sur deux lignes séparées. Sert à la carte météo et à la veille de l'intervenant. */
@Component({
  selector: 'app-pluie-au-point',
  standalone: true,
  imports: [DatePipe],
  template: `
    @if (pluie; as p) {
      <p class="estimation">
        @if (p.radar; as r) {
          <strong>Radar (nos estimations)</strong> :
          @if (r.en_cours) { {{ nature(r.intensite_mmh) }} en cours@if (r.estimation; as e) {, {{ quantite(e.cumul_mm) }} d'ici {{ e.jusqua | date:'HH:mm' }}} }
          @else if (!r.estimation) { pas de pluie sur la dernière image, estimation indisponible }
          @else if (r.estimation.premiere_pluie) {
            {{ nature(r.estimation.max_mmh) }} à partir de {{ r.estimation.premiere_pluie | date:'HH:mm' }},
            {{ quantite(r.estimation.cumul_mm) }} d'ici {{ r.estimation.jusqua | date:'HH:mm' }}
          } @else { pas de pluie d'ici {{ r.estimation.jusqua | date:'HH:mm' }} }
        } @else { <strong>Radar</strong> : indisponible à cet endroit }
      </p>
      <p class="prevision">
        <strong>Prévision Météo-France</strong> :
        @if (p.meteo_france; as m) {
          @if (m.premiere_pluie) { pluie prévue vers {{ m.premiere_pluie | date:'HH:mm' }} }
          @else { pas de pluie prévue d'ici {{ m.jusqua | date:'HH:mm' }} }
        } @else { indisponible à cet endroit }
      </p>
      @if (p.radar || p.meteo_france) {
        <p class="heures">
          @if (p.radar) { Image de {{ p.radar.heure | date:'HH:mm' }} }
          @if (p.radar && p.meteo_france) { · }
          @if (p.meteo_france) { calcul de {{ p.meteo_france.calcul | date:'HH:mm' }} }
        </p>
      }
    }
  `,
  styles: [`
    p { margin: 0 0 3px; font-size: .85rem; line-height: 1.4; font-variant-numeric: tabular-nums; }
    .estimation { color: var(--ac-blue-text, #1e40af); }
    .prevision { color: var(--ac-amber-text, #92400e); }
    .heures { font-size: .75rem; color: var(--ac-text-muted, #6b7280); }
  `],
})
export class PluieAuPointComponent {
  @Input() pluie: PluieAuPoint | null = null;

  /** Mêmes mots que les paliers de la carte : « faible » sous 2 mm/h, « intense » dès 30. */
  nature(mmh: number): string {
    return mmh >= 30 ? 'pluie intense' : mmh < 2 ? 'pluie faible' : 'pluie';
  }

  quantite(mm: number): string {
    return mm < 0.1 ? 'moins de 0,1 mm' : `${(Math.round(mm * 10) / 10).toString().replace('.', ',')} mm`;
  }
}
