# Choix et constantes communs aux radios MeshCore et Meshtastic.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
from django.db import models


PROTOCOLES_RADIO = [("MESHCORE", "MeshCore"), ("MESHTASTIC", "Meshtastic")]


class DirectionMessageMesh(models.TextChoices):
    ENTRANT = "ENTRANT", "Reçu du mesh"
    SORTANT = "SORTANT", "Envoyé vers le mesh"


class StatutMessageMesh(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente d'envoi"
    ENVOYE = "ENVOYE", "Envoyé"
    RECU = "RECU", "Reçu"
    ECHEC = "ECHEC", "Échec"


class ProtocoleMesh(models.TextChoices):
    MESHCORE = "MESHCORE", "MeshCore"
    MESHTASTIC = "MESHTASTIC", "Meshtastic"


class SourceLiaisonMeshtastic(models.TextChoices):
    """D'où vient l'observation d'une liaison. La distinction est essentielle à l'analyse : seuls
    RF et VOISINAGE prouvent qu'un nœud RAPPORTE ce qu'il entend. Un saut de traceroute ne le
    prouve pas — un relais qui ne rapporte rien ferait passer pour « à sens unique » tout ce
    qu'il entend sans le dire (voir core/analyse_liaisons.py)."""
    RF = "RF", "Reçu par une passerelle MQTT (SNR mesuré)"
    VOISINAGE = "VOISINAGE", "Déclaré par un rapport de voisinage (NeighborInfo)"
    TRACEROUTE = "TRACEROUTE", "Saut d'un traceroute"
    # MeshCore (19/11/2026) : deux relais consécutifs du chemin d'un paquet en inondation se
    # sont entendus. Pas de SNR : seule la dernière réception est mesurée.
    CHEMIN = "CHEMIN", "Relais consécutifs d'un chemin MeshCore"

# Nombre de passages du pont avant d'abandonner une tâche. Une opération d'administration
# traverse le mesh et peut échouer parce qu'un relais dormait, pas parce qu'elle est mauvaise.
TENTATIVES_MAX_TACHE_ADMIN = 3

# Au-delà, une tâche laissée EN_COURS est rendue à la file : le pont a redémarré en plein vol.
# Large à dessein -- une lecture de configuration à travers plusieurs sauts prend des minutes.
DELAI_RECLAMATION_TACHE_ADMIN_S = 300


class StatutTacheAdminMeshtastic(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    EN_COURS = "EN_COURS", "En cours"
    TERMINEE = "TERMINEE", "Terminée"
    ECHEC = "ECHEC", "Échec"
