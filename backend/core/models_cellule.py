# Cellule de crise : décisions, actions, points de situation, retours d'expérience.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .models_base import EnvironmentScopedModel, PosteCellule
from .models_comptes import User


# ── Jetons chiffrés : leur empreinte, avant chaque enregistrement (18/11/2026) ─────────────────
#: Modèle -> jetons. Un lien envoyé par courriel (modifier sa demande, confirmer une alerte,
#: rejoindre une association…) est retrouvé par l'empreinte du jeton, jamais par le jeton.

class DecisionCellule(EnvironmentScopedModel):
    """Une décision de la cellule de crise d'une institution (23/11/2026, core/cellule_pilotage.py) :
    distincte de la main courante, elle porte des actions suivies. Texte chiffré."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="decisions_cellule")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="decisions_cellule")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="decisions_cellule")
    texte = EncryptedTextField()
    decidee_le = models.DateTimeField(default=timezone.now)
    cree_le = models.DateTimeField(auto_now_add=True)
    #: La réunion (point de situation) où elle a été prise : le compte rendu porte ainsi ses
    #: arbitrages et leur plan d'action, comme le relevé de décision (29/11/2026).
    point = models.ForeignKey("PointSituation", on_delete=models.SET_NULL, null=True, blank=True, related_name="decisions")

    class Meta:
        ordering = ["-decidee_le"]


class ActionCellule(EnvironmentScopedModel):
    """Une action décidée en cellule : qui, pour quand, où elle en est (23/11/2026)."""

    class Statut(models.TextChoices):
        A_FAIRE = "A_FAIRE", "À faire"
        EN_COURS = "EN_COURS", "En cours"
        FAIT = "FAIT", "Fait"
        ABANDONNEE = "ABANDONNEE", "Abandonnée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="actions_cellule")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="actions_cellule")
    decision = models.ForeignKey(DecisionCellule, on_delete=models.SET_NULL, null=True, blank=True, related_name="actions")
    intitule = EncryptedTextField()
    responsable = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="actions_cellule")
    #: Un responsable sans compte (« le SDIS », « M. le Maire ») : texte libre, chiffré.
    responsable_libre = EncryptedTextField(blank=True, default="")
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="actions_cellule")
    echeance = models.DateTimeField(null=True, blank=True)
    statut = models.CharField(max_length=12, choices=Statut.choices, default=Statut.A_FAIRE)
    faite_le = models.DateTimeField(null=True, blank=True)
    commentaire = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="actions_cellule_creees")
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)

    # Tableau de suivi du guide PCS 2024 (annexe 8) : priorité et moyens associés ; et le poste
    # de la cellule chargé de l'action, qui la voit dans son panneau (29/11/2026).
    class Priorite(models.TextChoices):
        P1 = "P1", "P1 — immédiat"
        P2 = "P2", "P2 — dans l'heure"
        P3 = "P3", "P3 — à programmer"

    priorite = models.CharField(max_length=2, choices=Priorite.choices, default=Priorite.P2)
    moyens = EncryptedTextField(blank=True, default="")
    poste = models.CharField(max_length=12, choices=PosteCellule.choices, blank=True, default="")

    class Meta:
        ordering = ["statut", "echeance", "cree_le"]

    @property
    def en_retard(self) -> bool:
        return bool(self.echeance and self.statut in (self.Statut.A_FAIRE, self.Statut.EN_COURS)
                    and self.echeance < timezone.now())


class JalonCrise(EnvironmentScopedModel):
    """Un jalon de la chronologie de la crise, saisi par une cellule (ou une entrée de main
    courante marquée comme jalon) ; les jalons automatiques (décisions, centres, missions,
    points de situation, relèves) sont composés à la lecture (23/11/2026)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="jalons")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="jalons_crise")
    libelle = EncryptedTextField()
    survenu_le = models.DateTimeField(default=timezone.now)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="jalons_crise")
    journal = models.ForeignKey("JournalCollectivite", on_delete=models.SET_NULL, null=True, blank=True, related_name="jalons")

    class Meta:
        ordering = ["-survenu_le"]


class PointSituation(EnvironmentScopedModel):
    """Un point de situation diffusé par une cellule : texte et instantané des chiffres du moment,
    chiffrés (23/11/2026)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="points_situation")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="points_situation")
    redige_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="points_situation")
    diffuse_le = models.DateTimeField(auto_now_add=True)
    #: Les observations libres (avant le 29/11/2026, tout le point tenait dans ce champ).
    texte = EncryptedTextField(blank=True, default="")
    instantane = EncryptedJSONField(default=dict, blank=True)

    # Compte rendu d'actions communales, numéroté (guide PCS 2024, annexe 8) et relevé de
    # décision (instruction Justice, § 2.3) -- 29/11/2026. Tout chiffré.
    numero = models.PositiveIntegerField(null=True, blank=True)
    participants = EncryptedTextField(blank=True, default="")
    contexte = EncryptedTextField(blank=True, default="")
    bilan = EncryptedTextField(blank=True, default="")
    situation = EncryptedTextField(blank=True, default="")
    evolution = EncryptedTextField(blank=True, default="")
    actions_en_cours = EncryptedTextField(blank=True, default="")
    actions_a_prevoir = EncryptedTextField(blank=True, default="")
    difficultes = EncryptedTextField(blank=True, default="")
    besoins = EncryptedTextField(blank=True, default="")
    #: Éléments de langage pour harmoniser les prises de parole (instruction Justice ; cellule
    #: d'information du public de la préfecture, ORSEC G1).
    communication = EncryptedTextField(blank=True, default="")

    class Meta:
        ordering = ["-diffuse_le"]


class RetexCrise(EnvironmentScopedModel):
    """Le retour d'expérience d'une cellule sur une crise (23/11/2026) : ce qui a marché, ce qui a
    manqué, les actions d'amélioration. Chiffré ; aucune donnée nominative (la clôture déclenche
    la purge des données des habitants, le RETEX doit lui survivre)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="retex")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="retex")
    ce_qui_a_marche = EncryptedTextField(blank=True, default="")
    ce_qui_a_manque = EncryptedTextField(blank=True, default="")
    ameliorations = EncryptedTextField(blank=True, default="")
    maj_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="retex_crise")
    maj_le = models.DateTimeField(auto_now=True)
    # Débriefing à chaud (guide PCS 2024 fiche 30 ; instruction Justice § 4.5, dont le vécu de
    # l'équipe) -- 29/11/2026. Le RETEX à froid est fait de MesureRetex.
    chaud_le = models.DateTimeField(null=True, blank=True)
    chaud_participants = EncryptedTextField(blank=True, default="")
    chaud_appreciation = EncryptedTextField(blank=True, default="")
    chaud_observations = EncryptedTextField(blank=True, default="")
    vecu_equipe = EncryptedTextField(blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["crise", "institution", "environment"], name="retex_unique")]


class ReleveCellule(EnvironmentScopedModel):
    """La relève de la cellule (23/11/2026) : l'état passé à l'équipe suivante (instantané chiffré
    des chiffres, décisions récentes, actions ouvertes, alertes), les points de vigilance, et la
    reprise signée par un autre compte que le rédacteur."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="releves_cellule")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="releves_cellule")
    redigee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="releves_redigees")
    redigee_le = models.DateTimeField(auto_now_add=True)
    instantane = EncryptedJSONField(default=dict, blank=True)
    points_vigilance = EncryptedTextField(blank=True, default="")
    reprise_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="releves_reprises")
    reprise_le = models.DateTimeField(null=True, blank=True)
    #: Relève d'un seul poste (29/11/2026) ; vide = relève de toute la cellule.
    poste = models.CharField(max_length=12, choices=PosteCellule.choices, blank=True, default="")

    class Meta:
        ordering = ["-redigee_le"]


class EtatCellule(EnvironmentScopedModel):
    """La posture de la cellule d'une institution sur une crise, et qui dirige les opérations
    (29/11/2026). Une par crise et par institution : sur une crise à plusieurs communes, chacune
    tient sa posture. Postures non numérotées, comme celles d'ORSEC (G1 § 2.2.2) ; vocabulaire du
    guide PCS 2024 (pré-alerte, activation, post-urgence)."""

    class Posture(models.TextChoices):
        VIGILANCE = "VIGILANCE", "Vigilance (pré-alerte)"
        ACTIVE = "ACTIVE", "Plan communal de sauvegarde activé"
        POST_URGENCE = "POST_URGENCE", "Post-urgence (retour à la normale)"

    class Dos(models.TextChoices):
        MAIRE = "MAIRE", "Le maire"
        PREFET = "PREFET", "Le préfet"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="etats_cellule")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="etats_cellule")
    posture = models.CharField(max_length=12, choices=Posture.choices, default=Posture.ACTIVE)
    posture_depuis = models.DateTimeField(default=timezone.now)
    #: Première activation du plan sur cette crise : vaut exercice quinquennal (CSI D731-13).
    active_le = models.DateTimeField(null=True, blank=True)
    dos = models.CharField(max_length=6, choices=Dos.choices, default=Dos.MAIRE)
    dos_depuis = models.DateTimeField(null=True, blank=True)
    #: Information de la préfecture de l'activation du plan (CGCT L2212-4).
    prefecture_informee_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["crise", "institution", "environment"], name="etat_cellule_unique")]


class TenuePoste(EnvironmentScopedModel):
    """Qui tient quel poste de la cellule (29/11/2026). N à N : une personne peut tenir les trois
    postes, plusieurs personnes le même. `fin` vide = tenue en cours."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="tenues_poste")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="tenues_poste")
    poste = models.CharField(max_length=12, choices=PosteCellule.choices)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tenues_poste")
    debut = models.DateTimeField(default=timezone.now)
    fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["debut"]
        indexes = [models.Index(fields=["crise", "institution", "fin"], name="tenue_poste_idx")]


class RecueilFaits(EnvironmentScopedModel):
    """Une fiche de recueil des faits à l'alerte (instruction Justice, annexe 1) : qui appelle,
    quoi, qui, quand, où, comment, mesures prises, premiers impacts, présents sur place, et les
    sources et incertitudes. Tout chiffré (29/11/2026)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="recueils_faits")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="recueils_faits")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    appel_le = models.DateTimeField(null=True, blank=True)
    appelant = EncryptedTextField(blank=True, default="")
    fonction_appelant = EncryptedTextField(blank=True, default="")
    quoi = EncryptedTextField(blank=True, default="")
    qui = EncryptedTextField(blank=True, default="")
    quand = EncryptedTextField(blank=True, default="")
    ou = EncryptedTextField(blank=True, default="")
    comment = EncryptedTextField(blank=True, default="")
    mesures_prises = EncryptedTextField(blank=True, default="")
    impact_humain = EncryptedTextField(blank=True, default="")
    impact_activites = EncryptedTextField(blank=True, default="")
    impact_image = EncryptedTextField(blank=True, default="")
    presents_internes = EncryptedTextField(blank=True, default="")
    presents_externes = EncryptedTextField(blank=True, default="")
    sources_incertitudes = EncryptedTextField(blank=True, default="")

    class Meta:
        ordering = ["-cree_le"]


class MesureRetex(EnvironmentScopedModel):
    """Une mesure du plan d'action issu du RETEX à froid (guide PCS 2024 fiche 30 : qui, quel
    délai ; instruction Justice § 4.6 : immédiate, corrective, à étudier). Cochée « intégrée au
    plan », elle laisse une ligne au tableau des mises à jour du PCS (29/11/2026)."""

    class Nature(models.TextChoices):
        IMMEDIATE = "IMMEDIATE", "Mesure immédiate"
        CORRECTIVE = "CORRECTIVE", "Mesure corrective"
        A_ETUDIER = "A_ETUDIER", "À étudier"

    class Statut(models.TextChoices):
        A_FAIRE = "A_FAIRE", "À faire"
        EN_COURS = "EN_COURS", "En cours"
        FAIT = "FAIT", "Fait"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="mesures_retex")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="mesures_retex")
    intitule = EncryptedTextField()
    nature = models.CharField(max_length=10, choices=Nature.choices, default=Nature.CORRECTIVE)
    responsable = EncryptedTextField(blank=True, default="")
    echeance = models.DateField(null=True, blank=True)
    statut = models.CharField(max_length=8, choices=Statut.choices, default=Statut.A_FAIRE)
    integree_au_plan_le = models.DateTimeField(null=True, blank=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["statut", "echeance", "cree_le"]


class SituationEnvisageable(EnvironmentScopedModel):
    """Le travail d'anticipation (guide des pompiers § 5.7.4.5, fonction anticipation de
    l'instruction Justice) : une situation envisageable, ses conséquences, l'idée de manœuvre
    avec ses avantages et inconvénients, les moyens nécessaires. « Retenue », elle devient une
    décision de la cellule (29/11/2026). Tout chiffré."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="situations_envisageables")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="situations_envisageables")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    situation = EncryptedTextField()
    consequences = EncryptedTextField(blank=True, default="")
    idee_manoeuvre = EncryptedTextField(blank=True, default="")
    avantages = EncryptedTextField(blank=True, default="")
    inconvenients = EncryptedTextField(blank=True, default="")
    moyens_necessaires = EncryptedTextField(blank=True, default="")
    retenue_le = models.DateTimeField(null=True, blank=True)
    decision = models.ForeignKey(DecisionCellule, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-cree_le"]


class InjectExercice(EnvironmentScopedModel):
    """Une ligne de la fiche d'animation d'un exercice (guide PCS 2024 fiche 29) : ce qu'on
    transmet aux joueurs, quand, par quel vecteur, à qui, et la réaction attendue ; puis quand
    on l'a joué et ce que l'observateur a noté. Sur une crise d'essai seulement (29/11/2026)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="injects_exercice")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="injects_exercice")
    heure_prevue = models.DateTimeField()
    vecteur = models.CharField(max_length=40, blank=True, default="")
    destinataire = EncryptedTextField(blank=True, default="")
    contenu = EncryptedTextField()
    reaction_attendue = EncryptedTextField(blank=True, default="")
    joue_le = models.DateTimeField(null=True, blank=True)
    observation = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["heure_prevue"]
