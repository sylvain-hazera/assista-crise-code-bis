import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

/** Une ligne de la matrice : ce qu'une structure à accès limité peut faire d'un domaine. */
export interface LigneMatriceAcces {
  domaine: string;
  libelle: string;
  niveau: 'OUI' | 'ACCORD' | 'NON';
  niveau_libelle: string;
  comment: string;
}

export interface MatriceAcces {
  matrice: LigneMatriceAcces[];
  familles: { code: string; libelle: string }[];
  mes_institutions: { id: string; nom: string; famille: string }[];
  domaines_fermes: string[];
  peut_ouvrir_un_domaine: boolean;
  peut_ouvrir_un_point: boolean;
}

export interface OuvertureAcces {
  id: string;
  institution: string;
  institution_nom: string;
  domaine: string;
  domaine_libelle: string;
  point: string | null;
  point_nom: string;
  motif: string;
  date_fin: string | null;
  active: boolean;
  echue: boolean;
  accordee_par: string;
  accordee_au_nom_de: string;
  date_creation: string;
}

export interface ChoixOuverture {
  structures: { id: string; nom: string; type: string }[];
  points: { id: string; nom: string; crise: string }[];
}

export interface NouvelleOuverture {
  institution: string;
  domaine: string;
  point?: string | null;
  motif: string;
  date_fin?: string | null;
}

/** Accès institutionnel limité (backend/core/acces_limite.py). */
@Injectable({ providedIn: 'root' })
export class AccesLimiteService {
  private readonly url = `${environment.apiUrl}/acces-limite/`;

  constructor(private http: HttpClient) {}

  matrice(): Observable<MatriceAcces> { return this.http.get<MatriceAcces>(this.url); }
  choix(): Observable<ChoixOuverture> { return this.http.get<ChoixOuverture>(`${this.url}choix/`); }
  ouvertures(): Observable<OuvertureAcces[]> { return this.http.get<OuvertureAcces[]>(`${this.url}ouvertures/`); }
  ouvrir(o: NouvelleOuverture): Observable<OuvertureAcces> {
    return this.http.post<OuvertureAcces>(`${this.url}ouvertures/`, o);
  }
  retirer(id: string): Observable<OuvertureAcces> {
    return this.http.post<OuvertureAcces>(`${this.url}ouvertures/${id}/retirer/`, {});
  }
}
