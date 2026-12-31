import { ConnecteursSmtpComponent } from '../connecteurs-smtp/connecteurs-smtp.component';
import { PcsRisquesComponent } from '../pcs-risques/pcs-risques.component';
import { PcsAnnuaireComponent } from '../pcs-annuaire/pcs-annuaire.component';
import { Component, OnInit, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { CommonModule } from '@angular/common';
import { Router, RouterLink } from '@angular/router';
import { FormsModule, ReactiveFormsModule, FormBuilder, FormGroup, Validators } from '@angular/forms';
import { forkJoin } from 'rxjs';

import { InstitutionService } from '../../services/institution.service';
import { ConfigurationEnvoi, ConfigurationEnvoiPatch } from '../../shared/models/configuration-envoi.model';
import { ModeleCatalogue, ModeleMessage } from '../../shared/models/brouillon-envoi.model';
import { BrouillonsEnvoiService } from '../../core/brouillons-envoi.service';
import { InstitutionTypeService } from '../../services/institution-type.service';
import { RoleOperationnelService } from '../../services/role-operationnel.service';
import { TeamService } from '../../services/team.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import { InstitutionDomaineService } from '../../services/institution-domaine.service';
import { UserService } from '../../services/user.service';
import { AuthService } from '../../auth/services/auth.service';
import { OrganisationArbreComponent } from './organisation-arbre/organisation-arbre.component';
import { PerimetreService } from '../../services/perimetre.service';
import { CompetenceService } from '../../services/competence.service';
import { AffectationRoleOperationnelService } from '../../services/affectation-role-operationnel.service';
import { LocationService, Commune } from '../../services/location.service';
import { ZoneService } from '../../services/zone.service';
import { Zone } from '../../shared/models/zone.model';
import { ConfigurationAlerteSismiqueService } from '../../services/configuration-alerte-sismique.service';
import { ConfigurationAlerteSismique } from '../../shared/models/configuration-alerte-sismique.model';
import { VeilleService } from '../../services/veille.service';
import { ConfigurationAlerteFeu, ConfigurationAlerteVigilance } from '../../shared/models/veille.model';
import { InterlocuteurAlertePCSService } from '../../services/interlocuteur-alerte-pcs.service';
import {
  InterlocuteurAlertePCS, CategorieInterlocuteurPCS, ModeAlertePCS,
  CATEGORIES_INTERLOCUTEUR_PCS, MODES_ALERTE_PCS,
} from '../../shared/models/interlocuteur-alerte-pcs.model';
import { RisqueMajeurTypeService, RisqueCommunalService } from '../../services/risque-majeur.service';
import { RisqueMajeurType, RisqueCommunal, SuggestionGeorisques } from '../../shared/models/risque-majeur.model';
import { TagSearchInputComponent } from '../../shared/components/common/tag-search-input/tag-search-input.component';
import { BlocAjoutComponent, ChampInvitation } from '../../shared/components/common/bloc-ajout/bloc-ajout.component';
import { messageErreurServeur } from '../../shared/utils/message-erreur';
import { environment } from '../../../environments/environment';
import { MatrixSalonChatComponent } from '../teams/matrix-salon-chat/matrix-salon-chat.component';

import {
  Institution,
  InstitutionType,
  RoleOperationnel,
  ContactInstitution,
  InstitutionDomaine,
  AffectationRoleOperationnel, AtoutCatalogue } from '../../shared/models/institution.model';
import { User } from '../../shared/models/user.model';
import { Competence } from '../../shared/models/competence.model';

type MainTab = 'institutions' | 'types' | 'roles' | 'organisation';
type ModalView = 'none' | 'create' | 'edit' | 'delete' | 'detail';
type RefModalView = 'none' | 'create' | 'edit' | 'delete';
type DetailTab = 'contacts' | 'domaines' | 'regulateurs' | 'matrix' | 'alertes' | 'annuaire-pcs' | 'mes-risques' | 'envois' | 'modeles' | 'atouts';

import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

@Component({
  selector: 'app-institutions',
  standalone: true,
  imports: [OrganisationArbreComponent, PcsRisquesComponent, PcsAnnuaireComponent, TelephonePipe, CommonModule, FormsModule, ReactiveFormsModule, RouterLink, TagSearchInputComponent, MatrixSalonChatComponent, BlocAjoutComponent, ConnecteursSmtpComponent],
  templateUrl: './institutions.component.html',
  styleUrls: ['./institutions.component.scss'],
})
export class InstitutionsComponent implements OnInit {

  activeTab: MainTab = 'institutions';

  // ── Les trois gestes d'ajout (BlocAjoutComponent) ──────────────────────────
  // URLs plutot que methodes de service : le bloc est generique et sert sept destinations, lui
  // passer un service par destination reviendrait a lui faire connaitre chacune.
  readonly urlExempleInstitutions = `${environment.apiUrl}/imports/institutions/exemple/`;
  readonly urlImportInstitutions = `${environment.apiUrl}/imports/institutions/`;
  readonly urlInvitationInstitution = `${environment.apiUrl}/institutions/inviter/`;
  readonly urlExemplePersonnel = `${environment.apiUrl}/imports/personnel-communal/exemple/`;
  readonly urlImportPersonnel = `${environment.apiUrl}/imports/personnel-communal/`;
  readonly urlInvitationContact = `${environment.apiUrl}/contacts-institutions/inviter/`;

  readonly urlExempleCorrespondants = `${environment.apiUrl}/imports/correspondants-pcs/exemple/`;
  readonly urlImportCorrespondants = `${environment.apiUrl}/imports/correspondants-pcs/`;
  readonly urlExempleInterlocuteurs = `${environment.apiUrl}/imports/interlocuteurs-pcs/exemple/`;
  readonly urlImportInterlocuteurs = `${environment.apiUrl}/imports/interlocuteurs-pcs/`;

  /** Invitations toujours dans SA collectivite : le serveur l'impose aussi, on evite juste
   * d'envoyer une requete vouee au 403. */
  get monInstitutionId(): string {
    return this.authService.getCurrentUser()?.institution_id || '';
  }

  /** Le `+` des correspondants renvoie vers l'assistant, qui sait poser le role en meme temps
   * que le compte -- un formulaire local ne saurait que creer le contact. */
  allerSaisirCorrespondants(): void {
    this.router.navigate(['/admin/import-correspondants-pcs']);
  }

  /** Le `+` de l'annuaire PCS pose le focus sur la recherche juste en dessous : elle cherche
   * un interlocuteur existant AVANT d'en creer un, ce qui est la regle de cet annuaire (un
   * meme SIDPC est partage par plusieurs communes). */
  focusRechercheInterlocuteur(): void {
    const champ = document.querySelector<HTMLInputElement>('app-tag-search-input input');
    champ?.focus();
  }

  readonly champsInvitationContact: ChampInvitation[] = [
    { cle: 'email', label: 'Adresse email', type: 'email', requis: true,
      placeholder: 'dgs@mairie-exemple.fr' },
    { cle: 'fonction', label: 'Fonction', placeholder: 'DGS, secretaire de mairie...' },
    // Prenom et nom facultatifs a dessein : on invite souvent depuis une adresse de service
    // seule, et exiger un nom qu'on ne connait pas conduit a inventer « DGS DGS ».
    { cle: 'first_name', label: 'Prenom' },
    { cle: 'last_name', label: 'Nom' },
  ];

  /** Le type est propose depuis les InstitutionType existants, jamais saisi librement : un type
   * structure les permissions et le niveau de secteur, il ne se cree pas depuis une invitation
   * (meme regle que importer_institutions). */
  get champsInvitationInstitution(): ChampInvitation[] {
    return [
      { cle: 'email', label: 'Adresse email du destinataire', type: 'email', requis: true,
        placeholder: 'contact@mairie-voisine.fr' },
      { cle: 'nom', label: "Nom de l'institution", requis: true,
        placeholder: 'Mairie de Exemple-sur-Loire' },
      { cle: 'type', label: "Type d'institution", type: 'select',
        options: this.types.filter(t => t.actif !== false)
          .map(t => ({ valeur: t.libelle, libelle: t.libelle })),
        aide: 'Laissez vide si vous ne savez pas : le destinataire le renseignera.' },
    ];
  }

  institutions: Institution[] = [];
  types: InstitutionType[] = [];
  roles: RoleOperationnel[] = [];
  users: User[] = [];
  contacts: ContactInstitution[] = [];
  get peutModifierReferentiels(): boolean { return this.authService.isAdminPlateforme(); }
  domaines: InstitutionDomaine[] = [];
  competences: Competence[] = [];
  affectationsRoles: AffectationRoleOperationnel[] = [];
  /** Zones de l'institution ouverte, chargées dans openDetail. */
  zones: Zone[] = [];

  isLoading = true;
  isSaving = false;
  errorMessage = '';
  successMessage = '';
  searchQuery = '';

  // ── Institution ──
  modal: ModalView = 'none';
  selectedInstitution: Institution | null = null;
  institutionForm!: FormGroup;

  detailTab: DetailTab = 'contacts';
  showContactForm = false;
  showDomaineForm = false;
  showRegulateurForm = false;
  contactForm!: FormGroup;
  domaineForm!: FormGroup;
  regulateurForm!: FormGroup;

  contactUserQuery = '';
  showContactUserResults = false;

  // ── Type d'institution (référentiel) ──
  typeModal: RefModalView = 'none';
  selectedType: InstitutionType | null = null;
  typeForm!: FormGroup;

  // ── Rôle opérationnel (référentiel) ──
  roleModal: RefModalView = 'none';
  selectedRole: RoleOperationnel | null = null;
  roleForm!: FormGroup;

  constructor(
    private fb: FormBuilder,
    private institutionService: InstitutionService,
    private institutionTypeService: InstitutionTypeService,
    private roleOperationnelService: RoleOperationnelService,
    private contactService: ContactInstitutionService,
    private teamService: TeamService,
    private domaineService: InstitutionDomaineService,
    private userService: UserService,
    private competenceService: CompetenceService,
    private affectationRoleService: AffectationRoleOperationnelService,
    private locationService: LocationService,
    private zoneService: ZoneService,
    private configurationAlerteSismiqueService: ConfigurationAlerteSismiqueService,
    private veilleService: VeilleService,
    private brouillonsService: BrouillonsEnvoiService,
    private interlocuteurAlertePCSService: InterlocuteurAlertePCSService,
    private risqueMajeurTypeService: RisqueMajeurTypeService,
    private risqueCommunalService: RisqueCommunalService,
    private authService: AuthService,
    private router: Router,
    private perimetreService: PerimetreService,
  ) {}

  /** Un administrateur qui regarde une partie de la plateforme seulement (« Mon institution »
   * ou une autre) : la liste des contacts est réduite à ce périmètre, alors que la liste des
   * institutions montre tout. Une fiche hors périmètre paraît donc vide — on le dit
   * (23/11/2026, constaté sur la réserve communale du Porge). */
  get contactsReduitsParLaVue(): boolean {
    return this.authService.getCurrentUser()?.type === 'ADMIN'
      && this.perimetreService.choix !== PerimetreService.TOUT;
  }

  readonly categoriesInterlocuteurPCS = CATEGORIES_INTERLOCUTEUR_PCS;
  readonly modesAlertePCS = MODES_ALERTE_PCS;

  private route = inject(ActivatedRoute, { optional: true });

  ngOnInit(): void {
    this.buildForms();
    this.loadAll();
  }

  /** Ouverte sur une institution (?institution=<id>) : le bureau d'une association arrive
   * directement sur la fiche de la sienne (16/12/2026), sans chercher dans une liste. */
  private ouvrirDemandee(): void {
    const id = this.route?.snapshot?.queryParamMap?.get('institution');
    const cible = id ? this.institutions.find(i => i.id === id) : null;
    if (cible) { this.openDetail(cible); }
  }

  // ── Onglet « Envois » : identifiants propres à l'institution ──────────────────────────
  //
  // Les clés ne sont JAMAIS rendues par le serveur (voir ConfigurationEnvoi) : les champs de
  // saisie restent donc vides à l'ouverture, et une saisie laissée vide ne change rien. C'est
  // la raison d'être de `brevoCleSaisie`, distinct de la configuration elle-même.
  configEnvoi: ConfigurationEnvoi | null = null;
  configEnvoiChargement = false;
  configEnvoiEnregistrement = false;
  configEnvoiErreur = '';
  configEnvoiSucces = '';
  brevoCleSaisie = '';
  smsCleSaisie = '';
  /** Clé IntraMuros en cours de saisie : propre à chaque collectivité, jamais relue. */
  intramurosCleSaisie = '';

  // ── Onglet « Modèles » : textes réécrits par l'institution ────────────────────────────
  //
  // Le catalogue (textes par défaut, champs disponibles) vient du serveur : il vit dans le code
  // et y ajouter un message ne doit pas demander de toucher à cet écran.
  catalogue: ModeleCatalogue[] = [];
  modelesPropres: ModeleMessage[] = [];
  modelesChargement = false;
  modelesErreur = '';
  modelesSucces = '';
  modeleOuvert: string | null = null;
  modeleSujetSaisi = '';
  modeleCorpsSaisi = '';
  modeleEnregistrement = false;

  ouvrirOngletModeles(): void {
    this.detailTab = 'modeles';
    if (!this.selectedInstitution?.id) return;
    this.modelesChargement = true;
    this.modelesErreur = '';
    // Le catalogue est le même pour tous et se garde ; les textes réécrits sont ceux de
    // l'institution OUVERTE et se relisent à chaque ouverture de l'onglet.
    if (this.catalogue.length) { this.chargerModelesPropres(); return; }
    this.brouillonsService.catalogue().subscribe({
      next: (catalogue) => {
        this.catalogue = catalogue;
        this.chargerModelesPropres();
      },
      error: () => {
        this.modelesChargement = false;
        this.modelesErreur = "Impossible de charger la liste des messages.";
      },
    });
  }

  private chargerModelesPropres(): void {
    const institution = this.selectedInstitution?.id;
    if (!institution) return;
    this.brouillonsService.modelesDe(institution).subscribe({
      next: (modeles) => {
        // Une réponse arrivée après un changement de fiche n'est pas celle de l'institution ouverte.
        if (this.selectedInstitution?.id !== institution) return;
        // Jamais le texte d'une autre institution : enregistrer écrirait dans le sien.
        this.modelesPropres = modeles.filter(m => !m.institution || m.institution === institution);
        this.modelesChargement = false;
      },
      error: (err) => {
        if (this.selectedInstitution?.id !== institution) return;
        this.modelesChargement = false;
        this.modelesErreur = err?.status === 403
          ? "Seul le bureau de cette institution peut réécrire ses messages."
          : "Impossible de charger les textes réécrits.";
      },
    });
  }

  /** La version réécrite de ce message, si elle existe. */
  modelePropre(cle: string): ModeleMessage | undefined {
    return this.modelesPropres.find(m => m.cle === cle);
  }

  /** Vrai si l'institution a réécrit ce message : affiché dans la liste, pour qu'on voie d'un
   * coup d'œil ce qui est propre à l'institution et ce qui reste au défaut. */
  estReecrit(cle: string): boolean {
    const propre = this.modelePropre(cle);
    return !!propre && propre.actif && !!(propre.sujet || propre.corps);
  }

  ouvrirModele(modele: ModeleCatalogue): void {
    if (this.modeleOuvert === modele.cle) { this.modeleOuvert = null; return; }
    this.modeleOuvert = modele.cle;
    this.modelesSucces = '';
    this.modelesErreur = '';
    const propre = this.modelePropre(modele.cle);
    // Préremplissage avec le texte EFFECTIF : la version réécrite si elle existe, sinon le
    // défaut. Partir d'un champ vide obligerait à recopier le défaut pour le modifier un peu.
    this.modeleSujetSaisi = propre?.sujet || modele.sujet_defaut;
    this.modeleCorpsSaisi = propre?.corps || modele.corps_defaut;
  }

  enregistrerModele(modele: ModeleCatalogue): void {
    if (!this.selectedInstitution?.id || this.modeleEnregistrement) return;
    const propre = this.modelePropre(modele.cle);
    // On n'envoie que ce qui DIFFÈRE du défaut : un champ identique au défaut est stocké vide,
    // ce qui le fait suivre les évolutions du texte d'origine au lieu de le figer.
    const donnees = {
      institution: this.selectedInstitution.id,
      cle: modele.cle,
      sujet: this.modeleSujetSaisi === modele.sujet_defaut ? '' : this.modeleSujetSaisi,
      corps: this.modeleCorpsSaisi === modele.corps_defaut ? '' : this.modeleCorpsSaisi,
      actif: true,
    };

    this.modeleEnregistrement = true;
    this.modelesErreur = '';
    this.modelesSucces = '';
    const requete = propre
      ? this.brouillonsService.majModele(propre.id, donnees)
      : this.brouillonsService.creerModele(donnees);
    requete.subscribe({
      next: () => {
        this.modeleEnregistrement = false;
        this.modelesSucces = `« ${modele.libelle} » enregistré.`;
        this.chargerModelesPropres();
      },
      error: (err) => {
        this.modeleEnregistrement = false;
        const corps = err?.error || {};
        // Le serveur nomme les champs inconnus et rappelle ceux disponibles : l'afficher vaut
        // mieux qu'un message générique, c'est l'erreur courante (une faute de frappe dans un
        // placeholder).
        this.modelesErreur = corps.corps?.[0] || corps.sujet?.[0] || corps.cle?.[0]
          || "Erreur lors de l'enregistrement.";
      },
    });
  }

  /** Revient au texte par défaut sans perdre la version réécrite (`actif = false`). */
  revenirAuDefaut(modele: ModeleCatalogue): void {
    const propre = this.modelePropre(modele.cle);
    if (!propre || this.modeleEnregistrement) return;
    if (!confirm(`Revenir au texte par défaut pour « ${modele.libelle} » ? Votre version est `
                 + `conservée et pourra être réactivée.`)) return;
    this.modeleEnregistrement = true;
    this.brouillonsService.majModele(propre.id, { actif: false }).subscribe({
      next: () => {
        this.modeleEnregistrement = false;
        this.modelesSucces = "Texte par défaut rétabli.";
        this.modeleOuvert = null;
        this.chargerModelesPropres();
      },
      error: () => {
        this.modeleEnregistrement = false;
        this.modelesErreur = "Erreur lors du rétablissement.";
      },
    });
  }

  ouvrirOngletEnvois(): void {
    this.detailTab = 'envois';
    this.replyToSaisi = this.selectedInstitution?.email_reply_to || '';
    // Chargé à l'ouverture de l'onglet et non avec la fiche : l'endpoint est réservé au bureau
    // et répond 403 aux autres, inutile de le solliciter pour tout le monde.
    if (this.configEnvoi || !this.selectedInstitution?.id) return;
    this.configEnvoiChargement = true;
    this.configEnvoiErreur = '';
    this.institutionService.getConfigurationEnvoi(this.selectedInstitution.id).subscribe({
      next: (config) => { this.configEnvoi = config; this.configEnvoiChargement = false; },
      error: (err) => {
        this.configEnvoiChargement = false;
        this.configEnvoiErreur = err?.status === 403
          ? "Seul le bureau de cette institution peut consulter ses identifiants d'envoi."
          : "Impossible de charger la configuration d'envoi.";
      },
    });
  }

  /** Reply-To en cours de saisie dans l'onglet Envois.
   *
   * Tenu à part de `configEnvoi` parce qu'il ne lui appartient pas : il vit sur
   * l'institution (`Institution.email_reply_to`) et vaut aussi pour les messages partis du
   * SMTP Assista-Crise, quand Brevo n'est pas actif ou vient d'échouer. Il se saisit
   * néanmoins ici, qui est l'écran des emails. */
  replyToSaisi = '';

  enregistrerConfigEnvoi(): void {
    if (!this.selectedInstitution?.id || !this.configEnvoi) return;
    const config = this.configEnvoi;
    const patch: ConfigurationEnvoiPatch = {
      brevo_actif: config.brevo_actif,
      brevo_expediteur_email: config.brevo_expediteur_email,
      brevo_expediteur_nom: config.brevo_expediteur_nom,
      fournisseur_sms: config.fournisseur_sms,
      sms_expediteur: config.sms_expediteur,
      brevo_seuil_alerte_email: config.brevo_seuil_alerte_email,
      brevo_seuil_alerte_sms: config.brevo_seuil_alerte_sms,
      brevo_admin_email: config.brevo_admin_email,
      cout_unitaire_email: config.cout_unitaire_email,
      cout_unitaire_sms: config.cout_unitaire_sms,
      cout_unitaire_sms_mobimel: config.cout_unitaire_sms_mobimel,
    };
    // Une clé n'est envoyée que si elle a été saisie : un champ vide signifie « inchangée »,
    // pas « effacée ». Sans cette distinction, ouvrir l'onglet et enregistrer effacerait la
    // clé en place sans que personne ne l'ait voulu.
    if (this.brevoCleSaisie.trim()) patch.brevo_cle_api = this.brevoCleSaisie.trim();
    if (this.smsCleSaisie.trim()) patch.sms_cle_api = this.smsCleSaisie.trim();
    if (this.intramurosCleSaisie.trim()) patch.intramuros_cle_api = this.intramurosCleSaisie.trim();

    this.configEnvoiEnregistrement = true;
    this.configEnvoiErreur = '';
    this.configEnvoiSucces = '';
    this.catalogue = [];
    this.modelesPropres = [];
    this.modeleOuvert = null;
    this.modelesErreur = '';
    this.modelesSucces = '';
    const institutionId = this.selectedInstitution.id;
    this.institutionService.majConfigurationEnvoi(institutionId, patch).subscribe({
      next: (maj) => {
        this.configEnvoi = maj;
        this.brevoCleSaisie = '';
        this.smsCleSaisie = '';
    this.intramurosCleSaisie = '';
        this.intramurosCleSaisie = '';
        this.configEnvoiEnregistrement = false;
        this.configEnvoiSucces = "Configuration enregistrée.";
        this.enregistrerReplyTo(institutionId);
      },
      error: (err) => {
        this.configEnvoiEnregistrement = false;
        // Le serveur nomme le champ fautif (clé qui ne commence pas par « xkeysib- »,
        // expéditeur manquant alors que Brevo est activé) : l'afficher vaut mieux qu'un
        // message générique, ce sont exactement les deux erreurs courantes.
        const corps = err?.error || {};
        this.configEnvoiErreur =
          corps.brevo_cle_api?.[0] || corps.brevo_expediteur_email?.[0]
          || corps.error || "Erreur lors de l'enregistrement.";
      },
    });
  }

  /** Enregistre le Reply-To, qui appartient à l'institution et non à la configuration
   * d'envoi — d'où une seconde requête.
   *
   * Envoyée seulement s'il a CHANGÉ : un PATCH d'institution à chaque enregistrement de la
   * configuration écrirait une ligne de main courante pour rien, et toucherait un objet que
   * l'utilisateur n'a pas modifié. Son échec ne doit pas faire croire que rien n'a été
   * enregistré — la configuration d'envoi, elle, est déjà sauvée quand on arrive ici. */
  private enregistrerReplyTo(institutionId: string): void {
    const voulu = this.replyToSaisi.trim();
    if (voulu === (this.selectedInstitution?.email_reply_to || '')) { return; }
    this.institutionService.patch(institutionId, { email_reply_to: voulu }).subscribe({
      next: () => {
        if (this.selectedInstitution) { this.selectedInstitution.email_reply_to = voulu; }
        this.reloadInstitutions();
        this.configEnvoiSucces = "Configuration et adresse de réponse enregistrées.";
      },
      error: () => this.configEnvoiErreur =
        "Configuration enregistrée, mais l'adresse de réponse n'a pas pu être modifiée.",
    });
  }

  /** Relit les crédits chez Brevo à la demande. Le relevé automatique est espacé d'une
   * demi-heure (un appel par email envoyé doublerait le trafic vers leur API) : qui regarde
   * l'écran veut le chiffre du moment. */
  rafraichirCredits(): void {
    if (!this.selectedInstitution?.id || this.creditsEnCours) { return; }
    this.creditsEnCours = true;
    this.institutionService.getConfigurationEnvoi(this.selectedInstitution.id, true).subscribe({
      next: (config) => { this.configEnvoi = config; this.creditsEnCours = false; },
      error: () => this.creditsEnCours = false,
    });
  }

  creditsEnCours = false;

  /** Efface la clé Brevo côté serveur — geste explicite, distinct d'un champ laissé vide. */
  effacerCleBrevo(): void {
    if (!this.selectedInstitution?.id || !this.configEnvoi) return;
    if (!confirm("Effacer la clé API Brevo ? Les emails de cette institution repartiront du "
                 + "serveur Assista-Crise, avec son texte mais pas son adresse.")) return;
    this.configEnvoiEnregistrement = true;
    this.institutionService.majConfigurationEnvoi(this.selectedInstitution.id, {
      brevo_cle_api: '', brevo_actif: false,
    }).subscribe({
      next: (maj) => {
        this.configEnvoi = maj;
        this.configEnvoiEnregistrement = false;
        this.configEnvoiSucces = "Clé effacée.";
      },
      error: () => {
        this.configEnvoiEnregistrement = false;
        this.configEnvoiErreur = "Erreur lors de l'effacement.";
      },
    });
  }

  // ── Salons Matrix généraux de l'institution (permanents / bénévoles mobilisés) ─────────
  provisionnantSalonsMatrix = false;

  provisionnerSalonsMatrix(): void {
    if (!this.selectedInstitution?.id) return;
    this.provisionnantSalonsMatrix = true;
    this.institutionService.provisionnerSalonsMatrix(this.selectedInstitution.id).subscribe({
      next: () => {
        this.provisionnantSalonsMatrix = false;
        this.institutionService.getById(this.selectedInstitution!.id!).subscribe(inst => {
          this.selectedInstitution = inst;
        });
        this.showSuccess("Salons Matrix activés — le pont les crée côté serveur sous quelques dizaines de secondes.");
      },
      error: () => { this.provisionnantSalonsMatrix = false; this.showError("Erreur lors de l'activation des salons Matrix."); },
    });
  }

  chargerMessagesSalonInstitution = (type: 'PERMANENTS' | 'BENEVOLES') =>
    () => this.institutionService.getSalonMatrixMessages(this.selectedInstitution!.id!, type);

  envoyerMessageSalonInstitution = (type: 'PERMANENTS' | 'BENEVOLES') =>
    (texte: string, _urgent: boolean = false) => this.institutionService.envoyerMessageSalonMatrix(this.selectedInstitution!.id!, type, texte);

  private buildForms(): void {
    this.institutionForm = this.fb.group({
      nom: ['', [Validators.required, Validators.minLength(2)]],
      type: [null, Validators.required],
      description: [''],
      telephone: [''],
      email: ['', Validators.email],
      adresse: [''],
      commune_code: [null],
      commune_nom: [null],
      commune_code_postal: [null],
      echelon_intervention: ['COMMUNE'],
      rayon_intervention_km: [null],
      actif: [true],
    });

    this.typeForm = this.fb.group({
      code: ['', Validators.required],
      libelle: ['', Validators.required],
      description: [''],
      actif: [true],
    });

    this.roleForm = this.fb.group({
      code: ['', Validators.required],
      libelle: ['', Validators.required],
      description: [''],
      actif: [true],
    });

    this.alerteSismiqueForm = this.fb.group({
      actif: [false],
      rayon_km: [100, [Validators.required, Validators.min(1)]],
      magnitude_min: [3.5, [Validators.required, Validators.min(0)]],
    });

    this.alerteVigilanceForm = this.fb.group({
      actif: [false],
      couleur_min: [3, [Validators.required]],
    });

    this.alerteFeuForm = this.fb.group({
      actif: [false],
      rayon_km: [15, [Validators.required, Validators.min(2), Validators.max(60)]],
    });

    this.contactForm = this.fb.group({
      utilisateur: [null, Validators.required],
      fonction: ['', Validators.required],
      contact_principal: [false],
      // Facultatifs : créent aussi une affectation rôle/thème.
      role: [null],
      competence: [null],
      // Zone couverte par ce contact (préparation PCS/PICS).
      zone: [null],
    });

    this.domaineForm = this.fb.group({
      domaine: ['', Validators.required],
      valide: [true],
    });

    this.regulateurForm = this.fb.group({
      utilisateur: [null, Validators.required],
      role: [null, Validators.required],
      competence: [null],
      zone: [null],
      responsabilite: [''],
      actif: [true],
    });
  }

  /** Ce que la page charge à l'ouverture, et ce qu'elle NE charge plus.
   *
   * Corrigé le 13/11/2026 — « fais gaffe, car à terme je pourrais avoir des milliers
   * d'institutions ». Trois appels tiraient des tables entières avant le premier affichage :
   *
   * - `userService.getAll()` : tous les comptes de la plateforme, pour n'afficher qu'un nom
   *   par contact. Le serveur sert désormais `utilisateur_nom` avec le rattachement ;
   * - `contactService.getAll()` : tous les rattachements de toutes les institutions. Seuls
   *   ceux de l'institution ouverte sont demandés, à l'ouverture de son détail ;
   * - `affectationRoleService.getAll()` : idem, et les affectations suivent l'institution
   *   ouverte.
   *
   * Le commentaire précédent affirmait déjà « au chargement, seulement les miens » : c'était
   * faux, `getAll()` ne filtrait rien. À 1 000 institutions de 20 membres, cela faisait
   * 20 000 rattachements et tous les comptes rapatriés pour afficher une liste de 25 lignes.
   */
  private loadAll(): void {
    this.isLoading = true;
    forkJoin({
      institutions: this.institutionService.getAll(),
      types: this.institutionTypeService.getAll(),
      roles: this.roleOperationnelService.getAll(),
      domaines: this.domaineService.getAll(),
      competences: this.competenceService.getAll(),
    }).subscribe({
      next: ({ institutions, types, roles, domaines, competences }) => {
        this.institutions = institutions;
        this.types = types;
        this.roles = roles;
        this.domaines = domaines;
        this.competences = competences;
        // Chargés à l'ouverture d'une institution, pas avant (voir openDetail).
        this.users = [];
        this.contacts = [];
        this.affectationsRoles = [];
        this.isLoading = false;
        this.ouvrirDemandee();
      },
      error: () => {
        this.showError('Impossible de charger les données.');
        this.isLoading = false;
      },
    });
  }

  reloadInstitutions(): void { this.institutionService.getAll().subscribe(data => this.institutions = data); }
  reloadTypes(): void { this.institutionTypeService.getAll().subscribe(data => this.types = data); }
  reloadRoles(): void { this.roleOperationnelService.getAll().subscribe(data => this.roles = data); }
  reloadContacts(): void {
    const id = this.selectedInstitution?.id;
    const source = id ? this.contactService.getForInstitution(id) : this.contactService.getAll();
    source.subscribe(data => this.contacts = data);
  }
  reloadDomaines(): void { this.domaineService.getAll().subscribe(data => this.domaines = data); }
  reloadAffectationsRoles(): void {
    // Jamais `getAll()` sans filtre : à l'échelle visée, c'est la table entière pour afficher
    // les régulateurs d'une seule institution.
    const id = this.selectedInstitution?.id;
    if (!id) { this.affectationsRoles = []; return; }
    this.affectationRoleService.getAll({ institution: id })
      .subscribe(data => this.affectationsRoles = data);
  }

  // ══ Institutions — CRUD ═══════════════════════════════════════
  openCreate(): void {
    this.institutionForm.reset({ actif: true, echelon_intervention: 'COMMUNE' });
    this.modal = 'create';
  }

  /** Une mairie sans le code de sa commune n'a aucun périmètre : le serveur la refuse, l'écran le
   * dit avant (31/12/2026). Le nom seul ne suffit pas. */
  get communeManquante(): boolean {
    const v = this.institutionForm?.value;
    const code = this.types.find(t => t.id === v?.type)?.code || '';
    return code.toLowerCase() === 'mairie' && !v?.commune_code;
  }

  submitCreate(): void {
    if (this.institutionForm.invalid) { this.institutionForm.markAllAsTouched(); return; }
    if (this.communeManquante) { this.showError('Choisissez la commune de la mairie dans la liste.'); return; }
    this.isSaving = true;
    this.institutionService.create(this.corpsInstitution()).subscribe({
      next: (creee) => {
        this.reloadInstitutions();
        this.showSuccess('Institution créée.');
        this.closeModal();
        this.isSaving = false;
        // Une équipe est née avec l'institution : on propose aussitôt d'y entrer ou d'y
        // inviter ses membres. Celui qui crée n'en est pas membre d'office — un DSI crée
        // l'équipe de la médiathèque sans en faire partie.
        if (creee?.equipe_creee && creee.id) {
          this.equipeNee = { institutionId: creee.id, institutionNom: creee.nom,
                             equipeId: creee.equipe_creee.id, equipeNom: creee.equipe_creee.name };
          this.invitationsEmails = '';
          this.invitationsResultat = [];
          this.equipeRejointe = false;
        }
      },
      error: (err) => {
        // Le serveur explique le refus (type réservé au référentiel national, compte sans
        // institution) : son message vaut mieux qu'un « erreur lors de la création ».
        this.showError(messageErreurServeur(err, 'Erreur lors de la création.'), err);
        this.isSaving = false;
      },
    });
  }

  // ══ Après la création : entrer dans l'équipe, ou y inviter du monde ═══════════════════
  equipeNee: { institutionId: string; institutionNom: string; equipeId: string;
               equipeNom: string } | null = null;
  invitationsEmails = '';
  invitationsResultat: { email: string; ok: boolean; message: string }[] = [];
  invitationsEnCours = false;
  equipeRejointe = false;

  rejoindreEquipeNee(): void {
    if (!this.equipeNee) { return; }
    this.teamService.rejoindre(this.equipeNee.equipeId).subscribe({
      next: () => this.equipeRejointe = true,
      error: (err) => this.showError(
        err?.error?.error || "Impossible de rejoindre cette équipe.", err),
    });
  }

  /** Une adresse par ligne, ou séparées par des virgules : on colle une liste telle qu'on
   * l'a sous la main. Chaque adresse est traitée à part, et son résultat est DIT — une liste
   * de dix dont une échoue ne doit pas se présenter comme un succès. */
  inviterDansEquipeNee(): void {
    if (!this.equipeNee || this.invitationsEnCours) { return; }
    const emails = [...new Set(this.invitationsEmails.split(/[\s,;]+/)
      .map(e => e.trim().toLowerCase()).filter(e => e.includes('@')))];
    if (!emails.length) { return; }
    this.invitationsEnCours = true;
    this.invitationsResultat = [];
    const cible = this.equipeNee;
    let restants = emails.length;
    const fin = () => { if (--restants === 0) { this.invitationsEnCours = false; } };
    for (const email of emails) {
      this.contactService.inviter(cible.institutionId, email, cible.equipeId)
        .subscribe({
          next: () => {
            this.invitationsResultat.push({ email, ok: true, message: 'invitation envoyée' });
            fin();
          },
          error: (err) => {
            this.invitationsResultat.push({
              email, ok: false, message: err?.error?.error || "l'invitation a échoué" });
            fin();
          },
        });
    }
    this.invitationsEmails = '';
  }

  fermerEquipeNee(): void {
    this.equipeNee = null;
  }

  // ══ Atouts : ce que l'institution a déjà, et à quoi cela peut servir ══════════════════
  catalogueAtouts: AtoutCatalogue[] = [];
  atoutsCoches = new Set<string>();
  atoutsEnregistrement = false;
  atoutsSucces = '';

  ouvrirOngletAtouts(): void {
    this.detailTab = 'atouts';
    this.atoutsSucces = '';
    this.atoutsCoches = new Set(this.selectedInstitution?.atouts ?? []);
    if (!this.catalogueAtouts.length) {
      this.institutionService.catalogueAtouts().subscribe({
        next: (c) => this.catalogueAtouts = c,
        error: () => this.catalogueAtouts = [],
      });
    }
  }

  basculerAtout(cle: string): void {
    if (this.atoutsCoches.has(cle)) { this.atoutsCoches.delete(cle); }
    else { this.atoutsCoches.add(cle); }
    this.atoutsSucces = '';
  }

  enregistrerAtouts(): void {
    if (!this.selectedInstitution?.id) { return; }
    this.atoutsEnregistrement = true;
    const atouts = [...this.atoutsCoches];
    this.institutionService.patch(this.selectedInstitution.id, { atouts }).subscribe({
      next: () => {
        this.atoutsEnregistrement = false;
        if (this.selectedInstitution) { this.selectedInstitution.atouts = atouts; }
        this.atoutsSucces = 'Enregistré. Merci — ces informations aideront à savoir à qui '
          + 'faire appel le moment venu.';
        this.reloadInstitutions();
      },
      error: (err) => {
        this.atoutsEnregistrement = false;
        this.showError(err?.error?.error || "Impossible d'enregistrer.", err);
      },
    });
  }

  openEdit(institution: Institution, e?: Event): void {
    e?.stopPropagation();
    this.selectedInstitution = institution;
    this.institutionForm.patchValue({
      nom: institution.nom,
      type: institution.type,
      description: institution.description,
      telephone: institution.telephone,
      email: institution.email,
      adresse: institution.adresse,
      commune_code: institution.commune_code,
      commune_nom: institution.commune_nom,
      commune_code_postal: institution.commune_code_postal,
      echelon_intervention: institution.echelon_intervention || 'COMMUNE',
      rayon_intervention_km: institution.rayon_intervention_km ?? null,
      actif: institution.actif,
    });
    this.modal = 'edit';
  }

  communeSearchFn = (q: string) => this.locationService.searchCommunesByName(q);

  /** Étendues d'intervention d'une association (adhesion_association.py) ; le rayon se compte
   * depuis le centre de la commune du siège (15/12/2026). */
  readonly echelonsIntervention = [
    { code: 'COMMUNE', libelle: 'Commune du siège' },
    { code: 'RAYON', libelle: 'Rayon autour du siège (km)' },
    { code: 'EPCI', libelle: 'Intercommunalité' },
    { code: 'DEPARTEMENT', libelle: 'Département' },
    { code: 'REGION', libelle: 'Région' },
    { code: 'ZONE', libelle: 'Zone de défense' },
    { code: 'NATIONAL', libelle: 'National (outre-mer compris)' },
  ];

  /** Seules une AASC et une association non agréée ont une étendue : une mairie, un SDIS ou une
   * préfecture agissent selon leur type (core/adhesion_association.soumise_a_l_etendue). */
  get typeAvecEtendue(): boolean {
    const id = this.institutionForm?.value?.type;
    const code = (this.types.find(t => t.id === id)?.code || '').toLowerCase();
    return code === 'aasc' || code === 'association';
  }

  /** Le corps envoyé : sans étendue pour un type qui n'en a pas, sans rayon hors échelon RAYON. */
  private corpsInstitution(): Partial<Institution> {
    const v = { ...this.institutionForm.value };
    if (!this.typeAvecEtendue) {
      delete v.echelon_intervention;
      delete v.rayon_intervention_km;
    } else if (v.echelon_intervention !== 'RAYON') {
      v.rayon_intervention_km = null;
    }
    return v;
  }

  onCommuneSelected(commune: Commune): void {
    this.institutionForm.patchValue({
      commune_code: commune.code,
      commune_nom: commune.name,
      commune_code_postal: commune.codePostal ?? null,
    });
  }

  clearCommune(): void {
    this.institutionForm.patchValue({ commune_code: null, commune_nom: null, commune_code_postal: null });
  }

  /** Type, commune et état d'une institution existante : réservés à l'administrateur de la
   * plateforme (le serveur refuse tout l'enregistrement si l'un d'eux change). L'écran ne les
   * propose donc pas aux autres, et ne les renvoie pas. */
  get champsReserves(): boolean {
    return this.modal === 'edit' && !this.authService.isAdminPlateforme();
  }

  get typeLibelleSaisi(): string {
    return this.types.find(t => t.id === this.institutionForm?.value?.type)?.libelle ?? '—';
  }

  submitEdit(): void {
    if (!this.selectedInstitution?.id || this.institutionForm.invalid) { this.institutionForm.markAllAsTouched(); return; }
    if (this.communeManquante && !this.champsReserves) { this.showError('Choisissez la commune de la mairie dans la liste.'); return; }
    this.isSaving = true;
    const corps: Record<string, unknown> = { ...this.corpsInstitution() };
    if (this.champsReserves) {
      for (const champ of ['type', 'commune_code', 'commune_nom', 'commune_code_postal', 'actif']) { delete corps[champ]; }
    }
    this.institutionService.patch(this.selectedInstitution.id, corps as Partial<Institution>).subscribe({
      next: () => { this.reloadInstitutions(); this.showSuccess('Institution modifiée.'); this.closeModal(); this.isSaving = false; },
      error: (err) => {
        this.showError(messageErreurServeur(err, 'Erreur lors de la modification.'), err);
        this.isSaving = false;
      },
    });
  }

  openDelete(institution: Institution, e?: Event): void {
    e?.stopPropagation();
    this.selectedInstitution = institution;
    this.modal = 'delete';
  }

  confirmDelete(): void {
    if (!this.selectedInstitution?.id) return;
    this.institutionService.delete(this.selectedInstitution.id).subscribe({
      next: () => { this.reloadInstitutions(); this.showSuccess('Institution supprimée.'); this.closeModal(); },
      error: (err) => this.showError('Erreur lors de la suppression.', err),
    });
  }

  /** Un clic dans l'arbre de l'organisation ouvre la fiche, qu'elle soit dans la liste chargée
   * ou non (une fille hors de la page courante). */
  ouvrirDepuisOrganisation(id: string): void {
    const connue = this.institutions.find(i => i.id === id);
    if (connue) { this.openDetail(connue); return; }
    this.institutionService.getById(id).subscribe({ next: i => this.openDetail(i) });
  }

  openDetail(institution: Institution): void {
    this.selectedInstitution = institution;
    // Les textes réécrits sont ceux d'UNE institution : ceux de la fiche précédente ne
    // s'affichent pas, et ne se modifient pas, depuis celle-ci.
    this.modelesPropres = [];
    this.modeleOuvert = null;
    this.modelesErreur = '';
    this.modelesSucces = '';
    // Remise à zéro de l'onglet « Envois » : garder la configuration de l'institution
    // précédente ferait saisir une clé dans la mauvaise fiche.
    this.configEnvoi = null;
    this.brevoCleSaisie = '';
    this.smsCleSaisie = '';
    this.intramurosCleSaisie = '';
    this.configEnvoiErreur = '';
    this.configEnvoiSucces = '';
    // Les contacts de CETTE institution, demandés nommément. La page tirait auparavant la
    // table entière au chargement pour n'en afficher qu'une institution à la fois — et
    // l'endpoint, ouvert à tout compte authentifié, les rendait toutes lisibles.
    this.reloadContacts();
    // Les affectations de rôles suivent l'institution ouverte, comme les contacts : elles
    // étaient chargées en entier au démarrage, pour toutes les institutions de la plateforme.
    this.reloadAffectationsRoles();
    this.detailTab = 'contacts';
    this.showContactForm = false;
    this.showDomaineForm = false;
    this.showRegulateurForm = false;
    this.contactForm.reset({ contact_principal: false });
    this.contactUserQuery = '';
    this.domaineForm.reset({ valide: true });
    this.regulateurForm.reset({ actif: true });
    this.modal = 'detail';
    this.zones = [];
    if (institution.id) {
      this.zoneService.getAll(institution.id).subscribe(zones => this.zones = zones);
    }
    this.configAlerteSismique = null;
    this.alerteSismiqueForm.reset({ actif: false, rayon_km: 100, magnitude_min: 3.5 });
    if (institution.id) {
      this.configurationAlerteSismiqueService.getForInstitution(institution.id).subscribe(configs => {
        if (configs.length > 0) {
          this.configAlerteSismique = configs[0];
          this.alerteSismiqueForm.patchValue(configs[0]);
        }
      });
    }
    this.configAlerteFeu = null;
    this.alerteFeuEnregistree = false;
    this.alerteFeuForm.reset({ actif: false, rayon_km: 15 });
    if (institution.id) {
      this.veilleService.alerteFeu(institution.id).subscribe(configs => {
        if (configs.length > 0) {
          this.configAlerteFeu = configs[0];
          this.alerteFeuForm.patchValue(configs[0]);
        }
      });
    }
    this.configAlerteVigilance = null;
    this.alerteVigilanceEnregistree = false;
    this.alerteVigilanceForm.reset({ actif: false, couleur_min: 3 });
    if (institution.id) {
      this.veilleService.alerteVigilance(institution.id).subscribe(configs => {
        if (configs.length > 0) {
          this.configAlerteVigilance = configs[0];
          this.alerteVigilanceForm.patchValue(configs[0]);
        }
      });
    }
    this.chargerInterlocuteursPCS();
    this.chargerRisquesCommunaux();
    this.suggestionsGeorisques = [];
    this.suggestionsGeorisquesDateMaj = null;
    this.suggestionsGeorisquesChargees = false;
    this.suggestionsGeorisquesErreur = '';
  }

  // ══ Catalogue de risques majeurs (détail institution) ═══════════════════
  risquesCommunaux: RisqueCommunal[] = [];
  editionRisqueId: string | null = null;
  editionRisque: Partial<RisqueCommunal> = {};
  savingRisqueId: string | null = null;

  private chargerRisquesCommunaux(): void {
    this.risquesCommunaux = [];
    if (!this.selectedInstitution?.id) return;
    this.risqueCommunalService.getForInstitution(this.selectedInstitution.id).subscribe(
      (liste) => (this.risquesCommunaux = liste),
    );
  }

  /** Cherche un type de risque existant ou en crée un (catalogue extensible, RisqueMajeurType). */
  risqueSearchFn = (q: string) => this.risqueMajeurTypeService.search(q);
  risqueCreateLabelFn = (value: string) => `Créer « ${value} » comme nouveau type de risque`;
  risqueCreateFn = (nom: string) => this.risqueMajeurTypeService.create({ nom });

  onRisqueSelected(item: RisqueMajeurType): void {
    if (!this.selectedInstitution?.id) return;
    if (this.risquesCommunaux.some(r => r.risque_type === item.id)) return;
    this.risqueCommunalService.create({ institution: this.selectedInstitution.id, risque_type: item.id }).subscribe(() => this.chargerRisquesCommunaux());
  }

  // ══ Suggestions Géorisques (détail institution) ═══════════════════════
  suggestionsGeorisques: SuggestionGeorisques[] = [];
  suggestionsGeorisquesDateMaj: string | null = null;
  suggestionsGeorisquesEnCours = false;
  suggestionsGeorisquesChargees = false;
  suggestionsGeorisquesErreur = '';
  acceptationSuggestionEnCours: string | null = null;

  chargerSuggestionsGeorisques(force = false): void {
    if (!this.selectedInstitution?.id) return;
    this.suggestionsGeorisquesEnCours = true;
    this.suggestionsGeorisquesErreur = '';
    this.risqueCommunalService.suggestionsGeorisques(this.selectedInstitution.id, force).subscribe({
      next: ({ suggestions, date_maj }: { suggestions: SuggestionGeorisques[]; date_maj: string | null }) => {
        this.suggestionsGeorisques = suggestions;
        this.suggestionsGeorisquesDateMaj = date_maj;
        this.suggestionsGeorisquesChargees = true;
        this.suggestionsGeorisquesEnCours = false;
      },
      error: (err: any) => {
        this.suggestionsGeorisquesErreur = err?.error?.error || "Impossible de consulter Géorisques pour cette commune.";
        this.suggestionsGeorisquesChargees = true;
        this.suggestionsGeorisquesEnCours = false;
      },
    });
  }

  /** Réutilise ou crée le type de risque (dédoublonné par TagLikeViewSetMixin), puis le déclare. */
  accepterSuggestion(suggestion: SuggestionGeorisques): void {
    if (!this.selectedInstitution?.id || suggestion.deja_declare) return;
    this.acceptationSuggestionEnCours = suggestion.num_risque;
    this.risqueMajeurTypeService.create({ nom: suggestion.libelle }).subscribe({
      next: (type) => {
        this.risqueCommunalService.create({ institution: this.selectedInstitution!.id, risque_type: type.id }).subscribe({
          next: () => {
            suggestion.deja_declare = true;
            this.acceptationSuggestionEnCours = null;
            this.chargerRisquesCommunaux();
          },
          error: () => { this.acceptationSuggestionEnCours = null; },
        });
      },
      error: () => { this.acceptationSuggestionEnCours = null; },
    });
  }

  retirerRisqueCommunal(item: RisqueCommunal): void {
    if (!confirm(`Retirer le risque « ${item.risque_nom} » de cette commune ?`)) return;
    this.risqueCommunalService.delete(item.id).subscribe(() => this.chargerRisquesCommunaux());
  }

  commencerEditionRisque(item: RisqueCommunal): void {
    this.editionRisqueId = item.id;
    this.editionRisque = { ...item };
  }

  annulerEditionRisque(): void {
    this.editionRisqueId = null;
    this.editionRisque = {};
  }

  enregistrerRisqueCommunal(): void {
    if (!this.editionRisqueId) return;
    this.savingRisqueId = this.editionRisqueId;
    const { etat_des_lieux, enjeux } = this.editionRisque;
    this.risqueCommunalService.update(this.editionRisqueId, { etat_des_lieux, enjeux }).subscribe({
      next: () => { this.savingRisqueId = null; this.annulerEditionRisque(); this.chargerRisquesCommunaux(); },
      error: () => { this.savingRisqueId = null; },
    });
  }

  // ══ Annuaire d'alerte PCS/PICS (détail institution) ═══════════════════
  interlocuteursPCS: InterlocuteurAlertePCS[] = [];
  editionInterlocuteurId: string | null = null;
  editionInterlocuteur: Partial<InterlocuteurAlertePCS> = {};
  savingInterlocuteurId: string | null = null;

  // Public : appelee depuis le template par le bloc d'ajout (AOT refuse un membre prive).
  chargerInterlocuteursPCS(): void {
    this.interlocuteursPCS = [];
    if (!this.selectedInstitution?.id) return;
    this.interlocuteurAlertePCSService.getForInstitution(this.selectedInstitution.id).subscribe(
      (liste) => (this.interlocuteursPCS = liste),
    );
  }

  /** Utilisateurs de l'institution, rattachables à un interlocuteur pour l'envoi Matrix. */
  get utilisateursCandidatsPCS(): User[] {
    if (!this.selectedInstitution?.id) return [];
    const ids = this.contacts.filter(c => c.institution === this.selectedInstitution!.id).map(c => c.utilisateur);
    return this.users.filter(u => ids.includes(u.id));
  }

  get interlocuteursPCSParCategorie(): { categorie: CategorieInterlocuteurPCS; libelle: string; items: InterlocuteurAlertePCS[] }[] {
    return this.categoriesInterlocuteurPCS
      .map(c => ({
        categorie: c.value, libelle: c.label,
        items: this.interlocuteursPCS.filter(i => i.categorie === c.value),
      }))
      .filter(g => g.items.length > 0);
  }

  /** Recherche un interlocuteur déjà déclaré (y compris par une autre commune). */
  interlocuteurPCSSearchFn = (q: string) => this.interlocuteurAlertePCSService.search(q);

  /** Création rapide en mode TELEPHONE, complétée ensuite ; le backend rattache l'institution. */
  interlocuteurPCSCreateLabelFn = (value: string) => `Créer « ${value} » comme nouveau contact`;

  modeAlertePCSLabel(mode: ModeAlertePCS): string {
    return this.modesAlertePCS.find(m => m.value === mode)?.label ?? mode;
  }

  interlocuteurPCSCreateFn = (organisme: string) =>
    this.interlocuteurAlertePCSService.create({ organisme, nom: organisme, categorie: 'AUTRE', mode_alerte: 'TELEPHONE' });

  onInterlocuteurPCSSelected(item: InterlocuteurAlertePCS): void {
    // Rattache toujours (no-op si déjà fait) : cas d'un résultat de recherche non rattaché.
    this.interlocuteurAlertePCSService.rattacher(item.id).subscribe(() => this.chargerInterlocuteursPCS());
  }

  retirerInterlocuteurPCS(item: InterlocuteurAlertePCS): void {
    if (!confirm(`Retirer « ${item.nom} » de l'annuaire de cette commune ? (reste visible pour les autres communes qui l'utilisent déjà)`)) return;
    this.interlocuteurAlertePCSService.detacher(item.id).subscribe(() => this.chargerInterlocuteursPCS());
  }

  commencerEditionInterlocuteurPCS(item: InterlocuteurAlertePCS): void {
    this.editionInterlocuteurId = item.id;
    this.editionInterlocuteur = { ...item };
  }

  annulerEditionInterlocuteurPCS(): void {
    this.editionInterlocuteurId = null;
    this.editionInterlocuteur = {};
  }

  enregistrerInterlocuteurPCS(): void {
    if (!this.editionInterlocuteurId) return;
    this.savingInterlocuteurId = this.editionInterlocuteurId;
    const { nom, organisme, categorie, email, telephone, notes, mode_alerte, actif, utilisateur } = this.editionInterlocuteur;
    this.interlocuteurAlertePCSService.update(this.editionInterlocuteurId, {
      nom, organisme, categorie, email, telephone, notes, mode_alerte, actif, utilisateur,
    }).subscribe({
      next: () => { this.savingInterlocuteurId = null; this.annulerEditionInterlocuteurPCS(); this.chargerInterlocuteursPCS(); },
      error: () => { this.savingInterlocuteurId = null; },
    });
  }

  // ══ Alertes sismiques (détail institution) ═══════════════════
  configAlerteSismique: ConfigurationAlerteSismique | null = null;
  savingAlerteSismique = false;
  alerteSismiqueForm!: FormGroup;

  submitAlerteSismique(): void {
    if (!this.selectedInstitution?.id || this.alerteSismiqueForm.invalid) {
      this.alerteSismiqueForm.markAllAsTouched();
      return;
    }
    this.savingAlerteSismique = true;
    const brut = this.alerteSismiqueForm.getRawValue();
    const valeurs = { actif: !!brut.actif, rayon_km: Number(brut.rayon_km), magnitude_min: Number(brut.magnitude_min) };
    const request$ = this.configAlerteSismique
      ? this.configurationAlerteSismiqueService.update(this.configAlerteSismique.id, valeurs)
      : this.configurationAlerteSismiqueService.create({ institution: this.selectedInstitution.id, ...valeurs });
    request$.subscribe({
      next: (config) => {
        this.configAlerteSismique = config;
        this.savingAlerteSismique = false;
      },
      error: () => { this.savingAlerteSismique = false; },
    });
  }

  // ══ Annonce des foyers vus par satellite (détail institution) ═══════════════════
  configAlerteFeu: ConfigurationAlerteFeu | null = null;
  savingAlerteFeu = false;
  alerteFeuEnregistree = false;
  alerteFeuForm!: FormGroup;

  submitAlerteFeu(): void {
    if (!this.selectedInstitution?.id || this.alerteFeuForm.invalid) {
      this.alerteFeuForm.markAllAsTouched();
      return;
    }
    this.savingAlerteFeu = true;
    this.alerteFeuEnregistree = false;
    const brut = this.alerteFeuForm.getRawValue();
    const valeurs = { actif: !!brut.actif, rayon_km: Number(brut.rayon_km) };
    const request$ = this.configAlerteFeu
      ? this.veilleService.modifierAlerteFeu(this.configAlerteFeu.id, valeurs)
      : this.veilleService.creerAlerteFeu({ institution: this.selectedInstitution.id, ...valeurs });
    request$.subscribe({
      next: (config) => {
        this.configAlerteFeu = config;
        this.savingAlerteFeu = false;
        this.alerteFeuEnregistree = true;
      },
      error: () => { this.savingAlerteFeu = false; },
    });
  }

  // ══ Annonce de la vigilance Météo-France (détail institution) ═══════════════════
  configAlerteVigilance: ConfigurationAlerteVigilance | null = null;
  savingAlerteVigilance = false;
  alerteVigilanceEnregistree = false;
  alerteVigilanceForm!: FormGroup;

  submitAlerteVigilance(): void {
    if (!this.selectedInstitution?.id || this.alerteVigilanceForm.invalid) {
      this.alerteVigilanceForm.markAllAsTouched();
      return;
    }
    this.savingAlerteVigilance = true;
    this.alerteVigilanceEnregistree = false;
    const brut = this.alerteVigilanceForm.getRawValue();
    const valeurs = { actif: !!brut.actif, couleur_min: Number(brut.couleur_min) };
    const request$ = this.configAlerteVigilance
      ? this.veilleService.modifierAlerteVigilance(this.configAlerteVigilance.id, valeurs)
      : this.veilleService.creerAlerteVigilance({ institution: this.selectedInstitution.id, ...valeurs });
    request$.subscribe({
      next: (config) => {
        this.configAlerteVigilance = config;
        this.savingAlerteVigilance = false;
        this.alerteVigilanceEnregistree = true;
      },
      error: () => { this.savingAlerteVigilance = false; },
    });
  }

  closeModal(): void {
    this.modal = 'none';
    this.selectedInstitution = null;
  }

  // ══ Contacts (détail institution) ═════════════════════════════
  get institutionContacts(): ContactInstitution[] {
    if (!this.selectedInstitution?.id) return [];
    return this.contacts.filter(c => c.institution === this.selectedInstitution!.id);
  }

  submitContact(): void {
    if (!this.selectedInstitution?.id || this.contactForm.invalid) { this.contactForm.markAllAsTouched(); return; }
    const institution = this.selectedInstitution.id;
    const { utilisateur, fonction, contact_principal, role, competence, zone } = this.contactForm.value;

    this.contactService.create({ utilisateur, fonction, contact_principal, institution, actif: true, zone }).subscribe({
      next: () => {
        this.reloadContacts();

        // Rôle facultatif, créé dans la foulée.
        if (role) {
          this.affectationRoleService.create({ utilisateur, role, competence, institution, actif: true }).subscribe({
            next: () => {
              this.reloadAffectationsRoles();
              this.showSuccess('Contact et affectation ajoutés.');
            },
            error: (err) => this.showError("Contact ajouté, mais l'affectation du rôle a échoué.", err),
          });
        } else {
          this.showSuccess('Contact ajouté.');
        }

        this.contactForm.reset({ contact_principal: false });
        this.contactUserQuery = '';
        this.showContactForm = false;
      },
      error: (err) => this.showError("Erreur lors de l'ajout du contact.", err),
    });
  }

  /** PUT : institution/utilisateur requis en plus de `zone`. */
  setContactZone(contact: ContactInstitution, zoneId: string | null): void {
    this.contactService.update(contact.id!, {
      utilisateur: contact.utilisateur, institution: contact.institution,
      fonction: contact.fonction, contact_principal: contact.contact_principal,
      actif: contact.actif, zone: zoneId,
    }).subscribe({
      next: (updated) => {
        const idx = this.contacts.findIndex(c => c.id === updated.id);
        if (idx !== -1) this.contacts[idx] = updated;
      },
      error: (err) => this.showError('Impossible de mettre à jour la zone.', err),
    });
  }

  onContactCompetenceSearchSelected(item: Competence): void {
    if (!this.competences.find(c => c.id === item.id)) {
      this.competences = [...this.competences, item];
    }
    this.contactForm.get('competence')?.setValue(item.id);
  }

  isContactFieldInvalid(field: string): boolean {
    const control = this.contactForm.get(field);
    return !!control && control.invalid && control.touched;
  }

  get contactUserResults(): User[] {
    const q = this.contactUserQuery.trim().toLowerCase();
    if (!q) return [];
    return this.users.filter(u =>
      `${u.first_name} ${u.last_name}`.toLowerCase().includes(q)
      || (u.username || '').toLowerCase().includes(q)
      || (u.email || '').toLowerCase().includes(q)
    );
  }

  /** Les comptes ne sont plus chargés avec la page (13/11/2026, voir loadAll) : la recherche
   * du formulaire filtrait donc une liste vide. On les demande à l'ouverture du formulaire ;
   * le serveur ne rend que les comptes visibles par l'appelant. */
  ouvrirFormulaireContact(): void {
    this.showContactForm = true;
    if (this.users.length) return;
    this.userService.getAll().subscribe({
      next: users => this.users = users,
      error: err => this.showError('Impossible de charger les comptes.', err),
    });
  }

  selectContactUser(user: User): void {
    this.contactForm.get('utilisateur')?.setValue(user.id);
    this.contactUserQuery = `${user.first_name} ${user.last_name}`.trim() || user.username;
    this.showContactUserResults = false;
  }

  onContactUserQueryChange(): void {
    // Retaper invalide la sélection : il faut re-choisir un résultat.
    this.contactForm.get('utilisateur')?.setValue(null);
    this.showContactUserResults = true;
  }

  hideContactUserResultsDelayed(): void {
    // Délai pour que le (click) sur un résultat passe avant la fermeture au blur.
    setTimeout(() => this.showContactUserResults = false, 150);
  }

  deleteContact(contact: ContactInstitution): void {
    if (!contact.id) return;
    const nom = contact.utilisateur_nom || 'ce contact';
    if (!confirm(`Supprimer le rattachement de ${nom} à cette institution ? Il perd les accès qu'il lui donnait.`)) return;
    this.contactService.delete(contact.id).subscribe({
      next: () => { this.reloadContacts(); this.showSuccess('Contact supprimé.'); },
      error: (err) => this.showError('Erreur lors de la suppression du contact.', err),
    });
  }

  /** Le nom d'un compte, pris sur le RATTACHEMENT et non sur une table des comptes chargée
   * en entier. `utilisateur_nom` est servi avec chaque contact : c'est ce qui permet de ne
   * plus rapatrier tous les comptes de la plateforme pour afficher une colonne. Repli sur la
   * liste locale quand elle est peuplée (fenêtres qui choisissent un compte), puis sur un
   * fragment d'identifiant — jamais rien d'illisible sans explication. */
  userName(id: string): string {
    const contact = this.contacts.find(c => c.utilisateur === id && c.utilisateur_nom);
    if (contact?.utilisateur_nom) { return contact.utilisateur_nom; }
    const u = this.users.find(user => user.id === id);
    return u ? (`${u.first_name} ${u.last_name}`.trim() || u.username) : id.slice(0, 8);
  }

  // ══ Domaines email (détail institution) ═══════════════════════
  get institutionDomaines(): InstitutionDomaine[] {
    if (!this.selectedInstitution?.id) return [];
    return this.domaines.filter(d => d.institution === this.selectedInstitution!.id);
  }

  submitDomaine(): void {
    if (!this.selectedInstitution?.id || this.domaineForm.invalid) { this.domaineForm.markAllAsTouched(); return; }
    const payload = { ...this.domaineForm.value, institution: this.selectedInstitution.id };
    this.domaineService.create(payload).subscribe({
      next: () => {
        this.reloadDomaines();
        this.showSuccess('Domaine ajouté.');
        this.domaineForm.reset({ valide: true });
        this.showDomaineForm = false;
      },
      error: (err) => this.showError("Erreur lors de l'ajout du domaine.", err),
    });
  }

  deleteDomaine(domaine: InstitutionDomaine): void {
    if (domaine.id === undefined) return;
    if (!confirm(`Supprimer le domaine « ${domaine.domaine} » ?`)) return;
    this.domaineService.delete(domaine.id).subscribe({
      next: () => { this.reloadDomaines(); this.showSuccess('Domaine supprimé.'); },
      error: (err) => this.showError('Erreur lors de la suppression du domaine.', err),
    });
  }

  // ══ Régulateurs / responsables — thèmes (détail institution) ═══
  get institutionAffectationsRoles(): AffectationRoleOperationnel[] {
    if (!this.selectedInstitution?.id) return [];
    return this.affectationsRoles.filter(a => a.institution === this.selectedInstitution!.id);
  }

  submitRegulateur(): void {
    if (!this.selectedInstitution?.id || this.regulateurForm.invalid) { this.regulateurForm.markAllAsTouched(); return; }
    const payload = { ...this.regulateurForm.value, institution: this.selectedInstitution.id };
    this.affectationRoleService.create(payload).subscribe({
      next: () => {
        this.reloadAffectationsRoles();
        this.showSuccess('Affectation ajoutée.');
        this.regulateurForm.reset({ actif: true });
        this.showRegulateurForm = false;
      },
      error: (err) => this.showError("Erreur lors de l'affectation.", err),
    });
  }

  deleteAffectationRole(affectation: AffectationRoleOperationnel): void {
    if (!affectation.id) return;
    if (!confirm('Supprimer cette affectation de rôle ?')) return;
    this.affectationRoleService.delete(affectation.id).subscribe({
      next: () => { this.reloadAffectationsRoles(); this.showSuccess('Affectation supprimée.'); },
      error: (err) => this.showError("Erreur lors de la suppression de l'affectation.", err),
    });
  }

  roleLabel(id: string): string {
    return this.roles.find(r => r.id === id)?.libelle ?? id.slice(0, 8);
  }

  competenceLabel(id: string | null): string {
    if (!id) return 'Aucun thème précisé';
    return this.competences.find(c => c.id === id)?.nom ?? id.slice(0, 8);
  }

  zoneLabel(id: string | null): string {
    if (!id) return '—';
    return this.zones.find(z => z.id === id)?.nom ?? id.slice(0, 8);
  }

  competenceSearchFn = (q: string) => this.competenceService.search(q);
  competenceCreateFn = (nom: string) => this.competenceService.create({ nom });

  onRegulateurCompetenceSearchSelected(item: Competence): void {
    if (!this.competences.find(c => c.id === item.id)) {
      this.competences = [...this.competences, item];
    }
    this.regulateurForm.get('competence')?.setValue(item.id);
  }

  // ══ Types d'institution (référentiel) ═════════════════════════
  openCreateType(): void {
    this.typeForm.reset({ actif: true });
    this.typeModal = 'create';
  }

  submitCreateType(): void {
    if (this.typeForm.invalid) { this.typeForm.markAllAsTouched(); return; }
    this.institutionTypeService.create(this.typeForm.value).subscribe({
      next: () => { this.reloadTypes(); this.showSuccess("Type d'institution créé."); this.closeTypeModal(); },
      error: (err) => this.showError('Erreur lors de la création.', err),
    });
  }

  openEditType(type: InstitutionType, e?: Event): void {
    e?.stopPropagation();
    this.selectedType = type;
    this.typeForm.patchValue(type);
    this.typeModal = 'edit';
  }

  submitEditType(): void {
    if (!this.selectedType?.id || this.typeForm.invalid) { this.typeForm.markAllAsTouched(); return; }
    this.institutionTypeService.update(this.selectedType.id, this.typeForm.value).subscribe({
      next: () => { this.reloadTypes(); this.showSuccess('Type modifié.'); this.closeTypeModal(); },
      error: (err) => this.showError('Erreur lors de la modification.', err),
    });
  }

  openDeleteType(type: InstitutionType, e?: Event): void {
    e?.stopPropagation();
    this.selectedType = type;
    this.typeModal = 'delete';
  }

  confirmDeleteType(): void {
    if (!this.selectedType?.id) return;
    this.institutionTypeService.delete(this.selectedType.id).subscribe({
      next: () => { this.reloadTypes(); this.showSuccess('Type supprimé.'); this.closeTypeModal(); },
      error: (err) => this.showError('Erreur lors de la suppression (probablement encore utilisé par une institution).', err),
    });
  }

  closeTypeModal(): void { this.typeModal = 'none'; this.selectedType = null; }

  // ══ Rôles opérationnels (référentiel) ═════════════════════════
  openCreateRole(): void {
    this.roleForm.reset({ actif: true });
    this.roleModal = 'create';
  }

  submitCreateRole(): void {
    if (this.roleForm.invalid) { this.roleForm.markAllAsTouched(); return; }
    this.roleOperationnelService.create(this.roleForm.value).subscribe({
      next: () => { this.reloadRoles(); this.showSuccess('Rôle opérationnel créé.'); this.closeRoleModal(); },
      error: (err) => this.showError('Erreur lors de la création.', err),
    });
  }

  openEditRole(role: RoleOperationnel, e?: Event): void {
    e?.stopPropagation();
    this.selectedRole = role;
    this.roleForm.patchValue(role);
    this.roleModal = 'edit';
  }

  submitEditRole(): void {
    if (!this.selectedRole?.id || this.roleForm.invalid) { this.roleForm.markAllAsTouched(); return; }
    this.roleOperationnelService.update(this.selectedRole.id, this.roleForm.value).subscribe({
      next: () => { this.reloadRoles(); this.showSuccess('Rôle modifié.'); this.closeRoleModal(); },
      error: (err) => this.showError('Erreur lors de la modification.', err),
    });
  }

  openDeleteRole(role: RoleOperationnel, e?: Event): void {
    e?.stopPropagation();
    this.selectedRole = role;
    this.roleModal = 'delete';
  }

  confirmDeleteRole(): void {
    if (!this.selectedRole?.id) return;
    this.roleOperationnelService.delete(this.selectedRole.id).subscribe({
      next: () => { this.reloadRoles(); this.showSuccess('Rôle supprimé.'); this.closeRoleModal(); },
      error: (err) => this.showError('Erreur lors de la suppression.', err),
    });
  }

  closeRoleModal(): void { this.roleModal = 'none'; this.selectedRole = null; }

  // ══ Helpers ════════════════════════════════════════════════════
  get filteredInstitutions(): Institution[] {
    const q = this.searchQuery.trim().toLowerCase();
    if (!q) return this.institutions;
    return this.institutions.filter(i => i.nom.toLowerCase().includes(q));
  }

  typeLabel(institution: Institution): string {
    return institution.type_libelle ?? this.types.find(t => t.id === institution.type)?.libelle ?? '—';
  }

  private showSuccess(msg: string): void {
    this.successMessage = msg;
    setTimeout(() => this.successMessage = '', 3000);
  }

  private showError(fallback: string, err?: unknown): void {
    this.errorMessage = this.extractErrorMessage(err) ?? fallback;
    setTimeout(() => this.errorMessage = '', 5000);
  }

  // Affiche le détail exact renvoyé par le backend plutôt qu'un message deviné.
  private extractErrorMessage(err: unknown): string | null {
    const body = (err as any)?.error;
    if (!body) return null;
    if (typeof body === 'string') return body;
    if (typeof body.detail === 'string') return body.detail;
    const messages = Object.values(body)
      .map(v => Array.isArray(v) ? v.join(' ') : v)
      .filter((v): v is string => typeof v === 'string' && v.length > 0);
    return messages.length ? messages.join(' ') : null;
  }

  fmtDate(d?: string): string {
    if (!d) return '—';
    return new Date(d).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
  }
}
