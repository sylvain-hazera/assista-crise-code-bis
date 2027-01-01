import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { Dossier } from '../shared/models/dossier.model';

/** `apprendre: true` (cellule de crise) : l'équipe est enregistrée comme prenant la compétence du
 * dossier sur la crise -- voir apprendre_affectation côté backend. */
export interface Apprentissage {
  id: string;
  cree: boolean;
  competence_nom: string;
  equipe_nom: string;
  dossiers_resuggeres: number;
}

@Injectable({
  providedIn: 'root'
})
export class DossierService {

  private url = `${environment.apiUrl}/dossiers`;

  constructor(private http: HttpClient) {}

  getAll(): Observable<Dossier[]> {
    return this.http.get<Dossier[]>(`${this.url}/`);
  }

  /** Les dossiers d'une crise, filtrés côté serveur (29/11/2026) : la page Cellule de crise
   * chargeait tous les dossiers de la zone, plusieurs fois, pour n'en garder qu'une crise. */
  parCrise(crise: string, statuts: string[] = []): Observable<Dossier[]> {
    const params: Record<string, string> = { crise };
    if (statuts.length) params['statut'] = statuts.join(',');
    return this.http.get<Dossier[]>(`${this.url}/`, { params });
  }

  /** Passe le dossier à un autre poste de la cellule (Soutien, Logistique, Coordination). */
  transmettre(id: string, poste: string, motif = ''): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/transmettre/`, { poste, motif });
  }

  getMaFile(): Observable<Dossier[]> {
    return this.http.get<Dossier[]>(`${this.url}/ma_file/`);
  }

  /** GET /api/dossiers/vue_mairie/ — dossiers dont la demande, le signalement ou l'équipe
   * relève de la commune de l'institution de l'utilisateur appelant. */
  vueMairie(): Observable<Dossier[]> {
    return this.http.get<Dossier[]>(`${this.url}/vue_mairie/`);
  }

  getById(id: string): Observable<Dossier> {
    return this.http.get<Dossier>(`${this.url}/${id}/`);
  }

  markViewed(id: string): Observable<{ status: string }> {
    return this.http.post<{ status: string }>(`${this.url}/${id}/mark_viewed/`, {});
  }

  cloturer(id: string, statut: 'CLOTURE' | 'RESOLU' = 'CLOTURE'): Observable<{ status: string; statut: string }> {
    return this.http.post<{ status: string; statut: string }>(`${this.url}/${id}/cloturer/`, { statut });
  }

  /** POST /api/dossiers/<id>/terminer-terrain/ — le chef a fini : le dossier attend la clôture,
   * que la collectivité garde. */
  terminerTerrain(id: string): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/terminer-terrain/`, {});
  }

  /** Réservé au chef/régulateur de l'équipe affectée (ou institutionnel) : ne touche jamais
   * qu'aux champs priorite/ordre, jamais au reste du dossier. */
  definirPriorite(id: string, changes: { priorite?: string; ordre?: number }): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/definir-priorite/`, changes);
  }

  /** POST /api/dossiers/<id>/marquer-important/ — bascule le signalement "important" (notifie
   * les régulateurs concernés au passage à true). Accessible à tout participant du dossier. */
  marquerImportant(id: string): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/marquer-important/`, {});
  }

  /** POST /api/dossiers/<id>/requalifier/ — famille, pour qui, catégorie d'animaux de la
   * demande (classement « quoi + pour qui », 27/11/2026). Encore en attente, le dossier est
   * rapproché à nouveau de l'équipe la plus spécialisée. */
  requalifier(id: string, corps: { request_type?: string; beneficiaire?: string | null; categorie_animaux?: string | null }): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/requalifier/`, corps);
  }

  /** POST /api/dossiers/<id>/affecter-equipe/ — affecte (ou réaffecte) une équipe directement
   * depuis la vue régulateur, peuple les participants et notifie ses régulateurs. Réservé
   * institutionnel. */
  affecterEquipe(id: string, equipeId: string, apprendre = false): Observable<Dossier & { apprentissages?: Apprentissage[] }> {
    return this.http.post<Dossier & { apprentissages?: Apprentissage[] }>(`${this.url}/${id}/affecter-equipe/`, {
      equipe: equipeId, ...(apprendre ? { apprendre: true } : {}),
    });
  }

  /** POST /api/dossiers/<id>/definir-statut/ — statuts intermédiaires uniquement (avant
   * affectation, en attente, affecté, en cours) ; utiliser cloturer() pour CLOTURE/RESOLU. */
  definirStatut(id: string, statut: string): Observable<Dossier> {
    return this.http.post<Dossier>(`${this.url}/${id}/definir-statut/`, { statut });
  }

  /** POST /api/dossiers/affecter-equipe-masse/ — réaffecte plusieurs dossiers à une même équipe
   * en une fois (même effet que affecterEquipe appelé dossier par dossier). Réservé
   * institutionnel. */
  affecterEquipeBulk(dossierIds: string[], equipeId: string, apprendre = false): Observable<{ affectes: number; dossiers: Dossier[]; apprentissages?: Apprentissage[] }> {
    return this.http.post<{ affectes: number; dossiers: Dossier[]; apprentissages?: Apprentissage[] }>(`${this.url}/affecter-equipe-masse/`, {
      dossiers: dossierIds, equipe: equipeId, ...(apprendre ? { apprendre: true } : {}),
    });
  }
}

