import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ProposeHelpFormComponent } from './propose-help-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';
import { Router } from '@angular/router';
import { Subject, defer, of, throwError } from 'rxjs';
import { OfferService } from '../../../services/offer.service';
import { jourLocal } from '../../../shared/utils/jour-local';

describe('ProposeHelpFormComponent', () => {
  let component: ProposeHelpFormComponent;
  let fixture: ComponentFixture<ProposeHelpFormComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [ProposeHelpFormComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(ProposeHelpFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it("transport d'animaux d'élevage : têtes par voyage et attelage fourni (12/12/2026)", () => {
    if (!component.offerRows.length) component.addOffer();
    const ligne = component.rowGroup(component.offerRows.at(0));
    ligne.patchValue({ type: component.TYPE_TRANSPORT, transportType: 'ANIMAUX' });
    expect(ligne.get('capaciteTetes')?.value).toBeNull();
    expect(ligne.get('attelageFourni')?.value).toBeFalse();
  });

  it('les jours de disponibilité envoyés sont ceux affichés (jour de l\'appareil, pas jour UTC)', () => {
    expect(component.joursDispo.length).toBe(8);
    expect(component.joursDispo[0].date).toBe(jourLocal(new Date()));
  });

  describe('envoi', () => {
    let service: OfferService;
    let naviguer: jasmine.Spy;

    beforeEach(() => {
      service = TestBed.inject(OfferService);
      naviguer = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
      if (!component.offerRows.length) component.addOffer();
      component.offerRows.at(0).patchValue({ type: 'Autre', description: 'Aide au nettoyage des caves' });
      component.informationForm.patchValue({
        lastName: 'Perrin', firstName: 'Jeanne', email: 'jeanne@courriel.exemple', phoneNumber: '0612345678',
        organisationNom: 'Les voisins solidaires', acceptCgu: true,
      });
    });

    it('un second appui pendant l\'envoi ne crée pas une seconde offre', () => {
      const reponse = new Subject<any>();
      const creer = spyOn(service, 'create').and.returnValue(reponse);
      component.onSubmit();
      component.onSubmit();
      expect(creer).toHaveBeenCalledTimes(1);
      expect(component.envoiEnCours).toBeTrue();
      reponse.next({ id: 'o1' });
      reponse.complete();
      expect(naviguer).toHaveBeenCalledWith(['/depot-enregistre'], { queryParams: { type: 'offre' } });
    });

    it('après un échec partiel, ne renvoie que la ligne qui n\'est pas passée, dans le même dépôt groupé', () => {
      component.addOffer();
      component.offerRows.at(1).patchValue({ type: 'Autre', description: 'Garde d\'enfants en journée' });
      const partis: { description: string; groupe: string; identifiant: string }[] = [];
      let coupure = true;
      spyOn(service, 'create').and.callFake((fd: any) => defer(() => {
        const description = String(fd.get('description'));
        partis.push({ description, groupe: String(fd.get('groupe_id')), identifiant: String(fd.get('identifiant_client')) });
        return description.includes('Garde') && coupure
          ? throwError(() => ({ status: 502 })) : of({ id: 'offre-' + partis.length } as any);
      }));

      component.onSubmit();
      expect(partis.length).toBe(2);
      expect(component.envoiEnCours).toBeFalse();
      expect(component.erreurEnvoi).toContain('indisponible');
      expect(component.erreurEnvoi).toContain('déjà enregistrée');
      expect(naviguer).not.toHaveBeenCalled();

      coupure = false;
      component.onSubmit();
      expect(partis.length).toBe(3);
      expect(partis[2].description).toContain('Garde');
      expect(partis[2].identifiant).toBe(partis[1].identifiant);
      expect(partis[2].groupe).toBe(partis[0].groupe);
      expect(partis[0].identifiant).not.toBe(partis[1].identifiant);
      expect(naviguer).toHaveBeenCalled();
    });
  });
});
