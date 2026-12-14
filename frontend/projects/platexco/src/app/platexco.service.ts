import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, map, tap } from 'rxjs';
import { environment } from '../../../../src/environments/environment';

export type TypeAnnonce = 'PRET' | 'ECHANGE' | 'DON';
export type Portee = 'defaut' | 'region' | 'france';

export interface Choix { code: string; libelle: string; }

export interface Moi {
  admis: boolean;
  message?: string;
  /** Zone des données : PROD, ou DEMO (données fictives). */
  zone?: 'PROD' | 'DEMO';
  /** Compte de démonstration : il ne travaille qu'en zone de démonstration. */
  demo_seulement?: boolean;
  /** Le compte peut passer en démonstration (un administrateur la lui a ouverte). */
  demo_possible?: boolean;
  collectivite?: { id: string; nom: string; commune_nom: string | null; departement_code: string | null };
  nom?: string;
  utilisateur_id?: string;
  peut_agir?: boolean;
  est_referent?: boolean;
  peut_designer?: boolean;
  a_valider?: number;
  rayon_limitrophe_km?: number;
  position?: [number, number] | null;
  choix?: { type: Choix[]; nature: Choix[]; categorie: Choix[]; disponibilite: Choix[] };
}

export interface Collectivite { id: string; nom: string; commune_nom: string | null; departement_code: string | null; }
export interface Creneau { id?: string; debut: string; fin: string; }

export interface Annonce {
  id: string;
  institution: Collectivite;
  type: TypeAnnonce; type_libelle: string;
  nature: 'OBJET' | 'SERVICE'; nature_libelle: string;
  categorie: string; categorie_libelle: string;
  titre: string; description: string; quantite: string; etoiles: number;
  contrepartie_souhaitee: string;
  disponibilite: 'IMMEDIATE' | 'DELAI' | 'PLANNING'; delai_jours: number | null;
  /** Mobilisable en cas d'urgence, de crise ou de situation exceptionnelle. */
  mobilisable_crise: boolean;
  /** Lieu de stockage, partagé avec les stocks d'Assista-Crise. L'adresse n'est donnée qu'à la collectivité qui publie. */
  lieu_stockage: string | null; lieu_stockage_nom: string | null; lieu_stockage_adresse: string | null;
  /** Le contact choisi dans l'annuaire de la collectivité (partagé avec Assista-Crise). */
  contact: string | null;
  contact_nom: string; contact_fonction: string; contact_telephone: string; contact_email: string | null;
  etat: 'BROUILLON' | 'PUBLIEE' | 'RETIREE';
  cree_le: string; publiee_le: string | null;
  photos: { id: string; url: string }[];
  creneaux: Creneau[];
  distance_km: number | null;
  /** Centre de la commune de la collectivité, [lon, lat] ; null si la commune est inconnue. */
  position: [number, number] | null;
  est_a_nous: boolean;
}

export interface Echange {
  id: string; annonce_id: string | null;
  fournisseur: Collectivite; beneficiaire: Collectivite;
  titre: string; type: TypeAnnonce; type_libelle: string; nature: string; categorie: string;
  etoiles: number; contrepartie: string; etoiles_contrepartie: number;
  debut: string | null; fin: string | null; message: string;
  crise_id: string | null; crise_nom: string | null;
  etat: 'PROPOSE' | 'VALIDE' | 'REFUSE' | 'ANNULE'; etat_libelle: string;
  propose_le: string; valide_fournisseur_le: string | null; valide_beneficiaire_le: string | null;
  date_effet: string | null; motif: string;
  sens: 'FOURNI' | 'RECU' | null; a_valider_par_nous: boolean; nous_avons_valide: boolean;
}

export interface Compte {
  echanges: number; etoiles_fournies: number; etoiles_recues: number;
  par_type: Record<TypeAnnonce, number>; partenaires: number;
}

export interface Recap {
  institution: { id: string; nom: string };
  annee: number; periode: string; libelle: string; debut: string; fin: string;
  quotidien: Compte; crise: Compte;
  detail: { id: string; date: string; titre: string; type: TypeAnnonce; nature: string; sens: 'FOURNI' | 'RECU';
            partenaire: string; etoiles: number; contrepartie: string; etoiles_contrepartie: number; crise: string | null }[];
  trimestres?: { periode: string; libelle: string; quotidien: Compte; crise: Compte }[];
}

export interface Reseau {
  departement: string | null; libelle?: string;
  quotidien?: { echanges: number; etoiles: number; par_type: Record<TypeAnnonce, number> };
  crise?: { echanges: number; etoiles: number; par_type: Record<TypeAnnonce, number> };
  collectivites_actives?: number;
  categories?: { categorie: string; libelle: string; echanges: number }[];
}

export interface AdresseSuggeree { libelle: string; position: [number, number]; }

export interface ContactAnnuaire {
  id: string; prenom: string; nom: string; nom_affiche: string; fonction: string; telephone: string; email: string;
  /** Faux tant que la personne invitée n'a pas activé son compte. */
  actif: boolean;
}
export interface NouveauContact { prenom: string; nom: string; fonction: string; telephone: string; email: string; }

export interface LieuStockage { id: string; nom: string; adresse: string; }

export interface Membre { id: string; nom: string; contact_principal: boolean; referent: boolean; designe: boolean; }

export interface FiltresAnnonces {
  q?: string; type?: string; categorie?: string; nature?: string;
  etoiles_max?: number | null; portee?: Portee; distance_max?: number | null; tri?: string; mes?: '1';
  mobilisable?: '1' | '';
}

@Injectable({ providedIn: 'root' })
export class PlatexcoService {
  private http = inject(HttpClient);
  private readonly api = `${environment.apiUrl}/platexco`;

  /** Ce que le serveur dit de la personne, gardé pour l'en-tête (badge « à valider »). */
  readonly moi = signal<Moi | null>(null);

  chargerMoi(): Observable<Moi> {
    return this.http.get<Moi>(`${this.api}/moi/`).pipe(tap(m => this.moi.set(m)));
  }

  annonces(filtres: FiltresAnnonces): Observable<Annonce[]> {
    let params = new HttpParams();
    for (const [cle, valeur] of Object.entries(filtres)) {
      if (valeur !== undefined && valeur !== null && valeur !== '') params = params.set(cle, String(valeur));
    }
    return this.http.get<Annonce[]>(`${this.api}/annonces/`, { params });
  }

  /** Les lieux de stockage de la collectivité, ceux de la gestion des stocks d'Assista-Crise. */
  lieuxStockage(): Observable<LieuStockage[]> {
    return this.http.get<LieuStockage[]>(`${this.api}/lieux-stockage/`);
  }

  creerLieuStockage(nom: string, adresse: string, position: [number, number] | null = null): Observable<LieuStockage> {
    return this.http.post<LieuStockage>(`${this.api}/lieux-stockage/`, {
      nom, adresse, longitude: position?.[0] ?? null, latitude: position?.[1] ?? null });
  }

  /** L'annuaire de la collectivité, celui d'Assista-Crise. */
  contacts(): Observable<ContactAnnuaire[]> {
    return this.http.get<ContactAnnuaire[]>(`${this.api}/contacts/`);
  }

  /** Ajoute la personne à l'annuaire (compte créé dans Assista-Crise) et l'invite par e-mail sur les deux plateformes. */
  creerContact(c: NouveauContact): Observable<ContactAnnuaire> {
    return this.http.post<ContactAnnuaire>(`${this.api}/contacts/`, c);
  }

  /** Suggestions d'adresses, par le relais d'Assista-Crise (Géoplateforme de l'IGN) : le navigateur
   *  ne parle qu'à notre serveur. `pres_de` [lon, lat] classe d'abord les adresses proches. */
  rechercherAdresse(q: string, presDe: [number, number] | null): Observable<AdresseSuggeree[]> {
    let params = new HttpParams().set('q', q).set('limit', 6);
    if (presDe) params = params.set('lon', presDe[0]).set('lat', presDe[1]);
    return this.http.get<{ features?: { geometry: { coordinates: [number, number] }; properties: { label: string } }[] }>(
      `${environment.apiUrl}/adresses/recherche/`, { params },
    ).pipe(map(r => (r.features ?? []).map(f => ({ libelle: f.properties.label, position: f.geometry.coordinates }))));
  }

  annonce(id: string): Observable<Annonce> {
    return this.http.get<Annonce>(`${this.api}/annonces/${id}/`);
  }

  creerAnnonce(donnees: Partial<Annonce> & { publier?: boolean }): Observable<Annonce> {
    return this.http.post<Annonce>(`${this.api}/annonces/`, donnees);
  }

  modifierAnnonce(id: string, donnees: Partial<Annonce>): Observable<Annonce> {
    return this.http.patch<Annonce>(`${this.api}/annonces/${id}/`, donnees);
  }

  publier(id: string): Observable<Annonce> {
    return this.http.post<Annonce>(`${this.api}/annonces/${id}/publier/`, {});
  }

  retirer(id: string): Observable<Annonce> {
    return this.http.post<Annonce>(`${this.api}/annonces/${id}/retirer/`, {});
  }

  supprimer(id: string): Observable<void> {
    return this.http.delete<void>(`${this.api}/annonces/${id}/`);
  }

  ajouterPhoto(id: string, fichier: File): Observable<{ id: string; url: string }> {
    const corps = new FormData();
    corps.append('fichier', fichier);
    return this.http.post<{ id: string; url: string }>(`${this.api}/annonces/${id}/photos/`, corps);
  }

  retirerPhoto(id: string, photoId: string): Observable<void> {
    return this.http.delete<void>(`${this.api}/annonces/${id}/photos/${photoId}/`);
  }

  remplacerCreneaux(id: string, creneaux: Creneau[]): Observable<Annonce> {
    return this.http.put<Annonce>(`${this.api}/annonces/${id}/creneaux/`, creneaux);
  }

  /** Les photos passent par l'API (droits vérifiés) : lues en blob, jamais en lien direct. */
  photo(url: string): Observable<Blob> {
    const chemin = url.replace(/^\/api/, environment.apiUrl);
    return this.http.get(chemin, { responseType: 'blob' });
  }

  echanges(params: { etat?: string; a_valider?: '1' } = {}): Observable<Echange[]> {
    return this.http.get<Echange[]>(`${this.api}/echanges/`, { params: params as Record<string, string> });
  }

  proposerEchange(donnees: {
    annonce_id: string; beneficiaire_id?: string; debut?: string | null; fin?: string | null;
    etoiles?: number; contrepartie?: string; etoiles_contrepartie?: number; message?: string; crise_id?: string | null;
  }): Observable<Echange> {
    return this.http.post<Echange>(`${this.api}/echanges/`, donnees);
  }

  valider(id: string): Observable<Echange> {
    return this.http.post<Echange>(`${this.api}/echanges/${id}/valider/`, {});
  }

  refuser(id: string, motif: string): Observable<Echange> {
    return this.http.post<Echange>(`${this.api}/echanges/${id}/refuser/`, { motif });
  }

  annuler(id: string, motif = ''): Observable<Echange> {
    return this.http.post<Echange>(`${this.api}/echanges/${id}/annuler/`, { motif });
  }

  document(id: string): Observable<Blob> {
    return this.http.get(`${this.api}/echanges/${id}/document/`, { responseType: 'blob' });
  }

  collectivites(q: string): Observable<Collectivite[]> {
    return this.http.get<Collectivite[]>(`${this.api}/collectivites/`, { params: { q } });
  }

  recap(annee: number, periode: string): Observable<Recap> {
    return this.http.get<Recap>(`${this.api}/recap/`, { params: { annee, periode } });
  }

  recapPdf(annee: number, periode: string): Observable<Blob> {
    return this.http.get(`${this.api}/recap/pdf/`, { params: { annee, periode }, responseType: 'blob' });
  }

  reseau(annee: number, periode: string): Observable<Reseau> {
    return this.http.get<Reseau>(`${this.api}/reseau/`, { params: { annee, periode } });
  }

  referents(): Observable<{ par_defaut: boolean; membres: Membre[] }> {
    return this.http.get<{ par_defaut: boolean; membres: Membre[] }>(`${this.api}/referents/`);
  }

  designer(utilisateur: string, referent: boolean): Observable<{ par_defaut: boolean; membres: Membre[] }> {
    return this.http.post<{ par_defaut: boolean; membres: Membre[] }>(`${this.api}/referents/`, { utilisateur, referent });
  }
}

/** Enregistre un blob reçu de l'API sous le nom donné. */
export function telecharger(blob: Blob, nom: string): void {
  const lien = document.createElement('a');
  lien.href = URL.createObjectURL(blob);
  lien.download = nom;
  lien.click();
  setTimeout(() => URL.revokeObjectURL(lien.href), 5000);
}

/** Message lisible d'une erreur de l'API (DRF : detail, ou champ → liste de messages). */
export function messageErreur(err: { status?: number; error?: unknown }, parDefaut = 'Une erreur est survenue.'): string {
  const e = err?.error as Record<string, unknown> | null | undefined;
  if (err?.status === 0) return 'Le serveur ne répond pas. Vérifiez la connexion.';
  // 403 sans JSON : c'est le pare-feu applicatif (WAF) qui a refusé la requête avant l'API
  // (recherche contenant du SQL, par exemple). Un refus de l'API, lui, porte un « detail ».
  if (err?.status === 403 && (e === null || e === undefined || typeof e !== 'object')) {
    return 'Requête refusée par le pare-feu (mots ou caractères réservés). Reformulez votre recherche.';
  }
  if (e && typeof e === 'object') {
    if (typeof e['detail'] === 'string') return e['detail'];
    const premier = Object.values(e)[0];
    if (Array.isArray(premier) && typeof premier[0] === 'string') return premier[0];
    if (typeof premier === 'string') return premier;
  }
  return parDefaut;
}

/** Période courante de l'année civile : [année, 'T1'..'T4']. */
export function trimestreCourant(date = new Date()): [number, string] {
  return [date.getFullYear(), `T${Math.floor(date.getMonth() / 3) + 1}`];
}
