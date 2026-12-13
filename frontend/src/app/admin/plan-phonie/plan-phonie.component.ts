import { Component, OnInit, inject } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { PhonieService, PlanPhonie, SaisiePhonie, UnitePhonie } from '../../services/phonie.service';
import { TeamService } from '../../services/team.service';

/** Une ligne du tableau : la cellule (id null) ou une équipe. */
interface Ligne {
  id: string | null;
  nom: string;
  indicatif: string;
  peutModifier: boolean;
  unite: UnitePhonie;
  pmr: number | null;
  code: number;
  cb: number | null;
  modulation: string;
}

/**
 * Plan de canaux phonie (13/12/2026) : quel canal de talkie PMR446 et de CB pour la cellule et
 * chaque équipe. La plateforme ne transmet rien en phonie : elle attribue, signale les conflits
 * et imprime la fiche à coller sur les postes. Voir backend core/phonie.py.
 */
@Component({
  selector: 'app-plan-phonie',
  standalone: true,
  imports: [FormsModule, RouterLink, DatePipe],
  templateUrl: './plan-phonie.component.html',
  styleUrl: './plan-phonie.component.scss',
})
export class PlanPhonieComponent implements OnInit {
  private readonly service = inject(PhonieService);
  private readonly teams = inject(TeamService);

  plan: PlanPhonie | null = null;
  lignes: Ligne[] = [];
  institution = '';
  chargement = true;
  occupe = false;
  erreur = '';
  message = '';
  readonly maintenant = new Date();

  ngOnInit(): void {
    this.charger();
  }

  charger(institution?: string): void {
    this.chargement = true;
    this.erreur = '';
    this.service.plan(institution).subscribe({
      next: p => this.recevoir(p),
      error: e => { this.chargement = false; this.erreur = this.texteErreur(e, 'Plan de canaux indisponible.'); },
    });
  }

  changerInstitution(): void {
    this.message = '';
    this.charger(this.institution);
  }

  proposer(): void {
    if (!this.plan || this.occupe) return;
    this.occupe = true;
    this.message = '';
    this.service.proposer(this.plan.institution.id).subscribe({
      next: p => { this.recevoir(p); this.occupe = false; this.message = 'Canaux proposés pour la cellule et les équipes qui n’en avaient pas.'; },
      error: e => { this.occupe = false; this.erreur = this.texteErreur(e, 'La proposition a échoué.'); },
    });
  }

  enregistrer(l: Ligne): void {
    if (!this.plan || this.occupe) return;
    const saisie: SaisiePhonie = {
      phonie_pmr446_canal: l.pmr, phonie_pmr446_code: l.pmr == null ? 0 : l.code,
      phonie_cb_canal: l.cb, phonie_cb_modulation: l.modulation || 'FM',
    };
    this.occupe = true;
    this.erreur = '';
    this.message = '';
    const fin = () => { this.occupe = false; this.message = `${l.nom} : réglage enregistré.`; };
    if (l.id === null) {
      this.service.cellule(this.plan.institution.id, saisie).subscribe({
        next: p => { this.recevoir(p); fin(); },
        error: e => { this.occupe = false; this.erreur = this.texteErreur(e, 'Enregistrement refusé.'); },
      });
    } else {
      this.teams.patch(l.id, saisie).subscribe({
        next: () => { fin(); this.charger(this.plan?.institution.id); },
        error: e => { this.occupe = false; this.erreur = this.texteErreur(e, 'Enregistrement refusé.'); },
      });
    }
  }

  imprimer(): void {
    window.print();
  }

  frequencePmr(canal: number | null): string {
    const t = this.plan?.tables.pmr446.find(c => c.canal === canal);
    return t ? t.frequence_mhz.toFixed(5).replace('.', ',') + ' MHz' : '';
  }

  get nbErreurs(): number {
    return this.plan?.conflits.filter(c => c.gravite === 'erreur').length ?? 0;
  }

  get sansCanal(): number {
    return this.lignes.filter(l => l.unite.pmr446 === null && l.unite.cb === null).length;
  }

  private recevoir(p: PlanPhonie): void {
    this.plan = p;
    this.institution = p.institution.id;
    this.chargement = false;
    const ligne = (id: string | null, nom: string, indicatif: string, peut: boolean, u: UnitePhonie): Ligne => ({
      id, nom, indicatif, peutModifier: peut, unite: u,
      pmr: u.pmr446?.canal ?? null, code: u.pmr446?.code ?? 0,
      cb: u.cb?.canal ?? null, modulation: u.cb?.modulation ?? 'FM',
    });
    this.lignes = [
      ligne(null, 'Cellule de crise', '', p.peut_modifier, p.cellule),
      ...p.equipes.map(e => ligne(e.id, e.nom, e.indicatif, e.peut_modifier, e)),
    ];
  }

  private texteErreur(e: { error?: { phonie?: string[]; detail?: string } }, defaut: string): string {
    return e?.error?.phonie?.[0] ?? e?.error?.detail ?? defaut;
  }
}
