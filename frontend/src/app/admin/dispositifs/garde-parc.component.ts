import { DatePipe } from '@angular/common';
import { Component, Input, OnChanges } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { DispositifService, LigneSupervision, SyntheseGarde } from '../../services/dispositif.service';

/**
 * La prise de garde (16/12/2026) : l'état de chaque véhicule pour l'équipe montante, les
 * consignes laissées par l'équipe descendante, le relevé du matin et, pour qui pilote, la vue
 * d'ensemble des structures rattachées (antennes, comité).
 */
@Component({
  selector: 'app-garde-parc',
  standalone: true,
  imports: [FormsModule, DatePipe],
  template: `
    @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
    @if (synthese) {
      <section>
        <h3>Prise de garde du {{ synthese.date | date:'dd/MM/yyyy' }}</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Véhicule</th><th>État</th><th>Contrôle du jour</th><th>À voir</th></tr></thead>
            <tbody>
              @for (v of synthese.vehicules; track v.id) {
                <tr [class.ko]="!v.disponible || v.bloquantes">
                  <td><strong>{{ v.indicatif }}</strong> <small>{{ v.modele }}@if (v.base) { · {{ v.base }} }</small></td>
                  <td><span class="pastille" [class.ok]="v.disponible" [class.bloq]="!v.disponible">{{ v.etat }}</span></td>
                  <td>@if (v.controle_du_jour) { <span class="pastille ok">Fait</span> }
                    @else { <span class="pastille">À faire</span>
                      @if (v.dernier_controle) { <small>dernier le {{ v.dernier_controle | date:'dd/MM HH:mm' }}</small> } }</td>
                  <td class="avoir">
                    @if (v.bloquantes) { <span class="pastille bloq">{{ v.bloquantes }} bloquante(s)</span> }
                    @if (v.anomalies - v.bloquantes > 0) { <span class="pastille">{{ v.anomalies - v.bloquantes }} anomalie(s)</span> }
                    @if (v.hygiene_due) { <span class="pastille">hygiène due</span> }
                    @if (v.bouteilles_basses) { <span class="pastille">{{ v.bouteilles_basses }} bouteille(s) à échanger</span> }
                    @if (v.dotation_incomplete) { <span class="pastille">{{ v.dotation_incomplete }} manque(s) à bord</span> }
                    @if (!v.bloquantes && !v.anomalies && !v.hygiene_due && !v.bouteilles_basses && !v.dotation_incomplete) { <small>rien</small> }
                  </td>
                </tr>
              } @empty { <tr><td colspan="4" class="vide">Aucun véhicule au parc.</td></tr> }
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h3>Consignes de garde</h3>
        <ul class="consignes">
          @for (c of synthese.consignes; track c.id) {
            <li><span>{{ c.texte }} <small>— {{ c.auteur }}, {{ c.date | date:'dd/MM HH:mm' }}@if (c.jusqu_au) { · jusqu'au {{ c.jusqu_au | date:'dd/MM' }} }</small></span>
              <button type="button" class="btn-link sm" (click)="clore(c.id)">Close</button></li>
          } @empty { <li class="vide">Aucune consigne en cours.</li> }
        </ul>
        <form class="ajout" (ngSubmit)="ajouterConsigne()">
          <input [(ngModel)]="texte" name="texte" maxlength="500" placeholder="VPSP 1 : plein à faire, clé de la cellule au local…" aria-label="Consigne">
          <label>jusqu'au <input type="date" [(ngModel)]="jusquAu" name="jusquAu"></label>
          <button type="submit" class="btn-secondary sm" [disabled]="!texte.trim()">Laisser la consigne</button>
        </form>
      </section>
    }

    @if (releve) {
      <section>
        <h3>Relevé du matin</h3>
        <p class="aide">Le message envoyé chaque matin au bureau : péremptions, stocks bas, véhicules.</p>
        @if (peutGerer) {
          <label class="case"><input type="checkbox" [ngModel]="releve.toujours" (ngModelChange)="reglerReleve($event)" name="toujours">
            L'envoyer chaque matin, même quand rien n'a changé</label>
        }
        <ul class="releve">
          @for (l of releve.lignes; track $index) { <li>{{ l }}</li> } @empty { <li class="vide">Rien à signaler aujourd'hui.</li> }
        </ul>
      </section>
    }

    @if (supervision && supervision.length > 1) {
      <section>
        <h3>Structures rattachées</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Structure</th><th>Disponibles</th><th>Non contrôlés aujourd'hui</th><th>Anomalies</th><th>Alertes</th></tr></thead>
            <tbody>
              @for (l of supervision; track l.institution) {
                <tr [class.ko]="l.bloquantes > 0">
                  <td>{{ l.nom }}</td><td>{{ l.disponibles }} / {{ l.vehicules }}</td><td>{{ l.non_controles }}</td>
                  <td>{{ l.anomalies }}@if (l.bloquantes) { <small> dont {{ l.bloquantes }} bloquante(s)</small> }</td><td>{{ l.alertes }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </section>
    }
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: 1.2rem; }
    h3 { margin: 0 0 .5rem; font-size: 1rem; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: .9rem; font-variant-numeric: tabular-nums; }
    th, td { text-align: left; padding: .4rem .5rem; border-bottom: 1px solid var(--ac-border, #e2e6ee); vertical-align: top; }
    th { font-size: .78rem; text-transform: uppercase; letter-spacing: .03em; color: var(--ac-text-muted, #5b6275); }
    tr.ko td:first-child { box-shadow: inset 3px 0 0 var(--ac-danger, #b42318); }
    small { color: var(--ac-text-muted, #5b6275); }
    .avoir { display: flex; flex-wrap: wrap; gap: .25rem; }
    .pastille { display: inline-block; padding: .05rem .45rem; border-radius: 999px; font-size: .78rem;
      background: var(--ac-surface-2, #eef1f6); color: var(--ac-text, #1f2430);
      &.ok { background: #dcfce7; color: #14532d; } &.bloq { background: #fee2e2; color: #7f1d1d; } }
    .consignes, .releve { list-style: none; margin: 0 0 .5rem; padding: 0; display: flex; flex-direction: column; gap: .3rem;
      li { display: flex; justify-content: space-between; gap: .5rem; align-items: baseline; } }
    .releve li { display: block; font-size: .9rem; }
    .ajout { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center;
      input:not([type=date]) { flex: 1 1 16rem; padding: .4rem; font: inherit; } label { font-size: .85rem; } }
    .case { display: flex; gap: .4rem; align-items: center; font-size: .9rem; margin-bottom: .4rem; }
    .vide, .aide { color: var(--ac-text-muted, #5b6275); font-size: .88rem; margin: 0 0 .4rem; }
    .erreur { color: var(--ac-danger, #b42318); }
  `],
})
export class GardeParcComponent implements OnChanges {
  @Input({ required: true }) institution = '';
  @Input() peutGerer = false;

  synthese: SyntheseGarde | null = null;
  releve: { toujours: boolean; lignes: string[] } | null = null;
  supervision: LigneSupervision[] | null = null;
  texte = '';
  jusquAu = '';
  erreur = '';

  constructor(private service: DispositifService) {}

  ngOnChanges(): void {
    if (!this.institution) { return; }
    this.erreur = '';
    // La réponse d'une institution quittée entre-temps ne s'affiche pas sous celle qui est choisie.
    const institution = this.institution;
    const courante = <T>(suite: (valeur: T) => void) => (valeur: T) => { if (institution === this.institution) { suite(valeur); } };
    this.service.synthese(institution).subscribe({ next: courante(s => this.synthese = s), error: courante(() => this.erreur = 'Prise de garde indisponible.') });
    this.service.releve(institution).subscribe({ next: courante(r => this.releve = r), error: courante(() => this.releve = null) });
    this.supervision = null;
    if (this.peutGerer) {
      this.service.supervision(institution).subscribe({ next: courante(l => this.supervision = l), error: courante(() => this.supervision = null) });
    }
  }

  ajouterConsigne(): void {
    this.service.ajouterConsigne(this.institution, this.texte.trim(), this.jusquAu || null).subscribe({
      next: s => { this.synthese = s; this.texte = ''; this.jusquAu = ''; },
      error: err => this.erreur = err?.error?.error || 'Consigne refusée.',
    });
  }

  clore(id: string): void {
    if (!confirm('Clore cette consigne ? Elle ne sera plus affichée à la prise de garde.')) return;
    this.erreur = '';
    this.service.clore(id).subscribe({
      next: s => this.synthese = s,
      error: err => this.erreur = err?.error?.error || err?.error?.detail || 'La consigne n\'a pas pu être close.',
    });
  }

  reglerReleve(toujours: boolean): void {
    this.erreur = '';
    this.service.reglerReleve(this.institution, toujours).subscribe({
      next: r => this.releve = r,
      error: err => this.erreur = err?.error?.error || err?.error?.detail || 'Le réglage de la relève n\'a pas été enregistré.',
    });
  }
}
