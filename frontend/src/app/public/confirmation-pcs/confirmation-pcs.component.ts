import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';

import { AccuserReceptionPCSService, AccuseReceptionPCS } from '../../services/accuser-reception-pcs.service';
import { ReponseContactPCS } from '../../shared/models/notification-alerte-pcs.model';
import { SERVEUR_INJOIGNABLE, lienInvalide, messageEchecEnvoi } from '../../shared/utils/envoi-public';

/** Accusé de réception public d'une alerte PCS/PICS (lien du mail,
 * core.alertes_pcs._lien_accuse_reception) : évite un appel de relance. */
@Component({
  selector: 'app-confirmation-pcs',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './confirmation-pcs.component.html',
  styleUrl: './confirmation-pcs.component.scss',
})
export class ConfirmationPcsComponent implements OnInit {

  accuse: AccuseReceptionPCS | null = null;
  loading = true;
  notFound = false;
  /** Le serveur n'a pas pu être joint : le lien n'est pas en cause, on propose de réessayer. */
  injoignable = false;
  readonly messageInjoignable = SERVEUR_INJOIGNABLE;
  submitting = false;
  errorMessage = '';

  commentaire = '';

  private token = '';

  constructor(
    private route: ActivatedRoute,
    private service: AccuserReceptionPCSService,
  ) {}

  ngOnInit(): void {
    this.token = this.route.snapshot.paramMap.get('token') || '';
    this.charger();
  }

  charger(): void {
    this.loading = true;
    this.injoignable = false;
    this.service.getByToken(this.token).subscribe({
      next: (accuse) => { this.accuse = accuse; this.loading = false; },
      error: (err) => {
        if (lienInvalide(err)) this.notFound = true; else this.injoignable = true;
        this.loading = false;
      },
    });
  }

  repondre(reponse: ReponseContactPCS): void {
    if (this.submitting) return;
    this.submitting = true;
    this.errorMessage = '';
    this.service.repondre(this.token, reponse, this.commentaire.trim()).subscribe({
      next: (accuse) => { this.accuse = accuse; this.submitting = false; },
      error: (err) => {
        this.errorMessage = messageEchecEnvoi(err, false) || err?.error?.detail || "Impossible d'enregistrer votre réponse.";
        this.submitting = false;
      },
    });
  }
}
