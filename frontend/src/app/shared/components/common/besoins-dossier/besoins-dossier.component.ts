import { Component, EventEmitter, Input, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';

import { BESOINS_COURANTS, BesoinsMoyensService, SaisieBesoin, saisieVide } from '../../../../services/besoins-moyens.service';
import { BesoinMoyens, Dossier } from '../../../models/dossier.model';
import { messageErreurServeur } from '../../../utils/message-erreur';

/**
 * Ce qui manque à un dossier (01/01/2027) : la liste, et « Il manque quelque chose » pour
 * l'équipe sur place. Le dossier attend alors, et le besoin apparaît dans la cellule de crise.
 * `envoyer` remplace l'envoi direct là où la saisie doit pouvoir attendre le réseau (/terrain).
 */
@Component({
  selector: 'app-besoins-dossier',
  standalone: true,
  imports: [FormsModule],
  template: `
    @if (dossier.besoins_moyens?.length) {
      <ul class="besoins">
        @for (b of dossier.besoins_moyens; track b.id) {
          <li [attr.data-statut]="b.statut">
            <span class="quoi"><strong>{{ b.etiquette }}</strong>
              @if (b.genre === 'MATERIEL') { × {{ b.quantite }} }
              @if (b.urgent) { <span class="urgent">Urgent</span> }
              @if (b.precision) { <span class="discret">{{ b.precision }}</span> }</span>
            <span class="etat">{{ b.statut_libelle }}</span>
            @if (peutDeclarer && (b.statut === 'DEMANDE' || b.statut === 'RESERVE')) {
              <button type="button" class="lien" [disabled]="enCours()" (click)="annuler(b)">Plus nécessaire</button>
            }
          </li>
        }
      </ul>
    }
    @if (peutDeclarer && !clos) {
      @if (!ouvert()) {
        <button type="button" class="ouvrir" (click)="ouvrir()">
          <span class="material-icons" aria-hidden="true">add_box</span> Il manque quelque chose
        </button>
      } @else {
        <form class="saisie" (ngSubmit)="envoyerSaisie()">
          <p class="vital" role="note">Une vie est en danger ? Appelez le 18 ou le 112, sans attendre de matériel.</p>
          <div class="genre" role="group" aria-label="Ce qui manque">
            <button type="button" [attr.aria-pressed]="saisie.genre === 'MATERIEL'" (click)="saisie.genre = 'MATERIEL'">Du matériel</button>
            <button type="button" [attr.aria-pressed]="saisie.genre === 'RENFORT'" (click)="saisie.genre = 'RENFORT'">Un renfort</button>
          </div>
          <div class="courants">
            @for (c of courants[saisie.genre]; track c) {
              <button type="button" [attr.aria-pressed]="saisie.libelle === c" (click)="saisie.libelle = c">{{ c }}</button>
            }
          </div>
          <label>Quoi <input name="libelle" type="text" maxlength="80" required [(ngModel)]="saisie.libelle"></label>
          @if (saisie.genre === 'MATERIEL') {
            <label>Combien <input name="quantite" type="number" inputmode="numeric" min="1" max="100000" required [(ngModel)]="saisie.quantite"></label>
          }
          <label>Précision (facultatif) <input name="precision" type="text" maxlength="500" [(ngModel)]="saisie.precision"></label>
          <label class="case"><input name="urgent" type="checkbox" [(ngModel)]="saisie.urgent"> Urgent</label>
          <p class="discret">Le dossier passe en attente de moyens. La cellule de crise cherche, puis confie la suite à une équipe.</p>
          <div class="gestes">
            <button type="submit" class="principal" [disabled]="enCours() || !complet">{{ enCours() ? 'Envoi…' : 'Déclarer le besoin' }}</button>
            <button type="button" (click)="ouvert.set(false)">Annuler</button>
          </div>
        </form>
      }
    }
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
  `,
  styles: [`
    :host { display: block; margin: 8px 0; }
    .besoins { list-style: none; margin: 0 0 8px; padding: 0; }
    .besoins li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; padding: 8px 0; border-top: 1px solid var(--ac-border, #e5e7eb); }
    .quoi { flex: 1 1 180px; }
    .etat { font-size: .78rem; padding: 2px 8px; border-radius: 999px; background: var(--ac-amber-bg, #fef3c7); color: var(--ac-amber-text, #92400e); }
    li[data-statut=RESERVE] .etat { background: var(--ac-blue-bg, #dbeafe); color: var(--ac-blue-text, #1e40af); }
    li[data-statut=SERVI] .etat { background: var(--ac-green-bg, #dcfce7); color: var(--ac-green-text, #166534); }
    .urgent, .erreur { color: var(--ac-red-text, #b91c1c); font-weight: 600; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .82rem; margin: 0; }
    button { min-height: 44px; padding: 8px 14px; border-radius: 10px; font: inherit; cursor: pointer; color: inherit;
             background: none; border: 1px solid var(--ac-border, #d1d5db); }
    button:focus-visible, input:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    button:disabled { opacity: .55; cursor: default; }
    .ouvrir { display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%; font-weight: 600; }
    .lien { border: 0; padding: 4px; text-decoration: underline; font-size: .82rem; }
    .saisie { display: grid; gap: 10px; padding: 12px; border: 1px solid var(--ac-border, #e5e7eb); border-radius: 10px; }
    .vital { margin: 0; padding: 8px 10px; border-radius: 8px; background: var(--ac-red-bg, #fee2e2); color: var(--ac-red-text, #b91c1c); font-weight: 600; font-size: .85rem; }
    .genre, .courants, .gestes { display: flex; flex-wrap: wrap; gap: 8px; }
    .genre button { flex: 1; font-weight: 600; }
    .courants button { border-radius: 999px; }
    [aria-pressed=true], .principal { background: var(--brand-primary, #2563eb); border-color: var(--brand-primary, #2563eb); color: #fff; font-weight: 600; }
    label { display: grid; gap: 4px; font-size: .85rem; font-weight: 600; }
    label input:not([type=checkbox]) { min-height: 44px; padding: 8px 10px; font: inherit; font-size: 1rem; border-radius: 8px; width: 100%; box-sizing: border-box;
                                       border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: inherit; }
    .case { display: flex; align-items: center; gap: 8px; min-height: 44px; }
    .case input { width: 20px; height: 20px; }
  `],
})
export class BesoinsDossierComponent {
  @Input({ required: true }) dossier!: Dossier;
  @Input() peutDeclarer = false;
  @Input() envoyer?: (saisie: SaisieBesoin) => Promise<Dossier>;
  /** Le dossier tel qu'il est désormais. */
  @Output() change = new EventEmitter<Dossier>();

  private readonly service = inject(BesoinsMoyensService);
  readonly courants = BESOINS_COURANTS;
  readonly ouvert = signal(false);
  readonly enCours = signal(false);
  readonly erreur = signal('');
  saisie = saisieVide();

  get clos(): boolean { return ['RESOLU', 'CLOTURE'].includes(this.dossier.statut); }

  get complet(): boolean {
    const n = this.saisie.quantite;
    return !!this.saisie.libelle.trim() && (this.saisie.genre === 'RENFORT' || (Number.isInteger(n) && n >= 1 && n <= 100000));
  }

  ouvrir(): void { this.saisie = saisieVide(); this.erreur.set(''); this.ouvert.set(true); }

  async envoyerSaisie(): Promise<void> {
    if (!this.complet || this.enCours()) return;
    const saisie = { ...this.saisie, libelle: this.saisie.libelle.trim(), quantite: this.saisie.genre === 'RENFORT' ? 1 : this.saisie.quantite };
    await this.tenter(async () => {
      const dossier = await (this.envoyer ? this.envoyer(saisie) : firstValueFrom(this.service.declarer(this.dossier.id, saisie)));
      this.ouvert.set(false);
      this.change.emit(dossier);
    }, "Le besoin n'a pas été enregistré. Réessayez.");
  }

  async annuler(b: BesoinMoyens): Promise<void> {
    if (!confirm(`${b.libelle} : plus nécessaire ? Le matériel mis de côté redevient disponible.`)) return;
    await this.tenter(async () => {
      const r = await firstValueFrom(this.service.annuler(b.id));
      this.change.emit({ ...this.dossier, statut: r.dossier_statut,
        besoins_moyens: (this.dossier.besoins_moyens ?? []).filter(x => x.id !== b.id) });
    }, 'Ce geste demande du réseau. Réessayez quand il revient.');
  }

  private async tenter(geste: () => Promise<void>, defaut: string): Promise<void> {
    this.enCours.set(true);
    this.erreur.set('');
    try { await geste(); } catch (e) { this.erreur.set(messageErreurServeur(e, defaut)); }
    this.enCours.set(false);
  }
}
