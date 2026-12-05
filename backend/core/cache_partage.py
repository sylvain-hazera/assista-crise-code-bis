"""Une mémoire partagée par tous les processus du serveur (30/11/2026).

Le serveur tourne en plusieurs processus : un repère gardé dans la mémoire de l'un est
invisible aux autres. Le dédoublonnage de la main courante (AuditTraceMiddleware) a besoin
d'un repère commun, posé dans Redis (base 1 ; celery garde la base 0). Sans CACHE_PARTAGE_URL
(tests, poste de développement), c'est le cache par défaut de Django.

N'y mettre que des empreintes ou des compteurs : jamais de donnée lisible.
"""
import os

from django.core.cache import cache as cache_par_defaut

_partage = None


def cache():
    global _partage
    url = os.environ.get("CACHE_PARTAGE_URL")
    if not url:
        return cache_par_defaut
    if _partage is None:
        from django.core.cache.backends.redis import RedisCache
        from config.redis_auth import url_redis
        _partage = RedisCache(url_redis(url), {"KEY_PREFIX": "assista", "TIMEOUT": 900})
    return _partage
