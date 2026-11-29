import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export type StatutAction = 'A_FAIRE' | 'EN_COURS' | 'FAIT' | 'ABANDONNEE';

/** backend/core/views_cellule.py */
export interface ActionCellule {
  id: string;
  crise: string;
  decision: string | null;
  decision_texte?: string | null;
  intitule: string;
  responsable: string | null;
  responsable_nom: string;
  responsable_libre: string;
  equipe: string | null;
  equipe_nom: string | null;
  echeance: string | null;
  statut: StatutAction;
  statut_libelle: string;
  faite_le: string | null;
  commentaire: string;
  en_retard: boolean;
  priorite?: PrioriteAction;
  priorite_libelle?: string;
  moyens?: string;
  poste?: PosteCellule | '';
  poste_libelle?: string;
}

export type PrioriteAction = 'P1' | 'P2' | 'P3';
export type PosteCellule = 'SOUTIEN' | 'LOGISTIQUE' | 'COORDINATION';

export interface DecisionCellule {
  id: string;
  crise: string;
  texte: string;
  auteur_nom: string;
  decidee_le: string;
  actions: ActionCellule[];
  point?: string | null;
}

export interface InstantaneReleve {
  le: string;
  chiffres: { dossiers_ouverts: number; dossiers_urgents: number; dossiers_sans_equipe: number; equipes_engagees: number };
  decisions: { le: string; texte: string }[];
  actions_ouvertes: { intitule: string; responsable: string; echeance: string | null; statut: string; en_retard: boolean }[];
  alertes_terrain: { type: string; auteur: string; le: string; texte: string }[];
}

export interface ReleveCellule {
  id: string;
  redigee_par_nom: string;
  redigee_le: string;
  instantane: InstantaneReleve;
  points_vigilance: string;
  reprise_par_nom: string | null;
  reprise_le: string | null;
  poste?: PosteCellule | '';
  poste_libelle?: string;
}

export interface NouvelleAction {
  intitule: string;
  responsable?: string | null;
  responsable_libre?: string;
  echeance?: string | null;
  priorite?: PrioriteAction;
  moyens?: string;
  poste?: PosteCellule | '';
}

export interface JalonChronologie { le: string; genre: string; libelle: string; par?: string; id?: string; }

/** Compte rendu d'actions communales (guide PCS 2024, annexe 8) et relevé de décision. */
export interface SectionsPoint {
  participants: string; contexte: string; bilan: string; situation: string; evolution: string;
  actions_en_cours: string; actions_a_prevoir: string; difficultes: string; besoins: string;
  communication: string; texte: string;
}
export interface PointSituation extends SectionsPoint {
  id: string; numero: number | null; diffuse_le: string; redige_par: string; instantane: Record<string, any>;
  decisions: { id: string; texte: string }[];
}

export interface EtatCellule {
  posture: 'VIGILANCE' | 'ACTIVE' | 'POST_URGENCE'; posture_libelle: string; posture_depuis: string | null;
  active_le: string | null; dos: 'MAIRE' | 'PREFET'; dos_libelle: string; dos_depuis: string | null;
  prefecture_informee_le: string | null; rappel_prefecture: boolean;
  astreinte: { personne: string; telephone: string; jusqu_au: string } | null;
}

export interface PosteEtat {
  code: PosteCellule; libelle: string; titulaires: { id: string; nom: string; depuis: string }[];
  propose: string; je_tiens: boolean;
}
export interface EtatPostes { postes: PosteEtat[]; mes_postes: PosteCellule[]; personne: boolean; }

export interface RecueilFaits {
  id?: string; cree_le?: string; auteur?: string; appel_le?: string | null;
  appelant: string; fonction_appelant: string; quoi: string; qui: string; quand: string; ou: string; comment: string;
  mesures_prises: string; impact_humain: string; impact_activites: string; impact_image: string;
  presents_internes: string; presents_externes: string; sources_incertitudes: string;
}

export interface SituationEnvisageable {
  id?: string; cree_le?: string; auteur?: string; retenue_le?: string | null; decision?: string | null;
  situation: string; consequences: string; idee_manoeuvre: string; avantages: string; inconvenients: string;
  moyens_necessaires: string;
}
export interface MoyensDisponibles {
  places_accueil_libres: number | null; equipes_engagees: number; equipes_au_repos: number; offres_disponibles: number;
}

export interface MesureRetex {
  id?: string; intitule: string; nature: 'IMMEDIATE' | 'CORRECTIVE' | 'A_ETUDIER'; nature_libelle?: string;
  responsable: string; echeance: string | null; statut?: 'A_FAIRE' | 'EN_COURS' | 'FAIT'; statut_libelle?: string;
  integree_au_plan_le?: string | null;
}

export interface InjectExercice {
  id?: string; heure_prevue: string; vecteur: string; destinataire: string; contenu: string; reaction_attendue: string;
  joue_le?: string | null; observation: string;
}

export interface ApercuFRAlert {
  saisine_le: string; demandeur: string; fonction: string; telephone: string; courriel: string; commune: string;
  type_evenement: string; localisation: string; centre: string; rayon_m: number | null; duree_min: number;
  limites: { SMS: number; DIFFUSION_CELLULAIRE: number }; prefecture: { nom: string; email: string }[];
}

export interface EtatPoints { cadence_h: number | null; prochain: string | null; du: boolean; points: PointSituation[]; }

export interface RetexChaud {
  chaud_le: string | null; chaud_participants: string; chaud_appreciation: string; chaud_observations: string; vecu_equipe: string;
}

export interface Retex {
  crise: { nom: string; debut: string | null; fin: string | null };
  retex: ({ ce_qui_a_marche: string; ce_qui_a_manque: string; ameliorations: string; maj_par: string; maj_le: string }
          & Partial<RetexChaud>) | null;
  essai?: boolean;
  decisions: number;
  actions: { total: number; faites: number; faites_en_retard: number; ouvertes: number };
  delais: { dossiers: number; creation_affectation: { mediane_min: number | null; nombre: number };
            affectation_arrivee: { mediane_min: number | null; nombre: number };
            creation_resolution: { mediane_min: number | null; nombre: number } };
}

@Injectable({ providedIn: 'root' })
export class CellulePilotageService {
  private readonly url = `${environment.apiUrl}/cellule`;

  constructor(private http: HttpClient) {}

  decisions(crise: string): Observable<DecisionCellule[]> {
    return this.http.get<DecisionCellule[]>(`${this.url}/decisions/`, { params: { crise } });
  }
  decider(crise: string, texte: string, actions: NouvelleAction[], point: string | null = null): Observable<DecisionCellule> {
    return this.http.post<DecisionCellule>(`${this.url}/decisions/`, { crise, texte, actions, ...(point ? { point } : {}) });
  }
  actions(crise: string, miennes = false): Observable<ActionCellule[]> {
    return this.http.get<ActionCellule[]>(`${this.url}/actions/`, { params: miennes ? { crise, miennes: '1' } : { crise } });
  }
  modifierAction(id: string, changement: Partial<ActionCellule>): Observable<ActionCellule> {
    return this.http.patch<ActionCellule>(`${this.url}/actions/${id}/`, changement);
  }
  releves(crise: string): Observable<ReleveCellule[]> {
    return this.http.get<ReleveCellule[]>(`${this.url}/releves/`, { params: { crise } });
  }
  apercuReleve(crise: string): Observable<InstantaneReleve> {
    return this.http.get<InstantaneReleve>(`${this.url}/releves/apercu/`, { params: { crise } });
  }
  rediger(crise: string, points_vigilance: string, poste: PosteCellule | '' = ''): Observable<ReleveCellule> {
    return this.http.post<ReleveCellule>(`${this.url}/releves/`, { crise, points_vigilance, poste });
  }
  chronologie(crise: string): Observable<JalonChronologie[]> {
    return this.http.get<JalonChronologie[]>(`${this.url}/chronologie/`, { params: { crise } });
  }
  ajouterJalon(crise: string, libelle: string): Observable<JalonChronologie> {
    return this.http.post<JalonChronologie>(`${this.url}/chronologie/`, { crise, libelle });
  }
  points(crise: string): Observable<EtatPoints> {
    return this.http.get<EtatPoints>(`${this.url}/points/`, { params: { crise } });
  }
  apercuPoint(crise: string): Observable<Record<string, any>> {
    return this.http.get<Record<string, any>>(`${this.url}/points/apercu/`, { params: { crise } });
  }
  diffuserPoint(crise: string, sections: Partial<SectionsPoint>, decisions: string[] = []): Observable<PointSituation> {
    return this.http.post<PointSituation>(`${this.url}/points/`, { crise, ...sections, decisions });
  }
  cadence(crise: string, heures: number | null): Observable<{ cadence_h: number | null }> {
    return this.http.post<{ cadence_h: number | null }>(`${this.url}/points/cadence/`, { crise, heures });
  }
  retex(crise: string): Observable<Retex> {
    return this.http.get<Retex>(`${this.url}/retex/`, { params: { crise } });
  }
  enregistrerRetex(crise: string, champs: Record<string, string>): Observable<{ ok: boolean }> {
    return this.http.post<{ ok: boolean }>(`${this.url}/retex/`, { crise, ...champs });
  }

  // ── Cellule conforme aux guides (29/11/2026), backend core/views_cellule_guides.py ──
  etat(crise: string): Observable<EtatCellule> {
    return this.http.get<EtatCellule>(`${this.url}/etat/`, { params: { crise } });
  }
  changerEtat(crise: string, changement: { posture?: string; dos?: string; prefecture_informee?: boolean }): Observable<EtatCellule> {
    return this.http.post<EtatCellule>(`${this.url}/etat/`, { crise, ...changement });
  }
  postes(crise: string): Observable<EtatPostes> {
    return this.http.get<EtatPostes>(`${this.url}/postes/`, { params: { crise } });
  }
  prendrePoste(crise: string, poste: PosteCellule): Observable<EtatPostes> {
    return this.http.post<EtatPostes>(`${this.url}/postes/prendre/`, { crise, poste });
  }
  quitterPoste(crise: string, poste: PosteCellule): Observable<EtatPostes> {
    return this.http.post<EtatPostes>(`${this.url}/postes/quitter/`, { crise, poste });
  }
  recueils(crise: string): Observable<RecueilFaits[]> {
    return this.http.get<RecueilFaits[]>(`${this.url}/recueils/`, { params: { crise } });
  }
  ajouterRecueil(crise: string, r: RecueilFaits): Observable<RecueilFaits> {
    return this.http.post<RecueilFaits>(`${this.url}/recueils/`, { crise, ...r });
  }
  situations(crise: string): Observable<{ situations: SituationEnvisageable[]; moyens_disponibles: MoyensDisponibles }> {
    return this.http.get<{ situations: SituationEnvisageable[]; moyens_disponibles: MoyensDisponibles }>(`${this.url}/situations/`, { params: { crise } });
  }
  ajouterSituation(crise: string, s: SituationEnvisageable): Observable<SituationEnvisageable> {
    return this.http.post<SituationEnvisageable>(`${this.url}/situations/`, { crise, ...s });
  }
  retenirSituation(id: string, actions: NouvelleAction[]): Observable<SituationEnvisageable> {
    return this.http.post<SituationEnvisageable>(`${this.url}/situations/${id}/retenir/`, { actions });
  }
  mesures(crise: string): Observable<MesureRetex[]> {
    return this.http.get<MesureRetex[]>(`${this.url}/mesures-retex/`, { params: { crise } });
  }
  ajouterMesure(crise: string, m: MesureRetex): Observable<MesureRetex> {
    return this.http.post<MesureRetex>(`${this.url}/mesures-retex/`, { crise, ...m });
  }
  modifierMesure(id: string, m: Partial<MesureRetex>): Observable<MesureRetex> {
    return this.http.patch<MesureRetex>(`${this.url}/mesures-retex/${id}/`, m);
  }
  integrerMesure(id: string): Observable<MesureRetex> {
    return this.http.post<MesureRetex>(`${this.url}/mesures-retex/${id}/integrer/`, {});
  }
  injects(crise: string): Observable<InjectExercice[]> {
    return this.http.get<InjectExercice[]>(`${this.url}/injects/`, { params: { crise } });
  }
  ajouterInject(crise: string, i: InjectExercice): Observable<InjectExercice> {
    return this.http.post<InjectExercice>(`${this.url}/injects/`, { crise, ...i });
  }
  modifierInject(id: string, i: Partial<InjectExercice>): Observable<InjectExercice> {
    return this.http.patch<InjectExercice>(`${this.url}/injects/${id}/`, i);
  }
  jouerInject(id: string): Observable<InjectExercice> {
    return this.http.post<InjectExercice>(`${this.url}/injects/${id}/jouer/`, {});
  }
  apercuFRAlert(crise: string): Observable<ApercuFRAlert> {
    return this.http.get<ApercuFRAlert>(`${this.url}/fr-alert/apercu/`, { params: { crise } });
  }
  messageFRAlert(crise: string, d: { nature: string; commune: string; zone: string; consignes: string[] }): Observable<{ message: string; longueur: number }> {
    return this.http.post<{ message: string; longueur: number }>(`${this.url}/fr-alert/message/`, { crise, ...d });
  }
  pdfFRAlert(crise: string, d: Record<string, unknown>): Observable<Blob> {
    return this.http.post(`${this.url}/fr-alert/pdf/`, { crise, ...d }, { responseType: 'blob' });
  }
  frAlertEnvoyee(crise: string, message: string): Observable<{ ok: boolean; numero: number }> {
    return this.http.post<{ ok: boolean; numero: number }>(`${this.url}/fr-alert/envoyee/`, { crise, message });
  }
  pdfCompteRendu(id: string): Observable<Blob> {
    return this.http.get(`${this.url}/comptes-rendus/${id}/pdf/`, { responseType: 'blob' });
  }
  messageCompteRendu(id: string): Observable<{ message: string }> {
    return this.http.get<{ message: string }>(`${this.url}/comptes-rendus/${id}/message/`);
  }
  destinatairesCompteRendu(crise: string): Observable<{ id: string; nom: string; categorie: string }[]> {
    return this.http.get<{ id: string; nom: string; categorie: string }[]>(`${this.url}/comptes-rendus/destinataires/`, { params: { crise } });
  }
  envoyerCompteRendu(id: string, destinataires: string[]): Observable<{ envoye_a: string }> {
    return this.http.post<{ envoye_a: string }>(`${this.url}/comptes-rendus/${id}/envoyer/`, { destinataires });
  }

  reprendre(id: string): Observable<ReleveCellule> {
    return this.http.post<ReleveCellule>(`${this.url}/releves/${id}/reprendre/`, {});
  }
}
