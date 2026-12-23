import { celluleCsv, ligneCsv } from './cellule-csv';

describe('celluleCsv', () => {
  it('double les guillemets du texte', () => {
    expect(celluleCsv('Salle "des fêtes"')).toBe('"Salle ""des fêtes"""');
  });

  it('neutralise un texte qui se lirait comme une formule', () => {
    expect(celluleCsv('=HYPERLINK("http://exemple.invalid";"Voir")'))
      .toBe('"\'=HYPERLINK(""http://exemple.invalid"";""Voir"")"');
    expect(celluleCsv('+33 6 00 00 00 00')).toBe('"\'+33 6 00 00 00 00"');
    expect(celluleCsv('-2+3')).toBe('"\'-2+3"');
    expect(celluleCsv('@SOMME(A1:A9)')).toBe('"\'@SOMME(A1:A9)"');
    expect(celluleCsv('\t=1+1')).toBe('"\'\t=1+1"');
  });

  it('laisse un texte ordinaire et un nombre tels quels', () => {
    expect(celluleCsv('Besoin d\'eau - urgent')).toBe('"Besoin d\'eau - urgent"');
    expect(celluleCsv(-0.5792)).toBe('"-0.5792"');
    expect(celluleCsv(44.84)).toBe('"44.84"');
  });

  it('rend une cellule vide pour une valeur absente', () => {
    expect(celluleCsv(null)).toBe('""');
    expect(celluleCsv(undefined)).toBe('""');
    expect(celluleCsv('')).toBe('""');
  });

  it('ligneCsv assemble les cellules avec le séparateur demandé', () => {
    expect(ligneCsv(['a', 'b"c', 3])).toBe('"a","b""c","3"');
    expect(ligneCsv(['a', '=b'], ';')).toBe('"a";"\'=b"');
  });
});
