import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of, throwError } from 'rxjs';

import { EngagementRessourceComponent } from './engagement-ressource.component';
import { EngagementRessourceService } from '../../services/engagement-ressource.service';
import { fournisseursDeTest } from '../../testing/test-providers';

/** Le lien « je confirme / je pars / je suis arrivé » d'un offreur retenu. */
describe('EngagementRessourceComponent', () => {
  let service: EngagementRessourceService;
  const STATUT = { offer_title: 'Tronçonneuse', team_nom: 'Équipe 1', statut: 'RETENUE', statut_libelle: 'Retenue',
                   actions_possibles: ['confirmer', 'decliner'] } as any;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [EngagementRessourceComponent],
      providers: [...fournisseursDeTest(),
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ token: 'JETON-2' }) } } }],
    });
    service = TestBed.inject(EngagementRessourceService);
  });

  it('une coupure au chargement n\'est pas un lien mort ; le nouvel essai aboutit', () => {
    const lecture = spyOn(service, 'getByToken').and.returnValue(throwError(() => ({ status: 0 })));
    const fixture = TestBed.createComponent(EngagementRessourceComponent);
    fixture.detectChanges();
    const composant = fixture.componentInstance;
    expect(composant.notFound).toBeFalse();
    expect(composant.injoignable).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Votre lien n\'est pas en cause');

    lecture.and.returnValue(of(STATUT));
    (fixture.nativeElement.querySelector('button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(composant.injoignable).toBeFalse();
    expect(fixture.nativeElement.textContent).toContain('Je confirme ma venue');
  });

  it('un lien inconnu reste dit « plus valide »', () => {
    spyOn(service, 'getByToken').and.returnValue(throwError(() => ({ status: 404 })));
    const fixture = TestBed.createComponent(EngagementRessourceComponent);
    fixture.detectChanges();
    expect(fixture.componentInstance.notFound).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Ce lien n\'est plus valide');
  });

  it('une action qui ne part pas faute de réseau ne dit pas qu\'elle « n\'est plus disponible »', () => {
    spyOn(service, 'getByToken').and.returnValue(of(STATUT));
    spyOn(service, 'agir').and.returnValue(throwError(() => ({ status: 0 })));
    const fixture = TestBed.createComponent(EngagementRessourceComponent);
    fixture.detectChanges();
    fixture.componentInstance.agir('confirmer');
    expect(fixture.componentInstance.errorMessage).toContain('Pas de réseau');
    expect(fixture.componentInstance.errorMessage).not.toContain('plus disponible');
  });
});
