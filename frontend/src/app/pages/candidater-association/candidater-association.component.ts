import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { environment } from '../../../environments/environment';
import { AuthService } from '../../auth/services/auth.service';

interface AssociationAnnuaire { id: string; nom: string; commune_nom: string; agreee?: boolean; }
interface MaCandidature {
  id: string; institution: string; institution_nom: string; etape: string; etape_libelle: string;
  date_demande: string; motif_refus: string | null;
}

/**
 * Rejoindre une association déjà inscrite, avec le compte qu'on a (15/12/2026). On la choisit
 * dans l'annuaire (département, commune du siège), ou on arrive par le lien d'invitation de son
 * bureau. Rien n'est accordé ici : une candidature part au bureau, qui est prévenu et décide.
 */
@Component({
  selector: 'app-candidater-association',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './candidater-association.component.html',
  styleUrl: './candidater-association.component.scss',
})
export class CandidaterAssociationComponent implements OnInit {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(AuthService);
  private readonly route = inject(ActivatedRoute, { optional: true });

  private readonly urlAnnuaire = `${environment.apiUrl}/associations/annuaire/`;
  private readonly urlCandidatures = `${environment.apiUrl}/candidatures-association/`;

  connecte = false;
  jeton = '';
  invitation: AssociationAnnuaire | null = null;
  invitationInvalide = false;

  departements: { code: string; nom: string; nombre: number }[] = [];
  communes: { code: string; nom: string; nombre: number }[] = [];
  associations: AssociationAnnuaire[] = [];
  departement = '';
  commune = '';
  associationId = '';
  message = '';

  mesCandidatures: MaCandidature[] = [];
  envoi = false;
  succes = '';
  erreur = '';

  ngOnInit(): void {
    this.connecte = this.auth.isLoggedIn();
    this.jeton = this.route?.snapshot?.queryParamMap?.get('invitation') || '';
    if (this.jeton) {
      this.http.get<{ association: AssociationAnnuaire }>(`${environment.apiUrl}/associations/invitation/`,
        { params: { jeton: this.jeton } }).subscribe({
        next: (r) => this.invitation = r.association,
        error: () => this.invitationInvalide = true,
      });
    }
    this.http.get<{ departements: { code: string; nom: string; nombre: number }[] }>(this.urlAnnuaire)
      .subscribe({ next: (r) => this.departements = r.departements || [], error: () => undefined });
    if (this.connecte) this.chargerMesCandidatures();
  }

  get retourApresConnexion(): string {
    return this.jeton ? `/candidater-association?invitation=${encodeURIComponent(this.jeton)}` : '/candidater-association';
  }

  chargerMesCandidatures(): void {
    this.http.get<MaCandidature[] | { results: MaCandidature[] }>(this.urlCandidatures).subscribe({
      next: (r) => this.mesCandidatures = Array.isArray(r) ? r : (r.results ?? []),
      error: () => this.mesCandidatures = [],
    });
  }

  choisirDepartement(code: string): void {
    this.departement = code;
    this.commune = '';
    this.communes = [];
    this.associations = [];
    this.associationId = '';
    if (!code) return;
    this.http.get<{ communes: { code: string; nom: string; nombre: number }[] }>(this.urlAnnuaire, { params: { departement: code } })
      .subscribe({ next: (r) => this.communes = r.communes || [], error: () => undefined });
  }

  choisirCommune(code: string): void {
    this.commune = code;
    this.associations = [];
    this.associationId = '';
    if (!code) return;
    this.http.get<{ associations: AssociationAnnuaire[] }>(this.urlAnnuaire, { params: { commune: code } })
      .subscribe({
        next: (r) => {
          this.associations = r.associations || [];
          if (this.associations.length === 1) this.associationId = this.associations[0].id;
        },
        error: () => undefined,
      });
  }

  /** Une candidature déjà en cours (ou acceptée) pour cette association. */
  enCours(institutionId: string | undefined): MaCandidature | undefined {
    return this.mesCandidatures.find(c => c.institution === institutionId && c.etape !== 'REFUSE');
  }

  envoyer(): void {
    this.succes = this.erreur = '';
    const parInvitation = !!this.invitation;
    if (!parInvitation && !this.associationId) {
      this.erreur = 'Choisissez l\'association dans l\'annuaire.';
      return;
    }
    this.envoi = true;
    const message = this.message.trim() || undefined;
    const requete = parInvitation
      ? this.http.post<MaCandidature>(`${this.urlCandidatures}rejoindre/`, { jeton: this.jeton, message })
      : this.http.post<MaCandidature>(this.urlCandidatures, { institution: this.associationId, message_candidat: message });
    requete.subscribe({
      next: (c) => {
        this.envoi = false;
        this.succes = `Candidature envoyée à ${c.institution_nom || 'l\'association'}. Son bureau est prévenu et vous répond ici.`;
        this.message = '';
        this.chargerMesCandidatures();
      },
      error: (err) => {
        this.envoi = false;
        this.erreur = err?.error?.error || err?.error?.detail || err?.error?.institution
          || 'La candidature n\'a pas pu être envoyée.';
      },
    });
  }
}
