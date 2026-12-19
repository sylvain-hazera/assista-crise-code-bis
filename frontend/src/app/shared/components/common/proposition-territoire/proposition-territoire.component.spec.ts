import { ComponentFixture, TestBed } from '@angular/core/testing';
import { PropositionTerritoireComponent } from './proposition-territoire.component';
import { definirTerritoire, reinitialiserTerritoire, territoireActif } from '../../../utils/territoire';

const CENTRAL = {
  code: 'FR', nom: 'France',
  territoires: { '988': { code: '988', nom: 'Nouvelle-Calédonie', emprise: [163.5, -22.9, 168.2, -19.4],
    centre: [-21.3, 165.6], zoom: 7 } },
};

describe('PropositionTerritoireComponent (19/12/2026)', () => {
  let fixture: ComponentFixture<PropositionTerritoireComponent>;

  beforeEach(() => {
    localStorage.setItem('userLocation', JSON.stringify({ latitude: -22.27, longitude: 166.45 }));
    definirTerritoire(CENTRAL);
    TestBed.configureTestingModule({ imports: [PropositionTerritoireComponent] });
    fixture = TestBed.createComponent(PropositionTerritoireComponent);
    spyOn(fixture.componentInstance, 'recharger');
    fixture.detectChanges();
  });

  afterEach(() => {
    reinitialiserTerritoire();
    localStorage.removeItem('userLocation');
    localStorage.removeItem('territoire-affiche');
  });

  it('propose la Nouvelle-Calédonie à quelqu\'un qui s\'y trouve', () => {
    expect(fixture.nativeElement.textContent).toContain('Nouvelle-Calédonie');
  });

  it('bascule et recharge sur « Oui »', () => {
    (fixture.nativeElement.querySelector('.principale') as HTMLButtonElement).click();
    expect(territoireActif().code).toBe('988');
    expect(fixture.componentInstance.recharger).toHaveBeenCalled();
  });

  it('ne repose plus la question après un refus, sans recharger', () => {
    const boutons = fixture.nativeElement.querySelectorAll('button');
    (boutons[1] as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.proposition')).toBeNull();
    expect(fixture.componentInstance.recharger).not.toHaveBeenCalled();
    expect(localStorage.getItem('territoire-affiche')).toBe('FR');
  });
});
