# Demandes, offres et informations.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db import models
from django.contrib.postgres.fields import ArrayField
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField, blind_index
from .models_base import (
    secure_demande_photo_path,
    secure_demande_galerie_photo_path,
    secure_information_photo_path,
    secure_offre_photo_path,
    secure_offre_galerie_photo_path,
    Status,
    EnvironmentScopedModel,
    Beneficiaire,
    CategorieAnimaux,
    Creneau,
)
from .models_comptes import User


class DureeHebergement(models.TextChoices):
    TEMPORAIRE = "TEMPORAIRE", "Temporaire"
    LONGUE_DUREE = "LONGUE_DUREE", "Longue durée"


class TypeLoyer(models.TextChoices):
    GRATUIT = "GRATUIT", "Gratuit"
    NEGOCIE = "NEGOCIE", "Loyer négocié (du fait de la situation)"
    MARCHE = "MARCHE", "Loyer au prix du marché"


class TypeLogement(models.TextChoices):
    MAISON = "MAISON", "Maison"
    APPARTEMENT = "APPARTEMENT", "Appartement"
    STUDIO = "STUDIO", "Studio"
    COLOCATION = "COLOCATION", "Colocation"
    CHAMBRE = "CHAMBRE", "Chambre"


class NiveauLogement(models.TextChoices):
    PLAIN_PIED = "PLAIN_PIED", "Plain-pied"
    ETAGE = "ETAGE", "Étage"


class AccesEtage(models.TextChoices):
    ESCALIER = "ESCALIER", "Escalier"
    ASCENSEUR = "ASCENSEUR", "Ascenseur"


class HebergementDetailsMixin(models.Model):
    """Champs communs aux offres et demandes d'hébergement ; l'adresse du logement utilise
    location/commune_code."""

    hebergement_duree = models.CharField(max_length=20, choices=DureeHebergement.choices, null=True, blank=True)
    type_loyer = models.CharField(max_length=20, choices=TypeLoyer.choices, null=True, blank=True)
    # Posés uniquement quand type_loyer == NEGOCIE ou MARCHE.
    loyer_montant_min = models.PositiveIntegerField(null=True, blank=True)
    loyer_montant_max = models.PositiveIntegerField(null=True, blank=True)
    type_logement = models.CharField(max_length=20, choices=TypeLogement.choices, null=True, blank=True)
    niveau_logement = models.CharField(max_length=20, choices=NiveauLogement.choices, null=True, blank=True)
    # Posé uniquement quand niveau_logement == ETAGE.
    acces_etage = models.CharField(max_length=20, choices=AccesEtage.choices, null=True, blank=True)
    nombre_pieces = models.PositiveIntegerField(null=True, blank=True)
    nombre_chambres = models.PositiveIntegerField(null=True, blank=True)
    capacite_adultes = models.PositiveIntegerField(null=True, blank=True)
    capacite_enfants = models.PositiveIntegerField(null=True, blank=True)
    animaux_acceptes = models.BooleanField(default=False)
    jardin = models.BooleanField(default=False)
    pmr_compatible = models.BooleanField(default=False)

    class Meta:
        abstract = True


class RequestType(models.Model):
    """Types de demandes d'aide"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    type = models.CharField(max_length=100, unique=True, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    # Jamais supprimé (FK PROTECT) : actif=False masque le type du formulaire public.
    actif = models.BooleanField(default=True)
    #: Code court et stable de la famille (EVAC, ABRI, SOIN...) : l'application et la radio
    #: s'y fient plutôt qu'au libellé, qui peut changer.
    code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sous_categories",
        help_text="Catégorie parente si ce type est une précision d'un besoin plus large "
                   "(ex: 'Groupe électrogène' sous 'Matériel', 'Anglais' sous "
                   "'Interprétariat / traduction').",
    )

    def __str__(self) -> str:
        return self.type


class Request(HebergementDetailsMixin, EnvironmentScopedModel):
    """Demandes d'aide"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = EncryptedTextField(max_length=150)
    description = EncryptedTextField(null=True, blank=True)
    photo = models.ImageField(upload_to=secure_demande_photo_path, max_length=255, null=True, blank=True, validators=[validate_image_file])
    # Nullable : une demande d'hébergement n'a qu'une zone de recherche.
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    commune_code = models.CharField(
        max_length=10, null=True, blank=True,
        help_text="Code commune INSEE résolu à la saisie de l'adresse (autocomplete), "
                   "utilisé pour le matching géographique avec les zones d'intervention des équipes. "
                   "Pour une demande d'hébergement : première commune de zone_recherche_communes.",
    )
    # Dénormalisés depuis commune_code à la création : vue par secteur sans jointure géographique.
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    # Zone de recherche d'un logement : codes INSEE et rayon optionnel.
    zone_recherche_communes = models.JSONField(default=list, blank=True)
    zone_recherche_rayon_km = models.PositiveIntegerField(null=True, blank=True)
    # Places en plus du conducteur (même notion sur Offer et MaterielPoint).
    nombre_places_assises = models.PositiveIntegerField(null=True, blank=True)
    first_name_request = EncryptedTextField()
    last_name_request = EncryptedTextField()
    #: La collectivité ou la structure qui a enregistré cette fiche À LA DEMANDE de la personne
    #: (au téléphone, au guichet) — voir core/standard_crise.py. Vide : déposée par elle-même.
    enregistre_pour_autrui_par = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    email_request = EncryptedEmailField()
    # Index aveugle : rapprochement exact avec un compte existant (resolve_or_invite_demandeur).
    email_request_bidx = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    phone_request = EncryptedTextField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # Chiffré ; retrouvé par son empreinte exacte (`deletion_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    deletion_token = EncryptedTextField(max_length=64, null=True, blank=True)
    deletion_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    # Lien de modification seule (deletion_token permet de désactiver).
    # Chiffré ; retrouvé par son empreinte exacte (`edition_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    edition_token = EncryptedTextField(max_length=64, null=True, blank=True)
    edition_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.UNPROCESSED,
    )
    actif = models.BooleanField(
        default=True,
        help_text="False = désactivée par son auteur ou un acteur institutionnel — reste "
                   "visible dans l'historique jusqu'à la clôture de la crise rattachée, "
                   "où elle est définitivement purgée. Ne masque jamais les demandes actives.",
    )

    request_type = models.ForeignKey(
        RequestType, on_delete=models.PROTECT, related_name="requests"
    )
    # Classement « quoi + pour qui » (27/11/2026) : voir Beneficiaire.
    beneficiaire = models.CharField(max_length=10, choices=Beneficiaire.choices, null=True, blank=True, db_index=True)
    categorie_animaux = models.CharField(max_length=10, choices=CategorieAnimaux.choices, null=True, blank=True)
    nombre_animaux = models.PositiveIntegerField(null=True, blank=True)
    #: Comment entrer (31/12/2026) : voir core/consignes_acces.py pour qui les lit et jusqu'à quand.
    consignes_acces = EncryptedTextField(blank=True, default="")
    # Animaux d'élevage (12/12/2026) : la demande porte sur un troupeau connu du registre
    # (ravitaillement, aide à l'évacuation, soins) — voir core/elevage.py.
    lot_animaux = models.ForeignKey("LotAnimaux", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="demandes")
    crisis = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="requests"
    )
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_requests",
    )

    class Meta:
        indexes = [
            models.Index(fields=["-created_at"]),
            # Index du niveau de zone le plus courant (une mairie filtre sur sa commune).
            models.Index(fields=["commune_code"]),
        ]

    def save(self, *args, **kwargs):
        self.email_request_bidx = blind_index(self.email_request) if self.email_request else None
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title


class RequestPhoto(EnvironmentScopedModel):
    """Photos supplémentaires d'une demande (jusqu'à 9, 10 avec Request.photo), mêmes droits que
    la photo principale, servies par une action preview."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    request = models.ForeignKey(Request, on_delete=models.CASCADE, related_name="photos")

    image = models.ImageField(upload_to=secure_demande_galerie_photo_path, max_length=255, validators=[validate_image_file])

    ordre = models.PositiveIntegerField(default=0)

    date_ajout = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "date_ajout"]

    def __str__(self) -> str:
        return f"Photo galerie — {self.request.title}"


class InformationType(models.Model):
    """Types d'informations"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    type = models.CharField(max_length=100, unique=True, null=True, blank=True)
    description = models.TextField(null=True, blank=True)

    def __str__(self) -> str:
        return self.type


class Information(EnvironmentScopedModel):
    """Informations partagées"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = EncryptedTextField(max_length=150)
    photo = models.ImageField(upload_to=secure_information_photo_path, max_length=255, null=True, blank=True, validators=[validate_image_file])
    first_name_information = EncryptedTextField()
    last_name_information = EncryptedTextField()
    #: La collectivité ou la structure qui a enregistré cette fiche À LA DEMANDE de la personne
    #: (au téléphone, au guichet) — voir core/standard_crise.py. Vide : déposée par elle-même.
    enregistre_pour_autrui_par = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    email_information = EncryptedEmailField()
    # Voir User.email_bidx pour le raisonnement -- recherche EXACTE le cas échéant.
    email_information_bidx = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    phone_information = EncryptedTextField()
    location = gis_models.PointField(srid=4326)
    commune_code = models.CharField(
        max_length=10, null=True, blank=True,
        help_text="Code commune INSEE résolu à la saisie de l'adresse (autocomplete), symétrique "
                   "à Request.commune_code — utilisé pour la vue mairie (filtrage par commune).",
    )
    azimuth = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(360)],
        help_text="Azimut (0-360°, 0=Nord) capturé par la boussole du téléphone au moment "
                   "de la photo — direction vers laquelle l'appareil pointait, pour situer "
                   "ce que montre le signalement (ex: quel côté de la route est inondé).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # Chiffré ; retrouvé par son empreinte exacte (`deletion_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    deletion_token = EncryptedTextField(max_length=64, null=True, blank=True)
    deletion_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    # Lien de modification seule (deletion_token permet de désactiver).
    # Chiffré ; retrouvé par son empreinte exacte (`edition_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    edition_token = EncryptedTextField(max_length=64, null=True, blank=True)
    edition_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
    )
    actif = models.BooleanField(
        default=True,
        help_text="False = désactivée par son auteur ou un acteur institutionnel — reste "
                   "visible dans l'historique jusqu'à la clôture de la crise rattachée, "
                   "où elle est définitivement purgée. Ne masque jamais les signalements actifs.",
    )

    information_type = models.ForeignKey(
        InformationType, on_delete=models.PROTECT, related_name="informations"
    )
    crisis = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="informations"
    )
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_informations",
    )

    class Meta:
        indexes = [
            models.Index(fields=["-created_at"]),
            # Voir le commentaire équivalent sur Request.Meta.indexes -- même lacune, même
            # correctif.
            models.Index(fields=["commune_code"]),
        ]

    def save(self, *args, **kwargs):
        self.email_information_bidx = blind_index(self.email_information) if self.email_information else None
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title


class OfferType(models.Model):
    """Types d'offres d'aide"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    type = models.CharField(max_length=100, unique=True, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    actif = models.BooleanField(default=True)
    #: Même code que la famille de demande correspondante (voir RequestType.code).
    code = models.CharField(max_length=10, null=True, blank=True, db_index=True)

    def __str__(self) -> str:
        return self.type


class TypeTransportOffre(models.TextChoices):
    PERSONNES = "PERSONNES", "Transport de personnes"
    MATERIEL = "MATERIEL", "Transport de matériel"
    ANIMAUX = "ANIMAUX", "Transport d'animaux"


class TypeMateriel(models.TextChoices):
    CUVE = "CUVE", "Cuve"
    POMPE = "POMPE", "Pompe"
    ETUVE = "ETUVE", "Étuve"
    CHAMBRE_FROIDE = "CHAMBRE_FROIDE", "Chambre froide"
    REMORQUE = "REMORQUE", "Remorque"
    # Les engins sont des entrées du catalogue partagé (MaterielCatalogue, catégorie ENGIN), pas
    # des choix figés.
    AUTRE = "AUTRE", "Autre"


class CuveContenu(models.TextChoices):
    """Précision quand TypeMateriel.CUVE est choisi. Libellé « Cuve » inchangé : affecter_stock
    résout le catalogue par ce libellé."""
    EAU = "EAU", "Eau"
    CARBURANT = "CARBURANT", "Carburant"


class TypeSoutien(models.TextChoices):
    PROFESSIONNEL = "PROFESSIONNEL", "Professionnel de santé"
    SECOURISTE = "SECOURISTE", "Secouriste (y compris santé mentale)"


class LivraisonMateriel(models.TextChoices):
    A_RECUPERER = "A_RECUPERER", "À récupérer sur place"
    LIVRAISON_POSSIBLE = "LIVRAISON_POSSIBLE", "Peut être déposé dans un centre de regroupement"


class VisibiliteOffre(models.TextChoices):
    """Qui a le droit de voir une offre d'aide.

    Ajouté le 11/11/2026. `Offer` était **entièrement public** : `OfferViewSet` est en
    `AllowAny`, la liste alimente la carte publique et la recherche, et le modèle ne portait ni
    institution ni notion de visibilité. C'était cohérent tant qu'une offre était le geste d'un
    citoyen qui propose son aide à tous.

    Ça ne l'est plus dès qu'un membre d'association devient une ressource : publier l'annuaire
    des bénévoles de la Réserve Résilience sur une carte publique serait exactement l'inverse
    de la consigne (« seule la réserve résilience a le droit de les voir comme ressource »).

    `PUBLIQUE` est le défaut, et toutes les offres existantes le restent : ce champ ne peut pas
    *réduire* par accident ce qui était déjà visible.
    """

    PUBLIQUE = "PUBLIQUE", "Publique"
    INTERNE = "INTERNE", "Réservée à son institution"


class Offer(HebergementDetailsMixin, EnvironmentScopedModel):
    """Offres d'aide"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = EncryptedTextField(max_length=150)
    description = EncryptedTextField(null=True, blank=True)
    photo = models.ImageField(upload_to=secure_offre_photo_path, max_length=255, null=True, blank=True, validators=[validate_image_file])
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    # Résolus à la création depuis location : vue par secteur sans reverse-géocodage en lecture.
    commune_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    first_name_offer = EncryptedTextField()
    last_name_offer = EncryptedTextField()
    #: La collectivité ou la structure qui a enregistré cette fiche À LA DEMANDE de la personne
    #: (au téléphone, au guichet) — voir core/standard_crise.py. Vide : déposée par elle-même.
    enregistre_pour_autrui_par = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    email_offer = EncryptedEmailField()
    # Voir User.email_bidx pour le raisonnement -- utilisé par resolve_or_invite_benevole pour
    # rapprocher cette offre d'un compte User existant (recherche EXACTE).
    email_offer_bidx = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    # Nullable côté modèle (pas de backfill à imposer aux offres déjà existantes) mais requis
    # côté formulaire public pour toute nouvelle soumission, même pattern que User.phone_number.
    phone_offer = EncryptedTextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # Chiffré ; retrouvé par son empreinte exacte (`deletion_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    deletion_token = EncryptedTextField(max_length=64, null=True, blank=True)
    deletion_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    # Lien limité au fil de messages et à l'édition de l'offre (OfferReponsePublicView).
    # Chiffré ; retrouvé par son empreinte exacte (`reponse_token_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    reponse_token = EncryptedTextField(max_length=64, null=True, blank=True)
    reponse_token_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
    )
    actif = models.BooleanField(
        default=True,
        help_text="False = désactivée par son auteur ou un acteur institutionnel — reste "
                   "visible dans l'historique jusqu'à la clôture de la crise rattachée, "
                   "où elle est définitivement purgée. Ne masque jamais les offres actives.",
    )

    # Offre d'hébergement : accueil de sinistrés et/ou d'intervenants (cases indépendantes).
    # L'accueil d'intervenants est opt-in et doit être validé par un régulateur
    # (accueil_intervenants_valide_par, null = en attente).
    accueil_sinistres = models.BooleanField(default=True)
    accueil_intervenants = models.BooleanField(default=False)
    accueil_intervenants_valide_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Régulateur ayant validé cette offre pour l'accueil d'intervenants -- "
                   "null tant que la validation n'a pas eu lieu, même si accueil_intervenants "
                   "est coché (le régulateur doit confirmer avant que l'offre soit exploitable).",
    )
    accueil_intervenants_valide_le = models.DateTimeField(null=True, blank=True)

    # Cloisonnement d'une offre (voir VisibiliteOffre). Une offre INTERNE n'est servie qu'aux
    # membres de son institution ; `institution` dit laquelle, et doit donc être renseignée
    # avec elle — un `INTERNE` sans institution ne serait visible de personne, ce que
    # `clean()` refuse plutôt que de le laisser disparaître en silence.
    visibilite = models.CharField(
        max_length=10, choices=VisibiliteOffre.choices, default=VisibiliteOffre.PUBLIQUE,
        db_index=True,
        help_text="PUBLIQUE = carte et recherche publiques, comme toute offre citoyenne. "
                   "INTERNE = réservée aux membres de `institution`.",
    )

    institution = models.ForeignKey(
        "Institution",
        on_delete=models.CASCADE,
        related_name="offres_internes",
        null=True,
        blank=True,
        help_text="Renseignée pour une offre INTERNE : l'institution dont les membres y ont "
                   "accès. Nulle pour une offre citoyenne publique.",
    )

    offer_type = models.ForeignKey(
        OfferType, on_delete=models.PROTECT, related_name="offers"
    )
    crisis = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="offers"
    )

    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_offers",
    )

    # Dépôt groupé (entreprise, association) : organisation_nom identifie le déposant, groupe_id
    # étiquette les lignes d'une même soumission (pas de modèle de lot).
    organisation_nom = EncryptedTextField(blank=True, null=True)
    groupe_id = models.UUIDField(null=True, blank=True)

    # Précisions par catégorie d'offre (OfferType.type) ; les champs d'hébergement viennent de
    # HebergementDetailsMixin.
    numero_adeli_rpps = EncryptedTextField(null=True, blank=True)
    transport_type = models.CharField(max_length=20, choices=TypeTransportOffre.choices, null=True, blank=True)
    materiel_type = models.CharField(max_length=20, choices=TypeMateriel.choices, null=True, blank=True)
    # Si materiel_type == AUTRE : entrée du catalogue partagé, réutilisable ensuite par tous.
    materiel_catalogue = models.ForeignKey(
        "MaterielCatalogue", on_delete=models.SET_NULL, null=True, blank=True, related_name="offres"
    )
    # Posé uniquement quand materiel_type == CUVE : une cuve/citerne mobile d'eau ne se prête
    # ni ne se cherche comme une cuve à carburant, malgré le même type structurel.
    cuve_contenu = models.CharField(max_length=20, choices=CuveContenu.choices, null=True, blank=True)
    # Posé uniquement quand transport_type == ANIMAUX : le type d'animal (chiens, chevaux,
    # bétail...) change radicalement les moyens requis, pas de liste fermée pertinente ici.
    transport_animaux_precision = EncryptedTextField(max_length=255, null=True, blank=True)
    quantite = models.PositiveIntegerField(null=True, blank=True)
    unite = models.CharField(max_length=20, null=True, blank=True)
    soutien_type = models.CharField(max_length=20, choices=TypeSoutien.choices, null=True, blank=True)
    # Classement « quoi + pour qui » (27/11/2026), comme Request. Un propriétaire de van peut
    # prendre chevaux ET bétail : plusieurs catégories.
    beneficiaire = models.CharField(max_length=10, choices=Beneficiaire.choices, null=True, blank=True, db_index=True)
    categories_animaux = ArrayField(models.CharField(max_length=10, choices=CategorieAnimaux.choices), default=list, blank=True)
    # Transport d'animaux d'élevage (12/12/2026) : combien de têtes d'un voyage, et si le
    # véhicule tracteur vient avec le van ou la bétaillère.
    capacite_tetes = models.PositiveIntegerField(null=True, blank=True)
    attelage_fourni = models.BooleanField(null=True, blank=True)

    # Déclaré une fois par l'offreur et reporté sur chacune de ses offres avec présence physique.
    diplome_secourisme = models.BooleanField(default=False)

    # Même principe que diplome_secourisme.
    ancien_sapeur_pompier = models.BooleanField(default=False)

    # Offre de matériel : à aller chercher ou déposé par l'offreur.
    materiel_livraison = models.CharField(max_length=20, choices=LivraisonMateriel.choices, null=True, blank=True)

    # Engagement de conformité coché par l'offreur (permis, assurance, contrôle technique…),
    # conservé pour trace ; la plateforme ne vérifie rien.
    confirmation_reglementaire = models.BooleanField(default=False)

    # Texte libre : une ou plusieurs plaques si l'offreur propose plusieurs véhicules sous la
    # même ligne d'offre. Vide pour un engin ne circulant jamais sur la voie publique.
    immatriculation = EncryptedTextField(null=True, blank=True)

    # Si transport_type == PERSONNES : places en plus du conducteur.
    nombre_places_assises = models.PositiveIntegerField(null=True, blank=True)

    # Mission active de l'équipe au moment de l'affectation en ressource
    # (TeamViewSet.assigner_ressource).
    mission = models.ForeignKey(
        "Mission",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="offres",
    )

    # Vrai si l'offreur peut être resollicité au-delà de cette crise (ex: un agriculteur
    # qui prête son matériel ponctuellement pour d'autres interventions futures).
    renouvelable = models.BooleanField(default=False)

    # L'offreur accompagne-t-il ce qu'il propose (à nourrir, à suivre) ? Null pour les offres
    # antérieures au champ.
    presence_physique = models.BooleanField(null=True, blank=True)

    # Matériel exploité par l'offreur : nombre d'accompagnants (dimensionner l'accueil). None si la
    # question n'a pas été posée.
    accompagne = models.BooleanField(null=True, blank=True)
    nombre_accompagnants = models.PositiveIntegerField(null=True, blank=True)

    # Compétences déclarées par le bénévole, rapprochées de PointOperationnel.competences_requises.
    competences = models.ManyToManyField("Competence", blank=True, related_name="offres")

    class Meta:
        indexes = [
            # Tri par défaut et pagination de la table la plus volumineuse (cible 300 à 400 k
            # lignes).
            models.Index(fields=["-created_at"]),
        ]

    def clean(self):
        """Une offre INTERNE sans institution ne serait visible de PERSONNE.

        Refusé explicitement plutôt que laissé passer : la ressource existerait en base, ne
        remonterait dans aucune liste, et on chercherait longtemps pourquoi un bénévole
        « n'apparaît pas ». Voir VisibiliteOffre."""
        super().clean()
        if self.visibilite == VisibiliteOffre.INTERNE and self.institution_id is None:
            raise DjangoValidationError({
                "institution": "Une offre interne doit nommer l'institution dont les membres "
                               "y ont accès.",
            })

    def save(self, *args, **kwargs):
        self.email_offer_bidx = blind_index(self.email_offer) if self.email_offer else None
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title


class OfferMessage(EnvironmentScopedModel):
    """Fil de discussion entre une équipe et le propriétaire d'une offre, qui répond sans compte
    via le lien reçu par email (Offer.reponse_token)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="messages")
    # Rempli quand le message vient d'un membre de l'équipe ; null quand il vient du
    # propriétaire de l'offre (jamais les deux à la fois).
    auteur_equipe = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_offres_envoyes",
    )
    contenu = EncryptedTextField()
    date_creation = models.DateTimeField(auto_now_add=True)

    # False pour un message du propriétaire : alimente les « Retours externes » de la cellule de
    # crise.
    lu_par_institution = models.BooleanField(default=False)

    class Meta:
        ordering = ["date_creation"]

    def __str__(self) -> str:
        expediteur = self.auteur_equipe.email if self.auteur_equipe_id else "propriétaire de l'offre"
        return f"Message sur « {self.offer.title} » de {expediteur}"


class OfferPhoto(EnvironmentScopedModel):
    """Photos additionnelles d'une offre d'aide, au-delà de la photo principale (`Offer.photo`,
    inchangée) — même patron que RequestPhoto (voir son docstring)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="photos")

    image = models.ImageField(upload_to=secure_offre_galerie_photo_path, max_length=255, validators=[validate_image_file])

    ordre = models.PositiveIntegerField(default=0)

    date_ajout = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "date_ajout"]

    def __str__(self) -> str:
        return f"Photo galerie — {self.offer.title}"


class DisponibiliteOffre(EnvironmentScopedModel):
    """Créneau de disponibilité (jour, moment) d'un bénévole pour une offre ; pas de ligne =
    indisponible."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    offer = models.ForeignKey(
        Offer,
        on_delete=models.CASCADE,
        related_name="disponibilites",
    )

    date = models.DateField()

    creneau = models.CharField(max_length=10, choices=Creneau.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "date", "creneau"],
                name="uq_dispo_offre_date_creneau",
            )
        ]
        ordering = ["date", "creneau"]

    def __str__(self) -> str:
        return f"{self.offer.title} - {self.date} ({self.creneau})"


class DepotClient(models.Model):
    """Un dépôt déjà reçu, reconnu à l'identifiant que le client lui a donné (22/12/2026).

    Le site et les applications joignent à chaque création un identifiant tiré une fois par
    fiche. Réseau coupé avant la réponse, double appui : le second envoi retrouve la fiche du
    premier au lieu d'en créer une autre et de prévenir tout le monde une seconde fois.
    `objet_id` vide : le premier envoi est encore en cours de traitement."""

    id = models.BigAutoField(primary_key=True)
    modele = models.CharField(max_length=60)
    identifiant = models.UUIDField()
    environment = models.CharField(max_length=10, default="PROD")
    utilisateur = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    objet_id = models.CharField(max_length=64, blank=True, default="")
    cree_le = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["modele", "identifiant", "environment"],
                                               name="uq_depot_client")]
