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
      materiel: [], point_rendez_vous: null, point_rendez_vous_nom: null, lieu_rendez_vous: '',
      validee_le: null, demobilisee_le: null, date_creation: '2026-12-15T20:00:00Z', ...extra,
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
});
