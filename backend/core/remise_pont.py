"""Ce que les ponts radio joignent à un message entendu qu'ils remettent au serveur (23/12/2026).

Les ponts gardent sur disque les messages entendus tant que le serveur ne les a pas acceptés
(meshcore-bridge/stockage_local.py, meshtastic-bridge/stockage_local.py) et les représentent
avec deux champs de plus :

- `cle_pont` : la même à chaque nouvel essai. Une réponse perdue (502, coupure) faisait
  enregistrer deux fois le même message direct ; elle sert ici d'identifiant de dépôt
  (core/depot_unique.py), propre au compte du pont qui l'envoie ;
- `entendu_le` : l'heure où la radio l'a entendu. Un message remis après une coupure était daté
  de sa remise. Bornée : jamais dans le futur, jamais plus de JOURS_MAX en arrière.
"""
import datetime
import uuid

from django.utils import timezone
from django.utils.dateparse import parse_datetime

JOURS_MAX = 7
_ESPACE = uuid.UUID("6f1b3c1e-2b8f-4f6e-9a51-3d0c7e2a9b11")


def identifiant_de_pont(request):
    """Un identifiant de dépôt tiré de `cle_pont` et du compte appelant, sinon None."""
    donnees = request.data if hasattr(request.data, "get") else {}
    cle = str(donnees.get("cle_pont") or "").strip()
    utilisateur = getattr(request, "user", None)
    if not cle or not getattr(utilisateur, "is_authenticated", False):
        return None
    return uuid.uuid5(_ESPACE, f"{utilisateur.pk}|{cle[:200]}")


def heure_entendue(request):
    """`entendu_le` lu et borné, ou None."""
    donnees = request.data if hasattr(request.data, "get") else {}
    brut = donnees.get("entendu_le")
    if not brut:
        return None
    try:
        date = parse_datetime(str(brut))
    except (TypeError, ValueError):
        return None
    if date is None:
        return None
    if timezone.is_naive(date):
        date = timezone.make_aware(date, datetime.timezone.utc)
    maintenant = timezone.now()
    return max(min(date, maintenant), maintenant - datetime.timedelta(days=JOURS_MAX))


def dater(request, message):
    """Pose `date_creation` = l'heure entendue sur un message ENTRANT qui vient d'être créé."""
    from .models import DirectionMessageMesh

    if getattr(message, "direction", None) != DirectionMessageMesh.ENTRANT:
        return
    date = heure_entendue(request)
    if date is None or not hasattr(message, "date_creation"):
        return
    type(message).objects.filter(pk=message.pk).update(date_creation=date)
    message.date_creation = date
