from datetime import timedelta

import json
import os
import re
from django.conf import settings
from django.contrib.gis.db.models import GeometryField
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .auth_validation import InstitutionEmailValidator
from .geo_lookup import (
    commune_from_code, commune_from_point, commune_from_code_cached, commune_from_point_cached,
    commune_center_from_code, commune_risques, commune_risques_date_maj,
)
from .permissions import (
    est_administrateur_reel,
    INSTITUTIONAL_TYPES, get_active_environment, effective_role_or_none, mask_email, mask_phone,
    nom_affichable, pseudonyme, est_son_propre_compte,
    strip_masked_fields_in_demo, _peut_gerer_stock_point,
)
from .zone_scoping import object_in_viewer_zone, object_in_viewer_zone_via_commune
from .tracabilite import coordonnees_retirees, retirer_coordonnees
from .validators import validate_convention_file
from .crypto_fields import blind_index
from .notifications_application import bilan as bilan_application
from .models import (
    AffectationRotation,
    NotificationApplication,
    StatutCampagne,
    CampagneDisponibilite,
    CreneauEquipe,
    DossierRelogement,
    CibleCampagne,
    EchelonCiblage,
    EtatCible,
    RotationCampagne,
    Creneau,
    CandidatureAssociation,
    DemandeAccesRadio,
    MoyenAdminRadio,
    NoeudPublicMeshCore,
    RattachementNoeudRadio,
    SolutionRelogement,
    StatutPreuveRadio,
    SourceObservateurMeshCore,
    TacheAdminMeshCore,
    TypeTacheAdminMeshCore, TACHES_ADMIN_MESHCORE_LOCALES, TACHES_ADMIN_SUR_UN_NOEUD,
    NiveauAccesRadio,
    StatutDemandeAccesRadio,
    HabilitationRegistreVulnerables,
    InvitationAssociation,
    Qualification,
    QualificationMembre,
    Environment,
    SiteSensible,
    StatutSiteSensible,
    SuiviSiteSensible,
    ImportOpenData,
    UserRole,
    InstitutionType,
    DemandeMobilisation,
    Institution,
    RoleOperationnel,
    ContactInstitution,
    InstitutionDomaine,
    InstitutionCompetence,
    AffectationRoleOperationnel,
    DelegationCompetence,
    DisponibiliteOperationnelle,
    PointType,
    PointOperationnel,
    TypePersonneAccueillie,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    User, Crisis, Request, RequestPhoto, Offer, OfferPhoto, OfferMessage, Information,
    RecherchePersonneLecture, RecherchePersonneLectureHistorique,
    Document, RecherchePersonnePhoto, RecherchePersonneCommentairePhoto,
    DossierCommentaire, RecherchePersonne, RecherchePersonneCommentaire, RecherchePersonneHistorique,
    DossierHistorique, Besoin, BesoinCompetence, BesoinMateriel, Dossier, Mission, RequestType, RequestTypeBesoin, OfferType, InformationType, OfferTypeBesoin, InformationTypeBesoin, Team, Competence, AffectationCompetence,
    DernierePositionUtilisateur,
    DisponibiliteOffre,
    DisponibilitePointEquipe,
    MaterielPoint,
    MaterielCatalogue,
    CompagnonMeshCore, CompteMqtt, LiaisonMeshtastic,
    TacheAdminMeshtastic, TypeTacheAdminMeshtastic, TACHES_ADMIN_ECRITURE,
    NOM_LONG_MAX_OCTETS, NOM_COURT_MAX_OCTETS,
    CalibrationRadio, CouvertureRadioSite,
    ConfigurationNoeudMeshtastic, MeshtasticConnexionType,
    PUISSANCE_MIN_DBM, PUISSANCE_MAX_DBM, PUISSANCE_MAX_ABSOLUE_DBM,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    CommandeMeshCore,
    TracerouteMeshCore,
    AlerteMeshSOS,
    ConfigurationAlerteSismique,
    ConfigurationAlerteFeu,
    ConfigurationAlerteVigilance,
    VigilanceMeteo,
    InterlocuteurAlertePCS,
    NotificationAlertePCS,
    SecteurRecherche,
    RelaisMeshCore,
    Satellite, VersionSatellite, MiseAJourSatellite,
    JetonEnrolementSatellite,
    ConflitSynchronisation,
    CanalMeshCore,
    CanalMeshCoreDetecte,
    MessageCanalMeshCore,
    BrouillonEnvoi,
    ConfigurationEnvoiInstitution,
    FicheBenevole,
    ModeleMessage,
    SalonMatrixEquipe,
    SalonMatrixMission,
    TypeSalonEquipe,
    SalonMatrixInstitution,
    TypeSalonInstitution,
    ContactMeshCore,
    CompagnonMeshtastic,
    CanalMeshtastic,
    MessageMeshtasticLog,
    MessageCanalMeshtastic,
    ContactMeshtastic,
    NoeudUtilisateurMeshtastic,
    ContributionMateriel,
    StatutMateriel,
    RegistrePresence,
    SuiviMaterielEvenement,
    DeclarationSecurite,
    RisqueMajeurType,
    RisqueCommunal,
    TypeVulnerabilite,
    PersonneVulnerable,
    AffectationPointBenevole,
    Notification,
    AuditLog,
    Zone,
    Plan,
    PlanMissionModele,
    JournalCollectivite,
    BienSinistre,
    StatutEvaluationHabitation,
    Habitation,
    HabitationCommentaire,
    HabitationHistorique,
    RattachementHabitation,
    StatutRattachementHabitation,
    ModuleDegatsCrise,
    PieceIdentiteReserve,
)

class RecherchePersonneCommentairePhotoSerializer(
    serializers.ModelSerializer
):

    preview_url = (
        serializers.SerializerMethodField()
    )

    def get_preview_url(
        self,
        obj
    ):

        return (
            f"/api/"
            f"recherches-personnes-commentaires-photos/"
            f"{obj.id}/preview/"
        )

    class Meta:

        model = (
            RecherchePersonneCommentairePhoto
        )

        fields = "__all__"
        extra_kwargs = {'fichier': {'write_only': True}}

class RequestTypeSerializer(serializers.ModelSerializer):
    """Serializer pour les types de demandes"""
    class Meta:
        model = RequestType
        fields = '__all__'

class OfferTypeSerializer(serializers.ModelSerializer):
    """Serializer pour les types d'offres"""
    class Meta:
        model = OfferType
        fields = '__all__'

class InformationTypeSerializer(serializers.ModelSerializer):
    """Serializer pour les types d'informations"""
    class Meta:
        model = InformationType
        fields = '__all__'

class BesoinSerializer(serializers.ModelSerializer):
    # Nom de la famille : les formulaires publics groupent les thèmes à l'écoute par famille, y
    # compris un sous-besoin écouté seul dont la famille ne l'est pas (21/11/2026).
    parent_nom = serializers.CharField(source="parent.nom", read_only=True, default=None)

    class Meta:
        model = Besoin
        fields = "__all__"

class BesoinCompetenceSerializer(serializers.ModelSerializer):

    besoin_nom = serializers.CharField(
        source='besoin.nom',
        read_only=True
    )

    competence_nom = serializers.CharField(
        source='competence.nom',
        read_only=True
    )

    class Meta:
        model = BesoinCompetence
        fields = "__all__"

class BesoinMaterielSerializer(serializers.ModelSerializer):

    besoin_nom = serializers.CharField(
        source='besoin.nom',
        read_only=True
    )

    materiel_nom = serializers.CharField(
        source='materiel.nom',
        read_only=True
    )

    class Meta:
        model = BesoinMateriel
        fields = "__all__"

class RequestTypeBesoinSerializer(serializers.ModelSerializer):

    request_type_nom = serializers.CharField(
        source='request_type.type',
        read_only=True
    )

    besoin_nom = serializers.CharField(
        source='besoin.nom',
        read_only=True
    )

    class Meta:
        model = RequestTypeBesoin
        fields = "__all__"

class OfferTypeBesoinSerializer(serializers.ModelSerializer):

    offer_type_nom = serializers.CharField(
        source='offer_type.type',
        read_only=True
    )

    besoin_nom = serializers.CharField(
        source='besoin.nom',
        read_only=True
    )

    class Meta:
        model = OfferTypeBesoin
        fields = "__all__"

class InformationTypeBesoinSerializer(serializers.ModelSerializer):

    information_type_nom = serializers.CharField(
        source='information_type.type',
        read_only=True
    )

    besoin_nom = serializers.CharField(
        source='besoin.nom',
        read_only=True
    )

    class Meta:
        model = InformationTypeBesoin
        fields = "__all__"

class SaisieStandardMixin:
    """Quand le standard d'une collectivité remplit le formulaire pour quelqu'un qui téléphone,
    l'adresse électronique n'est plus exigée : l'appelant n'en a pas toujours. Pour tout autre
    dépôt elle le reste — voir core/standard_crise.py."""

    CHAMPS_COURRIEL = ("email_request", "email_offer", "email_information", "contact_email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .standard_crise import est_saisie_standard

        # Posé par le serveur seul : personne ne se déclare « enregistré par la mairie ».
        if "enregistre_pour_autrui_par" in self.fields:
            self.fields["enregistre_pour_autrui_par"].read_only = True
        requete = self.context.get("request")
        if requete is not None and requete.method == "POST" and est_saisie_standard(requete):
            for champ in self.CHAMPS_COURRIEL:
                if champ in self.fields:
                    self.fields[champ].required = False
                    self.fields[champ].allow_blank = True
                    if hasattr(self.fields[champ], "allow_null"):
                        self.fields[champ].allow_null = False


class ChampGeometrie(serializers.ModelField):
    """Une position ou un contour illisible est une erreur de saisie (400), jamais une panne.

    DRF rend un champ de géométrie tel quel, sans le lire : une valeur mal formée arrivait
    jusqu'à la base et le serveur répondait 500 (demandes le 18/11/2026, crises le 31/12/2026).
    Posé pour tous les sérialiseurs d'un coup, ci-dessous. On accepte ce que le site envoie (texte
    « POINT(lon lat) ») et un GeoJSON en texte ou en objet."""

    def to_internal_value(self, data):
        from django.contrib.gis.gdal import GDALException
        from django.contrib.gis.geos import GEOSException, GEOSGeometry

        if data == "":
            if self.allow_null:
                return None
            self.fail("required")
        attendu = self.model_field.geom_type
        if isinstance(data, GEOSGeometry):
            geometrie = data
        else:
            try:
                geometrie = GEOSGeometry(json.dumps(data) if isinstance(data, dict) else str(data))
            except (GEOSException, GDALException, ValueError, TypeError):
                raise serializers.ValidationError(
                    "Position illisible : attendu « POINT(longitude latitude) » ou un point GeoJSON."
                    if attendu == "POINT" else "Contour illisible : attendu un texte WKT ou un GeoJSON.")
        if attendu != "GEOMETRY" and geometrie.geom_type.upper() != attendu:
            raise serializers.ValidationError(
                "La position doit être un point." if attendu == "POINT" else "Ce contour n'a pas la forme attendue.")
        if geometrie.srid is None:
            geometrie.srid = 4326
        if geometrie.empty:
            raise serializers.ValidationError("Position vide.")
        if geometrie.srid == 4326:
            ouest, sud, est, nord = geometrie.extent
            if not (-180 <= ouest and est <= 180 and -90 <= sud and nord <= 90):
                raise serializers.ValidationError("Position hors du globe : longitude puis latitude, en degrés.")
        return geometrie


serializers.ModelSerializer.serializer_field_mapping[GeometryField] = ChampGeometrie


class SansIndexAveugleMixin:
    """Retire les index aveugles (`*_bidx`) de toute sortie d'API (26/10/2026).

    Ce sont des empreintes calculées à partir d'une clé secrète du serveur, qui servent à
    retrouver une ligne par email sans la déchiffrer. Elles n'ont aucun usage côté client -- le
    frontend n'en lit aucune -- mais exposées elles forment un identifiant STABLE : deux fiches
    portant le même index viennent de la même adresse, ce qui permet de recouper les dépôts
    d'une personne, y compris pour un visiteur anonyme. Constaté sur la liste publique des
    demandes, où `email_request_bidx` sortait en clair.

    `read_only` ne suffisait pas : le champ restait sérialisé en sortie, il n'était qu'interdit
    en entrée."""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for champ in [c for c in data if c.endswith('_bidx')]:
            data.pop(champ)
        return data


class UserSerializer(serializers.ModelSerializer):
    """Serializer pour les utilisateurs"""
    password = serializers.CharField(write_only=True, required=True)
    institution_name = serializers.CharField(write_only=True, required=False, allow_blank=True)
    institution_type = serializers.CharField(write_only=True, required=False, allow_blank=True)
    commune_name = serializers.CharField(write_only=True, required=False, allow_blank=True)
    commune_code = serializers.CharField(write_only=True, required=False, allow_blank=True)
    # Secours organisés › AASC (14/12/2026) : l'association est CHOISIE dans l'annuaire
    # (association_id), ou la personne inscrit la sienne (association_a_creer : nom, activite,
    # commune_code, agrement, fonction) -- fiche validée ensuite par l'administrateur.
    association_id = serializers.UUIDField(write_only=True, required=False, allow_null=True)
    association_a_creer = serializers.DictField(write_only=True, required=False, allow_null=True)
    association_a_declarer = serializers.SerializerMethodField()
    institution_nom = serializers.SerializerMethodField()
    #: Département (ou territoire, « 988 ») de l'institution active (19/12/2026) : menu
    #: « Alertes du territoire », centre des cartes.
    institution_departement_code = serializers.SerializerMethodField()
    institution_id = serializers.SerializerMethodField()
    institution_type_code = serializers.SerializerMethodField()
    needs_institution_setup = serializers.SerializerMethodField()
    reserve_a_verifier = serializers.SerializerMethodField()
    acces_registre_vulnerables = serializers.SerializerMethodField()
    acces_membres_association = serializers.SerializerMethodField()
    bureau_association = serializers.SerializerMethodField()
    acces_revue_droits = serializers.SerializerMethodField()
    acces_limite = serializers.SerializerMethodField()
    acces_campagnes = serializers.SerializerMethodField()
    acces_parc_radio = serializers.SerializerMethodField()
    acces_manifestations = serializers.SerializerMethodField()
    acces_benevolat = serializers.SerializerMethodField()
    second_facteur = serializers.SerializerMethodField()
    conventions_a_renouveler = serializers.SerializerMethodField()
    est_benevole_association = serializers.SerializerMethodField()
    acces_radio = serializers.SerializerMethodField()
    niveau_acces_radio = serializers.SerializerMethodField()
    ma_zone = serializers.SerializerMethodField()
    # photo est write_only : l'image passe par l'action preview, qui vérifie les droits à chaque
    # appel.
    photo_url = serializers.SerializerMethodField()

    def get_photo_url(self, obj):
        if not obj.photo:
            return None
        return f"/api/users/{obj.id}/preview/"

    def _active_contact(self, obj):
        # ContactInstitution actif mémorisé pendant la sérialisation (institution_nom et
        # institution_id).
        cached = getattr(obj, '_active_contact_cache', 'unset')
        if cached != 'unset':
            return cached
        prefetch = getattr(obj, 'contacts_actifs_prefetch', None)   # UserViewSet, en liste
        if prefetch is not None:
            contact = prefetch[0] if prefetch else None
        else:
            contact = obj.institutions.filter(actif=True).select_related('institution__type').first()
        obj._active_contact_cache = contact
        return contact

    def get_institution_nom(self, obj):
        contact = self._active_contact(obj)
        return contact.institution.nom if contact else None

    def get_institution_departement_code(self, obj):
        contact = self._active_contact(obj)
        return contact.institution.departement_code if contact else None

    def get_institution_type_code(self, obj):
        # Même critère que _institution_est_autorite_locale (core/views.py).
        contact = self._active_contact(obj)
        return contact.institution.type.code if contact and contact.institution.type else None

    def get_institution_id(self, obj):
        # Restreint côté frontend les responsables d'un point aux membres de sa propre institution.
        contact = self._active_contact(obj)
        return str(contact.institution_id) if contact else None

    def get_ma_zone(self, obj):
        # Calculés par Institution.save(), à partir de User.institution (pas de
        # ContactInstitution).
        institution = getattr(obj, 'institution', None)
        if institution is None or not institution.commune_code:
            return None
        # Aléas lus une fois par commune pour toute une liste d'utilisateurs (souvent de la
        # même institution) au lieu de 2 lectures par utilisateur.
        memo = self.context.setdefault('_risques_par_commune', {})
        if institution.commune_code not in memo:
            memo[institution.commune_code] = (
                commune_risques(institution.commune_code),
                commune_risques_date_maj(institution.commune_code),
            )
        risques, risques_date_maj = memo[institution.commune_code]
        return {
            "niveau": institution.secteur_niveau_effectif,
            "nom": institution.secteur_nom,
            # Risques de la seule commune de l'institution, même pour un secteur plus large.
            "risques": risques,
            "risques_date_maj": risques_date_maj,
        }

    def get_needs_institution_setup(self, obj):
        # Autorité locale activée mais sans institution : le frontend propose « Finalisez votre
        # inscription ».
        return bool(obj.is_active and obj.type == UserRole.LOCAL_AUTHORITY and obj.pending_institution_name)

    def get_reserve_a_verifier(self, obj):
        # Candidature à la réserve non encore traitée : bannière « à vérifier ».
        return bool(obj.souhaite_rejoindre_reserve and not obj.reserve_verifiee)

    def get_bureau_association(self, obj):
        """Au bureau d'une association active (16/12/2026) : ouvre l'espace d'administration
        (pages Membres et Mobilisations) même à un compte simple. Voir
        permissions.est_bureau_association."""
        from .permissions import est_bureau_association
        return est_bureau_association(obj)

    def get_acces_membres_association(self, obj):
        """Qui voit la page « Membres association » -- affichage du menu et garde de route.

        Demande du 28/10/2026 : « une institution non asso ne doit pas voir cette page ». La
        page s'y fermait d'elle-même mais restait visible de tous les rôles institutionnels, ce
        qui la faisait paraître cassée à une mairie plutôt qu'absente.

        Calculé serveur parce qu'aucun des trois critères n'est vérifiable côté navigateur :

        1. **L'administrateur**, qui doit pouvoir débloquer une association dont le bureau a
           perdu ses accès (voir recrutement_association.peut_instruire).
        2. **Un compte rattaché à une AASC** : c'est le cas courant.
        3. **Un membre du bureau d'une AASC**, même si son propre compte est rattaché ailleurs
           -- un agent de mairie peut très bien être au bureau de l'association locale, et le
           critère du seul rattachement le priverait de la page dont il a la charge.
        """
        # Import local : institution_attachment importe deja des serializers ailleurs, un
        # import en tete de module fermerait le cycle.
        from .institution_attachment import est_type_associatif, filtre_associatif

        if obj.type == UserRole.ADMINISTRATOR:
            return True

        institution = getattr(obj, 'institution', None)
        if institution is not None and institution.type_id and institution.actif:
            if est_type_associatif(institution.type.code):
                return True

        # Le bureau d'une association -- AASC ou réserve communale (23/11/2026).
        return ContactInstitution.objects.filter(
            filtre_associatif(), utilisateur=obj, actif=True, membre_bureau=True,
            institution__actif=True,
        ).exists()

    def get_acces_limite(self, obj):
        """Domaines fermés à ce compte parce que sa structure est à accès limité (22/12/2026,
        core/acces_limite.py) ; liste vide sinon. Pour le SEUL compte de la requête."""
        requete = self.context.get('request')
        if requete is None or not getattr(requete.user, 'is_authenticated', False) or requete.user.id != obj.id:
            return None
        from .acces_limite import domaines_fermes
        try:
            return domaines_fermes(requete)
        except Exception:  # noqa: BLE001 — jamais une page de profil en erreur pour cela
            return []

    def get_acces_revue_droits(self, obj):
        """Qui voit « Revue des droits » (23/11/2026, core/revue_droits.py) : l'administrateur,
        et le bureau, le contact principal ou un responsable d'une institution. Calculé pour le
        SEUL compte de la requête (trois requêtes : pas dans la liste des utilisateurs)."""
        requete = self.context.get('request')
        if requete is None or not getattr(requete.user, 'is_authenticated', False) or requete.user.id != obj.id:
            return None
        if obj.type == UserRole.ADMINISTRATOR:
            return True
        from .revue_droits import institutions_revisables
        return bool(institutions_revisables(obj, get_active_environment(requete)))

    def get_conventions_a_renouveler(self, obj):
        """Collectivités dont ce compte doit accepter la nouvelle version de la convention
        (bandeau de rappel). Seulement pour soi-même : ce n'est l'affaire de personne d'autre."""
        from .convention_sous_traitance import conventions_a_renouveler

        request = self.context.get("request")
        demandeur = getattr(request, "user", None)
        pour_soi = (self.context.get("pour_soi")
                    or (demandeur is not None and getattr(demandeur, "is_authenticated", False)
                        and demandeur.pk == obj.pk))
        if not pour_soi:
            return []
        return [{"id": str(i.pk), "nom": i.nom, "version_acceptee": i.convention_sous_traitance_version}
                for i in conventions_a_renouveler(obj)]

    def get_second_facteur(self, obj):
        """Où en est la protection du compte. Complet pour soi-même (le site s'en sert pour
        rappeler l'échéance) ; pour le compte d'un autre, seul un administrateur voit si la
        protection est active — de quoi savoir à qui proposer une réinitialisation."""
        from . import second_facteur

        request = self.context.get("request")
        demandeur = getattr(request, "user", None)
        if demandeur is None or not getattr(demandeur, "is_authenticated", False):
            # Réponse de connexion : `request.user` n'est pas encore posé, mais c'est bien
            # son propre compte que la personne reçoit.
            if self.context.get("pour_soi"):
                etat = second_facteur.etat(obj)
                return {**etat, "date_limite": etat["date_limite"].isoformat() if etat["date_limite"] else None}
            return None
        if demandeur.pk == obj.pk:
            etat = second_facteur.etat(obj)
            return {**etat, "date_limite": etat["date_limite"].isoformat() if etat["date_limite"] else None}
        if getattr(demandeur, "type", None) == UserRole.ADMINISTRATOR:
            return {"actif": second_facteur.second_facteur_actif(obj) is not None}
        return None

    def get_acces_campagnes(self, obj):
        """Qui voit « Campagnes de disponibilité » : ceux qui peuvent en mener une.

        Distinct de `acces_membres_association` depuis le 14/11/2026 : les campagnes servent
        aussi aux mairies, qui n'ont ni bureau ni page « Membres ». Le critère est donc le
        périmètre de pilotage lui-même (voir `campagnes_disponibilite.perimetre_de_pilotage`),
        pas le type de l'institution."""
        from .campagnes_disponibilite import perimetre_de_pilotage

        if obj.type == UserRole.ADMINISTRATOR:
            return True
        institutions, equipes = perimetre_de_pilotage(obj)
        return bool(institutions or equipes)

    def get_acces_parc_radio(self, obj):
        """« Parc radio » (17/12/2026) : l'administrateur, un acteur institutionnel pour son
        institution, le bureau d'une association et ses référents transmissions."""
        from .models import ContactInstitution
        from .permissions import INSTITUTIONAL_TYPES, est_bureau_association
        if obj.type == UserRole.ADMINISTRATOR:
            return True
        if obj.type in INSTITUTIONAL_TYPES and obj.institution_id:
            return True
        return est_bureau_association(obj) or ContactInstitution.objects.filter(
            utilisateur=obj, actif=True, referent_transmissions=True, institution__actif=True).exists()

    def get_acces_manifestations(self, obj):
        """« Mes manifestations » (26/11/2026) : membre actif ou bureau d'une association
        (core/manifestations.py). L'administrateur aussi, pour dépanner."""
        from . import manifestations as mf
        return obj.type == UserRole.ADMINISTRATOR or bool(mf.associations_de(obj))

    def get_acces_benevolat(self, obj):
        """« Manifestations » à organiser et « Bénévolat » (valorisation, reçus) : le bureau
        d'une association, et l'administrateur."""
        from . import manifestations as mf
        return obj.type == UserRole.ADMINISTRATOR or bool(mf.associations_organisees_par(obj))

    def get_est_benevole_association(self, obj):
        """Ce compte est-il membre d'une association agréée de sécurité civile ?

        Pilote l'entrée « Ma fiche de bénévole » du menu. Distinct de
        `acces_membres_association`, qui répond à « qui ADMINISTRE des membres » : un
        administrateur y est vrai sans être bénévole de personne, et lui proposer de compléter
        une fiche d'adhérent n'aurait pas de sens.

        Le critère est le rattachement associatif actif, pas le type de compte : un bénévole
        est `UTIL_SIMPLE` jusqu'à ce qu'on le désigne encadrant, et un agent de mairie peut
        être adhérent de l'association locale.
        """
        from .institution_attachment import filtre_associatif

        # Adhérent d'une association -- AASC ou réserve communale (23/11/2026).
        return ContactInstitution.objects.filter(
            filtre_associatif(), utilisateur=obj, actif=True, institution__actif=True,
        ).exists()

    def _niveau_radio(self, obj):
        """Niveau d'accès radio, calculé pour le SEUL compte de la requête.

        Volontairement `None` pour les autres : le calcul coûte quatre requêtes (nœuds
        personnels des deux protocoles, passerelles de l'institution, droits accordés) et
        `UserSerializer` sert aussi la liste de /admin/utilisateurs, où ce serait un N+1 pour
        une information dont cette page ne fait rien. La vue administrative des droits radio est
        /api/demandes-acces-radio/, qui les lit en une requête."""
        requete = self.context.get('request')
        if requete is None or not getattr(requete.user, 'is_authenticated', False):
            return None
        if requete.user.id != obj.id:
            return None
        cache = getattr(obj, '_niveau_radio_cache', 'unset')
        if cache == 'unset':
            from .acces_radio import niveau_acces_radio
            cache = niveau_acces_radio(obj)
            obj._niveau_radio_cache = cache
        return cache

    def get_niveau_acces_radio(self, obj):
        return self._niveau_radio(obj)

    def get_acces_radio(self, obj):
        """Affichage du menu Radio et garde de route (radioGuard).

        Vrai dès qu'un niveau est ouvert. Le menu reste visible SANS ce droit -- c'est la page
        /admin/radio qui explique ce qu'il faut et permet de le demander ; la masquer
        supprimerait la porte d'entrée, comme pour « Habilitations registre »."""
        niveau = self._niveau_radio(obj)
        if niveau is None:
            return None
        return niveau != NiveauAccesRadio.AUCUN

    def get_acces_registre_vulnerables(self, obj):
        # Affichage du menu seulement ; l'accès réel est contrôlé par core/vulnerabilites.py.
        #
        # Volontairement vrai dès que la DÉSIGNATION existe, sans exiger que l'engagement au
        # secret soit signé : c'est la page du registre qui fait signer, la masquer rendrait
        # l'engagement impossible à prendre. Les fiches, elles, restent fermées jusqu'à la
        # signature (filter_personnes_vulnerables_queryset).
        from .vulnerabilites import _delegations_actives, habilitation_active

        # ADMINISTRATOR d'abord, et sans exiger de rattachement : la garde de lecture lui ouvre
        # tout indépendamment de son institution, le menu doit dire la même chose.
        if obj.type == UserRole.ADMINISTRATOR:
            return True
        institution = getattr(obj, 'institution', None)
        if institution is None:
            return False
        # La zone de la requête, comme la garde de lecture (23/12/2026).
        requete = self.context.get('request')
        zone = get_active_environment(requete) if requete is not None else None
        if obj.type == UserRole.LOCAL_AUTHORITY:
            return habilitation_active(obj, institution, zone) is not None
        # Même requête que la garde de lecture, donc date_fin comprise : une délégation échue
        # ne doit plus faire apparaître le menu.
        return _delegations_actives(institution, zone).exists()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'type', 'demo_role',
                  'photo', 'photo_url', 'phone_number', 'password', 'postal_code', 'enabled', 'is_active',
                  'institution_name', 'institution_type', 'commune_name', 'commune_code',
                  'association_id', 'association_a_creer', 'association_a_declarer',
                  'institution_nom', 'institution_id', 'institution_type_code', 'institution_departement_code',
                  'needs_institution_setup', 'ma_zone',
                  'souhaite_rejoindre_reserve', 'reserve_verifiee', 'reserve_a_verifier',
                  'acces_registre_vulnerables', 'acces_membres_association', 'bureau_association', 'acces_revue_droits', 'acces_limite', 'acces_campagnes', 'acces_parc_radio', 'acces_manifestations', 'acces_benevolat', 'second_facteur', 'conventions_a_renouveler',
                  'est_benevole_association',
                  'acces_radio', 'niveau_acces_radio']
        extra_kwargs = {
            'password': {'write_only': True},
            # Unicité de `username` retirée du niveau CHAMP pour être traitée dans `validate()`,
            # où l'on connaît aussi l'email. DRF exécute les validateurs de champ AVANT
            # `validate()` : tant que celui-ci restait, il court-circuitait tout et répondait
            # « A user with that username already exists. » -- en anglais, et sur un champ que
            # le formulaire d'inscription ne montre pas. L'unicité reste garantie en base, et
            # `validate()` la vérifie explicitement avant d'y arriver.
            'username': {'validators': []},
            'first_name': {'required': False},
            'last_name': {'required': False},
            'phone_number': {'required': False},
            'photo': {'required': False, 'write_only': True},
            'postal_code': {'required': False},
            'enabled': {'required': False},
            'demo_role': {'required': False},
            # is_active : seulement via les actions dédiées, qui journalisent.
            'is_active': {'read_only': True},
            # Seulement via UserViewSet.verifier_reserve (sinon un candidat pourrait se valider
            # lui-même).
            'reserve_verifiee': {'read_only': True},
        }

    def to_representation(self, instance):
        """En zone DEMO, email, téléphone, username (souvent l'email) **et nom** sont masqués à
        l'affichage, jamais en base.

        Le nom a été ajouté le 07/11/2026 : il manquait, et la page Utilisateurs affichait donc
        en démonstration les prénoms et noms des vraies personnes de la production — `User` est
        partagé entre les deux zones, contrairement à tout le contenu. Pseudonyme stable, pour
        qu'un scénario de démonstration reste suivable d'un écran à l'autre (voir
        core/permissions.py:pseudonyme).

        Sauf sa propre fiche : se masquer à soi-même ne protège personne et rend la zone de
        démonstration incompréhensible."""
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['email'] = mask_email(data.get('email'))
            data['phone_number'] = mask_phone(data.get('phone_number'))
            data['username'] = mask_email(data.get('username'))
            if not est_son_propre_compte(request, instance):
                prenom, patronyme = pseudonyme(instance)
                data['first_name'] = prenom
                data['last_name'] = patronyme
        return data

    def validate_demo_role(self, value):
        # Un formulaire multipart ne peut pas envoyer `null` — une chaîne vide signifie
        # "retirer l'accès démo" (voir page Utilisateurs, option "Aucun accès démo").
        return value or None

    def validate(self, attrs):
        # Vérification limitée à la création : le formulaire d'édition ne renvoie pas les
        # informations d'inscription.
        if self.instance is None:
            email = attrs.get('email')
            user_type = attrs.get('type')
            request = self.context.get('request')

            # Aucun rôle ne se demande à l'inscription (21/12/2026) : `demo_role` et `enabled`
            # étaient acceptés tels quels, et REGULATEUR donnait un compte actif avec les droits
            # d'un acteur institutionnel.
            if not (request and est_administrateur_reel(request)):
                attrs.pop('demo_role', None)
                attrs.pop('enabled', None)
                # L'identifiant vaut l'adresse (23/12/2026) : choisi librement, un identifiant en
                # « .assista-crise.local » se faisait passer pour un compte de service et sortait
                # de la main courante. Et ces adresses sont celles des ponts et des satellites.
                attrs.pop('username', None)
                from .tracabilite import SUFFIXES_COMPTES_SYSTEME
                if (email or '').strip().lower().endswith(SUFFIXES_COMPTES_SYSTEME):
                    raise serializers.ValidationError({'email': "Cette adresse est réservée."})
                if user_type == UserRole.REGULATEUR:
                    raise serializers.ValidationError(
                        {'type': "Seul un administrateur peut créer un compte Régulateur."})

            # PRÉNOM ET NOM exigés à l'inscription depuis le 11/11/2026, sur demande explicite.
            # Les deux restent `required: False` au niveau CHAMP (`extra_kwargs`) et c'est
            # voulu : le même sérialiseur sert les mises à jour partielles, où exiger un nom
            # ferait échouer la modification d'un numéro de téléphone. La règle appartient donc
            # à la création, pas au champ.
            #
            # La vérification est ici et pas seulement dans le formulaire parce que
            # `/api/register/` est ouvert (`AllowAny`) : une inscription sans prénom passerait
            # par n'importe quel autre client, et on se retrouverait avec des comptes
            # identifiés par un seul mot — exactement ce qu'on vient de corriger.
            manquants = {
                champ: "Ce champ est obligatoire."
                for champ, valeur in (('first_name', attrs.get('first_name')),
                                      ('last_name', attrs.get('last_name')))
                if not (valeur or '').strip()
            }
            if manquants:
                raise serializers.ValidationError(manquants)

            # Compte deja existant : posé AVANT tout le reste, et rendu en francais sur la clé
            # `email`. Le refus venait jusqu'ici du validateur d'unicité par défaut sur
            # `username`, qui répondait « A user with that username already exists. » -- en
            # anglais, et en nommant un champ que la personne n'a jamais rempli (le formulaire
            # d'inscription ne demande qu'une adresse). Constaté en production le 28/10/2026 :
            # quatre tentatives de suite sans que la personne puisse comprendre.
            #
            # Le message dit aussi quoi faire, et couvre les DEUX cas : le compte qu'on a oublié
            # avoir créé, et le compte créé par une invitation et jamais activé -- ce second cas
            # devient fréquent depuis les invitations par email, et réinscrire n'y change rien.
            deja_pris = "Un compte existe déjà avec cette adresse. Connectez-vous, ou " \
                "utilisez « mot de passe oublié » pour en reprendre la main. Si vous avez " \
                "reçu une invitation, suivez plutôt le lien d'activation qu'elle contient."

            if email and User.objects.filter(email_bidx=blind_index(email)).exists():
                raise serializers.ValidationError({'email': deja_pris})

            # Le formulaire d'inscription envoie l'email comme identifiant, donc ce cas ne se
            # distingue du précédent que pour un compte créé à la main avec un identifiant
            # choisi. On le signale quand même sur `email` : c'est le seul champ que
            # l'inscription expose, et laisser remonter une IntegrityError serait un 500.
            # (L'identifiant est chiffré et n'est plus unique depuis le 18/11/2026 : seule
            # l'adresse, par son index aveugle, dit si le compte existe.)

            if user_type == UserRole.ADMINISTRATOR:
                # ADMIN ne représente pas une institution : pas de domaine email à prouver. Seul un
                # administrateur authentifié peut créer un compte ADMIN (la validation de domaine
                # n'est pas un contrôle d'accès).
                if not (request and est_administrateur_reel(request)):
                    raise serializers.ValidationError(
                        {'type': "Seul un administrateur peut créer un compte Administrateur."}
                    )
            elif user_type == UserRole.LOCAL_AUTHORITY and not (attrs.get('institution_name') or '').strip():
                # Sans institution_name, le rattachement ne peut être ni proposé ni rappelé :
                # l'inscription AUT_LOCALE est rétrogradée en utilisateur simple (les secours RCSC
                # se rattachent à une mairie existante par commune).
                attrs['type'] = UserRole.SIMPLE_USER
            if user_type == UserRole.ORGANIZED_RESCUE and (attrs.get('institution_type') or '').lower() == 'aasc':
                self._valider_association(attrs)

            if user_type in {UserRole.LOCAL_AUTHORITY, UserRole.ORGANIZED_RESCUE} and attrs.get('type') == user_type \
                    and not (user_type == UserRole.LOCAL_AUTHORITY and not (attrs.get('institution_name') or '').strip()):
                valid, message, _details = InstitutionEmailValidator.validate_institution_account(
                    email=email,
                    institution_name=attrs.get('institution_name', ''),
                    institution_type=attrs.get('institution_type', ''),
                    commune_name=attrs.get('commune_name', ''),
                    commune_code=attrs.get('commune_code', ''),
                )
                if not valid:
                    raise serializers.ValidationError({'email': message})
            if attrs.get('type') == UserRole.LOCAL_AUTHORITY \
                    and (attrs.get('institution_type') or '').strip().lower() == 'mairie' \
                    and not (attrs.get('commune_code') or '').strip():
                from .commune_obligatoire import SANS_COMMUNE
                raise serializers.ValidationError({'commune_code': SANS_COMMUNE})

        return attrs

    def _valider_association(self, attrs):
        """AASC : l'association choisie dans l'annuaire, ou la fiche de celle qu'on inscrit."""
        from .institution_attachment import filtre_associatif, nom_comparable
        from .models import Commune, Environment
        association_id = attrs.get('association_id')
        fiche = attrs.get('association_a_creer')
        if association_id:
            institution = Institution.objects.filter(
                filtre_associatif("type__code"), pk=association_id, actif=True,
                environment=Environment.PROD).first()
            if institution is None:
                raise serializers.ValidationError(
                    {'association_id': "Cette association n'est plus dans l'annuaire : choisissez-en une autre."})
            attrs['institution_name'] = institution.nom
            attrs['association_a_creer'] = None
        elif fiche:
            nettoyee = {c: str(fiche.get(c) or '').strip() for c in
                        ('nom', 'activite', 'commune_code', 'agrement', 'fonction', 'echelon')}
            erreurs = {}
            if len(nettoyee['nom']) < 2:
                erreurs['nom'] = "Indiquez le nom de l'association."
            if not nettoyee['activite']:
                erreurs['activite'] = "Dites en une phrase ce que fait l'association."
            if not Commune.objects.filter(code=nettoyee['commune_code']).exists():
                erreurs['commune_code'] = "Choisissez la commune du siège dans la liste."
            if not nettoyee['agrement']:
                erreurs['agrement'] = "Indiquez la référence de l'arrêté d'agrément de sécurité civile."
            if not erreurs:
                from .adhesion_association import doublons_possibles
                identiques = [i for i in doublons_possibles(nettoyee['nom'])
                              if nom_comparable(i.nom) == nom_comparable(nettoyee['nom'])]
                if identiques:
                    erreurs['nom'] = (f"« {identiques[0].nom} » est déjà sur Assista-Crise : "
                                      "choisissez-la dans l'annuaire.")
            if erreurs:
                raise serializers.ValidationError({'association_a_creer': erreurs})
            attrs['association_a_creer'] = nettoyee
            attrs['institution_name'] = nettoyee['nom']
            attrs['association_id'] = None

    def get_association_a_declarer(self, obj):
        """L'association que ce compte doit encore faire inscrire, pour le bandeau « Fiche de
        votre association » (14/12/2026). Seulement pour soi ; None quand il n'y a rien à faire."""
        requete = self.context.get('request')
        if not (self.context.get('pour_soi') or (requete is not None and getattr(requete.user, 'id', None) == obj.id)):
            return None
        from .institution_attachment import filtre_associatif
        from .models import DemandeAdhesionAssociation
        demande = DemandeAdhesionAssociation.objects.filter(demandeur=obj).order_by('-date_demande').first()
        if demande is not None and demande.statut == 'EN_ATTENTE':
            return {"nom": demande.nom, "statut": "EN_ATTENTE"}
        if (obj.pending_institution_type or '').lower() != 'aasc':
            return None
        if ContactInstitution.objects.filter(filtre_associatif(), utilisateur=obj, actif=True).exists():
            return None
        if demande is not None and demande.statut == 'REFUSEE':
            return {"nom": demande.nom, "statut": "REFUSEE", "motif": demande.motif_refus}
        return {"nom": obj.pending_institution_name or "", "statut": "A_DECLARER"}

    def create(self, validated_data):
        association_id = validated_data.pop('association_id', None)
        fiche_association = validated_data.pop('association_a_creer', None)
        # Utilisés après confirmation de l'email (core/institution_attachment.py) : jamais de
        # rattachement sur la foi d'un email non vérifié.
        pending_institution_name = validated_data.get('institution_name', '')
        pending_institution_type = validated_data.get('institution_type', '')
        pending_commune_name = validated_data.get('commune_name', '')
        pending_commune_code = validated_data.get('commune_code', '')

        for field in ['institution_name', 'institution_type', 'commune_name', 'commune_code']:
            validated_data.pop(field, None)

        if 'username' not in validated_data:
            validated_data['username'] = validated_data['email']

        user_type = validated_data.get('type')
        if user_type in {UserRole.LOCAL_AUTHORITY, UserRole.ORGANIZED_RESCUE, UserRole.ADMINISTRATOR}:
            # is_active est le champ vérifié à la connexion (/api/token/) : enabled seul ne bloque
            # rien.
            validated_data['enabled'] = False
            validated_data['is_active'] = False

        # AUT_LOCALE : rattachement à l'activation du lien ; SECOURS : à l'approbation du compte
        # (attach_secours_user_to_institution).
        if user_type in {UserRole.LOCAL_AUTHORITY, UserRole.ORGANIZED_RESCUE}:
            validated_data['pending_institution_name'] = pending_institution_name
            validated_data['pending_institution_type'] = pending_institution_type
            validated_data['pending_commune_name'] = pending_commune_name
            validated_data['pending_commune_code'] = pending_commune_code
            if user_type == UserRole.ORGANIZED_RESCUE and association_id:
                validated_data['pending_institution_id'] = association_id

        user = User.objects.create_user(**validated_data)

        if user_type == UserRole.ORGANIZED_RESCUE and fiche_association:
            # La personne inscrit son association : la fiche part tout de suite à
            # l'administrateur, qui contrôle l'agrément et la valide (adhesion_association).
            from . import adhesion_association as aa
            from .models import Environment
            aa.deposer(user, Environment.PROD, nom=fiche_association['nom'],
                       activite=fiche_association['activite'], commune_code=fiche_association['commune_code'],
                       echelon=fiche_association.get('echelon') or 'DEPARTEMENT',
                       agrement=fiche_association['agrement'], fonction=fiche_association.get('fonction') or '')

        return user

    def update(self, instance, validated_data):
        # Un compte peut modifier son propre profil, mais pas type, demo_role ni enabled (sinon il
        # pourrait se donner ADMIN ou s'auto-valider). Réservés à l'administrateur RÉEL depuis le
        # 21/12/2026 : le contrôle acceptait tout rôle institutionnel, démonstration comprise.
        request = self.context.get('request')
        if not (request and est_administrateur_reel(request)):
            for field in ('type', 'demo_role', 'enabled'):
                validated_data.pop(field, None)
            # L'adresse d'autrui ouvre son compte (« mot de passe oublié »).
            if request is None or getattr(request.user, 'pk', None) != instance.pk:
                for field in ('email', 'username'):
                    validated_data.pop(field, None)
            # Son identifiant ne se choisit pas (23/12/2026) : il suit l'adresse, et une adresse
            # de service (« .assista-crise.local ») ne se prend pas.
            validated_data.pop('username', None)
            nouvelle = (validated_data.get('email') or '').strip().lower()
            from .tracabilite import SUFFIXES_COMPTES_SYSTEME
            if nouvelle.endswith(SUFFIXES_COMPTES_SYSTEME):
                raise serializers.ValidationError({'email': "Cette adresse est réservée."})
            if nouvelle and (instance.username or '').strip().lower() == (instance.email or '').strip().lower():
                validated_data['username'] = validated_data['email']
            # L'adresse fait foi pour entrer dans une institution (22/12/2026) : tant que le
            # rattachement n'est pas terminé, elle ne se change pas, sinon il suffisait de
            # prendre celle d'une mairie pour y être rattaché.
            nouvelle = validated_data.get('email')
            if instance.pending_institution_name and nouvelle \
                    and nouvelle.strip().lower() != (instance.email or '').strip().lower():
                raise serializers.ValidationError({
                    'email': "L'adresse ne se modifie pas tant que le rattachement à votre "
                             "institution n'est pas terminé."})
        # Jamais ici : la valeur serait enregistrée en clair (voir ChangePasswordView).
        validated_data.pop('password', None)
        masques = ['email', 'username', 'phone_number']
        # En démonstration, le nom d'autrui est affiché sous un pseudonyme (« Alex Démo-1A2B ») :
        # le formulaire le renvoyait, et le vrai nom était remplacé en base, donc en production
        # (22/12/2026). Son propre nom, affiché en clair, reste modifiable.
        if request is None or getattr(request.user, 'pk', None) != instance.pk:
            masques += ['first_name', 'last_name']
        validated_data = strip_masked_fields_in_demo(request, validated_data, masques)
        return super().update(instance, validated_data)

def validate_crisis_open(crisis, field_name="crisis"):
    """Refuse tout rattachement à une crise clôturée (sans exiger de responsable, contrairement
    à validate_crisis_open_and_monitored). field_name : nom de la FK vers Crisis sur le
    serializer appelant."""
    if crisis is None:
        return
    if crisis.end_date is not None:
        raise serializers.ValidationError(
            {field_name: "Cette crise est clôturée : il n'est plus possible d'y apporter de modification."}
        )


def validate_crisis_open_and_monitored(crisis):
    """Dépôt de demande, offre ou information seulement sur une crise ouverte ayant un
    responsable."""
    validate_crisis_open(crisis)
    if crisis is None:
        return
    if not crisis.implications.filter(responsable__isnull=False, actif=True).exists():
        raise serializers.ValidationError(
            {"crisis": "Cette crise n'a pas encore de responsable désigné : dépôt impossible pour le moment."}
        )


class CrisisSerializer(serializers.ModelSerializer):
    """Serializer pour les crises"""
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    zone_geojson = serializers.SerializerMethodField()
    zone_secteurs_geojson = serializers.SerializerMethodField()
    zones_ajoutees = serializers.SerializerMethodField()
    zone_communes_partielles = serializers.SerializerMethodField()
    author = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    author_nom = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    has_photo = serializers.SerializerMethodField()
    is_open = serializers.SerializerMethodField()
    has_responsable_actif = serializers.SerializerMethodField()
    # `type` reste le code technique (ex: "INCENDIE") : `type_display` est le libellé humain
    # ("Incendie") à afficher partout côté frontend, jamais le code brut.
    type_display = serializers.CharField(source='get_type_display', read_only=True)
    territoire = serializers.SerializerMethodField()

    class Meta:
        model = Crisis
        fields = '__all__'
        # Le lieu se déduit du territoire quand la crise couvre des départements (02/01/2027).
        extra_kwargs = {'photo': {'write_only': True}, 'location': {'required': False}}
        # La clôture se propose par son action dédiée (courriels, échéance) : ces dates ne
        # s'écrivent pas par une modification ordinaire de la crise.
        # Radio (03/12/2026) : code, identifiant de tablette et déclaration radio ne se posent
        # que par crises/rattacher et crises/<id>/declaration-radio.
        read_only_fields = ['fermeture_proposee_le', 'fermeture_proposee_par', 'fermeture_prevue_le',
                            'code_radio', 'cle_client', 'declaration_radio', 'fusionnee_dans',
                            # 02/01/2027 : une simple modification fermait la crise pour toutes
                            # les communes, sans purge, sans journal et sans prévenir personne.
                            'end_date']

    def validate_zone_departements(self, valeur):
        from .geo_reference import DEPARTEMENTS
        if not isinstance(valeur, list) or any(not isinstance(c, str) for c in valeur):
            raise serializers.ValidationError("Liste de codes de département attendue.")
        inconnus = sorted(set(valeur) - set(DEPARTEMENTS))
        if inconnus:
            raise serializers.ValidationError("Département inconnu : " + ", ".join(inconnus))
        return sorted(set(valeur))

    def validate(self, attrs):
        from . import territoire_crise
        attrs = super().validate(attrs)
        avant = list(self.instance.zone_departements or []) if self.instance else []
        siens = attrs.get('zone_departements', avant)
        if siens and ('zone_departements' in attrs or 'zone_secteurs' in attrs):
            attrs['zone_secteurs'] = territoire_crise.composer(attrs.get(
                'zone_secteurs', self.instance.zone_secteurs if self.instance and set(avant) <= set(siens) else None), siens)
        elif avant and not siens:
            attrs.setdefault('zone_secteurs', None)
        if self.instance is None and not attrs.get('location'):
            attrs['location'] = territoire_crise.centre(siens) if siens else None
            if attrs['location'] is None:
                raise serializers.ValidationError({'location': "Indiquez où se passe la crise."})
        return attrs

    def get_territoire(self, obj):
        from . import territoire_crise
        return territoire_crise.libelle(obj)

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_author_nom(self, obj):
        if not obj.author:
            return None
        return nom_affichable(obj.author, self.context.get("request")) or obj.author.username

    def get_commune(self, obj):
        # Le lieu à afficher : d'une crise départementale, son territoire, pas la commune du milieu.
        territoire = self.get_territoire(obj)
        if territoire:
            return territoire
        # Pas de géocodage réseau en liste (coût par ligne) ; seulement sur un retrieve.
        view = self.context.get('view')
        if view is not None and getattr(view, 'action', None) == 'list':
            return commune_from_point_cached(obj.location)
        return commune_from_point(obj.location)

    def get_zone_geojson(self, obj):
        # GEOSGeometry.geojson est une propriété native de GeoDjango — pas besoin de
        # librairie de parsing WKT côté frontend, qui consomme directement ce GeoJSON.
        return json.loads(obj.zone.geojson) if obj.zone else None

    def get_zone_secteurs_geojson(self, obj):
        if not obj.zone_secteurs:
            return None
        # Servi dans la liste publique : au mètre près, un contour de pays pèserait pour rien.
        return json.loads(obj.zone_secteurs.geojson if not obj.zone_departements else
                          json.dumps(json.loads(obj.zone_secteurs.geojson, parse_float=lambda x: round(float(x), 3))))

    def get_zones_ajoutees(self, obj):
        """Les zones dessinées en plus de la zone initiale, avec qui peut les retirer."""
        from . import zones_crise
        from .permissions import effective_role_or_none
        from .zone_scoping import _memo

        request = self.context.get('request')
        user = getattr(request, 'user', None)
        connecte = bool(user and user.is_authenticated)
        admin = connecte and effective_role_or_none(request) == UserRole.ADMINISTRATOR
        siennes = _memo(request, 'institutions_de', lambda: zones_crise.institutions_de(user)) if connecte else set()
        maitre = admin or (connecte and obj.author_id == user.id)
        return [
            {
                'id': str(z.id), 'nom': z.nom,
                'institution': str(z.institution_id) if z.institution_id else None,
                'institution_nom': z.institution.nom if z.institution_id else None,
                'geojson': json.loads(z.geometrie.geojson),
                'date_creation': z.date_creation,
                'peut_retirer': bool(maitre or (z.institution_id and z.institution_id in siennes)
                                     or (connecte and z.auteur_id == user.id)),
            }
            for z in obj.zones_ajoutees.all()
        ]

    def get_zone_communes_partielles(self, obj):
        return sorted(c.commune_code for c in obj.contributions_zone_communes.all() if c.partielle)

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def get_is_open(self, obj):
        # Pas de champ de statut dédié : une crise sans date de fin est considérée
        # ouverte. Évite un second état à synchroniser avec end_date.
        return obj.end_date is None

    def get_has_responsable_actif(self, obj):
        # En Python sur .all() (réutilise prefetch_related('implications')) plutôt qu'un
        # .filter().exists() qui ignorerait le cache et relancerait une requête par crise.
        return any(i.responsable_id and i.actif for i in obj.implications.all())

class RequestSerializer(SaisieStandardMixin, SansIndexAveugleMixin, serializers.ModelSerializer):
    """Demande d'aide. La localisation n'est visible que de la mairie, des secours et des
    bénévoles affectés au dossier ; null pour les autres."""
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    author = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    author_nom = serializers.SerializerMethodField()
    author_email = serializers.CharField(source="author.email", read_only=True, default=None)
    author_type = serializers.CharField(source="author.type", read_only=True, default=None)
    crisis_nom = serializers.CharField(source="crisis.name", read_only=True, default=None)
    request_type_nom = serializers.CharField(source="request_type.type", read_only=True, default=None)
    request_type_code = serializers.CharField(source="request_type.code", read_only=True, default=None)
    has_photo = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    distance_from_crisis_km = serializers.SerializerMethodField()
    est_affectee = serializers.SerializerMethodField()

    class Meta:
        model = Request
        fields = '__all__'
        # actif : seulement via destroy/reactiver (journalisés). Jetons jamais exposés.
        # email_request_bidx calculé par save(), jamais fourni par le client.
        extra_kwargs = {
            'photo': {'write_only': True}, 'actif': {'read_only': True},
            'deletion_token': {'write_only': True}, 'edition_token': {'write_only': True},
            'email_request_bidx': {'read_only': True},
        }

    def _location_visible(self, obj) -> bool:
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated and request):
            return False
        # Rôle institutionnel et zone de compétence requis (zone_scoping.object_in_viewer_zone).
        if effective_role_or_none(request) in INSTITUTIONAL_TYPES and object_in_viewer_zone(request, obj):
            return True
        return obj.dossiers.filter(participants__utilisateur=user).exists()

    def get_latitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.x if obj.location else None

    def get_commune(self, obj):
        if not self._location_visible(obj):
            return None
        view = self.context.get('view')
        if view is not None and getattr(view, 'action', None) == 'list':
            return commune_from_code_cached(obj.commune_code) or commune_from_point_cached(obj.location)
        return commune_from_code(obj.commune_code) or commune_from_point(obj.location)

    def get_distance_from_crisis_km(self, obj):
        if not self._location_visible(obj):
            return None
        distance = getattr(obj, 'distance_from_crisis', None)
        return round(distance.km, 1) if distance is not None else None

    def get_est_affectee(self, obj):
        # Annoté par vue_secteur en liste ; requête directe sinon.
        nb_equipes = getattr(obj, 'nb_equipes_affectees', None)
        if nb_equipes is not None:
            return nb_equipes > 0
        return obj.assigned_teams.exists()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Ce qui ouvre une porte se lit dans le dossier, par qui intervient (core/consignes_acces.py).
        # Le déposant relit ici ce qu'il a écrit.
        moi = getattr(getattr(self.context.get('request'), 'user', None), 'pk', None)
        if not moi or instance.author_id != moi:
            data.pop('consignes_acces', None)
        if not self._location_visible(instance):
            # Hors zone ou anonyme : aucune donnée personnelle (le masquage DEMO ne concerne que
            # les acteurs autorisés).
            data['location'] = None
            data['first_name_request'] = None
            data['last_name_request'] = None
            data['author_nom'] = None
            data['email_request'] = None
            data['phone_request'] = None
            data['author_email'] = None
        else:
            request = self.context.get('request')
            if request is not None and get_active_environment(request) == Environment.DEMO:
                data['email_request'] = mask_email(data.get('email_request'))
                data['phone_request'] = mask_phone(data.get('phone_request'))
                data['author_email'] = mask_email(data.get('author_email'))
        # Liste : sans email ni téléphone, ils ne viennent qu'avec la fiche ouverte, tracée
        # objet par objet (voir core/tracabilite.py, « Coordonnées retirées des listes »).
        if coordonnees_retirees(self.context.get('request'), self.context.get('view'), 'Request'):
            retirer_coordonnees(data, 'Request')
        return data

    def get_author_nom(self, obj):
        if not obj.author:
            return None
        full_name = nom_affichable(obj.author, self.context.get("request"))
        return full_name or obj.author.email

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def validate(self, attrs):
        validate_crisis_open_and_monitored(attrs.get('crisis'))
        # Classement « quoi + pour qui » (27/11/2026) : pour qui et catégorie d'animaux.
        from .classement import normaliser
        erreurs = normaliser(attrs, "demande", self.instance)
        if erreurs:
            raise serializers.ValidationError(erreurs)
        return attrs

    def update(self, instance, validated_data):
        request = self.context.get('request')
        validated_data = strip_masked_fields_in_demo(request, validated_data, ('email_request', 'phone_request'))
        return super().update(instance, validated_data)


class RequestPublicEditSerializer(serializers.ModelSerializer):
    """Modification par l'auteur via le lien email (edition_token), sans compte. Champs limités
    au contenu : ni status, ni request_type, ni identité."""

    class Meta:
        model = Request
        fields = [
            'description', 'hebergement_duree', 'type_loyer', 'loyer_montant_min',
            'loyer_montant_max', 'type_logement', 'niveau_logement', 'acces_etage',
            'nombre_pieces', 'nombre_chambres', 'capacite_adultes', 'capacite_enfants',
            'animaux_acceptes', 'jardin', 'pmr_compatible', 'zone_recherche_rayon_km',
            'nombre_places_assises',
        ]


class RequestPhotoSerializer(serializers.ModelSerializer):
    """Photo additionnelle d'une demande d'aide (galerie, 9 max en plus de la principale déjà
    stockée sur Request.photo) — voir RequestPhoto.__doc__."""

    class Meta:
        model = RequestPhoto
        fields = '__all__'
        extra_kwargs = {'image': {'write_only': True}}

    def validate(self, attrs):
        request_obj = attrs.get('request') or (self.instance.request if self.instance else None)
        if request_obj and request_obj.photos.count() >= 9:
            raise serializers.ValidationError({
                "image": "Maximum 9 photos additionnelles (10 au total avec la principale)."
            })
        return attrs


class OfferSerializer(SaisieStandardMixin, SansIndexAveugleMixin, serializers.ModelSerializer):
    """Offre d'aide. La localisation n'est visible que des acteurs institutionnels de la zone ;
    null pour les autres."""
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    author = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    author_nom = serializers.SerializerMethodField()
    author_email = serializers.CharField(source="author.email", read_only=True, default=None)
    author_phone = serializers.CharField(source="author.phone_number", read_only=True, default=None)
    author_type = serializers.CharField(source="author.type", read_only=True, default=None)
    crisis_nom = serializers.CharField(source="crisis.name", read_only=True, default=None)
    mission_titre = serializers.CharField(source="mission.titre", read_only=True, default=None)
    materiel_catalogue_nom = serializers.CharField(source="materiel_catalogue.nom", read_only=True, default=None)
    # Dénormalisé pour repérer côté client les offres de soins médicaux/paramédicaux (calque
    # carte "Personnel secourisme") sans avoir à résoudre le FK offer_type séparément.
    offer_type_nom = serializers.CharField(source="offer_type.type", read_only=True, default=None)
    has_photo = serializers.SerializerMethodField()
    competences_libelles = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    distance_from_crisis_km = serializers.SerializerMethodField()
    # Progression de la ressource (EngagementRessource) ; None si jamais affectée.
    engagement_statut = serializers.CharField(source='engagement.statut', read_only=True, default=None)
    engagement_statut_libelle = serializers.SerializerMethodField()
    # "Logement intervenants" (24/09) : pratique côté client plutôt que de tester
    # accueil_intervenants_valide_par === null soi-même.
    accueil_intervenants_valide = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = '__all__'
        # actif et validation de l'accueil d'intervenants : seulement via les actions dédiées.
        # Jetons jamais exposés.
        extra_kwargs = {
            'photo': {'write_only': True}, 'actif': {'read_only': True},
            'deletion_token': {'write_only': True}, 'reponse_token': {'write_only': True},
            'accueil_intervenants_valide_par': {'read_only': True},
            'accueil_intervenants_valide_le': {'read_only': True},
            # email_offer_bidx : voir le commentaire équivalent sur RequestSerializer.
            'email_offer_bidx': {'read_only': True},
        }

    def get_accueil_intervenants_valide(self, obj):
        return obj.accueil_intervenants_valide_par_id is not None

    def get_competences_libelles(self, obj):
        return [c.nom for c in obj.competences.all()]

    def get_engagement_statut_libelle(self, obj):
        engagement = getattr(obj, 'engagement', None)
        return engagement.get_statut_display() if engagement else None

    def _location_visible(self, obj) -> bool:
        # Rôle institutionnel et zone requis (pas de branche « participant du dossier » pour une
        # offre).
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated and request):
            return False
        return effective_role_or_none(request) in INSTITUTIONAL_TYPES and object_in_viewer_zone(request, obj)

    def get_latitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.x if obj.location else None

    def get_commune(self, obj):
        if not self._location_visible(obj):
            return None
        view = self.context.get('view')
        if view is not None and getattr(view, 'action', None) == 'list':
            return commune_from_code_cached(obj.commune_code) or commune_from_point_cached(obj.location)
        return commune_from_code(obj.commune_code) or commune_from_point(obj.location)

    def get_distance_from_crisis_km(self, obj):
        if not self._location_visible(obj):
            return None
        distance = getattr(obj, 'distance_from_crisis', None)
        return round(distance.km, 1) if distance is not None else None

    def to_representation(self, instance):
        # `location` reste un champ générique auto-généré (écriture WKT inchangée) : on
        # masque juste sa valeur en LECTURE, pas la possibilité de l'écrire à la création.
        data = super().to_representation(instance)
        if not self._location_visible(instance):
            # Hors zone/anonyme : aucune donnée personnelle exposée, en PROD comme en DEMO —
            # voir RequestSerializer.to_representation pour le même principe.
            data['location'] = None
            data['first_name_offer'] = None
            data['last_name_offer'] = None
            data['author_nom'] = None
            data['email_offer'] = None
            data['phone_offer'] = None
            data['author_email'] = None
            data['author_phone'] = None
        else:
            request = self.context.get('request')
            if request is not None and get_active_environment(request) == Environment.DEMO:
                data['email_offer'] = mask_email(data.get('email_offer'))
                data['author_email'] = mask_email(data.get('author_email'))
                data['phone_offer'] = mask_phone(data.get('phone_offer'))
                data['author_phone'] = mask_phone(data.get('author_phone'))
        # Liste : sans email ni téléphone, ils ne viennent qu'avec la fiche ouverte, tracée
        # objet par objet (voir core/tracabilite.py, « Coordonnées retirées des listes »).
        if coordonnees_retirees(self.context.get('request'), self.context.get('view'), 'Offer'):
            retirer_coordonnees(data, 'Offer')
        return data

    def get_author_nom(self, obj):
        if not obj.author:
            return None
        full_name = nom_affichable(obj.author, self.context.get("request"))
        return full_name or obj.author.email

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def validate(self, attrs):
        validate_crisis_open_and_monitored(attrs.get('crisis'))
        # Classement « quoi + pour qui » (27/11/2026) : pour qui et catégorie d'animaux.
        from .classement import normaliser
        erreurs = normaliser(attrs, "offre", self.instance)
        if erreurs:
            raise serializers.ValidationError(erreurs)
        return attrs

    def update(self, instance, validated_data):
        request = self.context.get('request')
        validated_data = strip_masked_fields_in_demo(request, validated_data, ('email_offer', 'phone_offer'))
        return super().update(instance, validated_data)


class OfferPublicEditSerializer(serializers.ModelSerializer):
    """Modification par l'auteur via le lien email (reponse_token), sans compte. Champs limités
    à ceux du formulaire public (offer-reponse.component.ts)."""

    class Meta:
        model = Offer
        fields = [
            'description', 'type_logement', 'type_loyer', 'loyer_montant_min',
            'loyer_montant_max', 'nombre_pieces', 'nombre_chambres', 'capacite_adultes',
            'capacite_enfants', 'animaux_acceptes', 'jardin', 'pmr_compatible', 'status',
        ]


class OfferNationalPartialSerializer(serializers.ModelSerializer):
    """Vue nationale partielle des offres (type, statut, crise, date) pour tout acteur
    institutionnel, sans aucune coordonnée."""
    offer_type_nom = serializers.CharField(source="offer_type.type", read_only=True, default=None)
    crisis_nom = serializers.CharField(source="crisis.name", read_only=True, default=None)

    class Meta:
        model = Offer
        fields = ['id', 'offer_type_nom', 'status', 'crisis_nom', 'created_at']


class OfferPhotoSerializer(serializers.ModelSerializer):
    """Photo additionnelle d'une offre d'aide (galerie, 9 max en plus de la principale déjà
    stockée sur Offer.photo) — voir OfferPhoto.__doc__."""

    class Meta:
        model = OfferPhoto
        fields = '__all__'
        extra_kwargs = {'image': {'write_only': True}}

    def validate(self, attrs):
        offer = attrs.get('offer') or (self.instance.offer if self.instance else None)
        if offer and offer.photos.count() >= 9:
            raise serializers.ValidationError({
                "image": "Maximum 9 photos additionnelles (10 au total avec la principale)."
            })
        return attrs


class OfferMessageSerializer(serializers.ModelSerializer):
    """Message du fil de discussion équipe ↔ propriétaire d'une offre — voir OfferMessage."""
    auteur_equipe_nom = serializers.SerializerMethodField()

    class Meta:
        model = OfferMessage
        fields = ['id', 'offer', 'auteur_equipe', 'auteur_equipe_nom', 'contenu', 'date_creation', 'lu_par_institution']
        extra_kwargs = {'auteur_equipe': {'read_only': True}, 'lu_par_institution': {'read_only': True}}

    def get_auteur_equipe_nom(self, obj):
        if not obj.auteur_equipe_id:
            return None
        return nom_affichable(obj.auteur_equipe, self.context.get("request")) or obj.auteur_equipe.email


class DisponibiliteOffreSerializer(serializers.ModelSerializer):
    """Créneau de disponibilité (jour + matin/midi/soir/nuit) d'un bénévole."""

    class Meta:
        model = DisponibiliteOffre
        fields = '__all__'

class DisponibilitePointEquipeSerializer(serializers.ModelSerializer):
    """Créneau de disponibilité d'un membre de l'équipe responsable d'un point opérationnel."""

    membre_nom = serializers.SerializerMethodField()
    affectation_statut = serializers.CharField(source="affectation.statut", read_only=True, default=None)

    class Meta:
        model = DisponibilitePointEquipe
        fields = '__all__'

    def get_membre_nom(self, obj):
        full_name = nom_affichable(obj.membre, self.context.get("request"))
        return full_name or obj.membre.email

    def validate(self, attrs):
        point = attrs.get('point') or (self.instance.point if self.instance else None)
        membre = attrs.get('membre') or (self.instance.membre if self.instance else None)
        if point and membre:
            if not point.equipe or not point.equipe.members.filter(pk=membre.pk).exists():
                raise serializers.ValidationError(
                    {"membre": "Cette personne n'est pas membre de l'équipe responsable de ce point."}
                )
            validate_crisis_open(point.crise, field_name="crise")
        return attrs

class MaterielCatalogueSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaterielCatalogue
        # D'où vient un ajout ne se dit qu'à l'administrateur (action a-valider).
        exclude = ["institution_origine", "crise_origine"]
        read_only_fields = ["a_valider"]


class ContributionMaterielSerializer(serializers.ModelSerializer):
    """Un apport individuel de matériel — voir ContributionMateriel."""

    responsable_nom = serializers.SerializerMethodField()
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)

    class Meta:
        model = ContributionMateriel
        fields = '__all__'

    def get_responsable_nom(self, obj):
        if not obj.responsable:
            return None
        full_name = nom_affichable(obj.responsable, self.context.get("request"))
        return full_name or obj.responsable.email

    def validate(self, attrs):
        materiel_point = attrs.get('materiel_point') or (self.instance.materiel_point if self.instance else None)
        if materiel_point:
            validate_crisis_open(materiel_point.point.crise, field_name="crise")
        return attrs


class MaterielPointSerializer(serializers.ModelSerializer):
    """État du stock d'un item du catalogue matériel sur un point opérationnel."""

    item_nom = serializers.CharField(source="item.nom", read_only=True)
    niveau_stock_libelle = serializers.CharField(source="get_niveau_stock_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    responsable_nom = serializers.SerializerMethodField()
    quantite_totale = serializers.SerializerMethodField()

    class Meta:
        model = MaterielPoint
        fields = '__all__'

    def get_responsable_nom(self, obj):
        if not obj.responsable:
            return None
        full_name = nom_affichable(obj.responsable, self.context.get("request"))
        return full_name or obj.responsable.email

    def get_quantite_totale(self, obj):
        # Dès que la ligne a des mouvements de stock (core/stocks_points.py), c'est le journal
        # qui fait foi : il compte aussi ce qui est sorti. Sinon, comme avant : la somme des
        # apports actifs, ou None si aucun apport tracé (utiliser quantite).
        from .models import MouvementStock
        from .stocks_points import _du_point
        journal = MouvementStock.objects.filter(_du_point(obj.point), article__catalogue_id=obj.item_id)
        if journal.exists():
            return max(int(journal.aggregate(total=Sum('quantite'))['total'] or 0), 0)
        result = obj.contributions.exclude(statut=StatutMateriel.RETIRE).aggregate(total=Sum('quantite'))
        return result['total']

    def validate(self, attrs):
        point = attrs.get('point') or (self.instance.point if self.instance else None)
        if point:
            validate_crisis_open(point.crise, field_name="crise")
        return attrs


class RegistrePresenceSerializer(serializers.ModelSerializer):
    """Registre de présence ("secrétariat") d'un point opérationnel."""

    type_personne_libelle = serializers.CharField(source="get_type_personne_display", read_only=True)
    enregistre_par_nom = serializers.SerializerMethodField()
    # La déclaration d'où vient la ligne (admission d'un évacué) et si son contact reste à
    # compléter (24/11/2026 : « aucun email communiqué à l'entrée »). Jamais le contact lui-même.
    declaration = serializers.SerializerMethodField()
    contact_a_completer = serializers.SerializerMethodField()
    email_manquant = serializers.SerializerMethodField()
    telephone_manquant = serializers.SerializerMethodField()

    class Meta:
        model = RegistrePresence
        fields = '__all__'
        read_only_fields = ['date_arrivee']

    @staticmethod
    def _declaration(obj):
        try:
            return obj.declaration_securite
        except Exception:
            return None

    def get_declaration(self, obj):
        d = self._declaration(obj)
        return str(d.id) if d else None

    def get_contact_a_completer(self, obj):
        d = self._declaration(obj)
        return bool(d and not (d.contact_referent or "").strip() and not (d.telephone_referent or "").strip())

    def get_email_manquant(self, obj):
        # Avant le 24/11/2026, un seul champ « email ou téléphone » : un contact sans « @ » est un
        # numéro, l'email reste à demander.
        d = self._declaration(obj)
        return bool(d and "@" not in (d.contact_referent or ""))

    def get_telephone_manquant(self, obj):
        d = self._declaration(obj)
        return bool(d and not (d.telephone_referent or "").strip())

    def get_enregistre_par_nom(self, obj):
        if not obj.enregistre_par:
            return None
        full_name = nom_affichable(obj.enregistre_par, self.context.get("request"))
        return full_name or obj.enregistre_par.email

    def validate(self, attrs):
        point = attrs.get('point') or (self.instance.point if self.instance else None)
        if point:
            validate_crisis_open(point.crise, field_name="crise")
        return attrs


class SuiviMaterielEvenementSerializer(serializers.ModelSerializer):
    """Suivi d'état/maintenance d'une offre de matériel ("fiche matériel", 24/09) — voir
    SuiviMaterielEvenement.__doc__."""

    etat_libelle = serializers.CharField(source="get_etat_display", read_only=True)
    cree_par_nom = serializers.SerializerMethodField()

    class Meta:
        model = SuiviMaterielEvenement
        fields = '__all__'
        read_only_fields = ['id', 'cree_par', 'date_creation']

    def get_cree_par_nom(self, obj):
        if not obj.cree_par:
            return None
        full_name = nom_affichable(obj.cree_par, self.context.get("request"))
        return full_name or obj.cree_par.email

    def validate(self, attrs):
        point = attrs.get('point') or (self.instance.point if self.instance else None)
        if point:
            validate_crisis_open(point.crise, field_name="crise")
        return attrs


def telephone_valide(valeur):
    """Un numéro saisi à la main : chiffres, espaces, + . - ( ) ; 6 à 20 chiffres. Rend la
    saisie sans espaces de bord, ou "" si vide."""
    texte = str(valeur or '').strip()
    if not texte:
        return ''
    chiffres = sum(c.isdigit() for c in texte)
    if len(texte) > 40 or not all(c.isdigit() or c in ' +.-()' for c in texte) or not 6 <= chiffres <= 20:
        raise serializers.ValidationError({'telephone_referent': "Numéro de téléphone invalide."})
    return texte


class DeclarationSecuriteSerializer(serializers.ModelSerializer):
    """"Je suis en sécurité" — auto-déclaration publique ou recensement opérateur (secrétariat
    d'un centre d'accueil). Aucun champ santé/médical : voir DeclarationSecurite.__doc__."""

    type_declarant_libelle = serializers.CharField(source="get_type_declarant_display", read_only=True)
    situation_libelle = serializers.CharField(source="get_situation_display", read_only=True)
    centre_accueil_nom = serializers.CharField(source="centre_accueil.nom", read_only=True, default=None)
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    declare_par_nom = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    # Déclaré explicitement : EncryptedJSONField hérite de TextField, DRF en ferait une chaîne.
    ages_enfants = serializers.JSONField(required=False)
    # Case du secrétariat « aucun email communiqué à l'entrée » (24/11/2026) : seule façon
    # d'enregistrer sans contact, réservée à qui gère le centre ; le contact se complète ensuite
    # (`declarations-securite/<id>/contact/`).
    contact_non_communique = serializers.BooleanField(required=False, default=False, write_only=True)

    class Meta:
        model = DeclarationSecurite
        fields = '__all__'
        read_only_fields = ['id', 'date_declaration', 'declare_par', 'registre_presence']
        # Optionnelle à la saisie : déduite de centre_accueil.crise pour une saisie au secrétariat.
        extra_kwargs = {'crise': {'required': False},
                        'contact_referent': {'required': False, 'allow_blank': True},
                        'telephone_referent': {'required': False, 'allow_blank': True}}

    def get_declare_par_nom(self, obj):
        if not obj.declare_par:
            return None
        full_name = nom_affichable(obj.declare_par, self.context.get("request"))
        return full_name or obj.declare_par.email

    # Adresse personnelle : visible des seuls acteurs institutionnels.
    def _location_visible(self, obj) -> bool:
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated and request):
            return False
        return effective_role_or_none(request) in INSTITUTIONAL_TYPES

    def get_latitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.x if obj.location else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._location_visible(instance):
            data['location'] = None
        return data

    def validate(self, attrs):
        crise = attrs.get('crise') or (self.instance.crise if self.instance else None)
        if crise:
            validate_crisis_open(crise)
        sans_contact = attrs.pop('contact_non_communique', False)
        if 'telephone_referent' in attrs:
            attrs['telephone_referent'] = telephone_valide(attrs.get('telephone_referent'))
        if self.instance is None or 'contact_referent' in attrs or 'telephone_referent' in attrs:
            contact = (attrs.get('contact_referent', getattr(self.instance, 'contact_referent', '')) or '').strip()
            telephone = attrs.get('telephone_referent', getattr(self.instance, 'telephone_referent', '')) or ''
            if 'contact_referent' in attrs or self.instance is None:
                attrs['contact_referent'] = contact
            if not contact and not telephone:
                request = self.context.get('request')
                centre = attrs.get('centre_accueil')
                admis_sans_contact = bool(
                    self.instance is None and sans_contact and centre is not None and request is not None
                    and request.user.is_authenticated and _peut_gerer_stock_point(request, centre)
                )
                if not admis_sans_contact:
                    raise serializers.ValidationError({'contact_referent': (
                        "Indiquez un email ou un téléphone, ou cochez « Aucun email ni téléphone communiqué à l'entrée »."
                    )})
        return attrs


class AffectationPointBenevoleSerializer(serializers.ModelSerializer):
    """Recrutement d'un bénévole individuel sur un point, depuis une offre d'aide."""

    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    benevole_nom = serializers.SerializerMethodField()
    point_transit_nom = serializers.CharField(source="point_transit.nom", read_only=True, default=None)

    class Meta:
        model = AffectationPointBenevole
        # Le jeton vaut réponse à la place de la personne : il ne part que dans son courriel.
        exclude = ['token_confirmation', 'token_confirmation_empreinte']
        read_only_fields = ['statut', 'date_reponse', 'affecte_par']

    def get_benevole_nom(self, obj):
        full_name = nom_affichable(obj.benevole, self.context.get("request"))
        return full_name or obj.benevole.email


class InformationSerializer(SaisieStandardMixin, SansIndexAveugleMixin, serializers.ModelSerializer):
    """Signalement. La localisation n'est visible que de la mairie, des secours et des bénévoles
    affectés au dossier ; null pour les autres."""
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    author = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    author_nom = serializers.SerializerMethodField()
    author_email = serializers.CharField(source="author.email", read_only=True, default=None)
    author_type = serializers.CharField(source="author.type", read_only=True, default=None)
    crisis_nom = serializers.CharField(source="crisis.name", read_only=True, default=None)
    has_photo = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    distance_from_crisis_km = serializers.SerializerMethodField()

    class Meta:
        model = Information
        fields = '__all__'
        # actif : seulement via destroy/reactiver. Jetons et index aveugle jamais exposés.
        extra_kwargs = {
            'photo': {'write_only': True}, 'actif': {'read_only': True},
            'deletion_token': {'write_only': True}, 'edition_token': {'write_only': True},
            'email_information_bidx': {'read_only': True},
        }

    def _location_visible(self, obj) -> bool:
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated and request):
            return False
        # Rôle institutionnel et zone requis ; Information n'a que commune_code
        # (object_in_viewer_zone_via_commune).
        if effective_role_or_none(request) in INSTITUTIONAL_TYPES and object_in_viewer_zone_via_commune(request, obj):
            return True
        return obj.dossiers.filter(participants__utilisateur=user).exists()

    def get_latitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        if not self._location_visible(obj):
            return None
        return obj.location.x if obj.location else None

    def get_commune(self, obj):
        if not self._location_visible(obj):
            return None
        view = self.context.get('view')
        if view is not None and getattr(view, 'action', None) == 'list':
            return commune_from_code_cached(obj.commune_code) or commune_from_point_cached(obj.location)
        return commune_from_code(obj.commune_code) or commune_from_point(obj.location)

    def get_distance_from_crisis_km(self, obj):
        if not self._location_visible(obj):
            return None
        distance = getattr(obj, 'distance_from_crisis', None)
        return round(distance.km, 1) if distance is not None else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._location_visible(instance):
            # Hors zone/anonyme : aucune donnée personnelle exposée, en PROD comme en DEMO —
            # voir RequestSerializer.to_representation pour le même principe.
            data['location'] = None
            data['first_name_information'] = None
            data['last_name_information'] = None
            data['author_nom'] = None
            data['email_information'] = None
            data['phone_information'] = None
            data['author_email'] = None
        else:
            request = self.context.get('request')
            if request is not None and get_active_environment(request) == Environment.DEMO:
                data['email_information'] = mask_email(data.get('email_information'))
                data['phone_information'] = mask_phone(data.get('phone_information'))
                data['author_email'] = mask_email(data.get('author_email'))
        # Liste : sans email ni téléphone, ils ne viennent qu'avec la fiche ouverte, tracée
        # objet par objet (voir core/tracabilite.py, « Coordonnées retirées des listes »).
        if coordonnees_retirees(self.context.get('request'), self.context.get('view'), 'Information'):
            retirer_coordonnees(data, 'Information')
        return data

    def get_author_nom(self, obj):
        if not obj.author:
            return None
        full_name = nom_affichable(obj.author, self.context.get("request"))
        return full_name or obj.author.email

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def validate(self, attrs):
        validate_crisis_open_and_monitored(attrs.get('crisis'))
        return attrs

    def update(self, instance, validated_data):
        request = self.context.get('request')
        validated_data = strip_masked_fields_in_demo(request, validated_data, ('email_information', 'phone_information'))
        return super().update(instance, validated_data)


class InformationPublicEditSerializer(serializers.ModelSerializer):
    """Modification par l'auteur via le lien email (edition_token), sans compte : title
    seulement."""

    class Meta:
        model = Information
        fields = ['title']


class MyTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Connexion par mot de passe : dernière étape du parcours (voir `core/connexion.py`).

    Deux choses se passent AVANT que le mot de passe soit regardé : le frein par compte, et,
    pour un compte protégé par un second facteur, la vérification que le code a déjà été donné
    (`jeton_etape`, remis par `/api/connexion/code/`). Sans ce jeton la réponse est celle d'un
    mot de passe faux, que le mot de passe soit bon ou non.

    Un client qui n'envoie que l'adresse et le mot de passe (ancienne application mobile,
    satellite, pont radio) continue de fonctionner tant que le compte n'a pas de second
    facteur."""
    username_field = 'email'
    jeton_etape = serializers.CharField(required=False, allow_blank=True, write_only=True)
    appareil = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate(self, attrs):
        from rest_framework.exceptions import AuthenticationFailed
        from rest_framework_simplejwt.serializers import TokenObtainSerializer

        from . import connexion
        from . import frein_connexion as frein

        appareil = attrs.pop('appareil', '') or ''
        jeton_etape = attrs.pop('jeton_etape', '') or ''
        _, compteur = connexion.avant_mot_de_passe(attrs.get('email', ''), jeton_etape, appareil,
                                                   request=self.context.get('request'))
        try:
            # La classe grand-mère : elle authentifie et s'arrête là. Les jetons sont fabriqués
            # par `ouvrir_session`, seul endroit qui en délivre.
            TokenObtainSerializer.validate(self, attrs)
        except AuthenticationFailed:
            connexion.echec_mot_de_passe(compteur)
        frein.reussite(compteur)
        return connexion.ouvrir_session(
            self.context.get('request'), self.user, appareil, fiche_avec_requete=False)

class RisqueMajeurTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = RisqueMajeurType
        fields = "__all__"


class RisqueCommunalSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    risque_nom = serializers.CharField(source='risque_type.nom', read_only=True, default=None)
    risque_generalites = serializers.CharField(source='risque_type.generalites', read_only=True, default=None)

    class Meta:
        model = RisqueCommunal
        fields = "__all__"
        read_only_fields = ['id', 'institution']


class TypeVulnerabiliteSerializer(serializers.ModelSerializer):
    class Meta:
        model = TypeVulnerabilite
        fields = "__all__"


class PersonneVulnerableSerializer(serializers.ModelSerializer):
    categorie_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TypeVulnerabilite.objects.all(), source='categories', required=False
    )
    categories_detail = TypeVulnerabiliteSerializer(source='categories', many=True, read_only=True)
    institution_declarante_nom = serializers.CharField(source='institution_declarante.nom', read_only=True, default=None)
    zone_nom = serializers.CharField(source='zone.nom', read_only=True, default=None)
    cree_par_nom = serializers.SerializerMethodField()

    class Meta:
        model = PersonneVulnerable
        fields = "__all__"
        read_only_fields = ['id', 'institution_declarante', 'cree_par', 'date_creation', 'date_maj']

    def get_cree_par_nom(self, obj):
        if not obj.cree_par:
            return None
        return nom_affichable(obj.cree_par, self.context.get("request")) or obj.cree_par.username


def _nom_lisible(user, request=None):
    """Prénom + nom, à défaut l'identifiant — un tableau de désignations qui n'afficherait que
    des UUID ne permettrait pas de relire la liste des habilités, qui est son seul but.

    `request` est nécessaire, pas décoratif : sans elle le nom n'est pas pseudonymisé en zone
    DEMO (voir core/permissions.py:nom_affichable)."""
    if user is None:
        return None
    return nom_affichable(user, request) or user.username


class HabilitationRegistreVulnerablesSerializer(serializers.ModelSerializer):
    """Désignation nominative au registre des personnes vulnérables (art. R. 121-7 du CASF).

    Tout ce qui constate l'acte est en lecture seule : le désignant, sa qualité, son
    attestation, la date d'octroi, et le retrait. Ils sont posés par la vue à partir de
    l'appelant authentifié et des champs d'attestation qu'il coche — les accepter en entrée
    permettrait de fabriquer une désignation au nom de quelqu'un d'autre, c'est-à-dire de faire
    signer au maire une attestation qu'il n'a pas prise.

    Le retrait passe par l'action dédiée et non par un PATCH sur `actif` : il doit porter un
    motif et laisser une trace, ce qu'une mise à jour libre du drapeau contournerait."""

    utilisateur_nom = serializers.SerializerMethodField()
    utilisateur_email = serializers.CharField(
        source="utilisateur.email", read_only=True, default=None)
    institution_nom = serializers.CharField(
        source="institution.nom", read_only=True, default=None)
    accordee_par_nom = serializers.SerializerMethodField()
    qualite_accordant_libelle = serializers.CharField(
        source="get_qualite_accordant_display", read_only=True)
    retiree_par_nom = serializers.SerializerMethodField()
    valide = serializers.BooleanField(read_only=True)
    engagement_signe = serializers.SerializerMethodField()

    class Meta:
        model = HabilitationRegistreVulnerables
        fields = "__all__"
        # `institution` est en lecture seule : elle est toujours celle du designant. L'accepter
        # en entree permettrait de designer quelqu'un sur le registre d'une AUTRE commune.
        read_only_fields = (
            "id", "institution", "accordee_par", "qualite_accordant", "attestation_accordant",
            "date_octroi", "actif", "retiree_par", "date_retrait", "motif_retrait",
            "environment",
        )

    def get_utilisateur_nom(self, obj):
        return _nom_lisible(obj.utilisateur, self.context.get("request"))

    def get_accordee_par_nom(self, obj):
        return _nom_lisible(obj.accordee_par, self.context.get("request"))

    def get_retiree_par_nom(self, obj):
        return _nom_lisible(obj.retiree_par, self.context.get("request"))

    def to_representation(self, instance):
        """Adresses masquées en zone DEMO. Une désignation au registre des personnes vulnérables
        nomme deux personnes réelles (le désigné et le désignant) : leurs adresses n'ont rien à
        faire dans une démonstration."""
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            if not est_son_propre_compte(request, instance.utilisateur):
                data['utilisateur_email'] = mask_email(data.get('utilisateur_email'))
        return data

    def get_engagement_signe(self, obj):
        """Le désigné a-t-il signé son engagement au secret ? Affiché dans la liste pour que le
        maire voie d'un coup d'œil quelles désignations ne sont pas encore effectives — une
        habilitation non contresignée n'ouvre aucune fiche."""
        from .vulnerabilites import engagement_secret_signe

        return engagement_secret_signe(obj.utilisateur)


class ConfigurationAlerteSismiqueSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)

    class Meta:
        model = ConfigurationAlerteSismique
        fields = "__all__"
        read_only_fields = ['id', 'institution']


class ConfigurationAlerteVigilanceSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)

    class Meta:
        model = ConfigurationAlerteVigilance
        fields = "__all__"
        read_only_fields = ['id', 'institution']


class ConfigurationAlerteFeuSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)

    class Meta:
        model = ConfigurationAlerteFeu
        fields = "__all__"
        read_only_fields = ['id', 'institution']


class VigilanceMeteoSerializer(serializers.ModelSerializer):
    """Vigilance d'un département telle que les écrans la lisent. Le bulletin n'est servi qu'à
    la demande (`avec_bulletin` dans le contexte) : la liste nationale n'en a pas l'usage."""
    nom = serializers.SerializerMethodField()

    class Meta:
        model = VigilanceMeteo
        fields = ['departement_code', 'nom', 'couleur_j', 'couleur_j1', 'detail', 'bulletin',
                  'publie_le', 'releve_le']

    def get_nom(self, obj):
        from .meteo_france import FRANCE, nom_departement
        return "France" if obj.departement_code == FRANCE else nom_departement(obj.departement_code)

    def to_representation(self, instance):
        donnees = super().to_representation(instance)
        if not self.context.get('avec_bulletin'):
            donnees.pop('bulletin', None)
        return donnees


class InterlocuteurAlertePCSSerializer(serializers.ModelSerializer):
    """institutions en lecture seule : rattacher/détacher par les actions dédiées."""
    utilisateur_nom = serializers.SerializerMethodField()
    institutions_noms = serializers.SerializerMethodField()

    class Meta:
        model = InterlocuteurAlertePCS
        fields = "__all__"
        read_only_fields = ['id', 'institutions', 'departement_code']

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return None
        return nom_affichable(obj.utilisateur, self.context.get("request"))

    def get_institutions_noms(self, obj):
        return [i.nom for i in obj.institutions.all()]


class NotificationAlertePCSSerializer(serializers.ModelSerializer):
    """Lecture seule ; écritures par envoyer_lot/confirmer ou l'accusé de réception public."""
    confirme_par_nom = serializers.SerializerMethodField()
    #: Combien de fois on lui a écrit ; le dernier envoi est `date_envoi_auto`.
    nombre_envois = serializers.SerializerMethodField()
    peut_relancer = serializers.SerializerMethodField()

    class Meta:
        model = NotificationAlertePCS
        # Le jeton vaut réponse à la place du partenaire : il ne part que dans son message.
        exclude = ["token_confirmation", "token_confirmation_empreinte"]
        read_only_fields = [f.name for f in NotificationAlertePCS._meta.fields if not f.name.startswith("token_")]

    def get_nombre_envois(self, obj):
        from .alertes_pcs import dates_des_envois
        return len(dates_des_envois(obj))

    def get_peut_relancer(self, obj):
        from .alertes_pcs import peut_etre_relancee
        return peut_etre_relancee(obj)

    def get_confirme_par_nom(self, obj):
        if not obj.confirme_par:
            return None
        return nom_affichable(obj.confirme_par, self.context.get("request"))


class SecteurRechercheSerializer(serializers.ModelSerializer):
    polygone_geojson = serializers.SerializerMethodField()
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)

    class Meta:
        model = SecteurRecherche
        fields = "__all__"
        read_only_fields = ['id']

    def get_polygone_geojson(self, obj):
        return json.loads(obj.polygone.geojson) if obj.polygone else None


class ZoneSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    zone_precise_geojson = serializers.SerializerMethodField()

    class Meta:
        model = Zone
        fields = "__all__"
        # institution n'est jamais réaffectable via un PATCH générique — voir
        # ZoneViewSet.perform_create (résolue côté serveur), même politique que PlanSerializer.
        read_only_fields = ['id', 'institution']

    def get_zone_precise_geojson(self, obj):
        return json.loads(obj.zone_precise.geojson) if obj.zone_precise else None


class TeamSerializer(serializers.ModelSerializer):
    member_ids       = serializers.PrimaryKeyRelatedField(
        many=True, queryset=User.objects.all(), source='members', required=False
    )
    assigned_crisis_ids  = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Crisis.objects.all(), source='assigned_crises', required=False
    )
    assigned_offer_ids   = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Offer.objects.all(), source='assigned_offers', required=False
    )
    assigned_request_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Request.objects.all(), source='assigned_requests', required=False
    )
    assigned_information_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Information.objects.all(), source='assigned_informations', required=False
    )
    competence_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Competence.objects.all(), source='competences', required=False
    )
    theme_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Besoin.objects.all(), source='themes', required=False
    )
    themes_libelles = serializers.SerializerMethodField()
    zone_precise_geojson = serializers.SerializerMethodField()
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    institution_delegataire_nom = serializers.CharField(
        source='institution_delegataire.nom', read_only=True, default=None
    )
    members_info = serializers.SerializerMethodField()
    leader_nom = serializers.SerializerMethodField()
    regulateur_nom = serializers.SerializerMethodField()
    vehicules_count = serializers.SerializerMethodField()
    mission_active_titre = serializers.CharField(source='mission_active.titre', read_only=True, default=None)
    mission_active_crise_id = serializers.CharField(source='mission_active.crise_id', read_only=True, default=None)
    mission_active_crise_nom = serializers.CharField(source='mission_active.crise.name', read_only=True, default=None)
    # Permet d'afficher/déclencher le bouton "Démarrer" (EN_PREPARATION -> EN_COURS)
    # directement depuis la fiche équipe, sans devoir passer par la page Missions séparée.
    mission_active_statut = serializers.CharField(source='mission_active.statut', read_only=True, default=None)
    #: Une équipe peut mener plusieurs missions de front (01/01/2027) ; `mission_active` est la principale.
    missions_ouvertes = serializers.SerializerMethodField()

    def get_missions_ouvertes(self, obj):
        ouvertes = [m for m in obj.missions.all() if m.statut != Mission.Statut.TERMINEE]
        ouvertes.sort(key=lambda m: (m.pk != obj.mission_active_id, m.date_creation))
        return [{"id": str(m.pk), "titre": m.titre, "statut": m.statut, "statut_libelle": m.get_statut_display(),
                 "crise": str(m.crise_id) if m.crise_id else None, "crise_nom": m.crise.name if m.crise_id else None,
                 "principale": m.pk == obj.mission_active_id} for m in ouvertes]

    equipe_parente_nom = serializers.CharField(source='equipe_parente.name', read_only=True, default=None)
    sous_equipes_info = serializers.SerializerMethodField()
    commune_centre = serializers.SerializerMethodField()
    # Canal MeshCore privé de l'équipe (voir TeamViewSet.provisionner_canal_meshcore) — permet
    # à la fiche équipe d'afficher son statut sans appel API séparé.
    canal_meshcore_id = serializers.CharField(source='canal_meshcore.id', read_only=True, default=None)
    canal_meshcore_nom = serializers.CharField(source='canal_meshcore.nom', read_only=True, default=None)
    canal_meshcore_provisionne = serializers.SerializerMethodField()
    # Pas d'état « provisionné » pour Meshtastic : chaque destinataire configure le canal sur son
    # appareil.
    canal_meshtastic_id = serializers.CharField(source='canal_meshtastic.id', read_only=True, default=None)
    canal_meshtastic_nom = serializers.CharField(source='canal_meshtastic.nom', read_only=True, default=None)
    # Canal d'équipe (25/11/2026) : par défaut ou personnalisé, origine de la clé, empreinte ;
    # jamais la clé (core/radio_equipe.py).
    canaux_radio = serializers.SerializerMethodField()
    # Canal de la crise ouverte de l'équipe (23/11/2026) : l'application y écrit « @INDICATIF »
    # et le compare à sa radio. None hors crise, ou tant que le canal n'est pas créé.
    canal_crise = serializers.SerializerMethodField()
    # Salon Matrix de l'équipe entière (voir TeamViewSet.provisionner_salons_matrix) — même
    # principe que canal_meshcore_id ci-dessus, indépendant.
    #
    # Reste au SINGULIER et désigne le salon INTERVENANTS, délibérément : c'est le salon de
    # l'équipe, celui que le bouton « messagerie » ouvre, et c'était le seul avant le
    # 11/11/2026. Les deux salons sont servis séparément par `salons_matrix` ci-dessous, pour
    # la page de l'équipe.
    salon_matrix_id = serializers.SerializerMethodField()
    salon_matrix_room_id = serializers.SerializerMethodField()
    salons_matrix = serializers.SerializerMethodField()
    # Encadrement en LECTURE SEULE ici : il se modifie par l'action dédiée
    # `TeamViewSet.definir_encadrement`, qui vérifie l'appartenance à l'équipe et journalise.
    # Le laisser inscriptible par PATCH ouvrirait un second chemin, sans ces deux garanties.
    membres_encadrement = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    # Échelon et territoire (arborescence de coordination), plus l'encadrement de l'équipe.
    echelon_libelle = serializers.CharField(source='get_echelon_display', read_only=True, default=None)
    equipe_parente_nom = serializers.CharField(source='equipe_parente.name', read_only=True, default=None)

    def _salon(self, obj, type_salon):
        """Un salon par type, pris dans ce qui a déjà été préchargé.

        Volontairement une boucle Python sur `obj.salons_matrix.all()` et non un `.filter()` :
        la vue précharge cette relation (`prefetch_related`), et un filtre en base la
        contournerait — une requête par équipe et par type, soit le N+1 déjà payé une fois sur
        ce même champ (voir TeamViewSet.get_queryset)."""
        for salon in obj.salons_matrix.all():
            # Le salon de tous les jours : une équipe peut en avoir d'autres, un par crise
            # (core/salons_de_crise.py), qui ne sont pas « le salon de l'équipe ».
            if salon.type == type_salon and salon.crise_id is None:
                return salon
        return None

    def get_salon_matrix_id(self, obj):
        salon = self._salon(obj, TypeSalonEquipe.INTERVENANTS)
        return str(salon.id) if salon else None

    def get_salon_matrix_room_id(self, obj):
        salon = self._salon(obj, TypeSalonEquipe.INTERVENANTS)
        return salon.room_id if salon else None

    def get_salons_matrix(self, obj):
        """Les deux salons, pour la page de l'équipe. `room_id` vide = provisionné côté Django
        mais pas encore créé côté Synapse (le pont y passe toutes les 30 s)."""
        return [
            {"id": str(salon.id), "type": salon.type, "crise": str(salon.crise_id) if salon.crise_id else None,
             # Un salon de crise porte le nom de sa crise : sans cela la page de l'équipe
             # afficherait deux « Intervenants » indiscernables.
             "type_libelle": salon.get_type_display() + (f" — {salon.crise.name}" if salon.crise_id else ""),
             "room_id": salon.room_id}
            for salon in sorted(obj.salons_matrix.all(), key=lambda s: (s.crise_id is not None, s.type))
        ]

    # L'appelant peut-il gérer cette équipe (ressources, mission, dossiers) ? La liste des
    # équipes couvre toute sa zone, mais seules celles de son institution (ou déléguées à
    # elle) acceptent ses affectations -- ex. « Affecter à une équipe existante » sur la page
    # Signalements n'en propose pas d'autres.
    peut_gerer = serializers.SerializerMethodField()

    def get_peut_gerer(self, obj):
        # Même règle que _appartient_a_equipe (core/views.py), avec les institutions de
        # l'appelant lues une seule fois pour toute la liste (contexte partagé).
        request = self.context.get('request')
        if request is None or not request.user.is_authenticated:
            return False
        if 'mes_institutions_equipe' not in self.context:
            if effective_role_or_none(request) == UserRole.ADMINISTRATOR:
                self.context['mes_institutions_equipe'] = None
            else:
                self.context['mes_institutions_equipe'] = set(ContactInstitution.objects.filter(
                    utilisateur=request.user, actif=True,
                ).values_list('institution_id', flat=True))
        mes_institutions = self.context['mes_institutions_equipe']
        if mes_institutions is None:
            return True
        if obj.institution_id in mes_institutions or (
            obj.institution_delegataire_id is not None and obj.institution_delegataire_id in mes_institutions
        ):
            return True
        # L'équipe d'une association acceptée chez lui (15/12/2026) : il en dispose comme des
        # siennes pour le travail opérationnel (core/mobilisations.equipes_regulees).
        from .mobilisations import equipes_regulees
        return obj.pk in equipes_regulees(request)

    # Peut-il en modifier la STRUCTURE (composition, encadrement, mission, place dans l'arbre) ?
    # Plus étroit que `peut_gerer` dans une association : seuls le bureau et les cadres de
    # l'équipe ou d'une équipe au-dessus d'elle (core/gestion_equipes.py). L'écran s'en sert
    # pour griser ce qu'on ne peut pas faire, au lieu de laisser cliquer puis refuser.
    peut_administrer = serializers.SerializerMethodField()

    def get_peut_administrer(self, obj):
        from .gestion_equipes import peut_gerer_equipe
        request = self.context.get('request')
        if request is None or not request.user.is_authenticated:
            return False
        return peut_gerer_equipe(request, obj)

    def get_canal_meshcore_provisionne(self, obj):
        canal = getattr(obj, 'canal_meshcore', None)
        return canal is not None and canal.provisions.exists()

    def get_commune_centre(self, obj):
        # Centre de la minimap : commune de l'institution.
        code = obj.institution.commune_code if obj.institution_id else None
        return commune_center_from_code(code) if code else None

    def get_canaux_radio(self, obj):
        from .radio_equipe import etat
        return etat(obj)

    def get_canal_crise(self, obj):
        if not self.context.get("avec_canal_crise"):
            return None
        from .canaux_locaux import canaux_de_crise
        from .routage_canaux import attribuer_indicatif
        from .salons_de_crise import crise_du_contexte
        crise = crise_du_contexte(obj)
        if crise is None:
            return None
        meshtastic, meshcore = canaux_de_crise(crise, obj.environment)
        return {"crise": str(crise.id), "meshtastic": meshtastic.nom, "meshcore": meshcore.nom,
                "indicatif": attribuer_indicatif(obj, crise)}

    phonie = serializers.SerializerMethodField()

    def get_phonie(self, obj):
        """Plan de canaux phonie (13/12/2026, core/phonie.py) : réglage des talkies et de la CB."""
        from .phonie import avertissements_reglage, reglage
        r = reglage(obj)
        r["avertissements"] = avertissements_reglage(obj)
        return r

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from .phonie import CHAMPS, valider
        saisie = {c: attrs[c] for c in CHAMPS if c in attrs}
        if saisie:
            try:
                attrs.update(valider(saisie))
            except ValueError as e:
                raise serializers.ValidationError({"phonie": [str(e.args[0])]})
        return attrs

    def validate_indicatif(self, valeur):
        """Indicatif radio (23/11/2026) : 2 à 6 lettres ou chiffres, en majuscules ; vide permis
        (il est alors proposé depuis le nom au premier message de crise)."""
        import re as _re
        valeur = (valeur or "").strip().upper().lstrip("@")
        if valeur and not _re.fullmatch(r"[A-Z0-9]{2,6}", valeur):
            raise serializers.ValidationError("2 à 6 lettres ou chiffres, sans espace ni accent.")
        from .routage_canaux import ADRESSES_CELLULE
        if valeur in ADRESSES_CELLULE:
            raise serializers.ValidationError(f"« {valeur} » est réservé à la cellule.")
        # Unique dans l'environnement (25/11/2026) : l'indicatif est permanent, plus seulement
        # le temps d'une crise.
        if valeur:
            from .models import Team as _Team
            from .permissions import get_active_environment as _env
            requete = self.context.get("request")
            environnement = self.instance.environment if self.instance is not None else (_env(requete) if requete else None)
            autre = _Team.objects.filter(environment=environnement, indicatif__iexact=valeur)
            if self.instance is not None:
                autre = autre.exclude(pk=self.instance.pk)
            autre = autre.first()
            if autre is not None:
                raise serializers.ValidationError(f"« {valeur} » est déjà l'indicatif de l'équipe « {autre.name} ».")
        return valeur

    class Meta:
        model  = Team
        fields = [
            'peut_administrer',
            'id', 'name', 'description', 'color', 'created_at', 'actif',
            'est_equipe_rcsc',
            'indicatif', 'transmissions',
            'phonie', 'phonie_pmr446_canal', 'phonie_pmr446_code', 'phonie_cb_canal', 'phonie_cb_modulation',
            'institution',
            'institution_nom',
            'commune_centre',
            'institution_delegataire',
            'institution_delegataire_nom',
            'equipe_parente',
            'equipe_parente_nom',
            'sous_equipes_info',
            'leader',
            'leader_nom',
            'regulateur',
            'regulateur_nom',
            'mission_active',
            'mission_active_titre',
            'mission_active_crise_id',
            'mission_active_crise_nom',
            'mission_active_statut',
            'missions_ouvertes',
            'member_ids',
            'members_info',
            'vehicules_count',
            'peut_gerer',
            'assigned_crisis_ids',
            'assigned_offer_ids',
            'assigned_request_ids',
            'assigned_information_ids',
            'competence_ids',
            'theme_ids',
            'themes_libelles',
            'departements',
            'communes',
            'zone_precise',
            'zone_precise_geojson',
            'canal_meshcore_id',
            'canal_meshcore_nom',
            'canal_meshcore_provisionne',
            'canal_meshtastic_id',
            'canal_meshtastic_nom', 'canal_crise', 'canaux_radio',
            'salon_matrix_id',
            'salon_matrix_room_id',
            'salons_matrix',
            'echelon',
            'echelon_libelle',
            'territoire_code',
            'territoire_libelle',
            'equipe_parente_nom',
            'membres_encadrement',
            'engagement_debut',
            'mobilisation',
        ]
        # Modifiables seulement par les actions dédiées (historique, anti-cycle, permissions,
        # demarrer-engagement / mettre-au-repos).
        read_only_fields = ['id', 'created_at', 'actif', 'institution_delegataire', 'equipe_parente', 'est_equipe_rcsc',
                            'engagement_debut', 'mobilisation']

    def get_zone_precise_geojson(self, obj):
        return json.loads(obj.zone_precise.geojson) if obj.zone_precise else None

    def get_sous_equipes_info(self, obj):
        return [{"id": str(s.id), "nom": s.name} for s in obj.sous_equipes.all()]

    def get_themes_libelles(self, obj):
        return [t.nom for t in obj.themes.all()]

    def _nom(self, user):
        if not user:
            return None
        return nom_affichable(user, self.context.get("request")) or user.username

    def get_members_info(self, obj):
        # Noms des coéquipiers seulement (un bénévole n'a pas accès à la liste des utilisateurs).
        return [{"id": str(m.id), "nom": self._nom(m)} for m in obj.members.all()]

    def get_vehicules_count(self, obj):
        # Filtré en Python pour profiter du prefetch assigned_offers (un .filter() relancerait une
        # requête).
        return sum(1 for o in obj.assigned_offers.all() if o.offer_type_id and o.offer_type.type == "Transport")

    def get_leader_nom(self, obj):
        return self._nom(obj.leader)

    def get_regulateur_nom(self, obj):
        return self._nom(obj.regulateur)


class DernierePositionUtilisateurSerializer(serializers.ModelSerializer):
    """Lecture seule : l'écriture passe exclusivement par MaPositionView (auto-déclaration par
    l'utilisateur concerné), jamais via ce serializer générique."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    utilisateur_nom = serializers.SerializerMethodField()
    team_ids = serializers.PrimaryKeyRelatedField(source='utilisateur.teams', many=True, read_only=True)
    team_noms = serializers.SerializerMethodField()
    au_pc = serializers.SerializerMethodField()

    class Meta:
        model = DernierePositionUtilisateur
        fields = [
            'id', 'utilisateur', 'utilisateur_nom', 'latitude', 'longitude',
            'horodatage', 'team_ids', 'team_noms', 'au_pc',
        ]
        read_only_fields = fields

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_utilisateur_nom(self, obj):
        return nom_affichable(obj.utilisateur, self.context.get("request")) or obj.utilisateur.username

    def get_team_noms(self, obj):
        # Préfixé par l'institution : la carte mêle des équipes de plusieurs institutions.
        # Les équipes de mission en cours d'abord (16/12/2026) : c'est là que la personne est
        # maintenant, pas dans son équipe permanente ; les équipes archivées ne comptent plus.
        equipes = obj.utilisateur.teams.filter(actif=True).values_list('name', 'institution__nom', 'mobilisation_id', 'nature_mission')
        en_mission = [e for e in equipes if e[2]]
        return [
            (f"{nom_institution} - {nom}" if nom_institution else nom) + (" (PC)" if nature == "PC" else "")
            for nom, nom_institution, _, nature in (en_mission or list(equipes))
        ]

    def get_au_pc(self, obj):
        """Au poste de commandement : dans une équipe de mission « PC » en cours."""
        return obj.utilisateur.teams.filter(actif=True, mobilisation__isnull=False, nature_mission="PC").exists()


class CompetenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Competence
        exclude = ["institution_origine", "crise_origine"]
        read_only_fields = ["a_valider"]


class AffectationCompetenceSerializer(serializers.ModelSerializer):

    crise_nom = serializers.CharField(
        source='crise.name',
        read_only=True
    )

    competence_nom = serializers.CharField(
        source='competence.nom',
        read_only=True
    )

    equipe_nom = serializers.CharField(
        source='equipe.name',
        read_only=True
    )

    class Meta:
        model = AffectationCompetence
        fields = "__all__"

class MissionSerializer(serializers.ModelSerializer):

    crise_nom = serializers.CharField(
        source='crise.name',
        read_only=True,
        default=None,
    )

    equipe_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Team.objects.all(), source='equipes', required=False
    )

    equipes_noms = serializers.SerializerMethodField()

    # Institution qui commande la mission. Posée à la création par le serveur (voir
    # MissionViewSet.perform_create) : le client peut la proposer, il ne l'impose pas.
    institution_nom = serializers.SerializerMethodField()
    # Dossiers génériques ouverts pour cette mission (missions d'intérêt général).
    dossiers_generiques = serializers.SerializerMethodField()
    # Salon Matrix de la mission : « 1 mission = 1 canal ». None tant qu'il n'existe pas.
    salon_matrix = serializers.SerializerMethodField()
    # Circuit points d'eau (24/11/2026) : la mission « Pompe au point d'eau X » porte son point.
    point_eau = serializers.SerializerMethodField()
    modifiable = serializers.SerializerMethodField()

    class Meta:
        model = Mission
        fields = [
            'id', 'titre', 'description', 'crise', 'crise_nom',
            'equipe_ids', 'equipes_noms', 'statut',
            'date_creation', 'date_cloture',
            'institution', 'institution_nom', 'interet_general',
            'dossiers_generiques', 'salon_matrix', 'point_eau', 'modifiable',
        ]
        read_only_fields = ['id', 'date_creation']

    def get_modifiable(self, obj):
        """L'appelant peut-il changer cette mission ? (22/12/2026 : l'écran proposait un bouton de
        statut sur toute mission listée, et le serveur le refusait après coup.)"""
        from . import role_crise
        request = self.context.get("request")
        if request is None or not getattr(request.user, "is_authenticated", False):
            return False
        return role_crise.peut_modifier_mission(request, obj)

    def get_equipes_noms(self, obj):
        return [e.name for e in obj.equipes.all()]

    def get_point_eau(self, obj):
        activation = next(iter(obj.activations_point_eau.all()), None)
        if activation is None:
            return None
        return {"id": str(activation.id), "nom": activation.nom, "statut": activation.statut,
                "statut_libelle": activation.get_statut_display(),
                "latitude": activation.location.y, "longitude": activation.location.x,
                "debit": activation.debit, "volume": activation.volume}

    def get_institution_nom(self, obj):
        institution = obj.institution
        return (institution.nom_affichage or institution.nom) if institution is not None else None

    def get_dossiers_generiques(self, obj):
        return [
            {"id": str(d.id), "numero": d.numero, "titre": d.titre, "statut": d.statut,
             "date_creation": d.date_creation}
            for d in obj.dossiers.all() if d.generique
        ]

    def get_salon_matrix(self, obj):
        salon = getattr(obj, "salon_matrix", None)
        if salon is None:
            return None
        return {"id": str(salon.id), "room_id": salon.room_id, "pret": bool(salon.room_id)}


def _regulateurs_pour_dossier(dossier, equipe=None):
    from .role_crise import regulateurs_de

    return regulateurs_de(dossier, equipe)


class DossierSerializer(serializers.ModelSerializer):

    crise_nom = serializers.CharField(
        source='crise.name',
        read_only=True
    )

    # Dossier générique : « à la demande de » l'institution, puisqu'il n'a pas de demandeur.
    institution_demandeuse_nom = serializers.SerializerMethodField()

    def get_institution_demandeuse_nom(self, obj):
        institution = obj.institution_demandeuse
        return (institution.nom_affichage or institution.nom) if institution is not None else None

    competence_nom = serializers.CharField(
        source='competence.nom',
        read_only=True
    )

    # Classement « quoi + pour qui » de la demande (27/11/2026) : lu et requalifié au pilotage.
    demande_type = serializers.UUIDField(source='demande.request_type_id', read_only=True, default=None)
    demande_type_nom = serializers.CharField(source='demande.request_type.type', read_only=True, default=None)
    demande_beneficiaire = serializers.CharField(source='demande.beneficiaire', read_only=True, default=None)
    demande_categorie_animaux = serializers.CharField(source='demande.categorie_animaux', read_only=True, default=None)

    # Nature du Besoin capturé à la création (COMPETENCE/MATERIEL/MIXTE) -- classe le dossier
    # ressource/matériel sur la page Cellule de crise, voir Dossier.besoin.
    besoin_nature = serializers.CharField(
        source='besoin.nature',
        read_only=True,
        default=None,
    )

    equipe_nom = serializers.CharField(
        source='equipe.name',
        read_only=True
    )

    priorite_libelle = serializers.CharField(
        source='get_priorite_display',
        read_only=True
    )

    mission_titre = serializers.CharField(
        source='mission.titre',
        read_only=True,
        default=None
    )

    information_titre = serializers.CharField(
        source='information.title',
        read_only=True,
        default=None
    )

    has_updates = serializers.SerializerMethodField()

    unread_count = serializers.SerializerMethodField()

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    has_photo = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    contact_nom = serializers.SerializerMethodField()
    contact_telephone = serializers.SerializerMethodField()
    contact_email = serializers.SerializerMethodField()
    description_origine = serializers.SerializerMethodField()
    #: Dans la fiche ouverte seulement : None en liste ou pour qui n'intervient pas.
    consignes_acces = serializers.SerializerMethodField()
    regulateurs = serializers.SerializerMethodField()
    #: L'appelant mène l'équipe affectée : l'écran lui propose « Terminé sur le terrain ».
    je_dirige = serializers.SerializerMethodField()
    #: Le poste de la cellule à qui revient le dossier (core/cellule_coordination.py), et qui l'y
    #: a transmis s'il vient d'un autre poste (29/11/2026).
    poste = serializers.SerializerMethodField()
    poste_transmis_par_nom = serializers.SerializerMethodField()

    #: En liste : dit seulement qu'elles existent, à qui pourrait les lire en ouvrant la fiche.
    a_consignes_acces = serializers.SerializerMethodField()

    def get_a_consignes_acces(self, obj):
        from .consignes_acces import lisibles
        return bool(obj.demande_id and obj.demande.consignes_acces) and lisibles(self.context.get("request"), obj)

    def get_consignes_acces(self, obj):
        from .consignes_acces import lisibles
        if getattr(self.context.get("view"), "action", None) != "retrieve" or not lisibles(self.context.get("request"), obj):
            return None
        return obj.demande.consignes_acces or None

    def get_poste(self, obj):
        from .cellule_coordination import poste_du_dossier
        nature = obj.besoin.nature if obj.besoin_id and obj.besoin else None
        return poste_du_dossier(obj.poste_cellule, bool(obj.information_id), nature)

    #: Ce qui manque au dossier (core/besoins_moyens.py) ; « plus nécessaire » n'y figure plus.
    besoins_moyens = serializers.SerializerMethodField()

    def get_besoins_moyens(self, obj):
        from .besoins_moyens import resume
        return [resume(b) for b in obj.besoins_moyens.all() if b.statut != "ANNULE"]

    def get_je_dirige(self, obj):
        moi = getattr(getattr(self.context.get("request"), "user", None), "pk", None)
        return bool(moi and obj.equipe_id and moi in (obj.equipe.leader_id, obj.equipe.regulateur_id))

    def get_poste_transmis_par_nom(self, obj):
        if not obj.poste_transmis_par_id:
            return None
        u = obj.poste_transmis_par
        return (nom_affichable(u, self.context.get("request")) or u.username) if u else None

    class Meta:
        model = Dossier
        fields = "__all__"
        # important/date_signalement_important : jamais modifiables via un PATCH générique,
        # uniquement via DossierViewSet.marquer_important (qui notifie les régulateurs).
        extra_kwargs = {
            'important': {'read_only': True},
            'date_signalement_important': {'read_only': True},
            # Un dossier naît générique (MissionViewSet.ouvrir_dossier) ou ne l'est pas : ce
            # n'est pas une case qu'on coche après coup, ni l'institution demandeuse un champ
            # qu'on réattribue.
            'generique': {'read_only': True},
            'institution_demandeuse': {'read_only': True},
            # Le passage d'un poste à l'autre se fait par DossierViewSet.transmettre (tracé).
            'poste_cellule': {'read_only': True},
            'poste_transmis_par': {'read_only': True},
            'poste_transmis_le': {'read_only': True},
        }

    def validate(self, attrs):
        # Refuse un dossier rattaché à une mission d'une autre crise (mission sans crise tolérée).
        crise = attrs.get('crise', getattr(self.instance, 'crise', None))
        mission = attrs.get('mission', getattr(self.instance, 'mission', None))
        if crise and mission and mission.crise_id and mission.crise_id != crise.id:
            raise serializers.ValidationError({
                'mission': "Cette mission appartient à une autre crise que celle du dossier.",
            })
        return attrs

    def _origine(self, obj):
        return obj.demande or obj.information

    def get_description_origine(self, obj):
        # Description saisie sur la demande d'origine (Dossier.description est générée).
        if obj.demande:
            return obj.demande.description
        return None

    def get_latitude(self, obj):
        # Pas de contrôle ici : DossierViewSet.get_queryset limite déjà l'accès.
        origine = self._origine(obj)
        return origine.location.y if origine and origine.location else None

    def get_longitude(self, obj):
        origine = self._origine(obj)
        return origine.location.x if origine and origine.location else None

    def get_has_photo(self, obj):
        # Indique au frontend si preview peut être appelée.
        origine = self._origine(obj)
        return bool(origine and origine.photo)

    def get_commune(self, obj):
        origine = self._origine(obj)
        if not origine or not origine.location:
            return None
        # En liste : lecture du cache seule, jamais d'appel réseau (même règle que
        # RequestSerializer.get_commune).
        view = self.context.get('view')
        if view is not None and getattr(view, 'action', None) == 'list':
            code = obj.demande.commune_code if obj.demande else None
            return commune_from_code_cached(code) or commune_from_point_cached(origine.location)
        if obj.demande and obj.demande.commune_code:
            return commune_from_code(obj.demande.commune_code) or commune_from_point(origine.location)
        return commune_from_point(origine.location)

    def get_contact_nom(self, obj):
        # Même logique de visibilité que latitude/longitude ci-dessus : pas de gating
        # supplémentaire, l'accès au dossier lui-même suffit.
        if obj.demande:
            full_name = f"{obj.demande.first_name_request} {obj.demande.last_name_request}".strip()
            return full_name or None
        if obj.information:
            full_name = f"{obj.information.first_name_information} {obj.information.last_name_information}".strip()
            return full_name or None
        return None

    def get_contact_telephone(self, obj):
        if obj.demande:
            return obj.demande.phone_request
        if obj.information:
            return obj.information.phone_information
        return None

    def get_contact_email(self, obj):
        if obj.demande:
            return obj.demande.email_request
        if obj.information:
            return obj.information.email_information
        return None

    def get_regulateurs(self, obj):
        # Contact du régulateur pour les intervenants (accès déjà limité par get_queryset ; masqué
        # en DEMO). Mêmes régulateurs pour une même compétence (ou équipe) : calculés une fois par liste.
        memo = self.context.setdefault('_regulateurs_par_cle', {})
        cle = ('competence', obj.competence_id) if obj.competence_id else ('equipe', obj.equipe_id)
        if cle not in memo:
            memo[cle] = list(_regulateurs_pour_dossier(obj, obj.equipe))
        regulateurs = memo[cle]
        return [
            {
                'id': str(r.id),
                'nom': (nom_affichable(r, self.context.get("request")) or r.email),
                'email': r.email,
                'telephone': r.phone_number,
            }
            for r in regulateurs
        ]

    def get_has_updates(self, obj):
        # get_unread_count mémorisé : utilisé par has_updates et unread_count.
        return self.get_unread_count(obj) > 0

    def get_unread_count(self, obj):
        cached = getattr(obj, '_unread_count_cache', None)
        if cached is not None:
            return cached
        result = self._compute_unread_count(obj)
        obj._unread_count_cache = result
        return result

    def _compute_unread_count(self, obj):
        request = self.context.get(
            "request"
        )

        if (
            not request
            or
            not request.user.is_authenticated
        ):
            return 0

        participant = (
            obj.participants
            .filter(
                utilisateur=request.user
            )
            .first()
        )

        if (
            not participant
            or
            not participant.date_derniere_vue
        ):
            return 0

        commentaires = (
            obj.commentaires
            .filter(
                date_creation__gt=
                participant.date_derniere_vue
            )
            .count()
        )

        documents = (
            obj.documents
            .filter(
                date_upload__gt=
                participant.date_derniere_vue
            )
            .count()
        )

        return (
            commentaires
            +
            documents
        )

    def to_representation(self, instance):
        # En DEMO, contacts masqués pour tous, comme sur la demande d'origine.
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['contact_email'] = mask_email(data.get('contact_email'))
            data['contact_telephone'] = mask_phone(data.get('contact_telephone'))
            for regulateur in data.get('regulateurs') or []:
                regulateur['email'] = mask_email(regulateur.get('email'))
                regulateur['telephone'] = mask_phone(regulateur.get('telephone'))
        return data

def _gps_dms_to_decimal(dms_str, ref):
    """Convertit un GPS EXIF (deg, min, sec) en degrés décimaux ; None si illisible."""
    match = re.match(r'\(([\d.]+),\s*([\d.]+),\s*([\d.]+)\)', dms_str or '')
    if not match:
        return None
    degrees, minutes, seconds = (float(g) for g in match.groups())
    decimal = degrees + minutes / 60 + seconds / 3600
    return -decimal if ref in ('S', 'W') else decimal


class DocumentSerializer(serializers.ModelSerializer):

    auteur_nom = serializers.SerializerMethodField()
    nom_fichier = serializers.SerializerMethodField()
    metadata_privees = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    azimuth = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = "__all__"
        extra_kwargs = {
            'auteur': {'read_only': True},
            'fichier': {'write_only': True},
        }

    def get_auteur_nom(self, obj):

        if not obj.auteur:
            return "Inconnu"

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username

    def get_nom_fichier(self, obj):
        if not obj.fichier:
            return None
        return os.path.basename(obj.fichier.name)

    def _metadata_privees_visible(self, obj) -> bool:
        # EXIF (GPS) réservés à l'auteur et aux institutionnels, et aux participants pour une photo
        # de dossier (minimap de suivi).
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return False
        if user.id == obj.auteur_id or effective_role_or_none(request) in INSTITUTIONAL_TYPES:
            return True
        if not obj.dossier_id:
            return False
        dossier = obj.dossier
        if dossier.participants.filter(utilisateur=user).exists():
            return True
        # Les membres actuels de l'équipe chargée du dossier : ce sont eux qui se rendent sur
        # place, et la position d'une photo leur dit où (même périmètre que
        # `views._contribue_au_dossier`).
        equipe = dossier.equipe
        return bool(equipe and (
            user.id in (equipe.leader_id, equipe.regulateur_id)
            or equipe.members.filter(id=user.id).exists()
        ))

    def get_metadata_privees(self, obj):
        return obj.metadata_privees if self._metadata_privees_visible(obj) else {}

    def get_latitude(self, obj):
        if not self._metadata_privees_visible(obj):
            return None
        meta = obj.metadata_privees
        lat = meta.get('GPSLatitude')
        ref = meta.get('GPSLatitudeRef')
        return _gps_dms_to_decimal(lat, ref) if lat and ref else None

    def get_longitude(self, obj):
        if not self._metadata_privees_visible(obj):
            return None
        meta = obj.metadata_privees
        lon = meta.get('GPSLongitude')
        ref = meta.get('GPSLongitudeRef')
        return _gps_dms_to_decimal(lon, ref) if lon and ref else None

    def get_azimuth(self, obj):
        if not self._metadata_privees_visible(obj):
            return None
        direction = obj.metadata_privees.get('GPSImgDirection')
        if direction is None:
            return None
        try:
            return float(direction)
        except ValueError:
            return None

class DossierCommentaireSerializer(serializers.ModelSerializer):

    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = DossierCommentaire
        fields = "__all__"
        extra_kwargs = {'auteur': {'read_only': True}}

    def get_auteur_nom(self, obj):

        if not obj.auteur:
            return "Inconnu"

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username


class JournalCollectiviteSerializer(serializers.ModelSerializer):
    """Entrée du journal de bord, non modifiable après création."""

    auteur_nom = serializers.SerializerMethodField()
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    categorie_libelle = serializers.CharField(source="get_categorie_display", read_only=True)
    importance_libelle = serializers.CharField(source="get_importance_display", read_only=True)
    #: Colonnes « Statut » et « Échéance » du modèle de main courante (instruction Justice,
    #: annexe 4) : celles de l'action de la cellule que l'entrée rapporte, lues à jour.
    action_statut = serializers.SerializerMethodField()
    action_echeance = serializers.SerializerMethodField()
    #: Message d'un canal radio ouvert à tous, recopié par une tablette hors connexion : rangé à part.
    radio_publique = serializers.SerializerMethodField()

    class Meta:
        model = JournalCollectivite
        fields = ['id', 'institution', 'crise', 'crise_nom', 'auteur', 'auteur_nom', 'contenu', 'date_creation',
                  'numero', 'categorie', 'categorie_libelle', 'importance', 'importance_libelle', 'origine',
                  'lien_type', 'lien_id', 'automatique', 'action_statut', 'action_echeance',
                  'date_evenement', 'cle_client', 'radio_publique']
        read_only_fields = ['id', 'institution', 'auteur', 'date_creation', 'numero', 'lien_type', 'lien_id',
                            'automatique']
        extra_kwargs = {'cle_client': {'write_only': True, 'required': False, 'allow_null': True,
                                       'validators': []}}

    def get_radio_publique(self, obj) -> bool:
        from . import main_courante_cellule as mc
        canaux = self.context.setdefault("_canaux_operationnels", mc.CanauxOperationnels())
        return mc.est_radio_publique(obj, canaux)

    def validate_date_evenement(self, valeur):
        # Une entrée saisie hors connexion est datée par l'appareil : jamais dans le futur (une
        # horloge d'appareil peut dériver de quelques minutes, pas plus).
        from django.utils import timezone
        if valeur and valeur > timezone.now() + timedelta(minutes=10):
            raise serializers.ValidationError("L'heure de l'entrée est dans le futur.")
        return valeur

    def _action(self, obj):
        if obj.lien_type != "ActionCellule" or not obj.lien_id:
            return None
        cache = self.context.setdefault("_actions_journal", {})
        if obj.lien_id not in cache:
            from .models import ActionCellule
            cache[obj.lien_id] = ActionCellule.objects.filter(pk=obj.lien_id).only("statut", "echeance").first()
        return cache[obj.lien_id]

    def get_action_statut(self, obj):
        action = self._action(obj)
        return action.get_statut_display() if action else None

    def get_action_echeance(self, obj):
        action = self._action(obj)
        return action.echeance.isoformat() if action and action.echeance else None

    def get_auteur_nom(self, obj):
        if not obj.auteur:
            return "Inconnu"
        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username


def commentaire_de_main_courante(trace) -> str:
    """Le commentaire d'une ligne de main courante, tel qu'il doit être lu.

    Pour une écriture au journal de bord, c'est l'entrée ENTIÈRE, relue dans le journal lui-même
    (chiffré). La trace n'en garde aucune copie : elle recopiait jusqu'au 16/11/2026 les 200
    premiers caractères dans `AuditLog.commentaire`, qui n'est pas chiffré -- une copie à la
    fois tronquée et en clair. La trace dit qu'on a écrit, le journal dit quoi."""
    commentaire = trace.commentaire or ""
    if trace.objet_type != "JournalCollectivite" or not trace.objet_id:
        return commentaire
    contenu = JournalCollectivite.objects.filter(pk=trace.objet_id).values_list("contenu", flat=True).first()
    return f"{commentaire} : {contenu}" if contenu else commentaire


class AuditLogSerializer(serializers.ModelSerializer):
    """Lecture seule — voir AuditLogViewSet, toujours interrogé avec ?objet_type=&objet_id=,
    jamais en liste globale."""

    commentaire = serializers.SerializerMethodField()

    def get_commentaire(self, obj):
        return commentaire_de_main_courante(obj)

    utilisateur_nom = serializers.SerializerMethodField()
    action_libelle = serializers.CharField(source='action.libelle', read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = ['id', 'date_action', 'utilisateur_nom', 'action_libelle', 'objet_type', 'objet_id', 'commentaire']

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return "Système"
        return nom_affichable(obj.utilisateur, self.context.get("request")) or obj.utilisateur.username


class AuditLogAdminSerializer(serializers.ModelSerializer):
    """Main courante complète (IP, user-agent, institution, succès) pour la consultation globale
    par un administrateur."""

    utilisateur_email = serializers.CharField(source='utilisateur.email', read_only=True, default=None)
    utilisateur_nom = serializers.SerializerMethodField()
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    action_code = serializers.CharField(source='action.code', read_only=True, default=None)
    action_libelle = serializers.CharField(source='action.libelle', read_only=True, default=None)
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    objet_type_libelle = serializers.SerializerMethodField()
    objet_libelle = serializers.SerializerMethodField()
    nb_objets = serializers.SerializerMethodField()
    commentaire = serializers.SerializerMethodField()
    # EncryptedJSONField herite de TextField : sans cette declaration DRF en fait une chaine
    # (« {'compagnon': ...} ») que l'ecran decoupait caractere par caractere (04/12/2026).
    recherche = serializers.JSONField(read_only=True)

    def get_commentaire(self, obj):
        return commentaire_de_main_courante(obj)

    class Meta:
        model = AuditLog
        fields = [
            'id', 'date_action', 'utilisateur_id', 'utilisateur_email', 'utilisateur_nom',
            'institution_id', 'institution_nom', 'adresse_ip', 'user_agent', 'action_code',
            'action_libelle', 'objet_type', 'objet_type_libelle', 'objet_id', 'objet_libelle',
            'nb_objets', 'exposition', 'perimetre', 'crise_id', 'crise_nom', 'compte_systeme',
            'recherche', 'commentaire', 'succes', 'environment',
        ]

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return "Système / anonyme"
        return nom_affichable(obj.utilisateur, self.context.get("request")) or obj.utilisateur.username

    def to_representation(self, instance):
        """L'email de l'auteur de l'action est masqué en zone DEMO. Les lignes de main courante
        sont cloisonnées par environnement, mais leur AUTEUR est un compte réel (`User` est
        partagé entre les deux zones) : sans ce masquage, la main courante de démonstration
        affichait l'adresse réelle de chaque personne qui y agit."""
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            if not est_son_propre_compte(request, instance.utilisateur):
                data['utilisateur_email'] = mask_email(data.get('utilisateur_email'))
        return data

    def get_objet_type_libelle(self, obj):
        from .main_courante import TYPES_FICHES
        return TYPES_FICHES[obj.objet_type][0] if obj.objet_type in TYPES_FICHES else None

    def get_objet_libelle(self, obj):
        # Résolus par lot dans AuditLogViewSet.list (contexte `libelles`), jamais recopiés dans
        # le journal (voir main_courante.libelles).
        if not obj.objet_id:
            return None
        return self.context.get('libelles', {}).get((obj.objet_type, str(obj.objet_id)))

    def get_nb_objets(self, obj):
        # Liste ou export : nombre de fiches exposées, calculé en base par AuditLogViewSet.list
        # (contexte `nb_objets`) -- objets_ids n'est pas chargé, une liste peut en compter des
        # milliers ; le détail s'interroge par le critère « Objet ».
        return self.context.get('nb_objets', {}).get(obj.pk) or 0


class DossierHistoriqueSerializer(serializers.ModelSerializer):

    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = DossierHistorique
        fields = "__all__"

    def get_auteur_nom(self, obj):

        if not obj.auteur:
            return "Système"

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username

class NotificationSerializer(serializers.ModelSerializer):

    dossier_numero = serializers.CharField(source="dossier.numero", read_only=True, default=None)

    class Meta:
        model = Notification
        fields = "__all__"
        # Seul `lu` est modifiable par le destinataire : une notification raconte un fait,
        # elle ne se réécrit pas.
        read_only_fields = ["utilisateur", "dossier", "crise", "titre", "message",
                            "details", "lien", "lien_libelle", "date_creation"]

class DemandeMobilisationSerializer(serializers.ModelSerializer):
    """Cible résolue en cible_type/cible_nom/cible_contact pour le frontend."""

    crise_nom = serializers.CharField(source="crise.name", read_only=True)
    institution_emettrice_nom = serializers.CharField(source="institution_emettrice.nom", read_only=True)
    emetteur_nom = serializers.SerializerMethodField()
    point_operationnel_nom = serializers.CharField(source="point_operationnel.nom", read_only=True, default=None)
    type_demande_libelle = serializers.CharField(source="get_type_demande_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)

    cible_type = serializers.SerializerMethodField()
    cible_nom = serializers.SerializerMethodField()
    cible_contact = serializers.SerializerMethodField()

    class Meta:
        model = DemandeMobilisation
        fields = "__all__"
        read_only_fields = [
            "emetteur", "statut", "date_creation", "date_revocation", "jeton_verification",
        ]

    def get_emetteur_nom(self, obj):
        if not obj.emetteur_id:
            return None
        return nom_affichable(obj.emetteur, self.context.get("request")) or obj.emetteur.email

    def get_cible_type(self, obj):
        if obj.cible_utilisateur_id:
            return "utilisateur"
        if obj.cible_institution_id:
            return "institution"
        if obj.cible_offre_id:
            return "offre"
        return None

    def get_cible_nom(self, obj):
        if obj.cible_utilisateur_id:
            u = obj.cible_utilisateur
            return nom_affichable(u, self.context.get("request")) or u.email
        if obj.cible_institution_id:
            return obj.cible_institution.nom
        if obj.cible_offre_id:
            o = obj.cible_offre
            return f"{o.first_name_offer} {o.last_name_offer}".strip() or o.email_offer
        return None

    def get_cible_contact(self, obj):
        if obj.cible_utilisateur_id:
            return obj.cible_utilisateur.email
        if obj.cible_institution_id:
            return obj.cible_institution.email
        if obj.cible_offre_id:
            return obj.cible_offre.email_offer
        return None

    def validate(self, attrs):
        def valeur(champ):
            if champ in attrs:
                return attrs[champ]
            return getattr(self.instance, champ, None) if self.instance else None

        cibles = [valeur("cible_utilisateur"), valeur("cible_institution"), valeur("cible_offre")]
        if len([c for c in cibles if c is not None]) != 1:
            raise serializers.ValidationError({
                "cible": "Exactement une cible doit être renseignée : un utilisateur, une "
                         "institution déjà inscrite, ou une offre d'aide déposée sans compte.",
            })
        return attrs


class RecherchePersonneSerializer(
    SaisieStandardMixin, serializers.ModelSerializer
):

    crise_nom = serializers.CharField(
       source="crise.name",
       read_only=True
    )


    dernier_commentaire = serializers.SerializerMethodField()

    nb_photos_dernier_commentaire = (
        serializers.SerializerMethodField()
    )

    date_dernier_commentaire = (
        serializers.SerializerMethodField()
    )

    etat_utilisateur = (
        serializers.SerializerMethodField()
    )

    has_photo = serializers.SerializerMethodField()

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def _dernier_commentaire(self, obj):
        # Dernier commentaire mémorisé (utilisé par quatre champs).
        cached = getattr(obj, '_dernier_commentaire_cache', 'unset')
        if cached != 'unset':
            return cached
        commentaire = obj.commentaires.order_by("-date_creation").first()
        obj._dernier_commentaire_cache = commentaire
        return commentaire

    def get_dernier_commentaire(
        self,
        obj
    ):

        commentaire = self._dernier_commentaire(obj)

        if not commentaire:
            return ""

        return commentaire.commentaire

    def get_date_dernier_commentaire(
        self,
        obj
    ):

        commentaire = self._dernier_commentaire(obj)

        if not commentaire:
            return None

        return commentaire.date_creation


    def get_nb_photos_dernier_commentaire(
        self,
        obj
    ):

        commentaire = self._dernier_commentaire(obj)

        if not commentaire:
            return 0

        return commentaire.photos.count()




    def get_etat_utilisateur(
            self,
            obj
        ):

            request = self.context.get(
                "request"
            )

            if (
                not request
                or not request.user.is_authenticated
            ):
                return "NOUVEAU"

            lecture = (
                RecherchePersonneLecture.objects
                .filter(
                    recherche=obj,
                    utilisateur=request.user
                )
                .first()
            )

            if not lecture:
                return "NOUVEAU"

            derniere_activite = obj.date_creation

            commentaire = self._dernier_commentaire(obj)

            if commentaire:
                derniere_activite = max(
                    derniere_activite,
                    commentaire.date_creation
                )

            if (
                lecture.date_dernier_acquittement
                and
                lecture.date_dernier_acquittement
                >= derniere_activite
            ):
                return "ACQUITTE"

            if (
                lecture.date_derniere_lecture
                and
                lecture.date_derniere_lecture
                >= derniere_activite
            ):
                return "VU"

            return "NOUVEAU"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['contact_email'] = mask_email(data.get('contact_email'))
            data['contact_telephone'] = mask_phone(data.get('contact_telephone'))
        return data

    class Meta:
        model = RecherchePersonne

        fields = [
            "id",
            "nom",
            "prenom",
            "age",  
            "photo",
            "description",
            "source",
            "ville",
            "adresse",
            "ehpad_nom",
            "ehpad_adresse",
            "contact_nom",
            "contact_email",
            "contact_telephone",
            "statut",
            "date_creation",
            "date_retrouvee",
            "createur",
            "crise",
            "crise_nom",
            "dernier_commentaire",
            "nb_photos_dernier_commentaire",
            "date_dernier_commentaire",
            "etat_utilisateur",
            "has_photo",
        ]



        read_only_fields = (
            "createur",
            "date_creation",
            "date_retrouvee",
        )

        extra_kwargs = {
            "photo": {"write_only": True},
        }


class RecherchePersonneProcheSerializer(serializers.ModelSerializer):
    """Sa propre fiche, relue par le proche qui l'a déposée : ce qu'il a écrit et où en est la
    recherche. Les commentaires des équipes et les circonstances n'y sont pas."""

    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    has_photo = serializers.SerializerMethodField()
    vue_proche = serializers.SerializerMethodField()

    class Meta:
        model = RecherchePersonne
        fields = ["id", "nom", "prenom", "age", "description", "source", "ville", "adresse", "ehpad_nom",
                  "ehpad_adresse", "contact_nom", "contact_email", "contact_telephone", "statut", "date_creation",
                  "date_retrouvee", "crise", "crise_nom", "has_photo", "vue_proche"]
        read_only_fields = fields

    def get_has_photo(self, obj):
        return bool(obj.photo)

    def get_vue_proche(self, obj):
        return True


class RecherchePersonneCommentaireSerializer(
    serializers.ModelSerializer
):

    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = RecherchePersonneCommentaire
        fields = "__all__"

        read_only_fields = (
        "auteur",
        "date_creation",
    )

    def get_auteur_nom(self, obj):

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username

class RecherchePersonneHistoriqueSerializer(
    serializers.ModelSerializer
):
    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = RecherchePersonneHistorique
        fields = "__all__"

    def get_auteur_nom(self, obj):

        if not obj.auteur:
            return "Système"

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip()

class RecherchePersonnePhotoSerializer(
    serializers.ModelSerializer
):

    auteur_nom = serializers.SerializerMethodField()

    preview_url = (
        serializers.SerializerMethodField()
    )

    def get_preview_url(
        self,
        obj
    ):

        return (
            f"/api/"
            f"recherches-personnes-photos/"
            f"{obj.id}/preview/"
        )

    class Meta:

        model = RecherchePersonnePhoto

        fields = [
            "id",
            "recherche",
            "fichier",
            "auteur",
            "auteur_nom",
            "commentaire",
            "date_creation",
            "preview_url",
        ] 

        read_only_fields = (
            "auteur",
            "date_creation",
        )

        extra_kwargs = {'fichier': {'write_only': True}}

    def get_auteur_nom(self, obj):

        if not obj.auteur:
            return "Inconnu"

        return (
            nom_affichable(obj.auteur, self.context.get("request"))
        ).strip() or obj.auteur.username


class Meta:
    model = RecherchePersonneCommentaire
    fields = "__all__"
    read_only_fields = (
        "auteur",
    )

class RecherchePersonneLectureSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = RecherchePersonneLecture

        fields = "__all__"


class RecherchePersonneLectureHistoriqueSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = (
            RecherchePersonneLectureHistorique
        )

        fields = "__all__"

class InstitutionTypeSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = InstitutionType

        fields = "__all__"
class InstitutionSerializer(
    serializers.ModelSerializer
):

    type_libelle = serializers.CharField(
        source="type.libelle",
        read_only=True,
        default=None,
    )

    # Le libellé est fait pour être lu, le code pour être testé : une page qui doit distinguer
    # une association d'une mairie ne doit pas comparer des libellés traduisibles.
    type_code = serializers.CharField(
        source="type.code",
        read_only=True,
        default=None,
    )

    # Deux clés toujours présentes (None si non provisionné). Le queryset doit faire
    # prefetch_related('salons_matrix').
    salons_matrix = serializers.SerializerMethodField()

    #: Nom de l'institution mère, pour l'afficher sans un second appel. Un CCAS se lit
    #: « CCAS de X — rattaché à Mairie de X », et c'est ce rattachement qui dit qui en répond.
    institution_parente_nom = serializers.CharField(
        source="institution_parente.nom", read_only=True, default=None)

    #: L'équipe née avec cette institution, rendue UNE fois, dans la réponse de création :
    #: l'écran enchaîne en proposant d'y entrer ou d'y inviter ses membres.
    equipe_creee = serializers.SerializerMethodField()

    class Meta:

        model = Institution

        fields = "__all__"
        # Posés seulement par _traiter_acceptation_convention (core/views.py), jamais par le
        # payload.
        read_only_fields = [
            "convention_sous_traitance_acceptee_le",
            "convention_sous_traitance_acceptee_par",
            "convention_sous_traitance_version",
            # Calculés par Institution.save() ou posés par la délégation (22/12/2026) : un membre
            # élargissait son secteur, ou sortait du mode « export seul », par un simple PATCH.
            "secteur_niveau_effectif", "secteur_nom", "epci_code", "departement_code", "region_code",
            "acces_fourni_par",
        ]

    def validate(self, attrs):
        """L'étendue « rayon » exige un rayon en kilomètres ; tout autre échelon l'efface
        (15/12/2026)."""
        attrs = super().validate(attrs)
        fiche = getattr(self, "instance", None)
        if fiche is None or "commune_code" in attrs or "type" in attrs:
            # Une mairie a toujours sa commune, et ne la perd pas ensuite (31/12/2026).
            from .commune_obligatoire import refus
            type_vise = attrs.get("type", getattr(fiche, "type", None))
            code = attrs.get("commune_code", getattr(fiche, "commune_code", None))
            inchangee = fiche is not None and code and code == fiche.commune_code and type_vise == fiche.type
            motif = None if inchangee else refus(type_vise, code)
            if motif:
                raise serializers.ValidationError({"commune_code": motif})
        if "echelon_intervention" in attrs or "rayon_intervention_km" in attrs:
            from .adhesion_association import ErreurAdhesion, rayon_valide
            from .models import EchelonIntervention
            instance = getattr(self, "instance", None)
            echelon = attrs.get("echelon_intervention", getattr(instance, "echelon_intervention", None))
            if echelon == EchelonIntervention.RAYON:
                rayon = attrs.get("rayon_intervention_km", getattr(instance, "rayon_intervention_km", None))
                try:
                    attrs["rayon_intervention_km"] = rayon_valide(rayon)
                except ErreurAdhesion as erreur:
                    raise serializers.ValidationError({"rayon_intervention_km": str(erreur)})
            else:
                attrs["rayon_intervention_km"] = None
        return attrs

    def validate_atouts(self, valeur):
        """Uniquement des clés du catalogue (`core/atouts.py`), sans doublon."""
        from .atouts import CLES

        if not isinstance(valeur, list):
            raise serializers.ValidationError("Liste attendue.")
        inconnues = [v for v in valeur if v not in CLES]
        if inconnues:
            raise serializers.ValidationError(
                f"Atout(s) inconnu(s) : {', '.join(map(str, inconnues))}.")
        return sorted(set(valeur))

    def get_equipe_creee(self, obj):
        equipe = getattr(obj, "_equipe_creee", None)
        return {"id": str(equipe.id), "name": equipe.name} if equipe else None

    def get_salons_matrix(self, obj):
        salons = {s.type: s for s in obj.salons_matrix.all()}
        return {
            type_salon: (
                {"id": str(salons[type_salon].id), "room_id": salons[type_salon].room_id}
                if type_salon in salons else None
            )
            for type_salon in TypeSalonInstitution.values
        }

    def to_representation(self, instance):
        # Une institution réelle reste visible en DEMO, coordonnées masquées à l'affichage.
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['email'] = mask_email(data.get('email'))
            data['telephone'] = mask_phone(data.get('telephone'))
        return data

    def create(self, validated_data):
        # Même règle qu'à la modification (22/12/2026) : à la création, quiconque posait
        # `secteur_override="national"` sur l'institution qu'il se créait lisait tout le pays.
        if validated_data.get("secteur_override"):
            request = self.context.get("request")
            en_prod = request is None or get_active_environment(request) == Environment.PROD
            if en_prod and not (request is not None and getattr(request.user, "is_superuser", False)):
                validated_data.pop("secteur_override")
        return super().create(validated_data)

    def update(self, instance, validated_data):
        # secteur_override peut ouvrir une vue nationale : superuser en PROD, membre de
        # l'institution en DEMO.
        if "secteur_override" in validated_data:
            request = self.context.get("request")
            if not self._can_edit_secteur_override(request, instance):
                validated_data.pop("secteur_override")
        # Ignore un email/téléphone renvoyé masqué, pour ne pas écraser la vraie valeur en DEMO.
        request = self.context.get("request")
        validated_data = strip_masked_fields_in_demo(request, validated_data, ('email', 'telephone'))
        return super().update(instance, validated_data)

    def _can_edit_secteur_override(self, request, institution):
        if request is None or not getattr(request.user, "is_authenticated", False):
            return False
        if get_active_environment(request) == Environment.PROD:
            return request.user.is_superuser
        return ContactInstitution.objects.filter(
            institution=institution, utilisateur=request.user, actif=True,
            environment=get_active_environment(request),
        ).exists()
class RoleOperationnelSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = RoleOperationnel

        fields = "__all__"
class InstitutionCompetenceSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = InstitutionCompetence

        fields = "__all__"
class AffectationRoleOperationnelSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = AffectationRoleOperationnel

        fields = "__all__"
        # La zone est celle de la requête, jamais celle qu'on écrit.
        read_only_fields = ["environment"]
class DelegationCompetenceSerializer(
    serializers.ModelSerializer
):

    institution_source_nom = serializers.CharField(source="institution_source.nom", read_only=True)
    institution_cible_nom = serializers.CharField(source="institution_cible.nom", read_only=True)
    competence_libelle = serializers.CharField(source="competence.nom", read_only=True)

    class Meta:

        model = DelegationCompetence

        fields = "__all__"

    def validate(self, attrs):
        # Sans crise dans le PATCH, vérifier celle de l'instance.
        crise = attrs.get('crise') or (self.instance.crise if self.instance else None)
        validate_crisis_open(crise, field_name="crise")

        # Une institution de la zone de formation ne délègue ni ne reçoit rien en réel
        # (23/12/2026) : la délégation aurait ouvert le registre de production.
        request = self.context.get('request')
        if request is not None:
            from .revue_droits import zones_valables
            valables = zones_valables(get_active_environment(request))
            for champ in ('institution_source', 'institution_cible'):
                institution = attrs.get(champ)
                if institution is not None and getattr(institution, 'environment', 'PROD') not in valables:
                    raise serializers.ValidationError({champ: "Cette institution n'est pas de la zone où vous travaillez."})

        institution_source = attrs.get('institution_source') or (
            self.instance.institution_source if self.instance else None
        )
        if crise and institution_source:
            deja_impliquee = ImplicationInstitution.objects.filter(
                crise=crise,
                institution=institution_source,
                type_implication__in=[TypeImplication.ACTEUR, TypeImplication.IMPLIQUE],
                statut=StatutImplication.VALIDEE,
                actif=True,
            ).exists()
            if not deja_impliquee:
                raise serializers.ValidationError({
                    "institution_source": (
                        "Cette institution doit déjà être impliquée sur la crise pour"
                        " pouvoir déléguer une compétence."
                    )
                })

        institution_cible = attrs.get('institution_cible') or (
            self.instance.institution_cible if self.instance else None
        )
        if crise and institution_cible:
            cible_actrice = ImplicationInstitution.objects.filter(
                crise=crise,
                institution=institution_cible,
                type_implication=TypeImplication.ACTEUR,
                statut=StatutImplication.VALIDEE,
                actif=True,
            ).exists()
            if not cible_actrice:
                raise serializers.ValidationError({
                    "institution_cible": (
                        "Cette institution doit être déclarée acteur opérationnel sur la"
                        " crise pour pouvoir recevoir une délégation de compétence."
                    )
                })

        return attrs
class DisponibiliteOperationnelleSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = DisponibiliteOperationnelle

        fields = "__all__"
class PointTypeSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = PointType

        fields = "__all__"
class PointOperationnelSerializer(
    serializers.ModelSerializer
):

    type_libelle = serializers.CharField(source="type.libelle", read_only=True, default=None)
    # Dénormalisé pour filtrer côté client de façon fiable (ex: "SECOURS" pour le calque carte
    # "Centres secours/soins") sans dépendre du libellé humain, qui peut changer.
    type_code = serializers.CharField(source="type.code", read_only=True, default=None)
    responsable_nom = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    competences_requises_libelles = serializers.SerializerMethodField()
    equipe_nom = serializers.CharField(source="equipe.name", read_only=True, default=None)
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    personnes_presentes = serializers.SerializerMethodField()
    responsables_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=User.objects.all(), source='responsables', required=False
    )
    # Contacts de tous les responsables (point_responsables_contacts()).
    responsables_contacts = serializers.SerializerMethodField()
    equipes_gestion_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Team.objects.all(), source='equipes_gestion', required=False
    )
    equipes_gestion_noms = serializers.SerializerMethodField()
    equipes_ravitaillement_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Team.objects.all(), source='equipes_ravitaillement', required=False
    )
    equipes_ravitaillement_noms = serializers.SerializerMethodField()
    civils_accueillis = serializers.SerializerMethodField()
    peut_gerer = serializers.SerializerMethodField()
    commune_nom = serializers.SerializerMethodField()
    # Distance à la crise du point (annotation du queryset) ; None sans coordonnées.
    distance_from_crisis_km = serializers.SerializerMethodField()

    lieu_de_stock_nom = serializers.CharField(source="lieu_de_stock.nom", read_only=True, default=None)

    class Meta:

        model = PointOperationnel

        fields = "__all__"

    def validate_lieu_de_stock(self, depot):
        """Le lieu de la commune où le point s'installe : un vrai dépôt (pas le stock de crise
        d'un autre point), d'une institution que l'appelant peut voir."""
        if depot is None:
            return None
        from .perimetre_admin import institutions_visibles
        requete = self.context.get("request")
        if depot.point_id:
            raise serializers.ValidationError("Ce stock est celui d'un autre point : choisissez un lieu de la commune.")
        visibles = institutions_visibles(requete) if requete is not None else None
        if visibles is not None and depot.institution_id not in visibles:
            raise serializers.ValidationError("Ce lieu n'appartient pas à une de vos institutions.")
        return depot

    def get_commune_nom(self, obj):
        # Même mécanisme de reverse-géocodage que le scoping zone (_filter_points_to_viewer_zone) —
        # PointOperationnel n'a pas de commune_code dénormalisé, seulement un point GPS.
        return commune_from_point(obj.location)

    def get_distance_from_crisis_km(self, obj):
        distance = getattr(obj, 'distance_from_crisis', None)
        return round(distance.km, 1) if distance is not None else None

    def get_peut_gerer(self, obj):
        # Mêmes règles que l'API (secrétariat, stock), pour n'afficher que les boutons utilisables.
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return _peut_gerer_stock_point(request, obj)

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_competences_requises_libelles(self, obj):
        return [c.nom for c in obj.competences_requises.all()]

    def get_personnes_presentes(self, obj):
        # Somme de `nombre` sur les lignes encore présentes (date_depart NULL) — affichage
        # immédiat dans le tableau des points, sans appel séparé au registre.
        return obj.registre_presences.filter(date_depart__isnull=True).aggregate(
            total=Sum('nombre')
        )['total'] or 0

    def get_civils_accueillis(self, obj):
        # Sous-ensemble de personnes_presentes : uniquement les évacués (pas les pompiers/
        # bénévoles d'autres équipes, déjà comptés ailleurs comme personnel).
        return obj.registre_presences.filter(
            date_depart__isnull=True, type_personne=TypePersonneAccueillie.EVACUE
        ).aggregate(total=Sum('nombre'))['total'] or 0

    def get_responsable_nom(self, obj):
        if not obj.responsable:
            return None
        full_name = nom_affichable(obj.responsable, self.context.get("request"))
        return full_name or obj.responsable.username

    def get_responsables_contacts(self, obj):
        return [
            {
                "id": str(u.id),
                "nom": (nom_affichable(u, self.context.get("request")) or u.username),
                "email": u.email,
                "telephone": u.phone_number,
            }
            for u in obj.responsables_effectifs()
        ]

    def get_equipes_gestion_noms(self, obj):
        noms = [t.name for t in obj.equipes_gestion.all()]
        if obj.equipe and obj.equipe.name not in noms:
            noms.append(obj.equipe.name)
        return noms

    def get_equipes_ravitaillement_noms(self, obj):
        return [t.name for t in obj.equipes_ravitaillement.all()]

    def validate(self, attrs):
        # Sans crise dans le PATCH, vérifier celle de l'instance.
        crise = attrs.get('crise') or (self.instance.crise if self.instance else None)
        validate_crisis_open(crise, field_name="crise")
        return attrs


class PlanSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    zones_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Zone.objects.all(), source='zones', required=False
    )
    zones_noms = serializers.SerializerMethodField()
    equipes_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Team.objects.all(), source='equipes', required=False
    )
    equipes_noms = serializers.SerializerMethodField()
    points_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=PointOperationnel.objects.all(), source='points', required=False
    )
    points_noms = serializers.SerializerMethodField()
    risques_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RisqueCommunal.objects.all(), source='risques', required=False
    )
    risques_noms = serializers.SerializerMethodField()
    contacts_internes_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=ContactInstitution.objects.all(), source='contacts_internes', required=False
    )
    contacts_internes_noms = serializers.SerializerMethodField()
    interlocuteurs_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=InterlocuteurAlertePCS.objects.all(), source='interlocuteurs', required=False
    )
    interlocuteurs_noms = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = "__all__"
        # institution n'est jamais réaffectable via un PATCH générique — voir
        # PlanViewSet.perform_create (résolue côté serveur).
        read_only_fields = ['id', 'institution']

    def get_zones_noms(self, obj):
        return [z.nom for z in obj.zones.all()]

    def get_equipes_noms(self, obj):
        return [t.name for t in obj.equipes.all()]

    def get_points_noms(self, obj):
        return [p.nom for p in obj.points.all()]

    def get_risques_noms(self, obj):
        return [r.risque_type.nom for r in obj.risques.select_related('risque_type').all()]

    def get_contacts_internes_noms(self, obj):
        return [
            nom_affichable(c.utilisateur, self.context.get("request")) or c.utilisateur.username
            for c in obj.contacts_internes.select_related('utilisateur').all()
        ]

    def get_interlocuteurs_noms(self, obj):
        return [i.nom or i.organisme for i in obj.interlocuteurs.all()]


class PlanMissionModeleSerializer(serializers.ModelSerializer):
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)
    referent_nom = serializers.SerializerMethodField()

    class Meta:
        model = PlanMissionModele
        fields = "__all__"
        # plan n'est jamais réaffectable via un PATCH générique — voir
        # PlanMissionModeleViewSet.perform_create (résolu depuis l'URL/le payload initial).
        read_only_fields = ['id', 'plan']

    def get_referent_nom(self, obj):
        if not obj.referent:
            return None
        full_name = nom_affichable(obj.referent, self.context.get("request"))
        return full_name or obj.referent.email


class PointOperationnelPublicSerializer(serializers.ModelSerializer):
    """Point opérationnel à champs restreints, pour les formulaires et la carte publics.

    Champs volontairement limités à ce qu'un habitant a besoin de savoir pour se rendre dans un
    centre : jamais de responsable, de contact, d'équipe ni de commentaire interne."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    personnes_presentes = serializers.SerializerMethodField()
    # Type public : distingue centres d'accueil et postes de secours.
    type_code = serializers.CharField(source="type.code", read_only=True, default=None)
    type_libelle = serializers.CharField(source="type.libelle", read_only=True, default=None)
    # Nom de la crise, pour rattacher un centre à sa crise dans le récapitulatif de la page
    # d'accueil sans un appel par centre. `commentaire` reste exclu : c'est le champ de notes
    # internes, `description` est celui rédigé pour être lu.
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)

    class Meta:
        model = PointOperationnel
        fields = ['id', 'nom', 'description', 'adresse', 'latitude', 'longitude',
                  'capacite_accueil', 'personnes_presentes', 'crise', 'crise_nom',
                  'type_code', 'type_libelle', 'accepte_animaux']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_personnes_presentes(self, obj):
        return obj.registre_presences.filter(date_depart__isnull=True).aggregate(
            total=Sum('nombre')
        )['total'] or 0


class ImplicationInstitutionSerializer(
    serializers.ModelSerializer
):

    institution_nom = serializers.CharField(source="institution.nom", read_only=True, default=None)
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    utilisateur = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    responsable_nom = serializers.SerializerMethodField()
    themes_libelles = serializers.SerializerMethodField()
    responsable_email = serializers.CharField(write_only=True, required=False, allow_blank=True)
    # statut posé seulement par perform_create et valider/refuser (sinon auto-validation possible).
    statut = serializers.ChoiceField(choices=StatutImplication.choices, read_only=True)
    peut_valider = serializers.SerializerMethodField()
    # Posées seulement par les décisions des collectivités (valider/refuser/decider). Tant
    # qu'elles étaient modifiables, l'institution acceptée sur UNE commune pouvait s'accorder
    # toute la crise d'un simple PATCH sur sa propre déclaration (17/11/2026).
    communes = serializers.JSONField(read_only=True)
    communes_refusees = serializers.JSONField(read_only=True)
    accord = serializers.SerializerMethodField()
    # Posées par « proposer son aide », qui les valide contre le catalogue.
    aides_proposees = serializers.JSONField(read_only=True)
    aides_libelles = serializers.SerializerMethodField()
    # La commune n'entre dans la zone de la crise que par les zones qu'elle dessinera, au lieu
    # d'y faire entrer tout son territoire (voir core/zones_crise.py). Lu à la création seule.
    territoire_partiel = serializers.BooleanField(write_only=True, required=False, default=False)
    # Posés par les mairies seulement (accepter, regler), jamais par l'association (15/12/2026).
    accords = serializers.JSONField(read_only=True)
    # Posé par « Terminer pour ma commune » (core/cloture_crise.py).
    terminee_le = serializers.DateTimeField(read_only=True)
    reglages = serializers.SerializerMethodField()
    # Une association venue hors de son périmètre, à titre exceptionnel (16/12/2026) : la
    # commune le voit, avec le motif, avant d'accepter.
    hors_perimetre = serializers.SerializerMethodField()
    motif_hors_perimetre = serializers.SerializerMethodField()

    def _mobilisation(self, obj):
        try:
            return obj.mobilisation
        except Exception:  # noqa: BLE001 -- RelatedObjectDoesNotExist
            return None

    def get_hors_perimetre(self, obj):
        m = self._mobilisation(obj)
        return bool(m and m.hors_perimetre)

    def get_motif_hors_perimetre(self, obj):
        m = self._mobilisation(obj)
        return m.motif_hors_perimetre if m and m.hors_perimetre else ""

    themes_detail = serializers.SerializerMethodField()
    equipes_engagees_noms = serializers.SerializerMethodField()

    class Meta:

        model = ImplicationInstitution

        fields = "__all__"

    def get_aides_libelles(self, obj):
        from .aides_renfort import libelles
        return libelles(obj.aides_proposees)

    def get_reglages(self, obj):
        """Ce que chaque mairie a accordé : thèmes, thèmes en attente, mode, secteur."""
        from . import accords_communes
        return accords_communes.lisible(obj) if obj.accords else []

    def get_themes_detail(self, obj):
        return [{"id": str(t.id), "nom": t.nom} for t in obj.themes.all()]

    def get_equipes_engagees_noms(self, obj):
        return [{"id": str(t.id), "nom": t.name} for t in obj.equipes_engagees.all()]

    def validate_equipes_engagees(self, equipes):
        """Seulement des équipes de l'institution qui se propose (ou qu'elle gère par délégation)."""
        institution = self.initial_data.get("institution") or (self.instance.institution_id if self.instance else None)
        for team in equipes:
            if str(institution) not in (str(team.institution_id), str(team.institution_delegataire_id)):
                raise serializers.ValidationError(f"L'équipe « {team.name} » n'est pas une équipe de votre institution.")
        return equipes

    def validate_materiel_engage(self, materiel):
        from .aides_renfort import nettoyer_materiel
        try:
            return nettoyer_materiel(materiel)
        except ValueError as erreur:
            raise serializers.ValidationError(str(erreur))

    def get_accord(self, obj):
        """Où en est l'accord commune par commune, et ce que l'APPELANT peut encore y décider.
        None quand la déclaration ne dépend d'aucun accord (institution publique chez elle)."""
        from . import accords_communes
        if not accords_communes.soumise_a_accord(obj):
            return None
        etat = accords_communes.etat(obj)
        request = self.context.get('request')
        mien = accords_communes.a_decider_par(request, obj) if request is not None else None
        return {
            "toute_la_crise": etat["toute_la_crise"],
            "acceptees": len(etat["acceptees"]),
            "refusees": len(etat["refusees"]),
            "en_attente": len(etat["en_attente"]),
            "a_moi_en_attente": mien["en_attente"] if mien else [],
            "a_moi_acceptees": mien["acceptees"] if mien else [],
        }

    def get_responsable_nom(self, obj):
        if not obj.responsable:
            return None
        full_name = nom_affichable(obj.responsable, self.context.get("request"))
        return full_name or obj.responsable.email

    def get_themes_libelles(self, obj):
        return [t.nom for t in obj.themes.all()]

    def get_peut_valider(self, obj):
        """True si l'appelant a encore une réponse à donner sur cette déclaration.

        Ce n'est plus « la déclaration est en attente » : sur une crise à plusieurs communes,
        elle peut être acceptée chez la voisine et attendre toujours la réponse d'ici."""
        from . import accords_communes
        from .permissions import (
            effective_role_or_none, is_regulateur_aut_locale_de_la_crise,
        )
        request = self.context.get('request')
        if request is None or not accords_communes.soumise_a_accord(obj):
            return False
        if accords_communes.toute_la_crise(obj):
            return False
        regulateur = is_regulateur_aut_locale_de_la_crise(request, obj.crise)
        role = effective_role_or_none(request)
        if accords_communes.a_decider_par(request, obj)["en_attente"]:
            return regulateur or role == UserRole.LOCAL_AUTHORITY
        # Crise sans commune nommée, ou administrateur sans territoire : la règle d'origine.
        if obj.statut != StatutImplication.EN_ATTENTE:
            return False
        if accords_communes.communes_de_la_crise(obj.crise) and role != UserRole.ADMINISTRATOR:
            return False
        return regulateur

    def validate(self, attrs):
        # Sans crise dans le PATCH, vérifier celle de l'instance.
        crise = attrs.get('crise') or (self.instance.crise if self.instance else None)
        validate_crisis_open(crise, field_name="crise")
        return attrs



class ContactInstitutionSerializer(
    serializers.ModelSerializer
):

    utilisateur_nom = serializers.SerializerMethodField()
    utilisateur_email = serializers.CharField(source="utilisateur.email", read_only=True, default=None)
    #: Pour reprendre un contact comme titulaire ou suppléant d'une fonction du poste de
    #: commandement sans ressaisir son numéro (18/11/2026). Jamais en zone de démonstration.
    utilisateur_telephone = serializers.SerializerMethodField()
    #: Faux tant que la personne invitée n'a pas suivi son lien d'activation (31/12/2026).
    compte_active = serializers.BooleanField(source="utilisateur.enabled", read_only=True, default=False)
    # Servis avec le rattachement pour que la page « qui est membre de quoi » n'ait pas à
    # charger le catalogue des institutions pour afficher un nom — c'est précisément le
    # chargement global qu'on cherche à supprimer.
    institution_nom = serializers.CharField(source="institution.nom", read_only=True,
                                            default=None)
    institution_type = serializers.CharField(source="institution.type.libelle",
                                             read_only=True, default=None)

    class Meta:

        model = ContactInstitution

        fields = "__all__"

        # Pas de validateur auto pour uq_contact_principal_institution : un nouveau contact
        # principal REMPLACE l'ancien (ContactInstitutionViewSet._liberer_contact_principal),
        # il n'est pas refusé (demande utilisateur du 19/10).
        validators = []

    def get_utilisateur_telephone(self, obj):
        from .models import Environment
        from .permissions import get_active_environment
        requete = self.context.get("request")
        if requete is None or get_active_environment(requete) == Environment.DEMO:
            return None
        return getattr(obj.utilisateur, "phone_number", None) or None

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return None
        full_name = nom_affichable(obj.utilisateur, self.context.get("request"))
        if full_name:
            return full_name
        # Jamais l'email en clair en DEMO.
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            return mask_email(obj.utilisateur.email)
        return obj.utilisateur.email

    # Suivi associatif : à ne montrer qu'au bureau de l'institution concernée, et à
    # l'intéressé lui-même. Ce ViewSet n'a volontairement pas de filtre par institution
    # (beaucoup d'écrans y lisent les contacts d'autres collectivités pour afficher un nom) :
    # la restriction doit donc se faire ICI, champ par champ, et pas sur le queryset.
    #
    # `aptitude_valide_jusquau` est le champ critique — c'est une date de certificat médical.
    # Elle est admissible (fait administratif sur un document, aucune information de santé,
    # voir ContactInstitution) mais elle n'a rien à faire sous les yeux d'un autre membre, et
    # encore moins d'une autre collectivité. `membre_bureau` reste visible : savoir qui
    # gouverne une association est une information normale.
    CHAMPS_SUIVI_ASSOCIATIF = (
        "statut", "date_adhesion", "adhesion_valide_jusquau", "aptitude_valide_jusquau",
    )

    def _institutions_que_je_gouverne(self):
        """Institutions où le lecteur est au bureau. Calculé UNE fois par sérialisation : une
        requête par ligne de la liste rendrait l'annuaire d'une association inutilisable."""
        if hasattr(self, "_cache_bureau"):
            return self._cache_bureau
        request = self.context.get('request')
        utilisateur = getattr(request, 'user', None)
        if utilisateur is None or not getattr(utilisateur, 'is_authenticated', False):
            self._cache_bureau = set()
        elif utilisateur.type == UserRole.ADMINISTRATOR:
            self._cache_bureau = None  # None = toutes
        else:
            self._cache_bureau = set(
                ContactInstitution.objects.filter(
                    utilisateur=utilisateur, membre_bureau=True, actif=True,
                ).values_list('institution_id', flat=True)
            )
        return self._cache_bureau

    def to_representation(self, instance):
        # Un contact réel reste visible en DEMO, email masqué à l'affichage.
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['utilisateur_email'] = mask_email(data.get('utilisateur_email'))

        gouvernees = self._institutions_que_je_gouverne()
        utilisateur = getattr(request, 'user', None)
        cest_moi = (utilisateur is not None
                    and getattr(utilisateur, 'pk', None) == instance.utilisateur_id)
        if not cest_moi and gouvernees is not None \
                and instance.institution_id not in gouvernees:
            for champ in self.CHAMPS_SUIVI_ASSOCIATIF:
                data.pop(champ, None)
        return data

class QualificationSerializer(serializers.ModelSerializer):
    """Catalogue des titres (PSE1, radio, permis, CACES…).

    `conservation` accompagne chaque entrée depuis le 13/11/2026 : le régime, la durée, la
    base légale et le pourquoi, pris dans core/conservation_pieces.py. Il est servi ICI, avec
    le titre, pour que l'écran de dépôt puisse dire « ce que vous déposez sera détruit dès
    validation » **au moment du choix du titre**, et non dans une page d'aide que personne
    n'ouvre."""

    conservation = serializers.SerializerMethodField()

    class Meta:
        model = Qualification
        fields = "__all__"

    def get_conservation(self, obj):
        from .conservation_pieces import piece

        return piece(obj.categorie_piece)

    def validate_categorie_piece(self, valeur):
        """Refuse une catégorie inconnue plutôt que de la laisser retomber en silence.

        Le repli existe pour les entrées de catalogue créées avant cette table ; il ne doit
        pas servir d'excuse à une faute de frappe au moment où quelqu'un règle justement la
        conservation d'un titre. Se tromper ici décide du sort d'un fichier."""
        from .conservation_pieces import CLES_DEPOSABLES

        if valeur and valeur not in CLES_DEPOSABLES:
            raise serializers.ValidationError(
                f"Catégorie inconnue. Valeurs possibles : {', '.join(CLES_DEPOSABLES)}."
            )
        return valeur


class QualificationMembreSerializer(serializers.ModelSerializer):
    """Titre détenu par une personne, avec son échéance.

    `jours_avant_expiration` est calculé côté serveur et non dans le navigateur : la date du
    poste client est réglable, et une qualification qu'on croit valide parce que l'horloge est
    fausse est exactement le genre d'erreur qu'on découvre le jour de la mobilisation."""

    qualification_nom = serializers.CharField(
        source="qualification.nom", read_only=True, default=None)
    utilisateur_nom = serializers.SerializerMethodField()
    expiree = serializers.BooleanField(read_only=True)
    jours_avant_expiration = serializers.SerializerMethodField()

    # TITULAIRE PAR DÉFAUT : l'appelant. `required=False` seul ne suffisait PAS, et la raison
    # vaut d'être écrite — `QualificationMembre` porte un `UniqueConstraint` sur
    # (utilisateur, qualification, environment), et DRF en dérive un `UniqueTogetherValidator`
    # qui FORCE ses champs à être obligatoires, écrasant `extra_kwargs`. Un membre recevait donc
    # « This field is required » sur un champ que le formulaire ne montre pas.
    #
    # Un DÉFAUT satisfait le validateur sans rien demander à l'appelant, et laisse le champ
    # inscriptible pour le bureau ou l'encadrement qui saisit POUR quelqu'un (droit vérifié
    # dans QualificationMembreViewSet.perform_create).
    utilisateur = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False,
        default=serializers.CurrentUserDefault(),
    )
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    verifie_par_nom = serializers.SerializerMethodField()
    # Présence seulement : le fichier lui-même ne sort que par l'action `justificatif`, après
    # contrôle des droits (voir QualificationMembreViewSet). Servir une URL ici contournerait
    # ce contrôle — c'est la leçon des cinq endpoints de secrets mesh.
    a_justificatif = serializers.SerializerMethodField()
    # Ce que devient la pièce, et quand. Servi avec le titre pour que l'écran distingue
    # « aucune pièce déposée » de « pièce vérifiée puis détruite comme prévu » — deux états
    # que le seul booléen `a_justificatif` confondait.
    conservation = serializers.SerializerMethodField()

    class Meta:
        model = QualificationMembre
        fields = "__all__"
        read_only_fields = (
            "saisie_par", "date_creation", "modifie_le",
            # Le STATUT ne se pose pas par PATCH : sans cela, quelqu'un passerait sa propre
            # qualification en « vérifiée » et viderait de son sens la vérification par
            # l'encadrement. Il ne bouge que par `verifier` / `refuser`.
            "statut", "verifie_par", "verifie_le", "motif_refus",
            "justificatif_depose_le", "piece_detruite_le",
        )
        extra_kwargs = {
            # Le fichier s'envoie, ne se relit pas : seule l'action dédiée le rend.
            "justificatif": {"write_only": True, "required": False},
        }

    def update(self, instance, validated_data):
        # Corriger un titre (16/12/2026) touche ses dates et son organisme, jamais la personne
        # ni le titre lui-même : changer de titre passe par `requalifier` et ses contrôles.
        validated_data.pop("utilisateur", None)
        validated_data.pop("qualification", None)
        return super().update(instance, validated_data)

    def get_verifie_par_nom(self, obj):
        if not obj.verifie_par:
            return None
        return (nom_affichable(obj.verifie_par, self.context.get("request"))
                or obj.verifie_par.email)

    def get_a_justificatif(self, obj):
        return bool(obj.justificatif)

    def get_conservation(self, obj):
        from .conservation_pieces import JOURS_AVANT_PURGE_NON_VALIDEE, piece

        regle = piece(getattr(obj.qualification, "categorie_piece", ""))
        return {
            **regle,
            "jours_avant_purge_non_validee": JOURS_AVANT_PURGE_NON_VALIDEE,
        }

    def validate_justificatif(self, fichier):
        """Mémorise le nom d'origine : le nom réel est un UUID, et l'écran afficherait
        « a3f2….pdf » au lieu de « PSC1-2024.pdf »."""
        if fichier is not None:
            self._nom_origine = getattr(fichier, 'name', '')
        return fichier

    def save(self, **kwargs):
        nom = getattr(self, '_nom_origine', None)
        if nom:
            kwargs.setdefault('justificatif_nom', nom[:255])
        return super().save(**kwargs)

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return None
        nom = nom_affichable(obj.utilisateur, self.context.get("request"))
        return nom or obj.utilisateur.email

    def get_jours_avant_expiration(self, obj):
        return obj.jours_avant_expiration()


class InvitationAssociationSerializer(serializers.ModelSerializer):
    """Lien d'invitation d'une association.

    Le jeton n'est rendu qu'en écriture-réponse (il est `editable=False` sur le modèle, donc
    jamais accepté en entrée) : c'est le bureau qui le diffuse, et le serveur qui le fabrique.
    `utilisable` est calculé côté serveur pour la même raison que les échéances de
    qualification — une date d'expiration jugée sur l'horloge du navigateur ne vaut rien."""

    institution_nom = serializers.CharField(
        source="institution.nom", read_only=True, default=None)
    # Méthode et non `source="cree_par.last_name"` : le patronyme brut d'une personne réelle
    # apparaissait tel quel en zone DEMO (voir core/permissions.py:nom_affichable).
    cree_par_nom = serializers.SerializerMethodField()
    utilisable = serializers.BooleanField(read_only=True)
    nombre_candidatures = serializers.SerializerMethodField()

    class Meta:
        model = InvitationAssociation
        fields = "__all__"
        read_only_fields = ("jeton", "cree_par", "date_creation")

    def get_cree_par_nom(self, obj):
        return nom_affichable(obj.cree_par, self.context.get("request"))

    def get_nombre_candidatures(self, obj):
        return obj.candidatures.count()


class CandidatureAssociationSerializer(serializers.ModelSerializer):
    """Candidature à une association, telle que le bureau la lit.

    `etape` est en lecture seule : on ne change pas d'étape en modifiant un champ, on le fait
    par les actions dédiées (prendre-en-charge, verifier, accepter, refuser), qui portent les
    règles du circuit — garde de droits, sens de la progression, effets de l'acceptation. Un
    PATCH libre contournerait tout cela en silence."""

    utilisateur_nom = serializers.SerializerMethodField()
    utilisateur_email = serializers.CharField(
        source="utilisateur.email", read_only=True, default=None)
    institution_nom = serializers.CharField(
        source="institution.nom", read_only=True, default=None)
    etape_libelle = serializers.CharField(source="get_etape_display", read_only=True)
    pris_en_charge_par_nom = serializers.CharField(
        source="pris_en_charge_par.last_name", read_only=True, default=None)
    invitation_libelle = serializers.CharField(
        source="invitation.libelle", read_only=True, default=None)

    class Meta:
        model = CandidatureAssociation
        fields = "__all__"
        # `utilisateur` : toujours le compte connecté (perform_create) — jamais choisi par le
        # client, sinon on candidaterait au nom d'un autre.
        read_only_fields = (
            "etape", "pris_en_charge_par", "motif_refus", "date_demande",
            "date_prise_en_charge", "date_decision", "modifie_le", "invitation", "utilisateur",
        )

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur:
            return None
        nom = nom_affichable(obj.utilisateur, self.context.get("request"))
        if nom:
            return nom
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            return mask_email(obj.utilisateur.email)
        return obj.utilisateur.email


class InstitutionDomaineSerializer(
    serializers.ModelSerializer
):

    class Meta:

        model = InstitutionDomaine

        fields = "__all__"


class CompagnonMeshCoreSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    #: Le satellite qui la tient est vivant (18/12/2026) : le central ne s'y connecte pas.
    satellite_actif = serializers.SerializerMethodField()
    satellite_nom = serializers.CharField(source='satellite.nom', read_only=True, default=None)

    def get_satellite_actif(self, obj):
        from .models import CompagnonMeshCore as _C
        return _C.tenue_par_un_satellite_vivant(obj)

    class Meta:
        model = CompagnonMeshCore
        fields = "__all__"
        # Renseignés uniquement par le service-pont (voir docstring du modèle), jamais par un
        # appel humain via l'API.
        read_only_fields = ['pubkey_hex', 'derniere_connexion', 'dernier_etat', 'derniere_erreur', 'derniere_batterie_niveau', 'derniere_batterie_date']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    # Même patron que RelaisMeshCoreSerializer._avec_position : latitude/longitude reçues à
    # plat (pas un WKT), converties en Point ici plutôt que côté frontend.
    def create(self, validated_data):
        return self._avec_position(CompagnonMeshCore(), validated_data)

    def update(self, instance, validated_data):
        return self._avec_position(instance, validated_data)

    def _avec_position(self, instance, validated_data):
        from django.contrib.gis.geos import Point
        lat = self.initial_data.get('latitude')
        lon = self.initial_data.get('longitude')
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        if lat is not None and lon is not None:
            instance.location = Point(float(lon), float(lat), srid=4326)
        instance.save()
        return instance

    def to_representation(self, instance):
        """En DEMO, la topologie réseau du pont est masquée à l'affichage."""
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            for champ in ('tcp_host', 'tcp_port', 'serie_device', 'ble_adresse', 'pubkey_hex'):
                data[champ] = None
        elif request is not None and not self._voit_le_branchement(request):
            # Où et comment la passerelle est branchée ne regarde que les ponts et les
            # structures (22/12/2026) : un compte d'habitant lisait l'adresse de chaque passerelle.
            for champ in ('tcp_host', 'tcp_port', 'serie_device', 'ble_adresse'):
                data[champ] = None
        return data

    @staticmethod
    def _voit_le_branchement(request) -> bool:
        from .permissions import INSTITUTIONAL_TYPES, EstComptePont, effective_role_or_none

        memo = getattr(request, "_voit_le_branchement", None)
        if memo is None:
            memo = (effective_role_or_none(request) in INSTITUTIONAL_TYPES
                    or EstComptePont().has_permission(request, None))
            try:
                request._voit_le_branchement = memo
            except AttributeError:
                pass
        return memo


class NoeudMeshUtilisateurSerializer(serializers.ModelSerializer):
    utilisateur_nom = serializers.SerializerMethodField()

    class Meta:
        model = NoeudMeshUtilisateur
        fields = "__all__"
        # La preuve de détention ne s'écrit pas : elle se fait (core/preuve_noeud.py).
        read_only_fields = ("prouve_le", "methode_preuve")

    def get_utilisateur_nom(self, obj):
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            return "Nœud de terrain"
        return nom_affichable(obj.utilisateur, self.context.get("request")) or obj.utilisateur.email

    def to_representation(self, instance):
        """En DEMO, le compte rattaché au nœud est masqué ; pubkey_hex reste pour l'adressage."""
        data = super().to_representation(instance)
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO:
            data['utilisateur'] = None
        return data


class MessageMeshLogSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    expediteur_nom = serializers.SerializerMethodField()
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)

    class Meta:
        model = MessageMeshLog
        fields = "__all__"
        # equipe et expediteur sont résolus par le serveur.
        # statut, erreur et date_envoi doivent rester modifiables : le pont les met à jour par
        # PATCH (DRF ignore sans erreur un champ read_only reçu).
        read_only_fields = ['expediteur', 'equipe']
        # Optionnel : vide = choix automatique du companion (core/routage_mesh.py).
        extra_kwargs = {'compagnon': {'required': False}}

    def get_expediteur_nom(self, obj):
        if not obj.expediteur_id:
            return None
        return nom_affichable(obj.expediteur, self.context.get("request")) or obj.expediteur.email


class AlerteMeshSOSSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)

    class Meta:
        model = AlerteMeshSOS
        fields = "__all__"
        # Lecture seule (historique) -- écrite uniquement par core.views._signaler_sos_mesh,
        # jamais via un POST/PATCH direct sur ce serializer.
        read_only_fields = [
            'protocole', 'institution', 'canal_nom', 'expediteur_identifiant', 'expediteur_nom',
            'contenu', 'mot_cle_detecte', 'notification_envoyee',
        ]


class CommandeMeshCoreSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    type_commande_libelle = serializers.CharField(source='get_type_commande_display', read_only=True)

    class Meta:
        model = CommandeMeshCore
        fields = "__all__"
        # Modifiables par le PATCH du pont (même piège que MessageMeshLogSerializer).


class TracerouteMeshCoreSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)

    class Meta:
        model = TracerouteMeshCore
        fields = "__all__"
        # Écrit seulement par lancer_traceroute/rapporter_traceroute.
        read_only_fields = ['compagnon', 'tag', 'statut', 'chemin', 'erreur', 'date_reponse']


class RelaisMeshCoreSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()

    class Meta:
        model = RelaisMeshCore
        fields = "__all__"

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def create(self, validated_data):
        return self._avec_position(RelaisMeshCore(), validated_data)

    def update(self, instance, validated_data):
        return self._avec_position(instance, validated_data)

    def _avec_position(self, instance, validated_data):
        from django.contrib.gis.geos import Point
        lat = self.initial_data.get('latitude')
        lon = self.initial_data.get('longitude')
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        if lat is not None and lon is not None:
            instance.location = Point(float(lon), float(lat), srid=4326)
        instance.save()
        return instance


class SalonMatrixMissionSerializer(serializers.ModelSerializer):
    """membres : identifiants Matrix calculés par Django pour matrix-bridge -- même contrat que
    SalonMatrixEquipeSerializer, pour que le pont traite les trois natures de salon pareil."""

    mission_titre = serializers.CharField(source='mission.titre', read_only=True)
    membres = serializers.SerializerMethodField()
    sujet_salon = serializers.SerializerMethodField()

    class Meta:
        model = SalonMatrixMission
        fields = ['id', 'mission', 'mission_titre', 'room_id', 'membres', 'sujet_salon',
                  'date_creation', 'derniere_synchronisation']
        read_only_fields = ['id', 'mission', 'date_creation']

    def get_sujet_salon(self, obj):
        mission = obj.mission
        morceaux = [f"Mission : {mission.titre}"]
        if mission.institution_id:
            morceaux.append(f"commandée par {mission.institution.nom_affichage or mission.institution.nom}")
        equipes = [equipe.name for equipe in mission.equipes.all()]
        if equipes:
            morceaux.append("équipes : " + ", ".join(equipes))
        return " — ".join(morceaux)[:250]

    def get_membres(self, obj):
        """Tous ceux que la mission mobilise : les membres actifs de ses équipes, leur
        encadrement, leur chef et leur régulateur. Une personne présente dans deux équipes de
        la mission n'y figure qu'une fois."""
        from .matrix import matrix_user_id

        equipes = list(obj.mission.equipes.filter(actif=True).values_list('id', flat=True))
        membres = User.objects.filter(
            Q(teams__id__in=equipes) | Q(teams_encadrees__id__in=equipes)
            | Q(led_teams__id__in=equipes) | Q(teams_regulees__id__in=equipes),
            is_active=True,
        ).distinct()
        return [
            {"id": str(m.id), "matrix_user_id": matrix_user_id(m),
             "nom": nom_affichable(m, self.context.get("request")) or m.email}
            for m in membres
        ]


class SalonMatrixEquipeSerializer(serializers.ModelSerializer):
    """membres : identifiants Matrix calculés par Django pour matrix-bridge."""

    # Le pont nomme le salon d'après ce champ (« Équipe <nom> — Intervenants ») : pour un salon
    # de crise il porte donc aussi le nom de la crise, sinon Element afficherait deux salons
    # homonymes pour la même équipe et l'on écrirait dans le mauvais.
    equipe_nom = serializers.SerializerMethodField()
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    membres = serializers.SerializerMethodField()
    # Sujet du salon (régulateur et coordonnées) ; None = le pont ne touche pas au sujet.
    sujet_salon = serializers.SerializerMethodField()
    # La cellule de crise n'a pas de membres formels : le pont ne doit expulser personne de son
    # salon.
    expulsion_activee = serializers.SerializerMethodField()

    class Meta:
        model = SalonMatrixEquipe
        fields = ['id', 'equipe', 'equipe_nom', 'type', 'crise', 'crise_nom', 'room_id', 'membres',
                  'sujet_salon', 'expulsion_activee', 'date_creation', 'derniere_synchronisation']
        read_only_fields = ['id', 'equipe', 'type', 'crise', 'date_creation']

    def get_equipe_nom(self, obj):
        return f"{obj.equipe.name} — {obj.crise.name}" if obj.crise_id else obj.equipe.name

    def get_sujet_salon(self, obj):
        regulateur = obj.equipe.regulateur
        if not regulateur:
            return None
        nom = nom_affichable(regulateur, self.context.get("request")) or regulateur.email
        coordonnees = " / ".join(c for c in [regulateur.email, regulateur.phone_number] if c)
        return f"Régulateur : {nom}" + (f" ({coordonnees})" if coordonnees else "")

    def get_membres(self, obj):
        """Qui matrix-bridge doit trouver dans ce salon — et donc qui il invite, et qui il
        expulse. C'est la seule définition des deux cercles, et elle vit ici parce que le pont
        ne connaît ni les équipes filles ni l'encadrement.

        INTERVENANTS : toute l'équipe, encadrement compris. Un encadrant absent du salon de
        terrain de sa propre équipe ne voit pas ce qui s'y dit.

        ENCADREMENT : l'encadrement de l'équipe **et celui de ses équipes filles DIRECTES**,
        un seul niveau — « n-1 », arbitrage du 11/11/2026. Le salon Encadrement d'une
        Coordination Régionale réunit donc l'encadrement régional et les coordinateurs
        départementaux, et s'arrête là.

        La remontée récursive avait d'abord été écrite, puis écartée : elle faisait du salon
        d'encadrement national la réunion de TOUS les encadrants de France, ce qui n'est plus un
        salon de commandement mais une liste de diffusion. À n-1, un encadrant départemental est
        dans exactement deux salons d'encadrement — le sien et celui de sa région — et chaque
        échelon parle à celui immédiatement en dessous.

        Conséquence à connaître : rien ne relie deux échelons non adjacents. Le national ne
        joint pas un coordinateur départemental par un salon ; il passe par la zone, qui passe
        par la région. C'est la chaîne de commandement, et c'est ce qui est voulu."""
        from .matrix import matrix_user_id

        if obj.type == TypeSalonEquipe.ENCADREMENT:
            membres = User.objects.filter(
                teams_encadrees__id__in=self._equipe_et_filles_directes(obj.equipe_id),
                is_active=True,
            ).distinct()
        else:
            membres = obj.equipe.members.filter(is_active=True)

        return [
            {"id": str(m.id), "matrix_user_id": matrix_user_id(m),
             "nom": nom_affichable(m, self.context.get("request")) or m.email}
            for m in membres
        ]

    def _enfants_par_parent(self):
        """{id de parent: [ids d'enfants directs]} pour tout l'arbre, en UNE requête, mémorisé
        sur le sérialiseur.

        Le pont relit TOUS les salons toutes les 30 secondes. Une requête d'enfants par salon
        coûterait une centaine de requêtes par passage dès que l'arborescence complète a ses
        salons ; une seule les couvre tous.

        Avec `many=True`, DRF réutilise UNE instance de sérialiseur enfant pour tous les objets :
        mémoriser ici vaut donc pour toute la réponse. Même motif que la mémoire par requête du
        résolveur de zones, pour la même raison (voir core/zone_scoping.py)."""
        if not hasattr(self, '_cache_enfants'):
            enfants = {}
            for enfant_id, parent_id in Team.objects.exclude(
                equipe_parente_id=None
            ).values_list('id', 'equipe_parente_id'):
                enfants.setdefault(parent_id, []).append(enfant_id)
            self._cache_enfants = enfants
        return self._cache_enfants

    def _equipe_et_filles_directes(self, equipe_id):
        """L'équipe et ses filles DIRECTES, un seul niveau — la remontée « n-1 ».

        Pas de parcours récursif, donc pas de garde anti-cycle à prévoir ici : un seul niveau ne
        peut pas boucler. C'est un effet secondaire bienvenu de l'arbitrage du 11/11/2026, la
        version récursive demandant un ensemble de vus pour ne pas tourner indéfiniment dans le
        pont si un cycle était introduit à la main dans `equipe_parente`."""
        return [equipe_id, *self._enfants_par_parent().get(equipe_id, ())]

    def get_expulsion_activee(self, obj):
        from .models import PointOperationnel
        return not PointOperationnel.objects.filter(equipe=obj.equipe, type__code="CELLULE_CRISE").exists()


# Rôles permanents d'une institution (même ensemble que AuthService.isAdmin() côté frontend).
ROLES_PERMANENTS_INSTITUTION = [
    UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY, UserRole.ORGANIZED_RESCUE, UserRole.REGULATEUR,
]


class SalonMatrixInstitutionSerializer(serializers.ModelSerializer):
    """membres recalculé à chaque lecture selon le type de salon."""

    institution_nom = serializers.CharField(source='institution.nom', read_only=True)
    membres = serializers.SerializerMethodField()
    # DIFFUSION : qui a le droit d'y écrire, et donc qui le pont élève au niveau 50. Vide pour
    # un salon de discussion ordinaire, où tout le monde parle.
    redacteurs = serializers.SerializerMethodField()
    lecture_seule = serializers.SerializerMethodField()

    class Meta:
        model = SalonMatrixInstitution
        fields = ['id', 'institution', 'institution_nom', 'type', 'room_id', 'membres',
                  'redacteurs', 'lecture_seule', 'date_creation', 'derniere_synchronisation']
        read_only_fields = ['id', 'institution', 'type', 'date_creation']

    def get_membres(self, obj):
        from .matrix import matrix_user_id

        if obj.type == TypeSalonInstitution.PERMANENTS:
            queryset = obj.institution.utilisateurs.filter(is_active=True, type__in=ROLES_PERMANENTS_INSTITUTION)
        elif obj.type == TypeSalonInstitution.ANNONCES:
            # TOUT LE MONDE, et c'est la différence avec « Bénévoles mobilisés » : les membres
            # des équipes actives, mais aussi les adhérents que rien ne mobilise en ce moment.
            # Une annonce d'assemblée générale ou une consigne de sécurité ne s'adresse pas
            # qu'à ceux qui sont déjà engagés — c'est même l'inverse qui est utile.
            queryset = User.objects.filter(
                Q(teams__institution=obj.institution, teams__actif=True)
                | Q(institutions__institution=obj.institution, institutions__actif=True),
                is_active=True,
            ).distinct()
        else:
            # Union des membres de toutes les équipes ACTIVES de l'institution -- une équipe
            # désactivée (mission terminée) n'alimente plus ce salon, voir docstring du modèle.
            queryset = User.objects.filter(
                is_active=True, teams__institution=obj.institution, teams__actif=True,
            ).distinct()

        return [
            {"id": str(m.id), "matrix_user_id": matrix_user_id(m),
             "nom": nom_affichable(m, self.context.get("request")) or m.email}
            for m in queryset
        ]

    def get_lecture_seule(self, obj):
        return obj.type == TypeSalonInstitution.ANNONCES

    def get_redacteurs(self, obj):
        """Les identifiants Matrix du bureau, pour un salon de diffusion ; vide ailleurs.

        Calculé ici et non dans le pont, comme la composition des salons : le pont ne connaît
        ni les rattachements ni la notion de bureau, et c'est très bien ainsi — qui a le droit
        d'écrire à toute une association est une décision métier."""
        from .matrix import matrix_user_id

        if obj.type != TypeSalonInstitution.ANNONCES:
            return []
        bureau = User.objects.filter(
            is_active=True,
            institutions__institution=obj.institution,
            institutions__actif=True,
            institutions__membre_bureau=True,
        ).distinct()
        return [matrix_user_id(m) for m in bureau]


class LiaisonMeshtasticSerializer(serializers.ModelSerializer):
    """Liaison radio mesurée, orientée : `recepteur` a entendu `emetteur`. Lecture seule."""

    source_libelle = serializers.CharField(source='get_source_display', read_only=True)

    class Meta:
        model = LiaisonMeshtastic
        fields = ['id', 'emetteur', 'recepteur', 'source', 'source_libelle', 'snr', 'rssi',
                  'nombre', 'premier_vu', 'dernier_vu']


class ConfigurationNoeudMeshtasticSerializer(serializers.ModelSerializer):
    """Configuration relevée sur un nœud. Lecture seule : elle n'est écrite que par le rapport
    d'une tâche d'administration."""

    releve_par_nom = serializers.CharField(source='releve_par.nom', read_only=True, default=None)

    class Meta:
        model = ConfigurationNoeudMeshtastic
        fields = ['id', 'node_num', 'puissance_emission_dbm', 'region', 'modem_preset',
                  'hop_limit', 'role', 'firmware_version', 'hardware_model',
                  'releve_par', 'releve_par_nom', 'date_releve']
        read_only_fields = fields


class TacheAdminMeshtasticSerializer(serializers.ModelSerializer):
    """Tâche d'administration à distance. Le client ne choisit que la passerelle, la cible,
    l'opération et ses paramètres ; tout le reste est écrit par le serveur ou par le pont."""

    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    type_tache_libelle = serializers.CharField(source='get_type_tache_display', read_only=True)
    est_ecriture = serializers.BooleanField(read_only=True)
    # Méthode et non `source` direct : en zone DEMO l'adresse d'une personne réelle doit être
    # masquée comme partout ailleurs (les lectures d'administration y restent possibles).
    demande_par_email = serializers.SerializerMethodField()

    class Meta:
        model = TacheAdminMeshtastic
        fields = ['id', 'compagnon', 'compagnon_nom', 'node_num_cible', 'type_tache',
                  'type_tache_libelle', 'est_ecriture', 'parametres', 'statut', 'tentatives',
                  'reponse', 'erreur', 'demande_par', 'demande_par_email',
                  'date_creation', 'date_prise', 'date_reponse']
        read_only_fields = ['statut', 'tentatives', 'reponse', 'erreur', 'demande_par',
                            'date_creation', 'date_prise', 'date_reponse']

    def get_demande_par_email(self, obj):
        if obj.demande_par is None:
            return None
        request = self.context.get('request')
        if request is not None and get_active_environment(request) == Environment.DEMO \
                and not est_son_propre_compte(request, obj.demande_par):
            return mask_email(obj.demande_par.email)
        return obj.demande_par.email

    def validate(self, attrs):
        compagnon = attrs.get('compagnon')
        type_tache = attrs.get('type_tache')

        # Refus porté ici plutôt que découvert par le pont 30 s plus tard : une tâche posée sur
        # un companion MQTT n'aurait aucun exécutant. Voir meshtastic-bridge/admin_meshtastic.py :
        # l'administration suppose que le firmware d'un VRAI appareil chiffre le message.
        if compagnon is not None and compagnon.connexion_type not in (
            MeshtasticConnexionType.TCP, MeshtasticConnexionType.SERIE,
        ):
            raise serializers.ValidationError({
                "compagnon": "L'administration à distance passe par un appareil réel (TCP ou "
                             "série). Un companion MQTT ne peut pas administrer : c'est le "
                             "firmware de l'appareil qui chiffre le message d'administration.",
            })

        if type_tache in (TypeTacheAdminMeshtastic.LIRE_REGLAGES,
                          TypeTacheAdminMeshtastic.DEFINIR_REGLAGES):
            self._valider_reglages(type_tache, attrs.get('parametres') or {})

        if type_tache == TypeTacheAdminMeshtastic.DEFINIR_NOM:
            self._valider_nom(attrs.get('parametres') or {})

        self._valider_operations_du_19(type_tache, attrs)

        if type_tache == TypeTacheAdminMeshtastic.DEFINIR_PUISSANCE:
            parametres = attrs.get('parametres') or {}
            try:
                puissance = int(parametres['puissance_dbm'])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({
                    "parametres": "puissance_dbm (entier, en dBm) est requis pour cette opération.",
                })
            if not PUISSANCE_MIN_DBM <= puissance <= PUISSANCE_MAX_ABSOLUE_DBM:
                raise serializers.ValidationError({
                    "parametres": f"Puissance hors bornes : {puissance} dBm. Autorisé "
                                  f"{PUISSANCE_MIN_DBM}-{PUISSANCE_MAX_ABSOLUE_DBM} dBm.",
                })
            # Au-dessus du plafond de la bande française : possible, mais pas par inadvertance.
            # Même règle que les autres réglages réglementés (core/mesh_reglages.py).
            if puissance > PUISSANCE_MAX_DBM and not parametres.get('confirmation_reglementaire'):
                from .mesh_reglages import AVERTISSEMENT_FRANCE
                raise serializers.ValidationError({
                    "parametres": f"{puissance} dBm dépasse {PUISSANCE_MAX_DBM} dBm (500 mW), le "
                                  "plafond que le firmware applique à la bande 869,4-869,65 MHz. "
                                  "C'est possible — certaines régions du firmware l'autorisent, "
                                  "et le plafond ne s'applique pas à un propriétaire marqué "
                                  "« licencié » — mais il faut le confirmer explicitement "
                                  "(`confirmation_reglementaire: true`). " + AVERTISSEMENT_FRANCE,
                })

        return attrs

    @staticmethod
    def _valider_reglages(type_tache, parametres):
        """Section et valeurs validées ICI, avant que quoi que ce soit ne traverse la radio.

        Django est le seul point par lequel une demande peut entrer : refuser tout de suite avec
        un message lisible vaut mieux que laisser l'exploitant attendre trente secondes un échec
        rapporté par le pont. Voir core/mesh_reglages.py pour la liste blanche des champs."""
        from .mesh_reglages import SECTIONS, ReglageInvalide, valider_reglages

        section = parametres.get('section')
        if section not in SECTIONS:
            raise serializers.ValidationError({
                "parametres": f"section attendue parmi : {', '.join(sorted(SECTIONS))}.",
            })
        if type_tache == TypeTacheAdminMeshtastic.LIRE_REGLAGES:
            return
        try:
            valider_reglages(
                section, parametres.get('valeurs'),
                # Les réglages qui décident de la bande, de la puissance ou de l'occupation du
                # temps d'antenne sont modifiables, mais pas par inadvertance : la confirmation
                # reste dans les paramètres de la tâche, donc au journal d'audit.
                confirmation_reglementaire=bool(parametres.get('confirmation_reglementaire')),
            )
        except ReglageInvalide as erreur:
            raise serializers.ValidationError({"parametres": str(erreur)}) from erreur

    @staticmethod
    def _valider_operations_du_19(type_tache, attrs):
        """Opérations ajoutées le 19/11/2026 : forme des paramètres, refusée ici plutôt que par
        un aller-retour radio."""
        T = TypeTacheAdminMeshtastic
        parametres = attrs.get('parametres') or {}
        if type_tache in TACHES_ADMIN_SUR_UN_NOEUD:
            try:
                cible = int(parametres['node_num'])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({"parametres": "node_num (numéro du nœud visé) est requis."})
            if not 0 < cible < 0xFFFFFFFF:
                raise serializers.ValidationError({"parametres": "node_num hors bornes."})
        elif type_tache == T.DEFINIR_MESSAGES_PREDEF:
            texte = str(parametres.get('messages') or '').strip()
            # Le firmware range ces messages dans un champ de 200 octets, séparés par « | ».
            if not texte or len(texte.encode('utf-8')) > 200:
                raise serializers.ValidationError({"parametres": (
                    "messages requis : 200 octets au plus, séparés par « | » (ex. « Besoin d'aide|"
                    "Tout va bien|Évacué »).")})
        elif type_tache == T.POSITION_FIXE:
            try:
                lat, lon = float(parametres['latitude']), float(parametres['longitude'])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({"parametres": "latitude et longitude sont requises."})
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError({"parametres": "Position hors du globe."})
        elif type_tache == T.VIDER_BASE_NOEUDS and parametres.get('confirme') is not True:
            raise serializers.ValidationError({"parametres": (
                "Confirmation requise (confirme: true) : le nœud oublie tous les nœuds connus, "
                "leurs clés publiques comprises, et devra les réapprendre.")})
        elif type_tache == T.TRACEROUTE and not attrs.get('node_num_cible'):
            raise serializers.ValidationError({"node_num_cible": "Le nœud vers lequel tracer la route est requis."})

    @staticmethod
    def _valider_nom(parametres):
        """Longueurs mesurées en OCTETS : c'est la limite du firmware, et un nom court de quatre
        lettres accentuées la dépasse déjà."""
        nom_long = parametres.get('nom_long')
        nom_court = parametres.get('nom_court')
        if not nom_long and not nom_court:
            raise serializers.ValidationError({
                "parametres": "nom_long et/ou nom_court sont requis.",
            })
        for valeur, maxi, libelle in (
            (nom_long, NOM_LONG_MAX_OCTETS, "Le nom long"),
            (nom_court, NOM_COURT_MAX_OCTETS, "Le nom court"),
        ):
            if valeur is None:
                continue
            octets = len(str(valeur).encode('utf-8'))
            if octets > maxi:
                raise serializers.ValidationError({
                    "parametres": f"{libelle} dépasse {maxi} octets (« {valeur} » en fait "
                                  f"{octets} : les accents et émojis comptent double ou plus).",
                })


class CalibrationRadioSerializer(serializers.ModelSerializer):
    """Écart mesuré entre le modèle de propagation et les liaisons réelles. Lecture seule : une
    calibration se calcule, elle ne se saisit pas."""

    class Meta:
        model = CalibrationRadio
        fields = ['id', 'preset', 'liaisons_retenues', 'ecart_median_db',
                  'perte_environnement_db', 'exemples', 'date_calcul']
        read_only_fields = fields


class CouvertureRadioSiteSerializer(serializers.ModelSerializer):
    """Couverture calculée d'un site.

    `points` est volontairement ABSENT : une couverture en porte quelques milliers, soit des
    centaines de kilooctets par site. Ils ne servent qu'à la carte, et sont servis par l'action
    `geojson` à la demande."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    nombre_points = serializers.SerializerMethodField()

    class Meta:
        model = CouvertureRadioSite
        fields = ['id', 'nom', 'latitude', 'longitude', 'node_num', 'hauteur_antenne_m',
                  'hauteur_cible_m', 'preset', 'puissance_dbm', 'rayon_max_km', 'nb_rayons',
                  'pas_m', 'perte_environnement_db', 'calibre', 'surface_estimee_km2',
                  'points_sans_altitude', 'nombre_points', 'statut', 'erreur',
                  'date_lancement', 'date_calcul', 'publique']
        read_only_fields = fields

    def get_latitude(self, obj):
        return round(obj.location.y, 6) if obj.location else None

    def get_longitude(self, obj):
        return round(obj.location.x, 6) if obj.location else None

    def get_nombre_points(self, obj):
        return len(obj.points or [])


class CompteMqttSerializer(serializers.ModelSerializer):
    """Compte du broker MQTT. Le mot de passe n'est jamais renvoyé par la liste : il s'affiche à
    la demande, par une action dédiée et journalisée (CompteMqttViewSet.mot_de_passe) -- un
    administrateur doit pouvoir le relire pour configurer une passerelle sur un toit, mais pas en
    laissant le secret traîner dans chaque réponse de liste."""

    role_libelle = serializers.CharField(source='get_role_display', read_only=True)

    class Meta:
        model = CompteMqtt
        fields = [
            'id', 'nom', 'role', 'role_libelle', 'racine_topic', 'mot_de_passe', 'description',
            'infrastructure', 'actif', 'date_creation', 'modifie_le',
        ]
        read_only_fields = ['infrastructure', 'date_creation', 'modifie_le']
        extra_kwargs = {
            # required=False : à la création on en génère un si l'appelant n'en fournit pas.
            'mot_de_passe': {'write_only': True, 'required': False},
        }

    def validate_nom(self, valeur):
        from .mqtt_comptes import NomDeCompteInvalide, valider_nom
        try:
            return valider_nom(valeur)
        except NomDeCompteInvalide as exc:
            raise serializers.ValidationError(str(exc))

    def validate_racine_topic(self, valeur):
        """Une racine de topic finit dans le fichier de droits : on refuse tout ce qui pourrait y
        être interprété, et surtout les jokers MQTT — `#` comme racine donnerait accès à tout."""
        racine = (valeur or "").strip().strip('/')
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9/_-]{0,98}$", racine):
            raise serializers.ValidationError(
                "Racine de topic invalide : lettres, chiffres, tiret, souligné et « / », sans "
                "joker (« # » ou « + »)."
            )
        return racine


class CanalMeshCoreSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)
    provisionne = serializers.SerializerMethodField()

    class Meta:
        model = CanalMeshCore
        fields = "__all__"
        extra_kwargs = {'cle_partagee_hex': {'write_only': True, 'required': False}}

    def get_provisionne(self, obj):
        return obj.provisions.exists()

    def validate(self, attrs):
        # Canal public « #nom » : clé dérivée du nom, nécessaire au provisionnement par le pont.
        nom = attrs.get('nom', getattr(self.instance, 'nom', ''))
        deja_une_cle = attrs.get('cle_partagee_hex') or (self.instance and self.instance.cle_partagee_hex)
        if nom.startswith('#') and not deja_une_cle:
            cle = CanalMeshCore.derive_cle_publique(nom)
            attrs['cle_partagee_hex'] = cle
            # Nommer un canal public permet de nettoyer les canaux détectés de même chan_hash, dans
            # tout l'environnement.
            request = self.context.get('request')
            if request is not None:
                chan_hash = CanalMeshCore.chan_hash_pour_secret(cle)
                CanalMeshCoreDetecte.objects.filter(
                    chan_hash=chan_hash, environment=get_active_environment(request),
                ).delete()
        elif not nom.startswith('#') and not deja_une_cle:
            raise serializers.ValidationError({
                'cle_partagee_hex': "Requis pour un canal privé (seul un nom préfixé « # » a une clé publique dérivable).",
            })
        return attrs


class ContactMeshCoreSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    # Déjà utilisé ailleurs (NoeudMeshUtilisateur) pour indiquer qu'un contact est déjà associé
    # à un compte — évite un aller-retour supplémentaire côté frontend pour filtrer la liste.
    deja_associe = serializers.SerializerMethodField()

    class Meta:
        model = ContactMeshCore
        fields = "__all__"

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_deja_associe(self, obj):
        return NoeudMeshUtilisateur.objects.filter(pubkey_hex=obj.pubkey_hex).exists()


class CompagnonMeshtasticSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    # Dérivée de x25519_private_key_hex, jamais l'inverse — à communiquer au correspondant pour
    # qu'il puisse nous envoyer un DM chiffré par clé publique en retour (voir crypto.py).
    x25519_public_key_hex = serializers.CharField(read_only=True)

    class Meta:
        model = CompagnonMeshtastic
        # x25519_private_key_hex exclue : jamais exposée par l'API.
        exclude = ['x25519_private_key_hex', 'correspondances_canaux']
        extra_kwargs = {'mqtt_password': {'write_only': True}}

    # Segments que le pont ajoute lui-même pour s'abonner : `<racine>/2/e/#`. Les voir dans la
    # racine est une erreur de saisie et non une racine exotique -- aucun broker Meshtastic
    # n'a de racine qui contienne le numéro de version du protocole.
    _SUFFIXES_D_ABONNEMENT = ('/#', '/2/e', '/2/e/#')

    def validate_topic_racine_emission(self, valeur):
        """Même normalisation que la racine d'écoute ; vide = on publie sur la seule racine."""
        return self.validate_topic_racine(valeur) if (valeur or '').strip() else ''

    def validate_topic_racine(self, valeur):
        """Normalise la racine de topic, et refuse ce qui ne se devine pas.

        Pourquoi ce n'est pas un simple champ texte (constaté le 10/11/2026) : toute la
        documentation des réseaux Meshtastic montre le **chemin d'abonnement complet**
        (`msh/EU_868/2/e/#`), alors que ce champ attend la **racine seule** -- le pont ajoute
        `/2/e/#`. Coller le chemin complet donnait `msh/EU_868/2/e/#/2/e/#`, qui ne correspond
        à rien, et le symptôme était une connexion réussie sans jamais un paquet.

        On normalise plutôt que d'alerter parce que l'intention est sans ambiguïté : une racine
        qui finit par le suffixe d'abonnement est toujours un copier-coller. En revanche un
        joker AILLEURS n'est pas rattrapable par devinette, donc refusé avec la raison."""
        valeur = (valeur or '').strip().strip('/')
        change = True
        while change:
            change = False
            for suffixe in self._SUFFIXES_D_ABONNEMENT:
                if valeur.endswith(suffixe):
                    valeur = valeur[: -len(suffixe)].rstrip('/')
                    change = True
        if not valeur:
            raise serializers.ValidationError(
                "Racine de topic requise (ex. « msh/EU_868 », ou « Traitement/msh/EU_868 » "
                "pour Gaulix). Le pont ajoute lui-même « /2/e/# »."
            )
        if '#' in valeur or '+' in valeur:
            raise serializers.ValidationError(
                "Une racine de topic ne contient pas de joker (« # » ou « + ») : donnez le "
                "préfixe seul, le pont ajoute « /2/e/# »."
            )
        return valeur


class CanalMeshtasticSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True, default=None)
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True, default=None)
    # Vrai quand la clé est connue de tous : vide (aucun chiffrement) ou sur UN octet — la forme
    # courte des clés par défaut de Meshtastic (`01` à `0a`). Sert à afficher l'avertissement
    # « non chiffré » partout où l'on écrit sur ce canal (règle du 14/11/2026). Dit seulement SI
    # la clé est publique, jamais laquelle : psk_hex reste en écriture seule.
    cle_publique = serializers.SerializerMethodField()

    class Meta:
        model = CanalMeshtastic
        fields = "__all__"
        extra_kwargs = {'psk_hex': {'write_only': True}}

    def get_cle_publique(self, canal):
        return len((canal.psk_hex or '').strip()) <= 2

    def validate_nom(self, nom):
        # Limite du firmware Meshtastic, voir views.MESHTASTIC_NOM_CANAL_MAX_OCTETS.
        if len(nom.encode('utf-8')) > 11:
            raise serializers.ValidationError("11 octets au plus : c'est la limite des radios Meshtastic.")
        return nom


class ContactMeshtasticSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    deja_associe = serializers.SerializerMethodField()

    class Meta:
        model = ContactMeshtastic
        fields = "__all__"

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_deja_associe(self, obj):
        # Une seule requête pour toute la liste, mémorisée dans le contexte : le tableau
        # d'administration affiche désormais TOUS les nœuds détectés, et un `.exists()` par
        # ligne faisait autant de requêtes que de nœuds du réseau.
        associes = self.context.get('_node_nums_associes')
        if associes is None:
            associes = set(NoeudUtilisateurMeshtastic.objects.values_list('node_num', flat=True))
            self.context['_node_nums_associes'] = associes
        return obj.node_num in associes


class NoeudUtilisateurMeshtasticSerializer(serializers.ModelSerializer):
    utilisateur_nom = serializers.SerializerMethodField()

    class Meta:
        model = NoeudUtilisateurMeshtastic
        fields = "__all__"
        # La preuve de détention ne s'écrit pas : elle se fait (core/preuve_noeud.py).
        read_only_fields = ("prouve_le", "methode_preuve")

    def get_utilisateur_nom(self, obj):
        return nom_affichable(obj.utilisateur, self.context.get("request")) or obj.utilisateur.email


class MessageMeshtasticLogSerializer(serializers.ModelSerializer):
    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    expediteur_nom = serializers.SerializerMethodField()
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)

    class Meta:
        model = MessageMeshtasticLog
        fields = "__all__"
        read_only_fields = ['expediteur', 'equipe']

    def get_expediteur_nom(self, obj):
        if not obj.expediteur_id:
            return None
        return nom_affichable(obj.expediteur, self.context.get("request")) or obj.expediteur.email


class MessageCanalMeshtasticSerializer(serializers.ModelSerializer):
    canal_nom = serializers.CharField(source='canal.nom', read_only=True)
    expediteur_nom = serializers.SerializerMethodField()
    # Nom annoncé par le nœud (distinct du compte affecté, expediteur_nom).
    node_nom = serializers.SerializerMethodField()

    class Meta:
        model = MessageCanalMeshtastic
        fields = "__all__"
        read_only_fields = ['expediteur']

    def get_expediteur_nom(self, obj):
        if not obj.expediteur_id:
            return None
        return nom_affichable(obj.expediteur, self.context.get("request")) or obj.expediteur.email

    def get_node_nom(self, obj):
        if obj.contact_node_num is None:
            return None
        contact = (
            ContactMeshtastic.objects.filter(node_num=obj.contact_node_num)
            .order_by('-date_synchronisation')
            .first()
        )
        if not contact:
            return None
        return contact.long_name or contact.short_name or None


class MessageCanalMeshCoreSerializer(serializers.ModelSerializer):
    canal_nom = serializers.CharField(source='canal.nom', read_only=True)
    expediteur_nom = serializers.SerializerMethodField()
    #: Identité radio du message (« horodatage:empreinte »), donnée par le pont ; jamais rendue,
    #: gardée en HMAC dans `empreinte_radio` (voir MessageCanalMeshCoreViewSet.create).
    cle_radio = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=64)

    class Meta:
        model = MessageCanalMeshCore
        exclude = ['empreinte_radio', 'empreintes_paquets']
        # Modifiables par le PATCH du pont (même piège que MessageMeshLogSerializer). L'écho
        # (03/12/2026) ne s'écrit que par les trames entendues (core/echos_meshcore.py).
        read_only_fields = ['expediteur', 'echo_le', 'echo_sauts', 'echo_relais', 'references_radio', 'accuses']

    def get_expediteur_nom(self, obj):
        if not obj.expediteur_id:
            return None
        return nom_affichable(obj.expediteur, self.context.get("request")) or obj.expediteur.email


class VersionSatelliteSerializer(serializers.ModelSerializer):
    """Une version signée. La signature est rendue : elle n'a rien de secret, et pouvoir la
    relire permet de la vérifier ailleurs."""

    publiee_par_nom = serializers.SerializerMethodField()

    class Meta:
        model = VersionSatellite
        fields = ['id', 'commit', 'libelle', 'signature', 'date_publication', 'retiree',
                  'publiee_par_nom']
        read_only_fields = fields

    def get_publiee_par_nom(self, obj):
        if obj.publiee_par is None:
            return None
        return nom_affichable(obj.publiee_par, self.context.get('request'))


class MiseAJourSatelliteSerializer(serializers.ModelSerializer):
    """Un ordre de mise à jour. Le journal n'est joint que sur demande (`avec_journal`) : il
    peut faire quarante mille caractères, et la liste des satellites n'en a pas l'usage."""

    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)
    # `default=None` : un diagnostic ou un redémarrage n'a pas de version.
    commit = serializers.CharField(source='version.commit', read_only=True, default=None)
    version_libelle = serializers.CharField(source='version.libelle', read_only=True, default=None)
    action_libelle = serializers.CharField(source='get_action_display', read_only=True)
    demandee_par_nom = serializers.SerializerMethodField()
    journal = serializers.SerializerMethodField()

    class Meta:
        model = MiseAJourSatellite
        fields = ['id', 'action', 'action_libelle', 'statut', 'statut_libelle', 'commit', 'version_libelle', 'etape',
                  'date_demande', 'date_debut', 'date_fin', 'version_avant', 'malgre_crise',
                  'demandee_par_nom', 'journal']
        read_only_fields = fields

    def get_demandee_par_nom(self, obj):
        if obj.demandee_par is None:
            return None
        return nom_affichable(obj.demandee_par, self.context.get('request'))

    def get_journal(self, obj):
        return obj.journal if self.context.get('avec_journal') else None


class SatelliteSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source='institution.nom', read_only=True)
    profil_libelle = serializers.CharField(source='get_profil_display', read_only=True)
    statut_enrolement_libelle = serializers.CharField(source='get_statut_enrolement_display', read_only=True)
    etat = serializers.SerializerMethodField()
    etat_version = serializers.SerializerMethodField()
    agent_present = serializers.SerializerMethodField()
    mise_a_jour = serializers.SerializerMethodField()

    class Meta:
        model = Satellite
        # Jamais le hash du secret de récupération des identifiants ; compte_service posé
        # seulement par SatelliteViewSet.valider.
        exclude = ['secret_recuperation_hash']
        # `actions_agent` : ce que l'agent annonce savoir faire. Lu par l'écran, écrit par le
        # seul passage de l'agent.
        # `valide_par…` : posés par `valider` et `confirmer` seulement (23/12/2026). Inscriptible,
        # un simple PATCH de l'institution valait confirmation de l'administrateur, donc l'envoi
        # des empreintes de mots de passe au satellite.
        read_only_fields = ['statut_enrolement', 'compte_service', 'dernier_contact',
                            'agent_mise_a_jour_vu', 'version_logicielle', 'actions_agent',
                            'eteint_le', 'eteint_par', 'valide_par', 'valide_par_administrateur']

    def get_etat(self, obj):
        # Dérivé de dernier_contact et des seuils SATELLITE_* ; None avant le premier contact.
        # ETEINT : éteint volontairement (eteint_le), son silence n'est pas une panne.
        if obj.eteint_le is not None:
            return "ETEINT"
        if obj.dernier_contact is None:
            return None
        silence_minutes = (timezone.now() - obj.dernier_contact).total_seconds() / 60
        if silence_minutes > settings.SATELLITE_SEUIL_PERDU_MINUTES:
            return "PERDU"
        if silence_minutes > settings.SATELLITE_SEUIL_INACTIF_MINUTES:
            return "INACTIF"
        return "ACTIF"

    def get_etat_version(self, obj):
        """À jour ou en retard sur la dernière version signée (voir mises_a_jour_satellites)."""
        from .mises_a_jour_satellites import etat_version

        return etat_version(obj)

    def get_agent_present(self, obj):
        """Faux = ce satellite ne peut pas être mis à jour d'ici : pas d'agent en service."""
        from .mises_a_jour_satellites import agent_present

        return agent_present(obj)

    def get_mise_a_jour(self, obj):
        """Le dernier ordre de mise à jour, ouvert ou terminé — sans son journal."""
        from .mises_a_jour_satellites import rafraichir

        rafraichir(obj)
        ordre = obj.mises_a_jour.select_related('version', 'demandee_par').first()
        if ordre is None:
            return None
        return MiseAJourSatelliteSerializer(ordre, context=self.context).data


class JetonEnrolementSatelliteSerializer(serializers.ModelSerializer):
    # Pour que la page dise, à côté du jeton, à qui le satellite appartiendra.
    institution_nom = serializers.CharField(source='institution.nom', read_only=True)

    class Meta:
        model = JetonEnrolementSatellite
        fields = ['id', 'institution', 'institution_nom', 'jeton', 'profil', 'expiration', 'utilise', 'date_creation']
        read_only_fields = fields


class ConflitSynchronisationSerializer(serializers.ModelSerializer):
    satellite_nom = serializers.CharField(source='satellite.nom', read_only=True)
    modele_libelle = serializers.CharField(source='get_modele_display', read_only=True)

    class Meta:
        model = ConflitSynchronisation
        fields = "__all__"
        # Jamais écrit directement — uniquement créé par SatelliteViewSet.synchroniser et
        # tranché via ConflitSynchronisationViewSet.resoudre (voir leurs docstrings).
        read_only_fields = [
            'satellite', 'modele', 'objet_id', 'payload_local', 'etat_central_au_conflit',
            'statut', 'resolu_le', 'resolu_par',
        ]


class HabitationCommentaireSerializer(serializers.ModelSerializer):

    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = HabitationCommentaire
        fields = "__all__"
        extra_kwargs = {'auteur': {'read_only': True}}

    def get_auteur_nom(self, obj):
        if not obj.auteur:
            return "Inconnu"
        return nom_affichable(obj.auteur, self.context.get("request")) or obj.auteur.username


class HabitationHistoriqueSerializer(serializers.ModelSerializer):

    auteur_nom = serializers.SerializerMethodField()

    class Meta:
        model = HabitationHistorique
        fields = "__all__"

    def get_auteur_nom(self, obj):
        if not obj.auteur:
            return "Système"
        return nom_affichable(obj.auteur, self.context.get("request")) or obj.auteur.username


class HabitationSerializer(serializers.ModelSerializer):
    """latitude/longitude séparées, comme PointOperationnelSerializer."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    zone_nom = serializers.CharField(source="zone.nom", read_only=True, default=None)
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    type_bien_nom = serializers.CharField(source="type_bien.nom", read_only=True, default=None)
    nb_rattachements_en_attente = serializers.SerializerMethodField()
    peut_gerer = serializers.SerializerMethodField()

    class Meta:
        model = Habitation
        fields = "__all__"
        read_only_fields = ['evalue_par', 'date_derniere_evaluation', 'date_creation', 'modifie_le', 'fusionne_dans']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_nb_rattachements_en_attente(self, obj):
        # Compté par la liste en une requête (HabitationViewSet.get_queryset) ; sinon ici.
        deja = getattr(obj, "nb_en_attente", None)
        if deja is not None:
            return deja
        return obj.rattachements.filter(statut=StatutRattachementHabitation.EN_ATTENTE).count()

    def get_peut_gerer(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        from .habitations import institution_accede_commune
        # Une fois par commune et par crise, pas par ligne (22/12/2026).
        connus = self.context.setdefault('_peut_gerer_habitations', {})
        cle = (obj.commune_code, obj.crise_id)
        if cle not in connus:
            connus[cle] = institution_accede_commune(request, obj.commune_code, crise=obj.crise)
        return connus[cle]

    #: Ce qui dit à un inconnu quel logement est vide ou habité (22/12/2026). L'adresse et l'état
    #: restent publics : la carte et la demande de rattachement en ont besoin.
    CHAMPS_NON_PUBLICS = ('personne_sur_place', 'a_reloger', 'dangers', 'valeur_estimee', 'valeur_source',
                          'surface_habitable_totale', 'surface_habitable_impactee',
                          'surface_non_habitable_totale', 'surface_non_habitable_impactee')

    def _voit_le_detail(self, obj):
        request = self.context.get('request')
        if request is None:   # usage interne (rapports, tâches)
            return True
        if not request.user.is_authenticated:
            return False
        if effective_role_or_none(request) in INSTITUTIONAL_TYPES:
            return True
        # Le propriétaire ou locataire dont le rattachement est accepté ; lu une fois par requête.
        if not hasattr(request, '_habitations_rattachees'):
            request._habitations_rattachees = set(RattachementHabitation.objects.filter(
                utilisateur=request.user, statut='ACCEPTE').values_list('habitation_id', flat=True))
        return obj.pk in request._habitations_rattachees

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._voit_le_detail(instance):
            for champ in self.CHAMPS_NON_PUBLICS:
                if champ in data:
                    data[champ] = [] if champ == 'dangers' else None
        return data

    def create(self, validated_data):
        latitude = self.initial_data.get('latitude')
        longitude = self.initial_data.get('longitude')
        if latitude is not None and longitude is not None:
            from django.contrib.gis.geos import Point
            validated_data['location'] = Point(float(longitude), float(latitude), srid=4326)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        latitude = self.initial_data.get('latitude')
        longitude = self.initial_data.get('longitude')
        if latitude is not None and longitude is not None:
            from django.contrib.gis.geos import Point
            validated_data['location'] = Point(float(longitude), float(latitude), srid=4326)
        return super().update(instance, validated_data)


class BienSinistreSerializer(serializers.ModelSerializer):
    """Un bien sinistré autre qu'une habitation. latitude/longitude séparées, comme Habitation."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    cree_par_nom = serializers.SerializerMethodField()
    nb_photos = serializers.SerializerMethodField()

    class Meta:
        model = BienSinistre
        exclude = ["location"]
        read_only_fields = ['institution', 'commune_code', 'cree_par', 'rapport_envoye_le', 'date_creation', 'modifie_le']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_cree_par_nom(self, obj):
        return (nom_affichable(obj.cree_par, self.context.get("request")) or obj.cree_par.username) if obj.cree_par else None

    def get_nb_photos(self, obj):
        return obj.documents.count()

    def validate_proprietaire_email(self, valeur):
        valeur = (valeur or "").strip()
        if valeur:
            from django.core.validators import validate_email
            validate_email(valeur)
        return valeur

    def validate(self, donnees):
        # Pas de cause sans dégât constaté : même règle que pour une habitation.
        statut = donnees.get("statut_evaluation", getattr(self.instance, "statut_evaluation", None))
        if statut not in StatutEvaluationHabitation.avec_degats():
            donnees["nature_degats"] = ""
        return donnees

    def _position(self, validated_data):
        latitude, longitude = self.initial_data.get('latitude'), self.initial_data.get('longitude')
        if latitude not in (None, "") and longitude not in (None, ""):
            from django.contrib.gis.geos import Point
            try:
                validated_data['location'] = Point(float(longitude), float(latitude), srid=4326)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError({"latitude": "Position illisible."}) from exc

    def create(self, validated_data):
        self._position(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._position(validated_data)
        return super().update(instance, validated_data)


class RattachementHabitationSerializer(serializers.ModelSerializer):

    habitation_adresse = serializers.CharField(source="habitation.adresse", read_only=True)
    traite_par_nom = serializers.SerializerMethodField()
    a_justificatif = serializers.SerializerMethodField()

    class Meta:
        model = RattachementHabitation
        fields = "__all__"
        read_only_fields = [
            'utilisateur', 'statut', 'traite_par', 'date_traitement', 'motif_refus', 'date_demande',
        ]
        # justificatif seulement via preview (contrôle d'accès). Index aveugle jamais exposé.
        #
        # `prenom_demandeur` est `blank=True` EN BASE pour les lignes antérieures au 11/11/2026,
        # mais exigé par l'API : une nouvelle demande identifie son auteur par un prénom et un
        # nom, et non par une chaîne qu'il faudra deviner où couper.
        extra_kwargs = {
            'justificatif': {'write_only': True},
            'email_demandeur_bidx': {'read_only': True},
            'prenom_demandeur': {'required': True, 'allow_blank': False},
        }

    def get_traite_par_nom(self, obj):
        if not obj.traite_par:
            return None
        return nom_affichable(obj.traite_par, self.context.get("request")) or obj.traite_par.username

    def get_a_justificatif(self, obj):
        return bool(obj.justificatif)


class PieceIdentiteReserveSerializer(SansIndexAveugleMixin, serializers.ModelSerializer):
    """utilisateur forcé à request.user par la vue. Permis en write_only, téléchargés déchiffrés
    via les actions dédiées après contrôle d'accès."""

    a_recto = serializers.SerializerMethodField()
    a_verso = serializers.SerializerMethodField()
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    verifie_par_nom = serializers.SerializerMethodField()
    conservation = serializers.SerializerMethodField()

    class Meta:
        model = PieceIdentiteReserve
        fields = ['id', 'utilisateur', 'permis_recto', 'permis_verso', 'a_recto', 'a_verso',
                  'date_depot', 'statut', 'statut_libelle', 'verifie_par', 'verifie_par_nom',
                  'verifie_le', 'valable_jusqu_au', 'motif_refus', 'piece_detruite_le',
                  'conservation']
        # Le STATUT ne se pose pas par PATCH, comme pour QualificationMembre : sans cela, le
        # candidat validerait son propre permis. Il ne bouge que par `verifier` / `refuser`.
        read_only_fields = ['utilisateur', 'date_depot', 'statut', 'verifie_par', 'verifie_le',
                            'motif_refus', 'piece_detruite_le']
        extra_kwargs = {
            'permis_recto': {'write_only': True, 'required': False},
            'permis_verso': {'write_only': True, 'required': False},
        }

    def get_a_recto(self, obj):
        return bool(obj.permis_recto)

    def get_a_verso(self, obj):
        return bool(obj.permis_verso)

    def get_verifie_par_nom(self, obj):
        if not obj.verifie_par:
            return None
        return (nom_affichable(obj.verifie_par, self.context.get("request"))
                or obj.verifie_par.email)

    def get_conservation(self, obj):
        """Toujours le régime du permis de conduire : c'est la seule pièce que ce modèle
        porte, et c'est l'exemple même du « vérifier puis détruire »."""
        from .conservation_pieces import JOURS_AVANT_PURGE_NON_VALIDEE, piece

        return {**piece("PERMIS"),
                "jours_avant_purge_non_validee": JOURS_AVANT_PURGE_NON_VALIDEE}


class ModuleDegatsCriseSerializer(serializers.ModelSerializer):

    institution_nom = serializers.CharField(source="institution.nom", read_only=True)
    zone_nom = serializers.CharField(source="zone.nom", read_only=True, default=None)
    crise_nom = serializers.CharField(source="crise.name", read_only=True)

    class Meta:
        model = ModuleDegatsCrise
        fields = "__all__"
        read_only_fields = ['institution', 'active_par', 'date_activation', 'date_desactivation']


class SiteSensibleSerializer(serializers.ModelSerializer):
    """Une fiche partagée, vue par UNE collectivité.

    La fiche (nom, adresse, coordonnées, attributs) est commune à toutes les collectivités du
    territoire : si la mairie la corrige, le département en profite. Ce que la collectivité
    connectée en fait — sa décision, son commentaire, sa convention, son point opérationnel —
    vient de son `SuiviSiteSensible` et est écrit là. L'API garde volontairement la même forme
    qu'avant cette séparation : `statut`, `commentaire` et les champs de convention se lisent et
    s'écrivent comme s'ils étaient sur la fiche.

    Les champs que la source alimente (`source`, `source_id`, `attributs`, `date_source`) restent
    en lecture seule : un agent corrige le nom, l'adresse, l'effectif, le statut et le
    commentaire — jamais la provenance, seule chose qui permette de savoir d'où sort la fiche et
    de ré-importer sans dupliquer."""

    source_libelle = serializers.CharField(source="get_source_display", read_only=True)
    categorie_libelle = serializers.CharField(source="get_categorie_display", read_only=True)
    echelon_libelle = serializers.CharField(source="get_echelon_competence_display",
                                            read_only=True)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    adresse_masquee = serializers.BooleanField(source="personne_physique", read_only=True)

    # ── Le suivi de MA collectivité, présenté à plat ────────────────────────────────────────
    statut = serializers.ChoiceField(choices=StatutSiteSensible.choices, required=False)
    statut_libelle = serializers.SerializerMethodField()
    commentaire = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    convention_existe = serializers.BooleanField(required=False)
    convention_numero = serializers.CharField(required=False, allow_blank=True, allow_null=True,
                                              max_length=100)
    convention_date_signature = serializers.DateField(required=False, allow_null=True)
    convention_echeance = serializers.DateField(required=False, allow_null=True)
    # Chiffré au repos, préfixe bloqué par nginx : une URL /media/ ne servirait à rien. Le
    # téléchargement passe par l'action dédiée, qui trace.
    convention_document = serializers.FileField(required=False, allow_null=True, write_only=True,
                                                validators=[validate_convention_file])
    a_convention_document = serializers.SerializerMethodField()
    point_operationnel = serializers.SerializerMethodField()
    valide_par_nom = serializers.SerializerMethodField()
    decisions_autres = serializers.SerializerMethodField()

    CHAMPS_SUIVI = (
        "statut", "commentaire", "convention_existe", "convention_numero",
        "convention_date_signature", "convention_echeance", "convention_document",
    )
    # Ce qu'un agent corrige sur la fiche COMMUNE : sa correction profite aux autres
    # collectivités, et doit survivre au prochain ré-import (voir SiteSensible.corrige_le).
    CHAMPS_CORRIGEABLES = ("nom", "adresse", "effectif_estime", "categorie",
                           "echelon_competence", "est_enjeu", "est_ressource")

    class Meta:
        model = SiteSensible
        # `exclude` et non `fields = "__all__"` : `donnees_personnelles` (coordonnées d'un
        # domicile, chiffrées) ne doit JAMAIS sortir par la liste. Elles ne s'obtiennent que par
        # l'action `devoiler`, qui laisse une trace en main courante.
        exclude = ['donnees_personnelles']
        read_only_fields = [
            'institution_origine', 'environment', 'source', 'source_id', 'attributs',
            'date_source', 'date_import', 'modifie_le', 'commune_code', 'commune_nom',
            'corrige_par', 'corrige_le',
            # Fait de la source, pas appréciation d'un agent : c'est lui qui déclenche le
            # masquage, on ne le laisse pas désactiver par une requête.
            'personne_physique',
        ]

    # ── Accès au suivi ──────────────────────────────────────────────────────────────────────
    def _mon_institution(self):
        return self.context.get('institution')

    def _mon_suivi(self, obj):
        """Le suivi de la collectivité connectée. `mon_suivi` est posé par la vue via un
        Prefetch : sans lui, une liste de 945 fiches ferait 945 requêtes."""
        prefetche = getattr(obj, 'mon_suivi', None)
        if prefetche is not None:
            return prefetche[0] if prefetche else None
        institution = self._mon_institution()
        if institution is None:
            return None
        return obj.suivis.filter(institution=institution).first()

    def to_representation(self, instance):
        """Pose les valeurs du suivi, et masque ce qui relève d'une personne.

        Une personne en nom propre est recensée chez elle : ni son adresse ni ses coordonnées ne
        sortent avec la liste. L'agent voit qu'il y a quelque chose à dévoiler, et ce dévoilement
        est un appel serveur tracé — si le navigateur avait déjà la donnée, la trace mentirait."""
        donnees = super().to_representation(instance)
        suivi = self._mon_suivi(instance)
        donnees['statut'] = suivi.statut if suivi else StatutSiteSensible.PROPOSE
        donnees['commentaire'] = suivi.commentaire if suivi else None
        donnees['convention_existe'] = bool(suivi and suivi.convention_existe)
        donnees['convention_numero'] = suivi.convention_numero if suivi else None
        donnees['convention_date_signature'] = (
            suivi.convention_date_signature.isoformat()
            if suivi and suivi.convention_date_signature else None
        )
        donnees['convention_echeance'] = (
            suivi.convention_echeance.isoformat()
            if suivi and suivi.convention_echeance else None
        )
        if instance.personne_physique:
            donnees['adresse'] = None
            donnees['latitude'] = None
            donnees['longitude'] = None
        return donnees

    def get_statut_libelle(self, obj):
        suivi = self._mon_suivi(obj)
        return suivi.get_statut_display() if suivi else "Proposé — à vérifier"

    def get_a_convention_document(self, obj):
        suivi = self._mon_suivi(obj)
        return bool(suivi and suivi.convention_document)

    def get_point_operationnel(self, obj):
        suivi = self._mon_suivi(obj)
        return suivi.point_operationnel_id if suivi else None

    def get_valide_par_nom(self, obj):
        suivi = self._mon_suivi(obj)
        utilisateur = suivi.valide_par if suivi else None
        if not utilisateur:
            return None
        return (nom_affichable(utilisateur, self.context.get("request"))
                or utilisateur.username)

    def get_decisions_autres(self, obj):
        """Ce que les AUTRES collectivités ont décidé de cette fiche. C'est ce qui rend le
        partage visible : une mairie voit que le département a retenu son collège, et
        réciproquement."""
        autres = getattr(obj, 'autres_suivis', None)
        if autres is None:
            return []
        return [
            {"institution_nom": suivi.institution.nom, "statut": suivi.statut,
             "statut_libelle": suivi.get_statut_display(),
             "convention": suivi.convention_existe}
            for suivi in autres
        ]

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    # ── Écriture : la fiche d'un côté, mon suivi de l'autre ─────────────────────────────────
    def update(self, instance, validated_data):
        from django.utils import timezone

        donnees_suivi = {champ: validated_data.pop(champ)
                         for champ in self.CHAMPS_SUIVI if champ in validated_data}

        # Une correction sur la fiche partagée est datée : elle profite aux autres
        # collectivités et doit survivre au prochain ré-import.
        corrige = [champ for champ in self.CHAMPS_CORRIGEABLES
                   if champ in validated_data
                   and validated_data[champ] != getattr(instance, champ)]
        if corrige:
            utilisateur = getattr(self.context.get('request'), 'user', None)
            instance.corrige_le = timezone.now()
            if utilisateur is not None and utilisateur.is_authenticated:
                instance.corrige_par = utilisateur
        site = super().update(instance, validated_data)

        if donnees_suivi:
            self._ecrire_suivi(site, donnees_suivi)
        return site

    def _ecrire_suivi(self, site, donnees):
        from .models import SuiviSiteSensible

        institution = self._mon_institution()
        if institution is None:
            return None
        suivi, _ = SuiviSiteSensible.objects.get_or_create(
            site=site, institution=institution, environment=site.environment,
        )
        for champ, valeur in donnees.items():
            setattr(suivi, champ, valeur)
        suivi.save()
        # Le prefetch de la vue est périmé après écriture : on le remplace pour que la réponse
        # reflète ce qui vient d'être enregistré.
        site.mon_suivi = [suivi]
        return suivi


class ImportOpenDataSerializer(serializers.ModelSerializer):
    """Dernier import par source — alimente la ligne « consulté le … » de chaque source à
    l'écran, et l'état d'attente de l'import FINESS."""

    source_libelle = serializers.CharField(source="get_source_display", read_only=True)

    class Meta:
        model = ImportOpenData
        fields = ['id', 'source', 'source_libelle', 'statut', 'resultat', 'erreur',
                  'date_lancement', 'date_fin']


class DemandeAccesRadioSerializer(serializers.ModelSerializer):
    """Demande d'accès au domaine radio, et sa décision (voir core/acces_radio.py).

    Le demandeur n'écrit que `niveau_demande` et `motif` : `statut`, `niveau_accorde`,
    `instruite_par` et les dates sont posés par l'action `instruire`, jamais par le corps de la
    requête -- sinon une demande s'accorderait elle-même en PATCHant son propre statut."""

    utilisateur_nom = serializers.SerializerMethodField()
    utilisateur_email = serializers.SerializerMethodField()
    instruite_par_nom = serializers.SerializerMethodField()
    niveau_demande_libelle = serializers.CharField(source="get_niveau_demande_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)

    class Meta:
        model = DemandeAccesRadio
        fields = ['id', 'utilisateur', 'utilisateur_nom', 'utilisateur_email',
                  'niveau_demande', 'niveau_demande_libelle', 'motif',
                  'statut', 'statut_libelle', 'niveau_accorde',
                  'instruite_par', 'instruite_par_nom', 'commentaire_decision',
                  'date_demande', 'date_decision']
        read_only_fields = ['utilisateur', 'statut', 'niveau_accorde', 'instruite_par',
                            'commentaire_decision', 'date_demande', 'date_decision']

    def _nom(self, utilisateur):
        """Nom pseudonymisé en zone DEMO — `nom_affichable` est le point de passage unique du
        projet, et composer le nom à la main ici rouvrirait exactement la fuite qu'il a fermée
        (un test structurel le vérifie : test_anonymisation_demo.py)."""
        if utilisateur is None:
            return None
        return nom_affichable(utilisateur, self.context.get('request')) or utilisateur.email

    def get_utilisateur_nom(self, obj):
        return self._nom(obj.utilisateur)

    def get_utilisateur_email(self, obj):
        """L'instructeur doit pouvoir identifier le demandeur sans ambiguïté : deux bénévoles
        peuvent porter le même nom. Masquée en zone DEMO comme partout ailleurs — une vraie
        adresse n'a pas à apparaître pendant une démonstration, et un droit radio ne s'accorde
        pas depuis la démonstration de toute façon."""
        requete = self.context.get('request')
        if requete is not None and get_active_environment(requete) == Environment.DEMO:
            return mask_email(obj.utilisateur.email)
        return obj.utilisateur.email

    def get_instruite_par_nom(self, obj):
        return self._nom(obj.instruite_par)

    def validate_niveau_demande(self, valeur):
        if valeur == NiveauAccesRadio.AUCUN:
            raise serializers.ValidationError(
                "Demander « aucun accès » n'a pas de sens : choisissez opérateur ou "
                "administration complète."
            )
        return valeur

    def validate_motif(self, valeur):
        # La seule pièce du dossier : une demande vide est ininstruisible, et l'instructeur ne
        # peut pas inventer le matériel que la personne détient.
        if not (valeur or "").strip():
            raise serializers.ValidationError(
                "Décrivez le matériel que vous détenez ou exploitez, et l'usage prévu."
            )
        return valeur

    def validate(self, attrs):
        utilisateur = self.context['request'].user
        if DemandeAccesRadio.objects.filter(
            utilisateur=utilisateur, statut=StatutDemandeAccesRadio.EN_ATTENTE,
        ).exists():
            raise serializers.ValidationError(
                "Vous avez déjà une demande en attente d'instruction."
            )
        return attrs


class RattachementNoeudRadioSerializer(serializers.ModelSerializer):
    """« Ce nœud est à nous » — le formulaire par lequel on réclame un répéteur.

    Une identité (`node_num` Meshtastic **ou** `pubkey_hex` MeshCore), une cible
    (`institution` **ou** `utilisateur`), et pour MeshCore un moyen d'administration : le mot de
    passe du répéteur, ou la clé publique de notre companion inscrite dans son ACL.

    `rattache_par` et `environment` sont posés par la vue ; `statut_preuve`,
    `date_verification` et `erreur_verification` ne sont écrits que par la vérification, jamais
    par le corps d'une requête — sinon un rattachement se déclarerait vérifié tout seul, ce qui
    est précisément ce que la preuve existe pour empêcher.

    Le mot de passe est `write_only` : il part vers le serveur, il n'en revient jamais. Les
    ponts le lisent par l'endpoint dédié, réservé à `EstComptePont`."""

    institution_nom = serializers.CharField(source="institution.nom", read_only=True)
    utilisateur_nom = serializers.SerializerMethodField()
    responsable = serializers.SerializerMethodField()
    protocole = serializers.SerializerMethodField()
    moyen_admin_libelle = serializers.CharField(source="get_moyen_admin_display", read_only=True)
    statut_preuve_libelle = serializers.CharField(source="get_statut_preuve_display", read_only=True)
    preuve_faite = serializers.BooleanField(read_only=True)

    class Meta:
        model = RattachementNoeudRadio
        fields = ['id', 'node_num', 'pubkey_hex', 'protocole',
                  'institution', 'institution_nom', 'utilisateur', 'utilisateur_nom',
                  'responsable', 'libelle', 'note',
                  'moyen_admin', 'moyen_admin_libelle', 'mot_de_passe', 'compagnon_meshcore',
                  'statut_preuve', 'statut_preuve_libelle', 'preuve_faite',
                  'date_verification', 'erreur_verification',
                  'rattache_par', 'date_rattachement']
        read_only_fields = ['rattache_par', 'date_rattachement', 'statut_preuve',
                            'date_verification', 'erreur_verification']
        extra_kwargs = {'mot_de_passe': {'write_only': True}}

    def get_protocole(self, obj):
        """Déduit, jamais stocké : l'identité renseignée le dit sans ambiguïté, et un champ de
        plus pourrait contredire les deux autres."""
        return 'MESHTASTIC' if obj.node_num is not None else 'MESHCORE'

    def get_utilisateur_nom(self, obj):
        if not obj.utilisateur_id:
            return None
        return nom_affichable(obj.utilisateur, self.context.get('request')) or obj.utilisateur.email

    def get_responsable(self, obj):
        """Un seul libellé pour l'affichage : l'interface n'a pas à savoir laquelle des deux
        cibles est renseignée pour écrire « responsable : X »."""
        if obj.institution_id:
            return obj.institution.nom
        return self.get_utilisateur_nom(obj)

    def validate_node_num(self, valeur):
        if valeur is not None and valeur <= 0:
            raise serializers.ValidationError("node_num attendu : un entier positif.")
        return valeur

    def validate_pubkey_hex(self, valeur):
        valeur = (valeur or '').strip().lower()
        if not valeur:
            return ''
        # 32 octets Ed25519. Une clé tronquée est le piège courant : les interfaces MeshCore
        # affichent souvent un préfixe de 6 ou 12 caractères, qui ne sert à rien ici.
        if len(valeur) != 64 or any(c not in '0123456789abcdef' for c in valeur):
            raise serializers.ValidationError(
                "Clé publique attendue : 64 caractères hexadécimaux (32 octets). Un préfixe "
                "affiché par une application ne suffit pas."
            )
        return valeur

    def _valeur(self, attrs, champ, defaut=None):
        if champ in attrs:
            return attrs[champ]
        return getattr(self.instance, champ, defaut)

    def validate(self, attrs):
        institution = self._valeur(attrs, 'institution')
        utilisateur = self._valeur(attrs, 'utilisateur')
        if institution is None and utilisateur is None:
            raise serializers.ValidationError(
                "Rattachez ce nœud à une institution ou à un compte : un rattachement qui ne "
                "rattache à rien n'autorise personne et bloque le nœud pour les autres."
            )
        if institution is not None and utilisateur is not None:
            # Refusé plutôt qu'arbitré en silence : « qui en répond ? » doit avoir UNE réponse.
            raise serializers.ValidationError(
                "Une seule cible : une institution, ou un compte."
            )

        node_num = self._valeur(attrs, 'node_num')
        pubkey = self._valeur(attrs, 'pubkey_hex', '')
        if (node_num is None) == (not pubkey):
            raise serializers.ValidationError(
                "Une identité et une seule : le node_num du nœud Meshtastic, ou la clé "
                "publique du nœud MeshCore."
            )

        moyen = self._valeur(attrs, 'moyen_admin', MoyenAdminRadio.AUCUN)
        mot_de_passe = self._valeur(attrs, 'mot_de_passe', '')
        compagnon = self._valeur(attrs, 'compagnon_meshcore')

        if node_num is not None and moyen != MoyenAdminRadio.AUCUN:
            # Sur Meshtastic l'autorisation est la clé publique de la passerelle posée dans
            # security.admin_key : ni un mot de passe, ni une ACL. Accepter l'un des deux ici
            # ferait croire à une autorisation qui n'existe pas.
            raise serializers.ValidationError(
                "Un nœud Meshtastic ne s'administre ni par mot de passe ni par ACL : la clé "
                "publique de la passerelle doit figurer dans son security.admin_key."
            )

        if moyen == MoyenAdminRadio.MOT_DE_PASSE and not (mot_de_passe or '').strip():
            raise serializers.ValidationError(
                "Mot de passe d'administration requis pour ce moyen."
            )
        if moyen == MoyenAdminRadio.ACL and (mot_de_passe or '').strip():
            raise serializers.ValidationError(
                "La voie ACL n'utilise pas de mot de passe : le répéteur reconnaît la clé "
                "publique du companion. Laissez le mot de passe vide."
            )
        if moyen != MoyenAdminRadio.AUCUN and compagnon is None:
            # C'est ce companion qui ouvre la session, et c'est SA clé que l'ACL doit contenir.
            # Sans lui, la vérification n'a pas d'émetteur et la tâche n'aurait pas d'exécutant.
            raise serializers.ValidationError(
                "Companion MeshCore requis : c'est lui qui ouvrira la session, et c'est sa clé "
                "publique que l'ACL du répéteur doit contenir."
            )
        return attrs


# Réglages que le serveur refuse de poser, avec la raison — affichée telle quelle, parce qu'un
# refus sans motif se contourne par une autre voie au lieu d'être compris.
MOTIF_REGLAGE_INTERDIT = {
    'prv.key': "Change l'identité du nœud : son trafic passé devient indéchiffrable et ses "
               "correspondants ne le reconnaissent plus. Le firmware la refuse d'ailleurs à "
               "distance.",
    'public.key': "Change l'identité du nœud.",
    'guest.password': "Transporte un secret, et le firmware le réaffiche dans sa réponse.",
    'password': "Transporte un secret, et le firmware le réaffiche dans sa réponse.",
}
REGLAGES_MESHCORE_INTERDITS = frozenset(MOTIF_REGLAGE_INTERDIT)


class TacheAdminMeshCoreSerializer(serializers.ModelSerializer):
    """Une opération d'administration MeshCore en file (voir TacheAdminMeshCore).

    Le serveur valide ici **la forme** des paramètres ; le droit d'écrire sur ce nœud précis est
    vérifié par la vue, et la preuve de contrôle par `acces_radio.peut_administrer_noeud_meshcore`.

    Les bornes de `RADIO_TEMPORAIRE` sont celles du firmware, pas les nôtres
    (`CommonCLI.cpp` l. 261) : les recopier ici évite un aller-retour radio pour se faire
    répondre « Error, invalid params » — et les dupliquer dans deux langages est accepté parce
    que la source est citée et que le firmware les refusera de toute façon."""

    compagnon_nom = serializers.CharField(source='compagnon.nom', read_only=True)
    type_tache_libelle = serializers.CharField(source='get_type_tache_display', read_only=True)
    est_ecriture = serializers.BooleanField(read_only=True)

    class Meta:
        model = TacheAdminMeshCore
        fields = ['id', 'compagnon', 'compagnon_nom', 'pubkey_cible', 'type_tache',
                  'type_tache_libelle', 'parametres', 'statut', 'tentatives', 'reponse',
                  'erreur', 'est_ecriture', 'demande_par',
                  'date_creation', 'date_prise', 'date_reponse']
        read_only_fields = ['statut', 'tentatives', 'reponse', 'erreur', 'demande_par',
                            'date_creation', 'date_prise', 'date_reponse']
        # Déduite de la passerelle pour une opération locale ; exigée sinon (voir validate).
        extra_kwargs = {'pubkey_cible': {'required': False}}

    # Bornes du firmware, `CommonCLI.cpp` l. 261 : freq 150-2500 MHz, bw 7-500 kHz, sf 5-12,
    # cr 5-8, et un délai de retour STRICTEMENT positif.
    BORNES_TEMPRADIO = {
        'frequence_mhz': (150.0, 2500.0),
        'bande_khz': (7.0, 500.0),
        'facteur_etalement': (5, 12),
        'taux_codage': (5, 8),
    }

    def validate_pubkey_cible(self, valeur):
        valeur = (valeur or '').strip().lower()
        if len(valeur) != 64 or any(c not in '0123456789abcdef' for c in valeur):
            raise serializers.ValidationError(
                "Clé publique attendue : 64 caractères hexadécimaux (32 octets)."
            )
        return valeur

    def _valider_radio_temporaire(self, parametres):
        for champ, (mini, maxi) in self.BORNES_TEMPRADIO.items():
            if champ not in parametres:
                raise serializers.ValidationError({champ: "Paramètre requis."})
            try:
                valeur = float(parametres[champ])
            except (TypeError, ValueError):
                raise serializers.ValidationError({champ: "Nombre attendu."})
            if not (mini <= valeur <= maxi):
                raise serializers.ValidationError(
                    {champ: f"Hors des bornes du firmware : {mini} à {maxi}."}
                )
        try:
            minutes = int(parametres.get('minutes'))
        except (TypeError, ValueError):
            minutes = 0
        if minutes <= 0:
            # Le firmware l'exige, et c'est ce qui fait tout l'intérêt de la commande : sans
            # délai de retour, un essai radio raté ne se rattrape pas tout seul.
            raise serializers.ValidationError({
                'minutes': "Délai de retour obligatoire et strictement positif : c'est lui qui "
                           "ramène le nœud à ses paramètres précédents si l'essai échoue."
            })

    @staticmethod
    def _pubkey_parametre(parametres, champ='pubkey'):
        valeur = str(parametres.get(champ) or '').strip().lower()
        if len(valeur) != 64 or any(c not in '0123456789abcdef' for c in valeur):
            raise serializers.ValidationError(
                {champ: "Clé publique du contact attendue : 64 caractères hexadécimaux."})
        return valeur

    def _valider_radio(self, parametres):
        """Mêmes bornes que tempradio, sans le délai : c'est un réglage DURABLE du nœud local,
        d'où la confirmation exigée (un nœud sur une autre fréquence n'entend plus le réseau)."""
        for champ, (mini, maxi) in self.BORNES_TEMPRADIO.items():
            try:
                valeur = float(parametres[champ])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({champ: "Nombre requis."})
            if not (mini <= valeur <= maxi):
                raise serializers.ValidationError({champ: f"Hors des bornes du firmware : {mini} à {maxi}."})
        if parametres.get('confirme') is not True:
            raise serializers.ValidationError({'confirme': (
                "Confirmation requise : sur d'autres paramètres radio, ce nœud n'entendra plus le "
                "réseau tant qu'on ne les remet pas. Il reste joignable par son câble.")})

    def _valider_locaux(self, type_tache, parametres):
        T = TypeTacheAdminMeshCore
        if type_tache in (T.LOCAL_CHEMIN_ANNONCE, T.LOCAL_DECOUVRIR_CHEMIN,
                          T.LOCAL_SUPPRIMER_CONTACT, T.LOCAL_REINIT_CHEMIN):
            parametres['pubkey'] = self._pubkey_parametre(parametres)
        elif type_tache == T.LOCAL_NOM:
            nom = str(parametres.get('nom') or '').strip()
            if not (1 <= len(nom.encode('utf-8')) <= 31) or any(ord(c) < 32 for c in nom):
                raise serializers.ValidationError({'nom': "Nom de 1 à 31 octets, sans caractère de contrôle."})
            parametres['nom'] = nom
        elif type_tache == T.LOCAL_POSITION:
            try:
                lat, lon = float(parametres['latitude']), float(parametres['longitude'])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({'latitude': "Latitude et longitude requises."})
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError({'latitude': "Position hors du globe."})
        elif type_tache == T.LOCAL_PUISSANCE:
            try:
                dbm = int(parametres['dbm'])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({'dbm': "Puissance en dBm requise."})
            if not (1 <= dbm <= 30):
                raise serializers.ValidationError({'dbm': "De 1 à 30 dBm (le firmware borne selon la carte)."})
        elif type_tache == T.LOCAL_RADIO:
            self._valider_radio(parametres)

    def validate(self, attrs):
        type_tache = attrs.get('type_tache', getattr(self.instance, 'type_tache', None))
        parametres = attrs.get('parametres') or {}

        if type_tache in TACHES_ADMIN_MESHCORE_LOCALES:
            # La cible d'une opération locale est la passerelle elle-même, jamais un autre nœud.
            compagnon = attrs.get('compagnon')
            propre = (getattr(compagnon, 'pubkey_hex', '') or '').strip().lower()
            if len(propre) != 64:
                raise serializers.ValidationError({'compagnon': (
                    "La clé publique de cette passerelle n'est pas encore connue : attendez sa "
                    "première synchronisation.")})
            attrs['pubkey_cible'] = propre
            self._valider_locaux(type_tache, parametres)
            attrs['parametres'] = parametres or None
            return attrs

        if not attrs.get('pubkey_cible') and not getattr(self.instance, 'pubkey_cible', None):
            raise serializers.ValidationError({'pubkey_cible': "Clé publique du répéteur requise."})

        if type_tache == TypeTacheAdminMeshCore.RADIO_TEMPORAIRE:
            self._valider_radio_temporaire(parametres)

        elif type_tache == TypeTacheAdminMeshCore.LIRE_REGLAGE:
            cle = str(parametres.get('cle') or '').strip()
            if not re.fullmatch(r'[a-z][a-z0-9._]{0,31}', cle):
                raise serializers.ValidationError({'cle': "Nom de réglage invalide (ex. radio, tx, advert.interval)."})
            if cle in REGLAGES_MESHCORE_INTERDITS:
                raise serializers.ValidationError({'cle': MOTIF_REGLAGE_INTERDIT[cle]})

        elif type_tache == TypeTacheAdminMeshCore.DEFINIR_REGLAGE:
            cle = (parametres.get('cle') or '').strip()
            if not cle:
                raise serializers.ValidationError({'cle': "Clé de réglage requise."})
            if cle in REGLAGES_MESHCORE_INTERDITS:
                raise serializers.ValidationError({'cle': MOTIF_REGLAGE_INTERDIT[cle]})
            if 'valeur' not in parametres:
                raise serializers.ValidationError({'valeur': "Valeur requise."})

        return attrs



class SourceObservateurMeshCoreSerializer(serializers.ModelSerializer):
    """Broker d'observateurs MeshCore (voir SourceObservateurMeshCore).

    Le mot de passe est `write_only` : il part vers le serveur, il n'en revient pas. Les ponts
    le lisent par l'endpoint réservé à `EstComptePont`, comme les autres secrets radio."""

    institution_nom = serializers.CharField(source="institution.nom", read_only=True, default=None)

    class Meta:
        model = SourceObservateurMeshCore
        fields = ['id', 'nom', 'institution', 'institution_nom', 'broker_host', 'broker_port',
                  'type_source', 'mqtt_username', 'mqtt_password', 'mqtt_use_tls', 'mqtt_transport', 'mqtt_ws_chemin',
                  'filtre_topic', 'actif',
                  'derniere_connexion', 'dernier_etat', 'derniere_erreur', 'date_creation']
        read_only_fields = ['derniere_connexion', 'dernier_etat', 'derniere_erreur',
                            'date_creation']
        extra_kwargs = {
            'mqtt_password': {'write_only': True},
            # `allow_blank` pour que ce soit NOTRE validateur qui réponde : le refus
            # générique de DRF (« This field may not be blank ») ne dit pas quoi saisir, et
            # c'est précisément un champ qu'on ne devine pas.
            'filtre_topic': {'allow_blank': True},
        }

    def validate_filtre_topic(self, valeur):
        """Un filtre faux donne une connexion parfaite et zéro paquet — la panne la plus
        coûteuse à diagnostiquer, constatée le 10/11/2026 côté Meshtastic.

        On exige donc qu'il commence par la racine de l'écosystème et qu'il porte un joker :
        un filtre sans joker ne capterait qu'un unique topic exact, ce qui n'est jamais ce
        qu'on veut ici."""
        valeur = (valeur or '').strip()
        type_source = (self.initial_data.get('type_source') if hasattr(self, 'initial_data') else None) \
            or (self.instance.type_source if self.instance else 'MQTT')
        if type_source == 'CORESCOPE':
            return valeur           # un flux CoreScope n'a pas de filtre : il sert tout
        if not valeur:
            raise serializers.ValidationError("Filtre d'abonnement requis, ex. « meshcore/# ».")
        if not valeur.startswith("meshcore/"):
            raise serializers.ValidationError(
                "Les observateurs publient sous « meshcore/… » : un filtre ailleurs ne "
                "recevrait rien."
            )
        if "#" not in valeur and "+" not in valeur:
            raise serializers.ValidationError(
                "Filtre sans joker : il ne capterait qu'un seul topic exact. Ajoutez « /# »."
            )
        return valeur


class NoeudPublicMeshCoreSerializer(serializers.ModelSerializer):
    """Nœud du réseau MeshCore public (voir NoeudPublicMeshCore).

    `instance` est servi : savoir d'où vient une ligne est ce qui permet de répondre à « qui
    dois-je prévenir si cette donnée doit disparaître ? »."""

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()

    class Meta:
        model = NoeudPublicMeshCore
        fields = ['id', 'instance', 'pubkey_hex', 'nom', 'role', 'latitude', 'longitude',
                  'premier_vu', 'dernier_vu', 'relais_actif', 'relais_24h',
                  'score_couverture', 'score_redondance', 'score_pont', 'score_utilite',
                  'note_utilite', 'taille_hash', 'date_import']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None


class ConfigurationEnvoiInstitutionSerializer(serializers.ModelSerializer):
    """Identifiants d'envoi d'une institution (voir ConfigurationEnvoiInstitution).

    **Les clés sont en écriture seule, et il n'existe aucun moyen de les relire.** On ne sert
    que « configurée / non configurée » : une clé API qu'on peut relire depuis l'application
    est une clé qui fuite par le premier endpoint mal gardé — le projet l'a déjà constaté sur
    cinq endpoints de secrets mesh, d'où `EstComptePont`. Une clé perdue se régénère chez le
    fournisseur.

    `derniere_erreur_*` est en revanche servie, et c'est délibéré : c'est le seul endroit où
    l'on voit qu'une clé a été révoquée. Elle contient le message du fournisseur, pas un
    secret."""

    email_configure = serializers.BooleanField(read_only=True)
    sms_configure = serializers.BooleanField(read_only=True)
    # Présence seulement, jamais la valeur ni un fragment : même quatre caractères d'une clé
    # réduisent le travail de qui la cherche.
    brevo_cle_api_renseignee = serializers.SerializerMethodField()
    sms_cle_api_renseignee = serializers.SerializerMethodField()
    intramuros_cle_api_renseignee = serializers.SerializerMethodField()
    #: Crédits Brevo restants et niveau d'alerte (voir core/credits_brevo.py). Lus au dernier
    #: relevé, jamais appelés depuis le sérialiseur : une lecture d'écran ne doit pas
    #: dépendre de la disponibilité de Brevo.
    credits = serializers.SerializerMethodField()

    class Meta:
        model = ConfigurationEnvoiInstitution
        fields = [
            'id', 'institution',
            'brevo_actif', 'brevo_cle_api', 'brevo_cle_api_renseignee',
            'brevo_expediteur_email', 'brevo_expediteur_nom',
            'fournisseur_sms', 'sms_cle_api', 'sms_cle_api_renseignee', 'sms_expediteur',
            'intramuros_cle_api', 'intramuros_cle_api_renseignee',
            'email_configure', 'sms_configure',
            'brevo_seuil_alerte_email', 'brevo_seuil_alerte_sms', 'brevo_admin_email',
            'cout_unitaire_email', 'cout_unitaire_sms', 'cout_unitaire_sms_mobimel',
            'credits',
            'dernier_envoi_email_le', 'derniere_erreur_email',
            'dernier_envoi_sms_le', 'derniere_erreur_sms',
            'date_modification',
        ]
        read_only_fields = [
            'id', 'institution', 'dernier_envoi_email_le', 'derniere_erreur_email',
            'dernier_envoi_sms_le', 'derniere_erreur_sms', 'date_modification',
        ]
        extra_kwargs = {
            'brevo_cle_api': {'write_only': True, 'required': False, 'allow_blank': True},
            'sms_cle_api': {'write_only': True, 'required': False, 'allow_blank': True},
            'intramuros_cle_api': {'write_only': True, 'required': False, 'allow_blank': True},
        }

    def get_brevo_cle_api_renseignee(self, obj):
        return bool(obj.brevo_cle_api)

    def get_sms_cle_api_renseignee(self, obj):
        return bool(obj.sms_cle_api)

    def get_intramuros_cle_api_renseignee(self, obj):
        return bool(obj.intramuros_cle_api)

    def get_credits(self, obj):
        from .credits_brevo import etat

        return etat(obj)

    def validate_brevo_cle_api(self, value):
        """Une chaîne vide EFFACE la clé ; une valeur la remplace.

        Le préfixe `xkeysib-` est vérifié parce que la confusion la plus fréquente est de
        coller la clé SMTP de Brevo à la place de la clé API — les deux coexistent dans le même
        écran de leur interface, et ne sont pas interchangeables. Refuser tout de suite vaut
        mieux qu'un 400 de Brevo au premier email réel."""
        valeur = (value or '').strip()
        if valeur and not valeur.startswith('xkeysib-'):
            raise serializers.ValidationError(
                "Une clé API Brevo commence par « xkeysib- ». Attention à ne pas coller la "
                "clé SMTP, qui est différente et ne fonctionne pas avec l'API."
            )
        return valeur

    def validate(self, attrs):
        """Activer Brevo sans clé ni adresse expéditrice est refusé.

        Sinon la configuration passerait pour active, chaque envoi échouerait, et le repli SMTP
        ferait partir tous les messages au nom d'Assista-Crise — en silence, puisque le message
        arrive quand même."""
        instance = self.instance
        actif = attrs.get('brevo_actif', getattr(instance, 'brevo_actif', False))
        if not actif:
            return attrs

        cle = attrs.get('brevo_cle_api', None)
        cle_presente = bool(cle) if cle is not None else bool(getattr(instance, 'brevo_cle_api', ''))
        adresse = attrs.get('brevo_expediteur_email',
                            getattr(instance, 'brevo_expediteur_email', ''))

        manquants = {}
        if not cle_presente:
            manquants['brevo_cle_api'] = "Requise pour activer l'envoi par Brevo."
        if not adresse:
            manquants['brevo_expediteur_email'] = (
                "Requise pour activer l'envoi par Brevo. Elle doit être un expéditeur vérifié "
                "dans le compte Brevo, sinon l'API refusera les envois."
            )
        if manquants:
            raise serializers.ValidationError(manquants)
        return attrs


class BrouillonEnvoiSerializer(serializers.ModelSerializer):
    """Message en attente de relecture (voir BrouillonEnvoi).

    **`liens_masques` n'est JAMAIS servi**, et c'est l'essentiel de ce sérialiseur. Le corps
    contient `[LIEN_1]`, `[LIEN_2]`… et la correspondance vers les vraies URL reste côté
    serveur : ce sont des porteurs d'identité, et le relecteur n'est pas forcément le titulaire
    du compte concerné — un administrateur qui déclenche une réinitialisation de mot de passe
    pour quelqu'un d'autre en est le cas réel.

    Les destinataires sont servis : savoir à qui l'on écrit fait partie de la relecture."""

    institution_nom = serializers.CharField(source='institution.nom', read_only=True)
    cree_par_nom = serializers.SerializerMethodField()
    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)
    # Nombre de segments facturés, pour un brouillon SMS.
    segments = serializers.SerializerMethodField()

    class Meta:
        model = BrouillonEnvoi
        fields = ['id', 'institution', 'institution_nom', 'cree_par_nom', 'canal',
                  'statut', 'statut_libelle', 'sujet', 'corps', 'destinataires',
                  'segments', 'modifie_par_relecteur', 'erreur', 'lot',
                  'date_creation', 'date_traitement']
        read_only_fields = fields

    def get_cree_par_nom(self, obj):
        if not obj.cree_par:
            return None
        return nom_affichable(obj.cree_par, self.context.get("request")) or obj.cree_par.email

    def get_segments(self, obj):
        from .modeles_messages import CanalMessage, segments_sms

        if obj.canal != CanalMessage.SMS:
            return None
        return segments_sms(obj.corps)


class ModeleMessageSerializer(serializers.ModelSerializer):
    """Texte réécrit par une institution (voir ModeleMessage).

    `sujet`/`corps` vides = garder le défaut du catalogue pour CE champ. C'est pourquoi les deux
    acceptent le vide : une institution qui ne veut changer que le corps ne doit pas avoir à
    recopier le sujet."""

    class Meta:
        model = ModeleMessage
        fields = ['id', 'institution', 'cle', 'sujet', 'corps', 'actif',
                  'date_modification']
        read_only_fields = ['id', 'institution', 'date_modification']
        extra_kwargs = {
            'sujet': {'required': False, 'allow_blank': True},
            'corps': {'required': False, 'allow_blank': True},
        }

    def validate(self, attrs):
        """Refuse un placeholder inconnu du modèle, et tout placeholder de LIEN ajouté à la
        main.

        Le premier parce qu'un `[PRENOMM]` mal tapé partirait tel quel dans le mail — visible,
        mais seulement après l'envoi. Le second parce qu'un placeholder de lien n'est résolu
        qu'à partir des valeurs que le code fournit : en inventer un donnerait un mail qui dit
        « cliquez sur [LIEN_MIRACLE] ». Et surtout, laisser réécrire les liens ouvrirait la porte
        à remplacer un lien légitime par un autre."""
        from .modeles_messages import est_secret, modele as modele_defaut, placeholders_du_texte

        cle = attrs.get('cle') or getattr(self.instance, 'cle', None)
        defaut = modele_defaut(cle)
        if defaut is None:
            raise serializers.ValidationError(
                {'cle': f"Modèle inconnu : « {cle} »."})
        if not defaut.personnalisable:
            raise serializers.ValidationError(
                {'cle': "Ce message est interne à la plateforme et n'est pas personnalisable."})

        autorises = set(defaut.placeholders)
        for champ in ('sujet', 'corps'):
            texte = attrs.get(champ)
            if not texte:
                continue
            employes = set(placeholders_du_texte(texte))
            inconnus = employes - autorises
            if inconnus:
                raise serializers.ValidationError({champ: (
                    "Champs inconnus pour ce message : "
                    + ", ".join(f"[{n}]" for n in sorted(inconnus))
                    + ". Disponibles : "
                    + ", ".join(f"[{n}]" for n in sorted(autorises))
                    + ". Pour écrire des crochets littéraux, doublez-les : [[texte]]."
                )})
            # Un lien que le code ne fournit pas pour ce message resterait affiché tel quel.
            liens_en_trop = {n for n in employes if est_secret(n)} - autorises
            if liens_en_trop:
                raise serializers.ValidationError({champ: (
                    "Les liens ne peuvent pas être ajoutés à la main : "
                    + ", ".join(f"[{n}]" for n in sorted(liens_en_trop))
                )})
        return attrs


class FicheBenevoleSerializer(serializers.ModelSerializer):
    """Fiche d'un bénévole (voir FicheBenevole).

    Servie à la personne elle-même sur sa page de complétion, et à sa hiérarchie dans les
    écrans de l'association. Le cloisonnement est celui des comptes
    (`core/visibilite_membres.py`) : qui peut voir le compte peut voir la fiche.

    Le secteur (`commune_code`, `departement_code`…) est en LECTURE SEULE : il est posé par le
    géocodage, et le laisser saisir permettrait de se déclarer dans un département où l'on
    n'habite pas, donc de rejoindre une équipe qui n'est pas la sienne."""

    situation_libelle = serializers.CharField(source='get_situation_display', read_only=True)
    frequence_engagement_libelle = serializers.CharField(
        source='get_frequence_engagement_display', read_only=True)
    est_complete = serializers.BooleanField(read_only=True)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    # Même catalogue que « Proposer mon aide » ; seules les compétences actives se choisissent.
    competences = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Competence.objects.filter(active=True))
    competences_libelles = serializers.SerializerMethodField()
    # Pour que l'écran affiche les cases cochées sans recharger le catalogue à part.
    competences_detail = serializers.SerializerMethodField()

    class Meta:
        model = FicheBenevole
        fields = ['id', 'utilisateur', 'adresse', 'code_postal', 'ville',
                  'latitude', 'longitude',
                  'commune_code', 'epci_code', 'departement_code', 'region_code',
                  'date_naissance', 'metier', 'situation', 'situation_libelle',
                  'frequence_engagement', 'frequence_engagement_libelle', 'message',
                  'diplome_premier_secours', 'date_adhesion', 'completee_le',
                  'competences', 'competences_libelles', 'competences_detail',
                  'est_complete', 'date_modification']
        read_only_fields = ['id', 'utilisateur', 'latitude', 'longitude',
                            'commune_code', 'epci_code', 'departement_code', 'region_code',
                            'completee_le', 'est_complete', 'date_modification']

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None

    def get_competences_libelles(self, obj):
        return [c.nom for c in obj.competences.all()]

    def get_competences_detail(self, obj):
        return [{"id": str(c.id), "nom": c.nom, "parent": str(c.parent_id) if c.parent_id else None,
                 "active": c.active} for c in obj.competences.all()]


class MesDisponibilitesSerializer(serializers.Serializer):
    """Corps de `MesDisponibilitesView.post` : un créneau, coché ou décoché.

    **Deux états et non trois**, contrairement à la grille de l'association : le moteur à
    créneaux (`DisponibiliteOffre`) tient « pas de ligne = indisponible » depuis l'origine.
    Inventer un « non renseigné » ici ferait croire à une nuance que le modèle ne sait pas
    stocker, et c'est exactement ce genre d'écart qui finit par faire mobiliser sur une
    information fausse.

    `creneau` omis = **toute la journée**, soit quatre lignes. Soixante cases à cocher une par
    une sur quinze jours, personne ne le fait — et une grille que personne ne remplit ne sert
    pas à armer une garde."""

    date = serializers.DateField()
    disponible = serializers.BooleanField()
    creneau = serializers.ChoiceField(choices=Creneau.choices, required=False,
                                      allow_null=True, allow_blank=True)


class MotDePasseChoisiSerializer(serializers.Serializer):
    """Corps de `DefinirMonMotDePasseView`. Aucun ancien mot de passe : un compte créé par
    import n'en a pas, et en exiger un l'empêcherait d'en choisir un (voir la vue)."""

    nouveau_mot_de_passe = serializers.CharField(write_only=True)


class CampagneDisponibiliteSerializer(serializers.ModelSerializer):
    """Campagne de disponibilité (voir `CampagneDisponibilite`).

    Deux partis pris :

    - **le statut et les dates d'envoi sont en lecture seule.** Une campagne ne devient
      « envoyée » qu'en envoyant : un `PATCH` qui pose le statut ferait croire que des gens ont
      été prévenus.
    - **les compteurs de suivi sont calculés ici**, parce que l'écran les affiche sur chaque
      ligne de liste. Comptés en Python sur un `prefetch_related('cibles')` par la vue, pour ne
      pas faire quatre requêtes par campagne.
    """

    motif_libelle = serializers.CharField(source='get_motif_display', read_only=True)
    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)
    echelon_libelle = serializers.CharField(source='get_echelon_display', read_only=True)
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)
    cree_par_nom = serializers.SerializerMethodField()
    nombre_de_jours = serializers.IntegerField(read_only=True)
    suivi = serializers.SerializerMethodField()

    class Meta:
        model = CampagneDisponibilite
        fields = ['id', 'institution', 'intitule', 'motif', 'motif_libelle', 'texte',
                  'crise', 'crise_nom', 'periode_debut', 'periode_fin', 'nombre_de_jours',
                  'creneaux', 'echelon', 'echelon_libelle', 'territoire_code', 'rayon_km',
                  'competences', 'qualifications', 'titres_a_jour', 'ciblage_large',
                  'equipe', 'equipe_nom', 'tours_de_garde', 'duree_rotation_jours', 'repos_min_jours',
                  'effectif_cible', 'canaux',
                  'statut', 'statut_libelle', 'cree_par', 'cree_par_nom',
                  'date_creation', 'date_envoi', 'date_cloture', 'suivi']
        read_only_fields = ['id', 'statut', 'cree_par', 'date_creation', 'date_envoi',
                            'date_cloture']

    def validate_canaux(self, valeur):
        """Uniquement des canaux connus (voir core/canaux_campagne.py), sans doublon.

        On n'exige PAS qu'ils soient configurés : une campagne se prépare souvent avant que
        le compte SMS ne le soit, et refuser la préparation obligerait à tout ressaisir
        ensuite. L'écran dit ce qui est prêt, et l'envoi ne part que par ce qui l'est."""
        from .canaux_campagne import CANAUX, sans_matrix

        connus = {c["code"] for c in CANAUX}
        if not isinstance(valeur, list):
            raise serializers.ValidationError("Liste attendue.")
        valeur = sans_matrix(valeur)   # ancien écran : Matrix part par l'application
        inconnus = [v for v in valeur if v not in connus]
        if inconnus:
            raise serializers.ValidationError(
                f"Canal inconnu : {', '.join(map(str, inconnus))}.")
        return list(dict.fromkeys(valeur))

    def get_cree_par_nom(self, obj):
        if obj.cree_par is None:
            return None
        return nom_affichable(obj.cree_par, self.context.get('request'))

    def get_suivi(self, obj):
        """Où en est la campagne, en quatre nombres.

        `sans_reponse` compte les contactés qui n'ont rien dit — et non ceux qui ont répondu
        « aucune disponibilité ». Les confondre ferait relancer quelqu'un qui a déjà répondu
        non, ce qui est le meilleur moyen de ne plus être lu."""
        cibles = list(obj.cibles.all())
        return {
            "cibles": len(cibles),
            "contactes": sum(1 for c in cibles if c.etat != EtatCible.A_CONTACTER),
            "ont_repondu": sum(1 for c in cibles if c.etat == EtatCible.A_REPONDU),
            "sans_reponse": sum(1 for c in cibles if c.etat == EtatCible.CONTACTE),
            "injoignables": sum(1 for c in cibles if c.etat == EtatCible.INJOIGNABLE),
            "disponibles": sum(1 for c in cibles
                               if c.etat == EtatCible.A_REPONDU and c.creneaux_declares > 0),
            # Ce que seule l'application sait dire : reçu, vu, lu, répondu.
            "application": bilan_application(obj),
        }

    def validate(self, attrs):
        debut = attrs.get('periode_debut',
                          getattr(self.instance, 'periode_debut', None))
        fin = attrs.get('periode_fin', getattr(self.instance, 'periode_fin', None))
        if debut and fin and fin < debut:
            raise serializers.ValidationError(
                {"periode_fin": "La fin de période ne peut pas précéder son début."})

        # L'institution ne change plus une fois la campagne créée. Le droit de la modifier se
        # juge sur l'institution d'ORIGINE : sans ce refus, un responsable de A déplaçait sa
        # campagne chez B et écrivait aux membres de B sans y avoir aucun droit.
        if self.instance is not None and 'institution' in attrs \
                and attrs['institution'].pk != self.instance.institution_id:
            raise serializers.ValidationError(
                {"institution": "Une campagne ne change pas d'institution."})
        institution = attrs.get('institution', getattr(self.instance, 'institution', None))
        equipe = attrs.get('equipe', getattr(self.instance, 'equipe', None))
        if equipe is not None and institution is not None \
                and equipe.institution_id != institution.pk:
            raise serializers.ValidationError(
                {"equipe": "Cette équipe n'appartient pas à l'institution de la campagne."})

        echelon = attrs.get('echelon', getattr(self.instance, 'echelon', None))
        crise = attrs.get('crise', getattr(self.instance, 'crise', None))
        rayon = attrs.get('rayon_km', getattr(self.instance, 'rayon_km', None))
        # Une campagne qui nomme une crise reste dans l'étendue d'intervention de l'association
        # (15/12/2026) : c'est le même contrôle que pour proposer son aide.
        if crise is not None and institution is not None and 'crise' in attrs:
            from . import adhesion_association
            if not adhesion_association.crise_dans_etendue(institution, crise):
                raise serializers.ValidationError(
                    {"crise": adhesion_association.message_hors_etendue(institution)})
        # Refusé à la saisie plutôt que découvert à l'envoi : un rayon sans crise ne filtre
        # rien, donc la campagne partirait à toute l'association en croyant viser trente
        # personnes.
        if echelon == EchelonCiblage.RAYON_CRISE:
            if crise is None:
                raise serializers.ValidationError(
                    {"crise": "Un ciblage par rayon demande une crise rattachée."})
            if not rayon:
                raise serializers.ValidationError(
                    {"rayon_km": "Un ciblage par rayon demande une distance en km."})
        elif echelon in (EchelonCiblage.COMMUNE, EchelonCiblage.DEPARTEMENT,
                         EchelonCiblage.REGION, EchelonCiblage.ZONE_DEFENSE):
            if not attrs.get('territoire_code',
                             getattr(self.instance, 'territoire_code', '')):
                raise serializers.ValidationError(
                    {"territoire_code": "Précisez le territoire visé pour cet échelon."})

        # Tours de garde activés sans effectif : refusé à la saisie plutôt que découvert à la
        # génération, qui créerait des tours vides. On ne peut pas armer une garde avec zéro
        # personne par créneau, et laisser passer reviendrait à promettre une organisation
        # dans le message sans jamais la produire.
        tours = attrs.get('tours_de_garde',
                          getattr(self.instance, 'tours_de_garde', False))
        effectif = attrs.get('effectif_cible',
                             getattr(self.instance, 'effectif_cible', 0))
        if tours and not effectif:
            raise serializers.ValidationError({
                "effectif_cible": "Avec les tours de garde, précisez combien de personnes "
                                  "sont attendues par créneau.",
            })
        return attrs


class CibleCampagneSerializer(serializers.ModelSerializer):
    """Une cible et son état. Le nom passe par `nom_affichable` (anonymisation DEMO)."""

    nom = serializers.SerializerMethodField()
    etat_libelle = serializers.CharField(source='get_etat_display', read_only=True)
    application = serializers.SerializerMethodField()

    class Meta:
        model = CibleCampagne
        fields = ['id', 'campagne', 'utilisateur', 'nom', 'etat', 'etat_libelle',
                  'date_envoi', 'date_reponse', 'creneaux_declares', 'erreur', 'application']
        read_only_fields = fields

    def get_application(self, obj):
        """Ce que l'application sait du message : envoyé, remis, vu, lu. `None` si la
        personne n'a pas été jointe par ce canal. Le suivi est calculé UNE fois par la vue et
        passé en contexte : une requête par cible ferait quatre cents requêtes par écran."""
        suivi = self.context.get('suivi_application') or {}
        return suivi.get(obj.utilisateur_id)

    def get_nom(self, obj):
        return nom_affichable(obj.utilisateur, self.context.get('request')) \
            or obj.utilisateur.email


class AffectationRotationSerializer(serializers.ModelSerializer):
    nom = serializers.SerializerMethodField()
    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)

    class Meta:
        model = AffectationRotation
        fields = ['id', 'rotation', 'utilisateur', 'nom', 'creneau', 'statut',
                  'statut_libelle', 'motif']
        read_only_fields = ['id', 'rotation', 'utilisateur', 'nom', 'creneau', 'motif']

    def get_nom(self, obj):
        return nom_affichable(obj.utilisateur, self.context.get('request')) \
            or obj.utilisateur.email


class RotationCampagneSerializer(serializers.ModelSerializer):
    affectations = AffectationRotationSerializer(many=True, read_only=True)

    class Meta:
        model = RotationCampagne
        fields = ['id', 'campagne', 'numero', 'date_debut', 'date_fin', 'affectations']
        read_only_fields = fields


# ══ Suivi du relogement des familles ═══════════════════════════════════════════════════════

class SolutionRelogementSerializer(serializers.ModelSerializer):
    """Un hébergement successif d'un foyer.

    Les champs calculés (`en_cours`, `jours_restants`) viennent du MODÈLE et non du navigateur :
    « arrive à son terme » décide d'une relance, et deux calculs de dates divergeraient au
    premier fuseau horaire."""

    type_solution_libelle = serializers.CharField(
        source='get_type_solution_display', read_only=True)
    titre_occupation_libelle = serializers.CharField(
        source='get_titre_occupation_display', read_only=True)
    en_cours = serializers.BooleanField(read_only=True)
    jours_restants = serializers.IntegerField(read_only=True)
    point_nom = serializers.CharField(source='point.nom', read_only=True, default=None)
    offre_titre = serializers.CharField(source='offre.title', read_only=True, default=None)

    class Meta:
        model = SolutionRelogement
        fields = [
            'id', 'dossier_relogement', 'type_solution', 'type_solution_libelle',
            'titre_occupation', 'titre_occupation_libelle', 'point', 'point_nom', 'offre',
            'offre_titre', 'adresse', 'commune_code', 'commune_nom', 'hebergeur',
            'hebergeur_contact', 'date_debut', 'date_fin_prevue', 'date_fin_effective',
            'motif_fin', 'loyer_mensuel', 'reste_a_charge', 'prise_en_charge_par',
            'commentaire', 'en_cours', 'jours_restants', 'date_creation',
        ]
        read_only_fields = ['id', 'date_creation']


class DossierRelogementSerializer(serializers.ModelSerializer):
    """Un foyer à reloger, avec son parcours complet.

    Les solutions sont servies AVEC le dossier : un suivi se lit en parcourant ce qu'une
    famille a traversé, pas en ouvrant six fiches."""

    solutions = SolutionRelogementSerializer(many=True, read_only=True)
    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)
    crise_nom = serializers.CharField(source='crise.name', read_only=True, default=None)
    institution_nom = serializers.CharField(
        source='institution.nom', read_only=True, default=None)
    nombre_personnes = serializers.IntegerField(read_only=True)
    solution_courante = serializers.SerializerMethodField()

    class Meta:
        model = DossierRelogement
        fields = [
            'id', 'crise', 'crise_nom', 'institution', 'institution_nom', 'nom_referent',
            'telephone_referent', 'email_referent', 'nombre_adultes', 'nombre_enfants',
            'nombre_personnes', 'personnes_vulnerables', 'animaux', 'besoin_pmr',
            'commune_origine_code', 'commune_origine_nom', 'demande', 'dossier', 'habitation',
            'statut', 'statut_libelle', 'accompagnement', 'date_ouverture', 'date_cloture',
            'solutions', 'solution_courante', 'date_creation', 'date_maj',
        ]
        read_only_fields = ['id', 'date_creation', 'date_maj']

    def get_solution_courante(self, obj):
        courante = obj.solution_courante
        return SolutionRelogementSerializer(courante, context=self.context).data \
            if courante else None


# ══ Planning d'équipe ══════════════════════════════════════════════════════════════════════

class CreneauEquipeSerializer(serializers.ModelSerializer):
    """Une case du planning : une personne, une équipe, un jour, un créneau."""

    nom = serializers.SerializerMethodField()
    statut_libelle = serializers.CharField(source='get_statut_display', read_only=True)
    creneau_libelle = serializers.CharField(source='get_creneau_display', read_only=True)
    equipe_nom = serializers.CharField(source='equipe.name', read_only=True, default=None)
    point_nom = serializers.CharField(source='point.nom', read_only=True, default=None)
    mission_titre = serializers.CharField(
        source='mission.titre', read_only=True, default=None)

    class Meta:
        model = CreneauEquipe
        fields = [
            'id', 'equipe', 'equipe_nom', 'utilisateur', 'nom', 'date', 'creneau',
            'creneau_libelle', 'statut', 'statut_libelle', 'role', 'point', 'point_nom',
            'mission', 'mission_titre', 'crise', 'commentaire', 'date_creation',
        ]
        read_only_fields = ['id', 'date_creation']

    def get_nom(self, obj):
        return nom_affichable(obj.utilisateur, self.context.get('request')) \
            or obj.utilisateur.email


class NotificationApplicationSerializer(serializers.ModelSerializer):
    """Une notification telle que l'application la lit.

    La campagne est rendue AVEC la réponse déjà donnée : l'écran doit pouvoir dire « vous avez
    répondu » sans second appel, et surtout ne pas reproposer de répondre à qui l'a fait."""

    genre_libelle = serializers.CharField(source='get_genre_display', read_only=True)
    institution_nom = serializers.SerializerMethodField()
    campagne = serializers.SerializerMethodField()

    class Meta:
        model = NotificationApplication
        fields = ['id', 'genre', 'genre_libelle', 'titre', 'corps', 'urgent',
                  'institution_nom', 'campagne', 'date_creation', 'date_remise', 'date_vue',
                  'date_lue', 'date_reponse']
        read_only_fields = fields

    def get_institution_nom(self, obj):
        institution = obj.institution
        return (institution.nom_affichage or institution.nom) if institution else None

    def get_campagne(self, obj):
        campagne = obj.campagne
        if campagne is None:
            return None
        cibles = self.context.get('cibles') or {}
        cible = cibles.get(campagne.id)
        return {
            'id': campagne.id,
            'periode_debut': campagne.periode_debut,
            'periode_fin': campagne.periode_fin,
            'cloturee': campagne.statut == StatutCampagne.CLOTUREE,
            'repondu': bool(cible and cible.etat == EtatCible.A_REPONDU),
            'creneaux_declares': cible.creneaux_declares if cible else 0,
        }
