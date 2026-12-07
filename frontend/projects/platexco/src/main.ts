import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { RacineComponent } from './app/racine.component';

bootstrapApplication(RacineComponent, appConfig).catch(err => console.error(err));
