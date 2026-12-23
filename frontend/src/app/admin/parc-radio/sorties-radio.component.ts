import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';

import {
  BonRetour, BonSortie, ParcRadioService, TableauSorties, lireErreur,
} from '../../services/parc-radio.service';
import { SignatureComponent } from '../../shared/components/common/signature/signature.component';

const LIBELLES_ROLE: Record<string, string> = {
  REMET: 'Remis par', RECOIT: 'Reçu par', REND: 'Rendu par', CONTROLE: 'Contrôlé par',
};

/**
 * Le jour J : ce qui est au local, ce qui est dehors et chez qui ; une sortie vers une équipe,
 * un poste ou une personne, sur un bon signé à l'écran ; le retour, signé lui aussi.
 */
@Component({
  selector: 'app-sorties-radio',
  standalone: true,
  imports: [CommonModule, FormsModule, SignatureComponent],
  template: `<div class="stocks-page sous-page">
    @if (erreur) { <p class="message erreur" role="alert">{{ erreur }}</p> }
    @if (message) { <p class="message" role="status">{{ message }}</p> }

    @if (bon; as b) {
      <section class="fiche bon-imprimable">
        <h2>{{ b.nature === 'retour' ? 'Bon de retour' : 'Bon de sortie' }} {{ b.reference }}</h2>
        <p class="note">{{ b.institution_nom }} · {{ b.cree_le | date: 'dd/MM/yyyy HH:mm' }} · saisi par {{ b.cree_par }}</p>
        @if (estSortie(b)) {
          <p><strong>Vers :</strong> {{ b.destinataire }}@if (b.manifestation_titre) { · {{ b.manifestation_titre }} }@if (b.evenement) { · {{ b.evenement }} }
            @if (b.retour_prevu) { · retour prévu le {{ b.retour_prevu | date: 'dd/MM HH:mm' }} }</p>
          <ul>@for (l of b.lignes; track l.id) { <li>{{ l.designation }} <small>{{ l.genre }}@if (l.lot) { · {{ l.lot }} }</small></li> }</ul>
        } @else {
          <p><strong>Bilan :</strong> {{ b.bilan === 'RAS' ? 'rien à signaler' : 'problème' }}@if (b.notes) { · {{ b.notes }} }</p>
          <ul>@for (l of b.lignes; track $index) { <li>{{ l.designation }} : {{ etat(l.etat_retour) }} <small>({{ l.sortie }}, {{ l.destinataire }})</small></li> }</ul>
        }
        <div class="signatures">
          @for (role of roles(b); track role) {
            <figure>
              <figcaption>{{ libelle(role) }}@if (b.signatures[role]; as s) { : {{ s.nom }}, le {{ s.signe_le | date: 'dd/MM HH:mm' }} }</figcaption>
              @if (b.signatures[role]?.image; as img) { <img [src]="img" alt="Signature"> }
              @else if (signant !== role) {
                <button type="button" class="btn-secondary" (click)="signant = role">Signer ici</button>
              }
            </figure>
          }
        </div>
        @if (signant) {
          <app-signature [titre]="libelle(signant)" (signe)="signer($event)" (plusTard)="signant = ''"></app-signature>
        }
        <div class="actions">
          <button type="button" class="btn-secondary" (click)="imprimer()"><span class="material-icons">print</span> Imprimer</button>
          <button type="button" class="btn-secondary" (click)="bon = null; signant = ''">Fermer</button>
        </div>
      </section>
    }

    @if (tableau; as t) {
      @if (!bon) {
        @if (sortie) {
          <form class="fiche" (ngSubmit)="sortir()">
            <h2>Sortir du matériel</h2>
            <div class="ligne">
              <label class="large">Manifestation
                <select name="manif" [(ngModel)]="sortie.manifestation" (change)="sortie.poste = ''">
                  <option value="">— aucune —</option>
                  @for (m of t.manifestations; track m.id) { <option [value]="m.id">{{ m.titre }} ({{ m.debut | date: 'dd/MM' }})</option> }
                </select></label>
              @if (postes.length) {
                <label>Poste <select name="poste" [(ngModel)]="sortie.poste"><option value="">—</option>
                  @for (p of postes; track p.id) { <option [value]="p.id">{{ p.intitule }}</option> }</select></label>
              }
              @if (!sortie.manifestation) {
                <label class="large">Mission ou DPS <input type="text" name="evenement" [(ngModel)]="sortie.evenement" placeholder="DPS foire, entraînement…"></label>
              }
            </div>
            <div class="ligne">
              <label>Équipe <select name="equipe" [(ngModel)]="sortie.equipe"><option value="">—</option>
                @for (e of t.equipes; track e.id) { <option [value]="e.id">{{ e.nom }}</option> }</select></label>
              <label>Ou une personne <input type="text" name="nom" [(ngModel)]="sortie.nom" placeholder="Nom de qui reçoit"></label>
              <label>Retour prévu <input type="datetime-local" name="retour" [(ngModel)]="sortie.retour_prevu"></label>
            </div>
            <fieldset class="choix-materiel">
              <legend>Matériel au local ({{ choisis.size }} choisi(s))</legend>
              @for (lot of lotsAuLocal; track lot.nom) {
                <div class="lot">
                  <label class="case"><strong><input type="checkbox" [checked]="lotChoisi(lot.ids)" (change)="choisirLot(lot.ids, $any($event.target).checked)">
                    {{ lot.nom || 'Hors lot' }}</strong></label>
                  @for (a of lot.items; track a.id) {
                    <label class="case"><input type="checkbox" [checked]="choisis.has(a.id)" (change)="basculer(a.id)"> {{ a.designation }}
                      <small>{{ a.genre }}@if (a.indicatif) { · {{ a.indicatif }} }</small></label>
                  }
                </div>
              } @empty { <p class="note">Rien au local : tout est dehors ou indisponible.</p> }
            </fieldset>
            <label>Notes <input type="text" name="notes" [(ngModel)]="sortie.notes"></label>
            <div class="actions">
              <button type="submit" class="btn-primary" [disabled]="envoi || !choisis.size || !(sortie.equipe || sortie.poste || sortie.nom.trim())">
                Sortir et faire signer</button>
              <button type="button" class="btn-secondary" (click)="sortie = null">Annuler</button>
            </div>
          </form>
        } @else {
          <div class="barre">
            <button type="button" class="btn-primary" (click)="nouvelleSortie()"><span class="material-icons">logout</span> Sortir du matériel</button>
            <span class="espace"></span>
            <span class="note">{{ t.au_local.length }} au local · {{ nbDehors }} dehors · {{ t.indisponible.length }} indisponible(s)</span>
          </div>
        }

        <h3 class="titre-section">Dehors</h3>
        <table class="liste">
          <thead><tr><th>Bon</th><th>Chez</th><th>Matériel</th><th>Signatures</th><th></th></tr></thead>
          <tbody>
            @for (s of t.dehors; track s.id) {
              <tr>
                <td>{{ s.reference }}<small>{{ s.cree_le | date: 'dd/MM HH:mm' }}@if (s.manifestation_titre) { · {{ s.manifestation_titre }} }</small></td>
                <td [class.bas]="s.en_retard">{{ s.destinataire }}@if (s.en_retard) { <small>retour prévu dépassé</small> }</td>
                <td>@for (l of s.lignes; track l.id) {
                  <label class="case" [class.inactif]="!!l.rendu_le">
                    @if (!l.rendu_le) { <input type="checkbox" [checked]="aRentrer.has(l.id)" (change)="basculerRetour(l.id)"> }
                    {{ l.designation }}@if (l.rendu_le) { <small>rentré ({{ l.retour }})</small> }@if (l.etat_retour === 'MANQUANT') { <small class="bas">manquant</small> }
                  </label>
                  @if (aRentrer.has(l.id)) {
                    <select class="etat-retour" [ngModel]="etats[l.id] || 'RENDU'" (ngModelChange)="etats[l.id] = $event" [name]="'etat' + l.id">
                      <option value="RENDU">rendu</option><option value="HS">rendu en panne</option><option value="MANQUANT">manquant</option></select>
                  }
                }</td>
                <td>@if (s.a_signer.length) { <span class="reserve">à signer</span> } @else { signé }</td>
                <td class="gestes">
                  <button type="button" class="lien" (click)="ouvrir('sortie', s.id)">bon</button>
                  <button type="button" class="lien" (click)="toutRentrer(s)">tout rentrer</button>
                </td>
              </tr>
            } @empty { <tr><td colspan="5" class="note">Rien dehors.</td></tr> }
          </tbody>
        </table>
        @if (aRentrer.size) {
          <div class="fiche">
            <label>Remarque au retour <input type="text" name="notes-retour" [(ngModel)]="notesRetour" placeholder="antenne tordue, batterie faible…"></label>
            <div class="actions">
              <button type="button" class="btn-primary" [disabled]="envoi" (click)="rentrer()">Rentrer {{ aRentrer.size }} matériel(s) et faire signer</button>
              <button type="button" class="btn-secondary" (click)="aRentrer.clear()">Annuler</button>
            </div>
          </div>
        }

        @if (t.indisponible.length) {
          <h3 class="titre-section">Indisponible</h3>
          <p class="note">@for (a of t.indisponible; track a.id; let last = $last) { {{ a.designation }} ({{ a.etat }}){{ last ? '' : ', ' }} }</p>
        }

        <h3 class="titre-section">Derniers bons</h3>
        <table class="liste">
          <thead><tr><th>Bon</th><th>Date</th><th>Détail</th><th></th></tr></thead>
          <tbody>
            @for (r of t.retours; track r.id) {
              <tr><td>{{ r.reference }}</td><td>{{ r.cree_le | date: 'dd/MM HH:mm' }}</td>
                <td>Retour {{ r.bilan === 'RAS' ? 'sans problème' : 'avec problème' }} · {{ r.lignes.length }} matériel(s)@if (r.a_signer.length) { <small class="reserve">à signer</small> }</td>
                <td class="gestes"><button type="button" class="lien" (click)="ouvrir('retour', r.id)">bon</button></td></tr>
            }
            @for (s of t.recentes; track s.id) {
              <tr><td>{{ s.reference }}</td><td>{{ s.cree_le | date: 'dd/MM HH:mm' }}</td>
                <td>Sortie vers {{ s.destinataire }} · {{ s.lignes.length }} matériel(s)@if (s.a_signer.length) { <small class="reserve">à signer</small> }</td>
                <td class="gestes"><button type="button" class="lien" (click)="ouvrir('sortie', s.id)">bon</button></td></tr>
            }
          </tbody>
        </table>
      }
    } @else if (!erreur) { <p class="note">Chargement…</p> }
  </div>
  `,
  styleUrl: '../stocks/stocks.component.scss',
})
export class SortiesRadioComponent implements OnChanges {
  @Input({ required: true }) institution = '';
  @Input() manifestation = '';
  @Output() change = new EventEmitter<void>();

  tableau: TableauSorties | null = null;
  sortie: { manifestation: string; poste: string; equipe: string; nom: string; evenement: string; retour_prevu: string; notes: string } | null = null;
  choisis = new Set<string>();
  aRentrer = new Set<string>();
  etats: Record<string, string> = {};
  notesRetour = '';
  bon: (BonSortie | BonRetour) | null = null;
  signant = '';
  envoi = false;
  erreur = '';
  message = '';

  constructor(private service: ParcRadioService) {}

  ngOnChanges(): void { this.charger(); }

  charger(): void {
    if (!this.institution) return;
    this.service.sorties(this.institution).subscribe({
      next: t => this.tableau = t,
      error: e => this.erreur = lireErreur(e, 'Les sorties n’ont pas pu être lues.'),
    });
  }

  get nbDehors(): number { return (this.tableau?.dehors ?? []).reduce((n, s) => n + s.lignes.filter(l => !l.rendu_le).length, 0); }

  get postes() { return this.tableau?.manifestations.find(m => m.id === this.sortie?.manifestation)?.postes ?? []; }

  get lotsAuLocal(): { nom: string; ids: string[]; items: TableauSorties['au_local'] }[] {
    const lots = new Map<string, TableauSorties['au_local']>();
    for (const a of this.tableau?.au_local ?? []) lots.set(a.lot, [...(lots.get(a.lot) ?? []), a]);
    return [...lots.entries()].sort(([a], [b]) => (a ? 0 : 1) - (b ? 0 : 1) || a.localeCompare(b, 'fr'))
      .map(([nom, items]) => ({ nom, items, ids: items.map(i => i.id) }));
  }

  estSortie(b: BonSortie | BonRetour): b is BonSortie { return b.nature !== 'retour'; }
  roles(b: BonSortie | BonRetour): string[] { return b.nature === 'retour' ? ['REND', 'CONTROLE'] : ['REMET', 'RECOIT']; }
  libelle(role: string): string { return LIBELLES_ROLE[role] ?? role; }
  etat(code: string): string { return code === 'HS' ? 'rendu en panne' : code === 'MANQUANT' ? 'manquant' : 'rendu'; }

  nouvelleSortie(): void {
    this.message = ''; this.erreur = '';
    this.choisis.clear();
    this.sortie = { manifestation: this.manifestation, poste: '', equipe: '', nom: '', evenement: '', retour_prevu: '', notes: '' };
  }

  basculer(id: string): void { this.choisis.has(id) ? this.choisis.delete(id) : this.choisis.add(id); }
  lotChoisi(ids: string[]): boolean { return ids.every(i => this.choisis.has(i)); }
  choisirLot(ids: string[], oui: boolean): void { ids.forEach(i => oui ? this.choisis.add(i) : this.choisis.delete(i)); }
  basculerRetour(id: string): void { this.aRentrer.has(id) ? this.aRentrer.delete(id) : this.aRentrer.add(id); }

  sortir(): void {
    const s = this.sortie;
    if (!s || this.envoi) return;
    this.envoi = true;
    this.service.sortir({
      institution: this.institution, appareils: [...this.choisis], manifestation: s.manifestation || null, poste: s.poste || null,
      equipe: s.equipe || null, nom: s.nom, evenement: s.evenement, retour_prevu: s.retour_prevu || null, notes: s.notes,
    }).subscribe({
      next: b => {
        this.envoi = false; this.sortie = null; this.choisis.clear();
        this.message = `${b.reference} : ${b.lignes.length} matériel(s) sorti(s) vers ${b.destinataire}. Faites signer le bon.`;
        this.bon = { ...b, nature: 'sortie' };
        this.charger(); this.change.emit();
      },
      error: e => { this.envoi = false; this.erreur = lireErreur(e, 'La sortie n’a pas pu être enregistrée.'); },
    });
  }

  toutRentrer(s: BonSortie): void {
    s.lignes.filter(l => !l.rendu_le).forEach(l => this.aRentrer.add(l.id));
  }

  rentrer(): void {
    if (!this.aRentrer.size || this.envoi) return;
    this.envoi = true;
    const etats: Record<string, string> = {};
    this.aRentrer.forEach(id => etats[id] = this.etats[id] || 'RENDU');
    this.service.rentrer({ institution: this.institution, lignes: [...this.aRentrer], etats, notes: this.notesRetour }).subscribe({
      next: r => {
        this.envoi = false; this.aRentrer.clear(); this.etats = {}; this.notesRetour = '';
        this.message = `${r.reference} : retour enregistré. Faites signer le bon.`;
        this.bon = { ...r, nature: 'retour' };
        this.charger(); this.change.emit();
      },
      error: e => { this.envoi = false; this.erreur = lireErreur(e, 'Le retour n’a pas pu être enregistré.'); },
    });
  }

  ouvrir(nature: 'sortie' | 'retour', id: string): void {
    this.signant = '';
    this.service.bon(nature, id).subscribe({
      next: b => this.bon = b,
      error: e => this.erreur = lireErreur(e, 'Le bon n’a pas pu être lu.'),
    });
  }

  /** Une signature est partie et attend sa réponse : elle ne s'enregistre pas deux fois. */
  private signatureEnCours = false;

  signer(sig: { nom: string; image: string }): void {
    const b = this.bon;
    if (!b || !this.signant || this.signatureEnCours) return;
    const nature = b.nature === 'retour' ? 'retour' : 'sortie';
    this.signatureEnCours = true;
    this.service.signer(nature, b.id, this.signant, sig.nom, sig.image).subscribe({
      next: d => { this.signatureEnCours = false; this.bon = d; this.signant = ''; this.charger(); },
      error: e => { this.signatureEnCours = false; this.erreur = lireErreur(e, 'La signature n’a pas pu être enregistrée.'); },
    });
  }

  imprimer(): void { window.print(); }
}
