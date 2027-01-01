import { Component, OnInit, effect, inject, untracked } from '@angular/core';
import { BesoinsDossierComponent } from '../../shared/components/common/besoins-dossier/besoins-dossier.component';
import { Router } from '@angular/router';
import { PilotageService } from '../../pilotage/pilotage.service';
import { CommonModule , DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { DossierService } from '../../services/dossier.service';
import { DossierCommentaireService } from '../../services/dossier-commentaire.service';
import { DossierHistoriqueService } from '../../services/dossier-historique.service';
import { AuthService } from '../../auth/services/auth.service';
import { DocumentService } from '../../services/document.service';
import { TeamService } from '../../services/team.service';
import { RequestService } from '../../services/request.service';
import { InformationService } from '../../services/information.service';
import { Dossier } from '../../shared/models/dossier.model';
import {
  Beneficiaire, CATEGORIES_ANIMAUX, LIBELLES_BENEFICIAIRE, TypeClasse, beneficiairesAdmis, codeFamille, libelleClasse,
} from '../../shared/utils/classement';
import { Team, teamDisplayName } from '../../shared/models/team.model';
import { UserRole } from '../../shared/models/user.model';
import { MinimapComponent } from '../../shared/components/common/minimap/minimap.component';
import { messageErreurServeur } from '../../shared/utils/message-erreur';

// Même mapping que mes-interventions/dossier-suivi (vocabulaire terrain) — affichage
// uniquement, les valeurs de statut en base sont inchangées.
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

// Statuts modifiables directement depuis cette vue (definir_statut) — CLOTURE/RESOLU
// restent exclusivement gérés par cloturerDossier(), avec sa propre garde côté backend.
const STATUTS_MODIFIABLES = ['NOUVEAU', 'EN_ATTENTE_DISTRIBUTION', 'EN_ATTENTE_AFFECTATION', 'AFFECTE', 'EN_COURS'];

import { BoutonRapportComponent } from '../../shared/components/common/bouton-rapport/bouton-rapport.component';
import { StockPourDemandeComponent } from '../../shared/components/common/stock-pour-demande/stock-pour-demande.component';

@Component({
  selector: 'app-dossiers',
  standalone: true,
  imports: [BesoinsDossierComponent, BoutonRapportComponent, StockPourDemandeComponent, CommonModule, FormsModule, DatePipe, MinimapComponent],
  templateUrl: './dossiers.component.html',
  styleUrls: ['./dossiers.component.scss']
})
export class DossiersComponent implements OnInit {

  teamDisplayName = teamDisplayName;

  dossiers: Dossier[] = [];
  teams: Team[] = [];

  viewMode: 'ma_file' | 'tous' = 'tous';
  isRegulateur = false;

  // Sélection multiple + réaffectation en masse (voir DossierViewSet.affecter_equipe_masse) --
  // même pattern que ressources-mobilisees (Set d'ids sélectionnés, toolbar visible dès qu'il y
  // en a au moins un).
  selection = new Set<string>();
  bulkEquipeId = '';
  bulkEnCours = false;

  selectedDossier: Dossier | null = null;
  savingEquipe = false;
  savingStatut = false;

  readonly statutOptions = STATUTS_MODIFIABLES.map(value => ({ value, label: STATUT_LABELS[value] }));

  commentaires: any[] = [];
  historique: any[] = [];
  documents: any[] = [];
  nouveauCommentaire = '';
  selectedFile: File | null = null;
  imagePopupUrl: string | null = null;
  /** Photo de la demande/du signalement d'origine du dossier (voir DossierSerializer.
   * has_photo/get_has_photo) — réutilise RequestViewSet.preview/InformationViewSet.preview,
   * déjà accessibles à un participant du dossier (user_can_view_photo dossiers_field). */
  origineDossierPhotoUrl: string | null = null;

  constructor(
    private dossierService: DossierService,
    private commentaireService: DossierCommentaireService,
    private historiqueService: DossierHistoriqueService,
    private documentService: DocumentService,
    private teamService: TeamService,
    private requestService: RequestService,
    private informationService: InformationService,
    private authService: AuthService
  ) {}

  /** Dans /pilotage (30/11/2026) : les dossiers de la crise suivie dans la barre du haut. */
  readonly dansPilotage = (inject(Router).url || '').startsWith('/pilotage');
  protected readonly pilotage = inject(PilotageService);
  /** La crise de la dernière liste chargée : on ne recharge que si la barre du haut en change. */
  private criseChargee: string | null | undefined = undefined;
  private readonly suiviPilotage = effect(() => {
    if (!this.dansPilotage) return;
    const id = this.pilotage.criseId();
    untracked(() => { if (this.criseChargee !== undefined && id !== this.criseChargee) this.load(); });
  });

  ngOnInit(): void {
    this.isRegulateur = this.authService.getCurrentUser()?.type === UserRole.REGULATEUR;
    this.viewMode = this.isRegulateur ? 'ma_file' : 'tous';
    this.load();
    this.teamService.getAll().subscribe(teams => this.teams = teams);
  }

  /** Un besoin déclaré ou retiré change le dossier, dans la fiche comme dans la liste. */
  besoinsChanges(d: Dossier): void {
    this.selectedDossier = d;
    this.dossiers = this.dossiers.map(x => (x.id === d.id ? { ...x, ...d } : x));
  }

  statutLabel(statut: string): string {
    return STATUT_LABELS[statut] || statut;
  }

  setViewMode(mode: 'ma_file' | 'tous'): void {
    this.viewMode = mode;
    this.load();
  }

  /** Numéro de la dernière lecture de la liste : une réponse plus ancienne est ignorée. */
  private lecture = 0;
  erreurListe = '';

  load(): void {
    const crise = this.dansPilotage ? this.pilotage.criseId() : null;
    this.criseChargee = crise;
    const source = this.viewMode === 'ma_file'
      ? this.dossierService.getMaFile()
      : crise ? this.dossierService.parCrise(crise) : this.dossierService.getAll();

    const lecture = ++this.lecture;
    this.erreurListe = '';
    source.subscribe({
      next: data => {
        // Un changement d'onglet ou de crise plus récent a déjà lancé une autre lecture.
        if (lecture !== this.lecture) return;
        this.dossiers = data;
        this.selection.clear();
      },
      error: err => {
        if (lecture !== this.lecture) return;
        this.dossiers = [];
        this.selection.clear();
        this.erreurListe = messageErreurServeur(err, 'Les dossiers n\'ont pas pu être chargés.');
      },
    });
  }

  estSelectionne(id: string): boolean {
    return this.selection.has(id);
  }

  basculerSelection(id: string): void {
    if (this.selection.has(id)) {
      this.selection.delete(id);
    } else {
      this.selection.add(id);
    }
  }

  reaffecterSelection(): void {
    if (this.selection.size === 0 || !this.bulkEquipeId) return;
    this.bulkEnCours = true;
    this.dossierService.affecterEquipeBulk([...this.selection], this.bulkEquipeId).subscribe({
      next: () => {
        this.bulkEnCours = false;
        this.bulkEquipeId = '';
        this.load();
      },
      error: () => { this.bulkEnCours = false; },
    });
  }

  openDossier(dossier: Dossier): void {

    this.selectedDossier = dossier;
    this.requalification = null;
    this.erreurPublication = '';
    this.loadOrigineDossierPhoto(dossier);

    // Vidés d'abord, et une réponse en retard est ignorée : en ouvrant deux dossiers de suite, le
    // second pouvait montrer les commentaires du premier.
    this.commentaires = [];
    this.historique = [];
    this.documents = [];
    const courant = () => this.selectedDossier?.id === dossier.id;
    this.commentaireService.getAll(dossier.id).subscribe(data => { if (courant()) { this.commentaires = data; } });
    this.historiqueService.getAll({ dossier: dossier.id }).subscribe(data => { if (courant()) { this.historique = data; } });
    this.documentService.getAll({ dossier: dossier.id }).subscribe(data => { if (courant()) { this.documents = data; } });
  }

  onFileSelected(event: any): void {
    if (event.target.files.length > 0) {
      this.selectedFile = event.target.files[0];
    }
  }

  /** Vrai pendant l'envoi d'une mise à jour : le bouton « Publier » attend la réponse. */
  publicationEnCours = false;
  /** Le refus du serveur (« Vous n'êtes pas participant de ce dossier »), affiché sous la saisie. */
  erreurPublication = '';

  private formulaireDocument(fichier: File, dossierId: string, auteurId: string, commentaire: string): FormData {
    const formData = new FormData();
    formData.append('fichier', fichier);
    formData.append('dossier', dossierId);
    formData.append('auteur', auteurId);
    formData.append('commentaire', commentaire);
    return formData;
  }

  /** Publie le commentaire, puis la pièce jointe. La saisie n'est vidée qu'à mesure que le
   * serveur confirme : un refus (droits, fichier non admis) s'affiche et rien n'est perdu. */
  publierMiseAJour(): void {
    const dossier = this.selectedDossier;
    const currentUser = this.authService.getCurrentUser();
    if (!dossier || !currentUser || this.publicationEnCours) {
      return;
    }
    const commentaire = this.nouveauCommentaire.trim();
    const fichier = this.selectedFile;
    if (!commentaire && !fichier) {
      return;
    }

    this.publicationEnCours = true;
    this.erreurPublication = '';
    const relire = () => { if (this.selectedDossier?.id === dossier.id) { this.reloadDossier(); } };
    const fin = () => { this.publicationEnCours = false; relire(); };

    const envoyerPiece = () => {
      if (!fichier) { fin(); return; }
      this.documentService.create(this.formulaireDocument(fichier, dossier.id, currentUser.id, commentaire)).subscribe({
        next: () => { this.selectedFile = null; fin(); },
        error: err => {
          this.publicationEnCours = false;
          this.erreurPublication = messageErreurServeur(err, "La pièce jointe n'a pas pu être envoyée.")
            + (commentaire ? ' Le commentaire, lui, est publié.' : '');
          if (commentaire) { relire(); }
        },
      });
    };

    if (!commentaire) { envoyerPiece(); return; }
    this.commentaireService.create({ dossier: dossier.id, commentaire: this.nouveauCommentaire }).subscribe({
      next: () => { this.nouveauCommentaire = ''; envoyerPiece(); },
      error: err => {
        this.publicationEnCours = false;
        this.erreurPublication = messageErreurServeur(err, "Le commentaire n'a pas pu être publié.");
      },
    });
  }

  reloadDossier(): void {

    if (!this.selectedDossier) {
      return;
    }

    this.openDossier(
      this.selectedDossier
    );
  }

  closeDossier(): void {
    this.selectedDossier = null;
    this.requalification = null;
    if (this.origineDossierPhotoUrl) URL.revokeObjectURL(this.origineDossierPhotoUrl);
    this.origineDossierPhotoUrl = null;
  }

  private loadOrigineDossierPhoto(dossier: Dossier): void {
    if (this.origineDossierPhotoUrl) URL.revokeObjectURL(this.origineDossierPhotoUrl);
    this.origineDossierPhotoUrl = null;
    if (!dossier.has_photo) return;
    const preview$ = dossier.demande
      ? this.requestService.preview(dossier.demande)
      : dossier.information ? this.informationService.preview(dossier.information) : null;
    preview$?.subscribe({
      next: (blob) => this.origineDossierPhotoUrl = URL.createObjectURL(blob),
      error: () => {},
    });
  }

  // --- Requalification (classement « quoi + pour qui », 27/11/2026) -------------------------
  readonly LIBELLES_BENEFICIAIRE = LIBELLES_BENEFICIAIRE;
  readonly CATEGORIES_ANIMAUX = CATEGORIES_ANIMAUX;
  typesDemande: TypeClasse[] = [];
  requalification: { type: string; beneficiaire: string; categorie: string } | null = null;
  savingRequalification = false;

  classementDe(d: Dossier): string {
    const cat = CATEGORIES_ANIMAUX.find(c => c.value === d.demande_categorie_animaux)?.label;
    return libelleClasse(d.demande_type_nom, d.demande_beneficiaire) + (cat ? ` · ${cat}` : '');
  }

  get famillesDemande(): TypeClasse[] {
    return this.typesDemande.filter(t => !t.parent && t.code);
  }

  get beneficiairesRequalification(): Beneficiaire[] {
    if (!this.requalification) return [];
    const parId = new Map(this.typesDemande.map(t => [t.id, t]));
    return beneficiairesAdmis(codeFamille(parId.get(this.requalification.type), parId), 'demande');
  }

  ouvrirRequalification(): void {
    if (!this.selectedDossier) return;
    const ouvrir = () => this.requalification = {
      type: this.selectedDossier?.demande_type ?? '',
      beneficiaire: this.selectedDossier?.demande_beneficiaire ?? '',
      categorie: this.selectedDossier?.demande_categorie_animaux ?? '',
    };
    if (this.typesDemande.length) { ouvrir(); return; }
    this.requestService.getTypes().subscribe({
      next: (types: any[]) => { this.typesDemande = types; ouvrir(); },
      error: () => alert('Impossible de charger les familles de demande.'),
    });
  }

  enregistrerRequalification(): void {
    const r = this.requalification;
    if (!this.selectedDossier || !r || this.savingRequalification) return;
    this.savingRequalification = true;
    const admis = this.beneficiairesRequalification;
    const beneficiaire = admis.includes(r.beneficiaire as Beneficiaire) ? r.beneficiaire : (admis.length === 1 ? admis[0] : null);
    this.dossierService.requalifier(this.selectedDossier.id, {
      request_type: r.type || undefined,
      beneficiaire,
      categorie_animaux: beneficiaire === 'ANIMAUX' ? (r.categorie || null) : null,
    }).subscribe({
      next: (updated) => {
        this.selectedDossier = updated;
        this.requalification = null;
        this.savingRequalification = false;
        this.load();
      },
      error: (err) => {
        const e = err.error || {};
        alert(e.beneficiaire?.[0] || e.beneficiaire || e.error || 'Impossible de requalifier ce dossier.');
        this.savingRequalification = false;
      },
    });
  }

  affecterEquipe(equipeId: string): void {
    if (!this.selectedDossier || !equipeId || this.savingEquipe) {
      return;
    }
    this.savingEquipe = true;
    this.dossierService.affecterEquipe(this.selectedDossier.id, equipeId).subscribe({
      next: (updated) => {
        this.selectedDossier = updated;
        this.savingEquipe = false;
        this.load();
      },
      error: (err) => {
        alert(err.error?.error || "Impossible d'affecter cette équipe.");
        this.savingEquipe = false;
      },
    });
  }

  changerStatut(statut: string): void {
    if (!this.selectedDossier || this.savingStatut) {
      return;
    }
    this.savingStatut = true;
    this.dossierService.definirStatut(this.selectedDossier.id, statut).subscribe({
      next: (updated) => {
        this.selectedDossier = updated;
        this.savingStatut = false;
        this.load();
      },
      error: (err) => {
        alert(err.error?.error || 'Impossible de changer le statut.');
        this.savingStatut = false;
      },
    });
  }

  cloturerDossier(statut: 'CLOTURE' | 'RESOLU'): void {
    if (!this.selectedDossier) {
      return;
    }

    const libelle = statut === 'CLOTURE' ? 'clôturer' : 'marquer résolu';
    if (!confirm(`Confirmer : ${libelle} ce dossier ?`)) {
      return;
    }

    this.dossierService.cloturer(this.selectedDossier.id, statut).subscribe({
      next: res => {
        if (this.selectedDossier) {
          this.selectedDossier.statut = res.statut;
        }
        this.load();
      },
      error: err => {
        alert(err.error?.error || 'Impossible de clôturer ce dossier.');
      }
    });
  }

  telechargerDocument(
    doc: any
  ): void {

    this.documentService
      .download(doc.id)
      .subscribe(blob => {

        const url =
          window.URL.createObjectURL(blob);

        const a =
          document.createElement('a');

        a.href = url;
 
        a.download = 'document';
 
        a.click();

        window.URL.revokeObjectURL(url);

      });

  }

  visualiserDocument(
    doc: any
  ): void {

    this.documentService
      .download(doc.id)
      .subscribe(blob => {

        this.imagePopupUrl =
          URL.createObjectURL(blob);

      });

  }

  fermerImage(): void {

    if (this.imagePopupUrl) {
      URL.revokeObjectURL(
        this.imagePopupUrl
      );
    }

    this.imagePopupUrl = null;

  }

}


