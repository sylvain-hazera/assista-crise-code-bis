import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface CorrespondancesRecherche {
  correspondances: { id: string; date_declaration: string; situation_libelle: string; centre_accueil_nom: string | null }[];
  /** Le nombre de déclarations au même nom hors de mon territoire. */
  hors_territoire: number;
}

@Injectable({
  providedIn: 'root'
})
export class RecherchePersonneService {

  private apiUrl = '/api/recherches-personnes/';

  constructor(
    private http: HttpClient
  ) {}

  getAll(): Observable<any[]> {
    return this.http.get<any[]>(this.apiUrl);
  }

  getById(id: string): Observable<any> {
    return this.http.get<any>(
      `${this.apiUrl}${id}/`
    );
  }

  create(data: FormData): Observable<any> {
    return this.http.post(
      this.apiUrl,
      data
    );
  }

  update(
    id: string,
    data: any
  ): Observable<any> {
    return this.http.patch(
      `${this.apiUrl}${id}/`,
      data
    );

  }

  archiver(
    id: string
  ): Observable<any> {
 
    return this.http.post(
      `${this.apiUrl}${id}/archiver/`,
      {}
     );
  }

  retrouver(
    id: string
  ): Observable<any> {
  
    return this.http.post(
      `${this.apiUrl}${id}/retrouver/`,
      {}
    );

  }

  lecture(id: string) {
    return this.http.post(
      `${this.apiUrl}${id}/lecture/`,
      {}
    );
  }

  acquitter(id: string) {
    return this.http.post(
      `${this.apiUrl}${id}/acquitter/`,
      {}
    );
  }

  /** GET .../mes-recherches/ — les fiches que j'ai déposées. */
  mesRecherches(): Observable<{ id: string; prenom: string; nom: string; statut: string }[]> {
    return this.http.get<{ id: string; prenom: string; nom: string; statut: string }[]>(`${this.apiUrl}mes-recherches/`);
  }

  /** GET .../<id>/correspondances/ — déclarations « en sécurité » au même nom, à vérifier. */
  correspondances(id: string): Observable<CorrespondancesRecherche> {
    return this.http.get<CorrespondancesRecherche>(`${this.apiUrl}${id}/correspondances/`);
  }

  /** GET /api/recherches-personnes/<id>/preview/ — 403 si pas créateur/institutionnel. */
  preview(id: string): Observable<Blob> {
    return this.http.get(`${this.apiUrl}${id}/preview/`, { responseType: 'blob' });
  }

}




