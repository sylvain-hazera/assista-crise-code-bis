# Points opérationnels, matériel, registre de présence.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel, Creneau
from .models_comptes import User
from .models_crises import Crisis


class PointType(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    code = models.CharField(
        max_length=50,
        unique=True
    )

    libelle = models.CharField(
        max_length=255
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    actif = models.BooleanField(
        default=True
    )

    # Catégories du catalogue masquées dans le stock des centres de ce type (liste d'exclusion ;
    # vide = aucune restriction).
    categories_materiel_exclues = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.libelle

# Denrées et lieux de stock (core/stocks.py) : conservation, préparation, moyens du lieu.
class ConservationStock(models.TextChoices):
    AMBIANT = "AMBIANT", "Température ambiante"
    FRAIS = "FRAIS", "Au frais (0 à 4 °C)"
    SURGELE = "SURGELE", "Surgelé (−18 °C)"


class PreparationStock(models.TextChoices):
    """Ce qu'il faut pour qu'une denrée soit consommable. Vide : ce n'est pas une denrée."""
    PRET = "PRET", "Prêt à consommer"
    A_RECHAUFFER = "A_RECHAUFFER", "À réchauffer"
    A_CUISINER = "A_CUISINER", "À cuisiner"


class CuissonLieu(models.TextChoices):
    AUCUNE = "AUCUNE", "Rien pour chauffer"
    RECHAUFFAGE = "RECHAUFFAGE", "De quoi réchauffer"
    CUISINE = "CUISINE", "Une cuisine"


class PointOperationnel(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    nom = models.CharField(
        max_length=255
    )

    type = models.ForeignKey(
        PointType,
        on_delete=models.PROTECT,
        related_name="points"
    )

    #: Le lieu de la commune où ce point est installé, quand ce lieu tient déjà un stock : le
    #: gymnase, l'atelier municipal. Demande de Sylvain du 18/11/2026 — « je fais mon stock au
    #: dépôt "gymnase" et quand je fais mon "centre d'accueil gymnase" je récupère son stock ».
    #: Un même lieu a plusieurs usages : dépôt en temps normal, centre d'accueil ET point de
    #: regroupement pendant une crise, tous sur le même stock (voir core/stocks_points.py).
    lieu_de_stock = models.ForeignKey(
        "DepotStock", on_delete=models.SET_NULL, null=True, blank=True, related_name="points_installes")

    crise = models.ForeignKey(
        Crisis,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="points_operationnels"
    )

    responsable = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="points_geres"
    )

    adresse = EncryptedTextField(
        blank=True,
        null=True
    )

    location = gis_models.PointField(
        srid=4326,
        null=True,
        blank=True
    )

    obligatoire = models.BooleanField(
        default=False
    )

    # Null = capacité inconnue ; sert à la saturation affichée aux personnes cherchant un centre
    # d'accueil.
    capacite_accueil = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    #: Dernier seuil d'occupation annoncé au responsable et à la cellule ("", PRESQUE ou PLEIN) :
    #: une seule annonce par franchissement (31/12/2026).
    seuil_annonce = models.CharField(max_length=8, blank=True, default="", editable=False)

    actif = models.BooleanField(
        default=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    description = EncryptedTextField(
        blank=True,
        null=True,
        help_text="Description du point (distincte de `commentaire`, qui reste des notes de suivi)."
    )

    date_ouverture = models.DateTimeField(
        null=True,
        blank=True
    )

    date_fermeture = models.DateTimeField(
        null=True,
        blank=True
    )

    # Ce que le point a pour garder et préparer des denrées (core/stocks_points.py) : sans froid,
    # on n'y envoie pas de frais ; sans de quoi chauffer, pas de plats à réchauffer.
    froid_positif = models.BooleanField(default=False, help_text="Réfrigérateur ou chambre froide (0 à 4 °C).")
    froid_negatif = models.BooleanField(default=False, help_text="Congélateur (−18 °C).")
    cuisson = models.CharField(max_length=12, choices=CuissonLieu.choices, default=CuissonLieu.AUCUNE)

    competences_requises = models.ManyToManyField(
        "Competence",
        blank=True,
        related_name="points_operationnels",
        help_text="Compétences/thèmes nécessaires pour tenir ce point.",
    )

    equipe = models.ForeignKey(
        "Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="points_operationnels",
        help_text="Équipe responsable de la tenue de ce point.",
    )

    # Équipes de gestion supplémentaires (roulements, spécialités), en plus de equipe.
    equipes_gestion = models.ManyToManyField(
        "Team",
        blank=True,
        related_name="points_geres_specialite",
        help_text="Équipes supplémentaires tenant ce point (par spécialité), en plus de `equipe`.",
    )

    # Équipes ravitaillées par ce point (repas, repos, carburant).
    equipes_ravitaillement = models.ManyToManyField(
        "Team",
        blank=True,
        related_name="points_ravitaillement",
        help_text="Équipes de terrain ravitaillées par ce point (repas, repos, carburant...).",
    )

    # Responsables supplémentaires, en plus de responsable ; les contacts affichés sont l'union des
    # deux.
    responsables = models.ManyToManyField(
        User,
        blank=True,
        related_name="points_responsable_secondaire",
        help_text="Responsables supplémentaires de ce point, en plus de `responsable`.",
    )

    # Référence vers le catalogue de zones nommées de l'institution (voir Zone) — purement
    # additif, sans lien avec `location` (position précise du point lui-même).
    zone = models.ForeignKey(
        "Zone",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="points_operationnels",
    )

    # Animaux acceptés dans ce centre d'accueil.
    accepte_animaux = models.BooleanField(default=False)

    def __str__(self):
        return self.nom

    def responsables_effectifs(self) -> list:
        """Union dédoublonnée des responsables (responsable, responsables, chefs des équipes de
        gestion) : contact affiché et notifications."""
        vus = {}
        if self.responsable_id:
            vus[self.responsable_id] = self.responsable
        for u in self.responsables.all():
            vus[u.id] = u
        equipes = list(self.equipes_gestion.all())
        if self.equipe_id:
            equipes.append(self.equipe)
        for equipe in equipes:
            if equipe.leader_id and equipe.leader_id not in vus:
                vus[equipe.leader_id] = equipe.leader
        return list(vus.values())


class DisponibilitePointEquipe(EnvironmentScopedModel):
    """Créneau de disponibilité d'un membre de l'équipe responsable d'un point."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    point = models.ForeignKey(
        PointOperationnel,
        on_delete=models.CASCADE,
        related_name="disponibilites_equipe",
    )

    membre = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="disponibilites_points",
    )

    date = models.DateField()

    creneau = models.CharField(max_length=10, choices=Creneau.choices)

    affectation = models.ForeignKey(
        "AffectationPointBenevole",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="creneaux",
        help_text=(
            "Renseigné uniquement pour un créneau créé via le recrutement individuel depuis "
            "une offre d'aide — permet d'afficher son statut de confirmation. Nul pour un "
            "créneau auto-déclaré par un membre d'équipe (considéré confirmé d'office)."
        ),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["point", "membre", "date", "creneau"],
                name="uq_dispo_point_equipe",
            )
        ]
        ordering = ["date", "creneau"]

    def __str__(self) -> str:
        return f"{self.point.nom} - {self.membre.email} - {self.date} ({self.creneau})"


class StatutMateriel(models.TextChoices):
    EN_TRANSIT = "EN_TRANSIT", "En transit"
    SUR_PLACE = "SUR_PLACE", "Sur place"
    RETIRE = "RETIRE", "Retiré"


class MaterielCatalogueCategorie(models.TextChoices):
    """Catégories du catalogue matériel : ENGIN pour le formulaire public, les autres pour le
    stock des centres (filtrées par PointType.categories_materiel_exclues)."""
    ENGIN = "ENGIN", "Engin agricole / chantier / spécial"
    NETTOYAGE = "NETTOYAGE", "Nettoyage et remise en état"
    POMPAGE = "POMPAGE", "Pompage et évacuation d'eau"
    DEBLAI_MANUTENTION = "DEBLAI_MANUTENTION", "Déblaiement et manutention"
    ENERGIE_ECLAIRAGE = "ENERGIE_ECLAIRAGE", "Énergie et éclairage"
    PROTECTION_BATIMENTS = "PROTECTION_BATIMENTS", "Protection des bâtiments"
    OUTILLAGE_TERRAIN = "OUTILLAGE_TERRAIN", "Outillage et équipement de terrain"
    PROTECTION_INDIVIDUELLE = "PROTECTION_INDIVIDUELLE", "Protection individuelle"
    ACCUEIL_HEBERGEMENT = "ACCUEIL_HEBERGEMENT", "Accueil et hébergement d'urgence"
    DIVERS = "DIVERS", "Divers / consommables"


class MaterielCatalogue(models.Model):
    """Catalogue partagé et extensible des besoins matériels (remplace l'ancien TypeMateriel
    figé)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    nom = models.CharField(max_length=100, unique=True)

    # Catégorie fixe utilisée pour filtrer le stock des centres (distincte de parent).
    categorie = models.CharField(max_length=30, choices=MaterielCatalogueCategorie.choices, null=True, blank=True)

    # Regroupement libre sur un seul niveau, comme Besoin.parent.
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="sous_materiels",
    )

    #: Ajoutée à la volée (31/12/2026) : ne sert qu'à sa crise et à son institution tant que
    #: l'administrateur ne l'a pas gardée pour tous. Voir core/catalogue_commun.py.
    a_valider = models.BooleanField(default=False, db_index=True)
    institution_origine = models.ForeignKey("Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    crise_origine = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # Masque une entrée obsolète sans la supprimer.
    actif = models.BooleanField(default=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.nom


class NiveauStock(models.TextChoices):
    NUL = "NUL", "Nul"
    FAIBLE = "FAIBLE", "Faible"
    OK = "OK", "OK"
    EN_TROP = "EN_TROP", "En trop"


class MaterielPoint(EnvironmentScopedModel):
    """Stock d'un item sur un point : jauge qualitative (niveau_stock) et suivi quantitatif
    optionnel. Une ligne par (point, item)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    point = models.ForeignKey(
        PointOperationnel,
        on_delete=models.CASCADE,
        related_name="materiels",
    )

    item = models.ForeignKey(
        MaterielCatalogue,
        on_delete=models.PROTECT,
        related_name="stocks",
    )

    niveau_stock = models.CharField(max_length=10, choices=NiveauStock.choices, default=NiveauStock.NUL)

    nom = models.CharField(
        max_length=255, blank=True,
        help_text="Précision libre optionnelle (ex: « 5kVA » pour un groupe électrogène).",
    )

    quantite = models.PositiveIntegerField(default=1)

    unite = models.CharField(max_length=20, default="unité")

    statut = models.CharField(max_length=20, choices=StatutMateriel.choices, default=StatutMateriel.SUR_PLACE)

    responsable = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="materiels_geres",
    )

    # Véhicule : places en plus du conducteur.
    nombre_places_assises = models.PositiveIntegerField(null=True, blank=True)

    commentaire = EncryptedTextField(blank=True, null=True)

    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_maj"]
        constraints = [
            models.UniqueConstraint(fields=["point", "item"], name="uq_materielpoint_point_item"),
        ]

    def __str__(self) -> str:
        return f"{self.item.nom} ({self.point.nom})"


class ContributionMateriel(EnvironmentScopedModel):
    """Apport de matériel à une ligne de stock ; la quantité totale est la somme des
    contributions non RETIRE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    materiel_point = models.ForeignKey(
        MaterielPoint,
        on_delete=models.CASCADE,
        related_name="contributions",
    )

    # Nullable : un apport manuel (stock déjà présent, non issu d'une offre publique) n'a pas
    # d'offre à référencer.
    offre = models.ForeignKey(
        "Offer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contributions_materiel",
    )

    # Dénormalisé : reste lisible même sans offre liée, ou si l'offre est supprimée par la
    # suite — l'attribution "à qui appartient ce matériel" ne doit jamais disparaître avec elle.
    fournisseur_nom = EncryptedTextField(max_length=140, blank=True)

    quantite = models.PositiveIntegerField(default=1)

    unite = models.CharField(max_length=20, default="unité")

    statut = models.CharField(max_length=20, choices=StatutMateriel.choices, default=StatutMateriel.SUR_PLACE)

    # Qui a enregistré l'apport côté centre (pas forcément la même personne que le fournisseur).
    responsable = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contributions_enregistrees",
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    date_reception = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_reception"]

    def __str__(self) -> str:
        return f"{self.fournisseur_nom or 'Anonyme'} → {self.materiel_point}"


class TypePersonneAccueillie(models.TextChoices):
    EVACUE = "EVACUE", "Personne évacuée"
    POMPIER = "POMPIER", "Pompier"
    BENEVOLE_AUTRE_EQUIPE = "BENEVOLE_AUTRE_EQUIPE", "Bénévole d'une autre équipe"
    # Intervenant logé pour une mission longue.
    INTERVENANT = "INTERVENANT", "Intervenant mobilisé (logement multi-jours)"
    AUTRE = "AUTRE", "Autre"


class RegistrePresence(EnvironmentScopedModel):
    """Registre de présence d'un point : qui est accueilli et depuis quand. nombre = taille du
    groupe ; présents = somme des lignes sans date_depart."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    point = models.ForeignKey(
        PointOperationnel,
        on_delete=models.CASCADE,
        related_name="registre_presences",
    )

    type_personne = models.CharField(max_length=30, choices=TypePersonneAccueillie.choices)

    nom = EncryptedTextField(max_length=255, blank=True)

    nombre = models.PositiveIntegerField(default=1)

    date_arrivee = models.DateTimeField(auto_now_add=True)

    date_depart = models.DateTimeField(null=True, blank=True)

    commentaire = EncryptedTextField(blank=True, null=True)

    enregistre_par = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="registres_presences_enregistres",
    )

    class Meta:
        ordering = ["-date_arrivee"]

    def __str__(self) -> str:
        return f"{self.get_type_personne_display()} ({self.point.nom})"


class AffectationLogementIntervenant(EnvironmentScopedModel):
    """Réservation d'un logement (centre ou offre validée, exactement l'un des deux) pour un
    intervenant. Nouvelle ligne à chaque réaffectation : le logement actuel est la plus récente."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    intervenant = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="affectations_logement",
    )
    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, related_name="affectations_logement",
    )
    # CASCADE : un SET_NULL violerait la contrainte « exactement une cible ».
    point = models.ForeignKey(
        PointOperationnel, on_delete=models.CASCADE, null=True, blank=True,
        related_name="affectations_logement",
        help_text="Centre d'hébergement -- exclusif avec `offre`.",
    )
    offre = models.ForeignKey(
        "Offer", on_delete=models.CASCADE, null=True, blank=True,
        related_name="affectations_logement",
        help_text="Offre de particulier validée pour l'accueil d'intervenants -- exclusif avec `point`.",
    )
    affecte_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(point__isnull=False, offre__isnull=True)
                    | models.Q(point__isnull=True, offre__isnull=False)
                ),
                name="affectation_logement_point_xor_offre",
            ),
        ]

    def __str__(self) -> str:
        cible = self.point.nom if self.point_id else (self.offre.title if self.offre_id else "?")
        return f"Logement de {self.intervenant} pour {self.crise.name} : {cible}"


class EtatMateriel(models.TextChoices):
    DISPONIBLE = "DISPONIBLE", "Disponible"
    INDISPONIBLE = "INDISPONIBLE", "Indisponible (besoin de maintenance)"
    EN_REPARATION = "EN_REPARATION", "En réparation"
    HORS_SERVICE = "HORS_SERVICE", "Hors service"


class SuiviMaterielEvenement(EnvironmentScopedModel):
    """Historique d'état et de maintenance d'une offre de matériel ; l'état actuel est
    l'événement le plus récent. Pièces jointes via Document."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    offre = models.ForeignKey("Offer", on_delete=models.CASCADE, related_name="suivi_evenements")

    etat = models.CharField(max_length=20, choices=EtatMateriel.choices)

    commentaire = EncryptedTextField(blank=True, null=True)

    # Texte libre (pas d'annuaire de réparateurs).
    reparateur_nom = EncryptedTextField(max_length=255, blank=True, null=True)
    reparateur_contact = EncryptedTextField(max_length=255, blank=True, null=True)
    lieu_reparation = EncryptedTextField(max_length=255, blank=True, null=True)
    date_reparation = models.DateField(null=True, blank=True)
    cout_reparation = models.PositiveIntegerField(
        null=True, blank=True, help_text="Coût en euros, montant entier (même convention que HebergementDetailsMixin.loyer_montant_*).",
    )

    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self) -> str:
        return f"{self.get_etat_display()} — {self.offre.title}"


class StatutAffectation(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente de confirmation"
    EN_VALIDATION = "EN_VALIDATION", "En attente de validation par le régulateur"
    CONFIRME = "CONFIRME", "Confirmé"
    DECLINE = "DECLINE", "Décliné"


class AffectationPointBenevole(EnvironmentScopedModel):
    """Recrutement d'un bénévole sur un point depuis son offre, confirmé par lien email sans
    compte."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    point = models.ForeignKey(
        PointOperationnel,
        on_delete=models.CASCADE,
        related_name="affectations_benevoles",
    )

    benevole = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="affectations_points",
    )

    offer = models.ForeignKey(
        "Offer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="affectations_points",
    )

    statut = models.CharField(max_length=15, choices=StatutAffectation.choices, default=StatutAffectation.EN_ATTENTE)

    date_attendue = models.DateTimeField(help_text="Horaire auquel le bénévole est attendu sur le point.")

    point_transit = models.ForeignKey(
        PointOperationnel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Point de transit obligatoire à indiquer au bénévole (route fermée, contrôle d'accès...).",
    )

    # Chiffré ; retrouvé par son empreinte exacte (`token_confirmation_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    token_confirmation = EncryptedTextField(max_length=64)
    token_confirmation_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)

    date_reponse = models.DateTimeField(null=True, blank=True)

    affecte_par = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="affectations_creees",
    )

    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self) -> str:
        return f"{self.benevole.email} -> {self.point.nom} ({self.get_statut_display()})"
