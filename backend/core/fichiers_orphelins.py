"""Une ligne supprimée emporte son fichier (23/12/2026).

Rien ne le faisait : la purge de fin de crise supprimait les demandes, les offres et les
signalements, leurs photos partaient en cascade, et les fichiers restaient sous `media/` et dans
les sauvegardes, sans plus aucune ligne pour les retrouver. De même pour toute cascade :
justificatifs, pièces, rapports, arrêtés.

Un récepteur `post_delete` commun à tous les modèles de `core` qui portent un fichier : il se
déclenche aussi sur les suppressions de queryset et en cascade. Le fichier n'est effacé qu'une
fois la transaction validée (une suppression annulée ne perd rien), et seulement si plus aucune
ligne du même modèle ne le désigne (une fiche recréée sur le même fichier le garde).

Ne rattrape pas les fichiers déjà orphelins : c'est un passage à part, à faire relire avant."""
import logging

from django.db import transaction
from django.db.models import FileField
from django.db.models.signals import post_delete

logger = logging.getLogger(__name__)

_CHAMPS = {}


def _effacer(sender, instance, **kwargs):
    for champ in _CHAMPS.get(sender, ()):
        fichier = getattr(instance, champ, None)
        nom = getattr(fichier, "name", None)
        if not nom:
            continue

        def effacer(sender=sender, champ=champ, nom=nom, stockage=fichier.storage):
            try:
                if sender._base_manager.filter(**{champ: nom}).exists():
                    return
                stockage.delete(nom)
            except Exception:
                logger.warning("Fichier non effacé après suppression de sa ligne (%s.%s).",
                               sender.__name__, champ, exc_info=True)

        transaction.on_commit(effacer)


def brancher():
    """Appelé une fois depuis CoreConfig.ready()."""
    from django.apps import apps

    for modele in apps.get_app_config("core").get_models():
        champs = tuple(f.name for f in modele._meta.get_fields()
                       if isinstance(f, FileField) and f.model is modele)
        if champs:
            _CHAMPS[modele] = champs
            post_delete.connect(_effacer, sender=modele, dispatch_uid=f"fichier-orphelin-{modele.__name__}")
