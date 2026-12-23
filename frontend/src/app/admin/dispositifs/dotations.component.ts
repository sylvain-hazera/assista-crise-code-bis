import { DatePipe } from '@angular/common';
import { Component, Input, OnChanges } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { ContactInstitutionService } from '../../services/contact-institution.service';
import { DispositifService, Dotation, TYPES_DOTATION } from '../../services/dispositif.service';
import { jourLocal } from '../../shared/utils/jour-local';

/**
 * Ce que chaque membre a reçu (16/12/2026) : EPI, tenue, bip, badge, clé. Le bureau remet et
 * reprend ; les EPI à date de contrôle remontent dans le relevé du matin.
 */
@Component({
  selector: 'app-dotations',
  standalone: true,
  imports: [FormsModule, DatePipe],
  template: `
    @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
    <div class="filtres">
      <input [(ngModel)]="recherche" name="recherche" placeholder="Chercher une personne, un numéro…" aria-label="Chercher">
      <label class="case"><input type="checkbox" [(ngModel)]="avecRendues" name="avecRendues" (ngModelChange)="charger()"> avec les reprises</label>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Personne</th><th>Dotation</th><th>Remise le</th><th>Contrôle</th><th></th></tr></thead>
        <tbody>
          @for (d of affichees; track d.id) {
            <tr [class.rendue]="d.rendu_le">
              <td>{{ d.personne }}</td>
              <td><strong>{{ d.designation }}</strong> <small>{{ d.type_libelle }}@if (d.taille) { · taille {{ d.taille }} }@if (d.numero) { · n° {{ d.numero }} }</small></td>
              <td>{{ d.remis_le | date:'dd/MM/yyyy' }}@if (d.rendu_le) { <small> · reprise le {{ d.rendu_le | date:'dd/MM/yyyy' }} ({{ motifs[d.motif_retour] }})</small> }</td>
              <td [class.du]="aControler(d)">{{ d.controle_prochain_le ? (d.controle_prochain_le | date:'dd/MM/yyyy') : '' }}</td>
              <td>@if (!d.rendu_le && peutGerer) {
                <select #motif aria-label="Motif de reprise">
                  @for (m of motifsListe; track m.code) { <option [value]="m.code">{{ m.libelle }}</option> }
                </select>
                <button type="button" class="btn-link sm" (click)="reprendre(d, motif.value)">Reprendre</button>
                <button type="button" class="btn-link sm" (click)="corriger(d)">Corriger</button>
              }</td>
            </tr>
          } @empty { <tr><td colspan="5" class="vide">Aucune dotation enregistrée.</td></tr> }
        </tbody>
      </table>
    </div>
    @if (peutGerer) {
      <form class="ajout" (ngSubmit)="remettre()">
        <h3>{{ saisie.id ? 'Corriger la dotation' : 'Remettre' }}</h3>
        <select [(ngModel)]="saisie.utilisateur" name="utilisateur" aria-label="À qui" required>
          <option value="">— à qui —</option>
          @for (m of membres; track m.id) { <option [value]="m.id">{{ m.nom }}</option> }
        </select>
        <select [(ngModel)]="saisie.type" name="type" aria-label="Type">
          @for (t of types; track t.code) { <option [value]="t.code">{{ t.libelle }}</option> }
        </select>
        <input [(ngModel)]="saisie.designation" name="designation" placeholder="Casque F2, veste haute visibilité…" aria-label="Désignation" required>
        <input [(ngModel)]="saisie.taille" name="taille" placeholder="Taille" class="court" aria-label="Taille">
        <input [(ngModel)]="saisie.numero" name="numero" placeholder="N° de série, de badge" aria-label="Numéro">
        <label>remis le <input type="date" [(ngModel)]="saisie.remis_le" name="remis_le"></label>
        <label>contrôle le <input type="date" [(ngModel)]="saisie.controle_prochain_le" name="controle"></label>
        <button type="submit" class="btn-primary sm" [disabled]="!saisie.utilisateur || !saisie.designation.trim()">{{ saisie.id ? 'Enregistrer' : 'Remettre' }}</button>
        @if (saisie.id) { <button type="button" class="btn-link sm" (click)="saisie = vierge()">Annuler</button> }
      </form>
    }
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: .8rem; }
    h3 { margin: 0; font-size: 1rem; flex-basis: 100%; }
    .filtres { display: flex; gap: .6rem; flex-wrap: wrap; align-items: center; input:not([type=checkbox]) { flex: 1 1 14rem; padding: .4rem; font: inherit; } }
    .case { display: flex; gap: .3rem; align-items: center; font-size: .88rem; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: .9rem; font-variant-numeric: tabular-nums; }
    th, td { text-align: left; padding: .4rem .5rem; border-bottom: 1px solid var(--ac-border, #e2e6ee); vertical-align: top; }
    th { font-size: .78rem; text-transform: uppercase; letter-spacing: .03em; color: var(--ac-text-muted, #5b6275); }
    tr.rendue td { color: var(--ac-text-muted, #5b6275); }
    td.du { color: var(--ac-danger, #b42318); font-weight: 600; }
    small { color: var(--ac-text-muted, #5b6275); }
    .ajout { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center;
      input, select { padding: .4rem; font: inherit; } input.court { width: 5rem; } label { font-size: .85rem; } }
    .vide { color: var(--ac-text-muted, #5b6275); }
    .erreur { color: var(--ac-danger, #b42318); }
  `],
})
export class DotationsComponent implements OnChanges {
  @Input({ required: true }) institution = '';
  @Input() peutGerer = false;

  readonly types = TYPES_DOTATION;
  readonly motifs: Record<string, string> = { RENDU: 'rendue', ECHANGE: 'échangée', PERDU: 'perdue', HS: 'hors service' };
  readonly motifsListe = [
    { code: 'RENDU', libelle: 'Rendue' }, { code: 'ECHANGE', libelle: 'Échangée' },
    { code: 'PERDU', libelle: 'Perdue' }, { code: 'HS', libelle: 'Hors service' },
  ];
  dotations: Dotation[] = [];
  membres: { id: string; nom: string }[] = [];
  recherche = '';
  avecRendues = false;
  saisie = this.vierge();
  erreur = '';

  constructor(private service: DispositifService, private contacts: ContactInstitutionService) {}

  ngOnChanges(): void {
    if (!this.institution) { return; }
    this.charger();
    if (this.peutGerer) {
      const institution = this.institution;
      this.contacts.getForInstitution(institution).subscribe({
        next: l => {
          if (institution !== this.institution) { return; }     // institution changée entre-temps
          this.membres = l.filter(c => c.actif)
            .map(c => ({ id: c.utilisateur, nom: c.utilisateur_nom || c.utilisateur_email || '' }))
            .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
        },
        error: () => { if (institution === this.institution) { this.membres = []; } },
      });
    }
  }

  charger(): void {
    const params: Record<string, string> = { institution: this.institution };
    if (!this.avecRendues) { params['en_cours'] = '1'; }
    if (!this.peutGerer) { params['moi'] = '1'; }
    const institution = this.institution;
    this.service.dotations(params).subscribe({
      next: l => { if (institution === this.institution) { this.dotations = l; } },
      error: () => { if (institution === this.institution) { this.erreur = 'Dotations indisponibles.'; } },
    });
  }

  get affichees(): Dotation[] {
    const q = this.recherche.trim().toLowerCase();
    return q ? this.dotations.filter(d => `${d.personne} ${d.designation} ${d.numero}`.toLowerCase().includes(q)) : this.dotations;
  }

  aControler(d: Dotation): boolean {
    if (!d.controle_prochain_le || d.rendu_le) { return false; }
    return new Date(d.controle_prochain_le).getTime() - Date.now() < 30 * 86_400_000;
  }

  /** Une taille, un numéro, une date mal saisis : on corrige la ligne, sans reprise ni nouvelle remise. */
  corriger(d: Dotation): void {
    this.saisie = { id: d.id, utilisateur: d.utilisateur, type: d.type, designation: d.designation, taille: d.taille ?? '',
                    numero: d.numero ?? '', remis_le: d.remis_le, controle_prochain_le: d.controle_prochain_le ?? '' };
  }

  remettre(): void {
    const s = this.saisie;
    if (s.id) {
      const { id, ...corps } = s;
      this.service.corrigerDotation(id, { ...corps, controle_prochain_le: s.controle_prochain_le || null }).subscribe({
        next: () => { this.saisie = this.vierge(); this.charger(); },
        error: err => this.erreur = err?.error?.error || 'Correction refusée.',
      });
      return;
    }
    this.service.remettre({ ...s, institution: this.institution, controle_prochain_le: s.controle_prochain_le || null }).subscribe({
      next: () => { this.saisie = this.vierge(); this.charger(); },
      error: err => this.erreur = err?.error?.utilisateur || err?.error?.error || 'Remise refusée.',
    });
  }

  reprendre(d: Dotation, motif: string): void {
    if (!confirm(`Reprendre « ${d.designation} » ? La dotation ne sera plus comptée à cette personne.`)) return;
    this.service.reprendre(d.id, motif).subscribe({ next: () => this.charger(), error: err => this.erreur = err?.error?.error || 'Reprise refusée.' });
  }

  vierge(): { id?: string; utilisateur: string; type: string; designation: string; taille: string; numero: string;
               remis_le: string; controle_prochain_le: string } {
    return { utilisateur: '', type: 'EPI', designation: '', taille: '', numero: '',
             remis_le: jourLocal(), controle_prochain_le: '' };
  }
}
