import { MOTIF_TELEPHONE, completerIndicatif } from './motif-telephone';
import { reinitialiserTerritoire } from './territoire';

describe('MOTIF_TELEPHONE (19/12/2026)', () => {
  it('accepte les numéros français, internationaux et calédoniens', () => {
    for (const n of ['06 12 34 56 78', '0612345678', '+33 6 12 34 56 78', '0033612345678',
      '+687 79 12 34', '+687791234', '79 12 34', '87 12 34 56', '79.12.34', '791234', '+262 692 12 34 56']) {
      expect(MOTIF_TELEPHONE.test(n)).withContext(n).toBeTrue();
    }
  });

  it('refuse ce qui n\'est pas un numéro', () => {
    for (const n of ['', '12345', '0612', 'abc', '+0612345678', '06 12 34 56 7', '+1234']) {
      expect(MOTIF_TELEPHONE.test(n)).withContext(n).toBeFalse();
    }
  });
});

describe('completerIndicatif (19/12/2026)', () => {
  afterEach(() => reinitialiserTerritoire());

  it('complète en +687 un numéro à six chiffres quand la commune est calédonienne', () => {
    expect(completerIndicatif('79 12 34', '98818')).toBe('+687791234');
  });

  it('complète selon la collectivité : Polynésie (huit chiffres), Saint-Pierre-et-Miquelon', () => {
    expect(completerIndicatif('87 12 34 56', '98735')).toBe('+68987123456');
    expect(completerIndicatif('41 12 34', '97502')).toBe('+508411234');
    expect(completerIndicatif('79 12 34', '98735')).toBe('79 12 34');
  });

  it('laisse les autres numéros tels quels', () => {
    expect(completerIndicatif('79 12 34', '33063')).toBe('79 12 34');
    expect(completerIndicatif('06 12 34 56 78', '98818')).toBe('06 12 34 56 78');
    expect(completerIndicatif('+687 79 12 34')).toBe('+687 79 12 34');
  });
});
