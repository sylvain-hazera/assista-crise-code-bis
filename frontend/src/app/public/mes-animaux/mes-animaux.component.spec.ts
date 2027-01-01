import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { accueilDeTest, fraicheurDeTest, livraisonDeTest, lotDeTest, transfertDeTest } from '../../testing/elevage-de-test';
import { MesAnimauxComponent } from './mes-animaux.component';

const api = `${environment.apiUrl}/animaux`;
const reference = {
  especes: [{ code: 'OVINS', libelle: 'Ovins', eau_litres_tete: 6, nourriture_kg_tete: 2 }],
  autonomies: [], types_accueil: [], types_signalement: [], reponses_ordre: [], niveaux_ordre: [],
};

describe("Mes animaux d'élevage — compte (12/12/2026)", () => {
  let http: HttpTestingController;

  function creer(lots = [lotDeTest({ est_a_moi: true })], accueils: unknown[] = []) {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(MesAnimauxComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/lots/reference/`).flush(reference);
    http.expectOne(r => r.url === `${api}/lots/` && r.params.get('miens') === '1').flush(lots);
    http.expectOne(`${api}/accueils/`).flush(accueils);
    fixture.detectChanges();
    return fixture;
  }

  it('un chat resté seul : adresse et téléphone exigés, consignes d\'accès envoyées', () => {
    const fixture = creer([]);
    const c = fixture.componentInstance;
    c.declarerAuDomicile();
    fixture.detectChanges();
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Comment entrer ?');
    expect(texte).not.toContain('Nombre de têtes');
    c.placer({ latitude: 45.4, longitude: 4.3 });
    c.enregistrer();
    expect(c.erreur).toContain('adresse');
    Object.assign(c.form, { nom: 'Filou', adresse: '3 rue du Port', detenteur_telephone: '0600000000', consignes_acces: 'Clé chez la voisine' });
    c.enregistrer();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url === `${api}/lots/`);
    expect(envoi.request.body).toEqual(jasmine.objectContaining({ espece: 'COMPAGNIE', nombre_tetes: 1, au_domicile: true, adresse: '3 rue du Port', consignes_acces: 'Clé chez la voisine' }));
    envoi.flush(lotDeTest({ id: 'f1', nom: 'Filou', espece: 'COMPAGNIE', au_domicile: true, adresse: '3 rue du Port', consignes_acces: 'Clé chez la voisine' }));
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).not.toContain('Maintien sur place');
    c.recupere(c.lots[0]);
    http.expectOne(`${api}/lots/f1/recupere/`).flush({ recupere: true });
    expect(c.lots.length).toBe(0);
  });

  it('déclare un lot : espèce, têtes, place sur la carte ; besoins estimés d\'après l\'espèce', () => {
    const fixture = creer([]);
    const c = fixture.componentInstance;
    expect(fixture.nativeElement.textContent).toContain("Vous n'avez déclaré aucun animal");
    c.declarer();
    c.form = { ...c.form, espece: 'OVINS', nombre_tetes: 30, autonomie: 'AIDE_TOTALE' };
    expect(c.besoinsEstimes()).toEqual({ eau: 180, nourriture: 60 });
    c.enregistrer();
    expect(c.erreur).toContain('carte');
    c.placer({ latitude: 45.1, longitude: 4.2 });
    c.enregistrer();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url === `${api}/lots/`);
    expect(envoi.request.body.espece).toBe('OVINS');
    expect(envoi.request.body.pour_autrui).toBeUndefined();
    envoi.flush(lotDeTest({ id: 'l9', espece: 'OVINS', nombre_tetes: 30 }));
    expect(c.lots.length).toBe(1);
    expect(c.formulaireOuvert).toBeFalse();
  });

  it('la décision de la mairie et le lien vers le dossier partagé', () => {
    const fixture = creer([lotDeTest({ est_a_moi: true, suivi: { id: 's1', crise: 'c1', conduite: 'NOURRIR', conduite_libelle: 'Nourrir sur place',
      note: 'Accès par le haut', decide_le: '2026-12-31T08:00:00Z', dossier: 'd1', dossier_numero: 'DOS-1234' } })]);
    const bloc = fixture.nativeElement.querySelector('.suivi-crise') as HTMLElement;
    expect(bloc.textContent).toContain('Décision de la mairie : nourrir sur place');
    expect(bloc.textContent).toContain('Accès par le haut');
    expect(bloc.querySelector('a')?.getAttribute('href')).toBe('/dossier-suivi/d1');
  });

  it('les trois demandes partent sur le lot, avec la note', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Demander eau et nourriture');
    expect(texte).toContain("Demander de l'aide pour évacuer");
    expect(texte).toContain('Demander un vétérinaire');

    c.notes['l1'] = 'Abreuvoir gelé';
    c.demander(c.lots[0], 'ravitaillement');
    const eau = http.expectOne(`${api}/lots/l1/ravitaillement/`);
    expect(eau.request.body).toEqual({ note: 'Abreuvoir gelé' });
    eau.flush({ demande: 'd1', crise: 'c1' });
    expect(c.info).toContain('eau et de nourriture');

    c.demander(c.lots[0], 'aide');
    http.expectOne(`${api}/lots/l1/aide/`).flush({ demande: 'd2', crise: 'c1' });
    c.demander(c.lots[0], 'soins');
    http.expectOne(`${api}/lots/l1/soins/`).flush({ demande: 'd3', crise: null });
    expect(c.info).toContain('vétérinaire');
  });

  it("répond à l'ordre en cours : « j'évacue moi-même vers… » exige la destination", () => {
    const ordre = { ligne: 'lo1', niveau: 'EVACUER' as const, niveau_libelle: 'Évacuer', message: 'Crue annoncée',
                    date: '2026-12-12T09:00:00Z', crise: 'c1', reponse: null, reponse_le: null, demande: null };
    const fixture = creer([lotDeTest({ est_a_moi: true, ordre_en_cours: ordre, destination_prevue: '' })]);
    const c = fixture.componentInstance;
    expect(fixture.nativeElement.textContent).toContain('Crue annoncée');
    expect(fixture.nativeElement.textContent).toContain("J'ai besoin d'aide");

    c.choisirReponse(c.lots[0], 'AUTONOME');
    c.repondre(c.lots[0]);
    expect(c.erreur).toContain('où');
    http.expectNone(`${api}/reponse-ordre/`);

    c.destinations['l1'] = 'Chez mon frère, à Pélussin';
    c.repondre(c.lots[0]);
    const reponse = http.expectOne(`${api}/reponse-ordre/`);
    expect(reponse.request.body).toEqual({ ligne: 'lo1', reponse: 'AUTONOME', destination: 'Chez mon frère, à Pélussin', commentaire: '' });
    reponse.flush({ reponse: 'AUTONOME', demande: null });
    expect(c.lots[0].ordre_en_cours?.reponse).toBe('AUTONOME');
  });

  it('suit les transferts du lot et montre un écart à l\'arrivée', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.suivre(c.lots[0]);
    http.expectOne(r => r.url === `${api}/transferts/` && r.params.get('lot') === 'l1')
      .flush([transfertDeTest({ statut: 'ARRIVE', statut_libelle: 'Arrivé', tetes_chargees: 6, tetes_arrivees: 5, ecart: 1 })]);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('il manque 1 tête(s)');
  });

  it("propose un pré par sa surface, avec l'estimation des bêtes", () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.ouvrirAccueil();
    c.formAccueil = { ...c.formAccueil, nom: 'Pré derrière la ferme', latitude: 45.2, longitude: 4.3, type_accueil: 'PRE',
                      capacites: { OVINS: 20 } };
    c.proposerAccueil();
    expect(c.erreur).toContain('surface');
    http.expectNone(`${api}/accueils/`);
    c.formAccueil.surface_ha = 2;
    fixture.detectChanges();
    expect((fixture.nativeElement.querySelector('[data-estimation]') as HTMLElement).textContent)
      .toContain('environ 4');
    c.proposerAccueil();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url === `${api}/accueils/`);
    expect(envoi.request.body.surface_ha).toBe(2);
    expect(envoi.request.body.capacites).toEqual({});   // un pré ne se compte pas en têtes
    expect(envoi.request.body.reste_inscrit).toBeTrue();
    envoi.flush({ id: 'a5', nom: 'Pré derrière la ferme', type_libelle: 'Pré', valide: false });
    expect(c.info).toContain('vérifier');
  });

  it('propose des box par leurs places en têtes', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.ouvrirAccueil();
    c.formAccueil = { ...c.formAccueil, nom: 'Écuries', latitude: 45.2, longitude: 4.3, type_accueil: 'BOX',
                      surface_ha: 3, capacites: { EQUIDES: 6, BOVINS: 0 } };
    c.proposerAccueil();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url === `${api}/accueils/`);
    expect(envoi.request.body.capacites).toEqual({ EQUIDES: 6 });
    expect(envoi.request.body.surface_ha).toBeNull();
    envoi.flush({ id: 'a6', nom: 'Écuries', type_libelle: 'Box', valide: false });
  });

  it('un pré à jour : la surface disponible, pas des têtes', () => {
    const accueil = accueilDeTest({ reste_inscrit: true, disponible: true, type_accueil: 'PRE', surface_ha: 3,
      fraicheur: fraicheurDeTest({ jours: 16, a_mettre_a_jour: true }) });
    const fixture = creer([], [accueil]);
    const c = fixture.componentInstance;
    expect(fixture.nativeElement.textContent).toContain('la surface disponible est-elle à jour ?');
    c.ouvrirPlaces(c.mesAccueils[0]);
    expect(c.surfaceAJour).toBe(3);
    c.surfaceAJour = 1.5;
    c.confirmerAccueil(c.mesAccueils[0], 'places');
    const maj = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(maj.request.body).toEqual({ surface_ha: 1.5 });
    maj.flush({ ...accueil, surface_ha: 1.5, fraicheur: fraicheurDeTest({ jours: 0 }) });
  });

  it('maintien sur place : autonomie affichée, relevé des cuves, électricité, groupe, livraisons attendues', () => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(MesAnimauxComponent);
    fixture.detectChanges();
    const lot = lotDeTest({ est_a_moi: true, electricite: 'GROUPE', etat: 'MIS_A_L_ABRI', autonomie_maintien: {
      electricite: 'GROUPE', niveau: 'BAS', heures_min: 8, eau_potable_requise: true,
      carburant: { stock_l: 120, conso_l_h: 15, heures: 8, epuise_vers: '2026-12-12T22:00:00Z', a_completer_l: 880, niveau: 'BAS' }, eau: null } });
    http.expectOne(`${api}/lots/reference/`).flush(reference);
    http.expectOne(r => r.url === `${api}/lots/`).flush([lot]);
    http.expectOne(`${api}/accueils/`).flush([]);
    http.expectOne(r => r.url === `${api}/livraisons/`).flush([livraisonDeTest()]);
    fixture.detectChanges();

    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Maintien sur place');
    expect(texte).toContain('880 L de gazole');
    expect(texte).toContain('Demander un groupe électrogène');
    expect(texte).toContain('Gazole (groupe électrogène)');
    expect(fixture.nativeElement.querySelector('app-badge-autonomie .badge').getAttribute('data-niveau')).toBe('BAS');

    const c = fixture.componentInstance;
    c.releve(c.lots[0]).carburant_stock_l = 500;
    c.enregistrerReleve(c.lots[0]);
    const releve = http.expectOne(`${api}/lots/l1/maintien/`);
    expect(releve.request.body).toEqual({ carburant_stock_l: 500 });
    releve.flush(lot);

    c.changerElectricite(c.lots[0], 'COUPEE');
    expect(http.expectOne(`${api}/lots/l1/maintien/`).request.body).toEqual({ electricite: 'COUPEE' });

    c.demanderGroupe(c.lots[0]);
    http.expectOne(`${api}/lots/l1/groupe/`).flush({ demande: 'd9', crise: 'c1' });
    expect(c.info).toContain('groupe électrogène');
  });

  it('mes lieux d\'accueil : saison des feux, toujours disponible, places à jour, plus disponible', () => {
    const accueil = accueilDeTest({ reste_inscrit: true, disponible: true, type_accueil: 'BOX', capacites: { OVINS: 20 },
      fraicheur: fraicheurDeTest({ jours: 16, a_mettre_a_jour: true }) });
    const fixture = creer([], [accueil]);
    const c = fixture.componentInstance;
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Saison des feux : vos places sont-elles à jour ?');
    expect(texte).toContain('mis à jour il y a 16 jours');

    // « Toujours disponible » : confirmation sans capacités.
    (fixture.nativeElement.querySelector('[data-geste="disponible"]') as HTMLButtonElement).click();
    const simple = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(simple.request.body).toEqual({});
    simple.flush({ ...accueil, fraicheur: fraicheurDeTest({ jours: 0 }) });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.fraicheur')).toBeNull();
    expect(fixture.nativeElement.textContent).toContain("mis à jour aujourd'hui");

    // « Mettre à jour mes places » : le formulaire part des capacités connues.
    c.ouvrirPlaces(c.mesAccueils[0]);
    expect(c.placesAJour).toEqual({ OVINS: 20 });
    c.placesAJour['OVINS'] = 12;
    c.confirmerAccueil(c.mesAccueils[0], 'places');
    const places = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(places.request.body).toEqual({ capacites: { OVINS: 12 } });
    places.flush({ ...accueil, capacites: { OVINS: 12 }, fraicheur: fraicheurDeTest({ jours: 0 }) });
    expect(c.accueilAJour).toBeNull();

    // « Plus disponible ».
    c.confirmerAccueil(c.mesAccueils[0], 'indisponible');
    const non = http.expectOne(`${api}/accueils/a1/confirmer/`);
    expect(non.request.body).toEqual({ disponible: false });
    non.flush({ ...accueil, disponible: false, fraicheur: fraicheurDeTest({ jours: 0 }) });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('déclaré plus disponible');
    expect(fixture.nativeElement.querySelector('[data-geste="indisponible"]')).toBeNull();
  });

  it('hors saison : vérification annuelle', () => {
    const fixture = creer([], [accueilDeTest({ fraicheur: fraicheurDeTest({ saison_des_feux: false, periode_j: 365, jours: 400, a_mettre_a_jour: true }) })]);
    expect(fixture.nativeElement.textContent).toContain('vérification annuelle');
  });
});
