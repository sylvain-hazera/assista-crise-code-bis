import { Status } from "./status.model";
import type { Polygon, MultiPolygon } from "geojson";

// Format GeoJSON retourné par GeoDjango (PointField)
export interface GeoPoint {
  type: 'Point';
  coordinates: [number, number];
}

export interface Crisis {
  id: string;
  name: string;
  type: string;
  type_display?: string;
  description?: string | null;
  status?:  Status;
  location: GeoPoint;
  latitude?: number;
  longitude?: number;
  radius?: number;
  zone?: string | null;          // WKT en écriture (ex: "POLYGON ((lng lat, ...))")
  zone_geojson?: Polygon | null; // GeoJSON natif en lecture, prêt pour l'affichage carte
  zone_departements?: string[];
  zone_communes?: string[];
  zone_secteurs?: string | null;                    // WKT MultiPolygon en écriture
  zone_secteurs_geojson?: MultiPolygon | null;       // union bufferisée des communes/départements ajoutés
  /** Communes concernées seulement sur une zone dessinée : leur contour entier n'entre pas
   * dans la zone composée. */
  zone_communes_partielles?: string[];
  /** Zones dessinées EN PLUS de la zone initiale, chacune par une institution. */
  zones_ajoutees?: ZoneAjoutee[];
  start_date: string;
  end_date: string | null;
  /** Crise déclarée par radio (03/12/2026) : à confirmer par la cellule, puis confirmée,
   * rejetée ou fondue dans une autre crise. Vide pour une crise ordinaire. */
  declaration_radio?: '' | 'A_CONFIRMER' | 'CONFIRMEE' | 'REJETEE' | 'FUSIONNEE';
  code_radio?: string | null;
  validator: string | null;
  author: string | null;
  author_nom?: string | null;
  commune?: string | null;
  /** « Gironde », « Toute la France »… ; vide pour une crise locale. */
  territoire?: string;
  has_photo: boolean;
  severity: string | null;
  is_open?: boolean;
  has_responsable_actif?: boolean;
  essai?: boolean;               // crise d'essai : ignorée par le monitoring
  /** Clôture proposée : la crise reste ouverte jusqu'à `fermeture_prevue_le` (sept jours après). */
  fermeture_proposee_le?: string | null;
  fermeture_prevue_le?: string | null;
}

export interface CrisisPayload {
  name: string;
  type: string;
  description?: string | null;
  status?: string;
  latitude?: number;
  longitude?: number;
  /** Crise départementale, régionale ou nationale : ses départements, à la place d'un lieu. */
  zone_departements?: string[];
  zone?: string | null;
  end_date?: string | null;
  validator?: string | null;
  author?: string | null;
}
/** Une zone dessinée en plus de la zone initiale d'une crise (voir ZoneAjouteeCrise). */
export interface ZoneAjoutee {
  id: string;
  nom: string;
  institution: string | null;
  institution_nom: string | null;
  geojson: Polygon;
  date_creation: string;
  /** Vrai pour l'institution qui l'a dessinée, l'auteur de la crise et l'administrateur. */
  peut_retirer: boolean;
}

/** Une forme d'aide qu'une institution peut proposer en renfort (catalogue du serveur). */
export interface AideRenfort {
  code: string;
  libelle: string;
  description: string;
}

/** Une crise en cours, vue par une institution qui peut y candidater. */
/** Le rôle de l'appelant sur une crise et ce qu'il permet (backend/core/role_crise.py). */
export interface DroitsCrise {
  role: 'GESTIONNAIRE' | 'ACTEUR' | 'EN_ATTENTE' | 'AUCUN';
  modifier: boolean;
  cloturer: boolean;
  /** Faux : d'autres collectivités gèrent encore la crise, on ne la termine que chez soi. */
  cloturer_pour_toutes?: boolean;
  autres_collectivites?: string[];
  terminee_chez_nous?: boolean;
  exporter: boolean;
  zone: boolean;
  demarrage: boolean;
  voir_acteurs: boolean;
  points: boolean;
  proposer_aide: boolean;
}

/** Une ligne du matériel qu'une association engage sur une crise. */
export interface MaterielEngage {
  designation: string;
  quantite: number | null;
  unite?: string;
  commentaire?: string;
}

export interface Territoire { code: string; nom: string; }

/** GET /api/crises/territoires/ : de quoi déclarer une crise au-delà d'une commune. */
export interface TerritoiresCrise {
  /** L'administrateur et les autorités départementales ou plus. */
  peut_declarer: boolean;
  departements: Territoire[];
  regions: (Territoire & { departements: string[] })[];
}

export interface CriseACandidater {
  id: string;
  name: string;
  type_display: string;
  commune: string | null;
  start_date: string;
  nb_communes: number;
  essai?: boolean;
  situation: {
    /** Déjà déclarée « impliquée » (son territoire est touché). */
    impliquee: boolean;
    /** Statut de sa proposition d'aide, s'il y en a une. */
    acteur: 'EN_ATTENTE' | 'VALIDEE' | 'REFUSEE' | null;
    /** Sa commune est dans la zone de la crise. */
    dans_la_zone: boolean;
    /** Dans le périmètre d'intervention de l'association ; hors de lui, seulement à titre
     * exceptionnel, avec un motif (16/12/2026). Absent = pas de périmètre. */
    dans_perimetre?: boolean;
    /** Ni chez elle, ni dans un département voisin (seulement avec `distance`). */
    loin?: boolean;
  };
}

export interface CandidaturesCrises {
  /** L'institution au nom de laquelle on candidate ; null si le compte n'en a pas.
   * `publique` : une collectivité (une association ne se dit pas « touchée », elle aide). */
  institution: { id: string; nom: string; publique?: boolean } | null;
  aides: AideRenfort[];
  crises: CriseACandidater[];
}

/** GET /api/crises/<id>/reste-en-cours/ : ce qui n'est pas fini au moment de clore. */
export interface ResteEnCours {
  dossiers_ouverts: number;
  equipes_engagees: number;
  personnes_en_centre: number;
}
