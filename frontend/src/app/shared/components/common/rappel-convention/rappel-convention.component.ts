import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { NavigationEnd, Router, RouterModule } from '@angular/router';
import { Subscription, filter } from 'rxjs';
import { AuthService } from '../../../../auth/services/auth.service';
import { UserService } from '../../../../services/user.service';

type Convention = { id: string; nom: string; version_acceptee: string | null };

/**
 * Rappel aux collectivités qui ont accepté une version antérieure de la convention
 * (14/12/2026 : article II bis, accès du SDIS et de la préfecture aux données des
 * interventions). Une acceptation ne couvre jamais une révision qu'elle n'a pas vue : la
 * personne qui engage la collectivité l'accepte ici, en un geste, sans quitter sa page.
 */
@Component({
  selector: 'app-rappel-convention',
  standalone: true,
  imports: [CommonModule, RouterModule],
  template: `
    @for (c of conventions; track c.id) {
      <div class="rappel" role="status">
        <span class="material-icons" aria-hidden="true">gavel</span>
        <span class="texte">
          La convention qui encadre les données de <strong>{{ c.nom }}</strong> a été mise à jour :
          le SDIS et la préfecture ont désormais accès aux données des interventions.
          <a routerLink="/convention-sous-traitance" target="_blank">Lire la convention</a>
          @if (erreur) { <span class="erreur">{{ erreur }}</span> }
        </span>
        <button type="button" class="action" [disabled]="enCours" (click)="accepter(c)">
          J'accepte au nom de {{ c.nom }}
        </button>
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
    .texte a { color: inherit; font-weight: 600; }
    .erreur { display: block; color: var(--ac-red-text, #991b1b); }
    .action {
      padding: .3rem .8rem; border-radius: 6px; border: 1px solid currentColor;
      background: transparent; color: inherit; font-weight: 600; cursor: pointer;
    }
    .action:disabled { opacity: .6; cursor: wait; }
    .action:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
  `],
})
export class RappelConventionComponent implements OnInit, OnDestroy {
  conventions: Convention[] = [];
  enCours = false;
  erreur = '';
  private navigation?: Subscription;

  constructor(private authService: AuthService, private userService: UserService, private router: Router) {}

  ngOnInit(): void {
    this.lire();
    this.navigation = this.router.events
      .pipe(filter(evenement => evenement instanceof NavigationEnd))
      .subscribe(() => this.lire());
  }

  ngOnDestroy(): void {
    this.navigation?.unsubscribe();
  }

  accepter(c: Convention): void {
    this.enCours = true;
    this.erreur = '';
    this.userService.accepterConvention(c.id).subscribe({
      next: user => {
        localStorage.setItem('current_user', JSON.stringify(user));
        this.conventions = user.conventions_a_renouveler ?? [];
        this.enCours = false;
      },
      error: err => {
        this.erreur = err?.error?.error || "L'acceptation n'a pas abouti. Réessayez.";
        this.enCours = false;
      },
    });
  }

  private lire(): void {
    this.conventions = this.authService.isLoggedIn()
      ? (this.authService.getCurrentUser()?.conventions_a_renouveler ?? [])
      : [];
  }
}
