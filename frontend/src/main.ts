import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { AppComponent } from './app/app.component';
import { definirConfigInstance } from './app/shared/utils/config-instance';
import { definirTerritoire } from './app/shared/utils/territoire';
import { environment } from './environments/environment';

// Sur un satellite, /config-instance.json décrit l'instance (fond de carte local, rendu par son
// nginx) ; sur le central, c'est le fichier vide de public/ (30/11/2026 : son absence faisait une
// erreur 404 à chaque chargement de page). Illisible ou absent : configuration vide.
//
// Le territoire de l'instance (19/12/2026, Nouvelle-Calédonie) est lu en même temps : centre des
// cartes, indicatif, radio. Sans réponse en 3 s : la France, et l'appli démarre quand même.
const lireJson = (url: string, delaiMs: number) => {
  const arret = new AbortController();
  const minuterie = setTimeout(() => arret.abort(), delaiMs);
  return fetch(url, { cache: 'no-store', signal: arret.signal })
    .then(r => (r.ok ? r.json() : {}))
    .catch(() => ({}))
    .finally(() => clearTimeout(minuterie));
};

// Le dernier territoire lu est gardé sur l'appareil : un démarrage lent ou hors ligne (réseau
// saturé pendant un cyclone, espace terrain ouvert en zone blanche) n'ouvre plus l'application
// « en France » à Nouméa. Ce sont des réglages publics de l'instance, rien de personnel.
const CLE_TERRITOIRE = 'assista.territoire';
const lireTerritoire = () => lireJson(`${environment.apiUrl}/territoire/`, 3000).then((territoire) => {
  try {
    if (territoire && Object.keys(territoire).length) {
      localStorage.setItem(CLE_TERRITOIRE, JSON.stringify(territoire));
      return territoire;
    }
    return JSON.parse(localStorage.getItem(CLE_TERRITOIRE) ?? '{}');
  } catch {
    return territoire ?? {};
  }
});

Promise.all([lireJson('/config-instance.json', 10000), lireTerritoire()])
  .then(([config, territoire]) => {
    definirConfigInstance(config);
    definirTerritoire(territoire);
    return bootstrapApplication(AppComponent, appConfig);
  })
  .catch((err) => console.error(err));
