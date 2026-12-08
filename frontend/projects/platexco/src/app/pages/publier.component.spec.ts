import { signal } from '@angular/core';
import { TestBed, fakeAsync, tick } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { AdresseSuggeree, PlatexcoService } from '../platexco.service';
import { PublierComponent } from './publier.component';

describe('Publier : adresse du lieu de stockage', () => {
  const questions: { q: string; presDe: [number, number] | null }[] = [];
  const suggestion: AdresseSuggeree = { libelle: '2 Rue des Ateliers 33500 Libourne', position: [-0.24, 44.91] };
  let cree: unknown[] = [];

  beforeEach(() => {
    questions.length = 0;
    cree = [];
    TestBed.configureTestingModule({
      providers: [provideRouter([]), {
        provide: PlatexcoService,
        useValue: {
          moi: signal({ admis: true, peut_agir: true, position: [-0.243, 44.915] }),
          lieuxStockage: () => of([]),
          rechercherAdresse: (q: string, presDe: [number, number] | null) => { questions.push({ q, presDe }); return of([suggestion]); },
          creerLieuStockage: (...args: unknown[]) => { cree = args; return of({ id: 'l1', nom: 'Centre technique', adresse: suggestion.libelle }); },
        },
      }],
    });
  });

  it('propose les adresses pendant la frappe, près de la commune, et garde la position choisie', fakeAsync(() => {
    const f = TestBed.createComponent(PublierComponent);
    const c = f.componentInstance;
    f.detectChanges();
    c.saisirAdresse('2 rue des at');
    tick(300);
    expect(questions).toEqual([{ q: '2 rue des at', presDe: [-0.243, 44.915] }]);
    expect(c.suggestions()).toEqual([suggestion]);

    c.choisirAdresse(suggestion);
    expect(c.suggestions().length).toBe(0);
    c.nouveauLieu.nom = 'Centre technique';
    c.creerLieu();
    expect(cree).toEqual(['Centre technique', suggestion.libelle, [-0.24, 44.91]]);
    expect(c.b.lieu_stockage).toBe('l1');
  }));

  it('ne cherche rien avant trois caractères', fakeAsync(() => {
    const f = TestBed.createComponent(PublierComponent);
    f.detectChanges();
    f.componentInstance.saisirAdresse('2 r');
    tick(300);
    f.componentInstance.saisirAdresse('2 ');
    tick(300);
    expect(questions.length).toBe(1);
  }));
});
