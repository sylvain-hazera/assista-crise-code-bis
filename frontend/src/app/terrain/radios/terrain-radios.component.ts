import { DatePipe } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { EmplacementMesh, MaterielRadio, MesRadios, ParcRadioService, lireErreur } from '../../services/parc-radio.service';
import { LiensMeshComponent } from '../../admin/parc-radio/liens-mesh.component';

/**
 * Ma radio et mes canaux (17/12/2026) : les radios que je détiens ou que mon équipe porte, les
 * plans de canaux de mes structures, en lecture. Le QR collé sur une radio ouvre
 * `materiel-radio/:id` : sa fiche, avec « signaler une panne », et « programmée » pour qui gère.
 */
@Component({
  selector: 'app-terrain-radios',
  standalone: true,
  imports: [RouterLink, FormsModule, DatePipe, LiensMeshComponent],
  template: `
    <div class="entete">
      <a routerLink="/terrain/moi" class="retour" aria-label="Retour"><span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <h1>{{ fiche() ? fiche()!.designation : 'Ma radio et mes canaux' }}</h1>
    </div>
    @if (erreur()) { <p class="erreur" role="alert">{{ erreur() }}</p> }
    @if (message()) { <p class="info" role="status">{{ message() }}</p> }

    @if (fiche(); as r) {
      <section class="carte colonne">
        <p><strong>{{ r.radio_genre_libelle }}</strong>@if (r.indicatif) { · {{ r.indicatif }} }@if (r.marque || r.modele) { · {{ r.marque }} {{ r.modele }} }</p>
        <p class="discret">{{ r.institution_nom }}@if (r.lot) { · {{ r.lot }} }@if (r.numero) { · n° {{ r.numero }} }</p>
        <p>État : <strong [class.alerte]="r.etat !== 'EN_SERVICE'">{{ r.etat_libelle }}</strong></p>
        @if (r.en_sortie; as s) { <p>Sortie {{ s.reference }} : {{ s.destinataire }}@if (s.en_retard) { <strong class="alerte"> (retour dépassé)</strong> }</p> }
        @else if (r.equipe_nom || r.detenteur_nom || r.vehicule_nom || r.depot_nom) {
          <p>Affectée : {{ r.equipe_nom || r.detenteur_nom || r.vehicule_nom || r.depot_nom }}</p>
        }
        @if (r.est_radio && r.plan_nom) {
          <p>Plan : {{ r.plan_nom }} (v{{ r.plan_version }})
            @if (r.a_jour) { <span class="ok">à jour</span> } @else { <strong class="alerte">à reprogrammer</strong> }</p>
          @if (r.peut_programmer && !r.a_jour) {
            <button type="button" class="bouton" (click)="programmee(r)">Je l'ai programmée</button>
          }
        }
        @if (r.licence) { <p class="avertissement">Contient des fréquences réservées : seuls les opérateurs autorisés (licence radioamateur, autorisation ANFR) peuvent émettre dessus.</p> }
        @if (r.etat === 'EN_SERVICE') {
          @if (panneOuverte()) {
            <label>Ce qui ne va pas <input type="text" [(ngModel)]="panne" placeholder="ne s'allume plus, antenne cassée…"></label>
            <button type="button" class="bouton danger" [disabled]="!panne.trim()" (click)="signalerPanne(r)">Signaler la panne</button>
          } @else {
            <button type="button" class="bouton secondaire" (click)="panneOuverte.set(true)">Signaler une panne</button>
          }
        }
        @if (r.historique?.length) {
          <h2>Historique</h2>
          <ul class="liste">@for (h of r.historique; track $index) { <li><small class="discret">{{ h.date | date: 'dd/MM/yy' }}</small> {{ h.texte }}</li> }</ul>
        }
      </section>
      <a routerLink="/terrain/radios" class="lien">Mes radios et mes canaux</a>
    } @else if (donnees(); as d) {
      <h2>Mes radios</h2>
      <ul class="cartes">
        @for (r of d.radios; track r.id) {
          <li><a class="carte" [routerLink]="['/terrain/materiel-radio', r.id]">
            <strong>{{ r.designation }}@if (r.indicatif) { · {{ r.indicatif }} }</strong>
            <small class="discret">{{ r.radio_genre_libelle }}@if (r.plan_nom) { · {{ r.plan_nom }} v{{ r.plan_version }} }@if (r.a_jour === false) { · à reprogrammer }</small></a></li>
        } @empty { <li class="discret">Aucune radio ne vous est confiée, ni à vos équipes.</li> }
      </ul>
      @if (d.avertissement_licence) { <p class="avertissement">{{ d.avertissement_licence }}</p> }
      @for (p of d.plans; track p.id) {
        <details class="carte colonne" [open]="d.plans.length === 1">
          <summary><strong>{{ p.nom }}</strong> <small class="discret">v{{ p.version }} · {{ p.institution_nom }}</small></summary>
          @if (p.description) { <p class="discret">{{ p.description }}</p> }
          <table>
            <thead><tr><th>N°</th><th>Nom</th><th>Canal</th><th>Réglages</th></tr></thead>
            <tbody>
              @for (c of p.canaux ?? []; track c.position) {
                <tr [class.reserve]="c.licence">
                  <td>{{ c.position }}</td><td>{{ c.nom }}</td>
                  <td>@if (c.canal) { {{ c.famille }} {{ c.canal }} } @else { {{ c.frequence }} MHz }</td>
                  <td><small>{{ c.mode }}@if (c.duplex) { · {{ c.duplex }}{{ c.decalage }} }@if (c.tonalite_tx) { · CTCSS {{ c.tonalite_tx }} }@if (c.dmr_couleur !== null) { · CC{{ c.dmr_couleur }} TS{{ c.dmr_slot }}@if (c.dmr_groupe) { TG{{ c.dmr_groupe }} } }@if (c.licence) { · licence }</small></td>
                </tr>
              }
            </tbody>
          </table>
          @if (p.mesh.meshtastic; as mt) { <p>Meshtastic : {{ mt.region }}, {{ mt.preset }}@if (mt.slot !== null) { , emplacement {{ mt.slot }} }</p> }
          @if (p.mesh.meshcore; as mc) { <p>MeshCore : {{ mc.frequence }} MHz, {{ mc.bw }} kHz, SF{{ mc.sf }}, CR{{ mc.cr }}</p> }
          @for (r of reseaux; track r.cle) {
            @if (p.emplacements_mesh?.[r.cle]?.length) {
              <h3 class="sous-titre">Emplacements {{ r.nom }}</h3>
              <table>
                <thead><tr><th>Empl.</th><th>Canal</th></tr></thead>
                <tbody>
                  @for (e of p.emplacements_mesh![r.cle]; track e.emplacement) {
                    <tr><td>{{ e.emplacement }}</td><td>{{ libelleEmplacement(e) }}</td></tr>
                  }
                </tbody>
              </table>
            }
          }
          @if (p.nb_emplacements_mesh) { <app-liens-mesh [plan]="p.id" /> }
        </details>
      } @empty { <p class="discret">Vos structures n'ont pas encore de plan de canaux.</p> }
    } @else if (!erreur()) { <p class="discret">Chargement…</p> }
  `,
  styles: [`
    :host { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
    .entete { display: flex; align-items: center; gap: 4px; }
    .sous-titre { font-size: .95rem; margin: 10px 0 4px; }
    .retour { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 44px; color: inherit; }
    h1 { font-size: 1.2rem; margin: 0; } h2 { font-size: 1rem; margin: 6px 0 0; } p { margin: 0; }
    .discret { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .cartes, .liste { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
    .carte { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 8px; padding: 12px; border-radius: 12px;
      border: 1px solid var(--ac-border, #e5e7eb); background: var(--ac-surface, #fff); color: inherit; text-decoration: none;
      small { flex-basis: 100%; } }
    .colonne { flex-direction: column; flex-wrap: nowrap; justify-content: flex-start; gap: 8px; }
    summary { cursor: pointer; }
    table { width: 100%; border-collapse: collapse; font-size: .88rem; font-variant-numeric: tabular-nums; display: block; overflow-x: auto; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--ac-border, #e5e7eb); vertical-align: top; }
    tr.reserve td { color: #b45309; }
    label { display: grid; gap: 4px; }
    input { font: inherit; padding: 10px; border-radius: 8px; border: 1px solid var(--ac-border-strong, #d1d5db); }
    .bouton { font: inherit; min-height: 44px; padding: 0 14px; border-radius: 10px; border: 0; background: #2563eb; color: #fff; }
    .bouton.secondaire { background: var(--ac-surface-2, #f3f4f6); color: inherit; border: 1px solid var(--ac-border, #d1d5db); }
    .bouton.danger { background: #b42318; }
    .bouton:disabled { opacity: .5; }
    .alerte { color: var(--ac-danger, #b42318); } .ok { color: #15803d; }
    .avertissement { padding: 8px 10px; border-left: 4px solid #b45309; background: var(--ac-amber-bg, #fffbeb); font-size: .88rem; }
    .info { padding: 8px 10px; border-left: 4px solid #1d4ed8; background: var(--ac-blue-bg, #eff6ff); }
    .erreur { color: var(--ac-danger, #b42318); }
    .lien { color: #1d4ed8; }
  `],
})
export class TerrainRadiosComponent implements OnInit {
  private service = inject(ParcRadioService);
  private route = inject(ActivatedRoute);
  readonly donnees = signal<MesRadios | null>(null);
  readonly fiche = signal<MaterielRadio | null>(null);
  readonly erreur = signal('');
  readonly message = signal('');
  readonly panneOuverte = signal(false);
  readonly reseaux = [{ cle: 'meshtastic' as const, nom: 'Meshtastic' }, { cle: 'meshcore' as const, nom: 'MeshCore' }];

  /** Ce que porte un emplacement, en clair. */
  libelleEmplacement(e: EmplacementMesh): string {
    if (e.genre === 'ROLE') return `${e.libelle} (selon la personne)`;
    const nom = e.nom || e.libelle || 'Canal par défaut';
    return e.libelle && e.libelle !== nom ? `${nom} · ${e.libelle}` : nom;
  }
  panne = '';

  ngOnInit(): void {
    this.route.paramMap.subscribe(p => {
      const id = p.get('id');
      this.erreur.set(''); this.message.set(''); this.panneOuverte.set(false);
      if (id) {
        this.fiche.set(null);
        this.service.fiche(id).subscribe({
          next: r => this.fiche.set(r),
          error: e => this.erreur.set(lireErreur(e, "Ce matériel n'appartient pas à vos structures.")),
        });
      } else {
        this.fiche.set(null);
        this.service.mesRadios().subscribe({
          next: d => this.donnees.set(d),
          error: e => this.erreur.set(lireErreur(e, 'Vos radios n’ont pas pu être lues.')),
        });
      }
    });
  }

  programmee(r: MaterielRadio): void {
    this.service.programmee(r.id).subscribe({
      next: () => { this.message.set('Programmation notée.'); this.recharger(r.id); },
      error: e => this.erreur.set(lireErreur(e, 'La programmation n’a pas pu être notée.')),
    });
  }

  signalerPanne(r: MaterielRadio): void {
    this.service.panne(r.id, this.panne).subscribe({
      next: () => { this.message.set('Panne signalée : le matériel est retiré du service.'); this.panne = ''; this.recharger(r.id); },
      error: e => this.erreur.set(lireErreur(e, 'La panne n’a pas pu être signalée.')),
    });
  }

  private recharger(id: string): void {
    this.panneOuverte.set(false);
    this.service.fiche(id).subscribe({ next: f => this.fiche.set(f) });
  }
}
