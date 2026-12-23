import { RETOUR_STANDARD, SaisieStandard, lireSaisieStandard, marquerSaisieStandard, nouvelleSaisiePourAutrui } from '../../../shared/utils/saisie-standard';
import { Component, HostListener, OnInit } from '@angular/core';
import { FormBuilder, FormGroup, ReactiveFormsModule, Validators, FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { InformationService } from '../../../services/information.service';
import { DeclarationSecuriteService } from '../../../services/declaration-securite.service';
import { PointOperationnelService } from '../../../services/point-operationnel.service';
import { Router } from '@angular/router';
import { CrisisService } from '../../../services/crisis.service';
import { Crisis } from '../../../shared/models/crisis.model';
import { InformationType } from '../../../shared/models/information.model';
import { AuthService } from '../../../auth/services/auth.service';
import { GeolocationService } from '../../../services/geolocation.service';
import { AddressPickerComponent } from '../../../shared/components/common/address-picker/address-picker.component';
import { TagSearchInputComponent } from '../../../shared/components/common/tag-search-input/tag-search-input.component';
import { AddressResult } from '../../../shared/models/address-result.model';
import { CentreAccueilPublic } from '../../../shared/models/point-operationnel.model';
import { BandeauUrgenceComponent } from '../../../shared/components/public/bandeau-urgence/bandeau-urgence.component';
import { RgpdNoticeComponent } from '../../../shared/components/public/rgpd-notice/rgpd-notice.component';
import { ValidationSummaryComponent } from '../../../shared/components/public/validation-summary/validation-summary.component';
import { CriseLieuThemeComponent } from '../../../shared/components/public/crise-lieu-theme/crise-lieu-theme.component';

enum StateForm {
  DeclareSafe,
  OtherDeclaration
}

import { titreDepot } from '../../../shared/utils/titre-depot.util';
import { MOTIF_TELEPHONE, completerIndicatif } from '../../../shared/utils/motif-telephone';
import { allegerPhoto, identifiantClient, messageEchecEnvoi } from '../../../shared/utils/envoi-public';
@Component({
  selector: 'app-other-declaration-form',
  standalone: true,
  imports: [ReactiveFormsModule, CommonModule, FormsModule, AddressPickerComponent, TagSearchInputComponent, RgpdNoticeComponent, BandeauUrgenceComponent, ValidationSummaryComponent, CriseLieuThemeComponent],
  templateUrl: './other-declaration-form.component.html',
  styleUrl: './other-declaration-form.component.scss'
})
export class OtherDeclarationFormComponent implements OnInit {
  declareSafeForm!: FormGroup;
  otherInformationForm!: FormGroup;
  selectedFile: File | null = null;
  fileName: string = 'Select';
  StateForm = StateForm;
  state: StateForm = StateForm.DeclareSafe;

  // --- Envoi ---------------------------------------------------------------------------------
  /** Vrai dès l'appui sur « Enregistrer » et jusqu'à l'issue : chaque appui de plus créait une
   * déclaration de plus (et doublait le compte des personnes cherchant un centre). */
  envoiEnCours = false;
  /** Ce qui s'est passé quand l'envoi a échoué, affiché au-dessus du bouton. */
  erreurEnvoi = '';
  /** Tirés à l'ouverture, renvoyés à chaque essai : le serveur peut y reconnaître une
   * déclaration ou un signalement déjà reçu. */
  private readonly identifiantSecurite = identifiantClient();
  private readonly identifiantSignalement = identifiantClient();
  private depotTermine = false;
  /** Remplaçable dans les essais : la vraie réduction décode l'image dans le navigateur. */
  alleger: (fichier: File) => Promise<File> = fichier => allegerPhoto(fichier);

  /** Recharger ou quitter la page efface toute la saisie : le navigateur demande confirmation
   * tant qu'un formulaire commencé n'est pas parti. */
  @HostListener('window:beforeunload', ['$event'])
  avantDeQuitter(evenement: Event): void {
    const commence = this.declareSafeForm?.dirty || this.otherInformationForm?.dirty;
    if (commence && !this.depotTermine) evenement.preventDefault();
  }

  /** L'échec d'un envoi, dit à la personne : la cause quand elle est passagère, sinon le motif
   * donné par le serveur. */
  private echecEnvoi(err: unknown): void {
    this.envoiEnCours = false;
    this.erreurEnvoi = messageEchecEnvoi(err) ?? this.extractApiErrorMessage(err);
  }

  latitude: number | null = null;
  longitude: number | null = null;

  selectedAddressOther: AddressResult | null = null;
  selectedAddressSafe: AddressResult | null = null;

  onAddressSelectedOther(addr: AddressResult | null): void {
    this.selectedAddressOther = addr;
  }

  /**
   * Lieu choisi dans l'étape « crise, lieu, thèmes » : il suffit à localiser le signalement.
   * Le second sélecteur d'adresse plus bas restait affiché, vide et marqué obligatoire, et
   * faisait saisir deux fois la même adresse (constaté le 21/11/2026).
   */
  lieuChoisiEnHaut = false;
  onLieuSelectionneOther(addr: AddressResult | null): void {
    this.lieuChoisiEnHaut = !!addr;
    this.onAddressSelectedOther(addr);
  }

  onAddressSelectedSafe(addr: AddressResult | null): void {
    this.selectedAddressSafe = addr;
  }

  crisisOptions: { value: string; label: string }[] = [];
  filteredCrisisOptions: { value: string; label: string }[] = [];
  crisisSearch: string = 'Aucune crise en rapport';
  showCrisisDropdown: boolean = false;

  // Centres d'accueil de la crise choisie, pour « Je suis en sécurité » (EN_CENTRE ou BESOIN_CENTRE).
  centresAccueil: CentreAccueilPublic[] = [];

  showCentrePopup = false;
  userLatitude: number | null = null;
  userLongitude: number | null = null;
  locatingUser = false;

  selectedInformationType: InformationType | null = null;

  // Étape « crise + lieu + thèmes à l'écoute », pour « Autre information » seulement.
  criseSelectionneeOther: Crisis | null = null;
  typesSignalementAutorises: string[] = [];
  informationTypeOptions: InformationType[] = [];

  onCriseSelectionneeOther(crise: Crisis | null): void {
    this.criseSelectionneeOther = crise;
    this.otherInformationForm.patchValue({ crisisId: crise?.id || '' });
  }

  onTypesAutorisesOther(typeIds: string[]): void {
    this.typesSignalementAutorises = typeIds;
    if (this.selectedInformationType && !typeIds.includes(this.selectedInformationType.id)) {
      this.selectedInformationType = null;
    }
  }

  get informationTypeOptionsFiltrees(): InformationType[] {
    return this.informationTypeOptions.filter(t => this.typesSignalementAutorises.includes(t.id));
  }

  onOtherInformationTypeSelect(id: string): void {
    this.selectedInformationType = this.informationTypeOptions.find(t => t.id === id) || null;
  }

  // Position + azimut capturés à la prise de photo, prioritaires sur l'adresse saisie.
  capturedLatitude: number | null = null;
  capturedLongitude: number | null = null;
  capturedAzimuth: number | null = null;
  private locationPromise: Promise<{ latitude: number; longitude: number } | null> | null = null;
  private azimuthPromise: Promise<number | null> | null = null;

  constructor(
    private formBuilder: FormBuilder,
    private router: Router,
    private informationService: InformationService,
    private declarationSecuriteService: DeclarationSecuriteService,
    private pointOperationnelService: PointOperationnelService,
    private crisisService: CrisisService,
    private authService: AuthService,
    private geolocationService: GeolocationService
  ) {}

  /** Non nul quand le standard de crise remplit ce formulaire pour quelqu'un qui téléphone. */
  saisieStandard: SaisieStandard | null = null;

  /** La case n'est proposée qu'aux comptes de collectivité ou de structure. */
  get peutSaisirPourAutrui(): boolean { return !!this.authService.isInstitutionalEffective?.(); }

  /** Coche ou décoche « enregistré par la collectivité à la demande de la personne ». */
  definirPourAutrui(coche: boolean): void {
    this.saisieStandard = coche ? nouvelleSaisiePourAutrui() : null;
    const f = this.otherInformationForm;
    const moi = this.authService.getCurrentUser();
    // Ses coordonnées, pas les miennes ; et l'inverse quand on décoche.
    f.patchValue(coche ? { lastName: '', firstName: '', email: '', phoneNumber: '' }
      : { lastName: moi?.last_name ?? '', firstName: moi?.first_name ?? '', email: moi?.email ?? '', phoneNumber: moi?.phone_number ?? '' });
    f.get('email')?.setValidators(coche ? [Validators.email] : [Validators.required, Validators.email]);
    f.get('email')?.updateValueAndValidity();
  }

  ngOnInit(): void {
    this.saisieStandard = lireSaisieStandard(this.authService);
    this.initForm();
    this.loadActiveCrises();
    this.informationService.getTypes().subscribe({
      next: (types) => { this.informationTypeOptions = types; },
      error: () => {},
    });
  }

  informationTypeSearchFn = (q: string) => this.informationService.searchTypes(q);
  informationTypeCreateFn = (type: string) => this.informationService.createType(type);

  onInformationTypeSelected(item: InformationType): void {
    this.selectedInformationType = item;
  }

  /** Lance GPS + boussole depuis le geste utilisateur (exigé par iOS), puis l'appareil photo ;
   * les captures tournent en parallèle. */
  capturePhotoWithLocation(fileInput: HTMLInputElement): void {
    this.locationPromise = this.geolocationService.requestLocation().catch(() => null);
    this.azimuthPromise = this.geolocationService.getCurrentAzimuth();
    fileInput.click();
  }

  loadActiveCrises(): void {
    this.crisisService.getAll().subscribe({
      next: (crises: Crisis[]) => {
        this.crisisOptions.push({
          value: '',
          label: 'Aucune crise en rapport'
        });
        
        crises.forEach(crisis => {
          this.crisisOptions.push({
            value: crisis.id!,
            // Une crise d'essai doit se lire comme telle là où l'habitant la choisit.
            label: (crisis.essai ? '[EXERCICE] ' : '') + crisis.name
          });
        });
        
        this.filteredCrisisOptions = [...this.crisisOptions];
      },
      error: (err) => console.error('Erreur chargement crises:', err)
    });
  }

  initForm(): void {
    // Comme la demande d'aide : une personne connectée n'a pas à retaper ses coordonnées
    // (sauf saisie par le standard pour quelqu'un qui téléphone).
    const moi = this.saisieStandard ? null : this.authService.getCurrentUser();
    this.declareSafeForm = this.formBuilder.group({
      crisisId: ['', Validators.required],
      situation: ['RELOGE', Validators.required],
      typeDeclarant: ['PERSONNE_SEULE', Validators.required],
      lastName: [moi?.last_name ?? '', Validators.required],
      firstName: [moi?.first_name ?? '', Validators.required],
      phoneNumber: [moi?.phone_number ?? '', [Validators.required, Validators.pattern(MOTIF_TELEPHONE)]],
      email: [moi?.email ?? '', [Validators.required, Validators.email]],
      nombreAdultes: [1, [Validators.required, Validators.min(1)]],
      nombreEnfants: [0, [Validators.required, Validators.min(0)]],
      centreAccueil: [''],
      regimeAlimentaire: [false],
    });

    this.otherInformationForm = this.formBuilder.group({
      crisisId: [''],
      description: ['', [Validators.required, Validators.minLength(10)]],
      addressVisible: [false],
      image: [null],
      lastName: [moi?.last_name ?? '', Validators.required],
      firstName: [moi?.first_name ?? '', Validators.required],
      phoneNumber: [moi?.phone_number ?? '', [Validators.required, Validators.pattern(MOTIF_TELEPHONE)]],
      email: [moi?.email ?? '', this.saisieStandard ? [Validators.email] : [Validators.required, Validators.email]],
    });
  }

  onDeclareSafe(): void {
    this.state = StateForm.DeclareSafe;
    this.fileName = 'Select'; // Reset file selection
    this.formErrors = [];
    this.erreurEnvoi = '';
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  onOtherDeclaration(): void {
    this.state = StateForm.OtherDeclaration;
    this.fileName = 'Select'; // Reset file selection
    this.formErrors = [];
    this.erreurEnvoi = '';
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  async onFileSelected(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    if (input.files && input.files[0]) {
      this.selectedFile = input.files[0];
      this.fileName = this.selectedFile.name;

      // Vérifier le type de fichier
      const validTypes = ['image/jpeg', 'image/jpg', 'image/png', 'image/gif'];
      if (!validTypes.includes(this.selectedFile.type)) {
        alert('Veuillez sélectionner une image valide (JPEG, PNG, GIF)');
        this.selectedFile = null;
        this.fileName = 'Select';
        return;
      }

      // Une photo lourde est réduite plutôt que refusée (un téléphone récent dépasse couramment
      // 5 Mo) ; elle n'est refusée que si elle reste trop lourde.
      this.selectedFile = await this.alleger(this.selectedFile);
      if (this.selectedFile.size > 5 * 1024 * 1024) {
        alert('Cette image dépasse 5 Mo et n\'a pas pu être réduite : choisissez-en une autre.');
        this.selectedFile = null;
        this.fileName = 'Select';
        return;
      }

      if (this.state === StateForm.DeclareSafe) {
        this.declareSafeForm.patchValue({ image: this.selectedFile });
      } else if (this.state === StateForm.OtherDeclaration) {
        this.otherInformationForm.patchValue({ image: this.selectedFile });

        // Récupère position/azimut lancés au clic sur « Prendre une photo ».
        if (this.locationPromise) {
          const [coords, azimuth] = await Promise.all([
            this.locationPromise,
            this.azimuthPromise ?? Promise.resolve(null)
          ]);
          if (coords) {
            this.capturedLatitude = coords.latitude;
            this.capturedLongitude = coords.longitude;
          }
          this.capturedAzimuth = azimuth;
        }
      }
    }
  }

  onCrisisSearchChange(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.crisisSearch = input.value;
    this.filteredCrisisOptions = this.crisisOptions.filter(crisis =>
      crisis.label.toLowerCase().includes(this.crisisSearch.toLowerCase())
    );
    this.showCrisisDropdown = true;
  }

  selectCrisis(crisis: { value: string; label: string }): void {
    this.crisisSearch = crisis.label;
    const form = this.state === StateForm.DeclareSafe ? this.declareSafeForm : this.otherInformationForm;
    form.patchValue({ crisisId: crisis.value });
    this.showCrisisDropdown = false;

    if (this.state === StateForm.DeclareSafe) {
      this.loadCentresAccueil(crisis.value);
    }
  }

  /** Centres d'accueil de la crise choisie, via l'endpoint public (formulaire ouvert à tous). */
  private loadCentresAccueil(crisisId: string): void {
    this.declareSafeForm.patchValue({ centreAccueil: '' });
    this.centresAccueil = [];
    if (!crisisId) return;
    this.pointOperationnelService.getCentresAccueilPublics(crisisId).subscribe({
      next: (centres) => { this.centresAccueil = centres; },
      error: () => { this.centresAccueil = []; },
    });
  }

  get situationChoisie(): string {
    return this.declareSafeForm.get('situation')?.value;
  }

  /** Une position captée vaut une adresse saisie. */
  hasLocationForOther(): boolean {
    return !!this.selectedAddressOther || (this.capturedLatitude != null && this.capturedLongitude != null);
  }

  // Résumé des erreurs au-dessus du bouton d'envoi, recalculé à chaque tentative.
  formErrors: string[] = [];

  private declareSafeValidationErrors(): string[] {
    const errors: string[] = [];
    const f = this.declareSafeForm;
    if (f.get('crisisId')?.invalid) errors.push('Choisissez la crise concernée.');
    if (f.get('lastName')?.invalid) errors.push('Le nom est obligatoire.');
    if (f.get('firstName')?.invalid) errors.push('Le prénom est obligatoire.');
    if (f.get('phoneNumber')?.invalid) errors.push('Le téléphone est obligatoire et doit être valide.');
    if (f.get('email')?.invalid) errors.push('L\'email est obligatoire et doit être valide.');
    if (f.get('nombreAdultes')?.invalid) errors.push('Le nombre d\'adultes doit être renseigné.');
    if (f.get('nombreEnfants')?.invalid) errors.push('Le nombre d\'enfants doit être renseigné.');
    if (this.situationChoisie === 'EN_CENTRE' && !f.get('centreAccueil')?.value) {
      errors.push("Choisissez un centre d'accueil dans la liste.");
    }
    return errors;
  }

  private otherInformationValidationErrors(): string[] {
    const errors: string[] = [];
    const f = this.otherInformationForm;
    if (!f.get('crisisId')?.value) errors.push('Choisissez la crise concernée.');
    if (!this.selectedInformationType) errors.push('Sélectionnez un type de signalement à l\'écoute.');
    if (f.get('description')?.invalid) errors.push('La description est obligatoire (10 caractères minimum).');
    if (!this.hasLocationForOther()) errors.push('Sélectionnez une adresse, ou prenez une photo géolocalisée.');
    if (f.get('lastName')?.invalid) errors.push('Le nom est obligatoire.');
    if (f.get('firstName')?.invalid) errors.push('Le prénom est obligatoire.');
    if (f.get('phoneNumber')?.invalid) errors.push('Le téléphone est obligatoire et doit être valide.');
    if (f.get('email')?.invalid) errors.push('L\'email est obligatoire et doit être valide.');
    return errors;
  }

  onSubmit(): void {
    if (this.envoiEnCours) return;
    if (this.state === StateForm.DeclareSafe) {
      this.declareSafeForm.markAllAsTouched();
      this.formErrors = this.declareSafeValidationErrors();
      if (this.formErrors.length > 0) return;
      this.submitDeclareSafeForm();
    } else {
      Object.keys(this.otherInformationForm.controls).forEach(key => {
        this.otherInformationForm.get(key)?.markAsTouched();
      });
      this.formErrors = this.otherInformationValidationErrors();
      if (this.formErrors.length > 0) return;

      if (this.capturedLatitude != null && this.capturedLongitude != null) {
        this.latitude = this.capturedLatitude;
        this.longitude = this.capturedLongitude;
      } else {
        this.latitude = this.selectedAddressOther!.latitude;
        this.longitude = this.selectedAddressOther!.longitude;
      }
      this.submitOtherInformationForm();
    }
  }

  private submitDeclareSafeForm(): void {
    const situation = this.situationChoisie;
    const typeDeclarant = this.declareSafeForm.get('typeDeclarant')?.value;
    const payload: any = {
      situation,
      type_declarant: typeDeclarant,
      nom_referent: this.declareSafeForm.get('lastName')?.value,
      prenom_referent: this.declareSafeForm.get('firstName')?.value,
      // Email retenu comme contact, le téléphone reste dans le commentaire.
      contact_referent: this.declareSafeForm.get('email')?.value,
      nombre_adultes: typeDeclarant === 'PERSONNE_SEULE' ? 1 : this.declareSafeForm.get('nombreAdultes')?.value,
      nombre_enfants: typeDeclarant === 'PERSONNE_SEULE' ? 0 : this.declareSafeForm.get('nombreEnfants')?.value,
      commentaire: `Téléphone : ${this.declareSafeForm.get('phoneNumber')?.value}`,
      crise: this.declareSafeForm.get('crisisId')?.value,
      identifiant_client: this.identifiantSecurite,
    };

    if (this.selectedAddressSafe) {
      payload.location = JSON.stringify({
        type: 'Point',
        coordinates: [this.selectedAddressSafe.longitude, this.selectedAddressSafe.latitude],
      });
      if (this.selectedAddressSafe.citycode) {
        payload.commune_code = this.selectedAddressSafe.citycode;
      }
    }

    if (situation === 'EN_CENTRE') {
      payload.centre_accueil = this.declareSafeForm.get('centreAccueil')?.value;
      payload.regime_alimentaire_specifique = this.declareSafeForm.get('regimeAlimentaire')?.value;
    }

    this.envoiEnCours = true;
    this.erreurEnvoi = '';
    this.declarationSecuriteService.create(payload).subscribe({
      next: () => {
        this.depotTermine = true;
        if (situation === 'BESOIN_CENTRE') {
          // Pas de redirection : le popup « trouver un centre » propose d'abord des suggestions.
          this.openCentrePopup();
        } else {
          this.router.navigate(['/depot-enregistre'], { queryParams: { type: 'securite' } });
        }
      },
      error: (err) => this.echecEnvoi(err)
    });
  }

  /** Affiche la raison précise d'un refus (validate_crisis_open). */
  private extractApiErrorMessage(err: any): string {
    const body = err?.error;
    if (!body) {
      return 'Une erreur technique est survenue. Veuillez réessayer.';
    }
    if (typeof body === 'string') {
      return body;
    }
    if (typeof body.detail === 'string') {
      return body.detail;
    }
    if (typeof body.error === 'string') {
      return body.error;
    }
    const firstKey = Object.keys(body)[0];
    if (firstKey) {
      const value = body[firstKey];
      const message = Array.isArray(value) ? value[0] : value;
      if (typeof message === 'string') {
        return message;
      }
    }
    return 'Une erreur technique est survenue. Veuillez réessayer.';
  }

  // ── Popup "trouver un centre d'accueil" (situation BESOIN_CENTRE) ────────────

  openCentrePopup(): void {
    this.showCentrePopup = true;
    if (this.userLatitude == null && !this.locatingUser) {
      this.locatingUser = true;
      this.geolocationService.requestLocation()
        .then(coords => {
          this.userLatitude = coords.latitude;
          this.userLongitude = coords.longitude;
        })
        .catch(() => { /* géolocalisation refusée/indisponible : tri par distance simplement désactivé */ })
        .finally(() => { this.locatingUser = false; });
    }
  }

  closeCentrePopup(): void {
    this.showCentrePopup = false;
    this.router.navigate(['/accueil']);
  }

  /** Tri par distance si la position est connue, sinon ordre du serveur. */
  get centresTries(): (CentreAccueilPublic & { distanceKm: number | null; sature: boolean })[] {
    return this.centresAccueil
      .map(c => ({
        ...c,
        distanceKm: this.distanceKm(c.latitude, c.longitude),
        sature: c.capacite_accueil != null && c.personnes_presentes >= c.capacite_accueil,
      }))
      .sort((a, b) => (a.distanceKm ?? Infinity) - (b.distanceKm ?? Infinity));
  }

  private distanceKm(lat: number | null, lon: number | null): number | null {
    if (lat == null || lon == null || this.userLatitude == null || this.userLongitude == null) return null;
    const R = 6371;
    const dLat = (lat - this.userLatitude) * Math.PI / 180;
    const dLon = (lon - this.userLongitude) * Math.PI / 180;
    const a = Math.sin(dLat / 2) ** 2 +
      Math.cos(this.userLatitude * Math.PI / 180) * Math.cos(lat * Math.PI / 180) *
      Math.sin(dLon / 2) ** 2;
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    return Math.round(R * c * 10) / 10;
  }

  navigationLink(centre: CentreAccueilPublic): string | null {
    if (centre.latitude == null || centre.longitude == null) return null;
    return `https://www.google.com/maps/dir/?api=1&destination=${centre.latitude},${centre.longitude}`;
  }

  private submitOtherInformationForm(): void {
    const formData = new FormData();

    formData.append('title', titreDepot(this.selectedInformationType?.type, this.selectedAddressOther?.city)); // la description reste à part
    formData.append('first_name_information', this.otherInformationForm.get('firstName')?.value);
    formData.append('last_name_information', this.otherInformationForm.get('lastName')?.value);
    formData.append('email_information', this.otherInformationForm.get('email')?.value ?? '');
    marquerSaisieStandard(formData, this.saisieStandard);
    formData.append('phone_information', completerIndicatif(this.otherInformationForm.get('phoneNumber')?.value, this.selectedAddressOther?.citycode));

    const localisation = {
      type: 'Point',
      coordinates: [this.longitude, this.latitude]
    };
    formData.append('location', JSON.stringify(localisation));

    if (this.selectedAddressOther?.citycode) {
      formData.append('commune_code', this.selectedAddressOther.citycode);
    }

    if (this.capturedAzimuth != null) {
      formData.append('azimuth', String(this.capturedAzimuth));
    }

    if (this.selectedFile) {
      formData.append('photo', this.selectedFile);
    }

    formData.append('status', 'DISPONIBLE');
    // selectedInformationType déjà vérifié non-nul par onSubmit() (voir otherInformationValidationErrors).
    formData.append('information_type', this.selectedInformationType!.id);

    // Crise (nullable)
    const crisisId = this.otherInformationForm.get('crisisId')?.value;
    if (crisisId) {
      formData.append('crisis', crisisId);
    }

    formData.append('identifiant_client', this.identifiantSignalement);

    this.envoiEnCours = true;
    this.erreurEnvoi = '';
    this.informationService.create(formData).subscribe({
      next: () => {
        this.depotTermine = true;
        if (this.saisieStandard) {
          alert('Signalement enregistré pour l\'appelant.');
          this.router.navigate([RETOUR_STANDARD]);
        } else {
          this.router.navigate(['/depot-enregistre'], { queryParams: { type: 'signalement' } });
        }
      },
      error: (err) => this.echecEnvoi(err)
    });
  }

  goBack(): void {
    this.router.navigate([this.saisieStandard ? RETOUR_STANDARD : '/accueil']);
  }

  isFieldInvalid(formName: 'declareSafe' | 'otherInformation', fieldName: string): boolean {
    const form = formName === 'declareSafe' ? this.declareSafeForm : this.otherInformationForm;
    const field = form.get(fieldName);
    return !!(field && field.invalid && (field.dirty || field.touched));
  }

  getErrorMessage(formName: 'declareSafe' | 'otherInformation', fieldName: string): string {
    const form = formName === 'declareSafe' ? this.declareSafeForm : this.otherInformationForm;
    const field = form.get(fieldName);
    
    if (field?.hasError('required')) {
      return 'Ce champ est requis';
    }
    if (field?.hasError('email')) {
      return 'Email invalide';
    }
    if (field?.hasError('pattern')) {
      if (fieldName === 'phoneNumber') {
        return 'Numéro de téléphone invalide';
      }
    }
    if (field?.hasError('minlength')) {
      return `Minimum ${field.errors?.['minlength'].requiredLength} caractères`;
    }
    return '';
  }
}