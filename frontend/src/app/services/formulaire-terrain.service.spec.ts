import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';

import { environment } from '../../environments/environment';
import { AuthService } from '../auth/services/auth.service';
import { ReponseAEnvoyer } from '../shared/models/formulaire-terrain.model';
import { fournisseursDeTest } from '../testing/test-providers';
import { relever, retirer } from './file-attente-chiffree';
import { FormulaireTerrainService, sortDeLEnvoi } from './formulaire-terrain.service';

const api = `${environment.apiUrl}/formulaires-terrain`;
const attendre = (ms = 40) => new Promise(r => setTimeout(r, ms));

async function viderLeStockage(): Promise<void> {
  for (const { identifiant } of await relever<unknown>()) await retirer(identifiant);
}

describe('Formulaires de terrain : la file des réponses', () => {
  let http: HttpTestingController;
  let service: FormulaireTerrainService;
  let compte: jasmine.Spy;

  const reponse = (identifiant: string): ReponseAEnvoyer =>
    ({ formulaire: 'f1', identifiant_client: identifiant, donnees: {}, saisie_le: '2026-12-22T09:00:00Z' });

  beforeEach(async () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    service = TestBed.inject(FormulaireTerrainService);
    compte = spyOn(TestBed.inject(AuthService), 'getCurrentUser').and.returnValue({ id: 'compte-1' } as any);
    await viderLeStockage();
  });
  afterEach(async () => { await viderLeStockage(); });

  it('seul un refus motivé retire une saisie : ni la limite de débit, ni une erreur du serveur', () => {
    for (const statut of [0, 401, 408, 429, 502, 503, 504]) expect(sortDeLEnvoi(statut)).withContext(`${statut}`).toBe('reseau');
    for (const statut of [400, 404, 409, 410, 413, 422]) expect(sortDeLEnvoi(statut)).withContext(`${statut}`).toBe('refus');
    for (const statut of [403, 500]) expect(sortDeLEnvoi(statut)).withContext(`${statut}`).toBe('a_garder');
    expect(sortDeLEnvoi(undefined)).toBe('reseau');
  });

  it('une réponse que le serveur n\'a pas pu enregistrer (429, 500) est gardée, pas perdue', async () => {
    for (const statut of [429, 500]) {
      const envoi = service.repondre(reponse(`r-${statut}`));
      http.expectOne(`${api}/f1/repondre/`).flush({}, { status: statut, statusText: 'Plus tard' });
      expect(await envoi).toBe('en_attente');
    }
    expect(await service.enAttente()).toBe(2);
  });

  it('une réponse refusée (400) est rendue à l\'écran, sans entrer en file', async () => {
    const envoi = service.repondre(reponse('r-400'));
    http.expectOne(`${api}/f1/repondre/`).flush({ detail: 'Réponse incomplète.' }, { status: 400, statusText: 'Refusé' });
    await expectAsync(envoi).toBeRejected();
    expect(await service.enAttente()).toBe(0);
  });

  it('au nouvel essai : une erreur du serveur garde la réponse sans retenir la suivante, et rien de privé ne part', async () => {
    for (const identifiant of ['r-1', 'r-2']) {
      const envoi = service.repondre(reponse(identifiant));
      http.expectOne(`${api}/f1/repondre/`).error(new ProgressEvent('error'));
      await envoi;
    }
    const passage = service.viderLaFile();
    await attendre();
    const premiere = http.expectOne(`${api}/f1/repondre/`);
    expect(Object.keys(premiere.request.body)).not.toContain('_auteur');
    expect(Object.keys(premiere.request.body)).not.toContain('_zone');
    premiere.flush({}, { status: 500, statusText: 'Erreur' });
    await attendre();
    http.expectOne(`${api}/f1/repondre/`).flush({ id: 'x', deja_recue: false });
    expect(await passage).toBe(1);
    expect(service.dernierPassage).toEqual({ refusees: 0, gardees: 1 });
    expect(await service.enAttente()).toBe(1);
  });

  it('la file appartient au compte : le suivant sur l\'appareil ne l\'envoie pas sous son nom', async () => {
    const envoi = service.repondre(reponse('r-1'));
    http.expectOne(`${api}/f1/repondre/`).error(new ProgressEvent('error'));
    await envoi;

    compte.and.returnValue({ id: 'compte-2' } as any);
    expect(await service.enAttente()).toBe(0);
    expect(await service.viderLaFile()).toBe(0);
    http.expectNone(`${api}/f1/repondre/`);

    compte.and.returnValue({ id: 'compte-1' } as any);
    expect(await service.enAttente()).toBe(1);
  });
});
