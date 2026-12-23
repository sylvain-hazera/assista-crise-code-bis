# Journaux : main courante et notifications.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.utils import timezone
from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .models_base import EnvironmentScopedModel
from .models_comptes import User
from .models_crises import Crisis
from .models_dossiers import Dossier
from .models_institutions import Institution


class Notification(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="notifications"
    )

    dossier = models.ForeignKey(
        Dossier,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    # Crise ciblée par la notification, pour y naviguer au clic.
    crise = models.ForeignKey(
        Crisis,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    titre = EncryptedTextField(
        max_length=255
    )

    message = EncryptedTextField()

    # ── La fiche derrière le résumé ─────────────────────────────────────────────────────
    # Ajouté le 12/11/2026 : « le régulateur en voit un résumé, clique dessus, et ouvre la
    # fiche de la notification avec qui, quand, quoi, comment ».
    #
    # Une notification tenait jusqu'ici en un titre et un paragraphe, et le clic emmenait au
    # mieux sur une crise — à charge pour le lecteur de retrouver de quoi on lui parlait.
    # `details` porte les faits sous forme de couples libellé/valeur, affichés tels quels :
    # c'est la forme qui convient à toutes les notifications sans en figer aucune.
    #
    # ⚠ `details` N'EST PAS CHIFFRÉ. On n'y met donc que ce qui peut être lu en clair dans la
    # base : des noms d'institutions, des dates, des libellés de besoin. Jamais le nom, le
    # téléphone ou l'adresse d'une personne — ces informations vivent dans leur modèle, et la
    # fiche renvoie vers lui par `lien`.
    details = EncryptedJSONField(
        default=list, blank=True,
        help_text="Liste de {\"libelle\": ..., \"valeur\": ...} affichée dans la fiche. "
                   "Aucune donnée personnelle : ce champ n'est pas chiffré.",
    )

    #: Route de l'application à ouvrir depuis la fiche (ex: « /admin/crises?id=… »). Relative,
    #: jamais une URL absolue : une notification ne doit pas pouvoir emmener hors du site.
    lien = models.CharField(max_length=500, blank=True, default="")

    #: Intitulé du bouton qui suit `lien` — « Ouvrir la crise », « Voir la demande ». Sans
    #: lui, le bouton dirait « Ouvrir » sans dire quoi.
    lien_libelle = models.CharField(max_length=80, blank=True, default="")

    lu = models.BooleanField(
        default=False
    )

    date_creation = models.DateTimeField(
        auto_now_add=True
    )


class AuditAction(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    code = models.CharField(
        max_length=100,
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

    def __str__(self):
        return self.libelle

class AuditLog(EnvironmentScopedModel):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    date_action = models.DateTimeField(
        auto_now_add=True
    )

    utilisateur = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    adresse_ip = models.GenericIPAddressField(
        null=True,
        blank=True
    )

    user_agent = EncryptedTextField(
        blank=True,
        null=True
    )

    action = models.ForeignKey(
        AuditAction,
        on_delete=models.PROTECT,
        related_name="logs"
    )


    objet_type = models.CharField(
        max_length=100
    )

    objet_id = models.UUIDField(
        null=True,
        blank=True
    )

    crise = models.ForeignKey(
        Crisis,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )

    ancien_etat = EncryptedJSONField(
        null=True,
        blank=True
    )

    nouvel_etat = EncryptedJSONField(
        null=True,
        blank=True
    )

    commentaire = EncryptedTextField(
        blank=True,
        null=True
    )

    succes = models.BooleanField(
        default=True
    )

    couleur = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    icone = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    # ── Traçabilité des consultations (21/10/2026, voir core/tracabilite.py) ───────────────
    # Retrouver, à partir d'une fiche, qui l'a vue, quand et comment : les champs ci-dessous
    # sont remplis par AuditTraceMiddleware d'après la réponse elle-même.

    class Exposition(models.TextChoices):
        FICHE = "FICHE", "Fiche ouverte"
        LISTE = "LISTE", "Liste (avec coordonnées)"
        LISTE_SANS_COORDONNEES = "LISTE_SANS_COORDONNEES", "Liste (sans coordonnées)"
        EXPORT = "EXPORT", "Export"

    class Perimetre(models.TextChoices):
        CRISE = "CRISE", "Crise"
        MULTI = "MULTI", "Plusieurs crises"
        GENERAL = "GENERAL", "Fonctionnement général"

    # Identifiants des fiches renvoyées par la requête (toutes celles d'une liste, la fiche
    # seule, ou celles d'un export) : « qui a vu cette fiche » = objets_ids @> [id]. Une seule
    # ligne par requête, même pour une liste de plusieurs milliers de fiches.
    objets_ids = ArrayField(models.UUIDField(), null=True, blank=True)
    exposition = models.CharField(max_length=24, choices=Exposition.choices, null=True, blank=True)
    # Rattachement : une crise (champ `crise`), plusieurs, ou le fonctionnement général.
    # Null = non déterminable (historique antérieur au 21/10/2026, lectures de listes surtout).
    perimetre = models.CharField(max_length=10, choices=Perimetre.choices, null=True, blank=True)
    # Ponts radio, satellites, automates (voir tracabilite.est_compte_systeme) : posé à
    # l'écriture pour que la case « Masquer les comptes système » reste servie par un index.
    compte_systeme = models.BooleanField(default=False)
    # Termes et filtres de recherche de la requête (sans secrets ni pagination).
    recherche = EncryptedJSONField(null=True, blank=True)

    class Meta:

        ordering = [
            "-date_action"
        ]

        # Table la plus volumineuse du projet (2,5 M de lignes / 570 Mo au 21/10/2026, alimentée
        # à chaque requête /api/ par AuditTraceMiddleware) : sans index, TOUTE lecture de la main
        # courante faisait un parcours complet de la table (523 Mo lus par affichage de page,
        # mesuré), ce qui écrasait au passage le cache disque de toute l'application.
        # `environment` en tête (et pas seulement `-date_action`) : la zone DEMO ne pèse que
        # 0,2 % des lignes, sans elle un affichage en DEMO parcourrait tout l'index avant de
        # trouver ses 4 000 lignes. Un index par colonne filtrable de la page Main courante,
        # toujours terminé par `-date_action` qui est le tri imposé (voir Meta.ordering) :
        # Postgres sert alors filtre + tri + LIMIT par le seul index.
        indexes = [
            models.Index(fields=["environment", "-date_action"], name="auditlog_env_date_idx"),
            models.Index(fields=["environment", "action", "-date_action"], name="auditlog_env_action_idx"),
            models.Index(fields=["environment", "utilisateur", "-date_action"], name="auditlog_env_user_idx"),
            models.Index(fields=["environment", "institution", "-date_action"], name="auditlog_env_inst_idx"),
            # Sert deux usages : l'historique d'une fiche précise (?objet_type=&objet_id=, le
            # widget présent sur de nombreux écrans — 550 ms de parcours complet avant) et, par
            # son seul préfixe objet_type, le filtre « Type d'objet » de la main courante.
            models.Index(fields=["objet_type", "objet_id", "environment", "-date_action"], name="auditlog_objet_idx"),
            # Traçabilité des consultations (migration 0210) : « qui a vu cette fiche »,
            # filtres crise / périmètre / adresse IP (plages comprises : Postgres sert
            # `adresse_ip <<= réseau` par cet index), case « Masquer les comptes système » et
            # recherche dans les termes cherchés -- ces deux derniers en index partiels, qui ne
            # contiennent que les lignes concernées.
            GinIndex(fields=["objets_ids"], name="auditlog_objets_gin"),
            # « Qui a vu cette fiche » cherche objet_id OU objets_ids : sans index sur objet_id
            # seul (auditlog_objet_idx commence par objet_type), Postgres parcourait toute la
            # table -- 1,3 s pour une fiche rarement vue, 0,3 ms avec (mesuré le 21/10/2026).
            models.Index(fields=["objet_id"], name="auditlog_objet_id_idx"),
            models.Index(fields=["environment", "crise", "-date_action"], name="auditlog_env_crise_idx"),
            models.Index(fields=["environment", "perimetre", "-date_action"], name="auditlog_env_perim_idx"),
            models.Index(fields=["environment", "adresse_ip", "-date_action"], name="auditlog_env_ip_idx"),
            models.Index(fields=["environment", "-date_action"], name="auditlog_humains_idx",
                         condition=models.Q(compte_systeme=False)),
            models.Index(fields=["environment", "-date_action"], name="auditlog_recherche_idx",
                         condition=models.Q(recherche__isnull=False)),
        ]

    def __str__(self):

        return (
            f"{timezone.localtime(self.date_action):%d/%m/%Y %H:%M:%S} - "
            f"{self.action}"
        )
