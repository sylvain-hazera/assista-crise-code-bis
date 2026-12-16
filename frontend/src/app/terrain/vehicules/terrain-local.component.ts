import { Component, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { DispositifService } from '../../services/dispositif.service';

interface ContenuLocal {
  id: string; nom: string; institution: string;
  articles: { article: string; designation: string; unite: string; quantite: string }[];
  vehicules: { id: string; indicatif: string }[];
}

/** Ce qu'ouvre le QR collé au local (16/12/2026) : son contenu et les véhicules qui y stationnent. */
@Component({
  selector: 'app-terrain-local',
  standalone: true,
  imports: [RouterLink],
  template: `
    <div class="entete">
      <a routerLink="/terrain/vehicules" class="retour" aria-label="Retour"><span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <h1>{{ local()?.nom ?? 'Local' }}</h1>
    </div>
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    @if (local(); as l) {
      <p class="discret">{{ l.institution }}</p>
      @if (l.vehicules.length) {
        <h2>Véhicules basés ici</h2>
        <ul class="cartes">
          @for (v of l.vehicules; track v.id) {
            <li><a class="carte" [routerLink]="['/terrain/vehicule', v.id]"><strong>{{ v.indicatif }}</strong>
              <small class="discret">contrôle, réarmement, désinfection</small></a></li>
          }
        </ul>
      }
      <h2>Ce qu'il y a au local</h2>
      <ul class="cartes">
        @for (a of l.articles; track a.article) {
          <li class="carte"><span>{{ a.designation }}</span><strong>{{ a.quantite }} {{ a.unite }}</strong></li>
        } @empty { <li class="discret">Rien en stock ici.</li> }
      </ul>
    }
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
    .entete { display: flex; align-items: center; gap: 4px; }
    .retour { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 44px; color: inherit; }
    h1 { font-size: 1.2rem; margin: 0; } h2 { font-size: 1rem; margin: 6px 0 0; } p { margin: 0; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .cartes { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
    .carte { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 8px; padding: 12px; border-radius: 12px;
      border: 1px solid var(--ac-border, #e5e7eb); background: var(--ac-surface, #fff); color: inherit; text-decoration: none;
      font-variant-numeric: tabular-nums; small { flex-basis: 100%; } }
    .erreur { color: var(--ac-danger, #b42318); }
  `],
})
export class TerrainLocalComponent implements OnInit {
  private service = inject(DispositifService);
  private route = inject(ActivatedRoute);
  readonly local = signal<ContenuLocal | null>(null);
  readonly erreur = signal('');

  ngOnInit(): void {
    this.route.paramMap.subscribe(p => {
      const id = p.get('id');
      if (!id) { return; }
      this.service.contenuLocal(id).subscribe({
        next: l => this.local.set(l), error: () => this.erreur.set("Ce local n'est pas dans vos associations."),
      });
    });
  }
}
