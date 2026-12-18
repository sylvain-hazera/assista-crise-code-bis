"""« Une seule fois pendant tant de secondes », partagé entre tous les processus (18/12/2026).

Le site n'a pas de cache partagé : le cache Django par défaut est propre à chaque processus.
Le garde-fou des alertes d'erreur (« le même message au plus une fois par heure ») tenait donc
une fois par processus, et une passerelle qui décroche toutes les 30 s (SH3 tenue par le
satellite de BURDIGALA) faisait sonner les administrateurs chaque minute. On passe par le Redis
de Celery ; s'il ne répond pas, repli sur le cache du processus (mieux que rien)."""
import time

from django.conf import settings

_client = None
_panne_jusqua = 0.0


def _redis():
    global _client, _panne_jusqua
    if time.monotonic() < _panne_jusqua:
        return None
    if _client is None:
        import redis

        _client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
    return _client


def premiere_fois(cle, duree_s):
    """Vrai la première fois que `cle` est vue pendant `duree_s` secondes."""
    global _panne_jusqua
    cle = f"assista:une-fois:{cle}"
    client = _redis()
    if client is not None:
        try:
            return bool(client.set(cle, 1, nx=True, ex=int(duree_s)))
        except Exception:
            _panne_jusqua = time.monotonic() + 60
    from django.core.cache import cache

    return cache.add(cle, 1, duree_s)


def compter(cle, duree_s):
    """Incrémente un compteur partagé qui expire après `duree_s` ; rend sa valeur."""
    global _panne_jusqua
    cle = f"assista:compte:{cle}"
    client = _redis()
    if client is not None:
        try:
            n = client.incr(cle)
            if n == 1:
                client.expire(cle, int(duree_s))
            return int(n)
        except Exception:
            _panne_jusqua = time.monotonic() + 60
    from django.core.cache import cache

    cache.add(cle, 0, duree_s)
    return cache.incr(cle)


def oublier(cle):
    """Efface une marque posée par premiere_fois."""
    cle = f"assista:une-fois:{cle}"
    client = _redis()
    if client is not None:
        try:
            client.delete(cle)
            return
        except Exception:
            pass
    from django.core.cache import cache

    cache.delete(cle)


def existe(cle):
    cle = f"assista:une-fois:{cle}"
    client = _redis()
    if client is not None:
        try:
            return bool(client.exists(cle))
        except Exception:
            pass
    from django.core.cache import cache

    return cache.get(cle) is not None
