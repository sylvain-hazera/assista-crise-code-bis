import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

@Injectable({ providedIn: 'root' })
export class ExportSignalementsService {
  constructor(private http: HttpClient) {}

  /** GET /api/signalements/export/ : toutes les fiches retenues par les filtres, avec coordonnées. */
  exporter(params: Record<string, string>): Observable<Blob> {
    return this.http.get(`${environment.apiUrl}/signalements/export/`, { params, responseType: 'blob' });
  }
}
