import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { AccesLimiteComponent } from './acces-limite.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { MatriceAcces } from '../../services/acces-limite.service';

describe('AccesLimiteComponent', () => {
  let composant: AccesLimiteComponent;
  let http: HttpTestingController;

  function matrice(p: Partial<MatriceAcces> = {}): MatriceAcces {
    return {
      matrice: [
        { domaine: 'SA_STRUCTURE', libelle: 'Sa fiche', niveau: 'OUI', niveau_libelle: 'Ouvert', comment: '' },
        { domaine: 'DECLARER_CRISE', libelle: 'Déclarer une crise', niveau: 'ACCORD', niveau_libelle: 'Sur accord', comment: '' },
        { domaine: 'POINT', libelle: 'Tenir un point précis', niveau: 'ACCORD', niveau_libelle: 'Sur accord', comment: '' },
        { domaine: 'PCS', libelle: 'PCS', niveau: 'NON', niveau_libelle: 'Fermé', comment: '' },
      ],
      familles: [], mes_institutions: [], domaines_fermes: [],
      peut_ouvrir_un_domaine: false, peut_ouvrir_un_point: false, ...p,
    };
  }

  function ouvrirLaPage(m: MatriceAcces): void {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest(), provideHttpClientTesting()], imports: [AccesLimiteComponent] });
    composant = TestBed.createComponent(AccesLimiteComponent).componentInstance;
    http = TestBed.inject(HttpTestingController);
    composant.ngOnInit();
    http.expectOne(r => r.url.endsWith('/acces-limite/')).flush(m);
    http.expectOne(r => r.url.endsWith('/acces-limite/ouvertures/')).flush([]);
    if (m.peut_ouvrir_un_domaine || m.peut_ouvrir_un_point) {
      http.expectOne(r => r.url.endsWith('/acces-limite/choix/')).flush({ structures: [], points: [] });
    }
  }

  it("le responsable d'une collectivité n'ouvre que le point précis", () => {
    ouvrirLaPage(matrice({ peut_ouvrir_un_point: true }));
    expect(composant.peutOuvrir).toBeTrue();
    expect(composant.domainesOuvrables.map(d => d.domaine)).toEqual(['POINT']);
  });

  it("l'administrateur ouvre tout ce qui s'ouvre sur accord, jamais ce qui est fermé", () => {
    ouvrirLaPage(matrice({ peut_ouvrir_un_domaine: true, peut_ouvrir_un_point: true }));
    expect(composant.domainesOuvrables.map(d => d.domaine)).toEqual(['DECLARER_CRISE', 'POINT']);
  });

  it('une structure à accès limité voit ce qui lui est fermé, sans formulaire', () => {
    ouvrirLaPage(matrice({ domaines_fermes: ['DECLARER_CRISE', 'PCS'] }));
    expect(composant.maStructureEstLimitee).toBeTrue();
    expect(composant.peutOuvrir).toBeFalse();
    expect(composant.estFerme(composant.donnees!.matrice[1])).toBeTrue();
    expect(composant.estFerme(composant.donnees!.matrice[0])).toBeFalse();
  });

  it("un point est exigé pour ouvrir un point, et un motif d'au moins dix caractères", () => {
    ouvrirLaPage(matrice({ peut_ouvrir_un_point: true }));
    composant.formulaire = { institution: 'e', domaine: 'POINT', point: '', motif: 'Restauration du centre', date_fin: '' };
    expect(composant.formulaireComplet).toBeFalse();
    composant.formulaire.point = 'p';
    expect(composant.formulaireComplet).toBeTrue();
    composant.formulaire.motif = 'court';
    expect(composant.formulaireComplet).toBeFalse();
  });
});
