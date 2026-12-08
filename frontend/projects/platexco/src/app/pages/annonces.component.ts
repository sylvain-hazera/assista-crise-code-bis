import { Component, ElementRef, computed, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { EtoilesComponent, PhotoDirective, PictoComponent } from '../commun';
import { Annonce, FiltresAnnonces, Portee, PlatexcoService, messageErreur } from '../platexco.service';
import { CarteAnnoncesComponent } from './carte-annonces.component';

@Component({
  selector: 'px-annonces',
  imports: [FormsModule, RouterLink, EtoilesComponent, PhotoDirective, PictoComponent, CarteAnnoncesComponent],
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">{{ libellePortee() }}</p>
          <h1>Annonces</h1>
          <p>Ce que les collectivités prêtent, échangent ou donnent. Contactez la collectivité, puis déclarez l'échange :
            il comptera une fois validé des deux côtés.</p>
        </div>
        <a class="btn btn-primaire" routerLink="/publier">Publier une annonce</a>
      </div>

      <div class="disposition">
        <form class="filtres carte" role="search" (ngSubmit)="charger(true)" (change)="charger()">
          <div class="champ">
            <label for="q">Rechercher</label>
            <div class="recherche">
              <input id="q" name="q" type="search" placeholder="tracteur, barrières, sable…" [(ngModel)]="filtres.q">
              <button class="btn btn-primaire" type="submit" aria-label="Rechercher">
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"
                  fill="none" stroke="currentColor" stroke-width="2.4"/><path d="M15.5 15.5 21 21" stroke="currentColor"
                  stroke-width="2.4" stroke-linecap="round"/></svg>
              </button>
            </div>
          </div>
          <label class="case crise"><input type="checkbox" name="mobilisable" [ngModel]="filtres.mobilisable === '1'"
                 (ngModelChange)="filtres.mobilisable = $event ? '1' : ''"> Mobilisable en urgence ou en crise</label>
          <fieldset>
            <legend class="etiquette">Type</legend>
            @for (t of types; track t.code) {
              <label class="case"><input type="checkbox" [name]="'type-' + t.code" [ngModel]="typesCoches.has(t.code)"
                     (ngModelChange)="basculerType(t.code, $event)"> <span class="type" [class]="t.code">{{ t.libelle }}</span></label>
            }
          </fieldset>
          <div class="champ">
            <label for="categorie">Catégorie</label>
            <select id="categorie" name="categorie" [(ngModel)]="filtres.categorie">
              <option value="">Toutes</option>
              @for (c of platexco.moi()?.choix?.categorie ?? []; track c.code) { <option [value]="c.code">{{ c.libelle }}</option> }
            </select>
          </div>
          <div class="champ">
            <label for="etoiles">Étoiles au plus</label>
            <select id="etoiles" name="etoiles_max" [(ngModel)]="filtres.etoiles_max">
              <option [ngValue]="null">Toutes</option>
              @for (n of [1, 2, 3, 4]; track n) { <option [ngValue]="n">{{ n }} étoile{{ n > 1 ? 's' : '' }}</option> }
            </select>
          </div>
          <fieldset>
            <legend class="etiquette">Jusqu'où</legend>
            <label class="case"><input type="radio" name="portee" value="defaut" [(ngModel)]="filtres.portee">
              Mon département et ses abords</label>
            <label class="case"><input type="radio" name="portee" value="region" [(ngModel)]="filtres.portee"> Ma région</label>
            <label class="case"><input type="radio" name="portee" value="france" [(ngModel)]="filtres.portee"> Toute la France</label>
          </fieldset>
          <div class="champ">
            <label for="distance">À moins de</label>
            <select id="distance" name="distance_max" [(ngModel)]="filtres.distance_max">
              <option [ngValue]="null">Sans limite</option>
              @for (d of [10, 20, 30, 50, 100]; track d) { <option [ngValue]="d">{{ d }} km</option> }
            </select>
          </div>
          <label class="case"><input type="checkbox" name="tri" [ngModel]="filtres.tri === 'distance'"
                 (ngModelChange)="filtres.tri = $event ? 'distance' : ''"> Les plus proches d'abord</label>
        </form>

        <section #resultats class="resultats" aria-live="polite">
          @if (erreur()) { <p class="message erreur">{{ erreur() }}</p> }
          @if (chargement()) {
            <p class="etiquette">Chargement…</p>
          } @else if (!annonces().length) {
            <div class="vide">Aucune annonce ne correspond. Élargissez à la région ou à toute la France.</div>
          } @else {
            <div class="barre-resultats">
              <p class="compte etiquette chiffres">{{ annonces().length }} annonce{{ annonces().length > 1 ? 's' : '' }}</p>
              <button type="button" class="btn-lien actualiser" (click)="charger(true)">Actualiser</button>
              <div class="vues" role="group" aria-label="Affichage">
                <button type="button" [class.actif]="vue() === 'liste'" [attr.aria-pressed]="vue() === 'liste'" (click)="vue.set('liste')">Liste</button>
                <button type="button" [class.actif]="vue() === 'carte'" [attr.aria-pressed]="vue() === 'carte'" (click)="vue.set('carte')">Carte</button>
              </div>
            </div>
            @if (vue() === 'carte') {
              <px-carte-annonces [annonces]="annonces()" [centre]="platexco.moi()?.position ?? null" />
            } @else {
            <div class="grille">
              @for (a of annonces(); track a.id) {
                <a class="annonce" [routerLink]="['/annonces', a.id]">
                  <div class="visuel">
                    @if (a.photos.length) { <img [pxPhoto]="a.photos[0].url" [alt]="a.titre"> }
                    @else { <px-picto [categorie]="a.categorie" /> }
                    <span class="type" [class]="a.type">{{ a.type_libelle }}</span>
                    @if (a.mobilisable_crise) { <span class="pastille-crise">Mobilisable en crise</span> }
                  </div>
                  <div class="corps">
                    <h3>{{ a.titre }}</h3>
                    <p class="ou">{{ a.institution.nom }}
                      @if (a.est_a_nous) { <span> · chez nous</span> }
                      @else if (a.distance_km !== null) { <span class="chiffres"> · {{ a.distance_km }} km</span> }</p>
                    <div class="bas">
                      <px-etoiles [valeur]="a.etoiles" />
                      <span class="dispo">{{ dispo(a) }}</span>
                    </div>
                  </div>
                </a>
              }
            </div>
            }
          }
        </section>
      </div>
    </div>
  `,
  styles: [`
    .disposition { display: grid; grid-template-columns: 260px 1fr; gap: 24px; align-items: start; }
    .filtres { display: grid; gap: 18px; position: sticky; top: 88px; }
    fieldset { border: 0; padding: 0; margin: 0; display: grid; gap: 6px; }
    legend { margin-bottom: 4px; }
    .case { display: flex; align-items: center; gap: 8px; font-size: .95rem; cursor: pointer; }
    .barre-resultats { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }
    .compte { margin: 0; margin-right: auto; }
    .recherche { display: flex; gap: 6px; }
    .recherche input { flex: 1; min-width: 0; }
    .recherche .btn { padding: 0 12px; display: inline-grid; place-items: center; }
    .case.crise { font-weight: 600; }
    .resultats { scroll-margin-top: 88px; }
    .pastille-crise { position: absolute; right: 10px; bottom: 10px; background: var(--anthracite); color: #fff;
                      font: 600 .75rem/1 var(--corps); padding: 5px 8px; border-radius: 999px; }
    .vues { display: inline-flex; border: 1px solid var(--trait); border-radius: var(--rayon); overflow: hidden; }
    .vues button { background: var(--surface); color: inherit; border: 0; padding: 6px 14px; font: 600 .9rem/1.2 var(--corps); cursor: pointer; }
    .vues button + button { border-left: 1px solid var(--trait); }
    .vues button.actif { background: var(--anthracite); color: #fff; }
    .vues button:focus-visible { outline: 2px solid var(--orange); outline-offset: -2px; }
    .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 16px; }
    .annonce { display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--trait);
               border-radius: var(--rayon); overflow: hidden; color: inherit; text-decoration: none;
               transition: border-color .15s, transform .15s; }
    .annonce:hover { border-color: var(--orange); transform: translateY(-2px); }
    .visuel { position: relative; aspect-ratio: 4 / 3; background: var(--surface-2); }
    .visuel img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .visuel .type { position: absolute; left: 10px; top: 10px; }
    .corps { padding: 12px 14px 14px; display: grid; gap: 4px; flex: 1; align-content: start; }
    .ou { margin: 0; color: var(--texte-doux); font-size: .9rem; }
    .bas { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 6px; }
    .dispo { font-size: .85rem; color: var(--texte-doux); }
    @media (max-width: 860px) {
      .disposition { grid-template-columns: 1fr; }
      .filtres { position: static; }
    }
  `],
})
export class AnnoncesComponent {
  readonly platexco = inject(PlatexcoService);
  readonly annonces = signal<Annonce[]>([]);
  readonly chargement = signal(true);
  readonly erreur = signal('');
  readonly vue = signal<'liste' | 'carte'>('liste');
  readonly types = [
    { code: 'PRET', libelle: 'Prêt' }, { code: 'ECHANGE', libelle: 'Échange' }, { code: 'DON', libelle: 'Don' },
  ];
  typesCoches = new Set<string>();
  filtres: FiltresAnnonces = { q: '', categorie: '', etoiles_max: null, portee: 'defaut', distance_max: null, tri: '', mobilisable: '' };
  private readonly resultats = viewChild<ElementRef<HTMLElement>>('resultats');
  private portee = signal<Portee>('defaut');
  readonly libellePortee = computed(() => {
    const moi = this.platexco.moi();
    const dep = moi?.collectivite?.departement_code;
    return { defaut: dep ? `Département ${dep} et ${moi?.rayon_limitrophe_km ?? 15} km autour` : 'Mon secteur',
             region: 'Ma région', france: 'Toute la France' }[this.portee()];
  });

  constructor() { this.charger(); }

  basculerType(code: string, coche: boolean): void {
    if (coche) this.typesCoches.add(code); else this.typesCoches.delete(code);
  }

  /** Recharge la liste ; `allerAuxResultats` (bouton Rechercher, Actualiser) y ramène l'écran,
   *  utile sur téléphone où les filtres passent au-dessus. */
  charger(allerAuxResultats = false): void {
    this.chargement.set(true);
    if (allerAuxResultats) {
      const zone = this.resultats()?.nativeElement;
      const haut = zone?.getBoundingClientRect().top ?? 0;
      if (zone && (haut < 0 || haut > window.innerHeight * .6)) {
        zone.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
      }
    }
    this.portee.set(this.filtres.portee ?? 'defaut');
    this.platexco.annonces({ ...this.filtres, type: [...this.typesCoches].join(',') }).subscribe({
      next: a => { this.annonces.set(a); this.chargement.set(false); this.erreur.set(''); },
      error: e => { this.chargement.set(false); this.erreur.set(messageErreur(e, 'Les annonces ne se chargent pas.')); },
    });
  }

  dispo(a: Annonce): string {
    if (a.disponibilite === 'DELAI') return `Sous ${a.delai_jours} j`;
    if (a.disponibilite === 'PLANNING') return 'Selon planning';
    return 'Disponible';
  }
}
