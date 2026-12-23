import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { Subject, throwError } from 'rxjs';

import { RecherchePersonneCreateComponent } from './recherche-personne-create.component';
import { RecherchePersonneService } from '../../services/recherche-personne.service';
import { fournisseursDeTest } from '../../testing/test-providers';

/** Déclarer une personne recherchée : un échec se dit, un second appui ne crée pas une seconde fiche. */
describe('RecherchePersonneCreateComponent', () => {
  let composant: RecherchePersonneCreateComponent;
  let service: RecherchePersonneService;
  let naviguer: jasmine.Spy;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [RecherchePersonneCreateComponent], providers: fournisseursDeTest() });
    composant = TestBed.createComponent(RecherchePersonneCreateComponent).componentInstance;
    service = TestBed.inject(RecherchePersonneService);
    naviguer = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
    composant.modele = { source: 'FAMILLE', crise: 'crise-1', nom: 'Perrin', prenom: 'Louis' };
  });

  it('un second appui pendant l\'envoi ne crée pas une seconde fiche', () => {
    const reponse = new Subject<any>();
    const creer = spyOn(service, 'create').and.returnValue(reponse);
    composant.enregistrer();
    composant.enregistrer();
    composant.enregistrer();
    expect(creer).toHaveBeenCalledTimes(1);
    expect(composant.envoiEnCours).toBeTrue();
    reponse.next({ id: 'r1' });
    expect(naviguer).toHaveBeenCalled();
  });

  it('un échec se dit, garde la saisie et rend le bouton', () => {
    const identifiants: string[] = [];
    spyOn(service, 'create').and.callFake((corps: FormData) => {
      identifiants.push(String(corps.get('identifiant_client')));
      return throwError(() => ({ status: 0 }));
    });
    composant.enregistrer();
    expect(composant.envoiEnCours).toBeFalse();
    expect(composant.erreurEnvoi).toContain('Pas de réseau');
    expect(composant.modele.nom).toBe('Perrin');
    expect(naviguer).not.toHaveBeenCalled();

    // Le nouvel essai porte le même identifiant : le serveur peut reconnaître la fiche.
    composant.enregistrer();
    expect(identifiants[1]).toBe(identifiants[0]);
  });

  it('reprend le motif d\'un refus du serveur', () => {
    spyOn(service, 'create').and.returnValue(throwError(() => ({ status: 400, error: { nom: ['Ce champ est obligatoire.'] } })));
    composant.enregistrer();
    expect(composant.erreurEnvoi).toContain('Ce champ est obligatoire.');
  });

  it('réduit la photo choisie avant l\'envoi', async () => {
    const reduite = new File([new Uint8Array(50)], 'louis.jpg', { type: 'image/jpeg' });
    composant.alleger = jasmine.createSpy('alleger').and.resolveTo(reduite);
    await composant.onFileSelected({ target: { files: [new File([new Uint8Array(500)], 'louis.jpg', { type: 'image/jpeg' })] } });
    expect(composant.fichier).toBe(reduite);
    URL.revokeObjectURL(composant.previewUrl!);
  });
});
