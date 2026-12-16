import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { ZoneAcceptationModalComponent } from './zone-acceptation-modal.component';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { ImplicationInstitution } from '../../../models/implication.model';

/**
 * Choisir la zone en acceptant une institution sur une crise.
 *
 * La règle posée le 28/10/2026 : « je ne donne pas les droits sur une commune sur laquelle je
 * n'ai pas les droits ». Elle est appliquée par le SERVEUR ; ce qui se vérifie ici, c'est que
 * l'écran n'invente rien par-dessus et traduit fidèlement les deux manières d'accorder —
 * des communes nommées, ou toute la zone de la crise.
 */
describe('ZoneAcceptationModalComponent', () => {
  let composant: ZoneAcceptationModalComponent;
  let http: HttpTestingController;

  const IMPLICATION = { id: 'i1', institution_nom: 'Casques Jaunes' } as ImplicationInstitution;
  const URL = '/implications-crises/i1/zone-delegable/';

  function repondre(zone: Partial<{ communes: { code: string; nom: string }[];
                                    couvre_toute_la_crise: boolean;
                                    deja_accordees: string[] }>): void {
    http.expectOne(r => r.url.includes(URL)).flush({
      communes: zone.communes ?? [],
      couvre_toute_la_crise: zone.couvre_toute_la_crise ?? false,
      deja_accordees: zone.deja_accordees ?? [],
    });
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [...fournisseursDeTest(), provideHttpClientTesting()],
      imports: [ZoneAcceptationModalComponent],
    });
    composant = TestBed.createComponent(ZoneAcceptationModalComponent).componentInstance;
    composant.implication = IMPLICATION;
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.match(() => true);
    http.verify();
  });

  it('coche d\'emblée la seule commune accordable', () => {
    // Demander de cocher l'unique case possible est une formalité vide, et en pleine crise
    // chaque geste compte.
    composant.ngOnInit();
    repondre({ communes: [{ code: '29026', nom: 'Châteauneuf' }] });

    expect(composant.estCochee('29026')).toBeTrue();
    expect(composant.peutValider).toBeTrue();
  });

  it('ne coche rien quand plusieurs communes sont possibles', () => {
    composant.ngOnInit();
    repondre({ communes: [
      { code: '29026', nom: 'Châteauneuf' }, { code: '29027', nom: 'Beuzec' },
    ] });

    expect(composant.selection.size).toBe(0);
    expect(composant.peutValider).toBeFalse();
  });

  it('reprend les communes déjà accordées', () => {
    composant.ngOnInit();
    repondre({
      communes: [{ code: '29026', nom: 'A' }, { code: '29027', nom: 'B' }],
      deja_accordees: ['29027'],
    });

    expect(composant.estCochee('29027')).toBeTrue();
    expect(composant.estCochee('29026')).toBeFalse();
  });

  it('n\'envoie aucune commune pour « toute la crise »', () => {
    // Et c'est volontaire : l'acceptation reste juste si la crise s'étend ensuite.
    composant.ngOnInit();
    repondre({ communes: [{ code: '29026', nom: 'A' }], couvre_toute_la_crise: true });
    composant.basculerToutLeCrise();

    composant.accepter();

    const requete = http.expectOne(r => r.url.includes('/valider/'));
    expect(requete.request.body).toEqual({ mode: 'AFFECTATION', zone: null });
    requete.flush({});
  });

  it('envoie les communes cochées', () => {
    composant.ngOnInit();
    repondre({ communes: [{ code: '29026', nom: 'A' }, { code: '29027', nom: 'B' }] });
    composant.basculer('29026');
    composant.basculer('29027');

    composant.accepter();

    const requete = http.expectOne(r => r.url.includes('/valider/'));
    expect((requete.request.body as { communes: string[] }).communes.sort())
      .toEqual(['29026', '29027']);
    requete.flush({});
  });

  it('cocher une commune sort du mode « toute la crise »', () => {
    // Les deux diraient la même chose aujourd'hui, mais pas demain si la crise s'étend.
    composant.ngOnInit();
    repondre({ communes: [{ code: '29026', nom: 'A' }], couvre_toute_la_crise: true });
    composant.basculerToutLeCrise();
    expect(composant.touteLaCrise).toBeTrue();

    composant.basculer('29026');

    expect(composant.touteLaCrise).toBeFalse();
    expect(composant.estCochee('29026')).toBeTrue();
  });

  it('décocher une commune déjà accordée y retire l\'accord, sans toucher aux autres', () => {
    // Une mairie reste maîtresse chez elle pendant toute la crise.
    composant.ngOnInit();
    repondre({
      communes: [{ code: '29026', nom: 'A' }, { code: '29027', nom: 'B' }],
      deja_accordees: ['29026', '29027'],
    });
    composant.basculer('29027');

    composant.accepter();

    const requete = http.expectOne(r => r.url.includes('/decider/'));
    expect(requete.request.body).toEqual({ acceptees: ['29026'], refusees: ['29027'], mode: 'AFFECTATION', zone: null });
    requete.flush({});
  });

  it('tout décocher reste un geste possible : c\'est retirer son accord', () => {
    composant.ngOnInit();
    repondre({ communes: [{ code: '29026', nom: 'A' }], deja_accordees: ['29026'] });
    composant.basculer('29026');

    expect(composant.peutValider).toBeTrue();
    expect(composant.resume).toBe('aucune commune (accord retiré sur 1)');
  });

  it('n\'accorde rien quand le donneur n\'a de droits sur aucune commune', () => {
    composant.ngOnInit();
    repondre({ communes: [] });

    expect(composant.peutValider).toBeFalse();
    expect(composant.resume).toBe('aucune commune');
  });

  it('règle les thèmes acceptés, le mode et le secteur', () => {
    composant.implication = { ...IMPLICATION, themes_detail: [{ id: 'b1', nom: 'Hébergement' }, { id: 'b2', nom: 'Nettoyage' }] };
    composant.ngOnInit();
    repondre({ communes: [{ code: '29027', nom: 'Châteauneuf' }] });
    expect(composant.themesCoches.size).toBe(2);   // tout coché par défaut
    composant.basculerTheme('b2');
    composant.mode = 'GESTION';
    composant.secteur = 'z1';
    composant.accepter();

    const requete = http.expectOne(r => r.url.endsWith('/implications-crises/i1/valider/'));
    expect(requete.request.body).toEqual({ communes: ['29027'], themes: ['b1'], mode: 'GESTION', zone: 'z1' });
  });

  it('sans aucun thème coché, on n\'accepte pas', () => {
    composant.implication = { ...IMPLICATION, themes_detail: [{ id: 'b1', nom: 'Hébergement' }] };
    composant.ngOnInit();
    repondre({ communes: [{ code: '29027', nom: 'Châteauneuf' }] });
    composant.basculerTheme('b1');
    expect(composant.peutValider).toBeFalse();
  });

  it('déjà acceptée chez moi : seuls les réglages changent', () => {
    composant.implication = { ...IMPLICATION, themes_detail: [{ id: 'b1', nom: 'Hébergement' }],
      reglages: [{ commune: '29027', themes: [{ id: 'b1', nom: 'Hébergement' }], themes_en_attente: [],
                   mode: 'GESTION', zone: null }] };
    composant.ngOnInit();
    repondre({ communes: [{ code: '29027', nom: 'Châteauneuf' }], deja_accordees: ['29027'] });
    expect(composant.mode).toBe('GESTION');
    composant.mode = 'AFFECTATION';
    composant.accepter();
    const requete = http.expectOne(r => r.url.endsWith('/implications-crises/i1/regler/'));
    expect(requete.request.body).toEqual({ themes: ['b1'], mode: 'AFFECTATION', zone: null });
  });
});
