import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { catchError, concatMap, from, map, of, toArray } from 'rxjs';

import { AuthService } from '../../auth/services/auth.service';
import { ContactInstitutionService } from '../../services/contact-institution.service';
import { UserService } from '../../services/user.service';
import { ContactInstitution } from '../../shared/models/institution.model';
import { messageErreurServeur } from '../../shared/utils/message-erreur';

const ADRESSE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
/** Au-delà, l'import d'un fichier convient mieux. */
const MAX_ADRESSES = 50;

interface Envoi { email: string; ok: boolean; message: string; }

/** Le personnel de l'institution : inviter ses collègues par leur adresse, et voir qui a activé son
 * compte (31/12/2026). L'invitation n'existait que dans Institutions › fiche › Contacts, derrière
 * une recherche parmi les comptes déjà créés : inutilisable pour qui vient de s'inscrire. */
@Component({
  selector: 'app-personnel',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './personnel.component.html',
  styleUrl: './personnel.component.scss',
})
export class PersonnelComponent implements OnInit {
  private contacts = inject(ContactInstitutionService);
  private users = inject(UserService);
  private auth = inject(AuthService);
  private route = inject(ActivatedRoute);

  institutionId = '';
  institutionNom = '';
  bienvenue = false;

  personnes: ContactInstitution[] = [];
  chargement = true;
  erreur = '';
  message = '';

  adresses = '';
  fonction = '';
  envoiEnCours = false;
  envois: Envoi[] = [];
  relances = new Set<string>();

  ngOnInit(): void {
    const moi = this.auth.getCurrentUser();
    this.institutionId = moi?.institution_id || '';
    this.institutionNom = moi?.institution_nom || '';
    this.bienvenue = this.route.snapshot.queryParamMap.has('bienvenue');
    this.charger();
  }

  charger(): void {
    if (!this.institutionId) { this.chargement = false; return; }
    this.contacts.getForInstitution(this.institutionId).subscribe({
      next: liste => {
        // Les comptes en attente d'abord : ce sont eux qui demandent un geste.
        this.personnes = liste.filter(p => p.actif !== false).sort((a, b) =>
          Number(!!a.compte_active) - Number(!!b.compte_active)
          || (a.utilisateur_nom || '').localeCompare(b.utilisateur_nom || '', 'fr'));
        this.chargement = false;
      },
      error: err => {
        this.erreur = messageErreurServeur(err, 'Impossible de charger le personnel.');
        this.chargement = false;
      },
    });
  }

  get enAttente(): number { return this.personnes.filter(p => !p.compte_active).length; }
  get enFormation(): boolean { return this.auth.getEnvironment() === 'DEMO'; }

  /** Une adresse par ligne, ou séparées par une virgule, un point-virgule ou un espace. */
  get listeAdresses(): string[] {
    return [...new Set(this.adresses.split(/[\s,;]+/).map(a => a.trim().toLowerCase()).filter(Boolean))];
  }
  get adressesInvalides(): string[] { return this.listeAdresses.filter(a => !ADRESSE.test(a)); }
  get tropDAdresses(): boolean { return this.listeAdresses.length > MAX_ADRESSES; }
  get peutInviter(): boolean {
    return !this.envoiEnCours && this.listeAdresses.length > 0 && !this.adressesInvalides.length && !this.tropDAdresses;
  }

  inviter(): void {
    if (!this.peutInviter) return;
    this.envoiEnCours = true;
    this.envois = [];
    this.message = this.erreur = '';
    // L'une après l'autre : un refus n'arrête pas les suivantes, et chacune a son résultat.
    from(this.listeAdresses).pipe(
      concatMap(email => this.contacts.inviter(this.institutionId, email, undefined, this.fonction.trim()).pipe(
        map((): Envoi => ({ email, ok: true, message: 'Invitation envoyée' })),
        catchError(err => of<Envoi>({ email, ok: false, message: messageErreurServeur(err, "L'invitation n'est pas partie.") })),
      )),
      toArray(),
    ).subscribe(envois => {
      this.envois = envois;
      // Ne restent dans le champ que les adresses à reprendre.
      this.adresses = envois.filter(e => !e.ok).map(e => e.email).join('\n');
      this.envoiEnCours = false;
      this.charger();
    });
  }

  relancer(p: ContactInstitution): void {
    this.relances.add(p.utilisateur);
    this.message = this.erreur = '';
    this.users.renvoyerActivation(p.utilisateur).subscribe({
      next: () => this.message = `Nouveau lien envoyé à ${p.utilisateur_email}.`,
      error: err => {
        this.relances.delete(p.utilisateur);
        this.erreur = messageErreurServeur(err, "Le lien n'a pas pu être renvoyé.");
      },
    });
  }
}
