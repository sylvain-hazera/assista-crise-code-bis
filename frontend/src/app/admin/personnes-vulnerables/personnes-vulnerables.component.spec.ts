import { ComponentFixture, TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';

import { PersonnesVulnerablesComponent, messageCoffre } from './personnes-vulnerables.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { EtatRegistreVulnerables } from '../../shared/models/habilitation-registre.model';
import { EtatRattachement, ExpositionRegistre, PersonneVulnerable } from '../../shared/models/vulnerabilite.model';

/**
 * Édition PDF du registre des personnes vulnérables : l'annexe nominative du plan communal de
 * sauvegarde. Elle ne se propose qu'à qui tient le registre, et jamais sans confirmation.
 */
describe('PersonnesVulnerablesComponent — édition du registre', () => {
  let fixture: ComponentFixture<PersonnesVulnerablesComponent>;
  let http: HttpTestingController;
  const api = environment.apiUrl;

  const ETAT: EtatRegistreVulnerables = {
    institution: 'i1', institution_nom: 'Mairie de Saint-Chamond', habilitation: null,
    a_un_titre: true, lecture_seule_administrateur: false, engagement_signe: true,
    engagement_a_signer: false, engagement_signe_le: '2026-11-01T10:00:00Z',
    engagement_version_signee: '2026-10', engagement_version_courante: '2026-10',
    texte_engagement: '', rappel_bandeau: 'Secret professionnel.', peut_designer: false,
  };

  function fiche(id: string, commune: string): PersonneVulnerable {
    return {
      id, institution_declarante: 'i1', commune_code: commune, nom: 'Exemple', prenom: 'Jeanne',
      adresse: '1 rue du Test', categorie_ids: [], mode_consentement: 'VOLONTAIRE', actif: true,
      date_creation: '2026-11-01T10:00:00Z', date_maj: '2026-11-01T10:00:00Z',
    } as PersonneVulnerable;
  }

  function demarrer(etat: Partial<EtatRegistreVulnerables>, fiches: PersonneVulnerable[]) {
    fixture = TestBed.createComponent(PersonnesVulnerablesComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/habilitations-registre-vulnerables/mon-etat/`).flush({ ...ETAT, ...etat });
    http.expectOne(`${api}/personnes-vulnerables/`).flush(fiches);
    // Qui tient le registre voit aussi où en est le rattachement aux adresses (une seule commune).
    http.match(r => r.url === `${api}/personnes-vulnerables/rattachement/`).forEach(r => r.flush(rattachement));
    http.match(r => r.url === `${api}/personnes-vulnerables/exposition/`).forEach(r => r.flush(exposition));
    fixture.detectChanges();
  }
  let rattachement: EtatRattachement = { releve_disponible: true, fiches: 1, rattachees: 1, exactes: 0, a_rattacher: [] };
  let exposition: ExpositionRegistre = { seuils: {}, degats: {}, non_situees: 0 };

  const boutonEdition = (): HTMLButtonElement | null =>
    Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(b => b.textContent!.includes('Éditer le registre')) ?? null;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [PersonnesVulnerablesComponent], providers: fournisseursDeTest() });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('propose l’édition à qui tient le registre, et la demande au serveur après confirmation', () => {
    demarrer({}, [fiche('p1', '42207')]);
    spyOn(window, 'confirm').and.returnValue(true);
    spyOn(URL, 'createObjectURL').and.returnValue('blob:essai');
    spyOn(URL, 'revokeObjectURL');

    boutonEdition()!.click();

    const requete = http.expectOne(r => r.url === `${api}/personnes-vulnerables/pdf/`);
    expect(requete.request.params.get('commune_code')).toBe('42207');
    expect(requete.request.responseType).toBe('blob');
    requete.flush(new Blob(['%PDF'], { type: 'application/pdf' }));
    expect(URL.createObjectURL).toHaveBeenCalled();
    expect(fixture.componentInstance.editionEnCours).toBeFalse();
  });

  it('ne demande rien au serveur si la personne renonce devant le rappel du secret', () => {
    demarrer({}, [fiche('p1', '42207')]);
    const confirmer = spyOn(window, 'confirm').and.returnValue(false);

    boutonEdition()!.click();

    expect(confirmer.calls.mostRecent().args[0]).toContain('secret professionnel');
    http.expectNone(r => r.url === `${api}/personnes-vulnerables/pdf/`);
  });

  it('ne propose pas l’édition à la lecture d’exploitation de l’administrateur', () => {
    demarrer({ lecture_seule_administrateur: true }, [fiche('p1', '42207')]);

    expect(boutonEdition()).toBeNull();
  });

  it('fait choisir la commune quand le registre tenu par délégation en couvre plusieurs', () => {
    demarrer({}, [fiche('p1', '42207'), fiche('p2', '42218')]);
    const confirmer = spyOn(window, 'confirm').and.returnValue(true);
    spyOn(URL, 'createObjectURL').and.returnValue('blob:essai');
    spyOn(URL, 'revokeObjectURL');

    boutonEdition()!.click();
    expect(confirmer).not.toHaveBeenCalled();
    expect(fixture.componentInstance.errorMessage).toContain('Choisissez la commune');
    http.expectNone(r => r.url === `${api}/personnes-vulnerables/pdf/`);

    fixture.componentInstance.communeAImprimer = '42218';
    boutonEdition()!.click();
    const requete = http.expectOne(r => r.url === `${api}/personnes-vulnerables/pdf/`);
    expect(requete.request.params.get('commune_code')).toBe('42218');
    requete.flush(new Blob(['%PDF'], { type: 'application/pdf' }));
  });

  describe('rattachement aux adresses de la commune', () => {
    beforeEach(() => {
      rattachement = { releve_disponible: true, fiches: 2, rattachees: 1, exactes: 1, a_rattacher: [
        { id: 'p2', nom: 'Jeanne Exemple', adresse: '3 chemin du Moulin', lien_perdu: false,
          propositions: [{ ban_id: 'b3', adresse: '3 Chemin du Moulin 42400 Saint-Chamond', exacte: true }] }] };
      exposition = { seuils: { p1: 1.5 }, degats: { p1: 'Dégâts forts' }, non_situees: 1 };
    });
    afterEach(() => {
      rattachement = { releve_disponible: true, fiches: 1, rattachees: 1, exactes: 0, a_rattacher: [] };
      exposition = { seuils: {}, degats: {}, non_situees: 0 };
    });

    it('dit combien de fiches sont rattachées, et ce que le lien apprend de chacune', () => {
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207')]);
      const page = (fixture.nativeElement as HTMLElement).textContent!;

      expect(page).toContain('1 fiche sur 2');
      expect(page).toContain('eau dès 1,5 m (simulation) — dégâts forts');
      expect(fixture.nativeElement.querySelectorAll('.lien-adresse').length).toBe(1);
    });

    it('rattache une fiche avec la réponse du serveur, sans relire le registre ni rouvrir les autres fiches', () => {
      rattachement = { releve_disponible: true, fiches: 3, rattachees: 1, exactes: 1, a_rattacher: [
        { id: 'p2', nom: 'Jeanne Exemple', adresse: '3 chemin du Moulin', lien_perdu: false,
          propositions: [{ ban_id: 'b3', adresse: '3 Chemin du Moulin 42400 Saint-Chamond', exacte: true }] },
        { id: 'p3', nom: 'Jean Exemple', adresse: 'le moulin', lien_perdu: false, propositions: [] }] };
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207'), fiche('p3', '42207')]);
      const composant = fixture.componentInstance;

      composant.rattacher('p2', 'b3');
      const requete = http.expectOne(`${api}/personnes-vulnerables/p2/rattacher/`);
      expect(requete.request.body).toEqual({ ban_id: 'b3' });
      requete.flush({ ...fiche('p2', '42207'), adresse_ban_id: 'b3' });

      // Chaque relecture ferait rouvrir tout le registre au coffre, dont les lectures sont
      // comptées par heure pour toutes les collectivités : aucune ne part.
      http.expectNone(`${api}/personnes-vulnerables/`);
      http.expectNone(r => r.url === `${api}/personnes-vulnerables/rattachement/`);
      http.expectNone(r => r.url === `${api}/personnes-vulnerables/exposition/`);
      expect(composant.personnes.find(p => p.id === 'p2')!.adresse_ban_id).toBe('b3');
      expect(composant.rattachement!.rattachees).toBe(2);
      expect(composant.rattachement!.exactes).toBe(0);
      expect(composant.rattachement!.a_rattacher.map(f => f.id)).toEqual(['p3']);
    });

    it('après la dernière fiche rattachée, relit une fois l’état et l’exposition', () => {
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207')]);

      fixture.componentInstance.rattacher('p2', 'b3');
      http.expectOne(`${api}/personnes-vulnerables/p2/rattacher/`).flush({ ...fiche('p2', '42207'), adresse_ban_id: 'b3' });

      http.expectNone(`${api}/personnes-vulnerables/`);
      http.expectOne(r => r.url === `${api}/personnes-vulnerables/rattachement/`).flush({ ...rattachement, rattachees: 2, exactes: 0, a_rattacher: [] });
      http.expectOne(r => r.url === `${api}/personnes-vulnerables/exposition/`).flush(exposition);
    });

    it('rattache toutes les identiques d’un coup : l’état vient de la réponse, la liste est relue une fois', () => {
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207')]);
      const composant = fixture.componentInstance;

      composant.rattacherExactes();
      http.expectOne(`${api}/personnes-vulnerables/rattacher-exactes/`).flush({ ...rattachement, rattachees: 2, a_rattacher: [] });
      http.expectOne(`${api}/personnes-vulnerables/`).flush([fiche('p1', '42207'), fiche('p2', '42207')]);
      http.expectNone(r => r.url === `${api}/personnes-vulnerables/rattachement/`);
      http.expectOne(r => r.url === `${api}/personnes-vulnerables/exposition/`).flush(exposition);
      expect(composant.rattachement!.a_rattacher).toEqual([]);
    });

    it('une fiche enregistrée ou radiée met la liste à jour sans la relire', () => {
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207')]);
      const composant = fixture.componentInstance;

      composant.onSaved({ ...fiche('p1', '42207'), adresse: '9 rue Neuve' });
      http.expectNone(`${api}/personnes-vulnerables/`);
      http.expectOne(r => r.url === `${api}/personnes-vulnerables/rattachement/`).flush(rattachement);
      http.expectNone(r => r.url === `${api}/personnes-vulnerables/exposition/`);
      expect(composant.personnes.find(p => p.id === 'p1')!.adresse).toBe('9 rue Neuve');
      // L'ancien niveau d'eau ne reste pas affiché pour une adresse qui a changé.
      expect(composant.situation(composant.personnes.find(p => p.id === 'p1')!)).toBe('');

      spyOn(window, 'confirm').and.returnValue(true);
      composant.radierPersonne(fiche('p2', '42207'), new Event('click'));
      http.expectOne(r => r.method === 'DELETE' && r.url === `${api}/personnes-vulnerables/p2/`).flush(null);
      http.expectNone(`${api}/personnes-vulnerables/`);
      expect(composant.personnes.map(p => p.id)).toEqual(['p1']);
      expect(composant.rattachement!.a_rattacher).toEqual([]);
      expect(composant.rattachement!.fiches).toBe(1);
    });

    it('dit que le plafond de lecture est atteint au lieu de garder l’ancien état sans rien dire', () => {
      demarrer({}, [{ ...fiche('p1', '42207'), adresse_ban_id: 'b1' }, fiche('p2', '42207')]);

      fixture.componentInstance.rattacher('p2', 'b3');
      http.expectOne(`${api}/personnes-vulnerables/p2/rattacher/`).flush(
        { detail: 'Plafond de lecture des données protégées atteint.' }, { status: 429, statusText: 'Too Many Requests' });

      expect(fixture.componentInstance.errorMessage).toContain('Plafond de lecture');
    });

    it('ne demande rien de tout cela pour la lecture d’exploitation de l’administrateur', () => {
      demarrer({ lecture_seule_administrateur: true }, [fiche('p1', '42207')]);

      expect(fixture.componentInstance.rattachement).toBeNull();
    });
  });
});

describe('messageCoffre', () => {
  it('reprend le message du serveur quand le coffre refuse ou manque', () => {
    expect(messageCoffre({ status: 429, error: { detail: 'Réessayez dans 12 min.' } })).toBe('Réessayez dans 12 min.');
    expect(messageCoffre({ status: 503, error: null })).toContain('PDF imprimé');
    expect(messageCoffre({ status: 429, error: new Blob() })).toContain('Plafond');
  });

  it("laisse les autres erreurs au message de l'écran", () => {
    expect(messageCoffre({ status: 403, error: { detail: 'non' } })).toBeNull();
    expect(messageCoffre({ status: 500 })).toBeNull();
  });
});
