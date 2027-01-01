/** L'export d'une page telle qu'elle est affichée (01/01/2027) : ses titres, textes et tableaux, sans
 * boutons, icônes ni images. Le même contenu sert au fichier texte et au PDF. */
export type BlocExport =
  | { genre: 'titre'; niveau: number; texte: string }
  | { genre: 'texte'; texte: string }
  | { genre: 'tableau'; lignes: string[][] };

const IGNORES = 'button, select, input, textarea, script, style, svg, img, canvas, .material-icons, [hidden], [data-hors-export]';
const TITRES = ['H2', 'H3', 'H4'];
const EN_LIGNE = new Set(['A', 'ABBR', 'B', 'BR', 'EM', 'I', 'SMALL', 'SPAN', 'STRONG', 'SUB', 'SUP', 'TIME', 'LABEL']);

/** Ce qui est choisi à l'écran : l'option d'une liste, le bouton enfoncé d'un groupe (période, rayon). */
function choixDe(e: Element): string {
  if (e instanceof HTMLSelectElement) { return e.selectedOptions[0]?.textContent?.trim() ?? ''; }
  return e.matches('[role=group] > button[aria-pressed=true]') ? e.textContent?.trim() ?? '' : '';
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
    if ((n as Element).matches(IGNORES)) { return; }
    morceaux.push(' ');
    n.childNodes.forEach(lire);
    morceaux.push(' ');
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

/** Le fichier texte : titres soulignés, tableaux en colonnes alignées, lisible partout. */
export function enTexte(titre: string, edition: string, blocs: BlocExport[]): string {
  const lignes: string[] = [titre.toUpperCase(), edition, ''];
  for (const b of blocs) {
    if (b.genre === 'titre') {
      lignes.push('', b.texte, (b.niveau === 2 ? '=' : '-').repeat(Math.min(b.texte.length, 78)));
    } else if (b.genre === 'texte') {
      lignes.push(b.texte);
    } else {
      const largeurs: number[] = [];
      b.lignes.forEach(l => l.forEach((c, i) => { largeurs[i] = Math.max(largeurs[i] ?? 0, c.length); }));
      b.lignes.forEach(l => lignes.push(l.map((c, i) => c.padEnd(largeurs[i])).join('  ').trimEnd()));
      lignes.push('');
    }
  }
  // Marque UTF-8 et fins de ligne Windows : le Bloc-notes affiche les accents.
  return '\ufeff' + lignes.join('\r\n') + '\r\n';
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
