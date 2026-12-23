# Mobilisations et matériel mobilisé.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_comptes import User


# ── Mobilisation d'une association sur une crise (15/12/2026) ─────────────────────────────────

class StatutMobilisation(models.TextChoices):
    PREPARATION = "PREPARATION", "En préparation"
    PROPOSEE = "PROPOSEE", "Aide proposée"
    ACCEPTEE = "ACCEPTEE", "Aide acceptée, à valider"
    ENGAGEE = "ENGAGEE", "Engagée"
    DEMOBILISEE = "DEMOBILISEE", "Démobilisée"
    ANNULEE = "ANNULEE", "Annulée"


STATUTS_MOBILISATION_OUVERTS = (
    StatutMobilisation.PREPARATION, StatutMobilisation.PROPOSEE,
    StatutMobilisation.ACCEPTEE, StatutMobilisation.ENGAGEE,
)


class Mobilisation(EnvironmentScopedModel):
    """Une association se mobilise sur une crise, de l'appel à ses membres au retour.

    Demande de Sylvain du 15/12/2026 : « il y a telle crise, que pouvons-nous faire ? qui est
    là ? » — l'appel part (campagne de disponibilité liée à la crise), le bureau compose ses
    équipes et choisit son matériel dans le stock, se propose (implication ACTEUR, accord
    commune par commune), puis **valide la mobilisation** une fois l'aide acceptée : ordres de
    départ aux bénévoles, équipes et matériel dans le pool des régulateurs.

    Rien n'est visible côté crise avant la proposition, et rien n'est engagé avant la
    validation par le bureau : une commune qui accepte ne fait pas partir les bénévoles."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="mobilisations")
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="mobilisations")
    statut = models.CharField(max_length=12, choices=StatutMobilisation.choices,
                              default=StatutMobilisation.PREPARATION, db_index=True)
    campagne = models.ForeignKey("CampagneDisponibilite", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="mobilisations")
    implication = models.OneToOneField("ImplicationInstitution", on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="mobilisation")
    equipes = models.ManyToManyField("Team", blank=True, related_name="mobilisations")
    # Où les bénévoles se rendent : un point de la crise, sinon un lieu dit en clair.
    point_rendez_vous = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name="mobilisations")
    lieu_rendez_vous = EncryptedTextField(blank=True, default="")
    message = EncryptedTextField(blank=True, default="")
    # Hors du périmètre d'intervention de l'association, à titre exceptionnel (16/12/2026) :
    # le bureau le décide et dit pourquoi ; la commune le voit avant d'accepter.
    hors_perimetre = models.BooleanField(default=False)
    motif_hors_perimetre = EncryptedTextField(blank=True, default="")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    validee_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    validee_le = models.DateTimeField(null=True, blank=True)
    demobilisee_le = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "crise"],
                condition=models.Q(statut__in=["PREPARATION", "PROPOSEE", "ACCEPTEE", "ENGAGEE"]),
                name="une_mobilisation_ouverte_par_crise",
            ),
        ]

    def __str__(self):
        return f"Mobilisation {self.institution} — {self.crise}"


class MaterielMobilise(EnvironmentScopedModel):
    """Une ligne de matériel prise dans le stock de l'association pour une mobilisation.

    **Lié à une équipe** (`equipe` renseignée) : un véhicule, son matériel embarqué. Seuls ses
    membres l'utilisent, il suit l'équipe partout, et la mairie ne le réaffecte pas (précision
    de Sylvain du 15/12/2026). **Mis à disposition** (`equipe` vide) : la mairie l'affecte à
    une équipe ou à un point.

    Réservé dans le stock à la composition, sorti à la validation, rendu à la démobilisation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobilisation = models.ForeignKey(Mobilisation, on_delete=models.CASCADE, related_name="materiel")
    article = models.ForeignKey("ArticleStock", on_delete=models.PROTECT, related_name="mobilisations")
    depot = models.ForeignKey("DepotStock", on_delete=models.PROTECT, related_name="mobilisations")
    quantite = models.DecimalField(max_digits=12, decimal_places=3)
    equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="materiel_mobilise",
                               help_text="Renseignée : matériel lié à l'équipe, réservé à ses membres.")
    reservation = models.ForeignKey("ReservationStock", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    affecte_equipe = models.ForeignKey("Team", on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="materiel_mis_a_disposition")
    affecte_point = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="materiel_mis_a_disposition")
    sorti_le = models.DateTimeField(null=True, blank=True)
    rendu_le = models.DateTimeField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_creation"]

    @property
    def lie_a_une_equipe(self) -> bool:
        return self.equipe_id is not None
