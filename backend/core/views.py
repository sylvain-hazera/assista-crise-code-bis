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
from .views_crises import (  # noqa: F401
    _dashboard_zone_filter,
    DashboardStatsView,
    CrisisViewSet,
    CelluleCriseView,
    CelluleUrgencesView,
    ZoneViewSet,
)
from .views_personnes import (  # noqa: F401
    _commune_consultable_pour_secteurs,
    TypeVulnerabiliteViewSet,
    PersonneVulnerableViewSet,
    HabilitationRegistreVulnerablesViewSet,
    _delegation_registre_active,
    _notifier_lecteurs_et_createur_recherche,
    RecherchePersonneViewSet,
    AuteurSeulModifieMixin,
    RecherchePersonneCommentaireViewSet,
    RecherchePersonneHistoriqueViewSet,
    RecherchePersonnePhotoViewSet,
    RecherchePersonneCommentairePhotoViewSet,
    RegistrePresenceViewSet,
    DeclarationSecuriteViewSet,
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

# Les quatre créneaux dans l'ordre de la journée, et la construction de la grille, vivent
# désormais dans `core/grille_disponibilites.py` : l'action assemblait cinq tables dans le
# corps d'une vue, et les campagnes lui en ajoutaient deux. Réexporté ici parce que d'autres
# vues du fichier s'en servent (voir la grille des ressources d'une crise).
from .grille_disponibilites import CRENEAUX_ORDONNES  # noqa: E402
#: Région des paquets construits ici : celle que le proxy impose à la radio (PROXY_REGION_IMPOSEE).
# Région par défaut de l'émission : celle du territoire de l'instance (« nc » en
# Nouvelle-Calédonie, 19/12/2026), sauf MESHCORE_REGION_EMISSION.
from .territoires import territoire_instance as _territoire_instance  # noqa: E402
