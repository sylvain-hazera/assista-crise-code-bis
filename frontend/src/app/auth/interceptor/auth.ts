import { HttpErrorResponse, HttpEvent, HttpHandlerFn, HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { inject } from '@angular/core';
import { AuthService } from '../../auth/services/auth.service';
import { BehaviorSubject, Observable, catchError, filter, switchMap, take, throwError } from 'rxjs';
import { environment } from '../../../environments/environment';
import { PerimetreService } from '../../services/perimetre.service';
import { UserRole } from '../../shared/models/user.model';

let isRefreshing = false;
const refreshedTokenSubject = new BehaviorSubject<string | null>(null);

function withAuth(req: HttpRequest<unknown>, token: string): HttpRequest<unknown> {
  return req.clone({ headers: req.headers.set('Authorization', `Bearer ${token}`) });
}

function withEnvironment(req: HttpRequest<unknown>, authService: AuthService): HttpRequest<unknown> {
  return req.clone({ headers: req.headers.set('X-Environment', authService.getEnvironment()) });
}

/** Périmètre de consultation d'un administrateur (voir PerimetreService) : ce qu'il a choisi de
 * regarder part avec chaque requête. Envoyé seulement pour ce rôle — le serveur l'ignorerait
 * pour tout autre, autant ne pas le dire. */
function withPerimetre(req: HttpRequest<unknown>, authService: AuthService, perimetre: PerimetreService): HttpRequest<unknown> {
  if (authService.getEffectiveRole() !== UserRole.ADMIN) { return req; }
  const chemin = typeof window !== 'undefined' ? window.location.pathname : '';
  return req.clone({ headers: req.headers.set('X-Perimetre', perimetreEnvoye(perimetre.choix, chemin)) });
}

/** Dans le pilotage (/pilotage, APK pilotage) et sur /terrain, c'est la crise ouverte qui dit
 * ce qu'on regarde, pas le sélecteur de la barre du haut -- qui n'existe d'ailleurs pas sur ces
 * écrans (12/12/2026). Un administrateur dont l'institution est en Gironde ouvrait une crise
 * de la Loire : la tuile « en attente » (non filtrée) disait 213, les listes 0. Ces écrans
 * filtrent déjà par crise côté client ; on leur envoie donc `TOUT`. Rien ne change pour les
 * autres rôles : l'en-tête n'est envoyé qu'aux administrateurs. */
export function perimetreEnvoye(choix: string, chemin: string): string {
  return /^\/(pilotage|terrain)(\/|$)/.test(chemin) ? PerimetreService.TOUT : choix;
}

function isAuthEndpoint(url: string): boolean {
  // /token/, /token/refresh/, /token/blacklist/ : jamais de retry dessus (boucle infinie
  // sinon, ou tentative de rafraîchissement absurde sur un login qui a juste échoué).
  //
  // Même chose pour les autres étapes de la connexion (15/11/2026) : leur 401 veut dire
  // « code incorrect » ou « il faut un code », pas « session expirée ». Tenter un
  // rafraîchissement déconnecterait la personne au milieu de sa connexion.
  return url.includes('/token/') || url.includes('/connexion/')
    || url.includes('/magic-login/') || url.includes('/activate-account/');
}

// Ces en-têtes ne doivent JAMAIS partir vers un service tiers (ex: Base Adresse Nationale
// pour l'autocomplétion d'adresse) : un serveur externe qui ne les déclare pas dans son
// Access-Control-Allow-Headers fait échouer le préflight CORS entier, cassant la requête
// même pour un usage anonyme sans token (observé avec X-Environment sur l'API BAN).
/**
 * L'adresse à employer si `url` vise notre API, ou null sinon.
 *
 * 23/11/2026 : en production, `apiUrl` est relatif (« /api »), mais les liens de pagination que
 * rend le serveur (`next`) sont absolus (« https://www.assista-crise.fr/api/…?page=2 »). Ils
 * n'étaient pas reconnus comme les nôtres : partis sans jeton, refusés (401), et la page
 * Institutions affichait « Impossible de charger les données » dès qu'une seconde page
 * existait. Une adresse absolue du même hôte, sous le chemin de l'API, est la nôtre ; on la
 * ramène alors à la forme de `apiUrl` (relative en production : ni hôte ni schéma à recopier).
 */
export function adresseDeNotreApi(url: string, apiUrl: string = environment.apiUrl,
                                  origine: string = globalThis.location?.origin ?? ''): string | null {
  if (url.startsWith(apiUrl)) return url;
  try {
    const cible = new URL(url);
    const base = new URL(apiUrl, origine || cible.origin);
    if (cible.host !== base.host || !cible.pathname.startsWith(base.pathname)) return null;
    return apiUrl.startsWith('/') ? cible.pathname + cible.search : base.origin + cible.pathname + cible.search;
  } catch {
    return null;   // adresse relative étrangère à l'API, ou illisible
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const adresse = adresseDeNotreApi(req.url);
  if (adresse === null) {
    return next(req);
  }
  if (adresse !== req.url) req = req.clone({ url: adresse });

  const authService = inject(AuthService);
  const token = authService.getToken();
  // Posé sur la requête d'origine : elle est rejouée telle quelle après un renouvellement de
  // session, et doit alors porter le même périmètre.
  req = withPerimetre(req, authService, inject(PerimetreService));
  let cloned = token ? withAuth(req, token) : req;
  cloned = withEnvironment(cloned, authService);

  return next(cloned).pipe(
    catchError((error: HttpErrorResponse) => {
      // Sans session, un 401 sur l'activation du code de sécurité veut dire « jeton
      // d'activation expiré » : il n'y a rien à rafraîchir.
      if (error.status !== 401 || isAuthEndpoint(req.url)
          || (!token && req.url.includes('/second-facteur/'))) {
        return throwError(() => error);
      }
      return handleUnauthorized(req, next, authService);
    })
  );
};

function handleUnauthorized(
  req: HttpRequest<unknown>,
  next: HttpHandlerFn,
  authService: AuthService
): Observable<HttpEvent<unknown>> {
  if (!isRefreshing) {
    isRefreshing = true;
    refreshedTokenSubject.next(null);

    return authService.refreshToken().pipe(
      switchMap(res => {
        isRefreshing = false;
        refreshedTokenSubject.next(res.access);
        return next(withEnvironment(withAuth(req, res.access), authService));
      }),
      catchError(err => {
        isRefreshing = false;
        authService.logout();
        return throwError(() => err);
      })
    );
  }

  // Un rafraîchissement est déjà en cours (déclenché par une autre requête en parallèle) :
  // on attend le nouveau token plutôt que de déclencher un second rafraîchissement, qui
  // échouerait puisque le refresh token en cours de rotation devient à usage unique.
  return refreshedTokenSubject.pipe(
    filter((newToken): newToken is string => newToken !== null),
    take(1),
    switchMap(newToken => next(withEnvironment(withAuth(req, newToken), authService)))
  );
}
