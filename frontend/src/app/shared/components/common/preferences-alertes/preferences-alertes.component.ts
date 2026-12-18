import { Component, OnInit, inject, signal } from '@angular/core';
import {
  AlertesAutomatiquesService, NiveauReception, PreferencesAlertes,
} from '../../../../services/alertes-automatiques.service';

type Canal = 'application' | 'courriel' | 'radio';

/** Ce que je reçois des alertes automatiques (orages, séismes, crues…), canal par canal :
 * tout, les exceptionnelles seulement, ou rien (18/12/2026). Le même bloc dans « Mon compte »,
 * sur /terrain et sur /pilotage ; l'application Android a son écran à elle. */
@Component({
  selector: 'app-preferences-alertes',
  standalone: true,
  template: `
    <section class="preferences-alertes" aria-labelledby="titre-preferences-alertes">
      <h2 id="titre-preferences-alertes">Alertes automatiques : ce que je reçois</h2>
      <p class="aide">Orages, séismes, crues… envoyées par votre structure. Une alerte exceptionnelle passe toujours en tête.</p>
      @if (preferences(); as p) {
        @for (c of canaux; track c.code) {
          <fieldset [attr.data-canal]="c.code">
            <legend>{{ c.libelle }}</legend>
            <div class="choix">
              @for (n of niveaux; track n.valeur) {
                <label [class.choisi]="p[c.code] === n.valeur">
                  <input type="radio" [name]="'pref-' + c.code" [value]="n.valeur" [checked]="p[c.code] === n.valeur"
                         [disabled]="enCours() === c.code" (change)="choisir(c.code, n.valeur)">
                  {{ n.libelle }}
                </label>
              }
            </div>
          </fieldset>
        }
        @if (enregistre()) { <p class="ok" role="status">Enregistré.</p> }
      } @else if (erreur()) {
        <p class="erreur" role="alert">{{ erreur() }}</p>
      } @else {
        <p class="aide">Chargement…</p>
      }
      @if (erreur() && preferences()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    </section>
  `,
  styles: [`
    .preferences-alertes { display: flex; flex-direction: column; gap: 10px; padding: 12px 14px; border-radius: 12px;
      background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb); margin-top: 16px; }
    h2 { font-size: 1rem; margin: 0; }
    .aide { margin: 0; font-size: .85rem; color: var(--ac-text-muted, #6b7280); }
    fieldset { border: 0; margin: 0; padding: 0; }
    legend { font-weight: 600; font-size: .9rem; padding: 0; margin-bottom: 4px; }
    .choix { display: flex; flex-wrap: wrap; gap: 6px; }
    .choix label { display: inline-flex; align-items: center; gap: 6px; min-height: 40px; padding: 6px 12px;
      border-radius: 999px; border: 1px solid var(--ac-border, #d1d5db); cursor: pointer; font-size: .9rem; }
    .choix label.choisi { border-color: var(--brand-primary, #2563eb); background: var(--ac-blue-bg, #dbeafe);
      color: var(--ac-blue-text, #1e40af); font-weight: 600; }
    .choix input { margin: 0; }
    .choix label:focus-within { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    .ok { margin: 0; color: #166534; font-size: .85rem; }
    .erreur { margin: 0; color: #991b1b; font-size: .85rem; }
  `],
})
export class PreferencesAlertesComponent implements OnInit {
  private service = inject(AlertesAutomatiquesService);

  readonly canaux: { code: Canal; libelle: string }[] = [
    { code: 'application', libelle: 'Notifications (site et applications)' },
    { code: 'courriel', libelle: 'Courriel' },
    { code: 'radio', libelle: 'Message radio sur ma radio' },
  ];
  readonly niveaux: { valeur: NiveauReception; libelle: string }[] = [
    { valeur: 'TOUT', libelle: 'Toutes' },
    { valeur: 'EXCEPTIONNEL', libelle: 'Exceptionnelles seulement' },
    { valeur: 'RIEN', libelle: 'Aucune' },
  ];

  preferences = signal<PreferencesAlertes | null>(null);
  enCours = signal<Canal | null>(null);
  enregistre = signal(false);
  erreur = signal<string | null>(null);

  ngOnInit(): void {
    this.service.mesPreferences().subscribe({
      next: (p) => this.preferences.set(p),
      error: () => this.erreur.set('Vos choix sont illisibles pour le moment.'),
    });
  }

  choisir(canal: Canal, niveau: NiveauReception): void {
    this.enCours.set(canal);
    this.enregistre.set(false);
    this.erreur.set(null);
    this.service.reglerMesPreferences({ [canal]: niveau }).subscribe({
      next: (p) => { this.preferences.set(p); this.enCours.set(null); this.enregistre.set(true); },
      error: () => { this.enCours.set(null); this.erreur.set('Choix non enregistré, réessayez.'); },
    });
  }
}
