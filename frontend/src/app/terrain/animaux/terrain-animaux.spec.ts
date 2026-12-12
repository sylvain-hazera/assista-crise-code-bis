import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { livraisonDeTest, transfertDeTest } from '../../testing/elevage-de-test';
import { HorsLigneService } from '../hors-ligne.service';
import { TerrainAnimauxComponent } from './terrain-animaux.component';

const api = environment.apiUrl;
const attendre = (ms = 50) => new Promise(r => setTimeout(r, ms));

describe("Terrain — animaux d'élevage (12/12/2026)", () => {
  let http: HttpTestingController;
  let horsLigne: HorsLigneService;

  beforeEach(async () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    horsLigne = TestBed.inject(HorsLigneService);
    await horsLigne.effacer();
    spyOn(navigator.geolocation, 'watchPosition').and.callFake((cb: PositionCallback) => {
      cb({ coords: { latitude: 45.44, longitude: 4.38, accuracy: 8 }, timestamp: Date.now() } as GeolocationPosition);
      return 3;
    });
    spyOn(navigator.geolocation, 'clearWatch');
  });
  afterEach(async () => { await horsLigne.effacer(); });

  async function creer() {
    const fixture = TestBed.createComponent(TerrainAnimauxComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/animaux/lots/reference/`).flush({ especes: [{ code: 'BOVINS', libelle: 'Bovins', eau_litres_tete: 50, nourriture_kg_tete: 12 }],
      autonomies: [], types_accueil: [], types_signalement: [], reponses_ordre: [], niveaux_ordre: [] });
    http.expectOne(`${api}/crises/`).flush([{ id: 'c1', name: 'Crue du Gier', is_open: true }]);
    await attendre();
    fixture.detectChanges();
    return fixture;
  }

  it('la file rejoue un signalement avec sa photo, en formulaire, puis efface les octets', async () => {
    const cle = await horsLigne.garderPhoto(new Uint8Array([0xff, 0xd8, 0xff, 0xd9]));
    await horsLigne.differer({ genre: 'signalement_animaux', photo: cle, libelle: 'Animaux divagants : 2', faite_le: '',
      signalement: { type_signalement: 'DIVAGANT', espece: 'EQUIDES', nombre: 2, latitude: 45.4, longitude: 4.3, crise: 'c1' } });
    const envoi = horsLigne.envoyer();
    await attendre(100);
    const requete = http.expectOne(`${api}/animaux/signalements/`);
    const corps = requete.request.body as FormData;
    expect(corps.get('type_signalement')).toBe('DIVAGANT');
    expect(corps.get('nombre')).toBe('2');
    expect(corps.get('crise')).toBe('c1');
    expect((corps.get('photo') as File).size).toBe(4);
    requete.flush({ id: 's1' });
    expect(await envoi).toBe(1);
    expect(await horsLigne.lirePhoto(cle)).toBeNull();
    expect(horsLigne.enAttente()).toBe(0);
  });

  it('signaler sans réseau : à la position du téléphone, gardé et annoncé comme tel', async () => {
    const fixture = await creer();
    const c = fixture.componentInstance;
    expect(c.crise).toBe('c1');                                  // une seule crise ouverte : choisie d'office
    expect(c.peutSignaler()).toBeFalse();
    c.type = 'TROUPEAU';
    c.espece = 'BOVINS';
    c.nombre = 25;
    expect(c.peutSignaler()).toBeTrue();
    const fait = c.signaler();
    await attendre(150);
    const premier = http.expectOne(`${api}/animaux/signalements/`);
    const code = (premier.request.body as FormData).get('identifiant_client') as string;
    expect(code).toMatch(/^[0-9a-f]{12}$/);
    premier.error(new ProgressEvent('error'));
    await fait;
    expect(c.message()).toContain('gardé sur ce téléphone');
    const file = await horsLigne.enFile();
    expect(file.length).toBe(1);
    expect(file[0].valeur).toEqual(jasmine.objectContaining({ genre: 'signalement_animaux' }));

    // Nouvel essai (réponse perdue, ou réseau revenu) : le même code repart, le serveur dédoublonne.
    const envoi = horsLigne.envoyer();
    await attendre(100);
    const second = http.expectOne(`${api}/animaux/signalements/`);
    expect((second.request.body as FormData).get('identifiant_client')).toBe(code);
    second.flush({ id: 's1' }, { status: 200, statusText: 'OK' });
    expect(await envoi).toBe(1);
    expect(horsLigne.enAttente()).toBe(0);
    expect(c.type).toBeNull();
  });

  it('mes transferts : ceux de mes équipes ; chargé avec les têtes comptées ; sans réseau, l\'étape attend', async () => {
    const fixture = await creer();
    const c = fixture.componentInstance;
    c.choisirVolet('transferts');
    const liste = http.expectOne(r => r.url === `${api}/animaux/transferts/` && r.params.get('en_cours') === '1');
    liste.flush([transfertDeTest(), transfertDeTest({ id: 't2', equipe: 'autre' })]);
    http.expectOne(`${api}/teams/mes-equipes/`).flush([{ id: 'e1', name: 'RCSC' }]);
    http.expectOne(r => r.url === `${api}/animaux/livraisons/`).flush([]);
    await attendre();
    expect(c.transferts().map(t => t.id)).toEqual(['t1']);

    c.personnes['t1'] = 'Paul Martin';
    const charge = c.avancer(c.transferts()[0], 'CHARGE');
    const requete = http.expectOne(`${api}/animaux/transferts/t1/avancer/`);
    expect(requete.request.body).toEqual({ statut: 'CHARGE', tetes: 6, personne: 'Paul Martin' });
    requete.flush(transfertDeTest({ statut: 'CHARGE', statut_libelle: 'Chargé', tetes_chargees: 6, remis_par: 'Paul Martin' }));
    await charge;
    expect(c.transferts()[0].statut).toBe('CHARGE');

    const enRoute = c.avancer(c.transferts()[0], 'EN_ROUTE');
    http.expectOne(`${api}/animaux/transferts/t1/avancer/`).error(new ProgressEvent('error'));
    await enRoute;
    expect(c.message()).toContain('Sans réseau');
    expect(c.transferts()[0].statut).toBe('EN_ROUTE');
    expect((await horsLigne.enFile())[0].valeur).toEqual(jasmine.objectContaining({ genre: 'transfert_animaux', statut: 'EN_ROUTE' }));
  });

  it('mes livraisons : celles de mon équipe ; départ, puis livrée avec quantité et « reçu par » ; sans réseau, en file', async () => {
    const fixture = await creer();
    const c = fixture.componentInstance;
    c.choisirVolet('transferts');
    http.expectOne(r => r.url === `${api}/animaux/transferts/`).flush([]);
    http.expectOne(`${api}/teams/mes-equipes/`).flush([{ id: 'e1', name: 'RCSC' }]);
    http.expectOne(r => r.url === `${api}/animaux/livraisons/` && r.params.get('en_cours') === '1')
      .flush([livraisonDeTest(), livraisonDeTest({ id: 'r2', equipe: 'autre' })]);
    await attendre();
    fixture.detectChanges();
    expect(c.livraisons().map(l => l.id)).toEqual(['r1']);
    expect(fixture.nativeElement.textContent).toContain('Mes livraisons');

    const depart = c.avancerLivraison(c.livraisons()[0], 'EN_ROUTE');
    const requete = http.expectOne(`${api}/animaux/livraisons/r1/avancer/`);
    expect(requete.request.body).toEqual({ statut: 'EN_ROUTE' });
    requete.flush(livraisonDeTest({ statut: 'EN_ROUTE', statut_libelle: 'En route' }));
    await depart;

    c.quantites['r1'] = 950;
    c.recusPar['r1'] = 'M. Dubois';
    const livree = c.avancerLivraison(c.livraisons()[0], 'LIVREE');
    http.expectOne(`${api}/animaux/livraisons/r1/avancer/`).error(new ProgressEvent('error'));
    await livree;
    expect(c.message()).toContain('Sans réseau');
    expect(c.livraisons()[0].statut).toBe('LIVREE');
    expect((await horsLigne.enFile())[0].valeur)
      .toEqual(jasmine.objectContaining({ genre: 'livraison_animaux', statut: 'LIVREE', quantite: 950, personne: 'M. Dubois' }));

    // Au retour du réseau, la file rejoue l'étape.
    const envoi = horsLigne.envoyer();
    await attendre(100);
    const rejeu = http.expectOne(`${api}/animaux/livraisons/r1/avancer/`);
    expect(rejeu.request.body).toEqual({ statut: 'LIVREE', quantite: 950, personne: 'M. Dubois' });
    rejeu.flush(livraisonDeTest({ statut: 'LIVREE' }));
    expect(await envoi).toBe(1);
  });
});
