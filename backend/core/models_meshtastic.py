# Meshtastic : compagnons, canaux, contacts, liaisons, messages, tâches d'administration.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .models_base import EnvironmentScopedModel
from .models_mesh_commun import (
    DirectionMessageMesh,
    StatutMessageMesh,
    SourceLiaisonMeshtastic,
    StatutTacheAdminMeshtastic,
)


class MeshtasticConnexionType(models.TextChoices):
    MQTT = "MQTT", "Broker MQTT (réseau tiers, ex: Gaulix)"
    # Appareil réel joint en TCP (port 4403) via la lib meshtastic ; usage hors ligne.
    TCP = "TCP", "Connexion locale directe (réseau, sans internet)"
    # Appareil branché en USB sur l'hôte du pont (satellite).
    SERIE = "SERIE", "Connexion série (USB, sans internet)"
    # Appareil joint en Bluetooth par l'hôte du pont — la passerelle Windows (15/11/2026).
    BLE = "BLE", "Bluetooth (depuis la machine du pont)"
    # Radio tenue par un NAVIGATEUR (core/relais_navigateur.py). À exclure IMPÉRATIVEMENT de
    # `actifs-avec-identifiants` : le pont Meshtastic traite tout type inconnu comme du MQTT, il
    # ouvrirait donc une connexion au broker avec l'identité de cette radio.
    NAVIGATEUR = "NAVIGATEUR", "Relayée par un navigateur"


class CompagnonMeshtastic(EnvironmentScopedModel):
    """Nœud Meshtastic : logiciel via un broker MQTT tiers (node_num choisi par nous,
    chiffrement réimplémenté dans meshtastic-bridge/crypto.py) ou appareil réel en TCP/série
    (géré par son firmware)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="compagnons_meshtastic",
    )

    # Satellite qui a déclaré ce companion (enregistrer_depuis_satellite) : la radio est branchée
    # sur CETTE machine, seul son pont peut l'ouvrir. Vide = companion du central (MQTT, TCP...).
    # Voir CompagnonMeshtasticViewSet.actifs_avec_identifiants.
    satellite = models.ForeignKey(
        "Satellite", on_delete=models.SET_NULL, null=True, blank=True, related_name="compagnons_meshtastic",
    )

    nom = models.CharField(max_length=100)

    connexion_type = models.CharField(max_length=10, choices=MeshtasticConnexionType.choices, default=MeshtasticConnexionType.MQTT)
    tcp_host = models.CharField(max_length=255, null=True, blank=True, help_text="IP/hostname du vrai appareil (mode TCP local uniquement).")
    tcp_port = models.PositiveIntegerField(null=True, blank=True, default=4403)
    serie_device = models.CharField(max_length=255, null=True, blank=True, help_text="ex: /dev/ttyUSB0 (mode SERIE uniquement).")
    ble_adresse = models.CharField(max_length=64, null=True, blank=True, help_text="Adresse Bluetooth de l'appareil (mode BLE uniquement).")

    node_num = models.PositiveBigIntegerField(
        unique=True,
        help_text="Identifiant 32 bits de cette identité logicielle sur le mesh Meshtastic (choisi à la création, pas dérivé d'un matériel).",
    )
    long_name = models.CharField(max_length=40, blank=True)
    short_name = models.CharField(max_length=4, blank=True)

    broker_host = models.CharField(max_length=255, default="mqtt.gaulix.fr")
    broker_port = models.PositiveIntegerField(default=1883)
    # Racine de topic du réseau relayé (Gaulix : « Traitement/msh/EU_868 », observé sur leur
    # broker).
    topic_racine = models.CharField(max_length=100, default="Traitement/msh/EU_868")
    # Racine sur laquelle le pont PUBLIE en plus de `topic_racine`, quand le broker sépare ce
    # qu'on écoute de ce qu'on émet. Constaté sur Gaulix le 17/11/2026 : les appareils y sont
    # abonnés sur `msh/EU_868`, et `Traitement/msh/EU_868` n'est que la sortie du traitement du
    # broker — un appareil a demandé son identité au pont, le pont a répondu sur
    # `Traitement/…`, et la réponse ne lui est jamais parvenue. Vide = une seule racine.
    topic_racine_emission = models.CharField(max_length=100, blank=True, default="")

    mqtt_username = models.CharField(max_length=100, blank=True)
    # write_only côté serializer (comme x25519_private_key_hex) — jamais renvoyé en clair par
    # l'API une fois enregistré. Vide = pas d'authentification (cas de certains brokers publics).
    mqtt_password = EncryptedTextField(max_length=255, blank=True)
    mqtt_use_tls = models.BooleanField(default=False)

    # Fermé par défaut : Gaulix ne relaie de façon fiable que le clair ; tant que ce n'est pas
    # coché, le pont envoie en clair.
    chiffrement_supporte = models.BooleanField(
        default=False,
        help_text="Décoché par défaut (cas Gaulix) : le pont force alors l'envoi en clair pour "
                   "ce broker, quel que soit le canal/la clé configurés.",
    )

    principal = models.BooleanField(default=False)
    actif = models.BooleanField(default=True)

    # Règle du 14/11/2026 (core/canaux_locaux.py) : une passerelle LOCALE (série ou navigateur)
    # est isolée par défaut — elle ne réémet que ce qui concerne sa crise et sa commune, et ce
    # qu'elle entend n'est réémis par aucune autre passerelle. Cocher lui rend le comportement de
    # réseau. Sans effet sur une passerelle MQTT ou TCP, qui est par nature une passerelle de
    # réseau. Les companions SÉRIE existants avant la règle ont été laissés à True : leur
    # comportement ne change pas sans qu'on le décide.
    relais_reseau = models.BooleanField(
        default=False,
        help_text="Passerelle locale seulement : réémettre aussi ce qui ne concerne ni sa crise ni "
                  "sa commune. Décoché par défaut (passerelle isolée).",
    )

    # Paire X25519 générée à la création ; la clé privée n'est jamais exposée par l'API.
    x25519_private_key_hex = EncryptedTextField(max_length=64, blank=True, editable=False)

    # Clé publique de l'APPAREIL physique (modes TCP/SERIE), rapportée par le pont à la
    # connexion -- différente de x25519_public_key_hex, qui est l'identité LOGICIELLE utilisée
    # en mode MQTT. C'est celle-ci qu'il faut poser dans `security.admin_key` des nœuds à
    # administrer : le firmware vérifie la clé de l'émetteur RADIO, c'est-à-dire l'appareil
    # passerelle, pas notre identité Django. Publique par nature : aucun chiffrement.
    cle_publique_appareil_hex = models.CharField(
        max_length=64, blank=True, editable=False,
        help_text="Clé publique de l'appareil passerelle, à autoriser dans security.admin_key des nœuds à administrer.",
    )

    derniere_connexion = models.DateTimeField(null=True, blank=True)
    dernier_etat = models.CharField(
        max_length=20, null=True, blank=True,
        help_text="Rapporté par le service-pont : CONNECTE / DECONNECTE / ERREUR.",
    )
    derniere_erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    # Correspondances « nom du canal sur la radio » (en minuscules) -> identifiant d'un canal
    # d'Assista-Crise (19/11/2026). Le relais rattache d'abord un canal par son NOM ; ici, la
    # personne qui tient la radio dit qu'un canal déjà présent (« Alerte ») EST tel canal
    # (celui de la commune), sans rien réécrire sur la radio. Chiffré comme tout ce qui est
    # saisi ; jamais interrogé en SQL.
    correspondances_canaux = EncryptedJSONField(default=dict, blank=True)

    def save(self, *args, **kwargs):
        if not self.x25519_private_key_hex:
            from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
            from cryptography.hazmat.primitives import serialization
            cle_privee = X25519PrivateKey.generate()
            self.x25519_private_key_hex = cle_privee.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            ).hex()
        super().save(*args, **kwargs)

    @property
    def x25519_public_key_hex(self):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        cle_privee = X25519PrivateKey.from_private_bytes(bytes.fromhex(self.x25519_private_key_hex))
        return cle_privee.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw,
        ).hex()

    def __str__(self):
        return f"{self.nom} (#{self.node_num:08x})"


class CanalMeshtastic(EnvironmentScopedModel):
    """Canal Meshtastic. nom doit correspondre exactement au canal des appareils (il compose le
    topic MQTT). psk_hex : vide = clair, 32/64 hex = AES128/256, ou un octet 01-0A = PSK par
    défaut du firmware. Jamais renvoyée par l'API."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="canaux_meshtastic",
    )
    crise = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="canaux_meshtastic",
    )
    equipe = models.OneToOneField(
        "Team", on_delete=models.CASCADE, null=True, blank=True, related_name="canal_meshtastic",
    )

    nom = models.CharField(max_length=100)
    psk_hex = EncryptedTextField(max_length=64, null=True, blank=True)

    compagnon = models.ForeignKey(
        CompagnonMeshtastic, on_delete=models.SET_NULL, null=True, blank=True, related_name="canaux",
    )

    # Canal utilisé pour le topic MQTT d'un DM PKI (sans rôle cryptographique).
    principal = models.BooleanField(default=False)

    actif = models.BooleanField(default=True)

    #: Canal d'équipe (25/11/2026, voir core/radio_equipe.py et CanalMeshCore).
    personnalise = models.BooleanField(default=False)
    cle_fournie = models.BooleanField(default=False)
    repris = models.BooleanField(default=False)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nom


class ContactMeshtastic(EnvironmentScopedModel):
    """Nœud Meshtastic découvert passivement en écoutant le MQTT (paquets NodeInfo/Position
    décodés — jamais saisi à la main), répertoire brut équivalent à ContactMeshCore."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(CompagnonMeshtastic, on_delete=models.CASCADE, related_name="contacts")

    node_num = models.PositiveBigIntegerField()

    long_name = EncryptedTextField(max_length=40, blank=True)
    short_name = EncryptedTextField(max_length=4, blank=True)
    hardware_model = models.CharField(max_length=40, null=True, blank=True)
    # Clé publique annoncée par ce nœud, nécessaire aux DM chiffrés PKI.
    public_key_hex = models.CharField(max_length=64, blank=True)

    location = gis_models.PointField(srid=4326, null=True, blank=True)

    dernier_advert = models.DateTimeField(null=True, blank=True)
    # 19/11/2026 : sauts parcourus par le dernier paquet entendu (hop_start - hop_limit) et
    # moment de cette dernière écoute, quel que soit le type de paquet.
    sauts = models.PositiveSmallIntegerField(null=True, blank=True)
    dernier_entendu = models.DateTimeField(null=True, blank=True)

    date_synchronisation = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["compagnon", "node_num"], name="uq_contact_meshtastic_compagnon_node_num"),
        ]

    def __str__(self):
        return f"{self.long_name or self.short_name or format(self.node_num, '08x')}"


class MesureTelemetrieMeshtastic(EnvironmentScopedModel):
    """Une mesure de télémétrie d'un nœud Meshtastic, telle qu'une passerelle l'a reçue
    (19/11/2026, tableau radio). DeviceMetrics : batterie, tension, occupation du canal, temps
    d'antenne. LocalStats (passerelles) : paquets émis/reçus, nœuds en ligne, bruit de fond.

    Données techniques, sans rien de personnel : en clair, parce qu'on les agrège par intervalle
    de temps. Gardées 30 jours (purge au fil des rapports)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    compagnon = models.ForeignKey(CompagnonMeshtastic, on_delete=models.CASCADE, related_name="mesures")
    node_num = models.PositiveBigIntegerField()
    horodatage = models.DateTimeField()
    batterie = models.PositiveSmallIntegerField(null=True, blank=True, help_text="%, 101 = secteur")
    tension = models.FloatField(null=True, blank=True)
    occupation_canal = models.FloatField(null=True, blank=True, help_text="% du temps où le canal est occupé")
    temps_antenne_tx = models.FloatField(null=True, blank=True, help_text="% du temps passé à émettre")
    uptime_s = models.PositiveIntegerField(null=True, blank=True)
    paquets_tx = models.PositiveIntegerField(null=True, blank=True)
    paquets_rx = models.PositiveIntegerField(null=True, blank=True)
    noeuds_en_ligne = models.PositiveSmallIntegerField(null=True, blank=True)
    bruit_dbm = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["node_num", "horodatage"], name="mesure_mt_noeud_heure"),
                   models.Index(fields=["compagnon", "horodatage"], name="mesure_mt_gw_heure")]


class CompteurPaquetsMeshtastic(EnvironmentScopedModel):
    """Paquets reçus par une passerelle, par heure et par type (portnum) : la répartition du
    trafic, et ce qui occupe le canal (19/11/2026)."""
    compagnon = models.ForeignKey(CompagnonMeshtastic, on_delete=models.CASCADE, related_name="compteurs_paquets")
    heure = models.DateTimeField()
    type_paquet = models.CharField(max_length=40)
    nombre = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["compagnon", "heure", "type_paquet"],
                                               name="uq_compteur_paquets_mt")]


class LiaisonMeshtastic(EnvironmentScopedModel):
    """Liaison radio ORIENTÉE et mesurée : `recepteur` a entendu `emetteur` directement.

    Agrégée, pas un journal de réceptions : une ligne par (émetteur, récepteur, source), dont on
    retient le MEILLEUR SNR observé et le nombre d'observations. À l'échelle d'un réseau
    départemental, conserver chaque réception ferait des millions de lignes pour une information
    qui ne sert qu'agrégée.

    Le sens compte : une liaison n'est pas symétrique. « B entend A » n'implique pas « A entend
    B » — c'est précisément ce que l'analyse cherche (relais sourd, liaison déséquilibrée).

    Modèle repris de `carte-live-meshtastic` (table `liens`, GPL-3.0, sauveteur71, avec son
    autorisation), simplifié : pas de table de réceptions séparée."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Numéros de nœud Meshtastic (32 bits), pas des FK : on observe des nœuds qu'on ne connaît pas
    # forcément encore, et une FK obligerait à créer un ContactMeshtastic pour chaque inconnu.
    emetteur = models.PositiveBigIntegerField()
    recepteur = models.PositiveBigIntegerField()
    source = models.CharField(max_length=10, choices=SourceLiaisonMeshtastic.choices)

    # Meilleur SNR observé dans ce sens, en dB. Null pour une source qui n'en fournit pas
    # (voisinage sans SNR, saut de traceroute sans mesure).
    snr = models.FloatField(null=True, blank=True)
    rssi = models.IntegerField(null=True, blank=True)
    nombre = models.PositiveIntegerField(default=1)

    premier_vu = models.DateTimeField(auto_now_add=True)
    dernier_vu = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["emetteur", "recepteur", "source", "environment"],
                name="uq_liaison_meshtastic_sens_source",
            ),
        ]
        indexes = [
            # L'analyse lit toujours une fenêtre temporelle, jamais la table entière.
            models.Index(fields=["-dernier_vu"]),
            models.Index(fields=["recepteur"]),
        ]

    def __str__(self):
        return f"{self.emetteur:08x} -> {self.recepteur:08x} ({self.source}, {self.snr} dB)"


class NoeudUtilisateurMeshtastic(EnvironmentScopedModel):
    """Correspondance entre un node_num Meshtastic de terrain et un compte utilisateur
    assista-crise, miroir de NoeudMeshUtilisateur (MeshCore)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    utilisateur = models.ForeignKey("User", on_delete=models.CASCADE, related_name="noeuds_meshtastic")

    node_num = models.PositiveBigIntegerField(unique=True)

    nom_noeud = EncryptedTextField(max_length=100, blank=True)

    actif = models.BooleanField(default=True)

    #: Preuve de détention (22/12/2026, core/preuve_noeud.py) : tant qu'elle manque, la
    #: déclaration identifie l'expéditeur mais n'ouvre aucun droit sur le domaine radio.
    prouve_le = models.DateTimeField(null=True, blank=True)
    methode_preuve = models.CharField(max_length=12, blank=True, default="")

    date_association = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.utilisateur.email} — {self.node_num:08x}"


class MessageMeshtasticLog(EnvironmentScopedModel):
    """Journal des DM Meshtastic, chiffrés avec la PSK du canal (pas encore de PKC)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    compagnon = models.ForeignKey(CompagnonMeshtastic, on_delete=models.CASCADE, related_name="messages")

    canal = models.ForeignKey(
        CanalMeshtastic, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_dm",
        help_text="Canal dont la PSK a servi à chiffrer ce DM.",
    )

    direction = models.CharField(max_length=10, choices=DirectionMessageMesh.choices)

    contact_node_num = models.PositiveBigIntegerField(
        help_text="Node num du correspondant (émetteur si entrant, destinataire si sortant).",
    )

    expediteur = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_meshtastic_envoyes",
        help_text="Résolu via NoeudUtilisateurMeshtastic quand connu.",
    )

    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_meshtastic",
    )

    contenu = EncryptedTextField()

    statut = models.CharField(max_length=12, choices=StatutMessageMesh.choices, default=StatutMessageMesh.EN_ATTENTE)

    erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_envoi = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"[{self.direction}] {self.contact_node_num:08x} — {self.statut}"


class MessageCanalMeshtastic(EnvironmentScopedModel):
    """Message posté sur un canal Meshtastic partagé — miroir de MessageCanalMeshCore."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    canal = models.ForeignKey(CanalMeshtastic, on_delete=models.CASCADE, related_name="messages")

    direction = models.CharField(max_length=10, choices=DirectionMessageMesh.choices)

    expediteur = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_canal_meshtastic_envoyes",
    )

    # Companion qui doit envoyer ce message, quand plusieurs servent le même canal (sinon ils se
    # disputent la file). None = premier disponible.
    compagnon = models.ForeignKey(
        "CompagnonMeshtastic", on_delete=models.SET_NULL, null=True, blank=True, related_name="messages_canal_cibles",
    )

    contact_node_num = models.PositiveBigIntegerField(null=True, blank=True)

    contenu = EncryptedTextField()

    statut = models.CharField(max_length=12, choices=StatutMessageMesh.choices, default=StatutMessageMesh.EN_ATTENTE)

    erreur = models.TextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"[{self.canal.nom}] {self.contenu[:40]}"


class TypeTacheAdminMeshtastic(models.TextChoices):
    """Opérations d'administration à distance. Volontairement réduit : chaque entrée est une
    commande qu'on sait justifier et dont on connaît le coût en cas d'erreur.

    Absents EXPRÈS : `factory_reset`, `nodedb_reset`, `set_channel` et `shutdown`. Un répéteur est
    souvent sur un point haut : une extinction ou une réinitialisation à distance se paie d'un
    déplacement, parfois en montagne et en hiver. `set_channel` demanderait en plus de
    transporter une PSK de canal jusqu'à l'appareil, ce que ce chemin ne fait pas."""

    LIRE_METADATA = "LIRE_METADATA", "Lire la version de firmware et le modèle"
    LIRE_CONFIG_LORA = "LIRE_CONFIG_LORA", "Lire la configuration LoRa (puissance, région, preset)"
    LIRE_CONFIG_APPAREIL = "LIRE_CONFIG_APPAREIL", "Lire la configuration de l'appareil (rôle, rediffusion)"
    LIRE_PROPRIETAIRE = "LIRE_PROPRIETAIRE", "Lire le nom du nœud"
    LIRE_CONFIG_MQTT = "LIRE_CONFIG_MQTT", "Lire la configuration MQTT (broker, JSON)"
    LIRE_REGLAGES = "LIRE_REGLAGES", "Lire une section de réglages (radio, appareil, modules)"
    DEFINIR_REGLAGES = "DEFINIR_REGLAGES", "Modifier des réglages (rôle, preset, sauts, voisinage…)"
    DEFINIR_NOM = "DEFINIR_NOM", "Renommer le nœud"
    DEFINIR_PUISSANCE = "DEFINIR_PUISSANCE", "Définir la puissance d'émission"
    DEFINIR_MQTT_JSON = "DEFINIR_MQTT_JSON", "Activer ou couper la publication JSON du MQTT"
    REDEMARRER = "REDEMARRER", "Redémarrer le nœud"
    # ── 19/11/2026 : le reste de ce que l'administration Meshtastic permet sans risque ──
    LIRE_CANAUX = "LIRE_CANAUX", "Lire les canaux (noms et rôles, jamais les clés)"
    #: Nœuds dédiés d'équipe (25/11/2026) : `parametres` = {index, canal: <id CanalMeshtastic>},
    #: JAMAIS la clé ; le serveur l'ajoute seulement dans ce qu'il remet au pont (`prendre`).
    DEFINIR_CANAL = "DEFINIR_CANAL", "Écrire un canal (nœud dédié d'équipe)"
    LIRE_ETAT_CONNEXION = "LIRE_ETAT_CONNEXION", "Lire l'état des connexions (Wi-Fi, Ethernet, Bluetooth, série)"
    LIRE_MESSAGES_PREDEF = "LIRE_MESSAGES_PREDEF", "Lire les messages prédéfinis"
    DEFINIR_MESSAGES_PREDEF = "DEFINIR_MESSAGES_PREDEF", "Définir les messages prédéfinis"
    POSITION_FIXE = "POSITION_FIXE", "Fixer la position du nœud"
    RETIRER_POSITION_FIXE = "RETIRER_POSITION_FIXE", "Retirer la position fixe"
    REGLER_HEURE = "REGLER_HEURE", "Mettre le nœud à l'heure"
    FAVORI = "FAVORI", "Marquer un nœud comme favori"
    RETIRER_FAVORI = "RETIRER_FAVORI", "Retirer un nœud des favoris"
    IGNORER = "IGNORER", "Ignorer un nœud"
    NE_PLUS_IGNORER = "NE_PLUS_IGNORER", "Ne plus ignorer un nœud"
    OUBLIER_NOEUD = "OUBLIER_NOEUD", "Retirer un nœud de la base"
    VIDER_BASE_NOEUDS = "VIDER_BASE_NOEUDS", "Vider la base des nœuds"
    TRACEROUTE = "TRACEROUTE", "Traceroute vers un nœud (chemin et SNR aller-retour)"


# Opérations d'ÉCRITURE : le firmware exige pour elles une clé de session valide (AdminModule.cpp,
# `checkPassKey`), les lectures en sont dispensées (`messageIsRequest`). Le pont doit donc
# obtenir la clé par une lecture juste avant d'écrire -- voir meshtastic-bridge/admin_meshtastic.py.
TACHES_ADMIN_ECRITURE = frozenset({
    TypeTacheAdminMeshtastic.DEFINIR_CANAL,
    TypeTacheAdminMeshtastic.DEFINIR_PUISSANCE,
    TypeTacheAdminMeshtastic.DEFINIR_MQTT_JSON,
    TypeTacheAdminMeshtastic.DEFINIR_REGLAGES,
    TypeTacheAdminMeshtastic.DEFINIR_NOM,
    TypeTacheAdminMeshtastic.REDEMARRER,
    TypeTacheAdminMeshtastic.DEFINIR_MESSAGES_PREDEF,
    TypeTacheAdminMeshtastic.POSITION_FIXE,
    TypeTacheAdminMeshtastic.RETIRER_POSITION_FIXE,
    TypeTacheAdminMeshtastic.REGLER_HEURE,
    TypeTacheAdminMeshtastic.FAVORI,
    TypeTacheAdminMeshtastic.RETIRER_FAVORI,
    TypeTacheAdminMeshtastic.IGNORER,
    TypeTacheAdminMeshtastic.NE_PLUS_IGNORER,
    TypeTacheAdminMeshtastic.OUBLIER_NOEUD,
    TypeTacheAdminMeshtastic.VIDER_BASE_NOEUDS,
})
# Opérations qui visent un AUTRE nœud que leur cible, désigné par `parametres.node_num`.
TACHES_ADMIN_SUR_UN_NOEUD = frozenset({
    TypeTacheAdminMeshtastic.FAVORI, TypeTacheAdminMeshtastic.RETIRER_FAVORI,
    TypeTacheAdminMeshtastic.IGNORER, TypeTacheAdminMeshtastic.NE_PLUS_IGNORER,
    TypeTacheAdminMeshtastic.OUBLIER_NOEUD,
})

# Longueurs imposées par le firmware pour l'identité d'un nœud, en OCTETS et non en caractères :
# un seul emoji ou deux lettres accentuées suffisent à dépasser le nom court, et le firmware
# tronquerait en silence.
NOM_LONG_MAX_OCTETS = 39
NOM_COURT_MAX_OCTETS = 4

# Puissance d'émission, en dBm. 27 dBm (500 mW) est le plafond de la bande 869,4-869,65 MHz
# utilisée par la région EU_868, sous réserve d'un rapport cyclique de 10 % (décision ERC 70-03,
# reprise par l'ARCEP). Le firmware ne vérifie PAS cette valeur dans AdminModule (vérifié dans le
# code le 06/11/2026) : c'est donc ici qu'on la borne, pas ailleurs.
#
# Deux plafonds, une seule règle (révision du 09/11/2026) : jusqu'à PUISSANCE_MAX_DBM la demande
# passe seule ; au-delà, jusqu'à PUISSANCE_MAX_ABSOLUE_DBM, elle exige la confirmation
# réglementaire explicite, comme les autres réglages qui décident de ce qui part dans l'air (voir
# core/mesh_reglages.py). 36 dBm est le plafond de la région la plus permissive de la table du
# firmware (NZ_865) : c'est une borne de cohérence, pas une autorisation.
PUISSANCE_MAX_DBM = 27
PUISSANCE_MAX_ABSOLUE_DBM = 36
PUISSANCE_MIN_DBM = 1


class TacheAdminMeshtastic(EnvironmentScopedModel):
    """Une opération d'administration à distance sur un nœud Meshtastic, mise en file ici et
    exécutée par le pont (meshtastic-bridge/admin_meshtastic.py).

    Pourquoi une file et pas un appel synchrone : l'opération traverse la radio. Elle met de
    quelques secondes à plusieurs minutes, peut ne jamais aboutir si le nœud dort, et c'est le
    pont -- pas Django -- qui tient la connexion à l'appareil passerelle.

    **Ce qui conditionne tout, côté firmware** (lu dans `AdminModule::handleReceivedProtobuf` le
    06/11/2026, pas dans la documentation qui ne le dit pas) : un message d'administration venant
    d'un AUTRE nœud n'est accepté que dans deux cas.

    1. Il est chiffré par clé publique (`pki_encrypted`) et la clé publique de l'émetteur est
       l'une des TROIS que le nœud cible porte dans `config.security.admin_key` (comparaison
       octet par octet sur 32 octets). Sinon : `ADMIN_PUBLIC_KEY_UNAUTHORIZED`.
    2. Il arrive sur un canal nommé « admin » avec `admin_channel_enabled` -- mécanisme
       historique, sans aucune vérification de clé, que ce projet n'utilise pas : il donne
       l'administration à quiconque possède la PSK de ce canal.

    Conséquence pratique : **administrer un nœud suppose d'avoir posé au préalable la clé
    publique de l'appareil passerelle dans `security.admin_key` de ce nœud**, avec l'application
    Meshtastic officielle, une fois, en le tenant en main. Ce n'est pas un défaut de ce code :
    c'est la seule chose qui empêche n'importe qui de reconfigurer vos relais par radio. La clé
    à poser est affichée sur la page d'administration (CompagnonMeshtastic.cle_publique_appareil_hex).

    `reponse` est chiffrée au repos : une configuration lue peut contenir la PSK WiFi de
    l'appareil (`config.network`) ou des clés de canal (`get_channel_response`), et le projet ne
    stocke rien de tel en clair."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Passerelle qui exécutera la tâche : c'est SON pont qui relève la file, et c'est SA clé
    # publique d'appareil que le nœud cible doit autoriser.
    compagnon = models.ForeignKey(
        CompagnonMeshtastic, on_delete=models.CASCADE, related_name="taches_admin",
    )

    # Nœud visé. Vide = la passerelle elle-même : le firmware traite alors le message comme
    # local (`mp.from == 0`) et n'exige NI clé d'administration NI clé de session. C'est le seul
    # cas qui marche sans aucun provisionnement préalable.
    node_num_cible = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text="Vide = l'appareil passerelle lui-même (aucune autorisation préalable requise).",
    )

    type_tache = models.CharField(max_length=30, choices=TypeTacheAdminMeshtastic.choices)

    # Paramètres de l'opération, ex. {"puissance_dbm": 20}. Jamais de secret ici (voir les
    # opérations volontairement absentes de TypeTacheAdminMeshtastic) : pas de chiffrement.
    parametres = models.JSONField(null=True, blank=True)

    statut = models.CharField(
        max_length=12, choices=StatutTacheAdminMeshtastic.choices,
        default=StatutTacheAdminMeshtastic.EN_ATTENTE,
    )

    tentatives = models.PositiveSmallIntegerField(default=0)

    # Réponse brute, rendue lisible par le pont puis sérialisée en JSON. Chiffrée : voir docstring.
    reponse = EncryptedTextField(null=True, blank=True)

    erreur = models.TextField(null=True, blank=True)

    demande_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True, related_name="taches_admin_meshtastic",
        help_text="Qui a demandé l'opération — une écriture sur un relais doit être imputable.",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    date_prise = models.DateTimeField(null=True, blank=True, help_text="Quand le pont l'a prise en charge.")
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["statut", "compagnon"]),
            models.Index(fields=["-date_creation"]),
        ]

    @property
    def est_ecriture(self):
        return self.type_tache in TACHES_ADMIN_ECRITURE

    def __str__(self):
        cible = f"{self.node_num_cible:08x}" if self.node_num_cible else "passerelle"
        return f"{self.get_type_tache_display()} -> {cible} ({self.statut})"




class EtatNoeudEquipe(models.TextChoices):
    EN_RESERVE = "EN_RESERVE", "En réserve"
    CONFIE = "CONFIE", "Confié à un intervenant"
    HORS_SERVICE = "HORS_SERVICE", "Hors service"


class NoeudEquipe(EnvironmentScopedModel):
    """Nœud radio dédié d'une équipe (25/11/2026, vision d'Olivier F4GLD) : un boîtier qui ne sert
    qu'à cette équipe, configuré (canaux d'urgence 5-6-7 : crise, équipe, commune) avant d'être
    confié à un intervenant, par Bluetooth depuis l'application ou à distance par la passerelle
    (clé d'admin, Meshtastic 2.5+). L'identifiant radio est public par nature (il passe en clair
    sur l'air)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    equipe = models.ForeignKey("Team", on_delete=models.CASCADE, related_name="noeuds_dedies")
    protocole = models.CharField(max_length=10, choices=[("MESHTASTIC", "Meshtastic"), ("MESHCORE", "MeshCore")])
    #: Meshtastic : numéro de nœud en hexadécimal (« a1b2c3d4 ») ; MeshCore : clé publique (hex).
    identifiant = models.CharField(max_length=64)
    nom = models.CharField(max_length=40, blank=True, default="")
    appareil = models.ForeignKey("AppareilStock", on_delete=models.SET_NULL, null=True, blank=True, related_name="noeuds_equipe")
    etat = models.CharField(max_length=12, choices=EtatNoeudEquipe.choices, default=EtatNoeudEquipe.EN_RESERVE)
    confie_a = models.ForeignKey("User", on_delete=models.SET_NULL, null=True, blank=True, related_name="noeuds_equipe_confies")
    configure_le = models.DateTimeField(null=True, blank=True)
    #: Version du plan d'urgence écrite sur le nœud : comparée au plan actuel (« à jour »).
    version_configuree = models.CharField(max_length=12, blank=True, default="")
    moyen_configuration = models.CharField(max_length=12, blank=True, default="")   # BLUETOOTH / A_DISTANCE
    remarque = EncryptedTextField(blank=True, null=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["environment", "protocole", "identifiant"],
                                               name="noeud_equipe_unique")]

    def __str__(self):
        return f"{self.nom or self.identifiant} ({self.protocole})"

class ConfigurationNoeudMeshtastic(EnvironmentScopedModel):
    """Dernière configuration relevée sur un nœud par une tâche d'administration.

    Une ligne par nœud, remplacée à chaque relevé : on veut l'état courant du réseau, pas son
    historique. (Un historique se reconstruirait au besoin depuis les tâches, qui gardent leur
    réponse.)

    Rien n'est chiffré ici, à la différence de `TacheAdminMeshtastic.reponse` : ce sont des
    caractéristiques radio, aucune donnée personnelle. Et `puissance_emission_dbm` doit rester
    un nombre lisible par l'ORM -- `core/analyse_liaisons.py` s'en sert pour corriger l'écart de
    SNR, et un champ chiffré par Fernet n'est ni comparable ni agrégeable en SQL."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    node_num = models.PositiveBigIntegerField()

    # Le relevé qui compte pour l'analyse d'asymétrie : sans lui, la correction de puissance est
    # nulle et la détection de relais sourd confond « sourd » et « voisin qui émet plus fort ».
    # ATTENTION : 0 n'est pas « 0 dBm ». Le firmware interprète tx_power = 0 comme « applique le
    # maximum autorisé pour la région » (RadioInterface::getTxPower), c'est donc une puissance
    # INCONNUE de nous. core/analyse_liaisons.py traite 0 comme absent, et l'interface l'affiche
    # « maximum de la région » et non « 0 dBm ».
    puissance_emission_dbm = models.SmallIntegerField(
        null=True, blank=True,
        help_text="dBm. 0 = le firmware applique le maximum de la région : puissance inconnue.",
    )

    region = models.CharField(max_length=20, blank=True)
    modem_preset = models.CharField(max_length=30, blank=True)
    hop_limit = models.PositiveSmallIntegerField(null=True, blank=True)
    role = models.CharField(max_length=30, blank=True)
    firmware_version = models.CharField(max_length=40, blank=True)
    hardware_model = models.CharField(max_length=40, blank=True)

    releve_par = models.ForeignKey(
        CompagnonMeshtastic, on_delete=models.SET_NULL, null=True, blank=True, related_name="configurations_relevees",
    )

    date_releve = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["node_num", "environment"], name="uq_configuration_noeud_meshtastic",
            ),
        ]

    def __str__(self):
        return f"Config {self.node_num:08x} ({self.puissance_emission_dbm} dBm)"
