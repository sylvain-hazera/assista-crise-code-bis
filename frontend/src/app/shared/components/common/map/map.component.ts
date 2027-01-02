import { Component, OnInit, OnDestroy, AfterViewInit, Input, Output, EventEmitter, ViewChild, ElementRef, inject } from '@angular/core';
import { FragmentHtml, html } from '../../../utils/html';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../../environments/environment';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { styleCarte } from '../../../utils/carte-style';
import { moyensEnCarte, poserSurLaCarte } from '../../../utils/carte-sitac';
import { MoyenEngage, SitacService } from '../../../../services/sitac.service';
import maplibregl from 'maplibre-gl';
import * as turf from '@turf/turf';
import { CrisisService } from '../../../../services/crisis.service';
import { forkJoin, of, Subscription } from 'rxjs';
import { Crisis } from '../../../models/crisis.model';
import { OfferService } from '../../../../services/offer.service';
import { Offer } from '../../../models/offer.model';
import { RequestService } from '../../../../services/request.service';
import { Request } from '../../../models/request.model';
import { GeolocationService } from '../../../../services/geolocation.service';
import { PositionEquipeService } from '../../../../services/position-equipe.service';
import { NoeudMeshUtilisateurService } from '../../../../services/noeud-mesh-utilisateur.service';
import { NoeudUtilisateurMeshtasticService } from '../../../../services/noeud-utilisateur-meshtastic.service';
import { PointOperationnelService } from '../../../../services/point-operationnel.service';
import type { FeatureCollection, Geometry, Polygon } from 'geojson';
import { AuthService } from '../../../../auth/services/auth.service';
import { PersonneVulnerableService } from '../../../../services/vulnerabilite.service';
import { InformationService } from '../../../../services/information.service';
import { PointOperationnel, CentreAccueilPublic } from '../../../models/point-operationnel.model';
import { VeilleService } from '../../../../services/veille.service';
import {
  EvenementRoutier, LIBELLES_ETAT_CIRCULATION, LIBELLES_ETAT_SURCOTE, LIBELLES_GRAVITE_ANTENNE,
  LIBELLES_TENDANCE_EAU, ObservationMeteo, CumulsPluieCarte, FenetreCumul, PluieAuPoint, PluiePrevue, PluieRadar, PrecipitationsHiver, RafalesPrevues, CelluleOrage,
  FeuxSuivis, PotentielOrageFeu,
  StationCarburant,
  VentPrevu, sensDeCirculation, technologiesCoupees, variationEau, PointEau } from '../../../models/veille.model';
import { calqueVentMesure, COUCHE_VENT_MESURE, poserFleche, ventMesureVersGeoJSON } from './vent-mesure';
import * as dessinOrages from './orages-carte';
import * as dessinAlerte from '../../../utils/alerte-carte';
import { AlerteNaturelle, AlertesAutomatiquesService } from '../../../../services/alertes-automatiques.service';
import {
  calquesDuPas, construireFrise, ecartLisible, PasFrise, rangDeLInstant, rangMaintenant,
} from './frise-temps';
import * as dessinFeux from './feux-carte';
import { PluieAuPointComponent } from '../../meteo/pluie-au-point/pluie-au-point.component';
import { positionPonctuelle } from '../../../../terrain/position/position-du-moment';
import { AnimationVent, GrilleVent, decoderChampVent } from './vent-anime';
import { centreParDefaut, zoomParDefaut } from '../../../utils/territoire';

interface LayerVisibility {
  crises: boolean;
  requests: boolean;
  offers: boolean;
  informations: boolean;
  positions: boolean;
  /** Équipes engagées sur les crises suivies (31/12/2026) : voir la SITAC. */
  moyens: boolean;
  personnelSecourisme: boolean;
  centresTous: boolean;
  centresHebergement: boolean;
  postesSecours: boolean;
  benevolesPompiers: boolean;
  /** Nœuds personnels des intervenants, et eux seuls : position firmware remontée pendant une
   * mission active. Tout le RESTE du réseau radio (relais, passerelles, répéteurs entendus,
   * liaisons mesurées, couverture calculée) a quitté cette carte le 10/11/2026 pour
   * /admin/carte-radio — voir CarteRadioComponent pour le pourquoi. */
  noeudsMeshCore: boolean;
  noeudsMeshtastic: boolean;
  /** Veille du territoire : événements du réseau routier national et stations de carburant,
   * lus dans la copie que tient NOTRE serveur (voir VeilleService). Chargés à la demande, pour
   * la seule emprise affichée. */
  evenementsRoutiers: boolean;
  stationsCarburant: boolean;
  stationsMeteo: boolean;
  /** Flèches et rafales mesurées par les stations (vent-mesure.ts). */
  ventMesure: boolean;
  /** Pluie prévue dans les trois heures (images nationales, voir VeilleService.pluiePrevue). */
  pluie: boolean;
  /** Rafales prévues dans les trois heures, sur la même réglette de temps que la pluie. */
  rafales: boolean;
  /** Cumuls de pluie (01/01/2027) : tombés selon le radar, attendus selon Météo-France. Une seule
   * image de pluie à la fois : voir `garderUneSeulePluie`. */
  cumulTombe: boolean;
  cumulAttendu: boolean;
  /** Neige, verglas et grêle prévus dans les trois heures, sur la même réglette. */
  hiver: boolean;
  /** Pluie observée par le radar (20/11/2026) : la dernière lame d'eau, peinte par paliers. */
  pluieRadar: boolean;
  /** Nos estimations autour des cellules : trajectoire prolongée, contours à +15/+60 min, cône
   * d'incertitude, couloir, communes atteintes. Affichées avec les orages, masquables. */
  oragesEstimations: boolean;
  /** Orages selon les relevés radar (19/11/2026) : contours des cellules de pluie intense, et
   * couloir estimé sur une heure. Rafraîchi toutes les deux minutes tant qu'il est affiché. */
  orages: boolean;
  /** Éclairs vus par le satellite MTG dans l'heure de données la plus récente (19/11/2026). */
  eclairs: boolean;
  /** Impacts Blitzortung, à titre indicatif (19/11/2026). */
  blitzortung: boolean;
  /** Tronçons de cours d'eau surveillés par Vigicrues, colorés par niveau de vigilance. */
  vigilanceCrues: boolean;
  /** Surfaces brûlées des trente derniers jours (EFFIS). */
  zonesBrulees: boolean;
  /** « Personne sensible dans les environs » : un cercle par fiche du registre, jamais un point.
   * Proposé à tous les acteurs institutionnels (les cercles ne disent rien du registre) ; chargé à la demande. */
  secteursVulnerables: boolean;
  /** Carroyage des sapeurs-pompiers importé par la commune (29/11/2026). */
  carroyage: boolean;
  /** Foyers actifs vus par satellite depuis 48 h (NASA FIRMS), sources fixes grisées. */
  foyersActifs: boolean;
  /** Feux en cours suivis par le satellite MTG (20/11/2026) : puissance toutes les dix minutes,
   * orage et foudre autour. Détection satellite, à confirmer. */
  feuxSuivis: boolean;
  /** Potentiel d'orage de feu (20/11/2026), nos estimations : une image par heure de l'après-midi,
   * aujourd'hui et demain. */
  potentielOrageFeu: boolean;
  /** Alertes automatiques de la collectivité depuis 24 h (18/12/2026), avec l'orage tel qu'il
   * était à l'heure de l'alerte. */
  alertesAutomatiques: boolean;
  /** Massifs colorés par risque d'avalanche (bulletins de Météo-France). */
  avalanche: boolean;
  /** Arrêtés de circulation des collectivités (DiaLog) : fermetures, poids lourds, alternats. */
  arretesCirculation: boolean;
  /** Vitesses et état du trafic sur les routes nationales (stations de comptage de Bison Futé). */
  circulation: boolean;
  /** Hauteurs d'eau mesurées en rivière (stations Hub'Eau), colorées par tendance. */
  hauteursEau: boolean;
  /** Niveau de la mer aux marégraphes (Shom), colorés par surcote estimée. */
  niveauxMer: boolean;
  /** Antennes mobiles déclarées en panne ou en maintenance (Arcep). */
  antennesMobiles: boolean;
  /** Qualité de l'air estimée dans les grandes villes (OpenWeather). */
  qualiteAir: boolean;
  /** Vent prévu, animé : des particules portées par le champ de vent. */
  vent: boolean;
  /** Défibrillateurs déclarés en service (base nationale Géo'DAE). */
  defibrillateurs: boolean;
  /** Points d'eau incendie (OSM indicatif, base SDIS, signalements validés) : comptes connectés. */
  pointsEau: boolean;
  /** Séismes des trente derniers jours (BCSF-Rénass), tirs de carrière compris. */
  seismes: boolean;
  /** Balises de radioactivité ambiante du réseau Téléray (ASNR). */
  radioactivite: boolean;
}

// Codes et libellés secourisme/soins (OfferSerializer.offer_type_nom, PointOperationnelSerializer.type_code).
const OFFER_TYPE_SOINS = 'Soins médicaux et paramédicaux';
const POINT_TYPE_SECOURS = 'SECOURS';
const POINT_TYPE_HEBERGEMENT = 'HEBERGEMENT';
const POSTE_SECOURS_ICON_ID = 'poste-secours-icon';

/** Fenêtre d'un point d'eau incendie sur la carte (24/11/2026). */
export function infobullePointEau(p: PointEau, echapper: (t: string) => string): string {
  const etats: Record<string, string> = {
    DISPONIBLE: 'Disponible', INDISPONIBLE: 'Indisponible', DEFAUT: 'Défaut signalé', INCONNU: 'État inconnu',
  };
  const sources: Record<string, string> = {
    OSM: 'OpenStreetMap (indicatif, non validé par le SDIS)', SDIS: 'Base du SDIS', TERRAIN: 'Signalé et validé par la commune',
  };
  const lignes = [`<strong>${echapper(p.type_libelle)}</strong>${p.ref_terrain ? ' ' + echapper(p.ref_terrain) : ''}`,
                  p.actif_crise ? '<strong>Pompe en place : remplissage possible</strong>' : echapper(etats[p.etat] || p.etat)];
  if (p.debit) lignes.push(`Débit : ${p.debit} m³/h`);
  if (p.volume) lignes.push(`Volume : ${p.volume} m³`);
  if (p.diametre) lignes.push(`Diamètre : ${p.diametre} mm`);
  if (p.gestionnaire) lignes.push(`Gestionnaire : ${echapper(p.gestionnaire)}`);
  lignes.push(`<small>${echapper(sources[p.source] || p.source)}${p.attribution ? ' — ' + echapper(p.attribution) : ''}</small>`);
  return lignes.join('<br>');
}

@Component({
  selector: 'app-map',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, PluieAuPointComponent],
  templateUrl: './map.component.html',
  styleUrl: './map.component.scss'
})
export class MapComponent implements OnInit, AfterViewInit, OnDestroy {
  @ViewChild('mapContainer') mapContainer!: ElementRef;

  @Input() crises: Crisis[] = [];
  @Input() requests: Request[] = [];
  @Input() offers: Offer[] = [];
  @Input() informations: any[] = [];
  // Center of France by default, will be updated to user location if available
  @Input() center: [number, number] = centreParDefaut();
  @Input() zoom: number = zoomParDefaut();
  /** Carte météo (20/11/2026) : seulement les calques météo, la pluie observée, les orages et
   * les éclairs affichés d'entrée, et rien d'autre de chargé (ni crises, ni positions). */
  @Input() modeMeteo = false;
  /** Cellule orageuse choisie sur la carte (clic), ou null quand on clique ailleurs. */
  @Output() celluleChoisie = new EventEmitter<string | null>();
  /** Partie publique « pour les copains » (28/11/2026) : la météo et la veille, rien qui
   * touche une crise ou une manifestation (ni crises, ni demandes, ni offres, ni centres, ni
   * positions, ni points d'eau). La page qui l'emploie pose ses propres couches (radio,
   * propagation) sur la carte que `carteMaplibre` lui transmet, et son panneau sous le nôtre. */
  @Input() modeOuvert = false;
  @Output() carteMaplibre = new EventEmitter<maplibregl.Map>();

  // Positions d'équipe : institutionnels seulement (case non rendue sinon).
  isInstitutional = false;
  /** Les points d'eau incendie ne se montrent qu'aux comptes connectés (24/11/2026). */
  get connecte(): boolean { return !this.modeOuvert && this.authService.isLoggedIn(); }
  /** Visiteur non connecté sur la carte de crise (07/12/2026, demande de Sylvain) : le minimum,
   * zones de crise, signalements, centres d'accueil et postes de secours ou de soins. Ni
   * demandes ni offres, ni veille du territoire, ni outil de zone atteignable. */
  get visiteur(): boolean { return !this.modeOuvert && !this.modeMeteo && !this.authService.isLoggedIn(); }

  // Panneau des calques replié par défaut (gênant sur mobile une fois déplié).
  layersPanelOpen = false;

  layerVisibility: LayerVisibility = {
    crises: true,
    requests: true,
    offers: true,
    informations: true,
    positions: true,
    moyens: true,
    personnelSecourisme: true,
    centresTous: true,
    centresHebergement: true,
    postesSecours: true,
    // Annuaire de bénévoles : masqué et chargé à la demande (voir DOCUMENTATION.md, § 6.3).
    benevolesPompiers: false,
    // Nœuds personnels MeshCore : position firmware, seulement pendant une mission active
    // (bridge.py, boucle_positions_missions).
    noeudsMeshCore: true,
    // Nœuds personnels Meshtastic : même règle (positions_en_mission).
    noeudsMeshtastic: true,
    // Veille : masquée et chargée à la demande, comme l'annuaire de bénévoles.
    evenementsRoutiers: false,
    stationsCarburant: false,
    stationsMeteo: false,
    ventMesure: false,
    pluie: false,
    rafales: false,
    cumulTombe: false,
    cumulAttendu: false,
    hiver: false,
    pluieRadar: false,
    oragesEstimations: true,
    orages: false,
    eclairs: false,
    blitzortung: false,
    vigilanceCrues: false,
    zonesBrulees: false,
    secteursVulnerables: false,
    carroyage: false,
    foyersActifs: false,
    feuxSuivis: false,
    potentielOrageFeu: false,
    alertesAutomatiques: true,
    avalanche: false,
    arretesCirculation: false,
    circulation: false,
    hauteursEau: false,
    niveauxMer: false,
    antennesMobiles: false,
    qualiteAir: false,
    vent: false,
    defibrillateurs: false,
    pointsEau: false,
    seismes: false,
    radioactivite: false,
  };

  private map: maplibregl.Map | null = null;
  private crisisCircle: any[] = [];
  private requestGeoJSON: FeatureCollection<Geometry> | null = null;
  private proposalGeoJSON: FeatureCollection<Geometry> | null = null;
  private informationsGeoJSON: FeatureCollection<Geometry> | null = null;
  private teamPositionsGeoJSON: FeatureCollection<Geometry> | null = null;
  private noeudsMeshCoreGeoJSON: FeatureCollection<Geometry> | null = null;
  private noeudsMeshtasticGeoJSON: FeatureCollection<Geometry> | null = null;
  private personnelSecourismeGeoJSON: FeatureCollection<Geometry> | null = null;
  private benevolesPompiersGeoJSON: FeatureCollection<Geometry> | null = null;
  private centresTousGeoJSON: FeatureCollection<Geometry> | null = null;
  private centresHebergementGeoJSON: FeatureCollection<Geometry> | null = null;
  private postesSecoursGeoJSON: FeatureCollection<Geometry> | null = null;
  private subscription: Subscription | null = null;
  // MapLibre fixe la taille du canvas à l'initialisation : resize() à chaque changement de
  // taille du conteneur (repli de la sidebar, fenêtre).
  private resizeObserver: ResizeObserver | null = null;

  constructor(private crisisService: CrisisService,
              private requestService: RequestService,
              private offerService: OfferService,
              private informationService: InformationService,
              private geolocationService: GeolocationService,
              private positionEquipeService: PositionEquipeService,
              private pointOperationnelService: PointOperationnelService,
              private noeudMeshUtilisateurService: NoeudMeshUtilisateurService,
              private noeudUtilisateurMeshtasticService: NoeudUtilisateurMeshtasticService,
              private veilleService: VeilleService,
              private authService: AuthService,
              private personneVulnerableService: PersonneVulnerableService) {}
  ngOnInit(): void {
    this.isInstitutional = this.authService.isAdmin();
    if (this.modeOuvert) {
      // Même un compte connecté ne voit ici que ce qui est public.
      this.isInstitutional = false;
      for (const cle of Object.keys(this.layerVisibility) as (keyof LayerVisibility)[]) {
        this.layerVisibility[cle] = false;
      }
      // Première vue (01/01/2027, demande de Sylvain) : la situation à l'instant présent, pluie
      // mesurée par le radar et vent prévu. Le reste se coche dans le panneau.
      Object.assign(this.layerVisibility, { pluieRadar: true, vent: true });
      // Sur un téléphone, le panneau déplié couvre la carte.
      this.layersPanelOpen = typeof window === 'undefined' || window.innerWidth > 700;
      this.runWhenMapReady(() => this.onLayerToggle());
      return;
    }
    if (this.modeMeteo) {
      for (const cle of Object.keys(this.layerVisibility) as (keyof LayerVisibility)[]) {
        this.layerVisibility[cle] = false;
      }
      Object.assign(this.layerVisibility, { pluieRadar: true, vent: true, orages: true, oragesEstimations: true, eclairs: true, feuxSuivis: true });
      this.layersPanelOpen = true;
      this.runWhenMapReady(() => this.onLayerToggle());
      return;
    }

    if (this.visiteur) {
      for (const cle of Object.keys(this.layerVisibility) as (keyof LayerVisibility)[]) {
        this.layerVisibility[cle] = false;
      }
      Object.assign(this.layerVisibility, { crises: true, informations: true, centresHebergement: true, postesSecours: true });
    }

    // Load user location and center map on it if available, otherwise keep default center
    this.loadUserLocation();

    // If crises, requests, or offers were not passed in as inputs, load them from the API
    if (this.crises.length === 0) {
      this.loadCrises();
    }
    if (this.requests.length === 0 || this.offers.length === 0) {
      this.loadHelpData();
    }
    if (this.isInstitutional) {
      this.loadTeamPositions();
      this.chargerMoyensEngages();
      this.loadCentres();
      // Annuaire de bénévoles chargé à la demande (onLayerToggle) : jusqu'à ~1300 fiches.
    }
    // Centres d'accueil et postes de secours : publics (PointOperationnelViewSet.carte_publique).
    this.loadCentresPublics();
    if (this.isInstitutional) {
      this.loadNoeudsMeshCore();
      this.loadNoeudsMeshtastic();
    }
    // Alertes automatiques (18/12/2026) : celles des dernières 24 h, et celle qu'on vient ouvrir
    // (?alerte=…, depuis la fiche de l'alerte ou le lien du courriel).
    const alerteDemandee = this.route?.snapshot.queryParamMap.get('alerte') ?? null;
    if (!this.visiteur && this.authService.isLoggedIn()) {
      this.layerVisibility.alertesAutomatiques = this.isInstitutional || !!alerteDemandee;
      if (this.layerVisibility.alertesAutomatiques) this.chargerAlertesAutomatiques();
      if (alerteDemandee) this.ouvrirAlerte(alerteDemandee);
    } else {
      this.layerVisibility.alertesAutomatiques = false;
    }
  }

  // ── Alertes automatiques (18/12/2026) ───────────────────────────────────────────────────

  private route = inject(ActivatedRoute, { optional: true });
  private alertesService = inject(AlertesAutomatiquesService);
  alertesAutomatiques: AlerteNaturelle[] = [];
  get alertesAutomatiquesVisibles(): boolean { return this.authService.isLoggedIn() && (this.isInstitutional || this.alertesAutomatiques.length > 0); }
  private alertesAutomatiquesChargees = false;
  /** Cellule de l'alerte ouverte, à choisir dès que les orages en cours sont lus. */
  private celluleAChoisir: string | null = null;

  /** Relecture toutes les deux minutes tant que la couche est allumée : les orages suivis
   * avancent, les alertes vieillissent (grisées deux heures après leur fin), 18/12/2026. */
  private minuterieAlertes: ReturnType<typeof setInterval> | null = null;

  private chargerAlertesAutomatiques(): void {
    this.alertesAutomatiquesChargees = true;
    if (!this.minuterieAlertes) {
      this.minuterieAlertes = setInterval(() => {
        if (this.layerVisibility.alertesAutomatiques && this.authService.isLoggedIn()) this.relireAlertesAutomatiques();
      }, 120_000);
    }
    this.relireAlertesAutomatiques();
  }

  private relireAlertesAutomatiques(): void {
    this.alertesService.surLaCarte(12).subscribe({
      next: (reponse) => {
        this.alertesAutomatiques = reponse.alertes;
        this.runWhenMapReady(() => this.poserAlertesAutomatiques());
      },
      error: () => { this.alertesAutomatiquesChargees = false; },
    });
  }

  /** Toutes les alertes en une source ; chaque objet porte l'alerte (titre, niveau, id). */
  private poserAlertesAutomatiques(): void {
    if (!this.map) return;
    const features: GeoJSON.Feature[] = [];
    for (const a of this.alertesAutomatiques) {
      const donnees = dessinAlerte.carteOuPoint(a.carte, a.latitude, a.longitude, a.titre);
      for (const f of donnees?.features ?? []) {
        if (f.properties?.['role'] === 'perimetre') continue;
        features.push({ ...f, properties: { ...f.properties, alerte: a.id, alerte_titre: a.titre, alerte_niveau: a.niveau,
                                            alerte_heure: a.emise_le, alerte_quand: a.quand ?? '',
                                            etat: a.etat ?? 'en_cours', alerte_etat: a.etat_texte ?? '' } });
      }
    }
    const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
    const nouvelle = !this.map.getSource('alertes-auto');
    dessinAlerte.poser(this.map, 'alertes-auto', { type: 'FeatureCollection', features }, premierTexte);
    if (nouvelle) {
      for (const id of ['alertes-auto-contour', 'alertes-auto-lieu', 'alertes-auto-couloir']) {
        this.map.on('click', id, (e) => this.bulleAlerte(e));
        this.map.on('mouseenter', id, () => { this.map!.getCanvas().style.cursor = 'pointer'; });
        this.map.on('mouseleave', id, () => { this.map!.getCanvas().style.cursor = ''; });
      }
    }
    this.appliquerVisibiliteAlertes();
  }

  private appliquerVisibiliteAlertes(): void {
    for (const id of dessinAlerte.calques('alertes-auto')) this.applyLayerVisibility(id, this.layerVisibility.alertesAutomatiques);
  }

  private bulleAlerte(e: maplibregl.MapLayerMouseEvent): void {
    const p = e.features?.[0]?.properties ?? {};
    if (!p['alerte']) return;
    const heure = p['alerte_heure'] ? new Date(p['alerte_heure']).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '';
    const html = `<strong>${p['alerte_niveau'] === 'EXCEPTIONNEL' ? 'Alerte exceptionnelle' : 'Alerte'} — ${this.echapper(heure)}</strong>`
      + `<br>${this.echapper(String(p['alerte_titre'] ?? ''))}`
      + (p['alerte_quand'] ? `<br><em>${this.echapper(String(p['alerte_quand']))}</em>` : '')
      + (p['alerte_etat'] ? `<br><small>${this.echapper(String(p['alerte_etat']))}</small>` : '')
      + `<br><a href="/admin/alertes-automatiques?alerte=${encodeURIComponent(String(p['alerte']))}">Ouvrir l'alerte</a>`;
    new maplibregl.Popup({ maxWidth: '320px' }).setLngLat(e.lngLat).setHTML(html).addTo(this.map!);
  }

  /** Ouvre une alerte sur la carte : son phénomène allumé, la carte cadrée sur elle, et la
   * cellule choisie si elle est encore suivie. */
  private ouvrirAlerte(id: string): void {
    this.alertesService.alerte(id).subscribe({
      next: (alerte) => {
        if (!this.alertesAutomatiques.some(a => a.id === alerte.id)) {
          this.alertesAutomatiques = [...this.alertesAutomatiques, alerte];
        }
        const calques: Partial<Record<string, Partial<LayerVisibility>>> = {
          ORAGES: { orages: true, oragesEstimations: true, pluieRadar: true },
          FOUDRE: { eclairs: true }, PLUIE: { pluieRadar: true }, SEISME: { seismes: true },
          RADIOACTIVITE: { radioactivite: true }, CRUES: { hauteursEau: true, vigilanceCrues: true },
          MONTEE_EAU: { hauteursEau: true }, SURCOTE: { niveauxMer: true }, FOYERS: { foyersActifs: true },
          FEU_SUIVI: { feuxSuivis: true }, ORAGE_FEU: { potentielOrageFeu: true }, ZONES_BRULEES: { zonesBrulees: true },
          AVALANCHE: { avalanche: true }, QUALITE_AIR: { qualiteAir: true }, RAFALES: { rafales: true }, HIVER: { hiver: true },
        };
        Object.assign(this.layerVisibility, { alertesAutomatiques: true }, calques[alerte.phenomene] ?? {});
        this.celluleAChoisir = alerte.carte?.cellule ?? null;
        this.layersPanelOpen = true;
        this.runWhenMapReady(() => {
          this.poserAlertesAutomatiques();
          const donnees = dessinAlerte.carteOuPoint(alerte.carte, alerte.latitude, alerte.longitude, alerte.titre);
          const bornes = donnees ? dessinAlerte.emprise(donnees) : null;
          if (bornes && this.map) this.map.fitBounds(bornes, { padding: 80, maxZoom: 11, duration: 0 });
          this.onLayerToggle();
        });
      },
      error: () => {},
    });
  }

  /** Ré-applique la visibilité des calques sans recharger, sauf l'annuaire bénévoles et les relais
   * MeshCore, chargés à la première activation (minimisation des données de position). */
  /** Les noms de villes de carte-style.ts, quand une image ou le voile du vent recouvre ceux du
   * fond (01/01/2027) : toujours lisibles, jamais en double. */
  private montrerVilles(): void {
    const v = this.layerVisibility;
    this.applyLayerVisibility('reperes-villes', this.modeOuvert || this.modeMeteo
      || v.pluieRadar || v.pluie || v.cumulTombe || v.cumulAttendu || v.rafales || v.hiver || v.vent || v.potentielOrageFeu);
  }

  onLayerToggle(): void {
    this.garderUneSeulePluie();
    this.montrerVilles();
    this.basculerCumuls();
    if (this.layerVisibility.carroyage && !this.carroyageCharge) {
      this.carroyageCharge = true;
      this.chargerCarroyage();
    }
    this.applyLayerVisibility('carroyage-secours-layer', this.layerVisibility.carroyage);
    this.applyLayerVisibility('carroyage-secours-noms', this.layerVisibility.carroyage);
    if (this.layerVisibility.secteursVulnerables && !this.secteursVulnerablesCharges) {
      this.secteursVulnerablesCharges = true;
      this.chargerSecteursVulnerables();
    }
    if (this.layerVisibility.benevolesPompiers && !this.benevolesPompiersCharges) {
      this.benevolesPompiersCharges = true;
      this.loadBenevolesPompiers();
    }
    this.applyClusterVisibility();
    this.applyLayerVisibility('team-positions-layer', this.layerVisibility.positions);
    this.applyLayerVisibility('sitac-moyens-symboles', this.layerVisibility.moyens);
    this.applyLayerVisibility('sitac-moyens-etiquettes', this.layerVisibility.moyens);
    this.applyLayerVisibility('team-positions-label', this.layerVisibility.positions);
    this.applyLayerVisibility('noeuds-meshcore-layer', this.layerVisibility.noeudsMeshCore);
    this.applyLayerVisibility('noeuds-meshcore-label', this.layerVisibility.noeudsMeshCore);
    this.applyLayerVisibility('noeuds-meshtastic-layer', this.layerVisibility.noeudsMeshtastic);
    this.applyLayerVisibility('noeuds-meshtastic-label', this.layerVisibility.noeudsMeshtastic);
    this.applyLayerVisibility('location-radius', this.layerVisibility.crises);
    this.applyLayerVisibility('personnel-secourisme-layer', this.layerVisibility.personnelSecourisme);
    this.applyLayerVisibility('centres-tous-layer', this.layerVisibility.centresTous);
    this.applyLayerVisibility('centres-hebergement-layer', this.layerVisibility.centresHebergement);
    this.applyLayerVisibility('postes-secours-layer', this.layerVisibility.postesSecours);
    this.applyLayerVisibility('benevoles-pompiers-layer', this.layerVisibility.benevolesPompiers);
    this.applyLayerVisibility('evenements-routiers-layer', this.layerVisibility.evenementsRoutiers);
    this.applyLayerVisibility('stations-carburant-layer', this.layerVisibility.stationsCarburant);
    this.applyLayerVisibility('stations-meteo-layer', this.layerVisibility.stationsMeteo);
    this.appliquerVentMesure();
    this.applyLayerVisibility('vigilance-crues-layer', this.layerVisibility.vigilanceCrues);
    this.applyLayerVisibility('zones-brulees-layer', this.layerVisibility.zonesBrulees);
    this.applyLayerVisibility('pluie-radar-layer', this.layerVisibility.pluieRadar);
    this.appliquerVisibiliteOrages();
    if (!this.layerVisibility.pluieRadar && this.lectureBoucle) this.basculerLectureBoucle();
    // Le radar entre dans la frise ou en sort : la frise se recale (et les calques avec).
    if (this.frise.length < 2 && this.lectureFrise) this.basculerLectureFrise();
    this.appliquerPas();
    this.applyLayerVisibility('eclairs-layer', this.layerVisibility.eclairs);
    this.applyLayerVisibility('blitzortung-layer', this.layerVisibility.blitzortung);
    this.applyLayerVisibility('feux-suivis-layer', this.layerVisibility.feuxSuivis);
    this.applyLayerVisibility('feux-suivis-label', this.layerVisibility.feuxSuivis);
    this.basculerPotentielOrageFeu();
    if ((this.layerVisibility.orages || this.layerVisibility.eclairs || this.layerVisibility.blitzortung
         || this.layerVisibility.pluieRadar || this.layerVisibility.ventMesure || this.layerVisibility.feuxSuivis) && !this.rafraichissementOrages) {
      // Une image radar toutes les cinq minutes : relire toutes les deux suffit.
      this.rafraichissementOrages = setInterval(() => this.rafraichirVeille(), 120_000);
    }
    this.applyLayerVisibility('secteurs-vulnerables-layer', this.layerVisibility.secteursVulnerables);
    this.applyLayerVisibility('foyers-actifs-layer', this.layerVisibility.foyersActifs);
    this.applyLayerVisibility('avalanche-layer', this.layerVisibility.avalanche);
    this.applyLayerVisibility('arretes-circulation-layer', this.layerVisibility.arretesCirculation);
    this.applyLayerVisibility('circulation-layer', this.layerVisibility.circulation);
    this.applyLayerVisibility('hauteurs-eau-layer', this.layerVisibility.hauteursEau);
    this.applyLayerVisibility('niveaux-mer-layer', this.layerVisibility.niveauxMer);
    this.applyLayerVisibility('antennes-mobiles-layer', this.layerVisibility.antennesMobiles);
    this.applyLayerVisibility('qualite-air-layer', this.layerVisibility.qualiteAir);
    this.applyLayerVisibility('defibrillateurs-layer', this.layerVisibility.defibrillateurs);
    this.applyLayerVisibility('points-eau-layer', this.layerVisibility.pointsEau);
    this.applyLayerVisibility('seismes-layer', this.layerVisibility.seismes);
    this.applyLayerVisibility('radioactivite-layer', this.layerVisibility.radioactivite);
    if (this.layerVisibility.alertesAutomatiques && !this.alertesAutomatiquesChargees && this.authService.isLoggedIn()) {
      this.chargerAlertesAutomatiques();
    }
    this.appliquerVisibiliteAlertes();
    this.basculerPrevisions();
    this.basculerVent();
    this.rafraichirVeille();
  }

  // ── Veille du territoire : routes et carburant ──────────────────────────────────────────

  /** Vrai quand le serveur a plafonné la réponse : l'emprise affichée est trop large pour tout
   * montrer, et la légende invite à zoomer plutôt que de laisser croire que c'est tout. */
  veilleTronquee = { routes: false, stations: false, meteo: false, arretes: false, defibrillateurs: false, seismes: false, circulation: false, hauteursEau: false,
                     antennes: false, pointsEau: false };
  private veilleSuitLaCarte = false;

  /** Charge routes et stations pour l'emprise affichée, si leur calque est coché. Rappelé à
   * chaque déplacement de la carte : ces couches sont nationales, on n'en lit que la fenêtre. */
  private rafraichirVeille(): void {
    if (!this.map) return;
    const { evenementsRoutiers, stationsCarburant, stationsMeteo, ventMesure, vigilanceCrues, zonesBrulees, avalanche,
            arretesCirculation, defibrillateurs, seismes, radioactivite, foyersActifs, circulation,
            hauteursEau, niveauxMer, antennesMobiles, qualiteAir, orages, eclairs, blitzortung, pluieRadar,
            feuxSuivis } = this.layerVisibility;
    const pointsEau = this.layerVisibility.pointsEau && this.authService.isLoggedIn();
    if (pluieRadar) this.chargerPluieRadar();
    this.basculerPotentielOrageFeu();
    const autreCalque = evenementsRoutiers || ventMesure || stationsCarburant || stationsMeteo || vigilanceCrues || zonesBrulees
      || avalanche || arretesCirculation || defibrillateurs || seismes || radioactivite || foyersActifs
      || circulation || hauteursEau || niveauxMer || antennesMobiles || qualiteAir || orages || eclairs
      || blitzortung || feuxSuivis || pointsEau;
    // Le radar seul suit aussi la carte : aller vers La Réunion fait passer au sien.
    if (!this.veilleSuitLaCarte && (pluieRadar || autreCalque)) {
      this.veilleSuitLaCarte = true;
      this.map.on('moveend', () => this.rafraichirVeille());
    }
    if (!autreCalque) return;
    const bornes = this.map.getBounds();
    const borne = (valeur: number, limite: number) => +Math.max(-limite, Math.min(limite, valeur)).toFixed(4);
    const bbox: [number, number, number, number] = [
      borne(bornes.getWest(), 180), borne(bornes.getSouth(), 90),
      borne(bornes.getEast(), 180), borne(bornes.getNorth(), 90),
    ];
    if (qualiteAir) {
      this.veilleService.qualiteAir({ bbox }).subscribe({
        next: (reponse) => {
          const noms: Record<string, string> = { pm2_5: 'PM2,5', pm10: 'PM10', no2: 'NO₂', o3: 'O₃', so2: 'SO₂' };
          this.afficherCoucheVeille('qualite-air', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(p => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] },
              properties: {
                etat: p.indice ?? 0,
                infobulle: `<strong>Qualité de l'air à ${this.echapper(p.nom)}</strong>`
                  + (p.indice != null ? `<br>Indice ${p.indice} sur 5 : ${this.echapper(p.libelle)}` : '<br>Estimation trop ancienne')
                  + (p.indice != null ? '<br>' + Object.keys(noms).filter(cle => p.composants[cle] != null)
                      .map(cle => `${noms[cle]} ${String(p.composants[cle]).replace('.', ',')}`).join(' · ') + ' µg/m³' : '')
                  + (p.pire_24h != null && p.pire_24h > (p.indice ?? 0) && p.pire_24h_le
                    ? `<br>D'ici 24 h : jusqu'à ${p.pire_24h} (${this.echapper(p.pire_24h_libelle)}) vers ${new Date(p.pire_24h_le).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}` : '')
                  + `<br><small>${this.echapper(reponse.source)}. Estimation par modèle, pas une mesure de station ; `
                  + 'l\'indice (1 à 5) n\'est pas l\'indice ATMO.</small>',
              },
            })),
          // Du vert (bon) au violet (très mauvais) ; gris : estimation trop ancienne.
          }, ['match', ['get', 'etat'], 1, '#2f9e44', 2, '#a3c93a', 3, '#e6b800', 4, '#f97316', 5, '#7c1d6f', '#9ca3af'],
          this.layerVisibility.qualiteAir);
        },
        error: () => {},
      });
    }
    if (antennesMobiles) {
      this.veilleService.antennesIndisponibles({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.antennes = reponse.tronque;
          const jour = (instant: string) => new Date(instant).toLocaleDateString('fr-FR');
          this.afficherCoucheVeille('antennes-mobiles', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(a => {
              const coupees = technologiesCoupees(a.technologies);
              return {
                type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: [a.longitude, a.latitude] },
                properties: {
                  etat: a.gravite,
                  infobulle: `<strong>Antenne ${this.echapper(a.operateur)}</strong>`
                    + (a.commune ? ` — ${this.echapper(a.commune)}` : '')
                    + `<br>${LIBELLES_GRAVITE_ANTENNE[a.gravite]}`
                    + (coupees ? `<br>Hors service : ${coupees}` : '')
                    + `<br>${a.motif === 'MAINTENANCE' ? 'Maintenance' : 'Incident'} depuis le ${jour(a.depuis)}`
                    + (a.debut_declare ? '' : ' (date de notre première observation)')
                    + '<br><small>Source : Arcep, déclarations des opérateurs'
                    + (reponse.jour_du_fichier ? `, état du ${jour(reponse.jour_du_fichier)}` : '')
                    + '. Une antenne en panne n\'est pas une zone sans réseau : une voisine peut couvrir.</small>',
                },
              };
            }),
          // Rouge : voix et données coupées. Orange : service partiel. Gris : déclarée sans coupure.
          }, ['match', ['get', 'etat'], 'TOTALE', '#c81e1e', 'PARTIELLE', '#f97316', '#9ca3af'],
          this.layerVisibility.antennesMobiles);
        },
        error: () => {},
      });
    }
    if (niveauxMer) {
      this.veilleService.niveauxMer({ bbox }).subscribe({
        next: (reponse) => {
          const metres = (valeur: number) => valeur.toFixed(2).replace('.', ',');
          const quand = (instant: string) => new Date(instant).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
          this.afficherCoucheVeille('niveaux-mer', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(m => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [m.longitude, m.latitude] },
              properties: {
                etat: m.etat,
                infobulle: `<strong>Marégraphe de ${this.echapper(m.nom)}</strong>`
                  + (m.niveau_m != null ? `<br>Niveau mesuré : ${metres(m.niveau_m)} m` : '<br>Pas de mesure récente')
                  + (m.surcote_cm != null
                    ? `<br><strong>${LIBELLES_ETAT_SURCOTE[m.etat]}</strong> : ${m.surcote_cm > 0 ? '+' : ''}${m.surcote_cm} cm par rapport à la marée calculée (± ${Math.round(m.incertitude_cm ?? 0)} cm)`
                    : (m.niveau_m != null ? '<br>Marée pas encore calculée pour ce marégraphe' : ''))
                  + (m.pleine_mer_le && m.pleine_mer_niveau_m != null
                    ? `<br>Prochaine pleine mer vers ${new Date(m.pleine_mer_le).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })} : ${metres(m.pleine_mer_niveau_m)} m si l'écart se maintient` : '')
                  + (m.maximum_m != null ? `<br>Plus haut mesuré en ${m.jours_ajustes} jours : ${metres(m.maximum_m)} m` : '')
                  + (m.niveau_le ? `<br>Mesuré le ${quand(m.niveau_le)}` : '')
                  + '<br><small>Source : Shom (REFMAR), mesure brute. La marée et la surcote sont une estimation de ce serveur, pas une prédiction officielle ni une alerte.</small>',
              },
            })),
          // Rouge : forte surcote. Orange : marquée. Bleu : niveau attendu. Gris : sans estimation.
          }, ['match', ['get', 'etat'], 'FORTE', '#c81e1e', 'MARQUEE', '#f97316', 'NORMALE', '#0e7490', '#9ca3af'],
          this.layerVisibility.niveauxMer);
        },
        error: () => {},
      });
    }
    if (hauteursEau) {
      this.veilleService.hauteursEau({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.hauteursEau = reponse.tronque;
          this.afficherCoucheVeille('hauteurs-eau', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(e => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [e.longitude, e.latitude] },
              properties: {
                etat: e.tendance,
                infobulle: `<strong>${this.echapper(e.nom)}</strong>`
                  + `<br>${LIBELLES_TENDANCE_EAU[e.tendance]}`
                  + (e.variation_1h_cm != null ? ` : ${variationEau(e.variation_1h_cm)} en 1 h` : '')
                  + (e.variation_3h_cm != null ? `${e.variation_1h_cm != null ? ',' : ' :'} ${variationEau(e.variation_3h_cm)} en 3 h` : '')
                  + (e.hauteur_m != null ? `<br>Hauteur à l'échelle : ${e.hauteur_m.toFixed(2).replace('.', ',')} m` : '')
                  + (e.debit_m3s != null ? `<br>Débit : ${e.debit_m3s >= 10 ? Math.round(e.debit_m3s) : e.debit_m3s.toFixed(1).replace('.', ',')} m³/s` : '')
                  + (e.hauteur_le ? `<br>Mesuré le ${new Date(e.hauteur_le).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}` : '')
                  + '<br><small>Source : Hub\'Eau. Mesure brute, non validée ; la hauteur ne se compare qu\'à elle-même.</small>',
              },
            })),
          // Rouge : hausse rapide. Orange : hausse. Bleu : stable. Bleu-gris : baisse. Gris : sans mesure.
          }, ['match', ['get', 'etat'], 'HAUSSE_RAPIDE', '#c81e1e', 'HAUSSE', '#f97316', 'STABLE', '#2563eb',
              'BAISSE', '#64748b', '#9ca3af'], this.layerVisibility.hauteursEau);
        },
        error: () => {},
      });
    }
    if (circulation) {
      this.veilleService.circulation({ bbox }, true).subscribe({
        next: (reponse) => {
          this.veilleTronquee.circulation = reponse.tronque;
          const heure = (instant: string | null) => instant
            ? new Date(instant).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '';
          this.afficherTracesVeille('circulation', 'line', {
            type: 'FeatureCollection',
            features: reponse.resultats.filter(t => t.trace).map(t => ({
              type: 'Feature', geometry: t.trace as Geometry,
              properties: {
                etat: t.etat, cote: t.cote,
                infobulle: `<strong>${this.echapper(t.axe)} ${sensDeCirculation(t.sens)}</strong>`
                  + `<br>${LIBELLES_ETAT_CIRCULATION[t.etat]}`
                  + (t.origine === 'OFFICIEL' ? ' — état donné par l\'exploitant'
                    : t.origine === 'ESTIME' ? ' — estimé d\'après la vitesse' : '')
                  + (t.vitesse_kmh != null ? `<br>${Math.round(t.vitesse_kmh)} km/h` : '')
                  + (t.vitesse_kmh != null && t.vitesse_habituelle_kmh != null ? ` (d'habitude ${t.vitesse_habituelle_kmh})` : '')
                  + (t.debit_veh_h != null ? `${t.vitesse_kmh != null ? ', ' : '<br>'}${t.debit_veh_h} véhicules/h` : '')
                  + (t.mesure_le ? `<br>Mesuré à ${heure(t.mesure_le)}` : '')
                  + '<br><small>Source : Bison Futé. Routes nationales et autoroutes de l\'État seulement ; '
                  + 'le trait relie les deux bouts du tronçon, sans suivre la route.</small>',
              },
            })),
          }, {
            // Vert : fluide. Orange : dense. Rouge : saturé. Noir : bloqué. Gris : sans mesure.
            'line-color': ['match', ['get', 'etat'], 'FLUIDE', '#2f9e44', 'DENSE', '#f59e0b',
                           'SATURE', '#c81e1e', 'BLOQUE', '#111827', '#9ca3af'],
            'line-width': ['match', ['get', 'etat'], 'FLUIDE', 3, 'INCONNU', 2, 5],
            // Les deux sens d'une route partagent le même trait : chacun est décalé de son côté.
            'line-offset': ['*', ['get', 'cote'], 3],
          }, this.layerVisibility.circulation);
        },
        error: () => {},
      });
    }
    if (evenementsRoutiers) {
      this.veilleService.evenementsRoutiers({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.routes = reponse.tronque;
          this.afficherCoucheVeille('evenements-routiers', this.evenementsVersGeoJSON(reponse.resultats),
            // Rouge : la route ne passe plus. Orange : accident, obstacle, conditions. Gris : le reste.
            ['match', ['get', 'etat'], 'grave', '#c81e1e', 'attention', '#f97316', '#6b7280'],
            this.layerVisibility.evenementsRoutiers);
        },
        error: () => {},
      });
    }
    if (stationsMeteo) this.rafraichirStationsMeteo(bbox);
    if (ventMesure) this.rafraichirVentMesure(bbox);
    if (vigilanceCrues) {
      this.veilleService.vigilanceCrues({ bbox }, true).subscribe({
        next: (reponse) => this.afficherTracesVeille('vigilance-crues', 'line', {
          type: 'FeatureCollection',
          features: reponse.resultats.filter(t => t.trace).map(t => ({
            type: 'Feature', geometry: t.trace as Geometry,
            properties: {
              niveau: t.niveau,
              infobulle: `<strong>${this.echapper(t.nom)}</strong><br>Vigilance crues : ${this.echapper(t.couleur)}`
                + '<br><small>Source : Vigicrues. Seuls les principaux cours d\'eau sont surveillés.</small>',
            },
          })),
        }, {
          // Vert, jaune, orange, rouge : les couleurs de Vigicrues.
          'line-color': ['match', ['get', 'niveau'], 4, '#c81e1e', 3, '#f97316', 2, '#e6b800', '#2f9e44'],
          'line-width': ['match', ['get', 'niveau'], 1, 2.5, 4.5],
        }, this.layerVisibility.vigilanceCrues),
        error: () => {},
      });
    }
    if (feuxSuivis) {
      this.veilleService.feuxSuivis({ bbox }).subscribe({
        next: (reponse) => this.dessinerFeuxSuivis(reponse),
        error: () => {},
      });
    }
    if (foyersActifs) {
      this.veilleService.foyersActifs({ bbox }, true).subscribe({
        next: (reponse) => this.afficherCoucheVeille('foyers-actifs', {
          type: 'FeatureCollection',
          features: reponse.resultats.map(f => ({
            type: 'Feature', geometry: { type: 'Point', coordinates: [f.longitude, f.latitude] },
            properties: {
              etat: f.source_fixe ? 'fixe' : 'grave',
              infobulle: (f.source_fixe
                  ? '<strong>Source de chaleur fixe</strong><br>Vue au même endroit jour après jour : probablement une usine ou une torchère, pas un feu.'
                  : '<strong>Foyer détecté par satellite — à vérifier</strong><br>Peut être un feu, un écobuage ou un brûlage.')
                + `<br>${new Date(f.date).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}, confiance ${this.echapper(f.confiance)}`
                + (f.puissance_mw != null ? `, ${Math.round(f.puissance_mw)} MW` : '')
                + '<br><small>Source : NASA FIRMS, environ 3 h après le passage du satellite</small>',
            },
          })),
        // Rouge : foyer à vérifier. Gris : source fixe (usine, torchère).
        }, ['match', ['get', 'etat'], 'grave', '#dc2626', '#9ca3af'], this.layerVisibility.foyersActifs),
        error: () => {},
      });
    }
    if (defibrillateurs) {
      this.veilleService.defibrillateurs({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.defibrillateurs = reponse.tronque;
          this.afficherCoucheVeille('defibrillateurs', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(d => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [d.longitude, d.latitude] },
              properties: {
                etat: d.acces_libre ? 'ok' : 'attention',
                infobulle: `<strong>${this.echapper(d.nom || 'Défibrillateur')}</strong><br>${this.echapper(d.adresse)}`
                  + (d.emplacement ? `<br>Emplacement : ${this.echapper(d.emplacement)}` : '')
                  + `<br>${this.echapper(d.acces || 'Accès non précisé')}${d.acces_libre ? ', accès libre' : ', accès non libre'}`
                  + (d.disponibilite ? `<br>Disponibilité déclarée : ${this.echapper(d.disponibilite)}` : '')
                  + '<br><small>Déclaré par l\'exploitant (Géo\'DAE), non vérifié. Arrêt cardiaque : appelez le 15.</small>',
              },
            })),
          // Vert : accès libre. Gris-vert : il faut qu'on vous ouvre.
          }, ['match', ['get', 'etat'], 'ok', '#16a34a', '#84a98c'], this.layerVisibility.defibrillateurs);
        },
        error: () => {},
      });
    }
    if (pointsEau) {
      this.veilleService.pointsEau({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.pointsEau = reponse.tronque;
          this.afficherCoucheVeille('points-eau', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(p => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] },
              properties: { etat: p.etat, source: p.source, actif: p.actif_crise ? 'oui' : 'non',
                            infobulle: infobullePointEau(p, (t) => this.echapper(t)) },
            })),
          // Vert : pompe en place (circuit feu). Rouge : indisponible. Orange : défaut.
          // Bleu clair : OSM (indicatif). Bleu : SDIS ou validé.
          }, ['case', ['==', ['get', 'actif'], 'oui'], '#15803d', ['==', ['get', 'etat'], 'INDISPONIBLE'], '#dc2626', ['==', ['get', 'etat'], 'DEFAUT'], '#f59e0b',
              ['==', ['get', 'source'], 'OSM'], '#60a5fa', '#1d4ed8'], this.layerVisibility.pointsEau);
        },
        error: () => {},
      });
    }
    if (seismes) {
      this.veilleService.seismes({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.seismes = reponse.tronque;
          this.afficherCoucheVeille('seismes', {
            type: 'FeatureCollection',
            features: reponse.resultats.map(s => ({
              type: 'Feature', geometry: { type: 'Point', coordinates: [s.longitude, s.latitude] },
              properties: {
                etat: s.nature !== 'earthquake' ? 'autre' : s.magnitude >= 3 ? 'grave' : 'attention',
                infobulle: `<strong>${this.echapper(s.nature_libelle)} — magnitude ${s.magnitude}</strong>`
                  + (s.lieu ? `<br>près de ${this.echapper(s.lieu)}` : '')
                  + `<br>${new Date(s.date).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}`
                  + (s.profondeur_km != null ? `, à ${Math.round(s.profondeur_km)} km de profondeur` : '')
                  + '<br><small>Source : BCSF-Rénass et observatoires de l\'IPGP</small>',
              },
            })),
          // Rouge : séisme de magnitude 3 ou plus. Orange : séisme plus petit. Gris : tir de carrière, explosion.
          }, ['match', ['get', 'etat'], 'grave', '#c81e1e', 'attention', '#f97316', '#9ca3af'], this.layerVisibility.seismes);
        },
        error: () => {},
      });
    }
    if (radioactivite) {
      this.veilleService.radioactivite({ bbox }).subscribe({
        next: (reponse) => this.afficherCoucheVeille('radioactivite', {
          type: 'FeatureCollection',
          features: reponse.resultats.map(b => ({
            type: 'Feature', geometry: { type: 'Point', coordinates: [b.longitude, b.latitude] },
            properties: {
              etat: 'neutre',
              infobulle: `<strong>Balise ${this.echapper(b.nom)}</strong>`
                + `<br>${Math.round(b.debit_nsv_h)} nSv/h`
                + (b.bruit_de_fond_nsv_h != null ? ` (niveau habituel : ${Math.round(b.bruit_de_fond_nsv_h)} nSv/h)` : '')
                + `<br>Mesuré à ${new Date(b.mesure_le).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`
                + (b.valide ? '' : ' — mesure non validée')
                + '<br><small>Réseau Téléray (ASNR). Pas une alerte : la pluie fait monter la mesure.</small>',
            },
          })),
        // Une seule couleur, voulue : colorer par valeur ferait lire comme une alerte ce qui n'en est pas une.
        }, '#7c3aed', this.layerVisibility.radioactivite),
        error: () => {},
      });
    }
    if (arretesCirculation) {
      this.veilleService.arretesCirculation({ bbox }, true).subscribe({
        next: (reponse) => {
          this.veilleTronquee.arretes = reponse.tronque;
          const jour = (instant: string | null) => instant ? new Date(instant).toLocaleDateString('fr-FR') : '';
          this.afficherTracesVeille('arretes-circulation', 'line', {
            type: 'FeatureCollection',
            features: reponse.resultats.filter(a => a.trace).map(a => ({
              type: 'Feature', geometry: a.trace as Geometry,
              properties: {
                categorie: a.categorie,
                infobulle: `<strong>${this.echapper(a.categorie_libelle)}`
                  + (a.tonnage_max != null ? ` de plus de ${a.tonnage_max} t` : '') + '</strong>'
                  + (a.voies ? `<br>${this.echapper(a.voies)}` : '')
                  + (a.description ? `<br>${this.echapper(a.description)}` : '')
                  + `<br>${a.fin ? `Jusqu'au ${jour(a.fin)}` : 'Arrêté permanent'}`
                  + (a.autorite ? ` — ${this.echapper(a.autorite)}` : '')
                  // L'adresse vient d'une source ouverte : seul un lien http(s) est rendu cliquable.
                  + (a.url && /^https?:\/\//i.test(a.url) ? `<br><a href="${this.echapper(a.url)}" target="_blank" rel="noopener noreferrer">Voir l'arrêté</a>` : '')
                  + '<br><small>Source : DiaLog. Seules les collectivités qui y publient figurent ici.</small>',
              },
            })),
          }, {
            // Rouge : interdite à tous. Violet : poids lourds. Orange : alternat.
            'line-color': ['match', ['get', 'categorie'], 'FERMETURE', '#c81e1e', 'POIDS_LOURDS', '#7c3aed', '#f97316'],
            'line-width': 4,
          }, this.layerVisibility.arretesCirculation);
        },
        error: () => {},
      });
    }
    if (avalanche) {
      this.veilleService.risqueAvalanche({ bbox }, true).subscribe({
        next: (reponse) => this.afficherTracesVeille('avalanche', 'fill', {
          type: 'FeatureCollection',
          features: reponse.resultats.filter(m => m.trace).map(m => ({
            type: 'Feature', geometry: m.trace as Geometry,
            properties: {
              risque: m.risque ?? 0,
              infobulle: `<strong>${this.echapper(m.nom)}</strong> (${this.echapper(m.chaine)})`
                + (m.risque != null
                  ? `<br>Risque d'avalanche : ${m.risque} — ${this.echapper(reponse.libelles[String(m.risque)] ?? '')}`
                    + (m.risque_demain != null ? `<br>Demain : ${m.risque_demain}` : '')
                    + (m.resume ? `<br>${this.echapper(m.resume).replace(/\n/g, '<br>')}` : '')
                  : '<br>Pas de bulletin en ce moment')
                + '<br><small>Source : Météo-France. Indice pour tout le massif, pas pour une pente.</small>',
            },
          })),
        }, {
          // Échelle européenne : 1 vert clair, 2 jaune, 3 orange, 4 rouge, 5 rouge sombre.
          'fill-color': ['match', ['get', 'risque'], 5, '#7f1d1d', 4, '#ff0000', 3, '#ff9900', 2, '#ffff00', 1, '#ccff66', '#9ca3af'],
          'fill-opacity': 0.4, 'fill-outline-color': '#374151',
        }, this.layerVisibility.avalanche),
        error: () => {},
      });
    }
    if (blitzortung) {
      this.veilleService.blitzortung({ bbox }).subscribe({
        next: (reponse) => {
          const features = reponse.features.map(f => ({
            ...f, properties: {
              ...f.properties,
              infobulle: `<strong>Impact de foudre (Blitzortung)</strong><br>${new Date((f.properties as { instant: string }).instant).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
                + '<br><small>Informations Blitzortung données à titre indicatif</small>',
            },
          }));
          this.afficherCoucheVeille('blitzortung', { type: 'FeatureCollection', features } as FeatureCollection<Geometry>,
            ['interpolate', ['linear'], ['get', 'age_min'], 0, '#ffffff', 10, '#fde047', 60, '#a8a29e'],
            this.layerVisibility.blitzortung);
        },
        error: () => {},
      });
    }
    if (eclairs) {
      this.veilleService.foudre({ bbox }).subscribe({
        next: (reponse) => {
          this.eclairsDerniereDonnee = reponse.derniere_donnee;
          const features = reponse.features.map(f => ({
            ...f, properties: {
              ...f.properties,
              infobulle: `<strong>Éclair vu par satellite</strong><br>${new Date((f.properties as { instant: string }).instant).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`
                + '<br><small>MTG (EUMETSAT) : position à quelques kilomètres près, 10 à 20 min de retard</small>',
            },
          }));
          this.afficherCoucheVeille('eclairs', { type: 'FeatureCollection', features } as FeatureCollection<Geometry>,
            // Du plus récent (jaune vif) au plus ancien (gris) sur l'heure affichée.
            ['interpolate', ['linear'], ['get', 'age_min'], 0, '#facc15', 20, '#f97316', 60, '#9ca3af'],
            this.layerVisibility.eclairs);
        },
        error: () => {},
      });
    }
    if (orages) {
      this.veilleService.orages({ bbox }).subscribe({
        next: (reponse) => {
          this.oragesHeureImage = reponse.heure_image;
          this.oragesPerime = reponse.perime;
          this.dessinerCellules(reponse.cellules);
        },
        error: () => {},
      });
    }
    if (zonesBrulees) {
      this.veilleService.zonesBrulees({ bbox }, true).subscribe({
        next: (reponse) => this.afficherTracesVeille('zones-brulees', 'fill', {
          type: 'FeatureCollection',
          features: reponse.resultats.filter(z => z.trace).map(z => ({
            type: 'Feature', geometry: z.trace as Geometry,
            properties: {
              infobulle: `<strong>Surface brûlée — ${this.echapper(z.commune_nom)}</strong>`
                + `<br>${z.surface_ha ?? '?'} ha`
                + (z.date_feu ? `, le ${new Date(z.date_feu).toLocaleDateString('fr-FR')}` : '')
                + '<br><small>Vue par satellite, avec un jour de retard — © UE, Copernicus EFFIS</small>',
            },
          })),
        }, { 'fill-color': '#7c2d12', 'fill-opacity': 0.5, 'fill-outline-color': '#431407' },
        this.layerVisibility.zonesBrulees),
        error: () => {},
      });
    }
    if (stationsCarburant) {
      this.veilleService.stationsCarburant({ bbox }).subscribe({
        next: (reponse) => {
          this.veilleTronquee.stations = reponse.tronque;
          this.afficherCoucheVeille('stations-carburant', this.stationsVersGeoJSON(reponse.resultats),
            // Rouge : plus rien à délivrer. Orange : un carburant manque. Vert : rien de signalé.
            ['match', ['get', 'etat'], 'grave', '#c81e1e', 'attention', '#f97316', '#0f766e'],
            this.layerVisibility.stationsCarburant);
        },
        error: () => {},
      });
    }
  }

  // ── Outil : zone atteignable depuis un point ─────────────────────────────────────────────
  //
  // « Jusqu'où va-t-on en dix minutes depuis la caserne ? » On choisit une durée et un mode,
  // on clique un point, le contour s'affiche. Le calcul est demandé par notre serveur.

  readonly DUREES_ZONE = [5, 10, 15, 20, 30, 45];
  zone = {
    minutes: 10, mode: 'voiture' as 'voiture' | 'pied',
    /** Le prochain clic sur la carte désigne le point de départ. */
    attendUnPoint: false, enCours: false, affichee: false, erreur: '',
  };

  choisirPointDeLaZone(): void {
    if (!this.map) return;
    this.zone.attendUnPoint = true;
    this.zone.erreur = '';
    this.map.getCanvas().style.cursor = 'crosshair';
    this.map.once('click', (e) => {
      this.map!.getCanvas().style.cursor = '';
      this.zone.attendUnPoint = false;
      this.calculerZone(e.lngLat.lat, e.lngLat.lng);
    });
  }

  calculerZone(lat: number, lon: number): void {
    this.zone.enCours = true;
    this.zone.erreur = '';
    this.geolocationService.zoneAtteignable(lat, lon, this.zone.minutes, this.zone.mode).subscribe({
      next: (reponse) => {
        this.zone.enCours = false;
        this.zone.affichee = true;
        this.dessinerZone(reponse.contour as Geometry, lat, lon);
      },
      error: (erreur) => {
        this.zone.enCours = false;
        this.zone.erreur = erreur?.error?.detail || 'Le calcul n\'a pas abouti.';
      },
    });
  }

  effacerZone(): void {
    this.zone.affichee = false;
    this.zone.erreur = '';
    const vide: FeatureCollection<Geometry> = { type: 'FeatureCollection', features: [] };
    (this.map?.getSource('zone-atteignable') as maplibregl.GeoJSONSource | undefined)?.setData(vide);
  }

  private dessinerZone(contour: Geometry, lat: number, lon: number): void {
    const data: FeatureCollection<Geometry> = {
      type: 'FeatureCollection',
      features: [
        { type: 'Feature', geometry: contour, properties: {} },
        { type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: {} },
      ],
    };
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource('zone-atteignable') as maplibregl.GeoJSONSource | undefined;
      if (source) { source.setData(data); return; }
      this.map.addSource('zone-atteignable', { type: 'geojson', data });
      const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
      this.map.addLayer({
        id: 'zone-atteignable-layer', type: 'fill', source: 'zone-atteignable',
        filter: ['!=', ['geometry-type'], 'Point'],
        paint: { 'fill-color': '#2563eb', 'fill-opacity': 0.18, 'fill-outline-color': '#1d4ed8' },
      }, premierTexte);
      this.map.addLayer({
        id: 'zone-atteignable-point', type: 'circle', source: 'zone-atteignable',
        filter: ['==', ['geometry-type'], 'Point'],
        paint: { 'circle-color': '#1d4ed8', 'circle-radius': 6, 'circle-stroke-width': 2, 'circle-stroke-color': '#fff' },
      });
    });
  }

  // ── Vent animé : des particules portées par le champ de vent prévu ──────────────────────

  @ViewChild('toileVent') toileVent?: ElementRef<HTMLCanvasElement>;
  vent: VentPrevu | null = null;
  /** Heure du champ de vent en cours d'animation. */
  echeanceVent: string | null = null;
  private animationVent: AnimationVent | null = null;
  // ── Feux en cours (satellite MTG) et potentiel d'orage de feu (nos estimations) ────────────

  feuxSuivisPerime = false;
  feuxSuivisReleve: string | null = null;
  potentielOrageFeu: PotentielOrageFeu | null = null;
  echeancePotentiel: string | null = null;
  /** Heure du dernier chargement du potentiel : relu au plus une fois par heure. */
  private potentielChargeLe = 0;

  /** Un cercle par feu, d'autant plus grand qu'il est puissant ; cerclé de jaune sous un orage. */
  private dessinerFeuxSuivis(reponse: FeuxSuivis): void {
    this.feuxSuivisPerime = reponse.perime;
    this.feuxSuivisReleve = reponse.releve_le;
    const donnees = dessinFeux.feuxVersGeoJSON(reponse.resultats);
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource('feux-suivis') as maplibregl.GeoJSONSource | undefined;
      if (source) {
        source.setData(donnees);
        return;
      }
      const visible = this.layerVisibility.feuxSuivis ? 'visible' : 'none';
      this.map.addSource('feux-suivis', { type: 'geojson', data: donnees });
      this.map.addLayer({
        id: 'feux-suivis-layer', type: 'circle', source: 'feux-suivis', layout: { visibility: visible },
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['ln', ['max', ['get', 'puissance_mw'], 1]], 0, 5, 5, 9, 8.5, 18],
          'circle-color': ['case', ['get', 'actif'], '#b91c1c', '#9ca3af'],
          'circle-opacity': 0.85,
          'circle-stroke-width': ['case', ['get', 'orage'], 3, 1.5],
          'circle-stroke-color': ['case', ['get', 'orage'], '#facc15', '#ffffff'],
        },
      });
      this.map.addLayer({
        id: 'feux-suivis-label', type: 'symbol', source: 'feux-suivis', layout: {
          visibility: visible, 'text-field': ['get', 'etiquette'], 'text-size': 11,
          'text-offset': [0, 1.6], 'text-anchor': 'top', 'text-font': ['Noto Sans Bold'],
        },
        paint: { 'text-color': '#7f1d1d', 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 },
      });
      this.map.on('click', 'feux-suivis-layer', (e) => {
        const feature = e.features?.[0];
        if (!feature) return;
        const coordinates = (feature.geometry as GeoJSON.Point).coordinates.slice() as [number, number];
        new maplibregl.Popup().setLngLat(coordinates).setHTML(feature.properties?.['infobulle'] || '').addTo(this.map!);
      });
      this.map.on('mouseenter', 'feux-suivis-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', 'feux-suivis-layer', () => { this.map!.getCanvas().style.cursor = ''; });
    });
  }

  /** Charge le potentiel à la première activation et le relit toutes les heures ; montre l'heure
   * choisie, ou la prochaine heure calculée. */
  private basculerPotentielOrageFeu(): void {
    this.applyLayerVisibility('potentiel-orage-feu-layer', this.layerVisibility.potentielOrageFeu);
    if (!this.layerVisibility.potentielOrageFeu || Date.now() - this.potentielChargeLe < 3_600_000) return;
    this.potentielChargeLe = Date.now();
    this.veilleService.potentielOrageFeu().subscribe({
      next: (potentiel) => {
        this.potentielOrageFeu = potentiel;
        if (!this.echeancePotentiel || !potentiel.echeances.some(e => e.echeance === this.echeancePotentiel)) {
          this.echeancePotentiel = dessinFeux.echeanceParDefaut(potentiel);
        }
        this.poserPotentielOrageFeu();
      },
      error: () => { this.potentielChargeLe = 0; },
    });
  }

  choisirEcheancePotentiel(echeance: string): void {
    this.echeancePotentiel = echeance;
    this.poserPotentielOrageFeu();
  }

  private poserPotentielOrageFeu(): void {
    const potentiel = this.potentielOrageFeu;
    if (!potentiel || !this.echeancePotentiel) return;
    const url = this.veilleService.imagePotentielOrageFeuUrl(this.echeancePotentiel);
    const coordinates = potentiel.coins as [[number, number], [number, number], [number, number], [number, number]];
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource('potentiel-orage-feu') as maplibregl.ImageSource | undefined;
      if (source) {
        source.updateImage({ url, coordinates });
        return;
      }
      this.map.addSource('potentiel-orage-feu', { type: 'image', url, coordinates });
      const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
      this.map.addLayer({
        id: 'potentiel-orage-feu-layer', type: 'raster', source: 'potentiel-orage-feu',
        layout: { visibility: this.layerVisibility.potentielOrageFeu ? 'visible' : 'none' },
        paint: { 'raster-opacity': 0.75, 'raster-fade-duration': 0, 'raster-resampling': 'nearest' },
      }, premierTexte);
    });
  }

  /** Champs déjà décodés, par calcul et par heure : changer d'heure ne redemande rien. */
  private grillesVent = new Map<string, GrilleVent>();
  private rafraichissementVent: ReturnType<typeof setInterval> | null = null;

  /** Appelé à chaque changement de calque : charge le vent à la première activation, le relit
   * toutes les dix minutes, et arrête l'animation quand le calque est décoché. */
  private basculerVent(): void {
    if (!this.layerVisibility.vent) {
      this.animationVent?.arreter();
      if (this.rafraichissementVent) { clearInterval(this.rafraichissementVent); this.rafraichissementVent = null; }
      return;
    }
    if (this.rafraichissementVent) { this.afficherVent(); return; }
    this.chargerVent();
    this.rafraichissementVent = setInterval(() => this.chargerVent(), 10 * 60 * 1000);
  }

  private chargerVent(): void {
    this.veilleService.ventPrevu().subscribe({
      next: (vent) => { this.vent = vent; this.afficherVent(); },
      error: () => {},
    });
  }

  /** Anime l'heure de vent la plus proche de celle de la réglette de prévision, ou de l'heure
   * qu'il est si aucune prévision n'est affichée. */
  private afficherVent(): void {
    const vent = this.vent;
    if (!this.layerVisibility.vent || !vent?.echeances.length) return;
    const instant = this.pasFrise?.instant
      ?? (this.echeancePrevision ? new Date(this.echeancePrevision).getTime() : Date.now());
    const echeance = vent.echeances[this.rangLePlusProche(vent.echeances, instant)];
    const cle = `${vent.calcul}|${echeance}`;
    const connue = this.grillesVent.get(cle);
    if (connue) { this.animerVent(echeance, connue); return; }
    this.veilleService.ventPrevu(echeance).subscribe({
      next: (reponse) => {
        if (!reponse.champ) return;
        try {
          const grille = decoderChampVent(reponse.champ);
          this.grillesVent.set(cle, grille);
          this.animerVent(echeance, grille);
        } catch { /* champ illisible : on garde l'animation précédente */ }
      },
      error: () => {},
    });
  }

  private animerVent(echeance: string, grille: GrilleVent): void {
    this.echeanceVent = echeance;
    this.runWhenMapReady(() => {
      const toile = this.toileVent?.nativeElement;
      if (!this.map || !toile || !this.layerVisibility.vent) return;
      if (!this.animationVent) {
        this.animationVent = new AnimationVent(this.map, toile);
        // Les traînes sont dessinées à l'écran : dès que la carte bouge, elles sont fausses.
        this.map.on('move', () => this.animationVent?.effacer());
        this.map.on('resize', () => { if (this.layerVisibility.vent) this.animationVent?.redimensionner(); });
      }
      this.animationVent.definirGrille(grille);
      this.animationVent.demarrer();
    });
  }

  // ── Cumuls de pluie, tombés et attendus ──

  readonly FENETRES_CUMUL = ['1h', '3h', '24h'] as const;
  cumuls: CumulsPluieCarte | null = null;
  cumulsInjoignables = false;
  dureeTombee: FenetreCumul = '24h';
  dureeAttendue = 24;
  private suiviCumuls: ReturnType<typeof setInterval> | null = null;
  private cumulsSuiventLaCarte = false;
  private pluiesCochees: Partial<LayerVisibility> = {};

  /** Un cumul couvre toute la carte, avec les couleurs de la pluie du radar : superposés, on ne
   * saurait plus ce qu'on lit. La dernière couche cochée retire les autres. Le vent animé, lui, est
   * celui de l'instant, et son voile ternit les couleurs : un cumul le retire, on peut le remettre. */
  private garderUneSeulePluie(): void {
    const v = this.layerVisibility;
    const vientDEtreCochee = (c: 'pluieRadar' | 'pluie' | 'cumulTombe' | 'cumulAttendu') => v[c] && !this.pluiesCochees[c];
    if (vientDEtreCochee('cumulTombe')) { v.pluieRadar = v.pluie = v.cumulAttendu = v.vent = false; }
    else if (vientDEtreCochee('cumulAttendu')) { v.pluieRadar = v.pluie = v.cumulTombe = v.vent = false; }
    else if (vientDEtreCochee('pluieRadar') || vientDEtreCochee('pluie')) { v.cumulTombe = v.cumulAttendu = false; }
    this.pluiesCochees = { pluieRadar: v.pluieRadar, pluie: v.pluie, cumulTombe: v.cumulTombe, cumulAttendu: v.cumulAttendu };
  }

  private basculerCumuls(): void {
    const v = this.layerVisibility;
    this.applyLayerVisibility('cumul-tombe-layer', v.cumulTombe);
    this.applyLayerVisibility('cumul-attendu-layer', v.cumulAttendu);
    if (!v.cumulTombe && !v.cumulAttendu) {
      if (this.suiviCumuls) { clearInterval(this.suiviCumuls); this.suiviCumuls = null; }
      return;
    }
    if (this.suiviCumuls) { this.poserCumuls(); return; }
    this.chargerCumuls();
    if (!this.cumulsSuiventLaCarte) {
      this.cumulsSuiventLaCarte = true;
      this.runWhenMapReady(() => this.map?.on('moveend', () => { if (this.horsDuRadarAffiche()) this.chargerCumuls(); }));
    }
    this.suiviCumuls = setInterval(() => this.chargerCumuls(), 5 * 60 * 1000);
  }

  /** La carte regarde ailleurs que l'image du cumul tombé : outre-mer depuis la métropole, ou l'inverse. */
  private horsDuRadarAffiche(): boolean {
    if (!this.map || !this.layerVisibility.cumulTombe || !this.cumuls) return false;
    const coins = this.cumuls.tombe.coins;
    if (!coins) return true;
    const { lng, lat } = this.map.getCenter();
    return lng < coins[0][0] || lng > coins[1][0] || lat > coins[0][1] || lat < coins[2][1];
  }

  private chargerCumuls(): void {
    this.runWhenMapReady(() => {
      const b = this.map?.getBounds();
      if (!b) return;
      // L'endroit regardé dit quel radar répond : métropole, La Réunion, Antilles, Nouvelle-Calédonie.
      const bbox: [number, number, number, number] = [Math.max(-180, b.getWest()), b.getSouth(), Math.min(180, b.getEast()), b.getNorth()];
      this.veilleService.cumulsPluie(bbox).subscribe({
        next: (cumuls) => { this.cumuls = cumuls; this.cumulsInjoignables = false; this.poserCumuls(); },
        error: () => { this.cumulsInjoignables = true; },
      });
    });
  }

  choisirDureeTombee(duree: FenetreCumul): void {
    this.dureeTombee = duree;
    this.poserCumuls();
  }

  choisirDureeAttendue(heures: number): void {
    this.dureeAttendue = heures;
    this.poserCumuls();
  }

  /** La durée choisie, ou la plus longue des plus courtes si elle manque (48 h, parfois). */
  get dureeAttendueMontree(): { heures: number; debut: string; fin: string } | null {
    const durees = this.cumuls?.attendu.durees ?? [];
    return durees.filter(d => d.heures <= this.dureeAttendue).at(-1) ?? durees[0] ?? null;
  }

  /** Heures de radar reçues quand il en manque (plus de 5 %), sinon null. */
  get heuresManquantes(): string | null {
    const tombe = this.cumuls?.tombe;
    if (!tombe?.coins) return null;
    const recues = tombe.images[this.dureeTombee] ?? 0;
    return recues >= tombe.attendues[this.dureeTombee] * 0.95 ? null : (recues * 5 / 60).toFixed(1).replace('.', ',');
  }

  private poserCumuls(): void {
    const c = this.cumuls;
    if (!c) return;
    if (this.layerVisibility.cumulTombe && c.tombe.coins && c.tombe.heure) {
      this.poserImageCumul('tombe', this.veilleService.imageCumulUrl('tombe', this.dureeTombee, c.tombe.heure, c.tombe.zone ?? ''), c.tombe.coins);
    }
    const duree = this.dureeAttendueMontree;
    if (this.layerVisibility.cumulAttendu && duree) {
      this.poserImageCumul('attendu', this.veilleService.imageCumulUrl('attendu', `${duree.heures}`, `${duree.debut} ${c.attendu.calcul}`), c.attendu.coins);
    }
  }

  private poserImageCumul(quoi: 'tombe' | 'attendu', url: string, coins: [number, number][]): void {
    const nom = `cumul-${quoi}`;
    const coordinates = coins as [[number, number], [number, number], [number, number], [number, number]];
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource(nom) as maplibregl.ImageSource | undefined;
      if (source) { source.updateImage({ url, coordinates }); return; }
      this.map.addSource(nom, { type: 'image', url, coordinates });
      const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
      this.map.addLayer({
        id: `${nom}-layer`, type: 'raster', source: nom,
        layout: { visibility: this.layerVisibility[quoi === 'tombe' ? 'cumulTombe' : 'cumulAttendu'] ? 'visible' : 'none' },
        paint: { 'raster-opacity': 0.8, 'raster-fade-duration': 0, 'raster-resampling': 'nearest' },
      }, premierTexte);
    });
  }

  // ── Pluie et rafales prévues : une image nationale par quart d'heure, une réglette de temps ──

  pluie: PluiePrevue | null = null;
  rafales: RafalesPrevues | null = null;
  hiver: PrecipitationsHiver | null = null;
  /** Échéance choisie sur la réglette ; `null` tant qu'on n'y a pas touché : la carte suit
   * alors l'heure qu'il est. Les deux calques partagent ce choix. */
  echeanceChoisie: string | null = null;
  animationPrevision: ReturnType<typeof setInterval> | null = null;
  private rafraichissementPrevision: ReturnType<typeof setInterval> | null = null;
  private previsionsSuivies = { pluie: false, rafales: false, hiver: false };
  private readonly SERIES_PREVISION = ['pluie', 'rafales', 'hiver'] as const;

  /** Appelé à chaque changement de calque : charge une série à sa première activation, puis
   * relit celles qui sont cochées toutes les cinq minutes. */
  private basculerPrevisions(): void {
    this.applyLayerVisibility('pluie-layer', this.layerVisibility.pluie);
    this.applyLayerVisibility('rafales-layer', this.layerVisibility.rafales);
    this.applyLayerVisibility('hiver-layer', this.layerVisibility.hiver);
    for (const serie of this.SERIES_PREVISION) {
      const visible = this.layerVisibility[serie];
      if (visible && !this.previsionsSuivies[serie]) this.chargerPrevision(serie);
      this.previsionsSuivies[serie] = visible;
    }
    if (!this.SERIES_PREVISION.some(serie => this.layerVisibility[serie])) {
      this.arreterAnimationPrevision();
      if (this.rafraichissementPrevision) { clearInterval(this.rafraichissementPrevision); this.rafraichissementPrevision = null; }
      return;
    }
    // L'autre calque peut ne pas porter l'échéance affichée : on le recale.
    this.afficherPrevisions();
    if (this.rafraichissementPrevision) return;
    this.rafraichissementPrevision = setInterval(() => {
      if (this.layerVisibility.pluie) this.chargerPrevision('pluie');
      if (this.layerVisibility.rafales) this.chargerPrevision('rafales');
      if (this.layerVisibility.hiver) this.chargerPrevision('hiver');
    }, 5 * 60 * 1000);
  }

  private chargerPrevision(serie: 'pluie' | 'rafales' | 'hiver'): void {
    const fin = { error: () => {} };
    const afficher = () => this.appliquerPas();
    if (serie === 'pluie') {
      this.veilleService.pluiePrevue().subscribe({ next: (donnees) => { this.pluie = donnees; afficher(); }, ...fin });
    } else if (serie === 'rafales') {
      this.veilleService.rafalesPrevues().subscribe({ next: (donnees) => { this.rafales = donnees; afficher(); }, ...fin });
    } else {
      this.veilleService.precipitationsHiver().subscribe({ next: (donnees) => { this.hiver = donnees; afficher(); }, ...fin });
    }
  }

  /** Les quarts d'heure de la réglette : ceux des calques de prévision cochés, réunis. */
  get echeancesPrevision(): string[] {
    const toutes = new Set<string>();
    if (this.layerVisibility.pluie) this.pluie?.echeances.forEach(e => toutes.add(e));
    if (this.layerVisibility.rafales) this.rafales?.echeances.forEach(e => toutes.add(e));
    if (this.layerVisibility.hiver) this.hiver?.echeances.forEach(e => toutes.add(e));
    return [...toutes].sort((a, b) => new Date(a).getTime() - new Date(b).getTime());
  }

  /** Rang, dans `echeances`, de la plus proche de `instant` (millisecondes). */
  private rangLePlusProche(echeances: string[], instant: number): number {
    let meilleur = 0;
    echeances.forEach((echeance, i) => {
      if (Math.abs(new Date(echeance).getTime() - instant)
          < Math.abs(new Date(echeances[meilleur]).getTime() - instant)) meilleur = i;
    });
    return meilleur;
  }

  /** Rang de l'échéance affichée : celle qu'on a choisie si elle existe encore, sinon la plus
   * proche d'elle -- ou de l'heure qu'il est tant qu'on n'a rien choisi. */
  get indicePrevision(): number {
    const echeances = this.echeancesPrevision;
    const choisie = this.echeanceChoisie ? echeances.indexOf(this.echeanceChoisie) : -1;
    if (choisie >= 0) return choisie;
    return this.rangLePlusProche(echeances, this.echeanceChoisie ? new Date(this.echeanceChoisie).getTime() : Date.now());
  }

  get echeancePrevision(): string | null {
    return this.echeancesPrevision[this.indicePrevision] ?? null;
  }

  /** « maintenant », « dans 45 min », « dans 1 h 30 », « il y a 15 min ». */
  get ecartPrevision(): string {
    const echeance = this.echeancePrevision;
    if (!echeance) return '';
    const minutes = Math.round((new Date(echeance).getTime() - Date.now()) / 60000);
    if (Math.abs(minutes) < 8) return 'maintenant';
    const absolu = Math.abs(minutes);
    const duree = absolu < 60 ? `${absolu} min`
      : `${Math.floor(absolu / 60)} h${absolu % 60 ? ' ' + String(absolu % 60).padStart(2, '0') : ''}`;
    return minutes > 0 ? `dans ${duree}` : `il y a ${duree}`;
  }

  choisirEcheance(indice: number): void {
    const echeances = this.echeancesPrevision;
    this.echeanceChoisie = echeances[Math.max(0, Math.min(echeances.length - 1, +indice))] ?? null;
    // La frise suit : c'est elle qui donne l'heure au vent et aux calques.
    if (this.echeanceChoisie) this.instantFrise = new Date(this.echeanceChoisie).getTime();
    this.afficherPrevisions();
    this.appliquerCalquesDuPas();
  }

  basculerAnimationPrevision(): void {
    if (this.animationPrevision) { this.arreterAnimationPrevision(); return; }
    this.animationPrevision = setInterval(() => {
      const nombre = this.echeancesPrevision.length;
      if (nombre < 2) return;
      this.choisirEcheance((this.indicePrevision + 1) % nombre);
    }, 900);
  }

  private arreterAnimationPrevision(): void {
    if (this.animationPrevision) { clearInterval(this.animationPrevision); this.animationPrevision = null; }
  }

  /** Pose, pour chaque calque de prévision coché, l'image de l'échéance choisie. */
  private afficherPrevisions(): void {
    const echeance = this.echeancePrevision;
    // Le vent suit l'heure de la réglette.
    this.afficherVent();
    if (!echeance) return;
    if (this.layerVisibility.pluie && this.pluie) {
      this.poserImagePrevision('pluie', this.pluie, echeance, 0.7, e => this.veilleService.imagePluieUrl(e));
    }
    if (this.layerVisibility.rafales && this.rafales) {
      this.poserImagePrevision('rafales', this.rafales, echeance, 0.8, e => this.veilleService.imageRafalesUrl(e));
    }
    if (this.layerVisibility.hiver && this.hiver) {
      this.poserImagePrevision('hiver', this.hiver, echeance, 0.85, e => this.veilleService.imagePrecipitationHiverUrl(e));
    }
  }

  /** Pose l'image d'une série sur la carte, SOUS les noms de lieux du fond de carte (et donc
   * sous tous nos calques) : une prévision ne doit rien masquer. Si la série n'a pas l'échéance
   * demandée (une image manquée au relevé), elle montre sa plus proche. */
  private poserImagePrevision(nom: 'pluie' | 'rafales' | 'hiver', serie: PluiePrevue, echeance: string,
                              opacite: number, adresse: (echeance: string) => string): void {
    if (!serie.echeances.length) return;
    const montree = serie.echeances.includes(echeance) ? echeance
      : serie.echeances[this.rangLePlusProche(serie.echeances, new Date(echeance).getTime())];
    const url = adresse(montree);
    const coordinates = serie.coins as [[number, number], [number, number], [number, number], [number, number]];
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource(nom) as maplibregl.ImageSource | undefined;
      if (source) {
        source.updateImage({ url, coordinates });
        this.appliquerCalquesDuPas();
        return;
      }
      this.map.addSource(nom, { type: 'image', url, coordinates });
      const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
      this.map.addLayer({
        id: `${nom}-layer`, type: 'raster', source: nom,
        layout: { visibility: this.layerVisibility[nom] ? 'visible' : 'none' },
        // « nearest » pour ce que nous peignons nous-mêmes : des classes nettes, pas un dégradé
        // inventé entre deux teintes.
        paint: { 'raster-opacity': opacite, 'raster-fade-duration': 0,
                 'raster-resampling': nom === 'pluie' ? 'linear' : 'nearest' },
      }, premierTexte);
      this.appliquerCalquesDuPas();
    });
  }

  /** Heure de la plus récente mesure de vent affichée ; null : aucune mesure de moins d'une heure ici. */
  ventMesureLe: string | null = null;
  ventMesureLu = false;

  private rafraichirVentMesure(bbox: [number, number, number, number]): void {
    this.veilleService.ventMesure({ bbox }).subscribe({
      next: ({ resultats }) => {
        this.ventMesureLu = true;
        this.ventMesureLe = resultats.reduce<string | null>((h, s) => (s.mesure_le && (!h || s.mesure_le > h) ? s.mesure_le : h), null);
        const data = ventMesureVersGeoJSON(resultats, texte => this.echapper(texte));
        this.runWhenMapReady(() => {
          if (!this.map) return;
          const source = this.map.getSource('vent-mesure') as maplibregl.GeoJSONSource | undefined;
          if (source) { source.setData(data); return; }
          poserFleche(this.map);
          this.map.addSource('vent-mesure', { type: 'geojson', data });
          // Sous les villes : entre un nom de ville et une flèche, la ville garde la place.
          this.map.addLayer(calqueVentMesure(), this.map.getLayer('reperes-villes') ? 'reperes-villes' : undefined);
          this.appliquerVentMesure();
          this.map.on('click', COUCHE_VENT_MESURE, e => {
            const station = e.features?.[0];
            if (!station) return;
            new maplibregl.Popup().setLngLat((station.geometry as GeoJSON.Point).coordinates as [number, number])
              .setHTML(station.properties?.['infobulle'] ?? '').addTo(this.map!);
          });
        });
      },
      error: () => {},
    });
  }

  /** Une mesure vaut pour maintenant : la frise avancée ou reculée, le vent mesuré se retire. */
  get ventMesureAffiche(): boolean {
    return this.layerVisibility.ventMesure && (!this.frise.length || this.indiceFrise === this.indiceMaintenantFrise);
  }

  private appliquerVentMesure(): void {
    this.applyLayerVisibility(COUCHE_VENT_MESURE, this.ventMesureAffiche);
  }

  private rafraichirStationsMeteo(bbox: [number, number, number, number]): void {
    this.veilleService.observationsMeteo({ bbox }).subscribe({
      next: (reponse) => {
        this.veilleTronquee.meteo = reponse.tronque;
        this.afficherCoucheVeille('stations-meteo', this.mesuresVersGeoJSON(reponse.resultats),
          // Orange : rafale de 80 km/h ou plus, ou 20 mm de pluie dans l'heure. Bleu : le reste.
          ['match', ['get', 'etat'], 'attention', '#f97316', '#2563eb'],
          this.layerVisibility.stationsMeteo);
      },
      error: () => {},
    });
  }

  private mesuresVersGeoJSON(stations: ObservationMeteo[]): FeatureCollection<Geometry> {
    const heure = (instant: string | null) => instant
      ? new Date(instant).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '';
    return {
      type: 'FeatureCollection',
      features: stations.map(s => {
        const rafales = [s.rafale_kmh, s.rafale_1h_kmh].filter((v): v is number => v != null);
        const rafale = rafales.length ? Math.max(...rafales) : null;
        const lignes = [
          s.temperature_c != null ? `Température : ${s.temperature_c} °C` : '',
          s.vent_kmh != null ? `Vent moyen : ${s.vent_kmh} km/h` : '',
          rafale != null ? `Rafale : ${rafale} km/h` : '',
          s.pluie_1h_mm != null ? `Pluie sur 1 h : ${s.pluie_1h_mm} mm` : '',
          s.pluie_24h_mm != null ? `Pluie cumulée sur ${s.heures_cumulees} h : ${s.pluie_24h_mm} mm` : '',
          s.neige_cm ? `Neige au sol : ${s.neige_cm} cm` : '',
        ].filter(Boolean);
        return {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [s.longitude, s.latitude] },
          properties: {
            etat: (rafale ?? 0) >= 80 || (s.pluie_1h_mm ?? 0) >= 20 ? 'attention' : 'ok',
            infobulle: `<strong>${this.echapper(s.nom || s.station)}</strong>`
              + (s.altitude_m != null ? ` (${s.altitude_m} m)` : '')
              + `<br>${lignes.join('<br>') || 'Aucune mesure'}`
              + `<br><small>Mesuré à ${heure(s.mesure_le)} — source : Météo-France</small>`,
          },
        };
      }),
    };
  }

  /** Les textes de ces couches viennent de flux extérieurs (exploitants routiers, stations) :
   * ils sont échappés avant d'entrer dans une infobulle. */
  private echapper(texte: string | null | undefined): string {
    return (texte ?? '').replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' } as Record<string, string>)[c]);
  }

  private evenementsVersGeoJSON(evenements: EvenementRoutier[]): FeatureCollection<Geometry> {
    const attention = ['ACCIDENT', 'OBSTACLE', 'CONDITIONS'];
    return {
      type: 'FeatureCollection',
      features: evenements.map(e => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [e.longitude, e.latitude] },
        properties: {
          etat: e.categorie === 'FERMETURE' ? 'grave' : attention.includes(e.categorie) ? 'attention' : 'autre',
          infobulle: `<strong>${this.echapper(e.categorie_libelle)} — ${this.echapper(e.route)}</strong>`
            + (e.commune_nom ? `<br>${this.echapper(e.commune_nom)}` : '')
            + `<br>${this.echapper(e.natures.join(' · '))}`
            + (e.description ? `<br>${this.echapper(e.description).replace(/\n/g, '<br>')}` : '')
            + (e.reference.startsWith('DEP')
              ? `<br><small>${this.echapper(e.localisation)}<br>Source : ${this.echapper(e.gestionnaire)}</small>`
              : '<br><small>Source : Bison Futé (réseau national)</small>'),
        },
      })),
    };
  }

  private stationsVersGeoJSON(stations: StationCarburant[]): FeatureCollection<Geometry> {
    return {
      type: 'FeatureCollection',
      features: stations.map(s => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [s.longitude, s.latitude] },
        properties: {
          etat: !s.ruptures_temporaires.length ? 'ok' : s.carburants_disponibles.length ? 'attention' : 'grave',
          infobulle: `<strong>Station — ${this.echapper(s.ville)}</strong><br>${this.echapper(s.adresse)}`
            + `<br>Disponible : ${this.echapper(s.carburants_disponibles.join(', ')) || 'aucun carburant'}`
            + (s.ruptures_temporaires.length ? `<br>En rupture : ${this.echapper(s.ruptures_temporaires.join(', '))}` : '')
            + (s.automate_24_24 ? '<br>Automate 24 h/24' : '')
            + '<br><small>Source : prix-carburants.gouv.fr, déclaré par la station</small>',
        },
      })),
    };
  }

  /** Comme `afficherCoucheVeille`, pour des lignes ou des surfaces : posées sous les noms de
   * lieux du fond de carte, pour ne pas les masquer. */
  // ══ Carroyage des sapeurs-pompiers (guide PCS 2024, annexe 8), 29/11/2026 ══════════════════
  private carroyageCharge = false;
  noteCarroyage = '';
  private readonly http = inject(HttpClient);

  /** Le carroyage que la commune a importé du fichier du SDIS : contours et nom de chaque carré. */
  private chargerCarroyage(): void {
    this.http.get<FeatureCollection<Geometry>>(`${environment.apiUrl}/couches-carto/carroyage/`).subscribe({
      next: (donnees) => {
        if (!donnees.features?.length) { this.noteCarroyage = 'aucun carroyage importé (Couches cartographiques)'; return; }
        this.noteCarroyage = '';
        this.afficherTracesVeille('carroyage-secours', 'line', donnees,
          { 'line-color': '#7c3aed', 'line-width': 1, 'line-opacity': 0.8 }, this.layerVisibility.carroyage);
        this.runWhenMapReady(() => {
          if (!this.map || this.map.getLayer('carroyage-secours-noms')) return;
          this.map.addLayer({
            id: 'carroyage-secours-noms', type: 'symbol', source: 'carroyage-secours',
            layout: { 'text-field': ['get', 'nom'], 'text-size': 11, visibility: this.layerVisibility.carroyage ? 'visible' : 'none' },
            paint: { 'text-color': '#5b21b6', 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 },
          } as maplibregl.LayerSpecification);
        });
      },
      error: () => { this.carroyageCharge = false; this.noteCarroyage = 'carroyage indisponible pour le moment'; },
    });
  }

  // ══ Personnes vulnérables : des secteurs, jamais des points ═══════════════════════════════
  private secteursVulnerablesCharges = false;
  /** Ce que la carte dit du calque une fois chargé (fiches non situées, relevé manquant). */
  noteSecteursVulnerables = '';

  /** Charge les cercles « personne sensible dans les environs ». Un cercle ne porte RIEN : le
   * seul texte affiché au clic est le libellé fixe rendu par le serveur. Le centre n'est pas le
   * domicile, et le cercle s'élargit en habitat isolé (core/secteurs_vulnerables.py). */
  private chargerSecteursVulnerables(): void {
    this.personneVulnerableService.secteurs().subscribe({
      next: (reponse) => {
        const libelle = this.echapper(reponse.libelle);
        this.afficherTracesVeille('secteurs-vulnerables', 'fill', {
          type: 'FeatureCollection',
          features: reponse.features.map(f => ({ ...f, properties: { infobulle: `<strong>${libelle}</strong>` } })),
        }, { 'fill-color': '#f97316', 'fill-opacity': 0.28, 'fill-outline-color': '#c2410c' },
        this.layerVisibility.secteursVulnerables);
        if (!reponse.releve_disponible && reponse.releve_demande) {
          // Le serveur relève les adresses de la commune (quelques minutes) : on relit ensuite.
          this.noteSecteursVulnerables = 'relevé des adresses de la commune en cours, les cercles apparaîtront dans quelques minutes';
          setTimeout(() => { if (this.map && this.layerVisibility.secteursVulnerables) this.chargerSecteursVulnerables(); }, 180_000);
        } else {
          this.noteSecteursVulnerables = !reponse.releve_disponible
            ? 'aucune adresse connue pour la commune'
            : reponse.non_situees ? `${reponse.non_situees} fiche(s) non située(s)` : '';
        }
      },
      error: () => {
        this.secteursVulnerablesCharges = false;
        this.noteSecteursVulnerables = 'secteurs indisponibles pour le moment';
      },
    });
  }

  // ── Pluie en un point (28/12/2026), dans la cartouche de la carte météo ──────────────────
  // Le point choisi sur la carte ou la position de l'appareil ; à défaut, la commune de l'institution.
  pluieAuPoint: PluieAuPoint | null = null;
  lieuPluie = '';
  messagePluie = '';
  choixPointPluie = false;
  private pointPluie: { lat: number; lon: number; lieu: string } | null = null;
  private reperePluie?: maplibregl.Marker;
  private lecturePluie?: Subscription;

  chargerPluieAuPoint(): void {
    if (!this.modeMeteo || !this.layerVisibility.pluieRadar) return;
    const point = this.pointPluie;
    this.lecturePluie?.unsubscribe();
    this.lecturePluie = this.veilleService.pluieAuPoint(point ?? undefined).subscribe({
      next: (r) => {
        this.pluieAuPoint = r.point;
        this.lieuPluie = point?.lieu ?? r.commune ?? '';
        this.messagePluie = '';
      },
      error: () => { this.pluieAuPoint = null; this.messagePluie = 'Lecture impossible pour le moment.'; },
    });
  }

  /** Arme le choix : le prochain clic sur la carte désigne le point. Un second appui y renonce. */
  basculerChoixPointPluie(): void {
    this.choixPointPluie = !this.choixPointPluie;
    if (this.map) this.map.getCanvas().style.cursor = this.choixPointPluie ? 'crosshair' : '';
    if (!this.map || !this.choixPointPluie) return;
    this.map.once('click', (e) => {
      if (!this.choixPointPluie) return;
      this.basculerChoixPointPluie();
      this.poserPointPluie(e.lngLat.lat, e.lngLat.lng, 'Point choisi sur la carte');
    });
  }

  /** La position de l'appareil, demandée seulement sur ce geste. Elle n'est pas gardée. */
  pluieAMaPosition(): void {
    if (this.choixPointPluie) this.basculerChoixPointPluie();
    this.messagePluie = 'Lecture de la position…';
    positionPonctuelle().then(p => {
      if (!p) { this.messagePluie = 'Position indisponible ou refusée.'; return; }
      this.poserPointPluie(p.latitude, p.longitude, 'Position actuelle');
      this.centrerSur(p.longitude, p.latitude, 9);
    });
  }

  private poserPointPluie(lat: number, lon: number, lieu: string): void {
    this.pointPluie = { lat, lon, lieu };
    this.pluieAuPoint = null;
    this.reperePluie?.remove();
    if (this.map) this.reperePluie = new maplibregl.Marker({ color: '#1e40af' }).setLngLat([lon, lat]).addTo(this.map);
    this.chargerPluieAuPoint();
  }

  // ── Pluie du radar : boucle de l'heure écoulée (relevés) et de l'heure qui vient (estimations) ──
  pluieRadar: PluieRadar | null = null;
  /** Images de la boucle, de la plus ancienne à la plus lointaine estimation. */
  boucleRadar: { url: string; instant: number; heure: string; estimation: boolean; minutes: number }[] = [];
  indiceBoucle = 0;
  lectureBoucle = false;
  private minuterieBoucle: ReturnType<typeof setInterval> | null = null;

  /** Rang de l'image observée la plus récente : « maintenant ». */
  get indiceMaintenant(): number {
    const rang = this.boucleRadar.findIndex(i => i.estimation);
    return rang === -1 ? this.boucleRadar.length - 1 : rang - 1;
  }

  get imageBoucle() { return this.boucleRadar[this.indiceBoucle] ?? null; }

  private chargerPluieRadar(): void {
    this.chargerPluieAuPoint();
    // La mosaïque de l'endroit que la carte regarde : déplacer la carte vers La Réunion fait
    // passer à son radar au rafraîchissement suivant.
    const c = this.map?.getCenter();
    this.veilleService.pluieRadar(c ? { lat: c.lat, lon: c.lng } : undefined).subscribe({
      next: (reponse) => {
        const zone = reponse.zone ?? 'METROPOLE';
        const nouvelle = reponse.heure !== this.pluieRadar?.heure || zone !== (this.pluieRadar?.zone ?? 'METROPOLE');
        this.pluieRadar = reponse;
        if (!reponse.heure && !reponse.zone) {
          // Aucune mosaïque ici (Guyane, Mayotte…) : on retire celle d'un autre territoire.
          this.boucleRadar = [];
          this.retirerImageRadar();
          return;
        }
        if (!nouvelle || !reponse.heure || !reponse.coins) return;
        const etaitMaintenant = !this.boucleRadar.length || this.indiceBoucle === this.indiceMaintenant;
        const base = reponse.heure;
        this.boucleRadar = [
          ...(reponse.passees?.length ? reponse.passees : [base]).map(h => ({
            url: this.veilleService.imagePluieRadarUrl(h, zone), instant: new Date(h).getTime(), heure: h,
            estimation: false, minutes: 0 })),
          ...(reponse.estimees ?? []).map(e => ({
            url: this.veilleService.imagePluieEstimeeUrl(e.minutes, base, zone), instant: new Date(e.echeance).getTime(),
            heure: e.echeance, estimation: true, minutes: e.minutes })),
        ];
        // Images chargées d'avance : la lecture ne s'arrête pas sur chaque image.
        if (typeof Image !== 'undefined') this.boucleRadar.forEach(i => { new Image().src = i.url; });
        if (etaitMaintenant || this.indiceBoucle >= this.boucleRadar.length) this.indiceBoucle = this.indiceMaintenant;
        this.appliquerPas();
      },
      error: () => {},
    });
  }

  choisirImageBoucle(indice: number): void {
    this.indiceBoucle = Math.max(0, Math.min(this.boucleRadar.length - 1, +indice));
    this.afficherImageBoucle();
  }

  basculerLectureBoucle(): void {
    this.lectureBoucle = !this.lectureBoucle;
    if (this.minuterieBoucle) { clearInterval(this.minuterieBoucle); this.minuterieBoucle = null; }
    if (this.lectureBoucle) {
      this.minuterieBoucle = setInterval(() => {
        // Une pause sur « maintenant » et au bout, pour qu'on voie où l'on en est.
        this.choisirImageBoucle((this.indiceBoucle + 1) % this.boucleRadar.length);
      }, 700);
    }
  }

  revenirMaintenant(): void {
    if (this.lectureBoucle) this.basculerLectureBoucle();
    this.choisirImageBoucle(this.indiceMaintenant);
  }

  private retirerImageRadar(): void {
    if (!this.map) return;
    if (this.map.getLayer('pluie-radar-layer')) this.map.removeLayer('pluie-radar-layer');
    if (this.map.getSource('pluie-radar')) this.map.removeSource('pluie-radar');
  }

  private afficherImageBoucle(): void {
    const image = this.imageBoucle;
    const coordinates = this.pluieRadar?.coins;
    if (!image || !coordinates) return;
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const source = this.map.getSource('pluie-radar') as maplibregl.ImageSource | undefined;
      if (source) {
        source.updateImage({ url: image.url, coordinates });
      } else {
        this.map.addSource('pluie-radar', { type: 'image', url: image.url, coordinates });
        // Sous les cellules quand elles sont déjà là, sinon sous les libellés.
        const dessous = ['orages-cones-layer', 'orages-couloirs-layer', 'orages-layer'].find(id => this.map!.getLayer(id))
          ?? this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
        this.map.addLayer({
          id: 'pluie-radar-layer', type: 'raster', source: 'pluie-radar',
          layout: { visibility: this.layerVisibility.pluieRadar ? 'visible' : 'none' },
          paint: { 'raster-opacity': 0.85, 'raster-fade-duration': 0, 'raster-resampling': 'nearest' },
        }, dessous);
      }
      // Les estimations un peu plus pâles que les relevés.
      this.map.setPaintProperty('pluie-radar-layer', 'raster-opacity', image.estimation ? 0.6 : 0.85);
      // La trajectoire passée s'arrête à l'heure de l'image montrée.
      const filtre = image.estimation ? null : ['<=', ['get', 'instant'], image.instant];
      for (const id of ['orages-trajectoires-layer', 'orages-trajectoire-points-layer']) {
        if (this.map.getLayer(id)) this.map.setFilter(id, filtre as maplibregl.FilterSpecification | null);
      }
      this.appliquerCalquesDuPas();
    });
  }

  // ── Frise de temps unique (frise-temps.ts, 20/11/2026) ──────────────────────────────────
  // À gauche les relevés du radar, puis NOS ESTIMATIONS, puis la PRÉVISION de Météo-France ;
  // les calques suivent le pas choisi tout seuls.
  /** Instant choisi sur la frise ; null : la frise suit « maintenant ». */
  instantFrise: number | null = null;
  lectureFrise = false;
  private minuterieFrise: ReturnType<typeof setInterval> | null = null;
  private memoFrise: { cle: string; frise: PasFrise[] } | null = null;

  get frise(): PasFrise[] {
    const radar = this.layerVisibility.pluieRadar ? this.boucleRadar : [];
    const echeances = this.echeancesPrevision;
    const cle = `${radar.length}|${radar[0]?.url}|${radar[radar.length - 1]?.url}|${echeances.join(',')}`;
    if (this.memoFrise?.cle !== cle) this.memoFrise = { cle, frise: construireFrise(radar, echeances) };
    return this.memoFrise.frise;
  }

  get indiceMaintenantFrise(): number { return rangMaintenant(this.frise); }

  get indiceFrise(): number {
    const frise = this.frise;
    if (!frise.length) return 0;
    return this.instantFrise === null ? this.indiceMaintenantFrise : rangDeLInstant(frise, this.instantFrise);
  }

  get pasFrise(): PasFrise | null { return this.frise[this.indiceFrise] ?? null; }

  get ecartFrise(): string {
    const pas = this.pasFrise;
    return pas ? ecartLisible(pas.instant) : '';
  }

  /** Les zones de la frise, en pourcentage de sa longueur : fin des relevés (« maintenant »),
   * fin de nos estimations ; et lesquelles existent, pour n'étiqueter que celles-là. */
  get zonesFrise(): { finReleves: number; finEstimations: number; releves: boolean; estimations: boolean; previsions: boolean } {
    const frise = this.frise;
    const dernier = (nature: string) => frise.reduce((rang, p, i) => (p.nature === nature ? i : rang), -1);
    const part = (rang: number) => (frise.length > 1 ? Math.max(0, rang) / (frise.length - 1) * 100 : 0);
    const releve = dernier('releve');
    const estimation = dernier('estimation');
    return {
      finReleves: part(releve),
      finEstimations: part(Math.max(releve, estimation)),
      releves: releve >= 0, estimations: estimation >= 0, previsions: frise.some(p => p.nature === 'prevision'),
    };
  }

  choisirPas(indice: number): void {
    const frise = this.frise;
    if (!frise.length) return;
    const rang = Math.max(0, Math.min(frise.length - 1, +indice));
    this.instantFrise = rang === this.indiceMaintenantFrise ? null : frise[rang].instant;
    this.appliquerPas();
  }

  revenirMaintenantFrise(): void {
    if (this.lectureFrise) this.basculerLectureFrise();
    this.instantFrise = null;
    this.appliquerPas();
  }

  basculerLectureFrise(): void {
    this.lectureFrise = !this.lectureFrise;
    if (this.minuterieFrise) { clearInterval(this.minuterieFrise); this.minuterieFrise = null; }
    if (!this.lectureFrise) return;
    this.minuterieFrise = setInterval(() => {
      const frise = this.frise;
      if (frise.length < 2) return;
      this.instantFrise = frise[(this.indiceFrise + 1) % frise.length].instant;
      this.appliquerPas();
    }, 700);
  }

  /** Pose ce que le pas choisi demande : l'image du radar (relevé ou estimation), l'échéance de
   * prévision, le vent ; puis montre ou masque chaque calque. */
  private appliquerPas(): void {
    const pas = this.pasFrise;
    if (!pas) { this.afficherPrevisions(); return; }
    if (pas.radar !== null && this.boucleRadar[pas.radar]) {
      this.indiceBoucle = pas.radar;
      this.afficherImageBoucle();
    }
    if (pas.prevision) {
      this.echeanceChoisie = pas.prevision;
      this.afficherPrevisions();
    } else {
      this.afficherVent();
    }
    this.appliquerCalquesDuPas();
  }

  /** La bascule automatique : le passé au radar, la première heure à nos estimations (avec les
   * rafales et la neige prévues), au-delà la prévision de Météo-France. Un calque masqué l'est
   * par son opacité : sa case reste cochée. */
  private appliquerCalquesDuPas(): void {
    this.appliquerVentMesure();
    if (!this.frise.length) return;
    const pas = this.pasFrise;
    const calques = calquesDuPas(pas);
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const opacites: [string, number][] = [
        ['pluie-radar-layer', calques.radar ? (pas?.nature === 'estimation' ? 0.6 : 0.85) : 0],
        ['pluie-layer', calques.pluie ? 0.7 : 0],
        ['rafales-layer', calques.autresPrevisions ? 0.8 : 0],
        ['hiver-layer', calques.autresPrevisions ? 0.85 : 0],
      ];
      for (const [id, opacite] of opacites) {
        if (this.map.getLayer(id)) this.map.setPaintProperty(id, 'raster-opacity', opacite);
      }
    });
  }

  // ── Cellules orageuses : position, trajectoires, noyaux, signatures, estimations ────────
  private cellulesOrages: CelluleOrage[] = [];
  private celluleSelectionnee: string | null = null;
  private calquesOragesPoses = false;

  /** Calques des cellules, de bas en haut, et leur nature. */
  private static readonly CALQUES_ESTIMATIONS = [
    'orages-cones-layer', 'orages-couloirs-layer', 'orages-fantomes-layer', 'orages-fantomes-contour-layer',
    'orages-estimees-layer', 'orages-communes-estimees-layer', 'orages-reperes-layer',
  ];
  private static readonly CALQUES_RELEVES = [
    'orages-layer', 'orages-trajectoires-layer', 'orages-trajectoire-points-layer', 'orages-communes-layer',
    'orages-communes-etiquettes-layer', 'orages-noyaux-layer', 'orages-signatures-layer', 'orages-centres-layer',
  ];

  private dessinerCellules(cellules: CelluleOrage[]): void {
    this.cellulesOrages = cellules;
    if (this.celluleSelectionnee && !cellules.some(c => c.identifiant === this.celluleSelectionnee)) {
      this.celluleSelectionnee = null;
    }
    // L'orage d'une alerte ouverte, s'il est encore suivi : choisi, avec sa trajectoire actuelle.
    if (this.celluleAChoisir) {
      const voulue = this.celluleAChoisir;
      this.celluleAChoisir = null;
      if (cellules.some(c => c.identifiant === voulue)) this.runWhenMapReady(() => this.choisirCellule(voulue));
    }
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const traj = dessinOrages.trajectoires(cellules);
      const estimees = dessinOrages.trajectoiresEstimees(cellules);
      const donnees: Record<string, FeatureCollection<Geometry>> = {
        'orages-cones': dessinOrages.cones(cellules),
        'orages-couloirs': { type: 'FeatureCollection', features: cellules.filter(c => c.couloir).map(c => ({
          type: 'Feature', geometry: c.couloir as Geometry, properties: { identifiant: c.identifiant } })) },
        'orages-fantomes': dessinOrages.fantomes(cellules),
        'orages': { type: 'FeatureCollection', features: cellules.map(c => ({
          type: 'Feature', geometry: c.contour as Geometry,
          properties: { identifiant: c.identifiant, intensite: c.releves.intensite_max_mmh, infobulle: this.infobulleOrage(c) } })) },
        'orages-trajectoires': traj.segments,
        'orages-estimees': estimees.lignes,
        'orages-trajectoire-points': traj.points,
        'orages-communes': dessinOrages.communes(cellules),
        'orages-noyaux': dessinOrages.noyaux(cellules),
        'orages-reperes': estimees.reperes,
        'orages-signatures': dessinOrages.signatures(cellules),
        'orages-centres': (() => {
          const fc = dessinOrages.centres(cellules);
          fc.features.forEach((f, i) => { f.properties = { ...f.properties, infobulle: this.infobulleOrage(cellules[i]) }; });
          return fc;
        })(),
      };
      for (const [id, data] of Object.entries(donnees)) {
        const source = this.map.getSource(id) as maplibregl.GeoJSONSource | undefined;
        if (source) source.setData(data); else this.map.addSource(id, { type: 'geojson', data });
      }
      if (!this.calquesOragesPoses) {
        this.calquesOragesPoses = true;
        this.poserCalquesOrages();
      }
      this.appliquerVisibiliteOrages();
      this.appliquerSelectionOrages();
      this.afficherImageBoucle();
    });
  }

  private poserCalquesOrages(): void {
    const carte = this.map!;
    const premierTexte = carte.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
    const couleur = dessinOrages.COULEUR_INTENSITE as unknown as maplibregl.ExpressionSpecification;
    const halo = { 'text-halo-color': '#ffffff', 'text-halo-width': 1.6 };
    const texte = (taille: number) => ({ 'text-font': ['Noto Sans Regular'], 'text-size': taille, 'text-allow-overlap': false });
    const dessous = (calque: maplibregl.LayerSpecification) => carte.addLayer(calque, premierTexte);
    const dessus = (calque: maplibregl.LayerSpecification) => carte.addLayer(calque);

    // Flèche des centres : une seule image, teintée par la carte (SDF).
    if (!carte.hasImage('orage-fleche') && typeof document !== 'undefined') {
      const toile = document.createElement('canvas');
      toile.width = toile.height = 48;
      const ctx = toile.getContext('2d');
      if (ctx) {
        ctx.fillStyle = '#000';
        ctx.beginPath();
        ctx.moveTo(24, 3); ctx.lineTo(42, 40); ctx.lineTo(24, 31); ctx.lineTo(6, 40); ctx.closePath();
        ctx.fill();
        carte.addImage('orage-fleche', ctx.getImageData(0, 0, 48, 48), { sdf: true });
      }
    }

    // Nos estimations, sous les relevés.
    dessous({ id: 'orages-cones-layer', type: 'fill', source: 'orages-cones',
              paint: { 'fill-color': '#1e40af', 'fill-opacity': 0.08 } } as maplibregl.LayerSpecification);
    dessous({ id: 'orages-couloirs-layer', type: 'line', source: 'orages-couloirs',
              paint: { 'line-color': '#1e40af', 'line-width': 1.2, 'line-dasharray': [2, 2], 'line-opacity': 0.5 } } as maplibregl.LayerSpecification);
    dessous({ id: 'orages-fantomes-layer', type: 'fill', source: 'orages-fantomes',
              paint: { 'fill-color': '#1e40af',
                       'fill-opacity': ['interpolate', ['linear'], ['get', 'minutes'], 15, 0.16, 60, 0.04] } } as maplibregl.LayerSpecification);
    dessous({ id: 'orages-fantomes-contour-layer', type: 'line', source: 'orages-fantomes',
              paint: { 'line-color': '#1e40af', 'line-width': 1, 'line-dasharray': [3, 2],
                       'line-opacity': ['interpolate', ['linear'], ['get', 'minutes'], 15, 0.8, 60, 0.3] } } as maplibregl.LayerSpecification);
    // Les cellules telles que le radar les voit.
    dessous({ id: 'orages-layer', type: 'fill', source: 'orages',
              paint: { 'fill-color': couleur, 'fill-opacity': 0.55, 'fill-outline-color': '#450a0a' } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-trajectoires-layer', type: 'line', source: 'orages-trajectoires',
             layout: { 'line-cap': 'round' },
             paint: { 'line-color': couleur, 'line-width': 4, 'line-opacity': 0.95 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-estimees-layer', type: 'line', source: 'orages-estimees',
             paint: { 'line-color': '#1e40af', 'line-width': 2, 'line-dasharray': [1.5, 1.5], 'line-opacity': 0.9 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-trajectoire-points-layer', type: 'circle', source: 'orages-trajectoire-points',
             paint: { 'circle-radius': 3, 'circle-color': '#ffffff', 'circle-stroke-color': couleur, 'circle-stroke-width': 2 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-communes-estimees-layer', type: 'circle', source: 'orages-communes', filter: ['==', ['get', 'touchee'], false],
             paint: { 'circle-radius': 4, 'circle-color': 'rgba(255,255,255,0.6)', 'circle-stroke-color': '#1e40af', 'circle-stroke-width': 1.5 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-communes-layer', type: 'circle', source: 'orages-communes', filter: ['==', ['get', 'touchee'], true],
             paint: { 'circle-radius': 4, 'circle-color': '#0f172a', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-communes-etiquettes-layer', type: 'symbol', source: 'orages-communes', minzoom: 9,
             layout: { ...texte(11), 'text-field': ['get', 'etiquette'], 'text-offset': [0, 0.9], 'text-anchor': 'top' },
             paint: { ...halo, 'text-color': ['case', ['get', 'touchee'], '#0f172a', '#1e40af'] } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-noyaux-layer', type: 'circle', source: 'orages-noyaux',
             paint: { 'circle-radius': ['step', ['get', 'seuil'], 3, 50, 5, 100, 7], 'circle-color': couleur,
                      'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-reperes-layer', type: 'circle', source: 'orages-reperes',
             paint: { 'circle-radius': 3, 'circle-color': '#1e40af', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-reperes-etiquettes-layer', type: 'symbol', source: 'orages-reperes',
             layout: { ...texte(11), 'text-field': ['get', 'etiquette'], 'text-offset': [0.8, 0], 'text-anchor': 'left' },
             paint: { ...halo, 'text-color': '#1e40af' } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-trajectoire-heures-layer', type: 'symbol', source: 'orages-trajectoire-points',
             layout: { ...texte(10), 'text-field': ['get', 'etiquette'], 'text-offset': [0, -1], 'text-anchor': 'bottom' },
             paint: { ...halo, 'text-color': '#374151' } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-signatures-layer', type: 'symbol', source: 'orages-signatures',
             layout: { ...texte(12), 'text-field': ['get', 'etiquette'], 'text-allow-overlap': true },
             paint: { 'text-color': ['match', ['get', 'type'], ['rotation', 'debris'], '#991b1b', 'grele', '#6d28d9',
                                     'grele-prevue', '#92400e', '#0f172a'],
                      'text-halo-color': ['match', ['get', 'type'], ['rotation', 'debris'], '#fee2e2', '#ffffff'],
                      'text-halo-width': 2.5 } } as maplibregl.LayerSpecification);
    dessus({ id: 'orages-centres-layer', type: 'symbol', source: 'orages-centres',
             layout: { 'icon-image': 'orage-fleche', 'icon-rotate': ['get', 'cap'], 'icon-rotation-alignment': 'map',
                       'icon-allow-overlap': true, 'icon-ignore-placement': true,
                       // Plus grosse quand elle va vite ; un rond sans flèche quand elle ne bouge pas.
                       'icon-size': ['case', ['get', 'mobile'], ['interpolate', ['linear'], ['get', 'vitesse'], 0, 0.35, 100, 0.75], 0.001],
                       ...texte(12), 'text-field': ['get', 'etiquette'], 'text-offset': [0, 1.6], 'text-anchor': 'top', 'text-optional': true },
             paint: { 'icon-color': ['case', ['get', 'renforcement'], '#b91c1c', '#111827'],
                      'icon-halo-color': '#ffffff', 'icon-halo-width': 2, ...halo, 'text-color': '#111827' } } as maplibregl.LayerSpecification);

    // Choisir une cellule : clic sur son contour ou son centre ; ailleurs, on la relâche.
    for (const id of ['orages-layer', 'orages-centres-layer']) {
      carte.on('click', id, (e) => {
        const proprietes = e.features?.[0]?.properties ?? {};
        if (!proprietes['identifiant']) return;
        this.choisirCellule(proprietes['identifiant'] as string);
        new maplibregl.Popup().setLngLat(e.lngLat).setHTML(proprietes['infobulle'] || '').addTo(carte);
      });
      carte.on('mouseenter', id, () => { carte.getCanvas().style.cursor = 'pointer'; });
      carte.on('mouseleave', id, () => { carte.getCanvas().style.cursor = ''; });
    }
    carte.on('click', (e) => {
      const calques = ['orages-layer', 'orages-centres-layer'].filter(id => carte.getLayer(id));
      if (this.celluleSelectionnee && !carte.queryRenderedFeatures(e.point, { layers: calques }).length) {
        this.choisirCellule(null);
      }
    });
  }

  private appliquerVisibiliteOrages(): void {
    if (!this.map || !this.calquesOragesPoses) return;
    const releves = this.layerVisibility.orages;
    const estimations = releves && this.layerVisibility.oragesEstimations;
    for (const id of MapComponent.CALQUES_RELEVES.concat('orages-trajectoire-heures-layer')) this.applyLayerVisibility(id, releves);
    for (const id of MapComponent.CALQUES_ESTIMATIONS.concat('orages-reperes-etiquettes-layer')) this.applyLayerVisibility(id, estimations);
  }

  /** Met une cellule en avant (sa trajectoire, ses estimations, ses communes), estompe les autres.
   * `centrer` : la carte va la chercher (liste de la carte météo). */
  choisirCellule(identifiant: string | null, centrer = false): void {
    const change = identifiant !== this.celluleSelectionnee;
    this.celluleSelectionnee = identifiant;
    this.appliquerSelectionOrages();
    if (centrer && identifiant) {
      const cellule = this.cellulesOrages.find(c => c.identifiant === identifiant);
      if (cellule) {
        const [lon, lat] = dessinOrages.centreCellule(cellule);
        this.centrerSur(lon, lat, 9);
      }
    }
    if (change) this.celluleChoisie.emit(identifiant);
  }

  private appliquerSelectionOrages(): void {
    if (!this.map || !this.calquesOragesPoses) return;
    const sel = this.celluleSelectionnee;
    const opacites: [string, string, number | unknown[], number][] = [
      ['orages-layer', 'fill-opacity', 0.55, 0.12],
      ['orages-cones-layer', 'fill-opacity', 0.08, 0.015],
      ['orages-couloirs-layer', 'line-opacity', 0.5, 0.08],
      ['orages-fantomes-layer', 'fill-opacity', ['interpolate', ['linear'], ['get', 'minutes'], 15, 0.16, 60, 0.04], 0.015],
      ['orages-fantomes-contour-layer', 'line-opacity', ['interpolate', ['linear'], ['get', 'minutes'], 15, 0.8, 60, 0.3], 0.06],
      ['orages-trajectoires-layer', 'line-opacity', 0.95, 0.15],
      ['orages-estimees-layer', 'line-opacity', 0.9, 0.1],
      ['orages-trajectoire-points-layer', 'circle-opacity', 1, 0.1],
      ['orages-trajectoire-points-layer', 'circle-stroke-opacity', 1, 0.1],
      ['orages-communes-layer', 'circle-opacity', 1, 0.1],
      ['orages-communes-estimees-layer', 'circle-stroke-opacity', 1, 0.1],
      ['orages-noyaux-layer', 'circle-opacity', 1, 0.1],
      ['orages-reperes-layer', 'circle-opacity', 1, 0.1],
      ['orages-reperes-etiquettes-layer', 'text-opacity', 1, 0],
      ['orages-trajectoire-heures-layer', 'text-opacity', 1, 0],
      ['orages-signatures-layer', 'text-opacity', 1, 0.2],
      ['orages-centres-layer', 'icon-opacity', 1, 0.3],
      ['orages-centres-layer', 'text-opacity', 1, 0.2],
    ];
    for (const [id, propriete, normale, estompee] of opacites) {
      if (this.map.getLayer(id)) {
        this.map.setPaintProperty(id, propriete, dessinOrages.selonSelection(sel, normale, estompee));
      }
    }
    // Les noms des communes : ceux de la cellule choisie, à toute échelle ; sinon tous, de près.
    if (this.map.getLayer('orages-communes-etiquettes-layer')) {
      this.map.setFilter('orages-communes-etiquettes-layer', sel ? ['==', ['get', 'identifiant'], sel] : null);
      this.map.setLayerZoomRange('orages-communes-etiquettes-layer', sel ? 0 : 9, 24);
    }
  }

  /** Centre la carte sur un point (liste de la carte météo). */
  centrerSur(longitude: number, latitude: number, zoom = 9): void {
    this.map?.flyTo({ center: [longitude, latitude], zoom: Math.max(this.map.getZoom(), zoom) });
  }

  oragesHeureImage: string | null = null;
  eclairsDerniereDonnee: string | null = null;
  oragesPerime = false;
  private rafraichissementOrages: ReturnType<typeof setInterval> | null = null;

  /** Infobulle d'une cellule : les trois natures d'information, sans les mélanger. */
  private infobulleOrage(c: CelluleOrage): string {
    const r = c.releves, e = c.estimations, p = c.prevision_meteo_france;
    let html = `<strong>${this.echapper(r.libelle)}</strong>`
      + `<br><small>Selon les relevés</small><br>jusqu'à ${Math.round(r.intensite_max_mmh)} mm/h sur ${Math.round(r.surface_km2)} km²`;
    if (r.rafale_mesuree) {
      html += `<br>rafale mesurée ${r.rafale_mesuree.kmh} km/h (${this.echapper(r.rafale_mesuree.station)})`;
    }
    if (r.suivi?.evolution === 'renforcement') {
      html += `<br><strong>en renforcement</strong> (suivie depuis ${r.suivi.suivie_depuis_min} min)`;
    }
    if (r.suivi?.fusion) {
      html += '<br>fusion de cellules dans l\'heure';
    }
    if (r.doppler?.rotation) {
      html += `<br><strong>Rotation détectée</strong> (radar de ${this.echapper(r.doppler.rotation.radar)})`;
    }
    if (r.doppler?.polarimetrie?.debris) {
      html += `<br><strong>Signature de débris</strong> : tornade au sol probable`;
    }
    if (r.doppler?.polarimetrie?.grele) {
      html += `<br>grêle détectée par la double polarisation`;
    } else if (r.doppler?.grele?.probable) {
      html += `<br>grêle probable selon le radar`;
    }
    if (r.doppler?.divergence) {
      html += `<br>divergence forte près du sol`;
    }
    if (e.vitesse_kmh != null) {
      html += `<br><small>Nos estimations (qui ne sont pas des prévisions)</small><br>vers ${this.echapper(e.vers)}, ~${e.vitesse_kmh} km/h`;
      if (e.ligne_de_grain) html += '<br>forme de ligne de grain';
    }
    if (p.grele || p.rafale_kmh || p.grele_niveau) {
      html += '<br><small>Selon la prévision Météo-France</small><br>'
        + [p.grele ? 'grêle prévue' : '', p.grele_niveau ? `diagnostic : ${this.echapper(p.grele_niveau)}` : '',
           p.rafale_kmh ? `rafales ${p.rafale_kmh} km/h et plus` : ''].filter(Boolean).join(', ');
    }
    return html;
  }

  private afficherTracesVeille(sourceId: string, type: 'line' | 'fill', data: FeatureCollection<Geometry>,
                               paint: any, visible: boolean): void {
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const layerId = `${sourceId}-layer`;
      const existante = this.map.getSource(sourceId) as maplibregl.GeoJSONSource | undefined;
      if (existante) {
        existante.setData(data);
        return;
      }
      this.map.addSource(sourceId, { type: 'geojson', data });
      const premierTexte = this.map.getStyle().layers?.find(calque => calque.type === 'symbol')?.id;
      this.map.addLayer({
        id: layerId, type, source: sourceId,
        layout: { visibility: visible ? 'visible' : 'none' }, paint,
      } as maplibregl.LayerSpecification, premierTexte);
      this.map.on('click', layerId, (e) => {
        if (!e.features || e.features.length === 0) return;
        new maplibregl.Popup().setLngLat(e.lngLat)
          .setHTML((e.features[0].properties || {})['infobulle'] || '').addTo(this.map!);
      });
      this.map.on('mouseenter', layerId, () => { this.map!.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', layerId, () => { this.map!.getCanvas().style.cursor = ''; });
    });
  }

  private afficherCoucheVeille(sourceId: string, data: FeatureCollection<Geometry>,
                               couleur: any, visible: boolean): void {
    this.runWhenMapReady(() => {
      if (!this.map) return;
      const layerId = `${sourceId}-layer`;
      const existante = this.map.getSource(sourceId) as maplibregl.GeoJSONSource | undefined;
      if (existante) {
        existante.setData(data);
        return;
      }
      this.map.addSource(sourceId, { type: 'geojson', data });
      this.map.addLayer({
        id: layerId, type: 'circle', source: sourceId,
        layout: { visibility: visible ? 'visible' : 'none' },
        paint: {
          'circle-color': couleur, 'circle-radius': 6,
          'circle-stroke-width': 2, 'circle-stroke-color': '#fff',
        },
      });
      this.map.on('click', layerId, (e) => {
        if (!e.features || e.features.length === 0) return;
        const coordinates = (e.features[0].geometry as GeoJSON.Point).coordinates.slice() as [number, number];
        new maplibregl.Popup().setLngLat(coordinates)
          .setHTML((e.features[0].properties || {})['infobulle'] || '').addTo(this.map!);
      });
      this.map.on('mouseenter', layerId, () => { this.map!.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', layerId, () => { this.map!.getCanvas().style.cursor = ''; });
    });
  }

  private applyLayerVisibility(layerId: string, visible: boolean): void {
    if (!this.map || !this.map.getLayer(layerId)) return;
    this.map.setLayoutProperty(layerId, 'visibility', visible ? 'visible' : 'none');
  }

  /** Demandes/offres/signalements partagent une source clusterisée : les masquer retire leurs
   * features de la source, sinon les clusters les compteraient encore. */
  private applyClusterVisibility(): void {
    if (!this.map) return;
    const source = this.map.getSource('clusters') as maplibregl.GeoJSONSource | undefined;
    if (!source) return;
    source.setData(this.buildVisibleClusterData());
  }

  private buildVisibleClusterData(): FeatureCollection<Geometry> {
    const parts: any[] = [];
    if (this.layerVisibility.requests && this.requestGeoJSON) parts.push(...this.requestGeoJSON.features);
    if (this.layerVisibility.offers && this.proposalGeoJSON) parts.push(...this.proposalGeoJSON.features);
    if (this.layerVisibility.informations && this.informationsGeoJSON) parts.push(...this.informationsGeoJSON.features);
    return { type: 'FeatureCollection', features: parts };
  }

  /** MapLibre ne rejoue pas 'load' pour un listener ajouté après coup : les données arrivant par
   * API après l'initialisation, on vérifie isStyleLoaded(). */
  private runWhenMapReady(cb: () => void): void {
    // 12/12/2026 : `isStyleLoaded()` repasse à faux tant qu'une source GeoJSON charge encore
    // (points opérationnels, nœuds…). Des données arrivées à ce moment-là attendaient un
    // 'load' déjà passé : demandes, offres et signalements n'apparaissaient jamais (vu en
    // pilotage sur la démo de la vallée du Gier). Une fois 'load' passé, on peut toujours
    // ajouter sources et calques ; avant la création de la carte, on garde le rappel.
    if (!this.map) { this.rappelsCarte.push(cb); return; }
    if (this.carteChargee || this.map.isStyleLoaded()) {
      cb();
    } else {
      this.rappelsCarte.push(cb);
    }
  }
  private carteChargee = false;
  private rappelsCarte: (() => void)[] = [];

  private loadUserLocation(): void {
    // Verify if there's a stored location in the GeolocationService and center the map on it if available
    const storedLocation = this.geolocationService.location$;
    storedLocation.subscribe((location: any) => {
      if (location) {
        // Center the map on the stored location
        this.aRecentre = true;
        this.center = [location.longitude, location.latitude];
        this.zoom = 9;
        
        // If the map is already initialized, fly to the new center and zoom
        if (this.map) {
          this.map.flyTo({
            center: this.center,
            zoom: this.zoom,
            duration: 2000
          });
        }
      }
    });

    // Recentrage sur la position de l'utilisateur SEULEMENT si elle est déjà connue ou déjà
    // autorisée : ouvrir une carte ne doit pas déclencher l'invite de permission. Sur iOS,
    // cette invite surgissait au chargement de la page publique, l'utilisateur la refusait
    // (réaction normale devant une demande qu'il n'a pas sollicitée), et Safari refusait
    // ensuite DÉFINITIVEMENT la géolocalisation pour tout le site — y compris pour un
    // signalement géolocalisé. Voir GeolocationService.positionSansInvite (07/11/2026).
    if (!this.geolocationService.hasPermission()) {
      this.geolocationService.positionSansInvite()
        .then((coords: any) => {
          if (!coords) {
            // Position inconnue et pas d'autorisation déjà accordée : même repli que si le GPS
            // avait échoué, sinon la carte resterait centrée sur la France entière.
            this.centerOnUserPostalCodeIfAvailable();
            return;
          }
          this.aRecentre = true;
          this.center = [coords.longitude, coords.latitude];
          this.zoom = 11;
          
          if (this.map) {
            this.map.flyTo({
              center: this.center,
              zoom: this.zoom,
              duration: 2000
            });
          }
        })
        .catch((error: any) => {
          console.log('Géolocalisation non disponible:', error.message);
          // GPS indisponible : repli sur le code postal du profil, s'il existe.
          this.centerOnUserPostalCodeIfAvailable();
        });
    }
  }

  private centerOnUserPostalCodeIfAvailable(): void {
    const postalCode = this.authService.getCurrentUser()?.postal_code;
    if (!postalCode) return;

    this.geolocationService.getCoordinates(postalCode).subscribe({
      next: (res) => {
        const feature = res?.features?.[0];
        const coordinates = feature?.geometry?.coordinates;
        if (!coordinates) return;

        this.aRecentre = true;
        this.center = [coordinates[0], coordinates[1]];
        this.zoom = 10;
        if (this.map) {
          this.map.flyTo({ center: this.center, zoom: this.zoom, duration: 2000 });
        }
      },
      error: () => {},
    });
  }

  ngAfterViewInit(): void {
    this.initializeMap();
    this.observeContainerResize();
  }

  // Garde le canvas aligné sur .map-container (voir resizeObserver).
  private observeContainerResize(): void {
    if (typeof ResizeObserver === 'undefined') return; // pas de support (SSR/anciens navigateurs) : dégrade sans casser
    this.resizeObserver = new ResizeObserver(() => this.map?.resize());
    this.resizeObserver.observe(this.mapContainer.nativeElement);
  }

  ngOnDestroy(): void {
    if (this.subscription) this.subscription.unsubscribe();
    if (this.resizeObserver) this.resizeObserver.disconnect();
    this.arreterAnimationPrevision();
    if (this.rafraichissementPrevision) clearInterval(this.rafraichissementPrevision);
    if (this.minuterieAlertes) clearInterval(this.minuterieAlertes);
    this.animationVent?.arreter();
    if (this.rafraichissementVent) clearInterval(this.rafraichissementVent);
    if (this.rafraichissementOrages) clearInterval(this.rafraichissementOrages);
    if (this.suiviCumuls) clearInterval(this.suiviCumuls);
    if (this.minuterieBoucle) clearInterval(this.minuterieBoucle);
    this.lecturePluie?.unsubscribe();
    if (this.minuterieFrise) clearInterval(this.minuterieFrise);
    if (this.map) this.map.remove();
  }

  /** Vrai dès que la carte a été centrée sur la personne (GPS ou code postal du profil). */
  private aRecentre = false;

  /** Dernier repli, pour un compte institutionnel : s'ouvrir sur la crise en cours.
   *
   * Sur le poste fixe d'une mairie il n'y a ni GPS ni code postal au profil : la carte restait
   * sur l'Europe entière, la crise réduite à un point (vu le 18/11/2026). Ne prend jamais le
   * pas sur une position connue, et ne s'applique pas à la carte publique. */
  private centrerSurLaCriseEnCours(): void {
    if (this.aRecentre || !this.authService.isInstitutionalEffective?.()) return;
    const crise = this.crises.find(c => c.is_open !== false && c.latitude != null && c.longitude != null);
    if (!crise) return;
    this.center = [crise.longitude as number, crise.latitude as number];
    this.zoom = 11;
    this.map?.flyTo({ center: this.center, zoom: this.zoom, duration: 1500 });
  }

  loadCrises() {
    this.subscription = this.crisisService.getAll().subscribe({
      next: (crises) => {
        this.crises = crises;
        if (this.map) {
          this.addCrisisMarkers();
        }
        this.centrerSurLaCriseEnCours();
      },
      error: (error) => console.error('Erreur API:', error)
    });
  }

  jsonToGeoJSON(data: any[], jitter: boolean = false): FeatureCollection<Geometry> { // Convert requests/offers/informations data to GeoJSON format for MapLibre
    return {
      type: 'FeatureCollection',
      features: data
        .filter(d => d.latitude && d.longitude)
        .map(d => {
          let longitude = Number(d.longitude);
          let latitude = Number(d.latitude);
          if (jitter) { // Bruit aléatoire : empêche l'identification d'une position exacte.
            longitude += (Math.random() - 0.5) * 0.01;
            latitude += (Math.random() - 0.5) * 0.01;
          }
          return {
            type: 'Feature' as const,
            geometry: {
              type: 'Point' as const,
              coordinates: [longitude, latitude]
            },
            properties: {
              ...d
            }
          };
        })
    };
  }

  loadHelpData() {
    this.subscription = forkJoin({
      // Visiteur non connecté : ni demandes ni offres (voir `visiteur`).
      requests: this.visiteur ? of([] as Request[]) : this.requestService.getAll(),
      // L'annuaire de bénévoles n'est pas affiché sur la carte de crise.
      proposals: this.visiteur ? of([] as Offer[]) : this.offerService.getAll({ exclude_type: 'Bénévolat' }),
      informations: this.informationService.getAll()
    }).subscribe({
      next: ({ requests, proposals, informations }) => {
        this.requests = requests;
        this.offers = proposals;
        this.informations = informations;

        const jitter = !this.isInstitutional;
        this.requestGeoJSON = this.jsonToGeoJSON(requests, jitter);
        this.proposalGeoJSON = this.jsonToGeoJSON(proposals, jitter);
        this.informationsGeoJSON = this.jsonToGeoJSON(informations, jitter);

        this.runWhenMapReady(() => this.addSourceAndLayers());

        // Calque institutionnel : offres de secourisme/soins, filtrées dans les offres déjà chargées.
        if (this.isInstitutional) {
          const personnel = proposals.filter((o: any) =>
            o.diplome_secourisme === true || o.offer_type_nom === OFFER_TYPE_SOINS
          );
          this.personnelSecourismeGeoJSON = this.jsonToGeoJSON(personnel);
          this.runWhenMapReady(() => this.addOrUpdatePersonnelSecourismeLayer());
        }
      },
      error: (err) => console.error('Erreur API:', err)
    });
  }

  /** Annuaire de bénévoles scopé au secteur de l'institution (OfferService.vueSecteur), séparé
   * de loadHelpData. Masqué par défaut. */
  /** Erreur affichée en infobulle du calque (souvent : institution absente ou sans commune). */
  benevolesPompiersError: string | null = null;
  // Chargé une seule fois, à la première activation du calque.
  private benevolesPompiersCharges = false;

  loadBenevolesPompiers(): void {
    this.offerService.vueSecteur().subscribe({
      next: (benevoles) => {
        this.benevolesPompiersError = null;
        this.benevolesPompiersGeoJSON = this.jsonToGeoJSON(benevoles);
        this.runWhenMapReady(() => this.addOrUpdateBenevolesPompiersLayer());
      },
      error: (err) => {
        // 400 le plus courant : institution de l'utilisateur vide, ou sans commune renseignée.
        this.benevolesPompiersError = err?.error?.error || "Annuaire indisponible pour ce compte.";
        console.warn('Bénévoles pompiers indisponibles :', this.benevolesPompiersError);
      },
    });
  }

  loadTeamPositions(): void {
    this.positionEquipeService.getAll().subscribe({
      next: (positions) => {
        this.teamPositionsGeoJSON = {
          type: 'FeatureCollection',
          features: positions
            .filter(p => p.latitude != null && p.longitude != null)
            .map(p => ({
              type: 'Feature',
              geometry: { type: 'Point', coordinates: [Number(p.longitude), Number(p.latitude)] },
              properties: {
                utilisateur_nom: p.utilisateur_nom,
                team_noms: (p.team_noms || []).join(', ') || 'Aucune équipe',
                horodatage: p.horodatage,
                // Au poste de commandement : une autre couleur que l'équipe restée sur le terrain.
                au_pc: !!(p as { au_pc?: boolean }).au_pc,
              }
            }))
        };
        this.runWhenMapReady(() => this.addOrUpdateTeamPositionsLayer());
      },
      error: (err) => console.error('Erreur chargement positions équipes:', err)
    });
  }

  /** Les équipes engagées, y compris sans téléphone localisé : centre tenu, pose à la main,
   * intervention en cours (31/12/2026, core/sitac.py). */
  private chargerMoyensEngages(): void {
    this.sitacService.moyens().subscribe({
      next: moyens => {
        this.moyensEngages = moyens;
        this.runWhenMapReady(() => {
          const nouvelle = !this.map!.getSource('sitac-moyens');
          poserSurLaCarte(this.map!, { type: 'FeatureCollection', features: moyensEnCarte(moyens) }, 'sitac-moyens');
          if (!nouvelle) return;
          this.applyLayerVisibility('sitac-moyens-symboles', this.layerVisibility.moyens);
          this.applyLayerVisibility('sitac-moyens-etiquettes', this.layerVisibility.moyens);
          this.map!.on('click', 'sitac-moyens-symboles', e => {
            const m = this.moyensEngages.find(x => x.id === e.features?.[0]?.properties?.['id']);
            if (m) new maplibregl.Popup().setLngLat(e.lngLat).setDOMContent(this.bulleMoyen(m)).addTo(this.map!);
          });
        });
      },
      error: err => console.error('Erreur chargement moyens engagés:', err),
    });
  }
  private readonly sitacService = inject(SitacService);
  private moyensEngages: MoyenEngage[] = [];

  private bulleMoyen(m: MoyenEngage): HTMLElement {
    const bulle = document.createElement('div');
    const lignes = [m.nom, `${m.institution} · ${m.effectif} personne(s)`, m.vehicules.join(', '), m.mission, m.crise ?? '',
      `Position : ${m.source_libelle}${m.horodatage ? ', ' + new Date(m.horodatage).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : ''}`];
    lignes.filter(Boolean).forEach((texte, i) => {
      const l = document.createElement(i ? 'div' : 'strong');
      l.textContent = texte;
      bulle.appendChild(l);
    });
    return bulle;
  }

  private addOrUpdateTeamPositionsLayer(): void {
    if (!this.map || !this.teamPositionsGeoJSON) return;

    const existingSource = this.map.getSource('team-positions') as maplibregl.GeoJSONSource | undefined;
    if (existingSource) {
      existingSource.setData(this.teamPositionsGeoJSON);
      return;
    }

    this.map.addSource('team-positions', { type: 'geojson', data: this.teamPositionsGeoJSON });

    const visibility = this.layerVisibility.positions ? 'visible' : 'none';

    this.map.addLayer({
      id: 'team-positions-layer',
      type: 'circle',
      source: 'team-positions',
      layout: { visibility },
      paint: {
        'circle-color': ['case', ['get', 'au_pc'], '#0f766e', '#9c27b0'],
        'circle-radius': 7,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff'
      }
    });

    this.map.addLayer({
      id: 'team-positions-label',
      type: 'symbol',
      source: 'team-positions',
      layout: {
        visibility,
        'text-field': ['get', 'utilisateur_nom'],
        'text-size': 11,
        'text-offset': [0, 1.2],
        'text-anchor': 'top'
      },
      paint: {
        'text-color': '#4a148c',
        'text-halo-color': '#fff',
        'text-halo-width': 1
      }
    });

    this.map.on('click', 'team-positions-layer', (e) => { // Popup avec le nom, l'équipe et la fraîcheur de la position
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const nom = e.features[0].properties?.['utilisateur_nom'] || 'Inconnu';
      const equipes = e.features[0].properties?.['team_noms'] || 'Aucune équipe';
      const horodatage = e.features[0].properties?.['horodatage'];
      const dateTxt = horodatage ? new Date(horodatage).toLocaleString('fr-FR') : 'inconnue';

      new maplibregl.Popup()
        .setLngLat(coordinates)
        .setHTML(html`<strong>${nom}</strong><br>Équipe(s) : ${equipes}<br>Dernière position connue : ${dateTxt}`.toString())
        .addTo(this.map!);
    });

    this.map.on('mouseenter', 'team-positions-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', 'team-positions-layer', () => { this.map!.getCanvas().style.cursor = ''; });
  }

  /** Nœuds personnels MeshCore : seulement pendant une mission EN_COURS de l'équipe du porteur
   * (règle appliquée côté serveur, positions_en_mission). */
  loadNoeudsMeshCore(): void {
    this.noeudMeshUtilisateurService.positionsEnMission().subscribe({
      next: (positions) => {
        this.noeudsMeshCoreGeoJSON = {
          type: 'FeatureCollection',
          features: positions.map(p => ({
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [Number(p.longitude), Number(p.latitude)] },
            properties: {
              nom: p.utilisateur_nom || p.nom_noeud,
              batterie: this.libelleBatterie(p.tension_batterie_v, p.niveau_batterie_pct),
            },
          })),
        };
        this.runWhenMapReady(() => this.addOrUpdateNoeudsMeshCoreLayer());
      },
      error: (err) => console.error('Erreur chargement nœuds MeshCore:', err),
    });
  }

  /** Télémétrie batterie pour la popup ; chaîne vide si inconnue. */
  private libelleBatterie(tensionV: number | null, niveauPct: number | null): string {
    const morceaux: string[] = [];
    if (niveauPct != null) morceaux.push(`${niveauPct}%`);
    if (tensionV != null) morceaux.push(`${tensionV.toFixed(2)} V`);
    return morceaux.join(' · ');
  }

  private addOrUpdateNoeudsMeshCoreLayer(): void {
    if (!this.map || !this.noeudsMeshCoreGeoJSON) return;

    const existingSource = this.map.getSource('noeuds-meshcore') as maplibregl.GeoJSONSource | undefined;
    if (existingSource) {
      existingSource.setData(this.noeudsMeshCoreGeoJSON);
      return;
    }

    this.map.addSource('noeuds-meshcore', { type: 'geojson', data: this.noeudsMeshCoreGeoJSON });

    const visibility = this.layerVisibility.noeudsMeshCore ? 'visible' : 'none';

    this.map.addLayer({
      id: 'noeuds-meshcore-layer',
      type: 'circle',
      source: 'noeuds-meshcore',
      layout: { visibility },
      paint: {
        'circle-color': '#16a34a',
        'circle-radius': 6,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff',
      },
    });

    this.map.addLayer({
      id: 'noeuds-meshcore-label',
      type: 'symbol',
      source: 'noeuds-meshcore',
      layout: {
        visibility,
        'text-field': ['get', 'nom'],
        'text-size': 11,
        'text-offset': [0, 1.2],
        'text-anchor': 'top',
      },
      paint: { 'text-color': '#15803d', 'text-halo-color': '#fff', 'text-halo-width': 1 },
    });

    this.map.on('click', 'noeuds-meshcore-layer', (e) => {
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const nom = e.features[0].properties?.['nom'] || 'Nœud';
      const batterie = e.features[0].properties?.['batterie'];
      new maplibregl.Popup().setLngLat(coordinates).setHTML(
        html`<strong>${nom}</strong><br>Nœud MeshCore personnel${batterie ? html`<br>Batterie : ${batterie}` : ''}`.toString()
      ).addTo(this.map!);
    });
    this.map.on('mouseenter', 'noeuds-meshcore-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', 'noeuds-meshcore-layer', () => { this.map!.getCanvas().style.cursor = ''; });
  }

  /** Nœuds personnels Meshtastic : même règle que loadNoeudsMeshCore, en bleu. */
  loadNoeudsMeshtastic(): void {
    this.noeudUtilisateurMeshtasticService.positionsEnMission().subscribe({
      next: (positions) => {
        this.noeudsMeshtasticGeoJSON = {
          type: 'FeatureCollection',
          features: positions.map(p => ({
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [Number(p.longitude), Number(p.latitude)] },
            properties: { nom: p.utilisateur_nom || p.nom_noeud },
          })),
        };
        this.runWhenMapReady(() => this.addOrUpdateNoeudsMeshtasticLayer());
      },
      error: (err) => console.error('Erreur chargement nœuds Meshtastic:', err),
    });
  }

  private addOrUpdateNoeudsMeshtasticLayer(): void {
    if (!this.map || !this.noeudsMeshtasticGeoJSON) return;

    const existingSource = this.map.getSource('noeuds-meshtastic') as maplibregl.GeoJSONSource | undefined;
    if (existingSource) {
      existingSource.setData(this.noeudsMeshtasticGeoJSON);
      return;
    }

    this.map.addSource('noeuds-meshtastic', { type: 'geojson', data: this.noeudsMeshtasticGeoJSON });

    const visibility = this.layerVisibility.noeudsMeshtastic ? 'visible' : 'none';

    this.map.addLayer({
      id: 'noeuds-meshtastic-layer',
      type: 'circle',
      source: 'noeuds-meshtastic',
      layout: { visibility },
      paint: {
        'circle-color': '#2563eb',
        'circle-radius': 6,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff',
      },
    });

    this.map.addLayer({
      id: 'noeuds-meshtastic-label',
      type: 'symbol',
      source: 'noeuds-meshtastic',
      layout: {
        visibility,
        'text-field': ['get', 'nom'],
        'text-size': 11,
        'text-offset': [0, 1.2],
        'text-anchor': 'top',
      },
      paint: { 'text-color': '#1d4ed8', 'text-halo-color': '#fff', 'text-halo-width': 1 },
    });

    this.map.on('click', 'noeuds-meshtastic-layer', (e) => {
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const nom = e.features[0].properties?.['nom'] || 'Nœud';
      new maplibregl.Popup().setLngLat(coordinates).setHTML(html`<strong>${nom}</strong><br>Nœud Meshtastic personnel`.toString()).addTo(this.map!);
    });
    this.map.on('mouseenter', 'noeuds-meshtastic-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', 'noeuds-meshtastic-layer', () => { this.map!.getCanvas().style.cursor = ''; });
  }

  private addOrUpdatePersonnelSecourismeLayer(): void {
    if (!this.map || !this.personnelSecourismeGeoJSON) return;

    const existingSource = this.map.getSource('personnel-secourisme') as maplibregl.GeoJSONSource | undefined;
    if (existingSource) {
      existingSource.setData(this.personnelSecourismeGeoJSON);
      return;
    }

    this.map.addSource('personnel-secourisme', { type: 'geojson', data: this.personnelSecourismeGeoJSON });

    this.map.addLayer({
      id: 'personnel-secourisme-layer',
      type: 'circle',
      source: 'personnel-secourisme',
      layout: { visibility: this.layerVisibility.personnelSecourisme ? 'visible' : 'none' },
      paint: {
        'circle-color': '#f59e0b',
        'circle-radius': 6,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff'
      }
    });

    this.map.on('click', 'personnel-secourisme-layer', (e) => {
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const props = e.features[0].properties || {};
      const nom = `${props['first_name_offer'] || ''} ${props['last_name_offer'] || ''}`.trim() || 'Inconnu';
      const type = props['offer_type_nom'] || (props['diplome_secourisme'] ? 'Diplôme de secourisme' : '');

      new maplibregl.Popup()
        .setLngLat(coordinates)
        .setHTML(html`<strong>${nom}</strong><br>${type}`.toString())
        .addTo(this.map!);
    });

    this.map.on('mouseenter', 'personnel-secourisme-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', 'personnel-secourisme-layer', () => { this.map!.getCanvas().style.cursor = ''; });
  }

  private addOrUpdateBenevolesPompiersLayer(): void {
    if (!this.map || !this.benevolesPompiersGeoJSON) return;

    const existingSource = this.map.getSource('benevoles-pompiers') as maplibregl.GeoJSONSource | undefined;
    if (existingSource) {
      existingSource.setData(this.benevolesPompiersGeoJSON);
      return;
    }

    this.map.addSource('benevoles-pompiers', { type: 'geojson', data: this.benevolesPompiersGeoJSON });

    this.map.addLayer({
      id: 'benevoles-pompiers-layer',
      type: 'circle',
      source: 'benevoles-pompiers',
      layout: { visibility: this.layerVisibility.benevolesPompiers ? 'visible' : 'none' },
      paint: {
        'circle-color': '#7c3aed',
        'circle-radius': 5,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff'
      }
    });

    this.map.on('click', 'benevoles-pompiers-layer', (e) => {
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const props = e.features[0].properties || {};
      const nom = `${props['first_name_offer'] || ''} ${props['last_name_offer'] || ''}`.trim() || 'Inconnu';
      // MapLibre sérialise les propriétés tableau/objet en JSON string dans une source GeoJSON.
      const raw = props['competences_libelles'];
      let competences = '';
      if (Array.isArray(raw)) {
        competences = raw.join(', ');
      } else if (typeof raw === 'string') {
        try { competences = JSON.parse(raw).join(', '); } catch { competences = raw; }
      }

      new maplibregl.Popup()
        .setLngLat(coordinates)
        .setHTML(html`<strong>${nom}</strong><br>Ancien sapeur-pompier bénévole${competences ? html`<br>${competences}` : ''}`.toString())
        .addTo(this.map!);
    });

    this.map.on('mouseenter', 'benevoles-pompiers-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', 'benevoles-pompiers-layer', () => { this.map!.getCanvas().style.cursor = ''; });
  }

  /** Tous les points opérationnels : institutionnels seulement. */
  loadCentres(): void {
    this.pointOperationnelService.getAll().subscribe({
      next: (points) => {
        const withLocation = points.filter(p => p.latitude != null && p.longitude != null);
        this.centresTousGeoJSON = this.jsonToGeoJSON(withLocation);
        this.runWhenMapReady(() => this.addOrUpdateSimpleCircleLayer(
          'centres-tous', 'centres-tous-layer', this.centresTousGeoJSON, '#6366f1', this.layerVisibility.centresTous,
        ));
      },
      error: (err) => console.error('Erreur chargement centres:', err)
    });
  }

  /** Centres d'accueil et postes de secours : publics (carte_publique). */
  loadCentresPublics(): void {
    this.pointOperationnelService.getCartePublique().subscribe({
      next: (points: CentreAccueilPublic[]) => {
        const withLocation = points.filter(p => p.latitude != null && p.longitude != null);
        this.centresHebergementGeoJSON = this.jsonToGeoJSON(
          withLocation.filter(p => p.type_code === POINT_TYPE_HEBERGEMENT)
        );
        this.postesSecoursGeoJSON = this.jsonToGeoJSON(
          withLocation.filter(p => p.type_code === POINT_TYPE_SECOURS)
        );
        this.runWhenMapReady(() => {
          this.addOrUpdateSimpleCircleLayer(
            'centres-hebergement', 'centres-hebergement-layer', this.centresHebergementGeoJSON,
            '#059669', this.layerVisibility.centresHebergement,
          );
          this.addOrUpdatePostesSecoursLayer();
        });
      },
      error: (err) => console.error('Erreur chargement centres publics:', err)
    });
  }

  private addOrUpdateSimpleCircleLayer(
    sourceId: string, layerId: string, data: FeatureCollection<Geometry> | null,
    color: string, visible: boolean,
  ): void {
    if (!this.map || !data) return;
    const existing = this.map.getSource(sourceId) as maplibregl.GeoJSONSource | undefined;
    if (existing) {
      existing.setData(data);
      return;
    }
    this.map.addSource(sourceId, { type: 'geojson', data });
    this.map.addLayer({
      id: layerId,
      type: 'circle',
      source: sourceId,
      layout: { visibility: visible ? 'visible' : 'none' },
      paint: {
        'circle-color': color,
        'circle-radius': 7,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#fff',
      },
    });
    this.map.on('click', layerId, (e) => {
      if (!e.features || e.features.length === 0) return;
      const geometry = e.features[0].geometry as GeoJSON.Point;
      const coordinates = geometry.coordinates.slice() as [number, number];
      const props = e.features[0].properties || {};
      new maplibregl.Popup()
        .setLngLat(coordinates)
        .setHTML(html`<strong>${props['nom'] || 'Centre'}</strong><br>${props['type_libelle'] || ''}${props['accepte_animaux'] ? html`<br>🐾 Animaux acceptés` : ''}`.toString())
        .addTo(this.map!);
    });
    this.map.on('mouseenter', layerId, () => { this.map!.getCanvas().style.cursor = 'pointer'; });
    this.map.on('mouseleave', layerId, () => { this.map!.getCanvas().style.cursor = ''; });
  }

  /** Icône dédiée (croix rouge), reconnaissable sans légende. */
  private ensurePosteSecoursIcon(): Promise<void> {
    if (!this.map) return Promise.reject('map non initialisée');
    if (this.map.hasImage(POSTE_SECOURS_ICON_ID)) return Promise.resolve();

    const svg = `
      <svg xmlns="http://www.w3.org/2000/svg" width="32" height="32">
        <rect x="2" y="2" width="28" height="28" rx="5" fill="#ffffff" stroke="#dc2626" stroke-width="2"/>
        <rect x="13.5" y="7" width="5" height="18" fill="#dc2626"/>
        <rect x="7" y="13.5" width="18" height="5" fill="#dc2626"/>
      </svg>`;
    const url = `data:image/svg+xml;base64,${btoa(svg)}`;

    // Par une balise <img>, et non par `map.loadImage` : celle-ci passe par createImageBitmap,
    // qui ne sait pas décoder un SVG sous Chrome (« The source image could not be decoded »).
    // Le calque des postes de secours ne s'affichait donc jamais — vu le 18/11/2026 en
    // parcourant toutes les pages pour le manuel.
    return new Promise((resolve, reject) => {
      const image = new Image(32, 32);
      image.onload = () => {
        if (this.map && !this.map.hasImage(POSTE_SECOURS_ICON_ID)) this.map.addImage(POSTE_SECOURS_ICON_ID, image);
        resolve();
      };
      image.onerror = () => reject(new Error("icône illisible"));
      image.src = url;
    });
  }

  private addOrUpdatePostesSecoursLayer(): void {
    if (!this.map || !this.postesSecoursGeoJSON) return;

    const existing = this.map.getSource('postes-secours') as maplibregl.GeoJSONSource | undefined;
    if (existing) {
      existing.setData(this.postesSecoursGeoJSON);
      return;
    }

    this.ensurePosteSecoursIcon().then(() => {
      if (!this.map || !this.postesSecoursGeoJSON) return;
      this.map.addSource('postes-secours', { type: 'geojson', data: this.postesSecoursGeoJSON });
      this.map.addLayer({
        id: 'postes-secours-layer',
        type: 'symbol',
        source: 'postes-secours',
        layout: {
          visibility: this.layerVisibility.postesSecours ? 'visible' : 'none',
          'icon-image': POSTE_SECOURS_ICON_ID,
          'icon-size': 0.7,
          'icon-allow-overlap': true,
        },
      });
      this.map.on('click', 'postes-secours-layer', (e) => {
        if (!e.features || e.features.length === 0) return;
        const geometry = e.features[0].geometry as GeoJSON.Point;
        const coordinates = geometry.coordinates.slice() as [number, number];
        const props = e.features[0].properties || {};
        new maplibregl.Popup()
          .setLngLat(coordinates)
          .setHTML(html`<strong>${props['nom'] || 'Poste de secours'}</strong>`.toString())
          .addTo(this.map!);
      });
      this.map.on('mouseenter', 'postes-secours-layer', () => { this.map!.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', 'postes-secours-layer', () => { this.map!.getCanvas().style.cursor = ''; });
    }).catch((err) => console.error('Erreur chargement icône poste de secours:', err));
  }

  private addSourceAndLayers(): void {
    if (!this.map) return;
    const isAdmin = this.authService.isAdmin();

    if (this.map.getSource('clusters')) { // Déjà ajoutée (ex: second appel après un rechargement des données) : juste rafraîchir
      this.applyClusterVisibility();
      return;
    }

    this.map.addSource('clusters', { // Add cluster source for requests, offers and informations
      type: 'geojson',
      data: this.buildVisibleClusterData(),
      cluster: true,
      clusterMaxZoom: 8,
      clusterRadius: 50
    });
    this.map!.addLayer({ // Cluster layer to combine both requests and offers into clusters
      id: 'clusters-layer',
      type: 'circle',
      source: 'clusters',
      filter: ['has', 'point_count'],
      paint: {
              'circle-color': [ // Different colors based on the number of points in the cluster
                  'step',
                  ['get', 'point_count'],
                  '#4CAF50',
                  2,
                  '#FF9800',
                  7,
                  '#F44336',
                  15,
                  '#B71C1C'
              ],
              'circle-radius': [ // Different radius based on the number of points in the cluster
                  'step',
                  ['get', 'point_count'],
                  20,
                  100,
                  30,
                  750,
                  40
              ]
          }
      });

      this.map!.addLayer({ // Cluster count layer to show the number of points in each cluster
          id: 'cluster-count',
          type: 'symbol',
          source: 'clusters',
          filter: ['has', 'point_count'],
          layout: {
              'text-field': '{point_count_abbreviated}',
              'text-font': ['Noto Sans Regular'],
              'text-size': 12
          }
      });

      this.map!.on('click', 'unclustered-point', (e) => { // Shows popup with details when clicking on an individual point (request or offer)
          if (!e.features || e.features.length === 0) return;
          const geometry = e.features[0].geometry as GeoJSON.Point;
          let offerRequest: string;
          const coordinates = geometry.coordinates.slice() as [number, number];
          const statut = e.features[0].properties['status'] || 'N/A';
          const title = e.features[0].properties['title'] || 'N/A';
          const description = e.features[0].properties['description'] || 'Pas de description';
          let name: string | FragmentHtml = '';
          let first_name: string | FragmentHtml = '';
          if ('last_name_request' in e.features[0].properties) {
            offerRequest = 'la demande';
            if (isAdmin){ // Only show requester/offerer/informater names to admins
                  name = e.features[0].properties['last_name_request'] || 'N/A';
                  name = html`<br>Nom demandeur: ${name}`
                  first_name = e.features[0].properties['first_name_request'] || 'N/A';
                  first_name = html`<br>Prénom demandeur: ${first_name}`
            }
          }
          else if ('last_name_offer' in e.features[0].properties) {
            offerRequest = 'l\'offre';
            if (isAdmin){
                  name = e.features[0].properties['last_name_offer'] || 'N/A';
                  name = html`<br>Nom offreur: ${name}`
                  first_name = e.features[0].properties['first_name_offer'] || 'N/A';
                  first_name = html`<br>Prénom offreur: ${first_name}`
                  }
          }
          else {
            offerRequest = 'l\'information';
            if (isAdmin){
                  name = e.features[0].properties['last_name_information'] || 'N/A';
                  name = html`<br>Nom informateur: ${name}`
                  first_name = e.features[0].properties['first_name_information'] || 'N/A';
                  first_name = html`<br>Prénom informateur: ${first_name}`
            }
          }
          while (Math.abs(e.lngLat.lng - coordinates[0]) > 180) {
              coordinates[0] += e.lngLat.lng > coordinates[0] ? 360 : -360;
          }

          new maplibregl.Popup() // Create a popup with details about the request/offer/information
              .setLngLat(coordinates)
              .setHTML(
                  html`Nom de ${offerRequest}: ${title}<br>Statut de ${offerRequest}: ${statut}<br>Description: ${description}${name}${first_name}`.toString()
              )
              .addTo(this.map!);
      });

        this.map!.addLayer({ // Layer for individual points (requests, offers and informations) that are not clustered
          id: 'unclustered-point',
          type: 'circle',
          source: 'clusters',
          filter: ['!', ['has', 'point_count']],
          paint: {
              'circle-color': [
              'case',
              ['has', 'last_name_request'],
              '#ff0000', // If it's a request
              ['has', 'last_name_offer'],
              '#11b4da', // If it's an offer
              ['has', 'last_name_information'],
              '#00ff00', // If it's an information
              '#cccccc' // Default color (should not happen)
              ],
              'circle-radius': 5,
              'circle-stroke-width': 1,
              'circle-stroke-color': '#fff'
          }
      });

      this.map!.on('click', 'clusters-layer', async (e) => { // Zoom into cluster on click
          const features = this.map!.queryRenderedFeatures(e.point, {
              layers: ['clusters-layer']
          });
          const clusterId = features[0].properties['cluster_id'];
          const source = this.map!.getSource('clusters') as maplibregl.GeoJSONSource;
          const zoom = await source.getClusterExpansionZoom(clusterId);
          const geometry = features[0].geometry as GeoJSON.Point;
          this.map!.easeTo({
              center: geometry.coordinates as [number, number],
              zoom
          });
      });

      this.addHullLayer();
      this.addHoverEffect();
      this.addDirectionArrowLayer();
  }

  /** Flèche orientée selon l'azimut de la photo (signalements) ; icon-rotate suit déjà la
   * convention azimut (0 = Nord). */
  private addDirectionArrowLayer(): void {
    if (!this.map) return;

    const arrowSvg =
      '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">' +
      '<path d="M12 2 L18 20 L12 16 L6 20 Z" fill="#1b5e20" stroke="white" stroke-width="1"/>' +
      '</svg>';

    const img = new Image(24, 24);
    img.onload = () => {
      if (!this.map) return;
      if (!this.map.hasImage('direction-arrow')) {
        this.map.addImage('direction-arrow', img);
      }
      this.map.addLayer({
        id: 'information-direction-arrow',
        type: 'symbol',
        source: 'clusters',
        filter: [
          'all',
          ['!', ['has', 'point_count']],
          ['has', 'last_name_information'],
          ['!=', ['get', 'azimuth'], null]
        ],
        layout: {
          'icon-image': 'direction-arrow',
          'icon-size': 1,
          'icon-rotate': ['get', 'azimuth'],
          'icon-rotation-alignment': 'map',
          'icon-allow-overlap': true,
          'icon-offset': [0, -12]
        }
      });
    };
    img.src = 'data:image/svg+xml;base64,' + btoa(arrowSvg);
  }

  private addHullLayer() { // Layer to show convex hull around clusters on hover

    this.map!.addSource('cluster-hull', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: []
      }
    });

    this.map!.addLayer({ // Fill layer for the convex hull
      id: 'cluster-hull-fill',
      type: 'fill',
      source: 'cluster-hull',
      paint: {
        'fill-color': '#0099ff',
        'fill-opacity': 0.25
      }
    });

    this.map!.addLayer({ // Outer line layer for the convex hull border
      id: 'cluster-hull-line',
      type: 'line',
      source: 'cluster-hull',
      paint: {
        'line-color': '#0066cc',
        'line-width': 2
      }
    });
  }

private addHoverEffect() { // Show convex hull around clusters on hover

    const source = this.map!.getSource('clusters') as maplibregl.GeoJSONSource;

    this.map!.on('mouseenter', 'clusters-layer', async (e) => { // Change cursor to pointer when hovering over clusters

      this.map!.getCanvas().style.cursor = 'pointer';

      const feature = e.features?.[0];
      if (!feature) return;

      const clusterId = feature.properties!['cluster_id'];

      try {
        const points = await source.getClusterLeaves(clusterId, 1000, 0);

        if (!points || !points.length) return;

        const fc = turf.featureCollection(points as any[]);

        const hull = turf.convex(fc);

        if (!hull) return;

        const hullSource = this.map!.getSource('cluster-hull') as maplibregl.GeoJSONSource;
        hullSource.setData(hull);
      } catch (err) {
        console.error('Error getting cluster leaves:', err);
      }
    });

    this.map!.on('mouseleave', 'clusters-layer', () => { // Reset cursor and clear hull when no longer hovering over clusters

      this.map!.getCanvas().style.cursor = '';

      const hullSource = this.map!.getSource('cluster-hull') as maplibregl.GeoJSONSource;
      hullSource?.setData({
        type: 'FeatureCollection',
        features: []
      });
    });
  }

  /** Vrai quand le navigateur n'a pas pu fournir de contexte WebGL : le gabarit affiche alors
   * un message au lieu d'un cadre vide. */
  carteIndisponible = false;

  private initializeMap(): void { // Initialize MapLibre map and add controls
    // MapLibre exige WebGL, et son absence n'est pas un cas théorique : accélération
    // matérielle désactivée, poste ancien, pilote graphique en panne, politique d'entreprise.
    // Sans ce garde, le constructeur lève et l'exception traverse ngAfterViewInit : la PAGE
    // ENTIÈRE ne s'affiche pas, pas seulement la carte — sur une plateforme de crise consultée
    // depuis le premier ordinateur disponible, c'est une page blanche au mauvais moment.
    //
    // Révélé par le harnais de test (28/10/2026) : quatre composants embarquant une carte
    // échouaient tous sur « Failed to initialize WebGL », ce qui était la bonne nouvelle —
    // le test disait vrai, c'est le composant qui était fragile.
    try {
      this.map = new maplibregl.Map({
        container: this.mapContainer.nativeElement,
        style: styleCarte(),
        center: this.center,
        zoom: this.zoom
      });
    } catch (erreur) {
      console.warn('Carte indisponible : contexte WebGL impossible à créer.', erreur);
      // Posé au tour suivant, et non tout de suite : on est dans ngAfterViewInit, donc la
      // détection de changement de ce cycle est déjà passée. L'écrire directement déclenche
      // NG0100 (« expression a changé après vérification »), qui est une vraie erreur en mode
      // développement — et un bandeau qui n'apparaît qu'au prochain cycle en production.
      Promise.resolve().then(() => this.carteIndisponible = true);
      return;
    }

    this.map.addControl(new maplibregl.NavigationControl(), 'top-right'); // Add zoom and rotation controls to the map

    // Bouton « ma position » (07/11/2026). Il remplace le recentrage automatique au chargement,
    // retiré parce qu'il déclenchait l'invite de permission sans que l'utilisateur l'ait
    // demandée — et qu'un refus est DÉFINITIF sur iOS (voir
    // GeolocationService.positionSansInvite). Ici l'invite part d'un clic : c'est le contexte
    // qu'exige Safari, et l'utilisateur sait pourquoi on la lui demande.
    //
    // `trackUserLocation: false` : un point à la demande, jamais un suivi continu — le suivi
    // de position a son propre dispositif explicite (SuiviPositionPermanentService), activé
    // par l'utilisateur et visible dans l'en-tête.
    this.map.addControl(new maplibregl.GeolocateControl({
      positionOptions: { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 },
      trackUserLocation: false,
      showAccuracyCircle: true,
    }), 'top-right');

    this.map.on('load', () => {
      this.carteChargee = true;
      if (this.map) this.carteMaplibre.emit(this.map);
      // If crises, requests, or offers were already loaded before the map was ready, add them to the map now
      if (this.crises.length > 0) {
        this.addCrisisMarkers();
        // Sort crisis circles by radius in descending order to ensure larger circles are drawn first and smaller ones on top for better visibility
        this.crisisCircle.sort(
          (b, a) => a.properties.radius - b.properties.radius
        );
        const circleGeojson: FeatureCollection<Polygon> = {
        type: 'FeatureCollection',
        features: this.crisisCircle
        };
        this.map!.addSource('location-radius', { // Add source for crisis circles
          type: 'geojson',
          data: circleGeojson
        });
        this.map!.addLayer({ // Add fill layer for crisis circles
          id: 'location-radius',
          type: 'fill',
          source: 'location-radius',
          paint: {
            'fill-color': '#8CCFFF',
            // Un département ou un pays teinté à moitié rendrait la carte illisible.
            'fill-opacity': ['case', ['==', ['get', 'vaste'], true], 0.12, 0.5]
          }
        });

        this.map!.on('click', 'location-radius', (e) => { // Show popup with crisis details when clicking on a crisis circle
        const properties = e.features?.[0]?.properties || {};
        new maplibregl.Popup()
        .setHTML(html`
          <div style="color: black; font-family: sans-serif;">
            <h3 style="margin: 0 0 5px 0;">${properties?.['name'] || 'Nom inconnu'}</h3>
            <p style="margin: 0;">${properties?.['description'] || 'Pas de description'}</p>
            <p style="margin: 0;"><strong>Type:</strong> ${properties?.['type'] || 'Type inconnu'}</p>
            <br>
            <small>Créé le : ${new Date(properties?.['start_date'] || Date.now()).toLocaleDateString()}</small>
          </div>
        `.toString())
        .setLngLat(e.lngLat)
        .addTo(this.map!);
        });
      }
      if (this.requests.length > 0) {
        this.requestGeoJSON = this.jsonToGeoJSON(this.requests, !this.isInstitutional);
      }
      if (this.offers.length > 0) {
        this.proposalGeoJSON = this.jsonToGeoJSON(this.offers, !this.isInstitutional);
      }
      // Ce qui attendait la carte (voir runWhenMapReady).
      const rappels = this.rappelsCarte.splice(0);
      for (const cb of rappels) cb();
    });
  } 

  private addCrisisMarkers(): void {
    if (!this.map) return;

    // Clear existing crisis circles
    this.crisisCircle = [];

    this.crises.forEach(crisis => {
      // Zone précise dessinée (polygone) : utilisée telle quelle, sans fusion ni calcul de cercle
      if (crisis.zone_geojson) {
        this.crisisCircle.push({
          type: 'Feature',
          geometry: crisis.zone_geojson,
          properties: {
            center: [crisis.longitude, crisis.latitude],
            radius: crisis.radius,
            name: crisis.name,
            description: crisis.description,
            start_date: crisis.start_date,
            type: crisis.type
          }
        });
        return;
      }

      // Zone composée de communes/départements (union calculée dans crisis-zone-secteurs.util.ts).
      if (crisis.zone_secteurs_geojson) {
        this.crisisCircle.push({
          type: 'Feature',
          geometry: crisis.zone_secteurs_geojson,
          properties: {
            vaste: !!crisis.zone_departements?.length,
            center: [crisis.longitude, crisis.latitude],
            radius: crisis.radius,
            name: crisis.name,
            description: crisis.description,
            start_date: crisis.start_date,
            type: crisis.type
          }
        });
        return;
      }

      // Create a circle for each crisis
      if (crisis.latitude && crisis.longitude) {
        let radiusCenter = [crisis.longitude, crisis.latitude] as [number, number];
        let radius = crisis.radius || 10; // Radius in kilometers, default to 10km if not specified
        let circle = turf.circle(radiusCenter, radius, {steps: 64, units: 'kilometers'})
        circle.properties = {center: radiusCenter, radius: radius, name: crisis.name, description: crisis.description, start_date: crisis.start_date, type: crisis.type};
        
        // Merge circles if they intersect and are of the same type
        for (const crisisCircles of this.crisisCircle) {
          if(turf.booleanIntersects(crisisCircles, circle) && crisisCircles.properties.type == crisis.type) {
            this.crisisCircle = this.crisisCircle.filter(c => c !== crisisCircles);
            radiusCenter = [(radiusCenter[0] + crisisCircles.properties.center[0])/2, (radiusCenter[1] + crisisCircles.properties.center[1])/2];
            radius = Math.max(turf.distance(crisisCircles.properties.center, radiusCenter, {units: 'kilometers'}) + crisisCircles.properties.radius, turf.distance(circle.properties['center'], radiusCenter, {units: 'kilometers'}) + circle.properties['radius']);
            circle = turf.circle(radiusCenter, radius, {steps: 64, units: 'kilometers'});
            circle.properties = {center: radiusCenter, radius: radius, name: crisis.name + ' || ' + crisisCircles.properties.name, description: crisis.description, start_date: crisis.start_date, type: crisis.type};
          }
        }
        this.crisisCircle.push(circle);
      }
    });
  }
}