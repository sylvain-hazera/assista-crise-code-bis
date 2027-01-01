import { Routes } from '@angular/router';
import { alertesAutomatiquesGuard, sysAdminGuard, adminPlateformeGuard, institutionalEffectiveGuard, accountValidationGuard, autoriteLocaleGuard, vulnerabilitesGuard, membresAssociationGuard, institutionnelOuBureauGuard, revueDroitsGuard, campagnesGuard, radioGuard, parcRadioGuard } from '../core/guards/admin.guard';
import { AccesRefuseComponent } from './acces-refuse/acces-refuse.component';

export const ADMIN_ROUTES: Routes = [
  { path: '', redirectTo: 'dashboard', pathMatch: 'full' },
  { path: 'acces-refuse', component: AccesRefuseComponent },

  // ── Toujours visibles ──
  { path: 'dashboard', loadComponent: () => import('./dashboard/dashboard.component').then(m => m.DashboardComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'cellule-crise', loadComponent: () => import('./cellule-crise/cellule-crise.component').then(m => m.CelluleCriseComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'vue-mairie', loadComponent: () => import('./vue-mairie/vue-mairie.component').then(m => m.VueMairieComponent), canActivate: [institutionalEffectiveGuard] },

  // ── Crise en cours ──
  { path: 'signalements', loadComponent: () => import('./reporting/reporting.component').then(m => m.ReportingComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'declarations-securite', loadComponent: () => import('./declarations-securite/declarations-securite.component').then(m => m.DeclarationsSecuriteComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'missions', loadComponent: () => import('./missions/missions.component').then(m => m.MissionsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'crises', loadComponent: () => import('./crises/crises.component').then(m => m.CrisesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'crises/:crisisId/stocks', loadComponent: () => import('./stocks-comparaison/stocks-comparaison.component').then(m => m.StocksComparaisonComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'crises/:id/demarrage', loadComponent: () => import('./crise-demarrage/crise-demarrage.component').then(m => m.CriseDemarrageComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'centres', loadComponent: () => import('./centres/centres.component').then(m => m.CentresComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'materiel-voisins', loadComponent: () => import('./materiel-voisins/materiel-voisins.component').then(m => m.MaterielVoisinsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'ressources-mobilisees', loadComponent: () => import('./ressources-mobilisees/ressources-mobilisees.component').then(m => m.RessourcesMobiliseesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'supervision-pc-crise', loadComponent: () => import('./supervision-pc-crise/supervision-pc-crise.component').then(m => m.SupervisionPcCriseComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'demandes-mobilisation', loadComponent: () => import('./demandes-mobilisation/demandes-mobilisation.component').then(m => m.DemandesMobilisationComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'affectations', loadComponent: () => import('./affectations/affectations.component').then(m => m.AffectationsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'dossiers', loadComponent: () => import('./dossiers/dossiers.component').then(m => m.DossiersComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'recherches-personnes', loadComponent: () => import('../pages/recherches-personnes/recherches-personnes.component').then(m => m.RecherchesPersonnesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'recherches-personnes/new', loadComponent: () => import('../pages/recherche-personne-create/recherche-personne-create.component').then(m => m.RecherchePersonneCreateComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'recherches-personnes/:id', loadComponent: () => import('../pages/recherche-personne-detail/recherche-personne-detail.component').then(m => m.RecherchePersonneDetailComponent), canActivate: [institutionalEffectiveGuard] },
  // La situation dessinée et partagée d'une crise, moyens compris (31/12/2026).
  { path: 'sitac', loadComponent: () => import('./sitac/sitac-page.component').then(m => m.SitacPageComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'carte', loadComponent: () => import('../shared/components/common/map/map.component').then(m => m.MapComponent), canActivate: [institutionalEffectiveGuard] },
  // Ce que l'Etat publie en ce moment pour le territoire : vigilance meteo, routes, carburant.
  { path: 'veille', loadComponent: () => import('./veille/veille.component').then(m => m.VeilleComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'alertes-automatiques', loadComponent: () => import('./alertes-automatiques/alertes-automatiques.component').then(m => m.AlertesAutomatiquesComponent), canActivate: [alertesAutomatiquesGuard] },
  // Phases cycloniques et alertes tsunami d'un territoire (19/12/2026, Nouvelle-Calédonie).
  { path: 'alertes-territoire', loadComponent: () => import('./alertes-territoire/alertes-territoire.component').then(m => m.AlertesTerritoireComponent), canActivate: [institutionalEffectiveGuard] },
  // Carte meteo : radar, orages, foudre, previsions, et leur retranscription (20/11/2026).
  { path: 'carte-meteo', loadComponent: () => import('./carte-meteo/carte-meteo.component').then(m => m.CarteMeteoComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'main-courante', loadComponent: () => import('./audit-logs/audit-logs.component').then(m => m.AuditLogsComponent), canActivate: [sysAdminGuard] },

  // ── Post-critique — gestion à long terme ──
  { path: 'logement-intervenants', loadComponent: () => import('./logement-intervenants/logement-intervenants.component').then(m => m.LogementIntervenantsComponent), canActivate: [institutionalEffectiveGuard] },
  // Pendant de la page precedente, pour les sinistres : suivi des familles relogees.
  { path: 'relogement-familles', loadComponent: () => import('./relogement-familles/relogement-familles.component').then(m => m.RelogementFamillesComponent), canActivate: [institutionalEffectiveGuard] },
  // Planning d'equipe : qui tient quel creneau (voir backend/core/planning_equipe.py).
  { path: 'planning-equipes', loadComponent: () => import('./planning-equipes/planning-equipes.component').then(m => m.PlanningEquipesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'resultats', loadComponent: () => import('./results/results.component').then(m => m.ResultsComponent), canActivate: [institutionalEffectiveGuard] },

  // ── Préparation ──
  { path: 'equipes', loadComponent: () => import('./teams/teams.component').then(m => m.TeamsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'plan-phonie', loadComponent: () => import('./plan-phonie/plan-phonie.component').then(m => m.PlanPhonieComponent), canActivate: [institutionalEffectiveGuard] },
  // Manifestations d'associations sur la commune, et ce qu'elle partage avec elles (26/11/2026).
  { path: 'manifestations-commune', loadComponent: () => import('./manifestations-commune/manifestations-commune.component').then(m => m.ManifestationsCommuneComponent), canActivate: [institutionalEffectiveGuard, autoriteLocaleGuard] },
  { path: 'zones', loadComponent: () => import('./zones/zones.component').then(m => m.ZonesComponent), canActivate: [institutionalEffectiveGuard, autoriteLocaleGuard] },
  { path: 'simulation-inondation', loadComponent: () => import('./simulation-inondation/simulation-inondation.component').then(m => m.SimulationInondationComponent), canActivate: [institutionalEffectiveGuard, autoriteLocaleGuard] },
  // Parcours guidé d'une mairie qui démarre (core/demarrage_pcs.py, 12/12/2026).
  { path: 'demarrer-mon-plan', loadComponent: () => import('./demarrer-plan/demarrer-plan.component').then(m => m.DemarrerPlanComponent), canActivate: [institutionalEffectiveGuard, autoriteLocaleGuard] },
  { path: 'plans', loadComponent: () => import('./plans/plans.component').then(m => m.PlansComponent), canActivate: [institutionalEffectiveGuard] },
  // Un écran par paragraphe du plan communal de sauvegarde : risques (1.1) et annuaire de crise
  // (2.4 / 4.1) se saisissaient au fond de la fiche Institution, sans entrée de menu.
  { path: 'pcs-risques', loadComponent: () => import('./pcs-risques/pcs-risques.component').then(m => m.PcsRisquesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'appels-dons', loadComponent: () => import('./appels-dons/appels-dons.component').then(m => m.AppelsDonsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'standard-crise', loadComponent: () => import('./standard-crise/standard-crise.component').then(m => m.StandardCriseComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'point-de-situation', loadComponent: () => import('./standard-crise/standard-crise.component').then(m => m.StandardCriseComponent), canActivate: [institutionalEffectiveGuard], data: { onglet: 'situation' } },
  { path: 'formulaires-terrain', loadComponent: () => import('./formulaires-terrain/formulaires-terrain.component').then(m => m.FormulairesTerrainComponent), canActivate: [institutionalEffectiveGuard] },
  // Ouvert au bureau d'une association (16/12/2026) : son matériel, ses radios, ses bouteilles.
  { path: 'stocks', loadComponent: () => import('./stocks/stocks.component').then(m => m.StocksComponent), canActivate: [institutionnelOuBureauGuard] },
  { path: 'biens-sinistres', loadComponent: () => import('./biens-sinistres/biens-sinistres.component').then(m => m.BiensSinistresComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'couches-carto', loadComponent: () => import('./couches-carto/couches-carto.component').then(m => m.CouchesCartoComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'pcs-enjeux-exposes', loadComponent: () => import('./pcs-enjeux-exposes/pcs-enjeux-exposes.component').then(m => m.PcsEnjeuxExposesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'pcs-annuaire', loadComponent: () => import('./pcs-annuaire/pcs-annuaire.component').then(m => m.PcsAnnuaireComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'alerte-habitants', loadComponent: () => import('./alerte-habitants/alerte-habitants.component').then(m => m.AlerteHabitantsComponent), canActivate: [institutionalEffectiveGuard] },
  // Trois paragraphes tenus en liste, sur le même écran (pcs-liste/pcs-listes.config.ts).
  { path: 'pcs-organisation', loadComponent: () => import('./pcs-liste/pcs-liste.component').then(m => m.PcsListeComponent), canActivate: [institutionalEffectiveGuard], data: { paragraphe: 'organisation' } },
  { path: 'pcs-alerte', loadComponent: () => import('./pcs-liste/pcs-liste.component').then(m => m.PcsListeComponent), canActivate: [institutionalEffectiveGuard], data: { paragraphe: 'alerte' } },
  { path: 'pcs-exercices', loadComponent: () => import('./pcs-liste/pcs-liste.component').then(m => m.PcsListeComponent), canActivate: [institutionalEffectiveGuard], data: { paragraphe: 'exercices' } },
  { path: 'pcs-astreinte', loadComponent: () => import('./pcs-liste/pcs-liste.component').then(m => m.PcsListeComponent), canActivate: [institutionalEffectiveGuard], data: { paragraphe: 'astreinte' } },
  { path: 'pcs-fiches', loadComponent: () => import('./pcs-fiches/pcs-fiches.component').then(m => m.PcsFichesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'points-eau', loadComponent: () => import('./points-eau/points-eau.component').then(m => m.PointsEauComponent), canActivate: [institutionalEffectiveGuard] },
  // Animaux d'élevage (12/12/2026) : registre, lieux d'accueil, pilotage de crise.
  { path: 'animaux-elevage', loadComponent: () => import('./animaux-elevage/animaux-elevage.component').then(m => m.AnimauxElevageComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'sites-sensibles', loadComponent: () => import('./sites-sensibles/sites-sensibles.component').then(m => m.SitesSensiblesComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'competences', loadComponent: () => import('./competences/competences.component').then(m => m.CompetencesComponent), canActivate: [institutionalEffectiveGuard] },
  // Gestion des membres d'une association agréée de sécurité civile : annuaire, recrutement,
  // qualifications, disponibilités. Gardee par `acces_membres_association` (champ serveur) :
  // une institution non associative ne doit pas voir cette page. Se fermer d'elle-meme ne
  // suffisait pas -- une mairie la trouvait cassee plutot qu'absente.
  // Campagnes de disponibilite : solliciter en masse ses benevoles sur une periode. Memes
  // gardes que « Membres » -- c'est la meme rubrique et le meme public, et le serveur tranche
  // ensuite qui peut LANCER (bureau, ou encadrement sur sa branche).
  { path: 'parc-radio', loadComponent: () => import('./parc-radio/parc-radio.component').then(m => m.ParcRadioComponent), canActivate: [parcRadioGuard] },
  { path: 'campagnes-disponibilite', loadComponent: () => import('./campagnes-disponibilite/campagnes-disponibilite.component').then(m => m.CampagnesDisponibiliteComponent), canActivate: [campagnesGuard] },   // le bureau d'une association aussi (16/12/2026) : le serveur filtre par périmètre de pilotage
  // Revue des droits des contacts d'une institution et de ses filles (23/11/2026).
  { path: 'acces-limite', loadComponent: () => import('./acces-limite/acces-limite.component').then(m => m.AccesLimiteComponent), canActivate: [institutionnelOuBureauGuard] },
  { path: 'revue-droits', loadComponent: () => import('./revue-droits/revue-droits.component').then(m => m.RevueDroitsComponent), canActivate: [institutionalEffectiveGuard, revueDroitsGuard] },
  // Mobilisation de l'association sur une crise, de l'appel au retour (15/12/2026).
  { path: 'mobilisations', loadComponent: () => import('./mobilisations/mobilisations.component').then(m => m.MobilisationsComponent), canActivate: [institutionnelOuBureauGuard, membresAssociationGuard] },
  { path: 'mobilisations/:id', loadComponent: () => import('./mobilisations/mobilisations.component').then(m => m.MobilisationsComponent), canActivate: [institutionnelOuBureauGuard, membresAssociationGuard] },
  // Dispositifs, véhicules et prévision (16/12/2026) : bureau d'association ou institutionnel.
  { path: 'dispositifs', loadComponent: () => import('./dispositifs/dispositifs.component').then(m => m.DispositifsComponent), canActivate: [institutionnelOuBureauGuard, membresAssociationGuard] },
  { path: 'membres-association', loadComponent: () => import('./membres-association/membres-association.component').then(m => m.MembresAssociationComponent), canActivate: [institutionnelOuBureauGuard, membresAssociationGuard] },
  { path: 'personnes-vulnerables', loadComponent: () => import('./personnes-vulnerables/personnes-vulnerables.component').then(m => m.PersonnesVulnerablesComponent), canActivate: [institutionalEffectiveGuard, vulnerabilitesGuard] },
  // Designation nominative (art. R. 121-7 du CASF) : garde `autoriteLocaleGuard` et non
  // `vulnerabilitesGuard` -- designer n'est pas acceder. Un maire dont personne n'est encore
  // habilite, lui-meme compris, doit pouvoir ouvrir cette page : c'est la seule porte d'entree
  // du dispositif.
  { path: 'habilitations-registre', loadComponent: () => import('./habilitations-registre/habilitations-registre.component').then(m => m.HabilitationsRegistreComponent), canActivate: [institutionalEffectiveGuard, autoriteLocaleGuard] },

  // ── Communications / Radio ──
  // Porte d'entree du domaine, et SEULE page radio sans garde `radioGuard` : c'est elle qui
  // explique ce qu'il faut et permet de demander le droit. La garder fermee fermerait la porte.
  // Ouverte a tout compte entrant dans /admin -- y compris un porteur de noeud non
  // institutionnel, que `canEnterAdminArea` admet depuis le 10/11/2026 pour cette raison.
  { path: 'radio', loadComponent: () => import('./radio/radio.component').then(m => m.RadioComponent) },
  // Toute la carte du reseau radio. Separee de /admin/carte, qui ne garde du mesh que les
  // positions des intervenants en mission (demande du 10/11/2026).
  // APK « Pilotage » (01/12/2026) : jamais publique, téléchargée ici par les institutions.
  // L'ancienne page « Canaux des radios des membres » est devenue le plan de la structure, dans le Parc radio (17/12/2026).
  { path: 'plan-emplacements', redirectTo: ({ queryParams }) => `/admin/parc-radio?onglet=plans${queryParams['institution'] ? '&institution=' + encodeURIComponent(queryParams['institution']) : ''}` },
  { path: 'application-pilotage', loadComponent: () => import('./application-pilotage/application-pilotage.component').then(m => m.ApplicationPilotageComponent), canActivate: [institutionnelOuBureauGuard] },
  { path: 'activations-pcs', loadComponent: () => import('./activations-pcs/activations-pcs.component').then(m => m.ActivationsPcsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'tablettes-pilotage', loadComponent: () => import('./tablettes-pilotage/tablettes-pilotage.component').then(m => m.TablettesPilotageComponent), canActivate: [institutionnelOuBureauGuard] },
  { path: 'carte-radio', loadComponent: () => import('./carte-radio/carte-radio.component').then(m => m.CarteRadioComponent), canActivate: [radioGuard] },
  // Les pages ci-dessous passent de `institutionalEffectiveGuard` a `radioGuard` : le critere
  // n'est plus « etre une institution » mais « avoir affaire a de la radio ». Une commune sans
  // aucun materiel y voyait huit ecrans qui ne pouvaient rien lui dire ; un benevole qui porte
  // un noeud n'y avait acces a aucun. Les deux sont renvoyes vers /admin/radio.
  { path: 'brokers-meshcore', loadComponent: () => import('./brokers-meshcore/brokers-meshcore.component').then(m => m.BrokersMeshcoreComponent), canActivate: [radioGuard] },
  { path: 'meshcore-companions', loadComponent: () => import('./meshcore-companions/meshcore-companions.component').then(m => m.MeshcoreCompanionsComponent), canActivate: [radioGuard] },
  { path: 'meshcore-canaux', loadComponent: () => import('./meshcore-canaux/meshcore-canaux.component').then(m => m.MeshcoreCanauxComponent), canActivate: [radioGuard] },
  // Administration a distance des repeteurs MeshCore (login + CLI par la radio). Le serveur
  // exige en plus une PREUVE de controle sur le noeud vise pour toute ecriture : il n'existe
  // pas d'equivalent de security.admin_key cote MeshCore, qui a le mot de passe ecrit (voir
  // TacheAdminMeshCoreViewSet et core/acces_radio.py).
  // Filet pour les relectures manquees : la fenetre s'ouvre d'elle-meme apres l'action, cette
  // page retrouve ce qui attend encore (voir core/brouillons_envoi.py).
  { path: 'messages-a-relire', loadComponent: () => import('./messages-a-relire/messages-a-relire.component').then(m => m.MessagesARelireComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'meshcore-administration', loadComponent: () => import('./meshcore-administration/meshcore-administration.component').then(m => m.MeshcoreAdministrationComponent), canActivate: [radioGuard] },
  { path: 'meshtastic-companions', loadComponent: () => import('./meshtastic-companions/meshtastic-companions.component').then(m => m.MeshtasticCompanionsComponent), canActivate: [radioGuard] },
  { path: 'meshtastic-canaux', loadComponent: () => import('./meshtastic-canaux/meshtastic-canaux.component').then(m => m.MeshtasticCanauxComponent), canActivate: [radioGuard] },
  // Administration a distance des noeuds Meshtastic (AdminMessage par la radio). Le serveur
  // exige en plus le droit SUR LE NOEUD VISE pour toute ECRITURE : son propre noeud pour un
  // operateur, n'importe lequel pour un administrateur, la passerelle pour lui seul (voir
  // TacheAdminMeshtasticViewSet.perform_create et core/acces_radio.py).
  { path: 'meshtastic-administration', loadComponent: () => import('./meshtastic-administration/meshtastic-administration.component').then(m => m.MeshtasticAdministrationComponent), canActivate: [radioGuard] },
  // Diagnostic des liaisons radio (core/analyse_liaisons.py) : lecture seule.
  { path: 'tableau-radio', loadComponent: () => import('./tableau-radio/tableau-radio.component').then(m => m.TableauRadioComponent), canActivate: [radioGuard] },
  { path: 'diagnostic-radio', loadComponent: () => import('./diagnostic-radio/diagnostic-radio.component').then(m => m.DiagnosticRadioComponent), canActivate: [radioGuard] },
  // Planification radio sur le relief (core/relief_radio.py) : bilan de liaison et couverture
  // d'un site. Les calculs restent couteux (un balayage coute des milliers d'interrogations a
  // un service public limite en debit), d'ou un droit radio exige et pas seulement un compte.
  { path: 'couverture-radio', loadComponent: () => import('./couverture-radio/couverture-radio.component').then(m => m.CouvertureRadioComponent), canActivate: [radioGuard] },
  // Un satellite est une machine, pas un poste radio : il heberge aussi la synchronisation et
  // les sauvegardes. Garde institutionnelle, comme avant.
  { path: 'canaux-alerte-radio', loadComponent: () => import('./canaux-alerte-radio/canaux-alerte-radio.component').then(m => m.CanauxAlerteRadioComponent), canActivate: [adminPlateformeGuard] },
  { path: 'satellites', loadComponent: () => import('./satellites/satellites.component').then(m => m.SatellitesComponent), canActivate: [institutionnelOuBureauGuard] },

  // ── Administration ──
  { path: 'institutions', loadComponent: () => import('./institutions/institutions.component').then(m => m.InstitutionsComponent), canActivate: [institutionnelOuBureauGuard] },
  { path: 'rattachements', loadComponent: () => import('./rattachements/rattachements.component').then(m => m.RattachementsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'suivi-departement', loadComponent: () => import('./suivi-departement/suivi-departement.component').then(m => m.SuiviDepartementComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'delegations-gestion', loadComponent: () => import('./delegations-gestion/delegations-gestion.component').then(m => m.DelegationsGestionComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'besoins', loadComponent: () => import('./besoins/besoins.component').then(m => m.BesoinsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'materiel', loadComponent: () => import('./materiel/materiel.component').then(m => m.MaterielComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'conflits-synchronisation', loadComponent: () => import('./conflits-synchronisation/conflits-synchronisation.component').then(m => m.ConflitsSynchronisationComponent), canActivate: [sysAdminGuard] },
  { path: 'correspondances', loadComponent: () => import('./besoins-competences/besoins-competences.component').then(m => m.BesoinsCompetencesComponent), canActivate: [sysAdminGuard] },
  { path: 'utilisateurs', loadComponent: () => import('./users/users.component').then(m => m.UsersComponent), canActivate: [sysAdminGuard] },
  { path: 'validations-comptes', loadComponent: () => import('./account-validations/account-validations.component').then(m => m.AccountValidationsComponent), canActivate: [accountValidationGuard] },
  // Associations existantes qui demandent à rejoindre le réseau (26/11/2026).
  { path: 'adhesions-associations', loadComponent: () => import('./adhesions-associations/adhesions-associations.component').then(m => m.AdhesionsAssociationsComponent), canActivate: [adminPlateformeGuard] },
  // Fraîcheur des sources externes (core/sante_sources.py, 12/12/2026).
  { path: 'sante-sources', loadComponent: () => import('./sante-sources/sante-sources.component').then(m => m.SanteSourcesComponent), canActivate: [adminPlateformeGuard] },
  { path: 'monitoring', loadComponent: () => import('./monitoring/monitoring.component').then(m => m.MonitoringComponent), canActivate: [adminPlateformeGuard] },
  // Comptes du broker MQTT et supervision technique : le serveur exige le rôle PROD réel ADMIN
  // (plus strict que sysAdminGuard, qui accepte les quatre rôles institutionnels). Le menu et
  // la route suivent désormais la même règle : une mairie ne voit plus ces deux entrées.
  { path: 'comptes-mqtt', loadComponent: () => import('./comptes-mqtt/comptes-mqtt.component').then(m => m.ComptesMqttComponent), canActivate: [adminPlateformeGuard] },
  // anciennes pages séparées (20/10), devenues des onglets de la supervision technique
  { path: 'supervision-waf', redirectTo: '/admin/monitoring?onglet=waf' },
  { path: 'fail2ban', redirectTo: '/admin/monitoring?onglet=fail2ban' },

  // ── Hors menu : imports (ouverts depuis les pages concernées) ──
  { path: 'personnel', loadComponent: () => import('./personnel/personnel.component').then(m => m.PersonnelComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'import-personnel', loadComponent: () => import('./import-personnel/import-personnel.component').then(m => m.ImportPersonnelComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'import-institutions', loadComponent: () => import('./import-institutions/import-institutions.component').then(m => m.ImportInstitutionsComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'import-correspondants-pcs', loadComponent: () => import('./import-correspondants-pcs/import-correspondants-pcs.component').then(m => m.ImportCorrespondantsPCSComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'import-interlocuteurs-pcs', loadComponent: () => import('./import-interlocuteurs-pcs/import-interlocuteurs-pcs.component').then(m => m.ImportInterlocuteursPCSComponent), canActivate: [institutionalEffectiveGuard] },
  { path: 'import-materiel-point', loadComponent: () => import('./import-materiel-point/import-materiel-point.component').then(m => m.ImportMaterielPointComponent), canActivate: [institutionalEffectiveGuard] },
];

