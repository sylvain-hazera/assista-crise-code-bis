import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

export type Catalogue = 'competences' | 'materiels-catalogue';

/** Entrée ajoutée à la volée pendant une crise, en attente de l'administrateur. */
export interface EntreeAValider {
  id: string;
  nom: string;
  usages: number;
  institution: string | null;
  crise: string | null;
  crise_en_cours: boolean;
}

@Injectable({ providedIn: 'root' })
export class CatalogueAValiderService {
  private http = inject(HttpClient);

  liste(catalogue: Catalogue): Observable<EntreeAValider[]> {
    return this.http.get<EntreeAValider[]>(`${environment.apiUrl}/${catalogue}/a-valider/`);
  }
  garder(catalogue: Catalogue, id: string): Observable<unknown> {
    return this.http.post(`${environment.apiUrl}/${catalogue}/${id}/garder/`, {});
  }
  fusionner(catalogue: Catalogue, id: string, vers: string): Observable<unknown> {
    return this.http.post(`${environment.apiUrl}/${catalogue}/${id}/fusionner/`, { vers });
  }
  retirer(catalogue: Catalogue, id: string): Observable<unknown> {
    return this.http.post(`${environment.apiUrl}/${catalogue}/${id}/retirer/`, {});
  }
}
