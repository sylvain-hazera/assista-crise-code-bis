"""Le proxy sert lui-même la base des nœuds (01/12/2026) : le nœud réel, à court de mémoire,
redémarre quand on la lui demande."""
import asyncio
import os

os.environ.setdefault("MESHTASTIC_TCP_HOST", "127.0.0.1")
os.environ.setdefault("PROXY_MDNS_ANNONCE", "false")

import proxy  # noqa: E402
from meshtastic.protobuf import mesh_pb2, portnums_pb2, telemetry_pb2  # noqa: E402


def paquet(de, port, charge, rx_time=1000, snr=5.0, hop_start=3, hop_limit=1):
    fr = mesh_pb2.FromRadio()
    p = fr.packet
    setattr(p, "from", de)
    p.to = 0xFFFFFFFF
    p.decoded.portnum = port
    p.decoded.payload = charge
    p.rx_time, p.rx_snr, p.hop_start, p.hop_limit = rx_time, snr, hop_start, hop_limit
    return fr


def lire(trame):
    fr = mesh_pb2.FromRadio(); fr.ParseFromString(trame[4:]); return fr


def test_la_base_retient_ce_qu_elle_entend():
    b = proxy.BaseNoeuds()
    b.noter(paquet(0x1234, portnums_pb2.NODEINFO_APP, mesh_pb2.User(id="!00001234", long_name="Bordeaux", short_name="BX").SerializeToString()))
    b.noter(paquet(0x1234, portnums_pb2.POSITION_APP, mesh_pb2.Position(latitude_i=448532020, longitude_i=-6342370).SerializeToString(), rx_time=2000))
    te = telemetry_pb2.Telemetry(); te.device_metrics.battery_level = 80
    b.noter(paquet(0x1234, portnums_pb2.TELEMETRY_APP, te.SerializeToString(), rx_time=3000))
    b.noter(paquet(0x9999, portnums_pb2.TEXT_MESSAGE_APP, b"inconnu"))       # pas de fiche créée
    assert list(b.noeuds) == [0x1234]
    n = b.noeuds[0x1234]
    assert n.user.long_name == "Bordeaux" and n.position.latitude_i == 448532020
    assert n.device_metrics.battery_level == 80 and n.last_heard == 3000 and n.hops_away == 2


def test_les_plus_recents_d_abord_et_taille_bornee():
    b = proxy.BaseNoeuds(maximum=2)
    for num, t in ((1, 100), (2, 300), (3, 200)):
        b.noter(paquet(num, portnums_pb2.NODEINFO_APP, mesh_pb2.User(long_name=str(num)).SerializeToString(), rx_time=t))
    assert [lire(x).node_info.num for x in b.trames()] == [2, 3]


def test_rafale_completee_avec_nos_noeuds_et_la_fin_du_client():
    b = proxy.BaseNoeuds()
    b.noter(paquet(7, portnums_pb2.NODEINFO_APP, mesh_pb2.User(long_name="sept").SerializeToString()))
    mi = mesh_pb2.FromRadio(); mi.my_info.my_node_num = 1
    rafale = [proxy._encadrer(mi.SerializeToString()), proxy.trame_fin_config(proxy.NODELESS_WANT_CONFIG_ID)]
    out = proxy.completer_rafale(rafale, b.trames(), 123456)
    assert [lire(x).WhichOneof("payload_variant") for x in out] == ["my_info", "node_info", "config_complete_id"]
    assert lire(out[-1]).config_complete_id == 123456


class FauxClient:
    def __init__(self):
        self.ecrit = b""

    def get_extra_info(self, cle):
        return ("172.16.1.33", 4242) if cle == "peername" else None

    def write(self, octets):
        self.ecrit += octets

    async def drain(self):
        pass


class FauxNoeud(FauxClient):
    pass


def test_demande_noeuds_seuls_servie_sans_toucher_le_noeud_reel():
    p = proxy.ProxyMeshtastic()
    p.upstream_writer = FauxNoeud()
    p.base.noter(paquet(7, portnums_pb2.NODEINFO_APP, mesh_pb2.User(long_name="sept").SerializeToString()))
    client = FauxClient()
    demande = mesh_pb2.ToRadio(); demande.want_config_id = 69421
    asyncio.run(p._traiter_trame_client(client, demande.SerializeToString()))
    assert p.upstream_writer.ecrit == b""                                   # rien envoyé au nœud
    trames = proxy._lire_trames(bytearray(client.ecrit))
    fr = [mesh_pb2.FromRadio.FromString(x) for x in trames]
    assert fr[0].node_info.num == 7 and fr[-1].config_complete_id == 69421


def test_rafale_complete_demandee_sans_noeuds_au_noeud_reel(monkeypatch):
    monkeypatch.setattr(proxy, "TIMEOUT_CONFIG_SECONDS", 0.05)
    p = proxy.ProxyMeshtastic()
    p.upstream_writer = FauxNoeud()
    client = FauxClient()
    demande = mesh_pb2.ToRadio(); demande.want_config_id = 987654
    asyncio.run(p._traiter_trame_client(client, demande.SerializeToString()))
    envoye = mesh_pb2.ToRadio.FromString(proxy._lire_trames(bytearray(p.upstream_writer.ecrit))[0])
    assert envoye.want_config_id == proxy.NODELESS_WANT_CONFIG_ID
    fin = mesh_pb2.FromRadio.FromString(proxy._lire_trames(bytearray(client.ecrit))[-1])
    assert fin.config_complete_id == 987654
