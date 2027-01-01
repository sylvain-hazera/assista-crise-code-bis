import { TestBed } from '@angular/core/testing';
import { Subject, of, throwError } from 'rxjs';

import { MesInterventionsComponent } from './mes-interventions.component';
import { DossierService } from '../../services/dossier.service';
import { fournisseursDeTest } from '../../testing/test-providers';

/** Un changement qui échoue ne doit ni bloquer la ligne, ni laisser croire qu'il est enregistré. */
describe('MesInterventionsComponent — changements en échec', () => {
  let composant: MesInterventionsComponent;
  let service: DossierService;
  const dossier = () => ({ id: 'd1', numero: 'DOS-2026-014', statut: 'EN_COURS', priorite: 'NORMALE', important: false } as any);

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [MesInterventionsComponent], providers: fournisseursDeTest() });
    composant = TestBed.createComponent(MesInterventionsComponent).componentInstance;
    service = TestBed.inject(DossierService);
  });

  it('statut refusé ou non parti : ancienne valeur remise, ligne libérée, message', () => {
    spyOn(service, 'definirStatut').and.returnValue(throwError(() => ({ status: 0 })));
    const d = dossier();
    composant.onStatutChange(d, 'RESOLU');
    expect(d.statut).toBe('EN_COURS');
    expect(composant.savingDossierId).toBeNull();
    expect(composant.erreurAction).toContain('DOS-2026-014');
    expect(composant.erreurAction).toContain('Pas de réseau');
  });

  it('statut en cours d\'envoi : ligne retenue, puis libérée à la réponse', () => {
    const reponse = new Subject<any>();
    spyOn(service, 'definirStatut').and.returnValue(reponse);
    const d = dossier();
    composant.onStatutChange(d, 'RESOLU');
    expect(composant.savingDossierId).toBe('d1');
    reponse.next({ ...d, statut: 'RESOLU' });
    reponse.complete();
    expect(d.statut).toBe('RESOLU');
    expect(composant.savingDossierId).toBeNull();
    expect(composant.erreurAction).toBe('');
  });

  it('priorité en échec : ancienne valeur remise et ligne libérée', () => {
    spyOn(service, 'definirPriorite').and.returnValue(throwError(() => ({ status: 500 })));
    const d = dossier();
    composant.onPrioriteChange(d, 'URGENTE');
    expect(d.priorite).toBe('NORMALE');
    expect(composant.savingDossierId).toBeNull();
    expect(composant.erreurAction).toContain('priorité');
  });

  it('« important » en échec : ligne libérée, message ; un succès efface le message', () => {
    const marquer = spyOn(service, 'marquerImportant').and.returnValue(throwError(() => ({ status: 502 })));
    const d = dossier();
    composant.toggleImportant(d);
    expect(d.important).toBeFalse();
    expect(composant.savingDossierId).toBeNull();
    expect(composant.erreurAction).toContain('important');

    marquer.and.returnValue(of({ ...d, important: true }));
    composant.toggleImportant(d);
    expect(d.important).toBeTrue();
    expect(composant.erreurAction).toBe('');
  });

  it('« Terminé sur le terrain » : pour le chef, sur un dossier en cours (31/12/2026)', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const terminer = spyOn(service, 'terminerTerrain').and.returnValue(of({ ...dossier(), statut: 'RESOLU' }));
    const d = { ...dossier(), je_dirige: true };
    expect(composant.peutTerminer(dossier())).toBeFalse();
    expect(composant.peutTerminer(d)).toBeTrue();
    composant.terminer(d);
    expect(terminer).toHaveBeenCalledWith('d1');
    expect(d.statut).toBe('RESOLU');
    expect(composant.peutTerminer(d)).toBeFalse();
  });
});
