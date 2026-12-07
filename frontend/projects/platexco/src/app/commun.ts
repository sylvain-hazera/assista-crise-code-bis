import { Component, Directive, ElementRef, OnDestroy, effect, inject, input, model } from '@angular/core';
import { PlatexcoService } from './platexco.service';

/** Repère de la grille des étoiles, montré à la publication : pour que les valeurs restent
 * comparables d'une collectivité à l'autre. */
export const GRILLE_ETOILES: { n: number; exemple: string }[] = [
  { n: 1, exemple: 'Un panneau, quelques barrières, un reste de matériaux' },
  { n: 2, exemple: 'Un lot de tables et de chaises, une sono, un petit outillage' },
  { n: 3, exemple: 'Un podium, une remorque, une journée de matériel' },
  { n: 4, exemple: 'Un véhicule ou un engin sur une journée, un chapiteau' },
  { n: 5, exemple: 'Le tracteur et son chauffeur sur deux jours, un service sur plusieurs jours' },
];

@Component({
  selector: 'px-etoiles',
  template: `
    <span class="etoiles" role="img" [attr.aria-label]="valeur() + ' étoile' + (valeur() > 1 ? 's' : '') + ' sur 5'">
      @for (i of [1, 2, 3, 4, 5]; track i) {
        <svg viewBox="0 0 24 24" [class.pleine]="i <= valeur()" aria-hidden="true">
          <path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z" />
        </svg>
      }
    </span>`,
  styles: [`
    .etoiles { display: inline-flex; gap: 1px; vertical-align: middle; }
    svg { width: var(--taille, 18px); height: var(--taille, 18px); }
    path { fill: transparent; stroke: var(--texte-doux); stroke-width: 1.6; stroke-linejoin: round; }
    .pleine path { fill: var(--orange); stroke: var(--orange); }
  `],
})
export class EtoilesComponent {
  readonly valeur = input.required<number>();
}

@Component({
  selector: 'px-choix-etoiles',
  template: `
    <div class="choix" role="radiogroup" aria-label="Valeur en étoiles">
      @for (g of grille; track g.n) {
        <button type="button" role="radio" [attr.aria-checked]="valeur() === g.n"
                [class.actif]="valeur() === g.n" (click)="valeur.set(g.n)">
          <span class="n chiffres">{{ g.n }}</span>
          <px-etoiles [valeur]="g.n" />
          <span class="ex">{{ g.exemple }}</span>
        </button>
      }
    </div>`,
  imports: [EtoilesComponent],
  styles: [`
    .choix { display: grid; gap: 6px; }
    button { display: grid; grid-template-columns: 24px auto 1fr; align-items: center; gap: 12px;
             text-align: left; padding: 8px 12px; border: 1px solid var(--trait); border-radius: var(--rayon);
             background: var(--surface); color: var(--texte); font: inherit; cursor: pointer; }
    button:hover { border-color: var(--texte-doux); }
    button.actif { border-color: var(--orange); background: var(--orange-pale); box-shadow: inset 4px 0 0 var(--orange); }
    .n { font: 700 1.2rem/1 var(--affichage); }
    .ex { color: var(--texte-doux); font-size: .9rem; }
    px-etoiles { --taille: 16px; }
  `],
})
export class ChoixEtoilesComponent {
  readonly valeur = model<number>(1);
  readonly grille = GRILLE_ETOILES;
}

/** <img [pxPhoto]="url"> : la photo est lue par l'API avec la session, puis montrée. */
@Directive({ selector: 'img[pxPhoto]' })
export class PhotoDirective implements OnDestroy {
  readonly pxPhoto = input<string | null | undefined>();
  private el = inject<ElementRef<HTMLImageElement>>(ElementRef);
  private platexco = inject(PlatexcoService);
  private objet: string | null = null;

  constructor() {
    effect(() => {
      const url = this.pxPhoto();
      if (!url) return;
      this.platexco.photo(url).subscribe({
        next: blob => {
          this.liberer();
          this.objet = URL.createObjectURL(blob);
          this.el.nativeElement.src = this.objet;
        },
        error: () => this.el.nativeElement.classList.add('introuvable'),
      });
    });
  }

  private liberer(): void {
    if (this.objet) URL.revokeObjectURL(this.objet);
    this.objet = null;
  }

  ngOnDestroy(): void { this.liberer(); }
}

/** Pictogramme simple par catégorie, pour une annonce sans photo. */
export const PICTOS: Record<string, string> = {
  SIGNALISATION: 'M12 3 2 21h20zM12 9v5M12 17v.5',
  VOIRIE: 'M4 21 9 3M20 21 15 3M12 6v2M12 11v2M12 16v2',
  ESPACES_VERTS: 'M12 21v-6M12 15c-4 0-6-3-6-6 3 0 6 2 6 6zM12 13c0-5 3-8 7-8 0 4-3 8-7 8z',
  ENGINS: 'M3 17h2M9 17h6M3 13V8h7l2 5h6l2 4h-1M6 17a2 2 0 1 0 0 .1M17 17a2.5 2.5 0 1 0 0 .1',
  VEHICULES: 'M3 16V9l3-4h9l4 4h2v7M3 16h18M7 16a2 2 0 1 0 0 .1M17 16a2 2 0 1 0 0 .1',
  EVENEMENTIEL: 'M3 20h18M5 20V9l7-5 7 5v11M9 20v-6h6v6',
  MOBILIER: 'M5 10h14v4H5zM7 14v6M17 14v6M7 10V5h10v5',
  OUTILLAGE: 'M14 6a4 4 0 0 0-5 5l-6 6 3 3 6-6a4 4 0 0 0 5-5l-3 3-3-3z',
  INFORMATIQUE: 'M4 5h16v10H4zM2 19h20M10 15v4M14 15v4',
  BATIMENT: 'M3 21h18M5 21V8l7-4 7 4v13M9 12h2M13 12h2M9 16h2M13 16h2',
  SERVICE_TECHNIQUE: 'M12 3a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM4 21c0-4 4-7 8-7s8 3 8 7',
  AUTRE: 'M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10',
};

@Component({
  selector: 'px-picto',
  template: `<svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="chemin()" /></svg>`,
  styles: [`
    :host { display: grid; place-items: center; width: 100%; height: 100%;
            background: repeating-linear-gradient(-45deg, var(--surface-2) 0 14px, var(--fond) 14px 28px); }
    svg { width: 44px; height: 44px; }
    path { fill: none; stroke: var(--texte-doux); stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
  `],
})
export class PictoComponent {
  readonly categorie = input<string>('AUTRE');
  chemin(): string { return PICTOS[this.categorie()] ?? PICTOS['AUTRE']; }
}
