import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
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

export interface ModeleVehicule {
  id: string;
  institution: string;
  nom: string;
  places: number | null;
  caracteristiques: string[];
  description: string;
  actif: boolean;
  equipage_detail: RoleExige[];
  vehicules: number;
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
  indicatif: string;
  immatriculation: string;
  remarque: string;
  actif: boolean;
  etat: { code: string; libelle: string; jusqu_au?: string | null };
  indisponibilites: IndisponibiliteVehicule[];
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
  vehicules(institution: string): Observable<Vehicule[]> {
    return this.http.get<Vehicule[]>(`${this.api}/vehicules/`, { params: { institution } });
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
