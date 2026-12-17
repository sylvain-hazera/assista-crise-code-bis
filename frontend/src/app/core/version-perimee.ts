/**
 * Une page ouverte avant une mise en ligne ne trouve plus les morceaux de l'ancienne version
 * (17/12/2026 : Stocks restait muet). On recharge alors la page demandée, une seule fois par
 * minute pour ne jamais boucler si le serveur est vraiment en panne.
 */
const CLE = 'ac-rechargement-version';

export function estVersionPerimee(erreur: unknown): boolean {
  const texte = String((erreur as { message?: string })?.message ?? erreur ?? '');
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError/i.test(texte);
}

export function rechargerSiVersionPerimee(erreur: unknown, url: string,
    fenetre: Pick<Window, 'location' | 'sessionStorage'> = window): boolean {
  if (!estVersionPerimee(erreur)) return false;
  const maintenant = Date.now();
  const dernier = +(fenetre.sessionStorage.getItem(CLE) ?? 0);
  if (maintenant - dernier < 60_000) return false;
  fenetre.sessionStorage.setItem(CLE, String(maintenant));
  fenetre.location.assign(url);
  return true;
}
