/**
 * Les puces NFC des véhicules (16/12/2026) : la même adresse que l'étiquette QR
 * (`/terrain/vehicule/<id>`), écrite sur une puce collée dans la cabine.
 *
 * - **Écrire et lire dans le navigateur** : Web NFC n'existe que dans Chrome sur Android. Ailleurs,
 *   les boutons ne s'affichent pas.
 * - **Sans rien ouvrir** : l'iPhone lit seul une puce qui porte une adresse et propose de
 *   l'ouvrir ; Android la passe à l'application Assista-Crise, qui reconnaît l'adresse.
 */

interface MessageNdef { records: { recordType: string; data?: DataView }[] }
interface LecteurNdef {
  scan(options?: { signal?: AbortSignal }): Promise<void>;
  write(message: { records: { recordType: string; data: string }[] }, options?: { signal?: AbortSignal }): Promise<void>;
  addEventListener(type: 'reading', f: (e: { message: MessageNdef }) => void): void;
  addEventListener(type: 'readingerror', f: () => void): void;
}
declare const NDEFReader: (new () => LecteurNdef) | undefined;

export function nfcDisponible(): boolean {
  return typeof NDEFReader !== 'undefined';
}

/** Écrit l'adresse sur la puce qu'on approche. */
export async function ecrireEtiquetteNfc(url: string, signal?: AbortSignal): Promise<void> {
  if (typeof NDEFReader === 'undefined') { throw new Error('NFC indisponible sur ce navigateur.'); }
  await new NDEFReader().write({ records: [{ recordType: 'url', data: url }] }, { signal });
}

/** Attend une puce et rend la première adresse qu'elle porte. */
export async function lireEtiquetteNfc(signal?: AbortSignal): Promise<string> {
  if (typeof NDEFReader === 'undefined') { throw new Error('NFC indisponible sur ce navigateur.'); }
  const lecteur = new NDEFReader();
  return new Promise<string>((resolve, reject) => {
    lecteur.addEventListener('reading', ({ message }) => {
      const decodeur = new TextDecoder();
      for (const r of message.records) {
        if ((r.recordType === 'url' || r.recordType === 'absolute-url' || r.recordType === 'text') && r.data) {
          resolve(decodeur.decode(r.data));
          return;
        }
      }
      reject(new Error('Cette puce ne porte pas d\'adresse.'));
    });
    lecteur.addEventListener('readingerror', () => reject(new Error('Puce illisible : réessayez.')));
    lecteur.scan({ signal }).catch(reject);
  });
}

/** L'identifiant d'un véhicule dans une adresse lue (QR ou NFC), sinon null. */
export function vehiculeDepuisAdresse(texte: string): string | null {
  return /\/terrain\/vehicule\/([0-9a-f-]{36})\b/i.exec(texte ?? '')?.[1] ?? null;
}
