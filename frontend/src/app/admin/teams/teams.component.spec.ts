import { ComponentFixture, TestBed } from '@angular/core/testing';

import { TeamsComponent } from './teams.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { Team, TeamMission, rangEchelon } from '../../shared/models/team.model';
import { TeamService } from '../../services/team.service';
import { of, throwError } from 'rxjs';

describe('TeamsComponent', () => {
  let component: TeamsComponent;
  let fixture: ComponentFixture<TeamsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [TeamsComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(TeamsComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  /** Tri de l'arborescence de coordination (demande du 28/10/2026, ecrite le 11/11/2026).
   *
   * Sans ce tri, 127 equipes s'affichent dans l'ordre alphabetique et la Coordination
   * Nationale se retrouve entre deux departements. */
  describe('regle de l\'arbre', () => {
    it('une equipe que l\'on ne gere pas s\'ouvre en lecture seule', () => {
      component.selectedTeam = { id: 'r', name: 'Region', echelon: 'REGIONAL', peut_administrer: false } as unknown as Team;
      expect(component.lectureSeule).toBeTrue();
      component.selectedTeam = { id: 'd', name: 'Departement', echelon: 'DEPARTEMENTAL', peut_administrer: true } as unknown as Team;
      expect(component.lectureSeule).toBeFalse();
    });

    it('le bureau d\'une coordination s\'appelle ainsi, l\'encadrement d\'une equipe de terrain reste l\'encadrement', () => {
      component.selectedTeam = { id: 'd', name: 'Departement', echelon: 'DEPARTEMENTAL' } as unknown as Team;
      expect(component.libelleEncadrement).toBe('Bureau de la coordination');
      component.selectedTeam = { id: 't', name: 'Terrain', echelon: '' } as unknown as Team;
      expect(component.libelleEncadrement).toBe('Encadrement');
    });
  });

  describe('tri par echelon', () => {

    function equipe(nom: string, echelon: Team['echelon'], territoire = ''): Team {
      return {
        id: nom, name: nom, description: '', echelon, territoire_libelle: territoire,
        member_ids: [], assigned_crisis_ids: [], assigned_offer_ids: [],
        assigned_request_ids: [], assigned_information_ids: [], competence_ids: [],
        departements: [], communes: [], missions: [], color: '#000', leader: null,
      } as unknown as Team;
    }

    it('range du national au departemental, les equipes sans echelon en dernier', () => {
      component.teams = [
        equipe('Logistique', ''),
        equipe('Isere', 'DEPARTEMENTAL', 'Isere'),
        equipe('Nationale', 'NATIONAL', 'France'),
        equipe('ARA', 'REGIONAL', 'Auvergne-Rhone-Alpes'),
        equipe('Sud-Est', 'ZONE_DEFENSE', 'Sud-Est'),
      ];
      component.searchQuery = '';

      expect(component.filteredTeams.map(t => t.name)).toEqual([
        'Nationale', 'Sud-Est', 'ARA', 'Isere', 'Logistique',
      ]);
    });

    it('a echelon egal, le territoire departage', () => {
      component.teams = [
        equipe('b', 'DEPARTEMENTAL', 'Savoie'),
        equipe('a', 'DEPARTEMENTAL', 'Ain'),
      ];
      component.searchQuery = '';
      // Par LIBELLE et non par code : « 38 » ne dit rien a personne dans une liste.
      expect(component.filteredTeams.map(t => t.territoire_libelle)).toEqual(['Ain', 'Savoie']);
    });

    it('la recherche porte aussi sur le territoire', () => {
      component.teams = [
        equipe('Coordination Departementale', 'DEPARTEMENTAL', 'Isere'),
        equipe('Coordination Departementale bis', 'DEPARTEMENTAL', 'Savoie'),
      ];
      // Chercher « isere » doit trouver l'equipe : son nom ne contient pas le departement, et
      // c'est pourtant par departement qu'on la cherche.
      component.searchQuery = 'isere';
      expect(component.filteredTeams.length).toBe(1);
    });

    it('la recherche supporte une equipe sans description', () => {
      // Les 125 equipes de creer_arborescence_coordination n'ont pas de description (null) :
      // taper une lettre levait une TypeError qui figeait toute la page.
      const sansDescription = { ...equipe('Coordination Nationale', 'NATIONAL', 'France'), description: null } as unknown as Team;
      component.teams = [sansDescription, equipe("Equipe d'intervention Gier", '')];
      component.searchQuery = 'gier';
      expect(component.filteredTeams.map(t => t.name)).toEqual(["Equipe d'intervention Gier"]);
    });

    it('rangEchelon place une valeur inconnue avec les equipes sans echelon', () => {
      // Un echelon ajoute cote serveur et pas encore connu du frontend ne doit pas remonter en
      // tete par accident.
      expect(rangEchelon('INCONNU' as never)).toBe(rangEchelon(''));
      expect(rangEchelon(null)).toBe(rangEchelon(undefined));
      expect(rangEchelon('NATIONAL')).toBeLessThan(rangEchelon('DEPARTEMENTAL'));
    });
  });

  describe('encadrement', () => {

    it('estEncadrant lit la liste de l\'equipe selectionnee', () => {
      component.selectedTeam = { membres_encadrement: ['u1'] } as unknown as Team;
      expect(component.estEncadrant('u1')).toBeTrue();
      expect(component.estEncadrant('u2')).toBeFalse();
    });

    it('ne plante pas sans equipe selectionnee', () => {
      component.selectedTeam = null;
      expect(component.estEncadrant('u1')).toBeFalse();
    });
  });

  /** La fiche ne voit qu'une partie des crises, des ressources et des demandes (zone du
   * lecteur, types exclus). Un geste sur les demandes ne doit donc jamais renvoyer les deux
   * autres listes, ni oublier les demandes que l'ecran n'a pas su afficher. */
  describe('demandes de l\'equipe', () => {
    const equipe = (): Team & { missions: TeamMission[] } => ({
      id: 't1', name: 'Alpha',
      assigned_crisis_ids: ['c-hors-zone'], assigned_offer_ids: ['o-benevolat'],
      assigned_request_ids: ['r-visible', 'r-hors-zone'],
      // La projection locale ne connait que ce que l'ecran a charge.
      missions: [{ id: 'r-visible', kind: 'Request', titre: 'Visible' }],
    } as unknown as Team & { missions: TeamMission[] });

    it('valider la selection n\'envoie que la liste des demandes, complete', () => {
      const service = TestBed.inject(TeamService);
      const patch = spyOn(service, 'patch').and.returnValue(of({ ...equipe(), assigned_request_ids: [] } as Team));
      spyOn(component, 'reloadTeams');
      component.openAssign(equipe());
      component.toggleStagedRequest('r-nouvelle');

      component.validerSelectionDemandes();

      expect(patch).toHaveBeenCalledTimes(1);
      const corps = patch.calls.mostRecent().args[1];
      expect(Object.keys(corps)).toEqual(['assigned_request_ids']);
      expect([...(corps.assigned_request_ids ?? [])].sort()).toEqual(['r-hors-zone', 'r-nouvelle', 'r-visible']);
    });

    it('retirer une demande par la croix ne touche ni aux crises ni aux ressources', () => {
      const service = TestBed.inject(TeamService);
      const patch = spyOn(service, 'patch').and.returnValue(of(equipe() as Team));
      spyOn(component, 'reloadTeams');
      component.selectedTeam = equipe();

      component.toggleMission('r-visible', 'Request', 'Visible');

      expect(patch.calls.mostRecent().args[1]).toEqual({ assigned_request_ids: ['r-hors-zone'] });
    });
  });

  describe('membres de l\'equipe', () => {
    const equipe = () => ({ id: 't1', name: 'Alpha', member_ids: ['u1'], missions: [] } as unknown as Team & { missions: TeamMission[] });

    it('retire une personne par l\'action unitaire, sans renvoyer la liste', () => {
      const service = TestBed.inject(TeamService);
      const retirer = spyOn(service, 'retirerMembres').and.returnValue(of({ ...equipe(), member_ids: [] } as unknown as Team));
      const patch = spyOn(service, 'patch');
      spyOn(component, 'reloadTeams');
      component.selectedTeam = equipe();

      component.toggleMember('u1');

      expect(retirer).toHaveBeenCalledOnceWith('t1', ['u1']);
      expect(patch).not.toHaveBeenCalled();
      expect(component.selectedTeam!.member_ids).toEqual([]);
    });

    it('ajoute en repartant de la liste du serveur, pas de celle de la fiche ouverte', () => {
      const service = TestBed.inject(TeamService);
      // Un collegue a ajoute u2 depuis l'ouverture de la fiche.
      spyOn(service, 'getById').and.returnValue(of({ ...equipe(), member_ids: ['u1', 'u2'] } as unknown as Team));
      const patch = spyOn(service, 'patch').and.returnValue(of({ ...equipe(), member_ids: ['u1', 'u2', 'u3'] } as unknown as Team));
      spyOn(component, 'reloadTeams');
      component.selectedTeam = equipe();

      component.toggleMember('u3');

      expect(patch.calls.mostRecent().args[1]).toEqual({ member_ids: ['u1', 'u2', 'u3'] });
    });

    it('affiche le refus du serveur au lieu de rester muet', () => {
      const service = TestBed.inject(TeamService);
      spyOn(service, 'retirerMembres').and.returnValue(
        throwError(() => ({ status: 403, error: { error: 'Équipe gérée par le niveau au-dessus.' } })));
      component.selectedTeam = equipe();

      component.toggleMember('u1');

      expect(component.errorMessage).toBe('Équipe gérée par le niveau au-dessus.');
    });
  });
});
