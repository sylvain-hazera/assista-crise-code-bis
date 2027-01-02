import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { CrisesComponent } from './crises.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { Crisis, DroitsCrise } from '../../shared/models/crisis.model';

/**
 * Le détail d'une crise suit le rôle que le serveur donne à l'appelant (15/12/2026) : une
 * association qui n'est pas engagée sur la crise n'en voit que le résumé, et ne peut ni la
 * modifier, ni la clôturer, ni l'exporter.
 */
describe('CrisesComponent — droits sur la crise', () => {
  let composant: CrisesComponent;
  let http: HttpTestingController;

  const CRISE = { id: 'c1', name: 'Crue', type: 'INONDATION', start_date: '2026-12-15T08:00:00Z', is_open: true } as Crisis;

  function droits(role: DroitsCrise['role'], extra: Partial<DroitsCrise> = {}): DroitsCrise {
    const gere = role === 'GESTIONNAIRE';
    return { role, modifier: gere, cloturer: gere, exporter: gere, zone: gere, demarrage: gere,
             voir_acteurs: gere || role === 'ACTEUR', points: gere || role === 'ACTEUR',
             proposer_aide: role === 'AUCUN', ...extra };
  }

  function ouvrir(reponse: DroitsCrise): void {
    composant.openDetail(CRISE);
    http.expectOne(r => r.url.endsWith('/crises/c1/mes-droits/')).flush(reponse);
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [...fournisseursDeTest(), provideHttpClientTesting()],
      imports: [CrisesComponent],
    });
    composant = TestBed.createComponent(CrisesComponent).componentInstance;
    http = TestBed.inject(HttpTestingController);
    composant.ngOnInit();
  });

  afterEach(() => http.match(() => true));

  it('dit ce qui est encore en cours avant de clore', () => {
    ouvrir(droits('GESTIONNAIRE'));
    const demande = spyOn(window, 'confirm').and.returnValue(false);
    composant.cloturerCrisis();
    expect(demande).not.toHaveBeenCalled();
    http.expectOne(r => r.url.endsWith('/crises/c1/reste-en-cours/'))
      .flush({ dossiers_ouverts: 2, equipes_engagees: 0, personnes_en_centre: 14 });
    expect(demande.calls.mostRecent().args[0]).toContain('2 dossiers encore ouverts');
    expect(demande.calls.mostRecent().args[0]).toContain('14 personnes présentes en centre');
    http.expectNone(r => r.url.endsWith('/crises/c1/cloturer/'));
  });

  it('sur une crise partagée, une mairie termine chez elle et peut reprendre', () => {
    ouvrir(droits('GESTIONNAIRE', { cloturer_pour_toutes: false, autres_collectivites: ['Mairie B'], terminee_chez_nous: false }));
    const demande = spyOn(window, 'confirm').and.returnValue(true);
    composant.cloturerCrisis();
    http.expectOne(r => r.url.endsWith('/crises/c1/reste-en-cours/')).flush({ dossiers_ouverts: 0, equipes_engagees: 0, personnes_en_centre: 0 });
    expect(demande.calls.mostRecent().args[0]).toContain('pour votre collectivité');
    http.expectOne(r => r.url.endsWith('/crises/c1/cloturer/')).flush({ status: 'terminee_chez_nous', end_date: null });
    expect(composant.selectedCrisis?.is_open).toBeTrue();
    expect(composant.droits?.terminee_chez_nous).toBeTrue();

    composant.reprendreCrisis();
    http.expectOne(r => r.url.endsWith('/crises/c1/reprendre/')).flush({ status: 'ok' });
    expect(composant.droits?.terminee_chez_nous).toBeFalse();
  });

  it('qui ferme pour toutes lit d\'abord quelles collectivités gèrent encore la crise', () => {
    ouvrir(droits('GESTIONNAIRE', { cloturer_pour_toutes: true, autres_collectivites: ['Mairie B'] }));
    const demande = spyOn(window, 'confirm').and.returnValue(false);
    composant.cloturerCrisis();
    http.expectOne(r => r.url.endsWith('/crises/c1/reste-en-cours/')).flush({ dossiers_ouverts: 0, equipes_engagees: 0, personnes_en_centre: 0 });
    expect(demande.calls.mostRecent().args[0]).toContain('Mairie B');
    http.expectNone(r => r.url.endsWith('/crises/c1/cloturer/'));
  });

  it('une association sans rôle ne pilote rien et peut proposer son aide', () => {
    ouvrir(droits('AUCUN'));
    expect(composant.gere).toBeFalse();
    expect(composant.membre).toBeFalse();
    expect(composant.canCloturerCrisis).toBeFalse();
    expect(composant.canExportCrisis).toBeFalse();
    expect(composant.droits?.proposer_aide).toBeTrue();
  });

  it('une association acceptée est membre sans piloter', () => {
    ouvrir(droits('ACTEUR'));
    expect(composant.membre).toBeTrue();
    expect(composant.gere).toBeFalse();
    expect(composant.canCloturerCrisis).toBeFalse();
  });

  it('la collectivité qui pilote a tout', () => {
    ouvrir(droits('GESTIONNAIRE'));
    expect(composant.gere).toBeTrue();
    expect(composant.canCloturerCrisis).toBeTrue();
    expect(composant.canExportCrisis).toBeTrue();
  });

  it('tant que les droits ne sont pas arrivés, rien de la gestion n\'apparaît', () => {
    composant.openDetail(CRISE);
    expect(composant.gere).toBeFalse();
    expect(composant.canCloturerCrisis).toBeFalse();
  });

  it('résume ce que l\'association engage', () => {
    expect(composant.engagementResume({
      equipes_engagees_noms: [{ id: 't1', nom: 'Équipe Bleue' }],
      materiel_engage: [{ designation: 'Motopompe', quantite: 2 }],
    } as never)).toBe('Équipe Bleue, Motopompe ×2');
  });
});
