import { inject } from '@angular/core';
import { Router, CanActivateFn } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { AuthService } from '../../auth/services/auth.service';
import { UserRole } from '../../shared/models/user.model';

/** Rafraîchit le profil avant de statuer : le cache local de la connexion ne reflète pas un
 * droit accordé depuis (ex: accès démo). */
function withFreshProfile(authService: AuthService, router: Router, check: () => boolean) {
  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => check() ? true : router.parseUrl('/accueil')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && check() ? true : router.parseUrl('/accueil'))),
  );
}

/**
 * Le profil n'a pas pu être relu : est-ce un refus, ou seulement une lecture qui n'a pas abouti ?
 *
 * Seule une réponse du serveur qui dit non (401, 403) vaut refus. Pendant une coupure réseau, un
 * redémarrage du serveur ou une limite de débit, changer de page renvoyait à « Accès refusé » ou
 * à l'accueil public une personne qui avait le droit d'entrer : elle en concluait que ses droits
 * avaient été retirés. Dans ces cas on statue d'après le profil déjà connu du navigateur ; le
 * serveur revérifie de toute façon chaque appel de la page.
 */
export function profilConnuSuffit(erreur: unknown, authService: AuthService): boolean {
  const statut = (erreur as { status?: number } | null)?.status;
  if (statut === 401 || statut === 403) return false;
  return !!authService.getToken() && !!authService.getCurrentUser();
}

export const adminGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  return withFreshProfile(authService, router, () => authService.canEnterAdminArea());
};

export const sysAdminGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  return withFreshProfile(authService, router, () => authService.isSysAdmin());
};

/** Réservé à l'administrateur de la plateforme : supervision technique, comptes MQTT. */
export const adminPlateformeGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.isAdminPlateforme() ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.isAdminPlateforme())
      ? true : router.parseUrl('/accueil'))),
  );
};

/** Redirige vers une page « droits insuffisants » dans l'admin quand le rôle effectif n'est
 * pas institutionnel (au lieu d'erreurs dans chaque page). */
export const institutionalEffectiveGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.isInstitutionalEffective() ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.isInstitutionalEffective())
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Validation des comptes en attente (Secours organisés) : admin ou mairie (son code postal). */
export const accountValidationGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => {
      const role = authService.getEffectiveRole();
      return (role === UserRole.ADMIN || role === UserRole.LOCAL_AUTH)
        ? true
        : router.parseUrl('/admin/acces-refuse');
    }),
    catchError((erreur) => {
      const role = authService.getEffectiveRole();
      return of(profilConnuSuffit(erreur, authService) && (role === UserRole.ADMIN || role === UserRole.LOCAL_AUTH)
        ? true : router.parseUrl('/admin/acces-refuse'));
    }),
  );
};

/** Collectivités territoriales (isAutoriteLocaleCommunale), sinon 403 à l'usage.
 *
 * S'appelait `zonesGuard` : le nom venait de sa premiere page, mais le critere n'a jamais eu
 * de rapport avec les zones, et il garde aujourd'hui plusieurs ecrans qui n'en ont pas non
 * plus. Renomme le 28/10/2026 en ajoutant les habilitations au registre, pour ne pas ecrire
 * un troisieme garde au corps identique faute d'un nom juste. C'est le garde attendu par le
 * menu pour la visibilite `autorite-locale` (voir admin-sidebar.component.spec.ts). */
export const autoriteLocaleGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.isAutoriteLocaleCommunale() ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.isAutoriteLocaleCommunale())
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Gérer son association (Membres, Mobilisations) : un compte institutionnel, ou le bureau
 * d'une association quel que soit le type de son compte (décision du 16/12/2026). */
export const institutionnelOuBureauGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.isInstitutionalEffective() || authService.getCurrentUser()?.bureau_association
      ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.isInstitutionalEffective() || authService.getCurrentUser()?.bureau_association)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Membres association : champ serveur `acces_membres_association`.
 *
 * Les trois critères (administrateur, compte rattaché à une AASC, membre du bureau d'une AASC
 * même rattaché ailleurs) sont invérifiables côté navigateur — le dernier surtout, qui est un
 * attribut du rattachement et non du compte. Avant le 28/10/2026 la page était ouverte à tout
 * rôle institutionnel et se fermait d'elle-même : elle paraissait cassée à une mairie plutôt
 * qu'absente. */
/** « Revue des droits » (23/11/2026) : champ serveur `acces_revue_droits` — administrateur, ou
 * bureau, contact principal ou responsable d'une institution (backend/core/revue_droits.py). */
export const revueDroitsGuard: CanActivateFn = () => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_revue_droits ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_revue_droits)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

export const membresAssociationGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_membres_association ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_membres_association)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Campagnes de disponibilité : champ serveur `acces_campagnes`, vrai pour qui peut en mener
 * une — bureau d'une association, agent ou élu d'une collectivité, encadrant d'une équipe.
 * Distinct de `membresAssociationGuard` depuis le 14/11/2026 : les campagnes servent aussi
 * aux mairies. */
export const campagnesGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_campagnes ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_campagnes)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Registre des personnes vulnérables : champ serveur `acces_registre_vulnerables`, qui reflète
 * depuis le 28/10/2026 la DÉSIGNATION nominative (HabilitationRegistreVulnerables) et non plus
 * l'appartenance à la RCSC. Volontairement vrai avant que l'engagement au secret ne soit signé,
 * puisque c'est la page elle-même qui le fait signer — les fiches restent fermées jusque-là
 * (core/vulnerabilites.py). Non recalculable côté client. */
export const vulnerabilitesGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_registre_vulnerables ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_registre_vulnerables)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};


/** Domaine radio : champ serveur `acces_radio` (nœud personnel actif, passerelle de
 * l'institution, ou droit accordé — voir backend/core/acces_radio.py).
 *
 * Seul garde du projet à ne PAS renvoyer vers `/admin/acces-refuse` : il renvoie vers
 * `/admin/radio`, qui dit ce qu'il faut (un nœud, ou une passerelle) et permet de demander le
 * droit. « Accès refusé » serait exact et inutile — la personne a besoin de savoir ce qui lui
 * manque, pas qu'il lui manque quelque chose. */
export const radioGuard: CanActivateFn = (route, state) => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_radio ? true : router.parseUrl('/admin/radio')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_radio)
      ? true : router.parseUrl('/admin/radio'))),
  );
};

/** « Manifestations » (26/11/2026) : champ serveur `acces_manifestations` — membre actif ou bureau
 * d'une association. Un bénévole est un compte ordinaire : la page vit hors de /admin. */
export const manifestationsGuard: CanActivateFn = () => {
  const authService = inject(AuthService);
  const router = inject(Router);
  if (!authService.getToken()) return router.parseUrl('/accueil');
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_manifestations ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_manifestations)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** « Bénévolat » (valorisation, abandons de frais, reçus) : champ serveur `acces_benevolat` — bureau
 * d'une association. */
export const benevolatGuard: CanActivateFn = () => {
  const authService = inject(AuthService);
  const router = inject(Router);
  if (!authService.getToken()) return router.parseUrl('/accueil');
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_benevolat ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_benevolat)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Parc radio (17/12/2026) : bureau d'une association, référent transmissions, ou institution. */
export const parcRadioGuard: CanActivateFn = () => {
  const authService = inject(AuthService);
  const router = inject(Router);
  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  return authService.fetchMe().pipe(
    map(() => authService.getCurrentUser()?.acces_parc_radio ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && (authService.getCurrentUser()?.acces_parc_radio)
      ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};

/** Alertes automatiques (01/01/2027) : les rôles institutionnels, et les cadres d'une coordination
 * départementale, dont le compte peut être simple (champ serveur `acces_campagnes`). */
export const alertesAutomatiquesGuard: CanActivateFn = () => {
  const authService = inject(AuthService);
  const router = inject(Router);

  if (!authService.getToken()) {
    return router.parseUrl('/accueil');
  }
  const ouvert = () => authService.isInstitutionalEffective() || !!authService.getCurrentUser()?.acces_campagnes;
  return authService.fetchMe().pipe(
    map(() => ouvert() ? true : router.parseUrl('/admin/acces-refuse')),
    catchError((erreur) => of(profilConnuSuffit(erreur, authService) && ouvert() ? true : router.parseUrl('/admin/acces-refuse'))),
  );
};
