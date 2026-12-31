import { Component, EventEmitter, Input, OnInit, Output, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';

import { Catalogue, CatalogueAValiderService, EntreeAValider } from '../../../../services/catalogue-a-valider.service';
import { messageErreurServeur } from '../../../utils/message-erreur';

/** Les entrées ajoutées pendant une crise (31/12/2026) : l'administrateur garde chacune pour tous,
 * la fond dans une entrée existante, ou la retire. Rien ne s'affiche s'il n'y a rien à trier. */
@Component({
  selector: 'app-catalogue-a-valider',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './catalogue-a-valider.component.html',
  styleUrl: './catalogue-a-valider.component.scss',
})
export class CatalogueAValiderComponent implements OnInit {
  private service = inject(CatalogueAValiderService);

  @Input({ required: true }) catalogue!: Catalogue;
  /** Les entrées du catalogue, où fondre un doublon. */
  @Input() entrees: { id: string; nom: string; a_valider?: boolean }[] = [];
  @Output() change = new EventEmitter<void>();

  attente: EntreeAValider[] = [];
  cible: Record<string, string> = {};
  enCours = '';
  erreur = '';

  ngOnInit(): void { this.charger(); }

  charger(): void {
    this.service.liste(this.catalogue).subscribe({
      next: liste => this.attente = liste,
      error: err => this.erreur = messageErreurServeur(err, 'Les ajouts à valider ne se chargent pas.'),
    });
  }

  get cibles(): { id: string; nom: string }[] { return this.entrees.filter(e => !e.a_valider); }

  garder(e: EntreeAValider): void { this.trancher(e, this.service.garder(this.catalogue, e.id)); }

  fusionner(e: EntreeAValider): void {
    const vers = this.cibles.find(c => c.id === this.cible[e.id]);
    if (!vers || !confirm(`Remplacer partout « ${e.nom} » par « ${vers.nom} » ? Cette opération ne s'annule pas.`)) return;
    this.trancher(e, this.service.fusionner(this.catalogue, e.id, vers.id));
  }

  retirer(e: EntreeAValider): void {
    if (!confirm(e.usages ? `« ${e.nom} » est utilisée ${e.usages} fois : elle sera désactivée, sans rien effacer. Continuer ?`
                          : `Supprimer « ${e.nom} » ?`)) return;
    this.trancher(e, this.service.retirer(this.catalogue, e.id));
  }

  private trancher(e: EntreeAValider, geste: Observable<unknown>): void {
    this.enCours = e.id;
    this.erreur = '';
    geste.subscribe({
      next: () => { this.enCours = ''; this.attente = this.attente.filter(x => x.id !== e.id); this.change.emit(); },
      error: err => { this.enCours = ''; this.erreur = messageErreurServeur(err, `« ${e.nom} » n'a pas pu être traitée.`); },
    });
  }
}
