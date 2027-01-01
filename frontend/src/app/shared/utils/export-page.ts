/** L'export d'une page telle qu'elle est affichée (01/01/2027) : ses titres, textes et tableaux, sans
 * boutons, icônes ni images. Le même contenu sert au fichier texte et au PDF. */
export type BlocExport =
  | { genre: 'titre'; niveau: number; texte: string }
  | { genre: 'texte'; texte: string; puce?: boolean }
  | { genre: 'tableau'; lignes: string[][] };

const IGNORES = 'button, select, input, textarea, script, style, svg, img, canvas, figure, .material-icons, [hidden], [data-hors-export]';
const TITRES = ['H2', 'H3', 'H4'];
const EN_LIGNE = new Set(['A', 'ABBR', 'B', 'BR', 'EM', 'I', 'SMALL', 'SPAN', 'STRONG', 'SUB', 'SUP', 'TIME', 'LABEL']);

/** Ce qui est choisi à l'écran : l'option d'une liste, le bouton enfoncé d'un groupe (période, rayon). */
function choixDe(e: Element): string {
  if (e instanceof HTMLSelectElement) { return e.selectedOptions[0]?.textContent?.trim() ?? ''; }
  return e.matches('[role=group] > button[aria-pressed=true]') ? e.textContent?.trim() ?? '' : '';
}

/** Ce que l'écran dit par la mise en forme, et que le texte doit dire autrement. */
function separateur(e: Element): string {
  const avant = e.previousElementSibling;
  // Des étiquettes côte à côte forment une liste : « Vent violent, Crues ».
  if (e.matches('.etiquette') && avant?.matches('.etiquette') && avant.className === e.className) { return ', '; }
  if (e.tagName === 'SMALL' && e.closest('h2, h3, h4')) { return ' — '; }
  return e.matches('td .adresse') ? ' · ' : ' ';
}

/** L'étiquette en tête d'une ligne de liste : « Route fermée : D11 Escoussans ». */
function ouvreLaLigne(e: Element): boolean {
  const ligne = e.closest('li');
  return !!ligne && e.matches('.etiquette, .couleur') && !!e.nextElementSibling
    && ligne.querySelector('.etiquette, .couleur') === e && !(ligne.textContent ?? '').trim().indexOf((e.textContent ?? '').trim());
}

/** Le texte d'un élément, un espace entre deux éléments voisins (à l'écran, c'est leur marge). */
export function texteDe(noeud: Node): string { return texteDes([...noeud.childNodes]); }

/** Lus sur place, jamais sur une copie : une liste copiée oublie ce qui y est choisi. */
function texteDes(noeuds: Node[]): string {
  const morceaux: string[] = [];
  const lire = (n: Node): void => {
    if (n.nodeType === Node.TEXT_NODE) { morceaux.push(n.textContent ?? ''); return; }
    if (n.nodeType !== Node.ELEMENT_NODE) { return; }
    const choix = choixDe(n as Element);
    if (choix) { morceaux.push(`: ${choix}`); return; }
    // Dans un tableau, un bouton porte une donnée : « Gironde (33) », à toucher pour son détail.
    const donnee = n.nodeName === 'BUTTON' && (n as Element).closest('td, th');
    if (!donnee && (n as Element).matches(IGNORES)) { return; }
    // Le nombre à côté d'un titre.
    if ((n as Element).matches('.compte')) { morceaux.push(` (${n.textContent?.trim()}) `); return; }
    morceaux.push(separateur(n as Element));
    n.childNodes.forEach(lire);
    morceaux.push(ouvreLaLigne(n as Element) ? ' : ' : ' ');
  };
  noeuds.forEach(lire);
  return morceaux.join('').replace(/\s+/g, ' ').replace(/ ([,.)])/g, '$1').replace(/:\s+:/g, ':').replace(/([^\s]) ?: /g, '$1 : ').replace(/\( /g, '(').trim();
}

export function blocsDeLaPage(racine: Element): BlocExport[] {
  const blocs: BlocExport[] = [];
  const texte = (t: string) => { if (t) { blocs.push({ genre: 'texte', texte: t }); } };
  const lire = (e: Element): void => {
    if (e.matches('[role=group]')) {
      const nom = e.getAttribute('aria-label') ?? '';
      const choisi = [...e.querySelectorAll(':scope > button[aria-pressed=true]')].map(b => b.textContent?.trim()).join(', ');
      if (choisi) { texte(nom ? `${nom} : ${choisi}` : choisi); return; }
    }
    if (e.matches(IGNORES) || e.tagName === 'H1') { return; }
    if (TITRES.includes(e.tagName)) {
      const t = texteDe(e);
      if (t) { blocs.push({ genre: 'titre', niveau: Number(e.tagName[1]), texte: t }); }
      return;
    }
    if (e.tagName === 'TABLE') {
      const lignes = [...e.querySelectorAll('tr')].map(l => [...l.querySelectorAll('th, td')].map(texteDe)).filter(l => l.length);
      if (lignes.length) { blocs.push({ genre: 'tableau', lignes }); }
      return;
    }
    // Un élément de liste tient sur une ligne, sauf s'il contient un tableau ou une autre liste.
    if (e.tagName === 'LI' && !e.querySelector('table, ul, ol, h2, h3, h4')) {
      const avant = blocs.length;
      [...e.children].some(x => !EN_LIGNE.has(x.tagName)) ? contenu(e) : texte(texteDe(e));
      const morceaux = blocs.splice(avant).map(b => b.genre === 'texte' ? b.texte : '').filter(Boolean);
      if (morceaux.length) { blocs.push({ genre: 'texte', texte: morceaux.join(' — '), puce: true }); }
      return;
    }
    contenu(e);
  };
  const contenu = (e: Element): void => {
    const enfants = [...e.children];
    // « d'ici sam. 16:00 » et « 90 mm » : une ligne, pas deux.
    if (enfants.length > 1 && enfants[0].tagName === 'DT' && enfants.slice(1).every(x => x.tagName === 'DD')) {
      texte(`${texteDe(enfants[0])} : ${enfants.slice(1).map(texteDe).join(', ')}`);
      return;
    }
    // Plus que du texte mis en forme : c'est un paragraphe.
    if (enfants.every(x => EN_LIGNE.has(x.tagName) && !x.querySelector('p, div, ul, dl, table, h2, h3, h4'))) { texte(texteDe(e)); return; }
    let enLigne: Node[] = [];
    e.childNodes.forEach(n => {
      if (n.nodeType === Node.TEXT_NODE || (n.nodeType === Node.ELEMENT_NODE && EN_LIGNE.has((n as Element).tagName)
          && !(n as Element).querySelector('p, div, ul, dl, table, h2, h3, h4'))) {
        enLigne.push(n);
      } else if (n.nodeType === Node.ELEMENT_NODE) {
        texte(texteDes(enLigne));
        enLigne = [];
        lire(n as Element);
      }
    });
    texte(texteDes(enLigne));
  };
  lire(racine);
  return blocs;
}

/** Largeur du fichier texte : lisible à l'écran, et imprimable sur une page A4. */
const LARGEUR = 100;

/** Le texte coupé entre deux mots ; la suite d'une ligne est décalée de `retrait`. */
function enLignes(texte: string, retrait = ''): string[] {
  const lignes: string[] = [];
  let ligne = '';
  // Les guillemets et la ponctuation double ne se séparent pas de leur mot.
  const insecable = texte.replace(/« /g, '«\u00a0').replace(/ ([»:;?!·])/g, '\u00a0$1');
  for (const mot of insecable.split(' ')) {
    if (ligne.trim() && ligne.length + 1 + mot.length > LARGEUR) { lignes.push(ligne); ligne = retrait + mot; }
    else { ligne = ligne ? `${ligne} ${mot}` : mot; }
  }
  return [...lignes, ligne].map(l => l.replace(/\u00a0/g, ' '));
}

/** Une mesure (« 12,4 mm », « 177 ») s'aligne à droite, un nom à gauche. */
const MESURE = /^[~<>≥≤+−-]?\s?\d[\d\s.,]*\s?(mm|cm|m|km|km\/h|°C|%|h|min|nSv\/h|mm\/h)?$|^[—–-]?$/;

/** Le fichier texte : titres soulignés, tableaux en colonnes alignées, lisible partout. */
export function enTexte(titre: string, edition: string, blocs: BlocExport[]): string {
  const lignes: string[] = [titre.toUpperCase(), ...enLignes(edition)];
  let precedent = '';
  for (const b of blocs) {
    if (b.genre === 'titre') {
      const t = b.niveau === 2 ? b.texte.toUpperCase() : b.texte;
      lignes.push(...(b.niveau === 2 ? ['', ''] : ['']), t);
      if (b.niveau < 4) { lignes.push((b.niveau === 2 ? '=' : '-').repeat(Math.min(t.length, LARGEUR))); }
    } else if (b.genre === 'texte') {
      if (precedent === 'puce' && !b.puce) { lignes.push(''); }
      lignes.push(...(b.puce ? enLignes(`- ${b.texte}`, '  ') : enLignes(b.texte)));
    } else {
      const [entete, ...corps] = b.lignes;
      const n = Math.max(...b.lignes.map(l => l.length));
      const colonnes = Array.from({ length: n }, (_, i) => i);
      const largeurs = colonnes.map(i => Math.max(...b.lignes.map(l => (l[i] ?? '').length)));
      const aDroite = colonnes.map(i => corps.length > 0 && corps.every(l => MESURE.test(l[i] ?? '')));
      const ecrire = (l: string[]) => colonnes.map(i => aDroite[i] ? (l[i] ?? '').padStart(largeurs[i]) : (l[i] ?? '').padEnd(largeurs[i]))
        .join('   ').trimEnd();
      if (lignes[lignes.length - 1]) { lignes.push(''); }
      lignes.push(ecrire(entete), largeurs.map(l => '-'.repeat(l)).join('   '), ...corps.map(ecrire), '');
    }
    precedent = b.genre === 'texte' && b.puce ? 'puce' : b.genre;
  }
  // Marque UTF-8 et fins de ligne Windows : le Bloc-notes affiche les accents.
  return '\ufeff' + lignes.join('\r\n').replace(/(\r\n){4,}/g, '\r\n\r\n\r\n') + '\r\n';
}

export function enregistrerFichier(contenu: Blob, nom: string): void {
  const adresse = URL.createObjectURL(contenu);
  const lien = document.createElement('a');
  lien.href = adresse;
  lien.download = nom;
  document.body.appendChild(lien);
  lien.click();
  lien.remove();
  setTimeout(() => URL.revokeObjectURL(adresse), 60_000);
}
