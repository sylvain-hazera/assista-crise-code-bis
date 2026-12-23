import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { environment } from '../../../environments/environment';
import { SessionFinie } from '../services/auth.service';
import { adresseDeNotreApi, perimetreEnvoye, authInterceptor } from './auth';

describe('adresseDeNotreApi', () => {
  const site = 'https://www.assista-crise.fr';

  it('garde telle quelle une adresse de l API', () => {
    expect(adresseDeNotreApi('/api/institutions/', '/api', site)).toBe('/api/institutions/');
  });

  it('ramene un lien de pagination absolu du meme hote a la forme relative (23/11/2026)', () => {
    expect(adresseDeNotreApi(`${site}/api/institutions/?page=2`, '/api', site)).toBe('/api/institutions/?page=2');
  });

  it('meme hote mais en http (lien construit derriere le proxy) : ramene aussi', () => {
    expect(adresseDeNotreApi('http://www.assista-crise.fr/api/institutions/?page=3', '/api', site))
      .toBe('/api/institutions/?page=3');
  });

  it('ignore un autre hote ou un chemin hors de l API', () => {
    expect(adresseDeNotreApi('https://api-adresse.data.gouv.fr/search/?q=x', '/api', site)).toBeNull();
    expect(adresseDeNotreApi(`${site}/mobile/version.json`, '/api', site)).toBeNull();
  });

  it('API absolue (developpement) : lien suivant garde sa forme absolue', () => {
    expect(adresseDeNotreApi('http://localhost:8000/api/institutions/?page=2', 'http://localhost:8000/api', 'http://localhost:4200'))
      .toBe('http://localhost:8000/api/institutions/?page=2');
  });
});

describe('perimetreEnvoye (12/12/2026)', () => {
  it('pilotage et terrain : la crise ouverte decide, on regarde tout', () => {
    expect(perimetreEnvoye('MIENNE', '/pilotage/situation')).toBe('TOUT');
    expect(perimetreEnvoye('MIENNE', '/pilotage')).toBe('TOUT');
    expect(perimetreEnvoye('8d1c2f8e-0000-4000-8000-000000000000', '/terrain/missions')).toBe('TOUT');
  });

  it('ailleurs : le choix du selecteur est garde', () => {
    expect(perimetreEnvoye('MIENNE', '/admin/dossiers')).toBe('MIENNE');
    expect(perimetreEnvoye('MIENNE', '/pilotages-archives')).toBe('MIENNE');
    expect(perimetreEnvoye('TOUT', '/')).toBe('TOUT');
  });
});

describe('renouvellement de session (22/12/2026)', () => {
  const api = environment.apiUrl;
  const CLES = ['access_token', 'refresh_token', 'current_user', 'active_environment'];
  const attendre = (ms = 40) => new Promise(r => setTimeout(r, ms));
  let http: HttpClient;
  let serveur: HttpTestingController;

  beforeEach(() => {
    CLES.forEach(c => localStorage.removeItem(c));
    TestBed.configureTestingModule({
      providers: [provideHttpClient(withInterceptors([authInterceptor])), provideHttpClientTesting(), provideRouter([])],
    });
    http = TestBed.inject(HttpClient);
    serveur = TestBed.inject(HttpTestingController);
    localStorage.setItem('access_token', 'acces-0');
    localStorage.setItem('refresh_token', 'renouvellement-0');
    localStorage.setItem('current_user', JSON.stringify({ id: 'u1', type: 'AUT_LOCALE' }));
  });
  afterEach(() => {
    serveur.match(() => true);
    CLES.forEach(c => localStorage.removeItem(c));
  });

  function appeler(chemin: string): { issue: { reponse?: unknown; erreur?: any } } {
    const issue: { reponse?: unknown; erreur?: any } = {};
    http.get(`${api}/${chemin}/`).subscribe({ next: r => { issue.reponse = r; }, error: e => { issue.erreur = e; } });
    return { issue };
  }

  it('une coupure pendant le renouvellement ne déconnecte pas', async () => {
    const { issue } = appeler('essai');
    serveur.expectOne(`${api}/essai/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    await attendre();
    serveur.expectOne(`${api}/token/refresh/`).error(new ProgressEvent('error'));
    await attendre();

    expect(issue.erreur.status).toBe(0);                              // « pas de réseau », ce qui est vrai
    expect(localStorage.getItem('refresh_token')).toBe('renouvellement-0');
    expect(localStorage.getItem('current_user')).not.toBeNull();
  });

  it('un serveur en redémarrage (502) ou une limite de débit (429) ne déconnectent pas non plus', async () => {
    for (const statut of [502, 429]) {
      const { issue } = appeler('essai');
      serveur.expectOne(`${api}/essai/`).flush({}, { status: 401, statusText: 'Non autorisé' });
      await attendre();
      serveur.expectOne(`${api}/token/refresh/`).flush({}, { status: statut, statusText: 'Indisponible' });
      await attendre();
      expect(issue.erreur.status).toBe(statut);
      expect(localStorage.getItem('refresh_token')).toBe('renouvellement-0');
    }
  });

  it('deux requêtes refusées ensemble : un seul renouvellement, les deux rejouées', async () => {
    const a = appeler('a');
    const b = appeler('b');
    serveur.expectOne(`${api}/a/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    serveur.expectOne(`${api}/b/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    await attendre();
    const renouvellements = serveur.match(`${api}/token/refresh/`);
    expect(renouvellements.length).toBe(1);
    expect(renouvellements[0].request.body).toEqual({ refresh: 'renouvellement-0' });
    renouvellements[0].flush({ access: 'acces-1', refresh: 'renouvellement-1' });
    await attendre();

    for (const chemin of ['a', 'b']) {
      const rejouee = serveur.expectOne(`${api}/${chemin}/`);
      expect(rejouee.request.headers.get('Authorization')).toBe('Bearer acces-1');
      rejouee.flush({ ok: chemin });
    }
    expect(a.issue.reponse).toEqual({ ok: 'a' });
    expect(b.issue.reponse).toEqual({ ok: 'b' });
    expect(localStorage.getItem('refresh_token')).toBe('renouvellement-1');
  });

  it('renouvellement refusé : la session est finie, et aucune requête ne reste en attente', async () => {
    const a = appeler('a');
    const b = appeler('b');
    serveur.expectOne(`${api}/a/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    serveur.expectOne(`${api}/b/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    await attendre();
    serveur.expectOne(`${api}/token/refresh/`).flush({ code: 'token_not_valid' }, { status: 401, statusText: 'Non autorisé' });
    await attendre();

    expect(a.issue.erreur instanceof SessionFinie).toBeTrue();
    expect(b.issue.erreur instanceof SessionFinie).toBeTrue();
    expect(a.issue.erreur.status).toBe(401);
    expect(a.issue.erreur.error.detail).toContain('Session expirée');
    expect(localStorage.getItem('access_token')).toBeNull();
    expect(localStorage.getItem('refresh_token')).toBeNull();
    // Rien ne repart plus tard sous une autre session.
    localStorage.setItem('access_token', 'autre-compte');
    await attendre();
    serveur.expectNone(`${api}/a/`);
    serveur.expectNone(`${api}/b/`);
  });

  it('un autre onglet a déjà renouvelé : on prend son jeton sans rien demander', async () => {
    const { issue } = appeler('essai');
    const refusee = serveur.expectOne(`${api}/essai/`);
    // Pendant que la requête voyageait, l'autre onglet a renouvelé (stockage commun).
    localStorage.setItem('access_token', 'acces-de-l-autre-onglet');
    localStorage.setItem('refresh_token', 'renouvellement-de-l-autre-onglet');
    refusee.flush({}, { status: 401, statusText: 'Non autorisé' });
    await attendre();

    serveur.expectNone(`${api}/token/refresh/`);
    const rejouee = serveur.expectOne(`${api}/essai/`);
    expect(rejouee.request.headers.get('Authorization')).toBe('Bearer acces-de-l-autre-onglet');
    rejouee.flush({ ok: true });
    expect(issue.reponse).toEqual({ ok: true });
  });

  it('refusé parce qu\'un autre onglet venait de s\'en servir : on prend son résultat, sans déconnecter', async () => {
    const { issue } = appeler('essai');
    serveur.expectOne(`${api}/essai/`).flush({}, { status: 401, statusText: 'Non autorisé' });
    await attendre();
    const renouvellement = serveur.expectOne(`${api}/token/refresh/`);
    localStorage.setItem('access_token', 'acces-2');
    localStorage.setItem('refresh_token', 'renouvellement-2');
    renouvellement.flush({ code: 'token_not_valid' }, { status: 401, statusText: 'Non autorisé' });
    await attendre();

    const rejouee = serveur.expectOne(`${api}/essai/`);
    expect(rejouee.request.headers.get('Authorization')).toBe('Bearer acces-2');
    rejouee.flush({ ok: true });
    expect(issue.reponse).toEqual({ ok: true });
    expect(localStorage.getItem('refresh_token')).toBe('renouvellement-2');
  });
});
