import { DatePipe } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { DispositifService, Dotation } from '../../services/dispositif.service';

/** Ce que j'ai reçu de mon association (16/12/2026) : EPI, tenue, bip, badge, clés. */
@Component({
  selector: 'app-terrain-dotation',
  standalone: true,
  imports: [RouterLink, DatePipe],
  template: `
    <div class="entete">
      <a routerLink="/terrain/moi" class="retour" aria-label="Retour"><span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <h1>Ma dotation</h1>
    </div>
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    <ul class="cartes">
      @for (d of dotations(); track d.id) {
        <li class="carte"><strong>{{ d.designation }}</strong> <span class="discret">{{ d.type_libelle }}@if (d.taille) { · taille {{ d.taille }} }@if (d.numero) { · n° {{ d.numero }} }</span>
          <small class="discret">remis le {{ d.remis_le | date:'dd/MM/yyyy' }}@if (d.controle_prochain_le) { · à faire contrôler avant le {{ d.controle_prochain_le | date:'dd/MM/yyyy' }} }</small></li>
      } @empty { <li class="discret">Rien d'enregistré à votre nom. Le bureau note ce qu'il vous remet.</li> }
    </ul>
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
    .entete { display: flex; align-items: center; gap: 4px; }
    .retour { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 44px; color: inherit; }
    h1 { font-size: 1.2rem; margin: 0; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .cartes { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
    .carte { display: flex; flex-wrap: wrap; gap: 4px 8px; padding: 12px; border-radius: 12px;
      border: 1px solid var(--ac-border, #e5e7eb); background: var(--ac-surface, #fff); small { flex-basis: 100%; } }
    .erreur { color: var(--ac-danger, #b42318); }
  `],
})
export class TerrainDotationComponent implements OnInit {
  private service = inject(DispositifService);
  readonly dotations = signal<Dotation[]>([]);
  readonly erreur = signal('');

  ngOnInit(): void {
    this.service.dotations({ moi: '1', en_cours: '1' }).subscribe({
      next: l => this.dotations.set(l), error: () => this.erreur.set('Dotation indisponible.'),
    });
  }
}
