import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { map, Observable } from 'rxjs';
import { environment } from '../../environments/environment';
import { CandidaturesCrises, TerritoiresCrise, Crisis, CrisisPayload, DroitsCrise, MaterielEngage, ResteEnCours } from '../shared/models/crisis.model';
import { StatsResponse, PageResponse } from '../shared/models/api.model';
import { StocksComparaison } from '../shared/models/materiel-point.model';
import { geoPointToLatLng, latLngToGeoJson } from '../shared/models/geopoint.model';
import { GeolocationService } from './geolocation.service';

@Injectable({
  providedIn: 'root'
})
export class CrisisService {
  private apiUrl = `${environment.apiUrl}/crises`;

  constructor(private http: HttpClient, private geolocationService: GeolocationService) {}

  // ── LECTURE ──────────────────────────────────────────────────

  /** GET /api/crises/ */
  getAll(params?: Record<string, string>): Observable<Crisis[]> {
    return this.http
      .get<Crisis[]>(`${this.apiUrl}/`, { params: this.toParams(params) })
      .pipe(map(list => list.map(this.normalize)));
  }

  /** GET /api/crises/?validateur=<uuid> */
  getMines(email: string): Observable<Crisis[]> {
    return this.getAll({ author_email: email });
  }

  /** GET /api/crises/?ordering=-date_debut&limit=<n> */
  getRecent(limit = 5): Observable<Crisis[]> {
    return this.getAll({ ordering: '-date_debut', limit: String(limit) });
  }

  /** GET /api/crises/?page=&page_size=&... — pagination serveur, comme OfferService.searchPage. */
  searchPage(params: Record<string, string>, page: number, pageSize: number): Observable<PageResponse<Crisis>> {
    const httpParams = this.toParams({ ...params, page: String(page), page_size: String(pageSize) });
    return this.http
      .get<PageResponse<Crisis>>(`${this.apiUrl}/`, { params: httpParams })
      .pipe(map(res => ({ ...res, results: res.results.map(this.normalize) })));
  }

  /** GET /api/crises/<id>/ */
  getById(id: string): Observable<Crisis> {
    return this.http
      .get<Crisis>(`${this.apiUrl}/${id}/`)
      .pipe(map(this.normalize));
  }

  /** GET /api/crises/<id>/preview/ — 403 si pas auteur/acteur institutionnel. */
  /** Les institutions à qui s'adresser pour cette crise, collectivités en tête.
   *
   * Coordonnées de l'ORGANISATION et nom du responsable désigné, jamais ses coordonnées
   * personnelles : on passe par le standard, comme au téléphone. */
  referents(id: string): Observable<ReferentCrise[]> {
    return this.http.get<ReferentCrise[]>(`${this.apiUrl}/${id}/referents/`);
  }

  /** « Nous proposons notre aide sur cette crise. »
   *
   * Pour une institution qui n'est pas une collectivité, la proposition reste EN ATTENTE
   * jusqu'à ce qu'un régulateur de la collectivité l'accepte : c'est le mandat exigé d'une
   * association qui n'intervient pas sur délégation. Proposer deux fois renvoie 409 avec
   * l'état de la première. */
  proposerAide(id: string, themes: string[], message?: string, aides?: string[],
               equipes?: string[], materiel?: MaterielEngage[]): Observable<unknown> {
    return this.http.post(`${this.apiUrl}/${id}/proposer-aide/`, { themes, message, aides, equipes, materiel });
  }

  /** GET /api/crises/<id>/mes-droits/ — ce que l'appelant voit et peut faire sur la crise
   * (backend/core/role_crise.py) : l'écran du détail n'affiche que ce qui lui revient. */
  mesDroits(id: string): Observable<DroitsCrise> {
    return this.http.get<DroitsCrise>(`${this.apiUrl}/${id}/mes-droits/`);
  }

  /** Départements et régions, pour une crise qui dépasse une commune. */
  territoires(): Observable<TerritoiresCrise> {
    return this.http.get<TerritoiresCrise>(`${this.apiUrl}/territoires/`);
  }

  /** GET /api/crises/candidatures/ — toutes les crises en cours en France, avec la situation
   * de l'institution de l'appelant sur chacune et le catalogue des aides proposables. */
  candidatures(distance = false): Observable<CandidaturesCrises> {
    return this.http.get<CandidaturesCrises>(`${this.apiUrl}/candidatures/`, distance ? { params: { distance: '1' } } : {});
  }

  preview(id: string): Observable<Blob> {
    return this.http.get(`${this.apiUrl}/${id}/preview/`, { responseType: 'blob' });
  }

  /** GET /api/crises/stats/?[params] */
  getStats(filter?: Record<string, string>): Observable<StatsResponse> {
    return this.http.get<StatsResponse>(
      `${this.apiUrl}/stats/`,
      { params: this.toParams(filter) }
    );
  }

  // ── ÉCRITURE ─────────────────────────────────────────────────

  create(formData: FormData): Observable<Request> {
    return this.http.post<Request>(`${this.apiUrl}/`, formData);
  }
  
  update(id: string, data: Partial<Crisis>): Observable<Crisis> {
    return this.http.put<Crisis>(`${this.apiUrl}/${id}/`, data);
  }

  /** PATCH /api/crises/<id>/ — mise à jour partielle (ex: seulement `zone`). */
  patch(id: string, data: Partial<Crisis>): Observable<Crisis> {
    return this.http.patch<Crisis>(`${this.apiUrl}/${id}/`, data);
  }

  /** POST /api/crises/<id>/fusionner-zone/ — union avec la zone existante ; 400 si les tracés
   * ne se touchent pas. */
  /** POST /api/crises/<id>/declaration-radio/ — trancher une crise déclarée par radio (03/12/2026). */
  trancherDeclarationRadio(id: string, decision: 'CONFIRMER' | 'FUSIONNER' | 'REJETER', cible?: string):
      Observable<{ crise: string; declaration_radio: string }> {
    return this.http.post<{ crise: string; declaration_radio: string }>(
      `${this.apiUrl}/${id}/declaration-radio/`, cible ? { decision, cible } : { decision });
  }

  fusionnerZone(id: string, wkt: string): Observable<Crisis> {
    return this.http.post<Crisis>(`${this.apiUrl}/${id}/fusionner-zone/`, { wkt });
  }

  /** POST /api/crises/<id>/ajouter-zone/ — une zone EN PLUS de l'existant, qui peut ne pas le
   * toucher. Elle reste attachée à l'institution qui la dessine. */
  ajouterZone(id: string, wkt: string, nom: string): Observable<Crisis> {
    return this.http.post<Crisis>(`${this.apiUrl}/${id}/ajouter-zone/`, { wkt, nom });
  }

  /** DELETE /api/crises/<id>/zones-ajoutees/<zone>/ */
  retirerZoneAjoutee(id: string, zoneId: string): Observable<Crisis> {
    return this.http.delete<Crisis>(`${this.apiUrl}/${id}/zones-ajoutees/${zoneId}/`);
  }

  /** POST /api/crises/<id>/territoire-commune/ — une commune de la zone y entre en entier, ou
   * seulement par ses zones dessinées. */
  territoireCommune(id: string, code: string, partielle: boolean): Observable<Crisis> {
    return this.http.post<Crisis>(`${this.apiUrl}/${id}/territoire-commune/`, { code, partielle });
  }

  /** DELETE /api/crises/<id>/ */
  delete(id: string): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/${id}/`);
  }

  /** GET /api/crises/<id>/reste-en-cours/ — ce qui n'est pas fini, à lire avant de clore. */
  resteEnCours(id: string): Observable<ResteEnCours> {
    return this.http.get<ResteEnCours>(`${this.apiUrl}/${id}/reste-en-cours/`);
  }

  /** POST /api/crises/<id>/cloturer/ — réservé au responsable actif ou à un admin. */
  cloturer(id: string): Observable<{ status: string; end_date: string | null; autres_collectivites?: string[] }> {
    return this.http.post<{ status: string; end_date: string | null; autres_collectivites?: string[] }>(`${this.apiUrl}/${id}/cloturer/`, {});
  }

  /** POST /api/crises/<id>/reprendre/ — la crise repart chez une collectivité qui l'avait terminée. */
  reprendre(id: string): Observable<{ status: string }> {
    return this.http.post<{ status: string }>(`${this.apiUrl}/${id}/reprendre/`, {});
  }

  /** POST /api/crises/<id>/proposer-fermeture/ — la crise sera close sept jours plus tard ; les
   * personnes concernées reçoivent un lien pour se faire envoyer leur rapport. */
  proposerFermeture(id: string): Observable<{ fermeture_proposee_le: string; fermeture_prevue_le: string; personnes_prevenues: number; courriels_en_echec: number }> {
    return this.http.post<{ fermeture_proposee_le: string; fermeture_prevue_le: string; personnes_prevenues: number; courriels_en_echec: number }>(
      `${this.apiUrl}/${id}/proposer-fermeture/`, {});
  }

  annulerFermeture(id: string): Observable<{ status: string }> {
    return this.http.post<{ status: string }>(`${this.apiUrl}/${id}/annuler-fermeture/`, {});
  }

  /** POST /api/crises/<id>/reouvrir/ — réservé aux admins. */
  reouvrir(id: string): Observable<{ status: string }> {
    return this.http.post<{ status: string }>(`${this.apiUrl}/${id}/reouvrir/`, {});
  }

  /** GET /api/crises/<id>/export/ — zip multi-CSV, réservé au responsable actif ou à un admin. */
  export(id: string): Observable<Blob> {
    return this.http.get(`${this.apiUrl}/${id}/export/`, { responseType: 'blob' });
  }

  /** GET /api/crises/<id>/stocks-comparaison/ — niveau de chaque item du catalogue matériel,
   * pour chaque point de la crise (tableau comparatif entre centres). */
  getStocksComparaison(id: string): Observable<StocksComparaison> {
    return this.http.get<StocksComparaison>(`${this.apiUrl}/${id}/stocks-comparaison/`);
  }

  /** GET /api/crises/<id>/commune/ — code INSEE calculé par géocodage inverse. */
  getCommune(id: string): Observable<{ commune_code: string | null }> {
    return this.http.get<{ commune_code: string | null }>(`${this.apiUrl}/${id}/commune/`);
  }

  // ── PRIVÉ ────────────────────────────────────────────────────

  /** Extrait latitude/longitude du GeoJSON { type: "Point", coordinates: [lng, lat] }. */
  private normalize = (c: any): Crisis => {
    if (c.location?.coordinates) {
      return { ...c, ...geoPointToLatLng(c.location) };
    }
    return c;
  };

  /** Construit un FormData depuis un CrisisPayload */
  private toFormData(payload: Partial<CrisisPayload>): FormData {
    const fd = new FormData();
    if (payload.name)       fd.append('name', payload.name);
    if (payload.end_date)  fd.append('end_date', payload.end_date);
    if (payload.validator) fd.append('validator', payload.validator);

    if (payload.latitude != null && payload.longitude != null) {
      fd.append('location', latLngToGeoJson(payload.latitude, payload.longitude));
    }
    
    return fd;
  }

  private toParams(obj?: Record<string, string>): HttpParams {
    let p = new HttpParams();
    if (obj) {
      Object.entries(obj)
        .filter(([, v]) => v != null && v !== '')
        .forEach(([k, v]) => (p = p.set(k, v)));
    }
    return p;
  }
  
    buildFormData(payload: CrisisPayload, file?: File): FormData {
      const fd = new FormData();
      
      fd.append('name', payload.name);
      fd.append('type', payload.type);
      if (payload.description) {
        fd.append('description', payload.description);
      }

      if (payload.end_date) {
        fd.append('end_date', payload.end_date);
      }
      
      if (payload.validator) {
        fd.append('validator', payload.validator);
      }

      if (payload.author) {
        fd.append('validator', payload.author);
      }
      
      if (payload.latitude != null && payload.longitude != null) {
        fd.append('location', JSON.stringify({
          type: 'Point',
          coordinates: [payload.longitude, payload.latitude]
        }));
      }

      if (payload.zone_departements?.length) {
        fd.append('zone_departements', JSON.stringify(payload.zone_departements));
      }

      if (payload.zone) {
        fd.append('zone', payload.zone);
      }

      if (file) {
        fd.append('photo', file);
      }
      
      fd.append('status', 'NON_TRAITEE');
      
      return fd;
    }
}

/** Une institution engagée sur une crise, telle que `referents()` la rend. */
export interface ReferentCrise {
  institution: string;
  nom: string;
  type: string | null;
  /** Les collectivités décident : elles sont rendues en tête de liste. */
  autorite_locale: boolean;
  role_sur_la_crise: string;
  telephone: string | null;
  email: string | null;
  /** Le nom du responsable désigné, pour demander la bonne personne au standard. */
  responsable_nom: string | null;
  /** Les besoins que cette institution a déclaré pouvoir couvrir (catalogue d'atouts). */
  peut_apporter?: string[];
}
