import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { CoordinationAlertes } from '../../services/alertes-automatiques.service';

/** Vue d'ensemble d'une association nationale : les alertes, département par département (01/01/2027). */
@Component({
  selector: 'app-coordinations-alertes',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './coordinations-alertes.component.html',
  styleUrl: './coordinations-alertes.component.scss',
})
export class CoordinationsAlertesComponent {
  @Input({ required: true }) coordinations: CoordinationAlertes[] = [];
  @Input() enCours = false;
  @Output() ouvrir = new EventEmitter<string>();
  @Output() activer = new EventEmitter<{ equipes: string[]; active: boolean }>();

  recherche = '';
  filtre: 'toutes' | 'actives' | 'pretes' | 'vides' = 'toutes';

  get actives(): CoordinationAlertes[] { return this.coordinations.filter(c => c.active); }
  /** Coupées, avec quelqu'un à prévenir, et que l'on peut régler. */
  get pretes(): CoordinationAlertes[] { return this.coordinations.filter(c => !c.active && c.destinataires > 0 && c.peut_regler); }
  get vides(): CoordinationAlertes[] { return this.coordinations.filter(c => !c.destinataires); }
  /** Actives, mais plus personne dans la coordination : leurs alertes montent à l'échelon au-dessus. */
  get activesVides(): CoordinationAlertes[] { return this.actives.filter(c => !c.destinataires); }

  get affichees(): CoordinationAlertes[] {
    const liste = this.filtre === 'actives' ? this.actives : this.filtre === 'pretes' ? this.pretes
      : this.filtre === 'vides' ? this.vides : this.coordinations;
    const cherche = this.normaliser(this.recherche);
    return cherche ? liste.filter(c => this.normaliser(`${c.libelle} ${c.region}`).includes(cherche)) : liste;
  }

  private normaliser(texte: string): string {
    return texte.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  }

  basculer(c: CoordinationAlertes): void {
    if (c.active && !confirm(`Couper les alertes automatiques de ${c.libelle} ? Ses réglages seront gardés.`)) { return; }
    this.activer.emit({ equipes: [c.id], active: !c.active });
  }

  activerPretes(): void {
    const n = this.pretes.length;
    if (!n || !confirm(`Activer les alertes de ${n} département${n > 1 ? 's' : ''} avec les réglages du modèle national ?`)) { return; }
    this.activer.emit({ equipes: this.pretes.map(c => c.id), active: true });
  }
}
