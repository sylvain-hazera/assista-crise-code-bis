import { Component, OnDestroy, OnInit } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { Subscription } from 'rxjs';

import { VeilleService } from '../../../../services/veille.service';
import { CumulsPluieCarte } from '../../../models/veille.model';
import { pollWhileVisible } from '../../../utils/polling.util';

/** Pour la commune de l'institution : ce qui est tombé (radar) et ce qui est attendu (Météo-France),
 * côte à côte (01/01/2027). Rien ne s'affiche sans commune. */
@Component({
  selector: 'app-cumuls-ici',
  standalone: true,
  imports: [DatePipe, DecimalPipe],
  template: `
    @if (cumuls?.ici; as ici) {
      <h3>Pluie tombée et attendue @if (ici.commune) { <small>{{ ici.commune }}</small> }</h3>
      <div class="colonnes">
        <div>
          <h4>Tombée <small>selon le radar</small></h4>
          @if (ici.tombe; as t) {
            <dl>
              @for (f of FENETRES; track f) { <div><dt>en {{ f.replace('h', ' h') }}</dt><dd>{{ t.mm[f] | number:'1.0-1' }} mm</dd></div> }
            </dl>
            <small>Jusqu'à {{ t.heure | date:'HH:mm' }}.
              @if (incomplet) { Cumul sur 24 h incomplet : il manque des images du radar. }</small>
          } @else { <p>Indisponible : le radar ne voit pas {{ ici.commune || 'ce lieu' }} ou ne répond plus.</p> }
        </div>
        <div class="attendue">
          <h4>Attendue <small>prévision Météo-France</small></h4>
          @if (ici.attendu.length) {
            <dl>
              @for (a of ici.attendu; track a.heures) {
                <div><dt>d'ici {{ a.fin | date:'EEE HH:mm' }} <small>({{ a.heures }} h)</small></dt>
                  <dd>{{ a.mm | number:format(a.mm) }} mm
                    @if (a.max_autour_mm >= a.mm + 5) { <small>jusqu'à {{ a.max_autour_mm | number:format(a.max_autour_mm) }} à moins de 10 km</small> }</dd></div>
              }
            </dl>
            <small>Compté depuis {{ ici.attendu[0].debut | date:'HH:mm' }}, calcul de {{ cumuls!.attendu.calcul | date:'HH:mm' }}.</small>
          } @else { <p>Indisponible pour {{ ici.commune || 'ce lieu' }} en ce moment.</p> }
        </div>
      </div>
      @if (ici.total; as t) {
        <p class="total"><strong>Total de l'épisode : {{ t.mm }} mm</strong>
          <small>{{ t.tombe_mm }} mm tombés en 24 h jusqu'à {{ t.debut | date:'HH:mm' }}, {{ t.attendu_mm }} mm attendus d'ici {{ t.fin | date:'EEE HH:mm' }}</small></p>
      }
    }
  `,
  styles: [`
    h3 { margin: 0 0 8px; font-size: 1rem; }
    h4 { margin: 0 0 6px; font-size: .85rem; }
    small { font-weight: 400; color: var(--ac-text-muted, #6b7280); }
    .colonnes { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; }
    .attendue h4 { color: var(--ac-amber-text, #92400e); }
    dl { margin: 0 0 4px; }
    dl div { display: flex; justify-content: space-between; gap: 12px; padding: 3px 0; border-bottom: 1px solid var(--ac-border, #e5e7eb); font-size: .85rem; }
    dd { margin: 0; text-align: right; font-weight: 600; font-variant-numeric: tabular-nums; }
    dd small { display: block; }
    p { margin: 0; font-size: .85rem; }
    .total { margin-top: 10px; }
    .total small { display: block; }
  `],
})
export class CumulsIciComponent implements OnInit, OnDestroy {
  readonly FENETRES = ['1h', '3h', '24h'] as const;
  cumuls: CumulsPluieCarte | null = null;
  private suivi?: Subscription;

  constructor(private service: VeilleService) {}

  ngOnInit(): void {
    this.suivi = pollWhileVisible(() => this.service.cumulsPluie(), 300_000, { surErreur: () => { this.cumuls = null; } })
      .subscribe({ next: (cumuls) => { this.cumuls = cumuls; } });
  }

  ngOnDestroy(): void { this.suivi?.unsubscribe(); }

  /** Le dixième ne compte que pour les petites pluies : 0,4 mm n'est pas 0. */
  format(mm: number): string { return mm < 10 ? '1.0-1' : '1.0-0'; }

  get incomplet(): boolean {
    const t = this.cumuls?.tombe;
    return !!t && (t.images['24h'] ?? 0) < t.attendues['24h'] * 0.95;
  }
}
