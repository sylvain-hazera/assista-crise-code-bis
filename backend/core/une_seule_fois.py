"""Un double appui n'agit qu'une fois (01/01/2027).

`@une_seule_fois(secondes)` se pose sous `@action`, sur une action qui envoie, crée ou fait bouger
un stock. La même demande (même compte, même adresse, même contenu) reçue de nouveau dans le
délai est refusée en 409, avec une phrase qui dit que la première a été prise en compte. Une demande
refusée ou en erreur libère la place : on peut corriger et recommencer aussitôt.

Le verrou est dans le cache partagé. Cache en panne : l'action passe, sans protection ; mieux vaut
un doublon qu'une alerte perdue. Pour un dépôt rejouable après une coupure, voir core/depot_unique.py.
"""
import functools
import hashlib
import json
import logging

from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response

logger = logging.getLogger(__name__)
MESSAGE = "Cette action vient déjà d'être demandée. Actualisez la page avant de recommencer."


def _cle(request):
    donnees = request.data
    contenu = dict(donnees.lists()) if hasattr(donnees, "lists") else donnees
    empreinte = json.dumps([str(getattr(request.user, "pk", "")), request.method, request.get_full_path(),
                            request.headers.get("X-Perimetre", ""), contenu], sort_keys=True, default=str)
    return "une-seule-fois:" + hashlib.sha256(empreinte.encode()).hexdigest()


def une_seule_fois(secondes, quand=None):
    """`quand(request)` : ne protège que les demandes pour lesquelles il rend vrai."""
    def decorer(vue):
        @functools.wraps(vue)
        def enveloppe(self, request, *args, **kwargs):
            if quand is not None and not quand(request):
                return vue(self, request, *args, **kwargs)
            cle = _cle(request)
            try:
                libre = cache.add(cle, 1, secondes)
            except Exception:
                logger.warning("cache injoignable : double appui non surveillé", exc_info=True)
                return vue(self, request, *args, **kwargs)
            if not libre:
                return Response({"error": MESSAGE, "detail": MESSAGE}, status=status.HTTP_409_CONFLICT)
            reussie = False
            try:
                reponse = vue(self, request, *args, **kwargs)
                reussie = reponse.status_code < 400
                return reponse
            finally:
                if not reussie:
                    try:
                        cache.delete(cle)
                    except Exception:
                        logger.warning("cache injoignable : verrou laissé à son délai", exc_info=True)
        return enveloppe
    return decorer
