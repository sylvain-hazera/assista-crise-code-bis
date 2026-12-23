import { TestBed } from '@angular/core/testing';

import { CriseLieuThemeComponent } from './crise-lieu-theme.component';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { GeolocationService } from '../../../../services/geolocation.service';

describe('CriseLieuThemeComponent — familles', () => {
  it('groupe les sous-besoins sous leur famille, même quand la famille n\'est pas écoutée', () => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest(), imports: [CriseLieuThemeComponent] });
    const c = TestBed.createComponent(CriseLieuThemeComponent).componentInstance;
    c.besoins = [
      { id: 'f1', nom: 'Pompage & citernes', parent: null, actif: true, nature: null },
      { id: 'b1', nom: 'Pompage', parent: 'f1', actif: true, nature: null },
      { id: 'b2', nom: 'Cuve / citerne mobile', parent: 'f1', actif: true, nature: null },
      { id: 'b3', nom: 'Soutien psychologique', parent: 'f9', parent_nom: 'Secours & soins', actif: true, nature: null },
      { id: 'f2', nom: 'Transport', parent: null, actif: true, nature: null },
    ];
    expect(c.familles).toEqual([
      { nom: 'Pompage & citernes', sousBesoins: ['Cuve / citerne mobile', 'Pompage'] },
      { nom: 'Secours & soins', sousBesoins: ['Soutien psychologique'] },
      { nom: 'Transport', sousBesoins: [] },
    ]);
  });
});

describe('CriseLieuThemeComponent — crise d\'essai', () => {
  it('se lit « EXERCICE » dans la liste et, une fois choisie, prévient de ne pas y déposer un besoin réel', () => {
    TestBed.configureTestingModule({ providers: fournisseursDeTest(), imports: [CriseLieuThemeComponent] });
    // Le champ d'adresse demande la position dès qu'il s'affiche : pas de vraie demande ici.
    spyOn(TestBed.inject(GeolocationService), 'requestLocation').and.returnValue(new Promise(() => {}));
    const fixture = TestBed.createComponent(CriseLieuThemeComponent);
    const c = fixture.componentInstance;
    c.axe = 'request';
    fixture.detectChanges();
    c.crises = [
      { id: 'c1', name: 'Inondation — Rive-de-Gier', essai: true } as any,
      { id: 'c2', name: 'Feu de forêt' } as any,
    ];
    fixture.detectChanges();
    const options = Array.from(fixture.nativeElement.querySelectorAll('option')) as HTMLOptionElement[];
    expect(options.map(o => o.textContent!.trim())).toEqual(
      ['Choisissez la crise concernée', '[EXERCICE] Inondation — Rive-de-Gier', 'Feu de forêt']);
    expect(fixture.nativeElement.querySelector('.alerte-exercice')).toBeNull();

    c.criseId = 'c1';
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.alerte-exercice').textContent).toContain('EXERCICE');

    c.criseId = 'c2';
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.alerte-exercice')).toBeNull();
  });
});
