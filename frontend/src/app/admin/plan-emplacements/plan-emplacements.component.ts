import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';

import { environment } from '../../../environments/environment';
import { AuthService } from '../../auth/services/auth.service';

/** Un canal de la structure qu'on peut ajouter au plan (repris de sa passerelle, personnalisé). */
interface CanalDisponible { id: string; nom: string; ouvert: boolean; }
interface Supplementaire { libelle: string; emplacement: number | null; canal: string; }
interface PlanProtocole {
  protocole: 'MESHTASTIC' | 'MESHCORE';
  emplacement_max: number;
  emplacements: Record<string, number>;
  supplementaires: Supplementaire[];
  canaux_disponibles: CanalDisponible[];
}

const ROLES = [
  { code: 'annonces', libelle: 'Alertes crises (Fr_EMCOM / #ac-crises)' },
  { code: 'crise', libelle: 'Crise en cours' },
  { code: 'equipe', libelle: 'Mon équipe' },
  { code: 'commune', libelle: 'Ma commune' },
];

/**
 * Plan d'emplacements des radios des membres (03/12/2026, décision de Sylvain : « les
 * emplacements doivent être au choix et en lien avec la passerelle, on doit pouvoir mapper sur
 * des canaux personnalisés »). L'application des intervenants et la tablette de pilotage
 * l'appliquent en préparant la radio ; la fiche équipe dit qui est à jour.
 */
@Component({
  selector: 'app-plan-emplacements',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="page">
      <header class="entete">
        <h1>Canaux des radios des membres</h1>
        <p class="page-hint">
          Où chaque radio des membres range les canaux d'urgence. Laissez vide pour garder l'emplacement
          proposé par l'application. Vous pouvez aussi ajouter les canaux de votre structure (un canal repris de
          votre passerelle, un canal ADRASEC…) : chaque radio les reçoit au numéro choisi.
        </p>
      </header>

      @if (!institutionId) {
        <p class="erreur" role="alert">Votre compte n'est rattaché à aucune structure.</p>
      } @else if (chargement()) {
        <p class="page-hint">Chargement…</p>
      } @else {
        @for (p of plans(); track p.protocole) {
          <section class="bloc" [attr.aria-label]="'Plan ' + libelleProtocole(p)">
            <h2>{{ libelleProtocole(p) }}</h2>
            <table class="plan">
              <thead><tr><th scope="col">Canal</th><th scope="col">Emplacement</th><th scope="col"></th></tr></thead>
              <tbody>
                @for (r of roles; track r.code) {
                  <tr>
                    <td>{{ r.libelle }}</td>
                    <td>
                      <input type="number" min="1" [max]="p.emplacement_max" inputmode="numeric"
                             [placeholder]="'défaut ' + defaut(p, r.code)"
                             [attr.aria-label]="'Emplacement : ' + r.libelle"
                             [ngModel]="p.emplacements[r.code] ?? null"
                             (ngModelChange)="changerRole(p, r.code, $event)">
                    </td>
                    <td></td>
                  </tr>
                }
                @for (s of p.supplementaires; track $index) {
                  <tr>
                    <td>
                      <select [(ngModel)]="s.canal" [attr.aria-label]="'Canal de la structure'">
                        @for (c of p.canaux_disponibles; track c.id) {
                          <option [value]="c.id">{{ c.nom }}{{ c.ouvert ? ' (ouvert)' : '' }}</option>
                        }
                      </select>
                      <input class="libelle" type="text" maxlength="40" [(ngModel)]="s.libelle" placeholder="Libellé (facultatif)"
                             aria-label="Libellé du canal">
                    </td>
                    <td>
                      <input type="number" min="1" [max]="p.emplacement_max" inputmode="numeric" [(ngModel)]="s.emplacement"
                             aria-label="Emplacement du canal de la structure">
                    </td>
                    <td><button type="button" class="btn-secondary sm" (click)="retirer(p, $index)">Retirer</button></td>
                  </tr>
                }
              </tbody>
            </table>
            <div class="actions">
              @if (p.canaux_disponibles.length) {
                <button type="button" class="btn-secondary" (click)="ajouter(p)">Ajouter un canal de la structure</button>
              } @else {
                <span class="page-hint">Aucun canal propre à votre structure pour l'instant (reprenez-en un depuis la passerelle).</span>
              }
              <button type="button" class="btn-primary" [disabled]="enregistrement() === p.protocole" (click)="enregistrer(p)">
                {{ enregistrement() === p.protocole ? 'Enregistrement…' : 'Enregistrer' }}
              </button>
            </div>
            @if (messages()[p.protocole]; as m) {
              <p [class.erreur]="m.erreur" [class.ok]="!m.erreur" role="status">{{ m.texte }}</p>
            }
          </section>
        }
        <p class="page-hint">
          Les canaux d'équipe et de crise n'occupent aucun emplacement sur la radio de votre passerelle : elle
          les lit et y écrit sans les installer. Le ménage de ses emplacements se fait depuis
          « Companions MeshCore », bouton « Emplacements ».
        </p>
      }
    </div>
  `,
  styles: [`
    .page { display: grid; gap: 1rem; max-width: 60rem; }
    .entete h1 { margin: 0 0 .3rem; text-wrap: balance; }
    .page-hint { color: var(--ac-text-muted, #6b7280); font-size: .9rem; margin: 0; max-width: 68ch; }
    .bloc { padding: 1rem; border: 1px solid var(--ac-border, #e5e7eb); border-radius: 8px; background: var(--ac-surface, #fff); }
    .bloc h2 { margin: 0 0 .6rem; font-size: 1.1rem; }
    .plan { width: 100%; border-collapse: collapse; }
    .plan th, .plan td { text-align: left; padding: .35rem .4rem; border-bottom: 1px solid var(--ac-border, #e5e7eb); vertical-align: middle; }
    .plan input[type=number] { width: 7rem; font-variant-numeric: tabular-nums; }
    .plan select { max-width: 16rem; }
    .plan .libelle { margin-left: .4rem; width: 12rem; }
    .actions { display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; justify-content: space-between; margin-top: .7rem; }
    .erreur { color: var(--ac-red-text, #b42318); }
    .ok { color: var(--ac-green-text, #1b6e3a); }
  `],
})
export class PlanEmplacementsComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);

  readonly roles = ROLES;
  // ?institution= : le bureau d'une association ouvre le plan de la sienne (16/12/2026), même
  // quand son compte est rattaché ailleurs ; le serveur vérifie qu'il en est au bureau.
  readonly institutionId = new URLSearchParams(location.search).get('institution')
    ?? this.auth.getCurrentUser()?.institution_id ?? null;
  readonly plans = signal<PlanProtocole[]>([]);
  readonly chargement = signal(true);
  readonly enregistrement = signal<string | null>(null);
  readonly messages = signal<Record<string, { texte: string; erreur: boolean }>>({});

  private get url(): string {
    return `${environment.apiUrl}/institutions/${this.institutionId}/plan-emplacements/`;
  }

  ngOnInit(): void {
    if (!this.institutionId) { this.chargement.set(false); return; }
    this.http.get<{ meshtastic: PlanProtocole; meshcore: PlanProtocole }>(this.url).subscribe({
      next: (d) => { this.plans.set([d.meshtastic, d.meshcore]); this.chargement.set(false); },
      error: (e: HttpErrorResponse) => {
        this.chargement.set(false);
        this.noter('MESHTASTIC', e.error?.detail || 'Plan illisible.', true);
      },
    });
  }

  libelleProtocole(p: PlanProtocole): string {
    return p.protocole === 'MESHCORE' ? 'MeshCore' : 'Meshtastic';
  }

  /** Les emplacements que l'application propose sans plan (domaine/PlanUrgence.kt). */
  defaut(p: PlanProtocole, role: string): number {
    const meshtastic: Record<string, number> = { annonces: 4, crise: 5, equipe: 6, commune: 7 };
    const meshcore: Record<string, number> = { annonces: 36, crise: 37, equipe: 38, commune: 39 };
    return (p.protocole === 'MESHCORE' ? meshcore : meshtastic)[role];
  }

  changerRole(p: PlanProtocole, role: string, valeur: number | null): void {
    if (valeur === null || valeur === undefined || (valeur as unknown) === '') delete p.emplacements[role];
    else p.emplacements[role] = Number(valeur);
  }

  ajouter(p: PlanProtocole): void {
    p.supplementaires.push({ libelle: '', emplacement: null, canal: p.canaux_disponibles[0].id });
  }

  retirer(p: PlanProtocole, i: number): void {
    p.supplementaires.splice(i, 1);
  }

  enregistrer(p: PlanProtocole): void {
    this.enregistrement.set(p.protocole);
    this.http.put<PlanProtocole>(this.url, {
      protocole: p.protocole, emplacements: p.emplacements, supplementaires: p.supplementaires,
    }).subscribe({
      next: (maj) => {
        this.enregistrement.set(null);
        this.plans.set(this.plans().map(x => x.protocole === maj.protocole ? maj : x));
        this.noter(p.protocole, 'Plan enregistré : les radios des membres seront réalignées à leur prochaine préparation.', false);
      },
      error: (e: HttpErrorResponse) => {
        this.enregistrement.set(null);
        this.noter(p.protocole, e.error?.detail || 'Plan refusé.', true);
      },
    });
  }

  private noter(protocole: string, texte: string, erreur: boolean): void {
    this.messages.set({ ...this.messages(), [protocole]: { texte, erreur } });
  }
}
