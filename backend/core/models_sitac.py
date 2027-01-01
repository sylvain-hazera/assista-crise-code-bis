# SITAC des collectivités (31/12/2026) : le dessin de la situation d'une crise et ses versions
# figées. Règles dans core/sitac.py.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid

from django.contrib.gis.db import models as gis_models
from django.db import models

from .crypto_fields import EncryptedJSONField, EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_comptes import User


class ObjetSitac(EnvironmentScopedModel):
    """Un secteur, une zone, un axe ou un point posé par une collectivité sur la SITAC d'une crise.
    Jamais effacé : retiré, il reste daté pour le retour d'expérience."""

    class Etat(models.TextChoices):
        PREVU = "PREVU", "Prévu"
        EN_PLACE = "EN_PLACE", "En place"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="objets_sitac")
    #: La collectivité qui l'a posé : elle seule le modifie.
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="objets_sitac")
    #: Code de core/sitac.GENRES, qui donne sa forme, sa couleur et son pendant en signalement.
    genre = models.CharField(max_length=24)
    geometrie = gis_models.GeometryField(srid=4326)
    libelle = EncryptedTextField(blank=True, default="")
    note = EncryptedTextField(blank=True, default="")
    responsable = EncryptedTextField(blank=True, default="")
    canal = EncryptedTextField(blank=True, default="", help_text="Canal radio ou téléphone du secteur.")
    etat = models.CharField(max_length=10, choices=Etat.choices, default=Etat.EN_PLACE)
    #: Genre MOYEN : l'équipe posée à la main, quand son téléphone ne donne pas sa position.
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, null=True, blank=True, related_name="objets_sitac")
    #: Son pendant côté signalements : l'un fermé, l'autre l'est aussi.
    marqueur = models.ForeignKey("MarqueurTerrain", on_delete=models.SET_NULL, null=True, blank=True, related_name="objets_sitac")
    pose_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    retire_le = models.DateTimeField(null=True, blank=True)
    retire_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["cree_le"]
        indexes = [models.Index(fields=["crise", "retire_le"])]


class SitacFigee(EnvironmentScopedModel):
    """La SITAC telle qu'elle était à une heure donnée : numérotée, jamais modifiée. Sans auteur
    ni note de signalement, et sans adresse d'habitant (core/sitac.photographie)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="sitacs_figees")
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="sitacs_figees")
    numero = models.PositiveIntegerField()
    titre = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    instantane = EncryptedJSONField(default=dict)
    figee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    figee_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-numero"]
        constraints = [models.UniqueConstraint(fields=["crise", "numero"], name="uq_sitac_figee_numero")]
