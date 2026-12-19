import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';

import {
  CanalRadio, FAMILLES_RADIO, PageParcRadio, ParcRadioService, PlanCanauxRadio, PlanPartage, ReglagesMesh, lireErreur, telecharger,
} from '../../services/parc-radio.service';
import { EmplacementsMeshComponent, LigneEmplacement, versLignes, versSaisie } from './emplacements-mesh.component';
import { LiensMeshComponent } from './liens-mesh.component';
import { estMetropole, territoireActif } from '../../shared/utils/territoire';

/** Les 16 canaux PMR446 et les 40 canaux CB : le numéro suffit, la fréquence se déduit côté serveur. */
const FAMILLES_PLAN = FAMILLES_RADIO.filter(f => !f.code.startsWith('MESH'));
// ANZ (915-928 MHz) : Nouvelle-Calédonie, bande à confirmer localement (19/12/2026).
const REGIONS_MESHTASTIC = ['EU_868', 'EU_433', 'ANZ'];
const PRESETS_MESHTASTIC = ['LONG_FAST', 'LONG_MODERATE', 'LONG_SLOW', 'MEDIUM_FAST', 'MEDIUM_SLOW', 'SHORT_FAST', 'SHORT_SLOW'];

/**
 * Les plans de canaux : la liste des canaux à charger dans les radios (PMR446, CB, radioamateur,
 * PMR pro, DMR), les réglages mesh, l'export et l'import CHIRP.
 */
@Component({
  selector: 'app-plans-canaux',
  standalone: true,
  imports: [CommonModule, FormsModule, EmplacementsMeshComponent, LiensMeshComponent],
  template: `<div class="stocks-page sous-page">
    @if (erreur) { <p class="message erreur" role="alert">{{ erreur }}</p> }
    @if (message) { <p class="message" role="status">{{ message }}</p> }

    @if (plan; as pl) {
      <form class="fiche" (ngSubmit)="enregistrer()">
        <h2>{{ pl.id ? pl.nom + ' (v' + pl.version + ')' : 'Nouveau plan de canaux' }}
          @if (pl.par_defaut) { <small class="pastille">plan de la structure</small> }</h2>
        @if (pl.par_defaut) {
          <p class="note">Le plan de la structure range les canaux sur les radios des membres (préparation de la radio dans
            l'application) et sert aux radios sans plan désigné.</p>
        }
        @if (licence) { <p class="message erreur">{{ page.avertissement_licence }}</p> }
        @if (pl.id) {
          <div class="alignement">
            @if (pl.aligne_sur; as a) {
              <p>Aligné sur <strong>{{ a.nom }}</strong> ({{ a.institution_nom }}), copie de la version {{ a.version_copiee }}.
                @if (!a.a_jour) { <strong class="bas">Ce plan est passé en version {{ a.version }} : réalignez.</strong> }
                @if (!a.toujours_partage) { <span class="bas">Sa structure ne le partage plus.</span> }</p>
              <div class="actions">
                @if (a.toujours_partage) { <button type="button" class="btn-secondary" (click)="aligner()">Réaligner</button> }
                <button type="button" class="btn-secondary" (click)="detacher()">Ne plus suivre</button>
              </div>
            } @else {
              <div class="ligne">
                <label class="large">S'aligner sur le plan d'une autre structure
                  <select name="source" [(ngModel)]="source" (focus)="chargerPartages()">
                    <option [ngValue]="null">—</option>
                    @for (p of partages; track p.id) { <option [ngValue]="p.id">{{ p.institution_nom }} · {{ p.nom }} (v{{ p.version }})</option> }
                  </select></label>
                <button type="button" class="btn-secondary" [disabled]="!source" (click)="aligner()">S'aligner</button>
              </div>
              <p class="note">S'aligner recopie ses canaux, ses réglages et ses emplacements (le contenu actuel est remplacé) ;
                quand il change, « réaligner » recopie la nouvelle version.</p>
            }
            <label class="case"><input type="checkbox" name="partage" [(ngModel)]="pl.partage">
              Proposer ce plan aux autres structures (elles en recevront les clés des canaux privés)</label>
            @if (!pl.par_defaut) {
              <button type="button" class="lien" (click)="parDefaut()">En faire le plan de la structure</button>
            }
          </div>
        }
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

        <h3 class="titre-section">Emplacements Meshtastic <small>(0 = canal primaire, 1 à 7)</small></h3>
        <app-emplacements-mesh reseau="meshtastic" [lignes]="grilles.meshtastic" [canauxStructure]="page.canaux_structure?.meshtastic ?? []" />
        <h3 class="titre-section">Emplacements MeshCore <small>(0 à 39)</small></h3>
        <app-emplacements-mesh reseau="meshcore" [lignes]="grilles.meshcore" [canauxStructure]="page.canaux_structure?.meshcore ?? []" />
        <p class="note">« Selon la personne » : l'application met dans cet emplacement le canal de sa crise, de son équipe ou de sa
          commune. Les clés privées ne s'affichent jamais ici ; laissez le champ vide pour garder la clé enregistrée.</p>

        <p class="note">Changer un canal, un emplacement ou un réglage mesh fait passer le plan à la version suivante : les radios programmées avec l'ancienne apparaissent « à reprogrammer ».</p>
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
        @if (pl.id && pl.nb_emplacements_mesh) {
          <h3 class="titre-section">Programmer les radios mesh</h3>
          @defer (on interaction) { <app-liens-mesh [plan]="pl.id" /> } @placeholder { <button type="button" class="btn-secondary">Afficher les QR codes</button> }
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
            <td>{{ p.nom }}@if (p.par_defaut) { <small class="pastille">plan de la structure</small> }
              <small>version {{ p.version }}@if (p.description) { · {{ p.description }} }@if (p.licence) { · licence requise }
                @if (p.nb_emplacements_mesh) { · {{ p.nb_emplacements_mesh }} emplacement(s) mesh }
                @if (p.aligne_sur; as a) { · aligné sur {{ a.institution_nom }}@if (!a.a_jour) { <span class="bas">(à réaligner)</span> } }
                @if (p.partage) { · partagé }</small></td>
            <td class="num">{{ p.nb_canaux }}</td>
            <td class="num">{{ p.nb_radios }}@if (p.a_reprogrammer) { <small class="bas">{{ p.a_reprogrammer }} à reprogrammer</small> }</td>
            <td class="gestes">
              <button type="button" class="lien" (click)="ouvrir(p)">ouvrir</button>
              @if (!p.par_defaut) { <button type="button" class="lien" (click)="supprimer(p)">supprimer</button> }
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
  grilles: { meshtastic: LigneEmplacement[]; meshcore: LigneEmplacement[] } = { meshtastic: versLignes('meshtastic', []), meshcore: [] };
  partages: PlanPartage[] = [];
  source: string | null = null;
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
    this.grilles = { meshtastic: versLignes('meshtastic', []), meshcore: [] };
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
    this.grilles = {
      meshtastic: versLignes('meshtastic', d.emplacements_mesh?.meshtastic),
      meshcore: versLignes('meshcore', d.emplacements_mesh?.meshcore),
    };
    this.source = null;
  }

  chargerPartages(): void {
    if (this.partages.length) return;
    this.service.plansPartages(this.page.institution.id).subscribe({ next: p => this.partages = p, error: () => {} });
  }

  aligner(): void {
    const pl = this.plan;
    if (!pl?.id) return;
    const choisi = this.partages.find(p => p.id === this.source);
    const quoi = choisi ? `le plan « ${choisi.nom} » (${choisi.institution_nom})` : 'la dernière version du plan suivi';
    if (!confirm(`Recopier ${quoi} dans « ${pl.nom} » ? Ses canaux et emplacements actuels seront remplacés.`)) return;
    this.service.aligner(pl.id, this.source ?? undefined).subscribe({
      next: d => { this.message = `${d.nom} est aligné (version ${d.version}).`; this.erreur = ''; this.charger(d); this.change.emit(); },
      error: e => this.erreur = lireErreur(e, 'L’alignement n’a pas pu être fait.'),
    });
  }

  detacher(): void {
    const pl = this.plan;
    if (!pl?.id || !confirm('Ne plus suivre ce plan ? Le contenu actuel reste.')) return;
    this.service.detacher(pl.id).subscribe({
      next: d => { this.message = `${d.nom} ne suit plus d'autre plan.`; this.charger(d); this.change.emit(); },
      error: e => this.erreur = lireErreur(e, 'Le plan n’a pas pu être détaché.'),
    });
  }

  parDefaut(): void {
    const pl = this.plan;
    if (!pl?.id || !confirm(`Faire de « ${pl.nom} » le plan de la structure ? Les radios des membres seront préparées avec lui.`)) return;
    this.service.modifierPlan(pl.id, { par_defaut: true }).subscribe({
      next: d => { this.message = `${d.nom} est le plan de la structure.`; this.charger(d); this.change.emit(); },
      error: e => this.erreur = lireErreur(e, 'Le plan n’a pas pu être changé.'),
    });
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
    // Hors métropole, les réglages du territoire (19/12/2026 : préréglage australien en
    // Nouvelle-Calédonie, en attendant ceux du réseau local).
    const t = territoireActif();
    if (reseau === 'meshtastic') this.mesh.meshtastic = { region: t.region_meshtastic, preset: 'LONG_FAST', slot: null };
    else this.mesh.meshcore = estMetropole()
      ? { frequence: '869.618', bw: '62.5', sf: 8, cr: 8 }
      : { frequence: String(t.frequence_meshcore_mhz), bw: '250', sf: 10, cr: 5 };
  }

  enregistrer(): void {
    const pl = this.plan;
    if (!pl || !pl.nom?.trim() || this.envoi) return;
    this.envoi = true;
    const corps: Record<string, unknown> = {
      institution: this.page.institution.id, nom: pl.nom.trim(), description: pl.description ?? '', actif: pl.actif !== false,
      mesh: this.mesh,
      partage: !!pl.partage,
      emplacements_mesh: { meshtastic: versSaisie(this.grilles.meshtastic), meshcore: versSaisie(this.grilles.meshcore) },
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
