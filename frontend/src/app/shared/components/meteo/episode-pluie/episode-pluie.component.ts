import { Component, Input, OnDestroy, OnInit } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';

import { VeilleService } from '../../../../services/veille.service';
import { DureeEpisode, EpisodePluie } from '../../../models/veille.model';
import { departementDe } from '../../../utils/departement';
import { pollWhileVisible } from '../../../utils/polling.util';

/** L'épisode pluvieux, commune par commune (01/01/2027) : ce qui est tombé (radar), ce qui est
 * attendu (Météo-France) et le total, sur autant d'heures passées que d'heures à venir. */
@Component({
  selector: 'app-episode-pluie',
  standalone: true,
  imports: [DatePipe, FormsModule],
  template: `
    @if (erreur) { <p role="alert">Le tableau de l'épisode ne se charge pas. Nouvel essai dans cinq minutes.</p> }
    @if (episode; as e) {
      <label>Département
        <select name="departement" [ngModel]="e.departement" (ngModelChange)="changer($event)">
          @if (!e.departement) { <option [ngValue]="null">Choisissez</option> }
          @for (d of e.departements; track d.code) { <option [ngValue]="d.code">{{ d.nom }} ({{ d.code }})</option> }
        </select>
      </label>
      @if (e.departement) {
        @if (!e.heure_radar) { <p class="attention">Pluie tombée indisponible : le radar ne répond plus. Aucun total n'est donné.</p> }
        @if (!e.fins[duree]) { <p class="attention">Pluie attendue indisponible sur {{ duree }} h. Aucun total n'est donné.</p> }
        @if (duree === '48' && e.heure_radar && !e.passe_48h_complet) {
          <p class="attention">Les 48 heures passées sont incomplètes :
            @if (e.radar_depuis) { la pluie n'est comptée que depuis le {{ e.radar_depuis | date:'dd/MM à HH:mm' }}. }
            @else { seules les 24 dernières heures sont comptées. }</p>
        }
        <div class="defilement">
          <table>
            <thead><tr><th>Commune</th><th>Tombée</th><th>Attendue</th><th>Total</th></tr></thead>
            <tbody>
              @for (c of visibles; track c.code) {
                <tr [class.ma-commune]="c.code === e.ma_commune">
                  <td>{{ c.nom }} ({{ departementDe(c.code) }}) @if (c.code === e.ma_commune) { <small>(commune de l'institution)</small> }</td>
                  <td>{{ texte(c.episodes[duree].tombe_mm) }}</td>
                  <td>{{ texte(c.episodes[duree].attendu_mm) }}</td>
                  <td><strong>{{ texte(c.episodes[duree].total_mm) }}</strong></td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        @if (e.communes.length > PREMIERES) {
          <button type="button" (click)="toutes = !toutes">
            {{ toutes ? 'Réduire aux ' + PREMIERES + ' premières' : 'Afficher les ' + e.communes.length + ' communes' }}
          </button>
        }
        <p class="note">
          En mm, des plus touchées aux moins touchées.
          @if (e.debut_prevision) { Tombée : {{ duree }} h jusqu'au {{ e.debut_prevision | date:'dd/MM à HH:mm' }}, estimation du radar. }
          @if (e.fins[duree]; as fin) { Attendue : de cette heure au {{ fin | date:'dd/MM à HH:mm' }}, prévision Météo-France (calcul de {{ e.calcul | date:'HH:mm' }}). }
          L'endroit exact des plus fortes pluies reste incertain.
        </p>
      }
    }
  `,
  styles: [`
    label { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: .88rem; margin-bottom: 8px; }
    select, button { font: inherit; padding: 6px 10px; border-radius: 6px; border: 1px solid var(--ac-border, #d1d5db);
      background: var(--ac-surface, #fff); color: var(--ac-text, #111827); max-width: 100%; }
    button { cursor: pointer; margin-top: 8px; font-size: .85rem; }
    .defilement { overflow-x: auto; }
    table { border-collapse: collapse; font-size: .88rem; width: 100%; max-width: 640px; }
    th, td { padding: 4px 8px; text-align: right; border-bottom: 1px solid var(--ac-border, #f1f5f9); font-variant-numeric: tabular-nums; }
    th:first-child, td:first-child { text-align: left; }
    th { font-size: .75rem; text-transform: uppercase; letter-spacing: .04em; color: var(--ac-text-muted, #4b5563); }
    .ma-commune td { background: var(--ac-surface-2, #f8fafc); }
    small, .note { color: var(--ac-text-muted, #4b5563); }
    .note { font-size: .85rem; line-height: 1.5; }
    .attention { color: var(--ac-amber-text, #92400e); font-size: .88rem; }
  `],
})
export class EpisodePluieComponent implements OnInit, OnDestroy {
  readonly departementDe = departementDe;
  @Input({ required: true }) duree!: DureeEpisode;
  /** Le département montré à l'ouverture ; sans lui, celui de la structure. */
  @Input() departementInitial: string | null = null;
  readonly PREMIERES = 15;
  episode: EpisodePluie | null = null;
  toutes = false;
  erreur = false;
  private departement: string | null = null;
  private suivi?: Subscription;

  constructor(private service: VeilleService) {}

  ngOnInit(): void {
    this.departement = this.departementInitial;
    this.suivre();
  }
  ngOnDestroy(): void { this.suivi?.unsubscribe(); }

  changer(departement: string | null): void {
    this.departement = departement;
    this.toutes = false;
    this.suivre();
  }

  private suivre(): void {
    this.suivi?.unsubscribe();
    this.suivi = pollWhileVisible(() => this.service.episodePluie(this.departement), 300_000, { surErreur: () => { this.erreur = true; } })
      .subscribe({ next: (e) => { this.episode = e; this.erreur = false; } });
  }

  /** Sa commune d'abord, puis les plus touchées ; sans total, ce qui est attendu, sinon ce qui est tombé. */
  get visibles(): EpisodePluie['communes'] {
    const e = this.episode;
    if (!e) { return []; }
    const poids = (c: EpisodePluie['communes'][number]) => {
      const v = c.episodes[this.duree];
      return v.total_mm ?? v.attendu_mm ?? v.tombe_mm ?? -1;
    };
    const rangees = [...e.communes].sort((a, b) =>
      Number(b.code === e.ma_commune) - Number(a.code === e.ma_commune) || poids(b) - poids(a) || a.nom.localeCompare(b.nom));
    return this.toutes ? rangees : rangees.slice(0, this.PREMIERES);
  }

  texte(mm: number | null): string { return mm === null ? 'indisponible' : mm.toLocaleString('fr-FR', { maximumFractionDigits: mm < 10 ? 1 : 0 }); }
}
