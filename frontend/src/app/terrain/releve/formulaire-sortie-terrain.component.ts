import { Component, EventEmitter, Input, OnInit, Output, inject } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { LigneReleve, Releve } from '../../pages/mon-releve/mon-releve.component';
import { ReleveTerrainService } from './releve-terrain.service';
import { decimal, entier, kmCompteurs } from './ouvrir-fichier';
import { enLocal } from './regles-releve';

/** Une sortie en cours de saisie ; les heures en `AAAA-MM-JJTHH:MM`, à l'heure du téléphone. */
export interface BrouillonTerrain {
  id?: string;
  /** « c:<crise> » ou « m:<manifestation> ». */
  cible: string;
  equipe: string;
  parti_le: string;
  rentre_le: string;
  depart_de: string;
  retour_a: string;
  vehicule_personnel: string;
  /** Le type de véhicule quand ce n'est pas un des miens (AUCUN, VOITURE, DEUX_ROUES). */
  vehicule: string;
  lieu_depart: string;
  lieu_arrivee: string;
  motif: string;
  aller_retour: boolean;
  compteur_depart: string;
  compteur_arrivee: string;
  kilometres: string;
}

export function brouillonVide(r: Releve): BrouillonTerrain {
  const cibles = [...r.crises.map(c => `c:${c.id}`), ...(r.manifestations ?? []).map(m => `m:${m.id}`)];
  return {
    cible: cibles.length === 1 ? cibles[0] : '', equipe: r.equipes.length === 1 ? r.equipes[0].id : '',
    parti_le: '', rentre_le: '', depart_de: 'DOMICILE', retour_a: 'DOMICILE',
    vehicule_personnel: r.mes_vehicules?.length === 1 ? r.mes_vehicules[0].id : '', vehicule: 'AUCUN',
    lieu_depart: '', lieu_arrivee: '', motif: '', aller_retour: true, compteur_depart: '', compteur_arrivee: '', kilometres: '',
  };
}

export function brouillonDepuis(l: LigneReleve): BrouillonTerrain {
  return {
    id: l.id, cible: l.manifestation ? `m:${l.manifestation}` : `c:${l.crise}`, equipe: l.equipe ?? '',
    parti_le: enLocal(l.parti_le), rentre_le: enLocal(l.rentre_le), depart_de: l.depart_de || 'DOMICILE',
    retour_a: l.retour_a || l.depart_de || 'DOMICILE', vehicule_personnel: l.vehicule_personnel ?? '', vehicule: l.vehicule || 'AUCUN',
    lieu_depart: l.lieu_depart ?? '', lieu_arrivee: l.lieu_arrivee ?? '', motif: l.motif ?? '', aller_retour: l.aller_retour !== false,
    compteur_depart: l.compteur_depart ?? '', compteur_arrivee: l.compteur_arrivee ?? '', kilometres: l.kilometres ?? '',
  };
}

/**
 * Le corps de `mon-releve/` (POST) ou `mon-releve/<id>/` (PATCH), comme l'application Android.
 * `origine` : la ligne telle qu'elle était, pour une correction. Les heures et les lieux de départ
 * ou de retour inchangés ne partent pas : le serveur marquerait sinon les heures « complétées à la
 * main » alors qu'on n'a touché qu'au trajet.
 */
export function corpsSortie(b: BrouillonTerrain, origine: BrouillonTerrain | null = null): Record<string, unknown> {
  const corps: Record<string, unknown> = {};
  if (!b.id) {
    const [genre, id] = b.cible.split(':');
    if (genre === 'm') corps['manifestation'] = id;
    else { corps['crise'] = id; corps['equipe'] = b.equipe || null; }
  }
  // Le téléphone convertit son heure en instant universel : le serveur n'a pas à deviner le fuseau.
  if (!origine || b.parti_le !== origine.parti_le) corps['parti_le'] = new Date(b.parti_le).toISOString();
  if (!origine || b.rentre_le !== origine.rentre_le) corps['rentre_le'] = new Date(b.rentre_le).toISOString();
  if (!origine || b.depart_de !== origine.depart_de) corps['depart_de'] = b.depart_de;
  if (!origine || b.retour_a !== origine.retour_a) corps['retour_a'] = b.retour_a;
  const parCompteurs = kmCompteurs(b.compteur_depart, b.compteur_arrivee);
  Object.assign(corps, {
    vehicule_personnel: b.vehicule_personnel, vehicule: b.vehicule_personnel ? null : b.vehicule,
    lieu_depart: b.lieu_depart.trim(), lieu_arrivee: b.lieu_arrivee.trim(), motif: b.motif.trim(), aller_retour: b.aller_retour,
    compteur_depart: entier(b.compteur_depart), compteur_arrivee: entier(b.compteur_arrivee),
    kilometres: parCompteurs !== null ? String(parCompteurs) : b.kilometres.trim(),
  });
  return corps;
}

/**
 * Ajouter une sortie oubliée, ou corriger une sortie (28/11/2026), comme dans l'application
 * Android : les sélecteurs de date et d'heure de l'iPhone, et en bas l'activité de la période —
 * « le dossier a été pris en charge à 14 h 10 » — pour retrouver ses heures. Une correction ne
 * change ni l'activité ni l'équipe.
 */
@Component({
  selector: 'app-formulaire-sortie-terrain',
  imports: [DatePipe, FormsModule],
  template: `
    <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-sortie">
      <div class="page">
        <div class="tete">
          <h2 id="titre-sortie">{{ b.id ? 'Corriger la sortie' : 'Ajouter une sortie oubliée' }}</h2>
          <button type="button" class="lien" [disabled]="envoi" (click)="fermer.emit()">Annuler</button>
        </div>
        @if (!b.id) {
          <label>Crise ou manifestation
            <select [(ngModel)]="b.cible">
              <option value="">— choisir —</option>
              @for (c of cibles(); track c.code) { <option [value]="c.code">{{ c.nom }}</option> }
            </select></label>
          @if (b.cible.startsWith('c:') && releve.equipes.length) {
            <label>Équipe
              <select [(ngModel)]="b.equipe">
                <option value="">— sans équipe —</option>
                @for (q of releve.equipes; track q.id) { <option [value]="q.id">{{ q.nom }}</option> }
              </select></label>
          }
        } @else {
          <p class="activite-choisie">{{ nomCible() }}</p>
        }

        <h3>Heures</h3>
        <label>Départ <input type="datetime-local" [(ngModel)]="b.parti_le"></label>
        <label>Départ de
          <select [(ngModel)]="b.depart_de">
            @for (l of lieux(); track l.code) { <option [value]="l.code">{{ l.libelle }}</option> }
          </select></label>
        <label>Retour <input type="datetime-local" [(ngModel)]="b.rentre_le" [min]="b.parti_le"></label>
        <label>Retour à
          <select [(ngModel)]="b.retour_a">
            @for (l of lieux(); track l.code) { <option [value]="l.code">{{ l.libelle }}</option> }
          </select></label>

        <h3>Déplacement (facultatif)</h3>
        <label>Véhicule
          <select [(ngModel)]="b.vehicule_personnel">
            <option value="">— aucun de mes véhicules —</option>
            @for (v of releve.mes_vehicules ?? []; track v.id) { <option [value]="v.id">{{ v.designation }}</option> }
          </select></label>
        @if (!b.vehicule_personnel) {
          <label>Type de véhicule
            <select [(ngModel)]="b.vehicule">
              <option value="AUCUN">Sans véhicule personnel</option>
              <option value="VOITURE">Voiture</option>
              <option value="DEUX_ROUES">Moto, scooter</option>
            </select></label>
        }
        <label>Lieu de départ <input type="text" maxlength="200" [(ngModel)]="b.lieu_depart"></label>
        <label>Lieu d'arrivée <input type="text" maxlength="200" [(ngModel)]="b.lieu_arrivee"></label>
        <label class="case"><input type="checkbox" [(ngModel)]="b.aller_retour"> Aller-retour</label>
        <label>Motif <input type="text" maxlength="300" [(ngModel)]="b.motif"></label>
        <div class="deux">
          <label>Compteur départ <input type="text" inputmode="numeric" maxlength="9" [ngModel]="b.compteur_depart" (ngModelChange)="b.compteur_depart = ent($event)"></label>
          <label>Compteur arrivée <input type="text" inputmode="numeric" maxlength="9" [ngModel]="b.compteur_arrivee" (ngModelChange)="b.compteur_arrivee = ent($event)"></label>
        </div>
        @if (parCompteurs() !== null) {
          <label>Kilomètres aller-retour <input type="text" [value]="parCompteurs()" disabled><small>Calculés d'après les compteurs</small></label>
        } @else {
          <label>Kilomètres aller-retour <input type="text" inputmode="decimal" maxlength="7" [ngModel]="b.kilometres" (ngModelChange)="b.kilometres = dec($event)"></label>
        }

        @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
        <button type="button" class="principal" [disabled]="envoi" (click)="enregistrer()">{{ b.id ? 'Enregistrer la correction' : 'Ajouter la sortie' }}</button>
        <p class="discret">Une ligne complétée ou corrigée à la main est marquée comme telle pour votre encadrement.</p>

        @if (reperes().length) {
          <h3>Retrouver ses heures</h3>
          <p class="discret">Touchez une ligne : elle remplit le départ, puis le retour.</p>
          <ul class="reperes">
            @for (a of reperes(); track $index) {
              <li><button type="button" [class.moi]="a.source === 'moi'" (click)="reprendre(a.quand)">
                <time>{{ a.quand | date:'d/MM HH:mm' }}</time> {{ a.quoi }}@if (a.equipe) { — {{ a.equipe }} }</button></li>
            }
          </ul>
        }
      </div>
    </div>
  `,
  styles: [`
    .voile { position: fixed; inset: 0; z-index: 1000; background: var(--ac-bg, var(--ac-surface, #fff)); color: var(--ac-text, #1f2937); overflow-y: auto; }
    .page { display: flex; flex-direction: column; gap: 8px; max-width: 40rem; margin: 0 auto;
            padding: calc(12px + env(safe-area-inset-top)) 16px calc(24px + env(safe-area-inset-bottom)); }
    .tete { display: flex; align-items: center; gap: 8px; }
    h2 { flex: 1; font-size: 1.15rem; margin: 0; }
    h3 { font-size: .95rem; margin: 8px 0 0; }
    p { margin: 0; }
    .activite-choisie { font-weight: 600; }
    label { display: flex; flex-direction: column; gap: 3px; font-size: .82rem; color: var(--ac-text-muted, #6b7280); }
    label.case { flex-direction: row; align-items: center; gap: 8px; color: inherit; font-size: .9rem; }
    select, input[type=text], input[type=datetime-local] { font: inherit; font-size: 16px; padding: 10px; border-radius: 8px; min-height: 44px;
             box-sizing: border-box; width: 100%; border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-text, #1f2937); }
    input:disabled { opacity: .7; }
    small { color: var(--ac-text-muted, #6b7280); }
    .deux { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .82rem; }
    .erreur { color: var(--ac-red-text, #b91c1c); font-size: .88rem; }
    .principal { min-height: 44px; border: 0; border-radius: 10px; padding: 12px; font: inherit; font-weight: 600; cursor: pointer;
                 background: var(--brand-primary, #2563eb); color: #fff; margin-top: 6px; }
    .principal:disabled { opacity: .6; }
    .lien { min-height: 44px; border: 0; background: none; font: inherit; font-weight: 600; color: var(--brand-primary, #2563eb); cursor: pointer; }
    .reperes { list-style: none; margin: 0; padding: 0; }
    .reperes button { display: block; width: 100%; text-align: left; padding: 8px 0; border: 0; border-bottom: 1px solid var(--ac-border, #e5e7eb);
                      background: none; font: inherit; font-size: .85rem; color: var(--ac-text-muted, #6b7280); cursor: pointer; }
    .reperes button.moi { color: var(--ac-text, #1f2937); }
    time { font-variant-numeric: tabular-nums; margin-right: 6px; }
  `],
})
export class FormulaireSortieTerrainComponent implements OnInit {
  private service = inject(ReleveTerrainService);
  @Input({ required: true }) releve!: Releve;
  @Input({ required: true }) initial!: BrouillonTerrain;
  @Output() fermer = new EventEmitter<void>();
  @Output() enregistre = new EventEmitter<void>();

  b!: BrouillonTerrain;
  envoi = false;
  erreur = '';
  readonly ent = (v: string) => entier(v);
  readonly dec = (v: string) => decimal(v);

  ngOnInit(): void { this.b = { ...this.initial }; }

  cibles(): { code: string; nom: string }[] {
    return [...this.releve.crises.map(c => ({ code: `c:${c.id}`, nom: c.nom })),
            ...(this.releve.manifestations ?? []).map(m => ({ code: `m:${m.id}`, nom: m.nom }))];
  }

  nomCible(): string {
    return this.cibles().find(c => c.code === this.b.cible)?.nom ?? '';
  }

  lieux(): { code: string; libelle: string }[] {
    const l = this.releve.lieux.map(x => ({ code: x.code, libelle: x.libelle.split(' (')[0] }));
    return l.length ? l : [{ code: 'DOMICILE', libelle: 'Domicile' }, { code: 'HEBERGEMENT', libelle: 'Hébergement' }];
  }

  parCompteurs(): number | null { return kmCompteurs(this.b.compteur_depart, this.b.compteur_arrivee); }

  reperes(): Releve['activite'] { return (this.releve.activite ?? []).filter(a => a.heure).slice(0, 80); }

  reprendre(quand: string): void {
    const local = enLocal(quand);
    if (!local) return;
    if (!this.b.parti_le) this.b.parti_le = local; else this.b.rentre_le = local;
  }

  enregistrer(): void {
    if (!this.b.id && !this.b.cible) { this.erreur = 'Choisissez la crise ou la manifestation.'; return; }
    if (!this.b.parti_le || !this.b.rentre_le) { this.erreur = 'Indiquez le départ et le retour.'; return; }
    // L'ordre des heures, le recouvrement : le serveur le dit.
    this.envoi = true;
    this.erreur = '';
    this.service.enregistrerSortie(corpsSortie(this.b, this.b.id ? this.initial : null), this.b.id).subscribe({
      next: () => { this.envoi = false; this.enregistre.emit(); },
      error: (err) => { this.envoi = false; this.erreur = err?.error?.detail || "La ligne n'a pas pu être enregistrée."; },
    });
  }
}
