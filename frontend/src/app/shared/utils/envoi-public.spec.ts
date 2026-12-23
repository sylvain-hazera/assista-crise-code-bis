import { Observable, of, throwError } from 'rxjs';

import {
  Creation, allegerPhoto, envoyerUnParUn, identifiantClient, joindreUnParUn, lienInvalide, messageEchecEnvoi,
} from './envoi-public';

describe('envoi-public', () => {
  describe('envoyerUnParUn', () => {
    /** Une création qui compte ses départs et échoue tant que `echecs` n'est pas épuisé. */
    function creation(identifiant: string, departs: Record<string, number>, echecs = 0): Creation<string> {
      let restants = echecs;
      const creer = new Observable<string>(abonne => {
        departs[identifiant] = (departs[identifiant] ?? 0) + 1;
        const issue = restants-- > 0 ? throwError(() => ({ status: 0 })) : of('fiche-' + identifiant);
        return issue.subscribe(abonne);
      });
      return { identifiant, creer };
    }

    it('au nouvel essai, ne renvoie que ce qui a échoué', () => {
      const departs: Record<string, number> = {};
      const recues = new Map<string, string>();
      const lot = [creation('a', departs), creation('b', departs, 1), creation('c', departs)];

      let erreur: unknown = null;
      envoyerUnParUn(lot, recues).subscribe({ error: e => { erreur = e; } });
      expect(erreur).toEqual({ status: 0 });
      // « c » n'est pas parti : on s'arrête au premier échec.
      expect(departs).toEqual({ a: 1, b: 1 });

      let resultat: string[] = [];
      envoyerUnParUn(lot, recues).subscribe(r => { resultat = r; });
      expect(resultat).toEqual(['fiche-a', 'fiche-b', 'fiche-c']);
      expect(departs).toEqual({ a: 1, b: 2, c: 1 });
    });

    it('ne rend rien pour une liste vide', () => {
      let emis = false;
      let termine = false;
      envoyerUnParUn<string>([], new Map()).subscribe({ next: () => { emis = true; }, complete: () => { termine = true; } });
      expect(emis).toBeFalse();
      expect(termine).toBeTrue();
    });
  });

  describe('joindreUnParUn', () => {
    it('continue après un échec et compte ce qui manque', () => {
      let partis = 0;
      const envoi = (ok: boolean) => new Observable<void>(abonne => {
        partis++;
        if (ok) { abonne.next(); abonne.complete(); } else { abonne.error({ status: 0 }); }
      });
      let manquees = -1;
      joindreUnParUn([envoi(true), envoi(false), envoi(true), envoi(false)]).subscribe(n => { manquees = n; });
      expect(partis).toBe(4);
      expect(manquees).toBe(2);
    });

    it('rend zéro quand il n\'y a rien à joindre', () => {
      let manquees = -1;
      joindreUnParUn([]).subscribe(n => { manquees = n; });
      expect(manquees).toBe(0);
    });
  });

  describe('messageEchecEnvoi', () => {
    it('distingue la coupure de réseau, la limite de débit et la panne du serveur', () => {
      expect(messageEchecEnvoi({ status: 0 })).toContain('Pas de réseau');
      expect(messageEchecEnvoi({ status: 0 })).toContain('112');
      expect(messageEchecEnvoi({ status: 429 })).toContain('Trop d\'envois');
      expect(messageEchecEnvoi({ status: 502 })).toContain('indisponible');
      expect(messageEchecEnvoi({ status: 500 })).toContain('erreur');
      expect(messageEchecEnvoi({ status: 413 })).toContain('trop lourdes');
    });

    it('dit toujours que la saisie est conservée', () => {
      for (const status of [0, 429, 500, 503]) {
        expect(messageEchecEnvoi({ status })).toContain('conservée');
      }
    });

    it('laisse à l\'écran les refus que le serveur explique', () => {
      expect(messageEchecEnvoi({ status: 400, error: { photo: ['Trop grande'] } })).toBeNull();
      expect(messageEchecEnvoi({ status: 403, error: { detail: 'Crise close.' } })).toBeNull();
    });

    it('n\'affiche pas la page brute d\'un refus sans explication', () => {
      expect(messageEchecEnvoi({ status: 403, error: '<html>Forbidden</html>' })).toContain('protection du site');
    });

    it('ne rappelle le 112 que si on le demande', () => {
      expect(messageEchecEnvoi({ status: 0 }, false)).not.toContain('112');
    });
  });

  it('lienInvalide : seulement quand le serveur dit que le lien n\'existe pas ou plus', () => {
    expect(lienInvalide({ status: 404 })).toBeTrue();
    expect(lienInvalide({ status: 410 })).toBeTrue();
    expect(lienInvalide({ status: 400, error: { error: 'Lien expiré.' } })).toBeTrue();
    for (const status of [0, 401, 408, 429, 500, 502, 503]) expect(lienInvalide({ status })).toBeFalse();
    // Un blocage sans explication (page d'erreur brute) ne dit rien du lien.
    expect(lienInvalide({ status: 403, error: '<html>Forbidden</html>' })).toBeFalse();
  });

  it('identifiantClient rend un identifiant différent à chaque tirage', () => {
    const a = identifiantClient();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
    expect(identifiantClient()).not.toBe(a);
  });

  describe('allegerPhoto', () => {
    const lourde = () => new File([new Uint8Array(4000)], 'cave.JPEG', { type: 'image/jpeg' });

    it('laisse une photo légère telle quelle', async () => {
      const reduire = jasmine.createSpy('reduire');
      const photo = new File([new Uint8Array(10)], 'a.jpg', { type: 'image/jpeg' });
      expect(await allegerPhoto(photo, 1000, reduire)).toBe(photo);
      expect(reduire).not.toHaveBeenCalled();
    });

    it('réduit une photo lourde en JPEG', async () => {
      const reduire = jasmine.createSpy('reduire').and.resolveTo(btoa('petite'));
      const photo = await allegerPhoto(lourde(), 1000, reduire);
      expect(photo.size).toBe(6);
      expect(photo.type).toBe('image/jpeg');
      expect(photo.name).toBe('cave.jpg');
    });

    it('rend l\'original si la réduction échoue', async () => {
      const origine = lourde();
      expect(await allegerPhoto(origine, 1000, () => Promise.reject(new Error('illisible')))).toBe(origine);
    });

    it('ne touche pas à un GIF', async () => {
      const reduire = jasmine.createSpy('reduire');
      const gif = new File([new Uint8Array(4000)], 'a.gif', { type: 'image/gif' });
      expect(await allegerPhoto(gif, 1000, reduire)).toBe(gif);
      expect(reduire).not.toHaveBeenCalled();
    });
  });
});
