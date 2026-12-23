import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, OnInit } from '@angular/core';
import { ActivatedRoute } from '@angular/router';

import { environment } from '../../../environments/environment';
import { SERVEUR_INJOIGNABLE, lienInvalide, messageEchecEnvoi } from '../../shared/utils/envoi-public';

export interface RemiseRapport {
  rapport: string;
  crise: string;
  /** L'adresse où part le rapport, masquée : assez pour reconnaître la sienne. */
  adresse: string;
  disponible_jusqu_au: string | null;
  deja_envoye: boolean;
  envoye?: boolean;
}

/**
 * La page du lien « Recevoir mon rapport », reçu par courriel quand la clôture d'une crise est
 * proposée. Sans compte : le lien est personnel. Le rapport part à l'adresse à laquelle le lien
 * a été envoyé, jamais à une autre ; il n'est pas affiché ici.
 */
@Component({
  selector: 'app-recevoir-rapport',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './recevoir-rapport.component.html',
  styleUrl: './recevoir-rapport.component.scss',
})
export class RecevoirRapportComponent implements OnInit {
  remise: RemiseRapport | null = null;
  chargement = true;
  envoi = false;
  erreur = '';
  /** Le serveur n'a pas pu être joint : le lien n'est pas en cause, on propose de réessayer. */
  injoignable = false;
  private adresse = '';

  constructor(private http: HttpClient, private route: ActivatedRoute) {}

  ngOnInit(): void {
    this.adresse = `${environment.apiUrl}/rapports/recevoir/${encodeURIComponent(this.route.snapshot.paramMap.get('jeton') || '')}/`;
    this.charger();
  }

  charger(): void {
    this.chargement = true;
    this.injoignable = false;
    this.erreur = '';
    this.http.get<RemiseRapport>(this.adresse).subscribe({
      next: (remise) => { this.remise = remise; this.chargement = false; },
      error: (e) => {
        this.chargement = false;
        if (lienInvalide(e)) {
          this.erreur = e?.error?.error || 'Ce lien n’est plus valable.';
        } else {
          this.injoignable = true;
          this.erreur = SERVEUR_INJOIGNABLE;
        }
      },
    });
  }

  envoyer(): void {
    if (this.envoi) return;
    this.envoi = true;
    this.erreur = '';
    this.http.post<RemiseRapport>(this.adresse, {}).subscribe({
      next: (remise) => { this.remise = remise; this.envoi = false; },
      error: (e) => { this.envoi = false; this.erreur = messageEchecEnvoi(e, false) || e?.error?.error || 'Le rapport n’a pas pu être envoyé. Réessayez dans un moment.'; },
    });
  }
}
