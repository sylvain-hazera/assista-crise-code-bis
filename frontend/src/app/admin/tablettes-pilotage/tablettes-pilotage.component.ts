import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';

export type EtatTablette = 'COFFRE' | 'SANS_COFFRE' | 'PERDU' | 'EFFACE';

export interface TabletteCollectivite {
  id: string;
  titulaire: string;
  moi: boolean;
  plateforme: string;
  version: string;
  dernier_contact: string;
  coffre_synchro_le: string | null;
  coffre_expire_le: string | null;
  perdu_le: string | null;
  perdu_par: string;
  coffre_efface_le: string | null;
  etat: EtatTablette;
}

/** Les téléphones et tablettes des membres de la collectivité, et le plan qu'ils gardent hors
 * ligne (04/12/2026, core/coffre_collectivite.py). Une tablette perdue ou volée se déclare ici :
 * elle efface son plan au prochain contact, et les sessions de son titulaire sont coupées. Sans
 * contact, elle l'efface d'elle-même au bout de 90 jours. */
@Component({
  selector: 'app-tablettes-pilotage',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './tablettes-pilotage.component.html',
  styleUrl: './tablettes-pilotage.component.scss',
})
export class TablettesPilotageComponent implements OnInit {
  private http = inject(HttpClient);
  private api = `${environment.apiUrl}/appareils-collectivite`;

  readonly tablettes = signal<TabletteCollectivite[]>([]);
  readonly chargement = signal(true);
  readonly erreur = signal('');
  readonly enCours = signal<string | null>(null);

  readonly libelles: Record<EtatTablette, string> = {
    COFFRE: 'Plan hors ligne à jour',
    SANS_COFFRE: 'Sans plan hors ligne',
    PERDU: 'Perdue : effacement au prochain contact',
    EFFACE: 'Plan effacé',
  };

  ngOnInit(): void { this.charger(); }

  charger(): void {
    this.http.get<TabletteCollectivite[]>(`${this.api}/`).subscribe({
      next: (t) => { this.tablettes.set(t); this.chargement.set(false); },
      error: () => { this.chargement.set(false); this.erreur.set('Impossible de lire les tablettes. Réessayez dans un instant.'); },
    });
  }

  declarerPerdue(t: TabletteCollectivite): void {
    const qui = t.moi ? 'votre tablette' : `la tablette de ${t.titulaire}`;
    if (!confirm(`Déclarer perdue ${qui} ?\n\nElle effacera son plan hors ligne dès qu'elle se reconnectera, `
      + `et ${t.moi ? 'vos sessions seront coupées' : 'les sessions de ' + t.titulaire + ' seront coupées'} : `
      + `il faudra se reconnecter sur les autres appareils.`)) return;
    this.agir(t, this.http.post(`${this.api}/${t.id}/perdu/`, {}));
  }

  annuler(t: TabletteCollectivite): void {
    this.agir(t, this.http.delete(`${this.api}/${t.id}/perdu/`));
  }

  private agir(t: TabletteCollectivite, requete: ReturnType<HttpClient['post']>): void {
    this.enCours.set(t.id);
    this.erreur.set('');
    requete.subscribe({
      next: () => { this.enCours.set(null); this.charger(); },
      error: (e: HttpErrorResponse) => {
        this.enCours.set(null);
        this.erreur.set(e.error?.error ?? 'L\'action n\'a pas abouti. Réessayez dans un instant.');
      },
    });
  }
}
