# Parc : véhicules, dispositifs, contrôles, entretien.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField
from .models_base import secure_controle_vehicule_photo_path, EnvironmentScopedModel
from .models_comptes import User
from .models_mobilisations import Mobilisation
from .models_benevoles import Qualification


# ── Dispositifs, véhicules et prévision (16/12/2026) ────────────────────────────────────────
#
# Demande de Sylvain après la lecture de ResOp (Croix-Rouge, 2020) : savoir « combien de
# dispositifs puis-je armer samedi de 14 h à 23 h ? » avant de lancer un appel ou de proposer
# son aide. Trois briques, toutes propres à une institution :
#   - le modèle de véhicule et son équipage (un VPSP exige un conducteur et deux équipiers
#     qualifiés), puis le parc, véhicule par véhicule, avec ses indisponibilités ;
#   - le modèle de dispositif : des postes, chacun avec un multiplicateur (« binôme de secours
#     × 3 »), son personnel et ses véhicules ; une plage d'ouverture (H24 ou horaires du jour) ;
#   - la prévision, calculée à la demande (core/prevision_dispositifs.py) : rien n'est stocké.


class GenreMoyen(models.TextChoices):
    """Ce qu'est un « moyen » du parc (16/12/2026) : une asso de transmissions a des valises
    relais, l'USAR des lots en caisses. Contrôle technique, assurance et kilométrage ne valent
    que pour ce qui roule seul ; la remorque a son contrôle technique, pas de compteur."""
    VEHICULE = "VEHICULE", "Véhicule"
    REMORQUE = "REMORQUE", "Remorque"
    LOT = "LOT", "Lot, valise, caisse"


class NatureEquipeMission(models.TextChoices):
    """Équipe de mission (16/12/2026) : sur le terrain (dans le pool des régulateurs), ou au
    poste de commandement (liaison, régulation, salle radio) : pas envoyée en mission."""
    TERRAIN = "TERRAIN", "Terrain"
    PC = "PC", "Poste de commandement"


class ModeleVehicule(EnvironmentScopedModel):
    """Un type de véhicule d'une institution : « VPSP », « VL de liaison », « Quad ».

    Propre à chaque institution : deux associations n'arment pas leur VPSP de la même façon."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="modeles_vehicule")
    genre = models.CharField(max_length=10, choices=GenreMoyen.choices, default=GenreMoyen.VEHICULE)
    nom = models.CharField(max_length=80)
    places = models.PositiveSmallIntegerField(null=True, blank=True,
                                              help_text="Places assises, équipage compris.")
    #: Ce qui le distingue sur le terrain : « 4x4 », « brancard », « treuil ».
    caracteristiques = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        constraints = [models.UniqueConstraint(fields=["institution", "environment", "nom"],
                                               name="uq_modele_vehicule_nom")]

    def __str__(self) -> str:
        return self.nom


class EquipageVehicule(models.Model):
    """Un rôle de l'équipage d'un modèle de véhicule : « Conducteur ×1 : permis B + PSE1 ».

    Les qualifications d'une ligne sont TOUTES exigées de la même personne ; un rôle sans
    qualification se tient par n'importe quel membre."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="equipage")
    role = models.CharField(max_length=80)
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)])
    qualifications = models.ManyToManyField(Qualification, blank=True, related_name="+")
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "role"]


class CarburantVehicule(models.TextChoices):
    GAZOLE = "GAZOLE", "Gazole"
    ESSENCE = "ESSENCE", "Essence"
    ELECTRIQUE = "ELECTRIQUE", "Électrique"
    HYBRIDE = "HYBRIDE", "Hybride"
    GPL = "GPL", "GPL"
    AUTRE = "AUTRE", "Autre"


class Vehicule(EnvironmentScopedModel):
    """Un véhicule du parc : « VPSP 2 ». Sa disponibilité se lit par ses indisponibilités."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="vehicules")
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.PROTECT, related_name="vehicules")
    indicatif = models.CharField(max_length=60, help_text="Le nom d'usage : « VPSP 2 », « Alpha 1 ».")
    #: Chiffrée : une immatriculation désigne un propriétaire.
    immatriculation = EncryptedTextField(max_length=20, blank=True, default="")
    remarque = models.TextField(blank=True, default="")
    # La fiche du véhicule (16/12/2026) : ce qu'on vérifie avant de le faire partir.
    marque = models.CharField(max_length=60, blank=True, default="")
    modele_constructeur = models.CharField(max_length=80, blank=True, default="",
                                           help_text="Le modèle du constructeur : « Master », « Transit ».")
    carburant = models.CharField(max_length=12, choices=CarburantVehicule.choices, blank=True, default="")
    date_mise_en_circulation = models.DateField(null=True, blank=True)
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    echeance_controle_technique = models.DateField(null=True, blank=True)
    echeance_assurance = models.DateField(null=True, blank=True)
    #: Le matériel à bord : le véhicule est un dépôt du stock de l'institution (créé au premier
    #: chargement), ce qui donne quantités, péremptions et transferts sans rien réinventer.
    depot = models.OneToOneField("DepotStock", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="vehicule")
    #: Le site : le local où il stationne (16/12/2026, « un site = un local physique »).
    base = models.ForeignKey("DepotStock", on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="vehicules_bases")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["indicatif"]

    def __str__(self) -> str:
        return self.indicatif


class MotifIndisponibiliteVehicule(models.TextChoices):
    MAINTENANCE = "MAINTENANCE", "Maintenance, réparation"
    ENGAGE = "ENGAGE", "Engagé"
    PRET = "PRET", "Prêté à une autre structure"
    AUTRE = "AUTRE", "Autre"


class IndisponibiliteVehicule(EnvironmentScopedModel):
    """Une période où le véhicule n'est pas disponible. `fin` vide : jusqu'à nouvel ordre
    (un engagement sur une crise se clôt au retour de l'équipe)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="indisponibilites")
    debut = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    motif = models.CharField(max_length=12, choices=MotifIndisponibiliteVehicule.choices,
                             default=MotifIndisponibiliteVehicule.MAINTENANCE)
    commentaire = models.CharField(max_length=255, blank=True, default="")
    mobilisation = models.ForeignKey(Mobilisation, on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="indisponibilites_vehicules")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["debut"]


class ModeleDispositif(EnvironmentScopedModel):
    """Ce qu'il faut pour tenir un dispositif type : « Poste de secours de manifestation »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="modeles_dispositif")
    nom = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    #: Ouvert en continu, ou sur une plage chaque jour (une manifestation de 14 h à 23 h). Une
    #: plage qui finit avant de commencer passe minuit (20 h → 2 h).
    h24 = models.BooleanField(default=True)
    heure_ouverture = models.TimeField(null=True, blank=True)
    heure_fermeture = models.TimeField(null=True, blank=True)
    #: Présence minimale d'une personne pour compter avec des relèves. Vide : seuls comptent
    #: ceux qui couvrent toute l'ouverture.
    duree_minimale_heures = models.PositiveSmallIntegerField(null=True, blank=True,
                                                             validators=[MinValueValidator(1), MaxValueValidator(24)])
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class PosteDispositif(models.Model):
    """Un poste du dispositif, répété `multiplicateur` fois : « Binôme de secours × 3 »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dispositif = models.ForeignKey(ModeleDispositif, on_delete=models.CASCADE, related_name="postes")
    nom = models.CharField(max_length=120)
    #: Le type de point qu'il tient, pris dans le catalogue des points (poste de secours, PC…).
    type_point = models.ForeignKey("PointType", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    multiplicateur = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(100)])
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "nom"]


class BesoinPoste(models.Model):
    """Le personnel d'un poste, EN PLUS de l'équipage de ses véhicules : « Chef de binôme ×1 :
    PSE2 ». Comme pour l'équipage, les qualifications d'une ligne sont toutes exigées."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteDispositif, on_delete=models.CASCADE, related_name="besoins")
    role = models.CharField(max_length=80)
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)])
    qualifications = models.ManyToManyField(Qualification, blank=True, related_name="+")
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "role"]


class VehiculePoste(models.Model):
    """Les véhicules d'un poste : « VPSP ×1 ». Leur équipage s'ajoute au personnel du poste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poste = models.ForeignKey(PosteDispositif, on_delete=models.CASCADE, related_name="vehicules")
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.PROTECT, related_name="+")
    nombre = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])


class AppareilMobilise(EnvironmentScopedModel):
    """Un appareil suivi à l'unité (radio n° 12, DSA, bouteille) parti avec une mobilisation
    (16/12/2026) : avec UNE équipe, ou au pool ; pointé au retour."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobilisation = models.ForeignKey("Mobilisation", on_delete=models.CASCADE, related_name="appareils")
    appareil = models.ForeignKey("AppareilStock", on_delete=models.PROTECT, related_name="mobilisations")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="appareils_mobilises")
    rendu_le = models.DateTimeField(null=True, blank=True)
    #: Au retour : RENDU, MANQUANT ou HS (en panne).
    retour = models.CharField(max_length=10, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]


class VehiculeMobilise(EnvironmentScopedModel):
    """Un véhicule du parc parti avec une équipe d'une mobilisation. Toujours lié à l'équipe :
    seuls ses membres le conduisent et l'arment (règle du 15/12/2026 pour le matériel lié).
    Engagé à la validation, libéré au retour."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobilisation = models.ForeignKey(Mobilisation, on_delete=models.CASCADE, related_name="vehicules")
    vehicule = models.ForeignKey(Vehicule, on_delete=models.PROTECT, related_name="mobilisations")
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, related_name="vehicules_mobilises")
    rendu_le = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]



# ── Contrôle avant départ, anomalies et entretien des véhicules (16/12/2026) ────────────────
#
# Demande de Sylvain après AmbuCheck : checklists par type de véhicule, versionnées et tracées ;
# entretien par date ou kilométrage, avec historique et coûts ; alertes. Le contrôle se fait sur
# le site, sur /terrain et dans l'application Android, à partir du QR code collé dans le véhicule.

class ChecklistVehicule(EnvironmentScopedModel):
    """La liste à vérifier pour un modèle de véhicule, dans UNE version. La modifier en crée une
    nouvelle : un contrôle passé garde la liste telle qu'elle était le jour où il a été fait."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="checklists")
    version = models.PositiveIntegerField(default=1)
    actif = models.BooleanField(default=True, help_text="La version en vigueur ; les autres sont l'historique.")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["modele", "-version"]
        constraints = [models.UniqueConstraint(fields=["modele", "version"], name="uq_checklist_version")]


class TypePointChecklist(models.TextChoices):
    PRESENCE = "PRESENCE", "Présent / absent / défectueux"
    QUANTITE = "QUANTITE", "Quantité à compter"
    ETAT = "ETAT", "Bon état / à reprendre"
    KILOMETRAGE = "KILOMETRAGE", "Relevé du kilométrage"
    SCELLE = "SCELLE", "Scellé : numéro relevé"
    PEREMPTION = "PEREMPTION", "Péremption : première date relevée"


class PointChecklist(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    checklist = models.ForeignKey(ChecklistVehicule, on_delete=models.CASCADE, related_name="points")
    ordre = models.PositiveSmallIntegerField(default=0)
    section = models.CharField(max_length=80, blank=True, default="", help_text="« Cabine », « Cellule », « Sac PS ».")
    libelle = models.CharField(max_length=160)
    type = models.CharField(max_length=12, choices=TypePointChecklist.choices, default=TypePointChecklist.PRESENCE)
    #: La dotation : l'article du stock et la quantité attendue à bord (comparée au stock du véhicule).
    article = models.ForeignKey("ArticleStock", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    quantite_attendue = models.PositiveIntegerField(null=True, blank=True)
    #: Un défaut sur ce point interdit le départ : le véhicule devient indisponible.
    bloquant = models.BooleanField(default=False)

    class Meta:
        ordering = ["ordre"]


class ResultatPoint(models.TextChoices):
    OK = "OK", "Conforme"
    ABSENT = "ABSENT", "Absent"
    DEFECTUEUX = "DEFECTUEUX", "Défectueux"
    INSUFFISANT = "INSUFFISANT", "Quantité insuffisante"


class MomentControle(models.TextChoices):
    COURANT = "COURANT", "Contrôle courant"
    DEPART = "DEPART", "Départ en renfort"
    RETOUR = "RETOUR", "Retour de renfort"


class ControleVehicule(EnvironmentScopedModel):
    """Un contrôle avant départ, signé : qui, quand, sur quelle version de la liste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="controles")
    checklist = models.ForeignKey(ChecklistVehicule, on_delete=models.PROTECT, related_name="controles")
    fait_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    #: La signature : le nom tel que la personne l'a tapé pour valider, et l'heure.
    signe_nom = models.CharField(max_length=120)
    date = models.DateTimeField(default=timezone.now)
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    conforme = models.BooleanField(default=True)
    commentaire = models.TextField(blank=True, default="")
    #: Un sac seul (sa section de la liste, ouverte par le QR du sac) ; vide : tout le véhicule.
    section = models.CharField(max_length=80, blank=True, default="")
    #: Contrôle courant, ou inventaire au départ / au retour d'un renfort (comparés ensuite).
    moment = models.CharField(max_length=8, choices=MomentControle.choices, default=MomentControle.COURANT)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="controles_vehicules")

    class Meta:
        ordering = ["-date"]


class ReponseControle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    controle = models.ForeignKey(ControleVehicule, on_delete=models.CASCADE, related_name="reponses")
    point = models.ForeignKey(PointChecklist, on_delete=models.PROTECT, related_name="+")
    resultat = models.CharField(max_length=12, choices=ResultatPoint.choices, default=ResultatPoint.OK)
    quantite = models.PositiveIntegerField(null=True, blank=True)
    scelle = models.CharField(max_length=40, blank=True, default="")
    #: Point PEREMPTION : la date la plus proche vue (médicaments, pansements, solutés).
    peremption = models.DateField(null=True, blank=True)
    commentaire = models.CharField(max_length=300, blank=True, default="")
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, null=True, blank=True,
                              validators=[validate_image_file])


class ScelleVehicule(EnvironmentScopedModel):
    """Le scellé posé sur un sac ou un coffre (16/12/2026) : son numéro. Au contrôle, un numéro
    différent, ou un scellé rompu, dit que le sac a été ouvert : il faut le vérifier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="scelles")
    #: Le libellé du point de la liste (« Sac PS — scellé ») : stable d'une version à l'autre.
    point = models.CharField(max_length=160)
    numero = models.CharField(max_length=40)
    pose_le = models.DateTimeField(default=timezone.now)
    pose_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rompu_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pose_le"]


class PhotoRangement(EnvironmentScopedModel):
    """La photo de référence d'un compartiment (16/12/2026) : comment le ranger, montrée pendant
    le contrôle à côté des points de sa section."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    modele = models.ForeignKey(ModeleVehicule, on_delete=models.CASCADE, related_name="rangements")
    section = models.CharField(max_length=80)
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, validators=[validate_image_file])
    date = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["modele", "section"], name="uq_rangement_section")]


class GraviteAnomalie(models.TextChoices):
    MINEURE = "MINEURE", "Mineure : le véhicule peut partir"
    BLOQUANTE = "BLOQUANTE", "Bloquante : départ interdit"


class StatutAnomalie(models.TextChoices):
    SIGNALEE = "SIGNALEE", "Signalée"
    EN_REPARATION = "EN_REPARATION", "En réparation"
    RESOLUE = "RESOLUE", "Résolue"


class ZoneVehicule(models.TextChoices):
    """Où est le défaut, pointé sur le schéma du véhicule vu de dessus."""
    AVANT = "AVANT", "Avant"
    ARRIERE = "ARRIERE", "Arrière"
    GAUCHE = "GAUCHE", "Côté gauche"
    DROITE = "DROITE", "Côté droit"
    TOIT = "TOIT", "Toit"
    CABINE = "CABINE", "Cabine"
    CELLULE = "CELLULE", "Cellule, coffres"
    MECANIQUE = "MECANIQUE", "Mécanique"


class AnomalieVehicule(EnvironmentScopedModel):
    """Un défaut constaté (au contrôle ou signalé à part), suivi jusqu'à sa résolution. Bloquante,
    elle rend le véhicule indisponible jusqu'à ce qu'on la dise résolue."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="anomalies")
    controle = models.ForeignKey(ControleVehicule, on_delete=models.SET_NULL, null=True, blank=True, related_name="anomalies")
    libelle = models.CharField(max_length=300)
    zone = models.CharField(max_length=10, choices=ZoneVehicule.choices, blank=True, default="")
    photo = models.ImageField(upload_to=secure_controle_vehicule_photo_path, max_length=255, null=True, blank=True,
                              validators=[validate_image_file])
    gravite = models.CharField(max_length=10, choices=GraviteAnomalie.choices, default=GraviteAnomalie.MINEURE)
    statut = models.CharField(max_length=14, choices=StatutAnomalie.choices, default=StatutAnomalie.SIGNALEE)
    indisponibilite = models.OneToOneField(IndisponibiliteVehicule, on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name="anomalie")
    signalee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_signalement = models.DateTimeField(default=timezone.now)
    garage = models.CharField(max_length=120, blank=True, default="")
    rdv_garage = models.DateTimeField(null=True, blank=True)
    cout = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    resolution = models.CharField(max_length=300, blank=True, default="")
    resolue_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    resolue_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_signalement"]


class PlanEntretien(EnvironmentScopedModel):
    """Un entretien périodique : « Vidange tous les 15 000 km ou 12 mois », le premier atteint."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="plans_entretien")
    libelle = models.CharField(max_length=120)
    tous_les_mois = models.PositiveSmallIntegerField(null=True, blank=True)
    tous_les_km = models.PositiveIntegerField(null=True, blank=True)
    dernier_le = models.DateField(null=True, blank=True)
    dernier_km = models.PositiveIntegerField(null=True, blank=True)
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["libelle"]


class EntretienVehicule(EnvironmentScopedModel):
    """Un entretien fait : date, kilométrage, coût, garage. Fait au titre d'un plan, il en remet
    l'échéance à zéro."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="entretiens")
    plan = models.ForeignKey(PlanEntretien, on_delete=models.SET_NULL, null=True, blank=True, related_name="realisations")
    libelle = models.CharField(max_length=160)
    date = models.DateField()
    kilometrage = models.PositiveIntegerField(null=True, blank=True)
    cout = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    garage = models.CharField(max_length=120, blank=True, default="")
    commentaire = models.TextField(blank=True, default="")
    saisi_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]


class CarteCarburant(EnvironmentScopedModel):
    """Une carte carburant (16/12/2026) : à quel véhicule elle va, et son code, chiffré, montré
    au seul bureau, chaque lecture tracée."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="cartes_carburant")
    vehicule = models.ForeignKey(Vehicule, on_delete=models.SET_NULL, null=True, blank=True, related_name="cartes_carburant")
    fournisseur = models.CharField(max_length=80, blank=True, default="")
    fin_numero = models.CharField(max_length=8, blank=True, default="", help_text="Les derniers chiffres, pour la reconnaître.")
    code = EncryptedTextField(blank=True, default="")
    expire_le = models.DateField(null=True, blank=True)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fournisseur", "fin_numero"]


class CarnetBord(EnvironmentScopedModel):
    """Le carnet de bord du véhicule (16/12/2026) : une sortie (qui, d'où à où en kilomètres,
    pourquoi) ou un plein (litres, montant). Le kilométrage du véhicule en suit les relevés."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="carnet")
    date = models.DateField()
    conducteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    conducteur_nom = models.CharField(max_length=120, blank=True, default="")
    km_depart = models.PositiveIntegerField(null=True, blank=True)
    km_arrivee = models.PositiveIntegerField(null=True, blank=True)
    motif = models.CharField(max_length=160, blank=True, default="")
    litres = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    montant = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    carte = models.ForeignKey(CarteCarburant, on_delete=models.SET_NULL, null=True, blank=True, related_name="pleins")
    commentaire = models.CharField(max_length=300, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]


class ProtocoleHygiene(EnvironmentScopedModel):
    """Un protocole de nettoyage ou de désinfection du véhicule (16/12/2026) : « désinfection de
    la cellule tous les 7 jours », avec ses consignes. Chaque passage est signé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.CASCADE, related_name="protocoles_hygiene")
    libelle = models.CharField(max_length=120)
    tous_les_jours = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Vide : à la demande seulement.")
    consignes = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["libelle"]


class HygieneFaite(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    protocole = models.ForeignKey(ProtocoleHygiene, on_delete=models.CASCADE, related_name="passages")
    fait_le = models.DateTimeField(default=timezone.now)
    fait_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    signe_nom = models.CharField(max_length=120)
    produits = models.CharField(max_length=200, blank=True, default="")
    commentaire = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-fait_le"]


class TypeDotation(models.TextChoices):
    EPI = "EPI", "EPI (casque, gants, gilet…)"
    TENUE = "TENUE", "Tenue"
    BIP = "BIP", "Bip, radio"
    BADGE = "BADGE", "Badge, carte"
    CLE = "CLE", "Clé"
    AUTRE = "AUTRE", "Autre"


class DotationPersonnelle(EnvironmentScopedModel):
    """Ce qu'un membre a reçu et doit rendre (16/12/2026) : EPI, tenue, bip, badge, clé. Les
    échanges et les pertes se lisent dans l'historique (une ligne rendue, une autre remise)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="dotations")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dotations")
    type = models.CharField(max_length=6, choices=TypeDotation.choices, default=TypeDotation.EPI)
    designation = models.CharField(max_length=120)
    taille = models.CharField(max_length=20, blank=True, default="")
    numero = models.CharField(max_length=60, blank=True, default="")
    remis_le = models.DateField()
    rendu_le = models.DateField(null=True, blank=True)
    motif_retour = models.CharField(max_length=10, blank=True, default="", help_text="RENDU, ECHANGE, PERDU, HS.")
    controle_prochain_le = models.DateField(null=True, blank=True, help_text="Contrôle ou fin de vie de l'EPI.")
    commentaire = models.CharField(max_length=300, blank=True, default="")
    remis_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-remis_le"]


class ConsigneParc(EnvironmentScopedModel):
    """Le cahier de consignes de la garde (16/12/2026) : ce que l'équipe montante doit savoir."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="consignes_parc")
    texte = models.CharField(max_length=500)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date = models.DateTimeField(default=timezone.now)
    jusqu_au = models.DateField(null=True, blank=True)
    close = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date"]
