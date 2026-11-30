import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, forkJoin, of } from 'rxjs';
import { map } from 'rxjs/operators';
import { environment } from '../../environments/environment';
import { DisponibiliteOffre, DisponibiliteOffrePayload } from '../shared/models/disponibilite-offre.model';

@Injectable({ providedIn: 'root' })
export class DisponibiliteOffreService {
  private apiUrl = `${environment.apiUrl}/disponibilites-offres`;

  constructor(private http: HttpClient) {}

  getByOffer(offerId: string): Observable<DisponibiliteOffre[]> {
    return this.http.get<DisponibiliteOffre[]>(`${this.apiUrl}/`, { params: { offer: offerId } });
  }

  /** GET /api/disponibilites-offres/?offer__in=<id1>,<id2>,... — ne récupère que les créneaux
   * d'un lot d'offres déjà connu (ex: celles d'une crise), jamais la table entière (27k+
   * lignes mesurées, croît avec Offer). À préférer à getAll() dès que l'appelant connaît déjà
   * les offres concernées. */
  getByOffers(offerIds: string[]): Observable<DisponibiliteOffre[]> {
    if (offerIds.length === 0) return of([]);
    // Par lots (30/11/2026) : une crise à 200 offres donnait une adresse de plus de 7 000
    // caractères, refusée par le serveur (414, adresse trop longue) — la page restait vide.
    const lots: string[][] = [];
    for (let i = 0; i < offerIds.length; i += DisponibiliteOffreService.OFFRES_PAR_LOT) {
      lots.push(offerIds.slice(i, i + DisponibiliteOffreService.OFFRES_PAR_LOT));
    }
    return forkJoin(lots.map(lot => this.http.get<DisponibiliteOffre[]>(
      `${this.apiUrl}/`, { params: { offer__in: lot.join(',') } }))).pipe(map(reponses => reponses.flat()));
  }

  /** 60 identifiants : environ 2 200 caractères d'adresse, loin des 8 Ko qu'acceptent les serveurs. */
  static readonly OFFRES_PAR_LOT = 60;

  /** @deprecated charge la table entière (voir getByOffers) — conservé uniquement pour un
   * éventuel usage futur légitime (aucun appelant restant après ce correctif). */
  getAll(): Observable<DisponibiliteOffre[]> {
    return this.http.get<DisponibiliteOffre[]>(`${this.apiUrl}/`);
  }

  create(payload: DisponibiliteOffrePayload): Observable<DisponibiliteOffre> {
    return this.http.post<DisponibiliteOffre>(`${this.apiUrl}/`, payload);
  }
}
