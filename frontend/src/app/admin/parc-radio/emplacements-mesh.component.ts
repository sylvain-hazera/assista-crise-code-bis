import { CommonModule } from '@angular/common';
import { Component, Input } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { COMMUNAUTAIRES, EmplacementMesh, ROLES_EMPLACEMENT } from '../../services/parc-radio.service';

export type Reseau = 'meshtastic' | 'meshcore';

/** Une ligne de la grille telle qu'on la saisit. `quoi` : « ROLE:equipe », « COMMUNAUTAIRE:Fr_EMCOM »,
 * « OUVERT », « PRIVE », « CANAL:<id> », ou vide. */
export interface LigneEmplacement {
  emplacement: number; quoi: string; nom: string; cle: string; generer: boolean; libelle: string; empreinte?: string;
}

export const MAXIMUM: Record<Reseau, number> = { meshtastic: 7, meshcore: 39 };
const NOM_MAX: Record<Reseau, number> = { meshtastic: 11, meshcore: 31 };

export function versLignes(reseau: Reseau, entrees: EmplacementMesh[] | undefined): LigneEmplacement[] {
  const lignes: LigneEmplacement[] = (entrees ?? []).map(e => ({
    emplacement: e.emplacement,
    quoi: e.genre === 'ROLE' ? `ROLE:${e.role}` : e.genre === 'COMMUNAUTAIRE' ? `COMMUNAUTAIRE:${e.code ?? e.nom}`
      : e.genre === 'CANAL' ? `CANAL:${e.canal}` : e.genre,
    nom: e.genre === 'OUVERT' || e.genre === 'PRIVE' ? e.nom : '',
    cle: '', generer: false, libelle: e.libelle && e.genre !== 'COMMUNAUTAIRE' && e.genre !== 'ROLE' ? e.libelle : '',
    empreinte: e.empreinte,
  }));
  if (reseau === 'meshtastic') {
    // Les 8 emplacements, toujours tous visibles.
    for (let n = 0; n <= MAXIMUM.meshtastic; n++) {
      if (!lignes.some(l => l.emplacement === n)) lignes.push(vide(n));
    }
  }
  return lignes.sort((a, b) => a.emplacement - b.emplacement);
}

export function versSaisie(lignes: LigneEmplacement[]): Record<string, unknown>[] {
  return lignes.filter(l => l.quoi).map(l => {
    const [genre, valeur] = l.quoi.split(':');
    const e: Record<string, unknown> = { emplacement: Number(l.emplacement), genre, libelle: l.libelle };
    if (genre === 'ROLE') e['role'] = valeur;
    if (genre === 'COMMUNAUTAIRE') e['nom'] = l.quoi.slice('COMMUNAUTAIRE:'.length);
    if (genre === 'CANAL') e['canal'] = valeur;
    if (genre === 'OUVERT' || genre === 'PRIVE') e['nom'] = l.nom;
    if (genre === 'PRIVE') { if (l.generer) e['generer'] = true; else if (l.cle.trim()) e['cle'] = l.cle.trim(); }
    return e;
  });
}

function vide(n: number): LigneEmplacement { return { emplacement: n, quoi: '', nom: '', cle: '', generer: false, libelle: '' }; }

/** La grille conseillée : celle que l'application propose déjà pour les canaux d'urgence. */
export function grilleConseillee(reseau: Reseau): LigneEmplacement[] {
  const l = (emplacement: number, quoi: string): LigneEmplacement => ({ ...vide(emplacement), quoi });
  if (reseau === 'meshtastic') {
    return versLignes('meshtastic', []).map(x => ({
      0: l(0, 'COMMUNAUTAIRE:DEFAUT'), 1: l(1, 'COMMUNAUTAIRE:Fr_Balise'), 4: l(4, 'ROLE:annonces'),
      5: l(5, 'ROLE:crise'), 6: l(6, 'ROLE:equipe'), 7: l(7, 'ROLE:commune'),
    } as Record<number, LigneEmplacement>)[x.emplacement] ?? x);
  }
  return [l(0, 'COMMUNAUTAIRE:Public'), l(36, 'ROLE:annonces'), l(37, 'ROLE:crise'), l(38, 'ROLE:equipe'), l(39, 'ROLE:commune')];
}

/**
 * La grille d'emplacements d'un réseau mesh dans un plan de canaux (17/12/2026) : ce que chaque
 * emplacement de la radio porte. Les rôles sont remplis par l'application pour chaque personne.
 */
@Component({
  selector: 'app-emplacements-mesh',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `<div class="stocks-page sous-page">
    <div class="liste">
      <table class="grille-mesh">
        <thead><tr><th>Empl.</th><th>Canal</th><th>Nom et clé</th><th>Libellé</th><th></th></tr></thead>
        <tbody>
          @for (l of lignes; track $index; let i = $index) {
            <tr [class.vide]="!l.quoi">
              <td>
                @if (reseau === 'meshtastic') {
                  <strong>{{ l.emplacement }}</strong>@if (l.emplacement === 0) { <small> primaire</small> }
                } @else {
                  <input type="number" class="court" [name]="reseau + '-n' + i" [(ngModel)]="l.emplacement" min="0" [max]="max"
                         [attr.aria-label]="'Numéro d’emplacement'">
                }
              </td>
              <td>
                <select [name]="reseau + '-q' + i" [(ngModel)]="l.quoi" [attr.aria-label]="'Contenu de l’emplacement ' + l.emplacement">
                  <option value="">— libre —</option>
                  <optgroup label="Rempli par l'application, pour chaque personne">
                    @for (r of roles; track r.code) { <option [value]="'ROLE:' + r.code">{{ r.libelle }}</option> }
                  </optgroup>
                  <optgroup label="Canaux communautaires">
                    @for (c of communautaires; track c.code) { <option [value]="'COMMUNAUTAIRE:' + c.code">{{ c.libelle }}</option> }
                  </optgroup>
                  <optgroup label="Canal de la structure">
                    <option value="OUVERT">Canal ouvert (clé tirée du nom)</option>
                    <option value="PRIVE">Canal privé (clé)</option>
                    @for (c of canauxStructure; track c.id) { <option [value]="'CANAL:' + c.id">{{ c.nom }}{{ c.ouvert ? ' (ouvert)' : '' }}</option> }
                    @if (canalInconnu(l); as id) { <option [value]="'CANAL:' + id">Canal suivi (autre structure)</option> }
                  </optgroup>
                </select>
              </td>
              <td>
                @if (l.quoi === 'OUVERT' || l.quoi === 'PRIVE') {
                  <input type="text" class="moyen" [name]="reseau + '-nom' + i" [(ngModel)]="l.nom" [maxlength]="nomMax"
                         [placeholder]="reseau === 'meshcore' && l.quoi === 'OUVERT' ? '#nom' : 'Nom'" aria-label="Nom du canal">
                }
                @if (l.quoi === 'PRIVE') {
                  <label class="case"><input type="checkbox" [name]="reseau + '-g' + i" [(ngModel)]="l.generer"> générer une clé</label>
                  @if (!l.generer) {
                    <input type="text" [name]="reseau + '-k' + i" [(ngModel)]="l.cle" autocomplete="off" spellcheck="false"
                           [placeholder]="l.empreinte ? 'clé gardée (empreinte ' + l.empreinte + ')' : (reseau === 'meshtastic' ? 'hex, base64 ou lien meshtastic.org/e/#' : '32 caractères hexadécimaux')"
                           aria-label="Clé du canal">
                  }
                }
                @if (l.quoi.startsWith('ROLE:')) { <small class="note">selon la personne</small> }
              </td>
              <td>
                @if (l.quoi && !l.quoi.startsWith('ROLE:') && !l.quoi.startsWith('COMMUNAUTAIRE:')) {
                  <input type="text" class="moyen" [name]="reseau + '-l' + i" [(ngModel)]="l.libelle" maxlength="40" placeholder="facultatif"
                         aria-label="Libellé">
                }
              </td>
              <td class="gestes">
                @if (reseau === 'meshcore') { <button type="button" class="lien" (click)="retirer(i)">retirer</button> }
                @else if (l.quoi) { <button type="button" class="lien" (click)="l.quoi = ''">vider</button> }
              </td>
            </tr>
          } @empty { <tr><td colspan="5" class="note">Aucun emplacement : ajoutez-en, ou partez de la grille conseillée.</td></tr> }
        </tbody>
      </table>
    </div>
    <div class="actions">
      @if (reseau === 'meshcore') { <button type="button" class="btn-secondary" (click)="ajouter()">+ emplacement</button> }
      <button type="button" class="btn-secondary" (click)="conseiller()">Grille conseillée</button>
    </div>
  </div>`,
  styleUrl: '../stocks/stocks.component.scss',
})
export class EmplacementsMeshComponent {
  @Input({ required: true }) reseau!: Reseau;
  @Input({ required: true }) lignes!: LigneEmplacement[];
  @Input() canauxStructure: { id: string; nom: string; ouvert: boolean }[] = [];

  readonly roles = ROLES_EMPLACEMENT;

  get communautaires() { return COMMUNAUTAIRES[this.reseau]; }
  get max(): number { return MAXIMUM[this.reseau]; }
  get nomMax(): number { return NOM_MAX[this.reseau]; }

  /** Un canal en base qui n'est pas à la structure (plan aligné sur une autre) : gardé tel quel. */
  canalInconnu(l: LigneEmplacement): string | null {
    if (!l.quoi.startsWith('CANAL:')) return null;
    const id = l.quoi.slice(6);
    return this.canauxStructure.some(c => c.id === id) ? null : id;
  }

  ajouter(): void {
    const pris = new Set(this.lignes.map(l => Number(l.emplacement)));
    let n = 1;
    while (pris.has(n) && n < this.max) n++;
    this.lignes.push(vide(n));
    this.lignes.sort((a, b) => a.emplacement - b.emplacement);
  }

  retirer(i: number): void { this.lignes.splice(i, 1); }

  conseiller(): void {
    if (this.lignes.some(l => l.quoi) && !confirm('Remplacer la grille par la grille conseillée ?')) return;
    this.lignes.splice(0, this.lignes.length, ...grilleConseillee(this.reseau));
  }
}
