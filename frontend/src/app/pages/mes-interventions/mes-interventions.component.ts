import { Component, OnDestroy, OnInit, ViewChild, ElementRef } from '@angular/core';
import { html } from '../../shared/utils/html';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { styleCarte } from '../../shared/utils/carte-style';
import maplibregl from 'maplibre-gl';

import { TeamService } from '../../services/team.service';
import { DossierService } from '../../services/dossier.service';
import { RequestService } from '../../services/request.service';
import { InformationService } from '../../services/information.service';

import { Team } from '../../shared/models/team.model';
import { Dossier } from '../../shared/models/dossier.model';
import { finalize } from 'rxjs';
import { messageEchecEnvoi } from '../../shared/utils/envoi-public';

const STATUT_LABELS: Record<string, string> = {
  EN_ATTENTE_DISTRIBUTION: 'En attente de distribution',
  NOUVEAU: 'Pris en compte',
  EN_ATTENTE_AFFECTATION: "En attente d'affectation",
  AFFECTE: 'Affecté à une équipe',
  EN_COURS: 'En cours',
  EN_ATTENTE_MOYENS: 'En attente de moyens',
  RESOLU: 'En attente de clôture',
  CLOTURE: 'Terminé',
};

const PRIORITE_OPTIONS: { value: Dossier['priorite']; label: string }[] = [
  { value: 'URGENTE', label: 'Urgente' },
  { value: 'NORMALE', label: 'Normale' },
  { value: 'BASSE', label: 'Basse' },
];

// Statuts modifiables ici (DossierViewSet.definir_statut) ; CLOTURE/RESOLU passent par
// cloturer(). Même liste que dossiers.component.ts.
const STATUTS_MODIFIABLES = ['NOUVEAU', 'EN_ATTENTE_DISTRIBUTION', 'EN_ATTENTE_AFFECTATION', 'AFFECTE', 'EN_COURS'];

// La priorité prime sur l'ordre manuel.
const PRIORITE_RANG: Record<string, number> = { URGENTE: 0, NORMALE: 1, BASSE: 2 };

const PRIORITE_COULEUR: Record<string, string> = { URGENTE: '#dc2626', NORMALE: '#f59e0b', BASSE: '#3b82f6' };

import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

import { DepartRetourComponent } from '../../shared/components/common/depart-retour/depart-retour.component';
import { centreParDefaut } from '../../shared/utils/territoire';

@Component({
  selector: 'app-mes-interventions',
  standalone: true,
  imports: [TelephonePipe, CommonModule, FormsModule, RouterLink, DepartRetourComponent],
  templateUrl: './mes-interventions.component.html',
  styleUrl: './mes-interventions.component.scss',
})
export class MesInterventionsComponent implements OnInit, OnDestroy {
  @ViewChild('minimapContainer') minimapContainer?: ElementRef;

  isLoading = true;
  errorMessage = '';

  teams: Team[] = [];
  allDossiers: Dossier[] = [];
  selectedTeamId: string | 'ALL' = 'ALL';
  statutFilter: string | 'ALL' = 'ALL';

  photoUrls: Record<string, string> = {};
  savingDossierId: string | null = null;
  /** Un changement (statut, priorité, important) qui n'a pas été enregistré : dit à l'écran. */
  erreurAction = '';

  /** Sans ce message, l'écran gardait la valeur choisie alors que le serveur ne l'avait pas reçue. */
  private echecAction(dossier: Dossier, quoi: string, err: unknown): void {
    this.erreurAction = `Dossier ${dossier.numero ?? ''} : ${quoi} n'a pas été enregistré. `
      + (messageEchecEnvoi(err, false) ?? 'Réessayez.');
  }

  readonly priorites = PRIORITE_OPTIONS;
  readonly statutModifiableOptions = STATUTS_MODIFIABLES.map(value => ({ value, label: STATUT_LABELS[value] }));
  readonly statutOptions = Object.entries(STATUT_LABELS).map(([value, label]) => ({ value, label }));

  private map: maplibregl.Map | null = null;

  constructor(
    private teamService: TeamService,
    private dossierService: DossierService,
    private requestService: RequestService,
    private informationService: InformationService,
  ) {}

  ngOnInit(): void {
    this.teamService.mesEquipes().subscribe({
      next: (teams) => {
        this.teams = teams;
        if (!teams.length) {
          this.isLoading = false;
          return;
        }
        // Démarre sur la première équipe (une zone cohérente à afficher).
        this.selectedTeamId = teams[0].id!;
        this.loadDossiers();
      },
      error: () => {
        this.errorMessage = 'Impossible de charger vos équipes.';
        this.isLoading = false;
      },
    });
  }

  private loadDossiers(): void {
    const teamIds = new Set(this.teams.map(t => t.id));
    this.dossierService.getAll().subscribe({
      next: (dossiers) => {
        this.allDossiers = dossiers.filter(d => d.equipe && teamIds.has(d.equipe));
        this.isLoading = false;
        this.allDossiers.filter(d => d.demande || d.information).forEach(d => this.loadDossierPhoto(d));
        setTimeout(() => this.refreshMinimap());
      },
      error: () => {
        this.errorMessage = 'Impossible de charger les dossiers de vos équipes.';
        this.isLoading = false;
      },
    });
  }

  private loadDossierPhoto(dossier: Dossier): void {
    const service = dossier.demande ? this.requestService : this.informationService;
    const id = dossier.demande || dossier.information;
    if (!id) return;
    service.preview(id).subscribe({
      next: (blob) => { this.photoUrls[dossier.id] = URL.createObjectURL(blob); },
      error: () => {},
    });
  }

  statutLabel(statut: string): string {
    return STATUT_LABELS[statut] || statut;
  }

  teamName(teamId: string | undefined): string {
    return this.teams.find(t => t.id === teamId)?.name || '—';
  }

  get selectedTeam(): Team | null {
    return this.selectedTeamId === 'ALL' ? null : (this.teams.find(t => t.id === this.selectedTeamId) ?? null);
  }

  onTeamChange(): void {
    setTimeout(() => this.refreshMinimap());
  }

  get filteredDossiers(): Dossier[] {
    let list = this.allDossiers;
    if (this.selectedTeamId !== 'ALL') {
      list = list.filter(d => d.equipe === this.selectedTeamId);
    }
    if (this.statutFilter !== 'ALL') {
      list = list.filter(d => d.statut === this.statutFilter);
    }
    return [...list].sort((a, b) => {
      const rangA = PRIORITE_RANG[a.priorite] ?? 1;
      const rangB = PRIORITE_RANG[b.priorite] ?? 1;
      if (rangA !== rangB) return rangA - rangB;
      return a.ordre - b.ordre;
    });
  }

  /** Réordonnancement seulement dans une équipe sélectionnée (une tournée par équipe). */
  get canReorder(): boolean {
    return this.selectedTeamId !== 'ALL';
  }

  moveUp(dossier: Dossier): void {
    const list = this.filteredDossiers;
    const index = list.findIndex(d => d.id === dossier.id);
    if (index <= 0) return;
    [list[index - 1], list[index]] = [list[index], list[index - 1]];
    this.persistOrder(list);
  }

  moveDown(dossier: Dossier): void {
    const list = this.filteredDossiers;
    const index = list.findIndex(d => d.id === dossier.id);
    if (index === -1 || index >= list.length - 1) return;
    [list[index], list[index + 1]] = [list[index + 1], list[index]];
    this.persistOrder(list);
  }

  /** Réindexe `ordre` sur toute la liste : tous les dossiers partent de 0, échanger deux valeurs
   * identiques ne changerait rien. */
  private persistOrder(list: Dossier[]): void {
    list.forEach((d, index) => {
      if (d.ordre === index) return;
      const previous = d.ordre;
      d.ordre = index;
      this.savingDossierId = d.id;
      this.dossierService.definirPriorite(d.id, { ordre: index }).subscribe({
        next: (updated) => { d.ordre = updated.ordre; },
        error: () => { d.ordre = previous; this.savingDossierId = null; },
        complete: () => { this.savingDossierId = null; },
      });
    });
  }

  // Pour la priorité et le statut : la valeur choisie est posée tout de suite, puis remise à
  // l'ancienne si le serveur ne l'a pas enregistrée (la liste déroulante revient alors d'elle-même
  // à ce qui est vrai). `finalize` libère la ligne dans tous les cas, échec compris.

  onPrioriteChange(dossier: Dossier, priorite: Dossier['priorite']): void {
    const avant = dossier.priorite;
    dossier.priorite = priorite;
    this.savingDossierId = dossier.id;
    this.erreurAction = '';
    this.dossierService.definirPriorite(dossier.id, { priorite })
      .pipe(finalize(() => { this.savingDossierId = null; }))
      .subscribe({
        next: (updated) => { dossier.priorite = updated.priorite; },
        error: (err) => { dossier.priorite = avant; this.echecAction(dossier, 'le changement de priorité', err); },
      });
  }

  onStatutChange(dossier: Dossier, statut: string): void {
    const avant = dossier.statut;
    dossier.statut = statut;
    this.savingDossierId = dossier.id;
    this.erreurAction = '';
    this.dossierService.definirStatut(dossier.id, statut)
      .pipe(finalize(() => { this.savingDossierId = null; }))
      .subscribe({
        next: (updated) => { dossier.statut = updated.statut; },
        error: (err) => { dossier.statut = avant; this.echecAction(dossier, 'le changement de statut', err); },
      });
  }

  peutTerminer(dossier: Dossier): boolean {
    return !!dossier.je_dirige && ['AFFECTE', 'EN_COURS'].includes(dossier.statut);
  }

  terminer(dossier: Dossier): void {
    if (!confirm(`Dossier ${dossier.numero} : intervention terminée ? La collectivité est prévenue et clôture le dossier.`)) return;
    this.savingDossierId = dossier.id;
    this.erreurAction = '';
    this.dossierService.terminerTerrain(dossier.id)
      .pipe(finalize(() => { this.savingDossierId = null; }))
      .subscribe({
        next: (updated) => { dossier.statut = updated.statut; },
        error: (err) => this.echecAction(dossier, 'la fin d\'intervention', err),
      });
  }

  toggleImportant(dossier: Dossier): void {
    this.savingDossierId = dossier.id;
    this.erreurAction = '';
    this.dossierService.marquerImportant(dossier.id)
      .pipe(finalize(() => { this.savingDossierId = null; }))
      .subscribe({
        next: (updated) => { dossier.important = updated.important; },
        error: (err) => this.echecAction(dossier, 'le marquage « important »', err),
      });
  }

  /** Itinéraire Google Maps depuis la position actuelle (appli native sur mobile). */
  mapsDirectionsUrl(dossier: Dossier): string | null {
    if (dossier.latitude == null || dossier.longitude == null) return null;
    return `https://www.google.com/maps/dir/?api=1&destination=${dossier.latitude},${dossier.longitude}`;
  }

  // ── Minimap de la zone de l'équipe sélectionnée ──────────────────────────────

  private refreshMinimap(): void {
    if (!this.minimapContainer) return;

    const dossiers = this.filteredDossiers.filter(d => d.latitude != null && d.longitude != null);
    const coords: [number, number][] = dossiers.map(d => [d.longitude!, d.latitude!]);

    if (!this.map) {
      this.map = new maplibregl.Map({
        container: this.minimapContainer.nativeElement,
        style: styleCarte(),
        center: coords[0] ?? centreParDefaut(),
        zoom: coords.length ? 11 : 5,
      });
      this.map.addControl(new maplibregl.NavigationControl(), 'top-right');
      this.map.on('load', () => this.drawMinimapLayers(dossiers, coords));
    } else if (this.map.isStyleLoaded()) {
      this.drawMinimapLayers(dossiers, coords);
    } else {
      this.map.once('load', () => this.drawMinimapLayers(dossiers, coords));
    }
  }

  private drawMinimapLayers(dossiers: Dossier[], coords: [number, number][]): void {
    if (!this.map) return;
    const map = this.map;

    const zoneGeojson = this.selectedTeam?.zone_precise_geojson ?? null;
    const zoneSource = map.getSource('zone-equipe') as maplibregl.GeoJSONSource | undefined;
    if (zoneGeojson) {
      const feature: GeoJSON.Feature = { type: 'Feature', properties: {}, geometry: zoneGeojson as any };
      if (zoneSource) {
        zoneSource.setData(feature);
      } else {
        map.addSource('zone-equipe', { type: 'geojson', data: feature });
        map.addLayer({ id: 'zone-equipe-fill', type: 'fill', source: 'zone-equipe', paint: { 'fill-color': '#8CCFFF', 'fill-opacity': 0.3 } });
        map.addLayer({ id: 'zone-equipe-line', type: 'line', source: 'zone-equipe', paint: { 'line-color': '#3b82f6', 'line-width': 2 } });
      }
    } else if (zoneSource) {
      zoneSource.setData({ type: 'FeatureCollection', features: [] });
    }

    const dossierFeatures: GeoJSON.Feature[] = dossiers.map(d => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [d.longitude!, d.latitude!] },
      properties: {
        titre: d.titre,
        numero: d.numero,
        priorite: d.priorite,
        color: PRIORITE_COULEUR[d.priorite] ?? '#6b7280',
      },
    }));
    const dossierSource = map.getSource('dossiers-equipe') as maplibregl.GeoJSONSource | undefined;
    const dossierData: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: dossierFeatures };
    if (dossierSource) {
      dossierSource.setData(dossierData);
    } else {
      map.addSource('dossiers-equipe', { type: 'geojson', data: dossierData });
      map.addLayer({
        id: 'dossiers-equipe-layer',
        type: 'circle',
        source: 'dossiers-equipe',
        paint: {
          'circle-color': ['get', 'color'],
          'circle-radius': 7,
          'circle-stroke-width': 2,
          'circle-stroke-color': '#fff',
        },
      });
      map.on('click', 'dossiers-equipe-layer', (e) => {
        const f = e.features?.[0];
        if (!f) return;
        const coordinates = (f.geometry as GeoJSON.Point).coordinates.slice() as [number, number];
        new maplibregl.Popup()
          .setLngLat(coordinates)
          .setHTML(html`<strong>${f.properties?.['titre']}</strong><br>${f.properties?.['numero']}`.toString())
          .addTo(map);
      });
      map.on('mouseenter', 'dossiers-equipe-layer', () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', 'dossiers-equipe-layer', () => { map.getCanvas().style.cursor = ''; });
    }

    if (coords.length > 1) {
      const bounds = coords.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
      map.fitBounds(bounds, { padding: 50, maxZoom: 13 });
    } else if (coords.length === 1) {
      map.flyTo({ center: coords[0], zoom: 12 });
    }
  }

  ngOnDestroy(): void {
    Object.values(this.photoUrls).forEach(url => URL.revokeObjectURL(url));
    this.map?.remove();
  }
}
