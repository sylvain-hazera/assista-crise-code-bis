import { Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { EtoilesComponent } from '../commun';
import { Echange, PlatexcoService, messageErreur, telecharger } from '../platexco.service';

type Onglet = 'a_valider' | 'en_attente' | 'historique';

@Component({
  selector: 'px-echanges',
  imports: [FormsModule, RouterLink, DatePipe, EtoilesComponent],
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">{{ platexco.moi()?.collectivite?.nom }}</p>
          <h1>Échanges</h1>
          <p>Un échange compte une fois validé par un référent de chaque collectivité.
            @if (!platexco.moi()?.est_referent) { Vous n'êtes pas référent : vous déclarez, un référent valide. }</p>
        </div>
      </div>
      @if (declare) { <p class="message succes">Échange déclaré. Il attend maintenant la validation des référents.</p> }
      @if (erreur()) { <p class="message erreur" role="alert">{{ erreur() }}</p> }

      <div class="onglets" role="tablist">
        @for (o of onglets; track o.code) {
          <button type="button" role="tab" [attr.aria-selected]="onglet() === o.code" [class.actif]="onglet() === o.code"
                  (click)="onglet.set(o.code)">{{ o.libelle }} <span class="chiffres">{{ compte(o.code) }}</span></button>
        }
      </div>

      @if (!visibles().length) {
        <div class="vide">{{ vide() }}</div>
      } @else {
        <ul class="liste">
          @for (e of visibles(); track e.id) {
            <li class="carte echange" [class.urgent]="e.a_valider_par_nous">
              <div class="sens" [class]="e.sens ?? ''">{{ e.sens === 'FOURNI' ? 'Nous fournissons' : 'Nous recevons' }}</div>
              <div class="principal">
                <div class="haut">
                  <span class="type" [class]="e.type">{{ e.type_libelle }}</span>
                  <span class="etat" [class]="e.etat">{{ e.etat_libelle }}</span>
                  @if (e.crise_nom) { <span class="crise">Crise : {{ e.crise_nom }}</span> }
                </div>
                <h3>@if (e.annonce_id) { <a [routerLink]="['/annonces', e.annonce_id]">{{ e.titre }}</a> } @else { {{ e.titre }} }</h3>
                <p class="parties">{{ e.fournisseur.nom }} <span aria-hidden="true">→</span><span class="lecteur"> vers </span> {{ e.beneficiaire.nom }}</p>
                <p class="details chiffres">
                  @if (e.debut) { {{ e.fin && e.fin !== e.debut ? 'Du ' + (e.debut | date: 'd MMM') + ' au ' + (e.fin | date: 'd MMM y') : 'Le ' + (e.debut | date: 'd MMM y') }} · }
                  Proposé le {{ e.propose_le | date: 'd MMM y' }}
                </p>
                @if (e.contrepartie) { <p>En retour : {{ e.contrepartie }} ({{ e.etoiles_contrepartie }} ★)</p> }
                @if (e.message) { <p class="note">« {{ e.message }} »</p> }
                @if (e.motif) { <p class="note">Motif : {{ e.motif }}</p> }
                <ul class="validations">
                  <li [class.ok]="e.valide_fournisseur_le">{{ e.fournisseur.nom }} :
                    {{ e.valide_fournisseur_le ? 'validé le ' + (e.valide_fournisseur_le | date: 'd MMM') : 'en attente' }}</li>
                  <li [class.ok]="e.valide_beneficiaire_le">{{ e.beneficiaire.nom }} :
                    {{ e.valide_beneficiaire_le ? 'validé le ' + (e.valide_beneficiaire_le | date: 'd MMM') : 'en attente' }}</li>
                </ul>
              </div>
              <div class="cote">
                <px-etoiles [valeur]="e.etoiles" />
                <div class="actions">
                  @if (e.a_valider_par_nous && platexco.moi()?.est_referent) {
                    <button class="btn btn-primaire" type="button" (click)="valider(e)">Valider</button>
                    @if (refusEnCours() === e.id) {
                      <input [(ngModel)]="motif" name="motif" placeholder="Motif (facultatif)" aria-label="Motif du refus">
                      <button class="btn" type="button" (click)="refuser(e)">Confirmer le refus</button>
                    } @else {
                      <button class="btn" type="button" (click)="refusEnCours.set(e.id)">Refuser</button>
                    }
                  }
                  @if (e.etat === 'PROPOSE' && e.nous_avons_valide) {
                    <button class="btn-lien" type="button" (click)="annuler(e)">Annuler la proposition</button>
                  }
                  <button class="btn" type="button" (click)="document(e)">{{ libelleDocument(e) }}</button>
                </div>
              </div>
            </li>
          }
        </ul>
      }
    </div>
  `,
  styles: [`
    .onglets { display: flex; gap: 4px; border-bottom: 2px solid var(--trait); flex-wrap: wrap; }
    .onglets button { background: none; border: 0; padding: 10px 14px; font: 600 1rem var(--corps); color: var(--texte-doux);
                      cursor: pointer; margin-bottom: -2px; border-bottom: 3px solid transparent; }
    .onglets button.actif { color: var(--texte); border-bottom-color: var(--orange); }
    .onglets span { margin-left: 4px; font-weight: 500; }
    .liste { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; }
    .echange { display: grid; grid-template-columns: 120px 1fr auto; gap: 18px; padding: 0; overflow: hidden; }
    .echange.urgent { border-color: var(--orange); }
    .sens { display: grid; place-items: center; text-align: center; padding: 12px; font: 700 .9rem/1.2 var(--affichage);
            text-transform: uppercase; letter-spacing: .06em; background: var(--surface-2); color: var(--texte-doux); }
    .sens.FOURNI { background: var(--anthracite); color: #fff; }
    .sens.RECU { background: var(--orange-pale); color: var(--orange-texte); }
    .principal { padding: 14px 0; display: grid; gap: 4px; min-width: 0; }
    .principal p { margin: 0; }
    .principal h3 a { color: inherit; }
    .haut { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .parties { font-weight: 500; }
    .lecteur { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
    .details, .note { color: var(--texte-doux); font-size: .9rem; }
    .validations { list-style: none; padding: 0; margin: 6px 0 0; display: flex; gap: 6px 16px; flex-wrap: wrap; font-size: .85rem;
                   color: var(--attente); }
    .validations li::before { content: '○ '; }
    .validations li.ok { color: var(--vert); }
    .validations li.ok::before { content: '● '; }
    .cote { padding: 14px 16px 14px 0; display: grid; gap: 12px; justify-items: end; align-content: space-between; }
    .actions { display: flex; flex-direction: column; gap: 8px; align-items: stretch; min-width: 180px; }
    @media (max-width: 760px) {
      .echange { grid-template-columns: 1fr; gap: 0; }
      .sens { place-items: start; padding: 8px 14px; }
      .principal { padding: 12px 14px 0; }
      .cote { justify-items: start; padding: 12px 14px 14px; }
    }
  `],
})
export class EchangesComponent {
  readonly platexco = inject(PlatexcoService);
  readonly declare = !!inject(ActivatedRoute).snapshot.queryParamMap.get('declare');
  readonly tous = signal<Echange[]>([]);
  readonly erreur = signal('');
  readonly onglet = signal<Onglet>('a_valider');
  readonly refusEnCours = signal<string | null>(null);
  motif = '';
  readonly onglets: { code: Onglet; libelle: string }[] = [
    { code: 'a_valider', libelle: 'À valider par nous' },
    { code: 'en_attente', libelle: 'En attente de l\'autre collectivité' },
    { code: 'historique', libelle: 'Historique' },
  ];
  readonly visibles = computed(() => this.tous().filter(e => this.dans(e, this.onglet())));

  constructor() { this.charger(); }

  private dans(e: Echange, onglet: Onglet): boolean {
    if (onglet === 'a_valider') return e.a_valider_par_nous;
    if (onglet === 'en_attente') return e.etat === 'PROPOSE' && !e.a_valider_par_nous;
    return e.etat !== 'PROPOSE';
  }

  compte(onglet: Onglet): number { return this.tous().filter(e => this.dans(e, onglet)).length; }

  vide(): string {
    return {
      a_valider: 'Rien à valider pour le moment.',
      en_attente: 'Aucun échange en attente de l\'autre collectivité.',
      historique: 'Aucun échange terminé pour l\'instant.',
    }[this.onglet()];
  }

  charger(): void {
    this.platexco.echanges().subscribe({
      next: l => {
        this.tous.set(l);
        if (!l.some(e => e.a_valider_par_nous) && this.onglet() === 'a_valider' && l.length) {
          this.onglet.set(l.some(e => e.etat === 'PROPOSE') ? 'en_attente' : 'historique');
        }
      },
      error: e => this.erreur.set(messageErreur(e)),
    });
  }

  private apres(): void {
    this.refusEnCours.set(null);
    this.motif = '';
    this.charger();
    this.platexco.chargerMoi().subscribe();
  }

  valider(e: Echange): void {
    this.platexco.valider(e.id).subscribe({ next: () => this.apres(), error: err => this.erreur.set(messageErreur(err)) });
  }

  refuser(e: Echange): void {
    this.platexco.refuser(e.id, this.motif).subscribe({ next: () => this.apres(), error: err => this.erreur.set(messageErreur(err)) });
  }

  annuler(e: Echange): void {
    this.platexco.annuler(e.id).subscribe({ next: () => this.apres(), error: err => this.erreur.set(messageErreur(err)) });
  }

  libelleDocument(e: Echange): string {
    if (e.type === 'DON') return 'Bon de remise (PDF)';
    return e.nature === 'SERVICE' ? 'Convention de mise à disposition' : 'Convention de prêt (PDF)';
  }

  document(e: Echange): void {
    this.platexco.document(e.id).subscribe({
      next: blob => telecharger(blob, `platexco-${e.titre.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40)}.pdf`),
      error: err => this.erreur.set(messageErreur(err, 'Le document ne se génère pas.')),
    });
  }
}
