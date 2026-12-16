import { TestBed } from '@angular/core/testing';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { DispositifsComponent } from './dispositifs.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { ModeleVehicule } from '../../services/dispositif.service';

/**
 * Dispositifs, véhicules et prévision (16/12/2026) : l'écran envoie la composition d'un bloc,
 * calcule l'effectif comme le serveur (postes × n, équipage compris), et demande la prévision
 * sur une période ou une manifestation.
 */
describe('DispositifsComponent', () => {
  let composant: DispositifsComponent;
  let http: HttpTestingController;

  const vpsp: ModeleVehicule = {
    id: 'mv1', institution: 'a1', nom: 'VPSP', places: 5, caracteristiques: [], description: '', actif: true,
    vehicules: 1, equipage_detail: [
      { role: 'Conducteur', nombre: 1, qualifications: [{ id: 'q-permis', nom: 'Permis de conduire B' }] },
      { role: 'Équipier', nombre: 2, qualifications: [] },
    ],
  };

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [...fournisseursDeTest(), provideHttpClientTesting()],
      imports: [DispositifsComponent],
    });
    composant = TestBed.createComponent(DispositifsComponent).componentInstance;
    http = TestBed.inject(HttpTestingController);
    composant.institution = { id: 'a1', nom: 'Secours', peut_gerer: true };
    composant.modelesVehicule = [vpsp];
  });

  afterEach(() => http.match(() => true));

  it('l\'effectif compte les postes répétés et l\'équipage des véhicules', () => {
    composant.nouveauDispositif();
    const b = composant.brouillon!;
    b.postes[0] = { nom: 'Binôme', multiplicateur: 3, type_point: null, vehicules: [],
                    besoins: [{ role: 'Secouriste', nombre: 2, qualifications: [] }] };
    b.postes.push({ nom: 'Évacuation', multiplicateur: 1, type_point: null,
                    besoins: [{ role: 'Chef', nombre: 1, qualifications: [] }], vehicules: [{ modele: 'mv1', nombre: 1 }] });
    expect(composant.effectifBrouillon).toBe(3 * 2 + 1 + 3);
  });

  it('enregistre la composition d\'un bloc, titres par identifiant', () => {
    composant.nouveauDispositif();
    const b = composant.brouillon!;
    b.nom = 'Poste de secours';
    b.h24 = false;
    b.heure_ouverture = '14:00';
    b.heure_fermeture = '23:00';
    b.postes[0].nom = 'Binôme';
    b.postes[0].multiplicateur = 2;
    b.postes[0].besoins[0].role = 'Chef de binôme';
    composant.titres = [{ id: 'q-pse2', nom: 'PSE2 — Premiers secours en équipe niveau 2' }];
    composant.ajouterTitre(b.postes[0].besoins[0], 'q-pse2');
    composant.ajouterTitre(b.postes[0].besoins[0], 'q-pse2');   // pas de doublon
    composant.enregistrerDispositif();
    const requete = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/modeles-dispositif/'));
    expect(requete.request.body.heure_ouverture).toBe('14:00');
    expect(requete.request.body.postes).toEqual([{
      nom: 'Binôme', multiplicateur: 2, type_point: null, vehicules: [],
      besoins: [{ role: 'Chef de binôme', nombre: 1, qualifications: ['q-pse2'] }],
    }]);
  });

  it('la prévision part sur une manifestation ou sur une période avec une autre plage', () => {
    composant.dispositifPrevu = 'd1';
    composant.modePeriode = 'manifestation';
    composant.manifestationChoisie = 'manif1';
    composant.prevoir();
    let requete = http.expectOne(r => r.url.endsWith('/modeles-dispositif/d1/prevision/'));
    expect(requete.request.params.get('manifestation')).toBe('manif1');
    expect(requete.request.params.has('debut')).toBeFalse();

    composant.modePeriode = 'dates';
    composant.debut = '2026-12-20';
    composant.fin = '2026-12-21';
    composant.plageAutre = true;
    composant.heureOuverture = '20:00';
    composant.heureFermeture = '02:00';
    composant.prevoir();
    requete = http.expectOne(r => r.url.endsWith('/modeles-dispositif/d1/prevision/'));
    expect(requete.request.params.get('h24')).toBe('false');
    expect(requete.request.params.get('heure_fermeture')).toBe('02:00');
  });

  it('résume l\'équipage d\'un modèle de véhicule', () => {
    expect(composant.equipageResume(vpsp)).toBe('Conducteur ×1 (Permis de conduire B), Équipier ×2');
  });
});
