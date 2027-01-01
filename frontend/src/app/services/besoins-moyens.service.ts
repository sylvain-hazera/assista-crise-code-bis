import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { BesoinMoyens, Dossier } from '../shared/models/dossier.model';
import { identifiantUnique } from '../shared/utils/identifiant';

/** « Il manque quelque chose » : ce que l'équipe déclare. L'identifiant, tiré ici, permet de
 * renvoyer la même saisie au retour du réseau sans rien créer en double. */
export interface SaisieBesoin {
  identifiant_client: string;
  genre: 'MATERIEL' | 'RENFORT';
  libelle: string;
  quantite: number;
  urgent: boolean;
  precision: string;
}

export interface LieuStock { article: string; designation: string; unite: string; depot: string; depot_nom: string; libre: number; }

export interface BesoinATrouver extends BesoinMoyens {
  dossier: string;
  numero: string;
  titre: string;
  commune: string | null;
  priorite: Dossier['priorite'];
  equipe: string | null;
  equipe_nom: string | null;
  a_confirmer: boolean;
  proposition: LieuStock | null;
}

/** Un besoin, tous dossiers confondus : « Sacs de sable : 340 demandés, 12 dossiers ». */
export interface GroupeBesoin {
  cle: string;
  genre: SaisieBesoin['genre'];
  libelle: string;
  etiquette: string;
  demande: number;
  dossiers: number;
  urgents: number;
  libre: number;
  servables: number;
  lieux: LieuStock[];
  besoins: BesoinATrouver[];
}

export interface TableauMoyens { groupes: GroupeBesoin[]; a_mettre_en_place: number; missions: { id: string; titre: string }[]; }

export interface LigneAServir { besoin: string; article?: string; depot?: string; quantite?: number; }

/** Ce qui manque le plus souvent ; on peut toujours écrire autre chose. */
export const BESOINS_COURANTS: Record<SaisieBesoin['genre'], string[]> = {
  MATERIEL: ['Sacs de sable', 'Bâches', 'Pompe', 'Groupe électrogène', 'Batardeau', 'Couvertures'],
  RENFORT: ['Électricien', 'Plombier', 'Couvreur', 'Bûcheron', 'Personnel soignant', 'Bras supplémentaires'],
};

export function saisieVide(): SaisieBesoin {
  return { identifiant_client: identifiantUnique(), genre: 'MATERIEL', libelle: '', quantite: 1, urgent: false, precision: '' };
}

/** La tournée d'une équipe, toutes missions mêlées : l'urgent d'abord, puis l'ordre voulu par le chef. */
export function trierTournee(dossiers: Dossier[]): Dossier[] {
  const rang: Record<string, number> = { URGENTE: 0, NORMALE: 1, BASSE: 2 };
  return [...dossiers].sort((a, b) => (rang[a.priorite] ?? 1) - (rang[b.priorite] ?? 1) || (a.ordre ?? 0) - (b.ordre ?? 0));
}

/** Backend : core/besoins_moyens.py et core/views_besoins_moyens.py. */
@Injectable({ providedIn: 'root' })
export class BesoinsMoyensService {
  private readonly http = inject(HttpClient);
  private readonly url = `${environment.apiUrl}/besoins-moyens`;

  declarer(dossier: string, saisie: SaisieBesoin): Observable<Dossier> {
    return this.http.post<Dossier>(`${environment.apiUrl}/dossiers/${dossier}/besoins/`, saisie);
  }

  tableau(crise: string): Observable<TableauMoyens> {
    return this.http.get<TableauMoyens>(`${this.url}/`, { params: { crise } });
  }

  servir(corps: { lignes: LigneAServir[]; equipe: string; mission?: string; mission_titre?: string }):
      Observable<{ servis: number; dossiers: number; equipe: string }> {
    return this.http.post<{ servis: number; dossiers: number; equipe: string }>(`${this.url}/servir/`, corps);
  }

  confirmer(besoin: string): Observable<unknown> { return this.http.post(`${this.url}/${besoin}/confirmer/`, {}); }

  annuler(besoin: string, motif = ''): Observable<{ dossier_statut: string }> {
    return this.http.post<{ dossier_statut: string }>(`${this.url}/${besoin}/annuler/`, { motif });
  }
}
