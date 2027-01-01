import { Component, effect, inject, signal, untracked } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { PilotageService } from '../pilotage.service';
import {
  ElevageService, LIBELLE_ETAPE, OrdreEvacuationAnimaux, SyntheseAnimaux, TransfertAnimaux, ecartTransfert, etapeSuivante,
  messageErreurElevage, LIBELLES_ELECTRICITE, LIBELLES_NATURE_LIVRAISON, LIBELLE_ETAPE_LIVRAISON, LivraisonAnimaux,
  MaintenuSynthese, dureeLisible, etapeLivraisonSuivante, uniteLivraison, ESPECES_PAR_DEFAUT,
} from '../../services/elevage.service';
import { SuivisElevageComponent } from '../../shared/components/common/suivis-elevage/suivis-elevage.component';
import { BadgeAutonomieComponent } from '../../shared/components/common/carte-animaux/badge-autonomie.component';

/**
 * Animaux d'élevage sur l'iPad du directeur des opérations (12/12/2026) : où sont les bêtes,
 * espèce par espèce ; qui a répondu à l'ordre d'évacuation et qui appeler ; les voyages en
 * cours, qu'on fait avancer d'un toucher (chargé → en route → arrivé, têtes comptées). Le
 * registre et l'émission d'un ordre restent dans l'administration (Animaux d'élevage).
 */
@Component({
  selector: 'app-pilotage-animaux',
  standalone: true,
  imports: [DatePipe, FormsModule, BadgeAutonomieComponent, SuivisElevageComponent],
  template: `
    <h1><span class="material-icons" aria-hidden="true">pets</span> Chevaux, troupeaux et basse-cour</h1>
    @if (!pilotage.criseId()) {
      <p class="vide">Choisissez une crise dans la barre du haut.</p>
    } @else if (!synthese()) {
      <p class="vide">{{ erreur() || 'Chargement…' }}</p>
    } @else {
      @let s = synthese()!;
      <p class="chiffres-cles">
        <span><strong>{{ aEvacuer() }}</strong> tête(s) à évacuer</span>
        <span><strong>{{ s.transferts_en_cours }}</strong> transfert(s) en route</span>
        <span><strong>{{ s.tetes_transportees }}</strong> tête(s) transportée(s)</span>
        <span [class.alerte]="s.signalements_ouverts"><strong>{{ s.signalements_ouverts }}</strong> signalement(s)</span>
      </p>
      <!-- Nourrir ou évacuer (31/12/2026) : la décision, élevage par élevage. Les voyages et les
           livraisons se créent dans l'administration. -->
      <app-suivis-elevage [crise]="pilotage.criseId()" [version]="version()" [avecFormulaires]="false" (change)="charger()" />
      <!-- Maintenus sur place (12/12/2026). -->
      @if (maintenus().length) {
        <h2><span class="material-icons" aria-hidden="true">bolt</span> Maintenus sur place</h2>
        @if (s.livraisons; as b) {
          <p class="discret">Norias : {{ b.rotations }} rotation(s) · {{ b.eau_livree_l }} L d'eau · {{ b.gazole_livre_l }} L de gazole livrés · {{ b.en_cours }} en cours</p>
        }
        <div class="grille">
          @for (m of maintenus(); track m.lot) {
            <article class="maintenu" [attr.data-niveau]="m.niveau">
              <header><strong>{{ m.nom || m.espece_libelle }}</strong><span class="discret">{{ m.nombre_tetes }} tête(s)</span></header>
              <app-badge-autonomie [niveau]="m.niveau" [carburant]="m.carburant" [eau]="m.eau"></app-badge-autonomie>
              <p class="discret">{{ libellesElectricite[m.electricite] }}@if (m.eau_potable_requise) { · <strong>eau potable</strong> }
                · {{ m.detenteur_nom }}@if (m.detenteur_telephone) { · <a [href]="'tel:' + m.detenteur_telephone">{{ m.detenteur_telephone }}</a> }</p>
              @for (l of m.livraisons_en_cours; track l.id) {
                <p class="discret">{{ libellesNature[l.nature] }}@if (l.quantite) { {{ l.quantite }} {{ unite(l.nature) }} } ·
                  {{ l.statut === 'EN_ROUTE' ? 'en route' : 'prévue' }}@if (l.prevue_pour) { {{ l.prevue_pour | date:'HH:mm' }} }</p>
              } @empty {
                @if (m.niveau === 'CRITIQUE' || m.niveau === 'BAS') { <p class="alerte">Aucune livraison prévue.</p> }
              }
            </article>
          }
        </div>
        @if (livraisonsEnCours().length) {
          <h2>Rotations en cours</h2>
          <div class="grille">
            @for (l of livraisonsEnCours(); track l.id) {
              <article class="transfert" [attr.data-statut]="l.statut === 'EN_ROUTE' ? 'EN_ROUTE' : 'PREVU'">
                <header><strong>{{ l.nature_libelle }}@if (l.quantite) { · {{ l.quantite }} {{ unite(l.nature) }} }</strong><span class="etat">{{ l.statut_libelle }}</span></header>
                <p>→ {{ l.lot_resume.nom || l.lot_resume.espece_libelle }} ({{ l.lot_resume.detenteur_nom }})</p>
                <p class="discret">{{ l.equipe_nom || l.conducteur || 'Chauffeur à désigner' }}@if (l.vehicule) { · {{ l.vehicule }} }</p>
                @if (etapeLivraison(l); as etape) {
                  <div class="gestes">
                    @if (etape === 'LIVREE') {
                      <input type="number" min="0" [(ngModel)]="quantites[l.id]" placeholder="Livré" aria-label="Quantité livrée">
                      <input type="text" [(ngModel)]="recusPar[l.id]" placeholder="Reçu par" aria-label="Reçu par">
                    }
                    <button type="button" [disabled]="occupe() === l.id" (click)="avancerLivraison(l, etape)">{{ libelleEtapeLivraison[etape] }}</button>
                  </div>
                }
              </article>
            }
          </div>
        }
      }

      @if (s.accueils.length) {
        <h2><span class="material-icons" aria-hidden="true">home_work</span> Lieux d'accueil</h2>
        <ul class="lignes accueils">
          @for (a of s.accueils; track a.id) {
            <li [attr.data-accueil]="a.id" [class.indisponible]="a.disponible === false">
              <strong>{{ a.nom }}</strong>
              @if (a.disponible === false) { <span class="badge-fraicheur indisponible">indisponible</span> }
              @else if (a.a_confirmer) { <span class="badge-fraicheur a-confirmer">à reconfirmer</span> }
              @if (a.surface_libre_ha != null) { <span class="discret">pré libre {{ a.surface_libre_ha }} ha ·</span> }
              <span class="discret">@for (p of placesLibres(a.places_libres); track p.espece; let d = $last) { {{ libelleEspece(p.espece) }} : {{ p.libres }} libre(s)@if (!d) { · } }</span>
            </li>
          }
        </ul>
      }

      @if (s.melanges.length) {
        <p class="alerte-bloc" role="alert"><span class="material-icons" aria-hidden="true">coronavirus</span>
          Mélange sanitaire : @for (m of s.melanges; track m.id; let d = $last) { {{ m.nom }}@if (!d) { , } } — à signaler à la DDPP.</p>
      }
      <div class="grille">
        @for (l of s.par_espece; track l.espece) {
          <article class="espece">
            <header><strong>{{ l.libelle }}</strong><span class="discret">{{ l.lots }} lot(s) · {{ l.tetes }} tête(s)</span></header>
            <p>Sur place {{ l.sur_place }}@if (l.a_evacuer) { · <span class="alerte">{{ l.a_evacuer }} à évacuer</span> }</p>
            <p class="discret">En route {{ l.en_route }} · accueillies {{ l.accueillis }} · revenues {{ l.revenus }}
              @if (l.morts) { · mortes {{ l.morts }} }@if (l.perdus) { · <span class="alerte">perdues {{ l.perdus }}</span> }</p>
          </article>
        } @empty {
          <p class="vide">Aucun lot d'animaux dans les communes de la crise.</p>
        }
      </div>

      <h2>Réponses à l'ordre</h2>
      @if (ordre(); as o) {
        <p class="discret">{{ o.niveau_libelle }} — {{ o.date_emission | date:'dd/MM HH:mm' }} · {{ o.bilan.prevenus }} prévenu(s) ·
          {{ o.bilan.sans_reponse }} sans réponse · {{ o.bilan.besoin_aide }} besoin d'aide</p>
        <ul class="lignes">
          @for (l of o.lignes; track l.id) {
            <li [class.a-appeler]="!l.prevenu_le && !l.reponse">
              <span>{{ l.espece_libelle }} · {{ l.nombre_tetes }} · {{ l.detenteur_nom || '—' }}</span>
              <span class="reponse">{{ l.reponse_libelle || (!l.prevenu_le ? 'À appeler' : 'Sans réponse') }}</span>
              @if (l.detenteur_telephone && !l.reponse) { <a class="appel" [href]="'tel:' + l.detenteur_telephone">{{ l.detenteur_telephone }}</a> }
            </li>
          }
        </ul>
      } @else {
        <p class="vide">Aucun ordre d'évacuation émis.</p>
      }

      <h2>Transferts en cours</h2>
      @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
      <div class="grille">
        @for (t of enCours(); track t.id) {
          <article class="transfert" [attr.data-statut]="t.statut">
            <header><strong>{{ t.lot_resume.nom || t.lot_resume.espece_libelle }}</strong><span class="etat">{{ t.statut_libelle }}</span></header>
            <p>{{ t.tetes_prevues }} tête(s) → {{ t.accueil_nom || t.destination_libre || 'chez le détenteur' }}</p>
            <p class="discret">{{ t.equipe_nom || t.conducteur || 'Transport à désigner' }}@if (t.tetes_chargees != null) { · {{ t.tetes_chargees }} chargée(s) }</p>
            @if (suivante(t); as etape) {
              <div class="gestes">
                @if (etape === 'CHARGE' || etape === 'ARRIVE') {
                  <input type="number" min="0" [(ngModel)]="tetes[t.id]" [attr.aria-label]="etape === 'CHARGE' ? 'Têtes chargées' : 'Têtes arrivées'"
                         [placeholder]="etape === 'CHARGE' ? 'Chargées' : 'Arrivées'">
                  <input type="text" [(ngModel)]="personnes[t.id]" [placeholder]="etape === 'CHARGE' ? 'Remis par' : 'Reçu par'"
                         [attr.aria-label]="etape === 'CHARGE' ? 'Remis par' : 'Reçu par'">
                }
                <button type="button" [disabled]="occupe() === t.id" (click)="avancer(t, etape)">{{ libelleEtape[etape] }}</button>
              </div>
            }
          </article>
        } @empty {
          <p class="vide">Aucun transfert en cours.</p>
        }
      </div>
      @if (arrivesAvecEcart().length) {
        <p class="alerte-bloc" role="alert"><span class="material-icons" aria-hidden="true">report</span>
          Écart au déchargement : @for (t of arrivesAvecEcart(); track t.id; let d = $last) { {{ t.lot_resume.nom || t.lot_resume.espece_libelle }} ({{ ecart(t) > 0 ? '−' + ecart(t) : '+' + (-ecart(t)) }})@if (!d) { , } }</p>
      }
    }
  `,
  styles: [`
    h1 { display: flex; align-items: center; gap: 8px; margin: 0 0 12px; font-size: 1.4rem; }
    h2 { margin: 18px 0 8px; font-size: 1.1rem; }
    .vide, .discret { color: var(--ac-text-muted, #6b7280); }
    .discret { font-size: .82rem; margin: 2px 0; }
    .chiffres-cles { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 12px;
      span { padding: 6px 12px; border-radius: 999px; background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb); } }
    .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 280px), 1fr)); gap: 12px; }
    .espece, .transfert { padding: 12px; border-radius: 10px; background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb);
      min-width: 0; overflow-wrap: anywhere; p { margin: 4px 0; } }
    .transfert[data-statut='CHARGE'], .transfert[data-statut='EN_ROUTE'] { border-left: 4px solid #f59e0b; }
    header { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
    .etat { flex: none; font-size: .75rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--ac-border, #e5e7eb); }
    .alerte { color: #b91c1c; font-weight: 600; }
    .alerte-bloc { display: flex; gap: 8px; align-items: flex-start; padding: 10px 12px; border-radius: 10px; margin: 0 0 12px;
      background: #fef2f2; color: #991b1b; }
    .lignes { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px;
      li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 8px 10px; border-radius: 8px; background: var(--ac-surface, #fff); }
      li.a-appeler { background: #fffbeb; }
      .reponse { margin-left: auto; font-weight: 600; }
      .appel { font-weight: 700; } }
    .gestes { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px;
      input { min-height: 40px; font: inherit; max-width: 8rem; padding: 0 8px; border: 1px solid var(--ac-border, #d1d5db); border-radius: 8px; }
      button { border: none; border-radius: 8px; padding: 8px 14px; min-height: 40px; font: inherit; font-weight: 600; cursor: pointer;
        background: var(--brand-primary, #2563eb); color: #fff; &:disabled { opacity: .5; } } }
    .erreur { color: #b91c1c; }
    .badge-fraicheur { padding: 2px 8px; border-radius: 999px; font-size: .75rem; font-weight: 600;
      &.a-confirmer { background: #ffedd5; color: #c2410c; border: 1px solid #fdba74; }
      &.indisponible { background: #e5e7eb; color: #4b5563; } }
    .accueils li.indisponible { opacity: .7; }
    h2 .material-icons { vertical-align: -4px; color: #b45309; }
    .maintenu { padding: 12px; border-radius: 10px; background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb);
      display: flex; flex-direction: column; gap: 6px; min-width: 0; p { margin: 0; } }
    .maintenu[data-niveau='CRITIQUE'] { border: 2px solid #dc2626; background: #fef2f2; }
    .maintenu[data-niveau='BAS'] { border: 2px solid #f59e0b; background: #fffbeb; }
  `],
})
export class PilotageAnimauxComponent {
  readonly pilotage = inject(PilotageService);
  private service = inject(ElevageService);

  readonly synthese = signal<SyntheseAnimaux | null>(null);
  readonly ordre = signal<OrdreEvacuationAnimaux | null>(null);
  readonly transferts = signal<TransfertAnimaux[]>([]);
  readonly erreur = signal<string | null>(null);
  readonly occupe = signal<string | null>(null);
  readonly libelleEtape = LIBELLE_ETAPE;

  /** Les places libres d'un lieu, espèce par espèce. */
  placesLibres(chiffres: Record<string, number>): { espece: string; libres: number }[] {
    return Object.entries(chiffres).map(([espece, libres]) => ({ espece, libres }));
  }
  libelleEspece(code: string): string { return ESPECES_PAR_DEFAUT.find(e => e.code === code)?.libelle ?? code; }
  readonly livraisons = signal<LivraisonAnimaux[]>([]);
  readonly libellesElectricite = LIBELLES_ELECTRICITE;
  readonly libellesNature = LIBELLES_NATURE_LIVRAISON;
  readonly libelleEtapeLivraison = LIBELLE_ETAPE_LIVRAISON;
  readonly unite = uniteLivraison;
  readonly duree = dureeLisible;
  quantites: Record<string, number | null> = {};
  recusPar: Record<string, string> = {};
  tetes: Record<string, number | null> = {};
  personnes: Record<string, string> = {};

  /** Relit le suivi des élevages (composant enfant) avec le reste. */
  readonly version = signal(0);

  constructor() {
    effect(() => {
      const crise = this.pilotage.criseId();
      untracked(() => {
        // Rien de la crise quittée ne reste à l'écran sous le nom de la nouvelle, même si la
        // lecture de celle-ci est refusée ou échoue.
        this.synthese.set(null); this.ordre.set(null); this.transferts.set([]); this.livraisons.set([]);
        this.quantites = {}; this.recusPar = {}; this.tetes = {}; this.personnes = {};
        this.erreur.set(null);
        this.charger(crise);
      });
    });
  }

  maintenus(): MaintenuSynthese[] { return this.synthese()?.maintenus ?? []; }

  livraisonsEnCours(): LivraisonAnimaux[] {
    return this.livraisons().filter(l => l.statut === 'PREVUE' || l.statut === 'EN_ROUTE');
  }

  etapeLivraison(l: LivraisonAnimaux) { return etapeLivraisonSuivante(l.statut); }

  avancerLivraison(l: LivraisonAnimaux, statut: 'EN_ROUTE' | 'LIVREE'): void {
    this.occupe.set(l.id);
    this.erreur.set(null);
    const livree = statut === 'LIVREE';
    this.service.avancerLivraison(l.id, {
      statut, quantite: livree ? this.quantites[l.id] ?? l.quantite : null, personne: livree ? (this.recusPar[l.id] || '').trim() : '',
    }).subscribe({
      next: maj => {
        this.occupe.set(null);
        delete this.quantites[l.id];
        delete this.recusPar[l.id];
        this.livraisons.update(liste => liste.map(x => x.id === maj.id ? maj : x));
        if (maj.statut === 'LIVREE') this.charger();
      },
      error: e => { this.occupe.set(null); this.erreur.set(messageErreurElevage(e, 'Étape refusée.')); },
    });
  }

  enCours(): TransfertAnimaux[] {
    return this.transferts().filter(t => t.statut === 'PREVU' || t.statut === 'CHARGE' || t.statut === 'EN_ROUTE');
  }

  arrivesAvecEcart(): TransfertAnimaux[] {
    return this.transferts().filter(t => t.statut === 'ARRIVE' && ecartTransfert(t) !== 0);
  }

  aEvacuer(): number {
    return (this.synthese()?.par_espece ?? []).reduce((n, l) => n + l.a_evacuer, 0);
  }

  suivante(t: TransfertAnimaux) { return etapeSuivante(t.statut); }
  ecart(t: TransfertAnimaux): number { return ecartTransfert(t); }

  charger(crise: string | null = this.pilotage.criseId()): void {
    if (!crise) { this.synthese.set(null); this.ordre.set(null); this.transferts.set([]); this.livraisons.set([]); return; }
    this.version.update(v => v + 1);
    // Une réponse arrivée après un changement de crise n'est plus la bonne : elle est ignorée.
    const suivie = () => this.pilotage.criseId() === crise;
    this.service.synthese(crise).subscribe({
      next: s => { if (!suivie()) return; this.synthese.set(s); this.erreur.set(null); },
      error: e => { if (suivie()) this.erreur.set(messageErreurElevage(e, 'Les chiffres des animaux n\'ont pas pu être lus.')); },
    });
    this.service.ordres(crise).subscribe({
      next: o => { if (suivie()) this.ordre.set([...o].sort((a, b) => b.date_emission.localeCompare(a.date_emission))[0] ?? null); },
      error: () => { if (suivie()) this.ordre.set(null); },
    });
    this.service.transferts({ crise }).subscribe({ next: t => { if (suivie()) this.transferts.set(t); }, error: () => {} });
    this.service.livraisons({ crise, en_cours: true }).subscribe({ next: l => { if (suivie()) this.livraisons.set(l); }, error: () => {} });
  }

  avancer(t: TransfertAnimaux, statut: 'CHARGE' | 'EN_ROUTE' | 'ARRIVE'): void {
    const compte = statut === 'CHARGE' || statut === 'ARRIVE';
    this.occupe.set(t.id);
    this.erreur.set(null);
    this.service.avancerTransfert(t.id, {
      statut, tetes: compte ? this.tetes[t.id] ?? null : null, personne: compte ? (this.personnes[t.id] || '').trim() : '',
    }).subscribe({
      next: maj => {
        this.occupe.set(null);
        delete this.tetes[t.id];
        delete this.personnes[t.id];
        this.transferts.update(liste => liste.map(x => x.id === maj.id ? maj : x));
        if (maj.statut === 'ARRIVE') this.charger();
      },
      error: e => { this.occupe.set(null); this.erreur.set(messageErreurElevage(e, 'Étape refusée.')); },
    });
  }
}
