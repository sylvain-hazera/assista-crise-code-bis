import { TestBed } from '@angular/core/testing';
import { accueilDeTest, lotDeTest } from '../../../../testing/elevage-de-test';
import { COULEURS_CARTE_ANIMAUX, CarteAnimauxComponent } from './carte-animaux.component';

describe("Carte des animaux d'élevage (12/12/2026)", () => {
  it('un rond par lot (couleur de son état), un par lieu d\'accueil ; sans position, rien', () => {
    const composant = TestBed.createComponent(CarteAnimauxComponent).componentInstance;
    composant.lots = [lotDeTest({ etat: 'A_EVACUER' }), lotDeTest({ id: 'l2', latitude: null, longitude: null })];
    composant.accueils = [accueilDeTest(), accueilDeTest({ id: 'a2', valide: false, occupation: { presents: {}, places_libres: {}, melanges: ['OVINS'] } })];

    const traits = composant.donnees().features.map(f => f.properties as { id: string; genre: string; couleur: string; alerte: boolean });
    expect(traits.length).toBe(3);
    expect(traits.find(t => t.id === 'l1')).toEqual(jasmine.objectContaining({ couleur: COULEURS_CARTE_ANIMAUX.A_EVACUER, alerte: true }));
    expect(traits.find(t => t.id === 'a1')?.couleur).toBe(COULEURS_CARTE_ANIMAUX.accueil);
    expect(traits.find(t => t.id === 'a2')).toEqual(jasmine.objectContaining({ couleur: COULEURS_CARTE_ANIMAUX.accueil_propose, alerte: true }));
  });
});
