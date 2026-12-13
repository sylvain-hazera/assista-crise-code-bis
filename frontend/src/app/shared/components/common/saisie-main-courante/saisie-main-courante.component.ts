import { Component, EventEmitter, Input, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { CategorieMainCourante, ImportanceMainCourante, NouvelleEntree } from '../../../models/journal-collectivite.model';

/**
 * Saisie d'une entrée de main courante (29/11/2026), commune au pilotage, à la page Cellule de
 * crise et à la vue Ma collectivité. Le guide PCS 2024 (annexe 8) demande pour chaque
 * information au minimum son heure et son origine ; l'instruction de gestion de crise du
 * ministère de la Justice (annexe 4) une catégorie (décision, action, information) et une
 * priorité. L'heure et le numéro sont posés par le serveur.
 */
@Component({
  selector: 'app-saisie-main-courante',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './saisie-main-courante.component.html',
  styleUrl: './saisie-main-courante.component.scss',
})
export class SaisieMainCouranteComponent {
  @Input() enCours = false;
  @Input() desactive = false;
  @Input() placeholder = 'Information reçue, décision, action…';
  @Output() envoyer = new EventEmitter<NouvelleEntree>();

  contenu = '';
  categorie: CategorieMainCourante = 'INFORMATION';
  importance: ImportanceMainCourante = 'NORMALE';
  origine = '';

  /** Proposées à la saisie de l'origine ; « Phonie » = talkie PMR446 ou CB (plan de canaux phonie). */
  readonly originesFrequentes = ['Phonie PMR446 – équipe ', 'Phonie CB – équipe ', 'Téléphone', 'Radio LoRa', 'Sur place'];

  readonly categories: { valeur: CategorieMainCourante; libelle: string }[] = [
    { valeur: 'INFORMATION', libelle: 'Information' },
    { valeur: 'DECISION', libelle: 'Décision' },
    { valeur: 'ACTION', libelle: 'Action' },
  ];
  readonly importances: { valeur: ImportanceMainCourante; libelle: string }[] = [
    { valeur: 'NORMALE', libelle: 'Normale' },
    { valeur: 'IMPORTANTE', libelle: 'Importante' },
    { valeur: 'CRITIQUE', libelle: 'Critique' },
  ];

  valider(): void {
    const contenu = this.contenu.trim();
    if (!contenu || this.enCours || this.desactive) return;
    this.envoyer.emit({ contenu, categorie: this.categorie, importance: this.importance, origine: this.origine.trim() });
  }

  /** Appelé par le parent une fois l'entrée enregistrée : on garde l'origine, souvent la même. */
  vider(): void {
    this.contenu = '';
    this.categorie = 'INFORMATION';
    this.importance = 'NORMALE';
  }
}
