import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { LigneReleve, Releve } from '../../pages/mon-releve/mon-releve.component';
import { DepartRetourTerrainComponent, carteVide, titreCarte } from '../missions/depart-retour-terrain.component';
import { TerrainVeilleComponent } from '../veille/terrain-veille.component';
import { TerrainReleveComponent } from './terrain-releve.component';
import { brouillonDepuis, corpsSortie } from './formulaire-sortie-terrain.component';
import { kmCompteurs } from './ouvrir-fichier';
import { bornes, etatLigne, etatStation, renonciationPossible, resumeVeille, retirable } from './regles-releve';
import { EngagementTerrain } from './releve-terrain.service';

const api = environment.apiUrl;
const attendre = (ms = 30) => new Promise(r => setTimeout(r, ms));

function ligne(champs: Partial<LigneReleve> = {}): LigneReleve {
  return {
    id: 'l1', crise: 'c1', crise_nom: 'Crue de la Loire', manifestation: null, equipe: null, equipe_nom: '',
    parti_le: '2026-11-20T08:00:00Z', rentre_le: '2026-11-20T12:00:00Z', depart_de: 'DOMICILE', retour_a: 'DOMICILE',
    hebergement: '', saisie_manuelle: false, heures: 4, validee: false, remarque_chef: '', frais: [], ...champs,
  };
}

function releve(champs: Partial<Releve> = {}): Releve {
  return {
    du: '2026-10-29', au: '2026-11-28', lignes: [ligne()], total_heures: 4, total_kilometres: 42, activite: [],
    crises: [{ id: 'c1', nom: 'Crue de la Loire' }], equipes: [], lieux: [], encadre: false, mes_vehicules: [], frais: [], ...champs,
  };
}

const sansMoment: EngagementTerrain = { en_cours: null, crises: [], equipes: [], moments: [] };

describe('Terrain : règles du relevé (les mêmes que l\'application Android)', () => {
  it('donne l\'état d\'une ligne et ce qu\'on peut en faire', () => {
    expect(etatLigne(ligne({ rentre_le: null }))).toBe('EN_COURS');
    expect(etatLigne(ligne({ validee: true }))).toBe('VALIDEE');
    expect(etatLigne(ligne({ remarque_chef: 'Retour à 17 h' }))).toBe('A_REVOIR');
    expect(etatLigne(ligne())).toBe('EN_ATTENTE');
    // Une déclaration du moment se corrige, elle ne se retire pas.
    expect(retirable(ligne())).toBeFalse();
    expect(retirable(ligne({ saisie_manuelle: true }))).toBeTrue();
    expect(retirable(ligne({ saisie_manuelle: true, validee: true }))).toBeFalse();
  });

  it('calcule les périodes comme les puces de l\'application', () => {
    const jour = new Date(2026, 10, 28);
    expect(bornes('CE_MOIS', jour)).toEqual({ du: '2026-11-01', au: '2026-11-28' });
    expect(bornes('MOIS_DERNIER', jour)).toEqual({ du: '2026-10-01', au: '2026-10-31' });
    expect(bornes('CETTE_ANNEE', jour)).toEqual({ du: '2026-01-01', au: '2026-11-28' });
    expect(bornes('TRENTE_JOURS', jour)).toEqual({ du: '2026-10-29', au: '2026-11-28' });
  });

  it('lit les compteurs avec la règle du serveur (3000 km au plus, jamais à rebours)', () => {
    expect(kmCompteurs('12000', '12042')).toBe(42);
    expect(kmCompteurs('12042', '12000')).toBeNull();
    expect(kmCompteurs('1000', '5000')).toBeNull();
    expect(kmCompteurs('', '12')).toBeNull();
  });

  it('ne propose la renonciation que si l\'association délivre des reçus et qu\'il y a un montant', () => {
    const a = { institution: 'i', nom: 'RR', annee: 2026, recus_fiscaux: true, kilometres: 10, montant: '5.00', abandon: null };
    expect(renonciationPossible(a)).toBeTrue();
    expect(renonciationPossible({ ...a, montant: '0.00' })).toBeFalse();
    expect(renonciationPossible({ ...a, recus_fiscaux: false })).toBeFalse();
    expect(renonciationPossible({ ...a, abandon: { id: 'x', statut: 'ACCEPTE', statut_libelle: '', numero_recu: '', motif_refus: '', montant: null } })).toBeFalse();
  });

  it('une correction ne renvoie pas les heures inchangées (elles seraient marquées « à la main »)', () => {
    const origine = brouillonDepuis(ligne());
    const corps = corpsSortie({ ...origine, lieu_arrivee: 'Floirac', compteur_depart: '100', compteur_arrivee: '142' }, origine);
    expect(corps['parti_le']).toBeUndefined();
    expect(corps['rentre_le']).toBeUndefined();
    expect(corps['crise']).toBeUndefined();
    expect(corps['lieu_arrivee']).toBe('Floirac');
    expect(corps['kilometres']).toBe('42');
    const nouvelle = corpsSortie({ ...origine, id: undefined, parti_le: '2026-11-20T09:00' });
    expect(nouvelle['crise']).toBe('c1');
    expect(nouvelle['parti_le']).toBe(new Date('2026-11-20T09:00').toISOString());
  });

  it('résume la veille en une ligne, et dit l\'état d\'une station', () => {
    expect(resumeVeille({ zones: [] })).toBe('Veille : aucune crise ni manifestation en cours');
    expect(resumeVeille({ zones: [{ nature: 'crise', id: 'c', nom: 'Crue', communes: 3, rubriques: [
      { code: 'orages', libelle: 'Orages, foudre, pluie intense', evenements: [{ niveau: 'ALERTE', titre: 'Cellule à 12 km' }] },
      { code: 'seismes', libelle: 'Séismes', evenements: [{ niveau: 'INFO', titre: 'M 2,1' }] },
    ] }] })).toBe('Veille : 1 alerte (Orages)');
    expect(etatStation({ distance_km: 1.2, adresse: '', ville: '', latitude: null, longitude: null,
      carburants_disponibles: ['Gazole'], ruptures_temporaires: ['E10'], automate_24_24: true })).toBe('Gazole · manque : E10 · automate 24/24');
  });

  it('la carte « je pars » n\'existe qu\'à un moment prévu ou pendant un départ', () => {
    expect(carteVide(sansMoment)).toBeTrue();
    const moment = { ...sansMoment, moments: [{ cible: 'm:1', nom: 'Fête du port', raison: 'poste' as const, detail: 'Poste : PS1', debut: null, fin: null }] };
    expect(carteVide(moment)).toBeFalse();
    expect(titreCarte(moment)).toBe('Départ : Fête du port');
    const parti = { ...sansMoment, en_cours: { crise: 'c', crise_nom: 'Crue', equipe_nom: null, parti_le: '2026-11-28T10:00:00Z' } };
    expect(titreCarte(parti, Date.parse('2026-11-28T11:05:00Z'))).toBe('Parti sur Crue · depuis 1 h 05');
  });
});

describe('Terrain : départ et retour', () => {
  let http: HttpTestingController;
  beforeEach(() => {
    localStorage.removeItem('terrain-depart-retour-reduite');
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('ne montre rien sans mobilisation ni poste proche', () => {
    const f = TestBed.createComponent(DepartRetourTerrainComponent);
    f.detectChanges();
    http.expectOne(`${api}/mon-engagement/`).flush({ ...sansMoment, crises: [{ id: 'c1', nom: 'Crue' }] });
    f.detectChanges();
    expect(f.nativeElement.querySelector('section')).toBeNull();
  });

  it('propose le départ pour le poste prévu, et l\'envoie pour la manifestation', () => {
    const f = TestBed.createComponent(DepartRetourTerrainComponent);
    f.detectChanges();
    http.expectOne(`${api}/mon-engagement/`).flush({ ...sansMoment,
      moments: [{ cible: 'm:7', nom: 'Fête du port', raison: 'poste', detail: 'Poste : PS1', debut: '2026-11-28T14:00:00Z', fin: null }] });
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Départ : Fête du port');
    expect(f.nativeElement.textContent).toContain('Poste : PS1');
    (f.nativeElement.querySelector('button.principal') as HTMLButtonElement).click();
    const post = http.expectOne(`${api}/mon-engagement/`);
    expect(post.request.body).toEqual({ geste: 'partir', manifestation: '7', depart_de: 'DOMICILE' });
    post.flush({ ...sansMoment, en_cours: { crise: null, crise_nom: 'Fête du port', equipe_nom: null, parti_le: new Date().toISOString() } });
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Parti sur Fête du port');
  });

  it('au retour, n\'envoie que ce que la personne a changé', () => {
    const f = TestBed.createComponent(DepartRetourTerrainComponent);
    f.detectChanges();
    http.expectOne(`${api}/mon-engagement/`).flush({ ...sansMoment, en_cours: {
      crise: 'c1', crise_nom: 'Crue', equipe_nom: null, parti_le: new Date().toISOString(), depart_de: 'DOMICILE',
      compteur_depart: '12000', motif_propose: 'Crue', arrivee_proposee: 'Floirac' } });
    f.detectChanges();
    const c = f.componentInstance;
    c.ouvrirRetour();
    c.compteurArrivee = '12042';
    c.tickets[0].montant = '3,20';
    c.rentrer();
    const post = http.expectOne(`${api}/mon-engagement/`);
    expect(post.request.body).toEqual({ geste: 'rentrer', retour_a: 'DOMICILE', compteur_arrivee: '12042', peage: '3,20' });
    post.flush({ ...sansMoment, ligne_rentree: 'l9' });
    expect(c.message()).toBe('Retour déclaré.');
    expect(c.retourOuvert()).toBeFalse();
  });
});

describe('Terrain : Mon relevé', () => {
  let http: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('montre mes sorties en cartes, avec les gestes permis', () => {
    const f = TestBed.createComponent(TerrainReleveComponent);
    f.detectChanges();
    const req = http.expectOne(r => r.url === `${api}/mon-releve/`);
    expect(req.request.params.get('du')).toBeTruthy();
    req.flush(releve({ lignes: [ligne(), ligne({ id: 'l2', saisie_manuelle: true, validee: true })] }));
    f.detectChanges();
    const cartes = f.nativeElement.querySelectorAll('article.carte-ligne');
    expect(cartes.length).toBe(2);
    expect(cartes[0].textContent).toContain('en attente de validation');
    expect(cartes[0].textContent).toContain('Corriger');
    expect(cartes[0].textContent).toContain('Justificatif');
    // Validée : plus aucun geste.
    expect(cartes[1].textContent).not.toContain('Corriger');
    expect(cartes[1].textContent).not.toContain('Retirer');
    expect(f.nativeElement.textContent).toContain('4 h · 42 km sur la période');
  });

  it('pour qui encadre : l\'onglet « À valider », et la validation', () => {
    const f = TestBed.createComponent(TerrainReleveComponent);
    f.detectChanges();
    http.expectOne(r => r.url === `${api}/mon-releve/`).flush(releve({ encadre: true }));
    http.expectOne(r => r.url === `${api}/releves-equipe/`).flush({ fiches: [
      { personne: 'Camille', lignes: [ligne({ id: 'e1' })], total_heures: 4, heures_validees: 0, a_valider: 1 }] });
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('À valider (1)');
    f.componentInstance.ouvrir('equipe');
    http.expectOne(r => r.url === `${api}/releves-equipe/`).flush({ fiches: [
      { personne: 'Camille', lignes: [ligne({ id: 'e1' })], total_heures: 4, heures_validees: 0, a_valider: 1 }] });
    f.detectChanges();
    const valider = Array.from(f.nativeElement.querySelectorAll('button.principal') as NodeListOf<HTMLButtonElement>)
      .find(b => b.textContent?.trim() === 'Valider')!;
    valider.click();
    const post = http.expectOne(`${api}/releves-equipe/`);
    expect(post.request.body).toEqual({ ligne: 'e1', geste: 'valider', remarque: '' });
    post.flush({});
    http.expectOne(r => r.url === `${api}/releves-equipe/`).flush({ fiches: [] });
  });

  it('un justificatif « Autre » demande une photo, pas de montant', () => {
    const f = TestBed.createComponent(TerrainReleveComponent);
    f.detectChanges();
    http.expectOne(r => r.url === `${api}/mon-releve/`).flush(releve());
    const c = f.componentInstance;
    c.ouvrirJustificatif(ligne());
    expect(c.justificatifPret()).toBeFalse();
    c.nature = 'PEAGE';
    c.montant = '4,10';
    expect(c.justificatifPret()).toBeTrue();
    c.envoyerJustificatif();
    const post = http.expectOne(`${api}/mon-releve/l1/frais/`);
    const corps = post.request.body as FormData;
    expect(corps.get('nature')).toBe('PEAGE');
    expect(corps.get('montant')).toBe('4,10');
    post.flush({});
    http.expectOne(r => r.url === `${api}/mon-releve/`).flush(releve());
    expect(c.justificatifPour).toBeNull();
  });
});

describe('Terrain : veille du territoire', () => {
  let http: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('montre les rubriques de la zone, l\'alerte en couleur, et les stations', async () => {
    // Position refusée : le serveur prend alors le centre de la zone.
    spyOn(navigator.geolocation, 'getCurrentPosition').and.callFake((_ok, refus) => refus?.({ code: 1 } as GeolocationPositionError));
    const f = TestBed.createComponent(TerrainVeilleComponent);
    f.detectChanges();
    await attendre(20);
    http.expectOne(r => r.url === `${api}/carte-terrain/veille/`).flush({
      zones: [{ nature: 'crise', id: 'c', nom: 'Crue de la Loire', communes: 4, rubriques: [
        { code: 'orages', libelle: 'Orages, foudre, pluie intense', evenements: [{ niveau: 'ALERTE', titre: 'Cellule à 12 km' }] },
        { code: 'seismes', libelle: 'Séismes', etat: 'perimee', evenements: [] }] }],
      stations: { autour_de: 'votre position', resultats: [{ distance_km: 1.2, adresse: '12 route de Lyon', ville: 'Firminy',
        latitude: 45.4, longitude: 4.3, carburants_disponibles: ['Gazole'], ruptures_temporaires: [], automate_24_24: false }] },
    });
    f.detectChanges();
    const texte = f.nativeElement.textContent;
    expect(texte).toContain('Crise · Crue de la Loire');
    expect(texte).toContain('Pas de donnée récente');
    expect(f.nativeElement.querySelector('.evenement.important').textContent).toContain('Cellule à 12 km');
    expect(texte).toContain('1,2 km · 12 route de Lyon, Firminy');
  });
});
