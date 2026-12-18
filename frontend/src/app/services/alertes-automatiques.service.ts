import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

/** Les alertes automatiques d'une collectivité (backend/core/alertes_naturelles.py, 24/11/2026). */
export interface RegleAlerte {
  id: string;
  actif: boolean;
  seuils: Record<string, number>;
  /** Modes d'envoi (18/12/2026) : notification (site et applications), courriel, radio directe. */
  application: boolean;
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
  /** La règle « département » d'une commune, à seuils à part (18/12/2026). */
  regle_departement?: RegleAlerte | null;
  derniere_alerte: string | null;
}

export type PorteeAlerte = 'SECTEUR' | 'DEPARTEMENT';

/** Moyens d'alerte radio d'une structure (18/12/2026, backend/core/alertes_radio.py). */
export type ProtocoleRadio = 'MESHCORE' | 'MESHTASTIC';
export interface PasserelleAlerte {
  id: string;
  compagnon: string | null;
  nom: string;
  etat: string | null;
  ordre: number;
  secours: boolean;
  a_nous: boolean;
}
export interface DiffusionAlerteRadio {
  id: string;
  protocole: ProtocoleRadio;
  canal: string;
  statut: 'EN_COURS' | 'ENTENDUE' | 'NON_CONFIRMEE';
  essai: boolean;
  texte: string;
  passerelles: { id: string; nom: string; le: string }[];
  date: string;
  entendue_le: string | null;
}
export interface MoyensAlerte {
  institution: string;
  region: { code: string; nom: string };
  meshcore: boolean;
  meshtastic: boolean;
  niveau: 'EXCEPTIONNEL' | 'TOUT';
  canaux: Record<ProtocoleRadio, string[]>;
  canaux_par_defaut: Record<ProtocoleRadio, string[]>;
  passerelles: Record<ProtocoleRadio, PasserelleAlerte[]>;
  repli: Record<ProtocoleRadio, string[]>;
  mes_radios: Record<ProtocoleRadio, { id: string; nom: string }[]>;
  apercu: string;
  diffusions: DiffusionAlerteRadio[];
}

/** Ce que chacun reçoit des alertes automatiques, canal par canal. */
export type NiveauReception = 'TOUT' | 'EXCEPTIONNEL' | 'RIEN';
export interface PreferencesAlertes {
  application: NiveauReception;
  courriel: NiveauReception;
  radio: NiveauReception;
  choix?: { valeur: NiveauReception; libelle: string }[];
}

export interface AlerteNaturelle {
  id: string;
  portee?: PorteeAlerte;
  /** Suivi (18/12/2026) : en cours, terminée, ou ancienne (plus de 2 h après sa fin, grisée). */
  etat?: 'en_cours' | 'terminee' | 'ancienne';
  etat_texte?: string;
  fin_le?: string | null;
  suivi_le?: string | null;
  terminee_depuis_min?: number;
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

export interface PerimetreAlertes {
  niveau: string;
  code: string;
  communes: number;
  departements?: string[];
  libelle?: string;
}

/** Au-delà du secteur (18/12/2026) : les départements voisins (structure départementale), tout
 * le département avec des seuils à part (commune, intercommunalité). */
export interface OptionsAlertes {
  voisins: { possible: boolean; actif: boolean; departements: string[] };
  departement: { possible: boolean; actif: boolean; nom: string };
}

export interface MatriceAlertes {
  institution: { id: string; nom: string };
  choix: { id: string; nom: string }[];
  perimetre: PerimetreAlertes | null;
  /** Tout le département d'une commune qui l'a demandé (18/12/2026). */
  perimetre_departement?: PerimetreAlertes | null;
  options?: OptionsAlertes;
  /** 18/12/2026 : `alertes` = celles des `fenetre_heures` dernières heures ; le reste est dans l'historique. */
  alertes_anciennes?: number;
  fenetre_heures?: number;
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

  enregistrer(institution: string, phenomene: string, regle: Partial<RegleAlerte>,
              portee: PorteeAlerte = 'SECTEUR'): Observable<RegleAlerte> {
    return this.http.post<RegleAlerte>(`${this.api}/regle/`, { institution, phenomene, portee, ...regle });
  }

  toutes(institution: string, actif: boolean, portee: PorteeAlerte = 'SECTEUR'): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/toutes/`, { institution, actif, portee });
  }

  options(institution: string, choix: { voisins?: boolean; departement?: boolean }): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/options/`, { institution, ...choix });
  }

  /** Les alertes de plus de 12 h, par pages (`suivant` : la page d'après). */
  historique(institution: string, avant?: string | null): Observable<{ alertes: AlerteNaturelle[]; suivant: string | null }> {
    let params = new HttpParams().set('institution', institution);
    if (avant) params = params.set('avant', avant);
    return this.http.get<{ alertes: AlerteNaturelle[]; suivant: string | null }>(`${this.api}/historique/`, { params });
  }

  /** Les alertes récentes des collectivités de l'appelant, avec leur carte (grande carte). */
  moyens(institution: string): Observable<MoyensAlerte> {
    return this.http.get<MoyensAlerte>(`${this.api}/moyens/`, { params: new HttpParams().set('institution', institution) });
  }

  reglerMoyens(institution: string, reglage: Partial<{ meshcore: boolean; meshtastic: boolean; niveau: string;
    canaux_meshcore: string[]; canaux_meshtastic: string[] }>): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/`, { institution, ...reglage });
  }

  essaiRadio(institution: string, protocole?: ProtocoleRadio): Observable<MoyensAlerte & { diffusions: DiffusionAlerteRadio[] }> {
    return this.http.post<MoyensAlerte & { diffusions: DiffusionAlerteRadio[] }>(`${this.api}/moyens/essai/`,
      { institution, protocole });
  }

  ajouterPasserelle(institution: string, protocole: ProtocoleRadio, compagnon: string): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/passerelle/`, { institution, protocole, compagnon });
  }

  retirerPasserelle(institution: string, id: string): Observable<MoyensAlerte> {
    return this.http.delete<MoyensAlerte>(`${this.api}/moyens/passerelle/`,
      { params: new HttpParams().set('institution', institution).set('id', id) });
  }

  mesPreferences(): Observable<PreferencesAlertes> {
    return this.http.get<PreferencesAlertes>(`${environment.apiUrl}/mes-preferences-alertes/`);
  }

  reglerMesPreferences(choix: Partial<PreferencesAlertes>): Observable<PreferencesAlertes> {
    return this.http.post<PreferencesAlertes>(`${environment.apiUrl}/mes-preferences-alertes/`, choix);
  }

  surLaCarte(heures = 12): Observable<{ heures: number; alertes: AlerteNaturelle[] }> {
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
