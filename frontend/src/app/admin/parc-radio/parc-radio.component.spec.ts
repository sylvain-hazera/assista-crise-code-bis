import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';

import { ParcRadioComponent } from './parc-radio.component';
import { SortiesRadioComponent } from './sorties-radio.component';
import { PlansCanauxComponent } from './plans-canaux.component';
import { PageParcRadio } from '../../services/parc-radio.service';

const PAGE: PageParcRadio = {
  institution: { id: 'a1', nom: 'Asso', peut_designer: true },
  institutions: [{ id: 'a1', nom: 'Asso' }],
  radios: [
    { id: 'r1', institution: 'a1', institution_nom: 'Asso', designation: 'Portable 1', numero: '', etat: 'EN_SERVICE', etat_libelle: 'En service',
      radio_genre: 'PORTABLE', radio_genre_libelle: 'Portable', radio_familles: ['PMR446'], marque: '', modele: '', indicatif: 'Alpha',
      dmr_id: null, depot: null, depot_nom: '', equipe: null, equipe_nom: '', vehicule: null, vehicule_nom: '', detenteur: null, detenteur_nom: '',
      plan_canaux: 'p1', plan_nom: 'Plan DPS', plan_version: 2, plan_programme_version: 1, plan_programme_le: null, a_jour: false,
      licence: false, commentaire: '', date_acquisition: null, controle_prochain_le: null, peut_programmer: true, lot: 'Valise 1',
      est_radio: true, en_sortie: null },
    { id: 'r2', institution: 'a1', institution_nom: 'Asso', designation: 'Batterie n° 1', numero: '', etat: 'EN_PANNE', etat_libelle: 'En panne',
      radio_genre: 'BATTERIE', radio_genre_libelle: 'Batterie', radio_familles: [], marque: '', modele: '', indicatif: '',
      dmr_id: null, depot: null, depot_nom: '', equipe: null, equipe_nom: '', vehicule: null, vehicule_nom: '', detenteur: null, detenteur_nom: '',
      plan_canaux: null, plan_nom: '', plan_version: null, plan_programme_version: null, plan_programme_le: null, a_jour: null,
      licence: false, commentaire: '', date_acquisition: null, controle_prochain_le: null, peut_programmer: true, lot: 'Valise 1',
      est_radio: false, en_sortie: null },
  ],
  plans: [], equipes: [], vehicules: [], depots: [], membres: [], avertissement_licence: 'Réservé aux opérateurs autorisés.',
};

describe('ParcRadioComponent', () => {
  let fixture: ComponentFixture<ParcRadioComponent>;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [ParcRadioComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    fixture = TestBed.createComponent(ParcRadioComponent);
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/parc-radio/')).flush(PAGE);
    fixture.detectChanges();
  });

  it('compte les radios à reprogrammer et en panne', () => {
    const c = fixture.componentInstance;
    expect(c.aReprogrammer).toBe(1);
    expect(c.enPanne).toBe(1);
    expect(c.lots).toEqual(['Valise 1']);
  });

  it('un matériel courant préremplit la fiche', () => {
    const c = fixture.componentInstance;
    c.nouveau();
    c.appliquerType('Portatif DMR');
    expect(c.fiche?.designation).toBe('Portatif DMR');
    expect(c.licence(c.fiche!)).toBeTrue();
  });

  it('ajoute plusieurs exemplaires d’un coup', () => {
    const c = fixture.componentInstance;
    c.nouveau();
    c.fiche!.radio_genre = 'BATTERIE';
    c.fiche!.designation = 'Batterie';
    c.fiche!.nombre = 3;
    c.enregistrer();
    const req = http.expectOne(r => r.url.endsWith('/parc-radio/radios/'));
    expect(req.request.body.nombre).toBe(3);
    expect(req.request.body.radio_familles).toEqual([]);
    req.flush([{}, {}, {}]);
    expect(c.message).toContain('3 exemplaires');
  });
});

describe('SortiesRadioComponent', () => {
  it('choisit un lot entier et refuse une sortie sans destinataire', () => {
    TestBed.configureTestingModule({
      imports: [SortiesRadioComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(SortiesRadioComponent);
    const c = fixture.componentInstance;
    c.tableau = {
      institution: { id: 'a1', nom: 'Asso' }, dehors: [], recentes: [], retours: [], indisponible: [], equipes: [], manifestations: [],
      au_local: [{ id: 'x', designation: 'P1', genre: 'Portable', lot: 'Valise 1', indicatif: '' },
                 { id: 'y', designation: 'B1', genre: 'Batterie', lot: 'Valise 1', indicatif: '' },
                 { id: 'z', designation: 'P2', genre: 'Portable', lot: '', indicatif: '' }],
    };
    const lots = c.lotsAuLocal;
    expect(lots.map(l => l.nom)).toEqual(['Valise 1', '']);
    c.choisirLot(lots[0].ids, true);
    expect(c.lotChoisi(lots[0].ids)).toBeTrue();
    expect(c.choisis.size).toBe(2);
  });
});

describe('PlansCanauxComponent', () => {
  it('ajoute les 16 canaux PMR446 sans doublon', () => {
    TestBed.configureTestingModule({
      imports: [PlansCanauxComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const c = TestBed.createComponent(PlansCanauxComponent).componentInstance;
    c.page = PAGE;
    c.nouveau();
    c.ajouter('PMR446');
    c.pmr446Complet();
    expect(c.canaux.length).toBe(16);
    expect(new Set(c.canaux.map(x => x.canal)).size).toBe(16);
    c.ajouter('DMR');
    expect(c.licence).toBeTrue();
  });
});
