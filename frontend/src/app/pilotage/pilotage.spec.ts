import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { Router, UrlTree } from '@angular/router';
import { Observable, firstValueFrom, isObservable, of } from 'rxjs';
import { fournisseursDeTest } from '../testing/test-providers';
import { environment } from '../../environments/environment';
import { AuthService } from '../auth/services/auth.service';
import { Dossier } from '../shared/models/dossier.model';
import { User } from '../shared/models/user.model';
import { ETATS_ROUTE, GENRES_MARQUEURS, PilotageService, noteDeMarqueur } from './pilotage.service';
import { pilotageGuard } from './pilotage.guard';
import { PILOTAGE_ROUTES } from './pilotage.routes';
import { PilotageLayoutComponent } from './pilotage-layout.component';
import { PilotageSituationComponent, dossiersPrioritaires } from './situation/pilotage-situation.component';
import { PilotageAlertesComponent } from './alertes/pilotage-alertes.component';
import { DossiersComponent } from '../admin/dossiers/dossiers.component';
import { StandardCriseComponent } from '../admin/standard-crise/standard-crise.component';

const api = environment.apiUrl;
const attendre = (ms = 20) => new Promise(r => setTimeout(r, ms));
/**
 * Répond à la relève groupée du pilotage (30/11/2026) : une seule requête pour les huit lectures.
 * `reponses` : par adresse (sans les paramètres) le corps rendu, ou { statut, corps } ; ce qui n'y
 * figure pas est refusé (403), comme une lecture que ce compte n'a pas le droit de faire.
 */
const repondreReleve = (http: HttpTestingController, reponses: Record<string, unknown>) => {
  const req = http.expectOne(`${api}/releve-groupee/`);
  expect(req.request.method).toBe('POST');
  const chemins: string[] = req.request.body.chemins;
  req.flush({ reponses: chemins.map(chemin => {
    const adresse = chemin.split('?')[0];
    if (!(adresse in reponses)) return { chemin, statut: 403, corps: { detail: 'non' } };
    const r = reponses[adresse] as { statut?: number; corps?: unknown };
    return r && typeof r === 'object' && 'statut' in r ? { chemin, statut: r.statut, corps: r.corps ?? null } : { chemin, statut: 200, corps: r };
  }) });
  return chemins;
};

const dossier = (champs: Partial<Dossier>): Dossier => ({
  id: 'd', numero: 'D-1', crise: 'c1', titre: 'Dossier', statut: 'EN_COURS', priorite: 'NORMALE',
  date_creation: '2026-11-21T08:00:00Z', ...champs,
} as Dossier);

describe('Poste de pilotage', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.removeItem('pilotage-crise');
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
  });

  it('fait remonter l\'urgent avant l\'important, sans les dossiers clos ni ceux d\'une autre crise', () => {
    const liste = dossiersPrioritaires([
      dossier({ id: 'imp', important: true, date_creation: '2026-11-21T07:00:00Z' }),
      dossier({ id: 'urg', priorite: 'URGENTE', date_creation: '2026-11-21T09:00:00Z' }),
      dossier({ id: 'urg-imp', priorite: 'URGENTE', important: true }),
      dossier({ id: 'clos', priorite: 'URGENTE', statut: 'CLOTURE' }),
      dossier({ id: 'autre', priorite: 'URGENTE', crise: 'c2' }),
      dossier({ id: 'normal' }),
    ], 'c1');
    expect(liste.map(d => d.id)).toEqual(['urg-imp', 'urg', 'imp']);
  });

  it('retient la crise suivie, et revient à la première ouverte si elle est close', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c2');
    const charge = pilotage.chargerCrises();
    http.expectOne(`${api}/crises/`).flush([
      { id: 'c1', name: 'Inondation', is_open: true }, { id: 'c2', name: 'Tempête', is_open: true },
      { id: 'c3', name: 'Ancienne', is_open: false },
    ]);
    await charge;
    expect(pilotage.criseId()).toBe('c2');
    expect(pilotage.crises().length).toBe(2);
    expect(localStorage.getItem('pilotage-crise')).toBe('c2');

    const recharge = pilotage.chargerCrises();
    http.expectOne(`${api}/crises/`).flush([{ id: 'c1', name: 'Inondation', is_open: true }]);
    await recharge;
    expect(pilotage.crise()?.name).toBe('Inondation');
  });

  it('la situation : chiffres, urgences, équipes engagées, et la main courante écrite sur place', async () => {
    TestBed.inject(PilotageService).crises.set([{ id: 'c1', name: 'Inondation de la Saône' } as never]);
    TestBed.inject(PilotageService).choisir('c1');
    const fixture = TestBed.createComponent(PilotageSituationComponent);
    fixture.detectChanges();
    await attendre();
    http.expectOne(`${api}/crises/c1/cellule/`).flush({ equipe_id: 'e', salon_room_id: null, salon_pret: false, compteurs: {
      dossiers_ressource_en_attente: 2, dossiers_moyen_en_attente: 1, dossiers_non_qualifies_en_attente: 1,
      retours_externes_non_lus: 0, institutions_acteur_en_attente: 0 } });
    http.expectOne(`${api}/dossiers/`).flush([
      dossier({ id: 'u', numero: 'D-7', titre: 'Personne âgée isolée', priorite: 'URGENTE', equipe_nom: 'Équipe Nord' }),
      dossier({ id: 'n', titre: 'Sacs de sable' }),
    ]);
    http.expectOne(`${api}/teams/`).flush([
      { id: 't1', name: 'Équipe Nord', assigned_crisis_ids: ['c1'], engagement_debut: '2026-11-21T06:00:00Z', mission_active_titre: 'Évacuation' },
      { id: 't2', name: 'Équipe Sud', assigned_crisis_ids: ['c1'], engagement_debut: null },
      { id: 't3', name: 'Ailleurs', assigned_crisis_ids: ['c9'], engagement_debut: '2026-11-21T06:00:00Z' },
    ]);
    const journal = http.expectOne(r => r.url === `${api}/journal-collectivite/`);
    expect(journal.request.params.get('crise')).toBe('c1');
    journal.flush([{ id: 'j1', crise: 'c1', auteur_nom: 'M. le maire', contenu: 'PC de crise ouvert', date_creation: '2026-11-21T07:00:00Z' }]);
    // Tableaux de situation (23/11/2026) : un bloc en échec s'affiche comme tel, sans bloquer les autres.
    http.expectOne(r => r.url === `${api}/pilotage/situation/`).flush({
      debut: null, calcule_le: '2026-11-23T10:00:00Z',
      veille: { vigilance_meteo: [{ departement: '69', aujourdhui: 'orange', demain: 'jaune' }], crues: [], stations: [], foyers_24h: 0, foudre_1h: 0 },
      accueil: { centres: [{ nom: 'Gymnase', capacite: 80, presents: 12 }], places: 80, presents: 12,
                 mises_en_securite: { declarations: 3, personnes: 7, cherchent_un_centre: 1 }, relogement: { en_recherche: 2, heberges: 1, reloges: 0 } },
      degats: { erreur: 'Indisponible pour le moment.' },
      moyens: { demandes_non_couvertes: [], offres_disponibles: [], renforts_24h: { demandes: 0, personnes: 0 } },
      radio: { canal_crise: { meshtastic: 'CriseSaone', meshcore: '#crisesaone' }, a_trier: 2,
               equipes: [{ nom: 'Équipe Nord', indicatif: 'NORD', transmissions: false, meshtastic: true, meshcore: false, dernier_message_radio: null }] },
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('cherchent un centre');
    expect(fixture.nativeElement.textContent).toContain('@NORD');
    expect(fixture.nativeElement.textContent).toContain('2 message(s) radio à trier');
    expect(fixture.nativeElement.textContent).toContain('Indisponible pour le moment.');

    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Inondation de la Saône');
    const chiffres = Array.from(fixture.nativeElement.querySelectorAll('.chiffre strong')).map((e: any) => e.textContent.replace(/\s+/g, ' ').trim());
    expect(chiffres).toEqual(['4', '1', '2', '1 / 2']);
    expect(texte).toContain('D-7 · Personne âgée isolée');
    expect(texte).toContain('Évacuation');
    expect(texte).not.toContain('Ailleurs');
    expect(texte).toContain('PC de crise ouvert');

    fixture.componentInstance.ecrire({ contenu: 'Ouverture du gymnase comme centre d\'accueil', categorie: 'ACTION',
                                       importance: 'NORMALE', origine: 'Services techniques' });
    const ecrit = http.expectOne(`${api}/journal-collectivite/`);
    expect(ecrit.request.method).toBe('POST');
    expect(ecrit.request.body).toEqual({ contenu: 'Ouverture du gymnase comme centre d\'accueil', crise: 'c1', categorie: 'ACTION',
                                         importance: 'NORMALE', origine: 'Services techniques' });
    ecrit.flush({ id: 'j2', crise: 'c1', auteur_nom: 'Moi', contenu: 'Ouverture du gymnase comme centre d\'accueil',
                  date_creation: '2026-11-21T09:00:00Z' });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.entrees li').textContent).toContain('gymnase');
    fixture.destroy();
  });

  it('les écrans du rail (Terrain ajouté, le standard nommé ainsi), et l\'administration à un geste', () => {
    spyOn(TestBed.inject(AuthService), 'canEnterAdminArea').and.returnValue(true);
    const fixture = TestBed.createComponent(PilotageLayoutComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/crises/`).flush([]);
    const onglets = Array.from(fixture.nativeElement.querySelectorAll('.rail a .libelle')).map((a: any) => a.textContent.trim());
    expect(onglets).toEqual(['Situation', 'Cellule', 'Terrain', 'Centres', 'Eau', 'Animaux', 'Décisions', 'Carte', 'Dossiers', 'Standard', 'Alertes']);
    expect(fixture.nativeElement.querySelector('a.administration')).not.toBeNull();
    expect(PILOTAGE_ROUTES.map(r => r.path)).toEqual(['', 'situation', 'cellule', 'carte', 'dossiers', 'point', 'decisions', 'centres', 'centres/:id', 'eau', 'animaux', 'terrain', 'parc-radio', 'alertes']);
    fixture.destroy();
  });

  it('l\'horloge de crise : H+ en heures, puis en jours (23/11/2026)', () => {
    const fixture = TestBed.createComponent(PilotageLayoutComponent);
    const pilotage = TestBed.inject(PilotageService);
    const il_y_a = (min: number) => new Date(Date.now() - min * 60000).toISOString();
    pilotage.crises.set([{ id: 'c1', name: 'Crue', start_date: il_y_a(125.5) } as never]);
    pilotage.choisir('c1');
    expect(fixture.componentInstance.depuis()).toBe('2 h 05');
    pilotage.crises.set([{ id: 'c1', name: 'Crue', start_date: il_y_a(1440 + 190.5) } as never]);
    expect(fixture.componentInstance.depuis()).toBe('1 j 03 h');
    fixture.destroy();
  });

  it('le terrain : l\'alerte Danger en tête, prise en compte en un geste (23/11/2026)', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    pilotage.rafraichirTerrain();
    const alerte = { id: 'm1', auteur_nom: 'Léa', equipe_nom: 'Gier', type: 'DANGER', type_libelle: 'Danger', texte: 'Mur fissuré',
                     nombre: null, canal: 'MESHCORE', emis_le: '2026-11-23T10:00:00Z', dossier_numero: null, prioritaire: true };
    repondreReleve(http, {
      'cellule/points/': { cadence_h: 2, prochain: '2026-11-23T09:00:00Z', du: true, points: [] },
      'messages-terrain/crise/': { alertes: [alerte], statuts: [{ ...alerte, statut: 'Danger signalé' }], derniers: [alerte] },
    });
    expect(pilotage.pointDu()?.du).toBeTrue();
    expect(pilotage.alertesTerrain()).toBe(1);
    const promesse = pilotage.prendreEnCompte('m1');
    http.expectOne(`${api}/messages-terrain/m1/prendre-en-compte/`).flush({ ...alerte, pris_en_compte_le: '2026-11-23T10:01:00Z' });
    await promesse;
    repondreReleve(http, {
      'cellule/points/': { cadence_h: 2, prochain: null, du: false, points: [] },
      'messages-terrain/crise/': { alertes: [], statuts: [], derniers: [] },
    });
    expect(pilotage.alertesTerrain()).toBe(0);
    expect(pilotage.potCommun()).toBeNull();     // ce compte ne trie pas : pas de bloc
  });

  it('le pot commun : un message radio sans destinataire se range vers une équipe (23/11/2026)', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    pilotage.rafraichirTerrain();
    const pot = { conversation: 'k1', trie_par: 'REGULATION',
                  messages: [{ id: 'x1', texte: 'qui est sur la D88 ?', auteur: 'Léa', source: 'meshtastic', recu_par: 2, emis_le: '2026-11-23T10:00:00Z' }],
                  equipes: [{ id: 't1', nom: 'Alpha', indicatif: 'ALPHA' }] };
    repondreReleve(http, { 'conversations/a-trier/': pot, 'messages-terrain/crise/': { alertes: [], statuts: [], derniers: [] } });
    expect(pilotage.aTrier()).toBe(1);
    const promesse = pilotage.ranger('x1', { equipe: 't1' });
    const req = http.expectOne(`${api}/conversations/a-trier/x1/ranger/`);
    expect(req.request.body).toEqual({ equipe: 't1' });
    req.flush({});
    await promesse;
    repondreReleve(http, { 'conversations/a-trier/': { ...pot, messages: [] }, 'messages-terrain/crise/': { alertes: [], statuts: [], derniers: [] } });
    expect(pilotage.aTrier()).toBe(0);
  });

  it('les marqueurs terrain : comptés dans la pastille, route changée et décision de la régulation (26/11/2026)', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    pilotage.rafraichirTerrain();
    const route = { id: 'k1', crise: 'c1', manifestation: null, emoji: '⛔', genre: 'ROUTE_COUPEE', libelle: 'Route coupée totalement',
                    route: true, latitude: 44.85, longitude: -0.57, note: 'arbre', auteur_nom: 'Léa', source: 'MESHCORE',
                    source_libelle: 'Radio MeshCore', canal_nom: '#crise', cree_le: '2026-11-26T20:00:00Z', actif: true,
                    decision: 'A_TRAITER', decision_libelle: 'À traiter', texte_radio: 'S:⛔:0:44.85000,-0.57000:arbre' };
    const chemins = repondreReleve(http, { 'marqueurs-terrain/': [route], 'messages-terrain/crise/': { alertes: [], statuts: [], derniers: [] } });
    expect(chemins).toContain('marqueurs-terrain/?crise=c1');
    expect(pilotage.marqueursATraiter()).toBe(1);
    expect(pilotage.alertesTerrain()).toBe(1);

    const etat = pilotage.etatRoute('k1', 'ROUTE_FILE_1S');
    const patch = http.expectOne(`${api}/marqueurs-terrain/k1/`);
    expect(patch.request.method).toBe('PATCH');
    expect(patch.request.body).toEqual({ etat_route: 'ROUTE_FILE_1S' });
    patch.flush({ ...route, id: 'k2', emoji: '🚧', genre: 'ROUTE_UNE_VOIE' });
    await etat;
    repondreReleve(http, { 'marqueurs-terrain/': [{ ...route, id: 'k2', emoji: '🚧', genre: 'ROUTE_UNE_VOIE' }] });

    const decision = pilotage.deciderMarqueur('k2', 'PRIS_EN_COMPTE');
    const req = http.expectOne(`${api}/marqueurs-terrain/k2/`);
    expect(req.request.body).toEqual({ decision: 'PRIS_EN_COMPTE' });
    req.flush({ ...route, id: 'k2', decision: 'PRIS_EN_COMPTE' });
    await decision;
    repondreReleve(http, { 'marqueurs-terrain/': [{ ...route, id: 'k2', decision: 'PRIS_EN_COMPTE' }] });
    expect(pilotage.marqueursATraiter()).toBe(0);
  });

  it('la relève du pilotage part en une seule requête et remplit chaque signal (30/11/2026)', () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    pilotage.rafraichirTerrain();
    const chemins = repondreReleve(http, {
      'pilotage/centres/': { centres: [], totaux: {} },
      'marqueurs-terrain/': [],
      'circuit-eau/': { statut: 404, corps: { detail: 'hors crise' } },
      'points-eau/couverture/': { a_valider_ma_commune: 3 },
      'cellule/etat/': { posture: 'ACTIVE', posture_libelle: 'PCS activé', dos: 'MAIRE', rappel_prefecture: true },
      'cellule/points/': { du: true, prochain: null },
      'messages-terrain/crise/': { alertes: [], statuts: [], derniers: [] },
    });
    expect(chemins).toEqual([
      'pilotage/centres/?crise=c1', 'marqueurs-terrain/?crise=c1', 'circuit-eau/?crise=c1&candidats=non',
      'points-eau/couverture/', 'conversations/a-trier/?crise=c1', 'cellule/etat/?crise=c1',
      'cellule/points/?crise=c1', 'messages-terrain/crise/?crise=c1',
    ]);
    expect(pilotage.peiAValider()).toBe(3);
    expect(pilotage.posture()?.posture).toBe('ACTIVE');
    expect(pilotage.pointDu()?.du).toBeTrue();
    expect(pilotage.circuitEau()).toBeNull();      // refusé : comme une erreur en lecture directe
    expect(pilotage.potCommun()).toBeNull();
    http.expectNone(r => r.method === 'GET' && r.url === `${api}/cellule/etat/`);
  });

  it('un serveur sans relève groupée est relu comme avant, une lecture par chose (30/11/2026)', () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    pilotage.rafraichirTerrain();
    http.expectOne(`${api}/releve-groupee/`).flush({ detail: 'Not found.' }, { status: 404, statusText: 'Not Found' });
    http.expectOne(r => r.url === `${api}/cellule/etat/`).flush({ posture: 'VIGILANCE', posture_libelle: 'Vigilance', dos: 'MAIRE', rappel_prefecture: false });
    http.expectOne(r => r.url === `${api}/messages-terrain/crise/`).flush({ alertes: [], statuts: [], derniers: [] });
    expect(pilotage.posture()?.posture).toBe('VIGILANCE');
  });

  it('une route se pose avec son sens en tête de note (27/11/2026)', () => {
    expect(noteDeMarqueur('1 sens', ' arbre ')).toBe('1 sens · arbre');
    expect(noteDeMarqueur('1 file, 2 sens', '')).toBe('1 file, 2 sens');
    expect(noteDeMarqueur(undefined, 'fumée')).toBe('fumée');
    expect(GENRES_MARQUEURS.map(g => g.emoji)).toContain('🆘');
    expect(GENRES_MARQUEURS.map(g => g.emoji)).toContain('ℹ️');
    // Déclaration d'une crise (03/12/2026).
    expect(GENRES_MARQUEURS.map(g => g.emoji)).toEqual(jasmine.arrayContaining(['🚨', '🏠', '🚒']));
    expect(GENRES_MARQUEURS.some(g => g.libelle === 'Personne trouvée' || g.emoji === '🚑')).toBeFalse();
    expect(ETATS_ROUTE.length).toBe(5);
  });

  it('poser un marqueur depuis le site l\'envoie pour la crise suivie (26/11/2026)', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    const pose = pilotage.poserMarqueur('🔥', 44.85, -0.57, 'fumée');
    const req = http.expectOne(`${api}/marqueurs-terrain/`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ crise: 'c1', emoji: '🔥', latitude: 44.85, longitude: -0.57, note: 'fumée', source: 'SITE' });
    req.flush({ id: 'n1' });
    await pose;
  });

  it('les alertes : la fiche s\'ouvre et l\'alerte passe lue', async () => {
    const fixture = TestBed.createComponent(PilotageAlertesComponent);
    fixture.detectChanges();
    await attendre();
    http.expectOne(`${api}/notifications/`).flush([
      { id: 'n1', titre: 'Nouvelle demande d\'hébergement', message: 'Famille de 4 personnes', lu: false,
        date_creation: '2026-11-21T08:00:00Z', details: [{ libelle: 'Commune', valeur: 'Mâcon' }] },
    ]);
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('button.tete') as HTMLButtonElement).click();
    const lu = http.expectOne(`${api}/notifications/n1/`);
    expect(lu.request.body).toEqual({ lu: true });
    lu.flush({});
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Famille de 4 personnes');
    expect(fixture.nativeElement.textContent).toContain('Mâcon');
    fixture.destroy();
  });

  it('réservé aux rôles institutionnels : les autres vont sur Terrain', async () => {
    const auth = TestBed.inject(AuthService);
    spyOn(auth, 'fetchMe').and.returnValue(of({} as unknown as User));
    const institutionnel = spyOn(auth, 'isInstitutionalEffective').and.returnValue(false);
    const decision = async () => {
      const r = TestBed.runInInjectionContext(() => pilotageGuard({} as never, {} as never));
      return isObservable(r) ? firstValueFrom(r as Observable<boolean | UrlTree>) : r;
    };
    expect((await decision() as UrlTree).toString()).toBe('/terrain');
    institutionnel.and.returnValue(true);
    expect(await decision()).toBeTrue();
    expect(TestBed.inject(Router)).toBeTruthy();
  });
  it('« Plus » s\'allume sur un écran qu\'il range, et un toucher à côté ferme le menu (30/11/2026)', () => {
    const fixture = TestBed.createComponent(PilotageLayoutComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/crises/`).flush([]);
    const layout = fixture.componentInstance as unknown as { url: { set(v: string): void }; secondaireActif(): boolean; plusOuvert: boolean };
    layout.url.set('/pilotage/decisions?onglet=points');
    expect(layout.secondaireActif()).toBeTrue();
    layout.url.set('/pilotage/cellule');
    expect(layout.secondaireActif()).toBeFalse();
    layout.plusOuvert = true;
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('.menu-plus a').length).toBe(7);
    fixture.nativeElement.querySelector('.voile-plus').click();
    expect(layout.plusOuvert).toBeFalse();
    fixture.destroy();
  });

  it('dans le pilotage, Standard et Dossiers suivent la crise de la barre du haut, sans second menu (30/11/2026)', () => {
    spyOnProperty(TestBed.inject(Router), 'url', 'get').and.returnValue('/pilotage/point');
    TestBed.inject(PilotageService).choisir('c7');

    const standard = TestBed.createComponent(StandardCriseComponent);
    standard.detectChanges();
    expect(standard.componentInstance.criseId).toBe('c7');
    expect(standard.nativeElement.querySelector('.barre select')).toBeNull();
    http.expectNone(`${api}/crises/`);

    const dossiers = TestBed.createComponent(DossiersComponent);
    dossiers.detectChanges();
    const liste = http.match(r => r.url === `${api}/dossiers/` && r.method === 'GET');
    expect(liste.length).toBe(1);
    expect(liste[0].request.params.get('crise')).toBe('c7');
    http.match(() => true);
    standard.destroy();
    dossiers.destroy();
  });
});
