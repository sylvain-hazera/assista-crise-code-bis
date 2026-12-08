"""Les annonces, leurs photos et leur planning, les referents, les echanges.

Decisions de Sylvain (06/12/2026) :
- des etoiles (1 a 5), jamais de prix ;
- un echange ne compte qu'une fois valide par les DEUX collectivites ;
- pas de solde affiche ni de classement : le pret circule (A prete a B qui prete a C...) et une
  petite commune a faible budget ne doit pas etre montree du doigt ;
- un pret ou un don dans le cadre d'une crise alimente des compteurs separes ;
- un don reste simple (un panneau, le sable restant d'un chantier) : aucun papier exige.
"""
import os
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from core.crypto_fields import EncryptedEmailField, EncryptedTextField
from core.models import EnvironmentScopedModel


class TypeAnnonce(models.TextChoices):
    PRET = "PRET", "Prêt"
    ECHANGE = "ECHANGE", "Échange"
    DON = "DON", "Don"


class Nature(models.TextChoices):
    OBJET = "OBJET", "Objet ou matériel"
    SERVICE = "SERVICE", "Service (avec agent)"


class Categorie(models.TextChoices):
    SIGNALISATION = "SIGNALISATION", "Signalisation"
    VOIRIE = "VOIRIE", "Voirie et matériaux"
    ESPACES_VERTS = "ESPACES_VERTS", "Espaces verts"
    ENGINS = "ENGINS", "Engins et tracteurs"
    VEHICULES = "VEHICULES", "Véhicules"
    EVENEMENTIEL = "EVENEMENTIEL", "Événementiel (barrières, podium, tentes)"
    MOBILIER = "MOBILIER", "Mobilier"
    OUTILLAGE = "OUTILLAGE", "Outillage"
    INFORMATIQUE = "INFORMATIQUE", "Informatique et bureau"
    BATIMENT = "BATIMENT", "Bâtiment"
    SERVICE_TECHNIQUE = "SERVICE_TECHNIQUE", "Service technique"
    AUTRE = "AUTRE", "Autre"


class Disponibilite(models.TextChoices):
    IMMEDIATE = "IMMEDIATE", "Tout de suite"
    DELAI = "DELAI", "Sous un délai"
    PLANNING = "PLANNING", "Selon le planning"


class EtatAnnonce(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    PUBLIEE = "PUBLIEE", "Publiée"
    RETIREE = "RETIREE", "Retirée"


class Annonce(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(
        "core.Institution", on_delete=models.CASCADE, related_name="platexco_annonces")
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platexco_annonces")

    type = models.CharField(max_length=10, choices=TypeAnnonce.choices)
    nature = models.CharField(max_length=10, choices=Nature.choices, default=Nature.OBJET)
    categorie = models.CharField(max_length=20, choices=Categorie.choices, default=Categorie.AUTRE)
    titre = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    quantite = models.CharField(max_length=60, blank=True, default="",
                                help_text="Libre : « 12 barrières », « environ 3 m3 ».")
    etoiles = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    #: Pour un echange : ce que la collectivite aimerait en retour.
    contrepartie_souhaitee = models.TextField(blank=True, default="")

    disponibilite = models.CharField(
        max_length=10, choices=Disponibilite.choices, default=Disponibilite.IMMEDIATE)
    delai_jours = models.PositiveSmallIntegerField(null=True, blank=True)

    #: Le materiel peut etre mobilise en cas d'urgence, de crise ou de situation exceptionnelle
    #: (filtre « mobilisable en crise » des annonces).
    mobilisable_crise = models.BooleanField(default=False)
    #: Ou le materiel est range : un lieu de stockage d'Assista-Crise (core.DepotStock), le meme
    #: que dans la gestion des stocks de la collectivite. Son nom se montre aux autres
    #: collectivites, son adresse seulement a la collectivite qui publie.
    lieu_stockage = models.ForeignKey(
        "core.DepotStock", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platexco_annonces")

    #: Le contact choisi dans l'annuaire de la collectivite (le meme qu'Assista-Crise). Ses nom,
    #: fonction, telephone et e-mail sont recopies ci-dessous a l'enregistrement.
    contact = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platexco_annonces_contact")

    # Le contact est un agent : chiffre, comme toute donnee de personne.
    contact_nom = EncryptedTextField(blank=True, default="")
    contact_fonction = EncryptedTextField(blank=True, default="")
    contact_telephone = EncryptedTextField(blank=True, default="")
    contact_email = EncryptedEmailField(blank=True, null=True)

    etat = models.CharField(max_length=10, choices=EtatAnnonce.choices, default=EtatAnnonce.BROUILLON)
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    publiee_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-publiee_le", "-cree_le"]
        indexes = [models.Index(fields=["environment", "etat", "categorie"])]

    def __str__(self):
        return f"{self.titre} ({self.get_type_display()}, {self.etoiles} etoiles)"

    def publier(self):
        self.etat = EtatAnnonce.PUBLIEE
        if not self.publiee_le:
            self.publiee_le = timezone.now()


def chemin_photo(instance, filename):
    """Sous photos/ : jamais servi en direct (config/urls.py, proxy), seulement par l'API."""
    return os.path.join("photos", "platexco", str(instance.annonce_id), f"{uuid.uuid4().hex}.jpg")


class PhotoAnnonce(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    annonce = models.ForeignKey(Annonce, on_delete=models.CASCADE, related_name="photos")
    fichier = models.ImageField(upload_to=chemin_photo, max_length=255)
    ordre = models.PositiveSmallIntegerField(default=0)
    ajoutee_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "ajoutee_le"]


class Creneau(models.Model):
    """Une periode ou l'objet ou le service est disponible (annonce « selon le planning »)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    annonce = models.ForeignKey(Annonce, on_delete=models.CASCADE, related_name="creneaux")
    debut = models.DateField()
    fin = models.DateField()

    class Meta:
        ordering = ["debut"]


class Referent(EnvironmentScopedModel):
    """Qui valide un echange au nom de la collectivite. Designe par le contact principal de la
    collectivite (ou un administrateur). Tant qu'aucun n'est designe, le contact principal
    valide lui-meme."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(
        "core.Institution", on_delete=models.CASCADE, related_name="platexco_referents")
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="platexco_referent_de")
    designe_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    designe_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["institution", "utilisateur"], name="uq_platexco_referent")]


class EtatEchange(models.TextChoices):
    PROPOSE = "PROPOSE", "En attente de validation"
    VALIDE = "VALIDE", "Validé"
    REFUSE = "REFUSE", "Refusé"
    ANNULE = "ANNULE", "Annulé"


class Echange(EnvironmentScopedModel):
    """Un pret, un echange ou un don entre deux collectivites.

    Le fournisseur est la collectivite de l'annonce, le beneficiaire celle qui la recoit. Pour
    un echange, le beneficiaire fournit en retour une contrepartie, avec ses propres etoiles.
    Le titre, le type et la nature sont recopies : l'annonce peut etre retiree ou modifiee
    ensuite sans que l'historique change."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    annonce = models.ForeignKey(
        Annonce, on_delete=models.SET_NULL, null=True, blank=True, related_name="echanges")
    fournisseur = models.ForeignKey(
        "core.Institution", on_delete=models.PROTECT, related_name="platexco_echanges_fournis")
    beneficiaire = models.ForeignKey(
        "core.Institution", on_delete=models.PROTECT, related_name="platexco_echanges_recus")

    titre = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=TypeAnnonce.choices)
    nature = models.CharField(max_length=10, choices=Nature.choices, default=Nature.OBJET)
    categorie = models.CharField(max_length=20, choices=Categorie.choices, default=Categorie.AUTRE)
    etoiles = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    contrepartie = models.TextField(blank=True, default="")
    etoiles_contrepartie = models.PositiveSmallIntegerField(
        default=0, validators=[MinValueValidator(0), MaxValueValidator(5)])

    debut = models.DateField(null=True, blank=True)
    fin = models.DateField(null=True, blank=True)
    message = models.TextField(blank=True, default="")

    #: Rattache a une crise d'Assista-Crise : compte dans « entraide de crise », jamais dans
    #: le quotidien.
    crise = models.ForeignKey(
        "core.Crisis", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platexco_echanges")

    etat = models.CharField(max_length=10, choices=EtatEchange.choices, default=EtatEchange.PROPOSE)
    propose_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    propose_le = models.DateTimeField(auto_now_add=True)
    valide_fournisseur_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    valide_fournisseur_le = models.DateTimeField(null=True, blank=True)
    valide_beneficiaire_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    valide_beneficiaire_le = models.DateTimeField(null=True, blank=True)
    #: Date qui place l'echange dans un trimestre : le debut du pret, sinon le jour ou la
    #: seconde validation est arrivee.
    date_effet = models.DateField(null=True, blank=True, db_index=True)
    motif = models.TextField(blank=True, default="", help_text="Motif du refus ou de l'annulation.")
    clos_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-propose_le"]
        constraints = [models.CheckConstraint(
            condition=~models.Q(fournisseur=models.F("beneficiaire")),
            name="ck_platexco_echange_deux_collectivites")]

    def __str__(self):
        return f"{self.titre} : {self.fournisseur} -> {self.beneficiaire}"

    @property
    def de_crise(self) -> bool:
        return self.crise_id is not None
