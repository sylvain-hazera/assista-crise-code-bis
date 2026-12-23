import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { fournisseursDeTest } from '../testing/test-providers';
import { environment } from '../../environments/environment';
import { CoffreChiffre } from '../services/coffre-chiffre';
import { HorsLigneService } from './hors-ligne.service';
import { AuthService } from '../auth/services/auth.service';
import { TerrainMissionsComponent } from './missions/terrain-missions.component';
import { TerrainMoiComponent } from './moi/terrain-moi.component';

const api = environment.apiUrl;
const attendre = (ms = 30) => new Promise(r => setTimeout(r, ms));

/** Lit l'entrée brute dans IndexedDB, sans la déchiffrer. */
function brut(base: string, cle: string): Promise<any> {
  return new Promise((resolve, reject) => {
    const d = indexedDB.open(base, 1);
    d.onsuccess = () => {
      const g = d.result.transaction('coffre', 'readonly').objectStore('coffre').get(cle);
      g.onsuccess = () => { resolve(g.result); d.result.close(); };
      g.onerror = () => reject(g.error);
    };
    d.onerror = () => reject(d.error);
  });
}

describe('Terrain hors ligne', () => {
  let http: HttpTestingController;
  let horsLigne: HorsLigneService;

  beforeEach(async () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    horsLigne = TestBed.inject(HorsLigneService);
    await horsLigne.effacer();
  });
  afterEach(async () => { await horsLigne.effacer(); });

  it('le coffre chiffre : rien de lisible dans IndexedDB, tout relu ensuite', async () => {
    const coffre = new CoffreChiffre('essai-coffre');
    await coffre.deposer('m', { titre: 'Évacuation rue des Pins' });
    const entree = await brut('essai-coffre', 'm');
    expect(new TextDecoder().decode(entree.chiffre)).not.toContain('Pins');
    expect(await coffre.lire('m')).toEqual({ titre: 'Évacuation rue des Pins' });
    await coffre.vider();
    expect(await coffre.lire('m')).toBeNull();
  });

  it('rejoue la file dans l\'ordre, s\'arrête sans réseau, abandonne ce que le serveur refuse', async () => {
    await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'EN_COURS', faite_le: '' });
    await attendre(2);
    await horsLigne.differer({ genre: 'statut_mission', mission: 'b', statut: 'TERMINEE', faite_le: '' });
    await attendre(2);
    await horsLigne.differer({ genre: 'accuse', ids: ['n1'], etape: 'LUE', faite_le: '' });
    expect(horsLigne.enAttente()).toBe(3);

    let envoi = horsLigne.envoyer();
    await attendre();
    http.expectOne(`${api}/missions/a/`).flush({}, { status: 403, statusText: 'Interdit' });   // refusé : abandonné
    await attendre();
    http.expectOne(`${api}/missions/b/`).error(new ProgressEvent('error'));                     // pas de réseau : on s'arrête
    expect(await envoi).toBe(0);
    expect(horsLigne.enAttente()).toBe(2);

    envoi = horsLigne.envoyer();
    await attendre();
    const b = http.expectOne(`${api}/missions/b/`);
    expect(b.request.body).toEqual({ statut: 'TERMINEE' });
    b.flush({});
    await attendre();
    const lu = http.expectOne(`${api}/mes-notifications/accuser/`);
    expect(lu.request.body).toEqual({ ids: ['n1'], etape: 'LUE' });
    lu.flush({ avancees: 1 });
    expect(await envoi).toBe(2);
    expect(horsLigne.enAttente()).toBe(0);
  });

  it('sans réseau : les missions de la dernière lecture, et « Je commence » mis en attente', async () => {
    const missions = [{ id: 'm1', titre: 'Sacs de sable', crise: 'c', equipe_ids: [], statut: 'EN_PREPARATION' }];
    let fixture = TestBed.createComponent(TerrainMissionsComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/missions/`).flush(missions);
    await attendre(60);

    fixture = TestBed.createComponent(TerrainMissionsComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/missions/`).error(new ProgressEvent('error'));
    await attendre(60);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Hors ligne : missions telles qu\'elles étaient');
    expect(fixture.nativeElement.textContent).toContain('Sacs de sable');

    (fixture.nativeElement.querySelector('button.principal') as HTMLButtonElement).click();
    http.expectOne(`${api}/missions/m1/`).error(new ProgressEvent('error'));
    await attendre(60);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('partira au retour du réseau');
    expect(horsLigne.enAttente()).toBe(1);
    expect((await horsLigne.enFile())[0].valeur).toEqual(jasmine.objectContaining({ mission: 'm1', statut: 'EN_COURS' }));
  });

  it('ce qui entre en file pendant un passage part avant la fin de ce passage', async () => {
    await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'EN_COURS', faite_le: '' });
    const envoi = horsLigne.envoyer();
    await attendre();
    const a = http.expectOne(`${api}/missions/a/`);
    // La requête est en vol : une autre saisie arrive, et son « envoyer » rend le passage en cours.
    await horsLigne.differer({ genre: 'accuse', ids: ['n1'], etape: 'LUE', faite_le: '' });
    expect(horsLigne.envoyer()).toBe(envoi);
    a.flush({});
    await attendre();
    http.expectOne(`${api}/mes-notifications/accuser/`).flush({ avancees: 1 });
    expect(await envoi).toBe(2);
    expect(horsLigne.enAttente()).toBe(0);
  });

  it('une erreur du serveur sur un envoi ne retient que ce qui en dépend', async () => {
    await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'EN_COURS', faite_le: '' });
    await attendre(2);
    await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'TERMINEE', faite_le: '' });
    await attendre(2);
    await horsLigne.differer({ genre: 'statut_mission', mission: 'b', statut: 'EN_COURS', faite_le: '' });

    const envoi = horsLigne.envoyer();
    await attendre();
    http.expectOne(`${api}/missions/a/`).flush({}, { status: 500, statusText: 'Erreur' });
    await attendre();
    // L'étape suivante de la mission « a » attend avec elle ; la mission « b » part.
    http.expectNone(`${api}/missions/a/`);
    http.expectOne(`${api}/missions/b/`).flush({});
    expect(await envoi).toBe(1);
    expect(horsLigne.enAttente()).toBe(2);
    expect(horsLigne.refus().length).toBe(0);
  });

  it('limite de débit ou session à renouveler : rien n\'est abandonné', async () => {
    for (const statut of [429, 401, 503]) {
      await horsLigne.effacer();
      await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'EN_COURS', faite_le: '' });
      const envoi = horsLigne.envoyer();
      await attendre();
      http.expectOne(`${api}/missions/a/`).flush({}, { status: statut, statusText: 'Plus tard' });
      expect(await envoi).toBe(0);
      expect(horsLigne.enAttente()).withContext(`statut ${statut}`).toBe(1);
      expect(horsLigne.refus().length).toBe(0);
    }
  });

  it('une position qui a trop attendu ne part plus ; une récente part avec son heure', async () => {
    const ancienne = new Date(Date.now() - 11 * 60_000).toISOString();
    await horsLigne.remplacer({ genre: 'position', latitude: 1, longitude: 1, faite_le: ancienne });
    expect(await horsLigne.envoyer()).toBe(0);
    http.expectNone(`${api}/ma-position/`);
    expect(horsLigne.enAttente()).toBe(0);

    const recente = new Date(Date.now() - 60_000).toISOString();
    await horsLigne.remplacer({ genre: 'position', latitude: 2, longitude: 2, faite_le: recente, precision_m: 12 });
    const envoi = horsLigne.envoyer();
    await attendre();
    const position = http.expectOne(`${api}/ma-position/`);
    expect(position.request.body).toEqual({ latitude: 2, longitude: 2, faite_le: recente, precision_m: 12 });
    position.flush({});
    expect(await envoi).toBe(1);
  });

  it('la file appartient au compte : le suivant sur le même appareil ne la voit pas et ne l\'envoie pas', async () => {
    const auth = TestBed.inject(AuthService);
    const compte = spyOn(auth, 'getCurrentUser');
    compte.and.returnValue({ id: 'compte-1' } as any);
    await horsLigne.effacer();
    await horsLigne.differer({ genre: 'statut_mission', mission: 'a', statut: 'EN_COURS', faite_le: '' });
    expect(horsLigne.enAttente()).toBe(1);

    compte.and.returnValue({ id: 'compte-2' } as any);
    expect((await horsLigne.enFile()).length).toBe(0);
    expect(await horsLigne.envoyer()).toBe(0);
    http.expectNone(`${api}/missions/a/`);
    expect(await horsLigne.relire('missions')).toBeNull();

    // Le premier compte retrouve son envoi à son retour.
    compte.and.returnValue({ id: 'compte-1' } as any);
    expect((await horsLigne.enFile()).length).toBe(1);
    await horsLigne.effacer();
  });

  it('se déconnecter avec des envois en attente : la question est posée, rien n\'est effacé d\'office', async () => {
    const auth = TestBed.inject(AuthService);
    const sortie = spyOn(auth, 'logout');
    const composant = TestBed.createComponent(TerrainMoiComponent).componentInstance;
    const quitter = spyOn(composant as any, 'quitter');
    spyOn(horsLigne, 'envoyer').and.resolveTo(0);            // le dernier essai n'a rien fait partir
    horsLigne.enAttente.set(2);

    await composant.deconnecter();
    expect(composant.resteAEnvoyer()).toBe(2);
    expect(composant.titreDeLaPerte(2)).toContain('2 envois');
    expect(quitter).not.toHaveBeenCalled();
    expect(sortie).not.toHaveBeenCalled();

    composant.rester();
    expect(composant.resteAEnvoyer()).toBeNull();
    expect(quitter).not.toHaveBeenCalled();

    await composant.deconnecter();
    composant.confirmerLaPerte();
    expect(quitter).toHaveBeenCalledTimes(1);

    horsLigne.enAttente.set(0);                               // plus rien à perdre : pas de question
    await composant.deconnecter();
    expect(composant.resteAEnvoyer()).toBeNull();
    expect(quitter).toHaveBeenCalledTimes(2);
  });
});
