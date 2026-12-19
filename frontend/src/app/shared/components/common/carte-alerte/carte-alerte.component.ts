import { AfterViewInit, ChangeDetectorRef, Component, ElementRef, Input, OnChanges, OnDestroy, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import maplibregl from 'maplibre-gl';

import { styleCarte } from '../../../utils/carte-style';
import * as dessin from '../../../utils/alerte-carte';
import { centreParDefaut, zoomParDefaut } from '../../../utils/territoire';

/**
 * La mini carte d'une alerte automatique (18/12/2026) : le phénomène tel qu'il était à l'heure
 * de l'alerte (core/alerte_orage.py), ou son seul point pour une alerte sans carte. Ne charge
 * rien : elle dessine ce qu'on lui donne.
 */
@Component({
  selector: 'app-carte-alerte',
  standalone: true,
  imports: [CommonModule],
  template: `
    @if (indisponible) { <p class="indisponible">La carte ne peut pas s'afficher sur ce poste (WebGL indisponible).</p> }
    <div #conteneur class="carte" [class.cachee]="indisponible"></div>
    @if (aUneCarte && !indisponible) {
      <p class="legende">
        <span class="cle contour"></span> orage
        <span class="cle couloir"></span> couloir s'il garde sa trajectoire (1 h, estimation)
        <span class="cle trace"></span> trace et direction
        <span class="cle atteinte"></span> communes atteintes, avec le délai
        <span class="cle passe"></span> contours précédents (suivi)
      </p>
    }`,
  styles: [`
    .carte { width: 100%; height: 18rem; border-radius: 8px; overflow: hidden; border: 1px solid var(--ac-border, #e5e7eb); }
    .cachee { display: none; }
    .indisponible, .legende { color: var(--ac-text-muted, #6b7280); font-size: .82rem; }
    .legende { display: flex; flex-wrap: wrap; gap: .25rem .9rem; align-items: center; margin: .35rem 0 0; }
    .cle { display: inline-block; width: .8rem; height: .8rem; border-radius: 2px; margin-right: -.6rem; vertical-align: middle; }
    .contour { background: #b91c1c; } .couloir { background: #fed7aa; border: 1px dashed #ea580c; }
    .trace { background: #1e293b; height: .2rem; } .atteinte { background: #ea580c; border-radius: 50%; }
    .passe { background: transparent; border: 1px solid #b91c1c; opacity: .6; }`],
})
export class CarteAlerteComponent implements AfterViewInit, OnChanges, OnDestroy {
  @ViewChild('conteneur', { static: true }) conteneur!: ElementRef<HTMLDivElement>;
  @Input() carte: GeoJSON.FeatureCollection | null | undefined = null;
  @Input() latitude: number | null = null;
  @Input() longitude: number | null = null;
  @Input() titre = '';
  @Input() etat: dessin.EtatAlerte | undefined;

  indisponible = false;
  private map: maplibregl.Map | null = null;
  private prete = false;
  private cadree = false;

  constructor(private detection: ChangeDetectorRef) {}

  get aUneCarte(): boolean { return !!this.carte?.features?.length; }

  ngAfterViewInit(): void {
    try {
      this.map = new maplibregl.Map({ container: this.conteneur.nativeElement, style: styleCarte(),
                                      center: this.latitude != null && this.longitude != null ? [this.longitude, this.latitude] : centreParDefaut(),
                                      zoom: this.latitude != null ? 9 : zoomParDefaut(),
                                      attributionControl: { compact: true } });
    } catch {
      this.indisponible = true;
      this.detection.detectChanges();
      return;
    }
    this.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    this.map.on('load', () => { this.prete = true; this.dessiner(); });
  }

  ngOnChanges(): void { if (this.prete) this.dessiner(); }

  ngOnDestroy(): void { this.map?.remove(); }

  private dessiner(): void {
    const map = this.map;
    if (!map) return;
    const donnees = dessin.carteOuPoint(this.carte, this.latitude, this.longitude, this.titre);
    if (!donnees) { dessin.retirer(map, 'alerte'); return; }
    dessin.poser(map, 'alerte', dessin.avecEtat(donnees, this.etat));
    // Cadrée une fois : un rafraîchissement du suivi ne fait pas sauter la vue.
    if (this.cadree) return;
    const bornes = dessin.emprise(donnees);
    if (bornes) { map.fitBounds(bornes, { padding: 36, maxZoom: 11, duration: 0 }); this.cadree = true; }
  }
}
