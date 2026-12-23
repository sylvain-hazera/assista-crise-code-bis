import logging

from django.apps import apps
from django.shortcuts import render
from django.http import FileResponse, StreamingHttpResponse, HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions, mixins
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404 as drf_get_object_or_404
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticatedOrReadOnly, AllowAny

from .metrics import EMAILS_FAILED
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .serializers import MyTokenObtainPairSerializer  # if you've defined it in serializers
from django.conf import settings
from django.contrib.auth import authenticate
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from urllib.parse import quote
from django_filters import rest_framework as filters
from rest_framework.filters import OrderingFilter, SearchFilter
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q, F, Func, IntegerField, Prefetch, Count, Exists, Max, OuterRef
from django.db.models.functions import TruncDate
from dateutil.relativedelta import relativedelta
from django.contrib.gis.db.models.functions import Distance
from rest_framework.pagination import PageNumberPagination
from django.utils import timezone

from .heure_locale import fuseau_pour, heure_pour, libelle
from django.utils.dateparse import parse_datetime
from .auth_validation import InstitutionEmailValidator
import csv
import io
import json
import requests
from decimal import Decimal, InvalidOperation
import datetime
import os
import re

from . import role_crise
from .acces_limite import AccesParDomaineMixin, Domaine
import secrets
import math
import unicodedata
import uuid
from collections import Counter
import hashlib
from django.core.files.base import ContentFile
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS

from .alertes_pcs import preparer_checklist_pcs, envoyer_notifications
from .audit import audit_log, get_client_ip, send_mail_logged, send_mail_with_attachment_logged
# Cloisonnement des offres d'aide internes (voir core/visibilite_offres.py). Import au niveau
# du module : ce filtre s'applique a cinq endroits, et l'oublier a l'un d'eux est une fuite.
from .visibilite_offres import offres_visibles
from .notifications_admin import filtre_comptes_en_attente, notifier_administrateurs
from .export import build_crisis_export_zip
from .institution_attachment import (
    find_institution_for_pending_user, attach_user_with_role,
    attach_secours_user_to_institution, resolve_or_invite_responsable,
    grant_institution_and_demo_access, _get_or_create_contact_institution,
)
from .perimetre_admin import (
    admin_sans_filtre, est_administrateur as _est_administrateur_plateforme, institution_regardee,
    institutions_visibles,
)
from .depot_unique import DepotUniqueMixin
from .permissions import (
    administre, est_administrateur_reel, institution_agit_sur, IsAdministrateurReelOuLecture, PeutAccederRadioOuPont,
    EstComptePont,
    PeutAgirPourCompagnon,
    PeutEcrireMessageMesh, PeutEcrireMessageCanal,
    PeutAccederRadio,
    IsInstitutionalActor, IsInstitutionalActorOrBureau, IsAdministrator, IsOwnDeclarationOrInstitutional, IsOwnerOrInstitutional,
    IsSelfOrInstitutional, IsInstitutionMemberOrAdministrator, IsOfferOwnerOrInstitutional,
    INSTITUTIONAL_TYPES, user_can_view_photo, DenyInDemo,
    get_active_environment, get_effective_role, effective_role_or_none, mask_email, mask_phone,
    nom_affichable, est_son_propre_compte, pseudonyme,
    send_mail_env_aware, _peut_gerer_stock_point, is_regulateur_aut_locale_de_la_crise,
)
from .geo_lookup import (
    commune_code_from_point, commune_secteur_codes, commune_risques, commune_risques_date_maj,
    commune_center_from_code,
)
from django.contrib.gis.measure import D
from .imports import (
    CHAMPS_PERSONNEL_COMMUNAL,
    CHAMPS_INSTITUTIONS,
    CHAMPS_HABITATIONS,
    CHAMPS_CORRESPONDANTS_PCS,
    CHAMPS_INTERLOCUTEURS_PCS,
    CHAMPS_MATERIEL_POINT,
    exemple_csv_personnel_communal,
    exemple_csv_institutions,
    exemple_csv_habitations,
    exemple_csv_correspondants_pcs,
    exemple_csv_interlocuteurs_pcs,
    exemple_csv_materiel_point,
    mapping_depuis_entetes,
    LABELS_PERSONNEL_COMMUNAL,
    LABELS_INSTITUTIONS,
    LABELS_HABITATIONS,
    LABELS_CORRESPONDANTS_PCS,
    LABELS_INTERLOCUTEURS_PCS,
    LABELS_MATERIEL_POINT,
    importer_personnel_communal,
    importer_personnel_communal_saisie,
    importer_institutions,
    importer_habitations,
    importer_correspondants_pcs,
    importer_interlocuteurs_pcs,
    importer_materiel_point,
    parse_fichier,
)
from .pagination import OptionalPageNumberPagination, InstitutionPagination, MainCourantePagination
from .main_courante import TYPES_FICHES, appliquer_filtres, libelles as libelles_fiches, rechercher_fiches
from .gestion_equipes import MESSAGE_REFUS, est_hierarchique, peut_gerer_equipe
from .zone_scoping import (
    SECTEUR_CHAMP_PAR_NIVEAU,
    _institution_commune_or_400,
    _institution_secteur_or_400,
    apply_zone,
    filter_queryset_to_viewer_zone,
    object_in_viewer_zone,
    viewer_perimetre,
    viewer_zone_code,
    widen_zone_from_request,
)
from django.contrib.gis.geos import GEOSGeometry, Point

# ── Modules extraits de ce fichier (bloc tenu par l'outil de fractionnement) ──
# Le code de ces noms vit dans le module indiqué ; ils restent importables d'ici.
# Un module extrait n'importe jamais ce fichier-ci au premier niveau.
from .views_imports import (  # noqa: F401
    _mapping_import,
    _refus_mapping,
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
    ImportHabitationsView,
    ImportHabitationsExempleView,
)
from .views_socle import (  # noqa: F401
    logger,
    GPS_IFD_TAG,
    extract_exif_metadata,
    _zones_des_roles,
    _sans_matrix,
    TagLikeViewSetMixin,
    EnvironmentScopedViewSetMixin,
    _nommer_pour,
    _garder_le_rapport,
    _reponse_pdf,
    _crisis_zone_resolver,
    _widen_zone_for_reporting,
    department_code_from_commune_code,
    parse_datetime_param,
    _filter_actif,
    _appartient_a_institution,
    _appartient_a_equipe,
    _peut_operer_equipe,
    _verifier_onboarding_termine,
    _resolve_institution_or_400,
    _lancer_ou_consulter_tache,
    _information_zone_resolver,
    _peut_voir_intervenant,
    _institution_est_autorite_locale,
    _institution_est_publique,
    _institutions_gouvernees,
    _haversine_km,
    _logger_sync,
)
from .views_filtres import (  # noqa: F401
    UUIDInFilter,
    AuthorEmailFilter,
    OfferSearchFilter,
    RequestSearchFilter,
    InformationSearchFilter,
    CrisisSearchFilter,
)
from .views_mesh_commun import (  # noqa: F401
    ACTIONS_PONTS_RADIO,
    _normaliser_texte_sos,
    MOTS_CLES_SOS_MESH,
    _detecter_mot_cle_sos,
    _sans_echos,
    LONGUEUR_MIN_ECHO,
    _echo_de_nos_messages,
    _canal_est_dedie_urgence,
    _signaler_sos_mesh,
    FENETRE_ALERTE_PANNE_COMPANION_S,
    _alerter_panne_companion,
    MESH_DEBIT_FENETRE_SECONDES,
    MESH_DEBIT_MAX_PAR_FENETRE,
    _verifier_debit_mesh_sortant,
    _analyser_cle_pubkey,
    _detecter_cles_dupliquees,
    MESHTASTIC_MAX_OCTETS,
    MESHCORE_MAX_OCTETS,
    _prefixe_expediteur_mesh_sortant,
    _decouper_message_mesh,
    MESHTASTIC_NOM_CANAL_MAX_OCTETS,
    nom_canal_meshtastic_valide,
    psk_meshtastic_base64,
    message_cle_canal_meshtastic,
    _detecter_meshtastic_local,
    _detecter_meshcore_local,
    MeshLocalDetecterView,
    _satellite_appelant_ou_403,
    _noeuds_visibles,
    DEMO_MESH_MESSAGE_PREFIX,
    DEMO_MESH_MESSAGE_MAX_LEN,
    FRAICHEUR_EMISSION_BRUTE,
    _environnement_message_canal,
    _contenu_message_mesh_demo,
    _messages_de_canal_du_satellite,
    _EstAdministrateurReel,
    _marquer_envoi,
    _EstAdministrateur,
    LOT_MAX_TACHES_ADMIN,
)
from .liens_comptes import (  # noqa: F401
    MAGIC_LINK_SALT,
    MAGIC_LINK_SIGNER,
    MOT_DE_PASSE_REFUSE,
    marquer_refus,
    _candidat_de_mon_territoire,
    _refus_d_instruire,
    _adresse_reconnue_pour,
    _refus_de_creer_son_institution,
    lever_le_refus,
    _signataire_lien,
    DUREE_LIEN_SECONDES,
    FIN_ANCIEN_SIGNATAIRE,
    FRONTEND_MAGIC_LINK_PATHS,
    _lien_destine_a_un_autre,
    build_magic_link,
    _declarer_lien_magique,
    mot_de_passe_refuse,
    get_user_from_magic_link,
    send_institution_account_email,
    send_benevole_account_email,
    envoyer_email_creation_compte,
    _traiter_acceptation_convention,
    _enregistrer_acceptation_convention,
    send_crisis_regulateur_invite_email,
    _vue_equipe_link,
    _est_bureau_de_laasc_demandee,
)
from .views_brouillons import (  # noqa: F401
    BrouillonEnvoiViewSet,
    ModeleMessageViewSet,
)
from .views_journaux import (  # noqa: F401
    _CsvSansFormule,
    SondeView,
    BrandingView,
    BrandingLogoView,
    AuditLogViewSet,
    JournalCollectiviteViewSet,
    NotificationViewSet,
)
from .views_benevoles import (  # noqa: F401
    QualificationViewSet,
    QualificationMembreViewSet,
    CampagneDisponibiliteViewSet,
    InvitationAssociationViewSet,
    CandidatureAssociationViewSet,
    MaFicheBenevoleView,
    MesDisponibilitesView,
)
from .views_meshcore_messages import (  # noqa: F401
    MESH_DEBIT_MAX_TOUS_CANAUX,
    _peut_emettre_sur_canal,
    _controler_sortant_humain,
    FRAICHEUR_RADIO_VIVANTE,
    _radio_vivante,
    _provision_designee,
    REGION_EMISSION_MESHCORE,
    _emetteur_brut,
    _cle_canal_meshcore,
    _messages_bruts_meshcore,
    _messages_de_canal_lisibles,
    _tient_toutes_les_radios,
    _RemiseParUnPont,
    MessageMeshLogViewSet,
    _structure_radio,
    exiger_la_main_radio,
    controler_creation_radio,
    controler_modification_radio,
    _EcritureRadioParStructure,
    CanalMeshCoreViewSet,
    MessageCanalMeshCoreViewSet,
    ContactMeshCoreViewSet,
    AlerteMeshSOSViewSet,
)
from .views_meshcore import (  # noqa: F401
    CompagnonMeshCoreViewSet,
    NoeudMeshUtilisateurViewSet,
    _canaux_meshcore_du_compagnon,
    _equipe_en_mission_visible,
    CommandeMeshCoreViewSet,
    exiger_porteur_de_ma_structure,
    RelaisMeshCoreViewSet,
    TracerouteMeshCoreViewSet,
    TacheAdminMeshCoreViewSet,
    enregistrer_compteurs_meshcore,
    SourceObservateurMeshCoreViewSet,
    NoeudPublicMeshCoreViewSet,
)
from .views_meshtastic import (  # noqa: F401
    CompagnonMeshtasticViewSet,
    NoeudUtilisateurMeshtasticViewSet,
    MessageMeshtasticLogViewSet,
    CanalMeshtasticViewSet,
    MessageCanalMeshtasticViewSet,
    ContactMeshtasticViewSet,
    LiaisonMeshtasticViewSet,
    CHAMPS_CONFIGURATION_NOEUD,
    enregistrer_telemetrie_meshtastic,
    enregistrer_liaison_meshtastic,
    liaisons_du_traceroute,
    TacheAdminMeshtasticViewSet,
    ConfigurationNoeudMeshtasticViewSet,
)
from .views_satellites import (  # noqa: F401
    _communes_visibles_supervision,
    _payload_donnees_mutable,
    _notifier_conflit_synchronisation,
    _portee_evenement_satellite,
    CHAMPS_AUTEUR_SYNCHRONISATION,
    _auteurs_du_satellite,
    _deja_le_contenu,
    _appliquer_evenement_synchronisation,
    _dossiers_et_biens_du_satellite,
    _compte_ferme_au_central,
    _appliquer_decision_candidature,
    _branding_pour_satellite,
    VersionSatelliteViewSet,
    _adresses_locales_valides,
    SatelliteViewSet,
    ConflitSynchronisationViewSet,
)
from .views_institutions import (  # noqa: F401
    INVITATIONS_INSTITUTION_PAR_JOUR,
    _ce_qui_partirait_avec,
    _dire_ce_qui_reste,
    InstitutionTypeViewSet,
    _est_membre_bureau,
    InstitutionViewSet,
    RoleOperationnelViewSet,
    InstitutionCompetenceViewSet,
    AffectationRoleOperationnelViewSet,
    DelegationCompetenceViewSet,
    _disponibilite_du_jour,
    DisponibiliteOperationnelleViewSet,
    ContactInstitutionViewSet,
    InstitutionDomaineViewSet,
)
from .views_comptes import (  # noqa: F401
    refus_anti_robot,
    UserViewSet,
    _notifier_responsable_reserve,
    MyTokenObtainPairView,
    MyTokenRefreshView,
    ConservationPiecesView,
    PieceIdentiteReserveViewSet,
    DefiInscriptionView,
    RegisterView,
    InstitutionValidationView,
    AccountActivationView,
    _session_par_lien,
    MagicLoginView,
    UserMeView,
    InstitutionActiveView,
    PerimetreAdminView,
    ChangePasswordView,
    PasswordResetRequestView,
    PasswordResetConfirmView,
    DefinirMonMotDePasseView,
)
from .affectation_dossiers import (  # noqa: F401
    _comme_dossier,
    _exiger_regulation,
    resolve_or_invite_demandeur,
    resolve_or_invite_benevole,
    send_point_volunteer_confirmation_email,
    _notify_regulateurs_creneau_a_valider,
    send_benevole_validation_result_email,
    send_engagement_confirmation_email,
    team_zone_specificity,
    annotate_distance_from_crisis,
    STATUTS_DOSSIER_EN_ATTENTE,
    resuggerer_dossiers,
    rebrasser,
    requalifier_dossiers_en_attente,
    apprendre_affectation,
    affecter_competences_aux_crises,
    resolve_competence_for_request,
    resolve_competence_for_information,
    resolve_besoin_for_request,
    resolve_besoin_for_information,
    STATUTS_DOSSIER_CHARGE_ACTIVE,
    _equipe_acceptee_pour,
    meilleure_equipe_pour_competence,
    _dossier_pour_soumission,
    _assign_request_to_team,
    _assign_information_to_team,
    _regulateurs_pour_dossier,
    populate_dossier_participants_and_notify,
    _TRANSFORM_SUFFIX,
    _TRANSFORM_TYPE_FIELD,
    _transform_deja_affecte,
    _transformer_soumission,
)
# ── fin du bloc des modules extraits ──


from .crypto_fields import blind_index, empreinte_jeton
from .models import (
    AffectationRotation,
    CampagneDisponibilite,
    CibleCampagne,
    EtatCible,
    RotationCampagne,
    StatutAffectationRotation,
    StatutCampagne,
    DemandeAccesRadio,
    NoeudPublicMeshCore,
    RattachementNoeudRadio,
    SourceObservateurMeshCore,
    TacheAdminMeshCore,
    TypeTacheAdminMeshCore,
    TACHES_ADMIN_MESHCORE_ECRITURE, TACHES_ADMIN_MESHCORE_SESSION,
    TACHES_ADMIN_MESHCORE_LOCALES, TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE,
    NiveauAccesRadio,
    StatutDemandeAccesRadio,
    Environment,
    SiteSensible,
    ImportOpenData,
    SourceSiteSensible,
    SuiviSiteSensible,
    EchelonCompetence,
    ECHELON_PAR_NIVEAU_SECTEUR,
    StatutSiteSensible,
    StatutImportOpenData,
    UserRole,
    VisibiliteOffre,
    InstitutionType,
    Institution,
    RoleOperationnel,
    InstitutionCompetence,
    AffectationRoleOperationnel,
    DelegationCompetence,
    DisponibiliteOperationnelle,
    ContactInstitution,
    InstitutionDomaine,
    PointType,
    PointOperationnel,
    ImplicationInstitution,
    BesoinNature,
    ContributionZoneCommune,
    ZoneAjouteeCrise,
    DemandeMobilisation, TypeDemandeMobilisation, StatutDemandeMobilisation,
    TypeImplication,
    StatutImplication,
    User, Crisis, TypeCrise, Request, RequestPhoto, Offer, OfferPhoto, OfferMessage, Information, DisponibiliteOffre, DisponibilitePointEquipe, MaterielPoint,
    MaterielCatalogue, ContributionMateriel, StatutMateriel, TypeMateriel, NiveauStock, RegistrePresence, TypePersonneAccueillie, DeclarationSecurite, SituationDeclarant,
    AffectationLogementIntervenant,
    CreneauEquipe,
    DossierRelogement,
    SolutionRelogement,
    StatutCreneauEquipe,
    StatutDossierRelogement,
    TitreOccupation,
    TypeSolutionRelogement,
    SuiviMaterielEvenement,
    CompagnonMeshCore, CompteMqtt, SourceLiaisonMeshtastic, LiaisonMeshtastic, NoeudMeshUtilisateur, MessageMeshLog, DirectionMessageMesh, StatutMessageMesh,
    CommandeMeshCore, TypeCommandeMeshCore, StatutCommandeMeshCore,
    TracerouteMeshCore, StatutTraceroute,
    RelaisMeshCore, CanalMeshCore, MessageCanalMeshCore, ContactMeshCore, TypeContactMeshCore,
    CanalMeshCoreDetecte, CanalMeshCoreObsolete, ProvisionCanalMeshCore, AlerteMeshSOS, ProtocoleMesh,
    MeshCoreConnexionType, MeshtasticConnexionType,
    CompagnonMeshtastic, NoeudUtilisateurMeshtastic, MessageMeshtasticLog,
    CanalMeshtastic, MessageCanalMeshtastic, ContactMeshtastic,
    TacheAdminMeshtastic, StatutTacheAdminMeshtastic, TypeTacheAdminMeshtastic, TACHES_ADMIN_ECRITURE,
    CalibrationRadio, CouvertureRadioSite, StatutCouvertureRadio,
    TENTATIVES_MAX_TACHE_ADMIN, DELAI_RECLAMATION_TACHE_ADMIN_S, ConfigurationNoeudMeshtastic,
    Satellite, JetonEnrolementSatellite, ProfilSatellite, StatutEnrolementSatellite,
    VersionSatellite, MiseAJourSatellite, StatutMiseAJour,
    EvenementSynchronisation, EtatEvenementSynchronisation, ConflitSynchronisation,
    StatutConflitSynchronisation, ModeleSynchronisable,
    AffectationPointBenevole, StatutAffectation,
    RecherchePersonne, RecherchePersonneCommentaire, Besoin, Notification, DossierParticipant,
    RecherchePersonneCommentairePhoto, RecherchePersonneLecture, RecherchePersonneLectureHistorique,
    Document, DossierCommentaire, DossierHistorique, BesoinCompetence, BesoinMateriel, Competence, Dossier, Mission,
    AuditLog, AuditAction,
    RecherchePersonneHistorique, RecherchePersonnePhoto,
    AffectationCompetence, RequestType, RequestTypeBesoin, OfferType, InformationType, OfferTypeBesoin, InformationTypeBesoin, Team,
    TeamDelegation,
    EngagementRessource, StatutEngagementRessource,
    Status,
    DernierePositionUtilisateur,
    BrouillonEnvoi,
    ConfigurationEnvoiInstitution,
    EchelonEquipe,
    FicheBenevole,
    StatutQualification,
    ModeleMessage,
    SalonMatrixEquipe,
    SalonMatrixMission,
    TypeSalonEquipe,
    SalonMatrixInstitution,
    TypeSalonInstitution,
    HistoriquePositionUtilisateur,
    Zone,
    ConfigurationAlerteSismique,
    InterlocuteurAlertePCS, NotificationAlertePCS, ModeAlertePCS, StatutNotificationPCS, ReponseContactPCS,
    RisqueMajeurType, RisqueCommunal,
    TypeVulnerabilite, PersonneVulnerable,
    HabilitationRegistreVulnerables, QualiteDesignataire,
    VERSION_ENGAGEMENT_SECRET_REGISTRE,
    TYPES_COLLECTIVITE_TERRITORIALE,
    CandidatureAssociation, InvitationAssociation,
    Qualification, QualificationMembre,
    SecteurRecherche, StatutSecteurRecherche,
    Plan,
    PlanMissionModele,
    JournalCollectivite,
    Commune,
    BienSinistre,
    Habitation,
    HabitationCommentaire,
    HabitationHistorique,
    PointageTerrain,
    StatutPointageTerrain,
    RattachementHabitation,
    StatutRattachementHabitation,
    TypeLienHabitation,
    StatutEvaluationHabitation,
    StatutChantierHabitation,
    ModuleDegatsCrise,
    InstitutionWebDomaine,
    PieceIdentiteReserve,
)
from .branding import (
    resolve_institution_branding, branding_for_institution, send_branded_mail,
    send_branded_mail_env_aware, send_modele_mail,
)

from .serializers import (
    SalonMatrixMissionSerializer,
    AffectationRotationSerializer,
    CampagneDisponibiliteSerializer,
    CreneauEquipeSerializer,
    DossierRelogementSerializer,
    SolutionRelogementSerializer,
    CibleCampagneSerializer,
    RotationCampagneSerializer,
    DemandeAccesRadioSerializer,
    BrouillonEnvoiSerializer,
    ConfigurationEnvoiInstitutionSerializer,
    FicheBenevoleSerializer,
    ModeleMessageSerializer,
    MesDisponibilitesSerializer,
    MotDePasseChoisiSerializer,
    NoeudPublicMeshCoreSerializer,
    RattachementNoeudRadioSerializer,
    SourceObservateurMeshCoreSerializer,
    TacheAdminMeshCoreSerializer,
    CandidatureAssociationSerializer,
    InvitationAssociationSerializer,
    QualificationMembreSerializer,
    QualificationSerializer,
    SiteSensibleSerializer,
    ImportOpenDataSerializer,
    validate_crisis_open,
    AuditLogSerializer,
    AuditLogAdminSerializer,
    JournalCollectiviteSerializer,
    commentaire_de_main_courante,
    InstitutionTypeSerializer,
    InstitutionSerializer,
    RoleOperationnelSerializer,
    InstitutionCompetenceSerializer,
    AffectationRoleOperationnelSerializer,
    DelegationCompetenceSerializer,
    DisponibiliteOperationnelleSerializer,
    PointTypeSerializer,
    ContactInstitutionSerializer,
    InstitutionDomaineSerializer,
    PointOperationnelSerializer,
    PointOperationnelPublicSerializer,
    ImplicationInstitutionSerializer,
    RecherchePersonnePhotoSerializer,
    DocumentSerializer,
    RecherchePersonneSerializer,
    RecherchePersonneCommentaireSerializer,
    RecherchePersonneCommentairePhotoSerializer,
    DossierCommentaireSerializer,
    DossierHistoriqueSerializer,
    NotificationSerializer,
    DemandeMobilisationSerializer,
    UserSerializer,
    RecherchePersonneLectureSerializer,
    RecherchePersonneLectureHistoriqueSerializer,
    CrisisSerializer,
    RequestTypeBesoinSerializer,
    OfferTypeBesoinSerializer,
    InformationTypeBesoinSerializer,
    RequestSerializer,
    RequestPhotoSerializer,
    RequestPublicEditSerializer,
    OfferSerializer,
    OfferPublicEditSerializer,
    OfferNationalPartialSerializer,
    OfferPhotoSerializer,
    OfferMessageSerializer,
    DisponibiliteOffreSerializer,
    DisponibilitePointEquipeSerializer,
    MaterielPointSerializer,
    MaterielCatalogueSerializer,
    CompagnonMeshCoreSerializer, CompteMqttSerializer, LiaisonMeshtasticSerializer,
    TacheAdminMeshtasticSerializer, ConfigurationNoeudMeshtasticSerializer,
    CalibrationRadioSerializer, CouvertureRadioSiteSerializer,
    NoeudMeshUtilisateurSerializer,
    MessageMeshLogSerializer,
    CommandeMeshCoreSerializer,
    TracerouteMeshCoreSerializer,
    AlerteMeshSOSSerializer,
    RelaisMeshCoreSerializer,
    SatelliteSerializer, VersionSatelliteSerializer, MiseAJourSatelliteSerializer,
    JetonEnrolementSatelliteSerializer,
    ConflitSynchronisationSerializer,
    CanalMeshCoreSerializer,
    MessageCanalMeshCoreSerializer,
    SalonMatrixEquipeSerializer,
    SalonMatrixInstitutionSerializer,
    ContactMeshCoreSerializer,
    CompagnonMeshtasticSerializer,
    NoeudUtilisateurMeshtasticSerializer,
    MessageMeshtasticLogSerializer,
    CanalMeshtasticSerializer,
    MessageCanalMeshtasticSerializer,
    ContactMeshtasticSerializer,
    ContributionMaterielSerializer,
    RegistrePresenceSerializer,
    SuiviMaterielEvenementSerializer,
    DeclarationSecuriteSerializer,
    AffectationPointBenevoleSerializer,
    InformationSerializer,
    InformationPublicEditSerializer,
    RequestTypeSerializer,
    OfferTypeSerializer,
    InformationTypeSerializer,
    TeamSerializer,
    CompetenceSerializer,
    DossierSerializer,
    MissionSerializer,
    AffectationCompetenceSerializer,
    BesoinSerializer,
    RecherchePersonneHistoriqueSerializer,
    BesoinCompetenceSerializer,
    BesoinMaterielSerializer,
    DernierePositionUtilisateurSerializer,
    ZoneSerializer,
    ConfigurationAlerteSismiqueSerializer,
    InterlocuteurAlertePCSSerializer,
    NotificationAlertePCSSerializer,
    RisqueMajeurTypeSerializer,
    RisqueCommunalSerializer,
    TypeVulnerabiliteSerializer,
    PersonneVulnerableSerializer,
    HabilitationRegistreVulnerablesSerializer,
    SecteurRechercheSerializer,
    PlanSerializer,
    PlanMissionModeleSerializer,
    BienSinistreSerializer,
    HabitationSerializer,
    HabitationCommentaireSerializer,
    HabitationHistoriqueSerializer,
    RattachementHabitationSerializer,
    ModuleDegatsCriseSerializer,
    PieceIdentiteReserveSerializer,
)


class BesoinViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    # TagLikeViewSetMixin : recherche par mots-clés (?q=) et dédoublonnage insensible à la
    # casse à la création — même mécanisme que CompetenceViewSet (voir TagLikeViewSetMixin),
    # utilisé par l'admin Besoins (app-tag-search-input) pour créer/rattacher un nouveau
    # thème sans dupliquer une entrée déjà proche sous une casse différente. Contrairement à
    # CompetenceViewSet, reste authentifié uniquement (pas d'AllowAny) : Besoin n'est consommé
    # que côté formulaire de déclaration de crise, déjà réservé aux acteurs institutionnels,
    # jamais depuis un formulaire public anonyme.
    queryset = Besoin.objects.all()
    serializer_class = BesoinSerializer

    def get_permissions(self):
        # Une institution peut proposer un thème ; le modifier ou le supprimer (ses
        # correspondances partent avec) revient à l'administrateur (22/12/2026).
        if self.action == 'create':
            return [IsInstitutionalActor()]
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        besoin = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Besoin",
            objet_id=besoin.id,
            commentaire=f"Création besoin : {besoin}",
        )

class CorrespondanceViewSetMixin:
    """Correspondances du référentiel (type -> besoin -> compétence / matériel), communes à PROD
    et DEMO : lecture pour tout compte connecté, modification réservée aux administrateurs
    (22/10/2026 -- jusqu'ici n'importe quel compte connecté pouvait les changer). Une
    correspondance ajoutée requalifie aussitôt les dossiers en attente qu'elle concerne (voir
    requalifier_dossiers_en_attente)."""

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [permissions.IsAuthenticated()]
        # Le rôle réel : ces correspondances sont communes aux deux zones (22/12/2026).
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        correspondance = serializer.save()
        audit_log(
            request=self.request, action_code="CREATION", objet_type=correspondance.__class__.__name__,
            objet_id=correspondance.id, commentaire=f"Correspondance ajoutée : {correspondance}",
        )
        requalifier_dossiers_en_attente()

    def perform_destroy(self, instance):
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type=instance.__class__.__name__,
            objet_id=instance.id, commentaire=f"Correspondance supprimée : {instance}",
        )
        instance.delete()


class BesoinCompetenceViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = BesoinCompetence.objects.select_related('besoin', 'competence').all()
    serializer_class = BesoinCompetenceSerializer

class BesoinMaterielViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = BesoinMateriel.objects.select_related('besoin', 'materiel').all()
    serializer_class = BesoinMaterielSerializer

class RequestTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = RequestTypeBesoin.objects.select_related('request_type', 'besoin').all()
    serializer_class = RequestTypeBesoinSerializer

class OfferTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = OfferTypeBesoin.objects.select_related('offer_type', 'besoin').all()
    serializer_class = OfferTypeBesoinSerializer

class InformationTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = InformationTypeBesoin.objects.select_related('information_type', 'besoin').all()
    serializer_class = InformationTypeBesoinSerializer


_PONT_BESOIN_PAR_AXE = {
    "request": (RequestTypeBesoin, "request_type_id"),
    "offer": (OfferTypeBesoin, "offer_type_id"),
    "information": (InformationTypeBesoin, "information_type_id"),
}

# Catalogue complet par axe, servi en repli quand le filtrage par thèmes ne laisse rien (voir
# TypesALecouteView) : InformationType n'a pas de drapeau `actif`, les deux autres si.
_CATALOGUE_TYPE_PAR_AXE = {
    "request": RequestType,
    "offer": OfferType,
    "information": InformationType,
}


class TypesALecouteView(generics.GenericAPIView):
    """Filtre le sélecteur de type des formulaires publics (Request/Offer/Information) aux
    seuls thèmes qu'au moins une institution a déclarés "à l'écoute" pour la crise choisie --
    voir besoins_ecoute.besoins_a_lecoute. AllowAny : consultée AVANT tout dépôt, par un visiteur
    qui n'a pas forcément de compte (même logique que HabitationViewSet en lecture, ou
    RattachementHabitationViewSet.create). `commune_code` restreint en plus à la zone de la
    crise pour "request"/"information" (un demandeur ou un signalement sont naturellement dans
    ou près de la zone) -- PAS pour "offer" (un offreur peut être n'importe où, voir plus bas)."""

    permission_classes = [AllowAny]

    def get(self, request):
        from .besoins_ecoute import besoins_a_lecoute

        crise_id = request.query_params.get('crise')
        commune_code = request.query_params.get('commune_code')
        axe = request.query_params.get('axe')

        if axe not in _PONT_BESOIN_PAR_AXE:
            return Response({"error": "axe doit être request, offer ou information."}, status=status.HTTP_400_BAD_REQUEST)
        # commune_code non requis pour "offer" -- voir besoins_a_lecoute, pas de restriction
        # géographique pour une proposition d'aide.
        if not crise_id or (axe != 'offer' and not commune_code):
            return Response({"error": "crise est obligatoire (commune_code aussi, sauf pour axe=offer)."}, status=status.HTTP_400_BAD_REQUEST)

        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        # "offer" (proposer de l'aide) : pas de restriction géographique -- un offreur peut être
        # n'importe où (logement à 50km, trajet depuis une autre ville...), contrairement à un
        # demandeur/signalement, naturellement dans ou près de la zone -- décision explicite de
        # l'utilisateur (25/09), voir besoins_ecoute.besoins_a_lecoute.
        besoins = besoins_a_lecoute(crise, None if axe == 'offer' else commune_code)
        pont_model, champ_type_id = _PONT_BESOIN_PAR_AXE[axe]
        type_ids = list(
            pont_model.objects.filter(besoin__in=besoins)
            .values_list(champ_type_id, flat=True).distinct()
        )

        # Repli : aucun type à proposer, soit parce qu'aucune institution n'a déclaré de thème
        # (une implication ACTEUR créée automatiquement — déclaration de crise, point confié à
        # une équipe — n'en a aucun, la validation « au moins un thème » ne couvrant que la
        # déclaration manuelle), soit parce que les thèmes déclarés ne correspondent à aucun
        # type de ce formulaire. Jusqu'ici le visiteur se heurtait à « Aucun thème à l'écoute »
        # et ne pouvait RIEN déposer : ni demander de l'aide, ni en proposer, ni signaler un
        # danger. Mieux vaut recueillir un dépôt mal rangé que de laisser quelqu'un sans voix
        # un jour de crise — le formulaire le dit explicitement au visiteur (`repli`).
        repli = not type_ids
        if repli:
            catalogue = _CATALOGUE_TYPE_PAR_AXE[axe].objects.all()
            if axe != 'information':  # InformationType n'a pas de drapeau `actif`
                catalogue = catalogue.filter(actif=True)
            type_ids = list(catalogue.values_list('id', flat=True))

        # Classement « quoi + pour qui » (27/11/2026) : pour chaque type, les « pour qui » admis
        # ET écoutés, et les catégories d'animaux écoutées (absentes : toutes).
        beneficiaires_par_type, categories_par_type = {}, {}
        if axe != 'information':
            from .besoins_ecoute import restrictions_par_besoin
            from .classement import beneficiaires_admis

            restrictions = {} if repli else restrictions_par_besoin(crise, None if axe == 'offer' else commune_code)
            catalogue = _CATALOGUE_TYPE_PAR_AXE[axe].objects.filter(id__in=type_ids)
            if axe == 'request':
                catalogue = catalogue.select_related('parent')
            ponts = {}
            for type_id, besoin_id in pont_model.objects.filter(**{f"{champ_type_id}__in": type_ids}).values_list(champ_type_id, 'besoin_id'):
                ponts.setdefault(type_id, []).append(besoin_id)
            for t in catalogue:
                admis = beneficiaires_admis(t, 'demande' if axe == 'request' else 'offre')
                if not admis:
                    continue
                ecoutes, cats = set(), set()
                for besoin_id in ponts.get(t.id, []):
                    if repli or besoin_id not in restrictions:
                        continue
                    b, c = restrictions[besoin_id]
                    ecoutes = None if (b is None or ecoutes is None) else ecoutes | b
                    cats = None if (c is None or cats is None) else cats | c
                if repli or not ponts.get(t.id):
                    ecoutes, cats = None, None
                beneficiaires_par_type[str(t.id)] = [x for x in admis if ecoutes is None or x in ecoutes] or admis
                if cats is not None and cats:
                    categories_par_type[str(t.id)] = sorted(cats)

        return Response({
            "besoins": BesoinSerializer(besoins, many=True).data,
            "type_ids": [str(i) for i in type_ids],
            "repli": repli,
            "beneficiaires_par_type": beneficiaires_par_type,
            "categories_animaux_par_type": categories_par_type,
        })


class CompetenceViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    # AllowAny, comme InformationTypeViewSet : recherchée/créée depuis des formulaires publics
    # (propose-help-form) où le visiteur n'a pas forcément de compte — sans ça, le widget de
    # recherche de compétences échoue silencieusement (401 avalé par le catchError du
    # composant), symptôme remonté par un bêta-testeur ("le champ compétence ne fonctionne
    # pas").
    queryset = Competence.objects.all()
    serializer_class = CompetenceSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir commentaire de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer une compétence.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_search_queryset(self, queryset, query):
        # Élargit la recherche par mots-clés aux compétences reliées à un Besoin dont le nom
        # matche (ex: chercher "animaux" doit aussi remonter une compétence rattachée à un
        # besoin "Sauvetage animalier", même si "animaux" n'apparaît pas dans son propre nom).
        base = super().get_search_queryset(queryset, query)
        tokens = [t for t in query.strip().split() if t]
        via_besoin = Competence.objects.all()
        for token in tokens:
            via_besoin = via_besoin.filter(besoins__besoin__nom__icontains=token)
        return (base | via_besoin).distinct()

    def perform_create(self, serializer):
        competence = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Competence",
            objet_id=competence.id,
            commentaire=f"Création thème/compétence : {competence.nom}",
        )

    def perform_destroy(self, instance):
        # BesoinCompetence.competence et Dossier.competence sont en PROTECT : supprimer une
        # compétence encore utilisée lève ProtectedError (500 non géré) au lieu d'un message
        # exploitable.
        nb = instance.besoins.count() + instance.dossiers.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer la compétence « {instance.nom} » : "
                f"{nb} élément(s) (besoins/dossiers) l'utilisent encore."
            )
        instance.delete()

class AffectationCompetenceViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    queryset = AffectationCompetence.objects.select_related('crise', 'competence', 'equipe')
    serializer_class = AffectationCompetenceSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def _exiger_droit(self, equipe, crise):
        """Son équipe, ou une crise que sa collectivité pilote (22/12/2026)."""
        from . import role_crise
        if (administre(self.request, crise or equipe) and (equipe is None or administre(self.request, equipe))) \
                or (equipe is not None and _appartient_a_equipe(self.request, equipe)) \
                or (crise is not None and role_crise.est_gestionnaire(self.request, crise)):
            return
        raise PermissionDenied("Cette équipe et cette crise relèvent d'autres structures.")

    def perform_create(self, serializer):
        self._exiger_droit(serializer.validated_data.get('equipe'), serializer.validated_data.get('crise'))
        # Idempotent (24/10/2026) : le wizard de démarrage de crise crée une affectation par
        # compétence cochée, et peut être rejoué (retour en arrière, double clic, reprise d'une
        # crise déjà démarrée). Sans ce get_or_create, chaque passage empilait des doublons —
        # rien ne l'interdit en base, et la page Affectations devenait illisible. Une affectation
        # existante mais désactivée est réactivée : c'est l'intention de l'appelant.
        donnees = serializer.validated_data
        existante = AffectationCompetence.objects.filter(
            crise=donnees.get('crise'), competence=donnees.get('competence'), equipe=donnees.get('equipe'),
        ).first()
        if existante is not None:
            if not existante.active:
                existante.active = True
                existante.save(update_fields=['active'])
            serializer.instance = existante
            resuggerer_dossiers(existante.crise_id, existante.competence_id)
            return

        affectation = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="AFFECTATION",
            objet_type="AffectationCompetence",
            objet_id=affectation.id,
            commentaire=(
                f"Équipe {affectation.equipe.name} affectée à la compétence "
                f"{affectation.competence.nom} sur la crise {affectation.crise.name}"
            ),
        )
        resuggerer_dossiers(affectation.crise_id, affectation.competence_id)

    def perform_update(self, serializer):
        ancienne = AffectationCompetence.objects.get(pk=serializer.instance.pk)
        self._exiger_droit(ancienne.equipe, ancienne.crise)
        self._exiger_droit(serializer.validated_data.get('equipe', ancienne.equipe),
                           serializer.validated_data.get('crise', ancienne.crise))
        affectation = serializer.save()
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="AffectationCompetence",
            objet_id=affectation.id,
            commentaire=f"Modification affectation compétence : {affectation}",
        )
        # Suggestions des dossiers en attente à jour, y compris pour l'ancienne compétence/crise.
        resuggerer_dossiers(affectation.crise_id, affectation.competence_id)
        if (ancienne.crise_id, ancienne.competence_id) != (affectation.crise_id, affectation.competence_id):
            resuggerer_dossiers(ancienne.crise_id, ancienne.competence_id)

    def perform_destroy(self, instance):
        self._exiger_droit(instance.equipe, instance.crise)
        crise_id, competence_id = instance.crise_id, instance.competence_id
        audit_log(
            request=self.request,
            action_code="SUPPRESSION",
            objet_type="AffectationCompetence",
            objet_id=instance.id,
            commentaire=f"Suppression affectation compétence : {instance}",
        )
        instance.delete()
        resuggerer_dossiers(crise_id, competence_id)

def _notify_dossier_closure(dossier, request):
    """Prévient la personne à l'origine du dossier (demandeur ou signalant) que son dossier
    vient d'être résolu ou clôturé — jusqu'ici la seule notification qu'elle recevait était la
    prise en charge initiale (_assign_request_to_team/_assign_information_to_team), plus rien
    ensuite : elle n'apprenait jamais que sa situation avait été traitée. Silencieux si le
    dossier n'a pas d'origine identifiable (créé manuellement, sans demande/signalement) ou pas
    d'email exploitable."""
    if dossier.demande is not None:
        destinataire = dossier.demande.email_request
        prenom = dossier.demande.first_name_request
        nature = "demande"
        titre = dossier.demande.title
    elif dossier.information is not None:
        destinataire = dossier.information.email_information
        prenom = dossier.information.first_name_information
        nature = "signalement"
        titre = dossier.information.title
    else:
        return

    if not destinataire:
        return

    verbe = "résolue" if dossier.statut == Dossier.Statut.RESOLU else "clôturée"
    # Institution qui traite CE dossier (via l'équipe assignée, voir Team.institution) -- None
    # si pas encore d'équipe assignée, auquel cas send_branded_mail_env_aware retombe sur le
    # branding Assista-Crise par défaut (voir core/branding.py).
    institution = dossier.equipe.institution if dossier.equipe else None
    try:
        send_branded_mail_env_aware(
            request, institution,
            subject=f"Votre {nature} « {titre} » a été {verbe}",
            message=(
                f"Bonjour {prenom},\n\n"
                f"Nous vous informons que votre {nature} « {titre} » (dossier {dossier.numero}) "
                f"a été {verbe} par l'équipe {dossier.equipe.name if dossier.equipe else 'en charge'}.\n\n"
                "Merci pour votre confiance,\n"
                "{signature}"
            ),
            recipient_list=[destinataire],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email clôture dossier : {e}")


class DossierViewSet(AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.DOSSIERS   # accès limité : core/acces_limite.py
    # DossierSerializer déréférence crise/competence/equipe/mission/information/demande (FK)
    # pour chaque dossier — sans select_related, ~6 requêtes SQL par dossier rien que pour ça
    # (372 requêtes mesurées pour 76 dossiers DEMO, avant même unread_count, voir sa
    # dé-duplication ci-dessus). Le reste du coût restant (get_regulateurs) est une recherche
    # légitime par dossier (compétence/équipe), pas un N+1 à corriger.
    queryset = Dossier.objects.select_related('crise', 'competence', 'equipe', 'mission', 'information', 'demande',
                                              'besoin', 'poste_transmis_par')
    serializer_class = DossierSerializer

    def get_permissions(self):
        # La lecture reste ouverte à tout utilisateur authentifié concerné (filtrée par
        # get_queryset : participant du dossier, ou compte institutionnel). Modifier ou
        # supprimer un dossier restait jusqu'ici possible à n'importe quel participant
        # (ex: un simple demandeur) faute de restriction dédiée — désormais réservé aux
        # comptes institutionnels, comme pour les autres écritures sensibles de l'app. La
        # création directe (sans passer par TeamViewSet.creer_dossier, seul chemin qui peuple
        # DossierParticipant/DossierHistorique correctement) était jusqu'ici ouverte à
        # n'importe quel compte authentifié — resserrée pour la même raison.
        if self.action in ("create", "update", "partial_update", "destroy", "vue_mairie"):
            return [IsInstitutionalActor()]
        return super().get_permissions()

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/dossiers/<id>/rapport/ -- le rapport du dossier en PDF (core/rapports_pdf.py) :
        demande d'origine, bien et dégâts relevés, chronologie, photos en annexe. Ouvert à qui
        voit déjà le dossier (get_queryset) : la personne concernée peut le joindre à sa
        déclaration de sinistre. Construit à la demande, jamais stocké, inscrit à la main courante."""
        from . import rapports_pdf

        dossier = self.get_object()
        resume = rapports_pdf.dossier_resume(dossier, _nommer_pour(request))
        pdf = rapports_pdf.generer("dossier", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "dossier", dossier.id, pdf, crise=dossier.crise)
        audit_log(request=request, action_code="EXPORT", objet_type="Dossier", objet_id=dossier.id,
                  commentaire=f"Rapport du dossier {dossier.numero} édité ({len(resume['photos'])} photo(s) en annexe)")
        return _reponse_pdf(pdf, f"rapport-dossier-{dossier.numero}")

    @action(detail=False, methods=["get"])
    def vue_mairie(self, request):
        """Dossiers dont la demande, le signalement, ou l'équipe rattachée relève de la
        commune de l'institution de l'utilisateur appelant — même garde que les autres
        actions vue_mairie de ce fichier."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        # Les équipes de SES institutions, pas celles de toute institution domiciliée dans la
        # commune (22/12/2026) : le siège d'une association départementale y faisait entrer ses
        # dossiers de tout le département, avec le nom et le téléphone des demandeurs.
        from . import role_crise
        miennes = role_crise.institutions_de(request)
        queryset = Dossier.objects.filter(
            Q(demande__commune_code=commune_code)
            | Q(information__commune_code=commune_code)
            | Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes),
            environment=get_active_environment(request),
        ).distinct()
        return Response(self.get_serializer(queryset, many=True).data)

    def get_queryset(self):
        qs = self._queryset_visible()
        if self.action != 'list':
            return qs
        # Filtres de la page Cellule de crise (29/11/2026) : elle chargeait TOUS les dossiers de
        # la zone, plusieurs fois, pour n'en garder que ceux d'une crise en attente. Colonnes en
        # clair seulement ; le cloisonnement ci-dessus reste appliqué.
        params = self.request.query_params
        if params.get('crise'):
            qs = qs.filter(crise_id=params['crise'])
        statuts = [x for x in (params.get('statut') or '').split(',') if x in Dossier.Statut.values]
        if statuts:
            qs = qs.filter(statut__in=statuts)
        if params.get('equipe'):
            qs = qs.filter(equipe_id=params['equipe'])
        return qs

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def transmettre(self, request, pk=None):
        """Passe le dossier à un autre poste de la cellule (Soutien, Logistique, Coordination),
        avec qui et quand -- tracé à l'audit et à la main courante (29/11/2026)."""
        from .main_courante_cellule import ecrire as ecrire_main_courante
        from .models import PosteCellule
        dossier = self.get_object()
        _exiger_regulation(request, dossier)
        poste = request.data.get('poste')
        if poste not in PosteCellule.values:
            return Response({"error": "Poste inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        dossier.poste_cellule, dossier.poste_transmis_par, dossier.poste_transmis_le = poste, request.user, timezone.now()
        dossier.save(update_fields=['poste_cellule', 'poste_transmis_par', 'poste_transmis_le', 'modifie_le'])
        libelle = PosteCellule(poste).label
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier transmis au poste {libelle} de la cellule")
        institution = getattr(request.user, 'institution', None)
        if institution is not None and dossier.crise_id:
            motif = (request.data.get('motif') or '').strip()[:300]
            ecrire_main_courante(institution, dossier.crise, request.user,
                                 f"Dossier {dossier.numero} transmis au poste {libelle}" + (f" : {motif}" if motif else "") + ".",
                                 categorie="ACTION", origine=nom_affichable(request.user, request) or request.user.username,
                                 lien=dossier, environment=get_active_environment(request))
        return Response(self.get_serializer(dossier).data)

    def _dans_la_zone(self, environment):
        """Les dossiers de la zone de l'appelant : même union que vue_mairie (demande,
        signalement, équipe rattachée), à tous les niveaux de secteur."""
        from . import role_crise
        # Voir vue_mairie : les équipes de ses institutions, pas le siège dans sa zone.
        miennes = role_crise.institutions_de(self.request)

        def dossier_zone_resolver(niveau, code):
            champ = SECTEUR_CHAMP_PAR_NIVEAU[niveau]
            # Information n'a, contrairement à Request/Team.institution, que
            # commune_code (pas epci_code/departement_code/region_code dénormalisés) —
            # un filtre direct information__{champ} lève une FieldError dès que niveau
            # != "commune" (reproduit avec un compte scopé à la région : Mairie de
            # Tests, secteur_override="region" — la liste des DOSSIERS plante alors que
            # la liste des SIGNALEMENTS elle-même fonctionne, déjà protégée par
            # _information_zone_resolver). Même résolution via le référentiel Commune
            # que cette fonction, appliquée ici au sous-queryset Information joint.
            return (
                Q(**{f"demande__{champ}": code})
                | Q(information__in=Information.objects.filter(_information_zone_resolver(niveau, code)))
                | Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes)
            )
        from .requetes import sans_doublons_de
        qs = self.queryset.filter(environment=environment)
        return sans_doublons_de(qs, filter_queryset_to_viewer_zone(
            self.request, Dossier._base_manager.filter(environment=environment),
            resolver=dossier_zone_resolver,
        ))

    def get_object(self):
        """Ouvrir un dossier par son identifiant (15/12/2026) : n'importe quel compte
        institutionnel le pouvait, et l'affecter. Désormais seulement qui y a un rôle
        (core/role_crise.peut_voir_dossier)."""
        dossier = super().get_object()
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            from . import role_crise
            environment = get_active_environment(self.request)
            if not role_crise.peut_voir_dossier(
                    self.request, dossier,
                    lambda: self._dans_la_zone(environment).filter(pk=dossier.pk).exists()):
                raise PermissionDenied("Ce dossier ne relève ni de votre zone ni d'une crise où vous intervenez.")
        return dossier

    def _peut_faire_avancer(self, dossier) -> bool:
        """Statut intermédiaire, priorité, ordre (22/12/2026) : le chef ou le régulateur de l'équipe
        affectée, qui régule le dossier, ou l'institution de l'équipe. Tout compte institutionnel
        qui pouvait seulement VOIR le dossier (acteur accepté sur la commune) le faisait jusque-là."""
        from . import role_crise
        equipe, user = dossier.equipe, self.request.user
        if equipe is not None and user.id in (equipe.leader_id, equipe.regulateur_id):
            return True
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            return False
        if role_crise.peut_reguler(self.request, dossier):
            return True
        return equipe is not None and bool(
            {equipe.institution_id, equipe.institution_delegataire_id} & set(role_crise.institutions_de(self.request)))

    def _peut_cloturer(self, dossier) -> bool:
        """Le régulateur du dossier, la collectivité qui pilote la crise, ou le responsable désigné
        d'une institution dont l'implication est VALIDÉE (22/12/2026 : celui d'une déclaration en
        attente ou refusée clôturait, et un agent de la collectivité gestionnaire était refusé)."""
        from . import role_crise
        user = self.request.user
        if administre(self.request, dossier):
            return True
        if dossier.participants.filter(utilisateur=user, role=DossierParticipant.Role.REGULATION).exists():
            return True
        if dossier.crise_id is None:
            return False
        if role_crise.est_gestionnaire(self.request, dossier.crise):
            return True
        return dossier.crise.implications.filter(responsable=user, actif=True,
                                                 statut=StatutImplication.VALIDEE).exists()

    #: Ce que le PATCH ordinaire ne change jamais (22/12/2026) : chacun a son geste, qui écrit
    #: l'historique, prévient les intéressés et vérifie le droit de régulation ou de clôture.
    CHAMPS_A_GESTE = {
        "equipe": "L'équipe se change par l'affectation du dossier.",
        "statut": "Le statut se change par « definir-statut », ou par la clôture.",
        "crise": "Un dossier ne change pas de crise.",
        "demande": "Un dossier ne change pas de demande d'origine.",
        "information": "Un dossier ne change pas de signalement d'origine.",
        "competence": "La compétence se change par la requalification du dossier.",
    }

    def perform_update(self, serializer):
        dossier, donnees = serializer.instance, serializer.validated_data
        refus = {champ: message for champ, message in self.CHAMPS_A_GESTE.items()
                 if champ in donnees and donnees[champ] != getattr(dossier, champ)}
        if refus:
            raise ValidationError(refus)
        if not self._peut_faire_avancer(dossier):
            raise PermissionDenied("Ce dossier est suivi par une autre structure.")
        self._exiger_origine_accessible(donnees, dossier)
        serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier {dossier.numero} modifié ({', '.join(sorted(donnees)) or 'rien'}).")

    def perform_destroy(self, instance):
        # Effacer un dossier emporte son fil, ses commentaires et son historique : l'administrateur
        # seul, et c'est tracé (22/12/2026 : tout compte institutionnel qui le voyait le supprimait).
        if not administre(self.request, instance):
            raise PermissionDenied("Un dossier ne se supprime pas : clôturez-le.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Dossier", objet_id=instance.id,
                  crise=instance.crise, commentaire=f"Suppression du dossier {instance.numero}.")
        instance.delete()

    def _queryset_visible(self):
        # Reconstruit depuis self.queryset (pas Dossier.objects.* directement) pour conserver
        # le select_related de la classe — sinon chaque branche ci-dessous repart d'un
        # queryset "nu" et le redéréférence à chaque objet en sérialisation.
        base = self.queryset
        user = self.request.user
        environment = get_active_environment(self.request)
        if not user.is_authenticated:
            return base.none()
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            # AVANT ce correctif, cette branche renvoyait TOUS les dossiers de l'environnement
            # actif, sans aucun filtre géographique — n'importe quel acteur institutionnel
            # voyait les dossiers de n'importe quelle institution tierce. Même union que
            # vue_mairie (demande/information/équipe rattachée), généralisée à tous les
            # niveaux de secteur via filter_queryset_to_viewer_zone — mais seulement sur la
            # liste par défaut : retrieve/update/destroy/cloturer restent ouverts à tout acteur
            # institutionnel indépendamment de sa zone, pour ne pas interférer avec le contrôle
            # d'accès déjà en place (régulateur/responsable de crise = 200, institutionnel
            # non-lié = 403) — "mon institution doit être ACTEUR sur la crise", hors scope ici.
            qs = base.filter(environment=environment)
            if self.action == 'list':
                return self._dans_la_zone(environment)
            return qs
        # Un chef d'équipe de terrain (leader/régulateur d'une équipe) doit voir TOUS les
        # dossiers de cette équipe, pas seulement ceux où il est lui-même participant — sinon
        # aucune vue d'ensemble possible pour coordonner plusieurs équipes à la fois.
        from .requetes import sans_doublons
        return sans_doublons(
            base.filter(environment=environment),
            Q(participants__utilisateur=user) | Q(equipe__leader=user) | Q(equipe__regulateur=user),
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["request"] = self.request
        return context

    def _exiger_origine_accessible(self, donnees, instance=None):
        """Un dossier ne se rattache qu'à une demande, un signalement ou une habitation que
        l'appelant peut traiter, et dans la zone active (22/12/2026) : la réponse rend les
        coordonnées de la personne, que la liste des demandes, elle, cache hors de sa zone."""
        zone = get_active_environment(self.request)
        for champ in ("demande", "information", "habitation", "crise"):
            objet = donnees.get(champ)
            if objet is None or (instance is not None and getattr(instance, f"{champ}_id", None) == objet.pk):
                continue
            hors_zone = getattr(objet, "environment", zone) != zone
            if hors_zone or (champ != "crise" and not institution_agit_sur(self.request, objet)):
                raise PermissionDenied(
                    "Ce dossier ne peut pas être rattaché à un élément que votre institution ne traite pas.")

    def perform_create(self, serializer):
        self._exiger_origine_accessible(serializer.validated_data)
        dossier = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Dossier",
            objet_id=dossier.id,
            commentaire=f"Création dossier : {dossier}",
        )

    @action(
        detail=True,
        methods=["post"]
    )
    def mark_viewed(self, request, pk=None):

        dossier = self.get_object()

        participant = dossier.participants.filter(
            utilisateur=request.user
        ).first()

        if participant:

            participant.date_derniere_vue = (
                timezone.now()
            )

            participant.save()

        return Response(
            {"status": "ok"}
        )

    @action(detail=True, methods=["post"], url_path="definir-priorite")
    def definir_priorite(self, request, pk=None):
        """Réservé au chef d'équipe de terrain (leader/régulateur de l'équipe affectée) ou à un
        acteur institutionnel : contrairement à update/partial_update (réservés institutionnel),
        cette action ne touche jamais qu'à `priorite`/`ordre`, pour permettre à un chef qui
        pilote plusieurs équipes de trier/prioriser sa tournée sans lui ouvrir toute l'édition
        du dossier."""
        dossier = self.get_object()
        user = request.user

        if not self._peut_faire_avancer(dossier):
            return Response(
                {"error": "Seul le chef ou le régulateur de l'équipe affectée peut modifier la priorité/l'ordre."},
                status=status.HTTP_403_FORBIDDEN,
            )

        priorite = request.data.get("priorite")
        if priorite is not None:
            if priorite not in Dossier.Priorite.values:
                return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)
            dossier.priorite = priorite

        ordre = request.data.get("ordre")
        if ordre is not None:
            try:
                dossier.ordre = int(ordre)
            except (TypeError, ValueError):
                return Response({"error": "L'ordre doit être un nombre entier."}, status=status.HTTP_400_BAD_REQUEST)

        dossier.save(update_fields=["priorite", "ordre"])
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="marquer-important")
    def marquer_important(self, request, pk=None):
        """Signale une urgence sur ce dossier — accessible à tout participant (pas réservé aux
        institutionnels, contrairement à update/partial_update) : un bénévole terrain doit
        pouvoir alerter le régulateur lui-même, sans attendre un point de situation. get_object()
        (via get_queryset()) garantit déjà que l'appelant est participant, chef/régulateur de
        l'équipe affectée, ou institutionnel — même garde que DossierCommentaireViewSet.
        perform_create. Bascule le flag (un second appel désactive) ; notifie les régulateurs
        uniquement au passage à True, jamais à la désactivation."""
        dossier = self.get_object()
        dossier.important = not dossier.important
        dossier.date_signalement_important = timezone.now() if dossier.important else None
        dossier.save(update_fields=["important", "date_signalement_important"])

        if dossier.important:
            regulateurs = _regulateurs_pour_dossier(dossier, dossier.equipe)
            institution = dossier.equipe.institution if dossier.equipe else None
            for regulateur in regulateurs:
                Notification.objects.create(
                    utilisateur=regulateur,
                    dossier=dossier,
                    titre="Dossier marqué important",
                    message=f"Le dossier {dossier.numero} ({dossier.titre}) a été signalé important par {request.user.email}.",
                    environment=dossier.environment,
                )
                try:
                    send_branded_mail_env_aware(
                        request, institution,
                        subject=f"Urgent : dossier {dossier.numero} marqué important",
                        message=(
                            f"Bonjour,\n\n"
                            f"Le dossier {dossier.numero} ({dossier.titre}) a été signalé "
                            f"comme important par {request.user.email}.\n\n"
                            "Connectez-vous pour plus de détails.\n\n"
                            "{signature}"
                        ),
                        recipient_list=[regulateur.email],
                        fail_silently=True,
                    )
                except Exception as e:
                    print(f"Erreur envoi email dossier important : {e}")
            audit_log(
                request=request,
                action_code="MODIFICATION",
                objet_type="Dossier",
                objet_id=dossier.id,
                crise=dossier.crise,
                commentaire=f"Dossier {dossier.numero} marqué important par {request.user.email}",
            )

        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"])
    def ma_file(self, request):
        """Dossiers en attente d'affectation sur les compétences (thèmes) du régulateur
        connecté — contrairement à la liste générale (tous les dossiers pour un compte
        institutionnel), ici filtrée à ce qui concerne réellement l'utilisateur."""
        user = request.user
        if not user.is_authenticated:
            return Response([])

        # Dans la zone active, et seulement ce que régule l'institution qui l'a nommé
        # (22/12/2026) : la file servait les dossiers du thème pour tout le pays.
        zone = get_active_environment(request)
        affectations = list(AffectationRoleOperationnel.objects.filter(
            utilisateur=user, role__code="REGULATEUR", actif=True, competence__isnull=False,
            environment=zone,
        ).select_related("institution__type"))

        en_attente = Dossier.objects.filter(
            statut__in=[Dossier.Statut.EN_ATTENTE_DISTRIBUTION, Dossier.Statut.EN_ATTENTE_AFFECTATION],
            competence_id__in={a.competence_id for a in affectations}, environment=zone,
        ).select_related("crise", "demande", "information").distinct()
        queryset = [
            d for d in en_attente
            if any(a.competence_id == d.competence_id and a.institution is not None
                   and role_crise.institution_regule(a.institution, d) for a in affectations)
        ]

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    def _affecter_equipe_un_dossier(self, dossier, team, request):
        """Corps partagé par affecter_equipe (un dossier) et affecter_equipe_masse (plusieurs) :
        affecte l'équipe, fait passer le statut à AFFECTE s'il n'était qu'en attente (sert aussi
        de validation d'une affectation auto-suggérée, voir RequestViewSet/InformationViewSet
        .perform_create), historise, notifie, journalise."""
        _exiger_regulation(request, dossier, team)
        ancien_statut = dossier.statut
        dossier.equipe = team
        if dossier.statut in (
            Dossier.Statut.NOUVEAU, Dossier.Statut.EN_ATTENTE_AFFECTATION,
            Dossier.Statut.EN_ATTENTE_DISTRIBUTION,
        ):
            dossier.statut = Dossier.Statut.AFFECTE
        dossier.save(update_fields=['equipe', 'statut'])

        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user,
            evenement=f"Équipe affectée : {team.name}", environment=dossier.environment,
        )
        populate_dossier_participants_and_notify(
            dossier, equipe=team,
            notification_titre="Dossier affecté à votre équipe",
            notification_message=f"Le dossier {dossier.numero} ({dossier.titre}) a été affecté à l'équipe {team.name}.",
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Dossier",
            objet_id=dossier.id, crise=dossier.crise,
            ancien_etat=ancien_statut, nouvel_etat=dossier.statut,
            commentaire=f"Équipe affectée au dossier {dossier.numero} : {team.name}",
        )
        return dossier

    @action(detail=True, methods=["post"], url_path="affecter-equipe", permission_classes=[IsInstitutionalActor])
    def affecter_equipe(self, request, pk=None):
        """Affecte (ou réaffecte) une équipe à ce dossier directement depuis la vue régulateur.
        Jusqu'ici, seule la création via assign_team/creer_dossier peuplait correctement
        DossierParticipant et notifiait les régulateurs — un dossier déjà existant sans équipe
        (ou à réaffecter) n'avait aucun chemin dédié, seulement le PATCH générique qui ne fait
        ni l'un ni l'autre. Fait passer le statut à AFFECTE s'il n'était qu'en attente."""
        dossier = self.get_object()
        team_id = request.data.get('equipe')
        if not team_id:
            return Response({"error": "Équipe requise."}, status=status.HTTP_400_BAD_REQUEST)
        team = get_object_or_404(Team, pk=team_id)
        dossier = self._affecter_equipe_un_dossier(dossier, team, request)
        data = dict(DossierSerializer(dossier, context=self.get_serializer_context()).data)
        # `apprendre` : voir apprendre_affectation (cellule de crise).
        if request.data.get('apprendre'):
            appris = apprendre_affectation(dossier, team, request)
            data["apprentissages"] = [appris] if appris else []
        return Response(data)

    @action(detail=True, methods=["post"], url_path="requalifier", permission_classes=[IsInstitutionalActor])
    def requalifier(self, request, pk=None):
        """Requalifie la demande d'un dossier : famille, pour qui, catégorie d'animaux
        (classement « quoi + pour qui », 27/11/2026). Un besoin relevé par radio arrive souvent
        approximatif ; un dépôt ancien a reçu un pour qui déduit. Encore en attente, le dossier
        est rapproché à nouveau, du plus précis au plus général ; affecté, il garde son équipe."""
        from .classement import choisir, competences_pour_demande, normaliser

        dossier = self.get_object()
        _exiger_regulation(request, dossier)
        demande = dossier.demande
        if demande is None:
            return Response({"error": "Ce dossier ne vient pas d'une demande."}, status=status.HTTP_400_BAD_REQUEST)
        attrs = {}
        if request.data.get('request_type'):
            attrs['request_type'] = get_object_or_404(RequestType, pk=request.data['request_type'])
        if 'beneficiaire' in request.data:
            attrs['beneficiaire'] = request.data.get('beneficiaire') or None
        if 'categorie_animaux' in request.data:
            attrs['categorie_animaux'] = request.data.get('categorie_animaux') or None
        if 'nombre_animaux' in request.data:
            n = request.data.get('nombre_animaux')
            attrs['nombre_animaux'] = int(n) if str(n or '').isdigit() else None
        erreurs = normaliser(attrs, "demande", demande)
        if erreurs:
            return Response(erreurs, status=status.HTTP_400_BAD_REQUEST)
        for champ, valeur in attrs.items():
            setattr(demande, champ, valeur)
        demande.save(update_fields=list(attrs.keys()))
        champs = []
        besoin = resolve_besoin_for_request(demande)
        if besoin is not None and besoin.id != dossier.besoin_id:
            dossier.besoin = besoin
            champs.append('besoin')
        if dossier.statut in STATUTS_DOSSIER_EN_ATTENTE:
            competence, equipe = choisir(dossier.crise, competences_pour_demande(demande), demande)
            if competence is not None:
                dossier.competence, dossier.equipe = competence, equipe
                champs += ['competence', 'equipe']
        if champs:
            dossier.save(update_fields=champs)
        from .classement import COURT
        libelle = f"{demande.request_type}" + (f" · {COURT[demande.beneficiaire]}" if demande.beneficiaire in COURT else "")
        DossierHistorique.objects.create(dossier=dossier, evenement=f"Requalifié : {libelle}", environment=dossier.environment)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier {dossier.numero} requalifié : {libelle}")
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["post"], url_path="affecter-equipe-masse", permission_classes=[IsInstitutionalActor])
    def affecter_equipe_masse(self, request):
        """Réaffecte plusieurs dossiers à une même équipe en une fois (ex: transférer toute la
        file d'une équipe indisponible vers une autre) -- même effet que affecter_equipe appelé
        un par un, juste groupé pour éviter de le faire dossier par dossier depuis l'UI."""
        dossier_ids = request.data.get('dossiers') or []
        team_id = request.data.get('equipe')
        if not dossier_ids:
            return Response({"error": "Aucun dossier sélectionné."}, status=status.HTTP_400_BAD_REQUEST)
        if not team_id:
            return Response({"error": "Équipe requise."}, status=status.HTTP_400_BAD_REQUEST)
        team = get_object_or_404(Team, pk=team_id)

        dossiers = list(self.get_queryset().filter(pk__in=dossier_ids))
        for dossier in dossiers:  # tout ou rien : vérifié avant la première affectation
            _exiger_regulation(request, dossier, team)
        apprentissages = []
        for dossier in dossiers:
            self._affecter_equipe_un_dossier(dossier, team, request)
            if request.data.get('apprendre'):
                appris = apprendre_affectation(dossier, team, request)
                if appris:
                    apprentissages.append(appris)

        return Response({
            "affectes": len(dossiers),
            "dossiers": DossierSerializer(dossiers, many=True, context=self.get_serializer_context()).data,
            "apprentissages": apprentissages,
        })

    @action(detail=True, methods=["post"], url_path="definir-statut", permission_classes=[permissions.IsAuthenticated])
    def definir_statut(self, request, pk=None):
        """Change le statut du dossier directement depuis la vue régulateur — ou depuis "Mes
        interventions" pour le chef/régulateur de l'équipe affectée (même garde que
        definir_priorite/marquer_important ci-dessus : un chef d'équipe non-institutionnel doit
        pouvoir faire évoluer le statut de ses propres dossiers sans attendre un institutionnel).
        Pour les statuts intermédiaires (avant clôture) uniquement. CLOTURE/RESOLU restent
        exclusivement gérés par cloturer(), qui a sa propre garde plus stricte (régulateur du
        dossier ou responsable de la crise, pas n'importe quel institutionnel) — jamais
        dupliquée ici."""
        dossier = self.get_object()
        if not self._peut_faire_avancer(dossier):
            return Response(
                {"error": "Seul le chef ou le régulateur de l'équipe affectée peut changer le statut."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nouveau_statut = request.data.get('statut')
        statuts_autorises = (
            Dossier.Statut.NOUVEAU, Dossier.Statut.EN_ATTENTE_DISTRIBUTION,
            Dossier.Statut.EN_ATTENTE_AFFECTATION, Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS,
        )
        if nouveau_statut not in statuts_autorises:
            return Response(
                {"error": "Statut invalide pour cette action (utilisez plutôt cloturer pour clôturer/résoudre)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ancien_statut = dossier.statut
        dossier.statut = nouveau_statut
        dossier.save(update_fields=['statut'])

        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user,
            evenement=f"Statut changé : {dossier.get_statut_display()}", environment=dossier.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Dossier",
            objet_id=dossier.id, crise=dossier.crise,
            ancien_etat=ancien_statut, nouvel_etat=nouveau_statut,
            commentaire=f"Statut du dossier {dossier.numero} changé : {ancien_statut} → {nouveau_statut}",
        )
        # Angle mort relevé en audit : un changement de statut intermédiaire ne notifiait
        # personne, contrairement à marquer_important/cloturer sur le même ViewSet — même
        # motif que DossierCommentaireViewSet.perform_create (tous les participants, sauf
        # l'auteur du changement).
        for participant in dossier.participants.all():
            if participant.utilisateur_id == request.user.id:
                continue
            Notification.objects.create(
                utilisateur=participant.utilisateur,
                dossier=dossier,
                titre="Statut du dossier modifié",
                message=f"Le dossier {dossier.numero} ({dossier.titre}) est passé au statut « {dossier.get_statut_display()} ».",
                environment=dossier.environment,
            )
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def cloturer(self, request, pk=None):
        """Clôture un dossier (ou le marque résolu, via {"statut": "RESOLU"} dans le corps
        de la requête). Réservé au régulateur affecté à ce dossier précis (DossierParticipant
        role=REGULATION), au responsable désigné de l'institution impliquée sur la crise
        (ImplicationInstitution.responsable), ou à un administrateur — pas open-bar à tout
        compte institutionnel comme le PATCH générique."""
        dossier = self.get_object()
        user = request.user

        if not self._peut_cloturer(dossier):
            return Response(
                {"error": "Seul le régulateur affecté à ce dossier ou le responsable de la crise peut le clôturer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nouveau_statut = request.data.get("statut", Dossier.Statut.CLOTURE)
        if nouveau_statut not in (Dossier.Statut.CLOTURE, Dossier.Statut.RESOLU):
            return Response({"error": "Statut de clôture invalide."}, status=status.HTTP_400_BAD_REQUEST)

        ancien_statut = dossier.statut
        dossier.statut = nouveau_statut
        if nouveau_statut == Dossier.Statut.CLOTURE:
            dossier.date_cloture = timezone.now()
        else:
            dossier.date_resolution = timezone.now()
        dossier.save()

        DossierHistorique.objects.create(
            dossier=dossier, auteur=user,
            evenement=f"Dossier {dossier.get_statut_display().lower()}",
            commentaire=request.data.get("commentaire"),
            environment=dossier.environment,
        )

        audit_log(
            request=request,
            action_code="CLOTURE",
            objet_type="Dossier",
            objet_id=dossier.id,
            crise=dossier.crise,
            ancien_etat=ancien_statut,
            nouvel_etat=nouveau_statut,
            commentaire=f"Dossier {dossier.numero} {dossier.get_statut_display().lower()} par {user.email}",
        )

        _notify_dossier_closure(dossier, request)

        return Response({"status": "ok", "statut": dossier.statut})


def _dashboard_zone_filter(request):
    """(niveau, code) de la zone du viewer pour le tableau de bord — jamais bloquant : un
    administrateur ou un utilisateur sans zone résolvable (pas institutionnel, institution
    sans commune) obtient `None`, traité comme "vue nationale" par l'appelant plutôt qu'un
    tableau vide (contrairement à filter_queryset_to_viewer_zone, qui renvoie .none() faute
    de zone connue — approprié pour des listes de contenu, pas pour un dashboard accessible à
    tout utilisateur authentifié, y compris un bénévole simple sans institution)."""
    if admin_sans_filtre(request):
        return None
    zone = viewer_zone_code(request)
    if zone is None or zone[0] == "national":
        return None
    return zone


class DashboardStatsView(APIView):
    """Agrégats pour le tableau de bord admin (cartes de synthèse, courbe d'évolution 30
    jours, camembert des types de crise, éléments récents) — calculés en base par COUNT/
    GROUP BY plutôt qu'en chargeant les listes complètes de crises/offres/demandes côté
    frontend (voir dashboard.component.ts : l'ancienne implémentation faisait un getAll()
    sur les 3 endpoints, sérialisant chaque objet avec toutes ses relations et son lookup
    géo juste pour en compter la longueur)."""

    permission_classes = [permissions.IsAuthenticated]

    FILTER_DELTAS = {
        "week": relativedelta(days=7),
        "month": relativedelta(months=1),
        "quarter": relativedelta(months=3),
        "half_year": relativedelta(months=6),
        "year": relativedelta(years=1),
    }

    def _base_querysets(self, env):
        crises = Crisis.objects.filter(environment=env)
        # exclude Bénévolat : annuaire permanent de bénévoles (potentiellement des milliers de
        # fiches, sans crise rattachée) — hors-sujet pour le suivi de crise du dashboard,
        # même motif que ReportingComponent.loadAll côté frontend. Compté séparément (carte
        # "Bénévoles") plutôt qu'exclu silencieusement.
        # Les offres internes sont comptées pour qui y a droit, et seulement pour lui : un
        # compteur « 412 bénévoles » visible d'une autre institution renseignerait déjà sur
        # l'effectif d'une association, sans qu'aucune fiche n'ait fuité.
        offres = offres_visibles(
            self.request, Offer.objects.filter(environment=env),
        ).exclude(offer_type__type='Bénévolat')
        demandes = Request.objects.filter(environment=env)
        signalements = Information.objects.filter(environment=env)
        benevoles = offres_visibles(
            self.request, Offer.objects.filter(environment=env,
                                               offer_type__type='Bénévolat'),
        )
        return {
            "crises": crises, "offres": offres, "demandes": demandes,
            "signalements": signalements, "benevoles": benevoles,
        }

    def _scope_to_zone(self, querysets, zone):
        """Restreint chaque queryset à la zone (niveau, code) donnée. Offer/Request ont un code
        géo dénormalisé complet (commune_code/epci_code/departement_code/region_code, voir
        SECTEUR_CHAMP_PAR_NIVEAU) ; Information n'a que commune_code — voir
        _information_zone_resolver, qui passe par le référentiel Commune pour les niveaux
        epci/departement/region. Crisis n'a aucun code dénormalisé (zone_communes/
        zone_departements, une crise pouvant couvrir plusieurs secteurs) — approximé par
        containment sur ces listes pour les niveaux commune/departement ; best-effort pour
        epci/region (aucune correspondance directe possible sans agréger les communes
        membres), la carte "Crises" restant alors nationale pour ces deux niveaux-là."""
        niveau, code = zone
        result = dict(querysets)
        champ = SECTEUR_CHAMP_PAR_NIVEAU.get(niveau)
        if champ:
            for key in ("offres", "demandes", "benevoles"):
                result[key] = result[key].filter(**{champ: code})
        result["signalements"] = result["signalements"].filter(_information_zone_resolver(niveau, code))
        if niveau == "commune":
            result["crises"] = result["crises"].filter(zone_communes__contains=[code])
        elif niveau == "departement":
            result["crises"] = result["crises"].filter(zone_departements__contains=[code])
        return result

    def _period_counts(self, querysets, filter_start, now):
        crises_qs, offres_qs, demandes_qs = querysets["crises"], querysets["offres"], querysets["demandes"]
        signalements_qs, benevoles_qs = querysets["signalements"], querysets["benevoles"]
        if filter_start:
            crises_qs = crises_qs.filter(start_date__gte=filter_start, start_date__lte=now)
            offres_qs = offres_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            demandes_qs = demandes_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            signalements_qs = signalements_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            benevoles_qs = benevoles_qs.filter(created_at__gte=filter_start, created_at__lte=now)

        current = {
            "crises": crises_qs.count(), "offres": offres_qs.count(), "demandes": demandes_qs.count(),
            "signalements": signalements_qs.count(), "benevoles": benevoles_qs.count(),
        }

        previous = {"crises": 0, "offres": 0, "demandes": 0, "signalements": 0, "benevoles": 0}
        if filter_start:
            duree = now - filter_start
            prev_end = filter_start
            prev_start = prev_end - duree
            previous = {
                "crises": querysets["crises"].filter(start_date__gte=prev_start, start_date__lte=prev_end).count(),
                "offres": querysets["offres"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "demandes": querysets["demandes"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "signalements": querysets["signalements"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "benevoles": querysets["benevoles"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
            }
        return current, previous

    def get(self, request):
        env = get_active_environment(request)
        filter_key = request.query_params.get("filter", "all")
        now = timezone.now()

        national_qs = self._base_querysets(env)
        zone = _dashboard_zone_filter(request)
        zone_qs = self._scope_to_zone(national_qs, zone) if zone else national_qs

        crises_all, offres_all, demandes_all = zone_qs["crises"], zone_qs["offres"], zone_qs["demandes"]
        totals = {
            "crises": crises_all.count(),
            "offres": offres_all.count(),
            "demandes": demandes_all.count(),
        }
        total_items = totals["crises"] + totals["offres"] + totals["demandes"]

        delta = self.FILTER_DELTAS.get(filter_key)
        filter_start = now - delta if delta else None

        current, previous = self._period_counts(zone_qs, filter_start, now)
        national_current, national_previous = (
            self._period_counts(national_qs, filter_start, now) if zone else (current, previous)
        )

        crises_qs, offres_qs, demandes_qs = crises_all, offres_all, demandes_all
        if filter_start:
            crises_qs = crises_qs.filter(start_date__gte=filter_start, start_date__lte=now)
            offres_qs = offres_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            demandes_qs = demandes_qs.filter(created_at__gte=filter_start, created_at__lte=now)

        # Courbe d'évolution : toujours les 30 derniers jours calendaires, bornés en plus par
        # la période sélectionnée (réplique le comportement de l'ancien buildLineChart, qui
        # comptait les occurrences par jour dans le sous-ensemble déjà filtré par période).
        # En heure locale, comme TruncDate : en UTC, la journée en cours manquait à la courbe
        # entre minuit et une ou deux heures du matin (22/12/2026).
        aujourd_hui = timezone.localtime(now)
        window_start = (aujourd_hui - datetime.timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        effective_start = max(window_start, filter_start) if filter_start else window_start

        def day_counts(queryset, date_field):
            rows = (
                queryset.filter(**{f"{date_field}__gte": effective_start, f"{date_field}__lte": now})
                .annotate(day=TruncDate(date_field))
                .values("day")
                .annotate(n=Count("id"))
            )
            return {row["day"]: row["n"] for row in rows}

        crises_by_day = day_counts(crises_all, "start_date")
        offres_by_day = day_counts(offres_all, "created_at")
        demandes_by_day = day_counts(demandes_all, "created_at")

        day_points = []
        for i in range(29, -1, -1):
            d = (aujourd_hui - datetime.timedelta(days=i)).date()
            day_points.append({
                "date": d.isoformat(),
                "crises": crises_by_day.get(d, 0),
                "offres": offres_by_day.get(d, 0),
                "demandes": demandes_by_day.get(d, 0),
            })

        # Camembert des types de crise, sur la période filtrée.
        type_labels = dict(TypeCrise.choices)
        pie = [
            {"type": row["type"], "type_display": type_labels.get(row["type"], row["type"]), "count": row["n"]}
            for row in crises_qs.values("type").annotate(n=Count("id")).order_by("-n")[:6]
        ]

        # Éléments récents (8 plus récents, tous types confondus, sur la période filtrée).
        recent = (
            [
                {"id": str(c["id"]), "title": c["name"], "type": "Crise", "date": c["start_date"], "status": "NON_TRAITEE"}
                for c in crises_qs.order_by("-start_date").values("id", "name", "start_date")[:8]
            ]
            + [
                {"id": str(o["id"]), "title": o["title"], "type": "Ressource", "date": o["created_at"], "status": o["status"]}
                for o in offres_qs.order_by("-created_at").values("id", "title", "created_at", "status")[:8]
            ]
            + [
                {"id": str(r["id"]), "title": r["title"], "type": "Besoin", "date": r["created_at"], "status": r["status"]}
                for r in demandes_qs.order_by("-created_at").values("id", "title", "created_at", "status")[:8]
            ]
        )
        recent.sort(key=lambda item: item["date"], reverse=True)
        recent = recent[:8]

        return Response({
            "stats": current,
            "previous": previous,
            "totals": totals,
            "day_points": day_points,
            "pie": pie,
            "recent_items": recent,
            "total_items": total_items,
            # National toujours présent (identique à "stats"/"previous" si aucune zone n'a pu
            # être appliquée — administrateur ou utilisateur sans zone résolvable) : alimente la
            # 6ᵉ fenêtre miniature du dashboard, à côté des 5 cartes "ma zone".
            "national": {"stats": national_current, "previous": national_previous},
            "is_zone_scoped": zone is not None,
        })


def _declarer_une_crise(request, serializer):
    """Déclarer une crise, d'où que ce soit (22/12/2026) : le formulaire, ou « Activer le plan sur
    une nouvelle crise », qui créait la crise sans liste d'alerte PCS, sans annonce aux
    partenaires abonnés et sans le garde-fou du rattachement. Rend la crise."""
    # Garde-fou : un compte Autorité locale activé mais pas encore rattaché à son
    # institution (fenêtre entre activation et confirmer-institution/creer-mon-institution,
    # voir _verifier_onboarding_termine) ne doit pas pouvoir déclarer de crise — bloque
    # explicitement plutôt que de laisser la crise se créer sans checklist PCS associable
    # (c'est ce qui s'est passé avant l'ajout de ce garde, voir son docstring).
    _verifier_onboarding_termine(request.user)

    # Une mairie couvre un territoire bien plus resserré qu'une intercommunalité/préfecture
    # : 1 km de rayon par défaut pour la zone composée (zone_secteurs) plutôt que les 10 km
    # génériques, uniquement si l'appelant n'a pas déjà précisé le sien — demande
    # utilisateur du 2026-09-15. Reste un simple défaut : modifiable ensuite comme toujours
    # depuis la fiche crise (updateZoneRadius).
    save_kwargs = {'author': request.user, 'environment': get_active_environment(request)}
    if 'radius' not in serializer.validated_data:
        institution = getattr(request.user, 'institution', None)
        if institution is not None and institution.type_id and institution.type.code == 'MAIRIE':
            save_kwargs['radius'] = 1
    crise = serializer.save(**save_kwargs)
    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Crisis",
        objet_id=crise.id,
        crise=crise,
        commentaire=f"Création crise : {crise.name}",
    )

    # Déclarer une crise EST l'activation du PCS/PICS dans cet outil (pas de bouton séparé,
    # voir le plan de conception "Annuaire d'alerte PCS/PICS") -- prépare juste la checklist
    # (aucun envoi ici, voir NotificationAlertePCSViewSet.envoyer_lot pour l'envoi explicite
    # après relecture par l'utilisateur). Ne doit jamais empêcher la création de la crise.
    try:
        institution_pcs = _resolve_institution_or_400(request)
        preparer_checklist_pcs(crise, institution_pcs)
    except Exception:
        logger.exception("Échec de préparation de la checklist PCS/PICS pour la crise %s.", crise.id)
        institution_pcs = None
    # Les partenaires abonnés (SDIS, préfecture, gendarmerie…) sont prévenus de l'activation
    # (05/12/2026, core/diffusion_pcs.py) : déclarer la crise vaut activation du plan.
    if institution_pcs is not None:
        from .diffusion_pcs import annoncer
        from .models import EvenementPCS
        annoncer(crise, institution_pcs, EvenementPCS.ACTIVATION, "Activation du plan",
                 "ACTIVATION:declaration", auteur=request.user)
    return crise


class CrisisViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    # Déclarer une crise n'est pas ouvert d'office à une structure à accès limité.
    domaines_par_action = {"create": Domaine.DECLARER_CRISE, "rattacher": Domaine.DECLARER_CRISE}
    # author_nom déréférence author (FK) ; has_responsable_actif touche implications (reverse
    # FK), prefetch + vérification en Python dans get_has_responsable_actif ci-dessous plutôt
    # qu'un .filter().exists() par crise.
    queryset = Crisis.objects.select_related('author').prefetch_related(
        'implications', 'zones_ajoutees__institution', 'contributions_zone_communes')
    serializer_class = CrisisSerializer
    filterset_class = CrisisSearchFilter
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    ordering_fields = ['start_date', 'name']
    ordering = ['-start_date']
    # Opt-in (voir OptionalPageNumberPagination) : seuls les appelants passant ?page= reçoivent
    # l'enveloppe {count,next,previous,results} -- tous les autres (page d'accueil publique,
    # etc.) gardent le tableau brut d'aujourd'hui.
    pagination_class = OptionalPageNumberPagination

    def get_queryset(self):
        qs = super().get_queryset()
        # Hors zone = exclusion totale sur la LISTE par défaut uniquement (pas de résumé),
        # même patron qu'InformationViewSet — la page d'accueil publique et les autres
        # consommateurs de ce même endpoint restent inchangés (queryset non filtré pour un
        # visiteur anonyme/simple utilisateur, voir _widen_zone_for_reporting).
        # Crise déclarée par radio (03/12/2026) : cachée du public tant que la cellule ne l'a pas
        # confirmée (#ac-crises est un canal ouvert : une annonce peut être fausse).
        if not self.request.user.is_authenticated or get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            qs = qs.exclude(declaration_radio__in=[Crisis.DeclarationRadio.A_CONFIRMER, Crisis.DeclarationRadio.REJETEE,
                                                   Crisis.DeclarationRadio.FUSIONNEE])
        if self.action == 'list':
            return _widen_zone_for_reporting(self.request, qs, resolver=_crisis_zone_resolver)
        return qs

    def get_permissions(self):
        # Consultation (liste/détail) : ouverte à tous, transparence publique inchangée.
        # Création/modification : réservées aux acteurs institutionnels.
        # Suppression : réservée aux administrateurs.
        # Ce get_permissions() étant surchargé au niveau de la classe, les permission_classes
        # posées sur un @action ne s'appliquent jamais d'elles-mêmes — chaque action custom
        # doit être explicitement listée ici, sinon elle retombe sur AllowAny (cf. cloturer/
        # reouvrir, découvert en corrigeant ce bug).
        if self.action in ("create", "update", "partial_update", "fusionner_zone",
                           "ajouter_zone", "retirer_zone_ajoutee", "territoire_commune"):
            return [IsInstitutionalActor()]
        if self.action == "destroy":
            return [IsAdministrator()]
        if self.action in ("cloturer", "rapport", "proposer_fermeture", "annuler_fermeture"):
            return [IsInstitutionalActor()]
        if self.action == "reouvrir":
            return [IsAdministrator()]
        if self.action == "export":
            return [permissions.IsAuthenticated()]
        if self.action == "stocks_comparaison":
            return [permissions.IsAuthenticated()]
        if self.action in ("commune", "mes_droits"):
            return [permissions.IsAuthenticated()]
        # Une crise est publique ; savoir QUI la gère et comment le joindre, non.
        # Les crises où se proposer : aussi le bureau d'une association (16/12/2026), qui
        # mobilise les siens depuis la page Mobilisations.
        if self.action == "candidatures":
            return [IsInstitutionalActorOrBureau()]
        if self.action in ("referents", "proposer_aide"):
            return [IsInstitutionalActor()]
        # Tablette de pilotage autonome (03/12/2026, core/crises_radio.py).
        if self.action == "proximite":
            return [IsInstitutionalActor()]
        if self.action == "rattacher":
            return [IsInstitutionalActor(), DenyInDemo()]
        if self.action == "declaration_radio":
            return [IsInstitutionalActor()]
        return [AllowAny()]

    @action(detail=True, methods=["get"], url_path="mes-droits")
    def mes_droits(self, request, pk=None):
        """Ce que l'appelant peut voir et faire sur cette crise (core/role_crise.py) : l'écran du
        détail s'en sert pour n'afficher que ce qui lui revient."""
        from . import role_crise
        return Response(role_crise.pouvoirs(request, self.get_object()))

    @action(detail=True, methods=["get"], url_path="referents")
    def referents(self, request, pk=None):
        """À qui s'adresser pour cette crise, quand on veut proposer son aide.

        Rend les institutions déjà engagées — collectivités d'abord, ce sont elles qui
        acceptent — avec les coordonnées de l'ORGANISATION et le nom du responsable désigné,
        jamais ses coordonnées personnelles. Voir `core/entraide_institutions.py`.

        Réservé aux comptes institutionnels : une crise est publique, la liste de qui la gère
        et comment le joindre ne l'est pas."""
        from .entraide_institutions import referents_de_la_crise

        crise = self.get_object()
        return Response(referents_de_la_crise(crise, get_active_environment(request)))

    @action(detail=True, methods=["post"], url_path="proposer-aide")
    def proposer_aide(self, request, pk=None):
        """« Nous proposons notre aide sur cette crise. »

        Un geste, pas un formulaire d'implication : l'appelant dit sur quels besoins il peut
        intervenir et, s'il le souhaite, ce qu'il apporte. Le reste suit les règles déjà en
        place — une institution qui n'est pas une collectivité reste EN ATTENTE jusqu'à ce
        qu'un régulateur de la collectivité accepte, parce que c'est le mandat qu'exige une
        intervention sur le terrain.

        Proposer deux fois ne crée pas deux déclarations : la seconde est refusée en disant où
        en est la première. Sans cela, une institution impatiente inonderait la collectivité de
        demandes identiques le jour où elle en a le moins le temps."""
        crise = self.get_object()
        validate_crisis_open(crise)

        institution_id = request.data.get("institution")
        institution = Institution.objects.filter(pk=institution_id).first() \
            if institution_id else getattr(request.user, "institution", None)
        if institution is None:
            return Response(
                {"error": "Votre compte n'est rattaché à aucune institution : vous ne pouvez "
                          "pas proposer d'aide au nom de l'une d'elles."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not ContactInstitution.objects.filter(
                utilisateur=request.user, institution=institution, actif=True).exists() \
                and get_effective_role(request) != UserRole.ADMINISTRATOR:
            raise PermissionDenied(
                "Vous ne pouvez proposer de l'aide qu'au nom d'une institution à laquelle "
                "vous êtes rattaché."
            )

        # Étendue d'intervention d'une association (26/11/2026, core/adhesion_association.py) :
        # elle ne propose son aide qu'aux communes de son étendue.
        from . import adhesion_association
        if not adhesion_association.crise_dans_etendue(institution, crise):
            return Response({"error": adhesion_association.message_hors_etendue(institution)},
                            status=status.HTTP_400_BAD_REQUEST)

        return proposer_aide_pour(request, crise, institution, request.data,
                                  contexte=self.get_serializer_context())

    @action(detail=False, methods=["get"])
    def candidatures(self, request):
        """Toutes les crises en cours en France, vues par une institution qui peut y candidater.

        Pour le tableau de bord (17/11/2026) : une commune doit pouvoir dire, de n'importe quelle
        crise, « elle nous touche » ou « nous pouvons aider ». La liste n'est donc filtrée par
        aucune zone. Chaque ligne dit où en est déjà l'institution de l'appelant.

        Une ligne légère, sans géométrie ni géocodage réseau : le tableau de bord se rafraîchit
        toutes les trente secondes."""
        from . import adhesion_association, aides_renfort
        from .geo_lookup import commune_from_point_cached
        from .zone_scoping import _institution_regardee

        institution = _institution_regardee(request) or getattr(request.user, "institution", None)
        if not IsInstitutionalActor().has_permission(request, self):
            # Le bureau d'une association avec un compte simple : son association.
            gouvernee = Institution.objects.filter(pk__in=_institutions_gouvernees(request.user)).first()
            institution = gouvernee or institution
        crises = list(
            Crisis.objects.filter(end_date__isnull=True, environment=get_active_environment(request))
            .order_by("-start_date")
            .only("id", "name", "type", "location", "start_date", "zone_communes", "essai")
        )
        par_crise = {}
        if institution is not None:
            for crise_id, type_implication, statut in ImplicationInstitution.objects.filter(
                institution=institution, actif=True, crise__in=crises,
            ).values_list("crise_id", "type_implication", "statut"):
                par_crise.setdefault(crise_id, {})[type_implication] = statut
        commune_code = getattr(institution, "commune_code", None)
        return Response({
            # Une association ne se dit pas « touchée » : elle propose son aide (15/12/2026).
            "institution": {"id": str(institution.id), "nom": institution.nom,
                            "publique": _institution_est_publique(institution)} if institution else None,
            "aides": aides_renfort.catalogue(),
            "crises": [
                {
                    "id": str(c.id), "name": c.name, "type_display": c.get_type_display(),
                    "commune": commune_from_point_cached(c.location),
                    "start_date": c.start_date, "nb_communes": len(c.zone_communes or []),
                    "essai": c.essai,
                    "situation": {
                        "impliquee": TypeImplication.IMPLIQUE in par_crise.get(c.id, {}),
                        "acteur": par_crise.get(c.id, {}).get(TypeImplication.ACTEUR),
                        "dans_la_zone": bool(commune_code and commune_code in (c.zone_communes or [])),
                        # Dans le périmètre d'intervention d'une association (16/12/2026) : hors de
                        # lui, elle ne se mobilise qu'à titre exceptionnel, motif à l'appui.
                        "dans_perimetre": (adhesion_association.crise_dans_etendue(institution, c)
                                           if institution is not None else True),
                    },
                }
                for c in crises
            ],
        })

    @action(detail=True, methods=["get"])
    def commune(self, request, pk=None):
        """Code commune INSEE résolu par reverse-géocodage depuis `location` (voir
        geo_lookup.commune_code_from_point, résultat mis en cache en base — jamais recalculé à
        chaque lecture). Volontairement une action dédiée, pas un champ du serializer par
        défaut : Crisis n'a pas de commune_code dénormalisé (une crise peut couvrir plusieurs
        secteurs, voir _crisis_zone_resolver) et ajouter un reverse-géocodage à CHAQUE
        sérialisation aurait ralenti les listes (carte publique, page Crises) — voir
        _reverse_geocode_point. Utilisé par le wizard de démarrage de crise pour proposer par
        défaut, comme zone d'intervention d'une équipe créée à la volée, le territoire communal
        de LA CRISE elle-même (pas celui de l'institution qui la pilote, qui peut être plus
        large ou différent) — demande utilisateur du 2026-09-15."""
        crise = self.get_object()
        code = commune_code_from_point(crise.location)
        return Response({"commune_code": code})

    @action(detail=True, methods=["post"], url_path="fusionner-zone")
    def fusionner_zone(self, request, pk=None):
        """Le tracé à main levée (`zone`) via saveZone() classique REMPLACE toujours
        l'existant — cette action alternative FUSIONNE (union géométrique) un nouveau tracé
        avec la zone déjà enregistrée plutôt que de l'écraser (décision utilisateur du
        2026-09-18 : proposer explicitement le choix avant d'enregistrer, voir
        crises.component.ts:saveZone). `zone` reste un PolygonField strict (pas Multi, voir
        Crisis.zone) : si le nouveau tracé ne touche ni ne recouvre l'existant, leur union
        produirait un MultiPolygon impossible à stocker ici — refusé explicitement (400) plutôt
        que de corrompre silencieusement la donnée ou de la tronquer."""
        crise = self.get_object()
        if not self._peut_modifier(request, crise):
            raise PermissionDenied("Seule une collectivité qui pilote cette crise peut en modifier la zone.")
        wkt = request.data.get('wkt')
        if not wkt:
            return Response({'detail': "wkt requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            nouvelle_geometrie = GEOSGeometry(wkt, srid=4326)
        except Exception:
            return Response({'detail': "Tracé invalide."}, status=status.HTTP_400_BAD_REQUEST)

        fusion = nouvelle_geometrie if crise.zone is None else crise.zone.union(nouvelle_geometrie)
        if fusion.geom_type == 'MultiPolygon':
            return Response({
                'detail': "Ce tracé ne touche pas la zone existante — impossible de les "
                          "fusionner en une seule zone continue. Utilisez « remplacer » à la place.",
            }, status=status.HTTP_400_BAD_REQUEST)

        crise.zone = fusion
        crise.save(update_fields=['zone'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise, commentaire=f"Zone fusionnée avec un nouveau tracé sur la crise {crise.name}.",
        )
        return Response(self.get_serializer(crise).data)

    def _crise_ouverte_ou_400(self, crise):
        if crise.end_date is not None:
            raise ValidationError({"detail": "Cette crise est close : sa zone ne se modifie plus."})

    @action(detail=True, methods=["post"], url_path="ajouter-zone")
    def ajouter_zone(self, request, pk=None):
        """Dessine une zone EN PLUS de la zone initiale (17/11/2026).

        Le second chemin par lequel une commune entre dans une crise : au lieu d'y faire entrer
        tout son territoire, elle dessine la partie concernée. Contrairement à `fusionner_zone`,
        le tracé n'a pas à toucher l'existant, ne le modifie pas, et reste attaché à
        l'institution qui le dessine.

        Si cette institution est une commune absente de la zone, son code y est inscrit
        « partielle » : il porte les droits et l'accord du maire, sans que le contour entier de
        la commune n'entre dans la zone."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        if not self._peut_modifier(request, crise):
            raise PermissionDenied(
                "Seule une collectivité qui pilote cette crise peut y ajouter une zone."
            )
        wkt = request.data.get('wkt')
        if not wkt:
            return Response({'detail': "wkt requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            geometrie = GEOSGeometry(wkt, srid=4326)
        except Exception:
            return Response({'detail': "Tracé invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if geometrie.geom_type != 'Polygon' or geometrie.empty:
            return Response({'detail': "Un polygone est attendu."}, status=status.HTTP_400_BAD_REQUEST)
        if not geometrie.valid:
            # Un tracé qui se recoupe (« nœud papillon »). Refusé, pas réparé : la réparation
            # n'en garde qu'un morceau, sans le dire à celui qui a dessiné.
            return Response(
                {'detail': "Ce tracé se recoupe lui-même : redessinez-le sans croiser ses bords."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        institution = zones_crise.institution_contributrice(request, crise)
        environment = get_active_environment(request)
        zone = ZoneAjouteeCrise.objects.create(
            crise=crise, institution=institution, auteur=request.user, geometrie=geometrie,
            nom=str(request.data.get('nom') or '').strip()[:100], environment=environment,
        )
        if institution is not None and institution.commune_code:
            zones_crise.marquer_commune(
                crise, institution.commune_code, institution, environment, partielle=True,
            )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise,
            commentaire=(
                f"Zone « {zone.nom or 'sans nom'} » ajoutée à la crise {crise.name}"
                + (f" par {institution.nom}." if institution else ".")
            ),
        )
        return Response(self.get_serializer(self.get_object()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"zones-ajoutees/(?P<zone_id>[^/.]+)")
    def retirer_zone_ajoutee(self, request, pk=None, zone_id=None):
        """Retire une zone ajoutée : l'institution qui l'a dessinée, l'auteur de la crise ou un
        administrateur. La commune inscrite « partielle » avec elle reste dans la zone : elle
        porte des droits, et son retrait est un geste distinct (la liste des communes)."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        zone = get_object_or_404(ZoneAjouteeCrise, id=zone_id, crise=crise)
        maitre = (
            administre(request, crise)
            or crise.author_id == request.user.id
            or zone.auteur_id == request.user.id
            or (zone.institution_id and zone.institution_id in zones_crise.institutions_de(request.user))
        )
        if not maitre:
            raise PermissionDenied(
                "Seule l'institution qui a dessiné cette zone, l'auteur de la crise ou un "
                "administrateur peut la retirer."
            )
        nom = zone.nom or 'sans nom'
        zone.delete()
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise, commentaire=f"Zone ajoutée « {nom} » retirée de la crise {crise.name}.",
        )
        return Response(self.get_serializer(self.get_object()).data)

    @action(detail=True, methods=["post"], url_path="territoire-commune")
    def territoire_commune(self, request, pk=None):
        """Fait entrer une commune de la zone EN ENTIER, ou la ramène à ses zones dessinées.

        Réservé à qui peut la retirer de la zone : l'institution qui l'y a inscrite, l'auteur
        de la crise ou un administrateur. Le contour, lui, se recompose côté écran."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        code = str(request.data.get('code') or '').strip()
        if code not in (crise.zone_communes or []):
            return Response({'detail': "Cette commune n'est pas dans la zone de la crise."},
                            status=status.HTTP_400_BAD_REQUEST)
        contribution, _ = ContributionZoneCommune.objects.get_or_create(
            crise=crise, commune_code=code, defaults={'environment': get_active_environment(request)},
        )
        maitre = (
            administre(request, crise)
            or crise.author_id == request.user.id
            or contribution.institution_id in zones_crise.institutions_de(request.user)
            # Une commune inscrite sans institution (zone initiale) : à qui pilote la crise.
            or (contribution.institution_id is None and self._peut_modifier(request, crise))
        )
        if not maitre:
            raise PermissionDenied(
                "Seule l'institution qui a inscrit cette commune, l'auteur de la crise ou un "
                "administrateur peut en changer le territoire."
            )
        contribution.partielle = bool(request.data.get('partielle'))
        contribution.save(update_fields=['partielle'])
        return Response(self.get_serializer(self.get_object()).data)

    @staticmethod
    def _crise_radio_en_dict(crise, environnement):
        from .canaux_locaux import canal_crise_meshcore
        from .crises_radio import assurer_code

        d = {"id": str(crise.id), "nom": crise.name, "type": crise.type, "code_radio": assurer_code(crise),
             "declaration_radio": crise.declaration_radio,
             "lat": crise.location.y, "lon": crise.location.x, "essai": crise.essai,
             "debut": crise.start_date, "canal_meshcore": canal_crise_meshcore(crise, environnement)[0].nom}
        distance = getattr(crise, "distance", None)
        if distance is not None:
            d["distance_km"] = round(distance.km, 1)
        return d

    @action(detail=False, methods=['get'], url_path='proximite')
    def proximite(self, request):
        """Crises ouvertes à moins de `rayon_km` (50 par défaut) d'un point, les plus proches
        d'abord, avec leur code radio et leur canal ; plus les annonces entendues sur la radio
        dont le code est inconnu (crise créée hors ligne par une tablette)."""
        from django.contrib.gis.geos import Point
        from django.contrib.gis.measure import D

        from .crises_radio import annonces_entendues

        try:
            lat, lon = float(request.query_params["lat"]), float(request.query_params["lon"])
            rayon = min(500.0, max(1.0, float(request.query_params.get("rayon_km", 50))))
        except (KeyError, TypeError, ValueError):
            return Response({"detail": "lat et lon requis."}, status=status.HTTP_400_BAD_REQUEST)
        environnement = get_active_environment(request)
        origine = Point(lon, lat, srid=4326)
        from django.contrib.gis.db.models.functions import Distance

        crises = Crisis.objects.filter(end_date__isnull=True, environment=environnement,
                                       location__distance_lte=(origine, D(km=rayon))) \
            .annotate(distance=Distance("location", origine)).order_by("distance")
        sortie = [self._crise_radio_en_dict(c, environnement) for c in crises]
        connus = {d["code_radio"] for d in sortie}
        entendues = [a for a in annonces_entendues(environnement) if a["code"] not in connus]
        return Response({"crises": sortie, "annonces_inconnues": entendues})

    @action(detail=True, methods=['post'], url_path='declaration-radio')
    def declaration_radio(self, request, pk=None):
        """La cellule tranche une crise déclarée par radio (03/12/2026) : `decision` = CONFIRMER,
        FUSIONNER (avec `cible`, id d'une crise ouverte) ou REJETER. Réservé aux structures
        alertées (commune, intercommunalité, département de la déclaration) et aux
        administrateurs."""
        from .crises_radio import commune_proche, decider, institutions_alertees

        crise = self.get_object()
        if not administre(request, crise):
            commune = commune_proche(crise.location.y, crise.location.x)
            alertees = {i.pk for i in institutions_alertees(commune)}
            miennes = set(ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                          .values_list("institution_id", flat=True))
            if getattr(request.user, "institution_id", None):
                miennes.add(request.user.institution_id)
            if not (alertees & miennes):
                raise PermissionDenied("Seules les structures du territoire de la déclaration peuvent la trancher.")
        decision = str(request.data.get("decision") or "").upper()
        cible = None
        if decision == "FUSIONNER":
            cible = Crisis.objects.filter(pk=request.data.get("cible"), end_date__isnull=True,
                                          environment=crise.environment).first()
        try:
            resultat = decider(crise, decision, request.user, cible=cible)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Déclaration radio {crise.code_radio} : {decision}")
        return Response({"crise": str(resultat.id), "declaration_radio": crise.declaration_radio})

    @action(detail=False, methods=['post'], url_path='rattacher')
    def rattacher(self, request):
        """Au retour du réseau, une tablette rattache la crise qu'elle a créée ou rejointe hors
        ligne. Corps : `cle_client` (identifiant local, rend la remontée idempotente),
        `code_radio`, et soit `fusionner_avec` (id d'une crise existante : la crise locale s'y
        fond), soit `nom`, `type`, `lat`, `lon` pour la créer par le circuit habituel
        (perform_create : contrôle d'inscription, journal, checklist PCS)."""
        import json as _json

        environnement = get_active_environment(request)
        cle_client = str(request.data.get("cle_client") or "").strip()[:64]
        if not cle_client:
            return Response({"detail": "cle_client requis."}, status=status.HTTP_400_BAD_REQUEST)
        deja = Crisis.objects.filter(cle_client=cle_client).first()
        if deja is not None:
            return Response(self._crise_radio_en_dict(deja, environnement))
        cible = request.data.get("fusionner_avec")
        if cible:
            crise = Crisis.objects.filter(pk=cible, end_date__isnull=True, environment=environnement).first()
            if crise is None:
                return Response({"detail": "Crise introuvable ou close."}, status=status.HTTP_404_NOT_FOUND)
            return Response(self._crise_radio_en_dict(crise, environnement))
        code = str(request.data.get("code_radio") or "").upper()
        if code:
            connue = Crisis.objects.filter(code_radio=code, environment=environnement).first()
            if connue is not None and connue.fusionnee_dans_id:
                connue = connue.fusionnee_dans
            if connue is not None and connue.declaration_radio == Crisis.DeclarationRadio.A_CONFIRMER:
                # Entendue par une passerelle, puis rattachée par la tablette qui l'a déclarée :
                # un compte institutionnel s'en porte garant, la déclaration est confirmée.
                Crisis.objects.filter(pk=connue.pk).update(
                    declaration_radio=Crisis.DeclarationRadio.CONFIRMEE, validator=request.user,
                    cle_client=connue.cle_client or (cle_client if not Crisis.objects.filter(cle_client=cle_client).exists() else None))
                connue.refresh_from_db()
            if connue is not None:
                return Response(self._crise_radio_en_dict(connue, environnement))
        try:
            lat, lon = float(request.data["lat"]), float(request.data["lon"])
        except (KeyError, TypeError, ValueError):
            return Response({"detail": "lat et lon requis pour créer la crise."}, status=status.HTTP_400_BAD_REQUEST)
        serializer = self.get_serializer(data={
            "name": str(request.data.get("nom") or "Crise")[:100], "type": request.data.get("type") or "AUTRE",
            "location": _json.dumps({"type": "Point", "coordinates": [lon, lat]}),
        })
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            self.perform_create(serializer)
            crise = serializer.instance
            maj = {"cle_client": cle_client}
            if code and re.fullmatch(r"C-[0-9A-Z]{4}", code) and not Crisis.objects.filter(code_radio=code).exists():
                maj["code_radio"] = code
            Crisis.objects.filter(pk=crise.pk).update(**maj)
            crise.refresh_from_db()
        return Response(self._crise_radio_en_dict(crise, environnement), status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        _declarer_une_crise(self.request, serializer)

    def perform_destroy(self, instance):
        # Une crise qui a servi se clôture, elle ne se supprime pas (23/12/2026) : DELETE
        # emportait dossiers, habitations, main courante et rapports. Reste la crise ouverte
        # par erreur, encore vide, et pour l'administrateur réel seulement.
        if not est_administrateur_reel(self.request):
            raise PermissionDenied("La suppression d'une crise est réservée à l'administrateur de la plateforme.")
        reste = _ce_qui_partirait_avec(instance)
        if reste:
            raise ValidationError(
                f"Impossible de supprimer la crise « {instance.name} » : {_dire_ce_qui_reste(reste)} "
                "y sont rattachés. Clôturez-la plutôt.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Crisis", objet_id=instance.id,
                  commentaire=f"Suppression de la crise « {instance.name} »")
        instance.delete()

    def perform_update(self, serializer):
        """Décision utilisateur du 2026-09-18 : un utilisateur d'une collectivité ne peut pas
        effacer, dans `zone_communes`, la contribution d'une AUTRE collectivité — seule
        l'institution qui a fait entrer une commune dans la zone (voir
        ContributionZoneCommune/_etendre_zone_crise_pour_implication) peut ensuite la retirer,
        sauf un administrateur global. Une commune jamais tracée (ajoutée sans institution
        précise, ex. un admin élargissant la zone de réponse) reste librement retirable —
        aucune protection à réinventer pour ce cas, il n'y a juste personne à protéger."""
        crise = serializer.instance
        if not self._peut_modifier(self.request, crise):
            raise PermissionDenied(
                "Seules les institutions impliquées sur cette crise (ou son auteur) peuvent la modifier.")
        anciens_codes = set(crise.zone_communes)
        nouveaux_codes = serializer.validated_data.get('zone_communes')

        if nouveaux_codes is not None and not administre(self.request, crise):
            codes_retires = anciens_codes - set(nouveaux_codes)
            if codes_retires:
                contributions_protegees = ContributionZoneCommune.objects.filter(
                    crise=crise, commune_code__in=codes_retires, institution__isnull=False,
                ).exclude(
                    institution__in=ContactInstitution.objects.filter(
                        utilisateur=self.request.user, actif=True,
                    ).values_list('institution_id', flat=True)
                ).select_related('institution')
                if contributions_protegees.exists():
                    noms = ", ".join(sorted({c.institution.nom for c in contributions_protegees}))
                    raise PermissionDenied(
                        f"Vous ne pouvez pas retirer de la zone la contribution d'une autre "
                        f"collectivité ({noms}) — seule cette collectivité ou un administrateur "
                        f"peut le faire."
                    )

        crise = serializer.save()

        if nouveaux_codes is not None:
            institution_appelant_id = ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True,
            ).values_list('institution_id', flat=True).first()
            codes_ajoutes = set(nouveaux_codes) - anciens_codes
            for code in codes_ajoutes:
                institution_proprietaire = None
                if institution_appelant_id:
                    institution = Institution.objects.filter(pk=institution_appelant_id).first()
                    if institution and institution.commune_code == code:
                        institution_proprietaire = institution
                ContributionZoneCommune.objects.get_or_create(
                    crise=crise, commune_code=code,
                    defaults={'institution': institution_proprietaire, 'environment': crise.environment},
                )
            codes_retires_effectifs = anciens_codes - set(nouveaux_codes)
            if codes_retires_effectifs:
                ContributionZoneCommune.objects.filter(crise=crise, commune_code__in=codes_retires_effectifs).delete()

        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            commentaire=f"Modification crise : {crise.name}",
        )

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        crise = self.get_object()
        if not crise.photo or not user_can_view_photo(
            request, crise, teams_field='assigned_teams', dossiers_field='dossiers'
        ):
            return Response(status=403)
        return FileResponse(open(crise.photo.path, "rb"))

    def _peut_modifier(self, request, crise) -> bool:
        """Qui peut modifier une crise (21/11/2026) : n'importe quel acteur institutionnel le
        pouvait, y compris une institution étrangère à la crise. Désormais l'administrateur,
        l'auteur, le responsable d'une implication, ou un membre d'une institution impliquée
        (acteur ou concernée) dont l'implication est validée."""
        # 15/12/2026 : le responsable d'une déclaration en attente (ou refusée) et une
        # association validée n'ont plus ce droit. Seule la collectivité qui pilote
        # (core/role_crise.py).
        from . import role_crise
        return role_crise.est_gestionnaire(request, crise)

    def _peut_cloturer(self, request, crise) -> bool:
        from . import role_crise
        return role_crise.est_gestionnaire(request, crise)

    @action(detail=True, methods=["post"], url_path="proposer-fermeture")
    def proposer_fermeture(self, request, pk=None):
        """POST /api/crises/<id>/proposer-fermeture/ -- propose la clôture : la crise sera close
        sept jours plus tard (core/cloture_crise.py). Les personnes qui ont bénéficié d'un
        dossier ou y ont participé reçoivent un lien personnel pour se faire envoyer leur
        rapport. Mêmes droits que la clôture ; jamais pour une crise d'essai."""
        from . import cloture_crise
        from .perimetre_admin import institution_regardee

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            return Response({"error": "Seule une collectivité qui pilote cette crise peut en proposer la clôture."},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            bilan = cloture_crise.proposer(crise, request, institution=institution_regardee(request))
        except cloture_crise.ClotureImpossible as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Clôture de la crise {crise.name} proposée pour le "
                              f"{timezone.localtime(crise.fermeture_prevue_le):%d/%m/%Y} : {bilan['personnes_prevenues']} personne(s) "
                              f"prévenue(s), {bilan['courriels_en_echec']} courriel(s) en échec")
        _notifier_institutions_impliquees_crise(
            request, crise, f"Clôture proposée : {crise.name}",
            f"La clôture de la crise « {crise.name} » est proposée : elle sera close le "
            f"{timezone.localtime(crise.fermeture_prevue_le):%d/%m/%Y}. Éditez vos rapports d'ici là.")
        return Response({"fermeture_proposee_le": crise.fermeture_proposee_le, **bilan})

    @action(detail=True, methods=["post"], url_path="annuler-fermeture")
    def annuler_fermeture(self, request, pk=None):
        """POST /api/crises/<id>/annuler-fermeture/ -- retire la proposition : la crise continue."""
        from . import cloture_crise

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            return Response({"error": "Seule une collectivité qui pilote cette crise peut annuler sa clôture."},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            cloture_crise.annuler(crise)
        except cloture_crise.ClotureImpossible as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Proposition de clôture de la crise {crise.name} annulée")
        return Response({"status": "ok"})

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/crises/<id>/rapport/ -- le rapport de la crise POUR la collectivité de
        l'appelant (ou celle que regarde l'administrateur) : chiffres, dégâts relevés, moyens
        engagés, alertes, journal de bord ; missions, dossiers et photos en annexe. Réservé aux
        acteurs institutionnels -- la consultation publique d'une crise n'y donne pas droit. À
        éditer à la clôture : trente jours après, les demandes des habitants sont effacées."""
        from . import rapports_pdf
        from .perimetre_admin import institution_regardee

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            raise PermissionDenied("Le rapport de crise est réservé aux collectivités qui la pilotent.")
        institution = institution_regardee(request)
        if institution is None:
            raise PermissionDenied("Aucune collectivité n'est rattachée à votre compte : il n'y a pas de rapport à éditer.")
        resume = rapports_pdf.crise_resume(crise, institution, get_active_environment(request), _nommer_pour(request))
        pdf = rapports_pdf.generer("crise", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "crise", crise.id, pdf, crise=crise, institution=institution)
        audit_log(request=request, action_code="EXPORT", objet_type="Crisis", objet_id=crise.id,
                  commentaire=f"Rapport de la crise « {crise.name} » édité pour {institution.nom}")
        return _reponse_pdf(pdf, f"rapport-crise-{institution.commune_code or 'collectivite'}")

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def cloturer(self, request, pk=None):
        """Clôture une crise : bloque toute nouvelle implication/point/délégation dessus
        (cf. validate_crisis_open) sans toucher aux dossiers déjà en cours. Réservé au
        responsable actif d'une institution impliquée sur cette crise, ou à un administrateur."""
        crise = self.get_object()
        user = request.user

        if not self._peut_cloturer(request, crise):
            return Response(
                {"error": "Seule une collectivité qui pilote cette crise peut la clôturer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if crise.end_date is not None:
            return Response({"error": "Cette crise est déjà clôturée."}, status=status.HTTP_400_BAD_REQUEST)

        from . import cloture_crise
        bilan = cloture_crise.cloturer(crise)

        audit_log(
            request=request,
            action_code="CLOTURE",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            ancien_etat="OUVERTE",
            nouvel_etat="CLOTUREE",
            commentaire=f"Crise {crise.name} clôturée par {user.email}"
                        + (f" ; {bilan['rapports_effaces']} rapport(s) gardé(s) effacé(s)" if bilan["rapports_effaces"] else ""),
        )
        # La purge des offres/demandes/signalements déjà désactivés et l'effacement des rapports
        # gardés sont dans cloture_crise.cloturer : la même clôture, qu'on la décide sur l'instant
        # ou qu'elle arrive à l'échéance d'une proposition.

        _notifier_institutions_impliquees_crise(
            request, crise, f"Crise clôturée : {crise.name}",
            f"La crise « {crise.name} » a été clôturée par {user.email}.",
        )
        # Les partenaires déjà prévenus d'une activation sur cette crise apprennent sa fin
        # (05/12/2026, core/diffusion_pcs.py).
        from .diffusion_pcs import annoncer
        from .models import EnvoiActivationPCS, EvenementPCS, Institution as _Institution
        communes = EnvoiActivationPCS.objects.filter(crise=crise).values_list("commune_id", flat=True).distinct()
        for commune in _Institution.objects.filter(pk__in=list(communes)).select_related("type"):
            annoncer(crise, commune, EvenementPCS.SUIVI, "Fin de crise", "SUIVI:fin", auteur=user)

        return Response({"status": "ok", "end_date": crise.end_date})

    @action(detail=True, methods=["post"], permission_classes=[IsAdministrator])
    def reouvrir(self, request, pk=None):
        """Réouvre une crise clôturée par erreur — réservé aux administrateurs."""
        crise = self.get_object()

        if crise.end_date is None:
            return Response({"error": "Cette crise est déjà ouverte."}, status=status.HTTP_400_BAD_REQUEST)

        crise.end_date = None
        crise.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            ancien_etat="CLOTUREE",
            nouvel_etat="OUVERTE",
            commentaire=f"Crise {crise.name} réouverte par {request.user.email}",
        )
        _notifier_institutions_impliquees_crise(
            request, crise, f"Crise réouverte : {crise.name}",
            f"La crise « {crise.name} » a été réouverte par {request.user.email}.",
        )

        return Response({"status": "ok"})

    @action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        """Export de la main courante complète de la crise (zip multi-CSV). Réservé au
        responsable actif d'une institution impliquée ou à un administrateur — plus strict
        que IsInstitutionalActor : un acteur institutionnel quelconque n'a pas forcément
        vocation à voir les données de TOUTES les institutions de la crise."""
        crise = self.get_object()
        user = request.user

        if not self._peut_cloturer(request, crise):
            return Response(
                {"error": "Seule une collectivité qui pilote cette crise peut exporter sa main courante."},
                status=status.HTTP_403_FORBIDDEN,
            )

        zip_buffer = build_crisis_export_zip(crise)

        audit_log(
            request=request,
            action_code="EXPORT",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            # La crise et ses dossiers (le zip contient leur historique et leurs commentaires) :
            # retrouvables par « qui a vu cette fiche » au même titre qu'une consultation.
            exposition=AuditLog.Exposition.EXPORT,
            objets_ids=[crise.id, *crise.dossiers.values_list('id', flat=True)],
            commentaire=f"Export de la main courante de la crise {crise.name} par {user.email}",
        )

        response = FileResponse(zip_buffer, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="crise-{crise.id}-main-courante.zip"'
        return response

    @action(detail=True, methods=["get"], url_path="stocks-comparaison")
    def stocks_comparaison(self, request, pk=None):
        """Niveau de stock de chaque item du catalogue matériel, pour chaque point de la crise
        — de quoi construire directement un tableau comparatif côté frontend (lignes = items,
        colonnes = points) pour organiser une navette entre deux centres."""
        crise = self.get_object()
        from . import role_crise
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Les stocks des points sont réservés aux acteurs acceptés sur cette crise.")
        points = list(crise.points_operationnels.select_related("type").order_by("nom"))
        materiels = MaterielPoint.objects.filter(point__in=points).select_related("item", "point")
        # Ce que le journal de stock dit de chaque point (core/stocks_points.py) : la quantité
        # réelle, là où des mouvements existent ; ailleurs la quantité posée à la main, comme avant.
        from . import stocks_points
        au_journal = {p.id: stocks_points.quantites(p) for p in points}

        niveaux = {}
        for m in materiels:
            suivie = au_journal.get(m.point_id, {}).get(m.item_id)
            niveaux.setdefault(str(m.item_id), {})[str(m.point_id)] = {
                "materiel_point_id": str(m.id),
                "niveau_stock": m.niveau_stock,
                "niveau_stock_libelle": m.get_niveau_stock_display(),
                "quantite": max(int(suivie), 0) if suivie is not None else m.quantite,
                "suivi_par_mouvements": suivie is not None,
                "unite": m.unite,
            }

        items = []
        for item in MaterielCatalogue.objects.all().order_by("nom"):
            par_point = niveaux.get(str(item.id), {})
            items.append({
                "item": str(item.id),
                "item_nom": item.nom,
                "niveaux": {
                    str(p.id): par_point.get(str(p.id), {
                        "materiel_point_id": None,
                        "niveau_stock": NiveauStock.NUL,
                        "niveau_stock_libelle": NiveauStock.NUL.label,
                        "quantite": None,
                        "unite": None,
                    })
                    for p in points
                },
            })

        return Response({
            "points": [
                {
                    "id": str(p.id), "nom": p.nom, "type_libelle": p.type.libelle if p.type else None,
                    "responsables_contacts": PointOperationnelSerializer(p, context={'request': request}).get_responsables_contacts(p),
                }
                for p in points
            ],
            "items": items,
        })


class RequestViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.DEMANDES   # accès limité : core/acces_limite.py
    # RequestSerializer déréférence author/crisis pour chaque demande — même optimisation que
    # OfferViewSet.queryset (221 requêtes mesurées pour 220 demandes DEMO sans select_related).
    queryset = Request.objects.select_related('author', 'crisis')
    serializer_class = RequestSerializer
    permission_classes = [AllowAny]
    filterset_class = RequestSearchFilter
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    # distance_from_crisis : annotation inconditionnelle (annotate_distance_from_crisis),
    # toujours présente, donc triable sans risque -- contrairement à distance_ma_zone
    # (_apply_rayon_km), annotée seulement en mode rayon, volontairement absente d'ici.
    ordering_fields = ['created_at', 'status', 'commune_code', 'distance_from_crisis']  # titre chiffré : pas de tri SQL
    ordering = ['-created_at']
    pagination_class = OptionalPageNumberPagination

    def get_permissions(self):
        # get_permissions() étant surchargé, chaque @action avec son propre permission_classes
        # doit être explicitement listée ici, sinon elle retombe sur AllowAny (gotcha connue de
        # ce fichier). update/partial_update/destroy n'avaient justement AUCUNE restriction
        # avant ce correctif : n'importe qui, même anonyme, pouvait modifier/supprimer la
        # demande de n'importe qui d'autre — voir IsOwnerOrInstitutional.
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOwnerOrInstitutional()]
        if self.action in ('assign_team', 'bulk_assign_mission', 'vue_mairie', 'vue_secteur', 'transformer', 'reactiver'):
            return [IsInstitutionalActor()]
        return [AllowAny()]

    def get_queryset(self):
        qs = annotate_distance_from_crisis(
            super().get_queryset().select_related('crisis', 'author')
        )
        # L'action reactiver doit pouvoir retrouver une demande désactivée pour la réactiver —
        # déjà réservée à IsInstitutionalActor, pas besoin de repasser par ?actif=all ici.
        if self.action == 'reactiver':
            return qs
        qs = _filter_actif(self.request, qs)
        if self.action == 'list':
            # Opt-in (?scope=zone) : voir _widen_zone_for_reporting — n'affecte que
            # ReportingComponent, pas les autres consommateurs de cette même liste.
            qs = _widen_zone_for_reporting(self.request, qs)
            # est_affectee en une sous-requête pour toute la liste, au lieu d'une requête par
            # demande (483 sur la page Équipes en démo, mesuré le 20/10/2026) -- voir
            # RequestSerializer.get_est_affectee, qui n'utilise que nb_equipes_affectees > 0.
            qs = qs.annotate(nb_equipes_affectees=Exists(
                Team.assigned_requests.through.objects.filter(request_id=OuterRef('pk'))
            ))
        return qs

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reactiver(self, request, pk=None):
        """Réactive une demande désactivée (voir perform_destroy) — reste dans l'historique
        jusqu'à la clôture de la crise rattachée, purge automatique uniquement des demandes
        toujours désactivées à ce moment-là."""
        demande = self.get_object()
        if not institution_agit_sur(request, demande):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        demande.actif = True
        demande.save(update_fields=['actif'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="Request",
            objet_id=demande.id,
            crise=demande.crisis,
            commentaire=f"Réactivation demande : {demande.title}",
        )
        return Response(RequestSerializer(demande, context={'request': request}).data)

    def perform_destroy(self, instance):
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="Request",
            objet_id=instance.id,
            crise=instance.crisis,
            commentaire=f"Désactivation demande : {instance.title}",
        )

    @action(detail=True, methods=['post'])
    def transformer(self, request, pk=None):
        """Recrée cette demande sous forme d'offre ou de signalement (voir
        _transformer_soumission) — réservé aux demandes pas encore affectées."""
        demande = self.get_object()
        if not institution_agit_sur(request, demande):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        cible = request.data.get('cible')
        if cible not in ('OFFER', 'INFORMATION'):
            return Response({'error': "cible doit être 'OFFER' ou 'INFORMATION'."}, status=status.HTTP_400_BAD_REQUEST)
        if _transform_deja_affecte('REQUEST', demande):
            return Response(
                {'error': "Cette demande est déjà affectée à une équipe ou un dossier : impossible de la transformer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        nouvel_objet = _transformer_soumission(demande, 'REQUEST', cible, request)
        serializer_class = OfferSerializer if cible == 'OFFER' else InformationSerializer
        return Response(serializer_class(nouvel_objet, context={'request': request}).data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        # Générer un token de suppression unique
        deletion_token = secrets.token_urlsafe(32)
        # Distinct de deletion_token (portées différentes : celui-ci ne permet que de modifier
        # la demande, jamais de la désactiver) — même patron que Offer.reponse_token.
        edition_token = secrets.token_urlsafe(32)

        # Définir l'auteur si authentifié, sinon None
        author = self.request.user if self.request.user.is_authenticated else None
        demande = serializer.save(
            author=author, deletion_token=deletion_token, edition_token=edition_token,
            environment=get_active_environment(self.request),
        )
        # Saisie par le standard pour quelqu'un qui téléphone : la trace de l'appel y renvoie.
        from .standard_crise import rattacher_saisie
        rattacher_saisie(self.request, demande)


        # Résout commune_code/epci_code/departement_code/region_code une seule fois ici plutôt
        # qu'à chaque consultation (même correctif que OfferViewSet.perform_create) : sans
        # commune_code, RequestSerializer.get_commune retombe sur commune_from_point à CHAQUE
        # lecture — mesuré en direct sur la carte DEMO, 9.3s pour seulement 112 demandes
        # (commune_code jamais renseigné jusqu'ici, aucune vue ne le posait à la création).
        # Les trois autres champs alimentent vue_secteur (EPCI/département/région).
        if demande.location and not demande.commune_code:
            commune_code = commune_code_from_point(demande.location)
            if commune_code:
                secteur = commune_secteur_codes(commune_code)
                demande.commune_code = commune_code
                demande.epci_code = secteur["epci_code"]
                demande.departement_code = secteur["departement_code"]
                demande.region_code = secteur["region_code"]
                demande.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Request",
            objet_id=demande.id,
            crise=demande.crisis,
            commentaire=(
                f"Création demande : "
                f"{demande.title}"
            )
        )

        try:

            # Le statut reste EN_ATTENTE_AFFECTATION dès qu'une compétence est résolue --
            # qu'une équipe ait été trouvée automatiquement ou non : l'affectation automatique
            # ne doit JAMAIS se confirmer silencieusement (AFFECTE), une validation humaine
            # reste requise (décision utilisateur du 26/09) -- voir DossierViewSet
            # .affecter_equipe, qui sert aussi de validation quand elle est appelée avec la
            # même équipe. EN_ATTENTE_DISTRIBUTION reste un signal distinct ("personne ne
            # surveille cette compétence actuellement"), inchangé.
            statut = Dossier.Statut.EN_ATTENTE_AFFECTATION

            # Du plus précis au plus général (classement « quoi + pour qui », 27/11/2026) :
            # une équipe « Évacuation d'équidés » reçoit les chevaux, sans elle l'équipe
            # « Évacuation d'animaux », puis celle de transport.
            from .classement import choisir, competences_pour_demande
            competence, equipe = choisir(demande.crisis, competences_pour_demande(demande), demande)

            if competence:

                regulateurs_disponibles = (
                    AffectationRoleOperationnel.objects
                    .filter(
                        competence=competence,
                        role__code="REGULATEUR",
                        actif=True,
                        disponibilites__disponible=True,
                        disponibilites__date_fin__isnull=True
                    )
                    .distinct()
                )

                if not regulateurs_disponibles.exists():
                    statut = Dossier.Statut.EN_ATTENTE_DISTRIBUTION

            if competence:

                dossier = Dossier.objects.create(
                    numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
                    crise=demande.crisis,
                    competence=competence,
                    besoin=resolve_besoin_for_request(demande),
                    equipe=equipe,
                    demande=demande,
                    titre=demande.title,
                    description=f"Demande créée automatiquement : {demande.title}",
                    statut=statut,
                    environment=demande.environment,
                )

                demandeur, _ = resolve_or_invite_demandeur(demande, request=self.request)
                # Notifie aussi les régulateurs actifs sur cette compétence : sans ça, un
                # dossier créé automatiquement n'était visible qu'en parcourant la liste
                # complète des dossiers — contrairement au chemin manuel (assign_team) qui
                # notifie déjà. Ils le retrouvent aussi via /dossiers/ma_file/.
                populate_dossier_participants_and_notify(dossier, demandeur=demandeur, equipe=equipe)

                audit_log(
                    request=self.request,
                    action_code="CREATION",
                    objet_type="Dossier",
                    objet_id=dossier.id,
                    crise=dossier.crise,
                    commentaire=f"Dossier {dossier.numero} créé automatiquement pour la demande : {demande.title}",
                )

            else:

                # Dossier.crise est obligatoire (NOT NULL) : sans crise associée à la
                # demande, il n'y a de toute façon aucun contexte auquel rattacher un
                # dossier de suivi automatique — le créer plantait silencieusement
                # (IntegrityError avalée par le except englobant) pour toute demande
                # anonyme sans crise dont le type n'a pas de compétence mappée.
                if demande.crisis:

                    dossier = Dossier.objects.create(
                        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
                        crise=demande.crisis,
                        competence=None,
                        besoin=resolve_besoin_for_request(demande),
                        equipe=None,
                        demande=demande,
                        titre=demande.title,
                        description=(
                            f"Demande créée automatiquement : "
                            f"{demande.title}"
                        ),
                        statut=Dossier.Statut.EN_ATTENTE_AFFECTATION,
                        environment=demande.environment,
                    )

                    demandeur, _ = resolve_or_invite_demandeur(demande, request=self.request)
                    # Sans compétence ni équipe identifiée, seul le demandeur peut être
                    # rattaché ici (aucun régulateur à notifier) — mais c'est déjà mieux que
                    # zéro participant : sans ça ce dossier restait invisible au demandeur
                    # (le suivi passe par DossierParticipant, pas seulement par institution).
                    populate_dossier_participants_and_notify(dossier, demandeur=demandeur)

                    DossierHistorique.objects.create(
                        dossier=dossier,
                        evenement="Aucune compétence trouvée automatiquement",
                        commentaire=(
                            "Le dossier nécessite "
                            "une affectation manuelle."
                        ),
                        environment=dossier.environment,
                    )

                    audit_log(
                        request=self.request,
                        action_code="CREATION",
                        objet_type="Dossier",
                        objet_id=dossier.id,
                        crise=dossier.crise,
                        commentaire=f"Dossier {dossier.numero} créé automatiquement (sans compétence) pour la demande : {demande.title}",
                    )

                print(
                    f"Aucune compétence trouvée pour "
                    f"{demande.request_type}"
                )

        except Exception as e:
            print(f"Erreur création dossier automatique : {e}")

        # Construire les URLs de modification/désactivation (automatique selon l'environnement)
        edit_url = f"{settings.SERVER_URL.rstrip('/')}/modifier-demande/{edition_token}/"
        deletion_url = f"{settings.SERVER_URL.rstrip('/')}/api/delete-request/{deletion_token}/"

        # Récapitulatif des éléments saisis -- seulement les champs effectivement renseignés
        # (voir RequestPublicEditSerializer pour la même liste côté modification).
        recap_lignes = [f"- Titre : {demande.title}"]
        if demande.description:
            recap_lignes.append(f"- Description : {demande.description}")
        champs_hebergement = [
            ("Durée recherchée", demande.hebergement_duree),
            ("Type de logement", demande.type_logement),
            ("Loyer", demande.type_loyer),
            ("Nombre de pièces", demande.nombre_pieces),
            ("Nombre de chambres", demande.nombre_chambres),
            ("Capacité adultes", demande.capacite_adultes),
            ("Capacité enfants", demande.capacite_enfants),
        ]
        for libelle, valeur in champs_hebergement:
            if valeur:
                recap_lignes.append(f"- {libelle} : {valeur}")
        if demande.nombre_places_assises:
            recap_lignes.append(f"- Places assises nécessaires : {demande.nombre_places_assises}")
        recap = "\n".join(recap_lignes)

        try:
            print(f"Tentative d'envoi de mail à {demande.email_request}...")

            # Pas encore d'équipe/institution affectée à ce stade (dépôt initial) -- branding
            # par domaine d'ORIGINE (voir core/branding.py, mémoire de conception marque
            # blanche : "elle ne voit QUE l'URL et le nom du partenaire... à l'inscription/
            # dépôt"), pas par institution traitante (qui n'est pas encore connue).
            origine = resolve_institution_branding(self.request)
            send_branded_mail_env_aware(
                self.request, origine,
                subject="Confirmation de votre demande",
                message=(
                    f"Bonjour {demande.first_name_request},\n\n"
                    f"Nous accusons réception de votre demande d'aide : {demande.title}.\n"
                    "Elle est actuellement en attente de traitement par nos services.\n\n"
                    f"Récapitulatif de votre demande :\n{recap}\n\n"
                    f"Pour modifier votre demande (compléter une information, changer une "
                    f"disponibilité…) :\n{edit_url}\n\n"
                    f"Pour la désactiver (elle ne sera plus visible) :\n{deletion_url}\n\n"
                    "{signature}"
                ),
                recipient_list=[demande.email_request],
                fail_silently=False,
            )
            print("Succès : Email de confirmation envoyé.")

        except Exception:
            logger.exception("Confirmation email failed for request %s", demande.pk)
            EMAILS_FAILED.labels(kind="request_confirmation").inc()

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def assign_team(self, request, pk=None):
        """Affecte la demande à une équipe : crée un dossier de suivi, notifie le·s
        régulateur·s de l'équipe (AffectationRoleOperationnel role=REGULATEUR) et informe le
        demandeur par email. Ré-affecter à la même équipe est un no-op (pas de doublon)."""
        demande = self.get_object()
        team = get_object_or_404(Team, pk=request.data.get("team"))

        outcome, dossier, regulateurs = _assign_request_to_team(demande, team, request)

        if outcome == "already_assigned":
            return Response({"already_assigned": True})
        if outcome == "no_crisis":
            return Response(
                {"error": "Cette demande n'est liée à aucune crise : impossible de créer un dossier de suivi."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({"dossier": str(dossier.id), "numero": dossier.numero, "regulateurs_notifies": regulateurs.count()})

    @action(detail=False, methods=["post"], permission_classes=[IsInstitutionalActor])
    def bulk_assign_mission(self, request):
        """Affecte plusieurs demandes en une fois à une mission (existante ou créée à la
        volée) et à une équipe — même mécanique que assign_team (un Dossier par demande,
        notifications/email/audit inchangés), appliquée en boucle. Toutes les demandes
        sélectionnées doivent partager la même crise (une mission est rattachée à une seule
        crise) : sélection multi-crise refusée explicitement plutôt que scindée en silence."""
        request_ids = request.data.get("request_ids") or []
        if not request_ids:
            return Response({"error": "Aucune demande sélectionnée."}, status=status.HTTP_400_BAD_REQUEST)

        demandes = list(Request.objects.filter(pk__in=request_ids))
        if len(demandes) != len(set(request_ids)):
            return Response({"error": "Une ou plusieurs demandes sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)

        crisis_ids = {d.crisis_id for d in demandes}
        if len(crisis_ids) != 1 or None in crisis_ids:
            return Response(
                {"error": "Toutes les demandes sélectionnées doivent être liées à la même crise pour être affectées à une mission commune."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        crisis_id = crisis_ids.pop()

        team = get_object_or_404(Team, pk=request.data.get("team"))
        for demande in demandes:  # tout ou rien, avant de créer la mission
            _exiger_regulation(request, _comme_dossier(demande=demande), team)

        mission_id = request.data.get("mission")
        new_mission = request.data.get("new_mission")
        if mission_id:
            mission = get_object_or_404(Mission, pk=mission_id)
            if str(mission.crise_id) != str(crisis_id):
                return Response(
                    {"error": "La mission choisie n'est pas rattachée à la même crise que les demandes sélectionnées."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif new_mission:
            mission = Mission.objects.create(
                titre=new_mission.get("titre", "").strip() or "Mission sans titre",
                crise_id=crisis_id,
                environment=get_active_environment(request),
            )
            mission.equipes.add(team)
        else:
            return Response({"error": "Choisissez une mission existante ou renseignez-en une nouvelle."}, status=status.HTTP_400_BAD_REQUEST)

        dossiers_created = []
        already_assigned = []
        for demande in demandes:
            outcome, dossier, _regulateurs = _assign_request_to_team(demande, team, request, mission=mission)
            if outcome == "already_assigned":
                already_assigned.append(str(demande.id))
            elif outcome == "created":
                dossiers_created.append(str(dossier.id))

        return Response({
            "mission": str(mission.id),
            "dossiers_created": dossiers_created,
            "already_assigned": already_assigned,
        }, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Demandes de la commune de l'institution de l'utilisateur appelant (typiquement une
        mairie AUT_LOCALE) — 400 explicite si aucune institution ou aucune commune n'est
        associée au compte, plutôt qu'une liste vide silencieuse."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        queryset = self.get_queryset().filter(commune_code=commune_code)
        return Response(self.get_serializer(queryset, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor],
            pagination_class=OptionalPageNumberPagination)
    def vue_secteur(self, request):
        """Demandes du secteur de l'institution de l'utilisateur appelant, même patron que
        OfferViewSet.vue_secteur (commune/EPCI/département/région/national selon le type
        d'institution ou secteur_override) — voir _institution_secteur_or_400. Annote
        nb_equipes_affectees (1 requête pour toute la liste, voir RequestSerializer.get_est_affectee)
        pour le récapitulatif affectée/non affectée du frontend, sans requête par demande."""
        secteur = _institution_secteur_or_400(request)
        if isinstance(secteur, Response):
            return secteur
        niveau, code = secteur

        base = self.get_queryset().annotate(nb_equipes_affectees=Count('assigned_teams', distinct=True))
        if niveau == "national":
            demandes = base.order_by("-created_at")
            hors_zone_recap = []
        else:
            demandes = base.filter(**{SECTEUR_CHAMP_PAR_NIVEAU[niveau]: code}).order_by("-created_at")
            # Hors zone = récapitulatif agrégé, jamais une liste d'items réduits (contrairement
            # à Team/PointOperationnel/Dossier/DeclarationSecurite/Information, en exclusion
            # totale) : juste une quantité par type de demande, pour donner une vue d'ensemble
            # nationale sans exposer le détail (ni a fortiori la PII) des demandes d'une autre
            # institution.
            hors_zone_recap = list(
                base.exclude(**{SECTEUR_CHAMP_PAR_NIVEAU[niveau]: code})
                .values('request_type__type')
                .annotate(count=Count('id'))
                .order_by('request_type__type')
            )
        page = self.paginate_queryset(demandes)
        if page is not None:
            response = self.get_paginated_response(self.get_serializer(page, many=True).data)
            response.data['hors_zone_recap'] = hors_zone_recap
            return response
        return Response({
            'results': self.get_serializer(demandes, many=True).data,
            'hors_zone_recap': hors_zone_recap,
        })

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        demande = self.get_object()
        if not demande.photo or not user_can_view_photo(
            request, demande, teams_field='assigned_teams', dossiers_field='dossiers'
        ):
            return Response(status=403)
        return FileResponse(open(demande.photo.path, "rb"))


class RequestPhotoViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Galerie de photos additionnelles d'une demande d'aide (voir RequestPhoto.__doc__) —
    create public comme la demande elle-même ; preview soumise à la même confidentialité que
    Request.photo (voir RequestViewSet.preview)."""
    queryset = RequestPhoto.objects.all()
    serializer_class = RequestPhotoSerializer
    filterset_fields = ["request"]

    def get_permissions(self):
        if self.action in ("create", "preview"):
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def _exiger_droit(self, photo):
        """Sa propre demande, ou un compte institutionnel (22/12/2026 : tout compte
        connecté modifiait et supprimait les photos des autres)."""
        if photo.request.author_id != self.request.user.id \
                and get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            raise PermissionDenied("Vous ne pouvez modifier que vos propres photos.")

    def perform_update(self, serializer):
        self._exiger_droit(serializer.instance)
        serializer.save(request=serializer.instance.request)

    def perform_destroy(self, instance):
        self._exiger_droit(instance)
        instance.delete()

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        photo = self.get_object()
        if not user_can_view_photo(
            request, photo.request, teams_field='assigned_teams', dossiers_field='dossiers'
        ):
            return Response(status=403)
        return FileResponse(open(photo.image.path, "rb"))


def _notifier_membres_equipe(request, team, titre, message, exclure_acteur=True):
    """Angle mort relevé en audit : definir-mission/definir-delegation/retirer-delegation/
    lier-point/delier-point/assigner-crise ne notifiaient jamais personne (contrairement à
    assigner_ressource/provisionner_canal_meshcore sur le même ViewSet). Notifie chaque
    membre de l'équipe, sauf l'auteur de l'action lui-même."""
    membres = team.members.all()
    if exclure_acteur:
        membres = membres.exclude(id=request.user.id)
    for membre in membres:
        Notification.objects.create(
            utilisateur=membre, titre=titre, message=message,
            environment=get_active_environment(request),
        )


def _notifier_contacts_institution(request, institution, titre, message):
    """Notifie chaque contact actif d'une institution (ex: institution délégataire) —
    variante de _notifier_membres_equipe pour les notifications qui concernent une
    institution entière plutôt que les seuls membres d'une équipe."""
    contacts = ContactInstitution.objects.filter(institution=institution, actif=True)
    for contact in contacts:
        if contact.utilisateur_id == request.user.id:
            continue
        Notification.objects.create(
            utilisateur=contact.utilisateur, titre=titre, message=message,
            environment=get_active_environment(request),
        )


def _refuser_equipe_homonyme(nom, institution, environment, sauf=None):
    """Une institution n'a pas deux équipes actives du même nom (13/12/2026).

    Relevé sur l'essai de Rion-des-Landes (15/10/2026) : « RCSC 1 Guidage » créée trois fois
    en six secondes, faute de retour visible après le clic. Comparaison sans casse ni accents
    (`nom_comparable`), dans la même institution et le même environnement. Les cellules de
    crise propres à chaque crise ne passent pas par ici (voir `_equipe_du_point`)."""
    if institution is None or not (nom or "").strip():
        return
    from .institution_attachment import nom_comparable

    cle = nom_comparable(nom)
    autres = Team.objects.filter(institution=institution, environment=environment, actif=True)
    if sauf is not None:
        autres = autres.exclude(pk=sauf.pk)
    if any(nom_comparable(t.name) == cle for t in autres.only("id", "name")):
        raise ValidationError({"name": [f"Une équipe « {nom.strip()} » existe déjà dans votre institution."]})


def _notify_institution_referent_of_team(team, institution, request):
    """Prévient le référent de l'institution qu'une équipe vient d'être créée sous son
    rattachement — le référent est le contact principal (ContactInstitution.contact_principal)
    s'il y en a un, sinon n'importe quel contact actif. Silencieux si l'institution n'a encore
    aucun contact enregistré : ne bloque pas la création de l'équipe pour autant."""
    referent_contact = (
        ContactInstitution.objects.filter(institution=institution, actif=True, contact_principal=True).first()
        or ContactInstitution.objects.filter(institution=institution, actif=True).first()
    )
    if referent_contact is None:
        return

    referent = referent_contact.utilisateur
    message = (
        f"L'équipe « {team.name} » vient d'être créée sous le rattachement de votre "
        f"institution ({institution.nom})."
    )
    Notification.objects.create(
        utilisateur=referent, titre="Nouvelle équipe créée sous votre institution",
        message=message, environment=team.environment,
    )
    try:
        send_branded_mail_env_aware(
            request, institution,
            subject=f"Nouvelle équipe créée sous {institution.nom}",
            message=(
                f"Bonjour {referent.first_name},\n\n{message}\n\n"
                "{signature}"
            ),
            recipient_list=[referent.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email référent institution (équipe) : {e}")


def _declarer_institution_acteur_via_point(crise, institution, point, request):
    """Crée l'ImplicationInstitution (ACTEUR) si nécessaire quand une institution devient
    responsable d'un point sur une crise — factorisé entre PointOperationnelViewSet.
    perform_create et perform_update (avant ce correctif, seule la création de point déclarait
    l'implication ; une équipe créée à la volée lors de l'ÉDITION d'un point déjà existant, ex:
    depuis le wizard de démarrage de crise, ne déclarait jamais son institution comme actrice).
    Statut aligné sur la même règle que la déclaration manuelle (ImplicationInstitutionViewSet) :
    auto-validée pour une institution publique, en attente de validation par un régulateur
    AUT_LOCALE sinon (voir _institution_est_publique)."""
    if not (crise and institution):
        return
    # Une collectivité sans rapport de territoire avec la crise n'en devient pas pilote en y
    # posant un point (22/12/2026) : elle vient en renfort, à valider par les communes.
    d_office = _institution_est_publique(institution) and not role_crise.loin_de_la_crise(crise, institution)
    implication, created = ImplicationInstitution.objects.get_or_create(
        crise=crise,
        institution=institution,
        type_implication=TypeImplication.ACTEUR,
        defaults={
            "utilisateur": request.user, "actif": True, "environment": point.environment,
            "statut": StatutImplication.VALIDEE if d_office else StatutImplication.EN_ATTENTE,
            "renfort": _institution_est_publique(institution) and not d_office,
        },
    )
    if created:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=crise,
            commentaire=f"{institution.nom} déclarée acteur sur la crise {crise.name} (gestion de {point.nom})",
        )
        if implication.statut == StatutImplication.EN_ATTENTE and implication.renfort:
            try:
                _notifier_demande_validation_implication(request, implication)
            except Exception:
                logger.exception("Demande de validation non notifiée (implication %s).", implication.id)


def _creer_equipe_pour_point(point, nom, institution, request):
    """Crée une équipe et l'assigne à ce point — factorisé entre la création du point
    (PointOperationnelViewSet.perform_create) et son édition ultérieure (perform_update),
    qui permettent toutes deux de créer une équipe à la volée plutôt que d'imposer un
    aller-retour séparé par l'écran équipes."""
    from .institution_attachment import nom_comparable as normaliser_nom
    cellule = bool(point.type_id and point.type.code == "CELLULE_CRISE")
    # Une équipe de même nom dans l'institution (casse, accents, espaces ignorés) est REPRISE
    # au lieu d'être recréée (21/11/2026) : relancer l'assistant ou retaper un nom existant
    # fabriquait des homonymes sans avertissement. Exception : la cellule de crise reste propre
    # à sa crise (elle porte le salon de la crise) ; si son nom est déjà pris ailleurs, elle
    # prend le nom de la crise en plus, pour qu'on les distingue dans les listes.
    existante = None
    if institution is not None:
        cle = normaliser_nom(nom)
        homonymes = [e for e in Team.objects.filter(institution=institution, actif=True,
                                                     environment=point.environment)
                     if normaliser_nom(e.name) == cle]
        if cellule:
            existante = next((e for e in homonymes
                              if point.crise_id and e.points_operationnels.filter(crise_id=point.crise_id).exists()), None)
            if existante is None and homonymes and point.crise_id:
                nom = f"{nom} — {point.crise.name}"[:100]
        else:
            existante = homonymes[0] if homonymes else None
    if existante is not None:
        point.equipe = existante
        point.save(update_fields=['equipe'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=existante.id,
                  crise=point.crise, commentaire=f"Équipe existante reprise pour le point {point.nom}")
        return existante
    team = Team.objects.create(name=nom, institution=institution, environment=point.environment)
    point.equipe = team
    point.save(update_fields=['equipe'])
    # La cellule de crise est la seule équipe qui DOIT être propre à chaque crise : c'est elle
    # qui porte le salon de la crise (un salon par crise). Elle reprend donc d'office le
    # responsable, l'encadrement et les membres de l'équipe permanente que l'organigramme du
    # plan de sauvegarde désigne : les personnes ne sont nommées qu'une fois.
    # Les autres points (centre d'accueil, regroupement des moyens) RÉUTILISENT leur équipe
    # permanente, proposée par l'assistant de démarrage : une équipe créée ici pour eux est un
    # choix délibéré de ne pas la réutiliser, et on ne la remplit donc pas d'office.
    if institution is not None and point.type_id and point.type.code == "CELLULE_CRISE":
        from .document_pcs import composer_depuis_le_plan

        composer_depuis_le_plan(team, institution, point.environment, point.type.code)
    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Team",
        objet_id=team.id,
        crise=point.crise,
        commentaire=f"Équipe créée avec le point opérationnel {point.nom}",
    )
    if institution is not None:
        _notify_institution_referent_of_team(team, institution, request)
    return team


class CelluleCriseView(generics.GenericAPIView):
    """Page "Cellule de crise" (ressource/moyen/coordination) : un seul appel au chargement,
    qui provisionne au passage la "cellule" comme une Team comme une autre (voir
    _creer_equipe_pour_point -- même mécanisme que "je crée une équipe à la volée avec ce
    point", appliqué ici au PointType CELLULE_CRISE) et retourne les compteurs qui alimentent
    les badges des 3 panneaux."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, crise_id):
        from . import role_crise
        crise = drf_get_object_or_404(Crisis, pk=crise_id, environment=get_active_environment(request))
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        ouverte = PointOperationnel.objects.filter(
            crise=crise, type__code="CELLULE_CRISE", equipe__isnull=False).exists()
        if ouverte:
            equipe = self._get_or_create_cellule(request, crise)
        else:
            with transaction.atomic():
                # Deux premières visites simultanées créaient deux cellules. Verrou à la création
                # seulement : la page se relit toutes les minutes.
                Crisis.objects.select_for_update(no_key=True).get(pk=crise.pk)
                equipe = self._get_or_create_cellule(request, crise)
        # Le salon de la cellule de crise, et non celui de son encadrement : voir la note de
        # TeamViewSet.salon_matrix_messages sur le `.first()` arbitraire.
        salon = SalonMatrixEquipe.objects.filter(
            equipe=equipe, type=TypeSalonEquipe.INTERVENANTS, crise__isnull=True).first()

        dossiers_en_attente = Dossier.objects.filter(
            crise=crise,
            statut__in=[Dossier.Statut.EN_ATTENTE_AFFECTATION, Dossier.Statut.EN_ATTENTE_DISTRIBUTION],
        )
        nb_ressource = dossiers_en_attente.filter(besoin__nature__in=[BesoinNature.COMPETENCE, BesoinNature.MIXTE]).count()
        nb_moyen = dossiers_en_attente.filter(besoin__nature=BesoinNature.MATERIEL).count()
        nb_non_qualifie = dossiers_en_attente.filter(besoin__isnull=True).count()

        nb_retours_externes = (
            OfferMessage.objects.filter(lu_par_institution=False, offer__crisis=crise)
            .values('offer').distinct().count()
        )

        nb_acteur_en_attente = ImplicationInstitution.objects.filter(
            crise=crise, type_implication=TypeImplication.ACTEUR, statut=StatutImplication.EN_ATTENTE,
        ).count()

        return Response({
            "equipe_id": str(equipe.id),
            "salon_room_id": salon.room_id if salon else None,
            "salon_pret": bool(salon and salon.room_id),
            "compteurs": {
                "dossiers_ressource_en_attente": nb_ressource,
                "dossiers_moyen_en_attente": nb_moyen,
                "dossiers_non_qualifies_en_attente": nb_non_qualifie,
                "retours_externes_non_lus": nb_retours_externes,
                "institutions_acteur_en_attente": nb_acteur_en_attente,
            },
            # Par poste (Soutien, Logistique, Coordination), avec les mêmes règles que les listes
            # de la page, et ce qui attend la cellule (core/cellule_coordination.py, 29/11/2026).
            "a_traiter": self._a_traiter(request, crise),
        })

    def _a_traiter(self, request, crise):
        from .cellule_coordination import compteurs
        institution = getattr(request.user, "institution", None)
        if institution is None:
            return None
        try:
            return compteurs(crise, institution, get_active_environment(request))
        except Exception:
            logger.exception("Compteurs de la cellule indisponibles (crise %s).", crise.id)
            return None


    def _get_or_create_cellule(self, request, crise):
        point_type = PointType.objects.filter(code="CELLULE_CRISE").first()
        point = None
        if point_type is not None:
            point = PointOperationnel.objects.filter(crise=crise, type=point_type).first()
            # La première visite crée la cellule au nom de celui qui regarde : seulement qui pilote
            # la crise (22/12/2026 : une association pouvait se l'approprier avant la mairie).
            from . import role_crise
            if (point is None or not point.equipe_id) and not role_crise.est_gestionnaire(request, crise):
                raise PermissionDenied("La cellule de crise n'a pas encore été ouverte par la collectivité "
                                       "qui pilote la crise.")
            if point is None:
                point = PointOperationnel.objects.create(
                    nom=f"Cellule de crise — {crise.name}", type=point_type, crise=crise,
                    location=crise.location, environment=get_active_environment(request),
                )

        if point is not None and point.equipe_id:
            equipe = point.equipe
        elif point is not None:
            institution = getattr(request.user, 'institution', None)
            # Toujours une équipe propre à CETTE crise : c'est elle qui porte le salon, et il y
            # a un salon par crise (règle de Sylvain, 16/11/2026). Elle est composée d'office
            # depuis l'équipe que l'organigramme désigne -- voir _creer_equipe_pour_point.
            equipe = _creer_equipe_pour_point(point, f"Cellule de crise — {crise.name}", institution, request)
        else:
            # PointType CELLULE_CRISE absent (référentiel non seedé) -- repli minimal : une
            # Team directement, sans point, pour ne jamais bloquer la page.
            equipe, _ = Team.objects.get_or_create(
                name=f"Cellule de crise — {crise.name}",
                defaults={"environment": get_active_environment(request)},
            )

        # Le type est obligatoire : une équipe porte deux salons depuis le 11/11/2026, et un
        # get_or_create sur l'équipe seule lève MultipleObjectsReturned dès que le second
        # existe (erreur 500 en production le 16/11/2026, après le rattrapage des salons).
        SalonMatrixEquipe.objects.get_or_create(
            equipe=equipe, type=TypeSalonEquipe.INTERVENANTS, crise=None,
            defaults={"environment": get_active_environment(request)},
        )
        return equipe


class CelluleUrgencesView(generics.GenericAPIView):
    """GET /api/crises/<id>/cellule/urgences/ -- les messages urgents des dernières 24 heures de
    la crise et de ses équipes, en un appel (29/11/2026 ; la page en faisait un par équipe)."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request, crise_id):
        from . import conversations as conv
        from . import role_crise
        from .cellule_coordination import messages_urgents
        crise = drf_get_object_or_404(Crisis, pk=crise_id, environment=get_active_environment(request))
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        return Response([{
            "event_id": str(m.id), "texte": m.texte, "horodatage": int(m.emis_le.timestamp() * 1000),
            "expediteur_nom": conv.nom_auteur(m, request),
            "equipe_nom": (m.conversation.equipe.name if m.conversation.equipe_id else "Crise"),
            "equipe_id": str(m.conversation.equipe_id) if m.conversation.equipe_id else None,
        } for m in messages_urgents(crise, get_active_environment(request))])


def _notify_new_team_member(team, membre, request):
    """Email envoyé à un bénévole qui vient d'être ajouté aux membres d'une équipe (cas
    générique, ex: édition de l'équipe côté admin) : l'informe de l'association et lui
    transmet le lien vers sa "vue équipe". Silencieux si l'envoi échoue (jamais bloquant)."""
    if not membre.email:
        return
    try:
        send_branded_mail_env_aware(
            request, team.institution,
            subject=f"Vous avez été associé(e) à l'équipe {team.name}",
            message=(
                f"Bonjour {membre.first_name},\n\n"
                f"Vous avez été associé(e) à l'équipe « {team.name} ».\n\n"
                "Vous pouvez consulter à tout moment la zone, les membres, les missions et les "
                f"dossiers de votre équipe ici :\n{_vue_equipe_link(request, team, membre)}\n\n"
                "{signature}"
            ),
            recipient_list=[membre.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email association équipe : {e}")


def _commune_consultable_pour_secteurs(request, commune_code) -> bool:
    """La commune est-elle dans le périmètre de l'appelant, ou d'une délégation de gestion où il
    agit ? (Cercles anonymisés des personnes vulnérables.)"""
    from .delegation_gestion import delegations_de, zones_de
    from .geo_lookup import commune_secteur_codes
    from .zone_scoping import viewer_perimetre

    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return True
    zones = list(viewer_perimetre(request) or [])
    for d in delegations_de(request.user):
        zones.extend(zones_de(d))
    if not zones:
        return False
    secteur = None
    for niveau, code in zones:
        if niveau == "national":
            return True
        if niveau == "commune":
            if code == commune_code:
                return True
            continue
        if secteur is None:
            secteur = commune_secteur_codes(commune_code) or {}
            secteur.setdefault("departement_code", commune_code[:3] if commune_code[:2] in ("97", "98") else commune_code[:2])
        if code and secteur.get(f"{niveau}_code") == code:
            return True
    return False


def _refus_de_prendre_la_ressource(request, team, objet):
    """Pourquoi cette offre (ou ce signalement) ne peut pas être prise par cette équipe, ou None
    (22/12/2026). Les gestes sur les ressources vérifiaient que l'ÉQUIPE était à l'appelant,
    jamais que l'OFFRE relevait de lui : on prenait celle d'une autre collectivité, on la
    retirait à l'équipe qui la tenait, et son propriétaire recevait un courriel."""
    if getattr(objet, "environment", team.environment) != team.environment:
        return "Cette ressource n'est pas de cette zone (réel / démonstration)."
    if not institution_agit_sur(request, objet):
        return "Cette ressource ne relève pas de votre institution."
    equipes = getattr(objet, "assigned_teams", None)
    if equipes is not None and not administre(request, team):
        for autre in equipes.exclude(pk=team.pk).select_related("institution"):
            if not _peut_operer_equipe(request, autre):
                return (f"Cette ressource est déjà retenue par l'équipe « {autre.name} » : "
                        "demandez-lui de la libérer.")
    return None


def _affecter_ressource(request, team, offer):
    """Ajoute une offre aux ressources de l'équipe, rattachée à sa mission active s'il y en a
    une : commun à TeamViewSet.assigner_ressource (une offre) et assigner_ressources
    (sélection de la page Signalements). L'appelant a déjà vérifié le périmètre.
    Sans mission (non bloquant en crise, demande utilisateur du 20/10/2026), l'offre est
    rattachée à l'équipe seule, puis à sa mission dès qu'elle est définie (definir_mission)."""
    # Une ressource retenue (matériel avec ou sans l'offreur, ou bénévolat) ne doit plus
    # apparaître comme disponible dans le tableau des offres/bénévoles pendant qu'un
    # régulateur cherche des moyens — sinon deux équipes pouvaient la retenir en même
    # temps. Symétrique avec TeamViewSet.retirer_ressource, qui la repasse disponible.
    offer.mission = team.mission_active
    offer.status = Status.UNAVAILABLE
    offer.save(update_fields=['mission', 'status'])
    # Une ressource n'appartient qu'à une équipe à la fois (un seul engagement, voir plus bas) :
    # réaffectée ici, elle quitte l'équipe précédente -- sinon elle restait listée dans les deux
    # (relecture du 20/10/2026, facile à provoquer depuis l'affectation groupée).
    for ancienne in offer.assigned_teams.exclude(pk=team.pk):
        ancienne.assigned_offers.remove(offer)
        audit_log(
            request=request, action_code="SUPPRESSION", objet_type="Team", objet_id=ancienne.id,
            commentaire=f"Ressource « {offer.title} » réaffectée à l'équipe {team.name}",
        )
    team.assigned_offers.add(offer)
    # N'ajoute comme membre que si la présence physique n'est pas explicitement exclue
    # (ex: un simple prêteur de chambre) — None (offres antérieures à ce champ) garde
    # l'ancien comportement, seul False l'exclut désormais. offer.author_id seul ne
    # suffisait pas : la quasi-totalité des offres viennent du formulaire public
    # (propose-help-form), soumis SANS compte — author restait alors toujours None,
    # donc aucun bénévole n'était jamais ajouté comme membre en pratique (personne seule,
    # avec matériel, ou matériel seul : le compteur "Membres" restait à 0 dans tous les
    # cas). resolve_or_invite_benevole (déjà utilisé par PointOperationnelViewSet.
    # inviter_benevole) résout aussi via email_offer/first_name_offer/last_name_offer,
    # créant un compte à la volée si besoin — même principe que resolve_or_invite_demandeur.
    if offer.presence_physique is not False:
        benevole, _created = resolve_or_invite_benevole(offer, request)
        if benevole:
            team.members.add(benevole)

    # Un engagement neuf à chaque affectation — jamais partagé entre deux affectations
    # successives, comme offer.mission (une réaffectation ailleurs repart de zéro).
    EngagementRessource.objects.filter(offer=offer).delete()
    engagement = EngagementRessource.objects.create(
        offer=offer, team=team, token_confirmation=secrets.token_urlsafe(32),
        environment=get_active_environment(request),
    )
    send_engagement_confirmation_email(request, engagement)

    audit_log(
        request=request,
        action_code="AFFECTATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=f"Ressource ajoutée : « {offer.title} »" + (
            f" (mission : {team.mission_active.titre})" if team.mission_active_id else " (équipe sans mission)"
        ),
    )


def _ressource_retenue_par_equipe(team, offer) -> bool:
    """L'offre est-elle retenue par CETTE équipe (et donc à libérer quand elle la quitte) ?
    Jamais si une autre équipe la retient (engagement, mission ou affectation), pour ne pas
    couper une réaffectation faite entre-temps. Sinon oui : engagement à son nom
    (assigner_ressource), mission de cette équipe, ou -- offres d'une équipe créée depuis la
    page Signalements sans mission (bulk_create_team, ni engagement ni mission) -- simple
    affectation à cette seule équipe. Ce dernier cas restait « Indisponible » pour toujours
    une fois l'offre retirée ou l'équipe supprimée (relecture du 20/10/2026)."""
    engagement = EngagementRessource.objects.filter(offer=offer).only('team_id').first()
    if engagement is not None:
        return engagement.team_id == team.pk
    if offer.mission_id:
        return offer.mission.equipes.filter(pk=team.pk).exists()
    return not offer.assigned_teams.exclude(pk=team.pk).exists()


def _liberer_ressource(team, offer):
    """Inverse d'_affecter_ressource pour une offre retenue par l'équipe : sans mission et de
    nouveau disponible pour une autre équipe."""
    if _ressource_retenue_par_equipe(team, offer):
        offer.mission = None
        offer.status = Status.AVAILABLE
        offer.save(update_fields=['mission', 'status'])
    EngagementRessource.objects.filter(offer=offer, team=team).delete()


def _synchroniser_competences_des_domaines(team, anciens_domaine_ids):
    """Domaines d'intervention (Team.themes, des Besoin) -> compétences de l'équipe, via les
    Correspondances (BesoinCompetence), demande utilisateur du 20/10/2026 : on choisit ce que
    l'équipe prend en charge, les compétences qui orientent dossiers et bénévoles suivent.
    Domaine ajouté : ses compétences liées sont ajoutées. Domaine retiré : ses compétences
    liées sont retirées, sauf si un domaine restant y mène aussi. Les compétences ajoutées à
    la main sans lien avec un domaine ne sont jamais touchées."""
    domaine_ids = set(team.themes.values_list('id', flat=True))
    ajoutes, retires = domaine_ids - set(anciens_domaine_ids), set(anciens_domaine_ids) - domaine_ids
    if ajoutes:
        team.competences.add(*BesoinCompetence.objects.filter(besoin_id__in=ajoutes).values_list('competence_id', flat=True))
    if retires:
        gardees = set(BesoinCompetence.objects.filter(besoin_id__in=domaine_ids).values_list('competence_id', flat=True))
        a_retirer = set(BesoinCompetence.objects.filter(besoin_id__in=retires).values_list('competence_id', flat=True)) - gardees
        if a_retirer:
            team.competences.remove(*a_retirer)


def _poser_encadrement(request, team, membres):
    """Pose l'encadrement de `team` (remplace la liste) : promotion des comptes simples et
    journal. Commun à `definir-encadrement` et `creer-equipe`. Les membres sont déjà
    vérifiés comme membres de l'équipe par l'appelant."""
    avant = {str(u.id) for u in team.membres_encadrement.all()}
    team.membres_encadrement.set(membres)
    apres = {str(m.id) for m in membres}

    # PROMOTION À L'ENCADREMENT (arbitrage du 11/11/2026). Un bénévole est importé en
    # UTIL_SIMPLE : il n'a aucun pouvoir sur la plateforme, ce qui est juste pour quelqu'un
    # qui n'est qu'adhérent. Mais encadrer, c'est gérer les autres — il faut donc l'accès
    # institutionnel, et le demander par un second geste dans un autre écran serait oublié
    # une fois sur deux.
    #
    # JAMAIS DE RÉTROGRADATION en sens inverse : retirer quelqu'un de l'encadrement ne lui
    # retire pas son type de compte. Il peut l'avoir pour une autre raison (membre du
    # bureau, agent d'une mairie), et une rétrogradation automatique le priverait d'accès
    # sans que personne ne l'ait décidé. Même principe que l'import de personnel, qui ne
    # rétrograde jamais un compte déjà institutionnel.
    promus = [m for m in membres if m.type == UserRole.SIMPLE_USER]
    for membre in promus:
        membre.type = UserRole.ORGANIZED_RESCUE
        membre.save(update_fields=['type'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User",
            objet_id=membre.id,
            commentaire=(
                f"Compte promu « secours organisés » : désigné encadrement de l'équipe "
                f"« {team.name} ». La promotion suit la désignation, elle ne se retire pas "
                "automatiquement."
            ),
        )

    audit_log(
        request=request,
        action_code="MODIFICATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=(
            f"Encadrement de l'équipe « {team.name} » : {len(apres)} membre(s) "
            f"(+{len(apres - avant)}, -{len(avant - apres)})."
        ),
    )



def _trier_personnes_affectables(institution_ids, demandes):
    """Sépare, parmi les identifiants demandés, qui peut rejoindre l'équipe et qui ne peut pas.

    Commun à `TeamViewSet.ajouter_membres` (équipe existante) et `creer_avec_membres` (équipe
    neuve) : les deux affectent une sélection prise dans l'annuaire d'une association, et les
    mêmes deux garde-fous valent dans les deux cas.

    - on ne peut affecter que des gens **rattachés à l'institution de l'équipe** (ou à son
      institution délégataire). Sans ce test, l'action serait un moyen détourné d'ajouter
      n'importe quel compte de la plateforme à n'importe quelle équipe ;
    - un membre **SORTI** est refusé nommément. Il est encore dans l'annuaire — on a besoin de
      savoir qui était là — mais l'envoyer en intervention serait une erreur, et la refuser en
      silence laisserait croire qu'il est parti sur le terrain.

    La recherche est volontairement SANS `actif=True` : sortir un membre désactive son
    rattachement (règle tenue au modèle), donc filtrer dessus ici l'aurait fait disparaître
    avant qu'on puisse dire POURQUOI il est refusé. L'appelant aurait lu « n'est pas membre de
    cette institution » d'une personne qu'il voit dans l'annuaire — trouvé par un test, pas à
    l'œil.
    """
    rattachements = {
        str(c.utilisateur_id): c
        for c in ContactInstitution.objects.filter(
            institution_id__in=[i for i in institution_ids if i],
            utilisateur_id__in=[str(u) for u in demandes],
        )
    }
    a_ajouter, refuses = [], []
    for identifiant in sorted({str(u) for u in demandes}):
        contact = rattachements.get(identifiant)
        if contact is None:
            refuses.append({"utilisateur": identifiant,
                            "motif": "N'est pas membre de l'institution de l'équipe."})
        elif contact.statut == ContactInstitution.StatutMembre.SORTI or not contact.actif:
            refuses.append({"utilisateur": identifiant,
                            "motif": "Membre sorti de l'association, ou rattachement "
                                     "désactivé."})
        else:
            a_ajouter.append(contact.utilisateur_id)
    return a_ajouter, refuses


def _creneaux_choisis(demandes, utilisateurs_retenus):
    """Normalise les créneaux pointés à la main dans la grille.

    Demande de Sylvain du 12/11/2026 : « il fut un temps où tu me proposais de sélectionner
    les personnes mais aussi avec la précision du créneau horaire sur lequel on les
    sélectionnait, en cliquant sur les créneaux en question ». C'est le geste du modal de
    recrutement d'un point opérationnel (`recrutement-benevoles-modal`), porté ici sur la
    grille de l'association.

    Rend `(creneaux, ignores)` : une liste de triplets `(utilisateur, date, creneau)` propres,
    et la liste nommée de ce qui a été écarté. Un créneau pointé pour quelqu'un que
    l'affectation a refusé est écarté **avec son motif** plutôt que silencieusement : sinon on
    croirait avoir couvert une garde qui ne l'est pas.
    """
    from .models import Creneau

    retenus = {str(u) for u in utilisateurs_retenus}
    creneaux, ignores = [], []
    for entree in demandes or []:
        if not isinstance(entree, dict):
            continue
        identifiant = str(entree.get("utilisateur") or "")
        creneau = (entree.get("creneau") or "").upper()
        brute = entree.get("date")
        try:
            jour = datetime.date.fromisoformat(str(brute))
        except (TypeError, ValueError):
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Date illisible."})
            continue
        if creneau not in Creneau.values:
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Créneau inconnu."})
            continue
        if identifiant not in retenus:
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Personne non affectée : son créneau est sans objet."})
            continue
        creneaux.append((identifiant, jour, creneau))
    return creneaux, ignores


def _poser_creneaux_planning(request, team, creneaux):
    """Écrit les créneaux pointés dans le PLANNING de l'équipe.

    Ajouté le 12/11/2026 avec `CreneauEquipe`. Jusque-là, pointer un créneau hors campagne ne
    laissait qu'une ligne au journal d'audit : plus rien ensuite ne savait dire « cette équipe
    tient le soir du 14 ».

    **Les deux écritures coexistent et ne font pas doublon.** Une affectation de rotation
    (`AffectationRotation`) répond à « qui arme ce tour de garde de cette campagne » ; une
    ligne de planning répond à « qui tient ce créneau pour cette équipe ». Pointer depuis une
    grille ouverte sur une campagne produit donc les deux — ce sont deux questions, posées par
    deux écrans, et n'en écrire qu'une laisserait l'autre vide.

    `CONFIRME` et non `PREVU` : un humain vient de cocher la case. Le statut par défaut sert
    aux plannings composés à l'avance, pas à une décision prise devant l'écran.
    """
    from .planning_equipe import doubles_engagements

    if not creneaux:
        return 0, []

    # `request` transmise : sans elle, `nom_affichable` rend le vrai nom même en
    # zone de démonstration.
    conflits = doubles_engagements(team, creneaux, request)
    environnement = get_active_environment(request)
    crise = team.mission_active.crise if (
        team.mission_active_id and team.mission_active.crise_id) else None
    poses = 0
    for utilisateur_id, jour, creneau in creneaux:
        _, cree = CreneauEquipe.objects.update_or_create(
            equipe=team, utilisateur_id=utilisateur_id, date=jour, creneau=creneau,
            defaults={
                "statut": StatutCreneauEquipe.CONFIRME,
                "mission": team.mission_active, "crise": crise,
                "cree_par": request.user, "environment": environnement,
            },
        )
        if cree:
            poses += 1
    return poses, conflits


def _confirmer_tours_de_garde(request, campagne, creneaux):
    """Écrit les créneaux pointés dans les tours de garde de la campagne.

    **Pourquoi seulement en campagne.** Rien, dans le modèle, ne stocke « cette équipe tient le
    soir du 14 » : une équipe a des membres et une mission, pas un planning. Les tours de garde
    d'une campagne, eux, sont exactement cela (`AffectationRotation` : une rotation, une
    personne, un créneau) — et ils sont déjà lus par le planificateur. Quand la grille est
    ouverte sur une campagne, le créneau pointé à la main y va donc, en `CONFIRMEE` : un humain
    l'a choisi, ce n'est pas une proposition du planificateur.

    **La maille est la rotation, pas le jour**, et c'est une limite à connaître : une rotation
    couvre plusieurs jours (`duree_rotation_jours`), et son unicité porte sur
    `(rotation, utilisateur, créneau)`. Pointer le soir du 14 et le soir du 15 dans la même
    rotation produit donc UNE affectation « soir » sur cette rotation, pas deux. Hors campagne,
    ou pour une campagne sans tours de garde, rien n'est écrit : les créneaux restent dans le
    journal d'audit et dans le récapitulatif rendu à l'appelant, et l'écran le dit.
    """
    from .models import AffectationRotation, RotationCampagne, StatutAffectationRotation

    if campagne is None or not creneaux:
        return 0, []

    rotations = list(RotationCampagne.objects.filter(campagne=campagne).order_by("numero"))
    if not rotations:
        return 0, [{"motif": "La campagne n'a pas de tours de garde : les créneaux pointés "
                             "ne sont pas enregistrés."}]

    environnement = get_active_environment(request)
    ecrits, hors_periode = 0, []
    for identifiant, jour, creneau in creneaux:
        rotation = next(
            (r for r in rotations if r.date_debut <= jour <= r.date_fin), None)
        if rotation is None:
            hors_periode.append({
                "utilisateur": identifiant, "date": jour.isoformat(), "creneau": creneau,
                "motif": "Hors des tours de garde de la campagne.",
            })
            continue
        _, cree = AffectationRotation.objects.get_or_create(
            rotation=rotation, utilisateur_id=identifiant, creneau=creneau,
            defaults={
                "statut": StatutAffectationRotation.CONFIRMEE,
                "motif": "Pointé à la main sur la grille de disponibilités.",
                "environment": environnement,
            },
        )
        if cree:
            ecrits += 1
        else:
            # Une PROPOSEE que l'encadrement vient de pointer devient CONFIRMEE : c'est la
            # décision humaine que le modèle attend, et la laisser « proposée » ferait
            # disparaître le choix au prochain recalcul du planificateur.
            AffectationRotation.objects.filter(
                rotation=rotation, utilisateur_id=identifiant, creneau=creneau,
                statut=StatutAffectationRotation.PROPOSEE,
            ).update(statut=StatutAffectationRotation.CONFIRMEE)
    return ecrits, hors_periode


def _definir_mission(request, team, titre, crise=None):
    """Définit (ou remplace) la mission active de l'équipe : TeamViewSet.definir_mission et
    création d'équipe depuis la page Signalements (OfferViewSet.bulk_create_team)."""
    if crise:
        refus = _refus_equipe_privee_sur_crise(team, crise)
        if refus:
            raise PermissionDenied(refus)
    # L'institution de l'équipe : sans elle, une mission hors crise n'était à personne.
    mission = Mission.objects.create(titre=titre, crise=crise, institution=team.institution,
                                     environment=get_active_environment(request))
    mission.equipes.add(team)
    team.mission_active = mission
    team.save(update_fields=['mission_active'])
    # Ressources affectées pendant que l'équipe n'avait pas de mission (non bloquant en crise) :
    # rattachées à la première mission définie. Celles d'une mission précédente n'en changent pas.
    team.assigned_offers.filter(mission__isnull=True).update(mission=mission)
    # Synchronise le chemin d'écriture équipe<->crise séparé (assigned_crises, voir
    # TeamViewSet.assigner_crise) — sans ça, une équipe affectée à une mission d'une crise
    # peut rester absente de assigned_crises, invisible du recrutement/matching hébergement/
    # stats qui filtrent dessus (voir doc de conception, doublon relevé explicitement).
    if crise:
        _rattacher_equipe_a_crise(team, crise)
        affecter_competences_aux_crises(team, request)
        _assurer_implication_impliquee(request, team.institution_id, crise)

    _notifier_membres_equipe(
        request, team, "Nouvelle mission",
        f"Votre équipe a une nouvelle mission : « {mission.titre} »"
        + (f" (crise : {crise.name})" if crise else "") + ".",
    )

    audit_log(
        request=request,
        action_code="MODIFICATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=(
            f"Mission de l'équipe définie : « {mission.titre} »"
            + (f" (crise : {crise.name})" if crise else "")
        ),
    )
    return mission


def _refus_equipe_privee_sur_crise(team, crise):
    """Une équipe d'association (ou de son institution délégataire) ne se rattache à une crise
    qu'une fois son institution acceptée comme acteur par une mairie (15/12/2026). Rend le
    message de refus, ou None."""
    institutions = [i for i in (team.institution, team.institution_delegataire) if i is not None]
    if not institutions or any(_institution_est_publique(i) for i in institutions):
        return None
    if ImplicationInstitution.objects.filter(
            crise=crise, institution__in=institutions, type_implication=TypeImplication.ACTEUR,
            statut=StatutImplication.VALIDEE, actif=True).exists():
        return None
    return ("Votre association n'est pas encore acceptée sur cette crise : proposez votre aide, "
            "l'équipe y sera rattachée quand une mairie l'acceptera.")


def _rattacher_equipe_a_crise(team, crise, exiger=True):
    """LE seul chemin pour rattacher une équipe à une crise (22/12/2026). La règle du 15/12 (une
    association n'intervient qu'une fois acceptée par une mairie) n'était vérifiée que dans trois
    chemins sur neuf."""
    if team.assigned_crises.filter(pk=crise.pk).exists():
        return   # déjà engagée : enregistrer une fiche ne rejuge pas le passé
    if not exiger and _refus_equipe_privee_sur_crise(team, crise):
        return   # l'appelant a vérifié ce qui CHANGE ; l'ancien lien reste comme il est
    _exiger_equipe_admise(team, crise)
    team.assigned_crises.add(crise)


def _exiger_equipe_admise(team, crise):
    """À appeler AVANT d'écrire quoi que ce soit : il n'y a pas de transaction par requête, et un
    refus après coup laissait une mission, un point ou une équipe à moitié créés."""
    if team is None or crise is None:
        return
    if getattr(team, 'pk', None) and team.assigned_crises.filter(pk=crise.pk).exists():
        return
    refus = _refus_equipe_privee_sur_crise(team, crise)
    if refus:
        raise PermissionDenied(refus)


def _assurer_implication_impliquee(request, institution_id, crise):
    """Garantit qu'une institution assignée à une crise (équipe rattachée via
    assigner_crise/definir_mission) y a au moins un statut officiel — IMPLIQUE, toujours
    auto-validée (voir ImplicationInstitutionViewSet.perform_create), jamais un mandat ACTEUR.
    N'écrase jamais une implication existante (IMPLIQUE ou ACTEUR), ne fait qu'en garantir
    une au minimum. Doublon structurel relevé en audit : sans ça, une équipe pouvait
    apparaître opérationnelle sur une crise sans que son institution y ait le moindre statut."""
    if not institution_id:
        return
    if ImplicationInstitution.objects.filter(crise=crise, institution_id=institution_id).exists():
        return
    # Jamais pour une institution privée (15/12/2026) : ce serait une implication validée sans
    # l'accord d'aucune mairie. Elle passe par « Proposer notre aide ».
    institution = Institution.objects.filter(pk=institution_id).select_related("type").first()
    if institution is None or not _institution_est_publique(institution):
        return
    ImplicationInstitution.objects.create(
        crise=crise, institution_id=institution_id, type_implication=TypeImplication.IMPLIQUE,
        statut=StatutImplication.VALIDEE, utilisateur=request.user, actif=True,
        environment=get_active_environment(request),
    )


def _nom_canal_meshtastic_equipe(team) -> str:
    """"Equipe" + nom d'équipe (sans le doubler quand le nom commence déjà par "Équipe") si ça
    tient dans la limite du firmware, sinon le nom de l'équipe seul -- « EquipeCAI », mais
    « LesCuvesPom » plutôt que « EquipeLes C » (voir MESHTASTIC_NOM_CANAL_MAX_OCTETS)."""
    nom_equipe = nom_canal_meshtastic_valide(team.name.strip())
    if nom_equipe.lower().startswith('equipe'):
        return nom_equipe
    avec_prefixe = f"Equipe{nom_equipe}"
    return avec_prefixe if len(avec_prefixe) <= MESHTASTIC_NOM_CANAL_MAX_OCTETS else nom_equipe


def _compagnon_pour_equipe(modele_compagnon, team):
    """Radio qui envoie les clés d'un canal d'équipe à ses membres : celle de l'institution de
    l'équipe d'abord (radio de son satellite, à portée de ses membres -- une clé partie de
    Bordeaux n'atteint pas la Loire), puis la radio principale, puis n'importe laquelle.

    Jamais une radio de navigateur sans relais vivant (14/11/2026) : la clé du canal y attendrait
    qu'on la rebranche. Une radio MQTT Meshtastic reste éligible — c'est un émetteur réel."""
    from .relais_navigateur import emetteurs
    actifs = emetteurs(modele_compagnon.objects.filter(actif=True))
    if team.institution_id:
        locale = actifs.filter(institution_id=team.institution_id).order_by('-principal').first()
        if locale is not None:
            return locale
    return actifs.filter(principal=True).first() or actifs.first()


def _assurer_canal_meshtastic_et_notifier(request, team, user):
    """Si `user` a un nœud Meshtastic personnel actif, s'assure que l'équipe a déjà un canal
    Meshtastic (le crée s'il n'existe pas encore — ne le régénère JAMAIS ici, contrairement à
    TeamViewSet.provisionner_canal_meshtastic qui, lui, notifie tous les membres à la fois) et
    envoie ses informations en DM à CE seul membre — c'est le déclenchement automatique "à
    l'affectation" (voir docstring de provisionner_canal_meshtastic pour le détail du
    fonctionnement PKI/repli canal principal, identique ici)."""
    noeud = NoeudUtilisateurMeshtastic.objects.filter(utilisateur=user, actif=True).first()
    if noeud is None:
        return

    canal = getattr(team, 'canal_meshtastic', None)
    if canal is None:
        canal = CanalMeshtastic.objects.create(
            equipe=team, institution=team.institution,
            nom=_nom_canal_meshtastic_equipe(team),
            psk_hex=secrets.token_hex(16),
            environment=get_active_environment(request),
        )

    compagnon = _compagnon_pour_equipe(CompagnonMeshtastic, team)
    if compagnon is None:
        return

    MessageMeshtasticLog.objects.create(
        compagnon=compagnon,
        canal=None,
        direction=DirectionMessageMesh.SORTANT,
        contact_node_num=noeud.node_num,
        contenu=message_cle_canal_meshtastic(canal),
        statut=StatutMessageMesh.EN_ATTENTE,
        expediteur=request.user if request.user.is_authenticated else None,
        equipe=team,
        environment=get_active_environment(request),
    )


def _assurer_canal_meshcore_et_notifier(request, team, user):
    """Miroir exact de `_assurer_canal_meshtastic_et_notifier` (voir sa docstring) pour
    MeshCore : si `user` a un nœud MeshCore personnel actif, s'assure que l'équipe a déjà un
    canal (le crée s'il n'existe pas encore -- ne le régénère JAMAIS ici, voir
    TeamViewSet.provisionner_canal_meshcore pour la régénération/notification groupée) et
    envoie ses informations en DM à CE seul membre. Même convention de nom de canal que
    provisionner_canal_meshcore (`nom=f"Équipe {team.name}"[:32]`)."""
    noeud = NoeudMeshUtilisateur.objects.filter(utilisateur=user, actif=True).first()
    if noeud is None:
        return

    canal = getattr(team, 'canal_meshcore', None)
    if canal is None:
        canal = CanalMeshCore.objects.create(
            equipe=team, institution=team.institution,
            nom=f"Équipe {team.name}"[:32],
            cle_partagee_hex=secrets.token_hex(16),
            # Créé à la main (pas le canal par défaut, core/radio_equipe.py) : installé sur les
            # passerelles, comme avant le 25/11/2026.
            sur_passerelle=True, personnalise=True,
            environment=get_active_environment(request),
        )

    compagnon = _compagnon_pour_equipe(CompagnonMeshCore, team)
    if compagnon is None:
        return

    MessageMeshLog.objects.create(
        compagnon=compagnon,
        direction=DirectionMessageMesh.SORTANT,
        contact_pubkey_hex=noeud.pubkey_hex,
        contenu=f"{canal.cle_partagee_hex} - {canal.nom}",
        statut=StatutMessageMesh.EN_ATTENTE,
        expediteur=request.user if request.user.is_authenticated else None,
        equipe=team,
        environment=get_active_environment(request),
    )


def _institutions_liees(team):
    """Institutions considérées comme "déjà liées" à l'institution de `team` : celles co-
    impliquées avec elle (ImplicationInstitution, au sens le plus large — peu importe le type
    d'implication) sur au moins une des crises auxquelles CETTE ÉQUIPE est effectivement
    affectée (team.assigned_crises) — le périmètre retenu pour autoriser le recrutement, dans
    une équipe, d'un membre appartenant à une institution tierce (voir TeamViewSet.
    perform_update/institutions_liees), en plus de l'institution délégataire qui l'est déjà par
    ailleurs.

    AVANT ce correctif, le périmètre se basait sur TOUTES les crises où l'institution de
    l'équipe est impliquée, sans lien avec cette équipe précise : une équipe sans aucune crise
    assignée proposait quand même tout le personnel d'une institution voisine, simplement parce
    que sa propre institution était par ailleurs actrice d'un incident sans rapport avec cette
    équipe (ex: une équipe généraliste d'une mairie exposant le personnel d'une mairie voisine
    co-actrice d'un feu de forêt local, alors que cette équipe n'a jamais été affectée à ce
    feu)."""
    if not team.institution_id:
        return Institution.objects.none()
    crise_ids = team.assigned_crises.values_list('id', flat=True)
    if not crise_ids:
        return Institution.objects.none()
    return Institution.objects.filter(
        implications_crises__crise_id__in=crise_ids,
    ).exclude(pk=team.institution_id).distinct()


def _institutions_acteurs_liees(team):
    """Institutions ACTEUR (validées) sur au moins une des crises auxquelles `team` est
    effectivement affectée — périmètre retenu pour "institution délégataire" d'une équipe
    (TeamViewSet.institutions_liees?type=acteur) : contrairement à _institutions_liees (plus
    large, IMPLIQUE compris, pour le recrutement de membres), déléguer une compétence n'a de
    sens que vers une institution réellement actrice de LA crise de cette équipe — même
    correctif de portée que _institutions_liees ci-dessus (scopé à team.assigned_crises, pas à
    toute crise où l'institution de l'équipe est impliquée par ailleurs)."""
    if not team.institution_id:
        return Institution.objects.none()
    crise_ids = team.assigned_crises.values_list('id', flat=True)
    if not crise_ids:
        return Institution.objects.none()
    return Institution.objects.filter(
        implications_crises__crise_id__in=crise_ids,
        implications_crises__type_implication=TypeImplication.ACTEUR,
        implications_crises__statut=StatutImplication.VALIDEE,
    ).exclude(pk=team.institution_id).distinct()


class SimulationInondationView(generics.GenericAPIView):
    """Simulation grossière du niveau d'eau par commune (grille d'altitude + paliers, voir
    core/inondation.py) -- planification préventive pour les mairies, PAS liée à une crise
    (contrairement à HabitationViewSet.estimation_ban) : utilisable en dehors de tout contexte
    de crise active.

    Volontairement SÉPARÉE du chargement des adresses (voir SimulationInondationAdressesView) :
    toujours bornée (grille plafonnée), ne dépend jamais de la taille de la commune en nombre
    d'adresses -- demande explicite du 2026-09-30, suite à l'échec du chargement complet des
    adresses sur Bordeaux, qui ne doit plus jamais empêcher la simulation du niveau d'eau de
    fonctionner. Calcul TOUJOURS asynchrone (Celery, voir core/tasks.py), réponse
    `{statut: 'EN_COURS'}` (202) tant que ce n'est pas prêt -- le frontend interroge à nouveau
    cette même URL, ce qui permet à l'utilisateur de changer de page et revenir : l'état vit en
    base (TacheSimulationInondation), jamais dans le navigateur. `?recalculer=1` force un
    nouveau calcul même si déjà en cache."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .inondation import paliers_en_cache
        from .models import TypeTacheInondation
        from .tasks import calculer_paliers_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.PALIERS, paliers_en_cache, calculer_paliers_task, forcer,
        )


class SimulationInondationAdressesView(generics.GenericAPIView):
    """Chargement des adresses BAN d'une commune et de leur seuil d'inondation simulé --
    volontairement séparé de SimulationInondationView (voir sa docstring) : appelé
    explicitement par l'utilisateur ("charger les adresses"), jamais automatiquement à la
    sélection d'une commune. Peut échouer clairement (SEUIL_VOIES_MAX dans core/inondation.py)
    sur une très grande ville sans affecter la simulation du niveau d'eau elle-même."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .inondation import adresses_en_cache
        from .models import TypeTacheInondation
        from .tasks import charger_adresses_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.ADRESSES, adresses_en_cache, charger_adresses_task, forcer,
        )


class SimulationRuissellementView(generics.GenericAPIView):
    """Simulation grossière de ruissellement (crue éclair, voir core/ruissellement.py) --
    accumulation de flux sur la même grille d'altitude que SimulationInondationView, mais
    algorithme différent (pas de curseur de niveau). Toujours bornée comme les paliers, jamais
    comme le chargement des adresses."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .models import TypeTacheInondation
        from .ruissellement import ruissellement_en_cache
        from .tasks import calculer_ruissellement_task

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        forcer = request.query_params.get("recalculer") == "1"
        return _lancer_ou_consulter_tache(
            request, commune_code, TypeTacheInondation.RUISSELLEMENT, ruissellement_en_cache, calculer_ruissellement_task, forcer,
        )


class SimulationInondationNiveauObserveView(generics.GenericAPIView):
    """Dernier niveau d'eau RÉELLEMENT mesuré (Hub'Eau, station la plus proche) sur le MÊME
    référentiel NGF que le curseur de SimulationInondationView -- repère informatif seulement,
    jamais utilisé pour piloter la simulation elle-même (qui reste calée sur la crue historique
    de référence, voir core/inondation.py). Synchrone (pas de tâche Celery) : un seul appel
    externe léger, mis en cache 5 min (voir core/hydrometrie.py), jamais bloquant -- répond
    `{disponible: false}` plutôt qu'une erreur si aucune station n'est exploitable à proximité."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        from .habitations import motif_refus_simulation, peut_simuler_commune
        from .hydrometrie import niveau_observe_commune

        if not peut_simuler_commune(request, commune_code):
            return Response(
                {"error": motif_refus_simulation(request, commune_code)},
                status=status.HTTP_403_FORBIDDEN,
            )

        resultat = niveau_observe_commune(commune_code)
        if resultat is None:
            return Response({"disponible": False})
        return Response({"disponible": True, **resultat})


class SimulationInondationPerimetreView(generics.GenericAPIView):
    """Périmètre de communes ouvert à l'appelant pour la simulation d'inondation.

    Lu une fois à l'ouverture de l'écran, pour que le sélecteur ne propose que des communes
    que l'API acceptera ensuite, et pour l'annoncer en toutes lettres. N'accorde aucun droit
    et n'en vérifie aucun au-delà de l'accès à l'outil : l'autorisation réelle reste contrôlée
    commune par commune par `peut_simuler_commune` (voir perimetre_simulation)."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        from .habitations import perimetre_simulation

        return Response(perimetre_simulation(request))


class SimulationInondationGeorisquesView(generics.GenericAPIView):
    """Zones inondables officielles Géorisques d'une commune, en GeoJSON, pour la carte de
    simulation (demande utilisateur du 20/10/2026 : les tuiles WMS, pâles et semi-transparentes,
    étaient illisibles). Mêmes zones que le filtre de l'estimation des dégâts
    (habitations.zones_georisques). Géométrie simplifiée (~5 m) pour l'affichage, et mise en
    cache 24 h -- ces zones ne changent qu'au rapportage suivant."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, commune_code):
        import json

        from django.core.cache import cache

        from .habitations import COUCHES_GEORISQUES, motif_refus_simulation, peut_simuler_commune, zones_georisques

        if not peut_simuler_commune(request, commune_code):
            return Response({"error": motif_refus_simulation(request, commune_code)}, status=status.HTTP_403_FORBIDDEN)
        couche = request.query_params.get("couche", "")
        if couche not in COUCHES_GEORISQUES:
            return Response({"error": "Scénario Géorisques inconnu."}, status=status.HTTP_400_BAD_REQUEST)

        # Une seule mémoire pour ces zones : la base (core/zonages_officiels.py). La carte de
        # simulation, le croisement avec les enjeux, l'export et le document du plan relisent
        # tous la même ligne ; Géorisques n'est interrogé que si elle manque, en respectant
        # l'espacement commun à tout le serveur, et le résultat y est gardé.
        from . import zonages_officiels
        from .models import ZonageOfficiel

        environment = get_active_environment(request)
        zonage = ZonageOfficiel.objects.filter(commune_code=commune_code, couche=couche, environment=environment).first()
        if zonage is not None:
            # Gardée en multi-surface ; rendue comme avant en surface simple quand il n'y en a qu'une.
            polygone = zonage.polygone
            if polygone is not None and len(polygone) == 1:
                polygone = polygone[0]
            geojson = json.loads(polygone.geojson) if polygone else False
        else:
            cle = f"georisques:{couche}:{commune_code}"
            geojson = cache.get(cle)
            if geojson is None:
                zonages_officiels._attendre_son_tour()
                zones = zones_georisques(commune_code, couche)
                if zones["erreur"]:
                    return Response({"error": zones["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)
                polygone = zones["polygone"]
                geojson = json.loads(polygone.simplify(0.00005, preserve_topology=True).geojson) if polygone else False
                cache.set(cle, geojson, 24 * 3600)
                zonages_officiels.garder(commune_code, couche, environment, polygone)
        return Response({
            "couche": couche,
            "libelle": COUCHES_GEORISQUES[couche],
            "geometrie": geojson or None,
        })


class ZoneViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Catalogue de zones nommées d'une institution (voir Zone) — support du dispositif
    pré-enregistré (Plan) : chaque équipe/point peut en référencer une pour dire "je couvre le
    Quartier Nord" sans redessiner sa géométrie."""

    queryset = Zone.objects.select_related('institution').all()
    serializer_class = ZoneSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = _filter_actif(self.request, super().get_queryset())
        # `?institution=` RESTREINT, il n'élargit jamais (21/11/2026) : il court-circuitait le
        # filtre, et tout acteur institutionnel pouvait alors lire, modifier ou supprimer le
        # plan ou le découpage d'une autre institution.
        institution_ids = [v for v in self.request.query_params.getlist('institution') if v]
        if institution_ids:
            qs = qs.filter(institution_id__in=institution_ids)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        # Zones = découpage PCS/PICS, un dispositif communal/intercommunal — pas de sens pour
        # un SDIS, une préfecture ou une association (voir _institution_est_autorite_locale,
        # même critère que le workflow de validation des déclarations ACTEUR).
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "Les zones sont réservées aux mairies et intercommunalités (préparation PCS/PICS)."
            )
        zone = serializer.save(institution=institution, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Zone",
            objet_id=zone.id,
            commentaire=f"Création zone : {zone.nom} ({institution.nom})",
        )

    def perform_destroy(self, instance):
        # Même politique de désactivation que Team/Offer/Request/Information : jamais de
        # suppression réelle, une zone référencée par des équipes/points/plans ne doit pas
        # casser leurs FK/M2M.
        instance.actif = False
        instance.save(update_fields=['actif'])


class ConfigurationAlerteSismiqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Réglages de diffusion automatique d'alertes sismiques pour une institution -- voir
    docstring du modèle et core/management/commands/verifier_alertes_sismiques.py. Un seul
    enregistrement par institution (OneToOneField) : le frontend liste (toujours 0 ou 1
    résultat pour une institution donnée), crée au premier réglage, PATCH ensuite."""

    queryset = ConfigurationAlerteSismique.objects.select_related('institution').all()
    serializer_class = ConfigurationAlerteSismiqueSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        institution_id = self.request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        if institution is None:
            institution = _resolve_institution_or_400(self.request)
        visibles = institutions_visibles(self.request)
        if visibles is not None and institution.pk not in set(visibles):
            raise PermissionDenied("Vous ne pouvez configurer les alertes que de votre institution.")
        if ConfigurationAlerteSismique.objects.filter(institution=institution).exists():
            raise ValidationError("Une configuration d'alerte sismique existe déjà pour cette institution.")
        serializer.save(institution=institution, environment=get_active_environment(self.request))


class InterlocuteurAlertePCSViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Annuaire PARTAGÉ des interlocuteurs PCS/PICS -- voir docstring du modèle. PAS le patron
    `ConfigurationAlerteSismiqueViewSet` (FK unique vers une institution) : un même contact
    (ex: le SIDPC d'une préfecture) peut être rattaché par plusieurs institutions à la fois via
    `rattacher`/`detacher`, jamais par un PATCH direct sur `institutions` (voir leurs
    docstrings). Recherche par `?q=` sur `organisme` (jamais `nom`, chiffré donc non indexable
    pour une recherche floue -- même limite déjà actée pour Request/Offer), bornée par défaut
    au département de l'institution appelante pour qu'une commune ne tombe jamais par recherche
    sur un contact purement local d'une commune d'un autre département."""

    queryset = InterlocuteurAlertePCS.objects.select_related('utilisateur').prefetch_related('institutions').all()
    serializer_class = InterlocuteurAlertePCSSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'rattacher', 'detacher'):
            return [IsInstitutionalActor()]
        # Noms, téléphones et courriels d'astreinte : pas pour un compte citoyen (22/12/2026).
        return [IsInstitutionalActor()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institutions__id=institution_id)
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return qs
        # Les miens, et ceux de mon département : l'annuaire est partagé, pas national.
        from . import role_crise
        miennes = role_crise.institutions_de(self.request)
        departements = [d for d in Institution.objects.filter(pk__in=miennes).values_list('departement_code', flat=True) if d]
        return qs.filter(Q(institutions__in=miennes) | Q(departement_code__in=departements)).distinct()

    def _exiger_le_mien(self, interlocuteur):
        from . import role_crise
        if not administre(self.request, interlocuteur) and not interlocuteur.institutions.filter(
                pk__in=role_crise.institutions_de(self.request)).exists():
            raise PermissionDenied("Cette fiche est tenue par une autre collectivité : rattachez-la d'abord à la vôtre.")

    def perform_update(self, serializer):
        self._exiger_le_mien(serializer.instance)
        # Fiche partagée (23/12/2026) : l'amorçage rattache UNE fiche préfecture, SDIS… à toutes
        # les mairies du département ; une mairie qui la désactivait ou corrigeait son courriel
        # le faisait pour toutes. La modification porte sur une copie, propre à ses
        # collectivités ; les autres gardent la fiche d'origine.
        instance = serializer.instance
        if not est_administrateur_reel(self.request):
            from . import role_crise
            miennes = role_crise.institutions_de(self.request)
            if instance.institutions.exclude(pk__in=miennes).exists():
                mes = list(instance.institutions.filter(pk__in=miennes))
                copie = InterlocuteurAlertePCS.objects.get(pk=instance.pk)
                copie.pk = copie.id = uuid.uuid4()
                copie.cle_source = ""
                copie._state.adding = True
                copie.save()
                copie.institutions.add(*mes)
                instance.institutions.remove(*mes)
                serializer.instance = copie
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_le_mien(instance)
        # Fiche partagée : la supprimer la retirerait à toutes les autres collectivités.
        from . import role_crise
        miennes = role_crise.institutions_de(self.request)
        if not administre(self.request, instance) \
                and instance.institutions.exclude(pk__in=miennes).exists():
            instance.institutions.remove(*instance.institutions.filter(pk__in=miennes))
            return
        instance.delete()

    def list(self, request, *args, **kwargs):
        query = request.query_params.get('q', '').strip()
        if not query:
            return super().list(request, *args, **kwargs)

        queryset = self.filter_queryset(self.get_queryset()).filter(organisme__icontains=query)
        if get_effective_role(request) != UserRole.ADMINISTRATOR:
            try:
                institution = _resolve_institution_or_400(request)
            except ValidationError:
                institution = None
            if institution is not None and institution.departement_code:
                queryset = queryset.filter(departement_code=institution.departement_code)

        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return (
            self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)
        )

    def perform_create(self, serializer):
        institution_id = self.request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        # L'institution du payload n'était pas vérifiée (21/11/2026) : on pouvait inscrire un
        # interlocuteur dans l'annuaire de n'importe quelle collectivité.
        if institution is not None and not _appartient_a_institution(self.request, institution):
            raise PermissionDenied("Vous ne pouvez compléter que l'annuaire de votre institution.")
        if institution is None:
            institution = _resolve_institution_or_400(self.request)
        # Annuaire PCS/PICS -- réservé aux collectivités (même critère que ZoneViewSet/
        # PlanViewSet), pas aux services de l'État/associations qui ne déclarent jamais de crise.
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "L'annuaire d'alerte PCS/PICS est réservé aux mairies et intercommunalités."
            )
        interlocuteur = serializer.save(
            departement_code=institution.departement_code, environment=get_active_environment(self.request),
        )
        interlocuteur.institutions.add(institution)

    @action(detail=True, methods=['post'])
    def rattacher(self, request, pk=None):
        """Rattache l'institution appelante à un interlocuteur EXISTANT (trouvé via `?q=`) --
        jamais de doublon créé. Voir docstring de classe."""
        interlocuteur = self.get_object()
        institution = _resolve_institution_or_400(request)
        interlocuteur.institutions.add(institution)
        return Response(self.get_serializer(interlocuteur).data)

    @action(detail=True, methods=['post'])
    def detacher(self, request, pk=None):
        """Retire SEULEMENT l'institution appelante -- jamais le rattachement d'une autre
        institution. L'interlocuteur reste en base même si `institutions` devient vide (une
        autre commune pourra le retrouver/rattacher plus tard)."""
        interlocuteur = self.get_object()
        institution = _resolve_institution_or_400(request)
        interlocuteur.institutions.remove(institution)
        return Response(self.get_serializer(interlocuteur).data)


class RisqueMajeurTypeViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Catalogue partagé des types de risques majeurs -- même patron que CompetenceViewSet, mais
    création réservée aux acteurs institutionnels (contrairement à Competence/MaterielCatalogue,
    jamais consommé depuis un formulaire public) : une commune peut déclarer un risque jamais vu
    ailleurs (ex: "Incendie de forêt") sans attendre une mise à jour de l'app -- voir docstring
    du modèle, confirmé nécessaire en croisant 3 vrais PCS le 12/10."""

    queryset = RisqueMajeurType.objects.all()
    serializer_class = RisqueMajeurTypeSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsInstitutionalActor()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsAdministrateurReelOuLecture()]
        return [permissions.IsAuthenticated()]


class RisqueCommunalViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Ce qu'une institution déclare à propos d'un risque majeur -- même patron que
    ConfigurationAlerteSismiqueViewSet, mais plusieurs déclarations par institution (une par
    RisqueMajeurType, pas un seul réglage)."""

    queryset = RisqueCommunal.objects.select_related('institution', 'risque_type').all()
    serializer_class = RisqueCommunalSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        institution_id = self.request.query_params.get('institution')
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        # _resolve_institution_or_400 vérifie déjà que l'institution explicitement choisie dans
        # le payload appartient bien à l'appelant (ou qu'il est administrateur) -- un lookup
        # Institution.objects.filter(pk=...) non vérifié en amont aurait permis à n'importe quel
        # acteur institutionnel de déclarer un risque pour une commune qui n'est pas la sienne.
        institution = _resolve_institution_or_400(self.request)
        serializer.save(institution=institution, environment=get_active_environment(self.request))

    @action(detail=False, methods=["get"], url_path="suggestions-georisques")
    def suggestions_georisques(self, request):
        """Pistes de risques à déclarer pour la commune d'une institution, depuis l'API
        publique Géorisques (même source/cache que la Vue Ma Collectivité, voir
        geo_lookup.commune_risques) -- une simple liste de suggestions, jamais appliquée
        automatiquement : chaque suggestion est acceptée ou ignorée une à une côté front
        (RisqueMajeurType.create, qui dédoublonne par nom exact, puis RisqueCommunal.create)."""
        institution_id = request.query_params.get('institution')
        institution = None
        if institution_id:
            qs = Institution.objects.filter(pk=institution_id)
            if get_effective_role(request) != UserRole.ADMINISTRATOR:
                mes_institutions = ContactInstitution.objects.filter(
                    utilisateur=request.user, actif=True
                ).values_list('institution_id', flat=True)
                qs = qs.filter(id__in=mes_institutions)
            institution = qs.first()
        if institution is None:
            contact = ContactInstitution.objects.filter(
                utilisateur=request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not institution.commune_code:
            return Response(
                {"error": "Aucune commune associée à cette institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        force = request.query_params.get('force') == '1'
        risques_gaspar = commune_risques(institution.commune_code, force=force)
        deja_declares = {
            nom.strip().lower() for nom in
            RisqueCommunal.objects.filter(institution=institution).values_list('risque_type__nom', flat=True)
        }

        suggestions = []
        vus = set()
        for r in risques_gaspar:
            libelle = (r.get("libelle_risque_long") or "").strip()
            num_risque = r.get("num_risque") or ""
            # La nomenclature GASPAR mêle risques de premier niveau (ex: "11" Inondation) et
            # leurs sous-types détaillés (ex: "112" Par une crue à débordement lent de cours
            # d'eau) sous le même num_risque préfixé -- vérifié en direct sur une commune réelle
            # (SDIS 38) : 16 entrées pour seulement 7 risques de premier niveau. On ne garde que
            # le premier niveau (code à 2 chiffres), seul comparable à notre catalogue
            # RisqueMajeurType (ex: "Inondation", pas "Par ruissellement et coulée de boue").
            if len(num_risque) > 2 or not libelle or libelle.lower() in vus:
                continue
            vus.add(libelle.lower())
            suggestions.append({
                "num_risque": num_risque,
                "libelle": libelle,
                "deja_declare": libelle.lower() in deja_declares,
            })

        return Response({
            "suggestions": suggestions,
            "date_maj": commune_risques_date_maj(institution.commune_code),
        })


class TypeVulnerabiliteViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Catalogue partagé des catégories de vulnérabilité (voir TypeVulnerabilite.__doc__) --
    même patron que RisqueMajeurTypeViewSet : extensible par tout acteur institutionnel, un item
    non prévu peut être ajouté à la volée, dédoublonné par nom via TagLikeViewSetMixin."""

    queryset = TypeVulnerabilite.objects.all()
    serializer_class = TypeVulnerabiliteSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsInstitutionalActor()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsAdministrateurReelOuLecture()]
        return [permissions.IsAuthenticated()]


class PersonneVulnerableViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Registre communal des personnes vulnérables (voir PersonneVulnerable.__doc__) -- JAMAIS
    AllowAny (contrairement à HabitationViewSet) : donnée bien plus sensible, aucune lecture
    publique. Tout l'accès (lecture comme écriture) passe par core/vulnerabilites.py : réservé à
    la RCSC/aux RESPONSABLE désignés de la mairie compétente sur la commune, ou à une institution
    tierce avec une délégation de compétence active."""

    queryset = PersonneVulnerable.objects.select_related(
        'institution_declarante', 'zone', 'cree_par'
    ).prefetch_related('categories').all()
    serializer_class = PersonneVulnerableSerializer
    filterset_fields = ['commune_code', 'zone', 'actif']

    def get_permissions(self):
        return [IsInstitutionalActor()]

    def get_serializer(self, *args, **kwargs):
        """Toute fiche rendue est d'abord ouverte au coffre (core/coffre.py), en une demande pour
        la page entière, au nom de l'appelant. Un queryset est figé en liste : sans quoi le
        serializer le relirait en base, et rendrait des fiches restées scellées."""
        if args and not isinstance(args[0], (dict, str)):
            from . import coffre
            donnees = args[0]
            objets = [donnees] if isinstance(donnees, PersonneVulnerable) else list(donnees)
            coffre.ouvrir(objets, self.request, motif=f"Registre des personnes vulnérables : {self.action}")
            if not isinstance(donnees, PersonneVulnerable):
                args = (objets, *args[1:])
        return super().get_serializer(*args, **kwargs)

    def get_queryset(self):
        from .vulnerabilites import filter_personnes_vulnerables_queryset
        qs = super().get_queryset()
        if self.action == 'list':
            qs = _filter_actif(self.request, qs)
        return filter_personnes_vulnerables_queryset(self.request, qs)

    def _refuser_si_administrateur(self):
        """Écrire au registre est un acte de la collectivité, jamais de l'éditeur.

        Posé en tête de garde, et pas laissé au hasard de la chute des conditions : sans ce
        garde explicite, un administrateur sans rattachement se faisait renvoyer « aucune
        institution rattachée à votre compte », ce qui laissait croire à un défaut de
        configuration alors que c'est un refus de principe."""
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            raise PermissionDenied(
                "Le registre des personnes vulnérables est tenu par la collectivité, seule "
                "responsable de traitement : l'article R. 121-7 du CASF en réserve la tenue aux "
                "personnes nommément désignées par le maire. Un administrateur de la plateforme, "
                "sous-traitant au sens du RGPD, y a une lecture d'exploitation journalisée mais "
                "n'y inscrit, ne modifie et ne radie personne."
            )

    def _refuser_si_non_accede(self, commune_code):
        """Garde d'écriture, avec un refus qui dit LEQUEL des deux actes manque.

        Un 403 unique rendrait la page inexplicable : « vous n'êtes pas désigné, demandez-le au
        maire » et « il vous reste à signer votre engagement » appellent deux gestes différents,
        et le second est à un clic de l'utilisateur lui-même."""
        from .vulnerabilites import designation_en_place, engagement_secret_signe

        self._refuser_si_administrateur()
        if not designation_en_place(self.request, commune_code):
            raise PermissionDenied(
                "Vous n'êtes pas désigné pour tenir le registre des personnes vulnérables de "
                "cette commune. L'article R. 121-7 du CASF réserve cette tenue aux personnes "
                "nommément désignées par le maire — demandez votre habilitation à la mairie. "
                "Un administrateur de la plateforme ne peut pas inscrire à votre place : le "
                "registre appartient à la collectivité."
            )
        if not engagement_secret_signe(self.request.user):
            raise PermissionDenied(
                "Vous devez d'abord signer votre engagement au secret professionnel pour "
                "accéder au registre. Rendez-vous sur la page du registre : l'engagement vous "
                "sera présenté."
            )

    def _institution_declarante_or_400(self):
        # Volontairement `request.user.institution` (FK direct, le rattachement AUT_LOCALE/
        # "Vue Ma Collectivité") et PAS _resolve_institution_or_400 (basé sur ContactInstitution,
        # un mécanisme distinct et non synchronisé) -- c'est cette même source que
        # core/vulnerabilites.py utilise pour TOUT le contrôle d'accès (institution_accede_
        # commune), institution déclarante et institution vérifiée pour l'accès doivent être
        # la même, sous peine d'enregistrer une fiche pour une institution différente de celle
        # qui vient d'être validée.
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            raise ValidationError(
                {"institution": "Aucune institution rattachée à votre compte."}
            )
        return institution

    def perform_create(self, serializer):
        # Le refus de principe AVANT la resolution de l'institution : un administrateur n'a pas
        # a s'entendre dire qu'il lui manque un rattachement.
        self._refuser_si_administrateur()
        institution = self._institution_declarante_or_400()
        commune_code = serializer.validated_data.get('commune_code') or institution.commune_code
        self._refuser_si_non_accede(commune_code)
        self._verifier_zone(serializer, institution)
        self._verifier_adresse_rattachee(serializer, commune_code)
        personne = serializer.save(
            environment=get_active_environment(self.request),
            institution_declarante=institution,
            commune_code=commune_code,
            cree_par=self.request.user,
        )
        self._rattacher_si_exacte(personne)
        audit_log(
            request=self.request, action_code="CREATION", objet_type="PersonneVulnerable",
            objet_id=personne.id, commentaire="Recensement personne vulnérable",
        )

    @staticmethod
    def _rattacher_si_exacte(personne):
        """À l'écriture, le backend a l'adresse en clair : si elle est mot pour mot une adresse
        du relevé de la commune, la fiche y est rattachée tout de suite. La carte et la
        simulation d'inondation situent ensuite la fiche par ce lien, sans rien ouvrir au coffre."""
        from . import coffre
        from .rattachement_adresses import cle_d_adresse, Releve
        adresse = personne.__dict__.get("adresse")
        if personne.adresse_ban_id or not adresse or isinstance(adresse, coffre.Scelle):
            return
        releve = Releve(personne.commune_code, personne.environment)
        trouvee = releve.par_cle.get(cle_d_adresse(adresse)) if releve.disponible else None
        if trouvee is not None and trouvee.ban_id:
            personne.adresse_ban_id = trouvee.ban_id
            personne.save(update_fields=["adresse_ban_id"])

    def _verifier_adresse_rattachee(self, serializer, commune_code):
        """Un lien vers une adresse ne s'enregistre que s'il désigne une adresse du relevé de la
        commune : on ne garde pas un identifiant qu'on ne saura jamais relire."""
        ban_id = serializer.validated_data.get("adresse_ban_id")
        if not ban_id:
            return
        from .models import AdresseSimuleeInondation
        if not AdresseSimuleeInondation.objects.filter(
                commune_code=commune_code, ban_id=ban_id, environment=get_active_environment(self.request)).exists():
            raise ValidationError({"adresse_ban_id": "Cette adresse n'est pas dans le relevé de la commune."})

    def _commune_demandee(self, request):
        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code") or request.data.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        return commune_code

    @action(detail=False, methods=["get"], url_path="adresses")
    def adresses(self, request):
        """GET /api/personnes-vulnerables/adresses/?q= -- les adresses de la commune qui
        correspondent à ce que l'agent tape, cherchées dans le relevé local (Base Adresse
        Nationale rapatriée par la simulation d'inondation). Rien de ce qui est tapé ici ne
        sort du serveur : c'est l'adresse d'une personne vulnérable."""
        from .rattachement_adresses import Releve

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        releve = Releve(commune_code, get_active_environment(request))
        return Response({
            "releve_disponible": releve.disponible,
            "adresses": [{"ban_id": a.ban_id, "adresse": a.adresse}
                         for a in releve.chercher(request.query_params.get("q", "")) if a.ban_id],
        })

    @action(detail=False, methods=["post"], url_path="relever-adresses")
    def relever_adresses(self, request):
        """POST /api/personnes-vulnerables/relever-adresses/ -- demande le relevé des adresses de
        la commune auprès de la Base Adresse Nationale, sans simulation d'inondation : pour
        rattacher les fiches là où le risque n'est pas l'eau. En tâche de fond ; seul le code de
        la commune part."""
        from .tasks import relever_adresses_commune_task

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        relever_adresses_commune_task.delay(commune_code, get_active_environment(request))
        return Response({"demande": True}, status=202)

    @action(detail=False, methods=["get"], url_path="rattachement")
    def rattachement(self, request):
        """GET /api/personnes-vulnerables/rattachement/ -- où en est le rattachement des fiches
        aux adresses de la commune, et ce qu'on propose pour celles qui ne le sont pas."""
        from .rattachement_adresses import Releve, etat_du_rattachement

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        environment = get_active_environment(request)
        releve = Releve(commune_code, environment)
        from . import coffre
        from .rattachement_adresses import non_rattachees
        coffre.ouvrir(non_rattachees(personnes, releve), request, motif="Registre : rattachement aux adresses",
                      champs=["nom", "prenom", "adresse"])
        etat = etat_du_rattachement(personnes, releve)
        etat["releve_demande"] = False
        if not releve.disponible:
            from .rattachement_adresses import demander_le_releve
            etat["releve_demande"] = demander_le_releve(commune_code, environment)
        return Response(etat)

    @action(detail=True, methods=["post"], url_path="rattacher")
    def rattacher(self, request, pk=None):
        """POST /api/personnes-vulnerables/<id>/rattacher/ {ban_id} -- rattache la fiche à une
        adresse du relevé de sa commune ; `ban_id` vide la détache. Le texte de l'adresse saisi
        par l'agent n'est pas réécrit : c'est lui qui a parlé à la personne."""
        from .models import AdresseSimuleeInondation

        personne = self.get_object()
        self._refuser_si_non_accede(personne.commune_code)
        ban_id = (request.data.get("ban_id") or "").strip()
        if ban_id and not AdresseSimuleeInondation.objects.filter(
                commune_code=personne.commune_code, ban_id=ban_id, environment=personne.environment).exists():
            raise ValidationError({"ban_id": "Cette adresse n'est pas dans le relevé de la commune."})
        personne.adresse_ban_id = ban_id or None
        personne.save(update_fields=["adresse_ban_id", "date_maj"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="PersonneVulnerable", objet_id=personne.id,
                  commentaire="Fiche rattachée à une adresse de la commune" if ban_id else "Fiche détachée de son adresse")
        return Response(self.get_serializer(personne).data)

    @action(detail=False, methods=["post"], url_path="rattacher-exactes")
    def rattacher_exactes(self, request):
        """POST /api/personnes-vulnerables/rattacher-exactes/ -- rattache d'un coup toutes les
        fiches dont l'adresse est, mot pour mot, une adresse du relevé. Les ressemblances, elles,
        se valident une à une : c'est une personne qu'on situe."""
        from .rattachement_adresses import Releve, etat_du_rattachement

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        releve = Releve(commune_code, get_active_environment(request))
        personnes = {str(p.id): p for p in self.get_queryset().filter(commune_code=commune_code, actif=True)}
        from . import coffre
        from .rattachement_adresses import non_rattachees
        coffre.ouvrir(non_rattachees(personnes.values(), releve), request,
                      motif="Registre : rattachement des correspondances exactes", champs=["nom", "prenom", "adresse"])
        faites = []
        for fiche in etat_du_rattachement(personnes.values(), releve)["a_rattacher"]:
            if fiche["propositions"] and fiche["propositions"][0]["exacte"]:
                personne = personnes[fiche["id"]]
                personne.adresse_ban_id = fiche["propositions"][0]["ban_id"]
                personne.save(update_fields=["adresse_ban_id", "date_maj"])
                faites.append(personne.id)
        if faites:
            audit_log(request=request, action_code="MODIFICATION", objet_type="PersonneVulnerable", objet_id=None,
                      exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=faites,
                      commentaire=f"{len(faites)} fiche(s) rattachée(s) à leur adresse (correspondance exacte), commune {commune_code}")
        # Les fiches déjà en mémoire, déjà ouvertes : relire la base les rendrait scellées.
        return Response(etat_du_rattachement(list(personnes.values()), releve)
                        | {"rattachees_a_l_instant": len(faites)})

    def _verifier_zone(self, serializer, institution):
        """Le quartier d'une fiche est une zone de l'institution qui la déclare (23/12/2026)."""
        zone = serializer.validated_data.get('zone')
        if zone is not None and institution is not None and zone.institution_id != institution.id:
            raise ValidationError({"zone": "Ce quartier n'est pas une zone de votre collectivité."})

    def perform_update(self, serializer):
        self._refuser_si_non_accede(serializer.instance.commune_code)
        # La commune d'une fiche ne change pas par une modification (23/12/2026) : elle passait
        # dans le registre d'une autre commune, que la garde ci-dessus ne regardait pas.
        nouvelle = serializer.validated_data.get('commune_code')
        if nouvelle and nouvelle != serializer.instance.commune_code:
            raise ValidationError({"commune_code": (
                "La commune d'une fiche ne se modifie pas : radiez-la et recensez la personne "
                "dans le registre de sa nouvelle commune.")})
        self._verifier_zone(serializer, serializer.instance.institution_declarante)
        self._verifier_adresse_rattachee(serializer, serializer.instance.commune_code)
        serializer.save()
        if "adresse" in serializer.validated_data and "adresse_ban_id" not in serializer.validated_data:
            serializer.instance.adresse_ban_id = None   # nouvelle adresse : l'ancien lien ne vaut plus
            serializer.instance.save(update_fields=["adresse_ban_id"])
        self._rattacher_si_exacte(serializer.instance)
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="PersonneVulnerable",
            objet_id=serializer.instance.id, commentaire="Modification fiche personne vulnérable",
        )

    def perform_destroy(self, instance):
        # Radiation = désactivation, jamais suppression physique d'une donnée sensible (même
        # patron que RisqueCommunal.actif).
        self._refuser_si_non_accede(instance.commune_code)
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="PersonneVulnerable",
            objet_id=instance.id, commentaire="Radiation personne vulnérable",
        )


    @action(detail=False, methods=["get"], url_path="exposition")
    def exposition(self, request):
        """GET /api/personnes-vulnerables/exposition/ -- pour chaque fiche de la commune, le
        niveau d'eau qui atteint son adresse d'après la simulation d'inondation. Réservé aux
        personnes habilitées, comme toute lecture nominative du registre. `seuils` : identifiant
        de fiche -> niveau en mètres, ou `null` si l'adresse reste au sec ; une fiche absente
        n'a pas pu être située."""
        from .enjeux_exposes import seuils_du_registre

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        self._refuser_si_administrateur()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        self._refuser_si_non_accede(commune_code)
        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        from . import coffre
        from .rattachement_adresses import Releve, degats_constates, non_rattachees
        coffre.ouvrir(non_rattachees(personnes, Releve(commune_code, get_active_environment(request))), request,
                      motif="Registre : exposition à l'inondation", champs=["adresse"])
        seuils = seuils_du_registre(personnes, commune_code, get_active_environment(request))
        degats = degats_constates(personnes, Releve(commune_code, get_active_environment(request)), get_active_environment(request))
        return Response({
            "seuils": {str(identifiant): seuil for identifiant, seuil in seuils.items()},
            # Ce qui a été constaté à l'adresse de la fiche pendant une crise (estimation des dégâts).
            "degats": {str(identifiant): etat for identifiant, etat in degats.items()},
            "non_situees": len(personnes) - len(seuils),
        })

    @action(detail=False, methods=["get"], url_path="secteurs")
    def secteurs(self, request):
        """GET /api/personnes-vulnerables/secteurs/ -- pour la carte : un cercle par personne
        vulnérable, jamais un point (voir core/secteurs_vulnerables.py).

        Ouvert à TOUS les acteurs institutionnels (décision de Sylvain, 16/11/2026) : une équipe
        sur le terrain doit savoir qu'il y a quelqu'un à aller voir par ici, sans être habilitée
        à lire le registre. C'est possible parce que la réponse ne contient rien du registre :
        des cercles sans propriété, décalés du domicile, élargis en habitat isolé, et un libellé
        fixe. Aucune lecture anonyme pour autant (permission de la vue). Le registre lui-même
        -- noms, adresses, besoins -- reste réservé aux personnes désignées par le maire.

        D'où le queryset pris à la source et non `get_queryset()`, qui ne rend les fiches qu'aux
        personnes habilitées. Chaque consultation est inscrite à la main courante, avec les
        identifiants des fiches montrées et rien de leur contenu."""
        from . import secteurs_vulnerables

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        if not _commune_consultable_pour_secteurs(request, commune_code):
            # Le paramètre était libre (21/11/2026) : n'importe quel acteur obtenait les cercles
            # de n'importe quelle commune. Désormais : son périmètre (sa zone, les communes que
            # lui ouvre une crise ou une convention) et les délégations de gestion où il agit.
            raise PermissionDenied("Cette commune n'est pas dans votre périmètre.")

        environment = get_active_environment(request)
        personnes = list(PersonneVulnerable.objects.filter(
            commune_code=commune_code, actif=True, environment=environment))
        resultat = secteurs_vulnerables.secteurs(personnes, commune_code, environment, request)
        fiches = resultat.pop("_fiches")
        # Aucune adresse connue : le relevé simple est demandé ici, pour sa propre commune
        # seulement. Les secteurs ne dépendent pas d'une simulation d'inondation.
        resultat["releve_demande"] = False
        if not resultat["releve_disponible"] and commune_code == getattr(institution, "commune_code", None):
            from .rattachement_adresses import demander_le_releve
            resultat["releve_demande"] = demander_le_releve(commune_code, environment)
        audit_log(
            request=request, action_code="LECTURE", objet_type="PersonneVulnerable", objet_id=None,
            exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=fiches,
            commentaire=f"Carte : secteurs des personnes vulnérables, commune {commune_code} : "
                        f"{resultat['situees']} cercle(s), {resultat['non_situees']} fiche(s) non située(s)",
        )
        return Response(resultat)

    @action(detail=False, methods=["get"], url_path="pdf")
    def pdf(self, request):
        """GET /api/personnes-vulnerables/pdf/ -- le registre d'une commune, à imprimer.

        C'est l'annexe nominative du plan communal de sauvegarde. Elle se sort d'ici et de
        nulle part ailleurs, par quelqu'un qui pourrait aussi y inscrire : désigné par le maire
        (ou par délégation de compétence) ET engagé au secret. La garde est celle de l'écriture,
        pas celle de la lecture, pour une raison précise : l'administrateur de la plateforme lit
        le registre pour l'exploiter, mais sortir sur papier la liste des personnes vulnérables
        d'une commune n'est pas un acte d'exploitation -- c'est un acte de la collectivité.

        Rien n'est stocké (voir core/registre_vulnerables_pdf.py). L'édition est inscrite à la
        main courante avec les identifiants des fiches et leur nombre, jamais leur contenu."""
        from .registre_vulnerables_pdf import generer_pdf_registre, lignes_du_registre, nombre_de_fiches

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        self._refuser_si_administrateur()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune dont vous éditez le registre."})
        self._refuser_si_non_accede(commune_code)

        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        from . import coffre
        coffre.ouvrir(personnes, request, motif="Registre : édition PDF")
        # Le niveau d'eau qui atteint chaque adresse, d'après la simulation (hypothèse) : qui
        # tient le registre doit savoir chez qui aller en premier quand l'eau monte.
        from .enjeux_exposes import seuils_du_registre
        seuils = seuils_du_registre(personnes, commune_code, get_active_environment(request))
        for personne in personnes:
            personne.seuil_inondation = seuils.get(personne.id, "inconnu")
        groupes = lignes_du_registre(personnes)
        commune = Commune.objects.filter(code=commune_code).values_list("nom", flat=True).first()
        libelle = f"{commune} ({commune_code})" if commune else f"commune {commune_code}"
        pdf = generer_pdf_registre(
            groupes, commune=libelle,
            edite_par=nom_affichable(request.user, request) or request.user.username,
        )

        audit_log(
            request=request, action_code="EXPORT", objet_type="PersonneVulnerable", objet_id=None,
            exposition=AuditLog.Exposition.EXPORT, objets_ids=[p.id for p in personnes],
            commentaire=f"Édition PDF du registre des personnes vulnérables, commune {commune_code} : "
                        f"{nombre_de_fiches(groupes)} fiche(s)",
        )

        reponse = HttpResponse(pdf, content_type="application/pdf")
        reponse["Content-Disposition"] = f'attachment; filename="registre-personnes-vulnerables-{commune_code}.pdf"'
        return reponse


class HabilitationRegistreVulnerablesViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Désignations nominatives au registre des personnes vulnérables (art. R. 121-7 du CASF).

    Deux actes y vivent, séparés exprès :

    - **Désigner** (`create`, `retirer`) : acte de la collectivité. Le désignant déclare sa
      qualité — maire, adjoint, ou agent habilité par le maire — et l'atteste sur l'honneur. La
      plateforme ne peut pas vérifier qu'un compte est bien celui du maire ; l'attestation est
      précisément le mécanisme qui fait porter la responsabilité de cette déclaration sur son
      auteur, nommément et horodatée.
    - **S'engager** (`signer-engagement`) : acte personnel du désigné, qui s'oblige au secret
      professionnel. Tant qu'il n'est pas pris, la désignation n'ouvre aucune fiche.

    `mon-etat` est l'unique source de ces informations pour le front : le texte de l'engagement
    et le rappel du bandeau viennent du serveur et non du code de la page, parce qu'un texte
    juridique signé doit avoir une version et une seule origine."""

    queryset = HabilitationRegistreVulnerables.objects.select_related(
        'institution', 'utilisateur', 'accordee_par', 'retiree_par'
    ).all()
    serializer_class = HabilitationRegistreVulnerablesSerializer
    filterset_fields = ['institution', 'utilisateur', 'actif']

    def get_permissions(self):
        return [IsInstitutionalActor()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if admin_sans_filtre(self.request, self):
            return qs
        institution = institution_regardee(self.request)
        # Chacun voit sa propre désignation ; les membres de la collectivité voient celles de
        # leur collectivité. Savoir qui tient le registre n'est pas une donnée du registre :
        # c'est l'organisation interne de la mairie, et R. 121-2 lui impose déjà d'informer ses
        # habitants de l'existence du dispositif.
        filtre = Q(utilisateur=user)
        if institution is not None:
            filtre |= Q(institution=institution)
        return qs.filter(filtre)

    #: Se désigner soi-même n'est admis qu'au maire et à ses adjoints : eux détiennent la
    #: compétence, et sans cela une commune qui démarre n'aurait personne pour ouvrir le
    #: registre (le premier compte de la mairie est celui du maire ou d'un adjoint). Un agent,
    #: lui, doit avoir été désigné par quelqu'un d'autre — c'est tout l'objet de R. 121-7.
    QUALITES_AUTO_DESIGNATION = {QualiteDesignataire.MAIRE, QualiteDesignataire.ADJOINT}

    VALEURS_VRAIES = {True, 1, "true", "True", "1", "on", "oui"}

    def _collectivite_du_designant(self):
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            raise ValidationError(
                {"institution": "Aucune collectivité rattachée à votre compte : impossible de "
                                "désigner pour le registre d'une commune."}
            )
        if get_effective_role(self.request) != UserRole.LOCAL_AUTHORITY:
            raise PermissionDenied(
                "Seule la collectivité détentrice du registre peut désigner qui le tient "
                "(art. R. 121-7 du CASF). Un administrateur de la plateforme, qui n'est que "
                "sous-traitant au sens du RGPD, ne peut pas se substituer au maire."
            )
        from .vulnerabilites import detient_le_registre
        if not detient_le_registre(institution):
            # Avoir son siège dans la commune ne fait pas d'une institution la détentrice de son
            # registre (22/12/2026) : seuls la mairie, son CCAS ou son CIAS désignent.
            raise PermissionDenied(
                "Le registre des personnes vulnérables est tenu par la mairie, son CCAS ou son "
                "CIAS (art. R. 121-7 du CASF) : votre institution ne peut pas désigner qui le tient.")
        from .delegation_gestion import contexte_delegue
        if contexte_delegue(self.request) is not None:
            # Une AASC qui agit pour la mairie n'est pas « la collectivité » au sens de
            # R. 121-7 : elle ne peut ni se désigner ni désigner quelqu'un pour le registre.
            raise PermissionDenied(
                "Le registre des personnes vulnérables n'est pas compris dans la délégation de "
                "gestion : seuls le maire ou les agents qu'il désigne peuvent désigner qui le tient.")
        return institution

    def _qualite_et_attestation(self):
        qualite = (self.request.data.get('qualite_accordant') or '').strip().upper()
        if qualite not in QualiteDesignataire.values:
            raise ValidationError({"qualite_accordant": (
                "Précisez à quel titre vous désignez : maire, adjoint au maire, ou personnel de "
                "mairie habilité par le maire à désigner."
            )})
        if self.request.data.get('attestation_accordant') not in self.VALEURS_VRAIES:
            raise ValidationError({"attestation_accordant": (
                "La désignation suppose que vous certifiiez sur l'honneur votre qualité et "
                "votre droit de désigner pour le registre communal (art. R. 121-7 du CASF)."
            )})
        return qualite

    def perform_create(self, serializer):
        institution = self._collectivite_du_designant()
        qualite = self._qualite_et_attestation()
        designe = serializer.validated_data.get('utilisateur')

        if designe is None:
            raise ValidationError({"utilisateur": "Indiquez la personne que vous désignez."})
        # R. 121-7 ne permet de désigner que des agents de la commune, de son CCAS ou de son
        # CIAS : un compte extérieur passe par une délégation de compétence à son institution,
        # pas par une désignation individuelle.
        # Un rattachement actif à la collectivité, et pas seulement son contexte de travail
        # (23/12/2026) : le cadre d'une association qui gère la commune par délégation bascule
        # son contexte sur la mairie, et passait pour un agent.
        from .delegation_gestion import est_delegue
        if not (ContactInstitution.objects.filter(utilisateur=designe, institution=institution, actif=True).exists()
                or (designe.institution_id == institution.id and not est_delegue(designe, institution))):
            raise ValidationError({"utilisateur": (
                "Cette personne n'est pas rattachée à votre collectivité. Une institution "
                "extérieure accède au registre par une délégation de compétence, pas par une "
                "désignation nominative."
            )})
        if designe.id == self.request.user.id and qualite not in self.QUALITES_AUTO_DESIGNATION:
            raise ValidationError({"utilisateur": (
                "Un agent ne peut pas se désigner lui-même : l'habilitation doit émaner du "
                "maire ou d'un adjoint. Demandez-lui de vous désigner."
            )})
        if HabilitationRegistreVulnerables.objects.filter(
            institution=institution, utilisateur=designe, actif=True,
        ).exists():
            raise ValidationError({"utilisateur": (
                "Cette personne est déjà habilitée pour cette collectivité."
            )})

        habilitation = serializer.save(
            environment=get_active_environment(self.request),
            institution=institution,
            accordee_par=self.request.user,
            qualite_accordant=qualite,
            attestation_accordant=True,
        )
        audit_log(
            request=self.request, action_code="HABILITATION_REGISTRE",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire=(
                f"Désignation de {designe.username} au registre des personnes vulnérables, "
                f"attestée sur l'honneur au titre : {habilitation.get_qualite_accordant_display()}"
            ),
        )

    def perform_update(self, serializer):
        # Seuls la fonction et l'échéance se modifient : tout ce qui constate l'acte est en
        # lecture seule côté sérialiseur, et le retrait a son action dédiée.
        self._collectivite_du_designant()
        if serializer.instance.institution_id != getattr(self.request.user, 'institution_id', None):
            raise PermissionDenied("Cette désignation n'est pas celle de votre collectivité.")
        habilitation = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire="Modification d'une habilitation au registre des personnes vulnérables",
        )

    def perform_destroy(self, instance):
        raise PermissionDenied(
            "Une habilitation ne se supprime pas : elle se retire, avec son motif, pour qu'on "
            "puisse toujours établir qui avait accès au registre à une date donnée. Utilisez "
            "l'action « retirer »."
        )

    @action(detail=True, methods=['post'], url_path='retirer')
    def retirer(self, request, pk=None):
        """Retrait d'une habilitation — jamais une suppression : la trace de qui a été habilité,
        par qui et jusqu'à quand est ce qui permet de répondre, un an plus tard, à « qui avait
        accès au registre le jour de la canicule ? »."""
        habilitation = self.get_object()
        institution = self._collectivite_du_designant()
        if habilitation.institution_id != institution.id:
            raise PermissionDenied("Cette désignation n'est pas celle de votre collectivité.")
        motif = (request.data.get('motif') or '').strip()
        if not motif:
            return Response(
                {"motif": "Indiquez pourquoi l'habilitation est retirée (départ, changement de "
                          "fonction, fin de mission...)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not habilitation.actif:
            return Response(
                {"detail": "Cette habilitation est déjà retirée."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        habilitation.actif = False
        habilitation.retiree_par = request.user
        habilitation.date_retrait = timezone.now()
        habilitation.motif_retrait = motif
        habilitation.save(update_fields=['actif', 'retiree_par', 'date_retrait', 'motif_retrait'])
        audit_log(
            request=request, action_code="HABILITATION_REGISTRE",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire=f"Retrait de l'habilitation de {habilitation.utilisateur.username} : {motif}",
        )
        return Response(self.get_serializer(habilitation).data)

    @action(detail=False, methods=['get'], url_path='candidats')
    def candidats(self, request):
        """Personnes désignables, dans l'ordre où il est utile de les voir.

        **La source est volontairement `User.institution` (la FK) et non ContactInstitution.**
        Les deux mécanismes de rattachement coexistent et ne sont pas synchronisés (voir
        UserViewSet.get_queryset et PersonneVulnerableViewSet._institution_declarante_or_400) ;
        or c'est la FK qui gouverne TOUT le contrôle d'accès au registre. Proposer des candidats
        venus de l'autre relation fabriquerait des habilitations mortes : prononcées, affichées
        comme actives, et n'ouvrant jamais aucune fiche.

        Les membres de la RCSC et les RESPONSABLE remontent en tête : ce sont eux qu'un maire
        cherche en premier, sans que cette appartenance ouvre quoi que ce soit par elle-même."""
        from .vulnerabilites import utilisateur_a_acces_rcsc

        institution = self._collectivite_du_designant()
        deja = set(
            HabilitationRegistreVulnerables.objects
            .filter(institution=institution, actif=True)
            .values_list('utilisateur_id', flat=True)
        )
        lignes = []
        from .recherche_chiffree import trier
        # Les agents rattachés, pas les délégués de gestion basculés sur la mairie (23/12/2026).
        from .delegation_gestion import est_delegue
        membres = set(ContactInstitution.objects.filter(institution=institution, actif=True)
                      .values_list('utilisateur_id', flat=True))
        agents = [u for u in User.objects.filter(Q(pk__in=membres) | Q(institution=institution), is_active=True)
                  if u.pk in membres or not est_delegue(u, institution)]
        for user in trier(agents, 'last_name', 'first_name', 'username'):
            lignes.append({
                "id": str(user.id),
                "nom": nom_affichable(user, request) or user.username,
                "email": user.email,
                "deja_habilite": user.id in deja,
                "rcsc": utilisateur_a_acces_rcsc(user, institution),
            })
        lignes.sort(key=lambda l: (l["deja_habilite"], not l["rcsc"], l["nom"].lower()))
        return Response(lignes)

    @action(detail=False, methods=['get'], url_path='mon-etat')
    def mon_etat(self, request):
        """Tout ce que la page du registre doit savoir avant d'afficher quoi que ce soit :
        suis-je désigné, me reste-t-il à signer, puis-je désigner, et quels textes afficher."""
        from .vulnerabilites import (
            RAPPEL_SECRET_BANDEAU,
            TEXTE_ENGAGEMENT_SECRET,
            engagement_secret_signe,
            habilitation_active,
        )

        user = request.user
        institution = getattr(user, 'institution', None)
        role = get_effective_role(request)
        habilitation = habilitation_active(user, institution, get_active_environment(request))
        signe = engagement_secret_signe(user)

        # Un administrateur n'est jamais désigné : il lit pour l'exploitation et le support, et
        # n'écrit pas (voir core/vulnerabilites.py). On le lui dit explicitement plutôt que de
        # le laisser buter sur un 403 au premier enregistrement.
        administrateur = role == UserRole.ADMINISTRATOR
        a_un_titre = administrateur or habilitation is not None or (
            institution is not None and _delegation_registre_active(institution, get_active_environment(request))
        )

        return Response({
            "institution": str(institution.id) if institution else None,
            "institution_nom": institution.nom if institution else None,
            "habilitation": (
                self.get_serializer(habilitation).data if habilitation else None
            ),
            "a_un_titre": a_un_titre,
            "lecture_seule_administrateur": administrateur,
            "engagement_signe": signe,
            "engagement_a_signer": a_un_titre and not signe,
            "engagement_signe_le": user.engagement_secret_registre_le,
            "engagement_version_signee": user.engagement_secret_registre_version or None,
            "engagement_version_courante": VERSION_ENGAGEMENT_SECRET_REGISTRE,
            "texte_engagement": TEXTE_ENGAGEMENT_SECRET,
            "rappel_bandeau": RAPPEL_SECRET_BANDEAU,
            "peut_designer": role == UserRole.LOCAL_AUTHORITY and institution is not None,
        })

    @action(detail=False, methods=['post'], url_path='signer-engagement')
    def signer_engagement(self, request):
        """Signature de l'engagement au secret professionnel, par le désigné lui-même.

        Refusée à qui n'a aucun titre d'accès : une signature qui n'engage personne sur rien
        encombrerait le journal et laisserait croire à une habilitation."""
        from .vulnerabilites import engagement_secret_signe, habilitation_active

        user = request.user
        institution = getattr(user, 'institution', None)
        administrateur = get_effective_role(request) == UserRole.ADMINISTRATOR
        a_un_titre = administrateur or habilitation_active(user, institution, get_active_environment(request)) is not None or (
            institution is not None and _delegation_registre_active(institution, get_active_environment(request))
        )
        if not a_un_titre:
            raise PermissionDenied(
                "Vous n'avez pas de titre d'accès au registre : il n'y a rien à signer. "
                "Demandez d'abord votre habilitation au maire."
            )
        if request.data.get('accepte') not in self.VALEURS_VRAIES:
            return Response(
                {"accepte": "L'engagement doit être accepté explicitement."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.engagement_secret_registre_le = timezone.now()
        user.engagement_secret_registre_version = VERSION_ENGAGEMENT_SECRET_REGISTRE
        user.save(update_fields=[
            'engagement_secret_registre_le', 'engagement_secret_registre_version',
        ])
        audit_log(
            request=request, action_code="ENGAGEMENT_SECRET", objet_type="User",
            objet_id=user.id,
            commentaire=(
                "Engagement au secret professionnel sur le registre des personnes vulnérables "
                f"(version {VERSION_ENGAGEMENT_SECRET_REGISTRE})"
            ),
        )
        return Response({
            "engagement_signe": engagement_secret_signe(user),
            "engagement_signe_le": user.engagement_secret_registre_le,
            "engagement_version_signee": user.engagement_secret_registre_version,
        })


def _delegation_registre_active(institution, environment=None) -> bool:
    """Une délégation de compétence « Recensement personnes vulnérables » vit-elle sur cette
    institution ? Sans viser une commune : sert seulement à savoir si la personne a un titre
    qui justifie de lui faire signer l'engagement."""
    from .vulnerabilites import NOM_COMPETENCE_VULNERABILITES

    from .vulnerabilites import _dans_la_zone
    return _dans_la_zone(DelegationCompetence.objects.filter(
        institution_cible=institution,
        competence__nom=NOM_COMPETENCE_VULNERABILITES,
        active=True,
    ), environment).filter(Q(date_fin__isnull=True) | Q(date_fin__gt=timezone.now())).exists()


class NotificationAlertePCSViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Checklist/suivi d'alerte PCS/PICS -- lecture + deux actions, jamais de création/
    modification directe (les lignes sont créées par core.alertes_pcs.preparer_checklist_pcs,
    voir CrisisViewSet.perform_create)."""

    queryset = NotificationAlertePCS.objects.select_related('interlocuteur', 'crise', 'confirme_par').all()
    serializer_class = NotificationAlertePCSSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        # 15/12/2026 : toute association lisait (et pouvait déclencher) la liste d'alerte PCS de
        # n'importe quelle commune. Seules les institutions qui portent l'annuaire la voient.
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR:
            from . import role_crise
            qs = qs.filter(interlocuteur__institutions__in=role_crise.institutions_de(self.request)).distinct()
        crise_id = self.request.query_params.get('crise')
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        return qs

    @action(detail=True, methods=['post'])
    def confirmer(self, request, pk=None):
        """La mairie coche "prévenu" à la main -- typiquement après un appel téléphonique
        (canal TELEPHONE/SMS/API_TIERCE, ou un contact email/Matrix finalement relancé par
        téléphone). Distinct de CONFIRME_PAR_CONTACT (voir AccuserReceptionAlertePCSPublicView)."""
        notification = self.get_object()
        notification.statut = StatutNotificationPCS.CONFIRME_MANUEL
        notification.confirme_par = request.user
        notification.date_confirmation = timezone.now()
        notification.save(update_fields=['statut', 'confirme_par', 'date_confirmation'])
        return Response(self.get_serializer(notification).data)

    @action(detail=False, methods=['post'])
    def envoyer_lot(self, request):
        """Envoi explicite (email/Matrix), déclenché par l'utilisateur après relecture --
        jamais automatique à la déclaration de la crise (voir core.alertes_pcs). Le message est
        celui fourni ici, choisi/modifié "pour cette fois uniquement" -- jamais persisté comme
        nouveau modèle par défaut ailleurs."""
        crise_id = request.data.get('crise')
        notification_ids = request.data.get('notification_ids') or []
        message = (request.data.get('message') or '').strip()
        if not crise_id or not notification_ids or not message:
            return Response(
                {"detail": "crise, notification_ids et message sont requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notifications = list(self.get_queryset().filter(crise_id=crise_id, id__in=notification_ids))
        traitees = envoyer_notifications(request, notifications, message)
        return Response({
            "traitees": traitees,
            "notifications": self.get_serializer(notifications, many=True).data,
        })


class SecteurRechercheViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Secteurs de recherche (méthode SAR) d'une RecherchePersonne -- voir docstring du modèle.
    Visibilité alignée sur RecherchePersonneViewSet.list/retrieve (institutionnel uniquement) :
    les assignations d'équipe par secteur ne doivent pas être visibles par un simple
    déposant."""

    queryset = SecteurRecherche.objects.select_related('equipe', 'recherche_personne').all()
    serializer_class = SecteurRechercheSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        recherche_id = self.request.query_params.get('recherche_personne')
        if recherche_id:
            qs = qs.filter(recherche_personne_id=recherche_id)
        return qs

    def perform_create(self, serializer):
        serializer.save(environment=get_active_environment(self.request))


def _notifier_activation_plan_destinataire(request, user, titre, message, crise):
    Notification.objects.create(
        utilisateur=user, titre=titre, message=message, crise=crise, environment=crise.environment,
    )
    if user.email:
        try:
            send_mail_env_aware(
                request, subject=titre, message=message, from_email=None,
                recipient_list=[user.email], fail_silently=True,
            )
        except Exception as e:
            print(f"Erreur envoi email activation plan : {e}")


def _notifier_activation_plan(request, crise, equipes, points):
    """Notification + email à chaque responsable concerné (leader/régulateur d'une équipe
    activée, responsable(s) d'un point activé) — PlanViewSet.activer n'écrivait jusqu'ici qu'un
    audit_log, sans notifier personne des moyens effectivement mobilisés sur la crise."""
    titre = f"Plan activé sur la crise « {crise.name} »"

    for team in equipes:
        message = f"Votre équipe « {team.name} » a été activée sur la crise « {crise.name} »."
        destinataires = {u.id: u for u in [team.leader, team.regulateur] if u}
        for user in destinataires.values():
            _notifier_activation_plan_destinataire(request, user, titre, message, crise)

    for point in points:
        message = f"Le point « {point.nom} » dont vous êtes responsable a été activé sur la crise « {crise.name} »."
        responsables = list(point.responsables.all())
        if point.responsable:
            responsables.append(point.responsable)
        destinataires = {u.id: u for u in responsables}
        for user in destinataires.values():
            _notifier_activation_plan_destinataire(request, user, titre, message, crise)


def _instancier_mission_modele(request, modele, team, crise):
    """Instancie une Mission + un Dossier réels à partir d'un PlanMissionModele, à l'activation
    de l'équipe correspondante sur une crise — dossier sans demande/signalement d'origine
    (même principe que TeamViewSet.creer_dossier, pour une mission proactive type
    "patrouille"/"surveillance"). Seul le référent désigné (s'il y en a un) est ajouté comme
    participant équipe du dossier — PAS systématiquement tous les membres de l'équipe,
    contrairement à TeamViewSet.creer_dossier/populate_dossier_participants_and_notify : une
    mission de plan est typiquement confiée à une personne précise (ex: un élu référent), pas à
    toute l'équipe."""
    mission = Mission.objects.create(
        titre=modele.titre, description=modele.description, crise=crise,
        statut=Mission.Statut.EN_PREPARATION, environment=crise.environment,
        modele_origine=modele,
    )
    mission.equipes.add(team)

    dossier = Dossier.objects.create(
        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
        crise=crise, equipe=team, mission=mission,
        titre=modele.titre, description=modele.description or modele.titre,
        priorite=modele.priorite, statut=Dossier.Statut.AFFECTE,
        environment=crise.environment,
    )

    if modele.referent:
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=modele.referent, role=DossierParticipant.Role.EQUIPE,
            defaults={"environment": dossier.environment},
        )
        DossierHistorique.objects.create(
            dossier=dossier, auteur=modele.referent,
            evenement="Référent désigné à l'activation du plan",
            environment=dossier.environment,
        )

    for regulateur in _regulateurs_pour_dossier(dossier, team):
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=regulateur, role=DossierParticipant.Role.REGULATION,
            defaults={"environment": dossier.environment},
        )
        titre_notif = "Mission activée depuis un plan"
        message_notif = (
            f"La mission « {mission.titre} » ({team.name}) a été activée sur la crise "
            f"« {crise.name} »."
        )
        Notification.objects.create(
            utilisateur=regulateur, dossier=dossier, crise=crise,
            titre=titre_notif, message=message_notif, environment=dossier.environment,
        )
        if regulateur.email:
            try:
                send_mail_env_aware(
                    request, subject=titre_notif, message=message_notif, from_email=None,
                    recipient_list=[regulateur.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email mission de plan : {e}")

    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Dossier",
        objet_id=dossier.id,
        crise=crise,
        commentaire=(
            f"Dossier {dossier.numero} créé automatiquement à l'activation du plan "
            f"(mission : {mission.titre}, équipe : {team.name})"
        ),
    )
    return dossier


def _dossier_pour_habitation(habitation, request):
    """Récupère (ou crée) l'unique Dossier lié à une Habitation -- déclenché soit par
    l'acceptation d'un rattachement (RattachementHabitationViewSet._traiter), soit par une
    évaluation constatant des dégâts (HabitationViewSet.evaluer). Sans équipe/demandeur
    d'origine à la création (mêmes que _instancier_mission_modele/TeamViewSet.creer_dossier) --
    populate_dossier_participants_and_notify s'occupe séparément d'ajouter le demandeur et de
    notifier les régulateurs."""
    dossier = Dossier.objects.filter(habitation=habitation).first()
    if dossier is not None:
        return dossier

    from .habitations import NOM_COMPETENCE_EVALUATION_DEGATS
    dossier = Dossier.objects.create(
        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
        crise=habitation.crise,
        habitation=habitation,
        competence=Competence.objects.filter(nom=NOM_COMPETENCE_EVALUATION_DEGATS).first(),
        titre=f"Dégâts — {habitation.adresse}",
        description=f"Dossier ouvert automatiquement pour l'habitation « {habitation.adresse} ».",
        statut=Dossier.Statut.NOUVEAU,
        environment=habitation.environment,
    )
    audit_log(
        request=request, action_code="CREATION", objet_type="Dossier", objet_id=dossier.id,
        crise=habitation.crise,
        commentaire=f"Dossier {dossier.numero} créé automatiquement depuis l'habitation « {habitation.adresse} »",
    )
    return dossier


class ModuleDegatsCriseViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Activation du module "Estimation des dégâts" par crise (voir ModuleDegatsCrise.__doc__)
    -- désactivé par défaut, une mairie/EPCI (même règle que ZoneViewSet, ce dispositif relève
    du même domaine PCS/PICS) doit explicitement créer une ligne ici pour rendre le
    référencement des dégâts accessible sur une crise. Lecture AllowAny : la page publique doit
    pouvoir savoir si le module est actif sur une crise sans être authentifiée."""

    queryset = ModuleDegatsCrise.objects.select_related('institution', 'crise', 'zone').all()
    serializer_class = ModuleDegatsCriseSerializer
    filterset_fields = ['crise', 'institution', 'actif']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        return [IsInstitutionalActor()]

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "L'activation du référencement des dégâts est réservée aux mairies et intercommunalités."
            )
        module = serializer.save(
            institution=institution, active_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="ModuleDegatsCrise",
            objet_id=module.id,
            commentaire=f"Module dégâts activé : {institution.nom} / {module.crise.name}",
        )

    def _exiger_le_mien(self, module):
        if not administre(self.request, module) \
                and not _appartient_a_institution(self.request, module.institution):
            raise PermissionDenied("Ce module a été activé par une autre collectivité.")

    def perform_destroy(self, instance):
        self._exiger_le_mien(instance)
        instance.delete()

    def perform_update(self, serializer):
        self._exiger_le_mien(serializer.instance)
        etait_actif = serializer.instance.actif
        module = serializer.save()
        if etait_actif and not module.actif:
            module.date_desactivation = timezone.now()
            module.save(update_fields=['date_desactivation'])
        elif not etait_actif and module.actif:
            module.date_desactivation = None
            module.save(update_fields=['date_desactivation'])
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="ModuleDegatsCrise",
            objet_id=module.id,
            commentaire=f"Module dégâts {'activé' if module.actif else 'désactivé'} : {module.institution.nom} / {module.crise.name}",
        )


def _nombre_fr(valeur):
    """Nombre pour un tableur français (virgule décimale), vide si absent."""
    if valeur is None:
        return ''
    return f"{float(valeur):g}".replace('.', ',')


def _resume_releve(habitation):
    def m2(valeur):
        return f"{valeur:g} m²" if valeur is not None else "?"
    texte = (
        f"Habitable : {m2(habitation.surface_habitable_impactee)} impactés sur {m2(habitation.surface_habitable_totale)} ; "
        f"non habitable : {m2(habitation.surface_non_habitable_impactee)} impactés sur {m2(habitation.surface_non_habitable_totale)}"
    )
    if habitation.valeur_estimee is not None:
        texte += f" ; valeur indicative : {float(habitation.valeur_estimee):,.0f} €".replace(',', ' ')
        if habitation.valeur_source:
            texte += f" ({habitation.valeur_source})"
    return texte


class HabitationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Référencement des dégâts par bâtiment (voir Habitation.__doc__). Lecture publique
    (AllowAny) -- la carte et la recherche d'adresse pour le rattachement propriétaire/locataire
    doivent rester consultables sans compte, comme le reste des calques carte publics de
    l'appli (voir GlobalMapComponent) ; seules la création/modification/évaluation sont
    réservées à une collectivité locale ou une association déléguée (voir habitations.py)."""

    queryset = Habitation.objects.select_related('zone', 'crise', 'evalue_par').all()
    serializer_class = HabitationSerializer
    filterset_fields = ['crise', 'zone', 'commune_code', 'statut_evaluation', 'statut_chantier']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        est_admin = self.request.user.is_authenticated and get_effective_role(self.request) == UserRole.ADMINISTRATOR
        if self.action == 'list':
            # La liste se demande pour une crise, une commune ou une zone (22/12/2026) : sans
            # borne, et sans compte, elle rendait toutes les habitations de la plateforme, et la
            # recherche déchiffrait chaque adresse de la table. L'administrateur garde la vue entière.
            params = self.request.query_params
            bornes = {champ: params.get(champ) for champ in ('crise', 'commune_code', 'zone') if params.get(champ)}
            if not bornes and not est_admin:
                return qs.none()
            try:
                qs = qs.filter(**bornes)
            except (ValueError, DjangoValidationError):
                return qs.none()
            # Un bien rapproché d'un autre (le même, vu deux fois) n'est montré qu'à travers lui.
            qs = qs.filter(fusionne_dans__isnull=True)
            qs = qs.annotate(nb_en_attente=Count(
                'rattachements', filter=Q(rattachements__statut=StatutRattachementHabitation.EN_ATTENTE), distinct=True))
            recherche = params.get('recherche')
            if recherche:
                # adresse chiffrée (voir core/crypto_fields.py) -- icontains impossible sur un
                # ciphertext, filtrage côté Python après déchiffrement, dans les bornes ci-dessus.
                recherche_lower = recherche.lower()
                ids = [h.id for h in qs.select_related(None).only('id', 'adresse')
                       if recherche_lower in (h.adresse or '').lower()]
                qs = qs.filter(id__in=ids)
        if self.action in ('list', 'retrieve') and not est_admin:
            # Le module est désactivé par défaut (voir ModuleDegatsCrise.__doc__) : une
            # habitation rattachée à une crise sans module actif pour aucune institution ne doit
            # pas apparaître au public. Les habitations historiques (crise=null, avant ce
            # module) restent visibles -- comportement inchangé pour elles.
            qs = qs.exclude(
                Q(crise__isnull=False) & ~Q(crise__modules_degats__actif=True)
            )
        return qs

    def _refuser_si_non_accede(self, commune_code, crise=None):
        from .habitations import institution_accede_commune
        if not institution_accede_commune(self.request, commune_code, crise=crise):
            raise PermissionDenied(
                "Vous n'avez pas de délégation pour gérer les habitations de cette commune, ou "
                "le module d'estimation des dégâts n'est pas activé sur cette crise."
            )

    def perform_create(self, serializer):
        crise = serializer.validated_data.get('crise')
        if crise is None:
            raise ValidationError({"crise": "Obligatoire : une habitation doit être rattachée à une crise."})
        commune_code = serializer.validated_data.get('commune_code')
        location = serializer.validated_data.get('location')
        if not commune_code and location:
            commune_code = commune_code_from_point(location)
            serializer.validated_data['commune_code'] = commune_code
        self._refuser_si_non_accede(commune_code, crise=crise)

        from .habitations import commune_dans_zone_module
        from .models import ModuleDegatsCrise
        module = ModuleDegatsCrise.objects.filter(
            crise=crise, institution=self.request.user.institution, actif=True,
        ).first()
        if module and not commune_dans_zone_module(commune_code, location, module):
            raise PermissionDenied("Ce point est hors de la zone définie pour le module d'estimation des dégâts.")

        habitation = serializer.save(environment=get_active_environment(self.request))
        HabitationHistorique.objects.create(
            habitation=habitation, auteur=self.request.user, evenement="Habitation référencée",
            environment=habitation.environment,
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="Habitation",
            objet_id=habitation.id, commentaire=f"Référencement : {habitation.adresse}",
        )

    def perform_update(self, serializer):
        self._refuser_si_non_accede(serializer.instance.commune_code, crise=serializer.instance.crise)
        habitation = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="Habitation",
            objet_id=habitation.id, commentaire=f"Modification : {habitation.adresse}",
        )

    def perform_destroy(self, instance):
        self._refuser_si_non_accede(instance.commune_code, crise=instance.crise)
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="Habitation",
            objet_id=instance.id, commentaire=f"Suppression : {instance.adresse}",
        )
        instance.delete()

    #: En deçà, un point posé sur le terrain désigne la maison déjà référencée, pas une nouvelle.
    RAYON_MEME_MAISON_M = 15

    @action(detail=False, methods=['post'], url_path='pointer')
    def pointer(self, request):
        """POST /api/habitations/pointer/ {crise, latitude, longitude[, adresse]} -- l'agent de
        terrain pointe la maison devant laquelle il se trouve.

        Si une habitation de cette crise est déjà référencée à cet endroit (même adresse, ou à
        moins de quinze mètres), c'est elle qui est rendue : la tournée ne crée pas de doublon
        des maisons déjà relevées par la Base Adresse Nationale. Sinon elle est créée, avec la
        position du téléphone et l'adresse la plus proche (cherchée par NOTRE serveur ; la
        position d'un bâtiment, pas celle d'une personne). L'adresse reste modifiable : un
        hangar, une grange ou un lieu-dit n'ont pas toujours de numéro.

        L'évaluation se fait ensuite par `evaluer`, sur la fiche rendue."""
        from django.contrib.gis.geos import Point
        from django.contrib.gis.measure import D

        from .habitations import commune_dans_zone_module
        from .views_adresses import _flottant, _interroger

        crise = Crisis.objects.filter(pk=request.data.get('crise')).first()
        if crise is None:
            return Response({"error": "crise est obligatoire : le suivi des dégâts se fait crise par crise."}, status=status.HTTP_400_BAD_REQUEST)
        latitude = _flottant(request.data.get('latitude'), -90, 90)
        longitude = _flottant(request.data.get('longitude'), -180, 180)
        if latitude is None or longitude is None:
            return Response({"error": "Position attendue (latitude, longitude)."}, status=status.HTTP_400_BAD_REQUEST)
        point = Point(longitude, latitude, srid=4326)
        commune_code = commune_code_from_point(point)
        from .habitations import institution_accede_commune
        gere = institution_accede_commune(request, commune_code, crise=crise)
        if gere:
            modules = list(ModuleDegatsCrise.objects.filter(crise=crise, institution=request.user.institution, actif=True))
        else:
            # Un intervenant (équipe engagée sur la crise) peut pointer, mais son pointage reste
            # une PROPOSITION tant que la commune ne l'a pas validé (voir PointageTerrain).
            if not self._intervient_sur(request.user, crise):
                self._refuser_si_non_accede(commune_code, crise=crise)
            modules = list(ModuleDegatsCrise.objects.filter(crise=crise, actif=True))
            if not modules:
                raise PermissionDenied("Le suivi des dégâts n'est pas activé sur cette crise : demandez à la commune de l'activer.")
        if modules and not any(commune_dans_zone_module(commune_code, point, module) for module in modules):
            raise PermissionDenied("Ce point est hors de la zone définie pour le suivi des dégâts.")

        environment = get_active_environment(request)
        adresse = " ".join(str(request.data.get('adresse') or "").split())[:300]
        ban_id = parcelle = commune_nom = None
        if not adresse:
            # Le référentiel local d'abord (core/referentiel_adresses.py) : aucune question ne
            # sort. Le service de géocodage seulement si la commune n'y est pas encore.
            from .models import AdresseBAN
            from .referentiel_adresses import la_plus_proche

            locale = la_plus_proche(latitude, longitude)
            if locale is not None:
                adresse, ban_id, commune_nom = locale.libelle, locale.ban_id, locale.commune_nom
            elif not AdresseBAN.objects.filter(commune_code=commune_code).exists():
                reponse = _interroger("reverse", {"lat": round(latitude, 5), "lon": round(longitude, 5), "limit": 1, "index": "address"})
                trouve = ((reponse or {}).get("features") or [{}])[0].get("properties") or {}
                # Au-delà de 60 m, « l'adresse la plus proche » est celle d'un voisin, pas la sienne.
                if trouve and (trouve.get("distance") is None or trouve.get("distance") <= 60):
                    adresse = trouve.get("label") or ""
                    ban_id = trouve.get("id")
                    commune_nom = trouve.get("city")
        deja = self.get_queryset().filter(crise=crise, environment=environment)
        existante = (deja.filter(ban_id=ban_id).first() if ban_id else None) or (
            deja.filter(location__distance_lte=(point, D(m=self.RAYON_MEME_MAISON_M))).first())
        if not gere:
            return self._proposer_un_pointage(request, crise, environment, point, existante, adresse, ban_id,
                                              commune_code, commune_nom)
        if existante is not None:
            return Response({**HabitationSerializer(existante, context={'request': request}).data, "existante": True})

        habitation = Habitation.objects.create(
            crise=crise, environment=environment, location=point, commune_code=commune_code, commune_nom=commune_nom,
            adresse=adresse or f"Sans adresse — {latitude:.5f}, {longitude:.5f}", ban_id=ban_id, parcelle_cadastrale=parcelle,
        )
        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user, evenement="Habitation pointée sur le terrain",
            environment=environment)
        audit_log(request=request, action_code="CREATION", objet_type="Habitation", objet_id=habitation.id,
                  commentaire=f"Pointage terrain : {habitation.adresse}")
        return Response({**HabitationSerializer(habitation, context={'request': request}).data, "existante": False},
                        status=status.HTTP_201_CREATED)

    # ── Évaluation à pied depuis l'application (lot C, core/evaluation_terrain.py) ─────────

    @action(detail=False, methods=['get'], url_path='tournee')
    def tournee(self, request):
        """GET /api/habitations/tournee/?crise=&latitude=&longitude=[&rayon_m=] -- les points à
        évaluer autour de moi, du plus proche au plus lointain : adresses du référentiel (avec
        l'état du bien s'il est déjà référencé) et biens sans adresse de la crise. Calculé chez
        nous : la position ne sort pas."""
        from django.contrib.gis.geos import Point

        from . import evaluation_terrain as terrain
        from .views_adresses import _flottant

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        latitude = _flottant(request.query_params.get('latitude'), -90, 90)
        longitude = _flottant(request.query_params.get('longitude'), -180, 180)
        if crise is None or latitude is None or longitude is None:
            return Response({"error": "crise, latitude et longitude sont obligatoires."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = commune_code_from_point(Point(longitude, latitude, srid=4326))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        rayon = _flottant(request.query_params.get('rayon_m'), 1, terrain.RAYON_TOURNEE_MAX_M) or terrain.RAYON_TOURNEE_M
        return Response({"points": terrain.tournee(crise, get_active_environment(request), latitude, longitude, rayon)})

    @action(detail=False, methods=['post'], url_path='constat')
    def constat(self, request):
        """POST /api/habitations/constat/ -- un constat fait à pied, depuis l'application.

        Corps : `id` (identifiant tiré sur le téléphone : un renvoi ne crée jamais deux
        constats), `crise`, `statut_evaluation`, et soit `ban_id` (une adresse du référentiel ;
        `latitude`/`longitude` avec `position_corrigee` si le point a été replacé), soit
        `latitude`/`longitude` d'un point nouveau avec `description`. Facultatifs :
        `type_bien` (identifiant) ou `type_bien_libre` (ajouté au catalogue), `nature_degats`,
        `dangers`, `personne_sur_place`, `a_reloger`, `ouvrir_dossier`, `commentaire`,
        `constate_le` (heure du téléphone). Un point nouveau proche d'un bien du même type est
        PROPOSÉ au rapprochement, jamais fusionné."""
        from django.contrib.gis.geos import Point

        from . import evaluation_terrain as terrain
        from .habitations import commune_dans_zone_module
        from .models import AdresseBAN, ConstatTerrain, NatureDegatsHabitation
        from .views_adresses import _flottant

        try:
            identifiant = uuid.UUID(str(request.data.get('id')))
        except (TypeError, ValueError, AttributeError):
            return Response({"error": "id : identifiant (UUID) tiré sur le téléphone attendu."}, status=status.HTTP_400_BAD_REQUEST)
        deja = ConstatTerrain.objects.filter(pk=identifiant).select_related('habitation').first()
        if deja is not None:
            return Response({**HabitationSerializer(deja.habitation, context={'request': request}).data,
                             "constat": str(identifiant), "deja_recu": True, "rapprochements_proposes": 0})

        crise = Crisis.objects.filter(pk=request.data.get('crise') or None).first()
        if crise is None:
            return Response({"error": "crise est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        statut_evaluation = request.data.get('statut_evaluation')
        if statut_evaluation not in StatutEvaluationHabitation.values:
            return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
        nature = request.data.get('nature_degats') or NatureDegatsHabitation.pour_la_crise(crise)
        if nature and nature not in NatureDegatsHabitation.values:
            return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            nature = ""

        ban_id = (request.data.get('ban_id') or "").strip() or None
        # Un bien déjà référencé, sans adresse (une voiture vue la veille) : réévalué, pas doublé.
        existant = None
        if request.data.get('habitation'):
            try:
                existant = Habitation.objects.filter(pk=uuid.UUID(str(request.data['habitation'])), crise=crise,
                                                     fusionne_dans__isnull=True).first()
            except (TypeError, ValueError):
                existant = None
            if existant is None:
                return Response({"error": "Bien inconnu pour cette crise."}, status=status.HTTP_400_BAD_REQUEST)
            ban_id = existant.ban_id or ban_id
        latitude = _flottant(request.data.get('latitude'), -90, 90)
        longitude = _flottant(request.data.get('longitude'), -180, 180)
        lieu = Point(longitude, latitude, srid=4326) if latitude is not None and longitude is not None else None
        adresse_ban = AdresseBAN.objects.filter(pk=ban_id, retiree_le__isnull=True).first() if ban_id else None
        if ban_id and adresse_ban is None:
            return Response({"error": "Adresse inconnue du référentiel."}, status=status.HTTP_400_BAD_REQUEST)
        if adresse_ban is None and lieu is None and existant is None:
            return Response({"error": "ban_id, ou latitude et longitude d'un point nouveau."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = (existant.commune_code if existant else None) or (
            adresse_ban.commune_code if adresse_ban else commune_code_from_point(lieu))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        modules = list(ModuleDegatsCrise.objects.filter(crise=crise, institution=request.user.institution, actif=True)) \
            if getattr(request.user, 'institution', None) else []
        position = lieu or (adresse_ban.location if adresse_ban else existant.location)
        if modules and not any(commune_dans_zone_module(commune_code, position, m) for m in modules):
            raise PermissionDenied("Ce point est hors de la zone définie pour le suivi des dégâts.")
        try:
            type_bien = terrain.type_de_bien(request.data.get('type_bien'), request.data.get('type_bien_libre'), request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        environment = get_active_environment(request)
        constate_le = terrain.heure_du_constat(request.data.get('constate_le'))
        description = " ".join(str(request.data.get('description') or "").split())[:200]
        with transaction.atomic():
            nouveau = adresse_ban is None and existant is None
            habitation = existant or (None if nouveau else Habitation.objects.filter(
                crise=crise, environment=environment, ban_id=ban_id, fusionne_dans__isnull=True).first())
            if habitation is None:
                if nouveau:
                    libelle = " — ".join(p for p in ((type_bien.nom if type_bien else ""), description) if p) \
                        or f"Point sans adresse — {latitude:.5f}, {longitude:.5f}"
                else:
                    libelle = adresse_ban.libelle
                habitation = Habitation.objects.create(
                    crise=crise, environment=environment, location=position, commune_code=commune_code,
                    commune_nom=adresse_ban.commune_nom if adresse_ban else None, adresse=libelle, ban_id=ban_id,
                    parcelle_cadastrale=(adresse_ban.parcelles.split("|")[0] if adresse_ban and adresse_ban.parcelles else None),
                    type_bien=type_bien)
                HabitationHistorique.objects.create(
                    habitation=habitation, auteur=request.user, environment=environment,
                    evenement="Point ajouté sur le terrain" if nouveau else "Habitation pointée sur le terrain")
            if not nouveau and lieu is not None and request.data.get('position_corrigee'):
                habitation.location, habitation.position_corrigee = lieu, True
                HabitationHistorique.objects.create(habitation=habitation, auteur=request.user, environment=environment,
                                                    evenement="Position replacée sur le terrain (l'adresse ne change pas)")
            if type_bien is not None:
                habitation.type_bien = type_bien
            habitation.dangers = [d for d in (request.data.get('dangers') or []) if d in terrain.DANGERS]
            for champ in ('personne_sur_place', 'a_reloger'):
                if request.data.get(champ) is not None:
                    setattr(habitation, champ, bool(request.data.get(champ)))
            habitation.save(update_fields=['location', 'position_corrigee', 'type_bien', 'dangers', 'personne_sur_place',
                                           'a_reloger', 'modifie_le'])
            self._appliquer_le_constat(habitation, statut_evaluation, None, nature, request.data.get('commentaire'))
            Habitation.objects.filter(pk=habitation.pk).update(date_derniere_evaluation=constate_le)
            ConstatTerrain.objects.create(id=identifiant, crise=crise, habitation=habitation, auteur=request.user,
                                          constate_le=constate_le, statut_evaluation=statut_evaluation,
                                          nature_degats=nature or "", nouveau_bien=nouveau, environment=environment)
            if request.data.get('ouvrir_dossier') or habitation.a_reloger or habitation.personne_sur_place:
                _dossier_pour_habitation(habitation, request)
            propositions = terrain.proposer_rapprochements(habitation) if nouveau else []
        habitation.refresh_from_db()
        return Response({**HabitationSerializer(habitation, context={'request': request}).data,
                         "constat": str(identifiant), "deja_recu": False, "rapprochements_proposes": len(propositions)},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='constat-photo')
    def constat_photo(self, request):
        """POST /api/habitations/constat-photo/ (multipart : constat, fichier, commentaire) -- une
        photo prise pendant un constat. Elle vise le CONSTAT (identifiant tiré sur le téléphone),
        pas le bien : un point nouveau n'a de fiche qu'une fois son constat reçu. Même traitement
        que les photos de dossier : empreinte, position lue dans l'image et réservée."""
        from .models import ConstatTerrain

        try:
            identifiant = uuid.UUID(str(request.data.get('constat')))
        except (TypeError, ValueError):
            identifiant = None
        constat = ConstatTerrain.objects.select_related('habitation', 'crise').filter(pk=identifiant).first() if identifiant else None
        if constat is None:
            return Response({"error": "Constat inconnu : il doit être reçu avant ses photos."}, status=status.HTTP_404_NOT_FOUND)
        from . import evaluation_terrain as terrain
        if constat.auteur_id != request.user.id and not terrain.peut_evaluer(request, constat.habitation.commune_code, constat.crise):
            raise PermissionDenied("Cette photo ne peut être jointe que par l'auteur du constat ou la commune.")
        fichier = request.FILES.get('fichier')
        if fichier is None:
            return Response({"error": "fichier manquant."}, status=status.HTTP_400_BAD_REQUEST)
        document = Document.objects.create(fichier=fichier, auteur=request.user, habitation=constat.habitation,
                                           commentaire=" ".join(str(request.data.get('commentaire') or "").split())[:500],
                                           environment=constat.environment)
        try:
            with open(document.fichier.path, "rb") as flux:
                document.sha256 = hashlib.sha256(flux.read()).hexdigest()
            document.metadata_publiques, document.metadata_privees = extract_exif_metadata(document.fichier.path)
            document.save()
        except Exception:   # noqa: BLE001 - même tolérance que les photos de dossier
            _logger_sync.exception("Photo de constat : empreinte ou métadonnées illisibles")
        HabitationHistorique.objects.create(habitation=constat.habitation, auteur=request.user, environment=constat.environment,
                                            evenement="Photo ajoutée sur le terrain")
        audit_log(request=request, action_code="CREATION", objet_type="Document", objet_id=document.id,
                  crise=constat.crise, commentaire="Photo d'un constat de terrain")
        return Response({"id": str(document.id), "empreinte": document.sha256, "habitation": str(constat.habitation_id)},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path='secteur')
    def secteur(self, request):
        """GET /api/habitations/secteur/?crise=&latitude=&longitude=[&rayon_m=] -- ce que
        l'application embarque pour évaluer hors ligne autour d'un point : les adresses du
        référentiel, les biens déjà référencés de la crise, ses dossiers ouverts sur ces biens, et
        les cercles des personnes vulnérables (sans identité). Effacé du téléphone dès la
        synchronisation de ce qui y a été saisi (décision du 20/11/2026)."""
        import math

        from django.contrib.gis.geos import Point, Polygon

        from . import evaluation_terrain as terrain
        from .models import AdresseBAN, PersonneVulnerable
        from .views_adresses import _flottant

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        latitude = _flottant(request.query_params.get('latitude'), -90, 90)
        longitude = _flottant(request.query_params.get('longitude'), -180, 180)
        if crise is None or latitude is None or longitude is None:
            return Response({"error": "crise, latitude et longitude sont obligatoires."}, status=status.HTTP_400_BAD_REQUEST)
        commune_code = commune_code_from_point(Point(longitude, latitude, srid=4326))
        motif = terrain.motif_de_refus(request, commune_code, crise)
        if motif:
            raise PermissionDenied(motif)
        # 23/11/2026 : « un rayon plus large, réglable, jusqu'à 20 km — ou une zone prédéfinie :
        # mon territoire communal au maximum ». `perimetre=commune` : toute la commune du point.
        # Sinon un rayon, et pour un compte de mairie le rayon est rogné à sa commune : on
        # n'embarque pas des adresses qu'on n'a pas le droit d'évaluer.
        environment = get_active_environment(request)
        toute_la_commune = request.query_params.get('perimetre') == 'commune' and bool(commune_code)
        rogner = toute_la_commune or (not administre(request, crise) and bool(commune_code))
        adresses_qs = AdresseBAN.objects.filter(retiree_le__isnull=True)
        biens_qs = Habitation.objects.filter(crise=crise, environment=environment, fusionne_dans__isnull=True)
        if toute_la_commune:
            rayon = None
        else:
            rayon = _flottant(request.query_params.get('rayon_m'), 100, self.RAYON_SECTEUR_MAX_M) or self.RAYON_SECTEUR_M
            ecart_lat = rayon / 111_320
            ecart_lon = rayon / (111_320 * max(0.1, math.cos(math.radians(latitude))))
            emprise = Polygon.from_bbox((longitude - ecart_lon, latitude - ecart_lat, longitude + ecart_lon, latitude + ecart_lat))
            adresses_qs = adresses_qs.filter(location__within=emprise)
            biens_qs = biens_qs.filter(location__within=emprise)
        if rogner:
            adresses_qs = adresses_qs.filter(commune_code=commune_code)
            biens_qs = biens_qs.filter(commune_code=commune_code)
        adresses = [[a.ban_id, a.libelle, round(a.location.y, 6), round(a.location.x, 6)]
                    for a in adresses_qs[:self.ADRESSES_SECTEUR_MAX + 1]]
        tronque = len(adresses) > self.ADRESSES_SECTEUR_MAX
        adresses = adresses[:self.ADRESSES_SECTEUR_MAX]
        biens = list(biens_qs.select_related('type_bien'))
        dossiers = Dossier.objects.filter(crise=crise, environment=environment, habitation__in=biens).exclude(
            statut__in=[Dossier.Statut.RESOLU, Dossier.Statut.CLOTURE])
        cercles = []
        if commune_code:
            from . import secteurs_vulnerables
            personnes = list(PersonneVulnerable.objects.filter(commune_code=commune_code, actif=True, environment=environment))
            resultat = secteurs_vulnerables.secteurs(personnes, commune_code, environment, request)
            fiches = resultat.pop("_fiches")
            cercles = [f["geometry"]["coordinates"][0] for f in resultat["features"]]
            if fiches:
                audit_log(request=request, action_code="LECTURE", objet_type="PersonneVulnerable", objet_id=None,
                          exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=fiches,
                          commentaire=f"Secteur embarqué pour l'évaluation des dégâts, commune {commune_code} : {len(cercles)} cercle(s)")
        return Response({
            "crise": str(crise.id), "latitude": latitude, "longitude": longitude, "rayon_m": rayon or 0,
            "perimetre": "commune" if toute_la_commune else "rayon", "commune_code": commune_code or "",
            "limite_a_la_commune": rogner, "tronque": tronque,
            "genere_le": timezone.now().isoformat(),
            "adresses": adresses,
            "biens": [{"id": str(b.id), "ban_id": b.ban_id, "adresse": b.adresse, "latitude": round(b.location.y, 6),
                       "longitude": round(b.location.x, 6), "statut_evaluation": b.statut_evaluation,
                       "type_bien": b.type_bien.nom if b.type_bien else None, "position_corrigee": b.position_corrigee}
                      for b in biens],
            "dossiers": [{"id": str(d.id), "numero": d.numero, "titre": d.titre, "statut": d.statut,
                          "habitation": str(d.habitation_id)} for d in dossiers],
            "cercles": cercles,
        })

    #: Rayon embarqué par défaut et au plus (20 km depuis le 23/11/2026), et plafond d'adresses
    #: (une grande commune entière : Bordeaux compte quelque 40 000 adresses).
    RAYON_SECTEUR_M, RAYON_SECTEUR_MAX_M, ADRESSES_SECTEUR_MAX = 1000, 20000, 60000

    @action(detail=True, methods=['post'], url_path='rapprocher')
    def rapprocher(self, request, pk=None):
        """POST /api/habitations/<id>/rapprocher/ {autre} -- « c'est le même bien » : `autre` est
        rattaché à cette fiche, sans rien effacer."""
        from . import evaluation_terrain as terrain

        garde = self.get_object()
        self._refuser_si_non_accede(garde.commune_code, crise=garde.crise)
        autre = Habitation.objects.filter(pk=request.data.get('autre') or None, environment=garde.environment).first()
        if autre is None:
            return Response({"error": "autre : la fiche à rattacher."}, status=status.HTTP_400_BAD_REQUEST)
        self._refuser_si_non_accede(autre.commune_code, crise=autre.crise)
        try:
            terrain.rapprocher_a_la_main(garde, autre, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(HabitationSerializer(garde, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='separer')
    def separer(self, request, pk=None):
        """POST /api/habitations/<id>/separer/ -- deux biens rapprochés par erreur : cette fiche
        redevient un bien à part entière."""
        from . import evaluation_terrain as terrain

        rattache = self.get_object()
        self._refuser_si_non_accede(rattache.commune_code, crise=rattache.crise)
        try:
            terrain.separer(rattache, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(HabitationSerializer(rattache, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def evaluer(self, request, pk=None):
        """Pose statut_evaluation (obligatoire) et statut_chantier (optionnel, pertinent
        seulement si dégâts constatés) en un seul appel, avec traçabilité systématique dans
        l'historique -- plutôt qu'un simple PATCH, pour ne jamais perdre le "qui/quand" d'une
        évaluation terrain au profit d'un champ modifié en silence."""
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code, crise=habitation.crise)

        statut_evaluation = request.data.get('statut_evaluation')
        if statut_evaluation not in StatutEvaluationHabitation.values:
            return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
        statut_chantier = request.data.get('statut_chantier') or None
        if statut_chantier and statut_chantier not in StatutChantierHabitation.values:
            return Response({"error": "statut_chantier invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation in (StatutEvaluationHabitation.NON_EVALUEE, StatutEvaluationHabitation.PAS_DE_DEGATS):
            statut_chantier = None  # pas de chantier sans dégâts constatés
        # La cause du dommage (eau, feu, vent…) : le suivi sert pour tout sinistre. À défaut de
        # précision, celle que suggère le type de la crise ; aucune sans dégâts constatés.
        from .models import NatureDegatsHabitation
        nature = request.data.get('nature_degats')
        if nature is None:
            nature = habitation.nature_degats or NatureDegatsHabitation.pour_la_crise(habitation.crise)
        if nature and nature not in NatureDegatsHabitation.values:
            return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            nature = ""

        self._appliquer_le_constat(habitation, statut_evaluation, statut_chantier, nature,
                                   request.data.get('commentaire'))
        return Response(HabitationSerializer(habitation, context={'request': request}).data)

    def _appliquer_le_constat(self, habitation, statut_evaluation, statut_chantier, nature, commentaire,
                              constate_par=None):
        """Pose une évaluation DÉJÀ VÉRIFIÉE sur la fiche, avec sa trace. `constate_par` : l'
        intervenant dont on valide le pointage -- la commune qui valide reste celle qui évalue
        (`evalue_par`), l'historique dit de qui vient le constat."""
        request = self.request
        habitation.statut_evaluation = statut_evaluation
        habitation.statut_chantier = statut_chantier
        habitation.nature_degats = nature or ""
        habitation.evalue_par = request.user
        habitation.date_derniere_evaluation = timezone.now()
        habitation.save(update_fields=[
            'statut_evaluation', 'statut_chantier', 'nature_degats', 'evalue_par', 'date_derniere_evaluation', 'modifie_le',
        ])

        if commentaire:
            HabitationCommentaire.objects.create(
                habitation=habitation, auteur=constate_par or request.user, commentaire=commentaire,
                environment=habitation.environment,
            )

        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user,
            evenement=(f"Évaluation : {habitation.get_statut_evaluation_display()}"
                       + (f" ({habitation.get_nature_degats_display()})" if habitation.nature_degats else "")
                       + (f" — {habitation.get_statut_chantier_display()}" if statut_chantier else "")
                       + (f" — constat de terrain de {_nommer_pour(request)(constate_par)}, validé" if constate_par else ""))[:255],
            environment=habitation.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Habitation",
            objet_id=habitation.id,
            commentaire=f"Évaluation : {habitation.adresse} -> {statut_evaluation}",
        )

        if statut_evaluation in StatutEvaluationHabitation.avec_degats():
            _dossier_pour_habitation(habitation, request)

    # ── Pointage des intervenants : une proposition que la commune valide ──────────────────

    @staticmethod
    def _intervient_sur(user, crise) -> bool:
        """Membre, chef ou régulateur d'une équipe engagée sur cette crise (par une mission ou
        par une affectation directe)."""
        from .models import Team
        return Team.objects.filter(
            Q(members=user) | Q(leader=user) | Q(regulateur=user),
        ).filter(Q(missions__crise=crise) | Q(assigned_crises=crise)).exists()

    def _peut_valider(self, commune_code, crise) -> bool:
        """« Validé par du personnel municipal ou élu » : un compte de la collectivité qui gère
        la commune (ou l'administrateur). Une association délégataire pointe et évalue, par la
        délégation qu'elle a reçue, mais ne valide pas le pointage d'autrui."""
        from .habitations import institution_accede_commune
        return (get_effective_role(self.request) in (UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY)
                and institution_accede_commune(self.request, commune_code, crise=crise))

    def _decrire_pointage(self, pointage, validable=None) -> dict:
        nommer = _nommer_pour(self.request)
        return {
            "id": str(pointage.id), "a_valider": pointage.statut == StatutPointageTerrain.A_VALIDER,
            "statut": pointage.statut, "statut_libelle": pointage.get_statut_display(),
            "crise": str(pointage.crise_id), "adresse": pointage.adresse, "commune_nom": pointage.commune_nom,
            "latitude": pointage.location.y, "longitude": pointage.location.x,
            "statut_evaluation": pointage.statut_evaluation, "nature_degats": pointage.nature_degats,
            "commentaire": pointage.commentaire, "auteur": nommer(pointage.auteur),
            "le_mien": pointage.auteur_id == self.request.user.id,
            "date_creation": pointage.date_creation, "existante": pointage.habitation_id is not None,
            "habitation": str(pointage.habitation_id) if pointage.habitation_id else None,
            "motif_refus": pointage.motif_refus,
            "peut_valider": self._peut_valider(pointage.commune_code, pointage.crise) if validable is None else validable,
        }

    def _proposer_un_pointage(self, request, crise, environment, point, existante, adresse, ban_id, commune_code, commune_nom):
        from django.contrib.gis.measure import D
        # Revenir pointer la même maison complète sa proposition au lieu d'en empiler une autre.
        pointage = PointageTerrain.objects.filter(
            crise=crise, environment=environment, auteur=request.user, statut=StatutPointageTerrain.A_VALIDER,
            location__distance_lte=(point, D(m=self.RAYON_MEME_MAISON_M))).first()
        cree = pointage is None
        if cree:
            pointage = PointageTerrain.objects.create(
                crise=crise, environment=environment, auteur=request.user, location=point, habitation=existante,
                adresse=(existante.adresse if existante else adresse) or f"Sans adresse — {point.y:.5f}, {point.x:.5f}",
                ban_id=ban_id, commune_code=commune_code, commune_nom=commune_nom,
            )
            audit_log(request=request, action_code="CREATION", objet_type="PointageTerrain", objet_id=pointage.id,
                      commentaire="Pointage terrain proposé, à valider par la commune")
        erreur = self._noter_le_constat(pointage, request.data)
        if erreur:
            return erreur
        return Response(self._decrire_pointage(pointage, validable=False),
                        status=status.HTTP_202_ACCEPTED if cree else status.HTTP_200_OK)

    def _noter_le_constat(self, pointage, donnees):
        """Le constat proposé (état, cause, commentaire), s'il est donné. Rend une réponse
        d'erreur, ou None."""
        from .models import NatureDegatsHabitation
        champs = []
        if 'statut_evaluation' in donnees:
            if donnees['statut_evaluation'] not in StatutEvaluationHabitation.values:
                return Response({"error": "statut_evaluation invalide."}, status=status.HTTP_400_BAD_REQUEST)
            pointage.statut_evaluation = donnees['statut_evaluation']
            champs.append('statut_evaluation')
        if 'nature_degats' in donnees:
            nature = donnees['nature_degats'] or ""
            if nature and nature not in NatureDegatsHabitation.values:
                return Response({"error": "nature_degats invalide."}, status=status.HTTP_400_BAD_REQUEST)
            pointage.nature_degats = nature
            champs.append('nature_degats')
        if 'commentaire' in donnees:
            pointage.commentaire = " ".join(str(donnees['commentaire'] or "").split())[:1000]
            champs.append('commentaire')
        if pointage.statut_evaluation not in StatutEvaluationHabitation.avec_degats():
            pointage.nature_degats = ""
        elif not pointage.nature_degats:
            pointage.nature_degats = NatureDegatsHabitation.pour_la_crise(pointage.crise) or ""
        if champs:
            pointage.save(update_fields=list({*champs, 'nature_degats'}))
        return None

    def _pointage(self, pointage_id):
        pointage = PointageTerrain.objects.select_related('crise', 'auteur', 'habitation').filter(
            pk=pointage_id, environment=get_active_environment(self.request)).first()
        if pointage is None:
            raise NotFound("Pointage introuvable.")
        return pointage

    @action(detail=False, methods=['get'], url_path='pointages')
    def pointages(self, request):
        """GET /api/habitations/pointages/?crise=&statut= -- pour la commune : les pointages de
        ses intervenants (à valider par défaut) ; pour un intervenant : les siens, pour savoir
        ce qu'ils sont devenus."""
        qs = PointageTerrain.objects.select_related('crise', 'auteur').filter(environment=get_active_environment(request))
        if request.query_params.get('crise'):
            qs = qs.filter(crise_id=request.query_params['crise'])
        statut = request.query_params.get('statut')
        if statut in StatutPointageTerrain.values:
            qs = qs.filter(statut=statut)
        droits, rendus = {}, []
        for pointage in qs[:500]:
            cle = (pointage.commune_code, pointage.crise_id)
            if cle not in droits:
                droits[cle] = self._peut_valider(pointage.commune_code, pointage.crise)
            if droits[cle] and (statut or pointage.statut == StatutPointageTerrain.A_VALIDER):
                rendus.append(self._decrire_pointage(pointage, validable=True))
            elif pointage.auteur_id == request.user.id:
                rendus.append(self._decrire_pointage(pointage, validable=droits[cle]))
        return Response(rendus)

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/constater')
    def constater(self, request, pointage_id=None):
        """L'intervenant dit ce qu'il constate sur la maison qu'il vient de pointer."""
        pointage = self._pointage(pointage_id)
        if pointage.auteur_id != request.user.id:
            raise PermissionDenied("Ce pointage n'est pas le vôtre.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité par la commune."}, status=status.HTTP_409_CONFLICT)
        erreur = self._noter_le_constat(pointage, request.data)
        return erreur or Response(self._decrire_pointage(pointage, validable=False))

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/valider')
    def valider_pointage(self, request, pointage_id=None):
        """La commune valide : le pointage devient une habitation (ou complète celle qui existe
        à cet endroit) et le constat devient son évaluation. Elle peut le corriger au passage
        (statut_evaluation, nature_degats, adresse)."""
        from django.contrib.gis.measure import D

        pointage = self._pointage(pointage_id)
        if not self._peut_valider(pointage.commune_code, pointage.crise):
            raise PermissionDenied("La validation d'un pointage revient au personnel ou aux élus de la commune.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité."}, status=status.HTTP_409_CONFLICT)
        if 'adresse' in request.data and " ".join(str(request.data['adresse'] or "").split()):
            pointage.adresse = " ".join(str(request.data['adresse']).split())[:300]
        erreur = self._noter_le_constat(pointage, {c: request.data[c] for c in ('statut_evaluation', 'nature_degats') if c in request.data})
        if erreur:
            return erreur

        deja = Habitation.objects.filter(crise=pointage.crise, environment=pointage.environment)
        habitation = pointage.habitation or (deja.filter(ban_id=pointage.ban_id).first() if pointage.ban_id else None) or (
            deja.filter(location__distance_lte=(pointage.location, D(m=self.RAYON_MEME_MAISON_M))).first())
        if habitation is None:
            habitation = Habitation.objects.create(
                crise=pointage.crise, environment=pointage.environment, location=pointage.location,
                commune_code=pointage.commune_code, commune_nom=pointage.commune_nom, adresse=pointage.adresse,
                ban_id=pointage.ban_id)
            HabitationHistorique.objects.create(
                habitation=habitation, auteur=request.user, environment=pointage.environment,
                evenement=f"Habitation pointée sur le terrain par {_nommer_pour(request)(pointage.auteur)}, validée"[:255])
        if pointage.statut_evaluation != StatutEvaluationHabitation.NON_EVALUEE or pointage.commentaire:
            self._appliquer_le_constat(
                habitation, pointage.statut_evaluation, habitation.statut_chantier
                if pointage.statut_evaluation in StatutEvaluationHabitation.avec_degats() else None,
                pointage.nature_degats, pointage.commentaire, constate_par=pointage.auteur)
        pointage.statut, pointage.habitation = StatutPointageTerrain.VALIDE, habitation
        pointage.traite_par, pointage.traite_le = request.user, timezone.now()
        pointage.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PointageTerrain", objet_id=pointage.id,
                  commentaire=f"Pointage terrain validé : {habitation.adresse}")
        return Response({"pointage": self._decrire_pointage(pointage, validable=True),
                         "habitation": HabitationSerializer(habitation, context={'request': request}).data})

    @action(detail=False, methods=['post'], url_path=r'pointages/(?P<pointage_id>[0-9a-f-]{36})/refuser')
    def refuser_pointage(self, request, pointage_id=None):
        pointage = self._pointage(pointage_id)
        if not self._peut_valider(pointage.commune_code, pointage.crise):
            raise PermissionDenied("Le refus d'un pointage revient au personnel ou aux élus de la commune.")
        if pointage.statut != StatutPointageTerrain.A_VALIDER:
            return Response({"error": "Ce pointage a déjà été traité."}, status=status.HTTP_409_CONFLICT)
        pointage.statut = StatutPointageTerrain.REFUSE
        pointage.motif_refus = " ".join(str(request.data.get('motif') or "").split())[:300]
        pointage.traite_par, pointage.traite_le = request.user, timezone.now()
        pointage.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PointageTerrain", objet_id=pointage.id,
                  commentaire="Pointage terrain refusé")
        return Response(self._decrire_pointage(pointage, validable=True))

    CHAMPS_RELEVE = (
        'surface_habitable_totale', 'surface_habitable_impactee',
        'surface_non_habitable_totale', 'surface_non_habitable_impactee',
    )

    @action(detail=True, methods=['post'])
    def releve(self, request, pk=None):
        """Relevé des surfaces (totales / impactées) et de la valeur du bien. Chaque relevé est
        une ligne d'historique avec les valeurs du moment : le référencement peut être complété
        en plusieurs passages au fil de la crise sans perdre les relevés précédents."""
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code, crise=habitation.crise)

        valeurs = {}
        for champ in self.CHAMPS_RELEVE:
            if champ not in request.data:
                continue
            brut = request.data.get(champ)
            if brut in (None, ''):
                valeurs[champ] = None
                continue
            try:
                valeurs[champ] = float(brut)
            except (TypeError, ValueError):
                return Response({"error": f"{champ} : nombre attendu."}, status=status.HTTP_400_BAD_REQUEST)
            if valeurs[champ] < 0:
                return Response({"error": f"{champ} : valeur négative."}, status=status.HTTP_400_BAD_REQUEST)

        if 'valeur_estimee' in request.data:
            brut = request.data.get('valeur_estimee')
            if brut in (None, ''):
                valeurs['valeur_estimee'] = None
            else:
                try:
                    valeurs['valeur_estimee'] = Decimal(str(brut)).quantize(Decimal('0.01'))
                except (InvalidOperation, ValueError):
                    return Response({"error": "valeur_estimee : nombre attendu."}, status=status.HTTP_400_BAD_REQUEST)
                if valeurs['valeur_estimee'] < 0:
                    return Response({"error": "valeur_estimee : valeur négative."}, status=status.HTTP_400_BAD_REQUEST)
            valeurs['valeur_source'] = (request.data.get('valeur_source') or '').strip()[:40] or (
                "Saisie manuelle" if valeurs['valeur_estimee'] is not None else None
            )

        if not valeurs:
            return Response({"error": "Aucune valeur à enregistrer."}, status=status.HTTP_400_BAD_REQUEST)

        for prefixe in ('surface_habitable', 'surface_non_habitable'):
            totale = valeurs.get(f'{prefixe}_totale', getattr(habitation, f'{prefixe}_totale'))
            impactee = valeurs.get(f'{prefixe}_impactee', getattr(habitation, f'{prefixe}_impactee'))
            if totale is not None and impactee is not None and impactee > totale:
                libelle = "habitable" if prefixe == 'surface_habitable' else "non habitable"
                return Response(
                    {"error": f"La surface {libelle} impactée dépasse la surface {libelle} totale."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        for champ, valeur in valeurs.items():
            setattr(habitation, champ, valeur)
        habitation.save(update_fields=[*valeurs.keys(), 'modifie_le'])

        HabitationHistorique.objects.create(
            habitation=habitation, auteur=request.user, evenement="Relevé des surfaces et de la valeur",
            commentaire=_resume_releve(habitation), environment=habitation.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Habitation", objet_id=habitation.id,
            commentaire=f"Relevé : {habitation.adresse}",
        )
        return Response(HabitationSerializer(habitation, context={'request': request}).data)

    @action(detail=True, methods=['get'])
    def dvf(self, request, pk=None):
        """Valeurs foncières indicatives (voir core/dvf.py) : prix médian communal, ventes de la
        parcelle, valeur indicative si la surface habitable totale est connue."""
        from .dvf import estimation_habitation
        habitation = self.get_object()
        self._refuser_si_non_accede(habitation.commune_code)
        return Response(estimation_habitation(habitation))

    @action(detail=False, methods=['get'], url_path='prix-dvf')
    def prix_dvf(self, request):
        """Prix médian au m² d'une commune (DVF), rappel communal du référencement."""
        from .dvf import prix_commune
        commune_code = (request.query_params.get('commune_code') or '').strip()
        if not commune_code:
            return Response({"error": "commune_code est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(prix_commune(commune_code))

    @action(detail=False, methods=['get'], url_path='export-csv')
    def export_csv(self, request):
        """Adresses impactées d'une crise (dégâts constatés ou surface impactée), en CSV pour un
        tableur. `toutes=1` : toutes les adresses référencées de la crise. Limité aux communes
        que l'appelant gère (même règle que la modification)."""
        from .habitations import institution_accede_commune

        crise = Crisis.objects.filter(pk=request.query_params.get('crise') or None).first()
        if crise is None:
            return Response({"error": "crise est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        qs = Habitation.objects.filter(crise=crise, environment=get_active_environment(request),
                                       fusionne_dans__isnull=True).select_related('zone')
        commune_code = request.query_params.get('commune_code')
        if commune_code:
            qs = qs.filter(commune_code=commune_code)
        if request.query_params.get('toutes') != '1':
            qs = qs.filter(
                Q(statut_evaluation__in=list(StatutEvaluationHabitation.avec_degats()))
                | Q(surface_habitable_impactee__gt=0) | Q(surface_non_habitable_impactee__gt=0)
            )

        acces = {}
        lignes = []
        for h in qs.order_by('commune_code', 'id'):
            if h.commune_code not in acces:
                acces[h.commune_code] = institution_accede_commune(request, h.commune_code)
            if acces[h.commune_code]:
                lignes.append(h)
        if not lignes and not any(acces.values()) and acces:
            raise PermissionDenied("Vous ne gérez aucune des communes de cette crise.")

        sortie = io.StringIO()
        sortie.write('\ufeff')   # Excel reconnaît l'UTF-8
        ecrivain = _CsvSansFormule(sortie, delimiter=';')
        ecrivain.writerow([
            "Adresse", "Commune", "Code INSEE", "Zone", "Parcelle cadastrale", "Latitude", "Longitude",
            "Évaluation", "Chantier", "Surface habitable totale (m²)", "Surface habitable impactée (m²)",
            "Surface non habitable totale (m²)", "Surface non habitable impactée (m²)",
            "Valeur indicative (€)", "Source de la valeur", "Dernière évaluation",
        ])
        for h in sorted(lignes, key=lambda x: (x.commune_code or '', x.adresse or '')):
            ecrivain.writerow([
                h.adresse, h.commune_nom or '', h.commune_code or '', h.zone.nom if h.zone else '',
                h.parcelle_cadastrale or '',
                f"{h.location.y:.6f}" if h.location else '', f"{h.location.x:.6f}" if h.location else '',
                h.get_statut_evaluation_display(), h.get_statut_chantier_display() if h.statut_chantier else '',
                *(_nombre_fr(getattr(h, c)) for c in self.CHAMPS_RELEVE),
                _nombre_fr(h.valeur_estimee), h.valeur_source or '',
                timezone.localtime(h.date_derniere_evaluation).strftime('%d/%m/%Y %H:%M') if h.date_derniere_evaluation else '',
            ])

        audit_log(
            request=request, action_code="EXPORT", objet_type="Habitation", objet_id=None,
            crise=crise, exposition=AuditLog.Exposition.EXPORT, objets_ids=[h.id for h in lignes],
            commentaire=f"Export CSV des adresses {'référencées' if request.query_params.get('toutes') == '1' else 'impactées'} "
                        f"de la crise « {crise.name} » : {len(lignes)} ligne(s)",
        )
        reponse = HttpResponse(sortie.getvalue(), content_type="text/csv; charset=utf-8")
        reponse['Content-Disposition'] = f'attachment; filename="adresses-impactees-{timezone.localdate():%Y%m%d}.csv"'
        return reponse

    @action(detail=False, methods=['post'], url_path='estimation-ban')
    def estimation_ban(self, request):
        """Référence automatiquement toutes les adresses d'UNE commune via la BAN (voir
        habitations.scanner_ban_commune) -- pas de CSV nécessaire. Périmètre plafonné à cette
        commune quoi qu'il arrive ; si `crise` est fournie et a une zone dessinée
        (Crisis.zone_secteurs), elle restreint encore le résultat. `zone` (optionnelle) désigne
        une Zone nommée du catalogue de l'institution (ex: "Quartier Nord") pour restreindre
        encore À L'INTÉRIEUR de la commune -- les deux se combinent, aucune n'élargit jamais."""
        from .habitations import commune_dans_zone_module, perimetre_scan, scanner_ban_commune

        commune_code = (request.data.get('commune_code') or '').strip()
        if not commune_code:
            return Response({"error": "commune_code est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        crise_id = request.data.get('crise')
        if not crise_id:
            return Response({"error": "crise est obligatoire : le module d'estimation des dégâts est activé par crise."}, status=status.HTTP_400_BAD_REQUEST)
        environment = get_active_environment(request)
        crise = Crisis.objects.filter(pk=crise_id, environment=environment).first()
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        self._refuser_si_non_accede(commune_code, crise=crise)

        module = ModuleDegatsCrise.objects.filter(
            crise=crise, institution=request.user.institution, actif=True,
        ).first()
        if module and not commune_dans_zone_module(commune_code, None, module):
            return Response(
                {"error": "Cette commune est hors de la zone définie pour le module d'estimation des dégâts."},
                status=status.HTTP_403_FORBIDDEN,
            )

        zone = None
        zone_id = request.data.get('zone')
        if zone_id:
            zone = Zone.objects.filter(pk=zone_id, environment=environment).first()
            if zone is None:
                return Response({"error": "Zone introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        limite = perimetre_scan(crise, zone)

        # Option : ne garder que les adresses situées dans les zones de débordement officielles
        # Géorisques (demande utilisateur du 20/10/2026) -- se combine avec les autres filtres.
        couche_georisques = (request.data.get('georisques') or '').strip()
        libelle_georisques = None
        if couche_georisques:
            from .habitations import COUCHES_DEBORDEMENT_GEORISQUES, zones_georisques
            libelle_georisques = COUCHES_DEBORDEMENT_GEORISQUES.get(couche_georisques)
            if libelle_georisques is None:
                return Response({"error": "Scénario Géorisques inconnu."}, status=status.HTTP_400_BAD_REQUEST)
            zones = zones_georisques(commune_code, couche_georisques)
            if zones["erreur"]:
                return Response({"error": zones["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)
            if zones["polygone"] is None:
                return Response(
                    {"error": "Aucune zone de débordement Géorisques sur cette commune : les zones officielles "
                              "ne couvrent que les Territoires à Risque Important d'Inondation (TRI). "
                              "Relancez sans ce filtre."},
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )
            limite = zones["polygone"] if limite is None else limite.intersection(zones["polygone"])

        resultat = scanner_ban_commune(commune_code, polygone_limite=limite)
        if resultat["erreur"]:
            return Response({"error": resultat["erreur"]}, status=status.HTTP_502_BAD_GATEWAY)

        from django.contrib.gis.geos import Point

        # Déjà référencées POUR CETTE CRISE, dans cette zone (22/12/2026) : le relevé d'une crise
        # passée, ou un essai en démonstration, laissait la crise réelle sans aucune habitation.
        deja_connus = set(
            Habitation.objects.filter(commune_code=commune_code, ban_id__isnull=False,
                                      crise=crise, environment=environment)
            .values_list('ban_id', flat=True)
        )
        nouvelles = []
        for adresse in resultat["adresses"]:
            if adresse["ban_id"] and adresse["ban_id"] in deja_connus:
                continue  # déjà référencée lors d'un précédent scan -- pas de doublon
            if adresse["ban_id"]:
                deja_connus.add(adresse["ban_id"])
            nouvelles.append(Habitation(
                adresse=adresse["adresse"],
                location=Point(adresse["lon"], adresse["lat"], srid=4326),
                commune_code=commune_code,
                parcelle_cadastrale=adresse["parcelle_cadastrale"],
                ban_id=adresse["ban_id"],
                crise=crise,
                zone=zone,
                environment=environment,
            ))
        # En une transaction et par lots : des milliers de lignes écrites une à une tenaient la
        # requête, et une coupure en laissait la moitié.
        with transaction.atomic():
            Habitation.objects.bulk_create(nouvelles, batch_size=500)
        creees = len(nouvelles)

        audit_log(
            request=request, action_code="IMPORT_LISTE", objet_type="Habitation", objet_id=None,
            commentaire=(
                f"Estimation BAN commune {commune_code}"
                + (f" (zones Géorisques : {libelle_georisques})" if libelle_georisques else "")
                + f" : {creees} habitation(s) créée(s) sur "
                f"{len(resultat['adresses'])} adresse(s) trouvée(s) ({resultat['voies_totales']} voie(s), "
                f"{resultat['voies_en_echec']} en échec)"
            ),
        )
        return Response({
            "creees": creees,
            "adresses_trouvees": len(resultat["adresses"]),
            "voies_totales": resultat["voies_totales"],
            "voies_en_echec": resultat["voies_en_echec"],
            "filtre_georisques": libelle_georisques,
        })


class HabitationCommentaireViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Fil d'échange régulateur <-> propriétaire/locataire -- accès en lecture/écriture
    conditionné soit à la délégation sur la commune (agent), soit à un rattachement ACCEPTE
    pour cette habitation précise (particulier/entreprise), voir _accede."""

    queryset = HabitationCommentaire.objects.select_related('auteur', 'habitation').all()
    serializer_class = HabitationCommentaireSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ['habitation']
    # Un fil d'échange se lit et se complète (22/12/2026) : chacun modifiait ou supprimait les
    # messages de l'autre, et déplaçait un message vers une autre habitation.
    http_method_names = ['get', 'post', 'head', 'options']

    def _accede(self, habitation):
        from .habitations import institution_accede_commune
        if institution_accede_commune(self.request, habitation.commune_code):
            return True
        return RattachementHabitation.objects.filter(
            habitation=habitation, utilisateur=self.request.user,
            statut=StatutRattachementHabitation.ACCEPTE,
        ).exists()

    def get_queryset(self):
        qs = super().get_queryset()
        habitation_id = self.request.query_params.get('habitation')
        if not habitation_id:
            return qs.none()
        habitation = get_object_or_404(Habitation, pk=habitation_id)
        if not self._accede(habitation):
            return qs.none()
        return qs.filter(habitation=habitation)

    def perform_create(self, serializer):
        habitation = serializer.validated_data.get('habitation')
        if not self._accede(habitation):
            raise PermissionDenied("Vous n'avez pas accès à cette habitation.")
        serializer.save(auteur=self.request.user, environment=get_active_environment(self.request))


class HabitationHistoriqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Chronologie d'un bien, écrite par le serveur seul, lue par qui accède au bien
    (22/12/2026 : tout compte connecté la lisait et la réécrivait)."""
    queryset = HabitationHistorique.objects.select_related('auteur').all()
    serializer_class = HabitationHistoriqueSerializer
    filterset_fields = ['habitation']

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        rattachees = RattachementHabitation.objects.filter(
            utilisateur=self.request.user, statut=StatutRattachementHabitation.ACCEPTE).values('habitation_id')
        visible = Q(habitation_id__in=rattachees)
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            visible |= Q(habitation__in=_habitations_de_ma_zone(self.request))
        return qs.filter(visible)


class RattachementHabitationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Demande de rattachement propriétaire/locataire -- création en libre-service, SANS compte
    obligatoire (voir RattachementHabitation.__doc__), suivi ensuite par magic-link ou compte
    classique une fois acceptée."""

    queryset = RattachementHabitation.objects.select_related('habitation', 'utilisateur', 'traite_par').all()
    serializer_class = RattachementHabitationSerializer
    # Ni modification ni suppression (22/12/2026) : le demandeur déplaçait son rattachement
    # ACCEPTÉ vers une autre habitation par un simple PATCH. Une demande se dépose, puis la
    # commune l'accepte ou la refuse ; aucun écran ne fait autre chose.
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        from .habitations import institution_accede_commune
        qs = super().get_queryset()
        habitation_id = self.request.query_params.get('habitation')
        if habitation_id:
            qs = qs.filter(habitation_id=habitation_id)
        if admin_sans_filtre(self.request, self):
            return qs
        mes_communes = [
            h.commune_code for h in Habitation.objects.filter(
                pk__in=qs.values_list('habitation_id', flat=True)
            ).distinct()
            if institution_accede_commune(self.request, h.commune_code, crise=h.crise)
        ]
        return qs.filter(
            Q(habitation__commune_code__in=mes_communes) | Q(utilisateur=self.request.user)
        )

    def perform_create(self, serializer):
        email = (serializer.validated_data.get('email_demandeur') or '').strip().lower()
        if not email:
            raise ValidationError({"email_demandeur": "Obligatoire."})
        utilisateur = self.request.user if self.request.user.is_authenticated else None
        statut_existant = RattachementHabitation.objects.filter(
            habitation=serializer.validated_data.get('habitation'),
            # email_demandeur chiffré (voir core/crypto_fields.py) -- recherche exacte par
            # index aveugle.
            email_demandeur_bidx=blind_index(email),
            type_lien=serializer.validated_data.get('type_lien'),
            statut=StatutRattachementHabitation.EN_ATTENTE,
        ).exists()
        if statut_existant:
            raise ValidationError("Une demande identique est déjà en attente de traitement.")
        rattachement = serializer.save(
            utilisateur=utilisateur, email_demandeur=email,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="RattachementHabitation",
            objet_id=rattachement.id,
            commentaire=f"Demande de rattachement {rattachement.type_lien} : {email} -> {rattachement.habitation.adresse}",
        )

    def _traiter(self, request, pk, accepter: bool):
        from .habitations import institution_accede_commune
        rattachement = self.get_object()
        if not institution_accede_commune(request, rattachement.habitation.commune_code, crise=rattachement.habitation.crise):
            raise PermissionDenied("Vous n'avez pas de délégation pour gérer cette commune.")
        if rattachement.statut != StatutRattachementHabitation.EN_ATTENTE:
            return Response({"error": "Cette demande a déjà été traitée."}, status=status.HTTP_400_BAD_REQUEST)

        rattachement.statut = StatutRattachementHabitation.ACCEPTE if accepter else StatutRattachementHabitation.REFUSE
        rattachement.traite_par = request.user
        rattachement.date_traitement = timezone.now()
        if not accepter:
            rattachement.motif_refus = request.data.get('motif_refus') or None
        rattachement.save(update_fields=['statut', 'traite_par', 'date_traitement', 'motif_refus'])

        # L'institution qui TRAITE ce rattachement (voir institution_accede_commune ci-dessus,
        # qui a déjà vérifié que request.user.institution a bien les droits -- direct ou par
        # délégation -- sur cette commune) : jamais spéculatif, c'est la même institution que
        # le contrôle d'accès vient de valider.
        institution = getattr(request.user, 'institution', None)

        if accepter:
            utilisateur = rattachement.utilisateur
            if utilisateur is None:
                # Compare directement les deux index aveugles déjà calculés (même clé HMAC,
                # voir core/crypto_fields.py) -- évite de recalculer celui de email_demandeur.
                utilisateur = User.objects.filter(email_bidx=rattachement.email_demandeur_bidx).first()
            if utilisateur is None:
                # Le prénom est un CHAMP depuis le 11/11/2026 ; voir
                # RattachementHabitation.noms_pour_compte pour le repli des demandes
                # antérieures, qui n'en ont pas.
                prenom, patronyme = rattachement.noms_pour_compte
                utilisateur = User.objects.create_user(
                    username=rattachement.email_demandeur, email=rattachement.email_demandeur,
                    password=None, first_name=prenom, last_name=patronyme,
                    phone_number=rattachement.telephone_demandeur or None,
                    type=UserRole.SIMPLE_USER, is_active=True,
                )
            rattachement.utilisateur = utilisateur
            rattachement.save(update_fields=['utilisateur'])

            dossier = _dossier_pour_habitation(rattachement.habitation, request)
            populate_dossier_participants_and_notify(
                dossier, demandeur=utilisateur,
                notification_titre="Rattachement accepté sur un dossier dégâts",
                notification_message=(
                    f"Le rattachement de {rattachement.identite_demandeur} "
                    f"({rattachement.get_type_lien_display()}) "
                    f"à « {rattachement.habitation.adresse} » a été accepté : le dossier {dossier.numero} "
                    "nécessite une affectation."
                ),
            )

            suivi_link = build_magic_link(
                request, utilisateur, "magic-login", next_url=f"/habitation-suivi/{rattachement.habitation.id}",
                destinataire=rattachement.email_demandeur,
            )
            try:
                send_branded_mail_env_aware(
                    request, institution,
                    subject="Votre rattachement à une habitation a été accepté",
                    message=(
                        f"Bonjour {rattachement.salutation_demandeur},\n\n"
                        f"Votre demande de rattachement ({rattachement.get_type_lien_display()}) à "
                        f"l'habitation « {rattachement.habitation.adresse} » a été acceptée.\n\n"
                        f"Vous pouvez suivre son état et échanger avec le référent en charge du dossier ici :\n{suivi_link}\n\n"
                        "{signature}"
                    ),
                    recipient_list=[rattachement.email_demandeur],
                    fail_silently=True,
                )
            except Exception:
                pass
        else:
            try:
                send_branded_mail_env_aware(
                    request, institution,
                    subject="Votre demande de rattachement n'a pas été acceptée",
                    message=(
                        f"Bonjour {rattachement.salutation_demandeur},\n\n"
                        f"Votre demande de rattachement ({rattachement.get_type_lien_display()}) à "
                        f"l'habitation « {rattachement.habitation.adresse} » n'a pas été acceptée."
                        + (f"\n\nMotif : {rattachement.motif_refus}" if rattachement.motif_refus else "")
                        + "\n\n{signature}"
                    ),
                    recipient_list=[rattachement.email_demandeur],
                    fail_silently=True,
                )
            except Exception:
                pass

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="RattachementHabitation",
            objet_id=rattachement.id,
            commentaire=f"Rattachement {'accepté' if accepter else 'refusé'} : {rattachement.email_demandeur}",
        )
        return Response(RattachementHabitationSerializer(rattachement, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def accepter(self, request, pk=None):
        return self._traiter(request, pk, accepter=True)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        return self._traiter(request, pk, accepter=False)

    @action(detail=True, methods=['get'])
    def preview(self, request, pk=None):
        from .habitations import institution_accede_commune
        rattachement = self.get_object()
        if not rattachement.justificatif:
            return Response(status=404)
        accede = institution_accede_commune(
            request, rattachement.habitation.commune_code, crise=rattachement.habitation.crise,
        ) or (request.user.is_authenticated and rattachement.utilisateur_id == request.user.id)
        if not accede:
            return Response(status=403)
        return FileResponse(open(rattachement.justificatif.path, "rb"))


class PlanViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Dispositif pré-enregistré d'une institution (voir Plan) : sous-ensemble d'équipes/points/
    zones déjà existants, activable en un geste sur une crise réelle (voir `activer`)."""

    queryset = Plan.objects.select_related('institution').prefetch_related(
        'zones', 'equipes', 'points',
        'risques__risque_type', 'contacts_internes__utilisateur', 'interlocuteurs',
    ).all()
    serializer_class = PlanSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'activer'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = _filter_actif(self.request, super().get_queryset())
        # `?institution=` RESTREINT, il n'élargit jamais (21/11/2026) : il court-circuitait le
        # filtre, et tout acteur institutionnel pouvait alors lire, modifier ou supprimer le
        # plan ou le découpage d'une autre institution.
        institution_ids = [v for v in self.request.query_params.getlist('institution') if v]
        if institution_ids:
            qs = qs.filter(institution_id__in=institution_ids)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def _verifier_contenu(self, institution, donnees, plan=None):
        """Ce qu'on inscrit à un plan relève de son institution et de sa zone (22/12/2026) : on y
        inscrivait les équipes, les points, les contacts et les zones de n'importe quelle autre
        institution, y compris de l'autre zone (réel / démonstration), et l'activation les
        engageait. Seul ce qui est AJOUTÉ est jugé : un plan ancien reste enregistrable."""
        from .pilotage_centres import institutions_du_point
        environment = plan.environment if plan is not None else get_active_environment(self.request)
        publique = institution is not None and _institution_est_publique(institution)
        erreurs = {}

        def ajoutes(champ):
            deja = set(getattr(plan, champ).values_list("pk", flat=True)) if plan is not None else set()
            return [o for o in (donnees.get(champ) or []) if o.pk not in deja]

        def refuser(champ, objet, motif):
            erreurs.setdefault(f"{champ}_ids", []).append(f"{objet} : {motif}")

        for champ in ("zones", "equipes", "points", "risques", "contacts_internes", "interlocuteurs"):
            for objet in ajoutes(champ):
                if getattr(objet, "environment", environment) != environment:
                    refuser(champ, objet, "n'est pas de cette zone (réel / démonstration).")
        for equipe in ajoutes("equipes"):
            # Une collectivité inscrit à SON plan les équipes qu'elle accepte chez elle ; une
            # association ou une entreprise n'y inscrit que les siennes.
            if not publique and institution.id not in (equipe.institution_id, equipe.institution_delegataire_id):
                refuser("equipes", equipe, "n'est pas une équipe de votre institution.")
        for point in ajoutes("points"):
            tenu_par = institutions_du_point(point)
            if tenu_par and institution.id not in tenu_par:
                refuser("points", point, "est tenu par une autre institution.")
        for champ in ("zones", "risques", "contacts_internes"):
            for objet in ajoutes(champ):
                if getattr(objet, "institution_id", None) not in (None, institution.id):
                    refuser(champ, objet, "appartient à une autre institution.")
        if erreurs:
            raise ValidationError(erreurs)

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        self._verifier_contenu(institution, serializer.validated_data)
        plan = serializer.save(institution=institution, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Plan",
            objet_id=plan.id,
            commentaire=f"Création plan : {plan.nom} ({institution.nom})",
        )

    def perform_update(self, serializer):
        plan = serializer.instance
        self._verifier_contenu(plan.institution, serializer.validated_data, plan)
        serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="Plan", objet_id=plan.id,
                  commentaire=f"Modification du plan : {plan.nom}")

    def perform_destroy(self, instance):
        instance.actif = False
        instance.save(update_fields=['actif'])

    @action(detail=True, methods=["post"])
    def activer(self, request, pk=None):
        """Applique un sous-ensemble choisi des équipes/points du plan à une crise réelle
        (existante ou créée à la volée) : `equipes` peut ajuster les thèmes de chaque équipe
        pour cette activation précise (sinon ses thèmes actuels sont conservés tels quels),
        `points` les rattache simplement à la crise. Idempotent : ré-appeler pour ajouter une
        équipe plus tard dans la même crise ne casse rien. N'affecte jamais les équipes/points
        eux-mêmes de façon destructive — voir Plan (docstring) et le point de vigilance sur
        `cloturer()` dans le plan d'implémentation. `get_object()` s'appuie sur `get_queryset()`
        (scopé à l'institution de l'appelant, ou admin) : un plan d'une autre institution renvoie
        déjà 404 avant d'atteindre ce code, pas besoin d'un contrôle de permission distinct ici."""
        plan = self.get_object()

        crise_id = request.data.get('crise_id')
        nouvelle_crise = request.data.get('nouvelle_crise')
        # Une collectivité qui a inscrit une équipe à SON plan l'a, par là même, acceptée.
        plan_public = plan.institution is not None and _institution_est_publique(plan.institution)
        demandees = [e.get('team_id') for e in (request.data.get('equipes') or []) if e.get('team_id')]
        if crise_id:
            from . import role_crise
            crise = Crisis.objects.filter(pk=crise_id, environment=get_active_environment(request)).first()
            if not crise:
                return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
            if not role_crise.est_membre(request, crise):
                raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
            if not plan_public:
                for t in plan.equipes.filter(pk__in=demandees).select_related('institution__type'):
                    _exiger_equipe_admise(t, crise)
        elif nouvelle_crise:
            # Avant de créer la crise : refusée ensuite, chaque essai en laissait une de plus.
            if not plan_public and any(
                    t.institution is not None and not _institution_est_publique(t.institution)
                    for t in plan.equipes.filter(pk__in=demandees).select_related('institution__type')):
                raise PermissionDenied("Une association engage ses équipes sur une crise ouverte par une collectivité : "
                                       "proposez votre aide depuis la page Crises.")
            crisis_serializer = CrisisSerializer(data=nouvelle_crise, context={'request': request})
            crisis_serializer.is_valid(raise_exception=True)
            crise = _declarer_une_crise(request, crisis_serializer)
        else:
            return Response(
                {"error": "Précisez crise_id (crise existante) ou nouvelle_crise (à créer)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        plan_team_ids = set(plan.equipes.values_list('id', flat=True))
        plan_point_ids = set(plan.points.values_list('id', flat=True))

        equipes_activees = []
        for entry in (request.data.get('equipes') or []):
            team_id = entry.get('team_id')
            team = Team.objects.filter(pk=team_id, id__in=plan_team_ids).first()
            if not team:
                continue
            team.assigned_crises.add(crise)   # admises plus haut, avant toute écriture
            themes_ids = entry.get('themes_ids')
            # Les thèmes PERMANENTS d'une équipe ne se réécrivent que par qui en répond
            # (22/12/2026) : l'activation du plan d'une mairie réécrivait ceux de l'équipe
            # d'une association inscrite à ce plan.
            if themes_ids is not None and _appartient_a_equipe(request, team):
                team.themes.set(themes_ids)
            equipes_activees.append(team)

        points_actives, points_occupes = [], []
        for point_id in (request.data.get('points') or []):
            point = PointOperationnel.objects.filter(pk=point_id, id__in=plan_point_ids).select_related('crise').first()
            if not point:
                continue
            # Un point qui sert sur une autre crise ouverte y reste : l'activer ici l'en détachait.
            if point.crise_id and point.crise_id != crise.id and point.crise.end_date is None:
                points_occupes.append(point)
                continue
            point.crise = crise
            point.save(update_fields=['crise'])
            points_actives.append(point)

        audit_log(
            request=request,
            action_code="ACTIVATION",
            objet_type="Plan",
            objet_id=plan.id,
            crise=crise,
            commentaire=(
                f"Activation du plan {plan.nom} sur la crise {crise.name} "
                f"({len(equipes_activees)} équipe(s), {len(points_actives)} point(s))"
            ),
        )

        _notifier_activation_plan(request, crise, equipes_activees, points_actives)

        # Le stock (MaterielPoint) n'a jamais besoin d'être répliqué à l'activation : il n'est
        # jamais lié à une crise (voir Plan/MaterielPoint, docstrings), donc du stock déjà
        # entré sur un point encore "prévu" reste sur ce même point une fois activé. Seules les
        # missions modélisées (PlanMissionModele) n'existent pas encore avant l'activation.
        dossiers_crees = []
        for team in equipes_activees:
            for modele in plan.missions_modeles.filter(equipe=team):
                # Idempotent, comme le reste de activer() : ne pas recréer une mission déjà
                # instanciée depuis ce modèle sur cette même crise (ex: équipe réactivée après
                # coup dans le même appel de plan).
                if Mission.objects.filter(crise=crise, modele_origine=modele).exists():
                    continue
                dossiers_crees.append(_instancier_mission_modele(request, modele, team, crise))

        return Response({
            "crise": CrisisSerializer(crise, context={'request': request}).data,
            "equipes_activees": [str(t.id) for t in equipes_activees],
            "points_actives": [str(p.id) for p in points_actives],
            "points_occupes": [{"id": str(p.id), "nom": p.nom, "crise": p.crise.name} for p in points_occupes],
            "dossiers_crees": [str(d.id) for d in dossiers_crees],
        })


class PlanMissionModeleViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Modèles de mission pré-enregistrés dans un Plan (voir PlanMissionModele) — instanciés en
    vraies Mission/Dossier à l'activation de l'équipe correspondante (PlanViewSet.activer)."""

    queryset = PlanMissionModele.objects.select_related('plan', 'equipe', 'referent').all()
    serializer_class = PlanMissionModeleSerializer
    filterset_fields = ["plan", "equipe"]

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(plan__institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        plan_id = self.request.data.get('plan')
        plan = get_object_or_404(Plan, pk=plan_id)
        if not administre(self.request, plan) and not ContactInstitution.objects.filter(
            utilisateur=self.request.user, institution=plan.institution, actif=True
        ).exists():
            raise PermissionDenied("Vous ne pouvez créer un modèle de mission que pour un plan de votre institution.")

        equipe = serializer.validated_data.get('equipe')
        if not plan.equipes.filter(pk=equipe.pk).exists():
            raise ValidationError({"equipe": "Cette équipe ne fait pas partie du plan."})

        modele = serializer.save(plan=plan, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="PlanMissionModele",
            objet_id=modele.id,
            commentaire=f"Modèle de mission « {modele.titre} » ajouté au plan {plan.nom} ({modele.equipe.name})",
        )


def _assurer_membre_salon_sans_bloquer(user, room_id, nom):
    """Fait rejoindre le salon Matrix de l'équipe à un cadre qui la consulte sans en être membre
    (voir matrix.assurer_membre_salon). Un confort, pas une condition : si Synapse refuse
    (débit limité, indisponible), les messages s'affichent quand même -- c'était une erreur 500
    sur tout le panneau jusqu'au 22/10/2026. Retenté au rafraîchissement suivant."""
    from .matrix import assurer_membre_salon
    try:
        assurer_membre_salon(user, room_id, displayname=nom)
    except requests.RequestException as exc:
        logger.warning("Adhésion au salon Matrix %s reportée pour %s : %s", room_id, user.pk, exc)


class TeamViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    # TeamSerializer déréférence aussi institution/institution_delegataire/regulateur (FK) et
    # themes/competences/assigned_informations (M2M) en plus de ce qui était déjà prefetch —
    # 77 requêtes mesurées pour 13 équipes DEMO avant cet ajout. mission_active(.crise)/
    # canal_meshcore/canal_meshtastic/salon_matrix ajoutés avec les fonctionnalités du même nom
    # (voir TeamSerializer) — sans ça, chacun requêtait une fois par équipe (régression mesurée
    # par test_query_optimization.py ; salon_matrix avait été oublié ici lors de son ajout le
    # 24/09, retrouvé en creusant une lenteur signalée sur la vue équipe).
    queryset           = Team.objects.prefetch_related(
        'members',
        Prefetch('assigned_offers', queryset=Offer.objects.select_related('offer_type')),
        'assigned_crises', 'assigned_requests', 'sous_equipes',
        'themes', 'competences', 'assigned_informations',
        # `salons_matrix` est PRÉCHARGÉ et non plus select_related : depuis le 11/11/2026 une
        # équipe porte plusieurs salons (Encadrement / Intervenants), ce n'est plus un
        # OneToOne. Le préchargement reste indispensable -- c'est exactement sur ce champ
        # qu'un N+1 avait été payé (voir test_query_optimization.py).
        'salons_matrix',
        'membres_encadrement',
    ).select_related(
        'leader', 'equipe_parente', 'institution', 'institution_delegataire', 'regulateur',
        'mission_active', 'mission_active__crise', 'canal_meshcore', 'canal_meshtastic',
    ).all()
    serializer_class   = TeamSerializer

    def get_permissions(self):
        # AVANT ce correctif, list/create/update/destroy n'avaient aucune restriction propre :
        # n'importe quel compte authentifié pouvait lister toutes les équipes (zones, membres),
        # en créer, ou modifier n'importe laquelle — y compris se nommer soi-même leader/
        # régulateur d'une équipe à laquelle il n'appartient pas (vérifié en le reproduisant).
        # retrieve reste ouvert à tout authentifié : un bénévole doit pouvoir consulter SA
        # propre équipe (voir "vue équipe"), déjà distribuée par ID via mes-equipes/l'email
        # d'association, jamais par une liste publique.
        # La liste, aussi au bureau d'une association (16/12/2026) : il compose ses équipes
        # depuis la page Membres, quel que soit le type de son compte.
        if self.action == 'list':
            return [IsInstitutionalActorOrBureau()]
        # Composer et organiser ses équipes depuis la page Membres (16/12/2026) : le bureau d'une
        # association le fait quel que soit le type de son compte ; chaque action vérifie
        # ensuite peut_gerer_equipe sur l'équipe visée.
        if self.action in ('definir_encadrement', 'creer_equipe', 'modifier_structure', 'retirer_membres'):
            return [IsInstitutionalActorOrBureau()]
        if self.action in (
            'create', 'update', 'partial_update', 'destroy',
            'inviter_membre', 'definir_mission', 'assigner_ressource', 'retirer_ressource',
            'definir_delegation', 'retirer_delegation', 'creer_dossier',
            'lier_point', 'delier_point',
            'rattacher_equipe', 'detacher_equipe',
            'definir_statut_ressource', 'reactiver', 'vue_mairie', 'equipes_institution', 'institutions_liees',
            'ressources_mobilisees', 'assigner_crise', 'provisionner_canal_meshcore',
            'provisionner_canal_meshtastic', 'provisionner_salon_matrix', 'designer_rcsc', 'depuis_offres',
        ):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action in ('reactiver', 'supprimer'):   # aussi les équipes désactivées
            return qs
        qs = _filter_actif(self.request, qs)
        if self.action == 'list':
            # retrieve reste ouvert (voir get_permissions ci-dessus : un bénévole doit pouvoir
            # consulter SA propre équipe même hors de sa zone) — seule la liste est réduite à
            # la zone de compétence de l'appelant, généralisant le filtre déjà appliqué par
            # vue_mairie (qui ne couvrait que le niveau commune) à tous les niveaux.
            dans_la_zone = filter_queryset_to_viewer_zone(
                self.request, qs,
                resolver=lambda niveau, code: Q(**{
                    f"institution__{SECTEUR_CHAMP_PAR_NIVEAU[niveau]}": code
                }),
            )
            # Les équipes de sa propre institution, toujours (21/11/2026) : une association
            # agréée n'a pas de commune à elle, et le filtre par zone ne lui montrait que les
            # équipes des mairies qui l'avaient acceptée — jamais son arborescence de
            # coordination (national, zones, régions, départements) ni ses équipes de terrain.
            # Celle dont l'appelant adopte le point de vue : pour un administrateur placé dans
            # une autre institution, celle-là et non la sienne (core/perimetre_admin.py).
            # Les équipes qu'une association a engagées sur une crise que l'appelant pilote
            # (15/12/2026) : la mairie les régule même si l'association vient d'ailleurs.
            engagees = Q(pk__in=self._equipes_engagees_chez_moi().values('pk'))
            # Et celles des associations dont il est au bureau (16/12/2026).
            engagees |= Q(institution_id__in=_institutions_gouvernees(self.request.user))
            institution = institution_regardee(self.request)
            if institution is not None:
                return qs.filter(Q(pk__in=dans_la_zone.values('pk')) | Q(institution=institution) | engagees)
            return qs.filter(Q(pk__in=dans_la_zone.values('pk')) | engagees)
        return qs

    def _equipes_engagees_chez_moi(self):
        from .mobilisations import equipes_regulees
        return Team.objects.filter(pk__in=equipes_regulees(self.request))

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reactiver(self, request, pk=None):
        """Réactive une équipe désactivée (voir perform_destroy)."""
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        team.actif = True
        team.save(update_fields=['actif'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Réactivation équipe : {team.name}",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="designer-rcsc", permission_classes=[IsInstitutionalActor])
    def designer_rcsc(self, request, pk=None):
        """Bascule est_equipe_rcsc -- réservé à l'autorité locale de l'institution de l'équipe
        (ou ADMIN) : désigner sa RCSC est une décision structurante (elle conditionne l'accès au
        registre des personnes vulnérables, voir core/vulnerabilites.py), pas une simple édition
        d'équipe ouverte à tout acteur institutionnel."""
        team = self.get_object()
        role = get_effective_role(request)
        if not administre(request, team):
            institution = getattr(request.user, 'institution', None)
            if not (role == UserRole.LOCAL_AUTHORITY and institution is not None and institution.id == team.institution_id):
                raise PermissionDenied("Seule l'autorité locale de cette institution peut désigner sa RCSC.")
        team.est_equipe_rcsc = not team.est_equipe_rcsc
        team.save(update_fields=['est_equipe_rcsc'])
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"RCSC {'désignée' if team.est_equipe_rcsc else 'retirée'} : {team.name}",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Toutes les équipes de la commune de l'institution appelante, toutes institutions
        confondues (mairie + associations/AASC locales) — alimente le tableau de bord "Vue
        collectivité", volontairement large. Pour "mes équipes au sens strict" (une seule
        institution, ex: le wizard de démarrage de crise), voir equipes_institution ci-dessous."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        queryset = self.get_queryset().filter(institution__commune_code=commune_code)
        return Response(self.get_serializer(queryset, many=True).data)

    @action(detail=False, methods=["get"], url_path='equipes-institution', permission_classes=[IsInstitutionalActor])
    def equipes_institution(self, request):
        """Équipes de la SEULE institution de l'utilisateur appelant — contrairement à
        vue_mairie (toutes les institutions de la commune) et à mes_equipes (équipes dont
        l'utilisateur est membre/chef/régulateur, tous établissements confondus), utilisé là où
        on veut retrouver strictement les équipes déjà créées PAR sa propre institution (ex:
        étape "Équipes" du wizard de démarrage de crise, pour ne proposer que les équipes
        pré-enregistrées de l'appelant, sans mélanger celles d'autres institutions). Résolue via
        ContactInstitution (actif, le premier trouvé) — même source que _resolve_institution_for_new_team
        et UserSerializer.get_institution_id, pour que "mes équipes" corresponde exactement à
        l'institution qui recevra une équipe créée à la volée depuis ce même wizard, jamais le
        FK User.institution brut qui peut diverger."""
        if _est_administrateur_plateforme(request) and not admin_sans_filtre(request, self):
            # Administrateur regardant une institution : « mes équipes » sont les siennes.
            institution = institution_regardee(request)
        else:
            contact = ContactInstitution.objects.filter(
                utilisateur=request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte : contactez un administrateur."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        queryset = self.get_queryset().filter(institution=institution)
        return Response(self.get_serializer(queryset, many=True).data)

    def perform_destroy(self, instance):
        if not peut_gerer_equipe(self.request, instance):
            raise PermissionDenied(MESSAGE_REFUS)
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="Team",
            objet_id=instance.id,
            commentaire=f"Désactivation équipe : {instance.name}",
        )

    @staticmethod
    def _verifier_crises(serializer, institution, delegataire, deja=()):
        """Les crises ajoutées depuis la fiche de l'équipe suivent la même règle que les autres
        chemins (voir _rattacher_equipe_a_crise)."""
        from types import SimpleNamespace
        equipe = SimpleNamespace(institution=institution, institution_delegataire=delegataire)
        for crise in serializer.validated_data.get('assigned_crises') or []:
            refus = None if crise.pk in deja else _refus_equipe_privee_sur_crise(equipe, crise)
            if refus:
                raise PermissionDenied(refus)

    def perform_create(self, serializer):
        parente = serializer.validated_data.get('equipe_parente')
        if parente is not None and not peut_gerer_equipe(self.request, parente):
            raise PermissionDenied(MESSAGE_REFUS)
        # Une équipe ne doit pas rester livrée à elle-même : rattachée par défaut à
        # l'institution du créateur si aucune n'est explicitement fournie — pas d'erreur si le
        # créateur lui-même n'en a pas (compte encore non rattaché), l'équipe reste alors sans
        # institution comme avant ce changement, plutôt que de bloquer sa création.
        demandee = serializer.validated_data.get('institution')
        # L'institution du payload n'était pas vérifiée (21/11/2026) : on pouvait créer une
        # équipe chez n'importe quelle institution, et y entrer par ses salons.
        if demandee is not None and not _appartient_a_institution(self.request, demandee):
            raise PermissionDenied("Vous ne pouvez créer une équipe que pour votre institution.")
        institution = demandee or getattr(self.request.user, 'institution', None)
        _refuser_equipe_homonyme(serializer.validated_data.get('name'), institution,
                                 get_active_environment(self.request))
        self._verifier_crises(serializer, institution, serializer.validated_data.get('institution_delegataire'))
        team = serializer.save(environment=get_active_environment(self.request), institution=institution)
        if 'themes' in serializer.validated_data and 'competences' not in serializer.validated_data:
            _synchroniser_competences_des_domaines(team, [])

        # Spécialités de la fiche -> affectations sur les crises de l'équipe (voir la docstring).
        affecter_competences_aux_crises(team, self.request)

        if institution is not None:
            _notify_institution_referent_of_team(team, institution, self.request)

        # Les salons de l'équipe naissent avec elle (13/11/2026) : voir
        # core/matrix.py, provisionner_salons_equipe. Les membres y sont inscrits par le pont,
        # en continu — y compris ceux qui rejoindront l'équipe demain.
        from .matrix import provisionner_salons_equipe

        provisionner_salons_equipe(team, get_active_environment(self.request), self.request)

        for membre in team.members.all():
            _notify_new_team_member(team, membre, self.request)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Création équipe : {team.name}",
        )

    def perform_update(self, serializer):
        # Un PATCH générique n'était jusqu'ici scopé par AUCUNE vérification d'appartenance :
        # tout acteur institutionnel de la plateforme (n'importe quelle institution) pouvait
        # modifier N'IMPORTE QUELLE équipe tierce (membres, chef, régulateur, couleur...) tant
        # qu'il ne touchait pas le champ `institution` lui-même (seul champ déjà gardé, voir
        # plus bas). Une équipe encore sans institution (cas normal, voir perform_create) reste
        # ouverte à tout acteur institutionnel, comme avant ce correctif.
        instance = serializer.instance
        if 'name' in serializer.validated_data:
            _refuser_equipe_homonyme(serializer.validated_data['name'],
                                     serializer.validated_data.get('institution', instance.institution),
                                     instance.environment, sauf=instance)
        if instance.institution_id and not _appartient_a_equipe(self.request, instance):
            raise PermissionDenied(
                "Vous ne pouvez modifier que les équipes de votre institution (ou de l'institution déléguée)."
            )
        if not peut_gerer_equipe(self.request, instance):
            raise PermissionDenied(MESSAGE_REFUS)

        # Changer l'institution responsable est une décision structurante : réservée à
        # l'institution ACTUELLE de l'équipe (jamais à la déléguée, ni à une institution tierce)
        # — avant ce correctif, n'importe quel acteur institutionnel pouvait réaffecter
        # n'importe quelle équipe via un PATCH générique, sans contrôle ni trace. Une équipe
        # SANS institution actuelle (cas normal, voir perform_create — c'est même le cas de
        # toutes les équipes DEMO créées jusqu'ici) est un cas à part : `_appartient_a_institution`
        # ne peut par construction jamais être vrai pour `None` (aucun ContactInstitution n'a
        # institution=NULL), ce qui bloquerait DÉFINITIVEMENT toute première affectation — donc
        # tout acteur institutionnel peut poser l'institution d'une équipe encore orpheline,
        # cohérent avec le paragraphe ci-dessus (déjà ouverte à tout acteur institutionnel tant
        # qu'elle n'a pas d'institution).
        previous_institution = instance.institution
        new_institution = serializer.validated_data.get('institution', previous_institution)
        institution_changed = new_institution != previous_institution
        if (
            institution_changed
            and previous_institution is not None
            and not _appartient_a_institution(self.request, previous_institution)
        ):
            raise PermissionDenied(
                "Seule l'institution responsable actuelle peut changer l'institution de l'équipe."
            )

        # Un membre ajouté qui appartient DÉJÀ à une institution tierce (via ContactInstitution)
        # doit que celle-ci soit "autorisée" pour cette équipe : la sienne, sa déléguée, ou une
        # institution co-impliquée avec elle sur une même crise (voir _institutions_liees/
        # institutions_liees) — jusqu'ici seul le frontend restreignait le sélecteur de
        # candidats, rien ne l'empêchait côté serveur (member_ids n'était pas validé). Un membre
        # SANS AUCUNE institution (bénévole ordinaire, cas normal — la plupart des membres
        # d'équipe, ex: l'auteur d'une offre rattaché automatiquement depuis ReportingComponent)
        # reste toujours ajoutable : seule l'affiliation à une institution tierce est bloquée.
        # Un admin plateforme n'est pas concerné par cette limite.
        previous_member_ids = set(instance.members.values_list('id', flat=True))
        if 'members' in serializer.validated_data and instance.institution_id and not administre(self.request, instance):
            added_ids = {u.id for u in serializer.validated_data['members']} - previous_member_ids
            if added_ids:
                allowed_institution_ids = {instance.institution_id}
                if instance.institution_delegataire_id:
                    allowed_institution_ids.add(instance.institution_delegataire_id)
                allowed_institution_ids.update(
                    _institutions_liees(instance).values_list('id', flat=True)
                )
                disallowed_ids = set(
                    ContactInstitution.objects.filter(utilisateur_id__in=added_ids, actif=True)
                    .exclude(institution_id__in=allowed_institution_ids)
                    .values_list('utilisateur_id', flat=True)
                )
                if disallowed_ids:
                    raise ValidationError({
                        "member_ids": "Certains membres ajoutés appartiennent à une institution tierce "
                        "non autorisée pour cette équipe (ni la sienne, ni sa déléguée, ni une "
                        "institution co-impliquée sur une même crise)."
                    })

        # Une demande ajoutée à assigned_requests via ce PATCH générique (voir teams.component,
        # onglet "Demandes assignées") doit créer son dossier de suivi exactement comme
        # RequestViewSet.assign_team/bulk_assign_mission — avant ce correctif, ce chemin
        # touchait directement le M2M (ModelSerializer.update() par défaut, aucune logique
        # dédiée) sans jamais appeler _assign_request_to_team : la demande apparaissait bien
        # dans "Demandes assignées" mais aucun dossier n'était créé, contrairement à ce que
        # documente TeamsComponent (voir son commentaire sur assignedRequests) et à ce
        # qu'affichent RequestViewSet.assign_team/bulk_assign_mission pour toute autre voie
        # d'affectation. Calculé AVANT serializer.save() : _assign_request_to_team fait son
        # propre `.add()` (idempotent), le `.set()` du serializer juste après retombe sur la
        # même liste cible, sans effet une fois la demande déjà ajoutée ici.
        self._verifier_crises(serializer, new_institution, instance.institution_delegataire,
                              deja=set(instance.assigned_crises.values_list('pk', flat=True)))
        # Offres et signalements AJOUTÉS par la fiche : même règle que par les gestes dédiés.
        for champ in ('assigned_offers', 'assigned_informations'):
            if champ in serializer.validated_data:
                deja_la = set(getattr(instance, champ).values_list('pk', flat=True))
                for objet in serializer.validated_data[champ]:
                    refus = None if objet.pk in deja_la else _refus_de_prendre_la_ressource(self.request, instance, objet)
                    if refus:
                        raise PermissionDenied(refus)
        previous_request_ids = set(instance.assigned_requests.values_list('id', flat=True))
        if 'assigned_requests' in serializer.validated_data:
            added_request_ids = {r.id for r in serializer.validated_data['assigned_requests']} - previous_request_ids
            for demande in Request.objects.filter(id__in=added_request_ids):
                _assign_request_to_team(demande, instance, self.request)

        anciens_domaine_ids = list(instance.themes.values_list('id', flat=True))

        # Ne notifier que les membres réellement NOUVEAUX (jamais ceux déjà présents avant
        # cette modification, pour ne pas ré-envoyer le mail à chaque édition de l'équipe qui
        # ne touche pas member_ids, ex: changement de couleur ou de zone).
        team = serializer.save()

        # Domaines modifiés seuls (fiche équipe) : les compétences liées suivent. Si le client
        # envoie aussi competence_ids, c'est un choix explicite, laissé tel quel.
        if 'themes' in serializer.validated_data and 'competences' not in serializer.validated_data:
            _synchroniser_competences_des_domaines(team, anciens_domaine_ids)

        # Spécialités de la fiche -> affectations sur les crises de l'équipe (voir la docstring).
        # Couvre aussi bien une compétence ajoutée qu'une crise nouvellement affectée à l'équipe.
        affecter_competences_aux_crises(team, self.request)

        if institution_changed:
            audit_log(
                request=self.request,
                action_code="MODIFICATION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=(
                    f"Institution responsable — "
                    f"{previous_institution.nom if previous_institution else 'aucune'} → "
                    f"{new_institution.nom if new_institution else 'aucune'}"
                ),
            )

        current_member_ids = set(team.members.values_list('id', flat=True))
        new_members = team.members.filter(id__in=current_member_ids - previous_member_ids)
        for membre in new_members:
            _notify_new_team_member(team, membre, self.request)
            # Chemin RÉEL d'ajout de membre utilisé par l'écran de sélection (PATCH
            # member_ids) -- contrairement à inviter_membre (action séparée), ce chemin
            # n'envoyait jusqu'ici ni les infos MeshCore/Meshtastic ni rien côté Matrix (le
            # salon, une fois provisionné, se synchronise de toute façon tout seul via
            # matrix-bridge, voir _assurer_salon_matrix). Demande explicite du 2026-10-05 :
            # "si je rajoute un intervenant à l'équipe, ça lui envoie les informations de
            # connexion mt/mc".
            _assurer_canal_meshtastic_et_notifier(self.request, team, membre)
            _assurer_canal_meshcore_et_notifier(self.request, team, membre)

        # Journalise l'ajout/retrait de membres — jusqu'ici la seule action de TeamViewSet non
        # tracée dans la main courante (voir AuditLogViewSet, onglet Historique de l'équipe).
        added = current_member_ids - previous_member_ids
        removed = previous_member_ids - current_member_ids
        if added or removed:
            # nom-reel-assume: trace de main courante -- un journal d'audit ne doit pas mentir ;
            # ses lecteurs sont administrateurs (consultation globale réservée au super-admin).
            noms = lambda ids: ", ".join(
                (f"{u.first_name} {u.last_name}".strip() or u.username)
                for u in User.objects.filter(id__in=ids)
            )
            parts = []
            if added:
                parts.append(f"ajouté(s) : {noms(added)}")
            if removed:
                parts.append(f"retiré(s) : {noms(removed)}")
            audit_log(
                request=self.request,
                action_code="MODIFICATION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=f"Membres — {' / '.join(parts)}",
            )

    @action(detail=True, methods=['post'], url_path='quitter')
    def quitter(self, request, pk=None):
        """Quitter une équipe (23/11/2026, Sylvain : « ne plus être dans ces missions sans les
        supprimer »). Seul le compte de l'appelant sort : de ses membres, de son encadrement, et
        de son rôle de chef ou de régulateur s'il l'avait. L'équipe, ses missions et ses dossiers
        restent. Main courante."""
        team = Team.objects.filter(pk=pk).first()
        if team is None:
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_404_NOT_FOUND)
        user = request.user
        roles = []
        if team.members.filter(pk=user.pk).exists():
            team.members.remove(user)
            roles.append("membre")
        if team.membres_encadrement.filter(pk=user.pk).exists():
            team.membres_encadrement.remove(user)
            roles.append("encadrement")
        champs = []
        if team.leader_id == user.id:
            team.leader = None
            champs.append("leader")
            roles.append("chef d'équipe")
        if team.regulateur_id == user.id:
            team.regulateur = None
            champs.append("regulateur")
            roles.append("régulateur")
        if champs:
            team.save(update_fields=champs)
        if not roles:
            return Response({"error": "Vous ne faites pas partie de cette équipe."}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"{nom_affichable(user, request) or user.username} a quitté l'équipe {team.name} ({', '.join(roles)})")
        return Response({"quitte": True, "roles": roles})

    @action(detail=False, methods=['get'], url_path='mes-equipes')
    def mes_equipes(self, request):
        """Équipes dont l'utilisateur connecté est membre, chef ou régulateur — point d'entrée
        de sa "vue équipe" (voir aussi le lien direct envoyé par email lors de son
        association). Inclut le rôle de chef/régulateur pour qu'un chef d'équipe de terrain
        pilotant plusieurs équipes les retrouve toutes, même sur celles où il n'est pas compté
        comme simple membre."""
        from .requetes import sans_doublons
        equipes = sans_doublons(self.get_queryset(),
                                Q(members=request.user) | Q(leader=request.user) | Q(regulateur=request.user))
        # Le canal de la crise et l'indicatif (23/11/2026) : seulement ici, où l'application les lit.
        return Response(self.get_serializer(equipes, many=True, context={**self.get_serializer_context(), "avec_canal_crise": True}).data)

    @action(detail=False, methods=['get'], url_path='mes-canaux-radio')
    def mes_canaux_radio(self, request):
        """Les canaux radio des équipes de l'utilisateur, AVEC leurs clés (25/11/2026) : son
        application les installe sur sa radio. Membres, chefs et régulateurs seulement ; rien
        n'est journalisé (core/radio_equipe.py)."""
        from .radio_equipe import canaux_pour_membre
        return Response(canaux_pour_membre(request.user, get_active_environment(request)))

    def _equipe_radio(self, request, pk, gestion=False):
        """L'équipe, si l'utilisateur en est membre, chef ou régulateur (ou la gère) ; sinon 403.
        Lu hors du filtre de zone de la liste : un intervenant voit toujours ses équipes."""
        team = Team.objects.filter(pk=pk, environment=get_active_environment(request)).first()
        if team is None:
            raise NotFound()
        membre = team.members.filter(pk=request.user.pk).exists() or request.user.pk in (team.leader_id, team.regulateur_id)
        from .mobilisations import regule_equipe
        gere = peut_gerer_equipe(request, team) or regule_equipe(request, team)
        if gestion and not gere:
            raise PermissionDenied(MESSAGE_REFUS)
        if not gestion and not (membre or gere):
            raise PermissionDenied("Réservé aux membres de l'équipe.")
        return team

    @action(detail=True, methods=['get'], url_path='plan-urgence')
    def plan_urgence(self, request, pk=None):
        """Les canaux des emplacements d'urgence 5, 6, 7 de la radio d'un intervenant (25/11/2026) :
        crise, équipe, commune, AVEC leurs clés. Membres de l'équipe et gestionnaires ; rien n'est
        journalisé (core/radio_equipe.py)."""
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk)
        return Response(plan_urgence(team, get_active_environment(request)))

    @action(detail=True, methods=['get'], url_path='lien-canaux')
    def lien_canaux(self, request, pk=None):
        """Lien de canal Meshtastic (QR code) des canaux crise, équipe et commune, en mode
        « ajouter » ; pour MeshCore, noms et clés à saisir. Gestionnaires de l'équipe : le lien
        contient la clé de l'équipe."""
        from .radio_equipe import lien_meshtastic, plan_urgence
        from .second_facteur import qr_svg
        team = self._equipe_radio(request, pk, gestion=True)
        plan = plan_urgence(team, get_active_environment(request))
        lien = lien_meshtastic([(e["nom"], e["cle_hex"]) for e in plan["meshtastic"]]) if plan["meshtastic"] else None
        return Response({
            "meshtastic_lien": lien,
            "meshtastic": [{"role": e["role"], "nom": e["nom"]} for e in plan["meshtastic"]],
            "meshcore": [{"role": e["role"], "nom": e["nom"], "cle_hex": e["cle_hex"]} for e in plan["meshcore"]],
            "crise": plan["nom_crise"],
            "qr_svg": qr_svg(lien) if lien else None,
        })

    # ── Nœuds dédiés de l'équipe (25/11/2026) ──────────────────────────────────────────
    def _noeud_en_dict(self, noeud, version_plan):
        return {
            "id": str(noeud.id), "protocole": noeud.protocole, "identifiant": noeud.identifiant, "nom": noeud.nom,
            "etat": noeud.etat, "etat_libelle": noeud.get_etat_display(),
            "confie_a": str(noeud.confie_a_id) if noeud.confie_a_id else None,
            "confie_a_nom": noeud.confie_a.get_full_name() if noeud.confie_a_id else None,
            "appareil": str(noeud.appareil_id) if noeud.appareil_id else None,
            "configure_le": noeud.configure_le, "moyen_configuration": noeud.moyen_configuration,
            "a_jour": bool(noeud.version_configuree) and noeud.version_configuree == version_plan,
            "remarque": noeud.remarque or "",
        }

    @action(detail=True, methods=['get', 'post'], url_path='noeuds')
    def noeuds(self, request, pk=None):
        """Les nœuds radio dédiés de l'équipe : liste, ou ajout / mise à jour (par identifiant).
        POST {protocole, identifiant, nom?, configure: bool, version?, moyen?} ; l'application
        l'appelle après avoir configuré un nœud par Bluetooth. Gestionnaires de l'équipe."""
        from .models import NoeudEquipe
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk, gestion=True)
        environnement = get_active_environment(request)
        version_plan = plan_urgence(team, environnement)["version"]
        if request.method == 'POST':
            protocole = (request.data.get('protocole') or '').upper()
            identifiant = (request.data.get('identifiant') or '').strip().lower().lstrip('!')
            if protocole not in ('MESHTASTIC', 'MESHCORE') or not identifiant:
                return Response({"error": "Protocole (MESHTASTIC ou MESHCORE) et identifiant du nœud requis."}, status=400)
            existant = NoeudEquipe.objects.filter(environment=environnement, protocole=protocole, identifiant=identifiant).first()
            if existant is not None and existant.equipe_id != team.pk:
                return Response({"error": f"Ce nœud est déjà dédié à l'équipe « {existant.equipe.name} »."}, status=400)
            noeud = existant or NoeudEquipe(equipe=team, protocole=protocole, identifiant=identifiant, environment=environnement)
            if request.data.get('nom') is not None:
                noeud.nom = str(request.data.get('nom'))[:40]
            if request.data.get('remarque') is not None:
                noeud.remarque = str(request.data.get('remarque'))
            if request.data.get('configure'):
                noeud.configure_le = timezone.now()
                noeud.version_configuree = str(request.data.get('version') or version_plan)[:12]
                noeud.moyen_configuration = str(request.data.get('moyen') or 'BLUETOOTH')[:12]
            noeud.save()
            audit_log(request=request, action_code="MODIFICATION" if existant else "CREATION", objet_type="NoeudEquipe",
                      objet_id=noeud.id, commentaire=f"Nœud dédié {noeud} de l'équipe « {team.name} »"
                      + (" configuré" if request.data.get('configure') else ""))
        noeuds = team.noeuds_dedies.select_related('confie_a').order_by('nom', 'identifiant')
        return Response({"version_plan": version_plan, "noeuds": [self._noeud_en_dict(n, version_plan) for n in noeuds]})

    @action(detail=True, methods=['patch', 'delete'], url_path=r'noeuds/(?P<noeud_id>[0-9a-f-]+)')
    def noeud(self, request, pk=None, noeud_id=None):
        """Confier / rendre / mettre hors service un nœud dédié (PATCH {etat, confie_a, nom,
        remarque}), ou le retirer de l'équipe (DELETE)."""
        from .models import EtatNoeudEquipe, User as _User
        team = self._equipe_radio(request, pk, gestion=True)
        noeud = team.noeuds_dedies.filter(pk=noeud_id).first()
        if noeud is None:
            raise NotFound()
        if request.method == 'DELETE':
            audit_log(request=request, action_code="SUPPRESSION", objet_type="NoeudEquipe", objet_id=noeud.id,
                      commentaire=f"Nœud dédié {noeud} retiré de l'équipe « {team.name} »")
            noeud.delete()
            return Response(status=204)
        if 'etat' in request.data:
            if request.data['etat'] not in EtatNoeudEquipe.values:
                return Response({"error": "État inconnu."}, status=400)
            noeud.etat = request.data['etat']
        if 'confie_a' in request.data:
            cible = request.data.get('confie_a')
            noeud.confie_a = _User.objects.filter(pk=cible).first() if cible else None
            noeud.etat = EtatNoeudEquipe.CONFIE if noeud.confie_a_id else EtatNoeudEquipe.EN_RESERVE
        for champ in ('nom', 'remarque'):
            if champ in request.data:
                setattr(noeud, champ, str(request.data.get(champ) or '')[:40 if champ == 'nom' else 2000])
        noeud.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="NoeudEquipe", objet_id=noeud.id,
                  commentaire=f"Nœud dédié {noeud} : {noeud.get_etat_display()}")
        from .radio_equipe import plan_urgence
        return Response(self._noeud_en_dict(noeud, plan_urgence(team, get_active_environment(request))["version"]))

    @action(detail=True, methods=['post'], url_path=r'noeuds/(?P<noeud_id>[0-9a-f-]+)/configurer-a-distance')
    def configurer_noeud_a_distance(self, request, pk=None, noeud_id=None):
        """Écrit les canaux d'urgence (5 crise, 6 équipe, 7 commune) sur un nœud Meshtastic dédié,
        par la passerelle de la structure (clé d'admin, firmware 2.5+). La clé du canal n'entre
        pas dans la tâche (voir TacheAdminMeshtasticViewSet.prendre)."""
        from .models import CanalMeshtastic as _Canal, CompagnonMeshtastic as _Compagnon
        from .radio_equipe import plan_urgence
        team = self._equipe_radio(request, pk, gestion=True)
        noeud = team.noeuds_dedies.filter(pk=noeud_id).first()
        if noeud is None:
            raise NotFound()
        if noeud.protocole != 'MESHTASTIC':
            return Response({"error": "Un nœud MeshCore se configure par Bluetooth, depuis l'application."}, status=400)
        environnement = get_active_environment(request)
        if environnement != Environment.PROD:
            return Response({"error": "Pas d'écriture radio depuis la zone de démonstration : aucun pont ne l'exécuterait."}, status=400)
        try:
            node_num = int(noeud.identifiant, 16)
        except ValueError:
            return Response({"error": "Identifiant Meshtastic illisible (numéro de nœud en hexadécimal attendu)."}, status=400)
        # Une passerelle MQTT ne peut pas administrer (voir meshtastic-bridge/admin_meshtastic.py).
        compagnons = _Compagnon.objects.filter(actif=True).exclude(connexion_type=MeshtasticConnexionType.MQTT)
        compagnon = (compagnons.filter(institution_id=team.institution_id).order_by('-principal').first()
                     if team.institution_id else None) or compagnons.filter(principal=True).first()
        if compagnon is None:
            return Response({"error": "Aucune passerelle Meshtastic reliée à un appareil réel pour administrer ce nœud."}, status=400)
        plan = plan_urgence(team, environnement)
        par_role = {"annonces": 4, "crise": 5, "equipe": 6, "commune": 7}
        creees = 0
        for entree in plan["meshtastic"]:
            index = entree.get("emplacement") or par_role.get(entree["role"])
            canal = _Canal.objects.filter(nom=entree["nom"], actif=True, environment=environnement).first()
            if canal is None or not index:
                continue
            TacheAdminMeshtastic.objects.create(
                compagnon=compagnon, node_num_cible=node_num, type_tache=TypeTacheAdminMeshtastic.DEFINIR_CANAL,
                parametres={"index": index, "canal": str(canal.id), "role": entree["role"]},
                demande_par=request.user, environment=environnement)
            creees += 1
        noeud.configure_le = timezone.now()
        noeud.version_configuree = plan["version"]
        noeud.moyen_configuration = 'A_DISTANCE'
        noeud.save(update_fields=['configure_le', 'version_configuree', 'moyen_configuration'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="NoeudEquipe", objet_id=noeud.id,
                  commentaire=f"Configuration à distance de {noeud} par {compagnon.nom} : {creees} canal(aux)")
        return Response({"taches": creees, "passerelle": compagnon.nom,
                         "prerequis": "La clé publique de la passerelle doit figurer dans security.admin_key du nœud."})

    @action(detail=True, methods=['get'], url_path='canaux-passerelle')
    def canaux_passerelle(self, request, pk=None):
        """Les canaux déjà installés sur une passerelle de l'institution de l'équipe, qu'elle peut
        reprendre comme canal d'équipe (25/11/2026). Jamais de clé."""
        from .radio_equipe import canaux_passerelle
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            raise PermissionDenied(MESSAGE_REFUS)
        return Response(canaux_passerelle(team))

    @action(detail=True, methods=['post', 'delete'], url_path='canal-radio')
    def canal_radio(self, request, pk=None):
        """Personnaliser le canal radio de l'équipe (25/11/2026, core/radio_equipe.py) :
        POST {protocole, nom, cle?, en_clair?} (clé de la structure, ou générée si absente) ou
        {protocole, reprendre: <canal de la passerelle>} ; DELETE ?protocole= : retour au canal
        par défaut AC-<INDICATIF>. Réservé aux gestionnaires de l'équipe."""
        from . import radio_equipe as re_
        team = self.get_object()
        if not peut_gerer_equipe(request, team):
            raise PermissionDenied(MESSAGE_REFUS)
        donnees = request.data if request.method == 'POST' else request.query_params
        protocole = (donnees.get('protocole') or '').upper()
        try:
            re_.modele(protocole)
            if request.method == 'DELETE':
                canal, quoi = re_.revenir_au_defaut(team, protocole), "remis par défaut"
            elif donnees.get('reprendre'):
                canal, quoi = re_.reprendre(team, protocole, donnees.get('reprendre')), "repris de la passerelle"
            else:
                canal = re_.personnaliser(team, protocole, donnees.get('nom'), donnees.get('cle') or None,
                                          en_clair=bool(donnees.get('en_clair')))
                quoi = "personnalisé (clé de la structure)" if canal.cle_fournie else "personnalisé (clé générée)"
        except re_.CanalInvalide as erreur:
            return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type=type(canal).__name__, objet_id=canal.id,
                  commentaire=f"Canal {protocole.title()} de l'équipe « {team.name} » {quoi} : {canal.nom}")
        team.refresh_from_db()
        for champ in ('canal_meshtastic', 'canal_meshcore'):
            team._state.fields_cache.pop(champ, None)
        return Response({"canaux_radio": re_.etat(team), "indicatif": team.indicatif})

    @action(detail=True, methods=['get'], url_path='institutions-liees')
    def institutions_liees(self, request, pk=None):
        """Institutions "déjà liées" à celle de cette équipe (voir _institutions_liees) : sa
        délégataire, et toute institution co-impliquée avec elle sur une même crise — le
        périmètre dans lequel le frontend va chercher des candidats à ajouter comme membre
        externe (voir teams.component.ts, loadCandidateMembers). Réservé aux gestionnaires de
        cette équipe : ne pas révéler ce rattachement à un tiers sans lien avec elle.

        `?type=acteur` restreint aux institutions ACTEUR (voir _institutions_acteurs_liees) —
        utilisé pour le sélecteur "institution délégataire", plus étroit que le périmètre par
        défaut (recrutement de membres, IMPLIQUE compris)."""
        team = self.get_object()
        if team.institution_id and not _peut_operer_equipe(request, team) and not administre(request, team):
            raise PermissionDenied("Réservé aux gestionnaires de cette équipe.")
        if not team.institution_id:
            return Response([])
        if request.query_params.get('type') == 'acteur':
            institutions = list(_institutions_acteurs_liees(team))
        else:
            institutions = list(_institutions_liees(team))
        if team.institution_delegataire_id and team.institution_delegataire not in institutions:
            institutions.append(team.institution_delegataire)
        return Response([{"id": str(i.id), "nom": i.nom} for i in institutions])

    @action(detail=False, methods=['get'], url_path='ressources-mobilisees', permission_classes=[IsInstitutionalActor])
    def ressources_mobilisees(self, request):
        """Récapitulatif des ressources mobilisées (personnes ET matériel), avec où (zone via
        l'institution, centres rattachés) et avec quoi (compétences pour une personne, matériel
        précis pour une offre) — pour la page de récap /admin/ressources-mobilisees. Une
        personne apparaît une fois par équipe où elle est membre ; une offre de matériel (avec
        ou sans l'offreur présent) apparaît une fois par équipe qui l'a retenue — une offre de
        bénévolat pur (aucun matériel) n'apparaît PAS une seconde fois ici, la personne qui la
        porte est déjà comptée côté "personne". Équipes actives uniquement (une équipe
        désactivée n'est plus vraiment mobilisée).

        Restreint à SA PROPRE institution (responsable ou délégataire, voir
        _appartient_a_equipe) pour tout le monde sauf un administrateur plateforme — corrigé le
        2026-09-19, cette action listait auparavant les équipes de TOUTES les institutions,
        contrairement à l'action `list` (qui applique déjà filter_queryset_to_viewer_zone) :
        une mairie voyait les ressources mobilisées d'autres collectivités sans lien avec elle."""
        teams = (
            self.filter_queryset(self.get_queryset())
            .filter(actif=True)
            .prefetch_related(
                'members__affectations_roles__competence', 'members__affectations_roles__role',
                'assigned_offers__materiel_catalogue', 'assigned_crises', 'points_operationnels',
            )
        )
        if not admin_sans_filtre(request, self):
            # ContactInstitution (contact actif), pas User.institution_id : même source de
            # vérité que _appartient_a_institution/_appartient_a_equipe utilisées ailleurs pour
            # la même notion d'appartenance — jamais garanti que User.institution (FK
            # dénormalisée, posée à l'inscription) reste synchronisée avec les rattachements
            # ultérieurs. Pour un administrateur, l'institution qu'il regarde.
            mes_institutions_ids = institutions_visibles(request)
            # Plus les équipes d'association qu'il régule sur sa crise (15/12/2026) : il les
            # loge, les équipe et les envoie comme les siennes.
            from .mobilisations import equipes_regulees
            teams = teams.filter(
                Q(institution_id__in=mes_institutions_ids) | Q(institution_delegataire_id__in=mes_institutions_ids)
                | Q(pk__in=equipes_regulees(request))
            )

        teams = list(teams)

        # "Besoin hébergement" (24/09) : logement actuel de chaque personne, s'il y en a un,
        # sur la première crise de son équipe -- une seule requête groupée pour toute la page
        # plutôt qu'une par personne (même souci que le N+1 salon_matrix corrigé ce soir).
        # DISTINCT ON (Postgres) prend la ligne la plus récente par couple, cohérent avec
        # Meta.ordering = ["-date_creation"] sur AffectationLogementIntervenant.
        crise_ids = {str(c.id) for team in teams for c in team.assigned_crises.all()}
        membre_ids = {str(m.id) for team in teams for m in team.members.all()}
        logements_par_cle = {}
        if crise_ids and membre_ids:
            affectations = (
                AffectationLogementIntervenant.objects
                .filter(crise_id__in=crise_ids, intervenant_id__in=membre_ids)
                .select_related('point', 'offre')
                .order_by('intervenant_id', 'crise_id', '-date_creation')
                .distinct('intervenant_id', 'crise_id')
            )
            for aff in affectations:
                nom_cible = aff.point.nom if aff.point_id else (aff.offre.title if aff.offre_id else None)
                logements_par_cle[(str(aff.intervenant_id), str(aff.crise_id))] = {
                    "type": "point" if aff.point_id else "offre",
                    "id": str(aff.point_id or aff.offre_id),
                    "nom": nom_cible,
                }

        rows = []
        for team in teams:
            centres = [p.nom for p in team.points_operationnels.all()]
            equipe_crises = list(team.assigned_crises.all())
            crises = [c.name for c in equipe_crises]
            crise_ids_equipe = [str(c.id) for c in equipe_crises]
            premiere_crise_id = crise_ids_equipe[0] if crise_ids_equipe else None
            institution_nom = team.institution.nom if team.institution_id else None

            for membre in team.members.all():
                competences = [
                    f"{r.role.libelle} ({r.competence.nom})" if r.competence_id else r.role.libelle
                    for r in membre.affectations_roles.filter(actif=True)
                ]
                rows.append({
                    "type": "personne",
                    "nom": nom_affichable(membre, request) or membre.email,
                    "equipe_id": str(team.id),
                    "equipe_nom": team.name,
                    # Temps d'engagement sans repos (page Cellule de crise), voir
                    # Team.engagement_debut -- None si au repos/pas encore engagée.
                    "equipe_engagement_debut": team.engagement_debut.isoformat() if team.engagement_debut else None,
                    "institution": institution_nom,
                    "crises": crises,
                    "crise_ids": crise_ids_equipe,
                    "centres": centres,
                    "detail": ", ".join(competences) if competences else None,
                    "statut": None,
                    # Corrèle avec proprietaire_id d'une ligne "materiel" ci-dessous : détecte
                    # qu'un membre d'équipe a lui-même apporté du matériel (couple personne +
                    # matériel indissociable, voir Offer.presence_physique) — voir la page
                    # frontend pour le regroupement visuel.
                    "user_id": str(membre.id),
                    # Logement actuel (sur la première crise de l'équipe) -- null = personne
                    # n'a encore aucun logement réservé, voir "Besoin hébergement" côté frontend.
                    "logement": (
                        logements_par_cle.get((str(membre.id), premiere_crise_id))
                        if premiere_crise_id else None
                    ),
                })

            for offre in team.assigned_offers.all():
                est_materiel = offre.materiel_type is not None or offre.materiel_catalogue_id is not None
                if not est_materiel:
                    continue
                detail = offre.materiel_catalogue.nom if offre.materiel_catalogue_id else offre.get_materiel_type_display()
                rows.append({
                    "type": "materiel",
                    "nom": offre.title,
                    # "Fiche matériel" (24/09) : id de l'offre elle-même, absent jusqu'ici --
                    # rien ne permettait de rouvrir la fiche depuis cette liste.
                    "offre_id": str(offre.id),
                    "equipe_id": str(team.id),
                    "equipe_nom": team.name,
                    # Temps d'engagement sans repos (page Cellule de crise), voir
                    # Team.engagement_debut -- None si au repos/pas encore engagée.
                    "equipe_engagement_debut": team.engagement_debut.isoformat() if team.engagement_debut else None,
                    "institution": institution_nom,
                    "crises": crises,
                    "centres": centres,
                    "detail": detail,
                    "statut": offre.get_status_display(),
                    # Qui a déposé ce matériel — jamais évident depuis `nom` seul (le titre de
                    # l'offre, pas une personne) : indispensable pour retrouver le propriétaire
                    # d'un matériel déposé sans que son auteur reste sur place (presence_physique
                    # False/None), ou pour relier ce matériel à son apporteur quand il EST membre
                    # de l'équipe (presence_physique True, voir user_id ci-dessus).
                    "proprietaire_nom": f"{offre.first_name_offer} {offre.last_name_offer}".strip() or None,
                    "proprietaire_id": str(offre.author_id) if offre.author_id else None,
                    "proprietaire_email": offre.email_offer or None,
                    "proprietaire_telephone": offre.phone_offer,
                    # True = apporté ET exploité sur place par son propriétaire (indissociable
                    # personne/matériel) ; False = déposé, le propriétaire ne reste pas ; None =
                    # jamais renseigné (offre antérieure à ce champ).
                    "presence_physique": offre.presence_physique,
                    # Dépôt groupé (association/entreprise avec plusieurs personnes/véhicules en
                    # une seule soumission, voir Offer.groupe_id) — même groupe_id partagé par
                    # toutes les lignes (personnes ET matériel) de cette soumission.
                    "organisation_nom": offre.organisation_nom,
                    "groupe_id": str(offre.groupe_id) if offre.groupe_id else None,
                    # Personnes accompagnant le propriétaire pour exploiter CE matériel — un
                    # décompte, pas des identités individuelles (Offer ne les nomme pas une par
                    # une) : affiché tel quel plutôt qu'omis, pour ne pas laisser croire qu'une
                    # seule personne est mobilisée sur un matériel qui en occupe en réalité
                    # plusieurs (ex: camion + équipage).
                    "accompagne": offre.accompagne,
                    "nombre_accompagnants": offre.nombre_accompagnants,
                })

        return Response(rows)

    @action(detail=True, methods=['post'], url_path='inviter-membre')
    def inviter_membre(self, request, pk=None):
        """Invite un nouveau membre dans l'institution de l'équipe (nom/prénom/email/tél/rôle),
        l'ajoute directement à l'équipe, et lui donne les droits collectivité locale sur la
        plateforme — quel que soit le rôle FONCTIONNEL choisi (RoleOperationnel), qui ne décrit
        que sa place dans l'équipe, pas ses permissions applicatives. Si un compte existe déjà
        pour cet email et qu'il s'agit d'un simple utilisateur, il est promu AUT_LOCALE (même
        logique que resolve_or_invite_responsable pour REGULATEUR) : un élu ou un agent peut
        très bien s'être inscrit avec son adresse personnelle (toutes les mairies n'ont pas les
        moyens de payer des boîtes pro à leurs élus -- demande utilisateur du 2026-10-08), la
        validation de domaine institutionnel n'a alors plus lieu d'être puisque c'est
        l'institution elle-même, via un acteur déjà rattaché, qui vouche pour cette personne.
        Jamais de RÉTROGRADATION en revanche : un compte déjà ADMIN/SECOURS/AUT_LOCALE/
        REGULATEUR garde son type tel quel."""
        team = self.get_object()
        if team.institution is None:
            return Response(
                {"error": "Cette équipe n'est rattachée à aucune institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Une mairie ne doit pouvoir inviter que dans SES propres équipes (ou celles qui lui
        # sont déléguées), pas dans celles d'une institution tierce — un admin plateforme
        # n'est pas concerné par cette limite.
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez inviter des membres que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        email = (request.data.get('email') or '').strip().lower()
        first_name = (request.data.get('first_name') or '').strip()
        last_name = (request.data.get('last_name') or '').strip()
        phone_number = (request.data.get('phone_number') or '').strip()
        role_code = request.data.get('role_code')

        if not email or not first_name or not last_name or not role_code:
            return Response(
                {"error": "Prénom, nom, email et rôle sont obligatoires."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        role = RoleOperationnel.objects.filter(code=role_code).first()
        if not role:
            return Response({"error": "Rôle inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        # L'invitation écrit sur les comptes, communs aux deux zones (22/12/2026) : un rôle
        # d'administrateur prêté le temps d'une démonstration créait de vrais comptes
        # « autorité locale » et écrivait à de vraies adresses.
        if get_active_environment(request) == Environment.DEMO:
            return Response({"error": "Une invitation crée un vrai compte : elle ne se fait pas depuis la zone de démonstration."},
                            status=status.HTTP_403_FORBIDDEN)

        # Rattache le nouveau membre à l'institution de l'acteur qui invite (responsable ou
        # déléguée) plutôt qu'à team.institution en dur — un référent de l'institution
        # délégataire invite dans SA propre institution, pas dans celle du responsable qu'il ne
        # représente pas.
        target_institution = team.institution
        if team.institution_delegataire_id and _appartient_a_institution(request, team.institution_delegataire):
            target_institution = team.institution_delegataire

        # Un rôle de responsable se donne par qui répond de l'institution (bureau, contact
        # principal, responsable), pas par quiconque gère une équipe.
        from . import revue_droits
        if role.code in revue_droits.ROLES_RESPONSABLES and not revue_droits.peut_revoir(
                request.user, target_institution, get_active_environment(request)):
            return Response({"error": "Ce rôle se donne par un responsable de l'institution."},
                            status=status.HTTP_403_FORBIDDEN)
        # « Autorité locale » : seulement dans une collectivité. Le membre d'une association ou
        # d'une entreprise garde un compte simple, son rattachement lui donne ses droits.
        collectivite = bool(target_institution is not None and getattr(target_institution.type, "est_public", False))

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        invited = False
        if user is None:
            user = User.objects.create_user(
                username=email, email=email,
                first_name=first_name, last_name=last_name, phone_number=phone_number,
                password=None, type=UserRole.LOCAL_AUTHORITY if collectivite else UserRole.SIMPLE_USER,
                institution=target_institution,
                enabled=False, is_active=False,
            )
            invited = True
        elif user.type == UserRole.SIMPLE_USER and collectivite:
            user.type = UserRole.LOCAL_AUTHORITY
            user.save(update_fields=['type'])
            audit_log(request=request, action_code="MODIFICATION", objet_type="User", objet_id=user.id,
                      commentaire=f"Compte passé « autorité locale » par invitation dans {target_institution.nom}.")

        _get_or_create_contact_institution(target_institution, user, role.libelle)
        AffectationRoleOperationnel.objects.get_or_create(
            utilisateur=user, institution=target_institution, role=role, competence=None,
            defaults={'actif': True},
        )
        team.members.add(user)
        _assurer_canal_meshtastic_et_notifier(request, team, user)

        if invited:
            # Le lien "vue équipe" de _notify_new_team_member est un lien de connexion magique :
            # inutilisable tant que le compte n'est pas activé (voir MagicLoginView). Un compte
            # tout juste invité ne reçoit donc que l'email d'activation (qui contient déjà un
            # lien de connexion pour APRÈS activation) — jamais les deux à la fois.
            send_institution_account_email(request, user)
        else:
            _notify_new_team_member(team, user, request)

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Invitation de {user.email} comme membre ({role.libelle})",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='definir-mission')
    def definir_mission(self, request, pk=None):
        """Définit (ou remplace) la mission courante de l'équipe, en texte libre et rattachée
        optionnellement à une crise — une équipe n'a qu'une seule mission active à la fois ; la
        redéfinir n'efface pas l'historique (voir AuditLog), elle change simplement ce sur quoi
        portent les prochaines ressources affectées."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez définir la mission que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        from .mobilisations import regule_equipe
        if not peut_gerer_equipe(request, team) and not regule_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        titre = (request.data.get('titre') or '').strip()
        if not titre:
            return Response({"error": "Le titre de la mission est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        crise = None
        crise_id = request.data.get('crise_id')
        if crise_id:
            try:
                crise = Crisis.objects.get(id=crise_id)
            except (Crisis.DoesNotExist, ValueError, TypeError):
                return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
            validate_crisis_open(crise, field_name="crise_id")

        _definir_mission(request, team, titre, crise)

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='rejoindre')
    def rejoindre(self, request, pk=None):
        """Entrer soi-même dans une équipe de son institution, ou d'une institution fille.

        Le pendant de l'invitation, proposé juste après la création d'une équipe fille : celui
        qui la crée n'en est pas membre d'office (un DSI crée l'équipe de la médiathèque sans
        en faire partie), mais il peut choisir d'y entrer. Idempotent."""
        from .creation_institution import gere_institution

        team = self.get_object()
        if not gere_institution(request.user, team.institution,
                                administre(request, team)):
            return Response(
                {"error": "Vous ne pouvez rejoindre que les équipes de votre institution, ou "
                          "d'une institution qui dépend de la vôtre."},
                status=status.HTTP_403_FORBIDDEN,
            )
        team.members.add(request.user)
        audit_log(
            request=request, action_code="AFFECTATION", objet_type="Team", objet_id=team.id,
            commentaire=f"A rejoint l'équipe « {team.name} »",
        )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='ajouter-membres')
    def ajouter_membres(self, request, pk=None):
        """Affecte plusieurs personnes à cette équipe d'un seul geste, avec sa mission.

        Demande de Sylvain du 12/11/2026 : depuis l'arborescence de l'association, cocher
        plusieurs membres puis « les affecter à une équipe d'intervention terrain avec
        missions ».

        **Elle AJOUTE, elle ne remplace pas**, et c'est la raison d'être de cette action plutôt
        qu'un `PATCH member_ids` depuis le navigateur. Un PATCH envoie la liste entière telle
        que le navigateur la connaissait : deux régulateurs qui affectent en même temps, et le
        second efface les ajouts du premier sans que personne ne le voie. Ici chaque appel est
        une addition, et l'ordre des appels n'a plus d'importance.

        Deux garde-fous qu'un PATCH n'avait pas non plus :

        - on ne peut affecter que des gens **rattachés activement à l'institution de l'équipe**
          (ou à son institution délégataire). Sans ce test, l'action serait un moyen détourné
          d'ajouter n'importe quel compte de la plateforme à n'importe quelle équipe ;
        - un membre **SORTI** est refusé nommément. Il est encore dans l'annuaire — on a besoin
          de savoir qui était là — mais l'envoyer en intervention serait une erreur, et la
          refuser en silence laisserait croire qu'il est parti sur le terrain.

        La mission est optionnelle et vaut pour l'équipe entière (une équipe n'a qu'une mission
        active) : la définir ici évite d'avoir à rouvrir la page Équipes juste après.
        """
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des membres qu'aux équipes de votre "
                          "institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        demandes = request.data.get('utilisateurs') or []
        if not isinstance(demandes, list) or not demandes:
            return Response({"error": "Aucune personne à affecter."},
                            status=status.HTTP_400_BAD_REQUEST)

        institutions = [team.institution_id]
        if team.institution_delegataire_id:
            institutions.append(team.institution_delegataire_id)

        a_ajouter, refuses = _trier_personnes_affectables(institutions, demandes)

        deja = set(team.members.values_list('id', flat=True))
        nouveaux = [u for u in a_ajouter if u not in deja]
        if nouveaux and team.mobilisation_id:
            # Équipe de mission : une personne n'est que dans une équipe par mobilisation.
            from .mobilisations import _deja_en_mission, _noms
            pris = _deja_en_mission(team.mobilisation, list(User.objects.filter(pk__in=nouveaux)), sauf=team)
            if pris:
                return Response({"error": f"Déjà dans une autre équipe de cette mobilisation : {_noms(pris)}."},
                                status=status.HTTP_400_BAD_REQUEST)
        if nouveaux:
            team.members.add(*nouveaux)

        titre = (request.data.get('mission_titre') or '').strip()
        if titre:
            crise = None
            crise_id = request.data.get('crise_id')
            if crise_id:
                try:
                    crise = Crisis.objects.get(id=crise_id)
                except (Crisis.DoesNotExist, ValueError, TypeError):
                    return Response({"error": "Crise introuvable."},
                                    status=status.HTTP_400_BAD_REQUEST)
                validate_crisis_open(crise, field_name="crise_id")
            _definir_mission(request, team, titre, crise)

        campagne = None
        campagne_id = request.data.get('campagne')
        if campagne_id:
            campagne = CampagneDisponibilite.objects.filter(
                pk=campagne_id, institution_id=team.institution_id,
                environment=get_active_environment(request),
            ).first()
            if campagne is None:
                return Response(
                    {"error": "Campagne inconnue pour l'institution de cette équipe."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        creneaux, creneaux_ignores = _creneaux_choisis(
            request.data.get('creneaux'), a_ajouter)
        creneaux_enregistres, hors_periode = _confirmer_tours_de_garde(
            request, campagne, creneaux)
        creneaux_ignores.extend(hors_periode)
        # Le planning de l'équipe est écrit DANS TOUS LES CAS, campagne ou non : c'est lui qui
        # répond à « qui tient ce créneau pour cette équipe », et la rotation ne répond qu'à
        # « qui arme ce tour de garde ».
        creneaux_planning, conflits_planning = _poser_creneaux_planning(
            request, team, creneaux)

        audit_log(
            request=request,
            action_code="AFFECTATION",
            objet_type="Team",
            objet_id=team.id,
            objets_ids=[str(u) for u in nouveaux],
            commentaire=(
                f"Affectation en masse : {len(nouveaux)} personne(s) ajoutée(s) à "
                f"l'équipe « {team.name} »"
                + (f", {len(refuses)} refusée(s)" if refuses else "")
                + (f", mission « {titre} »" if titre else "")
                # Les créneaux pointés sont tracés même quand aucune table ne les stocke
                # (hors campagne) : c'est la seule mémoire de ce qui a été décidé.
                + (f", {len(creneaux)} créneau(x) pointé(s)" if creneaux else "")
            ),
        )

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutes": len(nouveaux),
            "deja_presents": len(a_ajouter) - len(nouveaux),
            # Jamais tus : une affectation partielle qui se présente comme un succès fait
            # partir une équipe incomplète en croyant l'avoir au complet.
            "refuses": refuses,
            "creneaux_pointes": len(creneaux),
            "creneaux_enregistres": creneaux_enregistres,
            "creneaux_ignores": creneaux_ignores,
            "creneaux_planning": creneaux_planning,
            # Deux équipes qui attendent la même personne au même moment : dit, jamais tu.
            "conflits_planning": conflits_planning,
        })

    @action(detail=False, methods=['post'], url_path='creer-avec-membres')
    def creer_avec_membres(self, request):
        """Constitue une équipe d'intervention **neuve** à partir d'une sélection de personnes.

        Demande de Sylvain du 12/11/2026, depuis la grille de disponibilités : « en
        sélectionner plusieurs pour constituer une équipe d'intervention, ou les affecter à
        une équipe déjà en place ». Le second cas est `ajouter-membres` ; celui-ci est le
        premier, et il ne s'y ramène pas — on part d'une page où l'on vient de lire qui est
        libre, et l'équipe n'existe pas encore.

        **Pourquoi une action plutôt que le `POST /teams/` ordinaire.** Trois raisons, dont
        deux de sûreté :

        - `create` exige `IsInstitutionalActor`, c'est-à-dire un TYPE de compte. Un membre du
          bureau d'une association est le plus souvent `UTIL_SIMPLE` ou `SECOURS` : la
          création lui serait refusée alors que c'est exactement lui qui compose les équipes.
          On exige donc ici la qualité qui compte — être au bureau de CETTE association (voir
          `recrutement_association.peut_instruire`), ou administrateur ;
        - `POST /teams/` accepte `members` sans vérifier leur rattachement : il ajouterait
          n'importe quel compte de la plateforme. Ici la sélection passe par le même tri que
          l'affectation (`_trier_personnes_affectables`), et les refus sont **nommés** ;
        - la mission se pose dans le même geste. Créer l'équipe, puis la retrouver dans une
          autre page pour lui donner sa mission, c'est deux écrans pour une seule décision.

        L'équipe est créée **sans échelon** : c'est une équipe opérationnelle, pas un nœud de
        la hiérarchie territoriale (voir `Team.echelon`). Elle peut être rattachée à une
        équipe parente, ce qui la place dans l'arborescence de l'association sans lui donner
        d'échelon propre.
        """
        from .recrutement_association import peut_instruire

        institution_id = request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id \
            else None
        if institution is None:
            return Response({"error": "Institution inconnue."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not peut_instruire(request.user, institution):
            return Response(
                {"error": "Seul le bureau de cette association peut constituer une équipe."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({"error": "Le nom de l'équipe est obligatoire."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            _refuser_equipe_homonyme(nom, institution, get_active_environment(request))
        except ValidationError as refus:
            return Response({"error": refus.detail["name"][0]}, status=status.HTTP_400_BAD_REQUEST)

        demandes = request.data.get('utilisateurs') or []
        if not isinstance(demandes, list) or not demandes:
            return Response({"error": "Aucune personne à affecter."},
                            status=status.HTTP_400_BAD_REQUEST)

        parente = None
        parente_id = request.data.get('equipe_parente')
        if parente_id:
            parente = Team.objects.filter(pk=parente_id, institution=institution).first()
            if parente is None:
                return Response(
                    {"error": "Équipe parente inconnue pour cette association."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not peut_gerer_equipe(request, parente):
                return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        crise = None
        crise_id = request.data.get('crise_id')
        if crise_id:
            try:
                crise = Crisis.objects.get(id=crise_id)
            except (Crisis.DoesNotExist, ValueError, TypeError):
                return Response({"error": "Crise introuvable."},
                                status=status.HTTP_400_BAD_REQUEST)
            validate_crisis_open(crise, field_name="crise_id")
            from types import SimpleNamespace
            _exiger_equipe_admise(SimpleNamespace(institution=institution, institution_delegataire=None), crise)

        campagne = None
        campagne_id = request.data.get('campagne')
        if campagne_id:
            campagne = CampagneDisponibilite.objects.filter(
                pk=campagne_id, institution=institution,
                environment=get_active_environment(request),
            ).first()
            if campagne is None:
                return Response({"error": "Campagne inconnue pour cette association."},
                                status=status.HTTP_400_BAD_REQUEST)

        a_ajouter, refuses = _trier_personnes_affectables([institution.id], demandes)
        # Une équipe vide n'est pas une équipe : on ne la crée pas, et on dit pourquoi chaque
        # personne a été écartée. La créer quand même laisserait une coquille dans
        # l'arborescence, que personne ne viendrait nettoyer.
        if not a_ajouter:
            return Response(
                {"error": "Aucune des personnes sélectionnées ne peut rejoindre une équipe "
                          "de cette association.",
                 "refuses": refuses},
                status=status.HTTP_400_BAD_REQUEST,
            )

        team = Team.objects.create(
            name=nom, institution=institution, equipe_parente=parente,
            description=(request.data.get('description') or '').strip() or None,
            environment=get_active_environment(request),
        )
        team.members.add(*a_ajouter)
        # Les salons naissent avec l'équipe, ici comme dans perform_create : une équipe
        # d'intervention constituée dans l'urgence est précisément celle qui a besoin de
        # pouvoir se parler tout de suite.
        from .matrix import provisionner_salons_equipe

        provisionner_salons_equipe(team, get_active_environment(request), request)

        titre = (request.data.get('mission_titre') or '').strip()
        if titre:
            _definir_mission(request, team, titre, crise)
        elif crise is not None:
            # Rattachement à la crise même sans mission : affecter une équipe à une crise est
            # une décision à part entière, et l'exiger accompagnée d'un titre de mission
            # forcerait à inventer une phrase (même chemin que `assigner_crise`).
            _rattacher_equipe_a_crise(team, crise)

        creneaux, creneaux_ignores = _creneaux_choisis(
            request.data.get('creneaux'), a_ajouter)
        creneaux_enregistres, hors_periode = _confirmer_tours_de_garde(
            request, campagne, creneaux)
        creneaux_ignores.extend(hors_periode)
        creneaux_planning, conflits_planning = _poser_creneaux_planning(
            request, team, creneaux)

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            objets_ids=[str(u) for u in a_ajouter],
            crise=crise,
            commentaire=(
                f"Équipe d'intervention « {team.name} » constituée avec "
                f"{len(a_ajouter)} personne(s)"
                + (f", {len(refuses)} écartée(s)" if refuses else "")
                + (f", mission « {titre} »" if titre else "")
                + (f", {len(creneaux)} créneau(x) pointé(s)" if creneaux else "")
            ),
        )

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutes": len(a_ajouter),
            "deja_presents": 0,
            # Jamais tus : une équipe constituée à six quand on en a coché huit doit le dire.
            "refuses": refuses,
            "creneaux_pointes": len(creneaux),
            "creneaux_enregistres": creneaux_enregistres,
            "creneaux_ignores": creneaux_ignores,
            "creneaux_planning": creneaux_planning,
            "conflits_planning": conflits_planning,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='definir-delegation')
    def definir_delegation(self, request, pk=None):
        """Délègue l'équipe à une institution/association qui la gère au quotidien pour le
        compte de l'institution responsable — réservé à l'institution responsable elle-même
        (déléguer plus loin reste sa décision, jamais celle de la déléguée en place)."""
        team = self.get_object()
        if not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut la déléguer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        institution_id = request.data.get('institution_id')
        try:
            institution = Institution.objects.get(id=institution_id)
        except (Institution.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Institution introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if institution.id == team.institution_id:
            return Response(
                {"error": "L'institution délégataire doit être différente de l'institution responsable."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        commentaire = (request.data.get('commentaire') or '').strip()

        TeamDelegation.objects.filter(team=team, active=True).update(
            active=False, date_fin=timezone.now()
        )
        TeamDelegation.objects.create(
            team=team, institution=institution, commentaire=commentaire,
            environment=get_active_environment(request),
        )
        team.institution_delegataire = institution
        team.save(update_fields=['institution_delegataire'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Équipe déléguée à {institution.nom}",
        )
        _notifier_contacts_institution(
            request, institution, "Délégation d'équipe",
            f"Votre institution a été désignée pour gérer l'équipe « {team.name} ».",
        )
        _notifier_membres_equipe(
            request, team, "Équipe déléguée",
            f"Votre équipe est désormais gérée par {institution.nom}.",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='retirer-delegation')
    def retirer_delegation(self, request, pk=None):
        """Met fin à la délégation en cours de l'équipe — réservé à l'institution responsable."""
        team = self.get_object()
        if not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut retirer sa délégation."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not team.institution_delegataire_id:
            return Response({"error": "Cette équipe n'est pas déléguée."}, status=status.HTTP_400_BAD_REQUEST)

        ancienne = team.institution_delegataire
        TeamDelegation.objects.filter(team=team, active=True).update(
            active=False, date_fin=timezone.now()
        )
        team.institution_delegataire = None
        team.save(update_fields=['institution_delegataire'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Délégation à {ancienne.nom} retirée",
        )
        _notifier_contacts_institution(
            request, ancienne, "Fin de délégation d'équipe",
            f"Votre institution n'est plus en charge de l'équipe « {team.name} ».",
        )
        _notifier_membres_equipe(
            request, team, "Fin de délégation",
            f"{ancienne.nom} ne gère plus votre équipe.",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='assigner-ressource')
    def assigner_ressource(self, request, pk=None):
        """Ajoute une offre (bénévole seul, bénévole+matériel, ou matériel seul) comme
        ressource de l'équipe, rattachée à sa mission active s'il y en a une (facultative depuis
        le 20/10/2026, voir _affecter_ressource) — voir Team.mission_active. Ajoute
        aussi l'auteur de l'offre comme membre de l'équipe, comme le faisait déjà l'ancien
        mécanisme de "missions" assignées."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des ressources qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        refus = _refus_de_prendre_la_ressource(request, team, offer)
        if refus:
            return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)

        _affecter_ressource(request, team, offer)

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=False, methods=['post'], url_path='depuis-offres', permission_classes=[IsInstitutionalActor])
    def depuis_offres(self, request):
        """POST /api/teams/depuis-offres/ {nom, couleur?, description?, crise, offres[]} -- crée une
        équipe à partir de bénévoles spontanés (offres d'aide), en un geste depuis la cellule de
        crise (23/11/2026).

        Mêmes règles que les deux gestes qu'il enchaîne : la création d'équipe (perform_create :
        institution de l'appelant, salons, main courante) puis l'affectation de chaque offre
        (_affecter_ressource : offre retenue, bénévole invité et ajouté, lien de confirmation).
        Tout ou rien : une offre déjà retenue ailleurs fait échouer l'ensemble, sans équipe
        à moitié créée."""
        nom = (request.data.get('nom') or '').strip()[:100]
        offre_ids = request.data.get('offres') or []
        crise = Crisis.objects.filter(pk=request.data.get('crise') or None,
                                      environment=get_active_environment(request)).first()
        if not nom:
            return Response({"error": "Donnez un nom à l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        # « Nouvelle équipe » depuis le poste Logistique (30/11/2026) : une équipe sans bénévole au
        # départ, que l'on complète ensuite (ou que l'on rattache à une équipe comme sous-équipe).
        sans_benevoles = request.data.get('sans_benevoles') is True
        if not isinstance(offre_ids, list) or (not offre_ids and not sans_benevoles):
            return Response({"error": "Sélectionnez au moins un bénévole."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            offres = list(Offer.objects.filter(pk__in=offre_ids, environment=get_active_environment(request)))
        except (ValueError, DjangoValidationError):
            return Response({"error": "Identifiant d'offre invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if len(offres) != len(set(map(str, offre_ids))):
            return Response({"error": "Une ou plusieurs offres sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)
        retenues = [o for o in offres if o.status != Status.AVAILABLE or o.actif is False]
        if retenues:
            return Response({"error": f"{len(retenues)} offre(s) ne sont plus disponibles (déjà retenues ou retirées) : "
                                      "rechargez la liste."}, status=status.HTTP_409_CONFLICT)
        serializer = TeamSerializer(data={
            'name': nom, 'color': (request.data.get('couleur') or '#3b82f6')[:7],
            'description': (request.data.get('description') or '')[:2000] or None,
            'assigned_crisis_ids': [str(crise.id)],
        }, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            self.perform_create(serializer)
            team = serializer.instance
            for offre in offres:
                _affecter_ressource(request, team, offre)
            audit_log(request=request, action_code="CREATION", objet_type="Team", objet_id=team.id, crise=crise,
                      commentaire=(f"Équipe « {team.name} » constituée de {len(offres)} bénévole(s) spontané(s)" if offres
                                   else f"Équipe « {team.name} » créée depuis la cellule de crise"))
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='assigner-ressources')
    def assigner_ressources(self, request, pk=None):
        """Affecte plusieurs offres d'un coup à cette équipe existante (page Signalements,
        « Affecter à une équipe », demande utilisateur du 20/10/2026) : mêmes règles
        qu'assigner_ressource, offre par offre, mission comprise (facultative). Les offres déjà affectées à l'équipe
        sont ignorées (pas de second email de confirmation)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez affecter des ressources qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_ids = request.data.get('offer_ids') or []
        if not isinstance(offer_ids, list) or not offer_ids:
            return Response({"error": "Aucune offre sélectionnée."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            offres = list(Offer.objects.filter(pk__in=offer_ids))
        except (ValueError, DjangoValidationError):
            return Response({"error": "Identifiant d'offre invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if len(offres) != len(set(map(str, offer_ids))):
            return Response({"error": "Une ou plusieurs offres sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)

        deja_affectees = set(team.assigned_offers.filter(pk__in=[o.pk for o in offres]).values_list('pk', flat=True))
        # Tout ou rien, et avant la première écriture.
        for offer in offres:
            refus = None if offer.pk in deja_affectees else _refus_de_prendre_la_ressource(request, team, offer)
            if refus:
                return Response({"error": f"« {offer.title} » : {refus}"}, status=status.HTTP_403_FORBIDDEN)
        ajoutees = 0
        with transaction.atomic():
            for offer in offres:
                if offer.pk in deja_affectees:
                    continue
                _affecter_ressource(request, team, offer)
                ajoutees += 1

        team.refresh_from_db()
        return Response({
            "team": TeamSerializer(team, context=self.get_serializer_context()).data,
            "ajoutees": ajoutees,
            "deja_affectees": len(deja_affectees),
        })

    @action(detail=True, methods=['post'], url_path='supprimer', permission_classes=[IsInstitutionalActor])
    def supprimer(self, request, pk=None):
        """Suppression DÉFINITIVE (demande utilisateur du 20/10/2026), à côté de la désactivation
        réversible (DELETE, perform_destroy). Réservée à l'institution responsable (comme la
        délégation) ou à un administrateur. Les ressources retenues par l'équipe redeviennent
        disponibles ; dossiers, points, plans et journaux radio sont conservés, sans équipe
        (SET_NULL) ; délégations, engagements et canaux de l'équipe sont supprimés avec elle."""
        team = self.get_object()
        if team.institution_id and not _appartient_a_institution(request, team.institution):
            return Response(
                {"error": "Seule l'institution responsable de l'équipe peut la supprimer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            for offer in team.assigned_offers.all():
                _liberer_ressource(team, offer)
            audit_log(
                request=request,
                action_code="SUPPRESSION",
                objet_type="Team",
                objet_id=team.id,
                commentaire=f"Suppression définitive de l'équipe : {team.name}",
            )
            team.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='retirer-ressource')
    def retirer_ressource(self, request, pk=None):
        """Retire une offre des ressources de l'équipe — ne vide le lien Offer.mission que s'il
        pointait bien vers la mission active de CETTE équipe (une offre déjà réaffectée
        ailleurs entre-temps ne doit pas se faire couper son lien par erreur)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez retirer des ressources que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if not team.assigned_offers.filter(pk=offer.pk).exists():
            return Response({"error": "Cette offre n'est pas une ressource de cette équipe."},
                            status=status.HTTP_400_BAD_REQUEST)

        team.assigned_offers.remove(offer)
        # Redevient disponible pour une autre équipe — symétrique du passage à INDISPONIBLE
        # dans assigner_ressource, sauf si l'offre a été basculée ailleurs entre-temps.
        _liberer_ressource(team, offer)

        audit_log(
            request=request,
            action_code="SUPPRESSION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Ressource retirée : « {offer.title} »",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='definir-statut-ressource')
    def definir_statut_ressource(self, request, pk=None):
        """Fait avancer manuellement le statut d'engagement d'une ressource assignée (en
        attente / confirmé / en transit / arrivé / décliné) — sans contrainte de séquence,
        contrairement au canal public (EngagementRessourcePublicView) : l'équipe peut sauter
        directement à "arrivé" si elle l'apprend par un autre biais."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez modifier le statut des ressources que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        offer_id = request.data.get('offer_id')
        try:
            offer = Offer.objects.get(id=offer_id)
        except (Offer.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Offre introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            engagement = offer.engagement
        except EngagementRessource.DoesNotExist:
            return Response({"error": "Cette offre n'a pas d'engagement à suivre."}, status=status.HTTP_400_BAD_REQUEST)
        if engagement.team_id != team.id:
            return Response({"error": "Cette offre est engagée auprès d'une autre équipe."},
                            status=status.HTTP_403_FORBIDDEN)

        statut = request.data.get('statut')
        if statut not in StatutEngagementRessource.values:
            return Response({"error": "Statut invalide."}, status=status.HTTP_400_BAD_REQUEST)

        engagement.statut = statut
        now = timezone.now()
        if statut == StatutEngagementRessource.CONFIRME and not engagement.date_confirmation:
            engagement.date_confirmation = now
        elif statut == StatutEngagementRessource.EN_TRANSIT and not engagement.date_transit:
            engagement.date_transit = now
        elif statut == StatutEngagementRessource.ARRIVE and not engagement.date_arrivee:
            engagement.date_arrivee = now
        elif statut == StatutEngagementRessource.RENTRE and not engagement.date_retour:
            engagement.date_retour = now
        engagement.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Ressource « {offer.title} » — statut : {engagement.get_statut_display()}",
        )

        # Angle mort relevé en audit : contrairement à assigner_ressource (email systématique
        # via send_engagement_confirmation_email), un changement de statut manuel ultérieur ne
        # notifiait jamais la personne/l'entreprise ayant proposé la ressource.
        destinataire_email = offer.author.email if offer.author_id else offer.email_offer
        titre = f"Ressource « {offer.title} » : statut mis à jour"
        message = f"Le statut de votre ressource « {offer.title} » est désormais : {engagement.get_statut_display()}."
        if offer.author_id:
            Notification.objects.create(
                utilisateur=offer.author, titre=titre, message=message, environment=engagement.environment,
            )
        if destinataire_email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[destinataire_email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email statut ressource : {e}")

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='creer-dossier')
    def creer_dossier(self, request, pk=None):
        """Crée un dossier directement pour l'équipe, sans demande/signalement d'origine — pour
        une mission générale (garde du feu, surveillance d'un site...). Peuple les participants
        et l'historique comme les dossiers créés par affectation d'une demande (voir
        populate_dossier_participants_and_notify), pour que Suivi/commentaires/photos
        fonctionnent identiquement."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez créer un dossier que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        titre = (request.data.get('titre') or '').strip()
        description = (request.data.get('description') or '').strip()
        if not titre or not description:
            return Response(
                {"error": "Le titre et la description du dossier sont obligatoires."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        crise_id = request.data.get('crise_id')
        try:
            crise = Crisis.objects.get(id=crise_id)
        except (Crisis.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        validate_crisis_open(crise, field_name="crise_id")

        priorite = request.data.get('priorite') or Dossier.Priorite.NORMALE
        if priorite not in Dossier.Priorite.values:
            return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)

        dossier = Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
            crise=crise,
            equipe=team,
            mission=team.mission_active,
            titre=titre,
            description=description,
            priorite=priorite,
            statut=Dossier.Statut.AFFECTE,
            environment=get_active_environment(request),
        )
        populate_dossier_participants_and_notify(dossier, equipe=team)
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Création",
            commentaire=f"Dossier créé directement pour la mission de l'équipe {team.name}",
            environment=dossier.environment,
        )

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Dossier",
            objet_id=dossier.id,
            commentaire=f"Création dossier (sans demande) : {dossier}",
        )

        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='lier-point')
    def lier_point(self, request, pk=None):
        """Rattache un point opérationnel existant (regroupement des moyens, carburant...) à
        l'équipe, pour se regrouper/se restaurer/faire le plein avant ou pendant une mission —
        voir PointOperationnel.equipe. Réservé aux points pas déjà rattachés à une AUTRE
        équipe : reprendre le point de quelqu'un d'autre depuis ce raccourci serait surprenant,
        la réaffectation manuelle reste possible depuis la fiche du point elle-même."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez lier un point qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        point_id = request.data.get('point_id')
        try:
            point = PointOperationnel.objects.get(id=point_id, environment=team.environment)
        except (PointOperationnel.DoesNotExist, ValueError, TypeError, DjangoValidationError):
            return Response({"error": "Point introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if point.equipe_id and point.equipe_id != team.id:
            return Response(
                {"error": "Ce point est déjà rattaché à une autre équipe."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Le point doit relever de l'appelant (22/12/2026) : l'équipe rattachée tient ensuite son
        # registre de présence et son stock. Le sien, celui d'une crise qu'il pilote, ou un
        # point que personne ne tient encore sur une crise où il intervient.
        if not administre(request, point):
            from . import role_crise
            from .pilotage_centres import institutions_du_point
            tenu_par = institutions_du_point(point)
            miennes = set(role_crise.institutions_de(request))
            a_moi = bool(tenu_par & miennes)
            pilote = point.crise_id is not None and role_crise.est_gestionnaire(request, point.crise)
            libre = not tenu_par and (point.crise_id is None or role_crise.est_membre(request, point.crise))
            if not (a_moi or pilote or libre):
                return Response({"error": "Ce point est tenu par une autre institution : demandez-lui de le rattacher."},
                                status=status.HTTP_403_FORBIDDEN)

        if point.crise_id:
            refus = _refus_equipe_privee_sur_crise(team, point.crise)
            if refus:
                return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)
        point.equipe = team
        point.save(update_fields=['equipe'])
        if point.crise_id:
            _rattacher_equipe_a_crise(team, point.crise)
            # Voir assigner_crise : même invariant spécialités ↔ crise.
            affecter_competences_aux_crises(team, request)
            _assurer_implication_impliquee(request, team.institution_id, point.crise)

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Point lié : « {point.nom} » ({point.type.libelle})",
        )
        _notifier_membres_equipe(
            request, team, "Point rattaché à votre équipe",
            f"Le point « {point.nom} » ({point.type.libelle}) est désormais rattaché à votre équipe.",
        )

        return Response(PointOperationnelSerializer(point, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='assigner-crise')
    def assigner_crise(self, request, pk=None):
        """Rattache l'équipe à une crise (Team.assigned_crises) — purement additif (`.add()`,
        jamais un `.set()` qui écraserait les crises déjà assignées), même geste que
        PlanViewSet.activer. Nécessaire en plus de lier_point : une équipe peut être liée à un
        point d'une crise (PointOperationnel.equipe) SANS que la crise elle-même apparaisse
        dans Team.assigned_crises — deux champs distincts, or plusieurs vues s'appuient
        spécifiquement sur ce second champ (recrutement scopé à la crise, ressources
        mobilisées, matching hébergement) : un oubli ici les laisse silencieusement vides."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez assigner une crise qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        crise_id = request.data.get('crise_id')
        try:
            crise = Crisis.objects.get(id=crise_id)
        except (Crisis.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        refus = _refus_equipe_privee_sur_crise(team, crise)
        if refus:
            return Response({"error": refus}, status=status.HTTP_403_FORBIDDEN)

        _rattacher_equipe_a_crise(team, crise)
        # Les spécialités de la fiche équipe doivent exister comme AffectationCompetence SUR
        # CETTE CRISE, sinon meilleure_equipe_pour_competence ne connaît pas l'équipe et aucune
        # demande ne lui est jamais suggérée : une équipe EXISTANTE rattachée à une nouvelle
        # crise (le cas courant du wizard de démarrage) restait muette, alors qu'une équipe
        # créée au même moment fonctionnait. Strictement additif (voir
        # affecter_competences_aux_crises).
        affecter_competences_aux_crises(team, request)
        _assurer_implication_impliquee(request, team.institution_id, crise)
        _notifier_membres_equipe(
            request, team, "Équipe rattachée à une crise",
            f"Votre équipe est désormais rattachée à la crise « {crise.name} ».",
        )

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Crise assignée : « {crise.name} »",
        )

        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='provisionner-canal-meshcore')
    def provisionner_canal_meshcore(self, request, pk=None):
        """Crée (ou régénère) LE canal MeshCore privé de cette équipe, et envoie ses
        informations (nom + clé) en DM à chaque membre équipé d'un nœud MeshCore personnel
        actif — répond au problème de routage des DM (MessageMeshLog.equipe résolu via
        `expediteur.teams.first()`, arbitraire dès qu'un utilisateur appartient à plusieurs
        équipes) : un message de canal, lui, appartient sans ambiguïté à l'équipe du canal.

        `regenerer=true` génère une nouvelle clé (l'ancienne cesse de fonctionner pour qui l'a
        déjà) et la renvoie à tous les membres ACTUELS uniquement — c'est le mécanisme de
        révocation : retirer un membre problématique de l'équipe puis régénérer coupe son
        accès, sans avoir à suivre individuellement qui a reçu quelle clé.

        Ne pousse rien à distance sur les nœuds personnels (impossible : un canal MeshCore se
        configure localement sur chaque appareil, voir docstring de CanalMeshCore) — le
        destinataire du DM doit configurer le canal lui-même sur son propre nœud. Le
        service-pont, en revanche, provisionne automatiquement sa copie du canal sur le
        companion partagé (voir CompagnonMeshCoreViewSet.canaux_a_provisionner et
        boucle_provisionnement_canaux côté pont), pour pouvoir y envoyer/recevoir en son nom."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un canal MeshCore que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        regenerer = bool(request.data.get('regenerer'))
        canal = getattr(team, 'canal_meshcore', None)
        if regenerer and canal is not None and canal.cle_fournie:
            return Response({"error": "La clé de ce canal vient de votre structure : la plateforme ne la remplace pas. "
                                      "Saisissez la nouvelle clé dans « Personnaliser »."}, status=status.HTTP_400_BAD_REQUEST)
        canal_nouveau = canal is None
        if canal is None:
            canal = CanalMeshCore.objects.create(
                equipe=team, institution=team.institution,
                nom=f"Équipe {team.name}"[:32],
                cle_partagee_hex=secrets.token_hex(16),
                sur_passerelle=True, personnalise=True,   # créé à la main, comme avant le 25/11/2026
                environment=get_active_environment(request),
            )
        elif regenerer:
            # Avant d'écraser canal_idx/compagnon : si l'ancien canal était déjà provisionné
            # sur un companion, on garde une trace de CET emplacement précis pour que le pont
            # puisse le libérer lui-même 48h plus tard (voir CanalMeshCoreObsolete) -- une fois
            # canal.save() exécuté ci-dessous, cette information n'existe plus nulle part
            # ailleurs.
            # Un ancien slot par radio où le canal était installé (ProvisionCanalMeshCore).
            for provision in canal.provisions.all():
                CanalMeshCoreObsolete.objects.create(
                    canal=canal, compagnon_id=provision.compagnon_id, canal_idx=provision.canal_idx,
                    supprimer_apres=timezone.now() + datetime.timedelta(hours=48),
                    environment=get_active_environment(request),
                )
            canal.cle_partagee_hex = secrets.token_hex(16)
            canal.save(update_fields=['cle_partagee_hex'])
            # La clé change : les slots actuels ne correspondent plus à rien, chaque pont doit
            # réinstaller le canal avec la nouvelle clé (voir canaux_a_provisionner).
            canal.provisions.all().delete()

        compagnon = _compagnon_pour_equipe(CompagnonMeshCore, team)

        destinataires = []
        if compagnon is not None:
            noeuds = NoeudMeshUtilisateur.objects.filter(utilisateur__in=team.members.all(), actif=True).select_related('utilisateur')
            for noeud in noeuds:
                MessageMeshLog.objects.create(
                    compagnon=compagnon,
                    direction=DirectionMessageMesh.SORTANT,
                    contact_pubkey_hex=noeud.pubkey_hex,
                    # Clé en premier (copier-coller plus facile, demande explicite) et message
                    # volontairement court : un message plus long échoue nettement plus souvent
                    # en LoRa (temps d'antenne plus long = plus exposé aux collisions/erreurs),
                    # constaté en pratique ce soir — 0% de réussite au-delà de ~75 octets contre
                    # ~50% pour un message très court, dans les mêmes conditions radio.
                    contenu=f"{canal.cle_partagee_hex} - {canal.nom}",
                    statut=StatutMessageMesh.EN_ATTENTE,
                    expediteur=request.user,
                    equipe=team,
                    environment=get_active_environment(request),
                )
                destinataires.append(noeud.utilisateur_id)

        audit_log(
            request=request,
            action_code="CREATION" if canal_nouveau else "MODIFICATION",
            objet_type="CanalMeshCore",
            objet_id=canal.id,
            commentaire=(
                f"Canal MeshCore {'régénéré' if regenerer else 'provisionné'} pour l'équipe « {team.name} » "
                f"— clé envoyée à {len(destinataires)} membre(s) équipé(s)."
            ),
        )

        return Response({
            "canal_id": str(canal.id),
            "nom": canal.nom,
            "destinataires": len(destinataires),
            "compagnon_disponible": compagnon is not None,
        })

    @action(detail=True, methods=['post'], url_path='provisionner-salon-matrix')
    @_sans_matrix
    def provisionner_salon_matrix(self, request, pk=None):
        """Active le salon Matrix privé de cette équipe (voir SalonMatrixEquipe) -- ne crée que
        la ligne côté Django, `room_id` reste vide tant que le pont matrix-bridge ne l'a pas
        créé côté Synapse (poll périodique, voir matrix-bridge/bridge.py). Idempotent : rappeler
        cette action sur un salon déjà provisionné ne fait rien de plus (le pont resynchronise
        déjà les membres en continu, pas besoin d'un second déclenchement manuel)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un salon Matrix que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        environment = get_active_environment(request)
        # LES DEUX salons, depuis le 11/11/2026 : toute équipe a un salon Intervenants et un
        # salon Encadrement. Provisionner le seul salon général laisserait l'encadrement sans
        # endroit pour se parler, et il faudrait un second geste que personne ne devinerait.
        salons = []
        for type_salon in (TypeSalonEquipe.INTERVENANTS, TypeSalonEquipe.ENCADREMENT):
            salon, cree = SalonMatrixEquipe.objects.get_or_create(
                equipe=team, type=type_salon, crise=None, defaults={"environment": environment},
            )
            salons.append(salon)
            audit_log(
                request=request,
                action_code="CREATION" if cree else "MODIFICATION",
                objet_type="SalonMatrixEquipe",
                objet_id=salon.id,
                commentaire=(
                    f"Salon Matrix {salon.get_type_display()} "
                    f"{'provisionné' if cree else 'déjà actif'} pour l'équipe « {team.name} »."
                ),
            )

        return Response(
            SalonMatrixEquipeSerializer(salons, many=True, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='definir-encadrement')
    def definir_encadrement(self, request, pk=None):
        """Désigne les membres qui forment l'encadrement de CETTE équipe.

        Demande du 11/11/2026 : le statut d'encadrement se définit depuis la page de l'équipe.
        Il est **par équipe** — la même personne peut encadrer son département et n'être
        qu'intervenante ailleurs — ce que ni `leader` ni `regulateur` (une seule personne
        chacun) ni `AffectationRoleOperationnel` (par institution) ne pouvaient porter.

        Action dédiée plutôt qu'un champ inscriptible par PATCH, pour deux garanties qu'un
        PATCH ne donne pas : **un encadrant doit être membre de l'équipe** (l'encadrement est
        une qualité au sein de l'équipe, pas une appartenance de plus), et le changement est
        journalisé — il décide de la composition d'un salon Matrix, donc de qui lit quoi.

        Remplace la liste entière (`set`), ce qui rend l'appel idempotent et permet de retirer
        quelqu'un sans action de retrait séparée."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez définir l'encadrement que des équipes de votre "
                          "institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        ids = request.data.get('membres_encadrement')
        if ids is None:
            return Response(
                {"error": "Le champ 'membres_encadrement' est requis (liste d'identifiants, "
                          "éventuellement vide pour retirer tout l'encadrement)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(ids, list):
            return Response({"error": "'membres_encadrement' doit être une liste."},
                            status=status.HTTP_400_BAD_REQUEST)

        membres = list(team.members.filter(id__in=ids))
        hors_equipe = set(str(i) for i in ids) - {str(m.id) for m in membres}
        if hors_equipe:
            # Refus explicite plutôt qu'un filtrage silencieux : désigner quelqu'un qui n'est
            # pas de l'équipe est une erreur de saisie, et l'ignorer ferait croire que
            # l'encadrement a été posé.
            return Response(
                {"error": "Ces personnes ne sont pas membres de l'équipe : "
                          + ", ".join(sorted(hors_equipe))
                          + ". Ajoutez-les à l'équipe avant de les désigner comme encadrement.",
                 "hors_equipe": sorted(hors_equipe)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        _poser_encadrement(request, team, membres)

        return Response(TeamSerializer(team, context={'request': request}).data)

    # ── Organiser les équipes d'une association depuis la page Membres (16/12/2026) ─────────
    #
    # Demande de Sylvain : « la vue équipe doit permettre de créer des équipes, sous-équipes,
    # équipes par spécialités, et de valider qui est cadre ». Les actions existantes servaient
    # la constitution d'une équipe d'intervention à partir d'une sélection (jamais vide) ; ici on
    # bâtit l'organisation elle-même, qui peut commencer par une équipe sans personne.

    def _parente_valide(self, request, institution, parente_id, equipe=None):
        """L'équipe parente demandée, vérifiée : même institution, gérable par l'appelant, et
        pas l'équipe elle-même ni l'une de ses descendantes (sinon l'arbre boucle)."""
        if not parente_id:
            return None
        parente = Team.objects.filter(pk=parente_id, institution=institution, actif=True).first()
        if parente is None:
            raise ValidationError({"error": "Équipe parente inconnue pour cette association."})
        if equipe is not None:
            courante, vues = parente, set()
            while courante is not None and courante.pk not in vues:
                if courante.pk == equipe.pk:
                    raise ValidationError({"error": "Une équipe ne peut pas être rattachée à elle-même "
                                                    "ni à l'une de ses sous-équipes."})
                vues.add(courante.pk)
                courante = courante.equipe_parente
        if not peut_gerer_equipe(request, parente):
            raise PermissionDenied(MESSAGE_REFUS)
        return parente

    @staticmethod
    def _competences(ids):
        if ids is None:
            return None
        if not isinstance(ids, list):
            raise ValidationError({"error": "'competences' doit être une liste."})
        trouvees = list(Competence.objects.filter(id__in=ids))
        if len(trouvees) != len(set(str(i) for i in ids)):
            raise ValidationError({"error": "Spécialité inconnue."})
        return trouvees

    @action(detail=False, methods=['post'], url_path='creer-equipe')
    def creer_equipe(self, request):
        """Crée une équipe de l'association : nom, rattachement facultatif (sous-équipe),
        spécialités, et éventuellement ses premiers membres, son chef et ses cadres.

        Contrairement à `creer-avec-membres`, une équipe sans personne est permise : on pose
        d'abord l'organisation (« Secours », « Logistique », leurs sous-équipes), on la remplit
        ensuite. Le droit est celui du bureau de l'association (ou des cadres de l'équipe
        parente), quel que soit le type de compte."""
        from .recrutement_association import peut_instruire

        institution = Institution.objects.filter(pk=request.data.get('institution')).first() \
            if request.data.get('institution') else None
        if institution is None:
            return Response({"error": "Institution inconnue."}, status=status.HTTP_400_BAD_REQUEST)
        env = get_active_environment(request)
        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({"error": "Le nom de l'équipe est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            _refuser_equipe_homonyme(nom, institution, env)
        except ValidationError as refus:
            return Response({"error": refus.detail["name"][0]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            parente = self._parente_valide(request, institution, request.data.get('equipe_parente'))
            competences = self._competences(request.data.get('competences'))
        except ValidationError as refus:
            return Response(refus.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as refus:
            return Response({"error": str(refus.detail)}, status=status.HTTP_403_FORBIDDEN)
        # Sans parente, seul le bureau crée une équipe ; sous une parente, ses cadres aussi.
        if parente is None and not peut_instruire(request.user, institution) \
                and effective_role_or_none(request) != UserRole.ADMINISTRATOR:
            return Response({"error": "Seul le bureau de cette association peut créer une équipe "
                                      "à la racine de son organisation."}, status=status.HTTP_403_FORBIDDEN)

        demandes = request.data.get('membres') or []
        if not isinstance(demandes, list):
            return Response({"error": "'membres' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)
        a_ajouter, refuses = _trier_personnes_affectables([institution.id], demandes) if demandes else ([], [])
        presents = {str(u) for u in a_ajouter}
        cadres = [str(c) for c in (request.data.get('cadres') or [])]
        chef = request.data.get('chef') or None
        hors = sorted((set(cadres) | ({str(chef)} if chef else set())) - presents)
        if hors:
            return Response({"error": "Le chef et les cadres doivent faire partie des membres retenus de l'équipe.",
                             "hors_equipe": hors, "refuses": refuses}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            team = Team.objects.create(
                name=nom, institution=institution, equipe_parente=parente, environment=env,
                description=(request.data.get('description') or '').strip() or None,
                leader_id=chef,
            )
            if a_ajouter:
                team.members.add(*a_ajouter)
            if competences:
                team.competences.set(competences)
            if cadres:
                _poser_encadrement(request, team, list(User.objects.filter(id__in=cadres)))
        from .matrix import provisionner_salons_equipe
        provisionner_salons_equipe(team, env, request)
        audit_log(request=request, action_code="CREATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"Équipe « {team.name} » créée"
                              + (f" sous « {parente.name} »" if parente else "")
                              + f", {len(a_ajouter)} membre(s).")
        team.refresh_from_db()
        return Response({"team": TeamSerializer(team, context=self.get_serializer_context()).data,
                         "ajoutes": len(a_ajouter), "refuses": refuses}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='modifier-structure')
    def modifier_structure(self, request, pk=None):
        """Renomme une équipe, change son rattachement, ses spécialités ou son chef. Seuls les
        champs envoyés changent. Le chef doit être membre de l'équipe ; le retirer : `chef: null`."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team) or not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        champs = []
        donnees = request.data
        try:
            if 'nom' in donnees:
                nom = (donnees.get('nom') or '').strip()
                if not nom:
                    return Response({"error": "Le nom de l'équipe est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)
                if nom != team.name:
                    _refuser_equipe_homonyme(nom, team.institution, team.environment, sauf=team)
                    team.name = nom
                    champs.append('name')
            if 'description' in donnees:
                team.description = (donnees.get('description') or '').strip() or None
                champs.append('description')
            if 'equipe_parente' in donnees:
                parente = self._parente_valide(request, team.institution, donnees.get('equipe_parente'), equipe=team)
                if parente is None and team.equipe_parente_id is not None:
                    from .recrutement_association import peut_instruire
                    if not peut_instruire(request.user, team.institution) \
                            and not administre(request, team):
                        raise PermissionDenied("Seul le bureau peut placer une équipe à la racine de l'organisation.")
                team.equipe_parente = parente
                champs.append('equipe_parente')
            if 'chef' in donnees:
                chef = donnees.get('chef') or None
                if chef and not team.members.filter(pk=chef).exists():
                    return Response({"error": "Le chef doit être membre de l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
                team.leader_id = chef
                champs.append('leader')
            competences = self._competences(donnees.get('competences')) if 'competences' in donnees else None
        except ValidationError as refus:
            detail = refus.detail
            if isinstance(detail, dict) and 'name' in detail:
                detail = {"error": detail['name'][0]}
            return Response(detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as refus:
            return Response({"error": str(refus.detail)}, status=status.HTTP_403_FORBIDDEN)
        if champs:
            team.save(update_fields=champs)
        if competences is not None:
            team.competences.set(competences)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  commentaire=f"Équipe « {team.name} » : " + ", ".join(champs + (['spécialités'] if competences is not None else [])) + " modifié(s).")
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='retirer-membres')
    def retirer_membres(self, request, pk=None):
        """Retire des personnes de l'équipe (et donc de son encadrement et de la place de chef)."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team) or not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)
        ids = request.data.get('utilisateurs')
        if not isinstance(ids, list) or not ids:
            return Response({"error": "Aucune personne à retirer."}, status=status.HTTP_400_BAD_REQUEST)
        partants = list(team.members.filter(id__in=ids))
        if not partants:
            return Response({"error": "Ces personnes ne sont pas membres de l'équipe."}, status=status.HTTP_400_BAD_REQUEST)
        team.membres_encadrement.remove(*partants)
        team.members.remove(*partants)
        if team.leader_id and any(p.pk == team.leader_id for p in partants):
            team.leader = None
            team.save(update_fields=['leader'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                  objets_ids=[str(p.pk) for p in partants],
                  commentaire=f"{len(partants)} personne(s) retirée(s) de l'équipe « {team.name} ».")
        team.refresh_from_db()
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)


    def _est_cadre(self, request, team) -> bool:
        """« Cadre » (accord utilisateur du 26/09) : acteur institutionnel au sens large, OU le
        chef d'équipe lui-même -- même définition réutilisée pour le compteur d'engagement et
        pour le bouton « Vu » (accusé de réception réservé aux cadres, voir
        salon_matrix_reagir)."""
        if IsInstitutionalActor().has_permission(request, self):
            return True
        return bool(team.leader_id) and team.leader_id == request.user.id

    @action(detail=True, methods=['post'], url_path='demarrer-engagement')
    def demarrer_engagement(self, request, pk=None):
        """Pose engagement_debut=maintenant si l'équipe n'est pas déjà engagée (idempotent) --
        voir Team.engagement_debut. Réservé aux cadres (décision utilisateur du 26/09 : manuel
        dans les deux sens, aucune inférence automatique depuis l'activité)."""
        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)
        if not team.engagement_debut:
            team.engagement_debut = timezone.now()
            team.save(update_fields=['engagement_debut'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                commentaire=f"Équipe « {team.name} » engagée.",
            )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='mettre-au-repos')
    def mettre_au_repos(self, request, pk=None):
        """Repasse engagement_debut à None -- voir demarrer_engagement, même garde cadre."""
        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)
        if team.engagement_debut:
            team.engagement_debut = None
            team.save(update_fields=['engagement_debut'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                commentaire=f"Équipe « {team.name} » mise au repos.",
            )
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['get', 'post'], url_path='salon-matrix-messages')
    @_sans_matrix
    def salon_matrix_messages(self, request, pk=None):
        """Chat intégré à la vue équipe (pas de fenêtre séparée / lien Element, demande
        explicite de Sylvain le 24/09). Contrairement à une première version qui tentait de
        donner à chaque utilisateur un jeton Matrix personnel (voir mémoire de session --
        impossible : l'API admin Synapse "login as user" est retirée dès que MAS gère l'auth),
        tous les messages composés ici transitent par le jeton du bot (voir core/matrix.py) --
        jamais un jeton exposé au navigateur. Accessible à un membre de l'équipe OU à un acteur
        institutionnel qui la gère (régulateur), même s'il n'est pas lui-même membre : dans ce
        second cas on le fait rejoindre le salon à la volée pour qu'il y ait un compte visible."""
        from .matrix import envoyer_message_salon, lister_messages_salon, matrix_user_id, CLE_REACTION_VU

        team = self.get_object()
        est_membre = team.members.filter(id=request.user.id).exists()
        if not est_membre and not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous devez appartenir à cette équipe (ou à son institution) pour accéder à son salon Matrix."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # TYPE EXPLICITE (13/11/2026). Depuis que chaque équipe porte DEUX salons, un
        # `.first()` sans ordre défini pouvait rendre celui d'ENCADREMENT : un simple membre
        # se serait retrouvé dans le salon de commandement de son équipe, et y aurait écrit.
        # `SalonMatrixEquipe` n'a pas d'ordonnancement par défaut, le tirage était donc
        # réellement arbitraire.
        # Le salon de la crise en cours si l'équipe y est engagée, sinon celui de tous les jours
        # (core/salons_de_crise.py). Lecture seule ici : ce chemin ne crée pas de salon.
        from .salons_de_crise import salon_du_contexte
        salon = salon_du_contexte(request, team, creer=False)
        if salon is None or not salon.room_id:
            return Response(
                {"error": "Le salon Matrix de cette équipe n'est pas encore provisionné."},
                status=status.HTTP_409_CONFLICT,
            )

        nom = nom_affichable(request.user, request) or request.user.email
        if not est_membre:
            _assurer_membre_salon_sans_bloquer(request.user, salon.room_id, nom)

        if request.method == 'POST':
            texte = (request.data.get('texte') or '').strip()
            if not texte:
                return Response({"error": "texte requis."}, status=status.HTTP_400_BAD_REQUEST)
            envoyer_message_salon(salon.room_id, request.user, nom, texte, urgent=bool(request.data.get('urgent')))

        # Table de correspondance UUID Django -> nom lisible, pour attribuer les messages postés
        # directement depuis Element (pas de préfixe de nom dans leur corps, contrairement aux
        # messages relayés par ce endpoint -- voir envoyer_message_salon).
        noms = {str(m.id): nom_affichable(m, request) or m.email for m in team.members.all()}
        noms[str(request.user.id)] = nom
        messages = lister_messages_salon(salon.room_id)
        for m in messages:
            m['expediteur_nom'] = noms.get(m['expediteur_id'], 'Compte externe')
            m['moi'] = m['expediteur_id'] == str(request.user.id)
            # "Vu" : ne fait jamais confiance à une réaction dont l'auteur n'est pas cadre au
            # moment de l'affichage (même si quelqu'un réagit depuis Element brut plutôt que le
            # bouton dédié, voir salon_matrix_reagir) -- filtre appliqué ici, pas seulement au
            # bouton d'envoi.
            vus = []
            for r in m.pop('reactions', []):
                if r.get('cle') != CLE_REACTION_VU or not r.get('expediteur_id'):
                    continue
                reacteur = User.objects.filter(pk=r['expediteur_id']).first()
                if reacteur and self._est_cadre_user(reacteur, team):
                    vus.append(noms.get(r['expediteur_id']) or nom_affichable(reacteur, request) or reacteur.email)
            m['vu_par'] = vus

        return Response({"messages": messages})

    def _resoudre_expediteur_mesh(self, message, noms_membres) -> str:
        """Nom à afficher pour un message de canal MeshCore/Meshtastic -- si `expediteur`
        (app) est posé (message SORTANT composé ici), réutilise `noms_membres` comme pour
        Matrix. Sinon (message ENTRANT reçu du pont, jamais d'`expediteur` posé par construction
        — voir MessageCanalMeshCore/MessageCanalMeshtastic), retrouve le compte à partir de
        `contact_pubkey_hex`/`contact_node_num` si son propriétaire a revendiqué ce nœud (voir
        NoeudMeshUtilisateur/NoeudUtilisateurMeshtastic), sinon reste anonyme -- même filet que
        Matrix pour un expéditeur non reconnu."""
        if message.expediteur_id:
            return noms_membres.get(str(message.expediteur_id), 'Compte externe')
        noeud = None
        if isinstance(message, MessageCanalMeshCore) and message.contact_pubkey_hex:
            noeud = NoeudMeshUtilisateur.objects.filter(
                pubkey_hex=message.contact_pubkey_hex, actif=True,
            ).select_related('utilisateur').first()
        elif isinstance(message, MessageCanalMeshtastic) and message.contact_node_num:
            noeud = NoeudUtilisateurMeshtastic.objects.filter(
                node_num=message.contact_node_num, actif=True,
            ).select_related('utilisateur').first()
        if noeud is None:
            return 'Compte externe'
        u = noeud.utilisateur
        return nom_affichable(u, self.request) or u.email

    @action(detail=True, methods=['get', 'post'], url_path='messagerie-unifiee')
    def messagerie_unifiee(self, request, pk=None):
        """Fenêtre de messagerie UNIQUE de l'équipe (05/10/2026 : « le régulateur n'a pas à se
        poser la question » du canal). Depuis le 23/11/2026 : messagerie interne
        (core/conversations.py), plus de Matrix ; l'envoi part aussi par radio, sur le canal de
        crise préfixé de l'indicatif de l'équipe (core/routage_canaux.py). Les messages directs
        radio 1-à-1 ne sont pas mélangés ici."""
        # MESSAGERIE INTERNE depuis le 23/11/2026 (Matrix arrêté, core/conversations.py) : même
        # URL et même forme de réponse, pour que l'application 0.21 continue de marcher.
        # La conversation est celle de la crise ouverte de l'équipe, sinon celle de tous les
        # jours (règle du 16/11, `?crise=` ou `crise` dans le corps pour la nommer).
        from . import conversations as conv
        from .models import SourceMessage
        from .routage_canaux import attribuer_indicatif
        team = self.get_object()
        est_membre = team.members.filter(id=request.user.id).exists()
        if not est_membre and not _peut_operer_equipe(request, team) and not conv.dans_equipe(request.user, team):
            return Response(
                {"error": "Vous devez appartenir à cette équipe (ou à son institution) pour accéder à sa messagerie."},
                status=status.HTTP_403_FORBIDDEN,
            )
        environment = get_active_environment(request)
        crise_id = request.query_params.get("crise") or (request.data.get("crise") if hasattr(request.data, "get") else None)
        conversation = conv.conversation_du_contexte(team, crise_id, environment)

        if request.method == 'POST':
            texte = (request.data.get('texte') or '').strip()
            if not texte:
                return Response({"error": "texte requis."}, status=status.HTTP_400_BAD_REQUEST)
            urgent = bool(request.data.get('urgent'))
            # Le téléphone a peut-être déjà émis ce message par sa propre radio (14/11/2026) :
            # ce protocole est enregistré DÉJÀ ENVOYÉ, le pont ne le rediffuse pas.
            deja_emis_radio = {p.strip() for p in str(request.data.get('deja_emis_radio') or '').upper().split(',') if p.strip()}
            source = SourceMessage.APPLICATION if request.data.get('source') == 'APPLICATION' or deja_emis_radio else SourceMessage.SITE
            # L'identifiant du geste (22/12/2026) : la réponse du premier envoi s'est perdue, le
            # téléphone renvoie. Le message n'est écrit qu'une fois (conv.ecrire le reconnaît) ;
            # il ne doit pas non plus repartir une seconde fois sur les ondes.
            identifiant = str(request.data.get('identifiant') or '')[:120]
            nouveau = True
            message = conv.deja_entendu(conversation, texte, request.user) if deja_emis_radio else None
            if message is None:
                message, nouveau = conv.ecrire(conversation, texte, auteur=request.user, source=source,
                                               urgent=urgent, origine=identifiant)
            elif identifiant:
                if message.origine == identifiant:
                    nouveau = False
                elif not message.origine:
                    message.origine = identifiant
                    message.save(update_fields=["origine"])
            if conversation.crise_id:
                attribuer_indicatif(team, conversation.crise)
            # TRANSITION (23/11/2026) : l'application 0.21 émet par radio sur le canal DE
            # L'ÉQUIPE ; tant qu'elle n'est pas remplacée par une version qui connaît le canal de
            # crise, on continue de le créer au premier message (une seule fois : la fonction
            # envoie la clé à chaque membre équipé, d'où la garde « n'existe pas encore »).
            if not CanalMeshtastic.objects.filter(equipe=team).exists():
                for membre in team.members.all():
                    _assurer_canal_meshtastic_et_notifier(request, team, membre)
            if not CanalMeshCore.objects.filter(equipe=team).exists():
                for membre in team.members.all():
                    _assurer_canal_meshcore_et_notifier(request, team, membre)
            if nouveau:
                conv.diffuser_radio(message, equipe=team, crise=conversation.crise, deja_emis=deja_emis_radio,
                                    auteur=request.user)

        sources = {SourceMessage.MESHTASTIC: "meshtastic", SourceMessage.MESHCORE: "meshcore",
                   SourceMessage.TELEPHONE_RADIO: "radio"}
        derniers = list(conversation.messages.select_related('auteur').order_by('-emis_le')[:200])
        derniers.reverse()
        resultat = [{
            "event_id": str(m.id), "source": sources.get(m.source, "matrix"),
            "texte": m.texte, "horodatage": int(m.emis_le.timestamp() * 1000),
            "expediteur_id": str(m.auteur_id) if m.auteur_id else None,
            "expediteur_nom": conv.nom_auteur(m, request),
            "moi": m.auteur_id == request.user.id,
            "urgent": m.urgent, "vu_par": [],
            "conversation": str(conversation.id),
        } for m in derniers]
        conv.marquer_lu(request.user, conversation)
        return Response({"messages": resultat, "conversation": str(conversation.id),
                         "indicatif": team.indicatif or None})

    def _est_cadre_user(self, user, team) -> bool:
        """Variante de _est_cadre pour un utilisateur ARBITRAIRE (pas forcément l'appelant de la
        requête courante) -- sert à filtrer, à l'affichage, quelles réactions "Vu" comptent
        vraiment (voir salon_matrix_messages)."""
        if user.type in INSTITUTIONAL_TYPES:
            return True
        return bool(team.leader_id) and team.leader_id == user.id

    @action(detail=True, methods=['post'], url_path='salon-matrix-reagir')
    @_sans_matrix
    def salon_matrix_reagir(self, request, pk=None):
        """Accusé de réception "Vu" sur un message du salon -- réservé aux cadres (voir
        _est_cadre), pose une réaction Matrix (voir envoyer_reaction_salon). Symétrique à
        l'ouverture large de l'envoi de message (tout le monde peut écrire, y compris un
        intervenant isolé) : ici au contraire on restreint, pour que "Vu" reste un vrai signal
        de prise en compte par un responsable, pas un simple like."""
        from .matrix import envoyer_reaction_salon

        team = self.get_object()
        if not self._est_cadre(request, team):
            return Response({"error": "Réservé aux cadres (régulateur/chef d'équipe/institutionnel)."}, status=status.HTTP_403_FORBIDDEN)

        event_id = request.data.get('event_id')
        if not event_id:
            return Response({"error": "event_id requis."}, status=status.HTTP_400_BAD_REQUEST)

        # TYPE EXPLICITE (13/11/2026). Depuis que chaque équipe porte DEUX salons, un
        # `.first()` sans ordre défini pouvait rendre celui d'ENCADREMENT : un simple membre
        # se serait retrouvé dans le salon de commandement de son équipe, et y aurait écrit.
        # `SalonMatrixEquipe` n'a pas d'ordonnancement par défaut, le tirage était donc
        # réellement arbitraire.
        # Même salon que celui où le message a été lu : celui de la crise en cours, sinon celui
        # de tous les jours.
        from .salons_de_crise import salon_du_contexte
        salon = salon_du_contexte(request, team, creer=False)
        if salon is None or not salon.room_id:
            return Response({"error": "Le salon Matrix de cette équipe n'est pas encore provisionné."}, status=status.HTTP_409_CONFLICT)

        envoyer_reaction_salon(salon.room_id, event_id, request.user)
        return Response({"status": "ok"})

    @action(detail=True, methods=['post'], url_path='provisionner-canal-meshtastic')
    def provisionner_canal_meshtastic(self, request, pk=None):
        """Équivalent Meshtastic de provisionner_canal_meshcore : crée (ou régénère) LE canal
        Meshtastic privé de cette équipe (PSK partagée), et envoie ses informations (clé
        d'abord, nom ensuite — copier-coller plus facile) en DM à chaque membre équipé d'un
        nœud Meshtastic personnel actif.

        Différence importante avec MeshCore : le DM lui-même est envoyé chiffré par clé
        publique (PKI) dès qu'on connaît déjà celle du destinataire (voir ContactMeshtastic.
        public_key_hex, captée passivement via son NodeInfo — voir meshtastic-bridge/
        crypto.py) — bien plus fiable et confidentiel qu'un DM chiffré par la PSK d'un canal
        partagé, repli automatique si la clé publique n'est pas encore connue (voir
        MessageMeshtasticLogViewSet.a_envoyer). Le CANAL D'ÉQUIPE annoncé dans le message,
        lui, reste toujours une PSK partagée classique : Meshtastic n'a pas d'équivalent PKI
        pour une conversation de GROUPE (le PKI n'est que point-à-point), le destinataire doit
        donc toujours configurer ce canal lui-même sur son propre appareil, exactement comme
        pour MeshCore (voir docstring de CanalMeshtastic)."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez provisionner un canal Meshtastic que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        regenerer = bool(request.data.get('regenerer'))
        canal = getattr(team, 'canal_meshtastic', None)
        if regenerer and canal is not None and canal.cle_fournie:
            return Response({"error": "La clé de ce canal vient de votre structure : la plateforme ne la remplace pas. "
                                      "Saisissez la nouvelle clé dans « Personnaliser »."}, status=status.HTTP_400_BAD_REQUEST)
        canal_nouveau = canal is None
        if canal is None:
            canal = CanalMeshtastic.objects.create(
                equipe=team, institution=team.institution,
                nom=_nom_canal_meshtastic_equipe(team),
                psk_hex=secrets.token_hex(16),
                environment=get_active_environment(request),
            )
        elif regenerer:
            canal.psk_hex = secrets.token_hex(16)
            canal.save(update_fields=['psk_hex'])

        compagnon = _compagnon_pour_equipe(CompagnonMeshtastic, team)

        destinataires = []
        if compagnon is not None:
            noeuds = NoeudUtilisateurMeshtastic.objects.filter(utilisateur__in=team.members.all(), actif=True).select_related('utilisateur')
            for noeud in noeuds:
                MessageMeshtasticLog.objects.create(
                    compagnon=compagnon,
                    # None : laisse le pont choisir automatiquement PKI (si la clé publique du
                    # destinataire est déjà connue) ou le canal principal en repli — voir
                    # docstring ci-dessus et MessageMeshtasticLogViewSet.a_envoyer.
                    canal=None,
                    direction=DirectionMessageMesh.SORTANT,
                    contact_node_num=noeud.node_num,
                    contenu=message_cle_canal_meshtastic(canal),
                    statut=StatutMessageMesh.EN_ATTENTE,
                    expediteur=request.user,
                    equipe=team,
                    environment=get_active_environment(request),
                )
                destinataires.append(noeud.utilisateur_id)

        audit_log(
            request=request,
            action_code="CREATION" if canal_nouveau else "MODIFICATION",
            objet_type="CanalMeshtastic",
            objet_id=canal.id,
            commentaire=(
                f"Canal Meshtastic {'régénéré' if regenerer else 'provisionné'} pour l'équipe « {team.name} » "
                f"— clé envoyée à {len(destinataires)} membre(s) équipé(s)."
            ),
        )

        return Response({
            "canal_id": str(canal.id),
            "nom": canal.nom,
            "destinataires": len(destinataires),
            "compagnon_disponible": compagnon is not None,
        })

    @action(detail=True, methods=['post'], url_path='delier-point')
    def delier_point(self, request, pk=None):
        """Détache un point de l'équipe — ne touche jamais un point déjà repris par une autre
        équipe entre-temps."""
        team = self.get_object()
        if not _peut_operer_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez délier un point que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        point_id = request.data.get('point_id')
        try:
            point = PointOperationnel.objects.get(id=point_id)
        except (PointOperationnel.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Point introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if point.equipe_id != team.id:
            return Response({"error": "Ce point n'est pas rattaché à cette équipe."}, status=status.HTTP_400_BAD_REQUEST)

        point.equipe = None
        point.save(update_fields=['equipe'])

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Point délié : « {point.nom} »",
        )
        _notifier_membres_equipe(
            request, team, "Point détaché de votre équipe",
            f"Le point « {point.nom} » n'est plus rattaché à votre équipe.",
        )

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='rattacher-equipe')
    def rattacher_equipe(self, request, pk=None):
        """Rattache une autre équipe à celle-ci comme une ressource (ex: l'équipe d'une
        entreprise avec ses camions, rattachée à une équipe de secteur) — l'équipe qui accueille
        agit sur son propre endpoint, même patron qu'assigner_ressource/lier_point. Le
        rattachement n'affecte jamais l'autonomie opérationnelle de la sous-équipe (institution,
        mission, points, dossiers restent les siens propres) ; aucune contrainte d'institution
        commune : une équipe hors de toute institution mairie doit pouvoir rejoindre une équipe
        de secteur qui, elle, en a une."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez rattacher une équipe qu'aux équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        equipe_id = request.data.get('equipe_id')
        try:
            sous_equipe = Team.objects.get(id=equipe_id)
        except (Team.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.id == team.id:
            return Response({"error": "Une équipe ne peut pas se rattacher à elle-même."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.equipe_parente_id and sous_equipe.equipe_parente_id != team.id:
            return Response(
                {"error": "Cette équipe est déjà rattachée à une autre équipe : détachez-la d'abord."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Garde anti-cycle : si l'équipe à rattacher apparaît dans la lignée d'ancêtres de
        # `team`, l'attacher créerait une boucle (ex: A parente de B, on tente B parente de A).
        ancetre = team
        while ancetre is not None:
            if ancetre.id == sous_equipe.id:
                return Response(
                    {"error": "Impossible : cette équipe est déjà une équipe parente dans cette hiérarchie (créerait une boucle)."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            ancetre = ancetre.equipe_parente

        if not peut_gerer_equipe(request, team) or (
                est_hierarchique(request, sous_equipe) and not peut_gerer_equipe(request, sous_equipe)):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        sous_equipe.equipe_parente = team
        sous_equipe.save(update_fields=['equipe_parente'])

        for cible, commentaire in (
            (team, f"Équipe rattachée : « {sous_equipe.name} »"),
            (sous_equipe, f"Rattachée à l'équipe : « {team.name} »"),
        ):
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team",
                objet_id=cible.id, commentaire=commentaire,
            )

        # `team` vient de self.get_object(), dont le queryset précharge sous_equipes — le cache
        # de prefetch ne voit pas l'ajout qu'on vient de faire, d'où une relecture fraîche
        # avant de sérialiser la réponse.
        team = Team.objects.prefetch_related('sous_equipes').get(id=team.id)
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'], url_path='detacher-equipe')
    def detacher_equipe(self, request, pk=None):
        """Détache une sous-équipe — ne touche jamais une équipe déjà repartie sous une autre
        équipe entre-temps."""
        team = self.get_object()
        if not _appartient_a_equipe(request, team):
            return Response(
                {"error": "Vous ne pouvez détacher une équipe que pour les équipes de votre institution (ou de l'institution déléguée)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not peut_gerer_equipe(request, team):
            return Response({"error": MESSAGE_REFUS}, status=status.HTTP_403_FORBIDDEN)

        equipe_id = request.data.get('equipe_id')
        try:
            sous_equipe = Team.objects.get(id=equipe_id)
        except (Team.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Équipe introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if sous_equipe.equipe_parente_id != team.id:
            return Response({"error": "Cette équipe n'est pas rattachée à cette équipe."}, status=status.HTTP_400_BAD_REQUEST)

        sous_equipe.equipe_parente = None
        sous_equipe.save(update_fields=['equipe_parente'])

        for cible, commentaire in (
            (team, f"Équipe détachée : « {sous_equipe.name} »"),
            (sous_equipe, f"Détachée de l'équipe : « {team.name} »"),
        ):
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team",
                objet_id=cible.id, commentaire=commentaire,
            )

        team = Team.objects.prefetch_related('sous_equipes').get(id=team.id)
        return Response(TeamSerializer(team, context=self.get_serializer_context()).data)

class MissionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    queryset = (Mission.objects.select_related('crise', 'institution', 'salon_matrix')
                .prefetch_related('equipes', 'dossiers', 'activations_point_eau').all())
    serializer_class = MissionSerializer

    def get_permissions(self):
        # Écriture réservée aux institutionnels, comme avant. Lecture ouverte à tout
        # authentifié (voir get_queryset) : un bénévole doit pouvoir consulter les missions
        # de sa propre équipe depuis sa "vue équipe", pas seulement un acteur institutionnel.
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'ouvrir_dossier'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/missions/<id>/rapport/ -- le rapport de la mission en PDF : objectif, équipes,
        dossiers traités, et en annexe le rapport de chaque dossier et leurs photos. Réservé aux
        acteurs institutionnels qui voient la mission (get_queryset) et au chef (ou régulateur)
        d'une équipe de la mission (décision de Sylvain du 17/11/2026) : les dossiers en annexe
        portent des constats que tout membre d'équipe n'a pas à emporter."""
        from . import rapports_pdf

        mission = self.get_object()
        if get_effective_role(request) not in INSTITUTIONAL_TYPES and not mission.equipes.filter(
                Q(leader=request.user) | Q(regulateur=request.user)).exists():
            raise PermissionDenied("Le rapport de mission est réservé à la collectivité et au chef de l'équipe.")
        self._exiger_lecture(mission)
        resume = rapports_pdf.mission_resume(mission, _nommer_pour(request))
        pdf = rapports_pdf.generer("mission", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "mission", mission.id, pdf, crise=mission.crise)
        audit_log(request=request, action_code="EXPORT", objet_type="Mission", objet_id=mission.id,
                  commentaire=f"Rapport de la mission « {mission.titre} » édité ({len(resume['dossiers'])} dossier(s) en annexe)")
        return _reponse_pdf(pdf, "rapport-mission")

    def get_queryset(self):
        qs = super().get_queryset()
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            # Le chef et le régulateur ne sont pas toujours inscrits parmi les membres.
            from .requetes import sans_doublons
            return sans_doublons(qs, Q(equipes__members=self.request.user) | Q(equipes__leader=self.request.user)
                                 | Q(equipes__regulateur=self.request.user))
        # AVANT le 16/11/2026, tout acteur institutionnel listait TOUTES les missions de la
        # plateforme : une mairie voyait celles des équipes de n'importe quelle institution,
        # partout en France (signalé par Sylvain : « je vois des institutions qui ne sont pas
        # les miennes, pas mon secteur »). La liste est désormais réduite à ce qui concerne
        # l'appelant ; l'accès à UNE mission par son identifiant reste ouvert, comme pour une
        # équipe -- une mission se partage par son adresse.
        if self.action != 'list' or admin_sans_filtre(self.request, self):
            return qs
        visibles = institutions_visibles(self.request)
        # Trois façons d'être concerné : c'est une de mes équipes (ou une équipe qu'on m'a
        # déléguée) ; la mission porte sur une crise de mon territoire, quelle que soit
        # l'institution qui y a envoyé l'équipe ; ou la mission n'a encore ni équipe ni crise
        # (elle vient d'être créée) -- sans ce dernier cas, elle disparaîtrait de la liste de
        # celui qui vient de l'écrire.
        crises_du_territoire = filter_queryset_to_viewer_zone(
            self.request, Crisis.objects.all(), resolver=_crisis_zone_resolver)
        from .requetes import sans_doublons
        return sans_doublons(
            qs,
            Q(institution_id__in=visibles)
            | Q(equipes__institution_id__in=visibles)
            | Q(equipes__institution_delegataire_id__in=visibles)
            | Q(crise__in=crises_du_territoire.values('pk'))
            # Missions d'avant le 16/11/2026, sans institution, sans équipe et sans crise :
            # rien ne dit à qui elles sont, on ne les fait pas disparaître.
            | Q(institution__isnull=True, equipes__isnull=True, crise__isnull=True)
        )

    def _synchroniser_equipes(self, mission):
        """Même correctif que TeamViewSet.definir_mission/assigner_crise/lier_point (doublon
        structurel relevé en audit) — mais manquait ici, sur le chemin de création/édition
        générique de la page Missions, qui contourne entièrement ces actions. Sans ça, une
        mission créée ou éditée directement ici pouvait avoir une crise et des équipes sans
        que Team.assigned_crises ne le reflète jamais."""
        if not mission.crise_id:
            return
        for team in mission.equipes.all():
            _rattacher_equipe_a_crise(team, mission.crise, exiger=False)
            _assurer_implication_impliquee(self.request, team.institution_id, mission.crise)

    def _institution_qui_commande(self, proposee=None):
        """L'institution au nom de laquelle la mission est créée : celle que le client propose
        s'il y a droit, sinon celle dont l'appelant adopte le point de vue. None si rien ne la
        désigne (administrateur sans institution regardant toute la plateforme) : la mission
        est alors créée sans, comme avant."""
        if proposee is not None and _appartient_a_institution(self.request, proposee):
            return proposee
        return institution_regardee(self.request)

    def _exiger_lecture(self, mission):
        """La fiche et le rapport d'une mission ne s'ouvrent plus sur son seul identifiant
        (22/12/2026) : le rapport emporte les constats et les photos de chaque dossier."""
        from . import role_crise
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            return   # déjà réduit à ses équipes par get_queryset
        if not role_crise.peut_lire_mission(self.request, mission):
            raise PermissionDenied("Cette mission relève d'une autre structure.")

    def retrieve(self, request, *args, **kwargs):
        mission = self.get_object()
        self._exiger_lecture(mission)
        return Response(self.get_serializer(mission).data)

    def _exiger_droit(self, mission):
        """Sa structure, l'une de ses équipes, ou la crise qu'elle pilote (22/12/2026 : tout compte
        institutionnel modifiait et supprimait la mission d'une autre)."""
        from . import role_crise
        if not role_crise.peut_modifier_mission(self.request, mission):
            raise PermissionDenied("Cette mission relève d'une autre structure.")

    @staticmethod
    def _verifier_equipes(crise, equipes):
        for equipe in equipes or []:
            _exiger_equipe_admise(equipe, crise)

    def perform_destroy(self, instance):
        self._exiger_droit(instance)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Mission", objet_id=instance.id,
                  crise=instance.crise, commentaire=f"Suppression mission : {instance.titre}")
        instance.delete()

    def perform_create(self, serializer):
        self._verifier_equipes(serializer.validated_data.get('crise'), serializer.validated_data.get('equipes'))
        mission = serializer.save(
            environment=get_active_environment(self.request),
            institution=self._institution_qui_commande(serializer.validated_data.get('institution')),
        )
        self._synchroniser_equipes(mission)

    @action(detail=True, methods=['post'], url_path='ouvrir-dossier')
    def ouvrir_dossier(self, request, pk=None):
        """Ouvre un dossier GÉNÉRIQUE pour une mission d'intérêt général.

        Une garde du feu, une ronde, la surveillance d'un site : personne n'a appelé à l'aide,
        c'est l'institution qui demande. Il faut pourtant un dossier, parce que c'est lui qui
        porte le chat, les photos et la traçabilité de l'intervention. À la demande, et autant
        qu'il en faut -- un par jour de garde, par exemple (décision du 16/11/2026).

        Corps : `description` (obligatoire), `titre` (à défaut, l'intitulé de la mission),
        `equipe_id` (une des équipes de la mission ; inutile si elle n'en a qu'une),
        `crise_id` (seulement si la mission n'est pas rattachée à une crise), `priorite`.

        Limite connue : un dossier appartient toujours à une crise. Une mission d'intérêt
        général menée hors de toute crise doit en désigner une à l'ouverture du dossier."""
        mission = self.get_object()
        if not mission.interet_general:
            return Response(
                {"error": "Un dossier générique ne s'ouvre que pour une mission d'intérêt général. "
                          "Pour une demande d'aide, le dossier naît de la demande."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if mission.statut == Mission.Statut.TERMINEE:
            return Response({"error": "Cette mission est terminée."}, status=status.HTTP_400_BAD_REQUEST)

        equipes = list(mission.equipes.filter(actif=True))
        # Qui peut ouvrir : l'institution qui commande la mission, ou celle d'une de ses équipes.
        autorise = (mission.institution is not None and _appartient_a_institution(request, mission.institution)) \
            or any(_peut_operer_equipe(request, equipe) for equipe in equipes)
        if not autorise:
            return Response(
                {"error": "Seule l'institution qui commande cette mission, ou celle d'une de ses "
                          "équipes, peut y ouvrir un dossier."},
                status=status.HTTP_403_FORBIDDEN,
            )

        description = (request.data.get('description') or '').strip()
        if not description:
            return Response({"error": "Décrivez ce que couvre ce dossier."}, status=status.HTTP_400_BAD_REQUEST)
        titre = (request.data.get('titre') or '').strip() or mission.titre

        equipe = None
        equipe_id = request.data.get('equipe_id')
        if equipe_id:
            equipe = next((e for e in equipes if str(e.id) == str(equipe_id)), None)
            if equipe is None:
                return Response({"error": "Cette équipe n'est pas affectée à la mission."},
                                status=status.HTTP_400_BAD_REQUEST)
        elif len(equipes) == 1:
            equipe = equipes[0]

        crise = mission.crise
        if crise is None:
            try:
                crise = Crisis.objects.get(id=request.data.get('crise_id'))
            except (Crisis.DoesNotExist, ValueError, TypeError, ValidationError, DjangoValidationError):
                return Response(
                    {"error": "Cette mission n'est rattachée à aucune crise : indiquez celle à "
                              "laquelle rattacher le dossier.", "choix_requis": "crise"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        validate_crisis_open(crise, field_name="crise_id")

        priorite = request.data.get('priorite') or Dossier.Priorite.NORMALE
        if priorite not in Dossier.Priorite.values:
            return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)

        dossier = Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
            crise=crise, equipe=equipe, mission=mission,
            generique=True, institution_demandeuse=mission.institution,
            titre=titre, description=description, priorite=priorite,
            statut=Dossier.Statut.AFFECTE if equipe else Dossier.Statut.EN_ATTENTE_AFFECTATION,
            environment=get_active_environment(request),
        )
        populate_dossier_participants_and_notify(dossier, equipe=equipe)
        demandeuse = (mission.institution.nom_affichage or mission.institution.nom) if mission.institution else "l'institution"
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Création",
            commentaire=f"Dossier générique ouvert à la demande de {demandeuse}, pour la mission « {mission.titre} »",
            environment=dossier.environment,
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="Dossier", objet_id=dossier.id,
            crise=crise, commentaire=f"Ouverture d'un dossier générique (mission « {mission.titre} ») : {dossier}",
        )
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        instance, valeurs = serializer.instance, serializer.validated_data
        # « Je commence » / « Terminé » depuis le terrain : le membre d'une équipe de la mission
        # change son statut, et rien d'autre, même venu en renfort d'une autre structure (le
        # resserrement du 22/12/2026 le lui refusait).
        du_terrain = set(valeurs) <= {'statut'} and instance.equipes.filter(members=self.request.user).exists()
        if not du_terrain:
            self._exiger_droit(instance)
        if 'crise' in valeurs or 'equipes' in valeurs:
            deja = set(instance.equipes.values_list('pk', flat=True)) if valeurs.get('crise', instance.crise) == instance.crise else set()
            self._verifier_equipes(valeurs.get('crise', instance.crise),
                                   [e for e in valeurs.get('equipes', instance.equipes.all()) if e.pk not in deja])
        mission = serializer.save()
        self._synchroniser_equipes(mission)

def _apply_rayon_km(request, queryset):
    """Filtre `queryset` (Offer) par rayon en kilomètres autour de la commune de l'institution
    de l'appelant — élargissement plus fin que l'échelle commune/epci/departement/region,
    demandé spécifiquement pour les offres/bénévoles dans ReportingComponent (une ressource
    peut légitimement venir d'un peu plus loin que sa propre commune, sans pour autant élargir
    jusqu'au département entier). Retourne `None` (queryset laissé inchangé par l'appelant) si
    `rayon_km` est absent/invalide, ou si la commune de l'institution n'est pas résolvable."""
    rayon_param = request.query_params.get('rayon_km')
    if not rayon_param:
        return None
    try:
        rayon_km = float(rayon_param)
    except (TypeError, ValueError):
        return None
    institution = getattr(request.user, 'institution', None) if request.user.is_authenticated else None
    if institution is None or not institution.commune_code:
        return None
    centre = commune_center_from_code(institution.commune_code)
    if centre.get('latitude') is None or centre.get('longitude') is None:
        return None
    point = Point(centre['longitude'], centre['latitude'], srid=4326)
    return queryset.annotate(distance_ma_zone=Distance('location', point)).filter(distance_ma_zone__lte=D(km=rayon_km))


class OfferViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    # OfferSerializer déréférence author/crisis/mission/materiel_catalogue/offer_type/engagement
    # (FK ou OneToOne inverse) et competences (M2M) pour chaque offre — sans select_related/
    # prefetch_related, ça vaut ~5 requêtes SQL par offre (1313 requêtes mesurées pour 262
    # offres DEMO). Purement une optimisation de requête, aucun changement de comportement.
    queryset = Offer.objects.select_related(
        'author', 'crisis', 'mission', 'materiel_catalogue', 'offer_type', 'engagement',
    ).prefetch_related('competences')
    serializer_class = OfferSerializer
    permission_classes = [AllowAny]
    filterset_class = OfferSearchFilter
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    ordering_fields = ['created_at', 'status', 'commune_code', 'distance_from_crisis']  # titre chiffré : pas de tri SQL
    ordering = ['-created_at']
    pagination_class = OptionalPageNumberPagination

    def get_permissions(self):
        # Voir le commentaire équivalent sur RequestViewSet.get_permissions : même correctif
        # (update/partial_update/destroy n'avaient aucune restriction avant ce changement).
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOwnerOrInstitutional()]
        if self.action in ('assign_dossier', 'bulk_create_team', 'transformer', 'reactiver', 'vue_mairie', 'vue_secteur', 'valider_accueil_intervenants'):
            return [IsInstitutionalActor()]
        if self.action == 'affecter_stock':
            # Pas IsInstitutionalActor : un bénévole simple membre de l'équipe du point (voir
            # _peut_gerer_stock_point) peut légitimement gérer son stock, comme pour
            # MaterielPointViewSet — la vérification fine se fait dans l'action elle-même.
            return [permissions.IsAuthenticated()]
        if self.action in ('messages', 'retours_externes'):
            return [IsInstitutionalActor()]
        return [AllowAny()]

    def get_queryset(self):
        qs = annotate_distance_from_crisis(
            super().get_queryset().select_related('crisis', 'author')
        )
        # Cloisonnement des offres INTERNES (voir core/visibilite_offres.py). Appliqué AVANT
        # tout aiguillage par action, `reactiver` compris : cette vue est en `AllowAny` et sert
        # la carte publique, donc une offre interne qui s'échapperait ici serait lisible par
        # un visiteur anonyme. Sans effet sur les offres citoyennes, toutes PUBLIQUE.
        qs = offres_visibles(self.request, qs)
        if self.action == 'reactiver':
            return qs
        qs = _filter_actif(self.request, qs)
        if self.action == 'list':
            # Opt-in (?scope=zone) : voir _widen_zone_for_reporting — n'affecte que
            # ReportingComponent, pas les autres consommateurs de cette même liste.
            # ?rayon_km= prend le pas sur ?echelle= quand les deux sont fournis (plus fin).
            rayon_qs = _apply_rayon_km(self.request, qs)
            qs = rayon_qs if rayon_qs is not None else _widen_zone_for_reporting(self.request, qs)
        return qs

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reactiver(self, request, pk=None):
        """Réactive une offre désactivée (voir perform_destroy)."""
        offre = self.get_object()
        if not institution_agit_sur(request, offre):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        offre.actif = True
        offre.save(update_fields=['actif'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="Offer",
            objet_id=offre.id,
            crise=offre.crisis,
            commentaire=f"Réactivation offre : {offre.title}",
        )
        return Response(OfferSerializer(offre, context={'request': request}).data)

    @action(detail=True, methods=["post"], url_path='valider-accueil-intervenants')
    def valider_accueil_intervenants(self, request, pk=None):
        """Un acteur institutionnel confirme qu'une offre d'hébergement cochée "accueille des
        intervenants" est réellement exploitable ("Logement intervenants", 24/09) -- tant que
        cette validation n'a pas eu lieu, l'offre reste listée en attente, jamais proposée
        comme logement disponible (on envoie quelqu'un chez un inconnu jamais vérifié sinon).
        Idempotent : revalider une offre déjà validée se contente de mettre à jour qui/quand."""
        offre = self.get_object()
        if not institution_agit_sur(request, offre):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        if not offre.accueil_intervenants:
            return Response(
                {"error": "Cette offre ne propose pas d'accueillir des intervenants."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        offre.accueil_intervenants_valide_par = request.user
        offre.accueil_intervenants_valide_le = timezone.now()
        offre.save(update_fields=['accueil_intervenants_valide_par', 'accueil_intervenants_valide_le'])
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Offer",
            objet_id=offre.id,
            commentaire=f"Offre de logement intervenants validée : {offre.title}",
        )
        return Response(OfferSerializer(offre, context={'request': request}).data)

    @action(detail=True, methods=["get", "post"])
    def messages(self, request, pk=None):
        """Fil de discussion avec le propriétaire de cette offre — voir OfferMessage. GET liste
        (tout acteur institutionnel), POST envoie un message côté équipe : génère
        reponse_token si besoin et notifie le propriétaire par email avec le lien public de
        réponse/édition (voir OfferReponsePublicView)."""
        offre = self.get_object()
        if not institution_agit_sur(request, offre):
            raise PermissionDenied("Cette offre ne relève ni de votre zone ni d'une crise où vous intervenez.")
        if request.method == "GET":
            # Marque tout le fil comme lu par l'institution -- alimente la file "Retours
            # externes" de la page Cellule de crise (voir OfferMessage.lu_par_institution).
            offre.messages.filter(lu_par_institution=False).update(lu_par_institution=True)
            return Response(OfferMessageSerializer(offre.messages.all(), many=True, context={'request': request}).data)

        contenu = (request.data.get('contenu') or '').strip()
        if not contenu:
            return Response({"error": "Le message ne peut pas être vide."}, status=status.HTTP_400_BAD_REQUEST)

        if not offre.reponse_token:
            offre.reponse_token = secrets.token_urlsafe(32)
            offre.save(update_fields=['reponse_token'])

        message = OfferMessage.objects.create(
            offer=offre, auteur_equipe=request.user, contenu=contenu, environment=offre.environment,
            lu_par_institution=True,
        )

        reponse_url = f"{settings.SERVER_URL.rstrip('/')}/repondre-offre/{offre.reponse_token}/"
        try:
            # Institution de l'auteur du message (request.user, voir auteur_equipe ci-dessus) --
            # c'est elle qui parle ici, jamais spéculatif.
            send_branded_mail_env_aware(
                request, getattr(request.user, 'institution', None),
                subject=f"Nouveau message à propos de votre offre « {offre.title} »",
                message=(
                    f"Bonjour {offre.first_name_offer},\n\n"
                    "Vous avez reçu un nouveau message à propos de votre offre :\n\n"
                    f"« {contenu} »\n\n"
                    f"Vous pouvez y répondre ou modifier votre offre ici :\n{reponse_url}\n\n"
                    "{signature}"
                ),
                recipient_list=[offre.email_offer],
                fail_silently=True,
            )
        except Exception as e:
            print(f"Erreur envoi email message offre : {e}")

        return Response(OfferMessageSerializer(message, context={'request': request}).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"], url_path="retours-externes")
    def retours_externes(self, request):
        """Offres ayant au moins un message non lu par l'institution (voir
        OfferMessage.lu_par_institution) -- alimente l'onglet "Retours externes" du panneau
        Ressource de la page Cellule de crise. `?crisis=` filtre sur une crise précise."""
        qs = self.get_queryset().filter(messages__lu_par_institution=False).distinct()
        crisis_id = request.query_params.get('crisis')
        if crisis_id:
            qs = qs.filter(crisis_id=crisis_id)
        return Response(OfferSerializer(qs, context={'request': request}, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor],
            pagination_class=OptionalPageNumberPagination)
    def vue_mairie(self, request):
        """Offres de la commune de l'institution de l'utilisateur appelant. Filtre sur
        Offer.commune_code (résolu une seule fois à la création, voir perform_create) — plus
        de reverse-géocodage par offre à chaque appel (l'ancienne version rappelait l'API
        externe pour CHAQUE offre de la queryset à CHAQUE requête, non borné par le volume)."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code

        offres = self.get_queryset().filter(commune_code=commune_code).order_by("-created_at")
        page = self.paginate_queryset(offres)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(offres, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor],
            pagination_class=OptionalPageNumberPagination)
    def vue_secteur(self, request):
        """Offres du secteur de l'institution de l'utilisateur appelant, à l'échelle adaptée à
        son type : commune (mairie), EPCI (communauté de communes), département (SDIS,
        gendarmerie, préfecture...), région (conseil régional), ou national (aucun filtre
        géographique) — voir _institution_secteur_or_400. Un `secteur_override` posé sur
        l'institution (usage test) prend le pas sur le niveau déduit du type. Toujours soit
        aucun filtre (national), soit un simple filtre sur colonne indexée déjà dénormalisée
        (commune_code/epci_code/departement_code/region_code), jamais de jointure géographique
        en lecture. Pagination recommandée (`?page=1&page_size=`) : un secteur large peut
        compter plusieurs milliers de fiches — typiquement l'annuaire de bénévoles (type
        Bénévolat), voir `?type=`/`?exclude_type=` ci-dessous pour le séparer des offres de
        crise plutôt que de tout charger d'un bloc (voir VueMairieComponent).

        `?echelle=national` force le niveau national quel que soit le secteur propre de
        l'appelant — "Voir toute la France (partiel)" côté frontend : donne à N'IMPORTE QUEL
        acteur institutionnel (même une simple mairie) une vue d'ensemble nationale, toujours
        servie par OfferNationalPartialSerializer (jamais les coordonnées/contact d'une
        institution tierce), jamais le serializer complet même quand le niveau national est
        celui, propre, de l'appelant."""
        secteur = _institution_secteur_or_400(request)
        if isinstance(secteur, Response):
            return secteur
        niveau, code = secteur
        if request.query_params.get('echelle') == 'national':
            niveau = 'national'

        if niveau == "national":
            offres = self.get_queryset().order_by("-created_at")
        else:
            offres = self.get_queryset().filter(**{SECTEUR_CHAMP_PAR_NIVEAU[niveau]: code}).order_by("-created_at")

        type_filter = request.query_params.get('type')
        if type_filter:
            offres = offres.filter(offer_type__type=type_filter)
        exclude_type = request.query_params.get('exclude_type')
        if exclude_type:
            offres = offres.exclude(offer_type__type=exclude_type)

        serializer_class = OfferNationalPartialSerializer if niveau == "national" else self.get_serializer_class()
        page = self.paginate_queryset(offres)
        if page is not None:
            return self.get_paginated_response(serializer_class(page, many=True, context=self.get_serializer_context()).data)
        return Response(serializer_class(offres, many=True, context=self.get_serializer_context()).data)

    def perform_destroy(self, instance):
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="Offer",
            objet_id=instance.id,
            crise=instance.crisis,
            commentaire=f"Désactivation offre : {instance.title}",
        )

    @action(detail=True, methods=['post'])
    def transformer(self, request, pk=None):
        """Recrée cette offre sous forme de demande ou de signalement — réservé aux offres pas
        encore affectées à une équipe (voir _transformer_soumission)."""
        offre = self.get_object()
        if not institution_agit_sur(request, offre):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        cible = request.data.get('cible')
        if cible not in ('REQUEST', 'INFORMATION'):
            return Response({'error': "cible doit être 'REQUEST' ou 'INFORMATION'."}, status=status.HTTP_400_BAD_REQUEST)
        if _transform_deja_affecte('OFFER', offre):
            return Response(
                {'error': "Cette offre est déjà affectée à une équipe : impossible de la transformer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not offre.location:
            return Response(
                {'error': "Cette offre n'a pas de localisation : impossible de la transformer en demande/signalement, qui en exigent une."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        nouvel_objet = _transformer_soumission(offre, 'OFFER', cible, request)
        serializer_class = RequestSerializer if cible == 'REQUEST' else InformationSerializer
        return Response(serializer_class(nouvel_objet, context={'request': request}).data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        # Générer un token de suppression unique
        deletion_token = secrets.token_urlsafe(32)
        # Distinct de deletion_token (voir Offer.reponse_token) : permet au propriétaire de
        # répondre à un message et d'éditer son offre via un lien reçu par email, sans lui
        # donner accès à la suppression.
        reponse_token = secrets.token_urlsafe(32)

        # Si user authentifié, il est autheur
        environment = get_active_environment(self.request)
        if self.request.user.is_authenticated:
            offre = serializer.save(author=self.request.user, deletion_token=deletion_token, reponse_token=reponse_token, environment=environment)
        else:
            # Sinon il est none
            offre = serializer.save(author=None, deletion_token=deletion_token, reponse_token=reponse_token, environment=environment)

        # Saisie par le standard pour quelqu'un qui téléphone : la trace de l'appel y renvoie.
        from .standard_crise import rattacher_saisie
        rattacher_saisie(self.request, offre)

        # Résout commune_code/epci_code/departement_code/region_code une seule fois ici plutôt
        # qu'à chaque consultation (voir vue_secteur, et le commentaire sur Offer.commune_code) :
        # le seul appel externe payé sur cette donnée est celui-ci, à la création.
        if offre.location:
            commune_code = commune_code_from_point(offre.location)
            if commune_code:
                secteur = commune_secteur_codes(commune_code)
                offre.commune_code = commune_code
                offre.epci_code = secteur["epci_code"]
                offre.departement_code = secteur["departement_code"]
                offre.region_code = secteur["region_code"]
                offre.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Offer",
            objet_id=offre.id,
            commentaire=f"Création offre : {offre.title}",
        )

        # Construire les URLs de modification/désactivation (automatique selon l'environnement)
        # -- reponse_url pointe vers la MÊME page que le lien envoyé plus tard sur réponse
        # d'équipe (voir _notify_equipes_hebergement), désormais aussi incluse dès ce premier
        # mail pour que l'auteur puisse éditer son offre sans attendre une réponse.
        reponse_url = f"{settings.SERVER_URL.rstrip('/')}/repondre-offre/{reponse_token}/"
        deletion_url = f"{settings.SERVER_URL.rstrip('/')}/api/delete-offer/{deletion_token}/"

        # Récapitulatif des éléments saisis -- seulement les champs effectivement renseignés
        # (voir OfferPublicEditSerializer pour la liste des champs modifiables côté hébergement).
        recap_lignes = [f"- Titre : {offre.title}"]
        if offre.offer_type_id:
            recap_lignes.append(f"- Catégorie : {offre.offer_type.type}")
        if offre.description:
            recap_lignes.append(f"- Description : {offre.description}")
        champs_divers = [
            ("Type de logement", offre.type_logement),
            ("Loyer", offre.type_loyer),
            ("Nombre de pièces", offre.nombre_pieces),
            ("Nombre de chambres", offre.nombre_chambres),
            ("Capacité adultes", offre.capacite_adultes),
            ("Capacité enfants", offre.capacite_enfants),
            ("Type de transport", offre.transport_type),
            ("Immatriculation", offre.immatriculation),
            ("Type de matériel", offre.materiel_type),
            ("Contenu de la cuve", offre.cuve_contenu),
            ("Type de soutien", offre.soutien_type),
        ]
        for libelle, valeur in champs_divers:
            if valeur:
                recap_lignes.append(f"- {libelle} : {valeur}")
        if offre.diplome_secourisme:
            recap_lignes.append("- Diplôme de secourisme : oui")
        if offre.ancien_sapeur_pompier:
            recap_lignes.append("- Ancien sapeur-pompier : oui")
        recap = "\n".join(recap_lignes)

        try:
            print(f"Tentative d'envoi de mail à {offre.email_offer}...")

            # Même raisonnement que RequestViewSet.perform_create : pas encore d'équipe/
            # institution affectée, branding par domaine d'ORIGINE du dépôt.
            origine = resolve_institution_branding(self.request)
            send_branded_mail_env_aware(
                self.request, origine,
                subject=f"Confirmation : Votre offre '{offre.title}' a bien été enregistrée",
                message=(
                    f"Bonjour {offre.first_name_offer},\n\n"
                    f"Nous vous remercions pour votre offre d'aide : {offre.title}.\n"
                    "Elle est maintenant visible et disponible pour les personnes dans le besoin.\n\n"
                    f"Récapitulatif de votre offre :\n{recap}\n\n"
                    f"Pour modifier votre offre (compléter une information, changer une "
                    f"disponibilité…) :\n{reponse_url}\n\n"
                    f"Pour la désactiver (elle ne sera plus visible) :\n{deletion_url}\n\n"
                    "{signature}"
                ),
                recipient_list=[offre.email_offer],
                fail_silently=False,
            )
            print("Succès : Email de confirmation envoyé.")

        except Exception as e:
            print(f"Erreur critique : L'envoi de l'email a échoué. Détails : {e}")

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def assign_dossier(self, request, pk=None):
        """Affecte l'auteur de l'offre à un dossier (participant OFFRANT). L'offre doit avoir un
        auteur identifié (compte utilisateur) : une offre anonyme ne peut pas être rattachée."""
        offer = self.get_object()
        if not offer.author:
            return Response(
                {"error": "Cette offre n'a pas d'auteur identifié : impossible de l'affecter à un dossier."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        dossier = drf_get_object_or_404(Dossier, pk=request.data.get("dossier"), environment=get_active_environment(request))
        # Rattacher quelqu'un à un dossier lui en ouvre tout le contenu : qui le régule seulement
        # (22/12/2026 : on y rattachait sa propre offre).
        _exiger_regulation(request, dossier)
        participant, created = DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=offer.author, role=DossierParticipant.Role.OFFRANT,
            defaults={"environment": dossier.environment},
        )
        if created:
            DossierHistorique.objects.create(
                dossier=dossier, auteur=offer.author,
                evenement=f"Offrant ajouté au dossier (offre : {offer.title})",
                environment=dossier.environment,
            )
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="DossierParticipant",
                objet_id=participant.id,
                commentaire=f"{offer.author.email} affecté au dossier {dossier.numero} en tant qu'offrant",
            )
            try:
                send_branded_mail_env_aware(
                    request, dossier.equipe.institution if dossier.equipe else None,
                    subject=f"Votre offre « {offer.title} » a été affectée à un dossier",
                    message=(
                        f"Bonjour {offer.first_name_offer},\n\n"
                        f"Votre offre d'aide « {offer.title} » a été rattachée au dossier "
                        f"{dossier.numero}, dont l'équipe {dossier.equipe.name if dossier.equipe else 'en charge'} "
                        "s'occupe activement.\n\n"
                        "Merci pour votre aide,\n"
                        "{signature}"
                    ),
                    recipient_list=[offer.email_offer],
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email affectation offre à un dossier : {e}")

        return Response({"id": str(participant.id), "dossier": str(dossier.id), "created": created})

    @action(detail=False, methods=["post"], permission_classes=[IsInstitutionalActor])
    def bulk_create_team(self, request):
        """Crée une équipe à partir d'une sélection d'offres : les membres sont les auteurs
        distincts des offres sélectionnées (offres anonymes ignorées, même logique que
        l'affectation d'équipe individuelle existante côté frontend), l'équipe est reliée aux
        offres sélectionnées et un régulateur optionnel lui est assigné directement."""
        offer_ids = request.data.get("offer_ids") or []
        if not offer_ids:
            return Response({"error": "Aucune offre sélectionnée."}, status=status.HTTP_400_BAD_REQUEST)

        offres = list(Offer.objects.filter(pk__in=offer_ids))
        if len(offres) != len(set(offer_ids)):
            return Response({"error": "Une ou plusieurs offres sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)

        team_name = (request.data.get("team_name") or "").strip()
        if not team_name:
            return Response({"error": "Le nom de l'équipe est obligatoire."}, status=status.HTTP_400_BAD_REQUEST)

        regulateur_id = request.data.get("regulateur")
        regulateur = get_object_or_404(User, pk=regulateur_id) if regulateur_id else None

        # Sans institution, son créateur ne la retrouvait pas et toute structure la modifiait.
        team = Team.objects.create(
            name=team_name, regulateur=regulateur,
            institution=getattr(request.user, 'institution', None),
            environment=get_active_environment(request),
        )
        team.assigned_offers.set(offres)
        # Retenues dans cette équipe : ne doivent plus apparaître disponibles ailleurs — même
        # règle que assigner_ressource.
        Offer.objects.filter(pk__in=[o.pk for o in offres]).update(status=Status.UNAVAILABLE)
        # Mission facultative, saisie dès la création (demande utilisateur du 20/10/2026) : les
        # offres sélectionnées y sont rattachées (voir _definir_mission).
        mission_titre = (request.data.get("mission_titre") or "").strip()
        if mission_titre:
            _definir_mission(request, team, mission_titre)
        # Même garde que assigner_ressource : n'ajoute pas comme membre un offreur dont la
        # présence physique est explicitement exclue, et résout via resolve_or_invite_benevole
        # (pas juste offer.author_id, toujours None pour une offre anonyme du formulaire
        # public — le cas courant) pour que les bénévoles sans compte soient bien ajoutés.
        members = set()
        for o in offres:
            if o.presence_physique is False:
                continue
            benevole, _created = resolve_or_invite_benevole(o, request)
            if benevole:
                members.add(benevole)
        if members:
            team.members.set(members)

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Team",
            objet_id=team.id,
            commentaire=f"Équipe {team.name} créée depuis {len(offres)} offre(s) sélectionnée(s)",
        )

        for offre in offres:
            equipe_paragraph = ""
            if offre.author_id:
                equipe_paragraph = (
                    "\nVous pouvez consulter à tout moment la zone, les membres, les missions "
                    f"et les dossiers de votre équipe ici :\n{_vue_equipe_link(request, team, offre.author, offre.email_offer)}\n"
                )
            try:
                # team.institution n'est pas toujours posé par ce bulk_create (voir
                # Team.institution.__doc__, "auto-complété depuis request.user.institution
                # sinon" -- fait au niveau vue/serializer ailleurs, pas ici) : on utilise
                # directement l'institution de l'acteur qui crée l'équipe, non spéculatif.
                send_branded_mail_env_aware(
                    request, getattr(request.user, 'institution', None),
                    subject=f"Votre offre « {offre.title} » a été affectée à l'équipe {team.name}",
                    message=(
                        f"Bonjour {offre.first_name_offer},\n\n"
                        f"Votre offre d'aide « {offre.title} » a été affectée à l'équipe {team.name}, "
                        f"qui va s'en charger.\n{equipe_paragraph}\n"
                        "Merci pour votre aide,\n"
                        "{signature}"
                    ),
                    recipient_list=[offre.email_offer],
                    fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email affectation offre à l'équipe : {e}")

        return Response(TeamSerializer(team, context={'request': request}).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="affecter-stock")
    def affecter_stock(self, request, pk=None):
        """Ajoute cette offre de matériel au stock d'un point (centre d'accueil ou de
        regroupement des moyens) : crée un apport individuel (ContributionMateriel) rattaché à
        l'offre, sur la ligne de stock (point, item) — créée si besoin. Ne modifie jamais le
        `niveau_stock` qualitatif de la ligne : c'est à l'équipe du point de l'ajuster
        ensuite en connaissance de cause (voir MaterielPointViewSet)."""
        offer = self.get_object()
        if offer.materiel_type is None:
            return Response({"error": "Cette offre n'est pas de type Matériel."}, status=status.HTTP_400_BAD_REQUEST)

        point_id = request.data.get("point_id")
        point = get_object_or_404(PointOperationnel, pk=point_id)
        if not _peut_gerer_stock_point(request, point):
            return Response(
                {"error": "Seul le responsable, un membre de l'équipe du point, ou un administrateur peut recevoir du matériel sur ce point."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            validate_crisis_open(point.crise, field_name="crise")
        except ValidationError as exc:
            return Response({"error": exc.detail}, status=status.HTTP_400_BAD_REQUEST)

        # Résout l'item catalogue : celui explicitement précisé pour un matériel "Autre", sinon
        # l'entrée du catalogue partagé correspondant au libellé du type fixe choisi (même
        # dédoublonnage insensible à la casse que TagLikeViewSetMixin, pour que "Cuve" du menu
        # rejoigne le même catalogue qu'une "Cuve" tapée en Autre).
        if offer.materiel_type == TypeMateriel.AUTRE and offer.materiel_catalogue:
            item = offer.materiel_catalogue
        else:
            libelle = offer.get_materiel_type_display()
            item = MaterielCatalogue.objects.filter(nom__iexact=libelle).first()
            if not item:
                item = MaterielCatalogue.objects.create(nom=libelle)

        materiel_point, _ = MaterielPoint.objects.get_or_create(
            point=point, item=item, defaults={"environment": get_active_environment(request)},
        )

        quantite = request.data.get("quantite") or offer.quantite or 1
        unite = request.data.get("unite") or offer.unite or "unité"
        fournisseur_nom = f"{offer.first_name_offer} {offer.last_name_offer}".strip()

        contribution = ContributionMateriel.objects.create(
            materiel_point=materiel_point,
            offre=offer,
            fournisseur_nom=fournisseur_nom,
            quantite=quantite,
            unite=unite,
            responsable=request.user,
            environment=get_active_environment(request),
        )
        _journaliser_l_apport(request, contribution)
        materiel_point.refresh_from_db()

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="MaterielPoint",
            objet_id=materiel_point.id,
            crise=point.crise,
            commentaire=f"Apport reçu : {item.nom} ({quantite} {unite}) fourni par {fournisseur_nom or 'anonyme'}",
        )

        return Response(MaterielPointSerializer(materiel_point, context={'request': request}).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        offer = self.get_object()
        if not offer.photo or not user_can_view_photo(
            request, offer, teams_field='assigned_teams'
        ):
            return Response(status=403)
        return FileResponse(open(offer.photo.path, "rb"))


class OfferPhotoViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Galerie de photos additionnelles d'une offre d'aide (voir OfferPhoto.__doc__) — même
    patron que RequestPhotoViewSet."""
    queryset = OfferPhoto.objects.all()
    serializer_class = OfferPhotoSerializer
    filterset_fields = ["offer"]

    def get_permissions(self):
        if self.action in ("create", "preview"):
            return [AllowAny()]
        return [permissions.IsAuthenticated()]

    def _exiger_droit(self, photo):
        """Sa propre offre, ou un compte institutionnel (22/12/2026 : tout compte
        connecté modifiait et supprimait les photos des autres)."""
        if photo.offer.author_id != self.request.user.id \
                and get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            raise PermissionDenied("Vous ne pouvez modifier que vos propres photos.")

    def perform_update(self, serializer):
        self._exiger_droit(serializer.instance)
        serializer.save(offer=serializer.instance.offer)

    def perform_destroy(self, instance):
        self._exiger_droit(instance)
        instance.delete()

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        photo = self.get_object()
        if not user_can_view_photo(request, photo.offer, teams_field='assigned_teams'):
            return Response(status=403)
        return FileResponse(open(photo.image.path, "rb"))


class DisponibiliteOffreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Créneaux de disponibilité (matin/midi/soir/nuit) déclarés avec une offre d'aide.

    **Le moteur de disponibilité du projet** : c'est ce que lit le planning de `/admin/teams`
    pour constituer une équipe, et ce que remplit le formulaire public « proposer mon aide ».
    Depuis le 11/11/2026, les bénévoles d'association y entrent aussi, par la ressource qui les
    représente (voir `fiches_benevoles.ressource_du_benevole`)."""
    queryset = DisponibiliteOffre.objects.all()
    serializer_class = DisponibiliteOffreSerializer

    def get_queryset(self):
        """Seuls les créneaux d'offres que l'appelant a le droit de voir.

        Ajouté le 11/11/2026, et nécessaire avant d'y faire entrer les bénévoles : la liste
        était en `AllowAny` sur `objects.all()`. Un visiteur anonyme pouvait donc énumérer les
        créneaux de **toutes** les offres, y compris ceux des ressources internes d'une
        association — c'est-à-dire reconstituer qui est mobilisable et quand, sans jamais voir
        une seule fiche.

        Filtré par sous-requête sur les offres visibles plutôt qu'en recopiant la règle ici :
        une seconde écriture de la même règle finirait par diverger de
        `core/visibilite_offres.py`. `offer_id` est indexé (clé étrangère), donc la
        sous-requête reste un index scan."""
        return super().get_queryset().filter(
            offer__in=offres_visibles(self.request, Offer.objects.all()),
        )
    # 'in' en plus de 'exact' : ?offer__in=<id1>,<id2>,... -- permet à un appelant qui a déjà
    # résolu un lot d'offres (ex: celles d'une crise) de ne récupérer QUE leurs créneaux, sans
    # jamais avoir à lister la table entière (27k+ lignes mesurées, croît avec Offer -- voir
    # cellule-crise.component.ts/teams.component.ts, qui faisaient ça avant ce correctif).
    filterset_fields = {"offer": ["exact", "in"]}

    def get_permissions(self):
        # list/retrieve/create restent AllowAny : la déclaration de créneaux fait partie du
        # formulaire public "proposer une aide" (Offer.permission_classes est aussi AllowAny en
        # création), y compris pour un bénévole anonyme. update/partial_update/destroy exigeaient
        # avant ce correctif AUCUNE permission du tout — voir IsOfferOwnerOrInstitutional.
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOfferOwnerOrInstitutional()]
        return [AllowAny()]


class InformationViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    queryset = Information.objects.select_related('author', 'crisis')
    serializer_class = InformationSerializer
    permission_classes = [AllowAny]
    filterset_class = InformationSearchFilter
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    ordering_fields = ['created_at', 'status', 'commune_code', 'distance_from_crisis']  # titre chiffré : pas de tri SQL
    ordering = ['-created_at']
    pagination_class = OptionalPageNumberPagination

    def get_permissions(self):
        # Voir le commentaire équivalent sur RequestViewSet.get_permissions : même correctif
        # (update/partial_update/destroy n'avaient aucune restriction avant ce changement —
        # reproduit en direct : une requête DELETE anonyme supprimait n'importe quel
        # signalement).
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOwnerOrInstitutional()]
        if self.action in ('vue_mairie', 'bulk_assign_team', 'transformer', 'reactiver'):
            return [IsInstitutionalActor()]
        return [AllowAny()]

    def get_queryset(self):
        qs = annotate_distance_from_crisis(
            super().get_queryset().select_related('crisis', 'author')
        )
        if self.action == 'reactiver':
            return qs
        qs = _filter_actif(self.request, qs)
        # get_effective_role (appelé par effective_role_or_none) suppose un utilisateur
        # authentifié (accès direct à request.user.type) — contrairement à Request/Offer, la
        # liste ici est AllowAny (voir get_permissions), donc bien atteignable anonymement :
        # sans ce garde, un visiteur anonyme provoque une 500 (AttributeError sur AnonymousUser).
        if self.action == 'list' and self.request.user.is_authenticated:
            role = effective_role_or_none(self.request)
            if role in INSTITUTIONAL_TYPES and not admin_sans_filtre(self.request, self):
                # Hors zone = exclusion totale (pas de résumé, contrairement à RequestViewSet.
                # vue_secteur) : un acteur institutionnel ne voit plus, sur la liste par
                # défaut, les signalements hors de sa zone de compétence — l'accès public
                # (anonyme/simple utilisateur) à l'existence d'un signalement (titre/type/
                # date, jamais la PII, déjà masquée par InformationSerializer._location_
                # visible) reste inchangé. widen_zone_from_request (plutôt que
                # viewer_zone_code) permet en plus un élargissement explicite via
                # ?echelle=epci|departement|region|national, utilisé par ReportingComponent.
                zone = widen_zone_from_request(self.request)
                qs = apply_zone(qs, zone, resolver=_information_zone_resolver) if zone else qs.none()
        return qs

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reactiver(self, request, pk=None):
        """Réactive un signalement désactivé (voir perform_destroy)."""
        signalement = self.get_object()
        if not institution_agit_sur(request, signalement):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        signalement.actif = True
        signalement.save(update_fields=['actif'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="Information",
            objet_id=signalement.id,
            crise=signalement.crisis,
            commentaire=f"Réactivation signalement : {signalement.title}",
        )
        return Response(InformationSerializer(signalement, context={'request': request}).data)

    def perform_destroy(self, instance):
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="Information",
            objet_id=instance.id,
            crise=instance.crisis,
            commentaire=f"Désactivation signalement : {instance.title}",
        )

    @action(detail=True, methods=['post'])
    def transformer(self, request, pk=None):
        """Recrée ce signalement sous forme de demande ou d'offre — réservé aux signalements
        pas encore affectés à une équipe/dossier (voir _transformer_soumission). La
        description, si le régulateur en saisit une ensuite côté demande/offre, n'existe pas
        sur Information : seul le titre est repris."""
        signalement = self.get_object()
        if not institution_agit_sur(request, signalement):
            raise PermissionDenied("Ce dépôt ne relève ni de votre zone ni d'une crise où vous intervenez.")
        cible = request.data.get('cible')
        if cible not in ('REQUEST', 'OFFER'):
            return Response({'error': "cible doit être 'REQUEST' ou 'OFFER'."}, status=status.HTTP_400_BAD_REQUEST)
        if _transform_deja_affecte('INFORMATION', signalement):
            return Response(
                {'error': "Ce signalement est déjà affecté à une équipe ou un dossier : impossible de le transformer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        nouvel_objet = _transformer_soumission(signalement, 'INFORMATION', cible, request)
        serializer_class = RequestSerializer if cible == 'REQUEST' else OfferSerializer
        return Response(serializer_class(nouvel_objet, context={'request': request}).data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        # Générer un token de suppression unique
        deletion_token = secrets.token_urlsafe(32)
        # Distinct de deletion_token (portées différentes : celui-ci ne permet que de modifier
        # le signalement, jamais de le désactiver) — même patron que Offer.reponse_token.
        edition_token = secrets.token_urlsafe(32)

        # Si l'utilisateur est authentifié, on l'assigne comme auteur
        environment = get_active_environment(self.request)
        if self.request.user.is_authenticated:
            info = serializer.save(
                author=self.request.user, deletion_token=deletion_token,
                edition_token=edition_token, environment=environment,
            )
        else:
            # Sinon on sauvegarde sans auteur (None)
            info = serializer.save(
                author=None, deletion_token=deletion_token,
                edition_token=edition_token, environment=environment,
            )
        
        # Saisie par le standard pour quelqu'un qui téléphone : la trace de l'appel y renvoie.
        from .standard_crise import rattacher_saisie
        rattacher_saisie(self.request, info)

        # Dossier de suivi auto-créé, avec affectation automatique d'équipe par compétence --
        # même logique que RequestViewSet.perform_create (voir sa docstring pour le détail du
        # statut jamais auto-confirmé), généralisée à Information le 26/09 (jusqu'ici aucun
        # dossier n'était créé à la soumission d'un signalement). Pas de participant DEMANDEUR
        # (cohérent avec _assign_information_to_team : un signalement n'a pas de "demandeur").
        try:
            if info.crisis:
                competence = resolve_competence_for_information(info)
                statut = Dossier.Statut.EN_ATTENTE_AFFECTATION
                equipe = None

                if competence:
                    regulateurs_disponibles = (
                        AffectationRoleOperationnel.objects.filter(
                            competence=competence, role__code="REGULATEUR", actif=True,
                            disponibilites__disponible=True, disponibilites__date_fin__isnull=True,
                        ).distinct()
                    )
                    if not regulateurs_disponibles.exists():
                        statut = Dossier.Statut.EN_ATTENTE_DISTRIBUTION
                    equipe = meilleure_equipe_pour_competence(info.crisis, competence, info)

                dossier = Dossier.objects.create(
                    numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
                    crise=info.crisis, competence=competence, besoin=resolve_besoin_for_information(info), equipe=equipe,
                    information=info, titre=info.title,
                    description=f"Signalement créé automatiquement : {info.title}",
                    statut=statut, environment=info.environment,
                )
                populate_dossier_participants_and_notify(dossier, equipe=equipe)
                if not competence:
                    DossierHistorique.objects.create(
                        dossier=dossier, evenement="Aucune compétence trouvée automatiquement",
                        commentaire="Le dossier nécessite une affectation manuelle.",
                        environment=dossier.environment,
                    )
                audit_log(
                    request=self.request, action_code="CREATION", objet_type="Dossier",
                    objet_id=dossier.id, crise=dossier.crise,
                    commentaire=f"Dossier {dossier.numero} créé automatiquement pour le signalement : {info.title}",
                )
        except Exception as e:
            print(f"Erreur création dossier automatique (signalement) : {e}")

        # Construire les URLs de modification/désactivation (automatique selon l'environnement)
        edit_url = f"{settings.SERVER_URL.rstrip('/')}/modifier-signalement/{edition_token}/"
        deletion_url = f"{settings.SERVER_URL.rstrip('/')}/api/delete-information/{deletion_token}/"

        try:
            print(f"Tentative d'envoi de mail à {info.email_information}...")

            # Même raisonnement que RequestViewSet/OfferViewSet.perform_create : pas encore
            # d'équipe/institution affectée, branding par domaine d'ORIGINE du dépôt.
            origine = resolve_institution_branding(self.request)
            send_branded_mail_env_aware(
                self.request, origine,
                subject=f"Confirmation : Votre information '{info.title}' a bien été partagée",
                message=(
                    f"Bonjour {info.first_name_information},\n\n"
                    f"Nous vous remercions pour le partage de cette information : {info.title}.\n"
                    "Elle est maintenant visible par la communauté.\n\n"
                    f"Récapitulatif de votre signalement :\n- {info.title}\n\n"
                    f"Pour modifier votre signalement :\n{edit_url}\n\n"
                    f"Pour le désactiver (il ne sera plus visible) :\n{deletion_url}\n\n"
                    "{signature}"
                ),
                recipient_list=[info.email_information],
                fail_silently=False,
            )
            print("Succès : Email de confirmation envoyé.")
            
        except Exception as e:
            print(f"Erreur critique : L'envoi de l'email a échoué. Détails : {e}")

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor],
            pagination_class=OptionalPageNumberPagination)
    def vue_mairie(self, request):
        """Signalements de la commune de l'institution de l'utilisateur appelant — même
        contrat que RequestViewSet.vue_mairie. Pagination opt-in (`?page=1&page_size=`) pour
        permettre à la Vue Ma Collectivité de plafonner le volume chargé, comme pour
        Offer/Request.vue_secteur."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        queryset = self.get_queryset().filter(commune_code=commune_code).order_by("-created_at")
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(queryset, many=True).data)

    @action(detail=False, methods=["post"], permission_classes=[IsInstitutionalActor])
    def bulk_assign_team(self, request):
        """Affecte une sélection de signalements ("divers" — ex: arbre sur la chaussée) à une
        équipe existante (ex: voirie), en une fois. Crée un Dossier par signalement (statut
        AFFECTE, "en attente de traitement"), comme pour les demandes — un signalement affecté
        doit pouvoir être suivi au même titre qu'une demande, pas seulement rattaché à
        l'équipe."""
        information_ids = request.data.get("information_ids") or []
        if not information_ids:
            return Response({"error": "Aucun signalement sélectionné."}, status=status.HTTP_400_BAD_REQUEST)

        informations = list(Information.objects.filter(pk__in=information_ids))
        if len(informations) != len(set(information_ids)):
            return Response({"error": "Un ou plusieurs signalements sont introuvables."}, status=status.HTTP_400_BAD_REQUEST)

        team = get_object_or_404(Team, pk=request.data.get("team"))

        dossiers_created = []
        already_assigned = []
        no_crisis = []
        for signalement in informations:
            outcome, dossier = _assign_information_to_team(signalement, team, request)
            if outcome == "already_assigned":
                already_assigned.append(str(signalement.id))
            elif outcome == "no_crisis":
                no_crisis.append(str(signalement.id))
            elif outcome == "created":
                dossiers_created.append(str(dossier.id))

        return Response({
            "team": TeamSerializer(team, context={'request': request}).data,
            "dossiers_created": dossiers_created,
            "already_assigned": already_assigned,
            "no_crisis": no_crisis,
        })

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        info = self.get_object()
        # dossiers_field='dossiers' : même garde que RequestViewSet.preview — sans lui, un
        # participant du dossier issu de ce signalement (pas forcément l'auteur ni un
        # institutionnel) ne pouvait pas voir la photo depuis le détail du dossier.
        if not info.photo or not user_can_view_photo(request, info, dossiers_field='dossiers'):
            return Response(status=403)
        return FileResponse(open(info.photo.path, "rb"))

# --- VIEWSETS SIMPLES POUR LES TYPES ---
class RequestTypeViewSet(viewsets.ModelViewSet):
    # AllowAny : le formulaire public "demander de l'aide" (request-help-form) n'a pas de
    # garde d'authentification — sans ça, un visiteur anonyme recevait un 401 en listant les
    # types, d'où le menu "Choisissez votre besoin" vide (même bug que déjà corrigé sur
    # InformationTypeViewSet pour le signalement, et déjà bon sur OfferTypeViewSet).
    queryset = RequestType.objects.all()
    serializer_class = RequestTypeSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve (voir commentaire de classe) : create/update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de créer/modifier/supprimer un type de demande.
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        return RequestType.objects.filter(actif=True)

    def perform_destroy(self, instance):
        # Request.request_type est en PROTECT : supprimer un type encore utilisé lève
        # ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb = instance.requests.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} demande(s) l'utilisent encore. Désactivez-le plutôt (champ « actif »)."
            )
        instance.delete()

class OfferTypeViewSet(viewsets.ModelViewSet):
    queryset = OfferType.objects.all()
    serializer_class = OfferTypeSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve, même correctif que RequestTypeViewSet ci-dessus.
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        return OfferType.objects.filter(actif=True)

    def perform_destroy(self, instance):
        # Offer.offer_type est en PROTECT : même garde que RequestTypeViewSet ci-dessus.
        nb = instance.offers.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} offre(s) l'utilisent encore. Désactivez-le plutôt (champ « actif »)."
            )
        instance.delete()

class InformationTypeViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    # AllowAny : la page de signalement (other-declaration-form) est accessible sans compte,
    # au même titre que les autres formulaires publics (demande/offre/crise) — un passant qui
    # signale un arbre sur la chaussée ne doit pas avoir à se connecter, y compris pour lister
    # les types existants ou en proposer un nouveau.
    queryset = InformationType.objects.all()
    serializer_class = InformationTypeSerializer
    tag_field = "type"

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir commentaire de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer un type de signalement.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        information_type = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="InformationType",
            objet_id=information_type.id,
            commentaire=f"Création type de signalement : {information_type.type}",
        )

    def perform_destroy(self, instance):
        # Information.information_type est en PROTECT : même garde que RequestType/OfferType.
        nb = instance.informations.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} signalement(s) l'utilisent encore."
            )
        instance.delete()

# --- VUES POUR LA SUPPRESSION VIA TOKEN ---
from django.views import View
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

def _page_par_lien(titre, corps_html="", statut=200):
    """Page autonome rendue derrière un lien de courriel. Tout texte venu d'un formulaire y passe
    par `escape` (22/12/2026 : le titre libre d'une demande était rendu tel quel en HTML sur le
    domaine de l'application), et la page ne charge ni script ni ressource extérieure."""
    from django.utils.html import escape
    reponse = HttpResponse(
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='robots' content='noindex'>"
        f"<title>{escape(titre)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:36rem;margin:3rem auto;padding:0 1rem;line-height:1.5'>"
        f"<h1 style='font-size:1.4rem'>{escape(titre)}</h1>{corps_html}</body></html>",
        status=statut,
    )
    reponse["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"
    reponse["Referrer-Policy"] = "no-referrer"
    reponse["Cache-Control"] = "no-store"
    return reponse


def _demander_confirmation_par_lien(titre, question, bouton):
    """Ouvrir le lien ne fait rien : il faut appuyer (22/12/2026). Les messageries qui visitent
    les liens d'un courriel pour l'analyser désactivaient la demande d'aide à sa réception."""
    from django.utils.html import escape
    return _page_par_lien(titre, (
        f"<p>{escape(question)}</p><form method='post'>"
        "<button type='submit' style='font-size:1rem;padding:.7rem 1.2rem;cursor:pointer'>"
        f"{escape(bouton)}</button></form>"))


def _paragraphe(texte):
    from django.utils.html import escape
    return f"<p>{escape(texte)}</p>"


@method_decorator(csrf_exempt, name="dispatch")   # le jeton du lien EST le droit ; aucun cookie n'entre en jeu
class _DesactivationParLien(View):
    """Désactiver sa demande, son offre ou son signalement par le lien reçu en courriel --
    désactive plutôt que supprimer (voir RequestViewSet.perform_destroy) : reste dans
    l'historique jusqu'à la clôture de la crise, où tout est purgé. GET montre la page de
    confirmation, POST désactive."""
    modele = None
    objet_type = ""
    nom = ""          # « la demande »
    fait = ""         # « Demande désactivée »
    journal = ""      # « demande »

    def _objet(self, token):
        return get_object_or_404(self.modele, deletion_token_empreinte=empreinte_jeton(token))

    def get(self, request, token):
        objet = self._objet(token)
        if not objet.actif:
            return _page_par_lien(self.fait, _paragraphe(f"« {objet.title} » n'est déjà plus visible."))
        return _demander_confirmation_par_lien(
            f"Retirer {self.nom} ?",
            f"« {objet.title} » ne sera plus visible. Ce geste ne s'annule pas depuis ce lien.",
            f"Oui, retirer {self.nom}")

    def post(self, request, token):
        objet = self._objet(token)
        if objet.actif:
            objet.actif = False
            objet.save(update_fields=['actif'])
            audit_log(
                request=request, action_code="DESACTIVATION", objet_type=self.objet_type,
                objet_id=objet.id, crise=objet.crisis,
                commentaire=f"Désactivation {self.journal} (lien email) : {objet.title}",
            )
        return _page_par_lien(self.fait, _paragraphe(f"« {objet.title} » a bien été désactivé et n'est plus visible."))


class DeleteRequestView(_DesactivationParLien):
    modele, objet_type, nom, fait, journal = Request, "Request", "la demande", "Demande désactivée", "demande"


class DeleteOfferView(_DesactivationParLien):
    modele, objet_type, nom, fait, journal = Offer, "Offer", "l'offre", "Offre désactivée", "offre"


class DeleteInformationView(_DesactivationParLien):
    modele, objet_type, nom, fait, journal = Information, "Information", "le signalement", "Signalement désactivé", "signalement"


@method_decorator(csrf_exempt, name="dispatch")
class ConfirmerAffectationBenevoleView(View):
    """Confirmation par lien (oui/non) de l'affectation d'un bénévole individuel sur un point
    — pas de compte requis, jeton opaque comme les autres liens de désinscription anonymes.
    GET montre la question, POST enregistre la réponse (22/12/2026) : une messagerie qui visite
    les deux liens du courriel répondait à la place du bénévole, et le premier lien gagnait."""

    def _affectation(self, token, reponse):
        affectation = get_object_or_404(AffectationPointBenevole, token_confirmation_empreinte=empreinte_jeton(token))
        if reponse not in ("oui", "non"):
            return affectation, _page_par_lien("Lien invalide", statut=400)
        if affectation.date_reponse is not None:
            return affectation, _page_par_lien("Réponse déjà enregistrée", _paragraphe(
                f"Vous aviez déjà répondu « {affectation.get_statut_display()} » à cette sollicitation."))
        return affectation, None

    def get(self, request, token, reponse):
        affectation, refus = self._affectation(token, reponse)
        if refus:
            return refus
        if reponse == "oui":
            return _demander_confirmation_par_lien(
                "Vous êtes disponible ?", f"Vous confirmez être disponible pour « {affectation.point.nom} ».",
                "Oui, je suis disponible")
        return _demander_confirmation_par_lien(
            "Vous n'êtes pas disponible ?", f"Vous déclinez la sollicitation pour « {affectation.point.nom} ».",
            "Je ne suis pas disponible")

    def post(self, request, token, reponse):
        affectation, refus = self._affectation(token, reponse)
        if refus:
            return refus

        # Un "oui" n'engage plus directement le bénévole : il passe par une validation du
        # régulateur avant confirmation définitive (retour terrain — jusqu'ici la réponse du
        # bénévole valait confirmation immédiate et sans arbitrage possible). Un "non" reste en
        # revanche définitif et immédiat, rien à valider dans ce sens.
        affectation.statut = StatutAffectation.EN_VALIDATION if reponse == "oui" else StatutAffectation.DECLINE
        affectation.date_reponse = timezone.now()
        affectation.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="AffectationPointBenevole",
            objet_id=affectation.id,
            crise=affectation.point.crise,
            commentaire=f"{affectation.benevole.email} a répondu « {affectation.get_statut_display()} » pour le point {affectation.point.nom}",
        )

        if reponse == "non":
            # Les créneaux liés à une affectation déclinée n'ont plus lieu d'être : on les
            # retire du planning plutôt que de laisser un "confirmé" fantôme visible.
            affectation.creneaux.all().delete()
            return _page_par_lien("Indisponibilité enregistrée", _paragraphe("Merci de nous avoir prévenus."))
        _notify_regulateurs_creneau_a_valider(affectation, request)
        return _page_par_lien("Disponibilité enregistrée", _paragraphe(
            "Merci ! Elle est en attente de validation par le régulateur, qui vous confirmera votre créneau."))


class EngagementRessourcePublicView(APIView):
    """Page de suivi/confirmation publique d'une ressource affectée à une équipe — jeton
    opaque, pas de compte requis. Contrairement à ConfirmerAffectationBenevoleView (lien à
    sens unique, HTML brut), cette page reste consultable et actionnable à chaque étape avec
    le même lien : GET renvoie l'état courant, POST fait avancer d'une étape (séquence stricte,
    contrairement à TeamViewSet.definir_statut_ressource côté équipe qui peut sauter des
    étapes)."""
    permission_classes = [AllowAny]

    ACTIONS_PAR_STATUT = {
        StatutEngagementRessource.EN_ATTENTE: ["confirmer", "decliner"],
        StatutEngagementRessource.CONFIRME: ["transit"],
        # « Je rentre » se déclare aussi sans être passé par « arrivé » : on ne perd pas un
        # retour parce qu'une étape intermédiaire a été oubliée sur le terrain.
        StatutEngagementRessource.EN_TRANSIT: ["arrivee", "retour"],
        StatutEngagementRessource.DECLINE: [],
        StatutEngagementRessource.ARRIVE: ["retour"],
        StatutEngagementRessource.RENTRE: [],
    }

    def _serialize(self, engagement):
        return {
            "offer_title": engagement.offer.title,
            "team_nom": engagement.team.name,
            "mission_titre": engagement.team.mission_active.titre if engagement.team.mission_active_id else None,
            "statut": engagement.statut,
            "statut_libelle": engagement.get_statut_display(),
            "actions_possibles": self.ACTIONS_PAR_STATUT.get(engagement.statut, []),
        }

    def get(self, request, token):
        engagement = get_object_or_404(EngagementRessource, token_confirmation_empreinte=empreinte_jeton(token))
        return Response(self._serialize(engagement))

    def post(self, request, token):
        engagement = get_object_or_404(EngagementRessource, token_confirmation_empreinte=empreinte_jeton(token))
        action_demandee = request.data.get('action')
        if action_demandee not in self.ACTIONS_PAR_STATUT.get(engagement.statut, []):
            return Response(
                {"error": "Cette action n'est plus disponible pour cette étape."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        if action_demandee == "confirmer":
            engagement.statut = StatutEngagementRessource.CONFIRME
            engagement.date_confirmation = now
        elif action_demandee == "decliner":
            engagement.statut = StatutEngagementRessource.DECLINE
        elif action_demandee == "transit":
            engagement.statut = StatutEngagementRessource.EN_TRANSIT
            engagement.date_transit = now
        elif action_demandee == "arrivee":
            engagement.statut = StatutEngagementRessource.ARRIVE
            engagement.date_arrivee = now
        elif action_demandee == "retour":
            engagement.statut = StatutEngagementRessource.RENTRE
            engagement.date_retour = now
        engagement.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=engagement.team_id,
            commentaire=f"Ressource « {engagement.offer.title} » — statut (auto-confirmation) : {engagement.get_statut_display()}",
        )

        return Response(self._serialize(engagement))


class AccuserReceptionAlertePCSPublicView(APIView):
    """Page publique d'accusé de réception d'une alerte PCS/PICS -- jeton opaque
    (NotificationAlertePCS.token_confirmation), pas de compte requis, même patron exact que
    EngagementRessourcePublicView. Permet au destinataire d'un mail d'alerte de confirmer
    lui-même qu'il a bien été prévenu, avec une réponse rapide ("pas besoin de me rappeler" /
    "merci de me rappeler") -- évite un appel téléphonique de relance potentiellement inutile.
    Statut CONFIRME_PAR_CONTACT (distinct de CONFIRME_MANUEL, coché à la main par la mairie
    après un appel -- voir NotificationAlertePCSViewSet.confirmer)."""
    permission_classes = [AllowAny]

    def _serialize(self, notification):
        return {
            "crise_nom": notification.crise.name,
            "institution_nom": notification.institution_nom_snapshot,
            "organisme": notification.organisme_snapshot,
            "statut": notification.statut,
            "statut_libelle": notification.get_statut_display(),
            "deja_confirme": notification.statut in (
                StatutNotificationPCS.CONFIRME_PAR_CONTACT, StatutNotificationPCS.CONFIRME_MANUEL,
            ),
            "reponse_contact": notification.reponse_contact,
            "commentaire_contact": notification.commentaire_contact,
        }

    def get(self, request, token):
        notification = get_object_or_404(NotificationAlertePCS, token_confirmation_empreinte=empreinte_jeton(token))
        return Response(self._serialize(notification))

    def post(self, request, token):
        notification = get_object_or_404(NotificationAlertePCS, token_confirmation_empreinte=empreinte_jeton(token))
        if notification.statut in (StatutNotificationPCS.CONFIRME_PAR_CONTACT, StatutNotificationPCS.CONFIRME_MANUEL):
            return Response({"detail": "Cette alerte a déjà été accusée réception."}, status=status.HTTP_400_BAD_REQUEST)

        reponse = request.data.get('reponse')
        if reponse not in ReponseContactPCS.values:
            return Response({"detail": "Réponse invalide."}, status=status.HTTP_400_BAD_REQUEST)

        notification.statut = StatutNotificationPCS.CONFIRME_PAR_CONTACT
        notification.reponse_contact = reponse
        notification.commentaire_contact = (request.data.get('commentaire') or '').strip() or None
        notification.date_confirmation = timezone.now()
        notification.save(update_fields=['statut', 'reponse_contact', 'commentaire_contact', 'date_confirmation'])
        if notification.motif == "POINT_EAU":
            # Circuit points d'eau : la tâche « appeler le CODIS » se coche d'elle-même.
            from . import circuit_eau
            circuit_eau.accuse_codis(notification)
        return Response(self._serialize(notification))


def _notify_equipes_hebergement(request, offer, titre, message_texte):
    """Notifie (Notification + email) tous les membres des équipes ayant le thème
    "Hébergement" et assignées à la crise de cette offre (Team.themes/Team.assigned_crises) —
    utilisé quand le propriétaire d'une offre répond à un message ou modifie son offre via
    OfferReponsePublicView."""
    if not offer.crisis_id:
        return
    equipes = Team.objects.filter(themes__nom='Hébergement', assigned_crises=offer.crisis_id).distinct()
    destinataires = User.objects.filter(teams__in=equipes).distinct()
    for user in destinataires:
        Notification.objects.create(utilisateur=user, titre=titre, message=message_texte)
        if user.email:
            try:
                send_mail_logged(
                    request, subject=titre, message=message_texte, from_email=None,
                    recipient_list=[user.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email notification équipe hébergement : {e}")


class OfferReponsePublicView(APIView):
    """Page publique (jeton opaque, pas de compte requis) permettant au propriétaire d'une
    offre de consulter/répondre au fil de messages et d'éditer son offre — voir
    Offer.reponse_token et OfferMessage. Même esprit qu'EngagementRessourcePublicView, mais
    consultable/actionnable librement (pas de séquence stricte d'étapes)."""
    permission_classes = [AllowAny]

    def get(self, request, token):
        offre = get_object_or_404(Offer, reponse_token_empreinte=empreinte_jeton(token))
        return Response({
            "offer": OfferSerializer(offre, context={'request': request}).data,
            "messages": OfferMessageSerializer(offre.messages.all(), many=True, context={'request': request}).data,
        })

    def post(self, request, token):
        offre = get_object_or_404(Offer, reponse_token_empreinte=empreinte_jeton(token))
        contenu = (request.data.get('contenu') or '').strip()
        if not contenu:
            return Response({"error": "Le message ne peut pas être vide."}, status=status.HTTP_400_BAD_REQUEST)
        message = OfferMessage.objects.create(
            offer=offre, auteur_equipe=None, contenu=contenu, environment=offre.environment,
        )
        _notify_equipes_hebergement(
            request,
            offre,
            titre=f"Réponse reçue sur l'offre « {offre.title} »",
            message_texte=f"{offre.first_name_offer} {offre.last_name_offer} a répondu :\n\n« {contenu} »",
        )
        return Response(OfferMessageSerializer(message, context={'request': request}).data, status=status.HTTP_201_CREATED)

    def patch(self, request, token):
        # OfferPublicEditSerializer (allow-list), pas OfferSerializer complet (fields='__all__')
        # -- ce lien est désormais envoyé dès le mail de confirmation initial (plus seulement
        # sur réponse d'équipe), donc plus largement diffusé : on resserre l'écriture à ce que
        # le formulaire public envoie réellement (voir son docstring).
        offre = get_object_or_404(Offer, reponse_token_empreinte=empreinte_jeton(token))
        serializer = OfferPublicEditSerializer(offre, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        _notify_equipes_hebergement(
            request,
            offre,
            titre=f"Offre modifiée : « {offre.title} »",
            message_texte=f"{offre.first_name_offer} {offre.last_name_offer} a modifié son offre.",
        )
        return Response(OfferSerializer(offre, context={'request': request}).data)


class RequestEditionPublicView(APIView):
    """Page publique (jeton opaque, pas de compte requis) permettant à l'auteur d'une demande de
    la consulter/modifier — voir Request.edition_token. Même esprit qu'OfferReponsePublicView,
    mais sans fil de messages (pas de messagerie pour les demandes)."""
    permission_classes = [AllowAny]

    def get(self, request, token):
        demande = get_object_or_404(Request, edition_token_empreinte=empreinte_jeton(token))
        return Response(RequestSerializer(demande, context={'request': request}).data)

    def patch(self, request, token):
        demande = get_object_or_404(Request, edition_token_empreinte=empreinte_jeton(token))
        serializer = RequestPublicEditSerializer(demande, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Request",
            objet_id=demande.id, crise=demande.crisis,
            commentaire=f"Modification demande (lien email) : {demande.title}",
        )
        return Response(RequestSerializer(demande, context={'request': request}).data)


class InformationEditionPublicView(APIView):
    """Page publique (jeton opaque, pas de compte requis) permettant à l'auteur d'un signalement
    de le consulter/modifier — voir Information.edition_token. Même esprit
    qu'OfferReponsePublicView, mais sans fil de messages."""
    permission_classes = [AllowAny]

    def get(self, request, token):
        info = get_object_or_404(Information, edition_token_empreinte=empreinte_jeton(token))
        return Response(InformationSerializer(info, context={'request': request}).data)

    def patch(self, request, token):
        info = get_object_or_404(Information, edition_token_empreinte=empreinte_jeton(token))
        serializer = InformationPublicEditSerializer(info, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Information",
            objet_id=info.id, crise=info.crisis,
            commentaire=f"Modification signalement (lien email) : {info.title}",
        )
        return Response(InformationSerializer(info, context={'request': request}).data)


class RelaisSerieView(APIView):
    """Ouvrir, maintenir et fermer un relais radio depuis un navigateur.

    Voir `core/relais_navigateur.py` pour le pourquoi. Le navigateur appelle ensuite les MÊMES
    endpoints que les ponts Python (`/messages-meshcore/…`, `/messages-meshtastic/…`) — ils
    existent et sont éprouvés ; cette vue ne gère que la session et l'identification.

    - `GET`  : les radios que je peux relayer (deux protocoles), et mes relais vivants.
    - `POST` : `{protocole, identite?, compagnon?, noeud?, transport?, fermer?}`.

    **Le cas nominal est `identite` seule** : le navigateur a lu sur la radio sa clé publique
    (MeshCore) ou son numéro de nœud (Meshtastic), et le serveur retrouve ou crée le companion.
    `compagnon` et `noeud` restent pour le bouton d'une ligne précise ; l'identité, si elle est
    fournie, est alors vérifiée contre la radio attendue.

    Un seul point d'entrée plutôt que trois actions : un battement est la même opération qu'une
    ouverture sur une session déjà vivante.
    """

    permission_classes = [permissions.IsAuthenticated]

    @staticmethod
    def _decrire(compagnon, genre="compagnon"):
        from .relais_navigateur import protocole_de

        return {
            "id": str(compagnon.id),
            "genre": genre,
            "protocole": protocole_de(compagnon),
            "nom": compagnon.nom,
            "institution_nom": compagnon.institution.nom if compagnon.institution_id else "",
            "connexion_type": compagnon.connexion_type,
        }

    def get(self, request):
        from .relais_navigateur import (
            SECONDES_AVANT_SESSION_MORTE, fermer_sessions_mortes, mes_sessions,
            protocole_du_noeud, radios_relayables,
        )

        fermer_sessions_mortes()
        # Correction du 14/11/2026 : la liste était pré-filtrée sur ContactInstitution, ce qui
        # contredisait `peut_relayer`. C'est `radios_relayables` qui décide, au même endroit que
        # l'autorisation.
        compagnons, noeuds = radios_relayables(request.user)
        radios = [self._decrire(c) for c in compagnons]
        for noeud in noeuds:
            protocole = protocole_du_noeud(noeud)
            libelle = (getattr(noeud, "nom_noeud", "") or "").strip()
            if not libelle:
                libelle = (f"Mon nœud {noeud.pubkey_hex[:8]}…" if protocole == "MESHCORE"
                           else f"Mon nœud !{noeud.node_num:08x}")
            radios.append({
                "id": str(noeud.id), "genre": "noeud", "protocole": protocole,
                "nom": libelle, "institution_nom": "", "connexion_type": "",
            })

        sessions = [{
            "session": str(s.id),
            "compagnon": str(s.radio.id),
            "protocole": "MESHTASTIC" if s.compagnon_meshtastic_id else "MESHCORE",
            "nom": s.radio.nom,
            "transport": s.transport,
            "ouverte_le": s.ouverte_le,
            "trames_recues": s.trames_recues,
            "trames_envoyees": s.trames_envoyees,
        } for s in mes_sessions(request.user)]

        return Response({
            "compagnons": radios,
            "sessions": sessions,
            # Le navigateur en déduit sa cadence de battement : il doit battre nettement plus
            # souvent que ce délai, sinon il se fait fermer en pleine activité.
            "secondes_avant_session_morte": SECONDES_AVANT_SESSION_MORTE,
        })

    def post(self, request):
        from .models import NoeudMeshUtilisateur, NoeudUtilisateurMeshtastic
        from .relais_navigateur import (
            MESHCORE, MESHTASTIC, PROTOCOLES, RelaisRefuse, battre, compagnon_par_id, fermer,
            identifier, ouvrir, protocole_de, session_active, verifier_identite,
        )

        protocole = (request.data.get("protocole") or MESHCORE).upper()
        if protocole not in PROTOCOLES:
            return Response({"error": "Protocole radio inconnu."},
                            status=status.HTTP_400_BAD_REQUEST)
        identite = request.data.get("identite")
        compagnon_id = request.data.get("compagnon")
        noeud_id = request.data.get("noeud")
        veut_fermer = bool(request.data.get("fermer"))
        environnement = get_active_environment(request)
        cree = False

        try:
            if compagnon_id:
                compagnon = compagnon_par_id(compagnon_id, protocole)
                if compagnon is None or not compagnon.actif:
                    return Response({"error": "Radio inconnue."},
                                    status=status.HTTP_404_NOT_FOUND)
                if identite and not veut_fermer:
                    verifier_identite(compagnon, identite)
            elif noeud_id:
                modele_noeud = (NoeudUtilisateurMeshtastic if protocole == MESHTASTIC
                                else NoeudMeshUtilisateur)
                noeud = modele_noeud.objects.filter(
                    pk=noeud_id, utilisateur=request.user, actif=True).first()
                if noeud is None:
                    return Response({"error": "Nœud inconnu."},
                                    status=status.HTTP_404_NOT_FOUND)
                if veut_fermer:
                    # Fermer ne doit jamais rien créer : un nœud jamais démarré n'a pas de
                    # session, et c'est un succès, pas une erreur.
                    from .relais_navigateur import _compagnon_existant
                    cle = ({"pubkey_hex": noeud.pubkey_hex} if protocole == MESHCORE
                           else {"node_num": noeud.node_num})
                    compagnon = _compagnon_existant(protocole, cle)
                    if compagnon is None:
                        return Response({"session": None})
                else:
                    # L'identité du nœud déclaré tient lieu d'identité rapportée ; si la radio a
                    # aussi parlé, c'est la sienne qui fait foi et elle doit concorder.
                    declaree = ({"pubkey_hex": noeud.pubkey_hex, "nom": noeud.nom_noeud or ""}
                                if protocole == MESHCORE
                                else {"node_num": noeud.node_num,
                                      "nom": getattr(noeud, "nom_noeud", "") or ""})
                    compagnon, cree = identifier(request.user, protocole, declaree, environnement)
                    if identite:
                        verifier_identite(compagnon, identite)
            elif identite:
                if veut_fermer:
                    return Response({"session": None})
                compagnon, cree = identifier(request.user, protocole, identite, environnement)
            else:
                return Response({"error": "Indiquez la radio : son identité, un companion ou "
                                          "un nœud."}, status=status.HTTP_400_BAD_REQUEST)
        except RelaisRefuse as refus:
            return Response({"error": str(refus)}, status=status.HTTP_403_FORBIDDEN)

        if protocole_de(compagnon) != protocole:
            return Response({"error": "Cette radio n'est pas du protocole annoncé."},
                            status=status.HTTP_400_BAD_REQUEST)

        if cree:
            audit_log(
                request=request, action_code="CREATION",
                objet_type=type(compagnon).__name__, objet_id=compagnon.id,
                commentaire=(f"Radio {protocole} « {compagnon.nom} » déclarée comme passerelle "
                             f"depuis un navigateur."),
            )

        if veut_fermer:
            session = session_active(request.user, compagnon)
            if session is not None:
                fermer(session, "Fermée par l'utilisateur")
                audit_log(
                    request=request, action_code="MODIFICATION",
                    objet_type="SessionRelaisNavigateur", objet_id=session.id,
                    commentaire=f"Relais de « {compagnon.nom} » fermé depuis le navigateur.",
                )
            return Response({"session": None})

        deja = session_active(request.user, compagnon)
        session, erreur = ouvrir(
            request.user, compagnon, environnement,
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
            transport=(request.data.get("transport") or "USB").upper(),
        )
        if erreur:
            return Response({"error": erreur}, status=status.HTTP_403_FORBIDDEN)

        # Compteurs rapportés par le navigateur à chaque battement : ils ne servent qu'à
        # montrer que le relais fait quelque chose, on les accepte donc tels quels sans en
        # faire une source de vérité.
        for champ in ("trames_recues", "trames_envoyees"):
            valeur = request.data.get(champ)
            if isinstance(valeur, int) and valeur >= 0:
                setattr(session, champ, valeur)
        # Émission brute (03/12/2026) : un relais à jour l'annonce ; un ancien relais non.
        brut = request.data.get("emission_brute") is True
        if session.emission_brute != brut:
            session.emission_brute = brut
            session.save(update_fields=["emission_brute"])
        battre(session)
        session.save(update_fields=["trames_recues", "trames_envoyees"])

        if deja is None:
            audit_log(
                request=request, action_code="CREATION",
                objet_type="SessionRelaisNavigateur", objet_id=session.id,
                commentaire=(f"Relais de « {compagnon.nom} » ouvert depuis un navigateur "
                             f"({session.transport})."),
            )

        reponse = {
            "session": str(session.id),
            "compagnon": str(compagnon.id),
            "protocole": protocole,
            "nom": compagnon.nom,
            "cree": cree,
        }
        if compagnon.institution_id is None:
            # Le relais fonctionne quand même — le propriétaire est reconnu par l'identité de
            # son nœud — mais la radio n'est rattachée à personne, donc aucun collègue ne pourra
            # la reprendre. On le dit plutôt que de le laisser découvrir.
            reponse["avertissement"] = (
                "Cette radio n'est rattachée à aucune institution : vous êtes seul à pouvoir "
                "la relayer. Choisissez votre institution active pour qu'elle devienne une "
                "passerelle de l'institution."
            )
        return Response(reponse)


def _compagnon_relaye_par(request, compagnon_id):
    """Le companion Meshtastic que CETTE personne relaie en ce moment, ou None.

    Le plan de canaux et l'annonce ne se demandent que pour une radio qu'on tient : c'est la
    personne qui a la radio en main qui décide de ce qu'on y écrit."""
    from .relais_navigateur import compagnon_par_id, session_active

    compagnon = compagnon_par_id(compagnon_id, "MESHTASTIC")
    if compagnon is None:
        return None
    if getattr(request.user, "type", None) == UserRole.ADMINISTRATOR:
        return compagnon
    return compagnon if session_active(request.user, compagnon) is not None else None


class RelaisPlanCanauxView(APIView):
    """Le plan de canaux proposé au branchement d'une radio Meshtastic (core/canaux_locaux.py).

    `GET ?compagnon=<id>` : `Fr_Balise`, `Fr_EMCOM`, puis le canal de chaque crise en cours de la
    commune et le canal de la commune — créés au premier besoin, clé publique par défaut. Le
    navigateur compare avec les emplacements de la radio et propose ; rien n'est écrit sans
    l'accord de la personne.

    Les clés renvoyées sont publiques par construction (voir `plan_canaux`) : aucun secret ne
    passe par ici, et la frontière de `EstComptePont` reste entière."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from .canaux_locaux import (
            AVERTISSEMENT_NON_CHIFFRE, EMPLACEMENTS_MESHTASTIC, est_isolee, plan_canaux,
        )

        compagnon = _compagnon_relaye_par(request, request.query_params.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        canaux = plan_canaux(compagnon, get_active_environment(request))
        cibles = {e["canal"] for e in canaux if e.get("canal")}
        return Response({
            "canaux": canaux,
            "emplacements": EMPLACEMENTS_MESHTASTIC,
            "isolee": est_isolee(compagnon),
            "avertissement": AVERTISSEMENT_NON_CHIFFRE,
            # Seulement vers des canaux encore au plan : une crise close ne garde pas sa traduction.
            "correspondances": {nom: canal for nom, canal in (compagnon.correspondances_canaux or {}).items()
                                if canal in cibles},
        })


class RelaisCorrespondancesCanauxView(APIView):
    """Enregistre les correspondances d'une radio (`POST {compagnon, correspondances}`) :
    `{"alerte": "<id du canal de la commune>", ...}` — tel canal présent sur la radio EST tel
    canal d'Assista-Crise, sans rien réécrire sur la radio (19/11/2026, « une forme de mapping
    translate »). Remplace l'ensemble. Seulement par la personne qui tient la radio, et seulement
    vers un canal du plan de CETTE radio. Tracé dans la main courante."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .canaux_locaux import plan_canaux

        compagnon = _compagnon_relaye_par(request, request.data.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        demandees = request.data.get("correspondances") or {}
        if not isinstance(demandees, dict):
            return Response({"error": "Correspondances illisibles."}, status=status.HTTP_400_BAD_REQUEST)
        canaux = plan_canaux(compagnon, get_active_environment(request))
        par_id = {e["canal"]: e for e in canaux if e.get("canal")}
        propres, cibles_vues = {}, set()
        for nom, canal in demandees.items():
            nom = str(nom or "").strip().lower()
            if not nom or len(nom) > 11:
                return Response({"error": f"Nom de canal invalide : « {nom} »."}, status=status.HTTP_400_BAD_REQUEST)
            if canal not in par_id:
                return Response({"error": f"« {nom} » ne peut être relié qu'à un canal du plan de cette radio."},
                                status=status.HTTP_400_BAD_REQUEST)
            if canal in cibles_vues:
                return Response({"error": f"Le canal « {par_id[canal]['nom']} » est relié deux fois."},
                                status=status.HTTP_400_BAD_REQUEST)
            cibles_vues.add(canal)
            propres[nom] = canal
        compagnon.correspondances_canaux = propres
        compagnon.save(update_fields=["correspondances_canaux"])
        resume = ", ".join(f"{nom} = {par_id[c]['nom']}" for nom, c in propres.items()) or "aucune"
        audit_log(request=request, action_code="MODIFICATION", objet_type="CompagnonMeshtastic",
                  objet_id=compagnon.id,
                  commentaire=f"Correspondances de canaux de « {compagnon.nom} » : {resume}")
        return Response({"correspondances": propres})


class RelaisMesuresView(APIView):
    """Mesures d'une radio relayée par le navigateur (19/11/2026), chaque minute : mêmes
    formats et même traitement que pour les ponts (`POST {protocole, compagnon, …}`).

    - MeshCore : `observations` (trames entendues avec leur SNR) -> liaisons, chemins, trafic ;
    - Meshtastic : `mesures` (télémétrie) et `compteurs` (paquets par type).

    Seulement par la personne qui relaie cette radio en ce moment : ces lignes dessinent la
    carte radio, un compte quelconque ne doit pas pouvoir y inventer un réseau."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .relais_navigateur import compagnon_par_id, session_active

        protocole = request.data.get("protocole")
        if protocole not in ("MESHCORE", "MESHTASTIC"):
            return Response({"error": "Protocole inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        compagnon = compagnon_par_id(request.data.get("compagnon"), protocole)
        if compagnon is None or session_active(request.user, compagnon) is None:
            return Response({"error": "Vous ne relayez pas cette radio."}, status=status.HTTP_403_FORBIDDEN)
        if protocole == "MESHTASTIC":
            return Response(enregistrer_telemetrie_meshtastic(compagnon, request.data))

        from .observations_meshcore import ingerer_trames
        trames = request.data.get("observations")
        if not isinstance(trames, list):
            return Response({"error": "'observations' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)
        if not compagnon.pubkey_hex:
            return Response({"error": "Clé publique de la radio encore inconnue."}, status=status.HTTP_409_CONFLICT)
        maintenant = timezone.now()
        compteurs = {}
        resume = ingerer_trames(trames[:5000], compagnon.pubkey_hex, compagnon.environment, maintenant, compteurs)
        enregistrer_compteurs_meshcore(compagnon.pubkey_hex, compteurs, compagnon.environment, maintenant)
        return Response(resume)


class RelaisAnnonceView(APIView):
    """Annonce sur `Fr_EMCOM` les noms des canaux de crise et de commune, par CETTE passerelle
    seulement (`POST {compagnon}`). Voir `canaux_locaux.annoncer` : le message est ciblé sur la
    passerelle, aucune autre ne le reçoit dans sa file ; et pas plus d'une annonce par
    demi-heure, EMCOM étant un canal d'urgence partagé."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .canaux_locaux import annoncer

        compagnon = _compagnon_relaye_par(request, request.data.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        message, raison = annoncer(compagnon, request.user, get_active_environment(request))
        if message is None:
            return Response({"annonce": None, "raison": raison})
        audit_log(
            request=request, action_code="CREATION", objet_type="MessageCanalMeshtastic",
            objet_id=message.id,
            commentaire=f"Canaux annoncés sur Fr_EMCOM par « {compagnon.nom} » : {message.contenu}",
        )
        return Response({"annonce": message.contenu})


class MaPositionView(generics.GenericAPIView):
    """Auto-déclaration de position par l'utilisateur connecté : jamais un traçage forcé en
    tâche de fond — c'est au frontend de décider quand appeler ce endpoint, seulement lorsqu'il
    a déjà obtenu la position pour une autre raison (carte, adresse...). Voir
    DernierePositionUtilisateur pour la sémantique exacte (un seul enregistrement par
    utilisateur et par environnement, écrasé à chaque capture)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        try:
            latitude = float(request.data.get('latitude'))
            longitude = float(request.data.get('longitude'))
        except (TypeError, ValueError):
            return Response(
                {'error': 'latitude et longitude sont requis et doivent être numériques'},
                status=status.HTTP_400_BAD_REQUEST
            )

        position, _ = DernierePositionUtilisateur.objects.update_or_create(
            utilisateur=request.user,
            environment=get_active_environment(request),
            defaults={'location': Point(longitude, latitude, srid=4326)},
        )
        return Response(DernierePositionUtilisateurSerializer(position, context={'request': request}).data, status=status.HTTP_200_OK)


class PositionsEquipesView(generics.ListAPIView):
    """Dernières positions connues des membres d'équipe (intervenants terrain), pour
    affichage sur la carte admin ou sur la "vue équipe" d'un bénévole — un acteur
    institutionnel voit tout le monde, un simple membre d'équipe ne voit que les positions
    des membres de SES propres équipes (jamais celles d'une équipe à laquelle il n'appartient
    pas, même logique que la localisation précise des demandes/offres).

    Une position n'est capturée qu'à l'occasion d'une autre action (jamais de traçage en tâche
    de fond, voir DernierePositionUtilisateur) : au-delà de POSITION_TTL, elle ne reflète plus
    fiablement où se trouve la personne — on ne l'affiche plus plutôt que de laisser croire
    qu'elle est toujours là."""

    POSITION_TTL = datetime.timedelta(hours=3)

    serializer_class = DernierePositionUtilisateurSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Élargi le 26/11/2026 (décision de Sylvain : « tous les intervenants de la même crise
        # ou de la même manifestation se voient ») : en plus de mes équipes, les membres des
        # équipes engagées sur les missions en cours de mes crises, et les bénévoles pointés
        # présents sur une manifestation du jour où je suis inscrit.
        from . import manifestations as mf
        from .models import InscriptionPoste, Mission, StatutInscriptionPoste

        env = get_active_environment(self.request)
        moi = self.request.user
        maintenant = timezone.now()
        qs = DernierePositionUtilisateur.objects.filter(
            environment=env, horodatage__gte=maintenant - self.POSITION_TTL,
        ).select_related('utilisateur')
        du_jour = dict(poste__manifestation__environment=env,
                       poste__manifestation__debut__lte=maintenant + datetime.timedelta(hours=12),
                       poste__manifestation__fin__gte=maintenant - datetime.timedelta(hours=6))
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            presents = InscriptionPoste.objects.filter(statut=StatutInscriptionPoste.PRESENT, **du_jour).values('utilisateur_id')
            return qs.filter(Q(utilisateur__teams__isnull=False) | Q(utilisateur_id__in=presents)).distinct()
        en_cours = Mission.objects.filter(statut=Mission.Statut.EN_COURS, crise__isnull=False)
        mes_crises = en_cours.filter(Q(equipes__members=moi) | Q(equipes__leader=moi) | Q(equipes__regulateur=moi)).values('crise_id')
        equipes_de_mes_crises = en_cours.filter(crise_id__in=mes_crises).values('equipes')
        mes_manifestations = InscriptionPoste.objects.filter(utilisateur=moi, statut__in=mf.ACTIVES, **du_jour).values('poste__manifestation_id')
        presents = InscriptionPoste.objects.filter(
            poste__manifestation_id__in=mes_manifestations, statut=StatutInscriptionPoste.PRESENT).values('utilisateur_id')
        return qs.filter(
            Q(utilisateur__teams__members=moi) | Q(utilisateur__teams__in=equipes_de_mes_crises) | Q(utilisateur_id__in=presents)
        ).distinct()


def _contribue_au_dossier(user, dossier) -> bool:
    """Qui peut commenter un dossier et y verser une photo : ses participants, et les membres
    ACTUELS de l'équipe qui en a la charge.

    Jusqu'au 14/11/2026 seuls les participants le pouvaient, et la liste des participants est
    figée à l'affectation du dossier (`populate_dossier_participants_and_notify`). Un
    intervenant entré dans l'équipe le lendemain pouvait donc LIRE les photos du dossier
    (`check_document_access` regarde l'équipe) mais ni en ajouter ni commenter : sur le
    terrain, c'est celui qui est devant la maison qui doit pouvoir photographier."""
    if dossier is None or not user.is_authenticated:
        return False
    equipe = dossier.equipe
    if equipe is not None and (
        user.id in (equipe.leader_id, equipe.regulateur_id)
        or equipe.members.filter(id=user.id).exists()
    ):
        return True
    return dossier.participants.filter(utilisateur=user).exists()


def _exiger_auteur(request, auteur_id):
    """Un commentaire ou une photo ne se modifie ou ne s'efface que par son auteur, ou par
    l'autorité locale et l'administrateur à qui le dossier est visible (22/12/2026)."""
    if auteur_id == request.user.id or get_effective_role(request) in (
            UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY):
        return
    raise PermissionDenied("Seul son auteur, ou la collectivité, peut le modifier ou le supprimer.")


def _dossiers_consultables(request):
    """Les dossiers dont un compte institutionnel lit les commentaires, photos et chronologie :
    ceux de sa zone, ceux de ses équipes, ceux des crises que sa collectivité pilote. Le même
    périmètre que l'ouverture d'un dossier (role_crise.peut_voir_dossier), en requête."""
    from . import role_crise
    environment = get_active_environment(request)
    base = Dossier._base_manager.filter(environment=environment)
    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return base
    vue = DossierViewSet(request=request, action='list')
    miennes = role_crise.institutions_de(request)
    # En une requête : les crises qu'il a ouvertes, ou qu'une de ses collectivités pilote.
    publiques = [i.pk for i in Institution.objects.filter(pk__in=miennes).select_related('type')
                 if _institution_est_publique(i)]
    crises = Crisis.objects.filter(environment=environment).filter(
        Q(author=request.user)
        | Q(pk__in=ImplicationInstitution.objects.filter(
            institution_id__in=publiques, actif=True, renfort=False,
            statut=StatutImplication.VALIDEE).values('crise_id'))).values('pk')
    return base.filter(
        Q(pk__in=vue._dans_la_zone(environment).values('pk'))
        | Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes)
        | Q(crise_id__in=crises))


def _dossier_de_l_objet(vue):
    """Le dossier du commentaire ou de la photo désigné par l'URL, pour les routes de détail."""
    pk = vue.kwargs.get('pk') if getattr(vue, 'kwargs', None) else None
    if not pk:
        return None
    try:
        return vue.queryset.model.objects.filter(pk=pk).values_list('dossier_id', flat=True).first()
    except (DjangoValidationError, ValueError):
        return None


def _q_contenu_des_dossiers(request, prefixe="dossier", dossier_vise=None):
    """Commentaires, photos et chronologie visibles par l'appelant. Un dossier précis (`?dossier=`,
    ou celui de l'objet ouvert) est vérifié avec la règle exacte d'ouverture d'un dossier."""
    visible = _q_dossiers_ou_je_contribue(request.user, f"{prefixe}__")
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return visible
    visible |= Q(**{f"{prefixe}__in": _dossiers_consultables(request).values('pk')})
    demande = dossier_vise or (request.query_params.get('dossier') if hasattr(request, 'query_params') else None)
    if demande:
        try:
            dossier = Dossier.objects.filter(pk=demande, environment=get_active_environment(request)).first()
        except (DjangoValidationError, ValueError):
            dossier = None
        if dossier is not None and _voit_le_dossier(request, dossier):
            visible |= Q(**{prefixe: dossier})
    return visible


def _voit_le_dossier(request, dossier) -> bool:
    from . import role_crise
    vue = DossierViewSet(request=request, action='list')
    return role_crise.peut_voir_dossier(
        request, dossier, lambda: vue._dans_la_zone(dossier.environment).filter(pk=dossier.pk).exists())


def _peut_contribuer_au_dossier(request, dossier) -> bool:
    if _contribue_au_dossier(request.user, dossier):
        return True
    return get_effective_role(request) in INSTITUTIONAL_TYPES and _voit_le_dossier(request, dossier)


def _habitations_de_ma_zone(request):
    # Habitation ne porte que sa commune : même traduction que les signalements.
    return filter_queryset_to_viewer_zone(
        request, Habitation.objects.filter(environment=get_active_environment(request)),
        resolver=_information_zone_resolver).values('pk')


def _peut_joindre_un_document(request, objet, modele) -> bool:
    """Joindre une pièce à une demande ou à une offre : son auteur, une équipe qui s'en occupe,
    une structure qui la suit dans sa zone."""
    user = request.user
    environment = get_active_environment(request)
    if objet.environment != environment:
        return False
    if objet.author_id == user.id or administre(request, objet):
        return True
    if modele.objects.filter(pk=objet.pk).filter(
            Q(assigned_teams__members=user) | Q(assigned_teams__leader=user)).exists():
        return True
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return False
    if modele is Request:
        suivies = filter_queryset_to_viewer_zone(request, Request.objects.filter(environment=environment))
    else:
        suivies = filter_queryset_to_viewer_zone(
            request, offres_visibles(request, Offer.objects.filter(environment=environment)))
    return suivies.filter(pk=objet.pk).exists()


def _q_documents_de_ma_zone(request, environment):
    from . import role_crise
    return (
        Q(habitation__in=_habitations_de_ma_zone(request))
        | Q(demande__in=filter_queryset_to_viewer_zone(
            request, Request.objects.filter(environment=environment)).values('pk'))
        | Q(offre__in=filter_queryset_to_viewer_zone(
            request, offres_visibles(request, Offer.objects.filter(environment=environment))).values('pk'))
        | Q(offre__assigned_teams__institution_id__in=role_crise.institutions_de(request))
        | Q(bien__in=_biens_visibles(request, BienSinistre.objects.filter(environment=environment)).values('pk'))
    )


def _q_dossiers_ou_je_contribue(user, prefixe="dossier__"):
    """Le même périmètre que `_contribue_au_dossier`, en filtre de requête."""
    return (
        Q(**{f"{prefixe}participants__utilisateur": user})
        | Q(**{f"{prefixe}equipe__members": user})
        | Q(**{f"{prefixe}equipe__leader": user})
        | Q(**{f"{prefixe}equipe__regulateur": user})
    )


def _biens_visibles(request, queryset):
    """Les biens sinistrés que l'appelant gère : ceux que sa collectivité a relevés, et ceux de
    sa commune. L'administrateur voit ceux de l'institution qu'il regarde, ou tous."""
    from .perimetre_admin import institutions_visibles

    visibles = institutions_visibles(request)
    if visibles is None:
        return queryset
    communes = [c for c in Institution.objects.filter(pk__in=visibles).values_list("commune_code", flat=True) if c]
    return queryset.filter(Q(institution_id__in=visibles) | Q(commune_code__in=communes))


def _voit_le_bien(request, bien) -> bool:
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return False
    return _biens_visibles(request, BienSinistre.objects.filter(pk=bien.pk)).exists()


class BienSinistreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Biens sinistrés autres que les habitations (voir BienSinistre.__doc__) : véhicules,
    bateaux, hangars, matériel. Réservé aux acteurs institutionnels -- on y trouve des
    immatriculations et des coordonnées de propriétaires. Chacun gère ceux de sa collectivité
    et de sa commune."""

    queryset = BienSinistre.objects.select_related("crise", "institution", "cree_par").all()
    serializer_class = BienSinistreSerializer
    permission_classes = [IsInstitutionalActor]
    filterset_fields = ["crise", "type_bien", "statut_evaluation"]

    def get_queryset(self):
        return _biens_visibles(self.request, super().get_queryset())

    def perform_create(self, serializer):
        from .perimetre_admin import institution_regardee

        crise = serializer.validated_data.get("crise")
        if crise is not None and crise.end_date is not None:
            raise ValidationError({"crise": "Cette crise est close : on n'y ajoute plus de bien sinistré."})
        institution = institution_regardee(self.request)
        bien = serializer.save(environment=get_active_environment(self.request), institution=institution, cree_par=self.request.user)
        # La commune : celle du point relevé, à défaut celle de la collectivité qui relève.
        commune = commune_code_from_point(bien.location) if bien.location else None
        bien.commune_code = commune or getattr(institution, "commune_code", None)
        if bien.statut_evaluation in StatutEvaluationHabitation.avec_degats() and not bien.nature_degats:
            from .models import NatureDegatsHabitation
            bien.nature_degats = NatureDegatsHabitation.pour_la_crise(bien.crise)
        bien.save(update_fields=["commune_code", "nature_degats"])
        audit_log(request=self.request, action_code="CREATION", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Bien sinistré relevé : {bien.get_type_bien_display()} — {bien.designation}")

    def perform_update(self, serializer):
        bien = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Bien sinistré modifié : {bien.designation}")

    def perform_destroy(self, instance):
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="BienSinistre", objet_id=instance.id, crise=instance.crise,
                  commentaire=f"Bien sinistré supprimé : {instance.designation}")
        for document in instance.documents.all():      # les fichiers, pas seulement les lignes
            document.fichier.delete(save=False)
        instance.delete()

    def _rapport(self, request, bien):
        from . import rapports_pdf

        resume = rapports_pdf.bien_resume(bien, _nommer_pour(request))
        pdf = rapports_pdf.generer("bien", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "bien", bien.id, pdf, crise=bien.crise)
        return pdf, resume

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/biens-sinistres/<id>/rapport/ -- le dossier du bien en PDF, à remettre à son
        propriétaire : ce que c'est, où il était, la cause et l'état du dommage, les photos."""
        bien = self.get_object()
        pdf, resume = self._rapport(request, bien)
        audit_log(request=request, action_code="EXPORT", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Rapport du bien sinistré « {bien.designation} » édité ({len(resume['photos'])} photo(s))")
        return _reponse_pdf(pdf, "rapport-bien-sinistre")

    @action(detail=True, methods=["post"], url_path="envoyer-au-proprietaire")
    def envoyer_au_proprietaire(self, request, pk=None):
        """POST /api/biens-sinistres/<id>/envoyer-au-proprietaire/ -- envoie le rapport du bien,
        en pièce jointe, à l'adresse du propriétaire enregistrée sur la fiche (et à aucune autre)."""
        from . import cloture_crise
        from .audit import send_mail_with_attachment_logged

        bien = self.get_object()
        adresse = (bien.proprietaire_email or "").strip()
        if not adresse:
            return Response({"error": "Renseignez d'abord le courriel du propriétaire sur la fiche."}, status=status.HTTP_400_BAD_REQUEST)
        pdf, _resume = self._rapport(request, bien)
        collectivite = bien.institution.nom if bien.institution_id else "la collectivité"
        send_mail_with_attachment_logged(
            request, f"Rapport de constat — {bien.designation}",
            f"Bonjour,\n\nVous trouverez en pièce jointe le rapport établi par {collectivite} sur votre bien "
            f"({bien.get_type_bien_display().lower()} : {bien.designation}), à la suite de « {bien.crise.name} ».\n\n"
            "Il reprend ce qui a été constaté et les photos : vous pouvez le joindre à votre déclaration de sinistre. "
            "Il ne vaut pas expertise.\n",
            None, [adresse], "rapport-bien-sinistre.pdf", pdf, "application/pdf")
        bien.rapport_envoye_le = timezone.now()
        bien.save(update_fields=["rapport_envoye_le"])
        return Response({**self.get_serializer(bien).data, "envoye_a": cloture_crise.masquer(adresse)})


class DocumentViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):

    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    filterset_fields = ['dossier', 'habitation', 'demande', 'offre', 'bien', 'pret', 'moment_pret']

    def get_queryset(self):

        user = self.request.user
        environment = get_active_environment(self.request)

        if not user.is_authenticated:
            return Document.objects.none()

        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return Document.objects.filter(environment=environment)

        habitations_rattachees = RattachementHabitation.objects.filter(
            utilisateur=user, statut=StatutRattachementHabitation.ACCEPTE,
        ).values_list('habitation_id', flat=True)

        # Les photos d'un prêt de matériel se voient dans l'institution qui tient le prêt.
        mes_prets = Q(pk__in=[])
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            mes_prets = Q(pret__institution_id__in=institutions_visibles(self.request) or [])
            # Demandes, offres, biens et habitations de ma zone (22/12/2026) : une autorité locale
            # voyait jusque-là tous les documents de la plateforme.
            mes_prets |= _q_documents_de_ma_zone(self.request, environment)

        return Document.objects.filter(
            Q(auteur=user)
            | _q_contenu_des_dossiers(self.request, dossier_vise=_dossier_de_l_objet(self))
            | Q(habitation_id__in=habitations_rattachees)
            | mes_prets,
            environment=environment,
        ).distinct()

    def perform_create(self, serializer):

        user = self.request.user
        dossier = serializer.validated_data.get('dossier')
        if dossier and not _peut_contribuer_au_dossier(self.request, dossier):
            raise PermissionDenied("Vous n'êtes pas participant de ce dossier.")

        habitation = serializer.validated_data.get('habitation')
        if habitation:
            from .habitations import institution_accede_commune
            accede = institution_accede_commune(self.request, habitation.commune_code) or (
                RattachementHabitation.objects.filter(
                    habitation=habitation, utilisateur=user, statut=StatutRattachementHabitation.ACCEPTE,
                ).exists()
            )
            if not accede:
                raise PermissionDenied("Vous n'avez pas accès à cette habitation.")

        bien = serializer.validated_data.get('bien')
        if bien and not _voit_le_bien(self.request, bien):
            raise PermissionDenied("Vous n'avez pas accès à ce bien sinistré.")

        # Une demande ou une offre ne reçoit de pièce que de son auteur, d'une équipe qui s'en
        # occupe ou d'une structure qui la suit (22/12/2026 : tout compte glissait une « photo »
        # dans la fiche d'autrui, lue ensuite par la mairie).
        for champ, modele in (('demande', Request), ('offre', Offer)):
            objet = serializer.validated_data.get(champ)
            if objet is not None and not _peut_joindre_un_document(self.request, objet, modele):
                raise PermissionDenied(f"Vous ne pouvez pas joindre de document à cette {champ}.")

        pret = serializer.validated_data.get('pret')
        if pret:
            visibles = institutions_visibles(self.request)
            if get_effective_role(self.request) not in INSTITUTIONAL_TYPES or (visibles is not None and pret.institution_id not in visibles):
                raise PermissionDenied("Vous n'avez pas accès à ce prêt.")
            if serializer.validated_data.get('moment_pret') not in ("DEPART", "RETOUR"):
                raise ValidationError({"moment_pret": "Indiquez si la photo montre l'état au départ (DEPART) ou au retour (RETOUR)."})

        document = serializer.save(auteur=user, environment=get_active_environment(self.request))

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Document",
            objet_id=document.id,
            crise=(
                document.dossier.crise
                if document.dossier
                else None
            ),
            commentaire="Création document"
        )

        try:

            with open(document.fichier.path, "rb") as f:

                sha256 = hashlib.sha256(
                    f.read()
                ).hexdigest()

            document.sha256 = sha256

            document.metadata_publiques, document.metadata_privees = (
                extract_exif_metadata(
                    document.fichier.path
                )
            )

            document.save()

        except Exception as e:
            print("DOCUMENT ERROR:", e)

        if document.dossier:

            DossierHistorique.objects.create(
                dossier=document.dossier,
                auteur=document.auteur,
                evenement="Document ajouté",
                commentaire=document.commentaire or "",
                environment=document.environment,
            )

        if document.dossier:

            participants = (
                document.dossier
                .participants
                .all()
            )

            for participant in participants:

                if (
                    participant.utilisateur_id ==
                    document.auteur_id
                ):
                    continue

                Notification.objects.create(
                    utilisateur=participant.utilisateur,
                    dossier=document.dossier,
                    titre="Nouvelle photo",
                    message=document.commentaire or "",
                    environment=document.environment,
                )

    def check_document_access(
        self,
        request,
        document
    ):

        user = request.user

        if not user.is_authenticated:
            return False
        # Les mêmes règles que la liste, en un seul endroit (22/12/2026).
        return self.get_queryset().filter(pk=document.pk).exists()

    def perform_update(self, serializer):
        _exiger_auteur(self.request, serializer.instance.auteur_id)
        instance = serializer.instance
        # Le rattachement est contrôlé à la création : il ne se déplace pas ensuite.
        serializer.save(**{c: getattr(instance, c) for c in
                           ('dossier', 'habitation', 'demande', 'offre', 'bien', 'pret')})

    def perform_destroy(self, instance):
        _exiger_auteur(self.request, instance.auteur_id)
        instance.delete()

    @action(
        detail=True,
        methods=["get"]
    )
    def download(self, request, pk=None):

        document = drf_get_object_or_404(
            Document, pk=pk, environment=get_active_environment(request))

        if not self.check_document_access(
            request,
            document
        ):

            audit_log(
                request=request,
                action_code="TELECHARGEMENT",
                objet_type="Document",
                objet_id=document.id,
                commentaire="Accès refusé",
                succes=False
            )

            return Response(
                status=403
            )

        audit_log(
            request=request,
            action_code="TELECHARGEMENT",
            objet_type="Document",
            objet_id=document.id,
            crise=(
                document.dossier.crise
                if document.dossier
                else None
            ),
            commentaire=(
                f"Téléchargement document "
                f"{document.id}"
            )
        )

        return FileResponse(
            open(
                document.fichier.path,
                "rb"
            ),
            as_attachment=True
        )

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(self, request, pk=None):

        document = drf_get_object_or_404(
            Document, pk=pk, environment=get_active_environment(request))

        if not self.check_document_access(
            request,
            document
        ):
            return Response(
                status=403
            )

        return FileResponse(
            open(document.fichier.path, "rb")
        )

class DossierCommentaireViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):

    queryset = DossierCommentaire.objects.all()
    serializer_class = DossierCommentaireSerializer
    # Sans ce filtre, lire le fil d'UN dossier rapatriait les commentaires de tous.
    filterset_fields = ['dossier']

    def get_queryset(self):
        user = self.request.user
        environment = get_active_environment(self.request)
        if not user.is_authenticated:
            return DossierCommentaire.objects.none()
        return DossierCommentaire.objects.filter(
            _q_contenu_des_dossiers(self.request, dossier_vise=_dossier_de_l_objet(self)), environment=environment
        ).distinct()

    def perform_update(self, serializer):
        _exiger_auteur(self.request, serializer.instance.auteur_id)
        serializer.save(dossier=serializer.instance.dossier)

    def perform_destroy(self, instance):
        _exiger_auteur(self.request, instance.auteur_id)
        instance.delete()

    def perform_create(self, serializer):

        user = self.request.user
        dossier = serializer.validated_data.get('dossier')
        if dossier and not _peut_contribuer_au_dossier(self.request, dossier):
            raise PermissionDenied("Vous n'êtes pas participant de ce dossier.")

        commentaire = serializer.save(auteur=user, environment=get_active_environment(self.request))

        DossierHistorique.objects.create(
            dossier=commentaire.dossier,
            auteur=commentaire.auteur,
            evenement="Commentaire ajouté",
            commentaire=commentaire.commentaire,
            environment=commentaire.environment,
        )

        participants = (
            commentaire.dossier
            .participants
            .all()
        )

        for participant in participants:

            if (
                participant.utilisateur_id ==
                commentaire.auteur_id
            ):
                continue

            Notification.objects.create(
                utilisateur=participant.utilisateur,
                dossier=commentaire.dossier,
                titre="Nouveau commentaire",
                message=commentaire.commentaire[:250],
                environment=commentaire.environment,
            )


class DossierHistoriqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """La chronologie d'un dossier, écrite par le serveur seul. Tout compte connecté la lisait, la
    réécrivait et l'effaçait, pour tous les dossiers, jusqu'au 22/12/2026."""
    queryset = DossierHistorique.objects.all()
    serializer_class = DossierHistoriqueSerializer
    filterset_fields = ['dossier', 'dossier__equipe']

    def get_queryset(self):
        return super().get_queryset().filter(_q_contenu_des_dossiers(self.request)).distinct()


def _peut_emettre_demande_mobilisation(request, institution) -> bool:
    """Restreint aux rôles responsable/régulateur de l'institution émettrice (décision du
    2026-09-19, plus étroit que IsInstitutionalActor seul) — une demande formelle adressée à
    une autre personne/institution n'est pas un geste anodin, contrairement à la plupart des
    actions courantes de ce projet."""
    if administre(request, institution):
        return True
    if institution is None:
        return False
    return AffectationRoleOperationnel.objects.filter(
        utilisateur=request.user, institution=institution,
        role__code__in=["RESPONSABLE", "REGULATEUR"], actif=True,
        environment__in=_zones_des_roles(request),
    ).exists()


class DemandeMobilisationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Voir DemandeMobilisation.__doc__. Émission restreinte aux rôles responsable/régulateur de
    l'institution émettrice (_peut_emettre_demande_mobilisation) ; visible par l'institution
    émettrice, l'institution cible, l'utilisateur cible lui-même, ou un administrateur — jamais
    par une institution tierce sans lien avec cette demande."""

    queryset = DemandeMobilisation.objects.select_related(
        'crise', 'institution_emettrice', 'emetteur', 'cible_utilisateur', 'cible_institution',
        'cible_offre', 'point_operationnel',
    ).order_by('-date_creation')
    serializer_class = DemandeMobilisationSerializer
    permission_classes = [IsInstitutionalActor]
    # Ni modification ni suppression (22/12/2026) : l'institution visée pouvait réécrire
    # l'émettrice, et le QR public annonçait « attestation valide » au nom d'une autre autorité.
    # Une demande se révoque (action `revoquer`).
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions_ids = institutions_visibles(self.request)
        return qs.filter(
            Q(institution_emettrice_id__in=mes_institutions_ids)
            | Q(cible_institution_id__in=mes_institutions_ids)
            | Q(cible_utilisateur=self.request.user)
        )

    def perform_create(self, serializer):
        institution = serializer.validated_data.get('institution_emettrice')
        if not _peut_emettre_demande_mobilisation(self.request, institution):
            raise PermissionDenied(
                "Seul un responsable ou un régulateur de l'institution émettrice peut créer "
                "une demande de mobilisation."
            )
        # Une association n'est sollicitée que dans son étendue d'intervention (26/11/2026) : la
        # commune de l'émettrice, ou l'une de celles de la crise, doit y être.
        cible = serializer.validated_data.get('cible_institution')
        if cible is not None:
            from . import adhesion_association
            if adhesion_association.soumise_a_l_etendue(cible) and not (
                    adhesion_association.commune_dans_etendue(cible, getattr(institution, 'commune_code', None))
                    or adhesion_association.crise_dans_etendue(cible, serializer.validated_data.get('crise'))):
                raise ValidationError({"cible": adhesion_association.message_hors_etendue(cible)})
        # On ne mobilise que quelqu'un, ou une offre, que l'on voit déjà (22/12/2026) : la
        # réponse rend le nom et l'adresse de la cible, et lui écrit au nom de l'institution.
        crise_demande = serializer.validated_data.get('crise')
        if crise_demande is not None and crise_demande.environment != get_active_environment(self.request):
            raise ValidationError({"crise": "Cette crise n'appartient pas à la zone où vous travaillez."})
        personne = serializer.validated_data.get('cible_utilisateur')
        if personne is not None and not _peut_voir_intervenant(self.request, personne):
            raise ValidationError({"cible_utilisateur": (
                "Cette personne n'est ni de votre institution, ni de vos équipes, ni engagée sur "
                "une de vos crises.")})
        offre_visee = serializer.validated_data.get('cible_offre')
        if offre_visee is not None and (
                offre_visee.environment != get_active_environment(self.request)
                or not institution_agit_sur(self.request, offre_visee)):
            raise ValidationError({"cible_offre": "Cette offre n'est pas dans votre périmètre."})
        demande = serializer.save(
            emetteur=self.request.user,
            jeton_verification=secrets.token_urlsafe(32),
            environment=get_active_environment(self.request),
        )
        cible_nom = self.get_serializer(demande).data.get('cible_nom') or '(cible non identifiée)'
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DemandeMobilisation",
            objet_id=demande.id, crise=demande.crise,
            commentaire=f"{institution.nom} demande à {cible_nom} de "
                        f"{demande.get_type_demande_display().lower()} (crise : {demande.crise.name}).",
        )
        if demande.cible_utilisateur_id:
            message = f"{institution.nom} vous demande de {demande.get_type_demande_display().lower()}"
            if demande.lieu_texte:
                message += f" — {demande.lieu_texte}"
            if demande.motif:
                message += f" ({demande.motif})"
            Notification.objects.create(
                utilisateur=demande.cible_utilisateur, crise=demande.crise,
                titre="Demande de mobilisation", message=message,
                environment=get_active_environment(self.request),
            )

    @action(detail=True, methods=['post'])
    def revoquer(self, request, pk=None):
        """Une demande révoquée n'est jamais supprimée (trace conservée pour la main courante),
        seul son statut change — idempotent, une révocation répétée ne réécrit pas
        date_revocation."""
        demande = self.get_object()
        if not _peut_emettre_demande_mobilisation(request, demande.institution_emettrice):
            return Response(
                {"error": "Seul un responsable ou un régulateur de l'institution émettrice peut révoquer cette demande."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if demande.statut != StatutDemandeMobilisation.REVOQUEE:
            demande.statut = StatutDemandeMobilisation.REVOQUEE
            demande.date_revocation = timezone.now()
            demande.save(update_fields=['statut', 'date_revocation'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="DemandeMobilisation",
                objet_id=demande.id, crise=demande.crise, commentaire="Demande de mobilisation révoquée.",
            )
        return Response(self.get_serializer(demande).data)

    @action(detail=True, methods=['get'])
    def attestation(self, request, pk=None):
        """L'attestation PDF, rendue à l'écran plutôt qu'envoyée par mail.

        Demande de Sylvain du 11/11/2026 : « un bouton preview pour voir le pdf généré ». Il
        n'existait que `envoyer-attestation`, qui l'expédie — donc la seule façon de voir à quoi
        ressemblait le document était de se l'envoyer à soi-même, ou de l'envoyer au
        destinataire pour s'en apercevoir après.

        `Content-Disposition: inline` : le navigateur l'affiche dans son lecteur au lieu de le
        déposer dans les téléchargements. C'est ce qui fait la différence entre une
        prévisualisation et un fichier de plus sur le bureau.

        **Rien n'est stocké.** Le PDF est reconstruit à chaque appel depuis les données
        actuelles, statut inclus : un PDF figé en cache afficherait « active » après une
        révocation.

        `base_url = settings.SERVER_URL` et jamais l'hôte de la requête : le QR doit pointer
        vers la même adresse quel que soit l'endroit d'où l'attestation est émise.
        """
        from .attestation_mobilisation import generer_pdf_demande_mobilisation

        demande = self.get_object()
        pdf = generer_pdf_demande_mobilisation(demande, settings.SERVER_URL)

        # `TELECHARGEMENT` et non un code inventé : la table des actions de main courante est
        # semée par migration, et `audit_log` AVALE un code absent en journalisant une erreur
        # — l'acte aurait donc lieu sans laisser de trace. Savoir qui a sorti l'attestation de
        # quelqu'un fait partie de la traçabilité de la mobilisation.
        audit_log(
            request=request, action_code="TELECHARGEMENT", objet_type="DemandeMobilisation",
            objet_id=demande.id, crise=demande.crise,
            commentaire="Attestation de mobilisation prévisualisée.",
        )

        reponse = HttpResponse(pdf, content_type="application/pdf")
        reponse['Content-Disposition'] = (
            f'inline; filename="attestation-mobilisation-{str(demande.id)[:8]}.pdf"'
        )
        return reponse

    @action(detail=False, methods=['get'])
    def extraction(self, request):
        """Toutes les mobilisations d'une crise pour une institution, en CSV.

        Demande de Sylvain du 11/11/2026 : « un extract de toutes les mobilisations de la crise
        pour l'institution donnée ». C'est le document qu'on sort pour un retour d'expérience,
        un contrôle, ou simplement pour savoir qui a été engagé et où.

        `institution` est **l'institution émettrice**, et le filtre s'applique PAR-DESSUS le
        cloisonnement de `get_queryset` : on ne peut pas extraire les mobilisations d'une
        institution dont on n'est pas membre, même en passant son identifiant.

        Séparateur `;` et nombres à la française : ces fichiers s'ouvrent dans Excel configuré
        en français, où la virgule est un séparateur décimal — un CSV à la virgule y arrive sur
        une seule colonne.
        """
        crise_id = request.query_params.get('crise')
        if not crise_id:
            return Response({"error": "Paramètre `crise` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise inconnue."}, status=status.HTTP_404_NOT_FOUND)

        lignes = self.get_queryset().filter(crise=crise)
        institution_id = request.query_params.get('institution')
        if institution_id:
            lignes = lignes.filter(institution_emettrice_id=institution_id)
        lignes = list(lignes)

        sortie = io.StringIO()
        ecrivain = _CsvSansFormule(sortie, delimiter=';')
        ecrivain.writerow([
            "Référence", "Émise le", "Autorité émettrice", "Émetteur", "Nature",
            "Destinataire", "Type de destinataire", "Immatriculation", "Point de rendez-vous",
            "Adresse", "Latitude", "Longitude", "Équipe", "Mission", "Motif", "Statut",
            "Révoquée le", "Lien de vérification",
        ])

        from .attestation_mobilisation import (
            immatriculation_cible, nom_cible, url_verification,
        )

        for d in sorted(lignes, key=lambda x: x.date_creation):
            point = d.point_operationnel
            equipe = point.equipe if point is not None else None
            if d.cible_utilisateur_id:
                genre_cible = "Personne"
            elif d.cible_institution_id:
                genre_cible = "Institution"
            elif d.cible_offre_id:
                genre_cible = "Ressource (offre d'aide)"
            else:
                genre_cible = ""
            ecrivain.writerow([
                str(d.id)[:8].upper(),
                timezone.localtime(d.date_creation).strftime('%d/%m/%Y %H:%M'),
                d.institution_emettrice.nom,
                nom_affichable(d.emetteur, request) if d.emetteur_id else '',
                d.get_type_demande_display(),
                nom_cible(d),
                genre_cible,
                immatriculation_cible(d) or '',
                point.nom if point is not None else '',
                (point.adresse or '') if point is not None else (d.lieu_texte or ''),
                f"{point.location.y:.6f}" if point is not None and point.location else '',
                f"{point.location.x:.6f}" if point is not None and point.location else '',
                equipe.name if equipe is not None else '',
                equipe.mission_active.titre
                if equipe is not None and equipe.mission_active_id else '',
                d.motif or '',
                d.get_statut_display(),
                timezone.localtime(d.date_revocation).strftime('%d/%m/%Y %H:%M')
                if d.date_revocation else '',
                # Le lien plutôt que le jeton nu : collé dans un navigateur, il donne le
                # statut à jour — ce qu'un CSV, lui, ne saura jamais dire.
                url_verification(d, settings.SERVER_URL) if d.jeton_verification else '',
            ])

        # `exposition=EXPORT` : la main courante distingue une consultation d'un export, qui
        # sort les données du périmètre de la plateforme.
        audit_log(
            request=request, action_code="EXPORT", objet_type="DemandeMobilisation",
            objet_id=None, crise=crise, exposition=AuditLog.Exposition.EXPORT,
            objets_ids=[d.id for d in lignes],
            commentaire=f"Export CSV des demandes de mobilisation de la crise "
                        f"« {crise.name} » : {len(lignes)} ligne(s)",
        )

        reponse = HttpResponse(sortie.getvalue(), content_type="text/csv; charset=utf-8")
        reponse['Content-Disposition'] = (
            f'attachment; filename="mobilisations-{timezone.localdate():%Y%m%d}.csv"'
        )
        return reponse

    @action(detail=True, methods=['post'], url_path='envoyer-attestation')
    def envoyer_attestation(self, request, pk=None):
        """Génère l'attestation PDF (avec QR code de vérification, voir
        core/attestation_mobilisation.py) et l'envoie par email à l'adresse connue de la cible.
        `base_url` = settings.SERVER_URL (le domaine public assista-crise.fr), jamais l'hôte de
        la requête qui a déclenché l'envoi — demande explicite du 2026-09-21 : le QR doit
        toujours pointer vers la même adresse, quel que soit l'endroit (.113/.114) d'où
        l'attestation est émise, même avant que ce domaine ne résolve publiquement."""
        from .attestation_mobilisation import email_cible, generer_pdf_demande_mobilisation

        demande = self.get_object()
        if not _peut_emettre_demande_mobilisation(request, demande.institution_emettrice):
            return Response(
                {"error": "Seul un responsable ou un régulateur de l'institution émettrice peut envoyer cette attestation."},
                status=status.HTTP_403_FORBIDDEN,
            )

        destinataire = email_cible(demande)
        if not destinataire:
            return Response(
                {"error": "Aucune adresse email connue pour le destinataire de cette demande."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pdf_bytes = generer_pdf_demande_mobilisation(demande, settings.SERVER_URL)
        message = (
            f"Bonjour,\n\n"
            f"{demande.institution_emettrice.nom} vous adresse une demande de mobilisation "
            f"dans le cadre de la crise « {demande.crise.name} » — voir l'attestation ci-jointe.\n\n"
            f"Cordialement,\n{demande.institution_emettrice.nom}"
        )
        # Par le chemin qui garde les envois de formation chez leur auteur : un exercice
        # écrivait à une vraie personne (22/12/2026).
        send_mail_env_aware(
            request, subject=f"Attestation de mobilisation — {demande.crise.name}", message=message,
            from_email=None, recipient_list=[destinataire],
            pieces_jointes=[("attestation_mobilisation.pdf", pdf_bytes, "application/pdf")],
        )
        if demande.environment == Environment.DEMO:
            destinataire = request.user.email
        return Response({"envoye_a": destinataire})


def verdict_mobilisation(demande, complet: bool) -> dict:
    """Le verdict d'une attestation, en deux niveaux de détail.

    **Une seule fonction pour les deux sorties** (page HTML publique et JSON de l'application) :
    deux listes de champs écrites séparément finiraient par diverger, et celle qui se
    tromperait serait la publique — c'est-à-dire la fuite.

    `complet=False` **retire le nom du destinataire et le lieu de rendez-vous**. Resserrage du
    11/11/2026 : jusque-là la page publique les affichait, donc un QR code ramassé par terre
    disait qui avait été mobilisé et où. L'authenticité, elle, reste vérifiable sans compte —
    c'est la raison d'être de cette page, et une autorité extérieure qui contrôle un document
    n'a pas besoin de savoir le nom de la personne qu'elle a devant elle : elle le lit sur
    l'attestation qu'elle tient.
    """
    from .attestation_mobilisation import nom_cible
    from .models import StatutDemandeMobilisation

    valide = demande.statut == StatutDemandeMobilisation.ACTIVE
    donnees = {
        "valide": valide,
        "connue": True,
        "motif": "Attestation valide." if valide else "Cette attestation a été révoquée.",
        "complet": complet,
        "statut": demande.statut,
        "statut_libelle": demande.get_statut_display(),
        "reference": str(demande.id)[:8].upper(),
        "institution_emettrice": demande.institution_emettrice.nom,
        "crise": demande.crise.name,
        "nature": demande.get_type_demande_display(),
        "date_creation": demande.date_creation,
        "date_revocation": demande.date_revocation,
        # Une attestation née en zone de formation le dit partout où elle se vérifie.
        "exercice": demande.environment == Environment.DEMO,
    }
    if donnees["exercice"]:
        donnees["motif"] = "Exercice : cette attestation n'a aucune valeur réelle."
    if complet:
        donnees["destinataire"] = nom_cible(demande)
        donnees["lieu"] = (demande.point_operationnel.nom
                           if demande.point_operationnel_id
                           else (demande.lieu_texte or ""))
    return donnees


class VerifierDemandeMobilisationView(APIView):
    """Page de vérification publique (pointée par le QR code de l'attestation, voir
    core/attestation_mobilisation.py) — AUCUNE authentification requise, c'est justement le
    point : un gendarme qui scanne le QR n'a pas de compte sur la plateforme. Retourne une page
    HTML minimale plutôt que du JSON brut (lisible directement sur l'écran d'un téléphone après
    scan) et volontairement peu de données (jamais l'email/téléphone de la cible sur une page
    publique sans authentification) — juste de quoi confirmer l'authenticité et le statut à
    jour (une révocation survenue après l'émission du PDF doit être visible ici immédiatement,
    contrairement au PDF lui-même qui reste figé une fois envoyé)."""

    permission_classes = [AllowAny]

    def get(self, request, jeton):
        from .attestation_mobilisation import nom_cible

        demande = DemandeMobilisation.objects.select_related(
            'crise', 'institution_emettrice', 'point_operationnel',
        ).filter(jeton_verification_empreinte=empreinte_jeton(jeton)).first()

        if demande is None:
            html = (
                "<!doctype html><html lang='fr'><meta charset='utf-8'>"
                "<title>Vérification — introuvable</title>"
                "<body style='font-family:sans-serif;max-width:480px;margin:3rem auto;padding:0 1rem'>"
                "<h1 style='color:#b91c1c'>Jeton inconnu</h1>"
                "<p>Aucune attestation ne correspond à ce QR code.</p>"
                "</body></html>"
            )
            return HttpResponse(html, content_type="text/html; charset=utf-8", status=404)

        # Verdict RÉDUIT, toujours : cette page est servie par Django, qui ne voit pas le jeton
        # d'authentification de l'application (gardé côté navigateur). Elle ne peut donc pas
        # savoir si le lecteur est un membre connecté — et dans le doute, elle en dit le
        # moins. Le détail complet passe par la page de l'application, vers laquelle le lien
        # ci-dessous emmène en un geste.
        from django.utils.html import escape

        verdict = verdict_mobilisation(demande, complet=False)
        couleur = "#15803d" if verdict["valide"] else "#b91c1c"
        libelle_statut = ("ATTESTATION VALIDE" if verdict["valide"]
                          else "ATTESTATION RÉVOQUÉE")
        if verdict["exercice"]:
            couleur, libelle_statut = "#b45309", "EXERCICE — SANS VALEUR RÉELLE"
        # Le nom d'une institution ou d'une crise est un texte saisi : jamais tel quel dans la page.
        verdict["institution_emettrice"] = escape(verdict["institution_emettrice"])
        verdict["crise"] = escape(verdict["crise"])
        verdict["nature"] = escape(verdict["nature"])
        lien_application = (
            f"{settings.SERVER_URL.rstrip('/')}/verifier-mobilisation/"
            f"{demande.jeton_verification}"
        )

        html = f"""<!doctype html><html lang='fr'><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Vérification d'attestation</title>
<body style='font-family:sans-serif;max-width:480px;margin:2rem auto;padding:0 1rem;color:#1f2937'>
  <h1 style='color:{couleur};font-size:1.3rem'>{libelle_statut}</h1>
  <table style='width:100%;border-collapse:collapse;font-size:.95rem'>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Référence</td><td><strong>{verdict["reference"]}</strong></td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Autorité émettrice</td><td><strong>{verdict["institution_emettrice"]}</strong></td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Crise</td><td>{verdict["crise"]}</td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Nature</td><td>{verdict["nature"]}</td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Émise le</td><td>{heure_pour(demande.date_creation, institution=demande.institution_emettrice)}</td></tr>
  </table>
  <p style='font-size:.85rem;margin-top:1.5rem'>
    <a href='{lien_application}' style='color:#0d9488'>Vous êtes membre de la plateforme ?
    Ouvrir le détail dans l'application &rarr;</a>
  </p>
  <p style='color:#9ca3af;font-size:.78rem;margin-top:1.5rem'>
    Cette page confirme l'authenticité et le statut du document. Le nom du destinataire et le
    lieu de rendez-vous ne sont pas affichés ici : ils figurent sur l'attestation que vous
    avez entre les mains.
  </p>
  <p style='color:#9ca3af;font-size:.78rem'>
    Ceci n'est pas une réquisition légale au sens strict (article L. 2215-1 du CGCT) — une
    demande formelle tracée sur la plateforme Assista Crise.
  </p>
</body></html>"""
        reponse = HttpResponse(html, content_type="text/html; charset=utf-8")
        reponse["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        return reponse


class VerifierDemandeMobilisationJsonView(APIView):
    """Le même verdict que la page publique, en JSON — pour le scanner intégré à l'application.

    Demande de Sylvain du 11/11/2026 : « un bouton pour ouvrir l'appareil photo d'un téléphone,
    scanner un qrcode d'une demande de mobilisation, et que ça dise si la demande est validée ou
    non ». Le QR pointe vers la page HTML, qui est faite pour un gendarme sans compte ; un écran
    de l'application, lui, a besoin des mêmes faits sous forme de données pour les afficher
    dans son propre langage visuel.

    **Deux niveaux de détail, selon que l'appelant est connecté ou non** (voir
    `verdict_mobilisation`). Resserrage du 11/11/2026, à la demande de Sylvain : « plutôt que la
    page soit publique, on peut le rendre authentifié obligatoire ».

    - **connecté** : tout, destinataire et lieu de rendez-vous compris ;
    - **anonyme** : l'authenticité et le statut, sans le nom de la personne ni le lieu. Jusque-là
      la page publique les affichait, donc un QR ramassé par terre disait qui avait été mobilisé
      et où.

    L'endpoint reste `AllowAny` et non fermé, et c'est volontaire : une autorité extérieure qui
    contrôle un document doit pouvoir vérifier qu'il n'est pas faux. Elle n'a pas besoin du nom
    — elle le lit sur l'attestation qu'elle tient. Le fermer entièrement obligerait à réécrire
    le texte légal du PDF, qui annonce un document « vérifiable via le QR code ».

    Jamais le téléphone ni l'email de la cible, dans aucun des deux niveaux : ce sont des
    données de contact, et le jeton n'est pas une autorisation de les lire.

    **Jamais 404 sur un jeton inconnu, mais 200 avec `valide: false`.** Le scanner doit pouvoir
    distinguer « ce QR n'est pas des nôtres » d'une panne réseau, et un 404 se confond avec une
    erreur de route côté client. Le motif est explicite pour que l'écran puisse le dire.
    """

    permission_classes = [AllowAny]

    def get(self, request, jeton):
        from .attestation_mobilisation import nom_cible

        demande = DemandeMobilisation.objects.select_related(
            'crise', 'institution_emettrice', 'point_operationnel',
        ).filter(jeton_verification_empreinte=empreinte_jeton(jeton)).first()

        if demande is None:
            return Response({
                "valide": False,
                "connue": False,
                "motif": "Aucune attestation ne correspond à ce QR code.",
            })

        # Le détail complet pour un compte connecté, le verdict réduit sinon (voir
        # `verdict_mobilisation`). C'est le mécanisme demandé par Sylvain le 11/11/2026 :
        # l'appareil photo de l'iPhone ouvre l'URL, l'application réutilise la session en
        # place, et le contrôleur voit tout. Qui n'est pas connecté vérifie l'authenticité sans
        # apprendre qui a été mobilisé.
        connecte = bool(getattr(request.user, "is_authenticated", False))
        return Response(verdict_mobilisation(demande, complet=connecte))


def _notifier_lecteurs_et_createur_recherche(request, recherche, titre, message):
    """Notifie le créateur de la fiche et toute personne l'ayant consultée
    (RecherchePersonneLecture), sauf l'auteur de l'action — utilisé par retrouver/archiver
    (angles morts relevés en audit : jusqu'ici, seul l'historique interne était mis à jour)."""
    destinataires_ids = set(
        RecherchePersonneLecture.objects.filter(recherche=recherche)
        .values_list('utilisateur_id', flat=True)
    )
    if recherche.createur_id:
        destinataires_ids.add(recherche.createur_id)
    destinataires_ids.discard(request.user.id)
    for user_id in destinataires_ids:
        Notification.objects.create(
            utilisateur_id=user_id, titre=titre, message=message, environment=recherche.environment,
        )


class RecherchePersonneViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py

    # crise_nom déréférence crise (FK) ; dernier_commentaire/nb_photos_dernier_commentaire/
    # date_dernier_commentaire/etat_utilisateur touchent tous commentaires (reverse FK), voir
    # RecherchePersonneSerializer._dernier_commentaire (dédupliqué à 1 requête/fiche).
    queryset = (
        RecherchePersonne.objects
        .select_related('crise')
        .order_by("-date_creation")
    )

    serializer_class = (
        RecherchePersonneSerializer
    )

    # Historique : IsInstitutionalActor pour TOUT (y compris le dépôt), posé le 2026-09-18 pour
    # coller à la page RGPD ("réservé aux comptes institutionnels"). Revu le 08/10 : le DÉPÔT
    # d'une fiche (create) doit rester ouvert à tout compte authentifié -- un citoyen dont un
    # proche a disparu pendant une crise n'a aucune raison d'être rattaché à une institution
    # pour signaler sa disparition, c'est structurellement la même logique que Request/Offer/
    # Information (dépôt public). Seules la CONSULTATION du registre et sa gestion (liste,
    # détail, archiver, retrouver...) restent réservées aux acteurs institutionnels : c'est là
    # qu'est la donnée sensible sur un tiers (photo, description physique) qui a motivé le
    # correctif RGPD initial, pas le fait de signaler sa propre recherche.
    def get_permissions(self):
        if self.action == 'create':
            return [permissions.IsAuthenticated()]
        return [IsInstitutionalActor()]

    def _exiger_la_main(self, fiche, supprimer=False):
        """Réécrire ou supprimer une fiche : celui qui l'a créée, une institution de la crise
        (son gestionnaire pour supprimer), l'administrateur. « Retrouvée » et « archiver »
        restent ouverts à tout acteur institutionnel : c'est le centre où la personne se
        présente qui la signale (22/12/2026)."""
        requete = self.request
        if administre(requete, fiche) or fiche.createur_id == requete.user.id \
                or fiche.enregistre_pour_autrui_par_id == requete.user.id:
            return
        if fiche.crise_id and (role_crise.est_gestionnaire(requete, fiche.crise)
                               or (not supprimer and role_crise.est_membre(requete, fiche.crise))):
            return
        raise PermissionDenied(
            "Cette fiche se modifie par qui l'a créée ou par une institution de la crise ; pour "
            "signaler la personne retrouvée, utilisez « Retrouvée ».")

    def perform_update(self, serializer):
        self._exiger_la_main(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_la_main(instance, supprimer=True)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="RecherchePersonne",
                  objet_id=instance.id, crise=instance.crise,
                  commentaire="Fiche de personne recherchée supprimée")
        instance.delete()

    def get_queryset(self):
        # Depuis self.queryset (pas RecherchePersonne.objects.* directement) pour conserver le
        # select_related de la classe.
        base = self.queryset
        if not self.request.user.is_authenticated:
            return base.none()
        if not self.request.user.enabled:
            return base.none()
        return base.filter(
            environment=get_active_environment(self.request)
        ).order_by("-date_creation")

    def perform_create(self, serializer):

        if not self.request.user.enabled:
            raise PermissionDenied(
                "Compte non validé"
            )

        recherche = serializer.save(
            createur=self.request.user,
            environment=get_active_environment(self.request),
        )
        # Saisie par le standard pour quelqu'un qui téléphone : la trace de l'appel y renvoie.
        from .standard_crise import rattacher_saisie
        rattacher_saisie(self.request, recherche)


        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=self.request.user,
            evenement="Recherche créée",
            commentaire="Création de la fiche de recherche.",
            environment=recherche.environment,
        )

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            crise=getattr(recherche, "crise", None),
            commentaire="Création de la fiche de recherche.",
        )

    @action(detail=True, methods=["post"])
    def archiver(self, request, pk=None):

        recherche = self.get_object()
        recherche.statut = "ARCHIVEE"
        ancien_statut = recherche.statut
        recherche.save()

        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=request.user,
            evenement="Recherche archivée",
            commentaire="Recherche masquée.",
            environment=recherche.environment,
        )
        audit_log(
            request=request,
            action_code="LECTURE",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            commentaire="Consultation recherche personne"
        )
        _notifier_lecteurs_et_createur_recherche(
            request, recherche, f"Recherche archivée : {recherche.prenom} {recherche.nom}",
            f"La fiche de recherche concernant {recherche.prenom} {recherche.nom} a été archivée.",
        )
        return Response({"status": "ok"})

    @action(
        detail=True,
        methods=["post"]
    )
    def retrouver(
        self,
        request,
        pk=None
    ):


        recherche = self.get_object()

        ancien_statut = recherche.statut

        recherche.statut = (
            RecherchePersonne
            .Statut
            .RETROUVEE
        )

        recherche.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            ancien_etat={
                "statut": ancien_statut
            },
            nouvel_etat={
                "statut": recherche.statut
            },
            commentaire="Personne déclarée retrouvée"
        )

        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=request.user,
            evenement="Personne retrouvée",
            commentaire="La personne a été déclarée retrouvée",
            environment=recherche.environment,
        )

        # Angle mort relevé en audit : jusqu'ici, ni le créateur de la fiche ni les
        # intervenants qui l'ont consultée n'apprenaient le dénouement autrement qu'en
        # rouvrant l'écran — sur le module le plus sensible humainement du site.
        _notifier_lecteurs_et_createur_recherche(
            request, recherche, f"{recherche.prenom} {recherche.nom} a été retrouvé(e)",
            f"La recherche concernant {recherche.prenom} {recherche.nom} est close : la personne a été retrouvée.",
        )

        return Response(
            {"status": "ok"}
        )

    @action(
        detail=True,
        methods=["post"]
    )
    def lecture(
        self,
        request,
        pk=None
    ):
    
        recherche = self.get_object()

        lecture, _ = (
            RecherchePersonneLecture.objects
            .get_or_create(
                recherche=recherche,
                utilisateur=request.user,
                defaults={"environment": recherche.environment},
            )
        )

        lecture.date_derniere_lecture = (
            timezone.now()
        )

        lecture.save()

        RecherchePersonneLectureHistorique.objects.create(
            recherche=recherche,
            utilisateur=request.user,
            action=(
                RecherchePersonneLectureHistorique
                .ActionLecture
                .LECTURE
            ),
            environment=recherche.environment,
        )

        audit_log(
            request=request,
            action_code="LECTURE",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            commentaire=(
                f"Consultation recherche "
                f"{recherche.prenom} "
                f"{recherche.nom}"
            )
        )


        return Response(
            {"status": "ok"}
        )


    @action(
        detail=True,
        methods=["post"]
    )
    def acquitter(
        self,
        request,
        pk=None
    ):

        recherche = self.get_object()

        lecture, _ = (
            RecherchePersonneLecture.objects
            .get_or_create(
                recherche=recherche,
                utilisateur=request.user,
                defaults={"environment": recherche.environment},
            )
        )

        lecture.date_dernier_acquittement = (
            timezone.now()
        )

        lecture.save()

        RecherchePersonneLectureHistorique.objects.create(
            recherche=recherche,
            utilisateur=request.user,
            action=(
                RecherchePersonneLectureHistorique
                .ActionLecture
                .ACQUITTEMENT
            ),
            environment=recherche.environment,
        )

        audit_log(
            request=request,
            action_code="ACQUITTEMENT",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            commentaire="Recherche acquittée"
        )


        return Response(
            {"status": "ok"}
        )

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        recherche = self.get_object()
        if not recherche.photo or not user_can_view_photo(
            request, recherche, author_field='createur'
        ):
            return Response(status=403)
        return FileResponse(open(recherche.photo.path, "rb"))



class AuteurSeulModifieMixin:
    """Un commentaire ou une photo se modifie et se supprime par son auteur, ou par
    l'administrateur (22/12/2026) : tout acteur institutionnel réécrivait ceux des autres."""

    def _exiger_l_auteur(self, objet):
        if getattr(objet, "auteur_id", None) != self.request.user.id and not administre(self.request, objet):
            raise PermissionDenied("Seul son auteur peut modifier ou supprimer cet élément.")

    def perform_update(self, serializer):
        self._exiger_l_auteur(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_l_auteur(instance)
        instance.delete()


class RecherchePersonneCommentaireViewSet(
    AuteurSeulModifieMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        RecherchePersonneCommentaire
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonneCommentaireSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18) : retombait sinon sur
    # IsAuthenticated (défaut global), pas cohérent avec "réservé aux comptes institutionnels".
    permission_classes = [
        IsInstitutionalActor
    ]

    def get_queryset(self):
        # `?recherche=<id>` (22/12/2026) : la fiche chargeait les commentaires de TOUTES les
        # recherches pour n'afficher que les siens.
        qs = super().get_queryset()
        recherche = self.request.query_params.get("recherche")
        if recherche:
            try:
                qs = qs.filter(recherche_id=uuid.UUID(str(recherche)))
            except ValueError:
                return qs.none()
        return qs

    def perform_create(self, serializer):

        commentaire = serializer.save(
            auteur=self.request.user,
            environment=get_active_environment(self.request),
        )

        recherche = commentaire.recherche

        if (
            recherche.createur
            != commentaire.auteur
        ):

            Notification.objects.create(
                utilisateur=
                    recherche.createur,

                dossier=None,

                titre=
                    "Nouveau commentaire",

                message=(
                    f"Un commentaire a été "
                    f"ajouté sur la "
                    f"recherche de "
                    f"{recherche.prenom}"
                ),
                environment=commentaire.environment,
            )

        RecherchePersonneHistorique.objects.create(
            recherche=commentaire.recherche,
            auteur=self.request.user,
            evenement="Commentaire ajouté",
            commentaire=commentaire.commentaire,
            environment=commentaire.environment,
        )

class RecherchePersonneHistoriqueViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet
):
    # Lecture seule (22/12/2026) : l'historique s'écrit par les gestes sur la fiche, il ne se
    # réécrit ni ne s'efface par cette route.

    # auteur_nom déréférence auteur (FK).
    queryset = (
        RecherchePersonneHistorique
        .objects
        .select_related('auteur')
        .order_by('-date_creation')
    )

    serializer_class = (
        RecherchePersonneHistoriqueSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

class RecherchePersonnePhotoViewSet(
    AuteurSeulModifieMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        RecherchePersonnePhoto
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonnePhotoSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

    def perform_create(
        self,
        serializer
    ):

        serializer.save(
            auteur=self.request.user,
            environment=get_active_environment(self.request),
        )

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(
        self,
        request,
        pk=None
    ):

        photo = self.get_object()

        # Avant ce correctif : "authentifié" seul (déjà garanti par permission_classes,
        # donc sans filtrage réel) — n'importe quel compte de la plateforme pouvait
        # consulter les photos de galerie de n'importe quelle personne recherchée. Même
        # règle que la photo principale (RecherchePersonneViewSet.preview) : créateur ou
        # acteur institutionnel.
        if not user_can_view_photo(request, photo.recherche, author_field='createur'):
            return Response(status=403)

        return FileResponse(
            open(photo.fichier.path, "rb")
        )

class RecherchePersonneCommentairePhotoViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        RecherchePersonneCommentairePhoto
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonneCommentairePhotoSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

    def get_queryset(self):
        # `?recherche=<id>` (22/12/2026), comme les commentaires.
        qs = super().get_queryset()
        recherche = self.request.query_params.get("recherche")
        if recherche:
            try:
                qs = qs.filter(commentaire__recherche_id=uuid.UUID(str(recherche)))
            except ValueError:
                return qs.none()
        return qs

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(
        self,
        request,
        pk=None
    ):

        photo = self.get_object()

        # Même correctif que RecherchePersonnePhotoViewSet.preview ci-dessus.
        if not user_can_view_photo(request, photo.commentaire.recherche, author_field='createur'):
            return Response(status=403)

        return FileResponse(
            open(photo.fichier.path, "rb")
        )

# Les quatre créneaux dans l'ordre de la journée, et la construction de la grille, vivent
# désormais dans `core/grille_disponibilites.py` : l'action assemblait cinq tables dans le
# corps d'une vue, et les campagnes lui en ajoutaient deux. Réexporté ici parce que d'autres
# vues du fichier s'en servent (voir la grille des ressources d'une crise).
from .grille_disponibilites import CRENEAUX_ORDONNES  # noqa: E402

class PointTypeViewSet(
    viewsets.ModelViewSet
):

    queryset = (
        PointType.objects.all()
    )

    serializer_class = (
        PointTypeSerializer
    )
    # Référentiel de la plateforme : tout compte connecté pouvait l'écrire (22/12/2026).
    permission_classes = [IsAdministrateurReelOuLecture]

    def perform_destroy(self, instance):
        # PointOperationnel.type est en PROTECT : supprimer un type encore utilisé lève
        # ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb = instance.points.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.libelle} » : "
                f"{nb} point(s) opérationnel(s) l'utilisent encore."
            )
        instance.delete()

class PointOperationnelViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    # PointOperationnelSerializer déréférence type/equipe/crise/responsable (FK), le leader de
    # chaque équipe de gestion (via responsables_effectifs()), et 4 M2M (responsables,
    # competences_requises, equipes_gestion, equipes_ravitaillement) — sans ces select_related/
    # prefetch_related, ~16 requêtes SQL par point (198 requêtes mesurées pour 12 points DEMO).
    queryset = (
        PointOperationnel.objects.select_related('type', 'equipe', 'equipe__leader', 'crise', 'responsable')
        .prefetch_related(
            'responsables', 'competences_requises',
            'equipes_gestion', 'equipes_gestion__leader',
            'equipes_ravitaillement',
        )
        # Même idée que annotate_distance_from_crisis (Offer), mais la FK s'appelle `crise`
        # ici, pas `crisis` -- distance_from_crisis_km ("Logement intervenants", 24/09) en a
        # besoin pour afficher la distance d'un centre à sa crise, comme pour une offre.
        .annotate(distance_from_crisis=Distance('location', F('crise__location')))
    )

    serializer_class = (
        PointOperationnelSerializer
    )

    # crise__isnull=true : liste des centres "prévus" (créés hors contexte crise, cf. les
    # Plans) — CentresComponent, 3e mode de la liste.
    filterset_fields = {"crise": ["exact", "isnull"]}

    def get_queryset(self):
        """`?mine=true` restreint aux points dont l'utilisateur est responsable, leader ou
        membre de l'équipe — alimente la page "Mes centres" (accès direct, toutes crises
        confondues, sans repasser par la fiche de chaque crise) : reste une vue personnelle,
        jamais réduite par zone (comme TeamViewSet.get_queryset avec `retrieve`)."""
        qs = super().get_queryset()
        if self.request.query_params.get("mine") == "true":
            user = self.request.user
            # Les responsables supplémentaires (roulement jour/nuit) et les équipes de gestion
            # en plus de l'équipe principale tiennent le point eux aussi : sans eux, un
            # coordinateur ajouté en responsable ne retrouvait pas le point dans « Mes centres ».
            return qs.filter(
                Q(responsable=user) | Q(equipe__leader=user) | Q(equipe__members=user)
                | Q(responsables=user) | Q(equipes_gestion__leader=user) | Q(equipes_gestion__members=user)
            ).distinct()
        if self.action == 'list':
            qs = self._filter_points_to_viewer_zone(qs)
        return qs

    def _filter_points_to_viewer_zone(self, qs):
        """PointOperationnel n'a pas de code commune/EPCI/département/région dénormalisé
        (contrairement à Request/Offer/Information) : combine un filtre direct sur les points
        rattachés à une équipe elle-même rattachée à une institution
        (`Q(equipe__institution__{champ}=code)`, comme DossierViewSet.vue_mairie) et, pour les
        points sans équipe ou dont l'équipe n'a pas d'institution, un géocodage inverse point
        par point (`commune_code_from_point`, même mécanisme que vue_mairie) résolu au niveau
        de secteur de chaque zone de l'appelant via le référentiel Commune.

        Le périmètre est `viewer_perimetre` et non la seule zone propre (21/11/2026) : une
        association agréée n'a pas de commune à elle, et `viewer_zone_code` la laissait sans
        aucun point — « Tous les centres » et « Logement intervenants » vides, y compris sur la
        commune qui venait de l'accepter. Elle voit désormais les points des communes qui l'ont
        acceptée, et toujours ceux de ses propres équipes (son point de regroupement des moyens
        n'est rattaché à aucune commune par son équipe)."""
        if admin_sans_filtre(self.request, self):
            return qs
        zones = viewer_perimetre(self.request)
        institution = institution_regardee(self.request)
        propres = Q(equipe__institution=institution) if institution is not None else Q(pk__in=[])
        if not zones:
            return qs.filter(propres)
        if any(niveau == "national" for niveau, _code in zones):
            return qs
        direct = Q(pk__in=[])
        for niveau, code in zones:
            direct |= Q(**{f"equipe__institution__{SECTEUR_CHAMP_PAR_NIVEAU[niveau]}": code})
        sans_institution = qs.filter(
            Q(equipe__isnull=True) | Q(equipe__institution__isnull=True),
            location__isnull=False,
        )
        matching_ids = []
        for point in sans_institution:
            point_commune_code = commune_code_from_point(point.location)
            if not point_commune_code:
                continue
            commune = None
            for niveau, code in zones:
                if niveau == "commune":
                    point_code = point_commune_code
                else:
                    if commune is None:
                        commune = Commune.objects.filter(code=point_commune_code).first() or False
                    point_code = getattr(commune, SECTEUR_CHAMP_PAR_NIVEAU[niveau], None) if commune else None
                if point_code == code:
                    matching_ids.append(point.id)
                    break
        return qs.filter(direct | propres | Q(id__in=matching_ids))

    def get_permissions(self):
        # Avant ce correctif, seul `create` était restreint : n'importe quel compte connecté
        # pouvait modifier ou supprimer le point opérationnel d'une institution tierce.
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsInstitutionalActor()]
        # `centres_accueil` doit rester accessible aux visiteurs anonymes : c'est ce qui
        # alimente le choix de centre du formulaire public "je suis en sécurité". Le
        # `permission_classes=[AllowAny]` posé sur l'action elle-même (plus bas) ne suffit pas
        # à lui seul : cette méthode le remplace entièrement pour toute cette vue, il faut
        # explicitement la laisser passer ici aussi.
        if self.action in ("centres_accueil", "carte_publique"):
            return [AllowAny()]
        if self.action == "vue_mairie":
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Points opérationnels situés dans la commune de l'institution de l'utilisateur
        appelant — même patron que OfferViewSet.vue_mairie (PointOperationnel n'a pas de
        commune_code stocké, reverse-géocodage de `location`). Les points sans localisation
        sont exclus ici, sans que ça affecte leur existence par ailleurs."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code

        queryset = self.get_queryset().filter(location__isnull=False)
        matching_ids = [
            p.id for p in queryset
            if commune_code_from_point(p.location) == commune_code
        ]
        points = self.get_queryset().filter(id__in=matching_ids)
        return Response(self.get_serializer(points, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[AllowAny])
    def carte_publique(self, request):
        """Centres visibles sans authentification sur la carte ET dans le récapitulatif de la
        page d'accueil : centres d'accueil (HEBERGEMENT) et postes de secours (SECOURS) encore
        ouverts, toutes crises confondues — contrairement à centres_accueil (scopé à une seule
        crise pour le formulaire "je suis en sécurité"), cette liste alimente une vue globale,
        sans crise présélectionnée.

        « Ouvert » = actif, RATTACHÉ à une crise non terminée (Crisis.end_date, même règle que
        CrisisSerializer.is_open) et dont la date de fermeture éventuellement saisie n'est pas
        déjà passée. Un habitant ne doit jamais être envoyé vers un centre fermé : c'est la
        seule information de cette page sur laquelle il se déplace physiquement."""
        # Un centre SANS crise est un centre préparé, pas un centre ouvert : la collectivité
        # l'a créé à froid dans son travail de préparation (voir l'onglet « Centres prévus »
        # de la page Centres, et le choix de rattachement de PointModalComponent) et le
        # rattachera à une crise le jour où elle l'ouvrira. L'annoncer ici enverrait un
        # habitant vers une salle que personne n'a ouverte, ce qui est pire que de l'envoyer
        # vers un centre fermé — il n'y trouverait même pas une porte close et une affiche.
        # `PointOperationnel.crise` est en CASCADE, donc un point sans crise n'est jamais le
        # résidu d'une crise supprimée : l'absence de crise signifie bien « préparé ».
        queryset = PointOperationnel.objects.filter(
            Q(date_fermeture__isnull=True) | Q(date_fermeture__gt=timezone.now()),
            crise__isnull=False, crise__end_date__isnull=True,
            actif=True, type__code__in=["HEBERGEMENT", "SECOURS"],
            environment=get_active_environment(request),
        ).select_related("type", "crise")
        return Response(PointOperationnelPublicSerializer(queryset, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[AllowAny])
    def centres_accueil(self, request):
        """Liste publique, à champs restreints, des centres d'accueil actifs (PointType
        HEBERGEMENT) d'une crise — alimente le formulaire public "je suis en sécurité"
        (`?crise=<id>`, requis) : choix d'un centre, ou suggestions de centres disponibles."""
        crisis_id = request.query_params.get("crise")
        if not crisis_id:
            return Response({"error": "Le paramètre crise est requis."}, status=status.HTTP_400_BAD_REQUEST)
        queryset = PointOperationnel.objects.filter(
            crise_id=crisis_id, actif=True, type__code="HEBERGEMENT",
            environment=get_active_environment(request),
        ).select_related("type")
        return Response(PointOperationnelPublicSerializer(queryset, many=True).data)

    def _valider_responsable(self, serializer):
        """Le responsable (champ singulier) et les responsables (M2M) d'un point doivent être
        membres de l'institution responsable de l'équipe du point, ou de son institution
        déléguée — sauf pour un administrateur, qui peut désigner n'importe qui. Un point sans
        équipe (donc sans institution déterminable) n'est pas contraint : rien à valider
        contre. Avant ce correctif, ces deux champs acceptaient n'importe quel utilisateur de
        la plateforme, sans lien avec l'institution du point."""
        if administre(self.request, serializer.instance or serializer.validated_data.get('equipe')):
            return

        equipe = serializer.validated_data.get(
            'equipe', serializer.instance.equipe if serializer.instance else None
        )
        if not equipe or not equipe.institution_id:
            return

        allowed_institution_ids = {equipe.institution_id}
        if equipe.institution_delegataire_id:
            allowed_institution_ids.add(equipe.institution_delegataire_id)

        candidats_ids = set()
        if 'responsable' in serializer.validated_data:
            responsable = serializer.validated_data['responsable']
            if responsable:
                candidats_ids.add(responsable.id)
        if 'responsables' in serializer.validated_data:
            candidats_ids.update(u.id for u in serializer.validated_data['responsables'])

        if not candidats_ids:
            return

        membres_autorises_ids = set(
            ContactInstitution.objects.filter(
                institution_id__in=allowed_institution_ids, actif=True,
            ).values_list('utilisateur_id', flat=True)
        )
        if not candidats_ids.issubset(membres_autorises_ids):
            raise ValidationError({
                "responsable": "Le responsable d'un point doit être membre de l'institution "
                "responsable de ce point ou de son institution déléguée."
            })

    def _peut_modifier_point(self, point) -> bool:
        """Qui modifie ou supprime un point (15/12/2026) : n'importe quel compte institutionnel
        le pouvait, y compris une association étrangère à la crise. Désormais : qui le gère
        (responsable, équipe, institution qui le tient), ou la collectivité qui pilote sa crise."""
        from . import role_crise
        from .pilotage_centres import institutions_du_point
        if _peut_gerer_stock_point(self.request, point):
            return True
        if set(institutions_du_point(point)) & set(role_crise.institutions_de(self.request)):
            return True
        return bool(point.crise_id) and role_crise.est_gestionnaire(self.request, point.crise)

    def _peut_voir_point(self, point) -> bool:
        """Le détail opérationnel d'un point (équipe, stocks, vue opérationnelle) : ceux qui le
        gèrent, et les membres de sa crise."""
        from . import role_crise
        if self._peut_modifier_point(point):
            return True
        return bool(point.crise_id) and role_crise.est_membre(self.request, point.crise)

    def _exiger_vue(self, point):
        if not self._peut_voir_point(point):
            raise PermissionDenied("Le détail de ce point est réservé aux acteurs acceptés sur sa crise.")

    def perform_destroy(self, instance):
        if not self._peut_modifier_point(instance):
            raise PermissionDenied("Seuls ceux qui tiennent ce point, ou la collectivité qui pilote la crise, peuvent le supprimer.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="PointOperationnel",
                  objet_id=instance.id, crise=instance.crise,
                  commentaire=f"Suppression point opérationnel : {instance.nom}")
        instance.delete()

    def perform_update(self, serializer):
        if not self._peut_modifier_point(serializer.instance):
            raise PermissionDenied("Seuls ceux qui tiennent ce point, ou la collectivité qui pilote la crise, peuvent le modifier.")
        self._valider_responsable(serializer)
        avant, valeurs = serializer.instance, serializer.validated_data
        equipe, crise = valeurs.get('equipe', avant.equipe), valeurs.get('crise', avant.crise)
        if (equipe, crise) != (avant.equipe, avant.crise):
            _exiger_equipe_admise(equipe, crise)
        point = serializer.save()
        from . import stocks_points
        stocks_points.adopter_le_lieu(point, point.environment)
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="PointOperationnel",
            objet_id=point.id,
            crise=point.crise,
            commentaire=f"Modification point opérationnel : {point.nom}",
        )

        # Même mécanisme qu'à la création (voir perform_create) : un point déjà existant mais
        # encore sans équipe pouvait jusqu'ici seulement se voir assigner une équipe EXISTANTE
        # (select "Équipe responsable") — créer une équipe à la volée n'était possible qu'au
        # moment de la création du point, obligeant sinon un aller-retour par l'écran équipes
        # (ex: wizard de démarrage de crise, qui crée d'abord le point puis y attache une
        # équipe à l'étape suivante). Ignoré si le point a déjà une équipe : remplacer
        # l'équipe en place n'est pas le rôle de ce paramètre (utiliser le select existant).
        nouvelle_equipe_nom = (self.request.data.get('nouvelle_equipe_nom') or '').strip()
        if nouvelle_equipe_nom and not point.equipe_id:
            institution = self._resolve_institution_for_new_team()
            # Avant ce correctif, seule la création de point déclarait l'institution comme
            # actrice de la crise (voir perform_create) — une équipe créée à la volée ici
            # (édition) ne le faisait jamais, laissant le point "cadré" mais l'institution non
            # déclarée sur la crise malgré tout.
            _declarer_institution_acteur_via_point(point.crise, institution, point, self.request)
            _creer_equipe_pour_point(point, nouvelle_equipe_nom, institution, self.request)

        # Même correctif qu'en création (voir perform_create) : couvre aussi le cas d'une
        # crise ou d'une équipe ajoutée/changée après coup sur un point déjà existant.
        if point.crise_id and point.equipe_id:
            _rattacher_equipe_a_crise(point.equipe, point.crise, exiger=False)
            # Voir TeamViewSet.assigner_crise : sans AffectationCompetence sur CETTE crise,
            # l'équipe du point ne reçoit aucune suggestion automatique.
            affecter_competences_aux_crises(point.equipe, self.request)
            _assurer_implication_impliquee(self.request, point.equipe.institution_id, point.crise)

    def _resolve_institution_for_new_team(self):
        """Institution à rattacher à une équipe créée à la volée (voir perform_create/
        perform_update) : celle explicitement choisie dans le payload si l'appelant y a accès,
        sinon celle de son propre rattachement actif — jamais d'erreur si aucune des deux
        n'est disponible, l'équipe reste alors sans institution plutôt que de bloquer."""
        institution = None
        institution_id = self.request.data.get('institution')
        if institution_id:
            candidate = Institution.objects.filter(pk=institution_id).first()
            is_own = candidate and ContactInstitution.objects.filter(
                utilisateur=self.request.user, institution=candidate, actif=True
            ).exists()
            if candidate and (is_own or get_effective_role(self.request) == UserRole.ADMINISTRATOR):
                institution = candidate

        if institution is None:
            contact = ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True
            ).select_related("institution").first()
            institution = contact.institution if contact else None

        return institution

    def perform_create(self, serializer):
        _exiger_equipe_admise(serializer.validated_data.get('equipe'), serializer.validated_data.get('crise'))
        # Devenir responsable d'un point sur une crise vaut déclaration "acteur" pour
        # l'institution — pas besoin de le déclarer une seconde fois. `institution` n'est pas un
        # champ de PointOperationnel : c'est un choix fait dans le formulaire de création, lu
        # directement depuis le payload. Si l'utilisateur n'a pas le droit de déclarer pour cette
        # institution (pas contact, pas admin), on retombe sur l'ancienne heuristique (son propre
        # rattachement) plutôt que d'échouer silencieusement. Résolue même sans crise : sert
        # aussi à rattacher la nouvelle équipe créée avec le point (voir plus bas), qui n'exige
        # pas de crise.
        nouvelle_equipe_nom = (self.request.data.get('nouvelle_equipe_nom') or '').strip()
        crise = serializer.validated_data.get('crise')
        institution = None
        if crise or nouvelle_equipe_nom:
            institution = self._resolve_institution_for_new_team()

        # Une institution privée (association, entreprise, AASC) ne peut pas obtenir un mandat
        # d'acteur opérationnel par ce simple raccourci — sans quoi la validation par un
        # régulateur AUT_LOCALE (ImplicationInstitutionViewSet.valider) serait entièrement
        # contournable en créant directement un point plutôt qu'en déclarant "acteur". Vérifié
        # AVANT la création du point, pas après : le mandat doit précéder l'action, pas la
        # suivre. Une institution publique, ou déjà mandatée (implication ACTEUR VALIDEE
        # existante), n'est pas concernée.
        if crise and institution and not _institution_est_publique(institution):
            deja_mandatee = ImplicationInstitution.objects.filter(
                crise=crise, institution=institution, type_implication=TypeImplication.ACTEUR,
                statut=StatutImplication.VALIDEE, actif=True,
            ).exists()
            if not deja_mandatee:
                raise PermissionDenied(
                    "Votre institution doit être mandatée par un régulateur de cette crise "
                    "(déclaration \"acteur opérationnel\" validée, onglet Institutions de la "
                    "crise) avant de pouvoir créer un point opérationnel dessus."
                )

        point = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        # Installé dans un lieu de la commune qui tient déjà un stock : il devient le sien.
        from . import stocks_points
        stocks_points.adopter_le_lieu(point, point.environment)
        # Un centre d'accueil ouvre : la liste des interlocuteurs à prévenir à ce moment-là est
        # préparée (jamais envoyée d'office). Ne doit pas empêcher d'ouvrir le centre.
        try:
            if point.crise_id and point.type_id and point.type.code == "HEBERGEMENT":
                from .alertes_pcs import preparer_checklist_centre
                from .perimetre_admin import institution_regardee
                preparer_checklist_centre(point, institution_regardee(self.request))
        except Exception:  # noqa: BLE001
            logger.exception("Prévenance à l'ouverture du centre %s non préparée.", point.id)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="PointOperationnel",
            objet_id=point.id,
            crise=point.crise,
            commentaire=f"Création point opérationnel : {point.nom}",
        )

        # `institution`/`nouvelle_equipe_nom` déjà résolus plus haut, avant la création du
        # point, pour le contrôle de mandat ci-dessus.
        _declarer_institution_acteur_via_point(point.crise, institution, point, self.request)

        # Créer une équipe en même temps que le point, plutôt que d'obliger à en créer une
        # séparément avant de pouvoir en assigner une — seulement si aucune équipe n'a déjà
        # été choisie dans le formulaire (mutuellement exclusifs côté frontend). Même mécanisme
        # réutilisé depuis perform_update pour un point déjà existant. Indépendant du bloc
        # ci-dessus : un point sans crise (nouvelle_equipe_nom seul) doit pouvoir créer son
        # équipe malgré tout.
        if nouvelle_equipe_nom and not point.equipe_id:
            _creer_equipe_pour_point(point, nouvelle_equipe_nom, institution, self.request)

        # Doublon structurel relevé en audit : PointOperationnel.crise n'était jamais recoupé
        # avec equipe.assigned_crises — un point pouvait être lié à une crise à laquelle son
        # équipe titulaire n'était jamais formellement assignée. Couvre les deux cas : équipe
        # créée à la volée juste au-dessus, ou équipe existante choisie directement au payload.
        if point.crise_id and point.equipe_id:
            _rattacher_equipe_a_crise(point.equipe, point.crise, exiger=False)
            # Voir TeamViewSet.assigner_crise : sans AffectationCompetence sur CETTE crise,
            # l'équipe du point ne reçoit aucune suggestion automatique.
            affecter_competences_aux_crises(point.equipe, self.request)
            _assurer_implication_impliquee(self.request, point.equipe.institution_id, point.crise)

    HEURES_PAR_CRENEAU = 6  # MATIN/MIDI/SOIR/NUIT ≈ 4 créneaux de 6h sur 24h — approximation
    # affichée telle quelle (voir décision : affichage seul, pas de blocage automatique).

    @action(detail=True, methods=["get"])
    def equipe(self, request, pk=None):
        """Membres de l'équipe responsable de ce point + leurs disponibilités déclarées sur
        ce point précis, en un seul appel (évite un aller-retour Team + Dispo séparé côté
        frontend). Inclut aussi les affectations de bénévoles individuels recrutés depuis une
        offre d'aide (avec leur statut de confirmation) et le temps cumulé par membre sur CE
        point (nombre de créneaux déclarés × durée conventionnelle d'un créneau)."""
        point = self.get_object()
        self._exiger_vue(point)
        disponibilites = DisponibilitePointEquipe.objects.filter(point=point).select_related("membre", "affectation")
        affectations = point.affectations_benevoles.select_related("benevole", "offer", "point_transit")

        temps_par_membre = {}
        for d in disponibilites:
            temps_par_membre[str(d.membre_id)] = temps_par_membre.get(str(d.membre_id), 0) + self.HEURES_PAR_CRENEAU

        membres = point.equipe.members.all() if point.equipe else []

        return Response({
            "membres": [
                {
                    "id": str(m.id),
                    "nom": nom_affichable(m, request) or m.email,
                    "email": m.email,
                    "temps_total_heures": temps_par_membre.get(str(m.id), 0),
                }
                for m in membres
            ],
            "disponibilites": DisponibilitePointEquipeSerializer(disponibilites, many=True, context={'request': request}).data,
            "affectations": AffectationPointBenevoleSerializer(affectations, many=True, context={'request': request}).data,
        })

    @action(detail=True, methods=["post"], url_path="inviter-benevole")
    def inviter_benevole(self, request, pk=None):
        """Recrute un ou plusieurs bénévoles sur ce point depuis des offres d'aide (affectation
        groupée depuis le tableau de recrutement), et leur envoie à chacun un email de
        confirmation de disponibilité (lien oui/non). Nécessite que le point ait déjà une
        équipe assignée (chaque bénévole y est ajouté, condition déjà posée par
        DisponibilitePointEquipeSerializer.validate pour créer ses créneaux). Les créneaux sont
        propres à chaque bénévole (`affectations`, une entrée par offre avec ses propres
        créneaux) — avant ce correctif, une seule grille de créneaux, commune à tout le lot,
        était appliquée identiquement à tous les bénévoles sélectionnés, sans tenir compte de
        leurs disponibilités individuelles réelles. Le point de transit reste commun au lot
        (décidé une fois par le régulateur). Un échec individuel (ex: offre introuvable)
        n'annule pas les autres."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not est_administrateur_reel(request):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut recruter un bénévole."
            )

        validate_crisis_open(point.crise, field_name="crise")

        if not point.equipe:
            return Response(
                {"error": "Ce point doit d'abord avoir une équipe assignée pour pouvoir y recruter un bénévole."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        affectations_payload = request.data.get("affectations") or []
        if not affectations_payload:
            return Response({"error": "affectations est requis (au moins une entrée)."}, status=status.HTTP_400_BAD_REQUEST)

        point_transit = None
        point_transit_id = request.data.get("point_transit_id")
        if point_transit_id:
            point_transit = get_object_or_404(PointOperationnel, pk=point_transit_id, crise=point.crise)

        offer_ids = [entry.get("offer_id") for entry in affectations_payload]
        # Les offres de la zone du point seulement (23/12/2026) : un identifiant d'offre réelle
        # ne s'affecte pas à un point de formation, ni l'inverse.
        offers_by_id = {str(o.id): o for o in Offer.objects.filter(pk__in=offer_ids, environment=point.environment)}

        created = []
        errors = []

        for entry in affectations_payload:
            offer_id = entry.get("offer_id")
            offer = offers_by_id.get(str(offer_id))
            if not offer:
                errors.append({"offer_id": offer_id, "error": "Offre introuvable."})
                continue

            creneaux = entry.get("creneaux") or []
            date_attendue = parse_datetime(entry.get("date_attendue") or "")
            if not date_attendue:
                errors.append({"offer_id": offer_id, "error": "date_attendue est requis et doit être une date/heure valide (ISO 8601)."})
                continue
            if timezone.is_naive(date_attendue):
                date_attendue = timezone.make_aware(date_attendue)

            benevole, _created = resolve_or_invite_benevole(offer, request)
            if not benevole:
                errors.append({"offer_id": offer_id, "error": "Impossible de déterminer les coordonnées du bénévole depuis cette offre."})
                continue

            # Jusqu'ici ce recrutement ajoutait bien le bénévole aux membres de l'équipe, mais
            # sans jamais le prévenir ni lui donner de moyen de se connecter (compte créé par
            # resolve_or_invite_benevole avec un mot de passe inutilisable) -- il ne pouvait
            # donc ni suivre sa "vue équipe", ni accéder au salon Matrix de l'équipe (voir
            # SalonMatrixEquipe), ni activer le suivi de position. Envoyé seulement s'il n'était
            # pas déjà membre (jamais de notification redondante à chaque nouveau recrutement
            # sur un autre point de la même équipe).
            deja_membre = point.equipe.members.filter(id=benevole.id).exists()
            point.equipe.members.add(benevole)
            if not deja_membre:
                _notify_new_team_member(point.equipe, benevole, request)

            affectation = AffectationPointBenevole.objects.create(
                point=point,
                benevole=benevole,
                offer=offer,
                date_attendue=date_attendue,
                point_transit=point_transit,
                token_confirmation=secrets.token_urlsafe(32),
                affecte_par=request.user,
                environment=point.environment,
            )

            for creneau in creneaux:
                DisponibilitePointEquipe.objects.get_or_create(
                    point=point, membre=benevole, date=creneau.get("date"), creneau=creneau.get("creneau"),
                    defaults={"affectation": affectation, "environment": point.environment},
                )

            send_point_volunteer_confirmation_email(request, affectation)

            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="AffectationPointBenevole",
                objet_id=affectation.id,
                crise=point.crise,
                commentaire=f"{benevole.email} invité(e) sur le point {point.nom}",
            )

            created.append(affectation)

        if not created:
            return Response({"created": [], "errors": errors}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {"created": AffectationPointBenevoleSerializer(created, many=True, context={'request': request}).data, "errors": errors},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="valider-benevole")
    def valider_benevole(self, request, pk=None):
        """Arbitrage du régulateur sur un créneau bénévole préalablement accepté par ce dernier
        (statut EN_VALIDATION, voir ConfirmerAffectationBenevoleView) — étape intermédiaire
        ajoutée entre la réponse « oui » du bénévole et son engagement définitif, pour laisser
        le régulateur valider ou finalement écarter le créneau avant confirmation (retour
        terrain — jusqu'ici la réponse du bénévole valait confirmation immédiate)."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not est_administrateur_reel(request):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut valider un créneau bénévole."
            )

        decision = request.data.get("decision")
        if decision not in ("confirmer", "refuser"):
            return Response({"error": "decision doit être 'confirmer' ou 'refuser'."}, status=status.HTTP_400_BAD_REQUEST)

        affectation_id = request.data.get("affectation_id")
        affectation = get_object_or_404(AffectationPointBenevole, pk=affectation_id, point=point)
        if affectation.statut != StatutAffectation.EN_VALIDATION:
            return Response(
                {"error": "Ce créneau n'est pas en attente de validation."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        affectation.statut = StatutAffectation.CONFIRME if decision == "confirmer" else StatutAffectation.DECLINE
        affectation.save()

        if decision == "refuser":
            # Même traitement qu'un "non" du bénévole (voir ConfirmerAffectationBenevoleView) :
            # les créneaux liés à une affectation écartée n'ont plus lieu d'être.
            affectation.creneaux.all().delete()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="AffectationPointBenevole",
            objet_id=affectation.id,
            crise=point.crise,
            commentaire=(
                f"Créneau de {affectation.benevole.email} "
                f"{'validé' if decision == 'confirmer' else 'écarté'} par {request.user.email}"
            ),
        )

        send_benevole_validation_result_email(request, affectation, decision)

        return Response(AffectationPointBenevoleSerializer(affectation, context={'request': request}).data)

    @action(detail=True, methods=["get"], url_path="candidats-benevoles")
    def candidats_benevoles(self, request, pk=None):
        """Liste paginée/filtrable/triable des offres d'aide candidates au recrutement sur ce
        point — alimente le tableau de recrutement (recherche, disponibilité, compétences, tri
        par distance). Même permission que inviter_benevole (lecture préparatoire à cette
        action). Ne renvoie que les offres encore disponibles (Status.AVAILABLE)."""
        point = self.get_object()

        if point.responsable_id != request.user.id and not (
            point.equipe and point.equipe.leader_id == request.user.id
        ) and not administre(request, point):
            raise PermissionDenied(
                "Seul le responsable ou le leader de l'équipe du point peut consulter les candidats."
            )

        queryset = offres_visibles(request, Offer.objects.filter(
            environment=get_active_environment(request), status=Status.AVAILABLE,
        )).prefetch_related("disponibilites", "competences")

        search = request.query_params.get("search", "").strip()
        if search:
            queryset = OfferSearchFilter(queryset=queryset).filter_search(queryset, "search", search)

        creneaux_param = request.query_params.getlist("creneaux")
        if creneaux_param:
            creneau_filter = Q()
            for item in creneaux_param:
                date_str, _, creneau_str = item.partition(":")
                if date_str and creneau_str:
                    creneau_filter |= Q(disponibilites__date=date_str, disponibilites__creneau=creneau_str)
            if creneau_filter:
                queryset = queryset.filter(creneau_filter).distinct()

        competences_param = request.query_params.getlist("competences")
        if competences_param:
            queryset = queryset.filter(competences__id__in=competences_param).distinct()

        has_location = point.location is not None
        if has_location:
            queryset = queryset.annotate(distance=Distance("location", point.location))

        ordering = request.query_params.get("ordering", "distance" if has_location else "nom")
        if ordering == "distance" and has_location:
            queryset = queryset.order_by("distance")
        else:
            # first_name_offer/last_name_offer sont chiffrés (voir core/crypto_fields.py) --
            # un ORDER BY SQL sur un ciphertext Fernet trierait par nonce aléatoire, pas par
            # ordre alphabétique. Tri côté Python après déchiffrement (DRF.paginate_queryset
            # accepte aussi bien une liste qu'une QuerySet, voir Django Paginator).
            queryset = sorted(queryset, key=lambda o: ((o.first_name_offer or '').lower(), (o.last_name_offer or '').lower()))

        paginator = PageNumberPagination()
        paginator.page_size = int(request.query_params.get("page_size", 25))
        page = paginator.paginate_queryset(queryset, request, view=self)

        borne_min = timezone.now().date()
        borne_max = borne_min + datetime.timedelta(days=8)

        results = []
        for offer in page:
            results.append({
                "id": str(offer.id),
                "first_name_offer": offer.first_name_offer,
                "last_name_offer": offer.last_name_offer,
                "email_offer": mask_email(offer.email_offer) if get_active_environment(request) == Environment.DEMO else offer.email_offer,
                "title": offer.title,
                "competences_libelles": [c.nom for c in offer.competences.all()],
                "distance_km": round(offer.distance.km, 1) if has_location and offer.distance is not None else None,
                "disponibilites": [
                    {"date": d.date.isoformat(), "creneau": d.creneau}
                    for d in offer.disponibilites.all()
                    if borne_min <= d.date < borne_max
                ],
            })

        return paginator.get_paginated_response(results)

    @action(detail=True, methods=["get"])
    def stocks(self, request, pk=None):
        """État du stock de CHAQUE item du catalogue matériel pour ce point, y compris ceux
        qu'il n'a encore jamais touchés (complétés à la volée avec niveau_stock=NUL, sans rien
        écrire en base) — c'est ce mécanisme qui fait qu'un item ajouté sur un centre apparaît
        immédiatement, à niveau nul, dans la liste de tous les autres centres."""
        point = self.get_object()
        self._exiger_vue(point)
        existants = {m.item_id: m for m in point.materiels.select_related("item", "responsable")}

        resultats = []
        for item in MaterielCatalogue.objects.all().order_by("nom"):
            materiel = existants.get(item.id)
            if materiel:
                resultats.append(MaterielPointSerializer(materiel, context={'request': request}).data)
            else:
                resultats.append({
                    "id": None,
                    "point": str(point.id),
                    "item": str(item.id),
                    "item_nom": item.nom,
                    "niveau_stock": NiveauStock.NUL,
                    "niveau_stock_libelle": NiveauStock.NUL.label,
                    "nom": "",
                    "quantite": 1,
                    "unite": "unité",
                    "statut": None,
                    "statut_libelle": None,
                    "responsable": None,
                    "responsable_nom": None,
                    "commentaire": None,
                    "date_maj": None,
                })
        return Response(resultats)

    @action(detail=True, methods=["post"], url_path="demander-transfert")
    def demander_transfert(self, request, pk=None):
        """Demande de transfert de matériel depuis CE point (pk, le point source où le stock a
        été repéré comme "en trop") vers un point de destination — envoie un email et une
        notification à tous les responsables du point source (voir
        PointOperationnel.responsables_effectifs). Ne modifie aucun stock : reste une simple
        demande, à charge des responsables du point source de l'honorer sur place."""
        point_source = self.get_object()
        self._exiger_vue(point_source)
        destination_id = request.data.get("destination_point_id")
        destination = get_object_or_404(PointOperationnel, pk=destination_id)
        items = request.data.get("items") or []
        message_libre = (request.data.get("message") or "").strip()

        if not items:
            return Response({"error": "Sélectionnez au moins un article à transférer."}, status=status.HTTP_400_BAD_REQUEST)

        lignes = []
        for entry in items:
            mp = MaterielPoint.objects.filter(pk=entry.get("materiel_point_id"), point=point_source).select_related("item").first()
            if not mp:
                continue
            quantite_demandee = entry.get("quantite_demandee")
            lignes.append(f"- {mp.item.nom}" + (f" : {quantite_demandee}" if quantite_demandee else ""))

        if not lignes:
            return Response({"error": "Aucun des articles sélectionnés n'a été trouvé sur ce point."}, status=status.HTTP_400_BAD_REQUEST)

        demandeur = request.user
        demandeur_nom = nom_affichable(demandeur, request) or demandeur.email

        titre = f"Demande de transfert depuis « {point_source.nom} » vers « {destination.nom} »"
        corps = (
            f"{demandeur_nom} demande le transfert des articles suivants depuis « {point_source.nom} » "
            f"vers « {destination.nom} » :\n\n" + "\n".join(lignes)
        )
        if message_libre:
            corps += f"\n\nMessage :\n{message_libre}"

        destinataires = point_source.responsables_effectifs()
        for user in destinataires:
            Notification.objects.create(utilisateur=user, titre=titre, message=corps)
            if user.email:
                try:
                    send_mail_env_aware(
                        request, subject=titre, message=corps, from_email=None,
                        recipient_list=[user.email], fail_silently=True,
                    )
                except Exception as e:
                    print(f"Erreur envoi email demande de transfert : {e}")

        return Response({"notifies": len(destinataires)}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="vue-operationnelle")
    def vue_operationnelle(self, request, pk=None):
        """Vue opérationnelle d'un point : équipes le tenant (par spécialité), équipes de
        terrain qu'il ravitaille, et civils actuellement accueillis — pour chaque équipe,
        effectif et matériel (offres de type Matériel qui lui ont été affectées comme
        ressources, seule source de "leur matériel" existante à ce jour)."""
        point = self.get_object()
        self._exiger_vue(point)

        def equipe_info(team):
            materiel_offres = team.assigned_offers.filter(offer_type__type="Matériel")
            return {
                "id": str(team.id),
                "nom": team.name,
                "effectif": team.members.count(),
                "materiel": [
                    {
                        "titre": o.title,
                        "materiel_type": o.materiel_type,
                        "materiel_catalogue_nom": o.materiel_catalogue.nom if o.materiel_catalogue_id else None,
                        "quantite": o.quantite,
                        "unite": o.unite,
                    }
                    for o in materiel_offres
                ],
            }

        equipes_gestion = list(point.equipes_gestion.all())
        if point.equipe and point.equipe not in equipes_gestion:
            equipes_gestion.append(point.equipe)

        return Response({
            "equipes_gestion": [equipe_info(t) for t in equipes_gestion],
            "equipes_ravitaillement": [equipe_info(t) for t in point.equipes_ravitaillement.all()],
            "civils_accueillis": PointOperationnelSerializer(point, context={'request': request}).get_civils_accueillis(point),
        })


class LectureParPointMixin:
    """Ce qui se passe dans un point (créneaux nominatifs, matériel, apports) se lit par
    l'équipe du point ou par une institution membre de sa crise ; chacun garde ses propres
    lignes (22/12/2026 : tout compte connecté lisait qui tient quel centre, quel jour).
    `chemin_point` : le chemin ORM vers le point ; `champ_personnel` : le champ qui désigne
    la personne concernée, s'il y en a un."""

    chemin_point = "point"
    champ_personnel = None

    def get_queryset(self):
        qs = super().get_queryset()
        requete = self.request
        if admin_sans_filtre(requete, self):
            return qs
        cle = f"{self.chemin_point}_id"
        concernes = qs.values_list(cle, flat=True)
        if self.kwargs.get("pk"):
            concernes = qs.filter(pk=self.kwargs["pk"]).values_list(cle, flat=True)
        elif self.chemin_point == "point" and requete.query_params.get("point"):
            concernes = [requete.query_params["point"]]
        institutionnel = effective_role_or_none(requete) in INSTITUTIONAL_TYPES
        points = [p.pk for p in PointOperationnel.objects.filter(pk__in=concernes).select_related("crise", "equipe")
                  if _peut_gerer_stock_point(requete, p)
                  or (institutionnel and p.crise_id and role_crise.est_membre(requete, p.crise))]
        visibles = Q(**{f"{cle}__in": points})
        if self.champ_personnel:
            visibles |= Q(**{self.champ_personnel: requete.user})
        return qs.filter(visibles)


class DisponibilitePointEquipeViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    champ_personnel = "membre"

    """Planning de disponibilité des membres de l'équipe responsable d'un point opérationnel."""

    queryset = DisponibilitePointEquipe.objects.select_related("point", "membre").all()
    serializer_class = DisponibilitePointEquipeSerializer
    filterset_fields = ["point", "membre"]

    def _can_manage(self, request, point, membre):
        # Le membre lui-même déclare sa propre disponibilité ; le leader de l'équipe ou le
        # responsable du point peuvent la gérer pour toute l'équipe ; un admin, toujours.
        user = request.user
        if administre(request, point):
            return True
        if user.id == membre.id:
            return True
        if point.equipe and point.equipe.leader_id == user.id:
            return True
        if point.responsable_id == user.id:
            return True
        return False

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        membre = serializer.validated_data.get('membre')
        if not self._can_manage(self.request, point, membre):
            raise PermissionDenied(
                "Vous ne pouvez déclarer une disponibilité que pour vous-même, ou pour l'équipe "
                "dont vous êtes le·la leader / le·la responsable du point."
            )
        serializer.save(environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        ancienne, valeurs = serializer.instance, serializer.validated_data
        for point, membre in ((ancienne.point, ancienne.membre),
                              (valeurs.get('point', ancienne.point), valeurs.get('membre', ancienne.membre))):
            if not self._can_manage(self.request, point, membre):
                raise PermissionDenied("Vous ne pouvez modifier que vos propres disponibilités, ou celles "
                                       "de l'équipe dont vous êtes responsable.")
        serializer.save()

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point, instance.membre):
            raise PermissionDenied(
                "Vous ne pouvez retirer qu'une disponibilité vous concernant, ou celles de "
                "l'équipe dont vous êtes le·la leader / le·la responsable du point."
            )
        instance.delete()


class MaterielCatalogueViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Vocabulaire partagé des besoins matériel — recherche/création façon hashtag, comme
    Competence/InformationType : n'importe quel centre peut ajouter un item, immédiatement
    réutilisable par tous les autres (voir PointOperationnelViewSet.stocks). AllowAny comme
    ces deux autres : recherché/créé aussi depuis propose-help-form (matériel "Autre"), un
    formulaire public sans compte requis — même correctif que CompetenceViewSet."""

    queryset = MaterielCatalogue.objects.all()
    serializer_class = MaterielCatalogueSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir docstring de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer un item du catalogue.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        queryset = super().get_queryset()
        categorie = self.request.query_params.get("categorie")
        if categorie:
            queryset = queryset.filter(categorie=categorie)
        return queryset

    def perform_destroy(self, instance):
        # MaterielPoint.item et BesoinMateriel.materiel sont en PROTECT : supprimer un item
        # encore utilisé lève ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb_stocks = instance.stocks.count()
        nb_besoins = instance.besoins.count()
        if nb_stocks or nb_besoins:
            messages = []
            if nb_stocks:
                messages.append(f"{nb_stocks} ligne(s) de stock")
            if nb_besoins:
                messages.append(f"{nb_besoins} correspondance(s) besoin")
            raise ValidationError(
                f"Impossible de supprimer l'item « {instance.nom} » : "
                f"{' et '.join(messages)} l'utilisent encore."
            )
        instance.delete()




def _journaliser_l_apport(request, contribution):
    """Un apport reçu à un point entre aussi au journal de stock (core/stocks_points.py), pour
    que ce qui sera distribué puisse en être déduit. Ne fait jamais échouer l'apport lui-même :
    un point sans institution garde simplement son suivi d'avant, à l'entrée seule."""
    from . import stocks_points
    from .perimetre_admin import institution_regardee
    try:
        ligne = contribution.materiel_point
        institution = stocks_points.institution_du_point(ligne.point, a_defaut=institution_regardee(request))
        if institution is None:
            return
        stocks_points.recevoir(
            point=ligne.point, item=ligne.item, quantite=contribution.quantite, institution=institution,
            environment=contribution.environment, auteur=request.user, tiers=contribution.fournisseur_nom or "",
            unite=contribution.unite, apport=contribution)
    except Exception as exc:
        logger.warning("Apport non porté au journal de stock (%s).", type(exc).__name__)


class ContributionMaterielViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    chemin_point = "materiel_point__point"

    """Apports individuels de matériel sur une ligne de stock — voir ContributionMateriel."""

    queryset = ContributionMateriel.objects.select_related(
        "materiel_point__point", "materiel_point__item", "offre", "responsable"
    ).all()
    serializer_class = ContributionMaterielSerializer
    filterset_fields = ["materiel_point"]

    def perform_create(self, serializer):
        materiel_point = serializer.validated_data.get('materiel_point')
        if not _peut_gerer_stock_point(self.request, materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer un apport."
            )
        contribution = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        _journaliser_l_apport(self.request, contribution)
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="MaterielPoint",
            objet_id=contribution.materiel_point.id,
            crise=contribution.materiel_point.point.crise,
            commentaire=(
                f"Apport reçu : {contribution.materiel_point.item.nom} "
                f"({contribution.quantite} {contribution.unite}) fourni par {contribution.fournisseur_nom or 'anonyme'}"
            ),
        )

    def perform_update(self, serializer):
        if not _peut_gerer_stock_point(self.request, serializer.instance.materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier un apport."
            )
        serializer.save()

    def perform_destroy(self, instance):
        if not _peut_gerer_stock_point(self.request, instance.materiel_point.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut supprimer un apport."
            )
        instance.delete()


class MaterielPointViewSet(LectureParPointMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """État du stock (niveau qualitatif + suivi quantitatif optionnel) d'un item du catalogue
    matériel sur un point opérationnel."""

    queryset = MaterielPoint.objects.select_related("point", "item", "responsable").all()
    serializer_class = MaterielPointSerializer
    filterset_fields = ["point", "statut", "item"]

    def _can_manage(self, request, point):
        return _peut_gerer_stock_point(request, point)

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        materiel = serializer.save(responsable=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="MaterielPoint",
            objet_id=materiel.id,
            crise=materiel.point.crise,
            commentaire=f"Stock « {materiel.item.nom} » ({materiel.get_niveau_stock_display()}) sur le point {materiel.point.nom}",
        )

    def perform_update(self, serializer):
        point = serializer.instance.point
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        materiel = serializer.save()
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="MaterielPoint",
            objet_id=materiel.id,
            crise=materiel.point.crise,
            commentaire=f"Stock « {materiel.item.nom} » mis à jour ({materiel.get_niveau_stock_display()})",
        )

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier son stock."
            )
        instance.delete()


class LogementsDisponiblesView(generics.GenericAPIView):
    """"Besoin hébergement" (vue Ressources mobilisées, 24/09) : centres d'hébergement et
    offres de particuliers validées, triés par distance à la crise -- réunit deux sources
    distinctes (PointOperationnel type Hébergement / Offer.accueil_intervenants validée) dans
    une seule liste, même idée que candidats_benevoles pour le tri par distance."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        crise_id = request.query_params.get('crise')
        if not crise_id:
            return Response({"error": "crise est requis."}, status=status.HTTP_400_BAD_REQUEST)
        crise = get_object_or_404(Crisis, pk=crise_id)

        environment = get_active_environment(request)
        resultats = []

        points = PointOperationnel.objects.filter(
            environment=environment, type__code='HEBERGEMENT',
        )
        offres = offres_visibles(request, Offer.objects.filter(
            environment=environment, actif=True, accueil_intervenants=True,
            accueil_intervenants_valide_par__isnull=False,
        ))
        if crise.location is not None:
            points = points.annotate(distance=Distance('location', crise.location)).order_by('distance')
            offres = offres.annotate(distance=Distance('location', crise.location)).order_by('distance')

        for point in points:
            # `distance` peut être NULL même quand crise.location est renseignée : ce point-là
            # (colonie/centre saisi sans adresse géocodée) n'a lui-même pas de `location`, et
            # Distance() vaut NULL dès que l'une des deux géométries manque -- vérifier ligne
            # par ligne, pas juste une fois sur crise.location (constaté en testant, un point
            # fraîchement créé sans coordonnées faisait planter la vue).
            has_distance = crise.location is not None and getattr(point, 'distance', None) is not None
            resultats.append({
                "type": "point",
                "id": str(point.id),
                "nom": point.nom,
                "commune": point.adresse,
                "capacite_adultes": point.capacite_accueil,
                "capacite_enfants": None,
                "distance_km": round(point.distance.km, 1) if has_distance else None,
            })
        for offre in offres:
            has_distance = crise.location is not None and getattr(offre, 'distance', None) is not None
            resultats.append({
                "type": "offre",
                "id": str(offre.id),
                "nom": offre.title,
                "commune": offre.commune_code,
                "capacite_adultes": offre.capacite_adultes,
                "capacite_enfants": offre.capacite_enfants,
                "distance_km": round(offre.distance.km, 1) if has_distance else None,
            })

        if crise.location is not None:
            resultats.sort(key=lambda r: r["distance_km"] if r["distance_km"] is not None else float('inf'))

        return Response(resultats)


class AffecterLogementView(generics.GenericAPIView):
    """Affecte un logement (centre ou offre) à un ou plusieurs intervenants pour une crise --
    sélection groupée (24/09, "1 asso avec 50 intervenants, tous au même endroit") : une ligne
    AffectationLogementIntervenant créée par intervenant_id, jamais un update en place (garde
    l'historique des réaffectations, voir docstring du modèle)."""

    permission_classes = [IsInstitutionalActor]
    MAX_INTERVENANTS = 200

    def post(self, request):
        intervenant_ids = request.data.get('intervenant_ids') or []
        crise_id = request.data.get('crise_id')
        point_id = request.data.get('point_id')
        offre_id = request.data.get('offre_id')

        if not intervenant_ids or not crise_id:
            return Response(
                {"error": "intervenant_ids et crise_id sont requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if bool(point_id) == bool(offre_id):
            return Response(
                {"error": "Exactement un logement (point_id OU offre_id) est requis."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(intervenant_ids, list) or len(intervenant_ids) > self.MAX_INTERVENANTS:
            return Response(
                {"error": f"Pas plus de {self.MAX_INTERVENANTS} intervenants à la fois."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        zone = get_active_environment(request)
        crise = get_object_or_404(Crisis, pk=crise_id, environment=zone)
        # Loger quelqu'un sur une crise suppose d'y intervenir, et de voir déjà la personne :
        # l'affectation ouvrait sinon la fiche nominative de n'importe quel compte (22/12/2026).
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        point = get_object_or_404(PointOperationnel, pk=point_id, environment=zone) if point_id else None
        if point is not None and point.crise_id not in (None, crise.id):
            return Response({"error": "Ce point n'appartient pas à cette crise."},
                            status=status.HTTP_400_BAD_REQUEST)
        offre = get_object_or_404(Offer, pk=offre_id, environment=zone) if offre_id else None
        if offre is not None and not institution_agit_sur(request, offre):
            raise PermissionDenied("Cette offre n'est pas dans votre périmètre.")

        intervenants = list(User.objects.filter(pk__in=intervenant_ids))
        if len(intervenants) != len(set(str(i) for i in intervenant_ids)):
            return Response({"error": "Intervenant introuvable."}, status=status.HTTP_404_NOT_FOUND)
        for intervenant in intervenants:
            if not _peut_voir_intervenant(request, intervenant, sans_logement=True):
                raise PermissionDenied(
                    "Vous ne pouvez loger que des personnes de votre institution, de vos équipes "
                    "ou engagées sur une de vos crises.")
        crees = []
        with transaction.atomic():
            for intervenant in intervenants:
                crees.append(AffectationLogementIntervenant.objects.create(
                    intervenant=intervenant, crise=crise, point=point, offre=offre,
                    affecte_par=request.user, environment=zone,
                ))

        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="AffectationLogementIntervenant",
            objet_id=crees[0].id if crees else None,
            crise=crise,
            commentaire=f"Logement affecté à {len(crees)} intervenant(s) : {point.nom if point else offre.title}",
        )

        nom_cible = point.nom if point else offre.title
        return Response({
            "type": "point" if point else "offre",
            "id": str(point_id or offre_id),
            "nom": nom_cible,
            "nombre_affectes": len(crees),
        })


class FicheIntervenantView(generics.GenericAPIView):
    """Fiche d'une personne mobilisée, ouverte depuis Ressources mobilisées (24/09, demande
    explicite précisée le même jour : DEUX historiques distincts, pas un seul --
    "historique_compte" = sécurité/compte (création, IP, reset mot de passe...), voir
    AuditLog objet_type=User ; "historique_activite" = tout ce que CETTE PERSONNE a fait sur la
    plateforme (AuditLog.utilisateur=personne), consultations comprises -- AuditTraceMiddleware
    journalise déjà générique­ment CHAQUE requête /api/ (LECTURE/CREATION/MODIFICATION/
    SUPPRESSION, voir middleware.py) quand aucun appel audit_log() plus riche ne l'a déjà fait,
    donc "a consulté telle fiche" / "posté tel commentaire" y sont déjà, sans rien construire
    de nouveau. Complété par les événements structurés (créneaux, affectations, présence en
    centre, logement) qui restent plus lisibles qu'une ligne d'audit générique.

    Team.members est un M2M simple, sans date d'ajout (confirmé en creusant) : "depuis quand"
    est donc une approximation best-effort (le plus ancien signal disponible -- créneau, rôle,
    affectation point --, jamais une vraie date d'entrée dans l'équipe), assumée comme telle
    plutôt que présentée à tort comme une donnée exacte. Même réserve pour le rapprochement
    RegistrePresence (texte libre `nom`, pas de FK vers User -- correspondance par nom,
    approximative par nature)."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        user_id = request.query_params.get('user')
        if not user_id:
            return Response({"error": "user est requis."}, status=status.HTTP_400_BAD_REQUEST)
        personne = drf_get_object_or_404(User, pk=user_id)
        if not _peut_voir_intervenant(request, personne):
            raise PermissionDenied("Cette personne n'intervient ni dans vos équipes ni sur vos crises.")
        environment = get_active_environment(request)
        # Adresses IP, consultations et vie du compte : à l'administrateur, comme la main courante.
        voit_le_journal = est_administrateur_reel(request)
        equipe_id = request.query_params.get('equipe')
        crise_id = request.query_params.get('crise')

        # Provenance : aucun champ structuré ne la garde (voir docstring) -- meilleur signal
        # disponible, dans cet ordre : une offre déposée par cette personne (venue du portail
        # public) prime sur un simple rattachement institution (souvent vrai des deux à la
        # fois, ex: un bénévole devenu contact officiel ensuite).
        a_depose_offre = Offer.objects.filter(author=personne).exists()
        est_contact_institution = ContactInstitution.objects.filter(utilisateur=personne, actif=True).exists()
        if a_depose_offre:
            provenance = {"type": "portail", "detail": "A déposé une offre d'aide sur le portail public."}
        elif est_contact_institution:
            institutions_noms = ", ".join(
                ContactInstitution.objects.filter(utilisateur=personne, actif=True)
                .values_list('institution__nom', flat=True)
            )
            provenance = {"type": "institution", "detail": f"Contact de : {institutions_noms}"}
        else:
            provenance = {"type": "inconnu", "detail": "Compte créé directement (invitation par une équipe, ou origine non tracée)."}

        competences = [
            {
                "role_libelle": r.role.libelle,
                "competence_nom": r.competence.nom if r.competence_id else None,
                "zone_nom": r.zone.nom if r.zone_id else None,
                "responsabilite": r.responsabilite,
                "actif": r.actif,
                "depuis": r.date_debut,
            }
            for r in AffectationRoleOperationnel.objects.filter(utilisateur=personne).select_related('role', 'competence', 'zone')
        ]

        creneaux_qs = (
            DisponibilitePointEquipe.objects.filter(membre=personne)
            .select_related('point').order_by('-date')
        )
        creneaux = [
            {
                "point_id": str(c.point_id), "point_nom": c.point.nom,
                "date": c.date, "creneau": c.creneau, "creneau_libelle": c.get_creneau_display(),
            }
            for c in creneaux_qs
        ]
        aujourdhui = timezone.now().date()
        creneaux_aujourdhui = [c for c in creneaux if c["date"] == aujourdhui]

        affectations_points = [
            {
                "point_nom": a.point.nom,
                "statut": a.statut, "statut_libelle": a.get_statut_display(),
                "date_attendue": a.date_attendue, "date_reponse": a.date_reponse,
            }
            for a in AffectationPointBenevole.objects.filter(benevole=personne).select_related('point').order_by('-date_attendue')
        ]

        # Présence en centre ("arrivé en centre à telle heure", demande explicite) --
        # RegistrePresence.nom est un texte libre saisi au secrétariat, jamais un FK vers
        # User : rapprochement par nom complet, best-effort (voir docstring).
        nom_complet = f"{personne.first_name} {personne.last_name}".strip()
        if nom_complet:
            # RegistrePresence.nom chiffré (voir core/crypto_fields.py) -- icontains
            # impossible sur un ciphertext, filtrage côté Python après déchiffrement (décision
            # utilisateur du 2026-10-06).
            terme = nom_complet.lower()
            toutes = RegistrePresence.objects.filter(environment=environment).select_related('point').order_by('-date_arrivee')
            if crise_id:
                toutes = toutes.filter(point__crise_id=crise_id)
            ids = [p.id for p in toutes if terme in (p.nom or '').lower()]
            presences = toutes.filter(id__in=ids)
        else:
            presences = RegistrePresence.objects.none()
        presences_centre = [
            {
                "point_nom": p.point.nom,
                "date_arrivee": p.date_arrivee, "date_depart": p.date_depart,
            }
            for p in presences[:20]
        ]

        logement = None
        if crise_id:
            derniere = (
                AffectationLogementIntervenant.objects
                .filter(intervenant=personne, crise_id=crise_id)
                .select_related('point', 'offre')
                .first()
            )
            if derniere:
                logement = {
                    "type": "point" if derniere.point_id else "offre",
                    "nom": derniere.point.nom if derniere.point_id else derniere.offre.title,
                    "depuis": derniere.date_creation,
                }

        # "Depuis quand" : le plus ancien signal disponible tous azimuts (voir docstring),
        # jamais None sur une simple absence de créneaux/rôle si une affectation existe.
        dates_connues = [c["date"] for c in creneaux] + [a["date_attendue"].date() for a in affectations_points if a["date_attendue"]]
        dates_connues += [comp["depuis"].date() for comp in competences if comp["depuis"]]
        depuis = min(dates_connues) if dates_connues else None
        duree_jours = (aujourdhui - depuis).days if depuis else None

        def _serialiser_audit(qs):
            return [
                {
                    "date": a.date_action,
                    "action_code": a.action.code, "action_libelle": a.action.libelle,
                    "objet_type": a.objet_type, "objet_id": str(a.objet_id) if a.objet_id else None,
                    "commentaire": a.commentaire,
                    "adresse_ip": a.adresse_ip if voit_le_journal else None,
                    "succes": a.succes,
                }
                # Une liste déjà filtrée en Python (historique d'équipe) n'a pas de select_related : la
                # fiche répondait 500 dès qu'une équipe était précisée.
                for a in (qs.select_related('action') if hasattr(qs, 'select_related') else qs)[:100]
            ]

        # Historique du compte : ce qui est arrivé À ce compte (création, activation, reset mot
        # de passe...) -- objet_type=User ciblant CETTE personne.
        historique_compte = _serialiser_audit(
            AuditLog.objects.filter(objet_type='User', objet_id=personne.id).order_by('-date_action')
        ) if voit_le_journal else []
        # Historique d'activité : tout ce que CETTE personne a fait sur la plateforme (voir
        # docstring -- inclut les simples consultations, générées automatiquement par
        # AuditTraceMiddleware). Volontairement pas filtré sur `crise` : la plupart des
        # consultations génériques n'en portent pas (seuls certains audit_log() métier
        # explicites le renseignent), filtrer perdrait l'essentiel de ce fil.
        # notification-resume : polling de la cloche de notifications (toutes les 20s côté
        # frontend, voir admin-layout.component.ts) -- pur bruit de fond, jamais une action
        # significative, exclu pour que le fil reste lisible.
        historique_activite = _serialiser_audit(
            AuditLog.objects.filter(utilisateur=personne)
            .exclude(objet_type='notification-resume')
            .order_by('-date_action')
        ) if voit_le_journal else []
        # "Affecté à telle équipe" (ajout/retrait) : c'est quelqu'un D'AUTRE (le régulateur) qui
        # agit, donc absent de historique_activite (qui ne trace QUE les actions de la personne
        # elle-même) -- seul rapprochement possible, texte libre sur le nom complet dans le
        # commentaire de l'AuditLog de l'équipe (voir docstring, views.py TeamViewSet.
        # perform_update : "Membres — ajouté(s) : Prénom Nom / retiré(s) : ...").
        historique_equipe_evenements = (
            _serialiser_audit(
                # Commentaire chiffré : rapproché en Python.
                [a for a in AuditLog.objects.filter(objet_type='Team', objet_id=equipe_id).order_by('-date_action')
                 if nom_complet.lower() in (a.commentaire or '').lower()]
            ) if equipe_id and nom_complet else []
        )

        return Response({
            # Fiche nominative complète : nom, prénom, adresse ET téléphone d'une personne
            # réelle au même endroit. En zone DEMO tout y est pseudonymisé (sauf sa propre
            # fiche) : `User` est partagé entre les deux zones, donc sans ce masquage cette
            # page affichait en démonstration les coordonnées de vraies personnes.
            "identite": _identite_personne_affichable(personne, request),
            "provenance": provenance,
            "competences": competences,
            "creneaux": creneaux,
            "creneaux_aujourdhui": creneaux_aujourdhui,
            "affectations_points": affectations_points,
            "presences_centre": presences_centre,
            "logement": logement,
            "engagement": {"depuis": depuis, "duree_jours": duree_jours},
            "historique_compte": historique_compte,
            "historique_activite": historique_activite,
            "historique_equipe_evenements": historique_equipe_evenements,
        })


class SuiviMaterielEvenementViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Suivi d'état/maintenance d'une offre de matériel ("fiche matériel", 24/09) -- voir
    SuiviMaterielEvenement.__doc__. Écriture réservée aux acteurs institutionnels (même
    logique que RegistrePresenceViewSet/AffecterLogementView : c'est le régulateur qui
    constate/déclare une panne, pas le propriétaire du matériel lui-même)."""

    queryset = SuiviMaterielEvenement.objects.select_related('offre', 'cree_par').all()
    serializer_class = SuiviMaterielEvenementSerializer
    filterset_fields = ['offre']

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """Lu par les acteurs institutionnels, et par le propriétaire du matériel pour le sien
        (22/12/2026 : tout compte connecté lisait le suivi de tout le parc)."""
        qs = super().get_queryset()
        if effective_role_or_none(self.request) in INSTITUTIONAL_TYPES:
            return qs
        return qs.filter(offre__author=self.request.user)

    def perform_create(self, serializer):
        evenement = serializer.save(cree_par=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="SuiviMaterielEvenement",
            objet_id=evenement.id,
            commentaire=f"Suivi matériel « {evenement.offre.title} » : {evenement.get_etat_display()}",
        )


class FicheMaterielView(generics.GenericAPIView):
    """Fiche d'une offre de matériel, ouverte depuis Ressources mobilisées (24/09, pendant du
    "Détail" côté personne) : infos de la source (offre de prêt), propriétaire, état actuel et
    historique de maintenance, historique d'activité. Les photos/documents ne sont PAS ici --
    déjà servis par leurs propres endpoints (OfferViewSet.preview, OfferPhotoViewSet,
    DocumentViewSet, tous déjà génériques et filtrables par offre), le frontend les appelle
    directement plutôt que de les dupliquer dans cette réponse."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        offre_id = request.query_params.get('offre')
        if not offre_id:
            return Response({"error": "offre est requis."}, status=status.HTTP_400_BAD_REQUEST)
        offre = drf_get_object_or_404(Offer, pk=offre_id, environment=get_active_environment(request))
        # L'offre visible en liste, celle d'une de mes équipes, ou d'une crise dont on est membre.
        from . import role_crise
        miennes = role_crise.institutions_de(request)
        if not (offres_visibles(request, Offer.objects.filter(pk=offre.pk)).exists()
                or offre.assigned_teams.filter(institution_id__in=miennes).exists()
                or (offre.crisis_id and role_crise.est_membre(request, offre.crisis))):
            raise PermissionDenied("Cette offre ne relève pas de votre structure.")

        evenements_qs = (
            SuiviMaterielEvenement.objects.filter(offre=offre)
            .select_related('cree_par').order_by('-date_creation')
        )
        evenements = [
            {
                "id": str(e.id),
                "etat": e.etat, "etat_libelle": e.get_etat_display(),
                "commentaire": e.commentaire,
                "reparateur_nom": e.reparateur_nom, "reparateur_contact": e.reparateur_contact,
                "lieu_reparation": e.lieu_reparation, "date_reparation": e.date_reparation,
                "cout_reparation": e.cout_reparation,
                "cree_par_nom": (
                    nom_affichable(e.cree_par, request) or e.cree_par.email
                    if e.cree_par else None
                ),
                "date_creation": e.date_creation,
            }
            for e in evenements_qs
        ]
        etat_actuel = evenements[0] if evenements else None

        historique = [
            {
                "date": a.date_action,
                "action_code": a.action.code, "action_libelle": a.action.libelle,
                "commentaire": a.commentaire,
                "succes": a.succes,
            }
            for a in AuditLog.objects.filter(objet_type='Offer', objet_id=offre.id).select_related('action').order_by('-date_action')[:100]
        ]

        return Response({
            "identite": {
                "id": str(offre.id),
                "titre": offre.title,
                "description": offre.description,
                "materiel_type": offre.materiel_type,
                "materiel_catalogue_nom": offre.materiel_catalogue.nom if offre.materiel_catalogue_id else None,
                "quantite": offre.quantite,
                "unite": offre.unite,
                "immatriculation": offre.immatriculation,
                "nombre_places_assises": offre.nombre_places_assises,
                "has_photo": bool(offre.photo),
                "status": offre.status, "status_libelle": offre.get_status_display(),
                "actif": offre.actif,
            },
            "proprietaire": {
                "nom": f"{offre.first_name_offer} {offre.last_name_offer}".strip(),
                "email": offre.email_offer,
                "telephone": offre.phone_offer,
            },
            "etat_actuel": etat_actuel,
            "evenements": evenements,
            "historique_activite": historique,
        })


class RegistrePresenceViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Registre de présence ("secrétariat") d'un point opérationnel."""

    queryset = RegistrePresence.objects.select_related("point", "enregistre_par", "declaration_securite").all()
    serializer_class = RegistrePresenceSerializer
    filterset_fields = ["point", "type_personne"]

    def get_queryset(self):
        """Noms et commentaires des personnes accueillies : l'équipe du point, ou une institution
        membre de la crise (22/12/2026 : tout compte connecté les lisait, partout)."""
        from . import role_crise
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Le point demandé d'abord : la liste sert surtout à l'écran d'un centre.
        concernes = qs.values('point_id')
        if self.kwargs.get('pk'):
            concernes = qs.filter(pk=self.kwargs['pk']).values('point_id')
        elif self.request.query_params.get('point'):
            concernes = [self.request.query_params['point']]
        points = [p.pk for p in PointOperationnel.objects.filter(
                      pk__in=concernes).select_related('crise', 'equipe')
                  if _peut_gerer_stock_point(self.request, p)
                  or (get_effective_role(self.request) in INSTITUTIONAL_TYPES
                      and p.crise_id and role_crise.est_membre(self.request, p.crise))]
        return qs.filter(point_id__in=points)

    def _can_manage(self, request, point):
        return _peut_gerer_stock_point(request, point)

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer une arrivée."
            )
        entree = serializer.save(enregistre_par=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RegistrePresence",
            objet_id=entree.id,
            crise=entree.point.crise,
            commentaire=f"Arrivée « {entree.get_type_personne_display()} » ({entree.nombre}) sur le point {entree.point.nom}",
        )

    def perform_update(self, serializer):
        if not self._can_manage(self.request, serializer.instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier le registre."
            )
        serializer.save()

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier le registre."
            )
        instance.delete()

    @action(detail=True, methods=["post"])
    def sortie(self, request, pk=None):
        """Marque une sortie (date_depart=maintenant) — ne retire pas la ligne, garde la trace
        du passage."""
        entree = self.get_object()
        if not self._can_manage(request, entree.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer une sortie."
            )
        if entree.date_depart is not None:
            return Response({"error": "Cette sortie est déjà enregistrée."}, status=status.HTTP_400_BAD_REQUEST)

        entree.date_depart = timezone.now()
        entree.save()
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="RegistrePresence",
            objet_id=entree.id,
            crise=entree.point.crise,
            commentaire=f"Sortie « {entree.get_type_personne_display()} » du point {entree.point.nom}",
        )
        return Response(RegistrePresenceSerializer(entree, context={'request': request}).data)


class DeclarationSecuriteViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py
    """"Je suis en sécurité" : création publique ouverte à tous, avec ou sans centre d'accueil
    — soit une auto-déclaration générique (ex: "je ne suis pas sur place, ne me cherchez pas"),
    soit une entrée en centre d'accueil (déclarée par la personne elle-même depuis le centre,
    ou recensée par un opérateur du secrétariat) : les deux passent par le même formulaire
    public, sans distinction de permission entre les deux à la création. Lecture/modification/
    suppression réservées aux acteurs institutionnels : ce sont des coordonnées personnelles,
    pas un contenu public à lister librement."""

    queryset = DeclarationSecurite.objects.select_related('crise', 'centre_accueil', 'declare_par').all()
    serializer_class = DeclarationSecuriteSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        if self.action == 'mes_declarations':
            return [permissions.IsAuthenticated()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOwnDeclarationOrInstitutional()]
        return [IsInstitutionalActor()]

    def get_queryset(self):
        # Exclusion totale hors zone sur la LISTE par défaut uniquement (pas de résumé,
        # contrairement à Request) : une déclaration "je suis en sécurité" est une coordonnée
        # personnelle. Ne s'applique pas à retrieve/update/destroy/vue_mairie/mes_declarations :
        # vue_mairie fait déjà son propre filtrage par géocodage inverse (les déclarations
        # rattachées à un centre n'ont pas d'epci/departement/region_code propres) ;
        # update/destroy doivent rester visibles pour laisser IsOwnDeclarationOrInstitutional
        # distinguer 403 (trouvé, refusé) de 404 (jamais visible) ; mes_declarations doit
        # retrouver la déclaration de son auteur quelle que soit sa zone.
        qs = super().get_queryset()
        if self.action != 'list':
            return qs
        zone_qs = filter_queryset_to_viewer_zone(self.request, qs)
        user = self.request.user
        if user.is_authenticated:
            return (qs.filter(declare_par=user) | zone_qs).distinct()
        return zone_qs

    PERSONNES_MAX_PAR_DECLARATION = 30
    DECLARATIONS_ANONYMES_PAR_HEURE = 60

    def _enregistrer_arrivee_centre(self, declaration, centre, enregistre_par):
        """Crée l'entrée de registre de présence d'un centre et la rattache à la déclaration
        — factorisé car appelé à la fois à la création et lors d'un changement de situation
        vers EN_CENTRE (arrivée dans un centre, éventuellement après en avoir quitté un autre)."""
        commentaire = declaration.commentaire or ''
        if declaration.regime_alimentaire_specifique:
            avertissement = "⚠ Régime alimentaire spécifique déclaré — se rapprocher du déclarant."
            commentaire = f"{commentaire}\n{avertissement}" if commentaire else avertissement
        registre = RegistrePresence.objects.create(
            point=centre,
            type_personne=TypePersonneAccueillie.EVACUE,
            nom=f"{declaration.prenom_referent} {declaration.nom_referent}".strip(),
            nombre=declaration.nombre_adultes + declaration.nombre_enfants,
            commentaire=commentaire or None,
            enregistre_par=enregistre_par,
            environment=declaration.environment,
        )
        declaration.registre_presence = registre
        declaration.save(update_fields=['registre_presence'])

    def perform_create(self, serializer):
        centre = serializer.validated_data.get('centre_accueil')
        # Une entrée saisie depuis le secrétariat d'un centre n'envoie pas `crise` (le centre
        # la détermine déjà sans ambiguïté) — contrairement au formulaire public "je suis en
        # sécurité", qui la fait choisir explicitement. Sans cette déduction, la création
        # échouait systématiquement en 400 pour toute saisie côté secrétariat (crise absente
        # du payload, champ pourtant obligatoire en base).
        if not serializer.validated_data.get('crise'):
            if centre is None:
                raise ValidationError({"crise": "Ce champ est obligatoire."})
            serializer.validated_data['crise'] = centre.crise
        # Formulaire ouvert à tous, sans compte (22/12/2026) : un seul envoi annonçant 5 000
        # personnes affichait un centre plein sur la carte publique. Le centre est celui de la
        # crise indiquée, et un foyer ne se déclare pas par centaines ; le secrétariat d'un
        # centre, lui, saisit un groupe entier.
        if centre is not None and centre.crise_id and centre.crise_id != serializer.validated_data['crise'].pk:
            raise ValidationError({"centre_accueil": "Ce centre n'appartient pas à cette crise."})
        personnes = (serializer.validated_data.get('nombre_adultes') or 0) \
            + (serializer.validated_data.get('nombre_enfants') or 0)
        if personnes > self.PERSONNES_MAX_PAR_DECLARATION \
                and effective_role_or_none(self.request) not in INSTITUTIONAL_TYPES:
            raise ValidationError({"nombre_adultes": (
                f"Une déclaration couvre au plus {self.PERSONNES_MAX_PAR_DECLARATION} personnes. "
                "Pour un groupe plus nombreux, adressez-vous à l'accueil du centre.")})
        declare_par = self.request.user if self.request.user.is_authenticated else None
        if declare_par is None:
            # Sans compte : un plafond par réseau, assez haut pour un centre d'accueil où tout le
            # monde déclare depuis le même Wi-Fi, assez bas pour arrêter un envoi en boucle (chaque
            # déclaration prévient les contacts de toutes les institutions de la crise).
            from django.core.cache import cache

            from .audit import get_client_ip
            cle = f"declaration-securite-anonyme:{get_client_ip(self.request) or 'inconnue'}"
            cache.add(cle, 0, 3600)
            if cache.incr(cle) > self.DECLARATIONS_ANONYMES_PAR_HEURE:
                from rest_framework.exceptions import Throttled
                raise Throttled(detail="Trop de déclarations depuis ce réseau. Réessayez dans un moment, "
                                       "ou adressez-vous à l'accueil du centre.")
        declaration = serializer.save(
            declare_par=declare_par,
            environment=get_active_environment(self.request),
        )

        # Résout epci_code/departement_code/region_code une seule fois ici — même correctif
        # que RequestViewSet.perform_create (voir son commentaire) : nécessaire pour exclure
        # une déclaration hors zone (object_in_viewer_zone) au-delà du seul niveau commune.
        if declaration.commune_code and not declaration.epci_code:
            secteur = commune_secteur_codes(declaration.commune_code)
            declaration.epci_code = secteur["epci_code"]
            declaration.departement_code = secteur["departement_code"]
            declaration.region_code = secteur["region_code"]
            declaration.save(update_fields=["epci_code", "departement_code", "region_code"])

        if centre is not None:
            self._enregistrer_arrivee_centre(declaration, centre, declare_par)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="DeclarationSecurite",
            objet_id=declaration.id,
            crise=declaration.crise,
            commentaire=(
                f"Déclaration de sécurité : {declaration.prenom_referent} {declaration.nom_referent}"
                + (f" — centre {centre.nom}" if centre else " — auto-déclaration")
            ),
        )
        _notifier_institutions_impliquees_crise(
            self.request, declaration.crise, "Nouvelle déclaration de sécurité",
            f"{declaration.prenom_referent} {declaration.nom_referent} s'est déclaré(e) en sécurité"
            + (f" au centre {centre.nom}" if centre else "") + ".",
        )

    def perform_update(self, serializer):
        """Permet à l'auteur de faire évoluer sa propre situation (arrivée/départ d'un centre
        d'accueil, relogement, hors zone...) — synchronise le registre de présence du centre
        en conséquence, exactement comme le ferait un opérateur du secrétariat côté centre."""
        declaration_avant = serializer.instance
        ancien_registre = declaration_avant.registre_presence
        ancien_centre_id = declaration_avant.centre_accueil_id

        declaration = serializer.save()

        nouveau_centre = declaration.centre_accueil
        quitte_le_centre = (
            ancien_registre is not None
            and ancien_registre.date_depart is None
            and (declaration.situation != SituationDeclarant.EN_CENTRE or declaration.centre_accueil_id != ancien_centre_id)
        )
        if quitte_le_centre:
            ancien_registre.date_depart = timezone.now()
            ancien_registre.save(update_fields=['date_depart'])

        arrive_en_centre = (
            declaration.situation == SituationDeclarant.EN_CENTRE
            and nouveau_centre is not None
            and (quitte_le_centre or ancien_centre_id != nouveau_centre.id or ancien_registre is None)
        )
        if arrive_en_centre:
            enregistre_par = self.request.user if self.request.user.is_authenticated else declaration.declare_par
            self._enregistrer_arrivee_centre(declaration, nouveau_centre, enregistre_par)

        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="DeclarationSecurite",
            objet_id=declaration.id,
            crise=declaration.crise,
            commentaire=(
                f"Déclaration de sécurité mise à jour : {declaration.prenom_referent} {declaration.nom_referent}"
                f" — {declaration.get_situation_display()}"
            ),
        )
        _notifier_institutions_impliquees_crise(
            self.request, declaration.crise, "Déclaration de sécurité mise à jour",
            f"{declaration.prenom_referent} {declaration.nom_referent} : {declaration.get_situation_display()}.",
        )

    @action(detail=True, methods=["post"], url_path="contact", permission_classes=[permissions.IsAuthenticated])
    def completer_contact(self, request, pk=None):
        """Ajoute après coup l'email ou le téléphone d'une admission enregistrée sans contact
        (24/11/2026). Seul le contact change : pas de passage par perform_update, qui
        recalculerait la présence au centre."""
        declaration = self.get_object()
        centre = declaration.centre_accueil
        autorise = (
            IsInstitutionalActor().has_permission(request, self)
            or declaration.declare_par_id == request.user.id
            or (centre is not None and _peut_gerer_stock_point(request, centre))
        )
        if not autorise:
            return Response({"detail": "Vous ne pouvez pas modifier cette admission."}, status=status.HTTP_403_FORBIDDEN)
        from .serializers import telephone_valide
        contact = str(request.data.get("contact_referent") or "").strip()
        try:
            telephone = telephone_valide(request.data.get("telephone_referent"))
        except ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        if not contact and not telephone:
            return Response({"contact_referent": "Indiquez un email ou un téléphone."}, status=status.HTTP_400_BAD_REQUEST)
        if len(contact) > 255:
            return Response({"contact_referent": "255 caractères au plus."}, status=status.HTTP_400_BAD_REQUEST)
        if contact:
            from django.core.validators import validate_email
            try:
                validate_email(contact)
            except DjangoValidationError:
                return Response({"contact_referent": "Adresse email invalide."}, status=status.HTTP_400_BAD_REQUEST)
        champs = set()
        ancien = (declaration.contact_referent or "").strip()
        if contact:
            # Un ancien contact sans « @ » est un numéro (champ unique avant le 24/11/2026) : il
            # passe dans le téléphone plutôt que d'être écrasé par l'email.
            if ancien and "@" not in ancien and not telephone and not (declaration.telephone_referent or "").strip():
                declaration.telephone_referent = ancien
                champs.add("telephone_referent")
            declaration.contact_referent = contact
            champs.add("contact_referent")
        if telephone:
            declaration.telephone_referent = telephone
            champs.add("telephone_referent")
        declaration.save(update_fields=sorted(champs))
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="DeclarationSecurite",
            objet_id=declaration.id, crise=declaration.crise,
            commentaire=f"Contact complété : {declaration.prenom_referent} {declaration.nom_referent}",
        )
        return Response({"id": str(declaration.id), "contact_a_completer": False,
                         "email_manquant": "@" not in (declaration.contact_referent or ""),
                         "telephone_manquant": not (declaration.telephone_referent or "").strip()})

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Déclarations "je suis en sécurité" liées à un centre d'accueil situé dans la
        commune de l'institution de l'utilisateur appelant — les auto-déclarations sans centre
        (ex: "je ne suis pas sur place") n'ont pas de localisation exploitable et ne peuvent
        pas être rattachées à une commune, elles sont donc exclues ici plutôt que remontées à
        tort. Reverse-géocodage mis en cache (voir geo_lookup), un appel par centre distinct
        au pire, pas par déclaration."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code

        queryset = self.get_queryset().filter(centre_accueil__isnull=False)
        matching_ids = [
            d.id for d in queryset
            if d.centre_accueil.location and commune_code_from_point(d.centre_accueil.location) == commune_code
        ]
        declarations = self.get_queryset().filter(id__in=matching_ids)
        return Response(self.get_serializer(declarations, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated])
    def mes_declarations(self, request):
        """Déclarations enregistrées par l'utilisateur connecté lui-même — accessible à
        n'importe quel compte authentifié, pas seulement aux acteurs institutionnels
        (symétrique à Offer/Request/Crisis my_requests-like `?auteur_email=`) : quelqu'un qui
        remplit le formulaire public doit pouvoir retrouver sa propre déclaration, même sans
        droits institutionnels pour voir celles des autres."""
        declarations = self.get_queryset().filter(declare_par=request.user)
        return Response(self.get_serializer(declarations, many=True).data)


def _notifier_institutions_impliquees_crise(request, crise, titre, message):
    """Angle mort relevé en audit : clôture/réouverture d'une crise ne notifiait personne
    (seul un audit_log était écrit) — les équipes/institutions impliquées l'apprenaient en
    rouvrant l'écran. Notifie chaque contact actif de chaque institution ayant une
    implication VALIDÉE (IMPLIQUE ou ACTEUR) sur cette crise : une institution dont la
    proposition attend encore, ou a été refusée, ne reçoit pas ce qui s'y passe (22/12/2026)."""
    institution_ids = ImplicationInstitution.objects.filter(
        crise=crise, actif=True, statut=StatutImplication.VALIDEE,
    ).values_list('institution_id', flat=True).distinct()
    contacts = ContactInstitution.objects.filter(institution_id__in=institution_ids, actif=True)
    for contact in contacts:
        if contact.utilisateur_id == request.user.id:
            continue
        Notification.objects.create(
            utilisateur=contact.utilisateur, titre=titre, message=message,
            environment=crise.environment, crise=crise,
        )


def _regulateurs_aut_locale_de_la_crise(crise):
    """Comptes AUT_LOCALE rattachés (ContactInstitution actif) à une institution elle-même
    impliquée (validée, active) sur `crise` — destinataires de la notification de demande de
    validation d'une déclaration ACTEUR non-AUT_LOCALE, et seuls comptes ensuite autorisés à la
    valider/refuser (voir is_regulateur_aut_locale_de_la_crise, core/permissions.py)."""
    institution_ids = ImplicationInstitution.objects.filter(
        crise=crise, statut=StatutImplication.VALIDEE, actif=True,
    ).values_list('institution_id', flat=True)
    user_ids = ContactInstitution.objects.filter(
        institution_id__in=institution_ids, actif=True,
    ).values_list('utilisateur_id', flat=True)
    return User.objects.filter(id__in=user_ids, type=UserRole.LOCAL_AUTHORITY)


def _notifier_demande_validation_implication(request, implication):
    """Prévient les régulateurs de la collectivité qu'une institution propose son renfort.

    Notification dans l'application ET email, à chaque régulateur AUT_LOCALE de la crise.

    **Les deux cas sont notifiés, et c'est le changement du 12/11/2026.** Une déclaration
    d'association reste en attente et appelle une décision ; celle d'une collectivité est
    acquise d'emblée. On ne prévenait que la première — personne n'apprenait donc qu'une
    mairie voisine venait d'engager ses moyens, ce qui est pourtant l'information la plus
    utile de la journée.

    La notification porte une **fiche** (`details`) : qui propose, quand, sur quoi, et ce
    qu'on attend du lecteur. Le résumé seul obligeait à retrouver dans la crise de quoi on
    lui parlait."""
    en_attente = implication.statut == StatutImplication.EN_ATTENTE
    institution = implication.institution
    themes = ", ".join(t.nom for t in implication.themes.all()) or "non précisé"

    if en_attente:
        titre = f"Renfort proposé par {institution.nom} — à valider"
        message = (
            f"{institution.nom} propose son renfort sur la crise « {implication.crise.name} » "
            "et attend votre accord pour intervenir."
        )
        attendu = "Votre accord est nécessaire avant toute intervention de leur part."
    else:
        titre = f"{institution.nom} intervient sur « {implication.crise.name} »"
        message = (
            f"{institution.nom} s'est déclarée acteur sur la crise "
            f"« {implication.crise.name} ». Aucune validation n'est requise."
        )
        attendu = "Aucune action attendue : cette déclaration est acquise."

    details = [
        {"libelle": "Qui", "valeur": institution.nom},
        {"libelle": "Type d'organisation",
         "valeur": getattr(institution.type, "libelle", "—")},
        {"libelle": "Quand",
         "valeur": timezone.localtime(implication.date_creation).strftime("%d/%m/%Y à %H:%M")},
        {"libelle": "Crise", "valeur": implication.crise.name},
        {"libelle": "Sur quels besoins", "valeur": themes},
        {"libelle": "Comment les joindre",
         "valeur": " · ".join(filter(None, [institution.telephone, institution.email]))
                   or "Aucune coordonnée renseignée"},
        {"libelle": "Ce qui est attendu de vous", "valeur": attendu},
    ]
    # Venue hors de son périmètre d'intervention, à titre exceptionnel (16/12/2026).
    from .models import Mobilisation, STATUTS_MOBILISATION_OUVERTS
    exceptionnelle = Mobilisation.objects.filter(
        institution=institution, crise=implication.crise, statut__in=STATUTS_MOBILISATION_OUVERTS,
        hors_perimetre=True).first()
    if exceptionnelle is not None:
        details.insert(1, {"libelle": "Hors de son périmètre habituel",
                           "valeur": f"À titre exceptionnel. Motif : {exceptionnelle.motif_hors_perimetre}"})
    if implication.commentaire:
        details.insert(5, {"libelle": "Ce qu'ils proposent", "valeur": implication.commentaire})
    if implication.aides_proposees:
        from .aides_renfort import libelles
        details.insert(5, {"libelle": "Ce qu'ils mettent à disposition",
                           "valeur": " · ".join(libelles(implication.aides_proposees))})

    for user in _regulateurs_aut_locale_de_la_crise(implication.crise):
        Notification.objects.create(
            utilisateur=user, titre=titre, message=message, environment=implication.environment,
            crise=implication.crise, details=details,
            lien=f"/admin/crises?id={implication.crise_id}",
            lien_libelle="Ouvrir la crise",
        )
        if user.email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[user.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email validation implication : {e}")


def _nommer_communes(codes) -> list:
    """[{code, nom}] pour des codes INSEE — un code nu n'est pas lisible dans une trace."""
    from .zone_scoping import _nommer
    return _nommer(set(codes)) if codes else []


def _notifier_verdict_implication(request, implication, valide: bool, resume: str = ""):
    """Angle mort relevé en audit : l'institution déclarante était notifiée à la soumission
    (_notifier_demande_validation_implication) mais jamais du verdict — elle devait revenir
    vérifier elle-même. Notifie chaque contact actif de l'institution déclarante."""
    verbe = "validée" if valide else "refusée"
    titre = f"Votre déclaration acteur sur « {implication.crise.name} » a été {verbe}"
    message = (
        f"La déclaration acteur opérationnel de {implication.institution.nom} sur la crise "
        f"« {implication.crise.name} » a été {verbe} par un régulateur."
    )
    if resume:
        # Commune par commune : « validée » ne dit plus où, et c'est la seule chose utile.
        message = (
            f"Déclaration de {implication.institution.nom} sur la crise "
            f"« {implication.crise.name} » : {resume}."
        )
    destinataires = User.objects.filter(
        id__in=ContactInstitution.objects.filter(
            institution=implication.institution, actif=True,
        ).values_list('utilisateur_id', flat=True),
    )
    for user in destinataires:
        Notification.objects.create(
            utilisateur=user, titre=titre, message=message, environment=implication.environment,
            crise=implication.crise,
        )
        if user.email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[user.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email verdict implication : {e}")


def _etendre_zone_crise_pour_implication(implication, partielle=False):
    """Décision utilisateur du 2026-09-18 : une commune/EPCI qui se raccroche à une crise
    (IMPLIQUE ou ACTEUR, quel que soit le sens du changement — se déclarer directement, ou
    passer d'ACTEUR à IMPLIQUE) doit voir la zone de la crise s'étirer automatiquement sur son
    propre territoire, sans geste manuel supplémentaire côté régulateur.

    Ne fait qu'étendre `Crisis.zone_communes` (le champ réellement utilisé par le scoping zone
    ailleurs dans l'app, ex. SatelliteViewSet.supervision) — ne recalcule PAS `zone_secteurs`
    (le polygone affiché sur la carte, composé côté frontend depuis les contours officiels
    geo.api.gouv.fr, voir la docstring de Crisis.zone_departements) : porter ce calcul
    géométrique en Python aurait dupliqué une logique déjà éprouvée côté client pour un gain
    incertain. Le prochain geste de recalcul de zone côté frontend (crises.component.ts)
    reprendra automatiquement ce commune_code, déjà présent dans la liste. Idempotent — appelée
    depuis perform_create/valider/perform_update, ne fait rien si déjà à jour."""
    if implication.statut != StatutImplication.VALIDEE:
        return
    # En renfort, la collectivité vient aider AILLEURS : sa propre commune n'est pas touchée,
    # et l'ajouter à la zone de la crise la déclarerait sinistrée (17/11/2026).
    if implication.renfort:
        return
    # Une association acceptée vient aider : le siège de l'association n'est pas sinistré pour
    # autant (15/12/2026). Seules les collectivités publiques étendent la zone.
    if not _institution_est_publique(implication.institution):
        return
    commune_code = implication.institution.commune_code
    if not commune_code:
        return

    # `partielle` : la commune a choisi de n'entrer que par une zone qu'elle dessinera. Son
    # code est inscrit quand même (il porte les droits), sans son contour entier. Le premier
    # contributeur fait foi : une commune déjà présente n'est pas réattribuée.
    from . import zones_crise
    zones_crise.marquer_commune(
        implication.crise, commune_code, implication.institution, implication.environment,
        partielle=partielle,
    )


def _resume_reglage(implication, code) -> str:
    """« thèmes : Évacuation, Hébergement ; gestion déléguée ; secteur : Bourg »."""
    from . import accords_communes
    acceptes = accords_communes.themes_acceptes(implication, code)
    noms = sorted(Besoin.objects.filter(id__in=acceptes).values_list("nom", flat=True)) if acceptes else []
    morceaux = [f"thèmes : {', '.join(noms)}" if noms else ""]
    if accords_communes.mode(implication, code) == accords_communes.GESTION:
        morceaux.append("gestion du secteur déléguée")
    secteur = accords_communes.zone(implication, code)
    if secteur is not None:
        morceaux.append(f"secteur : {secteur.nom}")
    return " ; ".join(m for m in morceaux if m)


def proposer_aide_pour(request, crise, institution, data, *, contexte=None, apres=None):
    """« Nous proposons notre aide sur cette crise », une fois l'appelant reconnu (droits et
    étendue vérifiés par l'appelant). Partagé par `CrisisViewSet.proposer_aide` et la
    mobilisation d'une association (core/views_mobilisations.py), qui passe ses équipes et son
    matériel dans `data` et se rattache la proposition par `apres`."""
    existante = ImplicationInstitution.objects.filter(
        crise=crise, institution=institution, actif=True,
        type_implication=TypeImplication.ACTEUR,
    ).first()
    if existante is not None:
        etats = {
            StatutImplication.EN_ATTENTE: "Votre proposition a déjà été transmise et "
                                          "attend la réponse de la collectivité.",
            StatutImplication.VALIDEE: "Votre institution est déjà acteur sur cette crise.",
            StatutImplication.REFUSEE: "Une proposition précédente a été refusée pour "
                                       "cette crise. Prenez contact avec la collectivité "
                                       "avant d'en déposer une nouvelle.",
        }
        return Response({"error": etats.get(existante.statut, "Proposition déjà déposée."),
                         "statut": existante.statut},
                        status=status.HTTP_409_CONFLICT)

    from . import aides_renfort
    try:
        aides = aides_renfort.nettoyer(data.get("aides"))
    except ValueError as erreur:
        return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        materiel = aides_renfort.nettoyer_materiel(data.get("materiel"))
    except ValueError as erreur:
        return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
    # Les équipes que l'association engage : rattachées à la crise quand une mairie l'accepte.
    equipes = list(Team.objects.filter(pk__in=[e for e in (data.get("equipes") or []) if e])
                   .filter(Q(institution=institution) | Q(institution_delegataire=institution)))
    if len(equipes) != len(set(e for e in (data.get("equipes") or []) if e)):
        return Response({"error": "Seules les équipes de votre institution peuvent être engagées."},
                        status=status.HTTP_400_BAD_REQUEST)

    themes = data.get("themes") or []
    if not themes and not aides:
        return Response(
            {"error": "Indiquez au moins un besoin sur lequel vous pouvez intervenir : "
                      "c'est ce qui permet à la collectivité de savoir ce que vous "
                      "apportez."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    statut = (StatutImplication.VALIDEE if _institution_est_publique(institution)
              else StatutImplication.EN_ATTENTE)
    # Une commune qui dit AVEC QUOI elle aide vient en renfort (17/11/2026) : elle n'est
    # pas sinistrée, sa commune n'entre pas dans la zone, et chaque commune d'accueil donne
    # son accord. Sans aides nommées, l'ancien geste garde son sens d'origine.
    type_code = (getattr(institution.type, "code", "") or "").upper()
    renfort = bool(aides) and type_code in ("MAIRIE", "EPCI")
    # Une collectivité sans rapport de territoire avec la crise vient toujours en renfort
    # (22/12/2026), qu'elle ait nommé ses aides ou non.
    if _institution_est_publique(institution) and role_crise.loin_de_la_crise(crise, institution):
        renfort = True
    communes = []
    if renfort:
        statut = StatutImplication.EN_ATTENTE
        if institution.commune_code and institution.commune_code in (crise.zone_communes or []):
            statut, communes = StatutImplication.VALIDEE, [institution.commune_code]
    implication = ImplicationInstitution.objects.create(
        crise=crise, institution=institution, utilisateur=request.user,
        type_implication=TypeImplication.ACTEUR, statut=statut,
        commentaire=(data.get("message") or "").strip() or None,
        environment=get_active_environment(request),
        renfort=renfort, communes=communes, aides_proposees=aides, materiel_engage=materiel,
    )
    implication.themes.set(Besoin.objects.filter(pk__in=themes))
    implication.equipes_engagees.set(equipes)
    _etendre_zone_crise_pour_implication(implication)
    # Dans les deux cas : une collectivité qui engage ses moyens est l'information la
    # plus utile de la journée pour celles qui pilotent, même si aucune validation n'est
    # requise (demande du 12/11/2026).
    _notifier_demande_validation_implication(request, implication)

    audit_log(
        request=request, action_code="CREATION",
        objet_type="ImplicationInstitution", objet_id=implication.id, crise=crise,
        commentaire=(f"{institution.nom} propose son aide sur « {crise.name} »"
                     + (" (en attente de validation)"
                        if statut == StatutImplication.EN_ATTENTE else "")),
    )
    if apres is not None:
        apres(implication)
    return Response(
        ImplicationInstitutionSerializer(implication, context=contexte or {"request": request}).data,
        status=status.HTTP_201_CREATED,
    )


def _engager_equipes(request, implication):
    """Une fois l'association acceptée, ses équipes engagées sont rattachées à la crise, avec
    leurs spécialités (AffectationCompetence) : c'est ce qui les fait suggérer sur les dossiers."""
    if implication.statut != StatutImplication.VALIDEE:
        return 0
    # Issue d'une mobilisation : rien ne part avant la validation par le bureau (15/12/2026).
    from .mobilisations import doit_attendre_le_bureau
    if doit_attendre_le_bureau(implication):
        return 0
    crise = implication.crise
    rattachees = 0
    for team in implication.equipes_engagees.all():
        if implication.institution_id not in (team.institution_id, team.institution_delegataire_id):
            continue
        if team.assigned_crises.filter(pk=crise.pk).exists():
            continue
        _rattacher_equipe_a_crise(team, crise, exiger=False)
        if not team.assigned_crises.filter(pk=crise.pk).exists():
            continue   # implication d'avant le 15/12, jamais acceptée par une mairie
        affecter_competences_aux_crises(team, request)
        _notifier_membres_equipe(
            request, team, "Équipe engagée sur une crise",
            f"Votre association a été acceptée sur la crise « {crise.name} » : votre équipe y est rattachée.",
        )
        rattachees += 1
    return rattachees


class ImplicationInstitutionViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):
    """Rattachement d'une institution à une crise : impliquée et/ou acteur opérationnel."""

    # responsable_nom/themes_libelles déréférencent responsable (FK) et themes (M2M), absents
    # du select_related/prefetch_related existant.
    queryset = ImplicationInstitution.objects.select_related(
        "institution", "crise", "utilisateur", "responsable"
    ).prefetch_related("themes").all()
    serializer_class = ImplicationInstitutionSerializer
    filterset_fields = ["crise", "institution", "type_implication", "actif"]

    def get_permissions(self):
        if self.action in ("create", "valider", "refuser", "decider", "regler"):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """15/12/2026 : toutes les implications de toutes les crises étaient lisibles par tout
        compte connecté (responsables, commentaires, aides). On voit désormais celles de ses
        institutions, et toutes celles d'une crise dont on est membre (core/role_crise.py)."""
        from . import role_crise
        qs = super().get_queryset()
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return qs
        miennes = role_crise.institutions_de(self.request)
        filtre = Q(institution_id__in=miennes)
        # Une déclaration précise (valider, refuser, décider, régler…) : lisible par tout membre
        # de sa crise, dont la mairie touchée qui ne s'est pas déclarée (règle du 17/11/2026 :
        # elle décide chez elle sans s'être déclarée). Chaque action vérifie ensuite ses droits.
        pk = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        if pk:
            try:
                objet = ImplicationInstitution.objects.select_related("crise").filter(pk=uuid.UUID(str(pk))).first()
            except ValueError:
                objet = None
            if objet is not None and role_crise.est_membre(self.request, objet.crise):
                return qs
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            try:
                crise = Crisis.objects.filter(pk=uuid.UUID(str(crise_id))).first()
            except ValueError:
                crise = None
            if crise is not None and role_crise.est_membre(self.request, crise):
                return qs
        else:
            crises = set(ImplicationInstitution.objects.filter(
                institution_id__in=miennes, actif=True, statut=StatutImplication.VALIDEE,
            ).values_list("crise_id", flat=True)) | set(Crisis.objects.filter(
                author=self.request.user).values_list("id", flat=True))
            filtre |= Q(crise_id__in=crises)
        return qs.filter(filtre)

    def perform_create(self, serializer):
        institution = serializer.validated_data.get("institution")

        is_own_institution = ContactInstitution.objects.filter(
            utilisateur=self.request.user, institution=institution, actif=True
        ).exists()
        if not is_own_institution and not administre(self.request, institution):
            raise PermissionDenied(
                "Vous ne pouvez déclarer une implication que pour une institution à laquelle vous êtes rattaché."
            )
        # Une crise n'existe que dans sa zone : on ne déclare pas depuis la formation une
        # institution sur une vraie crise, ni l'inverse (22/12/2026).
        crise_declaree = serializer.validated_data.get("crise")
        if crise_declaree is not None and crise_declaree.environment != get_active_environment(self.request):
            raise ValidationError({"crise": "Cette crise n'appartient pas à la zone où vous travaillez."})

        responsable_email = serializer.validated_data.pop("responsable_email", "")
        responsable = serializer.validated_data.get("responsable")
        responsable_id = responsable.pk if responsable else None

        # Une institution privée n'est jamais « impliquée » d'office (15/12/2026) : c'était la
        # porte d'une implication validée sans l'accord de personne, qui donnait ensuite la main
        # sur la crise. Elle propose son aide, et les mairies acceptent.
        if serializer.validated_data.get("type_implication") == TypeImplication.IMPLIQUE \
                and not _institution_est_publique(institution):
            raise ValidationError({"type_implication": (
                "Une association ou une entreprise n'est pas « impliquée » sur une crise : "
                "proposez votre aide, et chaque commune concernée l'acceptera.")})

        # Une institution privée (association, entreprise, AASC — voir InstitutionType.est_public)
        # qui se déclare acteur opérationnel reste en attente jusqu'à validation par un
        # régulateur AUT_LOCALE de la crise : c'est le mandat légal exigé d'une association
        # n'intervenant pas sur délégation d'une collectivité. IMPLIQUE et ACTEUR déclaré par une
        # institution publique restent auto-validés (statut VALIDEE, valeur par défaut du modèle).
        type_implication = serializer.validated_data.get("type_implication")
        if type_implication == TypeImplication.ACTEUR and not serializer.validated_data.get("themes"):
            raise ValidationError({"themes": "Déclarez au moins un thème à l'écoute pour devenir acteur opérationnel sur cette crise."})

        territoire_partiel = bool(serializer.validated_data.pop("territoire_partiel", False))
        statut = StatutImplication.VALIDEE
        renfort = bool(serializer.validated_data.get("renfort")) and type_implication == TypeImplication.ACTEUR
        communes = []
        # Une collectivité sans rapport de territoire avec la crise (ni chez elle, ni son
        # département, ni un département voisin) ne s'y déclare pas d'office (22/12/2026) :
        # elle n'est pas sinistrée, elle vient en renfort, avec l'accord des communes.
        crise_visee = serializer.validated_data.get("crise")
        loin = bool(crise_visee and _institution_est_publique(institution)
                    and role_crise.loin_de_la_crise(crise_visee, institution))
        if loin and type_implication != TypeImplication.ACTEUR:
            raise ValidationError({"type_implication": (
                "Cette crise n'est ni sur votre territoire ni dans un département voisin : votre "
                "collectivité n'y est pas sinistrée. Proposez votre aide en renfort ; les communes "
                "concernées vous répondront.")})
        if loin:
            renfort = True
        if type_implication == TypeImplication.ACTEUR and (
            renfort or not _institution_est_publique(institution)
        ):
            statut = StatutImplication.EN_ATTENTE
            # Une collectivité en renfort n'a pas à s'accepter elle-même là où elle est chez
            # elle : si sa commune fait déjà partie de la crise, elle y est acquise.
            crise = serializer.validated_data.get("crise")
            chez_elle = institution.commune_code if renfort else None
            if chez_elle and chez_elle in (crise.zone_communes or []):
                statut, communes = StatutImplication.VALIDEE, [chez_elle]

        # Le responsable n'est désigné que pour une déclaration acquise : nommé sur une
        # proposition en attente, il recevait des droits avant l'accord des mairies.
        resolved_responsable, invited = None, False
        if statut == StatutImplication.VALIDEE and (responsable_id or responsable_email):
            resolved_responsable, invited = resolve_or_invite_responsable(
                responsable_id, responsable_email, institution, self.request
            )

        implication = serializer.save(
            utilisateur=self.request.user, responsable=resolved_responsable,
            environment=get_active_environment(self.request), statut=statut,
            renfort=renfort, communes=communes, communes_refusees=[],
        )
        _etendre_zone_crise_pour_implication(implication, partielle=territoire_partiel)

        if invited:
            send_crisis_regulateur_invite_email(self.request, resolved_responsable, implication.crise, institution)

        if type_implication == TypeImplication.ACTEUR:
            # Notifiée qu'elle soit en attente ou acquise : voir
            # _notifier_demande_validation_implication.
            _notifier_demande_validation_implication(self.request, implication)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            commentaire=(
                f"{implication.institution.nom} déclarée "
                f"{implication.get_type_implication_display().lower()} sur la crise {implication.crise.name}"
                + (" (en attente de validation)" if statut == StatutImplication.EN_ATTENTE else "")
            ),
        )

    @action(detail=True, methods=['get'], url_path='zone-delegable')
    def zone_delegable(self, request, pk=None):
        """Les communes de la crise que l'appelant peut accorder, pour alimenter les cases à
        cocher de l'acceptation.

        Servi par le serveur et jamais déduit côté écran : la liste EST la règle d'accès, et un
        navigateur qui la recalculerait pourrait proposer de donner ce qu'on ne détient pas."""
        from .vulnerabilites import NOM_COMPETENCE_VULNERABILITES  # noqa: F401  (lisibilité)
        from .zone_scoping import communes_delegables

        from . import accords_communes

        implication = self.get_object()
        communes = communes_delegables(request, implication.crise)
        mien = accords_communes.a_decider_par(request, implication)
        return Response({
            # Commune par commune, ce qu'il en est déjà : la fenêtre montre à une mairie sa
            # propre réponse, pas celle de ses voisines.
            "en_attente": mien["en_attente"],
            "refusees": mien["refusees"],
            "communes": communes,
            # « Toute la crise » n'est proposable qu'à qui la couvre entièrement — un conseil
            # départemental, typiquement. Une commune ne verra donc pas ce raccourci.
            "couvre_toute_la_crise": (
                len(communes) == len([c for c in (implication.crise.zone_communes or []) if c])
                and len(communes) > 0
            ),
            "deja_accordees": mien["acceptees"],
        })

    def _autorite_sur(self, request, implication):
        """Les communes de la crise sur lesquelles l'appelant décide, ou PermissionDenied.

        Deux portes : être régulateur d'une collectivité déjà impliquée sur la crise (la règle
        d'origine), ou être une autorité locale dont le territoire est dans la zone — une
        mairie touchée n'a pas à s'être déclarée pour dire qui intervient chez elle."""
        from .zone_scoping import communes_delegables

        siennes = [c["code"] for c in communes_delegables(request, implication.crise)]
        regulateur = is_regulateur_aut_locale_de_la_crise(request, implication.crise)
        chez_elle = bool(siennes) and get_effective_role(request) == UserRole.LOCAL_AUTHORITY
        if not (regulateur or chez_elle):
            raise PermissionDenied(
                "Seul un régulateur d'une autorité locale concernée par cette crise peut "
                "accepter ou refuser cette déclaration."
            )
        return siennes

    def _lire_communes(self, request, cle, siennes):
        """Liste de codes envoyée sous `cle`, vérifiée contre l'autorité de l'appelant."""
        brutes = request.data.get(cle)
        if brutes is None:
            return None
        if not isinstance(brutes, list):
            raise ValidationError({cle: "Liste de codes commune attendue."})
        codes = sorted({str(c).strip() for c in brutes if str(c).strip()})
        hors = sorted(set(codes) - set(siennes))
        if hors:
            raise PermissionDenied(
                "Vous ne pouvez pas décider pour " + ", ".join(hors)
                + " : votre collectivité n'a pas de droits sur cette ou ces communes."
            )
        return codes

    def _decider(self, request, implication, acceptees, refusees):
        """Applique la décision d'une collectivité, la trace et prévient l'institution."""
        from . import accords_communes

        if not accords_communes.soumise_a_accord(implication):
            raise ValidationError({"statut": "Cette déclaration n'est pas en attente de validation."})
        siennes = self._autorite_sur(request, implication)
        de_la_crise = accords_communes.communes_de_la_crise(implication.crise)

        tout = False
        if acceptees is None and refusees is None:
            raise ValidationError({"communes": "Aucune décision transmise."})
        if acceptees == "miennes":
            # Accepter sans nommer de commune. Qui couvre la crise entière l'accorde en bloc ;
            # une crise sans commune nommée (déclarée au département) aussi, comme avant.
            # Une commune, elle, n'accorde qu'elle-même : avant le 17/11/2026 ce chemin lui
            # faisait accorder TOUTE la crise, voisines comprises.
            tout = not de_la_crise or set(siennes) >= set(de_la_crise) or (
                not siennes and administre(request, implication)
            )
            acceptees = siennes
        if refusees == "miennes":
            refusees = siennes if de_la_crise else []
            if not refusees and de_la_crise:
                raise PermissionDenied(
                    "Votre collectivité n'a de droits sur aucune commune de cette crise : "
                    "c'est à la collectivité concernée de répondre."
                )
        if not tout and not acceptees and not refusees and de_la_crise:
            raise PermissionDenied(
                "Votre collectivité n'a de droits sur aucune commune de cette crise : "
                "c'est à la collectivité concernée de répondre."
            )

        if not de_la_crise and not tout:
            # Refus d'une crise sans commune nommée : il ne peut être qu'entier.
            if implication.statut != StatutImplication.EN_ATTENTE:
                raise ValidationError({"statut": "Cette déclaration n'est pas en attente de validation."})
            implication.statut = StatutImplication.REFUSEE
            implication.save(update_fields=["statut"])
            effet = {"acceptees": [], "retirees": [], "refus": ["toute la crise"], "tout": False}
        else:
            etait_tout = accords_communes.toute_la_crise(implication)
            effet = accords_communes.decider(
                implication, acceptees=acceptees or [], refusees=refusees or [], tout=tout,
            )
            if not (effet["acceptees"] or effet["retirees"] or effet.get("refus")) and (
                not tout or etait_tout
            ):
                raise ValidationError({"statut": "Cette déclaration a déjà reçu cette réponse."})

        # Réglages de la mairie sur ce qu'elle accepte (15/12/2026) : thèmes, mode, secteur.
        reglage = self._lire_reglage(request)
        nouvelles = ["*"] if effet["tout"] else list(effet["acceptees"])
        if nouvelles:
            accords_communes.regler(implication, nouvelles, par=request.user, **reglage)
        accords_communes.oublier(implication, list(effet["retirees"]) + list(effet.get("refus") or []))
        _engager_equipes(request, implication)
        from . import mobilisations
        if not mobilisations.doit_attendre_le_bureau(implication):
            rebrasser(implication.crise)
        mobilisations.apres_decision(request, implication, list(effet["acceptees"]) or (
            list(implication.communes or []) if effet["tout"] else []))

        _etendre_zone_crise_pour_implication(implication)
        noms = {c["code"]: c["nom"] for c in _nommer_communes(
            set(effet["acceptees"]) | set(effet["retirees"]) | set(effet.get("refus") or [])
        )}
        lisible = lambda codes: ", ".join(noms.get(c, c) for c in codes)  # noqa: E731
        morceaux = []
        if effet["tout"]:
            morceaux.append("acceptée sur toute la zone de la crise")
        elif effet["acceptees"]:
            morceaux.append(f"acceptée sur {lisible(effet['acceptees'])}")
        if effet["retirees"]:
            morceaux.append(f"accord retiré sur {lisible(effet['retirees'])}")
        if effet.get("refus"):
            morceaux.append(f"refusée sur {lisible(effet['refus'])}")
        if nouvelles:
            morceaux.append(_resume_reglage(implication, nouvelles[0]))
        resume = " ; ".join(m for m in morceaux if m)
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            # La zone dans la trace : « qui a donné quoi, sur quel territoire » est la
            # question qu'on se pose après coup, pas « qui a validé ».
            commentaire=(
                f"Déclaration acteur de {implication.institution.nom} {resume} "
                f"par {request.user.email}."
            ),
        )
        _notifier_verdict_implication(
            request, implication, valide=bool(effet["tout"] or effet["acceptees"]), resume=resume,
        )
        return Response(self.get_serializer(implication).data)

    def _lire_reglage(self, request) -> dict:
        """Thèmes acceptés, mode et secteur envoyés avec une décision. Rien d'envoyé : tous les
        thèmes proposés, la mairie régule, toute la commune."""
        from . import accords_communes, role_crise
        reglage = {}
        themes = request.data.get("themes")
        if themes is not None:
            if not isinstance(themes, list):
                raise ValidationError({"themes": "Liste de thèmes attendue."})
            reglage["themes"] = [str(t) for t in themes]
        mode = request.data.get("mode")
        if mode is not None:
            if mode not in accords_communes.MODES:
                raise ValidationError({"mode": "AFFECTATION ou GESTION."})
            reglage["mode_choisi"] = mode
        if "zone" in request.data:
            zone_id = request.data.get("zone") or None
            if zone_id and not Zone.objects.filter(
                    pk=zone_id, institution_id__in=role_crise.institutions_de(request)).exists():
                raise ValidationError({"zone": "Ce secteur n'est pas une zone de votre collectivité."})
            reglage["zone_id"] = zone_id
        return reglage

    @action(detail=True, methods=['post'])
    def regler(self, request, pk=None):
        """Change, après coup, ce que la mairie accorde sur ses communes déjà acceptées : thèmes
        (dont les thèmes que l'association a ajoutés depuis), mode (« nous régulons » ou
        « gestion déléguée ») et secteur. `communes` facultatif : toutes les siennes acceptées."""
        from . import accords_communes

        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        demandees = self._lire_communes(request, 'communes', siennes)
        codes = [c for c in (demandees if demandees is not None else siennes)
                 if accords_communes.commune_acceptee(implication, c)]
        if accords_communes.toute_la_crise(implication) and "*" in (implication.accords or {}) and (
                set(siennes) >= set(accords_communes.communes_de_la_crise(implication.crise))
                or administre(request, implication)):
            codes = ["*"]
        if not codes:
            raise ValidationError({"communes": "Aucune de vos communes n'a accepté cette association."})
        accords_communes.regler(implication, codes, par=request.user, **self._lire_reglage(request))
        rebrasser(implication.crise)
        resume = _resume_reglage(implication, codes[0])
        audit_log(request=request, action_code="MODIFICATION", objet_type="ImplicationInstitution",
                  objet_id=implication.id, crise=implication.crise,
                  commentaire=f"Accord de {implication.institution.nom} réglé ({', '.join(codes)}) : {resume}.")
        _notifier_verdict_implication(request, implication, valide=True, resume=resume)
        return Response(self.get_serializer(implication).data)

    @action(detail=True, methods=['post'])
    def valider(self, request, pk=None):
        """Accepte une institution comme acteur, **sur les communes de l'appelant**.

        `communes` (facultatif) en choisit une partie. Chaque code est vérifié contre
        `communes_delegables` : on ne donne pas de droits sur une commune dont on n'a pas
        soi-même les droits. Sans `communes`, l'acceptation vaut pour tout ce que l'appelant
        peut accorder — la crise entière s'il la couvre, sa seule commune sinon.

        Une autre mairie de la crise peut accepter à son tour, même après la première
        (17/11/2026) : les accords s'ajoutent."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        acceptees = self._lire_communes(request, 'communes', siennes)
        return self._decider(request, implication, "miennes" if acceptees is None else acceptees, None)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        """Refuse l'institution **sur les communes de l'appelant** — ou sur celles nommées dans
        `communes`. Retire aussi un accord déjà donné : une mairie reste maîtresse chez elle
        pendant toute la crise. Le refus d'une mairie ne ferme rien chez ses voisines."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        refusees = self._lire_communes(request, 'communes', siennes)
        return self._decider(request, implication, None, "miennes" if refusees is None else refusees)

    @action(detail=True, methods=['post'])
    def decider(self, request, pk=None):
        """Les deux à la fois, pour la fenêtre d'acceptation : `acceptees` et `refusees`."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        acceptees = self._lire_communes(request, 'acceptees', siennes) or []
        refusees = self._lire_communes(request, 'refusees', siennes) or []
        if not acceptees and not refusees:
            raise ValidationError({"communes": "Aucune décision transmise."})
        return self._decider(request, implication, acceptees, refusees)

    def perform_destroy(self, instance):
        if not self._can_manage(instance):
            raise PermissionDenied("Seul l'auteur de cette déclaration, un contact de l'institution ou un administrateur peut la retirer.")
        crise = instance.crise
        instance.delete()
        rebrasser(crise)

    def perform_update(self, serializer):
        # Avant ce correctif, seul `create` était restreint : n'importe quel compte
        # authentifié pouvait modifier (thèmes, commentaire, responsable...) l'implication
        # déclarée par une institution tierce.
        if not self._can_manage(serializer.instance):
            raise PermissionDenied("Seul l'auteur de cette déclaration, un contact de l'institution ou un administrateur peut la modifier.")

        # Dit à la déclaration, jamais après : c'est ce qui décide si l'accord des communes
        # est requis.
        serializer.validated_data.pop("renfort", None)
        serializer.validated_data.pop("territoire_partiel", None)
        # Figés après la déclaration (15/12/2026) : changer le type d'une implication validée
        # d'office en « acteur » donnait un mandat sur toute la crise sans accord, et changer la
        # crise ou l'institution la déplaçait ailleurs.
        for champ in ("type_implication", "crise", "institution"):
            valeur = serializer.validated_data.get(champ)
            if valeur is not None and valeur != getattr(serializer.instance, champ):
                raise ValidationError({champ: "Ne se modifie pas : retirez cette déclaration et faites-en une nouvelle."})
            serializer.validated_data.pop(champ, None)
        if serializer.instance.statut != StatutImplication.VALIDEE and serializer.validated_data.get("responsable"):
            raise ValidationError({"responsable": "Un responsable se désigne une fois la déclaration acceptée."})

        type_implication = serializer.instance.type_implication
        if type_implication == TypeImplication.ACTEUR:
            themes = serializer.validated_data.get("themes")
            a_des_themes = bool(themes) if themes is not None else serializer.instance.themes.exists()
            if not a_des_themes:
                raise ValidationError({"themes": "Déclarez au moins un thème à l'écoute pour rester acteur opérationnel sur cette crise."})

        from . import accords_communes
        en_attente_avant = {c: set(accords_communes.themes_en_attente(serializer.instance, c))
                            for c in (serializer.instance.accords or {})}
        implication = serializer.save()
        _etendre_zone_crise_pour_implication(implication)
        # Thèmes, équipes ou matériel changés par l'association (15/12/2026) : ses nouvelles
        # équipes rejoignent la crise si elle est acceptée, et les suggestions se recalculent.
        # Un thème ajouté reste en attente chez chaque mairie qui l'avait acceptée : elle est
        # prévenue.
        _engager_equipes(self.request, implication)
        rebrasser(implication.crise)
        nouveaux = {c for c in (implication.accords or {})
                    if set(accords_communes.themes_en_attente(implication, c)) - en_attente_avant.get(c, set())}
        if nouveaux:
            _notifier_demande_validation_implication(self.request, implication)
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            commentaire=f"Modification implication {implication.institution.nom} sur la crise {implication.crise.name}",
        )

    def _can_manage(self, instance: ImplicationInstitution) -> bool:
        user = self.request.user
        if administre(self.request, instance):
            return True
        if instance.utilisateur_id == user.id:
            return True
        return ContactInstitution.objects.filter(
            utilisateur=user, institution=instance.institution, actif=True
        ).exists()
#: Région des paquets construits ici : celle que le proxy impose à la radio (PROXY_REGION_IMPOSEE).
# Région par défaut de l'émission : celle du territoire de l'instance (« nc » en
# Nouvelle-Calédonie, 19/12/2026), sauf MESHCORE_REGION_EMISSION.
from .territoires import territoire_instance as _territoire_instance  # noqa: E402


class FederationCarteLiveView(APIView):
    """Relais d'infrastructure au format de fédération de carte-live-meshtastic.

    `AllowAny` : la fédération fonctionne par récupération anonyme entre instances, c'est le
    format. Ce que cet endpoint publie est donc volontairement restreint à de l'INFRASTRUCTURE
    (jamais un companion ni un capteur, qui peuvent être le terminal d'une personne), et il est
    **désactivé par défaut** — voir core/federation_carte_live.py pour le détail des deux
    décisions.

    Pas de pagination : le format attend un document unique, et leurs consommateurs plafonnent
    de toute façon à 500 relais à la lecture."""

    permission_classes = [AllowAny]

    def get(self, request):
        if not getattr(settings, "FEDERATION_CARTE_LIVE", False):
            return Response(
                {"detail": "Fédération non activée sur cette instance."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        from .federation_carte_live import construire_payload
        return Response(construire_payload(get_active_environment(request)))


class CompteMqttViewSet(viewsets.ModelViewSet):
    """Comptes du broker MQTT, administrables depuis /admin/comptes-mqtt.

    Réservé aux administrateurs au sens du rôle RÉEL (pas le rôle effectif de la zone démo, comme
    pour la supervision technique) : un compte MQTT donne accès au trafic radio de l'institution,
    ce n'est pas une donnée de démonstration.

    Après chaque écriture, les fichiers lus par le broker sont réécrits (core/mqtt_comptes.py) et
    celui-ci les relit de lui-même. Si le dossier partagé n'est pas configuré (dev, satellite),
    l'écriture est simplement sautée : le compte existe en base, le broker garde ses fichiers
    amorcés. Jamais d'échec bloquant pour autant.

    Pas de pagination ni de filtre de zone : il n'y a qu'un broker par machine et une poignée de
    comptes."""

    queryset = CompteMqtt.objects.all()
    serializer_class = CompteMqttSerializer
    permission_classes = [_EstAdministrateurReel]

    def _appliquer(self):
        """Réécrit les fichiers du broker. Une erreur d'écriture est journalisée mais ne fait pas
        échouer la requête : le compte est bien enregistré, et le prochain changement réessaiera.
        Le contraire laisserait l'appelant croire que rien n'a été fait."""
        from .mqtt_comptes import ecrire_fichiers
        try:
            return ecrire_fichiers()
        except Exception:
            _logger_sync.exception("Écriture des fichiers de comptes MQTT impossible")
            return False

    def perform_create(self, serializer):
        if not serializer.validated_data.get('mot_de_passe'):
            # Mot de passe engendré côté serveur plutôt que saisi : il n'a pas à être mémorisable,
            # il est recopié dans la configuration d'un boîtier.
            serializer.validated_data['mot_de_passe'] = secrets.token_urlsafe(24)
        compte = serializer.save()
        audit_log(
            request=self.request, action_code="CREATION", objet_type="CompteMqtt",
            objet_id=str(compte.id), commentaire=f"Compte MQTT « {compte.nom} » ({compte.role}) créé.",
        )
        self._appliquer()

    def perform_update(self, serializer):
        compte = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="CompteMqtt",
            objet_id=str(compte.id), commentaire=f"Compte MQTT « {compte.nom} » modifié.",
        )
        self._appliquer()

    def perform_destroy(self, instance):
        if instance.infrastructure:
            raise ValidationError(
                "Ce compte est nécessaire au fonctionnement du broker (supervision ou pont) et "
                "ne peut pas être supprimé depuis l'interface."
            )
        nom = instance.nom
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="CompteMqtt",
            objet_id=str(instance.id), commentaire=f"Compte MQTT « {nom} » supprimé.",
        )
        instance.delete()
        self._appliquer()

    @action(detail=True, methods=['get'], url_path='mot-de-passe')
    def mot_de_passe(self, request, pk=None):
        """Révèle le mot de passe, pour pouvoir configurer une passerelle sur place des mois après
        sa création. Action séparée et JOURNALISÉE : le secret ne traîne pas dans chaque réponse
        de liste, et toute consultation laisse une trace."""
        compte = self.get_object()
        audit_log(
            request=request, action_code="LECTURE", objet_type="CompteMqtt", objet_id=str(compte.id),
            commentaire=f"Mot de passe du compte MQTT « {compte.nom} » affiché.",
        )
        return Response({"nom": compte.nom, "mot_de_passe": compte.mot_de_passe})

    @action(detail=True, methods=['post'], url_path='regenerer')
    def regenerer(self, request, pk=None):
        """Nouveau mot de passe. Coupe la passerelle jusqu'à ce qu'elle soit reconfigurée : c'est
        le but (révocation), mais l'interface doit le dire clairement."""
        compte = self.get_object()
        compte.mot_de_passe = secrets.token_urlsafe(24)
        compte.save(update_fields=['mot_de_passe', 'modifie_le'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="CompteMqtt",
            objet_id=str(compte.id),
            commentaire=f"Mot de passe du compte MQTT « {compte.nom} » régénéré (la passerelle "
                        f"doit être reconfigurée).",
        )
        self._appliquer()
        return Response({"nom": compte.nom, "mot_de_passe": compte.mot_de_passe})


class SalonMatrixEquipeViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix d'équipe (voir SalonMatrixEquipe) -- lecture/écriture ouvertes à tout
    utilisateur authentifié comme le reste des endpoints consommés par un pont (même posture
    que CanalMeshCoreViewSet/CompagnonMeshCoreViewSet : le compte de service dédié du pont
    matrix-bridge, authentifié par JWT, en est le seul appelant en pratique pour PATCH room_id).
    Création réservée aux acteurs institutionnels via TeamViewSet.provisionner_salon_matrix,
    jamais directement ici."""

    queryset = SalonMatrixEquipe.objects.select_related('equipe').all()
    serializer_class = SalonMatrixEquipeSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class SalonMatrixMissionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix de mission (voir SalonMatrixMission) -- même posture que
    SalonMatrixEquipeViewSet : consommé par le pont, qui crée le salon côté Synapse, y pose
    room_id et tient sa composition à jour. La liste ne rend que les salons des missions qui ne
    sont pas terminées : une mission close garde son salon et son historique, mais plus
    personne n'y est ajouté ni retiré."""

    queryset = SalonMatrixMission.objects.select_related('mission', 'mission__institution').all()
    serializer_class = SalonMatrixMissionSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == 'list':
            qs = qs.exclude(mission__statut=Mission.Statut.TERMINEE)
        return qs

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class SalonMatrixInstitutionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix généraux d'institution (voir SalonMatrixInstitution) -- même posture que
    SalonMatrixEquipeViewSet : consommé par le pont pour créer le salon côté Synapse et y
    poser room_id, création réservée à InstitutionViewSet.provisionner_salons_matrix."""

    queryset = SalonMatrixInstitution.objects.select_related('institution').all()
    serializer_class = SalonMatrixInstitutionSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class PositionMatrixView(generics.GenericAPIView):
    """Le pont matrix-bridge rapporte ici la position d'un utilisateur reçue via une balise de
    position live Element (MSC3489) dans le salon de son équipe -- contrairement à
    MaPositionView (auto-déclaration par l'utilisateur connecté lui-même), cet endpoint accepte
    un `matrix_user_id` explicite car l'appelant est le pont, authentifié comme un compte de
    service distinct de la personne dont la position est rapportée (même logique que
    CompagnonMeshCoreViewSet.synchroniser_contacts pour les contacts MeshCore). Met à jour
    DernierePositionUtilisateur (compat avec la carte existante, PositionsEquipesView) ET
    insère dans HistoriquePositionUtilisateur (trajet complet, propre au suivi permanent
    Matrix, voir docstring du modèle)."""

    # Tout compte pouvait déplacer n'importe qui sur la carte (22/12/2026).
    permission_classes = [EstComptePont]

    def post(self, request):
        from .matrix import user_id_from_matrix_id

        matrix_id = (request.data.get('matrix_user_id') or '').strip()
        user_id = user_id_from_matrix_id(matrix_id)
        if user_id is None:
            return Response({"error": "matrix_user_id invalide ou non géré par cette appli."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            latitude = float(request.data.get('latitude'))
            longitude = float(request.data.get('longitude'))
        except (TypeError, ValueError):
            return Response({"error": "latitude et longitude sont requis et doivent être numériques."}, status=status.HTTP_400_BAD_REQUEST)

        utilisateur = User.objects.filter(id=user_id).first()
        if utilisateur is None:
            return Response({"error": "Utilisateur introuvable."}, status=status.HTTP_404_NOT_FOUND)

        horodatage_brut = request.data.get('horodatage')
        horodatage = parse_datetime(horodatage_brut) if horodatage_brut else None
        if horodatage is None:
            horodatage = timezone.now()

        point = Point(longitude, latitude, srid=4326)
        environment = get_active_environment(request)

        DernierePositionUtilisateur.objects.update_or_create(
            utilisateur=utilisateur, environment=environment,
            defaults={'location': point},
        )
        HistoriquePositionUtilisateur.objects.create(
            utilisateur=utilisateur, location=point, horodatage=horodatage, environment=environment,
        )

        return Response(status=status.HTTP_204_NO_CONTENT)


class CouvertureRadioSiteViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Couverture radio calculée sur le relief (voir core/relief_radio.py, porté de
    `carte-live-meshtastic`).

    Pas de `create` standard : une couverture ne se saisit pas, elle se CALCULE. L'action
    `calculer` crée la ligne et lance la tâche Celery ; le client réinterroge ensuite la liste,
    comme pour la simulation d'inondation -- l'état vit en base, donc changer de page puis
    revenir ne perd rien.

    `analyser-liaison` est au contraire **synchrone** : un profil de terrain coûte un ou deux
    aller-retours d'altimétrie, l'exploitant attend sa réponse, et c'est l'outil qu'il utilisera
    le plus (« est-ce que ça passe entre ce point haut et la mairie ? »)."""

    queryset = CouvertureRadioSite.objects.all()
    serializer_class = CouvertureRadioSiteSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        return super().get_queryset().order_by('-date_lancement')

    @action(detail=False, methods=['post'], url_path='calculer')
    def calculer(self, request):
        """Met en file le calcul de la couverture d'un site.

        Les paramètres absents prennent les valeurs par défaut du modèle, et la perte
        d'environnement vient de la dernière calibration de la zone si elle existe -- sinon la
        valeur par défaut, et `calibre` reste faux : la couverture est alors une indication de
        relief, pas une prévision, et l'interface doit le dire."""
        from .relief_radio import (
            COUVERTURE_PAS_M_DEFAUT, COUVERTURE_RAYONS_DEFAUT, PRESETS_LORA, parametres_calibres,
        )
        from .tasks import calculer_couverture_radio_task

        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({'nom': "Un nom de site est requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            latitude = float(request.data['latitude'])
            longitude = float(request.data['longitude'])
        except (KeyError, TypeError, ValueError):
            return Response({'detail': "latitude et longitude (décimaux) sont requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
            return Response({'detail': "Coordonnées hors bornes."}, status=status.HTTP_400_BAD_REQUEST)

        preset = request.data.get('preset') or 'LONG_FAST'
        if preset not in PRESETS_LORA:
            return Response({'preset': f"Preset inconnu. Attendu l'un de : {sorted(PRESETS_LORA)}."},
                            status=status.HTTP_400_BAD_REQUEST)

        environment = get_active_environment(request)
        params = parametres_calibres(environment, preset=preset)

        def nombre(cle, defaut, mini, maxi):
            try:
                valeur = float(request.data.get(cle, defaut))
            except (TypeError, ValueError):
                return None
            return valeur if mini <= valeur <= maxi else None

        hauteur = nombre('hauteur_antenne_m', 6.0, 0.0, 200.0)
        hauteur_cible = nombre('hauteur_cible_m', 2.0, 0.0, 200.0)
        puissance = nombre('puissance_dbm', 27.0, 1.0, 30.0)
        rayon = nombre('rayon_max_km', 40.0, 1.0, 80.0)
        rayons = nombre('nb_rayons', COUVERTURE_RAYONS_DEFAUT, 8, 360)
        pas = nombre('pas_m', COUVERTURE_PAS_M_DEFAUT, 100, 2000)
        if None in (hauteur, hauteur_cible, puissance, rayon, rayons, pas):
            return Response(
                {'detail': "Un paramètre est hors bornes (hauteur 0-200 m, puissance 1-30 dBm, "
                           "rayon 1-80 km, 8-360 rayons, pas 100-2000 m)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        couverture = CouvertureRadioSite.objects.create(
            environment=environment, nom=nom[:120],
            location=Point(longitude, latitude, srid=4326),
            node_num=request.data.get('node_num') or None,
            hauteur_antenne_m=hauteur, hauteur_cible_m=hauteur_cible, preset=preset,
            puissance_dbm=puissance, rayon_max_km=rayon,
            nb_rayons=int(rayons), pas_m=int(pas),
            perte_environnement_db=params.perte_environnement_db, calibre=params.calibre,
            statut=StatutCouvertureRadio.EN_COURS,
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="CouvertureRadioSite",
            objet_id=couverture.id,
            commentaire=f"Calcul de couverture radio : {nom} ({latitude:.4f}, {longitude:.4f})",
        )
        calculer_couverture_radio_task.delay(str(couverture.id))
        return Response(CouvertureRadioSiteSerializer(couverture).data,
                        status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'], url_path='geojson')
    def geojson(self, request, pk=None):
        """Points atteints, en GeoJSON, pour la couche de carte.

        Des POINTS et non un polygone : une couverture radio n'est pas un disque, elle est
        trouée (vallées masquées, crêtes qui portent loin). Un contour convexe déclarerait
        couvert tout ce qu'il englobe, y compris les trous -- exactement l'erreur qui envoie une
        équipe dans une zone d'ombre en croyant qu'elle a la radio."""
        couverture = self.get_object()
        return Response({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {"marge_db": marge, "distance_m": distance},
                }
                for lat, lon, marge, distance in (couverture.points or [])
            ],
            "proprietes": CouvertureRadioSiteSerializer(couverture).data,
        })

    @action(detail=True, methods=['post'], url_path='publier')
    def publier(self, request, pk=None):
        """{publique: true|false} : montre ou retire cette couverture de la carte ouverte, sans
        connexion (28/11/2026). Décision explicite : rien ne sort de lui-même."""
        couverture = self.get_object()
        publique = request.data.get('publique') in (True, 'true', '1', 1)
        if publique and couverture.statut != StatutCouvertureRadio.TERMINEE:
            return Response({'detail': "Seule une couverture terminée se publie."}, status=status.HTTP_400_BAD_REQUEST)
        couverture.publique = publique
        couverture.save(update_fields=['publique'])
        from django.core.cache import cache
        cache.delete_many([f"carte-ouverte:resume:{couverture.environment}"])
        return Response(CouvertureRadioSiteSerializer(couverture).data)

    @action(detail=False, methods=['post'], url_path='analyser-liaison')
    def analyser_liaison(self, request):
        """Bilan d'une liaison point à point sur le relief, calculé tout de suite.

        Synchrone, à la différence de la couverture : un profil au pas de 100 m sur 40 km fait
        400 points, soit deux lots d'altimétrie -- quelques secondes, et le cache de points rend
        les suivants quasi instantanés."""
        from .relief_radio import (
            PRESETS_LORA, altitude_point, altitudes_points, analyser_liaison, points_profil,
            parametres_calibres,
        )

        try:
            a = (float(request.data['lat_a']), float(request.data['lon_a']))
            b = (float(request.data['lat_b']), float(request.data['lon_b']))
        except (KeyError, TypeError, ValueError):
            return Response({'detail': "lat_a, lon_a, lat_b, lon_b (décimaux) sont requis."},
                            status=status.HTTP_400_BAD_REQUEST)

        preset = request.data.get('preset') or 'LONG_FAST'
        if preset not in PRESETS_LORA:
            return Response({'preset': "Preset inconnu."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            hauteur_a = float(request.data.get('hauteur_a_m', 6.0))
            hauteur_b = float(request.data.get('hauteur_b_m', 2.0))
            puissance = float(request.data.get('puissance_dbm', 27.0))
        except (TypeError, ValueError):
            return Response({'detail': "Hauteurs et puissance doivent être des nombres."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not (0 <= hauteur_a <= 200 and 0 <= hauteur_b <= 200 and 1 <= puissance <= 30):
            return Response({'detail': "Paramètre hors bornes (hauteurs 0-200 m, puissance 1-30 dBm)."},
                            status=status.HTTP_400_BAD_REQUEST)

        params = parametres_calibres(
            get_active_environment(request), preset=preset, puissance_dbm=puissance,
        )
        profil = points_profil(a, b)
        if len(profil) > 1200:
            return Response(
                {'detail': "Liaison trop longue pour un profil au pas de 100 m (120 km max)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        resultat = analyser_liaison(
            a, b, altitude_point(a), altitude_point(b), altitudes_points(profil), params,
            hauteur_a=hauteur_a, hauteur_b=hauteur_b,
        )
        if resultat is None:
            return Response(
                {'detail': "Altitude indisponible à l'une des extrémités : le service "
                           "d'altimétrie IGN n'a pas répondu, ou le point est hors de France."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(resultat)


class CalibrationRadioViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Calibration du modèle de propagation sur les liaisons mesurées.

    Chaque calcul est conservé : voir l'écart dériver dans le temps est en soi un signal (un
    réseau dont l'écart se dégrade a un problème matériel, pas un problème de modèle)."""

    queryset = CalibrationRadio.objects.all()
    serializer_class = CalibrationRadioSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        return super().get_queryset().order_by('-date_calcul')

    @action(detail=False, methods=['post'], url_path='calculer')
    def calculer(self, request):
        """Lance une calibration. Asynchrone : un profil de terrain par liaison retenue."""
        from .tasks import calibrer_radio_task

        environment = get_active_environment(request)
        audit_log(
            request=request, action_code="CREATION", objet_type="CalibrationRadio",
            objet_id=None, commentaire="Lancement d'une calibration du modèle de propagation",
        )
        calibrer_radio_task.delay(environment)
        return Response({"statut": "EN_COURS"}, status=status.HTTP_202_ACCEPTED)


def _identite_personne_affichable(personne, request):
    """Bloc d'identité d'une personne, pseudonymisé en zone DEMO.

    Le masquage porte sur les trois champs qui identifient : nom, adresse, téléphone. Il ne
    porte PAS sur le type de compte ni l'identifiant technique, qui ne désignent personne et
    sans lesquels la fiche n'aurait plus de sens.

    Sa propre fiche reste en clair (voir core/permissions.py:nom_affichable)."""
    demo = get_active_environment(request) == Environment.DEMO and not est_son_propre_compte(request, personne)
    if demo:
        prenom, patronyme = pseudonyme(personne)
    else:
        prenom, patronyme = personne.first_name, personne.last_name   # nom-reel-assume: hors DEMO
    return {
        "id": str(personne.id),
        "nom": patronyme,
        "prenom": prenom,
        "email": mask_email(personne.email) if demo else personne.email,
        "telephone": mask_phone(personne.phone_number) if demo else personne.phone_number,
        "type": personne.type,
        "type_libelle": personne.get_type_display(),
    }


# ── Sites sensibles : les enjeux du territoire pour le plan de sauvegarde communal ───────────
#
# Même philosophie que RisqueCommunalViewSet.suggestions_georisques, poussée d'un cran : les
# sources ouvertes nationales (écoles, FINESS, installations classées, équipements sportifs)
# proposent, la commune décide. La différence avec les risques GASPAR, qui tiennent en sept
# lignes et sont acceptés à la volée, est le volume : plusieurs dizaines de sites par commune, à
# relire sur plusieurs séances, à annoter et à corriger — donc persistés en base avec leur
# statut, et non recalculés à chaque affichage.
class SiteSensibleViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Inventaire des enjeux d'un territoire : écoles, structures de soins, sites industriels,
    élevages, équipements recevant du public, moyens d'action.

    **Une fiche par établissement, partagée par les collectivités du territoire.** Qui importe
    le premier en fait profiter les autres, dans les deux sens : si la mairie recense son
    collège, le conseil départemental le trouve ; si le département le recense, la mairie le
    trouve. Les corrections circulent de la même façon. Ce que chacun en fait reste à lui
    (`SuiviSiteSensible` : décision, commentaire, convention, point opérationnel).

    La visibilité est donc TERRITORIALE et non plus institutionnelle : une mairie voit les
    fiches de sa commune, un conseil départemental celles de son département."""

    queryset = SiteSensible.objects.all()
    serializer_class = SiteSensibleSerializer
    permission_classes = [IsInstitutionalActor]

    def _mes_institutions(self):
        # Ses rattachements actifs ; pour un administrateur qui regarde une institution, celle-là.
        visibles = institutions_visibles(self.request)
        if visibles is None:
            return ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True
            ).values_list('institution_id', flat=True)
        return visibles

    def _institution_courante(self):
        """La collectivité au nom de laquelle l'agent agit — celle dont le suivi est lu et
        écrit. Même résolution que partout ailleurs (ContactInstitution fait autorité)."""
        try:
            return _resolve_institution_or_400(self.request)
        except Exception:
            return Institution.objects.filter(id__in=self._mes_institutions()).first()

    def _communes_de_mon_territoire(self):
        """Les communes que couvrent les collectivités de l'agent. Une mairie : la sienne. Un
        conseil départemental : les 277 de son département."""
        from .geo_lookup import communes_de_secteur

        communes = set()
        for institution in Institution.objects.filter(id__in=self._mes_institutions()):
            niveau = institution.secteur_niveau_effectif or "commune"
            if niveau == "commune":
                if institution.commune_code:
                    communes.add(institution.commune_code)
                continue
            code = self._code_secteur(institution, niveau)
            if code:
                communes.update(communes_de_secteur(niveau, code) or [])
        return communes

    def get_serializer_context(self):
        contexte = super().get_serializer_context()
        contexte['institution'] = getattr(self, '_institution_cache', None) \
            or self._institution_courante()
        self._institution_cache = contexte['institution']
        return contexte

    # Du plus étroit au plus large : une collectivité peut toujours restreindre, jamais élargir.
    NIVEAUX_ORDONNES = ("commune", "epci", "departement", "region")

    @classmethod
    def _niveaux_possibles(cls, institution):
        niveau = institution.secteur_niveau_effectif or "commune"
        if niveau == "national":
            return list(cls.NIVEAUX_ORDONNES)
        if niveau not in cls.NIVEAUX_ORDONNES:
            return ["commune"]
        return list(cls.NIVEAUX_ORDONNES[: cls.NIVEAUX_ORDONNES.index(niveau) + 1])

    @staticmethod
    def _code_secteur(institution, niveau):
        return {
            "commune": institution.commune_code,
            "epci": institution.epci_code,
            "departement": institution.departement_code,
            "region": institution.region_code,
        }.get(niveau)

    @staticmethod
    def _echelon_de(institution):
        """L'échelon de compétence d'une collectivité, déduit du niveau de secteur que son type
        lui donne déjà (SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION) : une mairie répond de sa commune,
        un conseil départemental de son département."""
        niveau = institution.secteur_niveau_effectif or "commune"
        return ECHELON_PAR_NIVEAU_SECTEUR.get(niveau, EchelonCompetence.COMMUNE)

    def get_queryset(self):
        qs = super().get_queryset()
        institution = self._institution_courante()
        # Deux Prefetch sur la même relation : mon suivi d'un côté (celui qu'on lit et écrit),
        # ceux des autres collectivités de l'autre (ce qui rend le partage visible). Sans eux,
        # une liste de 945 fiches ferait 945 requêtes.
        if institution is not None:
            qs = qs.prefetch_related(
                Prefetch('suivis', to_attr='mon_suivi', queryset=SuiviSiteSensible.objects
                         .filter(institution=institution).select_related('valide_par')),
                Prefetch('suivis', to_attr='autres_suivis',
                         queryset=SuiviSiteSensible.objects.exclude(institution=institution)
                         .select_related('institution')),
            )
        for champ in ('categorie', 'source', 'echelon_competence', 'commune_code'):
            valeur = self.request.query_params.get(champ)
            if valeur:
                qs = qs.filter(**{champ: valeur})
        # `statut` est propre à la collectivité : il se filtre sur le suivi, et « PROPOSE »
        # comprend les fiches sans aucun suivi (personne n'a encore statué).
        statut = self.request.query_params.get('statut')
        if statut and institution is not None:
            avec_suivi = SuiviSiteSensible.objects.filter(
                institution=institution, statut=statut).values('site_id')
            if statut == StatutSiteSensible.PROPOSE:
                decides = SuiviSiteSensible.objects.filter(institution=institution).exclude(
                    statut=StatutSiteSensible.PROPOSE).values('site_id')
                qs = qs.exclude(id__in=decides)
            else:
                qs = qs.filter(id__in=avec_suivi)
        if admin_sans_filtre(self.request, self):
            return qs
        # Visibilité territoriale. Le filet des deux derniers Q couvre les fiches sans commune
        # (saisie manuelle d'un lieu hors référentiel) : on ne perd pas son propre travail.
        mes_institutions = list(self._mes_institutions())
        return qs.filter(
            Q(commune_code__in=self._communes_de_mon_territoire())
            | Q(institution_origine_id__in=mes_institutions)
            | Q(id__in=SuiviSiteSensible.objects.filter(
                institution_id__in=mes_institutions).values('site_id'))
        ).distinct()

    def perform_create(self, serializer):
        """Création manuelle d'un site que les bases publiques ne connaissent pas (salle des
        fêtes, camping, exploitation agricole…). Toujours marquée SAISIE et RETENU : ce qu'un
        agent prend la peine de saisir n'a pas à repasser par une file de relecture."""
        institution = _resolve_institution_or_400(self.request)
        site = serializer.save(
            institution_origine=institution,
            environment=get_active_environment(self.request),
            source=SourceSiteSensible.SAISIE,
            source_id="",
            commune_code=self.request.data.get('commune_code') or institution.commune_code,
            commune_nom=self.request.data.get('commune_nom') or institution.commune_nom,
            # Saisi à la main, donc déjà vérifié : la fiche est marquée corrigée, et un futur
            # rapprochement par une source ne la réécrira pas.
            corrige_par=self.request.user,
            corrige_le=timezone.now(),
        )
        SuiviSiteSensible.objects.create(
            site=site, institution=institution, environment=site.environment,
            statut=self.request.data.get('statut') or StatutSiteSensible.RETENU,
            valide_par=self.request.user,
        )

    def perform_update(self, serializer):
        """Trace qui a statué. Un plan de sauvegarde se relit à plusieurs sur plusieurs mois :
        savoir qui a retenu ou écarté un site évite de refaire le débat.

        Trace aussi les conventions, pour la même raison : une convention est un engagement
        entre deux personnes morales, savoir qui l'a déclarée et quand vaut mieux qu'une case
        cochée sans auteur."""
        institution = self._institution_courante()
        suivi_avant = SuiviSiteSensible.objects.filter(
            site=serializer.instance, institution=institution,
        ).first() if institution else None
        statut_avant = suivi_avant.statut if suivi_avant else StatutSiteSensible.PROPOSE
        convention_avant = (
            bool(suivi_avant and suivi_avant.convention_existe),
            suivi_avant.convention_numero if suivi_avant else None,
            bool(suivi_avant and suivi_avant.convention_document),
        )

        statut_change = serializer.validated_data.get('statut', statut_avant) != statut_avant
        site = serializer.save()
        suivi = SuiviSiteSensible.objects.filter(
            site=site, institution=institution).first() if institution else None

        # `valide_par` veut dire « a statué », pas « a touché la ligne » : seule une décision
        # retenu/écarté l'inscrit. Une convention se trace en main courante, elle ne fait pas de
        # son auteur le décideur du sort du site.
        if statut_change and suivi is not None:
            suivi.valide_par = self.request.user
            suivi.save(update_fields=['valide_par', 'modifie_le'])
            audit_log(
                request=self.request, action_code="MODIFICATION", objet_type="SiteSensible",
                objet_id=site.id,
                commentaire=f"Site « {site.nom} » : {statut_avant} → {suivi.statut}.",
            )
        convention_apres = (
            bool(suivi and suivi.convention_existe),
            suivi.convention_numero if suivi else None,
            bool(suivi and suivi.convention_document),
        )
        if convention_apres != convention_avant:
            audit_log(
                request=self.request, action_code="MODIFICATION", objet_type="SiteSensible",
                objet_id=site.id,
                commentaire=(
                    f"Convention de « {site.nom} » : "
                    + ("déclarée" if suivi and suivi.convention_existe else "retirée")
                    + (f", n° {suivi.convention_numero}"
                       if suivi and suivi.convention_numero else "")
                    + (", document joint" if suivi and suivi.convention_document else "")
                ),
            )

    @action(detail=False, methods=["get"])
    def synthese(self, request):
        """Compteurs par catégorie et par statut, plus l'état du dernier import de chaque
        source : tout ce que l'en-tête de la page a besoin de savoir en un appel."""
        from .sites_sensibles import synthese_par_categorie

        from .opendata import sirene

        institution = _resolve_institution_or_400(request)
        environment = get_active_environment(request)
        imports = ImportOpenData.objects.filter(institution=institution, environment=environment)
        echelon_propre = self._echelon_de(institution)
        # Pour une mairie, TOUT ce qui est sur sa commune la concerne : ses installations
        # classées, ses commerces, ses élevages. Borner son compteur à l'échelon « commune »
        # masquerait l'essentiel de son plan. Le bornage ne vaut que pour une collectivité qui
        # couvre plusieurs communes et doit distinguer sa compétence du reste du territoire.
        niveau = institution.secteur_niveau_effectif or "commune"
        echelon_pour_compteur = echelon_propre if niveau != "commune" else None
        return Response({
            "institution": institution.id,
            "institution_nom": institution.nom,
            "commune_code": institution.commune_code,
            "commune_nom": institution.commune_nom,
            # De quoi faire marcher le filtrage par défaut côté page : son échelon, le nom de
            # son secteur, et les périmètres qu'elle a le droit de demander.
            "niveau": niveau,
            "secteur_nom": institution.secteur_nom,
            "echelon_propre": echelon_propre,
            "perimetres_possibles": self._niveaux_possibles(institution),
            # Sur les fiches VISIBLES (le territoire), avec le statut de MON suivi : une fiche
            # retenue par la commune voisine reste « à vérifier » pour moi.
            **synthese_par_categorie(self.get_queryset(), institution, environment,
                                     echelon_pour_compteur),
            "imports": ImportOpenDataSerializer(imports, many=True).data,
            "sources": [
                {"code": code, "libelle": libelle}
                for code, libelle in SourceSiteSensible.choices
                if code != SourceSiteSensible.SAISIE
            ],
            "themes": [
                {"code": code, "libelle": theme.libelle, "categorie": theme.categorie,
                 "defaut": theme.defaut}
                for code, theme in sirene.THEMES.items()
            ],
            "echelons": [
                {"code": code, "libelle": libelle}
                for code, libelle in EchelonCompetence.choices
            ],
        })

    @action(detail=False, methods=["post"])
    def importer(self, request):
        """Lance l'import des sources demandées (toutes par défaut) sur le périmètre demandé.

        Rend la main tout de suite dès que l'import ne tient pas dans une requête HTTP : les
        deux sources lourdes (FINESS, SIRENE) quel que soit le périmètre, et TOUTE source dès
        que le périmètre dépasse la commune — un département, c'est une dizaine d'appels
        paginés par source, une région douze fois autant (voir sites_sensibles.lancer_import).
        Ces sources rendent `asynchrone: true` ; le frontend rappelle `synthese`, qui porte
        l'avancement par territoire et la liste de ce qui a été tronqué.

        `perimetre` vaut « commune » par défaut. Une collectivité ne peut pas demander plus large
        que son propre niveau de secteur : un conseil départemental interroge son département,
        une mairie sa commune. C'est la même règle que partout ailleurs dans le projet
        (SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION), appliquée ici à l'import."""
        from .opendata import CONNECTEURS
        from .sites_sensibles import construire_perimetre, lancer_import

        institution = _resolve_institution_or_400(request)
        if not institution.commune_code:
            return Response(
                {"error": "Aucune commune associée à cette institution : impossible de "
                          "rechercher ses sites sensibles."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        demandees = request.data.get('sources')
        if demandees is None:
            demandees = [code for code in CONNECTEURS]
        if not isinstance(demandees, list) or not demandees:
            return Response({"error": "`sources` doit être une liste non vide."},
                            status=status.HTTP_400_BAD_REQUEST)
        inconnues = [s for s in demandees if s not in CONNECTEURS]
        if inconnues:
            return Response({"error": f"Sources inconnues : {', '.join(map(str, inconnues))}."},
                            status=status.HTTP_400_BAD_REQUEST)

        # SIRENE est la seule source thématique : 105 établissements à Châteauneuf pour les
        # thèmes par défaut, 3 409 à Bordeaux, et 3 270 « moyens » pour le seul Finistère. La
        # collectivité choisit ce qu'elle recense, sinon la liste est inexploitable
        # (voir opendata/sirene.py).
        from .opendata import sirene

        themes = request.data.get('themes')
        if themes is not None:
            if not isinstance(themes, list) or not themes:
                return Response({"error": "`themes` doit être une liste non vide."},
                                status=status.HTTP_400_BAD_REQUEST)
            inconnues = [t for t in themes if t not in sirene.THEMES]
            if inconnues:
                return Response(
                    {"error": f"Thèmes inconnus : {', '.join(map(str, inconnues))}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        niveau_demande = request.data.get('perimetre') or "commune"
        niveaux_possibles = self._niveaux_possibles(institution)
        if niveau_demande not in niveaux_possibles:
            return Response(
                {"error": f"Périmètre « {niveau_demande} » hors de portée de cette "
                          f"collectivité. Possibles : {', '.join(niveaux_possibles)}.",
                 "perimetres": niveaux_possibles},
                status=status.HTTP_400_BAD_REQUEST,
            )
        perimetre = construire_perimetre(niveau_demande,
                                         self._code_secteur(institution, niveau_demande))
        if not perimetre.communes:
            return Response(
                {"error": "Le périmètre demandé ne renvoie aucune commune : le référentiel des "
                          "communes n'est peut-être pas encore chargé (voir import_communes)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        environment = get_active_environment(request)
        resultats = {}
        for source in demandees:
            options = ({"themes": themes}
                       if themes and source == SourceSiteSensible.SIRENE else None)
            resultat, asynchrone = lancer_import(
                institution, source, perimetre, institution.commune_nom,
                environment, options,
            )
            resultats[source] = {"asynchrone": True} if asynchrone else resultat
        # IMPORT_LISTE et pas une consultation : l'appel écrit des lignes en base. Même code
        # que l'estimation BAN des habitations, qui importe aussi depuis une API publique.
        audit_log(
            request=request, action_code="IMPORT_LISTE", objet_type="SiteSensible",
            objet_id=institution.id,
            commentaire=f"Import open data des sites sensibles de {institution.commune_nom or institution.commune_code} "
                        f"({', '.join(demandees)}).",
        )
        return Response({"resultats": resultats})

    @action(detail=True, methods=["get"], url_path="telecharger-convention")
    def telecharger_convention(self, request, pk=None):
        """Sert la convention signée, déchiffrée à la volée, et trace le téléchargement.

        Même dispositif que les pièces d'identité de la réserve : fichier chiffré au repos,
        préfixe `documents/` bloqué par nginx, jamais d'URL /media/ directe. Une convention
        porte des noms et des signatures, parfois le domicile d'un exploitant en nom propre."""
        site = self.get_object()
        institution = self._institution_courante()
        suivi = SuiviSiteSensible.objects.filter(
            site=site, institution=institution).first() if institution else None
        if suivi is None or not suivi.convention_document:
            return Response(
                {"error": "Aucune convention de votre collectivité n'est jointe à ce site."},
                status=status.HTTP_404_NOT_FOUND)
        audit_log(
            request=request, action_code="TELECHARGEMENT", objet_type="SiteSensible",
            objet_id=site.id,
            commentaire=f"Convention de « {site.nom} »"
                        + (f" (n° {suivi.convention_numero})" if suivi.convention_numero else ""),
        )
        # .open("rb") et non .path : c'est le passage par le storage qui déchiffre.
        return FileResponse(suivi.convention_document.open("rb"))

    def perform_destroy(self, instance):
        """Retire la fiche de MON plan — pas de celui des autres.

        Depuis que la fiche est partagée, une suppression qui l'effacerait vraiment ferait
        disparaître le travail d'une autre collectivité. On supprime donc son propre suivi, et
        la fiche elle-même seulement si plus personne ne s'y rattache ET qu'elle vient d'une
        saisie manuelle — une fiche issue d'une base publique reviendrait au prochain import de
        toute façon, la détruire ne sert à rien."""
        institution = self._institution_courante()
        if institution is not None:
            SuiviSiteSensible.objects.filter(site=instance, institution=institution).delete()
        reste_suivie = SuiviSiteSensible.objects.filter(site=instance).exists()
        if not reste_suivie and instance.source == SourceSiteSensible.SAISIE:
            instance.delete()
            return
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="SiteSensible",
            objet_id=instance.id,
            commentaire=(
                f"« {instance.nom} » retiré du plan de "
                f"{institution.nom if institution else '?'}"
                + (" (fiche conservée : d'autres collectivités la suivent)" if reste_suivie
                   else " (fiche conservée : issue d'une base publique)")
            ),
        )

    @action(detail=True, methods=["get"])
    def devoiler(self, request, pk=None):
        """Rend l'adresse et les coordonnées d'un site, et laisse une trace en main courante.

        Sert les lignes marquées `personne_physique` : un exploitant en nom propre est enregistré
        chez lui, son adresse ne part donc pas avec la liste. Le dévoilement est un appel serveur
        et non une bascule d'affichage — sinon la donnée serait déjà dans le navigateur et la
        trace mentirait. Une ligne en exposition FICHE est écrite à chaque consultation, de sorte
        que « qui a vu cette fiche » reste interrogeable, comme pour une personne vulnérable."""
        site = self.get_object()
        coordonnees = site.donnees_personnelles or {}
        audit_log(
            request=request, action_code="LECTURE", objet_type="SiteSensible",
            objet_id=site.id,
            exposition=AuditLog.Exposition.FICHE,
            perimetre=AuditLog.Perimetre.GENERAL,
            commentaire=f"Coordonnées dévoilées : « {site.nom} »"
                        + (" (personne en nom propre)." if site.personne_physique else "."),
        )
        return Response({
            "adresse": site.adresse,
            "latitude": coordonnees.get("latitude") if site.personne_physique
            else (site.location.y if site.location else None),
            "longitude": coordonnees.get("longitude") if site.personne_physique
            else (site.location.x if site.location else None),
        })

    @action(detail=True, methods=["post"], url_path="creer-point")
    def creer_point(self, request, pk=None):
        """Transforme un site retenu en PointOperationnel, nom, adresse et coordonnées comprises.

        C'est la réponse directe au défaut constaté en production : des centres d'accueil créés
        sans adresse ni GPS, donc inutilisables par un habitant qui cherche où aller. Un site
        déjà converti rend 400 plutôt qu'un doublon."""
        site = self.get_object()
        institution = _resolve_institution_or_400(request)
        suivi = SuiviSiteSensible.objects.filter(site=site, institution=institution).first()
        if suivi is not None and suivi.point_operationnel_id:
            return Response(
                {"error": "Ce site a déjà un point opérationnel dans votre plan.",
                 "point": suivi.point_operationnel_id},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Un PointOperationnel est montré aux habitants, sur la carte publique. Recopier
        # dedans le nom et l'adresse d'une personne en nom propre publierait son domicile :
        # tout le dispositif de masquage se viderait par cette sortie.
        if site.personne_physique:
            return Response(
                {"error": "Cette ligne désigne une personne en nom propre : son adresse est un "
                          "domicile et un point opérationnel est public. Créez le point "
                          "manuellement si le lieu est bien un équipement."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        type_id = request.data.get('type')
        point_type = PointType.objects.filter(pk=type_id).first() if type_id else None
        if point_type is None:
            return Response({"error": "Type de point obligatoire."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = None
        crise_id = request.data.get('crise')
        if crise_id:
            crise = Crisis.objects.filter(
                pk=crise_id, environment=get_active_environment(request)
            ).first()
            if crise is None:
                return Response({"error": "Crise introuvable."},
                                status=status.HTTP_400_BAD_REQUEST)

        point = PointOperationnel.objects.create(
            nom=site.nom[:255],
            type=point_type,
            crise=crise,
            adresse=site.adresse or None,
            location=site.location,
            capacite_accueil=request.data.get('capacite_accueil') or None,
            environment=get_active_environment(request),
        )
        # Le point et la décision vivent dans le suivi : une commune et un département peuvent
        # chacun ouvrir leur propre centre sur le même gymnase sans se gêner.
        SuiviSiteSensible.objects.update_or_create(
            site=site, institution=institution,
            defaults={
                "environment": site.environment,
                "point_operationnel": point,
                "statut": StatutSiteSensible.RETENU,
                "valide_par": request.user,
            },
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="PointOperationnel",
            objet_id=point.id,
            commentaire=f"Point créé depuis le site sensible « {site.nom} » ({site.get_source_display()}).",
        )
        return Response(PointOperationnelSerializer(point, context={'request': request}).data, status=status.HTTP_201_CREATED)


class DemandeAccesRadioViewSet(viewsets.ModelViewSet):
    """Demandes d'accès au domaine radio, et octroi du droit (voir core/acces_radio.py).

    Pas d'`EnvironmentScopedViewSetMixin` : le droit n'est pas une donnée de contenu, il porte
    sur du matériel qui n'existe pas en zone de démonstration (voir DemandeAccesRadio).

    Trois choses à savoir :

    - **Créer une demande est ouvert à tout compte authentifié**, y compris non
      institutionnel. C'est la porte d'entrée : un bénévole qui porte un nœud n'est pas une
      institution, et une commune qui n'a pas encore de radio doit pouvoir la demander.
    - **Chacun ne voit que ses demandes**, sauf l'administrateur qui voit tout : le motif
      déclare du matériel détenu et un rattachement, ce n'est pas public.
    - **Pas de PATCH.** La décision passe par `instruire`, qui pose seule statut, niveau
      accordé, instructeur et date -- sinon un demandeur s'accorderait le droit en modifiant
      son propre statut."""

    queryset = DemandeAccesRadio.objects.select_related('utilisateur', 'instruite_par').all()
    serializer_class = DemandeAccesRadioSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'post', 'head', 'options']

    def _est_administrateur(self, request):
        # Rôle RÉEL : accorder la main sur du matériel qui émet n'est pas un geste de
        # démonstration (même raisonnement que permissions.EstComptePont).
        return request.user.type == UserRole.ADMINISTRATOR

    def get_queryset(self):
        qs = super().get_queryset()
        if not self._est_administrateur(self.request):
            qs = qs.filter(utilisateur=self.request.user)
        statut = self.request.query_params.get('statut')
        if statut:
            qs = qs.filter(statut=statut)
        return qs.order_by('-date_demande')

    def perform_create(self, serializer):
        demande = serializer.save(utilisateur=self.request.user)
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DemandeAccesRadio",
            objet_id=demande.id,
            commentaire=f"Demande d'acces radio ({demande.niveau_demande}).",
        )

    @action(detail=False, methods=['get'], url_path='mon-acces')
    def mon_acces(self, request):
        """« Qu'est-ce que j'ai le droit de faire en radio, et pourquoi ? »

        Sert la page /admin/radio, y compris -- et surtout -- quand la réponse est « rien » :
        c'est là que se trouvent l'explication et le bouton de demande. D'où l'absence de toute
        restriction d'accès au-delà de l'authentification."""
        from .acces_radio import etat_acces_radio

        etat = etat_acces_radio(request.user)
        demande = etat.pop('demande')
        etat['demande'] = (
            DemandeAccesRadioSerializer(demande, context={'request': request}).data
            if demande is not None else None
        )
        # Ce que l'interface doit pouvoir dire sans le réinventer : les titres qui ouvrent le
        # droit sans aucune demande.
        etat['titres_possibles'] = [
            "Rattacher un nœud personnel à votre compte (page « Companions », bouton "
            "« Associer ce nœud à un compte »).",
            "Rattacher à votre institution le nœud de l'un de ses membres : une institution a "
            "les droits sur ses nœuds.",
            "Déclarer la passerelle de votre institution et la rattacher à celle-ci — c'est "
            "aussi ce qui vous en donne le réglage.",
        ]
        return Response(etat)

    @action(detail=True, methods=['post'], url_path='instruire')
    def instruire(self, request, pk=None):
        """Accorde, refuse ou retire le droit. Administrateur réel uniquement.

        `niveau_accorde` peut être inférieur au niveau demandé : accorder OPERATEUR à qui
        demandait l'administration complète est une décision, pas un refus. Le niveau n'est
        jamais déduit du niveau demandé en silence -- il est obligatoire à l'octroi."""
        if not self._est_administrateur(request):
            raise PermissionDenied(
                "Accorder un accès radio est réservé aux administrateurs de la plateforme."
            )
        demande = self.get_object()
        decision = request.data.get('decision')
        if decision not in (StatutDemandeAccesRadio.ACCORDEE, StatutDemandeAccesRadio.REFUSEE,
                            StatutDemandeAccesRadio.RETIREE):
            return Response(
                {"decision": "Décision attendue : ACCORDEE, REFUSEE ou RETIREE."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        niveau = request.data.get('niveau_accorde')
        if decision == StatutDemandeAccesRadio.ACCORDEE:
            if niveau not in (NiveauAccesRadio.OPERATEUR, NiveauAccesRadio.ADMINISTRATEUR):
                return Response(
                    {"niveau_accorde": "Niveau attendu : OPERATEUR ou ADMINISTRATEUR."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # ADMINISTRATEUR porte sur le RÉSEAU ENTIER, pas sur le matériel du demandeur. Ce
            # n'est donc jamais la bonne réponse à « je veux administrer ma passerelle » :
            # l'exploitant d'une passerelle est administrateur DE SA passerelle et DE SES
            # nœuds, ce que `peut_administrer_noeud` lui donne déjà par le rattachement à son
            # institution. La confirmation explicite existe pour qu'on ne puisse pas accorder
            # le réseau entier d'un clic, en croyant répondre à cette demande-là.
            if (niveau == NiveauAccesRadio.ADMINISTRATEUR
                    and not request.data.get('confirmation_portee_reseau')):
                return Response(
                    {"niveau_accorde":
                        "ADMINISTRATEUR donne la main sur TOUT le réseau, y compris le "
                        "matériel d'autres institutions. Pour qu'une personne administre SA "
                        "passerelle et SES nœuds, rattachez ce matériel à son institution et "
                        "accordez OPERATEUR. Si la portée réseau est bien l'intention, "
                        "renvoyez `confirmation_portee_reseau`."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            demande.niveau_accorde = niveau
        else:
            # Un refus ou un retrait n'ouvre rien : le niveau est effacé, pas conservé « pour
            # mémoire » -- acces_radio.py ne lit que les demandes ACCORDEE, mais une ligne
            # refusée qui garde un niveau se lit comme un droit.
            demande.niveau_accorde = None

        demande.statut = decision
        demande.instruite_par = request.user
        demande.commentaire_decision = (request.data.get('commentaire') or '').strip()
        demande.date_decision = timezone.now()
        demande.save()

        # La portée réseau est signalée en clair et en tête : c'est ce qu'on cherchera dans le
        # journal le jour où l'on se demandera qui pouvait toucher au matériel d'autrui.
        portee = (" [PORTEE RESEAU ENTIER]"
                  if demande.niveau_accorde == NiveauAccesRadio.ADMINISTRATEUR else "")
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="DemandeAccesRadio",
            objet_id=demande.id,
            commentaire=f"Acces radio {decision} pour {demande.utilisateur.email}"
                        f" (niveau {demande.niveau_accorde or 'aucun'}){portee}.",
        )
        return Response(DemandeAccesRadioSerializer(demande, context={'request': request}).data)


class RattachementNoeudRadioViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """« Ce nœud est à nous » : rattacher un répéteur à une institution ou à un compte.

    Pourquoi ce n'est pas réservé aux administrateurs de la plateforme : un administrateur ne
    sait pas à qui appartient quoi. C'est la commune qui est allée installer le répéteur, c'est
    elle qui sait. Elle le rattache donc elle-même, et le geste est imputable
    (`rattache_par`) et journalisé.

    **Ce qui empêche de s'approprier le matériel d'autrui**, dans l'ordre où ça s'applique :

    1. **On ne rattache qu'à soi** ou à une de ses propres institutions. Un administrateur réel
       peut rattacher à n'importe qui -- c'est le recours quand une commune ne peut pas le
       faire elle-même.
    2. **`node_num` est unique.** Un nœud déjà rattaché ne peut pas l'être une seconde fois :
       le conflit est visible et s'arbitre, au lieu de se régler au dernier arrivé.
    3. **Le firmware reste le dernier mot.** Écrire sur un nœud exige que la clé publique de la
       passerelle figure dans son `security.admin_key`, ce qui suppose de l'avoir eu en main.
       Un rattachement abusif permet donc d'essayer, pas de reconfigurer : l'appareil refuse.

    Et `destroy` est volontairement ouvert aux mêmes personnes : une commune qui s'est trompée
    de nœud doit pouvoir se corriger sans écrire à l'administrateur.

    **MeshCore ajoute une preuve** (10/11/2026) : réclamer un répéteur MeshCore, c'est déclarer
    par quoi on l'administre -- son mot de passe, ou la clé publique de notre companion inscrite
    dans son ACL. Les deux se vérifient à distance, donc le droit d'écrire n'est ouvert qu'une
    fois la vérification faite (`statut_preuve`). Tant qu'elle ne l'est pas, le rattachement dit
    seulement qui prétend répondre du nœud."""

    queryset = RattachementNoeudRadio.objects.select_related(
        'institution', 'utilisateur', 'rattache_par',
    ).all()
    serializer_class = RattachementNoeudRadioSerializer
    permission_classes = [PeutAccederRadio]

    def _est_administrateur(self, request):
        return request.user.type == UserRole.ADMINISTRATOR

    def get_queryset(self):
        # Lecture ouverte à tout accès radio : savoir QUI répond d'un répéteur est précisément
        # ce qui manquait pour exploiter un réseau à plusieurs institutions.
        qs = super().get_queryset()
        node_num = self.request.query_params.get('node_num')
        if node_num:
            qs = qs.filter(node_num=node_num)
        pubkey = self.request.query_params.get('pubkey_hex')
        if pubkey:
            qs = qs.filter(pubkey_hex=pubkey.strip().lower())
        return qs.order_by('node_num', 'pubkey_hex')

    def list(self, request, *args, **kwargs):
        # Le libellé est chiffré (18/11/2026) : trié ici, après déchiffrement.
        from .recherche_chiffree import trier
        objets = trier(self.filter_queryset(self.get_queryset()), 'libelle')
        page = self.paginate_queryset(objets)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(objets, many=True).data)

    def _verifier_cible(self, serializer):
        from .acces_radio import institutions_de

        # Le companion qui servira à administrer doit être l'un des nôtres, sinon on
        # emprunterait la passerelle d'une autre institution pour ouvrir une session -- et
        # c'est SA clé publique que l'ACL du répéteur reconnaîtrait, pas la nôtre.
        compagnon = serializer.validated_data.get('compagnon_meshcore')
        if compagnon is not None and not self._est_administrateur(self.request):
            from .acces_radio import institutions_de as _institutions

            if compagnon.institution_id is None or compagnon.institution_id not in _institutions(self.request.user):
                raise PermissionDenied(
                    "Ce companion n'est pas rattaché à votre institution : il ne peut pas "
                    "servir à ouvrir une session d'administration en votre nom."
                )

        if self._est_administrateur(self.request):
            return
        institution = serializer.validated_data.get('institution')
        utilisateur = serializer.validated_data.get('utilisateur')
        if utilisateur is not None and utilisateur != self.request.user:
            raise PermissionDenied(
                "Vous ne pouvez rattacher un nœud qu'à vous-même ou à une de vos institutions."
            )
        if institution is not None and institution.id not in institutions_de(self.request.user):
            raise PermissionDenied(
                "Cette institution n'est pas la vôtre : rattacher un nœud à autrui lui "
                "donnerait un droit d'écriture dessus."
            )

    def perform_create(self, serializer):
        self._verifier_cible(serializer)
        rattachement = serializer.save(
            environment=get_active_environment(self.request),
            rattache_par=self.request.user,
        )
        identite = (format(rattachement.node_num, '08x') if rattachement.node_num is not None
                    else rattachement.pubkey_hex[:12])
        audit_log(
            request=self.request, action_code="CREATION", objet_type="RattachementNoeudRadio",
            objet_id=rattachement.id,
            commentaire=f"Noeud {identite} rattache a "
                        f"{rattachement.institution.nom if rattachement.institution_id else rattachement.utilisateur.email}"
                        f" ({rattachement.libelle or 'sans libelle'}, moyen {rattachement.moyen_admin}).",
        )

    def perform_update(self, serializer):
        self._verifier_cible(serializer)
        rattachement = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="RattachementNoeudRadio", objet_id=rattachement.id,
            commentaire=f"Rattachement du noeud "
                        f"{format(rattachement.node_num, '08x') if rattachement.node_num is not None else rattachement.pubkey_hex[:12]}"
                        f" modifie.",
        )

    @action(detail=True, methods=['post'], url_path='verifier')
    def verifier(self, request, pk=None):
        """Met en file la preuve : « est-ce qu'on contrôle vraiment ce répéteur ? »

        C'est la seule tâche d'écriture-adjacente qu'on peut poser SANS preuve préalable, pour
        la raison évidente qu'elle est la preuve. Elle reste réservée à qui peut modifier le
        rattachement -- son propriétaire déclaré, ou un administrateur -- sinon n'importe quel
        opérateur ferait tester le mot de passe d'autrui.

        Rejouable : un répéteur qui dormait, un mot de passe changé par son exploitant, et la
        preuve d'hier ne vaut plus. Relancer la vérification remet simplement le rattachement
        en attente."""
        from .acces_radio import institutions_de
        from .models import MoyenAdminRadio, StatutPreuveRadio

        rattachement = self.get_object()
        if not self._est_administrateur(request):
            sien = rattachement.utilisateur_id == request.user.id
            sienne = (rattachement.institution_id is not None
                      and rattachement.institution_id in institutions_de(request.user))
            if not (sien or sienne):
                raise PermissionDenied(
                    "Ce nœud est rattaché à quelqu'un d'autre : vous ne pouvez pas faire "
                    "tester son accès."
                )

        if not rattachement.pubkey_hex:
            return Response(
                {"detail": "La vérification ne vaut que pour un nœud MeshCore : sur Meshtastic "
                           "l'autorisation est posée sur l'appareil et ne se teste pas à "
                           "distance."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if rattachement.moyen_admin == MoyenAdminRadio.AUCUN or rattachement.compagnon_meshcore_id is None:
            return Response(
                {"detail": "Déclarez d'abord par quoi vous administrez ce répéteur (mot de "
                           "passe, ou clé de votre companion dans son ACL) et par quel "
                           "companion."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tache = TacheAdminMeshCore.objects.create(
            environment=get_active_environment(request),
            compagnon=rattachement.compagnon_meshcore,
            pubkey_cible=rattachement.pubkey_hex,
            type_tache=TypeTacheAdminMeshCore.VERIFIER_ACCES,
            demande_par=request.user,
        )
        rattachement.statut_preuve = StatutPreuveRadio.EN_ATTENTE
        rattachement.erreur_verification = ""
        rattachement.save(update_fields=['statut_preuve', 'erreur_verification'])

        audit_log(
            request=request, action_code="CREATION", objet_type="TacheAdminMeshCore",
            objet_id=tache.id,
            commentaire=f"Verification d'acces au repeteur {rattachement.pubkey_hex[:12]} "
                        f"(moyen {rattachement.moyen_admin}).",
        )
        return Response(
            RattachementNoeudRadioSerializer(rattachement, context={'request': request}).data,
            status=status.HTTP_202_ACCEPTED,
        )

    def perform_destroy(self, instance):
        # Même règle qu'à la création : on ne détache que ce dont on répond. Sinon un opérateur
        # pourrait libérer le nœud d'une autre institution puis se l'attribuer, la contrainte
        # d'unicité ne protégeant plus rien.
        from .acces_radio import institutions_de

        if not self._est_administrateur(self.request):
            sien = instance.utilisateur_id == self.request.user.id
            sienne = (instance.institution_id is not None
                      and instance.institution_id in institutions_de(self.request.user))
            if not (sien or sienne):
                raise PermissionDenied(
                    "Ce nœud est rattaché à quelqu'un d'autre. Un administrateur de la "
                    "plateforme peut arbitrer."
                )
        audit_log(
            request=self.request, action_code="SUPPRESSION",
            objet_type="RattachementNoeudRadio", objet_id=instance.id,
            commentaire=f"Rattachement du noeud "
                        f"{format(instance.node_num, '08x') if instance.node_num is not None else instance.pubkey_hex[:12]}"
                        f" retire.",
        )
        instance.delete()


class DossierRelogementViewSet(AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py
    """Suivi des familles à reloger après une crise.

    Pendant de la page « Logement intervenants », pour les sinistrés cette fois. Demande de
    Sylvain du 12/11/2026 : suivre « tout ce qui est nécessaire pour assurer le suivi de
    personnes ayant bénéficié d'un relogement », et pouvoir en tirer un bilan.

    **Les données les plus sensibles du produit.** Des personnes sinistrées, nommées, avec
    l'adresse où elles dorment et des notes d'accompagnement social. Trois conséquences :

    - tout ce qui est nominatif est chiffré au repos (voir les modèles) ;
    - la lecture est réservée aux acteurs institutionnels, et bornée aux crises où leur
      institution est impliquée. Un acteur d'une autre crise n'a pas à lire ces fiches ;
    - l'ouverture d'une fiche est tracée comme le reste (AuditTraceMiddleware). On doit
      pouvoir répondre à « qui a consulté les coordonnées de cette famille ».
    """

    queryset = DossierRelogement.objects.select_related(
        "crise", "institution", "demande", "habitation",
    ).prefetch_related("solutions").all()
    serializer_class = DossierRelogementSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        if admin_sans_filtre(self.request, self):
            return qs
        # Les crises où l'institution de l'appelant est impliquée, au sens déjà retenu
        # ailleurs : son institution suit le dossier, ou elle a une équipe sur la crise.
        institutions = list(institutions_visibles(self.request))
        return qs.filter(
            Q(institution_id__in=institutions)
            | Q(crise__assigned_teams__institution_id__in=institutions)
        ).distinct()

    def _peut_ecrire(self, dossier) -> bool:
        """Écrire sur un dossier de relogement : son institution, ou l'administrateur (réel, ou de
        formation sur un dossier de formation). Les autres structures de la crise le lisent
        seulement (23/12/2026) : notes d'accompagnement et coordonnées d'une famille ne se
        corrigent pas depuis une autre collectivité."""
        if administre(self.request, dossier):
            return True
        return dossier.institution_id is not None and dossier.institution_id in role_crise.institutions_de(self.request)

    def _exiger_ecriture(self, dossier):
        if not self._peut_ecrire(dossier):
            raise PermissionDenied("Seule l'institution qui suit ce dossier peut le modifier.")

    def perform_create(self, serializer):
        # L'institution n'est pas prise du client : c'est celle de l'appelant, sauf à être
        # administrateur. Sinon n'importe qui pourrait déposer un dossier au nom d'une autre
        # collectivité, et le faire disparaître de sa propre liste.
        # 23/12/2026 : l'institution de travail d'abord (et non un rattachement pris au hasard),
        # jamais celle du client pour qui n'a aucun rattachement, et une crise de la zone où l'on
        # travaille, que l'appelant peut lire.
        environnement = get_active_environment(self.request)
        institution = serializer.validated_data.get("institution")
        if institution is None or not administre(self.request):
            miennes = role_crise.institutions_de(self.request)
            if not miennes:
                raise PermissionDenied("Un dossier de relogement s'ouvre au nom de votre institution.")
            prefere = getattr(self.request.user, "institution_id", None)
            choisie = institution.id if institution is not None and institution.id in miennes else (
                prefere if prefere in miennes else miennes[0])
            institution = Institution.objects.get(pk=choisie)
        crise = serializer.validated_data.get("crise")
        if crise is not None and getattr(crise, "environment", environnement) != environnement:
            raise ValidationError({"crise": "Cette crise n'est pas dans la zone où vous travaillez."})
        if crise is not None and not administre(self.request) and not (
                role_crise.est_membre(self.request, crise)
                or crise.assigned_teams.filter(institution_id=institution.id).exists()):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        dossier = serializer.save(
            institution=institution, cree_par=self.request.user,
            environment=environnement,
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DossierRelogement",
            objet_id=dossier.id, crise=dossier.crise,
            commentaire=(f"Dossier de relogement ouvert : {dossier.nombre_personnes} "
                         f"personne(s)"),
        )

    def perform_update(self, serializer):
        self._exiger_ecriture(serializer.instance)
        # L'institution et la crise d'un dossier ne changent plus après son ouverture
        # (23/12/2026) : les changer le ferait sortir de la liste de qui le suit.
        for champ in ("institution", "crise"):
            if champ in serializer.validated_data and serializer.validated_data[champ] != getattr(serializer.instance, champ):
                raise ValidationError({champ: "Ne se change pas après l'ouverture du dossier."})
        dossier = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="DossierRelogement", objet_id=dossier.id, crise=dossier.crise,
            commentaire=f"Dossier de relogement mis à jour ({dossier.get_statut_display()})",
        )

    def perform_destroy(self, instance):
        # Suppression : institution du dossier ou administrateur, et toujours tracée (23/12/2026).
        self._exiger_ecriture(instance)
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="DossierRelogement",
            objet_id=instance.id, crise=instance.crise,
            commentaire=f"Dossier de relogement supprimé ({instance.nombre_personnes} personne(s))",
        )
        instance.delete()

    @action(detail=True, methods=["post"], url_path="ajouter-solution")
    def ajouter_solution(self, request, pk=None):
        """Enregistre un nouvel hébergement pour ce foyer, et clôt le précédent.

        **Une ligne de plus, jamais une mise à jour en place.** Un foyer passe du gymnase à
        l'hôtel puis au logement communal : écraser la ligne précédente effacerait le parcours,
        c'est-à-dire exactement ce que le bilan de fin de crise demande.

        La solution en cours est close automatiquement à la veille de la nouvelle : laisser
        deux hébergements ouverts pour la même famille ferait compter deux fois la même ligne
        dans la synthèse, et personne ne saurait où elle dort."""
        dossier = self.get_object()
        self._exiger_ecriture(dossier)   # 23/12/2026 : lecture seule pour les autres structures
        serializer = SolutionRelogementSerializer(
            data={**request.data, "dossier_relogement": str(dossier.id)},
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)

        nouvelle_debut = serializer.validated_data["date_debut"]
        courante = dossier.solution_courante
        if courante is not None:
            # `max` et non la date brute : une solution saisie en retard peut commencer AVANT
            # celle qui est ouverte, et la clore à une date antérieure à son propre début
            # produirait un hébergement de durée négative dans le parcours.
            courante.date_fin_effective = max(nouvelle_debut, courante.date_debut)
            if not courante.motif_fin:
                courante.motif_fin = "Remplacée par une nouvelle solution"
            courante.save(update_fields=["date_fin_effective", "motif_fin"])

        solution = serializer.save(
            cree_par=request.user, environment=get_active_environment(request),
        )

        # Le statut du dossier suit la solution : une famille qui entre dans un bail n'est plus
        # « en recherche », et le laisser à la main produirait des listes fausses au premier
        # oubli.
        if solution.type_solution == TypeSolutionRelogement.DEFINITIVE:
            dossier.statut = (
                StatutDossierRelogement.RETOUR_DOMICILE
                if solution.titre_occupation == TitreOccupation.RETOUR
                else StatutDossierRelogement.RELOGEE
            )
        else:
            dossier.statut = StatutDossierRelogement.HEBERGE
        dossier.save(update_fields=["statut"])

        audit_log(
            request=request, action_code="CREATION", objet_type="SolutionRelogement",
            objet_id=solution.id, crise=dossier.crise,
            commentaire=(f"Hébergement enregistré : {solution.get_type_solution_display()} "
                         f"({solution.get_titre_occupation_display()})"),
        )
        dossier.refresh_from_db()
        return Response(
            DossierRelogementSerializer(
                dossier, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="cloturer-solution")
    def cloturer_solution(self, request, pk=None):
        """Marque la fin effective de l'hébergement en cours, sans en ouvrir un autre.

        Le foyer repasse « en recherche » : il n'a plus de solution, et c'est le chiffre que
        la page doit faire remonter en haut."""
        dossier = self.get_object()
        self._exiger_ecriture(dossier)   # 23/12/2026 : lecture seule pour les autres structures
        courante = dossier.solution_courante
        if courante is None:
            return Response({"error": "Ce foyer n'a aucun hébergement en cours."},
                            status=status.HTTP_400_BAD_REQUEST)

        brute = request.data.get("date_fin_effective")
        try:
            fin = datetime.date.fromisoformat(str(brute)) if brute else timezone.localdate()
        except (TypeError, ValueError):
            return Response({"error": "Date de fin illisible."},
                            status=status.HTTP_400_BAD_REQUEST)

        courante.date_fin_effective = fin
        courante.motif_fin = (request.data.get("motif_fin") or "").strip()
        courante.save(update_fields=["date_fin_effective", "motif_fin"])

        # Une solution DÉFINITIVE close ne renvoie pas le foyer « en recherche » : s'il est
        # parti de lui-même, le dossier se clôt ; sinon c'est une rupture, à dire.
        if dossier.statut not in (StatutDossierRelogement.RELOGEE,
                                  StatutDossierRelogement.RETOUR_DOMICILE):
            dossier.statut = StatutDossierRelogement.EN_RECHERCHE
            dossier.save(update_fields=["statut"])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="SolutionRelogement",
            objet_id=courante.id, crise=dossier.crise,
            commentaire=f"Hébergement clos le {fin}" + (
                f" — {courante.motif_fin}" if courante.motif_fin else ""),
        )
        dossier.refresh_from_db()
        return Response(DossierRelogementSerializer(
            dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], url_path="synthese")
    def synthese(self, request):
        """Les chiffres du bilan, pour une crise : foyers, personnes, et ce qui tient.

        Calculée sur TOUTE la crise et non sur les lignes affichées — c'est la différence
        entre un chiffre de rapport et un affichage. Voir `core/relogement.py`."""
        from .relogement import synthese as construire_synthese

        crise_id = request.query_params.get("crise")
        if not crise_id:
            return Response({"error": "Paramètre `crise` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise inconnue."}, status=status.HTTP_404_NOT_FOUND)
        # Le même périmètre que la liste : on ne compte pas ce qu'on n'aurait pas le droit de
        # lire ligne à ligne.
        if not self.get_queryset().filter(crise=crise).exists() \
                and not administre(request, crise):
            # Aucun foyer encore suivi sur cette crise, par personne : ce n'est pas une erreur,
            # c'est un bilan à zéro, et il n'y a rien à cacher. La page s'ouvrait sur un refus
            # tant que le premier foyer n'était pas créé (vu le 18/11/2026).
            from .models import DossierRelogement
            if not DossierRelogement.objects.filter(
                    crise=crise, environment=get_active_environment(request)).exists():
                return Response(construire_synthese(crise, get_active_environment(request)))
            return Response({"error": "Aucun dossier de relogement accessible sur cette "
                                      "crise."}, status=status.HTTP_404_NOT_FOUND)
        return Response(construire_synthese(crise, get_active_environment(request)))


class CreneauEquipeViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Planning d'une équipe : qui tient quel créneau, quel jour.

    Demande de Sylvain du 12/11/2026, après le constat qu'aucune table ne savait dire « cette
    équipe tient le soir du 14 » : les créneaux pointés à la main n'avaient de destination que
    dans les tours de garde d'une campagne. Le raisonnement — pourquoi une quatrième table qui
    parle de créneaux, et ce qui est signalé plutôt que refusé — est dans
    `core/planning_equipe.py`.

    L'écriture est réservée à qui gère l'équipe (`_appartient_a_equipe`) : un planning est un
    ordre de service, pas une suggestion.
    """

    queryset = CreneauEquipe.objects.select_related(
        "equipe", "utilisateur", "point", "mission",
    ).all()
    serializer_class = CreneauEquipeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        equipe_id = self.request.query_params.get("equipe")
        if equipe_id:
            qs = qs.filter(equipe_id=equipe_id)
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        debut = self.request.query_params.get("debut")
        fin = self.request.query_params.get("fin")
        for valeur, champ in ((debut, "date__gte"), (fin, "date__lte")):
            if valeur:
                try:
                    qs = qs.filter(**{champ: datetime.date.fromisoformat(valeur)})
                except (TypeError, ValueError):
                    pass
        if admin_sans_filtre(self.request, self):
            return qs
        # Les équipes de mes institutions, PLUS celles dont je suis membre : un équipier doit
        # pouvoir lire le planning où il figure, même sans être rattaché à l'institution qui
        # la porte (une équipe déléguée, un renfort).
        institutions = list(institutions_visibles(self.request))
        return qs.filter(
            Q(equipe__institution_id__in=institutions)
            | Q(equipe__institution_delegataire_id__in=institutions)
            | Q(equipe__members=self.request.user)
        ).distinct()

    def _equipe_geree(self, equipe):
        return _peut_operer_equipe(self.request, equipe) or \
            administre(self.request, equipe)

    def perform_create(self, serializer):
        equipe = serializer.validated_data["equipe"]
        if not self._equipe_geree(equipe):
            raise PermissionDenied(
                "Vous ne pouvez composer le planning que des équipes de votre institution."
            )
        serializer.save(cree_par=self.request.user,
                        environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        if not self._equipe_geree(serializer.instance.equipe):
            raise PermissionDenied(
                "Vous ne pouvez modifier que le planning des équipes de votre institution."
            )
        ligne = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="CreneauEquipe",
            objet_id=ligne.id, crise=ligne.crise,
            commentaire=(f"Créneau {ligne.date} {ligne.creneau} de l'équipe "
                         f"« {ligne.equipe.name} » : {ligne.get_statut_display()}"),
        )

    def perform_destroy(self, instance):
        if not self._equipe_geree(instance.equipe):
            raise PermissionDenied(
                "Vous ne pouvez retirer un créneau que du planning des équipes de votre "
                "institution."
            )
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="CreneauEquipe",
            objet_id=instance.id, crise=instance.crise,
            commentaire=(f"Créneau {instance.date} {instance.creneau} retiré du planning de "
                         f"l'équipe « {instance.equipe.name} »"),
        )
        instance.delete()

    @action(detail=False, methods=["post"], url_path="pointer")
    def pointer(self, request):
        """Pose (ou met à jour) plusieurs créneaux d'un coup — le geste de la grille.

        **Idempotent par construction** : la clé est `(équipe, personne, jour, créneau)`, et
        repointer la même case ne crée pas de doublon, elle met le statut à jour. Sans cela,
        deux clics feraient compter deux présents là où il n'y en a qu'un.

        Rend ce qui a été écrit ET ce qui cloche : doubles engagements et créneaux hors
        disponibilité déclarée. Aucun des deux n'est bloquant (voir
        `core/planning_equipe.py`), mais aucun n'est tu non plus."""
        from .planning_equipe import doubles_engagements, hors_disponibilite

        equipe_id = request.data.get("equipe")
        equipe = Team.objects.filter(pk=equipe_id).first() if equipe_id else None
        if equipe is None:
            return Response({"error": "Équipe inconnue."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not self._equipe_geree(equipe):
            return Response(
                {"error": "Vous ne pouvez composer le planning que des équipes de votre "
                          "institution."},
                status=status.HTTP_403_FORBIDDEN,
            )

        creneaux, ignores = _creneaux_choisis(
            request.data.get("creneaux"),
            [str(u) for u in equipe.members.values_list("id", flat=True)],
        )
        # Le motif rendu par `_creneaux_choisis` parle d'affectation : ici, le refus tient à
        # l'appartenance à l'équipe, et le dire autrement ferait chercher au mauvais endroit.
        for ignore in ignores:
            if ignore["motif"].startswith("Personne non affectée"):
                ignore["motif"] = "N'est pas membre de cette équipe."
        if not creneaux:
            return Response(
                {"error": "Aucun créneau exploitable.", "ignores": ignores},
                status=status.HTTP_400_BAD_REQUEST,
            )

        statut = request.data.get("statut") or StatutCreneauEquipe.PREVU
        if statut not in StatutCreneauEquipe.values:
            return Response({"error": "Statut inconnu."},
                            status=status.HTTP_400_BAD_REQUEST)

        point = None
        point_id = request.data.get("point")
        if point_id:
            point = PointOperationnel.objects.filter(pk=point_id).first()
            if point is None:
                return Response({"error": "Point opérationnel inconnu."},
                                status=status.HTTP_400_BAD_REQUEST)

        crise = None
        crise_id = request.data.get("crise")
        if crise_id:
            crise = Crisis.objects.filter(pk=crise_id).first()
            if crise is None:
                return Response({"error": "Crise inconnue."},
                                status=status.HTTP_400_BAD_REQUEST)
        elif equipe.mission_active_id and equipe.mission_active.crise_id:
            crise = equipe.mission_active.crise

        role = (request.data.get("role") or "").strip()
        environnement = get_active_environment(request)

        conflits = doubles_engagements(equipe, creneaux, request)
        ecarts = hors_disponibilite(
            equipe.institution, creneaux, environnement, request)

        crees = modifies = 0
        for utilisateur_id, jour, creneau in creneaux:
            ligne, cree = CreneauEquipe.objects.update_or_create(
                equipe=equipe, utilisateur_id=utilisateur_id, date=jour, creneau=creneau,
                defaults={
                    "statut": statut, "role": role, "point": point, "crise": crise,
                    "mission": equipe.mission_active, "cree_par": request.user,
                    "environment": environnement,
                },
            )
            if cree:
                crees += 1
            else:
                modifies += 1

        audit_log(
            request=request, action_code="AFFECTATION", objet_type="Team",
            objet_id=equipe.id, crise=crise,
            objets_ids=sorted({str(u) for u, _, _ in creneaux}),
            commentaire=(f"Planning de l'équipe « {equipe.name} » : {crees} créneau(x) posé(s)"
                         + (f", {modifies} mis à jour" if modifies else "")
                         + (f", {len(conflits)} double(s) engagement(s)" if conflits else "")),
        )

        return Response({
            "poses": crees,
            "mis_a_jour": modifies,
            "ignores": ignores,
            # Jamais tus : « 3 conflits » sans dire lesquels n'a jamais permis de décider.
            "conflits": conflits,
            "hors_disponibilite": ecarts,
        }, status=status.HTTP_201_CREATED if crees else status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="planning")
    def planning(self, request):
        """Le planning d'une équipe, jours en colonnes et personnes en lignes.

        `effectif_cible` (optionnel) fait rendre en plus la liste des créneaux sous-armés :
        la chercher à l'œil dans une grille de quatorze colonnes est exactement ce qu'un écran
        doit éviter de faire faire."""
        from .planning_equipe import creneaux_non_couverts, planning as construire_planning

        equipe_id = request.query_params.get("equipe")
        equipe = Team.objects.filter(pk=equipe_id).first() if equipe_id else None
        if equipe is None:
            return Response({"error": "Paramètre `equipe` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not self._peut_lire(equipe):
            raise PermissionDenied("Vous n'avez pas accès au planning de cette équipe.")

        debut = None
        brut = request.query_params.get("debut")
        if brut:
            try:
                debut = datetime.date.fromisoformat(brut)
            except (TypeError, ValueError):
                debut = None

        donnees = construire_planning(
            equipe, debut=debut, jours=request.query_params.get("jours"),
            environnement=get_active_environment(request), request=request,
        )
        try:
            cible = int(request.query_params.get("effectif_cible") or 0)
        except (TypeError, ValueError):
            cible = 0
        donnees["effectif_cible"] = cible
        donnees["non_couverts"] = creneaux_non_couverts(donnees, cible)
        return Response(donnees)

    def _peut_lire(self, equipe):
        if administre(self.request, equipe):
            return True
        if equipe.members.filter(pk=self.request.user.pk).exists():
            return True
        return _peut_operer_equipe(self.request, equipe)



class TypeBienViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/types-bien/ -- le catalogue des types de bien évalués (logement, véhicule,
    route…), extensible depuis le terrain (core/evaluation_terrain.type_de_bien)."""
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        from .models import TypeBien
        return TypeBien.objects.filter(actif=True)

    def get_serializer_class(self):
        from rest_framework import serializers as drf

        from .models import TypeBien

        class TypeBienSerializer(drf.ModelSerializer):
            class Meta:
                model = TypeBien
                fields = ["id", "nom", "a_une_adresse", "ordre"]
        return TypeBienSerializer


class RapprochementBienViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """GET /api/rapprochements-biens/?crise=[&statut=PROPOSE] -- les biens qui sont peut-être le
    même, pour les communes que l'appelant gère ; `confirmer` (« même bien ») et `refuser`
    (« biens différents »). Rien n'est jamais fusionné d'office (décision du 20/11/2026)."""
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        from .habitations import institution_accede_commune
        from .models import RapprochementBien

        qs = RapprochementBien.objects.select_related('bien', 'autre', 'bien__type_bien', 'autre__type_bien')
        qs = qs.filter(environment=get_active_environment(self.request))
        if self.request.query_params.get('crise'):
            qs = qs.filter(crise_id=self.request.query_params['crise'])
        qs = qs.filter(statut=self.request.query_params.get('statut') or 'PROPOSE')
        visibles = [r.id for r in qs if institution_accede_commune(self.request, r.bien.commune_code, crise=r.crise)]
        return qs.filter(id__in=visibles)

    def get_serializer_class(self):
        from rest_framework import serializers as drf

        from .models import RapprochementBien

        class FicheCourte(drf.ModelSerializer):
            latitude = drf.SerializerMethodField()
            longitude = drf.SerializerMethodField()
            type_bien_nom = drf.CharField(source="type_bien.nom", read_only=True, default=None)
            photos = drf.SerializerMethodField()

            class Meta:
                model = Habitation
                fields = ["id", "adresse", "statut_evaluation", "nature_degats", "type_bien_nom", "latitude", "longitude",
                          "date_derniere_evaluation", "photos"]

            def get_latitude(self, obj):
                return obj.location.y if obj.location else None

            def get_longitude(self, obj):
                return obj.location.x if obj.location else None

            def get_photos(self, obj):
                return Document.objects.filter(habitation=obj).count()

        class RapprochementSerializer(drf.ModelSerializer):
            bien = FicheCourte(read_only=True)
            autre = FicheCourte(read_only=True)

            class Meta:
                model = RapprochementBien
                fields = ["id", "statut", "distance_m", "manuel", "propose_le", "decide_le", "bien", "autre"]
        return RapprochementSerializer

    def _trancher(self, request, fonction):
        rapprochement = self.get_object()
        try:
            fonction(rapprochement, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="RapprochementBien", objet_id=rapprochement.id,
                  crise=rapprochement.crise, commentaire=f"Rapprochement de biens : {rapprochement.get_statut_display()}")
        return Response(self.get_serializer(rapprochement).data)

    @action(detail=True, methods=['post'])
    def confirmer(self, request, pk=None):
        from . import evaluation_terrain as terrain
        return self._trancher(request, terrain.confirmer)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        from . import evaluation_terrain as terrain
        return self._trancher(request, terrain.refuser)
