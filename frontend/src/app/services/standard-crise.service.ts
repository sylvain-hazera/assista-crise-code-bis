import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

export type NatureAppel = 'DEMANDE_AIDE' | 'OFFRE_AIDE' | 'SIGNALEMENT' | 'PERSONNE_DISPARUE' | 'RENSEIGNEMENT' | 'AUTRE';

/** Une vraie fiche créée pendant l'appel, par le formulaire du public rempli pour l'appelant. */
export interface FicheLiee { type: 'demande' | 'offre' | 'information' | 'recherche'; id: string; titre: string; }
export type SuiteAppel = 'A_TRAITER' | 'TRANSMIS' | 'TRAITE' | 'SANS_SUITE';

/** Une fiche d'appel du standard de crise (voir core/standard_crise.py). */
export interface AppelStandard {
  id: string;
  numero: number;
  crise: string | null;
  crise_nom: string | null;
  nature: NatureAppel;
  nature_libelle: string;
  appelant_nom: string;
  appelant_telephone: string;
  lieu: string;
  objet: string;
  suite: SuiteAppel;
  suite_libelle: string;
  suite_donnee: string;
  dossier: string | null;
  dossier_numero: string | null;
  recu_par_nom: string;
  date_appel: string;
  fiches?: FicheLiee[];
}

export interface SyntheseAppels {
  natures: { code: NatureAppel; libelle: string }[];
  total: number;
  a_traiter: number;
  par_nature: { code: NatureAppel; libelle: string; nombre: number }[];
}

/** Les chiffres d'une crise pour la collectivité, rassemblés (voir core/point_situation.py). */
export interface PointDeSituation {
  crise: string;
  collectivite: string;
  etabli_le: string;
  chiffres: Record<string, { libelle: string; valeur: number }[]>;
  par_centre: { centre: string; personnes: number }[];
  equipes: string[];
  /** Engagement par engagement, d'après « je pars » et « je rentre ». */
  releve_engagements: { ressource: string; equipe: string; parti_le: string | null; rentre_le: string | null; heures: number | null }[];
  texte: string;
}

@Injectable({ providedIn: 'root' })
export class StandardCriseService {
  private readonly url = `${environment.apiUrl}/standard-crise/appels`;

  constructor(private http: HttpClient) {}

  appels(crise?: string | null): Observable<AppelStandard[]> {
    return this.http.get<AppelStandard[]>(`${this.url}/`, { params: crise ? { crise } : {} });
  }

  synthese(crise?: string | null): Observable<SyntheseAppels> {
    return this.http.get<SyntheseAppels>(`${this.url}/synthese/`, { params: crise ? { crise } : {} });
  }

  enregistrer(appel: { nature: NatureAppel; objet: string; crise?: string | null; appelant_nom?: string;
                       appelant_telephone?: string; lieu?: string }): Observable<AppelStandard> {
    return this.http.post<AppelStandard>(`${this.url}/`, appel);
  }

  clore(id: string, suite: SuiteAppel, suite_donnee: string): Observable<AppelStandard> {
    return this.http.post<AppelStandard>(`${this.url}/${id}/clore/`, { suite, suite_donnee });
  }

  ouvrirDossier(id: string, priorite: string): Observable<AppelStandard> {
    return this.http.post<AppelStandard>(`${this.url}/${id}/ouvrir-dossier/`, { priorite });
  }

  pointDeSituation(crise: string): Observable<PointDeSituation> {
    return this.http.get<PointDeSituation>(`${environment.apiUrl}/point-de-situation/`, { params: { crise } });
  }

  /** Chiffres par commune de la crise, sans fiche ni nom (core/visibilite_communes.py). */
  syntheseCommunes(crise: string): Observable<SyntheseCommunes> {
    return this.http.get<SyntheseCommunes>(`${environment.apiUrl}/synthese-communes/`, { params: { crise } });
  }

  /** Le maire ouvre (ou referme) le détail de ses communes aux autres collectivités de la crise. */
  ouvrirDetailCommunes(crise: string, ouvrir: boolean): Observable<{ mes_communes_ouvertes: string[] }> {
    return this.http.post<{ mes_communes_ouvertes: string[] }>(`${environment.apiUrl}/synthese-communes/`, { crise, ouvrir });
  }
}

export interface LieuAccueilVoisin { nom: string; capacite: number; accueillis: number; places_libres: number | null; }

export interface CommuneDeLaCrise {
  code: string;
  nom: string;
  detail_visible: boolean;
  detail_ouvert: boolean;
  demandes: number;
  signalements: number;
  dossiers_en_cours: number;
  personnes_accueillies: number;
  lieux_accueil: LieuAccueilVoisin[];
  equipes: number;
}

export interface SyntheseCommunes {
  communes: CommuneDeLaCrise[];
  mes_communes: string[];
  mes_communes_ouvertes: string[];
}
