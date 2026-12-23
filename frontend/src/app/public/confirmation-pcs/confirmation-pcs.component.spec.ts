import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of, throwError } from 'rxjs';

import { ConfirmationPcsComponent } from './confirmation-pcs.component';
import { AccuserReceptionPCSService } from '../../services/accuser-reception-pcs.service';
import { fournisseursDeTest } from '../../testing/test-providers';

/** Le lien d'accusé de réception d'une alerte PCS : une coupure ne doit pas le faire passer
 * pour un lien mort. */
describe('ConfirmationPcsComponent', () => {
  let fixture: ComponentFixture<ConfirmationPcsComponent>;
  let service: AccuserReceptionPCSService;
  const ACCUSE = { institution_nom: 'Rive-de-Gier', crise_nom: 'Crue du Gier', deja_confirme: false } as any;
  const texte = () => (fixture.nativeElement as HTMLElement).textContent!;

  function ouvrir(lecture: jasmine.Spy): void {
    fixture = TestBed.createComponent(ConfirmationPcsComponent);
    fixture.detectChanges();
    expect(lecture).toHaveBeenCalledWith('JETON-1');
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [ConfirmationPcsComponent],
      providers: [...fournisseursDeTest(),
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ token: 'JETON-1' }) } } }],
    });
    service = TestBed.inject(AccuserReceptionPCSService);
  });

  it('dit « lien plus valide » quand le serveur ne connaît pas le lien', () => {
    ouvrir(spyOn(service, 'getByToken').and.returnValue(throwError(() => ({ status: 404 }))));
    expect(texte()).toContain('Ce lien n\'est plus valide');
    expect(fixture.nativeElement.querySelector('button')).toBeNull();
  });

  it('sans réseau, ne condamne pas le lien et propose de réessayer', () => {
    const lecture = spyOn(service, 'getByToken').and.returnValue(throwError(() => ({ status: 0 })));
    ouvrir(lecture);
    expect(texte()).not.toContain('plus valide');
    expect(texte()).toContain('Votre lien n\'est pas en cause');

    lecture.and.returnValue(of(ACCUSE));
    (fixture.nativeElement.querySelector('button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(texte()).toContain('Merci de confirmer');
    expect(texte()).not.toContain('Votre lien n\'est pas en cause');
  });

  it('une limite de débit ou un serveur en redémarrage ne sont pas un lien mort', () => {
    const lecture = spyOn(service, 'getByToken');
    for (const status of [429, 502, 503]) {
      lecture.and.returnValue(throwError(() => ({ status })));
      const composant = TestBed.createComponent(ConfirmationPcsComponent).componentInstance;
      composant.charger();
      expect(composant.notFound).withContext(String(status)).toBeFalse();
      expect(composant.injoignable).withContext(String(status)).toBeTrue();
    }
  });

  it('une réponse qui ne part pas faute de réseau le dit', () => {
    ouvrir(spyOn(service, 'getByToken').and.returnValue(of(ACCUSE)));
    spyOn(service, 'repondre').and.returnValue(throwError(() => ({ status: 0 })));
    fixture.componentInstance.repondre('PAS_DE_RAPPEL');
    expect(fixture.componentInstance.errorMessage).toContain('Pas de réseau');
    expect(fixture.componentInstance.submitting).toBeFalse();
  });
});
