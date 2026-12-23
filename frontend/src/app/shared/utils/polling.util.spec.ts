import { fakeAsync, tick } from '@angular/core/testing';
import { NEVER, Observable, Subject, of, throwError } from 'rxjs';
import { pollWhileVisible } from './polling.util';

describe('pollWhileVisible', () => {
  it('continue après une lecture en erreur, et la signale', fakeAsync(() => {
    let tours = 0;
    const recus: number[] = [];
    const erreurs: unknown[] = [];
    let termine = false;
    const abonnement = pollWhileVisible(
      () => (++tours === 2 ? throwError(() => new Error('502')) : of(tours)), 1_000,
      { surErreur: e => erreurs.push(e) },
    ).subscribe({ next: v => recus.push(v), error: () => { termine = true; }, complete: () => { termine = true; } });

    tick(0);      // première lecture
    tick(1_000);  // deuxième : en erreur
    tick(1_000);  // troisième : la relève est toujours là
    abonnement.unsubscribe();

    expect(recus).toEqual([1, 3]);
    expect(erreurs.length).toBe(1);
    expect(termine).toBeFalse();
  }));

  it('n\'annule pas une lecture plus lente que l\'intervalle', fakeAsync(() => {
    const reponses: Subject<string>[] = [];
    const recus: string[] = [];
    const abonnement = pollWhileVisible(() => {
      const reponse = new Subject<string>();
      reponses.push(reponse);
      return reponse;
    }, 1_000).subscribe(v => recus.push(v));

    tick(0);
    tick(2_500);                       // deux tours passent pendant la première lecture
    expect(reponses.length).toBe(1);   // aucune seconde requête tant que la première est en vol
    reponses[0].next('lente');
    reponses[0].complete();
    expect(recus).toEqual(['lente']);
    tick(1_000);                       // la relève reprend au tour suivant
    expect(reponses.length).toBe(2);
    abonnement.unsubscribe();
  }));

  it('abandonne une lecture pendue et repart', fakeAsync(() => {
    let tours = 0;
    const recus: number[] = [];
    const erreurs: unknown[] = [];
    const abonnement = pollWhileVisible<number>(
      () => (++tours === 1 ? (NEVER as Observable<number>) : of(tours)), 1_000,
      { delaiMaxMs: 3_000, surErreur: e => erreurs.push(e) },
    ).subscribe(v => recus.push(v));

    tick(0);
    tick(3_000);   // la première lecture est abandonnée
    tick(1_000);
    abonnement.unsubscribe();

    expect(erreurs.length).toBe(1);
    expect(recus.length).toBeGreaterThan(0);
  }));

  it('signale aussi une lecture qui lève une exception avant de partir', fakeAsync(() => {
    const erreurs: unknown[] = [];
    let tours = 0;
    const abonnement = pollWhileVisible<number>(() => {
      if (++tours === 1) throw new Error('avant de partir');
      return of(tours);
    }, 1_000, { surErreur: e => erreurs.push(e) }).subscribe();
    tick(0);
    tick(1_000);
    abonnement.unsubscribe();
    expect(erreurs.length).toBe(1);
    expect(tours).toBe(2);
  }));
});
