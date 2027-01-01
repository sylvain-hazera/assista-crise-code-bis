import { basculeSatelliteInterceptor } from './core/bascule-satellite.interceptor';
import { ApplicationConfig, LOCALE_ID, provideZoneChangeDetection } from '@angular/core';
import { registerLocaleData } from '@angular/common';
import localeFr from '@angular/common/locales/fr';
import { provideRouter, withInMemoryScrolling, withNavigationErrorHandler } from '@angular/router';
import { rechargerSiVersionPerimee } from './core/version-perimee';

import { routes } from './app.routes';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { authInterceptor } from './auth/interceptor/auth';
import { collectiviteInterceptor } from './core/collectivite.interceptor';
import { brouillonsEnvoiInterceptor } from './core/brouillons-envoi.interceptor';

// Sans elle, les dates sortent à l'américaine : « Sat », « 1/2/27 » pour le 2 janvier (01/01/2027).
registerLocaleData(localeFr);

export const appConfig: ApplicationConfig = {
  providers: [
    { provide: LOCALE_ID, useValue: 'fr-FR' },
    provideZoneChangeDetection({ eventCoalescing: true }),
    // Sans ça, Angular garde la position de scroll de la page précédente lors d'une navigation
    // (ex: admin/dossiers, tout en bas) — arriver sur une page plus courte (ex: admin/carte)
    // laisse alors l'écran vide (le scroll dépasse le contenu réel), donnant l'impression d'un
    // bug tant qu'on ne remonte pas manuellement. anchorScrolling: conserve le comportement des
    // ancres (#fragment) si jamais utilisées, seul le scroll "au changement de route" change.
    provideRouter(routes, withInMemoryScrolling({ scrollPositionRestoration: 'top', anchorScrolling: 'enabled' }),
      withNavigationErrorHandler(e => rechargerSiVersionPerimee(e.error, e.url))),
    // provideHttpClient(),
    provideHttpClient(withInterceptors([
      authInterceptor, collectiviteInterceptor,
      // Compte les échecs réseau de notre API : au-delà, proposer le satellite (23/11/2026).
      basculeSatelliteInterceptor,
      // Lit l'en-tête X-Brouillons-Envoi et ouvre la fenêtre de relecture. En dernier : il
      // n'observe que les réponses et ne modifie aucune requête.
      brouillonsEnvoiInterceptor,
    ]))

  ]
};
