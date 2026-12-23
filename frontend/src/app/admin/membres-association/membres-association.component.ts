import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';
import { switchMap } from 'rxjs/operators';

import { AssociationService } from '../../services/association.service';
import { AuthService } from '../../auth/services/auth.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import { InstitutionService } from '../../services/institution.service';
import { EtendueInterventionComponent } from '../../shared/components/common/etendue-intervention/etendue-intervention.component';
import {
  AnnuaireAssociation, CampagneGrille, CandidatureAssociation, ETAPES_CIRCUIT,
  EtapeCandidature, GrilleDisponibilites, InvitationAssociation, LIBELLES_ROLE_EQUIPE,
  MembreAnnuaire, MembreGrille, Qualification, QualificationMembre,
  QualificationsAVerifier, RoleDansEquipe, StatutMembre,
} from '../../shared/models/association.model';
import { Team, libelleEncadrementEquipe, rangEchelon } from '../../shared/models/team.model';
import { CreneauPointe, TeamService } from '../../services/team.service';
import { CompetenceService } from '../../services/competence.service';
import { CrisisService } from '../../services/crisis.service';
import { Crisis } from '../../shared/models/crisis.model';
import { ContactInstitution, Institution } from '../../shared/models/institution.model';
import { BlocAjoutComponent, ChampInvitation } from '../../shared/components/common/bloc-ajout/bloc-ajout.component';
import { environment } from '../../../environments/environment';

type Onglet = 'membres' | 'etendue' | 'arborescence' | 'candidatures' | 'disponibilites' | 'liens'
  | 'catalogue';
const ONGLETS: Onglet[] = ['membres', 'etendue', 'arborescence', 'candidatures', 'disponibilites', 'liens', 'catalogue'];

/** Un nœud de l'arborescence des équipes. Construit côté client à partir de `equipe_parente` :
 * le serveur sert une liste plate, et la hiérarchie est déjà dans les données. */
export interface NoeudEquipe {
  equipe: Team;
  enfants: NoeudEquipe[];
  /** Pièces en attente de vérification pour les membres de CETTE équipe seulement. */
  aVerifier: number;
  /** Idem, en comptant toutes les équipes en dessous : c'est ce nombre que porte la pastille
   * d'une branche repliée, sinon replier une branche masquerait ce qui attend dedans. */
  aVerifierTotal: number;
  /** Les deux cadres dépliables de l'équipe, calculés une fois par `recalculerLesVues()` et
   * non à chaque appel du gabarit : avec 125 équipes, trier et filtrer dans une expression de
   * template se refait à chaque cycle de détection de changements. */
  cadres: MembreAnnuaire[];
  groupes: GroupePersonnes[];
  /** Combien de personnes de CETTE équipe passent le filtre courant. */
  correspondants: number;
  /** Idem, branche entière : c'est lui qui permet d'ouvrir ce qui correspond à une recherche
   * sans déplier les 125 équipes. */
  correspondantsTotal: number;
}

/** Un bloc de personnes à l'intérieur du second cadre d'une équipe : les cadres d'une
 * sous-équipe, ou les intervenants de l'équipe elle-même. */
export interface GroupePersonnes {
  cle: string;
  libelle: string;
  /** Équipe d'où viennent ces personnes — sert à afficher leur rôle dans LA BONNE équipe. */
  equipeId: string;
  membres: MembreAnnuaire[];
}

export type TriAnnuaire = 'nom' | 'fonction' | 'commune' | 'perimes' | 'silencieux';

/** Code de l'InstitutionType des AASC -- compare en insensible a la casse, comme cote serveur
 * (institution_attachment.CODE_TYPE_AASC) : les lignes de catalogue existent en « AASC »
 * comme en « aasc » selon la facon dont elles ont ete creees. */
const CODE_TYPE_AASC = 'aasc';
/** Les institutions qui gerent des membres comme une association : les AASC, et la reserve
 * communale (RCSC, institution fille de sa mairie) depuis le 23/11/2026, et les associations
 * non agreees (15/12/2026) -- miroir de
 * institution_attachment.TYPES_ASSOCIATIFS. */
const TYPES_ASSOCIATIFS = [CODE_TYPE_AASC, 'rcsc', 'association'];

/**
 * Gestion des membres d'une association agréée de sécurité civile : annuaire, recrutement,
 * qualifications et disponibilités.
 *
 * Quatre onglets plutôt que quatre pages : ce sont quatre vues du même effectif, et un
 * président qui instruit une candidature a besoin de voir dans la foulée ce que la personne
 * apporte et quand elle est libre. Les séparer obligerait à naviguer entre des écrans qui
 * parlent des mêmes gens.
 *
 * Deux partis pris que l'écran rend visibles, parce qu'ils décident de vraies mobilisations :
 *
 * - **une disponibilité a trois valeurs**, pas deux. Un blanc n'est pas un refus : c'est un
 *   silence, et la grille le montre comme tel pour qu'on sache qui relancer. Confondre les deux
 *   fait partir une mobilisation avec un effectif imaginaire ;
 * - **une qualification périmée vaut une qualification absente**, donc elle s'affiche à côté du
 *   nom et pas dans un sous-menu. On ne découvre pas un PSE1 expiré le jour du départ.
 *
 * L'écriture est réservée au bureau (ContactInstitution.membre_bureau) ; le serveur l'impose de
 * son côté, cette page ne fait que ne pas proposer ce qui sera refusé.
 */
import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

import {
  ConservationPiecesComponent,
} from '../../shared/components/common/conservation-pieces/conservation-pieces.component';
import { ConservationPiecesService } from '../../services/conservation-pieces.service';
import {
  PieceConservation, TableConservation,
} from '../../shared/models/conservation-piece.model';
import { ouvrirPiece } from '../../shared/utils/ouvrir-piece';
import { jourLocal } from '../../shared/utils/jour-local';
import { messageErreurServeur } from '../../shared/utils/message-erreur';

@Component({
  selector: 'app-membres-association',
  standalone: true,
  imports: [TelephonePipe, CommonModule, FormsModule, BlocAjoutComponent, EtendueInterventionComponent,
            ConservationPiecesComponent, RouterLink],
  templateUrl: './membres-association.component.html',
  styleUrl: './membres-association.component.scss',
})
export class MembresAssociationComponent implements OnInit {
  onglet: Onglet = 'membres';
  chargement = true;
  erreur = '';
  message = '';

  /** Les institutions dont je suis au bureau. Plusieurs sont possibles — on est au bureau
   * d'une association précise, pas « du bureau » en général. */
  mesInstitutions: Institution[] = [];
  institutionChoisie: string | null = null;

  // ── Les trois gestes d'ajout (BlocAjoutComponent) ──────────────────────────
  // L'import de « personnel communal » sert ici tel quel : il cree des comptes rattaches a
  // l'institution DE L'APPELANT, qui pour un membre du bureau est l'association. Pas besoin
  // d'un second importeur au vocabulaire identique.
  readonly urlExemplePersonnel = `${environment.apiUrl}/imports/personnel-communal/exemple/`;
  readonly urlImportPersonnel = `${environment.apiUrl}/imports/personnel-communal/`;
  readonly urlInvitationContact = `${environment.apiUrl}/contacts-institutions/inviter/`;

  readonly champsInvitationMembre: ChampInvitation[] = [
    { cle: 'email', label: 'Adresse email', type: 'email', requis: true,
      placeholder: 'prenom.nom@exemple.fr' },
    { cle: 'fonction', label: 'Fonction dans l\'association',
      placeholder: 'Equipier, chef d\'equipe, tresorier...' },
    { cle: 'first_name', label: 'Prenom' },
    { cle: 'last_name', label: 'Nom' },
  ];
  /** Un administrateur voit toutes les institutions, pas seulement celles dont il est au
   * bureau — c'est ce que le serveur lui accorde déjà. */
  estAdministrateur = false;

  membres: ContactInstitution[] = [];
  candidatures: CandidatureAssociation[] = [];
  invitations: InvitationAssociation[] = [];
  catalogue: Qualification[] = [];
  qualifications: QualificationMembre[] = [];
  grille: GrilleDisponibilites | null = null;
  joursGrille = 15;
  /** La fenêtre lue : `null` = les jours qui viennent, sinon la période de cette campagne.
   * C'est la seule façon de voir des disponibilités à long terme — elles n'existent que
   * parce qu'une campagne les a demandées. */
  campagneChoisie: string | null = null;
  /** Fiches ouvertes dans la grille, par utilisateur (l'œil après le nom). */
  detailsGrille = new Set<string>();
  /** Les créneaux pointés à la main, par utilisateur : clés « date|CRENEAU ».
   *
   * Reprend le geste du modal de recrutement d'un point opérationnel : on ne prend pas
   * quelqu'un « en général », on le prend sur un créneau. */
  creneauxPointes = new Map<string, Set<string>>();
  /** Affecter à une équipe existante, ou en constituer une neuve avec la sélection. */
  modeAffectation: 'existante' | 'nouvelle' = 'existante';
  nouvelleEquipeNom = '';
  creneauxIgnores: { nom: string; motif: string }[] = [];
  /** Doubles engagements détectés à l'affectation : la même personne attendue par
   * une autre équipe au même créneau. Signalé, jamais bloquant. */
  conflitsPlanning: { nom: string; date: string; creneau: string;
                      motif: string }[] = [];
  derniereNoteCreneaux = '';

  readonly ETAPES = ETAPES_CIRCUIT;
  readonly LIBELLES_STATUT: Record<StatutMembre, string> = {
    ACTIF: 'Actif', CONGE: 'En congé', SORTI: 'Sorti',
  };

  /** Fenêtre d'alerte sur les échéances. Trente jours : assez tôt pour reprogrammer une
   * formation, assez tard pour ne pas noyer l'écran d'avertissements sans objet. */
  readonly JOURS_ALERTE = 30;

  // Saisie d'une nouvelle qualification.
  membreSelectionne: string | null = null;
  nouvelleQualification = { qualification: '', date_obtention: '', date_expiration: '',
                            organisme: '' };
  /** Id du titre en cours de correction, ou null pour une saisie nouvelle. Le même
   * formulaire sert aux deux : corriger une date ne doit pas obliger à supprimer le titre
   * puis à le ressaisir, ce qui ferait perdre sa pièce et sa vérification. */
  qualificationEnCorrection: string | null = null;

  // ── Arborescence des équipes et vérification des justificatifs ──────────────
  equipes: Team[] = [];
  arborescence: NoeudEquipe[] = [];
  /** Ids des équipes DÉPLIÉES. Un ensemble des dépliées et non des repliées : une
   * arborescence de 125 équipes doit s'ouvrir refermée, sinon la page s'ouvre sur un mur. */
  depliees = new Set<string>();
  aVerifier: QualificationsAVerifier = { total: 0, par_membre: {} };
  refusPieceEnCours: { id: string; motif: string } | null = null;

  // ── Annuaire enrichi, recherche, sélection ─────────────────────────────────
  /** L'effectif indexé par utilisateur. Sert les fiches, la recherche et les filtres. */
  annuaire = new Map<string, MembreAnnuaire>();
  /** Faux = le lecteur n'est pas au bureau. L'écran doit alors DIRE qu'il ne voit pas les
   * coordonnées, pas les afficher vides : « — » affirmerait qu'il n'y a pas de téléphone. */
  coordonneesVisibles = false;
  rolesParEquipe: Record<string, Record<string, RoleDansEquipe>> = {};
  readonly LIBELLES_ROLE = LIBELLES_ROLE_EQUIPE;

  recherche = '';
  tri: TriAnnuaire = 'nom';
  filtreRole: '' | RoleDansEquipe = '';
  filtreCompetence = '';
  filtreBureau = false;
  filtreSansDeclaration = false;
  filtreTitresPerimes = false;
  filtreSansRessource = false;

  /** Clés `equipeId:cadres` et `equipeId:niveau` : les deux cadres se replient séparément. */
  cadresDeplies = new Set<string>();
  detailsEquipe = new Set<string>();
  detailsMembre = new Set<string>();

  /** Sélection multiple, par identifiant d'utilisateur. Volontairement transverse à l'arbre :
   * on compose une équipe terrain en piochant dans plusieurs branches. */
  selection = new Set<string>();
  equipeCible: string | null = null;
  missionTitre = '';
  criseCible: string | null = null;
  crises: Crisis[] = [];
  affectationEnCours = false;
  refusAffectation: { nom: string; motif: string }[] = [];

  // Saisie d'un lien d'invitation.
  nouveauLien = { libelle: '', date_expiration: '' };
  refusEnCours: { id: string; motif: string } | null = null;

  /** `?onglet=candidatures` : le lien des notifications de candidature (15/12/2026). */
  private readonly route = inject(ActivatedRoute, { optional: true });
  private readonly competenceService = inject(CompetenceService, { optional: true });

  // ── Organiser les équipes (16/12/2026) ─────────────────────────────────────
  // Créer équipes, sous-équipes et équipes par spécialité, désigner chef et cadres, sans passer
  // par la page Équipes (fermée à un membre du bureau dont le compte est simple).
  formEquipe: {
    id?: string; nom: string; parente: string; competences: string[];
    membres: string[]; chef: string; cadres: string[];
  } | null = null;
  /** Le catalogue des compétences, chargé à la première ouverture d'un formulaire ou d'un détail. */
  specialites: { id: string; nom: string }[] = [];
  private specialitesChargees = false;
  rechercheMembreForm = '';
  ajoutMembre: Record<string, string> = {};

  constructor(
    private associationService: AssociationService,
    private contactService: ContactInstitutionService,
    private institutionService: InstitutionService,
    private authService: AuthService,
    private teamService: TeamService,
    private crisisService: CrisisService,
    private conservationService: ConservationPiecesService,
  ) {}

  /** « Bureau de la coordination » pour un échelon de coordination, « Cadres de l'équipe » pour
   * une équipe de terrain (décision du 21/11/2026). */
  libelleCadres(echelon: string | null | undefined): string {
    return libelleEncadrementEquipe(echelon) === 'Bureau de la coordination' ? 'Bureau de la coordination' : "Cadres de l'équipe";
  }

  ngOnInit(): void {
    const onglet = this.route?.snapshot?.queryParamMap?.get('onglet') as Onglet | null;
    if (onglet && ONGLETS.includes(onglet)) { this.onglet = onglet; }
    this.charger();
    // La liste des catégories vient du serveur, jamais d'une constante recopiée ici : c'est
    // la même table qui décide de détruire le fichier.
    this.conservationService.table().subscribe({
      next: (table) => this.tableConservation = table,
      error: () => undefined,
    });
  }

  private charger(): void {
    this.chargement = true;
    const moi = this.authService.getCurrentUser();
    forkJoin({
      contacts: this.contactService.getAll(),
      institutions: this.institutionService.getAll(),
      catalogue: this.associationService.getCatalogueQualifications(),
    }).subscribe({
      next: ({ contacts, institutions, catalogue }) => {
        this.catalogue = catalogue.filter(q => q.actif);
        const liste = Array.isArray(institutions) ? institutions
          : (institutions as { results?: Institution[] }).results ?? [];
        // Un administrateur accède à toutes : le serveur l'y autorise (voir
        // recrutement_association.peut_instruire) parce qu'il doit pouvoir débloquer une
        // association dont le bureau a perdu ses accès. Ne rien lui proposer ici fermait la
        // page à celui-là même qui en a le droit — constaté en essayant la page le 28/10/2026.
        this.estAdministrateur = moi?.type === 'ADMIN';
        // Deux filtres qui s'appliquent a TOUT LE MONDE, administrateur compris :
        //
        // - `actif` : une institution fusionnee est conservee comme pierre tombale
        //   (actif=False, nom suffixe « [fusionnee dans ...] », voir la commande
        //   fusionner_institutions). La proposer revenait a offrir de gerer les membres d'une
        //   association qui n'existe plus -- constate le 28/10/2026 sur Chateauneuf-du-Faou.
        // - `type_code === aasc` : cette page ne parle que d'associations agreees de securite
        //   civile. Une mairie n'a rien a y faire, et un administrateur n'a pas davantage de
        //   raison de voir des mairies dans un selecteur d'associations.
        const associations = liste.filter(
          i => i.id && i.actif !== false
            && TYPES_ASSOCIATIFS.includes((i.type_code || '').toLowerCase()));

        if (this.estAdministrateur) {
          this.mesInstitutions = associations;
        } else {
          const auBureau = contacts.filter(
            c => c.utilisateur === moi?.id && c.actif && c.membre_bureau);
          const ids = new Set(auBureau.map(c => c.institution));
          this.mesInstitutions = associations.filter(i => ids.has(i.id!));
        }
        this.institutionChoisie = this.mesInstitutions[0]?.id ?? null;
        this.chargement = false;
        if (this.institutionChoisie) { this.chargerInstitution(); }
      },
      error: () => {
        this.erreur = 'Impossible de charger vos associations.';
        this.chargement = false;
      },
    });
  }

  changerInstitution(id: string): void {
    this.institutionChoisie = id || null;
    this.grille = null;
    this.membreSelectionne = null;
    // Une sélection faite dans une association n'a aucun sens dans une autre : la garder
    // ferait proposer d'affecter des gens que l'équipe cible ne peut pas accueillir.
    this.selection.clear();
    this.creneauxPointes.clear();
    this.campagneChoisie = null;
    this.equipeCible = null;
    this.annuaire.clear();
    // Rien de l'association quittée ne reste affiché sous le nom de la nouvelle.
    this.membres = [];
    this.candidatures = [];
    this.invitations = [];
    this.equipes = [];
    this.construireArborescence();
    if (this.institutionChoisie) { this.chargerInstitution(); }
  }

  // Public : appelee depuis le template par le bloc d'ajout (AOT refuse un membre prive).
  chargerInstitution(): void {
    const id = this.institutionChoisie;
    if (!id) { return; }
    // Une réponse qui arrive après un changement d'association est ignorée : sans ce test,
    // l'annuaire de l'association quittée s'affichait sous le nom de la nouvelle, et les
    // modifications visaient ses membres.
    const quittee = () => id !== this.institutionChoisie;
    this.contactService.getForInstitution(id).subscribe({
      next: (membres) => { if (!quittee()) { this.membres = membres; } },
      error: () => { if (!quittee()) { this.erreur = "Impossible de charger l'annuaire des membres."; } },
    });
    this.associationService.getCandidatures(id).subscribe({
      next: (c) => { if (!quittee()) { this.candidatures = c; } },
      error: () => undefined,
    });
    this.associationService.getInvitations().subscribe({
      next: (liens) => { if (!quittee()) { this.invitations = liens.filter(l => l.institution === id); } },
      error: () => undefined,
    });
    this.associationService.getQualificationsMembres().subscribe({
      next: (q) => { this.qualifications = q; this.construireArborescence(); },
      error: () => undefined,
    });
    this.teamService.getAll().subscribe({
      next: (equipes) => {
        if (quittee()) { return; }
        // Les équipes de mission (mobilisations) ne sont pas l'organigramme de l'association.
        this.equipes = equipes.filter(e => e.institution === id && e.actif !== false && !e.mobilisation);
        this.construireArborescence();
      },
      error: () => undefined,
    });
    this.associationService.getAnnuaire(id).subscribe({
      next: (a) => { if (!quittee()) { this.appliquerAnnuaire(a); } },
      // Silencieux : l'arbre reste lisible sans l'annuaire (noms et justificatifs viennent
      // d'ailleurs). Afficher une erreur ferait croire la page cassée alors que l'essentiel
      // est là — mais les fiches, elles, diront qu'elles n'ont rien à montrer.
      error: () => {
        if (quittee()) { return; }
        this.appliquerAnnuaire(
          { institution: id, institution_nom: '', membres: [], coordonnees_visibles: false,
            roles_par_equipe: {} });
      },
    });
    this.chargerAVerifier();
  }

  private appliquerAnnuaire(a: AnnuaireAssociation): void {
    this.annuaire = new Map(a.membres.map(m => [m.utilisateur, m]));
    this.coordonneesVisibles = a.coordonnees_visibles;
    this.rolesParEquipe = a.roles_par_equipe ?? {};
    this.construireArborescence();
  }

  // ══ Arborescence et justificatifs ═════════════════════════════════════════

  /** Le compteur de la pastille. Rechargé après chaque décision : c'est le serveur qui sait ce
   * qui reste à instruire, et un décompte tenu localement finirait par mentir. */
  chargerAVerifier(): void {
    this.associationService.qualificationsAVerifier().subscribe({
      next: (res) => { this.aVerifier = res; this.construireArborescence(); },
      // Silencieux : un compte sans encadrement n'a rien à vérifier, et le serveur peut
      // légitimement refuser. Afficher une erreur ferait croire la page cassée.
      error: () => this.aVerifier = { total: 0, par_membre: {} },
    });
  }

  /** Reconstruit l'arbre depuis la liste plate. Rappelée à chaque arrivée de données plutôt
   * que mémorisée : les trois sources (équipes, qualifications, compteurs) arrivent dans un
   * ordre non garanti. */
  private construireArborescence(): void {
    const noeuds = new Map<string, NoeudEquipe>();
    for (const equipe of this.equipes) {
      if (!equipe.id) { continue; }
      noeuds.set(equipe.id, {
        equipe, enfants: [], aVerifier: 0, aVerifierTotal: 0,
        cadres: [], groupes: [], correspondants: 0, correspondantsTotal: 0,
      });
    }

    const racines: NoeudEquipe[] = [];
    for (const noeud of noeuds.values()) {
      const parent = noeud.equipe.equipe_parente
        ? noeuds.get(noeud.equipe.equipe_parente) : undefined;
      // Une équipe dont le parent n'est pas dans la liste (parent d'une autre institution,
      // ou désactivé) devient racine : sinon elle disparaîtrait de l'écran sans que rien ne
      // le dise.
      if (parent && parent !== noeud) { parent.enfants.push(noeud); } else { racines.push(noeud); }
    }

    const compter = (noeud: NoeudEquipe, vus: Set<string>): number => {
      // Garde-fou : un cycle dans `equipe_parente` ferait tourner la page indéfiniment.
      if (noeud.equipe.id && vus.has(noeud.equipe.id)) { return 0; }
      if (noeud.equipe.id) { vus.add(noeud.equipe.id); }
      noeud.enfants.sort((a, b) =>
        rangEchelon(a.equipe.echelon) - rangEchelon(b.equipe.echelon)
        || a.equipe.name.localeCompare(b.equipe.name, 'fr'));
      noeud.aVerifier = (noeud.equipe.member_ids ?? []).reduce(
        (total, id) => total + (this.aVerifier.par_membre[id]?.length ?? 0), 0);
      noeud.aVerifierTotal = noeud.aVerifier
        + noeud.enfants.reduce((total, enfant) => total + compter(enfant, vus), 0);
      return noeud.aVerifierTotal;
    };
    const vus = new Set<string>();
    racines.forEach(r => compter(r, vus));
    racines.sort((a, b) =>
      rangEchelon(a.equipe.echelon) - rangEchelon(b.equipe.echelon)
      || a.equipe.name.localeCompare(b.equipe.name, 'fr'));
    this.arborescence = racines;
    this.recalculerLesVues();
  }

  // ══ Les deux cadres, la recherche et les filtres ═══════════════════════════

  /** Reconstruit, pour chaque équipe, ses deux cadres et son décompte de correspondances.
   *
   * Fait ici et non dans le gabarit : trier et filtrer dans une expression de template se
   * refait à chaque cycle de détection de changements, et l'arborescence réelle compte 125
   * équipes. Rappelée à chaque changement de filtre, pas davantage. */
  recalculerLesVues(): void {
    const parcourir = (noeud: NoeudEquipe, vus: Set<string>): number => {
      if (noeud.equipe.id && vus.has(noeud.equipe.id)) { return 0; }
      if (noeud.equipe.id) { vus.add(noeud.equipe.id); }
      const equipeId = noeud.equipe.id ?? '';
      const tous = this.personnesDe(noeud);
      const cadres = tous.filter(m => this.roleDans(equipeId, m.utilisateur) !== 'INTERVENANT');
      const intervenants = tous.filter(
        m => this.roleDans(equipeId, m.utilisateur) === 'INTERVENANT');

      noeud.cadres = this.trier(cadres.filter(m => this.retenu(m, equipeId)));

      // Second cadre : « le niveau N-1 ». Pour une équipe de coordination, ce sont les CADRES
      // des équipes rattachées — c'est ainsi qu'on lit une chaîne de commandement. Pour une
      // équipe départementale, qui n'a rien en dessous, ce sont ses propres intervenants. Les
      // deux coexistent quand une équipe a des sous-équipes ET des équipiers en propre : les
      // taire en ferait disparaître de l'écran.
      const groupes: GroupePersonnes[] = [];
      for (const enfant of noeud.enfants) {
        const id = enfant.equipe.id ?? '';
        const membres = this.trier(
          this.personnesDe(enfant)
            .filter(m => this.roleDans(id, m.utilisateur) !== 'INTERVENANT')
            .filter(m => this.retenu(m, id)));
        if (membres.length) {
          groupes.push({ cle: `${equipeId}:${id}`, libelle: enfant.equipe.name,
                         equipeId: id, membres });
        }
      }
      const propres = this.trier(intervenants.filter(m => this.retenu(m, equipeId)));
      if (propres.length) {
        groupes.push({ cle: `${equipeId}:propres`, libelle: 'Intervenants de cette équipe',
                       equipeId, membres: propres });
      }
      noeud.groupes = groupes;

      noeud.correspondants = noeud.cadres.length + propres.length;
      noeud.correspondantsTotal = noeud.correspondants
        + noeud.enfants.reduce((total, enfant) => total + parcourir(enfant, vus), 0);
      return noeud.correspondantsTotal;
    };
    const vus = new Set<string>();
    this.arborescence.forEach(r => parcourir(r, vus));
  }

  /** L'effectif d'une équipe, enrichi par l'annuaire.
   *
   * Une personne absente de l'annuaire reste affichée avec son seul nom : elle est membre de
   * l'équipe sans rattachement actif à l'association (rattachée ailleurs, ou sortie). La
   * masquer ferait mentir l'effectif affiché juste au-dessus. */
  private personnesDe(noeud: NoeudEquipe): MembreAnnuaire[] {
    return (noeud.equipe.members_info ?? []).map(
      info => this.annuaire.get(info.id) ?? this.inconnu(info.id, info.nom));
  }

  private inconnu(id: string, nom: string): MembreAnnuaire {
    return {
      utilisateur: id, contact: '', nom, fonction: '', membre_bureau: false,
      statut: 'ACTIF', competences: [], a_declare: false, a_ressource: false,
      a_fiche: false, fiche_complete: false, titres: 0, titres_verifies: 0,
      titres_perimes: 0,
    };
  }

  /** Combien de personnes dans le second cadre, tous groupes confondus. */
  comptePersonnes(groupes: GroupePersonnes[]): number {
    return groupes.reduce((total, g) => total + g.membres.length, 0);
  }

  roleDans(equipeId: string, utilisateurId: string): RoleDansEquipe {
    return this.rolesParEquipe[equipeId]?.[utilisateurId] ?? 'INTERVENANT';
  }

  libelleRole(role: RoleDansEquipe): string {
    return this.LIBELLES_ROLE[role];
  }

  /** Le filtre, appliqué aux critères ET au texte libre.
   *
   * Le texte cherche dans tout ce que la fiche montre — nom, fonction, rôle, commune, métier,
   * compétences, coordonnées quand on y a droit. Chercher « plongeur » ou « 35 » ou « Rennes »
   * doit trouver, sans avoir à savoir dans quelle colonne l'information se range. */
  private retenu(membre: MembreAnnuaire, equipeId: string): boolean {
    if (this.filtreBureau && !membre.membre_bureau) { return false; }
    if (this.filtreSansDeclaration && membre.a_declare) { return false; }
    if (this.filtreTitresPerimes && !membre.titres_perimes) { return false; }
    if (this.filtreSansRessource && membre.a_ressource) { return false; }
    if (this.filtreRole && this.roleDans(equipeId, membre.utilisateur) !== this.filtreRole) {
      return false;
    }
    if (this.filtreCompetence
        && !membre.competences.some(c => c.id === this.filtreCompetence)) {
      return false;
    }
    const q = this.recherche.trim().toLowerCase();
    if (!q) { return true; }
    const champs = [
      membre.nom, membre.fonction, membre.ville ?? '', membre.metier ?? '',
      membre.email ?? '', membre.telephone ?? '', membre.departement_code ?? '',
      this.libelleRole(this.roleDans(equipeId, membre.utilisateur)),
      ...membre.competences.map(c => c.nom),
    ];
    return champs.some(valeur => (valeur || '').toLowerCase().includes(q));
  }

  private trier(membres: MembreAnnuaire[]): MembreAnnuaire[] {
    const parNom = (a: MembreAnnuaire, b: MembreAnnuaire) =>
      (a.nom || '').localeCompare(b.nom || '', 'fr');
    return [...membres].sort((a, b) => {
      switch (this.tri) {
        case 'fonction':
          return (a.fonction || '').localeCompare(b.fonction || '', 'fr') || parNom(a, b);
        case 'commune':
          return (a.ville || '').localeCompare(b.ville || '', 'fr') || parNom(a, b);
        // Les deux tris « ce qui cloche d'abord » : ce sont eux qu'on ouvre avant une
        // mobilisation, pour savoir qui relancer et qui ne peut pas partir.
        case 'perimes':
          return b.titres_perimes - a.titres_perimes || parNom(a, b);
        case 'silencieux':
          return Number(a.a_declare) - Number(b.a_declare) || parNom(a, b);
        default:
          return parNom(a, b);
      }
    });
  }

  /** Rappelée par tous les contrôles de la barre de recherche. */
  filtresChanges(): void {
    this.recalculerLesVues();
  }

  reinitialiserFiltres(): void {
    this.recherche = '';
    this.tri = 'nom';
    this.filtreRole = '';
    this.filtreCompetence = '';
    this.filtreBureau = false;
    this.filtreSansDeclaration = false;
    this.filtreTitresPerimes = false;
    this.filtreSansRessource = false;
    this.recalculerLesVues();
  }

  get filtreActif(): boolean {
    return !!(this.recherche.trim() || this.filtreRole || this.filtreCompetence
      || this.filtreBureau || this.filtreSansDeclaration || this.filtreTitresPerimes
      || this.filtreSansRessource);
  }

  get nombreCorrespondants(): number {
    return this.arborescence.reduce((t, n) => t + n.correspondantsTotal, 0);
  }

  /** Le catalogue des compétences réellement portées par l'effectif, pour la liste
   * déroulante. Pris sur les membres et non sur le catalogue général : proposer un filtre
   * « Plongée » dans une association qui n'a aucun plongeur ne rend que du vide. */
  get competencesDeLEffectif(): { id: string; nom: string }[] {
    const vues = new Map<string, string>();
    this.annuaire.forEach(m => m.competences.forEach(c => vues.set(c.id, c.nom)));
    return [...vues.entries()].map(([id, nom]) => ({ id, nom }))
      .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
  }

  /** Déplie tout ce qui mène à une personne retenue par le filtre, et rien d'autre. */
  ouvrirCeQuiCorrespond(): void {
    const ouvrir = (noeud: NoeudEquipe): void => {
      if (noeud.correspondantsTotal > 0 && noeud.equipe.id) {
        this.depliees.add(noeud.equipe.id);
        this.cadresDeplies.add(`${noeud.equipe.id}:cadres`);
        this.cadresDeplies.add(`${noeud.equipe.id}:niveau`);
      }
      noeud.enfants.forEach(ouvrir);
    };
    this.arborescence.forEach(ouvrir);
  }

  // ══ Dépliage des cadres et des fiches ══════════════════════════════════════

  basculerCadre(cle: string): void {
    if (this.cadresDeplies.has(cle)) { this.cadresDeplies.delete(cle); }
    else { this.cadresDeplies.add(cle); }
  }

  cadreOuvert(cle: string): boolean {
    return this.cadresDeplies.has(cle);
  }

  // ── Organiser les équipes ──────────────────────────────────────────────────

  /** Au bureau de l'association affichée : lui seul crée une équipe à la racine. */
  get estBureau(): boolean {
    return !!this.institutionChoisie && this.mesInstitutions.some(i => i.id === this.institutionChoisie);
  }

  private chargerSpecialites(): void {
    if (this.specialitesChargees || !this.competenceService) { return; }
    this.specialitesChargees = true;
    this.competenceService.getAll().subscribe({
      next: (liste) => this.specialites = (liste ?? [])
        .filter(c => c.active !== false)
        .map(c => ({ id: c.id, nom: c.nom }))
        .sort((a, b) => a.nom.localeCompare(b.nom, 'fr')),
      error: () => { this.specialitesChargees = false; },
    });
  }

  nomsSpecialites(equipe: Team): string {
    const ids = equipe.competence_ids ?? [];
    return ids.map(id => this.specialites.find(c => c.id === id)?.nom).filter(Boolean).join(', ');
  }

  /** Les membres actifs de l'association, pour composer une équipe. */
  get effectif(): MembreAnnuaire[] {
    return [...this.annuaire.values()]
      .filter(m => m.statut !== 'SORTI')
      .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
  }

  get effectifFiltre(): MembreAnnuaire[] {
    const q = this.rechercheMembreForm.trim().toLowerCase();
    return q ? this.effectif.filter(m => m.nom.toLowerCase().includes(q)) : this.effectif;
  }

  /** Équipes sous lesquelles on peut en ranger une (pas elle-même ni ses descendantes). */
  parentesPossibles(id?: string): Team[] {
    const exclues = new Set<string>();
    if (id) {
      exclues.add(id);
      let ajout = true;
      while (ajout) {
        ajout = false;
        for (const e of this.equipes) {
          if (e.id && e.equipe_parente && exclues.has(e.equipe_parente) && !exclues.has(e.id)) {
            exclues.add(e.id); ajout = true;
          }
        }
      }
    }
    return this.equipes.filter(e => e.id && !exclues.has(e.id) && e.peut_administrer !== false)
      .sort((a, b) => a.name.localeCompare(b.name, 'fr'));
  }

  nouvelleEquipe(parente: string = ''): void {
    this.chargerSpecialites();
    this.rechercheMembreForm = '';
    this.formEquipe = { nom: '', parente, competences: [], membres: [], chef: '', cadres: [] };
    setTimeout(() => document.getElementById('form-equipe')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }));
  }

  modifierEquipe(equipe: Team): void {
    this.chargerSpecialites();
    this.formEquipe = {
      id: equipe.id, nom: equipe.name, parente: equipe.equipe_parente ?? '',
      competences: [...(equipe.competence_ids ?? [])], membres: [], chef: equipe.leader ?? '', cadres: [],
    };
    // Le formulaire est en haut de la liste : on y emmène, sinon sur téléphone rien ne bouge à l'écran.
    setTimeout(() => document.getElementById('form-equipe')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }));
  }

  /** Désactiver (réversible côté serveur) : l'équipe disparaît des listes, son historique reste. */
  archiverEquipe(equipe: Team): void {
    if (!equipe.id || !confirm(`Désactiver l'équipe « ${equipe.name} » ? Ses membres restent dans l'association.`)) { return; }
    this.teamService.delete(equipe.id).subscribe({
      next: () => { this.message = `Équipe « ${equipe.name} » désactivée.`; this.erreur = ''; this.chargerInstitution(); },
      error: (err: { error?: { error?: string; detail?: string } }) =>
        this.erreur = err?.error?.error || err?.error?.detail || 'Cette équipe n’a pas pu être désactivée.',
    });
  }

  basculerDans(liste: string[], id: string): void {
    const i = liste.indexOf(id);
    if (i >= 0) { liste.splice(i, 1); } else { liste.push(id); }
  }

  basculerMembreForm(id: string): void {
    const f = this.formEquipe;
    if (!f) { return; }
    this.basculerDans(f.membres, id);
    if (!f.membres.includes(id)) {
      f.cadres = f.cadres.filter(c => c !== id);
      if (f.chef === id) { f.chef = ''; }
    }
  }

  enregistrerEquipe(): void {
    const f = this.formEquipe;
    if (!f || !f.nom.trim() || !this.institutionChoisie) { return; }
    const fin = (texte: string) => {
      this.formEquipe = null;
      this.message = texte;
      this.erreur = '';
      this.chargerInstitution();
    };
    const echec = (err: { error?: { error?: string } }) => {
      this.erreur = err?.error?.error || "L'enregistrement de l'équipe a échoué.";
    };
    if (f.id) {
      this.teamService.modifierStructure(f.id, {
        nom: f.nom.trim(), equipe_parente: f.parente || null, competences: f.competences,
      }).subscribe({ next: t => fin(`Équipe « ${t.name} » modifiée.`), error: echec });
      return;
    }
    this.teamService.creerEquipe({
      institution: this.institutionChoisie, nom: f.nom.trim(), equipe_parente: f.parente || null,
      competences: f.competences, membres: f.membres, chef: f.chef || null, cadres: f.cadres,
    }).subscribe({
      next: r => fin(`Équipe « ${r.team.name} » créée`
        + (r.ajoutes ? ` avec ${r.ajoutes} membre(s)` : '')
        + (r.refuses?.length ? `, ${r.refuses.length} personne(s) écartée(s) : `
          + r.refuses.map(x => `${this.annuaire.get(x.utilisateur)?.nom ?? x.utilisateur} (${x.motif})`).join(', ') : '')
        + '.'),
      error: echec,
    });
  }

  estCadre(equipe: Team, id: string): boolean {
    return (equipe.membres_encadrement ?? []).includes(id);
  }

  /** Valide (ou retire) une personne comme cadre de l'équipe : effet immédiat. */
  basculerEncadrement(equipe: Team, id: string): void {
    if (!equipe.id) { return; }
    const actuels = equipe.membres_encadrement ?? [];
    const liste = actuels.includes(id) ? actuels.filter(x => x !== id) : [...actuels, id];
    const nom = this.annuaire.get(id)?.nom ?? 'Cette personne';
    this.teamService.definirEncadrement(equipe.id, liste).subscribe({
      next: t => {
        this.remplacerEquipe(t);
        this.message = liste.includes(id) ? `${nom} est cadre de « ${t.name} ».` : `${nom} n'est plus cadre de « ${t.name} ».`;
        this.erreur = '';
      },
      error: err => this.erreur = err?.error?.error || "Le changement d'encadrement a échoué.",
    });
  }

  designerChef(equipe: Team, id: string | null): void {
    if (!equipe.id) { return; }
    this.teamService.modifierStructure(equipe.id, { chef: id }).subscribe({
      next: t => {
        this.remplacerEquipe(t);
        this.message = id ? `${this.annuaire.get(id)?.nom ?? 'Cette personne'} est chef de « ${t.name} ».` : `« ${t.name} » n'a plus de chef désigné.`;
        this.erreur = '';
      },
      error: err => this.erreur = err?.error?.error || 'La désignation du chef a échoué.',
    });
  }

  retirerDeLEquipe(equipe: Team, id: string): void {
    const nom = this.annuaire.get(id)?.nom ?? 'cette personne';
    if (!equipe.id || !confirm(`Retirer ${nom} de « ${equipe.name} » ?`)) { return; }
    this.teamService.retirerMembres(equipe.id, [id]).subscribe({
      next: t => { this.remplacerEquipe(t); this.message = `${nom} a quitté « ${t.name} ».`; this.erreur = ''; },
      error: err => this.erreur = err?.error?.error || 'Le retrait a échoué.',
    });
  }

  ajouterALEquipe(equipe: Team): void {
    const id = equipe.id ? this.ajoutMembre[equipe.id] : '';
    if (!equipe.id || !id) { return; }
    this.teamService.ajouterMembres(equipe.id, [id]).subscribe({
      next: res => {
        this.ajoutMembre[equipe.id!] = '';
        if (res.refuses?.length) {
          this.erreur = res.refuses.map(r => r.motif).join(' ');
        } else {
          this.message = `${this.annuaire.get(id)?.nom ?? 'La personne'} a rejoint « ${equipe.name} ».`;
          this.erreur = '';
        }
        this.chargerInstitution();
      },
      error: err => this.erreur = err?.error?.error || "L'ajout a échoué.",
    });
  }

  /** Les membres de l'association qui ne sont pas encore dans l'équipe. */
  horsEquipe(equipe: Team): MembreAnnuaire[] {
    const dedans = new Set(equipe.member_ids ?? []);
    return this.effectif.filter(m => !dedans.has(m.utilisateur));
  }

  private remplacerEquipe(t: Team): void {
    this.equipes = this.equipes.map(e => e.id === t.id ? t : e);
    this.construireArborescence();
  }

  basculerDetailEquipe(noeud: NoeudEquipe): void {
    this.chargerSpecialites();
    const id = noeud.equipe.id;
    if (!id) { return; }
    if (this.detailsEquipe.has(id)) { this.detailsEquipe.delete(id); }
    else { this.detailsEquipe.add(id); }
  }

  detailEquipeOuvert(noeud: NoeudEquipe): boolean {
    return !!noeud.equipe.id && this.detailsEquipe.has(noeud.equipe.id);
  }

  /** La fiche d'une personne s'ouvre PAR ÉQUIPE : la même personne peut figurer dans deux
   * cadres (cadre ici, intervenant là), et une clé par personne ouvrirait les deux. */
  basculerDetailMembre(equipeId: string, utilisateurId: string): void {
    const cle = `${equipeId}:${utilisateurId}`;
    if (this.detailsMembre.has(cle)) { this.detailsMembre.delete(cle); }
    else { this.detailsMembre.add(cle); }
  }

  detailMembreOuvert(equipeId: string, utilisateurId: string): boolean {
    return this.detailsMembre.has(`${equipeId}:${utilisateurId}`);
  }

  // ══ Sélection multiple et affectation terrain ══════════════════════════════

  basculerSelection(utilisateurId: string): void {
    if (this.selection.has(utilisateurId)) {
      this.selection.delete(utilisateurId);
      // Retirer quelqu'un retire ses créneaux : les garder enverrait au serveur des gardes
      // pointées pour une personne absente de l'affectation.
      this.creneauxPointes.delete(utilisateurId);
    } else { this.selection.add(utilisateurId); }
    if (this.selection.size && !this.crises.length) { this.chargerCrises(); }
  }

  estSelectionne(utilisateurId: string): boolean {
    return this.selection.has(utilisateurId);
  }

  /** Coche (ou décoche) tout un cadre d'un geste : c'est l'intérêt d'une sélection en masse. */
  basculerGroupe(membres: MembreAnnuaire[]): void {
    const tous = membres.every(m => this.selection.has(m.utilisateur));
    membres.forEach(m => tous ? this.selection.delete(m.utilisateur)
                              : this.selection.add(m.utilisateur));
    if (this.selection.size && !this.crises.length) { this.chargerCrises(); }
  }

  groupeEntierSelectionne(membres: MembreAnnuaire[]): boolean {
    return membres.length > 0 && membres.every(m => this.selection.has(m.utilisateur));
  }

  viderSelection(): void {
    this.selection.clear();
    this.creneauxPointes.clear();
    this.refusAffectation = [];
    this.creneauxIgnores = [];
    this.conflitsPlanning = [];
    this.derniereNoteCreneaux = '';
  }

  get nomsSelectionnes(): string[] {
    return [...this.selection]
      .map(id => this.annuaire.get(id)?.nom ?? id)
      .sort((a, b) => a.localeCompare(b, 'fr'));
  }

  /** Les équipes où l'on peut affecter : celles de l'association. Les opérationnelles (sans
   * échelon) d'abord — ce sont les équipes d'intervention terrain, et c'est ce qu'on cherche
   * ici ; les équipes de coordination restent proposées, parce qu'on y nomme aussi des gens. */
  get equipesAffectables(): Team[] {
    return [...this.equipes]
      .filter(e => e.peut_gerer !== false)
      .sort((a, b) =>
        Number(!!a.echelon) - Number(!!b.echelon)
        || a.name.localeCompare(b.name, 'fr'));
  }

  private chargerCrises(): void {
    this.crisisService.getAll().subscribe({
      next: (liste) => this.crises = (liste ?? []).filter(c => c.is_open !== false),
      error: () => this.crises = [],
    });
  }

  /** Peut-on lancer l'affectation ? Les deux modes n'exigent pas la même chose : une équipe
   * existante demande qu'on la choisisse, une équipe neuve qu'on la nomme. */
  get affectationPossible(): boolean {
    if (!this.selection.size || this.affectationEnCours) { return false; }
    return this.modeAffectation === 'nouvelle'
      ? !!this.nouvelleEquipeNom.trim()
      : !!this.equipeCible;
  }

  affecter(): void {
    if (!this.affectationPossible) { return; }
    this.affectationEnCours = true;
    this.refusAffectation = [];
    this.creneauxIgnores = [];
    this.conflitsPlanning = [];

    const options = {
      missionTitre: this.missionTitre.trim() || undefined,
      criseId: this.criseCible || undefined,
      // La campagne n'est transmise que si la grille est ouverte dessus : c'est elle qui
      // donne un sens aux créneaux pointés, en les versant dans ses tours de garde.
      campagneId: this.campagneChoisie || undefined,
      creneaux: this.creneauxPourEnvoi(),
    };
    const neuve = this.modeAffectation === 'nouvelle';
    const nomNeuve = this.nouvelleEquipeNom.trim();
    const equipeId = this.equipeCible;
    const appel = neuve
      ? this.teamService.creerAvecMembres(
          this.institutionChoisie!, nomNeuve, [...this.selection], options)
      : this.teamService.ajouterMembres(equipeId!, [...this.selection], options);

    appel.subscribe({
      next: (res) => {
        this.affectationEnCours = false;
        const nom = neuve
          ? nomNeuve
          : (this.equipes.find(e => e.id === equipeId)?.name ?? "l'équipe");
        // Les refus sont NOMMÉS, jamais fondus dans un « c'est fait » : une affectation
        // partielle présentée comme un succès fait partir une équipe incomplète.
        this.refusAffectation = (res.refuses ?? []).map(r => ({
          nom: this.annuaire.get(r.utilisateur)?.nom ?? r.utilisateur, motif: r.motif,
        }));
        this.creneauxIgnores = (res.creneaux_ignores ?? []).map(c => ({
          nom: c.utilisateur ? (this.annuaire.get(c.utilisateur)?.nom ?? c.utilisateur) : '',
          motif: c.date ? `${c.date} ${c.creneau} — ${c.motif}` : c.motif,
        }));
        this.derniereNoteCreneaux = this.noteSurLesCreneaux(
          res.creneaux_pointes ?? 0, res.creneaux_enregistres ?? 0,
          res.creneaux_planning ?? 0);
        // Deux équipes qui attendent la même personne au même moment : nommé, jamais tu.
        this.conflitsPlanning = res.conflits_planning ?? [];
        this.message = (neuve
            ? `Équipe « ${nom} » constituée avec ${res.ajoutes} personne(s)`
            : `${res.ajoutes} personne(s) affectée(s) à « ${nom} »`)
          + (res.deja_presents ? `, ${res.deja_presents} y étaient déjà` : '')
          + (this.missionTitre.trim() ? `, mission « ${this.missionTitre.trim()} »` : '')
          + '.';
        this.erreur = '';
        this.selection.clear();
        this.creneauxPointes.clear();
        this.missionTitre = '';
        this.criseCible = null;
        this.nouvelleEquipeNom = '';
        // L'équipe a changé : recharger pour que l'arbre montre les nouveaux arrivants.
        this.chargerInstitution();
        if (this.onglet === 'disponibilites') { this.chargerGrille(); }
      },
      error: (err) => {
        this.affectationEnCours = false;
        this.refusAffectation = (err?.error?.refuses ?? []).map(
          (r: { utilisateur: string; motif: string }) => ({
            nom: this.annuaire.get(r.utilisateur)?.nom ?? r.utilisateur, motif: r.motif,
          }));
        this.erreur = err?.error?.error || "L'affectation a échoué.";
      },
    });
  }

  /** Ce que sont devenus les créneaux pointés — dit, jamais tu.
   *
   * Rien dans le modèle ne stocke « cette équipe tient le soir du 14 » : seuls les tours de
   * garde d'une campagne le savent, et leur maille est la rotation, pas le jour. Laisser
   * croire à un planning qui n'existe pas serait la pire des trois issues possibles. */
  private noteSurLesCreneaux(pointes: number, enregistres: number,
                             planning: number): string {
    if (!pointes) { return ''; }
    const base = `${pointes} créneau(x) pointé(s), ${planning} posé(s) au planning de `
      + `l'équipe.`;
    if (!this.campagneChoisie) { return base; }
    if (!enregistres) {
      return `${base} Aucun tour de garde n'a été confirmé : cette campagne n'en a pas, ou `
        + `les dates tombent en dehors.`;
    }
    const note = `${base} ${enregistres} tour(s) de garde confirmé(s).`;
    return pointes === enregistres ? note
      : `${note} La maille d'un tour de garde est la rotation, pas le jour : plusieurs jours `
        + `d'une même rotation ne font qu'une affectation.`;
  }

  basculer(noeud: NoeudEquipe): void {
    const id = noeud.equipe.id;
    if (!id) { return; }
    if (this.depliees.has(id)) { this.depliees.delete(id); } else { this.depliees.add(id); }
  }

  estDepliee(noeud: NoeudEquipe): boolean {
    return !!noeud.equipe.id && this.depliees.has(noeud.equipe.id);
  }

  /** Déplie tout ce qui mène à une pièce en attente, et rien d'autre : c'est le geste que
   * cherche le manager en arrivant sur l'onglet avec une pastille.
   *
   * Ouvre aussi les deux cadres et la fiche des personnes concernées : depuis que les
   * justificatifs vivent dans la fiche d'une personne, déplier la seule branche laissait
   * encore trois clics entre la pastille et la pièce. */
  deplierCeQuiAttend(): void {
    const ouvrir = (noeud: NoeudEquipe): void => {
      const id = noeud.equipe.id;
      if (noeud.aVerifierTotal > 0 && id) {
        this.depliees.add(id);
        this.cadresDeplies.add(`${id}:cadres`);
        this.cadresDeplies.add(`${id}:niveau`);
        for (const membre of noeud.equipe.members_info ?? []) {
          if (this.nombreAVerifierPour(membre.id)) {
            this.detailsMembre.add(`${id}:${membre.id}`);
          }
        }
      }
      noeud.enfants.forEach(ouvrir);
    };
    this.arborescence.forEach(ouvrir);
  }

  toutReplier(): void {
    this.depliees.clear();
    this.cadresDeplies.clear();
    this.detailsEquipe.clear();
    this.detailsMembre.clear();
  }

  /** La ligne d'annuaire d'une personne, ou `undefined` si elle n'y est pas (membre d'équipe
   * sans rattachement actif à l'association). La fiche le dit alors plutôt que d'afficher des
   * champs vides. */
  ficheDe(utilisateurId: string): MembreAnnuaire | undefined {
    return this.annuaire.get(utilisateurId);
  }

  nombreAVerifierPour(utilisateurId: string): number {
    return this.aVerifier.par_membre[utilisateurId]?.length ?? 0;
  }

  /** Les pièces d'un membre que l'appelant a le droit de voir. La liste vient du serveur, déjà
   * filtrée par la visibilité (core/visibilite_membres.py) : ce filtre-ci n'est qu'un
   * regroupement d'affichage. */
  piecesDe(utilisateurId: string): QualificationMembre[] {
    return this.qualifications.filter(q => q.utilisateur === utilisateurId);
  }

  /** Ouvre le justificatif dans un onglet. Passe par un blob : la route exige l'en-tête
   * d'authentification posé par l'intercepteur, qu'un `<a href>` n'enverrait pas. Chaque
   * consultation est journalisée côté serveur — savoir qui a regardé le diplôme de quelqu'un
   * fait partie de la protection. */
  voirPiece(q: QualificationMembre): void {
    this.associationService.telechargerJustificatif(q.id).subscribe({
      next: (blob) => { ouvrirPiece(blob, 'justificatif'); },
      error: (err) => this.erreur = err?.error?.error
        || "Impossible d'ouvrir cette pièce.",
    });
  }

  verifierPiece(q: QualificationMembre): void {
    this.associationService.verifierQualification(q.id).subscribe({
      next: (maj) => {
        this.qualifications = this.qualifications.map(x => (x.id === maj.id ? maj : x));
        this.message = 'Pièce vérifiée.';
        this.erreur = '';
        this.chargerAVerifier();
      },
      error: (err) => this.erreur = err?.error?.error || 'Impossible de vérifier cette pièce.',
    });
  }

  ouvrirRefusPiece(q: QualificationMembre): void {
    this.refusPieceEnCours = { id: q.id, motif: '' };
  }

  confirmerRefusPiece(): void {
    if (!this.refusPieceEnCours?.motif.trim()) { return; }
    const { id, motif } = this.refusPieceEnCours;
    this.refusPieceEnCours = null;
    this.associationService.refuserQualification(id, motif.trim()).subscribe({
      next: (maj) => {
        this.qualifications = this.qualifications.map(x => (x.id === maj.id ? maj : x));
        this.message = 'Pièce refusée : le membre voit le motif et peut en redéposer une.';
        this.erreur = '';
        this.chargerAVerifier();
      },
      error: (err) => this.erreur = err?.error?.error || 'Impossible de refuser cette pièce.',
    });
  }

  classeStatutPiece(q: QualificationMembre): string {
    return q.statut.toLowerCase();
  }

  // ══ Requalifier une pièce mal rangée ══════════════════════════════════════
  //
  // « Si le bénévole se plante et met permis dans diplôme, le management doit pouvoir
  // modifier cela » (13/11/2026). Ce n'est pas cosmétique : le titre décide du régime de
  // conservation, donc du sort du fichier. Corriger AVANT de valider est la seule façon
  // d'appliquer la bonne règle — d'où la correction posée là où la décision se prend, et
  // non dans un écran d'édition séparé.

  requalificationEnCours: { id: string; qualification: string } | null = null;

  ouvrirRequalification(q: QualificationMembre): void {
    this.requalificationEnCours = { id: q.id, qualification: q.qualification };
  }

  annulerRequalification(): void {
    this.requalificationEnCours = null;
  }

  confirmerRequalification(): void {
    const demande = this.requalificationEnCours;
    if (!demande?.qualification) { return; }
    this.associationService.requalifierPiece(demande.id, demande.qualification).subscribe({
      next: (maj) => {
        this.requalificationEnCours = null;
        this.qualifications = this.qualifications.map(x => (x.id === maj.id ? maj : x));
        this.message = 'Pièce requalifiée. Elle est à instruire sous son nouveau titre, et '
          + 'c\'est la règle de conservation de CE titre qui s\'appliquera.';
        this.erreur = '';
        this.chargerAVerifier();
      },
      error: (err) => this.erreur = err?.error?.error
        || 'Impossible de requalifier cette pièce.',
    });
  }

  // ══ Catalogue des titres ══════════════════════════════════════════════════

  /** Les catégories de conservation proposées, servies par le serveur. On ne les code pas
   * ici : c'est la même table qui décide de détruire le fichier. */
  get categoriesProposables(): PieceConservation[] {
    return (this.tableConservation?.pieces ?? []).filter(p => p.deposable);
  }

  tableConservation: TableConservation | null = null;

  categorieDe(titre: Qualification): string {
    return titre.categorie_piece || '';
  }

  changerCategorie(titre: Qualification, categorie: string): void {
    if (!categorie || categorie === titre.categorie_piece) { return; }
    this.associationService.definirCategoriePiece(titre.id, categorie).subscribe({
      next: (maj) => {
        this.catalogue = this.catalogue.map(t => (t.id === maj.id ? maj : t));
        this.message = `« ${maj.nom} » : ${maj.conservation?.duree ?? 'règle mise à jour'}.`;
        this.erreur = '';
      },
      error: (err) => this.erreur = err?.error?.categorie_piece?.[0]
        || err?.error?.error || 'Impossible de changer cette catégorie.',
    });
  }

  /** Les titres que `titre` vaut aussi, par leur nom. */
  inclusDans(titre: Qualification): Qualification[] {
    return (titre.inclut ?? []).map(id => this.catalogue.find(t => t.id === id))
      .filter((t): t is Qualification => !!t);
  }

  /** Ce qu'on peut encore ajouter : ni lui-même, ni ce qu'il vaut déjà. */
  inclusionsPossibles(titre: Qualification): Qualification[] {
    const deja = new Set(titre.inclut ?? []);
    return this.catalogue.filter(t => t.id !== titre.id && !deja.has(t.id));
  }

  changerInclusion(titre: Qualification, autre: string, ajouter: boolean): void {
    if (!autre) { return; }
    const actuels = new Set(titre.inclut ?? []);
    if (ajouter) { actuels.add(autre); } else { actuels.delete(autre); }
    this.associationService.definirInclusions(titre.id, [...actuels]).subscribe({
      next: (maj) => {
        this.catalogue = this.catalogue.map(t => (t.id === maj.id ? maj : t));
        const nom = this.catalogue.find(t => t.id === autre)?.nom ?? '';
        this.message = ajouter ? `« ${maj.nom} » vaut désormais aussi « ${nom} ».`
                               : `« ${maj.nom} » ne vaut plus « ${nom} ».`;
        this.erreur = '';
      },
      error: (err) => this.erreur = err?.error?.inclut?.[0] || err?.error?.error
        || err?.error?.detail || 'Impossible de modifier ce titre.',
    });
  }

  /** Les titres dont la catégorie n'a jamais été réglée restent sur le défaut prudent
   * (conservation). Les nommer est le seul moyen que quelqu'un s'en occupe : sinon un permis
   * reste conservé cinq ans sans que personne ne s'en aperçoive. */
  get titresARegler(): Qualification[] {
    return this.catalogue.filter(t => !t.categorie_piece
      || t.categorie_piece === 'SECOURISME');
  }

  // ══ Annuaire ══════════════════════════════════════════════════════════════

  /** Les sortis en dernier, puis par nom : un ancien membre reste consultable mais ne doit pas
   * occuper le haut de l'annuaire. */
  get membresTries(): ContactInstitution[] {
    const rang = (c: ContactInstitution) => c.statut === 'SORTI' ? 2
      : c.statut === 'CONGE' ? 1 : 0;
    return [...this.membres].sort((a, b) =>
      rang(a) - rang(b)
      || (a.utilisateur_nom ?? '').localeCompare(b.utilisateur_nom ?? '', 'fr'));
  }

  get compteActifs(): number {
    return this.membres.filter(m => m.statut !== 'SORTI' && m.statut !== 'CONGE').length;
  }

  get compteBureau(): number {
    return this.membres.filter(m => m.membre_bureau).length;
  }

  libelleStatut(statut?: StatutMembre): string {
    return statut ? this.LIBELLES_STATUT[statut] : '—';
  }

  /** Jours restants avant une échéance, négatif si dépassée, null si aucune date.
   *
   * Calculé sur la date du navigateur, et c'est assumé ici : ce n'est qu'un affichage. Les
   * décisions (titre périmé ou non) viennent du serveur, qui ne dépend pas de l'horloge du
   * poste — voir QualificationMembre.expiree. */
  joursRestants(date?: string | null): number | null {
    if (!date) { return null; }
    const cible = new Date(date + 'T00:00:00');
    const aujourdhui = new Date();
    aujourdhui.setHours(0, 0, 0, 0);
    return Math.round((cible.getTime() - aujourdhui.getTime()) / 86400000);
  }

  /** '' (rien à signaler), 'bientot' ou 'depasse' — sert les classes CSS et le tri visuel. */
  etatEcheance(date?: string | null): '' | 'bientot' | 'depasse' {
    const jours = this.joursRestants(date);
    if (jours === null) { return ''; }
    if (jours < 0) { return 'depasse'; }
    return jours <= this.JOURS_ALERTE ? 'bientot' : '';
  }

  /** `champ` est la liste déroulante, quand le geste vient de l'écran : elle est remise sur le
   * statut enregistré si la personne renonce ou si le serveur refuse. */
  changerStatut(membre: ContactInstitution, statut: StatutMembre, champ?: HTMLSelectElement): void {
    if (!membre.id || membre.statut === statut) { return; }
    const remettre = () => { if (champ) { champ.value = membre.statut ?? 'ACTIF'; } };
    // « Sorti » retire les accès aussitôt : un coup de molette sur la liste ne doit pas suffire.
    if (statut === 'SORTI' && !confirm(
        `Sortir ${membre.utilisateur_nom || 'ce membre'} de l'association ?\n`
        + 'Son rattachement est désactivé et ses accès sont retirés tout de suite.')) {
      remettre();
      return;
    }
    this.enregistrerMembre(membre, { statut }, remettre);
  }

  basculerBureau(membre: ContactInstitution): void {
    const nom = membre.utilisateur_nom || 'ce membre';
    // Le bureau écrit sur toute l'association et voit les coordonnées : jamais d'un seul clic.
    const question = membre.membre_bureau
      ? `Retirer ${nom} du bureau ?\nIl ou elle ne pourra plus gérer les membres ni voir leurs coordonnées.`
      : `Faire entrer ${nom} au bureau ?\nIl ou elle pourra gérer les membres, instruire les candidatures et voir les coordonnées.`;
    if (!confirm(question)) { return; }
    this.enregistrerMembre(membre, { membre_bureau: !membre.membre_bureau });
  }

  /** Appelé quand on quitte le champ (et non à chaque frappe : chaque caractère partait au
   * serveur, et les réponses, revenues dans le désordre, réécrivaient la saisie en cours). */
  enregistrerChamp(membre: ContactInstitution, champ: keyof ContactInstitution,
                   valeur: unknown): void {
    if ((membre[champ] ?? '') === (valeur ?? '')) { return; }
    this.enregistrerMembre(membre, { [champ]: valeur } as Partial<ContactInstitution>);
  }

  private enregistrerMembre(membre: ContactInstitution,
                            modif: Partial<ContactInstitution>,
                            surEchec?: () => void): void {
    if (!membre.id) { return; }
    const id = membre.id;
    // Le serveur attend la ligne entière. On la relit juste avant d'y poser le seul champ
    // modifié : renvoyer la ligne telle que cette page l'avait lue à son ouverture remettait
    // au bureau quelqu'un qu'un collègue venait d'en retirer.
    this.contactService.getForInstitution(membre.institution).pipe(
      switchMap((lignes) => {
        const fraiche = lignes.find(m => m.id === id) ?? membre;
        const corps: Partial<ContactInstitution> = { ...fraiche, ...modif };
        // Revenir de « Sorti » rend le rattachement : sinon la ligne affichait « Actif » pour
        // quelqu'un qui n'avait toujours plus accès à son association.
        if (modif.statut && modif.statut !== 'SORTI' && fraiche.statut === 'SORTI') {
          corps.actif = true;
        }
        return this.contactService.update(id, corps);
      }),
    ).subscribe({
      next: (maj) => {
        this.membres = this.membres.map(m => (m.id === maj.id ? maj : m));
        // Un membre sorti perd ses accès (règle tenue au modèle) : le dire, sinon le bureau
        // croit n'avoir changé qu'une étiquette.
        this.message = modif.statut === 'SORTI'
          ? 'Membre sorti : son rattachement est désactivé et ses accès retirés.'
          : 'Enregistré.';
        this.erreur = '';
      },
      error: (err) => {
        surEchec?.();
        this.erreur = messageErreurServeur(err, "Impossible d'enregistrer cette modification.");
      },
    });
  }

  // ══ Qualifications ════════════════════════════════════════════════════════

  qualificationsDe(utilisateurId: string): QualificationMembre[] {
    return this.qualifications.filter(q => q.utilisateur === utilisateurId);
  }

  nomQualification(id: string): string {
    return this.catalogue.find(q => q.id === id)?.nom ?? id;
  }

  ouvrirSaisie(membre: ContactInstitution): void {
    // Un clic sur « + » pendant une correction repart sur une saisie nouvelle, il ne referme
    // pas le formulaire.
    const refermer = this.membreSelectionne === membre.utilisateur
      && !this.qualificationEnCorrection;
    this.membreSelectionne = refermer ? null : membre.utilisateur;
    this.qualificationEnCorrection = null;
    this.nouvelleQualification = { qualification: '', date_obtention: '',
                                   date_expiration: '', organisme: '' };
  }

  /** Ouvre le formulaire de saisie sur un titre existant, pour en corriger les dates ou
   * l'organisme. Le titre lui-même ne se change pas ici : cela passe par « Ce n'est pas
   * le bon titre » à côté de la pièce, qui décide aussi du sort du fichier. */
  corrigerQualification(q: QualificationMembre): void {
    this.membreSelectionne = q.utilisateur;
    this.qualificationEnCorrection = q.id;
    this.nouvelleQualification = {
      qualification: q.qualification,
      date_obtention: q.date_obtention ?? '',
      date_expiration: q.date_expiration ?? '',
      organisme: q.organisme ?? '',
    };
  }

  annulerSaisieQualification(): void {
    this.membreSelectionne = null;
    this.qualificationEnCorrection = null;
  }

  /** Préremplit l'échéance depuis la durée habituelle du titre — une proposition, pas une
   * contrainte : c'est la date portée par l'attestation réelle qui fait foi. */
  onQualificationChoisie(): void {
    // En correction, l'échéance saisie vient de l'attestation : on ne l'écrase pas.
    if (this.qualificationEnCorrection) { return; }
    const titre = this.catalogue.find(q => q.id === this.nouvelleQualification.qualification);
    const base = this.nouvelleQualification.date_obtention;
    if (!titre?.validite_mois || !base) { return; }
    const echeance = new Date(base + 'T00:00:00');
    echeance.setMonth(echeance.getMonth() + titre.validite_mois);
    // Jour lu sur l'horloge de l'appareil : `toISOString()` rendait la veille en métropole.
    this.nouvelleQualification.date_expiration = jourLocal(echeance);
  }

  enregistrerQualification(): void {
    if (!this.membreSelectionne || !this.nouvelleQualification.qualification) { return; }
    const { qualification, date_obtention, date_expiration, organisme } =
      this.nouvelleQualification;
    if (this.qualificationEnCorrection) {
      this.associationService.corrigerQualification(this.qualificationEnCorrection, {
        date_obtention: date_obtention || null,
        date_expiration: date_expiration || null,
        organisme: organisme || null,
      }).subscribe({
        next: (maj) => {
          this.qualifications = this.qualifications.map(x => (x.id === maj.id ? maj : x));
          this.membreSelectionne = null;
          this.qualificationEnCorrection = null;
          this.message = 'Titre corrigé.';
          this.erreur = '';
        },
        error: (err) => this.erreur = err?.error?.detail
          || "Impossible d'enregistrer cette correction.",
      });
      return;
    }
    this.associationService.enregistrerQualification({
      utilisateur: this.membreSelectionne,
      qualification,
      date_obtention: date_obtention || null,
      date_expiration: date_expiration || null,
      organisme: organisme || null,
    }).subscribe({
      next: (q) => {
        this.qualifications = [...this.qualifications, q];
        this.membreSelectionne = null;
        this.message = 'Qualification enregistrée.';
      },
      error: (err) => this.erreur = err?.error?.detail
        || "Impossible d'enregistrer cette qualification (déjà présente ?).",
    });
  }

  supprimerQualification(q: QualificationMembre): void {
    // Le titre part avec sa pièce justificative et sa vérification : pas d'un clic sur la croix.
    if (!confirm(`Retirer le titre « ${q.qualification_nom || 'sans nom'} » ?\n`
        + 'Sa pièce justificative et sa vérification sont supprimées avec lui.')) { return; }
    this.associationService.supprimerQualification(q.id).subscribe({
      next: () => this.qualifications = this.qualifications.filter(x => x.id !== q.id),
      error: () => this.erreur = 'Impossible de supprimer cette qualification.',
    });
  }

  // ══ Candidatures ══════════════════════════════════════════════════════════

  get candidaturesEnCours(): CandidatureAssociation[] {
    return this.candidatures.filter(c => c.etape !== 'ACCEPTE' && c.etape !== 'REFUSE');
  }

  get candidaturesCloturees(): CandidatureAssociation[] {
    return this.candidatures.filter(c => c.etape === 'ACCEPTE' || c.etape === 'REFUSE');
  }

  rangEtape(etape: EtapeCandidature): number {
    const i = this.ETAPES.indexOf(etape);
    return i < 0 ? -1 : i;
  }

  etapeFranchie(candidature: CandidatureAssociation, etape: EtapeCandidature): boolean {
    return this.rangEtape(candidature.etape) >= this.rangEtape(etape);
  }

  prendreEnCharge(c: CandidatureAssociation): void {
    this.agir(this.associationService.prendreEnCharge(c.id), 'Dossier pris en charge.');
  }

  marquerVerifiee(c: CandidatureAssociation): void {
    this.agir(this.associationService.marquerVerifiee(c.id),
              'Pièces et qualifications vérifiées.');
  }

  accepter(c: CandidatureAssociation): void {
    this.agir(this.associationService.accepter(c.id),
              'Candidature acceptée : le compte est activé et la personne rattachée.');
  }

  ouvrirRefus(c: CandidatureAssociation): void {
    this.refusEnCours = { id: c.id, motif: '' };
  }

  confirmerRefus(): void {
    if (!this.refusEnCours?.motif.trim()) { return; }
    const { id, motif } = this.refusEnCours;
    this.refusEnCours = null;
    this.agir(this.associationService.refuser(id, motif.trim()), 'Candidature refusée.');
  }

  private agir(appel: ReturnType<AssociationService['accepter']>, succes: string): void {
    appel.subscribe({
      next: (maj) => {
        this.candidatures = this.candidatures.map(c => (c.id === maj.id ? maj : c));
        this.message = succes;
        this.erreur = '';
        // Une acceptation change l'annuaire : la personne y entre comme membre.
        if (maj.etape === 'ACCEPTE') { this.chargerInstitution(); }
      },
      // Le serveur renvoie un message écrit pour être lu par un agent (sens du circuit,
      // droits) : on l'affiche tel quel plutôt que de le remplacer par une phrase générique.
      error: (err) => this.erreur = err?.error?.error || "L'action a échoué.",
    });
  }

  // ══ Liens d'invitation ════════════════════════════════════════════════════

  lienComplet(invitation: InvitationAssociation): string {
    return `${window.location.origin}/inscription?invitation=${invitation.jeton}`;
  }

  copierLien(invitation: InvitationAssociation): void {
    navigator.clipboard?.writeText(this.lienComplet(invitation)).then(
      () => this.message = 'Lien copié.',
      () => this.erreur = 'Copie impossible : sélectionnez le lien à la main.',
    );
  }

  creerLien(): void {
    if (!this.institutionChoisie) { return; }
    this.associationService.creerInvitation(
      this.institutionChoisie, this.nouveauLien.libelle.trim(),
      this.nouveauLien.date_expiration || null,
    ).subscribe({
      next: (lien) => {
        this.invitations = [lien, ...this.invitations];
        this.nouveauLien = { libelle: '', date_expiration: '' };
        this.message = 'Lien créé. Il pose une candidature, il n\'accorde aucun accès.';
      },
      error: () => this.erreur = 'Impossible de créer ce lien.',
    });
  }

  desactiverLien(lien: InvitationAssociation): void {
    this.associationService.desactiverInvitation(lien.id).subscribe({
      next: (maj) => this.invitations = this.invitations.map(
        l => (l.id === maj.id ? maj : l)),
      error: () => this.erreur = 'Impossible de désactiver ce lien.',
    });
  }

  // ══ Disponibilités ════════════════════════════════════════════════════════

  chargerGrille(): void {
    if (!this.institutionChoisie) { return; }
    this.associationService.getGrille(
      this.institutionChoisie, this.joursGrille, this.campagneChoisie,
    ).subscribe({
      next: (g) => { this.grille = g; this.erreur = ''; },
      error: (err) => this.erreur = err?.error?.error
        || 'Impossible de charger les disponibilités.',
    });
  }

  /** Changer de fenêtre OUBLIE les créneaux pointés, et c'est voulu : « le soir du 14 » n'a
   * pas le même sens d'une période à l'autre, et garder des cases cochées invisibles ferait
   * partir une affectation sur des créneaux que personne n'a plus sous les yeux. */
  changerFenetre(): void {
    this.creneauxPointes.clear();
    this.creneauxIgnores = [];
    this.chargerGrille();
  }

  get campagnes(): CampagneGrille[] {
    return this.grille?.campagnes ?? [];
  }

  get campagneCourante(): CampagneGrille | null {
    return this.campagnes.find(c => c.id === this.campagneChoisie) ?? null;
  }

  /** Période lisible pour le sélecteur : « 12 janv. → 26 janv. ». */
  periodeCampagne(c: CampagneGrille): string {
    const format = (iso: string) => new Date(iso + 'T00:00:00')
      .toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' });
    return `${format(c.periode_debut)} → ${format(c.periode_fin)}`;
  }

  // ══ Fiche d'une personne depuis la grille ═════════════════════════════════

  /** L'œil après le nom, dans la grille. Clé par utilisateur et non par équipe : ici il n'y a
   * qu'une ligne par personne, contrairement à l'arborescence où elle peut figurer deux fois
   * (cadre ici, intervenant là). */
  basculerDetailGrille(utilisateurId: string): void {
    if (this.detailsGrille.has(utilisateurId)) { this.detailsGrille.delete(utilisateurId); }
    else { this.detailsGrille.add(utilisateurId); }
  }

  detailGrilleOuvert(utilisateurId: string): boolean {
    return this.detailsGrille.has(utilisateurId);
  }

  // ══ Pointer un créneau ════════════════════════════════════════════════════

  /** Clic sur une case : prend cette personne SUR CE CRÉNEAU.
   *
   * Deux gestes distincts, et la règle est simple :
   *
   * - la case à cocher devant le nom prend la personne **sans précision de créneau** ;
   * - un clic sur une case la prend **sur ce créneau**, et l'ajoute à la sélection si elle
   *   n'y était pas.
   *
   * Décocher la dernière case ne la retire PAS de la sélection : on vient de la choisir
   * explicitement, et la faire disparaître de la barre d'affectation au moment où l'on
   * corrige un créneau serait déroutant. Pour l'enlever, on décoche son nom — ce qui efface
   * aussi ses créneaux. */
  basculerCreneau(utilisateurId: string, date: string, creneau: string): void {
    const cle = `${date}|${creneau}`;
    const siens = this.creneauxPointes.get(utilisateurId) ?? new Set<string>();
    if (siens.has(cle)) { siens.delete(cle); } else { siens.add(cle); }
    if (siens.size) { this.creneauxPointes.set(utilisateurId, siens); }
    else { this.creneauxPointes.delete(utilisateurId); }
    if (!this.selection.has(utilisateurId)) { this.basculerSelection(utilisateurId); }
  }

  creneauPointe(utilisateurId: string, date: string, creneau: string): boolean {
    return this.creneauxPointes.get(utilisateurId)?.has(`${date}|${creneau}`) ?? false;
  }

  nombreCreneauxPointes(utilisateurId: string): number {
    return this.creneauxPointes.get(utilisateurId)?.size ?? 0;
  }

  get totalCreneauxPointes(): number {
    let total = 0;
    this.creneauxPointes.forEach(siens => { total += siens.size; });
    return total;
  }

  /** La sélection, mise à plat pour le serveur. */
  private creneauxPourEnvoi(): CreneauPointe[] {
    const liste: CreneauPointe[] = [];
    this.creneauxPointes.forEach((siens, utilisateur) => {
      if (!this.selection.has(utilisateur)) { return; }
      siens.forEach(cle => {
        const [date, creneau] = cle.split('|');
        liste.push({ utilisateur, date, creneau });
      });
    });
    return liste;
  }

  /** Coche tous les créneaux DÉCLARÉS de cette personne sur la fenêtre affichée : le cas
   * courant est « je le prends sur tout ce qu'il a donné ». */
  pointerToutesSesDispos(membre: MembreGrille): void {
    const siens = new Set<string>();
    for (const jour of membre.jours) {
      for (const [creneau, libre] of Object.entries(jour.creneaux)) {
        if (libre) { siens.add(`${jour.date}|${creneau}`); }
      }
    }
    if (!siens.size) { return; }
    this.creneauxPointes.set(membre.utilisateur, siens);
    if (!this.selection.has(membre.utilisateur)) {
      this.basculerSelection(membre.utilisateur);
    }
  }

  ouvrirOnglet(onglet: Onglet): void {
    this.onglet = onglet;
    this.message = '';
    this.erreur = '';
    if (onglet === 'disponibilites' && !this.grille) { this.chargerGrille(); }
  }

  /** Libellé d'un créneau pour l'infobulle. La grille n'a pas la place d'écrire « Matin »
   * quinze fois sur soixante colonnes. */
  libelleCreneau(creneau: string): string {
    const libelles: Record<string, string> = {
      MATIN: 'Matin', MIDI: 'Midi', SOIR: 'Soir', NUIT: 'Nuit',
    };
    return libelles[creneau] ?? creneau;
  }

  /** Une lettre par créneau : M / Mi / S / N. « Mi » sur deux lettres parce que « M »
   * désignerait aussi bien matin que midi. */
  initialeCreneau(creneau: string): string {
    const initiales: Record<string, string> = {
      MATIN: 'M', MIDI: 'Mi', SOIR: 'S', NUIT: 'N',
    };
    return initiales[creneau] ?? creneau.slice(0, 1);
  }

  /** Jour de la semaine sur deux lettres + numéro : une grille de quinze colonnes n'a pas la
   * place d'une date complète, et « sa 7 » se lit mieux que « 2026-11-07 ». */
  enTeteJour(iso: string): string {
    const d = new Date(iso + 'T00:00:00');
    const jours = ['di', 'lu', 'ma', 'me', 'je', 've', 'sa'];
    return `${jours[d.getDay()]} ${d.getDate()}`;
  }

  estWeekEnd(iso: string): boolean {
    const jour = new Date(iso + 'T00:00:00').getDay();
    return jour === 0 || jour === 6;
  }

  /** Combien de membres sont disponibles sur ce créneau de ce jour. C'est le chiffre qu'on
   * lit pour savoir si une garde est armée. */
  compteDisponibles(index: number, creneau: string): number {
    if (!this.grille) { return 0; }
    return this.grille.membres.filter(
      m => !!m.jours[index]?.creneaux?.[creneau]).length;
  }

  /** Combien n'ont RIEN déclaré. Compté par membre et non par case : ce moteur ne stocke pas
   * de « non renseigné », donc une grille vierge et une grille tout décochée sont identiques
   * en base — seul `a_declare` les distingue, et c'est lui qui dit qui relancer. */
  compteSansDeclaration(): number {
    if (!this.grille) { return 0; }
    return this.grille.membres.filter(m => !m.a_declare).length;
  }
}
