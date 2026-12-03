import { Component, EventEmitter, HostBinding, Input, Output, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../../../auth/services/auth.service';
import { BrandingService } from '../../../services/branding.service';
import { SuiviPositionPermanentService } from '../../../services/suivi-position-permanent.service';
import { ThemeService } from '../../../services/theme.service';
import { RETOUR_PILOTAGE, pontPoste } from '../../../services/pont-poste';
import { User, UserRole } from '../../../shared/models/user.model';
import { AdminNotificationsComponent } from './admin-notifications/admin-notifications.component';
import { SelecteurPerimetreComponent } from './selecteur-perimetre/selecteur-perimetre.component';

/** En-tête de l'administration : logo, bannière démo, suivi de position, bascule PROD/DEMO,
 * thème clair/sombre, affichage du menu latéral, cloche et menu utilisateur. Arbitre ses listes déroulantes (une seule ouverte à la fois) et
 * signale au layout qu'une liste est ouverte : le layout affiche le fond qui les ferme. */
@Component({
  selector: 'app-admin-header',
  standalone: true,
  imports: [AdminNotificationsComponent, SelecteurPerimetreComponent, RouterLink],
  templateUrl: './admin-header.component.html',
  styleUrl: './admin-header.component.scss',
})
export class AdminHeaderComponent {
  @Input() currentUser: User | null = null;
  @Input() isMobile = false;
  /** Desktop : menu latéral masqué (le bouton propose de le réafficher). */
  @Input() sidebarFermee = false;

  @Output() toggleSidebar = new EventEmitter<void>();
  /** true dès qu'une liste déroulante est ouverte ; émis à chaque ouverture ou fermeture. */
  @Output() menusOuvertsChange = new EventEmitter<boolean>();
  @Output() deconnexion = new EventEmitter<void>();

  showNotifications = false;
  /** Retour au poste de pilotage : toujours dans l'APK Pilotage (sans barre d'adresse ni menu
   * natif, on y restait bloqué, 03/12/2026), et dans le navigateur si l'on vient de /pilotage. */
  readonly retourPilotage = !!pontPoste() || sessionStorage.getItem(RETOUR_PILOTAGE) === '1';
  showUserMenu = false;

  /** Le nom et le logo du domaine visité : sur app.reserve-resilience.org, un bénévole ne doit
   * jamais lire « Assista Crise » dans son en-tête. */
  private branding = inject(BrandingService);
  readonly marque = toSignal(this.branding.branding$, { initialValue: this.branding.valeurActuelle });

  constructor(
    private authService: AuthService,
    private router: Router,
    public suiviPosition: SuiviPositionPermanentService,
    public theme: ThemeService,
  ) {}

  @HostBinding('class.demo-mode')
  get isDemo(): boolean {
    return this.authService.getEnvironment() === 'DEMO';
  }

  get canAccessDemo(): boolean {
    return this.authService.canAccessDemo();
  }

  toggleEnvironment(): void {
    this.authService.setEnvironment(this.isDemo ? 'PROD' : 'DEMO');
  }

  /** Bascule le suivi de position permanent ; l'accord navigateur n'est demandé qu'une fois. */
  basculerSuiviPosition(): void {
    if (this.suiviPosition.actif) {
      this.suiviPosition.desactiver();
    } else {
      this.suiviPosition.activer();
    }
  }

  onNotificationsToggle(ouvert: boolean): void {
    this.showNotifications = ouvert;
    if (ouvert) this.showUserMenu = false;
    this.signalerMenus();
  }

  toggleUserMenu(): void {
    this.showUserMenu = !this.showUserMenu;
    this.showNotifications = false;
    this.signalerMenus();
  }

  /** Appelé par le layout (clic sur le fond) et après chaque action du menu utilisateur. */
  fermerMenus(): void {
    this.showNotifications = false;
    this.showUserMenu = false;
    this.signalerMenus();
  }

  goToSettings(): void {
    this.router.navigate(['/settings']);
    this.fermerMenus();
  }

  goToHome(): void {
    this.router.navigate(['/accueil']);
    this.fermerMenus();
  }

  logout(): void {
    this.fermerMenus();
    this.deconnexion.emit();
  }

  get companyName(): string {
    // currentUser peut être null le temps que le profil arrive.
    return this.currentUser && this.currentUser.type !== UserRole.SIMPLE_USER
      ? this.currentUser.last_name
      : 'Admin';
  }

  private signalerMenus(): void {
    this.menusOuvertsChange.emit(this.showNotifications || this.showUserMenu);
  }
}
