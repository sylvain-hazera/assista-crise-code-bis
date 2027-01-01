import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';
import { ReglageAccord } from '../shared/models/implication.model';

export type StatutMobilisation = 'PREPARATION' | 'PROPOSEE' | 'ACCEPTEE' | 'ENGAGEE' | 'DEMOBILISEE' | 'ANNULEE';

export interface EquipeMobilisee {
  id: string;
  nom: string;
  /** TERRAIN (dans le pool des régulateurs) ou PC (poste de commandement). */
  nature?: 'TERRAIN' | 'PC';
  chef: string | null;
  chef_nom: string | null;
  membres: { id: string; nom: string }[];
}

export interface LigneMaterielMobilise {
  id: string;
  article: string;
  designation: string;
  quantite: number;
  unite: string;
  depot: string;
  /** Renseignée : lié à cette équipe (un véhicule) ; vide : mis à disposition de la mairie. */
  equipe: string | null;
  equipe_nom: string | null;
  sorti_le: string | null;
  rendu_le: string | null;
}

export interface Mobilisation {
  id: string;
  institution: string;
  institution_nom: string;
  crise: string;
  crise_nom: string;
  statut: StatutMobilisation;
  statut_libelle: string;
  campagne: string | null;
  campagne_bilan: { disponibles: number; indisponibles: number; sans_reponse: number } | null;
  implication: string | null;
  implication_statut: string | null;
  reponses_communes: { acceptees: ReglageAccord[]; refusees: string[] };
  equipes: EquipeMobilisee[];
  materiel: LigneMaterielMobilise[];
  /** Véhicules du parc partis avec une équipe (16/12/2026). */
  vehicules: VehiculeMobilise[];
  appareils?: AppareilMobilise[];
  point_rendez_vous: string | null;
  point_rendez_vous_nom: string | null;
  lieu_rendez_vous: string;
  validee_le: string | null;
  demobilisee_le: string | null;
  date_creation: string;
  /** Hors du périmètre d'intervention, à titre exceptionnel (16/12/2026). */
  hors_perimetre: boolean;
  motif_hors_perimetre: string;
  bilan?: { envoyes?: number; ordres?: number; suggestions?: number; equipes_sans_competence?: string[] };
  /** Rendu à la composition d'une équipe : ce que le bureau doit vérifier, sans l'arrêter. */
  avertissement?: string;
  /** Rendu à l'ajout d'un véhicule : ce qui manque à l'équipe pour l'armer. */
  equipage_manquant?: EquipageManquant[];
}

export interface EquipageManquant { role: string; qualifications: string[]; manque: number; }

export interface VehiculeMobilise {
  id: string;
  vehicule: string;
  indicatif: string;
  modele: string;
  equipe: string;
  equipe_nom: string;
  rendu_le: string | null;
  equipage_manquant: EquipageManquant[];
}

/** Un appareil suivi à l'unité (radio, DSA, bouteille) parti avec la mobilisation. */
export interface AppareilMobilise {
  id: string; appareil: string; designation: string; numero: string;
  equipe: string | null; equipe_nom: string | null; retour: '' | 'RENDU' | 'HS' | 'MANQUANT'; rendu_le: string | null;
}

export interface AppareilDisponible {
  id: string; designation: string; numero: string; depot: string; etat: string; etat_libelle: string; pris: boolean;
}

export interface VehiculeDuParc {
  id: string;
  indicatif: string;
  modele: string;
  genre?: 'VEHICULE' | 'REMORQUE' | 'LOT';
  /** Déjà prévu sur une mobilisation en cours. */
  prevu: boolean;
  /** Motif d'une indisponibilité en cours (maintenance…), sinon null. */
  indisponible: string | null;
}

export interface Present {
  utilisateur: string;
  nom: string;
  creneaux_declares: number;
  date_reponse: string | null;
  dans_une_equipe: boolean;
}

export interface Presents {
  disponibles: Present[];
  indisponibles: Present[];
  sans_reponse: Present[];
}

export interface LigneStockLibre {
  article: string;
  designation: string;
  unite: string;
  depot: string;
  depot_nom: string;
  libre: number;
}

export interface LignePool {
  id: string;
  designation: string;
  quantite: number;
  unite: string;
  lie_a_equipe: boolean;
  affecte_equipe: { id: string; nom: string } | null;
  affecte_point: { id: string; nom: string } | null;
}

/** Ce qu'une association a mis à disposition d'une collectivité sur une crise. */
export interface MoyensMobilises {
  id: string;
  association: string;
  statut: StatutMobilisation;
  validee_le: string | null;
  equipes: {
    id: string; nom: string; chef: string | null; effectif: number; membres: string[]; competences: string[];
    accueil: { id: string; nom: string } | null; mission: string | null; materiel: LignePool[];
    vehicules?: { indicatif: string; modele: string }[];
    /** PC : au poste de commandement, pas à envoyer en mission. */
    nature?: 'TERRAIN' | 'PC';
    appareils?: string[];
  }[];
  materiel_disponible: LignePool[];
}

/** Mobilisation d'une association sur une crise (backend core/mobilisations.py, 15/12/2026). */
@Injectable({ providedIn: 'root' })
export class MobilisationService {
  private url = `${environment.apiUrl}/mobilisations`;

  constructor(private http: HttpClient) {}

  lister(crise?: string): Observable<Mobilisation[]> {
    return this.http.get<Mobilisation[]>(`${this.url}/`, { params: crise ? { crise } : {} });
  }
  lire(id: string): Observable<Mobilisation> { return this.http.get<Mobilisation>(`${this.url}/${id}/`); }
  /** Hors du périmètre : refusé sans `motifHorsPerimetre` (réponse `hors_perimetre: true`). */
  creer(institution: string, crise: string, motifHorsPerimetre = ''): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/`, motifHorsPerimetre
      ? { institution, crise, motif_hors_perimetre: motifHorsPerimetre } : { institution, crise });
  }
  appel(id: string, corps: { texte?: string; periode_debut: string; periode_fin: string; creneaux?: string[]; canaux: string[] }): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/appel/`, corps);
  }
  presents(id: string): Observable<Presents> { return this.http.get<Presents>(`${this.url}/${id}/presents/`); }
  stock(id: string): Observable<LigneStockLibre[]> { return this.http.get<LigneStockLibre[]>(`${this.url}/${id}/stock/`); }
  parc(id: string): Observable<VehiculeDuParc[]> { return this.http.get<VehiculeDuParc[]>(`${this.url}/${id}/parc/`); }
  ajouterVehicule(id: string, vehicule: string, equipe: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/vehicule/`, { vehicule, equipe });
  }
  retirerVehicule(id: string, ligne: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/retirer-vehicule/`, { ligne });
  }
  /** Une équipe de mission ; `depuis` = l'équipe permanente dont le bureau est parti. */
  composerEquipe(id: string, corps: { nom: string; membres: string[]; chef: string | null; depuis: string | null; nature?: string }): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/composer/`, corps);
  }
  ajouterEquipe(id: string, equipe: string, chef: string | null): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/equipe/`, { equipe, chef });
  }
  deplacerMembre(id: string, membre: string, vers: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/deplacer-membre/`, { membre, vers });
  }
  appareilsDisponibles(id: string): Observable<AppareilDisponible[]> {
    return this.http.get<AppareilDisponible[]>(`${this.url}/${id}/appareils-disponibles/`);
  }
  ajouterAppareil(id: string, appareil: string, equipe: string | null): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/appareil/`, { appareil, equipe });
  }
  retirerAppareil(id: string, ligne: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/retirer-appareil/`, { ligne });
  }
  pointerAppareil(id: string, ligne: string, retour: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/pointer-appareil/`, { ligne, retour });
  }
  retirerEquipe(id: string, equipe: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/retirer-equipe/`, { equipe });
  }
  ajouterMateriel(id: string, corps: { article: string; depot: string; quantite: number; equipe: string | null }): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/materiel/`, corps);
  }
  retirerMateriel(id: string, ligne: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/retirer-materiel/`, { ligne });
  }
  proposer(id: string, themes: string[], message: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/proposer/`, { themes, message });
  }
  valider(id: string, point: string | null, lieu: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/valider/`, { point, lieu });
  }
  demobiliser(id: string, equipe?: string): Observable<Mobilisation> {
    return this.http.post<Mobilisation>(`${this.url}/${id}/demobiliser/`, equipe ? { equipe } : {});
  }
  annuler(id: string): Observable<Mobilisation> { return this.http.post<Mobilisation>(`${this.url}/${id}/annuler/`, {}); }

  // ── Côté collectivité ──
  pool(crise: string): Observable<MoyensMobilises[]> {
    return this.http.get<MoyensMobilises[]>(`${this.url}/pool/`, { params: { crise } });
  }
  rattacher(id: string, equipe: string, accueil: string): Observable<unknown> {
    return this.http.post(`${this.url}/${id}/rattacher/`, { equipe, accueil });
  }
  detacher(id: string, equipe: string): Observable<unknown> {
    return this.http.post(`${this.url}/${id}/detacher/`, { equipe });
  }
  envoyer(id: string, equipe: string, titre: string, point: string | null): Observable<unknown> {
    return this.http.post(`${this.url}/${id}/mission/`, { equipe, titre, point });
  }
  affecterMateriel(id: string, ligne: string, cible: { equipe?: string; point?: string }): Observable<unknown> {
    return this.http.post(`${this.url}/${id}/affecter-materiel/`, { ligne, ...cible });
  }
}
