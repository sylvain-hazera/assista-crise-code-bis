import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { AuthService } from '../../auth/services/auth.service';
import { AlertesTerritoire } from '../../services/alertes-territoire.service';
import { definirTerritoire, reinitialiserTerritoire } from '../../shared/utils/territoire';
import { AlertesTerritoireComponent, territoireSuivi } from './alertes-territoire.component';

const api = `${environment.apiUrl}/territoire/alertes/`;

const reponse = (peutDeclarer = true): AlertesTerritoire => ({
  territoire: '988',
  peut_declarer: peutDeclarer,
  niveaux: {
    CYCLONE: [
      { code: 'PRE_ALERTE', libelle: 'Pré-alerte cyclonique', rang: 1 },
      { code: 'ALERTE_1', libelle: 'Alerte cyclonique de niveau 1', rang: 2 },
      { code: 'ALERTE_2', libelle: 'Alerte cyclonique de niveau 2', rang: 3 },
      { code: 'SAUVEGARDE', libelle: 'Phase de sauvegarde', rang: 4 },
      { code: 'LEVEE', libelle: 'Levée', rang: 0 },
    ],
    TSUNAMI: [{ code: 'ALERTE', libelle: 'Alerte tsunami', rang: 3 }, { code: 'LEVEE', libelle: 'Levée', rang: 0 }],
  },
  communes: [{ code: '98814', nom: 'Lifou' }, { code: '98818', nom: 'Nouméa' }],
  territoires: [{ code: '971', nom: 'Guadeloupe' }, { code: '988', nom: 'Nouvelle-Calédonie' }],
  en_cours: [{
    id: 'a1', territoire: '988', nature: 'CYCLONE', niveau: 'ALERTE_1', libelle: 'Alerte cyclonique de niveau 1',
    rang: 2, nom: 'Niran', communes: ['98818'], message: 'Fermeture des écoles.', consigne: 'Restez chez vous.',
    declaree_par: 'DSCGR', declaree_le: '2026-12-19T01:00:00Z', modifiee_le: '2026-12-19T03:00:00Z', levee_le: null,
    historique: [{ niveau: 'PRE_ALERTE', le: '2026-12-19T01:00:00Z', par: 'DSCGR', message: '' }],
  }],
  levees: [],
});

describe('Alertes du territoire (19/12/2026)', () => {
  let http: HttpTestingController;

  beforeEach(() => definirTerritoire({
    code: '988', nom: 'Nouvelle-Calédonie', centre: [-21.3, 165.6], zoom: 7,
    communes: [
      { code: '98818', nom: 'Nouméa', codeDepartement: '988' },
      { code: '98814', nom: 'Lifou', codeDepartement: '988' },
    ],
  }));
  afterEach(() => reinitialiserTerritoire());

  function monter(peutDeclarer = true) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    spyOn(TestBed.inject(AuthService), 'getCurrentUser').and.returnValue(
      { institution_departement_code: '988' } as any);
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesTerritoireComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === api && r.params.get('territoire') === '988').flush(reponse(peutDeclarer));
    fixture.detectChanges();
    return { fixture, page: fixture.nativeElement as HTMLElement };
  }

  it('suit le territoire de la structure, sinon celui de l’instance', () => {
    expect(territoireSuivi('988')).toBe('988');
    expect(territoireSuivi('33')).toBe('988');
    expect(territoireSuivi('974')).toBe('974');
  });

  it('administrateur de la plateforme : choisit le territoire, les phases suivent', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    spyOn(TestBed.inject(AuthService), 'getCurrentUser').and.returnValue({ institution_departement_code: '33' } as any);
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesTerritoireComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === api && r.params.get('territoire') === '988').flush(reponse());
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.choix-territoire select')).not.toBeNull();
    const c = fixture.componentInstance;
    c.territoire = '971';
    c.changerTerritoire();
    http.expectOne(r => r.url === api && r.params.get('territoire') === '971').flush({
      ...reponse(), territoire: '971', en_cours: [],
      niveaux: { CYCLONE: [
        { code: 'JAUNE', libelle: 'Vigilance jaune cyclone : soyez attentifs', rang: 1 },
        { code: 'ORANGE', libelle: 'Vigilance orange cyclone : préparez-vous', rang: 2 },
      ] },
      communes: [{ code: '97105', nom: 'Basse-Terre' }],
    });
    fixture.detectChanges();
    expect(c.saisie.niveau).toBe('JAUNE');
    expect(c.natures.map(n => n.code)).toEqual(['CYCLONE']);
    expect(page.textContent).toContain('Guadeloupe');
    expect(page.textContent).toContain('Basse-Terre');
  });

  it('aux Antilles, la vigilance violette mène à la grise malgré un rang égal', () => {
    const { fixture } = monter();
    const c = fixture.componentInstance;
    c.donnees!.niveaux = { CYCLONE: [
      { code: 'ROUGE', libelle: 'Rouge', rang: 3 }, { code: 'VIOLET', libelle: 'Violet', rang: 4 },
      { code: 'GRIS', libelle: 'Gris', rang: 4 }] };
    expect(c.phaseSuivante({ ...reponse().en_cours[0], niveau: 'VIOLET', rang: 4 })?.code).toBe('GRIS');
    expect(c.classe({ niveau: 'GRIS', rang: 4 })).toBe('niveau-sauvegarde');
  });

  it('montre l’alerte en cours, sa couleur, ses communes et la phase suivante', () => {
    const { page } = monter();
    const bandeau = page.querySelector('[data-alerte="a1"]') as HTMLElement;
    expect(bandeau.className).toContain('niveau-2');
    expect(bandeau.textContent).toContain('Niran');
    expect(bandeau.textContent).toContain('Nouméa');
    expect(bandeau.textContent).toContain('Passer en Alerte cyclonique de niveau 2');
    expect(page.querySelectorAll('.communes input[type=checkbox]').length).toBe(2);
  });

  it('passe à la phase suivante, après confirmation', () => {
    const { fixture, page } = monter();
    const question = spyOn(window, 'confirm').and.returnValue(true);
    (Array.from(page.querySelectorAll('[data-alerte="a1"] button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Passer en'))!.click();
    const req = http.expectOne(r => r.method === 'POST' && r.url === api);
    expect(req.request.body).toEqual(jasmine.objectContaining({ territoire: '988', niveau: 'ALERTE_2', alerte: 'a1' }));
    req.flush({ ...reponse().en_cours[0], niveau: 'ALERTE_2', libelle: 'Alerte cyclonique de niveau 2', rang: 3 });
    http.expectOne(r => r.method === 'GET' && r.url === api).flush(reponse());
    fixture.detectChanges();
    expect(page.textContent).toContain('les structures du territoire sont prévenues');
    expect(question.calls.mostRecent().args[0]).toContain('Alerte cyclonique de niveau 2');
    expect(question.calls.mostRecent().args[0]).toContain('Nouméa');
  });

  it('sans confirmation, ni changement de phase ni déclaration ne partent (22/12/2026)', () => {
    const { fixture, page } = monter();
    spyOn(window, 'confirm').and.returnValue(false);
    (Array.from(page.querySelectorAll('[data-alerte="a1"] button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Passer en'))!.click();
    const c = fixture.componentInstance;
    c.saisie = { nature: 'CYCLONE', niveau: 'PRE_ALERTE', nom: 'Oma', message: '' };
    c.declarer();
    http.expectNone(r => r.method === 'POST');
    expect((window.confirm as jasmine.Spy).calls.mostRecent().args[0]).toContain('tout le territoire');
  });

  it('une réponse perdue ne s’affiche pas comme un refus : l’état est relu', () => {
    const { fixture, page } = monter();
    spyOn(window, 'confirm').and.returnValue(true);
    const c = fixture.componentInstance;
    c.saisie = { nature: 'CYCLONE', niveau: 'PRE_ALERTE', nom: 'Oma', message: '' };
    c.declarer();
    http.expectOne(r => r.method === 'POST').flush('', { status: 504, statusText: 'Gateway Timeout' });
    http.expectOne(r => r.method === 'GET' && r.url === api).flush(reponse());
    fixture.detectChanges();
    expect(page.textContent).toContain('a pu être enregistrée');
    expect(page.textContent).not.toContain('Déclaration refusée');
  });

  it('l’historique affiche le libellé de la phase, pas son code', () => {
    const { page } = monter();
    expect(page.querySelector('.historique')?.textContent).toContain('Pré-alerte cyclonique');
  });

  it('déclare une alerte sur les communes cochées', () => {
    const { fixture } = monter();
    const c = fixture.componentInstance;
    c.saisie = { nature: 'CYCLONE', niveau: 'PRE_ALERTE', nom: 'Oma', message: '' };
    c.basculerCommune('98814');
    spyOn(window, 'confirm').and.returnValue(true);
    c.declarer();
    const req = http.expectOne(r => r.method === 'POST');
    expect(req.request.body).toEqual(jasmine.objectContaining(
      { nature: 'CYCLONE', niveau: 'PRE_ALERTE', nom: 'Oma', communes: ['98814'] }));
  });

  it('sans droit de déclarer : ni formulaire ni boutons', () => {
    const { page } = monter(false);
    expect(page.querySelector('.declarer')).toBeNull();
    expect(page.querySelector('[data-alerte="a1"] button')).toBeNull();
  });
});
