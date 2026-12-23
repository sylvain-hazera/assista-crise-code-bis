# MeshCore : compagnons, nœuds, messages, canaux, tâches d'administration, observateurs.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import datetime
import hashlib
import uuid
from django.contrib.gis.db import models as gis_models
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_mesh_commun import (
    DirectionMessageMesh,
    StatutMessageMesh,
    ProtocoleMesh,
    SourceLiaisonMeshtastic,
    StatutTacheAdminMeshtastic,
)


class MeshCoreConnexionType(models.TextChoices):
    TCP = "TCP", "TCP (réseau)"
    SERIE = "SERIE", "Série (USB)"
    BLE = "BLE", "Bluetooth (BLE)"
    # Radio tenue par un NAVIGATEUR (relais navigateur, core/relais_navigateur.py), branchée sur
    # le poste de quelqu'un. Aucun pont ne doit essayer de l'ouvrir : elle n'est pas sur sa
    # machine. Le transport réel (USB, Bluetooth) est porté par la session, pas ici — la même
    # radio peut être relayée en USB aujourd'hui et en Bluetooth demain.
    NAVIGATEUR = "NAVIGATEUR", "Relayée par un navigateur"


class CompagnonMeshCore(EnvironmentScopedModel):
    """Companion MeshCore servant de passerelle, piloté par meshcore-bridge (pas un nœud
    personnel : voir NoeudMeshUtilisateur). principal = utilisé par défaut pour les envois."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="compagnons_meshcore",
    )

    nom = models.CharField(max_length=100)

    connexion_type = models.CharField(max_length=10, choices=MeshCoreConnexionType.choices)

    # Un seul groupe de champs est renseigné selon connexion_type.
    tcp_host = models.CharField(max_length=255, null=True, blank=True)
    tcp_port = models.PositiveIntegerField(null=True, blank=True, default=5000)
    serie_device = models.CharField(max_length=255, null=True, blank=True, help_text="ex: /dev/ttyUSB0")
    ble_adresse = models.CharField(max_length=64, null=True, blank=True)

    pubkey_hex = models.CharField(
        max_length=64, null=True, blank=True,
        help_text="Renseigné par le service-pont après la première connexion réussie.",
    )

    # Position saisie à la main : carte, et choix futur du companion le plus proche.
    location = gis_models.PointField(srid=4326, null=True, blank=True)

    principal = models.BooleanField(default=False)
    actif = models.BooleanField(default=True)

    # Étiquette régionale communautaire (ex. « fr-naq »), sans existence dans le protocole ;
    # utilisée par core.routage_mesh.
    region_tag = models.CharField(max_length=20, blank=True)

    derniere_connexion = models.DateTimeField(null=True, blank=True)
    dernier_etat = models.CharField(
        max_length=20, null=True, blank=True,
        help_text="Rapporté par le service-pont : CONNECTE / DECONNECTE / ERREUR.",
    )
    derniere_erreur = models.TextField(null=True, blank=True)

    # Batterie du companion (valeur brute du firmware, unité non confirmée, probablement mV).
    derniere_batterie_niveau = models.PositiveIntegerField(null=True, blank=True)
    derniere_batterie_date = models.DateTimeField(null=True, blank=True)

    #: La radio a refusé l'émission brute (`CMD_SEND_RAW_PACKET`, firmware avant v1.16) : ses
    #: messages de canal repassent par un emplacement installé (03/12/2026, core/emission_meshcore.py).
    brut_refuse = models.BooleanField(default=False)

    #: Tenue par un satellite (18/12/2026) : un nœud TCP n'accepte qu'un client. Le satellite du
    #: site s'y connecte ; le central (meshcore-bridge/superviseur.py) s'abstient tant que ce
    #: satellite donne signe de vie, et la reprend s'il se tait (SATELLITE_MUET_APRES).
    satellite = models.ForeignKey("Satellite", on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="compagnons_meshcore_tenus")

    SATELLITE_MUET_APRES = datetime.timedelta(minutes=5)

    @staticmethod
    def tenue_par_un_satellite_vivant(compagnon, maintenant=None):
        satellite = compagnon.satellite if compagnon.satellite_id else None
        if satellite is None or satellite.statut_enrolement != "APPROUVE" or satellite.dernier_contact is None:
            return False
        return (maintenant or timezone.now()) - satellite.dernier_contact <= CompagnonMeshCore.SATELLITE_MUET_APRES

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.nom} ({self.connexion_type})"


class NoeudMeshUtilisateur(EnvironmentScopedModel):
    """Associe la clé publique d'un nœud de terrain à un compte, pour identifier l'expéditeur."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    utilisateur = models.ForeignKey("User", on_delete=models.CASCADE, related_name="noeuds_meshcore")

    pubkey_hex = models.CharField(max_length=64, unique=True)

    nom_noeud = EncryptedTextField(max_length=100, blank=True)

    actif = models.BooleanField(default=True)

    #: Preuve de détention (22/12/2026, core/preuve_noeud.py) : tant qu'elle manque, la
    #: déclaration identifie l'expéditeur mais n'ouvre aucun droit sur le domaine radio.
    prouve_le = models.DateTimeField(null=True, blank=True)
    methode_preuve = models.CharField(max_length=12, blank=True, default="")

    date_association = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.utilisateur.email} — {self.pubkey_hex[:12]}…"


class AlerteMeshSOS(EnvironmentScopedModel):
    """Message mesh entrant suspecté d'urgence (mot-clé SOS ou canal d'urgence). Ne crée jamais
    de demande automatiquement : notifie les administrateurs pour vérification humaine."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    protocole = models.CharField(max_length=10, choices=ProtocoleMesh.choices)

    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="alertes_sos_mesh",
    )

    # Vide pour un message privé (DM) -- un canal seulement.
    canal_nom = models.CharField(max_length=100, null=True, blank=True)

    # Clé d'anti-rafale (pas une FK : l'expéditeur n'est pas toujours connu).
    expediteur_identifiant = EncryptedTextField(max_length=64, null=True, blank=True)
    # Chiffrés : un message peut contenir nom, position ou blessure.
    expediteur_nom = EncryptedTextField(max_length=100, blank=True)
    contenu = EncryptedTextField()
    mot_cle_detecte = models.CharField(max_length=50)

    notification_envoyee = models.BooleanField(default=False)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"SOS mesh « {self.mot_cle_detecte} » ({self.protocole}, {timezone.localtime(self.date_creation):%d/%m %H:%M})"


class MessageMeshLog(EnvironmentScopedModel):
    """Journal des DM MeshCore (cloisonnement par equipe)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(CompagnonMeshCore, on_delete=models.CASCADE, related_name="messages")

    direction = models.CharField(max_length=10, choices=DirectionMessageMesh.choices)

    contact_pubkey_hex = models.CharField(
        max_length=64,
        help_text="Clé publique du correspondant (émetteur si entrant, destinataire si sortant).",
    )

    expediteur = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_meshcore_envoyes",
        help_text="Résolu via NoeudMeshUtilisateur quand connu.",
    )

    # Équipe de l'expéditeur figée à la réception : seuls son leader et son régulateur voient le
    # message.
    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_meshcore",
    )

    contenu = EncryptedTextField()

    statut = models.CharField(max_length=12, choices=StatutMessageMesh.choices, default=StatutMessageMesh.EN_ATTENTE)

    erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_envoi = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"[{self.direction}] {self.contact_pubkey_hex[:12]}… — {self.statut}"


class TypeCommandeMeshCore(models.TextChoices):
    ADVERT = "ADVERT", "Advert (annonce de présence)"
    FLOOD_ADVERT = "FLOOD_ADVERT", "Flood advert (annonce propagée)"


class StatutCommandeMeshCore(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    EXECUTEE = "EXECUTEE", "Exécutée"
    ECHEC = "ECHEC", "Échec"


class CommandeMeshCore(EnvironmentScopedModel):
    """Commande pour le companion du pont (ex. annonce), relevée périodiquement par le pont. Ne
    pilote pas un relais distant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    compagnon = models.ForeignKey(CompagnonMeshCore, on_delete=models.CASCADE, related_name="commandes")
    type_commande = models.CharField(max_length=20, choices=TypeCommandeMeshCore.choices)
    statut = models.CharField(max_length=12, choices=StatutCommandeMeshCore.choices, default=StatutCommandeMeshCore.EN_ATTENTE)
    erreur = models.TextField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_execution = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.get_type_commande_display()} — {self.compagnon.nom} ({self.statut})"


class StatutTraceroute(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente d'exécution"
    TERMINE = "TERMINE", "Terminé"
    ECHEC = "ECHEC", "Échec ou sans réponse"


class TracerouteMeshCore(EnvironmentScopedModel):
    """Traceroute MeshCore en diffusion : répéteurs traversés et SNR par saut. Chaque ligne est
    un instantané."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(CompagnonMeshCore, on_delete=models.CASCADE, related_name="traceroutes")

    # tag est un entier 32 bits non signé : dépasse PositiveIntegerField.
    tag = models.PositiveBigIntegerField(null=True, blank=True)

    statut = models.CharField(max_length=10, choices=StatutTraceroute.choices, default=StatutTraceroute.EN_ATTENTE)

    # [{"hash": "..", "snr": float}, ..., {"snr": float}] -- le dernier élément (sans "hash")
    # est la réception par notre propre companion, voir parsePacketPayload/TRACE_DATA côté lib.
    chemin = models.JSONField(null=True, blank=True)

    erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_reponse = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Traceroute {self.compagnon_id} ({self.statut})"


class RelaisMeshCore(EnvironmentScopedModel):
    """Répéteur MeshCore, importé automatiquement par synchroniser_contacts (par pubkey_hex) ou
    saisi à la main."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="relais_meshcore",
    )

    nom = models.CharField(max_length=100)

    location = gis_models.PointField(srid=4326, null=True, blank=True)

    # Unique : l'import automatique fait un get_or_create par pubkey_hex.
    pubkey_hex = models.CharField(max_length=64, null=True, blank=True, unique=True)

    actif = models.BooleanField(default=True)

    commentaire = EncryptedTextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nom


class CanalMeshCore(EnvironmentScopedModel):
    """Canal MeshCore (clé partagée), pour la coordination, jamais pour du contenu sensible.
    equipe en fait le canal privé d'une équipe (clé distribuée par DM). Le slot qu'il occupe sur
    chaque companion du pont est dans ProvisionCanalMeshCore ; chaque membre configure le sien."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="canaux_meshcore",
    )

    crise = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="canaux_meshcore",
    )

    equipe = models.OneToOneField(
        "Team", on_delete=models.CASCADE, null=True, blank=True, related_name="canal_meshcore",
    )

    nom = models.CharField(max_length=100)

    # Clé de 16 octets, jamais renvoyée par l'API (write_only).
    cle_partagee_hex = EncryptedTextField(max_length=64, null=True, blank=True)

    actif = models.BooleanField(default=True)

    #: Canal d'équipe (25/11/2026, voir core/radio_equipe.py) : `personnalise` = nom choisi par
    #: l'équipe (sinon il suit l'indicatif) ; `cle_fournie` = clé de la structure (jamais
    #: régénérée par la plateforme) ; `sur_passerelle` = installé dans un emplacement des radios
    #: des passerelles. Un canal d'équipe par défaut vit sur les radios des membres seulement :
    #: les passerelles le lisent en décodage logiciel, sans y consacrer d'emplacement.
    personnalise = models.BooleanField(default=False)
    cle_fournie = models.BooleanField(default=False)
    sur_passerelle = models.BooleanField(default=False)
    #: Repris d'une passerelle de l'institution : rendu à l'entité (pas supprimé) si l'équipe
    #: revient au canal par défaut.
    repris = models.BooleanField(default=False)

    date_creation = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def derive_cle_publique(nom: str) -> str:
        """Clé d'un canal public « #nom » : sha256(nom)[:16], comme le firmware."""
        return hashlib.sha256(nom.encode("utf-8")).hexdigest()[:32]

    # Clé du canal « Public » préconfiguré (slot 0) sur tout appareil MeshCore, publiée par le
    # projet : permet de le reconnaître automatiquement.
    SECRET_PUBLIC_PAR_DEFAUT = "8b3387e9c5cdea6ac9e5edbaa115cd72"

    @staticmethod
    def chan_hash_pour_secret(secret_hex: str) -> str:
        """chan_hash annoncé sur l'air pour un secret : sha256(secret)[0]."""
        return hashlib.sha256(bytes.fromhex(secret_hex)).hexdigest()[:2]

    def __str__(self):
        return self.nom


class ProvisionCanalMeshCore(models.Model):
    """Slot occupé par un canal sur UN companion (set_channel fait par son pont). Une ligne par
    (canal, companion) : le même canal a en général un slot différent sur chaque radio.

    Remplace les champs uniques CanalMeshCore.compagnon/canal_idx (22/10/2026) : avec deux
    companions (Bureau sur .114, satellite de la Loire), chaque pont voyait le canal noté sur
    l'autre radio, le réinstallait sur la sienne et s'en déclarait propriétaire -- environ 200
    réinstallations par heure et par radio depuis le 20/10, et des messages envoyés avec le slot
    de l'autre radio, donc sur le mauvais canal."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    canal = models.ForeignKey("CanalMeshCore", on_delete=models.CASCADE, related_name="provisions")
    compagnon = models.ForeignKey("CompagnonMeshCore", on_delete=models.CASCADE, related_name="provisions_canaux")
    canal_idx = models.PositiveSmallIntegerField()

    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['canal', 'compagnon'], name='provision_canal_compagnon_unique'),
            models.UniqueConstraint(fields=['compagnon', 'canal_idx'], name='provision_slot_compagnon_unique'),
        ]

    def __str__(self):
        return f"{self.canal_id} sur le slot {self.canal_idx} de {self.compagnon_id}"


class RoleCompteMqtt(models.TextChoices):
    """Les droits viennent du rôle, jamais d'une saisie libre : un champ « topic » libre dans
    l'interface permettrait de s'accorder `#` en lecture, donc de lire tout le trafic."""
    RADIO = "RADIO", "Passerelle ou pont radio (lecture/écriture sur sa racine)"
    SUPERVISION = "SUPERVISION", "Supervision (statistiques du broker seulement)"


class CompteMqtt(models.Model):
    """Compte du broker MQTT, administrable depuis l'interface web.

    Volontairement PAS `EnvironmentScopedModel` (comme ProvisionCanalMeshCore) : il n'y a qu'un
    broker par machine, un compte n'a pas de version de démonstration.

    Django est la source de vérité ; il réécrit `password_file` et `acl_file` à chaque
    changement, et le broker les relit (voir core/mqtt_comptes.py pour le pourquoi et le format).
    Les comptes d'infrastructure amorcés par le conteneur depuis ses secrets (exporter, pont)
    sont repris ici au premier rendu, sinon la réécriture les supprimerait.

    `mot_de_passe` est conservé chiffré au repos : il faut pouvoir le réafficher pour configurer
    un nœud radio sur place, des mois après sa création -- une passerelle est un boîtier sur un
    toit, pas un compte qu'on recrée d'un clic."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Jamais renvoyé par l'API en écriture seule : voir CompteMqttSerializer.
    nom = models.CharField(max_length=63, unique=True)
    role = models.CharField(max_length=12, choices=RoleCompteMqtt.choices, default=RoleCompteMqtt.RADIO)
    # Doit correspondre à `CompagnonMeshtastic.topic_racine` du companion concerné : une racine
    # qui ne correspond pas coupe le flux sans aucun message d'erreur.
    racine_topic = models.CharField(max_length=100, default="msh/EU_868")
    mot_de_passe = EncryptedTextField(max_length=128)
    description = models.CharField(max_length=200, blank=True)
    # Un compte d'infrastructure (exporter, pont) ne doit pas pouvoir être supprimé depuis le
    # web : l'exporteur de supervision et le pont en dépendent.
    infrastructure = models.BooleanField(default=False)
    actif = models.BooleanField(default=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-infrastructure', 'nom']

    def __str__(self):
        return f"{self.nom} ({self.get_role_display()})"


class CanalMeshCoreDetecte(EnvironmentScopedModel):
    """Canal capté sur l'air mais inconnu du companion (ancienne clé, canal tiers) : signalé en
    lecture seule. Une ligne par (compagnon, chan_hash)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(
        "CompagnonMeshCore", on_delete=models.CASCADE, related_name="canaux_detectes",
    )

    chan_hash = models.CharField(max_length=2)

    premiere_vue = models.DateTimeField(auto_now_add=True)
    derniere_vue = models.DateTimeField(auto_now=True)
    nombre_paquets = models.PositiveIntegerField(default=1)

    class Meta:
        unique_together = [('compagnon', 'chan_hash')]

    def __str__(self):
        return f"Canal détecté #{self.chan_hash} ({self.compagnon_id})"


class CanalMeshCoreObsolete(EnvironmentScopedModel):
    """Slot de canal à libérer après rotation de clé, après 48 h de grâce pour les messages en
    vol (libérer = set_channel avec un nom vide)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    canal = models.ForeignKey(
        "CanalMeshCore", on_delete=models.CASCADE, related_name="anciens_slots",
    )
    compagnon = models.ForeignKey(
        "CompagnonMeshCore", on_delete=models.CASCADE, related_name="slots_a_liberer",
    )
    canal_idx = models.PositiveSmallIntegerField()

    date_creation = models.DateTimeField(auto_now_add=True)
    supprimer_apres = models.DateTimeField()
    supprime = models.BooleanField(default=False)

    def __str__(self):
        return f"Slot {self.canal_idx} de {self.compagnon_id} à libérer après {self.supprimer_apres}"


class EmplacementCompagnonMeshCore(models.Model):
    """Ce qu'une radio de passerelle a réellement dans ses emplacements de canal (03/12/2026),
    relu par le pont à chaque session. Sert au ménage : un emplacement dont la clé ne correspond à
    aucun canal connu est un orphelin (reste d'un canal recréé ou supprimé), que le gestionnaire
    peut faire libérer. La clé elle-même n'est jamais gardée : seulement son empreinte (8 premiers
    octets du SHA-256), assez pour la reconnaître parmi les canaux connus."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    compagnon = models.ForeignKey("CompagnonMeshCore", on_delete=models.CASCADE, related_name="emplacements")
    canal_idx = models.PositiveSmallIntegerField()
    nom = models.CharField(max_length=64, blank=True)
    empreinte_cle = models.CharField(max_length=16, blank=True)
    releve_le = models.DateTimeField()
    liberation_demandee = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['compagnon', 'canal_idx'], name='emplacement_compagnon_idx_unique'),
        ]
        ordering = ['canal_idx']

    def __str__(self):
        return f"{self.compagnon_id} [{self.canal_idx}] {self.nom}"


class PlanEmplacements(models.Model):
    """Le plan d'emplacements d'une structure (03/12/2026, décision de Sylvain : « les
    emplacements doivent être au choix et en lien avec la passerelle, on doit pouvoir mapper sur
    des canaux personnalisés »).

    Par institution et par protocole :

    - `emplacements` : {rôle : numéro} pour les rôles de la plateforme (« crise », « equipe »,
      « commune ») ; un rôle absent garde l'emplacement par défaut de l'application (Meshtastic
      5/6/7, MeshCore les trois derniers) ;
    - `supplementaires` : [{libelle, emplacement, canal}] : des canaux de la structure (un canal
      repris de sa passerelle, un canal ADRASEC…) que chaque radio de membre reçoit en plus, au
      numéro choisi. `canal` est l'id d'un CanalMeshtastic / CanalMeshCore de l'institution :
      la clé reste dans le canal (chiffrée), jamais recopiée ici.

    Servi aux radios des membres par `radio_equipe.plan_urgence` ; changer le plan change sa
    version, l'application réaligne la radio et le pilotage voit qui est à jour."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="plans_emplacements")
    protocole = models.CharField(max_length=10, choices=[("MESHTASTIC", "Meshtastic"), ("MESHCORE", "MeshCore")])
    emplacements = models.JSONField(default=dict, blank=True)
    supplementaires = models.JSONField(default=list, blank=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['institution', 'protocole'], name='plan_emplacements_unique'),
        ]

    def __str__(self):
        return f"Plan {self.protocole} de {self.institution_id}"


class MessageCanalMeshCore(EnvironmentScopedModel):
    """Message posté sur un canal partagé — visibilité alignée sur le canal lui-même
    (institution/crise), pas de cloisonnement par équipe contrairement à MessageMeshLog."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    canal = models.ForeignKey(CanalMeshCore, on_delete=models.CASCADE, related_name="messages")

    direction = models.CharField(max_length=10, choices=DirectionMessageMesh.choices)

    expediteur = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_canal_meshcore_envoyes",
    )

    contact_pubkey_hex = models.CharField(max_length=64, null=True, blank=True)

    #: Radio qui doit émettre ce message (18/12/2026, alertes radio) ; vide = choix habituel.
    compagnon = models.ForeignKey("CompagnonMeshCore", on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="messages_canal_cibles")

    contenu = EncryptedTextField()

    statut = models.CharField(max_length=12, choices=StatutMessageMesh.choices, default=StatutMessageMesh.EN_ATTENTE)

    erreur = models.TextField(null=True, blank=True)

    #: L'identité radio du message (horodatage de l'émetteur + empreinte du texte, la même que les
    #: clients MeshCore utilisent pour ne l'afficher qu'une fois), passée par le pont et gardée en
    #: HMAC : un message entendu par plusieurs relais ou plusieurs radios n'est enregistré qu'une
    #: fois (24/11/2026).
    empreinte_radio = models.CharField(max_length=64, null=True, blank=True, db_index=True, editable=False)
    #: Émission brute (03/12/2026) : empreintes des paquets émis (un par morceau,
    #: `emission_meshcore.empreinte_paquet`), et l'écho de ces paquets entendu par nos passerelles
    #: ou les observateurs : première fois, plus grand nombre de sauts, préfixes des relais vus.
    empreintes_paquets = models.JSONField(default=list, blank=True)
    echo_le = models.DateTimeField(null=True, blank=True)
    echo_sauts = models.PositiveSmallIntegerField(null=True, blank=True)
    echo_relais = models.JSONField(default=list, blank=True)
    #: Qui a entendu l'écho (19/12/2026) : préfixes de clé (16 hex) de nos radios et des
    #: observateurs. Une passerelle d'alerte suivante ne réémet que si elle-même ne l'a pas entendu.
    echo_entendu_par = models.JSONField(default=list, blank=True)
    #: Région radio où émettre ce message (19/12/2026, celle du canal d'alerte) ; vide : celle que
    #: nomme le canal (#fr-naq), sinon la région par défaut.
    region_radio = models.CharField(max_length=30, blank=True, default="")
    #: Bouton « Reçu » (03/12/2026) : référence courte de chaque trame du message (4 hex de
    #: l'empreinte de `cle_radio`, calculable par tout récepteur) et accusés reçus
    #: [{nom, le}] (« ✓ R-a3f2 » sur le même canal, core/accuses_radio.py).
    references_radio = models.JSONField(default=list, blank=True)
    accuses = models.JSONField(default=list, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"[{self.canal.nom}] {self.contenu[:40]}"


class TypeContactMeshCore(models.TextChoices):
    """Miroir de AdvType côté firmware MeshCore (packets.py) — valeurs entières d'origine
    conservées en commentaire pour retrouver la correspondance."""
    INCONNU = "INCONNU", "Inconnu"          # 0x00 NONE
    COMPANION = "COMPANION", "Companion"     # 0x01 CHAT
    REPEATER = "REPEATER", "Répéteur"        # 0x02 REPEATER
    ROOM = "ROOM", "Room server"             # 0x03 ROOM
    SENSOR = "SENSOR", "Capteur"             # 0x04 SENSOR


class ContactMeshCore(EnvironmentScopedModel):
    """Contact du répertoire d'un companion, synchronisé par le pont (jamais saisi à la main)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(CompagnonMeshCore, on_delete=models.CASCADE, related_name="contacts")

    pubkey_hex = models.CharField(max_length=64)

    nom = EncryptedTextField(max_length=100, blank=True)

    type_contact = models.CharField(max_length=12, choices=TypeContactMeshCore.choices, default=TypeContactMeshCore.INCONNU)

    location = gis_models.PointField(srid=4326, null=True, blank=True)

    dernier_advert = models.DateTimeField(null=True, blank=True)

    # Nombre de sauts vers ce contact (None = aucun chemin connu, différent de 0) ; routage_mesh
    # préfère le moins de sauts.
    nombre_sauts = models.PositiveSmallIntegerField(null=True, blank=True)

    # Étiquette régionale assignée à la main, repli du routage.
    region_tag = models.CharField(max_length=20, blank=True)

    # Télémétrie relevée pendant une mission EN_COURS ; jamais effacée par une valeur absente.
    tension_batterie_v = models.FloatField(null=True, blank=True, help_text="Volts (canal LPP \"voltage\").")
    niveau_batterie_pct = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Pourcentage (canal LPP \"percentage\").")
    derniere_telemetrie = models.DateTimeField(null=True, blank=True)

    date_synchronisation = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["compagnon", "pubkey_hex"], name="uq_contact_meshcore_compagnon_pubkey"),
        ]

    def __str__(self):
        return f"{self.nom or self.pubkey_hex[:12]} ({self.type_contact})"


class TypeTacheAdminMeshCore(models.TextChoices):
    """Opérations d'administration à distance sur un répéteur MeshCore.

    Volontairement réduit, comme son équivalent Meshtastic. Ce qui en est **absent exprès** :

    - `poweroff`, `shutdown`, `start ota` : un répéteur est souvent sur un point haut, et ces
      trois-là se paient d'un déplacement ;
    - `set prv.key`, `set public.key` : elles changent l'IDENTITÉ du nœud ;
    - `password`, `set guest.password` : elles transportent un secret — et le firmware
      **réaffiche le nouveau mot de passe dans sa réponse** (`CommonCLI.cpp` l. 272 :
      « echo back just to let admin know for sure!! »).

    Trois autres sont absentes parce que **le firmware les refuse déjà à distance** (garde
    `sender_timestamp == 0`) : `erase`, `set freq` et `log`/`stats-*`. C'est ce qui rend
    MeshCore plus sûr à administrer que Meshtastic : on ne peut pas, par radio, rendre un
    répéteur définitivement sourd.

    `VERIFIER_ACCES` n'est pas une opération d'exploitation : c'est la **preuve** qu'on contrôle
    le nœud, exigée avant toute écriture (voir RattachementNoeudRadio)."""

    VERIFIER_ACCES = "VERIFIER_ACCES", "Vérifier qu'on peut administrer ce nœud"
    LIRE_STATUT = "LIRE_STATUT", "Lire le statut du répéteur"
    LIRE_VOISINS = "LIRE_VOISINS", "Lire la liste des voisins entendus"
    LIRE_REGIONS = "LIRE_REGIONS", "Lire les portées déclarées"
    LIRE_TELEMETRIE = "LIRE_TELEMETRIE", "Lire la télémétrie"
    RADIO_TEMPORAIRE = "RADIO_TEMPORAIRE", "Essayer des paramètres radio, avec retour automatique"
    DEFINIR_REGLAGE = "DEFINIR_REGLAGE", "Modifier un réglage (set)"
    ANNONCER = "ANNONCER", "Déclencher une annonce (advert)"
    REDEMARRER = "REDEMARRER", "Redémarrer le répéteur"
    # ── 19/11/2026 : le reste de ce que MeshCore permet, sur un répéteur joint par le nœud ──
    LIRE_REGLAGE = "LIRE_REGLAGE", "Relire un réglage (get)"
    LIRE_VERSION = "LIRE_VERSION", "Lire la version du firmware"
    LIRE_HORLOGE = "LIRE_HORLOGE", "Lire l'horloge du répéteur"
    LIRE_ACL = "LIRE_ACL", "Lire la liste des accès (ACL)"
    LIRE_PROPRIETAIRE = "LIRE_PROPRIETAIRE", "Lire les informations du propriétaire"
    SYNCHRO_HORLOGE = "SYNCHRO_HORLOGE", "Remettre l'horloge à l'heure (clock sync)"
    CONNEXION_ROOM = "CONNEXION_ROOM", "Se connecter à un room server"
    DECONNECTER = "DECONNECTER", "Fermer la session"
    # ── … et sur le nœud local lui-même (la passerelle qui exécute) ──
    LOCAL_STATISTIQUES = "LOCAL_STATISTIQUES", "Nœud local : statistiques (radio, paquets, système)"
    LOCAL_REGLAGES = "LOCAL_REGLAGES", "Nœud local : réglages et identité"
    LOCAL_CHEMIN_ANNONCE = "LOCAL_CHEMIN_ANNONCE", "Nœud local : chemin d'annonce d'un contact"
    LOCAL_DECOUVRIR_CHEMIN = "LOCAL_DECOUVRIR_CHEMIN", "Nœud local : découvrir le chemin vers un contact"
    LOCAL_NOM = "LOCAL_NOM", "Nœud local : changer le nom"
    LOCAL_POSITION = "LOCAL_POSITION", "Nœud local : changer la position"
    LOCAL_PUISSANCE = "LOCAL_PUISSANCE", "Nœud local : puissance d'émission"
    LOCAL_RADIO = "LOCAL_RADIO", "Nœud local : paramètres radio"
    LOCAL_SUPPRIMER_CONTACT = "LOCAL_SUPPRIMER_CONTACT", "Nœud local : supprimer un contact"
    LOCAL_REINIT_CHEMIN = "LOCAL_REINIT_CHEMIN", "Nœud local : réinitialiser le chemin d'un contact"


# Opérations qui ÉCRIVENT sur le nœud : elles exigent le droit sur ce nœud précis, la zone
# PROD, et pour un nœud MeshCore une preuve de contrôle faite (voir acces_radio.py).
TACHES_ADMIN_MESHCORE_ECRITURE = frozenset({
    TypeTacheAdminMeshCore.RADIO_TEMPORAIRE,
    TypeTacheAdminMeshCore.DEFINIR_REGLAGE,
    TypeTacheAdminMeshCore.ANNONCER,
    TypeTacheAdminMeshCore.REDEMARRER,
    TypeTacheAdminMeshCore.SYNCHRO_HORLOGE,
})
# Opérations qui ouvrent une session avec le mot de passe d'administration du répéteur (ou
# lisent sa liste d'accès) sans rien y écrire : même condition qu'une écriture — le mot de
# passe ne sert que si la preuve de contrôle est faite.
TACHES_ADMIN_MESHCORE_SESSION = frozenset({
    TypeTacheAdminMeshCore.LIRE_REGLAGE,
    TypeTacheAdminMeshCore.LIRE_VERSION,
    TypeTacheAdminMeshCore.LIRE_HORLOGE,
    TypeTacheAdminMeshCore.LIRE_ACL,
    TypeTacheAdminMeshCore.CONNEXION_ROOM,
    TypeTacheAdminMeshCore.DECONNECTER,
})
# Opérations sur le nœud LOCAL (la passerelle qui exécute) : la cible est sa propre clé.
TACHES_ADMIN_MESHCORE_LOCALES_LECTURE = frozenset({
    TypeTacheAdminMeshCore.LOCAL_STATISTIQUES,
    TypeTacheAdminMeshCore.LOCAL_REGLAGES,
    TypeTacheAdminMeshCore.LOCAL_CHEMIN_ANNONCE,
    TypeTacheAdminMeshCore.LOCAL_DECOUVRIR_CHEMIN,
})
TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE = frozenset({
    TypeTacheAdminMeshCore.LOCAL_NOM,
    TypeTacheAdminMeshCore.LOCAL_POSITION,
    TypeTacheAdminMeshCore.LOCAL_PUISSANCE,
    TypeTacheAdminMeshCore.LOCAL_RADIO,
    TypeTacheAdminMeshCore.LOCAL_SUPPRIMER_CONTACT,
    TypeTacheAdminMeshCore.LOCAL_REINIT_CHEMIN,
})
TACHES_ADMIN_MESHCORE_LOCALES = TACHES_ADMIN_MESHCORE_LOCALES_LECTURE | TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE


class TacheAdminMeshCore(EnvironmentScopedModel):
    """Une opération d'administration à distance sur un répéteur MeshCore, mise en file ici et
    exécutée par le pont (`meshcore-bridge/`).

    Même forme que `TacheAdminMeshtastic`, et pour les mêmes raisons : l'opération traverse la
    radio, elle met de quelques secondes à plusieurs minutes, et c'est le pont — pas Django —
    qui tient la connexion au companion.

    **Ce qui diffère de Meshtastic, et c'est l'essentiel :**

    1. **L'autorisation est un mot de passe ou une ACL, pas une clé posée sur l'appareil.** Les
       deux se testent (`send_login`, `req_status`), donc le droit d'écrire est subordonné à
       une preuve faite — voir `RattachementNoeudRadio.statut_preuve`. Sur Meshtastic, le
       firmware refusait de lui-même ; ici **il n'y a aucun filet** : qui a le mot de passe
       écrit.
    2. **Le firmware interdit déjà à distance** ce qui pourrait rendre le nœud injoignable
       (`erase`, `set freq`, `set prv.key`). Le risque résiduel d'une écriture est donc plus
       faible, et `RADIO_TEMPORAIRE` (`tempradio`) le réduit encore : les paramètres reviennent
       seuls au bout du délai.

    `reponse` est chiffrée au repos : un relevé de statut peut contenir la configuration du
    répéteur, et certaines réponses du firmware réaffichent des secrets."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Companion qui exécutera : c'est lui qui ouvre la session, et c'est SA clé publique que
    # l'ACL du répéteur doit contenir.
    compagnon = models.ForeignKey(
        CompagnonMeshCore, on_delete=models.CASCADE, related_name="taches_admin",
    )

    pubkey_cible = models.CharField(
        max_length=64,
        help_text="Clé publique du répéteur visé. Jamais vide, contrairement à Meshtastic : "
                  "le companion local se pilote par CommandeMeshCore, pas par cette file.",
    )

    type_tache = models.CharField(max_length=30, choices=TypeTacheAdminMeshCore.choices)

    # Paramètres, ex. {"cle": "advert.interval", "valeur": "240"} ou les cinq champs de
    # tempradio. Jamais de secret ici : les commandes qui en transportent sont absentes de
    # TypeTacheAdminMeshCore.
    parametres = models.JSONField(null=True, blank=True)

    statut = models.CharField(
        max_length=12, choices=StatutTacheAdminMeshtastic.choices,
        default=StatutTacheAdminMeshtastic.EN_ATTENTE,
        help_text="Mêmes états que la file Meshtastic : en avoir deux jeux pour une mécanique "
                  "identique ne ferait que créer des divergences.",
    )

    tentatives = models.PositiveSmallIntegerField(default=0)

    reponse = EncryptedTextField(null=True, blank=True)
    erreur = models.TextField(null=True, blank=True)

    demande_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="taches_admin_meshcore",
        help_text="Qui a demandé l'opération — une écriture sur un relais doit être imputable.",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    date_prise = models.DateTimeField(null=True, blank=True)
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["statut", "compagnon"]),
            models.Index(fields=["-date_creation"]),
            models.Index(fields=["pubkey_cible"]),
        ]

    @property
    def est_ecriture(self):
        return (self.type_tache in TACHES_ADMIN_MESHCORE_ECRITURE
                or self.type_tache in TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE)

    def __str__(self):
        return f"{self.get_type_tache_display()} -> {self.pubkey_cible[:12]} ({self.statut})"


class LiaisonMeshCore(EnvironmentScopedModel):
    """Liaison radio ORIENTÉE et observée côté MeshCore : `recepteur` a entendu `emetteur`.

    Jumelle de `LiaisonMeshtastic`, et le raisonnement est le même (voir sa docstring et
    `core/analyse_liaisons.py`) : une ligne par sens, agrégée, parce qu'à l'échelle d'un réseau
    départemental conserver chaque réception ferait des millions de lignes pour une information
    qui ne sert qu'agrégée.

    **Ce qui diffère, et qui est la difficulté propre à MeshCore** : l'émetteur n'est connu que
    par un **préfixe** de sa clé publique. `req_neighbours` rend `pubkey_prefix_length` octets
    par voisin, 4 par défaut — pas les 32 de la clé. On stocke donc le préfixe tel qu'il est
    venu, avec sa longueur, et la résolution vers un nœud connu est une opération séparée qui
    peut être ambiguë. Inventer une clé complète à partir d'un préfixe serait fabriquer une
    liaison qui n'existe pas.

    Le récepteur, lui, est connu entièrement : c'est le répéteur qu'on a interrogé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    emetteur_prefixe_hex = models.CharField(
        max_length=64,
        help_text="Préfixe de la clé publique du voisin entendu, tel que le répéteur l'a rendu.",
    )
    prefixe_octets = models.PositiveSmallIntegerField(
        default=4,
        help_text="Longueur du préfixe, en octets. 4 par défaut (pubkey_prefix_length). Deux "
                  "préfixes de longueurs différentes ne se comparent pas.",
    )

    recepteur_pubkey_hex = models.CharField(
        max_length=64,
        help_text="Clé publique COMPLÈTE du répéteur interrogé : c'est nous qui l'avons choisi.",
    )

    source = models.CharField(
        max_length=10, choices=SourceLiaisonMeshtastic.choices,
        default=SourceLiaisonMeshtastic.VOISINAGE,
        help_text="Mêmes sources que côté Meshtastic : un rapport de voisinage ne prouve pas "
                  "la même chose qu'une réception directe.",
    )

    snr = models.FloatField(null=True, blank=True)
    nombre = models.PositiveIntegerField(default=1)

    premier_vu = models.DateTimeField(auto_now_add=True)
    dernier_vu = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["emetteur_prefixe_hex", "recepteur_pubkey_hex", "source", "environment"],
                name="uq_liaison_meshcore_sens_source",
            ),
        ]
        indexes = [
            models.Index(fields=["-dernier_vu"]),
            models.Index(fields=["recepteur_pubkey_hex"]),
        ]

    def __str__(self):
        return f"{self.emetteur_prefixe_hex} -> {self.recepteur_pubkey_hex[:12]} ({self.source})"


class ReleveVoisinageMeshCore(EnvironmentScopedModel):
    """Dernier relevé de voisinage d'un répéteur : combien il en déclare, combien on en a reçu.

    Une ligne par répéteur, remplacée à chaque relevé — même choix que
    `ConfigurationNoeudMeshtastic` : on veut l'état courant du réseau, pas son historique.

    **Pourquoi cette table existe du tout.** L'analyse d'asymétrie a besoin de savoir si
    l'absence d'un voisin dans la liste est une PREUVE d'absence. Côté Meshtastic elle ne l'est
    jamais : le rapport de voisinage y est plafonné à 10 sans que rien ne le dise. Côté
    MeshCore, la réponse porte `neighbours_count` (le total chez le répéteur) et
    `results_count` (ce que contient cette page) : on peut donc SAVOIR, et c'est une
    information qu'il serait dommage de jeter."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    pubkey_hex = models.CharField(max_length=64)

    total_annonce = models.PositiveIntegerField(
        help_text="`neighbours_count` : ce que le répéteur dit avoir de voisins.",
    )
    recus = models.PositiveIntegerField(
        help_text="`results_count` cumulé des pages reçues.",
    )
    prefixe_octets = models.PositiveSmallIntegerField(default=4)

    date_releve = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pubkey_hex", "environment"], name="uq_releve_voisinage_meshcore_noeud",
            ),
        ]

    @property
    def complet(self):
        """Vrai quand on a reçu tout ce que le répéteur annonce.

        À faux, une absence ne prouve rien — exactement la précaution n° 3 de
        `analyse_liaisons.py`, mais ici fondée sur un décompte et non sur une supposition."""
        return self.recus >= self.total_annonce

    def __str__(self):
        return f"{self.pubkey_hex[:12]} : {self.recus}/{self.total_annonce} voisins"


class CompteurPaquetsMeshCore(EnvironmentScopedModel):
    """Trames MeshCore entendues par un récepteur (notre companion ou un observateur MQTT), par
    heure et par type de charge : la nature du trafic, comme côté Meshtastic (19/11/2026)."""
    recepteur_pubkey_hex = models.CharField(max_length=64)
    heure = models.DateTimeField()
    type_paquet = models.CharField(max_length=20)
    nombre = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["recepteur_pubkey_hex", "heure", "type_paquet", "environment"],
                                               name="uq_compteur_paquets_mc")]


class SourceObservateurMeshCore(EnvironmentScopedModel):
    """Un broker MQTT où des **observateurs** MeshCore republient ce qu'ils entendent.

    Un observateur est un répéteur ou un room server dont le firmware a reçu un client MQTT
    (`heltec_v4_repeater_observer_mqtt` et consorts). Ce n'est pas MeshCore : le firmware
    officiel ne contient aucun `mqtt`. Ils publient sur
    `meshcore/<iata>/<cle_observateur>/{packets,raw,status,neighbors}`, et le champ `raw` d'un
    message `packets` porte la trame hexadécimale — l'entrée de `core/decodeur_meshcore.py`.

    **Pourquoi une table plutôt qu'une variable d'environnement** : il y a plusieurs brokers
    (deux « analyzer » publics intégrés au firmware, plus les brokers privés), un exploitant
    peut n'ouvrir la lecture que sur un préfixe, et chacun a ses identifiants. Les déclarer en
    base permet d'en ajouter un sans redéployer le pont — même raisonnement que
    `CompagnonMeshtastic` pour les brokers Meshtastic.

    Le mot de passe est chiffré au repos, et servi au seul pont (`EstComptePont`) : c'est un
    identifiant d'accès à un service tiers, et le projet ne stocke rien de tel en clair."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    nom = models.CharField(max_length=100)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True,
        related_name="sources_observateurs_meshcore",
    )

    broker_host = models.CharField(max_length=255)
    broker_port = models.PositiveIntegerField(default=1883)
    mqtt_username = models.CharField(max_length=100, blank=True)
    mqtt_password = EncryptedTextField(max_length=255, blank=True)
    mqtt_use_tls = models.BooleanField(default=False)

    # Filtre d'abonnement. Par défaut tout l'écosystème ; un exploitant qui ne nous ouvre qu'une
    # région donnera plutôt `meshcore/BOD/#`. Normalisé à l'enregistrement (voir le serializer)
    # parce qu'un filtre faux donne une connexion parfaite et zéro paquet -- la leçon du
    # 10/11/2026 côté Meshtastic.
    filtre_topic = models.CharField(
        max_length=200, default="meshcore/#",
        help_text="Filtre d'abonnement MQTT, ex. « meshcore/# » ou « meshcore/BOD/# ».",
    )
    # 19/11/2026 : deux sortes de sources. Un broker MQTT où les observateurs publient, ou le
    # flux temps réel d'une instance CoreScope (WebSocket à la racine du site, une observation
    # par message) — `broker_host` est alors l'adresse de l'instance.
    type_source = models.CharField(max_length=12, default="MQTT",
                                   choices=[("MQTT", "Broker MQTT"), ("CORESCOPE", "Flux temps réel CoreScope")])
    # 19/11/2026 : certains brokers de l'écosystème ne s'atteignent qu'en WebSocket sur 443
    # (mqtt.meshmapper.net, par exemple), à travers les pare-feu qui ne laissent passer que le web.
    mqtt_transport = models.CharField(
        max_length=12, default="tcp", choices=[("tcp", "TCP"), ("websockets", "WebSocket")],
    )
    mqtt_ws_chemin = models.CharField(max_length=100, default="/mqtt", blank=True,
                                      help_text="Chemin WebSocket, « /mqtt » le plus souvent.")

    actif = models.BooleanField(default=True)

    derniere_connexion = models.DateTimeField(null=True, blank=True)
    dernier_etat = models.CharField(max_length=20, null=True, blank=True)
    derniere_erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["broker_host", "broker_port", "filtre_topic", "environment"],
                name="uq_source_observateur_meshcore",
            ),
        ]

    def __str__(self):
        return f"{self.nom} ({self.broker_host}:{self.broker_port})"


class NoeudPublicMeshCore(EnvironmentScopedModel):
    """Nœud du réseau MeshCore public, importé depuis une instance CoreScope.

    **Ce n'est pas une observation à nous.** `ContactMeshCore` dit « notre companion a entendu
    ce nœud » ; cette table dit « telle instance tierce le connaît ». Les confondre ferait
    entrer des nœuds qu'on n'a jamais entendus dans notre diagnostic de liaisons, et nos
    conclusions porteraient sur un réseau qu'on n'observe pas.

    **Répéteurs et rooms seulement.** Un `companion` est l'appareil personnel de quelqu'un et sa
    position est très souvent son domicile : importer les 707 companions que l'instance connaît
    reviendrait à importer 707 adresses de personnes qui n'ont rien demandé à Assista-Crise. Un
    répéteur, lui, est de l'infrastructure — un point haut, un pylône. C'est le même filtrage
    que la carte applique déjà à `ContactMeshCore`, et que la fédération applique à ses relais
    (`core/federation_carte_live.py`), pour la même raison.

    **La convention `🚫` est honorée** : un opérateur qui ne veut pas être affiché renomme son
    nœud avec ce préfixe, et les instances CoreScope le retirent de leurs réponses. Si l'une
    nous le servait quand même, on ne l'enregistre pas — republier ce que quelqu'un a demandé à
    cacher serait pire que de ne pas l'avoir.

    **Les données appartiennent à l'exploitant de l'instance**, pas à la licence du code
    (CoreScope est en GPL-3.0, ce qui ne dit rien de ce que son instance sert). Un import
    suppose son accord ; `instance` garde donc l'origine de chaque ligne, pour qu'on sache
    toujours à qui demander et quoi retirer.

    Les scores sont repris tels quels et non recalculés : ils viennent de ce que l'instance a
    réellement observé, sur un volume qu'on n'a pas. `coverage_score` est de la couverture
    **constatée**, pas un calcul de relief — c'est mieux, et c'est gratuit."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    instance = models.CharField(
        max_length=255,
        help_text="Instance d'origine, ex. « https://meshstats.serveurperso.in ».",
    )
    pubkey_hex = models.CharField(max_length=64)

    nom = models.CharField(max_length=100, blank=True)
    role = models.CharField(max_length=20, help_text="repeater ou room ; jamais companion.")

    location = gis_models.PointField(srid=4326, null=True, blank=True)

    premier_vu = models.DateTimeField(null=True, blank=True)
    dernier_vu = models.DateTimeField(null=True, blank=True)
    relais_actif = models.BooleanField(default=False)
    relais_24h = models.PositiveIntegerField(default=0)

    # Scores de l'instance, repris tels quels (0 à 1 pour les quatre premiers).
    score_couverture = models.FloatField(null=True, blank=True)
    score_redondance = models.FloatField(null=True, blank=True)
    score_pont = models.FloatField(null=True, blank=True)
    score_utilite = models.FloatField(null=True, blank=True)
    note_utilite = models.CharField(max_length=4, blank=True)

    # Taille du préfixe de hash que ce nœud utilise dans les chemins. À 1 octet, ses sauts sont
    # inexploitables comme preuve de topologie (256 valeurs) : voir core/resolution_prefixes.py.
    taille_hash = models.PositiveSmallIntegerField(null=True, blank=True)

    date_import = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["instance", "pubkey_hex", "environment"],
                name="uq_noeud_public_meshcore",
            ),
        ]
        indexes = [
            models.Index(fields=["role"]),
            models.Index(fields=["-dernier_vu"]),
        ]

    def __str__(self):
        return f"{self.nom or self.pubkey_hex[:12]} ({self.role})"


class EtatObservateurMeshCore(EnvironmentScopedModel):
    """Le dernier message d'état (`meshcore/<iata>/<clé>/status`) d'un observateur MeshCore
    (23/11/2026). Ces messages étaient reçus et jetés ; le tableau radio les montre.

    Les noms de champs ne sont connus que par les chaînes du firmware observateur
    (`battery_mv`, `uptime_secs`, `noise_floor`, `last_rssi`, `last_snr`, `recv`…), jamais
    vérifiés sur un message réel au moment de l'écrire : on garde donc TOUTES les valeurs
    numériques reçues, telles quelles, et l'affichage prend celles qu'il connaît si elles sont
    là. Aucune donnée personnelle : un état de matériel radio."""

    pubkey_hex = models.CharField(max_length=64)
    iata = models.CharField(max_length=10, blank=True, default="")
    origine = models.CharField(max_length=60, blank=True, default="",
                               help_text="Nom que l'observateur se donne (`origin`), s'il le publie.")
    mesures = models.JSONField(default=dict, blank=True)
    recu_le = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["pubkey_hex", "environment"], name="etat_observateur_unique")]


class MesureRadioMeshCore(EnvironmentScopedModel):
    """Santé radio d'un nœud MeshCore dans le temps (29/11/2026) : nos companions (statistiques
    lues par le pont, `get_stats_*`) et les observateurs MQTT (leurs messages d'état). Sert le
    bilan par nœud du tableau radio, comme la télémétrie côté Meshtastic. Les compteurs
    (`antenne_tx_s`, `paquets_recus`…) sont cumulés depuis le démarrage du nœud ; l'écran en tire
    des écarts. Un état de matériel radio, aucune donnée personnelle ; purgé à 30 jours."""

    class Source(models.TextChoices):
        COMPAGNON = "COMPAGNON", "Companion (pont)"
        OBSERVATEUR = "OBSERVATEUR", "Observateur MQTT"

    pubkey_hex = models.CharField(max_length=64)
    source = models.CharField(max_length=12, choices=Source.choices)
    horodatage = models.DateTimeField()
    batterie_mv = models.IntegerField(null=True, blank=True)
    bruit_de_fond = models.IntegerField(null=True, blank=True, help_text="dBm")
    en_marche_s = models.BigIntegerField(null=True, blank=True)
    antenne_tx_s = models.BigIntegerField(null=True, blank=True)
    antenne_rx_s = models.BigIntegerField(null=True, blank=True)
    paquets_recus = models.BigIntegerField(null=True, blank=True)
    paquets_emis = models.BigIntegerField(null=True, blank=True)
    erreurs_reception = models.BigIntegerField(null=True, blank=True)
    dernier_rssi = models.IntegerField(null=True, blank=True)
    dernier_snr = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["environment", "pubkey_hex", "horodatage"], name="mesure_radio_mc_idx")]
