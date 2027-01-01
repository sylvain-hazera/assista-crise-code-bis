# Satellites : enrôlement, versions, mises à jour, synchronisation.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.db import models
from .crypto_fields import EncryptedTextField, EncryptedEmailField, EncryptedJSONField
from .models_base import EnvironmentScopedModel
from .models_meshcore import CompagnonMeshCore
from .models_comptes import User
from .models_institutions import Institution


class ProfilSatellite(models.TextChoices):
    GW = "GW", "Passerelle uniquement"
    FULL = "FULL", "Suite complète"


class StatutEnrolementSatellite(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente de validation"
    APPROUVE = "APPROUVE", "Approuvé"
    REVOQUE = "REVOQUE", "Révoqué"


class JetonEnrolementSatellite(EnvironmentScopedModel):
    """Jeton court à usage unique pour l'enrôlement d'un satellite. Les identifiants durables ne
    sont créés qu'après validation par un administrateur."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        Institution, on_delete=models.CASCADE, related_name="jetons_enrolement_satellite",
    )

    # Chiffré ; retrouvé par son empreinte exacte (`jeton_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    jeton = EncryptedTextField(max_length=64)
    jeton_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)

    # Profil choisi par l'administrateur en générant le jeton (installation en une commande,
    # 20/10/2026) : le satellite n'a plus à le connaître ni à le ressaisir.
    profil = models.CharField(max_length=4, choices=ProfilSatellite.choices, default=ProfilSatellite.GW)

    expiration = models.DateTimeField()

    utilise = models.BooleanField(default=False)

    cree_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Jeton enrôlement {self.institution.nom} ({'utilisé' if self.utilise else 'en attente'})"


class Satellite(EnvironmentScopedModel):
    """Boîtier sur site (Raspberry Pi) : profil GW (pont radio) ou FULL (instance hors ligne).
    Le satellite initie toujours la connexion. L'état Actif/Inactif/Perdu est dérivé de
    dernier_contact à la lecture."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="satellites")

    nom = models.CharField(max_length=100)

    profil = models.CharField(max_length=4, choices=ProfilSatellite.choices)

    statut_enrolement = models.CharField(
        max_length=12, choices=StatutEnrolementSatellite.choices,
        default=StatutEnrolementSatellite.EN_ATTENTE,
    )

    # Compte de service propre à ce satellite, créé à la validation, authentifié en JWT.
    compte_service = models.OneToOneField(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="satellite",
    )

    dernier_contact = models.DateTimeField(null=True, blank=True)

    version_logicielle = models.CharField(max_length=50, blank=True)

    # Secret remis au satellite à l'enrôlement (haché ici, jamais en clair) : lui permet de
    # récupérer SEUL ses identifiants une fois validé (SatelliteViewSet.recuperer_identifiants),
    # sans qu'un humain ait à les recopier -- usage unique, effacé à la récupération.
    secret_recuperation_hash = models.CharField(max_length=128, null=True, blank=True)

    # Dernière fois que l'AGENT de mise à jour de ce satellite a interrogé le central. Vide =
    # le satellite n'a pas d'agent (installé avant le 14/11/2026 et jamais mis à jour depuis,
    # ou passerelle Windows) : lui adresser un ordre serait parler à personne, et l'écran ne
    # le propose donc pas.
    agent_mise_a_jour_vu = models.DateTimeField(null=True, blank=True)
    #: Les ordres que l'agent de ce satellite dit connaitre, tels qu'il les annonce a chaque
    #: passage. Vide = agent d'avant le 17/11/2026, qui ne sait que se mettre a jour.
    #: Où les téléphones du site joignent le site local (profil full), tel que le satellite le
    #: rapporte à chaque signal de vie : {"ips": [...], "port_web": 80, "noms": ["assista-crise.local", …],
    #: "recu_le": ...}. Adresses privées seulement (23/11/2026, bascule vers le satellite).
    adresses_locales = models.JSONField(default=dict, blank=True)
    actions_agent = models.JSONField(default=list, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    #: Éteint volontairement (20/12/2026) : machine rangée ou débranchée exprès. Son silence
    #: n'est plus une panne : il sort des alertes (perdu, mise à jour en échec, ordre en
    #: attente, passerelle muette ; core/metrics.py) mais reste listé, à l'état ÉTEINT. Effacé
    #: tout seul au premier signe de vie (save), ou à la main (SatelliteViewSet.rallumer).
    eteint_le = models.DateTimeField(null=True, blank=True)
    eteint_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    #: Qui a validé l'enrôlement (22/12/2026). Une institution valide seule son satellite ; ce
    #: qui dépasse son périmètre (empreinte du mot de passe d'un administrateur de la plateforme
    #: rattaché à elle) ne part que vers un satellite validé par un administrateur.
    valide_par = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    valide_par_administrateur = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.nom} ({self.institution.nom}) — {self.statut_enrolement}"

    def save(self, *args, **kwargs):
        # Un signe de vie postérieur à l'extinction : le satellite est revenu, l'état aussi.
        if self.eteint_le and self.dernier_contact and self.dernier_contact > self.eteint_le:
            self.eteint_le = None
            self.eteint_par = None
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"eteint_le", "eteint_par"}
        super().save(*args, **kwargs)

    def compagnons(self):
        """Ses passerelles : tenues par lui (champ satellite), ou déclarées par lui sous le nom
        par défaut « Satellite <nom> » (radio série, enregistrée sans le champ)."""
        return CompagnonMeshCore.objects.filter(
            models.Q(satellite=self) | models.Q(institution_id=self.institution_id,
                                                nom=f"Satellite {self.nom}"))


class VersionSatellite(models.Model):
    """Une version que les satellites acceptent d'installer : un commit, et sa signature.

    **Le central ne fait que transmettre.** La signature est produite hors du serveur, avec une
    clé privée qui n'y est pas (voir `core/signature_satellites.py`) ; elle est vérifiée ici à
    la publication, puis une seconde fois par chaque satellite avec sa propre copie de la clé
    publique. Une ligne de cette table insérée à la main n'installerait donc rien.

    Ni le commit ni la signature ne sont des secrets : ils sont faits pour être montrés. Rien à
    chiffrer ici."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commit = models.CharField(
        max_length=40, unique=True,
        help_text="Numéro de commit complet (40 caractères).",
    )
    libelle = models.CharField(
        max_length=120, blank=True,
        help_text="Ce que cette version apporte, en quelques mots. Affiché dans la liste.",
    )
    signature = models.TextField()

    publiee_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    date_publication = models.DateTimeField(auto_now_add=True)

    #: Retirée : plus proposée à l'installation. On ne supprime pas la ligne — les mises à jour
    #: déjà faites vers cette version doivent rester lisibles dans l'historique.
    retiree = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_publication"]

    def __str__(self):
        return f"{self.commit[:10]} {self.libelle}".strip()


class StatutMiseAJour(models.TextChoices):
    DEMANDEE = "DEMANDEE", "Demandée"
    EN_COURS = "EN_COURS", "En cours"
    REUSSIE = "REUSSIE", "Réussie"
    ECHOUEE = "ECHOUEE", "Échouée"
    ANNULEE = "ANNULEE", "Annulée"
    EXPIREE = "EXPIREE", "Expirée"


class ActionSatellite(models.TextChoices):
    """Ce que le central peut demander à l'agent d'un satellite. Une liste fermée, sans
    paramètre : l'agent refuse tout mot qu'il ne connaît pas (satellite/agent_mise_a_jour.py)."""
    MISE_A_JOUR = "MISE_A_JOUR", "Mise à jour"
    # Regarder : rien de cela ne change la machine.
    BILAN = "BILAN", "Bilan complet"
    DIAGNOSTIC = "DIAGNOSTIC", "Diagnostic"
    JOURNAUX = "JOURNAUX", "Journaux de tous les services"
    MIGRATIONS = "MIGRATIONS", "État des migrations"
    SYSTEME = "SYSTEME", "État de la machine"
    RESEAU = "RESEAU", "État du réseau"
    DEPOT = "DEPOT", "État du code installé"
    # Agir : ce que ferait quelqu'un sur place, et rien d'autre.
    REDEMARRAGE = "REDEMARRAGE", "Redémarrage des services"
    MIGRER = "MIGRER", "Application des migrations"
    RECONSTRUCTION = "RECONSTRUCTION", "Reconstruction et redémarrage"
    NETTOYAGE = "NETTOYAGE", "Libération de place"
    SAUVEGARDE = "SAUVEGARDE", "Sauvegarde de la base"
    RESTAURATION = "RESTAURATION", "Retour à la version précédente"


class MiseAJourSatellite(models.Model):
    """Un ordre de mise à jour adressé à un satellite, et ce qu'il en est advenu.

    C'est le satellite qui vient le chercher (il initie toujours la connexion) : l'ordre attend
    donc son prochain passage, et expire s'il ne vient pas. Un seul ordre ouvert par satellite
    (contrainte ci-dessous) — deux mises à jour concurrentes sur une même machine se
    marcheraient dessus."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    satellite = models.ForeignKey(
        Satellite, on_delete=models.CASCADE, related_name="mises_a_jour",
    )
    #: Vide pour un diagnostic ou un redémarrage : ils ne font entrer aucune version.
    version = models.ForeignKey(
        VersionSatellite, on_delete=models.PROTECT, related_name="mises_a_jour",
        null=True, blank=True,
    )
    action = models.CharField(
        max_length=20, choices=ActionSatellite.choices, default=ActionSatellite.MISE_A_JOUR,
    )
    demandee_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    statut = models.CharField(
        max_length=10, choices=StatutMiseAJour.choices, default=StatutMiseAJour.DEMANDEE,
    )
    date_demande = models.DateTimeField(auto_now_add=True)
    date_debut = models.DateTimeField(null=True, blank=True)
    date_fin = models.DateTimeField(null=True, blank=True)

    #: Où en est le satellite, en clair : « Sauvegarde de la base », « Construction »…
    etape = models.CharField(max_length=200, blank=True)
    # Sorties des commandes lancées sur le satellite. Chiffré : un journal de construction ou
    # de démarrage peut citer des chemins, des noms de machine, des adresses du réseau local.
    journal = EncryptedTextField(blank=True)

    #: La version installée avant, telle que le satellite l'a rapportée : c'est vers elle qu'il
    #: faudrait revenir, et la retrouver après coup dans des journaux n'est pas un plan.
    version_avant = models.CharField(max_length=50, blank=True)

    #: L'ordre a été donné alors qu'une crise était en cours, en connaissance de cause.
    malgre_crise = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_demande"]
        constraints = [
            models.UniqueConstraint(
                fields=["satellite"],
                condition=models.Q(statut__in=["DEMANDEE", "EN_COURS"]),
                name="uq_une_mise_a_jour_ouverte_par_satellite",
            ),
        ]

    def __str__(self):
        cible = self.version.commit[:10] if self.version_id else self.get_action_display().lower()
        return f"{self.satellite.nom} → {cible} ({self.statut})"


class ModeleSynchronisable(models.TextChoices):
    """Modèles synchronisés satellite -> central : Dossier (et son fil), DeclarationSecurite,
    Mission, et tout le domaine mesh observé sur place. Jamais Request/Offer/Information."""
    DOSSIER = "Dossier", "Dossier"
    DOSSIER_COMMENTAIRE = "DossierCommentaire", "Commentaire de dossier"
    BESOIN_DOSSIER = "BesoinDossier", "Besoin de moyens d'un dossier"
    DOSSIER_HISTORIQUE = "DossierHistorique", "Historique de dossier"
    DECLARATION_SECURITE = "DeclarationSecurite", "Déclaration de sécurité"
    MISSION = "Mission", "Mission"
    MESSAGE_MESH_LOG = "MessageMeshLog", "Message direct MeshCore"
    # Domaine mesh élargi le 06/11/2026 : un satellite observe du trafic radio que le central ne
    # voit pas (il est à l'autre bout du pays, voire à La Réunion), et seuls les DM MeshCore
    # remontaient. Les canaux figurent dans la liste parce qu'un satellite en crée localement --
    # le canal « Public » est auto-provisionné dès qu'un companion voit son trafic (voir
    # CompagnonMeshCoreViewSet.signaler_canaux_detectes) : sans eux, les messages de ce canal
    # arriveraient au central avec une FK introuvable. La file étant traitée dans l'ordre de
    # création (`order_by("cree_le")`), le canal précède toujours ses messages.
    CANAL_MESHCORE = "CanalMeshCore", "Canal MeshCore"
    CANAL_MESHTASTIC = "CanalMeshtastic", "Canal Meshtastic"
    MESSAGE_CANAL_MESHCORE = "MessageCanalMeshCore", "Message de canal MeshCore"
    MESSAGE_MESHTASTIC_LOG = "MessageMeshtasticLog", "Message direct Meshtastic"
    MESSAGE_CANAL_MESHTASTIC = "MessageCanalMeshtastic", "Message de canal Meshtastic"
    ALERTE_MESH_SOS = "AlerteMeshSOS", "Alerte SOS mesh"
    # Le stock tenu hors connexion (17/11/2026, core/sync_stock.py).
    DEPOT_STOCK = "DepotStock", "Dépôt de stock"
    ARTICLE_STOCK = "ArticleStock", "Article de stock"
    MOUVEMENT_STOCK = "MouvementStock", "Mouvement de stock"
    # Candidatures à l'association du satellite (15/12/2026) : son bureau les instruit sur place ;
    # le central rejoue le geste (accepter active le compte), il ne recopie pas des champs.
    CANDIDATURE_ASSOCIATION = "CandidatureAssociation", "Candidature à une association"
    # L'évaluation des dégâts hors ligne (20/11/2026, core/evaluation_terrain.py).
    HABITATION = "Habitation", "Bien évalué"
    HABITATION_HISTORIQUE = "HabitationHistorique", "Historique d'un bien"
    HABITATION_COMMENTAIRE = "HabitationCommentaire", "Commentaire d'un bien"
    CONSTAT_TERRAIN = "ConstatTerrain", "Constat de terrain"
    TYPE_BIEN = "TypeBien", "Type de bien"
    # Les marqueurs terrain (26/11/2026, core/marqueurs_terrain.py) : reçus par la radio d'un
    # satellite coupé, ils remontent au retour du réseau ; l'état d'une route change des deux côtés.
    MARQUEUR_TERRAIN = "MarqueurTerrain", "Marqueur terrain"


class ActionSynchronisation(models.TextChoices):
    CREATION = "CREATION", "Création"
    MODIFICATION = "MODIFICATION", "Modification"


class EtatEvenementSynchronisation(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    SYNCHRONISE = "SYNCHRONISE", "Synchronisé"
    CONFLIT = "CONFLIT", "En conflit — arbitrage requis"
    ERREUR = "ERREUR", "Erreur"


class EvenementSynchronisation(EnvironmentScopedModel):
    """Écriture locale à propager vers le central, créée par signal seulement si
    INSTANCE_SATELLITE_LOCALE, envoyée par la commande synchroniser_sortant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    modele = models.CharField(max_length=30, choices=ModeleSynchronisable.choices)
    objet_id = models.UUIDField()
    action = models.CharField(max_length=15, choices=ActionSynchronisation.choices)

    # Instantané des champs, construit par core/sync_outbox.py.
    payload = EncryptedJSONField()

    # modifie_le connu avant la première écriture hors ligne : détection de conflit côté central.
    # Null pour les modèles en ajout seul.
    version_de_base = models.DateTimeField(null=True, blank=True)

    # Auteur local réel (l'auteur apparent côté central est le compte du satellite).
    auteur_local_email = EncryptedEmailField(max_length=255, blank=True)
    auteur_local_nom = EncryptedTextField(max_length=255, blank=True)

    cree_le = models.DateTimeField(auto_now_add=True)

    etat = models.CharField(
        max_length=12, choices=EtatEvenementSynchronisation.choices,
        default=EtatEvenementSynchronisation.EN_ATTENTE,
    )
    synchronise_le = models.DateTimeField(null=True, blank=True)
    erreur = models.TextField(blank=True)

    class Meta:
        ordering = ["cree_le"]

    def __str__(self):
        return f"{self.action} {self.modele} {self.objet_id} — {self.etat}"


class StatutConflitSynchronisation(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente d'arbitrage"
    RESOLU_GARDE_CENTRAL = "RESOLU_GARDE_CENTRAL", "Résolu — version centrale conservée"
    RESOLU_GARDE_LOCAL = "RESOLU_GARDE_LOCAL", "Résolu — version locale appliquée"


class ConflitSynchronisation(EnvironmentScopedModel):
    """Conflit de synchronisation (objet modifié des deux côtés), jamais résolu
    automatiquement : un administrateur choisit."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    satellite = models.ForeignKey(Satellite, on_delete=models.CASCADE, related_name="conflits_synchronisation")

    modele = models.CharField(max_length=30, choices=ModeleSynchronisable.choices)
    objet_id = models.UUIDField()

    payload_local = EncryptedJSONField(help_text="Ce que le satellite tentait d'appliquer.")
    etat_central_au_conflit = EncryptedJSONField(
        help_text="Instantané de l'état central au moment du conflit, pour comparaison.",
    )

    statut = models.CharField(
        max_length=25, choices=StatutConflitSynchronisation.choices,
        default=StatutConflitSynchronisation.EN_ATTENTE,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    resolu_le = models.DateTimeField(null=True, blank=True)
    resolu_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="conflits_synchronisation_resolus",
    )

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return f"Conflit {self.modele} {self.objet_id} ({self.statut})"
