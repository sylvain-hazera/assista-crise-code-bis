from django.urls import path, include, re_path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenBlacklistView
from .views_rattachements_mairie import RattachementsMairieView
from .views_menu import CompteursMenuView
from .releve_groupee import ReleveGroupeeView
from .views_pwa import ClePushView, IconePwaView, ManifestePwaView
from .grafana import GrafanaTokenView
from .sante_sources import SanteSourcesView
from .visibilite_communes import SyntheseCommunesView
from .demarrage_pcs import AmorcageCommuneView, DemarragePCSView
from .views_connexion import (
    ConnexionCodeView, ConnexionDebutView, ConnexionEnvoyerCodeView,
    SecondFacteurCodesSecoursView, SecondFacteurConfirmerView, SecondFacteurEnvoyerCodeView,
    SecondFacteurEtatView, SecondFacteurPreparerView, SecondFacteurRetirerView,
)
from .views_activations_pcs import (
    ActivationPCSView, ActivationsPCSView, CODView, SuiviPCSBienRecuView, SuiviPCSCompteView, SuiviPCSPublicView,
)
from .views_application import (
    AccuserNotificationsView, AppareilCollectiviteView, AppareilPerduView, AppareilsCollectiviteView, CoffreEffaceView,
    MesMobilisationsView, MesNotificationsView, MonAppareilView, MonCoffreView, RadioParInternetView, RepondreIndisponibleView,
)
from .views_adresses import GeocodageInverseView, RechercheAdresseView, ZoneAtteignableView
from .views_besoins_moyens import BesoinMoyensViewSet
from .views_mobilisations import MobilisationViewSet
from .views_dispositifs import ModeleDispositifViewSet, ModeleVehiculeViewSet, DotationViewSet, VehiculeViewSet
from .views_stocks import ArticleStockViewSet, DepotStockViewSet, EtatStockView, ImportStockView, InventaireStockView, MouvementStockViewSet, StockPointView
from .views_dons import AppelAuxDonsViewSet, AvisDonsPublicsView, CatalogueDonsView, FoyerSinistreViewSet
from .views_formulaires import FormulaireTerrainViewSet, TypesQuestionView
from .views_standard import (
    AppelStandardViewSet, EngagementPersonnelView, FraisLigneView, JustificatifFraisView, MesVehiculesView,
    MonReleveKmView, MonReleveLigneView, MonReleveView, MonVehiculeView, PointDeSituationView,
    RelevesEquipeView,
)
from .views_stocks_logistique import (
    AppareilStockViewSet, DemandeTransfertViewSet, DisponibiliteStockView, LotTypeViewSet, ReservationStockViewSet,
)
from .views_stocks import CommandeStockViewSet, FactureStockViewSet, PretMaterielViewSet, TiersStockViewSet
from .views_pcs import (
    AbonnementAlerteView, AlertesPopulationView, CollectivitesAlerteView, DicrimView, EnjeuxExposesView, GeorisquesView, RapportGeorisquesView, ZonagesOfficielsView,
    CoucheCartoView, CouchesCartoView, ImportQuartiersView, CarroyageSecoursView, RecevoirRapportView, DocumentPCSView, KitPapierPCCView, DossierPCSView, AstreintePCSViewSet, ExercicePCSViewSet, FichesConseilView, FonctionPCSViewSet, MoyenAlertePCSViewSet, PieceJointePCSViewSet, RevisionPCSView,
)
from .views_territoire import (
    AlertesTerritoireView, CartesTerritoireView, FichierCartesTerritoireView, TerritoireView,
)
from .views_alertes_radio import (
    EssaiAlerteRadioView, MesPreferencesAlertesView, MoyensAlerteView, PasserelleSecoursView,
    CanalStructureView, CatalogueCanauxAlerteView, PasserellesCanalStructureView, PasserellesCatalogueView, RegionRadioCanalView,
)
from .views_alertes_naturelles import (  # noqa: E402
    AlerteNaturelleView, AlertesAutomatiquesView, CoordinationsAlertesView, CriseDepuisAlerteView,
    DisponibilitesDepuisAlerteView, ReprendreModeleView,
    RegleAlerteView, ToutesReglesAlerteView, OptionsAlertesView, AlertesHistoriqueView, AlertesSurLaCarteView,
)
from .export_veille import ExportVeillePdfView
from .views_destinataires_alerte import DestinatairesAlerteView
from .views_circuit_eau import (  # noqa: E402
    ActiverCircuitEauView, CarteCodisPublicView, CircuitEauView, EtatActivationPointEauView, LienCodisView,
)
from .views_points_eau import (  # noqa: E402
    CouverturePEIView, DeciderSignalementPEIView, ExportPEIView, ImportPEIView, PhotoSignalementPEIView,
    PointsEauProchesView, PointsEauView, SignalementsPEIView, TransmisSignalementPEIView,
)
from .views_motifs import ExportSignalementsView
from .views_veille import (
    AntennesIndisponiblesView, ArretesCirculationView, CirculationView, NappesView, ConfigurationAlerteFeuViewSet, HauteursEauView, NiveauxMerView, ConfigurationAlerteVigilanceViewSet,
    FoyersActifsView, FeuxSuivisView, ImagePotentielOrageFeuView, PotentielOrageFeuView, CumulsPluieView, EpisodePluieView, ImageCumulPluieView, EvenementsRoutiersView, ImagePluieView, ImagePrecipitationHiverView, ImageRafalesView, BlitzortungView, FoudreView, OragesView, PluieRadarView, PluieAuPointView, ImagePluieRadarView, PrecipitationsHiverView, QualiteAirView, RafalesPrevuesView,
    DefibrillateursView, MeteoForetsView, ObservationsMeteoView, PluiePrevueView,
    RadioactiviteView, RestrictionsEauView, SeismesView, VolcansView,
    RisqueAvalancheView, SanteUrgencesView,
    StationsCarburantView, VentPrevuView, VigilanceCruesView, ZonesBruleesView,
    VigilanceMeteoView, VignetteVigilanceMeteoView,
)
from .views import (
    BrouillonEnvoiViewSet,
    DefinirMonMotDePasseView,
    CampagneDisponibiliteViewSet,
    CreneauEquipeViewSet,
    DossierRelogementViewSet,
    MaFicheBenevoleView,
    MesDisponibilitesView,
    DemandeAccesRadioViewSet,
    ModeleMessageViewSet,
    NoeudPublicMeshCoreViewSet,
    RattachementNoeudRadioViewSet,
    SourceObservateurMeshCoreViewSet,
    TacheAdminMeshCoreViewSet,
    CandidatureAssociationViewSet,
    InvitationAssociationViewSet,
    QualificationMembreViewSet,
    QualificationViewSet,
    ChangePasswordView, PasswordResetRequestView, PasswordResetConfirmView, MyTokenObtainPairView, MyTokenRefreshView, RegisterView, DefiInscriptionView, InstitutionValidationView, UserMeView,
    AccountActivationView, MagicLoginView, MaPositionView, PositionsEquipesView,
    UserViewSet, CrisisViewSet, RequestViewSet, 
    RecherchePersonneCommentairePhotoViewSet,
    OfferViewSet, OfferPhotoViewSet, RequestPhotoViewSet, DisponibiliteOffreViewSet, InformationViewSet, RecherchePersonnePhotoViewSet,
    BesoinViewSet, RecherchePersonneCommentaireViewSet, RecherchePersonneViewSet,
    BesoinCompetenceViewSet, BesoinMaterielViewSet, RequestTypeBesoinViewSet, OfferTypeBesoinViewSet, InformationTypeBesoinViewSet, TypesALecouteView, CelluleCriseView, CelluleUrgencesView, SimulationInondationView, SimulationInondationAdressesView, SimulationRuissellementView, SimulationInondationNiveauObserveView, SimulationInondationGeorisquesView, SimulationInondationPerimetreView, RequestTypeViewSet, OfferTypeViewSet, InformationTypeViewSet,
    DeleteRequestView, DeleteOfferView, DeleteInformationView, CompetenceViewSet,
    ConfirmerAffectationBenevoleView,
    EngagementRessourcePublicView,
    AccuserReceptionAlertePCSPublicView,
    OfferReponsePublicView,
    RequestEditionPublicView,
    InformationEditionPublicView,
    RecherchePersonneHistoriqueViewSet, AffectationCompetenceViewSet,
    DossierViewSet, MissionViewSet, BienSinistreViewSet, DocumentViewSet, DossierCommentaireViewSet, DossierHistoriqueViewSet, NotificationViewSet, TeamViewSet,
    DemandeMobilisationViewSet, VerifierDemandeMobilisationJsonView,
    VerifierDemandeMobilisationView,
    AuditLogViewSet,
    JournalCollectiviteViewSet,
    InstitutionTypeViewSet,
    InstitutionViewSet,
    ContactInstitutionViewSet,
    InstitutionDomaineViewSet,
    CompagnonMeshCoreViewSet, NoeudMeshUtilisateurViewSet, MessageMeshLogViewSet, CommandeMeshCoreViewSet,
    RelaisMeshCoreViewSet, CanalMeshCoreViewSet, CompteMqttViewSet, LiaisonMeshtasticViewSet, MessageCanalMeshCoreViewSet, ContactMeshCoreViewSet,
    TracerouteMeshCoreViewSet, AlerteMeshSOSViewSet,
    CompagnonMeshtasticViewSet, NoeudUtilisateurMeshtasticViewSet, MessageMeshtasticLogViewSet,
    CanalMeshtasticViewSet, MessageCanalMeshtasticViewSet, ContactMeshtasticViewSet,
    TacheAdminMeshtasticViewSet, ConfigurationNoeudMeshtasticViewSet,
    CouvertureRadioSiteViewSet, CalibrationRadioViewSet,
    SatelliteViewSet, VersionSatelliteViewSet,
    ConflitSynchronisationViewSet,
    RoleOperationnelViewSet,
    InstitutionCompetenceViewSet,
    AffectationRoleOperationnelViewSet,
    DelegationCompetenceViewSet,
    DisponibiliteOperationnelleViewSet,
    PointTypeViewSet,
    PointOperationnelViewSet,
    ImplicationInstitutionViewSet,
    DisponibilitePointEquipeViewSet,
    MaterielPointViewSet,
    MaterielCatalogueViewSet,
    ContributionMaterielViewSet,
    RegistrePresenceViewSet,
    SuiviMaterielEvenementViewSet,
    FicheMaterielView,
    DeclarationSecuriteViewSet,
    ZoneViewSet,
    ConfigurationAlerteSismiqueViewSet, SecteurRechercheViewSet,
    InterlocuteurAlertePCSViewSet, NotificationAlertePCSViewSet,
    RisqueMajeurTypeViewSet, RisqueCommunalViewSet,
    SiteSensibleViewSet,
    TypeVulnerabiliteViewSet, PersonneVulnerableViewSet,
    HabilitationRegistreVulnerablesViewSet,
    PlanViewSet,
    PlanMissionModeleViewSet,
    DashboardStatsView,
    MeshLocalDetecterView, FederationCarteLiveView,
    ImportApercuView,
    ImportPersonnelCommunalView,
    SaisiePersonnelCommunalView,
    ImportPersonnelCommunalExempleView,
    ImportInstitutionsView,
    ImportInstitutionsExempleView,
    ImportCorrespondantsPCSView,
    ImportCorrespondantsPCSExempleView,
    ImportInterlocuteursPCSView,
    ImportInterlocuteursPCSExempleView,
    ImportMaterielPointView,
    ImportMaterielPointExempleView,
    HabitationViewSet,
    TypeBienViewSet,
    RapprochementBienViewSet,
    HabitationCommentaireViewSet,
    HabitationHistoriqueViewSet,
    RattachementHabitationViewSet,
    ModuleDegatsCriseViewSet,
    ConservationPiecesView,
    RelaisSerieView, RelaisPlanCanauxView, RelaisCorrespondancesCanauxView, RelaisAnnonceView, RelaisMesuresView,
    InstitutionActiveView, PerimetreAdminView,
    PieceIdentiteReserveViewSet,
    BrandingView, BrandingLogoView,
    SondeView,
    ImportHabitationsView,
    ImportHabitationsExempleView,
    SalonMatrixEquipeViewSet,
    SalonMatrixInstitutionViewSet,
    SalonMatrixMissionViewSet,
    PositionMatrixView,
    LogementsDisponiblesView,
    AffecterLogementView,
    FicheIntervenantView,
)

from .views_delegation import DelegationGestionViewSet, ExportDonneesInstitutionView, RejoindreCollectiviteView
from .views_envoi import ConnecteurSMTPViewSet
from .views_terrain import MessageTerrainViewSet
from . import views_conversations  # noqa: E402
from . import views_phonie  # noqa: E402
from . import views_parc_radio  # noqa: E402
from . import views_carte_ouverte, views_manifestations  # noqa: E402
from . import views_marqueurs  # noqa: E402
from . import views_carte_terrain  # noqa: E402
from . import views_itineraire  # noqa: E402
from . import views_applications  # noqa: E402
from . import views_radio  # noqa: E402
from . import views_adhesion  # noqa: E402
from . import views_acces_limite  # noqa: E402
from . import views_preuve_noeud  # noqa: E402
from .views_cellule import (  # noqa: E402
    ActionCelluleViewSet, ChronologieViewSet, DecisionCelluleViewSet, PointSituationViewSet, ReleveCelluleViewSet, RetexViewSet,
)

from .views_sitac import SitacVersionViewSet, SitacViewSet
from .views_elevage import (
    AccueilAnimauxViewSet, LivraisonAnimauxViewSet, SuiviAnimauxViewSet, LotAnimauxViewSet, OrdreAnimauxViewSet, ReponseOrdreView,
    SignalementAnimauxViewSet, SyntheseAnimauxView, TransfertAnimauxViewSet,
)
router = DefaultRouter()
# Cellule de crise dans le pilotage : décisions, actions, relève (23/11/2026).
router.register(r'animaux/lots', LotAnimauxViewSet, basename='animaux-lot')
router.register(r'animaux/accueils', AccueilAnimauxViewSet, basename='animaux-accueil')
router.register(r'animaux/transferts', TransfertAnimauxViewSet, basename='animaux-transfert')
router.register(r'animaux/livraisons', LivraisonAnimauxViewSet, basename='animaux-livraison')
router.register(r'animaux/signalements', SignalementAnimauxViewSet, basename='animaux-signalement')
router.register(r'sitac', SitacViewSet, basename='sitac')
router.register(r'sitac-versions', SitacVersionViewSet, basename='sitac-version')
router.register(r'animaux/suivis', SuiviAnimauxViewSet, basename='animaux-suivi')
router.register(r'animaux/ordres', OrdreAnimauxViewSet, basename='animaux-ordre')
router.register(r'cellule/decisions', DecisionCelluleViewSet, basename='cellule-decision')
router.register(r'cellule/actions', ActionCelluleViewSet, basename='cellule-action')
router.register(r'cellule/releves', ReleveCelluleViewSet, basename='cellule-releve')
router.register(r'cellule/chronologie', ChronologieViewSet, basename='cellule-chronologie')
router.register(r'cellule/points', PointSituationViewSet, basename='cellule-point')
router.register(r'cellule/retex', RetexViewSet, basename='cellule-retex')
# Cellule conforme aux guides (29/11/2026) : core/views_cellule_guides.py.
from .views_cellule_guides import (  # noqa: E402
    CompteRenduViewSet, DemandeFRAlertViewSet, EtatCelluleViewSet, InjectExerciceViewSet, MesureRetexViewSet,
    PostesCelluleViewSet, RecueilFaitsViewSet, SituationEnvisageableViewSet,
)
router.register(r'cellule/etat', EtatCelluleViewSet, basename='cellule-etat')
router.register(r'cellule/postes', PostesCelluleViewSet, basename='cellule-postes')
router.register(r'cellule/recueils', RecueilFaitsViewSet, basename='cellule-recueil')
router.register(r'cellule/situations', SituationEnvisageableViewSet, basename='cellule-situation')
router.register(r'cellule/mesures-retex', MesureRetexViewSet, basename='cellule-mesure-retex')
router.register(r'cellule/injects', InjectExerciceViewSet, basename='cellule-inject')
router.register(r'cellule/fr-alert', DemandeFRAlertViewSet, basename='cellule-fr-alert')
router.register(r'cellule/comptes-rendus', CompteRenduViewSet, basename='cellule-compte-rendu')

router.register(
    r'institution-types',
    InstitutionTypeViewSet
)

router.register(
    r'institutions',
    InstitutionViewSet
)

router.register(
    r'roles-operationnels',
    RoleOperationnelViewSet
)

router.register(
    r'contacts-institutions',
    ContactInstitutionViewSet
)


router.register(
    r'institution-competences',
    InstitutionCompetenceViewSet
)

router.register(
    r'institutions-domaines',
    InstitutionDomaineViewSet
)

router.register(r'compagnons-meshcore', CompagnonMeshCoreViewSet)
router.register(r'noeuds-meshcore', NoeudMeshUtilisateurViewSet)
router.register(r'messages-meshcore', MessageMeshLogViewSet)
router.register(r'commandes-meshcore', CommandeMeshCoreViewSet)
router.register(r'satellites', SatelliteViewSet)
# Versions signées que les satellites acceptent d'installer (core/signature_satellites.py).
router.register(r'versions-satellite', VersionSatelliteViewSet)
router.register(r'conflits-synchronisation', ConflitSynchronisationViewSet)
router.register(r'relais-meshcore', RelaisMeshCoreViewSet)
router.register(r'canaux-meshcore', CanalMeshCoreViewSet)
# Comptes du broker MQTT (administrateurs seulement, voir CompteMqttViewSet).
router.register(r'comptes-mqtt', CompteMqttViewSet)
# Liaisons radio mesurees (lecture seule) : voir core/analyse_liaisons.py.
router.register(r'liaisons-meshtastic', LiaisonMeshtasticViewSet)
router.register(r'messages-canal-meshcore', MessageCanalMeshCoreViewSet)
router.register(r'salons-matrix', SalonMatrixEquipeViewSet)
router.register(r'salons-matrix-institution', SalonMatrixInstitutionViewSet)
router.register(r'salons-matrix-mission', SalonMatrixMissionViewSet)
router.register(r'contacts-meshcore', ContactMeshCoreViewSet)
router.register(r'traceroutes-meshcore', TracerouteMeshCoreViewSet)
router.register(r'alertes-sos-mesh', AlerteMeshSOSViewSet)

router.register(r'compagnons-meshtastic', CompagnonMeshtasticViewSet)
router.register(r'noeuds-meshtastic', NoeudUtilisateurMeshtasticViewSet)
router.register(r'messages-meshtastic', MessageMeshtasticLogViewSet)
router.register(r'canaux-meshtastic', CanalMeshtasticViewSet)
router.register(r'messages-canal-meshtastic', MessageCanalMeshtasticViewSet)
router.register(r'contacts-meshtastic', ContactMeshtasticViewSet)
router.register(r'taches-admin-meshtastic', TacheAdminMeshtasticViewSet)
router.register(r'configurations-noeuds-meshtastic', ConfigurationNoeudMeshtasticViewSet)
router.register(r'couvertures-radio', CouvertureRadioSiteViewSet)
router.register(r'calibrations-radio', CalibrationRadioViewSet)
# Droit d'acces au domaine radio : demande, instruction, et « ou j'en suis »
# (core/acces_radio.py).
router.register(r'demandes-acces-radio', DemandeAccesRadioViewSet)
# « Ce noeud est a nous » : rattachement d'un repeteur a une institution ou a un compte.
router.register(r'rattachements-noeuds-radio', RattachementNoeudRadioViewSet)
# File d'administration a distance des repeteurs MeshCore (voir TacheAdminMeshCore).
router.register(r'taches-admin-meshcore', TacheAdminMeshCoreViewSet)
# Brokers ou des observateurs MeshCore republient ce qu'ils entendent.
router.register(r'sources-observateurs-meshcore', SourceObservateurMeshCoreViewSet)
# Cartographie du reseau MeshCore public, importee d'une instance CoreScope.
router.register(r'noeuds-publics-meshcore', NoeudPublicMeshCoreViewSet)
# Relecture avant envoi, et textes reecrits par une institution.
router.register(r'brouillons-envoi', BrouillonEnvoiViewSet)
router.register(r'modeles-messages', ModeleMessageViewSet)


router.register(
    r'affectations-roles',
    AffectationRoleOperationnelViewSet
)

router.register(
    r'delegations-competences',
    DelegationCompetenceViewSet
)
router.register(r'delegations-gestion', DelegationGestionViewSet, basename='delegationgestion')
router.register(r'connecteurs-smtp', ConnecteurSMTPViewSet, basename='connecteursmtp')
router.register(r'messages-terrain', MessageTerrainViewSet, basename='messageterrain')

router.register(
    r'disponibilites',
    DisponibiliteOperationnelleViewSet
)

router.register(
    r'point-types',
    PointTypeViewSet
)

router.register(
    r'points-operationnels',
    PointOperationnelViewSet
)

router.register(
    r'implications-crises',
    ImplicationInstitutionViewSet
)

router.register(r'users', UserViewSet)
router.register(r'crises', CrisisViewSet)
router.register(r'demandes', RequestViewSet)
router.register(r'offres', OfferViewSet)
router.register(r'photos-demandes', RequestPhotoViewSet)
router.register(r'photos-offres', OfferPhotoViewSet)
router.register(r'disponibilites-offres', DisponibiliteOffreViewSet)
router.register(r'disponibilites-points-equipe', DisponibilitePointEquipeViewSet)
router.register(r'materiels-points', MaterielPointViewSet)
router.register(r'materiels-catalogue', MaterielCatalogueViewSet)
router.register(r'contributions-materiel', ContributionMaterielViewSet)
router.register(r'registre-presences', RegistrePresenceViewSet)
router.register(r'suivi-materiel', SuiviMaterielEvenementViewSet)
router.register(r'declarations-securite', DeclarationSecuriteViewSet)
router.register(r'informations', InformationViewSet)
router.register(r'types-demande', RequestTypeViewSet)
router.register(r'types-offre', OfferTypeViewSet)
router.register(r'types-information', InformationTypeViewSet)
router.register(r'teams', TeamViewSet)
router.register(r'competences',CompetenceViewSet)
router.register(r'affectations',AffectationCompetenceViewSet)
router.register(r'dossiers', DossierViewSet)
router.register(r'missions', MissionViewSet)
router.register(r'besoins-moyens', BesoinMoyensViewSet, basename='besoins-moyens')
router.register(r'biens-sinistres', BienSinistreViewSet)
# Gestion des stocks (core/stocks.py) : dépôts, articles, journal des mouvements.
router.register(r'stocks/depots', DepotStockViewSet)
router.register(r'stocks/articles', ArticleStockViewSet)
router.register(r'stocks/mouvements', MouvementStockViewSet)
router.register(r'stocks/tiers', TiersStockViewSet)
router.register(r'stocks/commandes', CommandeStockViewSet)
router.register(r'stocks/factures', FactureStockViewSet)
router.register(r'stocks/prets', PretMaterielViewSet)
router.register(r'stocks/transferts', DemandeTransfertViewSet)
router.register(r'stocks/reservations', ReservationStockViewSet)
router.register(r'stocks/lots-types', LotTypeViewSet)
router.register(r'stocks/appareils', AppareilStockViewSet)
# Appels aux dons (core/appels_dons.py).
router.register(r'dons/foyers', FoyerSinistreViewSet)
router.register(r'dons/appels', AppelAuxDonsViewSet)
router.register(r'formulaires-terrain', FormulaireTerrainViewSet)
router.register(r'standard-crise/appels', AppelStandardViewSet)
router.register(r'besoins', BesoinViewSet)
router.register(r'besoins-competences', BesoinCompetenceViewSet)
router.register(r'besoins-materiels', BesoinMaterielViewSet)
router.register(r'request-types-besoins', RequestTypeBesoinViewSet)
router.register(r'offer-types-besoins', OfferTypeBesoinViewSet)
router.register(r'information-types-besoins', InformationTypeBesoinViewSet)
router.register(r'documents', DocumentViewSet)
router.register(r'dossier-commentaires', DossierCommentaireViewSet)
router.register(r'dossier-historique', DossierHistoriqueViewSet)
router.register(r'audit-logs', AuditLogViewSet)
router.register(r'journal-collectivite', JournalCollectiviteViewSet, basename='journal-collectivite')
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'demandes-mobilisation', DemandeMobilisationViewSet, basename='demandemobilisation')
router.register(r'recherches-personnes', RecherchePersonneViewSet)
router.register(r'recherches-personnes-commentaires', RecherchePersonneCommentaireViewSet)
router.register(r'recherches-personnes-historique', RecherchePersonneHistoriqueViewSet),
router.register(r'recherches-personnes-photos', RecherchePersonnePhotoViewSet)
router.register(r'recherches-personnes-commentaires-photos',RecherchePersonneCommentairePhotoViewSet)
router.register(r'zones', ZoneViewSet)
router.register(r'configurations-alerte-sismique', ConfigurationAlerteSismiqueViewSet)
router.register(r'configurations-alerte-vigilance', ConfigurationAlerteVigilanceViewSet)
router.register(r'configurations-alerte-feu', ConfigurationAlerteFeuViewSet)
router.register(r'interlocuteurs-alerte-pcs', InterlocuteurAlertePCSViewSet)
router.register(r'risques-majeurs-types', RisqueMajeurTypeViewSet)
router.register(r'risques-communaux', RisqueCommunalViewSet)
router.register(r'sites-sensibles', SiteSensibleViewSet)
router.register(r'types-vulnerabilite', TypeVulnerabiliteViewSet)
router.register(r'personnes-vulnerables', PersonneVulnerableViewSet)
router.register(r'habilitations-registre-vulnerables', HabilitationRegistreVulnerablesViewSet)
router.register(r'notifications-alerte-pcs', NotificationAlertePCSViewSet)
router.register(r'secteurs-recherche', SecteurRechercheViewSet)
router.register(r'plans', PlanViewSet)
router.register(r'pcs-fonctions', FonctionPCSViewSet, basename='pcs-fonctions')
router.register(r'pcs-moyens-alerte', MoyenAlertePCSViewSet, basename='pcs-moyens-alerte')
router.register(r'pcs-exercices', ExercicePCSViewSet, basename='pcs-exercices')
router.register(r'pcs-astreintes', AstreintePCSViewSet, basename='pcs-astreintes')
router.register(r'pcs-pieces', PieceJointePCSViewSet, basename='pcs-pieces')
router.register(r'habitations', HabitationViewSet)
router.register(r'types-bien', TypeBienViewSet, basename='type-bien')
router.register(r'rapprochements-biens', RapprochementBienViewSet, basename='rapprochement-bien')
router.register(r'habitations-commentaires', HabitationCommentaireViewSet)
router.register(r'habitations-historique', HabitationHistoriqueViewSet)
router.register(r'rattachements-habitations', RattachementHabitationViewSet)
router.register(r'modules-degats', ModuleDegatsCriseViewSet)
router.register(r'pieces-identite-reserve', PieceIdentiteReserveViewSet)
router.register(r'plans-missions-modeles', PlanMissionModeleViewSet)
# Associations agréées de sécurité civile : catalogue des titres, titres détenus, liens
# d'invitation et circuit de recrutement (voir core/recrutement_association.py).
router.register(r'qualifications', QualificationViewSet)
router.register(r'qualifications-membres', QualificationMembreViewSet)
router.register(r'invitations-association', InvitationAssociationViewSet)
# Campagnes de disponibilite : solliciter en masse ses benevoles sur une periode (voir
# CampagneDisponibiliteViewSet).
router.register(r'campagnes-disponibilite', CampagneDisponibiliteViewSet)
# Mobilisation d'une association sur une crise, de l'appel au retour (15/12/2026).
router.register(r'mobilisations', MobilisationViewSet, basename='mobilisation')
router.register(r'modeles-vehicule', ModeleVehiculeViewSet, basename='modele-vehicule')
router.register(r'vehicules', VehiculeViewSet, basename='vehicule')
router.register(r'dotations', DotationViewSet, basename='dotation')
router.register(r'modeles-dispositif', ModeleDispositifViewSet, basename='modele-dispositif')
# Suivi du relogement des familles sinistrées (voir core/relogement.py).
router.register(r'dossiers-relogement', DossierRelogementViewSet)
# Planning d'équipe : qui tient quel créneau (voir core/planning_equipe.py).
router.register(r'creneaux-equipe', CreneauEquipeViewSet)
router.register(r'candidatures-association', CandidatureAssociationViewSet)

from .views_organisation import (  # noqa: E402
    CentrePilotageView, CentresPilotageView, EtatCentreView, OrganisationView, RevueDroitsDecisionView, RevueDroitsExportView,
    RevueDroitsView, SituationPilotageView, TableauRadioMeshCoreView, TableauRadioMeshCoreNoeudView,
)

urlpatterns = [
    path('', include(router.urls)),
    path('territoire/', TerritoireView.as_view(), name='territoire'),
    path('territoire/alertes/', AlertesTerritoireView.as_view(), name='territoire_alertes'),
    path('territoire/cartes/', CartesTerritoireView.as_view(), name='territoire_cartes'),
    re_path(r'^territoire/cartes/(?P<territoire>9[78][0-9])/(?P<version>[0-9]{8}(?:-[0-9]{1,4})?)/(?P<fichier>tuiles\.pmtiles|assets\.zip)$',
            FichierCartesTerritoireView.as_view(), name='territoire_cartes_fichier'),
    # path('auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),

    #add by Laura

    path('token/', MyTokenObtainPairView.as_view(), name='token_obtain_pair'),
    # Connexion en étapes et second facteur (15/11/2026) — voir core/views_connexion.py.
    path('connexion/debut/', ConnexionDebutView.as_view(), name='connexion_debut'),
    path('connexion/code/', ConnexionCodeView.as_view(), name='connexion_code'),
    path('connexion/envoyer-code/', ConnexionEnvoyerCodeView.as_view(), name='connexion_envoyer_code'),
    path('second-facteur/', SecondFacteurEtatView.as_view(), name='second_facteur'),
    path('second-facteur/preparer/', SecondFacteurPreparerView.as_view(), name='second_facteur_preparer'),
    path('second-facteur/confirmer/', SecondFacteurConfirmerView.as_view(), name='second_facteur_confirmer'),
    path('second-facteur/envoyer-code/', SecondFacteurEnvoyerCodeView.as_view(), name='second_facteur_envoyer_code'),
    path('second-facteur/retirer/', SecondFacteurRetirerView.as_view(), name='second_facteur_retirer'),
    path('second-facteur/codes-secours/', SecondFacteurCodesSecoursView.as_view(), name='second_facteur_codes_secours'),
    path('token/refresh/', MyTokenRefreshView.as_view(), name='token_refresh'),
    path('token/blacklist/', TokenBlacklistView.as_view(), name='token_blacklist'),
    path('register/', RegisterView.as_view(), name='auth_register'),
    path('inscription/defi/', DefiInscriptionView.as_view(), name='inscription_defi'),
    # Fiche du benevole connecte : la relire, la completer, et choisir un mot de passe
    # (voir MaFicheBenevoleView). Hors du routeur : elle n'a pas d'identifiant, c'est
    # toujours celle de l'appelant.
    path('ma-fiche-benevole/', MaFicheBenevoleView.as_view(), name='ma_fiche_benevole'),
    path('definir-mon-mot-de-passe/', DefinirMonMotDePasseView.as_view(),
         name='definir_mon_mot_de_passe'),
    # Guichet de declaration de SES disponibilites. Ecrit dans DisponibiliteOperationnelle,
    # le seul moteur du projet : ce n'est pas une seconde source, c'est un acces simplifie
    # (voir MesDisponibilitesView).
    path('mes-disponibilites/', MesDisponibilitesView.as_view(), name='mes_disponibilites'),
    # « Je ne suis pas disponible » : la reponse negative a une campagne, dite en un geste.
    path('mes-disponibilites/indisponible/', RepondreIndisponibleView.as_view(),
         name='repondre_indisponible'),
    # Application mobile : le telephone se presente, lit ses notifications, dit ce qu'il en a
    # fait (voir core/views_application.py).
    # Les demandes de mobilisation adressees a l'appelant : il en presente le QR code.
    path('mes-mobilisations/', MesMobilisationsView.as_view(), name='mes_mobilisations'),
    # Recherche d'adresse relayee par le serveur : le navigateur n'appelle plus la Base adresse
    # (voir core/views_adresses.py).
    path('adresses/recherche/', RechercheAdresseView.as_view(), name='adresses_recherche'),
    path('adresses/inverse/', GeocodageInverseView.as_view(), name='adresses_inverse'),
    path('zone-atteignable/', ZoneAtteignableView.as_view(), name='zone_atteignable'),
    # Vigilance Meteo-France : lecture de la copie en base (voir core/meteo_france.py).
    path('vigilance-meteo/', VigilanceMeteoView.as_view(), name='vigilance_meteo'),
    path('vigilance-meteo/vignette/<str:echeance>/', VignetteVigilanceMeteoView.as_view(),
         name='vigilance_meteo_vignette'),
    # Evenements routiers (Bison Fute) et stations de carburant : copies en base elles aussi.
    path('evenements-routiers/', EvenementsRoutiersView.as_view(), name='evenements_routiers'),
    path('stations-carburant/', StationsCarburantView.as_view(), name='stations_carburant'),
    path('observations-meteo/', ObservationsMeteoView.as_view(), name='observations_meteo'),
    path('pluie-prevue/', PluiePrevueView.as_view(), name='pluie_prevue'),
    path('pluie-prevue/image/', ImagePluieView.as_view(), name='pluie_prevue_image'),
    path('rafales-prevues/', RafalesPrevuesView.as_view(), name='rafales_prevues'),
    path('orages-de-feu/', PotentielOrageFeuView.as_view(), name='orages_de_feu'),
    path('orages-de-feu/image/', ImagePotentielOrageFeuView.as_view(), name='orages_de_feu_image'),
    # Partie publique « pour les copains » (28/11/2026), sans connexion : core/carte_ouverte.py.
    path('carte-ouverte/', views_carte_ouverte.ResumeOuvertView.as_view(), name='carte_ouverte'),
    path('carte-ouverte/radio/', views_carte_ouverte.RadioOuverteView.as_view(), name='carte_ouverte_radio'),
    path('carte-ouverte/radio/liaison/', views_carte_ouverte.LiaisonOuverteView.as_view(), name='carte_ouverte_liaison'),
    path('carte-ouverte/radio/couvertures/', views_carte_ouverte.CouverturesOuvertesView.as_view(), name='carte_ouverte_couvertures'),
    path('carte-ouverte/radio/couvertures/<uuid:pk>/geojson/', views_carte_ouverte.CouvertureOuverteGeojsonView.as_view(),
         name='carte_ouverte_couverture_geojson'),
    path('carte-ouverte/radio/sante/', views_carte_ouverte.SanteReseauView.as_view(), name='carte_ouverte_sante'),
    path('carte-ouverte/propagation/', views_carte_ouverte.PropagationOuverteView.as_view(), name='carte_ouverte_propagation'),
    path('carte-ouverte/propagation/tropo/image/', views_carte_ouverte.ImageTropoView.as_view(), name='carte_ouverte_tropo_image'),
    path('feux-suivis/', FeuxSuivisView.as_view(), name='feux_suivis'),
    path('orages/', OragesView.as_view(), name='orages'),
    path('cumuls-pluie/', CumulsPluieView.as_view(), name='cumuls_pluie'),
    path('veille/export-pdf/', ExportVeillePdfView.as_view(), name='veille_export_pdf'),
    path('cumuls-pluie/episode/', EpisodePluieView.as_view(), name='cumuls_pluie_episode'),
    path('cumuls-pluie/image/', ImageCumulPluieView.as_view(), name='cumuls_pluie_image'),
    path('pluie-au-point/', PluieAuPointView.as_view(), name='pluie_au_point'),
    path('orages/radar/', PluieRadarView.as_view(), name='orages_radar'),
    path('orages/radar/image/', ImagePluieRadarView.as_view(), name='orages_radar_image'),
    path('foudre/', FoudreView.as_view(), name='foudre'),
    path('blitzortung/', BlitzortungView.as_view(), name='blitzortung'),
    path('rafales-prevues/image/', ImageRafalesView.as_view(), name='rafales_prevues_image'),
    path('precipitations-hiver/', PrecipitationsHiverView.as_view(), name='precipitations_hiver'),
    path('precipitations-hiver/image/', ImagePrecipitationHiverView.as_view(), name='precipitations_hiver_image'),
    path('vent-prevu/', VentPrevuView.as_view(), name='vent_prevu'),
    path('vigilance-crues/', VigilanceCruesView.as_view(), name='vigilance_crues'),
    path('restrictions-eau/', RestrictionsEauView.as_view(), name='restrictions_eau'),
    path('zones-brulees/', ZonesBruleesView.as_view(), name='zones_brulees'),
    path('foyers-actifs/', FoyersActifsView.as_view(), name='foyers_actifs'),
    path('meteo-forets/', MeteoForetsView.as_view(), name='meteo_forets'),
    path('risque-avalanche/', RisqueAvalancheView.as_view(), name='risque_avalanche'),
    path('antennes-indisponibles/', AntennesIndisponiblesView.as_view(), name='antennes_indisponibles'),
    path('arretes-circulation/', ArretesCirculationView.as_view(), name='arretes_circulation'),
    path('circulation/', CirculationView.as_view(), name='circulation'),
    path('nappes/', NappesView.as_view(), name='nappes'),
    path('hauteurs-eau/', HauteursEauView.as_view(), name='hauteurs_eau'),
    path('niveaux-mer/', NiveauxMerView.as_view(), name='niveaux_mer'),
    path('qualite-air/', QualiteAirView.as_view(), name='qualite_air'),
    path('sante-urgences/', SanteUrgencesView.as_view(), name='sante_urgences'),
    path('radioactivite/', RadioactiviteView.as_view(), name='radioactivite'),
    # Organisation (arbre des institutions et de leurs filles) et revue des droits (23/11/2026).
    path('organisation/', OrganisationView.as_view(), name='organisation'),
    path('revue-droits/', RevueDroitsView.as_view(), name='revue-droits'),
    path('revue-droits/decision/', RevueDroitsDecisionView.as_view(), name='revue-droits-decision'),
    path('revue-droits/export/', RevueDroitsExportView.as_view(), name='revue-droits-export'),
    # Accès institutionnel limité (22/12/2026, core/acces_limite.py).
    path('preuve-noeud/', views_preuve_noeud.PreuvesNoeudView.as_view(), name='preuve-noeud'),
    path('preuve-noeud/demander/', views_preuve_noeud.DemanderPreuveView.as_view(), name='preuve-noeud-demander'),
    path('preuve-noeud/<uuid:pk>/confirmer/', views_preuve_noeud.ConfirmerPreuveView.as_view(),
         name='preuve-noeud-confirmer'),
    path('preuve-noeud/<uuid:pk>/valider/', views_preuve_noeud.ValiderPreuveView.as_view(),
         name='preuve-noeud-valider'),
    path('acces-limite/', views_acces_limite.MatriceAccesView.as_view(), name='acces-limite'),
    path('acces-limite/ouvertures/', views_acces_limite.OuverturesAccesView.as_view(), name='acces-limite-ouvertures'),
    path('acces-limite/choix/', views_acces_limite.ChoixOuvertureView.as_view(), name='acces-limite-choix'),
    path('acces-limite/ouvertures/<uuid:pk>/retirer/', views_acces_limite.OuvertureAccesRetraitView.as_view(),
         name='acces-limite-retirer'),
    path('tableau-radio-meshcore/', TableauRadioMeshCoreView.as_view(), name='tableau-radio-meshcore'),
    path('tableau-radio-meshcore/noeud/', TableauRadioMeshCoreNoeudView.as_view(), name='tableau-radio-meshcore-noeud'),
    # Plan de canaux phonie, talkies PMR446 et CB (13/12/2026, core/views_phonie.py).
    path('phonie/plan/', views_phonie.PlanPhonieView.as_view(), name='phonie-plan'),
    path('phonie/plan/proposer/', views_phonie.ProposerPhonieView.as_view(), name='phonie-proposer'),
    path('phonie/plan/cellule/', views_phonie.CellulePhonieView.as_view(), name='phonie-cellule'),
    # Messagerie interne (23/11/2026, core/views_conversations.py) : remplace Matrix.
    path('conversations/', views_conversations.ConversationsView.as_view(), name='conversations'),
    path('conversations/<uuid:ident>/messages/', views_conversations.MessagesConversationView.as_view(), name='conversation-messages'),
    path('conversations/a-trier/', views_conversations.ATrierView.as_view(), name='conversation-a-trier'),
    path('conversations/a-trier/<uuid:ident>/ranger/', views_conversations.RangerMessageView.as_view(), name='conversation-ranger'),
    path('radio/entendus/', views_conversations.RadioEntendusView.as_view(), name='radio-entendus'),
    path('radio/plan/', views_conversations.PlanRadioView.as_view(), name='radio-plan'),
    path('radio/lien-crise/', views_conversations.LienCriseView.as_view(), name='radio-lien-crise'),
    path('pilotage/centres/', CentresPilotageView.as_view(), name='pilotage-centres'),
    path('pilotage/centres/<uuid:ident>/', CentrePilotageView.as_view(), name='pilotage-centre'),
    path('pilotage/centres/<uuid:ident>/etat/', EtatCentreView.as_view(), name='pilotage-centre-etat'),
    path('pilotage/situation/', SituationPilotageView.as_view(), name='pilotage-situation'),
    path('seismes/', SeismesView.as_view(), name='seismes'),
    path('volcans/', VolcansView.as_view(), name='volcans'),
    path('defibrillateurs/', DefibrillateursView.as_view(), name='defibrillateurs'),
    # Points d'eau incendie (24/11/2026), voir core/points_eau.py.
    path('points-eau/', PointsEauView.as_view(), name='points-eau'),
    path('points-eau/proches/', PointsEauProchesView.as_view(), name='points-eau-proches'),
    path('points-eau/couverture/', CouverturePEIView.as_view(), name='points-eau-couverture'),
    path('points-eau/export/', ExportPEIView.as_view(), name='points-eau-export'),
    path('points-eau/import/', ImportPEIView.as_view(), name='points-eau-import'),
    path('signalements/export/', ExportSignalementsView.as_view(), name='signalements-export'),
    path('points-eau/signalements/', SignalementsPEIView.as_view(), name='points-eau-signalements'),
    path('points-eau/signalements/photo/', PhotoSignalementPEIView.as_view(), name='points-eau-signalement-photo'),
    path('points-eau/signalements/<uuid:ident>/decider/', DeciderSignalementPEIView.as_view(), name='points-eau-signalement-decider'),
    path('points-eau/signalements/<uuid:ident>/transmis/', TransmisSignalementPEIView.as_view(), name='points-eau-signalement-transmis'),
    # Circuit réflexe feu → points d'eau → binômes → cellule → CODIS (24/11/2026), core/circuit_eau.py.
    path('circuit-eau/', CircuitEauView.as_view(), name='circuit-eau'),
    path('circuit-eau/activer/', ActiverCircuitEauView.as_view(), name='circuit-eau-activer'),
    path('alertes-automatiques/', AlertesAutomatiquesView.as_view(), name='alertes-automatiques'),
    path('alertes-automatiques/regle/', RegleAlerteView.as_view(), name='alertes-automatiques-regle'),
    path('alertes-automatiques/destinataires/', DestinatairesAlerteView.as_view(), name='alertes-automatiques-destinataires'),
    path('alertes-automatiques/options/', OptionsAlertesView.as_view(), name='alertes-automatiques-options'),
    path('alertes-automatiques/coordinations/', CoordinationsAlertesView.as_view(), name='alertes-automatiques-coordinations'),
    path('alertes-automatiques/reprendre-modele/', ReprendreModeleView.as_view(), name='alertes-automatiques-reprendre-modele'),
    path('alertes-automatiques/toutes/', ToutesReglesAlerteView.as_view(), name='alertes-automatiques-toutes'),
    path('alertes-automatiques/moyens/', MoyensAlerteView.as_view(), name='alertes-automatiques-moyens'),
    path('alertes-automatiques/moyens/essai/', EssaiAlerteRadioView.as_view(), name='alertes-automatiques-essai-radio'),
    path('alertes-automatiques/moyens/passerelle/', PasserelleSecoursView.as_view(), name='alertes-automatiques-passerelle'),
    path('alertes-automatiques/moyens/canal/', CanalStructureView.as_view(), name='alertes-automatiques-canal'),
    path('alertes-automatiques/moyens/canal/passerelles/', PasserellesCanalStructureView.as_view(), name='alertes-automatiques-canal-passerelles'),
    path('alertes-automatiques/moyens/canal/region/', RegionRadioCanalView.as_view(), name='alertes-automatiques-canal-region'),
    path('canaux-alerte-radio/', CatalogueCanauxAlerteView.as_view(), name='canaux-alerte-radio'),
    path('canaux-alerte-radio/passerelles/', PasserellesCatalogueView.as_view(), name='canaux-alerte-radio-passerelles'),
    path('mes-preferences-alertes/', MesPreferencesAlertesView.as_view(), name='mes-preferences-alertes'),
    path('alertes-automatiques/historique/', AlertesHistoriqueView.as_view(), name='alertes-automatiques-historique'),
    path('alertes-automatiques/carte/', AlertesSurLaCarteView.as_view(), name='alertes-automatiques-carte'),
    path('alertes-automatiques/<uuid:alerte_id>/', AlerteNaturelleView.as_view(), name='alerte-naturelle'),
    path('alertes-automatiques/<uuid:alerte_id>/crise/', CriseDepuisAlerteView.as_view(), name='alerte-naturelle-crise'),
    path('alertes-automatiques/<uuid:alerte_id>/disponibilites/', DisponibilitesDepuisAlerteView.as_view(),
         name='alerte-naturelle-disponibilites'),
    path('circuit-eau/lien-codis/', LienCodisView.as_view(), name='circuit-eau-lien-codis'),
    path('circuit-eau/<uuid:ident>/etat/', EtatActivationPointEauView.as_view(), name='circuit-eau-etat'),
    path('public/codis/<str:jeton>/', CarteCodisPublicView.as_view(), name='carte-codis'),
    path('mon-appareil/', MonAppareilView.as_view(), name='mon_appareil'),
    # Coffre de la collectivité dans l'APK pilotage (04/12/2026, core/coffre_collectivite.py).
    path('mon-coffre/', MonCoffreView.as_view(), name='mon_coffre'),
    path('mon-coffre/efface/', CoffreEffaceView.as_view(), name='mon_coffre_efface'),
    path('radio-par-internet/', RadioParInternetView.as_view(), name='radio_par_internet'),
    path('appareils-collectivite/', AppareilsCollectiviteView.as_view(), name='appareils_collectivite'),
    path('activations-pcs/', ActivationsPCSView.as_view(), name='activations_pcs'),
    path('activations-pcs/cod/', CODView.as_view(), name='activation_pcs_cod'),
    path('activations-pcs/<uuid:pk>/', ActivationPCSView.as_view(), name='activation_pcs'),
    path('suivi-pcs/<str:jeton>/', SuiviPCSPublicView.as_view(), name='suivi_pcs'),
    path('suivi-pcs/<str:jeton>/bien-recu/', SuiviPCSBienRecuView.as_view(), name='suivi_pcs_bien_recu'),
    path('suivi-pcs/<str:jeton>/compte/', SuiviPCSCompteView.as_view(), name='suivi_pcs_compte'),
    path('appareils-collectivite/<uuid:pk>/', AppareilCollectiviteView.as_view(), name='appareil_collectivite'),
    path('appareils-collectivite/<uuid:pk>/perdu/', AppareilPerduView.as_view(), name='appareil_perdu'),
    path('mes-notifications/', MesNotificationsView.as_view(), name='mes_notifications'),
    path('mes-notifications/accuser/', AccuserNotificationsView.as_view(),
         name='accuser_notifications'),
    # Politique de conservation des pièces justificatives : régime, durée, base légale et
    # « pourquoi ». Affichée sur la page de dépôt comme sur la page de validation.
    path('conservation-pieces/', ConservationPiecesView.as_view(), name='conservation_pieces'),
    # Relais série depuis un navigateur : poste verrouillé où l'on ne peut rien installer, mais
    # dont l'USB fonctionne (voir core/relais_navigateur.py). Hors du routeur : la session est
    # toujours celle de l'appelant.
    path('relais-serie/', RelaisSerieView.as_view(), name='relais_serie'),
    # Règle du 14/11/2026 (core/canaux_locaux.py) : plan de canaux proposé au branchement d'une
    # radio Meshtastic, et annonce des canaux de crise et de commune sur Fr_EMCOM en local.
    path('relais-serie/plan-canaux/', RelaisPlanCanauxView.as_view(), name='relais_plan_canaux'),
    path('relais-serie/correspondances-canaux/', RelaisCorrespondancesCanauxView.as_view(), name='relais_correspondances_canaux'),
    path('relais-serie/annoncer/', RelaisAnnonceView.as_view(), name='relais_annoncer'),
    path('relais-serie/mesures/', RelaisMesuresView.as_view(), name='relais_mesures'),
    path('branding/', BrandingView.as_view(), name='branding'),
    path('branding/logo/', BrandingLogoView.as_view(), name='branding_logo'),
    # Le site installable comme une application (DOSSIER-PWA-INTERVENANTS.md).
    path('pwa/manifeste/', ManifestePwaView.as_view(), name='pwa_manifeste'),
    path('pwa/icone/', IconePwaView.as_view(), name='pwa_icone'),
    path('pwa/cle-push/', ClePushView.as_view(), name='pwa_cle_push'),
    path('sonde/', SondeView.as_view(), name='sonde'),
    path('releve-groupee/', ReleveGroupeeView.as_view(), name='releve-groupee'),
    path('validate-institution/', InstitutionValidationView.as_view(), name='validate_institution'),
    path('activate-account/<str:uidb64>/<str:token>/', AccountActivationView.as_view(), name='activate_account'),
    path('magic-login/<str:uidb64>/<str:token>/', MagicLoginView.as_view(), name='magic_login'),
    path('me/', UserMeView.as_view(), name='auth_me'),
    # Contexte de travail d'un compte multi-appartenance (mairie ET association) : voir
    # core/institution_courante.py. Hors du routeur — c'est toujours celui de l'appelant.
    path('me/institution-active/', InstitutionActiveView.as_view(), name='institution_active'),
    path('institutions/<uuid:pk>/export-donnees/', ExportDonneesInstitutionView.as_view(), name='export_donnees_institution'),
    path('rejoindre-collectivite/<str:jeton>/', RejoindreCollectiviteView.as_view(), name='rejoindre_collectivite'),
    path('me/perimetre/', PerimetreAdminView.as_view(), name='perimetre_admin'),
    path('verifier-mobilisation/<str:jeton>/', VerifierDemandeMobilisationView.as_view(), name='verifier_demande_mobilisation'),
    # Le meme verdict en JSON, pour le scanner integre a l'application (voir
    # VerifierDemandeMobilisationJsonView). Sous le meme prefixe, parce que c'est le meme fait
    # public : le jeton EST l'autorisation.
    path('verifier-mobilisation/<str:jeton>/donnees/',
         VerifierDemandeMobilisationJsonView.as_view(),
         name='verifier_demande_mobilisation_json'),
    path('change-password/', ChangePasswordView.as_view(), name='auth_change_password'),
    path('reset-password/request/', PasswordResetRequestView.as_view(), name='reset_password_request'),
    path('reset-password/<str:uidb64>/<str:token>/', PasswordResetConfirmView.as_view(), name='reset_password_confirm'),
    path('stats/dashboard/', DashboardStatsView.as_view(), name='dashboard_stats'),
    path('monitoring/grafana-token/', GrafanaTokenView.as_view(), name='grafana_token'),
    path('sante-sources/', SanteSourcesView.as_view(), name='sante_sources'),
    path('mesh-local/detecter/', MeshLocalDetecterView.as_view(), name='mesh_local_detecter'),
    # Fédération carte-live-meshtastic : relais d'infrastructure publiés pour les cartes des
    # départements voisins. AllowAny par nature du format, désactivée par défaut.
    path('federation/', FederationCarteLiveView.as_view(), name='federation_carte_live'),
    path('imports/apercu/', ImportApercuView.as_view(), name='import_apercu'),
    path('rattachements-mairie/', RattachementsMairieView.as_view(), name='rattachements_mairie'),
    path('imports/personnel-communal/', ImportPersonnelCommunalView.as_view(), name='import_personnel_communal'),
    path('imports/personnel-communal/exemple/', ImportPersonnelCommunalExempleView.as_view(), name='import_personnel_communal_exemple'),
    path('imports/personnel-communal/saisie/', SaisiePersonnelCommunalView.as_view(), name='saisie_personnel_communal'),
    path('imports/institutions/', ImportInstitutionsView.as_view(), name='import_institutions'),
    path('imports/institutions/exemple/', ImportInstitutionsExempleView.as_view(), name='import_institutions_exemple'),
    path('imports/correspondants-pcs/', ImportCorrespondantsPCSView.as_view(), name='import_correspondants_pcs'),
    path('imports/correspondants-pcs/exemple/', ImportCorrespondantsPCSExempleView.as_view(), name='import_correspondants_pcs_exemple'),
    path('imports/interlocuteurs-pcs/', ImportInterlocuteursPCSView.as_view(), name='import_interlocuteurs_pcs'),
    path('imports/interlocuteurs-pcs/exemple/', ImportInterlocuteursPCSExempleView.as_view(), name='import_interlocuteurs_pcs_exemple'),
    path('imports/materiel-point/', ImportMaterielPointView.as_view(), name='import_materiel_point'),
    path('imports/materiel-point/exemple/', ImportMaterielPointExempleView.as_view(), name='import_materiel_point_exemple'),
    path('types-a-lecoute/', TypesALecouteView.as_view(), name='types_a_lecoute'),
    path('crises/<str:crise_id>/cellule/', CelluleCriseView.as_view(), name='cellule_crise'),
    path('crises/<str:crise_id>/cellule/urgences/', CelluleUrgencesView.as_view(), name='cellule_urgences'),
    # Avant la route à paramètre : « perimetre » serait sinon capté comme un code commune.
    path('simulation-inondation/perimetre/', SimulationInondationPerimetreView.as_view(), name='simulation_inondation_perimetre'),
    path('simulation-inondation/<str:commune_code>/', SimulationInondationView.as_view(), name='simulation_inondation'),
    path('simulation-inondation/<str:commune_code>/adresses/', SimulationInondationAdressesView.as_view(), name='simulation_inondation_adresses'),
    path('simulation-inondation/<str:commune_code>/ruissellement/', SimulationRuissellementView.as_view(), name='simulation_ruissellement'),
    path('simulation-inondation/<str:commune_code>/niveau-observe/', SimulationInondationNiveauObserveView.as_view(), name='simulation_inondation_niveau_observe'),
    path('simulation-inondation/<str:commune_code>/georisques/', SimulationInondationGeorisquesView.as_view(), name='simulation_inondation_georisques'),
    path('imports/habitations/', ImportHabitationsView.as_view(), name='import_habitations'),
    path('imports/habitations/exemple/', ImportHabitationsExempleView.as_view(), name='import_habitations_exemple'),
    path('ma-position/', MaPositionView.as_view(), name='ma_position'),
    path('positions-equipes/', PositionsEquipesView.as_view(), name='positions_equipes'),
    path('matrix/positions/', PositionMatrixView.as_view(), name='matrix_positions'),
    path('logements-disponibles/', LogementsDisponiblesView.as_view(), name='logements_disponibles'),
    path('affecter-logement/', AffecterLogementView.as_view(), name='affecter_logement'),
    path('fiche-intervenant/', FicheIntervenantView.as_view(), name='fiche_intervenant'),
    path('fiche-materiel/', FicheMaterielView.as_view(), name='fiche_materiel'),
    
    # URLs pour la suppression via token
    path('delete-request/<str:token>/', DeleteRequestView.as_view(), name='delete_request'),
    path('delete-offer/<str:token>/', DeleteOfferView.as_view(), name='delete_offer'),
    path('confirmer-affectation-benevole/<str:token>/<str:reponse>/', ConfirmerAffectationBenevoleView.as_view(), name='confirmer_affectation_benevole'),
    path('delete-information/<str:token>/', DeleteInformationView.as_view(), name='delete_information'),
    path('engagement-ressource/<str:token>/', EngagementRessourcePublicView.as_view(), name='engagement_ressource_public'),
    path('accuser-reception-pcs/<str:token>/', AccuserReceptionAlertePCSPublicView.as_view(), name='accuser_reception_alerte_pcs'),
    path('dossier-pcs/', DossierPCSView.as_view(), name='dossier_pcs'),
    path('compteurs-menu/', CompteursMenuView.as_view(), name='compteurs-menu'),
    path('pcs-fiches-conseil/', FichesConseilView.as_view(), name='pcs_fiches_conseil'),
    path('dossier-pcs/revisions/', RevisionPCSView.as_view(), name='dossier_pcs_revisions'),
    path('dossier-pcs/document/', DocumentPCSView.as_view(), name='dossier_pcs_document'),
    path('dossier-pcs/kit-papier/', KitPapierPCCView.as_view(), name='dossier_pcs_kit_papier'),
    path('dossier-pcs/dicrim/', DicrimView.as_view(), name='dossier_pcs_dicrim'),
    path('dossier-pcs/enjeux-exposes/', EnjeuxExposesView.as_view(), name='dossier_pcs_enjeux_exposes'),
    path('dossier-pcs/zonages-officiels/', ZonagesOfficielsView.as_view(), name='dossier_pcs_zonages_officiels'),
    path('dossier-pcs/georisques/', GeorisquesView.as_view(), name='dossier_pcs_georisques'),
    path('dossier-pcs/georisques/rapport/', RapportGeorisquesView.as_view(), name='dossier_pcs_georisques_rapport'),
    path('rapports/recevoir/<str:jeton>/', RecevoirRapportView.as_view(), name='rapport_recevoir'),
    path('formulaires-terrain-types/', TypesQuestionView.as_view(), name='formulaires_terrain_types'),
    path('animaux/reponse-ordre/', ReponseOrdreView.as_view(), name='animaux-reponse-ordre'),
    path('animaux/synthese/', SyntheseAnimauxView.as_view(), name='animaux-synthese'),
    path('point-de-situation/', PointDeSituationView.as_view(), name='point_de_situation'),
    path('synthese-communes/', SyntheseCommunesView.as_view(), name='synthese_communes'),
    path('demarrage-pcs/', DemarragePCSView.as_view(), name='demarrage_pcs'),
    path('demarrage-pcs/amorcage/', AmorcageCommuneView.as_view(), name='amorcage_commune'),
    path('mon-engagement/', EngagementPersonnelView.as_view(), name='mon_engagement'),
    path('mon-releve/', MonReleveView.as_view(), name='mon_releve'),
    path('releves-equipe/', RelevesEquipeView.as_view(), name='releves_equipe'),
    path('mon-releve/<uuid:ligne_id>/', MonReleveLigneView.as_view(), name='mon_releve_ligne'),
    path('mon-releve/<uuid:ligne_id>/frais/', FraisLigneView.as_view(), name='mon_releve_frais'),
    path('mon-releve/<uuid:ligne_id>/frais/<uuid:fid>/', FraisLigneView.as_view(), name='mon_releve_frais_detail'),
    path('mon-releve/kilometrique/', MonReleveKmView.as_view(), name='mon_releve_km'),
    path('frais-deplacement/<uuid:fid>/justificatif/', JustificatifFraisView.as_view(), name='frais_justificatif'),
    path('mes-vehicules/', MesVehiculesView.as_view(), name='mes_vehicules'),
    path('mes-vehicules/<uuid:vid>/', MonVehiculeView.as_view(), name='mon_vehicule'),
    # Manifestations d'association et bénévolat (26/11/2026, core/manifestations.py, core/benevolat.py).
    path('carte-terrain/perimetre/', views_carte_terrain.PerimetreCarteView.as_view(), name='carte_terrain_perimetre'),
    path('carte-terrain/veille/', views_carte_terrain.VeilleTerrainView.as_view(), name='carte_terrain_veille'),
    # Navigateur hors ligne (28/11/2026) : voir core/itineraire.py.
    # APK « Pilotage » (01/12/2026) : jamais publique, téléchargée depuis l'administration.
    path('applications/pilotage/', views_applications.VersionApplicationPilotageView.as_view(), name='application_pilotage'),
    path('institutions/<uuid:institution_id>/plan-emplacements/', views_radio.PlanEmplacementsView.as_view(),
         name='plan_emplacements'),
    path('applications/pilotage/telecharger/', views_applications.TelechargerApplicationPilotageView.as_view(),
         name='application_pilotage_telecharger'),
    path('itineraire/couverture/', views_itineraire.CouvertureItineraireView.as_view(), name='itineraire_couverture'),
    path('itineraire/fermetures/', views_itineraire.FermeturesItineraireView.as_view(), name='itineraire_fermetures'),
    path('itineraire/secours/', views_itineraire.SecoursItineraireView.as_view(), name='itineraire_secours'),
    re_path(r'^itineraire/tuile/(?P<version>[0-9]{8}(?:-[0-9]{1,4})?)/(?P<chemin>[0-2]/[0-9]{3}/[0-9]{3}(?:/[0-9]{3})?\.gph\.gz)$',
            views_itineraire.TuileItineraireView.as_view(), name='itineraire_tuile'),
    path('marqueurs-terrain/', views_marqueurs.MarqueursTerrainView.as_view(), name='marqueurs_terrain'),
    path('marqueurs-terrain/<uuid:pk>/', views_marqueurs.MarqueurTerrainView.as_view(), name='marqueur_terrain'),
    # Parc radio et plans de canaux (17/12/2026)
    path('parc-radio/', views_parc_radio.ParcRadioView.as_view(), name='parc_radio'),
    path('parc-radio/radios/', views_parc_radio.RadiosView.as_view(), name='parc_radio_radios'),
    path('parc-radio/radios/<uuid:rid>/', views_parc_radio.RadioView.as_view(), name='parc_radio_radio'),
    path('parc-radio/radios/<uuid:rid>/programmee/', views_parc_radio.RadioProgrammeeView.as_view(), name='parc_radio_programmee'),
    path('parc-radio/plans/', views_parc_radio.PlansView.as_view(), name='parc_radio_plans'),
    path('parc-radio/plans/<uuid:pid>/', views_parc_radio.PlanView.as_view(), name='parc_radio_plan'),
    path('parc-radio/plans/<uuid:pid>/chirp/', views_parc_radio.PlanChirpView.as_view(), name='parc_radio_chirp'),
    path('parc-radio/plans/<uuid:pid>/mesh/', views_parc_radio.PlanMeshView.as_view(), name='parc_radio_plan_mesh'),
    path('parc-radio/plans/<uuid:pid>/mesh/qr/', views_parc_radio.PlanMeshQrView.as_view(), name='parc_radio_plan_mesh_qr'),
    path('parc-radio/plans/<uuid:pid>/aligner/', views_parc_radio.PlanAlignerView.as_view(), name='parc_radio_plan_aligner'),
    path('parc-radio/plans-partages/', views_parc_radio.PlansPartagesView.as_view(), name='parc_radio_plans_partages'),
    path('parc-radio/referents/', views_parc_radio.ReferentTransmissionsView.as_view(), name='parc_radio_referents'),
    path('mes-radios/', views_parc_radio.MesRadiosView.as_view(), name='mes_radios'),
    path('parc-radio/radios/<uuid:rid>/panne/', views_parc_radio.RadioPanneView.as_view(), name='parc_radio_panne'),
    path('parc-radio/radios/<uuid:rid>/etiquette/', views_parc_radio.RadioEtiquetteView.as_view(), name='parc_radio_etiquette'),
    path('parc-radio/sorties/', views_parc_radio.SortiesView.as_view(), name='parc_radio_sorties'),
    path('parc-radio/retours/', views_parc_radio.RetoursView.as_view(), name='parc_radio_retours'),
    path('parc-radio/bons/<str:nature>/<uuid:bid>/', views_parc_radio.BonView.as_view(), name='parc_radio_bon'),
    path('token/page/', views_parc_radio.JetonsPageView.as_view(), name='jetons_page'),
    path('manifestations/', views_manifestations.ManifestationsView.as_view(), name='manifestations'),
    path('manifestations/mon-calendrier.ics', views_manifestations.MonCalendrierView.as_view(), name='manifestations_ical'),
    path('manifestations/<uuid:pk>/', views_manifestations.ManifestationView.as_view(), name='manifestation'),
    path('manifestations/<uuid:pk>/geste/', views_manifestations.ManifestationGesteView.as_view(), name='manifestation_geste'),
    path('manifestations/<uuid:pk>/postes/', views_manifestations.PostesView.as_view(), name='manifestation_postes'),
    path('manifestations/<uuid:pk>/documents/', views_manifestations.DocumentsManifestationView.as_view(), name='manifestation_documents'),
    path('manifestations/<uuid:pk>/documents/<uuid:doc>/', views_manifestations.DocumentsManifestationView.as_view(), name='manifestation_document'),
    path('manifestations/<uuid:pk>/contacts/', views_manifestations.ContactsManifestationView.as_view(), name='manifestation_contacts'),
    path('manifestations/<uuid:pk>/contacts/<uuid:cid>/', views_manifestations.ContactsManifestationView.as_view(), name='manifestation_contact'),
    path('manifestations/partages/<uuid:pid>/pcs/', views_manifestations.PcsPartageView.as_view(), name='partage_pcs'),
    path('manifestations/partages/<uuid:pid>/arrete/', views_manifestations.ArretePartageView.as_view(), name='partage_arrete'),
    path('manifestations-commune/', views_manifestations.ManifestationsCommuneView.as_view(), name='manifestations_commune'),
    path('manifestations-commune/<uuid:pid>/', views_manifestations.PartageCommuneView.as_view(), name='partage_commune'),
    path('manifestations/postes/<uuid:pid>/', views_manifestations.PosteView.as_view(), name='manifestation_poste'),
    path('manifestations/inscriptions/<uuid:iid>/pointer/', views_manifestations.PointageView.as_view(), name='manifestation_pointer'),
    path('benevolat/', views_manifestations.BenevolatView.as_view(), name='benevolat'),
    path('benevolat/reglages/', views_manifestations.ReglagesBenevolatView.as_view(), name='benevolat_reglages'),
    path('benevolat/export/', views_manifestations.ExportBenevolatView.as_view(), name='benevolat_export'),
    path('benevolat/releve-km/', views_manifestations.ReleveKmBureauView.as_view(), name='benevolat_releve_km'),
    path('benevolat/abandons/<uuid:aid>/', views_manifestations.AbandonGesteView.as_view(), name='benevolat_abandon'),
    path('benevolat/abandons/<uuid:aid>/recu/', views_manifestations.RecuFiscalView.as_view(), name='benevolat_recu'),
    path('mon-releve/abandon/', views_manifestations.MonAbandonView.as_view(), name='mon_abandon'),
    # Une association existante rejoint le réseau ; son étendue d'intervention (26/11/2026).
    path('associations/etendue/', views_adhesion.EtendueView.as_view(), name='association_etendue'),
    path('associations/invitation/', views_adhesion.ApercuInvitationView.as_view(), name='association_invitation_apercu'),
    path('associations/annuaire/', views_adhesion.AnnuaireAssociationsView.as_view(), name='associations_annuaire'),
    path('associations/demandes/', views_adhesion.DemandesAdhesionView.as_view(), name='adhesion_demandes'),
    path('associations/demandes/<uuid:pk>/', views_adhesion.DemandeAdhesionGesteView.as_view(), name='adhesion_demande'),
    path('associations/<uuid:pk>/echelon/', views_adhesion.EchelonAssociationView.as_view(), name='association_echelon'),
    path('dons/catalogue/', CatalogueDonsView.as_view(), name='dons_catalogue'),
    path('dons/avis/', AvisDonsPublicsView.as_view(), name='dons_avis'),
    path('stocks/etat/', EtatStockView.as_view(), name='stocks_etat'),
    path('stocks/import/', ImportStockView.as_view(), name='stocks_import'),
    path('stocks/disponibilite/', DisponibiliteStockView.as_view(), name='stocks_disponibilite'),
    path('stocks/inventaire/', InventaireStockView.as_view(), name='stocks_inventaire'),
    path('stocks/points/<uuid:point_id>/', StockPointView.as_view(), name='stocks_point'),
    path('stocks/points/<uuid:point_id>/<str:geste>/', StockPointView.as_view(), name='stocks_point_geste'),
    path('couches-carto/', CouchesCartoView.as_view(), name='couches_carto'),
    path('couches-carto/quartiers/importer/', ImportQuartiersView.as_view(), name='couches_carto_importer_quartiers'),
    path('couches-carto/carroyage/', CarroyageSecoursView.as_view(), name='couches_carto_carroyage'),
    path('couches-carto/<str:couche>/', CoucheCartoView.as_view(), name='couche_carto'),
    path('alertes-population/', AlertesPopulationView.as_view(), name='alertes_population'),
    path('alertes-population/abonnement/', AbonnementAlerteView.as_view(), name='alertes_population_abonnement'),
    path('alertes-population/collectivites/', CollectivitesAlerteView.as_view(), name='alertes_population_collectivites'),
    path('repondre-offre/<str:token>/', OfferReponsePublicView.as_view(), name='offer_reponse_public'),
    path('edit-request/<str:token>/', RequestEditionPublicView.as_view(), name='request_edition_public'),
    path('edit-information/<str:token>/', InformationEditionPublicView.as_view(), name='information_edition_public'),
]
