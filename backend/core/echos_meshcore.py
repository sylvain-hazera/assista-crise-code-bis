"""L'écho de nos messages de canal MeshCore émis en brut (03/12/2026).

Un paquet émis en inondation est relayé : la radio qui l'a émis l'entend revenir, et les autres
passerelles et les observateurs MQTT aussi. L'empreinte du paquet (`emission_meshcore`) ne change
pas d'un relais à l'autre, seul le chemin s'allonge. Reconnaître nos empreintes dans les trames
entendues dit donc que le message est **parti sur le réseau**, par combien de sauts et par quels
relais (préfixes du chemin) — ce que CoreScope montre pour chaque paquet. Vu le 03/12/2026 : un
message de SH5 revenu par 1 puis 3 sauts.

Appelé pour chaque trame décodée, par les deux chemins d'ingestion (trames de nos companions,
`observations_meshcore.ingerer_trames`, et observateurs MQTT,
`ingestion_observateurs_meshcore.ingerer_paquet`). Les empreintes à surveiller sont gardées en
mémoire quelques secondes : pas une requête par trame.
"""
import logging
import time

from django.utils import timezone

logger = logging.getLogger(__name__)

#: Combien de temps après sa création on guette encore l'écho d'un message.
FENETRE_ECHO_S = 2 * 3600
#: Durée de vie de la liste des empreintes guettées, en mémoire.
CACHE_S = 15
RELAIS_MAX = 12
TYPE_GRP_TXT = 0x05

_cache = {"jusqu_a": 0.0, "empreintes": {}}


def _empreintes_guettees():
    from .models import DirectionMessageMesh, MessageCanalMeshCore

    if time.monotonic() < _cache["jusqu_a"]:
        return _cache["empreintes"]
    depuis = timezone.now() - timezone.timedelta(seconds=FENETRE_ECHO_S)
    guettees = {}
    for pk, empreintes in MessageCanalMeshCore.objects.filter(
            direction=DirectionMessageMesh.SORTANT, date_creation__gte=depuis,
    ).exclude(empreintes_paquets=[]).values_list("pk", "empreintes_paquets"):
        for e in empreintes or []:
            guettees[e] = pk
    _cache.update(jusqu_a=time.monotonic() + CACHE_S, empreintes=guettees)
    return guettees


def oublier_cache():
    _cache.update(jusqu_a=0.0, empreintes={})


#: Longueur des préfixes de clé gardés pour dire qui a entendu l'écho.
PREFIXE_ENTENDU = 16
ENTENDU_MAX = 40


def noter(decode, maintenant=None, recepteur=None):
    """Si cette trame décodée est l'écho d'un de nos paquets, le note sur le message. Rend l'id
    du message, ou None. `recepteur` : clé de la radio ou de l'observateur qui l'a entendue."""
    from .emission_meshcore import empreinte_paquet
    from .models import MessageCanalMeshCore

    if not decode or decode.get("entete", {}).get("nom_charge") != "GRP_TXT":
        return None
    guettees = _empreintes_guettees()
    if not guettees:
        return None
    try:
        empreinte = empreinte_paquet(bytes.fromhex(decode["brut"]))
    except (KeyError, ValueError, IndexError):
        return None
    pk = guettees.get(empreinte)
    if pk is None:
        return None
    chemin = decode.get("chemin") or {}
    sauts = int(chemin.get("nombre_sauts") or 0)
    relais = [s for s in chemin.get("sauts") or [] if s]
    message = MessageCanalMeshCore.objects.filter(pk=pk).only(
        "echo_le", "echo_sauts", "echo_relais", "echo_entendu_par").first()
    if message is None:
        return None
    maj = {}
    if message.echo_le is None:
        maj["echo_le"] = maintenant or timezone.now()
    if sauts and (message.echo_sauts or 0) < sauts:
        maj["echo_sauts"] = sauts
    connus = list(message.echo_relais or [])
    nouveaux = [r for r in relais if r not in connus]
    if nouveaux:
        maj["echo_relais"] = (connus + nouveaux)[:RELAIS_MAX]
    qui = (recepteur or "").lower()[:PREFIXE_ENTENDU]
    entendu_par = list(message.echo_entendu_par or [])
    if len(qui) == PREFIXE_ENTENDU and qui not in entendu_par and len(entendu_par) < ENTENDU_MAX:
        maj["echo_entendu_par"] = entendu_par + [qui]
    if maj:
        MessageCanalMeshCore.objects.filter(pk=pk).update(**maj)
    return pk
