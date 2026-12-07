import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../environments/environment';
import { CrisisService } from '../../services/crisis.service';
import { Crisis } from '../../shared/models/crisis.model';

/** Annonce Platexco telle que la sert /api/platexco/entraide-crise/. */
export interface AnnonceVoisine {
  id: string;
  titre: string;
  type: 'PRET' | 'DON' | 'ECHANGE';
  type_libelle: string;
  categorie_libelle: string;
  nature_libelle: string;
  quantite: string;
  etoiles: number;
  description: string;
  institution: { nom: string };
  distance_km: number | null;
  contact_nom: string;
  contact_fonction: string;
  contact_telephone: string;
  contact_email: string | null;
}

/** Ce que les collectivités autour de la crise prêtent ou donnent sur Platexco (06/12/2026).
 * La plateforme du quotidien sert de carnet d'entraide en crise : on appelle la collectivité,
 * puis l'échange se déclare sur Platexco, rattaché à la crise (compteurs séparés). */
@Component({
  selector: 'app-materiel-voisins',
  imports: [FormsModule],
  template: `
    <div class="materiel-voisins">
      <header>
        <h1>Matériel des voisins</h1>
        <p>Ce que les collectivités autour de la crise prêtent ou donnent sur Platexco, la plus proche d'abord.
          Appelez-les directement ; l'échange se déclare ensuite sur Platexco, rattaché à la crise.</p>
      </header>

      <label class="choix-crise">Crise
        <select [ngModel]="criseId()" (ngModelChange)="choisir($event)">
          @for (c of crises(); track c.id) { <option [value]="c.id">{{ c.name }}</option> }
        </select>
      </label>

      @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
      @if (!crises().length && !chargement()) { <p class="vide">Aucune crise en cours.</p> }
      @if (criseId() && !annonces().length && !chargement()) {
        <p class="vide">Aucune annonce de prêt ou de don autour de cette crise sur Platexco.</p>
      }

      <ul class="annonces">
        @for (a of annonces(); track a.id) {
          <li>
            <div class="tete">
              <span class="type" [class.don]="a.type === 'DON'">{{ a.type_libelle }}</span>
              <span class="cat">{{ a.categorie_libelle }}</span>
              @if (a.distance_km !== null) { <span class="km">{{ a.distance_km }} km</span> }
            </div>
            <h2>{{ a.titre }}</h2>
            <p class="qui">{{ a.institution.nom }}@if (a.quantite) { · {{ a.quantite }} }</p>
            @if (a.description) { <p class="desc">{{ a.description }}</p> }
            <p class="contact">
              <b>{{ a.contact_nom || 'Accueil' }}</b>@if (a.contact_fonction) { , {{ a.contact_fonction }} }
              @if (a.contact_telephone) { · <a [href]="'tel:' + a.contact_telephone">{{ a.contact_telephone }}</a> }
              @if (a.contact_email) { · <a [href]="'mailto:' + a.contact_email">{{ a.contact_email }}</a> }
            </p>
            <a class="lien" [href]="platexcoUrl + '/annonces/' + a.id" target="_blank" rel="noopener">Ouvrir sur Platexco</a>
          </li>
        }
      </ul>
    </div>
  `,
  styles: [`
    .materiel-voisins { padding: 24px; display: grid; gap: 16px; max-width: 1100px; }
    header p { color: #5f5a55; max-width: 70ch; margin: 4px 0 0; }
    .choix-crise { display: grid; gap: 4px; max-width: 360px; font-weight: 600; }
    .choix-crise select { padding: 8px; border-radius: 6px; border: 1px solid #ccc; font: inherit; }
    .annonces { list-style: none; padding: 0; margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
    .annonces li { border: 1px solid #ddd7d0; border-top: 4px solid #ea6a12; border-radius: 6px; padding: 14px; display: grid; gap: 6px;
                   background: var(--surface, #fff); }
    .tete { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: .85rem; }
    .type { background: #25292d; color: #fff; padding: 1px 8px; border-radius: 3px; font-weight: 600; }
    .type.don { background: #e3f1e4; color: #2e7d32; }
    .cat { color: #5f5a55; }
    .km { margin-left: auto; font-weight: 600; font-variant-numeric: tabular-nums; }
    h2 { font-size: 1.1rem; margin: 0; }
    p { margin: 0; }
    .qui, .desc { color: #5f5a55; font-size: .92rem; }
    .contact { font-size: .92rem; }
    .lien { color: #b04a06; font-weight: 600; font-size: .9rem; }
    .erreur { color: #b3261e; }
    .vide { color: #5f5a55; padding: 20px; border: 1px dashed #ddd7d0; border-radius: 6px; }
  `],
})
export class MaterielVoisinsComponent implements OnInit {
  private http = inject(HttpClient);
  private crisesService = inject(CrisisService);
  readonly platexcoUrl = (environment as { platexcoUrl?: string }).platexcoUrl ?? '';
  readonly crises = signal<Crisis[]>([]);
  readonly criseId = signal<string>('');
  readonly annonces = signal<AnnonceVoisine[]>([]);
  readonly chargement = signal(true);
  readonly erreur = signal('');

  ngOnInit(): void {
    this.crisesService.getAll().subscribe({
      next: liste => {
        const ouvertes = liste.filter(c => !c.end_date);
        this.crises.set(ouvertes);
        this.chargement.set(false);
        if (ouvertes.length) this.choisir(ouvertes[0].id);
      },
      error: () => { this.chargement.set(false); this.erreur.set('Les crises ne se chargent pas.'); },
    });
  }

  choisir(id: string): void {
    this.criseId.set(id);
    this.chargement.set(true);
    this.http.get<AnnonceVoisine[]>(`${environment.apiUrl}/platexco/entraide-crise/`, { params: { crise: id } }).subscribe({
      next: a => { this.annonces.set(a); this.chargement.set(false); this.erreur.set(''); },
      error: () => { this.annonces.set([]); this.chargement.set(false); this.erreur.set('Platexco ne répond pas pour le moment.'); },
    });
  }
}
