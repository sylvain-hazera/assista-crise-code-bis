import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CommonModule, NgTemplateOutlet } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';

export type EtatTablette = 'COFFRE' | 'SANS_COFFRE' | 'PERDU' | 'EFFACE';
export type PosteAppareil = 'PILOTAGE' | 'INTERVENANT' | 'NAVIGATEUR' | 'INCONNU';

export interface TabletteCollectivite {
  id: string;
  titulaire: string;
  moi: boolean;
  plateforme: string;
  version: string;
  application: string;
  poste: PosteAppareil;
  /** Encore en service : ni remplacée par une autre installation, ni muette depuis 30 jours. */
  active: boolean;
  remplacee: boolean;
  date_creation: string;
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
  imports: [CommonModule, NgTemplateOutlet],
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
  /** Tablettes de pilotage seulement, ou aussi les téléphones intervenants et les navigateurs. */
  readonly tous = signal(false);

  readonly enService = computed(() => this.tablettes().filter((t) => t.active));
  readonly pilotage = computed(() => this.enService().filter((t) => t.poste === 'PILOTAGE'));
  readonly affichees = computed(() => (this.tous() ? this.enService() : this.pilotage()));
  readonly anciennes = computed(() => this.tablettes().filter((t) => !t.active));

  readonly postes: Record<PosteAppareil, string> = {
    PILOTAGE: 'Pilotage',
    INTERVENANT: 'Intervenant',
    NAVIGATEUR: 'Navigateur',
    INCONNU: 'Application',
  };

  readonly libelles: Record<EtatTablette, string> = {
    COFFRE: 'Plan hors ligne à jour',
    SANS_COFFRE: 'Sans plan hors ligne',
    PERDU: 'Perdue : effacement au prochain contact',
    EFFACE: 'Plan effacé',
  };

  ngOnInit(): void { this.charger(); }

  // Le tableau est un ng-template (partagé par les deux listes), dont le contexte n'est pas typé.
  nomDuPoste(t: TabletteCollectivite): string { return this.postes[t.poste] ?? 'Application'; }
  libelleEtat(t: TabletteCollectivite): string { return this.libelles[t.etat] ?? t.etat; }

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

  retirer(t: TabletteCollectivite): void {
    const qui = t.moi ? 'votre tablette' : `la tablette de ${t.titulaire}`;
    if (!confirm(`Retirer ${qui} de la liste ?\n\nUn appareil encore utilisé reviendra de lui-même à sa prochaine connexion.`)) return;
    this.agir(t, this.http.delete(`${this.api}/${t.id}/`));
  }

  /** Retire d'un coup toutes les anciennes installations (une tablette perdue n'en fait jamais partie). */
  retirerLesAnciennes(): void {
    const liste = this.anciennes().filter((t) => t.etat !== 'PERDU');
    if (!liste.length || !confirm(`Retirer ${liste.length} ancienne(s) installation(s) de la liste ?\n\n`
      + `Un appareil encore utilisé reviendra de lui-même à sa prochaine connexion.`)) return;
    this.enCours.set('anciennes');
    this.erreur.set('');
    let restant = liste.length;
    const fin = () => { if (--restant === 0) { this.enCours.set(null); this.charger(); } };
    for (const t of liste) {
      this.http.delete(`${this.api}/${t.id}/`).subscribe({
        next: fin,
        error: () => { this.erreur.set('Certaines installations n\'ont pas pu être retirées.'); fin(); },
      });
    }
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
