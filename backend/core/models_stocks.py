# Stocks : dépôts, articles, mouvements, commandes, prêts, appareils.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_points import (
    ConservationStock,
    PreparationStock,
    CuissonLieu,
    MaterielCatalogueCategorie,
    MaterielCatalogue,
)


class DepotStock(EnvironmentScopedModel):
    """Un lieu où une institution range son stock permanent : local, garage, armoire, véhicule
    — ou un site de la commune qui sert aussi à autre chose : le gymnase, l'atelier municipal
    (voir core/stocks.py). Distinct d'un point opérationnel, qui n'existe que le temps d'une
    crise ; mais un point peut s'INSTALLER dans ce lieu (`PointOperationnel.lieu_de_stock`) et
    travailler alors directement sur son stock."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="depots_stock")
    nom = models.CharField(max_length=120)
    adresse = EncryptedTextField(blank=True, default="")
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    commentaire = EncryptedTextField(blank=True, default="")
    #: Renseigné quand ce « dépôt » est le stock d'un point d'accueil ou de regroupement pendant
    #: une crise : le point devient un lieu de stock comme un autre, avec ses mouvements — on le
    #: dote depuis un dépôt, on y distribue, on en rapatrie le reste (voir core/stocks.py).
    point = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True, related_name="depots_stock")
    #: Moyens du lieu pour les denrées. Pour le dépôt d'un point d'accueil, ce sont ceux du point
    #: qui font foi (voir `moyens`).
    froid_positif = models.BooleanField(default=False)
    froid_negatif = models.BooleanField(default=False)
    cuisson = models.CharField(max_length=12, choices=CuissonLieu.choices, default=CuissonLieu.AUCUNE)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.UniqueConstraint(fields=["institution", "point"], condition=models.Q(point__isnull=False),
                                    name="uq_depotstock_institution_point"),
        ]

    def __str__(self) -> str:
        return self.nom

    @property
    def moyens(self):
        """Le lieu qui dit ce qu'on peut y garder et y préparer : le point d'accueil, sinon le dépôt."""
        return self.point if self.point_id else self


class ArticleStock(EnvironmentScopedModel):
    """Ce qu'une institution tient en stock. Ne porte AUCUNE quantité : elle se déduit des
    mouvements (voir core/stocks.py)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="articles_stock")
    reference = models.CharField(max_length=60)
    designation = models.CharField(max_length=200)
    categorie = models.CharField(max_length=30, choices=MaterielCatalogueCategorie.choices, blank=True, default="")
    #: Le même objet dans le vocabulaire des centres de crise, pour doter un point depuis le stock.
    catalogue = models.ForeignKey(MaterielCatalogue, on_delete=models.SET_NULL, null=True, blank=True, related_name="articles_stock")
    unite = models.CharField(max_length=20, default="unité")
    seuil_alerte = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True,
                                       help_text="Stock total en deçà duquel l'article est signalé. Vide : pas d'alerte.")
    perissable = models.BooleanField(default=False)
    #: Denrées : comment la garder, et ce qu'il faut pour qu'elle soit consommable.
    conservation = models.CharField(max_length=8, choices=ConservationStock.choices, default=ConservationStock.AMBIANT)
    preparation = models.CharField(max_length=12, choices=PreparationStock.choices, blank=True, default="",
                                   help_text="Vide : ce n'est pas une denrée.")
    prix_unitaire = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True,
                                        help_text="Coût moyen pondéré, recalculé aux entrées valorisées. Indicatif.")
    code_barres = models.CharField(max_length=64, blank=True, default="")
    #: Le niveau où remonter quand le seuil est franchi : la commande préparée vise ce total.
    stock_cible = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True,
                                      help_text="Vide : deux fois le seuil d'alerte.")
    description = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["designation"]
        constraints = [
            models.UniqueConstraint(fields=["institution", "environment", "reference"], name="uq_articlestock_reference"),
        ]

    def __str__(self) -> str:
        return f"{self.reference} — {self.designation}"


class TypeMouvementStock(models.TextChoices):
    ENTREE = "ENTREE", "Entrée"
    SORTIE = "SORTIE", "Sortie"
    TRANSFERT = "TRANSFERT", "Transfert"
    INVENTAIRE = "INVENTAIRE", "Inventaire"


class MouvementStock(EnvironmentScopedModel):
    """Une ligne du journal de stock. Ne se modifie ni ne se supprime : une erreur se rattrape
    par un mouvement contraire ou un inventaire. `quantite` est SIGNÉE (positive : le stock du
    dépôt augmente). Un transfert, ce sont deux lignes de même `transfert`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(ArticleStock, on_delete=models.PROTECT, related_name="mouvements")
    depot = models.ForeignKey(DepotStock, on_delete=models.PROTECT, related_name="mouvements")
    type = models.CharField(max_length=12, choices=TypeMouvementStock.choices)
    quantite = models.DecimalField(max_digits=12, decimal_places=3)
    lot = models.CharField(max_length=60, blank=True, default="")
    date_peremption = models.DateField(null=True, blank=True)
    prix_unitaire = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    motif = EncryptedTextField(max_length=300, blank=True, default="")
    #: Fournisseur, donateur ou personne à qui c'est remis : un nom, donc chiffré.
    tiers = EncryptedTextField(blank=True, default="")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    mission = models.ForeignKey("Mission", on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    transfert = models.UUIDField(null=True, blank=True, db_index=True)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="mouvements_stock")
    date_mouvement = models.DateTimeField(default=timezone.now)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_mouvement", "-date_creation"]
        indexes = [models.Index(fields=["article", "depot"])]


# ── Stocks, second volet (17/11/2026) : denrées, tiers, commandes, factures, prêts ───────────

class TypeTiersStock(models.TextChoices):
    PARTICULIER = "PARTICULIER", "Particulier"
    PROFESSIONNEL = "PROFESSIONNEL", "Professionnel, entreprise"
    ASSOCIATION = "ASSOCIATION", "Association"
    COLLECTIVITE = "COLLECTIVITE", "Collectivité, service public"


class TiersStock(EnvironmentScopedModel):
    """Quelqu'un avec qui l'institution échange du matériel : fournisseur, donateur, emprunteur,
    prêteur. Tout ce qui l'identifie est chiffré ; la recherche se fait donc après déchiffrement."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="tiers_stock")
    type = models.CharField(max_length=14, choices=TypeTiersStock.choices, default=TypeTiersStock.PROFESSIONNEL)
    nom = EncryptedTextField()
    contact = EncryptedTextField(blank=True, default="")
    email = EncryptedTextField(blank=True, default="")
    telephone = EncryptedTextField(blank=True, default="")
    adresse = EncryptedTextField(blank=True, default="")
    siret = EncryptedTextField(blank=True, default="")
    notes = EncryptedTextField(blank=True, default="")
    est_fournisseur = models.BooleanField(default=False)
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.nom


class StatutCommandeStock(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    COMMANDEE = "COMMANDEE", "Commandée"
    RECUE_EN_PARTIE = "RECUE_EN_PARTIE", "Reçue en partie"
    RECUE = "RECUE", "Reçue"
    ANNULEE = "ANNULEE", "Annulée"


class CommandeStock(EnvironmentScopedModel):
    """Une commande passée à un fournisseur. Sa réception crée les entrées en stock."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="commandes_stock")
    numero = models.CharField(max_length=30)
    tiers = models.ForeignKey(TiersStock, on_delete=models.PROTECT, related_name="commandes")
    statut = models.CharField(max_length=16, choices=StatutCommandeStock.choices, default=StatutCommandeStock.BROUILLON)
    depot = models.ForeignKey(DepotStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="commandes",
                              help_text="Où la commande sera rangée à réception.")
    date_commande = models.DateField(null=True, blank=True)
    livraison_prevue = models.DateField(null=True, blank=True)
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]
        constraints = [models.UniqueConstraint(fields=["institution", "environment", "numero"], name="uq_commandestock_numero")]


class LigneCommandeStock(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commande = models.ForeignKey(CommandeStock, on_delete=models.CASCADE, related_name="lignes")
    article = models.ForeignKey(ArticleStock, on_delete=models.PROTECT, related_name="lignes_commande")
    quantite = models.DecimalField(max_digits=12, decimal_places=3)
    prix_unitaire = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    quantite_recue = models.DecimalField(max_digits=12, decimal_places=3, default=0)


class FactureStock(EnvironmentScopedModel):
    """Une facture de fournisseur, gardée avec la commande qu'elle règle. Ce n'est PAS une
    comptabilité : un numéro, des montants, une échéance, une date de paiement et la pièce
    (chiffrée) — de quoi retrouver ce qu'on a payé pour quel matériel."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="factures_stock")
    tiers = models.ForeignKey(TiersStock, on_delete=models.PROTECT, related_name="factures")
    commande = models.ForeignKey(CommandeStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="factures")
    numero = models.CharField(max_length=60)
    date_facture = models.DateField()
    montant_ht = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    montant_ttc = models.DecimalField(max_digits=12, decimal_places=2)
    echeance = models.DateField(null=True, blank=True)
    payee_le = models.DateField(null=True, blank=True)
    fichier = models.FileField(storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255, null=True, blank=True)
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_facture", "-date_creation"]


class SensPret(models.TextChoices):
    CONSENTI = "CONSENTI", "Prêté par l'institution"
    RECU = "RECU", "Prêté à l'institution"


class EtatMaterielPrete(models.TextChoices):
    NEUF = "NEUF", "Neuf"
    BON = "BON", "Bon état"
    USAGE = "USAGE", "Usagé, fonctionne"
    DEGRADE = "DEGRADE", "Dégradé"
    HORS_SERVICE = "HORS_SERVICE", "Hors service"


class StatutPret(models.TextChoices):
    EN_COURS = "EN_COURS", "En cours"
    RENDU = "RENDU", "Rendu"
    LITIGE = "LITIGE", "Rendu avec réserve"


class PretMateriel(EnvironmentScopedModel):
    """Un prêt de matériel, dans un sens ou dans l'autre : l'institution prête à un particulier
    ou à un professionnel (CONSENTI), ou ceux-ci lui prêtent (RECU). Chaque prêt porte une fiche
    d'état au départ et une au retour, avec photos (`Document.pret`), pour qu'il n'y ait pas à
    discuter de ce qui était abîmé avant.

    Quand le prêt porte sur un article du stock, il fait bouger le stock : un prêt consenti le
    sort du dépôt puis l'y ramène ; un matériel reçu en prêt y entre puis en ressort."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="prets_materiel")
    sens = models.CharField(max_length=10, choices=SensPret.choices)
    tiers = models.ForeignKey(TiersStock, on_delete=models.PROTECT, related_name="prets")
    article = models.ForeignKey(ArticleStock, on_delete=models.PROTECT, null=True, blank=True, related_name="prets")
    depot = models.ForeignKey(DepotStock, on_delete=models.PROTECT, null=True, blank=True, related_name="prets")
    designation = models.CharField(max_length=200)
    identification = EncryptedTextField(blank=True, default="")      # numéro de série, immatriculation
    quantite = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    quantite_rendue = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    date_debut = models.DateField()
    retour_prevu = models.DateField(null=True, blank=True)
    date_retour = models.DateField(null=True, blank=True)
    etat_depart = models.CharField(max_length=14, choices=EtatMaterielPrete.choices, default=EtatMaterielPrete.BON)
    constat_depart = EncryptedTextField(blank=True, default="")
    etat_retour = models.CharField(max_length=14, choices=EtatMaterielPrete.choices, blank=True, default="")
    constat_retour = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=10, choices=StatutPret.choices, default=StatutPret.EN_COURS)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="prets_materiel")
    conditions = EncryptedTextField(blank=True, default="")
    #: Le prêt d'un véhicule du parc à une autre structure (16/12/2026) : il est indisponible le temps du prêt.
    vehicule = models.ForeignKey("Vehicule", on_delete=models.SET_NULL, null=True, blank=True, related_name="prets")
    km_depart = models.PositiveIntegerField(null=True, blank=True)
    km_retour = models.PositiveIntegerField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rendu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_debut", "-date_creation"]


class AlerteStockEnvoyee(EnvironmentScopedModel):
    """Le dernier relevé d'alertes de stock envoyé à une institution (core/alertes_stock.py) : son
    empreinte sert à ne pas réécrire tous les matins la même liste à des gens qui l'ont déjà lue."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="alertes_stock_envoyees")
    empreinte = models.CharField(max_length=64)
    nombre = models.PositiveIntegerField(default=0)
    date_envoi = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institution", "environment"], name="uq_alertestock_institution")]


# ── Stocks, troisième volet (17/11/2026) : demandes de transfert, réservations, lots types, appareils ──

class StatutDemandeTransfert(models.TextChoices):
    DEMANDEE = "DEMANDEE", "Demandée"
    ACCEPTEE = "ACCEPTEE", "Acceptée, transférée"
    REFUSEE = "REFUSEE", "Refusée"
    ANNULEE = "ANNULEE", "Annulée"


class DemandeTransfertStock(EnvironmentScopedModel):
    """« Pouvez-vous nous envoyer 20 couvertures ? » : un transfert entre deux points se DEMANDE
    d'abord (décision de Sylvain du 17/11/2026 : « l'autre institution peut réaliser en avoir
    besoin au dernier moment »). C'est l'acceptation, par ceux qui tiennent le point de départ,
    qui réalise le transfert — pour tout ou partie de la quantité."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey("PointOperationnel", on_delete=models.CASCADE, related_name="transferts_demandes_sortants")
    destination = models.ForeignKey("PointOperationnel", on_delete=models.CASCADE, related_name="transferts_demandes_entrants")
    item = models.ForeignKey(MaterielCatalogue, on_delete=models.PROTECT, related_name="+")
    quantite = models.PositiveIntegerField()
    quantite_accordee = models.PositiveIntegerField(null=True, blank=True)
    message = EncryptedTextField(max_length=300, blank=True, default="")
    statut = models.CharField(max_length=9, choices=StatutDemandeTransfert.choices, default=StatutDemandeTransfert.DEMANDEE)
    reponse = EncryptedTextField(max_length=300, blank=True, default="")
    demande_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_decision = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]


class StatutReservationStock(models.TextChoices):
    ACTIVE = "ACTIVE", "Réservé"
    SERVIE = "SERVIE", "Remis"
    ANNULEE = "ANNULEE", "Annulée"


class ReservationStock(EnvironmentScopedModel):
    """Du stock mis de côté pour quelqu'un : il reste dans le dépôt, mais plus personne d'autre ne
    peut le sortir. Servir la réservation le fait sortir ; l'annuler le rend."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(ArticleStock, on_delete=models.CASCADE, related_name="reservations")
    depot = models.ForeignKey(DepotStock, on_delete=models.CASCADE, related_name="reservations")
    quantite = models.DecimalField(max_digits=12, decimal_places=3)
    #: Pour qui ou pour quoi : une demande d'habitant, une équipe, ou un texte libre.
    demande = models.ForeignKey("Request", on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations_stock")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations_stock")
    pour = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=8, choices=StatutReservationStock.choices, default=StatutReservationStock.ACTIVE)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]


class LotTypeStock(EnvironmentScopedModel):
    """Une dotation type : le sac d'intervention, la caisse du véhicule, le kit d'accueil. On la
    vérifie, on la sort et on la rentre d'un geste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="lots_types_stock")
    nom = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]


class LigneLotTypeStock(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(LotTypeStock, on_delete=models.CASCADE, related_name="lignes")
    article = models.ForeignKey(ArticleStock, on_delete=models.CASCADE, related_name="lignes_lot_type")
    quantite = models.DecimalField(max_digits=12, decimal_places=3)


class EtatAppareilStock(models.TextChoices):
    EN_SERVICE = "EN_SERVICE", "En service"
    EN_PANNE = "EN_PANNE", "En panne"
    REFORME = "REFORME", "Réformé"


class GazMedical(models.TextChoices):
    OXYGENE = "O2", "Oxygène"
    AIR = "AIR", "Air médical"
    MEOPA = "MEOPA", "MEOPA"


class AppareilStock(EnvironmentScopedModel):
    """Un appareil suivi à l'unité : le groupe électrogène n° 2, tel défibrillateur, tel
    extincteur. Le stock compte des quantités ; ici on suit UN objet, son état et son contrôle
    périodique. Le contrôle signale une échéance, il n'interdit rien : en pleine crise on sort
    un groupe dont la révision a huit jours de retard, et on le sait."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="appareils_stock")
    article = models.ForeignKey(ArticleStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="appareils")
    depot = models.ForeignKey(DepotStock, on_delete=models.SET_NULL, null=True, blank=True, related_name="appareils")
    designation = models.CharField(max_length=200)
    numero = models.CharField(max_length=100, blank=True, default="", help_text="Numéro de série, d'inventaire ou immatriculation.")
    etat = models.CharField(max_length=10, choices=EtatAppareilStock.choices, default=EtatAppareilStock.EN_SERVICE)
    date_acquisition = models.DateField(null=True, blank=True)
    #: Le contrôle périodique, s'il y en a un : « Vérification annuelle », tous les 12 mois.
    controle_libelle = models.CharField(max_length=120, blank=True, default="")
    controle_periodicite_mois = models.PositiveSmallIntegerField(null=True, blank=True)
    controle_dernier_le = models.DateField(null=True, blank=True)
    #: Bouteille de gaz médical (16/12/2026) : oxygène, air, MEOPA. La pression relevée dit
    #: quand l'échanger ; sous `pression_min`, elle est signalée.
    gaz = models.CharField(max_length=6, choices=GazMedical.choices, blank=True, default="")
    contenance_l = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True, help_text="Volume en eau (litres).")
    pression_bar = models.PositiveSmallIntegerField(null=True, blank=True)
    pression_le = models.DateTimeField(null=True, blank=True)
    pression_min = models.PositiveSmallIntegerField(default=50, help_text="En dessous, à échanger (bar).")
    commentaire = EncryptedTextField(blank=True, default="")
    # ── Radio (17/12/2026) : un appareil dont `radio_genre` est renseigné est une radio du parc.
    #: Les accessoires (batterie, chargeur, antenne…) sont au parc aussi (17/12/2026, d'après
    #: l'outil « Parc Transmissions » d'un bénévole) : ils sortent et rentrent avec les radios.
    radio_genre = models.CharField(max_length=10, blank=True, default="",
                                   choices=[("PORTABLE", "Portable"), ("MOBILE", "Mobile (véhicule)"), ("FIXE", "Fixe"),
                                            ("RELAIS", "Relais"), ("BATTERIE", "Batterie"), ("CHARGEUR", "Chargeur"),
                                            ("ANTENNE", "Antenne"), ("ACCESSOIRE", "Accessoire")])
    #: Le lot ou kit où il est rangé : « Valise DPS 1 », « Kit relais ».
    lot = models.CharField(max_length=80, blank=True, default="")
    #: Ce qu'elle sait faire : MESHTASTIC, MESHCORE, PMR446, CB, AMATEUR, PRO, DMR.
    radio_familles = models.JSONField(default=list, blank=True)
    marque = models.CharField(max_length=80, blank=True, default="")
    modele = models.CharField(max_length=80, blank=True, default="")
    #: Nom affiché ou indicatif (« PC Bourg », « F4XYZ »).
    indicatif = models.CharField(max_length=40, blank=True, default="")
    dmr_id = models.PositiveIntegerField(null=True, blank=True)
    #: Où elle est quand elle ne part pas en mobilisation : une équipe, un véhicule, une personne.
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="radios")
    vehicule = models.ForeignKey("Vehicule", on_delete=models.SET_NULL, null=True, blank=True, related_name="radios")
    detenteur = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="radios_detenues")
    plan_canaux = models.ForeignKey("PlanCanaux", on_delete=models.SET_NULL, null=True, blank=True, related_name="radios")
    #: La version du plan chargée dans la radio, et quand : comparée à celle du plan.
    plan_programme_version = models.PositiveIntegerField(null=True, blank=True)
    plan_programme_le = models.DateTimeField(null=True, blank=True)
    plan_programme_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["designation", "numero"]

    @property
    def controle_prochain_le(self):
        """Quand le prochain contrôle est dû ; None s'il n'y en a pas. Jamais contrôlé : dû tout de suite."""
        if not self.controle_periodicite_mois:
            return None
        depuis = self.controle_dernier_le or self.date_acquisition
        if depuis is None:
            return timezone.localdate()
        mois = depuis.month - 1 + self.controle_periodicite_mois
        annee, mois = depuis.year + mois // 12, mois % 12 + 1
        import calendar
        return depuis.replace(year=annee, month=mois, day=min(depuis.day, calendar.monthrange(annee, mois)[1]))


class ControleAppareilStock(models.Model):
    """Un contrôle fait sur un appareil : la date, ce qu'il a donné, par qui."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appareil = models.ForeignKey(AppareilStock, on_delete=models.CASCADE, related_name="controles")
    date = models.DateField()
    conforme = models.BooleanField(default=True)
    commentaire = EncryptedTextField(blank=True, default="")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]


# ── Sorties et retours du matériel radio (17/12/2026) ──────────────────────────────────────
#
# Hors mobilisation : pour une manifestation (un DPS) ou une mission, le matériel sort vers une
# équipe, un poste ou une personne, sur un bon signé à l'écran par qui remet et qui reçoit ; il
# rentre sur un bon de retour signé par qui rend et qui contrôle. Une manifestation ne se
# termine pas tant que du matériel est dehors.

class SortieMateriel(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="sorties_materiel")
    #: « S-2026-0001 ».
    reference = models.CharField(max_length=20)
    manifestation = models.ForeignKey("Manifestation", on_delete=models.SET_NULL, null=True, blank=True, related_name="sorties_materiel")
    evenement = models.CharField(max_length=200, blank=True, default="", help_text="Mission ou DPS hors manifestation.")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="sorties_materiel")
    poste = models.ForeignKey("PosteManifestation", on_delete=models.SET_NULL, null=True, blank=True, related_name="sorties_materiel")
    destinataire = EncryptedTextField(blank=True, default="", help_text="Une personne, ou « Autre ».")
    retour_prevu = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    cree_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]


class RetourMateriel(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="retours_materiel")
    #: « R-2026-0001 ».
    reference = models.CharField(max_length=20)
    #: RAS ou PROBLEME.
    bilan = models.CharField(max_length=10, default="RAS")
    notes = models.TextField(blank=True, default="")
    cree_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]


class LigneSortieMateriel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sortie = models.ForeignKey(SortieMateriel, on_delete=models.CASCADE, related_name="lignes")
    appareil = models.ForeignKey("AppareilStock", on_delete=models.PROTECT, related_name="sorties")
    retour = models.ForeignKey(RetourMateriel, on_delete=models.SET_NULL, null=True, blank=True, related_name="lignes")
    rendu_le = models.DateTimeField(null=True, blank=True)
    #: Au retour : RENDU, HS (en panne) ou MANQUANT.
    etat_retour = models.CharField(max_length=10, blank=True, default="")

    class Meta:
        ordering = ["sortie", "appareil__designation"]


class SignatureBon(models.Model):
    """Une signature à l'écran sur un bon : REMET et RECOIT pour une sortie, REND et CONTROLE
    pour un retour. L'image est chiffrée en base."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sortie = models.ForeignKey(SortieMateriel, on_delete=models.CASCADE, null=True, blank=True, related_name="signatures")
    retour = models.ForeignKey(RetourMateriel, on_delete=models.CASCADE, null=True, blank=True, related_name="signatures")
    role = models.CharField(max_length=10)
    nom = EncryptedTextField(blank=True, default="")
    image = EncryptedTextField()
    utilisateur = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    signe_le = models.DateTimeField(auto_now_add=True)
