import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule, NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';

export interface ContactActivation {
  id: string;
  service: string;
  service_libelle: string;
  libelle: string;
  email: string;
  pre_alerte: boolean;
  activation: boolean;
  suivi: boolean;
  actif: boolean;
  ajoutee_par: string;
  par_le_partenaire: boolean;
  modifiable: boolean;
}

export interface Envoi {
  qui: string;
  crise: string;
  evenement: 'PRE_ALERTE' | 'ACTIVATION' | 'SUIVI';
  detail: string;
  envoye_le: string;
  adresses: number;
  accuses: number;
}

export interface EtatCOD {
  ouvert: boolean;
  ouvert_le: string | null;
  ouvert_par: string;
  ferme_le: string | null;
  adresses_cod: number;
}

export interface FichePartenaire {
  genre: string;
  libelle: string;
  fiche: boolean;
  institution: { id: string; nom: string; a_un_compte: boolean } | null;
  contacts: ContactActivation[];
  annuaire: { nom: string; organisme: string; email: string }[];
  annuaire_utilise: boolean;
  cod: EtatCOD | null;
  peut_basculer_cod: boolean;
}

interface PagePartenaire {
  mode: 'partenaire';
  institution: string;
  secteur: { niveau: string; niveau_libelle: string; nom: string };
  contacts: ContactActivation[];
  historique: Envoi[];
  services: [string, string][];
  cod: EtatCOD | null;
}

interface PageCommune {
  mode: 'commune';
  institution: string;
  fiches: FichePartenaire[];
  historique: Envoi[];
  services: [string, string][];
}

type Abonnement = 'pre_alerte' | 'activation' | 'suivi' | 'actif';

interface NouvelleAdresse { service: string; libelle: string; email: string; pre_alerte: boolean; activation: boolean; suivi: boolean }

const VIDE = (): NouvelleAdresse => ({ service: 'AUTRE', libelle: '', email: '', pre_alerte: true, activation: true, suivi: true });

/** Fiches des partenaires prévenus automatiquement des pré-alertes et activations de PCS
 * (05/12/2026, backend/core/diffusion_pcs.py). Un partenaire (préfecture, SDIS, gendarmerie…)
 * y tient ses adresses ; une commune y complète celles de ses partenaires, sans toucher à ce que
 * le partenaire a saisi. */
@Component({
  selector: 'app-activations-pcs',
  standalone: true,
  imports: [CommonModule, FormsModule, NgTemplateOutlet],
  templateUrl: './activations-pcs.component.html',
  styleUrl: './activations-pcs.component.scss',
})
export class ActivationsPcsComponent implements OnInit {
  private http = inject(HttpClient);
  private api = `${environment.apiUrl}/activations-pcs`;

  readonly partenaire = signal<PagePartenaire | null>(null);
  readonly commune = signal<PageCommune | null>(null);
  readonly erreur = signal('');
  readonly enCours = signal(false);
  readonly info = signal('');

  /** Formulaire d'ajout : un par fiche (clé = genre), ou « moi » pour le partenaire. */
  nouveaux: Record<string, NouvelleAdresse> = {};

  readonly evenements: Record<Envoi['evenement'], string> = { PRE_ALERTE: 'Pré-alerte', ACTIVATION: 'Activation', SUIVI: 'Suivi' };

  ngOnInit(): void { this.charger(); }

  // Contexte des ng-template non typé : passer par une méthode.
  libelleEvenement(e: string): string { return this.evenements[e as Envoi['evenement']] ?? e; }

  charger(): void {
    this.http.get<PagePartenaire | PageCommune>(`${this.api}/`).subscribe({
      next: (p) => {
        if (p.mode === 'commune') {
          this.commune.set(p);
          for (const f of p.fiches) this.nouveaux[f.genre] ??= VIDE();
        } else {
          this.partenaire.set(p);
          this.nouveaux['moi'] ??= VIDE();
        }
      },
      error: () => this.erreur.set('Impossible de lire les fiches. Réessayez dans un instant.'),
    });
  }

  formulaire(cle: string): NouvelleAdresse { return (this.nouveaux[cle] ??= VIDE()); }

  ajouter(cle: string): void {
    const n = this.formulaire(cle);
    if (!n.email.trim()) return;
    this.enCours.set(true);
    this.erreur.set('');
    const corps = cle === 'moi' ? n : { ...n, genre: cle };
    this.http.post(`${this.api}/`, corps).subscribe({
      next: () => { this.enCours.set(false); this.nouveaux[cle] = VIDE(); this.charger(); },
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  basculer(c: ContactActivation, champ: Abonnement): void {
    this.erreur.set('');
    this.http.patch(`${this.api}/${c.id}/`, { [champ]: !c[champ] }).subscribe({
      next: () => this.charger(),
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  retirer(c: ContactActivation): void {
    if (!confirm(`Ne plus prévenir ${c.email} ?`)) return;
    this.http.delete(`${this.api}/${c.id}/`).subscribe({
      next: () => this.charger(),
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  basculerCOD(ouvrir: boolean): void {
    const question = ouvrir
      ? 'Ouvrir le COD ? Les adresses « COD » reçoivent tout de suite la situation des communes en vigilance ou PCS activé, puis chaque activation.'
      : 'Fermer le COD ? Les adresses « COD » ne recevront plus les activations de PCS.';
    if (!confirm(question)) return;
    this.enCours.set(true);
    this.erreur.set('');
    this.http.post<EtatCOD & { prevenues: number }>(`${this.api}/cod/`, { ouvert: ouvrir }).subscribe({
      next: (r) => {
        this.enCours.set(false);
        this.info.set(ouvrir ? `COD ouvert. ${r.prevenues} adresse(s) COD ont reçu la situation des communes.` : 'COD fermé.');
        this.charger();
      },
      error: (e: HttpErrorResponse) => this.echec(e),
    });
  }

  private echec(e: HttpErrorResponse): void {
    this.enCours.set(false);
    this.erreur.set(e.error?.error ?? 'L\'action n\'a pas abouti. Réessayez dans un instant.');
  }
}
