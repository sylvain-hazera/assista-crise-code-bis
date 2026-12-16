import { Component, EventEmitter, Input, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { ImplicationService, ZoneDelegable } from '../../../../services/implication.service';
import { ZoneService } from '../../../../services/zone.service';
import { ImplicationInstitution, ReglageEnvoye } from '../../../models/implication.model';

/**
 * Accepter une institution comme acteur d'une crise, **en choisissant la zone**.
 *
 * Demandé le 28/10/2026 : « quand on ajoute une AASC à une crise, pouvoir cocher quels droits
 * sur quelle zone ». La zone est le premier volet, et c'est celui qui est réellement appliqué
 * : les communes cochées deviennent `ImplicationInstitution.communes`, que la couche d'accès
 * honore partout (voir `zone_scoping.viewer_perimetre`).
 *
 * **La liste des communes vient du serveur et n'est jamais déduite ici.** Elle EST la règle
 * d'accès : « je ne donne pas les droits sur une commune sur laquelle je n'ai pas les droits ».
 * Un conseil départemental, dont le périmètre couvre la crise entière, voit donc toutes ses
 * communes et le raccourci « toute la crise » ; une commune ne voit qu'elle-même. Recalculer
 * cela dans le navigateur reviendrait à proposer de donner ce qu'on ne détient pas, et le
 * serveur refuserait — après avoir laissé croire le contraire.
 *
 * Cas limite assumé : quand une seule commune est accordable, on la coche d'emblée. Demander
 * de cocher l'unique case possible est une formalité vide, et en pleine crise chaque geste
 * compte.
 *
 * 15/12/2026, demande de Sylvain : la mairie règle aussi ce qu'elle accepte chez elle.
 * - **les thèmes** : elle peut en retirer, jamais en ajouter à la place de l'association.
 *   Un thème que l'association ajoute ensuite reste en attente jusqu'à son accord ;
 * - **le mode** : elle régule elle-même les dossiers (les équipes de l'association lui sont
 *   suggérées), ou elle confie la gestion du secteur à l'association, qui affecte alors
 *   elle-même les dossiers de ses thèmes. Elle voit tout et reprend la main quand elle veut ;
 * - **le secteur** : une de ses zones nommées, ou toute la commune.
 * Une association déjà acceptée chez elle ouvre la même fenêtre pour changer ces réglages.
 */
@Component({
  selector: 'app-zone-acceptation-modal',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './zone-acceptation-modal.component.html',
  styleUrl: './zone-acceptation-modal.component.scss',
})
export class ZoneAcceptationModalComponent implements OnInit {
  @Input({ required: true }) implication!: ImplicationInstitution;

  @Output() acceptee = new EventEmitter<void>();
  @Output() fermee = new EventEmitter<void>();

  zone: ZoneDelegable | null = null;
  chargement = true;
  enregistrement = false;
  errorMessage = '';

  /** Codes cochés. */
  selection = new Set<string>();
  /** « Toute la zone de la crise » : n'envoie aucune commune, ce que le serveur interprète
   * comme l'acceptation la plus large — et qui reste donc juste si la zone de la crise
   * s'étend après coup. */
  touteLaCrise = false;

  /** Thèmes acceptés (cochés), parmi ceux que l'association propose. */
  themesCoches = new Set<string>();
  mode: 'AFFECTATION' | 'GESTION' = 'AFFECTATION';
  secteur: string | null = null;
  secteurs: { id: string; nom: string }[] = [];

  constructor(private implicationService: ImplicationService, private zoneService: ZoneService) {}

  get themesProposes(): { id: string; nom: string }[] {
    return this.implication.themes_detail ?? [];
  }

  /** Les thèmes que l'association a ajoutés après mon accord, sur lesquels je n'ai pas répondu. */
  get themesEnAttente(): Set<string> {
    return new Set((this.implication.reglages ?? []).flatMap(r => r.themes_en_attente.map(t => t.id)));
  }

  basculerTheme(id: string): void {
    if (this.themesCoches.has(id)) this.themesCoches.delete(id); else this.themesCoches.add(id);
  }

  /** Déjà acceptée chez moi, sans changement de communes : seuls les réglages changent. */
  get reglageSeul(): boolean {
    const deja = this.zone?.deja_accordees ?? [];
    return deja.length > 0 && !this.touteLaCrise && this.retraits.length === 0
      && this.selection.size === deja.length && deja.every(c => this.selection.has(c));
  }

  private get reglage(): ReglageEnvoye {
    const reglage: ReglageEnvoye = { mode: this.mode, zone: this.secteur };
    if (this.themesProposes.length) reglage.themes = Array.from(this.themesCoches);
    return reglage;
  }

  ngOnInit(): void {
    // Réglages déjà posés chez moi (le premier suffit : une mairie règle ses communes ensemble).
    const existant = this.implication.reglages?.[0];
    const acceptes = new Set((existant?.themes ?? []).map(t => t.id));
    this.themesProposes.forEach(t => {
      if (!existant || acceptes.has(t.id)) this.themesCoches.add(t.id);
    });
    if (existant) {
      this.mode = existant.mode;
      this.secteur = existant.zone?.id ?? null;
    }
    this.zoneService.getAll().subscribe({
      next: zones => this.secteurs = zones.filter(z => z.actif !== false).map(z => ({ id: z.id!, nom: z.nom })),
      error: () => this.secteurs = [],
    });
    this.implicationService.zoneDelegable(this.implication.id).subscribe({
      next: (zone) => {
        this.zone = zone;
        zone.deja_accordees.forEach(c => this.selection.add(c));
        if (!zone.deja_accordees.length && zone.communes.length === 1) {
          this.selection.add(zone.communes[0].code);
        }
        this.chargement = false;
      },
      error: () => {
        this.errorMessage = "Impossible de déterminer ce que vous pouvez accorder.";
        this.chargement = false;
      },
    });
  }

  estCochee(code: string): boolean {
    return this.selection.has(code);
  }

  basculer(code: string): void {
    if (this.selection.has(code)) {
      this.selection.delete(code);
    } else {
      this.selection.add(code);
    }
    // Cocher une commune à la main sort du mode « toute la crise » : les deux diraient la
    // même chose aujourd'hui, mais pas demain si la crise s'étend.
    this.touteLaCrise = false;
  }

  basculerToutLeCrise(): void {
    this.touteLaCrise = !this.touteLaCrise;
    if (this.touteLaCrise) {
      this.selection.clear();
    }
  }

  /** Communes où l'appelant avait dit oui et qu'il vient de décocher : son accord s'y retire.
   * Une mairie reste maîtresse chez elle pendant toute la crise. */
  get retraits(): string[] {
    if (this.touteLaCrise) return [];
    return (this.zone?.deja_accordees ?? []).filter(c => !this.selection.has(c));
  }

  /** « acceptée », « refusée » ou rien : ce que l'appelant a déjà répondu pour cette commune. */
  reponseDeja(code: string): string {
    if (this.zone?.deja_accordees?.includes(code)) return 'acceptée';
    if (this.zone?.refusees?.includes(code)) return 'refusée';
    return '';
  }

  get peutValider(): boolean {
    if (this.enregistrement) return false;
    if ((this.touteLaCrise || this.selection.size > 0) && this.themesProposes.length && !this.themesCoches.size) {
      return false;   // accepter sans aucun thème : rien ne lui serait orienté
    }
    return this.touteLaCrise || this.selection.size > 0 || this.retraits.length > 0;
  }

  get resume(): string {
    if (this.touteLaCrise) return 'toute la zone de la crise';
    const n = this.selection.size;
    const retraits = this.retraits.length;
    const suffixe = retraits ? ` (accord retiré sur ${retraits})` : '';
    if (n === 0) return 'aucune commune' + suffixe;
    return (n === 1 ? '1 commune' : `${n} communes`) + suffixe;
  }

  accepter(): void {
    if (!this.peutValider) return;
    this.enregistrement = true;
    this.errorMessage = '';
    const communes = this.touteLaCrise ? undefined : Array.from(this.selection);
    const retraits = this.retraits;
    const envoi = this.reglageSeul
      ? this.implicationService.regler(this.implication.id, this.reglage)
      : retraits.length
        ? this.implicationService.decider(this.implication.id, communes ?? [], retraits, this.reglage)
        : this.implicationService.valider(this.implication.id, communes, this.reglage);
    envoi.subscribe({
      next: () => {
        this.enregistrement = false;
        this.acceptee.emit();
      },
      error: (err) => {
        this.enregistrement = false;
        this.errorMessage = err?.error?.detail || err?.error?.error
          || "L'acceptation n'a pas pu être enregistrée.";
      },
    });
  }
}
