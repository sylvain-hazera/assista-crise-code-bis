/**
 * Une page ouverte avant une mise en ligne ne trouve plus les morceaux de l'ancienne version
 * (17/12/2026 : Stocks restait muet). On recharge alors la page demandée, une seule fois par
 * minute pour ne jamais boucler si le serveur est vraiment en panne.
 *
 * Hors ligne, le même échec veut dire autre chose : la page demandée n'a jamais été ouverte
 * depuis la dernière mise en ligne, son morceau n'est pas sur l'appareil. Recharger ne le
 * ferait pas venir et viderait l'écran ; on reste donc sur la page en cours, et on le dit.
 */
const CLE = 'ac-rechargement-version';

export function estVersionPerimee(erreur: unknown): boolean {
  const texte = String((erreur as { message?: string })?.message ?? erreur ?? '');
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError/i.test(texte);
}

export const PAGE_ABSENTE_HORS_LIGNE = 'Cette page n\'est pas disponible hors ligne : elle n\'a pas encore été ouverte '
  + 'sur cet appareil depuis la dernière mise à jour. Elle s\'ouvrira au retour du réseau.';

export function rechargerSiVersionPerimee(erreur: unknown, url: string,
    fenetre: Pick<Window, 'location' | 'sessionStorage'> = window,
    enLigne: boolean = typeof navigator === 'undefined' || navigator.onLine !== false,
    prevenir: (message: string) => void = message => { if (typeof alert === 'function') alert(message); }): boolean {
  if (!estVersionPerimee(erreur)) return false;
  if (!enLigne) {
    prevenir(PAGE_ABSENTE_HORS_LIGNE);
    return false;
  }
  const maintenant = Date.now();
  const dernier = +(fenetre.sessionStorage.getItem(CLE) ?? 0);
  if (maintenant - dernier < 60_000) return false;
  fenetre.sessionStorage.setItem(CLE, String(maintenant));
  fenetre.location.assign(url);
  return true;
}
