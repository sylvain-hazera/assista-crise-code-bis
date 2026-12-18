import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RadioAlerte } from '../../services/alertes-automatiques.service';

/** Une liste ordonnée de passerelles à composer : ajouter, monter, descendre, retirer (18/12/2026).
 * La première émet ; si personne ne l'entend dans la minute, la suivante réémet. */
@Component({
  selector: 'app-chaine-passerelles',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="chaine">
      <ol>
        @for (id of liste; track id; let i = $index; let premier = $first; let dernier = $last) {
          <li>
            <span class="rang">{{ i + 1 }}</span>
            <span class="nom">{{ nom(id) }}</span>
            @if (radio(id); as r) {
              <span class="etat" [attr.data-etat]="r.etat">{{ r.etat === 'CONNECTE' ? 'connectée' : 'hors ligne' }}</span>
              @if (r.institution) { <span class="qui">{{ r.institution }}</span> }
            }
            <span class="outils">
              <button type="button" class="icone" [disabled]="premier" (click)="monter(i)"
                      [attr.aria-label]="'Monter ' + nom(id)">↑</button>
              <button type="button" class="icone" [disabled]="dernier" (click)="descendre(i)"
                      [attr.aria-label]="'Descendre ' + nom(id)">↓</button>
              <button type="button" class="icone" (click)="retirer(i)" [attr.aria-label]="'Retirer ' + nom(id)">✕</button>
            </span>
          </li>
        } @empty {
          <li class="vide">{{ vide }}</li>
        }
      </ol>
      <div class="ajout">
        <select [(ngModel)]="ajout" [attr.aria-label]="'Ajouter une passerelle'">
          <option value="">Ajouter une passerelle…</option>
          @for (r of disponibles(); track r.id) {
            <option [value]="r.id">{{ r.nom }}{{ r.institution ? ' (' + r.institution + ')' : '' }}{{ r.etat === 'CONNECTE' ? '' : ' (hors ligne)' }}</option>
          }
        </select>
        <button type="button" class="btn-petit" [disabled]="!ajout" (click)="ajouter()">Ajouter</button>
      </div>
      <div class="actions">
        <button type="button" class="btn-petit" [disabled]="occupe || !modifiee()" (click)="enregistrer.emit(liste)">Enregistrer l'ordre</button>
        @if (libelleEffacer) {
          <button type="button" class="lien" [disabled]="occupe" (click)="enregistrer.emit([])">{{ libelleEffacer }}</button>
        }
        <button type="button" class="lien" (click)="fermer.emit()">Fermer</button>
      </div>
    </div>
  `,
  styles: [`
    .chaine { display: flex; flex-direction: column; gap: .4rem; padding: .5rem .6rem; border-radius: 6px;
      background: var(--ac-surface-2, #f3f4f6); }
    ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .25rem; }
    li { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; font-size: .88rem; }
    .rang { font-variant-numeric: tabular-nums; min-width: 1.2rem; color: var(--ac-text-muted, #6b7280); }
    .nom { font-weight: 600; }
    .etat { font-size: .76rem; color: #92400e; }
    .etat[data-etat="CONNECTE"] { color: #166534; }
    .qui { font-size: .76rem; color: var(--ac-text-muted, #6b7280); }
    .outils { margin-left: auto; display: inline-flex; gap: .2rem; }
    .icone { border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); border-radius: 4px;
      width: 1.7rem; height: 1.6rem; cursor: pointer; font: inherit; line-height: 1; }
    .icone:disabled { opacity: .35; cursor: default; }
    .vide { color: var(--ac-text-muted, #6b7280); }
    .ajout, .actions { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; }
    select { font: inherit; padding: .25rem; max-width: 100%; }
    .lien { border: 0; background: none; padding: 0; cursor: pointer; color: var(--ac-primary, #1d4ed8);
      font: inherit; font-size: .85rem; text-decoration: underline; }
  `],
})
export class ChainePasserellesComponent implements OnChanges {
  /** Les passerelles qu'on peut mettre. */
  @Input() choix: RadioAlerte[] = [];
  /** L'ordre enregistré (identifiants). */
  @Input() valeur: string[] = [];
  @Input() occupe = false;
  @Input() vide = 'Aucune passerelle : le réglage de la région s’applique.';
  /** Bouton pour tout effacer (ex. « Revenir au réglage de la région ») ; vide = pas de bouton. */
  @Input() libelleEffacer = '';
  @Output() enregistrer = new EventEmitter<string[]>();
  @Output() fermer = new EventEmitter<void>();

  liste: string[] = [];
  ajout = '';
  private recu: string | null = null;

  /** Repartir de l'ordre enregistré seulement s'il a changé : un parent qui recalcule la liste à
   * chaque rafraîchissement ne doit pas effacer la saisie en cours. */
  ngOnChanges(): void {
    const cle = (this.valeur || []).join(',');
    if (cle !== this.recu) {
      this.recu = cle;
      this.liste = [...(this.valeur || [])];
    }
  }

  radio(id: string): RadioAlerte | undefined {
    return this.choix.find(r => r.id === id);
  }

  nom(id: string): string {
    return this.radio(id)?.nom ?? 'Passerelle retirée';
  }

  disponibles(): RadioAlerte[] {
    return this.choix.filter(r => !this.liste.includes(r.id));
  }

  modifiee(): boolean {
    return this.liste.join(',') !== this.recu;
  }

  ajouter(): void {
    if (this.ajout && !this.liste.includes(this.ajout)) { this.liste = [...this.liste, this.ajout]; }
    this.ajout = '';
  }

  monter(i: number): void {
    if (i <= 0) { return; }
    const l = [...this.liste];
    [l[i - 1], l[i]] = [l[i], l[i - 1]];
    this.liste = l;
  }

  descendre(i: number): void {
    if (i >= this.liste.length - 1) { return; }
    this.monter(i + 1);
  }

  retirer(i: number): void {
    this.liste = this.liste.filter((_, j) => j !== i);
  }
}
