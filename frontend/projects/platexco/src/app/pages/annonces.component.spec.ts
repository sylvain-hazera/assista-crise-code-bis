import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { FiltresAnnonces, PlatexcoService } from '../platexco.service';
import { AnnoncesComponent } from './annonces.component';

describe('Annonces : recherche', () => {
  let appels: FiltresAnnonces[];

  beforeEach(() => {
    appels = [];
    TestBed.configureTestingModule({
      providers: [provideRouter([]), {
        provide: PlatexcoService,
        useValue: { moi: signal(null), annonces: (f: FiltresAnnonces) => { appels.push(f); return of([]); } },
      }],
    });
  });

  it('le bouton Rechercher relance la recherche avec le filtre « mobilisable en crise »', () => {
    const f = TestBed.createComponent(AnnoncesComponent);
    f.detectChanges();
    const el = f.nativeElement as HTMLElement;
    f.componentInstance.filtres.mobilisable = '1';
    f.componentInstance.filtres.q = 'groupe';
    (el.querySelector('button[aria-label="Rechercher"]') as HTMLButtonElement).click();
    const dernier = appels[appels.length - 1];
    expect(dernier.mobilisable).toBe('1');
    expect(dernier.q).toBe('groupe');
  });
});
