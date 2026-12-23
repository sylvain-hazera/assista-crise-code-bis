# Personnes recherchées, personnes vulnérables, déclarations de sécurité.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField, EncryptedJSONField
from .coffre import ScelleTextField
from .models_base import (
    secure_recherche_personne_photo_path,
    EnvironmentScopedModel,
    secure_recherche_photo_path,
)
from .models_comptes import User
from .models_territoire import Zone
from .models_crises import Crisis
from .models_points import RegistrePresence


class RecherchePersonne(EnvironmentScopedModel):

    class Source(models.TextChoices):
        DOMICILE = "DOMICILE", "Domicile"
        EHPAD = "EHPAD", "EHPAD"

    class Statut(models.TextChoices):
        RECHERCHE = "RECHERCHE", "Recherche"
        RETROUVEE = "RETROUVEE", "Retrouvée"
        ARCHIVEE = "ARCHIVEE", "Archivée"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    nom = EncryptedTextField(max_length=255)

    prenom = EncryptedTextField(max_length=255)

    age = models.IntegerField()

    photo = models.ImageField(
        upload_to=secure_recherche_personne_photo_path,
        max_length=255,
        blank=True,
        null=True,
        validators=[validate_image_file],
    )

    description = EncryptedTextField(
        blank=True,
        null=True
    )

    source = models.CharField(
        max_length=20,
        choices=Source.choices
    )

    ville = EncryptedTextField(
        max_length=255
    )

    adresse = EncryptedTextField(
        blank=True,
        null=True
    )

    ehpad_nom = EncryptedTextField(
        max_length=255,
        blank=True,
        null=True
    )

    ehpad_adresse = EncryptedTextField(
        blank=True,
        null=True
    )

    contact_nom = EncryptedTextField(
        max_length=255
    )

    createur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="recherches_personnes"
    )

    #: La collectivité ou la structure qui a enregistré cette fiche À LA DEMANDE de la personne
    #: (au téléphone, au guichet) — voir core/standard_crise.py. Vide : déposée par elle-même.
    enregistre_pour_autrui_par = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    contact_email = EncryptedEmailField()

    contact_telephone = EncryptedTextField(
        max_length=50
    )

    statut = models.CharField(
        max_length=20,
        choices=Statut.choices,
        default=Statut.RECHERCHE
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    date_retrouvee = models.DateTimeField(
        null=True,
        blank=True
    )

    retrouve_par = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="personnes_retrouvees"
    )

    commentaire_retrouvee = EncryptedTextField(
        blank=True,
        null=True
    )

    vue_publique = models.BooleanField(
        default=True
    )

    crise = models.ForeignKey(
        Crisis,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recherches_personnes"
    )


class RecherchePersonneCommentaire(
    EnvironmentScopedModel
):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    recherche = models.ForeignKey(
        RecherchePersonne,
        on_delete=models.CASCADE,
        related_name="commentaires"
    )

    auteur = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    commentaire = EncryptedTextField()

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

class RecherchePersonneHistorique(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    recherche = models.ForeignKey(
        RecherchePersonne,
        on_delete=models.CASCADE,
        related_name="historique"
    )

    auteur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    evenement = models.CharField(
        max_length=255
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.evenement

class RecherchePersonnePhoto(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    recherche = models.ForeignKey(
        RecherchePersonne,
        on_delete=models.CASCADE,
        related_name="photos"
    )

    fichier = models.ImageField(
        upload_to=secure_recherche_photo_path,
        max_length=255,
        validators=[validate_image_file]
    )

    auteur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        max_length=255,
        blank=True
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):

        return (
            f"{self.recherche.nom} "
            f"{self.recherche.prenom}"
        )


class RecherchePersonneCommentairePhoto(
    EnvironmentScopedModel
):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    commentaire = models.ForeignKey(
        RecherchePersonneCommentaire,
        on_delete=models.CASCADE,
        related_name="photos"
    )

    fichier = models.ImageField(
        upload_to=secure_recherche_photo_path,
        max_length=255,
        validators=[validate_image_file]
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

class RecherchePersonneLecture(
    EnvironmentScopedModel
):

    recherche = models.ForeignKey(
        RecherchePersonne,
        on_delete=models.CASCADE,
        related_name="lectures"
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="lectures_recherches"
    )

    date_derniere_lecture = models.DateTimeField(
        null=True,
        blank=True
    )

    date_dernier_acquittement = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        unique_together = (
            "recherche",
            "utilisateur"
        )

class RecherchePersonneLectureHistorique(
    EnvironmentScopedModel
):

    recherche = models.ForeignKey(
        RecherchePersonne,
        on_delete=models.CASCADE,
        related_name="historique_lectures"
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="historique_lectures_recherches"
    )

    class ActionLecture(
        models.TextChoices
    ):
        LECTURE = "LECTURE", "Lecture"
        ACQUITTEMENT = "ACQUITTEMENT", "Acquittement"

    action = models.CharField(
        max_length=20,
        choices=ActionLecture.choices
    )

    date_action = models.DateTimeField(
        auto_now_add=True
    )

class StatutSecteurRecherche(models.TextChoices):
    A_FAIRE = "A_FAIRE", "À faire"
    EN_COURS = "EN_COURS", "En cours"
    FOUILLE = "FOUILLE", "Fouillé"


class SecteurRecherche(EnvironmentScopedModel):
    """Secteur de recherche SAR : découpe la zone d'une RecherchePersonne en polygones affectés
    aux équipes, pour suivre ce qui a déjà été fouillé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    recherche_personne = models.ForeignKey(
        RecherchePersonne, on_delete=models.CASCADE, related_name="secteurs_recherche",
    )

    nom = EncryptedTextField(max_length=100)

    polygone = gis_models.PolygonField(srid=4326)

    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="secteurs_recherche",
    )

    statut = models.CharField(
        max_length=10, choices=StatutSecteurRecherche.choices, default=StatutSecteurRecherche.A_FAIRE,
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.nom} ({self.statut})"


class TypeDeclarant(models.TextChoices):
    PERSONNE_SEULE = "PERSONNE_SEULE", "Personne seule"
    FAMILLE = "FAMILLE", "Famille"
    GROUPE = "GROUPE", "Groupe"


class SituationDeclarant(models.TextChoices):
    RELOGE = "RELOGE", "En sécurité / relogé"
    EN_CENTRE = "EN_CENTRE", "En centre d'accueil"
    BESOIN_CENTRE = "BESOIN_CENTRE", "En sécurité, cherche un centre d'accueil"
    HORS_ZONE = "HORS_ZONE", "En sécurité, hors zone"


class DeclarationSecurite(EnvironmentScopedModel):
    """« Je suis en sécurité » : auto-déclaration publique ou saisie par le secrétariat d'un
    centre. Aucune donnée de santé : regime_alimentaire_specifique est un simple indicateur. Ne
    pas ajouter de champ médical sans accord du porteur."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE,
        related_name="declarations_securite",
    )

    type_declarant = models.CharField(
        max_length=20, choices=TypeDeclarant.choices, default=TypeDeclarant.PERSONNE_SEULE,
    )

    # Où et comment la personne est en sécurité (type_declarant dit qui est concerné).
    situation = models.CharField(
        max_length=20, choices=SituationDeclarant.choices, default=SituationDeclarant.RELOGE,
    )

    nom_referent = EncryptedTextField(max_length=80)
    prenom_referent = EncryptedTextField(max_length=60)
    contact_referent = EncryptedTextField(
        max_length=255,
        help_text="Email ou téléphone de la personne qui se présente/déclare — elle-même pour "
                   "une personne seule, le référent désigné pour une famille ou un groupe.",
    )
    # Téléphone de la famille, à l'admission ou plus tard (24/11/2026), à côté de l'email.
    telephone_referent = EncryptedTextField(max_length=40, blank=True, default="")

    nombre_adultes = models.PositiveIntegerField(default=1)
    nombre_enfants = models.PositiveIntegerField(default=0)

    # Âges des enfants seulement, jamais de nom.
    ages_enfants = EncryptedJSONField(default=list, blank=True)

    # Optionnelle (inutile pour EN_CENTRE).
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    commune_code = models.CharField(
        max_length=10, null=True, blank=True,
        help_text="Code commune INSEE résolu à la saisie de l'adresse (autocomplete), même "
                   "usage qu'Information.commune_code.",
    )
    # Dénormalisés depuis commune_code pour le filtrage par zone.
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)

    # Rempli seulement si c'est une entrée en centre d'accueil (pas une simple auto-déclaration
    # "je ne suis pas sur place") — déclenche la création d'une ligne RegistrePresence associée.
    centre_accueil = models.ForeignKey(
        "PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="declarations_securite",
    )

    regime_alimentaire_specifique = models.BooleanField(
        default=False,
        help_text="Au moins une personne du groupe a un régime alimentaire spécifique "
                   "(diabétique, végétarien...) — jamais une donnée de santé en soi. Se "
                   "rapprocher des équipes sur place pour le préciser.",
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    declare_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="declarations_securite_enregistrees",
        help_text="Opérateur ayant enregistré la déclaration (secrétariat du centre) — vide "
                   "si auto-déclaration publique par la personne elle-même.",
    )

    registre_presence = models.OneToOneField(
        RegistrePresence, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="declaration_securite",
    )

    date_declaration = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_declaration"]

    def __str__(self) -> str:
        return f"{self.prenom_referent} {self.nom_referent} ({self.get_type_declarant_display()})"


class TypeVulnerabilite(models.Model):
    """Catalogue des besoins fonctionnels des personnes vulnérables (évacuation, alerte). Jamais
    de donnée de santé (RGPD art. 9) : catalogue à cocher, volontairement sans notes libres."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nom = models.CharField(max_length=150, unique=True)
    description = models.TextField(
        blank=True,
        help_text="Description fonctionnelle/opérationnelle uniquement -- jamais un diagnostic médical.",
    )
    actif = models.BooleanField(default=True)

    def __str__(self):
        return self.nom


class ModeConsentementVulnerabilite(models.TextChoices):
    VOLONTAIRE = "VOLONTAIRE", "Démarche volontaire de la personne ou de son représentant légal"
    TIERS_AVEC_ACCORD = "TIERS_AVEC_ACCORD", "Signalée par un tiers, accord de la personne recueilli"
    TIERS_SANS_ACCORD_FORMEL = "TIERS_SANS_ACCORD_FORMEL", "Signalée par un tiers, accord pas encore recueilli -- à confirmer"


class PersonneVulnerable(EnvironmentScopedModel):
    """Registre communal des personnes vulnérables (art. L121-6-1 du CASF), permanent, radié par
    actif=False. Donnée très sensible : accès uniquement via core/vulnerabilites.py.
    Identifiants scellés pour le coffre (core/coffre.py, 05/12/2026) : nom, prénom, adresse,
    téléphones, aidant et demandeur ne se relisent qu'en passant par coffre.ouvrir(), sous les
    plafonds du coffre. `adresse_ban_id` reste chiffré par le backend : la carte et la
    simulation d'inondation en ont besoin sans ouvrir de fiche, et il ne nomme personne."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution_declarante = models.ForeignKey(
        "Institution", on_delete=models.PROTECT, related_name="personnes_vulnerables",
    )

    commune_code = models.CharField(
        max_length=10,
        help_text="Dénormalisé (même convention que Habitation.commune_code) pour permettre le "
                   "filtrage par compétence/délégation sans jointure.",
    )
    zone = models.ForeignKey(
        Zone, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="personnes_vulnerables",
        help_text="Quartier/secteur optionnel (catalogue Zone de l'institution déclarante).",
    )

    nom = ScelleTextField()
    prenom = ScelleTextField()
    adresse = ScelleTextField()
    #: Identifiant de cette adresse dans la Base Adresse Nationale, quand la fiche a été
    #: rattachée à une adresse de la commune (core/rattachement_adresses.py). Chiffré comme
    #: l'adresse : il la désigne aussi sûrement qu'elle. Vide = adresse libre, non rattachée.
    adresse_ban_id = EncryptedTextField(null=True, blank=True)
    telephone = ScelleTextField(null=True, blank=True)

    categories = models.ManyToManyField(
        TypeVulnerabilite, related_name="personnes", blank=True,
        help_text="Catégories fonctionnelles cochées -- voir TypeVulnerabilite.__doc__ (jamais de diagnostic).",
    )

    contact_aidant_nom = ScelleTextField(null=True, blank=True)
    contact_aidant_telephone = ScelleTextField(null=True, blank=True)

    mode_consentement = models.CharField(
        max_length=30, choices=ModeConsentementVulnerabilite.choices,
    )
    demandeur_consentement = ScelleTextField(
        max_length=255, blank=True,
        help_text="Texte libre (pas de FK) : souvent un tiers non-institutionnel (voisin, CCAS "
                   "cité par son nom) -- une FK obligerait à créer un faux contact institutionnel.",
    )
    date_consentement = models.DateField(null=True, blank=True)

    actif = models.BooleanField(
        default=True,
        help_text="False = radiée (décès, déménagement, retrait du consentement) -- jamais "
                   "supprimée physiquement, même patron que RisqueCommunal.actif.",
    )

    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="personnes_vulnerables_creees",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_creation"]
        indexes = [models.Index(fields=["commune_code"])]

    def __str__(self):
        return f"Personne vulnérable ({self.commune_code})"


#: Version du texte d'engagement au secret professionnel. À incrémenter dès que le texte change :
#: les engagements pris sur une version antérieure seront redemandés (voir
#: User.engagement_secret_registre_version).
VERSION_ENGAGEMENT_SECRET_REGISTRE = "2026-10"


class OuvertureAcces(EnvironmentScopedModel):
    """Un droit ouvert à une structure à accès limité (22/12/2026, core/acces_limite.py) : un
    domaine entier, par l'administrateur ; ou un point précis dont elle est le prestataire, par
    le responsable de la collectivité qui tient le point."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="ouvertures_acces")
    domaine = models.CharField(max_length=20)
    point = models.ForeignKey("PointOperationnel", on_delete=models.CASCADE, null=True, blank=True,
                              related_name="ouvertures_acces")
    motif = models.CharField(max_length=300)
    date_fin = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
    accordee_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: La collectivité au nom de laquelle le droit est ouvert ; vide = l'administrateur.
    institution_accordante = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True,
                                               related_name="ouvertures_accordees")
    date_creation = models.DateTimeField(auto_now_add=True)
    retiree_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_retrait = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        indexes = [models.Index(fields=["institution", "domaine", "active"])]

    def __str__(self):
        return f"{self.institution} : {self.domaine}"
