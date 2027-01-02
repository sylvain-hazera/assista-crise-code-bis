import { QrCanauxRadioComponent } from '../../shared/components/common/qr-canaux-radio/qr-canaux-radio.component';
import { Beneficiaire, CATEGORIES_ANIMAUX, LIBELLES_BENEFICIAIRE } from '../../shared/utils/classement';
import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { FormsModule, ReactiveFormsModule, FormBuilder, FormGroup, Validators } from '@angular/forms';
import { catchError, forkJoin, map, of, timeout } from 'rxjs';

import { CrisisService } from '../../services/crisis.service';
import { ImplicationService } from '../../services/implication.service';
import { ReferentCrise } from '../../services/crisis.service';
import { PointOperationnelService } from '../../services/point-operationnel.service';
import { PointTypeService } from '../../services/point-type.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import { InstitutionService } from '../../services/institution.service';
import { InstitutionTypeService } from '../../services/institution-type.service';
import { BesoinService } from '../../services/besoin.service';
import { CompetenceService } from '../../services/competence.service';
import { DelegationCompetenceService } from '../../services/delegation-competence.service';
import { LocationService, Commune, GeoContour } from '../../services/location.service';
import { AuthService } from '../../auth/services/auth.service';

import type { MultiPolygon, Polygon } from 'geojson';

import { AideRenfort, CriseACandidater, Crisis, DroitsCrise, ZoneAjoutee } from '../../shared/models/crisis.model';
import { CandidatureCriseModalComponent } from '../../shared/components/common/candidature-crise-modal/candidature-crise-modal.component';
import { ImplicationInstitution, ImplicationInstitutionPayload } from '../../shared/models/implication.model';
import { PointOperationnel, PointType } from '../../shared/models/point-operationnel.model';
import { ContactInstitution, Institution, InstitutionType } from '../../shared/models/institution.model';
import { Besoin } from '../../shared/models/besoin.model';
import { Competence } from '../../shared/models/competence.model';
import { DelegationCompetence } from '../../shared/models/delegation-competence.model';
import { UserRole } from '../../shared/models/user.model';
import { ZoneMapComponent } from '../../shared/components/common/zone-map/zone-map.component';
import { MinimapComponent } from '../../shared/components/common/minimap/minimap.component';
import { phraseReste, RESTE_INCONNU } from '../../shared/utils/reste-crise';
import { messageErreurServeur } from '../../shared/utils/message-erreur';
import { TagSearchInputComponent } from '../../shared/components/common/tag-search-input/tag-search-input.component';
import { PointModalComponent } from './point-modal/point-modal.component';
import { composeZoneSecteurs, toMultiPolygonWkt } from '../../shared/utils/crisis-zone-secteurs.util';
import { ZoneAcceptationModalComponent } from '../../shared/components/common/zone-acceptation-modal/zone-acceptation-modal.component';

type ResponsableMode = 'moi' | 'contact' | 'email';

type ModalView = 'none' | 'detail';

import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

import { BoutonRapportComponent } from '../../shared/components/common/bouton-rapport/bouton-rapport.component';
import { centreParDefaut } from '../../shared/utils/territoire';

@Component({
  selector: 'app-crises',
  standalone: true,
  imports: [BoutonRapportComponent, TelephonePipe, CommonModule, FormsModule, ReactiveFormsModule, RouterLink, ZoneMapComponent, MinimapComponent, TagSearchInputComponent, PointModalComponent, ZoneAcceptationModalComponent, CandidatureCriseModalComponent, QrCanauxRadioComponent],
  templateUrl: './crises.component.html',
  styleUrls: ['./crises.component.scss']
})
export class CrisesComponent implements OnInit {
  /** Centre des cartes sans position (territoire de l'instance, 19/12/2026). */
  readonly centreDefaut = centreParDefaut();

  crises: Crisis[] = [];
  implications: ImplicationInstitution[] = [];
  points: PointOperationnel[] = [];
  pointTypes: PointType[] = [];
  institutions: Institution[] = [];
  myContacts: ContactInstitution[] = [];
  allContacts: ContactInstitution[] = [];
  besoins: Besoin[] = [];
  delegations: DelegationCompetence[] = [];
  institutionTypes: InstitutionType[] = [];

  isLoading = true;
  errorMessage = '';
  successMessage = '';
  searchQuery = '';

  modal: ModalView = 'none';
  selectedCrisis: Crisis | null = null;
  /** Crise déclarée par radio : la crise cible choisie pour une fusion, par déclaration. */
  cibleFusion: Record<string, string> = {};
  trancheEnCours: string | null = null;

  /** Crises déclarées par radio, en attente de la cellule (03/12/2026). */
  get declarationsRadio(): Crisis[] {
    return this.crises.filter(c => c.declaration_radio === 'A_CONFIRMER');
  }

  /** Les crises ouvertes où fondre une déclaration radio. */
  ciblesDeFusion(d: Crisis): Crisis[] {
    return this.crises.filter(c => c.id !== d.id && !c.end_date && c.declaration_radio !== 'A_CONFIRMER');
  }

  trancher(d: Crisis, decision: 'CONFIRMER' | 'FUSIONNER' | 'REJETER'): void {
    const cible = decision === 'FUSIONNER' ? this.cibleFusion[d.id] : undefined;
    if (decision === 'FUSIONNER' && !cible) { this.errorMessage = 'Choisissez la crise où fondre la déclaration.'; return; }
    if (decision === 'REJETER' && !confirm(`Rejeter « ${d.name} » ? Elle sera fermée sans prévenir personne.`)) return;
    this.trancheEnCours = d.id;
    this.crisisService.trancherDeclarationRadio(d.id, decision, cible).subscribe({
      next: () => {
        this.trancheEnCours = null;
        this.successMessage = decision === 'CONFIRMER' ? `« ${d.name} » est confirmée.`
          : decision === 'FUSIONNER' ? `« ${d.name} » est fondue dans la crise choisie.` : `« ${d.name} » est rejetée.`;
        this.crisisService.getById(d.id).subscribe({ next: maj => {
          const i = this.crises.findIndex(c => c.id === maj.id);
          if (i !== -1) this.crises[i] = maj;
        } });
      },
      error: (e) => { this.trancheEnCours = null; this.errorMessage = e?.error?.detail || 'La décision n\'a pas été enregistrée.'; },
    });
  }

  showImpliqueForm = false;
  showActeurDirectForm = false;
  showZoneEditor = false;
  pendingZoneWkt: string | null = null;
  impliqueForm!: FormGroup;

  pointModalOpen = false;
  editingPoint: PointOperationnel | null = null;

  // ── Déclarer une institution actrice (thèmes + responsable) ────
  /** À qui s'adresser sur la crise ouverte : les institutions déjà engagées, collectivités
   * en tête — ce sont elles qui acceptent une offre d'aide. Chargé à l'ouverture de la fiche
   * et non avec la liste : la liste des crises en contient des dizaines, et personne n'a
   * besoin de savoir qui gère celles qu'il ne regarde pas. */
  referents: ReferentCrise[] = [];
  referentsChargement = false;

  acteurDirectInstitutionId: string | null = null;
  acteurDirectThemes: string[] = [];
  acteurDirectContacts: ContactInstitution[] = [];
  responsableMode: ResponsableMode = 'moi';
  responsableContactId: string | null = null;
  responsableEmail = '';

  // ── Délégation de compétence par secteur ───────────────────────
  showDelegationForm = false;
  delegationSourceId: string | null = null;
  delegationCibleId: string | null = null;
  delegationCompetenceId: string | null = null;
  delegationCompetenceLabel = '';
  delegationRestreindre = false;
  delegationDepartements: string[] = [];
  delegationCommunes: string[] = [];
  delegationDepartementNoms: Record<string, string> = {};
  delegationCommuneNoms: Record<string, string> = {};
  delegationCommunePostaux: Record<string, string> = {};
  delegationZoneWkt: string | null = null;

  competenceSearchFn = (q: string) => this.competenceService.search(q);
  competenceCreateFn = (nom: string) => this.competenceService.create({ nom, crise: this.selectedCrisis?.id });

  // ── Création rapide d'institution (depuis l'écran crise) ────────
  showQuickCreateInstitution = false;
  quickCreateNom = '';
  quickCreateTypeId: string | null = null;
  quickCreateSaving = false;
  /** Obligatoire pour une mairie : son périmètre se calcule depuis sa commune (31/12/2026). */
  quickCreateCommune: Commune | null = null;
  quickCreateCommuneSearch = (q: string) => this.locationService.searchCommunesByName(q);

  get quickCreateMairie(): boolean {
    return (this.institutionTypes.find(t => t.id === this.quickCreateTypeId)?.code || '').toLowerCase() === 'mairie';
  }

  // ── Zone de crise : secteurs (communes/départements + rayon) ───
  zoneCommuneNoms: Record<string, string> = {};
  zoneCommunePostaux: Record<string, string> = {};
  zoneDepartementNoms: Record<string, string> = {};
  zoneSecteursLoading = false;
  communeSearchFn = (q: string) => this.locationService.searchCommunesByName(q);
  departementSearchFn = (q: string) => {
    const query = q.trim().toLowerCase();
    return this.locationService.getDepartments().pipe(
      map(deps => deps.filter(d => d.name.toLowerCase().includes(query) || d.code === query).slice(0, 10)),
    );
  };

  constructor(
    private fb: FormBuilder,
    private route: ActivatedRoute,
    private crisisService: CrisisService,
    private implicationService: ImplicationService,
    private pointService: PointOperationnelService,
    private pointTypeService: PointTypeService,
    private contactService: ContactInstitutionService,
    private institutionService: InstitutionService,
    private institutionTypeService: InstitutionTypeService,
    private besoinService: BesoinService,
    private competenceService: CompetenceService,
    private delegationService: DelegationCompetenceService,
    private locationService: LocationService,
    private authService: AuthService,
  ) {}

  ngOnInit(): void {
    this.buildForms();
    this.loadAll();
  }

  private buildForms(): void {
    this.impliqueForm = this.fb.group({
      institution: [null, Validators.required],
      commentaire: [''],
      // Deux chemins pour entrer dans la zone d'une crise : tout le territoire de la commune,
      // ou seulement la zone qu'elle dessinera ensuite.
      territoire_partiel: [false],
    });
  }

  private loadAll(): void {
    this.isLoading = true;
    forkJoin({
      crises: this.crisisService.getAll(),
      implications: this.implicationService.getAll(),
      points: this.pointService.getAll(),
      pointTypes: this.pointTypeService.getAll(),
      institutions: this.institutionService.getAll(),
      contacts: this.contactService.getAll(),
      besoins: this.besoinService.getAll(),
      delegations: this.delegationService.getAll(),
      institutionTypes: this.institutionTypeService.getAll(),
    }).subscribe({
      next: ({ crises, implications, points, pointTypes, institutions, contacts, besoins, delegations, institutionTypes }) => {
        this.crises = crises;
        this.implications = implications;
        this.points = points;
        this.pointTypes = pointTypes;
        this.institutions = institutions;
        this.allContacts = contacts;
        this.besoins = besoins;
        this.delegations = delegations;
        this.institutionTypes = institutionTypes;
        const me = this.authService.getCurrentUser();
        this.myContacts = me ? contacts.filter(c => c.utilisateur === me.id && c.actif) : [];
        this.isLoading = false;

        const targetId = this.route.snapshot.queryParamMap.get('id');
        const target = targetId ? this.crises.find(c => c.id === targetId) : null;
        if (target) this.openDetail(target);
      },
      error: () => {
        this.errorMessage = 'Impossible de charger les crises.';
        this.isLoading = false;
      },
    });
  }

  private reloadImplications(): void {
    this.implicationService.getAll().subscribe(data => this.implications = data);
  }

  reloadPoints(): void {
    this.pointService.getAll().subscribe(data => this.points = data);
  }

  reloadDelegations(): void {
    this.delegationService.getAll().subscribe(data => this.delegations = data);
  }

  private reloadInstitutions(): void {
    this.institutionService.getAll().subscribe(data => this.institutions = data);
  }

  // ── Liste ────────────────────────────────────────────────────
  get filteredCrises(): Crisis[] {
    const q = this.searchQuery.trim().toLowerCase();
    if (!q) return this.crises;
    return this.crises.filter(c => c.name.toLowerCase().includes(q));
  }

  implicationsFor(crisisId: string): ImplicationInstitution[] {
    return this.implications.filter(i => i.crise === crisisId);
  }

  impliquesFor(crisisId: string): ImplicationInstitution[] {
    return this.implications.filter(i => i.crise === crisisId && i.type_implication === 'IMPLIQUE');
  }

  acteursFor(crisisId: string): ImplicationInstitution[] {
    return this.implications.filter(i => i.crise === crisisId && i.type_implication === 'ACTEUR');
  }

  pointsFor(crisisId: string): PointOperationnel[] {
    return this.points.filter(p => p.crise === crisisId);
  }

  delegationsFor(crisisId: string): DelegationCompetence[] {
    return this.delegations.filter(d => d.crise === crisisId);
  }

  /** Délégation possible seulement par une institution impliquée sur la crise (règle backend). */
  delegableInstitutionsFor(crisisId: string): Institution[] {
    const ids = new Set(this.implicationsFor(crisisId).map(i => i.institution));
    return this.institutions.filter(i => ids.has(i.id!));
  }

  /** La bénéficiaire doit être acteur opérationnel sur la crise (règle backend). */
  acteursInstitutionsFor(crisisId: string): Institution[] {
    const ids = new Set(this.acteursFor(crisisId).map(i => i.institution));
    return this.institutions.filter(i => ids.has(i.id!));
  }

  secteurResume(d: DelegationCompetence): string {
    if (d.departements?.length) return `Départements : ${d.departements.join(', ')}`;
    if (d.communes?.length) return `Communes : ${d.communes.join(', ')}`;
    if (d.zone_precise) return 'Secteur dessiné';
    return 'Toute la crise';
  }

  // ── Détail ───────────────────────────────────────────────────
  openDetail(crisis: Crisis): void {
    this.selectedCrisis = crisis;
    this.chargerDroits(crisis);
    this.showImpliqueForm = false;
    this.showActeurDirectForm = false;
    this.showZoneEditor = false;
    this.pendingZoneWkt = crisis.zone ?? null;
    this.impliqueForm.reset({ institution: this.defaultInstitutionId() });
    this.pointModalOpen = false;
    this.editingPoint = null;
    this.acteurDirectInstitutionId = null;
    this.acteurDirectThemes = [];
    this.acteurDirectRenfort = false;
    this.acteurDirectContacts = [];
    this.chargerReferents(crisis);
    this.responsableMode = 'moi';
    this.responsableContactId = null;
    this.responsableEmail = '';
    this.resetDelegationForm();
    this.showQuickCreateInstitution = false;
    this.quickCreateNom = '';
    this.quickCreateTypeId = null;
    this.quickCreateCommune = null;
    this.zoneCommuneNoms = {};
    this.zoneCommunePostaux = {};
    this.zoneDepartementNoms = {};
    this.modal = 'detail';
    this.loadZoneSecteurLabels();
    this.loadCrisisPhoto(crisis);
  }

  closeModal(): void {
    this.modal = 'none';
    this.selectedCrisis = null;
    if (this.crisisPhotoUrl) URL.revokeObjectURL(this.crisisPhotoUrl);
    this.crisisPhotoUrl = null;
  }

  // ── Photo (aperçu) ───────────────────────────────────────────
  crisisPhotoUrl: string | null = null;

  /** CrisisSerializer.photo est write_only : blob récupéré via preview à l'ouverture du détail. */
  private loadCrisisPhoto(crisis: Crisis): void {
    if (this.crisisPhotoUrl) URL.revokeObjectURL(this.crisisPhotoUrl);
    this.crisisPhotoUrl = null;
    if (!crisis.has_photo) return;
    this.crisisService.preview(crisis.id).subscribe({
      next: (blob) => this.crisisPhotoUrl = URL.createObjectURL(blob),
      error: () => {},
    });
  }

  private defaultInstitutionId(): string | null {
    return this.myContacts.length === 1 ? this.myContacts[0].institution : null;
  }

  // ── Zone précise (polygone) ────────────────────────────────────
  onZoneChange(wkt: string | null): void {
    this.pendingZoneWkt = wkt;
  }

  saveZone(): void {
    if (!this.selectedCrisis) return;

    // Zone existante : demander si le tracé la remplace ou s'y ajoute (fusion).
    if (this.selectedCrisis.zone && this.pendingZoneWkt) {
      const fusionner = confirm(
        "Une zone est déjà enregistrée pour cette crise.\n\n" +
        "OK pour AJOUTER ce tracé à la zone existante (fusion).\n" +
        "Annuler pour REMPLACER entièrement la zone existante par ce nouveau tracé."
      );
      if (fusionner) {
        this.crisisService.fusionnerZone(this.selectedCrisis.id, this.pendingZoneWkt).subscribe({
          next: (updated) => this.onZoneSaved(updated),
          error: (err) => this.showError(
            err.error?.detail || "Impossible de fusionner ce tracé avec la zone existante."
          ),
        });
        return;
      }
    }

    this.crisisService.patch(this.selectedCrisis.id, { zone: this.pendingZoneWkt }).subscribe({
      next: (updated) => this.onZoneSaved(updated),
      error: () => this.showError("Impossible d'enregistrer la zone."),
    });
  }

  // ── Zones ajoutées (dessinées en plus de la zone initiale) ──────
  showZoneAjoutEditor = false;
  zoneAjoutWkt: string | null = null;
  zoneAjoutNom = '';

  /** Tout ce qui est déjà en place sur la crise, pour l'afficher sous le tracé et s'y
   * aimanter. Mémorisé par crise : rendre un tableau neuf à chaque cycle d'affichage ferait
   * recharger le calque sans fin. */
  private reperesPour: Crisis | null = null;
  private reperesCalcules: (Polygon | MultiPolygon)[] = [];

  get zoneReperes(): (Polygon | MultiPolygon)[] {
    const crise = this.selectedCrisis;
    if (!crise) return [];
    if (this.reperesPour !== crise) {
      this.reperesPour = crise;
      this.reperesCalcules = [
        ...(crise.zone_geojson ? [crise.zone_geojson] : []),
        ...(crise.zone_secteurs_geojson ? [crise.zone_secteurs_geojson] : []),
        ...(crise.zones_ajoutees ?? []).map(z => z.geojson),
      ];
    }
    return this.reperesCalcules;
  }

  ouvrirAjoutDeZone(): void {
    this.zoneAjoutWkt = null;
    this.zoneAjoutNom = '';
    this.showZoneAjoutEditor = true;
  }

  enregistrerZoneAjoutee(): void {
    if (!this.selectedCrisis) return;
    if (!this.zoneAjoutWkt) { this.showError("Dessinez d'abord la zone à ajouter."); return; }
    this.crisisService.ajouterZone(this.selectedCrisis.id, this.zoneAjoutWkt, this.zoneAjoutNom.trim()).subscribe({
      next: (updated) => {
        this.remplacerCrise(updated);
        this.showZoneAjoutEditor = false;
        this.showSuccess('Zone ajoutée à la crise.');
      },
      error: (err) => this.showError(err.error?.detail || "Impossible d'ajouter cette zone."),
    });
  }

  retirerZoneAjoutee(zone: ZoneAjoutee): void {
    if (!this.selectedCrisis) return;
    if (!confirm(`Retirer la zone « ${zone.nom || 'sans nom'} » de cette crise ?`)) return;
    this.crisisService.retirerZoneAjoutee(this.selectedCrisis.id, zone.id).subscribe({
      next: (updated) => { this.remplacerCrise(updated); this.showSuccess('Zone retirée.'); },
      error: (err) => this.showError(err.error?.detail || 'Impossible de retirer cette zone.'),
    });
  }

  estPartielle(code: string): boolean {
    return (this.selectedCrisis?.zone_communes_partielles ?? []).includes(code);
  }

  /** Fait entrer une commune en entier dans la zone, ou la ramène à ses seules zones
   * dessinées — puis recompose le contour, qui en dépend. */
  basculerTerritoireCommune(code: string): void {
    const crise = this.selectedCrisis;
    if (!crise) return;
    this.crisisService.territoireCommune(crise.id, code, !this.estPartielle(code)).subscribe({
      next: (updated) => {
        this.remplacerCrise(updated);
        this.recomputeAndSaveZoneSecteurs(updated.zone_communes ?? [], updated.zone_departements ?? []);
      },
      error: (err) => this.showError(err.error?.detail || 'Impossible de modifier le territoire de cette commune.'),
    });
  }

  private remplacerCrise(updated: Crisis): void {
    this.selectedCrisis = updated;
    const idx = this.crises.findIndex(c => c.id === updated.id);
    if (idx !== -1) this.crises[idx] = updated;
  }

  private rechargerCriseOuverte(id: string, ensuite: (crise: Crisis) => void): void {
    this.crisisService.getById(id).subscribe({
      next: (crise) => {
        if (this.selectedCrisis?.id !== id) return;
        this.remplacerCrise(crise);
        ensuite(crise);
      },
      error: () => {},
    });
  }

  private onZoneSaved(updated: Crisis): void {
    this.selectedCrisis = updated;
    const idx = this.crises.findIndex(c => c.id === updated.id);
    if (idx !== -1) this.crises[idx] = updated;
    this.showZoneEditor = false;
    this.showSuccess('Zone enregistrée.');
  }

  // ── Zone de crise : secteurs (communes/départements + rayon) ───
  /** Le backend ne stocke que des codes : résout les noms pour les chips (lecture seule). */
  private loadZoneSecteurLabels(): void {
    const crisis = this.selectedCrisis;
    if (!crisis || (!crisis.zone_communes?.length && !crisis.zone_departements?.length)) return;

    forkJoin({
      communes: this.fetchContours(crisis.zone_communes ?? [], code => this.locationService.getCommuneContour(code)),
      departements: crisis.zone_departements?.length ? this.locationService.getDepartments().pipe(catchError(() => of([]))) : of([]),
    }).subscribe(({ communes, departements }) => {
      communes.forEach(c => {
        this.zoneCommuneNoms[c.code] = c.name;
        if (c.codePostal) this.zoneCommunePostaux[c.code] = c.codePostal;
      });
      departements.forEach(d => this.zoneDepartementNoms[d.code] = d.name);
    });
  }

  /** forkJoin([]) n'émet jamais : repli sur of([]) pour une liste vide. */
  private fetchContours(codes: string[], fetchFn: (code: string) => import('rxjs').Observable<GeoContour>) {
    return codes.length ? forkJoin(codes.map(fetchFn)) : of([] as GeoContour[]);
  }

  updateEssai(essai: boolean): void {
    const crisis = this.selectedCrisis;
    if (!crisis || essai === !!crisis.essai) return;
    this.crisisService.patch(crisis.id, { essai }).subscribe({
      next: (updated) => {
        this.selectedCrisis = updated;
        const idx = this.crises.findIndex(c => c.id === updated.id);
        if (idx !== -1) this.crises[idx] = updated;
      },
      error: () => this.showError("Impossible de modifier le statut d'essai de la crise."),
    });
  }

  updateZoneRadius(radius: number): void {
    const crisis = this.selectedCrisis;
    if (!crisis || !radius || radius === crisis.radius) return;
    this.crisisService.patch(crisis.id, { radius }).subscribe({
      next: (updated) => {
        this.selectedCrisis = updated;
        const idx = this.crises.findIndex(c => c.id === updated.id);
        if (idx !== -1) this.crises[idx] = updated;
        if ((updated.zone_communes?.length || updated.zone_departements?.length)) {
          this.recomputeAndSaveZoneSecteurs(updated.zone_communes ?? [], updated.zone_departements ?? []);
        }
      },
      error: () => this.showError('Impossible de mettre à jour le rayon.'),
    });
  }

  /** Un enregistrement de zone à la fois : chaque geste repart de la liste connue du serveur,
   * et un second lancé avant la réponse du premier l'écraserait (la première commune ajoutée
   * disparaissait de la zone, donc des droits et des alertes). */
  private zoneOccupee(): boolean {
    if (!this.zoneSecteursLoading) return false;
    this.showError("La zone est en cours d'enregistrement : refaites ce geste dans un instant.");
    return true;
  }

  addZoneCommune(commune: Commune): void {
    const crisis = this.selectedCrisis;
    if (!crisis || (crisis.zone_communes ?? []).includes(commune.code)) return;
    if (this.zoneOccupee()) return;
    this.zoneCommuneNoms[commune.code] = commune.name;
    if (commune.codePostal) this.zoneCommunePostaux[commune.code] = commune.codePostal;
    const zone_communes = [...(crisis.zone_communes ?? []), commune.code];
    this.recomputeAndSaveZoneSecteurs(zone_communes, crisis.zone_departements ?? []);
  }

  removeZoneCommune(code: string): void {
    const crisis = this.selectedCrisis;
    if (!crisis || this.zoneOccupee()) return;
    const zone_communes = (crisis.zone_communes ?? []).filter(c => c !== code);
    this.recomputeAndSaveZoneSecteurs(zone_communes, crisis.zone_departements ?? []);
  }

  addZoneDepartement(dept: { code: string; name: string }): void {
    const crisis = this.selectedCrisis;
    if (!crisis || (crisis.zone_departements ?? []).includes(dept.code)) return;
    if (this.zoneOccupee()) return;
    this.zoneDepartementNoms[dept.code] = dept.name;
    const zone_departements = [...(crisis.zone_departements ?? []), dept.code];
    this.recomputeAndSaveZoneSecteurs(crisis.zone_communes ?? [], zone_departements);
  }

  removeZoneDepartement(code: string): void {
    const crisis = this.selectedCrisis;
    if (!crisis || this.zoneOccupee()) return;
    const zone_departements = (crisis.zone_departements ?? []).filter(c => c !== code);
    this.recomputeAndSaveZoneSecteurs(crisis.zone_communes ?? [], zone_departements);
  }

  private recomputeAndSaveZoneSecteurs(zone_communes: string[], zone_departements: string[]): void {
    const crisis = this.selectedCrisis;
    if (!crisis) return;
    this.zoneSecteursLoading = true;

    // Une commune entrée par une zone dessinée reste dans la liste (c'est elle qui porte les
    // droits et l'accord de son maire), mais son contour entier ne fait pas partie de la zone.
    // Les départements, et les communes qui s'y trouvent, sont composés par le serveur (02/01/2027) :
    // une crise nationale demandait cent contours à chaque geste.
    const entieres = zone_communes.filter(code => !this.estPartielle(code)
      && !zone_departements.some(d => code.startsWith(d)));

    this.fetchContours(entieres, code => this.locationService.getCommuneContour(code)).subscribe({
      next: communes => {
        const contours = communes.map(c => c.contour);
        const composed = composeZoneSecteurs(contours, crisis.radius ?? 10);

        this.crisisService.patch(crisis.id, {
          zone_communes,
          zone_departements,
          zone_secteurs: composed ? toMultiPolygonWkt(composed) : null,
        }).subscribe({
          next: (updated) => {
            // La réponse d'une crise quittée entre-temps ne remplace pas celle qui est ouverte.
            if (this.selectedCrisis?.id === updated.id) this.selectedCrisis = updated;
            const idx = this.crises.findIndex(c => c.id === updated.id);
            if (idx !== -1) this.crises[idx] = updated;
            this.zoneSecteursLoading = false;
            this.showSuccess('Zone de crise mise à jour.');
          },
          error: () => {
            this.zoneSecteursLoading = false;
            this.showError("Impossible d'enregistrer la zone.");
          },
        });
      },
      error: () => {
        this.zoneSecteursLoading = false;
        this.showError("Impossible de récupérer le contour de cette commune/ce département.");
      },
    });
  }

  get myInstitutions(): Institution[] {
    const ids = new Set(this.myContacts.map(c => c.institution));
    return this.institutions.filter(i => ids.has(i.id!));
  }

  get isAdmin(): boolean {
    return this.authService.getCurrentUser()?.type === UserRole.ADMIN;
  }

  /** Rôle effectif (PROD ou DEMO), pas isAdmin : en DEMO, un admin PROD avec un rôle démo
   * AUT_LOCALE ne doit voir que ses institutions (le backend refuserait les autres). */
  get isAdminEffectif(): boolean {
    return this.authService.getEffectiveRole() === UserRole.ADMIN;
  }

  // ── Ce que l'appelant peut faire sur la crise (15/12/2026) ────
  /** Servi par le serveur (`GET /crises/{id}/mes-droits/`, core/role_crise.py) : une
   * association qui n'est pas engagée sur la crise n'en voit que le résumé et « Proposer notre
   * aide » ; seule une collectivité qui pilote la crise la modifie, la clôture ou l'exporte.
   * Tant que la réponse n'est pas arrivée, rien de la gestion n'est affiché. */
  droits: DroitsCrise | null = null;

  private chargerDroits(crisis: Crisis): void {
    this.droits = null;
    this.crisisService.mesDroits(crisis.id).subscribe({
      next: droits => { if (this.selectedCrisis?.id === crisis.id) this.droits = droits; },
      error: () => this.droits = null,
    });
  }

  /** Pilote la crise : zone, secteurs, déclarations, délégations, démarrage. */
  get gere(): boolean {
    return this.isAdmin || this.droits?.role === 'GESTIONNAIRE';
  }

  /** Engagée sur la crise (pilote, ou association / commune en renfort acceptée). */
  get membre(): boolean {
    return this.gere || this.droits?.role === 'ACTEUR';
  }

  // ── Proposer son aide depuis le détail ─────────────────────────
  private readonly router = inject(Router);
  propositionAide: CriseACandidater | null = null;
  propositionInstitution: { id: string; nom: string; publique?: boolean } | null = null;
  propositionAides: AideRenfort[] = [];

  ouvrirPropositionAide(): void {
    const crise = this.selectedCrisis;
    if (!crise) return;
    this.crisisService.candidatures().subscribe({
      next: reponse => {
        if (!reponse.institution) {
          this.showError("Votre compte n'est rattaché à aucune institution : rien à proposer en son nom.");
          return;
        }
        // Une association passe par sa mobilisation : appel aux membres, équipes, matériel,
        // puis la proposition (page Mobilisations, réservée à son bureau). 15/12/2026.
        if (reponse.institution.publique === false && this.authService.getCurrentUser()?.acces_membres_association) {
          this.router.navigate(['/admin/mobilisations']);
          return;
        }
        const ligne = reponse.crises?.find(c => c.id === crise.id);
        this.propositionInstitution = reponse.institution;
        this.propositionAides = reponse.aides ?? [];
        this.propositionAide = ligne ?? {
          id: crise.id, name: crise.name, type_display: crise.type_display ?? crise.type,
          commune: null, start_date: crise.start_date ?? '', nb_communes: crise.zone_communes?.length ?? 0,
          situation: { impliquee: false, acteur: null, dans_la_zone: false },
        };
      },
      error: () => this.showError("Impossible de préparer la proposition d'aide."),
    });
  }

  onPropositionEnvoyee(): void {
    this.propositionAide = null;
    this.showSuccess("Proposition envoyée : chaque commune concernée donne son accord.");
    if (this.selectedCrisis) this.chargerDroits(this.selectedCrisis);
  }

  /** « Équipe Bleue, Motopompe ×2 » : ce qu'une association engage, en une ligne. */
  engagementResume(implication: ImplicationInstitution): string {
    const equipes = (implication.equipes_engagees_noms ?? []).map(e => e.nom);
    const materiel = (implication.materiel_engage ?? [])
      .map(m => m.quantite != null ? `${m.designation} ×${m.quantite}` : m.designation);
    return [...equipes, ...materiel].join(', ');
  }

  // ── Clôture de crise ─────────────────────────────────────────
  get canCloturerCrisis(): boolean {
    if (!this.selectedCrisis || this.selectedCrisis.is_open === false) return false;
    return this.isAdmin || !!this.droits?.cloturer;
  }

  /** Plusieurs collectivités partagent la crise (02/01/2027) : chacune la termine chez elle. */
  get pourToutes(): boolean { return this.droits?.cloturer_pour_toutes ?? this.isAdmin; }

  /** « Encore gérée par 2 autres collectivités : … » — à lire avant de fermer pour tout le monde. */
  private get encoreGeree(): string {
    const autres = this.droits?.autres_collectivites ?? [];
    if (!autres.length) return '';
    const noms = autres.slice(0, 5).join(', ') + (autres.length > 5 ? '…' : '');
    return `ATTENTION : ${autres.length} autre(s) collectivité(s) gèrent encore cette crise (${noms}). Elle sera fermée pour toutes.\n\n`;
  }

  private terminerChezNous(crise: Crisis, reste: string): void {
    const autres = this.droits?.autres_collectivites?.length ?? 0;
    if (!confirm(`Terminer la crise « ${crise.name} » pour votre collectivité ?\n\n${reste}\n\nElle continue pour ${autres} autre(s) `
      + `collectivité(s). Les habitants de votre commune ne pourront plus y déposer de demande. Vous pourrez la reprendre tant qu'elle est ouverte.`)) return;
    this.crisisService.cloturer(crise.id).subscribe({
      next: (r) => {
        // La dernière autre collectivité a pu terminer entre-temps : la crise est alors fermée.
        if (r.end_date) { this.majCrise({ is_open: false, end_date: r.end_date }); this.showSuccess('Toutes les collectivités ont terminé : la crise est clôturée.'); return; }
        if (this.droits) this.droits = { ...this.droits, terminee_chez_nous: true };
        this.showSuccess('Crise terminée pour votre collectivité. Elle continue pour les autres.');
      },
      error: (err) => this.showError(err.error?.error || 'Impossible de terminer cette crise.'),
    });
  }

  reprendreCrisis(): void {
    const crise = this.selectedCrisis;
    if (!crise) return;
    this.crisisService.reprendre(crise.id).subscribe({
      next: () => {
        if (this.droits) this.droits = { ...this.droits, terminee_chez_nous: false };
        this.showSuccess('Crise reprise : les habitants de votre commune peuvent à nouveau déposer leurs demandes.');
      },
      error: (err) => this.showError(err.error?.error || 'Impossible de reprendre cette crise.'),
    });
  }

  get canExportCrisis(): boolean {
    if (!this.selectedCrisis) return false;
    return this.isAdmin || !!this.droits?.exporter;
  }

  /** Proposer la clôture : la crise sera close sept jours plus tard, le temps que chacun
   * récupère son rapport. C'est le chemin ordinaire ; la clôture immédiate reste possible. */
  proposerFermeture(): void {
    const crise = this.selectedCrisis;
    if (crise) this.avecLeReste(crise.id, reste => this.confirmerProposition(crise, reste));
  }

  /** Lit ce qui est encore en cours, puis passe la main avec la phrase à montrer. La lecture ne
   * bloque pas la clôture : en échec, on le dit. */
  private avecLeReste(id: string, suite: (phrase: string) => void): void {
    if (this.lectureDuReste) return;
    this.lectureDuReste = true;
    const montrer = (phrase: string) => {
      this.lectureDuReste = false;
      // Le détail a pu être fermé pendant la lecture : on ne confirme plus rien.
      if (this.selectedCrisis?.id === id) suite(phrase);
    };
    this.crisisService.resteEnCours(id).pipe(timeout(10_000)).subscribe({
      next: r => montrer(phraseReste(r)),
      error: () => montrer(RESTE_INCONNU),
    });
  }

  private lectureDuReste = false;

  private confirmerProposition(crise: Crisis, reste: string): void {
    if (!confirm(`Proposer la clôture de « ${crise.name} » ?\n\n${this.encoreGeree}${reste}\n\nLa crise sera close dans 7 jours. Les personnes qui ont bénéficié d'un dossier `
      + `ou y ont participé reçoivent un courriel avec un lien pour se faire envoyer leur rapport. Vous pouvez annuler d'ici là.`)) return;
    this.crisisService.proposerFermeture(crise.id).subscribe({
      next: (r) => {
        this.majCrise({ fermeture_proposee_le: r.fermeture_proposee_le, fermeture_prevue_le: r.fermeture_prevue_le });
        this.showSuccess(`Clôture proposée : ${r.personnes_prevenues} personne(s) prévenue(s)`
          + (r.courriels_en_echec ? `, ${r.courriels_en_echec} courriel(s) non parti(s)` : '') + '. Pensez à éditer le rapport de crise.');
      },
      error: (err) => this.showError(err.error?.error || 'La clôture n’a pas pu être proposée.'),
    });
  }

  annulerFermeture(): void {
    const crise = this.selectedCrisis;
    if (!crise || !confirm(`Annuler la clôture proposée de « ${crise.name} » ? La crise continue.`)) return;
    this.crisisService.annulerFermeture(crise.id).subscribe({
      next: () => { this.majCrise({ fermeture_proposee_le: null, fermeture_prevue_le: null }); this.showSuccess('Proposition de clôture annulée.'); },
      error: (err) => this.showError(err.error?.error || 'La proposition n’a pas pu être annulée.'),
    });
  }

  private majCrise(champs: Partial<Crisis>): void {
    this.selectedCrisis = { ...this.selectedCrisis!, ...champs };
    const idx = this.crises.findIndex(c => c.id === this.selectedCrisis!.id);
    if (idx !== -1) this.crises[idx] = this.selectedCrisis!;
  }

  cloturerCrisis(): void {
    const crise = this.selectedCrisis;
    if (crise) this.avecLeReste(crise.id, reste => this.pourToutes ? this.confirmerCloture(crise, reste) : this.terminerChezNous(crise, reste));
  }

  private confirmerCloture(crise: Crisis, reste: string): void {
    if (!confirm(`Clôturer TOUT DE SUITE la crise « ${crise.name} » ?\n\n${this.encoreGeree}${reste}\n\nPlus aucune institution, point ou délégation ne pourra y être ajouté.\n\n`
      + `Les rapports gardés sur le serveur et les liens envoyés aux habitants sont effacés à la clôture : éditez d'abord le rapport de crise. `
      + `Pour laisser à chacun le temps de récupérer le sien, préférez « Proposer la clôture » (7 jours).`)) {
      return;
    }
    this.crisisService.cloturer(crise.id).subscribe({
      next: () => {
        const close: Crisis = { ...crise, is_open: false, end_date: new Date().toISOString() };
        if (this.selectedCrisis?.id === crise.id) this.selectedCrisis = close;
        const idx = this.crises.findIndex(c => c.id === crise.id);
        if (idx !== -1) this.crises[idx] = close;
        this.showSuccess('Crise clôturée. Les rapports gardés sur le serveur ont été effacés.');
      },
      error: (err) => this.showError(err.error?.error || 'Impossible de clôturer cette crise.'),
    });
  }

  exportCrisis(): void {
    if (!this.selectedCrisis) return;
    const crisis = this.selectedCrisis;
    this.crisisService.export(crisis.id).subscribe({
      next: (blob) => {
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `crise-${crisis.name}-main-courante.zip`;
        a.click();
        window.URL.revokeObjectURL(url);
      },
      error: () => this.showError("Impossible d'exporter la main courante de cette crise."),
    });
  }

  reouvrirCrisis(): void {
    if (!this.selectedCrisis) return;
    if (!confirm(`Réouvrir la crise « ${this.selectedCrisis.name} » ?`)) {
      return;
    }
    this.crisisService.reouvrir(this.selectedCrisis.id).subscribe({
      next: () => {
        this.selectedCrisis = { ...this.selectedCrisis!, is_open: true, end_date: null };
        const idx = this.crises.findIndex(c => c.id === this.selectedCrisis!.id);
        if (idx !== -1) this.crises[idx] = this.selectedCrisis!;
        this.showSuccess('Crise réouverte.');
      },
      error: (err) => this.showError(err.error?.error || 'Impossible de réouvrir cette crise.'),
    });
  }

  // ── Suppression de crise ────────────────────────────────────
  supprimerCrisis(): void {
    if (!this.selectedCrisis) return;
    const crisis = this.selectedCrisis;

    if (!confirm(`Supprimer définitivement la crise « ${crisis.name} » ? Cette action supprime aussi toutes les institutions, points, délégations et dossiers qui y sont rattachés, et ne peut pas être annulée.`)) {
      return;
    }
    const saisie = prompt(`Pour confirmer, retapez le nom exact de la crise : « ${crisis.name} »`);
    if (saisie !== crisis.name) {
      if (saisie !== null) this.showError('Le nom saisi ne correspond pas : suppression annulée.');
      return;
    }

    this.crisisService.delete(crisis.id).subscribe({
      next: () => {
        this.crises = this.crises.filter(c => c.id !== crisis.id);
        this.closeModal();
        this.showSuccess(`Crise « ${crisis.name} » supprimée.`);
      },
      error: () => this.showError('Impossible de supprimer cette crise.'),
    });
  }

  /** Un admin peut désigner un responsable pour toute institution ; les autres, pour les leurs. */
  get selectableInstitutions(): Institution[] {
    return this.isAdminEffectif ? this.institutions : this.myInstitutions;
  }

  institutionName(id: string): string {
    return this.institutions.find(i => i.id === id)?.nom ?? id.slice(0, 8);
  }

  // ── Création rapide d'institution (depuis l'écran crise) ────────
  submitQuickCreateInstitution(): void {
    if (!this.quickCreateNom.trim() || !this.quickCreateTypeId) return;
    if (this.quickCreateMairie && !this.quickCreateCommune) return;
    const commune = this.quickCreateMairie ? this.quickCreateCommune : null;
    this.quickCreateSaving = true;
    this.institutionService.create({
      nom: this.quickCreateNom.trim(),
      type: this.quickCreateTypeId,
      actif: true,
      ...(commune ? { commune_code: commune.code, commune_nom: commune.name, commune_code_postal: commune.codePostal ?? null } : {}),
    }).subscribe({
      next: (created) => {
        this.reloadInstitutions();
        this.quickCreateSaving = false;
        this.quickCreateNom = '';
        this.quickCreateTypeId = null;
        this.quickCreateCommune = null;
        this.showQuickCreateInstitution = false;
        this.showSuccess(`Institution « ${created.nom} » créée — sélectionnable dans les listes ci-dessous.`);
      },
      error: (err) => {
        this.quickCreateSaving = false;
        this.showError(messageErreurServeur(err, "Impossible de créer cette institution."));
      },
    });
  }

  // ── Déclarer une institution actrice (thèmes + responsable) ────
  onActeurDirectInstitutionChange(id: string): void {
    this.acteurDirectInstitutionId = id || null;
    this.responsableContactId = null;
    this.acteurDirectContacts = [];
    if (!this.acteurDirectInstitutionId) { return; }
    // Demandés nommément, et seulement maintenant : on déclare actrice une institution dont on
    // n'est pas membre, donc ses contacts ne sont pas dans `allContacts`. L'endpoint renvoyait
    // auparavant la table entière à tout compte authentifié — voir ContactInstitutionService.
    // Si la réponse est vide (droits insuffisants, ou institution sans contact), le formulaire
    // garde ses deux autres voies : se désigner soi-même, ou inviter par email.
    this.contactService.getForInstitution(this.acteurDirectInstitutionId).subscribe({
      next: (contacts) => this.acteurDirectContacts = contacts.filter(c => c.actif),
      error: () => this.acteurDirectContacts = [],
    });
  }

  /** La collectivité vient aider ailleurs que chez elle (sa réserve communale, typiquement) :
   * sa commune n'entre pas dans la zone, et chaque mairie d'accueil donne son accord. */
  acteurDirectRenfort = false;

  toggleActeurDirectTheme(besoinId: string, checked: boolean): void {
    this.acteurDirectThemes = checked
      ? [...this.acteurDirectThemes, besoinId]
      : this.acteurDirectThemes.filter(id => id !== besoinId);
  }

  submitActeurDirect(): void {
    if (!this.selectedCrisis) return;
    if (!this.acteurDirectInstitutionId) { this.showError("Choisissez d'abord une institution."); return; }
    if (this.acteurDirectThemes.length === 0) { this.showError("Sélectionnez au moins un thème à l'écoute."); return; }

    const payload: any = {
      crise: this.selectedCrisis.id,
      institution: this.acteurDirectInstitutionId,
      type_implication: 'ACTEUR',
      themes: this.acteurDirectThemes,
      renfort: this.acteurDirectRenfort,
    };

    const me = this.authService.getCurrentUser();
    if (this.responsableMode === 'moi' && me) {
      payload.responsable = me.id;
    } else if (this.responsableMode === 'contact' && this.responsableContactId) {
      payload.responsable = this.responsableContactId;
    } else if (this.responsableMode === 'email' && this.responsableEmail.trim()) {
      payload.responsable_email = this.responsableEmail.trim();
    }

    this.implicationService.create(payload).subscribe({
      next: () => {
        this.reloadImplications();
        this.showSuccess('Institution déclarée actrice.');
        this.showActeurDirectForm = false;
      },
      error: (err) => this.showError(this.implicationErrorMessage(err, "Impossible d'enregistrer cette déclaration.")),
    });
  }

  /** Messages lisibles pour les erreurs courantes (dont l'unicité crise/institution/type). */
  private implicationErrorMessage(err: any, fallback: string): string {
    const nonFieldErrors: string[] = err?.error?.non_field_errors ?? [];
    if (nonFieldErrors.some(m => typeof m === 'string' && m.includes('must make a unique set'))) {
      return 'Cette institution est déjà déclarée sur cette crise (voir la liste ci-dessus).';
    }
    const themesErrors: string[] = err?.error?.themes ?? [];
    if (themesErrors.length > 0) return themesErrors[0];
    return err?.error?.detail || fallback;
  }

  // ── Je suis impliqué ─────────────────────────────────────────
  submitImplique(): void {
    if (!this.selectedCrisis || this.impliqueForm.invalid) { this.impliqueForm.markAllAsTouched(); return; }
    const { institution, commentaire, territoire_partiel } = this.impliqueForm.value;
    const criseId = this.selectedCrisis.id;
    this.implicationService.create({
      crise: criseId,
      institution,
      type_implication: 'IMPLIQUE',
      commentaire: commentaire || undefined,
      territoire_partiel: !!territoire_partiel,
    }).subscribe({
      next: () => {
        this.reloadImplications();
        this.showImpliqueForm = false;
        this.impliqueForm.patchValue({ territoire_partiel: false });
        if (territoire_partiel) {
          this.showSuccess('Institution déclarée impliquée. Dessinez maintenant la zone concernée.');
          this.rechargerCriseOuverte(criseId, () => this.ouvrirAjoutDeZone());
        } else {
          this.showSuccess('Institution déclarée impliquée.');
          // Le serveur a ajouté la commune à la zone ; le contour, lui, se compose ici.
          this.rechargerCriseOuverte(criseId, crise => {
            // Crise départementale ou plus : son contour ne change pas quand une commune la rejoint.
            if (crise.zone_communes?.length && !crise.zone_departements?.length) {
              this.recomputeAndSaveZoneSecteurs(crise.zone_communes ?? [], crise.zone_departements ?? []);
            }
          });
        }
      },
      error: (err) => this.showError(this.implicationErrorMessage(err, "Impossible d'enregistrer cette déclaration.")),
    });
  }

  retirerImplication(implication: ImplicationInstitution): void {
    const nom = implication.institution_nom || 'cette institution';
    if (!confirm(`Retirer la déclaration de ${nom} sur cette crise ? Elle n'y interviendra plus.`)) return;
    this.implicationService.delete(implication.id).subscribe({
      next: () => { this.reloadImplications(); this.showSuccess('Déclaration retirée.'); },
      error: () => this.showError('Erreur lors du retrait.'),
    });
  }

  /** Même fenêtre que depuis la cellule de crise : accepter une institution, c'est lui ouvrir
   * un territoire, et ce territoire se choisit. Deux écrans valident, un seul geste. */
  implicationAAccepter: ImplicationInstitution | null = null;

  validerImplication(implication: ImplicationInstitution): void {
    this.implicationAAccepter = implication;
  }

  onImplicationAcceptee(): void {
    const nom = this.implicationAAccepter?.institution_nom;
    this.implicationAAccepter = null;
    this.reloadImplications();
    this.showSuccess(`Déclaration de ${nom} validée.`);
  }

  /** « 2 communes acceptées · 1 en attente » — vide quand la déclaration ne dépend d'aucun
   * accord, ou qu'elle vaut pour toute la crise. */
  resumeAccord(implication: ImplicationInstitution): string {
    const accord = implication.accord;
    if (!accord || accord.toute_la_crise) return '';
    if (accord.acceptees + accord.refusees + accord.en_attente <= 1) return '';
    const morceaux: string[] = [];
    const pluriel = (n: number, mot: string) => `${n} ${mot}${n > 1 ? 's' : ''}`;
    if (accord.acceptees) morceaux.push(`${pluriel(accord.acceptees, 'commune')} d'accord`);
    if (accord.en_attente) morceaux.push(`${accord.en_attente} en attente`);
    if (accord.refusees) morceaux.push(`${accord.refusees} refus`);
    return morceaux.join(' · ');
  }

  refuserImplication(implication: ImplicationInstitution): void {
    const nom = implication.institution_nom || 'cette institution';
    if (!confirm(`Refuser la déclaration de ${nom} pour votre territoire ?`)) return;
    this.implicationService.refuser(implication.id).subscribe({
      next: () => { this.reloadImplications(); this.showSuccess(`Déclaration de ${implication.institution_nom} refusée pour votre territoire.`); },
      error: () => this.showError('Impossible de refuser cette déclaration.'),
    });
  }

  /** Déclarant, contact de l'institution ou admin (ImplicationInstitutionViewSet._can_manage). */
  canManageImplication(implication: ImplicationInstitution): boolean {
    if (this.isAdmin) return true;
    if (this.isMine(implication)) return true;
    return this.myInstitutions.some(i => i.id === implication.institution);
  }

  // Classement « quoi + pour qui » (27/11/2026) : une association équestre écoute « Transport »
  // pour les animaux, équidés seulement.
  readonly LIBELLES_BENEFICIAIRE = LIBELLES_BENEFICIAIRE;
  readonly CATEGORIES_ANIMAUX = CATEGORIES_ANIMAUX;
  readonly beneficiairesEcoute = Object.keys(LIBELLES_BENEFICIAIRE) as Beneficiaire[];

  basculerEcoute(implication: ImplicationInstitution, champ: 'beneficiaires_ecoutes' | 'categories_animaux_ecoutees',
                 valeur: string, coche: boolean): void {
    const actuel = implication[champ] ?? [];
    const liste = coche ? [...actuel, valeur] : actuel.filter(v => v !== valeur);
    const maj: Partial<ImplicationInstitutionPayload> = { [champ]: liste };
    if (champ === 'beneficiaires_ecoutes' && !liste.includes('ANIMAUX')) maj.categories_animaux_ecoutees = [];
    this.implicationService.update(implication.id, maj).subscribe({
      next: (updated) => {
        const idx = this.implications.findIndex(i => i.id === updated.id);
        if (idx !== -1) this.implications[idx] = updated;
        this.showSuccess('Écoute mise à jour.');
      },
      error: (err) => this.showError(this.implicationErrorMessage(err, 'Impossible de modifier l\'écoute.')),
    });
  }

  toggleImplicationTheme(implication: ImplicationInstitution, besoinId: string, checked: boolean): void {
    const current = implication.themes ?? [];
    const themes = checked ? [...current, besoinId] : current.filter(id => id !== besoinId);
    this.implicationService.update(implication.id, { themes }).subscribe({
      next: (updated) => {
        const idx = this.implications.findIndex(i => i.id === updated.id);
        if (idx !== -1) this.implications[idx] = updated;
        this.showSuccess('Thèmes mis à jour.');
      },
      error: (err) => this.showError(this.implicationErrorMessage(err, 'Impossible de modifier les thèmes.')),
    });
  }

  // ── Je suis acteur (point opérationnel) ─────────────────────
  openPointModal(point: PointOperationnel | null): void {
    this.editingPoint = point;
    this.pointModalOpen = true;
  }

  onPointModalClosed(): void {
    this.pointModalOpen = false;
    this.editingPoint = null;
  }

  onPointSaved(_point: PointOperationnel): void {
    this.reloadPoints();
    this.reloadImplications();
    this.showSuccess(this.editingPoint ? 'Point opérationnel modifié.' : 'Point opérationnel créé, institution déclarée acteur.');
    this.pointModalOpen = false;
    this.editingPoint = null;
  }

  retirerPoint(point: PointOperationnel): void {
    // La suppression emporte tout ce qui est rattaché au point, sans retour possible.
    if (!confirm(`Supprimer le point « ${point.nom} » ?\n\nSon inventaire, son registre des présences, `
      + "les disponibilités et les affectations de son équipe seront supprimés avec lui. Ce geste est définitif.")) return;
    this.pointService.delete(point.id).subscribe({
      next: () => { this.reloadPoints(); this.showSuccess('Point opérationnel retiré.'); },
      error: () => this.showError('Erreur lors du retrait.'),
    });
  }

  /** Le backend autorise tout acteur institutionnel : « admin ou moi-même » suffit ici. */
  canManagePoint(point: PointOperationnel): boolean {
    return this.isAdmin || this.isMine(point) || this.gere;
  }

  // ── Délégation de compétence par secteur ───────────────────────
  resetDelegationForm(): void {
    this.showDelegationForm = false;
    this.delegationSourceId = null;
    this.delegationCibleId = null;
    this.delegationCompetenceId = null;
    this.delegationCompetenceLabel = '';
    this.delegationRestreindre = false;
    this.delegationDepartements = [];
    this.delegationCommunes = [];
    this.delegationDepartementNoms = {};
    this.delegationCommuneNoms = {};
    this.delegationCommunePostaux = {};
    this.delegationZoneWkt = null;
  }

  onDelegationCompetenceSelected(item: Competence): void {
    this.delegationCompetenceId = item.id;
    this.delegationCompetenceLabel = item.nom;
  }

  addDelegationDepartement(dept: { code: string; name: string }): void {
    if (this.delegationDepartements.includes(dept.code)) return;
    this.delegationDepartements = [...this.delegationDepartements, dept.code];
    this.delegationDepartementNoms[dept.code] = dept.name;
  }

  removeDelegationDepartement(code: string): void {
    this.delegationDepartements = this.delegationDepartements.filter(c => c !== code);
  }

  addDelegationCommune(commune: Commune): void {
    if (this.delegationCommunes.includes(commune.code)) return;
    this.delegationCommunes = [...this.delegationCommunes, commune.code];
    this.delegationCommuneNoms[commune.code] = commune.name;
    if (commune.codePostal) this.delegationCommunePostaux[commune.code] = commune.codePostal;
  }

  removeDelegationCommune(code: string): void {
    this.delegationCommunes = this.delegationCommunes.filter(c => c !== code);
  }

  onDelegationZoneChange(wkt: string | null): void {
    this.delegationZoneWkt = wkt;
  }

  submitDelegation(): void {
    if (!this.selectedCrisis) return;
    if (!this.delegationSourceId) { this.showError("Choisissez l'institution qui délègue."); return; }
    if (!this.delegationCibleId) { this.showError("Choisissez l'institution bénéficiaire (acteur sur cette crise)."); return; }
    if (!this.delegationCompetenceId) { this.showError('Choisissez une compétence à déléguer (dans la liste, ou créez-la).'); return; }

    const payload: any = {
      crise: this.selectedCrisis.id,
      institution_source: this.delegationSourceId,
      institution_cible: this.delegationCibleId,
      competence: this.delegationCompetenceId,
    };

    if (this.delegationRestreindre) {
      if (this.delegationDepartements.length) payload.departements = this.delegationDepartements;
      if (this.delegationCommunes.length) payload.communes = this.delegationCommunes;
      if (this.delegationZoneWkt) payload.zone_precise = this.delegationZoneWkt;
    }

    this.delegationService.create(payload).subscribe({
      next: () => {
        this.reloadDelegations();
        this.showSuccess('Compétence déléguée.');
        this.resetDelegationForm();
      },
      error: (err) => this.showError(
        err.error?.institution_source?.[0] || err.error?.institution_cible?.[0] || err.error?.crise?.[0]
        || "Impossible d'enregistrer cette délégation."
      ),
    });
  }

  canManageDelegation(delegation: DelegationCompetence): boolean {
    if (this.isAdmin) return true;
    return this.myInstitutions.some(i => i.id === delegation.institution_source);
  }

  retirerDelegation(delegation: DelegationCompetence): void {
    if (!confirm(`Retirer la délégation « ${delegation.competence_libelle} » vers ${delegation.institution_cible_nom} ?`)) return;
    this.delegationService.delete(delegation.id).subscribe({
      next: () => { this.reloadDelegations(); this.showSuccess('Délégation retirée.'); },
      error: () => this.showError('Erreur lors du retrait.'),
    });
  }

  isMine(item: { utilisateur?: string | null; responsable?: string | null }): boolean {
    const me = this.authService.getCurrentUser();
    if (!me) return false;
    return item.utilisateur === me.id || item.responsable === me.id;
  }

  private showSuccess(msg: string): void {
    this.successMessage = msg;
    setTimeout(() => this.successMessage = '', 3000);
  }

  private chargerReferents(crisis: Crisis): void {
    this.referents = [];
    if (!crisis.id) { return; }
    this.referentsChargement = true;
    this.crisisService.referents(crisis.id).subscribe({
      next: (liste) => { this.referents = liste; this.referentsChargement = false; },
      // Silencieux : le reste de la fiche reste utile sans cette liste, et une erreur
      // afficherait une alarme pour une information d'appoint.
      error: () => { this.referents = []; this.referentsChargement = false; },
    });
  }

  private showError(msg: string): void {
    this.errorMessage = msg;
    setTimeout(() => this.errorMessage = '', 5000);
  }

  fmtDate(d?: string): string {
    if (!d) return '—';
    return new Date(d).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
  }
}
