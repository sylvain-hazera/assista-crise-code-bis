import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { livraisonDeTest, maintenuDeTest, transfertDeTest } from '../../testing/elevage-de-test';
import { PilotageService } from '../pilotage.service';
import { PilotageAnimauxComponent } from './pilotage-animaux.component';

const api = `${environment.apiUrl}/animaux`;

describe("Pilotage — animaux d'élevage (12/12/2026)", () => {
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.removeItem('pilotage-crise');
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
  });

  it('sans crise choisie, rien n\'est demandé', () => {
    const fixture = TestBed.createComponent(PilotageAnimauxComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Choisissez une crise');
    http.expectNone(r => r.url.startsWith(api));
  });

  it('par espèce, réponses à l\'ordre, et un transfert avancé d\'un toucher', () => {
    TestBed.inject(PilotageService).choisir('c1');
    const fixture = TestBed.createComponent(PilotageAnimauxComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === `${api}/synthese/` && r.params.get('crise') === 'c1').flush({
      par_espece: [{ espece: 'BOVINS', libelle: 'Bovins', lots: 2, tetes: 80, sur_place: 50, en_route: 10, accueillis: 20,
                     revenus: 0, morts: 0, perdus: 3, a_evacuer: 50 }],
      transferts: 3, transferts_en_cours: 1, tetes_transportees: 30, accueils: [], melanges: [], signalements_ouverts: 2,
    });
    http.expectOne(r => r.url === `${api}/ordres/`).flush([{
      id: 'o1', crise: 'c1', niveau: 'EVACUER', niveau_libelle: 'Évacuer', zone: null, message: '', date_emission: '2026-12-12T09:00:00Z',
      lignes: [{ id: 'lo1', lot: 'l1', espece_libelle: 'Bovins', nombre_tetes: 40, lieu_dit: '', detenteur_nom: 'GAEC des Prés',
                 detenteur_telephone: '0477000000', autonomie: 'AIDE_TOTALE', prevenu_le: null, canaux: [], reponse: null,
                 reponse_libelle: null, reponse_le: null, destination: '', commentaire: '', demande: null }],
      bilan: { lots: 1, prevenus: 0, a_appeler: 1, sans_reponse: 1, besoin_aide: 0, autonomes: 0 },
    }]);
    http.expectOne(r => r.url === `${api}/transferts/`).flush([transfertDeTest({ statut: 'EN_ROUTE', statut_libelle: 'En route', tetes_chargees: 6 })]);
    fixture.detectChanges();

    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('50 tête(s) à évacuer');
    expect(texte).toContain('Bovins');
    expect(texte).toContain('À appeler');
    expect(fixture.nativeElement.querySelector('a.appel').getAttribute('href')).toBe('tel:0477000000');
    expect(texte).toContain('Arrivé');

    const c = fixture.componentInstance;
    c.tetes['t1'] = 5;
    c.personnes['t1'] = 'Anne';
    c.avancer(c.transferts()[0], 'ARRIVE');
    const envoi = http.expectOne(`${api}/transferts/t1/avancer/`);
    expect(envoi.request.body).toEqual({ statut: 'ARRIVE', tetes: 5, personne: 'Anne' });
    envoi.flush(transfertDeTest({ statut: 'ARRIVE', statut_libelle: 'Arrivé', tetes_chargees: 6, tetes_arrivees: 5, ecart: 1 }));
    expect(c.arrivesAvecEcart().length).toBe(1);
    http.match(() => true).forEach(r => r.flush([]));
  });

  it('les maintenus sur place en tête, avec leurs badges ; une rotation livrée avec quantité et « reçu par »', () => {
    TestBed.inject(PilotageService).choisir('c1');
    const fixture = TestBed.createComponent(PilotageAnimauxComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === `${api}/synthese/`).flush({
      par_espece: [], transferts: 0, transferts_en_cours: 0, tetes_transportees: 0, accueils: [], melanges: [], signalements_ouverts: 0,
      maintenus: [maintenuDeTest(), maintenuDeTest({ lot: 'l2', nom: 'Poulailler', niveau: 'BAS', carburant: null, livraisons_en_cours: [] })],
      livraisons: { en_cours: 1, eau_livree_l: 0, gazole_livre_l: 1000, rotations: 1 },
    });
    http.expectOne(r => r.url === `${api}/livraisons/` && r.params.get('en_cours') === '1')
      .flush([livraisonDeTest({ statut: 'EN_ROUTE', statut_libelle: 'En route' })]);
    http.match(() => true).forEach(r => r.flush([]));
    fixture.detectChanges();

    const niveaux = Array.from(fixture.nativeElement.querySelectorAll('.maintenu')).map((e: any) => e.getAttribute('data-niveau'));
    expect(niveaux).toEqual(['CRITIQUE', 'BAS']);
    expect(fixture.nativeElement.textContent).toContain('Aucune livraison prévue');
    expect(fixture.nativeElement.textContent).toContain('épuisé vers');

    const c = fixture.componentInstance;
    c.quantites['r1'] = 900;
    c.recusPar['r1'] = 'M. Dubois';
    c.avancerLivraison(c.livraisons()[0], 'LIVREE');
    const envoi = http.expectOne(`${api}/livraisons/r1/avancer/`);
    expect(envoi.request.body).toEqual({ statut: 'LIVREE', quantite: 900, personne: 'M. Dubois' });
    envoi.flush(livraisonDeTest({ statut: 'LIVREE' }));
    http.match(() => true).forEach(r => r.flush([]));
  });

  it('les lieux d\'accueil portent leur badge : à reconfirmer, indisponible', () => {
    TestBed.inject(PilotageService).choisir('c1');
    const fixture = TestBed.createComponent(PilotageAnimauxComponent);
    fixture.detectChanges();
    const accueil = (id: string, nom: string, champs: { disponible: boolean; a_confirmer: boolean }) =>
      ({ id, nom, presents: {}, places_libres: { EQUIDES: 4 }, melanges: [], ...champs });
    http.expectOne(r => r.url === `${api}/synthese/`).flush({
      par_espece: [], transferts: 0, transferts_en_cours: 0, tetes_transportees: 0, melanges: [], signalements_ouverts: 0,
      accueils: [accueil('a1', 'Pré du Bessat', { disponible: true, a_confirmer: true }),
                 accueil('a2', 'Box Rival', { disponible: false, a_confirmer: false }),
                 accueil('a3', 'Stabulation Morel', { disponible: true, a_confirmer: false })],
    });
    http.match(() => true).forEach(r => r.flush([]));
    fixture.detectChanges();

    const ligne = (id: string) => fixture.nativeElement.querySelector(`[data-accueil="${id}"]`) as HTMLElement;
    expect(ligne('a1').querySelector('.badge-fraicheur.a-confirmer')?.textContent).toContain('à reconfirmer');
    expect(ligne('a2').querySelector('.badge-fraicheur.indisponible')?.textContent).toContain('indisponible');
    expect(ligne('a3').querySelector('.badge-fraicheur')).toBeNull();
    expect(ligne('a1').textContent).toContain('4 libre(s)');
  });
});
