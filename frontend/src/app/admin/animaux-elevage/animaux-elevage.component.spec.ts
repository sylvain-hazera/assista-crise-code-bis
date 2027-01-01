import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { ElevageService, LigneOrdre, OrdreEvacuationAnimaux, SignalementAnimaux } from '../../services/elevage.service';
import { throwError } from 'rxjs';
import { accueilDeTest, fraicheurDeTest, livraisonDeTest, lotDeTest, maintenuDeTest, transfertDeTest } from '../../testing/elevage-de-test';
import { AnimauxElevageComponent, aAppeler } from './animaux-elevage.component';

const api = `${environment.apiUrl}/animaux`;

const ligne = (champs: Partial<LigneOrdre> = {}): LigneOrdre => ({
  id: 'lo1', lot: 'l1', espece_libelle: 'Équidés', nombre_tetes: 6, lieu_dit: 'Le Pilat', detenteur_nom: 'Paul Martin',
  detenteur_telephone: '0611223344', autonomie: 'AIDE_TOTALE', prevenu_le: null, canaux: [], reponse: null,
  reponse_libelle: null, reponse_le: null, destination: '', commentaire: '', demande: null, ...champs,
});

const ordre = (lignes: LigneOrdre[]): OrdreEvacuationAnimaux => ({
  id: 'o1', crise: 'c1', niveau: 'EVACUER', niveau_libelle: 'Évacuer', zone: null, message: 'Montée des eaux',
  date_emission: '2026-12-12T09:00:00Z', lignes,
  bilan: { lots: lignes.length, prevenus: 0, a_appeler: 1, sans_reponse: 1, besoin_aide: 0, autonomes: 0 },
});

const signalement: SignalementAnimaux = {
  id: 's1', type_signalement: 'DIVAGANT', type_libelle: 'Animaux divagants', espece: 'EQUIDES', espece_libelle: 'Équidés',
  nombre: 2, latitude: 45.43, longitude: 4.39, commune_code: '42218', commentaire: 'Sur la route', crise: 'c1', lot: null,
  statut: 'OUVERT', statut_libelle: 'Ouvert', demande: null, date_signalement: '2026-12-12T10:00:00Z', a_une_photo: false,
};

describe("Animaux d'élevage — administration (12/12/2026)", () => {
  let http: HttpTestingController;

  function creer() {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AnimauxElevageComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/lots/reference/`).flush({ especes: [], autonomies: [], types_accueil: [], types_signalement: [],
                                                     reponses_ordre: [], niveaux_ordre: [] });
    http.expectOne(r => r.url === `${api}/lots/`).flush([lotDeTest()]);
    http.expectOne(`${api}/accueils/`).flush([accueilDeTest(), accueilDeTest({ id: 'a2', nom: 'Chez Bernard', valide: false, valide_le: null })]);
    http.expectOne(r => r.url === `${environment.apiUrl}/crises/`).flush([{ id: 'c1', name: 'Crue du Gier', is_open: true }]);
    fixture.detectChanges();
    return fixture;
  }

  it('le suivi prérempli le voyage de retour et la livraison de fourrage', () => {
    const c = creer().componentInstance;
    c.lotsCrise = [lotDeTest({ effectifs: { total: 6, sur_place: 0, en_route: 0, accueillis: 6, revenus: 0, morts: 0, perdus: 0, ecart: 0 } })];
    c.gesteDuSuivi({ lot: 'l1', code: 'VOYAGE_RETOUR' });
    expect(c.formulaireTransfertOuvert).toBeTrue();
    expect([c.formTransfert.lot, c.formTransfert.sens, c.formTransfert.tetes_prevues]).toEqual(['l1', 'RETOUR', 6]);
    c.gesteDuSuivi({ lot: 'l1', code: 'RAVITAILLER' });
    expect([c.formLivraison.nature, c.formLivraison.quantite]).toEqual(['FOURRAGE', 72]);
    expect(c.choixLivraison.map(l => l.lot)).toEqual(['l1']);
  });

  it('le registre : liste, besoins, et déclaration pour un éleveur (pour_autrui)', () => {
    const fixture = creer();
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Chevaux, troupeaux et basse-cour');
    expect(texte).toContain('Juments du haut');
    expect(texte).toContain("300 L d'eau");
    expect(fixture.nativeElement.querySelector('.material-icons')?.textContent).toBe('pets');

    const c = fixture.componentInstance;
    c.nouveauLot();
    c.formLot = { ...c.formLot, espece: 'OVINS', nombre_tetes: 40, detenteur_nom: 'Jeanne' };
    c.enregistrerLot();
    expect(c.erreur).toContain('carte');
    http.expectNone(r => r.method === 'POST');

    c.placerLot({ latitude: 45.4, longitude: 4.4 });
    c.enregistrerLot();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url === `${api}/lots/`);
    expect(envoi.request.body.pour_autrui).toBeTrue();
    expect(envoi.request.body.espece).toBe('OVINS');
    expect(envoi.request.body.latitude).toBe(45.4);
    envoi.flush(lotDeTest({ id: 'l2', espece: 'OVINS' }));
    http.expectOne(r => r.method === 'GET' && r.url === `${api}/lots/`).flush([]);
    expect(c.formulaireLotOuvert).toBeFalse();
  });

  it('les filtres passent au serveur ; confirmer et retirer', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.filtreEspece = 'BOVINS';
    c.filtreAVerifier = true;
    c.chargerLots();
    const lecture = http.expectOne(r => r.url === `${api}/lots/`);
    expect(lecture.request.params.get('espece')).toBe('BOVINS');
    expect(lecture.request.params.get('a_verifier')).toBe('1');
    lecture.flush([lotDeTest()]);

    c.confirmerLot(lotDeTest());
    http.expectOne(`${api}/lots/l1/confirmer/`).flush(lotDeTest({ date_verification: '2026-12-12' }));
    expect(c.lots[0].date_verification).toBe('2026-12-12');

    spyOn(window, 'confirm').and.returnValue(true);
    c.retirerLot(lotDeTest());
    const retrait = http.expectOne(`${api}/lots/l1/`);
    expect(retrait.request.method).toBe('DELETE');
    retrait.flush(null);
    expect(c.lots.length).toBe(0);
  });

  it('les lieux proposés par des particuliers se valident', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.choisir('accueils');
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Chez Bernard');
    expect(c.accueilsAValider.length).toBe(1);
    c.validerAccueil(c.accueilsAValider[0]);
    http.expectOne(`${api}/accueils/a2/valider/`).flush(accueilDeTest({ id: 'a2', nom: 'Chez Bernard' }));
    expect(c.accueilsAValider.length).toBe(0);
  });

  it('fraîcheur des lieux : badges, filtre « à reconfirmer », confirmation pour le propriétaire, indisponible exclu des allers', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.accueils = [
      accueilDeTest({ id: 'a1', nom: 'Pré du Bessat', disponible: true, fraicheur: fraicheurDeTest({ jours: 40, a_confirmer: true, a_mettre_a_jour: true }) }),
      accueilDeTest({ id: 'a3', nom: 'Box Rival', disponible: false, fraicheur: fraicheurDeTest({ jours: 3 }) }),
      accueilDeTest({ id: 'a4', nom: 'Stabulation Morel', disponible: true, fraicheur: fraicheurDeTest({ jours: 2 }) }),
    ];
    c.choisir('accueils');
    fixture.detectChanges();
    const texte = fixture.nativeElement.textContent as string;
    expect(fixture.nativeElement.querySelector('.badge-fraicheur.a-confirmer')?.textContent).toContain('à reconfirmer');
    expect(fixture.nativeElement.querySelector('.badge-fraicheur.indisponible')?.textContent).toContain('indisponible');
    expect(texte).toContain('confirmé il y a 40 jours');
    expect(c.nombreAReconfirmer).toBe(1);

    c.seulementAReconfirmer = true;
    expect(c.accueilsValidesAffiches.map(a => a.id)).toEqual(['a1']);

    // L'indisponible ne s'offre pas comme destination d'un aller, mais reste possible au retour.
    c.formTransfert.sens = 'ALLER';
    expect(c.accueilsPourTransfert.map(a => a.id)).toEqual(['a1', 'a4']);
    c.formTransfert.sens = 'RETOUR';
    expect(c.accueilsPourTransfert.map(a => a.id)).toContain('a3');

    // La collectivité confirme pour le propriétaire.
    c.confirmerAccueil(c.accueils[0]);
    const confirmation = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(confirmation.request.body).toEqual({});
    confirmation.flush(accueilDeTest({ id: 'a1', nom: 'Pré du Bessat', disponible: true, fraicheur: fraicheurDeTest({ jours: 0 }) }));
    expect(c.nombreAReconfirmer).toBe(0);
    c.confirmerAccueil(c.accueils[2], false);
    expect(http.expectOne(`${api}/accueils/a4/confirmer/`).request.body).toEqual({ disponible: false });
  });

  it('le pilotage de crise : synthèse, à appeler, réponse saisie pour le détenteur, transfert avancé avec écart', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.choisir('crise');
    http.expectOne(r => r.url === `${api}/synthese/` && r.params.get('crise') === 'c1').flush({
      par_espece: [{ espece: 'EQUIDES', libelle: 'Équidés', lots: 1, tetes: 6, sur_place: 6, en_route: 0, accueillis: 0,
                     revenus: 0, morts: 0, perdus: 0, a_evacuer: 6 }],
      transferts: 1, transferts_en_cours: 0, tetes_transportees: 0, accueils: [],
      melanges: [{ id: 'a1', nom: 'Pré du Bessat', presents: {}, places_libres: {}, melanges: ['EQUIDES'] }], signalements_ouverts: 1,
    });
    http.expectOne(r => r.url === `${api}/ordres/`).flush([ordre([ligne()])]);
    http.expectOne(r => r.url === `${api}/transferts/`).flush([transfertDeTest()]);
    http.expectOne(r => r.url === `${api}/signalements/` && r.params.get('ouverts') === '1').flush([signalement]);
    http.expectOne(r => r.url === `${api}/lots/` && r.params.get('crise') === 'c1').flush([lotDeTest()]);
    http.match(r => r.url.includes('/teams')).forEach(r => r.flush([]));
    fixture.detectChanges();

    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Mélange sanitaire');
    expect(texte).toContain('À appeler');
    expect(texte).toContain('0611223344');
    expect(aAppeler(ligne())).toBeTrue();
    expect(aAppeler(ligne({ prevenu_le: '2026-12-12T09:01:00Z' }))).toBeFalse();

    // La mairie a eu le détenteur au téléphone.
    c.saisieReponse(ligne()).reponse = 'BESOIN_AIDE';
    c.enregistrerReponse(ligne());
    const reponse = http.expectOne(`${api}/reponse-ordre/`);
    expect(reponse.request.body).toEqual({ ligne: 'lo1', reponse: 'BESOIN_AIDE', destination: '', commentaire: '' });
    reponse.flush({ reponse: 'BESOIN_AIDE', demande: 'd1' });
    expect(c.info).toContain('demande');
    http.match(() => true).forEach(r => r.flush([]));

    // Chargé : têtes comptées, remis par.
    c.transferts = [transfertDeTest()];
    const t = c.transferts[0];
    c.saisieAvancement(t).tetes = 6;
    c.saisieAvancement(t).personne = 'Paul Martin';
    c.avancer(t, 'CHARGE');
    const charge = http.expectOne(`${api}/transferts/t1/avancer/`);
    expect(charge.request.body).toEqual({ statut: 'CHARGE', tetes: 6, personne: 'Paul Martin' });
    charge.flush(transfertDeTest({ statut: 'CHARGE', tetes_chargees: 6, remis_par: 'Paul Martin' }));

    // Arrivé avec une bête de moins : l'écart se voit.
    const enRoute = transfertDeTest({ statut: 'EN_ROUTE', tetes_chargees: 6 });
    c.transferts = [enRoute];
    c.saisieAvancement(enRoute).tetes = 5;
    c.avancer(enRoute, 'ARRIVE');
    http.expectOne(`${api}/transferts/t1/avancer/`).flush(
      transfertDeTest({ statut: 'ARRIVE', tetes_chargees: 6, tetes_arrivees: 5, ecart: 1, recu_par: 'Anne' }));
    expect(c.info).toContain('il manque 1');
    expect(c.transfertsAvecEcart.length).toBe(1);
    http.match(() => true).forEach(r => r.flush([]));
  });

  it('un signalement se rapproche d\'un lot proche', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.signalements = [signalement];
    c.voirCandidats(signalement);
    http.expectOne(`${api}/signalements/s1/candidats/`).flush([lotDeTest({ tetes_perdues: 2 })]);
    expect(c.candidats['s1'].length).toBe(1);
    c.traiter(signalement, { lot: 'l1' });
    const geste = http.expectOne(`${api}/signalements/s1/traiter/`);
    expect(geste.request.body).toEqual({ lot: 'l1' });
    geste.flush({ ...signalement, lot: 'l1', statut: 'RAPPROCHE', statut_libelle: 'Rapproché' });
    expect(c.signalements[0].statut).toBe('RAPPROCHE');
  });

  it('maintenus sur place en tête : badge, épuisement, relevé des cuves, groupe, rotation prévue puis livrée', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.choisir('crise');
    http.expectOne(r => r.url === `${api}/synthese/`).flush({
      par_espece: [], transferts: 0, transferts_en_cours: 0, tetes_transportees: 0, accueils: [], melanges: [], signalements_ouverts: 0,
      maintenus: [maintenuDeTest()], livraisons: { en_cours: 1, eau_livree_l: 20000, gazole_livre_l: 3000, rotations: 4 },
    });
    http.expectOne(r => r.url === `${api}/livraisons/` && r.params.get('crise') === 'c1').flush([livraisonDeTest()]);
    http.match(() => true).forEach(r => r.flush([]));
    fixture.detectChanges();

    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Maintenus sur place');
    expect(texte).toContain('4 rotation(s)');
    expect(texte).toContain('eau potable requise');
    expect(fixture.nativeElement.querySelector('.maintenus app-badge-autonomie .badge').getAttribute('data-niveau')).toBe('CRITIQUE');
    // Le bloc vient avant la synthèse par espèce.
    const maintenus = fixture.nativeElement.querySelector('.maintenus');
    expect(maintenus.compareDocumentPosition(fixture.nativeElement.querySelector('.bloc:not(.maintenus)')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    c.ouvrirReleve('l1');
    c.releve = { carburant_stock_l: 400, eau_stock_l: null };
    c.releverCuves('l1');
    const releve = http.expectOne(`${api}/lots/l1/maintien/`);
    expect(releve.request.body).toEqual({ carburant_stock_l: 400 });
    releve.flush(lotDeTest());
    http.match(() => true).forEach(r => r.flush([]));

    c.demanderGroupe('l1');
    http.expectOne(`${api}/lots/l1/groupe/`).flush({ demande: 'd1', crise: 'c1' });
    expect(c.info).toContain('groupe');

    // La rotation propose le gazole (le plus pressé) et la quantité qui remplit la cuve.
    c.synthese = { ...c.synthese!, maintenus: [maintenuDeTest()] };
    c.ouvrirLivraison(maintenuDeTest());
    expect(c.formLivraison.nature).toBe('GAZOLE');
    expect(c.formLivraison.quantite).toBe(940);
    http.expectOne(r => r.url === `${api}/livraisons/citernes/` && r.params.get('nature') === 'GAZOLE')
      .flush([{ id: 'o7', titre: 'Citerne gazole 3 m³', quantite: 3000, commune_code: '42186', latitude: null, longitude: null }]);
    http.match(r => r.url.includes('/teams')).forEach(r => r.flush([]));
    c.choisirCiterne('o7');
    c.creerLivraison();
    const creation = http.expectOne(r => r.method === 'POST' && r.url === `${api}/livraisons/`);
    expect(creation.request.body).toEqual(jasmine.objectContaining({ lot: 'l1', nature: 'GAZOLE', quantite: 940, offre: 'o7', crise: 'c1' }));
    creation.flush(livraisonDeTest({ id: 'r2', offre: 'o7' }));

    const r2 = c.livraisons.find(l => l.id === 'r2')!;
    c.avancerLivraison(r2, 'EN_ROUTE');
    http.expectOne(`${api}/livraisons/r2/avancer/`).flush(livraisonDeTest({ id: 'r2', statut: 'EN_ROUTE' }));
    const enRoute = c.livraisons.find(l => l.id === 'r2')!;
    c.saisieLivraison(enRoute).personne = 'M. Dubois';
    c.avancerLivraison(enRoute, 'LIVREE');
    const livree = http.expectOne(`${api}/livraisons/r2/avancer/`);
    expect(livree.request.body).toEqual({ statut: 'LIVREE', quantite: 1000, personne: 'M. Dubois' });
    livree.flush(livraisonDeTest({ id: 'r2', statut: 'LIVREE', quantite_livree: 1000 }));
    expect(c.info).toContain('autonomie');
    http.match(() => true).forEach(r => r.flush([]));
  });

  it('fiche lot : le maintien sur place se règle (électricité, groupe, cuves, eau potable)', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.ouvrirMaintien(lotDeTest());
    c.formMaintien = { ...c.formMaintien, electricite: 'GROUPE', groupe_puissance_kva: 60, groupe_conso_l_h: 15,
                       carburant_capacite_l: 1000, eau_potable_requise: true };
    c.enregistrerMaintien(lotDeTest());
    const envoi = http.expectOne(`${api}/lots/l1/maintien/`);
    expect(envoi.request.body).toEqual(jasmine.objectContaining({ electricite: 'GROUPE', groupe_puissance_kva: 60, eau_potable_requise: true }));
    envoi.flush(lotDeTest({ electricite: 'GROUPE', groupe_puissance_kva: 60, etat: 'MIS_A_L_ABRI' }));
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('groupe 60 kVA');
  });

  // ── 22/12/2026 : réponse perdue, annulations confirmées ──
  it('un ordre dont la réponse se perd n\'est pas annoncé comme refusé : la liste est relue', () => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    const service = TestBed.inject(ElevageService);
    const c = TestBed.createComponent(AnimauxElevageComponent).componentInstance;
    const relire = spyOn(c, 'chargerCrise');
    spyOn(window, 'confirm').and.returnValue(true);
    spyOn(service, 'emettreOrdre').and.returnValue(throwError(() => ({ status: 504 })));
    c.criseId = 'c1';
    c.emettreOrdre();
    expect(c.erreur).toContain('a pu être émis');
    expect(relire).toHaveBeenCalled();
  });

  it('annuler un transfert ou une livraison demande confirmation', () => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    const service = TestBed.inject(ElevageService);
    const c = TestBed.createComponent(AnimauxElevageComponent).componentInstance;
    const question = spyOn(window, 'confirm').and.returnValue(false);
    const transfert = spyOn(service, 'avancerTransfert');
    const livraison = spyOn(service, 'avancerLivraison');
    c.avancer(transfertDeTest(), 'ANNULE');
    c.avancerLivraison(livraisonDeTest(), 'ANNULEE');
    expect(question).toHaveBeenCalledTimes(2);
    expect(transfert).not.toHaveBeenCalled();
    expect(livraison).not.toHaveBeenCalled();
  });
});
