/*
 * Service worker du site installable (DOSSIER-PWA-INTERVENANTS.md, 20/11/2026).
 *
 * Il ne fait que ceci :
 * - la page (index.html) : réseau d'abord, la dernière copie si le réseau manque — l'application
 *   s'ouvre hors ligne, et une version en ligne est toujours la plus récente ;
 * - les fichiers JS/CSS/polices au nom haché : mis en cache à la première lecture (leur nom
 *   change à chaque version) ; quand une nouvelle version du site est lue, les JS/CSS de
 *   l'ancienne sont retirés du cache (ils ne serviront plus, et le cache partage son quota avec
 *   la file hors ligne et ses photos) ;
 * - RIEN d'autre : ni /api/ (les données hors ligne vivent chiffrées dans IndexedDB, jamais en
 *   clair dans un cache), ni /media/, ni /mobile/, ni /admin-django/.
 *
 * Changer ce fichier (VERSION) remplace l'ancien service worker et vide ses caches.
 */
const VERSION = 'coquille-2026-11-21';
const PAGE = '/index.html';

self.addEventListener('install', (evenement) => {
  evenement.waitUntil(
    caches.open(VERSION).then((cache) => cache.add(new Request(PAGE, { cache: 'reload' }))).catch(() => {}),
  );
  self.skipWaiting();
});

self.addEventListener('activate', (evenement) => {
  evenement.waitUntil(
    caches.keys()
      .then((noms) => Promise.all(noms.filter((nom) => nom !== VERSION).map((nom) => caches.delete(nom))))
      .then(() => self.clients.claim()),
  );
});

function jamaisEnCache(url) {
  return ['/api/', '/media/', '/mobile/', '/admin-django/', '/grafana/', '/static/', '/sw.js']
    .some((prefixe) => url.pathname.startsWith(prefixe));
}

const HACHE = /-[A-Z0-9]{8,}\.(js|css)$|\.(woff2?|ttf)$/i;
const MORCEAU = /-[A-Z0-9]{8,}\.(js|css)$/i;
/* Où le cache retient de quelle version du site viennent ses morceaux. */
const REPERE = '/__version-des-morceaux__';

/*
 * Garde la page lue en ligne comme page de secours hors ligne, et fait le ménage quand la
 * version du site a changé.
 *
 * La page de l'application nomme son script principal (main-XXXX.js). Une page qui n'en nomme
 * pas n'est pas l'application (document servi sous le même nom de domaine) : elle n'est pas
 * gardée, sinon elle prendrait la place de l'application hors ligne. Si le script principal a
 * changé depuis la dernière lecture, les morceaux gardés sont ceux d'une version qui n'est plus
 * servie : on les retire. Fait AVANT de rendre la page, pour ne pas effacer les morceaux que
 * celle-ci va demander ; borné dans le temps, et sans jamais faire échouer l'ouverture.
 */
function garderLaPage(aLire, aGarder) {
  const travail = aLire.text().then((texte) => {
    const trouve = /main-[A-Z0-9]{8,}\.js/i.exec(texte);
    if (!trouve) return undefined;
    return caches.open(VERSION).then((cache) => cache.match(REPERE)
      .then((repere) => (repere ? repere.text() : ''))
      .then((connue) => {
        if (!connue || connue === trouve[0]) return undefined;
        return cache.keys().then((requetes) => Promise.all(requetes
          .filter((requete) => MORCEAU.test(new URL(requete.url).pathname))
          .map((requete) => cache.delete(requete))));
      })
      .then(() => Promise.all([cache.put(REPERE, new Response(trouve[0])), cache.put(PAGE, aGarder)])));
  }).catch(() => undefined);
  const delai = new Promise((resolve) => setTimeout(resolve, 2000));
  return Promise.race([travail, delai]);
}

self.addEventListener('fetch', (evenement) => {
  const requete = evenement.request;
  if (requete.method !== 'GET') return;
  const url = new URL(requete.url);
  if (url.origin !== self.location.origin || jamaisEnCache(url)) return;

  if (requete.mode === 'navigate') {
    evenement.respondWith(
      fetch(requete)
        .then((reponse) => {
          if (!reponse.ok) return reponse;
          return garderLaPage(reponse.clone(), reponse.clone()).then(() => reponse, () => reponse);
        })
        .catch(() => caches.match(PAGE).then((copie) => copie || Response.error())),
    );
    return;
  }

  if (HACHE.test(url.pathname)) {
    evenement.respondWith(
      caches.match(requete).then((copie) => copie || fetch(requete).then((reponse) => {
        if (reponse.ok) {
          const aGarder = reponse.clone();
          caches.open(VERSION).then((cache) => cache.put(requete, aGarder));
        }
        return reponse;
      })),
    );
  }
});

/*
 * Notifications poussées (lot 4) : le serveur n'envoie qu'un titre et la page à ouvrir, chiffrés
 * pour ce seul navigateur (backend/core/web_push.py). Le détail se lit dans l'application.
 */
self.addEventListener('push', (evenement) => {
  let message = {};
  try { message = evenement.data ? evenement.data.json() : {}; } catch (e) { message = {}; }
  const lien = typeof message.lien === 'string' && message.lien.startsWith('/') ? message.lien : '/terrain/alertes';
  evenement.waitUntil(self.registration.showNotification(message.titre || 'Nouvelle notification', {
    body: 'Touchez pour ouvrir.',
    icon: '/api/pwa/icone/?taille=192',
    badge: '/api/pwa/icone/?taille=192',
    tag: message.id || undefined,
    requireInteraction: !!message.urgent,
    data: { lien },
  }));
});

self.addEventListener('notificationclick', (evenement) => {
  evenement.notification.close();
  const lien = (evenement.notification.data && evenement.notification.data.lien) || '/terrain/alertes';
  evenement.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((fenetres) => {
      for (const fenetre of fenetres) {
        if ('focus' in fenetre) {
          fenetre.navigate(lien).catch(() => {});
          return fenetre.focus();
        }
      }
      return self.clients.openWindow(lien);
    }),
  );
});

