# Manifestations : postes, inscriptions, partage entre communes.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_benevoles import EngagementPersonnel


# ════════════════════════════════════════════════════════
# Manifestations d'association et bénévolat (26/11/2026)
# ════════════════════════════════════════════════════════
# Demande de Sylvain après l'annonce de FCBA 33 (Floirac Citizen Band Amitié) : plannings des
# manifestations, des dispositifs de signalisation radio et des exercices, inscription sur les
# créneaux, suivi des heures et des kilomètres, valorisation du bénévolat. Le relevé d'heures
# existant (`EngagementPersonnel`) est étendu, pas doublé. Voir core/manifestations.py et
# core/benevolat.py.


class TypeManifestation(models.TextChoices):
    MANIFESTATION = "MANIFESTATION", "Manifestation"
    SIGNALISATION_RADIO = "SIGNALISATION_RADIO", "Dispositif de signalisation radio"
    EXERCICE = "EXERCICE", "Exercice"
    FORMATION = "FORMATION", "Formation"
    REUNION = "REUNION", "Réunion"
    AUTRE = "AUTRE", "Autre"


class StatutManifestation(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    PUBLIEE = "PUBLIEE", "Publiée"
    ANNULEE = "ANNULEE", "Annulée"
    TERMINEE = "TERMINEE", "Terminée"


class Manifestation(EnvironmentScopedModel):
    """Une activité d'association hors crise : une course à baliser, un dispositif radio, un
    exercice, une formation. Le bureau la crée et la publie ; les membres s'inscrivent sur ses
    postes. Un brouillon n'est visible que du bureau."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="manifestations")
    type = models.CharField(max_length=20, choices=TypeManifestation.choices, default=TypeManifestation.MANIFESTATION)
    titre = EncryptedTextField(max_length=200)
    lieu = EncryptedTextField(max_length=300, blank=True, default="")
    #: Pour qui : « Mairie de Floirac, course des 10 km ».
    organisateur = EncryptedTextField(max_length=300, blank=True, default="")
    #: Feuille de route, consignes opérationnelles.
    consignes = EncryptedTextField(blank=True, default="")
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    commune_code = models.CharField(max_length=10, blank=True, default="")
    #: Les communes traversées (codes INSEE) : une course peut en traverser plusieurs. Chacune est
    #: invitée et reçoit les demandes de l'association (core/partage_manifestation.py).
    communes = models.JSONField(default=list, blank=True)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    statut = models.CharField(max_length=10, choices=StatutManifestation.choices, default=StatutManifestation.BROUILLON)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="manifestations_creees")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["debut"]
        indexes = [models.Index(fields=["institution", "debut"])]

    def __str__(self) -> str:
        return f"{self.get_type_display()} du {timezone.localtime(self.debut):%d/%m/%Y}"


class PosteManifestation(EnvironmentScopedModel):
    """Un créneau à tenir : « Carrefour D936, signaleur radio, 8 h – 12 h, 2 places »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="postes")
    intitule = EncryptedTextField(max_length=200)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    places = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(500)])
    remarque = EncryptedTextField(blank=True, default="")
    #: Le type de point, pris dans le catalogue des points de crise (26/11/2026) : PC de
    #: manifestation, point de signalisation, point de transit, poste de secours… Les postes ne
    #: deviennent pas des points de crise : ils n'entrent ni dans les listes des crises ni dans le PCS.
    type_point = models.ForeignKey("PointType", on_delete=models.SET_NULL, null=True, blank=True, related_name="postes_manifestation")
    #: Où le signaleur s'installe (ou le PC).
    location = gis_models.PointField(srid=4326, null=True, blank=True)

    class Meta:
        ordering = ["debut"]


class StatutInscriptionPoste(models.TextChoices):
    INSCRIT = "INSCRIT", "Inscrit"
    LISTE_ATTENTE = "LISTE_ATTENTE", "Liste d'attente"
    DESISTE = "DESISTE", "Désisté"
    PRESENT = "PRESENT", "Présent"
    ABSENT = "ABSENT", "Absent"


class InscriptionPoste(EnvironmentScopedModel):
    """Un bénévole sur un poste. Une seule ligne par personne et par poste : se désister puis se
    réinscrire réutilise la ligne (et la remet en fin de liste d'attente si le poste est plein)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteManifestation, on_delete=models.CASCADE, related_name="inscriptions")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="inscriptions_postes")
    statut = models.CharField(max_length=14, choices=StatutInscriptionPoste.choices, default=StatutInscriptionPoste.INSCRIT)
    #: Rang dans la file : l'heure de la (ré)inscription.
    inscrit_le = models.DateTimeField(default=timezone.now)
    pointe_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    pointe_le = models.DateTimeField(null=True, blank=True)
    #: La ligne de relevé d'heures que le pointage « présent » a créée.
    engagement = models.OneToOneField(
        EngagementPersonnel, on_delete=models.SET_NULL, null=True, blank=True, related_name="inscription_poste")

    class Meta:
        ordering = ["inscrit_le"]
        constraints = [models.UniqueConstraint(fields=["poste", "utilisateur"], name="uq_inscription_poste")]


class ContactManifestation(EnvironmentScopedModel):
    """L'annuaire d'une manifestation (14/12/2026) : organisateur, secours, sono, buvette, mairie
    du jour… Le bureau le tient ; le bureau et les inscrits le voient. Nom, téléphone, courriel et
    note chiffrés ; le rôle reste en clair pour trier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="contacts")
    #: « Organisateur », « Poste de secours », « Sono »…
    role = models.CharField(max_length=120)
    nom = EncryptedTextField(blank=True, default="")
    organisme = EncryptedTextField(blank=True, default="")
    telephone = EncryptedTextField(blank=True, default="")
    email = EncryptedTextField(blank=True, default="")
    note = EncryptedTextField(blank=True, default="")
    ordre = models.PositiveSmallIntegerField(default=0)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "date_creation"]


class InvitationCommune(models.TextChoices):
    PREVENUE = "PREVENUE", "Prévenue sur la plateforme"
    INVITEE = "INVITEE", "Invitée par courriel à rejoindre la plateforme"
    INJOIGNABLE = "INJOIGNABLE", "Injoignable (ni compte, ni adresse)"


class PartageManifestation(EnvironmentScopedModel):
    """Ce que la commune partage avec l'association pour UNE manifestation sur son territoire
    (26/11/2026). Une ligne par commune traversée ; le tableau des demandes et des offres est dans
    `LignePartage`. Ce que la mairie remplit (référent, consignes, arrêté) est chiffré."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manifestation = models.ForeignKey(Manifestation, on_delete=models.CASCADE, related_name="partages")
    commune_code = models.CharField(max_length=10)
    mairie = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="partages_manifestations")
    #: Vide tant que la manifestation n'est pas publiée : la commune n'est invitée qu'à la publication.
    invitation = models.CharField(max_length=12, choices=InvitationCommune.choices, blank=True, default="")
    referent_nom = EncryptedTextField(max_length=150, blank=True, default="")
    referent_telephone = EncryptedTextField(max_length=30, blank=True, default="")
    consignes = EncryptedTextField(blank=True, default="")
    arrete = models.FileField(storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
                              null=True, blank=True)
    arrete_nom = EncryptedTextField(max_length=200, blank=True, default="")
    arrete_type = models.CharField(max_length=60, blank=True, default="")
    #: Crises déjà signalées à l'association pour cette commune (une seule fois chacune).
    crises_signalees = models.JSONField(default=list, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["manifestation", "commune_code"], name="uq_partage_manifestation_commune")]


class ElementPartage(models.TextChoices):
    # Ce que l'association peut demander (enjeu faible, hors crise).
    CONTACT_JOUR_J = "CONTACT_JOUR_J", "Contact mairie le jour J"
    ALERTES_COMMUNE = "ALERTES_COMMUNE", "Alertes de la commune"
    CRISE_COMMUNE = "CRISE_COMMUNE", "Crise sur la commune"
    CONSIGNES_ARRETE = "CONSIGNES_ARRETE", "Consignes et arrêté de la mairie"
    #: 14/12/2026 : le minimum pour intervenir sans le PCS -- l'astreinte de la commune sur les
    #: dates de la manifestation, et les élus et le personnel communal de l'annuaire.
    REPERTOIRE_COMMUNE = "REPERTOIRE_COMMUNE", "Répertoire de la commune (élu ou cadre d'astreinte)"
    # Ce que seule la mairie peut ouvrir, au cas par cas.
    INTERVENTION_CRISE = "INTERVENTION_CRISE", "Intervenir sur une crise ouverte"
    PCS_LECTURE = "PCS_LECTURE", "Plan communal de sauvegarde en lecture"
    REGISTRE_VULNERABLES = "REGISTRE_VULNERABLES", "Registre des personnes vulnérables"


class OriginePartage(models.TextChoices):
    DEMANDE_ASSOCIATION = "DEMANDE_ASSOCIATION", "Demandé par l'association"
    OFFERT_MAIRIE = "OFFERT_MAIRIE", "Proposé par la mairie"


class StatutLignePartage(models.TextChoices):
    DEMANDE = "DEMANDE", "En attente de la mairie"
    ACCEPTE = "ACCEPTE", "Accepté"
    REFUSE = "REFUSE", "Refusé"
    RETIRE = "RETIRE", "Retiré"


class LignePartage(EnvironmentScopedModel):
    """Une ligne du tableau « ce que l'association demande, ce que la commune accepte »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    partage = models.ForeignKey(PartageManifestation, on_delete=models.CASCADE, related_name="lignes")
    element = models.CharField(max_length=24, choices=ElementPartage.choices)
    origine = models.CharField(max_length=20, choices=OriginePartage.choices)
    statut = models.CharField(max_length=10, choices=StatutLignePartage.choices, default=StatutLignePartage.DEMANDE)
    #: INTERVENTION_CRISE : la crise sur laquelle la mairie fait intervenir l'association.
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["partage", "element"], name="uq_ligne_partage_element")]
