# Crises, implication des institutions, demandes de mobilisation.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField
from .models_base import (
    secure_crisis_photo_path,
    EnvironmentScopedModel,
    Beneficiaire,
    CategorieAnimaux,
)
from .models_comptes import User


class TypeCrise(models.TextChoices):
    
    INCENDIE = "INCENDIE", "Incendie"
    INONDATION = "INONDATION", "Inondation"
    TEMPETE = "TEMPETE", "Tempête"
    ACCIDENT = "ACCIDENT", "Accident"
    CATASTROPHE_NATURELLE = "CATASTROPHE_NATURELLE", "Catastrophe naturelle"
    AUTRE = "AUTRE", "Autre"

class Crisis(EnvironmentScopedModel):
    """Modèle représentant une crise"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    type = models.CharField(
        max_length=50,
        choices=TypeCrise.choices,
        default=TypeCrise.AUTRE,
    )
    description = EncryptedTextField(null=True, blank=True)
    photo = models.ImageField(upload_to=secure_crisis_photo_path, max_length=255, null=True, blank=True, validators=[validate_image_file])
    location = gis_models.PointField(srid=4326)
    radius = models.IntegerField(default=10)
    zone = gis_models.PolygonField(srid=4326, null=True, blank=True)
    #: Cadence des points de situation, en heures (23/11/2026) : le pilotage rappelle le point dû.
    #: Vide : aucun rappel.
    cadence_points_h = models.PositiveSmallIntegerField(null=True, blank=True)

    # Zone composée de communes/départements (contours geo.api.gouv.fr bufferisés de radius km,
    # puis unis côté frontend). zone_departements/zone_communes mémorisent la composition ; la
    # géométrie effective est zone_secteurs. Indépendant de zone (polygone dessiné).
    zone_departements = models.JSONField(
        default=list, blank=True,
        help_text="Codes département ajoutés à la zone de crise (ex: ['38', '73']).",
    )
    zone_communes = models.JSONField(
        default=list, blank=True,
        help_text="Codes commune INSEE ajoutés à la zone de crise (ex: ['38185']).",
    )
    # Communes dont le maire a ouvert le détail aux autres collectivités de la crise (décision
    # du 12/12/2026, voir core/visibilite_communes.py). Par défaut chacune ne voit que la
    # synthèse chiffrée de ses voisines.
    communes_detail_ouvert = models.JSONField(
        default=list, blank=True,
        help_text="Codes commune dont le détail est ouvert aux autres collectivités de la crise.",
    )
    zone_secteurs = gis_models.MultiPolygonField(
        srid=4326, null=True, blank=True,
        help_text="Union des contours de zone_departements/zone_communes, bufferisés de `radius` km.",
    )
    start_date = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField(null=True, blank=True)
    # Crise créée pour des essais (demande utilisateur du 20/10) : reste ouverte et pleinement
    # utilisable, mais ignorée par le monitoring -- sinon "crise active sans demande d'aide"
    # alerte en permanence sur des crises de test que personne ne veut clôturer (la clôture
    # déclenche la purge RGPD à 30 jours, voir cleanup_crises).
    essai = models.BooleanField(default=False)
    # Quand les demandes, offres et signalements des habitants ont été purgés (cleanup_crises).
    # La crise elle-même reste : sa main courante, ses rapports, ses biens sinistrés et ses
    # dossiers de relogement vivent bien au-delà de trente jours.
    donnees_habitants_purgees_le = models.DateTimeField(null=True, blank=True)
    #: Code court annoncé sur la radio (« C-7K3Q », 03/12/2026, core/crises_radio.py) : permet à
    #: une tablette sans data de reconnaître la crise et de s'y rattacher au retour du réseau.
    code_radio = models.CharField(max_length=8, null=True, blank=True, unique=True)
    #: Crise créée hors ligne par une tablette de pilotage : son identifiant local, pour que la
    #: remontée soit idempotente (crises/rattacher/).
    cle_client = models.CharField(max_length=64, null=True, blank=True, unique=True)
    #: Crise déclarée par radio (03/12/2026) : entendue sur #ac-crises par une passerelle, créée
    #: d'office (carte, canal, marqueurs) mais cachée du public et signalée à la cellule tant
    #: qu'elle n'est pas confirmée (core/crises_radio.declaration_entendue). Vide : crise ordinaire.
    class DeclarationRadio(models.TextChoices):
        A_CONFIRMER = "A_CONFIRMER", "Déclarée par radio, à confirmer"
        CONFIRMEE = "CONFIRMEE", "Déclarée par radio, confirmée"
        REJETEE = "REJETEE", "Déclarée par radio, rejetée"
        FUSIONNEE = "FUSIONNEE", "Déclarée par radio, fondue dans une autre crise"

    declaration_radio = models.CharField(max_length=12, choices=DeclarationRadio.choices, blank=True, default="")
    #: La crise où une déclaration radio a été fondue : la tablette qui la rattache y est menée.
    fusionnee_dans = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # Clôture en deux temps (core/cloture_crise.py) : proposée, puis effective sept jours plus
    # tard, le temps que chacun récupère son rapport. Vides tant que rien n'est proposé.
    fermeture_proposee_le = models.DateTimeField(null=True, blank=True)
    fermeture_proposee_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="fermetures_proposees")
    fermeture_prevue_le = models.DateTimeField(null=True, blank=True)

    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="declared_crises",
    )

    validator = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="validated_crises"
    )

    class Meta:
        verbose_name_plural = "Crisis"
        indexes = [
            models.Index(fields=["-start_date"]),
            # GIN pour les recherches zone_communes__contains / zone_departements__contains
            # (_crisis_zone_resolver).
            GinIndex(fields=["zone_communes"]),
            GinIndex(fields=["zone_departements"]),
        ]

    def __str__(self) -> str:
        return self.name


class TypeImplication(models.TextChoices):
    IMPLIQUE = "IMPLIQUE", "Impliquée"
    ACTEUR = "ACTEUR", "Acteur opérationnel"


class StatutImplication(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente de validation"
    VALIDEE = "VALIDEE", "Validée"
    REFUSEE = "REFUSEE", "Refusée"


class ImplicationInstitution(EnvironmentScopedModel):
    """Rattachement d'une institution à une crise : impliquée (sa commune est touchée) et/ou
    acteur opérationnel. Les deux peuvent coexister.

    **C'est aussi la porte qui ouvre le territoire** à une institution qui n'en a pas (une
    AASC nationale, typiquement). Règle posée le 28/10/2026 : par défaut les droits valent
    **pour la crise et commune par commune** — `communes` dit lesquelles, et une liste vide
    signifie toutes celles de la crise. Chaque mairie accepte ainsi pour son seul territoire
    sur une crise multi-communes, sans voir ni bloquer les décisions des autres.

    Les droits de longue durée, eux, ne passent pas par ici : c'est l'objet d'une convention,
    portée par DelegationCompetence (qui a déjà ses `communes`, son `active` et sa `date_fin`).
    Les deux sources sont réunies par `zone_scoping.communes_accordees`.

    On ne duplique volontairement pas la notion de mandat : le périmètre fin se pose ICI, sur
    l'implication qui gouverne déjà les droits, plutôt que dans un second modèle qui finirait
    par diverger de celui-ci."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(
        Crisis,
        on_delete=models.CASCADE,
        related_name="implications"
    )

    institution = models.ForeignKey(
        "Institution",
        on_delete=models.CASCADE,
        related_name="implications_crises"
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="implications_declarees"
    )

    type_implication = models.CharField(
        max_length=20,
        choices=TypeImplication.choices
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    actif = models.BooleanField(default=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    responsable = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="implications_responsable",
        help_text="Personne responsable/régulatrice pour l'institution sur cette crise.",
    )

    themes = models.ManyToManyField(
        "Besoin",
        blank=True,
        related_name="implications_institutions",
        help_text="Besoins sur lesquels l'institution est à l'écoute pour cette crise.",
    )
    # Restrictions facultatives de l'écoute (27/11/2026) : vide = tous. Une association équestre
    # écoute « Évacuation » pour les animaux, équidés seulement.
    beneficiaires_ecoutes = ArrayField(models.CharField(max_length=10, choices=Beneficiaire.choices), default=list, blank=True)
    categories_animaux_ecoutees = ArrayField(models.CharField(max_length=10, choices=CategorieAnimaux.choices), default=list, blank=True)

    # EN_ATTENTE seulement pour une déclaration ACTEUR d'une institution non AUT_LOCALE (voir
    # ImplicationInstitutionViewSet.valider/refuser).
    statut = models.CharField(
        max_length=20, choices=StatutImplication.choices, default=StatutImplication.VALIDEE,
    )

    communes = models.JSONField(
        default=list, blank=True,
        help_text="Codes INSEE des communes de la crise sur lesquelles cette institution est "
                  "acceptée. Liste vide = toutes les communes de la crise.",
    )

    # Chaque mairie décide chez elle (17/11/2026). `communes` dit où l'institution est
    # acceptée, `communes_refusees` où une mairie a dit non ; une commune de la crise absente
    # des deux attend encore la réponse de sa mairie. Voir core/accords_communes.py.
    communes_refusees = models.JSONField(
        default=list, blank=True,
        help_text="Codes INSEE des communes de la crise dont la collectivité a refusé "
                  "l'intervention de cette institution.",
    )

    # Une collectivité qui envoie sa réserve communale AILLEURS que chez elle. Sans ce
    # marqueur, une mairie qui se déclare acteur dit « ma commune est touchée » : la zone de
    # la crise s'étend à son territoire et elle est acceptée d'office partout. En renfort,
    # rien de cela : la zone ne bouge pas, et le maire de chaque commune d'accueil donne son
    # accord, comme pour une association.
    renfort = models.BooleanField(
        default=False,
        help_text="Intervient en renfort hors de son territoire : l'accord de chaque commune "
                  "d'accueil est requis, et la zone de la crise n'est pas étendue.",
    )

    # Ce que l'institution met à disposition (codes de core/aides_renfort.py) : centre
    # d'accueil, point de regroupement, personnel... Le détail va dans `commentaire`.
    aides_proposees = models.JSONField(default=list, blank=True)

    # Ce que l'association engage (15/12/2026) : ses équipes, rattachées à la crise dès qu'une
    # mairie l'accepte, et son matériel, décrit ([{designation, quantite, unite, commentaire}]).
    equipes_engagees = models.ManyToManyField("Team", blank=True, related_name="implications_engagees")
    materiel_engage = models.JSONField(default=list, blank=True)

    # Les réglages de chaque mairie qui accepte, par commune (« * » : accord donné pour toute
    # la crise) : {themes: [ids acceptés], themes_refuses: [ids], mode: AFFECTATION | GESTION,
    # zone: id d'une Zone nommée de la mairie | None, par, le}. Voir core/accords_communes.py.
    accords = models.JSONField(default=dict, blank=True)

    # Une crise commune à plusieurs collectivités (02/01/2027) : chacune la termine chez elle, et
    # la crise ne se ferme qu'avec la dernière. Voir core/cloture_crise.py.
    terminee_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["crise", "institution", "type_implication"],
                name="uq_implication_crise_institution_type"
            )
        ]

    def __str__(self):
        return f"{self.institution} - {self.crise} ({self.type_implication})"


class ContributionZoneCommune(EnvironmentScopedModel):
    """Provenance d'une commune de Crisis.zone_communes. institution vide : retirable par
    quiconque édite la crise ; renseignée : seule cette institution (ou un administrateur) peut
    la retirer. Un seul propriétaire par commune et par crise : le premier contributeur fait
    foi."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(Crisis, on_delete=models.CASCADE, related_name="contributions_zone_communes")
    commune_code = models.CharField(max_length=10)
    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="contributions_zone_crises",
    )
    date_ajout = models.DateTimeField(auto_now_add=True)
    # La commune n'est concernée que sur les zones qu'elle a dessinées (ZoneAjouteeCrise) : son
    # code reste dans zone_communes, parce qu'il porte les droits et l'accord de son maire, mais
    # son contour entier n'entre pas dans la zone composée. Voir core/zones_crise.py.
    partielle = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["crise", "commune_code"], name="uq_contribution_zone_crise_commune"),
        ]

    def __str__(self):
        return f"{self.commune_code} sur {self.crise} ({self.institution or 'sans propriétaire'})"


class ZoneAjouteeCrise(EnvironmentScopedModel):
    """Une zone dessinée EN PLUS de la zone initiale d'une crise (17/11/2026).

    Elle ne modifie pas `Crisis.zone`, peut ne pas la toucher, et reste attachée à
    l'institution qui l'a dessinée : elle seule, l'auteur de la crise ou un administrateur
    peuvent la retirer. Même règle de provenance que ContributionZoneCommune."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey(Crisis, on_delete=models.CASCADE, related_name="zones_ajoutees")
    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="zones_ajoutees_crises",
    )
    auteur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="zones_ajoutees_crises",
    )
    nom = models.CharField(max_length=100, blank=True, default="")
    geometrie = gis_models.PolygonField(srid=4326)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]

    def __str__(self):
        return f"{self.nom or 'Zone'} sur {self.crise}"


class TypeDemandeMobilisation(models.TextChoices):
    MISE_A_DISPOSITION = "MISE_A_DISPOSITION", "Se mettre à disposition"
    SE_RENDRE_A = "SE_RENDRE_A", "Se rendre à un endroit précis"


class StatutDemandeMobilisation(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    REVOQUEE = "REVOQUEE", "Révoquée"


class DemandeMobilisation(EnvironmentScopedModel):
    """Demande formelle d'une institution à une personne ou institution de se mettre à
    disposition ou de se rendre quelque part. Jamais présentée comme une réquisition légale
    (pouvoir réservé au préfet et au maire). jeton_verification prévu pour une future
    attestation PDF. Cible : exactement un utilisateur, une institution ou une offre (validé par
    le serializer)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, related_name="demandes_mobilisation",
    )

    institution_emettrice = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="demandes_mobilisation_emises",
    )
    # Qui a effectivement cliqué (pour la main courante/la future attestation) — distinct de
    # l'institution émettrice elle-même.
    emetteur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="demandes_mobilisation_creees",
    )

    cible_utilisateur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="demandes_mobilisation_recues",
    )
    cible_institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="demandes_mobilisation_recues",
    )
    cible_offre = models.ForeignKey(
        "Offer", on_delete=models.SET_NULL, null=True, blank=True, related_name="demandes_mobilisation_recues",
    )

    type_demande = models.CharField(max_length=25, choices=TypeDemandeMobilisation.choices)

    # SE_RENDRE_A uniquement : point opérationnel si possible, sinon texte libre.
    point_operationnel = models.ForeignKey(
        "PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="demandes_mobilisation",
    )
    lieu_texte = EncryptedTextField(max_length=255, blank=True)

    motif = EncryptedTextField(blank=True)

    statut = models.CharField(
        max_length=15, choices=StatutDemandeMobilisation.choices, default=StatutDemandeMobilisation.ACTIVE,
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    date_revocation = models.DateTimeField(null=True, blank=True)

    # Chiffré ; retrouvé par son empreinte exacte (`jeton_verification_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    jeton_verification = EncryptedTextField(max_length=64, null=True, blank=True)
    jeton_verification_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)

    def __str__(self):
        return f"Demande {self.get_type_demande_display()} — {self.institution_emettrice.nom}"
