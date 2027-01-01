import { blocsDeLaPage, enTexte } from './export-page';

describe('Export d’une page (01/01/2027)', () => {
  function page(html: string): Element {
    const d = document.createElement('div');
    d.innerHTML = html;
    return d;
  }

  it('titres, textes et tableaux dans l’ordre, sans bouton ni icône', () => {
    const blocs = blocsDeLaPage(page(`<h1>Page</h1><section><h2><span class="material-icons">radar</span> Orages</h2>
      <p class="x"><strong>Rouge</strong><span>Landes</span> (<small>40</small>), suite.</p><button>Rafraîchir</button>
      <div>Avant <b>gras</b><ul><li>Un</li><li>Deux<small>km</small></li></ul>après</div>
      <div class="defilement"><table><tr><th>Commune</th><th>Total</th></tr><tr><td>Louchats</td><td>177</td></tr></table></div></section>`));
    expect(blocs).toEqual([
      { genre: 'titre', niveau: 2, texte: 'Orages' },
      { genre: 'texte', texte: 'Rouge Landes (40), suite.' },
      { genre: 'texte', texte: 'Avant gras' }, { genre: 'texte', texte: 'Un', puce: true }, { genre: 'texte', texte: 'Deux km', puce: true },
      { genre: 'texte', texte: 'après' },
      { genre: 'tableau', lignes: [['Commune', 'Total'], ['Louchats', '177']] },
    ]);
  });

  it('dit ce qui est choisi, et garde une mesure avec son nom', () => {
    const d = page(`<div role="group" aria-label="Période"><button aria-pressed="false">Un</button><button aria-pressed="true">Deux</button></div>
      <label>Département <select><option>Gironde (33)</option><option>Landes (40)</option></select></label>
      <dl><div><dt>d'ici 16:00</dt><dd>90 mm</dd></div></dl>`);
    d.querySelector('select')!.selectedIndex = 1;                // choisi à l'écran, pas dans le HTML
    expect(blocsDeLaPage(d).map(b => b.genre === 'texte' && b.texte)).toEqual(
      ['Période : Deux', 'Département : Landes (40)', "d'ici 16:00 : 90 mm"]);
  });

  it('le fichier texte aligne les colonnes', () => {
    const t = enTexte('Veille', 'Édité', [{ genre: 'titre', niveau: 2, texte: 'Pluie' },
      { genre: 'tableau', lignes: [['Commune', 'Total'], ['Louchats', '177']] }]);
    expect(t).toContain('PLUIE\r\n=====\r\n\r\nCommune    Total\r\n--------   -----\r\nLouchats     177\r\n');
    expect(t.charCodeAt(0)).toBe(0xfeff);
  });

  it('garde le département porté par un bouton de tableau, et tient chaque élément de liste en une ligne', () => {
    expect(blocsDeLaPage(page(`<h2>Départements <span class="compte">2</span></h2><table><tr><th>Département</th></tr>
      <tr><td><button>Gironde (33)</button></td></tr></table>
      <ul><li><p><strong>D140</strong> Capian</p><p>route barrée</p></li></ul>`))).toEqual([
      { genre: 'titre', niveau: 2, texte: 'Départements (2)' }, { genre: 'tableau', lignes: [['Département'], ['Gironde (33)']] },
      { genre: 'texte', texte: 'D140 Capian — route barrée', puce: true }]);
  });

  it('coupe les longues lignes entre deux mots', () => {
    const t = enTexte('Veille', 'Édité', [{ genre: 'texte', texte: 'mot '.repeat(60).trim(), puce: true }]);
    expect(t.split('\r\n').every(l => l.length <= 100)).toBeTrue();
    expect(t).toContain('\r\n  mot');
  });

  it('dit en toutes lettres ce que l’écran dit par la mise en forme', () => {
    const textes = blocsDeLaPage(page(`<h3>Tombée <small>selon le radar</small></h3><ul><li><span class="etiquette">Route fermée</span>
      <strong>D11</strong></li></ul><p>Pannes : <span class="etiquette">A</span> <span class="etiquette">B</span></p>
      <figure><figcaption>Demain</figcaption></figure>`)).map(b => b.genre === 'tableau' ? '' : b.texte);
    expect(textes).toEqual(['Tombée — selon le radar', 'Route fermée : D11', 'Pannes : A, B']);
  });
});
