import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { fournisseursDeTest } from '../testing/test-providers';
import { environment } from '../../environments/environment';
import {
  ElevageService, accueilDisponible, autonomieEvacuation, depuisJours, autonomieMaintien, dureeLisible, ecartTransfert, etapeLivraisonSuivante, etapeSuivante,
  formulaireSignalement, messageErreurElevage,
} from './elevage.service';

const api = `${environment.apiUrl}/animaux`;

describe("ElevageService — animaux d'élevage (12/12/2026)", () => {
  let http: HttpTestingController;
  let service: ElevageService;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
    service = TestBed.inject(ElevageService);
  });
  afterEach(() => http.verify());

  it('les lots : filtres en paramètres, création, retrait', () => {
    service.lots({ crise: 'c1', espece: 'OVINS', etat: 'A_EVACUER', a_verifier: true, actifs: false }).subscribe();
    const lecture = http.expectOne(r => r.url === `${api}/lots/`);
    expect(lecture.request.params.get('crise')).toBe('c1');
    expect(lecture.request.params.get('espece')).toBe('OVINS');
    expect(lecture.request.params.get('etat')).toBe('A_EVACUER');
    expect(lecture.request.params.get('a_verifier')).toBe('1');
    expect(lecture.request.params.get('actifs')).toBe('0');
    expect(lecture.request.params.has('miens')).toBeFalse();
    lecture.flush([]);

    service.mesLots().subscribe();
    http.expectOne(r => r.url === `${api}/lots/` && r.params.get('miens') === '1').flush([]);

    service.creerLot({ espece: 'EQUIDES', nombre_tetes: 3, latitude: 45, longitude: 4, pour_autrui: true }).subscribe();
    const creation = http.expectOne(`${api}/lots/`);
    expect(creation.request.method).toBe('POST');
    expect(creation.request.body.pour_autrui).toBeTrue();
    creation.flush({});

    service.retirerLot('l1').subscribe();
    expect(http.expectOne(`${api}/lots/l1/`).request.method).toBe('DELETE');
  });

  it('les demandes, la confirmation, les pertes et la mise à l\'abri', () => {
    service.demanderRavitaillement('l1', 'note').subscribe();
    expect(http.expectOne(`${api}/lots/l1/ravitaillement/`).request.body).toEqual({ note: 'note' });
    service.demanderAide('l1').subscribe();
    http.expectOne(`${api}/lots/l1/aide/`);
    service.demanderSoins('l1').subscribe();
    http.expectOne(`${api}/lots/l1/soins/`);
    service.confirmerLot('l1').subscribe();
    http.expectOne(`${api}/lots/l1/confirmer/`);
    service.pertes('l1', { tetes_mortes: 2 }).subscribe();
    expect(http.expectOne(`${api}/lots/l1/pertes/`).request.body).toEqual({ tetes_mortes: 2 });
    service.miseALAbri('l1', true, 'ventilation').subscribe();
    expect(http.expectOne(`${api}/lots/l1/mise-a-l-abri/`).request.body).toEqual({ abri: true, note: 'ventilation' });
    service.reference().subscribe();
    http.expectOne(`${api}/lots/reference/`);
  });

  it('accueils, transferts, ordres, réponse, synthèse, signalements', () => {
    service.accueils(true).subscribe();
    expect(http.expectOne(r => r.url === `${api}/accueils/`).request.params.get('valides')).toBe('1');
    service.validerAccueil('a1').subscribe();
    http.expectOne(`${api}/accueils/a1/valider/`);

    service.transferts({ crise: 'c1', en_cours: true }).subscribe();
    const t = http.expectOne(r => r.url === `${api}/transferts/`);
    expect(t.request.params.get('en_cours')).toBe('1');
    service.avancerTransfert('t1', { statut: 'EN_ROUTE', tetes: null, personne: '' }).subscribe();
    expect(http.expectOne(`${api}/transferts/t1/avancer/`).request.body).toEqual({ statut: 'EN_ROUTE' });

    service.ordres('c1').subscribe();
    http.expectOne(r => r.url === `${api}/ordres/` && r.params.get('crise') === 'c1');
    service.emettreOrdre({ crise: 'c1', niveau: 'EVACUER' }).subscribe();
    expect(http.expectOne(`${api}/ordres/`).request.method).toBe('POST');
    service.repondreOrdre({ ligne: 'lo1', reponse: 'BESOIN_AIDE' }).subscribe();
    http.expectOne(`${api}/reponse-ordre/`);
    service.synthese('c1').subscribe();
    http.expectOne(r => r.url === `${api}/synthese/` && r.params.get('crise') === 'c1');

    service.signalements({ ouverts: true }).subscribe();
    http.expectOne(r => r.url === `${api}/signalements/` && r.params.get('ouverts') === '1');
    service.candidats('s1').subscribe();
    http.expectOne(`${api}/signalements/s1/candidats/`);
    service.traiterSignalement('s1', { clore: true }).subscribe();
    expect(http.expectOne(`${api}/signalements/s1/traiter/`).request.body).toEqual({ clore: true });
    service.signaler({ type_signalement: 'MORT', espece: 'OVINS', nombre: 1, latitude: 45, longitude: 4 }).subscribe();
    expect(http.expectOne(`${api}/signalements/`).request.body instanceof FormData).toBeTrue();
  });

  it('les règles : étape suivante, écart, multipart, message d\'erreur', () => {
    expect(etapeSuivante('PREVU')).toBe('CHARGE');
    expect(etapeSuivante('CHARGE')).toBe('EN_ROUTE');
    expect(etapeSuivante('EN_ROUTE')).toBe('ARRIVE');
    expect(etapeSuivante('ARRIVE')).toBeNull();
    expect(etapeSuivante('ANNULE')).toBeNull();
    expect(ecartTransfert({ tetes_chargees: 10, tetes_arrivees: 8, ecart: null })).toBe(2);
    expect(ecartTransfert({ tetes_chargees: 10, tetes_arrivees: null, ecart: null })).toBe(0);
    const f = formulaireSignalement({ type_signalement: 'BLESSE', espece: 'BOVINS', nombre: 1, latitude: 45.1, longitude: 4.2 },
                                     new Blob([new Uint8Array([1, 2])]));
    expect(f.get('latitude')).toBe('45.1');
    expect(f.has('crise')).toBeFalse();
    expect((f.get('photo') as File).size).toBe(2);
    expect(messageErreurElevage({ error: { detail: 'Étape impossible.' } })).toBe('Étape impossible.');
    expect(messageErreurElevage({ error: { tetes_prevues: ['Entre 1 et 6 têtes.'] } })).toBe('Entre 1 et 6 têtes.');
    expect(messageErreurElevage(null, 'Défaut')).toBe('Défaut');
  });

  it('maintien sur place et norias (12/12/2026)', () => {
    service.maintien('l1', { carburant_stock_l: 300, electricite: 'GROUPE' }).subscribe();
    expect(http.expectOne(`${api}/lots/l1/maintien/`).request.body).toEqual({ carburant_stock_l: 300, electricite: 'GROUPE' });
    service.demanderGroupe('l1', 'groupe en panne').subscribe();
    expect(http.expectOne(`${api}/lots/l1/groupe/`).request.body).toEqual({ note: 'groupe en panne' });
    service.livraisons({ crise: 'c1', en_cours: true }).subscribe();
    const liste = http.expectOne(r => r.url === `${api}/livraisons/`);
    expect(liste.request.params.get('crise')).toBe('c1');
    expect(liste.request.params.get('en_cours')).toBe('1');
    service.creerLivraison({ lot: 'l1', nature: 'EAU', quantite: 10000 }).subscribe();
    expect(http.expectOne(`${api}/livraisons/`).request.method).toBe('POST');
    service.avancerLivraison('r1', { statut: 'LIVREE', quantite: 9500, personne: 'Anne' }).subscribe();
    expect(http.expectOne(`${api}/livraisons/r1/avancer/`).request.body).toEqual({ statut: 'LIVREE', quantite: 9500, personne: 'Anne' });
    service.citernes('GAZOLE').subscribe();
    http.expectOne(r => r.url === `${api}/livraisons/citernes/` && r.params.get('nature') === 'GAZOLE');

    expect(etapeLivraisonSuivante('PREVUE')).toBe('EN_ROUTE');
    expect(etapeLivraisonSuivante('EN_ROUTE')).toBe('LIVREE');
    expect(etapeLivraisonSuivante('LIVREE')).toBeNull();
    expect(dureeLisible(5.5)).toBe('5 h 30');
    expect(dureeLisible(0.25)).toBe('15 min');
    expect(dureeLisible(52)).toBe('2 j 4 h');
    expect(dureeLisible(null)).toBe('—');
    // Deux champs distincts : l'autonomie d'évacuation et le bloc du maintien sur place.
    expect(autonomieEvacuation({ autonomie: 'AIDE_TOTALE' })).toBe('AIDE_TOTALE');
    expect(autonomieMaintien({ autonomie_maintien: null })).toBeNull();
    const bloc = { electricite: 'COUPEE' as const, niveau: 'CRITIQUE' as const, heures_min: null, eau_potable_requise: false, carburant: null, eau: null };
    expect(autonomieMaintien({ autonomie_maintien: bloc })).toBe(bloc);
  });

  it('fraîcheur des lieux d\'accueil : confirmer, mettre à jour, plus disponible', () => {
    service.confirmerAccueil('a1').subscribe();
    const simple = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(simple.request.method).toBe('POST');
    expect(simple.request.body).toEqual({});
    service.confirmerAccueil('a1', { capacites: { EQUIDES: 4 } }).subscribe();
    expect(http.expectOne(`${api}/accueils/a1/confirmer/`).request.body).toEqual({ capacites: { EQUIDES: 4 } });
    service.confirmerAccueil('a1', { disponible: false }).subscribe();
    expect(http.expectOne(`${api}/accueils/a1/confirmer/`).request.body).toEqual({ disponible: false });
    service.creerAccueil({ nom: 'Pré', type_accueil: 'PRE', latitude: 45, longitude: 4, capacites: { OVINS: 20 },
      eau_sur_place: false, cloture: true, abri: false, reste_inscrit: true }).subscribe();
    expect(http.expectOne(`${api}/accueils/`).request.body.reste_inscrit).toBeTrue();

    expect(depuisJours(0)).toBe("aujourd'hui");
    expect(depuisJours(1)).toBe('hier');
    expect(depuisJours(12)).toBe('il y a 12 jours');
    expect(depuisJours(null)).toBe('jamais');
    expect(accueilDisponible({ valide: true })).toBeTrue();
    expect(accueilDisponible({ valide: true, disponible: false })).toBeFalse();
    expect(accueilDisponible({ valide: false, disponible: true })).toBeFalse();
  });
});
