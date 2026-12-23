import { HttpErrorResponse } from '@angular/common/http';
import { Observable, of, throwError } from 'rxjs';

import { FileEntrantsRelais } from './file-entrants-relais';
import { RelaisLocalService, TamponMesures } from './relais-local.service';
import { RelaisSerieService } from './relais-serie.service';
import { MessageRadio, PiloteMeshCore, PiloteMeshtastic, Pilote, Protocole } from '../shared/mesh/pilotes';
import { Transport } from '../shared/mesh/transports';

/**
 * Le relais radio du navigateur, sans radio : les pilotes sont les vrais, mais leurs émissions
 * sont remplacées par des espions, et le serveur par un double. Rien ne part sur l'air.
 */
describe('RelaisLocalService', () => {
  let serveur: jasmine.SpyObj<RelaisSerieService>;
  let service: RelaisLocalService;
  let interne: any;

  const refus = (statut: number): Observable<never> => throwError(() => new HttpErrorResponse({ status: statut }));
  /** Laisse se dérouler les promesses en attente. */
  const calme = () => new Promise<void>(r => setTimeout(r, 0));

  function fauxTransport(): Transport {
    return {
      nom: 'USB', flux: true, libelle: 'port USB',
      ouvrir: async () => undefined, ecrire: async () => undefined, tirer: async () => undefined,
      fermer: async () => undefined, surDonnees: () => undefined, surPerte: () => undefined,
    };
  }

  /** Une radio relayée, posée dans le service sans passer par le branchement (qui exige un
   * geste et un vrai port). */
  function poser(pilote: Pilote, protocole: Protocole, plan: any = null): any {
    const r = {
      compagnonId: 'c1', protocole, transport: 'USB', liaison: 'port USB', nom: 'Radio', etat: 'relais',
      tramesRecues: 0, tramesEnvoyees: 0, messagesRelayes: 0, canauxIgnores: [] as string[],
      derniereActivite: null, erreur: '', plan, annonce: '',
      transportObj: fauxTransport(), pilote, identite: {}, minuterie: null, essais: 0, arrete: false,
      canaux: null, enCours: new Set<string>(), emis: new Map(), diffusion: false, aReemettre: [],
      remontee: false, remonteeApres: 0, remonteeAttente: 0, cycles: 0, mesures: new TamponMesures(),
    };
    interne.relais.set('c1', r);
    return r;
  }

  const dm = (texte: string): MessageRadio => ({ genre: 'DM', expediteur: 'a1b2c3', texte });

  beforeEach(() => {
    serveur = jasmine.createSpyObj<RelaisSerieService>('RelaisSerieService', [
      'deposerDm', 'deposerCanalMeshtastic', 'canauxMeshtastic', 'aEnvoyer', 'marquer',
      'aEnvoyerCanalMeshtastic', 'marquerCanalMeshtastic', 'aEnvoyerCanauxMeshCore', 'marquerCanalMeshCore',
      'ouvrirOuBattre', 'rapporterMesures', 'fermer',
    ]);
    service = new RelaisLocalService(serveur);
    interne = service as any;
    // Une file à part pour chaque essai : rien ne déborde de l'un sur l'autre.
    interne.entrants = new FileEntrantsRelais(`essai-relais-${Date.now()}-${Math.random()}`);
  });

  afterEach(async () => {
    await interne.entrants.vider();
  });

  // ══ Ce que la radio a entendu ═══════════════════════════════════════════════

  describe('message reçu de la radio', () => {
    it('est gardé quand le central ne répond pas, puis renvoyé, et compté une fois reçu', async () => {
      const r = poser(new PiloteMeshCore(fauxTransport()), 'MESHCORE');
      serveur.deposerDm.and.returnValues(refus(502), of({}));

      interne.relayerEntrant(r, dm('personne coincée, 12 rue des Lilas'));
      await calme();

      expect(serveur.deposerDm).toHaveBeenCalledTimes(1);
      expect(r.messagesRelayes).toBe(0);
      expect(interne.entrants.de('c1').length).toBe(1);
      expect(r.erreur).toContain('en attente');

      r.remonteeApres = 0;   // le cycle suivant, l'attente passée
      await interne.remonterEntrants(r);

      expect(serveur.deposerDm).toHaveBeenCalledTimes(2);
      expect(serveur.deposerDm.calls.mostRecent().args)
        .toEqual(['MESHCORE', 'c1', 'a1b2c3', 'personne coincée, 12 rue des Lilas']);
      expect(r.messagesRelayes).toBe(1);
      expect(interne.entrants.de('c1').length).toBe(0);
      expect(r.erreur).toBe('');
    });

    it('espace ses essais tant que le central ne répond pas', async () => {
      const r = poser(new PiloteMeshCore(fauxTransport()), 'MESHCORE');
      serveur.deposerDm.and.callFake(() => refus(0));

      interne.relayerEntrant(r, dm('un'));
      await calme();
      await interne.remonterEntrants(r);   // trop tôt : rien ne part
      expect(serveur.deposerDm).toHaveBeenCalledTimes(1);
      expect(r.remonteeApres).toBeGreaterThan(Date.now());
    });

    it('de canal : attend si la liste des canaux est illisible, au lieu de passer pour inconnu', async () => {
      const r = poser(new PiloteMeshtastic(fauxTransport()), 'MESHTASTIC');
      serveur.canauxMeshtastic.and.returnValues(refus(0), of(new Map([['crise', 'id-crise']])));
      serveur.deposerCanalMeshtastic.and.returnValue(of({}));

      interne.relayerEntrant(r, { genre: 'CANAL', expediteur: 42, texte: 'route coupée', canalNom: 'Crise' });
      await calme();

      expect(r.canauxIgnores).toEqual([]);
      expect(serveur.deposerCanalMeshtastic).not.toHaveBeenCalled();
      expect(interne.entrants.de('c1').length).toBe(1);

      r.remonteeApres = 0;
      await interne.remonterEntrants(r);

      expect(serveur.deposerCanalMeshtastic).toHaveBeenCalledOnceWith('c1', 'id-crise', 42, 'route coupée');
      expect(r.messagesRelayes).toBe(1);
      expect(interne.entrants.de('c1').length).toBe(0);
    });

    it('de canal inconnu d\'Assista-Crise : ni enregistré ni gardé, et on le dit', async () => {
      const r = poser(new PiloteMeshtastic(fauxTransport()), 'MESHTASTIC');
      serveur.canauxMeshtastic.and.returnValue(of(new Map([['crise', 'id-crise']])));

      interne.relayerEntrant(r, { genre: 'CANAL', expediteur: 42, texte: 'bonjour', canalNom: 'LongFast' });
      await calme();

      expect(r.canauxIgnores).toEqual(['LongFast']);
      expect(r.messagesRelayes).toBe(0);
      expect(interne.entrants.de('c1').length).toBe(0);
    });

    it('refusé pour son contenu : retiré, sans nouvel essai, et l\'écran le dit', async () => {
      const r = poser(new PiloteMeshCore(fauxTransport()), 'MESHCORE');
      serveur.deposerDm.and.callFake(() => refus(400));

      interne.relayerEntrant(r, dm('illisible'));
      await calme();
      await interne.remonterEntrants(r);

      expect(serveur.deposerDm).toHaveBeenCalledTimes(1);
      expect(interne.entrants.de('c1').length).toBe(0);
      expect(r.messagesRelayes).toBe(0);
      expect(r.erreur).toContain('refusé');
    });

    it('sur lequel le serveur plante à chaque fois ne retient pas les suivants', async () => {
      const r = poser(new PiloteMeshCore(fauxTransport()), 'MESHCORE');
      serveur.deposerDm.and.callFake((_p, _c, _e, contenu: string) => (contenu === 'plante' ? refus(500) : of({})));

      interne.relayerEntrant(r, dm('plante'));
      await calme();
      interne.entrants.ajouter('c1', dm('suivant'));
      for (let passage = 0; passage < 3; passage++) {
        r.remonteeApres = 0;
        await interne.remonterEntrants(r);
      }

      const partis = serveur.deposerDm.calls.allArgs().map(a => a[3]);
      expect(partis.filter(t => t === 'suivant').length).toBe(1);
      expect(interne.entrants.de('c1').map((e: any) => e.message.texte)).toEqual(['plante']);
      expect(r.messagesRelayes).toBe(1);
    });
  });

  // ══ Ce que le serveur confie à la radio ═════════════════════════════════════

  describe('message direct à émettre', () => {
    const sortant = { id: 'm1', contenu: 'Rendez-vous au PC', contact_pubkey_hex: 'a1b2c3' };

    it('n\'est ni réémis ni mis en échec quand le serveur refuse de le noter envoyé', async () => {
      const pilote = new PiloteMeshCore(fauxTransport());
      const emettre = spyOn(pilote, 'envoyerDm').and.resolveTo();
      const r = poser(pilote, 'MESHCORE');
      serveur.marquer.and.returnValues(refus(429), of({}));

      await interne.transmettre(r, sortant);
      await calme();
      // Le serveur, qui n'a rien noté, le présente encore aux cycles suivants.
      await interne.transmettre(r, sortant);
      await interne.transmettre(r, sortant);
      await calme();

      expect(emettre).toHaveBeenCalledTimes(1);
      expect(serveur.marquer.calls.allArgs().map(a => a[2])).toEqual(['ENVOYE']);

      // La confirmation, elle, est redite seule.
      r.emis.get('m1').apres = 0;
      interne.confirmerLesEmis(r);
      await calme();

      expect(emettre).toHaveBeenCalledTimes(1);
      expect(serveur.marquer.calls.allArgs().map(a => a[2])).toEqual(['ENVOYE', 'ENVOYE']);
      expect(r.emis.get('m1').confirmer).toBeNull();
      expect(r.messagesRelayes).toBe(1);
    });

    it('que la radio n\'a pas pris est mis en échec, et reste émettable', async () => {
      const pilote = new PiloteMeshCore(fauxTransport());
      spyOn(pilote, 'envoyerDm').and.rejectWith(new Error('La radio a refusé l\'envoi'));
      const r = poser(pilote, 'MESHCORE');
      serveur.marquer.and.returnValue(of({}));

      await interne.transmettre(r, sortant);

      expect(serveur.marquer).toHaveBeenCalledOnceWith('MESHCORE', 'm1', 'ECHEC', 'La radio a refusé l\'envoi');
      expect(r.emis.has('m1')).toBeFalse();
      expect(r.messagesRelayes).toBe(0);
    });

    it('confirmation refusée pour de bon : jamais réémis tant que la radio est relayée', async () => {
      const pilote = new PiloteMeshCore(fauxTransport());
      const emettre = spyOn(pilote, 'envoyerDm').and.resolveTo();
      const r = poser(pilote, 'MESHCORE');
      serveur.marquer.and.callFake(() => refus(404));

      await interne.transmettre(r, sortant);
      await calme();
      r.emis.get('m1').instant = 0;   // bien plus vieux que la mémoire des émissions
      interne.confirmerLesEmis(r);
      await interne.transmettre(r, sortant);

      expect(emettre).toHaveBeenCalledTimes(1);
      expect(serveur.marquer).toHaveBeenCalledTimes(1);
    });
  });

  describe('message de canal Meshtastic à émettre', () => {
    let pilote: PiloteMeshtastic;
    let emettre: jasmine.Spy;
    const plan = (isolee: boolean) => ({ isolee, correspondances: { crise: 'id-crise' } });

    beforeEach(() => {
      pilote = new PiloteMeshtastic(fauxTransport());
      pilote.canaux.set(1, 'Crise');
      emettre = spyOn(pilote, 'envoyerCanal').and.resolveTo();
    });

    it('n\'est émis qu\'une fois, même si le serveur refuse de le noter envoyé', async () => {
      const r = poser(pilote, 'MESHTASTIC', plan(false));
      serveur.aEnvoyerCanalMeshtastic.and.callFake(() => of([{ id: 'm1', contenu: 'Évacuation du quartier nord' }]));
      serveur.marquerCanalMeshtastic.and.callFake(() => refus(429));

      await interne.diffuserCanaux(r, pilote);
      await interne.diffuserCanaux(r, pilote);
      await interne.diffuserCanaux(r, pilote);

      expect(emettre).toHaveBeenCalledOnceWith(1, 'Évacuation du quartier nord');
      expect(r.messagesRelayes).toBe(1);
    });

    it('un seul passage à la fois par radio', async () => {
      const r = poser(pilote, 'MESHTASTIC', plan(false));
      let finir: () => void = () => undefined;
      emettre.and.returnValue(new Promise<void>(ok => { finir = ok; }));
      serveur.aEnvoyerCanalMeshtastic.and.callFake(() => of([{ id: 'm1', contenu: 'Consigne' }]));
      serveur.marquerCanalMeshtastic.and.returnValue(of({}));

      const premier = interne.diffuserCanaux(r, pilote);
      await calme();
      await interne.diffuserCanaux(r, pilote);   // pendant que la radio émet encore
      finir();
      await premier;

      expect(serveur.aEnvoyerCanalMeshtastic).toHaveBeenCalledTimes(1);
      expect(emettre).toHaveBeenCalledTimes(1);
    });

    it('découpé en morceaux du même identifiant : chaque morceau part, une fois', async () => {
      const r = poser(pilote, 'MESHTASTIC', plan(false));
      serveur.aEnvoyerCanalMeshtastic.and.callFake(() => of([
        { id: 'm1', contenu: 'Mairie : début' }, { id: 'm1', contenu: 'suite et fin' },
      ]));
      serveur.marquerCanalMeshtastic.and.returnValue(of({}));

      await interne.diffuserCanaux(r, pilote);
      await interne.diffuserCanaux(r, pilote);

      expect(emettre.calls.allArgs()).toEqual([[1, 'Mairie : début'], [1, 'suite et fin']]);
    });

    it('passerelle isolée : ce que la radio n\'a pas pu émettre est retenté, sans attendre le serveur', async () => {
      const r = poser(pilote, 'MESHTASTIC', plan(true));
      // Le serveur a noté la diffusion en confiant le message : il ne le présente plus.
      serveur.aEnvoyerCanalMeshtastic.and.returnValues(of([{ id: 'm1', contenu: 'Consigne de la mairie' }]), of([]), of([]));
      let essai = 0;
      emettre.and.callFake(async () => { if (essai++ === 0) { throw new Error('Liaison perdue'); } });

      await interne.diffuserCanaux(r, pilote);
      expect(r.messagesRelayes).toBe(0);
      expect(r.erreur).toBe('Liaison perdue');

      await interne.diffuserCanaux(r, pilote);
      await interne.diffuserCanaux(r, pilote);

      expect(emettre.calls.allArgs()).toEqual([[1, 'Consigne de la mairie'], [1, 'Consigne de la mairie']]);
      expect(r.messagesRelayes).toBe(1);
      expect(r.aReemettre).toEqual([]);
      expect(serveur.marquerCanalMeshtastic).not.toHaveBeenCalled();
    });
  });

  describe('paquet de canal MeshCore à émettre', () => {
    it('n\'est pas réémis quand le serveur refuse de le noter envoyé', async () => {
      const pilote = new PiloteMeshCore(fauxTransport());
      const emettre = spyOn(pilote, 'envoyerBrut').and.resolveTo(true);
      const r = poser(pilote, 'MESHCORE');
      serveur.aEnvoyerCanauxMeshCore.and.callFake(() => of([{ id: 'p1', contenu: 'Alerte', paquet_hex: '0a0b' }]));
      serveur.marquerCanalMeshCore.and.callFake(() => refus(500));

      await interne.diffuserCanauxMeshCore(r, pilote);
      await interne.diffuserCanauxMeshCore(r, pilote);

      expect(emettre).toHaveBeenCalledTimes(1);
      expect(serveur.marquerCanalMeshCore.calls.allArgs().every(a => a[2] === 'ENVOYE')).toBeTrue();
      expect(r.messagesRelayes).toBe(1);
    });
  });
});

describe('FileEntrantsRelais', () => {
  const base = () => `essai-file-relais-${Date.now()}-${Math.random()}`;
  const message = (texte: string): MessageRadio => ({ genre: 'DM', expediteur: 'a1b2c3', texte });

  it('retrouve après un rechargement ce qui n\'était pas parti, pour la bonne radio', async () => {
    const nom = base();
    const avant = new FileEntrantsRelais(nom);
    if (!avant.durable) { pending('pas de chiffrement dans ce navigateur'); }
    avant.ajouter('c1', message('parti'));
    avant.ajouter('c1', message('en attente'));
    avant.ajouter('c2', message('autre radio'));
    avant.retirer(avant.de('c1')[0]);
    await avant.repos();

    const apres = new FileEntrantsRelais(nom);
    expect(await apres.reprendre('c1')).toBe(1);
    expect(apres.de('c1').map(e => e.message.texte)).toEqual(['en attente']);
    expect(apres.de('c2')).toEqual([]);
    // Reprendre deux fois ne double rien.
    expect(await apres.reprendre('c1')).toBe(0);
    await apres.vider();
  });

  it('borne la file d\'une radio : les plus anciens tombent', async () => {
    const file = new FileEntrantsRelais(base());
    (file as any).coffre = null;   // en mémoire seulement : cinq cents écritures chiffrées n'apprennent rien ici
    let tombes = 0;
    for (let i = 0; i < FileEntrantsRelais.MAX + 2; i++) { tombes += file.ajouter('c1', message(`n° ${i}`)); }
    expect(tombes).toBe(2);
    expect(file.de('c1').length).toBe(FileEntrantsRelais.MAX);
    expect(file.de('c1')[0].message.texte).toBe('n° 2');
    await file.vider();
  });
});
