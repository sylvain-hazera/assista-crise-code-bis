import { Component, OnInit } from '@angular/core';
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
 * crise, en sept étapes. Chaque étape lit l'état réel du plan : rien ne se coche à la main, il
 * suffit de faire la chose sur l'écran indiqué et de revenir.
 */
@Component({
  selector: 'app-demarrer-plan',
  standalone: true,
  imports: [RouterLink],
  templateUrl: './demarrer-plan.component.html',
  styleUrl: './demarrer-plan.component.scss',
})
export class DemarrerPlanComponent implements OnInit {
  demarrage: Demarrage | null = null;
  erreur = '';

  constructor(private http: HttpClient) {}

  ngOnInit(): void {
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
