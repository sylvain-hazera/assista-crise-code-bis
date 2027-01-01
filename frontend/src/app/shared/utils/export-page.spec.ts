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
      { genre: 'texte', texte: 'Avant gras' }, { genre: 'texte', texte: 'Un' }, { genre: 'texte', texte: 'Deux km' },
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
    expect(t).toContain('Pluie\r\n=====\r\nCommune   Total\r\nLouchats  177\r\n');
    expect(t.charCodeAt(0)).toBe(0xfeff);
  });
});
