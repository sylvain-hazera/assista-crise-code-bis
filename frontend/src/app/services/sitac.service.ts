import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import type { Geometry, LineString, Point, Polygon } from 'geojson';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

export type FormeSitac = 'ZONE' | 'LIGNE' | 'POINT';
export type EtatSitac = 'PREVU' | 'EN_PLACE';
export type SourcePosition = 'TELEPHONE' | 'POSEE' | 'POINT' | 'INTERVENTION' | 'INCONNUE';

export interface GenreSitac {
  code: string; libelle: string; forme: FormeSitac; couleur: string; sigle: string;
  /** Peut devenir un signalement (route barrée, zone inondée…), et le devient sans qu'on le demande. */
  publiable: boolean; publie_d_office: boolean;
}

export interface ObjetSitac {
  id: string; genre: string; genre_libelle: string; forme: FormeSitac; couleur: string; sigle: string;
  geometrie: Polygon | LineString | Point; libelle: string; note: string; responsable: string; canal: string;
  etat: EtatSitac; etat_libelle: string; equipe: string | null; publie: boolean; institution: string;
  cree_le: string; modifie_le: string; modifiable: boolean;
}

export interface MoyenEngage {
  id: string; nom: string; institution: string; institution_id: string | null; effectif: number; vehicules: string[];
  dossiers: number; statut: 'EN_INTERVENTION' | 'DISPONIBLE'; mission: string;
  position: [number, number] | null; source: SourcePosition; source_libelle: string; horodatage: string | null; pose: string | null;
  /** Sur la carte générale seulement. */
  crise?: string; crise_id?: string;
}

export interface PointSitac { id: string; nom: string; type: string; position: [number, number]; ouvert: boolean; }

export interface SignalementSitac {
  id: string; emoji: string; genre: string; libelle: string; note: string; source: string;
  position: [number, number]; cree_le: string; route: boolean;
}

/** Une demande d'aide ouverte : rien qui nomme la personne, le reste est dans le dossier. */
export interface DemandeSitac {
  id: string; type: string; beneficiaire: string; position: [number, number]; urgente: boolean;
  prise_en_charge: boolean; equipe: string; dossier: string; cree_le: string;
}

export interface SituationSitac {
  crise: { id: string; nom: string; essai: boolean; close: boolean; position: [number, number] | null };
  etablie_le: string; peut_ecrire?: boolean; genres?: GenreSitac[];
  objets: ObjetSitac[]; moyens: MoyenEngage[]; points: PointSitac[]; signalements: SignalementSitac[];
  /** Absentes des versions figées avant le 01/01/2027. */
  demandes?: DemandeSitac[];
}

export interface VersionSitac {
  id: string; numero: number; titre: string; commentaire: string; figee_le: string; figee_par: string; institution: string;
  situation?: SituationSitac;
}

export interface CriseSitac { id: string; nom: string; essai: boolean; peut_ecrire: boolean; }

export interface SaisieSitac {
  crise: string; genre: string; geometrie: Geometry; etat?: EtatSitac; libelle?: string; note?: string;
  responsable?: string; canal?: string; equipe?: string; marqueur?: string; publier?: boolean;
}

/** SITAC des collectivités (31/12/2026) — règles dans backend/core/sitac.py. */
@Injectable({ providedIn: 'root' })
export class SitacService {
  private http = inject(HttpClient);
  private url = `${environment.apiUrl}/sitac/`;
  private versionsUrl = `${environment.apiUrl}/sitac-versions/`;

  crises(): Observable<CriseSitac[]> { return this.http.get<CriseSitac[]>(`${this.url}crises/`); }
  moyens(): Observable<MoyenEngage[]> { return this.http.get<MoyenEngage[]>(`${this.url}moyens/`); }
  situation(crise: string): Observable<SituationSitac> { return this.http.get<SituationSitac>(this.url, { params: { crise } }); }
  poser(saisie: SaisieSitac): Observable<ObjetSitac> { return this.http.post<ObjetSitac>(this.url, saisie); }
  modifier(id: string, saisie: Partial<SaisieSitac>): Observable<ObjetSitac> { return this.http.patch<ObjetSitac>(`${this.url}${id}/`, saisie); }
  retirer(id: string): Observable<void> { return this.http.delete<void>(`${this.url}${id}/`); }
  versions(crise: string): Observable<VersionSitac[]> { return this.http.get<VersionSitac[]>(this.versionsUrl, { params: { crise } }); }
  version(id: string): Observable<VersionSitac> { return this.http.get<VersionSitac>(`${this.versionsUrl}${id}/`); }
  figer(crise: string, titre: string, commentaire: string): Observable<VersionSitac> {
    return this.http.post<VersionSitac>(this.versionsUrl, { crise, titre, commentaire });
  }
}
