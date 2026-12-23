import { Component, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { EMPTY, Observable, finalize } from 'rxjs';

import { Bouteille, DispositifService, Hygiene, Rearmement, Vehicule } from '../../services/dispositif.service';
import { ControleVehiculeComponent } from '../../shared/components/vehicules/controle-vehicule.component';
import { SchemaVehiculeComponent } from '../../shared/components/vehicules/schema-vehicule.component';
import { lireEtiquetteNfc, nfcDisponible, vehiculeDepuisAdresse } from '../../services/etiquette-nfc';

/**
 * Les véhicules de mon association, sur le téléphone (16/12/2026), comme l'écran de
 * l'application Android : l'état de chacun, le contrôle avant départ (ouvert aussi par
 * l'étiquette QR collée dans la cabine), et signaler une anomalie.
 */
@Component({
  selector: 'app-terrain-vehicules',
  imports: [DatePipe, FormsModule, RouterLink, ControleVehiculeComponent, SchemaVehiculeComponent],
  template: `
    <div class="entete">
      <a [routerLink]="vehiculeId() ? '/terrain/vehicules' : '/terrain/moi'" class="retour" aria-label="Retour">
        <span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <h1>{{ choisi()?.indicatif ?? 'Véhicules' }}</h1>
    </div>
    @if (message()) { <p class="message" role="status">{{ message() }}</p> }
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }

    @if (!vehiculeId()) {
      <div class="boutons">
        <a routerLink="/terrain/qr" class="secondaire"><span class="material-icons" aria-hidden="true">qr_code_scanner</span> Scanner l'étiquette du véhicule</a>
        @if (nfc) {
          <button type="button" class="secondaire" (click)="lireNfc()"><span class="material-icons" aria-hidden="true">nfc</span>
            {{ nfcEnAttente() ? 'Approchez la puce…' : 'Lire la puce NFC du véhicule' }}</button>
        }
      </div>
      <ul class="cartes">
        @for (v of vehicules(); track v.id) {
          <li>
            <a [routerLink]="['/terrain/vehicule', v.id]" class="carte">
              <strong>{{ v.indicatif }}</strong> <span class="discret">{{ v.modele_nom }}@if (v.base_nom) { · {{ v.base_nom }} }</span>
              <span class="etat" [attr.data-etat]="v.etat.code">{{ v.etat.libelle }}</span>
              <small class="discret">@if (v.dernier_controle) { Contrôlé le {{ v.dernier_controle.date | date:'dd/MM HH:mm' }} }
                @else { Jamais contrôlé }@if (v.anomalies_ouvertes.total) { · {{ v.anomalies_ouvertes.total }} anomalie(s) }</small>
            </a>
          </li>
        } @empty { <li class="discret">Aucun véhicule dans vos associations.</li> }
      </ul>
    } @else if (choisi(); as v) {
      <p><span class="etat" [attr.data-etat]="v.etat.code">{{ v.etat.libelle }}</span>
        <span class="discret">{{ v.modele_nom }}@if (v.immatriculation) { · {{ v.immatriculation }} }</span></p>
      @if (mode() === 'controle') {
        <app-controle-vehicule [vehiculeId]="v.id" [section]="section()" (termine)="controleFait($event)"></app-controle-vehicule>
      } @else if (mode() === 'anomalie') {
        <form class="anomalie" (ngSubmit)="signaler(v)">
          <app-schema-vehicule [zone]="zone" (zoneChange)="zone = $event"></app-schema-vehicule>
          <label>Ce qui ne va pas <textarea [(ngModel)]="libelle" name="lib" rows="3" required></textarea></label>
          <label class="secondaire photo"><input type="file" accept="image/*" capture="environment" hidden (change)="prendrePhoto($event)">
            <span class="material-icons" aria-hidden="true">photo_camera</span> {{ photo ? 'Photo prise ✓' : 'Prendre une photo' }}</label>
          <label class="case"><input type="checkbox" [(ngModel)]="bloquante" name="blq"> Le véhicule ne doit pas partir</label>
          <button type="submit" class="principal" [disabled]="!libelle.trim()">Signaler</button>
          <button type="button" class="secondaire" (click)="mode.set(null)">Annuler</button>
        </form>
      } @else if (mode() === 'rearmement') {
        @if (rearmement(); as r) {
          <p class="discret">Ce qui manque à bord, pris dans {{ r.depuis_nom || 'le local du véhicule' }} :</p>
          <ul class="cartes">
            @for (l of r.lignes; track l.point) {
              <li class="carte">{{ l.designation }} : il manque {{ l.manque }} {{ l.unite }}
                @if (l.disponible !== null) { <small class="discret">{{ l.disponible }} au local</small> }</li>
            } @empty { <li class="discret">La dotation est complète.</li> }
          </ul>
          @if (r.lignes.length && r.depuis) { <button type="button" class="principal" (click)="rearmer(v)">Réarmer</button> }
          @if (r.lignes.length && !r.depuis) { <p class="alerte">Ce véhicule n'a pas de local : le bureau le précise sur sa fiche.</p> }
        }
        <button type="button" class="secondaire" (click)="mode.set(null)">Retour</button>
      } @else if (mode() === 'hygiene') {
        @if (hygiene(); as h) {
          <ul class="cartes">
            @for (p of h.protocoles; track p.id) {
              <li class="carte"><strong>{{ p.libelle }}</strong>
                <span class="etat" [attr.data-etat]="p.echeance.etat === 'du' ? 'DU' : 'DISPONIBLE'">{{ p.echeance.etat === 'du' ? 'À faire' : 'À jour' }}</span>
                @if (p.consignes) { <small class="discret">{{ p.consignes }}</small> }
                <button type="button" class="principal plein" (click)="hygieneFaite(v, p.id)">Fait, je signe</button></li>
            } @empty { <li class="discret">Aucun protocole d'hygiène pour ce véhicule.</li> }
          </ul>
          <label class="champ">Produits utilisés <input [(ngModel)]="produits" name="prod" placeholder="facultatif"></label>
        }
        <button type="button" class="secondaire" (click)="mode.set(null)">Retour</button>
      } @else if (mode() === 'bouteilles') {
        @if (bouteilles(); as b) {
          <ul class="cartes">
            @for (x of b.a_bord; track x.id) {
              <li class="carte"><strong>{{ x.gaz_libelle }} {{ x.numero || x.designation }}</strong>
                <small class="discret">@if (x.pression_bar !== null) { {{ x.pression_bar }} bar } @else { jamais relevée } · minimum {{ x.pression_min }} bar</small>
                <input type="number" inputmode="numeric" min="0" max="400" [(ngModel)]="pressions[x.id]" [name]="'p' + x.id" placeholder="bar lus" aria-label="Pression lue">
                <button type="button" class="secondaire" (click)="releverPression(v, x.id)">Noter</button></li>
            } @empty { <li class="discret">Aucune bouteille à bord.</li> }
          </ul>
        }
        <button type="button" class="secondaire" (click)="mode.set(null)">Retour</button>
      } @else if (mode() === 'carnet') {
        <form class="anomalie" (ngSubmit)="noterAuCarnet(v)">
          <label>Motif (DPS, transport, plein…) <input [(ngModel)]="trajet.motif" name="tm"></label>
          <label>Compteur au départ <input type="number" inputmode="numeric" [(ngModel)]="trajet.km_depart" name="tkd"></label>
          <label>Compteur à l'arrivée <input type="number" inputmode="numeric" [(ngModel)]="trajet.km_arrivee" name="tka"></label>
          <label>Plein : litres <input inputmode="decimal" [(ngModel)]="trajet.litres" name="tl"></label>
          <label>Montant du plein (€) <input inputmode="decimal" [(ngModel)]="trajet.montant" name="tmo"></label>
          <button type="submit" class="principal">Noter au carnet</button>
          <button type="button" class="secondaire" (click)="mode.set(null)">Annuler</button>
        </form>
      } @else {
        <div class="boutons">
          <button type="button" class="principal" (click)="mode.set('controle')">
            <span class="material-icons" aria-hidden="true">fact_check</span> Contrôle avant départ</button>
          <button type="button" class="secondaire" (click)="mode.set('anomalie')">
            <span class="material-icons" aria-hidden="true">report_problem</span> Signaler une anomalie</button>
          <button type="button" class="secondaire" (click)="ouvrirRearmement(v)">
            <span class="material-icons" aria-hidden="true">inventory_2</span> Réarmer après la sortie</button>
          <button type="button" class="secondaire" (click)="mode.set('carnet')">
            <span class="material-icons" aria-hidden="true">local_gas_station</span> Carnet de bord : trajet ou plein</button>
          <button type="button" class="secondaire" (click)="ouvrirHygiene(v)">
            <span class="material-icons" aria-hidden="true">sanitizer</span> Désinfection faite</button>
          <button type="button" class="secondaire" (click)="ouvrirBouteilles(v)">
            <span class="material-icons" aria-hidden="true">propane_tank</span> Pression des bouteilles</button>
        </div>
        @if (v.dernier_controle) {
          <p class="discret">Dernier contrôle le {{ v.dernier_controle.date | date:'dd/MM à HH:mm' }} par
            {{ v.dernier_controle.signe_nom }} : {{ v.dernier_controle.conforme ? 'conforme' : 'anomalies' }}.</p>
        }
        @for (a of v.alertes; track a.texte) { <p class="alerte">{{ a.texte }}</p> }
      }
    }
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
    .entete { display: flex; align-items: center; gap: 4px; }
    .retour { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 44px; color: inherit; }
    h1 { font-size: 1.2rem; margin: 0; }
    p { margin: 0; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .cartes { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
    .carte { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 12px; border-radius: 12px;
      border: 1px solid var(--ac-border, #e5e7eb); background: var(--ac-surface, #fff); color: inherit; text-decoration: none;
      small { flex-basis: 100%; } }
    .etat { font-size: .75rem; font-weight: 700; padding: 2px 8px; border-radius: 999px;
      background: var(--ac-success-soft, #dcfce7); color: var(--ac-success, #15803d); }
    .etat:not([data-etat="DISPONIBLE"]) { background: var(--ac-danger-soft, #fee4e2); color: var(--ac-danger, #b42318); }
    .boutons { display: flex; flex-direction: column; gap: 8px; }
    .principal, .secondaire { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 48px;
      border-radius: 12px; font: inherit; font-weight: 700; cursor: pointer; }
    .principal { border: none; background: var(--brand-primary, #2563eb); color: #fff; }
    .principal:disabled { opacity: .5; }
    a.secondaire { text-decoration: none; }
    .secondaire { border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: inherit; }
    .anomalie { display: flex; flex-direction: column; gap: 8px;
      label { display: flex; flex-direction: column; gap: 4px; font-weight: 600; }
      textarea, input { font: inherit; padding: 8px; } .case { flex-direction: row; align-items: center; font-weight: 400; }
      .photo { flex-direction: row; } }
    .message { color: var(--ac-success, #15803d); font-weight: 600; }
    .carte input { font: inherit; padding: 8px; width: 7rem; }
    .plein { flex-basis: 100%; }
    .champ { display: flex; flex-direction: column; gap: 4px; font-weight: 600; input { font: inherit; padding: 8px; } }
    .erreur, .alerte { color: var(--ac-danger, #b42318); }
  `],
})
export class TerrainVehiculesComponent implements OnInit {
  private service = inject(DispositifService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);

  readonly vehicules = signal<Vehicule[]>([]);
  readonly vehiculeId = signal<string | null>(null);
  readonly choisi = signal<Vehicule | null>(null);
  readonly mode = signal<'controle' | 'anomalie' | 'rearmement' | 'carnet' | 'hygiene' | 'bouteilles' | null>(null);
  /** Le QR d'un sac ouvre directement son contrôle, et lui seul. */
  readonly section = signal('');
  readonly hygiene = signal<Hygiene | null>(null);
  readonly bouteilles = signal<{ a_bord: Bouteille[]; reserve: Bouteille[] } | null>(null);
  pressions: Record<string, number | null> = {};
  produits = '';
  readonly rearmement = signal<Rearmement | null>(null);
  readonly nfc = nfcDisponible();
  readonly nfcEnAttente = signal(false);
  zone = '';
  photo: File | null = null;
  trajet = { motif: '', km_depart: null as number | null, km_arrivee: null as number | null, litres: '', montant: '' };
  readonly message = signal('');
  readonly erreur = signal('');
  libelle = '';
  bloquante = false;

  ngOnInit(): void {
    this.route.paramMap.subscribe(p => {
      const id = p.get('id');
      this.vehiculeId.set(id);
      this.mode.set(null);
      this.erreur.set('');
      if (id) { this.chargerUn(id); } else { this.chargerTous(); }
    });
    this.route.queryParamMap.subscribe(q => {
      this.section.set(q.get('section') ?? '');
      if (this.section()) { this.mode.set('controle'); }
    });
  }

  private chargerTous(): void {
    this.choisi.set(null);
    this.service.vehicules().subscribe({
      next: v => this.vehicules.set(v.filter(x => x.actif)),
      error: () => this.erreur.set('Liste des véhicules indisponible.'),
    });
  }

  private chargerUn(id: string): void {
    this.service.vehicule(id).subscribe({
      next: v => this.choisi.set(v),
      error: () => this.erreur.set("Ce véhicule n'est pas dans vos associations."),
    });
  }

  controleFait(r: { anomalies: number; bloquantes: number; recales?: string[] }): void {
    this.mode.set(null);
    this.message.set(r.bloquantes ? `Contrôle signé : ${r.anomalies} anomalie(s). Le véhicule ne doit pas partir, le bureau est prévenu.`
      : r.anomalies ? `Contrôle signé : ${r.anomalies} anomalie(s) signalée(s) au bureau.` : 'Contrôle signé : conforme. Bonne route.') + (r.recales?.length ? ` Stock de bord remis à votre comptage : ${r.recales.join(', ')}.` : '');
    const id = this.vehiculeId();
    if (id) { this.chargerUn(id); }
  }

  /** Un geste d'écriture est en cours : un second toucher sur le même bouton n'envoie rien de plus
   * (deux lignes au carnet, deux anomalies identiques). */
  readonly gesteEnCours = signal(false);

  private unSeulGeste<T>(appel: Observable<T>): Observable<T> {
    if (this.gesteEnCours()) return EMPTY;
    this.gesteEnCours.set(true);
    return appel.pipe(finalize(() => this.gesteEnCours.set(false)));
  }

  signaler(v: Vehicule): void {
    this.unSeulGeste(this.service.signalerAnomalie(v.id, this.libelle.trim(), this.bloquante ? 'BLOQUANTE' : 'MINEURE', this.zone, this.photo)).subscribe({
      next: () => {
        this.libelle = '';
        this.bloquante = false;
        this.zone = '';
        this.photo = null;
        this.mode.set(null);
        this.message.set('Anomalie signalée au bureau.');
        this.chargerUn(v.id);
      },
      error: err => this.erreur.set(err?.error?.error || 'Signalement impossible.'),
    });
  }

  async lireNfc(): Promise<void> {
    const arret = new AbortController();
    this.nfcEnAttente.set(true);
    try {
      const id = vehiculeDepuisAdresse(await lireEtiquetteNfc(arret.signal));
      if (id) { this.router.navigate(['/terrain/vehicule', id]); } else { this.erreur.set("Cette puce n'est pas celle d'un véhicule."); }
    } catch (e) {
      this.erreur.set((e as Error)?.message || 'Lecture NFC impossible.');
    } finally {
      arret.abort();
      this.nfcEnAttente.set(false);
    }
  }

  prendrePhoto(evenement: Event): void {
    this.photo = (evenement.target as HTMLInputElement).files?.[0] ?? null;
  }

  ouvrirRearmement(v: Vehicule): void {
    this.rearmement.set(null);
    this.mode.set('rearmement');
    this.service.rearmement(v.id).subscribe({
      next: r => this.rearmement.set(r),
      error: err => this.erreur.set(err?.error?.error || 'Réarmement indisponible.'),
    });
  }

  rearmer(v: Vehicule): void {
    this.unSeulGeste(this.service.rearmer(v.id)).subscribe({
      next: r => {
        this.mode.set(null);
        this.message.set(`Réarmé : ${r.transfere.length} article(s) remis à bord.`
          + (r.restant.length ? ` Manque encore : ${r.restant.map(l => `${l.quantite} ${l.designation}`).join(', ')}.` : '')
          + (r.retire?.length ? ` Retiré car périmé : ${r.retire.map(l => `${l.quantite} ${l.designation}`).join(', ')}.` : ''));
      },
      error: err => this.erreur.set(err?.error?.error || 'Réarmement impossible.'),
    });
  }

  noterAuCarnet(v: Vehicule): void {
    this.unSeulGeste(this.service.ajouterAuCarnet(v.id, this.trajet)).subscribe({
      next: () => {
        this.trajet = { motif: '', km_depart: null, km_arrivee: null, litres: '', montant: '' };
        this.mode.set(null);
        this.message.set('Noté au carnet de bord.');
        this.chargerUn(v.id);
      },
      error: err => this.erreur.set(err?.error?.error || 'Saisie impossible.'),
    });
  }

  ouvrir(id: string): void { this.router.navigate(['/terrain/vehicule', id]); }

  ouvrirHygiene(v: Vehicule): void {
    this.hygiene.set(null);
    this.mode.set('hygiene');
    this.service.hygiene(v.id).subscribe({ next: h => this.hygiene.set(h), error: () => this.erreur.set('Hygiène indisponible.') });
  }

  hygieneFaite(v: Vehicule, protocole: string): void {
    this.unSeulGeste(this.service.hygieneFaite(v.id, protocole, { signe_nom: this.hygiene()?.signe_nom || 'Signé', produits: this.produits })).subscribe({
      next: h => { this.hygiene.set(h); this.produits = ''; this.mode.set(null); this.message.set('Désinfection signée.'); },
      error: err => this.erreur.set(err?.error?.error || 'Signature impossible.'),
    });
  }

  ouvrirBouteilles(v: Vehicule): void {
    this.bouteilles.set(null);
    this.mode.set('bouteilles');
    this.service.bouteilles(v.id).subscribe({ next: b => this.bouteilles.set(b), error: () => this.erreur.set('Bouteilles indisponibles.') });
  }

  releverPression(v: Vehicule, bouteille: string): void {
    const bar = this.pressions[bouteille];
    if (bar === null || bar === undefined) { return; }
    this.service.releverPression(v.id, bouteille, bar).subscribe({
      next: b => {
        this.bouteilles.set(b);
        this.pressions[bouteille] = null;
        const basse = b.a_bord.find(x => x.id === bouteille)?.basse;
        this.message.set(basse ? 'Pression basse : échangez la bouteille au local.' : 'Pression notée.');
      },
      error: err => this.erreur.set(err?.error?.error || 'Relevé impossible.'),
    });
  }
}
