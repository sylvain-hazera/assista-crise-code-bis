import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { CriseSitac, SitacService } from '../../services/sitac.service';
import { SitacComponent } from '../../shared/components/common/sitac/sitac.component';

/** SITAC, avec le choix de la crise : administration et terrain (31/12/2026). Le serveur ne rend
 * que les crises suivies, et dit pour chacune si l'on peut dessiner. */
@Component({
  selector: 'app-sitac-page',
  imports: [FormsModule, SitacComponent],
  template: `
    <header class="tete">
      <h1>SITAC</h1>
      @if (crises().length) {
        <label>Crise
          <select [ngModel]="crise()" (ngModelChange)="crise.set($event)">
            @for (c of crises(); track c.id) { <option [ngValue]="c.id">{{ c.nom }}{{ c.essai ? ' (essai)' : '' }}</option> }
          </select>
        </label>
      }
    </header>
    @if (etat() === 'pret') { <app-sitac [crise]="crise()" /> }
    @else { <p role="status">{{ etat() === 'erreur' ? 'Les crises n’ont pas pu être lues. Rechargez la page.' : 'Chargement…' }}</p> }
  `,
  styles: `
    :host { display: block; padding: 1rem; }
    .tete { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1.2rem; margin-bottom: .8rem; }
    h1 { margin: 0; font-size: 1.4rem; }
    label { display: flex; align-items: center; gap: .4rem; min-width: 0; }
    select { max-width: min(26rem, 70vw); min-height: 40px; }
    @media print { :host { padding: 0; } .tete { display: none; } }
  `,
})
export class SitacPageComponent implements OnInit {
  private service = inject(SitacService);
  readonly crises = signal<CriseSitac[]>([]);
  readonly crise = signal<string | null>(null);
  readonly etat = signal<'charge' | 'pret' | 'erreur'>('charge');

  ngOnInit(): void {
    this.service.crises().subscribe({
      next: liste => {
        this.crises.set(liste);
        this.crise.set((liste.find(c => !c.essai) ?? liste[0])?.id ?? null);
        this.etat.set('pret');
      },
      error: () => this.etat.set('erreur'),
    });
  }
}
