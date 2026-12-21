/** Territoire de l'instance (19/12/2026) : fuseau, indicatif, centre des cartes, radio, sources
 * couvertes, et communes que geo.api.gouv.fr ne sert pas (Nouvelle-Calédonie).
 *
 * Lu au démarrage (main.ts) depuis GET /api/territoire/ (backend/core/territoires.py). Illisible
 * ou absent : la France, comme avant. Fichier sans dépendance : il fait partie du bundle initial. */

export interface CommuneTerritoire {
  code: string;
  nom: string;
  codeDepartement: string;
  niveau?: string;
  nom_niveau?: string;
  aire_coutumiere?: string;
  latitude?: number;
  longitude?: number;
  codesPostaux?: string[];
  population?: number;
}

export interface Territoire {
  code: string;
  nom: string;
  fuseau: string;
  indicatif: string;
  chiffres_locaux: number;
  epsg: number;
  centre: [number, number];          // [lat, lon]
  zoom: number;
  emprise: [number, number, number, number];
  region_meshtastic: string;
  frequence_meshcore_mhz: number;
  region_meshcore: string;
  puissance_max_dbm: number;
  sources: string[] | null;          // null = toutes les sources nationales
  niveaux_intermediaires: Record<string, string>;
  libelle_niveau_intermediaire: string;
  liens: Record<string, string>;
}

export const FRANCE: Territoire = {
  code: 'FR', nom: 'France', fuseau: 'Europe/Paris', indicatif: '33', chiffres_locaux: 0,
  epsg: 2154, centre: [46.6, 2.4], zoom: 5, emprise: [-5.5, 41.0, 10.0, 51.5],
  region_meshtastic: 'EU_868', frequence_meshcore_mhz: 869.525, region_meshcore: 'fr',
  puissance_max_dbm: 27, sources: null, niveaux_intermediaires: {},
  libelle_niveau_intermediaire: 'Intercommunal', liens: {},
};

/** La Réunion (19/12/2026) : un département comme les autres pour le backend (mêmes sources
 * nationales, numéros en 0262/0692), mais un autre bout du monde pour l'affichage : centre et
 * zoom des cartes, fuseau. Seul territoire d'affichage défini ici, sans réponse du backend. */
export const REUNION: Territoire = {
  ...FRANCE, code: '974', nom: 'La Réunion', fuseau: 'Indian/Reunion', indicatif: '262',
  centre: [-21.13, 55.53], zoom: 9, emprise: [55.2, -21.4, 55.85, -20.85],
};

/** Nouvelle-Calédonie : connue même si /api/territoire/ ne répond pas, pour que la recherche de
 * communes et le centre des cartes d'une structure calédonienne marchent partout. */
const NC_NOM = 'Nouvelle-Calédonie';

/** Fuseau horaire du navigateur -> territoire proposé (aucune autorisation demandée, aucune
 * donnée envoyée : c'est le réglage de l'appareil). */
const FUSEAUX_TERRITOIRE: Record<string, string> = {
  'Pacific/Noumea': '988', 'Indian/Reunion': '974',
  // Tout l'outre-mer (19/12/2026).
  'Pacific/Tahiti': '987', 'Pacific/Marquesas': '987', 'Pacific/Gambier': '987', 'Pacific/Wallis': '986',
  'America/Miquelon': '975', 'America/St_Barthelemy': '977', 'America/Marigot': '978',
  'America/Guadeloupe': '971', 'America/Martinique': '972', 'America/Cayenne': '973', 'Indian/Mayotte': '976',
};

/** Les départements d'outre-mer : mêmes sources et mêmes numéros que la métropole, seul
 * l'affichage (centre des cartes, fuseau) diffère. */
const DROM = ['971', '972', '973', '974', '976'];

/** Longueur des numéros locaux courts, par indicatif (backend/core/telephone.py). */
export const NUMEROS_LOCAUX_COURTS: Record<string, number> = { '687': 6, '681': 6, '508': 6, '689': 8 };
/** Indicatif d'un numéro local court d'après le département ou la collectivité. */
const INDICATIF_PAR_TERRITOIRE: Record<string, string> = { '988': '687', '986': '681', '975': '508', '987': '689' };

/** L'indicatif d'un numéro local court pour ce code de commune ou de territoire, ou null. */
export function indicatifLocalDe(code: string | null | undefined): string | null {
  const c = (code ?? '').trim();
  return INDICATIF_PAR_TERRITOIRE[c.slice(0, 3)] ?? null;
}
const CLE_CHOIX = 'territoire-affiche';

let territoire: Territoire = FRANCE;
let territoires: Record<string, Territoire> = {};
let communesLocales: CommuneTerritoire[] = [];
/** Territoire affiché, s'il diffère de celui de l'instance (structure de l'utilisateur, choix). */
let actif: Territoire | null = null;
let actifParStructure = false;

export function definirTerritoire(donnees: any): void {
  if (!donnees || typeof donnees !== 'object' || !donnees.code) {
    return;
  }
  territoire = { ...FRANCE, ...donnees };
  territoires = donnees.territoires ?? {};
  communesLocales = Array.isArray(donnees.communes) ? donnees.communes : [];
  const choix = choixMemorise();
  actif = choix ? territoireParCode(choix) : null;
  // Utilisateur déjà connecté (session gardée) : sa structure décide dès le premier écran.
  try {
    const brut = localStorage.getItem('current_user');
    definirTerritoireUtilisateur(brut ? JSON.parse(brut)?.institution_departement_code : null);
  } catch { /* stockage illisible : on garde le choix */ }
}

function choixMemorise(): string | null {
  try { return localStorage.getItem(CLE_CHOIX); } catch { return null; }
}

/** Territoire connu par son code (« FR », « 974 », « 988 »), ou null. */
export function territoireParCode(code: string | null | undefined): Territoire | null {
  if (!code) { return null; }
  if (code === territoire.code) { return territoire; }
  if (code === 'FR') { return FRANCE; }
  return territoires[code] ?? (code === '974' ? REUNION : null);
}

/** Les territoires qu'on peut choisir d'afficher, la France d'abord, puis par nom. */
export function territoiresAffichables(): Territoire[] {
  const autres = [REUNION, ...Object.values(territoires)].sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
  const liste = [FRANCE, ...autres];
  if (!liste.some(t => t.code === territoire.code)) { liste.push(territoire); }
  return liste.filter((t, i) => liste.findIndex(u => u.code === t.code) === i);
}

/** Le territoire affiché : celui de la structure de l'utilisateur connecté, sinon le choix fait
 * sur cet appareil, sinon celui de l'instance. Sur le central, c'est ce qui fait qu'une mairie
 * calédonienne voit ses cartes centrées sur Nouméa et ses sources de veille à elle. */
export function territoireActif(): Territoire {
  return actif ?? territoire;
}

/** Le territoire suggéré par le fuseau horaire de l'appareil, s'il n'est pas déjà affiché et
 * qu'aucun choix n'a été fait ici. Null sinon (pas de question à poser). */
export function territoireSuggere(): Territoire | null {
  if (choixMemorise() || actifParStructure) { return null; }
  const propose = territoireDuPoint(positionMemorisee()) ?? territoireDuFuseau();
  return propose && propose.code !== territoireActif().code ? propose : null;
}

/** Le territoire dont l'emprise contient le point (position déjà accordée au site). */
export function territoireDuPoint(point: { latitude: number; longitude: number } | null): Territoire | null {
  if (!point || !Number.isFinite(point.latitude) || !Number.isFinite(point.longitude)) { return null; }
  return territoiresAffichables().find(t => {
    const [o, sud, e, n] = t.emprise;
    return point.longitude >= o && point.longitude <= e && point.latitude >= sud && point.latitude <= n;
  }) ?? null;
}

/** Le territoire du fuseau horaire de l'appareil (Pacific/Noumea, Indian/Reunion), ou null. */
export function territoireDuFuseau(): Territoire | null {
  let fuseau = '';
  try { fuseau = Intl.DateTimeFormat().resolvedOptions().timeZone ?? ''; } catch { /* vieux navigateur */ }
  return territoireParCode(FUSEAUX_TERRITOIRE[fuseau]);
}

/** Position déjà accordée et gardée par le site (GeolocationService) ; jamais demandée ici. */
function positionMemorisee(): { latitude: number; longitude: number } | null {
  try {
    const brut = localStorage.getItem('userLocation');
    return brut ? JSON.parse(brut) : null;
  } catch { return null; }
}

/** Choix fait par la personne (bandeau, pied de page) : mémorisé sur cet appareil. */
export function choisirTerritoire(code: string): void {
  const choisi = territoireParCode(code);
  try { localStorage.setItem(CLE_CHOIX, choisi?.code ?? 'FR'); } catch { /* navigation privée */ }
  if (!actifParStructure) { actif = choisi && choisi.code !== territoire.code ? choisi : null; }
}

/** Territoire de la structure de l'utilisateur connecté (son code département) : il l'emporte
 * sur le choix de l'appareil. Appelé à chaque chargement de l'utilisateur ; null à la
 * déconnexion. */
export function definirTerritoireUtilisateur(codeDepartement: string | null | undefined): void {
  const t = territoireParCode(codeDepartement);
  if (t) {
    actif = t.code === territoire.code ? null : t;
    actifParStructure = true;
  } else if (actifParStructure) {
    actifParStructure = false;
    const choix = choixMemorise();
    actif = choix ? territoireParCode(choix) : null;
  }
}

/** Remise à zéro (tests). */
export function reinitialiserTerritoire(): void {
  territoire = FRANCE;
  territoires = {};
  communesLocales = [];
  actif = null;
  actifParStructure = false;
}

export function territoireInstance(): Territoire {
  return territoire;
}

/** Vrai si le territoire affiché est la France métropolitaine (ou la Réunion, qui en partage
 * les sources et les numéros). */
export function estMetropole(): boolean {
  const code = territoireActif().code;
  return code === 'FR' || DROM.includes(code);
}

/** Territoire d'un code département (« 988 ») ; la France sinon. */
export function territoireDe(codeDepartement: string | null | undefined): Territoire {
  return (codeDepartement && territoires[codeDepartement]) || FRANCE;
}

/** Centre par défaut des cartes, en [lon, lat] (ordre MapLibre/GeoJSON). */
export function centreParDefaut(): [number, number] {
  const t = territoireActif();
  return [t.centre[1], t.centre[0]];
}

/** Centre par défaut des cartes, en [lat, lon] (ordre Leaflet). */
export function centreParDefautLatLon(): [number, number] {
  const t = territoireActif();
  return [t.centre[0], t.centre[1]];
}

export function zoomParDefaut(): number {
  return territoireActif().zoom;
}

/** Vrai si la source nationale (« vigicrues », « georisques »…) couvre le territoire. */
export function sourceCouverte(nom: string): boolean {
  const t = territoireActif();
  return t.sources === null || t.sources.includes(nom);
}

/** Départements que geo.api.gouv.fr ne connaît pas, sous la forme { code, nom }. */
export function departementsLocaux(): { code: string; nom: string }[] {
  const codes = new Set(communesLocales.map(c => c.codeDepartement));
  for (const code of COLLECTIVITES) { codes.add(code); }
  return [...codes].map(code => ({ code, nom: territoires[code]?.nom ?? NOMS_COLLECTIVITES[code] ?? code }));
}

/** Les collectivités d'outre-mer, absentes de la liste des départements de geo.api.gouv.fr
 * (qui sert pourtant leurs communes). Connues même sans réponse de /api/territoire/. */
const COLLECTIVITES = ['975', '977', '978', '986', '987', '988'];
const NOMS_COLLECTIVITES: Record<string, string> = {
  '975': 'Saint-Pierre-et-Miquelon', '977': 'Saint-Barthélemy', '978': 'Saint-Martin',
  '986': 'Wallis-et-Futuna', '987': 'Polynésie française', '988': NC_NOM,
};

/** Vrai si ce département est servi localement (jamais par geo.api.gouv.fr). */
export function estDepartementLocal(code: string | null | undefined): boolean {
  return !!code && COLLECTIVITES.includes(code);
}

/** Vrai pour un département ou une collectivité d'outre-mer (21/12/2026) : les départements
 * 971 à 976 comme les collectivités servies localement. */
export function estOutreMer(code: string | null | undefined): boolean {
  return estDepartementLocal(code) || ['971', '972', '973', '974', '976'].includes(code ?? '');
}

/** Vrai pour un code commune INSEE d'une collectivité d'outre-mer (975xx, 977xx, 978xx,
 * 986xx à 988xx) : ni Géorisques ni les sources nationales ne les couvrent. */
export function estCodeLocal(code: string | null | undefined): boolean {
  return !!code && /^(975|977|978|98[678])[0-9]{2}$/.test(code.trim());
}

export function communesDuDepartement(code: string): CommuneTerritoire[] {
  return communesLocales.filter(c => c.codeDepartement === code);
}

function sansAccents(s: string): string {
  return s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

/** Communes locales correspondant à une saisie : nom (sans accents), début de code INSEE
 * (988xx) ou de code postal (98800 Nouméa, 98870 Bourail). Repli quand geo.api.gouv.fr ne
 * répond pas : c'est lui qui sert normalement ces communes. */
export function rechercherCommunesLocales(saisie: string): CommuneTerritoire[] {
  const q = sansAccents((saisie ?? '').trim());
  if (!q) { return []; }
  if (/^\d+$/.test(q)) {
    return q.startsWith('98')
      ? communesLocales.filter(c => c.code.startsWith(q) || (c.codesPostaux ?? []).some(cp => cp.startsWith(q)))
      : [];
  }
  return communesLocales.filter(c => sansAccents(c.nom).includes(q));
}

/** Département d'un code commune : « 98818 » -> « 988 », « 97411 » -> « 974 », « 33063 » -> « 33 ». */
export function departementDeCommune(code: string | null | undefined): string {
  const c = (code ?? '').trim().toUpperCase();
  if (c.length < 2) { return ''; }
  return c.startsWith('97') || c.startsWith('98') ? c.slice(0, 3) : c.slice(0, 2);
}

/** Exemple de numéro affiché dans les champs de saisie. */
export function exempleTelephone(): string {
  const exemples: Record<string, string> = { '687': '79 12 34', '681': '72 12 34', '508': '41 12 34', '689': '87 12 34 56' };
  return exemples[territoireActif().indicatif] ?? '06 12 34 56 78';
}
