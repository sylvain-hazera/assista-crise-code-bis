import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';

import { CatalogueAValiderService } from '../../../../services/catalogue-a-valider.service';
import { CatalogueAValiderComponent } from './catalogue-a-valider.component';

describe('CatalogueAValiderComponent', () => {
  const barque = { id: 'b', nom: 'Barqe', usages: 2, institution: 'Mairie', crise: 'Odet', crise_en_cours: true };
  let service: jasmine.SpyObj<CatalogueAValiderService>;

  function creer(attente = [barque]) {
    service = jasmine.createSpyObj('CatalogueAValiderService', ['liste', 'garder', 'fusionner', 'retirer']);
    service.liste.and.returnValue(of(attente));
    TestBed.configureTestingModule({ imports: [CatalogueAValiderComponent],
      providers: [{ provide: CatalogueAValiderService, useValue: service }] });
    const f = TestBed.createComponent(CatalogueAValiderComponent);
    f.componentInstance.catalogue = 'competences';
    f.componentInstance.entrees = [{ id: 'x', nom: 'Barque' }, { id: 'b', nom: 'Barqe', a_valider: true }];
    f.detectChanges();
    return f;
  }

  it("n'affiche rien quand il n'y a rien à trier", () => {
    expect(creer([]).nativeElement.textContent.trim()).toBe('');
  });

  it('garde une entrée pour tous et prévient la page', () => {
    const c = creer().componentInstance;
    service.garder.and.returnValue(of({}));
    let prevenue = false;
    c.change.subscribe(() => prevenue = true);
    c.garder(barque);
    expect(service.garder).toHaveBeenCalledOnceWith('competences', 'b');
    expect(c.attente).toEqual([]);
    expect(prevenue).toBeTrue();
  });

  it('fusionne après confirmation, jamais vers une entrée elle-même à valider', () => {
    const c = creer().componentInstance;
    expect(c.cibles.map(x => x.id)).toEqual(['x']);
    const demande = spyOn(window, 'confirm').and.returnValue(false);
    c.cible['b'] = 'x';
    c.fusionner(barque);
    expect(service.fusionner).not.toHaveBeenCalled();
    demande.and.returnValue(true);
    service.fusionner.and.returnValue(throwError(() => ({ status: 400, error: { error: 'Déjà ensemble' } })));
    c.fusionner(barque);
    expect(service.fusionner).toHaveBeenCalledOnceWith('competences', 'b', 'x');
    expect(c.attente.length).toBe(1);
    expect(c.erreur).toContain('Déjà ensemble');
  });
});
