import { ComponentFixture, TestBed } from '@angular/core/testing';
import { CanActivateFn, provideRouter } from '@angular/router';

import { AdminSidebarComponent } from './admin-sidebar.component';
import { AuthService } from '../../../auth/services/auth.service';
import { UserRole } from '../../../shared/models/user.model';
import { ESSENTIELS_NAV, GROUPES_NAV, NAV_ITEMS, SOUS_GROUPES_NAV } from '../admin-nav.config';
import { ADMIN_ROUTES } from '../../../admin/admin.routes';
import {
  accountValidationGuard, adminPlateformeGuard, institutionalEffectiveGuard, sysAdminGuard, vulnerabilitesGuard, autoriteLocaleGuard,
  membresAssociationGuard, revueDroitsGuard, alertesAutomatiquesGuard, campagnesGuard, radioGuard, institutionnelOuBureauGuard, parcRadioGuard,
} from '../../../core/guards/admin.guard';

describe('AdminSidebarComponent', () => {
  let component: AdminSidebarComponent;
  let fixture: ComponentFixture<AdminSidebarComponent>;
  let auth: jasmine.SpyObj<AuthService>;

  const item = (label: string) => NAV_ITEMS.find(i => i.label === label)!;

  beforeEach(async () => {
    // Les replis enregistrés par un essai ne doivent pas déborder sur le suivant.
    localStorage.removeItem('admin-sidebar-groupes-choisis');
    localStorage.removeItem('admin-sidebar-sous-groupes-ouverts');
    auth = jasmine.createSpyObj<AuthService>('AuthService', [
      'isSysAdmin', 'isAdminPlateforme', 'getEffectiveRole', 'isAutoriteLocaleCommunale', 'getCurrentUser', 'isInstitutionalEffective',
    ]);
    auth.isSysAdmin.and.returnValue(false);
    auth.isAdminPlateforme.and.returnValue(false);
    auth.getEffectiveRole.and.returnValue(UserRole.SIMPLE_USER);
    auth.isAutoriteLocaleCommunale.and.returnValue(false);
    auth.getCurrentUser.and.returnValue(null);
    auth.isInstitutionalEffective.and.returnValue(false);

    await TestBed.configureTestingModule({
      imports: [AdminSidebarComponent],
      providers: [provideRouter([]), { provide: AuthService, useValue: auth }],
    })
    .compileComponents();

    fixture = TestBed.createComponent(AdminSidebarComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('le bureau d\'une association trouve le stock dans « Mon association » (16/12/2026)', () => {
    auth.isInstitutionalEffective.and.returnValue(false);
    auth.getCurrentUser.and.returnValue({ bureau_association: true, acces_membres_association: true } as any);
    expect(component.itemsDuGroupe('association').map(i => i.route)).toContain('/admin/stocks');
    expect(component.itemsDuGroupe('preparation').map(i => i.route)).not.toContain('/admin/stocks');
    // Une mairie le garde dans « Préparation ».
    auth.isInstitutionalEffective.and.returnValue(true);
    auth.getCurrentUser.and.returnValue({ institution_type_code: 'MAIRIE' } as any);
    expect(component.itemsDuGroupe('preparation').map(i => i.route)).toContain('/admin/stocks');
  });

  it('l’administrateur voit le stock dans « Préparation » et aussi dans « Mon association » (17/12/2026)', () => {
    auth.isInstitutionalEffective.and.returnValue(true);
    auth.getCurrentUser.and.returnValue({ institution_type_code: 'MAIRIE', acces_membres_association: true } as any);
    expect(component.itemsDuGroupe('preparation').map(i => i.route)).toContain('/admin/stocks');
    expect(component.itemsDirectsDuGroupe('association').map(i => i.route)).toContain('/admin/stocks');
    // Une mairie sans accès à « Mon association » ne l'y voit pas.
    auth.getCurrentUser.and.returnValue({ institution_type_code: 'MAIRIE' } as any);
    expect(component.itemsDuGroupe('association').map(i => i.route)).not.toContain('/admin/stocks');
  });

  it('chaque route du menu est unique', () => {
    const routes = NAV_ITEMS.map(i => i.route);
    expect(new Set(routes).size).toBe(routes.length);
  });

  it('un compte sans aucun droit ne voit que les portes d\'entrée', () => {
    // Toutes pour la même raison : elles EXPLIQUENT ce qu'il faut pour s'en servir au lieu de
    // disparaître. « Accueil radio » dit comment obtenir la radio et permet de la demander ;
    // « Mes interventions » et « Hébergement » disent, quand le compte n'est dans aucune
    // équipe, pourquoi la page est vide et à qui s'adresser (demande du 12/11/2026). Les
    // masquer laisserait croire que ces fonctions n'existent pas.
    //
    // « Devenir passerelle » rejoint la liste le 13/11/2026, et c'est un arbitrage assumé :
    // c'est un écran d'URGENCE — brancher une radio en USB sur un poste où l'on ne peut rien
    // installer — qu'on ne doit pas avoir à chercher le jour où il sert. Il explique lui aussi
    // ce qui manque (« aucune radio ne vous est accessible, demandez à votre encadrement »),
    // donc il satisfait le critère ci-dessus. Le restreindre se fait en une ligne dans
    // admin-nav.config.ts si l'entrée s'avère du bruit pour les comptes citoyens.
    //
    // « Mon relevé d'heures » les rejoint le 17/11/2026 : un bénévole d'association est un
    // compte ordinaire, et c'est là qu'il déclare « je pars », « je rentre ». À qui n'est
    // membre d'aucune équipe engagée, la page dit pourquoi elle n'a rien à lui proposer.
    const visibles = NAV_ITEMS.filter(i => component.isNavItemVisible(i)).map(i => i.label);
    expect(visibles).toEqual([
      // Même liste ; depuis la revue du 19/11/2026, « Devenir passerelle » est rangé en tête
      // de la radio, juste après « Accueil radio », et non plus en haut du menu.
      // « Rejoindre une association » (15/12/2026) : la porte d'entrée d'un bénévole vers une
      // association déjà inscrite ; la page dit comment candidater, ou s'inscrire.
      'Mes interventions', "Mon relevé d'heures", 'Hébergement', 'Rejoindre une association',
      'Accueil radio', 'Devenir passerelle',
    ]);
  });

  it('les pages radio suivent `acces_radio`, pas le rôle', () => {
    // Un institutionnel SANS matériel radio ne voit aucune page radio : elles ne lui diraient
    // rien, et il est renvoyé vers « Accueil radio » s'il force l'URL (radioGuard).
    auth.isInstitutionalEffective.and.returnValue(true);
    expect(component.isNavItemVisible(item('Carte radio'))).toBeFalse();
    expect(component.isNavItemVisible(item('Passerelles Meshtastic'))).toBeFalse();
    expect(component.isNavItemVisible(item('Accueil radio'))).toBeTrue();

    // Un porteur de nœud NON institutionnel les voit toutes : c'est le droit intermédiaire.
    auth.isInstitutionalEffective.and.returnValue(false);
    auth.getCurrentUser.and.returnValue({ acces_radio: true } as any);
    expect(component.isNavItemVisible(item('Carte radio'))).toBeTrue();
    expect(component.isNavItemVisible(item('Passerelles Meshtastic'))).toBeTrue();
    // Menu court (04/12/2026) : l'administration à distance est sur l'Accueil radio.
    expect(component.isNavItemVisible(item('Administration Meshtastic'))).toBeFalse();
    // Mais rien d'autre : un satellite est une machine, pas un poste radio.
    expect(component.isNavItemVisible(item('Satellites'))).toBeFalse();
    expect(component.isNavItemVisible(item('Signalements'))).toBeFalse();
  });

  describe('sous-cadres du menu', () => {
    beforeEach(() => {
      auth.isInstitutionalEffective.and.returnValue(true);
      auth.getCurrentUser.and.returnValue({ acces_radio: true } as any);
    });

    it('les entrées d\'un sous-cadre ne sont pas répétées dans le cadre', () => {
      const directes = component.itemsDirectsDuGroupe('communications').map(i => i.label);
      const dansSousCadre = [
        ...component.itemsDuSousGroupe('meshcore'),
        ...component.itemsDuSousGroupe('meshtastic'),
      ].map(i => i.label);

      expect(directes).toContain('Accueil radio');
      expect(dansSousCadre).toContain('Passerelles MeshCore');
      expect(directes.filter(l => dansSousCadre.includes(l))).toEqual([]);
      // Le mode réduit affiche tout à plat : la somme des deux doit couvrir le cadre entier.
      expect(directes.length + dansSousCadre.length)
        .toBe(component.itemsDuGroupe('communications').length);
    });

    it('un sous-cadre sans entrée visible n\'est pas affiché', () => {
      auth.getCurrentUser.and.returnValue(null);   // plus de droit radio
      expect(component.sousGroupesDuGroupe('communications')).toEqual([]);
    });

    it('chaque sous-cadre appartient à un cadre qui existe', () => {
      const cadres = GROUPES_NAV.map(g => g.id);
      const orphelins = SOUS_GROUPES_NAV.filter(s => !cadres.includes(s.groupe)).map(s => s.id);
      expect(orphelins).toEqual([]);
    });

    it('chaque entrée à sous-cadre déclare le cadre de ce sous-cadre', () => {
      // Sinon l'entrée disparaît : elle n'est ni directe dans son cadre, ni dans le cadre où
      // son sous-cadre est rendu.
      const incoherentes = NAV_ITEMS
        .filter(i => i.sousGroupe)
        .filter(i => SOUS_GROUPES_NAV.find(s => s.id === i.sousGroupe)?.groupe !== i.groupe)
        .map(i => i.route);
      expect(incoherentes).toEqual([]);
    });
  });

  it('un institutionnel voit les entrées par défaut, pas celles des admins', () => {
    auth.isInstitutionalEffective.and.returnValue(true);
    expect(component.isNavItemVisible(item('Signalements'))).toBeTrue();
    expect(component.isNavItemVisible(item('Utilisateurs'))).toBeFalse();
    expect(component.isNavItemVisible(item('Zones'))).toBeFalse();
  });

  it('les règles particulières suivent AuthService', () => {
    auth.isSysAdmin.and.returnValue(true);
    auth.isAutoriteLocaleCommunale.and.returnValue(true);
    auth.getEffectiveRole.and.returnValue(UserRole.LOCAL_AUTH);
    expect(component.isNavItemVisible(item('Utilisateurs'))).toBeTrue();
    expect(component.isNavItemVisible(item('Main courante'))).toBeTrue();
    expect(component.isNavItemVisible(item('Zones'))).toBeTrue();
    expect(component.isNavItemVisible(item('Simulation inondation'))).toBeTrue();
    expect(component.isNavItemVisible(item('Validations de comptes'))).toBeTrue();
    expect(component.isNavItemVisible(item('Personnes vulnérables'))).toBeFalse();
  });

  it("la supervision technique et les comptes MQTT ne sont au menu que de l'administrateur de la plateforme", () => {
    // 18/11/2026 : `sysadmin` accepte les quatre rôles institutionnels ; toutes les mairies
    // voyaient ces deux entrées et n'y lisaient qu'un refus.
    auth.isSysAdmin.and.returnValue(true);
    auth.getEffectiveRole.and.returnValue(UserRole.LOCAL_AUTH);
    expect(component.isNavItemVisible(item('Supervision technique'))).toBeFalse();
    expect(component.isNavItemVisible(item('Comptes MQTT'))).toBeFalse();
    auth.isAdminPlateforme.and.returnValue(true);
    expect(component.isNavItemVisible(item('Supervision technique'))).toBeTrue();
    expect(component.isNavItemVisible(item('Comptes MQTT'))).toBeTrue();
  });

  describe('alignement avec admin.routes.ts', () => {
    const gardeAttendue: Record<string, CanActivateFn> = {
      institutionnel: institutionalEffectiveGuard,
      sysadmin: sysAdminGuard,
      'admin-plateforme': adminPlateformeGuard,
      'validation-comptes': accountValidationGuard,
      'autorite-locale': autoriteLocaleGuard,
      'registre-vulnerables': vulnerabilitesGuard,
      'membres-association': membresAssociationGuard,
      'revue-droits': revueDroitsGuard,
      campagnes: campagnesGuard,
      'alertes-automatiques': alertesAutomatiquesGuard,
      'parc-radio': parcRadioGuard,
      radio: radioGuard,
      'institutionnel-ou-bureau': institutionnelOuBureauGuard,
      // Alertes du territoire (19/12/2026) : la route est institutionnelle, le menu la montre
      // en plus seulement hors métropole.
      'hors-metropole': institutionalEffectiveGuard,
    };
    const routeDe = (navRoute: string) =>
      ADMIN_ROUTES.find(r => `/admin/${r.path}` === navRoute);
    const entreesAdmin = NAV_ITEMS.filter(i => i.route.startsWith('/admin/'));

    it('chaque entrée /admin/... du menu correspond à une route', () => {
      const sansRoute = entreesAdmin.filter(i => !routeDe(i.route)).map(i => i.route);
      expect(sansRoute).toEqual([]);
    });

    it('la route de chaque entrée a la garde qui correspond à sa visibilité', () => {
      const incoherences = entreesAdmin
        .filter(i => i.visibilite !== 'tous')
        .filter(i => !(routeDe(i.route)?.canActivate ?? []).includes(gardeAttendue[i.visibilite ?? 'institutionnel']))
        .map(i => `${i.route} (${i.visibilite ?? 'institutionnel'})`);
      expect(incoherences).toEqual([]);
    });
  });

  it('le mode réduit pose la classe `collapsed` sur l\'élément hôte', () => {
    fixture.componentRef.setInput('collapsed', true);
    fixture.detectChanges();
    expect(fixture.nativeElement.classList).toContain('collapsed');
  });

  describe('revue du menu (19/11/2026)', () => {
    it("chaque entrée a sa propre icône : menu réduit, on ne distingue qu'elles", () => {
      const vues = new Map<string, string>();
      const doublons: string[] = [];
      for (const i of NAV_ITEMS) {
        if (vues.has(i.icon)) doublons.push(`${i.icon} : ${vues.get(i.icon)} / ${i.label}`);
        else vues.set(i.icon, i.label);
      }
      expect(doublons).toEqual([]);
    });

    const situation = (crise: boolean, n = 0) => ({
      signalements: n, messages_a_relire: n, demandes_mobilisation: null, crise_ouverte: crise,
    });

    it('hors crise, « Préparer » passe devant « Crise en cours »', () => {
      component.appliquerSituation(situation(false));
      const ordre = component.groupesNav.map(g => g.id);
      expect(ordre.indexOf('preparation')).toBeLessThan(ordre.indexOf('crise'));
      component.appliquerSituation(situation(true));
      const enCrise = component.groupesNav.map(g => g.id);
      expect(enCrise.indexOf('crise')).toBeLessThan(enCrise.indexOf('preparation'));
    });

    it('une association hors crise ne voit pas les écrans de crise, sauf à les demander (26/11/2026)', () => {
      try { localStorage.removeItem('admin-sidebar-ecrans-crise'); } catch { /* sans stockage */ }
      component.afficherEcransCrise = false;
      component.appliquerSituation({ ...situation(false), association: true });
      let ids = component.groupesNav.map(g => g.id);
      expect(ids).not.toContain('crise');
      expect(ids).not.toContain('post-critique');
      expect(ids).toContain('preparation');
      component.basculerEcransCrise();
      expect(component.groupesNav.map(g => g.id)).toContain('crise');
      component.basculerEcransCrise();
      // Engagée sur une crise ouverte : tout revient, sans rien demander.
      component.appliquerSituation({ ...situation(true), association: true });
      ids = component.groupesNav.map(g => g.id);
      expect(ids).toContain('crise');
      expect(ids).toContain('post-critique');
    });

    it('un choix de l\'utilisateur n\'est plus défait par la situation', () => {
      component.toggleGroupe('administration');
      component.appliquerSituation(situation(false));
      expect(component.estGroupeOuvert('administration')).toBeTrue();
    });

    it('les étapes de la crise sont dépliées par défaut, pas les protocoles radio', () => {
      expect(component.estSousGroupeOuvert('crise-recevoir')).toBeTrue();
      expect(component.estSousGroupeOuvert('prep-connaitre')).toBeTrue();
      expect(component.estSousGroupeOuvert('meshcore')).toBeFalse();
    });

    it('les compteurs vont sur leurs pages, et seulement là', () => {
      component.appliquerSituation(situation(true, 4));
      expect(component.compteurDe(item('Signalements'))).toBe(4);
      expect(component.compteurDe(item('Messages à relire'))).toBe(4);
      expect(component.compteurDe(item('Demandes de mobilisation'))).toBe(0);
      expect(component.compteurDe(item('Missions'))).toBe(0);
    });

    it("« Standard de crise » est le premier écran de « Recevoir », « Crises » le premier de « Comprendre »", () => {
      const premier = (sous: string) => NAV_ITEMS.find(i => i.sousGroupe === sous)!.label;
      expect(premier('crise-recevoir')).toBe('Standard de crise');
      expect(premier('crise-comprendre')).toBe('Crises');
      expect(item('Messages à relire').groupe).toBe('crise');
    });

    it('seul le cadre de la page affichée est ouvert, plus ceux ouverts à la main', () => {
      const ouverts = () => GROUPES_NAV.map(g => g.id).filter(id => component.estGroupeOuvert(id));
      auth.isInstitutionalEffective.and.returnValue(true);
      component.sousGroupesOuverts = {};
      component.ouvrirLeCadreDe('/admin/pcs-fiches?x=1');
      expect(ouverts()).toEqual(['preparation']);
      component.ouvrirLeCadreDe('/admin/meshtastic-canaux/12');
      expect(ouverts()).toEqual(['communications']);
      expect(component.sousGroupesOuverts['meshtastic']).toBeTrue();
      component.toggleGroupe('administration');
      component.ouvrirLeCadreDe('/admin/dashboard');
      expect(ouverts()).toEqual(['administration']);
      expect(JSON.parse(localStorage.getItem('admin-sidebar-groupes-choisis')!)).toEqual({ administration: true });
    });

    it('le cadre de la page affichée se replie, et se rouvre quand on y revient', () => {
      component.ouvrirLeCadreDe('/admin/pcs-fiches');
      component.toggleGroupe('preparation');
      expect(component.estGroupeOuvert('preparation')).toBeFalse();
      component.ouvrirLeCadreDe('/admin/plans');
      expect(component.estGroupeOuvert('preparation')).toBeTrue();
    });
  });

  describe('essentiel et recherche (31/12/2026)', () => {
    beforeEach(() => {
      auth.isInstitutionalEffective.and.returnValue(true);
      auth.isAutoriteLocaleCommunale.and.returnValue(true);
      auth.getCurrentUser.and.returnValue({ institution_type_code: 'MAIRIE' } as any);
    });
    const situation = (crise: boolean) => ({
      signalements: 2, messages_a_relire: 0, demandes_mobilisation: null, crise_ouverte: crise,
    });

    it('chaque page essentielle existe au menu, six au plus', () => {
      const routes = new Set(NAV_ITEMS.map(i => i.route));
      for (const { crise, horsCrise } of Object.values(ESSENTIELS_NAV)) {
        for (const liste of [crise, horsCrise]) {
          expect(liste.length).toBeLessThanOrEqual(6);
          expect(liste.filter(r => !routes.has(r))).toEqual([]);
        }
      }
    });

    it('suit la situation, le rôle et les droits', () => {
      component.appliquerSituation(situation(true));
      expect(component.essentiels.map(i => i.label)).toContain('Standard de crise');
      component.appliquerSituation(situation(false));
      expect(component.essentiels.map(i => i.label)).toContain('Mon plan de sauvegarde');
      // Pas d'accès au registre : pas de raccourci vers lui.
      expect(component.essentiels.map(i => i.label)).not.toContain('Personnes vulnérables');
      auth.isAdminPlateforme.and.returnValue(true);
      expect(component.essentiels.map(i => i.route)).toEqual(ESSENTIELS_NAV.plateforme.horsCrise);
      component.appliquerSituation(situation(true));
      expect(component.essentiels.map(i => i.route)).toEqual(ESSENTIELS_NAV.plateforme.crise);
    });

    it('l\'administration vient après tout le reste, dans chaque situation', () => {
      for (const association of [false, true]) {
        for (const crise of [false, true]) {
          component.appliquerSituation({ ...situation(crise), association });
          const ids = component.groupesNav.map(g => g.id);
          expect(ids.at(-1)).toBe('administration');
          expect(ids).toContain('preparation');
        }
      }
    });

    it('ne met en avant que le métier, jamais l\'administration ni la technique', () => {
      const routes = Object.values(ESSENTIELS_NAV).flatMap(({ crise, horsCrise }) => [...crise, ...horsCrise]);
      const intrus = NAV_ITEMS.filter(i => i.groupe === 'administration' && routes.includes(i.route)).map(i => i.route);
      // Le suivi du département porte sur les plans des communes : c'est du métier.
      expect(intrus).toEqual(['/admin/suivi-departement']);
    });

    it('un compte aux quelques entrées n\'a ni raccourcis ni recherche', () => {
      auth.isInstitutionalEffective.and.returnValue(false);
      auth.isAutoriteLocaleCommunale.and.returnValue(false);
      auth.getCurrentUser.and.returnValue(null);
      expect(component.essentiels).toEqual([]);
      expect(component.menuCourt).toBeTrue();
      expect(component.estGroupeOuvert('mon-activite')).toBeTrue();
      component.toggleGroupe('mon-activite');
      expect(component.estGroupeOuvert('mon-activite')).toBeFalse();
    });

    it('trouve une page sans accents, par son nom ou son cadre, jamais une page interdite', () => {
      component.recherche = 'equipe';
      expect(component.resultats.map(i => i.label)).toContain('Équipes');
      component.recherche = 'moyens stock';
      expect(component.resultats.map(i => i.label)).toEqual(['Stocks']);
      component.recherche = 'mqtt';
      expect(component.resultats).toEqual([]);
      component.recherche = '  ';
      expect(component.resultats).toEqual([]);
    });

    it('affiche les résultats à la place du menu', () => {
      const vue = TestBed.createComponent(AdminSidebarComponent);
      vue.componentInstance.recherche = 'astreinte';
      vue.detectChanges();
      const liens = [...vue.nativeElement.querySelectorAll('.sidebar-nav a')] as HTMLElement[];
      expect(liens.length).toBe(1);
      expect(liens[0].textContent).toContain('Astreinte');
      vue.componentInstance.choisir();
      expect(vue.componentInstance.recherche).toBe('');
    });
  });
});
