"""Le pont tire sa connexion de la fiche du compagnon (01/12/2026)."""
import asyncio
import os

os.environ.setdefault("DJANGO_API_URL", "http://localhost:8000/api")
os.environ.setdefault("COMPAGNON_ID", "00000000-0000-0000-0000-000000000000")
os.environ.setdefault("DJANGO_BRIDGE_EMAIL", "pont-essai@example.invalid")
os.environ.setdefault("DJANGO_BRIDGE_PASSWORD", "valeur-d-essai")

import bridge  # noqa: E402

FICHE = {"id": "7e94", "nom": "FR40SAUG-SH3", "connexion_type": "TCP", "tcp_host": "10.255.255.48",
         "tcp_port": 5000, "serie_device": None, "ble_adresse": None, "actif": True}


def test_la_fiche_donne_la_connexion(monkeypatch):
    monkeypatch.setattr(bridge, "TCP_HOST", "10.255.255.42")
    p = bridge.parametres_connexion(FICHE)
    assert (p["type"], p["tcp_host"], p["tcp_port"]) == ("TCP", "10.255.255.48", 5000)


def test_sans_fiche_l_environnement_sert_de_secours(monkeypatch):
    monkeypatch.setattr(bridge, "TCP_HOST", "10.255.255.42")
    monkeypatch.setattr(bridge, "TCP_PORT", 5000)
    monkeypatch.setattr(bridge, "CONNEXION_TYPE", "TCP")
    assert bridge.parametres_connexion(None)["tcp_host"] == "10.255.255.42"
    assert bridge.parametres_connexion({**FICHE, "tcp_host": ""})["tcp_host"] == "10.255.255.42"


def test_choisir_par_nom_active_de_preference():
    fiches = [{**FICHE, "id": "a", "actif": False}, {**FICHE, "id": "b"}, {**FICHE, "id": "c", "nom": "Bureau"}]
    assert bridge.choisir_compagnon(fiches, " fr40saug-sh3 ")["id"] == "b"
    assert bridge.choisir_compagnon(fiches, "Inconnu") is None


class FauxDjango:
    def __init__(self, par_id, toutes):
        self.par_id, self.toutes = par_id, toutes

    async def lire_compagnon(self, i):
        return self.par_id.get(i)

    async def lister_compagnons(self):
        return self.toutes


def test_fiche_recreee_retrouvee_par_son_nom(monkeypatch):
    monkeypatch.setattr(bridge, "COMPAGNON_ID", "ancien")
    monkeypatch.setattr(bridge, "COMPAGNON_NOM", "FR40SAUG-SH3")
    fiche = asyncio.run(bridge.resoudre_compagnon(FauxDjango({}, [FICHE])))
    assert fiche["tcp_host"] == "10.255.255.48" and bridge.COMPAGNON_ID == "7e94"


def test_api_injoignable_on_garde_l_identifiant(monkeypatch):
    class EnPanne(FauxDjango):
        async def lire_compagnon(self, i):
            raise ConnectionError("hors ligne")
    monkeypatch.setattr(bridge, "COMPAGNON_ID", "7e94")
    monkeypatch.setattr(bridge, "_DERNIERE_FICHE", {"fiche": None})     # aucune fiche lue avant la panne
    assert asyncio.run(bridge.resoudre_compagnon(EnPanne({}, []))) is None
    assert bridge.COMPAGNON_ID == "7e94"


def test_api_injoignable_apres_une_lecture_on_garde_la_derniere_fiche(monkeypatch):
    """Le pont doit pouvoir rouvrir sa radio pendant une panne du serveur : il continue
    d'écouter, les messages entendus attendent dans sa file."""
    class EnPanne(FauxDjango):
        async def lire_compagnon(self, i):
            raise ConnectionError("hors ligne")
    monkeypatch.setattr(bridge, "COMPAGNON_ID", "7e94")
    monkeypatch.setattr(bridge, "_DERNIERE_FICHE", {"fiche": None})
    assert asyncio.run(bridge.resoudre_compagnon(FauxDjango({"7e94": FICHE}, []))) == FICHE
    assert asyncio.run(bridge.resoudre_compagnon(EnPanne({}, []))) == FICHE


def test_derriere_un_proxy_le_pont_garde_l_adresse_du_proxy(monkeypatch):
    """19/12/2026 : sur un satellite, la fiche porte la vraie radio (pour le proxy) ; le pont,
    lui, passe par le proxy -- sinon les deux se disputaient la radio."""
    monkeypatch.setattr(bridge, "CONNEXION_PAR_ENVIRONNEMENT", True)
    monkeypatch.setattr(bridge, "TCP_HOST", "127.0.0.1")
    monkeypatch.setattr(bridge, "TCP_PORT", 5050)
    monkeypatch.setattr(bridge, "CONNEXION_TYPE", "TCP")
    p = bridge.parametres_connexion(FICHE)
    assert (p["type"], p["tcp_host"], p["tcp_port"]) == ("TCP", "127.0.0.1", 5050)


class _Commandes:
    def __init__(self):
        self.appels = []

    async def set_flood_scope(self, scope):
        self.appels.append(("region", scope))

    async def send_chan_msg(self, idx, texte):
        self.appels.append(("envoi", idx, texte))
        return None


class _MeshCore:
    def __init__(self):
        self.commands = _Commandes()


def test_un_message_part_dans_la_region_indiquee_puis_la_radio_revient_a_la_sienne():
    mc = _MeshCore()
    asyncio.run(bridge.envoyer_dans_sa_region(mc, 3, {"contenu": "ALERTE", "region": "fr-naq"}))
    assert mc.commands.appels == [("region", "fr-naq"), ("envoi", 3, "ALERTE"), ("region", None)]
    mc = _MeshCore()
    asyncio.run(bridge.envoyer_dans_sa_region(mc, 1, {"contenu": "Salut"}))
    assert mc.commands.appels == [("envoi", 1, "Salut")]
