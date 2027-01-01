import { RETOUR_STANDARD, SaisieStandard, lireSaisieStandard, marquerSaisieStandard, nouvelleSaisiePourAutrui } from '../../../shared/utils/saisie-standard';
import { Component, HostListener, OnInit } from '@angular/core';
import { FormGroup, FormBuilder, Validators, ReactiveFormsModule, FormArray } from '@angular/forms';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { CommonModule } from '@angular/common';
import { Observable } from 'rxjs';
import { RequestService } from '../../../services/request.service';
import { Crisis } from '../../../shared/models/crisis.model';
import { Request } from '../../../shared/models/request.model';
import { User } from '../../../shared/models/user.model';
import { AuthService } from '../../../auth/services/auth.service';
import { AddressPickerComponent } from '../../../shared/components/common/address-picker/address-picker.component';
import { AddressResult } from '../../../shared/models/address-result.model';
import { BandeauUrgenceComponent } from '../../../shared/components/public/bandeau-urgence/bandeau-urgence.component';
import { RgpdNoticeComponent } from '../../../shared/components/public/rgpd-notice/rgpd-notice.component';
import { ValidationSummaryComponent } from '../../../shared/components/public/validation-summary/validation-summary.component';
import { PhotoGalleryPickerComponent } from '../../../shared/components/public/photo-gallery-picker/photo-gallery-picker.component';
import { TagSearchInputComponent } from '../../../shared/components/common/tag-search-input/tag-search-input.component';
import { LocationService, Commune } from '../../../services/location.service';
import { CriseLieuThemeComponent } from '../../../shared/components/public/crise-lieu-theme/crise-lieu-theme.component';

const TYPE_HEBERGEMENT = 'Hébergement';

/** Critères du logement recherché, par index de besoin (tableau parallèle à needsType).
 * Pas d'adresse : une recherche de logement porte sur une zone (communes + rayon). */
interface HebergementDetails {
  hebergementDuree: string;
  zoneCommunes: Commune[];
  zoneRayonKm: number | null;
  typeLoyer: string;
  loyerMontantMin: number | null;
  loyerMontantMax: number | null;
  typeLogement: string;
  niveauLogement: string;
  accesEtage: string;
  nombrePieces: number | null;
  nombreChambres: number | null;
  capaciteAdultes: number | null;
  capaciteEnfants: number | null;
  animauxAcceptes: boolean;
  jardin: boolean;
  pmrCompatible: boolean;
}

function emptyHebergementDetails(): HebergementDetails {
  return {
    hebergementDuree: '', zoneCommunes: [], zoneRayonKm: null,
    typeLoyer: '', loyerMontantMin: null, loyerMontantMax: null,
    typeLogement: '', niveauLogement: '', accesEtage: '',
    nombrePieces: null, nombreChambres: null, capaciteAdultes: null, capaciteEnfants: null,
    animauxAcceptes: false, jardin: false, pmrCompatible: false,
  };
}

import { titreDepot } from '../../../shared/utils/titre-depot.util';
import {
  Beneficiaire, CATEGORIES_ANIMAUX, LIBELLES_BENEFICIAIRE, TypeClasse, beneficiaireParDefaut, beneficiairesAdmis, codeFamille,
} from '../../../shared/utils/classement';
import { MOTIF_TELEPHONE, completerIndicatif } from '../../../shared/utils/motif-telephone';
import { exempleTelephone } from '../../../shared/utils/territoire';
import { envoyerUnParUn, identifiantClient, joindreUnParUn, messageEchecEnvoi } from '../../../shared/utils/envoi-public';
@Component({
  selector: 'app-request-help-form',
  standalone: true,
  imports: [ReactiveFormsModule, CommonModule, FormsModule, AddressPickerComponent, RgpdNoticeComponent, BandeauUrgenceComponent, ValidationSummaryComponent, PhotoGalleryPickerComponent, TagSearchInputComponent, CriseLieuThemeComponent],
  templateUrl: './request-help-form.component.html',
  styleUrl: './request-help-form.component.scss'
})
export class RequestHelpFormComponent implements OnInit {
  /** Exemple de numéro selon le territoire (19/12/2026). */
  readonly exempleTelephone = exempleTelephone();
  currentUser: User | null = null;
  requestForm!: FormGroup;
  informationForm!: FormGroup;
  state: number = 1;

  latitude: number | null = null;
  longitude: number | null = null;

  typesDemandeMap: Map<string, string> = new Map();

  selectedAddress: AddressResult | null = null;

  onAddressSelected(addr: AddressResult | null): void {
    this.selectedAddress = addr;
    this.latitude = addr?.latitude ?? null;
    this.longitude = addr?.longitude ?? null;
  }

  // Étape « crise + lieu + thèmes à l'écoute » (app-crise-lieu-theme).
  criseSelectionnee: Crisis | null = null;
  typesDemandeAutorises: string[] = [];

  onCriseSelectionnee(crise: Crisis | null): void {
    this.criseSelectionnee = crise;
    this.requestForm.patchValue({ crisisId: crise?.id || '' });
  }

  onTypesAutorises(typeIds: string[]): void {
    this.typesDemandeAutorises = typeIds;
  }

  // --- Classement « quoi + pour qui » (27/11/2026) -----------------------------------------
  // Un besoin = une famille (le quoi), puis « Pour qui ? » si la famille en admet plusieurs,
  // puis, pour des animaux, lesquels et combien. Tableaux parallèles à needsType.
  readonly LIBELLES_BENEFICIAIRE = LIBELLES_BENEFICIAIRE;
  readonly CATEGORIES_ANIMAUX = CATEGORIES_ANIMAUX;
  beneficiairesEcoutes: Record<string, string[]> = {};
  beneficiaires: (Beneficiaire | '')[] = [];
  categoriesAnimaux: string[] = [];
  nombresAnimaux: (number | null)[] = [];
  private typesParLibelle = new Map<string, TypeClasse>();
  private typesParId = new Map<string, TypeClasse>();

  onBeneficiairesEcoutes(par: Record<string, string[]>): void {
    this.beneficiairesEcoutes = par;
  }

  /** Les « pour qui » proposés pour le besoin `index` (vide : la question ne se pose pas). */
  beneficiairesPour(index: number): Beneficiaire[] {
    const libelle = this.needsType.at(index)?.value;
    const type = this.typesParLibelle.get(libelle);
    if (!type) return [];
    return beneficiairesAdmis(codeFamille(type, this.typesParId), 'demande', this.beneficiairesEcoutes[type.id]);
  }

  choisirBeneficiaire(index: number, b: Beneficiaire): void {
    this.beneficiaires[index] = b;
    if (b !== 'ANIMAUX') {
      this.categoriesAnimaux[index] = '';
      this.nombresAnimaux[index] = null;
    }
  }

  /** Une recherche de logement pour des personnes porte sur une zone, pas sur une adresse. */
  estRechercheLogement(index: number): boolean {
    return this.needsType.at(index)?.value === TYPE_HEBERGEMENT && this.beneficiaires[index] !== 'ANIMAUX';
  }

  needTypeOptions: { value: string; label: string }[] = [
    { value: '', label: 'Dropdown' }
  ];

  /** Un type est à l'écoute s'il figure dans la liste servie par types-a-lecoute. */
  private estAutorise(type: string): boolean {
    const id = this.typesDemandeMap.get(type);
    return !!id && this.typesDemandeAutorises.includes(id);
  }

  /**
   * Types de premier niveau limités aux thèmes à l'écoute. Un type parent est aussi proposé
   * quand seule une de ses sous-catégories est à l'écoute : « Pompage » est rangé sous
   * « Matériel », et une mairie qui écoute « Pompage & citernes » sans écouter « Matériel
   * divers » ne proposait plus rien pour une cave inondée (constaté le 21/11/2026).
   */
  get needTypeOptionsFiltrees(): { value: string; label: string }[] {
    return this.needTypeOptions.slice(1).filter(opt =>
      this.estAutorise(opt.value)
      || (this.childrenByParentType.get(opt.value) ?? []).some(c => this.estAutorise(c.value)));
  }

  personTypeOptions: { value: string; label: string }[] = [
    { value: '', label: 'Dropdown' },
    { value: 'individual', label: 'Particulier' },
    { value: 'organization', label: 'Organisation' },
    { value: 'rescue', label: 'Secours organisés' },
  ];

  constructor(
    private formBuilder: FormBuilder,
    private router: Router,
    private helpRequestService: RequestService,
    private authService: AuthService,
    private locationService: LocationService
  ) {}

  /** Non nul quand le standard de crise remplit ce formulaire pour quelqu'un qui téléphone. */
  saisieStandard: SaisieStandard | null = null;

  /** La case n'est proposée qu'aux comptes de collectivité ou de structure. */
  get peutSaisirPourAutrui(): boolean { return !!this.authService.isInstitutionalEffective?.(); }

  /** Coche ou décoche « enregistré par la collectivité à la demande de la personne ». */
  definirPourAutrui(coche: boolean): void {
    this.saisieStandard = coche ? nouvelleSaisiePourAutrui() : null;
    const f = this.informationForm;
    const moi = this.authService.getCurrentUser();
    // Ses coordonnées, pas les miennes ; et l'inverse quand on décoche.
    f.patchValue(coche ? { lastName: '', firstName: '', email: '', phoneNumber: '' }
      : { lastName: moi?.last_name ?? '', firstName: moi?.first_name ?? '', email: moi?.email ?? '', phoneNumber: moi?.phone_number ?? '' });
    f.get('email')?.setValidators(coche ? [Validators.email] : [Validators.required, Validators.email]);
    f.get('email')?.updateValueAndValidity();
  }

  ngOnInit(): void {
    this.currentUser = this.authService.getCurrentUser();
    this.saisieStandard = lireSaisieStandard(this.authService);
    this.initForm();
    this.loadTypesDemande();
  }

  loadTypesDemande(): void {
    this.helpRequestService.getTypes().subscribe({
      next: (types: any[]) => {
        types.forEach(type => {
          this.typesDemandeMap.set(type.type, type.id);
          this.typesParLibelle.set(type.type, type);
          this.typesParId.set(type.id, type);
        });

        const byId = new Map(types.map(t => [t.id, t]));
        const topLevel = types.filter(t => !t.parent);

        this.childrenByParentType.clear();
        types.filter(t => t.parent).forEach(child => {
          const parent = byId.get(child.parent);
          if (!parent) return;
          const list = this.childrenByParentType.get(parent.type) ?? [];
          list.push({ value: child.type, label: child.type });
          this.childrenByParentType.set(parent.type, list);
        });

        this.needTypeOptions = [
          { value: '', label: 'Dropdown' },
          ...topLevel.map(t => ({ value: t.type, label: t.type }))
        ];
      },
      error: (err: any) => console.error('Erreur chargement types:', err)
    });
  }

  // Sous-catégorie facultative par besoin (ex: Matériel > Groupe électrogène).
  childrenByParentType: Map<string, { value: string; label: string }[]> = new Map();
  subCategorySelections: string[] = [];

  readonly TYPE_HEBERGEMENT = TYPE_HEBERGEMENT;

  // Critères du logement recherché, par besoin (HebergementDetails).
  hebergementDetails: HebergementDetails[] = [];

  readonly typeLoyerOptions: { value: string; label: string }[] = [
    { value: 'GRATUIT', label: 'Gratuit' },
    { value: 'NEGOCIE', label: 'Loyer négocié (du fait de la situation)' },
    { value: 'MARCHE', label: 'Loyer au prix du marché' },
  ];

  readonly typeLogementOptions: { value: string; label: string }[] = [
    { value: '', label: '— Choisir —' },
    { value: 'MAISON', label: 'Maison' },
    { value: 'APPARTEMENT', label: 'Appartement' },
    { value: 'STUDIO', label: 'Studio' },
    { value: 'COLOCATION', label: 'Colocation' },
    { value: 'CHAMBRE', label: 'Chambre' },
  ];

  /** Zone de recherche du logement (communes + rayon), propre à ce besoin. */
  communeSearchFn = (q: string) => this.locationService.searchCommunesByName(q);

  addZoneCommune(index: number, commune: Commune): void {
    const details = this.hebergementDetails[index];
    if (details.zoneCommunes.some(c => c.code === commune.code)) return;
    details.zoneCommunes = [...details.zoneCommunes, commune];
  }

  removeZoneCommune(index: number, code: string): void {
    const details = this.hebergementDetails[index];
    details.zoneCommunes = details.zoneCommunes.filter(c => c.code !== code);
  }

  /**
   * Sous-catégories proposées : toutes si le type parent est lui-même à l'écoute, sinon
   * seulement celles qui le sont (le parent n'apparaît alors que grâce à elles).
   */
  childrenFor(index: number): { value: string; label: string }[] {
    const topLevel = this.needsType.at(index)?.value;
    if (!topLevel) return [];
    const enfants = this.childrenByParentType.get(topLevel) ?? [];
    return this.estAutorise(topLevel) ? enfants : enfants.filter(c => this.estAutorise(c.value));
  }

  onTopLevelTypeChange(index: number): void {
    // Changer de besoin principal efface la précision choisie, et le « pour qui » s'il ne
    // vaut plus (une seule possibilité : retenue d'office).
    this.subCategorySelections[index] = '';
    const admis = this.beneficiairesPour(index);
    if (!admis.includes(this.beneficiaires[index] as Beneficiaire)) {
      this.choisirBeneficiaire(index, beneficiaireParDefaut(admis) as Beneficiaire);
    }
  }

  onSubCategoryChange(index: number, value: string): void {
    this.subCategorySelections[index] = value;
  }

  /** Type envoyé : la précision si choisie, sinon le besoin principal. */
  private effectiveNeedType(index: number): string {
    return this.subCategorySelections[index] || this.needsType.at(index).value;
  }

  initForm(): void {
    this.requestForm = this.formBuilder.group({
      crisisId: [''],
      needsType: new FormArray([]),
      descriptions: new FormArray([]),
      addressVisible: [false],
      image: [null],
    });

    this.addNeed();

    this.informationForm = this.formBuilder.group({
      // Au standard, ce sont les coordonnées de l'appelant : rien n'est repris du compte de l'agent.
      lastName: [this.saisieStandard ? '' : this.currentUser?.last_name, Validators.required],
      firstName: [this.saisieStandard ? '' : this.currentUser?.first_name, Validators.required],
      email: [this.saisieStandard ? '' : this.currentUser?.email, this.saisieStandard ? [Validators.email] : [Validators.required, Validators.email]],
      phoneNumber: [this.saisieStandard ? '' : this.currentUser?.phone_number, [Validators.required, Validators.pattern(MOTIF_TELEPHONE)]]
    });
  }

  /** Galerie (10 photos max) : la première part dans `photo` de la demande, les autres après création. */
  selectedPhotos: File[] = [];

  onPhotosSelected(files: File[]): void {
    this.selectedPhotos = files;
  }

  // Résumé des erreurs, un par étape.
  formErrorsStep1: string[] = [];
  formErrorsStep2: string[] = [];

  // --- Envoi ---------------------------------------------------------------------------------
  /** Vrai dès l'appui sur « Soumettre » et jusqu'à l'issue : le bouton est alors inactif. Sur
   * un réseau lent, chaque appui de plus créait une demande de plus. */
  envoiEnCours = false;
  /** Ce qui s'est passé quand l'envoi a échoué, affiché au-dessus du bouton. */
  erreurEnvoi = '';
  /** Un identifiant par besoin, tiré à sa création et renvoyé à chaque essai (tableau parallèle
   * à needsType) : le serveur peut y reconnaître une demande déjà reçue. */
  identifiantsBesoins: string[] = [];
  /** Comment entrer (31/12/2026) : à part de la description, que d'autres lisent. */
  consignesAcces: string[] = [];
  /** Les demandes déjà créées, par identifiant de besoin : un nouvel essai ne les renvoie pas. */
  private demandesCreees = new Map<string, Request>();
  private depotTermine = false;

  /** Recharger ou quitter la page efface toute la saisie : le navigateur demande confirmation
   * tant qu'un formulaire commencé n'est pas parti. */
  @HostListener('window:beforeunload', ['$event'])
  avantDeQuitter(evenement: Event): void {
    const commence = this.requestForm?.dirty || this.informationForm?.dirty;
    if (commence && !this.depotTermine) evenement.preventDefault();
  }

  /** « Votre adresse » est facultative si tous les besoins sont des recherches de logement. */
  addressRequired(): boolean {
    return this.needsType.controls.some((_c, i) => !this.estRechercheLogement(i));
  }

  private step1ValidationErrors(): string[] {
    const errors: string[] = [];
    if (this.needsType.invalid) errors.push('Précisez chaque besoin (choisissez un type dans la liste).');
    if (this.needsType.controls.some((_c, i) => this.beneficiairesPour(i).length > 1 && !this.beneficiaires[i])) {
      errors.push('Précisez pour qui est chaque besoin : des personnes, des animaux ou des biens.');
    }
    if (this.addressRequired() && !this.selectedAddress) errors.push('Sélectionnez une adresse dans la liste proposée.');
    return errors;
  }

  private step2ValidationErrors(): string[] {
    const errors: string[] = [];
    const f = this.informationForm;
    if (f.get('lastName')?.invalid) errors.push('Le nom est obligatoire.');
    if (f.get('firstName')?.invalid) errors.push('Le prénom est obligatoire.');
    if (f.get('email')?.invalid) errors.push('L\'email est obligatoire et doit être valide.');
    if (f.get('phoneNumber')?.invalid) errors.push('Le téléphone est obligatoire et doit être valide.');
    if (this.addressRequired() && (!this.latitude || !this.longitude)) {
      errors.push('Erreur de géolocalisation : vérifiez l\'adresse sélectionnée à l\'étape précédente.');
    }
    if (this.needsType.invalid) errors.push('Précisez chaque besoin (retournez à l\'étape précédente).');
    return errors;
  }

  onSubmit(): void {
    this.informationForm.markAllAsTouched();
    this.needsType.markAllAsTouched();
    this.formErrorsStep2 = this.step2ValidationErrors();
    if (this.formErrorsStep2.length > 0) return;
    if (this.envoiEnCours) return;
    this.envoiEnCours = true;
    this.erreurEnvoi = '';

    const crisisId = this.requestForm.get('crisisId')?.value;
    const localisation = { type: 'Point', coordinates: [this.longitude, this.latitude] };

    const creations: Observable<Request>[] = this.needsType.controls.map((needControl, i) => {
      const needType = this.effectiveNeedType(i);
      const topLevelType = needControl.value;
      const description = this.descriptions.at(i).value;
      const hd = this.hebergementDetails[i];
      const formData = new FormData();

      const logement = this.estRechercheLogement(i);
      const lieu = logement ? hd?.zoneCommunes?.[0]?.name : this.selectedAddress?.city;
      formData.append('title', titreDepot(needType, lieu));
      formData.append('first_name_request', this.informationForm.get('firstName')?.value);
      formData.append('last_name_request', this.informationForm.get('lastName')?.value);
      formData.append('email_request', this.informationForm.get('email')?.value ?? '');
      marquerSaisieStandard(formData, this.saisieStandard);
      formData.append('phone_request', completerIndicatif(this.informationForm.get('phoneNumber')?.value, this.selectedAddress?.citycode));

      // Besoin Hébergement : la zone de recherche remplace `location`/`commune_code`.
      if (!logement) {
        formData.append('location', JSON.stringify(localisation));
        if (this.selectedAddress?.citycode) formData.append('commune_code', this.selectedAddress.citycode);
      }

      const typeId = this.typesDemandeMap.get(needType);
      if (typeId) formData.append('request_type', typeId);
      if (crisisId) formData.append('crisis', crisisId);
      if (description) formData.append('description', description);
      if (this.consignesAcces[i]?.trim()) formData.append('consignes_acces', this.consignesAcces[i].trim());
      const beneficiaire = this.beneficiaires[i] || beneficiaireParDefaut(this.beneficiairesPour(i));
      if (beneficiaire) formData.append('beneficiaire', beneficiaire);
      if (beneficiaire === 'ANIMAUX') {
        if (this.categoriesAnimaux[i]) formData.append('categorie_animaux', this.categoriesAnimaux[i]);
        if (this.nombresAnimaux[i]) formData.append('nombre_animaux', String(this.nombresAnimaux[i]));
      }

      if (logement && hd) {
        if (hd.zoneCommunes.length > 0) {
          formData.append('zone_recherche_communes', JSON.stringify(hd.zoneCommunes.map(c => c.code)));
          // commune_code conservé pour un rapprochement géographique de base (team_zone_specificity).
          formData.append('commune_code', hd.zoneCommunes[0].code);
        }
        if (hd.zoneRayonKm) formData.append('zone_recherche_rayon_km', String(hd.zoneRayonKm));
        if (hd.hebergementDuree) formData.append('hebergement_duree', hd.hebergementDuree);
        if (hd.typeLoyer) formData.append('type_loyer', hd.typeLoyer);
        if (hd.typeLoyer && hd.typeLoyer !== 'GRATUIT') {
          if (hd.loyerMontantMin) formData.append('loyer_montant_min', String(hd.loyerMontantMin));
          if (hd.loyerMontantMax) formData.append('loyer_montant_max', String(hd.loyerMontantMax));
        }
        if (hd.typeLogement) formData.append('type_logement', hd.typeLogement);
        if (hd.niveauLogement) formData.append('niveau_logement', hd.niveauLogement);
        if (hd.niveauLogement === 'ETAGE' && hd.accesEtage) formData.append('acces_etage', hd.accesEtage);
        if (hd.nombrePieces) formData.append('nombre_pieces', String(hd.nombrePieces));
        if (hd.nombreChambres) formData.append('nombre_chambres', String(hd.nombreChambres));
        if (hd.capaciteAdultes) formData.append('capacite_adultes', String(hd.capaciteAdultes));
        if (hd.capaciteEnfants) formData.append('capacite_enfants', String(hd.capaciteEnfants));
        formData.append('animaux_acceptes', String(!!hd.animauxAcceptes));
        formData.append('jardin', String(!!hd.jardin));
        formData.append('pmr_compatible', String(!!hd.pmrCompatible));
      }

      formData.append('status', 'NON_TRAITEE');
      formData.append('identifiant_client', this.identifiantsBesoins[i]);
      if (this.currentUser?.id) formData.append('author', this.currentUser.id);
      if (this.selectedPhotos[0]) formData.append('photo', this.selectedPhotos[0]);

      return this.helpRequestService.create(formData);
    });

    const lot = creations.map((creer, i) => ({ identifiant: this.identifiantsBesoins[i], creer }));
    envoyerUnParUn(lot, this.demandesCreees).subscribe({
      next: (requests) => {
        // Photos supplémentaires postées après création de chaque demande. On attend leur
        // issue : l'écran de confirmation dit si l'une d'elles n'est pas partie.
        const photosSupplementaires = this.selectedPhotos.slice(1);
        const envois = requests.flatMap(r =>
          photosSupplementaires.map((file, i) => this.helpRequestService.addPhoto(r.id, file, i, r.jeton_depot)));
        joindreUnParUn(envois).subscribe(manquees => {
          this.depotTermine = true;
          if (this.saisieStandard) {
            alert('Demande enregistrée pour l\'appelant.'
              + (manquees ? ` ${manquees} photo(s) n'ont pas pu être envoyées.` : ''));
            this.router.navigate([RETOUR_STANDARD]);
          } else {
            this.router.navigate(['/depot-enregistre'], {
              queryParams: { type: 'demande', ...(manquees ? { photos_manquantes: manquees } : {}) },
            });
          }
        });
      },
      error: (err) => {
        this.envoiEnCours = false;
        const dejaParties = this.demandesCreees.size;
        const reste = dejaParties > 0
          ? ` ${dejaParties} de vos besoins ${dejaParties > 1 ? 'sont déjà enregistrés' : 'est déjà enregistré'} : `
            + 'un nouvel essai n\'enverra que les autres.'
          : '';
        const passager = messageEchecEnvoi(err);
        if (passager) {
          this.erreurEnvoi = passager + reste;
        } else if (err.status === 400 && err.error && err.error.photo) {
          this.erreurEnvoi = 'Photo refusée : ' + err.error.photo[0] + reste;
        } else {
          this.erreurEnvoi = this.extractApiErrorMessage(err) + reste;
        }
      }
    });
  }

  onContinue(): void {
    Object.keys(this.requestForm.controls).forEach(key => {
      this.requestForm.get(key)?.markAsTouched();
    });
    this.needsType.markAllAsTouched();
    this.formErrorsStep1 = this.step1ValidationErrors();
    if (this.formErrorsStep1.length > 0) return;
    this.state = 2;
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  goBack(): void {
    if(this.state == 1) {
      this.router.navigate([this.saisieStandard ? RETOUR_STANDARD : '/accueil']);
    } else {
      this.state = 1;
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }

  get needsType(): FormArray {
    return this.requestForm.get('needsType') as FormArray;
  }

  get descriptions(): FormArray {
    return this.requestForm.get('descriptions') as FormArray;
  }

  addNeed(): void {
    this.needsType.push(this.formBuilder.control('', Validators.required));
    this.descriptions.push(this.formBuilder.control('', [Validators.minLength(10)]));
    this.subCategorySelections.push('');
    this.identifiantsBesoins.push(identifiantClient());
    this.consignesAcces.push('');
    this.hebergementDetails.push(emptyHebergementDetails());
    this.beneficiaires.push('');
    this.categoriesAnimaux.push('');
    this.nombresAnimaux.push(null);
  }

  removeNeed(index: number): void {
    this.needsType.removeAt(index);
    this.descriptions.removeAt(index);
    this.subCategorySelections.splice(index, 1);
    this.identifiantsBesoins.splice(index, 1);
    this.consignesAcces.splice(index, 1);
    this.hebergementDetails.splice(index, 1);
    this.beneficiaires.splice(index, 1);
    this.categoriesAnimaux.splice(index, 1);
    this.nombresAnimaux.splice(index, 1);
  }

  /** Affiche la raison précise d'un refus (validate_crisis_open_and_monitored). */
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
}
