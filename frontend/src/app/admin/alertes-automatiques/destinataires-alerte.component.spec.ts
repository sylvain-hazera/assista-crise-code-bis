import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { TableauDestinataires } from '../../services/alertes-automatiques.service';
import { DestinatairesAlerteComponent } from './destinataires-alerte.component';

const url = `${environment.apiUrl}/alertes-automatiques/destinataires/`;
const tableau = (champs: Partial<TableauDestinataires> = {}): TableauDestinataires => ({
  lignes: [], contacts: [{ id: 'u1', nom: 'Camille Maire', fonction: 'Maire' }], sms_pret: false, association: false,
  astreinte_possible: true, a_rattraper: [], rattrapage: ['Camille Maire'],
  phenomenes: [{ code: 'PLUIE', libelle: 'Pluie intense', famille: 'Eau', active: true },
               { code: 'SEISME', libelle: 'Séisme', famille: 'Terre', active: false }], ...champs });
const astreinte: TableauDestinataires['lignes'][number] = {
  id: 'd1', genre: 'ASTREINTE', libelle: 'Élu d’astreinte', toutes: false, phenomenes: ['PLUIE'], exceptionnel_seulement: true,
  application: true, email: true, sms: false, titulaires: [],
  aujourd_hui: [{ nom: 'Dominique Adjoint', compte: false, application: false, email: false, sms: false }] };

describe('Qui est prévenu (01/01/2027)', () => {
  let http: HttpTestingController;

  function creer(t: TableauDestinataires) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(DestinatairesAlerteComponent);
    fixture.componentRef.setInput('institution', 'i1');
    fixture.detectChanges();
    http.expectOne(r => r.url === url && r.params.get('institution') === 'i1').flush(t);
    fixture.detectChanges();
    return fixture;
  }
  const bouton = (page: HTMLElement, texte: string) =>
    [...page.querySelectorAll('button')].find(b => b.textContent?.includes(texte)) as HTMLButtonElement;

  it('sans réglage, dit qui est prévenu : tous les comptes, ou les cadres d’une association', () => {
    const fixture = creer(tableau());
    expect(fixture.nativeElement.textContent).toContain('tous les comptes de la structure reçoivent');
    fixture.componentInstance.tableau = tableau({ association: true });
    fixture.changeDetectorRef.markForCheck();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('les cadres de l’association reçoivent');
    expect(bouton(fixture.nativeElement, 'astreinte')).toBeUndefined();
  });

  it('ajouter une personne et choisir ses alertes', () => {
    const fixture = creer(tableau());
    bouton(fixture.nativeElement, 'Ajouter une personne').click();
    const c = fixture.componentInstance;
    c.saisie!.titulaires[0].utilisateur = 'u1';
    c.choisirToutes(false);
    expect(c.saisie!.phenomenes).toEqual(['PLUIE']);
    c.cocher(['SEISME'], true);
    c.cocher(['PLUIE'], false);
    c.enregistrer();
    const requete = http.expectOne(url);
    expect(requete.request.body).toEqual(jasmine.objectContaining({
      institution: 'i1', genre: 'PERSONNE', toutes: false, phenomenes: ['SEISME'],
      titulaires: [jasmine.objectContaining({ utilisateur: 'u1', debut: null })] }));
    requete.flush({ titulaires: ['Indiquez au moins une personne.'] }, { status: 400, statusText: 'Bad Request' });
    expect(c.erreur).toBe('Indiquez au moins une personne.');
    expect(c.saisie).not.toBeNull();
  });

  it('montre qui tient le rôle, qui est injoignable et les alertes en rattrapage', () => {
    const page = creer(tableau({ lignes: [astreinte], a_rattraper: ['PLUIE'] })).nativeElement as HTMLElement;
    const ligne = page.querySelector('[data-ligne="d1"]')!.textContent!;
    expect(ligne).toContain('Dominique Adjoint');
    expect(ligne).toContain('aucun de ces moyens');
    expect(ligne).toContain('Exceptionnelles seulement');
    expect(page.querySelector('.attention')!.textContent).toContain('Pluie intense');
    expect(page.textContent!.replace(/\s+/g, ' ')).toContain('élus et responsables, par l\'application et par courriel : Camille Maire');
  });

  it('retirer demande une confirmation', () => {
    const fixture = creer(tableau({ lignes: [astreinte] }));
    bouton(fixture.nativeElement, 'Retirer').click();
    http.expectNone(r => r.method === 'DELETE');
    fixture.changeDetectorRef.markForCheck();
    fixture.detectChanges();
    bouton(fixture.nativeElement, 'Confirmer le retrait').click();
    http.expectOne(r => r.method === 'DELETE' && r.params.get('id') === 'd1').flush(tableau());
    expect(fixture.componentInstance.tableau!.lignes).toEqual([]);
  });

  it('réservé aux responsables : rien ne s’affiche sur un refus', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(DestinatairesAlerteComponent);
    fixture.componentRef.setInput('institution', 'i1');
    fixture.detectChanges();
    http.expectOne(r => r.url === url).flush({}, { status: 403, statusText: 'Forbidden' });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('section')).toBeNull();
  });
});
