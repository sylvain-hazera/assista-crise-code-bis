import { Component, OnInit } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';

import {
  AccesLimiteService, ChoixOuverture, LigneMatriceAcces, MatriceAcces, OuvertureAcces,
} from '../../services/acces-limite.service';

/**
 * Accès limité (22/12/2026) : ce qu'une association non agréée, une entreprise ou une autre
 * structure peut faire, et les droits qu'on lui a ouverts — un domaine entier par
 * l'administrateur, un point précis par le responsable de la collectivité qui le tient.
 * Voir backend/core/acces_limite.py.
 */
@Component({
  selector: 'app-acces-limite',
  standalone: true,
  imports: [DatePipe, FormsModule],
  templateUrl: './acces-limite.component.html',
  styleUrl: './acces-limite.component.scss',
})
export class AccesLimiteComponent implements OnInit {
  donnees: MatriceAcces | null = null;
  ouvertures: OuvertureAcces[] = [];
  choix: ChoixOuverture = { structures: [], points: [] };
  chargement = true;
  erreur = '';
  message = '';
  envoi = false;

  formulaire = { institution: '', domaine: 'POINT', point: '', motif: '', date_fin: '' };

  constructor(private service: AccesLimiteService) {}

  ngOnInit(): void { this.charger(); }

  get peutOuvrir(): boolean {
    return !!this.donnees && (this.donnees.peut_ouvrir_un_domaine || this.donnees.peut_ouvrir_un_point);
  }

  /** Les domaines que ce compte peut ouvrir : tous ceux « sur accord » pour l'administrateur,
   *  le point précis pour le responsable d'une collectivité. */
  get domainesOuvrables(): LigneMatriceAcces[] {
    if (!this.donnees) return [];
    return this.donnees.matrice.filter(l => l.niveau === 'ACCORD'
      && (this.donnees!.peut_ouvrir_un_domaine || l.domaine === 'POINT'));
  }

  get maStructureEstLimitee(): boolean {
    return !!this.donnees && this.donnees.domaines_fermes.length > 0;
  }

  estFerme(ligne: LigneMatriceAcces): boolean {
    return !!this.donnees && this.donnees.domaines_fermes.includes(ligne.domaine);
  }

  charger(): void {
    this.chargement = true;
    this.erreur = '';
    this.service.matrice().subscribe({
      next: d => {
        this.donnees = d;
        this.chargement = false;
        this.chargerOuvertures();
        if (d.peut_ouvrir_un_domaine || d.peut_ouvrir_un_point) {
          this.service.choix().subscribe({ next: c => this.choix = c, error: () => {} });
        }
      },
      error: e => {
        this.erreur = e?.error?.detail || "Impossible de charger la matrice d'accès.";
        this.chargement = false;
      },
    });
  }

  private chargerOuvertures(): void {
    this.service.ouvertures().subscribe({ next: o => this.ouvertures = o, error: () => this.ouvertures = [] });
  }

  get formulaireComplet(): boolean {
    const f = this.formulaire;
    return !!f.institution && !!f.domaine && f.motif.trim().length >= 10 && (f.domaine !== 'POINT' || !!f.point);
  }

  ouvrir(): void {
    if (!this.formulaireComplet || this.envoi) return;
    this.envoi = true;
    this.erreur = '';
    this.message = '';
    const f = this.formulaire;
    this.service.ouvrir({
      institution: f.institution, domaine: f.domaine, point: f.domaine === 'POINT' ? f.point : null,
      motif: f.motif.trim(), date_fin: f.date_fin || null,
    }).subscribe({
      next: o => {
        this.envoi = false;
        this.message = `Accès ouvert à ${o.institution_nom}.`;
        this.formulaire = { institution: '', domaine: 'POINT', point: '', motif: '', date_fin: '' };
        this.chargerOuvertures();
      },
      error: e => {
        this.envoi = false;
        const corps = e?.error ?? {};
        this.erreur = corps.detail || Object.values(corps).flat().join(' ') || "L'accès n'a pas pu être ouvert.";
      },
    });
  }

  retirer(o: OuvertureAcces): void {
    if (this.envoi) return;
    this.envoi = true;
    this.erreur = '';
    this.service.retirer(o.id).subscribe({
      next: () => { this.envoi = false; this.message = `Accès retiré à ${o.institution_nom}.`; this.chargerOuvertures(); },
      error: e => { this.envoi = false; this.erreur = e?.error?.detail || "L'accès n'a pas pu être retiré."; },
    });
  }
}
