import { Injectable, NgZone, inject, signal } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Observable, TimeoutError, firstValueFrom, timeout } from 'rxjs';
import { environment } from '../../environments/environment';
import { AuthService, SessionFinie } from '../auth/services/auth.service';
import { CoffreChiffre, coffreDurable } from '../services/coffre-chiffre';
import {
  UsageCoffreTerrain, ZONES_TERRAIN, ZoneTerrain, nomCoffreHerite, nomCoffreTerrain,
} from '../services/coffres-terrain';
import { identifiantUnique } from '../shared/utils/identifiant';
import type { SaisieBesoin } from '../services/besoins-moyens.service';
import type { Constat } from './degats/degats';
import { depuisBase64, versBase64 } from './photo/photo-scellee';
import { SaisieSignalement, corpsAvancementLivraison, formulaireSignalement } from '../services/elevage.service';

/** Une photo prise ici : ses octets attendent dans un coffre à part, la file ne porte que leur
 * clé et l'empreinte calculée à la prise, comparée à celle du serveur au retour. */
interface PhotoEnFile { cle: string; empreinte: string; commentaire: string; libelle: string; faite_le: string; }

/** Une action faite sans réseau, à rejouer telle quelle (toutes sont idempotentes, ou sans
 * conséquence si elles sont rejouées : une position, une photo de plus). */
export type ActionTerrain =
  | { genre: 'statut_mission'; mission: string; statut: string; faite_le: string }
  | { genre: 'accuse'; ids: string[]; etape: 'REMISE' | 'VUE' | 'LUE'; faite_le: string }
  | { genre: 'position'; latitude: number; longitude: number; faite_le: string; precision_m?: number }
  | { genre: 'constat'; constat: Constat; libelle: string; faite_le: string }
  | ({ genre: 'photo_constat'; constat: string } & PhotoEnFile)
  | ({ genre: 'photo_dossier'; dossier: string } & PhotoEnFile)
  | { genre: 'dossier_termine'; dossier: string; libelle: string; faite_le: string }
  // « Il manque quelque chose » (01/01/2027) : l'identifiant tiré ici évite le doublon au renvoi.
  | { genre: 'besoin_dossier'; dossier: string; besoin: SaisieBesoin; libelle: string; faite_le: string }
  // Animaux d'élevage (12/12/2026) : un troupeau, des animaux divagants, morts ou blessés, avec
  // sa photo (clé du coffre des photos, facultative) ; et l'étape d'un transfert, têtes comptées.
  | { genre: 'signalement_animaux'; signalement: SaisieSignalement; photo: string | null; libelle: string; faite_le: string }
  | { genre: 'transfert_animaux'; transfert: string; statut: 'CHARGE' | 'EN_ROUTE' | 'ARRIVE'; tetes: number | null;
      personne: string; libelle: string; faite_le: string }
  // Une rotation de noria (eau, gazole, fourrage…) : départ, puis livrée avec la quantité et « reçu par ».
  | { genre: 'livraison_animaux'; livraison: string; statut: 'EN_ROUTE' | 'LIVREE'; quantite: number | null;
      personne: string; libelle: string; faite_le: string };

export interface CopieHorsLigne<T> { valeur: T; enregistree_le: string; }

/** Un envoi que le serveur a refusé : il n'est plus en file, mais la personne doit le savoir. */
export interface EnvoiRefuse { libelle: string; motif: string; }

/** Les coffres d'un compte dans une zone, pris une fois pour tout un passage de la file. */
interface Coffres { proprietaire: string; copies: CoffreChiffre; file: CoffreChiffre; photos: CoffreChiffre; }

/** Ce qu'un échec d'envoi veut dire pour la suite du passage. */
type SortDeLEchec = 'refus' | 'serveur' | 'reseau';

/** Une position qui a attendu plus longtemps que cela n'est plus « où je suis » : au retour du
 * réseau elle serait affichée comme prise à l'instant. Elle est jetée. */
export const POSITION_PERIMEE_MS = 10 * 60_000;
/** Après ce nombre d'erreurs du serveur sur la même action, on le dit à la personne. */
const ESSAIS_AVANT_SIGNALEMENT = 3;
/** Attente avant un nouvel essai tant que la file n'avance pas : de plus en plus longue. */
const RELANCES_MS = [30_000, 60_000, 120_000, 300_000];
/** Délai accordé à un envoi avant de le tenir pour perdu (réseau trop faible) : on reprendra. */
const DELAI_ACTION_MS = 60_000;
const DELAI_PHOTO_MS = 5 * 60_000;
const CLE_REPRISE = 'assista.terrain.coffres-par-compte';

const ECART_EMPREINTE = 'L\'empreinte de la photo reçue par le serveur ne correspond pas à celle prise ici. '
  + 'Signalez-le à votre encadrement.';

/**
 * Le terrain sans réseau (DOSSIER-PWA-INTERVENANTS.md, lots 3 et 5).
 *
 * - Ce qui a été lu (missions, alertes, dossiers, attestations) est gardé, chiffré, et remontré
 *   sans réseau, daté.
 * - Ce qui est fait sans réseau (statut de mission, accusé, position, constat, photo) attend dans
 *   une file chiffrée et part dès que le réseau revient, ou à la prochaine ouverture : sur
 *   iPhone, rien ne part application fermée. Tant qu'il reste des envois, la file est
 *   réessayée seule, de plus en plus rarement, et au retour de l'application au premier plan.
 * - Copies et file appartiennent au compte connecté et à sa zone (réel ou formation) : le
 *   compte suivant sur le même appareil ne les voit pas et ne les envoie pas.
 * - À la déconnexion de l'espace terrain, tout est effacé, clés comprises.
 */
@Injectable({ providedIn: 'root' })
export class HorsLigneService {
  readonly enLigne = signal(typeof navigator === 'undefined' ? true : navigator.onLine);
  readonly enAttente = signal(0);
  readonly refus = signal<EnvoiRefuse[]>([]);
  /** Un passage de la file est en cours (à distinguer de « des envois attendent le prochain essai »). */
  readonly envoiActif = signal(false);
  /** Envois que le serveur fait échouer à répétition : gardés, réessayés, mais à signaler. */
  readonly bloques = signal(0);
  /** Envois de ce compte qui attendent dans l'AUTRE zone (saisis hors formation, ou en formation). */
  readonly enAttenteAutreZone = signal(0);
  /** Faux sur une page servie en http (satellite) : la file ne vit que le temps de la page. */
  readonly gardeDurable = coffreDurable();

  private auth = inject(AuthService);
  private readonly ouverts = new Map<string, CoffreChiffre>();
  private envoiEnCours: Promise<number> | null = null;
  /** Une saisie est arrivée en file pendant le passage en cours : il faudra la reprendre. */
  private redemande = false;
  private demarre = false;
  private dernierProprietaire: string | null = null;
  /** Erreurs du serveur par action, le temps de la page. */
  private readonly essais = new Map<string, number>();
  private relance: ReturnType<typeof setTimeout> | null = null;
  private recul = 0;
  /** Appelés après chaque passage de la file (le secteur embarqué s'efface, par exemple). */
  private readonly apres: (() => Promise<void> | void)[] = [];

  constructor(private http: HttpClient, private zone: NgZone) {}

  private zoneActive(): ZoneTerrain { return this.auth.getEnvironment() === 'DEMO' ? 'DEMO' : 'PROD'; }
  private compte(): string | null { return this.auth.getCurrentUser()?.id ?? null; }

  private coffre(usage: UsageCoffreTerrain, zone: ZoneTerrain = this.zoneActive()): CoffreChiffre {
    const nom = nomCoffreTerrain(usage, this.compte(), zone);
    let coffre = this.ouverts.get(nom);
    if (!coffre) { coffre = new CoffreChiffre(nom); this.ouverts.set(nom, coffre); }
    return coffre;
  }

  private get copies(): CoffreChiffre { return this.coffre('copies'); }
  private get file(): CoffreChiffre { return this.coffre('envois'); }
  private get photos(): CoffreChiffre { return this.coffre('photos'); }

  private coffres(): Coffres {
    return { proprietaire: `${this.zoneActive()}|${this.compte() ?? ''}`,
             copies: this.copies, file: this.file, photos: this.photos };
  }

  /** À chaque ouverture de l'espace terrain : les écouteurs une fois pour toutes, puis l'état
   * de la file du compte connecté (ce n'est pas forcément celui de l'ouverture précédente). */
  demarrer(): void {
    if (typeof window === 'undefined') return;
    if (!this.demarre) {
      this.demarre = true;
      window.addEventListener('online', () => this.zone.run(() => { this.enLigne.set(true); this.envoyer(); }));
      window.addEventListener('offline', () => this.zone.run(() => this.enLigne.set(false)));
      // Un téléphone en réseau faible se dit « en ligne » sans interruption : l'événement
      // « online » ne revient jamais. Le retour au premier plan vaut nouvel essai.
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && this.enAttente() > 0) this.zone.run(() => this.envoyer());
      });
    }
    const proprietaire = this.coffres().proprietaire;
    if (this.dernierProprietaire !== null && this.dernierProprietaire !== proprietaire) {
      // Un autre compte sur le même onglet : rien de ce qui était affiché ne le concerne.
      this.refus.set([]);
      this.essais.clear();
      this.bloques.set(0);
    }
    this.dernierProprietaire = proprietaire;
    this.reprendreLesAnciensCoffres()
      .then(() => this.compter())
      .then(() => this.compterAutreZone())
      .then(() => this.envoyer())
      .catch(() => {});
  }

  /**
   * Les coffres d'avant le 22/12/2026 ne disaient pas à qui ils étaient. Ce qui y attend encore
   * est repris une fois, pour le compte connecté en zone réelle (le cas de loin le plus courant :
   * un téléphone, une personne) ; les copies de lecture, elles, sont simplement jetées.
   */
  private async reprendreLesAnciensCoffres(): Promise<void> {
    if (!coffreDurable() || !this.compte() || this.zoneActive() !== 'PROD') return;
    try {
      if (localStorage.getItem(CLE_REPRISE)) return;
      const anciens = { file: new CoffreChiffre(nomCoffreHerite('envois')), photos: new CoffreChiffre(nomCoffreHerite('photos')) };
      for (const { identifiant, valeur } of await anciens.photos.tout<string>()) await this.photos.deposer(identifiant, valeur);
      for (const { identifiant, valeur } of await anciens.file.tout<ActionTerrain>()) await this.file.deposer(identifiant, valeur);
      await Promise.all([anciens.file.vider(), anciens.photos.vider(), new CoffreChiffre(nomCoffreHerite('copies')).vider()]);
      localStorage.setItem(CLE_REPRISE, '1');
    } catch { /* stockage indisponible : on réessaiera à la prochaine ouverture */ }
  }

  apresChaqueEnvoi(rappel: () => Promise<void> | void): void { this.apres.push(rappel); }

  garder<T>(nom: string, valeur: T): Promise<void> {
    return this.copies.deposer(nom, { valeur, enregistree_le: new Date().toISOString() } satisfies CopieHorsLigne<T>);
  }

  relire<T>(nom: string): Promise<CopieHorsLigne<T> | null> {
    return this.copies.lire<CopieHorsLigne<T>>(nom);
  }

  oublier(nom: string): Promise<void> { return this.copies.retirer(nom); }

  /** Met une action en file ; son identifiant garde l'ordre dans lequel elle a été faite. */
  async differer(action: ActionTerrain): Promise<void> {
    const identifiant = `${Date.now().toString().padStart(15, '0')}-${identifiantUnique()}`;
    await this.file.deposer(identifiant, action);
    // Un passage est peut-être en cours : il a lu la file avant cette saisie.
    this.redemande = true;
    await this.compter();
  }

  /** Comme `differer`, mais remplace l'action du même genre déjà en file : seule ma dernière
   * position compte, inutile d'en rejouer cent au retour du réseau. */
  async remplacer(action: ActionTerrain): Promise<void> {
    for (const { identifiant, valeur } of await this.enFile()) {
      if (valeur.genre === action.genre) await this.file.retirer(identifiant);
    }
    await this.differer(action);
  }

  /** Retire de la file les actions d'un genre (la position en attente, quand le partage s'arrête). */
  async retirerLeGenre(genre: ActionTerrain['genre']): Promise<void> {
    for (const { identifiant, valeur } of await this.enFile()) {
      if (valeur.genre === genre) await this.retirer(this.coffres(), identifiant, valeur);
    }
    await this.compter();
  }

  /** Range les octets d'une photo, chiffrés ; rend la clé à porter dans la file. */
  async garderPhoto(octets: Uint8Array): Promise<string> {
    const cle = `photo-${identifiantUnique()}`;
    await this.photos.deposer(cle, versBase64(octets));
    return cle;
  }

  async lirePhoto(cle: string): Promise<Uint8Array<ArrayBuffer> | null> {
    return this.lireDans(this.photos, cle);
  }

  private async lireDans(photos: CoffreChiffre, cle: string): Promise<Uint8Array<ArrayBuffer> | null> {
    const texte = await photos.lire<string>(cle);
    return texte ? depuisBase64(texte) : null;
  }

  /** Les actions en attente, dans l'ordre où elles ont été faites. */
  async enFile(): Promise<{ identifiant: string; valeur: ActionTerrain }[]> {
    return HorsLigneService.dansLOrdre(await this.file.tout<ActionTerrain>());
  }

  private static dansLOrdre<T extends { identifiant: string }>(entrees: T[]): T[] {
    return entrees.sort((a, b) => a.identifiant.localeCompare(b.identifiant));
  }

  /**
   * Rejoue la file. Rend le nombre d'actions parties.
   *
   * - Pas de réseau, serveur injoignable, session à renouveler : le passage s'arrête, tout
   *   reste en file, un nouvel essai est programmé.
   * - Une action que le serveur refuse (mission close, droits retirés) est retirée et signalée :
   *   la rejouer n'y changerait rien.
   * - Une action sur laquelle le serveur plante (erreur 500) reste en file, mais ne retient pas
   *   les suivantes : seules celles qui en dépendent (les photos de ce constat, l'étape
   *   suivante de cette mission) attendent avec elle.
   *
   * Un appel pendant un passage rend ce passage ; ce qui est entré en file entre-temps est
   * repris avant qu'il se termine.
   */
  envoyer(): Promise<number> {
    this.envoiEnCours ??= this.vider().finally(() => { this.envoiEnCours = null; });
    return this.envoiEnCours;
  }

  oublierLesRefus(): void { this.refus.set([]); }

  private async vider(): Promise<number> {
    const coffres = this.coffres();
    let parties = 0;
    let arret = false;
    const tentees = new Set<string>();
    const sujetsRetenus = new Set<string>();
    this.annulerLaRelance();
    this.zone.run(() => this.envoiActif.set(true));
    try {
      for (;;) {
        this.redemande = false;
        const lot = HorsLigneService.dansLOrdre(await coffres.file.tout<ActionTerrain>())
          .filter(entree => !tentees.has(entree.identifiant));
        for (const { identifiant, valeur } of lot) {
          // Le compte ou la zone a changé pendant le passage : la suite n'est plus à envoyer d'ici.
          if (this.coffres().proprietaire !== coffres.proprietaire) { arret = true; break; }
          tentees.add(identifiant);
          const sujet = HorsLigneService.sujet(valeur);
          if (sujet && sujetsRetenus.has(sujet)) continue;
          if (HorsLigneService.perimee(valeur)) { await this.retirer(coffres, identifiant, valeur); continue; }
          try {
            const motif = await this.rejouer(valeur, coffres);
            if (motif) this.signaler(valeur, motif);
            await this.retirer(coffres, identifiant, valeur);
            this.essais.delete(identifiant);
            parties++;
          } catch (erreur) {
            const sort = HorsLigneService.sortDeLEchec(erreur);
            if (sort === 'refus') {
              this.signaler(valeur, HorsLigneService.motifDuRefus(erreur as HttpErrorResponse));
              await this.retirer(coffres, identifiant, valeur);
              this.essais.delete(identifiant);
              continue;
            }
            if (sort === 'serveur') {
              this.essais.set(identifiant, (this.essais.get(identifiant) ?? 0) + 1);
              if (sujet) sujetsRetenus.add(sujet);
              continue;
            }
            arret = true;                               // pas de réseau, serveur indisponible
            break;
          }
        }
        if (arret || !this.redemande) break;
      }
    } finally {
      this.zone.run(() => this.envoiActif.set(false));
    }
    await this.compter();
    for (const rappel of this.apres) await Promise.resolve(rappel()).catch(() => {});
    this.programmerLaRelance(parties > 0);
    return parties;
  }

  /** Ce dont dépend une action : deux actions du même sujet doivent arriver dans l'ordre. */
  private static sujet(action: ActionTerrain): string | null {
    switch (action.genre) {
      case 'statut_mission': return `mission:${action.mission}`;
      case 'constat': return `constat:${action.constat.id}`;
      case 'photo_constat': return `constat:${action.constat}`;
      case 'transfert_animaux': return `transfert:${action.transfert}`;
      case 'livraison_animaux': return `livraison:${action.livraison}`;
      default: return null;
    }
  }

  private static perimee(action: ActionTerrain): boolean {
    if (action.genre !== 'position') return false;
    const prise = Date.parse(action.faite_le);
    return Number.isFinite(prise) && Date.now() - prise > POSITION_PERIMEE_MS;
  }

  private static sortDeLEchec(erreur: unknown): SortDeLEchec {
    // Une erreur qui ne vient pas du serveur (photo illisible, stockage) : propre à cette action.
    if (erreur instanceof TimeoutError || erreur instanceof SessionFinie) return 'reseau';
    if (!(erreur instanceof HttpErrorResponse)) return 'serveur';
    const statut = erreur.status;
    if (statut === 0 || statut === 401 || statut === 408 || statut === 429 || (statut >= 502 && statut <= 504)) return 'reseau';
    return statut >= 400 && statut < 500 ? 'refus' : 'serveur';
  }

  private annulerLaRelance(): void {
    if (this.relance !== null) clearTimeout(this.relance);
    this.relance = null;
  }

  /** Tant qu'il reste des envois, un nouvel essai est prévu : dans 30 s après un passage qui a
   * avancé, puis de plus en plus tard (5 min au plus) tant que rien ne part. */
  private programmerLaRelance(progres: boolean): void {
    this.annulerLaRelance();
    if (!this.demarre || this.enAttente() === 0) { this.recul = 0; return; }
    this.recul = progres ? 0 : Math.min(this.recul + 1, RELANCES_MS.length - 1);
    this.zone.runOutsideAngular(() => {
      this.relance = setTimeout(() => {
        this.relance = null;
        this.zone.run(() => this.envoyer());
      }, RELANCES_MS[this.recul]);
    });
  }

  /** Envoie une action. Rend un motif si le serveur l'a reçue mais qu'il faut le signaler. */
  /** Un appel de la file, borné dans le temps : sur un réseau très faible une requête peut
   * rester pendue des minutes, et tout le passage avec elle. */
  private appel<T>(requete: Observable<T>, delaiMs = DELAI_ACTION_MS): Promise<T> {
    return firstValueFrom(requete.pipe(timeout(delaiMs)));
  }

  private async rejouer(action: ActionTerrain, coffres: Coffres): Promise<string | null> {
    const api = environment.apiUrl;
    switch (action.genre) {
      case 'statut_mission':
        await this.appel(this.http.patch(`${api}/missions/${action.mission}/`, { statut: action.statut }));
        return null;
      case 'dossier_termine':
        await this.appel(this.http.post(`${api}/dossiers/${action.dossier}/terminer-terrain/`, {}));
        return null;
      case 'besoin_dossier':
        await this.appel(this.http.post(`${api}/dossiers/${action.dossier}/besoins/`, action.besoin));
        return null;
      case 'accuse':
        await this.appel(this.http.post(`${api}/mes-notifications/accuser/`, { ids: action.ids, etape: action.etape }));
        return null;
      case 'position':
        // L'heure et la précision du relevé partent avec lui : le serveur qui sait les lire
        // n'horodate plus « à l'instant » une position qui a attendu.
        await this.appel(this.http.post(`${api}/ma-position/`, {
          latitude: action.latitude, longitude: action.longitude, faite_le: action.faite_le,
          ...(action.precision_m != null ? { precision_m: action.precision_m } : {}),
        }));
        return null;
      case 'constat':
        await this.appel(this.http.post(`${api}/habitations/constat/`, action.constat));
        return null;
      case 'signalement_animaux': {
        const octets = action.photo ? await this.lireDans(coffres.photos, action.photo) : null;
        const photo = octets ? new Blob([octets], { type: 'image/jpeg' }) : null;
        await this.appel(this.http.post(`${api}/animaux/signalements/`, formulaireSignalement(action.signalement, photo)), DELAI_PHOTO_MS);
        return action.photo && !octets ? 'Signalement envoyé, mais sa photo n\'est plus sur ce téléphone.' : null;
      }
      case 'transfert_animaux': {
        const corps: Record<string, unknown> = { statut: action.statut };
        if (action.tetes != null) corps['tetes'] = action.tetes;
        if (action.personne) corps['personne'] = action.personne;
        await this.appel(this.http.post(`${api}/animaux/transferts/${action.transfert}/avancer/`, corps));
        return null;
      }
      case 'livraison_animaux':
        await this.appel(this.http.post(`${api}/animaux/livraisons/${action.livraison}/avancer/`,
          corpsAvancementLivraison({ statut: action.statut, quantite: action.quantite, personne: action.personne })));
        return null;
      case 'photo_constat':
      case 'photo_dossier': {
        const octets = await this.lireDans(coffres.photos, action.cle);
        if (!octets) return 'Les données de cette photo ne sont plus sur ce téléphone.';
        const formulaire = new FormData();
        if (action.genre === 'photo_constat') formulaire.append('constat', action.constat);
        else formulaire.append('dossier', action.dossier);
        formulaire.append('commentaire', action.commentaire);
        formulaire.append('fichier', new Blob([octets], { type: 'image/jpeg' }), 'photo.jpg');
        const chemin = action.genre === 'photo_constat' ? 'habitations/constat-photo/' : 'documents/';
        const reponse = await this.appel(this.http.post<{ empreinte?: string; sha256?: string }>(`${api}/${chemin}`, formulaire), DELAI_PHOTO_MS);
        const recue = reponse?.empreinte ?? reponse?.sha256;
        // Le serveur n'a pas reçu les octets qui sont partis d'ici : on ne l'efface pas en silence.
        return recue && recue.toLowerCase() !== action.empreinte.toLowerCase() ? ECART_EMPREINTE : null;
      }
    }
  }

  private async retirer(coffres: Coffres, identifiant: string, action: ActionTerrain): Promise<void> {
    await coffres.file.retirer(identifiant);
    if (action.genre === 'photo_constat' || action.genre === 'photo_dossier') await coffres.photos.retirer(action.cle);
    if (action.genre === 'signalement_animaux' && action.photo) await coffres.photos.retirer(action.photo);
  }

  private signaler(action: ActionTerrain, motif: string): void {
    if (action.genre === 'position' || action.genre === 'accuse') return;   // rien que la personne doive reprendre
    const libelle = 'libelle' in action ? action.libelle
      : action.genre === 'statut_mission' ? 'Changement de statut d\'une mission' : 'Envoi';
    this.zone.run(() => this.refus.update(liste => [...liste, { libelle, motif }].slice(-10)));
  }

  private async compter(): Promise<void> {
    const entrees = await this.file.tout();
    const presentes = new Set(entrees.map(e => e.identifiant));
    for (const identifiant of [...this.essais.keys()]) if (!presentes.has(identifiant)) this.essais.delete(identifiant);
    const bloques = [...this.essais.values()].filter(n => n >= ESSAIS_AVANT_SIGNALEMENT).length;
    this.zone.run(() => { this.enAttente.set(entrees.length); this.bloques.set(bloques); });
  }

  /** Ce que ce compte a laissé en attente dans l'autre zone : à dire, pour qu'il y retourne. */
  private async compterAutreZone(): Promise<void> {
    let nombre = 0;
    if (this.compte() && this.auth.canAccessDemo()) {
      const autre: ZoneTerrain = this.zoneActive() === 'PROD' ? 'DEMO' : 'PROD';
      try { nombre = (await this.coffre('envois', autre).tout()).length; } catch { nombre = 0; }
    }
    this.zone.run(() => this.enAttenteAutreZone.set(nombre));
  }

  /** À la déconnexion de l'espace terrain : rien de ce compte ne reste, dans aucune zone. */
  async effacer(): Promise<void> {
    this.annulerLaRelance();
    const usages: UsageCoffreTerrain[] = ['copies', 'envois', 'photos'];
    await Promise.all(ZONES_TERRAIN.flatMap(zone => usages.map(usage => this.coffre(usage, zone).vider())));
    this.essais.clear();
    this.recul = 0;
    this.enAttente.set(0);
    this.enAttenteAutreZone.set(0);
    this.bloques.set(0);
    this.refus.set([]);
  }

  /** Une erreur HTTP qui veut dire « pas de réseau » (ou serveur injoignable). */
  static estHorsLigne(erreur: unknown): boolean {
    return erreur instanceof HttpErrorResponse && (erreur.status === 0 || erreur.status >= 502);
  }

  /** Le message du serveur s'il en donne un, sinon une phrase générale. */
  static motifDuRefus(erreur: HttpErrorResponse): string {
    const corps = erreur.error as { error?: string; detail?: string } | null;
    return (typeof corps?.error === 'string' && corps.error) || (typeof corps?.detail === 'string' && corps.detail)
      || `Le serveur a refusé cet envoi (erreur ${erreur.status}).`;
  }
}
