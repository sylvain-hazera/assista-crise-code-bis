import { Component, OnInit } from '@angular/core';
import { Territoire, choisirTerritoire, territoireActif, territoireSuggere } from '../../../utils/territoire';

/**
 * Proposition de territoire (19/12/2026) : une personne qui ouvre le site depuis la
 * Nouvelle-Calédonie ou La Réunion (fuseau horaire de l'appareil, ou position déjà accordée
 * au site) se voit proposer ce territoire : cartes centrées chez elle, numéros locaux, sources
 * de veille de son territoire. Rien n'est envoyé au serveur : le choix reste sur l'appareil.
 * Une fois connecté, la structure de l'utilisateur décide et la question n'est plus posée.
 */
@Component({
  selector: 'app-proposition-territoire',
  standalone: true,
  template: `
    @if (propose; as p) {
      <div class="proposition" role="status">
        <span class="material-icons" aria-hidden="true">public</span>
        <span class="texte">
          Vous semblez être {{ prepositionDe(p) }} <strong>{{ p.nom }}</strong>.
          Afficher Assista-Crise pour ce territoire ?
        </span>
        <button type="button" class="action principale" (click)="choisir(p.code)">
          Oui, {{ p.nom }}
        </button>
        <button type="button" class="action" (click)="choisir(actuel.code)">
          Rester sur {{ actuel.code === 'FR' ? 'la France métropolitaine' : actuel.nom }}
        </button>
      </div>
    }
  `,
  styles: [`
    .proposition {
      display: flex; align-items: center; flex-wrap: wrap; gap: .5rem .75rem;
      padding: .55rem 1rem; font-size: .9rem; line-height: 1.4;
      background: var(--ac-blue-bg, #e0f2fe); color: var(--ac-blue-text, #075985);
    }
    .texte { flex: 1 1 16rem; }
    .action {
      padding: .3rem .8rem; border-radius: 6px; border: 1px solid currentColor;
      background: transparent; color: inherit; font: inherit; font-weight: 600; cursor: pointer;
    }
    .action.principale { background: var(--ac-blue-text, #075985); color: var(--ac-blue-bg, #e0f2fe); }
    .action:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
  `],
})
export class PropositionTerritoireComponent implements OnInit {
  propose: Territoire | null = null;
  actuel: Territoire = territoireActif();

  ngOnInit(): void {
    this.actuel = territoireActif();
    this.propose = territoireSuggere();
  }

  prepositionDe(t: Territoire): string {
    return t.code === '974' ? 'à' : 'en';
  }

  /** Le choix est mémorisé, puis la page rechargée : cartes, numéros et liens se recalculent. */
  choisir(code: string): void {
    const change = code !== this.actuel.code;
    choisirTerritoire(code);
    this.propose = null;
    if (change) { this.recharger(); }
  }

  recharger(): void {
    window.location.reload();
  }
}
