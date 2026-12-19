import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';

import { MeshcoreAdministrationComponent } from './meshcore-administration.component';
import { environment } from '../../../environments/environment';

const API = environment.apiUrl;

/** Un répéteur MeshCore réclamé, preuve faite. */
const VERIFIE = {
  id: 'r1', node_num: null, pubkey_hex: 'ab'.repeat(32), protocole: 'MESHCORE',
  institution: 'i1', institution_nom: 'Mairie', utilisateur: null, utilisateur_nom: null,
  responsable: 'Mairie de Saint-Pierre', libelle: 'Répéteur du piton', note: '',
  moyen_admin: 'MOT_DE_PASSE', moyen_admin_libelle: "Mot de passe d'administration",
  compagnon_meshcore: 'c1', statut_preuve: 'VERIFIEE', statut_preuve_libelle: 'Contrôle démontré',
  preuve_faite: true, date_verification: '2026-11-10T10:00:00Z', erreur_verification: '',
};

/** Le même, sans preuve : toute écriture doit être refusée AVANT le clic. */
const SANS_PREUVE = {
  ...VERIFIE, id: 'r2', pubkey_hex: 'cd'.repeat(32), libelle: 'Répéteur douteux',
  statut_preuve: 'NON_VERIFIE', statut_preuve_libelle: 'Pas encore vérifiée', preuve_faite: false,
};

/** Un rattachement Meshtastic : la même table le porte, cette page ne doit pas l'afficher. */
const MESHTASTIC = {
  ...VERIFIE, id: 'r3', node_num: 0x1234, pubkey_hex: '', protocole: 'MESHTASTIC',
  libelle: 'Nœud Meshtastic', moyen_admin: 'AUCUN',
};

describe('MeshcoreAdministrationComponent', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [MeshcoreAdministrationComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  function demarrer(rattachements: any[] = [VERIFIE], taches: any[] = [], contacts: any[] = []) {
    const fixture = TestBed.createComponent(MeshcoreAdministrationComponent);
    fixture.detectChanges();
    http.expectOne(`${API}/contacts-meshcore/`).flush(contacts);
    http.expectOne(`${API}/rattachements-noeuds-radio/`).flush(rattachements);
    http.expectOne(`${API}/compagnons-meshcore/`).flush([
      { id: 'c1', nom: 'Companion mairie', actif: true },
      { id: 'c2', nom: 'Companion retire', actif: false },
    ]);
    http.expectOne(`${API}/taches-admin-meshcore/`).flush(taches);
    fixture.detectChanges();
    return fixture;
  }

  it('ne montre que les répéteurs MeshCore, pas les nœuds Meshtastic', () => {
    // La même table porte les deux : un nœud Meshtastic s'administre depuis sa propre page et
    // par un tout autre mécanisme.
    const fixture = demarrer([VERIFIE, MESHTASTIC]);
    expect(fixture.componentInstance.rattachements.map(r => r.id)).toEqual(['r1']);
  });

  it('ne propose que les companions actifs', () => {
    const fixture = demarrer();
    expect(fixture.componentInstance.companions.map(c => c.id)).toEqual(['c1']);
  });

  it('refuse une écriture AVANT le clic quand la preuve n\'est pas faite', () => {
    // Le serveur refuserait de toute façon ; le dire avant évite de le faire découvrir par un
    // 403 trois minutes plus tard.
    const fixture = demarrer([SANS_PREUVE]);
    const composant = fixture.componentInstance;
    composant.operation.rattachement = 'r2';
    composant.operation.type = 'REDEMARRER';
    expect(composant.ecritureImpossible).toBeTrue();

    // Une lecture, en revanche, reste possible : relever un statut n'est pas un acte matériel.
    composant.operation.type = 'LIRE_STATUT';
    expect(composant.ecritureImpossible).toBeFalse();
  });

  it('une écriture passe quand la preuve est faite', () => {
    const fixture = demarrer([VERIFIE]);
    const composant = fixture.componentInstance;
    composant.operation.rattachement = 'r1';
    composant.operation.type = 'REDEMARRER';
    expect(composant.ecritureImpossible).toBeFalse();
  });

  it('l\'essai radio envoie les cinq paramètres, délai de retour compris', () => {
    const fixture = demarrer();
    const composant = fixture.componentInstance;
    composant.operation.rattachement = 'r1';
    composant.operation.type = 'RADIO_TEMPORAIRE';
    composant.operation.frequence_mhz = 869.4625;
    composant.operation.minutes = 5;
    composant.lancer();

    const envoi = http.expectOne(`${API}/taches-admin-meshcore/`);
    expect(envoi.request.body.compagnon).toBe('c1');
    expect(envoi.request.body.pubkey_cible).toBe(VERIFIE.pubkey_hex);
    expect(envoi.request.body.parametres).toEqual({
      frequence_mhz: 869.4625, bande_khz: 250, facteur_etalement: 11,
      taux_codage: 5, minutes: 5,
    });
    envoi.flush({});
    http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
  });

  it('une lecture n\'envoie aucun paramètre', () => {
    const fixture = demarrer();
    fixture.componentInstance.operation.rattachement = 'r1';
    fixture.componentInstance.operation.type = 'LIRE_VOISINS';
    fixture.componentInstance.lancer();

    const envoi = http.expectOne(`${API}/taches-admin-meshcore/`);
    expect(envoi.request.body.parametres).toBeNull();
    envoi.flush({});
    http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
  });

  it('la voie ACL n\'envoie pas de mot de passe', () => {
    // Le serveur refuse les deux à la fois : la clé du companion suffit, le répéteur la
    // reconnaît par son ACL.
    const fixture = demarrer();
    const composant = fixture.componentInstance;
    composant.reclamation.pubkey_hex = 'EF'.repeat(32);
    composant.reclamation.moyen_admin = 'ACL';
    composant.reclamation.mot_de_passe = 'residu-de-saisie';
    composant.reclamation.compagnon_meshcore = 'c1';
    composant.reclamerSelection();

    const envoi = http.expectOne(`${API}/rattachements-noeuds-radio/`);
    expect(envoi.request.body.moyen_admin).toBe('ACL');
    expect(envoi.request.body.mot_de_passe).toBe('');
    // La clé est normalisée en minuscules : le serveur compare des minuscules.
    expect(envoi.request.body.pubkey_hex).toBe('ef'.repeat(32));
    envoi.flush({ id: 'r9' });
    http.expectOne(`${API}/rattachements-noeuds-radio/r9/verifier/`).flush({});

    http.expectOne(`${API}/rattachements-noeuds-radio/`).flush([VERIFIE]);
    http.expectOne(`${API}/compagnons-meshcore/`).flush([]);
    http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
  });

  it('la vérification est relançable et relit l\'état ensuite', () => {
    const fixture = demarrer([SANS_PREUVE]);
    fixture.componentInstance.verifier(SANS_PREUVE as any);

    http.expectOne(`${API}/rattachements-noeuds-radio/r2/verifier/`).flush({});
    http.expectOne(`${API}/rattachements-noeuds-radio/`).flush([{ ...SANS_PREUVE, statut_preuve: 'EN_ATTENTE' }]);
    http.expectOne(`${API}/compagnons-meshcore/`).flush([]);
    http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
    expect(fixture.componentInstance.rattachements[0].statut_preuve).toBe('EN_ATTENTE');
  });

  it('affiche le message du serveur, qui dit la vraie raison', () => {
    const fixture = demarrer();
    const composant = fixture.componentInstance;
    composant.operation.rattachement = 'r1';
    composant.operation.type = 'DEFINIR_REGLAGE';
    composant.operation.cle = 'prv.key';
    composant.operation.valeur = 'x';
    composant.lancer();

    http.expectOne(`${API}/taches-admin-meshcore/`).flush(
      { cle: ["Change l'identité du nœud : son trafic passé devient indéchiffrable."] },
      { status: 400, statusText: 'Bad Request' },
    );
    expect(composant.erreurOperation).toContain("identité du nœud");
  });

  it('une réponse illisible est affichée telle quelle, pas masquée', () => {
    // C'est souvent là qu'est l'indice quand le pont rend autre chose que du JSON.
    const fixture = demarrer();
    expect(fixture.componentInstance.reponseLisible(
      { reponse: 'pas du json' } as any,
    )).toBe('pas du json');
    expect(fixture.componentInstance.reponseLisible(
      { reponse: '{"a":1}' } as any,
    )).toContain('"a": 1');
  });

  describe('flotte et nœud local (19/11/2026)', () => {
    const tache = (pubkey: string, type: string, statut: string, reponse: unknown, quand: string, erreur: string | null = null) => ({
      id: type + quand, compagnon: 'c1', pubkey_cible: pubkey, type_tache: type, statut, tentatives: 1,
      reponse: reponse === null ? null : JSON.stringify(reponse), erreur, date_creation: quand, date_reponse: quand,
    });

    it("résume le dernier état connu de chaque répéteur", () => {
      const p = VERIFIE.pubkey_hex;
      const fixture = demarrer([VERIFIE], [
        tache(p, 'LIRE_STATUT', 'TERMINEE', { bat: 3400, uptime: 7200, noise_floor: -112 }, '2026-11-19T10:00:00Z'),
        tache(p, 'LIRE_STATUT', 'TERMINEE', { bat: 4100, uptime: 3600, noise_floor: -110 }, '2026-11-18T10:00:00Z'),
        tache(p, 'LIRE_VERSION', 'TERMINEE', { commande: 'ver', reponse: 'v1.10.0' }, '2026-11-19T10:01:00Z'),
        tache(p, 'LIRE_HORLOGE', 'ECHEC', null, '2026-11-19T10:02:00Z', 'Aucune réponse du répéteur.'),
      ]);
      const [ligne] = fixture.componentInstance.flotte;
      expect(ligne.batterieV).toBe(3.4);                 // le plus récent, en volts
      expect(ligne.enServiceH).toBe(2);
      expect(ligne.bruitDbm).toBe(-112);
      expect(ligne.version).toBe('v1.10.0');
      expect(ligne.horloge).toBeNull();
      expect(ligne.derniereErreur).toBe('Aucune réponse du répéteur.');
    });

    it("relève la flotte : version et horloge seulement là où la preuve est faite", () => {
      const fixture = demarrer([VERIFIE, SANS_PREUVE]);
      fixture.componentInstance.releverLaFlotte();
      const requetes = http.match(`${API}/taches-admin-meshcore/`).filter(r => r.request.method === 'POST');
      const types = (pubkey: string) => requetes.filter(r => r.request.body.pubkey_cible === pubkey)
        .map(r => r.request.body.type_tache).sort();
      expect(types(VERIFIE.pubkey_hex)).toEqual(['LIRE_HORLOGE', 'LIRE_STATUT', 'LIRE_TELEMETRIE', 'LIRE_VERSION']);
      expect(types(SANS_PREUVE.pubkey_hex)).toEqual(['LIRE_STATUT', 'LIRE_TELEMETRIE']);
      requetes.forEach(r => r.flush({}));
      http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
      expect(fixture.componentInstance.messageFlotte).toContain('6 relevés mis en file');
    });

    it("une opération locale part sans clé visée, le serveur la déduit de la passerelle", () => {
      const fixture = demarrer();
      const c = fixture.componentInstance;
      c.locale.compagnon = 'c1';
      c.locale.type = 'LOCAL_NOM';
      c.locale.nom = '  Mairie-GW ';
      c.lancerLocale();
      const req = http.expectOne(r => r.method === 'POST' && r.url === `${API}/taches-admin-meshcore/`);
      expect(req.request.body).toEqual({ compagnon: 'c1', type_tache: 'LOCAL_NOM', parametres: { nom: 'Mairie-GW' } });
      req.flush({});
      http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
    });
  });

  describe('sans connaître la clé du répéteur', () => {
    const SH2 = { id: 'k1', compagnon: 'c1', compagnon_nom: 'Companion mairie', pubkey_hex: 'ef'.repeat(32),
                  nom: 'FR33BORD-SH2', type_contact: 'REPEATER', dernier_advert: '2026-12-19T10:00:00Z' };
    const AMI = { ...SH2, id: 'k2', pubkey_hex: 'ab'.repeat(32), nom: 'Déjà réclamé' };
    const PERSONNE = { ...SH2, id: 'k3', pubkey_hex: '12'.repeat(32), nom: 'Un téléphone', type_contact: 'COMPANION' };

    it('propose les répéteurs entendus, sans ceux déjà réclamés ni les téléphones', () => {
      const fixture = demarrer([VERIFIE], [], [SH2, AMI, PERSONNE]);
      expect(fixture.componentInstance.repeteursEntendus.map(c => c.nom)).toEqual(['FR33BORD-SH2']);
    });

    const RELAIS2 = { ...SH2, id: 'k4', compagnon: 'c9', compagnon_nom: 'Passerelle voisine',
                      pubkey_hex: '34'.repeat(32), nom: 'Relais du clocher' };

    it('plusieurs répéteurs cochés s\'ajoutent d\'un coup, chacun par la passerelle qui l\'entend', () => {
      const fixture = demarrer([], [], [SH2, RELAIS2]);
      const composant = fixture.componentInstance;
      composant.cocherEntendus(true);
      expect(composant.nombreAReclamer).toBe(2);
      // La passerelle voisine n'est pas à nous : la passerelle par défaut est exigée.
      composant.reclamerSelection();
      expect(composant.erreurReclamation).toContain('choisissez la passerelle');

      composant.reclamation.compagnon_meshcore = 'c1';
      composant.reclamerSelection();
      const premier = http.expectOne(`${API}/rattachements-noeuds-radio/`);
      expect(premier.request.body).toEqual(jasmine.objectContaining(
        { pubkey_hex: SH2.pubkey_hex, libelle: 'FR33BORD-SH2', compagnon_meshcore: 'c1', moyen_admin: 'ACL' }));
      premier.flush({ id: 'r8' });
      http.expectOne(`${API}/rattachements-noeuds-radio/r8/verifier/`).flush({});
      const second = http.expectOne(`${API}/rattachements-noeuds-radio/`);
      expect(second.request.body.libelle).toBe('Relais du clocher');
      second.flush({ id: 'r9' });
      http.expectOne(`${API}/rattachements-noeuds-radio/r9/verifier/`).flush({});
      http.expectOne(`${API}/rattachements-noeuds-radio/`).flush([]);
      http.expectOne(`${API}/compagnons-meshcore/`).flush([]);
      http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
      expect(composant.bilanReclamation).toContain('2 répéteur(s) ajouté(s)');
      expect(composant.selectionEntendus.size).toBe(0);
    });

    it('la passerelle choisie l\'emporte, même sur un répéteur qu\'elle n\'a jamais entendu', () => {
      // Olivier branche sa passerelle pour administrer ses répéteurs : elle ne les a jamais
      // entendus, mais sa clé est dans leur ACL.
      const fixture = demarrer([], [], [SH2]);
      const composant = fixture.componentInstance;
      composant.companions = [...composant.companions, { id: 'c7', nom: 'Passerelle Olivier', actif: true } as any];
      composant.reclamation.compagnon_meshcore = 'c7';
      composant.reclamation.pubkey_hex = '56'.repeat(32) + '  Relais Olivier\n' + '78'.repeat(32);
      composant.basculerEntendu(SH2.pubkey_hex);
      expect(composant.nombreAReclamer).toBe(3);
      composant.reclamerSelection();
      const corps: any[] = [];
      for (const id of ['r1', 'r2', 'r3']) {
        const req = http.expectOne(`${API}/rattachements-noeuds-radio/`);
        corps.push(req.request.body);
        req.flush({ id });
        http.expectOne(`${API}/rattachements-noeuds-radio/${id}/verifier/`).flush({});
      }
      expect(corps.map(c => c.compagnon_meshcore)).toEqual(['c7', 'c7', 'c7']);
      expect(corps[1]).toEqual(jasmine.objectContaining({ pubkey_hex: '56'.repeat(32), libelle: 'Relais Olivier' }));
      http.expectOne(`${API}/rattachements-noeuds-radio/`).flush([]);
      http.expectOne(`${API}/compagnons-meshcore/`).flush([]);
      http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
    });

    it('une clé incomplète est refusée avant tout envoi', () => {
      const fixture = demarrer();
      const composant = fixture.componentInstance;
      composant.reclamation.compagnon_meshcore = 'c1';
      composant.reclamation.pubkey_hex = 'abcd1234';
      composant.reclamerSelection();
      expect(composant.erreurReclamation).toContain('Clé incomplète');
    });

    it('le filtre limite ce que « Tout cocher » coche', () => {
      const fixture = demarrer([], [], [SH2, RELAIS2]);
      const composant = fixture.componentInstance;
      composant.filtreEntendus = 'clocher';
      composant.cocherEntendus(true);
      expect([...composant.selectionEntendus]).toEqual([RELAIS2.pubkey_hex]);
    });

    it('« Mettre à l\'heure » met en file un clock sync par la passerelle du répéteur', () => {
      const fixture = demarrer();
      fixture.componentInstance.horloge(VERIFIE as any, 'SYNCHRO_HORLOGE');
      const req = http.expectOne(`${API}/taches-admin-meshcore/`);
      expect(req.request.body).toEqual(jasmine.objectContaining(
        { compagnon: 'c1', pubkey_cible: VERIFIE.pubkey_hex, type_tache: 'SYNCHRO_HORLOGE' }));
      req.flush({});
      http.expectOne(`${API}/taches-admin-meshcore/`).flush([]);
      expect(fixture.componentInstance.messageHorloge).toContain('Mise à l');
    });
  });

  it('arrive depuis la page Passerelles avec les répéteurs déjà cochés', () => {
    const cles = ['ef'.repeat(32), '34'.repeat(32), 'ab'.repeat(32)];
    (TestBed.inject(ActivatedRoute) as any).snapshot = { queryParamMap: convertToParamMap({ repeteurs: cles.join(',') }) };
    const fixture = demarrer([VERIFIE], [], [
      { id: 'k1', compagnon: 'c1', pubkey_hex: cles[0], nom: 'FR33BORD-SH2', type_contact: 'REPEATER' },
      { id: 'k2', compagnon: 'c1', pubkey_hex: cles[1], nom: 'Relais', type_contact: 'REPEATER' },
    ]);
    const composant = fixture.componentInstance;
    expect([...composant.selectionEntendus].sort()).toEqual([cles[0], cles[1]].sort());
    // Le troisième (ab…) est déjà réclamé : on le dit au lieu de le proposer.
    expect(composant.bilanReclamation).toContain('1 répéteur(s) déjà dans votre liste');
  });
});
