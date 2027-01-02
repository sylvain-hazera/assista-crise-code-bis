import { Component, OnInit, OnDestroy, Signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormBuilder, FormGroup, Validators, ReactiveFormsModule, AbstractControl, ValidationErrors, FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterModule } from '@angular/router';
import { HttpClient } from '@angular/common/http';
import { Subject, debounceTime, distinctUntilChanged, switchMap, takeUntil } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { AuthService } from '../../services/auth.service';
import { DefiInscriptionService } from '../../services/defi-inscription.service';
import { UserRole } from '../../../shared/models/user.model';
import { LocationService, Department, Commune } from '../../../services/location.service';
import { InstitutionTypeService } from '../../../services/institution-type.service';
import { InstitutionType } from '../../../shared/models/institution.model';
import { BrandingService, Branding } from '../../../services/branding.service';
import { messageErreurServeur } from '../../../shared/utils/message-erreur';
import { MOTIF_TELEPHONE } from '../../../shared/utils/motif-telephone';
import { exempleTelephone } from '../../../shared/utils/territoire';

@Component({
  selector: 'app-register',
  standalone: true,
  imports: [
    CommonModule,
    ReactiveFormsModule,
    FormsModule,
    RouterModule
  ],
  templateUrl: './register.component.html',
  styleUrls: ['./register.component.scss']
})
export class RegisterComponent implements OnInit, OnDestroy {
  /** Exemple de numéro selon le territoire (19/12/2026). */
  readonly exempleTelephone = exempleTelephone();
  registerForm!: FormGroup;
  isSubmitting = false;
  errorMessage = '';
  successMessage = '';
  showPassword = false;
  
  private destroy$ = new Subject<void>();

  // Départements et communes
  departments: Department[] = [];
  filteredDepartments: Department[] = [];
  communes: Commune[] = [];
  filteredCommunes: Commune[] = [];
  departmentSearch: string = '';
  communeSearch: string = '';
  showDepartmentDropdown: boolean = false;
  showCommuneDropdown: boolean = false;

  userTypeOptions = [
    { value: UserRole.SIMPLE_USER, label: 'Particulier' },
    { value: UserRole.LOCAL_AUTH, label: 'Institution' },
    { value: UserRole.RESCUE, label: 'Secours organisés' },
  ];

  // Secours organisés › AASC (14/12/2026) : l'association se CHOISIT dans l'annuaire du réseau,
  // par département puis commune du siège ; si elle n'y est pas, la personne remplit sa fiche
  // (validée ensuite par l'administrateur, qui contrôle l'agrément) et en devient le bureau.
  annuaireDepartements: { code: string; nom: string; nombre: number }[] = [];
  annuaireCommunes: { code: string; nom: string; nombre: number }[] = [];
  annuaireAssociations: { id: string; nom: string; commune_nom: string; agreee: boolean }[] = [];
  annuaireDepartement = '';
  annuaireCommune = '';
  associationId = '';
  creationAssociation = false;
  /** Lien d'invitation envoyé par le bureau (15/12/2026) : l'association est déjà choisie, et la
   * candidature arrive chez son bureau. */
  invitation: { jeton: string; association: { id: string; nom: string; commune_nom: string } } | null = null;
  invitationInvalide = false;
  fiche = { nom: '', activite: '', agrement: '', fonction: '' };
  ficheCommune: Commune | null = null;
  ficheRechercheCommune = '';
  ficheCommunes: Commune[] = [];
  private ficheFrappe = new Subject<string>();
  private readonly urlAnnuaire = `${environment.apiUrl}/associations/annuaire/`;

  // Chargé depuis InstitutionType. « aasc » est exclu : choisi par la case dédiée (Secours).
  institutionTypeOptions: InstitutionType[] = [];

  // « Rejoindre la réserve » : seulement sur un site marque blanche avec réserve
  // (Institution.reserve_active).
  branding: Branding | null = null;

  constructor(
    private formBuilder: FormBuilder,
    private authService: AuthService,
    private router: Router,
    private locationService: LocationService,
    private institutionTypeService: InstitutionTypeService,
    private brandingService: BrandingService,
    private defiInscription: DefiInscriptionService,
    private http: HttpClient,
    private route: ActivatedRoute,
  ) {
    this.verification = this.defiInscription.verification;
  }

  /** Vrai pendant que l'envoi attend la fin du calcul anti-robot. */
  readonly verification: Signal<boolean>;

  /** Champ caché du formulaire, invisible et hors du parcours au clavier : une personne ne le
   * remplit pas, un robot qui remplit tout, si. Rempli, il ne refuse rien : le serveur demande
   * seulement un calcul plus long (un gestionnaire de mots de passe peut s'y tromper). */
  piege = '';

  ngOnInit(): void {
    // Le calcul anti-robot commence à l'ouverture du formulaire et se fait pendant que la
    // personne le remplit (voir DefiInscriptionService) : elle n'attend rien à l'envoi.
    this.defiInscription.preparer();
    this.initForm();
    this.setupUserTypeListener();
    this.loadDepartments();
    this.loadInstitutionTypes();
    this.brandingService.branding$.subscribe(b => this.branding = b);
    this.ficheFrappe.pipe(debounceTime(250), distinctUntilChanged(),
      switchMap(q => this.locationService.searchCommunesByName(q)), takeUntil(this.destroy$))
      .subscribe(c => this.ficheCommunes = c.slice(0, 8));
    this.lireInvitation();
  }

  /** `?invitation=<jeton>` : présélectionne « Secours organisés » et l'association qui invite. */
  private lireInvitation(): void {
    const jeton = this.route.snapshot?.queryParamMap?.get('invitation');
    if (!jeton) { return; }
    if (this.authService.isLoggedIn()) {
      // Déjà un compte : la candidature se dépose depuis la page dédiée, sans réinscription.
      this.router.navigate(['/candidater-association'], { queryParams: { invitation: jeton } });
      return;
    }
    this.http.get<{ association: { id: string; nom: string; commune_nom: string } }>(
      `${environment.apiUrl}/associations/invitation/`, { params: { jeton } })
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: (r) => {
          this.invitation = { jeton, association: r.association };
          this.registerForm.patchValue({ userType: UserRole.RESCUE });
          this.onAascChange(true);
          this.creationAssociation = false;
          this.annuaireAssociations = [{ ...r.association, agreee: true }];
          this.associationId = r.association.id;
        },
        error: () => this.invitationInvalide = true,
      });
  }

  // ── Annuaire des associations (AASC) ────────────────────────────────────
  private chargerAnnuaire(): void {
    if (this.annuaireDepartements.length) { return; }
    this.http.get<{ departements: { code: string; nom: string; nombre: number }[] }>(this.urlAnnuaire)
      .subscribe({ next: r => this.annuaireDepartements = r.departements || [], error: () => {} });
  }

  choisirAnnuaireDepartement(code: string): void {
    this.annuaireDepartement = code;
    this.annuaireCommune = '';
    this.annuaireCommunes = [];
    this.annuaireAssociations = [];
    this.associationId = '';
    if (!code) { return; }
    this.http.get<{ communes: { code: string; nom: string; nombre: number }[] }>(this.urlAnnuaire, { params: { departement: code } })
      .subscribe({ next: r => this.annuaireCommunes = r.communes || [], error: () => {} });
  }

  choisirAnnuaireCommune(code: string): void {
    this.annuaireCommune = code;
    this.annuaireAssociations = [];
    this.associationId = '';
    if (!code) { return; }
    this.http.get<{ associations: { id: string; nom: string; commune_nom: string; agreee: boolean }[] }>(this.urlAnnuaire, { params: { commune: code } })
      .subscribe({
        next: r => {
          this.annuaireAssociations = r.associations || [];
          if (this.annuaireAssociations.length === 1) { this.associationId = this.annuaireAssociations[0].id; }
        },
        error: () => {},
      });
  }

  inscrireMonAssociation(oui: boolean): void {
    this.creationAssociation = oui;
    if (oui) { this.associationId = ''; }
  }

  chercherCommuneFiche(texte: string): void {
    this.ficheRechercheCommune = texte;
    this.ficheCommune = null;
    this.ficheFrappe.next(texte);
  }

  choisirCommuneFiche(c: Commune): void {
    this.ficheCommune = c;
    this.ficheRechercheCommune = `${c.name}${c.codePostal ? ' (' + c.codePostal + ')' : ''}`;
    this.ficheCommunes = [];
  }

  get estAasc(): boolean {
    return this.isRescue && !!this.registerForm?.get('isAasc')?.value;
  }

  /** Message d'erreur si l'association n'est ni choisie ni décrite, sinon ''. */
  private erreurAssociation(): string {
    if (!this.estAasc) { return ''; }
    if (this.creationAssociation) {
      const f = this.fiche;
      if (f.nom.trim().length < 2 || !f.activite.trim() || !this.ficheCommune || !f.agrement.trim()) {
        return "Complétez la fiche de votre association : nom, ce qu'elle fait, commune du siège et agrément.";
      }
      return '';
    }
    return this.associationId ? '' : "Choisissez votre association dans l'annuaire, ou inscrivez-la si elle n'y est pas.";
  }

  private loadInstitutionTypes(): void {
    this.institutionTypeService.getAll().subscribe({
      next: (types) => {
        // actif=false : types de test/doublons masqués du formulaire public sans les supprimer
        // (certains restent référencés par des institutions existantes).
        this.institutionTypeOptions = types.filter(t => !['aasc', 'rcsc'].includes((t.code || '').toLowerCase()) && t.actif !== false);
      },
      error: (err) => console.error('Erreur chargement types d\'institution:', err)
    });
  }

  private loadDepartments(): void {
    this.locationService.getDepartments().subscribe({
      next: (deps) => {
        this.departments = deps;
        this.filteredDepartments = deps;
      },
      error: (err) => console.error('Erreur chargement départements:', err)
    });
  }

  ngOnDestroy(): void {
    this.destroy$.next();
    this.destroy$.complete();
  }

  private initForm(): void {
    this.registerForm = this.formBuilder.group({
      userType: [UserRole.SIMPLE_USER, Validators.required],
      lastName: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(50)]],
      // Requis pour TOUT LE MONDE depuis le 11/11/2026. Il ne l'était que pour les
      // particuliers, et `toggleFieldsBasedOnUserType` l'effaçait et le désactivait pour les
      // comptes institutionnels : une mairie ou une association n'était donc identifiée que
      // par un patronyme, dans une plateforme où l'on se nomme pour se coordonner.
      firstName: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(50)]],
      password: ['', [
        Validators.required,
        Validators.minLength(8),
        this.passwordStrengthValidator
      ]],
      phone: ['', [Validators.required, Validators.pattern(MOTIF_TELEPHONE)]],
      email: ['', [Validators.required, Validators.email]],
      department: ['', Validators.required],
      commune: ['', Validators.required],
      institutionName: [''],
      institutionType: [''],
      // AASC/RCSC : comptes Secours seulement, mutuellement exclusives.
      isAasc: [false],
      isRcsc: [false],
      // COCHÉE PAR DÉFAUT (demande de Sylvain du 12/11/2026). Elle n'apparaît que sur un
      // site de marque blanche avec sa propre réserve (voir `afficherCaseReserve`) : qui
      // s'inscrit sur cj.assista-crise.fr vient de l'association, pas du site généraliste, et
      // lui faire cocher une case pour dire ce qu'il est venu faire est un obstacle de plus
      // au pire moment.
      //
      // Une case pré-cochée demande en retour d'être EXPLICITE sur ce qu'elle engage : d'où
      // l'avertissement sous la case, qui dit ce que l'association verra et rappelle qu'on
      // peut décocher. Sans lui, ce serait un consentement arraché par défaut.
      souhaiteRejoindreReserve: [true],
      acceptTerms: [false, Validators.requiredTrue]
    });
  }

  /** AASC/RCSC sont mutuellement exclusives — cocher l'une décoche l'autre. */
  onAascChange(checked: boolean): void {
    this.registerForm.patchValue({ isAasc: checked, isRcsc: checked ? false : this.registerForm.get('isRcsc')?.value });
    if (checked) { this.chargerAnnuaire(); }
    this.toggleFieldsBasedOnUserType(this.registerForm.get('userType')?.value);
  }

  onRcscChange(checked: boolean): void {
    this.registerForm.patchValue({ isRcsc: checked, isAasc: checked ? false : this.registerForm.get('isAasc')?.value });
    this.toggleFieldsBasedOnUserType(this.registerForm.get('userType')?.value);
  }

  get isRescue(): boolean {
    return this.registerForm?.get('userType')?.value === UserRole.RESCUE;
  }

  private setupUserTypeListener(): void {
    this.registerForm.get('userType')?.valueChanges
      .pipe(takeUntil(this.destroy$))
      .subscribe(userType => {
        this.toggleFieldsBasedOnUserType(userType);
      });
  }

  /** Le type de compte ne pilote plus QUE les champs d'institution.
   *
   * Le prénom en sortait avant le 11/11/2026 : il était effacé et désactivé pour tout type
   * autre que particulier. Il est maintenant requis dans tous les cas et n'apparaît donc plus
   * ici — un champ d'identité n'a pas de raison de dépendre du type de compte. */
  private toggleFieldsBasedOnUserType(userType: string): void {
    const institutionNameControl = this.registerForm.get('institutionName');
    const institutionTypeControl = this.registerForm.get('institutionType');

    if (userType === UserRole.SIMPLE_USER) {
      institutionNameControl?.clearValidators();
      institutionNameControl?.setValue('');
      institutionNameControl?.disable();
      institutionTypeControl?.clearValidators();
      institutionTypeControl?.setValue('');
      institutionTypeControl?.disable();
    } else {
      const isRcsc = userType === UserRole.RESCUE && this.registerForm.get('isRcsc')?.value;
      if (isRcsc) {
        // RCSC : rattachement automatique à la mairie de la commune déclarée.
        institutionNameControl?.clearValidators();
        institutionNameControl?.setValue('');
        institutionNameControl?.disable();
        institutionTypeControl?.clearValidators();
        institutionTypeControl?.setValue('');
        institutionTypeControl?.disable();
      } else {
        institutionNameControl?.setValidators([Validators.required, Validators.minLength(2)]);
        institutionNameControl?.enable();

        const isAasc = userType === UserRole.RESCUE && this.registerForm.get('isAasc')?.value;
        if (isAasc) {
          // AASC : le nom vient de l'annuaire ou de la fiche (onSubmit), type forcé.
          institutionNameControl?.clearValidators();
          institutionNameControl?.setValue('');
          institutionNameControl?.disable();
          institutionTypeControl?.clearValidators();
          institutionTypeControl?.setValue('');
          institutionTypeControl?.disable();
        } else {
          institutionTypeControl?.setValidators([Validators.required]);
          institutionTypeControl?.enable();
        }
      }
    }

    institutionNameControl?.updateValueAndValidity();
    institutionTypeControl?.updateValueAndValidity();
  }

  // Validateur personnalisé pour la force du mot de passe
  private passwordStrengthValidator(control: AbstractControl): ValidationErrors | null {
    const value = control.value;
    if (!value) return null;

    const hasUpperCase = /[A-Z]/.test(value);
    const hasLowerCase = /[a-z]/.test(value);
    const hasNumber = /[0-9]/.test(value);
    const hasSpecialChar = /[!@#$%^&*(),.?":{}|<>]/.test(value);

    const passwordValid = hasUpperCase && hasLowerCase && hasNumber && hasSpecialChar;

    return passwordValid ? null : { 
      passwordStrength: {
        hasUpperCase,
        hasLowerCase,
        hasNumber,
        hasSpecialChar
      }
    };
  }

  togglePasswordVisibility(): void {
    this.showPassword = !this.showPassword;
  }

  onDepartmentSearchChange(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.departmentSearch = input.value;
    this.filteredDepartments = this.locationService.searchDepartments(
      this.departmentSearch,
      this.departments
    );
    this.showDepartmentDropdown = true;
  }

  selectDepartment(department: Department): void {
    this.departmentSearch = department.name;
    this.registerForm.patchValue({ department: department.code });
    this.showDepartmentDropdown = false;
    
    this.locationService.getCommunesByDepartment(department.code).subscribe({
      next: (communes) => {
        this.communes = communes;
        this.filteredCommunes = communes;
        this.communeSearch = '';
        this.registerForm.patchValue({ commune: '' });
      },
      error: (err) => console.error('Erreur chargement communes:', err)
    });
  }

  onCommuneSearchChange(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.communeSearch = input.value;
    this.filteredCommunes = this.locationService.searchCommunes(
      this.communeSearch,
      this.communes
    );
    this.showCommuneDropdown = true;
  }

  selectCommune(commune: Commune): void {
    this.communeSearch = commune.name;
    this.registerForm.patchValue({ commune: commune.code });
    this.showCommuneDropdown = false;
  }

  onSubmit(): void {
    if (this.registerForm.invalid) {
      this.markFormAsTouched();
      return;
    }
    const erreurAssociation = this.erreurAssociation();
    if (erreurAssociation) {
      this.errorMessage = erreurAssociation;
      return;
    }

    this.isSubmitting = true;
    this.errorMessage = '';
    this.successMessage = '';

    const formValue = this.registerForm.getRawValue();
    const userType = formValue.userType;
    const communeCode = formValue.commune;
    const commune = this.communes.find(c => c.code === communeCode);
    const postalCode = commune?.codesPostaux[0] || '';
    const requiresValidation = userType !== UserRole.SIMPLE_USER;

    // AASC/RCSC : le type d'institution n'est plus choisi dans le sélecteur générique pour ce
    // cas (voir toggleFieldsBasedOnUserType) mais déduit directement des cases cochées. RCSC
    // n'a pas de nom propre à envoyer (rattachement automatique à la mairie de la commune,
    // résolu côté serveur).
    const effectiveInstitutionType = userType === UserRole.RESCUE && formValue.isAasc ? 'aasc'
      : userType === UserRole.RESCUE && formValue.isRcsc ? 'rcsc'
      : formValue.institutionType || '';
    let effectiveInstitutionName = userType === UserRole.RESCUE && formValue.isRcsc ? '' : (formValue.institutionName || '');
    if (this.estAasc) {
      effectiveInstitutionName = this.creationAssociation
        ? this.fiche.nom.trim()
        : (this.annuaireAssociations.find(a => a.id === this.associationId)?.nom || '');
    }

    const registerData: any = {
      username: formValue.email,
      email: formValue.email,
      password: formValue.password,
      type: formValue.userType,
      phone_number: formValue.phone,
      last_name: formValue.lastName,
      first_name: formValue.firstName,
      postal_code: postalCode,
      enabled: !requiresValidation
    };

    // Uniquement envoyé quand la case est réellement affichée (particulier + branding réserve
    // active) -- même si un payload falsifié la cochait ailleurs, RegisterView.perform_create
    // revérifie côté serveur que le Host résout vers une institution reserve_active=True avant
    // d'en tenir compte (voir son commentaire).
    if (userType === UserRole.SIMPLE_USER && this.branding?.reserve_active && formValue.souhaiteRejoindreReserve) {
      registerData.souhaite_rejoindre_reserve = true;
    }

    if (formValue.userType !== UserRole.SIMPLE_USER) {
      registerData.institution_name = effectiveInstitutionName;
      registerData.institution_type = effectiveInstitutionType;
      registerData.commune_name = commune?.name || '';
      registerData.commune_code = communeCode;
    }
    if (this.estAasc) {
      if (this.creationAssociation) {
        registerData.association_a_creer = {
          nom: this.fiche.nom.trim(), activite: this.fiche.activite.trim(), commune_code: this.ficheCommune?.code,
          agrement: this.fiche.agrement.trim(), fonction: this.fiche.fonction.trim(),
        };
      } else {
        registerData.association_id = this.associationId;
        if (this.invitation && this.invitation.association.id === this.associationId) {
          registerData.invitation = this.invitation.jeton;
        }
      }
    }

    const proceedToRegister = () => {
      this.authService.register(registerData, this.piege)
        .pipe(takeUntil(this.destroy$))
        .subscribe({
          next: (response: any) => {
            if (response.requires_validation || !response.token) {
              // Écran d'attente dédié plutôt qu'un message sur /login, que le changement de page
              // faisait disparaître : la personne doit savoir qu'un email l'attend et qu'elle
              // doit cliquer dessus. L'adresse passe par l'état de navigation, jamais par l'URL.
              this.router.navigate(['/verifier-email'], {
                state: { email: registerData.email },
              });
            } else {
              this.successMessage = response.message || 'Inscription réussie !';
              this.router.navigate(['/accueil']);
            }
          },
          error: (error) => {
            // error.message est la phrase fabriquee par Angular (« Http failure response
            // for .../api/register/: 400 OK »), qui affiche une URL interne et ne dit pas ce
            // qu'on reproche a la personne. Le vrai message est dans error.error.
            this.errorMessage = messageErreurServeur(
              error, 'Une erreur est survenue lors de l\'inscription');
            this.isSubmitting = false;
          },
          complete: () => {
            this.isSubmitting = false;
          }
        });
    };

    if (formValue.userType !== UserRole.SIMPLE_USER) {
      this.authService.validateInstitution({
        email: formValue.email,
        institution_name: effectiveInstitutionName,
        institution_type: effectiveInstitutionType,
        commune_name: commune?.name || '',
        commune_code: communeCode
      }).pipe(takeUntil(this.destroy$)).subscribe({
        next: (validationResponse) => {
          if (!validationResponse.valid) {
            this.errorMessage = validationResponse.message || 'Validation institutionnelle impossible';
            this.isSubmitting = false;
            return;
          }
          proceedToRegister();
        },
        error: (erreur) => {
          // Le refus du serveur dit quoi corriger (quelle adresse utiliser) : c'est lui qu'on montre.
          this.errorMessage = messageErreurServeur(
            erreur, 'L’institution n’a pas pu être vérifiée. Vérifiez votre connexion, puis réessayez.');
          this.isSubmitting = false;
        }
      });
    } else {
      proceedToRegister();
    }
  }

  private markFormAsTouched(): void {
    Object.keys(this.registerForm.controls).forEach(key => {
      const control = this.registerForm.get(key);
      control?.markAsTouched();
      control?.updateValueAndValidity();
    });
  }

  // Helpers pour le template
  isFieldInvalid(fieldName: string): boolean {
    const field = this.registerForm.get(fieldName);
    return !!(field && field.invalid && field.touched);
  }

  getFieldError(fieldName: string): string {
    const field = this.registerForm.get(fieldName);
    if (!field || !field.errors) return '';

    if (field.errors['required']) return 'Ce champ est requis';
    if (field.errors['email']) return 'Email invalide';
    if (field.errors['minlength']) {
      return `Minimum ${field.errors['minlength'].requiredLength} caractères`;
    }
    if (field.errors['maxlength']) {
      return `Maximum ${field.errors['maxlength'].requiredLength} caractères`;
    }
    if (field.errors['pattern']) {
      if (fieldName === 'phone') return 'Numéro de téléphone invalide';
    }
    if (field.errors['passwordStrength']) {
      const errors = field.errors['passwordStrength'];
      const missing = [];
      if (!errors.hasUpperCase) missing.push('une majuscule');
      if (!errors.hasLowerCase) missing.push('une minuscule');
      if (!errors.hasNumber) missing.push('un chiffre');
      if (!errors.hasSpecialChar) missing.push('un caractère spécial');
      return `Le mot de passe doit contenir ${missing.join(', ')}`;
    }

    return 'Champ invalide';
  }

  get isIndividual(): boolean {
    return this.registerForm.get('userType')?.value === UserRole.SIMPLE_USER;
  }

  get afficherCaseReserve(): boolean {
    return this.isIndividual && !!this.branding?.reserve_active;
  }
}