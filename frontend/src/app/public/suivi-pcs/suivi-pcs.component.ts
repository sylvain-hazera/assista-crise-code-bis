import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';
import { SERVEUR_INJOIGNABLE, lienInvalide, messageEchecEnvoi } from '../../shared/utils/envoi-public';

interface MessagePCS {
  commune: string;
  crise: string;
  evenement: 'PRE_ALERTE' | 'ACTIVATION' | 'SUIVI';
  detail: string;
  envoye_le: string;
  destinataire: string;
  accuse_le: string | null;
  compte_existant: boolean;
  peut_creer_compte: boolean;
}

/** Le lien d'un message automatique d'activation de PCS (05/12/2026, backend/core/diffusion_pcs.py) :
 * « bien reçu », et créer son compte pour suivre la crise en ligne. Rien ici ne conditionne
 * l'envoi des messages. */
@Component({
  selector: 'app-suivi-pcs',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './suivi-pcs.component.html',
  styleUrl: './suivi-pcs.component.scss',
})
export class SuiviPcsComponent implements OnInit {
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private api = `${environment.apiUrl}/suivi-pcs`;
  private jeton = '';

  readonly message = signal<MessagePCS | null>(null);
  readonly introuvable = signal(false);
  /** Le serveur n'a pas pu être joint : le lien n'est pas en cause, on propose de réessayer. */
  readonly injoignable = signal(false);
  readonly messageInjoignable = SERVEUR_INJOIGNABLE;
  readonly erreur = signal('');
  readonly enCours = signal(false);
  readonly compteCree = signal<{ rattache: boolean; institution: string } | null>(null);

  prenom = '';
  nom = '';

  ngOnInit(): void {
    this.jeton = this.route.snapshot.paramMap.get('jeton') || '';
    this.charger();
  }

  charger(): void {
    this.injoignable.set(false);
    this.http.get<MessagePCS>(`${this.api}/${this.jeton}/`).subscribe({
      next: (m) => this.message.set(m),
      error: (e: HttpErrorResponse) => (lienInvalide(e) ? this.introuvable : this.injoignable).set(true),
    });
  }

  bienRecu(): void {
    if (this.enCours()) return;
    this.enCours.set(true);
    this.erreur.set('');
    this.http.post<{ accuse_le: string }>(`${this.api}/${this.jeton}/bien-recu/`, {}).subscribe({
      next: (r) => {
        this.enCours.set(false);
        const m = this.message();
        if (m) this.message.set({ ...m, accuse_le: r.accuse_le });
      },
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  creerCompte(): void {
    if (!this.prenom.trim() || !this.nom.trim() || this.enCours()) return;
    this.enCours.set(true);
    this.erreur.set('');
    this.http.post<{ rattache: boolean; institution: string }>(`${this.api}/${this.jeton}/compte/`,
      { prenom: this.prenom, nom: this.nom }).subscribe({
      next: (r) => { this.enCours.set(false); this.compteCree.set(r); },
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  private echec(e: HttpErrorResponse): void {
    this.enCours.set(false);
    this.erreur.set(messageEchecEnvoi(e, false) ?? e.error?.error ?? 'L\'action n\'a pas abouti. Réessayez dans un instant.');
  }
}
