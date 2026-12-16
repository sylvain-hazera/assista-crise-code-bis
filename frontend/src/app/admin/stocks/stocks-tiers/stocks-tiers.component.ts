import { CommonModule } from '@angular/common';
import { Component, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { StockService } from '../../../services/stock.service';
import { LABELS_TYPE_TIERS, TiersStock } from '../../../shared/models/stock.model';

/**
 * Fournisseurs et partenaires : ceux avec qui l'association échange du matériel (fournisseurs,
 * donateurs, emprunteurs, prêteurs).
 *
 * Ils se créent au fil des commandes et des prêts ; cette liste sert à les corriger et à mettre
 * de côté ceux qui ne servent plus. On ne les supprime pas : une commande ou un prêt passé les
 * cite, et l'historique doit continuer à dire avec qui.
 */
@Component({
  selector: 'app-stocks-tiers',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './stocks-tiers.component.html',
  styleUrl: '../stocks.component.scss',
})
export class StocksTiersComponent implements OnInit {
  readonly typesTiers = LABELS_TYPE_TIERS;

  tiers: TiersStock[] = [];
  /** Masqués par défaut : la liste sert d'abord à ceux qu'on utilise encore. */
  voirInactifs = false;
  /** La fiche ouverte, nouvelle (sans id) ou en correction. */
  fiche: Partial<TiersStock> | null = null;
  envoi = false;
  erreur = '';
  message = '';

  constructor(private stocks: StockService) {}

  ngOnInit(): void { this.charger(); }

  charger(): void {
    this.stocks.tiers().subscribe({
      next: (t) => this.tiers = [...t].sort((a, b) => a.nom.localeCompare(b.nom, 'fr')),
      error: (e) => this.erreur = this.lire(e, 'La liste n’a pas pu être lue.'),
    });
  }

  get affiches(): TiersStock[] { return this.voirInactifs ? this.tiers : this.tiers.filter(t => t.actif); }
  get inactifs(): number { return this.tiers.filter(t => !t.actif).length; }

  nouveau(): void {
    this.message = ''; this.erreur = '';
    this.fiche = { type: 'PROFESSIONNEL', nom: '', contact: '', telephone: '', email: '', adresse: '', siret: '', notes: '',
                   est_fournisseur: true, actif: true };
  }

  modifier(t: TiersStock): void {
    this.message = ''; this.erreur = '';
    this.fiche = { ...t };
  }

  enregistrer(): void {
    const f = this.fiche;
    if (!f || !f.nom?.trim() || this.envoi) return;
    this.envoi = true;
    const corps: Partial<TiersStock> = {
      id: f.id, type: f.type, nom: f.nom.trim(), contact: f.contact ?? '', telephone: f.telephone ?? '', email: f.email ?? '',
      adresse: f.adresse ?? '', siret: f.siret ?? '', notes: f.notes ?? '', est_fournisseur: !!f.est_fournisseur, actif: f.actif !== false,
    };
    if (!corps.id) delete corps.id;
    this.stocks.enregistrerTiers(corps).subscribe({
      next: (enregistre) => {
        const reste = this.tiers.filter(t => t.id !== enregistre.id);
        this.tiers = [...reste, enregistre].sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
        this.message = f.id ? `${enregistre.nom} : fiche mise à jour.` : `${enregistre.nom} ajouté.`;
        this.erreur = '';
        this.fiche = null;
        this.envoi = false;
      },
      error: (e) => { this.envoi = false; this.erreur = this.lire(e, 'La fiche n’a pas pu être enregistrée.'); },
    });
  }

  private lire(e: any, defaut: string): string {
    const corps = e?.error;
    if (!corps || typeof corps !== 'object') return defaut;
    if (typeof corps.detail === 'string') return corps.detail;
    const premier = Object.values(corps)[0];
    return Array.isArray(premier) ? String(premier[0]) : (typeof premier === 'string' ? premier : defaut);
  }
}
