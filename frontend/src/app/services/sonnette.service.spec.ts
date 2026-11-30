import { TestBed } from '@angular/core/testing';
import { SonnetteService, CoupDeSonnette } from './sonnette.service';
import { fournisseursDeTest } from '../testing/test-providers';

/** La sonnette du site (30/11/2026) : flux lu par fetch, jeton dans l'en-tête, jamais dans l'adresse. */
describe('SonnetteService', () => {
  let service: SonnetteService;
  let appels: { url: string; init: RequestInit }[];

  function flux(texte: string): Response {
    const octets = new TextEncoder().encode(texte);
    return new Response(new ReadableStream({ start(c) { c.enqueue(octets); c.close(); } }), { status: 200 });
  }

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    service = TestBed.inject(SonnetteService);
    appels = [];
    localStorage.setItem('access_token', 'jeton-essai');
  });
  afterEach(() => localStorage.removeItem('access_token'));

  it('relaie les coups de sonnette, le jeton dans l\'en-tête', async () => {
    spyOn(window, 'fetch').and.callFake(async (url: RequestInfo | URL, init?: RequestInit) => {
      appels.push({ url: String(url), init: init! });
      return flux('retry: 5000\n: ouverte\n\nevent: messages\ndata: {"sujet": "messages", "equipe": "e1"}\n\n: .\n\nevent: jeton-expire\ndata: {}\n\n');
    });
    const recus: CoupDeSonnette[] = [];
    service.coups$.subscribe(c => recus.push(c));
    const statut = await (service as unknown as { lire(c: AbortController): Promise<number> }).lire(new AbortController());
    expect(statut).toBe(200);
    expect(recus).toEqual([{ sujet: 'messages', equipe: 'e1' }]);
    expect(appels[0].url).toMatch(/\/sonnette\/$/);
    expect(appels[0].url).not.toContain('jeton');
    expect((appels[0].init.headers as Record<string, string>)['Authorization']).toBe('Bearer jeton-essai');
  });

  it('rend le refus du serveur (serveur sans sonnette)', async () => {
    spyOn(window, 'fetch').and.resolveTo(new Response('inconnu', { status: 404 }));
    const statut = await (service as unknown as { lire(c: AbortController): Promise<number> }).lire(new AbortController());
    expect(statut).toBe(404);
    expect(service.ouverte()).toBeFalse();
  });

  it('signale un coup manqué comme un « trou », et se tait sur un état sans trou', () => {
    const recus: CoupDeSonnette[] = [];
    service.coups$.subscribe(c => recus.push(c));
    const recevoir = (c: CoupDeSonnette) => (service as unknown as { recevoir(c: CoupDeSonnette): void }).recevoir(c);
    recevoir({ sujet: 'etat', n: 3 });
    recevoir({ sujet: 'messages', n: 4 });
    recevoir({ sujet: 'messages', n: 6 });
    recevoir({ sujet: 'etat', n: 6 });
    recevoir({ sujet: 'etat', n: 9 });
    expect(recus.map(c => c.sujet)).toEqual(['messages', 'trou', 'trou']);
  });
});
