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
# ── fin du bloc des modules extraits ──

class Notification(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="notifications"
    )

    dossier = models.ForeignKey(
        Dossier,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    # Crise ciblée par la notification, pour y naviguer au clic.
    crise = models.ForeignKey(
        Crisis,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    titre = EncryptedTextField(
        max_length=255
    )

    message = EncryptedTextField()

    # ── La fiche derrière le résumé ─────────────────────────────────────────────────────
    # Ajouté le 12/11/2026 : « le régulateur en voit un résumé, clique dessus, et ouvre la
    # fiche de la notification avec qui, quand, quoi, comment ».
    #
    # Une notification tenait jusqu'ici en un titre et un paragraphe, et le clic emmenait au
    # mieux sur une crise — à charge pour le lecteur de retrouver de quoi on lui parlait.
    # `details` porte les faits sous forme de couples libellé/valeur, affichés tels quels :
    # c'est la forme qui convient à toutes les notifications sans en figer aucune.
    #
    # ⚠ `details` N'EST PAS CHIFFRÉ. On n'y met donc que ce qui peut être lu en clair dans la
    # base : des noms d'institutions, des dates, des libellés de besoin. Jamais le nom, le
    # téléphone ou l'adresse d'une personne — ces informations vivent dans leur modèle, et la
    # fiche renvoie vers lui par `lien`.
    details = EncryptedJSONField(
        default=list, blank=True,
        help_text="Liste de {\"libelle\": ..., \"valeur\": ...} affichée dans la fiche. "
                   "Aucune donnée personnelle : ce champ n'est pas chiffré.",
    )

    #: Route de l'application à ouvrir depuis la fiche (ex: « /admin/crises?id=… »). Relative,
    #: jamais une URL absolue : une notification ne doit pas pouvoir emmener hors du site.
    lien = models.CharField(max_length=500, blank=True, default="")

    #: Intitulé du bouton qui suit `lien` — « Ouvrir la crise », « Voir la demande ». Sans
    #: lui, le bouton dirait « Ouvrir » sans dire quoi.
    lien_libelle = models.CharField(max_length=80, blank=True, default="")

    lu = models.BooleanField(
        default=False
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )


class AuditAction(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    code = models.CharField(
        max_length=100,
        unique=True
    )

    libelle = models.CharField(
        max_length=255
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    actif = models.BooleanField(
        default=True
    )

    def __str__(self):
        return self.libelle

class AuditLog(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    date_action = models.DateTimeField(
        auto_now_add=True
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    adresse_ip = models.GenericIPAddressField(
        null=True,
        blank=True
    )

    user_agent = EncryptedTextField(
        blank=True,
        null=True
    )

    action = models.ForeignKey(
        AuditAction,
        on_delete=models.PROTECT,
        related_name="logs"
    )


    objet_type = models.CharField(
        max_length=100
    )

    objet_id = models.UUIDField(
        null=True,
        blank=True
    )

    crise = models.ForeignKey(
        Crisis,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    ancien_etat = EncryptedJSONField(
        null=True,
        blank=True
    )

    nouvel_etat = EncryptedJSONField(
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    succes = models.BooleanField(
        default=True
    )

    couleur = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    icone = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    # ── Traçabilité des consultations (21/10/2026, voir core/tracabilite.py) ───────────────
    # Retrouver, à partir d'une fiche, qui l'a vue, quand et comment : les champs ci-dessous
    # sont remplis par AuditTraceMiddleware d'après la réponse elle-même.

    class Exposition(models.TextChoices):
        FICHE = "FICHE", "Fiche ouverte"
        LISTE = "LISTE", "Liste (avec coordonnées)"
        LISTE_SANS_COORDONNEES = "LISTE_SANS_COORDONNEES", "Liste (sans coordonnées)"
        EXPORT = "EXPORT", "Export"

    class Perimetre(models.TextChoices):
        CRISE = "CRISE", "Crise"
        MULTI = "MULTI", "Plusieurs crises"
        GENERAL = "GENERAL", "Fonctionnement général"

    # Identifiants des fiches renvoyées par la requête (toutes celles d'une liste, la fiche
    # seule, ou celles d'un export) : « qui a vu cette fiche » = objets_ids @> [id]. Une seule
    # ligne par requête, même pour une liste de plusieurs milliers de fiches.
    objets_ids = ArrayField(models.UUIDField(), null=True, blank=True)
    exposition = models.CharField(max_length=24, choices=Exposition.choices, null=True, blank=True)
    # Rattachement : une crise (champ `crise`), plusieurs, ou le fonctionnement général.
    # Null = non déterminable (historique antérieur au 21/10/2026, lectures de listes surtout).
    perimetre = models.CharField(max_length=10, choices=Perimetre.choices, null=True, blank=True)
    # Ponts radio, satellites, automates (voir tracabilite.est_compte_systeme) : posé à
    # l'écriture pour que la case « Masquer les comptes système » reste servie par un index.
    compte_systeme = models.BooleanField(default=False)
    # Termes et filtres de recherche de la requête (sans secrets ni pagination).
    recherche = EncryptedJSONField(null=True, blank=True)

    class Meta:

        ordering = [
            "-date_action"
        ]

        # Table la plus volumineuse du projet (2,5 M de lignes / 570 Mo au 21/10/2026, alimentée
        # à chaque requête /api/ par AuditTraceMiddleware) : sans index, TOUTE lecture de la main
        # courante faisait un parcours complet de la table (523 Mo lus par affichage de page,
        # mesuré), ce qui écrasait au passage le cache disque de toute l'application.
        # `environment` en tête (et pas seulement `-date_action`) : la zone DEMO ne pèse que
        # 0,2 % des lignes, sans elle un affichage en DEMO parcourrait tout l'index avant de
        # trouver ses 4 000 lignes. Un index par colonne filtrable de la page Main courante,
        # toujours terminé par `-date_action` qui est le tri imposé (voir Meta.ordering) :
        # Postgres sert alors filtre + tri + LIMIT par le seul index.
        indexes = [
            models.Index(fields=["environment", "-date_action"], name="auditlog_env_date_idx"),
            models.Index(fields=["environment", "action", "-date_action"], name="auditlog_env_action_idx"),
            models.Index(fields=["environment", "utilisateur", "-date_action"], name="auditlog_env_user_idx"),
            models.Index(fields=["environment", "institution", "-date_action"], name="auditlog_env_inst_idx"),
            # Sert deux usages : l'historique d'une fiche précise (?objet_type=&objet_id=, le
            # widget présent sur de nombreux écrans — 550 ms de parcours complet avant) et, par
            # son seul préfixe objet_type, le filtre « Type d'objet » de la main courante.
            models.Index(fields=["objet_type", "objet_id", "environment", "-date_action"], name="auditlog_objet_idx"),
            # Traçabilité des consultations (migration 0210) : « qui a vu cette fiche »,
            # filtres crise / périmètre / adresse IP (plages comprises : Postgres sert
            # `adresse_ip <<= réseau` par cet index), case « Masquer les comptes système » et
            # recherche dans les termes cherchés -- ces deux derniers en index partiels, qui ne
            # contiennent que les lignes concernées.
            GinIndex(fields=["objets_ids"], name="auditlog_objets_gin"),
            # « Qui a vu cette fiche » cherche objet_id OU objets_ids : sans index sur objet_id
            # seul (auditlog_objet_idx commence par objet_type), Postgres parcourait toute la
            # table -- 1,3 s pour une fiche rarement vue, 0,3 ms avec (mesuré le 21/10/2026).
            models.Index(fields=["objet_id"], name="auditlog_objet_id_idx"),
            models.Index(fields=["environment", "crise", "-date_action"], name="auditlog_env_crise_idx"),
            models.Index(fields=["environment", "perimetre", "-date_action"], name="auditlog_env_perim_idx"),
            models.Index(fields=["environment", "adresse_ip", "-date_action"], name="auditlog_env_ip_idx"),
            models.Index(fields=["environment", "-date_action"], name="auditlog_humains_idx",
                         condition=models.Q(compte_systeme=False)),
            models.Index(fields=["environment", "-date_action"], name="auditlog_recherche_idx",
                         condition=models.Q(recherche__isnull=False)),
        ]

    def __str__(self):

        return (
            f"{timezone.localtime(self.date_action):%d/%m/%Y %H:%M:%S} - "
            f"{self.action}"
        )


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


# ── Appels aux dons (core/appels_dons.py, 17/11/2026) ────────────────────────────────────────

class PublicDon(models.TextChoices):
    HOMME = "HOMME", "Homme"
    FEMME = "FEMME", "Femme"
    GARCON = "GARCON", "Garçon"
    FILLE = "FILLE", "Fille"
    BEBE = "BEBE", "Bébé"


class FoyerSinistre(EnvironmentScopedModel):
    """Un foyer qui a tout perdu, et ce qu'il lui faut. Reste dans l'institution qui l'accompagne :
    un appel aux dons n'en montre que des quantités, jamais un nom ni une composition."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="foyers_sinistres")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="foyers_sinistres")
    reference = models.CharField(max_length=20)
    nom = EncryptedTextField()
    contact = EncryptedTextField(blank=True, default="")
    adresse = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reference"]


class PersonneFoyer(models.Model):
    """Un membre du foyer : de quoi choisir ses vêtements. Ni nom, ni date de naissance."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    foyer = models.ForeignKey(FoyerSinistre, on_delete=models.CASCADE, related_name="personnes")
    public = models.CharField(max_length=6, choices=PublicDon.choices)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    taille_haut = EncryptedTextField(max_length=12, blank=True, default="")
    taille_bas = EncryptedTextField(max_length=12, blank=True, default="")
    pointure = EncryptedTextField(max_length=6, blank=True, default="")


class BesoinFoyer(models.Model):
    """Une chose qu'il faut à un foyer, précisément : « T-shirt, homme, L, 3 »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    foyer = models.ForeignKey(FoyerSinistre, on_delete=models.CASCADE, related_name="besoins")
    famille = models.CharField(max_length=30)
    designation = EncryptedTextField(max_length=120)
    public = models.CharField(max_length=6, choices=PublicDon.choices, blank=True, default="")
    taille = EncryptedTextField(max_length=20, blank=True, default="")
    neuf_exige = models.BooleanField(default=False)
    #: `quantite` : ce qu'il faut pour tenir dans la durée. `quantite_urgence` : ce qu'il faut pour
    #: passer les premiers jours. Trois T-shirts dépannent, ils ne couvrent pas le besoin.
    quantite = models.PositiveIntegerField(default=1)
    quantite_urgence = models.PositiveIntegerField(default=1)
    quantite_remise = models.PositiveIntegerField(default=0)
    #: Ce qui rend la demande précise et humaine : « son vélo rose », « ses cartes Pokémon ».
    #: Repris tel quel dans l'appel, donc lu de tous : jamais de nom.
    message = EncryptedTextField(blank=True, default="")

    A_COUVRIR, DEPANNE, COUVERT = "A_COUVRIR", "DEPANNE", "COUVERT"

    @property
    def etat(self) -> str:
        """« À couvrir » tant que le foyer n'a pas de quoi passer les premiers jours ; « dépanné »
        ensuite ; « couvert » quand il a ce qu'il faut pour durer."""
        if self.quantite_remise >= self.quantite:
            return self.COUVERT
        return self.DEPANNE if self.quantite_remise >= min(self.quantite_urgence, self.quantite) and self.quantite_remise > 0 else self.A_COUVRIR


class StatutAppelDons(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    OUVERT = "OUVERT", "Ouvert"
    CLOS = "CLOS", "Clos"


class AppelAuxDons(EnvironmentScopedModel):
    """Ce qu'une institution demande, à la pièce près, aux autres institutions (voir
    core/appels_dons.py). Chaque ligne se ferme quand elle est couverte."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="appels_aux_dons")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    titre = EncryptedTextField(max_length=200)
    description = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=10, choices=StatutAppelDons.choices, default=StatutAppelDons.BROUILLON)
    #: Où livrer : un point de regroupement de la crise, ou un dépôt de l'institution.
    point = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    depot = models.ForeignKey(DepotStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    livraison_adresse = EncryptedTextField(blank=True, default="")
    livraison_horaires = EncryptedTextField(max_length=200, blank=True, default="")
    contact_nom = EncryptedTextField(blank=True, default="")
    contact_telephone = EncryptedTextField(blank=True, default="")
    contact_email = EncryptedTextField(blank=True, default="")
    #: Jusqu'où l'appel est lancé, en kilomètres autour de `centre`. Vide : toute la France.
    #: On commence près (les dons arrivent vite, le transport est court) et on élargit si le
    #: besoin n'est pas couvert.
    portee_km = models.PositiveIntegerField(null=True, blank=True)
    #: Le point d'où la distance se mesure : la crise, à défaut la commune de l'institution.
    centre = gis_models.PointField(srid=4326, null=True, blank=True)
    #: Les institutions déjà prévenues de l'appel : quand on élargit le périmètre, seules les
    #: nouvelles venues le sont (core/notifications_dons.prevenir_le_reseau).
    institutions_prevenues = models.JSONField(default=list, blank=True)
    #: Jours laissés à un engagement pour annoncer son envoi avant d'être relâché.
    delai_engagement_jours = models.PositiveSmallIntegerField(default=7)
    date_ouverture = models.DateTimeField(null=True, blank=True)
    date_cloture = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]


class BesoinDon(models.Model):
    """Une ligne d'un appel : quoi, pour qui, quelle taille, combien. `quantite_recue` ne compte
    que ce qui est arrivé et a été compté."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appel = models.ForeignKey(AppelAuxDons, on_delete=models.CASCADE, related_name="besoins")
    famille = models.CharField(max_length=30)
    designation = models.CharField(max_length=120)
    public = models.CharField(max_length=6, choices=PublicDon.choices, blank=True, default="")
    taille = models.CharField(max_length=20, blank=True, default="")
    neuf_exige = models.BooleanField(default=False)
    precision = EncryptedTextField(max_length=200, blank=True, default="")
    #: Le mot personnel d'une demande (« son vélo rose ») : une telle ligne ne se fond pas dans
    #: les autres. Lu de tous, avis public compris : jamais de nom.
    message = EncryptedTextField(max_length=300, blank=True, default="")
    #: Pour combien de personnes (ou de foyers, sans public) : on demande « des T-shirts L pour
    #: 14 personnes », pas « 56 T-shirts ».
    nb_beneficiaires = models.PositiveIntegerField(default=1)
    quantite_voulue = models.PositiveIntegerField()
    #: La part qu'il faut tout de suite, pour passer les premiers jours.
    quantite_urgente = models.PositiveIntegerField(default=0)
    quantite_recue = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["famille", "designation", "public", "taille"]
        constraints = [models.UniqueConstraint(fields=["appel", "famille", "designation", "public", "taille", "message"],
                                               name="uq_besoindon_ligne_message")]


class StatutEnvoiDon(models.TextChoices):
    ANNONCE = "ANNONCE", "Annoncé"
    RECU = "RECU", "Reçu"


class EnvoiDon(EnvironmentScopedModel):
    """Un envoi annoncé par une institution qui s'est engagée : ce qui part, quand, par qui."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appel = models.ForeignKey(AppelAuxDons, on_delete=models.CASCADE, related_name="envois")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="envois_de_dons")
    statut = models.CharField(max_length=8, choices=StatutEnvoiDon.choices, default=StatutEnvoiDon.ANNONCE)
    date_expedition = models.DateField()
    arrivee_prevue = models.DateField(null=True, blank=True)
    transporteur = EncryptedTextField(max_length=200, blank=True, default="")
    contact = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    recu_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]


class StatutEngagementDon(models.TextChoices):
    PROMIS = "PROMIS", "Promis"
    EXPEDIE = "EXPEDIE", "Expédié"
    RECU = "RECU", "Reçu"
    RELACHE = "RELACHE", "Relâché (délai dépassé)"
    ANNULE = "ANNULE", "Annulé"


class EngagementDon(models.Model):
    """« J'en fournis 6 sur 14 » : la quantité qu'une institution s'engage à fournir sur une ligne.
    Tant qu'il tient, les autres ne collectent pas cette part."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    besoin = models.ForeignKey(BesoinDon, on_delete=models.CASCADE, related_name="engagements")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="engagements_de_dons")
    quantite = models.PositiveIntegerField()
    quantite_recue = models.PositiveIntegerField(null=True, blank=True)
    statut = models.CharField(max_length=8, choices=StatutEngagementDon.choices, default=StatutEngagementDon.PROMIS)
    envoi = models.ForeignKey(EnvoiDon, on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements")
    expire_le = models.DateTimeField()
    #: Le rappel « votre engagement sera rendu aux autres dans deux jours » ne part qu'une fois.
    rappel_envoye_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]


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


# ── Dispositifs, véhicules et prévision (16/12/2026) ────────────────────────────────────────
#
# Demande de Sylvain après la lecture de ResOp (Croix-Rouge, 2020) : savoir « combien de
# dispositifs puis-je armer samedi de 14 h à 23 h ? » avant de lancer un appel ou de proposer
# son aide. Trois briques, toutes propres à une institution :
#   - le modèle de véhicule et son équipage (un VPSP exige un conducteur et deux équipiers
#     qualifiés), puis le parc, véhicule par véhicule, avec ses indisponibilités ;
#   - le modèle de dispositif : des postes, chacun avec un multiplicateur (« binôme de secours
#     × 3 »), son personnel et ses véhicules ; une plage d'ouverture (H24 ou horaires du jour) ;
#   - la prévision, calculée à la demande (core/prevision_dispositifs.py) : rien n'est stocké.


class GenreMoyen(models.TextChoices):
    """Ce qu'est un « moyen » du parc (16/12/2026) : une asso de transmissions a des valises
    relais, l'USAR des lots en caisses. Contrôle technique, assurance et kilométrage ne valent
    que pour ce qui roule seul ; la remorque a son contrôle technique, pas de compteur."""
    VEHICULE = "VEHICULE", "Véhicule"
    REMORQUE = "REMORQUE", "Remorque"
    LOT = "LOT", "Lot, valise, caisse"


class NatureEquipeMission(models.TextChoices):
    """Équipe de mission (16/12/2026) : sur le terrain (dans le pool des régulateurs), ou au
    poste de commandement (liaison, régulation, salle radio) : pas envoyée en mission."""
    TERRAIN = "TERRAIN", "Terrain"
    PC = "PC", "Poste de commandement"


class ModeleVehicule(EnvironmentScopedModel):
    """Un type de véhicule d'une institution : « VPSP », « VL de liaison », « Quad ».

    Propre à chaque institution : deux associations n'arment pas leur VPSP de la même façon."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="modeles_vehicule")
    genre = models.CharField(max_length=10, choices=GenreMoyen.choices, default=GenreMoyen.VEHICULE)
    nom = models.CharField(max_length=80)
    places = models.PositiveSmallIntegerField(null=True, blank=True,
                                              help_text="Places assises, équipage compris.")
    #: Ce qui le distingue sur le terrain : « 4x4 », « brancard », « treuil ».
    caracteristiques = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        constraints = [models.UniqueConstraint(fields=["institution", "environment", "nom"],
                                               name="uq_modele_vehicule_nom")]

    def __str__(self) -> str:
        return self.nom


class EquipageVehicule(models.Model):
    """Un rôle de l'équipage d'un modèle de véhicule : « Conducteur ×1 : permis B + PSE1 ».

    Les qualifications d'une ligne sont TOUTES exigées de la même personne ; un rôle sans
    qualification se tient par n'importe quel membre."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="equipage")
    role = models.CharField(max_length=80)
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)])
    qualifications = models.ManyToManyField(Qualification, blank=True, related_name="+")
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "role"]


class CarburantVehicule(models.TextChoices):
    GAZOLE = "GAZOLE", "Gazole"
    ESSENCE = "ESSENCE", "Essence"
    ELECTRIQUE = "ELECTRIQUE", "Électrique"
    HYBRIDE = "HYBRIDE", "Hybride"
    GPL = "GPL", "GPL"
    AUTRE = "AUTRE", "Autre"


class Vehicule(EnvironmentScopedModel):
    """Un véhicule du parc : « VPSP 2 ». Sa disponibilité se lit par ses indisponibilités."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="vehicules")
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.PROTECT, related_name="vehicules")
    indicatif = models.CharField(max_length=60, help_text="Le nom d'usage : « VPSP 2 », « Alpha 1 ».")
    #: Chiffrée : une immatriculation désigne un propriétaire.
    immatriculation = EncryptedTextField(max_length=20, blank=True, default="")
    remarque = models.TextField(blank=True, default="")
    # La fiche du véhicule (16/12/2026) : ce qu'on vérifie avant de le faire partir.
    marque = models.CharField(max_length=60, blank=True, default="")
    modele_constructeur = models.CharField(max_length=80, blank=True, default="",
                                           help_text="Le modèle du constructeur : « Master », « Transit ».")
    carburant = models.CharField(max_length=12, choices=CarburantVehicule.choices, blank=True, default="")
    date_mise_en_circulation = models.DateField(null=True, blank=True)
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    echeance_controle_technique = models.DateField(null=True, blank=True)
    echeance_assurance = models.DateField(null=True, blank=True)
    #: Le matériel à bord : le véhicule est un dépôt du stock de l'institution (créé au premier
    #: chargement), ce qui donne quantités, péremptions et transferts sans rien réinventer.
    depot = models.OneToOneField("DepotStock", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="vehicule")
    #: Le site : le local où il stationne (16/12/2026, « un site = un local physique »).
    base = models.ForeignKey("DepotStock", on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="vehicules_bases")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["indicatif"]

    def __str__(self) -> str:
        return self.indicatif


class MotifIndisponibiliteVehicule(models.TextChoices):
    MAINTENANCE = "MAINTENANCE", "Maintenance, réparation"
    ENGAGE = "ENGAGE", "Engagé"
    PRET = "PRET", "Prêté à une autre structure"
    AUTRE = "AUTRE", "Autre"


class IndisponibiliteVehicule(EnvironmentScopedModel):
    """Une période où le véhicule n'est pas disponible. `fin` vide : jusqu'à nouvel ordre
    (un engagement sur une crise se clôt au retour de l'équipe)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="indisponibilites")
    debut = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    motif = models.CharField(max_length=12, choices=MotifIndisponibiliteVehicule.choices,
                             default=MotifIndisponibiliteVehicule.MAINTENANCE)
    commentaire = models.CharField(max_length=255, blank=True, default="")
    mobilisation = models.ForeignKey(Mobilisation, on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="indisponibilites_vehicules")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["debut"]


class ModeleDispositif(EnvironmentScopedModel):
    """Ce qu'il faut pour tenir un dispositif type : « Poste de secours de manifestation »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="modeles_dispositif")
    nom = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    #: Ouvert en continu, ou sur une plage chaque jour (une manifestation de 14 h à 23 h). Une
    #: plage qui finit avant de commencer passe minuit (20 h → 2 h).
    h24 = models.BooleanField(default=True)
    heure_ouverture = models.TimeField(null=True, blank=True)
    heure_fermeture = models.TimeField(null=True, blank=True)
    #: Présence minimale d'une personne pour compter avec des relèves. Vide : seuls comptent
    #: ceux qui couvrent toute l'ouverture.
    duree_minimale_heures = models.PositiveSmallIntegerField(null=True, blank=True,
                                                             validators=[MinValueValidator(1), MaxValueValidator(24)])
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class PosteDispositif(models.Model):
    """Un poste du dispositif, répété `multiplicateur` fois : « Binôme de secours × 3 »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dispositif = models.ForeignKey(ModeleDispositif, on_delete=models.CASCADE, related_name="postes")
    nom = models.CharField(max_length=120)
    #: Le type de point qu'il tient, pris dans le catalogue des points (poste de secours, PC…).
    type_point = models.ForeignKey("PointType", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    multiplicateur = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(100)])
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "nom"]


class BesoinPoste(models.Model):
    """Le personnel d'un poste, EN PLUS de l'équipage de ses véhicules : « Chef de binôme ×1 :
    PSE2 ». Comme pour l'équipage, les qualifications d'une ligne sont toutes exigées."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteDispositif, on_delete=models.CASCADE, related_name="besoins")
    role = models.CharField(max_length=80)
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)])
    qualifications = models.ManyToManyField(Qualification, blank=True, related_name="+")
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "role"]


class VehiculePoste(models.Model):
    """Les véhicules d'un poste : « VPSP ×1 ». Leur équipage s'ajoute au personnel du poste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteDispositif, on_delete=models.CASCADE, related_name="vehicules")
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.PROTECT, related_name="+")
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])


class AppareilMobilise(EnvironmentScopedModel):
    """Un appareil suivi à l'unité (radio n° 12, DSA, bouteille) parti avec une mobilisation
    (16/12/2026) : avec UNE équipe, ou au pool ; pointé au retour."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobilisation = models.ForeignKey("Mobilisation", on_delete=models.CASCADE, related_name="appareils")
    appareil = models.ForeignKey("AppareilStock", on_delete=models.PROTECT, related_name="mobilisations")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="appareils_mobilises")
    rendu_le = models.DateTimeField(null=True, blank=True)
    #: Au retour : RENDU, MANQUANT ou HS (en panne).
    retour = models.CharField(max_length=10, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]


class VehiculeMobilise(EnvironmentScopedModel):
    """Un véhicule du parc parti avec une équipe d'une mobilisation. Toujours lié à l'équipe :
    seuls ses membres le conduisent et l'arment (règle du 15/12/2026 pour le matériel lié).
    Engagé à la validation, libéré au retour."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobilisation = models.ForeignKey(Mobilisation, on_delete=models.CASCADE, related_name="vehicules")
    vehicule = models.ForeignKey(Vehicule, on_delete=models.PROTECT, related_name="mobilisations")
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, related_name="vehicules_mobilises")
    rendu_le = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]



# ── Contrôle avant départ, anomalies et entretien des véhicules (16/12/2026) ────────────────
#
# Demande de Sylvain après AmbuCheck : checklists par type de véhicule, versionnées et tracées ;
# entretien par date ou kilométrage, avec historique et coûts ; alertes. Le contrôle se fait sur
# le site, sur /terrain et dans l'application Android, à partir du QR code collé dans le véhicule.

class ChecklistVehicule(EnvironmentScopedModel):
    """La liste à vérifier pour un modèle de véhicule, dans UNE version. La modifier en crée une
    nouvelle : un contrôle passé garde la liste telle qu'elle était le jour où il a été fait."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="checklists")
    version = models.PositiveIntegerField(default=1)
    actif = models.BooleanField(default=True, help_text="La version en vigueur ; les autres sont l'historique.")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["modele", "-version"]
        constraints = [models.UniqueConstraint(fields=["modele", "version"], name="uq_checklist_version")]


class TypePointChecklist(models.TextChoices):
    PRESENCE = "PRESENCE", "Présent / absent / défectueux"
    QUANTITE = "QUANTITE", "Quantité à compter"
    ETAT = "ETAT", "Bon état / à reprendre"
    KILOMETRAGE = "KILOMETRAGE", "Relevé du kilométrage"
    SCELLE = "SCELLE", "Scellé : numéro relevé"
    PEREMPTION = "PEREMPTION", "Péremption : première date relevée"


class PointChecklist(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    checklist = models.ForeignKey(ChecklistVehicule, on_delete=models.CASCADE, related_name="points")
    ordre = models.PositiveSmallIntegerField(default=0)
    section = models.CharField(max_length=80, blank=True, default="", help_text="« Cabine », « Cellule », « Sac PS ».")
    libelle = models.CharField(max_length=160)
    type = models.CharField(max_length=12, choices=TypePointChecklist.choices, default=TypePointChecklist.PRESENCE)
    #: La dotation : l'article du stock et la quantité attendue à bord (comparée au stock du véhicule).
    article = models.ForeignKey("ArticleStock", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    quantite_attendue = models.PositiveIntegerField(null=True, blank=True)
    #: Un défaut sur ce point interdit le départ : le véhicule devient indisponible.
    bloquant = models.BooleanField(default=False)

    class Meta:
        ordering = ["ordre"]


class ResultatPoint(models.TextChoices):
    OK = "OK", "Conforme"
    ABSENT = "ABSENT", "Absent"
    DEFECTUEUX = "DEFECTUEUX", "Défectueux"
    INSUFFISANT = "INSUFFISANT", "Quantité insuffisante"


class MomentControle(models.TextChoices):
    COURANT = "COURANT", "Contrôle courant"
    DEPART = "DEPART", "Départ en renfort"
    RETOUR = "RETOUR", "Retour de renfort"


class ControleVehicule(EnvironmentScopedModel):
    """Un contrôle avant départ, signé : qui, quand, sur quelle version de la liste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="controles")
    checklist = models.ForeignKey(ChecklistVehicule, on_delete=models.PROTECT, related_name="controles")
    fait_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    #: La signature : le nom tel que la personne l'a tapé pour valider, et l'heure.
    signe_nom = models.CharField(max_length=120)
    date = models.DateTimeField(default=timezone.now)
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    conforme = models.BooleanField(default=True)
    commentaire = models.TextField(blank=True, default="")
    #: Un sac seul (sa section de la liste, ouverte par le QR du sac) ; vide : tout le véhicule.
    section = models.CharField(max_length=80, blank=True, default="")
    #: Contrôle courant, ou inventaire au départ / au retour d'un renfort (comparés ensuite).
    moment = models.CharField(max_length=8, choices=MomentControle.choices, default=MomentControle.COURANT)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="controles_vehicules")

    class Meta:
        ordering = ["-date"]


class ReponseControle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    controle = models.ForeignKey(ControleVehicule, on_delete=models.CASCADE, related_name="reponses")
    point = models.ForeignKey(PointChecklist, on_delete=models.PROTECT, related_name="+")
    resultat = models.CharField(max_length=12, choices=ResultatPoint.choices, default=ResultatPoint.OK)
    quantite = models.PositiveIntegerField(null=True, blank=True)
    scelle = models.CharField(max_length=40, blank=True, default="")
    #: Point PEREMPTION : la date la plus proche vue (médicaments, pansements, solutés).
    peremption = models.DateField(null=True, blank=True)
    commentaire = models.CharField(max_length=300, blank=True, default="")
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, null=True, blank=True,
                              validators=[validate_image_file])


class ScelleVehicule(EnvironmentScopedModel):
    """Le scellé posé sur un sac ou un coffre (16/12/2026) : son numéro. Au contrôle, un numéro
    différent, ou un scellé rompu, dit que le sac a été ouvert : il faut le vérifier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="scelles")
    #: Le libellé du point de la liste (« Sac PS — scellé ») : stable d'une version à l'autre.
    point = models.CharField(max_length=160)
    numero = models.CharField(max_length=40)
    pose_le = models.DateTimeField(default=timezone.now)
    pose_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rompu_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pose_le"]


class PhotoRangement(EnvironmentScopedModel):
    """La photo de référence d'un compartiment (16/12/2026) : comment le ranger, montrée pendant
    le contrôle à côté des points de sa section."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="rangements")
    section = models.CharField(max_length=80)
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, validators=[validate_image_file])
    date = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["modele", "section"], name="uq_rangement_section")]


class GraviteAnomalie(models.TextChoices):
    MINEURE = "MINEURE", "Mineure : le véhicule peut partir"
    BLOQUANTE = "BLOQUANTE", "Bloquante : départ interdit"


class StatutAnomalie(models.TextChoices):
    SIGNALEE = "SIGNALEE", "Signalée"
    EN_REPARATION = "EN_REPARATION", "En réparation"
    RESOLUE = "RESOLUE", "Résolue"


class ZoneVehicule(models.TextChoices):
    """Où est le défaut, pointé sur le schéma du véhicule vu de dessus."""
    AVANT = "AVANT", "Avant"
    ARRIERE = "ARRIERE", "Arrière"
    GAUCHE = "GAUCHE", "Côté gauche"
    DROITE = "DROITE", "Côté droit"
    TOIT = "TOIT", "Toit"
    CABINE = "CABINE", "Cabine"
    CELLULE = "CELLULE", "Cellule, coffres"
    MECANIQUE = "MECANIQUE", "Mécanique"


class AnomalieVehicule(EnvironmentScopedModel):
    """Un défaut constaté (au contrôle ou signalé à part), suivi jusqu'à sa résolution. Bloquante,
    elle rend le véhicule indisponible jusqu'à ce qu'on la dise résolue."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="anomalies")
    controle = models.ForeignKey(ControleVehicule, on_delete=models.SET_NULL, null=True, blank=True, related_name="anomalies")
    libelle = models.CharField(max_length=300)
    zone = models.CharField(max_length=10, choices=ZoneVehicule.choices, blank=True, default="")
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, null=True, blank=True,
                              validators=[validate_image_file])
    gravite = models.CharField(max_length=10, choices=GraviteAnomalie.choices, default=GraviteAnomalie.MINEURE)
    statut = models.CharField(max_length=14, choices=StatutAnomalie.choices, default=StatutAnomalie.SIGNALEE)
    indisponibilite = models.OneToOneField(IndisponibiliteVehicule, on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="anomalie")
    signalee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_signalement = models.DateTimeField(default=timezone.now)
    garage = models.CharField(max_length=120, blank=True, default="")
    rdv_garage = models.DateTimeField(null=True, blank=True)
    cout = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    resolution = models.CharField(max_length=300, blank=True, default="")
    resolue_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    resolue_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_signalement"]


class PlanEntretien(EnvironmentScopedModel):
    """Un entretien périodique : « Vidange tous les 15 000 km ou 12 mois », le premier atteint."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="plans_entretien")
    libelle = models.CharField(max_length=120)
    tous_les_mois = models.PositiveSmallIntegerField(null=True, blank=True)
    tous_les_km = models.PositiveIntegerField(null=True, blank=True)
    dernier_le = models.DateField(null=True, blank=True)
    dernier_km = models.PositiveIntegerField(null=True, blank=True)
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["libelle"]


class EntretienVehicule(EnvironmentScopedModel):
    """Un entretien fait : date, kilométrage, coût, garage. Fait au titre d'un plan, il en remet
    l'échéance à zéro."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="entretiens")
    plan = models.ForeignKey(PlanEntretien, on_delete=models.SET_NULL, null=True, blank=True, related_name="realisations")
    libelle = models.CharField(max_length=160)
    date = models.DateField()
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    cout = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    garage = models.CharField(max_length=120, blank=True, default="")
    commentaire = models.TextField(blank=True, default="")
    saisi_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]


class CarteCarburant(EnvironmentScopedModel):
    """Une carte carburant (16/12/2026) : à quel véhicule elle va, et son code, chiffré, montré
    au seul bureau, chaque lecture tracée."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="cartes_carburant")
    vehicule = models.ForeignKey(Vehicule, on_delete=models.SET_NULL, null=True, blank=True, related_name="cartes_carburant")
    fournisseur = models.CharField(max_length=80, blank=True, default="")
    fin_numero = models.CharField(max_length=8, blank=True, default="", help_text="Les derniers chiffres, pour la reconnaître.")
    code = EncryptedTextField(blank=True, default="")
    expire_le = models.DateField(null=True, blank=True)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fournisseur", "fin_numero"]


class CarnetBord(EnvironmentScopedModel):
    """Le carnet de bord du véhicule (16/12/2026) : une sortie (qui, d'où à où en kilomètres,
    pourquoi) ou un plein (litres, montant). Le kilométrage du véhicule en suit les relevés."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="carnet")
    date = models.DateField()
    conducteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    conducteur_nom = models.CharField(max_length=120, blank=True, default="")
    km_depart = models.PositiveIntegerField(null=True, blank=True)
    km_arrivee = models.PositiveIntegerField(null=True, blank=True)
    motif = models.CharField(max_length=160, blank=True, default="")
    litres = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    montant = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    carte = models.ForeignKey(CarteCarburant, on_delete=models.SET_NULL, null=True, blank=True, related_name="pleins")
    commentaire = models.CharField(max_length=300, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]


class ProtocoleHygiene(EnvironmentScopedModel):
    """Un protocole de nettoyage ou de désinfection du véhicule (16/12/2026) : « désinfection de
    la cellule tous les 7 jours », avec ses consignes. Chaque passage est signé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="protocoles_hygiene")
    libelle = models.CharField(max_length=120)
    tous_les_jours = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Vide : à la demande seulement.")
    consignes = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["libelle"]


class HygieneFaite(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    protocole = models.ForeignKey(ProtocoleHygiene, on_delete=models.CASCADE, related_name="passages")
    fait_le = models.DateTimeField(default=timezone.now)
    fait_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    signe_nom = models.CharField(max_length=120)
    produits = models.CharField(max_length=200, blank=True, default="")
    commentaire = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-fait_le"]


class TypeDotation(models.TextChoices):
    EPI = "EPI", "EPI (casque, gants, gilet…)"
    TENUE = "TENUE", "Tenue"
    BIP = "BIP", "Bip, radio"
    BADGE = "BADGE", "Badge, carte"
    CLE = "CLE", "Clé"
    AUTRE = "AUTRE", "Autre"


class DotationPersonnelle(EnvironmentScopedModel):
    """Ce qu'un membre a reçu et doit rendre (16/12/2026) : EPI, tenue, bip, badge, clé. Les
    échanges et les pertes se lisent dans l'historique (une ligne rendue, une autre remise)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="dotations")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dotations")
    type = models.CharField(max_length=6, choices=TypeDotation.choices, default=TypeDotation.EPI)
    designation = models.CharField(max_length=120)
    taille = models.CharField(max_length=20, blank=True, default="")
    numero = models.CharField(max_length=60, blank=True, default="")
    remis_le = models.DateField()
    rendu_le = models.DateField(null=True, blank=True)
    motif_retour = models.CharField(max_length=10, blank=True, default="", help_text="RENDU, ECHANGE, PERDU, HS.")
    controle_prochain_le = models.DateField(null=True, blank=True, help_text="Contrôle ou fin de vie de l'EPI.")
    commentaire = models.CharField(max_length=300, blank=True, default="")
    remis_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-remis_le"]


class ConsigneParc(EnvironmentScopedModel):
    """Le cahier de consignes de la garde (16/12/2026) : ce que l'équipe montante doit savoir."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="consignes_parc")
    texte = models.CharField(max_length=500)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date = models.DateTimeField(default=timezone.now)
    jusqu_au = models.DateField(null=True, blank=True)
    close = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date"]
