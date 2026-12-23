import datetime
import hashlib
import secrets
import uuid
import os
from django.contrib.auth.models import AbstractUser, Group, Permission
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.contrib.gis.db import models as gis_models
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from core.validators import validate_image_file
from .validators import (
    validate_convention_file, validate_identity_document_file, validate_image_file,
)
from .crypto_fields import EncryptedTextField, EncryptedEmailField, EncryptedJSONField, blind_index
from .file_crypto import get_encrypted_file_storage
from .coffre import ScelleTextField, get_coffre_file_storage

# ── Modules extraits de ce fichier (bloc tenu par l'outil de fractionnement) ──
# Le code de ces noms vit dans le module indiqué ; ils restent importables d'ici.
# Un module extrait n'importe jamais ce fichier-ci au premier niveau.
from .models_base import (  # noqa: F401
    EXTENSIONS_RANGEES,
    extension_sure,
    secure_user_photo_path,
    institution_branding_path,
    secure_crisis_photo_path,
    secure_demande_photo_path,
    secure_demande_galerie_photo_path,
    secure_information_photo_path,
    secure_animaux_photo_path,
    secure_offre_photo_path,
    secure_controle_vehicule_photo_path,
    secure_offre_galerie_photo_path,
    secure_recherche_personne_photo_path,
    UserRole,
    Status,
    Environment,
    EnvironmentScopedModel,
    Beneficiaire,
    CategorieAnimaux,
    CODE_BENEFICIAIRE,
    CODE_CATEGORIE_ANIMAUX,
    Creneau,
    PosteCellule,
    secure_document_path,
    secure_recherche_photo_path,
    _jeton_collectivite,
    _jeton_invitation,
)
from .models_mesh_commun import (  # noqa: F401
    PROTOCOLES_RADIO,
    DirectionMessageMesh,
    StatutMessageMesh,
    ProtocoleMesh,
    SourceLiaisonMeshtastic,
    TENTATIVES_MAX_TACHE_ADMIN,
    DELAI_RECLAMATION_TACHE_ADMIN_S,
    StatutTacheAdminMeshtastic,
)
from .models_veille import (  # noqa: F401
    ConfigurationAlerteSismique,
    SeismeDiffuse,
    ReleveSourceOuverte,
    EvenementRoutier,
    StationCarburant,
    ObservationMeteo,
    FoyerActif,
    ConfigurationAlerteFeu,
    FoyerSignale,
    MesureRadioactivite,
    Seisme,
    Defibrillateur,
    IndicateurSante,
    ArreteCirculation,
    StationCirculation,
    PointQualiteAir,
    AntenneIndisponible,
    Maregraphe,
    StationHydrometrique,
    RisqueAvalanche,
    TronconVigilanceCrues,
    RestrictionEau,
    ZoneBrulee,
    DangerFeuForet,
    ReleveMeteoForets,
    ImagePluie,
    ImageRafales,
    CelluleOrage,
    ImageRadarOrage,
    ImpactFoudre,
    RadarMeteo,
    ImpactBlitzortung,
    ProduitFoudre,
    PluieCommunesImage,
    PrevisionPluieCommune,
    ImageRadarEstimee,
    PotentielOrageFeu,
    PropagationTropo,
    ReleveEspace,
    ProduitFeuMTG,
    DetectionFeuMTG,
    FeuSuivi,
    CumulPluieCommune,
    AnalyseOrages,
    ChampVent,
    ImagePrecipitationHiver,
    VigilanceMeteo,
    VignetteVigilanceMeteo,
    ConfigurationAlerteVigilance,
)
from .models_meshcore import (  # noqa: F401
    MeshCoreConnexionType,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    AlerteMeshSOS,
    MessageMeshLog,
    TypeCommandeMeshCore,
    StatutCommandeMeshCore,
    CommandeMeshCore,
    StatutTraceroute,
    TracerouteMeshCore,
    RelaisMeshCore,
    CanalMeshCore,
    ProvisionCanalMeshCore,
    RoleCompteMqtt,
    CompteMqtt,
    CanalMeshCoreDetecte,
    CanalMeshCoreObsolete,
    EmplacementCompagnonMeshCore,
    PlanEmplacements,
    MessageCanalMeshCore,
    TypeContactMeshCore,
    ContactMeshCore,
    TypeTacheAdminMeshCore,
    TACHES_ADMIN_MESHCORE_ECRITURE,
    TACHES_ADMIN_MESHCORE_SESSION,
    TACHES_ADMIN_MESHCORE_LOCALES_LECTURE,
    TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE,
    TACHES_ADMIN_MESHCORE_LOCALES,
    TacheAdminMeshCore,
    LiaisonMeshCore,
    ReleveVoisinageMeshCore,
    CompteurPaquetsMeshCore,
    SourceObservateurMeshCore,
    NoeudPublicMeshCore,
    EtatObservateurMeshCore,
    MesureRadioMeshCore,
)
from .models_meshtastic import (  # noqa: F401
    MeshtasticConnexionType,
    CompagnonMeshtastic,
    CanalMeshtastic,
    ContactMeshtastic,
    MesureTelemetrieMeshtastic,
    CompteurPaquetsMeshtastic,
    LiaisonMeshtastic,
    NoeudUtilisateurMeshtastic,
    MessageMeshtasticLog,
    MessageCanalMeshtastic,
    TypeTacheAdminMeshtastic,
    TACHES_ADMIN_ECRITURE,
    TACHES_ADMIN_SUR_UN_NOEUD,
    NOM_LONG_MAX_OCTETS,
    NOM_COURT_MAX_OCTETS,
    PUISSANCE_MAX_DBM,
    PUISSANCE_MAX_ABSOLUE_DBM,
    PUISSANCE_MIN_DBM,
    TacheAdminMeshtastic,
    EtatNoeudEquipe,
    NoeudEquipe,
    ConfigurationNoeudMeshtastic,
)
from .models_alertes import (  # noqa: F401
    PorteeAlerte,
    RegleAlerte,
    NiveauReceptionAlerte,
    PreferencesAlertes,
    MoyensAlerteRadio,
    CanalAlerte,
    PasserelleAlerte,
    DiffusionAlerteRadio,
    AlerteTerritoriale,
    AlerteNaturelle,
    VigilanceDiffusee,
)
from .models_comptes import (  # noqa: F401
    UserManager,
    User,
    SecondFacteur,
    CodeSecours,
    FreinConnexion,
    CompteurInscription,
    AppareilConnu,
    RevueDroits,
)
from .models_territoire import (  # noqa: F401
    Commune,
    PointCommune,
    AdresseBAN,
    Departement,
    TYPES_COLLECTIVITE_TERRITORIALE,
    _assurer_zone_mon_territoire,
    Zone,
    CarreSecours,
)
from .models_crises import (  # noqa: F401
    TypeCrise,
    Crisis,
    TypeImplication,
    StatutImplication,
    ImplicationInstitution,
    ContributionZoneCommune,
    ZoneAjouteeCrise,
    TypeDemandeMobilisation,
    StatutDemandeMobilisation,
    DemandeMobilisation,
)
from .models_soumissions import (  # noqa: F401
    DureeHebergement,
    TypeLoyer,
    TypeLogement,
    NiveauLogement,
    AccesEtage,
    HebergementDetailsMixin,
    RequestType,
    Request,
    RequestPhoto,
    InformationType,
    Information,
    OfferType,
    TypeTransportOffre,
    TypeMateriel,
    CuveContenu,
    TypeSoutien,
    LivraisonMateriel,
    VisibiliteOffre,
    Offer,
    OfferMessage,
    OfferPhoto,
    DisponibiliteOffre,
    DepotClient,
)
from .models_habitations import (  # noqa: F401
    StatutEvaluationHabitation,
    NatureDegatsHabitation,
    StatutChantierHabitation,
    Habitation,
    TypeBien,
    ConstatTerrain,
    PieceEnvoyee,
    StatutRapprochementBien,
    RapprochementBien,
    HabitationCommentaire,
    HabitationHistorique,
    StatutPointageTerrain,
    PointageTerrain,
    TypeLienHabitation,
    StatutRattachementHabitation,
    RattachementHabitation,
    ModuleDegatsCrise,
    TypeSolutionRelogement,
    TitreOccupation,
    StatutDossierRelogement,
    DossierRelogement,
    SolutionRelogement,
)
from .models_risques import (  # noqa: F401
    GrilleAltimetrieCommune,
    GrilleRuissellementCommune,
    PalierInondationSimule,
    ProcedurePPR,
    ServitudePPR,
    ZoneUrbanisme,
    ReleveGeorisques,
    RelevePPR,
    ZonageOfficiel,
    AdresseSimuleeInondation,
    StatutTacheInondation,
    TypeTacheInondation,
    TacheSimulationInondation,
    RisqueMajeurType,
    RisqueCommunal,
    SourceSiteSensible,
    CategorieSiteSensible,
    EchelonCompetence,
    ECHELON_PAR_NIVEAU_SECTEUR,
    StatutSiteSensible,
    SiteSensible,
    SuiviSiteSensible,
    StatutImportOpenData,
    ImportOpenData,
)
from .models_radio import (  # noqa: F401
    TypeSalonEquipe,
    SalonMatrixEquipe,
    SalonMatrixMission,
    TypeSalonInstitution,
    SalonMatrixInstitution,
    TransportRelais,
    DiffusionCanalMeshtastic,
    SessionRelaisNavigateur,
    PointAltitude,
    CalibrationRadio,
    StatutCouvertureRadio,
    CouvertureRadioSite,
    NiveauAccesRadio,
    MoyenAdminRadio,
    StatutPreuveRadio,
    RattachementNoeudRadio,
    StatutDemandeAccesRadio,
    DemandeAccesRadio,
    FamilleCanal,
    PlanCanaux,
    CanalPlan,
    EmplacementMesh,
    PreuveNoeud,
)
from .models_elevage import (  # noqa: F401
    EspeceElevage,
    CATEGORIE_PAR_ESPECE,
    AutonomieEvacuation,
    EtatLotAnimaux,
    DeclarantLot,
    EtatElectricite,
    LotAnimaux,
    TypeAccueilAnimaux,
    AccueilAnimaux,
    NiveauOrdreAnimaux,
    OrdreEvacuationAnimaux,
    ReponseOrdreAnimaux,
    LotOrdreAnimaux,
    SensTransfert,
    StatutTransfert,
    TransfertAnimaux,
    TypeSignalementAnimaux,
    StatutSignalementAnimaux,
    SignalementAnimaux,
    NatureLivraison,
    StatutLivraison,
    LivraisonAnimaux,
)
from .models_cellule import (  # noqa: F401
    DecisionCellule,
    ActionCellule,
    JalonCrise,
    PointSituation,
    RetexCrise,
    ReleveCellule,
    EtatCellule,
    TenuePoste,
    RecueilFaits,
    MesureRetex,
    SituationEnvisageable,
    InjectExercice,
)
from .models_points_eau import (  # noqa: F401
    SourcePEI,
    TypePEI,
    PointEauIncendie,
    ReleveDepartementPEI,
    StatutActivationPointEau,
    ActivationPointEau,
    LienCodis,
    GenreSignalementPEI,
    StatutSignalementPEI,
    SignalementPEI,
)
from .models_mobilisations import (  # noqa: F401
    StatutMobilisation,
    STATUTS_MOBILISATION_OUVERTS,
    Mobilisation,
    MaterielMobilise,
)
from .models_conversations import (  # noqa: F401
    GenreConversation,
    Conversation,
    SourceMessage,
    MessageConversation,
    LectureConversation,
)
from .models_dossiers import (  # noqa: F401
    Dossier,
    Mission,
    DossierCommentaire,
    DossierHistorique,
    Document,
    DossierParticipant,
    TypeBienSinistre,
    BienSinistre,
    RapportConserve,
    DemandeRapport,
)
from .models_points import (  # noqa: F401
    PointType,
    ConservationStock,
    PreparationStock,
    CuissonLieu,
    PointOperationnel,
    DisponibilitePointEquipe,
    StatutMateriel,
    MaterielCatalogueCategorie,
    MaterielCatalogue,
    NiveauStock,
    MaterielPoint,
    ContributionMateriel,
    TypePersonneAccueillie,
    RegistrePresence,
    AffectationLogementIntervenant,
    EtatMateriel,
    SuiviMaterielEvenement,
    StatutAffectation,
    AffectationPointBenevole,
)
from .models_referentiels import (  # noqa: F401
    Competence,
    BesoinNature,
    Besoin,
    BesoinCompetence,
    BesoinMateriel,
    RequestTypeBesoin,
    OfferTypeBesoin,
    InformationTypeBesoin,
    AffectationCompetence,
)
from .models_terrain import (  # noqa: F401
    FormulaireTerrain,
    ReponseFormulaireTerrain,
    NatureAppelStandard,
    SuiteAppelStandard,
    AppelStandard,
    PhotoReponseTerrain,
    MessageTerrain,
    MarqueurTerrain,
)
from .models_institutions import (  # noqa: F401
    InstitutionType,
    EchelonIntervention,
    Institution,
    InstitutionWebDomaine,
    JournalCollectivite,
    RoleOperationnel,
    InstitutionCompetence,
    AffectationRoleOperationnel,
    DisponibiliteOperationnelle,
    DelegationCompetence,
    DelegationGestion,
    AmorcageDepartement,
    AmorcageCommune,
    ReferentCollectivite,
    QualiteDesignataire,
    HabilitationRegistreVulnerables,
    ContactInstitution,
    InstitutionDomaine,
)
from .models_equipes import (  # noqa: F401
    EchelonEquipe,
    ORDRE_ECHELONS,
    Team,
    TeamDelegation,
    StatutEngagementRessource,
    EngagementRessource,
    DernierePositionUtilisateur,
    HistoriquePositionUtilisateur,
    StatutCreneauEquipe,
    CreneauEquipe,
)
from .models_personnes import (  # noqa: F401
    RecherchePersonne,
    RecherchePersonneCommentaire,
    RecherchePersonneHistorique,
    RecherchePersonnePhoto,
    RecherchePersonneCommentairePhoto,
    RecherchePersonneLecture,
    RecherchePersonneLectureHistorique,
    StatutSecteurRecherche,
    SecteurRecherche,
    TypeDeclarant,
    SituationDeclarant,
    DeclarationSecurite,
    TypeVulnerabilite,
    ModeConsentementVulnerabilite,
    PersonneVulnerable,
    VERSION_ENGAGEMENT_SECRET_REGISTRE,
    OuvertureAcces,
)
from .models_stocks import (  # noqa: F401
    DepotStock,
    ArticleStock,
    TypeMouvementStock,
    MouvementStock,
    TypeTiersStock,
    TiersStock,
    StatutCommandeStock,
    CommandeStock,
    LigneCommandeStock,
    FactureStock,
    SensPret,
    EtatMaterielPrete,
    StatutPret,
    PretMateriel,
    AlerteStockEnvoyee,
    StatutDemandeTransfert,
    DemandeTransfertStock,
    StatutReservationStock,
    ReservationStock,
    LotTypeStock,
    LigneLotTypeStock,
    EtatAppareilStock,
    GazMedical,
    AppareilStock,
    ControleAppareilStock,
    SortieMateriel,
    RetourMateriel,
    LigneSortieMateriel,
    SignatureBon,
)
from .models_benevoles import (  # noqa: F401
    StatutQualification,
    PieceIdentiteReserve,
    LieuDeDepart,
    VehiculeBenevole,
    SourceEngagement,
    VehiculePersonnel,
    EngagementPersonnel,
    NatureFraisDeplacement,
    FraisDeplacement,
    Qualification,
    SituationProfessionnelle,
    FrequenceEngagement,
    FicheBenevole,
    QualificationMembre,
    InvitationAssociation,
    CandidatureAssociation,
    MotifCampagne,
    StatutCampagne,
    EchelonCiblage,
    CampagneDisponibilite,
    EtatCible,
    CibleCampagne,
    RotationCampagne,
    StatutAffectationRotation,
    AffectationRotation,
    ReglagesBenevolat,
    StatutAbandonFrais,
    AbandonFrais,
    StatutAdhesionAssociation,
    DemandeAdhesionAssociation,
)
from .models_pcs import (  # noqa: F401
    CategorieInterlocuteurPCS,
    ModeAlertePCS,
    StatutNotificationPCS,
    ReponseContactPCS,
    InterlocuteurAlertePCS,
    NotificationAlertePCS,
    Plan,
    PlanMissionModele,
    DossierPCS,
    RevisionPCS,
    FonctionPCS,
    MoyenAlertePCS,
    PieceJointePCS,
    ExercicePCS,
    AstreintePCS,
    AbonnementAlerte,
    StatutAlertePopulation,
    AlertePopulation,
    EnvoiAlertePopulation,
    EvenementPCS,
    ServicePartenairePCS,
    ContactActivationPCS,
    EnvoiActivationPCS,
    OuvertureCOD,
)
from .models_satellites import (  # noqa: F401
    ProfilSatellite,
    StatutEnrolementSatellite,
    JetonEnrolementSatellite,
    Satellite,
    VersionSatellite,
    StatutMiseAJour,
    ActionSatellite,
    MiseAJourSatellite,
    ModeleSynchronisable,
    ActionSynchronisation,
    EtatEvenementSynchronisation,
    EvenementSynchronisation,
    StatutConflitSynchronisation,
    ConflitSynchronisation,
)
from .models_envois import (  # noqa: F401
    ConfigurationEnvoiInstitution,
    ModeleMessage,
    BrouillonEnvoi,
    ConnecteurSMTP,
    CampagneInvitation,
    InvitationCollectivite,
)
from .models_journaux import (  # noqa: F401
    Notification,
    AuditAction,
    AuditLog,
)
from .models_dons import (  # noqa: F401
    PublicDon,
    FoyerSinistre,
    PersonneFoyer,
    BesoinFoyer,
    StatutAppelDons,
    AppelAuxDons,
    BesoinDon,
    StatutEnvoiDon,
    EnvoiDon,
    StatutEngagementDon,
    EngagementDon,
)
from .models_parc import (  # noqa: F401
    GenreMoyen,
    NatureEquipeMission,
    ModeleVehicule,
    EquipageVehicule,
    CarburantVehicule,
    Vehicule,
    MotifIndisponibiliteVehicule,
    IndisponibiliteVehicule,
    ModeleDispositif,
    PosteDispositif,
    BesoinPoste,
    VehiculePoste,
    AppareilMobilise,
    VehiculeMobilise,
    ChecklistVehicule,
    TypePointChecklist,
    PointChecklist,
    ResultatPoint,
    MomentControle,
    ControleVehicule,
    ReponseControle,
    ScelleVehicule,
    PhotoRangement,
    GraviteAnomalie,
    StatutAnomalie,
    ZoneVehicule,
    AnomalieVehicule,
    PlanEntretien,
    EntretienVehicule,
    CarteCarburant,
    CarnetBord,
    ProtocoleHygiene,
    HygieneFaite,
    TypeDotation,
    DotationPersonnelle,
    ConsigneParc,
)
from .models_manifestations import (  # noqa: F401
    TypeManifestation,
    StatutManifestation,
    Manifestation,
    PosteManifestation,
    StatutInscriptionPoste,
    InscriptionPoste,
    ContactManifestation,
    InvitationCommune,
    PartageManifestation,
    ElementPartage,
    OriginePartage,
    StatutLignePartage,
    LignePartage,
)
# ── fin du bloc des modules extraits ──


def _rattachement_supprime(sender, instance, **kwargs):
    instance.retirer_les_droits()


models.signals.post_delete.connect(_rattachement_supprime, sender=ContactInstitution,
                                   dispatch_uid="rattachement-supprime-droits-retires")


# ═══════════════════════════════════════════════════════════════════════════════════════════
# APPLICATION MOBILE : APPAREILS ET NOTIFICATIONS
# ═══════════════════════════════════════════════════════════════════════════════════════════
#
# Demande de Sylvain du 14/11/2026 : que la messagerie de l'application devienne un moyen de
# mobiliser, « avec un feedback de qui a eu la notif, vu, lu, répondu (une réponse négative est
# une réponse) ».
#
# Ce que les autres canaux ne savent pas dire : un email parti n'est pas un email lu, un SMS
# remis n'est pas un SMS compris. L'application, elle, sait à chaque étape où en est la
# personne — et c'est ce qui permet de relancer par SMS, payant, les seuls que l'application
# n'a pas atteints.


class PlateformeMobile(models.TextChoices):
    ANDROID = "ANDROID", "Android"
    IOS = "IOS", "iPhone"
    # L'application installée depuis le navigateur (PWA, DOSSIER-PWA-INTERVENANTS.md).
    WEB = "WEB", "Application web"


class AppareilMobile(models.Model):
    """Un téléphone sur lequel une personne a ouvert l'application.

    Sert à une seule question : « l'application peut-elle joindre cette personne ? ». Sans
    cette table, le canal « Application » d'une campagne annoncerait une portée inventée —
    exactement le piège que `canaux_campagne` refuse pour Matrix.

    Aucun identifiant matériel : `installation` est tiré au hasard par l'application à son
    premier lancement, et disparaît avec elle. Pas scopé par environnement : c'est le compte
    qui est joignable, pas ses données.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="appareils_mobiles",
    )
    installation = models.CharField(max_length=64, unique=True)
    plateforme = models.CharField(
        max_length=10, choices=PlateformeMobile.choices, default=PlateformeMobile.ANDROID,
    )
    version = models.CharField(max_length=20, blank=True)
    #: La personne a-t-elle laissé le système afficher nos notifications ? Refusé, le message
    #: attend dans l'application qu'elle l'ouvre : « reçu » ne voudra pas dire « prévenu ».
    notifications_autorisees = models.BooleanField(default=True)
    #: Application web seulement : l'abonnement aux notifications poussées que le navigateur a
    #: donné (adresse chez Apple, Google ou Mozilla, et clés de chiffrement), en JSON. Donnée
    #: personnelle : chiffrée. Jamais cherchée en SQL : on la lit par l'appareil.
    abonnement_push = EncryptedTextField(blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)
    dernier_contact = models.DateTimeField(default=timezone.now)
    #: Coffre de la collectivité (04/12/2026, core/coffre_collectivite.py). Tablette déclarée
    #: perdue : le serveur lui répond « effacer » au prochain contact ; la ligne n'est plus
    #: supprimée à la déconnexion, sinon l'ordre se perdrait avec elle.
    perdu_le = models.DateTimeField(null=True, blank=True)
    perdu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: La tablette a confirmé l'effacement de son coffre.
    coffre_efface_le = models.DateTimeField(null=True, blank=True)
    #: Dernier coffre servi (contenu ou « inchangé ») : la page des tablettes en déduit
    #: l'échéance de péremption.
    coffre_synchro_le = models.DateTimeField(null=True, blank=True)
    #: Quelle application s'est présentée (05/12/2026) : « assista-crise.pilotage »,
    #: « reserve-resilience.intervenant », « web.terrain »… Vide avant l'APK 0.48.3. Sans elle, la
    #: page des tablettes mêlait l'APK pilotage, l'APK intervenant du même téléphone et les
    #: navigateurs d'essai.
    application = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        ordering = ["-dernier_contact"]

    def __str__(self):
        return f"{self.utilisateur_id} — {self.plateforme} {self.version}"


class GenreNotification(models.TextChoices):
    CAMPAGNE = "CAMPAGNE", "Demande de disponibilités"
    AFFECTATION = "AFFECTATION", "Tour de garde"
    JUSTIFICATIF = "JUSTIFICATIF", "Justificatif"
    INFORMATION = "INFORMATION", "Information"


class NotificationApplication(EnvironmentScopedModel):
    """Un message adressé à UNE personne dans l'application, et ce qu'il est devenu.

    Quatre étapes datées, dans l'ordre où elles arrivent :

    | Étape | Ce qu'elle atteste |
    |---|---|
    | `date_remise` | le téléphone l'a reçu et a affiché la notification du système |
    | `date_vue` | la personne a ouvert l'application et l'a eu sous les yeux, dans la liste |
    | `date_lue` | elle l'a ouvert |
    | `date_reponse` | elle a répondu — oui OU non (`CibleCampagne` porte le contenu) |

    Chacune n'est écrite qu'une fois : la première remise est la vraie, et réécrire la date
    à chaque relecture ferait croire qu'un message vieux de trois jours vient d'arriver.

    Titre et corps sont chiffrés : ils reprennent le texte d'une campagne, qui décrit une
    situation opérationnelle parfois avant qu'elle soit publique.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="notifications_application",
    )
    genre = models.CharField(max_length=15, choices=GenreNotification.choices)
    titre = EncryptedTextField()
    corps = EncryptedTextField(blank=True)
    urgent = models.BooleanField(default=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="notifications_application",
    )
    campagne = models.ForeignKey(
        CampagneDisponibilite, on_delete=models.CASCADE, null=True, blank=True,
        related_name="notifications_application",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    date_remise = models.DateTimeField(null=True, blank=True)
    date_vue = models.DateTimeField(null=True, blank=True)
    date_lue = models.DateTimeField(null=True, blank=True)
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        indexes = [
            models.Index(fields=["utilisateur", "-date_creation"],
                         name="ix_notif_app_utilisateur"),
        ]

    def __str__(self):
        return f"{self.genre} → {self.utilisateur_id} ({timezone.localtime(self.date_creation):%d/%m %H:%M})"


JETONS_CHIFFRES = {
    "Request": ("deletion_token", "edition_token"),
    "Information": ("deletion_token", "edition_token"),
    "Offer": ("deletion_token", "reponse_token"),
    "NotificationAlertePCS": ("token_confirmation",),
    "EngagementRessource": ("token_confirmation",),
    "DemandeMobilisation": ("jeton_verification",),
    "AffectationPointBenevole": ("token_confirmation",),
    "InvitationAssociation": ("jeton",),
    "InvitationCollectivite": ("jeton",),
    "JetonEnrolementSatellite": ("jeton",),
    "DemandeRapport": ("jeton",),
    "LienCodis": ("jeton",),
}


def _poser_empreintes(sender, instance, **kwargs):
    from .crypto_fields import empreinte_jeton
    for champ in JETONS_CHIFFRES.get(sender.__name__, ()):
        valeur = getattr(instance, champ)
        setattr(instance, f"{champ}_empreinte", empreinte_jeton(valeur) if valeur else None)


def _ecrire_empreintes_oubliees(sender, instance, update_fields=None, **kwargs):
    """`save(update_fields=['reponse_token'])` n'écrivait pas l'empreinte (23/12/2026) : elle est
    posée en mémoire avant l'enregistrement, mais `update_fields` l'écartait de l'UPDATE. Le
    lien « répondre » envoyé à l'offreur menait alors à une page introuvable. Ici, tout jeton
    enregistré seul emporte son empreinte, quel que soit l'appelant."""
    if not update_fields:
        return
    oubliees = {f"{champ}_empreinte": getattr(instance, f"{champ}_empreinte")
                for champ in JETONS_CHIFFRES.get(sender.__name__, ())
                if champ in update_fields and f"{champ}_empreinte" not in update_fields}
    if oubliees:
        sender._base_manager.filter(pk=instance.pk).update(**oubliees)


for _nom in JETONS_CHIFFRES:
    models.signals.pre_save.connect(_poser_empreintes, sender=globals()[_nom],
                                    dispatch_uid=f"empreinte-jeton-{_nom}")
    models.signals.post_save.connect(_ecrire_empreintes_oubliees, sender=globals()[_nom],
                                     dispatch_uid=f"empreinte-jeton-ecrite-{_nom}")
