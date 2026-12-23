import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';

@Injectable({
  providedIn: 'root'
})
export class RecherchePersonneCommentaireService {

  private apiUrl =
    '/api/recherches-personnes-commentaires/';

  constructor(
    private http: HttpClient
  ) {}

  /** Les commentaires d'une recherche (ou tous, sans identifiant). */
  getAll(rechercheId?: string) {
    return this.http.get<any[]>(
      this.apiUrl,
      rechercheId ? { params: { recherche: rechercheId } } : {}
    );
  }

  create(data: any) {
    return this.http.post(
      this.apiUrl,
      data
    );
  }
}
