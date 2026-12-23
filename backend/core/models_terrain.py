# Terrain : formulaires, messages, marqueurs, standard téléphonique.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.utils import timezone
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_crises import Crisis


class FormulaireTerrain(EnvironmentScopedModel):
    """Un questionnaire de terrain composé par une collectivité (voir
    core/formulaires_terrain.py) : évaluation de dégâts, recensement de besoins, visite de
    site... `questions` est la liste validée par `nettoyer_questions`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="formulaires_terrain")
    crise = models.ForeignKey(
        Crisis, on_delete=models.SET_NULL, null=True, blank=True, related_name="formulaires_terrain")
    titre = EncryptedTextField(max_length=150)
    description = EncryptedTextField(blank=True, default="")
    questions = models.JSONField(default=list)
    # Fermé : il reste lisible avec ses réponses, mais on n'y répond plus.
    actif = models.BooleanField(default=True)
    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="formulaires_terrain_crees")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self):
        return self.titre


class ReponseFormulaireTerrain(EnvironmentScopedModel):
    """Une réponse à un questionnaire de terrain. Chiffrée ; seule la position reste lisible,
    parce que PostGIS doit la lire.

    `identifiant_client` est tiré sur l'appareil au moment de la saisie : une réponse renvoyée
    après une coupure de réseau n'est enregistrée qu'une fois."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    formulaire = models.ForeignKey(FormulaireTerrain, on_delete=models.CASCADE, related_name="reponses")
    auteur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="reponses_formulaires_terrain")
    institution_auteur = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reponses_formulaires_terrain")
    identifiant_client = models.UUIDField()
    donnees = EncryptedTextField()
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    saisie_le = models.DateTimeField(null=True, blank=True)
    date_reception = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_reception"]
        constraints = [
            models.UniqueConstraint(
                fields=["formulaire", "identifiant_client"], name="uq_reponse_formulaire_identifiant_client"),
        ]


class NatureAppelStandard(models.TextChoices):
    DEMANDE_AIDE = "DEMANDE_AIDE", "Demande d'aide"
    OFFRE_AIDE = "OFFRE_AIDE", "Offre d'aide"
    SIGNALEMENT = "SIGNALEMENT", "Signalement"
    PERSONNE_DISPARUE = "PERSONNE_DISPARUE", "Personne disparue"
    RENSEIGNEMENT = "RENSEIGNEMENT", "Demande de renseignement"
    AUTRE = "AUTRE", "Autre"


class SuiteAppelStandard(models.TextChoices):
    A_TRAITER = "A_TRAITER", "À traiter"
    TRANSMIS = "TRANSMIS", "Transmis"
    TRAITE = "TRAITE", "Traité"
    SANS_SUITE = "SANS_SUITE", "Sans suite"


class AppelStandard(EnvironmentScopedModel):
    """Une fiche d'appel du standard de crise d'une collectivité (17/11/2026) : qui a appelé,
    pour quoi, et quelle suite a été donnée — voir core/standard_crise.py.

    Tout ce qui parle de la personne est chiffré. Un appel qui demande une intervention ouvre
    un dossier (`dossier`), qui ne reprend aucune de ces données : il renvoie à la fiche.

    18/11/2026, correction de Sylvain : une demande d'aide, une offre, un signalement ou une
    personne disparue reçus par téléphone ne sont PAS notés ici à part — ce serait un doublon.
    L'agent remplit le formulaire public à la place de l'appelant, et la vraie fiche est créée ;
    celle-ci n'en garde que la trace de l'appel (qui a décroché, quand) et y renvoie
    (`demandes`, `offres`, `informations`, `recherches`). Seuls « renseignement » et « autre »
    se saisissent directement ici."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="appels_standard")
    crise = models.ForeignKey(Crisis, on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_standard")
    #: Numéro lisible, par institution : c'est lui qu'on cite au téléphone et dans le dossier.
    numero = models.PositiveIntegerField()
    nature = models.CharField(max_length=20, choices=NatureAppelStandard.choices)
    appelant_nom = EncryptedTextField(blank=True, default="")
    appelant_telephone = EncryptedTextField(blank=True, default="")
    lieu = EncryptedTextField(blank=True, default="")
    objet = EncryptedTextField()
    suite = models.CharField(max_length=15, choices=SuiteAppelStandard.choices, default=SuiteAppelStandard.A_TRAITER)
    suite_donnee = EncryptedTextField(blank=True, default="")
    dossier = models.ForeignKey(
        "Dossier", on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_standard")
    recu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_standard_recus")
    date_appel = models.DateTimeField(auto_now_add=True)
    traite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="appels_standard_traites")
    traite_le = models.DateTimeField(null=True, blank=True)
    #: Tiré par le navigateur à l'ouverture du formulaire : un formulaire qui crée plusieurs
    #: fiches (deux besoins dans une même demande) ne laisse qu'UNE fiche d'appel.
    identifiant_saisie = models.UUIDField(null=True, blank=True)
    demandes = models.ManyToManyField("Request", blank=True, related_name="appels_standard")
    offres = models.ManyToManyField("Offer", blank=True, related_name="appels_standard")
    informations = models.ManyToManyField("Information", blank=True, related_name="appels_standard")
    recherches = models.ManyToManyField("RecherchePersonne", blank=True, related_name="appels_standard")

    class Meta:
        ordering = ["-date_appel"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "numero", "environment"], name="uq_appel_standard_institution_numero"),
            models.UniqueConstraint(
                fields=["institution", "identifiant_saisie", "environment"],
                condition=models.Q(identifiant_saisie__isnull=False), name="uq_appel_standard_saisie"),
        ]


class PhotoReponseTerrain(EnvironmentScopedModel):
    """Une photo jointe à une réponse de formulaire de terrain, pour une question de type
    PHOTO : la fissure, la toiture, la laisse de crue. Chiffrée sur le disque.

    Elle arrive APRÈS sa réponse, par un envoi à part (un fichier ne voyage pas dans un JSON),
    et porte elle aussi un identifiant tiré sur l'appareil : renvoyée après une coupure de
    réseau, elle n'est rangée qu'une fois."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reponse = models.ForeignKey(
        "ReponseFormulaireTerrain", on_delete=models.CASCADE, related_name="photos")
    question_cle = models.CharField(max_length=40)
    identifiant_client = models.UUIDField()
    fichier = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        validators=[validate_image_file],
    )
    date_ajout = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_ajout"]
        constraints = [
            models.UniqueConstraint(
                fields=["reponse", "identifiant_client"], name="uq_photo_reponse_terrain_identifiant_client"),
        ]


class MessageTerrain(EnvironmentScopedModel):
    """Un message de terrain en un geste, envoyé par un intervenant depuis l'application
    (22/11/2026) : « arrivé sur les lieux », « intervention terminée », « demande de premiers
    secours »… par les données, ou par radio (Meshtastic, MeshCore) avec une étiquette lisible
    (core/messages_terrain.py). Donne au poste de commandement le statut de chacun, et lève
    une alerte prioritaire pour un danger ou une demande de secours.

    Ouvert à tout membre d'une équipe de la mission : c'est la réponse à l'écart n° 1 du
    dossier de l'application (un bénévole ne pouvait déclarer aucun statut)."""

    class Type(models.TextChoices):
        ARRIVE = "ARRIVE", "Arrivé sur les lieux"
        SITUATION = "SITUATION", "Message de situation"
        TERMINEE = "TERMINEE", "Intervention terminée"
        EN_ROUTE_SUIVANTE = "EN_ROUTE_SUIVANTE", "En route vers l'intervention suivante"
        DISPONIBLE = "DISPONIBLE", "Disponible en retour"
        INDISPONIBLE = "INDISPONIBLE", "Non disponible en retour"
        RENFORT = "RENFORT", "Demande de renfort"
        DANGER = "DANGER", "Danger / problème sur place"
        PAUSE = "PAUSE", "En pause"
        PREMIERS_SECOURS = "PREMIERS_SECOURS", "Demande de premiers secours"
        # 27/11/2026 : un besoin relevé sur place (« ⚑BES … EVAC·A·EQ »), qui devient une demande.
        BESOIN = "BESOIN", "Besoin relevé sur le terrain"
        # 12/12/2026 : des animaux d'élevage vus sur place (« ⚑ANI … DV·EQ 3 »).
        ANIMAUX = "ANIMAUX", "Animaux d'élevage signalés"

    class Canal(models.TextChoices):
        DONNEES = "DONNEES", "Données"
        MESHTASTIC = "MESHTASTIC", "Meshtastic"
        MESHCORE = "MESHCORE", "MeshCore"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    auteur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="messages_terrain")
    mission = models.ForeignKey("Mission", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_terrain")
    #: Le dossier (l'intervention) que le message concerne : les boutons sont dans la fiche du
    #: dossier, à l'intérieur de la mission (22/11/2026).
    dossier = models.ForeignKey("Dossier", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_terrain")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_terrain")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_terrain")
    type = models.CharField(max_length=20, choices=Type.choices)
    texte = EncryptedTextField(blank=True, default="")
    nombre = models.PositiveIntegerField(null=True, blank=True)
    #: Position au moment de l'envoi, chiffrée comme toute position d'une personne.
    latitude = EncryptedTextField(blank=True, default="")
    longitude = EncryptedTextField(blank=True, default="")
    canal = models.CharField(max_length=12, choices=Canal.choices, default=Canal.DONNEES)
    #: Parti aussi par radio avant d'arriver par les données (ou l'inverse).
    canaux_recus = models.JSONField(default=list, blank=True)
    emis_le = models.DateTimeField()
    recu_le = models.DateTimeField(auto_now_add=True)
    #: Identifiant court donné par le téléphone : un message arrivé par radio puis par les
    #: données n'est enregistré qu'une fois. Pas une donnée personnelle.
    identifiant_client = models.CharField(max_length=16)
    #: Danger ou demande de secours vus par le poste de commandement (23/11/2026) : qui l'a pris
    #: en compte, et quand. Une alerte non prise en compte reste en tête du pilotage.
    pris_en_compte_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="messages_terrain_pris_en_compte")
    pris_en_compte_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-emis_le"]
        constraints = [models.UniqueConstraint(fields=["auteur", "identifiant_client"], name="uq_message_terrain_client")]


class MarqueurTerrain(EnvironmentScopedModel):
    """Un marqueur d'incident posé sur la carte par le terrain (26/11/2026) : feu, personne
    trouvée, route coupée… Il arrive par la radio (format MeshCore SAR, `S:<émoji>:…`, sur
    Meshtastic comme sur MeshCore), par l'application ou par le site (core/marqueurs_terrain.py).
    Affiché tout de suite sur la carte de la crise ou de la manifestation ; le régulateur est
    prévenu et décide du traitement.

    Une route a trois états (coupée totalement, une voie libérée, axe libéré) : un nouvel état
    remplace le marqueur de route voisin (`remplace`), qui reste comme historique."""

    class Source(models.TextChoices):
        MESHTASTIC = "MESHTASTIC", "Radio Meshtastic"
        MESHCORE = "MESHCORE", "Radio MeshCore"
        APPLICATION = "APPLICATION", "Application"
        SITE = "SITE", "Site"
        SIGNALEMENT = "SIGNALEMENT", "Signalement du public"

    class Decision(models.TextChoices):
        A_TRAITER = "A_TRAITER", "À traiter"
        PRIS_EN_COMPTE = "PRIS_EN_COMPTE", "Pris en compte"
        CLOS = "CLOS", "Clos"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="marqueurs_terrain")
    manifestation = models.ForeignKey("Manifestation", on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="marqueurs_terrain")
    emoji = models.CharField(max_length=16)
    #: Code dérivé de l'émoji (core/marqueurs_terrain.GENRES) : FEU, ROUTE_COUPEE…
    genre = models.CharField(max_length=20)
    #: Le lieu de l'incident (pas la position d'une personne), comme un point de crise.
    location = gis_models.PointField(srid=4326)
    note = EncryptedTextField(blank=True, default="")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="marqueurs_terrain")
    #: Le nom radio de l'émetteur quand il n'est pas un compte connu.
    auteur_libre = EncryptedTextField(blank=True, default="")
    source = models.CharField(max_length=12, choices=Source.choices)
    canal_nom = models.CharField(max_length=100, blank=True, default="")
    #: Le signalement du public d'où vient ce marqueur (source SIGNALEMENT, 26/11/2026). Un
    #: simple identifiant, sans clé étrangère : le marqueur se synchronise du satellite vers le
    #: central, le signalement pas forcément.
    signalement_id = models.UUIDField(null=True, blank=True, db_index=True)
    cree_le = models.DateTimeField(default=timezone.now)
    remplace = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="remplace_par")
    actif = models.BooleanField(default=True)
    decision = models.CharField(max_length=16, choices=Decision.choices, default=Decision.A_TRAITER)
    traite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    traite_le = models.DateTimeField(null=True, blank=True)
    #: Modifié des deux côtés pendant une coupure (satellite / central) : voir core/sync_outbox.py.
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-cree_le"]
        indexes = [models.Index(fields=["crise", "actif"]), models.Index(fields=["manifestation", "actif"])]
