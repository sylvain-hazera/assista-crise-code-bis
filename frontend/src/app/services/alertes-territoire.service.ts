import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

/** Alertes déclarées pour tout un territoire (19/12/2026, Nouvelle-Calédonie) : phases
 * cycloniques et alertes tsunami, déclarées par la sécurité civile du territoire. */
export type NatureAlerteTerritoire = 'CYCLONE' | 'TSUNAMI';

export interface NiveauAlerteTerritoire {
  code: string;
  libelle: string;
  rang: number;
}

export interface EtapeAlerteTerritoire {
  niveau: string;
  le: string;
  par: string;
  message: string;
}

export interface AlerteTerritoire {
  id: string;
  territoire: string;
  nature: NatureAlerteTerritoire;
  niveau: string;
  libelle: string;
  rang: number;
  nom: string;
  communes: string[];
  message: string;
  consigne: string;
  declaree_par: string;
  declaree_le: string;
  modifiee_le: string;
  levee_le: string | null;
  historique: EtapeAlerteTerritoire[];
}

export interface AlertesTerritoire {
  territoire: string;
  peut_declarer: boolean;
  niveaux: Record<NatureAlerteTerritoire, NiveauAlerteTerritoire[]>;
  en_cours: AlerteTerritoire[];
  levees: AlerteTerritoire[];
}

export interface DeclarationAlerteTerritoire {
  territoire: string;
  nature: NatureAlerteTerritoire;
  niveau: string;
  nom?: string;
  communes?: string[];
  message?: string;
  /** Id d'une alerte en cours : change sa phase (niveau « LEVEE » pour la lever). */
  alerte?: string;
}

@Injectable({ providedIn: 'root' })
export class AlertesTerritoireService {
  private http = inject(HttpClient);
  private api = `${environment.apiUrl}/territoire/alertes/`;

  lister(territoire: string): Observable<AlertesTerritoire> {
    return this.http.get<AlertesTerritoire>(this.api, { params: new HttpParams().set('territoire', territoire) });
  }

  declarer(saisie: DeclarationAlerteTerritoire): Observable<AlerteTerritoire> {
    return this.http.post<AlerteTerritoire>(this.api, saisie);
  }
}
