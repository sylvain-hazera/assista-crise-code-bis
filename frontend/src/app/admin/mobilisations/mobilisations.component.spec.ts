import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { MobilisationsComponent } from './mobilisations.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { Mobilisation } from '../../services/mobilisation.service';

/**
 * Mobiliser l'association sur une crise (15/12/2026) : l'écran ne propose que les étapes qui
 * ont un sens au statut courant, et envoie au serveur ce que le bureau a composé.
 */
describe('MobilisationsComponent', () => {
  let composant: MobilisationsComponent;
  let http: HttpTestingController;

  function mobilisation(statut: Mobilisation['statut'], extra: Partial<Mobilisation> = {}): Mobilisation {
    return {
      id: 'm1', institution: 'a1', institution_nom: 'Casques', crise: 'c1', crise_nom: 'Crue',
      statut, statut_libelle: statut, campagne: null, campagne_bilan: null, implication: null,
      implication_statut: null, reponses_communes: { acceptees: [], refusees: [] }, equipes: [],
      materiel: [], vehicules: [], point_rendez_vous: null, point_rendez_vous_nom: null, lieu_rendez_vous: '',
      validee_le: null, demobilisee_le: null, date_creation: '2026-12-15T20:00:00Z',
      hors_perimetre: false, motif_hors_perimetre: '', ...extra,
    };
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [...fournisseursDeTest(), provideHttpClientTesting()],
      imports: [MobilisationsComponent],
    });
    composant = TestBed.createComponent(MobilisationsComponent).componentInstance;
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.match(() => true));

  it('le fil des étapes suit le statut', () => {
    composant.courante = mobilisation('ACCEPTEE');
    expect(composant.etapes.map(e => e.etat)).toEqual(['faite', 'faite', 'active', 'a-venir', 'a-venir']);
    expect(composant.modifiable).toBeTrue();
    composant.courante = mobilisation('ENGAGEE');
    expect(composant.modifiable).toBeFalse();
  });

  it('hors périmètre : à part, et seulement avec un motif (16/12/2026)', () => {
    const crise = (id: string, dans: boolean) => ({ id, name: id, situation: { dans_perimetre: dans } }) as any;
    composant.crises = [crise('proche', true), crise('loin', false)];
    composant.institution = { id: 'a1' } as any;
    expect(composant.crisesDansPerimetre.map(c => c.id)).toEqual(['proche']);
    expect(composant.crisesHorsPerimetre.map(c => c.id)).toEqual(['loin']);
    composant.ouvrirException(composant.crises[1]);
    composant.motifException = 'svp';
    composant.mobiliserException(composant.crises[1]);
    http.expectNone(r => r.url.endsWith('/mobilisations/'));
    composant.motifException = 'Renfort demandé par la coordination';
    composant.mobiliserException(composant.crises[1]);
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/mobilisations/'));
    expect(requete.request.body).toEqual({ institution: 'a1', crise: 'loin', motif_hors_perimetre: 'Renfort demandé par la coordination' });
  });

  it('on ne se propose pas sans équipe ni thème', () => {
    composant.courante = mobilisation('PREPARATION');
    composant.basculerTheme('b1');
    expect(composant.peutProposer).toBeFalse();
    composant.courante = mobilisation('PREPARATION', { equipes: [{ id: 't1', nom: 'Équipe 1', chef: null, chef_nom: null, membres: [] }] });
    expect(composant.peutProposer).toBeTrue();
    composant.proposer();
    const requete = http.expectOne(r => r.url.endsWith('/mobilisations/m1/proposer/'));
    expect(requete.request.body).toEqual({ themes: ['b1'], message: '' });
  });

  it('équipe de mission : partir d\'une équipe permanente sans la modifier (16/12/2026)', () => {
    composant.courante = mobilisation('PREPARATION');
    composant.presents = { disponibles: [
      { utilisateur: 'u1', nom: 'Ana', dans_une_equipe: false },
      { utilisateur: 'u2', nom: 'Bob', dans_une_equipe: true },
    ], indisponibles: [], sans_reponse: [] } as any;
    composant.equipesPermanentes = [{ id: 'p1', name: 'Secours A', member_ids: ['u1', 'u2', 'u3'], leader: 'u1' } as any];
    composant.partirDe('p1');
    expect(Array.from(composant.selectionMembres)).toEqual(['u1']);     // u2 déjà en mission, u3 pas disponible
    expect(composant.chef).toBe('u1');
    expect(composant.nomEquipe).toBe('Secours A');
    expect(composant.absentsDeLEquipe).toBe(2);
    composant.composerEquipe();
    const requete = http.expectOne(r => r.url.endsWith('/mobilisations/m1/composer/'));
    expect(requete.request.body).toEqual({ nom: 'Secours A', membres: ['u1'], chef: 'u1', depuis: 'p1', nature: 'TERRAIN' });
    http.expectNone(r => r.url.includes('/teams/'));
  });

  it('un appareil part avec une équipe, et le PC reçoit quelqu\'un (16/12/2026)', () => {
    composant.courante = mobilisation('ENGAGEE', { equipes: [
      { id: 't1', nom: 'Équipe 1', chef: null, chef_nom: null, membres: [{ id: 'u1', nom: 'Ana' }] },
      { id: 'pc', nom: 'Liaison', nature: 'PC', chef: null, chef_nom: null, membres: [] },
    ] as any });
    expect(composant.peutDeplacer).toBeTrue();
    composant.deplacer('u1', 'pc');
    const r = http.expectOne(x => x.url.endsWith('/mobilisations/m1/deplacer-membre/'));
    expect(r.request.body).toEqual({ membre: 'u1', vers: 'pc' });
    composant.appareils = [
      { id: 'a1', designation: 'Radio', numero: '12', depot: 'Local', etat: 'EN_SERVICE', etat_libelle: '', pris: false },
      { id: 'a2', designation: 'Radio', numero: '13', depot: 'Local', etat: 'EN_SERVICE', etat_libelle: '', pris: true },
    ];
    expect(composant.appareilsLibres.map(a => a.id)).toEqual(['a1']);
  });

  it('le matériel lié part avec son équipe', () => {
    composant.courante = mobilisation('PREPARATION');
    composant.ligneStock = { article: 'v1', designation: 'VTU', unite: 'u', depot: 'd1', depot_nom: 'Local', libre: 1 };
    composant.quantite = 1;
    composant.equipeDuMateriel = 't1';
    composant.ajouterMateriel();
    const requete = http.expectOne(r => r.url.endsWith('/mobilisations/m1/materiel/'));
    expect(requete.request.body).toEqual({ article: 'v1', depot: 'd1', quantite: 1, equipe: 't1' });
  });

  it('décocher le chef le retire', () => {
    composant.basculerMembre('u1');
    composant.chef = 'u1';
    composant.basculerMembre('u1');
    expect(composant.chef).toBeNull();
  });

  it('un véhicule du parc part avec une équipe, l\'équipage manquant est signalé (16/12/2026)', () => {
    composant.courante = mobilisation('PREPARATION', { equipes: [{ id: 'e1', nom: 'Équipe 1', chef: null, chef_nom: null, membres: [] }] });
    composant.parc = [
      { id: 'v1', indicatif: 'VPSP 1', modele: 'VPSP', prevu: false, indisponible: null },
      { id: 'v2', indicatif: 'VPSP 2', modele: 'VPSP', prevu: true, indisponible: null },
      { id: 'v3', indicatif: 'VL 1', modele: 'VL', prevu: false, indisponible: 'Maintenance, réparation' },
    ];
    expect(composant.parcLibre.map(v => v.id)).toEqual(['v1']);
    composant.vehiculeChoisi = 'v1';
    composant.equipeDuVehicule = 'e1';
    composant.ajouterVehicule();
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/mobilisations/m1/vehicule/'));
    expect(requete.request.body).toEqual({ vehicule: 'v1', equipe: 'e1' });
    requete.flush({ ...mobilisation('PREPARATION'), equipage_manquant: [{ role: 'Conducteur', qualifications: ['Permis de conduire B'], manque: 1 }] });
    expect(composant.erreur).toContain('1 Conducteur (Permis de conduire B)');
  });

  it("l'appel part par l'application et le courriel, le SMS seulement s'il est coché (31/12/2026)", () => {
    spyOn(window, 'confirm').and.returnValue(true);
    composant.courante = mobilisation('PREPARATION');
    composant.lancerAppel();
    const premier = http.expectOne(r => r.url.endsWith('/mobilisations/m1/appel/'));
    expect(premier.request.body.canaux).toEqual(['APPLICATION', 'BREVO_EMAIL']);
    premier.flush(mobilisation('PREPARATION'));
    composant.canauxAppel.BREVO_SMS = true;
    composant.lancerAppel();
    expect(http.expectOne(r => r.url.endsWith('/mobilisations/m1/appel/')).request.body.canaux).toContain('BREVO_SMS');
  });

  it('au départ, une équipe sans compétence est signalée (31/12/2026)', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    composant.courante = mobilisation('ACCEPTEE');
    composant.valider();
    http.expectOne(r => r.url.endsWith('/mobilisations/m1/valider/'))
      .flush({ ...mobilisation('ENGAGEE'), bilan: { ordres: 2, suggestions: 0, equipes_sans_competence: ['Équipe 1'] } });
    expect(composant.succes).toContain('2 ordre(s)');
    expect(composant.succes).toContain('Équipe 1 ne sera pas proposée');
  });
});
