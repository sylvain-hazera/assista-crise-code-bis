import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../../../environments/environment';

export type FenetreMeshCore = '6h' | '24h' | '7j';

/** backend/core/tableau_meshcore.py */
export interface NoeudBilanMeshCore { pubkey: string; nom: string; passerelle: boolean; observateur: boolean; etat: string | null; }

export interface TableauMeshCore {
  fenetre: FenetreMeshCore;
  calcule_le: string;
  noeuds_bilan: NoeudBilanMeshCore[];
  trafic: {
    total: number;
    par_type: { type: string; trames: number }[];
    courbe: { debut: string; trames: number }[];
    pas_heures: number;
    recepteurs: { pubkey: string; nom: string; trames: number; derniere_heure: string | null }[];
  };
  liaisons: { reception_directe: number; chemins: number; voisinage: number; emetteurs_entendus: number; recepteurs: number };
  relais_publics: {
    repeteurs: number; repeteurs_vus: number; rooms: number; instances: string[]; derniere_import: string | null;
    plus_utiles: { pubkey: string; nom: string; score: number; note: string; actif: boolean; dernier_vu: string | null }[];
  };
  observateurs: {
    pubkey: string; nom: string; iata: string; recu_le: string; silencieux: boolean;
    mesures: Record<string, number>; autres_mesures: number; trames: number;
  }[];
  sources: { nom: string; type: string; actif: boolean; etat: string | null; derniere_connexion: string | null }[];
}

export interface PointBilan { t: string; v: number; }

/** backend/core/tableau_meshcore.bilan_noeud (29/11/2026) */
export interface BilanNoeudMeshCore {
  fenetre: FenetreMeshCore;
  pas_s: number;
  debut: string;
  calcule_le: string;
  noeud: {
    pubkey: string;
    nom: string;
    passerelle: { id: string; connexion: string; etat: string | null; derniere_connexion: string | null; erreur: string } | null;
    observateur: { iata: string; nom: string; recu_le: string; silencieux: boolean } | null;
    derniere_mesure: { horodatage: string; batterie_mv: number | null; bruit_de_fond: number | null;
                       en_marche_s: number | null; erreurs_reception: number | null } | null;
  };
  nombre_mesures: number;
  series: Record<'batterie' | 'bruit_de_fond' | 'antenne_tx' | 'antenne_rx' | 'paquets_recus' | 'paquets_emis' | 'trames_par_heure', PointBilan[]>;
  types: { type: string; trames: number }[];
  entendus: { prefixe: string; nom: string; role: string; snr: number | null; receptions: number | null;
              dernier_entendu: string; sauts: number | null; tension: number | null }[];
  traceroutes: { date: string; statut: string; erreur: string; sauts: { hash: string; snr: number | null; nom: string }[] }[];
}

@Injectable({ providedIn: 'root' })
export class TableauMeshCoreService {
  constructor(private http: HttpClient) {}

  charger(fenetre: FenetreMeshCore): Observable<TableauMeshCore> {
    return this.http.get<TableauMeshCore>(`${environment.apiUrl}/tableau-radio-meshcore/`, { params: { fenetre } });
  }

  bilan(pubkey: string, fenetre: FenetreMeshCore): Observable<BilanNoeudMeshCore> {
    return this.http.get<BilanNoeudMeshCore>(`${environment.apiUrl}/tableau-radio-meshcore/noeud/`, { params: { pubkey, fenetre } });
  }

  /** Mise en file d'un traceroute en diffusion par ce companion (CompagnonMeshCoreViewSet.lancer_traceroute). */
  lancerTraceroute(compagnonId: string): Observable<unknown> {
    return this.http.post(`${environment.apiUrl}/compagnons-meshcore/${compagnonId}/lancer-traceroute/`, {});
  }
}
