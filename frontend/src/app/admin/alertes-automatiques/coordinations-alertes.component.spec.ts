import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { CoordinationAlertes, MatriceAlertes, PhenomeneAlerte } from '../../services/alertes-automatiques.service';
import { AlertesAutomatiquesComponent } from './alertes-automatiques.component';
import { CoordinationsAlertesComponent } from './coordinations-alertes.component';

const api = `${environment.apiUrl}/alertes-automatiques`;

const coordination = (champs: Partial<CoordinationAlertes>): CoordinationAlertes => ({
  id: 'e33', nom: 'Coordination départementale 33', departement: '33', libelle: 'Gironde (33)', region: 'Nouvelle-Aquitaine',
  active: false, destinataires: 1, phenomenes_actifs: 0, adaptees: 0, derniere_alerte: null, peut_regler: true, ...champs,
});
const seisme: PhenomeneAlerte = {
  code: 'SEISME', libelle: 'Séisme', famille: 'Terre', unite: 'magnitude', conseille: { alerte: 3.5, exceptionnel: 4.5 },
  minimum: 2, maximum: 7, pas: 0.1, radio_possible: true, reglages: {}, echelle: {}, source: { perime: false },
  regle: null, regle_modele: null, derniere_alerte: null,
};
const national = (coordinations: CoordinationAlertes[], champs: Partial<MatriceAlertes> = {}): MatriceAlertes => ({
  institution: { id: 'rr', nom: 'Réserve nationale' }, choix: [{ id: 'rr', nom: 'Réserve nationale' }],
  perimetre: { niveau: 'commune', code: '33293', communes: 1 }, phenomenes: [seisme], alertes: [],
  coordinations, modele_modifiable: true, ...champs,
});

/** Alertes par coordination départementale (01/01/2027, demande de Sylvain). */
describe('CoordinationsAlertesComponent', () => {
  const liste = [
    coordination({}),
    coordination({ id: 'e40', departement: '40', libelle: 'Landes (40)', active: true, destinataires: 2, phenomenes_actifs: 5, adaptees: 1 }),
    coordination({ id: 'e42', departement: '42', libelle: 'Loire (42)', region: 'Auvergne-Rhône-Alpes', destinataires: 0 }),
  ];
  function creer(coordinations = liste) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    const fixture = TestBed.createComponent(CoordinationsAlertesComponent);
    fixture.componentRef.setInput('coordinations', coordinations);
    fixture.detectChanges();
    return fixture;
  }
  const ligne = (page: HTMLElement, dep: string) => page.querySelector(`[data-departement="${dep}"]`) as HTMLElement;

  it('montre chaque département et refuse d’activer celui qui n’a personne à prévenir', () => {
    const page = creer().nativeElement as HTMLElement;
    expect(ligne(page, '42').textContent).toContain('aucun membre');
    expect((ligne(page, '42').querySelector('.interrupteur') as HTMLButtonElement).disabled).toBeTrue();
    expect((ligne(page, '33').querySelector('.interrupteur') as HTMLButtonElement).disabled).toBeFalse();
    expect(ligne(page, '40').textContent).toContain('dont 1 réglé sur place');
  });

  it('active d’un coup les départements prêts, et eux seuls', () => {
    const fixture = creer();
    const demandes: unknown[] = [];
    fixture.componentInstance.activer.subscribe(d => demandes.push(d));
    spyOn(window, 'confirm').and.returnValue(true);
    (fixture.nativeElement.querySelector('.btn-primary') as HTMLButtonElement).click();
    expect(demandes).toEqual([{ equipes: ['e33'], active: true }]);
  });

  it('ne coupe rien sans confirmation', () => {
    const fixture = creer();
    const demandes: unknown[] = [];
    fixture.componentInstance.activer.subscribe(d => demandes.push(d));
    spyOn(window, 'confirm').and.returnValue(false);
    (ligne(fixture.nativeElement, '40').querySelector('.interrupteur') as HTMLButtonElement).click();
    expect(demandes).toEqual([]);
  });

  it('cherche sans accent, par département ou région', () => {
    const c = creer().componentInstance;
    c.recherche = 'rhone';
    expect(c.affichees.map(x => x.id)).toEqual(['e42']);
  });

  it('signale une coordination active restée sans membre', () => {
    const page = creer([coordination({ active: true, destinataires: 0 })]).nativeElement as HTMLElement;
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('Gironde (33)');
  });
});

describe('Alertes automatiques d’une association nationale', () => {
  let http: HttpTestingController;
  function creer(matrice: MatriceAlertes) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesAutomatiquesComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === `${api}/`).flush(matrice);
    fixture.detectChanges();
    return fixture;
  }

  it('ouvre sur la vue d’ensemble et le modèle national', () => {
    const fixture = creer(national([coordination({})]));
    expect(fixture.componentInstance.portee).toBe('MODELE');
    expect(fixture.componentInstance.modifiable).toBeTrue();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Alertes par département');
  });

  it('laisse le modèle en lecture seule à qui ne peut pas le régler', () => {
    const fixture = creer(national([coordination({ peut_regler: false })], { modele_modifiable: false }));
    expect(fixture.componentInstance.modifiable).toBeFalse();
  });

  it('dit combien de départements sont activés et pourquoi un autre est refusé', () => {
    const fixture = creer(national([coordination({})]));
    fixture.componentInstance.activerCoordinations({ equipes: ['e33', 'e42'], active: true });
    http.expectOne(r => r.method === 'POST' && r.url === `${api}/coordinations/`).flush({
      ...national([coordination({ active: true })]), faites: 1, refus: [{ equipe: 'e42', motif: 'Loire : personne à prévenir.' }],
    });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.textContent).toContain('Alertes activées pour 1 département.');
    expect(page.querySelector('.bandeau.erreur')?.textContent).toContain('personne à prévenir');
  });

  it('ouvre une coordination et montre son état, sans la vue d’ensemble', () => {
    const fixture = creer(national([coordination({})]));
    fixture.componentInstance.ouvrirCoordination('e33');
    const demande = http.expectOne(r => r.url === `${api}/` && r.params.get('equipe') === 'e33');
    demande.flush({ ...national([]), coordinations: undefined,
      equipe: { id: 'e33', nom: 'Coordination départementale 33', departement: '33', active: false, destinataires: 1, peut_regler: false } });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('app-coordinations-alertes')).toBeNull();
    expect(page.textContent).toContain('Consultation seule');
    expect(fixture.componentInstance.modifiable).toBeFalse();
  });
});
