import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, of } from 'rxjs';
import { map } from 'rxjs/operators';
import { departementsLocaux, estCodeLocal } from '../../shared/utils/territoire';

export interface Departement {
  code: string;
  name: string;
}

export interface Commune {
  code: string;
  name: string;
  codeDepartement: string;
  codesPostaux: string[];
}

export interface RisqueDetail {
  num_risque: string;
  libelle_risque_long: string;
  zone_sismicite: string | null;
}

export interface RisqueCommune {
  code_insee: string;
  libelle_commune: string;
  risques_detail: RisqueDetail[];
  response_code: number;
  message: string | null;
}

export interface GeoRisquesResponse {
  results: number;
  page: number;
  total_pages: number;
  data: RisqueCommune[];
  next: string | null;
  previous: string | null;
}

export interface DicrimInfo {
  annee_publication: string;
  code_insee: string;
  libelle_commune: string;
}

export interface DicrimResponse {
  results: number;
  page: number;
  total_pages: number;
  data: DicrimInfo[];
  response_code: number;
  message: string | null;
}

export interface TimInfo {
  date_transmission: string;
  code_insee: string;
  libelle_commune: string;
}

export interface TimResponse {
  results: number;
  page: number;
  total_pages: number;
  data: TimInfo[];
  response_code: number;
  message: string | null;
}

@Injectable({
  providedIn: 'root'
})
export class GouvApiService {
  private readonly GEO_API_URL = 'https://geo.api.gouv.fr';
  private readonly GEORISQUES_API_URL = 'https://georisques.gouv.fr/api/v1';

  constructor(private http: HttpClient) {}

  /**
   * Récupère la liste de tous les départements français
   */
  getDepartements(): Observable<Departement[]> {
    // Nouvelle-Calédonie (19/12/2026) : absente de la liste des départements de geo.api.gouv.fr
    // (qui sert pourtant ses communes), ajoutée depuis le territoire.
    return this.http.get<any[]>(`${this.GEO_API_URL}/departements`)
      .pipe(map(deps => [
        ...deps.map(d => ({ code: d.code, name: d.nom })),
        ...departementsLocaux().filter(l => !deps.some(d => d.code === l.code))
          .map(l => ({ code: l.code, name: l.nom })),
      ]));
  }

  /**
   * Récupère la liste des communes d'un département
   * @param codeDept Code du département (ex: "33", "75")
   */
  getCommunesByDepartement(codeDept: string): Observable<Commune[]> {
    return this.http.get<any[]>(
      `${this.GEO_API_URL}/departements/${codeDept}/communes`
    ).pipe(map(communes => communes.map(c => ({
      code: c.code,
      name: c.nom,
      codeDepartement: c.codeDepartement,
      codesPostaux: c.codesPostaux
    }))));
  }

  /**
   * Récupère les risques majeurs et informations PCS/DICRIM d'une commune
   * @param codeInsee Code INSEE de la commune (ex: "33063" pour Bordeaux)
   */
  getRisquesByCommune(codeInsee: string): Observable<GeoRisquesResponse> {
    if (estCodeLocal(codeInsee)) { return of(GouvApiService.vide<GeoRisquesResponse>(codeInsee)); }
    return this.http.get<GeoRisquesResponse>(
      `${this.GEORISQUES_API_URL}/gaspar/risques`,
      { params: { code_insee: codeInsee } }
    );
  }

  /**
   * Récupère les informations DICRIM (Document d'Information Communal sur les Risques Majeurs)
   * @param codeInsee Code INSEE de la commune
   */
  getDicrimByCommune(codeInsee: string): Observable<DicrimResponse> {
    if (estCodeLocal(codeInsee)) { return of(GouvApiService.vide<DicrimResponse>(codeInsee)); }
    return this.http.get<DicrimResponse>(
      `${this.GEORISQUES_API_URL}/gaspar/dicrim`,
      { params: { code_insee: codeInsee } }
    );
  }

  /**
   * Récupère les informations TIM (Transmission d'Information au Maire) qui contient les infos PCS
   * @param codeInsee Code INSEE de la commune
   */
  getTimByCommune(codeInsee: string): Observable<TimResponse> {
    if (estCodeLocal(codeInsee)) { return of(GouvApiService.vide<TimResponse>(codeInsee)); }
    return this.http.get<TimResponse>(
      `${this.GEORISQUES_API_URL}/gaspar/tim`,
      { params: { code_insee: codeInsee } }
    );
  }

  /** Géorisques ne couvre pas la Nouvelle-Calédonie (19/12/2026) : réponse vide, sans appel. */
  private static vide<T>(codeInsee: string): T {
    return { results: 0, page: 1, total_pages: 0, data: [], response_code: 200,
      message: 'Données Géorisques non disponibles pour ce territoire', code_insee: codeInsee } as unknown as T;
  }
}
