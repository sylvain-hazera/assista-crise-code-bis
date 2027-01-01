import { Injectable, computed, inject, signal } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { ReleveGroupeeService } from '../services/releve-groupee.service';
import { firstValueFrom } from 'rxjs';
import { environment } from '../../environments/environment';
import { Crisis } from '../shared/models/crisis.model';
import { AuthService } from '../auth/services/auth.service';

const CLE_CRISE = 'pilotage-crise';

/**
 * Ce qu'on dit quand une lecture ou un geste du pilotage échoue. Une session finie ne se répare
 * pas en « vérifiant le réseau » : on le dit, pour que la personne se reconnecte. Un refus
 * motivé par le serveur est rendu tel quel.
 */
export function motifEchec(erreur: unknown, sessionOuverte: boolean): string {
  const e = erreur as { status?: number; error?: { detail?: unknown; error?: unknown } | null } | null;
  const statut = e?.status;
  // Sans session, un refus du serveur est un refus de session : c'est elle qu'il faut rouvrir.
  if (!sessionOuverte && (statut === 400 || statut === 401 || statut === 403)) return 'Session expirée : reconnectez-vous.';
  if (statut !== undefined && statut >= 400 && statut < 500 && statut !== 401 && statut !== 408 && statut !== 429) {
    const corps = e?.error;
    if (typeof corps?.detail === 'string' && corps.detail) return corps.detail;
    if (typeof corps?.error === 'string' && corps.error) return corps.error;
    return `Le serveur a refusé (erreur ${statut}).`;
  }
  if (statut !== undefined && (statut >= 500 || statut === 429 || statut === 401)) {
    return 'Le serveur est momentanément indisponible. Réessayez dans un instant.';
  }
  return 'Serveur injoignable : vérifiez le réseau.';
}

/** Un refus net du serveur (ce compte n'a pas cette lecture, ou pas pour cette crise) : il n'y a
 * rien à montrer. Tout autre échec (coupure, serveur indisponible) est passager : on garde ce
 * qu'on avait lu et on signale que la relève a échoué. */
function refusNet(statut: number | undefined): boolean {
  return statut === 403 || statut === 404;
}

/** Un message de terrain tel que le pilotage le lit (backend/core/views_terrain.py). */
export interface MessageTerrainPilotage {
  id: string;
  auteur_nom: string;
  equipe_nom: string | null;
  type: string;
  type_libelle: string;
  texte: string;
  nombre: number | null;
  canal: string;
  emis_le: string;
  dossier_numero: string | null;
  prioritaire: boolean;
  statut?: string;
  pris_en_compte_le?: string | null;
  pris_en_compte_par_nom?: string | null;
}

/** Les tableaux de situation d'une crise (backend/core/pilotage_situation.py). Un bloc en échec porte `erreur`. */
export interface TableauxSituation {
  debut: string | null;
  calcule_le: string;
  veille: { erreur?: string; vigilance_meteo?: { departement: string; aujourdhui: string; demain: string }[];
            crues?: { nom: string; niveau: string }[];
            stations?: { nom: string; cours_eau: string; hauteur_m: number; le: string | null; evolution_m: number | null }[];
            foyers_24h?: number; foudre_1h?: number };
  accueil: { erreur?: string; centres?: { nom: string; capacite: number | null; presents: number }[]; places?: number; presents?: number;
             mises_en_securite?: { declarations: number; personnes: number; cherchent_un_centre: number };
             relogement?: { en_recherche: number; heberges: number; reloges: number } };
  degats: { erreur?: string; par_statut?: Record<string, number>; evalues?: number; adresses_zone?: number; part_evaluee?: number | null;
            communes?: { commune_code: string; biens: number; touches: number }[] };
  moyens: { erreur?: string; demandes_non_couvertes?: { type: string; nombre: number }[];
            offres_disponibles?: { type: string; nombre: number }[]; renforts_24h?: { demandes: number; personnes: number } };
  radio: { erreur?: string; canal_crise?: { meshtastic: string | null; meshcore: string | null }; a_trier?: number;
           equipes?: { nom: string; indicatif: string | null; transmissions: boolean; meshtastic: boolean; meshcore: boolean;
                       dernier_message_radio: string | null; phonie?: string | null }[];
           conflits_phonie?: string[] };
}

/** Un centre d'accueil, de transit ou de regroupement des moyens (23/11/2026). */
export interface CentrePilotage {
  id: string; nom: string; type: string | null; type_libelle: string; etat: 'OUVERT' | 'PREVU' | 'FERME';
  ouvert_le: string | null; ferme_le: string | null;
  occupation: { presents: number; capacite: number | null; taux: number | null; presque_plein: boolean; plein: boolean;
                par_type: { type: string; libelle: string; nombre: number }[]; arrivees_24h: number; departs_24h: number };
  manques: { article: string; niveau: string }[];
  equipes: { id: string; nom: string; effectif: number }[];
  sur_place_creneau: number;
  responsables: { nom: string; telephone: string | null }[];
  peut_gerer: boolean; accepte_animaux: boolean;
  /** Il accueille déjà sans avoir été déclaré ouvert (31/12/2026). */
  ouverture_a_proposer?: boolean;
}
export interface ListeCentres {
  crise: string; alertes: number; centres: CentrePilotage[];
  orientation: { cherchent_un_centre: { declarations: number; personnes: number };
                 relogement: { en_recherche: number; heberges: number; reloges: number } };
}
export interface DetailCentre extends CentrePilotage {
  adresse: string | null;
  registre: { id: string; type: string; libelle: string; nombre: number; arrivee: string | null; nom: string | null; commentaire: string | null }[];
  mouvements: { type: string; libelle: string; nombre: number; arrivee: string | null; depart: string | null }[];
  stock: { item: string; article: string; quantite: number; niveau: string | null; unite: string }[];
  planning: { membre: string; creneau: string }[];
  categories: { type: string; libelle: string }[];
}

/** Un message radio du pot commun (23/11/2026) : arrivé sans destinataire, à ranger. */
export interface MessageATrier {
  id: string; texte: string; auteur: string; source: string; recu_par: number; emis_le: string;
  /** Bouton « Reçu » (03/12/2026) : message radio MeshCore auquel on peut accuser réception. */
  recu_radio?: { message: string; envoye: boolean };
}
export interface PotCommun {
  conversation: string; trie_par: 'TRANSMISSIONS' | 'REGULATION';
  messages: MessageATrier[]; equipes: { id: string; nom: string; indicatif: string | null }[];
}

/** Un marqueur terrain (26/11/2026, backend/core/marqueurs_terrain.py) : feu, route coupée…
 * arrivé par la radio (format MeshCore SAR), l'application ou le site. */
export interface MarqueurTerrain {
  id: string;
  crise: string | null;
  manifestation: string | null;
  emoji: string;
  genre: string;
  libelle: string;
  route: boolean;
  latitude: number;
  longitude: number;
  note: string;
  auteur_nom: string;
  source: string;
  source_libelle: string;
  canal_nom: string;
  cree_le: string;
  actif: boolean;
  decision: 'A_TRAITER' | 'PRIS_EN_COMPTE' | 'CLOS';
  decision_libelle: string;
  texte_radio: string;
}

/** Les cinq états d'une route (27/11/2026) : l'émoji porte la famille, la précision de sens ouvre
 * la note (« S:⛔:0:…:1 sens · arbre »), comme au serveur (core/marqueurs_terrain.ETATS_ROUTE). */
export const ETATS_ROUTE: { code: string; emoji: string; precision: string; libelle: string }[] = [
  { code: 'ROUTE_COUPEE_2S', emoji: '⛔', precision: '2 sens', libelle: 'Coupée dans les 2 sens' },
  { code: 'ROUTE_COUPEE_1S', emoji: '⛔', precision: '1 sens', libelle: 'Coupée dans 1 sens' },
  { code: 'ROUTE_FILE_1S', emoji: '🚧', precision: '1 file, 1 sens', libelle: '1 file fermée dans 1 sens' },
  { code: 'ROUTE_FILE_2S', emoji: '🚧', precision: '1 file, 2 sens', libelle: '1 file fermée dans les 2 sens' },
  { code: 'ROUTE_LIBEREE', emoji: '✅', precision: '', libelle: 'Axe libéré' },
];

/** Les genres qu'on pose depuis le site. « Secours à personne » remplace « personne trouvée » et
 * « blessé » (27/11/2026) ; une route se pose directement dans l'un de ses cinq états. */
/** `exemple` : ce qu'on écrit dans le message court du marqueur (03/12/2026, « Objet : véhicule
 * abandonné »). */
export const GENRES_MARQUEURS: { emoji: string; libelle: string; precision?: string; exemple?: string }[] = [
  { emoji: '🆘', libelle: 'Secours à personne', exemple: 'personne bloquée sur le toit' },
  { emoji: '🔥', libelle: 'Feu', exemple: 'feu de broussailles' }, { emoji: '🌊', libelle: 'Inondation', exemple: 'eau dans les maisons' },
  ...ETATS_ROUTE.filter(e => e.code !== 'ROUTE_LIBEREE').map(e => ({
    emoji: e.emoji, libelle: 'Route : ' + e.libelle.toLowerCase(), precision: e.precision, exemple: 'arbre en travers' })),
  { emoji: '⚠️', libelle: 'Danger', exemple: 'câble électrique au sol' },
  { emoji: '🏕️', libelle: 'Zone de regroupement', exemple: 'parking du gymnase' },
  { emoji: '📦', libelle: 'Objet', exemple: 'véhicule abandonné' },
  // Information (26/11/2026) : aussi ce que devient un signalement « Information utile » du public.
  { emoji: 'ℹ️', libelle: 'Information', exemple: 'boulangerie ouverte' },
  // Déclaration d'une crise (03/12/2026) : commune en crise, CAI, CRM (aussi émis par l'APK pilotage).
  { emoji: '🚨', libelle: 'Crise déclarée' }, { emoji: '🏠', libelle: 'CAI (accueil des impliqués)', exemple: 'salle des fêtes' },
  { emoji: '🚒', libelle: 'CRM (regroupement des moyens)', exemple: 'centre technique' },
];

/** La note d'un marqueur : la précision de sens (route), puis la note libre. */
export function noteDeMarqueur(precision: string | undefined, note: string): string {
  const libre = note.trim();
  return precision ? (libre ? `${precision} · ${libre}` : precision) : libre;
}

/** Le terrain en direct d'une crise : alertes à prendre en compte, statuts, derniers messages. */
export interface VueTerrain {
  alertes: MessageTerrainPilotage[];
  statuts: MessageTerrainPilotage[];
  derniers: MessageTerrainPilotage[];
}

/**
 * Ce que partage l'espace Pilotage : la crise suivie. Choisie une fois, elle vaut pour tous les
 * écrans (situation, cellule, carte, dossiers) et elle est retenue sur l'appareil : le directeur
 * des opérations rouvre l'iPad sur sa crise. Un identifiant de crise n'a rien de personnel.
 */
/** Un point d'eau ouvert pendant une crise feu (circuit réflexe du 24/11/2026). */
export interface ActivationPointEau {
  id: string; nom: string; type_pei: string; debit: number | null; volume: number | null;
  latitude: number; longitude: number; pei: number | null;
  /** Pour trouver le point sur le terrain (24/11/2026). */
  gps?: string; lambert93?: { x: number; y: number };
  statut: 'DEMANDE' | 'EN_ROUTE' | 'ACTIF' | 'FERME' | 'ANNULE'; statut_libelle: string;
  equipe: string | null; indicatif: string | null; equipe_id: string | null; mission: string | null;
  demande_le: string; en_route_le: string | null; actif_le: string | null; ferme_le: string | null;
  codis_prevenu_le: string | null;
}

export interface CircuitEau {
  crise: string; type: string; propose: boolean; peut_piloter: boolean;
  activations: ActivationPointEau[]; actifs: number; lien_codis: string | null;
  prevenances_codis: { id: string; organisme: string; point: string; statut: string; statut_libelle: string;
                       envoye_le: string | null; accuse_le: string | null }[];
  codis_sans_accuse: number; interlocuteurs_codis: number;
  candidats?: { id: number; source: string; ref: string; type_pei: string; type_libelle: string; ref_terrain: string;
                debit: number | null; volume: number | null; etat: string; distance_km: number | null;
                latitude: number; longitude: number; attribution: string | null;
                nom?: string; adresse?: string; gps?: string; lambert93?: { x: number; y: number } }[];
  equipes?: { id: string; nom: string; indicatif: string | null; effectif: number }[];
}

@Injectable({ providedIn: 'root' })
export class PilotageService {
  readonly crises = signal<Crisis[]>([]);
  readonly criseId = signal<string | null>(PilotageService.lire());
  readonly crise = computed(() => this.crises().find(c => c.id === this.criseId()) ?? null);

  /** Le terrain en direct de la crise suivie, relu toutes les 30 s (23/11/2026). */
  readonly terrain = signal<VueTerrain | null>(null);
  /** Les marqueurs terrain de la crise suivie, relus avec le terrain (26/11/2026). */
  readonly marqueurs = signal<MarqueurTerrain[]>([]);
  readonly marqueursATraiter = computed(() => this.marqueurs().filter(m => m.decision === 'A_TRAITER').length);
  /** La pastille du terrain compte les alertes et les marqueurs que la régulation n'a pas encore traités. */
  readonly alertesTerrain = computed(() => (this.terrain()?.alertes.length ?? 0) + this.marqueursATraiter());
  /** Le prochain point de situation dû (cadence fixée par la cellule), relu avec le terrain. */
  readonly pointDu = signal<{ du: boolean; prochain: string | null } | null>(null);
  /** Posture de la cellule et direction des opérations (29/11/2026), relues avec le terrain. */
  readonly posture = signal<{ posture: string; posture_libelle: string; dos: string; rappel_prefecture: boolean } | null>(null);
  /** Le pot commun des messages radio sans destinataire ; null si ce compte ne trie pas. */
  readonly potCommun = signal<PotCommun | null>(null);
  readonly aTrier = computed(() => this.potCommun()?.messages.length ?? 0);
  /** Les centres de la crise, relus avec le terrain ; la pastille compte ceux qui demandent attention. */
  readonly centres = signal<ListeCentres | null>(null);
  readonly alertesCentres = computed(() => this.centres()?.alertes ?? 0);
  /** Signalements de points d'eau incendie qui attendent la commune de ce compte (24/11/2026). */
  readonly peiAValider = signal(0);
  /** Circuit réflexe feu → points d'eau → binômes → CODIS (24/11/2026), relu avec le terrain. */
  readonly circuitEau = signal<CircuitEau | null>(null);
  readonly pointsEauActifs = computed(() => this.circuitEau()?.actifs ?? 0);
  /** Vrai quand le serveur refuse à ce compte les messages de terrain de la crise suivie. */
  readonly terrainRefuse = signal(false);
  /** L'heure de la dernière relève du terrain qui a abouti, pour la crise suivie. */
  readonly releveLe = signal<Date | null>(null);
  /** Pourquoi la dernière relève a échoué ; null quand elle a abouti. Ce qui est affiché date alors de `releveLe`. */
  readonly releveEnEchec = signal<string | null>(null);

  private releve = inject(ReleveGroupeeService);
  private auth = inject(AuthService);

  constructor(private http: HttpClient) {}

  situation(crise: string) {
    return this.http.get<TableauxSituation>(`${environment.apiUrl}/pilotage/situation/`, { params: { crise } });
  }

  /** Ce qu'il faut dire d'une lecture ou d'un geste en échec (voir `motifEchec`). */
  motif(erreur: unknown): string { return motifEchec(erreur, this.auth.isLoggedIn()); }

  rafraichirTerrain(): void {
    const crise = this.criseId();
    if (!crise) { this.viderCrise(); return; }
    // Relève groupée (30/11/2026) : les huit lectures partent en une seule requête. Chacune garde
    // son traitement : réussite -> le signal ; refus net (403, 404) -> rien à montrer ; échec
    // passager -> on garde la dernière valeur lue POUR CETTE CRISE et on signale l'échec.
    const c = encodeURIComponent(crise);
    const lectures: [string, (corps: any) => void, () => void][] = [
      [`pilotage/centres/?crise=${c}`, l => this.centres.set(l), () => this.centres.set(null)],
      [`marqueurs-terrain/?crise=${c}`, m => this.marqueurs.set(m), () => this.marqueurs.set([])],
      [`circuit-eau/?crise=${c}&candidats=non`, e => this.appliquerCircuitEau(e, false), () => this.circuitEau.set(null)],
      ['points-eau/couverture/', e => this.peiAValider.set(e.a_valider_ma_commune || 0), () => this.peiAValider.set(0)],
      [`conversations/a-trier/?crise=${c}`, p => this.potCommun.set(p), () => this.potCommun.set(null)],
      [`cellule/etat/?crise=${c}`, e => this.posture.set(e), () => this.posture.set(null)],
      [`cellule/points/?crise=${c}`, e => this.pointDu.set({ du: e.du, prochain: e.prochain }), () => this.pointDu.set(null)],
      [`messages-terrain/crise/?crise=${c}`, v => { this.terrain.set(v); this.terrainRefuse.set(false); },
        () => { this.terrain.set(null); this.terrainRefuse.set(true); }],
    ];
    this.releve.lire(lectures.map(l => l[0])).subscribe({
      next: reponses => {
        // Une autre crise a été choisie pendant la lecture : cette réponse n'est plus la bonne.
        if (this.criseId() !== crise) return;
        let passagers = 0;
        lectures.forEach(([, reussite, refus], i) => {
          const r = reponses[i];
          if (r && r.statut >= 200 && r.statut < 300) reussite(r.corps);
          else if (refusNet(r?.statut)) refus();
          else passagers++;
        });
        if (passagers) this.releveEnEchec.set('Une partie de la situation n\'a pas pu être relue : le serveur est momentanément indisponible.');
        else this.releveReussie();
      },
      error: (e: HttpErrorResponse) => {
        if (this.criseId() !== crise) return;
        // Serveur qui ne connaît pas encore la relève groupée : une lecture par chose, comme avant.
        if (e.status === 404 || e.status === 405) this.rafraichirTerrainUnParUn(crise);
        else this.releveEnEchec.set(this.motif(e));
      },
    });
  }

  private releveReussie(): void {
    this.releveLe.set(new Date());
    this.releveEnEchec.set(null);
  }

  private rafraichirTerrainUnParUn(crise: string): void {
    this.rafraichirCentres();
    this.rafraichirCircuitEau(false);
    // Le bilan du passage : réussi si aucune des six lectures n'a échoué pour une raison passagère.
    let attendues = 6;
    let passagers = 0;
    let dernierMotif = '';
    const fin = (): void => {
      if (--attendues > 0 || this.criseId() !== crise) return;
      if (passagers) this.releveEnEchec.set(dernierMotif); else this.releveReussie();
    };
    const lire = <T>(chemin: string, avecCrise: boolean, reussite: (corps: T) => void, refus: () => void): void => {
      this.http.get<T>(`${environment.apiUrl}/${chemin}`, avecCrise ? { params: { crise } } : {}).subscribe({
        next: corps => { if (this.criseId() === crise) reussite(corps); fin(); },
        error: (e: HttpErrorResponse) => {
          if (this.criseId() === crise) {
            if (refusNet(e?.status)) refus(); else { passagers++; dernierMotif = this.motif(e); }
          }
          fin();
        },
      });
    };
    lire<MarqueurTerrain[]>('marqueurs-terrain/', true, m => this.marqueurs.set(m), () => this.marqueurs.set([]));
    lire<{ a_valider_ma_commune: number }>('points-eau/couverture/', false,
      c => this.peiAValider.set(c.a_valider_ma_commune || 0), () => this.peiAValider.set(0));
    // Ni transmissions ni régulation : pas de tri.
    lire<PotCommun>('conversations/a-trier/', true, p => this.potCommun.set(p), () => this.potCommun.set(null));
    lire<{ posture: string; posture_libelle: string; dos: string; rappel_prefecture: boolean }>('cellule/etat/', true,
      e => this.posture.set(e), () => this.posture.set(null));
    // Cellule non tenue par cette institution : pas de rappel.
    lire<{ du: boolean; prochain: string | null }>('cellule/points/', true,
      e => this.pointDu.set({ du: e.du, prochain: e.prochain }), () => this.pointDu.set(null));
    lire<VueTerrain>('messages-terrain/crise/', true, v => { this.terrain.set(v); this.terrainRefuse.set(false); },
      () => { this.terrain.set(null); this.terrainRefuse.set(true); });
  }

  /** La régulation décide : pris en compte, ou clos (le marqueur quitte la carte). */
  deciderMarqueur(id: string, decision: 'PRIS_EN_COMPTE' | 'CLOS'): Promise<MarqueurTerrain> {
    return firstValueFrom(this.http.patch<MarqueurTerrain>(`${environment.apiUrl}/marqueurs-terrain/${id}/`, { decision }))
      .then(m => { this.rafraichirTerrain(); return m; });
  }

  /** Nouvel état d'une route : il remplace l'ancien et repart par la radio. */
  etatRoute(id: string, etat: string): Promise<MarqueurTerrain> {
    return firstValueFrom(this.http.patch<MarqueurTerrain>(`${environment.apiUrl}/marqueurs-terrain/${id}/`, { etat_route: etat }))
      .then(m => { this.rafraichirTerrain(); return m; });
  }

  /** Pose un marqueur sur la crise suivie ; il repart par la radio sur les canaux de la crise. */
  poserMarqueur(emoji: string, latitude: number, longitude: number, note: string): Promise<MarqueurTerrain> {
    return firstValueFrom(this.http.post<MarqueurTerrain>(`${environment.apiUrl}/marqueurs-terrain/`,
      { crise: this.criseId(), emoji, latitude, longitude, note, source: 'SITE' }))
      .then(m => { this.rafraichirTerrain(); return m; });
  }

  prendreEnCompte(id: string): Promise<MessageTerrainPilotage> {
    return firstValueFrom(this.http.post<MessageTerrainPilotage>(`${environment.apiUrl}/messages-terrain/${id}/prendre-en-compte/`, {}))
      .then(m => { this.rafraichirTerrain(); return m; });
  }

  /** L'état du circuit points d'eau ; `avecCandidats` relit aussi les points proches et les équipes. */
  rafraichirCircuitEau(avecCandidats = true): void {
    const crise = this.criseId();
    if (!crise) { this.circuitEau.set(null); return; }
    const params: Record<string, string> = { crise };
    if (!avecCandidats) params['candidats'] = 'non';
    this.http.get<CircuitEau>(`${environment.apiUrl}/circuit-eau/`, { params }).subscribe({
      next: c => { if (this.criseId() === crise) this.appliquerCircuitEau(c, avecCandidats); },
      // Hors de la crise : pas de circuit. Une coupure, elle, laisse le dernier état lu.
      error: (e: HttpErrorResponse) => { if (this.criseId() === crise && refusNet(e?.status)) this.circuitEau.set(null); },
    });
  }

  private appliquerCircuitEau(c: CircuitEau, avecCandidats: boolean): void {
    // La relecture légère garde les candidats déjà chargés par l'onglet Eau.
    const avant = this.circuitEau();
    this.circuitEau.set(avecCandidats || !avant ? c : { ...c, candidats: avant.candidats, equipes: avant.equipes });
  }

  activerPointsEau(affectations: { pei: number; equipe: string }[]): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/circuit-eau/activer/`, { crise: this.criseId(), affectations }))
      .then(r => { this.rafraichirCircuitEau(); return r; });
  }

  etatPointEau(id: string, etat: 'EN_ROUTE' | 'ACTIF' | 'FERME' | 'ANNULE'): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/circuit-eau/${id}/etat/`, { etat }))
      .then(r => { this.rafraichirCircuitEau(false); return r; });
  }

  lienCodis(geste: 'creer' | 'renouveler' | 'revoquer'): Promise<{ lien_codis: string | null }> {
    return firstValueFrom(this.http.post<{ lien_codis: string | null }>(`${environment.apiUrl}/circuit-eau/lien-codis/`,
      { crise: this.criseId(), geste })).then(r => { this.rafraichirCircuitEau(false); return r; });
  }

  rafraichirCentres(): void {
    const crise = this.criseId();
    if (!crise) { this.centres.set(null); return; }
    this.http.get<ListeCentres>(`${environment.apiUrl}/pilotage/centres/`, { params: { crise } }).subscribe({
      next: l => { if (this.criseId() === crise) this.centres.set(l); },
      // Réseau : on garde la dernière vue de cette crise. Droits : il n'y a rien à montrer.
      error: (e: HttpErrorResponse) => { if (this.criseId() === crise && refusNet(e?.status)) this.centres.set(null); },
    });
  }

  centre(id: string): Promise<DetailCentre> {
    return firstValueFrom(this.http.get<DetailCentre>(`${environment.apiUrl}/pilotage/centres/${id}/`));
  }

  /** Ouvrir, fermer un centre, ou ajuster sa capacité. */
  etatCentre(id: string, geste: 'ouvrir' | 'fermer' | null, capacite?: number | null): Promise<DetailCentre> {
    const corps: Record<string, unknown> = {};
    if (geste) corps['geste'] = geste;
    if (capacite !== undefined && capacite !== null) corps['capacite'] = capacite;
    return firstValueFrom(this.http.post<DetailCentre>(`${environment.apiUrl}/pilotage/centres/${id}/etat/`, corps))
      .then(d => { this.rafraichirCentres(); return d; });
  }

  /** Une arrivée au registre de présence (API existante). */
  arrivee(point: string, typePersonne: string, nombre: number, nom = '', commentaire = ''): Promise<unknown> {
    const corps: Record<string, unknown> = { point, type_personne: typePersonne, nombre };
    if (nom.trim()) corps['nom'] = nom.trim();
    if (commentaire.trim()) corps['commentaire'] = commentaire.trim();
    return firstValueFrom(this.http.post(`${environment.apiUrl}/registre-presences/`, corps)).then(r => { this.rafraichirCentres(); return r; });
  }

  sortie(ligne: string): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/registre-presences/${ligne}/sortie/`, {}))
      .then(r => { this.rafraichirCentres(); return r; });
  }

  /** Recevoir, distribuer ou compter un article du stock du centre (API existante). */
  gesteStock(point: string, geste: 'recevoir' | 'distribuer' | 'compter', item: string, quantite: number): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/stocks/points/${point}/${geste}/`, { item, quantite }));
  }

  /** Range un message du pot commun : vers une équipe, un dossier, ou classé sans suite. */
  ranger(message: string, cible: { equipe?: string; dossier?: string; classer?: boolean }): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/conversations/a-trier/${message}/ranger/`, cible))
      .then(r => { this.rafraichirTerrain(); return r; });
  }

  /** « ✓ Reçu » sur le canal radio d'où vient ce message (03/12/2026). */
  accuserRadio(messageCanal: string): Promise<unknown> {
    return firstValueFrom(this.http.post(`${environment.apiUrl}/messages-canal-meshcore/${messageCanal}/accuser/`, {}))
      .then(r => { this.rafraichirTerrain(); return r; });
  }

  /** Les crises ouvertes ; garde la crise choisie si elle l'est encore, sinon la première. */
  async chargerCrises(): Promise<void> {
    const crises = (await firstValueFrom(this.http.get<Crisis[]>(`${environment.apiUrl}/crises/`)))
      .filter(c => c.is_open !== false);
    this.crises.set(crises);
    if (!crises.some(c => c.id === this.criseId())) this.choisir(crises[0]?.id ?? null);
  }

  choisir(id: string | null): void {
    // Rien de la crise quittée ne doit rester à l'écran sous le nom de la nouvelle, même si la
    // première lecture de celle-ci échoue ou est refusée.
    if (id !== this.criseId()) this.viderCrise();
    this.criseId.set(id);
    try {
      if (id) localStorage.setItem(CLE_CRISE, id); else localStorage.removeItem(CLE_CRISE);
    } catch { /* stockage indisponible : le choix vaut pour la séance */ }
  }

  /** Tout ce qui dépend de la crise suivie (pas `peiAValider`, qui suit la commune du compte). */
  private viderCrise(): void {
    this.terrain.set(null);
    this.terrainRefuse.set(false);
    this.marqueurs.set([]);
    this.pointDu.set(null);
    this.posture.set(null);
    this.potCommun.set(null);
    this.centres.set(null);
    this.circuitEau.set(null);
    this.releveLe.set(null);
    this.releveEnEchec.set(null);
  }

  private static lire(): string | null {
    try { return localStorage.getItem(CLE_CRISE); } catch { return null; }
  }
}
