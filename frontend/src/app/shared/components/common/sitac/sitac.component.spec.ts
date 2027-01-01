import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { environment } from '../../../../../environments/environment';
import { GenreSitac, MoyenEngage, ObjetSitac, SituationSitac } from '../../../../services/sitac.service';
import { dessinerSymbole, exporterGeojson, milieu, situationEnCarte } from '../../../utils/carte-sitac';
import { SitacComponent } from './sitac.component';

const api = environment.apiUrl;
const TOUT = { dessin: true, moyens: true, points: true, signalements: true, demandes: true };
const genre = (code: string, forme: 'ZONE' | 'LIGNE' | 'POINT', publiable = false): GenreSitac =>
  ({ code, libelle: code === 'ROUTE_COUPEE' ? 'Route barrée' : code, forme, couleur: '#c81e1e', sigle: '', publiable, publie_d_office: publiable });
const objet = (c: Partial<ObjetSitac> = {}): ObjetSitac => ({
  id: 'o1', genre: 'ROUTE_COUPEE', genre_libelle: 'Route barrée', forme: 'LIGNE', couleur: '#c81e1e', sigle: '',
  geometrie: { type: 'LineString', coordinates: [[0, 0], [2, 0], [2, 2]] }, libelle: 'Rue du Port', note: 'Confidentiel', responsable: '', canal: '',
  etat: 'EN_PLACE', etat_libelle: 'En place', equipe: null, publie: true, institution: 'Mairie', cree_le: '2026-12-31T10:00:00Z',
  modifie_le: '2026-12-31T10:00:00Z', modifiable: true, ...c });
const moyen = (c: Partial<MoyenEngage> = {}): MoyenEngage => ({
  id: 'e1', nom: 'Réserve', institution: 'Mairie', institution_id: 'i1', effectif: 4, vehicules: ['VL1'], dossiers: 1, statut: 'EN_INTERVENTION',
  mission: '', position: [1, 1], source: 'TELEPHONE', source_libelle: 'position du téléphone', horodatage: '2026-12-31T10:00:00Z', pose: null, ...c });
const situation = (c: Partial<SituationSitac> = {}): SituationSitac => ({
  crise: { id: 'c1', nom: 'Crue', essai: false, close: false, position: [1, 1] }, etablie_le: '2026-12-31T10:05:00Z', peut_ecrire: true,
  genres: [genre('ROUTE_COUPEE', 'LIGNE', true), genre('SECTEUR', 'ZONE'), genre('MOYEN', 'POINT')],
  objets: [objet()], moyens: [moyen(), moyen({ id: 'e2', nom: 'Logistique', position: null, source: 'INCONNUE' })], points: [],
  signalements: [{ id: 's1', emoji: '⛔', genre: 'ROUTE_COUPEE_2S', libelle: 'Route coupée', note: 'arbre', source: 'Radio', position: [3, 3], cree_le: '2026-12-31T09:00:00Z', route: true }], ...c });

describe('SITAC de la collectivité', () => {
  let f: ComponentFixture<SitacComponent>;
  let c: SitacComponent;
  let http: HttpTestingController;

  function monter(s = situation()): void {
    TestBed.configureTestingModule({ imports: [SitacComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
    f = TestBed.createComponent(SitacComponent);
    c = f.componentInstance;
    f.componentRef.setInput('crise', 'c1');
    f.detectChanges();
    http.expectOne(`${api}/sitac/?crise=c1`).flush(s);
    http.expectOne(`${api}/sitac-versions/?crise=c1`).flush([]);
    f.detectChanges();
  }
  const texte = () => f.nativeElement.textContent as string;
  afterEach(() => f?.destroy());

  it('liste les moyens, à part ceux dont la position est inconnue', () => {
    monter();
    expect(c.nonSitues().map(m => m.nom)).toEqual(['Logistique']);
    expect(c.effectifTotal()).toBe(8);
    expect(texte()).toContain('Sans position connue');
  });

  it('montre les demandes d’aide, à traiter ou prises en charge, et les laisse hors de l’export', () => {
    const d = { id: 'd1', type: 'Évacuation', beneficiaire: 'Personnes', position: [2, 2] as [number, number], urgente: true,
                prise_en_charge: false, equipe: '', dossier: 'DOS-1', cree_le: '2027-01-01T08:00:00Z' };
    const s = situation({ demandes: [d, { ...d, id: 'd2', prise_en_charge: true, equipe: 'Réserve' }] });
    monter(s);
    expect(texte()).toContain('1 à traiter, 1 prise(s) en charge');
    c.ouvrir('demandes', 'd1');
    f.detectChanges();
    expect(texte()).toContain('À traiter : aucune équipe');
    const nombre = () => situationEnCarte(s, c.visibles()).features.filter(x => x.properties!['sorte'] === 'demandes').length;
    expect(nombre()).toBe(2);
    c.basculer('demandes');
    expect(nombre()).toBe(0);
    expect(JSON.stringify(exporterGeojson(s))).not.toContain('Évacuation');
  });

  it('un tracé fini ouvre la fiche, puis part au serveur avec le signalement', () => {
    monter();
    c.choisir(c.genres()[0]);
    c.traceFini({ type: 'LineString', coordinates: [[0, 0], [1, 1]] });
    c.changer({ libelle: 'RD 12' });
    f.detectChanges();
    expect(texte()).toContain('Créer aussi un signalement');
    c.enregistrer();
    const envoi = http.expectOne(`${api}/sitac/`);
    expect(envoi.request.body).toEqual(jasmine.objectContaining({ crise: 'c1', genre: 'ROUTE_COUPEE', libelle: 'RD 12', publier: true, etat: 'EN_PLACE' }));
    envoi.flush(objet());
    http.expectOne(`${api}/sitac/?crise=c1`).flush(situation());
    expect(c.brouillon()).toBeNull();
  });

  it('un tracé prévu ne signale rien', () => {
    monter();
    c.choisir(c.genres()[0]);
    c.traceFini({ type: 'LineString', coordinates: [[0, 0], [1, 1]] });
    c.changer({ etat: 'PREVU' });
    c.enregistrer();
    expect(http.expectOne(`${api}/sitac/`).request.body.publier).toBeFalse();
  });

  it('un refus garde la saisie', () => {
    monter();
    c.choisir(c.genres()[1]);
    c.traceFini({ type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] });
    c.enregistrer();
    http.expectOne(`${api}/sitac/`).flush({ detail: 'Le contour se croise lui-même : recommencez-le.' }, { status: 400, statusText: 'x' });
    expect(c.erreur()).toContain('se croise');
    expect(c.brouillon()?.geometrie).toBeTruthy();
  });

  it('un signalement du terrain se trace et reste relié', () => {
    monter();
    const s = situation().signalements[0];
    c.choisir(c.genreDuSignalement(s)!, s);
    c.traceFini({ type: 'LineString', coordinates: [[3, 3], [4, 4]] });
    c.enregistrer();
    expect(http.expectOne(`${api}/sitac/`).request.body).toEqual(jasmine.objectContaining({ marqueur: 's1', libelle: 'arbre' }));
  });

  it('une équipe sans position se pose d’un toucher', () => {
    monter();
    c.placer(c.nonSitues()[0]);
    c.traceFini({ type: 'Point', coordinates: [5, 5] });
    expect(http.expectOne(`${api}/sitac/`).request.body).toEqual({ crise: 'c1', genre: 'MOYEN', geometrie: { type: 'Point', coordinates: [5, 5] }, equipe: 'e2' });
  });

  it('sans le droit d’écrire, ni ajout ni retrait', () => {
    monter(situation({ peut_ecrire: false }));
    c.ouvrir('dessin', 'o1');
    f.detectChanges();
    expect(texte()).not.toContain('Ajouter');
    expect(texte()).not.toContain('Route libérée');
  });

  it('une version figée se relit sans se modifier', () => {
    monter();
    c.revoir('v1');
    http.expectOne(`${api}/sitac-versions/v1/`).flush({ id: 'v1', numero: 1, titre: '18 h', commentaire: '', figee_le: '2026-12-31T17:00:00Z', figee_par: 'A', institution: '', situation: situation({ objets: [] }) });
    f.detectChanges();
    expect(c.ecrit()).toBeFalse();
    expect(texte()).toContain('Version n° 1');
    c.revoir('');
    http.expectOne(`${api}/sitac/?crise=c1`).flush(situation());
    expect(c.situation()!.objets.length).toBe(1);
  });

  it('dessine ce qui est visible, l’étiquette au milieu du tracé', () => {
    const tout = situationEnCarte(situation(), TOUT).features;
    expect(tout.filter(x => x.geometry.type === 'LineString').length).toBe(1);
    expect(tout.filter(x => x.properties!['sorte'] === 'moyens').length).toBe(1);
    // Symbole et étiquette sont deux images : l'étiquette peut s'effacer, jamais le symbole.
    const moyen = tout.find(x => x.properties!['sorte'] === 'moyens')!.properties!;
    expect(moyen['image']).toBeTruthy();
    expect(moyen['etiquette']).toBeTruthy();
    expect(moyen['image']).not.toBe(moyen['etiquette']);
    expect(situationEnCarte(situation(), { ...TOUT, moyens: false, signalements: false }).features.length).toBe(2);
    expect(milieu(objet().geometrie)).toEqual([2, 0]);
    expect(dessinerSymbole({ icone: 'PC', couleur: '#6d28d9', texte: 'Mairie', carre: false, prevu: false })!.width).toBeGreaterThan(50);
  });

  it('l’export SIG ne contient ni note ni responsable', () => {
    expect(JSON.stringify(exporterGeojson(situation({ objets: [objet({ responsable: 'Mme Martin' })] })))).not.toMatch(/Confidentiel|Martin/);
  });
});
