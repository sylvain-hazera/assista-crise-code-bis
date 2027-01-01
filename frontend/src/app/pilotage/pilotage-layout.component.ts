import { DatePipe } from '@angular/common';
import { Component, ElementRef, OnDestroy, OnInit, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';
import { BrandingService } from '../services/branding.service';
import { AuthService } from '../auth/services/auth.service';
import { BoutonFormationComponent } from '../shared/components/common/bouton-formation/bouton-formation.component';
import { PilotageService } from './pilotage.service';
import { SonnetteService } from '../services/sonnette.service';
import { RETOUR_PILOTAGE, pontPoste } from '../services/pont-poste';

interface Onglet { lien: string; libelle: string; icone: string; avecCrise?: boolean; natif?: string; }

/**
 * Le poste de pilotage : l'application « Pilotage », pensée pour le directeur des opérations sur
 * iPad (décision du 21/11/2026 : un espace à part, et non l'administration retouchée).
 *
 * Six écrans, pas soixante : la situation d'un coup d'œil, la cellule de crise, la carte, les
 * dossiers, le point de situation et les alertes. La crise suivie se choisit une fois dans
 * l'en-tête et vaut partout. Tout le reste est dans l'administration complète, à un geste.
 *
 * Sur iPad, un rail à gauche (le pouce y tombe en paysage) ; sur un écran étroit, des onglets en
 * bas. Les bords arrondis et la barre d'accueil sont respectés.
 */
@Component({
  selector: 'app-pilotage-layout',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, BoutonFormationComponent, DatePipe],
  template: `
    <div class="pilotage">
      <header class="entete entete-compacte">
        <img [src]="logo()" alt="" class="logo">
        <span class="marque">{{ nom() }}</span>
        <span class="espace">Pilotage</span>
        @if (pilotage.crises().length) {
          <label class="crise">
            <span class="masque">Crise suivie</span>
            <select [value]="pilotage.criseId() ?? ''" (change)="choisir($event)">
              @for (c of pilotage.crises(); track c.id) {
                <option [value]="c.id" [selected]="c.id === pilotage.criseId()">{{ c.name }}</option>
              }
            </select>
          </label>
        } @else if (erreurCrises()) {
          <span class="erreur-crises">{{ erreurCrises() }}</span>
        }
        @if (pilotage.crise()?.start_date) {
          <span class="horloge" [title]="'Crise ouverte le ' + (pilotage.crise()!.start_date | date:'dd/MM à HH:mm')">H+{{ depuis() }}</span>
        }
        @if (pilotage.posture(); as p) {
          <a class="posture" routerLink="cellule" [attr.data-posture]="p.posture"
             [title]="p.posture_libelle + (p.dos === 'PREFET' ? ' — direction des opérations : le préfet' : '')">
            {{ p.posture === 'ACTIVE' ? 'PCS activé' : p.posture === 'VIGILANCE' ? 'Vigilance' : 'Post-urgence' }}@if (p.dos === 'PREFET') { · DOS préfet }@if (p.rappel_prefecture) { · <span class="rappel-pref">préfecture ?</span> }
          </a>
        }
        @if (pilotage.pointDu()?.du) {
          <a class="point-du" routerLink="decisions" [queryParams]="{ onglet: 'points' }" title="Le point de situation est dû">
            <span class="material-icons" aria-hidden="true">schedule</span><span class="libelle-point">Point dû</span>
          </a>
        }
        <span class="outils">
          <app-bouton-formation />
          @if (accesAdministration) {
            <a class="administration" routerLink="/admin" title="Administration complète" (click)="versAdministration()">
              <span class="material-icons" aria-hidden="true">tune</span><span class="libelle-admin">Administration</span>
            </a>
          }
        </span>
      </header>
      @if (enFormation()) {
        <div class="bandeau-formation" role="status">
          <span class="material-icons" aria-hidden="true">school</span>
          Formation — données fictives de démonstration
        </div>
      }
      @if (pilotage.releveEnEchec(); as echec) {
        <div class="bandeau-releve" role="alert">
          <span class="material-icons" aria-hidden="true">sync_problem</span>
          <span>{{ echec }}
            @if (pilotage.releveLe(); as le) { Les pastilles et le terrain datent de {{ le | date:'HH:mm' }}. }
            @else { Rien n'a encore pu être relu pour cette crise. }
          </span>
        </div>
      }
      <div class="corps">
        <nav class="rail" aria-label="Poste de pilotage">
          @for (o of onglets; track o.lien; let i = $index) {
            @if (o.natif) {
              <button type="button" class="natif" [class.secondaire]="i >= NB_PRINCIPAUX" (click)="ouvrirNatif(o)">
                <span class="icone-onglet">
                  <span class="material-icons" aria-hidden="true">{{ o.icone }}</span>
                  @if (o.natif === 'RADIO' && nonLusRadio()) {
                    <span class="pastille-alerte" [attr.aria-label]="nonLusRadio() + ' message(s) radio non lu(s)'">{{ nonLusRadio() }}</span>
                  }
                </span>
                <span class="libelle">{{ o.libelle }}</span>
              </button>
            } @else {
            <a [routerLink]="o.lien" routerLinkActive="actif" [queryParams]="o.avecCrise ? { crise: pilotage.criseId() } : null"
               [class.secondaire]="i >= NB_PRINCIPAUX" (click)="plusOuvert = false">
              <span class="icone-onglet">
                <span class="material-icons" aria-hidden="true">{{ o.icone }}</span>
                @if (o.lien === 'terrain' && pilotage.alertesTerrain()) {
                  <span class="pastille-alerte" [attr.aria-label]="pilotage.alertesTerrain() + ' alerte(s) à prendre en compte'">{{ pilotage.alertesTerrain() }}</span>
                } @else if (o.lien === 'terrain' && pilotage.aTrier()) {
                  <span class="pastille-alerte a-trier" [attr.aria-label]="pilotage.aTrier() + ' message(s) radio à trier'">{{ pilotage.aTrier() }}</span>
                } @else if (o.lien === 'centres' && pilotage.alertesCentres()) {
                  <span class="pastille-alerte a-trier" [attr.aria-label]="pilotage.alertesCentres() + ' centre(s) presque plein(s) ou en manque'">{{ pilotage.alertesCentres() }}</span>
                } @else if (o.lien === 'eau' && pilotage.circuitEau()?.codis_sans_accuse) {
                  <span class="pastille-alerte" [attr.aria-label]="'CODIS sans accusé de réception'">!</span>
                } @else if (o.lien === 'eau' && (pilotage.circuitEau()?.propose || pilotage.pointsEauActifs())) {
                  <span class="pastille-alerte a-trier" [attr.aria-label]="pilotage.pointsEauActifs() + ' point(s) d’eau actif(s)'">{{ pilotage.circuitEau()?.propose ? '!' : pilotage.pointsEauActifs() }}</span>
                } @else if (o.lien === 'carte' && pilotage.peiAValider()) {
                  <span class="pastille-alerte a-trier" [attr.aria-label]="pilotage.peiAValider() + ' signalement(s) de point d’eau à valider'">{{ pilotage.peiAValider() }}</span>
                }
              </span>
              <span class="libelle">{{ o.libelle }}</span>
            </a>
            }
          }
          <button type="button" class="plus" [class.actif]="secondaireActif()" (click)="plusOuvert = !plusOuvert" [attr.aria-expanded]="plusOuvert">
            <span class="material-icons" aria-hidden="true">more_horiz</span><span class="libelle">Plus</span>
          </button>
          @if (plusOuvert) {
            <button type="button" class="voile-plus" aria-label="Fermer le menu" (click)="plusOuvert = false"></button>
            <div class="cadre-plus"><div class="menu-plus" role="menu">
              @for (o of onglets.slice(NB_PRINCIPAUX); track o.lien) {
                @if (o.natif) {
                  <button type="button" role="menuitem" (click)="ouvrirNatif(o)">
                    <span class="material-icons" aria-hidden="true">{{ o.icone }}</span> {{ o.libelle }}
                    @if (o.natif === 'RADIO' && nonLusRadio()) { <span class="pastille-menu">{{ nonLusRadio() }}</span> }
                  </button>
                } @else {
                <a role="menuitem" [routerLink]="o.lien" routerLinkActive="actif" [queryParams]="o.avecCrise ? { crise: pilotage.criseId() } : null" (click)="plusOuvert = false">
                  <span class="material-icons" aria-hidden="true">{{ o.icone }}</span> {{ o.libelle }}
                </a>
                }
              }
            </div></div>
          }
        </nav>
        <main class="contenu" #contenu><router-outlet /></main>
      </div>
    </div>
  `,
  styles: [`
    :host { display: block; }
    /* Une coquille d'application (30/11/2026) : l'en-tête reste en haut, le rail et la page défilent
       chacun de leur côté. En paysage, sur téléphone, le rail ne tenait pas en hauteur et ne
       défilait pas : Eau, Décisions, Carte… étaient hors d'atteinte. */
    /* Fixée aux bords de la fenêtre plutôt que height: 100dvh : au lancement de la PWA Android,
       100dvh comptait encore la barre de navigation du système et les onglets du bas passaient
       dessous (30/11/2026). inset: 0 suit la fenêtre réelle, rotation et clavier compris.
       overflow: clip et non hidden : un conteneur « hidden » reste défilable par scrollIntoView,
       et toute la coquille remontait (en-tête caché, bande vide en bas) dès qu'une page faisait
       venir un bloc à l'écran (pastilles « à traiter » de la cellule). */
    .pilotage { position: fixed; inset: 0; display: flex; flex-direction: column; overflow: hidden; overflow: clip;
                background: var(--ac-bg, #f3f4f6); color: var(--ac-text, #1f2937); }
    .entete {
      flex: none; z-index: 10; display: flex; align-items: center; gap: 10px; flex-wrap: nowrap;
      padding: calc(8px + env(safe-area-inset-top, 0px)) calc(16px + env(safe-area-inset-right, 0px)) 8px
               calc(16px + env(safe-area-inset-left, 0px));
      background: var(--ac-surface, #fff); border-bottom: 1px solid var(--ac-border, #e5e7eb);
    }
    .logo { height: 30px; width: auto; flex: none; }
    .marque { font-weight: 700; white-space: nowrap; }
    .espace { white-space: nowrap; font-size: .75rem; letter-spacing: .05em; text-transform: uppercase; color: var(--ac-text-muted, #6b7280); }
    /* Le sélecteur de crise garde toujours une largeur utile : c'est le premier geste du pilotage. */
    .crise { flex: 1 1 12rem; min-width: 9rem; display: flex; }
    .crise select {
      min-height: 40px; width: 100%; max-width: 32rem; min-width: 0; padding: 0 28px 0 10px; border-radius: 8px;
      font: inherit; font-size: 16px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; overflow: hidden;
      border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-text, #1f2937);
    }
    .posture { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
               font-size: .78rem; font-weight: 700; padding: 4px 8px; border-radius: 999px; text-decoration: none; white-space: nowrap;
               background: #e2e8f0; color: #1e293b; }
    .posture[data-posture="ACTIVE"] { background: #fee2e2; color: #991b1b; }
    .posture[data-posture="VIGILANCE"] { background: #fef3c7; color: #92400e; }
    .posture[data-posture="POST_URGENCE"] { background: #dbeafe; color: #1e40af; }
    .rappel-pref { text-decoration: underline; }
    .erreur-crises { flex: 1 1 auto; min-width: 0; font-size: .82rem; color: var(--ac-red-text, #b91c1c); }
    .outils { margin-left: auto; display: flex; align-items: center; gap: 8px; flex: none; }
    .horloge { flex: none; font-variant-numeric: tabular-nums; font-weight: 700; font-size: .85rem; padding: 4px 8px; border-radius: 6px;
               background: var(--ac-bg-muted, #f3f4f6); color: var(--ac-text, #1f2937); white-space: nowrap; }
    .point-du { flex: none; display: inline-flex; align-items: center; gap: 4px; padding: 4px 8px; border-radius: 6px; text-decoration: none;
                background: #fef3c7; color: #92400e; font-size: .82rem; font-weight: 700; .material-icons { font-size: 1.05rem; } }
    .administration { display: inline-flex; align-items: center; gap: 4px; min-height: 40px; padding: 0 10px; border-radius: 8px;
                      color: var(--ac-text-muted, #6b7280); text-decoration: none; font-size: .85rem; font-weight: 600;
                      border: 1px solid var(--ac-border, #e5e7eb); }
    .masque { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
    .bandeau-releve { flex: none; display: flex; align-items: center; justify-content: center; gap: 6px; padding: 6px 12px;
      font-size: .88rem; font-weight: 600; background: var(--ac-red-bg, #fef2f2); color: var(--ac-red-text, #b91c1c); }
    .bandeau-formation { flex: none; display: flex; align-items: center; justify-content: center; gap: 6px; padding: 6px 12px;
                         background: #f97316; color: #fff; font-size: .85rem; font-weight: 600; }
    .corps { flex: 1 1 auto; min-height: 0; display: flex; }
    /* Le rail défile seul ; une ombre en haut ou en bas signale qu'il reste des écrans. */
    .rail {
      flex: none; width: 92px; display: flex; flex-direction: column; gap: 4px;
      overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain; scrollbar-width: thin;
      padding: 10px 6px calc(10px + env(safe-area-inset-bottom, 0px)) calc(6px + env(safe-area-inset-left, 0px));
      border-right: 1px solid var(--ac-border, #e5e7eb);
      background:
        linear-gradient(var(--ac-surface, #fff) 30%, transparent) top / 100% 28px no-repeat local,
        linear-gradient(transparent, var(--ac-surface, #fff) 70%) bottom / 100% 28px no-repeat local,
        radial-gradient(farthest-side at 50% 0, rgba(0, 0, 0, .2), transparent) top / 100% 10px no-repeat scroll,
        radial-gradient(farthest-side at 50% 100%, rgba(0, 0, 0, .2), transparent) bottom / 100% 10px no-repeat scroll,
        var(--ac-surface, #fff);
    }
    .rail > button.natif { border: none; background: none; font: inherit; cursor: pointer; }
    .rail > a, .plus, .rail > button.natif {
      box-sizing: border-box; flex: none; display: flex; flex-direction: column; align-items: center; gap: 3px; min-height: 60px; justify-content: center;
      padding: 6px 2px; border-radius: 12px; text-decoration: none; text-align: center; line-height: 1.2;
      color: var(--ac-text-muted, #6b7280); font-size: .72rem; font-weight: 600;
    }
    .rail > a.actif, .plus.actif { background: var(--ac-blue-bg, #dbeafe); color: var(--brand-primary, #2563eb); }
    .icone-onglet { position: relative; display: inline-flex; line-height: 1; }
    .rail .material-icons { line-height: 1; }
    .pastille-alerte { position: absolute; top: -6px; right: -10px; min-width: 18px; height: 18px; padding: 0 4px;
                       border-radius: 9px; background: #b91c1c; color: #fff; font-size: .68rem; font-weight: 700;
                       display: inline-flex; align-items: center; justify-content: center; }
    .pastille-alerte.a-trier { background: #b45309; }
    .plus { display: none; border: none; background: none; font: inherit; font-size: .72rem; font-weight: 600; cursor: pointer; }
    .voile-plus { position: fixed; inset: 0; z-index: 29; background: transparent; border: 0; }
    /* Plus d'entrées que d'écran (téléphone couché, grande police) : le menu défile seul (17/12/2026).
       Sa hauteur est bornée par ce cadre fixé aux bords, et non par 100dvh, faux dans la WebView
       de l'application (le menu s'y réduisait à une ligne). */
    .cadre-plus { position: fixed; z-index: 30; top: calc(8px + env(safe-area-inset-top, 0px)); right: 8px; left: 8px;
                  bottom: calc(64px + env(safe-area-inset-bottom, 0px)); display: flex; flex-direction: column;
                  justify-content: flex-end; align-items: flex-end; pointer-events: none; }
    .menu-plus { pointer-events: auto; max-height: 100%; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
                 display: flex; flex-direction: column; flex-wrap: nowrap; min-width: 12rem; padding: 6px; border-radius: 12px;
                 > * { flex-shrink: 0; }
                 background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb); box-shadow: 0 8px 24px rgba(0, 0, 0, .18);
                 a { display: flex; flex-direction: row; justify-content: flex-start; align-items: center; gap: 8px; min-height: 44px;
                     padding: 0 10px; border-radius: 8px; text-decoration: none; text-align: left; line-height: 1.2;
                     color: var(--ac-text, #1f2937); font-size: .9rem; font-weight: 500; }
                 button { display: flex; align-items: center; gap: 8px; min-height: 44px; padding: 0 10px; border-radius: 8px;
                          border: none; background: none; font: inherit; text-align: left; color: var(--ac-text, #1f2937);
                          font-size: .9rem; font-weight: 500; cursor: pointer; }
                 .pastille-menu { margin-left: auto; min-width: 18px; height: 18px; padding: 0 4px; border-radius: 9px;
                                  background: #b91c1c; color: #fff; font-size: .68rem; font-weight: 700;
                                  display: inline-flex; align-items: center; justify-content: center; }
                 a.actif { background: var(--ac-blue-bg, #dbeafe); color: var(--brand-primary, #2563eb); font-weight: 600; } }
    .rail > a:focus-visible, .rail > button.natif:focus-visible, .menu-plus button:focus-visible, .plus:focus-visible, .administration:focus-visible, .menu-plus a:focus-visible {
      outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    /* La page défile seule, sous l'en-tête. */
    .contenu { flex: 1 1 auto; min-width: 0; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
               padding: 16px calc(16px + env(safe-area-inset-right, 0px)) calc(16px + env(safe-area-inset-bottom, 0px)) 16px; }
    /* Même titre partout, y compris pour les pages reprises de l'administration (Dossiers, Standard). */
    .contenu ::ng-deep h1 { font-size: 1.4rem; line-height: 1.25; text-wrap: balance; }

    @media (max-width: 1100px) {
      .espace, .libelle-admin, .libelle-point { display: none; }
      .administration { padding: 0 8px; }
    }
    @media (max-width: 520px) {
      .marque { display: none; }
    }

    /* Paysage sur téléphone : peu de hauteur, tout se resserre. */
    @media (max-height: 520px) and (min-width: 701px) {
      .entete { padding-top: calc(4px + env(safe-area-inset-top, 0px)); padding-bottom: 4px; }
      .logo { height: 24px; }
      .crise select, .administration { min-height: 34px; }
      .rail { width: 84px; gap: 2px; padding-top: 4px; }
      .rail > a { min-height: 46px; padding: 3px 2px; gap: 1px; font-size: .68rem; }
      .rail > a .material-icons { font-size: 20px; }
      .contenu { padding-top: 10px; }
    }

    /* Écran étroit (téléphone en portrait, iPad en Split View) : la crise passe sur sa propre ligne,
       pleine largeur (30/11/2026 : en portrait, l'horloge et la posture l'écrasaient jusqu'à la
       masquer), et les onglets passent en bas, comme Terrain. */
    @media (max-width: 700px) {
      .entete { flex-wrap: wrap; row-gap: 6px; padding-left: calc(12px + env(safe-area-inset-left, 0px));
                padding-right: calc(12px + env(safe-area-inset-right, 0px)); }
      .crise { order: 10; flex: 1 1 100%; min-width: 0; }
      .crise select { max-width: none; }
      .erreur-crises { order: 10; flex-basis: 100%; }
      .corps { flex-direction: column; }
      .rail {
        order: 2; width: auto; flex-direction: row; gap: 0; overflow: visible;
        padding: 0 env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px) env(safe-area-inset-left, 0px);
        border-right: 0; border-top: 1px solid var(--ac-border, #e5e7eb); background: var(--ac-surface, #fff);
      }
      .rail > a, .plus, .rail > button.natif { flex: 1 1 0; min-width: 0; min-height: 56px; border-radius: 0; }
      .rail > a.secondaire, .rail > button.natif.secondaire { display: none; }
      .plus { display: flex; }
      .contenu { order: 1; padding: 12px 12px 16px; }
    }
    @media print { .entete, .rail, .bandeau-releve { display: none !important; } .pilotage, .corps, .contenu { display: block !important; height: auto !important; overflow: visible !important; padding: 0 !important; } }
  `],
})
export class PilotageLayoutComponent implements OnInit, OnDestroy {
  readonly pilotage = inject(PilotageService);
  private branding = inject(BrandingService);
  private auth = inject(AuthService);
  private sonnette = inject(SonnetteService);
  readonly erreurCrises = signal<string | null>(null);
  readonly accesAdministration = this.auth.canEnterAdminArea();
  readonly onglets: Onglet[] = [
    { lien: 'situation', libelle: 'Situation', icone: 'dashboard' },
    { lien: 'cellule', libelle: 'Cellule', icone: 'hub', avecCrise: true },
    { lien: 'terrain', libelle: 'Terrain', icone: 'directions_run' },
    // Centres d'accueil, de transit, de regroupement des moyens (23/11/2026) : 4e sur téléphone.
    { lien: 'centres', libelle: 'Centres', icone: 'night_shelter' },
    // Circuit réflexe feu → points d'eau → binômes → CODIS (24/11/2026).
    { lien: 'eau', libelle: 'Eau', icone: 'fire_hydrant_alt' },
    // Animaux d'élevage (12/12/2026) : par espèce, réponses à l'ordre, transferts en cours.
    { lien: 'animaux', libelle: 'Animaux', icone: 'pets' },
    { lien: 'decisions', libelle: 'Décisions', icone: 'gavel' },
    { lien: 'sitac', libelle: 'SITAC', icone: 'draw' },
    { lien: 'carte', libelle: 'Carte', icone: 'map' },
    { lien: 'dossiers', libelle: 'Dossiers', icone: 'folder_open' },
    // C'est le standard téléphonique de la crise (« Quelqu'un appelle pour… ») : nommé ainsi.
    { lien: 'point', libelle: 'Standard', icone: 'call' },
    { lien: 'alertes', libelle: 'Alertes', icone: 'notifications' },
    // Parc radio (17/12/2026) : sorties et retours signés au poste, plans de canaux.
    ...(this.auth.getCurrentUser()?.acces_parc_radio ? [{ lien: 'parc-radio', libelle: 'Parc radio', icone: 'settings_input_antenna' }] : []),
    // Dans l'APK Pilotage (02/12/2026) : une seule barre, celle-ci ; elle ouvre aussi les écrans
    // natifs de l'application — messagerie radio, main courante hors ligne, compte et radios.
    ...(pontPoste() ? [
      // Déclarer une crise depuis la tablette, même en mode dégradé (03/12/2026).
      { lien: 'natif-crises', libelle: 'Déclarer une crise', icone: 'campaign', natif: 'CRISES' },
      { lien: 'natif-radio', libelle: 'Radio', icone: 'cell_tower', natif: 'RADIO' },
      { lien: 'natif-main-courante', libelle: 'Main courante', icone: 'edit_note', natif: 'MAIN_COURANTE' },
      { lien: 'natif-compte', libelle: 'Compte et radios', icone: 'settings_input_antenna', natif: 'COMPTE' },
    ] : []),
  ];
  /** APK Pilotage : messages radio non lus, relus toutes les 5 s auprès de l'application. */
  readonly nonLusRadio = signal(0);
  private minuterieRadio?: ReturnType<typeof setInterval>;
  ouvrirNatif(o: Onglet): void {
    this.plusOuvert = false;
    if (o.natif) pontPoste()?.ouvrir(o.natif);
  }
  private releverRadio(): void {
    try { this.nonLusRadio.set(Number(JSON.parse(pontPoste()?.etat() ?? '{}').messages) || 0); } catch { /* application ancienne */ }
  }
  /** L'heure de la crise, relue chaque minute : « H+ 12 h 05 », « H+ 2 j 03 h ». */
  private readonly maintenant = signal(Date.now());
  private minuterieHorloge = setInterval(() => this.maintenant.set(Date.now()), 60_000);
  depuis(): string {
    const debut = this.pilotage.crise()?.start_date;
    if (!debut) return '';
    const minutes = Math.max(0, Math.floor((this.maintenant() - new Date(debut).getTime()) / 60000));
    const j = Math.floor(minutes / 1440), h = Math.floor((minutes % 1440) / 60), m = minutes % 60;
    return j ? `${j} j ${String(h).padStart(2, '0')} h` : `${h} h ${String(m).padStart(2, '0')}`;
  }

  /** Sur téléphone, la barre du bas garde quatre onglets ; les autres sont sous « Plus ». */
  readonly NB_PRINCIPAUX = 4;
  plusOuvert = false;
  private router = inject(Router);
  private readonly url = signal(this.router.url);
  private readonly contenu = viewChild<ElementRef<HTMLElement>>('contenu');
  /** « Plus » s'allume quand l'écran affiché est l'un de ceux qu'il range. */
  secondaireActif(): boolean {
    const chemin = this.url().split('?')[0];
    return this.onglets.slice(this.NB_PRINCIPAUX).some(o => chemin.startsWith('/pilotage/' + o.lien));
  }
  constructor() {
    // La page défile dans sa propre zone : chaque écran s'ouvre en haut, comme une page neuve.
    this.router.events.pipe(filter((e): e is NavigationEnd => e instanceof NavigationEnd), takeUntilDestroyed())
      .subscribe(e => {
        const avant = this.url().split('?')[0];
        this.url.set(e.urlAfterRedirects);
        if (avant !== e.urlAfterRedirects.split('?')[0]) this.contenu()?.nativeElement.scrollTo?.({ top: 0 });
      });
  }
  private minuterieTerrain?: ReturnType<typeof setInterval>;
  private marque = toSignal(this.branding.branding$);
  nom(): string { return this.marque()?.nom_affichage ?? 'Assista-Crise'; }
  logo(): string { return this.marque()?.logo_url ?? '/logo.png'; }
  enFormation(): boolean { return this.auth.getEnvironment() === 'DEMO'; }

  ngOnInit(): void {
    this.pilotage.chargerCrises()
      .then(() => this.pilotage.rafraichirTerrain())
      .catch(e => this.erreurCrises.set('Crises indisponibles. ' + this.pilotage.motif(e)));
    // Le terrain en direct : l'onglet affiche le nombre d'alertes non prises en compte. Onglet
    // caché, rien (30/11/2026 : une relève toutes les 30 s par poste oublié ouvert) ; au retour
    // à l'écran, relève immédiate.
    this.minuterieTerrain = setInterval(() => { if (!document.hidden) this.pilotage.rafraichirTerrain(); }, 30_000);
    document.addEventListener('visibilitychange', this.auRetour);
    // La sonnette (30/11/2026) : les messages des équipes dont on est arrivent aussitôt.
    this.sonnette.demarrer();
    if (pontPoste()) { pontPoste()?.presente?.(); this.releverRadio(); this.minuterieRadio = setInterval(() => this.releverRadio(), 5_000); }
  }

  private auRetour = (): void => { if (!document.hidden) this.pilotage.rafraichirTerrain(); };

  /** L'administration saura proposer le retour au poste. */
  versAdministration(): void {
    try { sessionStorage.setItem(RETOUR_PILOTAGE, '1'); } catch { /* stockage refusé */ }
  }

  ngOnDestroy(): void {
    document.removeEventListener('visibilitychange', this.auRetour);
    if (this.minuterieTerrain) clearInterval(this.minuterieTerrain);
    clearInterval(this.minuterieHorloge);
    if (this.minuterieRadio) clearInterval(this.minuterieRadio);
  }

  choisir(evenement: Event): void {
    this.pilotage.choisir((evenement.target as HTMLSelectElement).value || null);
    this.pilotage.rafraichirTerrain();
  }
}
