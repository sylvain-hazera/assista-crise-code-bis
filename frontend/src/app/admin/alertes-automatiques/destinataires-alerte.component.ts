import { Component, Input, OnChanges, SimpleChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import {
  AlertesAutomatiquesService, DestinataireAlerte, DestinataireSaisi, GenreDestinataire, TableauDestinataires, TitulaireAlerte,
} from '../../services/alertes-automatiques.service';

const titulaireVide = (): TitulaireAlerte => ({ utilisateur: null, nom: '', courriel: '', telephone: '', debut: null, fin: null });

/** « Qui est prévenu » (01/01/2027) : le tableau des personnes et des rôles d'une structure (ou
 * d'une coordination départementale), avec les alertes, le niveau et les moyens de chacun.
 * Tableau vide : tous les comptes de la structure, ou les cadres d'une association. */
@Component({
  selector: 'app-destinataires-alerte',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './destinataires-alerte.component.html',
  styleUrl: './destinataires-alerte.component.scss',
})
export class DestinatairesAlerteComponent implements OnChanges {
  private service = inject(AlertesAutomatiquesService);

  @Input({ required: true }) institution!: string;
  @Input() equipe: string | null = null;
  /** Nombre d'alertes actives : quand il change, les alertes sans destinataire sont relues. */
  @Input() actives = 0;

  tableau: TableauDestinataires | null = null;
  saisie: DestinataireSaisi | null = null;
  aRetirer: string | null = null;
  enCours = false;
  erreur: string | null = null;
  message: string | null = null;
  /** Lecture refusée (403) : ce tableau porte des téléphones, seuls les responsables le voient. */
  reserve = false;
  private lecture = 0;

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['institution'] || changements['equipe']) {
      this.tableau = this.saisie = this.aRetirer = this.erreur = this.message = null;
      this.enCours = this.reserve = false;
    } else if (this.enCours) { return; }   // l'enregistrement en cours rendra le tableau à jour
    this.charger();
  }

  private charger(): void {
    const lecture = ++this.lecture;
    this.service.destinataires(this.institution, this.equipe).subscribe({
      next: (t) => { if (lecture === this.lecture) { this.tableau = t; } },
      error: (e) => {
        if (lecture !== this.lecture) { return; }
        this.reserve = e?.status === 403;
        if (!this.reserve) { this.erreur = 'La liste des personnes prévenues ne se charge pas. Rechargez la page.'; }
      },
    });
  }

  get familles(): { nom: string; phenomenes: TableauDestinataires['phenomenes'] }[] {
    const familles: { nom: string; phenomenes: TableauDestinataires['phenomenes'] }[] = [];
    for (const p of this.tableau?.phenomenes ?? []) {
      let famille = familles.find(f => f.nom === p.famille);
      if (!famille) { familles.push(famille = { nom: p.famille, phenomenes: [] }); }
      famille.phenomenes.push(p);
    }
    return familles;
  }

  get parDefaut(): string {
    return this.tableau?.association ? 'les cadres de l’association' : 'tous les comptes de la structure';
  }

  get astreinteDejaLa(): boolean { return !!this.tableau?.lignes.some(l => l.genre === 'ASTREINTE'); }

  libelle(code: string): string { return this.tableau?.phenomenes.find(p => p.code === code)?.libelle ?? code; }

  get aRattraper(): string { return (this.tableau?.a_rattraper ?? []).map(c => this.libelle(c)).join(', '); }

  titre(l: DestinataireAlerte): string {
    if (l.genre === 'PERSONNE') { return l.titulaires[0]?.nom ?? ''; }
    return l.libelle || 'Personne d’astreinte';
  }

  moyens(l: DestinataireAlerte): string {
    return [l.application && 'application', l.email && 'courriel', l.sms && 'SMS'].filter(Boolean).join(', ');
  }

  alertesDe(l: DestinataireAlerte): string {
    return l.toutes ? 'Toutes les alertes' : l.phenomenes.map(c => this.libelle(c)).join(', ');
  }

  nomsDuJour(l: DestinataireAlerte): string { return l.aujourd_hui.map(p => p.nom).join(', '); }

  injoignable(p: DestinataireAlerte['aujourd_hui'][number]): boolean { return !p.application && !p.email && !p.sms; }

  ajouter(genre: GenreDestinataire): void {
    this.message = this.erreur = this.aRetirer = null;
    this.saisie = {
      genre, libelle: genre === 'ASTREINTE' ? 'Élu d’astreinte' : '', toutes: true, phenomenes: [], exceptionnel_seulement: false,
      application: true, email: true, sms: false, titulaires: genre === 'ASTREINTE' ? [] : [titulaireVide()],
    };
  }

  modifier(l: DestinataireAlerte): void {
    this.message = this.erreur = this.aRetirer = null;
    const { id, genre, libelle, toutes, phenomenes, exceptionnel_seulement, application, email, sms } = l;
    this.saisie = { id, genre, libelle, toutes, phenomenes: [...phenomenes], exceptionnel_seulement, application, email, sms,
                    titulaires: l.titulaires.map(t => ({ ...t })) };
  }

  ajouterTitulaire(): void { this.saisie?.titulaires.push(titulaireVide()); }
  retirerTitulaire(i: number): void { this.saisie?.titulaires.splice(i, 1); }

  /** « Seulement celles que je choisis » part des alertes actives : on retire, plutôt que tout cocher. */
  choisirToutes(toutes: boolean): void {
    if (!this.saisie) { return; }
    this.saisie.toutes = toutes;
    if (!toutes && !this.saisie.phenomenes.length) {
      this.saisie.phenomenes = (this.tableau?.phenomenes ?? []).filter(p => p.active).map(p => p.code);
    }
  }

  cocher(codes: string[], oui: boolean): void {
    if (!this.saisie) { return; }
    const choisis = new Set(this.saisie.phenomenes);
    codes.forEach(c => oui ? choisis.add(c) : choisis.delete(c));
    this.saisie.phenomenes = [...choisis];
  }

  codes(famille: { phenomenes: { code: string }[] }): string[] { return famille.phenomenes.map(p => p.code); }
  tousCoches(codes: string[]): boolean { return codes.every(c => this.saisie?.phenomenes.includes(c)); }

  enregistrer(): void {
    if (!this.saisie || this.enCours) { return; }
    const titulaires = this.saisie.titulaires.map(t => ({
      ...t, utilisateur: t.utilisateur || null, debut: t.debut || null, fin: t.fin || null }));
    this.ecrire(this.service.enregistrerDestinataire(this.institution, this.equipe, { ...this.saisie, titulaires }), 'Enregistré.');
  }

  retirer(l: DestinataireAlerte): void {
    if (this.enCours) { return; }
    this.ecrire(this.service.retirerDestinataire(this.institution, this.equipe, l.id), `« ${this.titre(l)} » est retiré de la liste.`);
  }

  private ecrire(requete: ReturnType<AlertesAutomatiquesService['destinataires']>, message: string): void {
    this.enCours = true;
    this.erreur = this.message = null;
    const lecture = ++this.lecture;
    requete.subscribe({
      next: (t) => {
        if (lecture !== this.lecture) { return; }
        this.tableau = t;
        this.saisie = this.aRetirer = null;
        this.message = message;
        this.enCours = false;
      },
      error: (e) => {
        if (lecture !== this.lecture) { return; }
        const premier = e?.status === 400 || e?.status === 403 || e?.status === 404 ? Object.values(e.error ?? {})[0] : null;
        this.erreur = String(Array.isArray(premier) ? premier[0] : premier ?? 'L’enregistrement a échoué. Réessayez.');
        this.enCours = false;
      },
    });
  }
}
