import { Component, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { HorsLigneService } from '../hors-ligne.service';
import { positionPonctuelle } from '../position/position-du-moment';
import { PluieAuPointComponent } from '../../shared/components/meteo/pluie-au-point/pluie-au-point.component';
import { TableauPluieComponent } from '../../shared/components/meteo/episode-pluie/tableau-pluie.component';
import { ReleveTerrainService } from '../releve/releve-terrain.service';
import { StationVeille, VeilleTerrain, etatStation, important, texteSiVide, titreStation } from '../releve/regles-releve';

/**
 * La mini veille du territoire (28/11/2026), comme dans l'application Android : « très léger,
 * texte, peu de couleurs ». Une zone par crise ou manifestation en cours, six rubriques ; la seule
 * couleur est celle de l'alerte. Puis les cinq stations-service les plus proches.
 *
 * Hors réseau, la dernière veille lue reste, avec son heure.
 */
@Component({
  selector: 'app-terrain-veille',
  imports: [DatePipe, RouterLink, PluieAuPointComponent, TableauPluieComponent],
  template: `
    <div class="entete">
      <a routerLink="/terrain/missions" class="retour" aria-label="Retour aux missions"><span class="material-icons" aria-hidden="true">arrow_back</span></a>
      <div class="titres">
        <h1>Veille du territoire</h1>
        <p class="discret" [class.erreur]="erreur()">
          @if (lueLe()) { Mise à jour à {{ lueLe() | date:'HH:mm' }} }
          @if (erreur()) { @if (lueLe()) { · } {{ erreur() }} }
          @if (!lueLe() && !erreur()) { Lecture… }
        </p>
      </div>
      <button type="button" class="actualiser" [disabled]="enCours()" (click)="lire()">Actualiser</button>
    </div>

    @if (veille(); as v) {
      @if (v.precipitations; as pluie) {
        <section class="zone">
          <h2>{{ pluie.autour_de === 'votre position' ? 'Précipitations à votre position' : 'Précipitations · ' + pluie.autour_de }}</h2>
          <app-pluie-au-point [pluie]="pluie" />
        </section>
      }
      <section class="zone"><app-tableau-pluie /></section>
      @if (!v.zones.length) {
        <p>Aucune crise ni manifestation en cours pour vous : rien à veiller.</p>
      }
      @for (z of v.zones; track z.nature + z.id) {
        <section class="zone">
          <h2>{{ z.nature === 'manifestation' ? 'Manifestation' : 'Crise' }} · {{ z.nom }}</h2>
          @if (!z.rubriques.length) { <p class="discret">Zone inconnue : pas de commune rattachée.</p> }
          @for (r of z.rubriques; track r.code) {
            <div class="rubrique">
              <h3>{{ r.libelle }}</h3>
              @if (!r.evenements.length) { <p class="discret">{{ vide(r) }}</p> }
              @for (e of r.evenements; track $index) {
                <p class="evenement" [class.important]="important(e)" [class.exceptionnel]="e.niveau === 'EXCEPTIONNEL'">
                  {{ e.niveau === 'EXCEPTIONNEL' ? '‼' : e.niveau === 'ALERTE' ? '!' : '·' }} {{ e.titre }}</p>
                @if (e.detail) { <p class="detail">{{ e.detail }}</p> }
              }
            </div>
          }
        </section>
      }
      @if (v.stations?.resultats?.length) {
        <section class="zone">
          <h2>Stations-service les plus proches@if (v.stations?.autour_de) { (de {{ v.stations?.autour_de }}) }</h2>
          @for (s of v.stations!.resultats; track $index) {
            @if (lienPlan(s); as lien) {
              <a class="station" [href]="lien" target="_blank" rel="noopener">
                <span>{{ titre(s) }}</span>
                <span class="detail" [class.rupture]="s.ruptures_temporaires.length">{{ etat(s) }}</span>
              </a>
            } @else {
              <div class="station">
                <span>{{ titre(s) }}</span>
                <span class="detail" [class.rupture]="s.ruptures_temporaires.length">{{ etat(s) }}</span>
              </div>
            }
          }
        </section>
      }
    } @else if (!erreur()) {
      <p class="discret">Lecture de la veille…</p>
    } @else {
      <p>La veille n'a pas encore pu être lue.</p>
    }
    <p class="sources">‼ exceptionnel · ! alerte, selon les seuils conseillés des alertes automatiques. Les estimations
      (orage en approche) ne sont pas des prévisions. Sources : Météo-France, Vigicrues, Hub'Eau, Shom, BCSF-Rénass, EMSC,
      NASA FIRMS, EUMETSAT ; carburants : prix des carburants, ministère de l'Économie.</p>
  `,
  styles: [`
    .entete { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; }
    .retour { display: inline-flex; align-items: center; justify-content: center; min-width: 44px; min-height: 44px; color: inherit; }
    .titres { flex: 1; }
    h1 { font-size: 1.2rem; margin: 0; }
    .actualiser { min-height: 44px; padding: 0 12px; border: 0; background: none; font: inherit; font-weight: 600;
                  color: var(--brand-primary, #2563eb); cursor: pointer; }
    .actualiser:disabled { opacity: .5; }
    .zone { padding: 12px 0; border-bottom: 1px solid var(--ac-border, #e5e7eb); display: flex; flex-direction: column; gap: 10px; }
    h2 { font-size: 1.02rem; margin: 0; }
    h3 { font-size: .88rem; margin: 0 0 2px; font-weight: 600; }
    p { margin: 0; }
    .discret, .detail { color: var(--ac-text-muted, #6b7280); font-size: .85rem; }
    .detail { padding-left: 14px; }
    .erreur { color: var(--ac-red-text, #b91c1c); }
    .evenement { font-size: .93rem; }
    .evenement.important { color: var(--ac-red-text, #b91c1c); }
    .evenement.exceptionnel { font-weight: 600; }
    .station { display: flex; flex-direction: column; gap: 2px; color: inherit; text-decoration: none; padding: 4px 0; }
    a.station:focus-visible { outline: 2px solid var(--brand-primary, #2563eb); outline-offset: 2px; }
    .rupture { color: var(--ac-red-text, #b91c1c); }
    .sources { margin-top: 14px; font-size: .75rem; color: var(--ac-text-muted, #6b7280); }
  `],
})
export class TerrainVeilleComponent implements OnInit {
  private service = inject(ReleveTerrainService);
  private horsLigne = inject(HorsLigneService);
  readonly veille = signal<VeilleTerrain | null>(null);
  readonly lueLe = signal<string | null>(null);
  readonly erreur = signal<string | null>(null);
  readonly enCours = signal(false);
  readonly important = important;
  readonly vide = texteSiVide;
  readonly titre = titreStation;
  readonly etat = etatStation;

  ngOnInit(): void { this.lire(); }

  /** Un lien vers le plan du téléphone : Plans sur iPhone, Google Maps ailleurs. */
  lienPlan(s: StationVeille): string | null {
    if (s.latitude == null || s.longitude == null) return null;
    const ios = typeof navigator !== 'undefined' && /iPhone|iPad|iPod/.test(navigator.userAgent);
    return ios ? `https://maps.apple.com/?q=${s.latitude},${s.longitude}`
      : `https://www.google.com/maps/search/?api=1&query=${s.latitude},${s.longitude}`;
  }

  async lire(): Promise<void> {
    if (this.enCours()) return;
    this.enCours.set(true);
    // La position (si la personne l'a déjà permise) sert aux précipitations et aux stations les plus proches ; sans
    // elle, le serveur prend le centre de la zone.
    const p = await positionPonctuelle(5_000);
    this.service.veille(p).subscribe({
      next: (v) => {
        this.veille.set(v);
        this.lueLe.set(new Date().toISOString());
        this.erreur.set(null);
        this.enCours.set(false);
        this.horsLigne.garder('veille', { veille: v, lue_le: this.lueLe() }).catch(() => {});
      },
      error: async (e) => {
        this.enCours.set(false);
        if (HorsLigneService.estHorsLigne(e)) {
          const copie = await this.horsLigne.relire<{ veille: VeilleTerrain; lue_le: string }>('veille').catch(() => null);
          if (copie && !this.veille()) { this.veille.set(copie.valeur.veille); this.lueLe.set(copie.valeur.lue_le); }
          this.erreur.set('Pas de réseau : veille non actualisée.');
        } else {
          this.erreur.set("La veille n'a pas pu être lue.");
        }
      },
    });
  }
}
