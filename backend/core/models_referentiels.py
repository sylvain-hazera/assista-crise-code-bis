# Référentiels : compétences et besoins.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel, Beneficiaire, CategorieAnimaux
from .models_soumissions import RequestType, InformationType, OfferType


class Competence(models.Model):
    """Compétences mobilisables lors d'une crise"""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    nom = models.CharField(
        max_length=100,
        unique=True
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    active = models.BooleanField(
        default=True
    )

    # Regroupement sur un seul niveau (non contraint en base, respecté par le formulaire).
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="sous_competences",
    )

    #: Ajoutée à la volée (31/12/2026) : ne sert qu'à sa crise et à son institution tant que
    #: l'administrateur ne l'a pas gardée pour tous. Voir core/catalogue_commun.py.
    a_valider = models.BooleanField(default=False, db_index=True)
    institution_origine = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    crise_origine = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.nom

class BesoinNature(models.TextChoices):
    """Ce qu'un besoin mobilise pour être satisfait — sert à savoir quelle(s)
    correspondance(s) proposer (BesoinCompetence et/ou BesoinMateriel)."""
    COMPETENCE = "COMPETENCE", "Compétence (savoir-faire humain)"
    MATERIEL = "MATERIEL", "Matériel"
    MIXTE = "MIXTE", "Compétence et matériel"


class Besoin(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    nom = models.CharField(
        max_length=150,
        unique=True
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    actif = models.BooleanField(
        default=True
    )

    # Regroupement sur un seul niveau, comme Competence.parent.
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="sous_besoins",
    )

    # Compétence humaine, matériel ou les deux : détermine les correspondances proposées
    # (BesoinCompetence, BesoinMateriel).
    nature = models.CharField(
        max_length=20, choices=BesoinNature.choices, null=True, blank=True,
    )

    def __str__(self):
        return self.nom

class BesoinCompetence(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    besoin = models.ForeignKey(
        "Besoin",
        on_delete=models.CASCADE,
        related_name="competences"
    )


    competence = models.ForeignKey(
        "Competence",
        on_delete=models.PROTECT,
        related_name="besoins",
        null=True,
        blank=True
    )

    # Précision facultative (27/11/2026) : la même famille mène à une compétence plus précise
    # selon le bénéficiaire et la catégorie d'animaux (Évacuation + animaux + équidés →
    # « Évacuation d'équidés »). Vide : vaut pour tous. Voir rapprochement.competences_pour.
    beneficiaire = models.CharField(max_length=10, choices=Beneficiaire.choices, null=True, blank=True)
    categorie_animaux = models.CharField(max_length=10, choices=CategorieAnimaux.choices, null=True, blank=True)

    def __str__(self):
        return f"{self.besoin.nom} -> {self.competence.nom}"

class BesoinMateriel(models.Model):
    """Correspondance besoin -> matériel de catalogue — équivalent de BesoinCompetence pour
    les besoins de nature MATERIEL/MIXTE (voir BesoinNature)."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    besoin = models.ForeignKey(
        "Besoin",
        on_delete=models.CASCADE,
        related_name="materiels"
    )

    materiel = models.ForeignKey(
        "MaterielCatalogue",
        on_delete=models.PROTECT,
        related_name="besoins",
        null=True,
        blank=True
    )

    def __str__(self):
        return f"{self.besoin.nom} -> {self.materiel.nom}"




class RequestTypeBesoin(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    request_type = models.ForeignKey(
        RequestType,
        on_delete=models.CASCADE,
        related_name="besoins"
    )

    besoin = models.ForeignKey(
        Besoin,
        on_delete=models.CASCADE,
        related_name="request_types"
    )

    def __str__(self):
        return f"{self.request_type} -> {self.besoin}"


class OfferTypeBesoin(models.Model):
    """Lien OfferType -> Besoin (pendant de RequestTypeBesoin) : filtre les offres proposées
    selon les thèmes à l'écoute (besoins_ecoute.py)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    offer_type = models.ForeignKey(OfferType, on_delete=models.CASCADE, related_name="besoins")

    besoin = models.ForeignKey(Besoin, on_delete=models.CASCADE, related_name="offer_types")

    def __str__(self):
        return f"{self.offer_type} -> {self.besoin}"


class InformationTypeBesoin(models.Model):
    """Pont InformationType -> Besoin, mirror de RequestTypeBesoin -- même rôle que
    OfferTypeBesoin pour le formulaire public "signaler"."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    information_type = models.ForeignKey(InformationType, on_delete=models.CASCADE, related_name="besoins")

    besoin = models.ForeignKey(Besoin, on_delete=models.CASCADE, related_name="information_types")

    def __str__(self):
        return f"{self.information_type} -> {self.besoin}"


class AffectationCompetence(EnvironmentScopedModel):
    """Affecte une compétence à une équipe pour une crise donnée."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    crise = models.ForeignKey(
        "Crisis",
        on_delete=models.CASCADE,
        related_name="affectations_competences"
    )

    competence = models.ForeignKey(
        "Competence",
        on_delete=models.CASCADE,
        related_name="affectations"
    )

    equipe = models.ForeignKey(
        "Team",
        on_delete=models.CASCADE,
        related_name="affectations"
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

    def __str__(self):
        return (
            f"{self.crise.name} - "
            f"{self.competence.nom} - "
            f"{self.equipe.name}"
        )
