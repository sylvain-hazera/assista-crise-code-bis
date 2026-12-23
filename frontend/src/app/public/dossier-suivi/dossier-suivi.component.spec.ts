import { TestBed } from '@angular/core/testing';
import { throwError } from 'rxjs';

import { DossierSuiviComponent } from './dossier-suivi.component';
import { DossierService } from '../../services/dossier.service';
import { fournisseursDeTest } from '../../testing/test-providers';

describe('DossierSuiviComponent — changement de statut en échec', () => {
  it('remet l\'ancien statut et le dit', () => {
    TestBed.configureTestingModule({ imports: [DossierSuiviComponent], providers: fournisseursDeTest() });
    const composant = TestBed.createComponent(DossierSuiviComponent).componentInstance;
    spyOn(TestBed.inject(DossierService), 'definirStatut').and.returnValue(throwError(() => ({ status: 0 })));
    composant.dossier = { id: 'd1', numero: 'DOS-2026-014', statut: 'EN_COURS' } as any;

    composant.onStatutChange('RESOLU');

    expect(composant.dossier!.statut).toBe('EN_COURS');
    expect(composant.savingStatut).toBeFalse();
    expect(composant.statutError).toContain('n\'a pas été enregistré');
    expect(composant.statutError).toContain('Pas de réseau');
  });
});
