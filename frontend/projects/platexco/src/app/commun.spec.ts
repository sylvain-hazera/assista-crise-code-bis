import { TestBed } from '@angular/core/testing';
import { EtoilesComponent, GRILLE_ETOILES } from './commun';

describe('EtoilesComponent', () => {
  it('remplit autant d\'étoiles que la valeur et le dit en toutes lettres', () => {
    const f = TestBed.createComponent(EtoilesComponent);
    f.componentRef.setInput('valeur', 3);
    f.detectChanges();
    const el: HTMLElement = f.nativeElement;
    expect(el.querySelectorAll('svg.pleine').length).toBe(3);
    expect(el.querySelector('[role="img"]')?.getAttribute('aria-label')).toBe('3 étoiles sur 5');
  });

  it('la grille va de 1 à 5', () => {
    expect(GRILLE_ETOILES.map(g => g.n)).toEqual([1, 2, 3, 4, 5]);
  });
});
