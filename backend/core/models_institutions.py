# Institutions, contacts, rôles opérationnels, délégations, amorçage des collectivités.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.utils import timezone
from django.db import models
from core.validators import validate_image_file
from .validators import validate_identity_document_file, validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField
from .file_crypto import get_encrypted_file_storage
from .models_base import institution_branding_path, EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_territoire import TYPES_COLLECTIVITE_TERRITORIALE, _assurer_zone_mon_territoire, Zone
from .models_crises import Crisis
from .models_referentiels import Competence


class InstitutionType(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    code = models.CharField(
        max_length=50,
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

    # Fermé par défaut : une association n'agit sur une crise qu'après validation d'une autorité
    # locale ; vrai pour les services publics.
    est_public = models.BooleanField(default=False)

    def __str__(self):
        return self.libelle


class EchelonIntervention(models.TextChoices):
    """Étendue d'intervention d'une association, du plus proche au plus large, comptée depuis la
    commune de son siège (décision de Sylvain du 26/11/2026)."""
    COMMUNE = "COMMUNE", "Commune du siège"
    #: Un cercle autour du centre de la commune du siège, rayon en kilomètres
    #: (Institution.rayon_intervention_km, 15/12/2026).
    RAYON = "RAYON", "Rayon autour du siège"
    EPCI = "EPCI", "Intercommunalité"
    DEPARTEMENT = "DEPARTEMENT", "Département"
    REGION = "REGION", "Région"
    ZONE = "ZONE", "Zone de défense"
    NATIONAL = "NATIONAL", "National (outre-mer compris)"


class Institution(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    nom = models.CharField(
        max_length=255,
        unique=True
    )

    type = models.ForeignKey(
        InstitutionType,
        on_delete=models.PROTECT,
        related_name="institutions"
    )

    # Canal phonie de la cellule de crise de l'institution.
    #: Plan de canaux phonie (13/12/2026, core/phonie.py) : talkies PMR446 (canal 1-16, code
    #: CTCSS 0-38, 0 = sans code) et CB (canal 1-40, modulation). Rien n'est transmis par la
    #: plateforme : c'est le réglage à faire sur les postes, affiché sur les fiches.
    phonie_pmr446_canal = models.PositiveSmallIntegerField(null=True, blank=True)
    phonie_pmr446_code = models.PositiveSmallIntegerField(default=0)
    phonie_cb_canal = models.PositiveSmallIntegerField(null=True, blank=True)
    phonie_cb_modulation = models.CharField(max_length=3, blank=True, default="FM")

    description = EncryptedTextField(
        blank=True,
        null=True
    )

    telephone = EncryptedTextField(
        max_length=30,
        blank=True,
        null=True
    )

    email = EncryptedEmailField(
        blank=True,
        null=True
    )

    adresse = EncryptedTextField(
        blank=True,
        null=True
    )

    # Posée au rattachement d'un compte AUT_LOCALE (institution_attachment.py) : vue mairie.
    commune_code = models.CharField(
        max_length=10,
        blank=True,
        null=True
    )

    commune_nom = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    # Saisi à la main dans l'édition de l'institution, jamais recalculé.
    commune_code_postal = models.CharField(
        max_length=10,
        blank=True,
        null=True,
        help_text="Code postal de la commune de l'institution — utile pour distinguer des "
                   "communes homonymes, jamais recalculé automatiquement.",
    )

    # ── Rattachement à une institution mère ─────────────────────────────────────────────
    # Posé le 12/11/2026 : jusque-là, n'importe quel compte institutionnel créait des
    # institutions FLOTTANTES, au même rang que les mairies du référentiel national — d'où
    # les « Mairie debug test » qui traînent dans la liste.
    #
    # Les deux cas légitimes, nommés par Sylvain, sont tous deux des rattachements :
    #
    # - une collectivité crée ses satellites administratifs : CCAS/CIAS, médiathèque
    #   municipale, régie — des entités réelles, distinctes de la mairie, mais qui en
    #   dépendent ;
    # - une association crée ses échelons : un comité départemental sous l'association
    #   nationale.
    #
    # Dans les deux cas, la fille n'existe QUE sous sa mère. Le champ le dit, et
    # `InstitutionViewSet.perform_create` le pose d'office à partir du compte créateur — on
    # ne demande pas à l'utilisateur de déclarer un rattachement qu'il n'a pas le choix de
    # mettre ailleurs.
    #
    # PROTECT : supprimer une mère qui a des filles effacerait leur rattachement en silence,
    # et avec lui la seule trace de qui en répond.
    #: Le relevé des stocks et du parc chaque matin, même sans changement (16/12/2026) ; sinon
    #: il ne part que si quelque chose est apparu ou a disparu.
    releve_quotidien_toujours = models.BooleanField(default=False)
    institution_parente = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True,
        related_name="institutions_filles",
        help_text="Institution dont celle-ci dépend : CCAS ou médiathèque sous une mairie, "
                   "comité départemental sous une association nationale. Vide pour une "
                   "institution de plein exercice (mairie, préfecture, association tête de "
                   "réseau).",
    )

    #: Ce que l'institution a déjà et qui peut servir en cas de crise : clés du catalogue
    #: `core/atouts.py` (« SALLE_ACCUEIL », « CUISINE », « LOISIRS »…). Une proposition, jamais
    #: un engagement : cocher « cantine scolaire » dit qu'il existe une cuisine et à qui en
    #: parler, pas qu'un repas est promis.
    atouts = models.JSONField(default=list, blank=True)

    # Dénormalisés par save() à chaque changement de commune_code.
    epci_code = models.CharField(max_length=10, null=True, blank=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True)
    region_code = models.CharField(max_length=3, null=True, blank=True)

    class SecteurNiveau(models.TextChoices):
        COMMUNE = "commune", "Communal"
        EPCI = "epci", "Intercommunal (EPCI)"
        DEPARTEMENT = "departement", "Départemental"
        REGION = "region", "Régional"
        NATIONAL = "national", "National"

    # Force le niveau de secteur (comptes de test uniquement) ; null = niveau déduit du type.
    secteur_override = models.CharField(
        max_length=20, choices=SecteurNiveau.choices, null=True, blank=True,
        help_text="Force le niveau de secteur (vue_secteur) pour cette institution, quel que "
                   "soit son type — usage test uniquement, laisser vide sinon.",
    )

    # Niveau effectif et nom lisible, dénormalisés avec les codes ci-dessus (affichage « Ma zone
    # est : »).
    secteur_niveau_effectif = models.CharField(max_length=20, null=True, blank=True)
    secteur_nom = models.CharField(max_length=255, null=True, blank=True)

    #: Alertes automatiques au-delà du secteur (18/12/2026). Structure départementale : les
    #: alertes des départements voisins (table Departement), mêmes seuils. Commune (ou
    #: intercommunalité) : les alertes sur tout son département, avec ses propres seuils (les
    #: règles de portée DEPARTEMENT).
    alertes_departements_voisins = models.BooleanField(default=False)
    alertes_departement = models.BooleanField(default=False)

    #: Jusqu'où une association peut être sollicitée, ou proposer elle-même son intervention
    #: (26/11/2026) : un échelon compté depuis la commune du siège. Par défaut, elle-même (sa
    #: commune). Changé librement par son bureau. Voir core/adhesion_association.py.
    echelon_intervention = models.CharField(
        max_length=12, choices=EchelonIntervention.choices, default=EchelonIntervention.COMMUNE)
    #: Rayon en kilomètres, compté depuis le centre de la commune du siège ; ne sert qu'avec
    #: l'échelon RAYON (15/12/2026). Une commune est dans l'étendue si son centre est dans le cercle.
    rayon_intervention_km = models.PositiveSmallIntegerField(null=True, blank=True)

    def save(self, *args, **kwargs):
        from .commune_obligatoire import verrouiller
        verrouiller(self)
        # Un enregistrement partiel de la commune emporte ce qui s'en déduit : sinon le code était
        # écrit sans le secteur, et l'institution restait sans périmètre (31/12/2026).
        partiels = kwargs.get("update_fields")
        if partiels is not None and "commune_code" in partiels:
            kwargs["update_fields"] = {*partiels, "epci_code", "departement_code", "region_code",
                                       "secteur_niveau_effectif", "secteur_nom"}
        if self.commune_code:
            from .geo_lookup import commune_from_code, commune_secteur_codes, epci_nom_from_code
            from .geo_reference import DEPARTEMENTS, REGIONS, SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION

            # Les trois codes sont DÉNORMALISÉS depuis la commune (voir
            # commune_secteur_codes) : la commune fait foi, et on ne rejoint pas `Commune` à
            # chaque lecture.
            #
            # Mais une résolution qui ÉCHOUE ne vaut pas une résolution vide. `_resolve_commune`
            # interroge geo.api.gouv.fr avec un budget d'appels et une temporisation : quand le
            # budget est épuisé ou le service indisponible, elle rend des codes vides. Les
            # recopier tels quels effaçait un rattachement qu'on connaissait — perte silencieuse
            # d'information, et cause de l'échec intermittent de
            # test_un_niveau_epci_borne_sur_l_intercommunalite (10/11/2026) : le test posait un
            # `epci_code`, `save()` le jetait, et le périmètre tombait à « aucune ».
            #
            # Donc : la valeur calculée gagne quand elle existe, sinon on garde ce qu'on a. Une
            # commune française appartient toujours à un EPCI depuis 2017, et un changement
            # d'EPCI donne un code non vide : le cas « résolu, et réellement sans EPCI » que
            # cette règle ne distingue pas n'existe pas en pratique.
            secteur = commune_secteur_codes(self.commune_code)
            for champ in ("epci_code", "departement_code", "region_code"):
                calcule = secteur.get(champ)
                if calcule or not getattr(self, champ, None):
                    setattr(self, champ, calcule)

            type_code = (self.type.code or "").upper() if self.type_id else ""
            niveau = self.secteur_override or SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION.get(type_code, "commune")
            self.secteur_niveau_effectif = niveau
            if niveau == "commune":
                self.secteur_nom = self.commune_nom or commune_from_code(self.commune_code)
            elif niveau == "epci":
                self.secteur_nom = epci_nom_from_code(self.epci_code)
            elif niveau == "departement":
                self.secteur_nom = DEPARTEMENTS.get(self.departement_code)
            elif niveau == "region":
                self.secteur_nom = REGIONS.get(self.region_code)
            elif niveau == "national":
                self.secteur_nom = "France entière"
        super().save(*args, **kwargs)
        if self.commune_code and self.type_id:
            type_code = (self.type.code or "").upper()
            if type_code in TYPES_COLLECTIVITE_TERRITORIALE:
                _assurer_zone_mon_territoire(self)

    actif = models.BooleanField(
        default=True
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    # Convention de sous-traitance RGPD (art. 28), acceptée une fois par institution par son
    # premier compte autorité locale ; convention_version identifie le texte accepté
    # (core/convention_sous_traitance.py).
    convention_sous_traitance_acceptee_le = models.DateTimeField(null=True, blank=True)
    convention_sous_traitance_acceptee_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="conventions_sous_traitance_acceptees",
    )
    convention_sous_traitance_version = models.CharField(max_length=10, blank=True)

    # Marque blanche (core/branding.py) ; vide = valeurs Assista-Crise. En clair : informations
    # publiques.
    nom_affichage = models.CharField(
        max_length=255, blank=True,
        help_text="Nom affiché en marque blanche (header, emails...). Vide = utilise `nom`.",
    )
    logo = models.ImageField(
        upload_to=institution_branding_path, max_length=255, null=True, blank=True,
        validators=[validate_image_file],
    )
    couleur_primaire = models.CharField(max_length=7, blank=True, help_text="Couleur hex, ex: #3c4d81.")
    couleur_secondaire = models.CharField(max_length=7, blank=True, help_text="Couleur hex, ex: #2ea3f2.")
    police_titre = models.CharField(max_length=100, blank=True, help_text="Police Google Fonts pour les titres, ex: Quicksand.")
    police_texte = models.CharField(max_length=100, blank=True, help_text="Police Google Fonts pour le texte courant, ex: Open Sans.")
    email_reply_to = EncryptedEmailField(blank=True, help_text="Reply-To des emails envoyés au nom de cette institution.")

    # Adresse de serveur Matrix à SAISIR dans Element X, pour les membres de cette institution.
    # Vide = MATRIX_SERVER_NAME, l'adresse partagée.
    #
    # Distinct du `server_name` de Synapse, et c'est TOUT l'intérêt : Synapse n'a qu'un seul
    # `server_name`, inscrit dans chaque identifiant d'utilisateur et de salon, et il ne sait pas
    # en héberger deux — les comptes restent donc `@…:matrix.assista-crise.fr`. Mais le POINT
    # D'ENTRÉE, lui, peut porter le domaine du partenaire : le proxy sert déjà
    # `matrix.reserve-resilience.org` vers le même Synapse, avec son propre certificat (voir
    # proxy/nginx.conf). Les deux usages de MATRIX_SERVER_NAME étaient confondus avant le
    # 11/11/2026 — l'identité et l'adresse à taper — ce qui faisait croire que rien n'était
    # personnalisable.
    matrix_hostname = models.CharField(
        max_length=255, blank=True,
        help_text="Adresse de serveur Matrix à saisir dans Element X (ex: "
                   "matrix.exemple.org). Vide = adresse partagée. Le domaine doit être servi "
                   "par le proxy et couvert par son certificat, sinon Element ne s'y connecte "
                   "pas.",
    )

    # Affiche la case « rejoindre la réserve » à l'inscription quand le Host résout vers cette
    # institution.
    reserve_active = models.BooleanField(default=False)

    # Délégation de gestion (core/delegation_gestion.py, 21/11/2026) : une collectivité créée ou
    # amenée sur la plateforme par une AASC qui l'exploite pour elle. Rompre la convention ne
    # lui laisse alors que l'export de ses données (elle en reste propriétaire). Vide : la
    # collectivité utilise la plateforme par elle-même, une délégation retirée ne lui coupe rien.
    acces_fourni_par = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="institutions_fournies",
        help_text="AASC qui fournit l'accès à la plateforme à cette collectivité.",
    )

    def __str__(self):
        return self.nom


class InstitutionWebDomaine(EnvironmentScopedModel):
    """Nom d'hôte web (marque blanche) résolu vers cette institution par core/branding.py.
    Distinct d'InstitutionDomaine (domaine email, rattachement automatique). Déclarer chaque
    Host réellement visité, y compris un CNAME."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="domaines_web")
    hostname = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return self.hostname


class JournalCollectivite(EnvironmentScopedModel):
    """Main courante de la Vue Ma Collectivité : entrées immuables (pas de route update/delete)
    et journalisées dans AuditLog."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="journal_entries")
    # Rattaché à une crise : une institution peut être impliquée sur plusieurs crises. Nullable
    # depuis le backfill (migrations 0119/0120).
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="journal_entries")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="journal_entries")
    # Chiffré depuis le 16/11/2026 : le journal de bord cite des personnes, et il se nourrit
    # désormais des messages des équipes (cellule de crise, « Porter au journal »).
    contenu = EncryptedTextField()
    date_creation = models.DateTimeField(auto_now_add=True)

    # 29/11/2026 -- main courante conforme aux guides (PCS 2024 annexe 8, instruction Justice
    # annexe 4) : chaque entrée est numérotée par crise et par institution, porte l'heure ET
    # l'origine de l'information, une catégorie et une importance, et renvoie à l'objet de la
    # cellule qui l'a produite (décision, action, point, posture…). Voir core/main_courante_cellule.py.
    class Categorie(models.TextChoices):
        INFORMATION = "INFORMATION", "Information"
        DECISION = "DECISION", "Décision"
        ACTION = "ACTION", "Action"
        POINT = "POINT", "Point de situation"

    class Importance(models.TextChoices):
        NORMALE = "NORMALE", "Normale"
        IMPORTANTE = "IMPORTANTE", "Importante"
        CRITIQUE = "CRITIQUE", "Critique"

    numero = models.PositiveIntegerField(null=True, blank=True)
    categorie = models.CharField(max_length=12, choices=Categorie.choices, default=Categorie.INFORMATION)
    importance = models.CharField(max_length=10, choices=Importance.choices, default=Importance.NORMALE)
    #: D'où vient l'information (« appel de la gendarmerie », « équipe Rive-de-Gier »…). Chiffré :
    #: c'est souvent un nom.
    origine = EncryptedTextField(blank=True, default="")
    #: L'objet de la cellule qui a produit l'entrée (type de modèle, identifiant), en clair.
    lien_type = models.CharField(max_length=40, blank=True, default="")
    lien_id = models.CharField(max_length=64, blank=True, default="")
    #: Écrite par l'application (décision, posture, alerte…) plutôt que saisie à la main.
    automatique = models.BooleanField(default=False)
    #: APK pilotage hors connexion (01/12/2026) : l'heure réelle d'une entrée saisie sans réseau et
    #: remise au retour de la data. `date_creation` reste l'heure de réception par le serveur.
    date_evenement = models.DateTimeField(null=True, blank=True)
    #: Clé tirée par l'appareil qui a saisi l'entrée hors connexion : un renvoi (réseau coupé
    #: pendant la réponse) rend l'entrée déjà reçue au lieu d'en créer une seconde. En clair : un
    #: identifiant aléatoire, rien de personnel.
    cle_client = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        constraints = [
            models.UniqueConstraint(fields=["crise", "institution", "numero"], name="journal_numero_unique",
                                    condition=models.Q(numero__isnull=False)),
            models.UniqueConstraint(fields=["institution", "cle_client"], name="journal_cle_client_unique",
                                    condition=models.Q(cle_client__isnull=False)),
        ]

    def __str__(self):
        return f"{self.institution.nom} — {timezone.localtime(self.date_creation):%d/%m/%Y %H:%M}"


class RoleOperationnel(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    code = models.CharField(
        max_length=50,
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


class InstitutionCompetence(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="competences"
    )

    competence = models.ForeignKey(
        Competence,
        on_delete=models.CASCADE,
        related_name="institutions"
    )

    active = models.BooleanField(
        default=True
    )

    date_debut = models.DateTimeField(
        auto_now_add=True
    )

    date_fin = models.DateTimeField(
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    class Meta:

        constraints = [

            models.UniqueConstraint(
                fields=[
                    "institution",
                    "competence"
                ],
                name=
                "uq_institution_competence"
            )

        ]

    def __str__(self):

        return (
            f"{self.institution.nom}"
            f" - "
            f"{self.competence.nom}"
        )


class AffectationRoleOperationnel(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="affectations_roles"
    )

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="affectations_roles"
    )

    competence = models.ForeignKey(
        Competence,
        on_delete=models.CASCADE,
        related_name="affectations_roles",
        null=True,
        blank=True,
        help_text="Thème sur lequel cette personne opère. Peut rester vide juste après "
                   "l'activation du compte, avant que les thèmes ne soient précisés.",
    )

    role = models.ForeignKey(
        RoleOperationnel,
        on_delete=models.PROTECT,
        related_name="affectations"
    )

    actif = models.BooleanField(
        default=True
    )

    date_debut = models.DateTimeField(
        auto_now_add=True
    )

    date_fin = models.DateTimeField(
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    # Zone et responsabilité de la personne pour ce rôle (catalogue Zone de l'institution).
    zone = models.ForeignKey(
        "Zone", on_delete=models.SET_NULL, null=True, blank=True, related_name="affectations_roles",
    )
    zone_precise = gis_models.PolygonField(
        srid=4326, null=True, blank=True,
        help_text="Dessin optionnel, propre à cette affectation — indépendant de Zone.zone_precise "
                   "si `zone` est aussi renseignée (ex: un périmètre plus fin que la zone cataloguée).",
    )
    responsabilite = EncryptedTextField(
        max_length=255, blank=True, null=True,
        help_text="Intitulé libre du périmètre de responsabilité (ex: \"Coordination hébergement "
                   "secteur nord\") — distinct du rôle (fonction) et du thème (compétence).",
    )

    class Meta:

        constraints = [

            models.UniqueConstraint(
                fields=[
                    "utilisateur",
                    "institution",
                    "competence",
                    "role"
                ],
                name=(
                    "uq_affectation_role"
                )
            )

        ]

    def __str__(self):

        return (
            f"{self.utilisateur} - "
            f"{self.role.libelle}"
        )

class DisponibiliteOperationnelle(
    EnvironmentScopedModel
):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    affectation = models.ForeignKey(
        AffectationRoleOperationnel,
        on_delete=models.CASCADE,
        related_name="disponibilites"
    )

    disponible = models.BooleanField(
        default=True
    )

    # Début de la PÉRIODE déclarée, et non l'instant de la déclaration : deux choses
    # différentes, et les confondre rendait le modèle incapable d'exprimer « je suis disponible
    # le 5 novembre ». `auto_now_add` écrasait systématiquement la valeur par l'heure de
    # création, si bien qu'on ne pouvait dire que « disponible à partir de maintenant jusqu'à
    # telle date » — donc aucune grille prospective, alors que c'est exactement ce qu'une
    # association regarde pour armer une garde (voir DisponibiliteOperationnelleViewSet.grille).
    #
    # Corrigé le 28/10/2026 sans risque : la table était vide et aucun écran ne l'alimentait.
    # Quatre autres modèles partagent cette forme (InstitutionCompetence,
    # AffectationCompetence, AffectationRoleOperationnel, DelegationCompetence) et ne sont PAS
    # touchés : pour eux « depuis quand cela vaut » est bien l'instant de création, et ils
    # portent des données réelles.
    date_debut = models.DateTimeField(
        default=timezone.now,
        help_text="Début de la période de disponibilité déclarée.",
    )

    date_fin = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Fin de la période. Vide = permanence ouverte, sans terme.",
    )

    # Quand la déclaration a été faite. Null sur les lignes antérieures à ce champ : leur
    # `date_debut` ÉTAIT leur date de création, prétendre la connaître autrement serait
    # inventer.
    date_creation = models.DateTimeField(auto_now_add=True, null=True)

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    class Meta:

        ordering = [
            "-date_debut"
        ]

        constraints = [

            models.UniqueConstraint(
                fields=[
                    "affectation"
                ],
                condition=models.Q(
                    date_fin__isnull=True
                ),
                name="uq_disponibilite_active"
            )

        ]

    def __str__(self):

        return (
            f"{self.affectation} - "
            f"{'DISPONIBLE' if self.disponible else 'NON_DISPONIBLE'}"
        )


class DelegationCompetence(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    institution_source = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="delegations_emises"
    )

    institution_cible = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="delegations_recues"
    )

    competence = models.ForeignKey(
        Competence,
        on_delete=models.CASCADE,
        related_name="delegations"
    )

    crise = models.ForeignKey(
        Crisis,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="delegations_competences"
    )

    active = models.BooleanField(
        default=True
    )

    date_debut = models.DateTimeField(
        auto_now_add=True
    )

    date_fin = models.DateTimeField(
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    # Secteur délégué : toute la crise (champs vides), départements, communes ou polygone, comme
    # Team.
    departements = models.JSONField(
        default=list, blank=True,
        help_text="Liste de codes département (ex: ['38', '73']).",
    )
    communes = models.JSONField(
        default=list, blank=True,
        help_text="Liste de codes commune INSEE (ex: ['38185']), plus précis que le département.",
    )
    zone_precise = gis_models.PolygonField(
        srid=4326, null=True, blank=True,
        help_text="Zone dessinée à la main, la plus précise des trois niveaux.",
    )

    class Meta:

        constraints = [

            models.UniqueConstraint(
                fields=[
                    "institution_source",
                    "institution_cible",
                    "competence",
                    "crise"
                ],
                name=(
                    "uq_delegation_competence"
                )
            )

        ]

    def __str__(self):

        if self.crise:

            return (
                f"{self.institution_source.nom}"
                f" -> "
                f"{self.institution_cible.nom}"
                f" ({self.competence.nom})"
                f" [{self.crise.name}]"
            )

        return (
            f"{self.institution_source.nom}"
            f" -> "
            f"{self.institution_cible.nom}"
            f" ({self.competence.nom})"
        )

class DelegationGestion(EnvironmentScopedModel):
    """Une collectivité confie l'exploitation de la plateforme, sur son territoire, à une AASC.

    Demande de Sylvain du 21/11/2026 : « Nous, Réserve Résilience, proposons la solution aux
    mairies, solution que nous exploitons pour eux » ; « les conventions avec la mairie sont
    signées à l'avance » ; « si la mairie rompt la convention, elle ne peut plus qu'exporter ses
    données et ne peut plus utiliser la plateforme ».

    Distincte de DelegationCompetence, qui délègue UNE compétence (souvent sur une crise) : ici
    l'AASC agit avec TOUS les droits de la collectivité, registre des personnes vulnérables
    excepté. Qui agit pour l'AASC n'est jamais recopié : c'est son bureau et l'encadrement de
    ses coordinations qui couvrent la commune, calculés à chaque requête (voir
    delegation_gestion.personnes_qui_agissent). La convention, signée hors plateforme, est
    enregistrée ici comme preuve (référence, date, signataire, document chiffré)."""

    class Statut(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        RETIREE = "RETIREE", "Retirée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    collectivite = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="delegations_gestion_emises")
    aasc = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="delegations_gestion_recues")
    communes = models.JSONField(default=list, blank=True,
                                help_text="Codes INSEE délégués ; vide = tout le territoire de la collectivité.")
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.ACTIVE)

    convention_reference = models.CharField(max_length=120, blank=True, default="")
    convention_signee_le = models.DateField(null=True, blank=True)
    convention_signataire = EncryptedTextField(max_length=200, blank=True, default="")
    convention_signataire_qualite = models.CharField(max_length=120, blank=True, default="")
    date_fin = models.DateField(null=True, blank=True, help_text="Échéance de la convention ; vide = sans échéance.")
    convention_document = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_identity_document_file],
    )

    class Cote(models.TextChoices):
        ASSOCIATION = "ASSOCIATION", "L'association"
        COLLECTIVITE = "COLLECTIVITE", "La collectivité"
        ADMINISTRATEUR = "ADMINISTRATEUR", "L'administrateur de la plateforme"

    creee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # De quel côté la délégation a été enregistrée (22/12/2026) : une association agréée engage
    # seule, sans accord préalable de la collectivité. La trace reste ici, le journal d'audit
    # étant purgé au bout de quelques semaines.
    engagee_par_cote = models.CharField(max_length=15, choices=Cote.choices, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)
    retiree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_retrait = models.DateTimeField(null=True, blank=True)
    motif_retrait = EncryptedTextField(blank=True, default="")

    class Meta:
        ordering = ["-date_creation"]
        constraints = [
            models.UniqueConstraint(
                fields=["collectivite", "aasc"], condition=models.Q(statut="ACTIVE"),
                name="une_delegation_gestion_active_par_couple",
            ),
        ]

    def __str__(self):
        return f"{self.collectivite} → {self.aasc} ({self.statut})"


class AmorcageDepartement(EnvironmentScopedModel):
    """Amorçage d'un département par une AASC sous convention départementale (21/11/2026) :
    répertoires officiels, adresses, risques, sites sensibles (voir core/amorcage_departement.py).
    Une ligne par lancement ; `etapes` garde, pour chacune, son statut, ses comptes et son
    erreur — l'écran le relit, et chaque étape se relance seule."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delegation = models.ForeignKey("DelegationGestion", on_delete=models.CASCADE, related_name="amorcages")
    lance_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    debut = models.DateTimeField(auto_now_add=True)
    fin = models.DateTimeField(null=True, blank=True)
    etapes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-debut"]


class AmorcageCommune(EnvironmentScopedModel):
    """Amorçage d'une commune seule (15/12/2026) : annuaire de crise, adresses, risques, sites
    sensibles et simulations, comme pour un département (voir core/amorcage_commune.py). Une
    ligne par lancement ; `etapes` garde le statut, les comptes et l'erreur de chacune."""

    class Declenchement(models.TextChoices):
        CONVENTION = "CONVENTION", "Signature de la convention"
        BOUTON = "BOUTON", "Demandé depuis le parcours de démarrage"
        RATTRAPAGE = "RATTRAPAGE", "Rattrapage des communes déjà inscrites"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="amorcages_commune")
    commune_code = models.CharField(max_length=10)
    lance_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    declenchement = models.CharField(max_length=12, choices=Declenchement.choices, default=Declenchement.BOUTON)
    debut = models.DateTimeField(auto_now_add=True)
    fin = models.DateTimeField(null=True, blank=True)
    etapes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-debut"]


class ReferentCollectivite(EnvironmentScopedModel):
    """La personne à joindre dans une collectivité, quand ce n'est pas l'adresse officielle
    (21/11/2026) : « peut-être que la mairie ne répondra pas sur l'adresse par défaut, mais tel
    salarié ciblé, dont le conseil départemental donnerait l'adresse, lui répondrait ».
    L'invitation « Rejoindre votre collectivité » part à cette personne en priorité. Données
    personnelles : chiffrées."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.OneToOneField(Institution, on_delete=models.CASCADE, related_name="referent_collectivite")
    nom = EncryptedTextField(max_length=200, blank=True, default="")
    fonction = models.CharField(max_length=120, blank=True, default="")
    email = EncryptedEmailField(null=True, blank=True)
    telephone = EncryptedTextField(null=True, blank=True)
    indique_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_maj = models.DateTimeField(auto_now=True)


class QualiteDesignataire(models.TextChoices):
    """Qualité de celui qui désigne, telle qu'il la déclare sur l'honneur. La plateforme ne peut
    pas vérifier qu'un compte est bien celui du maire : c'est précisément l'office de
    l'attestation sur l'honneur, qui fait porter la responsabilité de la déclaration sur son
    auteur et la rend opposable."""
    MAIRE = "MAIRE", "Maire"
    ADJOINT = "ADJOINT", "Adjoint au maire"
    AGENT = "AGENT", "Personnel de mairie habilité par le maire à désigner"


class HabilitationRegistreVulnerables(EnvironmentScopedModel):
    """Habilitation nominative à tenir le registre communal des personnes vulnérables.

    Exigée par l'**art. R. 121-7 du CASF** : seuls le maire et les agents des services
    municipaux, du CCAS et le cas échéant du CIAS **nommément désignés et habilités** peuvent
    traiter ces données, et ils sont tenus au secret professionnel. Une appartenance d'équipe ne
    vaut pas désignation nominative -- c'est pourquoi cette table remplace, et ne complète pas,
    l'ancien critère « membre de la RCSC ou RESPONSABLE » pour la branche mairie (voir
    core/vulnerabilites.py).

    Deux actes distincts, délibérément séparés :

    1. **La désignation**, portée ici : un maire, un adjoint ou un agent habilité à le faire
       désigne quelqu'un, en attestant sur l'honneur de sa propre qualité. C'est l'acte de la
       collectivité, responsable de traitement.
    2. **L'engagement au secret**, porté par le compte désigné
       (User.engagement_secret_registre_le) : l'acte personnel du désigné. Une habilitation
       dont l'engagement n'est pas signé n'ouvre AUCUNE donnée -- elle ouvre seulement l'écran
       qui fait signer.

    Rien n'est jamais supprimé : une habilitation retirée passe à actif=False avec son motif,
    de sorte qu'on puisse toujours répondre à « qui avait accès au registre le 14 août ? »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE,
        related_name="habilitations_registre_vulnerables",
        help_text="La collectivité détentrice du registre -- c'est elle le responsable de "
                  "traitement, la plateforme n'étant que sous-traitante (RGPD art. 28).",
    )

    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE,
        related_name="habilitations_registre_vulnerables",
        help_text="Le désigné. Son compte doit être rattaché à l'institution : R. 121-7 ne "
                  "permet de désigner que des agents de la commune, du CCAS ou du CIAS.",
    )

    fonction = EncryptedTextField(
        max_length=150, blank=True,
        help_text="Fonction au titre de laquelle la personne est désignée (ex: « agent "
                  "d'accueil du CCAS ») -- trace le besoin d'en connaître de R. 121-8.",
    )

    accordee_par = models.ForeignKey(
        User, on_delete=models.PROTECT,
        related_name="habilitations_registre_accordees",
        help_text="PROTECT et non SET_NULL : une désignation sans désignant n'est plus une "
                  "désignation, et l'effacer viderait la preuve de l'habilitation.",
    )
    qualite_accordant = models.CharField(
        max_length=10, choices=QualiteDesignataire.choices,
    )
    attestation_accordant = models.BooleanField(
        default=False,
        help_text="Attestation sur l'honneur du désignant : il certifie sa qualité et son droit "
                  "de désigner. Une habilitation sans attestation est refusée à la création.",
    )

    date_octroi = models.DateTimeField(auto_now_add=True)
    date_fin = models.DateTimeField(
        null=True, blank=True,
        help_text="Échéance facultative -- utile pour un remplacement saisonnier (plan "
                  "canicule) qui doit se refermer sans qu'on y pense.",
    )

    actif = models.BooleanField(default=True)
    retiree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="habilitations_registre_retirees",
    )
    date_retrait = models.DateTimeField(null=True, blank=True)
    motif_retrait = EncryptedTextField(blank=True)

    class Meta:
        ordering = ["-date_octroi"]
        constraints = [
            # Une seule habilitation vivante par (personne, collectivité) : deux lignes actives
            # rendraient indécidable laquelle fait foi, et le retrait de l'une laisserait
            # l'accès ouvert par l'autre.
            models.UniqueConstraint(
                fields=["institution", "utilisateur"],
                condition=models.Q(actif=True),
                name="habilitation_registre_unique_active",
            ),
        ]
        indexes = [models.Index(fields=["utilisateur", "actif"])]

    def __str__(self):
        return f"Habilitation registre {self.utilisateur} ({self.institution})"

    @property
    def valide(self):
        """Désignation en cours de validité -- indépendamment de l'engagement au secret, qui
        est l'acte de l'autre partie."""
        from django.utils import timezone

        if not self.actif:
            return False
        return self.date_fin is None or self.date_fin > timezone.now()


class ContactInstitution(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="contacts"
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="institutions"
    )

    fonction = EncryptedTextField(
        max_length=255,
        blank=True
    )

    contact_principal = models.BooleanField(
        default=False
    )

    actif = models.BooleanField(
        default=True
    )

    # Zone de l'institution couverte par ce contact (optionnelle).
    zone = models.ForeignKey(
        Zone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contacts",
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    # Gouvernance de l'institution, et non rôle opérationnel de crise : un membre du bureau
    # d'une association administre ses membres, prend en charge les candidatures et valide les
    # étapes d'un recrutement (voir § 5.13 de DOCUMENTATION.md).
    #
    # Porté par le RATTACHEMENT et non par le compte, délibérément : on est au bureau d'UNE
    # association précise. La même personne peut être au bureau des Casques Jaunes et simple
    # membre d'une autre AASC, et les cinq rôles de compte (UserRole) sont globaux — en ajouter
    # un sixième obligerait à rejuger toutes les gardes du projet pour une notion qui n'est pas
    # globale. Ce n'est pas non plus un RoleOperationnel : ceux-là servent l'opérationnel de
    # crise (Responsable, Régulateur, Correspondant sécurité), pas la gouvernance associative.
    membre_bureau = models.BooleanField(
        default=False,
        help_text="Membre du bureau de cette institution : administre les membres et prend en "
                  "charge les candidatures.",
    )
    #: Référent transmissions (17/12/2026) : désigné par le bureau, il gère le parc radio et
    #: les plans de canaux de la structure sans être au bureau.
    referent_transmissions = models.BooleanField(default=False)

    # ── Suivi associatif (voir § 5.12 bis de DOCUMENTATION.md) ─────────────────────────────
    # `actif` reste la question technique « ce rattachement ouvre-t-il des droits ? ».
    # `statut` est la question humaine « où en est cette personne dans l'association ? ».
    # Les deux sont nécessaires et ne se confondent pas : quelqu'un en congé garde ses accès et
    # son ancienneté mais ne doit pas apparaître dans les disponibilités d'une mobilisation.
    class StatutMembre(models.TextChoices):
        ACTIF = "ACTIF", "Actif"
        CONGE = "CONGE", "En congé"
        SORTI = "SORTI", "Sorti de l'association"

    statut = models.CharField(
        max_length=6, choices=StatutMembre.choices, default=StatutMembre.ACTIF,
    )

    date_adhesion = models.DateField(
        null=True, blank=True,
        help_text="Première adhésion à l'association.",
    )

    # Renouvellement annuel SANS cotisation (décision du 28/10/2026 : l'association n'en
    # perçoit pas) : la date dit jusqu'à quand l'adhésion court, pas qu'un paiement a été reçu.
    # Aucun montant n'est stocké, et il ne faut pas en ajouter sans revoir la question : une
    # gestion financière est un autre métier que la préparation de crise.
    adhesion_valide_jusquau = models.DateField(
        null=True, blank=True,
        help_text="Fin de validité de l'adhésion (renouvellement annuel, sans cotisation).",
    )

    # DATE SEULE, et c'est une décision explicite du responsable de traitement (28/10/2026).
    # Ni « apte / inapte », ni restriction, ni le certificat lui-même : ces trois-là révèlent un
    # état de santé (RGPD art. 9), que le projet s'interdit de stocker — voir § 5.11. Une date
    # de fin de validité est un fait administratif sur un document : elle permet d'alerter
    # avant l'échéance sans rien dire de la personne. Ne pas ajouter de champ ici sans reposer
    # la question au porteur du projet.
    aptitude_valide_jusquau = models.DateField(
        null=True, blank=True,
        help_text="Fin de validité du certificat médical. Date seule : aucune information "
                  "d'aptitude ni aucun document n'est conservé.",
    )

    class Meta:

        constraints = [

            models.UniqueConstraint(
                fields=["institution"],
                condition=models.Q(
                    contact_principal=True
                ),
                name="uq_contact_principal_institution"
            ),

            # UN SEUL RATTACHEMENT PAR (personne, institution) — 13/11/2026.
            #
            # N'interdit PAS la multi-appartenance, et c'est tout l'objet de la nuance : une
            # personne à la fois à la mairie de X et dans l'association Y a deux lignes, avec
            # deux institutions différentes. Seule la répétition de la MÊME paire est
            # interdite.
            #
            # Il y en avait 4 en production. Un doublon fausse tout comptage d'effectif, fait
            # apparaître la personne deux fois dans un annuaire, et oblige chaque lecture à se
            # protéger (`_get_or_create_contact_institution` existe pour cette seule raison,
            # après un MultipleObjectsReturned constaté le 02/10/2026). À l'échelle de
            # milliers d'institutions, ces doublons se multiplient en silence.
            models.UniqueConstraint(
                fields=["institution", "utilisateur", "environment"],
                name="uq_rattachement_par_personne_et_institution",
            ),

        ]

    def save(self, *args, **kwargs):
        """Garantit l'invariant : un rattachement actif implique un `User.institution`.

        « Dans quelle institution est cet utilisateur » a deux réponses en base. CETTE relation
        fait autorité, mais une quarantaine d'endroits lisent le raccourci `User.institution` —
        les vues territoriales (`zone_scoping`), l'accès au registre des personnes vulnérables,
        l'estimation des habitations, le branding des emails. Un rattachement créé sans poser le
        raccourci rend donc la personne aveugle à sa propre commune sur une partie de
        l'application, avec pour seule explication « Aucune commune associée à votre institution :
        contactez un administrateur » — alors que l'administrateur vient de la rattacher.

        C'est arrivé : `ContactInstitutionViewSet` créait la ligne sans passer par
        `grant_institution_and_demo_access`. Corriger ce chemin-là ne suffit pas, parce que le
        prochain chemin de rattachement pourra l'oublier à son tour, et le symptôme est
        silencieux. On tient donc l'invariant ICI, au seul endroit par lequel toute création
        passe forcément.

        Volontairement MINIMAL : seul le raccourci est posé. L'accueil complet (équipe de
        l'institution, accès à la zone de démonstration, email de messagerie) reste dans
        `grant_institution_and_demo_access`, qui a besoin d'une requête HTTP — ce filet n'en a
        pas et ne doit ni envoyer d'email ni dépendre du réseau.

        Jamais de détournement : le raccourci n'est posé que s'il est VIDE, donc un profil
        membre de plusieurs collectivités garde le contexte « Vue Ma Collectivité » qu'il a
        choisi."""
        # Sorti de l'association ⇒ le rattachement ne doit plus ouvrir de droits. Laisser les
        # deux divergents produirait un ancien membre qui garde ses accès, ce qu'aucun écran ne
        # montrerait : `statut` est lisible par le bureau, `actif` par le contrôle d'accès.
        if self.statut == self.StatutMembre.SORTI:
            self.actif = False
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = list(set(kwargs["update_fields"]) | {"actif"})

        super().save(*args, **kwargs)
        if not self.utilisateur_id or not self.institution_id:
            return
        if not self.actif:
            self.retirer_les_droits()
            return
        # Relu en base plutôt que depuis `self.utilisateur` : l'instance en mémoire peut être
        # périmée (rattachement posé entre-temps par un autre chemin), et on ne veut surtout
        # pas écraser un contexte déjà choisi.
        User.objects.filter(pk=self.utilisateur_id, institution__isnull=True).update(
            institution_id=self.institution_id)

    def retirer_les_droits(self):
        """Le rattachement ne vaut plus (désactivé, sorti, supprimé) : ce qu'il ouvrait se ferme
        avec lui (23/12/2026). Rien ne le faisait : l'agent retiré de la mairie gardait
        `User.institution`, donc « Ma collectivité », et son habilitation au registre des
        personnes vulnérables restait vivante.

        Sans effet tant qu'un autre rattachement actif à la MÊME institution existe (l'autre
        zone, réel ou démonstration). Le raccourci passe sur un autre rattachement actif s'il y
        en a un, sinon il est vidé. Le type du compte n'est pas rétrogradé : il peut tenir à une
        autre institution, et sans rattachement il n'ouvre plus aucun périmètre."""
        if not self.utilisateur_id or not self.institution_id:
            return
        autres = ContactInstitution.objects.filter(utilisateur_id=self.utilisateur_id, actif=True).exclude(pk=self.pk)
        if autres.filter(institution_id=self.institution_id).exists():
            return
        maintenant = timezone.now()
        suivant = autres.order_by("date_creation").values_list("institution_id", flat=True).first()
        User.objects.filter(pk=self.utilisateur_id, institution_id=self.institution_id).update(
            institution_id=suivant)
        for habilitation in HabilitationRegistreVulnerables.objects.filter(
                utilisateur_id=self.utilisateur_id, institution_id=self.institution_id, actif=True):
            habilitation.actif = False
            habilitation.date_retrait = maintenant
            habilitation.motif_retrait = "Rattachement à l'institution retiré."   # champ chiffré : par save()
            habilitation.save(update_fields=["actif", "date_retrait", "motif_retrait"])
        AffectationRoleOperationnel.objects.filter(
            utilisateur_id=self.utilisateur_id, institution_id=self.institution_id, actif=True,
        ).update(actif=False, date_fin=maintenant)


class InstitutionDomaine(EnvironmentScopedModel):

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE
    )

    domaine = models.CharField(
        max_length=255,
        unique=True
    )

    valide = models.BooleanField(
        default=True
    )
