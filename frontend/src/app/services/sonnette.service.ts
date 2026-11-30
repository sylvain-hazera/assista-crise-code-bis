import { Injectable, Injector, NgZone, inject, signal } from '@angular/core';
import { Subject } from 'rxjs';
import { environment } from '../../environments/environment';
import { AuthService } from '../auth/services/auth.service';

/** Un coup de sonnette : ce qui a changé pour moi, et où (jamais de texte). */
export interface CoupDeSonnette { sujet: string; equipe?: string; dossier?: string; mission?: string; conversation?: string }

/**
 * La sonnette (30/11/2026, backend/sonnette_asgi.py) : une connexion silencieuse vers le
 * serveur, qui prévient de ce qui me concerne au lieu de tout relire à intervalle court.
 *
 * Lue par fetch et non par EventSource : EventSource ne sait pas poser l'en-tête Authorization,
 * et un jeton dans l'adresse finirait dans les journaux du proxy et du WAF. Tenue tant que
 * l'onglet est visible, rouverte seule après une coupure ; un serveur sans sonnette (satellite,
 * central plus ancien) n'est pas réessayé avant 30 min.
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
      let statut = await this.lire(controleur);
      if (statut === 401) {
        try { await new Promise<void>((ok, ko) => this.injecteur.get(AuthService).refreshToken().subscribe({ next: () => ok(), error: ko })); }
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
    setTimeout(() => void this.tenir(), this.attente);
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
        try { coup = { sujet: evenement, ...JSON.parse(donnees) }; } catch { /* données illisibles : le sujet suffit */ }
        this.zone.run(() => this.coups$.next(coup));
      }
    }
  }
}
