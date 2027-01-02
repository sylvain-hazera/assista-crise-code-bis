import { Component, OnInit, inject } from '@angular/core';
import { FormBuilder, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { FormsModule } from '@angular/forms';
import { CrisisService } from '../../../services/crisis.service';
import { ActivatedRoute, Router } from '@angular/router';
import { AlertesAutomatiquesService } from '../../../services/alertes-automatiques.service';
import { Status } from '../../../shared/models/status.model';
import { CommonModule } from '@angular/common';
import { CriseACandidater, CrisisPayload, Territoire, TerritoiresCrise } from '../../../shared/models/crisis.model';
import { forkJoin } from 'rxjs';
import { AuthService } from '../../../auth/services/auth.service';
import { ZoneMapComponent } from '../../../shared/components/common/zone-map/zone-map.component';
import { identifiantClient, messageEchecEnvoi } from '../../../shared/utils/envoi-public';
import { AddressPickerComponent } from '../../../shared/components/common/address-picker/address-picker.component';
import { ContactInstitutionService } from '../../../services/contact-institution.service';
import { InstitutionService } from '../../../services/institution.service';
import { LocationService } from '../../../services/location.service';
import { BesoinService } from '../../../services/besoin.service';
import { ImplicationService } from '../../../services/implication.service';
import { ContactInstitution, Institution } from '../../../shared/models/institution.model';
import { Besoin } from '../../../shared/models/besoin.model';
import { UserRole } from '../../../shared/models/user.model';
import { AddressResult } from '../../../shared/models/address-result.model';
import { ValidationSummaryComponent } from '../../../shared/components/public/validation-summary/validation-summary.component';
import { messageErreurServeur } from '../../../shared/utils/message-erreur';
import { centreParDefaut } from '../../../shared/utils/territoire';

type Lieu = 'commune' | 'adresse' | 'departements' | 'regions' | 'pays';
type ResponsableMode = 'moi' | 'contact' | 'email';

@Component({
  selector: 'app-declare-crisis-form',
  standalone: true,
  imports: [ReactiveFormsModule, FormsModule, CommonModule, ZoneMapComponent, AddressPickerComponent, ValidationSummaryComponent],
  templateUrl: './declare-crisis-form.component.html',
  styleUrl: './declare-crisis-form.component.scss'
})
export class DeclareCrisisFormComponent implements OnInit{
  crisisForm!: FormGroup;
  selectedFile: File | null = null;
  fileName: string = 'Choisir une photo';
  zoneWkt: string | null = null;

  onZoneChange(wkt: string | null): void {
    this.zoneWkt = wkt;
  }

  // ── Institution déclarante / thèmes / responsable ──────────────
  isAdmin = false;
  myInstitutions: Institution[] = [];
  allInstitutions: Institution[] = [];
  private allContacts: ContactInstitution[] = [];
  institutionContacts: ContactInstitution[] = [];
  besoins: Besoin[] = [];

  /** Un admin (pas rattaché à une institution) peut déclarer pour n'importe laquelle ;
   * un acteur institutionnel reste limité aux siennes. */
  get selectableInstitutions(): Institution[] {
    return this.isAdmin ? this.allInstitutions : this.myInstitutions;
  }

  selectedInstitutionId: string | null = null;
  selectedThemes: string[] = [];
  responsableMode: ResponsableMode = 'moi';
  responsableContactId: string | null = null;
  responsableEmail = '';

  /** Une mairie déclare le plus souvent pour toute sa commune : c'est proposé d'office, sans
   * adresse à chercher (02/01/2027, une mairie avait abandonné sur ce champ). */
  lieu: Lieu = 'adresse';
  commune: AddressResult | null = null;

  choisirLieu(lieu: Lieu): void {
    this.lieu = lieu;
    this.choisis = [];
    if (this.surTerritoire) this.zoneWkt = null;   // la carte de dessin disparaît avec son tracé
    this.onAddressSelected(lieu === 'commune' ? this.commune : null);
  }

  /** Une tempête ne tient pas à une adresse : département, région ou pays (02/01/2027, Sylvain).
   * Réservé à l'administrateur et aux autorités de ce niveau ; une mairie déclare chez elle. */
  territoires: TerritoiresCrise | null = null;
  /** Codes des départements ou des régions retenus, selon `lieu`. */
  choisis: string[] = [];
  outreMer = true;

  get surTerritoire(): boolean { return this.lieu === 'departements' || this.lieu === 'regions' || this.lieu === 'pays'; }

  private get listeTerritoires(): Territoire[] {
    return (this.lieu === 'regions' ? this.territoires?.regions : this.territoires?.departements) ?? [];
  }

  get territoiresAProposer(): Territoire[] { return this.listeTerritoires.filter(t => !this.choisis.includes(t.code)); }

  get territoiresChoisis(): Territoire[] { return this.listeTerritoires.filter(t => this.choisis.includes(t.code)); }

  ajouterTerritoire(code: string): void {
    if (code && !this.choisis.includes(code)) this.choisis = [...this.choisis, code];
  }

  retirerTerritoire(code: string): void { this.choisis = this.choisis.filter(c => c !== code); }

  /** Les départements de la crise ; vide quand elle a une adresse. */
  get departementsDeLaCrise(): string[] {
    if (this.lieu === 'departements') return this.choisis;
    if (this.lieu === 'regions') {
      return (this.territoires?.regions ?? []).filter(r => this.choisis.includes(r.code)).flatMap(r => r.departements);
    }
    if (this.lieu === 'pays') {
      return (this.territoires?.departements ?? []).map(d => d.code).filter(c => this.outreMer || !/^9[78]/.test(c));
    }
    return [];
  }

  private chargerTerritoires(): void {
    this.crisisService.territoires().subscribe({
      next: t => this.territoires = t.peut_declarer ? t : null,
      error: () => { /* la déclaration à une adresse reste possible */ },
    });
  }

  private proposerLaCommune(): void {
    const institution = this.selectableInstitutions.find(i => i.id === this.selectedInstitutionId);
    const code = institution?.commune_code;
    if (this.lieu === 'commune') this.choisirLieu('adresse');
    this.commune = null;
    if (!code) return;
    forkJoin({ nom: this.locationService.getCommuneName(code), centre: this.locationService.getCommuneCentre(code) })
      .subscribe({
        next: ({ nom, centre }) => {
          if (this.selectedInstitutionId !== institution!.id) return;
          this.commune = { label: nom.name, street: '', postcode: nom.codePostal ?? '', city: nom.name, citycode: code, ...centre };
          if (!this.selectedAddress && !this.surTerritoire) this.choisirLieu('commune');   // jamais par-dessus un lieu déjà choisi
        },
        error: () => { /* l'adresse reste à choisir, comme avant */ },
      });
  }

  /** Un même événement = une seule crise, que chaque commune rejoint (02/01/2027, Sylvain) : les
   * crises ouvertes alentour passent avant le formulaire. */
  crisesOuvertes: CriseACandidater[] = [];
  autreEvenement = false;
  rejointe = '';
  erreurRejoindre = '';

  get proposerDeRejoindre(): boolean { return this.crisesOuvertes.length > 0 && !this.autreEvenement; }

  get resteARejoindre(): boolean { return this.crisesOuvertes.some(c => c.situation.acteur !== 'VALIDEE'); }

  private chargerCrisesOuvertes(): void {
    this.crisisService.candidatures(true).subscribe({
      next: ({ institution, crises }) => {
        // Une association propose son aide, elle n'est pas touchée : ce chemin n'est pas le sien.
        if (!institution?.publique || institution.id !== this.selectedInstitutionId) return;
        this.crisesOuvertes = crises.filter(c => !c.essai && !c.situation.loin);
      },
      error: () => { /* la déclaration reste possible sans cette liste */ },
    });
  }

  rejoindre(crise: CriseACandidater): void {
    if (this.rejointe) return;
    this.rejointe = crise.id;
    this.erreurRejoindre = '';
    this.implicationService.create({
      crise: crise.id, institution: this.selectedInstitutionId, type_implication: 'ACTEUR',
      themes: this.selectedThemes, responsable: this.authService.getCurrentUser()?.id,
    } as any).subscribe({
      next: () => {
        if (this.alerteSource) {
          this.alertesService.relierCrise(this.alerteSource, crise.id).subscribe({ error: () => {} });
        }
        // Comme après une déclaration : ses points, ses équipes.
        this.router.navigate(['/admin/crises', crise.id, 'demarrage']);
      },
      error: (err) => {
        this.rejointe = '';
        this.erreurRejoindre = messageErreurServeur(err, "Votre commune n'a pas pu être ajoutée. Réessayez.");
      },
    });
  }

  ouvrir(crise: CriseACandidater): void {
    this.router.navigate(['/admin/crises'], { queryParams: { id: crise.id } });
  }

  onInstitutionChange(id: string): void {
    this.selectedInstitutionId = id || null;
    this.institutionContacts = this.selectedInstitutionId
      ? this.allContacts.filter(c => c.institution === this.selectedInstitutionId && c.actif)
      : [];
    this.responsableContactId = null;
    this.proposerLaCommune();
  }

  toggleTheme(besoinId: string, checked: boolean): void {
    this.selectedThemes = checked
      ? [...this.selectedThemes, besoinId]
      : this.selectedThemes.filter(id => id !== besoinId);
  }

  // ── Thèmes à l'écoute : menu pliable, local jusqu'à la soumission ──
  besoinsDropdownOpen = false;
  expandedBesoinGroups = new Set<string>();

  get besoinGroups(): { parent: Besoin; children: Besoin[] }[] {
    const topLevel = this.besoins.filter(b => !b.parent);
    return topLevel.map(parent => ({
      parent,
      children: this.besoins.filter(b => b.parent === parent.id),
    }));
  }

  toggleBesoinGroupExpand(parentId: string): void {
    if (this.expandedBesoinGroups.has(parentId)) this.expandedBesoinGroups.delete(parentId);
    else this.expandedBesoinGroups.add(parentId);
  }

  isBesoinGroupExpanded(parentId: string): boolean {
    return this.expandedBesoinGroups.has(parentId);
  }

  besoinGroupState(group: { parent: Besoin; children: Besoin[] }): 'all' | 'some' | 'none' {
    const ids = [group.parent.id, ...group.children.map(c => c.id)];
    const selected = ids.filter(id => this.selectedThemes.includes(id)).length;
    if (selected === 0) return 'none';
    return selected === ids.length ? 'all' : 'some';
  }

  /** Coche ou décoche le thème parent et tous ses sous-thèmes. */
  toggleBesoinGroup(group: { parent: Besoin; children: Besoin[] }): void {
    const groupIds = [group.parent.id, ...group.children.map(c => c.id)];
    const tout = groupIds.every(id => this.selectedThemes.includes(id));
    this.selectedThemes = tout
      ? this.selectedThemes.filter(id => !groupIds.includes(id))
      : [...new Set([...this.selectedThemes, ...groupIds])];
  }

  /** Tout cocher / tout décocher. */
  get allBesoinsChecked(): boolean {
    return this.besoins.length > 0 && this.besoins.every(b => this.selectedThemes.includes(b.id));
  }

  toggleAllBesoins(): void {
    this.selectedThemes = this.allBesoinsChecked ? [] : this.besoins.map(b => b.id);
  }

  selectedAddress: AddressResult | null = null;

  // Centre de la minimap : champs mis à jour seulement quand selectedAddress change (un getter
  // recréerait le tableau et relancerait flyTo en boucle).
  zoneMapCenter: [number, number] = centreParDefaut();
  zoneMapZoom = 6;

  onAddressSelected(addr: AddressResult | null): void {
    this.selectedAddress = addr;
    if (addr) {
      this.zoneMapCenter = [addr.longitude, addr.latitude];
      this.zoneMapZoom = 13;
    }
  }

    eventTypeOptions: { value: string; label: string }[] = [
    { value: '', label: 'Dropdown' },
    { value: 'INCENDIE', label: 'Incendie' },
    { value: 'INONDATION', label: 'Inondation' },
    { value: 'TEMPETE', label: 'Tempête' },
    { value: 'ACCIDENT', label: 'Accident' },
    { value: 'CATASTROPHE_NATURELLE', label: 'Catastrophe naturelle' },
    { value: 'AUTRE', label: 'Autre' }
  ];

  constructor(
    private formBuilder: FormBuilder,
    private router: Router,
    private crisisService: CrisisService,
    private authService: AuthService,
    private contactInstitutionService: ContactInstitutionService,
    private institutionService: InstitutionService,
    private besoinService: BesoinService,
    private implicationService: ImplicationService,
  ) {}

  private locationService = inject(LocationService);
  private route = inject(ActivatedRoute, { optional: true });
  private alertesService = inject(AlertesAutomatiquesService);
  /** L'alerte automatique d'où vient cette déclaration (24/11/2026) : reliée à la crise créée. */
  private alerteSource: string | null = null;

  ngOnInit() {
    this.initForm();
    this.preremplirDepuisAlerte();
    this.loadInstitutionContext();
    this.chargerTerritoires();
  }

  /** Une crise ouverte depuis une alerte automatique arrive préremplie (type, titre, lieu) ;
   * la personne relit et valide comme d'habitude. */
  private preremplirDepuisAlerte(): void {
    const p = this.route?.snapshot.queryParamMap;
    if (!p?.get('alerte')) { return; }
    this.alerteSource = p.get('alerte');
    const type = p.get('type') ?? '';
    this.crisisForm.patchValue({
      eventType: this.eventTypeOptions.some(o => o.value === type) ? type : 'AUTRE',
      title: p.get('titre') ?? '',
      description: p.get('description') ?? '',
    });
    const latitude = Number(p.get('latitude')), longitude = Number(p.get('longitude'));
    if (p.get('latitude') && p.get('longitude') && !isNaN(latitude) && !isNaN(longitude)) {
      this.onAddressSelected({ label: `Lieu de l'alerte (${latitude.toFixed(3)}, ${longitude.toFixed(3)})`, street: '',
                               postcode: '', city: '', citycode: '', latitude, longitude });
    }
  }

  private loadInstitutionContext(): void {
    forkJoin({
      contacts: this.contactInstitutionService.getAll(),
      institutions: this.institutionService.getAll(),
      besoins: this.besoinService.getAll(),
    }).subscribe({
      next: ({ contacts, institutions, besoins }) => {
        this.allContacts = contacts;
        this.allInstitutions = institutions;
        this.besoins = besoins;
        // Tout est coché au départ : la collectivité qui déclare suit tous les thèmes et retire
        // ceux qui ne la concernent pas. Sans thème, elle n'était pas responsable de la crise et
        // aucun habitant ne pouvait y déposer de demande (31/12/2026).
        this.selectedThemes = besoins.map(b => b.id);
        const me = this.authService.getCurrentUser();
        this.isAdmin = me?.type === UserRole.ADMIN;
        const mesContacts = contacts.filter(c => c.utilisateur === me?.id && c.actif);
        const myInstitutionIds = new Set(mesContacts.map(c => c.institution));
        this.myInstitutions = institutions.filter(i => myInstitutionIds.has(i.id!));
        // Un non-admin ne choisit pas son institution : contact principal en priorité, sinon la première.
        if (!this.isAdmin && this.myInstitutions.length > 0) {
          const principal = mesContacts.find(c => c.contact_principal);
          this.onInstitutionChange(principal?.institution ?? this.myInstitutions[0].id!);
          this.chargerCrisesOuvertes();
        }
      },
      error: (err) => console.error('Erreur chargement contexte institution:', err),
    });
  }

  initForm(): void {
    this.crisisForm = this.formBuilder.group({
      eventType: ['', Validators.required],
      title: ['', Validators.required],
      description: ['', [Validators.minLength(10)]],
      image: [null],
    });

  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    if (input.files && input.files[0]) {
      this.selectedFile = input.files[0];
      this.fileName = this.selectedFile.name;

      // Vérifier le type de fichier
      const validTypes = ['image/jpeg', 'image/jpg', 'image/png', 'image/gif'];
      if (!validTypes.includes(this.selectedFile.type)) {
        alert('Veuillez sélectionner une image valide (JPEG, PNG, GIF)');
        this.selectedFile = null;
        this.fileName = 'Choisir une photo';
        return;
      }

      // Vérifier la taille (max 5MB)
      if (this.selectedFile.size > 5 * 1024 * 1024) {
        alert('L\'image ne doit pas dépasser 5MB');
        this.selectedFile = null;
        this.fileName = 'Choisir une photo';
        return;
      }

      this.crisisForm.patchValue({ image: this.selectedFile });
    }
  }

  // Résumé des erreurs au-dessus du bouton d'envoi.
  formErrors: string[] = [];

  private validationErrors(): string[] {
    const errors: string[] = [];
    const f = this.crisisForm;
    if (f.get('eventType')?.invalid) errors.push("Le type d'événement est obligatoire.");
    if (f.get('title')?.invalid) errors.push('Le titre est obligatoire.');
    if (f.get('description')?.invalid) errors.push('La description doit contenir au moins 10 caractères.');
    if (this.surTerritoire) {
      if (!this.departementsDeLaCrise.length) {
        errors.push(`Indiquez où se passe la crise : ajoutez au moins ${this.lieu === 'regions' ? 'une région' : 'un département'}.`);
      }
    } else if (!this.selectedAddress) errors.push('Indiquez où se passe la crise : choisissez une adresse dans la liste proposée.');
    if (this.selectedInstitutionId && this.selectedThemes.length === 0) {
      errors.push("Cochez au moins un thème à l'écoute.");
    }
    return errors;
  }

  /** Vrai dès l'appui sur le bouton et jusqu'à l'issue : un second appui déclarait la crise
   * une seconde fois. */
  envoiEnCours = false;
  /** Tiré à l'ouverture, renvoyé à chaque essai : le serveur peut y reconnaître une crise déjà
   * déclarée. */
  private readonly identifiantDepot = identifiantClient();

  onSubmit(): void {
    if (this.envoiEnCours) return;
    this.crisisForm.markAllAsTouched();
    this.formErrors = this.validationErrors();
    if (this.formErrors.length === 0) {
      const formValue = this.crisisForm.value;

      const payload: CrisisPayload = {
        name: formValue.title,
        type: formValue.eventType,
        description: formValue.description,
        // Sur un territoire, le serveur situe la crise lui-même.
        latitude: this.selectedAddress?.latitude,
        longitude: this.selectedAddress?.longitude,
        zone_departements: this.departementsDeLaCrise,
        zone: this.zoneWkt,
        author: this.authService.getCurrentUser()?.id,
        status: 'NON_TRAITEE'
      };

      const formData = this.crisisService.buildFormData(
        payload,
        this.selectedFile!
      );

      formData.append('identifiant_client', this.identifiantDepot);
      // Celle dont le plan est activé. Un administrateur qui n'en choisit pas n'active celui de personne.
      if (this.selectedInstitutionId) formData.append('institution', this.selectedInstitutionId);

      this.envoiEnCours = true;
      this.crisisService.create(formData).subscribe({
        next: (response: any) => {
          if (this.alerteSource) {
            this.alertesService.relierCrise(this.alerteSource, response.id).subscribe({ error: () => {} });
          }
          this.declareInstitutionImplication(response.id, (responsable) => this.apresDeclaration(response.id, responsable));
        },
        error: (err) => {
          this.envoiEnCours = false;
          console.error('Erreur création crise:', err?.status);

          let errorMessage = messageEchecEnvoi(err, false)
            ?? 'Erreur lors de l\'enregistrement. Veuillez réessayer.';

          if (err.status === 401) {
            errorMessage = 'Vous devez être connecté en tant qu\'administrateur ou autorité locale pour déclarer une crise.';
          } else if (err.status === 400 && err.error?.onboarding) {
            // Rattachement à l'institution non finalisé (_verifier_onboarding_termine) : redirection.
            alert(err.error.onboarding);
            this.router.navigate(['/completer-inscription']);
            return;
          } else if (err.status === 403) {
            errorMessage = 'Vous n\'avez pas les permissions nécessaires pour déclarer une crise.';
          } else if (err.status === 400 && err.error) {
            const details = Object.values(err.error).flat().join(' ');
            errorMessage = `Erreur de validation : ${details}`;
          }

          alert(errorMessage);
        }
      });
    }
  }

  goBack(): void {
    this.router.navigate(['/accueil']);
  }

  /** La crise existe. Sans responsable, les habitants ne peuvent encore rien y déposer : on le dit
   * et on ouvre la crise, où l'institution peut se déclarer. */
  private apresDeclaration(crisisId: string, responsable: boolean): void {
    if (!responsable && this.isAdmin && !this.selectedInstitutionId) {
      alert("La crise est ouverte. Aucun plan communal n'est activé et personne n'est prévenu.\n\n" +
            "Les habitants pourront y déposer leurs demandes dès qu'une mairie l'aura rejointe " +
            "(« Déclarer une crise », puis « Rejoindre avec ma commune »).");
      this.router.navigate(['/admin/crises'], { queryParams: { id: crisisId } });
      return;
    }
    if (!responsable) {
      alert("La crise est enregistrée, mais elle n'a pas encore de responsable : les habitants ne " +
            "peuvent pas y déposer de demande.\n\nDéclarez votre institution sur la fiche de la crise.");
      this.router.navigate(['/admin/crises'], { queryParams: { id: crisisId } });
      return;
    }
    // Propose d'enchaîner sur le démarrage de crise (CriseDemarrageComponent).
    const configurerMaintenant = confirm(
      "Votre crise a été enregistrée avec succès !\n\n" +
      "Voulez-vous configurer maintenant ses éléments stratégiques (cellule de crise, " +
      "centre d'accueil, centre de regroupement des moyens) ?"
    );
    if (configurerMaintenant) {
      this.router.navigate(['/admin/crises', crisisId, 'demarrage']);
    } else {
      this.router.navigate(['/accueil']);
    }
  }

  /** Déclare l'institution comme acteur de la nouvelle crise ; un échec n'annule pas la crise.
   * `suite` reçoit vrai si la crise a bien un responsable. */
  private declareInstitutionImplication(crisisId: string, suite: (responsable: boolean) => void): void {
    if (!this.selectedInstitutionId) {
      suite(false);
      return;
    }

    const payload: any = {
      crise: crisisId,
      institution: this.selectedInstitutionId,
      type_implication: 'ACTEUR',
      themes: this.selectedThemes,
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
      next: () => suite(true),
      error: (err) => {
        console.error("Erreur lors de la déclaration de l'implication :", err?.status);
        suite(false);
      },
    });
  }

}
