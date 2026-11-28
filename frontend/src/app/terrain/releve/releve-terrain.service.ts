import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { MonEngagement } from '../../shared/components/common/depart-retour/depart-retour.component';
import { FicheEquipe, Releve, VehiculePersonnel } from '../../pages/mon-releve/mon-releve.component';
import { VeilleTerrain } from './regles-releve';

/** Quand l'application propose « je pars » (28/11/2026) : une mobilisation demandée, ou un
 * poste qui commence dans moins de trois heures (core/engagements_personnels.moments_de_depart). */
export interface MomentDepart {
  cible: string;
  nom: string;
  raison: 'mobilisation' | 'poste';
  detail: string;
  debut: string | null;
  fin: string | null;
}

export type EngagementTerrain = MonEngagement & {
  moments?: MomentDepart[];
  en_cours: (NonNullable<MonEngagement['en_cours']> & { motif_propose?: string; arrivee_proposee?: string }) | null;
};

/** Le retour, tel qu'on l'envoie : seulement ce que la personne a dit. */
export type CorpsRetour = Partial<Record<'kilometres' | 'compteur_arrivee' | 'lieu_arrivee' | 'motif' | 'peage' | 'stationnement', string>>
  & { aller_retour?: boolean };

/**
 * Ce que l'espace terrain demande pour le départ, le retour, le relevé et la veille : les mêmes
 * adresses que l'application Android (mon-engagement, mon-releve, releves-equipe, mes-vehicules,
 * carte-terrain/veille), pour que le serveur ne fasse aucune différence.
 */
@Injectable({ providedIn: 'root' })
export class ReleveTerrainService {
  private http = inject(HttpClient);
  private api = environment.apiUrl;

  engagement(): Observable<EngagementTerrain> {
    return this.http.get<EngagementTerrain>(`${this.api}/mon-engagement/`);
  }

  partir(cible: string, equipe: string | null, departDe: string, vehicule: string | null, compteur: string): Observable<EngagementTerrain> {
    const [genre, id] = cible.split(':');
    const deplacement = vehicule ? { vehicule_personnel: vehicule, ...(compteur.trim() ? { compteur_depart: compteur.trim() } : {}) } : {};
    return this.http.post<EngagementTerrain>(`${this.api}/mon-engagement/`, genre === 'm'
      ? { geste: 'partir', manifestation: id, depart_de: departDe, ...deplacement }
      : { geste: 'partir', crise: id, equipe, depart_de: departDe, ...deplacement });
  }

  rentrer(retourA: string, retour: CorpsRetour): Observable<EngagementTerrain & { ligne_rentree?: string | null }> {
    return this.http.post<EngagementTerrain & { ligne_rentree?: string | null }>(`${this.api}/mon-engagement/`,
      { geste: 'rentrer', retour_a: retourA, ...retour });
  }

  releve(du: string, au: string): Observable<Releve> {
    return this.http.get<Releve>(`${this.api}/mon-releve/`, { params: { du, au } });
  }

  enregistrerSortie(corps: Record<string, unknown>, id?: string): Observable<unknown> {
    return id ? this.http.patch(`${this.api}/mon-releve/${id}/`, corps) : this.http.post(`${this.api}/mon-releve/`, corps);
  }

  retirerSortie(id: string): Observable<unknown> {
    return this.http.delete(`${this.api}/mon-releve/${id}/`);
  }

  /** Péage, stationnement (montant) ou autre justificatif (photo seule). */
  ajouterFrais(ligne: string, nature: string, montant: string, photo: Blob | null): Observable<unknown> {
    const corps = new FormData();
    corps.append('nature', nature);
    if (nature !== 'AUTRE' && montant.trim()) corps.append('montant', montant.trim());
    if (photo) corps.append('fichier', photo, 'justificatif.jpg');
    return this.http.post(`${this.api}/mon-releve/${ligne}/frais/`, corps);
  }

  retirerFrais(ligne: string, frais: string): Observable<unknown> {
    return this.http.delete(`${this.api}/mon-releve/${ligne}/frais/${frais}/`);
  }

  ajouterVehicule(v: { genre: string; libelle: string; immatriculation: string; puissance_cv: string }): Observable<VehiculePersonnel> {
    return this.http.post<VehiculePersonnel>(`${this.api}/mes-vehicules/`, v);
  }

  retirerVehicule(id: string): Observable<unknown> {
    return this.http.delete(`${this.api}/mes-vehicules/${id}/`);
  }

  renoncer(institution: string, annee: number, adresse: string): Observable<unknown> {
    return this.http.post(`${this.api}/mon-releve/abandon/`, { institution, annee, adresse: adresse.trim() });
  }

  relevesEquipe(du: string, au: string): Observable<{ fiches: FicheEquipe[] }> {
    return this.http.get<{ fiches: FicheEquipe[] }>(`${this.api}/releves-equipe/`, { params: { du, au } });
  }

  relire(ligne: string, geste: 'valider' | 'renvoyer', remarque = ''): Observable<unknown> {
    return this.http.post(`${this.api}/releves-equipe/`, { ligne, geste, remarque: remarque.trim() });
  }

  /** Un fichier protégé (PDF, justificatif, reçu) : il faut le jeton, donc pas de simple lien. */
  fichier(chemin: string): Observable<Blob> {
    return this.http.get(`${this.api}/${chemin}`, { responseType: 'blob' });
  }

  /** La position, arrondie à une centaine de mètres, sert aux stations les plus proches ; le
   * serveur ne la garde pas. */
  veille(position: { latitude: number; longitude: number } | null): Observable<VeilleTerrain> {
    const params: Record<string, string> = position
      ? { lat: String(Math.round(position.latitude * 1000) / 1000), lon: String(Math.round(position.longitude * 1000) / 1000) } : {};
    return this.http.get<VeilleTerrain>(`${this.api}/carte-terrain/veille/`, { params });
  }
}
