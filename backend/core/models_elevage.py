# Animaux d'élevage : lots, accueils, ordres d'évacuation, transferts, livraisons.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField
from .models_base import secure_animaux_photo_path, EnvironmentScopedModel
from .models_comptes import User


# ─────────────────────────── Animaux d'élevage (12/12/2026) ───────────────────────────
# Le circuit complet d'un troupeau : déclaré dans son champ, ravitaillé, évacué, accueilli,
# rendu. Règles dans core/elevage.py ; la documentation dans DOCUMENTATION.md § 5.15.

class EspeceElevage(models.TextChoices):
    EQUIDES = "EQUIDES", "Équidés (chevaux, poneys, ânes)"
    BOVINS = "BOVINS", "Bovins"
    OVINS = "OVINS", "Ovins"
    CAPRINS = "CAPRINS", "Caprins"
    PORCINS = "PORCINS", "Porcins"
    VOLAILLES = "VOLAILLES", "Volailles"
    LAPINS = "LAPINS", "Lapins"
    CAMELIDES = "CAMELIDES", "Camélidés (lamas, alpagas)"
    APICULTURE = "APICULTURE", "Ruches"
    COMPAGNIE = "COMPAGNIE", "Chien, chat, petit animal"
    AUTRES = "AUTRES", "Autres animaux"


#: L'espèce rejoint le classement existant (« quoi + pour qui ») : le routage vers les équipes
#: spécialisées (équidés, bétail…) marche sans rien changer.
CATEGORIE_PAR_ESPECE = {
    "EQUIDES": "EQUIDES", "BOVINS": "BETAIL", "OVINS": "BETAIL", "CAPRINS": "BETAIL",
    "PORCINS": "BETAIL", "VOLAILLES": "VOLAILLES", "LAPINS": "VOLAILLES",
    "CAMELIDES": "AUTRES", "APICULTURE": "AUTRES", "AUTRES": "AUTRES",
    "COMPAGNIE": "COMPAGNIE",
}


class AutonomieEvacuation(models.TextChoices):
    AUTONOME = "AUTONOME", "Autonome : j'évacue avec mes moyens"
    AIDE_PARTIELLE = "AIDE_PARTIELLE", "Besoin d'une aide (bras ou transport)"
    AIDE_TOTALE = "AIDE_TOTALE", "Besoin d'une prise en charge complète"
    NON_EVACUABLE = "NON_EVACUABLE", "Non évacuable : mise à l'abri sur place"
    INCONNUE = "INCONNUE", "Non renseignée"


class EtatLotAnimaux(models.TextChoices):
    EN_PLACE = "EN_PLACE", "En place"
    A_EVACUER = "A_EVACUER", "À évacuer"
    EN_COURS = "EN_COURS", "Évacuation en cours"
    EVACUE = "EVACUE", "Évacué"
    MIS_A_L_ABRI = "MIS_A_L_ABRI", "Mis à l'abri sur place"
    RETOURNE = "RETOURNE", "Revenu"


class DeclarantLot(models.TextChoices):
    DETENTEUR = "DETENTEUR", "Le détenteur"
    MAIRIE = "MAIRIE", "La collectivité"
    TERRAIN = "TERRAIN", "Un intervenant sur le terrain"
    IMPORT = "IMPORT", "Import (installations classées), à confirmer"


class EtatElectricite(models.TextChoices):
    RESEAU = "RESEAU", "Sur le réseau"
    GROUPE = "GROUPE", "Sur groupe électrogène"
    COUPEE = "COUPEE", "Coupée, sans groupe"
    INCONNU = "INCONNU", "Non renseigné"


class LotAnimaux(EnvironmentScopedModel):
    """Un troupeau, à un endroit, chez un détenteur. Registre PERMANENT de la commune (décision du
    12/12/2026), relancé chaque année. Coordonnées et identifiants chiffrés ; jamais de SQL sur
    ces colonnes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    espece = models.CharField(max_length=12, choices=EspeceElevage.choices, db_index=True)
    nombre_tetes = models.PositiveIntegerField()
    nom = EncryptedTextField(blank=True, default="", help_text="« Juments du pré du moulin »")
    precisions = EncryptedTextField(blank=True, default="", help_text="Races, gestantes, jeunes, animaux difficiles.")

    location = gis_models.PointField(srid=4326)
    parcelle = gis_models.PolygonField(srid=4326, null=True, blank=True)
    lieu_dit = EncryptedTextField(blank=True, default="")
    commune_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    zone = models.ForeignKey("Zone", on_delete=models.SET_NULL, null=True, blank=True, related_name="lots_animaux")

    detenteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="lots_animaux")
    detenteur_nom = EncryptedTextField(blank=True, default="")
    detenteur_telephone = EncryptedTextField(blank=True, default="")
    detenteur_email = EncryptedTextField(blank=True, default="")
    second_contact = EncryptedTextField(blank=True, default="", help_text="Voisin, salarié : nom et téléphone.")
    identifiants = EncryptedTextField(blank=True, default="", help_text="N° EDE, SIRE, boucles.")

    # Animal resté au domicile (31/12/2026) : la personne est partie, son chien ou son chat est
    # chez elle. Pas d'ordre d'évacuation à lui envoyer : quelqu'un doit y aller. Fiche du moment,
    # retirée à la clôture, et ses consignes d'accès effacées (core/consignes_acces.py).
    au_domicile = models.BooleanField(default=False, db_index=True)
    adresse = EncryptedTextField(blank=True, default="")
    consignes_acces = EncryptedTextField(blank=True, default="", help_text="Clé, digicode, alarme, étage.")
    seul_depuis = models.DateTimeField(null=True, blank=True)

    autonomie = models.CharField(max_length=15, choices=AutonomieEvacuation.choices, default=AutonomieEvacuation.INCONNUE)
    moyens_propres = EncryptedTextField(blank=True, default="", help_text="Van, bétaillère, nombre de places.")
    destination_prevue = EncryptedTextField(blank=True, default="")

    eau_litres_jour = models.PositiveIntegerField(null=True, blank=True)
    nourriture_kg_jour = models.PositiveIntegerField(null=True, blank=True)

    etat = models.CharField(max_length=15, choices=EtatLotAnimaux.choices, default=EtatLotAnimaux.EN_PLACE, db_index=True)
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="lots_animaux",
                              help_text="Crise en cours qui porte l'état du lot ; vide hors crise.")
    tetes_mortes = models.PositiveIntegerField(default=0)
    tetes_perdues = models.PositiveIntegerField(default=0)
    mise_a_l_abri = EncryptedTextField(blank=True, default="", help_text="Électricité, ventilation, eau, traite.")

    # Maintien sur place (12/12/2026, retour de Châteauneuf-du-Faou après la tempête) : un
    # élevage hors sol qu'on ne déplace pas tient par l'électricité (ventilation, abreuvement,
    # traite) et l'eau. Groupe électrogène, donc gazole ; eau potable, donc citernes — des
    # norias de camions. Les stocks se relèvent, l'autonomie se calcule (elevage.autonomie).
    electricite = models.CharField(max_length=10, choices=EtatElectricite.choices, default=EtatElectricite.INCONNU)
    groupe_puissance_kva = models.PositiveIntegerField(null=True, blank=True, help_text="Puissance nécessaire.")
    groupe_conso_l_h = models.FloatField(null=True, blank=True, help_text="Consommation du groupe, litres par heure.")
    carburant_stock_l = models.FloatField(null=True, blank=True)
    carburant_capacite_l = models.FloatField(null=True, blank=True, help_text="Réservoir et cuve du groupe.")
    carburant_releve_le = models.DateTimeField(null=True, blank=True)
    eau_stock_l = models.FloatField(null=True, blank=True)
    eau_capacite_l = models.FloatField(null=True, blank=True, help_text="Cuves de l'élevage.")
    eau_releve_le = models.DateTimeField(null=True, blank=True)
    eau_potable_requise = models.BooleanField(default=False, help_text="Abreuvement à l'eau potable (porcs, volailles).")

    declare_par = models.CharField(max_length=10, choices=DeclarantLot.choices, default=DeclarantLot.DETENTEUR)
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="lots_animaux")
    site_sensible = models.ForeignKey("SiteSensible", on_delete=models.SET_NULL, null=True, blank=True, related_name="lots_animaux")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)
    date_verification = models.DateField(null=True, blank=True, help_text="Dernière confirmation des effectifs.")
    relance_le = models.DateField(null=True, blank=True, help_text="Dernière relance annuelle du détenteur.")
    actif = models.BooleanField(default=True)
    desactive_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["commune_code", "espece", "-date_creation"]

    @property
    def categorie_animaux(self):
        return CATEGORIE_PAR_ESPECE.get(self.espece, "AUTRES")


class TypeAccueilAnimaux(models.TextChoices):
    PRE = "PRE", "Pré ou champ clôturé"
    BOX = "BOX", "Box ou écuries"
    STABULATION = "STABULATION", "Stabulation ou bâtiment"
    MIXTE = "MIXTE", "Plusieurs (pré et bâtiments)"


class AccueilAnimaux(EnvironmentScopedModel):
    """Un lieu qui accueille des animaux évacués : offert par un particulier (offre ABRI +
    ANIMAUX), ou préparé par la collectivité (point opérationnel ACCUEIL_ANIMAUX). Capacités
    PAR ESPÈCE : six box ne prennent pas trente brebis."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nom = EncryptedTextField()
    type_accueil = models.CharField(max_length=12, choices=TypeAccueilAnimaux.choices, default=TypeAccueilAnimaux.PRE)
    location = gis_models.PointField(srid=4326)
    adresse = EncryptedTextField(blank=True, default="")
    commune_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    capacites = models.JSONField(default=dict, blank=True, help_text="{espèce: têtes}")
    surface_ha = models.FloatField(null=True, blank=True)
    eau_sur_place = models.BooleanField(default=False)
    cloture = models.BooleanField(default=False)
    abri = models.BooleanField(default=False)
    contact_nom = EncryptedTextField(blank=True, default="")
    contact_telephone = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    offre = models.OneToOneField("Offer", on_delete=models.SET_NULL, null=True, blank=True, related_name="accueil_animaux")
    point = models.OneToOneField("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True, related_name="accueil_animaux")
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="accueils_animaux")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="accueils_animaux",
                              help_text="Vide : lieu préparé hors crise, disponible pour toute crise.")
    # Fraîcheur (12/12/2026, décision de Sylvain) : un accueil recensé AVANT la crise, ou dont
    # le propriétaire reste inscrit pour les crises suivantes, doit dire tous les 15 jours,
    # pendant la saison des feux, ses places libres — ou au moins qu'il est toujours disponible
    # (elevage.accueils_a_relancer).
    reste_inscrit = models.BooleanField(default=False, help_text="Reste inscrit pour les crises suivantes.")
    disponible = models.BooleanField(default=True)
    confirme_le = models.DateTimeField(null=True, blank=True, help_text="Dernière mise à jour des places ou de la disponibilité.")
    relance_le = models.DateTimeField(null=True, blank=True)
    valide_le = models.DateTimeField(null=True, blank=True)
    valide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    actif = models.BooleanField(default=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]


class NiveauOrdreAnimaux(models.TextChoices):
    PREPARER = "PREPARER", "Se préparer à évacuer"
    EVACUER = "EVACUER", "Évacuer"
    RETOUR = "RETOUR", "Retour autorisé"


class OrdreEvacuationAnimaux(EnvironmentScopedModel):
    """Un ordre adressé aux détenteurs d'une zone (ou de lots désignés) sur une crise. Chaque
    lot visé reçoit sa ligne (LotOrdreAnimaux) : prévenu quand, réponse quoi."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="ordres_animaux")
    niveau = models.CharField(max_length=10, choices=NiveauOrdreAnimaux.choices)
    zone = models.ForeignKey("Zone", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    perimetre = gis_models.PolygonField(srid=4326, null=True, blank=True)
    message = EncryptedTextField(blank=True, default="")
    institution = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    emis_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_emission = models.DateTimeField(auto_now_add=True)
    lots = models.ManyToManyField(LotAnimaux, through="LotOrdreAnimaux", related_name="ordres")

    class Meta:
        ordering = ["-date_emission"]


class ReponseOrdreAnimaux(models.TextChoices):
    AUTONOME = "AUTONOME", "J'évacue moi-même"
    BESOIN_AIDE = "BESOIN_AIDE", "J'ai besoin d'aide"
    NON_EVACUABLE = "NON_EVACUABLE", "Je ne peux pas évacuer : mise à l'abri sur place"
    DEJA_PARTI = "DEJA_PARTI", "Déjà à l'abri ailleurs"
    RECU = "RECU", "Bien reçu"


class LotOrdreAnimaux(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ordre = models.ForeignKey(OrdreEvacuationAnimaux, on_delete=models.CASCADE, related_name="lignes")
    lot = models.ForeignKey(LotAnimaux, on_delete=models.CASCADE, related_name="lignes_ordres")
    prevenu_le = models.DateTimeField(null=True, blank=True)
    canaux = models.JSONField(default=list, blank=True)
    reponse = models.CharField(max_length=15, choices=ReponseOrdreAnimaux.choices, null=True, blank=True)
    reponse_le = models.DateTimeField(null=True, blank=True)
    destination = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    demande = models.ForeignKey("Request", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ordre", "lot"], name="uq_lot_ordre_animaux")]


class SensTransfert(models.TextChoices):
    ALLER = "ALLER", "Évacuation"
    RETOUR = "RETOUR", "Retour"


class StatutTransfert(models.TextChoices):
    PREVU = "PREVU", "Prévu"
    CHARGE = "CHARGE", "Chargé"
    EN_ROUTE = "EN_ROUTE", "En route"
    ARRIVE = "ARRIVE", "Arrivé"
    ANNULE = "ANNULE", "Annulé"


class TransfertAnimaux(EnvironmentScopedModel):
    """Un voyage d'une partie d'un lot : qui transporte combien de têtes, d'où, vers où. Un lot
    se fractionne en autant de voyages qu'il faut ; ce qui est sur place, en route, accueilli
    ou revenu se compte à partir d'ici (core/elevage.effectifs)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(LotAnimaux, on_delete=models.CASCADE, related_name="transferts")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="transferts_animaux")
    sens = models.CharField(max_length=6, choices=SensTransfert.choices, default=SensTransfert.ALLER)
    tetes_prevues = models.PositiveIntegerField()
    tetes_chargees = models.PositiveIntegerField(null=True, blank=True)
    tetes_arrivees = models.PositiveIntegerField(null=True, blank=True)
    identifiants = EncryptedTextField(blank=True, default="", help_text="Quels animaux : noms, SIRE, boucles.")
    accueil = models.ForeignKey(AccueilAnimaux, on_delete=models.SET_NULL, null=True, blank=True, related_name="transferts",
                                help_text="Destination à l'aller, provenance au retour.")
    destination_libre = EncryptedTextField(blank=True, default="", help_text="Quand le détenteur a sa propre solution.")
    offre_transport = models.ForeignKey("Offer", on_delete=models.SET_NULL, null=True, blank=True, related_name="transferts_animaux")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="transferts_animaux")
    par_detenteur = models.BooleanField(default=False)
    conducteur = EncryptedTextField(blank=True, default="")
    vehicule = EncryptedTextField(blank=True, default="")
    statut = models.CharField(max_length=10, choices=StatutTransfert.choices, default=StatutTransfert.PREVU, db_index=True)
    charge_le = models.DateTimeField(null=True, blank=True)
    remis_par = EncryptedTextField(blank=True, default="", help_text="Qui a confié les animaux au chargement.")
    arrive_le = models.DateTimeField(null=True, blank=True)
    recu_par = EncryptedTextField(blank=True, default="", help_text="Qui les a reçus à l'arrivée.")
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]

    @property
    def ecart(self):
        if self.tetes_chargees is None or self.tetes_arrivees is None:
            return 0
        return self.tetes_chargees - self.tetes_arrivees


class TypeSignalementAnimaux(models.TextChoices):
    DIVAGANT = "DIVAGANT", "Animaux en liberté / échappés"
    MORT = "MORT", "Animaux morts (enlèvement)"
    BLESSE = "BLESSE", "Animaux blessés (soins)"
    TROUPEAU = "TROUPEAU", "Troupeau repéré dans un champ"


class StatutSignalementAnimaux(models.TextChoices):
    OUVERT = "OUVERT", "À traiter"
    RAPPROCHE = "RAPPROCHE", "Rapproché d'un lot connu"
    PRIS_EN_CHARGE = "PRIS_EN_CHARGE", "Pris en charge"
    CLOS = "CLOS", "Clos"


class SignalementAnimaux(EnvironmentScopedModel):
    """Ce qu'on voit sur le terrain sans savoir à qui c'est : des animaux échappés, morts,
    blessés, un troupeau inconnu. Rapproché si possible d'un lot du registre."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    type_signalement = models.CharField(max_length=10, choices=TypeSignalementAnimaux.choices)
    espece = models.CharField(max_length=12, choices=EspeceElevage.choices)
    nombre = models.PositiveIntegerField(default=1)
    location = gis_models.PointField(srid=4326)
    commune_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    commentaire = EncryptedTextField(blank=True, default="")
    photo = models.ImageField(upload_to=secure_animaux_photo_path, max_length=255, null=True, blank=True,
                              validators=[validate_image_file])
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="signalements_animaux")
    lot = models.ForeignKey(LotAnimaux, on_delete=models.SET_NULL, null=True, blank=True, related_name="signalements")
    statut = models.CharField(max_length=15, choices=StatutSignalementAnimaux.choices, default=StatutSignalementAnimaux.OUVERT)
    demande = models.ForeignKey("Request", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    signale_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # Le code unique de l'envoi (12/12/2026) : le même par radio (« ⚑ANI …IDENT ») et par les
    # données ; le second arrivé rend le premier, sans doublon.
    identifiant_client = models.CharField(max_length=16, blank=True, default="", db_index=True)
    date_signalement = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_signalement"]


class NatureLivraison(models.TextChoices):
    EAU = "EAU", "Eau"
    GAZOLE = "GAZOLE", "Gazole (groupe électrogène)"
    FOURRAGE = "FOURRAGE", "Fourrage"
    ALIMENT = "ALIMENT", "Aliment"
    GROUPE = "GROUPE", "Pose d'un groupe électrogène"


class StatutLivraison(models.TextChoices):
    PREVUE = "PREVUE", "Prévue"
    EN_ROUTE = "EN_ROUTE", "En route"
    LIVREE = "LIVREE", "Livrée"
    ANNULEE = "ANNULEE", "Annulée"


class LivraisonAnimaux(EnvironmentScopedModel):
    """Une rotation de noria vers un élevage maintenu sur place : un camion-citerne d'eau, une
    citerne de gazole pour le groupe, du fourrage, ou la pose du groupe lui-même. La quantité
    livrée remonte le stock (elevage.autonomie) ; le relevé suivant fait foi."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(LotAnimaux, on_delete=models.CASCADE, related_name="livraisons")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="livraisons_animaux")
    nature = models.CharField(max_length=10, choices=NatureLivraison.choices)
    quantite = models.FloatField(null=True, blank=True, help_text="Litres (eau, gazole) ou kg.")
    quantite_livree = models.FloatField(null=True, blank=True)
    prevue_pour = models.DateTimeField(null=True, blank=True)
    offre = models.ForeignKey("Offer", on_delete=models.SET_NULL, null=True, blank=True, related_name="livraisons_animaux",
                              help_text="La citerne ou le groupe proposé.")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="livraisons_animaux")
    conducteur = EncryptedTextField(blank=True, default="")
    vehicule = EncryptedTextField(blank=True, default="")
    provenance = EncryptedTextField(blank=True, default="", help_text="Où le camion se remplit.")
    statut = models.CharField(max_length=10, choices=StatutLivraison.choices, default=StatutLivraison.PREVUE, db_index=True)
    parti_le = models.DateTimeField(null=True, blank=True)
    livree_le = models.DateTimeField(null=True, blank=True)
    recu_par = EncryptedTextField(blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["prevue_pour", "-date_creation"]


class ConduiteAnimaux(models.TextChoices):
    A_DECIDER = "A_DECIDER", "À décider"
    NOURRIR = "NOURRIR", "Nourrir sur place"
    EVACUER = "EVACUER", "Évacuer"
    SURVEILLER = "SURVEILLER", "Laisser sur place, à surveiller"


class SuiviAnimaux(EnvironmentScopedModel):
    """Le suivi d'un élevage pendant une crise (31/12/2026) : un seul par lot et par crise. Il
    porte la décision de la collectivité (nourrir, évacuer, surveiller) et son dossier, que
    l'éleveur partage avec elle. Règles : core/suivi_elevage.py."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(LotAnimaux, on_delete=models.CASCADE, related_name="suivis")
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="suivis_animaux")
    dossier = models.OneToOneField("Dossier", on_delete=models.SET_NULL, null=True, blank=True, related_name="suivi_animaux")
    conduite = models.CharField(max_length=12, choices=ConduiteAnimaux.choices, default=ConduiteAnimaux.A_DECIDER, db_index=True)
    # Le métier demandé à une équipe par ce dossier (EVAC, NOUR, SOIN) ; vide : aucune équipe.
    famille = models.CharField(max_length=10, blank=True, default="")
    note = EncryptedTextField(blank=True, default="")
    decide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_le = models.DateTimeField(null=True, blank=True)
    dernier_ravitaillement_le = models.DateTimeField(null=True, blank=True)
    dernier_rappel_le = models.DateTimeField(null=True, blank=True)
    clos_le = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]
        constraints = [models.UniqueConstraint(fields=["lot", "crise"], name="uq_suivi_lot_crise")]
