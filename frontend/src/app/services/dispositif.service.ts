import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { environment } from '../../environments/environment';

/** Modèles de dispositif, véhicules et prévision (backend core/views_dispositifs.py, 16/12/2026). */

export interface TitreRef { id: string; nom: string; }

/** Un rôle : « Conducteur ×1 : permis B + PSE1 ». Toutes les qualifications sont exigées. */
export interface RoleExige {
  id?: string;
  role: string;
  nombre: number;
  qualifications: TitreRef[];
}

export type GenreMoyen = 'VEHICULE' | 'REMORQUE' | 'LOT';
export const GENRES_MOYEN: { code: GenreMoyen; libelle: string; exemple: string }[] = [
  { code: 'VEHICULE', libelle: 'Véhicule', exemple: 'VPSP, VL de liaison, VL transmissions' },
  { code: 'REMORQUE', libelle: 'Remorque', exemple: 'remorque logistique, groupe électrogène tracté' },
  { code: 'LOT', libelle: 'Lot, valise, caisse', exemple: 'valise relais VHF, lot étaiement USAR, sac PS' },
];

export interface ModeleVehicule {
  id: string;
  institution: string;
  genre?: GenreMoyen;
  nom: string;
  places: number | null;
  caracteristiques: string[];
  description: string;
  actif: boolean;
  equipage_detail: RoleExige[];
  vehicules: number;
  checklist?: { version: number; points: number } | null;
}

export interface IndisponibiliteVehicule {
  id: string;
  debut: string;
  fin: string | null;
  motif: 'MAINTENANCE' | 'ENGAGE' | 'AUTRE';
  motif_libelle: string;
  commentaire: string;
  mobilisation: string | null;
}

export interface Vehicule {
  id: string;
  institution: string;
  modele: string;
  modele_nom: string;
  genre?: GenreMoyen;
  indicatif: string;
  immatriculation: string;
  remarque: string;
  marque: string;
  modele_constructeur: string;
  carburant: string;
  date_mise_en_circulation: string | null;
  kilometrage: number | null;
  echeance_controle_technique: string | null;
  echeance_assurance: string | null;
  alertes: { niveau: 'depasse' | 'proche'; texte: string }[];
  materiel_a_bord: number;
  base: string | null;
  base_nom: string | null;
  dernier_controle: { date: string; conforme: boolean; signe_nom: string } | null;
  anomalies_ouvertes: { total: number; bloquantes: number };
  entretien: 'du' | 'proche' | 'a_jour' | null;
  actif: boolean;
  etat: { code: string; libelle: string; jusqu_au?: string | null };
  indisponibilites: IndisponibiliteVehicule[];
}

export type TypePoint = 'PRESENCE' | 'QUANTITE' | 'ETAT' | 'KILOMETRAGE' | 'SCELLE' | 'PEREMPTION';
export type MomentControle = 'COURANT' | 'DEPART' | 'RETOUR';
export type Resultat = 'OK' | 'ABSENT' | 'DEFECTUEUX' | 'INSUFFISANT';

export interface PointChecklist {
  id?: string; section: string; libelle: string; type: TypePoint;
  article: string | null; article_nom?: string | null; quantite_attendue: number | null; bloquant: boolean;
  a_bord?: number | null;
  scelle_attendu?: string | null;
  /** Ce que le stock sait des dates à bord : la première, et ce qui est déjà périmé. */
  peremption?: string | null;
  perime?: number;
}

export interface Checklist {
  modele: string; version: number | null; points: PointChecklist[];
  versions: { version: number; date: string; actif: boolean; par: string; controles: number }[];
  articles: { id: string; designation: string; unite: string }[];
}

export interface FormulaireControle {
  checklist: string | null; version: number | null; points: PointChecklist[]; vehicule: Vehicule; signe_nom: string;
  section?: string; sections?: string[]; rangements?: Record<string, string>;
}

export interface Controle {
  id: string; date: string; signe_nom: string; kilometrage: number | null; conforme: boolean; commentaire: string;
  version: number; moment?: MomentControle; section?: string;
  reponses: { point: string; section: string; resultat: Resultat; resultat_libelle: string; quantite: number | null;
              commentaire: string; photo: string | null; scelle?: string }[];
}

export interface Anomalie {
  id: string; libelle: string; gravite: 'MINEURE' | 'BLOQUANTE'; gravite_libelle: string;
  zone?: string; zone_libelle?: string; photo?: string | null;
  statut: 'SIGNALEE' | 'EN_REPARATION' | 'RESOLUE'; statut_libelle: string; date: string; signalee_par: string;
  garage: string; cout: string | null; resolution: string; resolue_le: string | null; controle: string | null;
  rdv_garage?: string | null;
}

export interface Entretien {
  kilometrage: number | null;
  plans: { id: string; libelle: string; tous_les_mois: number | null; tous_les_km: number | null; dernier_le: string | null;
           dernier_km: number | null; echeance: { date: string | null; km: number | null; etat: 'du' | 'proche' | 'a_jour' | 'inconnu' } }[];
  historique: { id: string; libelle: string; date: string; kilometrage: number | null; cout: string | null; garage: string;
                commentaire: string; plan: string | null }[];
  cout_total: string | null;
  cout_reparations: string | null;
}

export interface LigneRearmement {
  point: string; libelle: string; article: string; designation: string; unite: string;
  attendu: number; a_bord: number; manque: number; disponible: number | null; quantite?: number;
}

/** Le réarmement fait : ce qui est monté à bord, ce qui manque encore, les périmés retirés. */
export interface BilanRearmement {
  transfere: LigneRearmement[]; restant: LigneRearmement[]; depuis_nom: string;
  retire?: { designation: string; unite: string; quantite: number; lot: string; date_peremption: string | null }[];
}

export interface Rearmement { depuis: string | null; depuis_nom: string | null; lignes: LigneRearmement[] }

export interface Carnet {
  kilometrage: number | null;
  lignes: { id: string; date: string; conducteur: string; km_depart: number | null; km_arrivee: number | null; motif: string;
            litres: string | null; montant: string | null; commentaire: string; carte?: string }[];
}

export interface PretVehicule {
  id: string; tiers: string; date_debut: string; retour_prevu: string | null; date_retour: string | null;
  statut: 'EN_COURS' | 'RENDU' | 'LITIGE'; statut_libelle: string; km_depart: number | null; km_retour: number | null;
  etat_depart: string; etat_retour: string;
}

export interface ProtocoleHygiene {
  id: string; libelle: string; tous_les_jours: number | null; consignes: string;
  echeance: { dernier: string | null; prochain: string | null; etat: 'du' | 'proche' | 'a_jour' | 'a_la_demande' };
}
export interface Hygiene {
  protocoles: ProtocoleHygiene[];
  passages: { id: string; protocole: string; fait_le: string; signe_nom: string; produits: string; commentaire: string }[];
  signe_nom: string;
}
export interface Bouteille {
  id: string; designation: string; numero: string; gaz: string; gaz_libelle: string; contenance_l: string | null;
  pression_bar: number | null; pression_le: string | null; pression_min: number; basse: boolean; depot: string;
}
export interface CarteCarburant {
  id: string; fournisseur: string; fin_numero: string; expire_le: string | null; a_un_code: boolean;
  litres_mois: string | null; montant_mois: string | null;
}
export interface EcartRenfort {
  depart: string | null; retour: string; crise?: string;
  ecarts: { point: string; depart: string | number; retour: string | number; texte: string }[];
}
export interface EtatGarde {
  id: string; indicatif: string; modele: string; base: string; disponible: boolean; etat: string; controle_du_jour: boolean;
  dernier_controle: string | null; anomalies: number; bloquantes: number; hygiene_due: number; bouteilles_basses: number;
  dotation_incomplete: number;
}
export interface SyntheseGarde {
  date: string; vehicules: EtatGarde[];
  consignes: { id: string; texte: string; date: string; jusqu_au: string | null; auteur: string }[];
}
export interface LigneSupervision {
  institution: string; nom: string; vehicules: number; disponibles: number; bloquantes: number; anomalies: number;
  non_controles: number; alertes: number;
}
export interface Dotation {
  id: string; institution: string; utilisateur: string; personne: string; type: string; type_libelle: string;
  designation: string; taille: string; numero: string; remis_le: string; rendu_le: string | null; motif_retour: string;
  controle_prochain_le: string | null; commentaire: string;
}
export const TYPES_DOTATION = [
  { code: 'EPI', libelle: 'EPI (casque, gants, gilet…)' }, { code: 'TENUE', libelle: 'Tenue' },
  { code: 'BIP', libelle: 'Bip, radio' }, { code: 'BADGE', libelle: 'Badge, carte' },
  { code: 'CLE', libelle: 'Clé' }, { code: 'AUTRE', libelle: 'Autre' },
];

export const CARBURANTS: { code: string; libelle: string }[] = [
  { code: 'GAZOLE', libelle: 'Gazole' }, { code: 'ESSENCE', libelle: 'Essence' },
  { code: 'ELECTRIQUE', libelle: 'Électrique' }, { code: 'HYBRIDE', libelle: 'Hybride' },
  { code: 'GPL', libelle: 'GPL' }, { code: 'AUTRE', libelle: 'Autre' },
];

/** Ce qui est à bord d'un véhicule : le véhicule est un dépôt du stock de l'institution. */
export interface MaterielABord {
  vehicule: string;
  depot: string | null;
  lignes: {
    article: string; reference: string; designation: string; categorie: string; unite: string; quantite: string;
    lots: { lot: string; date_peremption: string | null; quantite: string }[];
    perime: string; bientot_perime: string;
  }[];
  depots: { id: string; nom: string }[];
  articles: { id: string; designation: string; unite: string; reference: string }[];
  categories: { code: string; libelle: string }[];
}

export interface PosteDispositif {
  id?: string;
  nom: string;
  multiplicateur: number;
  type_point: string | null;
  type_point_nom?: string | null;
  besoins: RoleExige[];
  vehicules: { modele: string; modele_nom?: string; nombre: number }[];
}

export interface ModeleDispositif {
  id: string;
  institution: string;
  nom: string;
  description: string;
  h24: boolean;
  heure_ouverture: string | null;
  heure_fermeture: string | null;
  duree_minimale_heures: number | null;
  actif: boolean;
  postes_detail: PosteDispositif[];
  resume: { personnes: number; vehicules: { modele: string; nombre: number }[] };
}

export interface Manque {
  roles: string[];
  qualifications: string[];
  manque: number;
  vehicule?: boolean;
}

export interface OuverturePrevue {
  debut: string;
  fin: string;
  presents_toute_l_ouverture: number;
  presents_en_partie: number;
  complets: number;
  complets_si_titres_declares: number;
  avec_releves: number | null;
  vehicules_libres: { modele: string; libres: number; par_dispositif: number }[];
  manque: Manque[];
}

export interface Prevision {
  modele: { id: string; nom: string };
  par_dispositif: {
    personnes: number;
    groupes: { roles: string[]; qualifications: string[]; nombre: number }[];
    vehicules: { modele: string; nombre: number }[];
  };
  duree_minimale_heures: number | null;
  ouvertures: OuverturePrevue[];
  tronquee: boolean;
}

export interface InstitutionGeree { id: string; nom: string; peut_gerer: boolean; }

/** Ce qu'on envoie : les qualifications par leur identifiant. */
export function versEnvoi(roles: RoleExige[]): { role: string; nombre: number; qualifications: string[] }[] {
  return roles.map(r => ({ role: r.role, nombre: r.nombre, qualifications: r.qualifications.map(q => q.id) }));
}

@Injectable({ providedIn: 'root' })
export class DispositifService {
  private readonly api = environment.apiUrl;

  constructor(private http: HttpClient) {}

  institutions(): Observable<InstitutionGeree[]> {
    return this.http.get<InstitutionGeree[]>(`${this.api}/modeles-dispositif/institutions/`);
  }

  // Modèles de véhicule
  modelesVehicule(institution: string): Observable<ModeleVehicule[]> {
    return this.http.get<ModeleVehicule[]>(`${this.api}/modeles-vehicule/`, { params: { institution } });
  }
  enregistrerModeleVehicule(corps: Record<string, unknown>, id?: string): Observable<ModeleVehicule> {
    return id ? this.http.patch<ModeleVehicule>(`${this.api}/modeles-vehicule/${id}/`, corps)
              : this.http.post<ModeleVehicule>(`${this.api}/modeles-vehicule/`, corps);
  }
  supprimerModeleVehicule(id: string): Observable<void> {
    return this.http.delete<void>(`${this.api}/modeles-vehicule/${id}/`);
  }

  // Parc
  /** Sans institution : tous les véhicules de mes institutions (l'espace terrain). */
  vehicules(institution?: string, base?: string): Observable<Vehicule[]> {
    let params = new HttpParams();
    if (institution) { params = params.set('institution', institution); }
    if (base) { params = params.set('base', base); }
    return this.http.get<Vehicule[]>(`${this.api}/vehicules/`, { params });
  }
  vehicule(id: string): Observable<Vehicule> {
    return this.http.get<Vehicule>(`${this.api}/vehicules/${id}/`);
  }
  locaux(institution: string): Observable<{ id: string; nom: string }[]> {
    return this.http.get<{ id: string; nom: string }[]>(`${this.api}/vehicules/locaux/`, { params: { institution } });
  }
  creerLocal(institution: string, nom: string): Observable<{ id: string; nom: string }[]> {
    return this.http.post<{ id: string; nom: string }[]>(`${this.api}/vehicules/locaux/`, { institution, nom });
  }

  // Liste de vérification d'un modèle (versionnée)
  checklist(modele: string): Observable<Checklist> {
    return this.http.get<Checklist>(`${this.api}/modeles-vehicule/${modele}/checklist/`);
  }
  enregistrerChecklist(modele: string, points: PointChecklist[]): Observable<Checklist> {
    return this.http.post<Checklist>(`${this.api}/modeles-vehicule/${modele}/checklist/`, { points });
  }

  // Contrôle avant départ
  formulaireControle(id: string, section = ''): Observable<FormulaireControle> {
    return this.http.get<FormulaireControle>(`${this.api}/vehicules/${id}/formulaire-controle/`, { params: section ? { section } : {} });
  }
  controles(id: string): Observable<Controle[]> {
    return this.http.get<Controle[]>(`${this.api}/vehicules/${id}/controles/`);
  }
  /** Les photos partent en multipart, une par point (`photo_<id>`), le reste en JSON. */
  envoyerControle(id: string, donnees: Record<string, unknown>, photos: Record<string, File> = {})
      : Observable<{ controle: Controle; anomalies: number; bloquantes: number; recales?: string[] }> {
    const corps = new FormData();
    corps.append('donnees', JSON.stringify(donnees));
    Object.entries(photos).forEach(([point, f]) => corps.append(`photo_${point}`, f));
    return this.http.post<{ controle: Controle; anomalies: number; bloquantes: number; recales?: string[] }>(
      `${this.api}/vehicules/${id}/controles/`, corps);
  }

  // Anomalies
  anomalies(id: string): Observable<Anomalie[]> {
    return this.http.get<Anomalie[]>(`${this.api}/vehicules/${id}/anomalies/`);
  }
  /** Avec la zone pointée sur le schéma et une photo facultative (multipart). */
  signalerAnomalie(id: string, libelle: string, gravite: string, zone = '', photo: File | null = null): Observable<Anomalie[]> {
    const corps = new FormData();
    corps.append('libelle', libelle);
    corps.append('gravite', gravite);
    if (zone) { corps.append('zone', zone); }
    if (photo) { corps.append('photo', photo); }
    return this.http.post<Anomalie[]>(`${this.api}/vehicules/${id}/anomalies/`, corps);
  }

  // Réarmement : remettre la dotation à niveau depuis un local
  rearmement(id: string, depuis = ''): Observable<Rearmement> {
    return this.http.get<Rearmement>(`${this.api}/vehicules/${id}/rearmement/`, { params: depuis ? { depuis } : {} });
  }
  rearmer(id: string, depuis = ''): Observable<BilanRearmement> {
    return this.http.post<BilanRearmement>(
      `${this.api}/vehicules/${id}/rearmement/`, depuis ? { depuis } : {});
  }

  // Carnet de bord : trajets et pleins
  carnet(id: string): Observable<Carnet> {
    return this.http.get<Carnet>(`${this.api}/vehicules/${id}/carnet/`);
  }
  ajouterAuCarnet(id: string, corps: Record<string, unknown>): Observable<Carnet> {
    return this.http.post<Carnet>(`${this.api}/vehicules/${id}/carnet/`, corps);
  }

  // Prêt à une autre structure (fiche PDF et retour : ceux des prêts du stock)
  prets(id: string): Observable<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }> {
    return this.http.get<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }>(`${this.api}/vehicules/${id}/prets/`);
  }
  preter(id: string, corps: Record<string, unknown>): Observable<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }> {
    return this.http.post<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }>(`${this.api}/vehicules/${id}/prets/`, corps);
  }
  rendrePret(id: string, pret: string, corps: Record<string, unknown>): Observable<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }> {
    return this.http.post<{ prets: PretVehicule[]; tiers: { id: string; nom: string }[] }>(
      `${this.api}/vehicules/${id}/prets/${pret}/rendre/`, corps);
  }
  fichePret(id: string, pret: string): Observable<Blob> {
    return this.http.get(`${this.api}/vehicules/${id}/prets/${pret}/fiche/`, { responseType: 'blob' });
  }
  suivreAnomalie(id: string, anomalie: string, corps: Record<string, unknown>): Observable<Anomalie[]> {
    return this.http.post<Anomalie[]>(`${this.api}/vehicules/${id}/anomalies/${anomalie}/`, corps);
  }

  // Entretien
  entretien(id: string): Observable<Entretien> {
    return this.http.get<Entretien>(`${this.api}/vehicules/${id}/entretien/`);
  }
  ajouterPlan(id: string, corps: Record<string, unknown>): Observable<Entretien> {
    return this.http.post<Entretien>(`${this.api}/vehicules/${id}/plans-entretien/`, corps);
  }
  retirerPlan(id: string, plan: string): Observable<Entretien> {
    return this.http.delete<Entretien>(`${this.api}/vehicules/${id}/plans-entretien/${plan}/`);
  }
  ajouterEntretien(id: string, corps: Record<string, unknown>): Observable<Entretien> {
    return this.http.post<Entretien>(`${this.api}/vehicules/${id}/entretiens/`, corps);
  }
  etiquette(id: string, section = ''): Observable<Blob> {
    return this.http.get(`${this.api}/vehicules/${id}/etiquette/`, { responseType: 'blob', params: section ? { section } : {} });
  }

  // Scellés, renfort, hygiène, bouteilles, cartes, dossier PDF (16/12/2026)
  poserScelle(id: string, point: string, numero: string): Observable<unknown> {
    return this.http.post(`${this.api}/vehicules/${id}/scelles/`, { point, numero });
  }
  ecartRenfort(id: string): Observable<EcartRenfort | null> {
    return this.http.get<EcartRenfort | null>(`${this.api}/vehicules/${id}/ecart-renfort/`);
  }
  hygiene(id: string): Observable<Hygiene> {
    return this.http.get<Hygiene>(`${this.api}/vehicules/${id}/hygiene/`);
  }
  ajouterProtocole(id: string, corps: Record<string, unknown>): Observable<Hygiene> {
    return this.http.post<Hygiene>(`${this.api}/vehicules/${id}/hygiene/`, corps);
  }
  retirerProtocole(id: string, protocole: string): Observable<Hygiene> {
    return this.http.delete<Hygiene>(`${this.api}/vehicules/${id}/hygiene/${protocole}/`);
  }
  hygieneFaite(id: string, protocole: string, corps: Record<string, unknown>): Observable<Hygiene> {
    return this.http.post<Hygiene>(`${this.api}/vehicules/${id}/hygiene/${protocole}/`, corps);
  }
  bouteilles(id: string): Observable<{ a_bord: Bouteille[]; reserve: Bouteille[] }> {
    return this.http.get<{ a_bord: Bouteille[]; reserve: Bouteille[] }>(`${this.api}/vehicules/${id}/bouteilles/`);
  }
  releverPression(id: string, bouteille: string, bar: number): Observable<{ a_bord: Bouteille[]; reserve: Bouteille[] }> {
    return this.http.post<{ a_bord: Bouteille[]; reserve: Bouteille[] }>(`${this.api}/vehicules/${id}/bouteilles/${bouteille}/pression/`, { bar });
  }
  echangerBouteille(id: string, bouteille: string, pleine: string): Observable<{ a_bord: Bouteille[]; reserve: Bouteille[] }> {
    return this.http.post<{ a_bord: Bouteille[]; reserve: Bouteille[] }>(`${this.api}/vehicules/${id}/bouteilles/${bouteille}/echanger/`, { pleine });
  }
  cartes(id: string): Observable<CarteCarburant[]> {
    return this.http.get<CarteCarburant[]>(`${this.api}/vehicules/${id}/cartes/`);
  }
  ajouterCarte(id: string, corps: Record<string, unknown>): Observable<CarteCarburant[]> {
    return this.http.post<CarteCarburant[]>(`${this.api}/vehicules/${id}/cartes/`, corps);
  }
  codeCarte(id: string, carte: string): Observable<{ code: string }> {
    return this.http.post<{ code: string }>(`${this.api}/vehicules/${id}/cartes/${carte}/`, {});
  }
  retirerCarte(id: string, carte: string): Observable<unknown> {
    return this.http.delete(`${this.api}/vehicules/${id}/cartes/${carte}/`);
  }
  rapport(id: string, du = '', au = ''): Observable<Blob> {
    const params: Record<string, string> = {};
    if (du) { params['du'] = du; }
    if (au) { params['au'] = au; }
    return this.http.get(`${this.api}/vehicules/${id}/rapport/`, { responseType: 'blob', params });
  }
  rangements(modele: string): Observable<Record<string, string>> {
    return this.http.get<Record<string, string>>(`${this.api}/modeles-vehicule/${modele}/rangements/`);
  }
  envoyerRangement(modele: string, section: string, photo: File): Observable<Record<string, string>> {
    const corps = new FormData();
    corps.append('section', section);
    corps.append('photo', photo);
    return this.http.post<Record<string, string>>(`${this.api}/modeles-vehicule/${modele}/rangements/`, corps);
  }
  retirerRangement(modele: string, section: string): Observable<Record<string, string>> {
    return this.http.delete<Record<string, string>>(`${this.api}/modeles-vehicule/${modele}/rangements/`, { params: { section } });
  }

  // Prise de garde, consignes, supervision, relevé, locaux
  synthese(institution: string): Observable<SyntheseGarde> {
    return this.http.get<SyntheseGarde>(`${this.api}/vehicules/synthese/`, { params: { institution } });
  }
  ajouterConsigne(institution: string, texte: string, jusqu_au: string | null): Observable<SyntheseGarde> {
    return this.http.post<SyntheseGarde>(`${this.api}/vehicules/consignes/`, { institution, texte, jusqu_au });
  }
  clore(consigne: string): Observable<SyntheseGarde> {
    return this.http.post<SyntheseGarde>(`${this.api}/vehicules/consignes/${consigne}/close/`, {});
  }
  supervision(institution: string): Observable<LigneSupervision[]> {
    return this.http.get<LigneSupervision[]>(`${this.api}/vehicules/supervision/`, { params: { institution } });
  }
  releve(institution: string): Observable<{ toujours: boolean; lignes: string[] }> {
    return this.http.get<{ toujours: boolean; lignes: string[] }>(`${this.api}/vehicules/releve/`, { params: { institution } });
  }
  reglerReleve(institution: string, toujours: boolean): Observable<{ toujours: boolean; lignes: string[] }> {
    return this.http.post<{ toujours: boolean; lignes: string[] }>(`${this.api}/vehicules/releve/`, { institution, toujours });
  }
  contenuLocal(local: string): Observable<{ id: string; nom: string; institution: string;
      articles: { article: string; designation: string; unite: string; quantite: string }[]; vehicules: { id: string; indicatif: string }[] }> {
    return this.http.get<{ id: string; nom: string; institution: string;
      articles: { article: string; designation: string; unite: string; quantite: string }[]; vehicules: { id: string; indicatif: string }[] }>(
      `${this.api}/vehicules/locaux/${local}/contenu/`);
  }
  etiquetteLocal(local: string): Observable<Blob> {
    return this.http.get(`${this.api}/vehicules/locaux/${local}/etiquette/`, { responseType: 'blob' });
  }

  // Dotations personnelles
  dotations(params: Record<string, string>): Observable<Dotation[]> {
    return this.http.get<Dotation[] | { results: Dotation[] }>(`${this.api}/dotations/`, { params })
      .pipe(map(r => Array.isArray(r) ? r : r.results));
  }
  remettre(corps: Record<string, unknown>): Observable<Dotation> {
    return this.http.post<Dotation>(`${this.api}/dotations/`, corps);
  }
  corrigerDotation(id: string, corps: Record<string, unknown>): Observable<Dotation> {
    return this.http.patch<Dotation>(`${this.api}/dotations/${id}/`, corps);
  }
  reprendre(id: string, motif: string): Observable<Dotation> {
    return this.http.post<Dotation>(`${this.api}/dotations/${id}/retour/`, { motif });
  }
  enregistrerVehicule(corps: Record<string, unknown>, id?: string): Observable<Vehicule> {
    return id ? this.http.patch<Vehicule>(`${this.api}/vehicules/${id}/`, corps)
              : this.http.post<Vehicule>(`${this.api}/vehicules/`, corps);
  }
  supprimerVehicule(id: string): Observable<void> {
    return this.http.delete<void>(`${this.api}/vehicules/${id}/`);
  }
  ajouterIndisponibilite(id: string, corps: { debut: string; fin: string | null; motif: string; commentaire: string }): Observable<Vehicule> {
    return this.http.post<Vehicule>(`${this.api}/vehicules/${id}/indisponibilites/`, corps);
  }
  materiel(id: string): Observable<MaterielABord> {
    return this.http.get<MaterielABord>(`${this.api}/vehicules/${id}/materiel/`);
  }
  chargerMateriel(id: string, corps: Record<string, unknown>): Observable<MaterielABord> {
    return this.http.post<MaterielABord>(`${this.api}/vehicules/${id}/materiel/`, corps);
  }
  dechargerMateriel(id: string, corps: Record<string, unknown>): Observable<MaterielABord> {
    return this.http.post<MaterielABord>(`${this.api}/vehicules/${id}/materiel/retirer/`, corps);
  }
  retirerIndisponibilite(id: string, indispo: string): Observable<Vehicule> {
    return this.http.delete<Vehicule>(`${this.api}/vehicules/${id}/indisponibilites/${indispo}/`);
  }

  // Dispositifs
  dispositifs(institution: string): Observable<ModeleDispositif[]> {
    return this.http.get<ModeleDispositif[]>(`${this.api}/modeles-dispositif/`, { params: { institution } });
  }
  enregistrerDispositif(corps: Record<string, unknown>, id?: string): Observable<ModeleDispositif> {
    return id ? this.http.patch<ModeleDispositif>(`${this.api}/modeles-dispositif/${id}/`, corps)
              : this.http.post<ModeleDispositif>(`${this.api}/modeles-dispositif/`, corps);
  }
  supprimerDispositif(id: string): Observable<void> {
    return this.http.delete<void>(`${this.api}/modeles-dispositif/${id}/`);
  }

  prevoir(id: string, criteres: Record<string, string>): Observable<Prevision> {
    let params = new HttpParams();
    Object.entries(criteres).forEach(([k, v]) => { if (v) { params = params.set(k, v); } });
    return this.http.get<Prevision>(`${this.api}/modeles-dispositif/${id}/prevision/`, { params });
  }
}
