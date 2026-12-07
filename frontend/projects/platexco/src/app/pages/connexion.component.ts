import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthService, ErreurConnexion, SECOND_FACTEUR_A_ACTIVER } from '../../../../../src/app/auth/services/auth.service';

type Etape = 'adresse' | 'code' | 'mot_de_passe';

/** Connexion avec le compte Assista-Crise : l'adresse, le code de sécurité s'il y en a un,
 * puis le mot de passe (même ordre que sur Assista-Crise). */
@Component({
  selector: 'px-connexion',
  imports: [FormsModule],
  template: `
    <div class="ecran">
      <section class="presentation">
        <div class="marque"><span class="logo" aria-hidden="true"><i></i><i></i></span>Platexco</div>
        <h1>Le matériel des collectivités circule entre voisins</h1>
        <p>Prêtez la remorque, échangez un podium contre une sono, donnez le sable restant d'un chantier.
          Pas de prix : des étoiles, et chaque échange validé par les deux collectivités.</p>
        <ul>
          <li><b>Réservé aux collectivités</b> : mairies, intercommunalités, syndicats, départements, régions, SDIS.</li>
          <li><b>Un seul compte</b> : celui que vous utilisez déjà sur Assista-Crise.</li>
        </ul>
        <div class="chevrons" aria-hidden="true"></div>
      </section>

      <form class="carte formulaire" (ngSubmit)="continuer()">
        <h2>Connexion</h2>
        <div class="champ">
          <label for="email">Adresse e-mail professionnelle</label>
          <input id="email" name="email" type="email" autocomplete="username" required
                 [(ngModel)]="email" [readonly]="etape() !== 'adresse'">
        </div>
        @if (etape() === 'code') {
          <div class="champ">
            <label for="code">Code de sécurité</label>
            <input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" [(ngModel)]="code" autofocus>
            <small>Le code à six chiffres de votre application, ou reçu par e-mail.</small>
          </div>
        }
        @if (etape() === 'mot_de_passe') {
          <div class="champ">
            <label for="mdp">Mot de passe</label>
            <input id="mdp" name="mdp" type="password" autocomplete="current-password" [(ngModel)]="motDePasse" autofocus>
          </div>
        }
        @if (erreur()) { <p class="message erreur" role="alert">{{ erreur() }}</p> }
        <button class="btn btn-primaire" type="submit" [disabled]="enCours()">
          {{ enCours() ? 'Vérification…' : (etape() === 'mot_de_passe' ? 'Se connecter' : 'Continuer') }}
        </button>
        @if (etape() !== 'adresse') {
          <button class="btn-lien" type="button" (click)="recommencer()">Changer d'adresse</button>
        }
        <p class="aide">Pas encore de compte ? Il se crée sur
          <a href="https://www.assista-crise.fr/register">Assista-Crise</a>, rattaché à votre collectivité.</p>
      </form>
    </div>
  `,
  styles: [`
    .ecran { min-height: 100vh; display: grid; grid-template-columns: 1.1fr 1fr; }
    .presentation { background: var(--anthracite); color: #fff; padding: 56px 48px 0; display: flex;
                    flex-direction: column; gap: 20px; position: relative; }
    .presentation h1 { font-size: clamp(2rem, 4vw, 3.2rem); max-width: 16ch; }
    .presentation p { color: #d9d3cd; max-width: 52ch; font-size: 1.08rem; margin: 0; }
    .presentation ul { margin: 0; padding-left: 18px; color: #d9d3cd; display: grid; gap: 6px; max-width: 52ch; }
    .presentation b { color: #fff; }
    .presentation .chevrons { margin: auto -48px 0; height: 18px; }
    .marque { display: flex; align-items: center; gap: 10px; font: 700 1.6rem/1 var(--affichage);
              text-transform: uppercase; letter-spacing: .04em; }
    .logo { display: inline-flex; gap: 3px; transform: skewX(-24deg); }
    .logo i { display: block; width: 9px; height: 26px; background: var(--orange); }
    .formulaire { align-self: center; justify-self: center; width: min(420px, calc(100% - 40px));
                  display: grid; gap: 16px; margin: 40px 0; }
    .aide { color: var(--texte-doux); font-size: .9rem; margin: 0; }
    @media (max-width: 860px) {
      .ecran { grid-template-columns: 1fr; }
      .presentation { padding: 32px 24px 0; }
      .presentation .chevrons { margin: 12px -24px 0; }
    }
  `],
})
export class ConnexionComponent {
  private auth = inject(AuthService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  readonly etape = signal<Etape>('adresse');
  readonly enCours = signal(false);
  readonly erreur = signal('');
  email = '';
  code = '';
  motDePasse = '';
  private jetonEtape = '';

  private get retour(): string {
    return this.route.snapshot.queryParamMap.get('retour') || '/annonces';
  }

  continuer(): void {
    this.erreur.set('');
    const email = this.email.trim();
    if (!email) { this.erreur.set('Indiquez votre adresse e-mail.'); return; }
    this.enCours.set(true);
    const echec = (e: unknown) => {
      this.enCours.set(false);
      if (e instanceof ErreurConnexion && e.code === SECOND_FACTEUR_A_ACTIVER) {
        this.erreur.set("Votre code de sécurité doit d'abord être activé sur Assista-Crise.");
        return;
      }
      this.erreur.set(e instanceof Error ? e.message : 'Connexion impossible.');
    };
    if (this.etape() === 'adresse') {
      this.auth.debutConnexion(email).subscribe({
        next: suite => { this.enCours.set(false); this.etape.set(suite); }, error: echec,
      });
    } else if (this.etape() === 'code') {
      this.auth.verifierCode(email, this.code.trim()).subscribe({
        next: jeton => { this.enCours.set(false); this.jetonEtape = jeton; this.etape.set('mot_de_passe'); },
        error: echec,
      });
    } else {
      this.auth.login(email, this.motDePasse, this.jetonEtape).subscribe({
        next: () => { this.enCours.set(false); this.router.navigateByUrl(this.retour); }, error: echec,
      });
    }
  }

  recommencer(): void {
    this.etape.set('adresse');
    this.code = '';
    this.motDePasse = '';
    this.jetonEtape = '';
    this.erreur.set('');
  }
}
