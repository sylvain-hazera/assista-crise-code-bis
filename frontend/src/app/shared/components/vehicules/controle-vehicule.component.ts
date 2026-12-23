import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';

import {
  DispositifService, FormulaireControle, MomentControle, PointChecklist, Resultat,
} from '../../../services/dispositif.service';
import { jourLocal } from '../../utils/jour-local';

interface Reponse { resultat: Resultat; quantite: number | null; commentaire: string; photo: File | null; scelle: string; peremption: string }

/**
 * Le contrôle avant départ d'un véhicule (16/12/2026), le même sur le site et sur /terrain :
 * la liste du modèle, point par point, puis une signature (le nom tapé). Le serveur crée une
 * anomalie par point non conforme ; sur un point bloquant, le véhicule devient indisponible.
 *
 * Fait pour le pouce : trois gros boutons par point, la quantité à compter pré-remplie avec ce
 * que le stock croit être à bord, une photo facultative prise avec l'appareil.
 */
@Component({
  selector: 'app-controle-vehicule',
  standalone: true,
  imports: [FormsModule],
  template: `
    @if (!formulaire) {
      <p class="aide">Chargement de la liste…</p>
    } @else if (!formulaire.points.length) {
      <p class="aide">Ce modèle de véhicule n'a pas encore de liste de vérification. Le bureau la crée
        dans « Dispositifs et véhicules », onglet Véhicules.</p>
    } @else {
      <form class="controle" (ngSubmit)="envoyer()">
        <p class="aide">{{ formulaire.vehicule.indicatif }}@if (section) { · {{ section }} seul } · liste v{{ formulaire.version }} ·
          {{ faits }} / {{ formulaire.points.length }} point(s) vérifié(s)</p>
        @if (!section) {
          <div class="moments" role="group" aria-label="Quel contrôle ?">
            @for (m of moments; track m.code) {
              <button type="button" [class.actif]="moment === m.code" [attr.aria-pressed]="moment === m.code" (click)="moment = m.code">{{ m.libelle }}</button>
            }
          </div>
        }
        @for (groupe of sections; track groupe.nom) {
          @if (groupe.nom) { <h3>{{ groupe.nom }}</h3> }
          @if (formulaire.rangements?.[groupe.nom]; as photo) {
            <details class="rangement"><summary>Comment c'est rangé</summary>
              <img [src]="photo" [alt]="'Rangement de référence : ' + groupe.nom" loading="lazy"></details>
          }
          @for (p of groupe.points; track p.id) {
            <div class="point" [class.ko]="reponses[p.id!].resultat !== 'OK'" [class.fait]="vus.has(p.id!)">
              <div class="libelle">{{ p.libelle }}
                @if (p.bloquant) { <span class="bloquant" title="Un défaut interdit le départ">bloquant</span> }
                @if (p.type === 'QUANTITE') {
                  <small>attendu : {{ p.quantite_attendue }}@if (p.a_bord !== null && p.a_bord !== undefined) { · le stock dit {{ p.a_bord }} à bord }</small>
                }
                @if (p.perime) { <small class="alerte-scelle">{{ p.perime }} périmé(s) à bord : à remplacer (Réarmer)</small> }
                @else if (p.peremption) { <small>première péremption à bord : {{ p.peremption.split('-').reverse().join('/') }}</small> }
              </div>
              @switch (p.type) {
                @case ('PEREMPTION') {
                  <div class="choix">
                    <input type="date" [(ngModel)]="reponses[p.id!].peremption" [name]="'d' + p.id"
                           (ngModelChange)="reponses[p.id!].resultat = 'OK'; vus.add(p.id!)" [attr.aria-label]="'Première date de péremption vue : ' + p.libelle">
                    <button type="button" class="mauvais" [class.actif]="reponses[p.id!].resultat === 'ABSENT'" (click)="choisir(p, 'ABSENT')">Absent</button>
                  </div>
                  <small>La date la plus proche vue sur les boîtes.@if (perimee(reponses[p.id!].peremption)) { <strong class="alerte-scelle"> Périmé : à remplacer avant de partir.</strong> }</small>
                }
                @case ('SCELLE') {
                  <div class="choix">
                    <input [(ngModel)]="reponses[p.id!].scelle" [name]="'s' + p.id" placeholder="n° du scellé" autocomplete="off"
                           (ngModelChange)="reponses[p.id!].resultat = 'OK'; vus.add(p.id!)" [attr.aria-label]="'Numéro du scellé : ' + p.libelle">
                    <button type="button" class="mauvais" [class.actif]="reponses[p.id!].resultat === 'DEFECTUEUX'" (click)="choisir(p, 'DEFECTUEUX')">Rompu</button>
                  </div>
                  @if (p.scelle_attendu) {
                    <small [class.alerte-scelle]="reponses[p.id!].scelle && reponses[p.id!].scelle !== p.scelle_attendu">
                      Posé : n° {{ p.scelle_attendu }}@if (reponses[p.id!].scelle && reponses[p.id!].scelle !== p.scelle_attendu) { — numéro différent : le sac a été ouvert }</small>
                  } @else { <small>Aucun scellé connu : ce numéro sera enregistré comme posé.</small> }
                }
                @case ('KILOMETRAGE') {
                  <input type="number" min="0" inputmode="numeric" [(ngModel)]="reponses[p.id!].quantite"
                         [name]="'km' + p.id" (ngModelChange)="vus.add(p.id!)" aria-label="Kilométrage au compteur">
                }
                @case ('QUANTITE') {
                  <div class="choix">
                    <input type="number" min="0" inputmode="numeric" [(ngModel)]="reponses[p.id!].quantite"
                           [name]="'q' + p.id" (ngModelChange)="vus.add(p.id!)" [attr.aria-label]="'Quantité trouvée : ' + p.libelle">
                    <button type="button" [class.actif]="vus.has(p.id!) && reponses[p.id!].resultat === 'OK'" (click)="choisir(p, 'OK')">Compté</button>
                    <button type="button" class="mauvais" [class.actif]="reponses[p.id!].resultat === 'DEFECTUEUX'" (click)="choisir(p, 'DEFECTUEUX')">Défectueux</button>
                  </div>
                }
                @default {
                  <div class="choix">
                    <button type="button" [class.actif]="vus.has(p.id!) && reponses[p.id!].resultat === 'OK'" (click)="choisir(p, 'OK')">
                      {{ p.type === 'ETAT' ? 'Bon état' : 'Présent' }}</button>
                    @if (p.type === 'PRESENCE') {
                      <button type="button" class="mauvais" [class.actif]="reponses[p.id!].resultat === 'ABSENT'" (click)="choisir(p, 'ABSENT')">Absent</button>
                    }
                    <button type="button" class="mauvais" [class.actif]="reponses[p.id!].resultat === 'DEFECTUEUX'" (click)="choisir(p, 'DEFECTUEUX')">
                      {{ p.type === 'ETAT' ? 'À reprendre' : 'Défectueux' }}</button>
                  </div>
                }
              }
              @if (reponses[p.id!].resultat !== 'OK') {
                <div class="detail">
                  <input [(ngModel)]="reponses[p.id!].commentaire" [name]="'c' + p.id" placeholder="Ce qui ne va pas">
                  <label class="photo">
                    <input type="file" accept="image/*" capture="environment" (change)="photo(p, $event)">
                    {{ reponses[p.id!].photo ? 'Photo prise ✓' : 'Ajouter une photo' }}
                  </label>
                </div>
              }
            </div>
          }
        }
        <label class="champ">Kilométrage (facultatif)
          @if (!aUnPointKm) {
            <input type="number" min="0" inputmode="numeric" [(ngModel)]="kilometrage" name="km">
          } @else { <small>relevé plus haut</small> }
        </label>
        <label class="champ">Remarque
          <textarea [(ngModel)]="commentaire" name="rem" rows="2"></textarea>
        </label>
        <label class="champ">Signature : votre nom
          <input [(ngModel)]="signeNom" name="sign" autocomplete="name" required>
        </label>
        @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
        <button type="submit" class="principal" [disabled]="envoi || faits < formulaire.points.length || !signeNom.trim()">
          Signer et valider le contrôle</button>
        @if (faits < formulaire.points.length) {
          <small class="aide">Vérifiez chaque point avant de signer.</small>
        }
      </form>
    }
  `,
  styles: [`
    .controle { display: flex; flex-direction: column; gap: .55rem; }
    h3 { margin: .6rem 0 0; font-size: .95rem; }
    .aide { color: var(--ac-text-muted, #5b6275); margin: 0; font-size: .88rem; }
    .point { display: flex; flex-direction: column; gap: .4rem; padding: .6rem .7rem; border-radius: 10px;
      border: 1px solid var(--ac-border, #dfe3ea); background: var(--ac-surface, #fff); }
    .point.fait { border-color: var(--ac-success, #15803d); }
    .point.ko { border-color: var(--ac-danger, #b42318); }
    .libelle { font-weight: 600; small { display: block; font-weight: 400; color: var(--ac-text-muted, #5b6275); } }
    .bloquant { font-size: .72rem; font-weight: 700; color: var(--ac-danger, #b42318); margin-left: .3rem; }
    .choix { display: flex; gap: .4rem; flex-wrap: wrap; align-items: center;
      input { width: 6rem; font: inherit; padding: .45rem; } }
    .choix button { flex: 1 1 6rem; min-height: 44px; border-radius: 8px; font: inherit; font-weight: 600; cursor: pointer;
      border: 1px solid var(--ac-border, #cfd5df); background: var(--ac-surface, #fff); color: inherit; }
    .choix button.actif { background: var(--ac-success, #15803d); border-color: var(--ac-success, #15803d); color: #fff; }
    .choix button.mauvais.actif { background: var(--ac-danger, #b42318); border-color: var(--ac-danger, #b42318); }
    .detail { display: flex; flex-wrap: wrap; gap: .4rem; input { flex: 1 1 12rem; font: inherit; padding: .4rem; } }
    .photo { display: inline-flex; align-items: center; gap: .3rem; cursor: pointer; font-size: .88rem;
      input { display: none; } }
    .champ { display: flex; flex-direction: column; gap: .2rem; font-weight: 600;
      input, textarea { font: inherit; font-weight: 400; padding: .45rem; } }
    .principal { min-height: 48px; border-radius: 10px; border: none; font: inherit; font-weight: 700; cursor: pointer;
      background: var(--ac-primary, #1d4ed8); color: #fff; }
    .principal:disabled { opacity: .5; cursor: default; }
    .erreur { color: var(--ac-danger, #b42318); margin: 0; }
    .moments { display: flex; gap: .3rem; flex-wrap: wrap;
      button { flex: 1 1 8rem; min-height: 40px; border-radius: 8px; border: 1px solid var(--ac-border, #cfd5df);
        background: var(--ac-surface, #fff); color: inherit; font: inherit; cursor: pointer; }
      button.actif { border-color: var(--ac-primary, #1d4ed8); color: var(--ac-primary, #1d4ed8); font-weight: 700; } }
    .rangement img { max-width: 100%; max-height: 260px; border-radius: 8px; margin-top: .3rem; }
    small.alerte-scelle { color: var(--ac-danger, #b42318); font-weight: 600; }
  `],
})
export class ControleVehiculeComponent implements OnChanges {
  @Input({ required: true }) vehiculeId = '';
  /** Un sac seul : sa section de la liste (le QR du sac). */
  @Input() section = '';
  /** Une crise (renfort) à rattacher au contrôle de départ ou de retour. */
  @Input() crise: string | null = null;
  @Output() termine = new EventEmitter<{ anomalies: number; bloquantes: number; recales?: string[] }>();

  formulaire: FormulaireControle | null = null;
  reponses: Record<string, Reponse> = {};
  vus = new Set<string>();
  moment: MomentControle = 'COURANT';

  perimee(date: string): boolean {
    // Comparée au jour de l'horloge locale (en UTC, le « jour » change à une autre heure).
    return !!date && date < jourLocal();
  }
  readonly moments: { code: MomentControle; libelle: string }[] = [
    { code: 'COURANT', libelle: 'Contrôle courant' }, { code: 'DEPART', libelle: 'Départ en renfort' },
    { code: 'RETOUR', libelle: 'Retour de renfort' },
  ];
  kilometrage: number | null = null;
  commentaire = '';
  signeNom = '';
  erreur = '';
  envoi = false;

  constructor(private service: DispositifService) {}

  ngOnChanges(): void {
    if (!this.vehiculeId) { return; }
    this.formulaire = null;
    this.service.formulaireControle(this.vehiculeId, this.section).subscribe({
      next: f => {
        this.formulaire = f;
        this.signeNom = this.signeNom || f.signe_nom;
        this.vus.clear();
        this.reponses = {};
        for (const p of f.points) {
          this.reponses[p.id!] = {
            resultat: 'OK', commentaire: '', photo: null, scelle: '', peremption: '',
            quantite: p.type === 'QUANTITE' ? (p.a_bord ?? p.quantite_attendue) : null,
          };
        }
      },
      error: err => this.erreur = err?.error?.error || err?.error?.detail || 'Véhicule introuvable.',
    });
  }

  get sections(): { nom: string; points: PointChecklist[] }[] {
    const groupes: { nom: string; points: PointChecklist[] }[] = [];
    for (const p of this.formulaire?.points ?? []) {
      const g = groupes.find(x => x.nom === p.section);
      if (g) { g.points.push(p); } else { groupes.push({ nom: p.section, points: [p] }); }
    }
    return groupes;
  }

  get faits(): number { return this.vus.size; }
  get aUnPointKm(): boolean { return !!this.formulaire?.points.some(p => p.type === 'KILOMETRAGE'); }

  choisir(p: PointChecklist, resultat: Resultat): void {
    this.reponses[p.id!].resultat = resultat;
    this.vus.add(p.id!);
  }

  photo(p: PointChecklist, evenement: Event): void {
    const fichier = (evenement.target as HTMLInputElement).files?.[0] ?? null;
    this.reponses[p.id!].photo = fichier;
  }

  envoyer(): void {
    const f = this.formulaire;
    if (!f || this.envoi || this.faits < f.points.length || !this.signeNom.trim()) { return; }
    const photos: Record<string, File> = {};
    const reponses = f.points.map(p => {
      const r = this.reponses[p.id!];
      if (r.photo) { photos[p.id!] = r.photo; }
      return { point: p.id, resultat: r.resultat, quantite: r.quantite, commentaire: r.commentaire,
               ...(p.type === 'SCELLE' ? { scelle: r.scelle.trim() } : {}),
               ...(p.type === 'PEREMPTION' && r.peremption ? { peremption: r.peremption } : {}) };
    });
    this.envoi = true;
    this.erreur = '';
    this.service.envoyerControle(this.vehiculeId, {
      reponses, signe_nom: this.signeNom.trim(), kilometrage: this.kilometrage, commentaire: this.commentaire,
      section: this.section, moment: this.section ? 'COURANT' : this.moment, crise: this.crise,
    }, photos).subscribe({
      next: r => { this.envoi = false; this.termine.emit({ anomalies: r.anomalies, bloquantes: r.bloquantes, recales: r.recales ?? [] }); },
      error: err => { this.envoi = false; this.erreur = err?.error?.error || "Le contrôle n'a pas pu être enregistré."; },
    });
  }
}
