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


# ════════════════════════════════════════════════════════
# Manifestations d'association et bénévolat (26/11/2026)
# ════════════════════════════════════════════════════════
# Demande de Sylvain après l'annonce de FCBA 33 (Floirac Citizen Band Amitié) : plannings des
# manifestations, des dispositifs de signalisation radio et des exercices, inscription sur les
# créneaux, suivi des heures et des kilomètres, valorisation du bénévolat. Le relevé d'heures
# existant (`EngagementPersonnel`) est étendu, pas doublé. Voir core/manifestations.py et
# core/benevolat.py.


class TypeManifestation(models.TextChoices):
    MANIFESTATION = "MANIFESTATION", "Manifestation"
    SIGNALISATION_RADIO = "SIGNALISATION_RADIO", "Dispositif de signalisation radio"
    EXERCICE = "EXERCICE", "Exercice"
    FORMATION = "FORMATION", "Formation"
    REUNION = "REUNION", "Réunion"
    AUTRE = "AUTRE", "Autre"


class StatutManifestation(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    PUBLIEE = "PUBLIEE", "Publiée"
    ANNULEE = "ANNULEE", "Annulée"
    TERMINEE = "TERMINEE", "Terminée"


class Manifestation(EnvironmentScopedModel):
    """Une activité d'association hors crise : une course à baliser, un dispositif radio, un
    exercice, une formation. Le bureau la crée et la publie ; les membres s'inscrivent sur ses
    postes. Un brouillon n'est visible que du bureau."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="manifestations")
    type = models.CharField(max_length=20, choices=TypeManifestation.choices, default=TypeManifestation.MANIFESTATION)
    titre = EncryptedTextField(max_length=200)
    lieu = EncryptedTextField(max_length=300, blank=True, default="")
    #: Pour qui : « Mairie de Floirac, course des 10 km ».
    organisateur = EncryptedTextField(max_length=300, blank=True, default="")
    #: Feuille de route, consignes opérationnelles.
    consignes = EncryptedTextField(blank=True, default="")
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    commune_code = models.CharField(max_length=10, blank=True, default="")
    #: Les communes traversées (codes INSEE) : une course peut en traverser plusieurs. Chacune est
    #: invitée et reçoit les demandes de l'association (core/partage_manifestation.py).
    communes = models.JSONField(default=list, blank=True)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    statut = models.CharField(max_length=10, choices=StatutManifestation.choices, default=StatutManifestation.BROUILLON)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="manifestations_creees")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["debut"]
        indexes = [models.Index(fields=["institution", "debut"])]

    def __str__(self) -> str:
        return f"{self.get_type_display()} du {timezone.localtime(self.debut):%d/%m/%Y}"


class PosteManifestation(EnvironmentScopedModel):
    """Un créneau à tenir : « Carrefour D936, signaleur radio, 8 h – 12 h, 2 places »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="postes")
    intitule = EncryptedTextField(max_length=200)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    places = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(500)])
    remarque = EncryptedTextField(blank=True, default="")
    #: Le type de point, pris dans le catalogue des points de crise (26/11/2026) : PC de
    #: manifestation, point de signalisation, point de transit, poste de secours… Les postes ne
    #: deviennent pas des points de crise : ils n'entrent ni dans les listes des crises ni dans le PCS.
    type_point = models.ForeignKey("PointType", on_delete=models.SET_NULL, null=True, blank=True, related_name="postes_manifestation")
    #: Où le signaleur s'installe (ou le PC).
    location = gis_models.PointField(srid=4326, null=True, blank=True)

    class Meta:
        ordering = ["debut"]


class StatutInscriptionPoste(models.TextChoices):
    INSCRIT = "INSCRIT", "Inscrit"
    LISTE_ATTENTE = "LISTE_ATTENTE", "Liste d'attente"
    DESISTE = "DESISTE", "Désisté"
    PRESENT = "PRESENT", "Présent"
    ABSENT = "ABSENT", "Absent"


class InscriptionPoste(EnvironmentScopedModel):
    """Un bénévole sur un poste. Une seule ligne par personne et par poste : se désister puis se
    réinscrire réutilise la ligne (et la remet en fin de liste d'attente si le poste est plein)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteManifestation, on_delete=models.CASCADE, related_name="inscriptions")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="inscriptions_postes")
    statut = models.CharField(max_length=14, choices=StatutInscriptionPoste.choices, default=StatutInscriptionPoste.INSCRIT)
    #: Rang dans la file : l'heure de la (ré)inscription.
    inscrit_le = models.DateTimeField(default=timezone.now)
    pointe_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    pointe_le = models.DateTimeField(null=True, blank=True)
    #: La ligne de relevé d'heures que le pointage « présent » a créée.
    engagement = models.OneToOneField(
        EngagementPersonnel, on_delete=models.SET_NULL, null=True, blank=True, related_name="inscription_poste")

    class Meta:
        ordering = ["inscrit_le"]
        constraints = [models.UniqueConstraint(fields=["poste", "utilisateur"], name="uq_inscription_poste")]


class ContactManifestation(EnvironmentScopedModel):
    """L'annuaire d'une manifestation (14/12/2026) : organisateur, secours, sono, buvette, mairie
    du jour… Le bureau le tient ; le bureau et les inscrits le voient. Nom, téléphone, courriel et
    note chiffrés ; le rôle reste en clair pour trier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="contacts")
    #: « Organisateur », « Poste de secours », « Sono »…
    role = models.CharField(max_length=120)
    nom = EncryptedTextField(blank=True, default="")
    organisme = EncryptedTextField(blank=True, default="")
    telephone = EncryptedTextField(blank=True, default="")
    email = EncryptedTextField(blank=True, default="")
    note = EncryptedTextField(blank=True, default="")
    ordre = models.PositiveSmallIntegerField(default=0)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "date_creation"]


class InvitationCommune(models.TextChoices):
    PREVENUE = "PREVENUE", "Prévenue sur la plateforme"
    INVITEE = "INVITEE", "Invitée par courriel à rejoindre la plateforme"
    INJOIGNABLE = "INJOIGNABLE", "Injoignable (ni compte, ni adresse)"


class PartageManifestation(EnvironmentScopedModel):
    """Ce que la commune partage avec l'association pour UNE manifestation sur son territoire
    (26/11/2026). Une ligne par commune traversée ; le tableau des demandes et des offres est dans
    `LignePartage`. Ce que la mairie remplit (référent, consignes, arrêté) est chiffré."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="partages")
    commune_code = models.CharField(max_length=10)
    mairie = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="partages_manifestations")
    #: Vide tant que la manifestation n'est pas publiée : la commune n'est invitée qu'à la publication.
    invitation = models.CharField(max_length=12, choices=InvitationCommune.choices, blank=True, default="")
    referent_nom = EncryptedTextField(max_length=150, blank=True, default="")
    referent_telephone = EncryptedTextField(max_length=30, blank=True, default="")
    consignes = EncryptedTextField(blank=True, default="")
    arrete = models.FileField(storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
                              null=True, blank=True)
    arrete_nom = EncryptedTextField(max_length=200, blank=True, default="")
    arrete_type = models.CharField(max_length=60, blank=True, default="")
    #: Crises déjà signalées à l'association pour cette commune (une seule fois chacune).
    crises_signalees = models.JSONField(default=list, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["manifestation", "commune_code"], name="uq_partage_manifestation_commune")]


class ElementPartage(models.TextChoices):
    # Ce que l'association peut demander (enjeu faible, hors crise).
    CONTACT_JOUR_J = "CONTACT_JOUR_J", "Contact mairie le jour J"
    ALERTES_COMMUNE = "ALERTES_COMMUNE", "Alertes de la commune"
    CRISE_COMMUNE = "CRISE_COMMUNE", "Crise sur la commune"
    CONSIGNES_ARRETE = "CONSIGNES_ARRETE", "Consignes et arrêté de la mairie"
    #: 14/12/2026 : le minimum pour intervenir sans le PCS -- l'astreinte de la commune sur les
    #: dates de la manifestation, et les élus et le personnel communal de l'annuaire.
    REPERTOIRE_COMMUNE = "REPERTOIRE_COMMUNE", "Répertoire de la commune (élu ou cadre d'astreinte)"
    # Ce que seule la mairie peut ouvrir, au cas par cas.
    INTERVENTION_CRISE = "INTERVENTION_CRISE", "Intervenir sur une crise ouverte"
    PCS_LECTURE = "PCS_LECTURE", "Plan communal de sauvegarde en lecture"
    REGISTRE_VULNERABLES = "REGISTRE_VULNERABLES", "Registre des personnes vulnérables"


class OriginePartage(models.TextChoices):
    DEMANDE_ASSOCIATION = "DEMANDE_ASSOCIATION", "Demandé par l'association"
    OFFERT_MAIRIE = "OFFERT_MAIRIE", "Proposé par la mairie"


class StatutLignePartage(models.TextChoices):
    DEMANDE = "DEMANDE", "En attente de la mairie"
    ACCEPTE = "ACCEPTE", "Accepté"
    REFUSE = "REFUSE", "Refusé"
    RETIRE = "RETIRE", "Retiré"


class LignePartage(EnvironmentScopedModel):
    """Une ligne du tableau « ce que l'association demande, ce que la commune accepte »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    partage = models.ForeignKey(PartageManifestation, on_delete=models.CASCADE, related_name="lignes")
    element = models.CharField(max_length=24, choices=ElementPartage.choices)
    origine = models.CharField(max_length=20, choices=OriginePartage.choices)
    statut = models.CharField(max_length=10, choices=StatutLignePartage.choices, default=StatutLignePartage.DEMANDE)
    #: INTERVENTION_CRISE : la crise sur laquelle la mairie fait intervenir l'association.
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["partage", "element"], name="uq_ligne_partage_element")]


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
