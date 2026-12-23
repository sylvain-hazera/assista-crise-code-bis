# Réseau radio : accès, rattachement de nœuds, couverture, plan de canaux, salons Matrix.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.utils import timezone
from django.db import models
from .crypto_fields import EncryptedTextField
from .models_base import EnvironmentScopedModel
from .models_meshcore import CompagnonMeshCore
from .models_comptes import User


class TypeSalonEquipe(models.TextChoices):
    """Les deux salons que porte toute équipe.

    INTERVENANTS est le salon de l'équipe entière, encadrement compris : un encadrant absent du
    salon de terrain ne voit pas ce qui s'y dit.

    ENCADREMENT réunit l'encadrement de l'équipe **et celui de ses équipes filles directes**,
    un seul niveau — « n-1 » (arbitrage du 11/11/2026). Chaque échelon parle à celui
    immédiatement en dessous. La remontée récursive avait d'abord été écrite puis écartée : elle
    faisait du salon national la réunion de tous les encadrants du pays, ce qui n'est plus un
    salon de commandement mais une liste de diffusion.

    Voir SalonMatrixEquipeSerializer.get_membres, qui calcule les deux."""

    INTERVENANTS = "INTERVENANTS", "Intervenants"
    ENCADREMENT = "ENCADREMENT", "Encadrement"


class SalonMatrixEquipe(EnvironmentScopedModel):
    """Salon Matrix privé d'une équipe, activé à la demande
    (TeamViewSet.provisionner_salon_matrix). room_id vide tant que matrix-bridge ne l'a pas
    créé ; les membres sont ensuite resynchronisés en continu.

    **Plusieurs salons par équipe depuis le 11/11/2026** : c'était un OneToOneField, une équipe
    n'avait qu'un salon. Les lignes existantes sont devenues INTERVENANTS par la migration, et
    c'est le seul choix qui ne détruit rien — l'unique salon d'une équipe était déjà celui de
    l'équipe entière, il garde donc son room_id, son historique et ses membres.

    Même motif que SalonMatrixInstitution (type + contrainte d'unicité), qui portait déjà deux
    salons par institution."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    equipe = models.ForeignKey(
        "Team", on_delete=models.CASCADE, related_name="salons_matrix",
    )

    type = models.CharField(
        max_length=12, choices=TypeSalonEquipe.choices,
        default=TypeSalonEquipe.INTERVENANTS,
    )

    # Vide = le salon de tous les jours. Renseigné = le salon de l'équipe POUR CETTE CRISE.
    # Règle posée par Sylvain le 16/11/2026 : « un salon par crise, et les messages hors crise
    # ne suivent pas » -- alors même qu'une équipe permanente se réutilise d'une crise à
    # l'autre. C'est donc le salon, et non l'équipe, qui est propre à la crise. Seul le salon
    # INTERVENANTS a une variante par crise (voir core/salons_de_crise.py).
    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, null=True, blank=True, related_name="salons_equipe",
    )

    room_id = models.CharField(
        max_length=255, null=True, blank=True,
        help_text="Identifiant Matrix du salon (ex: !abc123:matrix.assista-crise.local), posé par le pont à la création.",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    derniere_synchronisation = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # Un seul salon de tous les jours par équipe et par type…
            models.UniqueConstraint(fields=['equipe', 'type'], condition=models.Q(crise__isnull=True),
                                    name='unique_salon_matrix_equipe_type'),
            # … et un seul par crise.
            models.UniqueConstraint(fields=['equipe', 'type', 'crise'], condition=models.Q(crise__isnull=False),
                                    name='unique_salon_matrix_equipe_type_crise'),
        ]

    def __str__(self):
        suffixe = f" — {self.crise.name}" if self.crise_id else ""
        return f"Salon Matrix {self.get_type_display()} de {self.equipe.name}{suffixe}"


class SalonMatrixMission(EnvironmentScopedModel):
    """Salon Matrix d'une mission : « 1 mission = 1 canal » (règle posée par Sylvain le
    16/11/2026). Il réunit les membres de toutes les équipes affectées à la mission, encadrement
    compris -- une mission peut mobiliser plusieurs équipes, et c'est le seul endroit où elles se
    parlent sans passer par leurs salons respectifs.

    Créé automatiquement avec la mission (voir core/salons_matrix.py). Tant que la mission n'est
    pas terminée, le pont en tient la composition à jour ; ensuite le salon reste, avec son
    historique, mais n'est plus synchronisé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mission = models.OneToOneField("Mission", on_delete=models.CASCADE, related_name="salon_matrix")
    room_id = models.CharField(
        max_length=255, null=True, blank=True,
        help_text="Identifiant Matrix du salon, posé par le pont à la création.",
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    derniere_synchronisation = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Salon Matrix de la mission {self.mission.titre}"


class TypeSalonInstitution(models.TextChoices):
    """PERMANENTS : personnel de l'institution ; BENEVOLES : membres de ses équipes actives ;
    ANNONCES : tout le monde, mais seul le bureau y écrit.

    ANNONCES, demandé le 13/11/2026, n'est pas un troisième salon de discussion : c'est une
    **diffusion**. Tout membre de l'association le reçoit, et seuls les membres du bureau
    (`ContactInstitution.membre_bureau`) peuvent y publier — techniquement, un niveau de
    pouvoir Matrix de 50 pour eux et 0 pour les autres (voir matrix-bridge).

    Pourquoi un salon à part plutôt qu'une consigne dans le salon « Bénévoles mobilisés » :
    une annonce qui compte (convocation, consigne de sécurité, information d'assemblée
    générale) doit être lisible sans remonter trente messages de coordination. Et une consigne
    de politesse ne tient pas en situation : c'est au salon de garantir le silence, pas aux
    gens.

    L'inverse — un salon où l'on peut répondre — reste BENEVOLES : la diffusion ne remplace
    pas la conversation, elle la décharge."""
    PERMANENTS = "PERMANENTS", "Permanents"
    BENEVOLES = "BENEVOLES", "Bénévoles mobilisés"
    ANNONCES = "ANNONCES", "Annonces de l'association"


class SalonMatrixInstitution(EnvironmentScopedModel):
    """Salons Matrix généraux d'une institution (permanents, bénévoles mobilisés), dont la
    composition est recalculée en continu par matrix-bridge."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="salons_matrix",
    )

    type = models.CharField(max_length=15, choices=TypeSalonInstitution.choices)

    room_id = models.CharField(
        max_length=255, null=True, blank=True,
        help_text="Identifiant Matrix du salon, posé par le pont à la création.",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    derniere_synchronisation = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['institution', 'type'], name='unique_salon_matrix_institution_type'),
        ]

    def __str__(self):
        return f"Salon Matrix {self.get_type_display()} de {self.institution.nom}"


class TransportRelais(models.TextChoices):
    USB = "USB", "USB (Web Serial)"
    BLE = "BLE", "Bluetooth (Web Bluetooth)"
    # Meshtastic seulement : l'API HTTP du nœud. MeshCore en Wi-Fi parle du TCP brut, qu'aucun
    # navigateur ne sait ouvrir.
    WIFI = "WIFI", "Réseau local (HTTP du nœud)"


class DiffusionCanalMeshtastic(EnvironmentScopedModel):
    """« CETTE passerelle a émis CE message de canal » (core/canaux_locaux.py).

    Le statut d'un message de canal est global : la première passerelle qui l'émettait le
    marquait envoyé, et les autres ne le recevaient plus. Pour un canal de crise partagé entre
    deux communes, une seule des deux passerelles locales l'aurait émis — l'autre commune ne
    l'entendait pas. Une ligne par couple (message, passerelle) rend chaque diffusion locale
    indépendante.

    Notée quand la passerelle PREND le message, pas quand elle confirme l'avoir émis : le pont
    Python d'un satellite marque l'envoi sans dire quelle passerelle l'a fait, et attendre sa
    confirmation ferait renvoyer le même message à chaque relève."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.ForeignKey("MessageCanalMeshtastic", on_delete=models.CASCADE,
                                related_name="diffusions")
    compagnon = models.ForeignKey("CompagnonMeshtastic", on_delete=models.CASCADE,
                                  related_name="diffusions_canal")
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["message", "compagnon"],
                                    name="diffusion_canal_unique_par_passerelle"),
        ]


class SessionRelaisNavigateur(EnvironmentScopedModel):
    """Un poste qui relaie une radio depuis son navigateur (voir core/relais_navigateur.py).

    Existe pour trois raisons, toutes opérationnelles :

    1. **savoir qui relaie quoi** — sinon une radio apparaît active sans qu'on sache d'où ;
    2. **empêcher deux relais sur la même radio**, qui enverraient chaque message en double ;
    3. **nettoyer les sessions mortes** : une page web n'annonce pas sa fermeture de façon
       fiable — onglet tué, portable en veille, Wi-Fi coupé. Sans battement ni ménage, une
       radio resterait marquée relayée indéfiniment.

    Ce n'est pas un jeton d'authentification : l'appelant est authentifié normalement, et la
    session dit seulement qu'il a déclaré relayer CE companion. Le droit de le faire est
    recalculé à chaque appel (`peut_relayer`), jamais porté par la session — un membre sorti de
    l'institution perd la main immédiatement, sans attendre l'expiration."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Exactement l'un des deux (contrainte ci-dessous). Deux clés étrangères plutôt qu'une clé
    # générique : on garde l'intégrité référentielle et la suppression en cascade, et deux
    # protocoles ne justifient pas `contenttypes`.
    compagnon = models.ForeignKey(
        "CompagnonMeshCore", on_delete=models.CASCADE, related_name="sessions_relais",
        null=True, blank=True,
    )
    compagnon_meshtastic = models.ForeignKey(
        "CompagnonMeshtastic", on_delete=models.CASCADE, related_name="sessions_relais",
        null=True, blank=True,
    )

    # Par où le navigateur parle à la radio. Porté par la session et non par le companion :
    # la même radio peut passer de l'USB au Bluetooth d'une intervention à l'autre.
    transport = models.CharField(max_length=4, choices=TransportRelais.choices,
                                 default=TransportRelais.USB)

    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="sessions_relais",
    )

    ouverte_le = models.DateTimeField(auto_now_add=True)

    # Battu à chaque cycle de relais. C'est LUI qui fait foi pour « cette session est vivante »,
    # pas `fermee_le` : une fermeture propre est l'exception, pas la règle.
    dernier_contact = models.DateTimeField(auto_now_add=True, db_index=True)

    #: Le relais sait émettre un paquet de canal MeshCore construit par le serveur (03/12/2026,
    #: annoncé à chaque battement) : alors seulement le serveur lui confie des paquets bruts.
    emission_brute = models.BooleanField(default=False)
    fermee_le = models.DateTimeField(null=True, blank=True)
    motif_fermeture = EncryptedTextField(max_length=120, blank=True)

    # Pour diagnostiquer un relais qui ne marche pas : « Chrome 141 sur Windows » explique
    # beaucoup de choses qu'un identifiant de session n'explique pas.
    user_agent = EncryptedTextField(max_length=255, blank=True)

    # Compteurs de trafic, pour voir d'un coup d'oeil si le relais fait quelque chose.
    trames_recues = models.PositiveIntegerField(default=0)
    trames_envoyees = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-dernier_contact"]
        constraints = [
            models.CheckConstraint(
                name="session_relais_un_seul_compagnon",
                condition=(
                    models.Q(compagnon__isnull=False, compagnon_meshtastic__isnull=True)
                    | models.Q(compagnon__isnull=True, compagnon_meshtastic__isnull=False)
                ),
            ),
        ]

    @property
    def radio(self):
        return self.compagnon or self.compagnon_meshtastic

    def __str__(self):
        return f"Relais {self.radio} par {self.utilisateur}"


class PointAltitude(models.Model):
    """Altitude d'un point, mise en cache (IGN RGE ALTI).

    **Pas cloisonné PROD/DEMO**, volontairement : le relief est le même dans les deux zones, et
    `core/inondation.py` partage déjà ses grilles d'altitude entre elles pour la même raison (et
    pour qu'elles ne divergent pas). Aucune donnée personnelle : une altitude de terrain.

    La clé est arrondie à 1e-4 degré (~11 m) : assez fin pour un profil radio au pas de 100 m,
    assez grossier pour que deux calculs sur le même site retombent sur les mêmes points — c'est
    ce qui rend un recalcul de couverture quasi gratuit, alors que l'API IGN est limitée à
    2,5 requêtes par seconde.

    Clé TEXTUELLE unique « lat,lon » et non deux colonnes séparées : on relit quelques milliers
    de points d'un coup, et un `filter(cle_lat__in=[...], cle_lon__in=[...])` est un produit
    cartésien, pas une liste de couples — il ramènerait des dizaines de milliers de lignes sans
    rapport. Un seul `cle__in` indexé fait le travail exactement.

    Le relief ne change pas : une ligne n'est jamais à rafraîchir."""

    # « 45.4321,4.3900 » — produite par core/relief_radio.py:_cle, jamais à la main.
    cle = models.CharField(max_length=24, unique=True)
    altitude_m = models.FloatField()

    class Meta:
        indexes = [models.Index(fields=["cle"])]

    def __str__(self):
        return f"{self.cle} : {self.altitude_m} m"


class CalibrationRadio(EnvironmentScopedModel):
    """Écart mesuré entre le modèle de propagation et les liaisons réellement observées.

    C'est ce qui sépare une prévision d'une illustration. Un bilan de liaison théorique se trompe
    de 10 à 20 dB en milieu réel (végétation, bâti, désadaptation d'antenne) ; on compare donc le
    modèle aux `LiaisonMeshtastic` mesurées et on en retient la MÉDIANE de l'écart — pas la
    moyenne, qu'une seule liaison aberrante suffirait à fausser.

    `perte_environnement_db` est nul tant qu'il y a moins de cinq liaisons exploitables : on
    préfère afficher « non calibré » qu'une correction tirée de deux observations.

    Chaque calcul est conservé (une ligne par passage) : voir dériver la calibration dans le
    temps est en soi un signal -- un réseau dont l'écart se dégrade a un problème matériel."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    preset = models.CharField(max_length=20)
    liaisons_retenues = models.PositiveIntegerField(default=0)
    ecart_median_db = models.FloatField(null=True, blank=True)
    perte_environnement_db = models.SmallIntegerField(
        null=True, blank=True,
        help_text="Déduit de l'écart médian, borné à [4, 30] dB. Vide = pas assez de liaisons.",
    )
    # Les quarante liaisons les plus pénalisantes, pour pouvoir vérifier une calibration plutôt
    # que de la croire. Numéros de nœud et SNR seulement : aucune donnée personnelle.
    exemples = models.JSONField(null=True, blank=True)

    date_calcul = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["-date_calcul"])]

    def __str__(self):
        return f"Calibration radio {timezone.localtime(self.date_calcul):%d/%m/%Y} ({self.liaisons_retenues} liaisons)"


class StatutCouvertureRadio(models.TextChoices):
    EN_COURS = "EN_COURS", "Calcul en cours"
    TERMINEE = "TERMINEE", "Terminée"
    ECHEC = "ECHEC", "Échec"


class CouvertureRadioSite(EnvironmentScopedModel):
    """Couverture calculée d'un site d'émission, sur le relief.

    Conservée parce qu'elle coûte : quelques milliers d'interrogations d'altitude, limitées à
    2,5 requêtes par seconde. Le cache de points (`PointAltitude`) rend le RECALCUL rapide, mais
    la première passe sur un site neuf prend de l'ordre d'une minute.

    Un site n'est pas forcément un nœud existant : on calcule aussi des points candidats (un
    château d'eau, un pylône) pour savoir s'ils vaudraient la peine. D'où une position libre
    plutôt qu'une clé étrangère obligatoire.

    `calibre` à faux signale une couverture **non calibrée** : c'est alors une indication de
    relief, pas une prévision, et l'interface doit le dire."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    nom = models.CharField(max_length=120)
    location = gis_models.PointField(srid=4326)
    # Nœud correspondant, quand le site en est un : permet de recalculer la couverture d'un
    # relais existant après un changement de puissance ou d'antenne.
    node_num = models.PositiveBigIntegerField(null=True, blank=True)

    hauteur_antenne_m = models.FloatField(default=6.0)
    hauteur_cible_m = models.FloatField(default=2.0)
    preset = models.CharField(max_length=20, default="LONG_FAST")
    puissance_dbm = models.FloatField(default=27.0)
    rayon_max_km = models.FloatField(default=40.0)
    nb_rayons = models.PositiveIntegerField(default=72)
    pas_m = models.PositiveIntegerField(default=500)

    perte_environnement_db = models.FloatField()
    calibre = models.BooleanField(default=False)
    #: Publiée sur la carte ouverte (28/11/2026) : seulement par décision explicite de qui a
    #: l'accès radio. Un site candidat, ou le toit de quelqu'un, ne sort jamais de lui-même.
    publique = models.BooleanField(default=False)

    # [[lat, lon, marge_db, distance_m], ...] : les points ATTEINTS seulement. Les autres ne
    # servent à rien et tripleraient la taille.
    points = models.JSONField(default=list)
    surface_estimee_km2 = models.FloatField(null=True, blank=True)
    points_sans_altitude = models.PositiveIntegerField(
        default=0,
        help_text="Points pour lesquels l'IGN n'a rien renvoyé : au-delà de quelques pourcents, "
                   "la couverture est sous-estimée.",
    )

    # Le statut vit ici et pas dans un second modèle : une couverture EST son propre état de
    # tâche (même rôle que TacheSimulationInondation, mais il n'y a qu'un calcul par site, donc
    # rien à coordonner entre types de tâche). Survit à un changement de page.
    statut = models.CharField(
        max_length=12, choices=StatutCouvertureRadio.choices,
        default=StatutCouvertureRadio.EN_COURS,
    )
    erreur = models.TextField(null=True, blank=True)

    date_lancement = models.DateTimeField(auto_now_add=True)
    date_calcul = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["-date_lancement"]), models.Index(fields=["node_num"])]

    def __str__(self):
        return f"Couverture {self.nom} ({self.surface_estimee_km2} km²)"


class NiveauAccesRadio(models.TextChoices):
    """Trois niveaux, et pas un de plus : ce qui les sépare est QUI subit l'erreur.

    - `AUCUN` : le menu Radio reste visible, mais toute page y renvoie vers /admin/radio, qui
      explique ce qu'il faut (un nœud, ou une passerelle) et permet de demander le droit. Ne
      pas afficher le menu du tout avait été écarté : une commune qui n'a pas encore de radio
      doit pouvoir découvrir qu'elle existe et la demander, sinon le dispositif n'a aucune
      porte d'entrée -- même raisonnement que « Habilitations registre ».
    - `OPERATEUR` : le droit intermédiaire. Lecture de tout le réseau, simulations de
      couverture, et administration **du matériel dont on répond** : ses propres nœuds, et ceux
      de son institution — **passerelle de l'institution comprise** (voir
      `peut_administrer_noeud`). Un particulier qui porte un nœud n'a aucune raison d'être
      institutionnel pour le régler ; une collectivité qui a déployé une passerelle n'a aucune
      raison de demander à quiconque l'autorisation de la régler, c'est elle qui ira la
      rechercher si un réglage la rend muette.
    - `ADMINISTRATEUR` : en plus, n'importe quel nœud et n'importe quelle passerelle, y compris
      celle d'une institution qui aurait perdu la main sur son propre matériel, ou une
      passerelle sans institution renseignée. C'est le recours, pas le régime normal."""

    AUCUN = "AUCUN", "Aucun accès radio"
    OPERATEUR = "OPERATEUR", "Opérateur radio (ses propres nœuds)"
    ADMINISTRATEUR = "ADMINISTRATEUR", "Administration radio complète"


class MoyenAdminRadio(models.TextChoices):
    """Par quoi on est autorisé à administrer un nœud — c'est-à-dire ce qu'on remplit en le
    réclamant (demande du 10/11/2026 : « soit login / mot de passe, soit le répéteur contient la
    clé de xxx »).

    Les deux moyens viennent du firmware MeshCore, pas de nous
    (`examples/simple_repeater/MyMesh.cpp:92-104`) : un mot de passe vide fait vérifier que
    l'émetteur figure dans l'**ACL** du répéteur, sinon le mot de passe est comparé à celui de
    l'administrateur, puis à celui de l'invité.

    `AUCUN` est le cas d'un rattachement Meshtastic : l'autorisation n'y est pas un mot de passe
    mais la clé publique de la passerelle posée dans `security.admin_key` du nœud, qu'on ne peut
    ni lire ni vérifier à distance (voir TacheAdminMeshtastic)."""

    AUCUN = "AUCUN", "Aucun (Meshtastic : clé d'administration posée sur l'appareil)"
    MOT_DE_PASSE = "MOT_DE_PASSE", "Mot de passe d'administration du répéteur"
    ACL = "ACL", "Clé publique de notre companion inscrite dans l'ACL du répéteur"


class StatutPreuveRadio(models.TextChoices):
    """Où en est la démonstration qu'on contrôle vraiment ce nœud.

    Ce qui rend MeshCore différent : la preuve est **faisable**. Un mot de passe se teste avec
    `send_login`, une entrée d'ACL avec `req_status` — tous deux exposés par la bibliothèque
    `meshcore`. On n'accorde donc pas le droit d'écrire sur déclaration ; on le vérifie.

    `NON_VERIFIE` n'est pas un échec : c'est l'état d'un rattachement Meshtastic, où il n'y a
    rien à vérifier à distance, et celui d'un rattachement MeshCore qui vient d'être créé."""

    NON_VERIFIE = "NON_VERIFIE", "Pas encore vérifiée"
    EN_ATTENTE = "EN_ATTENTE", "Vérification en file"
    VERIFIEE = "VERIFIEE", "Contrôle démontré"
    ECHEC = "ECHEC", "Vérification refusée par le nœud"


class RattachementNoeudRadio(EnvironmentScopedModel):
    """« Ce nœud est à nous » — pour le matériel que personne ne porte.

    Comble le trou laissé par la règle du 10/11/2026 (le droit d'écrire suit la propriété) : un
    répéteur sur un château d'eau n'est le nœud personnel de personne, donc il n'était réglable
    que par un administrateur de la plateforme. Il fallait pouvoir le rattacher à une
    institution ou à un compte.

    **Pourquoi un modèle de plus, et pas un champ sur `NoeudUtilisateurMeshtastic` :** celui-là
    répond à une autre question. Il dit « ce nœud EST cette personne », et c'est de lui que le
    pont tire l'expéditeur d'un message reçu. Y rendre `utilisateur` facultatif pour y loger un
    répéteur aurait fait porter deux sens au même champ, et cassé la résolution d'expéditeur.
    Ici on ne dit pas qui est le nœud, on dit **qui en répond**.

    Les deux cibles sont facultatives mais il en faut au moins une (contrainte en base) : un
    rattachement qui ne rattache à rien ne protège ni n'autorise personne, il ne ferait que
    bloquer le `node_num` pour les autres.

    **Ce qu'un rattachement ne donne PAS.** Il ouvre le droit dans *notre* API ; le firmware,
    lui, continue d'exiger que la clé publique de la passerelle figure dans `security.admin_key`
    du nœud visé — ce qui suppose de l'avoir eu en main. Un rattachement abusif ne permet donc
    pas de reconfigurer le matériel d'autrui ; il permet d'essayer, et l'appareil refuse. C'est
    ce qui autorise à laisser un exploitant rattacher lui-même son matériel au lieu de réserver
    le geste à un administrateur, qui ne saurait pas de toute façon à qui appartient quoi.

    **MeshCore change la nature de la preuve** (10/11/2026). Sur Meshtastic, le rattachement est
    une déclaration que seul le firmware démentira. Sur MeshCore, les deux moyens d'administrer
    un répéteur sont *vérifiables à distance* : un mot de passe d'administration se teste avec
    `send_login`, une entrée d'ACL se teste avec `req_status`. Le droit ne s'accorde donc pas sur
    déclaration : on réclame le répéteur, on prouve qu'on le contrôle, et `statut_preuve` porte
    le résultat. Un rattachement MeshCore non vérifié n'ouvre aucune écriture."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Une identité, et une seule, selon le protocole. Meshtastic identifie par un entier 32
    # bits, MeshCore par une clé publique Ed25519 : aucun champ commun n'existe, et en
    # fabriquer un (« identifiant » texte) rendrait impossible la jointure avec
    # NoeudUtilisateurMeshtastic d'un côté et ContactMeshCore de l'autre.
    node_num = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text="Nœud Meshtastic visé. Unique : deux responsables pour un même appareil ne "
                  "veut rien dire, et c'est ce qui rend les conflits visibles plutôt que "
                  "silencieux.",
    )

    pubkey_hex = models.CharField(
        max_length=64, blank=True,
        help_text="Clé publique du nœud MeshCore visé (Ed25519, 64 caractères hexadécimaux).",
    )

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True,
        related_name="noeuds_radio_rattaches",
    )
    utilisateur = models.ForeignKey(
        "User", on_delete=models.CASCADE, null=True, blank=True,
        related_name="noeuds_radio_rattaches",
        help_text="Pour un répéteur qui appartient à une personne (un radioamateur qui en a "
                  "posé un chez lui) et non à une collectivité.",
    )

    libelle = EncryptedTextField(
        max_length=100, blank=True,
        help_text="Comment on l'appelle sur le terrain, ex. « répéteur du château d'eau » — "
                  "le nom annoncé par le firmware ne dit pas toujours où il est.",
    )
    note = EncryptedTextField(blank=True)

    # ── Comment on administre ce nœud, et la preuve qu'on le peut ──────────────
    moyen_admin = models.CharField(
        max_length=14, choices=MoyenAdminRadio.choices, default=MoyenAdminRadio.AUCUN,
    )

    # Mot de passe d'administration du répéteur MeshCore. Chiffré au repos : c'est la clé de
    # l'appareil, et le projet ne stocke rien de tel en clair. Jamais renvoyé par l'API
    # (write_only), et servi au seul pont (EstComptePont) comme les autres secrets radio.
    #
    # Pourquoi le stocker du tout : une tâche d'administration est mise en file et exécutée par
    # le pont des minutes plus tard, parfois après un réessai. Demander le mot de passe à chaque
    # opération supposerait qu'un humain soit là au moment de l'exécution, ce qui n'est pas le
    # cas. L'alternative -- le porter dans la ligne de tâche -- l'étalerait dans la file.
    mot_de_passe = EncryptedTextField(max_length=64, blank=True)

    # Par quel companion on parle à ce nœud. Nécessaire dans les deux cas : c'est ce companion
    # qui ouvre la session (mot de passe), et c'est SA clé publique qui doit figurer dans l'ACL
    # du répéteur (voie ACL).
    compagnon_meshcore = models.ForeignKey(
        CompagnonMeshCore, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="noeuds_administres",
    )

    statut_preuve = models.CharField(
        max_length=12, choices=StatutPreuveRadio.choices, default=StatutPreuveRadio.NON_VERIFIE,
    )
    date_verification = models.DateTimeField(null=True, blank=True)
    erreur_verification = models.TextField(blank=True)

    rattache_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="rattachements_noeuds_radio_poses",
        help_text="Qui l'a rattaché — un rattachement ouvre un droit d'écriture, il doit être "
                  "imputable.",
    )
    date_rattachement = models.DateTimeField(auto_now_add=True)

    @property
    def preuve_faite(self):
        """Vrai quand le contrôle du nœud a été démontré.

        Un rattachement Meshtastic n'a rien à prouver : le firmware refusera de lui-même si la
        clé d'administration n'est pas posée (voir la docstring de la classe). Un rattachement
        MeshCore, lui, n'ouvre l'écriture qu'une fois la session ou l'ACL vérifiée."""
        if self.pubkey_hex:
            return self.statut_preuve == StatutPreuveRadio.VERIFIEE
        return True

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(institution__isnull=False) | models.Q(utilisateur__isnull=False),
                name="ck_rattachement_noeud_radio_une_cible",
            ),
            # Une identité et une seule : un node_num Meshtastic OU une clé publique MeshCore.
            # Les deux à la fois ne désignent pas un appareil, et aucune des deux n'en désigne
            # aucun -- dans les deux cas la ligne ne ferait que bloquer un identifiant.
            models.CheckConstraint(
                condition=(
                    models.Q(node_num__isnull=False) & models.Q(pubkey_hex="")
                    | models.Q(node_num__isnull=True) & ~models.Q(pubkey_hex="")
                ),
                name="ck_rattachement_noeud_radio_une_identite",
            ),
            # L'unicité du node_num était portée par le champ ; elle devient conditionnelle,
            # puisqu'une ligne MeshCore le laisse vide et que NULL n'entre pas dans un index
            # unique de la même façon selon les bases.
            models.UniqueConstraint(
                fields=["node_num"], condition=models.Q(node_num__isnull=False),
                name="uq_rattachement_noeud_radio_node_num",
            ),
            models.UniqueConstraint(
                fields=["pubkey_hex"], condition=~models.Q(pubkey_hex=""),
                name="uq_rattachement_noeud_radio_pubkey",
            ),
        ]
        indexes = [
            models.Index(fields=["institution"]),
            models.Index(fields=["utilisateur"]),
            models.Index(fields=["pubkey_hex"]),
        ]

    def __str__(self):
        cible = self.institution.nom if self.institution_id else (
            self.utilisateur.email if self.utilisateur_id else "?"
        )
        identite = (format(self.node_num, '08x') if self.node_num is not None
                    else self.pubkey_hex[:12])
        return f"{self.libelle or identite} — {cible}"


class StatutDemandeAccesRadio(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente d'instruction"
    ACCORDEE = "ACCORDEE", "Accordée"
    REFUSEE = "REFUSEE", "Refusée"
    RETIREE = "RETIREE", "Retirée"


class DemandeAccesRadio(models.Model):
    """Demande d'accès au domaine radio, et le droit lui-même quand elle est accordée.

    Une seule table pour les deux parce que le droit EST la demande instruite : séparer
    « demande » et « habilitation » obligerait à les garder cohérentes, et la question à
    laquelle il faut pouvoir répondre est « qui a obtenu ce droit, quand, accordé par qui, et
    au vu de quoi ? » -- c'est exactement une demande avec sa décision.

    Rien n'est jamais supprimé : un droit retiré passe en `RETIREE` avec son motif. Un retrait
    par effacement de ligne ferait disparaître la trace de ce qu'on avait accordé.

    **Pas un `EnvironmentScopedModel`, contrairement au reste du domaine radio.** Un droit radio
    porte sur du matériel réel, qui n'existe pas dans la zone de démonstration : le scoper
    aurait créé un droit DEMO sans objet, et obligé chaque lecture du niveau d'accès à connaître
    la zone de la requête. Le niveau se calcule donc sur les seules données PROD (voir
    core/acces_radio.py).

    Le niveau n'est **pas** le seul chemin vers le droit : posséder un nœud personnel actif
    l'ouvre aussi, sans demande. Cette table sert aux cas que le matériel ne prouve pas --
    typiquement l'agent d'une commune qui exploite la passerelle de la collectivité, ou
    l'opérateur à qui on confie la configuration de l'infrastructure."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="demandes_acces_radio",
        help_text="Le demandeur. Pas forcément un compte institutionnel : un bénévole qui "
                  "porte un nœud a besoin de le régler.",
    )

    niveau_demande = models.CharField(
        max_length=14, choices=NiveauAccesRadio.choices, default=NiveauAccesRadio.OPERATEUR,
    )

    # Ce que le demandeur déclare : matériel détenu, rattachement, usage prévu. C'est la seule
    # information dont dispose l'instructeur, elle est donc obligatoire à la création.
    motif = EncryptedTextField(
        help_text="Ce que le demandeur détient ou exploite comme matériel radio, et pour quoi "
                  "faire -- la seule pièce du dossier.",
    )

    statut = models.CharField(
        max_length=12, choices=StatutDemandeAccesRadio.choices,
        default=StatutDemandeAccesRadio.EN_ATTENTE,
    )

    niveau_accorde = models.CharField(
        max_length=14, choices=NiveauAccesRadio.choices, null=True, blank=True,
        help_text="Renseigné à l'octroi. Peut être inférieur au niveau demandé : accorder "
                  "OPERATEUR à qui demandait l'administration complète est une réponse "
                  "légitime, pas un refus.",
    )

    instruite_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="demandes_acces_radio_instruites",
        help_text="SET_NULL et non PROTECT : le droit reste valide si le compte instructeur "
                  "est supprimé, contrairement à une désignation nominative.",
    )
    commentaire_decision = EncryptedTextField(blank=True)

    date_demande = models.DateTimeField(auto_now_add=True)
    date_decision = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["utilisateur", "statut"]),
            models.Index(fields=["-date_demande"]),
        ]

    def __str__(self):
        return f"{self.utilisateur.email} — {self.statut} ({self.niveau_accorde or self.niveau_demande})"


# ── Plans de canaux radio (17/12/2026) ─────────────────────────────────────────────────────
#
# Demande d'une association relayée par Sylvain : gérer le parc radio (portables, mobiles,
# fixes) et les plans de canaux, y compris en mode avancé pour les spécialistes : mesh,
# PMR446, CB, et aussi radioamateur, PMR professionnel et DMR -- ces trois derniers réservés aux
# personnes titulaires d'un certificat ou d'une autorisation, ce que la plateforme rappelle sans
# l'interdire. Un canal = une mémoire de la radio ; le plan s'exporte en fichier CHIRP.

class FamilleCanal(models.TextChoices):
    PMR446 = "PMR446", "PMR446"
    CB = "CB", "CB"
    AMATEUR = "AMATEUR", "Radioamateur"
    PRO = "PRO", "PMR professionnel"
    DMR = "DMR", "DMR"


class PlanCanaux(EnvironmentScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="plans_canaux")
    nom = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    #: Monte à chaque modification des canaux : une radio programmée avec une version plus
    #: ancienne est « à reprogrammer ».
    version = models.PositiveIntegerField(default=1)
    #: Réglages mesh du plan : {"meshtastic": {region, preset, slot}, "meshcore": {frequence, bw, sf, cr}}.
    mesh = models.JSONField(default=dict, blank=True)
    actif = models.BooleanField(default=True)
    #: Le plan de la structure (17/12/2026) : un seul par structure. Il range les canaux
    #: d'urgence des radios des membres (ancienne page « Canaux des radios des membres ») et sert
    #: aux radios sans plan désigné.
    par_defaut = models.BooleanField(default=False)
    #: Proposé aux autres structures, qui peuvent s'aligner dessus (elles en reçoivent les clés).
    partage = models.BooleanField(default=False)
    #: Aligné sur le plan d'une autre structure : copie faite à `aligne_version` de ce plan ;
    #: « réaligner » recopie quand il a changé.
    aligne_sur = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="alignes")
    aligne_version = models.PositiveIntegerField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nom"]


class CanalPlan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(PlanCanaux, on_delete=models.CASCADE, related_name="canaux")
    #: Le numéro de mémoire dans la radio.
    position = models.PositiveSmallIntegerField()
    nom = models.CharField(max_length=16, blank=True, default="")
    famille = models.CharField(max_length=8, choices=FamilleCanal.choices)
    #: Fréquence de réception, en MHz.
    frequence = models.DecimalField(max_digits=10, decimal_places=5)
    #: "" (simplex), "+" / "-" (relais, avec `decalage` en MHz), "split" (`decalage` = fréquence
    #: d'émission), "off" (réception seule).
    duplex = models.CharField(max_length=5, blank=True, default="")
    decalage = models.DecimalField(max_digits=10, decimal_places=5, null=True, blank=True)
    mode = models.CharField(max_length=4, default="FM")
    tonalite_tx = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    tonalite_rx = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    dcs_tx = models.PositiveSmallIntegerField(null=True, blank=True)
    dcs_rx = models.PositiveSmallIntegerField(null=True, blank=True)
    dcs_polarite = models.CharField(max_length=2, default="NN")
    puissance = models.CharField(max_length=10, blank=True, default="")
    dmr_couleur = models.PositiveSmallIntegerField(null=True, blank=True)
    dmr_slot = models.PositiveSmallIntegerField(null=True, blank=True)
    dmr_groupe = models.PositiveIntegerField(null=True, blank=True)
    commentaire = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["plan", "position"], name="canal_plan_position_unique")]


class EmplacementMesh(models.Model):
    """Un emplacement de canal Meshtastic (0 à 7, 0 = canal primaire) ou MeshCore (0 à 39) dans
    un plan de canaux (17/12/2026). Voir core/emplacements_plan.py pour les genres :

    - ROLE : rempli par l'application selon la personne (alertes crises, crise, équipe, commune) ;
    - COMMUNAUTAIRE : Fr_Balise, Fr_EMCOM, canal par défaut, Public MeshCore, #ac-crises ;
    - OUVERT : un « #nom », clé tirée du nom ;
    - PRIVE : nom et clé (saisie ou générée), chiffrée ici ;
    - CANAL : un canal de la structure déjà en base (repris d'une passerelle…).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(PlanCanaux, on_delete=models.CASCADE, related_name="emplacements_mesh")
    protocole = models.CharField(max_length=10, choices=[("MESHTASTIC", "Meshtastic"), ("MESHCORE", "MeshCore")])
    emplacement = models.PositiveSmallIntegerField()
    genre = models.CharField(max_length=14)
    role = models.CharField(max_length=10, blank=True, default="")
    nom = models.CharField(max_length=31, blank=True, default="")
    cle_hex = EncryptedTextField(max_length=64, null=True, blank=True)
    canal_id = models.UUIDField(null=True, blank=True)
    libelle = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        ordering = ["protocole", "emplacement"]
        constraints = [models.UniqueConstraint(fields=["plan", "protocole", "emplacement"], name="emplacement_mesh_unique")]


class PreuveNoeud(EnvironmentScopedModel):
    """Une preuve de détention demandée pour un nœud radio (22/12/2026, core/preuve_noeud.py) :
    un nombre à faire signer par le nœud, ou un code que le nœud reçoit par radio."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey("User", on_delete=models.CASCADE, related_name="preuves_noeud")
    protocole = models.CharField(max_length=10)
    pubkey_hex = models.CharField(max_length=64, blank=True, default="")
    node_num = models.PositiveBigIntegerField(null=True, blank=True)
    nonce_hex = models.CharField(max_length=64)
    code = models.CharField(max_length=6)
    code_par_radio = models.BooleanField(default=False)
    essais = models.PositiveSmallIntegerField(default=0)
    expire_le = models.DateTimeField()
    prouve_le = models.DateTimeField(null=True, blank=True)
    methode = models.CharField(max_length=12, blank=True, default="")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["utilisateur", "cree_le"], name="ix_preuve_noeud_compte")]
