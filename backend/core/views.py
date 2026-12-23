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
from .views_referentiels import (  # noqa: F401
    BesoinViewSet,
    CorrespondanceViewSetMixin,
    BesoinCompetenceViewSet,
    BesoinMaterielViewSet,
    RequestTypeBesoinViewSet,
    OfferTypeBesoinViewSet,
    InformationTypeBesoinViewSet,
    _PONT_BESOIN_PAR_AXE,
    _CATALOGUE_TYPE_PAR_AXE,
    TypesALecouteView,
    CompetenceViewSet,
    AffectationCompetenceViewSet,
    RequestTypeViewSet,
    OfferTypeViewSet,
    InformationTypeViewSet,
)
from .views_equipes_outils import (  # noqa: F401
    _notifier_membres_equipe,
    _notifier_contacts_institution,
    _refuser_equipe_homonyme,
    _notify_institution_referent_of_team,
    _creer_equipe_pour_point,
    _notify_new_team_member,
    _affecter_ressource,
    _ressource_retenue_par_equipe,
    _liberer_ressource,
    _synchroniser_competences_des_domaines,
    _poser_encadrement,
    _trier_personnes_affectables,
    _creneaux_choisis,
    _poser_creneaux_planning,
    _confirmer_tours_de_garde,
    _definir_mission,
    _refus_equipe_privee_sur_crise,
    _rattacher_equipe_a_crise,
    _exiger_equipe_admise,
    _assurer_implication_impliquee,
    _nom_canal_meshtastic_equipe,
    _compagnon_pour_equipe,
    _assurer_canal_meshtastic_et_notifier,
    _assurer_canal_meshcore_et_notifier,
    _institutions_liees,
    _institutions_acteurs_liees,
    _assurer_membre_salon_sans_bloquer,
)
from .views_dossiers import (  # noqa: F401
    _notify_dossier_closure,
    DossierViewSet,
    _contribue_au_dossier,
    _exiger_auteur,
    _dossiers_consultables,
    _dossier_de_l_objet,
    _q_contenu_des_dossiers,
    _voit_le_dossier,
    _peut_contribuer_au_dossier,
    _habitations_de_ma_zone,
    _peut_joindre_un_document,
    _q_documents_de_ma_zone,
    _q_dossiers_ou_je_contribue,
    _biens_visibles,
    _voit_le_bien,
    BienSinistreViewSet,
    DocumentViewSet,
    DossierCommentaireViewSet,
    DossierHistoriqueViewSet,
    TypeBienViewSet,
    RapprochementBienViewSet,
)
from .views_radio_reseau import (  # noqa: F401
    RelaisSerieView,
    _compagnon_relaye_par,
    RelaisPlanCanauxView,
    RelaisCorrespondancesCanauxView,
    RelaisMesuresView,
    RelaisAnnonceView,
    FederationCarteLiveView,
    CompteMqttViewSet,
    SalonMatrixEquipeViewSet,
    SalonMatrixMissionViewSet,
    SalonMatrixInstitutionViewSet,
    PositionMatrixView,
    CouvertureRadioSiteViewSet,
    CalibrationRadioViewSet,
    DemandeAccesRadioViewSet,
    RattachementNoeudRadioViewSet,
)
from .views_missions import (  # noqa: F401
    MissionViewSet,
    _page_par_lien,
    _demander_confirmation_par_lien,
    _paragraphe,
    ConfirmerAffectationBenevoleView,
    EngagementRessourcePublicView,
    MaPositionView,
    PositionsEquipesView,
    CreneauEquipeViewSet,
)
from .views_implications import (  # noqa: F401
    _peut_emettre_demande_mobilisation,
    DemandeMobilisationViewSet,
    verdict_mobilisation,
    VerifierDemandeMobilisationView,
    VerifierDemandeMobilisationJsonView,
    _notifier_institutions_impliquees_crise,
    _regulateurs_aut_locale_de_la_crise,
    _notifier_demande_validation_implication,
    _nommer_communes,
    _notifier_verdict_implication,
    _etendre_zone_crise_pour_implication,
    _resume_reglage,
    proposer_aide_pour,
    _engager_equipes,
    ImplicationInstitutionViewSet,
)
from .views_plans_risques import (  # noqa: F401
    _declarer_une_crise,
    SimulationInondationView,
    SimulationInondationAdressesView,
    SimulationRuissellementView,
    SimulationInondationNiveauObserveView,
    SimulationInondationPerimetreView,
    SimulationInondationGeorisquesView,
    ConfigurationAlerteSismiqueViewSet,
    InterlocuteurAlertePCSViewSet,
    RisqueMajeurTypeViewSet,
    RisqueCommunalViewSet,
    NotificationAlertePCSViewSet,
    SecteurRechercheViewSet,
    _notifier_activation_plan_destinataire,
    _notifier_activation_plan,
    _instancier_mission_modele,
    PlanViewSet,
    PlanMissionModeleViewSet,
    AccuserReceptionAlertePCSPublicView,
    SiteSensibleViewSet,
)
from .views_points import (  # noqa: F401
    _declarer_institution_acteur_via_point,
    PointTypeViewSet,
    PointOperationnelViewSet,
    LectureParPointMixin,
    DisponibilitePointEquipeViewSet,
    MaterielCatalogueViewSet,
    _journaliser_l_apport,
    ContributionMaterielViewSet,
    MaterielPointViewSet,
    LogementsDisponiblesView,
    AffecterLogementView,
    FicheIntervenantView,
    SuiviMaterielEvenementViewSet,
    FicheMaterielView,
    _identite_personne_affichable,
)
from .views_habitations import (  # noqa: F401
    _dossier_pour_habitation,
    ModuleDegatsCriseViewSet,
    _nombre_fr,
    _resume_releve,
    HabitationViewSet,
    HabitationCommentaireViewSet,
    HabitationHistoriqueViewSet,
    RattachementHabitationViewSet,
    DossierRelogementViewSet,
)
from .views_equipes import (  # noqa: F401
    _refus_de_prendre_la_ressource,
    TeamViewSet,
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

# --- VUES POUR LA SUPPRESSION VIA TOKEN ---
from django.views import View
from django.http import HttpResponse
from django.shortcuts import get_object_or_404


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
#: Région des paquets construits ici : celle que le proxy impose à la radio (PROXY_REGION_IMPOSEE).
# Région par défaut de l'émission : celle du territoire de l'instance (« nc » en
# Nouvelle-Calédonie, 19/12/2026), sauf MESHCORE_REGION_EMISSION.
from .territoires import territoire_instance as _territoire_instance  # noqa: E402
