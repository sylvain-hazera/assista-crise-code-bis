# Envois : réglages d'envoi, modèles de message, brouillons, invitations des collectivités.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.db import models
from .crypto_fields import EncryptedTextField, EncryptedEmailField, EncryptedJSONField
from .models_base import EnvironmentScopedModel, _jeton_collectivite
from .models_comptes import User
from .models_institutions import Institution


class ConfigurationEnvoiInstitution(EnvironmentScopedModel):
    """Identifiants d'envoi (email, SMS) propres à une institution en marque blanche.

    Lève la limite inscrite dans `core/branding.py` depuis l'origine : « compte SMTP unique
    Assista-Crise en v1, `reply_to` est le seul levier de personnalisation de l'adresse ». Une
    institution qui fournit sa clé Brevo envoie depuis SA propre adresse, et Assista-Crise
    n'apparaît plus dans le message.

    **Modèle séparé d'`Institution`, et c'est une décision.** Les champs de marque blanche
    (`nom_affichage`, couleurs, `logo`) vivent sur `Institution` dans un bloc qui porte en
    commentaire « en clair : informations publiques » — y mêler des secrets casserait cette
    invariante et l'hypothèse du prochain lecteur. Surtout, `InstitutionSerializer` est servi
    largement et lu par beaucoup de rôles : un modèle à part garantit que la clé ne voyage
    jamais par défaut. Le projet a déjà payé cette leçon — cinq endpoints livraient des secrets
    mesh en clair à tout compte connecté, d'où `EstComptePont`.

    Les clés sont **chiffrées au repos** (règle du projet : on ne stocke rien en clair) et
    **jamais relues par l'API** : le sérialiseur n'expose que « configurée / non configurée ».
    Une clé perdue se régénère chez le fournisseur, ce qui est plus sûr que de pouvoir la
    relire depuis l'application."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.OneToOneField(
        "Institution", on_delete=models.CASCADE, related_name="configuration_envoi",
    )

    # ── Email (Brevo) ────────────────────────────────────────────────────────
    brevo_actif = models.BooleanField(
        default=False,
        help_text="Faux = les emails de cette institution partent du SMTP Assista-Crise, "
                   "avec le texte de l'institution (signature, Reply-To).",
    )
    brevo_cle_api = EncryptedTextField(
        blank=True,
        help_text="Clé API Brevo (commence par « xkeysib- »). Jamais relue par l'API.",
    )
    brevo_expediteur_email = EncryptedEmailField(
        blank=True,
        help_text="Adresse expéditrice. Doit être un « sender » VÉRIFIÉ dans le compte Brevo, "
                   "sinon l'API refuse l'envoi.",
    )
    brevo_expediteur_nom = models.CharField(
        max_length=70, blank=True,
        help_text="Nom affiché de l'expéditeur. Vide = nom_affichage de l'institution. "
                   "70 caractères maximum (limite Brevo).",
    )

    # Relecture avant envoi : quand un membre de l'institution déclenche un message vers un
    # TIERS, le message est capturé en brouillon au lieu de partir, et l'interface ouvre une
    # fenêtre de relecture (voir core/brouillons_envoi.py). N'affecte jamais les messages qu'une
    # personne s'envoie à elle-même en s'inscrivant, ni ceux sans humain derrière.
    relecture_avant_envoi = models.BooleanField(
        default=False,
        help_text="Ouvre une fenêtre de relecture quand un membre écrit à un tiers au nom de "
                   "l'institution. L'action, elle, a déjà eu lieu : un brouillon jamais relu "
                   "part automatiquement au bout de 24 h.",
    )

    # ── SMS ──────────────────────────────────────────────────────────────────
    # `fournisseur_sms` est une chaîne et non un choix figé : le registre des fournisseurs
    # vit dans core/envoi_sms.py, et ajouter un opérateur ne doit pas demander une migration.
    fournisseur_sms = models.CharField(
        max_length=30, blank=True,
        help_text="Identifiant du fournisseur SMS (voir core/envoi_sms.py). Vide = aucun "
                   "envoi de SMS pour cette institution.",
    )
    sms_cle_api = EncryptedTextField(blank=True, help_text="Jamais relue par l'API.")
    # IntraMuros : chaque collectivité a SA clé (elle a son propre espace chez IntraMuros).
    # La clé se range ici, chiffrée ; l'envoi lui-même attend la documentation de leur API
    # (voir core/alerte_population.py, canal INTRAMUROS).
    intramuros_cle_api = EncryptedTextField(blank=True, default="", help_text="Jamais relue par l'API.")
    sms_expediteur = models.CharField(
        max_length=30, blank=True,
        help_text="Nom ou numéro d'expéditeur présenté au destinataire, selon ce que le "
                   "fournisseur autorise.",
    )

    # ── Crédits Brevo ────────────────────────────────────────────────────────────────────
    # Relevés depuis `GET /v3/account` (voir core/credits_brevo.py). L'API rend le RESTANT,
    # pas le quota : `*_reference` garde le plus haut niveau vu sur la période, ce qui permet
    # d'afficher une jauge sans demander à l'utilisateur de recopier son contrat.
    brevo_credits_email = models.IntegerField(null=True, blank=True)
    brevo_credits_email_reference = models.IntegerField(null=True, blank=True)
    brevo_credits_sms = models.IntegerField(null=True, blank=True)
    brevo_periode_fin = models.DateField(null=True, blank=True)
    brevo_credits_releves_le = models.DateTimeField(null=True, blank=True)
    #: En dessous de ce nombre de crédits restants, on prévient. Un nombre et non un
    #: pourcentage : « il reste 500 emails » se comprend sans calcul, et c'est ce qui dit si
    #: l'on peut encore écrire à tous ses bénévoles.
    brevo_seuil_alerte_email = models.PositiveIntegerField(default=1000)
    brevo_seuil_alerte_sms = models.PositiveIntegerField(default=50)
    # ── Tarifs déclarés, pour chiffrer une campagne avant de l'envoyer ───────────────────
    # En CENTIMES, pour ne pas traîner des flottants sur de l'argent. Déclarés par
    # l'institution : ils dépendent de son contrat, que nous ne connaissons pas. Zéro = non
    # renseigné, et l'écran dit alors « coût inconnu » plutôt que « gratuit » — annoncer la
    # gratuité à tort ferait partir un SMS à quatre cents personnes sans y penser.
    cout_unitaire_email = models.PositiveIntegerField(
        default=0, help_text="Coût d'un email, en centimes. 0 = non renseigné.")
    cout_unitaire_sms = models.PositiveIntegerField(
        default=0, help_text="Coût d'un SMS Brevo, en centimes. 0 = non renseigné.")
    cout_unitaire_sms_mobimel = models.PositiveIntegerField(
        default=0, help_text="Coût d'un SMS Mobimel, en centimes. 0 = non renseigné.")

    #: Qui gère le compte Brevo et doit être prévenu — souvent pas celui qui envoie. Adresse
    #: de fonction ; écrite par le bureau, jamais devinée.
    brevo_admin_email = EncryptedEmailField(blank=True)
    #: Dernière alerte envoyée, et à quel niveau : sans cette mémoire, chaque envoi sous le
    #: seuil renverrait un message, et l'alerte deviendrait le bruit qu'on apprend à ignorer.
    brevo_alerte_envoyee_le = models.DateTimeField(null=True, blank=True)
    brevo_alerte_niveau = models.CharField(max_length=10, blank=True, default="")

    # Dernier résultat observé, posé par les fonctions d'envoi. Sert à l'écran de configuration :
    # une clé acceptée à la saisie peut être révoquée ensuite, et sans cette trace personne ne
    # le verrait avant qu'un destinataire ne signale l'absence de message.
    dernier_envoi_email_le = models.DateTimeField(null=True, blank=True)
    derniere_erreur_email = EncryptedTextField(blank=True)
    dernier_envoi_sms_le = models.DateTimeField(null=True, blank=True)
    derniere_erreur_sms = EncryptedTextField(blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    @property
    def email_configure(self):
        """Prêt à envoyer : actif, une clé ET une adresse. Les trois, parce qu'un des trois
        manquant produit un refus de Brevo et non un envoi dégradé."""
        return bool(self.brevo_actif and self.brevo_cle_api and self.brevo_expediteur_email)

    @property
    def sms_configure(self):
        return bool(self.fournisseur_sms and self.cle_sms_effective)

    @property
    def cle_sms_effective(self):
        """La clé à présenter au fournisseur SMS.

        Brevo sert emails et SMS avec UNE clé : la redemander dans un second champ ferait
        saisir deux fois le même secret, et le jour où elle est régénérée on n'en mettrait à
        jour qu'un. Avec Brevo, le champ SMS vide veut donc dire « la même »."""
        if self.sms_cle_api:
            return self.sms_cle_api
        if self.fournisseur_sms == "BREVO":
            return self.brevo_cle_api
        return ""

    def __str__(self):
        return f"Configuration d'envoi de {self.institution.nom}"


class ModeleMessage(EnvironmentScopedModel):
    """Texte d'un message réécrit par une institution (voir core/modeles_messages.py).

    Une ligne par (institution, clé de modèle) : absente = le texte par défaut du catalogue
    s'applique. C'est ce qui fait que RIEN ne change pour une institution qui ne personnalise
    pas — et qu'ajouter un modèle au catalogue n'oblige personne à le réécrire.

    `cle` est une chaîne et non un choix figé : le catalogue vit dans le code, et y ajouter un
    message ne doit pas demander une migration."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="modeles_messages",
    )

    cle = models.CharField(max_length=60)

    # Vide = garder le défaut du catalogue pour ce champ seulement. Une institution qui veut
    # changer le corps sans toucher au sujet ne doit pas avoir à recopier le sujet.
    sujet = EncryptedTextField(blank=True)
    corps = EncryptedTextField(blank=True)

    actif = models.BooleanField(
        default=True,
        help_text="Faux = revenir au texte par défaut sans perdre la version réécrite.",
    )

    modifie_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="modeles_messages_modifies",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['institution', 'cle'],
                                    name='unique_modele_message_institution_cle'),
        ]

    def __str__(self):
        return f"Modèle « {self.cle} » de {self.institution.nom}"


class BrouillonEnvoi(EnvironmentScopedModel):
    """Message capturé en attente de relecture (voir core/brouillons_envoi.py).

    **Les liens magiques y sont masqués.** `corps` contient `[LIEN_1]`, `[LIEN_2]`… et
    `liens_masques` porte la correspondance vers les vraies URL, **chiffrée** : ce sont des
    porteurs d'identité, et le client ne doit jamais les voir. Le relecteur n'est pas forcément
    le titulaire du compte concerné — cas réel, un administrateur qui déclenche une
    réinitialisation de mot de passe pour quelqu'un d'autre.

    L'action qui a produit ce message a DÉJÀ eu lieu : seul le message attend. D'où le délai
    au-delà duquel il part quand même."""

    class Canal(models.TextChoices):
        EMAIL = "EMAIL", "Email"
        SMS = "SMS", "SMS"

    class Statut(models.TextChoices):
        A_RELIRE = "A_RELIRE", "À relire"
        ENVOYE = "ENVOYE", "Envoyé"
        ABANDONNE = "ABANDONNE", "Abandonné"
        # Parti au-delà du délai sans avoir été relu : distinct d'ENVOYE pour qu'on puisse
        # mesurer si la relecture sert vraiment ou si elle est systématiquement oubliée.
        EXPEDIE_SANS_RELECTURE = "EXPEDIE_AUTO", "Expédié sans relecture (délai dépassé)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="brouillons_envoi",
    )
    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="brouillons_envoi_crees",
    )

    canal = models.CharField(max_length=6, choices=Canal.choices, default=Canal.EMAIL)
    statut = models.CharField(max_length=14, choices=Statut.choices, default=Statut.A_RELIRE)

    # Chiffrés : un message peut contenir un nom, une adresse, un motif de refus.
    sujet = EncryptedTextField(blank=True)
    corps = EncryptedTextField()
    # Liste d'adresses. Chiffrée pour la même raison que les autres adresses du projet.
    destinataires = EncryptedJSONField(default=list)
    reply_to = EncryptedTextField(blank=True)

    # JSON {placeholder: url}. JAMAIS servi par l'API — voir le sérialiseur.
    liens_masques = EncryptedTextField(blank=True)

    # LOT : messages produits par la MÊME action et identiques à leurs valeurs près.
    #
    # Un import de 200 bénévoles produit 200 messages qui ne diffèrent que par un nom et un
    # lien. Faire relire 200 fois le même texte n'est pas une relecture, c'est une corvée que
    # personne ne fera — et une relecture que personne ne fait est pire qu'une absence de
    # relecture, parce qu'elle donne l'illusion d'un contrôle. On n'en montre donc qu'un, sous
    # sa forme générique, et le valider envoie tout le lot (demande du 11/11/2026).
    lot = models.UUIDField(
        null=True, blank=True, db_index=True,
        help_text="Partagé par les messages d'une même action ayant le même texte générique. "
                   "Nul = message unique, relu seul.",
    )

    # {PRENOM: …, NOM: …, EMAIL: …} pour CE destinataire. `corps` est stocké sous sa forme
    # GÉNÉRIQUE ; ces valeurs y sont réinjectées au seul moment de l'envoi, comme les liens.
    # Chiffré : ce sont des données personnelles.
    valeurs = EncryptedJSONField(default=dict, blank=True)

    # Ce que le relecteur a changé, si quelque chose : utile pour savoir si les modèles par
    # défaut sont bons, ou systématiquement réécrits au même endroit.
    modifie_par_relecteur = models.BooleanField(default=False)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_traitement = models.DateTimeField(null=True, blank=True)
    traite_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="brouillons_envoi_traites",
    )
    erreur = EncryptedTextField(blank=True)

    class Meta:
        ordering = ["-date_creation"]
        indexes = [models.Index(fields=["statut", "date_creation"])]

    def __str__(self):
        return f"[{self.statut}] {self.canal} — {self.sujet[:40]}"


class ConnecteurSMTP(EnvironmentScopedModel):
    """Une messagerie SMTP propre à une institution (22/11/2026) : « Messagerie du CD33 »,
    serveur de l'association… pour envoyer depuis SON adresse, à côté de Brevo
    (`ConfigurationEnvoiInstitution`) et du SMTP de la plateforme. Choisi au moment d'envoyer
    (campagne d'invitation des collectivités : core/envoi_connecteurs.py).

    Identifiant et mot de passe **chiffrés, jamais relus par l'API** (comme la clé Brevo).
    Réservé au bureau de l'institution et à l'administrateur."""

    class Chiffrement(models.TextChoices):
        STARTTLS = "STARTTLS", "STARTTLS (port 587)"
        SSL = "SSL", "SSL/TLS (port 465)"
        AUCUN = "AUCUN", "Aucun (déconseillé)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="connecteurs_smtp")
    nom = models.CharField(max_length=120)
    hote = models.CharField(max_length=255)
    port = models.PositiveIntegerField(default=587)
    chiffrement = models.CharField(max_length=10, choices=Chiffrement.choices, default=Chiffrement.STARTTLS)
    identifiant = EncryptedTextField(blank=True, default="")
    mot_de_passe = EncryptedTextField(blank=True, default="")
    expediteur_email = EncryptedEmailField()
    expediteur_nom = models.CharField(max_length=120, blank=True, default="")
    actif = models.BooleanField(default=True)
    dernier_succes = models.DateTimeField(null=True, blank=True)
    dernier_echec = models.DateTimeField(null=True, blank=True)
    dernier_echec_motif = models.CharField(max_length=300, blank=True, default="")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]


class CampagneInvitation(EnvironmentScopedModel):
    """Un envoi groupé « Rejoindre votre collectivité », préparé dans la fenêtre de rédaction
    (22/11/2026) : le texte relu, le connecteur choisi, et ce qui en est sorti."""

    class Statut(models.TextChoices):
        EN_COURS = "EN_COURS", "En cours"
        TERMINEE = "TERMINEE", "Terminée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delegation = models.ForeignKey("DelegationGestion", on_delete=models.CASCADE, related_name="campagnes_invitation")
    connecteur = models.CharField(max_length=80)
    connecteur_libelle = models.CharField(max_length=255, blank=True, default="")
    sujet = EncryptedTextField()
    corps = EncryptedTextField()
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_fin = models.DateTimeField(null=True, blank=True)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.EN_COURS)
    prevues = models.PositiveIntegerField(default=0)
    envoyees = models.PositiveIntegerField(default=0)
    echecs = models.PositiveIntegerField(default=0)
    sans_adresse = models.PositiveIntegerField(default=0)
    deja_membres = models.PositiveIntegerField(default=0)
    #: Collectivité et motif de chaque échec : chiffré, il peut citer une adresse.
    erreurs = EncryptedJSONField(default=list, blank=True)

    class Meta:
        ordering = ["-date_creation"]


class InvitationCollectivite(EnvironmentScopedModel):
    """« Rejoindre votre collectivité » (21/11/2026) : l'AASC qui exploite la plateforme pour le
    département invite une mairie ou une intercommunalité, déjà créée par l'amorçage, à ouvrir
    ses comptes puis à compléter ce qui prépare la gestion de crise.

    Envoyée à l'adresse officielle (Annuaire de l'administration). Le lien sert à plusieurs
    personnes de la collectivité, borné (`MAX_COMPTES`) et daté (30 jours) ; chaque compte créé
    est signalé à l'adresse officielle, pour qu'un lien transféré à tort se voie."""

    MAX_COMPTES = 5

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="invitations_collectivite")
    delegation = models.ForeignKey("DelegationGestion", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="invitations_collectivite")
    jeton = EncryptedTextField(max_length=64, default=_jeton_collectivite, editable=False)
    jeton_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    email = EncryptedEmailField(null=True, blank=True)
    invite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_envoi = models.DateTimeField(auto_now_add=True)
    date_relance = models.DateTimeField(null=True, blank=True)
    date_expiration = models.DateField()
    comptes_crees = models.PositiveSmallIntegerField(default=0)
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["-date_envoi"]

    @property
    def utilisable(self):
        from django.utils import timezone
        return (self.actif and self.date_expiration >= timezone.localdate()
                and self.comptes_crees < self.MAX_COMPTES and self.institution.actif)
