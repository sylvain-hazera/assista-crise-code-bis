# Application mobile : appareils et notifications.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_comptes import User
from .models_benevoles import CampagneDisponibilite


# ═══════════════════════════════════════════════════════════════════════════════════════════
# APPLICATION MOBILE : APPAREILS ET NOTIFICATIONS
# ═══════════════════════════════════════════════════════════════════════════════════════════
#
# Demande de Sylvain du 14/11/2026 : que la messagerie de l'application devienne un moyen de
# mobiliser, « avec un feedback de qui a eu la notif, vu, lu, répondu (une réponse négative est
# une réponse) ».
#
# Ce que les autres canaux ne savent pas dire : un email parti n'est pas un email lu, un SMS
# remis n'est pas un SMS compris. L'application, elle, sait à chaque étape où en est la
# personne — et c'est ce qui permet de relancer par SMS, payant, les seuls que l'application
# n'a pas atteints.


class PlateformeMobile(models.TextChoices):
    ANDROID = "ANDROID", "Android"
    IOS = "IOS", "iPhone"
    # L'application installée depuis le navigateur (PWA, DOSSIER-PWA-INTERVENANTS.md).
    WEB = "WEB", "Application web"


class AppareilMobile(models.Model):
    """Un téléphone sur lequel une personne a ouvert l'application.

    Sert à une seule question : « l'application peut-elle joindre cette personne ? ». Sans
    cette table, le canal « Application » d'une campagne annoncerait une portée inventée —
    exactement le piège que `canaux_campagne` refuse pour Matrix.

    Aucun identifiant matériel : `installation` est tiré au hasard par l'application à son
    premier lancement, et disparaît avec elle. Pas scopé par environnement : c'est le compte
    qui est joignable, pas ses données.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="appareils_mobiles",
    )
    installation = models.CharField(max_length=64, unique=True)
    plateforme = models.CharField(
        max_length=10, choices=PlateformeMobile.choices, default=PlateformeMobile.ANDROID,
    )
    version = models.CharField(max_length=20, blank=True)
    #: La personne a-t-elle laissé le système afficher nos notifications ? Refusé, le message
    #: attend dans l'application qu'elle l'ouvre : « reçu » ne voudra pas dire « prévenu ».
    notifications_autorisees = models.BooleanField(default=True)
    #: Application web seulement : l'abonnement aux notifications poussées que le navigateur a
    #: donné (adresse chez Apple, Google ou Mozilla, et clés de chiffrement), en JSON. Donnée
    #: personnelle : chiffrée. Jamais cherchée en SQL : on la lit par l'appareil.
    abonnement_push = EncryptedTextField(blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)
    dernier_contact = models.DateTimeField(default=timezone.now)
    #: Coffre de la collectivité (04/12/2026, core/coffre_collectivite.py). Tablette déclarée
    #: perdue : le serveur lui répond « effacer » au prochain contact ; la ligne n'est plus
    #: supprimée à la déconnexion, sinon l'ordre se perdrait avec elle.
    perdu_le = models.DateTimeField(null=True, blank=True)
    perdu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: La tablette a confirmé l'effacement de son coffre.
    coffre_efface_le = models.DateTimeField(null=True, blank=True)
    #: Dernier coffre servi (contenu ou « inchangé ») : la page des tablettes en déduit
    #: l'échéance de péremption.
    coffre_synchro_le = models.DateTimeField(null=True, blank=True)
    #: Quelle application s'est présentée (05/12/2026) : « assista-crise.pilotage »,
    #: « reserve-resilience.intervenant », « web.terrain »… Vide avant l'APK 0.48.3. Sans elle, la
    #: page des tablettes mêlait l'APK pilotage, l'APK intervenant du même téléphone et les
    #: navigateurs d'essai.
    application = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        ordering = ["-dernier_contact"]

    def __str__(self):
        return f"{self.utilisateur_id} — {self.plateforme} {self.version}"


class GenreNotification(models.TextChoices):
    CAMPAGNE = "CAMPAGNE", "Demande de disponibilités"
    AFFECTATION = "AFFECTATION", "Tour de garde"
    JUSTIFICATIF = "JUSTIFICATIF", "Justificatif"
    INFORMATION = "INFORMATION", "Information"


class NotificationApplication(EnvironmentScopedModel):
    """Un message adressé à UNE personne dans l'application, et ce qu'il est devenu.

    Quatre étapes datées, dans l'ordre où elles arrivent :

    | Étape | Ce qu'elle atteste |
    |---|---|
    | `date_remise` | le téléphone l'a reçu et a affiché la notification du système |
    | `date_vue` | la personne a ouvert l'application et l'a eu sous les yeux, dans la liste |
    | `date_lue` | elle l'a ouvert |
    | `date_reponse` | elle a répondu — oui OU non (`CibleCampagne` porte le contenu) |

    Chacune n'est écrite qu'une fois : la première remise est la vraie, et réécrire la date
    à chaque relecture ferait croire qu'un message vieux de trois jours vient d'arriver.

    Titre et corps sont chiffrés : ils reprennent le texte d'une campagne, qui décrit une
    situation opérationnelle parfois avant qu'elle soit publique.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="notifications_application",
    )
    genre = models.CharField(max_length=15, choices=GenreNotification.choices)
    titre = EncryptedTextField()
    corps = EncryptedTextField(blank=True)
    urgent = models.BooleanField(default=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="notifications_application",
    )
    campagne = models.ForeignKey(
        CampagneDisponibilite, on_delete=models.CASCADE, null=True, blank=True,
        related_name="notifications_application",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    date_remise = models.DateTimeField(null=True, blank=True)
    date_vue = models.DateTimeField(null=True, blank=True)
    date_lue = models.DateTimeField(null=True, blank=True)
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        indexes = [
            models.Index(fields=["utilisateur", "-date_creation"],
                         name="ix_notif_app_utilisateur"),
        ]

    def __str__(self):
        return f"{self.genre} → {self.utilisateur_id} ({timezone.localtime(self.date_creation):%d/%m %H:%M})"
