"""Tests d'etat_connectivite.py — httpx mocké via un transport factice (aucune vraie requête
réseau), fichier d'état écrit dans un répertoire temporaire (jamais le vrai
/var/run/satellite/)."""
import json

import httpx
import pytest

import etat_connectivite as ec


@pytest.fixture(autouse=True)
def _jeton_oublie():
    """Le jeton d'accès est gardé en mémoire d'un appel à l'autre : chaque test part sans."""
    ec._jeton.update(valeur=None, obtenu=0.0)
    yield
    ec._jeton.update(valeur=None, obtenu=0.0)


def _client_toujours_en_ligne():
    def handler(request):
        return httpx.Response(200, json={"ok": True})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _client_toujours_hors_ligne():
    def handler(request):
        raise httpx.ConnectError("réseau injoignable (test)")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _client_erreur_5xx(code=500):
    # Une erreur 500 applicative prouve qu'on a bien atteint le site — "en ligne" au sens de ce
    # détecteur. 502/503/504 : le proxy répond, le site est absent (23/12/2026) — hors ligne.
    def handler(request):
        return httpx.Response(code)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_verifier_une_fois_en_ligne():
    async with _client_toujours_en_ligne() as client:
        assert await ec.verifier_une_fois(client) is True


@pytest.mark.asyncio
async def test_verifier_une_fois_hors_ligne_sur_erreur_reseau():
    async with _client_toujours_hors_ligne() as client:
        assert await ec.verifier_une_fois(client) is False


@pytest.mark.asyncio
async def test_verifier_une_fois_5xx_compte_comme_en_ligne():
    async with _client_erreur_5xx() as client:
        assert await ec.verifier_une_fois(client) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [502, 503, 504])
async def test_site_absent_derriere_le_proxy_compte_hors_ligne(code):
    async with _client_erreur_5xx(code) as client:
        assert await ec.verifier_une_fois(client) is False


def test_ecrire_etat_produit_un_json_valide_et_complet(tmp_path):
    fichier = str(tmp_path / "sous-dossier" / "etat.json")
    ec.ecrire_etat(True, depuis=1234.5, fichier=fichier)

    with open(fichier, encoding="utf-8") as f:
        data = json.load(f)
    assert data["en_ligne"] is True
    assert data["depuis"] == 1234.5
    assert "derniere_verification" in data
    assert data["central_url"] == ec.CENTRAL_URL


def test_ecrire_etat_ne_laisse_pas_de_fichier_temporaire(tmp_path):
    fichier = str(tmp_path / "etat.json")
    ec.ecrire_etat(False, depuis=1.0, fichier=fichier)
    assert not (tmp_path / "etat.json.tmp").exists()


@pytest.mark.asyncio
async def test_boucle_une_iteration_ecrit_letat_en_ligne(tmp_path):
    fichier = str(tmp_path / "etat.json")
    async with _client_toujours_en_ligne() as client:
        resultat = await ec.boucle(client=client, fichier_etat=fichier, une_seule_iteration=True)

    assert resultat is True
    with open(fichier, encoding="utf-8") as f:
        assert json.load(f)["en_ligne"] is True


@pytest.mark.asyncio
async def test_boucle_une_iteration_ecrit_letat_hors_ligne(tmp_path):
    fichier = str(tmp_path / "etat.json")
    async with _client_toujours_hors_ligne() as client:
        resultat = await ec.boucle(client=client, fichier_etat=fichier, une_seule_iteration=True)

    assert resultat is False
    with open(fichier, encoding="utf-8") as f:
        assert json.load(f)["en_ligne"] is False


@pytest.mark.asyncio
async def test_signal_de_vie_envoye_quand_en_ligne(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "SATELLITE_ID", "sat-1")
    monkeypatch.setattr(ec, "SATELLITE_EMAIL", "satellite-1@service.assista-crise.local")
    monkeypatch.setattr(ec, "SATELLITE_PASSWORD", "secret")
    monkeypatch.setattr(ec, "VERSION_LOGICIELLE", "abc123")
    appels = []

    def handler(request):
        appels.append((request.method, request.url.path, request.headers.get("authorization"), request.content))
        if request.url.path == "/api/token/":
            return httpx.Response(200, json={"access": "jeton-test"})
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ec.boucle(client=client, fichier_etat=str(tmp_path / "etat.json"), une_seule_iteration=True)

    contact = [a for a in appels if a[1] == "/api/satellites/sat-1/contact/"]
    assert contact and contact[0][0] == "POST" and contact[0][2] == "Bearer jeton-test"
    assert b"abc123" in contact[0][3]


@pytest.mark.asyncio
async def test_le_signal_de_vie_porte_les_adresses_locales(tmp_path, monkeypatch):
    """23/11/2026 : le central les donne à la PWA et à l'application, pour basculer sur le
    satellite quand le central ne répond plus."""
    fichier = tmp_path / "adresses_locales.json"
    fichier.write_text(json.dumps({"ips": ["192.168.1.20"], "port_web": 80, "noms": ["assista-crise.local"]}))
    monkeypatch.setattr(ec, "FICHIER_ADRESSES", str(fichier))
    monkeypatch.setattr(ec, "SATELLITE_ID", "sat-1")
    monkeypatch.setattr(ec, "SATELLITE_EMAIL", "x")
    monkeypatch.setattr(ec, "SATELLITE_PASSWORD", "y")
    corps = []

    def handler(request):
        if request.url.path == "/api/token/":
            return httpx.Response(200, json={"access": "j"})
        if "contact" in request.url.path:
            corps.append(json.loads(request.content))
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ec.boucle(client=client, fichier_etat=str(tmp_path / "etat.json"), une_seule_iteration=True)
    assert corps and corps[0]["adresses_locales"]["ips"] == ["192.168.1.20"]


@pytest.mark.asyncio
async def test_pas_de_signal_de_vie_sans_identifiants(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "SATELLITE_ID", "")
    appels = []

    def handler(request):
        appels.append(request.url.path)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ec.boucle(client=client, fichier_etat=str(tmp_path / "etat.json"), une_seule_iteration=True)
    assert all("contact" not in p for p in appels)


@pytest.mark.asyncio
async def test_signal_de_vie_refuse_ne_casse_pas_la_boucle(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "SATELLITE_ID", "sat-1")
    monkeypatch.setattr(ec, "SATELLITE_EMAIL", "x")
    monkeypatch.setattr(ec, "SATELLITE_PASSWORD", "y")

    def handler(request):
        if request.url.path == "/api/token/":
            return httpx.Response(401)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await ec.boucle(client=client, fichier_etat=str(tmp_path / "etat.json"), une_seule_iteration=True) is True


@pytest.mark.asyncio
async def test_sonde_identifiee_aupres_du_central(monkeypatch):
    # Le central trace l'appel comme « Vérification de fonctionnement » de CE satellite
    # (SondeView) au lieu d'une consultation anonyme en échec de /api/.
    vus = []

    def handler(request):
        vus.append((request.url.path, request.headers.get("X-Sonde-Source")))
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(ec, "SATELLITE_ID", "5d45e235-574c-4e7f-8e2c-fd8a3a00be28")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await ec.verifier_une_fois(client) is True
    assert vus == [("/api/sonde/", "satellite:5d45e235-574c-4e7f-8e2c-fd8a3a00be28")]


@pytest.mark.asyncio
async def test_ancien_central_sans_sonde_reste_en_ligne():
    # Central pas encore à jour : /api/sonde/ répond 404, ce qui prouve quand même qu'il est
    # joignable -- le satellite ne doit pas se croire hors ligne pour autant.
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        assert await ec.verifier_une_fois(client) is True


@pytest.mark.asyncio
async def test_le_jeton_est_reutilise_et_oublie_apres_un_refus(monkeypatch):
    """30/11/2026 : une connexion par signal de vie, c'était autant de passages par le WAF. Le
    jeton est réutilisé ; un 401 le fait oublier, le signal suivant en redemande un."""
    monkeypatch.setattr(ec, "SATELLITE_ID", "sat-1")
    monkeypatch.setattr(ec, "SATELLITE_EMAIL", "x")
    monkeypatch.setattr(ec, "SATELLITE_PASSWORD", "y")
    connexions = []
    refuser = {"oui": False}

    def handler(request):
        if request.url.path == "/api/token/":
            connexions.append(1)
            return httpx.Response(200, json={"access": f"j{len(connexions)}"})
        if refuser["oui"]:
            return httpx.Response(401, json={"detail": "jeton invalide"})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await ec.signaler_contact(client)
        assert await ec.signaler_contact(client)
        assert len(connexions) == 1
        refuser["oui"] = True
        assert not await ec.signaler_contact(client)
        refuser["oui"] = False
        assert await ec.signaler_contact(client)
        assert len(connexions) == 2


@pytest.mark.asyncio
async def test_le_jeton_est_renouvele_avant_son_expiration(monkeypatch):
    monkeypatch.setattr(ec, "SATELLITE_ID", "sat-1")
    monkeypatch.setattr(ec, "SATELLITE_EMAIL", "x")
    monkeypatch.setattr(ec, "SATELLITE_PASSWORD", "y")
    horloge = {"t": 1000.0}
    monkeypatch.setattr(ec.time, "monotonic", lambda: horloge["t"])
    connexions = []

    def handler(request):
        if request.url.path == "/api/token/":
            connexions.append(1)
            return httpx.Response(200, json={"access": "j"})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ec.signaler_contact(client)
        horloge["t"] += ec.DUREE_JETON_S - 1
        await ec.signaler_contact(client)
        assert len(connexions) == 1
        horloge["t"] += 2
        await ec.signaler_contact(client)
        assert len(connexions) == 2
