import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

import { EstimationPluie } from '../../../models/veille.model';

/** La case « heure qui vient » des cumuls de pluie : combien, et à partir de quand, bruine comprise.
 * Un tiret veut dire « pas d'estimation », jamais « pas de pluie ». */
@Component({
  selector: 'app-pluie-qui-vient',
  standalone: true,
  imports: [CommonModule],
  template: `
    @if (estimation; as e) {
      @if (e.jusqua && !e.premiere_pluie) {
        pas de pluie d'ici {{ e.jusqua | date:'HH:mm' }}
      } @else {
        @if (e.cumul_mm < 0.1) { moins de 0,1 mm } @else { {{ e.cumul_mm | number:'1.0-1' }} mm }
        @if (e.premiere_pluie) { <small>dès {{ e.premiere_pluie | date:'HH:mm' }}</small> }
      }
    } @else { — }
  `,
})
export class PluieQuiVientComponent {
  @Input() estimation: EstimationPluie | null = null;
}
