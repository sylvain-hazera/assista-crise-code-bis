import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';

/** Parc radio et plans de canaux (17/12/2026), voir core/views_parc_radio.py. */

export type GenreMateriel = 'PORTABLE' | 'MOBILE' | 'FIXE' | 'RELAIS' | 'BATTERIE' | 'CHARGEUR' | 'ANTENNE' | 'ACCESSOIRE';
export const GENRES_MATERIEL: { code: GenreMateriel; libelle: string; radio: boolean }[] = [
  { code: 'PORTABLE', libelle: 'Portable', radio: true },
  { code: 'MOBILE', libelle: 'Mobile (véhicule)', radio: true },
  { code: 'FIXE', libelle: 'Fixe', radio: true },
  { code: 'RELAIS', libelle: 'Relais', radio: true },
  { code: 'BATTERIE', libelle: 'Batterie', radio: false },
  { code: 'CHARGEUR', libelle: 'Chargeur', radio: false },
  { code: 'ANTENNE', libelle: 'Antenne', radio: false },
  { code: 'ACCESSOIRE', libelle: 'Accessoire', radio: false },
];

export const FAMILLES_RADIO: { code: string; libelle: string; licence: boolean }[] = [
  { code: 'MESHTASTIC', libelle: 'Meshtastic', licence: false },
  { code: 'MESHCORE', libelle: 'MeshCore', licence: false },
  { code: 'PMR446', libelle: 'PMR446', licence: false },
  { code: 'CB', libelle: 'CB', licence: false },
  { code: 'AMATEUR', libelle: 'Radioamateur', licence: true },
  { code: 'PRO', libelle: 'PMR pro', licence: true },
  { code: 'DMR', libelle: 'DMR', licence: true },
];

/** Du matériel courant, pour aller vite (idées tirées de l'usage des associations). */
export const MATERIEL_TYPE: { genre: GenreMateriel; designation: string; familles: string[] }[] = [
  { genre: 'PORTABLE', designation: 'Talkie PMR446', familles: ['PMR446'] },
  { genre: 'PORTABLE', designation: 'Portatif VHF/UHF', familles: ['AMATEUR'] },
  { genre: 'PORTABLE', designation: 'Portatif DMR', familles: ['DMR', 'PRO'] },
  { genre: 'PORTABLE', designation: 'Nœud Meshtastic de poche', familles: ['MESHTASTIC'] },
  { genre: 'PORTABLE', designation: 'Nœud MeshCore de poche', familles: ['MESHCORE'] },
  { genre: 'MOBILE', designation: 'Poste mobile VHF', familles: ['AMATEUR', 'PRO'] },
  { genre: 'MOBILE', designation: 'Poste CB', familles: ['CB'] },
  { genre: 'FIXE', designation: 'Station de base', familles: ['AMATEUR', 'PRO'] },
  { genre: 'FIXE', designation: 'Passerelle mesh', familles: ['MESHTASTIC', 'MESHCORE'] },
  { genre: 'RELAIS', designation: 'Relais transportable', familles: ['PRO'] },
  { genre: 'RELAIS', designation: 'Répéteur mesh solaire', familles: ['MESHTASTIC', 'MESHCORE'] },
  { genre: 'BATTERIE', designation: 'Batterie de portatif', familles: [] },
  { genre: 'BATTERIE', designation: 'Batterie externe USB', familles: [] },
  { genre: 'CHARGEUR', designation: 'Chargeur multiple', familles: [] },
  { genre: 'CHARGEUR', designation: 'Chargeur de bureau', familles: [] },
  { genre: 'ANTENNE', designation: 'Antenne magnétique', familles: [] },
  { genre: 'ANTENNE', designation: 'Antenne télescopique', familles: [] },
  { genre: 'ACCESSOIRE', designation: 'Micro-haut-parleur', familles: [] },
  { genre: 'ACCESSOIRE', designation: 'Oreillette', familles: [] },
  { genre: 'ACCESSOIRE', designation: 'Housse', familles: [] },
];

export interface EnSortie {
  ligne: string; sortie: string; reference: string; destinataire: string; depuis: string; retour_prevu: string | null;
  manquant: boolean; en_retard: boolean; manifestation: string | null;
}

export interface MaterielRadio {
  id: string; institution: string; institution_nom: string; designation: string; numero: string; etat: string; etat_libelle: string;
  radio_genre: GenreMateriel; radio_genre_libelle: string; radio_familles: string[]; marque: string; modele: string; indicatif: string;
  dmr_id: number | null; depot: string | null; depot_nom: string; equipe: string | null; equipe_nom: string; vehicule: string | null;
  vehicule_nom: string; detenteur: string | null; detenteur_nom: string; plan_canaux: string | null; plan_nom: string;
  plan_version: number | null; plan_programme_version: number | null; plan_programme_le: string | null; a_jour: boolean | null;
  licence: boolean; commentaire: string; date_acquisition: string | null; controle_prochain_le: string | null;
  peut_programmer: boolean; lot: string; est_radio: boolean; en_sortie: EnSortie | null;
  historique?: { date: string; texte: string }[];
}

export interface CanalRadio {
  id?: string; position: number; nom: string; famille: string; frequence: string; canal?: number | null; duplex: string;
  decalage: string | null; mode: string; tonalite_tx: string | null; tonalite_rx: string | null; dcs_tx: number | null;
  dcs_rx: number | null; dcs_polarite: string; puissance: string; dmr_couleur: number | null; dmr_slot: number | null;
  dmr_groupe: number | null; commentaire: string; licence?: boolean; avertissements?: string[];
}

export interface ReglagesMesh {
  meshtastic?: { region: string; preset: string; slot: number | null };
  meshcore?: { frequence: string; bw: string; sf: number; cr: number };
}

/** Un emplacement de canal mesh (Meshtastic 0 à 7, MeshCore 0 à 39) d'un plan. */
export type GenreEmplacement = 'ROLE' | 'COMMUNAUTAIRE' | 'OUVERT' | 'PRIVE' | 'CANAL';
export interface EmplacementMesh {
  emplacement: number; genre: GenreEmplacement; role: string; nom: string; libelle: string;
  /** Code d'un canal communautaire (« DEFAUT », « Fr_EMCOM », « Public »…). */
  code?: string;
  /** Visible seulement pour qui gère le parc ou détient une radio du plan (voir planMesh). */
  cle_hex: string | null; empreinte?: string; ouvert: boolean; a_remplir: boolean; canal: string | null;
  lien?: string | null;
  /** Saisie : une clé (hex, base64, lien Meshtastic) ou « générer ». */
  cle?: string; generer?: boolean;
}
export interface EmplacementsMesh { meshtastic: EmplacementMesh[]; meshcore: EmplacementMesh[] }
export interface Alignement {
  id: string; nom: string; institution_nom: string; version: number; version_copiee: number | null; a_jour: boolean;
  toujours_partage: boolean;
}
export interface PlanMesh extends EmplacementsMesh {
  plan: string; nom: string; version: number; mesh: ReglagesMesh; cles: boolean; equipe_nom: string;
  liens?: { meshtastic: string | null; meshtastic_decale: boolean };
}
export interface PlanPartage { id: string; nom: string; institution_nom: string; version: number; description: string }

export const COMMUNAUTAIRES: Record<'meshtastic' | 'meshcore', { code: string; libelle: string }[]> = {
  meshtastic: [
    { code: 'DEFAUT', libelle: 'Canal par défaut (clé publique)' },
    { code: 'Fr_Balise', libelle: 'Fr_Balise' },
    { code: 'Fr_EMCOM', libelle: 'Fr_EMCOM (urgences)' },
  ],
  meshcore: [
    { code: 'Public', libelle: 'Public (canal d’usine)' },
    { code: '#ac-crises', libelle: '#ac-crises (alertes crises)' },
  ],
};
export const ROLES_EMPLACEMENT = [
  { code: 'annonces', libelle: 'Alertes crises' },
  { code: 'crise', libelle: 'Crise en cours' },
  { code: 'equipe', libelle: 'Équipe de la personne' },
  { code: 'commune', libelle: 'Commune' },
];

export interface PlanCanauxRadio {
  id: string; institution: string; institution_nom: string; nom: string; description: string; version: number; mesh: ReglagesMesh;
  actif: boolean; nb_canaux: number; nb_radios: number; a_reprogrammer: number; licence: boolean; avertissement_licence?: string;
  canaux?: CanalRadio[];
  par_defaut: boolean; partage: boolean; aligne_sur: Alignement | null; nb_emplacements_mesh: number;
  emplacements_mesh?: EmplacementsMesh;
}

export interface MembreParc { contact: string; utilisateur: string; nom: string; referent: boolean; bureau: boolean }
export interface Choix { id: string; nom: string }

export interface PageParcRadio {
  institution: { id: string; nom: string; peut_designer: boolean };
  institutions: Choix[];
  radios: MaterielRadio[];
  plans: PlanCanauxRadio[];
  equipes: Choix[]; vehicules: Choix[]; depots: Choix[];
  membres: MembreParc[];
  avertissement_licence: string;
  canaux_structure?: { meshtastic: { id: string; nom: string; ouvert: boolean }[]; meshcore: { id: string; nom: string; ouvert: boolean }[] };
}

export interface LigneSortie {
  id: string; appareil: string; designation: string; genre: string; indicatif: string; lot: string; rendu_le: string | null;
  etat_retour: string; retour: string | null; retour_id: string | null;
}
export interface Signature { role?: string; nom: string; signe_le: string; image?: string }
export interface BonSortie {
  id: string; reference: string; destinataire: string; equipe: string | null; poste: string | null; nom: string;
  manifestation: string | null; manifestation_titre: string; evenement: string; retour_prevu: string | null; notes: string;
  cree_le: string; cree_par: string; en_retard: boolean; lignes: LigneSortie[]; signatures: Record<string, Signature>;
  a_signer: string[]; institution_nom?: string; nature?: string;
}
export interface BonRetour {
  id: string; reference: string; bilan: string; notes: string; cree_le: string; cree_par: string;
  lignes: { designation: string; etat_retour: string; sortie: string; destinataire: string }[];
  signatures: Record<string, Signature>; a_signer: string[]; institution_nom?: string; nature?: string;
}
export interface TableauSorties {
  institution: Choix;
  dehors: BonSortie[]; recentes: BonSortie[]; retours: BonRetour[];
  au_local: { id: string; designation: string; genre: string; lot: string; indicatif: string }[];
  indisponible: { id: string; designation: string; etat: string }[];
  equipes: Choix[];
  manifestations: { id: string; titre: string; debut: string; postes: { id: string; intitule: string }[] }[];
}

export interface MesRadios { radios: MaterielRadio[]; plans: PlanCanauxRadio[]; avertissement_licence: string }

@Injectable({ providedIn: 'root' })
export class ParcRadioService {
  private readonly url = `${environment.apiUrl}/parc-radio`;

  constructor(private http: HttpClient) {}

  page(institution?: string): Observable<PageParcRadio> {
    return this.http.get<PageParcRadio>(`${this.url}/`, { params: institution ? { institution } : {} });
  }

  ajouter(corps: Record<string, unknown>): Observable<MaterielRadio | MaterielRadio[]> {
    return this.http.post<MaterielRadio | MaterielRadio[]>(`${this.url}/radios/`, corps);
  }

  modifier(id: string, corps: Record<string, unknown>): Observable<MaterielRadio> {
    return this.http.patch<MaterielRadio>(`${this.url}/radios/${id}/`, corps);
  }

  supprimer(id: string): Observable<void> { return this.http.delete<void>(`${this.url}/radios/${id}/`); }

  fiche(id: string): Observable<MaterielRadio> { return this.http.get<MaterielRadio>(`${this.url}/radios/${id}/`); }

  programmee(id: string): Observable<MaterielRadio> { return this.http.post<MaterielRadio>(`${this.url}/radios/${id}/programmee/`, {}); }

  panne(id: string, commentaire: string): Observable<MaterielRadio> {
    return this.http.post<MaterielRadio>(`${this.url}/radios/${id}/panne/`, { commentaire });
  }

  urlEtiquette(id: string): string { return `${this.url}/radios/${id}/etiquette/`; }

  etiquette(id: string): Observable<Blob> { return this.http.get(this.urlEtiquette(id), { responseType: 'blob' }); }

  plan(id: string): Observable<PlanCanauxRadio> { return this.http.get<PlanCanauxRadio>(`${this.url}/plans/${id}/`); }

  creerPlan(corps: Record<string, unknown>): Observable<PlanCanauxRadio> { return this.http.post<PlanCanauxRadio>(`${this.url}/plans/`, corps); }

  modifierPlan(id: string, corps: Record<string, unknown>): Observable<PlanCanauxRadio> {
    return this.http.patch<PlanCanauxRadio>(`${this.url}/plans/${id}/`, corps);
  }

  supprimerPlan(id: string): Observable<void> { return this.http.delete<void>(`${this.url}/plans/${id}/`); }

  /** Les emplacements tels qu'ils s'écrivent sur la radio, avec clés et liens si on y a droit. */
  planMesh(id: string, radio?: string): Observable<PlanMesh> {
    return this.http.get<PlanMesh>(`${this.url}/plans/${id}/mesh/`, { params: radio ? { radio } : {} });
  }

  qrMesh(id: string, canal?: number, radio?: string): Observable<Blob> {
    const params: Record<string, string> = {};
    if (canal !== undefined) params['canal'] = String(canal);
    if (radio) params['radio'] = radio;
    return this.http.get(`${this.url}/plans/${id}/mesh/qr/`, { params, responseType: 'blob' });
  }

  plansPartages(institution: string): Observable<PlanPartage[]> {
    return this.http.get<PlanPartage[]>(`${this.url}/plans-partages/`, { params: { institution } });
  }

  aligner(id: string, source?: string): Observable<PlanCanauxRadio> {
    return this.http.post<PlanCanauxRadio>(`${this.url}/plans/${id}/aligner/`, source ? { source } : {});
  }

  detacher(id: string): Observable<PlanCanauxRadio> { return this.http.delete<PlanCanauxRadio>(`${this.url}/plans/${id}/aligner/`); }

  exporterChirp(id: string): Observable<Blob> { return this.http.get(`${this.url}/plans/${id}/chirp/`, { responseType: 'blob' }); }

  importerChirp(id: string, contenu: string, mode: 'ajouter' | 'remplacer'):
      Observable<{ plan: PlanCanauxRadio; importes: number; erreurs: { ligne: number; message: string }[] }> {
    return this.http.post<{ plan: PlanCanauxRadio; importes: number; erreurs: { ligne: number; message: string }[] }>(
      `${this.url}/plans/${id}/chirp/`, { contenu, mode });
  }

  referent(contact: string, referent: boolean): Observable<{ contact: string; referent: boolean }> {
    return this.http.post<{ contact: string; referent: boolean }>(`${this.url}/referents/`, { contact, referent });
  }

  sorties(institution?: string, manifestation?: string): Observable<TableauSorties> {
    const params: Record<string, string> = {};
    if (institution) params['institution'] = institution;
    if (manifestation) params['manifestation'] = manifestation;
    return this.http.get<TableauSorties>(`${this.url}/sorties/`, { params });
  }

  sortir(corps: Record<string, unknown>): Observable<BonSortie> { return this.http.post<BonSortie>(`${this.url}/sorties/`, corps); }

  rentrer(corps: Record<string, unknown>): Observable<BonRetour> { return this.http.post<BonRetour>(`${this.url}/retours/`, corps); }

  bon(nature: 'sortie' | 'retour', id: string): Observable<BonSortie | BonRetour> {
    return this.http.get<BonSortie | BonRetour>(`${this.url}/bons/${nature}/${id}/`);
  }

  signer(nature: 'sortie' | 'retour', id: string, role: string, nom: string, image: string): Observable<BonSortie | BonRetour> {
    return this.http.post<BonSortie | BonRetour>(`${this.url}/bons/${nature}/${id}/`, { role, nom, image });
  }

  mesRadios(): Observable<MesRadios> { return this.http.get<MesRadios>(`${environment.apiUrl}/mes-radios/`); }
}

/** Un fichier reçu du serveur, proposé au téléchargement. */
export function telecharger(blob: Blob, nom: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = nom; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function lireErreur(e: any, defaut: string): string {
  const corps = e?.error;
  if (!corps || typeof corps !== 'object') return defaut;
  if (typeof corps.detail === 'string') return corps.detail;
  const premier = Object.values(corps)[0];
  return Array.isArray(premier) ? String(premier[0]) : (typeof premier === 'string' ? premier : defaut);
}
