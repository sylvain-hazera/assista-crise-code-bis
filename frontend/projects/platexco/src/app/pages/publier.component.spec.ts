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
  let contactCree: unknown = null;

  beforeEach(() => {
    questions.length = 0;
    cree = [];
    contactCree = null;
    TestBed.configureTestingModule({
      providers: [provideRouter([]), {
        provide: PlatexcoService,
        useValue: {
          moi: signal({ admis: true, peut_agir: true, position: [-0.243, 44.915], utilisateur_id: 'moi' }),
          lieuxStockage: () => of([]),
          contacts: () => of([{ id: 'moi', prenom: 'Anne', nom: 'Roux', nom_affiche: 'Anne Roux', fonction: 'DGS',
                                telephone: '', email: 'anne@x.test', actif: true }]),
          creerContact: (n: { prenom: string; nom: string; email: string }) => {
            contactCree = n;
            return of({ id: 'c2', prenom: n.prenom, nom: n.nom, nom_affiche: `${n.prenom} ${n.nom}`, fonction: '',
                        telephone: '', email: n.email, actif: false });
          },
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

  it('propose la personne qui publie comme contact, et ajoute un nouveau contact à l\'annuaire', () => {
    const f = TestBed.createComponent(PublierComponent);
    const c = f.componentInstance;
    f.detectChanges();
    expect(c.b.contact).toBe('moi');
    c.nouveauContact = { prenom: 'Paul', nom: 'Durand', fonction: '', telephone: '', email: 'paul@x.test' };
    c.creerContact();
    expect(contactCree).toEqual({ prenom: 'Paul', nom: 'Durand', fonction: '', telephone: '', email: 'paul@x.test' });
    expect(c.b.contact).toBe('c2');
    expect(c.contacts().map(x => x.id)).toEqual(['c2', 'moi']);
  });

  it('refuse un nouveau contact sans e-mail', () => {
    const f = TestBed.createComponent(PublierComponent);
    const c = f.componentInstance;
    f.detectChanges();
    c.nouveauContact = { prenom: 'Paul', nom: 'Durand', fonction: '', telephone: '', email: '' };
    c.creerContact();
    expect(contactCree).toBeNull();
    expect(c.erreurContact()).toContain('e-mail');
  });
});
