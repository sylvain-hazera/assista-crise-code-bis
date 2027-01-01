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
  /** Règle d'une coordination restée celle du modèle national (01/01/2027). */
  suit_modele?: boolean;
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
  /** Le modèle national des coordinations départementales (association nationale, 01/01/2027). */
  regle_modele?: RegleAlerte | null;
  derniere_alerte: string | null;
}

export type PorteeAlerte = 'SECTEUR' | 'DEPARTEMENT' | 'MODELE';

/** Une coordination départementale d'une association nationale (backend/core/alertes_coordination.py). */
export interface CoordinationAlertes {
  id: string;
  nom: string;
  departement: string;
  libelle: string;
  region: string;
  active: boolean;
  destinataires: number;
  phenomenes_actifs: number;
  /** Phénomènes réglés sur place, qui ne suivent plus le modèle national. */
  adaptees: number;
  derniere_alerte: string | null;
  peut_regler: boolean;
}
/** La coordination dont on regarde la page. */
export interface EquipeAlertes {
  id: string;
  nom: string;
  departement: string;
  active: boolean;
  destinataires: number;
  peut_regler: boolean;
}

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
/** Une passerelle radio, et la raison de sa place dans la chaîne d'un canal. */
export interface RadioAlerte {
  id: string;
  nom: string;
  etat: string;
  institution: string;
  origine?: 'STRUCTURE' | 'CANAL' | 'INSTALLE' | 'REGION' | 'REPLI';
  pourquoi?: string;
}
/** Un canal d'alerte : du catalogue de la région, propre à la structure, ou repris de ses radios. */
export interface CanalAlerte {
  id: string;
  protocole: ProtocoleRadio;
  nom: string;
  description: string;
  departement: string;
  origine: 'REGION' | 'STRUCTURE' | 'RADIO';
  prive: boolean;
  par_defaut: boolean;
  repli: boolean;
  actif: boolean;
  /** MeshCore : région radio où il est émis, sans « # » (« fr-33 ») ; vide = région par défaut. */
  region_radio?: string;
  choisi?: boolean;
  reglage?: 'STRUCTURE' | 'REGION' | null;
  mes_passerelles?: string[];
  installe_sur?: string[];
  chaine?: RadioAlerte[];
  /** Catalogue (administrateur). */
  passerelles?: RadioAlerte[];
  structures?: number;
}
export interface DiffusionAlerteRadio {
  id: string;
  protocole: ProtocoleRadio;
  canal: string;
  canal_id?: string | null;
  statut: 'EN_COURS' | 'ENTENDUE' | 'NON_CONFIRMEE';
  essai: boolean;
  texte: string;
  /** Dans l'ordre ; `a_entendu` : passerelle qui avait déjà reçu le message, et ne l'a pas réémis. */
  passerelles: { id: string; nom: string; le: string; a_entendu?: boolean }[];
  date: string;
  entendue_le: string | null;
}
export interface MoyensAlerte {
  institution: string;
  region: { code: string; nom: string };
  meshcore: boolean;
  meshtastic: boolean;
  niveau: 'EXCEPTIONNEL' | 'TOUT';
  departement?: string;
  canaux_choisis: boolean;
  canaux: Record<ProtocoleRadio, CanalAlerte[]>;
  canaux_retires: CanalAlerte[];
  passerelles: Record<ProtocoleRadio, PasserelleAlerte[]>;
  repli: Record<ProtocoleRadio, string[]>;
  mes_radios: Record<ProtocoleRadio, RadioAlerte[]>;
  choix_passerelles: Record<ProtocoleRadio, RadioAlerte[]>;
  apercu: string;
  diffusions: DiffusionAlerteRadio[];
}
/** Le catalogue d'une région (page administrateur « Canaux d'alerte radio »). */
export interface CatalogueCanauxAlerte {
  region: { code: string; nom: string };
  regions: { code: string; nom: string }[];
  departements: { code: string; nom: string }[];
  canaux: Record<ProtocoleRadio, CanalAlerte[]>;
  chaine: Record<ProtocoleRadio, PasserelleAlerte[]>;
  candidates: Record<ProtocoleRadio, RadioAlerte[]>;
}
export interface CanalAlerteSaisi {
  id?: string;
  region?: string;
  protocole?: ProtocoleRadio;
  nom?: string;
  /** Hexadécimal ou base64 ; vide = canal public. Jamais relue. */
  cle?: string;
  departement?: string;
  description?: string;
  par_defaut?: boolean;
  repli?: boolean;
  actif?: boolean;
  region_radio?: string;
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
  /** Coordination départementale qui l'a reçue, et son département (« Landes (40) »). */
  equipe?: string | null;
  departement?: string | null;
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
  bilan: { personnes?: number; courriels?: number; sms?: number; radio?: number; au_dessus?: number; rattrapage?: number };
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
  /** Sources sans relevé récent dont une alerte active dépend ; `depuis` : dernier relevé reçu. */
  sources_muettes?: { source: string; depuis: string | null; phenomenes: string[] }[];
  institution: { id: string; nom: string };
  choix: { id: string; nom: string }[];
  perimetre: PerimetreAlertes | null;
  /** Tout le département d'une commune qui l'a demandé (18/12/2026). */
  perimetre_departement?: PerimetreAlertes | null;
  options?: OptionsAlertes | null;
  /** Une ligne par département ; absent pour une institution sans coordination. */
  coordinations?: CoordinationAlertes[] | null;
  modele_modifiable?: boolean;
  equipe?: EquipeAlertes | null;
  /** 18/12/2026 : `alertes` = celles des `fenetre_heures` dernières heures ; le reste est dans l'historique. */
  alertes_anciennes?: number;
  fenetre_heures?: number;
  phenomenes: PhenomeneAlerte[];
  alertes: AlerteNaturelle[];
}

/** Le tableau « Qui est prévenu » (01/01/2027, backend/core/destinataires_alerte.py). */
export type GenreDestinataire = 'PERSONNE' | 'ROLE' | 'ASTREINTE';
export interface TitulaireAlerte {
  /** Un compte de la structure, ou null : nom, courriel et téléphone saisis. */
  utilisateur: string | null;
  nom: string;
  courriel: string;
  telephone: string;
  debut: string | null;
  fin: string | null;
  /** Ne fait plus partie de la structure : il n'est plus prévenu. */
  parti?: boolean;
}
export interface DestinataireSaisi {
  id?: string;
  genre: GenreDestinataire;
  libelle: string;
  toutes: boolean;
  phenomenes: string[];
  exceptionnel_seulement: boolean;
  application: boolean;
  email: boolean;
  sms: boolean;
  titulaires: TitulaireAlerte[];
}
export interface DestinataireAlerte extends DestinataireSaisi {
  id: string;
  /** Qui tient la ligne ce jour, et ce qui l'atteindra vraiment. */
  aujourd_hui: { nom: string; compte: boolean; application: boolean; email: boolean; sms: boolean }[];
}
export interface TableauDestinataires {
  lignes: DestinataireAlerte[];
  phenomenes: { code: string; libelle: string; famille: string; active: boolean }[];
  contacts: { id: string; nom: string; fonction: string }[];
  sms_pret: boolean;
  association: boolean;
  astreinte_possible: boolean;
  /** Alertes actives qui partiraient aujourd'hui en rattrapage, et à qui. */
  a_rattraper: string[];
  rattrapage: string[];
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

  matrice(institution?: string | null, equipe?: string | null): Observable<MatriceAlertes> {
    let params = institution ? new HttpParams().set('institution', institution) : undefined;
    if (params && equipe) params = params.set('equipe', equipe);
    return this.http.get<MatriceAlertes>(`${this.api}/`, { params });
  }

  enregistrer(institution: string, phenomene: string, regle: Partial<RegleAlerte>,
              portee: PorteeAlerte = 'SECTEUR', equipe?: string | null): Observable<RegleAlerte> {
    return this.http.post<RegleAlerte>(`${this.api}/regle/`,
      { institution, phenomene, portee, ...(equipe ? { equipe } : {}), ...regle });
  }

  toutes(institution: string, actif: boolean, portee: PorteeAlerte = 'SECTEUR', equipe?: string | null): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/toutes/`, { institution, actif, portee, ...(equipe ? { equipe } : {}) });
  }

  destinataires(institution: string, equipe?: string | null): Observable<TableauDestinataires> {
    return this.http.get<TableauDestinataires>(`${this.api}/destinataires/`, { params: this.cible(institution, equipe) });
  }

  enregistrerDestinataire(institution: string, equipe: string | null, ligne: DestinataireSaisi): Observable<TableauDestinataires> {
    return this.http.post<TableauDestinataires>(`${this.api}/destinataires/`,
      { institution, ...(equipe ? { equipe } : {}), ...ligne });
  }

  retirerDestinataire(institution: string, equipe: string | null, id: string): Observable<TableauDestinataires> {
    return this.http.delete<TableauDestinataires>(`${this.api}/destinataires/`,
      { params: this.cible(institution, equipe).set('id', id) });
  }

  private cible(institution: string, equipe?: string | null): HttpParams {
    const params = new HttpParams().set('institution', institution);
    return equipe ? params.set('equipe', equipe) : params;
  }

  /** Active ou coupe des coordinations départementales ; `refus` dit lesquelles ne l'ont pas été. */
  activerCoordinations(institution: string, equipes: string[], active: boolean):
      Observable<MatriceAlertes & { faites: number; refus: { equipe: string; motif: string }[] }> {
    return this.http.post<MatriceAlertes & { faites: number; refus: { equipe: string; motif: string }[] }>(
      `${this.api}/coordinations/`, { institution, equipes, active });
  }

  /** Ramène une coordination aux réglages du modèle national (un phénomène, ou tous). */
  reprendreModele(institution: string, equipe: string, phenomene?: string): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/reprendre-modele/`, { institution, equipe, ...(phenomene ? { phenomene } : {}) });
  }

  options(institution: string, choix: { voisins?: boolean; departement?: boolean }): Observable<MatriceAlertes> {
    return this.http.post<MatriceAlertes>(`${this.api}/options/`, { institution, ...choix });
  }

  /** Les alertes de plus de 12 h, par pages (`suivant` : la page d'après). */
  historique(institution: string, avant?: string | null, equipe?: string | null):
      Observable<{ alertes: AlerteNaturelle[]; suivant: string | null }> {
    let params = new HttpParams().set('institution', institution);
    if (equipe) params = params.set('equipe', equipe);
    if (avant) params = params.set('avant', avant);
    return this.http.get<{ alertes: AlerteNaturelle[]; suivant: string | null }>(`${this.api}/historique/`, { params });
  }

  /** Les alertes récentes des collectivités de l'appelant, avec leur carte (grande carte). */
  moyens(institution: string): Observable<MoyensAlerte> {
    return this.http.get<MoyensAlerte>(`${this.api}/moyens/`, { params: new HttpParams().set('institution', institution) });
  }

  /** `canaux` : les identifiants choisis ; `null` = revenir aux canaux proposés par défaut. */
  reglerMoyens(institution: string, reglage: Partial<{ meshcore: boolean; meshtastic: boolean; niveau: string;
    canaux: string[] | null }>): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/`, { institution, ...reglage });
  }

  essaiRadio(institution: string, essai: { protocole?: ProtocoleRadio; canal?: string; passerelle?: string } = {}):
      Observable<MoyensAlerte & { essai: DiffusionAlerteRadio[] }> {
    return this.http.post<MoyensAlerte & { essai: DiffusionAlerteRadio[] }>(`${this.api}/moyens/essai/`,
      { institution, ...essai });
  }

  /** Un canal propre à la structure : créé (sans id) ou modifié. */
  enregistrerCanal(institution: string, canal: CanalAlerteSaisi): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/canal/`, { institution, ...canal });
  }

  /** Région radio MeshCore d'un canal (« fr-33 » ; vide = région par défaut). */
  reglerRegionRadio(institution: string, id: string, region_radio: string): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/canal/region/`, { institution, id, region_radio });
  }

  retirerCanal(institution: string, id: string, remettre = false): Observable<MoyensAlerte> {
    let params = new HttpParams().set('institution', institution).set('id', id);
    if (remettre) { params = params.set('remettre', '1'); }
    return this.http.delete<MoyensAlerte>(`${this.api}/moyens/canal/`, { params });
  }

  /** Les passerelles d'un canal pour les alertes de la structure ; [] = réglage de la région. */
  passerellesDuCanal(institution: string, canal: string, passerelles: string[]): Observable<MoyensAlerte> {
    return this.http.post<MoyensAlerte>(`${this.api}/moyens/canal/passerelles/`, { institution, canal, passerelles });
  }

  catalogue(region: string): Observable<CatalogueCanauxAlerte> {
    return this.http.get<CatalogueCanauxAlerte>(`${environment.apiUrl}/canaux-alerte-radio/`,
      { params: new HttpParams().set('region', region) });
  }

  enregistrerCanalCatalogue(canal: CanalAlerteSaisi): Observable<CatalogueCanauxAlerte> {
    return this.http.post<CatalogueCanauxAlerte>(`${environment.apiUrl}/canaux-alerte-radio/`, canal);
  }

  supprimerCanalCatalogue(id: string): Observable<CatalogueCanauxAlerte> {
    return this.http.delete<CatalogueCanauxAlerte>(`${environment.apiUrl}/canaux-alerte-radio/`,
      { params: new HttpParams().set('id', id) });
  }

  /** Les passerelles d'un canal du catalogue, ou (sans canal) la chaîne de la région. */
  passerellesCatalogue(reglage: { region?: string; protocole?: ProtocoleRadio; canal?: string; passerelles: string[] }):
      Observable<CatalogueCanauxAlerte> {
    return this.http.post<CatalogueCanauxAlerte>(`${environment.apiUrl}/canaux-alerte-radio/passerelles/`, reglage);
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
