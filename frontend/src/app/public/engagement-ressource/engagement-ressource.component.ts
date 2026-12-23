import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';

import { EngagementRessourceService, EngagementRessourceStatut } from '../../services/engagement-ressource.service';
import { SERVEUR_INJOIGNABLE, lienInvalide, messageEchecEnvoi } from '../../shared/utils/envoi-public';

const ACTION_LABELS: Record<string, string> = {
  confirmer: 'Je confirme ma venue',
  decliner: 'Je ne suis pas disponible',
  transit: 'Je pars',
  arrivee: 'Je suis arrivé(e)',
  // La fin de l'engagement : avec « je pars », c'est ce qui donne le temps passé.
  retour: 'Je rentre',
};

@Component({
  selector: 'app-engagement-ressource',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './engagement-ressource.component.html',
  styleUrl: './engagement-ressource.component.scss',
})
export class EngagementRessourceComponent implements OnInit {
  readonly actionLabels = ACTION_LABELS;

  statut: EngagementRessourceStatut | null = null;
  loading = true;
  notFound = false;
  /** Le serveur n'a pas pu être joint : le lien n'est pas en cause, on propose de réessayer. */
  injoignable = false;
  readonly messageInjoignable = SERVEUR_INJOIGNABLE;
  submitting = false;
  errorMessage = '';

  private token = '';

  constructor(
    private route: ActivatedRoute,
    private engagementService: EngagementRessourceService,
  ) {}

  ngOnInit(): void {
    this.token = this.route.snapshot.paramMap.get('token') || '';
    this.charger();
  }

  charger(): void {
    this.loading = true;
    this.injoignable = false;
    this.engagementService.getByToken(this.token).subscribe({
      next: (statut) => { this.statut = statut; this.loading = false; },
      error: (err) => {
        if (lienInvalide(err)) this.notFound = true; else this.injoignable = true;
        this.loading = false;
      },
    });
  }

  agir(action: string): void {
    if (this.submitting) return;
    this.submitting = true;
    this.errorMessage = '';
    this.engagementService.agir(this.token, action).subscribe({
      next: (statut) => { this.statut = statut; this.submitting = false; },
      error: (err) => {
        // Une coupure ne veut pas dire que l'action n'existe plus : la personne doit réessayer.
        this.errorMessage = messageEchecEnvoi(err, false) || err?.error?.error || "Cette action n'est plus disponible.";
        this.submitting = false;
      },
    });
  }
}
