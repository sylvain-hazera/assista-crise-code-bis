import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { ImportInstitutionsComponent } from './import-institutions.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { ImportService } from '../../services/import.service';

describe('ImportInstitutionsComponent — commune', () => {
  for (const [colonnes, attendu] of [
    [['Nom', 'Type', 'Code INSEE de la commune (obligatoire pour une mairie)'], 'Code INSEE de la commune (obligatoire pour une mairie)'],
    [['Nom', 'Type', 'Code postal'], ''],
  ] as [string[], string][]) {
    it(`reconnaît « ${attendu || 'aucune colonne'} » parmi ${colonnes.length} en-têtes`, () => {
      TestBed.configureTestingModule({ imports: [ImportInstitutionsComponent], providers: fournisseursDeTest() });
      spyOn(TestBed.inject(ImportService), 'apercu').and.returnValue(of({ colonnes, total_lignes: 1, apercu: [] } as any));
      const c = TestBed.createComponent(ImportInstitutionsComponent).componentInstance;
      c.fichier = new File([''], 'x.csv');
      c.analyserFichier();
      expect(c.mapping.commune_code).toBe(attendu);
    });
  }
});
