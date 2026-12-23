import { Injectable, Injector, NgZone, inject, signal } from '@angular/core';
import { Subject } from 'rxjs';
import { environment } from '../../environments/environment';
import { AuthService } from '../auth/services/auth.service';

/** Un coup de sonnette : ce qui a changé pour moi, et où (jamais de texte). */
export interface CoupDeSonnette {
  sujet: string; equipe?: string; dossier?: string; mission?: string; conversation?: string;
  /** Numéro du coup, par personne : un numéro qui saute = un coup manqué. */
  n?: number;
  /** Secondes sur lesquelles étaler la relecture (sonnerie envoyée à beaucoup de monde). */
  etaler?: number;
}

/**
 * La sonnette (30/11/2026, backend/sonnette_asgi.py) : une connexion silencieuse vers le
 * serveur, qui prévient de ce qui me concerne au lieu de tout relire à intervalle court.
 *
 * Lue par fetch et non par EventSource : EventSource ne sait pas poser l'en-tête Authorization,
 * et un jeton dans l'adresse finirait dans les journaux du proxy et du WAF. Tenue tant que
 * l'onglet est visible, rouverte seule après une coupure ; un serveur sans sonnette (satellite,
 * central plus ancien) n'est pas réessayé avant 30 min.
 *
 * Les coups sont numérotés : un trou (numéro qui saute, compteur plus loin à la reconnexion)
 * est émis comme un coup « trou », pour que chaque écran relise tout. La reconnexion après une
 * coupure du serveur et la relecture d'une sonnerie de masse sont étalées au hasard.
 */
@Injectable({ providedIn: 'root' })
export class SonnetteService {
  // AuthService n'est demandé qu'au besoin (jeton à renouveler) : le service reste léger à injecter.
  private injecteur = inject(Injector);
  private zone = inject(NgZone);

  readonly ouverte = signal(false);
  readonly coups$ = new Subject<CoupDeSonnette>();

  private demarree = false;
  private controleur: AbortController | null = null;
  private absenteJusqua = 0;
  private attente = 2_000;
  private dernier: number | null = null;

  demarrer(): void {
    if (this.demarree || typeof document === 'undefined' || typeof fetch === 'undefined') return;
    this.demarree = true;
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) this.couper(); else void this.tenir();
    });
    void this.tenir();
  }

  private couper(): void {
    this.controleur?.abort();
    this.controleur = null;
    this.ouverte.set(false);
  }

  private async tenir(): Promise<void> {
    if (this.controleur || document.hidden || Date.now() < this.absenteJusqua) return;
    const controleur = new AbortController();
    this.controleur = controleur;
    let tenue = 0;
    try {
      const debut = Date.now();
      const jeton = localStorage.getItem('access_token');
      let statut = await this.lire(controleur);
      if (statut === 401) {
        // Par le point de passage commun : la sonnette et une requête refusée au même instant
        // ne demandent pas chacune leur renouvellement (le jeton ne sert qu'une fois).
        try { await new Promise<void>((ok, ko) => this.injecteur.get(AuthService).refreshToken(jeton).subscribe({ next: () => ok(), error: ko })); }
        catch { statut = -1; }
        if (statut === 401) statut = await this.lire(controleur);
      }
      tenue = Date.now() - debut;
      if (statut === 404 || statut === 405) this.absenteJusqua = Date.now() + 30 * 60_000;
    } catch { /* coupure réseau ou onglet caché */ }
    if (this.controleur === controleur) this.controleur = null;
    this.ouverte.set(false);
    if (document.hidden || Date.now() < this.absenteJusqua) return;
    this.attente = tenue > 30_000 ? 2_000 : Math.min(this.attente * 2, 120_000);
    // Au hasard dans la minute après une coupure du serveur : pas tous dans la même seconde.
    const delai = tenue > 30_000 ? 1_000 + Math.random() * 59_000 : this.attente + Math.random() * this.attente;
    setTimeout(() => void this.tenir(), delai);
  }

  /** Note le numéro, puis émet le coup (ou un « trou »), étalé au besoin. */
  private recevoir(coup: CoupDeSonnette): void {
    const avant = this.dernier;
    let trou = false;
    if (typeof coup.n === 'number') {
      if (avant !== null) trou = coup.sujet === 'etat' ? coup.n > avant : coup.n > avant + 1;
      this.dernier = avant === null ? coup.n : Math.max(avant, coup.n);
    }
    if (!trou && coup.sujet === 'etat') return;
    const emis: CoupDeSonnette = trou ? { sujet: 'trou' } : coup;
    const delai = (coup.etaler ?? 0) > 0 ? Math.random() * Math.min(coup.etaler!, 120) * 1000 : 0;
    const emettre = () => this.zone.run(() => this.coups$.next(emis));
    if (delai) setTimeout(emettre, delai); else emettre();
  }

  /** @returns le statut HTTP si la sonnette a refusé, 200 quand le flux s'est fermé normalement. */
  private async lire(controleur: AbortController): Promise<number> {
    const jeton = localStorage.getItem('access_token');
    if (!jeton) return 401;
    const reponse = await fetch(`${environment.apiUrl}/sonnette/`, {
      headers: { Authorization: `Bearer ${jeton}`, Accept: 'text/event-stream' },
      signal: controleur.signal, cache: 'no-store',
    });
    if (!reponse.ok || !reponse.body) return reponse.status;
    this.ouverte.set(true);
    this.attente = 2_000;
    const lecteur = reponse.body.getReader();
    const decodeur = new TextDecoder();
    let tampon = '';
    for (;;) {
      const { value, done } = await lecteur.read();
      if (done) return 200;
      tampon += decodeur.decode(value, { stream: true });
      let fin: number;
      while ((fin = tampon.indexOf('\n\n')) >= 0) {
        const bloc = tampon.slice(0, fin);
        tampon = tampon.slice(fin + 2);
        const evenement = /^event: ?(.*)$/m.exec(bloc)?.[1]?.trim();
        if (!evenement) continue;
        if (evenement === 'jeton-expire') { await lecteur.cancel(); return 200; }
        const donnees = /^data: ?(.*)$/m.exec(bloc)?.[1] ?? '{}';
        let coup: CoupDeSonnette = { sujet: evenement };
        try { coup = { ...JSON.parse(donnees), sujet: evenement }; } catch { /* données illisibles : le sujet suffit */ }
        this.recevoir(coup);
      }
    }
  }
}
