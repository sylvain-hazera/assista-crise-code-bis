import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

@Injectable({
  providedIn: 'root'
})
export class DossierHistoriqueService {

  private apiUrl =
    `${environment.apiUrl}/dossier-historique/`;

  constructor(
    private http: HttpClient
  ) {}

  /** La chronologie d'un dossier, ou de tous ceux d'une équipe. */
  getAll(params: { dossier: string } | { dossier__equipe: string }): Observable<any[]> {
    return this.http.get<any[]>(this.apiUrl, { params: { ...params } });
  }
}
