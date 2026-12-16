import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';

import { Subject, debounceTime, distinctUntilChanged, switchMap } from 'rxjs';

import { environment } from '../../../environments/environment';
import { Commune, LocationService } from '../../services/location.service';
import { MinimapComponent } from '../../shared/components/common/minimap/minimap.component';
import { PointPickerComponent } from '../../shared/components/common/point-picker/point-picker.component';

export interface InscritPoste {
  id: string; utilisateur: string; nom: string; statut: string; inscrit_le: string; pointe_le: string | null;
}

export interface Poste {
  id: string; intitule: string; debut: string; fin: string; places: number; occupes: number; attente: number;
  /** Type de point du catalogue (PC de manifestation, point de signalisation, transit…) et position. */
  type_point?: string | null; type_point_libelle?: string; latitude?: number | null; longitude?: number | null;
  remarque: string; mon_statut: string | null; mon_rang_attente: number | null;
  /** Pour le bureau seulement. */
  inscrits?: InscritPoste[];
}

/** Une ligne du tableau « ce que l'association demande, ce que la commune accepte » (26/11/2026). */
export interface LignePartage {
  element: string; libelle: string; explication: string; reserve_mairie: boolean; origine: string | null;
  statut: string | null; statut_libelle: string; en_vigueur: boolean;
}

export interface PartageCommune {
  id: string; commune_code: string; mairie: string | null; invitation?: string; invitation_libelle?: string;
  lignes?: LignePartage[];
  ouvert: { contact?: { nom: string; telephone: string }; consignes?: string; arrete?: string;
            crises?: { id: string; nom: string }[]; pcs?: boolean;
            /** Répertoire de la commune (astreinte, élus) si la mairie l'a accepté : bureau et inscrits. */
            repertoire?: { categorie: string; nom: string; organisme: string; telephone: string; email: string }[] };
}

/** Un contact de l'annuaire de la manifestation (14/12/2026). */
export interface ContactManifestation {
  id?: string; role: string; nom: string; organisme: string; telephone: string; email: string; note: string;
}

export const DEMANDES_POSSIBLES = [
  { code: 'CONTACT_JOUR_J', libelle: 'Contact mairie le jour J' },
  { code: 'REPERTOIRE_COMMUNE', libelle: 'Répertoire de la commune : élu ou cadre d\'astreinte' },
  { code: 'ALERTES_COMMUNE', libelle: 'Alertes de la commune (météo, crue, orage)' },
  { code: 'CRISE_COMMUNE', libelle: 'Être prévenue si une crise s\'ouvre sur la commune' },
  { code: 'CONSIGNES_ARRETE', libelle: 'Consignes et arrêté de la mairie' },
];

/** Toutes cochées à la création : le répertoire de la commune est le minimum pour intervenir. */
export const DEMANDES_PAR_DEFAUT = DEMANDES_POSSIBLES.map(d => d.code);

export interface Manifestation {
  id: string; institution: string; institution_nom: string; type: string; type_libelle: string; titre: string;
  lieu: string; organisateur: string; debut: string; fin: string; statut: string; statut_libelle: string;
  places: number; occupes: number; je_suis_inscrit: boolean; organise: boolean;
  consignes?: string; postes?: Poste[]; documents?: { id: string; nom: string }[];
  communes?: string[]; partages?: PartageCommune[];
  /** Annuaire de la manifestation : bureau et inscrits seulement. */
  contacts?: ContactManifestation[]; annuaire_visible?: boolean;
  /** Les membres actifs que le bureau peut inscrire sur un poste (bureau seulement). */
  membres?: { id: string; nom: string }[];
}

/** Un poste en cours de saisie : type de point et position facultatifs. */
export interface SaisiePoste {
  intitule: string; debut: string; fin: string; places: number;
  type_point: string; latitude: number | null; longitude: number | null;
}

interface ListeManifestations {
  manifestations: Manifestation[];
  types_points?: { code: string; libelle: string }[];
  associations_organisees: { id: string; nom: string }[];
  /** Administrateur sans association dans « Je regarde » (14/12/2026). */
  admin_choisir_association?: boolean;
  types: { code: string; libelle: string }[];
}

/** Une manifestation en cours de saisie : champs `datetime-local` (heure du poste). */
interface Brouillon {
  id?: string; institution: string; type: string; titre: string; lieu: string; organisateur: string; consignes: string;
  debut: string; fin: string;
  postes: SaisiePoste[];
  /** Les communes traversées, invitées à la publication (26/11/2026). */
  communes: { code: string; nom: string }[];
  demandes: string[];
}

/** Un marqueur terrain de la manifestation (backend/core/marqueurs_terrain.py, en_dict). */
interface MarqueurManifestation {
  id: string; emoji: string; libelle: string; note: string; auteur_nom: string; latitude: number; longitude: number;
  source_libelle: string; cree_le: string;
}

/**
 * Manifestations d'association (26/11/2026, après l'annonce de FCBA 33) : le calendrier des
 * manifestations, des dispositifs de signalisation radio et des exercices, et l'inscription sur
 * leurs postes. Sur un poste complet, on passe en liste d'attente ; une place libérée fait monter
 * le premier.
 *
 * Le bureau de l'association y organise aussi : créer (brouillon), publier (les membres sont
 * prévenus), modifier (les inscrits sont prévenus si l'horaire ou le lieu change), annuler,
 * pointer les présents — ce qui crée leur ligne dans « Mon relevé d'heures ».
 */
@Component({
  selector: 'app-manifestations',
  standalone: true,
  imports: [CommonModule, FormsModule, PointPickerComponent, MinimapComponent],
  templateUrl: './manifestations.component.html',
  styleUrl: './manifestations.component.scss',
})
export class ManifestationsComponent implements OnInit {
  liste: ListeManifestations | null = null;
  choisie: Manifestation | null = null;
  brouillon: Brouillon | null = null;
  vue: 'a-venir' | 'passees' = 'a-venir';
  erreur = '';
  message = '';
  envoi = false;
  /** Nouveau poste en cours de saisie sur la manifestation ouverte (bureau). */
  nouveauPoste: SaisiePoste | null = null;
  /** Le poste en saisie dont on choisit la position sur la carte. */
  placement: SaisiePoste | null = null;
  /** Un poste existant qu'on place (ou déplace) sur la carte : sa nouvelle position. */
  placerPoste: Poste | null = null;
  /** Le poste existant en cours de modification (bureau). */
  posteEdite: (SaisiePoste & { id: string; remarque: string }) | null = null;
  /** Le membre choisi, par poste, pour l'inscrire (bureau). */
  membreChoisi: Record<string, string> = {};
  positionPlacee: { latitude: number; longitude: number } | null = null;
  /** Où ouvrir la carte d'un point pas encore placé : un point déjà placé, sinon le centre de la
   * première commune de la manifestation. */
  centreCarte: { latitude: number; longitude: number } | null = null;
  private centreDeLaCommune = '';
  motifAnnulation = '';
  annulation = false;
  /** Contact de l'annuaire en cours de saisie (bureau). */
  contactSaisi: ContactManifestation | null = null;

  private readonly url = `${environment.apiUrl}/manifestations/`;
  /** Les marqueurs terrain de la manifestation ouverte (26/11/2026). */
  marqueurs: MarqueurManifestation[] = [];

  readonly demandesPossibles = DEMANDES_POSSIBLES;
  rechercheCommune = '';
  suggestionsCommunes: Commune[] = [];
  private readonly frappeCommune = new Subject<string>();

  constructor(private http: HttpClient, private route: ActivatedRoute, private lieux: LocationService) {
    this.frappeCommune.pipe(debounceTime(250), distinctUntilChanged(), switchMap(q => this.lieux.searchCommunesByName(q)))
      .subscribe(c => this.suggestionsCommunes = c.slice(0, 6));
  }

  chercherCommune(texte: string): void { this.rechercheCommune = texte; this.frappeCommune.next(texte); }

  ajouterCommune(c: Commune): void {
    const b = this.brouillon;
    if (b && !b.communes.some(x => x.code === c.code)) b.communes.push({ code: c.code, nom: c.name });
    this.rechercheCommune = '';
    this.suggestionsCommunes = [];
  }

  retirerCommune(code: string): void {
    if (this.brouillon) this.brouillon.communes = this.brouillon.communes.filter(c => c.code !== code);
  }

  basculerDemande(code: string): void {
    const b = this.brouillon;
    if (!b) return;
    b.demandes = b.demandes.includes(code) ? b.demandes.filter(d => d !== code) : [...b.demandes, code];
  }

  telechargerPartage(p: PartageCommune, quoi: 'pcs' | 'arrete'): void {
    this.http.get(`${this.url}partages/${p.id}/${quoi}/`, { responseType: 'blob' }).subscribe({
      next: (f) => this.enregistrerFichier(f, quoi === 'pcs' ? `plan-communal-de-sauvegarde-${p.commune_code}.pdf` : (p.ouvert.arrete || 'arrete')),
      error: () => this.erreur = 'Le document n\'a pas pu être téléchargé.',
    });
  }

  ngOnInit(): void {
    this.charger();
    const id = this.route.snapshot.queryParamMap.get('m');
    if (id) this.ouvrir(id);
  }

  charger(): void {
    this.http.get<ListeManifestations>(this.url).subscribe({
      next: (l) => this.liste = l,
      error: (err) => this.erreur = err?.error?.detail || 'Les manifestations n\'ont pas pu être chargées.',
    });
  }

  get affichees(): Manifestation[] {
    const maintenant = Date.now();
    const toutes = this.liste?.manifestations ?? [];
    return this.vue === 'a-venir'
      ? toutes.filter(m => new Date(m.fin).getTime() >= maintenant)
      : toutes.filter(m => new Date(m.fin).getTime() < maintenant).reverse();
  }

  get organise(): boolean { return (this.liste?.associations_organisees.length ?? 0) > 0; }

  /** Un poste ou une manifestation commencés : le bureau peut pointer. */
  commence(debut: string): boolean { return new Date(debut).getTime() <= Date.now(); }

  ouvrir(id: string): void {
    this.erreur = '';
    this.marqueurs = [];
    this.http.get<Manifestation>(`${this.url}${id}/`).subscribe({
      next: (m) => {
        this.choisie = m; this.brouillon = null; this.nouveauPoste = null; this.annulation = false; this.contactSaisi = null;
        this.posteEdite = null; this.membreChoisi = {};
      },
      error: (err) => this.erreur = err?.error?.detail || 'Manifestation introuvable.',
    });
    // Les marqueurs posés par le terrain (radio ou application, 26/11/2026) : sur la carte des points.
    this.http.get<MarqueurManifestation[]>(`${environment.apiUrl}/marqueurs-terrain/`, { params: { manifestation: id } }).subscribe({
      next: (liste) => this.marqueurs = liste,
      error: () => this.marqueurs = [],
    });
  }

  private recevoir(m: Manifestation, message = ''): void {
    this.choisie = m;
    this.message = message;
    this.envoi = false;
    this.charger();
  }

  private echec(err: { error?: { detail?: string } }, defaut: string): void {
    this.envoi = false;
    this.erreur = err?.error?.detail || defaut;
  }

  /** ISO du serveur → valeur d'un champ `datetime-local`, à l'heure du poste. */
  enLocal(instant: string | null | undefined): string {
    if (!instant) return '';
    const d = new Date(instant);
    const p = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  private iso(local: string): string { return new Date(local).toISOString(); }

  // --- Bénévole ---------------------------------------------------------------------------

  inscrire(poste: Poste, geste: 'inscrire' | 'desister'): void {
    this.erreur = '';
    this.envoi = true;
    this.http.post<Manifestation>(`${this.url}postes/${poste.id}/`, { geste }).subscribe({
      next: (m) => {
        const p = m.postes?.find(x => x.id === poste.id);
        this.recevoir(m, geste === 'desister' ? 'Désistement enregistré.'
          : p?.mon_statut === 'LISTE_ATTENTE' ? `Poste complet : vous êtes n° ${p.mon_rang_attente} sur la liste d'attente.`
          : 'Inscription enregistrée.');
      },
      error: (err) => this.echec(err, 'L\'inscription n\'a pas pu être enregistrée.'),
    });
  }

  telechargerCalendrier(): void {
    this.http.get(`${this.url}mon-calendrier.ics`, { responseType: 'blob' }).subscribe({
      next: (ics) => this.enregistrerFichier(ics, 'mes-manifestations.ics'),
      error: () => this.erreur = 'Le calendrier n\'a pas pu être téléchargé.',
    });
  }

  telechargerDocument(doc: { id: string; nom: string }): void {
    if (!this.choisie) return;
    this.http.get(`${this.url}${this.choisie.id}/documents/${doc.id}/`, { responseType: 'blob' }).subscribe({
      next: (f) => this.enregistrerFichier(f, doc.nom),
      error: () => this.erreur = 'Le document n\'a pas pu être téléchargé.',
    });
  }

  private enregistrerFichier(contenu: Blob, nom: string): void {
    const lien = document.createElement('a');
    lien.href = URL.createObjectURL(contenu);
    lien.download = nom;
    lien.click();
    URL.revokeObjectURL(lien.href);
  }

  libelleStatut(statut: string | null): string {
    return ({ INSCRIT: 'inscrit', LISTE_ATTENTE: 'liste d\'attente', PRESENT: 'présent', ABSENT: 'absent', DESISTE: 'désisté' } as Record<string, string>)[statut ?? ''] ?? '';
  }

  // --- Bureau -----------------------------------------------------------------------------

  creer(): void {
    const asso = this.liste?.associations_organisees[0];
    if (!asso) return;
    this.choisie = null;
    this.erreur = '';
    this.brouillon = {
      institution: asso.id, type: 'MANIFESTATION', titre: '', lieu: '', organisateur: '', consignes: '',
      debut: '', fin: '', postes: [this.ligneVide('PC_MANIFESTATION', 'PC de la manifestation'), this.ligneVide('SIGNALISATION')],
      communes: [], demandes: [...DEMANDES_PAR_DEFAUT],
    };
  }

  modifier(): void {
    const m = this.choisie;
    if (!m) return;
    this.brouillon = {
      id: m.id, institution: m.institution, type: m.type, titre: m.titre, lieu: m.lieu, organisateur: m.organisateur,
      consignes: m.consignes ?? '', debut: this.enLocal(m.debut), fin: this.enLocal(m.fin), postes: [],
      communes: (m.communes ?? []).map(code => ({ code, nom: m.partages?.find(p => p.commune_code === code)?.mairie ?? code })),
      demandes: DEMANDES_POSSIBLES.map(d => d.code).filter(code =>
        (m.partages ?? []).some(p => p.lignes?.some(l => l.element === code && l.origine === 'DEMANDE_ASSOCIATION'))),
    };
  }

  ligneVide(type = 'SIGNALISATION', intitule = ''): SaisiePoste {
    return { intitule, debut: '', fin: '', places: 1, type_point: type, latitude: null, longitude: null };
  }

  ajouterLignePoste(): void { this.brouillon?.postes.push(this.ligneVide()); }

  /** Prépare le centre de la carte avant d'ouvrir un sélecteur de position. */
  preparerCentre(placees: { latitude?: number | null; longitude?: number | null }[], communes: string[]): void {
    const deja = placees.find(p => p.latitude != null && p.longitude != null);
    if (deja) { this.centreCarte = { latitude: deja.latitude!, longitude: deja.longitude! }; return; }
    const code = communes[0];
    if (!code || code === this.centreDeLaCommune) return;
    this.centreDeLaCommune = code;
    this.lieux.getCommuneCentre(code).subscribe({ next: (c) => this.centreCarte = c, error: () => {} });
  }

  placerLigne(p: SaisiePoste): void {
    this.placement = this.placement === p ? null : p;
    if (this.placement && this.brouillon) this.preparerCentre(this.brouillon.postes, this.brouillon.communes.map(c => c.code));
  }

  placerExistant(p: Poste): void {
    this.placerPoste = p;
    this.positionPlacee = null;
    if (this.choisie) this.preparerCentre(this.choisie.postes ?? [], this.choisie.communes ?? []);
  }

  /** Position choisie sur la carte pour le poste en saisie. */
  positionChoisie(p: SaisiePoste, pos: { latitude: number; longitude: number }): void {
    p.latitude = pos.latitude;
    p.longitude = pos.longitude;
  }

  private champsPoint(p: SaisiePoste): Record<string, unknown> {
    return { type_point: p.type_point || null, ...(p.latitude !== null ? { latitude: p.latitude, longitude: p.longitude } : {}) };
  }

  /** La carte de la fiche : le PC (ou le premier point placé) au centre, les autres autour, et
   * les marqueurs posés par le terrain. */
  carte(m: Manifestation): { latitude: number; longitude: number; points: { latitude: number; longitude: number; label: string }[] } | null {
    const places = (m.postes ?? []).filter(p => p.latitude != null && p.longitude != null);
    const reperes = this.marqueurs.map(r => ({ latitude: r.latitude, longitude: r.longitude,
      label: `${r.emoji} ${r.libelle}${r.note ? ' — ' + r.note : ''} (${r.auteur_nom})` }));
    if (!places.length && !reperes.length) return null;
    const centre = places.find(p => p.type_point === 'PC_MANIFESTATION') ?? places[0];
    const points = places.filter(p => p !== centre).map(p => ({ latitude: p.latitude!, longitude: p.longitude!,
      label: `${p.intitule}${p.type_point_libelle ? ' (' + p.type_point_libelle + ')' : ''}` }));
    if (!centre) return { latitude: reperes[0].latitude, longitude: reperes[0].longitude, points: reperes.slice(1) };
    return { latitude: centre.latitude!, longitude: centre.longitude!, points: [...points, ...reperes] };
  }

  enregistrerPosition(): void {
    const p = this.placerPoste, pos = this.positionPlacee;
    if (!p || !pos) return;
    this.http.patch<Manifestation>(`${this.url}postes/${p.id}/`, { latitude: pos.latitude, longitude: pos.longitude }).subscribe({
      next: (r) => { this.placerPoste = null; this.positionPlacee = null; this.recevoir(r, 'Position enregistrée.'); },
      error: (err) => this.echec(err, 'La position n\'a pas pu être enregistrée.'),
    });
  }

  enregistrer(): void {
    const b = this.brouillon;
    if (!b) return;
    if (!b.titre.trim() || !b.debut || !b.fin) { this.erreur = 'Indiquez au moins le titre, le début et la fin.'; return; }
    this.erreur = '';
    this.envoi = true;
    const corps: Record<string, unknown> = {
      institution: b.institution, type: b.type, titre: b.titre, lieu: b.lieu, organisateur: b.organisateur,
      consignes: b.consignes, debut: this.iso(b.debut), fin: this.iso(b.fin),
      communes: b.communes.map(c => c.code), demandes: b.demandes,
    };
    if (!b.id) {
      // Un poste sans horaire prend ceux de la manifestation.
      corps['postes'] = b.postes.filter(p => p.intitule.trim()).map(p => ({
        intitule: p.intitule, places: p.places, ...this.champsPoint(p),
        ...(p.debut ? { debut: this.iso(p.debut) } : {}), ...(p.fin ? { fin: this.iso(p.fin) } : {}),
      }));
    }
    const envoi = b.id ? this.http.patch<Manifestation>(`${this.url}${b.id}/`, corps) : this.http.post<Manifestation>(this.url, corps);
    envoi.subscribe({
      next: (m) => { this.brouillon = null; this.recevoir(m, b.id ? 'Manifestation modifiée.' : 'Brouillon créé : publiez-le quand il est prêt.'); },
      error: (err) => this.echec(err, 'La manifestation n\'a pas pu être enregistrée.'),
    });
  }

  geste(geste: 'publier' | 'annuler' | 'terminer'): void {
    const m = this.choisie;
    if (!m) return;
    if (geste === 'terminer' && !confirm('Clore cette manifestation ? Plus personne ne pourra s\'y inscrire.')) return;
    this.erreur = '';
    this.envoi = true;
    this.http.post<Manifestation>(`${this.url}${m.id}/geste/`, { geste, motif: this.motifAnnulation }).subscribe({
      next: (r) => {
        this.annulation = false;
        this.motifAnnulation = '';
        this.recevoir(r, { publier: 'Publiée : les membres de l\'association sont prévenus.', annuler: 'Annulée : les inscrits sont prévenus.', terminer: 'Manifestation close.' }[geste]);
      },
      error: (err) => this.echec(err, 'Le geste n\'a pas pu être enregistré.'),
    });
  }

  supprimerBrouillon(): void {
    const m = this.choisie;
    if (!m || !confirm('Supprimer ce brouillon ?')) return;
    this.http.delete(`${this.url}${m.id}/`).subscribe({
      next: () => { this.choisie = null; this.message = 'Brouillon supprimé.'; this.charger(); },
      error: (err) => this.echec(err, 'Suppression impossible.'),
    });
  }

  ouvrirNouveauPoste(): void {
    this.nouveauPoste = { ...this.ligneVide(), debut: this.enLocal(this.choisie?.debut), fin: this.enLocal(this.choisie?.fin) };
    if (this.choisie) this.preparerCentre(this.choisie.postes ?? [], this.choisie.communes ?? []);
  }

  ajouterPoste(): void {
    const m = this.choisie, p = this.nouveauPoste;
    if (!m || !p) return;
    if (!p.intitule.trim()) { this.erreur = 'Donnez un intitulé au poste.'; return; }
    this.erreur = '';
    this.http.post<Manifestation>(`${this.url}${m.id}/postes/`, {
      intitule: p.intitule, places: p.places, debut: this.iso(p.debut), fin: this.iso(p.fin), ...this.champsPoint(p),
    }).subscribe({
      next: (r) => { this.nouveauPoste = null; this.recevoir(r, 'Poste ajouté.'); },
      error: (err) => this.echec(err, 'Le poste n\'a pas pu être ajouté.'),
    });
  }

  retirerPoste(poste: Poste): void {
    if (!confirm(`Retirer le poste « ${poste.intitule} » ?`)) return;
    this.http.delete<Manifestation>(`${this.url}postes/${poste.id}/`).subscribe({
      next: (r) => this.recevoir(r, 'Poste retiré.'),
      error: (err) => this.echec(err, 'Le poste n\'a pas pu être retiré.'),
    });
  }

  modifierPoste(p: Poste): void {
    this.erreur = '';
    this.posteEdite = {
      id: p.id, intitule: p.intitule, remarque: p.remarque ?? '', debut: this.enLocal(p.debut), fin: this.enLocal(p.fin),
      places: p.places, type_point: p.type_point ?? '', latitude: p.latitude ?? null, longitude: p.longitude ?? null,
    };
  }

  enregistrerPoste(): void {
    const p = this.posteEdite;
    if (!p) return;
    if (!p.intitule.trim()) { this.erreur = 'Donnez un intitulé au poste.'; return; }
    if (!p.debut || !p.fin) { this.erreur = 'Indiquez le début et la fin du poste.'; return; }
    this.erreur = '';
    this.envoi = true;
    this.http.patch<Manifestation>(`${this.url}postes/${p.id}/`, {
      intitule: p.intitule, remarque: p.remarque, places: p.places, debut: this.iso(p.debut), fin: this.iso(p.fin),
      type_point: p.type_point || null,
    }).subscribe({
      next: (r) => { this.posteEdite = null; this.recevoir(r, 'Poste modifié. Les inscrits sont prévenus si les horaires ont changé.'); },
      error: (err) => this.echec(err, 'Le poste n\'a pas pu être modifié.'),
    });
  }

  /** Les membres actifs pas encore inscrits (ni en attente, ni pointés) sur ce poste. */
  membresInscriptibles(m: Manifestation, p: Poste): { id: string; nom: string }[] {
    const deja = new Set((p.inscrits ?? []).map(i => i.utilisateur));
    return (m.membres ?? []).filter(x => !deja.has(x.id));
  }

  /** Le bureau inscrit un membre sur un poste (liste d'attente si le poste est complet). */
  inscrireMembre(p: Poste): void {
    const id = this.membreChoisi[p.id];
    if (!id) return;
    const nom = this.choisie?.membres?.find(x => x.id === id)?.nom ?? 'Le membre';
    this.erreur = '';
    this.envoi = true;
    this.http.post<Manifestation>(`${this.url}postes/${p.id}/`, { geste: 'inscrire', utilisateur: id }).subscribe({
      next: (r) => {
        delete this.membreChoisi[p.id];
        const statut = r.postes?.find(x => x.id === p.id)?.inscrits?.find(i => i.utilisateur === id)?.statut;
        this.recevoir(r, statut === 'LISTE_ATTENTE' ? `${nom} : poste complet, inscrit en liste d'attente. Il est prévenu.`
          : `${nom} est inscrit sur le poste. Il est prévenu.`);
      },
      error: (err) => this.echec(err, 'L\'inscription n\'a pas pu être enregistrée.'),
    });
  }

  /** Le bureau désinscrit un membre ; le premier de la liste d'attente prend sa place. */
  desinscrire(p: Poste, inscrit: InscritPoste): void {
    if (!confirm(`Désinscrire ${inscrit.nom} du poste « ${p.intitule} » ? Il en sera prévenu.`)) return;
    this.erreur = '';
    this.envoi = true;
    this.http.post<Manifestation>(`${this.url}postes/${p.id}/`, { geste: 'desister', utilisateur: inscrit.utilisateur }).subscribe({
      next: (r) => this.recevoir(r, `${inscrit.nom} est désinscrit du poste.`),
      error: (err) => this.echec(err, 'La désinscription n\'a pas pu être enregistrée.'),
    });
  }

  pointer(inscrit: InscritPoste, present: boolean): void {
    this.erreur = '';
    this.http.post<Manifestation>(`${this.url}inscriptions/${inscrit.id}/pointer/`, { present }).subscribe({
      next: (r) => this.recevoir(r, present ? `${inscrit.nom} : présent, ses heures sont dans son relevé.` : `${inscrit.nom} : absent.`),
      error: (err) => this.echec(err, 'Le pointage n\'a pas pu être enregistré.'),
    });
  }

  joindre(evenement: Event): void {
    const m = this.choisie;
    const fichier = (evenement.target as HTMLInputElement).files?.[0];
    if (!m || !fichier) return;
    const donnees = new FormData();
    donnees.append('fichier', fichier);
    this.http.post<Manifestation>(`${this.url}${m.id}/documents/`, donnees).subscribe({
      next: (r) => this.recevoir(r, 'Pièce jointe ajoutée.'),
      error: (err) => this.echec(err, 'La pièce n\'a pas pu être jointe.'),
    });
  }

  retirerDocument(doc: { id: string; nom: string }): void {
    const m = this.choisie;
    if (!m || !confirm(`Retirer « ${doc.nom} » ?`)) return;
    this.http.delete<Manifestation>(`${this.url}${m.id}/documents/${doc.id}/`).subscribe({
      next: (r) => this.recevoir(r, 'Pièce retirée.'),
      error: (err) => this.echec(err, 'La pièce n\'a pas pu être retirée.'),
    });
  }

  // --- Annuaire de la manifestation (bureau) ------------------------------------------------

  nouveauContact(): void {
    this.contactSaisi = { role: '', nom: '', organisme: '', telephone: '', email: '', note: '' };
  }

  modifierContact(c: ContactManifestation): void { this.contactSaisi = { ...c }; }

  enregistrerContact(): void {
    const m = this.choisie, c = this.contactSaisi;
    if (!m || !c) return;
    if (!c.role.trim() || !(c.nom.trim() || c.organisme.trim()) || !(c.telephone.trim() || c.email.trim())) {
      this.erreur = 'Indiquez le rôle, un nom ou un organisme, et un téléphone ou un courriel.';
      return;
    }
    this.erreur = '';
    const { id, ...corps } = c;
    const envoi = id ? this.http.patch<Manifestation>(`${this.url}${m.id}/contacts/${id}/`, corps)
      : this.http.post<Manifestation>(`${this.url}${m.id}/contacts/`, corps);
    envoi.subscribe({
      next: (r) => { this.contactSaisi = null; this.recevoir(r, id ? 'Contact modifié.' : 'Contact ajouté.'); },
      error: (err) => this.echec(err, 'Le contact n\'a pas pu être enregistré.'),
    });
  }

  retirerContact(c: ContactManifestation): void {
    const m = this.choisie;
    if (!m || !c.id || !confirm(`Retirer « ${c.role} » de l'annuaire ?`)) return;
    this.http.delete<Manifestation>(`${this.url}${m.id}/contacts/${c.id}/`).subscribe({
      next: (r) => this.recevoir(r, 'Contact retiré.'),
      error: (err) => this.echec(err, 'Le contact n\'a pas pu être retiré.'),
    });
  }

  /** Dates en français, quelle que soit la langue d'Angular (26/11/2026 : « Thursday » s'affichait). */
  jourLong(iso: string): string {
    return new Intl.DateTimeFormat('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
  }
  moisCourt(iso: string): string {
    return new Intl.DateTimeFormat('fr-FR', { month: 'short' }).format(new Date(iso)).replace('.', '');
  }
}
