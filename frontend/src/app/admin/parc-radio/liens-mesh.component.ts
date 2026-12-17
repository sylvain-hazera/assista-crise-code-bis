import { CommonModule } from '@angular/common';
import { Component, Input, OnDestroy } from '@angular/core';

import { EmplacementMesh, ParcRadioService, PlanMesh, lireErreur } from '../../services/parc-radio.service';

/**
 * Programmer une radio mesh avec un plan (17/12/2026) : le QR code du plan Meshtastic (tous les
 * canaux et la région, à scanner dans l'application Meshtastic) et, en MeshCore, un lien et un
 * QR code par canal. Les clés ne sont servies qu'à qui gère le parc ou détient une radio du plan.
 */
@Component({
  selector: 'app-liens-mesh',
  standalone: true,
  imports: [CommonModule],
  template: `
    @if (!donnees) {
      <button type="button" class="bouton" (click)="charger()" [disabled]="chargement">
        {{ chargement ? 'Préparation…' : 'Programmer une radio mesh (QR codes)' }}
      </button>
      @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
    } @else {
      <div class="liens-mesh">
        @if (!donnees.cles) {
          <p class="note">Les clés de ce plan sont réservées à qui gère le parc et à qui détient une radio du plan.</p>
        } @else {
          @if (donnees.equipe_nom) {
            <p class="note">Emplacements « selon la personne » remplis pour l'équipe {{ donnees.equipe_nom }}.
              Chaque membre obtient les siens depuis l'application.</p>
          }
          @if (donnees.meshtastic.length) {
            <section>
              <h4>Meshtastic : tout le plan en un QR code</h4>
              @if (qrMeshtastic) {
                <img [src]="qrMeshtastic" alt="QR code du plan Meshtastic" width="220" height="220">
              }
              @if (donnees.liens?.meshtastic; as lien) {
                <p><a [href]="lien" target="_blank" rel="noopener">Ouvrir dans l'application Meshtastic</a></p>
              }
              <p class="note">Scanné dans l'application Meshtastic, il remplace les canaux de la radio et règle la région et le préréglage.
                @if (donnees.liens?.meshtastic_decale) {
                  <strong>Ce format range les canaux à la suite : avec des emplacements libres entre deux, les suivants remontent.
                    Pour les numéros exacts, programmez depuis l'application Android.</strong>
                }
              </p>
              @if (aRemplir(donnees.meshtastic); as n) { <p class="note">{{ n }} emplacement(s) sans canal pour l'instant (rôle sans crise ou sans équipe) : laissés de côté.</p> }
            </section>
          }
          @if (donnees.meshcore.length) {
            <section>
              <h4>MeshCore : un lien par canal</h4>
              <ul class="canaux">
                @for (e of donnees.meshcore; track e.emplacement) {
                  <li>
                    <span class="num">{{ e.emplacement }}</span>
                    <span class="nom">{{ e.nom || e.libelle }}@if (e.libelle && e.nom && e.libelle !== e.nom) { <small> · {{ e.libelle }}</small> }</span>
                    @if (e.lien) {
                      <a [href]="e.lien">Ajouter</a>
                      <button type="button" class="lien" (click)="qrCanal(e)">QR</button>
                    } @else if (e.a_remplir) { <small class="note">selon la personne, pas encore de canal</small> }
                    @if (qrMeshcore[e.emplacement]; as src) { <img [src]="src" [alt]="'QR code du canal ' + e.nom" width="180" height="180"> }
                  </li>
                }
              </ul>
              <p class="note">L'application MeshCore ajoute le canal au premier emplacement libre ; l'application Android d'Assista-Crise l'écrit au bon numéro.</p>
            </section>
          }
        }
      </div>
    }
  `,
  styles: [`
    .bouton { padding: .5rem .9rem; border-radius: 8px; border: 1px solid var(--brand-primary, #2563eb);
              background: transparent; color: var(--brand-primary, #2563eb); font-weight: 600; cursor: pointer; }
    .liens-mesh { display: grid; gap: .8rem; }
    .liens-mesh h4 { margin: 0 0 .4rem; font-size: .95rem; }
    .liens-mesh img { display: block; background: #fff; padding: 6px; border-radius: 6px; }
    .note { color: var(--ac-text-muted, #6b7280); font-size: .85rem; margin: .3rem 0; max-width: 68ch; }
    .erreur { color: var(--ac-red-text, #b42318); }
    .canaux { list-style: none; margin: 0; padding: 0; display: grid; gap: .35rem; }
    .canaux li { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; }
    .num { font-variant-numeric: tabular-nums; min-width: 1.8rem; font-weight: 600; }
    .nom { flex: 1; min-width: 10rem; }
    .lien { background: none; border: 0; color: var(--brand-primary, #2563eb); cursor: pointer; padding: 0; text-decoration: underline; }
  `],
})
export class LiensMeshComponent implements OnDestroy {
  @Input({ required: true }) plan!: string;
  @Input() radio?: string;

  donnees: PlanMesh | null = null;
  chargement = false;
  erreur = '';
  qrMeshtastic: string | null = null;
  qrMeshcore: Record<number, string> = {};
  private urls: string[] = [];

  constructor(private service: ParcRadioService) {}

  aRemplir(liste: EmplacementMesh[]): number { return liste.filter(e => e.a_remplir).length; }

  charger(): void {
    this.chargement = true; this.erreur = '';
    this.service.planMesh(this.plan, this.radio).subscribe({
      next: d => {
        this.chargement = false;
        this.donnees = d;
        if (d.cles && d.liens?.meshtastic) {
          this.service.qrMesh(this.plan, undefined, this.radio).subscribe({ next: b => this.qrMeshtastic = this.url(b), error: () => {} });
        }
      },
      error: e => { this.chargement = false; this.erreur = lireErreur(e, 'Les canaux n’ont pas pu être lus.'); },
    });
  }

  qrCanal(e: EmplacementMesh): void {
    if (this.qrMeshcore[e.emplacement]) return;
    this.service.qrMesh(this.plan, e.emplacement, this.radio).subscribe({
      next: b => this.qrMeshcore = { ...this.qrMeshcore, [e.emplacement]: this.url(b) },
      error: err => this.erreur = lireErreur(err, 'Le QR code n’a pas pu être fait.'),
    });
  }

  private url(b: Blob): string {
    const u = URL.createObjectURL(b);
    this.urls.push(u);
    return u;
  }

  ngOnDestroy(): void { this.urls.forEach(u => URL.revokeObjectURL(u)); }
}
