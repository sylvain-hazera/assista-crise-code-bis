import { Component, inject, input, signal, effect } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged, switchMap, of } from 'rxjs';
import { EtoilesComponent, PhotoDirective, PictoComponent } from '../commun';
import { Annonce, Collectivite, PlatexcoService, messageErreur } from '../platexco.service';

@Component({
  selector: 'px-annonce',
  imports: [FormsModule, RouterLink, DatePipe, EtoilesComponent, PhotoDirective, PictoComponent],
  template: `
    <div class="page">
      <a routerLink="/annonces" class="retour">← Toutes les annonces</a>
      @if (erreur()) { <p class="message erreur">{{ erreur() }}</p> }
      @if (annonce(); as a) {
        <div class="fiche">
          <div class="galerie">
            <div class="principale">
              @if (a.photos.length) { <img [pxPhoto]="a.photos[photo()].url" [alt]="a.titre"> }
              @else { <px-picto [categorie]="a.categorie" /> }
            </div>
            @if (a.photos.length > 1) {
              <div class="vignettes">
                @for (p of a.photos; track p.id; let i = $index) {
                  <button type="button" [class.actif]="i === photo()" (click)="photo.set(i)" [attr.aria-label]="'Photo ' + (i + 1)">
                    <img [pxPhoto]="p.url" alt="">
                  </button>
                }
              </div>
            }
          </div>

          <div class="infos">
            <div class="ligne-type">
              <span class="type" [class]="a.type">{{ a.type_libelle }}</span>
              <span class="etiquette">{{ a.categorie_libelle }} · {{ a.nature_libelle }}</span>
              @if (a.est_a_nous) { <span class="etat" [class]="a.etat">{{ libelleEtat(a.etat) }}</span> }
            </div>
            <h1>{{ a.titre }}</h1>
            <p class="ou">{{ a.institution.nom }}
              @if (!a.est_a_nous && a.distance_km !== null) { <span class="chiffres"> · à {{ a.distance_km }} km</span> }</p>
            <div class="valeur"><px-etoiles [valeur]="a.etoiles" /> <span class="chiffres">{{ a.etoiles }} / 5</span></div>
            @if (a.mobilisable_crise) {
              <p class="crise">Mobilisable en cas d'urgence, de crise ou de situation exceptionnelle</p>
            }
            @if (a.quantite) { <p><b>Quantité :</b> {{ a.quantite }}</p> }
            @if (a.lieu_stockage_nom) {
              <p><b>Rangé à :</b> {{ a.lieu_stockage_nom }}@if (a.lieu_stockage_adresse) {<span>, {{ a.lieu_stockage_adresse }}</span>}</p>
            }
            @if (a.description) { <p class="description">{{ a.description }}</p> }
            @if (a.type === 'ECHANGE' && a.contrepartie_souhaitee) {
              <p class="souhait"><b>En échange, elle aimerait :</b> {{ a.contrepartie_souhaitee }}</p>
            }

            <div class="bloc">
              <h3>Disponibilité</h3>
              @switch (a.disponibilite) {
                @case ('IMMEDIATE') { <p>Disponible tout de suite.</p> }
                @case ('DELAI') { <p>Disponible sous {{ a.delai_jours }} jour{{ (a.delai_jours ?? 0) > 1 ? 's' : '' }}.</p> }
                @case ('PLANNING') {
                  @if (a.creneaux.length) {
                    <ul class="creneaux">
                      @for (c of a.creneaux; track c.debut) {
                        <li class="chiffres">du {{ c.debut | date: 'EEE d MMM' }} au {{ c.fin | date: 'EEE d MMM y' }}</li>
                      }
                    </ul>
                  } @else { <p>Planning à demander.</p> }
                }
              }
            </div>

            <div class="bloc contact">
              <h3>Contact</h3>
              <p><b>{{ a.contact_nom || 'Accueil de la collectivité' }}</b>
                @if (a.contact_fonction) { <span>, {{ a.contact_fonction }}</span> }</p>
              @if (a.contact_telephone) { <p><a [href]="'tel:' + a.contact_telephone.replace(' ', '')">{{ a.contact_telephone }}</a></p> }
              @if (a.contact_email) { <p><a [href]="'mailto:' + a.contact_email + '?subject=Platexco : ' + a.titre">{{ a.contact_email }}</a></p> }
            </div>

            @if (a.est_a_nous) {
              <div class="actions">
                <a class="btn" [routerLink]="['/publier', a.id]">Modifier</a>
                @if (a.etat !== 'PUBLIEE') { <button class="btn btn-primaire" type="button" (click)="publier(a)">Publier</button> }
                @else { <button class="btn" type="button" (click)="retirer(a)">Retirer l'annonce</button> }
              </div>
            }
          </div>
        </div>

        @if (a.etat === 'PUBLIEE' && platexco.moi()?.peut_agir) {
          <form class="carte declaration" (ngSubmit)="declarer(a)">
            <div>
              <p class="etiquette">Une fois l'accord trouvé</p>
              <h2>{{ a.est_a_nous ? 'Déclarer un échange avec une collectivité' : 'Déclarer l\\'échange' }}</h2>
              <p class="aide">Après avoir pris contact. L'échange entre dans les récapitulatifs une fois validé par
                un référent de chaque collectivité.</p>
            </div>
            <div class="champs">
              @if (a.est_a_nous) {
                <div class="champ large">
                  <label for="beneficiaire">Collectivité qui reçoit</label>
                  <input id="beneficiaire" name="beneficiaire" autocomplete="off" placeholder="Nom de la mairie, de l'EPCI…"
                         [ngModel]="recherche" (ngModelChange)="chercher($event)">
                  @if (suggestions().length && !beneficiaire()) {
                    <ul class="suggestions">
                      @for (s of suggestions(); track s.id) {
                        <li><button type="button" (click)="choisir(s)">{{ s.nom }}
                          <small>{{ s.departement_code }}</small></button></li>
                      }
                    </ul>
                  }
                </div>
              }
              @if (a.type !== 'DON') {
                <div class="champ"><label for="debut">Du</label>
                  <input id="debut" name="debut" type="date" [(ngModel)]="debut"></div>
                <div class="champ"><label for="fin">Au</label>
                  <input id="fin" name="fin" type="date" [(ngModel)]="fin"></div>
              } @else {
                <div class="champ"><label for="debut">Date d'enlèvement</label>
                  <input id="debut" name="debut" type="date" [(ngModel)]="debut"></div>
              }
              <div class="champ">
                <label for="etoiles">Étoiles retenues</label>
                <select id="etoiles" name="etoiles" [(ngModel)]="etoiles">
                  @for (n of [1, 2, 3, 4, 5]; track n) { <option [ngValue]="n">{{ n }}</option> }
                </select>
                <small>Proposé : {{ a.etoiles }}. Ajustable d'un commun accord.</small>
              </div>
              @if (a.type === 'ECHANGE') {
                <div class="champ large"><label for="contrepartie">Ce qui est donné en retour</label>
                  <input id="contrepartie" name="contrepartie" [(ngModel)]="contrepartie" placeholder="Prêt de notre sono le 14 juillet"></div>
                <div class="champ"><label for="etoiles-retour">Étoiles du retour</label>
                  <select id="etoiles-retour" name="etoiles_retour" [(ngModel)]="etoilesRetour">
                    @for (n of [1, 2, 3, 4, 5]; track n) { <option [ngValue]="n">{{ n }}</option> }
                  </select></div>
              }
              <div class="champ large"><label for="message">Précisions</label>
                <textarea id="message" name="message" [(ngModel)]="message" rows="3"
                          placeholder="Enlèvement par nos services, retour le lundi…"></textarea></div>
            </div>
            @if (erreurDeclaration()) { <p class="message erreur">{{ erreurDeclaration() }}</p> }
            <div><button class="btn btn-primaire" type="submit" [disabled]="envoi()">Déclarer l'échange</button></div>
          </form>
        }
      }
    </div>
  `,
  styles: [`
    .crise { display: inline-block; margin: 0; padding: 6px 10px; border-radius: var(--rayon); background: var(--anthracite);
             color: #fff; font-weight: 600; font-size: .9rem; }
    .retour { font-weight: 600; text-decoration: none; }
    .fiche { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 32px; align-items: start; }
    .principale { aspect-ratio: 4 / 3; border-radius: var(--rayon); overflow: hidden; background: var(--surface-2);
                  border: 1px solid var(--trait); }
    .principale img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .vignettes { display: flex; gap: 8px; margin-top: 8px; overflow-x: auto; }
    .vignettes button { padding: 0; border: 2px solid transparent; border-radius: 4px; background: none; cursor: pointer;
                        width: 84px; height: 63px; flex: none; overflow: hidden; }
    .vignettes button.actif { border-color: var(--orange); }
    .vignettes img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .infos { display: grid; gap: 12px; }
    .infos p { margin: 0; }
    .ligne-type { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    .ou { color: var(--texte-doux); font-size: 1.05rem; }
    .valeur { display: flex; align-items: center; gap: 8px; --taille: 22px; font-weight: 600; }
    .description { white-space: pre-line; max-width: 65ch; }
    .souhait { padding: 10px 12px; background: var(--orange-pale); border-radius: var(--rayon); }
    .bloc { border-top: 1px solid var(--trait); padding-top: 12px; display: grid; gap: 4px; }
    .creneaux { margin: 0; padding-left: 18px; }
    .actions { display: flex; gap: 10px; flex-wrap: wrap; }
    .declaration { display: grid; gap: 18px; border-top: 6px solid var(--orange); }
    .declaration .aide { color: var(--texte-doux); margin: 4px 0 0; max-width: 70ch; }
    .champs { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 14px; align-items: start; }
    .champ.large { grid-column: 1 / -1; position: relative; }
    .suggestions { list-style: none; margin: 0; padding: 4px; position: absolute; top: 100%; left: 0; right: 0; z-index: 5;
                   background: var(--surface); border: 1px solid var(--trait); border-radius: var(--rayon); box-shadow: var(--ombre); }
    .suggestions button { width: 100%; text-align: left; padding: 8px 10px; background: none; border: 0; color: var(--texte);
                          font: inherit; cursor: pointer; display: flex; justify-content: space-between; }
    .suggestions button:hover { background: var(--orange-pale); }
    @media (max-width: 860px) { .fiche { grid-template-columns: 1fr; } }
  `],
})
export class AnnonceComponent {
  readonly id = input.required<string>();
  readonly platexco = inject(PlatexcoService);
  private router = inject(Router);
  readonly annonce = signal<Annonce | null>(null);
  readonly erreur = signal('');
  readonly photo = signal(0);
  readonly envoi = signal(false);
  readonly erreurDeclaration = signal('');
  readonly suggestions = signal<Collectivite[]>([]);
  readonly beneficiaire = signal<Collectivite | null>(null);
  recherche = '';
  debut = '';
  fin = '';
  etoiles = 1;
  contrepartie = '';
  etoilesRetour = 1;
  message = '';
  private saisie = new Subject<string>();

  constructor() {
    effect(() => {
      const id = this.id();
      this.platexco.annonce(id).subscribe({
        next: a => { this.annonce.set(a); this.etoiles = a.etoiles; this.photo.set(0); },
        error: e => this.erreur.set(messageErreur(e, "Cette annonce n'existe pas ou n'est plus proposée.")),
      });
    });
    this.saisie.pipe(debounceTime(250), distinctUntilChanged(),
      switchMap(q => q.length >= 2 ? this.platexco.collectivites(q) : of([])))
      .subscribe(r => this.suggestions.set(r.filter(c => c.id !== this.platexco.moi()?.collectivite?.id)));
  }

  libelleEtat(etat: string): string {
    return { BROUILLON: 'Brouillon', PUBLIEE: 'Publiée', RETIREE: 'Retirée' }[etat] ?? etat;
  }

  chercher(q: string): void {
    this.recherche = q;
    this.beneficiaire.set(null);
    this.saisie.next(q.trim());
  }

  choisir(c: Collectivite): void {
    this.beneficiaire.set(c);
    this.recherche = c.nom;
    this.suggestions.set([]);
  }

  publier(a: Annonce): void {
    this.platexco.publier(a.id).subscribe({ next: r => this.annonce.set(r), error: e => this.erreur.set(messageErreur(e)) });
  }

  retirer(a: Annonce): void {
    this.platexco.retirer(a.id).subscribe({ next: r => this.annonce.set(r), error: e => this.erreur.set(messageErreur(e)) });
  }

  declarer(a: Annonce): void {
    this.erreurDeclaration.set('');
    if (a.est_a_nous && !this.beneficiaire()) {
      this.erreurDeclaration.set('Choisissez la collectivité qui reçoit dans la liste.');
      return;
    }
    this.envoi.set(true);
    this.platexco.proposerEchange({
      annonce_id: a.id, beneficiaire_id: this.beneficiaire()?.id,
      debut: this.debut || null, fin: this.fin || null, etoiles: this.etoiles,
      contrepartie: this.contrepartie, etoiles_contrepartie: a.type === 'ECHANGE' ? this.etoilesRetour : 0,
      message: this.message,
    }).subscribe({
      next: () => {
        this.platexco.chargerMoi().subscribe();
        this.router.navigate(['/echanges'], { queryParams: { declare: 1 } });
      },
      error: e => { this.envoi.set(false); this.erreurDeclaration.set(messageErreur(e, "L'échange n'a pas été déclaré.")); },
    });
  }
}
