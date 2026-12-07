import { AfterViewInit, Component, ElementRef, OnDestroy, ViewChild, computed, effect, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import maplibregl from 'maplibre-gl';
import { EtoilesComponent } from '../commun';
import { Annonce } from '../platexco.service';

/** Annonces regroupées par collectivité : elles partagent le même point (centre de la commune). */
export interface GroupeCarte {
  collectivite: string;
  position: [number, number];
  chezNous: boolean;
  annonces: Annonce[];
}

export function grouperParCollectivite(annonces: Annonce[]): GroupeCarte[] {
  const groupes = new Map<string, GroupeCarte>();
  for (const a of annonces) {
    if (!a.position) continue;
    const g = groupes.get(a.institution.id);
    if (g) { g.annonces.push(a); continue; }
    groupes.set(a.institution.id, {
      collectivite: a.institution.nom, position: a.position, chezNous: a.est_a_nous, annonces: [a],
    });
  }
  return [...groupes.values()];
}

/** Fond OpenStreetMap en tuiles raster : le même fond public que la carte d'Assista-Crise. */
const STYLE_OSM: maplibregl.StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: 'raster', tileSize: 256, maxzoom: 19,
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    },
  },
  layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
};

/** Carte des annonces. Chaque collectivité est placée au centre de sa commune (référentiel
 * public), jamais au lieu de remise : on voit QUI prête et à quelle distance, pas où est rangé
 * le matériel. Un clic sur un repère liste ses annonces sous la carte. */
@Component({
  selector: 'px-carte-annonces',
  imports: [RouterLink, EtoilesComponent],
  template: `
    <div class="cadre">
      <div #conteneur class="carte-fond" role="region" aria-label="Carte des annonces"></div>
      @if (indisponible()) {
        <p class="indisponible">La carte ne peut pas s'afficher sur cet appareil. La liste reste disponible.</p>
      }
    </div>
    @if (sansPosition() > 0) {
      <p class="note">{{ sansPosition() }} annonce{{ sansPosition() > 1 ? 's' : '' }} sans commune connue, visible{{ sansPosition() > 1 ? 's' : '' }} dans la liste seulement.</p>
    }
    @if (choisi(); as g) {
      <section class="choix" aria-live="polite">
        <h3>{{ g.collectivite }} @if (g.chezNous) { <span class="nous">chez nous</span> }</h3>
        <ul>
          @for (a of g.annonces; track a.id) {
            <li>
              <a [routerLink]="['/annonces', a.id]">
                <span class="type" [class]="a.type">{{ a.type_libelle }}</span>
                <span class="titre">{{ a.titre }}</span>
                <px-etoiles [valeur]="a.etoiles" />
              </a>
            </li>
          }
        </ul>
      </section>
    } @else if (groupes().length) {
      <p class="note">Touchez un repère pour voir les annonces de la collectivité.</p>
    }
  `,
  styles: [`
    .cadre { position: relative; }
    .carte-fond { height: min(62vh, 560px); min-height: 320px; border: 1px solid var(--trait);
                  border-radius: var(--rayon); overflow: hidden; background: var(--surface-2); }
    .indisponible { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; padding: 20px;
                    text-align: center; color: var(--texte-doux); }
    .note { margin: 10px 0 0; color: var(--texte-doux); font-size: .9rem; }
    .choix { margin-top: 14px; background: var(--surface); border: 1px solid var(--trait);
             border-radius: var(--rayon); padding: 14px 16px; }
    .choix h3 { margin: 0 0 10px; display: flex; align-items: center; gap: 10px; }
    .nous { font: 600 .8rem/1 var(--corps); color: var(--orange-texte); background: var(--orange-pale);
            padding: 4px 8px; border-radius: 999px; }
    ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
    li a { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 10px;
           padding: 8px 10px; border-radius: 4px; color: inherit; text-decoration: none; }
    li a:hover { background: var(--surface-2); }
    .titre { font-weight: 600; }
    :host ::ng-deep .repere { min-width: 30px; height: 30px; padding: 0 8px; border-radius: 999px;
      display: grid; place-items: center; background: var(--orange); color: #1a0d03; cursor: pointer;
      font: 700 .9rem/1 var(--corps); border: 2px solid #fff; box-shadow: 0 1px 4px rgba(0,0,0,.35); }
    :host ::ng-deep .repere.nous { background: var(--anthracite); color: #fff; }
    :host ::ng-deep .repere.actif { outline: 3px solid var(--orange-texte); outline-offset: 2px; }
  `],
})
export class CarteAnnoncesComponent implements AfterViewInit, OnDestroy {
  readonly annonces = input<Annonce[]>([]);
  /** Centre de la commune de la collectivité qui regarde, [lon, lat]. */
  readonly centre = input<[number, number] | null>(null);

  @ViewChild('conteneur', { static: true }) private conteneur!: ElementRef<HTMLDivElement>;
  readonly groupes = computed(() => grouperParCollectivite(this.annonces()));
  readonly sansPosition = computed(() => this.annonces().filter(a => !a.position).length);
  readonly choisi = signal<GroupeCarte | null>(null);
  readonly indisponible = signal(false);
  private carte: maplibregl.Map | null = null;
  private reperes: maplibregl.Marker[] = [];

  constructor() {
    effect(() => {
      const groupes = this.groupes();
      this.choisi.set(null);
      if (this.carte) this.placer(groupes);
    });
  }

  ngAfterViewInit(): void {
    try {
      this.carte = new maplibregl.Map({
        container: this.conteneur.nativeElement,
        style: STYLE_OSM,
        center: this.centre() ?? [2.35, 46.6],
        zoom: this.centre() ? 8 : 5,
        attributionControl: { compact: true },
      });
      this.carte.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
      this.carte.on('error', () => { /* tuile manquante : sans effet sur les repères */ });
      this.placer(this.groupes());
    } catch {
      this.carte = null;
      this.indisponible.set(true);
    }
  }

  ngOnDestroy(): void {
    this.carte?.remove();
  }

  private placer(groupes: GroupeCarte[]): void {
    const carte = this.carte;
    if (!carte) return;
    this.reperes.forEach(r => r.remove());
    this.reperes = groupes.map(g => {
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'repere' + (g.chezNous ? ' nous' : '');
      el.textContent = String(g.annonces.length);
      el.setAttribute('aria-label', `${g.collectivite} : ${g.annonces.length} annonce${g.annonces.length > 1 ? 's' : ''}`);
      el.addEventListener('click', () => {
        this.reperes.forEach(r => r.getElement().classList.remove('actif'));
        el.classList.add('actif');
        this.choisi.set(g);
      });
      return new maplibregl.Marker({ element: el }).setLngLat(g.position).addTo(carte);
    });
    const points = groupes.map(g => g.position);
    if (this.centre()) points.push(this.centre()!);
    if (points.length > 1) {
      const limites = points.reduce((b, p) => b.extend(p), new maplibregl.LngLatBounds(points[0], points[0]));
      carte.fitBounds(limites, { padding: 50, maxZoom: 11, duration: 0 });
    } else if (points.length === 1) {
      carte.jumpTo({ center: points[0], zoom: 10 });
    }
  }
}
