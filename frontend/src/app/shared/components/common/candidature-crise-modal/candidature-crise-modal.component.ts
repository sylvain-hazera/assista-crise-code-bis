import { Component, EventEmitter, Input, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { CrisisService } from '../../../../services/crisis.service';
import { ImplicationService } from '../../../../services/implication.service';
import { BesoinService } from '../../../../services/besoin.service';
import { TeamService } from '../../../../services/team.service';
import { AideRenfort, CriseACandidater, MaterielEngage } from '../../../models/crisis.model';
import { Besoin } from '../../../models/besoin.model';

/** Ce que la fenêtre annonce quand la candidature est partie. */
export interface CandidatureEnvoyee {
  crise: CriseACandidater;
  /** La commune a choisi de dessiner sa zone : l'appelant l'emmène sur la fiche de la crise. */
  zoneADessiner: boolean;
}

/**
 * Candidater sur une crise, depuis n'importe où en France (17/11/2026).
 *
 * Deux situations que l'ancien formulaire confondait :
 *
 * - **la crise touche mon territoire** — l'institution devient « impliquée », et sa commune
 *   entre dans la zone : en entier, ou par une zone qu'elle dessine ;
 * - **mon institution peut aider** — elle n'est pas sinistrée, elle vient en renfort, et dit
 *   avec quoi : ouvrir un centre d'accueil, tenir un point de regroupement des moyens, mettre
 *   du personnel à disposition… La zone de la crise ne bouge pas, et chaque commune d'accueil
 *   donne son accord.
 *
 * Le catalogue des aides vient du serveur : c'est lui qui les valide.
 *
 * 15/12/2026 : une association ne se dit plus « touchée » (c'était une implication validée
 * d'office). Elle propose son aide en disant sur quels besoins (thèmes, obligatoires : c'est ce
 * qui oriente les demandes vers elle), avec quelles équipes et quel matériel. Chaque mairie
 * accepte ensuite chez elle, en réglant les thèmes et le secteur.
 */
@Component({
  selector: 'app-candidature-crise-modal',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './candidature-crise-modal.component.html',
  styleUrl: './candidature-crise-modal.component.scss',
})
export class CandidatureCriseModalComponent implements OnInit {
  @Input({ required: true }) crise!: CriseACandidater;
  @Input({ required: true }) institution!: { id: string; nom: string; publique?: boolean };
  @Input() aides: AideRenfort[] = [];

  @Output() envoyee = new EventEmitter<CandidatureEnvoyee>();
  @Output() fermee = new EventEmitter<void>();

  situation: 'touchee' | 'aide' | null = null;
  territoire: 'entier' | 'dessine' = 'entier';
  aidesCochees = new Set<string>();
  /** Thèmes (familles de besoins) sur lesquels l'institution reçoit les demandes. */
  themes: Besoin[] = [];
  themesCoches = new Set<string>();
  equipes: { id: string; name: string }[] = [];
  equipesCochees = new Set<string>();
  materiel: MaterielEngage[] = [];
  message = '';
  enregistrement = false;
  errorMessage = '';

  constructor(private crisisService: CrisisService, private implicationService: ImplicationService,
              private besoinService: BesoinService, private teamService: TeamService) {}

  ngOnInit(): void {
    this.besoinService.getAll().subscribe({
      next: besoins => this.themes = besoins.filter(b => !b.parent && b.actif !== false)
        .sort((a, b) => a.nom.localeCompare(b.nom)),
      error: () => this.themes = [],
    });
    this.teamService.getAll().subscribe({
      next: equipes => this.equipes = equipes
        .filter(e => e.institution === this.institution.id || e.institution_delegataire === this.institution.id)
        .map(e => ({ id: e.id!, name: e.name })),
      error: () => this.equipes = [],
    });
  }

  /** On ne se redéclare pas : chaque situation n'est proposée que si elle n'est pas acquise.
   * Une association n'est jamais « touchée » : elle propose son aide. */
  get peutSeDireTouchee(): boolean { return this.institution.publique !== false && !this.crise.situation.impliquee; }

  basculer(ensemble: Set<string>, id: string): void {
    if (ensemble.has(id)) ensemble.delete(id); else ensemble.add(id);
  }

  ajouterMateriel(): void {
    this.materiel = [...this.materiel, { designation: '', quantite: 1, unite: '' }];
  }

  retirerMateriel(index: number): void {
    this.materiel = this.materiel.filter((_, i) => i !== index);
  }
  get peutProposerSonAide(): boolean { return !this.crise.situation.acteur; }

  basculerAide(code: string): void {
    if (this.aidesCochees.has(code)) this.aidesCochees.delete(code);
    else this.aidesCochees.add(code);
  }

  get peutEnvoyer(): boolean {
    if (this.enregistrement || !this.situation) return false;
    if (this.situation === 'touchee') return true;
    // Une association dit sur quels besoins elle intervient : c'est ce qui oriente les demandes.
    if (this.institution.publique === false) return this.themesCoches.size > 0;
    // Proposer son aide sans dire laquelle n'aide personne à décider.
    return this.aidesCochees.size > 0 || this.themesCoches.size > 0;
  }

  envoyer(): void {
    if (!this.peutEnvoyer) return;
    this.enregistrement = true;
    this.errorMessage = '';
    const message = this.message.trim() || undefined;

    const envoi = this.situation === 'touchee'
      ? this.implicationService.create({
          crise: this.crise.id, institution: this.institution.id, type_implication: 'IMPLIQUE',
          commentaire: message, territoire_partiel: this.territoire === 'dessine',
        })
      : this.crisisService.proposerAide(
          this.crise.id, Array.from(this.themesCoches), message, Array.from(this.aidesCochees),
          Array.from(this.equipesCochees),
          this.materiel.filter(m => m.designation.trim()).map(m => ({ ...m, designation: m.designation.trim() })));

    envoi.subscribe({
      next: () => {
        this.enregistrement = false;
        this.envoyee.emit({
          crise: this.crise,
          zoneADessiner: this.situation === 'touchee' && this.territoire === 'dessine',
        });
      },
      error: (err) => {
        this.enregistrement = false;
        this.errorMessage = err?.error?.error || err?.error?.detail
          || "La candidature n'a pas pu être enregistrée.";
      },
    });
  }
}
