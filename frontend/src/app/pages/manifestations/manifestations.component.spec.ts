import { ComponentFixture, TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { Manifestation, ManifestationsComponent } from './manifestations.component';
import { fournisseursDeTest } from '../../testing/test-providers';

/** Manifestations d'association : s'inscrire, liste d'attente, organiser (26/11/2026). */
describe('ManifestationsComponent', () => {
  let fixture: ComponentFixture<ManifestationsComponent>;
  let composant: ManifestationsComponent;
  let http: HttpTestingController;

  const demain = new Date(Date.now() + 86400000).toISOString();
  const apresDemain = new Date(Date.now() + 2 * 86400000).toISOString();
  const M: Manifestation = {
    id: 'm1', institution: 'a1', institution_nom: 'Radio-club', type: 'SIGNALISATION_RADIO', type_libelle: 'Dispositif de signalisation radio',
    titre: 'Course des 10 km', lieu: 'Parc', organisateur: 'Mairie', debut: demain, fin: apresDemain, statut: 'PUBLIEE',
    statut_libelle: 'Publiée', places: 1, occupes: 1, je_suis_inscrit: false, organise: false, consignes: '',
    postes: [{ id: 'p1', intitule: 'Carrefour', debut: demain, fin: apresDemain, places: 1, occupes: 1, attente: 0, remarque: '',
               mon_statut: null, mon_rang_attente: null }],
    documents: [],
  };

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest(), provideHttpClientTesting()], imports: [ManifestationsComponent] });
    fixture = TestBed.createComponent(ManifestationsComponent);
    composant = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
    http.expectOne(r => r.method === 'GET' && r.url.endsWith('/manifestations/'))
      .flush({ manifestations: [M], associations_organisees: [], types: [] });
    fixture.detectChanges();
  });

  afterEach(() => http.match(() => true));

  it('liste les manifestations à venir', () => {
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Course des 10 km');
    expect(composant.organise).toBeFalse();
  });

  it('annonce la liste d\'attente quand le poste est complet', () => {
    composant.choisie = M;
    composant.inscrire(M.postes![0], 'inscrire');
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/manifestations/postes/p1/'));
    expect(requete.request.body).toEqual({ geste: 'inscrire' });
    requete.flush({ ...M, postes: [{ ...M.postes![0], mon_statut: 'LISTE_ATTENTE', mon_rang_attente: 2 }] });
    expect(composant.message).toContain('n° 2');
  });

  it('crée une manifestation avec ses postes (bureau)', () => {
    composant.liste = { manifestations: [], associations_organisees: [{ id: 'a1', nom: 'Radio-club' }], types: [] };
    composant.creer();
    composant.brouillon!.titre = 'Exercice';
    composant.brouillon!.debut = '2027-03-01T08:00';
    composant.brouillon!.fin = '2027-03-01T12:00';
    composant.brouillon!.postes[0].intitule = 'Poste radio';
    composant.enregistrer();
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/manifestations/'));
    expect(requete.request.body.institution).toBe('a1');
    // Le formulaire propose d'emblée le PC et un point de signalisation ; une ligne sans intitulé n'est pas envoyée.
    expect(requete.request.body.postes).toEqual([{ intitule: 'Poste radio', places: 1, type_point: 'PC_MANIFESTATION' }]);
    requete.flush(M);
  });
  it('centre la carte sur le PC et met les autres points autour', () => {
    const base = { debut: '', fin: '', places: 1, occupes: 0, attente: 0 };
    const m = { postes: [
      { ...base, id: 'p1', intitule: 'Carrefour', type_point: 'SIGNALISATION', type_point_libelle: 'Point de signalisation', latitude: 44.84, longitude: -0.51 },
      { ...base, id: 'p2', intitule: 'PC', type_point: 'PC_MANIFESTATION', type_point_libelle: 'PC de manifestation', latitude: 44.83, longitude: -0.52 },
      { ...base, id: 'p3', intitule: 'Non placé', latitude: null, longitude: null },
    ] } as unknown as Manifestation;
    const c = composant.carte(m)!;
    expect(c.latitude).toBe(44.83);
    expect(c.points).toEqual([{ latitude: 44.84, longitude: -0.51, label: 'Carrefour (Point de signalisation)' }]);
    expect(composant.carte({ postes: [] } as unknown as Manifestation)).toBeNull();
  });
  it('demande par défaut le répertoire de la commune (élu ou cadre d\'astreinte)', () => {
    composant.liste = { manifestations: [], associations_organisees: [{ id: 'a1', nom: 'Radio-club' }], types: [] };
    composant.creer();
    expect(composant.brouillon!.demandes).toContain('REPERTOIRE_COMMUNE');
  });

  it('ajoute un contact à l\'annuaire de la manifestation (bureau)', () => {
    composant.choisie = { ...M, organise: true, annuaire_visible: true, contacts: [] };
    composant.nouveauContact();
    composant.contactSaisi!.role = 'Poste de secours';
    composant.enregistrerContact();
    expect(composant.erreur).toContain('téléphone');                     // injoignable : refusé ici
    composant.contactSaisi!.organisme = 'Croix-Blanche';
    composant.contactSaisi!.telephone = '0600000000';
    composant.enregistrerContact();
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/manifestations/m1/contacts/'));
    expect(requete.request.body.role).toBe('Poste de secours');
    requete.flush({ ...M, organise: true, annuaire_visible: true, contacts: [{ id: 'c1', ...requete.request.body }] });
    expect(composant.contactSaisi).toBeNull();
    expect(composant.choisie!.contacts!.length).toBe(1);
  });

  it('modifie un poste existant (bureau)', () => {
    composant.choisie = { ...M, organise: true };
    composant.modifierPoste(M.postes![0]);
    composant.posteEdite!.intitule = 'Carrefour nord';
    composant.posteEdite!.places = 3;
    composant.enregistrerPoste();
    const requete = http.expectOne(r => r.method === 'PATCH' && r.url.endsWith('/manifestations/postes/p1/'));
    expect(requete.request.body.intitule).toBe('Carrefour nord');
    expect(requete.request.body.places).toBe(3);
    requete.flush({ ...M, organise: true });
    expect(composant.posteEdite).toBeNull();
    expect(composant.message).toContain('Poste modifié');
  });

  it('le bureau inscrit puis désinscrit un membre', () => {
    const poste = { ...M.postes![0], occupes: 0, inscrits: [] };
    const m = { ...M, organise: true, postes: [poste], membres: [{ id: 'u1', nom: 'Léa Martin' }, { id: 'u2', nom: 'Max' }] };
    composant.choisie = m;
    composant.membreChoisi['p1'] = 'u1';
    composant.inscrireMembre(poste);
    const inscription = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/manifestations/postes/p1/'));
    expect(inscription.request.body).toEqual({ geste: 'inscrire', utilisateur: 'u1' });
    const inscrit = { id: 'i1', utilisateur: 'u1', nom: 'Léa Martin', statut: 'INSCRIT', inscrit_le: demain, pointe_le: null };
    const apres = { ...m, postes: [{ ...poste, occupes: 1, inscrits: [inscrit] }] };
    inscription.flush(apres);
    expect(composant.message).toContain('Léa Martin est inscrit');
    expect(composant.membresInscriptibles(apres, apres.postes[0]).map(x => x.id)).toEqual(['u2']);
    spyOn(window, 'confirm').and.returnValue(true);
    composant.desinscrire(apres.postes[0], inscrit);
    const retrait = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/manifestations/postes/p1/'));
    expect(retrait.request.body).toEqual({ geste: 'desister', utilisateur: 'u1' });
    retrait.flush(m);
    expect(composant.message).toContain('désinscrit');
  });

  it('dit à un membre non inscrit où trouver les numéros utiles', () => {
    composant.choisie = { ...M, annuaire_visible: false, contacts: [] };
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('une fois inscrit sur un poste');
  });

  it('dit à l\'administrateur de choisir une association dans « Je regarde »', () => {
    composant.liste = { manifestations: [], associations_organisees: [], types: [], admin_choisir_association: true };
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('choisissez-la dans « Je regarde »');
    expect(composant.organise).toBeFalse();
  });
});
