import { Component, OnDestroy, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import {
  AlerteNaturelle, AlertesAutomatiquesService, MatriceAlertes, PhenomeneAlerte, PorteeAlerte, RegleAlerte,
} from '../../services/alertes-automatiques.service';
import { DestinatairesAlerteComponent } from './destinataires-alerte.component';
import { MoyensAlerteComponent } from './moyens-alerte.component';
import { CoordinationsAlertesComponent } from './coordinations-alertes.component';
import { CarteAlerteComponent } from '../../shared/components/common/carte-alerte/carte-alerte.component';

/** Ce que l'écran édite pour une ligne : la règle enregistrée, ou les valeurs conseillées. */
interface Ligne {
  phenomene: PhenomeneAlerte;
  actif: boolean;
  alerte: number;
  exceptionnel: number;
  reglages: Record<string, number>;
  application: boolean;
  email: boolean;
  radio: boolean;
  nuit: boolean;
  modifiee: boolean;
  enregistree: boolean;
  /** Coordination : la ligne suit le modèle national. */
  suitModele: boolean;
}

/** Alertes automatiques (24/11/2026) : la collectivité règle, phénomène par phénomène, quand
 * être prévenue (application et courriel toujours, radio si exceptionnel) ; chaque alerte reçue
 * mène à une crise ou à une demande de disponibilités, relues avant tout envoi. */
@Component({
  selector: 'app-alertes-automatiques',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, CarteAlerteComponent, MoyensAlerteComponent,
            DestinatairesAlerteComponent, CoordinationsAlertesComponent],
  templateUrl: './alertes-automatiques.component.html',
  styleUrl: './alertes-automatiques.component.scss',
})
export class AlertesAutomatiquesComponent implements OnInit, OnDestroy {
  private service = inject(AlertesAutomatiquesService);
  private router = inject(Router);
  private route = inject(ActivatedRoute, { optional: true });

  matrice: MatriceAlertes | null = null;
  familles: { nom: string; lignes: Ligne[] }[] = [];
  institution: string | null = null;
  /** La coordination départementale ouverte (01/01/2027), ou null : l'institution entière. */
  equipe: string | null = null;
  chargement = true;
  erreur: string | null = null;
  message: string | null = null;
  enCours: string | null = null;
  ouverte: AlerteNaturelle | null = null;
  /** La matrice affichée : celle du secteur, ou celle du département (seuils à part). */
  portee: PorteeAlerte = 'SECTEUR';
  private minuterie: ReturnType<typeof setInterval> | null = null;
  /** L'historique (alertes de plus de 12 h), ouvert par un lien, chargé par pages. */
  historiqueOuvert = false;
  historique: AlerteNaturelle[] = [];
  historiqueSuivant: string | null = null;

  readonly libellesReglages: Record<string, string> = { rayon_km: 'Rayon (km)' };

  ngOnInit(): void {
    const parametres = this.route?.snapshot.queryParamMap;
    this.institution = parametres?.get('institution') ?? null;
    this.equipe = this.institution ? parametres?.get('equipe') ?? null : null;
    this.charger(parametres?.get('alerte') ?? null);
    if (parametres?.get('historique')) { this.historiqueOuvert = true; }
    // L'alerte ouverte dont l'événement dure se relit toutes les deux minutes : sa carte le suit.
    this.minuterie = setInterval(() => {
      if (this.ouverte?.etat === 'en_cours') this.completer(this.ouverte.id);
    }, 120_000);
  }

  ngOnDestroy(): void {
    if (this.minuterie) clearInterval(this.minuterie);
  }

  /** Numéro de la dernière lecture de matrice lancée : une réponse plus ancienne est ignorée. */
  private lecture = 0;

  charger(alerteAOuvrir: string | null = null): void {
    this.chargement = true;
    const lecture = ++this.lecture;
    this.service.matrice(this.institution, this.equipe).subscribe({
      next: (matrice) => {
        // La réponse d'une institution quittée entre-temps ne s'affiche pas sous le nom de la
        // nouvelle, et ne redevient pas la cible des enregistrements.
        if (lecture !== this.lecture) { return; }
        this.appliquer(matrice);
        this.chargement = false;
        if (alerteAOuvrir) { this.ouvrirParId(alerteAOuvrir); }
        if (this.historiqueOuvert && !this.historique.length && matrice.alertes_anciennes) { this.chargerHistorique(); }
      },
      error: (e) => {
        if (lecture !== this.lecture) { return; }
        this.erreur = e?.error?.detail ?? e?.error?.institution ?? 'Impossible de charger les alertes automatiques.';
        this.chargement = false;
      },
    });
  }

  /** L'alerte ouverte par un lien quand elle n'est ni récente ni dans les pages d'historique chargées. */
  get ouverteHorsListes(): AlerteNaturelle | null {
    const o = this.ouverte;
    if (!o || this.matrice?.alertes.some(a => a.id === o.id) || this.historique.some(a => a.id === o.id)) return null;
    return o;
  }

  basculerHistorique(): void {
    this.historiqueOuvert = !this.historiqueOuvert;
    if (this.historiqueOuvert && !this.historique.length) this.chargerHistorique();
  }

  chargerHistorique(suite = false): void {
    if (!this.institution || this.enCours === 'historique') { return; }
    this.enCours = 'historique';
    const institution = this.institution, equipe = this.equipe;
    this.service.historique(institution, suite ? this.historiqueSuivant : null, equipe).subscribe({
      next: (page) => {
        if (institution !== this.institution || equipe !== this.equipe) { this.enCours = null; return; }
        this.historique = suite ? [...this.historique, ...page.alertes] : page.alertes;
        this.historiqueSuivant = page.suivant;
        this.enCours = null;
      },
      error: () => { this.erreur = 'Historique illisible.'; this.enCours = null; },
    });
  }

  changerInstitution(id: string): void {
    this.institution = id;
    this.equipe = null;
    this.portee = 'SECTEUR';
    this.repartir();
  }

  /** Ouvre la page d'une coordination départementale, ou revient à la vue d'ensemble (null). */
  ouvrirCoordination(id: string | null): void {
    this.equipe = id;
    this.portee = 'SECTEUR';
    this.repartir();
  }

  private repartir(): void {
    this.siegeChoisi = false;
    this.ouverte = null;
    this.historique = [];
    this.historiqueSuivant = null;
    // Les lignes de l'institution quittée ne restent pas réglables sous le nom de la nouvelle.
    this.familles = [];
    this.message = null;
    this.erreur = null;
    this.charger();
  }

  /** `garderLesSaisies` : les seuils modifiés mais pas encore enregistrés survivent à une action
   * qui relit toute la matrice (tout activer, tout couper, départements voisins). */
  private appliquer(matrice: MatriceAlertes, garderLesSaisies = false): void {
    const enAttente = new Map<string, Ligne>();
    if (garderLesSaisies && this.matrice?.institution.id === matrice.institution.id) {
      for (const f of this.familles) { for (const l of f.lignes) { if (l.modifiee) { enAttente.set(l.phenomene.code, l); } } }
    }
    this.matrice = matrice;
    this.institution = matrice.institution.id;
    // Une association nationale ouvre sur le modèle de ses coordinations.
    if (matrice.coordinations) { if (this.portee !== 'MODELE' && !this.siegeChoisi) { this.portee = 'MODELE'; } }
    else if (!matrice.options?.departement.actif) { this.portee = 'SECTEUR'; }
    const parFamille = new Map<string, Ligne[]>();
    for (const p of matrice.phenomenes) {
      const regle = this.regleDe(p);
      const valeurs = { ...p.conseille, ...(regle?.seuils ?? {}) };
      const reglages: Record<string, number> = {};
      for (const nom of Object.keys(p.reglages)) { reglages[nom] = valeurs[nom]; }
      const ligne: Ligne = {
        phenomene: p, actif: regle?.actif ?? false, alerte: valeurs['alerte'], exceptionnel: valeurs['exceptionnel'],
        reglages, application: regle?.application ?? true, email: regle?.email ?? true, radio: p.radio_possible && (regle?.radio_si_exceptionnel ?? true),
        nuit: regle?.silence_nuit ?? true, modifiee: false, enregistree: !!regle,
        suitModele: !!regle?.suit_modele,
      };
      const saisie = enAttente.get(p.code);
      if (saisie) {
        Object.assign(ligne, { alerte: saisie.alerte, exceptionnel: saisie.exceptionnel, reglages: saisie.reglages,
                               application: saisie.application, email: saisie.email, radio: saisie.radio, nuit: saisie.nuit,
                               modifiee: true });
      }
      parFamille.set(p.famille, [...(parFamille.get(p.famille) ?? []), ligne]);
    }
    this.familles = [...parFamille.entries()].map(([nom, lignes]) => ({ nom, lignes }));
  }

  private regleDe(p: PhenomeneAlerte): RegleAlerte | null {
    if (this.portee === 'MODELE') { return p.regle_modele ?? null; }
    return (this.portee === 'DEPARTEMENT' ? p.regle_departement : p.regle) ?? null;
  }

  changerPortee(portee: PorteeAlerte): void {
    if (!this.matrice || portee === this.portee) { return; }
    this.portee = portee;
    this.siegeChoisi = portee === 'SECTEUR';
    this.message = null;
    this.appliquer(this.matrice);
  }

  /** Association nationale : l'onglet « commune du siège » a été choisi plutôt que le modèle. */
  private siegeChoisi = false;

  /** Les réglages affichés sont-ils modifiables ? Le modèle : le bureau ; une coordination : ses
   * cadres et ceux au-dessus. Pour une collectivité, le serveur tranche à l'enregistrement. */
  get modifiable(): boolean {
    if (this.matrice?.equipe) { return this.matrice.equipe.peut_regler; }
    return this.portee !== 'MODELE' || !!this.matrice?.modele_modifiable;
  }

  /** La coordination (ou plusieurs) qu'on active ou qu'on coupe ; les refus sont dits un par un. */
  activerCoordinations(demande: { equipes: string[]; active: boolean }): void {
    if (!this.institution || !this.matrice || this.enCours === 'coordinations') { return; }
    const institution = this.institution, page = this.equipe;
    const noms = new Map((this.matrice.coordinations ?? []).map(c => [c.id, c.libelle]));
    this.enCours = 'coordinations';
    this.erreur = null;
    this.message = null;
    this.service.activerCoordinations(institution, demande.equipes, demande.active).subscribe({
      next: (r) => {
        this.enCours = null;
        if (institution !== this.institution || page !== this.equipe) { return; }
        // Depuis la page d'une coordination, on y reste : la réponse est la vue d'ensemble.
        if (page) { this.charger(); } else { this.appliquer(r, true); }
        if (r.faites) {
          this.message = demande.active
            ? `Alertes activées pour ${r.faites} département${r.faites > 1 ? 's' : ''}.`
            : `Alertes coupées pour ${r.faites} département${r.faites > 1 ? 's' : ''}. Les réglages sont gardés.`;
        }
        if (r.refus.length) {
          this.erreur = r.refus.map(x => noms.has(x.equipe) && !x.motif.includes('personne') ? `${noms.get(x.equipe)} : ${x.motif}` : x.motif).join(' ');
        }
      },
      error: (e) => { this.enCours = null; this.erreur = e?.error?.detail ?? 'Activation impossible.'; },
    });
  }

  reprendreModele(ligne: Ligne | null = null): void {
    if (!this.institution || !this.equipe) { return; }
    if (!ligne && !confirm('Reprendre tous les réglages du modèle national ? Les adaptations de cette coordination seront perdues.')) { return; }
    const equipe = this.equipe;
    this.enCours = ligne?.phenomene.code ?? 'tout';
    this.erreur = null;
    this.service.reprendreModele(this.institution, equipe, ligne?.phenomene.code).subscribe({
      next: (matrice) => {
        this.enCours = null;
        if (equipe !== this.equipe) { return; }
        if (ligne) { ligne.modifiee = false; }
        this.appliquer(matrice, !!ligne);
        this.message = ligne ? `${ligne.phenomene.libelle} : réglages du modèle national.` : 'Tous les réglages suivent le modèle national.';
      },
      error: (e) => { this.enCours = null; this.erreur = e?.error?.detail ?? 'Action impossible.'; },
    });
  }

  /** Départements voisins (structure départementale) ou département (commune), 18/12/2026. */
  changerOption(nom: 'voisins' | 'departement', actif: boolean): void {
    if (!this.institution) { return; }
    this.enCours = 'options';
    this.erreur = null;
    const institution = this.institution;
    this.service.options(institution, { [nom]: actif }).subscribe({
      next: (matrice) => {
        if (institution !== this.institution) { this.enCours = null; return; }
        if (nom === 'departement') { this.portee = actif ? 'DEPARTEMENT' : 'SECTEUR'; }
        // Les seuils en attente valent pour la portée affichée : ils ne suivent pas un changement de portée.
        this.appliquer(matrice, nom === 'voisins');
        this.enCours = null;
        this.message = nom === 'voisins'
          ? (actif ? 'Les alertes des départements voisins sont ajoutées.' : 'Les départements voisins ne sont plus surveillés.')
          : (actif ? 'Alertes sur le département : réglez leurs seuils ci-dessous.' : 'Les alertes sur le département sont coupées.');
      },
      error: (e) => { this.erreur = e?.error?.voisins ?? e?.error?.departement ?? 'Réglage non enregistré.'; this.enCours = null; },
    });
  }

  get actives(): number {
    return this.familles.reduce((n, f) => n + f.lignes.filter(l => l.actif).length, 0);
  }

  get total(): number {
    return this.familles.reduce((n, f) => n + f.lignes.length, 0);
  }

  libelleValeur(p: PhenomeneAlerte, valeur: number): string {
    return p.echelle[String(valeur)] ?? `${valeur}`;
  }

  /** Les valeurs qu'un sélecteur propose pour une échelle (couleurs, niveaux). */
  valeursEchelle(p: PhenomeneAlerte): number[] {
    return Object.keys(p.echelle).map(Number).filter(v => v >= p.minimum && v <= p.maximum).sort((a, b) => a - b);
  }

  aUneEchelle(p: PhenomeneAlerte): boolean {
    return Object.keys(p.echelle).length > 0;
  }

  nomsReglages(p: PhenomeneAlerte): string[] {
    return Object.keys(p.reglages);
  }

  toucher(ligne: Ligne): void {
    ligne.modifiee = true;
    this.message = null;
  }

  basculer(ligne: Ligne): void {
    const avant = ligne.actif;
    ligne.actif = !ligne.actif;
    // Si l'enregistrement échoue, l'interrupteur revient où le serveur l'a laissé.
    this.enregistrer(ligne, () => { ligne.actif = avant; });
  }

  enregistrer(ligne: Ligne, siEchec?: () => void): void {
    if (!this.institution) { return; }
    this.enCours = ligne.phenomene.code;
    this.erreur = null;
    const regle: Partial<RegleAlerte> = {
      actif: ligne.actif, application: ligne.application, email: ligne.email, radio_si_exceptionnel: ligne.radio, silence_nuit: ligne.nuit,
      seuils: { alerte: Number(ligne.alerte), exceptionnel: Number(ligne.exceptionnel), ...ligne.reglages },
    };
    const portee = this.portee;
    this.service.enregistrer(this.institution, ligne.phenomene.code, regle, portee, this.equipe).subscribe({
      next: (enregistree) => {
        ligne.modifiee = false;
        ligne.enregistree = true;
        ligne.suitModele = !!enregistree.suit_modele;
        if (portee === 'MODELE') { ligne.phenomene.regle_modele = enregistree; }
        else if (portee === 'DEPARTEMENT') { ligne.phenomene.regle_departement = enregistree; } else { ligne.phenomene.regle = enregistree; }
        this.enCours = null;
        this.message = `${ligne.phenomene.libelle} : ${enregistree.actif ? 'alerte active' : 'alerte coupée'}.`;
      },
      error: (e) => {
        siEchec?.();
        this.erreur = e?.error?.seuils ?? e?.error?.detail ?? 'Enregistrement impossible.';
        this.enCours = null;
      },
    });
  }

  tout(actif: boolean): void {
    if (!this.institution) { return; }
    if (actif && !confirm('Activer toutes les alertes avec les valeurs conseillées ? Les réglages déjà faits sont gardés.')) {
      return;
    }
    const nom = this.portee === 'MODELE' ? 'toutes les coordinations qui suivent le modèle national'
      : this.matrice?.equipe?.nom ?? this.matrice?.institution?.nom;
    if (!actif && !confirm(`Couper toutes les alertes automatiques${nom ? ' de ' + nom : ''} ? `
      + 'Plus aucune alerte (vigilance, crues, feux…) ne sera envoyée tant qu\'elles ne sont pas réactivées.')) {
      return;
    }
    this.enCours = 'tout';
    const institution = this.institution, equipe = this.equipe;
    this.service.toutes(institution, actif, this.portee, equipe).subscribe({
      next: (matrice) => {
        if (institution !== this.institution || equipe !== this.equipe) { this.enCours = null; return; }
        this.appliquer(matrice, true);
        this.enCours = null;
        this.message = actif ? 'Toutes les alertes sont actives.' : 'Toutes les alertes sont coupées.';
      },
      error: () => { this.erreur = 'Action impossible.'; this.enCours = null; },
    });
  }

  /** L'alerte ouverte se relit en entier : sa carte et le pourquoi ne viennent pas avec la liste. */
  ouvrir(alerte: AlerteNaturelle): void {
    if (this.ouverte?.id === alerte.id) { this.ouverte = null; return; }
    this.ouverte = alerte;
    this.completer(alerte.id);
  }

  private ouvrirParId(id: string): void {
    const connue = this.matrice?.alertes.find(a => a.id === id);
    if (connue) this.ouverte = connue;
    // Lien d'un courriel vers une alerte de plus de 12 h : elle s'affiche en tête de l'historique.
    else if (!this.historiqueOuvert) { this.historiqueOuvert = true; this.chargerHistorique(); }
    this.completer(id);
  }

  private completer(id: string): void {
    this.service.alerte(id).subscribe({
      next: (complete) => { if (!this.ouverte || this.ouverte.id === id) this.ouverte = complete; },
      error: () => {},
    });
  }

  /** La déclaration de crise habituelle, préremplie : rien n'est créé avant qu'on la valide. */
  ouvrirUneCrise(alerte: AlerteNaturelle): void {
    this.service.preremplirCrise(alerte.id).subscribe({
      next: (p) => this.router.navigate(['/crisis-declaration'], {
        queryParams: {
          type: p.type, titre: p.titre, description: p.description, latitude: p.latitude, longitude: p.longitude,
          alerte: alerte.id,
        },
      }),
      error: () => this.erreur = 'Préparation de la crise impossible.',
    });
  }

  /** Une campagne « Crise à venir » en brouillon, ouverte dans son écran pour relecture. */
  demanderDisponibilites(alerte: AlerteNaturelle): void {
    this.enCours = `dispo-${alerte.id}`;
    this.service.demanderDisponibilites(alerte.id).subscribe({
      next: (maj) => {
        this.enCours = null;
        alerte.campagne = maj.campagne;
        this.router.navigate(['/admin/campagnes-disponibilite'], {
          queryParams: { institution: maj.institution, campagne: maj.campagne },
        });
      },
      error: (e) => {
        this.enCours = null;
        this.erreur = e?.error?.detail ?? 'Préparation de la demande impossible.';
      },
    });
  }
}
