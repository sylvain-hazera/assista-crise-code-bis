import { Component, OnDestroy, OnInit } from '@angular/core';
import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';

import { environment } from '../../../environments/environment';

/** Une source de données externe relevée par le serveur (backend/core/sante_sources.py). */
export interface SanteSource {
  code: string;
  libelle: string;
  fournisseur: string;
  en_continu: boolean;
  intervalle_s: number;
  perime_apres_s: number;
  dernier_succes: string | null;
  dernier_essai: string | null;
  age_s: number | null;
  lignes: number;
  erreur: string;
  etat: 'OK' | 'ECHEC_RECENT' | 'PERIMEE' | 'JAMAIS';
}

export interface TableauSources {
  genere_le: string;
  sources: SanteSource[];
  compte: Record<SanteSource['etat'], number>;
  cle_meteo_france_jours: number | null;
}

/**
 * Santé des sources (12/12/2026) : quand chaque source externe (Météo-France, Vigicrues,
 * Hub'Eau, Bison Futé…) a été relevée pour la dernière fois, et si sa copie est encore fiable.
 * Une vigilance figée se voit ici dans la journée, pas le jour où l'on en a besoin. Rechargée
 * toutes les minutes tant que la page est ouverte.
 */
@Component({
  selector: 'app-sante-sources',
  standalone: true,
  imports: [DatePipe],
  templateUrl: './sante-sources.component.html',
  styleUrl: './sante-sources.component.scss',
})
export class SanteSourcesComponent implements OnInit, OnDestroy {
  tableau: TableauSources | null = null;
  erreur = '';
  private minuterie?: ReturnType<typeof setInterval>;

  readonly libellesEtat: Record<SanteSource['etat'], string> = {
    PERIMEE: 'Périmée', JAMAIS: 'Jamais relevée', ECHEC_RECENT: 'Dernier essai raté', OK: 'À jour',
  };

  constructor(private http: HttpClient) {}

  ngOnInit(): void {
    this.charger();
    this.minuterie = setInterval(() => this.charger(), 60_000);
  }

  ngOnDestroy(): void {
    if (this.minuterie) { clearInterval(this.minuterie); }
  }

  charger(): void {
    this.http.get<TableauSources>(`${environment.apiUrl}/sante-sources/`).subscribe({
      next: t => { this.tableau = t; this.erreur = ''; },
      error: () => { this.erreur = "Impossible de lire l'état des sources."; },
    });
  }

  /** « 4 min », « 3 h 10 », « 2 j » : l'ordre de grandeur suffit. */
  duree(secondes: number | null): string {
    if (secondes === null) { return '—'; }
    if (secondes < 90) { return `${secondes} s`; }
    const minutes = Math.round(secondes / 60);
    if (minutes < 90) { return `${minutes} min`; }
    const heures = Math.floor(minutes / 60);
    if (heures < 48) { const reste = minutes % 60; return reste ? `${heures} h ${String(reste).padStart(2, '0')}` : `${heures} h`; }
    return `${Math.round(heures / 24)} j`;
  }

  get aSurveiller(): number {
    const c = this.tableau?.compte;
    return c ? c.PERIMEE + c.JAMAIS : 0;
  }
}
