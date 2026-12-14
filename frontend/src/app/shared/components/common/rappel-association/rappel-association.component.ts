import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { NavigationEnd, Router, RouterModule } from '@angular/router';
import { Subscription, filter } from 'rxjs';
import { AuthService } from '../../../../auth/services/auth.service';

type AssociationADeclarer = { nom: string; statut: 'A_DECLARER' | 'EN_ATTENTE' | 'REFUSEE'; motif?: string };

/**
 * Compte inscrit pour une association agréée qui n'est pas encore sur Assista-Crise (14/12/2026,
 * Ordre de Malte 42) : sans ce rappel, la personne a un compte actif rattaché à rien et ne
 * comprend pas pourquoi « Mon association » reste fermée.
 */
@Component({
  selector: 'app-rappel-association',
  standalone: true,
  imports: [CommonModule, RouterModule],
  template: `
    @if (association; as a) {
      <div class="rappel" role="status">
        <span class="material-icons" aria-hidden="true">diversity_3</span>
        <span class="texte">
          @switch (a.statut) {
            @case ('A_DECLARER') {
              <strong>{{ a.nom || 'Votre association' }}</strong> n'est pas encore sur Assista-Crise.
              Remplissez sa fiche : après contrôle de l'agrément, vous en devenez membre du bureau.
            }
            @case ('EN_ATTENTE') {
              La fiche de <strong>{{ a.nom }}</strong> attend la validation de l'équipe Assista-Crise.
              Vous pouvez encore la compléter.
            }
            @case ('REFUSEE') {
              La fiche de <strong>{{ a.nom }}</strong> n'a pas été acceptée : {{ a.motif }}
            }
          }
        </span>
        <a class="action" routerLink="/rejoindre-association">
          {{ a.statut === 'EN_ATTENTE' ? 'Compléter la fiche' : 'Remplir la fiche' }}
        </a>
      </div>
    }
  `,
  styles: [`
    .rappel {
      display: flex; align-items: center; flex-wrap: wrap; gap: .5rem .75rem;
      padding: .55rem 1rem; font-size: .9rem; line-height: 1.4;
      background: var(--ac-blue-bg, #e0f2fe); color: var(--ac-blue-text, #075985);
    }
    .texte { flex: 1 1 16rem; }
    .action {
      padding: .3rem .8rem; border-radius: 6px; border: 1px solid currentColor;
      color: inherit; font-weight: 600; text-decoration: none;
    }
    .action:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
  `],
})
export class RappelAssociationComponent implements OnInit, OnDestroy {
  association: AssociationADeclarer | null = null;
  private navigation?: Subscription;

  constructor(private authService: AuthService, private router: Router) {}

  /** Relu une fois par ouverture du site : le profil gardé dans le navigateur peut dater d'avant
   * le dépôt ou la validation de la fiche. */
  private static profilRelu = false;

  ngOnInit(): void {
    this.lire();
    if (!RappelAssociationComponent.profilRelu && this.authService.isLoggedIn()) {
      RappelAssociationComponent.profilRelu = true;
      this.authService.fetchMe?.()?.subscribe({ next: () => this.lire(), error: () => {} });
    }
    this.navigation = this.router.events
      .pipe(filter(evenement => evenement instanceof NavigationEnd))
      .subscribe(() => this.lire());
  }

  ngOnDestroy(): void {
    this.navigation?.unsubscribe();
  }

  private lire(): void {
    const surLaFiche = this.router.url.startsWith('/rejoindre-association');
    this.association = this.authService.isLoggedIn() && !surLaFiche
      ? (this.authService.getCurrentUser()?.association_a_declarer ?? null)
      : null;
  }
}
