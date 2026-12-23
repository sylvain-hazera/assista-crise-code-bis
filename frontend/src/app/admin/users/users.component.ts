import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule, ReactiveFormsModule, FormBuilder, FormGroup, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Subject, takeUntil, debounceTime, distinctUntilChanged, finalize } from 'rxjs';
import { UserService } from '../../services/user.service';
import { User, UserRole } from '../../shared/models/user.model';
import { AuthService } from '../../auth/services/auth.service';
import { UserAvatarComponent } from '../../shared/components/common/user-avatar/user-avatar.component';
import { QuiAConsulteComponent } from '../../shared/components/qui-a-consulte/qui-a-consulte.component';
import { MOTIF_TELEPHONE } from '../../shared/utils/motif-telephone';

@Component({
  selector: 'app-users',
  standalone: true,
  imports: [CommonModule, FormsModule, ReactiveFormsModule, RouterLink, UserAvatarComponent, QuiAConsulteComponent],
  templateUrl: './users.component.html',
  styleUrls: ['./users.component.scss']
})
export class UsersComponent implements OnInit, OnDestroy {
  private destroy$ = new Subject<void>();

  // États
  isLoading = false;
  errorMessage = '';
  successMessage = '';
  
  // Données
  users: User[] = [];
  filteredUsers: User[] = [];
  selectedUser: User | null = null;
  
  // Filtres
  searchTerm = '';
  selectedRole: UserRole | 'ALL' = 'ALL';
  selectedStatus: 'ALL' | 'ACTIVE' | 'INACTIVE' = 'ALL';
  showFilters = false;
  
  // Pagination
  currentPage = 1;
  itemsPerPage = 10;
  totalItems = 0;
  
  // Modale
  showUserModal = false;
  isEditMode = false;
  userForm: FormGroup;
  selectedFile: File | null = null;
  previewUrl: string | null = null;
  
  // Options pour les selects
  userRoles = [
    { value: UserRole.ADMIN, label: 'Administrateur' },
    { value: UserRole.LOCAL_AUTH, label: 'Autorité locale' },
    { value: UserRole.RESCUE, label: 'Secours' },
    { value: UserRole.REGULATEUR, label: 'Régulateur de crise' },
    { value: UserRole.SIMPLE_USER, label: 'Utilisateur simple' }
  ];

  constructor(
    private userService: UserService,
    private fb: FormBuilder,
    private authService: AuthService
  ) {
    this.userForm = this.createForm();
  }

  /** Masquage redondant en zone DEMO (le backend masque déjà, UserSerializer.to_representation) :
   * page la plus sensible, on ne dépend pas d'une seule couche. */
  get isDemo(): boolean {
    return this.authService.getEnvironment() === 'DEMO';
  }

  /** Rôle, accès démonstration et activation d'un compte : le serveur ne les accepte que de
   * l'administrateur de la plateforme. Les autres comptes ne voient donc pas ces réglages :
   * l'écran annonçait « modifié avec succès » pour un changement que le serveur écartait. */
  get estAdminPlateforme(): boolean {
    return this.authService.isAdminPlateforme();
  }

  /** L'adresse et l'identifiant d'un compte ne se changent que par son titulaire ou par
   * l'administrateur de la plateforme (l'adresse ouvre le compte). */
  get identifiantsModifiables(): boolean {
    return !this.isEditMode || this.estAdminPlateforme
      || this.selectedUser?.id === this.authService.getCurrentUser()?.id;
  }

  displayEmail(user: User): string {
    return this.isDemo ? '••••••@zone.demo' : user.email;
  }

  /** username vaut souvent l'email : masqué de la même façon. */
  displayUsername(user: User): string {
    return this.isDemo ? '••••••' : user.username;
  }

  displayPhone(phone: string | null | undefined): string {
    if (!phone) return '';
    return this.isDemo ? '+33 • •• •• •• ••' : phone;
  }

  ngOnInit(): void {
    this.loadUsers();
    this.setupSearchListener();
  }

  ngOnDestroy(): void {
    this.destroy$.next();
    this.destroy$.complete();
  }

  /**
   * Crée le formulaire réactif
   */
  private createForm(): FormGroup {
    return this.fb.group({
      username: ['', [Validators.required, Validators.minLength(3)]],
      email: ['', [Validators.required, Validators.email]],
      first_name: ['', Validators.required],
      last_name: ['', Validators.required],
      telephone_utilisateur: ['', [Validators.pattern(MOTIF_TELEPHONE)]],
      type: [UserRole.SIMPLE_USER, Validators.required],
      demo_role: [''],
      password: ['', [Validators.minLength(8)]],
      confirmPassword: ['']
    }, { validator: this.passwordMatchValidator });
  }

  /**
   * Validateur pour la confirmation du mot de passe
   */
  private passwordMatchValidator(g: FormGroup) {
    const password = g.get('password')?.value;
    const confirmPassword = g.get('confirmPassword')?.value;
    
    if (password && confirmPassword && password !== confirmPassword) {
      g.get('confirmPassword')?.setErrors({ mismatch: true });
      return { mismatch: true };
    }
    return null;
  }

  /**
   * Configure l'écouteur de recherche avec debounce
   */
  private setupSearchListener(): void {
    // Recherche côté client pour l'instant.
  }

  /**
   * Charge la liste des utilisateurs
   */
  loadUsers(): void {
    this.isLoading = true;
    this.errorMessage = '';

    this.userService.getAll()
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: (users) => {
          this.users = users;
          this.applyFilters();
          this.isLoading = false;
        },
        error: (error) => {
          console.error('Erreur chargement utilisateurs:', error);
          this.errorMessage = 'Impossible de charger la liste des utilisateurs';
          this.isLoading = false;
        }
      });
  }

  /**
   * Applique les filtres sur la liste des utilisateurs
   */
  applyFilters(): void {
    let filtered = [...this.users];

    // Filtre par recherche (nom, email, username)
    if (this.searchTerm) {
      const term = this.searchTerm.toLowerCase();
      filtered = filtered.filter(user => 
        user.first_name?.toLowerCase().includes(term) ||
        user.last_name?.toLowerCase().includes(term) ||
        user.email?.toLowerCase().includes(term) ||
        user.username?.toLowerCase().includes(term) ||
        user.phone_number?.includes(term)
      );
    }

    // Filtre par rôle
    if (this.selectedRole !== 'ALL') {
      filtered = filtered.filter(user => user.type === this.selectedRole);
    }

    // is_active === false : compte désactivé.
    if (this.selectedStatus !== 'ALL') {
      const wantActive = this.selectedStatus === 'ACTIVE';
      filtered = filtered.filter(user => (user.is_active !== false) === wantActive);
    }

    this.filteredUsers = filtered;
    this.totalItems = this.filteredUsers.length;
    this.currentPage = 1; // Reset à la première page
  }

  /**
   * Réinitialise tous les filtres
   */
  resetFilters(): void {
    this.searchTerm = '';
    this.selectedRole = 'ALL';
    this.selectedStatus = 'ALL';
    this.applyFilters();
  }

  /**
   * Ouvre la modale pour créer un nouvel utilisateur
   */
  openCreateModal(): void {
    this.isEditMode = false;
    this.selectedUser = null;
    this.userForm.reset({
      type: UserRole.SIMPLE_USER,
      demo_role: ''
    });
    this.previewUrl = null;
    this.selectedFile = null;
    this.showUserModal = true;
  }

  /**
   * Ouvre la modale pour éditer un utilisateur
   */
  openEditModal(user: User): void {
    this.isEditMode = true;
    this.selectedUser = user;
    
    this.userForm.patchValue({
      username: user.username,
      email: user.email,
      first_name: user.first_name,
      last_name: user.last_name,
      telephone_utilisateur: user.phone_number,
      type: user.type,
      demo_role: user.demo_role || ''
    });
    
    // Ne pas remplir les champs mot de passe en édition
    this.userForm.get('password')?.clearValidators();
    this.userForm.get('confirmPassword')?.clearValidators();
    this.userForm.get('password')?.updateValueAndValidity();
    this.userForm.get('confirmPassword')?.updateValueAndValidity();
    
    // photo est write_only : aperçu récupéré en blob.
    this.previewUrl = null;
    if (user.photo_url) {
      this.userService.preview(user.id).subscribe({
        next: (blob) => this.previewUrl = URL.createObjectURL(blob),
        error: () => {},
      });
    }
    this.selectedFile = null;
    this.showUserModal = true;
  }

  /**
   * Ferme la modale
   */
  closeModal(): void {
    this.showUserModal = false;
    this.selectedUser = null;
    this.userForm.reset();
    this.previewUrl = null;
    this.selectedFile = null;
  }

  /**
   * Gère la sélection d'un fichier photo
   */
  onFileSelected(event: any): void {
    const file = event.target.files[0];
    if (file) {
      this.selectedFile = file;
      
      // Créer un aperçu
      const reader = new FileReader();
      reader.onload = (e: any) => {
        this.previewUrl = e.target.result;
      };
      reader.readAsDataURL(file);
    }
  }

  /**
   * Supprime la photo sélectionnée
   */
  removeSelectedFile(): void {
    this.selectedFile = null;
    this.previewUrl = null;
  }

  /**
   * Sauvegarde l'utilisateur (création ou modification)
   */
  saveUser(): void {
    if (this.userForm.invalid) {
      Object.keys(this.userForm.controls).forEach(key => {
        this.userForm.get(key)?.markAsTouched();
      });
      return;
    }

    this.isLoading = true;
    this.errorMessage = '';

    const formData = new FormData();
    const formValue = this.userForm.value;

    // Ajouter les champs au FormData
    // Identifiant et adresse d'un autre compte : le serveur ne les accepte que de
    // l'administrateur de la plateforme, ils ne partent donc pas pour les autres.
    if (formValue.username && this.identifiantsModifiables) formData.append('username', formValue.username);
    if (formValue.email && this.identifiantsModifiables) formData.append('email', formValue.email);
    if (formValue.first_name) formData.append('first_name', formValue.first_name);
    if (formValue.last_name) formData.append('last_name', formValue.last_name);
    // Le champ du formulaire s'appelle `telephone_utilisateur` ; le serveur attend
    // `phone_number`. En modification il part même vide, pour pouvoir effacer un numéro.
    const telephone = (formValue.telephone_utilisateur ?? '').trim();
    if (telephone || this.isEditMode) formData.append('phone_number', telephone);
    // Rôle et accès démonstration : à la création, ou quand l'administrateur de la plateforme
    // les a réellement changés. Les renvoyer à chaque modification d'un nom ou d'un téléphone
    // n'avait pas de sens, et le serveur les écarte pour tout autre compte.
    const enCreation = !(this.isEditMode && this.selectedUser);
    const roleDemo = formValue.demo_role || '';
    if (enCreation) {
      if (formValue.type) formData.append('type', formValue.type);
      formData.append('demo_role', roleDemo);
    } else if (this.estAdminPlateforme) {
      if (formValue.type && formValue.type !== this.selectedUser!.type) formData.append('type', formValue.type);
      // Une chaîne vide retire l'accès démo.
      if (roleDemo !== (this.selectedUser!.demo_role || '')) formData.append('demo_role', roleDemo);
    }

    // Ajouter le mot de passe seulement en création ou si modifié
    if (formValue.password && !this.isEditMode) {
      formData.append('password', formValue.password);
    }

    // Ajouter la photo si sélectionnée
    if (this.selectedFile) {
      formData.append('photo', this.selectedFile);
    }

    const request = this.isEditMode && this.selectedUser
      ? this.userService.update(this.selectedUser.id, formData)
      : this.userService.create(formData);

    // `finalize` et non `complete` : après une erreur, `complete` n'est jamais appelé, le bouton
    // restait grisé et le tableau remplacé par l'indicateur de chargement.
    request.pipe(takeUntil(this.destroy$), finalize(() => { this.isLoading = false; }))
      .subscribe({
        next: (savedUser) => {
          this.successMessage = this.isEditMode 
            ? 'Utilisateur modifié avec succès' 
            : 'Utilisateur créé avec succès';
          
          this.closeModal();
          this.loadUsers(); // Recharger la liste
          
          // Auto-hide success message after 3 seconds
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur sauvegarde utilisateur:', error);
          this.errorMessage = 'Erreur lors de la sauvegarde de l\'utilisateur';
          
          // Gérer les erreurs de validation du backend
          if (error.error && typeof error.error === 'object') {
            const backendErrors = error.error;
            Object.keys(backendErrors).forEach(key => {
              const control = this.userForm.get(key);
              if (control) {
                const message = backendErrors[key];
                control.setErrors({ backend: Array.isArray(message) ? message.join(', ') : String(message) });
              }
            });
          }
        }
      });
  }

  /** Désactive le compte (is_active=false), jamais de suppression réelle. */
  deleteUser(user: User): void {
    if (!confirm(`Désactiver le compte de ${user.first_name} ${user.last_name} ? Le compte reste dans l'historique, réactivable à tout moment.`)) {
      return;
    }

    this.isLoading = true;

    this.userService.delete(user.id)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: () => {
          this.successMessage = 'Compte désactivé avec succès';
          this.loadUsers();
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur désactivation utilisateur:', error);
          this.errorMessage = 'Impossible de désactiver le compte';
          this.isLoading = false;
        }
      });
  }

  /**
   * Réactive un compte utilisateur désactivé (voir deleteUser).
   */
  /** Renvoie le lien d'activation à un compte créé sans l'avoir reçu (25/10/2026). Le lien est
   * régénéré côté serveur : celui d'origine a pu expirer (7 jours). */
  renvoyerActivation(user: User): void {
    if (!confirm(`Renvoyer le lien d'activation à ${user.email} ?`)) {
      return;
    }

    this.isLoading = true;

    this.userService.renvoyerActivation(user.id)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: (res) => {
          this.successMessage = res.message || `Lien d'activation renvoyé à ${user.email}.`;
          this.isLoading = false;
        },
        error: (err) => {
          this.errorMessage = err?.error?.error || "Impossible de renvoyer le lien d'activation.";
          this.isLoading = false;
        },
      });
  }

  reactiverUser(user: User): void {
    if (!confirm(`Réactiver le compte de ${user.first_name} ${user.last_name} ?`)) {
      return;
    }

    this.isLoading = true;

    this.userService.reactiver(user.id)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: () => {
          this.successMessage = 'Compte réactivé avec succès';
          this.loadUsers();
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur réactivation utilisateur:', error);
          this.errorMessage = 'Impossible de réactiver le compte';
          this.isLoading = false;
        }
      });
  }

  /**
   * Envoie à l'utilisateur un email lui permettant de réinitialiser son mot de passe
   */
  sendPasswordReset(user: User): void {
    if (!confirm(`Envoyer un email de réinitialisation de mot de passe à ${user.email} ?`)) {
      return;
    }

    this.isLoading = true;
    this.userService.sendPasswordReset(user.id)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: () => {
          this.successMessage = `Email de réinitialisation envoyé à ${user.email}`;
          this.isLoading = false;
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur envoi email de réinitialisation:', error);
          this.errorMessage = "Impossible d'envoyer l'email de réinitialisation";
          this.isLoading = false;
        }
      });
  }

  /** Le compte a-t-il un code de sécurité actif ? (visible des seuls administrateurs) */
  secondFacteurActif(user: User): boolean {
    return !!user.second_facteur?.actif;
  }

  /**
   * Retire le code de sécurité d'un compte (téléphone perdu, codes de secours perdus).
   * C'est aussi ce que demanderait quelqu'un qui se fait passer pour le titulaire : la
   * question le rappelle, l'acte est tracé et le titulaire est prévenu par e-mail.
   */
  reinitialiserSecondFacteur(user: User): void {
    if (!confirm(
      `Retirer le code de sécurité de ${user.email} ?\n\n`
      + "À ne faire que si vous êtes certain de parler au titulaire du compte : sans ce code, "
      + "son mot de passe suffit à préparer un nouveau téléphone.\n\n"
      + "Il devra activer un nouveau code à sa prochaine connexion, et il est prévenu par e-mail.")) {
      return;
    }
    this.isLoading = true;
    this.userService.reinitialiserSecondFacteur(user.id)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: (reponse) => {
          user.second_facteur = reponse.user.second_facteur;
          this.successMessage = `Code de sécurité retiré pour ${user.email}`;
          this.isLoading = false;
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          this.errorMessage = error.error?.error || 'Impossible de retirer le code de sécurité';
          this.isLoading = false;
        }
      });
  }

  /**
   * Valide un utilisateur (changement de rôle)
   */
  upgradeUser(user: User): void {
    // Cette méthode change le rôle d'UTIL_SIMPLE vers un rôle plus élevé
    if (user.type !== UserRole.SIMPLE_USER) {
      alert('Cet utilisateur est déjà validé');
      return;
    }

    const newRole = prompt('Choisir le nouveau rôle (ADMIN, AUT_LOCALE, SECOURS):');
    if (!newRole) return;

    const roleMap: { [key: string]: UserRole } = {
      'ADMIN': UserRole.ADMIN,
      'AUT_LOCALE': UserRole.LOCAL_AUTH,
      'SECOURS': UserRole.RESCUE
    };

    if (!roleMap[newRole]) {
      alert('Rôle invalide');
      return;
    }

    const formData = new FormData();
    formData.append('type', roleMap[newRole]);

    this.isLoading = true;
    this.userService.update(user.id, formData)
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: () => {
          this.successMessage = 'Utilisateur validé avec succès';
          this.loadUsers();
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur validation utilisateur:', error);
          this.errorMessage = 'Impossible de valider l\'utilisateur';
          this.isLoading = false;
        }
      });
  }

  /**
   * Active/désactive un utilisateur
   */
  toggleUserStatus(user: User): void {
    // Réservé à l'administrateur de la plateforme : pour tout autre compte le serveur répond
    // sans rien changer, et l'écran annonçait un succès.
    if (!this.estAdminPlateforme) {
      this.errorMessage = "Seul l'administrateur de la plateforme peut activer ou désactiver un compte.";
      return;
    }
    const voulu = !user.enabled;
    const moi = this.authService.getCurrentUser()?.id;
    const validateurs = [...(user.validator ?? [])];
    if (moi) validateurs.push(String(moi));

    this.isLoading = true;
    // Seuls les deux champs concernés partent, et la ligne n'est changée qu'à la réponse.
    this.userService.update(user.id, { enabled: voulu, validator: validateurs })
      .pipe(takeUntil(this.destroy$))
      .subscribe({
        next: (maj) => {
          // Le serveur a le dernier mot : on annonce l'état qu'il a réellement enregistré.
          if (maj?.enabled !== undefined && maj.enabled !== voulu) {
            this.errorMessage = "Le serveur n'a pas modifié l'état de ce compte.";
            this.isLoading = false;
            return;
          }
          this.successMessage = `Utilisateur ${voulu ? 'activé' : 'désactivé'} avec succès`;
          this.loadUsers();
          setTimeout(() => this.successMessage = '', 3000);
        },
        error: (error) => {
          console.error('Erreur modification statut:', error);
          this.errorMessage = 'Impossible de modifier le statut';
          this.isLoading = false;
        }
      });
  }

  /**
   * Vérifie si un champ du formulaire est invalide
   */
  isFieldInvalid(fieldName: string): boolean {
    const field = this.userForm.get(fieldName);
    return field ? field.invalid && (field.dirty || field.touched) : false;
  }

  /**
   * Obtient le libellé d'un rôle
   */
  getRoleLabel(role: UserRole): string {
    const roleObj = this.userRoles.find(r => r.value === role);
    return roleObj ? roleObj.label : role;
  }

  /**
   * Obtient la classe CSS pour le badge de rôle
   */
  getRoleBadgeClass(role: UserRole): string {
    const classes = {
      [UserRole.ADMIN]: 'badge-admin',
      [UserRole.LOCAL_AUTH]: 'badge-local',
      [UserRole.RESCUE]: 'badge-rescue',
      [UserRole.SIMPLE_USER]: 'badge-simple',
      [UserRole.REGULATEUR]: 'badge-regulateur'
    };
    return classes[role] || 'badge-default';
  }

  /**
   * Obtient les éléments paginés
   */
  get paginatedUsers(): User[] {
    const start = (this.currentPage - 1) * this.itemsPerPage;
    const end = start + this.itemsPerPage;
    return this.filteredUsers.slice(start, end);
  }

  /**
   * Calcule le nombre total de pages
   */
  get totalPages(): number {
    return Math.ceil(this.totalItems / this.itemsPerPage);
  }

  /**
   * Change de page
   */
  changePage(page: number): void {
    if (page >= 1 && page <= this.totalPages) {
      this.currentPage = page;
    }
  }
}