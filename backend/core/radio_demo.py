"""Tout message radio sortant de la zone de formation porte « [démo] » (22/12/2026).

Une seule radio sert les deux zones : un message de formation sort réellement sur l'air. Le
préfixe n'était posé que sur les messages tapés par quelqu'un (les vues) ; ce que le serveur
écrit lui-même pour une équipe ou une crise de formation — dossier confié, réponse à
« @PC MAJ », relais d'un protocole vers l'autre, état d'une crise — partait sans mention
d'exercice. Posé ici, à l'enregistrement, pour les quatre modèles de message."""


def marquer(sender, instance, **kwargs):
    from .models import DirectionMessageMesh, Environment

    if not instance._state.adding:
        return
    if getattr(instance, "environment", None) != Environment.DEMO:
        return
    if getattr(instance, "direction", None) != DirectionMessageMesh.SORTANT:
        return
    contenu = instance.contenu or ""
    if contenu.strip().lower().startswith("[démo]"):
        return
    from .views import _contenu_message_mesh_demo
    instance.contenu = _contenu_message_mesh_demo(contenu)


def brancher():
    from django.db.models.signals import pre_save

    from .models import MessageCanalMeshCore, MessageCanalMeshtastic, MessageMeshLog, MessageMeshtasticLog

    for modele in (MessageMeshLog, MessageCanalMeshCore, MessageMeshtasticLog, MessageCanalMeshtastic):
        pre_save.connect(marquer, sender=modele, dispatch_uid=f"radio_demo_{modele.__name__}")
