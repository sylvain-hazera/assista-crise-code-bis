import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { environment } from '../../environments/environment';

/** Une lecture rendue par la relève groupée : son statut HTTP et son corps, tels qu'en direct. */
export interface LectureGroupee { chemin: string; statut: number; corps: unknown }

/**
 * Relève groupée (30/11/2026) : plusieurs lectures en une seule requête
 * (POST /api/releve-groupee/, voir backend core/releve_groupee.py). Le pare-feu du serveur coûte
 * environ 1 ms par requête, quelle qu'elle soit : le pilotage, qui relit huit choses toutes les
 * 30 s, n'en envoie plus qu'une. Les chemins sont relatifs à /api/ (« cellule/etat/?crise=… »).
 */
@Injectable({ providedIn: 'root' })
export class ReleveGroupeeService {
  private http = inject(HttpClient);

  lire(chemins: string[]): Observable<LectureGroupee[]> {
    return this.http.post<{ reponses: LectureGroupee[] }>(`${environment.apiUrl}/releve-groupee/`, { chemins })
      .pipe(map(r => r.reponses));
  }
}
