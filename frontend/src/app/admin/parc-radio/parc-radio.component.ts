import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';

import {
  FAMILLES_RADIO, GENRES_MATERIEL, MATERIEL_TYPE, MaterielRadio, PageParcRadio, ParcRadioService, lireErreur,
} from '../../services/parc-radio.service';
import { PlansCanauxComponent } from './plans-canaux.component';
import { SortiesRadioComponent } from './sorties-radio.component';

type Onglet = 'materiel' | 'plans' | 'sorties' | 'referents';

/**
 * Parc radio d'une association ou d'une institution (17/12/2026) : le matériel (portables,
 * mobiles, fixes, relais, batteries, chargeurs…), ses plans de canaux, ses sorties et retours
 * signés, et les référents transmissions désignés par le bureau.
 */
@Component({
  selector: 'app-parc-radio',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, PlansCanauxComponent, SortiesRadioComponent],
  templateUrl: './parc-radio.component.html',
  styleUrl: '../stocks/stocks.component.scss',
})
export class ParcRadioComponent implements OnInit, OnDestroy {
  readonly genres = GENRES_MATERIEL;
  readonly familles = FAMILLES_RADIO;
  readonly materielType = MATERIEL_TYPE;

  page: PageParcRadio | null = null;
  institution = '';
  onglet: Onglet = 'materiel';
  manifestation = '';
  recherche = '';
  genreFiltre = '';
  fiche: (Partial<MaterielRadio> & { nombre?: number }) | null = null;
  envoi = false;
  erreur = '';
  message = '';
  /** Étiquettes QR prêtes à imprimer : {id, designation, image}. */
  etiquettes: { id: string; designation: string; image: string }[] = [];

  constructor(private service: ParcRadioService, private route: ActivatedRoute) {}

  ngOnInit(): void {
    const q = this.route.snapshot.queryParamMap;
    const onglet = q.get('onglet') as Onglet | null;
    if (onglet && ['materiel', 'plans', 'sorties', 'referents'].includes(onglet)) this.onglet = onglet;
    this.manifestation = q.get('manifestation') ?? '';
    this.institution = q.get('institution') ?? '';
    this.charger();
  }

  ngOnDestroy(): void { this.liberer(); }

  charger(): void {
    this.service.page(this.institution || undefined).subscribe({
      next: p => { this.page = p; this.institution = p.institution.id; },
      error: e => this.erreur = lireErreur(e, 'Le parc radio n’a pas pu être lu.'),
    });
  }

  changerInstitution(): void { this.page = null; this.fiche = null; this.charger(); }

  get affiches(): MaterielRadio[] {
    const cherche = this.recherche.trim().toLowerCase();
    return (this.page?.radios ?? []).filter(r =>
      (!this.genreFiltre || r.radio_genre === this.genreFiltre)
      && (!cherche || `${r.designation} ${r.numero} ${r.indicatif} ${r.lot} ${r.marque} ${r.modele} ${r.equipe_nom} ${r.detenteur_nom}`
        .toLowerCase().includes(cherche)));
  }

  get lots(): string[] { return [...new Set((this.page?.radios ?? []).map(r => r.lot).filter(Boolean))].sort(); }
  get aReprogrammer(): number { return (this.page?.radios ?? []).filter(r => r.a_jour === false && r.etat !== 'REFORME').length; }
  get enPanne(): number { return (this.page?.radios ?? []).filter(r => r.etat === 'EN_PANNE').length; }
  get dehors(): number { return (this.page?.radios ?? []).filter(r => !!r.en_sortie).length; }

  estRadio(genre?: string): boolean { return !!this.genres.find(g => g.code === genre)?.radio; }
  licence(f: Partial<MaterielRadio>): boolean {
    return (f.radio_familles ?? []).some(c => this.familles.find(x => x.code === c)?.licence);
  }
  typesDuGenre(genre?: string) { return this.materielType.filter(t => t.genre === genre); }

  nouveau(): void {
    this.message = ''; this.erreur = '';
    this.fiche = { radio_genre: 'PORTABLE', designation: '', radio_familles: [], etat: 'EN_SERVICE', nombre: 1, lot: '', numero: '',
                   marque: '', modele: '', indicatif: '', commentaire: '' };
  }

  modifier(r: MaterielRadio): void { this.message = ''; this.erreur = ''; this.fiche = { ...r, radio_familles: [...r.radio_familles] }; }

  appliquerType(designation: string): void {
    const t = this.materielType.find(x => x.designation === designation);
    if (!t || !this.fiche) return;
    this.fiche.designation = t.designation;
    this.fiche.radio_familles = [...t.familles];
  }

  basculerFamille(code: string): void {
    if (!this.fiche) return;
    const f = new Set(this.fiche.radio_familles ?? []);
    f.has(code) ? f.delete(code) : f.add(code);
    this.fiche.radio_familles = [...f];
  }

  enregistrer(): void {
    const f = this.fiche;
    if (!f || !f.designation?.trim() || this.envoi) return;
    this.envoi = true;
    const radio = this.estRadio(f.radio_genre);
    const corps: Record<string, unknown> = {
      institution: this.institution, designation: f.designation.trim(), radio_genre: f.radio_genre, numero: f.numero ?? '',
      marque: f.marque ?? '', modele: f.modele ?? '', indicatif: f.indicatif ?? '', lot: f.lot ?? '', etat: f.etat ?? 'EN_SERVICE',
      radio_familles: radio ? f.radio_familles ?? [] : [], dmr_id: radio ? f.dmr_id ?? null : null,
      plan_canaux: radio ? f.plan_canaux || null : null, equipe: f.equipe || null, vehicule: f.vehicule || null,
      depot: f.depot || null, detenteur: f.detenteur || null, date_acquisition: f.date_acquisition || null,
      commentaire: f.commentaire ?? '',
    };
    const fin = (texte: string) => { this.envoi = false; this.fiche = null; this.message = texte; this.erreur = ''; this.charger(); };
    const echec = (e: unknown) => { this.envoi = false; this.erreur = lireErreur(e, 'Le matériel n’a pas pu être enregistré.'); };
    if (f.id) {
      this.service.modifier(f.id, corps).subscribe({ next: r => fin(`${r.designation} : fiche mise à jour.`), error: echec });
    } else {
      this.service.ajouter({ ...corps, nombre: f.nombre || 1 }).subscribe({
        next: r => fin(Array.isArray(r) ? `${r.length} exemplaires ajoutés au parc.` : `${r.designation} ajouté au parc.`),
        error: echec,
      });
    }
  }

  /** Un geste d'une ligne est parti et attend sa réponse : le suivant patiente. */
  private gesteEnCours = false;

  programmee(r: MaterielRadio): void {
    if (this.gesteEnCours) return;
    this.gesteEnCours = true;
    this.service.programmee(r.id).subscribe({
      next: () => { this.gesteEnCours = false; this.message = `${r.designation} : programmée avec la version en cours du plan.`; this.charger(); },
      error: e => { this.gesteEnCours = false; this.erreur = lireErreur(e, 'La programmation n’a pas pu être notée.'); },
    });
  }

  supprimer(r: MaterielRadio): void {
    if (!confirm(`Retirer « ${r.designation} » du parc ?`)) return;
    this.service.supprimer(r.id).subscribe({
      next: () => { this.message = `${r.designation} retiré du parc.`; this.charger(); },
      error: e => this.erreur = lireErreur(e, 'Ce matériel n’a pas pu être retiré.'),
    });
  }

  /** Prépare les étiquettes QR du matériel affiché, puis ouvre l'impression. */
  imprimerEtiquettes(liste: MaterielRadio[] = this.affiches): void {
    this.liberer();
    const a_faire = liste.slice(0, 80);
    let restants = a_faire.length;
    if (!restants) return;
    for (const r of a_faire) {
      this.service.etiquette(r.id).subscribe({
        next: blob => {
          this.etiquettes.push({ id: r.id, designation: r.designation, image: URL.createObjectURL(blob) });
          if (--restants === 0) setTimeout(() => window.print(), 300);
        },
        error: () => { if (--restants === 0 && this.etiquettes.length) setTimeout(() => window.print(), 300); },
      });
    }
  }

  private liberer(): void {
    this.etiquettes.forEach(e => URL.revokeObjectURL(e.image));
    this.etiquettes = [];
  }

  designerReferent(contact: string, referent: boolean): void {
    if (this.gesteEnCours) { this.charger(); return; }     // la case revient à l'état enregistré
    this.gesteEnCours = true;
    this.service.referent(contact, referent).subscribe({
      next: () => { this.gesteEnCours = false; this.message = referent ? 'Référent transmissions désigné.' : 'Référent transmissions retiré.'; this.charger(); },
      error: e => { this.gesteEnCours = false; this.erreur = lireErreur(e, 'Le référent n’a pas pu être enregistré.'); this.charger(); },
    });
  }

  pastille(r: MaterielRadio): string { return r.etat === 'EN_PANNE' ? 'rouge' : r.etat === 'REFORME' ? '' : 'verte'; }
}
