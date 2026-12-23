# Comptes : utilisateur, second facteur, freins de connexion, revue des droits.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField, blind_index
from .models_base import secure_user_photo_path, UserRole, EnvironmentScopedModel


class UserManager(DjangoUserManager):
    """email est chiffré : la connexion résout l'utilisateur par email_bidx."""

    def get_by_natural_key(self, username):
        return self.get(email_bidx=blind_index(username))


class User(AbstractUser):
    """Modèle utilisateur personnalisé"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone_number = EncryptedTextField(null=True, blank=True)
    photo = models.ImageField(upload_to=secure_user_photo_path, max_length=255, null=True, blank=True, validators=[validate_image_file])
    type = models.CharField(
        max_length=20,
        choices=UserRole.choices,
        default=UserRole.SIMPLE_USER,
    )
    demo_role = models.CharField(
        max_length=20,
        choices=UserRole.choices,
        null=True, blank=True,
        help_text="Rôle appliqué en zone de démonstration. Null = aucun accès à la démo. "
                   "Réglé manuellement par un administrateur, jamais hérité de `type`.",
    )

    # Compte de service d'un pont radio (meshcore-bridge / meshtastic-bridge). Seuls ces
    # comptes, les comptes de service de satellite et les administrateurs réels peuvent lire
    # les endpoints qui exposent un SECRET en clair : mot de passe MQTT, clé privée X25519,
    # PSK de canal (voir core/permissions.py:EstComptePont). Avant le 07/11/2026, « authentifié »
    # suffisait : n'importe quel citoyen inscrit pouvait lire ces secrets.
    #
    # Se pose à la main, une fois, et jamais depuis l'API :
    #     manage.py marquer_compte_pont <email>
    compte_service_pont = models.BooleanField(
        default=False,
        help_text="Compte de service d'un pont radio : autorisé à lire les secrets mesh "
                   "(mot de passe MQTT, clés). À poser avec manage.py marquer_compte_pont.",
    )
    # Compte utilisé par un PROGRAMME et non par une personne (pont Matrix, script…), quand il
    # n'est ni un pont radio (`compte_service_pont`) ni le compte de service d'un satellite.
    # Une machine n'a pas de téléphone : elle n'est jamais tenue d'avoir un second facteur
    # (voir core/second_facteur.py). Sans ce marquage, un compte de service doté d'un rôle
    # serait pris pour un compte à pouvoir et cesserait de se connecter au bout de quinze jours.
    # N'ouvre AUCUN droit. Se pose à la main, jamais depuis l'API :
    #     manage.py marquer_compte_machine <email>
    compte_machine = models.BooleanField(
        default=False,
        help_text="Compte utilisé par un programme : dispensé de second facteur. "
                   "À poser avec manage.py marquer_compte_machine.",
    )
    postal_code = EncryptedTextField(null=True, blank=True)
    enabled = models.BooleanField(default=True)

    # Date limite pour activer le second facteur (code à usage unique). Posée la première fois
    # que le compte est reconnu « à pouvoir » sans second facteur, à J+15 (décision de Sylvain du
    # 15/11/2026) : jusque-là le site rappelle, après il n'ouvre plus de session sans
    # activation. Voir `core/second_facteur.py`. Vide = jamais concerné jusqu'ici.
    second_facteur_exige_le = models.DateTimeField(null=True, blank=True, editable=False)

    # Renseignements institutionnels de l'inscription, appliqués seulement après confirmation de
    # l'email.
    pending_institution_name = EncryptedTextField(max_length=255, null=True, blank=True)
    pending_institution_type = models.CharField(max_length=100, null=True, blank=True)
    pending_commune_name = EncryptedTextField(max_length=255, null=True, blank=True)
    pending_commune_code = models.CharField(max_length=20, null=True, blank=True)
    # L'association CHOISIE dans l'annuaire à l'inscription (Secours organisés › AASC, 14/12/2026) :
    # rattachement exact à l'approbation, sans dépendre d'un nom tapé.
    pending_institution_id = models.UUIDField(null=True, blank=True)

    # ── CE CHAMP N'EST PAS L'APPARTENANCE ────────────────────────────────────────────────
    #
    # « Dans quelle institution est cette personne » a deux réponses en base, et une seule fait
    # autorité : `ContactInstitution`, qui est une table de LIAISON — autant de lignes que
    # d'appartenances. Quelqu'un peut être à la fois agent d'une mairie et adhérent d'une
    # association, et c'est le cas courant, pas l'exception (8 comptes sur 54 en novembre 2026).
    #
    # Ce champ-ci est le **contexte actif** : l'institution pour laquelle la personne travaille
    # EN CE MOMENT. Il pilote la « Vue Ma Collectivité », le périmètre territorial
    # (`core/zone_scoping.py`) et le branding des emails. Il est posé au premier rattachement
    # (`ContactInstitution.save`, qui ne le détourne jamais s'il est déjà rempli) et se change
    # explicitement — voir `core/institution_courante.py` et
    # `POST /api/me/institution-active/`.
    #
    # **Ne jamais lire ce champ pour répondre « est-il membre de X ? »** : interroger
    # `ContactInstitution`. Un compte multi-appartenance n'aurait ici que l'une de ses
    # institutions, et laquelle dépendrait de l'ordre de ses inscriptions.
    institution = models.ForeignKey(
        "Institution",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="utilisateurs",
        help_text="Institution ACTIVE (contexte de travail), pas la liste des appartenances : "
                  "celle-ci vit dans ContactInstitution.",
    )

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    # Chiffré ; l'unicité porte sur email_bidx.
    email = EncryptedEmailField()
    # Chiffrés aussi (18/11/2026, « tout doit être chiffré en base ») : l'identifiant reçoit le
    # plus souvent l'adresse elle-même, il annulait le chiffrement de `email`. Plus d'unicité
    # sur l'identifiant : la connexion et l'unicité passent par email_bidx. Les recherches par
    # nom se font en Python, après déchiffrement (décision du 06/10/2026).
    username = EncryptedTextField(max_length=150, blank=True, default="")
    first_name = EncryptedTextField(max_length=150, blank=True, default="")
    last_name = EncryptedTextField(max_length=150, blank=True, default="")
    # Index aveugle de email (unique), rempli par save(). Migrations 0182 (remplissage) et 0183
    # (contrainte).
    email_bidx = models.CharField(max_length=64, unique=True, editable=False, db_index=True)

    affected_crisis = models.ForeignKey(
        "Crisis",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="victims"
    )
    viewed_requests = models.ManyToManyField(
        "Request",
        blank=True,
        related_name="viewing_users"
    )

    viewed_informations = models.ManyToManyField(
        "Information",
        blank=True,
        related_name="viewing_users"
    )

    viewed_offers = models.ManyToManyField(
        "Offer",
        blank=True,
        related_name="viewing_users"
    )

    validator = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="validated_users"
    )

    # Candidature à la réserve d'une institution en marque blanche (résolue depuis le Host,
    # core/branding.py), vérifiée par son responsable (UserViewSet.verifier_reserve).
    souhaite_rejoindre_reserve = models.BooleanField(default=False)
    reserve_verifiee = models.BooleanField(default=False)
    reserve_institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="candidats_reserve",
    )

    # Engagement au secret professionnel sur le registre communal des personnes vulnérables
    # (art. R. 121-7 du CASF : les personnes qui traitent ces données y sont tenues). Porté par
    # le compte et non par l'habilitation, parce que l'engagement suit la PERSONNE : un agent
    # habilité sur deux communes, ou une association délégataire qui n'a pas d'habilitation
    # nominative, le signent une fois pour toutes. La version stockée permet de redemander la
    # signature si le texte change -- un engagement pris sur un autre texte n'engage à rien.
    engagement_secret_registre_le = models.DateTimeField(null=True, blank=True)
    engagement_secret_registre_version = models.CharField(max_length=20, blank=True, default="")

    def save(self, *args, **kwargs):
        self.email_bidx = blind_index(self.email)
        # Numéro enregistré en E.164 (« +262692123456 »), quelle que soit la façon dont il a
        # été saisi : c'est la seule écriture que tous les fournisseurs de SMS acceptent, et
        # la seule qui dise de quel PAYS il s'agit (voir core/telephone.py). Posé ici et non
        # dans les sérialiseurs, pour couvrir aussi les imports de fichiers et les scripts.
        # Un numéro illisible est conservé TEL QUEL : l'écraser ferait perdre le seul moyen
        # de joindre quelqu'un.
        if self.phone_number:
            from .telephone import indicatif_selon, normaliser

            # Un numéro local à six chiffres d'une personne d'une structure calédonienne (ou
            # d'un code postal 988xx) devient +687 (19/12/2026).
            institution = getattr(self, "institution", None) if self.institution_id else None
            indicatif = indicatif_selon(getattr(institution, "departement_code", None),
                                        getattr(institution, "commune_code", None), self.postal_code)
            self.phone_number = normaliser(self.phone_number, indicatif) or self.phone_number
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.username


# ── Protection de la connexion (15/11/2026) ───────────────────────────────────────────────────
#
# Trois tables, toutes locales à la machine : aucune n'est synchronisée vers ou depuis un
# satellite (décision de Sylvain : pas de code à usage unique sur un satellite coupé d'Internet,
# donc aucun secret n'y est copié). Logique dans `core/second_facteur.py` et
# `core/frein_connexion.py`.

class SecondFacteur(models.Model):
    """Le secret du code à usage unique (TOTP, RFC 6238) d'un compte.

    `confirme_le` vide = préparé mais pas encore actif : le titulaire a vu le secret, il n'a pas
    encore prouvé que son application d'authentification le connaît. Tant que c'est le cas, la
    connexion ne demande aucun code."""
    utilisateur = models.OneToOneField(User, on_delete=models.CASCADE, related_name="second_facteur")
    # Chiffré au repos : qui lit la base ne doit pas pouvoir fabriquer des codes.
    secret = EncryptedTextField()
    cree_le = models.DateTimeField(auto_now_add=True)
    confirme_le = models.DateTimeField(null=True, blank=True)
    # Dernier pas de 30 s accepté : un code n'est jamais accepté deux fois, même dans sa
    # fenêtre de validité (quelqu'un qui le lit par-dessus l'épaule ne peut pas le rejouer).
    dernier_pas = models.BigIntegerField(default=0)

    # D'où vient le code (15/11/2026, demande de Sylvain) : d'une application d'authentification
    # sur le téléphone, ou d'un e-mail envoyé par le central à chaque connexion. En mode
    # e-mail il n'y a pas de secret : `secret` est vide, et le code du moment est ci-dessous.
    MODE_APPLICATION = "APPLICATION"
    MODE_EMAIL = "EMAIL"
    mode = models.CharField(
        max_length=12, default=MODE_APPLICATION,
        choices=[(MODE_APPLICATION, "Application d'authentification"), (MODE_EMAIL, "Code par e-mail")],
    )
    # Le code envoyé par e-mail : son empreinte seulement, cinq minutes, cinq essais, une fois.
    code_mail_empreinte = models.CharField(max_length=64, blank=True, default="")
    code_mail_expire_le = models.DateTimeField(null=True, blank=True)
    code_mail_essais = models.PositiveSmallIntegerField(default=0)
    code_mail_envoye_le = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Second facteur de {self.utilisateur_id} ({'actif' if self.confirme_le else 'en préparation'})"


class CodeSecours(models.Model):
    """Un code de secours à usage unique, pour qui a perdu son téléphone.

    Seule son empreinte est gardée (HMAC avec la clé du serveur) : le code n'est montré qu'une
    fois, à sa création."""
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="codes_secours")
    empreinte = models.CharField(max_length=64, db_index=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    utilise_le = models.DateTimeField(null=True, blank=True)


class FreinConnexion(models.Model):
    """Le compteur d'échecs d'une étape de connexion pour un compte.

    `cle` est une empreinte (HMAC) de l'étape, de l'adresse saisie et, le cas échéant, de
    l'appareil : ni l'adresse ni l'appareil ne sont lisibles ici, et une adresse qui ne
    correspond à aucun compte a son compteur comme les autres — sans quoi le frein dirait qui
    est inscrit."""
    cle = models.CharField(max_length=64, unique=True)
    echecs = models.PositiveIntegerField(default=0)
    dernier_echec = models.DateTimeField(null=True, blank=True)
    bloque_jusqua = models.DateTimeField(null=True, blank=True)


class CompteurInscription(models.Model):
    """Les compteurs de la création de compte (voir core/defi_inscription.py) : inscriptions
    venues d'une même adresse dans l'heure, défis déjà utilisés, niveau imposé à la main.

    `cle` est une empreinte (HMAC) : ni l'adresse IP ni la signature du navigateur ne sont
    lisibles ici. Chaque ligne porte son échéance et s'efface d'elle-même."""
    cle = models.CharField(max_length=64, unique=True)
    nombre = models.PositiveIntegerField(default=0)
    expire_le = models.DateTimeField(db_index=True)


class AppareilConnu(models.Model):
    """Un appareil (navigateur, téléphone) depuis lequel ce compte s'est déjà connecté.

    Sert à une chose : un appareil connu a son propre compteur d'échecs. Sans cela, quiconque
    connaît l'adresse d'un maire pourrait, en ratant exprès des connexions, l'empêcher d'entrer
    en pleine crise. Un appareil connu ne dispense de rien d'autre : ni du mot de passe, ni du
    code."""
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="appareils_connus")
    # Empreinte du jeton que garde l'appareil ; le jeton lui-même n'est jamais stocké.
    empreinte = models.CharField(max_length=64)
    libelle = EncryptedTextField(blank=True, default="")
    cree_le = models.DateTimeField(auto_now_add=True)
    dernier_usage = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["utilisateur", "empreinte"], name="uq_appareil_connu"),
        ]


class RevueDroits(EnvironmentScopedModel):
    """Une décision de revue des droits sur la fiche de contact d'une personne dans une
    institution (23/11/2026, core/revue_droits.py) : confirmé, ou tel droit retiré.

    La revue périodique (tous les six mois) se lit sur la date de la dernière décision de
    chaque contact. Le commentaire est chiffré comme tout ce qui est saisi."""

    class Decision(models.TextChoices):
        CONFIRME = "CONFIRME", "Droits confirmés"
        BUREAU_RETIRE = "BUREAU_RETIRE", "Retiré du bureau"
        ROLE_RETIRE = "ROLE_RETIRE", "Rôle opérationnel retiré"
        CONTACT_DESACTIVE = "CONTACT_DESACTIVE", "Retiré de l'institution"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contact = models.ForeignKey("ContactInstitution", on_delete=models.CASCADE, related_name="revues_droits")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="revues_droits")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="revues_droits_subies")
    revu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="revues_droits_faites")
    revu_le = models.DateTimeField(auto_now_add=True)
    decision = models.CharField(max_length=20, choices=Decision.choices)
    #: Pour ROLE_RETIRE : le code du rôle retiré (pas une donnée personnelle).
    detail = models.CharField(max_length=40, blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")

    class Meta:
        ordering = ["-revu_le"]
        indexes = [models.Index(fields=["institution", "revu_le"])]
