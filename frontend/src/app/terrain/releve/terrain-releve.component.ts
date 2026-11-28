import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Observable } from 'rxjs';
import { FicheEquipe, FraisAssociation, FraisLigne, LigneReleve, Releve, trajetDe } from '../../pages/mon-releve/mon-releve.component';
import { preparerPhoto } from '../photo/photo-scellee';
import { FormulaireSortieTerrainComponent, BrouillonTerrain, brouillonDepuis, brouillonVide } from './formulaire-sortie-terrain.component';
import { ReleveTerrainService } from './releve-terrain.service';
import { decimal, entier, ouvrirFichier } from './ouvrir-fichier';
import {
  LIBELLE_ETAT, PERIODES, Periode, accepteJustificatif, bornes, corrigeable, etatLigne, nombre, recuDisponible,
  renonciationPossible, retirable,
} from './regles-releve';

/**
 * « Mon relevé » sur le téléphone (28/11/2026), comme l'écran de l'application Android : tout le
 * circuit, en cartes plutôt qu'en tableau.
 * - Mes sorties : la période, compléter un oubli, corriger, retirer une ligne ajoutée à la main,
 *   les justificatifs (péage, stationnement, autre — photo de l'iPhone), mes véhicules, mes frais
 *   de l'année, la renonciation au remboursement et son reçu, le relevé kilométrique en PDF.
 * - À valider (pour qui encadre) : valider, ou renvoyer avec ce qui est à revoir.
 */
@Component({
  selector: 'app-terrain-releve',
  imports: [DatePipe, NgTemplateOutlet, FormsModule, RouterLink, FormulaireSortieTerrainComponent],
  template: `
    <div class="entete">
      <a routerLink="/terrain/moi" class="retour" aria-label="Retour"><span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <h1>Mon relevé</h1>
    </div>
    @if (releve()?.encadre) {
      <nav class="onglets" aria-label="Relevés">
        <button type="button" [class.actif]="onglet() === 'moi'" (click)="ouvrir('moi')">Mes sorties</button>
        <button type="button" [class.actif]="onglet() === 'equipe'" (click)="ouvrir('equipe')">À valider@if (aValider()) { ({{ aValider() }}) }</button>
      </nav>
    }
    <div class="puces" role="group" aria-label="Période">
      @for (p of periodes; track p.code) {
        <button type="button" [class.choisie]="periode() === p.code" [attr.aria-pressed]="periode() === p.code" (click)="choisirPeriode(p.code)">{{ p.libelle }}</button>
      }
    </div>
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    @if (message()) { <p class="message" role="status">{{ message() }}</p> }

    @if (onglet() === 'equipe' && releve()?.encadre) {
      <p class="discret">Vous relisez et validez ; vous ne corrigez pas. Une ligne fausse se renvoie avec une remarque : seule la
        personne complète son relevé. Une ligne validée ne se modifie plus.</p>
      @if (fiches() === null) { <p class="discret">Lecture…</p> }
      @else if (!fiches()!.length) { <p class="discret">Aucune sortie à relire sur cette période.</p> }
      @for (f of fiches() ?? []; track f.personne) {
        <h2>{{ f.personne }} <span class="discret">— {{ nb(f.total_heures) }} h déclarées, {{ nb(f.heures_validees) }} h validées</span></h2>
        @for (l of f.lignes; track l.id) {
          <ng-container *ngTemplateOutlet="carte; context: { $implicit: l, equipe: true }" />
        }
      }
    } @else {
      @if (releve(); as r) {
        <p class="total">{{ nb(r.total_heures) }} h · {{ nb(r.total_kilometres ?? 0) }} km sur la période</p>
        @if (peutAjouter()) {
          <button type="button" class="principal large" (click)="ajouter()">Ajouter une sortie oubliée</button>
        }
        @for (l of r.lignes; track l.id) {
          <ng-container *ngTemplateOutlet="carte; context: { $implicit: l, equipe: false }" />
        }
        @if (!r.lignes.length) { <p class="discret">Aucune sortie sur cette période.</p> }

        <h2>Mes véhicules</h2>
        @for (v of r.mes_vehicules ?? []; track v.id) {
          <div class="ligne-simple"><span>{{ v.designation }}</span>
            <button type="button" class="lien" (click)="retirerVehicule(v.id, v.designation)">Retirer</button></div>
        }
        @if (!r.mes_vehicules?.length) {
          <p class="discret">Déclarez votre véhicule une fois : immatriculation et puissance figurent sur le relevé à signer.</p>
        }
        <button type="button" class="lien" (click)="ouvrirVehicule()">Déclarer un véhicule</button>

        @if (r.frais?.length) {
          <h2>Mes frais et le relevé à signer</h2>
          @for (a of r.frais!; track a.institution) {
            <article class="carte-ligne">
              <strong>{{ a.nom }}</strong>
              <p>{{ nb(a.kilometres) }} km validés en {{ a.annee }}@if (a.montant !== '0.00') {, soit {{ a.montant }} € au tarif de l'association}</p>
              @if (a.abandon; as ab) {
                <p [class.ok]="recuDisponible(a)" class="discret">Renonciation : {{ ab.statut_libelle }}@if (ab.motif_refus) { — {{ ab.motif_refus }}}</p>
              }
              <button type="button" class="secondaire" (click)="releveKm(a)">Relevé kilométrique de la période (PDF)</button>
              @if (recuDisponible(a)) {
                <button type="button" class="secondaire" (click)="recu(a)">Reçu fiscal n° {{ a.abandon!.numero_recu }}</button>
              }
              @if (renonciationPossible(a)) {
                <button type="button" class="lien" (click)="renonciation = a; adresse = ''">Renoncer au remboursement (reçu fiscal)</button>
              }
            </article>
          }
        }
      } @else if (!erreur()) {
        <p class="discret">Lecture du relevé…</p>
      }
    }

    <ng-template #carte let-l let-equipe="equipe">
      <article class="carte-ligne">
        <div class="tete">
          <strong>{{ l.crise_nom }}</strong>
          <span class="etat" [attr.data-etat]="etat(l)">{{ libelleEtat(l) }}</span>
        </div>
        <p>{{ l.parti_le | date:'EEE d MMM, HH:mm' }}@if (l.rentre_le) { → {{ l.rentre_le | date:'HH:mm' }} }@if (l.heures !== null) { · {{ nb(l.heures) }} h }@if (l.saisie_manuelle) { · à la main }</p>
        @if (l.equipe_nom) { <p class="discret">Avec {{ l.equipe_nom }}</p> }
        @if (l.kilometres || trajet(l)) {
          <p class="discret">{{ [l.kilometres ? l.kilometres + ' km' : '', trajet(l), l.vehicule_designation ?? ''].filter(estRempli).join(' · ') }}</p>
        }
        @if (l.motif && l.motif !== l.crise_nom) { <p class="discret">{{ l.motif }}</p> }
        @if (l.remarque_chef) { <p class="erreur">À revoir : {{ l.remarque_chef }}</p> }
        @for (f of l.frais ?? []; track f.id) {
          <div class="frais">
            @if (f.justificatif) {
              <button type="button" class="lien" (click)="voir(f)">📎 {{ f.nature_libelle }}@if (f.nature !== 'AUTRE') { · {{ f.montant }} € }</button>
            } @else {
              <span class="discret">{{ f.nature_libelle }}@if (f.nature !== 'AUTRE') { · {{ f.montant }} € }</span>
            }
            @if (!equipe && accepteJustificatif(l)) { <button type="button" class="lien" (click)="retirerFrais(l, f)">retirer</button> }
          </div>
        }
        <div class="actions">
          @if (equipe) {
            @if (l.validee) {
              <button type="button" class="lien" (click)="aRenvoyer = l; remarque = ''">Lever et renvoyer</button>
            } @else if (!l.remarque_chef && l.rentre_le) {
              <button type="button" class="principal" (click)="relire(l, 'valider')">Valider</button>
              <button type="button" class="lien" (click)="aRenvoyer = l; remarque = ''">À revoir</button>
            }
          } @else {
            @if (corrigeable(l)) { <button type="button" class="lien" (click)="corriger(l)">{{ l.rentre_le ? 'Corriger' : 'Compléter le retour' }}</button> }
            @if (accepteJustificatif(l)) { <button type="button" class="lien" (click)="ouvrirJustificatif(l)">Justificatif</button> }
            @if (retirable(l)) { <button type="button" class="lien" (click)="retirerSortie(l)">Retirer</button> }
          }
        </div>
      </article>
    </ng-template>

    @if (formulaire(); as b) {
      <app-formulaire-sortie-terrain [releve]="releve()!" [initial]="b" (fermer)="formulaire.set(null)" (enregistre)="apresSortie()" />
    }

    @if (justificatifPour; as l) {
      <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-justificatif">
        <div class="feuille">
          <h2 id="titre-justificatif">Ajouter un justificatif</h2>
          <p class="discret">{{ l.crise_nom }}</p>
          <div class="puces">
            @for (n of natures; track n.code) {
              <button type="button" [class.choisie]="nature === n.code" (click)="nature = n.code">{{ n.libelle }}</button>
            }
          </div>
          @if (nature === 'AUTRE') {
            <p class="discret">Une photo sans montant : le compteur au départ ou à l'arrivée, ou toute autre preuve du trajet.</p>
          } @else {
            <label>Montant (€) <input type="text" inputmode="decimal" maxlength="7" [ngModel]="montant" (ngModelChange)="montant = dec($event)"></label>
          }
          <div class="photo-ligne">
            @if (apercu) { <img [src]="apercu" alt="Photo prise"> }
            <label class="bouton-photo">{{ photo ? 'Reprendre' : 'Prendre la photo' }}
              <input type="file" accept="image/*" capture="environment" (change)="photographier($event)"></label>
          </div>
          @if (erreurFenetre) { <p class="erreur" role="alert">{{ erreurFenetre }}</p> }
          <div class="boutons">
            <button type="button" class="secondaire" [disabled]="envoi" (click)="fermerJustificatif()">Annuler</button>
            <button type="button" class="principal" [disabled]="!justificatifPret()" (click)="envoyerJustificatif()">Ajouter</button>
          </div>
        </div>
      </div>
    }

    @if (nouveauVehicule; as v) {
      <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-vehicule">
        <div class="feuille">
          <h2 id="titre-vehicule">Déclarer un véhicule</h2>
          <div class="puces">
            <button type="button" [class.choisie]="v.genre === 'VOITURE'" (click)="v.genre = 'VOITURE'">Voiture</button>
            <button type="button" [class.choisie]="v.genre === 'DEUX_ROUES'" (click)="v.genre = 'DEUX_ROUES'">Moto, scooter</button>
          </div>
          <label>Nom (Clio grise) <input type="text" maxlength="80" [(ngModel)]="v.libelle"></label>
          <label>Immatriculation <input type="text" maxlength="20" autocapitalize="characters" [ngModel]="v.immatriculation" (ngModelChange)="v.immatriculation = $event.toUpperCase()"></label>
          <label>Puissance fiscale (CV) <input type="text" inputmode="numeric" maxlength="2" [ngModel]="v.puissance_cv" (ngModelChange)="v.puissance_cv = ent($event, 2)">
            <small>Case P.6 de la carte grise</small></label>
          @if (erreurFenetre) { <p class="erreur" role="alert">{{ erreurFenetre }}</p> }
          <div class="boutons">
            <button type="button" class="secondaire" (click)="nouveauVehicule = null">Annuler</button>
            <button type="button" class="principal" [disabled]="envoi || (!v.libelle.trim() && !v.immatriculation.trim())" (click)="enregistrerVehicule()">Enregistrer</button>
          </div>
        </div>
      </div>
    }

    @if (renonciation; as a) {
      <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-renonciation">
        <div class="feuille">
          <h2 id="titre-renonciation">Renoncer au remboursement</h2>
          <p>Renoncer au remboursement de vos frais validés ({{ a.montant }} €) est un don à {{ a.nom }} : elle vous délivre un reçu
            fiscal qui ouvre droit à une réduction d'impôt, selon votre situation.</p>
          <label>Votre adresse (figure sur le reçu) <input type="text" maxlength="300" autocomplete="street-address" [(ngModel)]="adresse"></label>
          @if (erreurFenetre) { <p class="erreur" role="alert">{{ erreurFenetre }}</p> }
          <div class="boutons">
            <button type="button" class="secondaire" (click)="renonciation = null">Annuler</button>
            <button type="button" class="principal" [disabled]="envoi || !adresse.trim()" (click)="renoncer()">Je renonce</button>
          </div>
        </div>
      </div>
    }

    @if (aRenvoyer; as l) {
      <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-renvoi">
        <div class="feuille">
          <h2 id="titre-renvoi">Ce qui est à revoir</h2>
          <p class="discret">{{ l.crise_nom }}, {{ l.parti_le | date:'EEE d MMM, HH:mm' }}</p>
          <label>Remarque pour la personne <input type="text" maxlength="500" [(ngModel)]="remarque" placeholder="Retour à 17 h, pas 18 h"></label>
          @if (erreurFenetre) { <p class="erreur" role="alert">{{ erreurFenetre }}</p> }
          <div class="boutons">
            <button type="button" class="secondaire" (click)="aRenvoyer = null">Annuler</button>
            <button type="button" class="principal" [disabled]="envoi || !remarque.trim()" (click)="relire(l, 'renvoyer')">Renvoyer</button>
          </div>
        </div>
      </div>
    }

    @if (image()) {
      <div class="voile centre" role="dialog" aria-modal="true" aria-label="Justificatif" (click)="fermerImage()">
        <img class="apercu" [src]="image()" alt="Justificatif">
        <button type="button" class="secondaire fermer" (click)="fermerImage()">Fermer</button>
      </div>
    }
  `,
  styleUrl: './terrain-releve.component.scss',
})
export class TerrainReleveComponent implements OnInit, OnDestroy {
  private service = inject(ReleveTerrainService);
  readonly periodes = PERIODES;
  readonly natures = [{ code: 'AUTRE', libelle: 'Autre' }, { code: 'PEAGE', libelle: 'Péage' }, { code: 'STATIONNEMENT', libelle: 'Stationnement' }] as const;
  readonly releve = signal<Releve | null>(null);
  readonly fiches = signal<FicheEquipe[] | null>(null);
  readonly onglet = signal<'moi' | 'equipe'>('moi');
  readonly periode = signal<Periode>('TRENTE_JOURS');
  readonly erreur = signal<string | null>(null);
  readonly message = signal<string | null>(null);
  readonly formulaire = signal<BrouillonTerrain | null>(null);
  readonly image = signal<string | null>(null);

  readonly nb = nombre;
  readonly trajet = trajetDe;
  readonly corrigeable = corrigeable;
  readonly retirable = retirable;
  readonly accepteJustificatif = accepteJustificatif;
  readonly recuDisponible = recuDisponible;
  readonly renonciationPossible = renonciationPossible;
  readonly etat = etatLigne;
  readonly dec = (v: string) => decimal(v);
  readonly ent = (v: string, max: number) => entier(v, max);
  readonly estRempli = (x: string) => !!x;

  envoi = false;
  erreurFenetre = '';
  // Justificatif
  justificatifPour: LigneReleve | null = null;
  nature: 'AUTRE' | 'PEAGE' | 'STATIONNEMENT' = 'AUTRE';
  montant = '';
  photo: Blob | null = null;
  apercu: string | null = null;
  // Véhicule, renonciation, renvoi
  nouveauVehicule: { genre: 'VOITURE' | 'DEUX_ROUES'; libelle: string; immatriculation: string; puissance_cv: string } | null = null;
  renonciation: FraisAssociation | null = null;
  adresse = '';
  aRenvoyer: LigneReleve | null = null;
  remarque = '';

  ngOnInit(): void { this.charger(); }

  ngOnDestroy(): void {
    if (this.apercu) URL.revokeObjectURL(this.apercu);
    this.fermerImage();
  }

  libelleEtat(l: LigneReleve): string { return LIBELLE_ETAT[etatLigne(l)]; }

  aValider(): number { return (this.fiches() ?? []).reduce((n, f) => n + f.a_valider, 0); }

  peutAjouter(): boolean {
    const r = this.releve();
    return !!r && (r.crises.length > 0 || (r.manifestations?.length ?? 0) > 0);
  }

  private bornes() { return bornes(this.periode()); }

  charger(): void {
    const { du, au } = this.bornes();
    this.service.releve(du, au).subscribe({
      next: (r) => {
        this.releve.set(r);
        this.erreur.set(null);
        // Le nombre « à valider » de l'onglet se lit dès l'ouverture, comme sur Android.
        if (r.encadre && this.fiches() === null) this.chargerEquipe();
      },
      error: (err) => this.erreur.set(err?.error?.detail || "Le relevé n'a pas pu être chargé."),
    });
  }

  chargerEquipe(): void {
    const { du, au } = this.bornes();
    this.service.relevesEquipe(du, au).subscribe({
      next: (r) => this.fiches.set(r.fiches),
      error: () => { this.fiches.set([]); this.erreur.set("Les relevés de l'équipe n'ont pas pu être chargés."); },
    });
  }

  ouvrir(onglet: 'moi' | 'equipe'): void {
    this.onglet.set(onglet);
    this.message.set(null); this.erreur.set(null);
    if (onglet === 'equipe') this.chargerEquipe(); else this.charger();
  }

  choisirPeriode(p: Periode): void {
    this.periode.set(p);
    this.fiches.set(null);
    this.charger();
    if (this.onglet() === 'equipe') this.chargerEquipe();
  }

  ajouter(): void {
    const r = this.releve();
    if (r) this.formulaire.set(brouillonVide(r));
  }

  corriger(l: LigneReleve): void { this.formulaire.set(brouillonDepuis(l)); }

  apresSortie(): void {
    this.formulaire.set(null);
    this.message.set('Relevé mis à jour.');
    this.charger();
  }

  private executer(appel: Observable<unknown>, reussi: string | null, echec: string, apres?: () => void): void {
    this.envoi = true;
    this.erreurFenetre = '';
    appel.subscribe({
      next: () => { this.envoi = false; if (reussi) this.message.set(reussi); apres?.(); this.charger(); },
      error: (err) => {
        this.envoi = false;
        const motif = err?.error?.detail || echec;
        this.erreurFenetre = motif;
        this.erreur.set(motif);
      },
    });
  }

  retirerSortie(l: LigneReleve): void {
    if (!confirm(`Retirer cette sortie (${l.crise_nom}) ? Elle disparaît de votre relevé.`)) return;
    this.executer(this.service.retirerSortie(l.id), 'Sortie retirée.', 'Suppression impossible.');
  }

  retirerFrais(l: LigneReleve, f: FraisLigne): void {
    this.executer(this.service.retirerFrais(l.id, f.id), null, 'Retrait impossible.');
  }

  // ── Justificatifs ──────────────────────────────────────────────────────────────────────

  ouvrirJustificatif(l: LigneReleve): void {
    this.justificatifPour = l;
    this.nature = 'AUTRE';
    this.montant = '';
    this.photo = null;
    if (this.apercu) URL.revokeObjectURL(this.apercu);
    this.apercu = null;
    this.erreurFenetre = '';
  }

  fermerJustificatif(): void {
    this.justificatifPour = null;
    if (this.apercu) URL.revokeObjectURL(this.apercu);
    this.apercu = null;
    this.photo = null;
  }

  justificatifPret(): boolean {
    return !this.envoi && (this.nature === 'AUTRE' ? !!this.photo : !!this.montant.trim());
  }

  async photographier(evenement: Event): Promise<void> {
    const champ = evenement.target as HTMLInputElement;
    const fichier = champ.files?.[0];
    champ.value = '';
    if (!fichier) return;
    try {
      // Réduite, sans position : c'est un justificatif, pas un constat.
      const prete = await preparerPhoto(fichier, null, 'terrain');
      this.photo = new Blob([prete.octets], { type: 'image/jpeg' });
      if (this.apercu) URL.revokeObjectURL(this.apercu);
      this.apercu = URL.createObjectURL(this.photo);
      this.erreurFenetre = '';
    } catch {
      this.erreurFenetre = 'Cette photo est illisible : reprenez-la.';
    }
  }

  envoyerJustificatif(): void {
    const l = this.justificatifPour;
    if (!l || !this.justificatifPret()) return;
    this.executer(this.service.ajouterFrais(l.id, this.nature, this.montant, this.photo), 'Justificatif ajouté.',
      "Le justificatif n'a pas pu être ajouté.", () => this.fermerJustificatif());
  }

  /** Une photo s'affiche ici ; un PDF passe par la feuille de partage du téléphone. */
  voir(f: FraisLigne): void {
    this.service.fichier(`frais-deplacement/${f.id}/justificatif/`).subscribe({
      next: (b) => {
        if (b.type.startsWith('image/')) { this.fermerImage(); this.image.set(URL.createObjectURL(b)); }
        else ouvrirFichier(b, f.justificatif_nom || 'justificatif.pdf');
      },
      error: () => this.erreur.set("Ce justificatif n'est pas accessible."),
    });
  }

  fermerImage(): void {
    const i = this.image();
    if (i) URL.revokeObjectURL(i);
    this.image.set(null);
  }

  // ── Véhicules ──────────────────────────────────────────────────────────────────────────

  ouvrirVehicule(): void {
    this.erreurFenetre = '';
    this.nouveauVehicule = { genre: 'VOITURE', libelle: '', immatriculation: '', puissance_cv: '' };
  }

  enregistrerVehicule(): void {
    const v = this.nouveauVehicule;
    if (!v) return;
    this.executer(this.service.ajouterVehicule(v), 'Véhicule enregistré.', "Le véhicule n'a pas pu être enregistré.",
      () => this.nouveauVehicule = null);
  }

  retirerVehicule(id: string, nom: string): void {
    if (!confirm(`Retirer « ${nom} » ? Il reste sur vos déplacements passés.`)) return;
    this.executer(this.service.retirerVehicule(id), null, 'Retrait impossible.');
  }

  // ── Frais de l'année ───────────────────────────────────────────────────────────────────

  releveKm(a: FraisAssociation): void {
    const { du, au } = this.bornes();
    const params = new URLSearchParams({ institution: a.institution, du, au });
    this.service.fichier(`mon-releve/kilometrique/?${params}`).subscribe({
      next: (b) => ouvrirFichier(b, `releve-km-${du}-${au}.pdf`),
      error: () => this.erreur.set("Le relevé kilométrique n'a pas pu être obtenu."),
    });
  }

  recu(a: FraisAssociation): void {
    if (!a.abandon) return;
    this.service.fichier(`benevolat/abandons/${a.abandon.id}/recu/`).subscribe({
      next: (b) => ouvrirFichier(b, `recu-${a.abandon?.numero_recu}.pdf`),
      error: () => this.erreur.set("Le reçu n'a pas pu être obtenu."),
    });
  }

  renoncer(): void {
    const a = this.renonciation;
    if (!a || !this.adresse.trim()) return;
    this.executer(this.service.renoncer(a.institution, a.annee, this.adresse), 'Demande envoyée au bureau de votre association.',
      "La demande n'a pas pu être envoyée.", () => { this.renonciation = null; this.adresse = ''; });
  }

  // ── À valider ──────────────────────────────────────────────────────────────────────────

  /** Le chef valide ou renvoie ; il ne corrige pas : seule la personne complète son relevé. */
  relire(l: LigneReleve, geste: 'valider' | 'renvoyer'): void {
    if (geste === 'renvoyer' && !this.remarque.trim()) return;
    this.envoi = true;
    this.erreurFenetre = '';
    this.service.relire(l.id, geste, this.remarque).subscribe({
      next: () => { this.envoi = false; this.aRenvoyer = null; this.remarque = ''; this.chargerEquipe(); },
      error: (err) => {
        this.envoi = false;
        const motif = err?.error?.detail || "La relecture n'a pas pu être enregistrée.";
        this.erreurFenetre = motif;
        this.erreur.set(motif);
      },
    });
  }
}
