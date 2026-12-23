import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

import { environment } from '../../../environments/environment';
import { Crisis } from '../../shared/models/crisis.model';
import { TeamService } from '../../services/team.service';
import { Team } from '../../shared/models/team.model';
import { PointPickerComponent } from '../../shared/components/common/point-picker/point-picker.component';
import {
  ChoixElevage, ESPECES_PAR_DEFAUT, ElevageService, EspeceElevage, LIBELLE_ETAPE, SaisieSignalement, TransfertAnimaux,
  TypeSignalementAnimaux, ecartTransfert, etapeSuivante, messageErreurElevage,
  LIBELLE_ETAPE_LIVRAISON, LivraisonAnimaux, etapeLivraisonSuivante, uniteLivraison, identifiantClient,
} from '../../services/elevage.service';
import { HorsLigneService } from '../hors-ligne.service';
import { Releve } from '../position/regles-suivi';
import { recente, suivrePosition } from '../position/position-du-moment';
import { preparerPhoto } from '../photo/photo-scellee';

type Volet = 'signaler' | 'transferts';

export const TYPES_SIGNALEMENT_TERRAIN: { code: TypeSignalementAnimaux; libelle: string; icone: string }[] = [
  { code: 'DIVAGANT', libelle: 'Animaux divagants', icone: 'directions_walk' },
  { code: 'BLESSE', libelle: 'Animaux blessés', icone: 'healing' },
  { code: 'MORT', libelle: 'Animaux morts', icone: 'dangerous' },
  { code: 'TROUPEAU', libelle: 'Troupeau à recenser', icone: 'pets' },
];

const LOGICIEL = 'Assista-Crise terrain (web)';

/**
 * Animaux d'élevage sur le terrain (12/12/2026), pour l'iPhone des intervenants.
 *
 * - Signaler : un troupeau à recenser, des animaux divagants, morts ou blessés, à la position du
 *   téléphone (ajustable sur la carte), avec une photo. Comme les constats de dégâts, tout passe
 *   par la file chiffrée : sans réseau, le signalement part au retour du réseau.
 * - Mes transferts : les voyages confiés à mes équipes ; je les fais avancer, chargé → en route →
 *   arrivé, en comptant les têtes et en notant qui me les remet et qui les reçoit.
 */
@Component({
  selector: 'app-terrain-animaux',
  imports: [DatePipe, FormsModule, PointPickerComponent],
  templateUrl: './terrain-animaux.component.html',
  styleUrl: './terrain-animaux.component.scss',
})
export class TerrainAnimauxComponent implements OnInit, OnDestroy {
  private http = inject(HttpClient);
  private service = inject(ElevageService);
  private teams = inject(TeamService);
  readonly horsLigne = inject(HorsLigneService);

  readonly volet = signal<Volet>('signaler');
  readonly message = signal<string | null>(null);
  readonly erreur = signal<string | null>(null);
  readonly position = signal<Releve | null>(null);
  readonly positionRefusee = signal(false);
  readonly crises = signal<{ id: string; nom: string }[]>([]);
  readonly especes = signal<ChoixElevage[]>(ESPECES_PAR_DEFAUT);
  readonly envoi = signal(false);
  readonly transferts = signal<TransfertAnimaux[]>([]);
  readonly transfertsHorsLigne = signal<string | null>(null);
  readonly occupe = signal<string | null>(null);
  readonly types = TYPES_SIGNALEMENT_TERRAIN;
  readonly libelleEtape = LIBELLE_ETAPE;

  // Le signalement en cours de saisie.
  type: TypeSignalementAnimaux | null = null;
  espece: EspeceElevage | '' = '';
  nombre: number | null = 1;
  commentaire = '';
  crise: string | null = null;
  photo: File | null = null;
  /** Position choisie à la main sur la carte ; sinon celle du téléphone. */
  lieu: { latitude: number; longitude: number } | null = null;
  ajuster = false;

  // Les rotations de noria de mon équipe (12/12/2026).
  readonly livraisons = signal<LivraisonAnimaux[]>([]);
  readonly libelleEtapeLivraison = LIBELLE_ETAPE_LIVRAISON;
  readonly unite = uniteLivraison;
  quantites: Record<string, number | null> = {};
  recusPar: Record<string, string> = {};

  // L'avancement des transferts.
  tetes: Record<string, number | null> = {};
  personnes: Record<string, string> = {};

  private arreterPosition: () => void = () => {};

  async ngOnInit(): Promise<void> {
    this.arreterPosition = suivrePosition(r => { this.position.set(r); this.positionRefusee.set(false); },
                                          () => this.positionRefusee.set(true));
    this.service.reference().subscribe({
      next: r => { if (r.especes?.length) { this.especes.set(r.especes); this.horsLigne.garder('animaux-especes', r.especes).catch(() => {}); } },
      error: async () => {
        const copie = (await this.horsLigne.relire<ChoixElevage[]>('animaux-especes').catch(() => null))?.valeur;
        if (copie?.length) this.especes.set(copie);
      },
    });
    try {
      const crises = await firstValueFrom(this.http.get<Crisis[]>(`${environment.apiUrl}/crises/`));
      const ouvertes = crises.filter(c => c.is_open !== false).map(c => ({ id: c.id, nom: c.name }));
      this.horsLigne.garder('animaux-crises', ouvertes).catch(() => {});
      this.crises.set(ouvertes);
    } catch {
      this.crises.set((await this.horsLigne.relire<{ id: string; nom: string }[]>('animaux-crises').catch(() => null))?.valeur ?? []);
    }
    if (this.crises().length === 1) this.crise = this.crises()[0].id;
  }

  ngOnDestroy(): void { this.arreterPosition(); }

  choisirVolet(v: Volet): void {
    this.volet.set(v);
    this.message.set(null);
    this.erreur.set(null);
    if (v === 'transferts') this.chargerTransferts();
  }

  // ── Signaler ──────────────────────────────────────────────────────────────────────────────

  endroit(): { latitude: number; longitude: number } | null {
    if (this.lieu) return this.lieu;
    const ici = this.position();
    return ici ? { latitude: ici.latitude, longitude: ici.longitude } : null;
  }

  deplacer(lieu: { latitude: number; longitude: number }): void { this.lieu = lieu; }

  choisirPhoto(evenement: Event): void {
    const champ = evenement.target as HTMLInputElement;
    this.photo = champ.files?.[0] ?? null;
    champ.value = '';
  }

  peutSignaler(): boolean {
    return !!this.type && !!this.espece && !!this.nombre && this.nombre > 0 && !!this.endroit() && !this.envoi();
  }

  async signaler(): Promise<void> {
    const lieu = this.endroit();
    if (!this.type || !this.espece || !this.nombre || !lieu) {
      this.erreur.set('Choisissez quoi, quelle espèce, combien ; la position est nécessaire.');
      return;
    }
    if (!this.lieu && !recente(this.position())) {
      // Sans point placé à la main, le signalement partirait de là où le téléphone était.
      this.erreur.set('Votre position date de plus de deux minutes : attendez qu\'elle se mette à jour, ou placez le point sur la carte.');
      return;
    }
    this.erreur.set(null);
    this.envoi.set(true);
    const signalement: SaisieSignalement = {
      type_signalement: this.type, espece: this.espece, nombre: this.nombre, latitude: lieu.latitude,
      longitude: lieu.longitude, commentaire: this.commentaire.trim().slice(0, 1000), crise: this.crise,
      // Tiré une fois, à la création : chaque nouvel essai de la file renvoie le même.
      identifiant_client: identifiantClient(),
    };
    let photo: string | null = null;
    let photoIllisible = false;
    if (this.photo) {
      try {
        const prete = await preparerPhoto(this.photo, this.position(), LOGICIEL);
        photo = await this.horsLigne.garderPhoto(prete.octets);
      } catch {
        photoIllisible = true;
      }
    }
    const libelle = `${this.types.find(t => t.code === this.type)?.libelle ?? 'Animaux'} : ${this.nombre}`;
    let enAttente = false;
    try {
      await this.horsLigne.differer({ genre: 'signalement_animaux', signalement, photo, libelle, faite_le: new Date().toISOString() });
      await this.horsLigne.envoyer();
      enAttente = (await this.horsLigne.enFile()).some(a => a.valeur.genre === 'signalement_animaux'
        && a.valeur.signalement.identifiant_client === signalement.identifiant_client);
    } catch {
      // Le téléphone a refusé de garder le signalement (stockage plein, navigation privée).
      this.erreur.set('Ce signalement n\'a pas pu être gardé sur ce téléphone (stockage plein ou navigation privée) : il n\'est pas enregistré.');
      return;
    } finally {
      this.envoi.set(false);
    }
    this.message.set([
      enAttente ? 'Signalement gardé sur ce téléphone : il partira dès que le réseau reviendra.' : 'Signalement envoyé à la cellule de crise.',
      photoIllisible ? 'La photo était illisible : elle n\'est pas jointe.' : '',
    ].filter(Boolean).join(' '));
    this.type = null;
    this.nombre = 1;
    this.commentaire = '';
    this.photo = null;
    this.lieu = null;
    this.ajuster = false;
  }

  // ── Mes transferts ────────────────────────────────────────────────────────────────────────

  async chargerTransferts(): Promise<void> {
    try {
      const [liste, equipes, rotations] = await Promise.all([
        firstValueFrom(this.service.transferts({ en_cours: true })),
        firstValueFrom(this.teams.mesEquipes()).catch((): Team[] => []),
        firstValueFrom(this.service.livraisons({ en_cours: true })).catch((): LivraisonAnimaux[] => []),
      ]);
      const miennes = new Set(equipes.map(e => e.id).filter((id): id is string => !!id));
      // Ceux de mes équipes d'abord ; sans équipe, ce que le serveur me montre (j'en suis le
      // conducteur, ou c'est mon offre de transport).
      const visibles = miennes.size ? liste.filter(t => t.equipe && miennes.has(t.equipe)) : liste;
      const mesRotations = miennes.size ? rotations.filter(l => l.equipe && miennes.has(l.equipe)) : rotations;
      this.transferts.set(visibles);
      this.livraisons.set(mesRotations);
      this.transfertsHorsLigne.set(null);
      this.horsLigne.garder('animaux-transferts', visibles).catch(() => {});
      this.horsLigne.garder('animaux-livraisons', mesRotations).catch(() => {});
    } catch {
      const copie = await this.horsLigne.relire<TransfertAnimaux[]>('animaux-transferts').catch(() => null);
      const rotations = await this.horsLigne.relire<LivraisonAnimaux[]>('animaux-livraisons').catch(() => null);
      this.transferts.set(copie?.valeur ?? []);
      this.livraisons.set(rotations?.valeur ?? []);
      this.transfertsHorsLigne.set(copie?.enregistree_le ?? null);
    }
  }

  suivante(t: TransfertAnimaux) { return etapeSuivante(t.statut); }
  ecart(t: TransfertAnimaux): number { return ecartTransfert(t); }

  valeurTetes(t: TransfertAnimaux): number | null {
    return this.tetes[t.id] ?? (t.statut === 'PREVU' ? t.tetes_prevues : t.tetes_chargees ?? t.tetes_prevues);
  }

  async avancer(t: TransfertAnimaux, statut: 'CHARGE' | 'EN_ROUTE' | 'ARRIVE'): Promise<void> {
    const compte = statut === 'CHARGE' || statut === 'ARRIVE';
    const tetes = compte ? this.valeurTetes(t) : null;
    if (compte && (tetes == null || tetes < 0)) { this.erreur.set('Comptez les têtes.'); return; }
    const personne = compte ? (this.personnes[t.id] || '').trim() : '';
    this.erreur.set(null);
    this.occupe.set(t.id);
    try {
      const maj = await firstValueFrom(this.service.avancerTransfert(t.id, { statut, tetes, personne }));
      this.remplacer(maj);
      const ecart = ecartTransfert(maj);
      this.message.set(maj.statut === 'ARRIVE' && ecart > 0 ? `Arrivé : il manque ${ecart} tête(s) par rapport au chargement. La cellule le voit.`
        : `${LIBELLE_ETAPE[statut]} : enregistré.`);
    } catch (e) {
      if (HorsLigneService.estHorsLigne(e)) {
        await this.horsLigne.differer({ genre: 'transfert_animaux', transfert: t.id, statut, tetes, personne,
          libelle: `Transfert ${t.lot_resume.nom || t.lot_resume.espece_libelle} : ${LIBELLE_ETAPE[statut].toLowerCase()}`,
          faite_le: new Date().toISOString() });
        // Affiché tel qu'il sera : la file part au retour du réseau.
        this.remplacer({ ...t, statut, statut_libelle: `${LIBELLE_ETAPE[statut]} (en attente)`,
          ...(statut === 'CHARGE' ? { tetes_chargees: tetes, remis_par: personne } : {}),
          ...(statut === 'ARRIVE' ? { tetes_arrivees: tetes, recu_par: personne } : {}) });
        this.message.set('Sans réseau : l\'étape est gardée sur ce téléphone et partira dès que le réseau reviendra.');
      } else {
        this.erreur.set(messageErreurElevage(e, 'Étape refusée.'));
      }
    } finally {
      this.occupe.set(null);
      delete this.tetes[t.id];
      delete this.personnes[t.id];
    }
  }

  // ── Mes livraisons (norias) ─────────────────────────────────────────────────────────────

  etapeLivraison(l: LivraisonAnimaux) { return etapeLivraisonSuivante(l.statut); }

  async avancerLivraison(l: LivraisonAnimaux, statut: 'EN_ROUTE' | 'LIVREE'): Promise<void> {
    const livree = statut === 'LIVREE';
    const quantite = livree ? this.quantites[l.id] ?? l.quantite : null;
    const personne = livree ? (this.recusPar[l.id] || '').trim() : '';
    this.erreur.set(null);
    this.occupe.set(l.id);
    try {
      const maj = await firstValueFrom(this.service.avancerLivraison(l.id, { statut, quantite, personne }));
      this.remplacerLivraison(maj);
      this.message.set(livree ? 'Livraison enregistrée : la cellule voit l\'autonomie remonter.' : 'Départ enregistré.');
    } catch (e) {
      if (HorsLigneService.estHorsLigne(e)) {
        await this.horsLigne.differer({ genre: 'livraison_animaux', livraison: l.id, statut, quantite, personne,
          libelle: `Livraison ${l.nature_libelle.toLowerCase()} : ${LIBELLE_ETAPE_LIVRAISON[statut].toLowerCase()}`,
          faite_le: new Date().toISOString() });
        this.remplacerLivraison({ ...l, statut, statut_libelle: `${LIBELLE_ETAPE_LIVRAISON[statut]} (en attente)`,
          ...(livree ? { quantite_livree: quantite, recu_par: personne } : {}) });
        this.message.set('Sans réseau : l\'étape est gardée sur ce téléphone et partira dès que le réseau reviendra.');
      } else {
        this.erreur.set(messageErreurElevage(e, 'Étape refusée.'));
      }
    } finally {
      this.occupe.set(null);
      delete this.quantites[l.id];
      delete this.recusPar[l.id];
    }
  }

  private remplacerLivraison(maj: LivraisonAnimaux): void {
    this.livraisons.update(liste => liste.map(x => x.id === maj.id ? maj : x));
  }

  private remplacer(maj: TransfertAnimaux): void {
    this.transferts.update(liste => liste.map(x => x.id === maj.id ? maj : x)
      .filter(x => x.statut !== 'ARRIVE' || x.id === maj.id));
  }
}
