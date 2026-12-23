/** Ce qu'un navigateur affiche sans rien exécuter. Tout le reste se télécharge. */
const AFFICHABLES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp'];

/**
 * Ouvre une pièce jointe reçue du serveur : dans un nouvel onglet si c'est un PDF ou une image,
 * en téléchargement sinon.
 *
 * Une adresse `blob:` appartient au site : un fichier d'un autre type (page HTML, SVG, XML)
 * ouvert dans un onglet s'y comporterait comme une page du site, avec la session de la personne
 * qui vérifie la pièce. La règle se décide ici, au geste d'ouverture, et pas seulement sur le
 * type que le serveur annonce.
 */
export function ouvrirPiece(blob: Blob, nom = 'piece', dureeMs = 60_000): 'affichee' | 'telechargee' {
  const type = (blob.type || '').split(';')[0].trim().toLowerCase();
  const url = URL.createObjectURL(blob);
  setTimeout(() => URL.revokeObjectURL(url), dureeMs);
  if (AFFICHABLES.includes(type)) {
    window.open(url, '_blank');
    return 'affichee';
  }
  const lien = document.createElement('a');
  lien.href = url;
  lien.download = nom;
  lien.rel = 'noopener';
  document.body.appendChild(lien);
  lien.click();
  lien.remove();
  return 'telechargee';
}
