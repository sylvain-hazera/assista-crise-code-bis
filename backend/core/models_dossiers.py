# Dossiers, missions, documents, biens sinistrés.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, PosteCellule, secure_document_path
from .models_comptes import User
from .models_soumissions import Request, Offer
from .models_habitations import StatutEvaluationHabitation, NatureDegatsHabitation


class Dossier(EnvironmentScopedModel):

    class Priorite(models.TextChoices):
        URGENTE = "URGENTE", "Urgente"
        NORMALE = "NORMALE", "Normale"
        BASSE = "BASSE", "Basse"

    class Statut(models.TextChoices):

        EN_ATTENTE_DISTRIBUTION = (
            "EN_ATTENTE_DISTRIBUTION",
             "En attente de distribution"
        )
        NOUVEAU = "NOUVEAU", "Nouveau"
        EN_ATTENTE_AFFECTATION = (
            "EN_ATTENTE_AFFECTATION",
            "En attente d'affectation"
        )
        AFFECTE = "AFFECTE", "Affecté"
        EN_COURS = "EN_COURS", "En cours"
        # Une équipe est passée, il manque du matériel ou un renfort (core/besoins_moyens.py).
        EN_ATTENTE_MOYENS = "EN_ATTENTE_MOYENS", "En attente de moyens"
        RESOLU = "RESOLU", "Résolu"
        CLOTURE = "CLOTURE", "Clôturé"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    numero = models.CharField(
        max_length=50,
        unique=True
    )

    crise = models.ForeignKey(
        "Crisis",
        on_delete=models.CASCADE,
        related_name="dossiers"
    )

    competence = models.ForeignKey(
        "Competence",
        on_delete=models.PROTECT,
        related_name="dossiers",
        null=True,
        blank=True
    )

    # Besoin précis à l'origine du dossier, capturé à la création (une compétence peut servir
    # plusieurs besoins) : classe le dossier en ressource ou moyen.
    besoin = models.ForeignKey(
        "Besoin",
        on_delete=models.SET_NULL,
        related_name="dossiers",
        null=True,
        blank=True,
    )

    equipe = models.ForeignKey(
        "Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dossiers"
    )

    mission = models.ForeignKey(
        "Mission",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dossiers",
        help_text="Mission à laquelle ce dossier est rattaché, si affecté en tant que tel "
                   "(affectation groupée de demandes). Une mission peut regrouper plusieurs "
                   "équipes ; l'équipe précise pour CE dossier reste `equipe` ci-dessus.",
    )

    demande = models.ForeignKey(
        "Request",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dossiers",
        help_text="Demande d'aide à l'origine de ce dossier, si affecté depuis une demande.",
    )

    information = models.ForeignKey(
        "Information",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dossiers",
        help_text="Signalement divers à l'origine de ce dossier, si affecté depuis un signalement.",
    )

    habitation = models.ForeignKey(
        "Habitation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dossiers",
        help_text="Habitation à l'origine de ce dossier, si créé depuis le module "
                   "d'estimation des dégâts (rattachement accepté ou dégâts constatés).",
    )

    # Dossier GÉNÉRIQUE : ouvert pour une mission d'intérêt général, à la demande d'une
    # institution et non d'une personne qui appelle à l'aide. Il n'a donc ni demande, ni
    # signalement, ni habitation d'origine -- mais il porte le chat, les photos et la
    # traçabilité de l'intervention, ce pour quoi il existe.
    generique = models.BooleanField(default=False)
    institution_demandeuse = models.ForeignKey(
        "Institution",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="dossiers_demandes",
        help_text="Institution à la demande de laquelle ce dossier générique a été ouvert.",
    )

    titre = EncryptedTextField(
        max_length=255
    )

    description = EncryptedTextField()

    statut = models.CharField(
        max_length=50,
        choices=Statut.choices,
        default=Statut.NOUVEAU
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    date_affectation = models.DateTimeField(
        null=True,
        blank=True
    )

    date_resolution = models.DateTimeField(
        null=True,
        blank=True
    )

    date_cloture = models.DateTimeField(
        null=True,
        blank=True
    )

    priorite = models.CharField(
        max_length=10,
        choices=Priorite.choices,
        default=Priorite.NORMALE,
        help_text="Priorité de traitement, réglable par le chef d'équipe pour trier ses dossiers.",
    )

    ordre = models.PositiveIntegerField(
        default=0,
        help_text="Ordre d'intervention manuel au sein de son équipe (le plus petit en premier) "
                   "— permet à un chef d'équipe de terrain d'organiser sa tournée.",
    )

    # Urgence signalée par un participant, qui notifie les régulateurs
    # (DossierViewSet.marquer_important).
    important = models.BooleanField(default=False)
    date_signalement_important = models.DateTimeField(null=True, blank=True)

    # Version utilisée par la synchronisation satellite pour détecter un conflit
    # (core/sync_outbox.py).
    modifie_le = models.DateTimeField(auto_now=True)

    # Passage d'un poste de la cellule à un autre (29/11/2026, voir PosteCellule) : vide, le poste
    # se déduit du dossier (signalement → Coordination, matériel → Logistique, sinon Soutien).
    poste_cellule = models.CharField(max_length=12, choices=PosteCellule.choices, blank=True, default="")
    poste_transmis_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    poste_transmis_le = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.numero} - {self.titre}"


class Mission(EnvironmentScopedModel):
    """Objectif opérationnel auquel des équipes sont affectées et sous lequel des dossiers sont
    regroupés."""

    class Statut(models.TextChoices):
        EN_PREPARATION = "EN_PREPARATION", "En préparation"
        EN_COURS = "EN_COURS", "En cours"
        TERMINEE = "TERMINEE", "Terminée"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    titre = EncryptedTextField(
        max_length=255
    )

    description = EncryptedTextField(
        blank=True,
        null=True
    )

    # Nullable : une mission courante d'équipe peut exister sans crise.
    crise = models.ForeignKey(
        "Crisis",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="missions"
    )

    equipes = models.ManyToManyField(
        "Team",
        blank=True,
        related_name="missions"
    )

    statut = models.CharField(
        max_length=20,
        choices=Statut.choices,
        default=Statut.EN_PREPARATION
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    date_cloture = models.DateTimeField(
        null=True,
        blank=True
    )

    # Institution qui COMMANDE la mission (la mairie qui demande une garde du feu). Sert aussi
    # au périmètre : c'est par elle qu'une mission sans équipe ni crise reste rattachée à
    # quelqu'un. Vide sur les missions créées avant le 16/11/2026 sans équipe.
    institution = models.ForeignKey(
        "Institution",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="missions_commandees",
    )

    # Mission d'intérêt général (garde du feu, surveillance d'un site, ronde) : elle ne répond
    # pas à l'appel à l'aide de quelqu'un, elle est demandée par l'institution elle-même. Elle
    # peut donc donner lieu à des dossiers GÉNÉRIQUES, sans demandeur (voir Dossier.generique),
    # ouverts à la demande -- un par jour de garde, par exemple.
    #
    # `titre` est un intitulé GÉNÉRIQUE dans tous les cas : il nomme un type de mission
    # (« Garde du feu »), jamais une personne ni une adresse. Ce qui est propre à une
    # intervention va dans le dossier.
    interet_general = models.BooleanField(default=False)

    # Modèle de plan d'origine : évite de recréer la mission si le plan est réactivé.
    modele_origine = models.ForeignKey(
        "PlanMissionModele",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="missions_instanciees",
    )

    # Voir Dossier.modifie_le — même rôle pour la synchronisation local -> central.
    modifie_le = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.titre


class DossierCommentaire(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    dossier = models.ForeignKey(
        Dossier,
        on_delete=models.CASCADE,
        related_name="commentaires"
    )

    auteur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField()

    date_creation = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.dossier.numero}"

class DossierHistorique(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    dossier = models.ForeignKey(
        Dossier,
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

class Document(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    fichier = models.FileField(
        upload_to=secure_document_path,
        max_length=255,
        validators=[validate_image_file]
    )

    auteur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    date_upload = models.DateTimeField(
        auto_now_add=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    sha256 = models.CharField(
        max_length=64,
        blank=True,
        null=True
    )

    metadata_publiques = models.JSONField(
        default=dict,
        blank=True
    )

    metadata_privees = EncryptedJSONField(
        default=dict,
        blank=True
    )

    demande = models.ForeignKey(
        Request,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents"
    )

    offre = models.ForeignKey(
        Offer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents"
    )

    dossier = models.ForeignKey(
        Dossier,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents"
    )

    bien = models.ForeignKey(
        "BienSinistre", on_delete=models.CASCADE, null=True, blank=True, related_name="documents",
        help_text="Bien sinistré autre qu'une habitation (véhicule, bateau, hangar…).",
    )

    pret = models.ForeignKey(
        "PretMateriel", on_delete=models.CASCADE, null=True, blank=True, related_name="documents",
        help_text="Prêt de matériel dont cette photo documente l'état.",
    )
    #: « DEPART » ou « RETOUR » : à quelle fiche d'état du prêt la photo appartient.
    moment_pret = models.CharField(max_length=6, blank=True, default="")
    signalement_pei = models.ForeignKey(
        "SignalementPEI", on_delete=models.CASCADE, null=True, blank=True, related_name="documents",
        help_text="Signalement de point d'eau incendie que cette photo accompagne (24/11/2026).",
    )
    manifestation = models.ForeignKey(
        "Manifestation", on_delete=models.CASCADE, null=True, blank=True, related_name="documents",
        help_text="Manifestation d'association : feuille de route, plan, arrêté (26/11/2026).",
    )

    habitation = models.ForeignKey(
        "Habitation",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents"
    )

    def __str__(self):
        return str(self.id)


class DossierParticipant(EnvironmentScopedModel):

    class Role(models.TextChoices):
        DEMANDEUR = "DEMANDEUR", "Demandeur"
        OFFRANT = "OFFRANT", "Offrant"
        REGULATION = "REGULATION", "Régulation"
        EQUIPE = "EQUIPE", "Équipe"
        OBSERVATEUR = "OBSERVATEUR", "Observateur"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    dossier = models.ForeignKey(
        Dossier,
        on_delete=models.CASCADE,
        related_name="participants"
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="dossiers_participes"
    )

    role = models.CharField(
        max_length=30,
        choices=Role.choices
    )

    date_ajout = models.DateTimeField(
        auto_now_add=True
    )

    date_derniere_vue = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        unique_together = (
            "dossier",
            "utilisateur",
            "role"
        )


class TypeBienSinistre(models.TextChoices):
    VEHICULE = "VEHICULE", "Véhicule (voiture, utilitaire, camion)"
    DEUX_ROUES = "DEUX_ROUES", "Deux-roues"
    BATEAU = "BATEAU", "Bateau"
    CARAVANE = "CARAVANE", "Caravane, camping-car, mobil-home"
    ENGIN = "ENGIN", "Engin, matériel agricole ou de chantier"
    BATIMENT_AGRICOLE = "BATIMENT_AGRICOLE", "Bâtiment agricole, hangar, annexe"
    COMMERCE = "COMMERCE", "Commerce, local professionnel"
    MOBILIER_URBAIN = "MOBILIER_URBAIN", "Voirie, mobilier urbain, réseau"
    AUTRE = "AUTRE", "Autre bien"


class BienSinistre(EnvironmentScopedModel):
    """Un bien sinistré qui n'est pas une habitation : les voitures brûlées d'un feu de forêt,
    un bateau, un hangar, du matériel, de la voirie.

    `Habitation` suit les maisons, adresse par adresse. Tout le reste n'a pas d'adresse à soi,
    se décrit autrement (une immatriculation, un numéro de série) et appartient souvent à
    quelqu'un qu'on ne connaît pas sur le moment. On relève donc ce qu'on voit -- ce que c'est,
    où c'est, ce qui l'a touché, les photos (`Document.bien`) -- et l'on complète le propriétaire
    plus tard, pour lui remettre le dossier (core/rapports_pdf.py).

    Chiffrés : l'identification (une immatriculation désigne une personne), le lieu saisi et les
    coordonnées du propriétaire. Les mêmes états et causes de dommage que pour une habitation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="biens_sinistres")
    institution = models.ForeignKey("Institution", on_delete=models.PROTECT, null=True, blank=True, related_name="biens_sinistres",
                                    help_text="La collectivité qui a relevé le bien.")
    type_bien = models.CharField(max_length=30, choices=TypeBienSinistre.choices, default=TypeBienSinistre.VEHICULE)
    designation = EncryptedTextField(max_length=200, help_text="Ce que c'est, en clair : « Renault Clio grise ».")
    identification = EncryptedTextField(blank=True, default="", help_text="Immatriculation, numéro de série, de coque…")
    description = EncryptedTextField(blank=True, default="")
    adresse = EncryptedTextField(blank=True, default="", help_text="Adresse ou repère : « devant le 14 allée des Pins ».")
    commune_code = models.CharField(max_length=10, blank=True, null=True)
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    nature_degats = models.CharField(max_length=20, choices=NatureDegatsHabitation.choices, blank=True, default="")
    statut_evaluation = models.CharField(max_length=20, choices=StatutEvaluationHabitation.choices,
                                         default=StatutEvaluationHabitation.DEGATS_FORTS)
    proprietaire_nom = EncryptedTextField(blank=True, default="")
    proprietaire_email = EncryptedTextField(blank=True, default="")
    proprietaire_telephone = EncryptedTextField(blank=True, default="")
    rapport_envoye_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="biens_sinistres_releves")
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self):
        return self.designation


class RapportConserve(EnvironmentScopedModel):
    """Un rapport PDF gardé sur le serveur jusqu'à la clôture de sa crise (core/cloture_crise.py).

    Chiffré sur le disque, comme les autres fichiers sensibles : il porte des noms, des adresses
    et des photos de biens privés. On garde la dernière édition de chaque rapport ; `effacer`
    retire le fichier ET la ligne, parce que supprimer une ligne ne supprime pas son fichier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: « dossier », « mission », « crise » ou « bien ».
    nature = models.CharField(max_length=20)
    objet_id = models.UUIDField()
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, null=True, blank=True, related_name="rapports_conserves")
    #: Pour un rapport de crise : la collectivité dont c'est le point de vue.
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="rapports_conserves")
    fichier = models.FileField(storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255)
    sha256 = models.CharField(max_length=64)
    taille = models.PositiveIntegerField(default=0)
    toutes_les_photos = models.BooleanField(default=False)
    edite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="rapports_edites")
    date_edition = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_edition"]
        indexes = [models.Index(fields=["nature", "objet_id"])]

    def effacer(self):
        if self.fichier:
            self.fichier.delete(save=False)
        self.delete()


class DemandeRapport(EnvironmentScopedModel):
    """Le lien personnel envoyé par courriel quand la clôture d'une crise est proposée : il
    permet à la personne de se faire envoyer SON rapport, à l'adresse où le lien est parti.

    Un lien par personne et par rapport. Il ne donne accès à rien d'autre, et disparaît avec la
    clôture. L'adresse est chiffrée, comme partout."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="demandes_rapport")
    nature = models.CharField(max_length=20)       # « dossier » ou « bien »
    objet_id = models.UUIDField()
    email = EncryptedTextField()
    role = models.CharField(max_length=20, blank=True, default="")      # BENEFICIAIRE, PARTICIPANT, PROPRIETAIRE
    # Chiffré ; retrouvé par son empreinte exacte (`jeton_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    jeton = EncryptedTextField(max_length=64)
    jeton_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    nb_envois = models.PositiveIntegerField(default=0)
    envois_du_jour = models.PositiveIntegerField(default=0)
    dernier_envoi = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
