# Territoire : communes, départements, adresses, zones, carrés de secours.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel


class Commune(models.Model):
    """Référentiel des communes (code INSEE) : nom, centroïde, codes administratifs, risques.
    Partagé PROD/DEMO."""

    code = models.CharField(max_length=10, primary_key=True)
    nom = models.CharField(max_length=255, null=True, blank=True)
    centre_latitude = models.FloatField(null=True, blank=True)
    centre_longitude = models.FloatField(null=True, blank=True)
    # Chargés en masse par import_communes : scoping par secteur sans jointure géographique.
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    epci_code = models.CharField(max_length=10, null=True, blank=True, db_index=True)
    region_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    population = models.PositiveIntegerField(null=True, blank=True)
    #: Nouvelle-Calédonie (19/12/2026) : aire coutumière principale de la commune (voir
    #: core/territoires.py). En Nouvelle-Calédonie, epci_code porte la province (« NC-PS »).
    aire_coutumiere = models.CharField(max_length=40, blank=True, default="")
    # Risques Géorisques de la commune, alimentés par geo_lookup.commune_risques (diagnostic
    # PCS/DICRIM).
    risques_territoire = models.JSONField(default=list, blank=True)
    date_maj = models.DateTimeField(auto_now=True)
    # Posé à chaque tentative de résolution, réussie ou non (geo_lookup.RETRY_COOLDOWN) : évite de
    # rappeler l'API externe à chaque lecture pour un code introuvable.
    derniere_tentative = models.DateTimeField(null=True, blank=True)
    # Cooldown distinct : Géorisques est un service séparé de geo.api.gouv.fr.
    derniere_tentative_risques = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.nom or self.code


class PointCommune(models.Model):
    """Cache du reverse-géocodage point GPS -> commune, arrondi à 4 décimales (~11 m)."""

    lat = models.FloatField()
    lon = models.FloatField()
    commune = models.ForeignKey(Commune, on_delete=models.CASCADE, null=True, blank=True, related_name="points")
    date_maj = models.DateTimeField(auto_now=True)
    # Voir Commune.derniere_tentative — même logique de cooldown pour un point sans résultat.
    derniere_tentative = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lat", "lon"], name="uq_point_commune"),
        ]

    def __str__(self) -> str:
        return f"({self.lat}, {self.lon}) -> {self.commune_id or '?'}"


class AdresseBAN(models.Model):
    """Une adresse de la Base Adresse Nationale, copiée en local pour les communes qui nous
    concernent (core/referentiel_adresses.py) : territoire des institutions communales et
    intercommunales, communes des crises ouvertes. Donnée publique partagée PROD/DEMO, non
    chiffrée : c'est le LIEN entre une personne et une adresse qui est chiffré, ailleurs.

    Une adresse disparue du fichier national est marquée `retiree_le`, jamais effacée : les
    fiches et les habitations qui y renvoient par `ban_id` restent valables."""

    ban_id = models.CharField(max_length=64, primary_key=True, help_text="Clé d'interopérabilité de la BAN.")
    commune_code = models.CharField(max_length=10, db_index=True)
    commune_nom = models.CharField(max_length=100, blank=True, default="")
    code_postal = models.CharField(max_length=5, blank=True, default="")
    numero = models.CharField(max_length=10, blank=True, default="")
    suffixe = models.CharField(max_length=10, blank=True, default="")
    voie = models.CharField(max_length=200, blank=True, default="")
    lieu_dit = models.CharField(max_length=200, blank=True, default="")
    location = gis_models.PointField(srid=4326)
    type_position = models.CharField(max_length=30, blank=True, default="",
                                     help_text="entrée, bâtiment, segment, parcelle… (BAN).")
    parcelles = models.CharField(max_length=300, blank=True, default="", help_text="Parcelles cadastrales, séparées par |.")
    retiree_le = models.DateTimeField(null=True, blank=True, db_index=True)
    modifie_le = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["commune_code", "retiree_le"])]

    @property
    def libelle(self):
        """« 12 bis Rue des Pins, Lieu-dit, 33680 Le Porge »."""
        debut = " ".join(p for p in (self.numero, self.suffixe, self.voie) if p)
        lieu = self.lieu_dit if self.lieu_dit and self.lieu_dit != self.voie else ""
        fin = " ".join(p for p in (self.code_postal, self.commune_nom) if p)
        return ", ".join(p for p in (debut, lieu, fin) if p)

    def __str__(self):
        return self.libelle


class Departement(models.Model):
    """Table de référence des départements et de leurs départements limitrophes (18/12/2026),
    corrigeable dans l'admin Django. Sert aux alertes des départements voisins."""
    code = models.CharField(max_length=3, primary_key=True)
    nom = models.CharField(max_length=80)
    limitrophes = models.ManyToManyField("self", symmetrical=True, blank=True)
    #: Code INSEE de la région (18/12/2026) : choisit les passerelles radio des alertes.
    region_code = models.CharField(max_length=3, blank=True, default="")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.nom} ({self.code})"


# Collectivités territoriales au sens strict (pas les services de l'État de même niveau) :
# Zone « Mon territoire » automatique et accès aux fonctions PCS/PICS.
TYPES_COLLECTIVITE_TERRITORIALE = {"MAIRIE", "EPCI", "CG", "CR", "PROVINCE"}


def _assurer_zone_mon_territoire(institution) -> None:
    """Crée ou met à jour la Zone « Mon territoire » d'une collectivité ; n'échoue jamais (une
    panne réseau ne bloque pas l'enregistrement de l'institution)."""
    from .geo_lookup import communes_de_secteur
    try:
        niveau = institution.secteur_niveau_effectif
        if niveau == "commune":
            communes = [institution.commune_code] if institution.commune_code else []
        else:
            code = {
                "epci": institution.epci_code,
                "departement": institution.departement_code,
                "region": institution.region_code,
            }.get(niveau)
            communes = communes_de_secteur(niveau, code) if code else []
        zone, created = Zone.objects.get_or_create(
            institution=institution, nom="Mon territoire",
            defaults={"communes": communes, "environment": institution.environment},
        )
        if not created and zone.communes != communes:
            zone.communes = communes
            zone.save(update_fields=["communes"])
    except Exception:
        pass


class Zone(EnvironmentScopedModel):
    """Zone nommée d'une institution, réutilisable par équipes, points et plans."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution",
        on_delete=models.PROTECT,
        related_name="zones",
    )

    nom = models.CharField(max_length=255)

    description = EncryptedTextField(blank=True, null=True)

    communes = models.JSONField(
        default=list, blank=True,
        help_text="Liste de codes commune INSEE (ex: ['38185']).",
    )

    zone_precise = gis_models.PolygonField(
        srid=4326, null=True, blank=True,
        help_text="Zone dessinée à la main, plus précise que la liste de communes.",
    )

    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class CarreSecours(EnvironmentScopedModel):
    """Un carré du carroyage des sapeurs-pompiers, importé du fichier que le SDIS fournit
    (guide PCS 2024 annexe 8 : la cartographie opérationnelle doit reprendre ce carroyage). Rien
    n'est calculé ici : chaque SDIS a le sien (29/11/2026)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="carres_secours")
    nom = models.CharField(max_length=40)
    contour = gis_models.MultiPolygonField(srid=4326)
    date_import = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
