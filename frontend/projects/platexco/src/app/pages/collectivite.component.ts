import { Component, inject, signal } from '@angular/core';
import { Membre, PlatexcoService, messageErreur } from '../platexco.service';

@Component({
  selector: 'px-collectivite',
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">Notre collectivité</p>
          <h1>{{ platexco.moi()?.collectivite?.nom }}</h1>
          <p>Les référents Platexco valident les échanges au nom de la collectivité. Tout agent rattaché peut publier une annonce
            et déclarer un échange.</p>
        </div>
      </div>
      @if (erreur()) { <p class="message erreur">{{ erreur() }}</p> }
      <section class="carte">
        <h2>Référents</h2>
        @if (parDefaut()) {
          <p class="message">Aucun référent n'est encore désigné : le contact principal de la collectivité valide les échanges.</p>
        }
        @if (!platexco.moi()?.peut_designer) {
          <p class="aide">Seul le contact principal de la collectivité désigne les référents.</p>
        }
        <ul class="membres">
          @for (m of membres(); track m.id) {
            <li>
              <div><b>{{ m.nom }}</b>
                @if (m.contact_principal) { <span class="etiquette"> · contact principal</span> }</div>
              @if (m.referent) { <span class="etat VALIDE">Référent</span> }
              @if (platexco.moi()?.peut_designer) {
                <button type="button" class="btn" (click)="basculer(m)">{{ m.designe ? 'Retirer' : 'Désigner référent' }}</button>
              }
            </li>
          }
        </ul>
      </section>
    </div>
  `,
  styles: [`
    .aide { color: var(--texte-doux); }
    .membres { list-style: none; margin: 12px 0 0; padding: 0; display: grid; }
    .membres li { display: grid; grid-template-columns: 1fr auto auto; gap: 12px; align-items: center; padding: 10px 0;
                  border-top: 1px solid var(--trait); }
  `],
})
export class CollectiviteComponent {
  readonly platexco = inject(PlatexcoService);
  readonly membres = signal<Membre[]>([]);
  readonly parDefaut = signal(true);
  readonly erreur = signal('');

  constructor() {
    this.platexco.referents().subscribe({
      next: r => { this.membres.set(r.membres); this.parDefaut.set(r.par_defaut); },
      error: e => this.erreur.set(messageErreur(e)),
    });
  }

  basculer(m: Membre): void {
    this.platexco.designer(m.id, !m.designe).subscribe({
      next: r => {
        this.membres.set(r.membres);
        this.parDefaut.set(r.par_defaut);
        this.platexco.chargerMoi().subscribe();
      },
      error: e => this.erreur.set(messageErreur(e)),
    });
  }
}
