import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { BandeauOuvertComponent } from '../bandeau-ouvert.component';
import { estMetropole, territoireActif } from '../../shared/utils/territoire';

/**
 * `/ouvert/rejoindre` (28/11/2026) : de quoi rejoindre le réseau radio du territoire. Rien que
 * des faits déjà établis dans le projet (bande et plafonds lus dans le firmware, fréquence du
 * réseau français, avertissement de l'ANFR) — et aucune clé de canal de crise ou d'équipe.
 */
@Component({
  selector: 'app-ouvert-rejoindre',
  standalone: true,
  imports: [RouterLink, BandeauOuvertComponent],
  templateUrl: './ouvert-rejoindre.component.html',
  styleUrl: './ouvert-rejoindre.component.scss',
})
export class OuvertRejoindreComponent {
  /** Hors métropole (19/12/2026), les réglages du territoire, donnés « à confirmer » tant que
   * la bande n'est pas validée sur place. */
  readonly metropole = estMetropole();
  readonly territoire = territoireActif();
}
