# Ce qui manque à un dossier pour être traité : matériel ou renfort (01/01/2027).
#
# Réexporté par core/models.py. Règle à garder : ne jamais importer core.models au premier niveau
# d'ici (import circulaire).
import uuid

from django.db import models

from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_comptes import User


class BesoinDossier(EnvironmentScopedModel):
    """« Il manque quelque chose » : l'équipe sur place déclare ce qu'il faut pour finir. Le dossier
    attend, le PC cherche, puis confie la suite à une équipe (core/besoins_moyens.py)."""

    class Genre(models.TextChoices):
        MATERIEL = "MATERIEL", "Matériel"
        RENFORT = "RENFORT", "Renfort"

    class Statut(models.TextChoices):
        DEMANDE = "DEMANDE", "À trouver"
        RESERVE = "RESERVE", "Trouvé, à mettre en place"
        SERVI = "SERVI", "Mis en place"
        ANNULE = "ANNULE", "Plus nécessaire"

    #: Tiré par l'appareil quand la saisie se fait sans réseau : un second envoi ne crée rien.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey("Dossier", on_delete=models.CASCADE, related_name="besoins_moyens")
    genre = models.CharField(max_length=8, choices=Genre.choices, default=Genre.MATERIEL)
    libelle = models.CharField(max_length=80)
    #: Le libellé sans accent, majuscule ni pluriel : « Sac de sable » et « sacs de sable » s'additionnent.
    cle = models.CharField(max_length=80, db_index=True)
    quantite = models.PositiveIntegerField(default=1)
    urgent = models.BooleanField(default=False)
    precision = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=8, choices=Statut.choices, default=Statut.DEMANDE, db_index=True)
    declare_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    #: Dernière fois que quelqu'un a vérifié que le besoin tient toujours.
    confirme_le = models.DateTimeField(null=True, blank=True)
    date_fin = models.DateTimeField(null=True, blank=True)
    reservation = models.ForeignKey("ReservationStock", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="besoins_moyens")

    class Meta:
        ordering = ["date_creation"]
