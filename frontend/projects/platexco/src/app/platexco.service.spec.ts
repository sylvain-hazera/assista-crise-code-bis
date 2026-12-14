import { messageErreur, trimestreCourant } from './platexco.service';

describe('Platexco : utilitaires', () => {
  it('donne le trimestre de l\'année civile', () => {
    expect(trimestreCourant(new Date(2026, 0, 15))).toEqual([2026, 'T1']);
    expect(trimestreCourant(new Date(2026, 5, 30))).toEqual([2026, 'T2']);
    expect(trimestreCourant(new Date(2026, 11, 6))).toEqual([2026, 'T4']);
  });

  it('lit le message du serveur', () => {
    expect(messageErreur({ status: 403, error: { detail: 'Réservé aux collectivités.' } })).toBe('Réservé aux collectivités.');
    expect(messageErreur({ status: 400, error: { contrepartie: ['Dites ce qui est donné en retour.'] } }))
      .toBe('Dites ce qui est donné en retour.');
    expect(messageErreur({ status: 0 })).toContain('ne répond pas');
    expect(messageErreur({ status: 500, error: null }, 'Échec.')).toBe('Échec.');
  });

  it('distingue le refus du pare-feu (403 en HTML) du refus de l\'API (403 en JSON)', () => {
    const waf = messageErreur({ status: 403, error: '<html><head><title>403 Forbidden</title></head></html>' }, 'Échec.');
    expect(waf).toBe('Requête refusée. Reformulez.');
    expect(messageErreur({ status: 403, error: null }, 'Échec.')).toBe('Requête refusée. Reformulez.');
    expect(messageErreur({ status: 403, error: { detail: 'Réservé aux collectivités.' } }, 'Échec.'))
      .toBe('Réservé aux collectivités.');
  });
});
