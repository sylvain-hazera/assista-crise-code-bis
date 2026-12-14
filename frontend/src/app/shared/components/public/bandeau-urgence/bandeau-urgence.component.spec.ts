import { TestBed } from '@angular/core/testing';
import { BandeauUrgenceComponent } from './bandeau-urgence.component';

describe('BandeauUrgenceComponent', () => {
  it('affiche le 18 et le 112 en liens d\'appel', () => {
    const fixture = TestBed.configureTestingModule({ imports: [BandeauUrgenceComponent] })
      .createComponent(BandeauUrgenceComponent);
    fixture.detectChanges();
    const liens = Array.from(fixture.nativeElement.querySelectorAll('a')) as HTMLAnchorElement[];
    expect(liens.map(a => a.getAttribute('href'))).toEqual(['tel:18', 'tel:112']);
  });
});
