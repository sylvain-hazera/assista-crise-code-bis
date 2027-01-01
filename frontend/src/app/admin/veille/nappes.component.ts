import { Component, Input, OnChanges, OnDestroy } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { Subscription } from 'rxjs';

import { EmpriseVeille, VeilleService } from '../../services/veille.service';
import { Nappes, OuvrageNappe, variationEau } from '../../shared/models/veille.model';

/** Le niveau des nappes souterraines (01/01/2027). Replié au départ : une mesure par jour, à
 * consulter et non à surveiller. */
@Component({
  selector: 'app-nappes',
  standalone: true,
  imports: [DatePipe, DecimalPipe],
  template: `
    <button type="button" class="ouvrir" [attr.aria-expanded]="ouvert" (click)="basculer()">
      <span class="material-icons" aria-hidden="true">{{ ouvert ? 'expand_less' : 'expand_more' }}</span> Niveau des nappes souterraines
    </button>
    @if (ouvert) {
      @if (erreur) { <p role="alert">Le niveau des nappes ne se charge pas. Refermez puis rouvrez pour réessayer.</p> }
      @else if (!nappes) { <p class="note">Chargement…</p> }
      @else {
        @if (nappes.perime) { <p class="attention">Relevé ancien : ces niveaux ne sont plus actuels.</p> }
        @if (!nappes.resultats.length) { <p>Aucun ouvrage n'a transmis de mesure récente ici.</p> }
        @else {
          <div class="defilement">
            <table>
              <thead><tr><th>Commune</th><th>Eau à</th><th>En 24 h</th><th>En 7 jours</th><th>Mesure</th></tr></thead>
              <tbody>
                @for (o of visibles; track o.code) {
                  <tr>
                    <td>{{ o.commune || o.code }}@if (o.nom && o.nom !== o.commune) { <small> {{ o.nom }}</small> }
                      @if (o.nappe_profonde) { <small class="profonde">nappe profonde ({{ o.profondeur_ouvrage_m | number:'1.0-0' }} m)</small> }</td>
                    <td>{{ profondeur(o) }}</td>
                    <td>{{ variationEau(o.montee_24h_cm) || '—' }}</td>
                    <td>{{ variationEau(o.montee_7j_cm) || '—' }}</td>
                    <td>{{ o.mesure_le | date:'dd/MM HH:mm' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          @if (nappes.resultats.length > PREMIERS) {
            <button type="button" (click)="tous = !tous">{{ tous ? 'Réduire' : 'Afficher les ' + nappes.resultats.length + ' ouvrages' }}</button>
          }
        }
        <p class="note">
          Source : {{ nappes.source }}@if (nappes.releve_le) {, relevé le {{ nappes.releve_le | date:'dd/MM à HH:mm' }}}. Mesures brutes,
          transmises environ une fois par jour. Les nappes les plus proches de la surface sont en tête : ce sont elles qui peuvent
          remonter dans les caves et les points bas. Une nappe profonde varie surtout avec les pompages.
        </p>
      }
    }
  `,
  styles: [`
    :host { display: block; margin-top: 14px; }
    button { font: inherit; font-size: .9rem; cursor: pointer; padding: 6px 12px; border-radius: 6px; color: var(--ac-text, #111827);
             border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); }
    .ouvrir { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; }
    .defilement { overflow-x: auto; margin: 10px 0; }
    table { border-collapse: collapse; font-size: .88rem; width: 100%; max-width: 760px; color: var(--ac-text, #111827); }
    th, td { padding: 4px 8px; text-align: right; border-bottom: 1px solid var(--ac-border, #f1f5f9); font-variant-numeric: tabular-nums; }
    th:first-child, td:first-child { text-align: left; }
    th { font-size: .75rem; text-transform: uppercase; letter-spacing: .04em; color: var(--ac-text-muted, #4b5563); }
    small, .note { color: var(--ac-text-muted, #4b5563); }
    .profonde { display: block; }
    .note { font-size: .85rem; line-height: 1.5; }
    .attention { color: var(--ac-amber-text, #92400e); }
  `],
})
export class NappesComponent implements OnChanges, OnDestroy {
  @Input({ required: true }) emprise!: EmpriseVeille;
  readonly PREMIERS = 12;
  readonly variationEau = variationEau;
  ouvert = false;
  tous = false;
  erreur = false;
  nappes: Nappes | null = null;
  private lecture?: Subscription;

  constructor(private service: VeilleService) {}

  ngOnChanges(): void { if (this.ouvert) this.lire(); }
  ngOnDestroy(): void { this.lecture?.unsubscribe(); }

  basculer(): void {
    this.ouvert = !this.ouvert;
    if (this.ouvert) this.lire();
  }

  private lire(): void {
    this.lecture?.unsubscribe();
    this.nappes = null;
    this.erreur = false;
    this.lecture = this.service.nappes(this.emprise).subscribe({
      next: (n) => { this.nappes = n; }, error: () => { this.erreur = true; } });
  }

  get visibles(): OuvrageNappe[] {
    const r = this.nappes?.resultats ?? [];
    return this.tous ? r : r.slice(0, this.PREMIERS);
  }

  /** « 1,35 m de profondeur » ; au-dessus du repère, l'eau jaillirait. */
  profondeur(o: OuvrageNappe): string {
    const m = Math.abs(o.profondeur_m).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return o.profondeur_m < 0 ? `${m} m au-dessus du repère` : `${m} m de profondeur`;
  }
}
