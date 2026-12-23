import { EMPTY, Observable, merge, timer } from 'rxjs';
import { catchError, exhaustMap, filter, timeout } from 'rxjs/operators';

/** Réglages facultatifs d'une relève périodique. */
export interface OptionsReleve {
  /** Appelé quand une lecture échoue (erreur du serveur, coupure, délai dépassé). La relève
   * continue : c'est ici que l'écran note « dernière mise à jour à … » ou affiche son message. */
  surErreur?: (erreur: unknown) => void;
  /** Durée au-delà de laquelle une lecture sans réponse est abandonnée, pour que la suivante
   * puisse partir. Par défaut : deux intervalles, et jamais moins de 30 secondes. */
  delaiMaxMs?: number;
}

/** Émet dès la souscription, puis toutes les `intervalMs` — mais jamais pendant que l'onglet
 * est en arrière-plan (`document.hidden`), et rafraîchit immédiatement dès qu'il redevient
 * visible plutôt que d'attendre le prochain tick. Évite deux travers d'un `setInterval` naïf :
 * gaspiller des requêtes réseau/batterie sur un onglet minimisé, et laisser l'utilisateur
 * revenir sur une page restée périmée pendant qu'il regardait ailleurs.
 *
 * Une lecture qui échoue ne termine pas la relève : le tour est sauté (et signalé par
 * `surErreur`), le suivant repart. Un écran laissé ouvert des heures (écran mural, cloche) ne
 * reste donc pas figé sur une coupure de dix secondes. Le flux rendu n'émet jamais d'erreur.
 *
 * Tant qu'une lecture est en vol, les tours suivants sont ignorés (`exhaustMap`) : jamais deux
 * requêtes qui se chevauchent pour la même source, et un serveur plus lent que l'intervalle
 * finit quand même par être lu, au lieu de voir chaque requête annulée par la suivante. */
export function pollWhileVisible<T>(fetchFn: () => Observable<T>, intervalMs: number,
                                    options: OptionsReleve = {}): Observable<T> {
  const visibiliteRegagnee$ = new Observable<void>(subscriber => {
    if (typeof document === 'undefined') return undefined;
    const gestionnaire = () => {
      if (!document.hidden) subscriber.next();
    };
    document.addEventListener('visibilitychange', gestionnaire);
    return () => document.removeEventListener('visibilitychange', gestionnaire);
  });
  const delaiMax = options.delaiMaxMs ?? Math.max(30_000, 2 * intervalMs);
  const lecture = (): Observable<T> => {
    try {
      return fetchFn();
    } catch (erreur) {
      options.surErreur?.(erreur);
      return EMPTY;
    }
  };

  return merge(timer(0, intervalMs), visibiliteRegagnee$).pipe(
    filter(() => typeof document === 'undefined' || !document.hidden),
    exhaustMap(() => lecture().pipe(
      timeout(delaiMax),
      catchError(erreur => {
        options.surErreur?.(erreur);
        return EMPTY;
      }),
    )),
  );
}
