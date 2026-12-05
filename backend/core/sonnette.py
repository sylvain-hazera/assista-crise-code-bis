"""La sonnette (30/11/2026) : prévenir un téléphone qu'il a du nouveau, au lieu qu'il relise tout
le serveur chaque minute.

Le téléphone garde une connexion ouverte et silencieuse vers le service `sonnette` (voir
sonnette_asgi.py) ; quand quelque chose le concerne, on « sonne » : un simple mot sur un canal
Redis propre à la personne (`sonnette:<id>`), relayé tel quel au téléphone, qui relit alors
cette seule partie. Rien d'autre ne transite : ni texte, ni nom, ni donnée personnelle — le
sujet (« messages », « missions »…) et, au plus, un identifiant d'équipe ou de dossier.

Sonner ne doit jamais faire échouer ce qui a déclenché la sonnette : Redis absent, panne,
destinataire introuvable, tout est avalé et journalisé. Le téléphone garde de toute façon une
relève de sécurité (toutes les 15 min) pour ce qu'une sonnette perdue aurait manqué.

Sans SONNETTE_REDIS_URL (tests, poste de développement, satellite), on ne sonne pas.
"""
import json
import logging
import os

from django.db import transaction

logger = logging.getLogger(__name__)

SUJETS = ("messages", "missions", "notifications", "dossiers", "equipes")

_client = None


def _redis():
    global _client
    url = os.environ.get("SONNETTE_REDIS_URL")
    if not url:
        return None
    if _client is None:
        import redis
        from config.redis_auth import url_redis
        _client = redis.Redis.from_url(url_redis(url), socket_timeout=0.5, socket_connect_timeout=0.5)
    return _client


def canal(utilisateur_id):
    return f"sonnette:{utilisateur_id}"


def compteur(utilisateur_id):
    return f"sonnette-n:{utilisateur_id}"


# Chaque coup de sonnette est numéroté, par personne (30/11/2026) : le téléphone qui voit un
# numéro sauter, ou qui retrouve à la reconnexion un compteur plus loin que le dernier reçu,
# sait qu'il a manqué quelque chose et relit tout ; sinon il n'a jamais besoin de relire.
# Numéro et publication dans le même script : jamais deux coups avec le même numéro.
_SONNER = """
local n = redis.call('INCR', KEYS[1])
redis.call('EXPIRE', KEYS[1], 1209600)
redis.call('PUBLISH', ARGV[1], string.sub(ARGV[2], 1, -2) .. ',"n":' .. n .. '}')
return n
"""

# Une sonnerie pour beaucoup de monde (message à toute une crise) : chaque téléphone attend un
# moment au hasard avant de relire, sinon des milliers de lectures tomberaient dans la même seconde.
def etalement(nombre):
    return 0 if nombre < 50 else min(60, 2 + nombre // 100)


def _publier(destinataires, message):
    client = _redis()
    if client is None or not destinataires:
        return
    try:
        script = client.register_script(_SONNER)
        tuyau = client.pipeline(transaction=False)
        for uid in destinataires:
            script(keys=[compteur(uid)], args=[canal(uid), message], client=tuyau)
        tuyau.execute()
    except Exception:
        logger.warning("Sonnette injoignable : %d destinataire(s) préviendront à la relève de sécurité.",
                       len(destinataires))


def sonner(destinataires, sujet, **details):
    """Prévient ces personnes (identifiants) que `sujet` a changé pour elles. Après la
    validation de la transaction : on ne sonne pas pour une écriture annulée, et le téléphone
    qui relit aussitôt trouve bien la donnée."""
    if sujet not in SUJETS:
        raise ValueError(f"Sujet de sonnette inconnu : {sujet}")
    ids = sorted({str(d) for d in destinataires if d})
    if not ids or _redis() is None:
        return
    contenu = {"sujet": sujet, **{k: str(v) for k, v in details.items() if v}}
    if etalement(len(ids)):
        contenu["etaler"] = etalement(len(ids))
    message = json.dumps(contenu)
    transaction.on_commit(lambda: _publier(ids, message))


def personnes_de_l_equipe(equipe_id):
    """Membres, chef et régulateur d'une équipe."""
    from .models import Team
    if not equipe_id:
        return []
    ids = set(Team.members.through.objects.filter(team_id=equipe_id).values_list("user_id", flat=True))
    chefs = Team.objects.filter(pk=equipe_id).values_list("leader_id", "regulateur_id").first()
    if chefs:
        ids.update(c for c in chefs if c)
    return list(ids)


# --- Ce qui sonne ------------------------------------------------------------------------------
# Connecté dans CoreConfig.ready(). Chaque récepteur est protégé : une erreur ici ne doit jamais
# empêcher l'enregistrement qui l'a déclenché.

def _protege(fonction):
    def recepteur(*args, **kwargs):
        try:
            fonction(*args, **kwargs)
        except Exception:
            logger.exception("Sonnette : récepteur %s en échec", fonction.__name__)
    recepteur.__name__ = fonction.__name__
    return recepteur


@_protege
def message_conversation(sender, instance, created, **kwargs):
    if not created:
        return
    conversation = instance.conversation
    if conversation.equipe_id:
        destinataires = personnes_de_l_equipe(conversation.equipe_id)
    else:
        destinataires = list(conversation.participants.values_list("id", flat=True))
    # L'auteur n'a pas besoin qu'on lui sonne son propre message.
    destinataires = [d for d in destinataires if d != instance.auteur_id]
    sonner(destinataires, "messages", equipe=conversation.equipe_id, conversation=conversation.id)


@_protege
def notification_application(sender, instance, created, **kwargs):
    if created:
        sonner([instance.utilisateur_id], "notifications")


@_protege
def mission_enregistree(sender, instance, **kwargs):
    destinataires = set()
    for equipe_id in instance.equipes.values_list("id", flat=True):
        destinataires.update(personnes_de_l_equipe(equipe_id))
    sonner(destinataires, "missions", mission=instance.id)


@_protege
def equipes_de_la_mission(sender, instance, action, pk_set, **kwargs):
    if action not in ("post_add", "post_remove"):
        return
    from .models import Mission
    if isinstance(instance, Mission):
        equipes = pk_set or []
        mission_id = instance.id
    else:  # côté équipe
        equipes, mission_id = [instance.pk], None
    destinataires = set()
    for equipe_id in equipes:
        destinataires.update(personnes_de_l_equipe(equipe_id))
    sonner(destinataires, "missions", mission=mission_id)


@_protege
def dossier_enregistre(sender, instance, **kwargs):
    destinataires = set(personnes_de_l_equipe(instance.equipe_id))
    if instance.pk:
        destinataires.update(instance.participants.values_list("utilisateur_id", flat=True))
    sonner(destinataires, "dossiers", dossier=instance.id, equipe=instance.equipe_id)


@_protege
def equipe_enregistree(sender, instance, created, **kwargs):
    if not created:
        sonner(personnes_de_l_equipe(instance.pk), "equipes", equipe=instance.pk)


@_protege
def membres_de_l_equipe(sender, instance, action, pk_set, **kwargs):
    if action not in ("post_add", "post_remove"):
        return
    from .models import Team
    if isinstance(instance, Team):
        destinataires = set(personnes_de_l_equipe(instance.pk)) | set(pk_set or [])
        sonner(destinataires, "equipes", equipe=instance.pk)
    else:  # côté utilisateur : il entre dans ou quitte ces équipes
        sonner([instance.pk], "equipes")


def brancher():
    from django.db.models.signals import m2m_changed, post_save

    from .models import Dossier, MessageConversation, Mission, NotificationApplication, Team
    post_save.connect(message_conversation, sender=MessageConversation, dispatch_uid="sonnette_message")
    post_save.connect(notification_application, sender=NotificationApplication, dispatch_uid="sonnette_notification")
    post_save.connect(mission_enregistree, sender=Mission, dispatch_uid="sonnette_mission")
    m2m_changed.connect(equipes_de_la_mission, sender=Mission.equipes.through, dispatch_uid="sonnette_mission_equipes")
    post_save.connect(dossier_enregistre, sender=Dossier, dispatch_uid="sonnette_dossier")
    post_save.connect(equipe_enregistree, sender=Team, dispatch_uid="sonnette_equipe")
    m2m_changed.connect(membres_de_l_equipe, sender=Team.members.through, dispatch_uid="sonnette_membres")
