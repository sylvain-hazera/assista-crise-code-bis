import { Component, OnDestroy, OnInit } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { RouterLink } from '@angular/router';

import { environment } from '../../../environments/environment';

/** Une étape du parcours, telle que la sert /api/demarrage-pcs/ (backend/core/demarrage_pcs.py). */
export interface EtapeDemarrage {
  code: string;
  titre: string;
  pourquoi: string;
  minutes: number;
  route: string;
  fait: boolean;
  reste: string;
  /** Une étape faite peut dire son état réel (alertes automatiques : combien sont actives). */
  etat?: string;
}

/** Une étape de la préparation des données publiques de la commune (backend/core/amorcage_commune.py). */
export interface EtapeAmorcage {
  code: string;
  libelle: string;
  statut?: 'EN_ATTENTE' | 'EN_COURS' | 'TERMINEE' | 'ECHEC';
  erreur?: string;
  erreurs?: string[];
}

export interface AmorcageCommune {
  id: string;
  debut: string;
  fin: string | null;
  interrompu: boolean;
  etapes: EtapeAmorcage[];
}

export interface Demarrage {
  collectivite: string;
  etapes: EtapeDemarrage[];
  faites: number;
  minutes_restantes: number;
  manques_plan_complet: number;
}

/**
 * Démarrer mon plan en une heure (12/12/2026) : le minimum pour tenir une première nuit de
 * crise, en huit étapes. Chaque étape lit l'état réel du plan : rien ne se coche à la main, il
 * suffit de faire la chose sur l'écran indiqué et de revenir.
 */
@Component({
  selector: 'app-demarrer-plan',
  standalone: true,
  imports: [RouterLink],
  templateUrl: './demarrer-plan.component.html',
  styleUrl: './demarrer-plan.component.scss',
})
export class DemarrerPlanComponent implements OnInit, OnDestroy {
  demarrage: Demarrage | null = null;
  erreur = '';
  /** undefined : pas une mairie (ou pas encore lu) ; null : jamais préparée. */
  amorcage: AmorcageCommune | null | undefined = undefined;
  envoi = false;
  private minuterie: ReturnType<typeof setTimeout> | null = null;
  private readonly urlAmorcage = `${environment.apiUrl}/demarrage-pcs/amorcage/`;

  constructor(private http: HttpClient) {}

  ngOnDestroy(): void {
    if (this.minuterie) clearTimeout(this.minuterie);
  }

  get enCours(): boolean {
    return !!this.amorcage && !this.amorcage.fin && !this.amorcage.interrompu;
  }

  /** Préparation des données publiques : lue au chargement, relue tant qu'elle tourne. */
  lireAmorcage(): void {
    this.http.get<{ amorcage: AmorcageCommune | null }>(this.urlAmorcage).subscribe({
      next: r => { this.amorcage = r.amorcage; this.suivre(); },
      error: () => this.amorcage = undefined,
    });
  }

  preparer(): void {
    this.envoi = true;
    this.http.post<{ amorcage: AmorcageCommune | null }>(this.urlAmorcage, {}).subscribe({
      next: r => { this.envoi = false; this.amorcage = r.amorcage; this.suivre(); },
      error: () => this.envoi = false,
    });
  }

  private suivre(): void {
    if (this.minuterie) clearTimeout(this.minuterie);
    if (this.enCours) this.minuterie = setTimeout(() => this.lireAmorcage(), 10000);
  }

  ngOnInit(): void {
    this.lireAmorcage();
    this.http.get<Demarrage>(`${environment.apiUrl}/demarrage-pcs/`).subscribe({
      next: d => this.demarrage = d,
      error: err => this.erreur = err?.error?.detail || "L'état du plan n'a pas pu être lu.",
    });
  }

  /** La première étape qui reste : c'est elle qu'on propose de faire maintenant. */
  get prochaine(): EtapeDemarrage | undefined {
    return this.demarrage?.etapes.find(e => !e.fait);
  }
}
