import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { environment } from '../../../environments/environment';
import {
  CARBURANTS, DispositifService, InstitutionGeree, MaterielABord, ModeleDispositif, ModeleVehicule,
  PosteDispositif, Prevision, RoleExige, TitreRef, Vehicule, versEnvoi, GENRES_MOYEN, GenreMoyen } from '../../services/dispositif.service';
import { AssociationService } from '../../services/association.service';
import { PointTypeService } from '../../services/point-type.service';
import { PointType } from '../../shared/models/point-operationnel.model';
import { SuiviVehiculeComponent } from '../../shared/components/vehicules/suivi-vehicule.component';
import { DotationsComponent } from './dotations.component';
import { GardeParcComponent } from './garde-parc.component';
import { ChecklistEditeurComponent } from '../../shared/components/vehicules/checklist-editeur.component';
import { ouvrirPiece } from '../../shared/utils/ouvrir-piece';

type Onglet = 'prevision' | 'dispositifs' | 'vehicules' | 'garde' | 'dotations';

interface BrouillonDispositif {
  id?: string;
  nom: string;
  description: string;
  h24: boolean;
  heure_ouverture: string;
  heure_fermeture: string;
  duree_minimale_heures: number | null;
  postes: PosteDispositif[];
}

interface BrouillonModeleVehicule {
  id?: string;
  genre: GenreMoyen;
  nom: string;
  places: number | null;
  caracteristiques: string;
  equipage: RoleExige[];
}

/** La fiche d'un véhicule en cours de saisie. `nouveauModele` : nom d'un modèle à créer à la
 * volée, quand l'institution n'en a encore aucun qui convienne. */
interface FicheVehicule {
  id?: string;
  modele: string;
  nouveauModele: string;
  indicatif: string;
  immatriculation: string;
  marque: string;
  modele_constructeur: string;
  carburant: string;
  date_mise_en_circulation: string;
  kilometrage: number | null;
  echeance_controle_technique: string;
  echeance_assurance: string;
  remarque: string;
  base: string;
  nouveauLocal: string;
}

/**
 * Dispositifs, véhicules et prévision (16/12/2026).
 *
 * Demande de Sylvain après lecture de ResOp : « combien de dispositifs puis-je armer ? ». Trois
 * onglets :
 * - **Prévision** : un modèle, une période ou une manifestation ; le serveur rend, ouverture par
 *   ouverture, les dispositifs complets, avec relèves, et ce qui manque (core/prevision_dispositifs.py) ;
 * - **Dispositifs** : les modèles — postes × multiplicateur, personnel et véhicules de chaque
 *   poste, plage d'ouverture (H24 ou horaires du jour) ;
 * - **Véhicules** : les modèles de l'institution et leur équipage, puis le parc, véhicule par
 *   véhicule, avec ses indisponibilités.
 */
@Component({
  selector: 'app-dispositifs',
  standalone: true,
  imports: [CommonModule, FormsModule, SuiviVehiculeComponent, ChecklistEditeurComponent, GardeParcComponent, DotationsComponent, RouterLink],
  templateUrl: './dispositifs.component.html',
  styleUrl: './dispositifs.component.scss',
})
export class DispositifsComponent implements OnInit {
  onglet: Onglet = 'prevision';
  institutions: InstitutionGeree[] = [];
  institution: InstitutionGeree | null = null;

  titres: TitreRef[] = [];
  typesPoints: PointType[] = [];
  dispositifs: ModeleDispositif[] = [];
  modelesVehicule: ModeleVehicule[] = [];
  parc: Vehicule[] = [];
  manifestations: { id: string; titre: string; debut: string; fin: string }[] = [];

  // Prévision
  dispositifPrevu = '';
  modePeriode: 'dates' | 'manifestation' = 'dates';
  debut = this.jour(1);
  fin = this.jour(1);
  manifestationChoisie = '';
  plageAutre = false;
  heureOuverture = '';
  heureFermeture = '';
  prevision: Prevision | null = null;

  // Édition
  brouillon: BrouillonDispositif | null = null;
  brouillonVehicule: BrouillonModeleVehicule | null = null;
  fiche: FicheVehicule | null = null;
  /** Les sites : les locaux de l'institution, où stationnent les véhicules. */
  locaux: { id: string; nom: string }[] = [];
  filtreLocal = '';
  readonly genres = GENRES_MOYEN;

  /** Le genre du modèle choisi sur la fiche : une valise n'a ni compteur ni contrôle technique. */
  genreDe(modele: string | null | undefined): GenreMoyen {
    return this.modelesVehicule.find(m => m.id === modele)?.genre ?? 'VEHICULE';
  }

  libelleGenre(g: GenreMoyen | undefined): string {
    return GENRES_MOYEN.find(x => x.code === (g ?? 'VEHICULE'))?.libelle ?? 'Véhicule';
  }

  /** Le QR du local, à imprimer et coller à la porte (ouvre /terrain/local/…). */
  etiquetteLocal(): void {
    this.service.etiquetteLocal(this.filtreLocal).subscribe({
      next: b => { ouvrirPiece(b, 'etiquette-local'); },
      error: () => this.erreur = 'Étiquette indisponible.',
    });
  }
  checklistPour: string | null = null;
  suiviPour: string | null = null;
  readonly carburants = CARBURANTS;
  /** Le véhicule dont on regarde le matériel à bord, et ce qui y est. */
  materielPour: string | null = null;
  materiel: MaterielABord | null = null;
  chargement = { article: '', designation: '', unite: 'unité', categorie: '', quantite: 1, depuis: '', lot: '', date_peremption: '' };
  dechargement: { article: string; quantite: number; vers: string; motif: string } | null = null;
  indispoPour: string | null = null;
  indispo = { debut: '', fin: '', motif: 'MAINTENANCE', commentaire: '' };

  enCours = false;
  erreur = '';
  succes = '';

  constructor(
    private service: DispositifService,
    private associationService: AssociationService,
    private pointTypeService: PointTypeService,
    private http: HttpClient,
    private route: ActivatedRoute,
  ) {}

  ngOnInit(): void {
    const onglet = this.route?.snapshot?.queryParamMap?.get('onglet') as Onglet | null;
    if (onglet && ['prevision', 'dispositifs', 'vehicules', 'garde', 'dotations'].includes(onglet)) { this.onglet = onglet; }
    this.associationService.getCatalogueQualifications().subscribe({
      next: c => this.titres = c.filter(q => q.actif).map(q => ({ id: q.id, nom: q.nom })),
      error: () => this.titres = [],
    });
    this.pointTypeService.getAll().subscribe({ next: t => this.typesPoints = t, error: () => this.typesPoints = [] });
    this.service.institutions().subscribe({
      next: liste => {
        this.institutions = liste;
        this.institution = liste.find(i => i.peut_gerer) ?? liste[0] ?? null;
        this.charger();
      },
      error: () => this.erreur = 'Impossible de charger vos institutions.',
    });
  }

  private jour(decalage: number): string {
    const d = new Date(Date.now() + decalage * 86400000);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }

  get peutGerer(): boolean { return !!this.institution?.peut_gerer; }

  choisirInstitution(id: string): void {
    this.institution = this.institutions.find(i => i.id === id) ?? null;
    this.prevision = null;
    this.brouillon = null;
    this.brouillonVehicule = null;
    this.charger();
  }

  charger(): void {
    const id = this.institution?.id;
    if (!id) { return; }
    // La réponse d'une institution quittée entre-temps ne s'affiche pas sous celle qui est choisie.
    const courante = <T>(suite: (valeur: T) => void) => (valeur: T) => { if (this.institution?.id === id) { suite(valeur); } };
    this.service.dispositifs(id).subscribe({
      next: courante(d => {
        this.dispositifs = d;
        if (!d.find(x => x.id === this.dispositifPrevu)) { this.dispositifPrevu = d.find(x => x.actif)?.id ?? ''; }
      }),
      error: courante(() => this.dispositifs = []),
    });
    this.service.modelesVehicule(id).subscribe({ next: courante(m => this.modelesVehicule = m), error: courante(() => this.modelesVehicule = []) });
    this.service.vehicules(id).subscribe({ next: courante(v => this.parc = v), error: courante(() => this.parc = []) });
    this.service.locaux(id).subscribe({ next: courante(l => this.locaux = l), error: courante(() => this.locaux = []) });
    this.http.get<{ manifestations: { id: string; institution: string; titre: string; debut: string; fin: string; statut: string }[] }>(
      `${environment.apiUrl}/manifestations/`).subscribe({
      next: courante(r => this.manifestations = (r.manifestations ?? [])
        .filter(m => m.institution === id && m.statut !== 'ANNULEE' && new Date(m.fin) > new Date())),
      error: courante(() => this.manifestations = []),
    });
  }

  private echec(err: any, defaut: string): void {
    const e = err?.error;
    this.erreur = e?.error || e?.detail || (e && typeof e === 'object'
      ? Object.values(e).flat().filter(v => typeof v === 'string').join(' ') : '') || defaut;
    this.succes = '';
    this.enCours = false;
  }

  private ok(message: string): void {
    this.succes = message;
    this.erreur = '';
    this.enCours = false;
  }

  // ── Prévision ──────────────────────────────────────────────────────────────────────

  get dispositifPrevuObjet(): ModeleDispositif | undefined {
    return this.dispositifs.find(d => d.id === this.dispositifPrevu);
  }

  prevoir(): void {
    if (!this.dispositifPrevu) { return; }
    const criteres: Record<string, string> = this.modePeriode === 'manifestation'
      ? { manifestation: this.manifestationChoisie }
      : { debut: this.debut, fin: this.fin || this.debut };
    if (this.modePeriode === 'dates' && this.plageAutre) {
      criteres['h24'] = 'false';
      criteres['heure_ouverture'] = this.heureOuverture;
      criteres['heure_fermeture'] = this.heureFermeture;
    }
    this.enCours = true;
    this.service.prevoir(this.dispositifPrevu, criteres).subscribe({
      next: p => { this.prevision = p; this.ok(''); },
      error: err => { this.prevision = null; this.echec(err, 'Prévision impossible.'); },
    });
  }

  plageDuModele(d: ModeleDispositif | undefined): string {
    if (!d) { return ''; }
    if (d.h24) { return 'H24'; }
    return `de ${(d.heure_ouverture ?? '').slice(0, 5)} à ${(d.heure_fermeture ?? '').slice(0, 5)}`;
  }

  // ── Dispositifs ────────────────────────────────────────────────────────────────────

  nouveauDispositif(): void {
    this.brouillon = {
      nom: '', description: '', h24: true, heure_ouverture: '', heure_fermeture: '', duree_minimale_heures: null,
      postes: [this.posteVide()],
    };
  }

  modifierDispositif(d: ModeleDispositif): void {
    this.brouillon = {
      id: d.id, nom: d.nom, description: d.description, h24: d.h24,
      heure_ouverture: (d.heure_ouverture ?? '').slice(0, 5), heure_fermeture: (d.heure_fermeture ?? '').slice(0, 5),
      duree_minimale_heures: d.duree_minimale_heures,
      postes: d.postes_detail.map(p => ({
        nom: p.nom, multiplicateur: p.multiplicateur, type_point: p.type_point,
        besoins: p.besoins.map(b => ({ role: b.role, nombre: b.nombre, qualifications: [...b.qualifications] })),
        vehicules: p.vehicules.map(v => ({ modele: v.modele, nombre: v.nombre })),
      })),
    };
  }

  posteVide(): PosteDispositif {
    return { nom: '', multiplicateur: 1, type_point: null, besoins: [{ role: '', nombre: 1, qualifications: [] }], vehicules: [] };
  }

  ajouterPoste(): void { this.brouillon?.postes.push(this.posteVide()); }
  retirerPoste(i: number): void { this.brouillon?.postes.splice(i, 1); }
  ajouterBesoin(p: PosteDispositif): void { p.besoins.push({ role: '', nombre: 1, qualifications: [] }); }
  ajouterVehiculePoste(p: PosteDispositif): void {
    p.vehicules.push({ modele: this.modelesVehicule.find(m => m.actif)?.id ?? '', nombre: 1 });
  }

  ajouterTitre(r: RoleExige, id: string): void {
    const titre = this.titres.find(t => t.id === id);
    if (titre && !r.qualifications.some(q => q.id === id)) { r.qualifications.push(titre); }
  }
  retirerTitre(r: RoleExige, id: string): void { r.qualifications = r.qualifications.filter(q => q.id !== id); }
  titresAjoutables(r: RoleExige): TitreRef[] {
    return this.titres.filter(t => !r.qualifications.some(q => q.id === t.id));
  }

  /** Ce qu'exige un dispositif, calculé sur le brouillon : le même total que le serveur. */
  get effectifBrouillon(): number {
    if (!this.brouillon) { return 0; }
    return this.brouillon.postes.reduce((total, p) => {
      const personnel = p.besoins.reduce((n, b) => n + (+b.nombre || 0), 0);
      const equipage = p.vehicules.reduce((n, v) => {
        const m = this.modelesVehicule.find(x => x.id === v.modele);
        return n + (+v.nombre || 0) * (m?.equipage_detail.reduce((k, r) => k + r.nombre, 0) ?? 0);
      }, 0);
      return total + (+p.multiplicateur || 1) * (personnel + equipage);
    }, 0);
  }

  enregistrerDispositif(): void {
    const b = this.brouillon;
    if (!b || !this.institution) { return; }
    const corps = {
      institution: this.institution.id, nom: b.nom, description: b.description, h24: b.h24,
      heure_ouverture: b.h24 ? null : b.heure_ouverture || null,
      heure_fermeture: b.h24 ? null : b.heure_fermeture || null,
      duree_minimale_heures: b.duree_minimale_heures || null,
      postes: b.postes.map(p => ({
        nom: p.nom, multiplicateur: p.multiplicateur, type_point: p.type_point || null,
        besoins: versEnvoi(p.besoins.filter(x => x.role.trim())),
        vehicules: p.vehicules.filter(v => v.modele).map(v => ({ modele: v.modele, nombre: v.nombre })),
      })),
    };
    this.enCours = true;
    this.service.enregistrerDispositif(corps, b.id).subscribe({
      next: d => {
        this.brouillon = null;
        this.dispositifPrevu = this.dispositifPrevu || d.id;
        this.ok(`« ${d.nom} » enregistré : ${d.resume.personnes} personne(s) par dispositif.`);
        this.charger();
      },
      error: err => this.echec(err, 'Enregistrement impossible.'),
    });
  }

  supprimerDispositif(d: ModeleDispositif): void {
    if (!confirm(`Supprimer le modèle « ${d.nom} » ?`)) { return; }
    this.service.supprimerDispositif(d.id).subscribe({
      next: () => { this.ok(`« ${d.nom} » supprimé.`); this.charger(); },
      error: err => this.echec(err, 'Suppression impossible.'),
    });
  }

  // ── Véhicules ──────────────────────────────────────────────────────────────────────

  nouveauModeleVehicule(): void {
    this.brouillonVehicule = { genre: 'VEHICULE', nom: '', places: null, caracteristiques: '', equipage: [{ role: 'Conducteur', nombre: 1, qualifications: [] }] };
  }

  modifierModeleVehicule(m: ModeleVehicule): void {
    this.brouillonVehicule = {
      id: m.id, genre: m.genre ?? 'VEHICULE', nom: m.nom, places: m.places, caracteristiques: m.caracteristiques.join(', '),
      equipage: m.equipage_detail.map(r => ({ role: r.role, nombre: r.nombre, qualifications: [...r.qualifications] })),
    };
  }

  enregistrerModeleVehicule(): void {
    const b = this.brouillonVehicule;
    if (!b || !this.institution) { return; }
    const corps = {
      institution: this.institution.id, genre: b.genre, nom: b.nom, places: b.places || null,
      caracteristiques: b.caracteristiques.split(',').map(c => c.trim()).filter(Boolean),
      equipage: versEnvoi(b.equipage.filter(r => r.role.trim())),
    };
    this.enCours = true;
    this.service.enregistrerModeleVehicule(corps, b.id).subscribe({
      next: m => { this.brouillonVehicule = null; this.ok(`Modèle « ${m.nom} » enregistré.`); this.charger(); },
      error: err => this.echec(err, 'Enregistrement impossible.'),
    });
  }

  supprimerModeleVehicule(m: ModeleVehicule): void {
    if (!confirm(`Retirer le modèle « ${m.nom} » ?`)) { return; }
    this.service.supprimerModeleVehicule(m.id).subscribe({
      next: () => { this.ok(m.vehicules ? `« ${m.nom} » retiré : ses véhicules restent au parc.` : `« ${m.nom} » supprimé.`); this.charger(); },
      error: err => this.echec(err, 'Suppression impossible.'),
    });
  }

  nouvelleFiche(): void {
    const modele = this.modelesVehicule.find(m => m.actif)?.id ?? '';
    this.fiche = {
      modele: modele || '__nouveau', nouveauModele: '', indicatif: '', immatriculation: '', marque: '', modele_constructeur: '',
      carburant: '', date_mise_en_circulation: '', kilometrage: null, echeance_controle_technique: '',
      echeance_assurance: '', remarque: '', base: this.filtreLocal, nouveauLocal: '',
    };
  }

  modifierFiche(v: Vehicule): void {
    this.fiche = {
      id: v.id, modele: v.modele, nouveauModele: '', indicatif: v.indicatif, immatriculation: v.immatriculation,
      marque: v.marque, modele_constructeur: v.modele_constructeur, carburant: v.carburant,
      date_mise_en_circulation: v.date_mise_en_circulation ?? '', kilometrage: v.kilometrage,
      echeance_controle_technique: v.echeance_controle_technique ?? '', echeance_assurance: v.echeance_assurance ?? '',
      remarque: v.remarque, base: v.base ?? '', nouveauLocal: '',
    };
  }

  get fichePrete(): boolean {
    const f = this.fiche;
    return !!f && !!f.indicatif.trim() && (f.modele === '__nouveau' ? !!f.nouveauModele.trim() : !!f.modele);
  }

  enregistrerFiche(): void {
    const f = this.fiche;
    if (!f || !this.institution || !this.fichePrete) { return; }
    const institution = this.institution.id;
    const envoyer = (modele: string, base: string | null = f.base === '__nouveau' ? null : (f.base || null)) => {
      const corps = {
        base,
        institution, modele, indicatif: f.indicatif.trim(), immatriculation: f.immatriculation.trim(),
        marque: f.marque.trim(), modele_constructeur: f.modele_constructeur.trim(), carburant: f.carburant,
        date_mise_en_circulation: f.date_mise_en_circulation || null, kilometrage: f.kilometrage ?? null,
        echeance_controle_technique: f.echeance_controle_technique || null,
        echeance_assurance: f.echeance_assurance || null, remarque: f.remarque,
      };
      this.service.enregistrerVehicule(corps, f.id).subscribe({
        next: v => { this.fiche = null; this.ok(f.id ? `Fiche de ${v.indicatif} enregistrée.` : `${v.indicatif} ajouté au parc.`); this.charger(); },
        error: err => this.echec(err, 'Enregistrement impossible.'),
      });
    };
    this.enCours = true;
    if (f.base === '__nouveau' && f.nouveauLocal.trim()) {
      // Le local naît avec la fiche, puis on reprend avec son identifiant.
      const nom = f.nouveauLocal.trim();
      this.service.creerLocal(institution, nom).subscribe({
        next: l => { this.locaux = l; f.base = l.find(x => x.nom === nom)?.id ?? ''; f.nouveauLocal = ''; this.enCours = false; this.enregistrerFiche(); },
        error: err => this.echec(err, 'Création du local impossible.'),
      });
      return;
    }
    if (f.modele === '__nouveau') {
      // Le modèle naît avec le véhicule ; son équipage se précise ensuite (« Modifier »).
      this.service.enregistrerModeleVehicule({ institution, nom: f.nouveauModele.trim(), caracteristiques: [], equipage: [] }).subscribe({
        next: m => envoyer(m.id),
        error: err => this.echec(err, 'Création du modèle impossible.'),
      });
    } else {
      envoyer(f.modele);
    }
  }

  // ── Matériel à bord ────────────────────────────────────────────────────────────────

  basculerMateriel(v: Vehicule): void {
    if (this.materielPour === v.id) { this.materielPour = null; this.materiel = null; return; }
    this.materielPour = v.id;
    this.materiel = null;
    this.dechargement = null;
    this.chargement = { article: '', designation: '', unite: 'unité', categorie: '', quantite: 1, depuis: '', lot: '', date_peremption: '' };
    this.service.materiel(v.id).subscribe({
      next: m => this.materiel = m,
      error: err => this.echec(err, 'Matériel illisible.'),
    });
  }

  get chargementPret(): boolean {
    const c = this.chargement;
    return +c.quantite > 0 && (c.article === '__nouveau' ? !!c.designation.trim() : !!c.article);
  }

  chargerMateriel(v: Vehicule): void {
    const c = this.chargement;
    if (!this.chargementPret) { return; }
    const corps: Record<string, unknown> = { quantite: c.quantite, lot: c.lot, date_peremption: c.date_peremption || null };
    if (c.article === '__nouveau') {
      Object.assign(corps, { designation: c.designation.trim(), unite: c.unite.trim() || 'unité', categorie: c.categorie });
    } else {
      corps['article'] = c.article;
    }
    if (c.depuis) { corps['depuis'] = c.depuis; }
    this.enCours = true;
    this.service.chargerMateriel(v.id, corps).subscribe({
      next: m => {
        this.materiel = m;
        this.chargement = { ...this.chargement, article: '', designation: '', quantite: 1, lot: '', date_peremption: '' };
        this.ok(`Matériel chargé dans ${v.indicatif}.`);
        this.rafraichirCompte(v.id, m);
      },
      error: err => this.echec(err, 'Chargement impossible.'),
    });
  }

  ouvrirDechargement(article: string): void {
    this.dechargement = this.dechargement?.article === article ? null : { article, quantite: 1, vers: '', motif: '' };
  }

  decharger(v: Vehicule): void {
    const d = this.dechargement;
    if (!d) { return; }
    const corps: Record<string, unknown> = { article: d.article, quantite: d.quantite };
    if (d.vers) { corps['vers'] = d.vers; } else { corps['motif'] = d.motif; }
    this.enCours = true;
    this.service.dechargerMateriel(v.id, corps).subscribe({
      next: m => { this.materiel = m; this.dechargement = null; this.ok(`Matériel déchargé de ${v.indicatif}.`); this.rafraichirCompte(v.id, m); },
      error: err => this.echec(err, 'Déchargement impossible.'),
    });
  }

  private rafraichirCompte(id: string, m: MaterielABord): void {
    this.parc = this.parc.map(x => x.id === id ? { ...x, materiel_a_bord: m.lignes.length } : x);
  }

  get parcAffiche(): Vehicule[] {
    return this.filtreLocal ? this.parc.filter(v => v.base === this.filtreLocal) : this.parc;
  }

  suiviChange(message: string): void {
    if (message) { this.ok(message); }
    const id = this.institution?.id;
    if (id) { this.service.vehicules(id).subscribe({ next: v => this.parc = v }); }
  }

  checklistEnregistree(version: number): void {
    this.ok(`Liste de vérification enregistrée (version ${version}).`);
    const id = this.institution?.id;
    if (id) { this.service.modelesVehicule(id).subscribe({ next: m => this.modelesVehicule = m }); }
  }

  libelleCarburant(code: string): string { return this.carburants.find(c => c.code === code)?.libelle ?? ''; }

  retirerVehicule(v: Vehicule): void {
    if (!confirm(`Retirer ${v.indicatif} du parc ?`)) { return; }
    this.service.supprimerVehicule(v.id).subscribe({
      next: () => { this.ok(`${v.indicatif} retiré du parc.`); this.charger(); },
      error: err => this.echec(err, 'Retrait impossible.'),
    });
  }

  ouvrirIndispo(v: Vehicule): void {
    this.indispoPour = this.indispoPour === v.id ? null : v.id;
    this.indispo = { debut: '', fin: '', motif: 'MAINTENANCE', commentaire: '' };
  }

  enregistrerIndispo(v: Vehicule): void {
    if (!this.indispo.debut) { return; }
    const corps = {
      debut: new Date(this.indispo.debut).toISOString(),
      fin: this.indispo.fin ? new Date(this.indispo.fin).toISOString() : null,
      motif: this.indispo.motif, commentaire: this.indispo.commentaire,
    };
    this.service.ajouterIndisponibilite(v.id, corps).subscribe({
      next: maj => { this.parc = this.parc.map(x => x.id === maj.id ? maj : x); this.indispoPour = null; this.ok(`${v.indicatif} : indisponibilité enregistrée.`); },
      error: err => this.echec(err, 'Enregistrement impossible.'),
    });
  }

  retirerIndispo(v: Vehicule, id: string): void {
    if (!confirm(`Retirer cette indisponibilité de ${v.indicatif} ? Il redevient engageable sur cette période.`)) return;
    this.service.retirerIndisponibilite(v.id, id).subscribe({
      next: maj => { this.parc = this.parc.map(x => x.id === maj.id ? maj : x); this.ok(`${v.indicatif} : indisponibilité retirée.`); },
      error: err => this.echec(err, 'Retrait impossible.'),
    });
  }

  equipageResume(m: ModeleVehicule): string {
    return m.equipage_detail.map(r => `${r.role} ×${r.nombre}`
      + (r.qualifications.length ? ` (${r.qualifications.map(q => q.nom.split(' — ')[0]).join(' + ')})` : '')).join(', ') || 'Équipage libre';
  }

  titreCourt(nom: string): string { return nom.split(' — ')[0]; }
}
