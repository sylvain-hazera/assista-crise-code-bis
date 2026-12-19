import {
  centreParDefaut, choisirTerritoire, definirTerritoire, definirTerritoireUtilisateur, departementDeCommune,
  estCodeLocal, estMetropole, rechercherCommunesLocales, reinitialiserTerritoire, sourceCouverte, territoireActif,
  territoireDe, territoireDuPoint, territoireSuggere, territoiresAffichables, zoomParDefaut,
} from './territoire';

const REPONSE_NC = {
  code: '988', nom: 'Nouvelle-Calédonie', fuseau: 'Pacific/Noumea', indicatif: '687', chiffres_locaux: 6,
  epsg: 3163, centre: [-21.3, 165.6], zoom: 7, emprise: [163.5, -22.9, 168.2, -19.4],
  region_meshtastic: 'ANZ', frequence_meshcore_mhz: 915.8, region_meshcore: 'nc', puissance_max_dbm: 30,
  sources: ['orages', 'seismes'], niveaux_intermediaires: { 'NC-PS': 'Province Sud' },
  libelle_niveau_intermediaire: 'Provincial', liens: { meteo: 'https://www.meteo.nc' },
  territoires: { '988': {
    code: '988', nom: 'Nouvelle-Calédonie', emprise: [163.5, -22.9, 168.2, -19.4], centre: [-21.3, 165.6], zoom: 7,
    chiffres_locaux: 6, sources: ['orages', 'seismes'],
  } },
  communes: [
    { code: '98818', nom: 'Nouméa', codeDepartement: '988', niveau: 'NC-PS', latitude: -22.276, longitude: 166.458,
      codesPostaux: ['98800'] },
    { code: '98817', nom: 'Le Mont-Dore', codeDepartement: '988', niveau: 'NC-PS', latitude: -22.263, longitude: 166.567 },
    { code: '98814', nom: 'Lifou', codeDepartement: '988', niveau: 'NC-PIL', latitude: -20.918, longitude: 167.262 },
  ],
};

/** Le central : la France, qui connaît la Nouvelle-Calédonie. */
const CENTRAL = { code: 'FR', nom: 'France', territoires: REPONSE_NC.territoires, communes: REPONSE_NC.communes };

describe('territoire (19/12/2026)', () => {
  afterEach(() => {
    reinitialiserTerritoire();
    localStorage.removeItem('territoire-affiche');
    localStorage.removeItem('userLocation');
    localStorage.removeItem('current_user');
  });

  it('reste la France sans réponse du serveur', () => {
    definirTerritoire({});
    expect(estMetropole()).toBeTrue();
    expect(centreParDefaut()).toEqual([2.4, 46.6]);
    expect(zoomParDefaut()).toBe(5);
    expect(sourceCouverte('vigicrues')).toBeTrue();
  });

  it('prend le centre, le zoom et les sources de la Nouvelle-Calédonie', () => {
    definirTerritoire(REPONSE_NC);
    expect(estMetropole()).toBeFalse();
    expect(centreParDefaut()).toEqual([165.6, -21.3]);
    expect(zoomParDefaut()).toBe(7);
    expect(sourceCouverte('vigicrues')).toBeFalse();
    expect(sourceCouverte('orages')).toBeTrue();
    expect(territoireDe('988').nom).toBe('Nouvelle-Calédonie');
  });

  it('cherche les communes calédoniennes par nom sans accents et par code', () => {
    definirTerritoire(REPONSE_NC);
    expect(rechercherCommunesLocales('noumea').map(c => c.code)).toEqual(['98818']);
    expect(rechercherCommunesLocales('98817').map(c => c.nom)).toEqual(['Le Mont-Dore']);
    expect(rechercherCommunesLocales('33063')).toEqual([]);
  });

  it('cherche aussi par code postal calédonien', () => {
    definirTerritoire(REPONSE_NC);
    expect(rechercherCommunesLocales('98800').map(c => c.code)).toEqual(['98818']);
  });

  it('sur le central, prend le territoire de la structure de l\'utilisateur connecté', () => {
    definirTerritoire(CENTRAL);
    expect(estMetropole()).toBeTrue();
    definirTerritoireUtilisateur('988');
    expect(territoireActif().code).toBe('988');
    expect(estMetropole()).toBeFalse();
    expect(centreParDefaut()).toEqual([165.6, -21.3]);
    expect(sourceCouverte('vigicrues')).toBeFalse();
    definirTerritoireUtilisateur(null);
    expect(territoireActif().code).toBe('FR');
  });

  it('mémorise le choix fait sur l\'appareil et ne repose plus la question', () => {
    definirTerritoire(CENTRAL);
    localStorage.setItem('userLocation', JSON.stringify({ latitude: -22.27, longitude: 166.45 }));
    expect(territoireSuggere()?.code).toBe('988');
    choisirTerritoire('988');
    expect(territoireActif().code).toBe('988');
    expect(territoireSuggere()).toBeNull();
  });

  it('reconnaît le territoire d\'une position : Nouméa, Saint-Denis de La Réunion, Bordeaux', () => {
    definirTerritoire(CENTRAL);
    expect(territoireDuPoint({ latitude: -22.27, longitude: 166.45 })?.code).toBe('988');
    expect(territoireDuPoint({ latitude: -20.88, longitude: 55.45 })?.code).toBe('974');
    expect(territoireDuPoint({ latitude: 44.84, longitude: -0.58 })?.code).toBe('FR');
    expect(territoiresAffichables().map(t => t.code)).toEqual(['FR', '974', '988']);
  });

  it('déduit le département d\'un code commune', () => {
    expect(departementDeCommune('98818')).toBe('988');
    expect(departementDeCommune('97411')).toBe('974');
    expect(departementDeCommune('2A004')).toBe('2A');
    expect(departementDeCommune('33063')).toBe('33');
    expect(estCodeLocal('98818')).toBeTrue();
    expect(estCodeLocal('97411')).toBeFalse();
    expect(estCodeLocal('98735')).toBeTrue();   // Papeete
    expect(estCodeLocal('97502')).toBeTrue();   // Saint-Pierre
  });
});
