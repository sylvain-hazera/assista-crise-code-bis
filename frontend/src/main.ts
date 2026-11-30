import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { AppComponent } from './app/app.component';
import { definirConfigInstance } from './app/shared/utils/config-instance';

// Sur un satellite, /config-instance.json décrit l'instance (fond de carte local, rendu par son
// nginx) ; sur le central, c'est le fichier vide de public/ (30/11/2026 : son absence faisait une
// erreur 404 à chaque chargement de page). Illisible ou absent : configuration vide.
fetch('/config-instance.json', { cache: 'no-store' })
  .then(r => (r.ok ? r.json() : {}))
  .catch(() => ({}))
  .then(config => {
    definirConfigInstance(config);
    return bootstrapApplication(AppComponent, appConfig);
  })
  .catch((err) => console.error(err));
