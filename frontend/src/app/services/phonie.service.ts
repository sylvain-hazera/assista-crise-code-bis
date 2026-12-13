import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { ReglagePhonie } from '../shared/models/team.model';

/** Plan de canaux phonie d'une institution (13/12/2026, backend core/views_phonie.py). */
export interface UnitePhonie extends ReglagePhonie {
  detaille: string;
  avertissements: string[];
}

export interface EquipePhonie extends UnitePhonie {
  id: string;
  nom: string;
  indicatif: string;
  couleur: string;
  peut_modifier: boolean;
}

export interface ConflitPhonie {
  gravite: 'erreur' | 'attention';
  systeme: 'PMR446' | 'CB';
  canal: number;
  noms: string[];
  texte: string;
}

export interface PlanPhonie {
  institutions: { id: string; nom: string }[];
  institution: { id: string; nom: string; commune_code: string };
  peut_modifier: boolean;
  cellule: UnitePhonie;
  equipes: EquipePhonie[];
  conflits: ConflitPhonie[];
  tables: {
    pmr446: { canal: number; frequence_mhz: number }[];
    ctcss: { code: number; hz: number }[];
    cb: { canal: number; frequence_mhz: number; reserve: string | null }[];
    modulations: { code: string; libelle: string }[];
  };
}

export interface SaisiePhonie {
  phonie_pmr446_canal?: number | null;
  phonie_pmr446_code?: number;
  phonie_cb_canal?: number | null;
  phonie_cb_modulation?: string;
}

@Injectable({ providedIn: 'root' })
export class PhonieService {
  private readonly http = inject(HttpClient);
  private readonly url = `${environment.apiUrl}/phonie/plan`;

  plan(institution?: string): Observable<PlanPhonie> {
    const params = institution ? new HttpParams().set('institution', institution) : undefined;
    return this.http.get<PlanPhonie>(`${this.url}/`, { params });
  }

  proposer(institution: string): Observable<PlanPhonie> {
    return this.http.post<PlanPhonie>(`${this.url}/proposer/`, { institution });
  }

  cellule(institution: string, saisie: SaisiePhonie): Observable<PlanPhonie> {
    return this.http.patch<PlanPhonie>(`${this.url}/cellule/`, { institution, ...saisie });
  }
}
