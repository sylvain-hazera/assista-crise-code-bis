# Alertes : règles, préférences, canaux et passerelles radio, diffusions.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .crypto_fields import EncryptedEmailField, EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_mesh_commun import PROTOCOLES_RADIO


class PorteeAlerte(models.TextChoices):
    """Où une règle d'alerte regarde (18/12/2026) : le secteur de la structure, ou, pour une
    commune, tout son département avec des seuils à part."""
    SECTEUR = "SECTEUR", "Son secteur"
    DEPARTEMENT = "DEPARTEMENT", "Le département"
    #: Jamais évaluée : ce que reçoit une coordination départementale qu'on active
    #: (01/01/2027, core/alertes_coordination.py).
    MODELE = "MODELE", "Modèle des coordinations"


class RegleAlerte(EnvironmentScopedModel):
    """Une ligne de la matrice des alertes automatiques d'une collectivité : un phénomène naturel,
    ses deux seuils et comment prévenir (core/alertes_naturelles.py, 24/11/2026). Les seuils et
    réglages sont ceux du catalogue, ramenés dans ses bornes à l'enregistrement."""

    DESTINATAIRES = [("CONTACTS", "Contacts de la collectivité"), ("PRINCIPAUX", "Contacts principaux seulement")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="regles_alerte")
    phenomene = models.CharField(max_length=30)
    actif = models.BooleanField(default=False)
    seuils = models.JSONField(default=dict, blank=True)
    #: Modes d'envoi (18/12/2026) : notification (site et application), courriel, radio directe.
    application = models.BooleanField(default=True)
    email = models.BooleanField(default=True)
    radio_si_exceptionnel = models.BooleanField(default=True)
    silence_nuit = models.BooleanField(default=True)
    destinataires = models.CharField(max_length=12, choices=DESTINATAIRES, default="CONTACTS")
    portee = models.CharField(max_length=12, choices=PorteeAlerte.choices, default=PorteeAlerte.SECTEUR)
    #: La coordination départementale à qui est cette règle (01/01/2027) ; vide = l'institution.
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, null=True, blank=True, related_name="regles_alerte")
    #: Règle d'une coordination restée celle du modèle national : elle change avec lui.
    suit_modele = models.BooleanField(default=False)
    modifie_le = models.DateTimeField(auto_now=True)
    modifie_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "phenomene", "portee", "environment"],
                                    condition=models.Q(equipe__isnull=True),
                                    name="uq_regle_alerte_institution_phenomene_portee"),
            models.UniqueConstraint(fields=["equipe", "phenomene", "environment"],
                                    condition=models.Q(equipe__isnull=False), name="uq_regle_alerte_equipe_phenomene"),
        ]

    def _valeurs(self):
        from .alertes_naturelles import PAR_CODE, valeurs_conseillees
        return {**valeurs_conseillees(PAR_CODE[self.phenomene]), **(self.seuils or {})}

    def seuil(self, niveau):
        return float(self._valeurs()["exceptionnel" if niveau == "EXCEPTIONNEL" else "alerte"])

    def reglage(self, nom):
        return float(self._valeurs()[nom])

    def __str__(self):
        return f"{self.phenomene} — {self.institution.nom} ({'active' if self.actif else 'inactive'})"


class NiveauReceptionAlerte(models.TextChoices):
    """Ce qu'une personne veut recevoir d'un canal (18/12/2026)."""
    TOUT = "TOUT", "Toutes les alertes"
    EXCEPTIONNEL = "EXCEPTIONNEL", "Les alertes exceptionnelles seulement"
    RIEN = "RIEN", "Rien"


class PreferencesAlertes(models.Model):
    """Les choix d'une personne pour les alertes automatiques, canal par canal (18/12/2026) :
    notification (site et applications), courriel, radio. Absente = tout recevoir."""
    utilisateur = models.OneToOneField("User", on_delete=models.CASCADE, primary_key=True,
                                       related_name="preferences_alertes")
    application = models.CharField(max_length=12, choices=NiveauReceptionAlerte.choices,
                                   default=NiveauReceptionAlerte.TOUT)
    courriel = models.CharField(max_length=12, choices=NiveauReceptionAlerte.choices,
                                default=NiveauReceptionAlerte.TOUT)
    radio = models.CharField(max_length=12, choices=NiveauReceptionAlerte.choices,
                             default=NiveauReceptionAlerte.TOUT)
    modifie_le = models.DateTimeField(auto_now=True)

    def accepte(self, canal, niveau):
        choix = getattr(self, canal)
        return choix == NiveauReceptionAlerte.TOUT or (choix == NiveauReceptionAlerte.EXCEPTIONNEL
                                                       and niveau == "EXCEPTIONNEL")


class MoyensAlerteRadio(EnvironmentScopedModel):
    """Diffusion des alertes d'une structure sur les canaux radio de sa région et de son
    département (18/12/2026, core/alertes_radio.py). Tant que `canaux_choisis` est faux, ce sont
    les canaux proposés par défaut du catalogue (CanalAlerte.par_defaut)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.OneToOneField("Institution", on_delete=models.CASCADE, related_name="moyens_alerte_radio")
    meshcore = models.BooleanField(default=False)
    meshtastic = models.BooleanField(default=False)
    canaux_choisis = models.BooleanField(default=False)
    canaux = models.ManyToManyField("CanalAlerte", blank=True, related_name="+")
    #: EXCEPTIONNEL (par défaut) ou TOUT.
    niveau = models.CharField(max_length=12, default="EXCEPTIONNEL")
    modifie_le = models.DateTimeField(auto_now=True)
    modifie_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class CanalAlerte(EnvironmentScopedModel):
    """Un canal radio où partent les alertes (18/12/2026, seconde demande de Sylvain : « mapper un
    canal à une ou plusieurs passerelles, modifier les canaux, en ajouter, en enlever »).

    Sans `institution` : le catalogue de la région, réglé par l'administrateur (page « Canaux
    d'alerte radio »). Avec : un canal propre à une structure. `cle_hex` vide = canal public :
    MeshCore `#nom` (clé dérivée du nom), Meshtastic clé par défaut (AQ==). Ses passerelles :
    PasserelleAlerte.canal ; `repli` : si aucune ne l'a fait entendre, celles de la région."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    protocole = models.CharField(max_length=10, choices=PROTOCOLES_RADIO)
    nom = models.CharField(max_length=40)
    region_code = models.CharField(max_length=3, blank=True, default="")
    departement_code = models.CharField(max_length=3, blank=True, default="")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, null=True, blank=True,
                                    related_name="canaux_alerte")
    #: Clé d'un canal privé saisi à la main (chiffrée, jamais renvoyée par l'API).
    cle_hex = EncryptedTextField(max_length=64, null=True, blank=True)
    #: Canal repris d'une radio de la structure (seconde précision de Sylvain, 18/12/2026 : « le
    #: catalogue se nourrit des canaux mis sur les passerelles de l'institution + les canaux
    #: généralistes ») : la clé reste celle du canal de la radio.
    canal_meshcore = models.ForeignKey("CanalMeshCore", on_delete=models.CASCADE, null=True, blank=True,
                                       related_name="+")
    canal_meshtastic = models.ForeignKey("CanalMeshtastic", on_delete=models.CASCADE, null=True, blank=True,
                                         related_name="+")
    description = models.CharField(max_length=200, blank=True, default="")
    #: Région radio MeshCore où émettre (19/12/2026 : « #gironde » dans fr-33, « #landes » dans
    #: fr-40, « #fr-naq » dans fr-naq), sans « # ». Vide : la région par défaut de l'émission.
    region_radio = models.CharField(max_length=30, blank=True, default="")
    par_defaut = models.BooleanField(default=False)
    repli = models.BooleanField(default=True)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    modifie_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["protocole", "departement_code", "nom"]
        constraints = [
            models.UniqueConstraint(fields=["environment", "protocole", "region_code", "nom"],
                                    condition=models.Q(institution__isnull=True), name="uq_canal_alerte_region"),
            models.UniqueConstraint(fields=["environment", "protocole", "institution", "nom"],
                                    condition=models.Q(institution__isnull=False), name="uq_canal_alerte_structure"),
        ]

    def __str__(self):
        return f"{self.get_protocole_display()} {self.nom}"


class PasserelleAlerte(EnvironmentScopedModel):
    """Une passerelle qui émet les alertes radio d'une région, dans l'ordre (18/12/2026). La
    première émet ; si aucune autre ne l'entend dans la minute, la suivante réémet. Une structure
    peut y ajouter la sienne en secours (`ajoutee_par`)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    region_code = models.CharField(max_length=3)
    protocole = models.CharField(max_length=10, choices=PROTOCOLES_RADIO)
    compagnon_meshcore = models.ForeignKey("CompagnonMeshCore", on_delete=models.CASCADE, null=True, blank=True,
                                           related_name="alertes_regionales")
    compagnon_meshtastic = models.ForeignKey("CompagnonMeshtastic", on_delete=models.CASCADE, null=True, blank=True,
                                             related_name="alertes_regionales")
    ordre = models.PositiveSmallIntegerField(default=0)
    actif = models.BooleanField(default=True)
    ajoutee_par = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: Passerelle d'un canal précis (sinon : toute la région).
    canal = models.ForeignKey("CanalAlerte", on_delete=models.CASCADE, null=True, blank=True,
                              related_name="passerelles")
    #: Réglage propre à une structure : pour ses alertes, remplace celui de l'administrateur.
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, null=True, blank=True,
                                    related_name="passerelles_alerte")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["region_code", "protocole", "ordre", "date_creation"]

    @property
    def compagnon(self):
        return self.compagnon_meshcore if self.protocole == "MESHCORE" else self.compagnon_meshtastic


class DiffusionAlerteRadio(EnvironmentScopedModel):
    """Une alerte sur un canal radio : un seul message par canal et par événement, quel que soit
    le nombre de structures alertées (18/12/2026). `passerelles` : celles qui l'ont émise, dans
    l'ordre ; `messages` : les messages de canal correspondants."""
    EN_COURS, ENTENDUE, NON_CONFIRMEE = "EN_COURS", "ENTENDUE", "NON_CONFIRMEE"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    protocole = models.CharField(max_length=10, choices=PROTOCOLES_RADIO)
    canal = models.CharField(max_length=40)
    cle = models.CharField(max_length=160)
    region_code = models.CharField(max_length=3, blank=True, default="")
    texte = models.TextField()
    alerte = models.ForeignKey("AlerteNaturelle", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="diffusions_radio")
    canal_alerte = models.ForeignKey("CanalAlerte", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    passerelles = models.JSONField(default=list, blank=True)
    messages = models.JSONField(default=list, blank=True)
    statut = models.CharField(max_length=14, default=EN_COURS)
    essai = models.BooleanField(default=False)
    date_creation = models.DateTimeField(auto_now_add=True)
    entendue_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["protocole", "canal", "cle", "environment"],
                                               name="uq_diffusion_alerte_radio")]


class AlerteTerritoriale(EnvironmentScopedModel):
    """Alerte déclarée par l'autorité d'un territoire (19/12/2026, Nouvelle-Calédonie) : une
    phase cyclonique (pré-alerte, alerte 1, alerte 2, sauvegarde) ou une alerte tsunami. Ni
    Météo-France ni aucune source ouverte ne la publie sous une forme lisible : la sécurité
    civile (DSCGR) ou le haut-commissariat la saisissent, et Assista-Crise la diffuse (voir
    core/alertes_territoire.py). Une ligne par événement (un cyclone nommé), qui change de phase
    jusqu'à sa levée ; `historique` garde chaque changement."""
    territoire = models.CharField(max_length=3, db_index=True)
    nature = models.CharField(max_length=10)
    niveau = models.CharField(max_length=30)
    nom = models.CharField(max_length=80, blank=True, default="")
    #: Codes INSEE concernés ; vide = tout le territoire.
    communes = models.JSONField(default=list, blank=True)
    message = models.TextField(blank=True, default="")
    declaree_par = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="alertes_territoriales")
    declaree_par_utilisateur = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True,
                                                 related_name="+")
    declaree_le = models.DateTimeField()
    modifiee_le = models.DateTimeField()
    levee_le = models.DateTimeField(null=True, blank=True)
    historique = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-modifiee_le"]
        indexes = [models.Index(fields=["territoire", "levee_le"])]

    def __str__(self):
        return f"{self.territoire} {self.nature} {self.niveau} {self.nom}"


class AlertesCoordination(EnvironmentScopedModel):
    """L'interrupteur des alertes automatiques d'une coordination départementale (01/01/2027,
    core/alertes_coordination.py). Couper garde les réglages."""
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, related_name="alertes_coordination")
    active = models.BooleanField(default=False)
    modifie_le = models.DateTimeField(auto_now=True)
    modifie_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["equipe", "environment"], name="uq_alertes_coordination_equipe")]


class AlerteNaturelle(EnvironmentScopedModel):
    """Une alerte émise par le moteur : l'historique de la collectivité, l'anti-doublon (`cle` =
    l'événement), et le support des deux gestes « ouvrir une crise » et « demander les
    disponibilités ». Titre et détail chiffrés : ils situent un danger avant qu'il soit public."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="alertes_naturelles")
    phenomene = models.CharField(max_length=30)
    cle = models.CharField(max_length=120)
    niveau = models.CharField(max_length=12, choices=[("ALERTE", "Alerte"), ("EXCEPTIONNEL", "Exceptionnel")])
    valeur = models.FloatField(null=True, blank=True)
    titre = EncryptedTextField()
    detail = EncryptedTextField(blank=True, default="")
    lieu = gis_models.PointField(srid=4326, null=True, blank=True)
    emise_le = models.DateTimeField(db_index=True)
    bilan = models.JSONField(default=dict, blank=True)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="alertes_naturelles")
    campagne = models.ForeignKey("CampagneDisponibilite", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="alertes_naturelles")
    # Ce qui a réellement déclenché l'alerte, une ligne par fait relevé (18/12/2026), et la carte
    # du phénomène à l'heure de l'alerte (GeoJSON, `role` sur chaque objet) : la source, elle,
    # ne garde souvent que le dernier relevé (core/alerte_orage.py).
    declencheurs = models.JSONField(default=list, blank=True)
    carte = models.JSONField(null=True, blank=True)
    # Le tempo : relevé à telle heure, prévu à telle heure (core/alertes_naturelles.texte_tempo).
    tempo = models.JSONField(default=dict, blank=True)
    #: La règle qui l'a émise : le secteur, ou le département (règle à seuils à part, 18/12/2026).
    portee = models.CharField(max_length=12, choices=PorteeAlerte.choices, default=PorteeAlerte.SECTEUR)
    #: La coordination départementale qui l'a reçue (01/01/2027) ; vide = l'institution.
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="alertes_naturelles")
    #: Suivi de l'événement (18/12/2026) : `fin_le` = dernier instant où il était encore là (dernière
    #: image radar de l'orage, dernier passage du satellite sur le feu, fin de la prévision) ;
    #: `suivi_le` = dernière mise à jour de la carte (core/suivi_alertes.py).
    fin_le = models.DateTimeField(null=True, blank=True)
    suivi_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["institution", "phenomene", "cle"])]
        ordering = ["-emise_le"]

    def __str__(self):
        return f"{self.phenomene} {self.niveau} — {self.institution_id}"


class VigilanceDiffusee(EnvironmentScopedModel):
    """Niveau de vigilance déjà annoncé à une institution pour un phénomène (anti-doublon entre
    deux relevés). Une ligne par institution et par phénomène tant que l'épisode dure ; elle est
    supprimée quand le phénomène repasse sous le seuil, pour que l'épisode suivant soit annoncé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="vigilances_diffusees",
    )
    departement_code = models.CharField(max_length=3)
    phenomene = models.PositiveSmallIntegerField()
    couleur = models.PositiveSmallIntegerField()
    date_diffusion = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "phenomene"], name="uq_vigilance_diffusee_institution_phenomene"),
        ]

    def __str__(self):
        return f"Vigilance {self.couleur} phénomène {self.phenomene} -> {self.institution.nom}"


class DestinataireAlerte(EnvironmentScopedModel):
    """Une ligne du tableau « Qui est prévenu » (01/01/2027, core/destinataires_alerte.py) : une
    personne, un rôle tenu par quelqu'un, ou l'astreinte du plan communal ; et les alertes
    automatiques, le niveau et les moyens qui la concernent."""

    class Genre(models.TextChoices):
        PERSONNE = "PERSONNE", "Une personne"
        ROLE = "ROLE", "Un rôle"
        ASTREINTE = "ASTREINTE", "La personne d'astreinte"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="destinataires_alerte")
    #: La coordination départementale à qui est ce tableau ; vide = l'institution.
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, null=True, blank=True, related_name="destinataires_alerte")
    genre = models.CharField(max_length=10, choices=Genre.choices, default=Genre.PERSONNE)
    #: Nom du rôle (« Élu d'astreinte ») ; vide pour une personne, dont le nom est chez son titulaire.
    libelle = models.CharField(max_length=120, blank=True, default="")
    #: Vrai : toutes les alertes, y compris celles que le catalogue recevra plus tard.
    toutes = models.BooleanField(default=True)
    phenomenes = models.JSONField(default=list, blank=True)
    exceptionnel_seulement = models.BooleanField(default=False)
    application = models.BooleanField(default=True)
    email = models.BooleanField(default=True)
    sms = models.BooleanField(default=False)
    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["date_creation"]


class TitulaireAlerte(models.Model):
    """Qui est derrière une ligne : un compte de la structure, ou quelqu'un sans compte (nom,
    courriel, téléphone chiffrés). Les dates, facultatives et incluses, font un tour de rôle."""

    destinataire = models.ForeignKey(DestinataireAlerte, on_delete=models.CASCADE, related_name="titulaires")
    utilisateur = models.ForeignKey("User", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    nom = EncryptedTextField(blank=True, default="")
    courriel = EncryptedEmailField(blank=True, default="")
    telephone = EncryptedTextField(blank=True, default="")
    debut = models.DateField(null=True, blank=True)
    fin = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["debut", "id"]
