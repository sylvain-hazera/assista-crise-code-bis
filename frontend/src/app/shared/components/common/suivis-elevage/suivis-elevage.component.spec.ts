import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../../../environments/environment';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { lotDeTest, suiviDeTest } from '../../../../testing/elevage-de-test';
import { SuiviAnimaux } from '../../../../services/elevage.service';
import { SuivisElevageComponent } from './suivis-elevage.component';

const api = `${environment.apiUrl}/animaux`;

describe('Suivi des élevages (31/12/2026)', () => {
  let http: HttpTestingController;

  function creer(suivis: SuiviAnimaux[], lots = [lotDeTest(), lotDeTest({ id: 'l2', nom: 'Brebis' })]) {
    TestBed.configureTestingModule({ providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(SuivisElevageComponent);
    fixture.componentRef.setInput('crise', 'c1');
    fixture.componentRef.setInput('lots', lots);
    fixture.detectChanges();
    http.expectOne(r => r.url === `${api}/suivis/` && r.params.get('crise') === 'c1').flush(suivis);
    fixture.detectChanges();
    return fixture;
  }
  const bouton = (racine: HTMLElement, texte: string) =>
    Array.from(racine.querySelectorAll('button')).find(b => b.textContent!.includes(texte)) as HTMLButtonElement | undefined;

  it('un animal seul au domicile : on va le chercher ou le nourrir, sans ordre d\'évacuation', () => {
    const base = suiviDeTest();
    const fixture = creer([{ ...base, lot_resume: { ...base.lot_resume, au_domicile: true, adresse: '3 rue du Port' } }]);
    bouton(fixture.nativeElement, 'Décider')!.click();
    fixture.detectChanges();
    bouton(fixture.nativeElement, 'Aller le chercher')!.click();
    fixture.detectChanges();
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('3 rue du Port');
    expect(texte).toContain("consignes d'accès sont dans son dossier");
    expect(texte).not.toContain("ordre d'évacuation");
  });

  it('un élevage à décider : on choisit, la note part avec la décision, la page est prévenue', () => {
    const fixture = creer([suiviDeTest()]);
    const page = fixture.nativeElement as HTMLElement;
    let relire = 0;
    fixture.componentInstance.change.subscribe(() => relire++);
    expect(page.textContent).toContain('1 à décider');
    expect(page.textContent).toContain('sans compte, à appeler');
    expect(bouton(page, 'Clore')).toBeUndefined();
    bouton(page, 'Décider')!.click();
    fixture.detectChanges();
    expect(bouton(page, 'Enregistrer la décision')!.disabled).toBeTrue();
    bouton(page, 'Nourrir sur place')!.click();
    fixture.componentInstance.note = ' Par le haut ';
    fixture.detectChanges();
    expect(page.textContent).toContain('équipe de ravitaillement');
    bouton(page, 'Enregistrer la décision')!.click();
    const envoi = http.expectOne(`${api}/suivis/s1/decider/`);
    expect(envoi.request.body).toEqual({ conduite: 'NOURRIR', note: 'Par le haut' });
    envoi.flush(suiviDeTest({ conduite: 'NOURRIR' }));
    http.expectOne(r => r.url === `${api}/suivis/`).flush([]);
    expect(relire).toBe(1);
  });

  it('un refus du serveur reste affiché et ne ferme pas la saisie', () => {
    const fixture = creer([suiviDeTest()]);
    const c = fixture.componentInstance;
    c.ouvrirDecision(c.suivis[0]);
    c.choix = 'EVACUER';
    c.decider(c.suivis[0]);
    http.expectOne(`${api}/suivis/s1/decider/`).flush({ detail: 'Cet élevage est déclaré non évacuable.' }, { status: 400, statusText: 'Bad Request' });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[role=alert]').textContent).toContain('non évacuable');
    expect(c.ouvert).toBe('s1');
  });

  it('nourri sur place : livraison, « fait », clôture ; et ouvrir le suivi d\'un autre', () => {
    const fixture = creer([suiviDeTest({ conduite: 'NOURRIR', prochain_geste: { code: 'RAVITAILLER', libelle: "Ravitailler aujourd'hui", presse: true } })]);
    const page = fixture.nativeElement as HTMLElement;
    const gestes: unknown[] = [];
    fixture.componentInstance.geste.subscribe(g => gestes.push(g));
    bouton(page, 'Prévoir une livraison')!.click();
    expect(gestes).toEqual([{ lot: 'l1', code: 'RAVITAILLER' }]);
    bouton(page, 'Ravitaillement fait')!.click();
    http.expectOne(`${api}/suivis/s1/ravitaille/`);
    bouton(page, 'Clore')!.click();
    fixture.detectChanges();
    fixture.componentInstance.enCours = null;
    fixture.componentInstance.clore(fixture.componentInstance.suivis[0]);
    http.expectOne(`${api}/suivis/s1/clore/`);
    expect(fixture.componentInstance.lotsSansSuivi.map(l => l.id)).toEqual(['l2']);
    fixture.componentInstance.lotAOuvrir = 'l2';
    fixture.componentInstance.ouvrirSuivi();
    expect(http.expectOne(`${api}/lots/l2/ouvrir-suivi/`).request.body).toEqual({ crise: 'c1' });
  });

  it('dans le pilotage, aucun bouton qui mène à un formulaire absent', () => {
    const fixture = creer([suiviDeTest({ conduite: 'EVACUER', prochain_geste: { code: 'VOYAGE', libelle: 'Prévoir un voyage', presse: true } })], []);
    fixture.componentRef.setInput('avecFormulaires', false);
    fixture.detectChanges();
    http.expectNone(r => r.url === `${api}/suivis/`);
    expect(bouton(fixture.nativeElement, 'Prévoir le voyage')).toBeUndefined();
    expect(bouton(fixture.nativeElement, 'Changer la décision')).toBeDefined();
  });
});
