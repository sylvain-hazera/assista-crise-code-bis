import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RappelAssociationComponent } from './rappel-association.component';
import { AuthService } from '../../../../auth/services/auth.service';

describe('RappelAssociationComponent', () => {
  function creer(association: unknown) {
    const auth = { isLoggedIn: () => true, getCurrentUser: () => ({ association_a_declarer: association }) };
    TestBed.configureTestingModule({
      imports: [RappelAssociationComponent],
      providers: [provideRouter([]), { provide: AuthService, useValue: auth }],
    });
    const fixture = TestBed.createComponent(RappelAssociationComponent);
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  it('ne montre rien quand le compte a son association', () => {
    expect(creer(null).querySelector('.rappel')).toBeNull();
  });

  it('invite à remplir la fiche de l\'association absente de l\'annuaire', () => {
    const el = creer({ nom: 'UDIOM42', statut: 'A_DECLARER' });
    expect(el.textContent).toContain('UDIOM42');
    expect(el.querySelector('a')?.getAttribute('href')).toBe('/rejoindre-association');
  });
});
