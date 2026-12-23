import { MessageRadio } from '../shared/mesh/pilotes';
import { CoffreChiffre } from './coffre-chiffre';

/** Un message entendu par une radio relayée, tant que le serveur ne l'a pas reçu. */
export interface MessageEntrant {
  /** Tiré à la réception, le même à chaque nouvel essai : de quoi reconnaître une redite. */
  cle: string;
  /** La radio qui l'a entendu (identifiant du companion). */
  compagnon: string;
  /** Heure de réception par la radio, ISO. */
  entenduLe: string;
  message: MessageRadio;
  /** Essais que le serveur a fait échouer sur CE message (erreur 500), et heure du dernier. */
  essais: number;
  dernierEssai: number;
}

/**
 * Ce que les radios relayées ont entendu et que le serveur n'a pas encore reçu.
 *
 * Un message remis par la radio n'est plus dans sa file à elle : s'il n'est gardé nulle part
 * pendant que le serveur ne répond pas (redéploiement, coupure, limite de débit), il n'existe
 * plus. Il attend donc ici, dans l'ordre d'arrivée, jusqu'à ce que le serveur l'ait reçu.
 *
 * La mémoire de l'onglet fait foi. Une copie chiffrée (`CoffreChiffre`) la double quand le
 * navigateur le permet, pour survivre à un rechargement de la page : c'est précisément ce que
 * l'on fait quand « rien ne remonte ». En http (satellite), sans `crypto.subtle`, il n'y a que
 * la mémoire. La copie n'est jamais indispensable : chacune de ses erreurs est ignorée.
 */
export class FileEntrantsRelais {
  /** Par radio. Au-delà, les plus anciens tombent (et l'écran le dit). */
  static readonly MAX = 500;
  /** Une copie plus vieille n'est pas reprise après un rechargement : le serveur la daterait
   * de son arrivée, et elle passerait pour un message du moment. */
  static readonly GARDE_MS = 12 * 3_600_000;

  private enMemoire: MessageEntrant[] = [];
  private coffre: CoffreChiffre | null;
  /** Les écritures de la copie, l'une après l'autre : un retrait ne double jamais son dépôt. */
  private suite: Promise<void> = Promise.resolve();
  /** Départage deux messages arrivés dans la même milliseconde. */
  private rang = 0;

  constructor(base = 'assista-crise-relais-entrants') {
    const possible = typeof indexedDB !== 'undefined' && !!globalThis.crypto?.subtle;
    this.coffre = possible ? new CoffreChiffre(base) : null;
  }

  /** Vrai si la file survit à un rechargement de la page. */
  get durable(): boolean { return this.coffre !== null; }

  private copie(faire: (coffre: CoffreChiffre) => Promise<unknown>): Promise<void> {
    const coffre = this.coffre;
    if (!coffre) { return Promise.resolve(); }
    this.suite = this.suite.then(() => faire(coffre)).then(() => undefined, () => undefined);
    return this.suite;
  }

  /** Range un message entendu. Rend le nombre de messages plus anciens qu'il a fallu laisser
   * tomber pour rester sous le plafond (0 le plus souvent). */
  ajouter(compagnon: string, message: MessageRadio): number {
    const alea = Math.random().toString(36).slice(2, 10);
    const rang = String(this.rang++ % 1_000_000).padStart(6, '0');
    const entree: MessageEntrant = {
      cle: `${Date.now().toString().padStart(15, '0')}-${rang}-${alea}`,
      compagnon, entenduLe: new Date().toISOString(), message, essais: 0, dernierEssai: 0,
    };
    this.enMemoire.push(entree);
    void this.copie(c => c.deposer(entree.cle, entree));
    const tombes = this.de(compagnon).slice(0, -FileEntrantsRelais.MAX);
    for (const ancien of tombes) { this.retirer(ancien); }
    return tombes.length;
  }

  /** Les messages en attente d'une radio, du plus ancien au plus récent. */
  de(compagnon: string): MessageEntrant[] {
    return this.enMemoire.filter(e => e.compagnon === compagnon);
  }

  retirer(entree: MessageEntrant): void {
    this.enMemoire = this.enMemoire.filter(e => e.cle !== entree.cle);
    void this.copie(c => c.retirer(entree.cle));
  }

  /**
   * Au branchement d'une radio : reprend ce qu'elle avait entendu avant un rechargement de la
   * page et qui n'était pas parti. Les copies trop vieilles sont effacées, quelle que soit la
   * radio. Rend le nombre de messages repris.
   */
  async reprendre(compagnon: string): Promise<number> {
    const coffre = this.coffre;
    if (!coffre) { return 0; }
    let repris = 0;
    try {
      await this.suite;
      const limite = Date.now() - FileEntrantsRelais.GARDE_MS;
      for (const { identifiant, valeur } of await coffre.tout<MessageEntrant>()) {
        if (!valeur?.message || !(Date.parse(valeur.entenduLe) >= limite)) {
          void this.copie(c => c.retirer(identifiant));
          continue;
        }
        if (valeur.compagnon !== compagnon || this.enMemoire.some(e => e.cle === valeur.cle)) { continue; }
        this.enMemoire.push({ ...valeur, essais: 0, dernierEssai: 0 });
        repris++;
      }
      // L'ordre d'arrivée, copies reprises comprises (la clé commence par l'heure).
      this.enMemoire.sort((a, b) => a.cle.localeCompare(b.cle));
    } catch { /* copie illisible : la mémoire suffit */ }
    return repris;
  }

  /** Attend la fin des écritures de la copie (essais). */
  repos(): Promise<void> { return this.suite; }

  /** Efface tout, copie comprise (essais). */
  async vider(): Promise<void> {
    this.enMemoire = [];
    await this.copie(c => c.vider());
  }
}
