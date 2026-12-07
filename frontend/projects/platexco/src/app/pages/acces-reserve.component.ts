import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { AuthService } from '../../../../../src/app/auth/services/auth.service';
import { PlatexcoService } from '../platexco.service';

@Component({
  selector: 'px-acces-reserve',
  template: `
    <div class="page etroite">
      <div class="carte">
        <p class="etiquette">Accès réservé</p>
        <h1>Platexco est réservé aux collectivités</h1>
        <p>Votre compte n'est rattaché à aucune mairie, intercommunalité, syndicat, département, région ou SDIS.
          Demandez à votre collectivité de vous rattacher depuis Assista-Crise, puis reconnectez-vous.</p>
        <div class="actions">
          <a class="btn btn-primaire" href="https://www.assista-crise.fr">Aller sur Assista-Crise</a>
          <button class="btn" type="button" (click)="deconnecter()">Se déconnecter</button>
        </div>
      </div>
    </div>`,
  styles: [`
    .etroite { max-width: 640px; padding-top: 80px; }
    .carte { display: grid; gap: 14px; border-top: 6px solid var(--orange); }
    p { margin: 0; color: var(--texte-doux); }
    .actions { display: flex; gap: 12px; flex-wrap: wrap; }
  `],
})
export class AccesReserveComponent {
  private auth = inject(AuthService);
  private router = inject(Router);
  private platexco = inject(PlatexcoService);

  deconnecter(): void {
    this.auth.logout();
    this.platexco.moi.set(null);
    this.router.navigate(['/connexion']);
  }
}
