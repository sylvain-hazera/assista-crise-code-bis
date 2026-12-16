import { formesDuGtin, lireGs1 } from './gs1';

describe('lireGs1 (codes des boîtes médicales)', () => {
  it('lit l\'écriture lisible avec parenthèses', () => {
    expect(lireGs1('(01)03401234567890(17)271231(10)AB12')).toEqual({ gtin: '03401234567890', peremption: '2027-12-31', lot: 'AB12' });
  });

  it('lit l\'écriture brute d\'un lecteur, séparateur GS et identifiant de symbologie', () => {
    expect(lireGs1(']d2010340123456789010LOT7\x1d17280600')).toEqual({ gtin: '03401234567890', peremption: '2028-06-30', lot: 'LOT7' });
  });

  it('ignore un code-barres ordinaire', () => {
    expect(lireGs1('3401234567890')).toBeNull();
    expect(lireGs1('')).toBeNull();
  });

  it('rapproche le GTIN-14 de son EAN-13', () => {
    expect(formesDuGtin('03401234567890')).toContain('3401234567890');
  });
});
