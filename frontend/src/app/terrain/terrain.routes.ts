import { inject } from '@angular/core';
import { Router, Routes } from '@angular/router';
import { AuthService } from '../auth/services/auth.service';
import { evalueLesDegats } from './droits';

const degatsGuard = () => evalueLesDegats(inject(AuthService)) || inject(Router).parseUrl('/terrain/missions');

/** L'espace terrain (DOSSIER-PWA-INTERVENANTS.md, lots 2 et 5). Les équipes et la carte
 * reprennent les pages du site ; missions, alertes, dossiers, QR codes, dégâts et compte sont
 * écrits pour le téléphone. */
export const TERRAIN_ROUTES: Routes = [
  { path: '', redirectTo: 'missions', pathMatch: 'full' },
  { path: 'missions', loadComponent: () => import('./missions/terrain-missions.component').then(m => m.TerrainMissionsComponent) },
  { path: 'equipes', loadComponent: () => import('../pages/mes-equipes/mes-equipes.component').then(m => m.MesEquipesComponent) },
  { path: 'equipe/:id', loadComponent: () => import('../pages/mon-equipe/mon-equipe.component').then(m => m.MonEquipeComponent) },
  { path: 'carte', loadComponent: () => import('../public/global-map/global-map.component').then(m => m.GlobalMapComponent) },
  { path: 'sitac', loadComponent: () => import('../admin/sitac/sitac-page.component').then(m => m.SitacPageComponent) },
  { path: 'alertes', loadComponent: () => import('./alertes/terrain-alertes.component').then(m => m.TerrainAlertesComponent) },
  { path: 'dossiers', loadComponent: () => import('./dossiers/terrain-dossiers.component').then(m => m.TerrainDossiersComponent) },
  { path: 'qr', loadComponent: () => import('./qr/terrain-qr.component').then(m => m.TerrainQrComponent) },
  // Animaux d'élevage (12/12/2026) : signaler un troupeau, des animaux divagants, morts ou
  // blessés ; faire avancer les transferts confiés à mes équipes.
  { path: 'animaux', loadComponent: () => import('./animaux/terrain-animaux.component').then(m => m.TerrainAnimauxComponent) },
  { path: 'degats', canActivate: [degatsGuard], loadComponent: () => import('./degats/terrain-degats.component').then(m => m.TerrainDegatsComponent) },
  // Manifestations d'association (26/11/2026) : la page du site, faite pour le téléphone aussi.
  { path: 'manifestations', loadComponent: () => import('../pages/manifestations/manifestations.component').then(m => m.ManifestationsComponent) },
  // Parité avec l'application Android (28/11/2026) : Mon relevé et la mini veille du territoire.
  // Le parc de véhicules (16/12/2026) : l'étiquette QR de la cabine ouvre `vehicule/:id`.
  { path: 'vehicules', loadComponent: () => import('./vehicules/terrain-vehicules.component').then(m => m.TerrainVehiculesComponent) },
  { path: 'vehicule/:id', loadComponent: () => import('./vehicules/terrain-vehicules.component').then(m => m.TerrainVehiculesComponent) },
  { path: 'local/:id', loadComponent: () => import('./vehicules/terrain-local.component').then(m => m.TerrainLocalComponent) },
  // Parc radio (17/12/2026) : mes radios et mes canaux ; le QR collé sur une radio ouvre sa fiche.
  { path: 'radios', loadComponent: () => import('./radios/terrain-radios.component').then(m => m.TerrainRadiosComponent) },
  { path: 'materiel-radio/:id', loadComponent: () => import('./radios/terrain-radios.component').then(m => m.TerrainRadiosComponent) },
  { path: 'dotation', loadComponent: () => import('./vehicules/terrain-dotation.component').then(m => m.TerrainDotationComponent) },
  { path: 'releve', loadComponent: () => import('./releve/terrain-releve.component').then(m => m.TerrainReleveComponent) },
  { path: 'veille', loadComponent: () => import('./veille/terrain-veille.component').then(m => m.TerrainVeilleComponent) },
  { path: 'moi', loadComponent: () => import('./moi/terrain-moi.component').then(m => m.TerrainMoiComponent) },
];
