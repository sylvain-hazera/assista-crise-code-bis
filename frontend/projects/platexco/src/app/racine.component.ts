import { Component, computed, inject, signal } from '@angular/core';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';
import { AuthService } from '../../../../src/app/auth/services/auth.service';
import { PlatexcoService } from './platexco.service';

@Component({
  selector: 'px-racine',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    @if (avecEntete()) {
      <header class="entete">
        <div class="barre">
          <a routerLink="/annonces" class="marque" aria-label="Platexco, accueil">
            <span class="logo" aria-hidden="true"><i></i><i></i></span>
            <span class="nom">Platexco</span>
          </a>
          <button class="menu-mobile" type="button" (click)="ouvert.set(!ouvert())"
                  [attr.aria-expanded]="ouvert()" aria-controls="navigation">Menu</button>
          <nav id="navigation" [class.ouvert]="ouvert()" (click)="ouvert.set(false)">
            <a routerLink="/annonces" routerLinkActive="actif" [routerLinkActiveOptions]="{ exact: true }">Annonces</a>
            <a routerLink="/publier" routerLinkActive="actif">Publier</a>
            <a routerLink="/mes-annonces" routerLinkActive="actif">Nos annonces</a>
            <a routerLink="/echanges" routerLinkActive="actif">Échanges
              @if (aValider()) { <span class="pastille" [attr.aria-label]="aValider() + ' à valider'">{{ aValider() }}</span> }
            </a>
            <a routerLink="/recapitulatifs" routerLinkActive="actif">Récapitulatifs</a>
          </nav>
          <div class="qui">
            @if (platexco.moi()?.demo_possible && !platexco.moi()?.demo_seulement) {
              <button type="button" class="bascule" [class.active]="enDemo()" [attr.aria-pressed]="enDemo()" (click)="basculerDemo()"
                      [title]="enDemo() ? 'Revenir aux données réelles' : 'Passer en démonstration (données fictives)'">Démo</button>
            }
            <a routerLink="/collectivite" class="collectivite">{{ platexco.moi()?.collectivite?.nom }}</a>
            <button type="button" class="btn-lien" (click)="deconnecter()">Se déconnecter</button>
          </div>
        </div>
        <div class="chevrons" aria-hidden="true"></div>
        @if (enDemo()) {
          <p class="bandeau-demo" role="status">Démonstration : annonces, collectivités et personnes fictives. Rien n'est visible des vraies collectivités.</p>
        }
      </header>
    }
    <main><router-outlet /></main>
    @if (avecEntete()) {
      <footer class="pied">
        <span>Platexco · plateforme d'échange des collectivités</span>
        <span><a href="mailto:contact@platexco.fr">contact@platexco.fr</a></span>
        <span>Même compte qu'<a href="https://www.assista-crise.fr">Assista-Crise</a></span>
      </footer>
    }
  `,
  styles: [`
    .entete { background: var(--anthracite); color: #fff; position: sticky; top: 0; z-index: 10; }
    .barre { max-width: 1180px; margin: 0 auto; padding: 0 20px; min-height: 64px;
             display: flex; align-items: center; gap: 28px; }
    .marque { display: flex; align-items: center; gap: 10px; color: #fff; text-decoration: none; }
    .logo { display: inline-flex; gap: 3px; transform: skewX(-24deg); }
    .logo i { display: block; width: 9px; height: 26px; background: var(--orange); }
    .nom { font: 700 1.6rem/1 var(--affichage); text-transform: uppercase; letter-spacing: .04em; }
    nav { display: flex; gap: 4px; flex: 1; }
    nav a { color: #e6e1dc; text-decoration: none; padding: 8px 12px; border-radius: 4px;
            font-weight: 500; display: inline-flex; align-items: center; gap: 6px; }
    nav a:hover { background: rgba(255,255,255,.08); color: #fff; }
    nav a.actif { color: #fff; box-shadow: inset 0 -3px 0 var(--orange); border-radius: 0; }
    .pastille { background: var(--orange); color: #1a0d03; border-radius: 999px; min-width: 22px;
                padding: 0 6px; font: 700 .8rem/22px var(--corps); text-align: center; }
    .qui { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; font-size: .88rem; }
    .bascule { align-self: flex-end; background: none; color: #f3b588; border: 1px solid rgba(255,255,255,.3);
               border-radius: 999px; padding: 2px 10px; font: 600 .78rem/1.4 var(--corps); cursor: pointer; }
    .bascule.active { background: var(--orange); border-color: var(--orange); color: #1a0d03; }
    .bascule:focus-visible { outline: 2px solid var(--orange); outline-offset: 2px; }
    .bandeau-demo { margin: 0; padding: 6px 20px; text-align: center; background: var(--orange); color: #1a0d03;
                    font: 600 .88rem/1.3 var(--corps); }
    .collectivite { color: #fff; font-weight: 600; text-decoration: none; }
    .qui .btn-lien { color: #f3b588; font-size: .82rem; }
    .menu-mobile { display: none; margin-left: auto; background: none; color: #fff;
                   border: 1px solid rgba(255,255,255,.3); border-radius: 4px; padding: 6px 12px; font: inherit; }
    .pied { max-width: 1180px; margin: 0 auto; padding: 24px 20px 40px; display: flex; flex-wrap: wrap;
            justify-content: space-between; gap: 8px; color: var(--texte-doux); font-size: .88rem;
            border-top: 1px solid var(--trait); }
    @media (max-width: 900px) {
      .barre { flex-wrap: wrap; gap: 12px; padding: 10px 16px; }
      .menu-mobile { display: block; }
      nav { display: none; order: 3; flex-basis: 100%; flex-direction: column; }
      nav.ouvert { display: flex; }
      .qui { order: 4; flex-basis: 100%; flex-direction: row; justify-content: space-between; }
    }
  `],
})
export class RacineComponent {
  readonly platexco = inject(PlatexcoService);
  private auth = inject(AuthService);
  private router = inject(Router);
  readonly ouvert = signal(false);
  private url = signal(this.router.url);
  readonly avecEntete = computed(() => !/^\/(connexion|acces-reserve)/.test(this.url()) && !!this.platexco.moi()?.admis);
  readonly aValider = computed(() => this.platexco.moi()?.a_valider ?? 0);
  readonly enDemo = computed(() => this.platexco.moi()?.zone === 'DEMO');

  basculerDemo(): void {
    if (this.enDemo()) { this.auth.setEnvironment('PROD'); return; }
    if (confirm('Passer en démonstration ? Vous verrez des annonces et des collectivités fictives.')) this.auth.setEnvironment('DEMO');
  }

  constructor() {
    this.router.events.pipe(filter(e => e instanceof NavigationEnd))
      .subscribe(e => this.url.set((e as NavigationEnd).urlAfterRedirects));
  }

  deconnecter(): void {
    // La démonstration ne survit pas à la déconnexion : le compte suivant repart en production.
    localStorage.removeItem('active_environment');
    this.auth.logout();
    this.platexco.moi.set(null);
    this.router.navigate(['/connexion']);
  }
}
