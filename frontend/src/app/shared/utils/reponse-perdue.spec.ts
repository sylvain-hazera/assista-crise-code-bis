import { reponsePerdue } from './reponse-perdue';

describe('reponsePerdue', () => {
  it('reconnaît une réponse qui n\'est pas celle du serveur', () => {
    for (const status of [0, 502, 503, 504]) {
      expect(reponsePerdue({ status })).withContext(String(status)).toBeTrue();
    }
    expect(reponsePerdue({ name: 'TimeoutError' })).toBeTrue();
  });

  it('laisse passer un refus ou une erreur écrits par le serveur', () => {
    for (const status of [400, 403, 404, 409, 429, 500]) {
      expect(reponsePerdue({ status })).withContext(String(status)).toBeFalse();
    }
    expect(reponsePerdue(null)).toBeFalse();
    expect(reponsePerdue(undefined)).toBeFalse();
  });
});
