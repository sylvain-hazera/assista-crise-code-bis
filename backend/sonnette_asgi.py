"""Le service de la sonnette (30/11/2026) : tient ouverte une connexion silencieuse par téléphone
et lui relaie les coups de sonnette (core/sonnette.py). Lancé à part du serveur principal
(service `sonnette`, uvicorn) : des milliers de connexions qui dorment n'y coûtent presque rien,
alors qu'elles bloqueraient chacune un processus du serveur principal.

GET /api/sonnette/   (jeton d'accès dans l'en-tête Authorization, jamais dans l'adresse : elle
                      finirait dans les journaux du proxy et du WAF ; un navigateur lit le flux par fetch)
  -> flux d'événements (text/event-stream) :
       event: messages      data: {"sujet": "messages", "equipe": "<id>"}
       event: jeton-expire  (le client rouvre avec un jeton frais)
     et un commentaire toutes les 25 s pour que rien sur le chemin ne coupe la connexion.

Un seul abonnement Redis par processus (motif « sonnette:* »), distribué en mémoire aux
connexions de chaque personne : des milliers de téléphones, une connexion Redis par processus.
Le jeton est vérifié sans requête (signature, expiration) ; le compte actif est vérifié à
l'ouverture, une fois par minute au plus pour une même personne. Rien n'est journalisé dans la main courante : on n'y lit
aucune donnée, la relecture qui suit une sonnette, elle, est tracée comme toute lecture.
"""
import asyncio
import json
import logging
import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import redis.asyncio as aioredis  # noqa: E402
from config.redis_auth import url_redis  # noqa: E402
from asgiref.sync import sync_to_async  # noqa: E402
from django.db import close_old_connections  # noqa: E402
from rest_framework_simplejwt.exceptions import TokenError  # noqa: E402
from rest_framework_simplejwt.settings import api_settings  # noqa: E402
from rest_framework_simplejwt.tokens import AccessToken  # noqa: E402

logger = logging.getLogger("sonnette")

CHEMIN = "/api/sonnette/"
BATTEMENT_S = 25
# Plusieurs connexions par personne (téléphone, onglet /terrain…), pas davantage.
PAR_PERSONNE_MAX = 4
PREFIXE = "sonnette:"

# Personne -> files des connexions ouvertes dans ce processus.
_abonnes: dict[str, set] = {}
_actifs: dict[str, tuple] = {}
_distributeur = None
_lecture = None


_vus: dict[str, float] = {}


async def _noter_vu(uid):
    """Contact data vivant (core/relais_radio.py) : noté à l'ouverture puis au plus une fois par
    minute et par personne. Sans nouvelle depuis 5 min, sa position est demandée par radio."""
    global _lecture
    maintenant = time.time()
    if maintenant - _vus.get(uid, 0) < 60:
        return
    _vus[uid] = maintenant
    if len(_vus) > 100_000:
        _vus.clear()
    try:
        if _lecture is None:
            _lecture = aioredis.Redis.from_url(url_redis(os.environ["SONNETTE_REDIS_URL"]))
        await _lecture.set(f"sonnette-vu:{uid}", str(maintenant), ex=12 * 3600)
    except Exception:
        pass


async def _compteur_actuel(uid):
    """Le numéro du dernier coup de sonnette de cette personne : le téléphone qui retrouve un
    numéro plus loin que le dernier reçu sait qu'il a manqué quelque chose pendant la coupure."""
    global _lecture
    try:
        if _lecture is None:
            _lecture = aioredis.Redis.from_url(url_redis(os.environ["SONNETTE_REDIS_URL"]))
        return int(await _lecture.get(f"sonnette-n:{uid}") or 0)
    except Exception:
        return None


async def _distribuer():
    """Le seul abonnement Redis du processus : chaque coup de sonnette va aux connexions de la
    personne visée. Se reconnecte seul si Redis redémarre."""
    while True:
        try:
            client = aioredis.Redis.from_url(url_redis(os.environ["SONNETTE_REDIS_URL"]))
            abonnement = client.pubsub(ignore_subscribe_messages=True)
            await abonnement.psubscribe(PREFIXE + "*")
            async for message in abonnement.listen():
                if message.get("type") != "pmessage":
                    continue
                canal_ = message["channel"].decode() if isinstance(message["channel"], bytes) else str(message["channel"])
                donnees = message["data"].decode() if isinstance(message["data"], bytes) else str(message["data"])
                for file in list(_abonnes.get(canal_[len(PREFIXE):], ())):
                    if file.qsize() < 50:
                        file.put_nowait(donnees)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Sonnette : abonnement Redis perdu, nouvel essai dans 2 s")
            await asyncio.sleep(2)


def _demarrer_distributeur():
    global _distributeur
    if _distributeur is None or _distributeur.done():
        _distributeur = asyncio.get_running_loop().create_task(_distribuer())


async def _repondre(send, statut, texte):
    corps = texte.encode()
    await send({"type": "http.response.start", "status": statut,
                "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(corps)).encode())]})
    await send({"type": "http.response.body", "body": corps})


def _jeton(scope):
    for nom, valeur in scope.get("headers", []):
        if nom == b"authorization":
            v = valeur.decode("latin-1")
            if v.lower().startswith("bearer "):
                return v[7:].strip()
    return ""


def _compte_actif(uid):
    from django.contrib.auth import get_user_model
    return get_user_model().objects.filter(pk=uid, is_active=True).exists()


def _compte_actif_puis_fermer(uid):
    """Dans un fil à part : la connexion à la base ne doit pas y traîner."""
    try:
        return _compte_actif(uid)
    finally:
        close_old_connections()


async def _actif(uid):
    connu = _actifs.get(uid)
    if connu and time.monotonic() - connu[1] < 60:
        return connu[0]
    actif = await sync_to_async(_compte_actif_puis_fermer, thread_sensitive=False)(uid)
    _actifs[uid] = (actif, time.monotonic())
    if len(_actifs) > 50_000:
        _actifs.clear()
    return actif


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                _demarrer_distributeur()
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    if scope["type"] != "http":
        return
    if scope["path"] == "/sante":
        # Pour la supervision : connexions ouvertes dans ce processus (aucune identité).
        return await _repondre(send, 200, f"ok {sum(len(v) for v in _abonnes.values())}")
    if scope["path"] != CHEMIN or scope["method"] != "GET":
        return await _repondre(send, 404, "inconnu")
    try:
        acces = AccessToken(_jeton(scope))
        uid = str(acces[api_settings.USER_ID_CLAIM])
        expiration = int(acces["exp"])
    except (TokenError, KeyError):
        return await _repondre(send, 401, "jeton invalide")
    if not await _actif(uid):
        return await _repondre(send, 401, "compte inactif")
    if len(_abonnes.get(uid, ())) >= PAR_PERSONNE_MAX:
        return await _repondre(send, 429, "trop de connexions")
    _demarrer_distributeur()

    file: asyncio.Queue = asyncio.Queue()
    _abonnes.setdefault(uid, set()).add(file)
    fini = asyncio.Event()

    async def guetter_la_fermeture():
        while True:
            if (await receive())["type"] == "http.disconnect":
                fini.set()
                file.put_nowait(None)
                return

    guet = asyncio.create_task(guetter_la_fermeture())
    try:
        await send({"type": "http.response.start", "status": 200, "headers": [
            (b"content-type", b"text/event-stream"), (b"cache-control", b"no-cache"),
            (b"x-accel-buffering", b"no")]})
        await _noter_vu(uid)
        n = await _compteur_actuel(uid)
        etat = f"retry: 5000\n: ouverte\n\nevent: etat\ndata: {json.dumps({'sujet': 'etat', 'n': n})}\n\n"
        await send({"type": "http.response.body", "body": etat.encode(), "more_body": True})
        while not fini.is_set():
            reste = expiration - time.time()
            if reste <= 0:
                await send({"type": "http.response.body", "body": b"event: jeton-expire\ndata: {}\n\n", "more_body": True})
                break
            try:
                donnees = await asyncio.wait_for(file.get(), timeout=min(BATTEMENT_S, reste))
            except asyncio.TimeoutError:
                await send({"type": "http.response.body", "body": b": .\n\n", "more_body": True})
                await _noter_vu(uid)
                continue
            if donnees is None:
                break
            try:
                sujet = json.loads(donnees).get("sujet", "maj")
            except ValueError:
                continue
            await send({"type": "http.response.body", "more_body": True,
                        "body": f"event: {sujet}\ndata: {donnees}\n\n".encode()})
        if not fini.is_set():
            await send({"type": "http.response.body", "body": b"", "more_body": False})
    except (OSError, asyncio.CancelledError):
        pass
    except Exception:
        logger.exception("Sonnette : connexion interrompue sur erreur")
    finally:
        guet.cancel()
        files = _abonnes.get(uid)
        if files is not None:
            files.discard(file)
            if not files:
                _abonnes.pop(uid, None)
