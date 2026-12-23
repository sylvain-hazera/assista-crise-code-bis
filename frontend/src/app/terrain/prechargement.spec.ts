import { Routes } from '@angular/router';
import { prechargerLesPages } from './prechargement';

describe('préchargement des pages du terrain', () => {
  const tenuParLeServiceWorker = { onLine: true, serviceWorker: { controller: {} } } as unknown as Navigator;

  function routes(): { routes: Routes; ouvertes: string[] } {
    const ouvertes: string[] = [];
    const page = (nom: string) => ({ path: nom, loadComponent: async () => { ouvertes.push(nom); return class {}; } });
    return { ouvertes, routes: [{ path: '', redirectTo: 'missions', pathMatch: 'full' }, page('missions'), page('degats'), page('animaux')] };
  }

  beforeEach(() => localStorage.removeItem('terrain-pages-prechargees'));

  it('fait venir chaque page quand le service worker tient la page', async () => {
    const r = routes();
    expect(await prechargerLesPages(r.routes, tenuParLeServiceWorker)).toBeTrue();
    expect(r.ouvertes).toEqual(['missions', 'degats', 'animaux']);
  });

  it('ne fait rien hors ligne, ni sans service worker, ni en économie de données', async () => {
    const r = routes();
    expect(await prechargerLesPages(r.routes, { onLine: false, serviceWorker: { controller: {} } } as unknown as Navigator)).toBeFalse();
    expect(await prechargerLesPages(r.routes, { onLine: true, serviceWorker: { controller: null } } as unknown as Navigator)).toBeFalse();
    expect(await prechargerLesPages(r.routes,
      { onLine: true, serviceWorker: { controller: {} }, connection: { saveData: true } } as unknown as Navigator)).toBeFalse();
    expect(r.ouvertes).toEqual([]);
  });

  it('une page qui ne vient pas n\'empêche pas les autres', async () => {
    const r = routes();
    r.routes.splice(2, 0, { path: 'cassee', loadComponent: () => Promise.reject(new Error('réseau')) });
    expect(await prechargerLesPages(r.routes, tenuParLeServiceWorker)).toBeFalse();
    expect(r.ouvertes).toEqual(['missions', 'degats', 'animaux']);
  });
});
