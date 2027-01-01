import { Component, ElementRef, HostBinding, OnDestroy, OnInit, ViewChild, computed, effect, inject, signal, untracked } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Observable, Subscription, catchError, forkJoin, of } from 'rxjs';
import { CelluleCriseService } from '../../services/cellule-crise.service';
import { DossierService } from '../../services/dossier.service';
import { TeamService } from '../../services/team.service';
import { JournalCollectiviteService } from '../../services/journal-collectivite.service';
import { CelluleCrise } from '../../shared/models/cellule-crise.model';
import { Dossier } from '../../shared/models/dossier.model';
import { Team } from '../../shared/models/team.model';
import { JournalCollectivite, NouvelleEntree } from '../../shared/models/journal-collectivite.model';
import { filDeLaCellule } from '../../shared/utils/main-courante';
import { SaisieMainCouranteComponent } from '../../shared/components/common/saisie-main-courante/saisie-main-courante.component';
import { pollWhileVisible } from '../../shared/utils/polling.util';
import { dureeDepuis } from '../../shared/utils/duree.util';
import { TableauPluieComponent } from '../../shared/components/meteo/episode-pluie/tableau-pluie.component';
import { PilotageService, TableauxSituation } from '../pilotage.service';

const CLOS = ['RESOLU', 'CLOTURE'];
const RAFRAICHISSEMENT_MS = 60_000;
/** Au-delà, les chiffres affichés ne sont plus « à jour » : l'écran le dit en évidence. */
const AGE_PERIME_MS = 2 * 60_000;

interface VerrouEcran { release(): Promise<void>; addEventListener(type: 'release', f: () => void): void; }
type NavigateurAvecVerrou = Navigator & { wakeLock?: { request(type: 'screen'): Promise<VerrouEcran> } };

/** Une lecture secondaire de la situation. Refusée par le serveur (ce compte ne l'a pas), elle
 * vaut `vide` ; en panne passagère, elle vaut `undefined` et l'écran garde ce qu'il affichait. */
function secondaire<T>(lecture: Observable<T>, vide: T): Observable<T | undefined> {
  return lecture.pipe(catchError((e: { status?: number }) => of(e?.status === 403 || e?.status === 404 ? vide : undefined)));
}

/** Ce que la situation doit faire remonter en premier : un dossier urgent ou signalé important. */
export function dossiersPrioritaires(dossiers: Dossier[], criseId: string): Dossier[] {
  const rang = (d: Dossier) => (d.priorite === 'URGENTE' ? 0 : 2) + (d.important ? 0 : 1);
  return dossiers
    .filter(d => d.crise === criseId && !CLOS.includes(d.statut) && (d.priorite === 'URGENTE' || d.important))
    .sort((a, b) => rang(a) - rang(b) || (a.date_creation ?? '').localeCompare(b.date_creation ?? ''));
}

/**
 * La situation de la crise, d'un coup d'œil : l'écran d'accueil du poste de pilotage
 * (directeur des opérations, sur iPad). Ce qui attend une décision, ce qui est urgent, qui est
 * engagé, et la main courante, où il écrit sans changer d'écran. Relu chaque minute tant que
 * l'écran est visible. Le détail reste dans la cellule de crise et l'administration.
 */
@Component({
  selector: 'app-pilotage-situation',
  imports: [DatePipe, FormsModule, RouterLink, SaisieMainCouranteComponent, TableauPluieComponent],
  templateUrl: './pilotage-situation.component.html',
  styleUrl: './pilotage-situation.component.scss',
})
export class PilotageSituationComponent implements OnInit, OnDestroy {
  readonly pilotage = inject(PilotageService);
  private cellules = inject(CelluleCriseService);
  private dossiersService = inject(DossierService);
  private equipesService = inject(TeamService);
  private journalService = inject(JournalCollectiviteService);

  readonly cellule = signal<CelluleCrise | null>(null);
  readonly dossiers = signal<Dossier[]>([]);
  readonly equipes = signal<Team[]>([]);
  readonly journal = signal<JournalCollectivite[]>([]);
  readonly chargement = signal(true);
  readonly erreur = signal<string | null>(null);
  /** L'heure de la dernière relève RÉUSSIE : ce qui est à l'écran date de là. */
  readonly misAJourLe = signal<Date | null>(null);
  /** Pourquoi la dernière relève a échoué ; null quand elle a abouti. */
  readonly releveEnEchec = signal<string | null>(null);
  /** Vrai quand la dernière relève a abouti sans la cellule, la main courante ou les tableaux :
   * ceux-là gardent leur valeur précédente. */
  readonly partielle = signal(false);
  private readonly maintenant = signal(Date.now());
  private horloge = setInterval(() => this.maintenant.set(Date.now()), 15_000);
  /** Minutes écoulées depuis la dernière relève réussie. */
  readonly ageMinutes = computed(() => {
    const le = this.misAJourLe();
    return le ? Math.max(0, Math.floor((this.maintenant() - le.getTime()) / 60_000)) : 0;
  });
  /** Vrai quand la situation affichée a plus de deux minutes : sur un écran mural, personne ne
   * « rouvre » la page, il faut que l'ancienneté saute aux yeux. */
  readonly perimee = computed(() => {
    const le = this.misAJourLe();
    return !!le && this.maintenant() - le.getTime() >= AGE_PERIME_MS;
  });
  readonly ecranAllume = signal(false);
  readonly ecriture = signal(false);
  /** L'écran mural (16/12/2026, d'après StockPulse) : la situation en plein écran, en lecture
   * seule, sur une télévision ou un iPad posé dans la salle de crise. */
  readonly mural = signal(false);
  private hote = inject(ElementRef<HTMLElement>);
  @HostBinding('class.mural') get estMural(): boolean { return this.mural(); }
  readonly dureeDepuis = dureeDepuis;

  readonly prioritaires = computed(() => {
    const id = this.pilotage.criseId();
    return id ? dossiersPrioritaires(this.dossiers(), id) : [];
  });
  readonly ouverts = computed(() => this.dossiers().filter(d => d.crise === this.pilotage.criseId() && !CLOS.includes(d.statut)));
  readonly sansEquipe = computed(() => this.ouverts().filter(d => !d.equipe).length);
  readonly engagees = computed(() => this.equipes().filter(e => !!e.engagement_debut)
    .sort((a, b) => (a.engagement_debut ?? '').localeCompare(b.engagement_debut ?? '')));
  readonly aAffecter = computed(() => {
    const c = this.cellule()?.compteurs;
    return c ? c.dossiers_ressource_en_attente + c.dossiers_moyen_en_attente + c.dossiers_non_qualifies_en_attente : null;
  });

  sousTitre(e: Team): string {
    return [e.mission_active_titre, e.leader_nom ? `chef : ${e.leader_nom}` : null].filter(Boolean).join(' · ');
  }

  libelleStatut(statut: string): string {
    const texte = (statut || '').toLowerCase().replace(/_/g, ' ');
    return texte.charAt(0).toUpperCase() + texte.slice(1);
  }

  private abonnement?: Subscription;
  /** Veille de la zone, accueil, dégâts, moyens, radio (23/11/2026). */
  readonly tableaux = signal<TableauxSituation | null>(null);
  private verrou: VerrouEcran | null = null;

  constructor() {
    // Une autre crise choisie dans l'en-tête : tout est relu pour elle.
    effect(() => {
      const id = this.pilotage.criseId();
      this.abonnement?.unsubscribe();
      untracked(() => {
        // Rien de la crise quittée ne reste sous le nom de la nouvelle, même si sa première
        // lecture échoue.
        this.cellule.set(null);
        this.dossiers.set([]);
        this.equipes.set([]);
        this.journal.set([]);
        this.tableaux.set(null);
        this.misAJourLe.set(null);
        this.releveEnEchec.set(null);
        this.partielle.set(false);
        this.erreur.set(null);
        if (id) this.suivre(id);
      });
    });
  }

  ngOnInit(): void {
    document.addEventListener('visibilitychange', this.reprendreLEcran);
  }

  ngOnDestroy(): void {
    this.abonnement?.unsubscribe();
    clearInterval(this.horloge);
    document.removeEventListener('visibilitychange', this.reprendreLEcran);
    this.verrou?.release().catch(() => {});
  }

  private suivre(criseId: string): void {
    this.chargement.set(true);
    this.abonnement = pollWhileVisible(() => forkJoin({
      cellule: secondaire<CelluleCrise | null>(this.cellules.get(criseId), null),
      dossiers: this.dossiersService.getAll(),
      equipes: this.equipesService.getAll(),
      journal: secondaire<JournalCollectivite[]>(this.journalService.getAll(criseId), []),
      tableaux: secondaire<TableauxSituation | null>(this.pilotage.situation(criseId), null),
    }), RAFRAICHISSEMENT_MS, {
      // Une relève en échec n'arrête plus la suivante : on garde ce qui est affiché, daté, et on
      // dit pourquoi ce n'est plus à jour.
      surErreur: (e) => {
        this.chargement.set(false);
        this.maintenant.set(Date.now());
        this.releveEnEchec.set(this.pilotage.motif(e));
      },
    }).subscribe({
      next: ({ cellule, dossiers, equipes, journal, tableaux }) => {
        if (tableaux !== undefined) this.tableaux.set(tableaux);
        if (cellule !== undefined) this.cellule.set(cellule);
        this.dossiers.set(dossiers);
        this.equipes.set(equipes.filter(e => e.actif !== false && e.assigned_crisis_ids?.includes(criseId)));
        if (journal !== undefined) this.journal.set(filDeLaCellule(journal).sort((a, b) => b.date_creation.localeCompare(a.date_creation)).slice(0, 8));
        this.partielle.set(tableaux === undefined || cellule === undefined || journal === undefined);
        this.misAJourLe.set(new Date());
        this.maintenant.set(Date.now());
        this.releveEnEchec.set(null);
        this.erreur.set(null);
        this.chargement.set(false);
      },
    });
  }

  @ViewChild(SaisieMainCouranteComponent) saisie?: SaisieMainCouranteComponent;

  ecrire(entree: NouvelleEntree): void {
    const criseId = this.pilotage.criseId();
    if (!entree.contenu || !criseId || this.ecriture()) return;
    this.ecriture.set(true);
    this.journalService.create(entree.contenu, criseId,
      { categorie: entree.categorie, importance: entree.importance, origine: entree.origine }).subscribe({
      next: (e) => {
        this.journal.update(j => [e, ...j].slice(0, 8));
        this.saisie?.vider();
        this.ecriture.set(false);
      },
      error: () => {
        this.ecriture.set(false);
        this.erreur.set('L\'entrée n\'a pas été enregistrée dans la main courante. Réessayez.');
      },
    });
  }

  async basculerMural(): Promise<void> {
    if (this.mural()) {
      this.mural.set(false);
      if (document.fullscreenElement) { await document.exitFullscreen().catch(() => {}); }
      return;
    }
    this.mural.set(true);
    if (!this.verrou) { await this.allumer(); }
    const element = this.hote.nativeElement as HTMLElement;
    await element.requestFullscreen?.().catch(() => {});
    // Sortir du plein écran (touche Échap) quitte aussi l'écran mural.
    const sortie = () => { if (!document.fullscreenElement) { this.mural.set(false); document.removeEventListener('fullscreenchange', sortie); } };
    document.addEventListener('fullscreenchange', sortie);
  }

  /** « Garder l'écran allumé » : un iPad posé sur la table du PC de crise ne doit pas s'éteindre. */
  async basculerEcran(): Promise<void> {
    if (this.verrou) {
      await this.verrou.release().catch(() => {});
      this.verrou = null;
      this.ecranAllume.set(false);
      return;
    }
    await this.allumer();
  }

  private async allumer(): Promise<void> {
    try {
      const verrou = await (navigator as NavigateurAvecVerrou).wakeLock?.request('screen');
      if (!verrou) { this.erreur.set('Ce navigateur ne sait pas garder l\'écran allumé.'); return; }
      this.verrou = verrou;
      this.ecranAllume.set(true);
      verrou.addEventListener('release', () => { if (document.visibilityState === 'visible') { this.verrou = null; this.ecranAllume.set(false); } });
    } catch {
      this.ecranAllume.set(false);
    }
  }

  /** Safari relâche l'écran allumé quand l'application passe derrière : on le reprend au retour. */
  private reprendreLEcran = () => {
    if (document.visibilityState === 'visible' && this.ecranAllume() && !this.verrou) this.allumer();
    if (document.visibilityState === 'hidden') this.verrou = null;
  };
}
