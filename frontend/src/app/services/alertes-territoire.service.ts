import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

/** Alertes déclarées pour tout un territoire (19/12/2026, Nouvelle-Calédonie ; 21/12 tout
 * l'outre-mer) : phases cycloniques et alertes tsunami, déclarées par l'autorité du territoire. */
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
  /** Les phases du territoire, dans l'ordre : elles changent d'un bassin à l'autre, et la
   * Guyane ou Saint-Pierre-et-Miquelon n'ont pas de cyclone. */
  niveaux: Partial<Record<NatureAlerteTerritoire, NiveauAlerteTerritoire[]>>;
  /** Les communes du territoire (21/12/2026). */
  communes?: { code: string; nom: string }[];
  /** Les territoires d'outre-mer, pour le choix d'un administrateur de la plateforme. */
  territoires?: { code: string; nom: string }[];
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
