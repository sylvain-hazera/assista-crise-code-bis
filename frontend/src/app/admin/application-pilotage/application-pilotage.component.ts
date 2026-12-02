import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';

export interface PublicationPilotage {
  version: string;
  code: number;
  date: string | null;
  taille: number | null;
  sha256: string | null;
  marque: string;
}

/** L'APK « Pilotage » (01/12/2026) : application Android de la cellule de crise, avec passerelle
 * radio et mode dégradé hors connexion. Jamais publique : elle ne se télécharge qu'ici, par un
 * acteur institutionnel (contrôle côté serveur, core/views_applications.py). */
@Component({
  selector: 'app-application-pilotage',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './application-pilotage.component.html',
  styleUrl: './application-pilotage.component.scss',
})
export class ApplicationPilotageComponent implements OnInit {
  private http = inject(HttpClient);
  private api = `${environment.apiUrl}/applications/pilotage`;

  readonly publication = signal<PublicationPilotage | null>(null);
  readonly chargement = signal(true);
  readonly absente = signal(false);
  readonly erreur = signal('');
  readonly telechargement = signal(false);
  readonly surIphone = typeof navigator !== 'undefined' && /iPhone|iPad|iPod/i.test(navigator.userAgent);

  ngOnInit(): void {
    this.http.get<PublicationPilotage>(`${this.api}/`).subscribe({
      next: (p) => { this.publication.set(p); this.chargement.set(false); },
      error: (e: HttpErrorResponse) => {
        this.chargement.set(false);
        if (e.status === 404) this.absente.set(true);
        else this.erreur.set('Impossible de lire la version publiée. Réessayez dans un instant.');
      },
    });
  }

  telecharger(): void {
    const p = this.publication();
    if (!p || this.telechargement()) return;
    this.telechargement.set(true);
    this.erreur.set('');
    this.http.get(`${this.api}/telecharger/`, { responseType: 'blob' }).subscribe({
      next: (fichier) => {
        const lien = document.createElement('a');
        lien.href = URL.createObjectURL(fichier);
        lien.download = `${p.marque}-pilotage-${p.version}.apk`;
        lien.click();
        setTimeout(() => URL.revokeObjectURL(lien.href), 10_000);
        this.telechargement.set(false);
      },
      error: () => {
        this.telechargement.set(false);
        this.erreur.set('Le téléchargement a échoué. Vérifiez votre connexion et réessayez.');
      },
    });
  }

  taille(octets: number | null): string {
    return octets ? `${(octets / 1_048_576).toFixed(0)} Mo` : '';
  }
}
