"""Relais radio de la position (30/11/2026, décision de Sylvain).

Un intervenant engagé envoie sa position par la data : toutes les 5 min en mouvement, toutes les
30 min à l'arrêt. Si le contact data est perdu avec son téléphone, au bout de 5 minutes sa
position est demandée par radio mesh, s'il a un nœud radio associé à son profil (MeshCore :
télémétrie ; Meshtastic : demande de position), puis toutes les 5 minutes tant que le contact
n'est pas revenu. Au retour de la data, on repasse sur la position par la data.

« Contact data » : la sonnette (sonnette_asgi.py). Le service de terrain la tient ouverte tant que
l'intervenant est engagé, écran éteint compris ; elle note ici, à chaque battement (25 s), le
moment où on l'a vu pour la dernière fois. La position, elle, ne dit rien : à l'arrêt, elle ne
part qu'une fois par demi-heure.

Une personne que la sonnette n'a jamais vue (radio sans application, application ancienne) est
interrogée comme avant, toutes les 5 minutes pendant l'engagement : on ne sait pas mieux.

Seuls les nœuds entendus par le companion dans les dernières 24 h sont interrogés.

Tout ce qui est gardé dans Redis : des identifiants et des horodatages, rien de lisible.
"""
import time

from django.db.models import Q

PERDU_APRES_S = 300          # contact data perdu depuis 5 min : on passe à la radio
DEMANDE_TOUTES_LES_S = 300   # une demande radio par nœud toutes les 5 min, pas plus
VU_GARDE_S = 12 * 3600
# Un nœud que le companion n'a pas entendu depuis 24 h n'est pas sur le réseau : lui demander sa
# position ne sert à rien et charge le canal (souvent public) pour rien (30/11/2026).
ENTENDU_DEPUIS_H = 24


def entendu_depuis():
    import datetime

    from django.utils import timezone
    return timezone.now() - datetime.timedelta(hours=ENTENDU_DEPUIS_H)


def cle_vu(utilisateur_id):
    return f"sonnette-vu:{utilisateur_id}"


def _redis():
    from .sonnette import _redis as client
    return client()


def utilisateurs_engages_q(prefixe="utilisateur__"):
    """Engagé : son équipe a une mission en cours, ou un engagement déclaré."""
    return (Q(**{f"{prefixe}teams__mission_active__statut": "EN_COURS"})
            | Q(**{f"{prefixe}teams__engagement_debut__isnull": False}))


def etats_contact(utilisateur_ids, maintenant=None):
    """Par personne : "data" (vue il y a moins de 5 min), "perdu" (vue, puis plus rien depuis
    5 min) ou "inconnu" (jamais vue par la sonnette, ou Redis indisponible)."""
    ids = [str(u) for u in utilisateur_ids]
    client = _redis()
    if client is None or not ids:
        return {u: "inconnu" for u in ids}
    maintenant = maintenant or time.time()
    try:
        vus = client.mget([cle_vu(u) for u in ids])
    except Exception:
        return {u: "inconnu" for u in ids}
    etats = {}
    for u, vu in zip(ids, vus):
        if vu is None:
            etats[u] = "inconnu"
        else:
            etats[u] = "data" if maintenant - float(vu) < PERDU_APRES_S else "perdu"
    return etats


def a_interroger(paires, maintenant=None):
    """`paires` : [(identifiant du nœud, utilisateur_id)]. Rend les nœuds à interroger par radio
    maintenant : contact data perdu (ou inconnu), et pas déjà interrogés depuis 5 min. La place
    est prise ici (SET NX) : le pont qui reçoit la liste fait la demande."""
    if not paires:
        return []
    etats = etats_contact({u for _, u in paires}, maintenant)
    client = _redis()
    retenus = []
    for noeud, u in paires:
        if etats.get(str(u)) == "data":
            continue
        if client is not None:
            try:
                if not client.set(f"relais-radio:{noeud}", "1", nx=True, ex=DEMANDE_TOUTES_LES_S):
                    continue
            except Exception:
                pass
        retenus.append(noeud)
    return sorted(set(retenus))


def position_radio_recue(utilisateur_id, location, environment):
    """Une position est arrivée par la radio pour le nœud de cette personne. Elle devient sa
    dernière position connue si le contact data est perdu (ou inconnu) : sinon le téléphone,
    plus précis et plus frais, garde la main."""
    from .models import DernierePositionUtilisateur, HistoriquePositionUtilisateur
    if etats_contact([utilisateur_id]).get(str(utilisateur_id)) == "data":
        return False
    DernierePositionUtilisateur.objects.update_or_create(
        utilisateur_id=utilisateur_id, environment=environment, defaults={"location": location},
    )
    from django.utils import timezone
    HistoriquePositionUtilisateur.objects.create(
        utilisateur_id=utilisateur_id, location=location, environment=environment, horodatage=timezone.now(),
    )
    return True
