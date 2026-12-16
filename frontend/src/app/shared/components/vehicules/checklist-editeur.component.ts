import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { Checklist, DispositifService, ModeleVehicule, PointChecklist, TypePoint } from '../../../services/dispositif.service';

/**
 * La liste de vérification d'un modèle de véhicule (16/12/2026). Enregistrer crée une nouvelle
 * version : les contrôles déjà faits gardent la leur. Un point peut être lié à un article du
 * stock, avec la quantité attendue à bord (la dotation).
 */
@Component({
  selector: 'app-checklist-editeur',
  standalone: true,
  imports: [FormsModule, DatePipe],
  template: `
    <div class="editeur">
      <h4>Liste de vérification — {{ modele.nom }}
        @if (checklist?.version) { <small>version {{ checklist?.version }} en vigueur</small> }</h4>
      @if (!points.length) {
        <p class="aide">Aucun point. Exemple : Cabine › Gilets haute visibilité (présence), Cellule › Brancard (état, bloquant),
          Sac PS › Compresses (quantité 10), Kilométrage.</p>
      }
      @for (p of points; track $index; let i = $index) {
        <div class="point">
          <input [(ngModel)]="p.section" [name]="'sec' + i" placeholder="Section (Cabine…)" aria-label="Section" class="section">
          <input [(ngModel)]="p.libelle" [name]="'lib' + i" placeholder="Ce qu'on vérifie" aria-label="Point à vérifier" class="libelle">
          <select [(ngModel)]="p.type" [name]="'typ' + i" aria-label="Type de point">
            <option value="PRESENCE">Présence</option>
            <option value="ETAT">État</option>
            <option value="QUANTITE">Quantité</option>
            <option value="KILOMETRAGE">Kilométrage</option>
            <option value="SCELLE">Scellé (n° relevé)</option>
            <option value="PEREMPTION">Péremption (date relevée)</option>
          </select>
          @if (p.type === 'QUANTITE') {
            <input type="number" min="1" [(ngModel)]="p.quantite_attendue" [name]="'qte' + i" placeholder="Attendu" aria-label="Quantité attendue" class="nb">
          }
          @if (p.type === 'QUANTITE' || p.type === 'PRESENCE') {
            <select [(ngModel)]="p.article" [name]="'art' + i" aria-label="Article du stock">
              <option [ngValue]="null">— sans lien au stock —</option>
              @for (a of checklist?.articles ?? []; track a.id) { <option [ngValue]="a.id">{{ a.designation }}</option> }
            </select>
          }
          <label class="case"><input type="checkbox" [(ngModel)]="p.bloquant" [name]="'blq' + i"> Bloquant</label>
          <span class="ordre">
            <button type="button" (click)="deplacer(i, -1)" [disabled]="i === 0" aria-label="Monter">↑</button>
            <button type="button" (click)="deplacer(i, 1)" [disabled]="i === points.length - 1" aria-label="Descendre">↓</button>
            <button type="button" (click)="points.splice(i, 1)" aria-label="Supprimer le point">×</button>
          </span>
        </div>
      }
      <div class="actions">
        <button type="button" class="btn-link sm" (click)="ajouter()">+ un point</button>
        <button type="button" class="btn-primary sm" [disabled]="enCours || !pret" (click)="enregistrer()">
          Enregistrer (nouvelle version)</button>
        <button type="button" class="btn-secondary sm" (click)="ferme.emit()">Fermer</button>
      </div>
      @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
      @if (sectionsConnues.length) {
        <div class="rangements">
          <strong>Photos de rangement</strong> <small>(montrées pendant le contrôle, une par section)</small>
          @for (sec of sectionsConnues; track sec) {
            <div class="rangement">
              <span>{{ sec }}</span>
              @if (rangements[sec]) { <a [href]="rangements[sec]" target="_blank" rel="noopener">voir</a>
                <button type="button" class="btn-link sm" (click)="retirerRangement(sec)">retirer</button> }
              <label class="btn-link sm"><input type="file" accept="image/*" hidden (change)="envoyerRangement(sec, $event)">
                {{ rangements[sec] ? 'remplacer' : 'ajouter une photo' }}</label>
            </div>
          }
        </div>
      }
      @if ((checklist?.versions?.length ?? 0) > 1) {
        <details><summary>Versions précédentes</summary>
          <ul>@for (v of checklist?.versions ?? []; track v.version) {
            <li>v{{ v.version }} · {{ v.date | date:'dd/MM/yyyy' }}@if (v.par) { · {{ v.par }} } · {{ v.controles }} contrôle(s)
              @if (v.actif) { · en vigueur }</li>
          }</ul>
        </details>
      }
    </div>
  `,
  styles: [`
    .editeur { display: flex; flex-direction: column; gap: .45rem; margin-top: .5rem; padding: .7rem .8rem;
      border: 1px solid var(--ac-primary, #1d4ed8); border-radius: 8px; }
    h4 { margin: 0; small { font-weight: 400; color: var(--ac-text-muted, #5b6275); } }
    .aide { margin: 0; font-size: .85rem; color: var(--ac-text-muted, #5b6275); }
    .point { display: flex; flex-wrap: wrap; gap: .35rem; align-items: center; padding-bottom: .35rem;
      border-bottom: 1px solid var(--ac-border, #e2e6ee);
      input, select { font: inherit; padding: .3rem; min-width: 0; }
      .section { flex: 0 1 8rem; } .libelle { flex: 1 1 12rem; } .nb { width: 5rem; } }
    .case { display: inline-flex; align-items: center; gap: .25rem; font-size: .85rem; }
    .ordre button { border: 1px solid var(--ac-border, #d6dae3); background: none; border-radius: 4px; cursor: pointer;
      font: inherit; padding: 0 .4rem; color: inherit; }
    .actions { display: flex; gap: .4rem; flex-wrap: wrap; }
    .erreur { color: var(--ac-danger, #b42318); margin: 0; }
    details { font-size: .85rem; }
    .rangements { display: flex; flex-direction: column; gap: .2rem; font-size: .88rem;
      small { color: var(--ac-text-muted, #5b6275); } }
    .rangement { display: flex; gap: .5rem; align-items: center; label { cursor: pointer; } }
  `],
})
export class ChecklistEditeurComponent implements OnChanges {
  @Input({ required: true }) modele!: ModeleVehicule;
  @Output() ferme = new EventEmitter<void>();
  @Output() enregistre = new EventEmitter<number>();

  checklist: Checklist | null = null;
  rangements: Record<string, string> = {};
  points: PointChecklist[] = [];
  enCours = false;
  erreur = '';

  constructor(private service: DispositifService) {}

  ngOnChanges(): void {
    this.service.checklist(this.modele.id).subscribe({
      next: c => { this.checklist = c; this.points = c.points.map(p => ({ ...p })); },
      error: err => this.erreur = err?.error?.error || 'Liste illisible.',
    });
    this.service.rangements(this.modele.id).subscribe({ next: r => this.rangements = r, error: () => this.rangements = {} });
  }

  get sectionsConnues(): string[] {
    return [...new Set(this.points.map(p => p.section.trim()).filter(Boolean))];
  }

  envoyerRangement(section: string, evenement: Event): void {
    const photo = (evenement.target as HTMLInputElement).files?.[0];
    if (!photo) { return; }
    this.service.envoyerRangement(this.modele.id, section, photo).subscribe({
      next: r => this.rangements = r,
      error: err => this.erreur = err?.error?.error || 'Photo refusée.',
    });
  }

  retirerRangement(section: string): void {
    this.service.retirerRangement(this.modele.id, section).subscribe({ next: r => this.rangements = r });
  }

  get pret(): boolean {
    return this.points.length > 0 && this.points.every(p => p.libelle.trim()
      && (p.type !== 'QUANTITE' || (p.quantite_attendue ?? 0) > 0));
  }

  ajouter(): void {
    const section = this.points.at(-1)?.section ?? '';
    this.points.push({ section, libelle: '', type: 'PRESENCE' as TypePoint, article: null, quantite_attendue: null, bloquant: false });
  }

  deplacer(i: number, sens: number): void {
    const [p] = this.points.splice(i, 1);
    this.points.splice(i + sens, 0, p);
  }

  enregistrer(): void {
    this.enCours = true;
    this.erreur = '';
    this.service.enregistrerChecklist(this.modele.id, this.points).subscribe({
      next: c => { this.enCours = false; this.checklist = c; this.points = c.points.map(p => ({ ...p })); this.enregistre.emit(c.version ?? 0); },
      error: err => { this.enCours = false; this.erreur = err?.error?.error || 'Enregistrement impossible.'; },
    });
  }
}
