import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { HabilitationRegistreService, PersonneVulnerableService } from '../../services/vulnerabilite.service';
import { PersonneVulnerable, EtatRattachement, ExpositionRegistre } from '../../shared/models/vulnerabilite.model';
import { EtatRegistreVulnerables } from '../../shared/models/habilitation-registre.model';
import { PersonneVulnerableModalComponent } from './personne-vulnerable-modal/personne-vulnerable-modal.component';
import { EngagementSecretModalComponent } from './engagement-secret-modal/engagement-secret-modal.component';

/** Le coffre (05/12/2026) : noms et adresses du registre ne s'ouvrent que par lui. 429 : son
 *  plafond horaire de lecture est atteint ; 503 : il ne répond pas. Le message du serveur dit
 *  quoi faire (attendre, ou se servir du PDF imprimé). Le PDF arrive en Blob : message fixe. */
export function messageCoffre(err: { status?: number; error?: unknown }): string | null {
  if (err?.status !== 429 && err?.status !== 503) return null;
  const detail = (err.error as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail) return detail;
  return err.status === 429
    ? 'Plafond de lecture des données protégées atteint pour cette heure. Réessayez plus tard.'
    : 'Le coffre des données protégées ne répond pas : le PDF imprimé du registre reste la copie de secours.';
}

/**
 * Registre communal des personnes vulnérables (recensement PCS, voir PersonneVulnerable côté
 * backend).
 *
 * **L'état des droits est chargé avant les fiches, et conditionne tout le reste.** C'est ce que
 * demande l'art. R. 121-7 du CASF : l'accès suppose une désignation nominative par le maire, et
 * l'engagement au secret professionnel de la personne désignée. Trois situations, donc, avant
 * d'afficher quoi que ce soit :
 *
 * - **aucun titre** : on explique quoi faire (demander son habilitation) et on ne charge rien ;
 * - **désigné mais pas encore engagé** : le disclaimer bloquant, à la première connexion après
 *   l'attribution des droits. Le serveur ne renverrait de toute façon aucune fiche ;
 * - **en règle** : les fiches, sous un bandeau de rappel du secret affiché en permanence.
 *
 * Cette page ne décide d'aucune permission — elle montre ce que le serveur accepte de renvoyer
 * (voir core/vulnerabilites.py) et dit *pourquoi* quand il refuse. Les deux textes juridiques
 * viennent du serveur, jamais du bundle : ce qu'on fait signer doit avoir une version unique.
 *
 * Catégories de vulnérabilité volontairement fonctionnelles/opérationnelles uniquement (voir
 * TypeVulnerabilite) — jamais un diagnostic médical, c'est ce qui tient le registre hors du
 * champ de l'art. 9 du RGPD.
 */
@Component({
  selector: 'app-personnes-vulnerables',
  standalone: true,
  imports: [CommonModule, FormsModule, PersonneVulnerableModalComponent, EngagementSecretModalComponent],
  templateUrl: './personnes-vulnerables.component.html',
  styleUrl: './personnes-vulnerables.component.scss',
})
export class PersonnesVulnerablesComponent implements OnInit, OnDestroy {
  personnes: PersonneVulnerable[] = [];
  searchQuery = '';
  isLoading = true;
  errorMessage = '';

  etat: EtatRegistreVulnerables | null = null;

  modalOpen = false;
  editingPersonne: PersonneVulnerable | null = null;

  /** Commune dont on édite le registre, quand les fiches en couvrent plusieurs (délégation). */
  communeAImprimer = '';
  editionEnCours = false;

  constructor(
    private personneVulnerableService: PersonneVulnerableService,
    private habilitationService: HabilitationRegistreService,
  ) {}

  ngOnInit(): void {
    this.chargerEtat();
  }

  ngOnDestroy(): void {
    clearTimeout(this.relectureApresReleve);
  }

  /** Une habilitation non contresignée n'ouvre aucune fiche : on ne demande donc même pas la
   * liste tant que l'engagement n'est pas pris, pour ne pas afficher un tableau vide qui
   * ressemblerait à un registre vide. */
  private chargerEtat(): void {
    this.isLoading = true;
    this.habilitationService.monEtat().subscribe({
      next: (etat) => {
        this.etat = etat;
        if (etat.a_un_titre && etat.engagement_signe) {
          this.load();
        } else {
          this.isLoading = false;
        }
      },
      error: () => {
        this.errorMessage = "Impossible de vérifier vos droits d'accès au registre.";
        this.isLoading = false;
      },
    });
  }

  onEngagementSigne(): void {
    // Relire l'état plutôt que de basculer un drapeau local : c'est le serveur qui décide si
    // l'engagement compte (bonne version, titre toujours valide).
    this.chargerEtat();
  }

  private load(): void {
    this.isLoading = true;
    this.errorMessage = '';
    this.personneVulnerableService.getAll().subscribe({
      next: (personnes) => {
        this.personnes = personnes;
        this.isLoading = false;
        if (this.peutEcrire) this.chargerRattachement();
      },
      error: (err) => {
        this.errorMessage = messageCoffre(err) ?? 'Impossible de charger le registre des personnes vulnérables.';
        this.isLoading = false;
      },
    });
  }

  /** Où en est le rattachement des fiches aux adresses de la commune (personnes habilitées). */
  rattachement: EtatRattachement | null = null;
  exposition: ExpositionRegistre | null = null;
  rattachementOuvert = false;
  rattachementEnCours = '';

  /** La commune sur laquelle portent le rattachement et l'exposition. */
  private communeCourante(): string | undefined {
    return this.communes.length === 1 ? this.communes[0] : (this.communeAImprimer || undefined);
  }

  /**
   * Relit l'état du rattachement, et l'exposition si demandé.
   *
   * Chacune de ces deux lectures fait rouvrir par le serveur, dans le coffre, toutes les fiches
   * non rattachées ; la liste du registre, elle, les rouvre toutes. Ces ouvertures sont comptées
   * par heure, par compte et pour toutes les collectivités ensemble : les refaire après chaque
   * geste épuisait le plafond en quelques clics et fermait le registre à tout le monde. Les
   * gestes d'une fiche (rattacher, enregistrer, radier) mettent donc l'écran à jour avec la
   * réponse du serveur, sans relire.
   */
  private chargerRattachement(avecExposition = true): void {
    const commune = this.communeCourante();
    if (this.communes.length > 1 && !commune) return;      // plusieurs communes : attendre le choix
    this.personneVulnerableService.rattachement(commune).subscribe({
      next: (etat) => this.rattachement = etat,
      error: (err) => this.signalerPlafond(err),
    });
    if (avecExposition) this.chargerExposition();
  }

  private chargerExposition(): void {
    const commune = this.communeCourante();
    if (this.communes.length > 1 && !commune) return;
    this.personneVulnerableService.exposition(commune).subscribe({
      next: (e) => this.exposition = e,
      error: (err) => this.signalerPlafond(err),
    });
  }

  /** Une lecture secondaire qui échoue reste discrète, sauf si c'est le coffre qui refuse
   * (plafond de lecture atteint) : cela, la personne doit le savoir. */
  private signalerPlafond(err: { status?: number; error?: unknown }): void {
    const message = messageCoffre(err);
    if (message) this.errorMessage = message;
  }

  /** Relevé des adresses demandé d'ici (sans simulation) : on relit le rattachement ensuite. */
  releveDemande = false;
  private relectureApresReleve?: ReturnType<typeof setTimeout>;

  releverAdresses(): void {
    const commune = this.communeCourante();
    this.personneVulnerableService.releverAdresses(commune).subscribe({
      next: () => {
        this.releveDemande = true;
        clearTimeout(this.relectureApresReleve);
        this.relectureApresReleve = setTimeout(() => this.chargerRattachement(), 180_000);
      },
      error: () => { this.errorMessage = "Le relevé des adresses n'a pas pu être demandé."; },
    });
  }

  /** Pose dans la liste la fiche telle que le serveur vient de la rendre. */
  private poserFiche(fiche: PersonneVulnerable): void {
    this.personnes = this.personnes.some(p => p.id === fiche.id)
      ? this.personnes.map(p => (p.id === fiche.id ? fiche : p))
      : [...this.personnes, fiche];
  }

  /** L'exposition connue d'une fiche ne vaut plus quand son adresse ou son rattachement change. */
  private oublierExposition(ficheId: string): void {
    if (!this.exposition) return;
    const seuils = { ...this.exposition.seuils };
    const degats = { ...this.exposition.degats };
    delete seuils[ficheId];
    delete degats[ficheId];
    this.exposition = { ...this.exposition, seuils, degats };
  }

  rattacher(ficheId: string, banId: string): void {
    if (this.rattachementEnCours) return;
    this.rattachementEnCours = ficheId;
    this.personneVulnerableService.rattacher(ficheId, banId).subscribe({
      next: (fiche) => {
        this.rattachementEnCours = '';
        this.poserFiche(fiche);
        this.oublierExposition(ficheId);
        const etat = this.rattachement;
        if (!etat) return;
        const traitee = etat.a_rattacher.find(f => f.id === ficheId);
        const reste = etat.a_rattacher.filter(f => f.id !== ficheId);
        const etaitExacte = !!traitee?.propositions?.[0]?.exacte;
        this.rattachement = {
          ...etat,
          a_rattacher: reste,
          rattachees: etat.rattachees + (traitee ? 1 : 0),
          exactes: Math.max(0, etat.exactes - (etaitExacte ? 1 : 0)),
        };
        // Plus rien à rattacher : la relecture ne rouvre alors aucune fiche, et donne
        // l'exposition de toutes les adresses.
        if (!reste.length) this.chargerRattachement();
      },
      error: (err) => {
        this.rattachementEnCours = '';
        this.errorMessage = messageCoffre(err) ?? "Cette fiche n'a pas pu être rattachée.";
      },
    });
  }

  rattacherExactes(): void {
    if (this.rattachementEnCours) return;
    this.rattachementEnCours = 'toutes';
    const commune = this.communeCourante();
    this.personneVulnerableService.rattacherExactes(commune).subscribe({
      next: (etat) => {
        this.rattachementEnCours = '';
        // La réponse EST le nouvel état du rattachement : on ne le redemande pas. Seules la
        // liste (plusieurs fiches ont changé) et l'exposition sont relues, une fois.
        this.rattachement = etat;
        this.personneVulnerableService.getAll().subscribe({
          next: (personnes) => { this.personnes = personnes; this.chargerExposition(); },
          error: (err) => {
            this.errorMessage = messageCoffre(err) ?? "Le rattachement est fait, mais la liste n'a pas pu être relue.";
          },
        });
      },
      error: (err) => {
        this.rattachementEnCours = '';
        this.errorMessage = messageCoffre(err) ?? 'Le rattachement n’a pas abouti.';
      },
    });
  }

  /** Ce que le lien dit d'une fiche : niveau d'eau qui atteint son adresse, dégâts constatés. */
  situation(personne: PersonneVulnerable): string {
    const morceaux: string[] = [];
    const seuil = this.exposition?.seuils?.[personne.id];
    if (seuil !== undefined) morceaux.push(seuil === null ? 'au sec (simulation)' : `eau dès ${String(seuil).replace('.', ',')} m (simulation)`);
    const degats = this.exposition?.degats?.[personne.id];
    if (degats) morceaux.push(degats.toLowerCase());
    return morceaux.join(' — ');
  }

  /** Le disclaimer de première connexion : un titre d'accès, mais pas encore d'engagement. */
  get engagementARemplir(): boolean {
    return !!this.etat?.engagement_a_signer;
  }

  get sansTitre(): boolean {
    return !!this.etat && !this.etat.a_un_titre;
  }

  /** Un administrateur de la plateforme lit pour l'exploitation mais n'inscrit personne : le
   * registre est tenu par la collectivité (R. 121-7). Masquer le bouton plutôt que de le
   * laisser mener à un 403. */
  get peutEcrire(): boolean {
    return !!this.etat?.a_un_titre
      && this.etat.engagement_signe
      && !this.etat.lecture_seule_administrateur;
  }

  get filteredPersonnes(): PersonneVulnerable[] {
    const q = this.searchQuery.trim().toLowerCase();
    if (!q) return this.personnes;
    return this.personnes.filter(p =>
      `${p.nom} ${p.prenom} ${p.adresse}`.toLowerCase().includes(q)
    );
  }

  openCreateModal(): void {
    this.editingPersonne = null;
    this.modalOpen = true;
  }

  openEditModal(personne: PersonneVulnerable): void {
    this.editingPersonne = personne;
    this.modalOpen = true;
  }

  closeModal(): void {
    this.modalOpen = false;
    this.editingPersonne = null;
  }

  /** La fenêtre rend la fiche enregistrée : elle est posée dans la liste telle quelle. Seul
   * l'état du rattachement est relu (la fiche peut être nouvelle, ou son adresse avoir changé). */
  onSaved(fiche?: PersonneVulnerable): void {
    this.closeModal();
    if (!fiche?.id) { this.load(); return; }
    this.poserFiche(fiche);
    this.oublierExposition(fiche.id);
    if (this.peutEcrire) this.chargerRattachement(false);
  }

  /** Les communes présentes dans les fiches affichées. Une mairie n'en a qu'une ; une
   * institution qui tient le registre par délégation peut en avoir plusieurs, et le registre
   * s'édite commune par commune — c'est à la commune qu'il appartient. */
  get communes(): string[] {
    return [...new Set(this.personnes.map(p => p.commune_code).filter(Boolean))].sort();
  }

  /** Édite le registre en PDF : l'annexe nominative du plan communal de sauvegarde.
   *
   * La confirmation n'est pas une formalité : une fois le fichier sur le poste, plus rien ne le
   * protège que la personne qui l'a demandé. Son nom figure au pied de chaque page. */
  imprimerRegistre(): void {
    const communes = this.communes;
    const commune = communes.length > 1 ? this.communeAImprimer : communes[0];
    if (communes.length > 1 && !commune) {
      this.errorMessage = 'Choisissez la commune dont vous éditez le registre.';
      return;
    }
    if (!confirm(
      'Vous allez éditer un document nominatif couvert par le secret professionnel.\n\n'
      + "Votre nom et l'heure figureront au pied de chaque page, et cette édition est inscrite "
      + 'à la main courante. Gardez le document sous clé et détruisez-le dès qu\'il ne sert plus.\n\n'
      + 'Éditer le registre ?')) return;

    this.editionEnCours = true;
    this.errorMessage = '';
    this.personneVulnerableService.pdf(commune).subscribe({
      next: (blob) => {
        this.editionEnCours = false;
        const url = URL.createObjectURL(blob);
        const lien = document.createElement('a');
        lien.href = url;
        lien.download = `registre-personnes-vulnerables${commune ? '-' + commune : ''}.pdf`;
        lien.click();
        URL.revokeObjectURL(url);
      },
      error: (err) => {
        this.editionEnCours = false;
        this.errorMessage = messageCoffre(err)
          ?? "Impossible d'éditer le registre. Vérifiez que vous êtes toujours désigné pour le tenir.";
      },
    });
  }

  radierPersonne(personne: PersonneVulnerable, event: Event): void {
    event.stopPropagation();
    if (!confirm(`Radier la fiche de « ${personne.prenom} ${personne.nom} » du registre ?`)) return;
    this.personneVulnerableService.radier(personne.id).subscribe({
      next: () => {
        // La fiche quitte la liste et le rattachement, sans relire le registre entier.
        this.personnes = this.personnes.filter(p => p.id !== personne.id);
        this.oublierExposition(personne.id);
        const etat = this.rattachement;
        if (etat) {
          const attendait = etat.a_rattacher.some(f => f.id === personne.id);
          this.rattachement = {
            ...etat,
            fiches: Math.max(0, etat.fiches - 1),
            rattachees: Math.max(0, etat.rattachees - (attendait ? 0 : 1)),
            a_rattacher: etat.a_rattacher.filter(f => f.id !== personne.id),
          };
        }
      },
      error: () => this.errorMessage = 'Impossible de radier cette fiche.',
    });
  }
}
