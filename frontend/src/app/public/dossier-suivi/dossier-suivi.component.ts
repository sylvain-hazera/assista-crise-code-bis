import { Component, OnDestroy, OnInit } from '@angular/core';
import { BesoinsDossierComponent } from '../../shared/components/common/besoins-dossier/besoins-dossier.component';
import { CommonModule, DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { messageEchecEnvoi } from '../../shared/utils/envoi-public';

import { DossierService } from '../../services/dossier.service';
import { DossierCommentaireService } from '../../services/dossier-commentaire.service';
import { DocumentService } from '../../services/document.service';
import { Dossier } from '../../shared/models/dossier.model';
import { DossierCommentaire } from '../../shared/models/dossier-commentaire.model';
import { DossierDocument } from '../../shared/models/dossier-document.model';
import { MinimapComponent, MinimapPointInteret } from '../../shared/components/common/minimap/minimap.component';
import { PointOperationnelService } from '../../services/point-operationnel.service';

// Types de PointOperationnel pertinents à afficher à l'intervenant sur la minimap du dossier
// (voir clarification produit) : points de transit, de regroupement des moyens (englobe la
// notion de "logistique"), centres d'accueil, postes de secours — AUTRE explicitement exclu
// (catégorie fourre-tout, jamais "intéressante" par nature).
const TYPES_POINTS_INTERET = ['TRANSIT', 'REGROUPEMENT_MOYENS', 'HEBERGEMENT', 'SECOURS', 'COLLECTE', 'DISTRIBUTION', 'CARBURANT'];

const STATUT_LABELS: Record<string, string> = {
  EN_ATTENTE_DISTRIBUTION: 'En attente de prise en charge',
  NOUVEAU: 'Pris en compte',
  EN_ATTENTE_AFFECTATION: "En attente d'affectation",
  AFFECTE: 'Affecté à une équipe',
  EN_COURS: 'En cours',
  EN_ATTENTE_MOYENS: 'En attente de moyens',
  RESOLU: 'En attente de clôture',
  CLOTURE: 'Terminé',
};

// Mêmes statuts modifiables et même garde backend (DossierViewSet.definir_statut) que
// mes-interventions.component.ts : CLOTURE/RESOLU restent en lecture seule, gérés ailleurs.
const STATUTS_MODIFIABLES = ['NOUVEAU', 'EN_ATTENTE_DISTRIBUTION', 'EN_ATTENTE_AFFECTATION', 'AFFECTE', 'EN_COURS'];

const MAX_PHOTO_SIZE = 5 * 1024 * 1024;
const VALID_PHOTO_TYPES = ['image/jpeg', 'image/jpg', 'image/png', 'image/gif', 'image/webp'];

import { TelephonePipe } from '../../shared/pipes/telephone.pipe';

@Component({
  selector: 'app-dossier-suivi',
  standalone: true,
  imports: [BesoinsDossierComponent, TelephonePipe, CommonModule, FormsModule, DatePipe, MinimapComponent],
  templateUrl: './dossier-suivi.component.html',
  styleUrls: ['./dossier-suivi.component.scss']
})
export class DossierSuiviComponent implements OnInit, OnDestroy {

  dossier: Dossier | null = null;
  commentaires: DossierCommentaire[] = [];
  documents: DossierDocument[] = [];
  previews: Record<string, string> = {};

  loading = true;
  notFound = false;
  nouveauCommentaire = '';
  sendingCommentaire = false;
  uploadingPhoto = false;
  uploadError = '';
  markingImportant = false;
  savingStatut = false;
  /** Un changement de statut que le serveur n'a pas enregistré : dit à côté de la liste. */
  statutError = '';
  selectedPhoto: DossierDocument | null = null;
  pointsInteret: MinimapPointInteret[] = [];

  readonly statutModifiableOptions = STATUTS_MODIFIABLES.map(value => ({ value, label: STATUT_LABELS[value] }));

  private dossierId = '';

  constructor(
    private route: ActivatedRoute,
    private dossierService: DossierService,
    private commentaireService: DossierCommentaireService,
    private documentService: DocumentService,
    private pointOperationnelService: PointOperationnelService,
  ) {}

  ngOnInit(): void {
    this.dossierId = this.route.snapshot.paramMap.get('id') || '';
    if (!this.dossierId) {
      this.notFound = true;
      this.loading = false;
      return;
    }
    this.load();
    this.dossierService.markViewed(this.dossierId).subscribe();
  }

  ngOnDestroy(): void {
    Object.values(this.previews).forEach(url => URL.revokeObjectURL(url));
  }

  statutLabel(statut: string): string {
    return STATUT_LABELS[statut] || statut;
  }

  private load(): void {
    this.loading = true;

    this.dossierService.getById(this.dossierId).subscribe({
      next: dossier => {
        this.dossier = dossier;
        this.loading = false;
        this.loadPointsInteret(dossier.crise);
      },
      error: () => {
        this.notFound = true;
        this.loading = false;
      }
    });

    this.commentaireService.getAll(this.dossierId).subscribe(data => {
      this.commentaires = data
        .filter(c => c.dossier === this.dossierId)
        .sort((a, b) => a.date_creation.localeCompare(b.date_creation));
    });

    this.documentService.getAll({ dossier: this.dossierId }).subscribe(data => {
      this.documents = data.filter(d => d.dossier === this.dossierId);
      this.documents.forEach(d => this.loadPreview(d));
    });
  }

  /** Points opérationnels de la crise utiles à l'intervenant pour se repérer autour de son
   * dossier (transit, regroupement des moyens, accueil, secours...) — voir TYPES_POINTS_INTERET.
   * Silencieux en cas d'échec : cette minimap reste secondaire, ne doit jamais bloquer
   * l'affichage du reste du dossier. */
  private loadPointsInteret(crisisId: string): void {
    if (!crisisId) return;
    this.pointOperationnelService.getByCrise(crisisId).subscribe({
      next: points => {
        this.pointsInteret = points
          .filter(p => p.actif && p.latitude != null && p.longitude != null && TYPES_POINTS_INTERET.includes(p.type_code || ''))
          .map(p => ({
            latitude: p.latitude!,
            longitude: p.longitude!,
            label: `${p.nom} (${p.type_libelle || p.type_code})`,
          }));
      },
      error: () => { this.pointsInteret = []; },
    });
  }

  private loadPreview(doc: DossierDocument): void {
    if (this.previews[doc.id]) {
      return;
    }
    this.documentService.preview(doc.id).subscribe({
      next: blob => {
        this.previews[doc.id] = URL.createObjectURL(blob);
      },
      error: () => {}
    });
  }

  marquerImportant(): void {
    if (!this.dossierId || this.markingImportant) {
      return;
    }
    this.markingImportant = true;
    this.dossierService.marquerImportant(this.dossierId).subscribe({
      next: dossier => {
        this.dossier = dossier;
        this.markingImportant = false;
      },
      error: () => {
        this.markingImportant = false;
      }
    });
  }

  onStatutChange(statut: string): void {
    if (!this.dossier || this.savingStatut) return;
    // La valeur choisie est posée tout de suite, puis remise à l'ancienne si le serveur ne l'a
    // pas enregistrée : la liste ne reste pas sur un statut qui n'existe que sur cet écran.
    const avant = this.dossier.statut;
    this.dossier = { ...this.dossier, statut };
    this.savingStatut = true;
    this.statutError = '';
    this.dossierService.definirStatut(this.dossierId, statut).subscribe({
      next: dossier => { this.dossier = dossier; this.savingStatut = false; },
      error: (err) => {
        if (this.dossier) this.dossier = { ...this.dossier, statut: avant };
        this.savingStatut = false;
        this.statutError = 'Le changement de statut n\'a pas été enregistré. '
          + (messageEchecEnvoi(err, false) ?? 'Réessayez.');
      },
    });
  }

  openPhotoPreview(doc: DossierDocument): void {
    this.selectedPhoto = doc;
  }

  closePhotoPreview(): void {
    this.selectedPhoto = null;
  }

  /** Lien "itinéraire" vers Google Maps depuis la position actuelle du terrain jusqu'à la
   * photo sélectionnée — même construction que mes-interventions.component.ts. */
  mapsDirectionsUrl(doc: DossierDocument): string | null {
    if (doc.latitude == null || doc.longitude == null) return null;
    return `https://www.google.com/maps/dir/?api=1&destination=${doc.latitude},${doc.longitude}`;
  }

  addCommentaire(): void {
    const texte = this.nouveauCommentaire.trim();
    if (!texte || !this.dossierId) {
      return;
    }
    this.sendingCommentaire = true;
    this.commentaireService.create({ dossier: this.dossierId, commentaire: texte }).subscribe({
      next: commentaire => {
        this.commentaires = [...this.commentaires, commentaire];
        this.nouveauCommentaire = '';
        this.sendingCommentaire = false;
      },
      error: () => {
        this.sendingCommentaire = false;
      }
    });
  }

  onCameraPhotoSelected(event: Event): void {
    this.handleFileSelected(event);
  }

  onGalleryPhotoSelected(event: Event): void {
    this.handleFileSelected(event);
  }

  private handleFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files && input.files[0];
    input.value = '';

    if (!file) {
      return;
    }

    if (!VALID_PHOTO_TYPES.includes(file.type)) {
      this.uploadError = 'Veuillez sélectionner une image valide (JPEG, PNG, GIF, WEBP).';
      return;
    }

    if (file.size > MAX_PHOTO_SIZE) {
      this.uploadError = "L'image ne doit pas dépasser 5 Mo.";
      return;
    }

    this.uploadError = '';
    this.uploadPhoto(file);
  }

  private uploadPhoto(file: File): void {
    if (!this.dossierId) {
      return;
    }
    this.uploadingPhoto = true;

    const formData = new FormData();
    formData.append('fichier', file);
    formData.append('dossier', this.dossierId);
    formData.append('commentaire', '');

    this.documentService.create(formData).subscribe({
      next: doc => {
        this.documents = [...this.documents, doc];
        this.loadPreview(doc);
        this.uploadingPhoto = false;
      },
      error: () => {
        this.uploadError = "L'envoi de la photo a échoué, merci de réessayer.";
        this.uploadingPhoto = false;
      }
    });
  }
}
