import { Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../../auth/services/auth.service';
import { ApplicationInstallableService } from '../../services/application-installable.service';
import { TerrainService } from '../terrain.service';
import { NotificationsPousseesService } from '../notifications-poussees.service';
import { HorsLigneService } from '../hors-ligne.service';
import { SuiviTerrainService } from '../position/suivi-terrain.service';
import { DegatsService } from '../degats/degats.service';

import { PreferencesAlertesComponent } from '../../shared/components/common/preferences-alertes/preferences-alertes.component';

/** Temps laissé au dernier envoi avant de demander s'il faut vraiment se déconnecter. */
const DERNIER_ENVOI_MS = 15_000;

/** Mon compte, côté terrain : ma fiche, mes réglages, l'installation, la déconnexion. */
@Component({
  selector: 'app-terrain-moi',
  imports: [RouterLink, PreferencesAlertesComponent],
  template: `
    <h1>{{ prenom() }}</h1>
    <nav class="liste">
      <!-- Dans l'ordre du parcours d'un bénévole, comme le Compte de l'application Android (28/11/2026) :
           qui je suis, quand je suis disponible, où je m'inscris, puis ce que j'ai fait (le relevé). -->
      <a routerLink="/securite-du-compte"><span class="material-icons" aria-hidden="true">lock</span>Mon compte et sa sécurité</a>
      <a routerLink="/ma-fiche-benevole"><span class="material-icons" aria-hidden="true">badge</span>Ma fiche bénévole et mes disponibilités</a>
      <a routerLink="/terrain/manifestations"><span class="material-icons" aria-hidden="true">event</span>Manifestations de mon association</a>
      <a routerLink="/terrain/vehicules"><span class="material-icons" aria-hidden="true">airport_shuttle</span>Véhicules : contrôle avant départ</a>
      <a routerLink="/terrain/radios"><span class="material-icons" aria-hidden="true">settings_input_antenna</span>Ma radio et mes canaux</a>
      <a routerLink="/terrain/dotation"><span class="material-icons" aria-hidden="true">badge</span>Ma dotation : EPI, tenue, bip, badge</a>
      <a routerLink="/terrain/releve"><span class="material-icons" aria-hidden="true">schedule</span>Mon relevé : heures et kilomètres</a>
      <a routerLink="/settings"><span class="material-icons" aria-hidden="true">settings</span>Mes réglages</a>
    </nav>
    <section class="partage">
      <h2>Partage de position en mission</h2>
      @if (suivi.etat().consentement) {
        <p>Activé : votre position est partagée avec vos équipes pendant leurs engagements, application ouverte,
           douze heures au plus. Le serveur ne garde que la dernière.</p>
        <button type="button" class="secondaire" (click)="suivi.retirerConsentement()">Ne plus partager ma position</button>
      } @else {
        <p>Désactivé. Vous pouvez l'activer : votre position ne partira que pendant les engagements de votre équipe,
           application ouverte (l'écran reste alors allumé).</p>
        <button type="button" class="secondaire" (click)="suivi.consentir()">Partager ma position en mission</button>
      }
    </section>
    <app-preferences-alertes></app-preferences-alertes>
    @if (!installable.estInstallee()) {
      <section class="installer">
        <h2>Installer l'application</h2>
        <p>Sur iPhone : dans Safari, touchez <strong>Partager</strong> puis <strong>« Sur l'écran d'accueil »</strong>.
           Sur Android : menu du navigateur, puis <strong>« Installer l'application »</strong>.</p>
      </section>
    }
    @if (resteAEnvoyer(); as n) {
      <section class="perte" role="alertdialog" aria-labelledby="titre-perte">
        <h2 id="titre-perte">{{ titreDeLaPerte(n) }}</h2>
        <p>Constats, photos ou changements de statut saisis ici attendent encore le réseau. Se déconnecter
           maintenant les efface de ce téléphone : ils ne parviendront à personne.</p>
        <button type="button" class="secondaire" (click)="rester()">Rester connecté et réessayer plus tard</button>
        <button type="button" class="deconnexion" (click)="confirmerLaPerte()">Se déconnecter et perdre {{ n > 1 ? 'ces envois' : 'cet envoi' }}</button>
      </section>
    } @else {
      <button type="button" class="deconnexion" [disabled]="sortieEnCours()" (click)="deconnecter()">
        {{ sortieEnCours() ? 'Derniers envois en cours…' : 'Se déconnecter' }}
      </button>
    }
  `,
  styles: [`
    h1 { font-size: 1.25rem; margin: 4px 0 12px; }
    .liste { display: flex; flex-direction: column; background: var(--ac-surface, #fff);
             border: 1px solid var(--ac-border, #e5e7eb); border-radius: 12px; overflow: hidden; }
    .liste a { display: flex; align-items: center; gap: 12px; padding: 14px; color: inherit; text-decoration: none;
               border-bottom: 1px solid var(--ac-border, #e5e7eb); }
    .liste a:last-child { border-bottom: 0; }
    .liste a:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: -2px; }
    .installer { margin-top: 16px; padding: 12px 14px; border-radius: 12px; background: var(--ac-blue-bg, #dbeafe);
                 color: var(--ac-blue-text, #1e40af); }
    .installer h2 { font-size: 1rem; margin: 0 0 4px; }
    .installer p { margin: 0; font-size: .9rem; }
    .partage { margin-top: 16px; padding: 12px 14px; border-radius: 12px; background: var(--ac-surface, #fff);
               border: 1px solid var(--ac-border, #e5e7eb); }
    .partage h2 { font-size: 1rem; margin: 0 0 4px; }
    .partage p { margin: 0 0 8px; font-size: .9rem; }
    .secondaire { width: 100%; min-height: 44px; border-radius: 10px; font: inherit; font-weight: 600; cursor: pointer;
                  border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-text, #1f2937); }
    .perte { margin-top: 20px; padding: 12px 14px; border-radius: 12px; background: var(--ac-red-bg, #fee2e2);
             color: var(--ac-red-text, #b91c1c); }
    .perte h2 { font-size: 1rem; margin: 0 0 4px; }
    .perte p { margin: 0 0 10px; font-size: .9rem; }
    .perte .deconnexion { margin-top: 8px; }
    .deconnexion { margin-top: 20px; width: 100%; padding: 12px; border-radius: 10px; font: inherit; cursor: pointer;
                   border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-red-text, #b91c1c); }
  `],
})
export class TerrainMoiComponent {
  private auth = inject(AuthService);
  private terrain = inject(TerrainService);
  private router = inject(Router);
  private notifications = inject(NotificationsPousseesService);
  private horsLigne = inject(HorsLigneService);
  private degats = inject(DegatsService);
  readonly suivi = inject(SuiviTerrainService);
  readonly installable = inject(ApplicationInstallableService);

  prenom(): string { return this.auth.getCurrentUser()?.first_name || 'Mon compte'; }

  /** Envois encore en file au moment de se déconnecter : la question est posée avant d'effacer. */
  readonly resteAEnvoyer = signal<number | null>(null);
  readonly sortieEnCours = signal(false);

  /** Se déconnecter efface tout ce que la personne a laissé sur le téléphone, file comprise :
   * on tente d'abord un dernier envoi, et s'il reste quelque chose, on le dit avant d'effacer. */
  async deconnecter(): Promise<void> {
    if (this.sortieEnCours()) return;
    this.sortieEnCours.set(true);
    try {
      // Un réseau très lent ne doit pas retenir la personne : au-delà, on lui pose la question.
      await Promise.race([this.horsLigne.envoyer(), new Promise(resolve => setTimeout(resolve, DERNIER_ENVOI_MS))]);
    } catch { /* l'envoi a échoué : ce qui reste est compté ci-dessous */ }
    const reste = this.horsLigne.enAttente() + this.horsLigne.enAttenteAutreZone();
    this.sortieEnCours.set(false);
    if (reste > 0) { this.resteAEnvoyer.set(reste); return; }
    this.quitter();
  }

  titreDeLaPerte(n: number): string {
    return n > 1 ? `${n} envois ne sont pas partis` : 'Un envoi n\'est pas parti';
  }

  rester(): void { this.resteAEnvoyer.set(null); }

  confirmerLaPerte(): void {
    this.resteAEnvoyer.set(null);
    this.quitter();
  }

  private quitter(): void {
    // Ce téléphone ne joint plus cette personne : comme à la déconnexion sur Android.
    this.notifications.desactiver().finally(() => this.terrain.oublierLAppareil().subscribe({
      complete: () => this.fin(), error: () => this.fin(),
    }));
  }

  private fin(): void {
    // Rien de la personne ne reste sur le téléphone : copies et file effacées, clés comprises.
    this.horsLigne.effacer().catch(() => {});
    this.suivi.toutEffacer().catch(() => {});
    this.degats.oublier();
    this.auth.logout();
    this.router.navigate(['/login'], { queryParams: { returnUrl: '/terrain' } });
  }
}
