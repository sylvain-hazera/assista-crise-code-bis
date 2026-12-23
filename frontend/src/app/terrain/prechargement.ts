import { Routes } from '@angular/router';

const CLE = 'terrain-pages-prechargees';

/** Ce qui identifie la version en ligne : le nom (haché) de son script principal. */
function versionCourante(): string | null {
  if (typeof document === 'undefined') return null;
  const scripts = Array.from(document.querySelectorAll<HTMLScriptElement>('script[src]'));
  return scripts.map(s => s.src).find(src => /main-[A-Z0-9]+\.js/i.test(src)) ?? null;
}

/**
 * Fait venir sur l'appareil, pendant qu'il y a du réseau, toutes les pages de l'espace terrain.
 *
 * Chaque page est un morceau chargé à sa première ouverture, et chaque mise en ligne change le
 * nom de tous les morceaux : sans cela, une page pas encore rouverte depuis la dernière mise à
 * jour (« Dégâts », « Animaux »…) est introuvable en zone blanche, alors que la file hors ligne
 * était prête à recevoir la saisie. Le service worker range chaque morceau lu.
 *
 * Une fois par version, hors des économies de données demandées par la personne, et seulement
 * si le service worker tient la page (sinon rien ne serait gardé).
 */
export async function prechargerLesPages(routes: Routes, navigateur: Navigator | undefined =
    typeof navigator === 'undefined' ? undefined : navigator): Promise<boolean> {
  if (!navigateur || navigateur.onLine === false || !navigateur.serviceWorker?.controller) return false;
  if ((navigateur as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData) return false;
  const version = versionCourante();
  try {
    if (version && localStorage.getItem(CLE) === version) return false;
  } catch { /* stockage indisponible : on précharge à chaque ouverture */ }
  let tout = true;
  for (const route of routes) {
    if (!route.loadComponent) continue;
    try { await route.loadComponent(); } catch { tout = false; }
  }
  try {
    if (tout && version) localStorage.setItem(CLE, version);
  } catch { /* idem */ }
  return tout;
}
