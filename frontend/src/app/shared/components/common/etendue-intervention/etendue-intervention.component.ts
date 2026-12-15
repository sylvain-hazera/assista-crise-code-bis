import { Component, Input, OnChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../../environments/environment';

export interface EtendueIntervention {
  institution: string;
  nom: string;
  echelon: string;
  rayon_km: number | null;
  rayon_min_km: number;
  rayon_max_km: number;
  echelons: { code: string; libelle: string; territoire: string }[];
  modifiable: boolean;
  concernee: boolean;
}

/**
 * Jusqu'où une association intervient (26/11/2026), avec le rayon en kilomètres autour du siège
 * (15/12/2026). Rangé dans « Mon association › Membres » : il était caché dans la page Bénévolat.
 * Son bureau le change ; l'administrateur aussi.
 */
@Component({
  selector: 'app-etendue-intervention',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    @if (etendue?.concernee) {
      <section class="etendue">
        <h2>Jusqu'où l'association intervient</h2>
        <p class="note">Les communes et autorités de cette étendue peuvent solliciter {{ etendue!.nom }}, et
          l'association peut leur proposer son intervention. Par défaut, elle s'en tient à la commune de son siège.</p>
        <div class="echelons" role="radiogroup" aria-label="Étendue d'intervention">
          @for (e of etendue!.echelons; track e.code) {
            <label class="echelon">
              <input type="radio" name="echelon-intervention" [value]="e.code" [checked]="choix === e.code"
                     [disabled]="!etendue!.modifiable" (change)="choisir(e.code)">
              <span><strong>{{ e.libelle }}</strong>@if (e.territoire && e.code !== 'NATIONAL' && e.code !== 'RAYON') { : {{ e.territoire }} }</span>
            </label>
            @if (e.code === 'RAYON' && choix === 'RAYON') {
              <div class="rayon">
                <label>Rayon
                  <input type="number" [min]="etendue!.rayon_min_km" [max]="etendue!.rayon_max_km" step="1"
                         [(ngModel)]="rayonKm" [disabled]="!etendue!.modifiable" aria-label="Rayon en kilomètres"> km
                </label>
                <span class="hint">compté depuis le centre de la commune du siège ; une commune est dedans si son centre l'est.</span>
                @if (etendue!.modifiable) {
                  <button type="button" class="btn-primary sm" (click)="enregistrer()">Enregistrer le rayon</button>
                }
              </div>
            }
          }
        </div>
        @if (!etendue!.modifiable) {
          <p class="note">Seul le bureau de l'association peut changer cette étendue.</p>
        }
        @if (message) { <p class="ok" role="status">{{ message }}</p> }
        @if (erreur) { <p class="err" role="alert">{{ erreur }}</p> }
      </section>
    }
  `,
  styles: [`
    .etendue { display: flex; flex-direction: column; gap: .4rem; margin: .5rem 0 1rem; }
    .etendue h2 { margin: 0; font-size: 1.05rem; }
    .note { margin: 0; color: var(--text-muted, #5b6472); font-size: .9rem; }
    .echelons { display: flex; flex-direction: column; gap: .3rem; }
    .echelon { display: flex; align-items: center; gap: .5rem; }
    .rayon { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; margin: 0 0 .3rem 1.6rem; }
    .rayon input { width: 5.5rem; margin: 0 .3rem; }
    .hint { font-size: .82rem; color: var(--text-muted, #5b6472); }
    .ok { color: #1f7a3d; margin: 0; }
    .err { color: #b42318; margin: 0; }
  `],
})
export class EtendueInterventionComponent implements OnChanges {
  @Input() institution: string | null | undefined = null;

  etendue: EtendueIntervention | null = null;
  choix = '';
  rayonKm: number | null = null;
  message = '';
  erreur = '';

  constructor(private http: HttpClient) {}

  private get url(): string {
    return `${environment.apiUrl}/associations/${this.institution}/echelon/`;
  }

  ngOnChanges(): void {
    this.etendue = null;
    this.message = this.erreur = '';
    if (!this.institution) return;
    this.http.get<EtendueIntervention>(this.url).subscribe({
      next: (e) => this.appliquer(e),
      error: () => this.etendue = null,
    });
  }

  private appliquer(e: EtendueIntervention): void {
    this.etendue = e;
    this.choix = e.echelon;
    this.rayonKm = e.rayon_km;
  }

  /** Un échelon fixe s'enregistre tout de suite ; le rayon attend sa distance. */
  choisir(code: string): void {
    this.choix = code;
    this.message = this.erreur = '';
    if (code === 'RAYON') {
      if (this.rayonKm) this.enregistrer();
      return;
    }
    this.envoyer({ echelon: code });
  }

  enregistrer(): void {
    const min = this.etendue?.rayon_min_km ?? 1;
    const max = this.etendue?.rayon_max_km ?? 500;
    const r = Number(this.rayonKm);
    if (!Number.isInteger(r) || r < min || r > max) {
      this.erreur = `Indiquez un rayon entier entre ${min} et ${max} km.`;
      return;
    }
    this.envoyer({ echelon: 'RAYON', rayon_km: r });
  }

  private envoyer(corps: { echelon: string; rayon_km?: number }): void {
    this.http.put<EtendueIntervention>(this.url, corps).subscribe({
      next: (e) => { this.appliquer(e); this.message = 'Étendue d\'intervention enregistrée.'; },
      error: (err) => {
        this.erreur = err?.error?.detail || 'L\'étendue n\'a pas pu être changée.';
        this.choix = this.etendue?.echelon ?? '';
      },
    });
  }
}
