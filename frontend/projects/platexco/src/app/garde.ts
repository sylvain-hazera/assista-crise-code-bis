import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { AuthService } from '../../../../src/app/auth/services/auth.service';
import { PlatexcoService } from './platexco.service';

/** Connecté, et rattaché à une collectivité. Sinon : la connexion, ou l'écran qui explique. */
export const gardeCollectivite: CanActivateFn = (_route, state) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  const platexco = inject(PlatexcoService);
  if (!auth.isLoggedIn()) {
    return router.createUrlTree(['/connexion'], { queryParams: { retour: state.url } });
  }
  return platexco.chargerMoi().pipe(
    map(moi => moi.admis ? true : router.createUrlTree(['/acces-reserve'])),
    catchError(() => of(router.createUrlTree(['/connexion'], { queryParams: { retour: state.url } }))),
  );
};
