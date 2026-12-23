import { EMPTY, Observable, from, of } from 'rxjs';
import { catchError, concatMap, map, reduce, tap, timeout, toArray } from 'rxjs/operators';

import { reduirePhoto } from '../../services/formulaire-terrain.service';
import { identifiantUnique } from './identifiant';

/**
 * Ce que partagent les formulaires ouverts au public (demande d'aide, offre, signalement, « je
 * suis en sécurité », personne recherchée) et les pages ouvertes par un lien personnel : ne pas
 * envoyer deux fois, dire ce qui s'est réellement passé quand un envoi échoue, et ne pas refuser
 * une photo parce que le téléphone la prend trop lourde.
 */

/** Un identifiant tiré sur l'appareil, à joindre à l'envoi (`identifiant_client`) : le même
 * part à chaque nouvel essai, pour que le serveur reconnaisse une fiche déjà reçue. */
export function identifiantClient(): string {
  return identifiantUnique();
}

/** Une fiche à créer : son identifiant d'appareil et l'appel qui la crée. */
export interface Creation<T> { identifiant: string; creer: Observable<T>; }

/**
 * Crée les fiches l'une après l'autre et s'arrête à la première qui échoue. Celles qui sont
 * passées sont notées dans `dejaRecues` : au nouvel essai, seules les autres repartent. Lancées
 * toutes ensemble, un seul refus faisait afficher une erreur alors que les autres fiches étaient
 * créées, et le nouvel essai les créait une seconde fois.
 *
 * Rend toutes les fiches, dans l'ordre demandé, quand la dernière est passée ; rien si la liste
 * est vide.
 */
export function envoyerUnParUn<T>(creations: Creation<T>[], dejaRecues: Map<string, T>): Observable<T[]> {
  if (creations.length === 0) return EMPTY;
  return from(creations).pipe(
    concatMap(c => dejaRecues.has(c.identifiant)
      ? of(dejaRecues.get(c.identifiant) as T)
      : c.creer.pipe(tap(recue => dejaRecues.set(c.identifiant, recue)))),
    toArray(),
  );
}

/**
 * Envoie les pièces jointes l'une après l'autre, sans s'arrêter sur un échec, et rend le nombre
 * de celles qui ne sont pas parties : la fiche est déjà créée, l'écran de confirmation doit
 * seulement pouvoir dire ce qui manque. Un envoi resté sans réponse est compté comme manqué
 * après `delaiMaxMs`, pour ne pas retenir la personne indéfiniment.
 */
export function joindreUnParUn(envois: Observable<unknown>[], delaiMaxMs = 90_000): Observable<number> {
  return from(envois).pipe(
    concatMap(envoi => envoi.pipe(timeout(delaiMaxMs), toArray(), map(() => 0), catchError(() => of(1)))),
    reduce((manquees, une) => manquees + une, 0),
  );
}

const DANGER = 'En cas de danger immédiat, appelez le 112.';

/**
 * La phrase à afficher quand l'échec ne vient pas de ce que la personne a saisi : pas de réseau,
 * trop d'envois, serveur indisponible. `null` pour un refus motivé par le serveur (400, 401,
 * 403 avec son explication, 404…) : l'écran garde alors son propre message.
 *
 * `urgence` ajoute le rappel du 112 : à réserver aux formulaires de détresse.
 */
export function messageEchecEnvoi(erreur: unknown, urgence = true): string | null {
  const statut = (erreur as { status?: number } | null)?.status;
  const corps = (erreur as { error?: unknown } | null)?.error;
  const fin = urgence ? ' ' + DANGER : '';
  if (statut === 0 || statut === 408) {
    return 'Pas de réseau, ou réseau trop faible : l\'envoi n\'a pas abouti. Votre saisie est conservée tant que '
      + 'cette page reste ouverte (ne la rechargez pas) ; réessayez dès que le réseau revient.' + fin;
  }
  if (statut === 429) {
    return 'Trop d\'envois en peu de temps depuis cette connexion. Votre saisie est conservée : '
      + 'patientez une minute, puis réessayez.' + fin;
  }
  if (statut === 413) {
    return 'Les photos jointes sont trop lourdes pour être envoyées. Retirez-en une ou choisissez-en '
      + 'de plus légères, puis réessayez. Votre saisie est conservée.';
  }
  if (statut === 403 && typeof corps === 'string') {
    // Refus sans explication lisible (protection du site) : inutile d'afficher une page d'erreur brute.
    return 'Cet envoi a été bloqué par la protection du site. Votre saisie est conservée : réessayez '
      + 'dans une minute ; si cela se reproduit, contactez votre mairie.' + fin;
  }
  if (typeof statut === 'number' && statut >= 500) {
    return (statut === 500
      ? 'Le serveur a rencontré une erreur.'
      : 'Le service est momentanément indisponible (redémarrage ou surcharge).')
      + ' Votre saisie est conservée : réessayez dans une minute ; si cela dure, contactez votre mairie.' + fin;
  }
  return null;
}

/** Vrai si le serveur a répondu que le lien personnel n'existe pas ou plus (404, 410, ou un
 * autre refus qu'il motive). Une coupure de réseau, une surcharge (429), un serveur en
 * redémarrage (5xx), une session du navigateur expirée (401) ou un blocage sans explication ne
 * disent rien du lien : l'afficher « invalide » faisait renoncer des personnes dont le lien
 * était bon. */
export function lienInvalide(erreur: unknown): boolean {
  const statut = (erreur as { status?: number } | null)?.status;
  const corps = (erreur as { error?: unknown } | null)?.error;
  if (statut === 404 || statut === 410) return true;
  if (typeof statut !== 'number' || statut < 400 || statut >= 500) return false;
  if (statut === 401 || statut === 408 || statut === 429) return false;
  return typeof corps === 'object' && corps !== null;
}

/** La phrase à afficher quand une page à lien personnel n'a pas pu être lue pour une autre
 * raison que le lien lui-même. */
export const SERVEUR_INJOIGNABLE = 'Impossible de joindre le serveur pour le moment. Votre lien n\'est pas en cause : '
  + 'vérifiez votre réseau, puis réessayez.';

/** Au-delà, une photo JPEG ou PNG est réduite avant l'envoi (grand côté ramené à 2 048 px). */
export const POIDS_A_REDUIRE = 1.5 * 1024 * 1024;

/**
 * Rend la photo telle quelle si elle est légère, sinon une copie JPEG réduite. Un téléphone
 * récent produit couramment des photos de 5 à 12 Mo : elles étaient refusées, ou mettaient
 * plusieurs minutes à partir sur un réseau faible. Si la réduction échoue (image illisible pour
 * le navigateur), l'original est rendu : à l'appelant de juger s'il reste envoyable.
 */
export async function allegerPhoto(
  fichier: File, seuil = POIDS_A_REDUIRE,
  reduire: (f: Blob, grandCote?: number, qualite?: number) => Promise<string> = reduirePhoto,
): Promise<File> {
  if (fichier.size <= seuil || !['image/jpeg', 'image/jpg', 'image/png'].includes(fichier.type)) return fichier;
  try {
    const binaire = atob(await reduire(fichier, 2048, 0.85));
    const octets = new Uint8Array(binaire.length);
    for (let i = 0; i < binaire.length; i++) octets[i] = binaire.charCodeAt(i);
    if (octets.length === 0 || octets.length >= fichier.size) return fichier;
    const nom = fichier.name.replace(/\.[^.]*$/, '') + '.jpg';
    return new File([octets], nom, { type: 'image/jpeg', lastModified: fichier.lastModified });
  } catch {
    return fichier;
  }
}
