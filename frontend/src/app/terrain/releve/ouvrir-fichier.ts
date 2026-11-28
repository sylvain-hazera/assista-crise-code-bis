/**
 * Ouvre un PDF reçu du serveur sur le téléphone (28/11/2026). Dans l'application installée sur
 * iPhone, un lien de téléchargement ne mène nulle part : on passe par la feuille de partage, qui
 * propose l'aperçu, l'impression et « Enregistrer dans Fichiers ». À défaut, le téléchargement
 * habituel du navigateur.
 */
export async function ouvrirFichier(contenu: Blob, nom: string): Promise<void> {
  const type = contenu.type || 'application/pdf';
  const fichier = typeof File !== 'undefined' ? new File([contenu], nom, { type }) : null;
  const nav = typeof navigator !== 'undefined' ? navigator as Navigator & { canShare?: (d: ShareData) => boolean } : null;
  if (fichier && nav?.share && nav.canShare?.({ files: [fichier] })) {
    try {
      await nav.share({ files: [fichier], title: nom });
      return;
    } catch (e) {
      // La personne a fermé la feuille : rien d'autre à faire.
      if ((e as DOMException)?.name === 'AbortError') return;
    }
  }
  const lien = document.createElement('a');
  lien.href = URL.createObjectURL(contenu);
  lien.download = nom;
  lien.click();
  setTimeout(() => URL.revokeObjectURL(lien.href), 30_000);
}

/** Les chiffres d'un montant ou d'un kilométrage, tels que l'application les accepte. */
export const decimal = (v: string, max = 7): string => (v ?? '').replace(/[^0-9.,]/g, '').slice(0, max);
export const entier = (v: string, max = 9): string => (v ?? '').replace(/\D/g, '').slice(0, max);

/** Kilomètres d'après les compteurs ; null s'ils manquent, sont illisibles, à rebours ou au-delà
 * de 3000 km (même règle que le serveur). */
export function kmCompteurs(depart: string | null | undefined, arrivee: string | null | undefined): number | null {
  const d = String(depart ?? '').replace(/\s/g, ''), a = String(arrivee ?? '').replace(/\s/g, '');
  if (!/^\d+$/.test(d) || !/^\d+$/.test(a)) return null;
  const km = Number(a) - Number(d);
  return km >= 0 && km <= 3000 ? km : null;
}
