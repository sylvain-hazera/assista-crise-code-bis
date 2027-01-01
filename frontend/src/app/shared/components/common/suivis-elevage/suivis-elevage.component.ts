import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ConduiteAnimaux, ElevageService, LotAnimaux, SuiviAnimaux, messageErreurElevage } from '../../../../services/elevage.service';

/**
 * Suivi des élevages d'une crise (31/12/2026), partagé par l'administration et le pilotage : pour
 * chaque élevage, la décision (nourrir, évacuer, surveiller), le prochain geste et le dossier
 * partagé avec l'éleveur. Le pressé en tête ; règles dans core/suivi_elevage.py.
 */
@Component({
  selector: 'app-suivis-elevage',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './suivis-elevage.component.html',
  styleUrl: './suivis-elevage.component.scss',
})
export class SuivisElevageComponent implements OnChanges {
  private readonly service = inject(ElevageService);

  @Input() crise: string | null = null;
  /** Les lots de la crise : ceux qui n'ont pas de suivi peuvent en recevoir un. */
  @Input() lots: LotAnimaux[] = [];
  /** Incrémenté par la page quand elle relit la crise. */
  @Input() version = 0;
  /** Sans formulaire de voyage dans la page (pilotage), les boutons correspondants disparaissent. */
  @Input() avecFormulaires = true;
  @Output() geste = new EventEmitter<{ lot: string; code: string }>();
  @Output() change = new EventEmitter<void>();

  suivis: SuiviAnimaux[] = [];
  enCours: string | null = null;
  erreur: string | null = null;
  chargement = false;
  /** Le suivi dont on prend la décision, et ce qu'on y saisit. */
  ouvert: string | null = null;
  choix: ConduiteAnimaux | null = null;
  note = '';
  aCloreId: string | null = null;
  lotAOuvrir = '';

  readonly conduites: { code: ConduiteAnimaux; libelle: string; icone: string; effet: string }[] = [
    { code: 'NOURRIR', libelle: 'Nourrir sur place', icone: 'grass', effet: "Une équipe de ravitaillement est demandée et l'éleveur est prévenu. Rappel si rien n'est livré en 24 h." },
    { code: 'EVACUER', libelle: 'Évacuer', icone: 'local_shipping', effet: "L'éleveur reçoit l'ordre d'évacuation. Si sa fiche dit qu'il a besoin d'aide, le transport est demandé." },
    { code: 'SURVEILLER', libelle: 'Surveiller', icone: 'visibility', effet: "Les animaux restent où ils sont. L'éleveur est prévenu et signale tout changement." },
  ];

  ngOnChanges(c: SimpleChanges): void { if (c['crise'] || c['version']) this.charger(); }

  charger(): void {
    const crise = this.crise;
    if (!crise) { this.suivis = []; return; }
    this.chargement = !this.suivis.length;
    this.service.suivis(crise).subscribe({
      next: s => { if (crise === this.crise) { this.suivis = s; this.chargement = false; this.erreur = null; } },
      error: e => { if (crise === this.crise) { this.suivis = []; this.chargement = false; this.erreur = messageErreurElevage(e); } },
    });
  }

  get aDecider(): number { return this.suivis.filter(s => s.conduite === 'A_DECIDER').length; }
  get lotsSansSuivi(): LotAnimaux[] {
    const suivis = new Set(this.suivis.map(s => s.lot));
    return this.lots.filter(l => !suivis.has(l.id));
  }
  effet(s: SuiviAnimaux): string {
    if (s.lot_resume.au_domicile && this.choix) {
      return { NOURRIR: "Une équipe est demandée pour passer nourrir l'animal chez lui. Rappel si personne n'est passé en 24 h.",
               EVACUER: "Une équipe est demandée pour aller le chercher. Les consignes d'accès sont dans son dossier.",
               SURVEILLER: "L'animal reste où il est. Son propriétaire est prévenu." }[this.choix as string] ?? '';
    }
    return this.conduites.find(c => c.code === this.choix)?.effet ?? '';
  }
  libelleConduite(c: { code: ConduiteAnimaux; libelle: string }, s: SuiviAnimaux): string {
    if (!s.lot_resume.au_domicile) return c.libelle;
    return ({ NOURRIR: 'Passer le nourrir', EVACUER: 'Aller le chercher' } as Record<string, string>)[c.code] ?? c.libelle;
  }

  ouvrirDecision(s: SuiviAnimaux): void {
    this.ouvert = this.ouvert === s.id ? null : s.id;
    this.aCloreId = null;
    this.choix = s.conduite === 'A_DECIDER' ? null : s.conduite;
    this.note = '';
    this.erreur = null;
  }

  decider(s: SuiviAnimaux): void {
    if (!this.choix) return;
    this.agir(s.id, this.service.decider(s.id, this.choix, this.note.trim()));
  }

  ravitaille(s: SuiviAnimaux): void { this.agir(s.id, this.service.ravitaillementFait(s.id)); }

  demanderCloture(s: SuiviAnimaux): void {
    this.aCloreId = this.aCloreId === s.id ? null : s.id;
    this.ouvert = null;
    this.note = '';
  }

  clore(s: SuiviAnimaux): void { this.agir(s.id, this.service.cloreSuivi(s.id, this.note.trim())); }

  ouvrirSuivi(): void {
    if (!this.lotAOuvrir || !this.crise) return;
    this.agir('nouveau', this.service.ouvrirSuivi(this.lotAOuvrir, this.crise));
  }

  private agir(cle: string, appel: ReturnType<ElevageService['decider']>): void {
    this.enCours = cle;
    this.erreur = null;
    appel.subscribe({
      next: () => {
        this.enCours = this.ouvert = this.aCloreId = null;
        this.note = this.lotAOuvrir = '';
        this.charger();
        this.change.emit();
      },
      error: e => { this.enCours = null; this.erreur = messageErreurElevage(e); },
    });
  }
}
