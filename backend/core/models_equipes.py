# Équipes, engagements de ressources, positions, créneaux.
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
from .models_soumissions import Offer
from .models_referentiels import Competence


class EchelonEquipe(models.TextChoices):
    """Échelon territorial d'une équipe de coordination.

    Conçu et validé le 28/10/2026, écrit le 11/11/2026 pour l'arborescence des Casques Jaunes :
    `Team` avait déjà `equipe_parente` (arbre de profondeur libre) mais **aucun territoire**, et
    rien ne permettait donc de trier les équipes département → région → zone → national.

    Vide pour les équipes opérationnelles ordinaires, qui sont la grande majorité : un échelon ne
    se devine pas et le poser par défaut rangerait de force des équipes qui n'appartiennent à
    aucune hiérarchie.

    ZONE_DEFENSE correspond aux zones de défense et de sécurité (7 en métropole, décret du
    10/12/2015, plus les zones outre-mer) — voir core/zones_defense.py."""

    NATIONAL = "NATIONAL", "Coordination nationale"
    ZONE_DEFENSE = "ZONE_DEFENSE", "Coordination de zone de défense"
    REGIONAL = "REGIONAL", "Coordination régionale"
    DEPARTEMENTAL = "DEPARTEMENTAL", "Coordination départementale"
    COMMUNAL = "COMMUNAL", "Échelon communal"


# Du plus large au plus fin : sert à TRIER les équipes d'une arborescence. L'ordre est une
# donnée, pas l'ordre de déclaration de l'énumération -- s'en remettre à celui-ci casserait au
# premier échelon inséré au milieu.
ORDRE_ECHELONS = [
    EchelonEquipe.NATIONAL,
    EchelonEquipe.ZONE_DEFENSE,
    EchelonEquipe.REGIONAL,
    EchelonEquipe.DEPARTEMENTAL,
    EchelonEquipe.COMMUNAL,
]


class Team(EnvironmentScopedModel):
    """Équipes de gestion de crise"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    description = EncryptedTextField(null=True, blank=True)
    color = models.CharField(max_length=7, default='#3b82f6')  # hex color
    created_at = models.DateTimeField(auto_now_add=True)
    actif = models.BooleanField(
        default=True,
        help_text="False = désactivée par un acteur institutionnel — reste dans l'historique "
                   "indéfiniment (une équipe peut couvrir plusieurs crises), pas de purge "
                   "automatique à la clôture d'une crise contrairement à Offer/Request/"
                   "Information.",
    )

    # Institution responsable, dont les référents sont prévenus à la création. Nullable pour un
    # compte sans institution.
    institution = models.ForeignKey(
        "Institution",
        on_delete=models.PROTECT,
        null=True, blank=True,
        related_name="teams",
    )
    # Délégataire courant (historique dans TeamDelegation). SET_NULL : sa suppression ne bloque
    # pas.
    institution_delegataire = models.ForeignKey(
        "Institution",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="teams_deleguees",
    )

    # Équipe de tête à laquelle celle-ci est rattachée comme ressource (arbre de profondeur libre).
    # Lien organisationnel : l'équipe garde son autonomie.
    equipe_parente = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="sous_equipes",
    )

    # ÉCHELON ET TERRITOIRE : ce qui manquait pour qu'un arbre d'équipes signifie quelque
    # chose. `equipe_parente` dit QUI est rattaché à qui ; ces deux champs disent CE QUE
    # représente l'équipe, donc comment la trier et où la chercher.
    echelon = models.CharField(
        max_length=15, choices=EchelonEquipe.choices, blank=True, default="",
        help_text="Vide pour une équipe opérationnelle ordinaire, qui n'appartient à aucune "
                   "hiérarchie territoriale.",
    )
    # Code INSEE pour une région ou un département ; identifiant de zone (ex. « ZD-SUD ») pour
    # une zone de défense, qui n'a pas de code INSEE. Jamais interprété géographiquement : le
    # matching d'intervention reste celui de `departements` / `communes` / `zone_precise`
    # ci-dessous, et une équipe départementale les renseigne AUSSI.
    # 20 et non 10 : un code INSEE tient en 3 caractères, mais un identifiant de zone de
    # défense est un libellé (« ZD-OCEAN-INDIEN », 15). Mesuré, pas estimé.
    territoire_code = models.CharField(max_length=20, blank=True, default="")
    territoire_libelle = models.CharField(max_length=100, blank=True, default="")

    # ENCADREMENT, par équipe et non par personne : la même personne peut encadrer son
    # département et n'être qu'intervenante ailleurs. Ni `leader` ni `regulateur` ne pouvaient
    # servir (une seule personne chacun), et AffectationRoleOperationnel est par INSTITUTION.
    # Pilote la composition du salon Matrix « Encadrement » (voir SalonMatrixEquipe).
    membres_encadrement = models.ManyToManyField(
        User, blank=True, related_name="teams_encadrees",
        help_text="Membres de cette équipe qui en forment l'encadrement. Un encadrant doit "
                   "aussi être membre : l'encadrement est une qualité au sein de l'équipe, "
                   "pas une appartenance de plus.",
    )

    #: Indicatif radio (23/11/2026) : « @ALPHA texte » sur le canal de crise range le message
    #: dans la conversation de l'équipe. 2 à 6 lettres ou chiffres, en majuscules, unique parmi
    #: les équipes d'une même crise (core/routage_canaux.py). Proposé depuis le nom.
    indicatif = models.CharField(max_length=6, blank=True, default="")
    #: Équipe transmissions (23/11/2026) : ses membres trient le pot commun des crises où elle
    #: est engagée ; à défaut, c'est la régulation.
    transmissions = models.BooleanField(default=False)
    #: Plan de canaux phonie (13/12/2026, core/phonie.py) : talkies PMR446 (canal 1-16, code
    #: CTCSS 0-38, 0 = sans code) et CB (canal 1-40, modulation). Rien n'est transmis par la
    #: plateforme : c'est le réglage à faire sur les postes, affiché sur les fiches.
    phonie_pmr446_canal = models.PositiveSmallIntegerField(null=True, blank=True)
    phonie_pmr446_code = models.PositiveSmallIntegerField(default=0)
    phonie_cb_canal = models.PositiveSmallIntegerField(null=True, blank=True)
    phonie_cb_modulation = models.CharField(max_length=3, blank=True, default="FM")

    est_equipe_rcsc = models.BooleanField(
        default=False,
        help_text="Marque cette équipe comme LA Réserve Communale de Sécurité Civile (RCSC) de "
                   "son institution (mairie) -- pas une Institution à part : une RCSC est "
                   "placée sous l'autorité du maire, \"une équipe dans l'équipe\". Toute "
                   "sous-équipe atteinte via equipe_parente hérite de ce statut sans avoir à "
                   "cocher elle-même ce champ (voir vulnerabilites.equipes_rcsc) -- une RCSC "
                   "scindée en sous-groupes reste UNE RCSC. Sans rapport avec Institution."
                   "reserve_active/User.souhaite_rejoindre_reserve (réserve CITOYENNE de "
                   "bénévoles marque blanche, un tout autre dispositif) -- nom volontairement "
                   "distinct pour ne jamais confondre les deux.",
    )

    leader = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="led_teams"
    )
    # Équipe de mission (16/12/2026) : composée pour une mobilisation, elle n'est pas une
    # équipe permanente de l'association (organigramme, spécialités) et ne s'y mélange pas.
    # Gardée après le retour, désactivée, pour l'historique et les rapports.
    mobilisation = models.ForeignKey(
        "Mobilisation", on_delete=models.SET_NULL, null=True, blank=True, related_name="equipes_de_mission",
    )
    nature_mission = models.CharField(max_length=8, blank=True, default="",
                                      choices=[("TERRAIN", "Terrain"), ("PC", "Poste de commandement")])
    # Pilote l'équipe depuis le centre de crise ; choisi parmi les régulateurs
    # (AffectationRoleOperationnel).
    regulateur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="teams_regulees"
    )

    # Début de l'engagement continu (affiché en cellule de crise), None = au repos. Toujours
    # manuel : pas d'inférence depuis l'activité.
    engagement_debut = models.DateTimeField(null=True, blank=True)
    # Mission courante de l'équipe (une seule), distincte de Mission.equipes ; l'historique est
    # dans AuditLog.
    mission_active = models.ForeignKey(
        "Mission",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="equipes_actives"
    )
    members = models.ManyToManyField(
        User,
        blank=True,
        related_name="teams"
    )
    assigned_crises = models.ManyToManyField(
        "Crisis",
        blank=True,
        related_name="assigned_teams"
    )
    assigned_offers = models.ManyToManyField(
        "Offer",
        blank=True,
        related_name="assigned_teams"
    )
    assigned_requests = models.ManyToManyField(
        "Request",
        blank=True,
        related_name="assigned_teams"
    )
    assigned_informations = models.ManyToManyField(
        "Information",
        blank=True,
        related_name="assigned_teams"
    )
    
    competences = models.ManyToManyField(
        Competence,
        blank=True,
        related_name="equipes"
    )

    # Thèmes de l'équipe, même vocabulaire que ImplicationInstitution.themes.
    themes = models.ManyToManyField(
        "Besoin",
        blank=True,
        related_name="equipes"
    )

    # Zone d'intervention : départements, puis communes, puis polygone. Le matching utilise le
    # niveau le plus précis renseigné.
    departements = models.JSONField(
        default=list, blank=True,
        help_text="Liste de codes département (ex: ['38', '73']).",
    )
    communes = models.JSONField(
        default=list, blank=True,
        help_text="Liste de codes commune INSEE (ex: ['38185']), plus précis que le département.",
    )
    zone_precise = gis_models.PolygonField(
        srid=4326, null=True, blank=True,
        help_text="Zone dessinée à la main, la plus précise des trois niveaux.",
    )

    # Zones nommées de l'institution, sans effet sur le matching géographique.
    zone_principale = models.ForeignKey(
        "Zone",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="equipes",
    )

    def __str__(self) -> str:
        return self.name

    @property
    def rang_echelon(self):
        """Position dans ORDRE_ECHELONS, ou la fin pour une équipe sans échelon.

        Sert au tri : une équipe sans échelon ne doit pas s'intercaler entre deux échelons, elle
        vient après."""
        if not self.echelon:
            return len(ORDRE_ECHELONS)
        try:
            return ORDRE_ECHELONS.index(self.echelon)
        except ValueError:
            return len(ORDRE_ECHELONS)


class TeamDelegation(EnvironmentScopedModel):
    """Historique des délégations d'une équipe (état courant : Team.institution_delegataire)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="delegations")
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="delegations_equipes_recues",
    )
    active = models.BooleanField(default=True)
    date_debut = models.DateTimeField(auto_now_add=True)
    date_fin = models.DateTimeField(null=True, blank=True)
    commentaire = EncryptedTextField(blank=True, null=True)

    class Meta:
        ordering = ["-date_debut"]

    def __str__(self) -> str:
        return f"{self.team.name} → {self.institution.nom}"


class StatutEngagementRessource(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente de confirmation"
    CONFIRME = "CONFIRME", "Confirmé"
    DECLINE = "DECLINE", "Décliné"
    EN_TRANSIT = "EN_TRANSIT", "En transit"
    ARRIVE = "ARRIVE", "Arrivé / à disposition"
    # « Je rentre » (17/11/2026) : la fin de l'engagement, déclarée par la personne elle-même.
    # Avec « je pars » (EN_TRANSIT), c'est ce qui donne le temps réellement passé.
    RENTRE = "RENTRE", "Rentré — engagement terminé"


class EngagementRessource(EnvironmentScopedModel):
    """Progression d'une ressource affectée à une équipe (confirmée, en route, arrivée), recréée
    à chaque affectation. Mise à jour par l'équipe (sans ordre imposé) ou par la personne via
    son lien email (ordre strict)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    offer = models.OneToOneField(Offer, on_delete=models.CASCADE, related_name="engagement")
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="engagements_ressources")
    statut = models.CharField(
        max_length=20, choices=StatutEngagementRessource.choices, default=StatutEngagementRessource.EN_ATTENTE,
    )
    # Chiffré ; retrouvé par son empreinte exacte (`token_confirmation_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    token_confirmation = EncryptedTextField(max_length=64)
    token_confirmation_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_confirmation = models.DateTimeField(null=True, blank=True)
    date_transit = models.DateTimeField(null=True, blank=True)
    date_arrivee = models.DateTimeField(null=True, blank=True)
    date_retour = models.DateTimeField(null=True, blank=True)

    @property
    def duree_engagee(self):
        """Du départ déclaré (« je pars ») au retour déclaré (« je rentre »), ou None tant que
        l'un des deux manque. À défaut de départ déclaré, l'arrivée fait foi : on ne compte pas
        un trajet que personne n'a déclaré."""
        debut = self.date_transit or self.date_arrivee
        if debut is None or self.date_retour is None or self.date_retour < debut:
            return None
        return self.date_retour - debut

    def __str__(self) -> str:
        return f"{self.offer.title} → {self.team.name} ({self.get_statut_display()})"


class DernierePositionUtilisateur(EnvironmentScopedModel):
    """Dernière position connue d'un utilisateur, capturée seulement quand le navigateur l'a
    déjà obtenue (jamais de traçage continu). Une ligne par utilisateur et environnement."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="positions")
    location = gis_models.PointField(srid=4326)
    horodatage = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("utilisateur", "environment")

    def __str__(self) -> str:
        return f"Position de {self.utilisateur} ({self.horodatage})"


class HistoriquePositionUtilisateur(EnvironmentScopedModel):
    """Trace d'un partage de position live dans Element (MSC3489), alimentée par matrix-bridge :
    permet de rejouer un trajet."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="historique_positions_matrix")
    location = gis_models.PointField(srid=4326)
    horodatage = models.DateTimeField()

    class Meta:
        ordering = ["-horodatage"]
        indexes = [models.Index(fields=["utilisateur", "-horodatage"])]

    def __str__(self):
        return f"Position de {self.utilisateur} à {self.horodatage}"


class StatutCreneauEquipe(models.TextChoices):
    """Où en est un créneau du planning. Cinq valeurs, et les trois dernières sont ce qui
    distingue un planning d'une intention : savoir qui a réellement tenu son poste."""

    PREVU = "PREVU", "Prévu"
    CONFIRME = "CONFIRME", "Confirmé"
    ANNULE = "ANNULE", "Annulé"
    REALISE = "REALISE", "Réalisé"
    ABSENT = "ABSENT", "Absent (ne s'est pas présenté)"


class CreneauEquipe(EnvironmentScopedModel):
    """Le planning d'une équipe : qui tient quel créneau, quel jour.

    **Pourquoi cette table existe, alors que trois autres parlent déjà de créneaux.** Chacune
    répond à une question différente, et les confondre produisait exactement l'erreur qu'on
    voulait éviter :

    | Table | Question |
    |---|---|
    | `DisponibiliteOffre` | « quand cette personne PEUT-elle venir ? » — une déclaration du bénévole, jamais une affectation |
    | `AffectationRotation` | « qui arme ce tour de garde de CETTE campagne ? » — maille rotation, pas jour, et n'existe que si la campagne a des tours de garde |
    | `DisponibilitePointEquipe` | « qui tient CE point opérationnel ? » — clé sur un point, pas sur une équipe |
    | `CreneauEquipe` | « qui tient le soir du 14 pour cette équipe ? » |

    Avant le 12/11/2026, la dernière ligne n'avait pas de réponse : pointer un créneau à la
    main dans la grille de l'association ne laissait qu'une trace au journal d'audit, hors
    campagne. Demande de Sylvain : « vas-y, prévois le planning d'équipe et tout le
    nécessaire ».

    **Un créneau n'est pas une disponibilité.** On peut affecter quelqu'un sur un créneau qu'il
    n'a pas déclaré : un chef d'équipe a le droit d'appeler. L'écart est **signalé** (voir
    `core/planning_equipe.py`), jamais bloqué — l'interdire supposerait que la grille déclarée
    est exhaustive, ce qu'elle n'est pas.

    **Le double engagement, en revanche, est un vrai problème** : la même personne sur deux
    équipes au même créneau n'est pas un oubli de saisie, c'est quelqu'un qu'on attend à deux
    endroits. L'API le détecte et le nomme à chaque écriture.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    equipe = models.ForeignKey(
        "Team", on_delete=models.CASCADE, related_name="creneaux_planning",
    )
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="creneaux_equipe",
    )

    date = models.DateField()
    creneau = models.CharField(max_length=10, choices=Creneau.choices)

    statut = models.CharField(
        max_length=10, choices=StatutCreneauEquipe.choices,
        default=StatutCreneauEquipe.PREVU,
    )

    #: Ce que la personne fait sur ce créneau, quand ce n'est pas évident. Texte libre : les
    #: rôles opérationnels (`RoleOperationnel`) décrivent une qualité durable, pas ce qu'on
    #: tient un samedi soir.
    role = EncryptedTextField(max_length=100, blank=True, default="")

    #: Où. Un planning sans lieu laisse appeler pour demander où se présenter.
    point = models.ForeignKey(
        "PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="creneaux_equipe",
    )
    mission = models.ForeignKey(
        "Mission", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="creneaux_equipe",
    )
    #: Rattachement direct à la crise, pour les bilans. Redondant avec `mission.crise` quand
    #: une mission est posée, mais un créneau peut exister sans mission (une permanence).
    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, null=True, blank=True,
        related_name="creneaux_equipe",
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "creneau"]
        constraints = [
            # Une personne ne tient qu'une fois le même créneau pour la même équipe. Deux
            # lignes identiques feraient compter deux présents là où il n'y en a qu'un.
            models.UniqueConstraint(
                fields=["equipe", "utilisateur", "date", "creneau"],
                name="uq_creneau_equipe",
            ),
        ]
        indexes = [
            # Le planning se lit toujours par équipe et par fenêtre de dates.
            models.Index(fields=["equipe", "date"], name="ix_creneau_equipe_date"),
            # …et la détection de double engagement, par personne et par date.
            models.Index(fields=["utilisateur", "date"], name="ix_creneau_perso_date"),
        ]

    def __str__(self) -> str:
        return f"{self.equipe.name} — {self.date} {self.creneau} ({self.statut})"

    @property
    def compte_dans_leffectif(self) -> bool:
        """Les annulés et les absents ne tiennent pas le poste.

        C'est la seule définition qui rende l'effectif d'un créneau utilisable : compter une
        ligne annulée ferait croire une garde armée."""
        return self.statut not in (StatutCreneauEquipe.ANNULE, StatutCreneauEquipe.ABSENT)
