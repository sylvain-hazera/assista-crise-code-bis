import { Component, inject } from '@angular/core';

import { SitacComponent } from '../../shared/components/common/sitac/sitac.component';
import { PilotageService } from '../pilotage.service';

/** La SITAC de la crise suivie, choisie dans l'en-tête du poste de pilotage. */
@Component({
  selector: 'app-pilotage-sitac',
  imports: [SitacComponent],
  template: `<h1>SITAC</h1><app-sitac [crise]="pilotage.criseId()" />`,
  styles: `h1 { margin: 0 0 .6rem; font-size: 1.3rem; } @media print { h1 { display: none; } }`,
})
export class PilotageSitacComponent { readonly pilotage = inject(PilotageService); }
