import { Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Compte, PlatexcoService, Recap, Reseau, messageErreur, telecharger, trimestreCourant } from '../platexco.service';

@Component({
  selector: 'px-recaps',
  imports: [FormsModule, DatePipe],
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">{{ platexco.moi()?.collectivite?.nom }}</p>
          <h1>Récapitulatifs</h1>
          <p>Ce que votre collectivité a fourni et ce dont elle a bénéficié, sur l'année civile. Pas de solde ni de classement :
            les prêts circulent d'une collectivité à l'autre.</p>
        </div>
        <button class="btn btn-sombre" type="button" (click)="pdf()" [disabled]="!recap()">Télécharger en PDF</button>
      </div>

      <div class="periodes carte">
        <div class="champ annee">
          <label for="annee">Année</label>
          <select id="annee" name="annee" [ngModel]="annee()" (ngModelChange)="annee.set(+$event); charger()">
            @for (a of annees; track a) { <option [ngValue]="a">{{ a }}</option> }
          </select>
        </div>
        <div class="choix" role="radiogroup" aria-label="Période">
          @for (p of periodes; track p.code) {
            <button type="button" role="radio" [attr.aria-checked]="periode() === p.code" [class.actif]="periode() === p.code"
                    [class.synthese]="p.synthese" (click)="periode.set(p.code); charger()">{{ p.libelle }}</button>
          }
        </div>
      </div>

      @if (erreur()) { <p class="message erreur">{{ erreur() }}</p> }

      @if (recap(); as r) {
        <p class="etiquette chiffres">{{ r.libelle }} · du {{ r.debut | date: 'd MMMM' }} au {{ r.fin | date: 'd MMMM y' }}</p>
        <div class="comptes">
          @for (bloc of blocs(); track bloc.titre) {
            <section class="carte compte" [class.de-crise]="bloc.crise">
              <h2>{{ bloc.titre }}</h2>
              <div class="deux-colonnes">
                <div><span class="etiquette">Nous avons fourni</span>
                  <b class="chiffre chiffres">{{ bloc.c.etoiles_fournies }}</b><small>étoiles</small></div>
                <div><span class="etiquette">Nous avons reçu</span>
                  <b class="chiffre chiffres">{{ bloc.c.etoiles_recues }}</b><small>étoiles</small></div>
              </div>
              <dl class="chiffres">
                <div><dt>Échanges validés</dt><dd>{{ bloc.c.echanges }}</dd></div>
                <div><dt>Prêts · échanges · dons</dt><dd>{{ bloc.c.par_type.PRET }} · {{ bloc.c.par_type.ECHANGE }} · {{ bloc.c.par_type.DON }}</dd></div>
                <div><dt>Collectivités partenaires</dt><dd>{{ bloc.c.partenaires }}</dd></div>
              </dl>
            </section>
          }
        </div>

        @if (r.trimestres) {
          <section class="carte">
            <h2>Trimestre par trimestre</h2>
            <div class="trimestres">
              @for (t of r.trimestres; track t.periode) {
                <div class="trimestre">
                  <span class="etiquette">{{ t.libelle }}</span>
                  <div class="barres" [attr.aria-label]="t.quotidien.etoiles_fournies + ' étoiles fournies, ' + t.quotidien.etoiles_recues + ' reçues'">
                    <div class="barre fournie" [style.height.%]="hauteur(t.quotidien.etoiles_fournies)"><span>{{ t.quotidien.etoiles_fournies }}</span></div>
                    <div class="barre recue" [style.height.%]="hauteur(t.quotidien.etoiles_recues)"><span>{{ t.quotidien.etoiles_recues }}</span></div>
                  </div>
                  <small class="chiffres">{{ t.quotidien.echanges }} échange{{ t.quotidien.echanges > 1 ? 's' : '' }}
                    @if (t.crise.echanges) { · {{ t.crise.echanges }} en crise }</small>
                </div>
              }
            </div>
            <p class="legende"><span class="pastille fournie"></span> fournies <span class="pastille recue"></span> reçues (quotidien)</p>
          </section>
        }

        <section class="carte">
          <h2>Détail</h2>
          @if (!r.detail.length) {
            <p class="vide">Aucun échange validé sur la période.</p>
          } @else {
            <div class="tableau">
              <table>
                <thead><tr><th>Date</th><th>Objet</th><th>Sens</th><th>Partenaire</th><th class="n">Étoiles</th></tr></thead>
                <tbody>
                  @for (d of r.detail; track d.id) {
                    <tr>
                      <td class="chiffres">{{ d.date | date: 'dd/MM' }}</td>
                      <td>{{ d.titre }} <span class="type" [class]="d.type">{{ d.type === 'PRET' ? 'Prêt' : d.type === 'DON' ? 'Don' : 'Échange' }}</span>
                        @if (d.crise) { <span class="crise">{{ d.crise }}</span> }</td>
                      <td>{{ d.sens === 'FOURNI' ? 'Fourni' : 'Reçu' }}</td>
                      <td>{{ d.partenaire }}</td>
                      <td class="n chiffres">{{ d.etoiles }}@if (d.etoiles_contrepartie) { <small> / {{ d.etoiles_contrepartie }} en retour</small> }</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
        </section>
      }

      @if (reseau(); as n) {
        @if (n.departement) {
          <section class="carte reseau">
            <div>
              <p class="etiquette">Réseau du département {{ n.departement }}</p>
              <h2>Ce qui circule entre collectivités</h2>
              <p class="aide">Les volumes du département sur la même période. Aucune collectivité n'y est nommée ni classée.</p>
            </div>
            <dl class="chiffres">
              <div><dt>Échanges</dt><dd>{{ n.quotidien?.echanges }}</dd></div>
              <div><dt>Étoiles en circulation</dt><dd>{{ n.quotidien?.etoiles }}</dd></div>
              <div><dt>Collectivités actives</dt><dd>{{ n.collectivites_actives }}</dd></div>
              <div><dt>Entraide de crise</dt><dd>{{ n.crise?.echanges }}</dd></div>
            </dl>
            @if (n.categories?.length) {
              <ul class="categories">
                @for (c of n.categories; track c.categorie) { <li>{{ c.libelle }} <b class="chiffres">{{ c.echanges }}</b></li> }
              </ul>
            }
          </section>
        }
      }
    </div>
  `,
  styles: [`
    .periodes { display: flex; gap: 20px; align-items: end; flex-wrap: wrap; padding: 14px 20px; }
    .annee { width: 120px; }
    .choix { display: flex; gap: 6px; flex-wrap: wrap; }
    .choix button { padding: 8px 14px; border: 1px solid var(--trait); border-radius: var(--rayon); background: var(--surface);
                    color: var(--texte); font: 600 .95rem var(--corps); cursor: pointer; }
    .choix button.synthese { border-style: dashed; }
    .choix button.actif { background: var(--anthracite); color: #fff; border-color: var(--anthracite); border-style: solid; }
    .comptes { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .compte { display: grid; gap: 14px; border-top: 6px solid var(--orange); }
    .compte.de-crise { border-top-color: var(--rouge); }
    .deux-colonnes { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .deux-colonnes > div { display: grid; gap: 2px; }
    .chiffre { font: 700 2.8rem/1 var(--affichage); }
    small { color: var(--texte-doux); }
    dl { margin: 0; display: grid; gap: 6px; }
    dl div { display: flex; justify-content: space-between; gap: 12px; border-top: 1px solid var(--trait); padding-top: 6px; }
    dt { color: var(--texte-doux); }
    dd { margin: 0; font-weight: 600; }
    .trimestres { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 16px; margin-top: 12px; }
    .trimestre { display: grid; gap: 6px; justify-items: center; }
    .barres { height: 140px; width: 100%; display: flex; align-items: flex-end; justify-content: center; gap: 6px;
              border-bottom: 1px solid var(--trait); }
    .barre { width: 30px; min-height: 2px; border-radius: 3px 3px 0 0; position: relative; }
    .barre span { position: absolute; top: -20px; left: 0; right: 0; text-align: center; font-size: .8rem; font-weight: 600; }
    .fournie { background: var(--neutre-fort); }
    .recue { background: var(--orange); }
    .legende { display: flex; gap: 8px; align-items: center; color: var(--texte-doux); font-size: .88rem; margin: 12px 0 0; }
    .pastille { width: 12px; height: 12px; border-radius: 2px; display: inline-block; }
    .tableau { overflow-x: auto; margin-top: 10px; }
    table { width: 100%; border-collapse: collapse; font-size: .95rem; }
    th { text-align: left; font: 600 .78rem var(--affichage); text-transform: uppercase; letter-spacing: .06em;
         color: var(--texte-doux); padding: 8px; border-bottom: 2px solid var(--trait); }
    td { padding: 10px 8px; border-bottom: 1px solid var(--trait); vertical-align: top; }
    td .type, td .crise { margin-left: 6px; }
    .n { text-align: right; }
    .reseau { display: grid; grid-template-columns: 1.2fr 1fr; gap: 12px 32px; }
    .reseau .aide { color: var(--texte-doux); margin: 6px 0 0; }
    .categories { grid-column: 1 / -1; list-style: none; padding: 0; margin: 0; display: flex; gap: 8px; flex-wrap: wrap; }
    .categories li { padding: 4px 10px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--trait); font-size: .9rem; }
    @media (max-width: 760px) { .comptes, .reseau { grid-template-columns: 1fr; } }
  `],
})
export class RecapsComponent {
  readonly platexco = inject(PlatexcoService);
  readonly annee = signal(trimestreCourant()[0]);
  readonly periode = signal(trimestreCourant()[1]);
  readonly recap = signal<Recap | null>(null);
  readonly reseau = signal<Reseau | null>(null);
  readonly erreur = signal('');
  readonly annees = Array.from({ length: 4 }, (_, i) => trimestreCourant()[0] - i);
  readonly periodes = [
    { code: 'T1', libelle: '1er trim.' }, { code: 'T2', libelle: '2e trim.' }, { code: 'T3', libelle: '3e trim.' },
    { code: 'T4', libelle: '4e trim.' }, { code: 'S1', libelle: '1er semestre', synthese: true },
    { code: 'S2', libelle: '2e semestre', synthese: true }, { code: 'A', libelle: 'Année', synthese: true },
  ];
  readonly blocs = computed<{ titre: string; c: Compte; crise: boolean }[]>(() => {
    const r = this.recap();
    return r ? [{ titre: 'Quotidien', c: r.quotidien, crise: false }, { titre: 'Entraide de crise', c: r.crise, crise: true }] : [];
  });
  private max = computed(() => Math.max(1, ...(this.recap()?.trimestres ?? [])
    .flatMap(t => [t.quotidien.etoiles_fournies, t.quotidien.etoiles_recues])));

  constructor() { this.charger(); }

  hauteur(n: number): number { return (n / this.max()) * 88; }

  charger(): void {
    this.erreur.set('');
    this.platexco.recap(this.annee(), this.periode()).subscribe({
      next: r => this.recap.set(r), error: e => this.erreur.set(messageErreur(e)),
    });
    this.platexco.reseau(this.annee(), this.periode()).subscribe({ next: n => this.reseau.set(n), error: () => this.reseau.set(null) });
  }

  pdf(): void {
    this.platexco.recapPdf(this.annee(), this.periode()).subscribe({
      next: b => telecharger(b, `platexco-${this.annee()}-${this.periode()}.pdf`),
      error: e => this.erreur.set(messageErreur(e, 'Le PDF ne se génère pas.')),
    });
  }
}
