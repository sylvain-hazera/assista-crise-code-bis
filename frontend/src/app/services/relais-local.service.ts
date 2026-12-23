import { Injectable, OnDestroy } from '@angular/core';
import { BehaviorSubject, Observable, firstValueFrom } from 'rxjs';

import { CorpsMesures, DesignationRadio, RelaisSerieService } from './relais-serie.service';
import { FileEntrantsRelais, MessageEntrant } from './file-entrants-relais';
import {
  EmplacementCanal, IdentiteRadio, MesureRadio, MessageRadio, Pilote, PiloteMeshCore, PiloteMeshtastic, Protocole, creerPilote,
} from '../shared/mesh/pilotes';
import { EntreePlan, OperationsChoix, PropositionPlan, operationsPlan, proposerPlan } from '../shared/mesh/plan-canaux';
import { MESHCORE_BLE } from '../shared/mesh/meshcore-trames';
import { MESHTASTIC_BLE } from '../shared/mesh/meshtastic-trames';
import {
  NomTransport, ProfilBle, Transport, TransportBle, TransportHttpMeshtastic, TransportSerie,
  bluetoothDisponible,
} from '../shared/mesh/transports';
import { VerrouEcran, prendreVerrouEcran, serieDisponible } from '../shared/mesh/web-serial';

/** Débit du lien série. 115 200 pour les deux protocoles (meshcore et meshtastic, Python). */
const DEBIT_SERIE = 115200;

/** Cadence du cycle de relais. La radio est lente (LoRa) : interroger plus vite ne sert à rien. */
const CYCLE_MS = 3000;

/** Délai avant nouvelle tentative après une coupure. Croissant, borné. */
const RECONNEXION_MS = [2000, 5000, 10000, 30000];

/** Refus du contenu par le serveur : renvoyer le même message n'y changerait rien. Tout autre
 * échec (pas de réseau, session, limite de débit, serveur en panne) est passager : on garde. */
const REFUS_DEFINITIFS = [400, 404, 409, 410, 422];

/** Durée pendant laquelle un message émis ET confirmé au serveur reste en mémoire : une lecture
 * de la file partie avant la confirmation peut encore le présenter. */
const MEMOIRE_EMIS_MS = 10 * 60_000;

/** Attente la plus longue entre deux essais vers un serveur qui ne répond pas. */
const ATTENTE_MAX_MS = 60_000;

/** Un message de canal dont l'émission a échoué n'est plus retenté au-delà : c'est aussi la
 * fenêtre de rattrapage du serveur pour une passerelle (une consigne périmée ne part pas). */
const REEMISSION_MAX_MS = 15 * 60_000;

/** Après autant d'erreurs 500 sur un même message reçu, il cède le passage aux suivants. */
const ESSAIS_AVANT_DE_PASSER = 3;

const ENTRANTS_EN_ATTENTE = 'Messages reçus de la radio en attente';

function statutHttp(e: unknown): number | null {
  const statut = (e as { status?: unknown } | null)?.status;
  return typeof statut === 'number' ? statut : null;
}

const PROFILS_BLE: Record<Protocole, ProfilBle> = {
  MESHCORE: { service: MESHCORE_BLE.SERVICE, ecriture: MESHCORE_BLE.RX, notification: MESHCORE_BLE.TX },
  MESHTASTIC: {
    service: MESHTASTIC_BLE.SERVICE, ecriture: MESHTASTIC_BLE.TO_RADIO,
    signal: MESHTASTIC_BLE.FROM_NUM, lecture: MESHTASTIC_BLE.FROM_RADIO,
  },
};

export type EtatRelais = 'connexion' | 'relais' | 'erreur';

/** Ce qu'un écran a besoin de savoir d'un relais. Sans transport ni pilote : la vue ne touche
 * jamais au matériel. */
export interface RelaisVisible {
  compagnonId: string;
  protocole: Protocole;
  transport: NomTransport;
  liaison: string;
  nom: string;
  etat: EtatRelais;
  tramesRecues: number;
  tramesEnvoyees: number;
  messagesRelayes: number;
  /** Messages de canal entendus mais non enregistrés : canal inconnu d'Assista-Crise. */
  canauxIgnores: string[];
  derniereActivite: Date | null;
  erreur: string;
  /** Meshtastic : plan de canaux proposé au branchement (règle du 14/11/2026). */
  plan: PlanVisible | null;
  /** Dernière annonce faite sur Fr_EMCOM, ou la raison de ne pas l'avoir faite. */
  annonce: string;
}

export interface PlanVisible {
  entrees: EntreePlan[];
  emplacements: EmplacementCanal[];
  proposition: PropositionPlan;
  avertissement: string;
  isolee: boolean;
  /** nom du canal sur la radio (minuscules) → identifiant du canal d'Assista-Crise. */
  correspondances: Record<string, string>;
}

interface Relais extends RelaisVisible {
  transportObj: Transport;
  pilote: Pilote;
  identite: IdentiteRadio;
  minuterie: ReturnType<typeof setInterval> | null;
  essais: number;
  arrete: boolean;
  canaux: Map<string, string> | null;
  /** Identifiants des messages en cours d'émission : un cycle ne doit pas réémettre celui que
   * le précédent n'a pas fini d'envoyer. */
  enCours: Set<string>;
  /** Ce que cette radio a déjà émis : jamais réémis, même si le serveur le présente encore
   * (confirmation refusée, lecture de la file revenue en retard). */
  emis: Map<string, Emis>;
  /** Un seul passage de diffusion des canaux à la fois. */
  diffusion: boolean;
  /** Messages de canal confiés par le serveur et que la radio n'a pas pu émettre : retentés
   * au passage suivant, le serveur ne les représentant pas toujours. */
  aReemettre: CanalAReemettre[];
  /** Remontée des messages reçus : un passage à la fois, espacé quand le serveur ne répond pas. */
  remontee: boolean;
  remonteeApres: number;
  remonteeAttente: number;
  cycles: number;
  /** Mesures en attente du prochain rapport (19/11/2026), et heure du dernier. */
  mesures: TamponMesures;
}

/** Un message émis sur la radio. `confirmer` reste posé tant que le serveur n'a pas noté
 * l'envoi : on le lui redit, sans jamais réémettre. */
interface Emis {
  instant: number;
  confirmer: (() => Observable<unknown>) | null;
  enCours: boolean;
  apres: number;
  attente: number;
  /** Le serveur a refusé la confirmation pour de bon : gardé tant que la radio est relayée. */
  garde: boolean;
}

interface CanalAReemettre { cle: string; id: string; canalId: string; contenu: string; depuis: number; }

/** Une minute de mesures, comme les ponts : bornée, et gardée si le central ne répond pas. */
export class TamponMesures {
  static readonly MAX = 3000;
  observations: NonNullable<CorpsMesures['observations']> = [];
  telemetrie: Record<string, number>[] = [];
  compteurs = new Map<string, number>();
  dernierRapport = Date.now();

  noter(m: MesureRadio): void {
    if (m.genre === 'trame_meshcore') {
      if (this.observations.length < TamponMesures.MAX) { this.observations.push(m.trame); }
      return;
    }
    const heure = Math.floor(Date.now() / 3_600_000) * 3600;
    const cle = `${heure}|${m.paquet.type}`;
    this.compteurs.set(cle, (this.compteurs.get(cle) ?? 0) + 1);
    if (m.paquet.telemetrie && this.telemetrie.length < TamponMesures.MAX) {
      this.telemetrie.push(m.paquet.telemetrie as unknown as Record<string, number>);
    }
  }

  /** Vide le tampon et rend le corps à envoyer, ou null s'il n'y a rien. */
  extraire(): CorpsMesures | null {
    const corps: CorpsMesures = {
      observations: this.observations, mesures: this.telemetrie,
      compteurs: [...this.compteurs].map(([cle, nombre]) => {
        const [heure, type] = cle.split('|');
        return { heure: Number(heure), type, nombre };
      }),
    };
    this.observations = []; this.telemetrie = []; this.compteurs = new Map();
    this.dernierRapport = Date.now();
    return corps.observations!.length || corps.mesures!.length || corps.compteurs!.length ? corps : null;
  }

  /** Un rapport refusé revient, dans la limite du plafond (les plus anciens tombent). */
  remettre(corps: CorpsMesures): void {
    this.observations = [...(corps.observations ?? []), ...this.observations].slice(-TamponMesures.MAX);
    this.telemetrie = [...(corps.mesures ?? []), ...this.telemetrie].slice(-TamponMesures.MAX);
    for (const c of corps.compteurs ?? []) {
      const cle = `${c.heure}|${c.type}`;
      this.compteurs.set(cle, (this.compteurs.get(cle) ?? 0) + c.nombre);
    }
  }
}

/** Ce qu'il faut pour brancher une radio. `radio` désigne une ligne précise ; sans elle, la radio
 * est identifiée par ce qu'elle dit d'elle-même. */
export interface Branchement {
  protocole: Protocole;
  transport: NomTransport;
  /** Réseau local (Meshtastic) : IP ou nom en `.local`. */
  adresse?: string;
  radio?: { genre: 'compagnon' | 'noeud'; id: string };
}

/**
 * Le moteur du relais navigateur : **plusieurs radios, deux protocoles, trois transports**, et il
 * survit à la navigation (`providedIn: 'root'`).
 *
 * Pour chaque radio : un transport (USB, Bluetooth, réseau local), un pilote (MeshCore,
 * Meshtastic), et le cycle qui fait le lien avec le serveur. **L'ordre du branchement est le
 * garde-fou** : on ouvre la liaison, la radio dit qui elle est, et c'est seulement alors que le
 * serveur ouvre la session — sur la radio réellement branchée, pas sur celle qu'on a cliquée.
 */
@Injectable({ providedIn: 'root' })
export class RelaisLocalService implements OnDestroy {

  private relais = new Map<string, Relais>();
  private sujet = new BehaviorSubject<RelaisVisible[]>([]);
  private verrou: VerrouEcran | null = null;
  /** Ce que les radios ont entendu et que le serveur n'a pas encore reçu. */
  private entrants = new FileEntrantsRelais();
  /** Ce que chaque radio a déjà émis, gardé d'un branchement à l'autre tant que la page vit :
   * débrancher puis rebrancher ne fait pas réémettre ce qui attend encore sa confirmation. */
  private emisParRadio = new Map<string, Map<string, Emis>>();

  readonly usbDisponible = serieDisponible();
  readonly bleDisponible = bluetoothDisponible();
  /** Gardé pour les écrans existants : « au moins un transport navigateur est possible ». */
  readonly supporte = this.usbDisponible || this.bleDisponible;

  /** Renseigné par le dernier branchement quand le serveur a un avertissement à passer. */
  dernierAvertissement = '';

  constructor(private service: RelaisSerieService) {}

  ngOnDestroy(): void {
    for (const id of [...this.relais.keys()]) { void this.debrancher(id); }
  }

  liste(): Observable<RelaisVisible[]> {
    return this.sujet.asObservable();
  }

  actif(compagnonId: string): boolean {
    return this.relais.has(compagnonId);
  }

  /** Pourquoi ce transport est impossible ici, ou '' s'il l'est. Dit AVANT le clic. */
  raisonIndisponible(protocole: Protocole, transport: NomTransport): string {
    if (transport === 'USB' && !this.usbDisponible) {
      return "L'USB n'est accessible que depuis Chrome ou Edge, sur ordinateur ou Android.";
    }
    if (transport === 'BLE' && !this.bleDisponible) {
      return 'Le Bluetooth n\'est accessible que depuis Chrome ou Edge (sous Linux, activer '
        + 'chrome://flags/#enable-experimental-web-platform-features).';
    }
    if (transport === 'WIFI' && protocole === 'MESHCORE') {
      return 'Un companion MeshCore en Wi-Fi parle du TCP brut, qu\'aucun navigateur ne sait '
        + 'ouvrir. Branchez-le en USB ou en Bluetooth.';
    }
    return '';
  }

  // ══ Brancher ══════════════════════════════════════════════════════════════

  /**
   * Branche une radio. **À appeler directement depuis le clic** : le choix du port ou de
   * l'appareil Bluetooth exige un geste de l'utilisateur, et c'est la première chose faite ici.
   * Renvoie l'identifiant du companion relayé.
   */
  async brancher(b: Branchement): Promise<string> {
    const raison = this.raisonIndisponible(b.protocole, b.transport);
    if (raison) { throw new Error(raison); }

    const transport = await this.choisirTransport(b);
    const pilote = creerPilote(b.protocole, transport);
    transport.surDonnees = o => pilote.recevoir(o);

    let identite: IdentiteRadio;
    try {
      await transport.ouvrir();
      identite = await pilote.demarrer();
    } catch (e) {
      await transport.fermer();
      throw e;
    }

    const designation: DesignationRadio = {
      protocole: b.protocole, identite, transport: b.transport,
      ...(b.radio ? { [b.radio.genre]: b.radio.id } : {}),
    };
    let ouverture;
    try {
      ouverture = await firstValueFrom(this.service.ouvrirOuBattre(designation));
    } catch (e) {
      await transport.fermer();
      throw e;
    }
    const compagnonId = ouverture.compagnon!;
    this.dernierAvertissement = ouverture.avertissement || '';

    if (this.relais.has(compagnonId)) {
      // Déjà relayée depuis ce poste : la brancher deux fois enverrait chaque message en double.
      await transport.fermer();
      throw new Error(`« ${ouverture.nom} » est déjà relayée depuis ce poste.`);
    }

    const r: Relais = {
      compagnonId, protocole: b.protocole, transport: b.transport, liaison: transport.libelle,
      nom: ouverture.nom || identite.nom || 'Radio', etat: 'relais',
      tramesRecues: 0, tramesEnvoyees: 0, messagesRelayes: 0, canauxIgnores: [],
      derniereActivite: null, erreur: '', plan: null, annonce: '',
      transportObj: transport, pilote, identite, minuterie: null, essais: 0, arrete: false,
      canaux: null, enCours: new Set(), emis: this.emisDe(compagnonId), diffusion: false, aReemettre: [],
      remontee: false, remonteeApres: 0, remonteeAttente: 0,
      cycles: 0, mesures: new TamponMesures(),
    };
    this.relais.set(compagnonId, r);
    // Ce que cette radio avait entendu avant un rechargement de la page, et qui n'était pas parti.
    void this.entrants.reprendre(compagnonId).then(() => this.remonterEntrants(r));
    pilote.surMessage = m => this.relayerEntrant(r, m);
    pilote.surMesure = m => r.mesures.noter(m);
    transport.surPerte = raison => void this.reconnecter(r, raison);

    await this.prendreLeVerrou();
    r.minuterie = setInterval(() => void this.unCycle(r), CYCLE_MS);
    void this.unCycle(r);
    if (b.protocole === 'MESHTASTIC') { void this.chargerPlan(r); }
    this.publier();
    return compagnonId;
  }

  // ══ Plan de canaux (Meshtastic, règle du 14/11/2026) ══════════════════════
  //
  // Au branchement : on compare les emplacements que la radio a décrits pendant la poignée de
  // main au plan du serveur (Fr_Balise, Fr_EMCOM, crise, commune), et on PROPOSE. Rien n'est
  // écrit sur la radio sans que la personne valide (`appliquerPlan`).

  async chargerPlan(r: Relais | string): Promise<void> {
    const relais = typeof r === 'string' ? this.relais.get(r) : r;
    if (!relais || !(relais.pilote instanceof PiloteMeshtastic)) { return; }
    try {
      const plan = await firstValueFrom(this.service.planCanaux(relais.compagnonId));
      const emplacements = [...relais.pilote.emplacements.values()].sort((a, b) => a.index - b.index);
      relais.plan = {
        entrees: plan.canaux, emplacements, avertissement: plan.avertissement, isolee: plan.isolee,
        proposition: proposerPlan(emplacements, plan.canaux, plan.emplacements),
        correspondances: plan.correspondances ?? {},
      };
      relais.canaux = null;   // de nouveaux canaux ont peut-être été créés côté serveur
    } catch (e) {
      relais.erreur = 'Plan de canaux indisponible : ' + this.lisible(e);
    }
    this.publier();
  }

  /**
   * Applique ce que la personne a validé : suppressions d'abord, puis écritures, une commande
   * d'administration à la fois. Puis annonce les canaux de crise et de commune sur Fr_EMCOM,
   * par cette passerelle seulement. Renvoie les entrées restées sans place.
   */
  async appliquerPlan(compagnonId: string, retenus: EntreePlan[], aSupprimer: number[])
      : Promise<EntreePlan[]> {
    const r = this.relais.get(compagnonId);
    if (!r?.plan || !(r.pilote instanceof PiloteMeshtastic)) {
      throw new Error('Aucun plan de canaux pour cette radio.');
    }
    const ops = operationsPlan(r.plan.proposition, retenus, aSupprimer);
    for (const index of ops.supprimer) {
      await r.pilote.supprimerCanal(index);
    }
    for (const { index, entree } of ops.ecrire) {
      await r.pilote.ecrireCanal(index, entree.nom, entree.psk_hex);
    }
    await this.chargerPlan(r);
    await this.annoncer(r);
    return ops.sansPlace;
  }

  /**
   * Applique des choix faits emplacement par emplacement (operationsChoix) : correspondances
   * enregistrées sur le serveur, puis suppressions et écritures sur la radio, une commande
   * d'administration à la fois. La radio n'est touchée que s'il y a quelque chose à y écrire.
   */
  async appliquerChoix(compagnonId: string, ops: OperationsChoix): Promise<void> {
    const r = this.relais.get(compagnonId);
    if (!r?.plan || !(r.pilote instanceof PiloteMeshtastic)) {
      throw new Error('Aucun plan de canaux pour cette radio.');
    }
    if (ops.erreurs.length) { throw new Error(ops.erreurs[0]); }
    await firstValueFrom(this.service.enregistrerCorrespondances(compagnonId, ops.correspondances));
    for (const index of ops.supprimer) {
      await r.pilote.supprimerCanal(index);
    }
    for (const { index, entree } of ops.ecrire) {
      await r.pilote.ecrireCanal(index, entree.nom, entree.psk_hex);
    }
    await this.chargerPlan(r);
    await this.annoncer(r);
  }

  /** Annonce sur Fr_EMCOM si la radio porte un canal de crise ou de commune. */
  private async annoncer(r: Relais): Promise<void> {
    const locaux = r.plan?.proposition.presents.filter(
      p => p.entree.role === 'crise' || p.entree.role === 'commune') ?? [];
    const emcomPresent = r.plan?.proposition.presents.some(p => p.entree.nom.toLowerCase() === 'fr_emcom');
    if (!locaux.length || !emcomPresent) { return; }
    try {
      const reponse = await firstValueFrom(this.service.annoncer(r.compagnonId));
      r.annonce = reponse.annonce ? `Annoncé sur Fr_EMCOM : ${reponse.annonce}` : (reponse.raison || '');
    } catch (e) {
      r.annonce = 'Annonce impossible : ' + this.lisible(e);
    }
    this.publier();
  }

  private async choisirTransport(b: Branchement): Promise<Transport> {
    if (b.transport === 'USB') { return TransportSerie.choisir(DEBIT_SERIE); }
    if (b.transport === 'BLE') { return TransportBle.choisir(PROFILS_BLE[b.protocole]); }
    return new TransportHttpMeshtastic(b.adresse || '');
  }

  async debrancher(compagnonId: string): Promise<void> {
    const r = this.relais.get(compagnonId);
    if (!r) { return; }
    r.arrete = true;
    if (r.minuterie) { clearInterval(r.minuterie); r.minuterie = null; }
    await r.transportObj.fermer();
    this.relais.delete(compagnonId);
    this.service.fermer({ protocole: r.protocole, compagnon: compagnonId })
      .subscribe({ error: () => undefined });
    if (!this.relais.size) { await this.relacherLeVerrou(); }
    this.publier();
  }

  // ══ Entrant : radio → serveur ═════════════════════════════════════════════

  /** Un message entendu par la radio : rangé d'abord, envoyé ensuite. La radio ne l'a plus
   * dans sa file ; il reste ici tant que le serveur ne l'a pas reçu. */
  private relayerEntrant(r: Relais, m: MessageRadio): void {
    r.derniereActivite = new Date();
    const tombes = this.entrants.ajouter(r.compagnonId, m);
    if (tombes) {
      r.erreur = `Trop de messages reçus en attente du central : ${tombes} des plus anciens `
        + "n'ont pas pu être gardés.";
    }
    this.publier();
    void this.remonterEntrants(r);
  }

  /**
   * Envoie au serveur les messages reçus, dans l'ordre, un passage à la fois. Un message n'est
   * compté « relayé » et retiré qu'une fois reçu par le serveur. Sur un échec passager, le
   * passage s'arrête et tout attend le cycle suivant (de plus en plus espacé, une minute au
   * plus) ; sur un refus du contenu, le message est retiré et l'écran le dit.
   */
  private async remonterEntrants(r: Relais): Promise<void> {
    if (r.remontee || Date.now() < r.remonteeApres) { return; }
    r.remontee = true;
    let attendre = false;
    const vus = new Set<string>();
    try {
      for (const e of this.entrants.de(r.compagnonId)) {
        vus.add(e.cle);
        // Un message sur lequel le serveur plante à chaque fois ne retient pas les suivants :
        // il reste en file, retenté une fois par minute.
        if (e.essais >= ESSAIS_AVANT_DE_PASSER && Date.now() - e.dernierEssai < ATTENTE_MAX_MS) { continue; }
        try {
          if (await this.deposerEntrant(r, e)) { r.messagesRelayes++; }
          this.entrants.retirer(e);
        } catch (erreur) {
          const statut = statutHttp(erreur);
          if (statut !== null && REFUS_DEFINITIFS.includes(statut)) {
            this.entrants.retirer(e);
            r.erreur = `Un message reçu de la radio a été refusé par le central (erreur ${statut}) : `
              + "il n'est pas enregistré.";
            continue;
          }
          if (statut === 500) {
            e.essais++;
            e.dernierEssai = Date.now();
            if (e.essais >= ESSAIS_AVANT_DE_PASSER) { continue; }
          }
          attendre = true;
          break;
        }
      }
    } finally {
      r.remontee = false;
      r.remonteeAttente = attendre ? Math.min(Math.max(r.remonteeAttente * 2, CYCLE_MS), ATTENTE_MAX_MS) : 0;
      r.remonteeApres = attendre ? Date.now() + r.remonteeAttente : 0;
      const reste = this.entrants.de(r.compagnonId).length;
      if (reste) {
        r.erreur = `${ENTRANTS_EN_ATTENTE} du central : ${reste}. Ils sont gardés`
          + (this.entrants.durable ? '' : " tant que cette page reste ouverte")
          + ' et seront renvoyés dès qu\'il répondra.';
      } else if (r.erreur.startsWith(ENTRANTS_EN_ATTENTE)) {
        r.erreur = '';
      }
      this.publier();
      // Un message arrivé pendant ce passage n'attend pas le cycle suivant.
      if (!attendre && this.entrants.de(r.compagnonId).some(e => !vus.has(e.cle))) {
        void this.remonterEntrants(r);
      }
    }
  }

  /** Dépose un message reçu. Rend `false` s'il n'y avait rien à déposer (canal inconnu
   * d'Assista-Crise), lève si le serveur ne l'a pas reçu. */
  private async deposerEntrant(r: Relais, e: MessageEntrant): Promise<boolean> {
    const m = e.message;
    if (m.genre === 'DM') {
      await firstValueFrom(this.service.deposerDm(r.protocole, r.compagnonId, m.expediteur, m.texte),
                           { defaultValue: null });
      return true;
    }
    // Message de canal Meshtastic : le serveur exige un canal, retrouvé par son NOM parmi ceux
    // déclarés. Un canal inconnu d'Assista-Crise n'est pas enregistré — et on le dit. Si la
    // liste des canaux n'a pas pu être lue, on ne sait pas : `chercherCanal` lève, le message
    // attend.
    let canalId: string | undefined;
    try {
      canalId = await this.chercherCanal(r, m.canalNom || '');
    } catch {
      // Quel que soit le motif (y compris un refus) : c'est la liste qui manque, pas le message
      // qui est refusé. Il attend.
      throw new Error('Liste des canaux indisponible.');
    }
    if (!canalId) {
      const nom = m.canalNom || 'canal primaire';
      if (!r.canauxIgnores.includes(nom)) { r.canauxIgnores.push(nom); }
      return false;
    }
    await firstValueFrom(
      this.service.deposerCanalMeshtastic(r.compagnonId, canalId, Number(m.expediteur), m.texte),
      { defaultValue: null });
    return true;
  }

  /** L'identifiant du canal de ce nom, ou `undefined` s'il est inconnu d'Assista-Crise. Lève
   * quand la liste des canaux n'a pas pu être lue. */
  private async chercherCanal(r: Relais, nom: string): Promise<string | undefined> {
    if (!nom) { return undefined; }
    // D'abord la correspondance que la personne a posée (« Alerte » EST le canal de la commune),
    // ensuite seulement le même nom : dans les deux sens, réception comme émission.
    const relie = r.plan?.correspondances[nom.trim().toLowerCase()];
    if (relie) { return relie; }
    if (!r.canaux) {
      r.canaux = await firstValueFrom(this.service.canauxMeshtastic());
    }
    return r.canaux.get(nom.toLowerCase());
  }

  private async canalPourNom(r: Relais, nom: string): Promise<string | undefined> {
    try {
      return await this.chercherCanal(r, nom);
    } catch {
      return undefined;
    }
  }

  // ══ Cycle : battement, relève, file sortante ══════════════════════════════

  private async unCycle(r: Relais): Promise<void> {
    if (r.arrete) { return; }
    // Même pendant que la radio se reconnecte : ce qu'elle a entendu doit remonter, et ce
    // qu'elle a émis doit être confirmé au serveur.
    void this.remonterEntrants(r);
    this.confirmerLesEmis(r);
    if (r.etat !== 'relais') { return; }

    r.tramesRecues = r.pilote.tramesRecues;
    r.tramesEnvoyees = r.pilote.tramesEnvoyees;
    // Le battement maintient la session vivante ET remonte les compteurs.
    this.service.ouvrirOuBattre({ protocole: r.protocole, compagnon: r.compagnonId,
                                  transport: r.transport },
                                r.tramesRecues, r.tramesEnvoyees)
      .subscribe({
        next: () => { if (r.erreur.startsWith('Le central')) { r.erreur = ''; } },
        error: () => {
          r.erreur = "Le central ne répond plus. Le relais continue d'écouter la radio, mais "
            + "rien ne remonte pour l'instant.";
          this.publier();
        },
      });

    try {
      await r.pilote.cycle();
    } catch (e) {
      r.erreur = this.lisible(e);
    }

    if (Date.now() - r.mesures.dernierRapport >= 60_000) {
      const corps = r.mesures.extraire();
      if (corps) {
        this.service.rapporterMesures(r.protocole, r.compagnonId, corps)
          .subscribe({ error: () => r.mesures.remettre(corps) });
      }
    }

    this.service.aEnvoyer(r.protocole, r.compagnonId).subscribe({
      next: messages => { for (const m of messages) { void this.transmettre(r, m); } },
      error: () => undefined,
    });
    // Canaux : un cycle sur trois suffit (~9 s) — huit emplacements interrogés toutes les trois
    // secondes, ce serait beaucoup de requêtes pour des diffusions qui ne sont pas à la seconde.
    r.cycles++;
    if (r.pilote instanceof PiloteMeshtastic && r.cycles % 3 === 1) {
      void this.diffuserCanaux(r, r.pilote);
    }
    if (r.pilote instanceof PiloteMeshCore && r.cycles % 3 === 1) {
      void this.diffuserCanauxMeshCore(r, r.pilote);
    }
    this.publier();
  }

  /**
   * Émet sur chaque canal de la radio ce que le serveur lui confie pour ce canal. Pour une
   * passerelle isolée, le serveur ne sert que sa crise et sa commune, et note lui-même la
   * diffusion ; pour une passerelle ouverte au réseau, on marque l'envoi ensuite.
   *
   * Chaque message n'est émis qu'une fois par cette radio : ce qui est parti est retenu
   * (`emis`), même si le serveur le présente encore.
   */
  private async diffuserCanaux(r: Relais, pilote: PiloteMeshtastic): Promise<void> {
    // Un passage à la fois : relancé toutes les 9 s, il doublerait sinon chaque émission dès
    // que la radio ou le serveur met plus longtemps à répondre.
    if (r.diffusion) { return; }
    r.diffusion = true;
    try {
      r.aReemettre = r.aReemettre.filter(a => Date.now() - a.depuis < REEMISSION_MAX_MS && !r.emis.has(a.cle));
      for (const [index, nom] of pilote.canaux) {
        const canalId = await this.canalPourNom(r, nom);
        if (!canalId) { continue; }
        let messages: { id: string; contenu: string }[] = [];
        try {
          messages = await firstValueFrom(this.service.aEnvoyerCanalMeshtastic(r.compagnonId, canalId));
        } catch { /* file illisible : seuls les messages à retenter partent ce tour-ci */ }
        // Un message découpé arrive en plusieurs entrées du même identifiant : chacune est
        // reconnue par son rang, pour n'émettre qu'une fois chaque morceau.
        const rangs = new Map<string, number>();
        const aEmettre = messages.map(m => {
          const rang = rangs.get(m.id) ?? 0;
          rangs.set(m.id, rang + 1);
          return { cle: `${m.id}#${rang}`, id: m.id, canalId, contenu: m.contenu, depuis: Date.now() };
        });
        // D'abord ce que la radio n'a pas pu émettre au passage précédent (plus ancien).
        const retentes = r.aReemettre.filter(a => a.canalId === canalId && !aEmettre.some(m => m.cle === a.cle));
        for (const m of [...retentes, ...aEmettre]) {
          if (r.emis.has(m.cle)) { continue; }
          try {
            await pilote.envoyerCanal(index, m.contenu);
          } catch (e) {
            r.erreur = this.lisible(e);
            // Une passerelle isolée ne se verra pas représenter ce message par le serveur, qui
            // a noté la diffusion en le lui confiant : on le garde pour le passage suivant.
            if (!r.aReemettre.some(a => a.cle === m.cle)) { r.aReemettre.push(m); }
            continue;
          }
          r.aReemettre = r.aReemettre.filter(a => a.cle !== m.cle);
          r.messagesRelayes++;
          r.derniereActivite = new Date();
          // Passerelle isolée : le serveur a déjà noté la diffusion, rien à confirmer. Sinon
          // (y compris quand le plan n'a pas pu être lu) on confirme, et on le redit au besoin.
          this.noterEmis(r, m.cle, r.plan?.isolee
            ? null : () => this.service.marquerCanalMeshtastic(r.compagnonId, m.id));
        }
      }
    } finally {
      r.diffusion = false;
    }
  }

  /**
   * Canaux MeshCore (03/12/2026) : le serveur confie à cette radio des paquets de canal déjà
   * construits ; elle les émet tels quels, sans emplacement. Un firmware qui ne connaît pas
   * l'émission brute : le message passe en échec, avec la raison.
   */
  private async diffuserCanauxMeshCore(r: Relais, pilote: PiloteMeshCore): Promise<void> {
    let messages: { id: string; contenu: string; paquet_hex?: string }[];
    try {
      messages = await firstValueFrom(this.service.aEnvoyerCanauxMeshCore(r.compagnonId));
    } catch {
      return;
    }
    for (const m of messages) {
      if (!m.paquet_hex || r.enCours.has(m.id) || r.emis.has(m.id)) { continue; }
      r.enCours.add(m.id);
      try {
        const emis = await pilote.envoyerBrut(m.paquet_hex);
        if (emis) {
          // Parti : la confirmation au serveur se retente seule, le paquet n'est pas réémis.
          r.messagesRelayes++;
          r.derniereActivite = new Date();
          this.noterEmis(r, m.id, () => this.service.marquerCanalMeshCore(r.compagnonId, m.id, 'ENVOYE'));
          continue;
        }
        await firstValueFrom(this.service.marquerCanalMeshCore(
          r.compagnonId, m.id, 'ECHEC',
          "Le firmware de cette radio n'émet pas de paquet brut : mettez-le à jour."), { defaultValue: null });
      } catch (e) {
        r.erreur = this.lisible(e);
      } finally {
        r.enCours.delete(m.id);
      }
    }
  }

  private async transmettre(r: Relais,
                            m: { id: string; contenu: string; contact_pubkey_hex?: string;
                                 contact_node_num?: number }): Promise<void> {
    if (r.enCours.has(m.id) || r.emis.has(m.id)) { return; }
    r.enCours.add(m.id);
    const destination = r.protocole === 'MESHTASTIC' ? m.contact_node_num : m.contact_pubkey_hex;
    try {
      if (destination === undefined || destination === null) {
        throw new Error('Destinataire inconnu.');
      }
      await r.pilote.envoyerDm(destination, m.contenu);
    } catch (e) {
      // Marqué en échec plutôt que laissé en attente : un message qui reste indéfiniment dans
      // la file sans que personne ne le sache est pire qu'un échec annoncé.
      this.service.marquer(r.protocole, m.id, 'ECHEC', this.lisible(e))
        .subscribe({ error: () => undefined });
      r.enCours.delete(m.id);
      this.publier();
      return;
    }
    // Parti sur la radio. Si le serveur ne prend pas la confirmation, on la lui redit aux
    // cycles suivants : le message n'est ni réémis, ni affiché en échec.
    r.messagesRelayes++;
    r.derniereActivite = new Date();
    this.noterEmis(r, m.id, () => this.service.marquer(r.protocole, m.id, 'ENVOYE'));
    r.enCours.delete(m.id);
    this.publier();
  }

  // ══ Mémoire des émissions ═════════════════════════════════════════════════

  private emisDe(compagnonId: string): Map<string, Emis> {
    let emis = this.emisParRadio.get(compagnonId);
    if (!emis) { emis = new Map(); this.emisParRadio.set(compagnonId, emis); }
    return emis;
  }

  /** Retient qu'un message est parti sur la radio, et lance la confirmation au serveur. */
  private noterEmis(r: Relais, cle: string, confirmer: (() => Observable<unknown>) | null): void {
    r.emis.set(cle, { instant: Date.now(), confirmer, enCours: false, apres: 0, attente: 0, garde: false });
    void this.confirmerEmis(r, cle);
  }

  /** Redit au serveur ce qui est parti et qu'il n'a pas encore noté ; oublie ce qui est
   * confirmé depuis assez longtemps. */
  private confirmerLesEmis(r: Relais): void {
    const limite = Date.now() - MEMOIRE_EMIS_MS;
    for (const [cle, e] of r.emis) {
      if (e.confirmer) { void this.confirmerEmis(r, cle); }
      else if (!e.garde && e.instant < limite) { r.emis.delete(cle); }
    }
  }

  private async confirmerEmis(r: Relais, cle: string): Promise<void> {
    const e = r.emis.get(cle);
    if (!e?.confirmer || e.enCours || Date.now() < e.apres) { return; }
    e.enCours = true;
    try {
      await firstValueFrom(e.confirmer(), { defaultValue: null });
      e.confirmer = null;
      e.instant = Date.now();
    } catch (erreur) {
      const statut = statutHttp(erreur);
      if (statut !== null && REFUS_DEFINITIFS.includes(statut)) {
        // Le serveur ne prendra pas cette confirmation : le message est parti, on ne le
        // réémettra pas pour autant, aussi longtemps que cette radio est relayée d'ici.
        e.confirmer = null;
        e.garde = true;
        r.erreur = `Un message est bien parti sur la radio, mais le central a refusé de le noter `
          + `envoyé (erreur ${statut}).`;
        this.publier();
      } else {
        e.attente = Math.min(Math.max(e.attente * 2, CYCLE_MS), ATTENTE_MAX_MS);
        e.apres = Date.now() + e.attente;
      }
    } finally {
      e.enCours = false;
    }
  }

  // ══ Reconnexion ═══════════════════════════════════════════════════════════

  private async reconnecter(r: Relais, raison: string): Promise<void> {
    if (r.arrete || r.etat === 'connexion') { return; }
    r.etat = 'connexion';
    r.erreur = raison;
    await r.transportObj.fermer();
    this.publier();
    const delai = RECONNEXION_MS[Math.min(r.essais, RECONNEXION_MS.length - 1)];
    r.essais++;
    setTimeout(() => void this.reprendre(r), delai);
  }

  /**
   * Reprise SANS geste de l'utilisateur : même port USB, même appareil Bluetooth, même adresse.
   * Et la radio doit redire qui elle est — si quelqu'un a branché une autre radio sur ce port
   * entre-temps, on s'arrête au lieu de lui attribuer le trafic de la première.
   */
  private async reprendre(r: Relais): Promise<void> {
    if (r.arrete) { return; }
    try {
      await r.transportObj.ouvrir();
      const identite = await r.pilote.demarrer();
      const memeRadio = r.protocole === 'MESHTASTIC'
        ? identite.node_num === r.identite.node_num
        : identite.pubkey_hex === r.identite.pubkey_hex;
      if (!memeRadio) {
        r.etat = 'erreur';
        r.erreur = "Une autre radio est branchée à la place de celle-ci : relais arrêté.";
        r.arrete = true;
        if (r.minuterie) { clearInterval(r.minuterie); r.minuterie = null; }
        await r.transportObj.fermer();
        this.publier();
        return;
      }
      r.essais = 0;
      r.etat = 'relais';
      r.erreur = '';
      if (r.protocole === 'MESHTASTIC') { void this.chargerPlan(r); }
      this.publier();
    } catch (e) {
      r.etat = 'relais';   // pour que reconnecter() reparte
      void this.reconnecter(r, this.lisible(e));
    }
  }

  // ══ Verrou d'écran : un seul pour tous les relais ═════════════════════════

  private async prendreLeVerrou(): Promise<void> {
    if (!this.verrou) { this.verrou = await prendreVerrouEcran(); }
  }

  private async relacherLeVerrou(): Promise<void> {
    try { await this.verrou?.release(); } catch { /* sans importance */ }
    this.verrou = null;
  }

  // ══ Divers ════════════════════════════════════════════════════════════════

  private publier(): void {
    this.sujet.next([...this.relais.values()].map(r => ({
      compagnonId: r.compagnonId, protocole: r.protocole, transport: r.transport,
      liaison: r.liaison, nom: r.nom, etat: r.etat,
      tramesRecues: r.pilote.tramesRecues, tramesEnvoyees: r.pilote.tramesEnvoyees,
      messagesRelayes: r.messagesRelayes, canauxIgnores: [...r.canauxIgnores],
      derniereActivite: r.derniereActivite, erreur: r.erreur, plan: r.plan, annonce: r.annonce,
    })));
  }

  lisible(e: unknown): string {
    const err = e as { error?: { error?: string }; message?: string };
    if (err?.error?.error) { return err.error.error; }       // refus du serveur, fait pour être lu
    const brut = e instanceof Error ? e.message : String(e);
    if (/No port selected|cancel|User cancelled|chooser/i.test(brut)) { return 'Aucune radio choisie.'; }
    if (/Failed to open|already open|in use/i.test(brut)) {
      return "Ce port est déjà ouvert par un autre logiciel. Fermez l'autre application qui "
        + 'utilise la radio, puis réessayez.';
    }
    return brut;
  }
}
