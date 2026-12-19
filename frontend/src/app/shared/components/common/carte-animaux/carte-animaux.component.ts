import {
  AfterViewInit, Component, DoCheck, ElementRef, EventEmitter, Input, OnDestroy, Output, ViewChild, signal,
} from '@angular/core';
import maplibregl from 'maplibre-gl';

import { styleCarte } from '../../../utils/carte-style';
import { AccueilAnimaux, EtatLot, LotAnimaux } from '../../../../services/elevage.service';
import { centreParDefaut, zoomParDefaut } from '../../../utils/territoire';

/** Couleur d'un lot selon son état ; les lieux d'accueil sont bleus (validés) ou gris (proposés). */
export const COULEURS_CARTE_ANIMAUX: Record<EtatLot | 'accueil' | 'accueil_propose', string> = {
  EN_PLACE: '#15803d',
  A_EVACUER: '#dc2626',
  EN_COURS: '#f59e0b',
  EVACUE: '#6b7280',
  MIS_A_L_ABRI: '#7c3aed',
  RETOURNE: '#0d9488',
  accueil: '#2563eb',
  accueil_propose: '#94a3b8',
};

export const LEGENDE_CARTE_ANIMAUX = [
  { couleur: COULEURS_CARTE_ANIMAUX.EN_PLACE, libelle: 'En place' },
  { couleur: COULEURS_CARTE_ANIMAUX.A_EVACUER, libelle: 'À évacuer' },
  { couleur: COULEURS_CARTE_ANIMAUX.EN_COURS, libelle: 'Évacuation en cours' },
  { couleur: COULEURS_CARTE_ANIMAUX.EVACUE, libelle: 'Évacué' },
  { couleur: COULEURS_CARTE_ANIMAUX.MIS_A_L_ABRI, libelle: 'Mis à l\'abri sur place' },
  { couleur: COULEURS_CARTE_ANIMAUX.accueil, libelle: 'Lieu d\'accueil' },
];

/**
 * Carte des animaux d'élevage (12/12/2026) : les lots (ronds, couleur de leur état) et les
 * lieux d'accueil (carrés bleus). Toucher un point le désigne. Même construction que la
 * mini-carte des marqueurs du pilotage ; sans WebGL, la carte s'efface et la liste suffit.
 */
@Component({
  selector: 'app-carte-animaux',
  standalone: true,
  template: `
    @if (disponible()) {
      <div class="carte-animaux" #hote role="img"
           [attr.aria-label]="'Carte des chevaux, troupeaux et basse-cour : ' + lots.length + ' lot(s), ' + accueils.length + ' lieu(x) d’accueil'"></div>
    } @else {
      <p class="sans-carte">Carte indisponible sur cet appareil : la liste suffit.</p>
    }
    <p class="legende">
      @for (l of legende; track l.libelle) { <span><i [style.background]="l.couleur"></i>{{ l.libelle }}</span> }
    </p>
  `,
  styles: [`
    :host { display: block; }
    .carte-animaux { height: 22rem; border-radius: 8px; overflow: hidden; border: 1px solid var(--ac-border, #d1d5db); }
    .sans-carte { color: var(--ac-text-muted, #6b7280); font-size: .9rem; }
    .legende { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 6px 0 0; font-size: .75rem; color: var(--ac-text-muted, #6b7280); }
    .legende i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; vertical-align: -1px; }
  `],
})
export class CarteAnimauxComponent implements AfterViewInit, DoCheck, OnDestroy {
  @Input() lots: LotAnimaux[] = [];
  @Input() accueils: AccueilAnimaux[] = [];
  @Output() choisi = new EventEmitter<{ genre: 'lot' | 'accueil'; id: string }>();
  @ViewChild('hote') hote?: ElementRef<HTMLDivElement>;

  readonly disponible = signal(true);
  readonly legende = LEGENDE_CARTE_ANIMAUX;
  private map?: maplibregl.Map;
  private prete = false;
  private cadree = false;
  private dernierEtat = '';

  ngAfterViewInit(): void {
    if (!this.hote) return;
    try {
      this.map = new maplibregl.Map({ container: this.hote.nativeElement, style: styleCarte(), center: centreParDefaut(), zoom: zoomParDefaut(),
                                      attributionControl: { compact: true } });
    } catch {
      this.disponible.set(false);
      return;
    }
    this.map.on('load', () => {
      const map = this.map!;
      map.addSource('animaux', { type: 'geojson', data: this.donnees() });
      map.addLayer({
        id: 'animaux', type: 'circle', source: 'animaux',
        paint: {
          'circle-radius': ['case', ['==', ['get', 'genre'], 'accueil'], 8, 7],
          'circle-color': ['get', 'couleur'],
          'circle-stroke-color': ['case', ['get', 'alerte'], '#111827', '#ffffff'],
          'circle-stroke-width': ['case', ['get', 'alerte'], 3, 1.5],
        },
      });
      map.on('click', 'animaux', (e) => {
        const p = e.features?.[0]?.properties as { id?: string; genre?: 'lot' | 'accueil' } | undefined;
        if (p?.id && p.genre) this.choisi.emit({ genre: p.genre, id: p.id });
      });
      map.on('mouseenter', 'animaux', () => map.getCanvas().style.cursor = 'pointer');
      map.on('mouseleave', 'animaux', () => map.getCanvas().style.cursor = '');
      this.prete = true;
      this.dernierEtat = '';
      this.ngDoCheck();
    });
  }

  ngDoCheck(): void {
    if (!this.prete || !this.map) return;
    const etat = this.lots.map(l => `${l.id}:${l.etat}:${l.latitude}`).join(',') + '|'
      + this.accueils.map(a => `${a.id}:${a.valide}`).join(',');
    if (etat === this.dernierEtat) return;
    this.dernierEtat = etat;
    (this.map.getSource('animaux') as maplibregl.GeoJSONSource | undefined)?.setData(this.donnees());
    this.cadrer();
  }

  ngOnDestroy(): void { this.map?.remove(); }

  donnees(): GeoJSON.FeatureCollection {
    const lots = this.lots.filter(l => l.latitude != null && l.longitude != null).map(l => ({
      type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: [l.longitude!, l.latitude!] },
      properties: { id: l.id, genre: 'lot', couleur: COULEURS_CARTE_ANIMAUX[l.etat] ?? '#111827',
                    alerte: l.etat === 'A_EVACUER' || (l.effectifs?.perdus ?? 0) > 0 },
    }));
    const accueils = this.accueils.filter(a => a.latitude != null && a.longitude != null).map(a => ({
      type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: [a.longitude!, a.latitude!] },
      properties: { id: a.id, genre: 'accueil', couleur: a.valide ? COULEURS_CARTE_ANIMAUX.accueil : COULEURS_CARTE_ANIMAUX.accueil_propose,
                    alerte: (a.occupation?.melanges?.length ?? 0) > 0 },
    }));
    return { type: 'FeatureCollection', features: [...lots, ...accueils] };
  }

  private cadrer(): void {
    const points = this.donnees().features.map(f => (f.geometry as GeoJSON.Point).coordinates as [number, number]);
    if (this.cadree || !this.map || !points.length) return;
    this.cadree = true;
    if (points.length === 1) {
      this.map.jumpTo({ center: points[0], zoom: 13 });
      return;
    }
    const bornes = new maplibregl.LngLatBounds();
    points.forEach(p => bornes.extend(p));
    this.map.fitBounds(bornes, { padding: 30, maxZoom: 14, duration: 0 });
  }
}
