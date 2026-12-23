# Dons : foyers sinistrés, appels aux dons, engagements.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_comptes import User
from .models_stocks import DepotStock


# ── Appels aux dons (core/appels_dons.py, 17/11/2026) ────────────────────────────────────────

class PublicDon(models.TextChoices):
    HOMME = "HOMME", "Homme"
    FEMME = "FEMME", "Femme"
    GARCON = "GARCON", "Garçon"
    FILLE = "FILLE", "Fille"
    BEBE = "BEBE", "Bébé"


class FoyerSinistre(EnvironmentScopedModel):
    """Un foyer qui a tout perdu, et ce qu'il lui faut. Reste dans l'institution qui l'accompagne :
    un appel aux dons n'en montre que des quantités, jamais un nom ni une composition."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="foyers_sinistres")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="foyers_sinistres")
    reference = models.CharField(max_length=20)
    nom = EncryptedTextField()
    contact = EncryptedTextField(blank=True, default="")
    adresse = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reference"]


class PersonneFoyer(models.Model):
    """Un membre du foyer : de quoi choisir ses vêtements. Ni nom, ni date de naissance."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    foyer = models.ForeignKey(FoyerSinistre, on_delete=models.CASCADE, related_name="personnes")
    public = models.CharField(max_length=6, choices=PublicDon.choices)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    taille_haut = EncryptedTextField(max_length=12, blank=True, default="")
    taille_bas = EncryptedTextField(max_length=12, blank=True, default="")
    pointure = EncryptedTextField(max_length=6, blank=True, default="")


class BesoinFoyer(models.Model):
    """Une chose qu'il faut à un foyer, précisément : « T-shirt, homme, L, 3 »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    foyer = models.ForeignKey(FoyerSinistre, on_delete=models.CASCADE, related_name="besoins")
    famille = models.CharField(max_length=30)
    designation = EncryptedTextField(max_length=120)
    public = models.CharField(max_length=6, choices=PublicDon.choices, blank=True, default="")
    taille = EncryptedTextField(max_length=20, blank=True, default="")
    neuf_exige = models.BooleanField(default=False)
    #: `quantite` : ce qu'il faut pour tenir dans la durée. `quantite_urgence` : ce qu'il faut pour
    #: passer les premiers jours. Trois T-shirts dépannent, ils ne couvrent pas le besoin.
    quantite = models.PositiveIntegerField(default=1)
    quantite_urgence = models.PositiveIntegerField(default=1)
    quantite_remise = models.PositiveIntegerField(default=0)
    #: Ce qui rend la demande précise et humaine : « son vélo rose », « ses cartes Pokémon ».
    #: Repris tel quel dans l'appel, donc lu de tous : jamais de nom.
    message = EncryptedTextField(blank=True, default="")

    A_COUVRIR, DEPANNE, COUVERT = "A_COUVRIR", "DEPANNE", "COUVERT"

    @property
    def etat(self) -> str:
        """« À couvrir » tant que le foyer n'a pas de quoi passer les premiers jours ; « dépanné »
        ensuite ; « couvert » quand il a ce qu'il faut pour durer."""
        if self.quantite_remise >= self.quantite:
            return self.COUVERT
        return self.DEPANNE if self.quantite_remise >= min(self.quantite_urgence, self.quantite) and self.quantite_remise > 0 else self.A_COUVRIR


class StatutAppelDons(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    OUVERT = "OUVERT", "Ouvert"
    CLOS = "CLOS", "Clos"


class AppelAuxDons(EnvironmentScopedModel):
    """Ce qu'une institution demande, à la pièce près, aux autres institutions (voir
    core/appels_dons.py). Chaque ligne se ferme quand elle est couverte."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="appels_aux_dons")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    titre = EncryptedTextField(max_length=200)
    description = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=10, choices=StatutAppelDons.choices, default=StatutAppelDons.BROUILLON)
    #: Où livrer : un point de regroupement de la crise, ou un dépôt de l'institution.
    point = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    depot = models.ForeignKey(DepotStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_aux_dons")
    livraison_adresse = EncryptedTextField(blank=True, default="")
    livraison_horaires = EncryptedTextField(max_length=200, blank=True, default="")
    contact_nom = EncryptedTextField(blank=True, default="")
    contact_telephone = EncryptedTextField(blank=True, default="")
    contact_email = EncryptedTextField(blank=True, default="")
    #: Jusqu'où l'appel est lancé, en kilomètres autour de `centre`. Vide : toute la France.
    #: On commence près (les dons arrivent vite, le transport est court) et on élargit si le
    #: besoin n'est pas couvert.
    portee_km = models.PositiveIntegerField(null=True, blank=True)
    #: Le point d'où la distance se mesure : la crise, à défaut la commune de l'institution.
    centre = gis_models.PointField(srid=4326, null=True, blank=True)
    #: Les institutions déjà prévenues de l'appel : quand on élargit le périmètre, seules les
    #: nouvelles venues le sont (core/notifications_dons.prevenir_le_reseau).
    institutions_prevenues = models.JSONField(default=list, blank=True)
    #: Jours laissés à un engagement pour annoncer son envoi avant d'être relâché.
    delai_engagement_jours = models.PositiveSmallIntegerField(default=7)
    date_ouverture = models.DateTimeField(null=True, blank=True)
    date_cloture = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]


class BesoinDon(models.Model):
    """Une ligne d'un appel : quoi, pour qui, quelle taille, combien. `quantite_recue` ne compte
    que ce qui est arrivé et a été compté."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appel = models.ForeignKey(AppelAuxDons, on_delete=models.CASCADE, related_name="besoins")
    famille = models.CharField(max_length=30)
    designation = models.CharField(max_length=120)
    public = models.CharField(max_length=6, choices=PublicDon.choices, blank=True, default="")
    taille = models.CharField(max_length=20, blank=True, default="")
    neuf_exige = models.BooleanField(default=False)
    precision = EncryptedTextField(max_length=200, blank=True, default="")
    #: Le mot personnel d'une demande (« son vélo rose ») : une telle ligne ne se fond pas dans
    #: les autres. Lu de tous, avis public compris : jamais de nom.
    message = EncryptedTextField(max_length=300, blank=True, default="")
    #: Pour combien de personnes (ou de foyers, sans public) : on demande « des T-shirts L pour
    #: 14 personnes », pas « 56 T-shirts ».
    nb_beneficiaires = models.PositiveIntegerField(default=1)
    quantite_voulue = models.PositiveIntegerField()
    #: La part qu'il faut tout de suite, pour passer les premiers jours.
    quantite_urgente = models.PositiveIntegerField(default=0)
    quantite_recue = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["famille", "designation", "public", "taille"]
        constraints = [models.UniqueConstraint(fields=["appel", "famille", "designation", "public", "taille", "message"],
                                               name="uq_besoindon_ligne_message")]


class StatutEnvoiDon(models.TextChoices):
    ANNONCE = "ANNONCE", "Annoncé"
    RECU = "RECU", "Reçu"


class EnvoiDon(EnvironmentScopedModel):
    """Un envoi annoncé par une institution qui s'est engagée : ce qui part, quand, par qui."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appel = models.ForeignKey(AppelAuxDons, on_delete=models.CASCADE, related_name="envois")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="envois_de_dons")
    statut = models.CharField(max_length=8, choices=StatutEnvoiDon.choices, default=StatutEnvoiDon.ANNONCE)
    date_expedition = models.DateField()
    arrivee_prevue = models.DateField(null=True, blank=True)
    transporteur = EncryptedTextField(max_length=200, blank=True, default="")
    contact = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    recu_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]


class StatutEngagementDon(models.TextChoices):
    PROMIS = "PROMIS", "Promis"
    EXPEDIE = "EXPEDIE", "Expédié"
    RECU = "RECU", "Reçu"
    RELACHE = "RELACHE", "Relâché (délai dépassé)"
    ANNULE = "ANNULE", "Annulé"


class EngagementDon(models.Model):
    """« J'en fournis 6 sur 14 » : la quantité qu'une institution s'engage à fournir sur une ligne.
    Tant qu'il tient, les autres ne collectent pas cette part."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    besoin = models.ForeignKey(BesoinDon, on_delete=models.CASCADE, related_name="engagements")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="engagements_de_dons")
    quantite = models.PositiveIntegerField()
    quantite_recue = models.PositiveIntegerField(null=True, blank=True)
    statut = models.CharField(max_length=8, choices=StatutEngagementDon.choices, default=StatutEngagementDon.PROMIS)
    envoi = models.ForeignKey(EnvoiDon, on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements")
    expire_le = models.DateTimeField()
    #: Le rappel « votre engagement sera rendu aux autres dans deux jours » ne part qu'une fois.
    rappel_envoye_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]
