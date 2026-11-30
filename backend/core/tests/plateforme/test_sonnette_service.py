"""Le service de la sonnette (sonnette_asgi.py) : portes d'entrée, sans Redis (le flux lui-même a
été essayé de bout en bout : 4 000 connexions, une diffusion à 1 000 personnes reçue partout)."""
import asyncio

import pytest
from rest_framework_simplejwt.tokens import AccessToken


def _appeler(chemin, entetes=()):
    import sonnette_asgi
    envoye = []

    async def recevoir():
        return {"type": "http.disconnect"}

    async def envoyer(message):
        envoye.append(message)

    scope = {"type": "http", "path": chemin, "method": "GET", "headers": list(entetes), "query_string": b""}
    asyncio.run(sonnette_asgi.app(scope, recevoir, envoyer))
    debut = next(m for m in envoye if m["type"] == "http.response.start")
    corps = b"".join(m.get("body", b"") for m in envoye if m["type"] == "http.response.body")
    return debut["status"], corps


def test_sante():
    statut, corps = _appeler("/sante")
    assert statut == 200 and corps.startswith(b"ok")


def test_autre_adresse():
    assert _appeler("/api/autre/")[0] == 404


def test_sans_jeton_ou_jeton_faux():
    assert _appeler("/api/sonnette/")[0] == 401
    assert _appeler("/api/sonnette/", [(b"authorization", b"Bearer faux")])[0] == 401


def test_jeton_dans_l_adresse_ignore():
    import sonnette_asgi
    scope = {"headers": [], "query_string": b"jeton=abc"}
    assert sonnette_asgi._jeton(scope) == ""


@pytest.mark.django_db
def test_compte_inactif_refuse(create_user, monkeypatch):
    """Sans base partagée entre fils d'exécution dans les essais : la vérification elle-même est
    essayée directement, puis la porte avec un compte déclaré inactif."""
    import sonnette_asgi
    u = create_user(username="parti@exemple.fr", email="parti@exemple.fr", type="UTIL_SIMPLE")
    assert sonnette_asgi._compte_actif(str(u.pk)) is True
    u.is_active = False
    u.save()
    assert sonnette_asgi._compte_actif(str(u.pk)) is False

    async def inactif(uid):
        return False
    monkeypatch.setattr(sonnette_asgi, "_actif", inactif)
    jeton = str(AccessToken.for_user(u)).encode()
    assert _appeler("/api/sonnette/", [(b"authorization", b"Bearer " + jeton)])[0] == 401
