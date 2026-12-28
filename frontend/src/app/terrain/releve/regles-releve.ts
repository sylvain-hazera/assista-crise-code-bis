import { PluieAuPoint } from '../../shared/models/veille.model';
import { FraisAssociation, LigneReleve } from '../../pages/mon-releve/mon-releve.component';

/**
 * Les règles du relevé côté terrain (28/11/2026), les mêmes que l'application Android
 * (mobile/shared/domaine/…/ReleveKm.kt) : qu'on lise une ligne sur l'iPhone ou sur Android, elle
 * dit la même chose et propose les mêmes gestes.
 */

export type EtatLigne = 'EN_COURS' | 'EN_ATTENTE' | 'A_REVOIR' | 'VALIDEE';

export const LIBELLE_ETAT: Record<EtatLigne, string> = {
  EN_COURS: 'en cours', EN_ATTENTE: 'en attente de validation', A_REVOIR: 'à revoir', VALIDEE: 'validée',
};

export function etatLigne(l: LigneReleve): EtatLigne {
  if (!l.rentre_le) return 'EN_COURS';
  if (l.validee) return 'VALIDEE';
  if (l.remarque_chef) return 'A_REVOIR';
  return 'EN_ATTENTE';
}

/** Une ligne validée ne se modifie plus, et une sortie pas terminée n'a pas encore de justificatif. */
export const accepteJustificatif = (l: LigneReleve): boolean => !l.validee && !!l.rentre_le;

/** Se corrige tant qu'elle n'est pas validée (le retour oublié compris). */
export const corrigeable = (l: LigneReleve): boolean => !l.validee;

/** Se retire seulement si on l'a ajoutée à la main : une déclaration du moment se corrige. */
export const retirable = (l: LigneReleve): boolean => !l.validee && l.saisie_manuelle;

/** On peut (re)demander le reçu fiscal tant que rien n'a été accepté. */
export function renonciationPossible(a: FraisAssociation): boolean {
  const montant = Number(String(a.montant ?? '0').replace(',', '.')) || 0;
  return a.recus_fiscaux && montant > 0 && (!a.abandon || a.abandon.statut === 'REFUSE' || a.abandon.statut === 'DEMANDE');
}

export const recuDisponible = (a: FraisAssociation): boolean => a.abandon?.statut === 'RECU_EMIS';

export type Periode = 'TRENTE_JOURS' | 'CE_MOIS' | 'MOIS_DERNIER' | 'CETTE_ANNEE';

export const PERIODES: { code: Periode; libelle: string }[] = [
  { code: 'TRENTE_JOURS', libelle: '30 derniers jours' }, { code: 'CE_MOIS', libelle: 'Ce mois-ci' },
  { code: 'MOIS_DERNIER', libelle: 'Le mois dernier' }, { code: 'CETTE_ANNEE', libelle: 'Cette année' },
];

const jour = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** Les bornes (`AAAA-MM-JJ`, jour local) d'une période, comme les puces de l'application. */
export function bornes(p: Periode, aujourdhui = new Date()): { du: string; au: string } {
  const a = new Date(aujourdhui.getFullYear(), aujourdhui.getMonth(), aujourdhui.getDate());
  switch (p) {
    case 'CE_MOIS': return { du: jour(new Date(a.getFullYear(), a.getMonth(), 1)), au: jour(a) };
    case 'MOIS_DERNIER': return { du: jour(new Date(a.getFullYear(), a.getMonth() - 1, 1)), au: jour(new Date(a.getFullYear(), a.getMonth(), 0)) };
    case 'CETTE_ANNEE': return { du: jour(new Date(a.getFullYear(), 0, 1)), au: jour(a) };
    default: return { du: jour(new Date(a.getFullYear(), a.getMonth(), a.getDate() - 30)), au: jour(a) };
  }
}

/** « 12 » ou « 12,5 » : comme l'application, sans décimale inutile. */
export function nombre(x: number | string | null | undefined): string {
  const n = Number(x ?? 0) || 0;
  return Number.isInteger(n) ? String(n) : n.toLocaleString('fr-FR', { maximumFractionDigits: 1 });
}

/** ISO du serveur → valeur d'un champ `datetime-local`, à l'heure du téléphone. */
export function enLocal(instant: string | null | undefined): string {
  if (!instant) return '';
  const d = new Date(instant);
  if (Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

// ── Veille du territoire ───────────────────────────────────────────────────────────────────

export interface EvenementVeille { niveau: 'INFO' | 'ALERTE' | 'EXCEPTIONNEL'; titre: string; detail?: string }
export interface RubriqueVeille { code: string; libelle: string; etat?: 'ok' | 'perimee' | 'indisponible'; evenements: EvenementVeille[] }
export interface ZoneVeille { nature: 'crise' | 'manifestation'; id: string; nom: string; communes: number; rubriques: RubriqueVeille[] }
export interface StationVeille {
  distance_km: number; adresse: string; ville: string; latitude: number | null; longitude: number | null;
  carburants_disponibles: string[]; ruptures_temporaires: string[]; automate_24_24: boolean;
}
export interface VeilleTerrain {
  genere_le?: string;
  zones: ZoneVeille[];
  stations?: { autour_de: string | null; resultats: StationVeille[] };
  /** Pluie de l'heure qui vient à la position envoyée, sinon au centre de la première zone. */
  precipitations?: (PluieAuPoint & { autour_de: string | null }) | null;
}

export const important = (e: EvenementVeille): boolean => e.niveau === 'ALERTE' || e.niveau === 'EXCEPTIONNEL';

const libelleCourt = (r: RubriqueVeille) => r.libelle.split(',')[0].split(' et ')[0];

/** Une ligne pour Mes missions, la même que sur Android. */
export function resumeVeille(v: VeilleTerrain): string {
  if (!v.zones.length) return 'Veille : aucune crise ni manifestation en cours';
  const alertes = v.zones.reduce((n, z) => n + z.rubriques.reduce((m, r) => m + r.evenements.filter(important).length, 0), 0);
  if (!alertes) return "Veille : rien d'important à signaler";
  const ou = [...new Set(v.zones.flatMap(z => z.rubriques.filter(r => r.evenements.some(important)).map(libelleCourt)))];
  return `Veille : ${alertes} alerte${alertes > 1 ? 's' : ''} (${ou.join(', ')})`;
}

export function alertesVeille(v: VeilleTerrain): number {
  return v.zones.reduce((n, z) => n + z.rubriques.reduce((m, r) => m + r.evenements.filter(important).length, 0), 0);
}

/** Ce qu'on écrit quand une rubrique est vide : jamais un « rien » qui viendrait d'une source tue. */
export function texteSiVide(r: RubriqueVeille): string {
  if (r.etat === 'perimee') return 'Pas de donnée récente : la source ne répond plus.';
  if (r.etat === 'indisponible') return 'Indisponible pour le moment.';
  return 'Rien à signaler.';
}

/** « 1,2 km · 12 route de Lyon, Firminy ». */
export function titreStation(s: StationVeille): string {
  const ou = [s.adresse, s.ville].filter(x => x?.trim()).join(', ');
  return `${String(s.distance_km).replace('.', ',')} km${ou ? ' · ' + ou : ''}`;
}

/** « Gazole, SP95 · manque : E10 · automate 24/24 », ou « plus rien à délivrer ». */
export function etatStation(s: StationVeille): string {
  const c = s.carburants_disponibles ?? [], r = s.ruptures_temporaires ?? [];
  return [
    c.length ? c.join(', ') : (r.length ? 'plus rien à délivrer' : 'carburants inconnus'),
    r.length ? 'manque : ' + r.join(', ') : null,
    s.automate_24_24 ? 'automate 24/24' : null,
  ].filter(Boolean).join(' · ');
}
