import { Routes } from '@angular/router';
import { gardeCollectivite } from './garde';

export const routes: Routes = [
  { path: 'connexion', loadComponent: () => import('./pages/connexion.component').then(m => m.ConnexionComponent),
    title: 'Connexion · Platexco' },
  { path: 'acces-reserve', loadComponent: () => import('./pages/acces-reserve.component').then(m => m.AccesReserveComponent),
    title: 'Accès réservé · Platexco' },
  {
    path: '', canActivate: [gardeCollectivite],
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'annonces' },
      { path: 'annonces', loadComponent: () => import('./pages/annonces.component').then(m => m.AnnoncesComponent),
        title: 'Annonces · Platexco' },
      { path: 'annonces/:id', loadComponent: () => import('./pages/annonce.component').then(m => m.AnnonceComponent),
        title: 'Annonce · Platexco' },
      { path: 'publier', loadComponent: () => import('./pages/publier.component').then(m => m.PublierComponent),
        title: 'Publier · Platexco' },
      { path: 'publier/:id', loadComponent: () => import('./pages/publier.component').then(m => m.PublierComponent),
        title: 'Modifier · Platexco' },
      { path: 'mes-annonces', loadComponent: () => import('./pages/mes-annonces.component').then(m => m.MesAnnoncesComponent),
        title: 'Nos annonces · Platexco' },
      { path: 'echanges', loadComponent: () => import('./pages/echanges.component').then(m => m.EchangesComponent),
        title: 'Échanges · Platexco' },
      { path: 'recapitulatifs', loadComponent: () => import('./pages/recaps.component').then(m => m.RecapsComponent),
        title: 'Récapitulatifs · Platexco' },
      { path: 'collectivite', loadComponent: () => import('./pages/collectivite.component').then(m => m.CollectiviteComponent),
        title: 'Notre collectivité · Platexco' },
    ],
  },
  { path: '**', redirectTo: 'annonces' },
];
