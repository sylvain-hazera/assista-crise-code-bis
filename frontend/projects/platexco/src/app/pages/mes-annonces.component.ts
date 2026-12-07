import { Component, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { EtoilesComponent, PhotoDirective, PictoComponent } from '../commun';
import { Annonce, PlatexcoService, messageErreur } from '../platexco.service';

@Component({
  selector: 'px-mes-annonces',
  imports: [RouterLink, DatePipe, EtoilesComponent, PhotoDirective, PictoComponent],
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">{{ platexco.moi()?.collectivite?.nom }}</p>
          <h1>Nos annonces</h1>
          <p>Ce que votre collectivité propose, brouillons et annonces retirées compris.</p>
        </div>
        <a class="btn btn-primaire" routerLink="/publier">Publier une annonce</a>
      </div>
      @if (erreur()) { <p class="message erreur">{{ erreur() }}</p> }
      @if (!annonces().length && !chargement()) {
        <div class="vide">Votre collectivité n'a encore rien publié. Un panneau en trop, une remorque peu utilisée :
          <a routerLink="/publier">publiez une première annonce</a>.</div>
      } @else {
        <ul class="liste">
          @for (a of annonces(); track a.id) {
            <li class="carte ligne">
              <div class="vignette">
                @if (a.photos.length) { <img [pxPhoto]="a.photos[0].url" alt=""> } @else { <px-picto [categorie]="a.categorie" /> }
              </div>
              <div class="texte">
                <div class="haut"><span class="type" [class]="a.type">{{ a.type_libelle }}</span>
                  <span class="etat" [class]="a.etat">{{ libelle(a.etat) }}</span></div>
                <a [routerLink]="['/annonces', a.id]"><h3>{{ a.titre }}</h3></a>
                <p class="chiffres">{{ a.categorie_libelle }} ·
                  {{ a.publiee_le ? 'publiée le ' + (a.publiee_le | date: 'd MMM y') : 'créée le ' + (a.cree_le | date: 'd MMM y') }}</p>
              </div>
              <px-etoiles [valeur]="a.etoiles" />
              <div class="actions">
                <a class="btn" [routerLink]="['/publier', a.id]">Modifier</a>
                @if (a.etat === 'PUBLIEE') { <button class="btn" type="button" (click)="retirer(a)">Retirer</button> }
                @else { <button class="btn btn-primaire" type="button" (click)="publier(a)">Publier</button> }
              </div>
            </li>
          }
        </ul>
      }
    </div>
  `,
  styles: [`
    .liste { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
    .ligne { display: grid; grid-template-columns: 96px 1fr auto auto; gap: 16px; align-items: center; padding: 12px; }
    .vignette { width: 96px; height: 72px; border-radius: 4px; overflow: hidden; }
    .vignette img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .texte { display: grid; gap: 4px; min-width: 0; }
    .texte a { color: inherit; text-decoration: none; }
    .texte a:hover h3 { color: var(--orange-texte); }
    .texte p { margin: 0; color: var(--texte-doux); font-size: .9rem; }
    .haut { display: flex; gap: 8px; align-items: center; }
    .actions { display: flex; gap: 8px; }
    @media (max-width: 760px) {
      .ligne { grid-template-columns: 72px 1fr; }
      .vignette { width: 72px; height: 54px; }
      .actions, px-etoiles { grid-column: 2; }
    }
  `],
})
export class MesAnnoncesComponent {
  readonly platexco = inject(PlatexcoService);
  readonly annonces = signal<Annonce[]>([]);
  readonly chargement = signal(true);
  readonly erreur = signal('');

  constructor() { this.charger(); }

  charger(): void {
    this.platexco.annonces({ mes: '1' }).subscribe({
      next: a => { this.annonces.set(a); this.chargement.set(false); },
      error: e => { this.chargement.set(false); this.erreur.set(messageErreur(e)); },
    });
  }

  libelle(etat: string): string {
    return { BROUILLON: 'Brouillon', PUBLIEE: 'Publiée', RETIREE: 'Retirée' }[etat] ?? etat;
  }

  publier(a: Annonce): void {
    this.platexco.publier(a.id).subscribe({ next: () => this.charger(), error: e => this.erreur.set(messageErreur(e)) });
  }

  retirer(a: Annonce): void {
    this.platexco.retirer(a.id).subscribe({ next: () => this.charger(), error: e => this.erreur.set(messageErreur(e)) });
  }
}
