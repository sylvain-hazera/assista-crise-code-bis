import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { forkJoin, of } from 'rxjs';
import { catchError, map } from 'rxjs/operators';
import { HorsLigneService } from '../hors-ligne.service';
import { preparerPhoto } from '../photo/photo-scellee';
import { EngagementTerrain, MomentDepart, ReleveTerrainService } from '../releve/releve-terrain.service';
import { decimal, entier, kmCompteurs } from '../releve/ouvrir-fichier';

const CLE_REDUITE = 'terrain-depart-retour-reduite';
const SANS_RESEAU = "Sans réseau, rien n'est parti : réessayez dès que possible, ou complétez ensuite Mon relevé.";

/** Ce que le moment est en train de vivre, pour l'en-tête de la carte. */
export function titreCarte(etat: EngagementTerrain, maintenant = Date.now()): string {
  const e = etat.en_cours;
  if (e) {
    const minutes = Math.max(0, Math.round((maintenant - new Date(e.parti_le).getTime()) / 60_000));
    const duree = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
    return `Parti sur ${e.crise_nom} · depuis ${duree}`;
  }
  return 'Départ : ' + (etat.moments ?? []).map(m => m.nom).join(' · ');
}

/** La carte ne se montre que pendant un départ, ou à un moment prévu (28/11/2026). */
export const carteVide = (etat: EngagementTerrain | null): boolean => !etat || (!etat.en_cours && !(etat.moments ?? []).length);

/**
 * « Je pars », « je rentre » en tête de Mes missions (28/11/2026), comme dans l'application
 * Android : deux gestes, l'heure du serveur, et le déplacement — facultatif — pour le relevé
 * kilométrique.
 *
 * Elle n'apparaît qu'à un moment précis : une autorité m'a demandé de me mobiliser, ou je tiens un
 * poste qui commence dans moins de trois heures — et bien sûr pendant un départ en cours. Elle se
 * réduit à une ligne, et le reste d'une fois sur l'autre. Relue toutes les cinq minutes : elle
 * apparaît d'elle-même trois heures avant un poste.
 *
 * Pas d'estimation GPS de la distance ici : sur iPhone, la position ne part qu'application ouverte,
 * elle ne mesurerait qu'une partie du trajet.
 */
@Component({
  selector: 'app-depart-retour-terrain',
  imports: [DatePipe, FormsModule, RouterLink],
  template: `
    @if (etat(); as etat) {
      @if (!vide()) {
        <section class="carte" [class.parti]="etat.en_cours">
          <button type="button" class="entete" (click)="basculer()" [attr.aria-expanded]="!reduite()">
            <span class="titre" [class.une-ligne]="reduite()">{{ titre() }}</span>
            <span class="bascule">{{ reduite() ? 'Afficher ▾' : 'Réduire ▴' }}</span>
          </button>
          @if (etat.en_cours; as e) {
            @if (!reduite() && e.equipe_nom) { <p class="discret">Avec {{ e.equipe_nom }}</p> }
            <button type="button" class="principal" [disabled]="envoi()" (click)="ouvrirRetour()">Je rentre</button>
          } @else if (!reduite()) {
            <p>Déclarez votre départ : c'est ce qui compte votre temps et vos kilomètres.</p>
            @if (moments().length > 1) {
              <label>Pour
                <select [(ngModel)]="cible">
                  @for (m of moments(); track m.cible) { <option [value]="m.cible">{{ m.nom }}</option> }
                </select></label>
            }
            @if (moment(); as m) {
              <p class="discret">{{ m.detail }}@if (m.raison === 'poste' && m.debut) { · à {{ m.debut | date:'HH:mm' }} }</p>
            }
            @if (etat.equipes.length > 1 && cible.startsWith('c:')) {
              <label>Avec
                <select [(ngModel)]="equipe">
                  <option value="">— sans équipe —</option>
                  @for (q of etat.equipes; track q.id) { <option [value]="q.id">{{ q.nom }}</option> }
                </select></label>
            }
            <label>Je pars
              <select [(ngModel)]="departDe">
                <option value="DOMICILE">de mon domicile</option>
                <option value="HEBERGEMENT">de mon hébergement sur site{{ hebergement() ? ' (' + hebergement() + ')' : '' }}</option>
              </select></label>
            @if (etat.vehicules?.length) {
              <label>Véhicule
                <select [(ngModel)]="vehicule">
                  <option value="">— sans mon véhicule —</option>
                  @for (v of etat.vehicules; track v.id) { <option [value]="v.id">{{ v.designation }}</option> }
                </select></label>
              @if (vehicule) {
                <label>Compteur au départ (facultatif)
                  <input type="text" inputmode="numeric" maxlength="9" [ngModel]="compteurDepart" (ngModelChange)="compteurDepart = chiffres($event)"></label>
              }
            }
            <button type="button" class="principal" [disabled]="!cible || envoi()" (click)="partir()">Je pars</button>
          }
          @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
          @if (message()) { <p class="discret" role="status">{{ message() }} <a routerLink="/terrain/releve">Mon relevé</a></p> }
        </section>
      }
    }

    @if (retourOuvert() && etat()?.en_cours; as e) {
      <div class="voile" role="dialog" aria-modal="true" aria-labelledby="titre-retour">
        <div class="feuille">
          <h2 id="titre-retour">Je rentre</h2>
          <label>Je rentre
            <select [(ngModel)]="retourA">
              <option value="DOMICILE">à mon domicile</option>
              <option value="HEBERGEMENT">à mon hébergement sur site</option>
            </select></label>
          <h3>Mon déplacement (facultatif)</h3>
          @if (e.compteur_depart) {
            <label>Compteur à l'arrivée
              <input type="text" inputmode="numeric" maxlength="9" [ngModel]="compteurArrivee" (ngModelChange)="compteurArrivee = chiffres($event)">
              <small>{{ parCompteurs() !== null ? 'Soit ' + parCompteurs() + ' km (départ : ' + e.compteur_depart + ')' : 'Au départ : ' + e.compteur_depart }}</small></label>
          }
          @if (parCompteurs() === null) {
            <label>Kilomètres aller-retour
              <input type="text" inputmode="decimal" maxlength="7" [ngModel]="kilometres" (ngModelChange)="kilometres = montant($event)"></label>
          }
          <label>Arrivée <input type="text" maxlength="200" [(ngModel)]="arrivee"></label>
          <label>Motif <input type="text" maxlength="300" [(ngModel)]="motif"></label>
          <label class="case"><input type="checkbox" [(ngModel)]="allerRetour"> Aller-retour</label>
          @for (t of tickets; track t.nature) {
            <div class="ticket">
              <label>{{ t.libelle }}
                <input type="text" inputmode="decimal" maxlength="7" [ngModel]="t.montant" (ngModelChange)="t.montant = montant($event)"></label>
              @if (t.apercu) { <img [src]="t.apercu" alt="Ticket photographié"> }
              <label class="photo" [class.inactif]="!t.montant.trim()">
                {{ t.photo ? 'Refaire' : 'Ticket' }}
                <input type="file" accept="image/*" capture="environment" [disabled]="!t.montant.trim()" (change)="photographier(t, $event)">
              </label>
            </div>
          }
          <p class="discret">Tout se complète ensuite dans Mon relevé.</p>
          @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
          <div class="boutons">
            <button type="button" class="secondaire" [disabled]="envoi()" (click)="fermerRetour()">Annuler</button>
            <button type="button" class="principal" [disabled]="envoi()" (click)="rentrer()">Je rentre</button>
          </div>
        </div>
      </div>
    }
  `,
  styles: [`
    .carte { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; padding: 12px 14px; border-radius: 12px;
             background: var(--ac-surface, #fff); border: 1px solid var(--ac-border, #e5e7eb); border-left: 4px solid var(--brand-primary, #2563eb); }
    .carte.parti { border-left-color: var(--ac-amber-text, #b45309); }
    .carte p { margin: 0; font-size: .9rem; }
    .entete { display: flex; align-items: center; gap: 8px; width: 100%; padding: 0; border: 0; background: none; font: inherit;
              color: inherit; text-align: left; cursor: pointer; min-height: 32px; }
    .entete:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    .titre { flex: 1; font-weight: 600; }
    .titre.une-ligne { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .bascule { color: var(--brand-primary, #2563eb); font-size: .82rem; font-weight: 600; white-space: nowrap; }
    label { display: flex; flex-direction: column; gap: 3px; font-size: .82rem; color: var(--ac-text-muted, #6b7280); }
    label.case { flex-direction: row; align-items: center; gap: 8px; color: inherit; font-size: .9rem; }
    select, input[type=text] { font: inherit; font-size: 16px; padding: 10px; border-radius: 8px; min-height: 44px; box-sizing: border-box;
             border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-text, #1f2937); }
    small { color: var(--ac-text-muted, #6b7280); }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .erreur { color: var(--ac-red-text, #b91c1c); font-size: .88rem; margin: 0; }
    .principal, .secondaire { flex: 1; min-height: 44px; border-radius: 10px; padding: 12px; font: inherit; font-weight: 600; cursor: pointer; }
    .principal { border: 0; background: var(--brand-primary, #2563eb); color: #fff; }
    .secondaire { border: 1px solid var(--ac-border, #d1d5db); background: var(--ac-surface, #fff); color: var(--ac-text, #1f2937); }
    .principal:disabled, .secondaire:disabled { opacity: .6; }
    .voile { position: fixed; inset: 0; z-index: 1000; background: rgba(0, 0, 0, .45); display: flex; align-items: flex-end; }
    .feuille { width: 100%; max-height: 92vh; overflow-y: auto; box-sizing: border-box; display: flex; flex-direction: column; gap: 8px;
               padding: 16px 16px calc(16px + env(safe-area-inset-bottom)); border-radius: 16px 16px 0 0;
               background: var(--ac-bg, var(--ac-surface, #fff)); color: var(--ac-text, #1f2937); }
    .feuille h2 { font-size: 1.15rem; margin: 0; }
    .feuille h3 { font-size: .95rem; margin: 6px 0 0; }
    .ticket { display: flex; align-items: flex-end; gap: 8px; }
    .ticket > label:first-child { flex: 1; }
    .ticket img { width: 44px; height: 44px; object-fit: cover; border-radius: 6px; }
    .photo { position: relative; justify-content: center; align-items: center; min-height: 44px; min-width: 76px; padding: 0 10px;
             border-radius: 10px; border: 1px solid var(--ac-border, #d1d5db); color: var(--brand-primary, #2563eb); font-weight: 600; font-size: .9rem; }
    .photo.inactif { opacity: .5; }
    .photo input { position: absolute; inset: 0; opacity: 0; }
    .boutons { display: flex; gap: 8px; margin-top: 4px; }
  `],
})
export class DepartRetourTerrainComponent implements OnInit, OnDestroy {
  private service = inject(ReleveTerrainService);
  readonly etat = signal<EngagementTerrain | null>(null);
  readonly envoi = signal(false);
  readonly erreur = signal<string | null>(null);
  readonly message = signal<string | null>(null);
  readonly reduite = signal(DepartRetourTerrainComponent.lireReduite());
  readonly retourOuvert = signal(false);
  private minuterie?: ReturnType<typeof setInterval>;
  private horloge = signal(Date.now());

  readonly vide = computed(() => carteVide(this.etat()));
  readonly titre = computed(() => { const e = this.etat(); return e ? titreCarte(e, this.horloge()) : ''; });
  readonly moments = computed<MomentDepart[]>(() => this.etat()?.moments ?? []);

  // Départ
  cible = '';
  equipe = '';
  departDe = 'DOMICILE';
  vehicule = '';
  compteurDepart = '';
  // Retour
  retourA = 'DOMICILE';
  compteurArrivee = '';
  kilometres = '';
  arrivee = '';
  motif = '';
  allerRetour = true;
  tickets: { nature: 'PEAGE' | 'STATIONNEMENT'; libelle: string; montant: string; photo: Blob | null; apercu: string | null }[] = [];

  readonly chiffres = (v: string) => entier(v);
  readonly montant = (v: string) => decimal(v);

  ngOnInit(): void {
    this.lire();
    this.minuterie = setInterval(() => { this.horloge.set(Date.now()); this.lire(); }, 300_000);
  }

  ngOnDestroy(): void {
    clearInterval(this.minuterie);
    this.liberer();
  }

  moment(): MomentDepart | undefined { return this.moments().find(m => m.cible === this.cible); }

  hebergement(): string {
    return this.etat()?.crises.find(c => `c:${c.id}` === this.cible)?.hebergement ?? '';
  }

  parCompteurs(): number | null { return kmCompteurs(this.etat()?.en_cours?.compteur_depart, this.compteurArrivee); }

  lire(): void {
    // Hors réseau, la carte garde le dernier état lu.
    this.service.engagement().subscribe({ next: (e) => this.recevoir(e), error: () => {} });
  }

  private recevoir(etat: EngagementTerrain): void {
    this.etat.set(etat);
    this.horloge.set(Date.now());
    const cibles = (etat.moments ?? []).map(m => m.cible);
    if (!cibles.includes(this.cible)) this.cible = cibles[0] ?? '';
    if (etat.equipes.length === 1) this.equipe = etat.equipes[0].id;
    this.departDe = this.hebergement() ? 'HEBERGEMENT' : 'DOMICILE';
    if (etat.vehicules?.length === 1 && !this.vehicule) this.vehicule = etat.vehicules[0].id;
  }

  basculer(): void {
    this.reduite.update(r => !r);
    try { localStorage.setItem(CLE_REDUITE, this.reduite() ? '1' : '0'); } catch { /* navigation privée */ }
  }

  private static lireReduite(): boolean {
    try { return localStorage.getItem(CLE_REDUITE) === '1'; } catch { return false; }
  }

  partir(): void {
    if (!this.cible || this.envoi()) return;
    this.envoi.set(true); this.erreur.set(null); this.message.set(null);
    this.service.partir(this.cible, this.equipe || null, this.departDe, this.vehicule || null, this.compteurDepart).subscribe({
      next: (e) => { this.envoi.set(false); this.compteurDepart = ''; this.recevoir(e); this.message.set('Départ déclaré.'); },
      error: (err) => { this.envoi.set(false); this.erreur.set(this.motifRefus(err, "Le départ n'a pas pu être enregistré.")); },
    });
  }

  ouvrirRetour(): void {
    const e = this.etat()?.en_cours;
    if (!e) return;
    this.erreur.set(null);
    this.liberer();
    this.retourA = e.depart_de || 'DOMICILE';
    this.compteurArrivee = this.kilometres = '';
    this.arrivee = e.arrivee_proposee ?? '';
    this.motif = e.motif_propose ?? '';
    this.allerRetour = true;
    this.tickets = [
      { nature: 'PEAGE', libelle: 'Péage (€)', montant: '', photo: null, apercu: null },
      { nature: 'STATIONNEMENT', libelle: 'Stationnement (€)', montant: '', photo: null, apercu: null },
    ];
    this.retourOuvert.set(true);
  }

  fermerRetour(): void {
    if (this.envoi()) return;
    this.retourOuvert.set(false);
    this.liberer();
  }

  async photographier(t: DepartRetourTerrainComponent['tickets'][number], evenement: Event): Promise<void> {
    const champ = evenement.target as HTMLInputElement;
    const fichier = champ.files?.[0];
    champ.value = '';
    if (!fichier) return;
    try {
      // Réduite, sans position : c'est un justificatif, pas un constat.
      const prete = await preparerPhoto(fichier, null, 'terrain');
      if (t.apercu) URL.revokeObjectURL(t.apercu);
      t.photo = new Blob([prete.octets], { type: 'image/jpeg' });
      t.apercu = URL.createObjectURL(t.photo);
    } catch {
      this.erreur.set('Cette photo est illisible : reprenez-la.');
    }
  }

  /** « Je rentre ». Un ticket photographié part ensuite, rattaché à la ligne close : son montant
   * n'est donc pas envoyé avec le retour, pour ne pas le compter deux fois. */
  rentrer(): void {
    const e = this.etat()?.en_cours;
    if (!e || this.envoi()) return;
    const km = this.parCompteurs();
    const corps: Record<string, string | boolean> = {};
    if (km === null && this.kilometres.trim()) corps['kilometres'] = this.kilometres.trim();
    if (this.compteurArrivee.trim()) corps['compteur_arrivee'] = this.compteurArrivee.trim();
    // Les valeurs proposées sont celles que le serveur pose de lui-même : on n'envoie que ce que
    // la personne a changé.
    if (this.arrivee.trim() && this.arrivee !== (e.arrivee_proposee ?? '')) corps['lieu_arrivee'] = this.arrivee.trim();
    if (this.motif.trim() && this.motif !== (e.motif_propose ?? '')) corps['motif'] = this.motif.trim();
    if (!this.allerRetour) corps['aller_retour'] = false;
    for (const t of this.tickets) {
      if (t.montant.trim() && !t.photo) corps[t.nature === 'PEAGE' ? 'peage' : 'stationnement'] = t.montant.trim();
    }
    const avecPhoto = this.tickets.filter(t => t.photo && t.montant.trim());
    this.envoi.set(true); this.erreur.set(null); this.message.set(null);
    this.service.rentrer(this.retourA, corps).subscribe({
      next: (reponse) => {
        const ligne = reponse.ligne_rentree;
        const envois = ligne && avecPhoto.length
          ? forkJoin(avecPhoto.map(t => this.service.ajouterFrais(ligne, t.nature, t.montant, t.photo).pipe(
              map(() => true), catchError(() => of(false)))))
          : of([] as boolean[]);
        envois.subscribe(resultats => {
          this.envoi.set(false);
          this.recevoir(reponse);
          this.retourOuvert.set(false);
          this.liberer();
          this.message.set(resultats.every(Boolean) ? 'Retour déclaré.'
            : "Retour déclaré, mais un ticket n'est pas parti : ajoutez-le dans Mon relevé.");
        });
      },
      error: (err) => { this.envoi.set(false); this.erreur.set(this.motifRefus(err, "Le retour n'a pas pu être enregistré.")); },
    });
  }

  private motifRefus(err: unknown, defaut: string): string {
    if (HorsLigneService.estHorsLigne(err)) return SANS_RESEAU;
    return (err as { error?: { detail?: string } })?.error?.detail || defaut;
  }

  private liberer(): void {
    for (const t of this.tickets) if (t.apercu) URL.revokeObjectURL(t.apercu);
    this.tickets.forEach(t => { t.apercu = null; t.photo = null; });
  }
}
