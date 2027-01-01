import { Component, EventEmitter, Input, OnChanges, Output, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { BesoinATrouver, BesoinsMoyensService, GroupeBesoin, LigneAServir, TableauMoyens } from '../../../services/besoins-moyens.service';
import { messageErreurServeur } from '../../../shared/utils/message-erreur';

/** La mission proposée pour un besoin : une action précise, qui a une fin. */
export function missionProposee(g: GroupeBesoin): string {
  return g.genre === 'MATERIEL' ? `Mise en place : ${g.libelle.toLowerCase()}` : `Intervention : ${g.libelle.toLowerCase()}`;
}

/**
 * « Moyens à trouver » (01/01/2027) : ce que les équipes ont déclaré manquant, additionné par
 * besoin, et ce que les dépôts permettent de servir. La plateforme propose, du plus urgent au
 * moins urgent ; c'est la cellule qui valide. Backend : core/besoins_moyens.py.
 */
@Component({
  selector: 'app-moyens-a-trouver',
  standalone: true,
  imports: [DatePipe, FormsModule, RouterLink],
  template: `
    @if (message()) { <p class="ok" role="status">{{ message() }}</p> }
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    @if (tableau?.a_mettre_en_place) {
      <p class="discret">{{ tableau!.a_mettre_en_place }} dossier(s) ont leurs moyens et attendent la mise en place par l'équipe.</p>
    }
    @for (g of tableau?.groupes ?? []; track g.cle) {
      <section class="groupe" [class.servable]="g.servables">
        <button type="button" class="tete" [attr.aria-expanded]="ouvert() === g.cle" (click)="basculer(g)">
          <span class="nom">{{ g.libelle }} <span class="discret">{{ g.etiquette }}</span></span>
          <span class="chiffres">
            @if (g.genre === 'MATERIEL') {
              <span><strong>{{ g.demande }}</strong> demandé(s)</span>
              <span><strong>{{ g.libre }}</strong> disponible(s)</span>
            }
            <span><strong>{{ g.dossiers }}</strong> dossier(s)</span>
            @if (g.urgents) { <span class="urgent">{{ g.urgents }} urgent(s)</span> }
          </span>
          <span class="material-icons" aria-hidden="true">{{ ouvert() === g.cle ? 'expand_less' : 'expand_more' }}</span>
        </button>
        @if (g.genre === 'MATERIEL') {
          <p class="verdict">
            @if (g.servables) { Stock disponible : {{ g.servables }} dossier(s) sur {{ g.dossiers }} peuvent être servis. }
            @else if (g.libre) { Le stock ne couvre aucun dossier en entier. Il peut être servi en partie. }
            @else { Rien en stock. <a routerLink="/admin/stocks">Ouvrir les stocks</a> pour une entrée, une commande ou un transfert. }
          </p>
        }
        @if (ouvert() === g.cle) {
          <ul>
            @for (b of g.besoins; track b.id) {
              <li>
                <label class="choix">
                  <input type="checkbox" [checked]="choix().has(b.id)" [disabled]="g.genre === 'MATERIEL' && !g.lieux.length" (change)="choisir(b)">
                  <span><strong>{{ b.numero }}</strong> {{ b.titre }}
                    <span class="discret">@if (b.commune) { {{ b.commune }} · } déclaré le {{ b.declare_le | date:'d MMM à HH:mm' }}@if (b.equipe_nom) { · {{ b.equipe_nom }} }</span>
                    @if (b.precision) { <span class="discret">{{ b.precision }}</span> }
                  </span>
                </label>
                @if (b.urgent || b.priorite === 'URGENTE') { <span class="urgent">Urgent</span> }
                @if (g.genre === 'MATERIEL') {
                  <span class="quantite">
                    @if (choix().has(b.id)) {
                      <input type="number" min="1" [max]="b.quantite" [(ngModel)]="quantites[b.id]" [attr.aria-label]="'Quantité pour ' + b.numero"> sur {{ b.quantite }}
                      <select [(ngModel)]="sources[b.id]" [attr.aria-label]="'Dépôt pour ' + b.numero">
                        @for (l of g.lieux; track l.article + l.depot) {
                          <option [value]="l.article + '|' + l.depot">{{ l.depot_nom }} : {{ l.designation }} ({{ l.libre }})</option>
                        }
                      </select>
                    } @else { {{ b.quantite }} }
                  </span>
                }
                @if (b.a_confirmer) {
                  <span class="confirmer">Toujours nécessaire ?
                    <button type="button" class="lien" [disabled]="enCours()" (click)="confirmer(b)">Oui</button>
                    <button type="button" class="lien" [disabled]="enCours()" (click)="annuler(b)">Non</button></span>
                } @else {
                  <button type="button" class="lien" [disabled]="enCours()" (click)="annuler(b)">Plus nécessaire</button>
                }
              </li>
            }
          </ul>
          @if (choix().size) {
            <form class="confier" (ngSubmit)="servir(g)">
              <label>Équipe
                <select name="equipe" required [(ngModel)]="equipe">
                  <option value="">Choisir…</option>
                  @for (e of equipes; track e.id) { <option [value]="e.id">{{ e.nom }}</option> }
                </select></label>
              <label>Mission
                <input name="mission" type="text" maxlength="255" list="missions-ouvertes" [(ngModel)]="mission">
                <datalist id="missions-ouvertes">@for (m of tableau!.missions; track m.id) { <option [value]="m.titre"></option> }</datalist></label>
              <button type="submit" class="principal" [disabled]="enCours() || !equipe">
                {{ enCours() ? 'Envoi…' : 'Confier ' + choix().size + ' dossier(s) à l\\'équipe' }}</button>
            </form>
          }
        }
      </section>
    } @empty {
      <p class="discret">{{ tableau ? 'Aucun besoin en attente. Les équipes les déclarent depuis leurs dossiers.' : 'Chargement…' }}</p>
    }
  `,
  styles: [`
    .groupe { border: 1px solid var(--ac-border, #e5e7eb); border-radius: 10px; margin-bottom: 10px; padding: 4px 12px 10px; }
    .groupe.servable { border-color: var(--ac-green-text, #166534); }
    .tete { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; width: 100%; min-height: 44px; padding: 6px 0; border: 0; background: none;
            font: inherit; color: inherit; text-align: left; cursor: pointer; }
    .nom { flex: 1 1 180px; font-weight: 600; }
    .chiffres { display: flex; flex-wrap: wrap; gap: 2px 14px; font-variant-numeric: tabular-nums; font-size: .88rem; }
    .verdict { margin: 0 0 6px; font-size: .88rem; }
    .servable .verdict { color: var(--ac-green-text, #166534); font-weight: 600; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .82rem; font-weight: 400; }
    .choix .discret { display: block; }
    .urgent, .erreur { color: var(--ac-red-text, #b91c1c); font-weight: 600; }
    .ok { padding: 8px 10px; border-radius: 8px; background: var(--ac-green-bg, #dcfce7); color: var(--ac-green-text, #166534); }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; padding: 8px 0; border-top: 1px solid var(--ac-border, #e5e7eb); }
    .choix { display: flex; align-items: flex-start; gap: 10px; flex: 1 1 260px; min-height: 44px; cursor: pointer; }
    .choix input { width: 20px; height: 20px; margin-top: 2px; flex: none; }
    .quantite { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; max-width: 100%; font-variant-numeric: tabular-nums; }
    .quantite input { width: 84px; }
    .quantite select { flex: 0 1 auto; min-width: 0; max-width: 100%; }
    input[type=number], input[type=text], select { min-height: 40px; max-width: 100%; padding: 6px 8px; font: inherit; border-radius: 8px;
      border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: inherit; }
    .lien { min-height: 40px; border: 0; background: none; font: inherit; font-size: .85rem; color: inherit; text-decoration: underline; cursor: pointer; }
    .confirmer { font-size: .85rem; font-weight: 600; }
    .confier { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px; padding-top: 10px; border-top: 1px solid var(--ac-border, #e5e7eb); }
    .confier label { display: grid; gap: 4px; flex: 1 1 200px; font-size: .85rem; font-weight: 600; }
    .principal { min-height: 44px; padding: 8px 16px; border: 0; border-radius: 10px; background: var(--brand-primary, #2563eb); color: #fff;
                 font: inherit; font-weight: 600; cursor: pointer; }
    button:disabled { opacity: .55; cursor: default; }
    button:focus-visible, input:focus-visible, select:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
  `],
})
export class MoyensATrouverComponent implements OnChanges {
  @Input() tableau: TableauMoyens | null = null;
  @Input() equipes: { id: string; nom: string }[] = [];
  /** Un geste a changé la liste : la cellule relit. */
  @Output() change = new EventEmitter<void>();

  private readonly service = inject(BesoinsMoyensService);
  readonly ouvert = signal<string | null>(null);
  readonly choix = signal<ReadonlySet<string>>(new Set());
  readonly enCours = signal(false);
  readonly erreur = signal('');
  readonly message = signal('');
  quantites: Record<string, number> = {};
  sources: Record<string, string> = {};
  equipe = '';
  mission = '';

  /** La cellule se relit toute seule : une sélection en cours survit, sauf ce qui a disparu. */
  ngOnChanges(): void {
    const presents = new Set((this.tableau?.groupes ?? []).flatMap(g => g.besoins.map(b => b.id)));
    const gardes = [...this.choix()].filter(id => presents.has(id));
    if (gardes.length !== this.choix().size) this.choix.set(new Set(gardes));
  }

  /** À l'ouverture : ce que le stock permet de servir est déjà coché. */
  basculer(g: GroupeBesoin): void {
    if (this.ouvert() === g.cle) { this.ouvert.set(null); return; }
    this.ouvert.set(g.cle);
    this.erreur.set('');
    this.message.set('');
    this.equipe = '';
    this.mission = missionProposee(g);
    this.quantites = {};
    this.sources = {};
    for (const b of g.besoins) {
      const lieu = b.proposition ?? g.lieux.reduce<typeof g.lieux[number] | null>((m, l) => (!m || l.libre > m.libre ? l : m), null);
      this.quantites[b.id] = b.proposition || !lieu ? b.quantite : Math.max(1, Math.min(b.quantite, Math.floor(lieu.libre)));
      this.sources[b.id] = lieu ? `${lieu.article}|${lieu.depot}` : '';
    }
    this.choix.set(new Set(g.besoins.filter(b => b.proposition).map(b => b.id)));
  }

  choisir(b: BesoinATrouver): void {
    const s = new Set(this.choix());
    if (!s.delete(b.id)) s.add(b.id);
    this.choix.set(s);
  }

  servir(g: GroupeBesoin): void {
    const lignes: LigneAServir[] = g.besoins.filter(b => this.choix().has(b.id)).map(b => {
      if (g.genre === 'RENFORT') return { besoin: b.id };
      const [article, depot] = (this.sources[b.id] || '').split('|');
      return { besoin: b.id, article, depot, quantite: this.quantites[b.id] };
    });
    const titre = this.mission.trim();
    this.lancer(this.service.servir({ lignes, equipe: this.equipe, ...(titre ? { mission_titre: titre } : {}) }),
      r => `${(r as { dossiers: number }).dossiers} dossier(s) confié(s) à l'équipe ${(r as { equipe: string }).equipe}.`, true);
  }

  confirmer(b: BesoinATrouver): void { this.lancer(this.service.confirmer(b.id), () => `Dossier ${b.numero} : besoin confirmé.`); }

  annuler(b: BesoinATrouver): void {
    if (!confirm(`Dossier ${b.numero} : ${b.libelle}, plus nécessaire ?`)) return;
    this.lancer(this.service.annuler(b.id), () => `Dossier ${b.numero} : besoin retiré.`);
  }

  private lancer(appel: ReturnType<BesoinsMoyensService['confirmer']>, dire: (r: unknown) => string, replier = false): void {
    this.enCours.set(true);
    this.erreur.set('');
    this.message.set('');
    appel.subscribe({
      next: r => {
        this.enCours.set(false);
        this.message.set(dire(r));
        if (replier) { this.ouvert.set(null); this.choix.set(new Set()); }
        this.change.emit();
      },
      error: e => { this.enCours.set(false); this.erreur.set(messageErreurServeur(e, "Le geste n'a pas été enregistré. Réessayez.")); },
    });
  }
}
