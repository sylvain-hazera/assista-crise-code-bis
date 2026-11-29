import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { CelluleCrise, MessageUrgent } from '../shared/models/cellule-crise.model';

@Injectable({ providedIn: 'root' })
export class CelluleCriseService {

  constructor(private http: HttpClient) {}

  get(criseId: string): Observable<CelluleCrise> {
    return this.http.get<CelluleCrise>(`${environment.apiUrl}/crises/${criseId}/cellule/`);
  }

  urgences(criseId: string): Observable<MessageUrgent[]> {
    return this.http.get<MessageUrgent[]>(`${environment.apiUrl}/crises/${criseId}/cellule/urgences/`);
  }
}
