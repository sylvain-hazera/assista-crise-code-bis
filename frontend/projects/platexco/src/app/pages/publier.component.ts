import { Component, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { Subject, catchError, concat, concatMap, debounceTime, distinctUntilChanged, from, last, of, switchMap, toArray } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ChoixEtoilesComponent, PhotoDirective } from '../commun';
import { AdresseSuggeree, Annonce, Creneau, LieuStockage, PlatexcoService, TypeAnnonce, messageErreur } from '../platexco.service';

interface Brouillon {
  type: TypeAnnonce; nature: 'OBJET' | 'SERVICE'; categorie: string; titre: string; description: string;
  quantite: string; etoiles: number; contrepartie_souhaitee: string;
  disponibilite: 'IMMEDIATE' | 'DELAI' | 'PLANNING'; delai_jours: number | null;
  mobilisable_crise: boolean; lieu_stockage: string | null;
  contact_nom: string; contact_fonction: string; contact_telephone: string; contact_email: string;
}

@Component({
  selector: 'px-publier',
  imports: [FormsModule, RouterLink, ChoixEtoilesComponent, PhotoDirective],
  template: `
    <div class="page">
      <div class="entete-page">
        <div>
          <p class="etiquette">{{ id() ? 'Modifier' : 'Nouvelle annonce' }}</p>
          <h1>{{ id() ? 'Modifier l\\'annonce' : 'Publier une annonce' }}</h1>
          <p>Ce que votre collectivité met à disposition. Les autres collectivités la verront dans leurs annonces et vous contacteront.</p>
        </div>
      </div>

      @if (!platexco.moi()?.peut_agir) {
        <p class="message">Vous regardez cette collectivité sans en être agent : vous ne pouvez pas publier en son nom.</p>
      }

      <form class="formulaire" (ngSubmit)="enregistrer(true)">
        <section class="carte groupe">
          <h2>Ce que vous proposez</h2>
          <div class="segments" role="radiogroup" aria-label="Type d'annonce">
            @for (t of types; track t.code) {
              <button type="button" role="radio" [attr.aria-checked]="b.type === t.code" [class.actif]="b.type === t.code"
                      (click)="b.type = t.code; t.code === 'DON' && (b.nature = 'OBJET')">
                <span class="type" [class]="t.code">{{ t.libelle }}</span><small>{{ t.aide }}</small>
              </button>
            }
          </div>
          <div class="deux">
            <div class="champ">
              <label for="nature">Nature</label>
              <select id="nature" name="nature" [(ngModel)]="b.nature">
                <option value="OBJET">Objet ou matériel</option>
                @if (b.type !== 'DON') { <option value="SERVICE">Service avec agent</option> }
              </select>
            </div>
            <div class="champ">
              <label for="categorie">Catégorie</label>
              <select id="categorie" name="categorie" [(ngModel)]="b.categorie">
                @for (c of platexco.moi()?.choix?.categorie ?? []; track c.code) { <option [value]="c.code">{{ c.libelle }}</option> }
              </select>
            </div>
          </div>
          <div class="champ">
            <label for="titre">Titre</label>
            <input id="titre" name="titre" required maxlength="120" [(ngModel)]="b.titre"
                   placeholder="Tracteur avec épareuse et chauffeur">
          </div>
          <div class="champ">
            <label for="description">Description</label>
            <textarea id="description" name="description" rows="5" [(ngModel)]="b.description"
                      placeholder="État, dimensions, conditions (permis, transport, nettoyage au retour)…"></textarea>
          </div>
          <div class="deux">
            <div class="champ">
              <label for="quantite">Quantité</label>
              <input id="quantite" name="quantite" [(ngModel)]="b.quantite" placeholder="12 barrières, environ 3 m³">
            </div>
            @if (b.type === 'ECHANGE') {
              <div class="champ">
                <label for="souhait">En échange, vous aimeriez</label>
                <input id="souhait" name="souhait" [(ngModel)]="b.contrepartie_souhaitee" placeholder="Une sono, un podium…">
              </div>
            }
          </div>
          <label class="case-crise">
            <input type="checkbox" name="mobilisable" [(ngModel)]="b.mobilisable_crise">
            <span><b>Mobilisable en cas d'urgence, de crise ou de situation exceptionnelle</b>
              <small>Les collectivités voisines touchées par une crise le trouveront en premier.</small></span>
          </label>
        </section>

        <section class="carte groupe">
          <h2>Lieu de stockage</h2>
          <p class="aide">Où le matériel est rangé. Ce sont les lieux de vos stocks dans Assista-Crise : un lieu créé ici y apparaît aussi.
            Les autres collectivités voient son nom, jamais son adresse.</p>
          @if (!creationLieu()) {
            <div class="lieu">
              <div class="champ">
                <label for="lieu">Lieu</label>
                <select id="lieu" name="lieu" [(ngModel)]="b.lieu_stockage">
                  <option [ngValue]="null">Non précisé</option>
                  @for (l of lieux(); track l.id) { <option [ngValue]="l.id">{{ l.nom }}</option> }
                </select>
              </div>
              <button type="button" class="btn" (click)="creationLieu.set(true)">+ Nouveau lieu</button>
            </div>
          } @else {
            <div class="deux">
              <div class="champ"><label for="lnom">Nom du lieu</label>
                <input id="lnom" name="lnom" maxlength="120" [(ngModel)]="nouveauLieu.nom" (keydown.enter)="$event.preventDefault(); creerLieu()" placeholder="Centre technique municipal"></div>
              <div class="champ adresse"><label for="ladresse">Adresse</label>
                <input id="ladresse" name="ladresse" maxlength="300" autocomplete="off" role="combobox"
                       aria-autocomplete="list" aria-controls="adresses-suggerees" [attr.aria-expanded]="suggestions().length > 0"
                       [attr.aria-activedescendant]="actif() >= 0 ? 'adresse-' + actif() : null"
                       [ngModel]="nouveauLieu.adresse" (ngModelChange)="saisirAdresse($event)"
                       (keydown)="toucheAdresse($event)" (blur)="fermerSuggestions()"
                       placeholder="Commencez à taper : 2 rue des Ateliers…">
                @if (suggestions().length) {
                  <ul id="adresses-suggerees" class="suggestions" role="listbox">
                    @for (s of suggestions(); track s.libelle; let i = $index) {
                      <li [id]="'adresse-' + i" role="option" [attr.aria-selected]="i === actif()" [class.actif]="i === actif()"
                          (mousedown)="$event.preventDefault(); choisirAdresse(s)">{{ s.libelle }}</li>
                    }
                  </ul>
                }
              </div>
            </div>
            @if (erreurLieu()) { <p class="message erreur" role="alert">{{ erreurLieu() }}</p> }
            <div class="actions">
              <button type="button" class="btn btn-primaire" [disabled]="!nouveauLieu.nom.trim() || !platexco.moi()?.peut_agir"
                      (click)="creerLieu()">Créer le lieu</button>
              <button type="button" class="btn-lien" (click)="creationLieu.set(false); erreurLieu.set('')">Annuler</button>
            </div>
          }
        </section>

        <section class="carte groupe">
          <h2>Valeur en étoiles</h2>
          <p class="aide">Pas de prix : une valeur repère, pour que les échanges restent comparables. Elle s'ajuste d'un commun accord à la déclaration.</p>
          <px-choix-etoiles [(valeur)]="b.etoiles" />
        </section>

        <section class="carte groupe">
          <h2>Photos</h2>
          <p class="aide">Six au plus. Les informations cachées des photos (position GPS, appareil) sont retirées à l'envoi.</p>
          <div class="photos">
            @for (p of photosExistantes(); track p.id) {
              <figure><img [pxPhoto]="p.url" alt="">
                <button type="button" class="btn-lien" (click)="retirerPhoto(p.id)">Retirer</button></figure>
            }
            @for (f of nouvelles(); track f.nom; let i = $index) {
              <figure><img [src]="f.apercu" alt="">
                <button type="button" class="btn-lien" (click)="retirerNouvelle(i)">Retirer</button></figure>
            }
            @if (photosExistantes().length + nouvelles().length < 6) {
              <label class="ajout">
                <input type="file" accept="image/jpeg,image/png,image/webp" multiple (change)="ajouter($event)">
                <span>+ Ajouter des photos</span>
              </label>
            }
          </div>
        </section>

        <section class="carte groupe">
          <h2>Disponibilité</h2>
          <div class="segments petits" role="radiogroup" aria-label="Disponibilité">
            @for (d of dispos; track d.code) {
              <button type="button" role="radio" [attr.aria-checked]="b.disponibilite === d.code"
                      [class.actif]="b.disponibilite === d.code" (click)="b.disponibilite = d.code">{{ d.libelle }}</button>
            }
          </div>
          @if (b.disponibilite === 'DELAI') {
            <div class="champ etroit">
              <label for="delai">Délai avant mise à disposition (jours)</label>
              <input id="delai" name="delai" type="number" min="1" max="365" [(ngModel)]="b.delai_jours">
            </div>
          }
          @if (b.disponibilite === 'PLANNING') {
            <div class="creneaux">
              @for (c of creneaux(); track $index; let i = $index) {
                <div class="creneau">
                  <div class="champ"><label [for]="'du' + i">Du</label>
                    <input [id]="'du' + i" type="date" [name]="'du' + i" [(ngModel)]="c.debut"></div>
                  <div class="champ"><label [for]="'au' + i">Au</label>
                    <input [id]="'au' + i" type="date" [name]="'au' + i" [(ngModel)]="c.fin"></div>
                  <button type="button" class="btn-lien" (click)="retirerCreneau(i)">Retirer</button>
                </div>
              }
              <button type="button" class="btn" (click)="ajouterCreneau()">+ Ajouter une période disponible</button>
            </div>
          }
        </section>

        <section class="carte groupe">
          <h2>Contact</h2>
          <div class="deux">
            <div class="champ"><label for="cnom">Nom ou service</label>
              <input id="cnom" name="cnom" [(ngModel)]="b.contact_nom" placeholder="Services techniques"></div>
            <div class="champ"><label for="cfonction">Fonction</label>
              <input id="cfonction" name="cfonction" [(ngModel)]="b.contact_fonction" placeholder="Responsable du centre technique"></div>
            <div class="champ"><label for="ctel">Téléphone</label>
              <input id="ctel" name="ctel" type="tel" [(ngModel)]="b.contact_telephone"></div>
            <div class="champ"><label for="cmail">E-mail</label>
              <input id="cmail" name="cmail" type="email" [(ngModel)]="b.contact_email"></div>
          </div>
        </section>

        @if (erreur()) { <p class="message erreur" role="alert">{{ erreur() }}</p> }
        <div class="actions">
          <button class="btn btn-primaire" type="submit" [disabled]="envoi() || !platexco.moi()?.peut_agir">
            {{ envoi() ? 'Enregistrement…' : (id() ? 'Enregistrer' : 'Publier l\\'annonce') }}</button>
          @if (!id()) {
            <button class="btn" type="button" [disabled]="envoi() || !platexco.moi()?.peut_agir" (click)="enregistrer(false)">
              Garder en brouillon</button>
          }
          <a class="btn-lien" routerLink="/mes-annonces">Annuler</a>
        </div>
      </form>
    </div>
  `,
  styles: [`
    .formulaire { display: grid; gap: 18px; max-width: 860px; }
    .groupe { display: grid; gap: 14px; }
    .aide { margin: -6px 0 0; color: var(--texte-doux); }
    .deux { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; }
    .etroit { max-width: 280px; }
    .case-crise { display: flex; gap: 10px; align-items: flex-start; padding: 12px; border: 1px solid var(--trait);
                  border-radius: var(--rayon); cursor: pointer; }
    .case-crise input { margin-top: 3px; }
    .case-crise span { display: grid; gap: 2px; }
    .case-crise small { color: var(--texte-doux); }
    .case-crise:has(input:checked) { border-color: var(--orange); background: var(--orange-pale); }
    .adresse { position: relative; }
    .suggestions { position: absolute; z-index: 20; top: 100%; left: 0; right: 0; margin: 4px 0 0; padding: 4px 0;
                   list-style: none; background: var(--surface); border: 1px solid var(--trait); border-radius: var(--rayon);
                   box-shadow: 0 8px 24px rgb(0 0 0 / .12); max-height: 260px; overflow-y: auto; }
    .suggestions li { padding: 8px 12px; cursor: pointer; }
    .suggestions li.actif, .suggestions li:hover { background: var(--orange-pale); }
    .lieu { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; }
    .lieu .champ { flex: 1; min-width: 220px; }
    .segments { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .segments button { display: grid; gap: 6px; justify-items: start; text-align: left; padding: 12px;
                       border: 1px solid var(--trait); border-radius: var(--rayon); background: var(--surface);
                       color: var(--texte); font: inherit; cursor: pointer; }
    .segments button small { color: var(--texte-doux); }
    .segments button.actif { border-color: var(--orange); box-shadow: inset 0 0 0 1px var(--orange); background: var(--orange-pale); }
    .segments.petits button { padding: 10px; justify-items: center; font-weight: 600; }
    .photos { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; }
    figure { margin: 0; display: grid; gap: 4px; justify-items: start; }
    figure img { width: 100%; aspect-ratio: 4 / 3; object-fit: cover; border-radius: 4px; border: 1px solid var(--trait); }
    .ajout { display: grid; place-items: center; aspect-ratio: 4 / 3; border: 2px dashed var(--trait); border-radius: 4px;
             color: var(--orange-texte); font-weight: 600; cursor: pointer; text-align: center; padding: 8px; }
    .ajout:hover { border-color: var(--orange); }
    .ajout input { position: absolute; width: 1px; height: 1px; opacity: 0; }
    .creneaux { display: grid; gap: 10px; justify-items: start; }
    .creneau { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; }
    .actions { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    @media (max-width: 600px) { .segments { grid-template-columns: 1fr; } }
  `],
})
export class PublierComponent {
  readonly id = input<string>();
  readonly platexco = inject(PlatexcoService);
  private router = inject(Router);
  readonly types: { code: TypeAnnonce; libelle: string; aide: string }[] = [
    { code: 'PRET', libelle: 'Prêt', aide: 'Vous le récupérez ensuite' },
    { code: 'ECHANGE', libelle: 'Échange', aide: 'Contre autre chose' },
    { code: 'DON', libelle: 'Don', aide: 'Il ne revient pas' },
  ];
  readonly dispos: { code: Brouillon['disponibilite']; libelle: string }[] = [
    { code: 'IMMEDIATE', libelle: 'Tout de suite' }, { code: 'DELAI', libelle: 'Sous un délai' },
    { code: 'PLANNING', libelle: 'Selon un planning' },
  ];
  b: Brouillon = {
    type: 'PRET', nature: 'OBJET', categorie: 'AUTRE', titre: '', description: '', quantite: '', etoiles: 1,
    contrepartie_souhaitee: '', disponibilite: 'IMMEDIATE', delai_jours: null,
    mobilisable_crise: false, lieu_stockage: null,
    contact_nom: '', contact_fonction: '', contact_telephone: '', contact_email: '',
  };
  readonly creneaux = signal<Creneau[]>([]);
  readonly photosExistantes = signal<{ id: string; url: string }[]>([]);
  readonly nouvelles = signal<{ nom: string; fichier: File; apercu: string }[]>([]);
  readonly envoi = signal(false);
  readonly erreur = signal('');
  readonly lieux = signal<LieuStockage[]>([]);
  readonly creationLieu = signal(false);
  readonly erreurLieu = signal('');
  nouveauLieu: { nom: string; adresse: string; position: [number, number] | null } = { nom: '', adresse: '', position: null };
  readonly suggestions = signal<AdresseSuggeree[]>([]);
  readonly actif = signal(-1);
  private readonly frappe = new Subject<string>();

  constructor() {
    this.frappe.pipe(
      debounceTime(250), distinctUntilChanged(),
      switchMap(q => q.trim().length < 3 ? of([])
        : this.platexco.rechercherAdresse(q.trim(), this.platexco.moi()?.position ?? null).pipe(catchError(() => of([])))),
      takeUntilDestroyed(),
    ).subscribe(l => { this.suggestions.set(l); this.actif.set(-1); });
    this.platexco.lieuxStockage().subscribe({ next: l => this.lieux.set(l), error: () => this.lieux.set([]) });
    effect(() => {
      const id = this.id();
      if (!id) return;
      this.platexco.annonce(id).subscribe({
        next: a => this.remplir(a),
        error: e => this.erreur.set(messageErreur(e, "Cette annonce n'existe pas.")),
      });
    });
  }

  private remplir(a: Annonce): void {
    this.b = {
      type: a.type, nature: a.nature, categorie: a.categorie, titre: a.titre, description: a.description,
      quantite: a.quantite, etoiles: a.etoiles, contrepartie_souhaitee: a.contrepartie_souhaitee,
      disponibilite: a.disponibilite, delai_jours: a.delai_jours,
      mobilisable_crise: a.mobilisable_crise, lieu_stockage: a.lieu_stockage, contact_nom: a.contact_nom,
      contact_fonction: a.contact_fonction, contact_telephone: a.contact_telephone, contact_email: a.contact_email ?? '',
    };
    this.creneaux.set(a.creneaux.map(c => ({ debut: c.debut, fin: c.fin })));
    this.photosExistantes.set(a.photos);
  }

  saisirAdresse(texte: string): void {
    this.nouveauLieu.adresse = texte;
    this.nouveauLieu.position = null;   // la position ne vaut que pour une adresse choisie dans la liste
    this.frappe.next(texte);
  }

  choisirAdresse(s: AdresseSuggeree): void {
    this.nouveauLieu.adresse = s.libelle;
    this.nouveauLieu.position = s.position;
    this.fermerSuggestions();
  }

  fermerSuggestions(): void { this.suggestions.set([]); this.actif.set(-1); }

  toucheAdresse(e: KeyboardEvent): void {
    const n = this.suggestions().length;
    if (e.key === 'ArrowDown' && n) { e.preventDefault(); this.actif.set((this.actif() + 1) % n); }
    else if (e.key === 'ArrowUp' && n) { e.preventDefault(); this.actif.set((this.actif() - 1 + n) % n); }
    else if (e.key === 'Escape') { this.fermerSuggestions(); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (n && this.actif() >= 0) this.choisirAdresse(this.suggestions()[this.actif()]);
      else this.creerLieu();
    }
  }

  creerLieu(): void {
    this.erreurLieu.set('');
    if (!this.nouveauLieu.nom.trim()) { this.erreurLieu.set('Donnez un nom au lieu.'); return; }
    this.platexco.creerLieuStockage(this.nouveauLieu.nom.trim(), this.nouveauLieu.adresse.trim(), this.nouveauLieu.position).subscribe({
      next: lieu => {
        this.lieux.update(l => [...l, lieu].sort((x, y) => x.nom.localeCompare(y.nom)));
        this.b.lieu_stockage = lieu.id;
        this.nouveauLieu = { nom: '', adresse: '', position: null };
        this.creationLieu.set(false);
      },
      error: e => this.erreurLieu.set(messageErreur(e, "Le lieu n'a pas été créé.")),
    });
  }

  ajouter(evenement: Event): void {
    const champ = evenement.target as HTMLInputElement;
    const place = 6 - this.photosExistantes().length - this.nouvelles().length;
    const fichiers = Array.from(champ.files ?? []).slice(0, place);
    this.nouvelles.update(l => [...l, ...fichiers.map(f => ({ nom: f.name + f.size, fichier: f, apercu: URL.createObjectURL(f) }))]);
    champ.value = '';
  }

  retirerNouvelle(i: number): void {
    this.nouvelles.update(l => { URL.revokeObjectURL(l[i].apercu); return l.filter((_, j) => j !== i); });
  }

  retirerPhoto(photoId: string): void {
    const id = this.id();
    if (!id) return;
    this.platexco.retirerPhoto(id, photoId).subscribe(() =>
      this.photosExistantes.update(l => l.filter(p => p.id !== photoId)));
  }

  ajouterCreneau(): void { this.creneaux.update(l => [...l, { debut: '', fin: '' }]); }
  retirerCreneau(i: number): void { this.creneaux.update(l => l.filter((_, j) => j !== i)); }

  enregistrer(publier: boolean): void {
    this.erreur.set('');
    if (!this.b.titre.trim()) { this.erreur.set('Donnez un titre à l\'annonce.'); return; }
    const creneaux = this.creneaux().filter(c => c.debut && c.fin);
    if (this.b.disponibilite === 'PLANNING' && !creneaux.length) {
      this.erreur.set('Ajoutez au moins une période disponible, ou choisissez une autre disponibilité.');
      return;
    }
    this.envoi.set(true);
    const donnees = { ...this.b, contact_email: this.b.contact_email || null } as Partial<Annonce>;
    const id = this.id();
    const enregistrement = id
      ? this.platexco.modifierAnnonce(id, donnees)
      : this.platexco.creerAnnonce({ ...donnees, publier });
    enregistrement.pipe(
      switchMap(annonce => concat(
        of(annonce),
        from(this.nouvelles()).pipe(concatMap(n => this.platexco.ajouterPhoto(annonce.id, n.fichier)), toArray()),
        this.b.disponibilite === 'PLANNING' ? this.platexco.remplacerCreneaux(annonce.id, creneaux) : of(null),
      ).pipe(last(), switchMap(() => of(annonce)))),
    ).subscribe({
      next: annonce => this.router.navigate(['/annonces', annonce.id]),
      error: e => { this.envoi.set(false); this.erreur.set(messageErreur(e, "L'annonce n'a pas été enregistrée.")); },
    });
  }
}
