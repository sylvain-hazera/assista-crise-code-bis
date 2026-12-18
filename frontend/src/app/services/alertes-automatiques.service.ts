import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

/** Les alertes automatiques d'une collectivité (backend/core/alertes_naturelles.py, 24/11/2026). */
export interface RegleAlerte {
  id: string;
  actif: boolean;
  seuils: Record<string, number>;
  email: boolean;
  radio_si_exceptionnel: boolean;
  silence_nuit: boolean;
  destinataires: 'CONTACTS' | 'PRINCIPAUX';
  modifie_le?: string;
}

export interface PhenomeneAlerte {
  code: string;
  libelle: string;
  famille: string;
  unite: string;
  conseille: Record<string, number>;
  minimum: number;
  maximum: number;
  pas: number;
  radio_possible: boolean;
  reglages: Record<string, { defaut: number; minimum: number; maximum: number }>;
  echelle: Record<string, string>;
  source: { source?: string; releve_le?: string | null; perime?: boolean };
  regle: RegleAlerte | null;
  derniere_alerte: string | null;
}

export interface AlerteNaturelle {
  id: string;
  phenomene: string;
  phenomene_libelle: string;
  famille: string;
  niveau: 'ALERTE' | 'EXCEPTIONNEL';
  valeur: number | null;
  unite: string;
  titre: string;
  detail: string;
  latitude: number | null;
  longitude: number | null;
  emise_le: string;
  bilan: { personnes?: number; courriels?: number; radio?: number };
  institution: string;
  crise: string | null;
  crise_nom: string | null;
  campagne: string | null;
  type_crise: string;
  /** Ce qui a réellement été relevé, une ligne par fait (18/12/2026). */
  declencheurs?: string[];
  /** Le tempo : « Détecté à l'instant (relevé de 10h40) », « Prévu dans 3 h, vers 15h00 ». */
  quand?: string;
  /** Ce qui déclenche, en une phrase : le signe de violence, sinon la mesure qui franchit le seuil. */
  cause?: string;
  /** Pourquoi ce niveau : la valeur relevée face aux seuils de la règle (alerte ouverte seulement). */
  pourquoi?: string;
  /** La carte du phénomène à l'heure de l'alerte (alerte ouverte, ou couche de la grande carte). */
  carte?: CarteAlerte | null;
  a_une_carte?: boolean;
}

/** GeoJSON gardé avec l'alerte ; `role` : couloir, contour, trace, centre, sous_la_pluie,
 * atteinte, perimetre. */
export interface CarteAlerte extends GeoJSON.FeatureCollection {
  cellule?: string;
  zone?: string;
  heure_image?: string | null;
}

export interface MatriceAlertes {
  institution: { id: string; nom: string };
  choix: { id: string; nom: string }[];
  perimetre: { niveau: string; code: string; communes: number } | null;
  phenomenes: PhenomeneAlerte[];
  alertes: AlerteNaturelle[];
}

export interface PreremplissageCrise {
  type: string;
  titre: string;
  description: string;
  latitude: number | null;
  longitude: number | null;
  institution: string;
}

@Injectable({ providedIn: 'root' })
export class AlertesAutomatiquesService {
  private api = `${environment.apiUrl}/alertes-automatiques`;

  constructor(private http: HttpClient) {}

  matrice(institution?: string | null): Observable<MatriceAlertes> {
    const params = institution ? new HttpParams().set('institution', institution) : undefined;
    return this.http.get<MatriceAlertes>(`${this.api}/`, { params });
  }

  enregistrer(institution: string, phenomene: string, regle: Partial<RegleAlerte>): Observable<RegleAlerte> {
    return this.http.post<RegleAlerte>(`${this.api}/regle/`, { institution, phenomene, ...regle });
  }

  toutes(institution: string, actif: boolean): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/toutes/`, { institution, actif });
  }

  /** Les alertes récentes des collectivités de l'appelant, avec leur carte (grande carte). */
  surLaCarte(heures = 24): Observable<{ heures: number; alertes: AlerteNaturelle[] }> {
    return this.http.get<{ heures: number; alertes: AlerteNaturelle[] }>(`${this.api}/carte/`, { params: { heures } });
  }

  alerte(id: string): Observable<AlerteNaturelle> {
    return this.http.get<AlerteNaturelle>(`${this.api}/${id}/`);
  }

  preremplirCrise(id: string): Observable<PreremplissageCrise> {
    return this.http.get<PreremplissageCrise>(`${this.api}/${id}/crise/`);
  }

  relierCrise(id: string, crise: string): Observable<AlerteNaturelle> {
    return this.http.post<AlerteNaturelle>(`${this.api}/${id}/crise/`, { crise });
  }

  demanderDisponibilites(id: string): Observable<AlerteNaturelle & { campagne_creee: boolean }> {
    return this.http.post<AlerteNaturelle & { campagne_creee: boolean }>(`${this.api}/${id}/disponibilites/`, {});
  }
}
