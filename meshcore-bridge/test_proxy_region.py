"""Le proxy impose la région d'envoi de la radio (01/12/2026) : tout ce qui sort, notamment sur
le Public Channel, porte #fr, quoi que demandent les applications connectées."""
import asyncio
import hashlib
import os

os.environ.setdefault("MESHCORE_TCP_HOST", "127.0.0.1")
os.environ.setdefault("PROXY_MDNS_ANNONCE", "false")

import proxy  # noqa: E402

CLE_FR = hashlib.sha256(b"#fr").digest()[:16]


def test_cle_region_comme_le_firmware_et_la_lib():
    # Valeur lue sur la radio FR33BORD-SH5 (GET_DEFAULT_FLOOD_SCOPE) le 01/12/2026.
    assert proxy.cle_region("fr").hex() == "e31f97b98d8ac10649b6822bf96d9b09"
    assert proxy.cle_region("#fr") == CLE_FR


def test_sans_region_force_devient_region_par_defaut():
    assert proxy.imposer_region(bytes([54, 1]), "fr") == bytes([54, 0])


def test_une_region_precise_choisie_par_un_client_est_conservee():
    fr33 = bytes([54, 0]) + hashlib.sha256(b"#fr-33").digest()[:16]
    assert proxy.imposer_region(fr33, "fr") == fr33
    assert proxy.imposer_region(bytes([54, 0]) + CLE_FR, "fr") == bytes([54, 0]) + CLE_FR
    assert proxy.imposer_region(bytes([54, 0]), "fr") == bytes([54, 0])          # retour au défaut


def test_region_par_defaut_effacee_devient_la_region_imposee():
    attendu = bytes([63]) + b"fr".ljust(31, b"\0") + CLE_FR
    assert proxy.trame_scope_defaut("fr") == attendu
    assert proxy.imposer_region(bytes([63]), "fr") == attendu


def test_une_autre_region_par_defaut_est_conservee():
    eu = bytes([63]) + b"eu".ljust(31, b"\0") + hashlib.sha256(b"#eu").digest()[:16]
    assert proxy.imposer_region(eu, "fr") == eu


def test_autres_commandes_et_option_vide_inchangees():
    canal = bytes([3, 0, 0]) + b"\x00" * 4 + b"Bonjour"
    assert proxy.imposer_region(canal, "fr") == canal
    assert proxy.imposer_region(bytes([54, 1]), "") == bytes([54, 1])


class FauxClient:
    def __init__(self, ip="172.16.1.33"):
        self.ip, self.ecrit = ip, b""

    def get_extra_info(self, cle):
        return (self.ip, 4242) if cle == "peername" else None

    def write(self, octets):
        self.ecrit += octets

    async def drain(self):
        pass


def test_la_radio_recoit_la_commande_reecrite(monkeypatch):
    monkeypatch.setattr(proxy, "REGION_IMPOSEE", "fr")
    p = proxy.ProxyMeshCore()
    p.upstream_writer = object()
    vus = []

    async def transmettre(payload, writer):
        vus.append(payload)
        return [b"\x3e\x01\x00\x00"]                   # OK

    p._transmettre = transmettre
    client = FauxClient()
    asyncio.run(p._envoyer_commande(client, bytes([54, 1])))
    assert vus == [bytes([54, 0])]
    assert client.ecrit == b"\x3e\x01\x00\x00"        # le client reçoit l'OK de la radio


def test_a_la_connexion_la_radio_est_remise_sur_la_region(monkeypatch):
    monkeypatch.setattr(proxy, "REGION_IMPOSEE", "fr")
    dormir = asyncio.sleep
    monkeypatch.setattr(proxy.asyncio, "sleep", lambda s: dormir(0))
    p = proxy.ProxyMeshCore()
    vus = []

    async def transmettre(payload, writer):
        vus.append(payload)
        return [b"\x3e\x01\x00" + bytes([28])] if payload == bytes([64]) else [b"\x3e\x01\x00\x00"]

    p._transmettre = transmettre
    asyncio.run(p._imposer_region_a_la_connexion())
    assert vus == [bytes([64]), proxy.trame_scope_defaut("fr"), bytes([54, 0])]


def test_a_la_connexion_une_region_par_defaut_existante_est_gardee(monkeypatch):
    monkeypatch.setattr(proxy, "REGION_IMPOSEE", "fr")
    dormir = asyncio.sleep
    monkeypatch.setattr(proxy.asyncio, "sleep", lambda s: dormir(0))
    p = proxy.ProxyMeshCore()
    vus = []
    eu = bytes([28]) + b"eu".ljust(31, b"\0") + hashlib.sha256(b"#eu").digest()[:16]

    async def transmettre(payload, writer):
        vus.append(payload)
        return [b"\x3e" + len(eu).to_bytes(2, "little") + eu] if payload == bytes([64]) else [b"\x3e\x01\x00\x00"]

    p._transmettre = transmettre
    asyncio.run(p._imposer_region_a_la_connexion())
    assert vus == [bytes([64]), bytes([54, 0])]
