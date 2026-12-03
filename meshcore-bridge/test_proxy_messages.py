"""Un message reçu par la radio arrive à TOUS les clients du proxy, au format v3 compris (03/12/2026) :
sinon seul le client le plus rapide à le demander le voit."""
import asyncio
import os

os.environ.setdefault("MESHCORE_TCP_HOST", "127.0.0.1")
os.environ.setdefault("PROXY_MDNS_ANNONCE", "false")

import proxy  # noqa: E402


class FauxClient:
    def __init__(self):
        self.trames = []

    def write(self, trame):
        self.trames.append(trame)

    async def drain(self):
        pass


def _router(code):
    p = proxy.ProxyMeshCore()
    demandeur, autre = FauxClient(), FauxClient()
    p.clients = {demandeur, autre}
    p.client_en_vol = demandeur
    p.collecte_active = True
    p.evenement_fin_reponse = asyncio.Event()

    async def jouer():
        await p._router_depuis_upstream(bytes([code, 0, 0, 0]) + b"bonjour")
        p.minuteur_silence.cancel()
    asyncio.run(jouer())
    return demandeur, autre, p


def test_les_quatre_formats_de_message_recu():
    assert proxy.CODES_MESSAGE_RECU == {7, 8, 16, 17}


def test_message_v3_diffuse_aux_autres_et_rendu_au_demandeur():
    for code in (7, 8, 16, 17):
        demandeur, autre, p = _router(code)
        assert len(autre.trames) == 1 and autre.trames[0][3] == code
        assert demandeur.trames == []                    # il l'aura comme réponse à sa commande
        assert len(p.frames_reponse) == 1


def test_une_autre_reponse_reste_au_seul_demandeur():
    demandeur, autre, p = _router(10)                    # NO_MORE_MSGS
    assert autre.trames == [] and len(p.frames_reponse) == 1
