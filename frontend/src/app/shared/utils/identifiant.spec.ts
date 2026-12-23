import { identifiantUnique } from './identifiant';

describe('identifiantUnique', () => {
  const FORME = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

  it('rend un identifiant de la forme attendue, différent à chaque appel', () => {
    const a = identifiantUnique();
    const b = identifiantUnique();
    expect(a).toMatch(FORME);
    expect(b).toMatch(FORME);
    expect(a).not.toBe(b);
  });

  it('fonctionne sans crypto.randomUUID (page servie en http par un satellite)', () => {
    const origine = Object.getOwnPropertyDescriptor(Crypto.prototype, 'randomUUID');
    Object.defineProperty(Crypto.prototype, 'randomUUID', { value: undefined, configurable: true, writable: true });
    try {
      const a = identifiantUnique();
      expect(a).toMatch(FORME);
      expect(identifiantUnique()).not.toBe(a);
    } finally {
      if (origine) Object.defineProperty(Crypto.prototype, 'randomUUID', origine);
    }
  });
});
