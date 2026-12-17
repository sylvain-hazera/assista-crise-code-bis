import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';

import {
  CanalRadio, FAMILLES_RADIO, PageParcRadio, ParcRadioService, PlanCanauxRadio, ReglagesMesh, lireErreur, telecharger,
} from '../../services/parc-radio.service';

/** Les 16 canaux PMR446 et les 40 canaux CB : le numéro suffit, la fréquence se déduit côté serveur. */
const FAMILLES_PLAN = FAMILLES_RADIO.filter(f => !f.code.startsWith('MESH'));
const REGIONS_MESHTASTIC = ['EU_868', 'EU_433'];
const PRESETS_MESHTASTIC = ['LONG_FAST', 'LONG_MODERATE', 'LONG_SLOW', 'MEDIUM_FAST', 'MEDIUM_SLOW', 'SHORT_FAST', 'SHORT_SLOW'];

/**
 * Les plans de canaux : la liste des canaux à charger dans les radios (PMR446, CB, radioamateur,
 * PMR pro, DMR), les réglages mesh, l'export et l'import CHIRP.
 */
@Component({
  selector: 'app-plans-canaux',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `<div class="stocks-page sous-page">
    @if (erreur) { <p class="message erreur" role="alert">{{ erreur }}</p> }
    @if (message) { <p class="message" role="status">{{ message }}</p> }

    @if (plan; as pl) {
      <form class="fiche" (ngSubmit)="enregistrer()">
        <h2>{{ pl.id ? pl.nom + ' (v' + pl.version + ')' : 'Nouveau plan de canaux' }}</h2>
        @if (licence) { <p class="message erreur">{{ page.avertissement_licence }}</p> }
        <div class="ligne">
          <label class="large">Nom <span class="obligatoire">*</span><input type="text" name="nom" [(ngModel)]="pl.nom" placeholder="Plan DPS, Plan crue…"></label>
          <label class="large">Description <input type="text" name="description" [(ngModel)]="pl.description"></label>
          @if (pl.id) { <label class="case"><input type="checkbox" name="actif" [(ngModel)]="pl.actif"> En usage</label> }
        </div>

        <h3 class="titre-section">Canaux</h3>
        <div class="liste">
          <table>
            <thead><tr><th>N°</th><th>Nom</th><th>Famille</th><th>Canal ou fréquence (MHz)</th><th>Duplex</th><th>Mode</th><th>CTCSS émission / réception</th><th>DMR</th><th>Notes</th><th></th></tr></thead>
            <tbody>
              @for (c of canaux; track $index; let i = $index) {
                <tr>
                  <td><input type="number" class="court" [name]="'pos' + i" [(ngModel)]="c.position" min="1"></td>
                  <td><input type="text" class="moyen" [name]="'nom' + i" [(ngModel)]="c.nom" maxlength="16"></td>
                  <td><select [name]="'fam' + i" [(ngModel)]="c.famille" (change)="familleChangee(c)">
                    @for (f of familles; track f.code) { <option [value]="f.code">{{ f.libelle }}</option> }</select></td>
                  <td>
                    @if (c.famille === 'PMR446') {
                      <select [name]="'can' + i" [(ngModel)]="c.canal">@for (n of pmr; track n) { <option [ngValue]="n">Canal {{ n }}</option> }</select>
                    } @else if (c.famille === 'CB') {
                      <select [name]="'can' + i" [(ngModel)]="c.canal">@for (n of cb; track n) { <option [ngValue]="n">Canal {{ n }}</option> }</select>
                    } @else {
                      <input type="text" class="moyen" [name]="'freq' + i" [(ngModel)]="c.frequence" inputmode="decimal" placeholder="145.500">
                    }
                  </td>
                  <td>@if (c.famille !== 'PMR446' && c.famille !== 'CB') {
                    <select [name]="'dup' + i" [(ngModel)]="c.duplex"><option value="">simplex</option><option value="+">+</option><option value="-">−</option></select>
                    @if (c.duplex) { <input type="text" class="court" [name]="'dec' + i" [(ngModel)]="c.decalage" placeholder="0.600"> }
                  }</td>
                  <td><select [name]="'mode' + i" [(ngModel)]="c.mode">@for (m of modes(c); track m) { <option [value]="m">{{ m }}</option> }</select></td>
                  <td>@if (c.mode !== 'DMR') {
                    <input type="text" class="court" [name]="'ttx' + i" [(ngModel)]="c.tonalite_tx" placeholder="—">
                    <input type="text" class="court" [name]="'trx' + i" [(ngModel)]="c.tonalite_rx" placeholder="—">
                  }</td>
                  <td>@if (c.mode === 'DMR') {
                    <input type="number" class="court" [name]="'cc' + i" [(ngModel)]="c.dmr_couleur" placeholder="CC" min="0" max="15">
                    <input type="number" class="court" [name]="'ts' + i" [(ngModel)]="c.dmr_slot" placeholder="TS" min="1" max="2">
                    <input type="number" class="moyen" [name]="'tg' + i" [(ngModel)]="c.dmr_groupe" placeholder="Groupe">
                  }</td>
                  <td><input type="text" [name]="'com' + i" [(ngModel)]="c.commentaire">
                    @for (a of c.avertissements ?? []; track a) { <small class="reserve">{{ a }}</small> }</td>
                  <td class="gestes"><button type="button" class="lien" (click)="retirer(i)">retirer</button></td>
                </tr>
              } @empty { <tr><td colspan="10" class="note">Aucun canal : ajoutez-en, ou importez un fichier CHIRP.</td></tr> }
            </tbody>
          </table>
        </div>
        <div class="actions">
          <button type="button" class="btn-secondary" (click)="ajouter('PMR446')">+ canal PMR446</button>
          <button type="button" class="btn-secondary" (click)="ajouter('CB')">+ canal CB</button>
          <button type="button" class="btn-secondary" (click)="ajouter('AMATEUR')">+ autre canal</button>
          <button type="button" class="btn-secondary" (click)="pmr446Complet()">Les 16 canaux PMR446</button>
        </div>

        <h3 class="titre-section">Réseaux mesh</h3>
        <div class="ligne">
          <label class="case"><input type="checkbox" name="mt" [ngModel]="!!mesh.meshtastic" (ngModelChange)="basculerMesh('meshtastic', $event)"> Meshtastic</label>
          @if (mesh.meshtastic; as mt) {
            <label>Région <select name="mt-region" [(ngModel)]="mt.region">@for (r of regions; track r) { <option [value]="r">{{ r }}</option> }</select></label>
            <label>Préréglage <select name="mt-preset" [(ngModel)]="mt.preset">@for (p of presets; track p) { <option [value]="p">{{ p }}</option> }</select></label>
            <label>Emplacement (slot) <input type="number" name="mt-slot" [(ngModel)]="mt.slot" placeholder="auto"></label>
          }
        </div>
        <div class="ligne">
          <label class="case"><input type="checkbox" name="mc" [ngModel]="!!mesh.meshcore" (ngModelChange)="basculerMesh('meshcore', $event)"> MeshCore</label>
          @if (mesh.meshcore; as mc) {
            <label>Fréquence (MHz) <input type="text" name="mc-f" [(ngModel)]="mc.frequence"></label>
            <label>Largeur (kHz) <input type="text" name="mc-bw" [(ngModel)]="mc.bw"></label>
            <label>SF <input type="number" name="mc-sf" [(ngModel)]="mc.sf" min="5" max="12"></label>
            <label>CR <input type="number" name="mc-cr" [(ngModel)]="mc.cr" min="5" max="8"></label>
          }
        </div>
        <p class="note">Changer un canal ou un réglage mesh fait passer le plan à la version suivante : les radios programmées avec l'ancienne apparaissent « à reprogrammer ».</p>
        <div class="actions">
          <button type="submit" class="btn-primary" [disabled]="envoi || !pl.nom?.trim()">Enregistrer</button>
          <button type="button" class="btn-secondary" (click)="plan = null">Fermer</button>
          @if (pl.id) {
            <span class="espace"></span>
            <button type="button" class="btn-secondary" (click)="exporter()">Exporter pour CHIRP</button>
            <label class="btn-secondary depot-photo">Importer un fichier CHIRP
              <input type="file" accept=".csv,text/csv" hidden (change)="importer($event)"></label>
            <label class="case"><input type="checkbox" name="remplacer" [(ngModel)]="remplacer"> remplacer les canaux</label>
          }
        </div>
        @if (erreursImport.length) {
          <ul class="erreurs">@for (e of erreursImport; track $index) { <li>Ligne {{ e.ligne }} : {{ e.message }}</li> }</ul>
        }
      </form>
    } @else {
      <div class="barre">
        <button type="button" class="btn-primary" (click)="nouveau()"><span class="material-icons">add</span> Nouveau plan de canaux</button>
      </div>
    }

    <table class="liste">
      <thead><tr><th>Plan</th><th>Canaux</th><th>Radios</th><th></th></tr></thead>
      <tbody>
        @for (p of page.plans; track p.id) {
          <tr [class.inactif]="!p.actif">
            <td>{{ p.nom }} <small>version {{ p.version }}@if (p.description) { · {{ p.description }} }@if (p.licence) { · licence requise }</small></td>
            <td class="num">{{ p.nb_canaux }}</td>
            <td class="num">{{ p.nb_radios }}@if (p.a_reprogrammer) { <small class="bas">{{ p.a_reprogrammer }} à reprogrammer</small> }</td>
            <td class="gestes">
              <button type="button" class="lien" (click)="ouvrir(p)">ouvrir</button>
              <button type="button" class="lien" (click)="supprimer(p)">supprimer</button>
            </td>
          </tr>
        } @empty { <tr><td colspan="4" class="note">Aucun plan de canaux pour l'instant.</td></tr> }
      </tbody>
    </table>
  </div>
  `,
  styleUrl: '../stocks/stocks.component.scss',
})
export class PlansCanauxComponent {
  @Input({ required: true }) page!: PageParcRadio;
  @Output() change = new EventEmitter<void>();

  readonly familles = FAMILLES_PLAN;
  readonly regions = REGIONS_MESHTASTIC;
  readonly presets = PRESETS_MESHTASTIC;
  readonly pmr = Array.from({ length: 16 }, (_, i) => i + 1);
  readonly cb = Array.from({ length: 40 }, (_, i) => i + 1);

  plan: Partial<PlanCanauxRadio> | null = null;
  canaux: CanalRadio[] = [];
  mesh: ReglagesMesh = {};
  remplacer = false;
  envoi = false;
  erreur = '';
  message = '';
  erreursImport: { ligne: number; message: string }[] = [];

  constructor(private service: ParcRadioService) {}

  get licence(): boolean { return this.canaux.some(c => FAMILLES_RADIO.find(f => f.code === c.famille)?.licence); }

  modes(c: CanalRadio): string[] {
    if (c.famille === 'DMR') return ['DMR'];
    if (c.famille === 'CB') return ['AM', 'FM', 'USB', 'LSB'];
    if (c.famille === 'PMR446') return ['NFM', 'DMR'];
    return ['FM', 'NFM', 'AM', 'USB', 'LSB', 'DMR'];
  }

  nouveau(): void {
    this.message = ''; this.erreur = ''; this.erreursImport = [];
    this.plan = { nom: '', description: '', actif: true };
    this.canaux = [];
    this.mesh = {};
  }

  ouvrir(p: PlanCanauxRadio): void {
    this.message = ''; this.erreur = ''; this.erreursImport = [];
    this.service.plan(p.id).subscribe({
      next: d => this.charger(d),
      error: e => this.erreur = lireErreur(e, 'Le plan n’a pas pu être lu.'),
    });
  }

  private charger(d: PlanCanauxRadio): void {
    this.plan = d;
    this.canaux = (d.canaux ?? []).map(c => ({ ...c }));
    this.mesh = JSON.parse(JSON.stringify(d.mesh ?? {}));
  }

  private vierge(famille: string, position: number): CanalRadio {
    return {
      position, nom: '', famille, frequence: '', canal: famille === 'PMR446' || famille === 'CB' ? 1 : null, duplex: '', decalage: null,
      mode: famille === 'CB' ? 'AM' : famille === 'PMR446' ? 'NFM' : famille === 'DMR' ? 'DMR' : 'FM',
      tonalite_tx: null, tonalite_rx: null, dcs_tx: null, dcs_rx: null, dcs_polarite: '', puissance: '',
      dmr_couleur: famille === 'DMR' ? 1 : null, dmr_slot: famille === 'DMR' ? 1 : null, dmr_groupe: null, commentaire: '',
    };
  }

  private suivante(): number { return Math.max(0, ...this.canaux.map(c => Number(c.position) || 0)) + 1; }

  ajouter(famille: string): void { this.canaux.push(this.vierge(famille, this.suivante())); }

  pmr446Complet(): void {
    const presents = new Set(this.canaux.filter(c => c.famille === 'PMR446').map(c => c.canal));
    for (const n of this.pmr) {
      if (presents.has(n)) continue;
      const c = this.vierge('PMR446', this.suivante());
      c.canal = n; c.nom = `PMR ${n}`;
      this.canaux.push(c);
    }
  }

  familleChangee(c: CanalRadio): void {
    const v = this.vierge(c.famille, c.position);
    Object.assign(c, { canal: v.canal, mode: v.mode, duplex: '', decalage: null, dmr_couleur: v.dmr_couleur, dmr_slot: v.dmr_slot });
  }

  retirer(i: number): void { this.canaux.splice(i, 1); }

  basculerMesh(reseau: 'meshtastic' | 'meshcore', actif: boolean): void {
    if (!actif) { delete this.mesh[reseau]; return; }
    if (reseau === 'meshtastic') this.mesh.meshtastic = { region: 'EU_868', preset: 'LONG_FAST', slot: null };
    else this.mesh.meshcore = { frequence: '869.618', bw: '62.5', sf: 8, cr: 8 };
  }

  enregistrer(): void {
    const pl = this.plan;
    if (!pl || !pl.nom?.trim() || this.envoi) return;
    this.envoi = true;
    const corps: Record<string, unknown> = {
      institution: this.page.institution.id, nom: pl.nom.trim(), description: pl.description ?? '', actif: pl.actif !== false,
      mesh: this.mesh,
      canaux: this.canaux.map(c => ({
        ...c, frequence: c.famille === 'PMR446' || c.famille === 'CB' ? '' : c.frequence,
        canal: c.famille === 'PMR446' || c.famille === 'CB' ? c.canal : null,
      })),
    };
    const fin = (d: PlanCanauxRadio) => {
      this.envoi = false; this.erreur = '';
      this.message = `${d.nom} enregistré (version ${d.version}).`;
      this.charger(d);
      this.change.emit();
    };
    const echec = (e: unknown) => { this.envoi = false; this.erreur = lireErreur(e, 'Le plan n’a pas pu être enregistré.'); };
    if (pl.id) this.service.modifierPlan(pl.id, corps).subscribe({ next: fin, error: echec });
    else this.service.creerPlan(corps).subscribe({ next: fin, error: echec });
  }

  supprimer(p: PlanCanauxRadio): void {
    if (!confirm(`Supprimer le plan « ${p.nom} » ? Les radios qui l'utilisent n'auront plus de plan.`)) return;
    this.service.supprimerPlan(p.id).subscribe({
      next: () => { this.message = `${p.nom} supprimé.`; if (this.plan?.id === p.id) this.plan = null; this.change.emit(); },
      error: e => this.erreur = lireErreur(e, 'Le plan n’a pas pu être supprimé.'),
    });
  }

  exporter(): void {
    const pl = this.plan;
    if (!pl?.id) return;
    this.service.exporterChirp(pl.id).subscribe({
      next: b => telecharger(b, `${pl.nom}.csv`),
      error: e => this.erreur = lireErreur(e, 'L’export n’a pas pu être fait.'),
    });
  }

  importer(evt: Event): void {
    const input = evt.target as HTMLInputElement;
    const fichier = input.files?.[0];
    const pl = this.plan;
    if (!fichier || !pl?.id) return;
    fichier.text().then(contenu => {
      this.service.importerChirp(pl.id!, contenu, this.remplacer ? 'remplacer' : 'ajouter').subscribe({
        next: r => {
          this.erreursImport = r.erreurs;
          this.message = `${r.importes} canal(aux) importé(s)` + (r.erreurs.length ? `, ${r.erreurs.length} ligne(s) écartée(s).` : '.');
          this.charger(r.plan);
          this.change.emit();
        },
        error: e => this.erreur = lireErreur(e, 'L’import n’a pas pu être fait.'),
      });
      input.value = '';
    });
  }
}
