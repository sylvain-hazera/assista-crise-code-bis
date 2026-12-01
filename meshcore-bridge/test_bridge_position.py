"""Position des companions équipés d'un GPS (01/12/2026)."""
import asyncio
import os

os.environ.setdefault("DJANGO_API_URL", "http://localhost:8000/api")
os.environ.setdefault("COMPAGNON_ID", "00000000-0000-0000-0000-000000000000")
os.environ.setdefault("DJANGO_BRIDGE_EMAIL", "pont-essai@example.invalid")
os.environ.setdefault("DJANGO_BRIDGE_PASSWORD", "valeur-d-essai")

import bridge  # noqa: E402
from meshcore import EventType  # noqa: E402


class Ev:
    def __init__(self, type_, payload):
        self.type, self.payload = type_, payload


class FauxMeshCore:
    """self_info relu par APP_START : `apres` remplace `avant` (le GPS a trouvé sa position)."""
    def __init__(self, avant, apres, lpp=None):
        self.self_info, self._apres, self._lpp = avant, apres, lpp
        self.commands = self

    async def send_appstart(self):
        self.self_info = self._apres
        return Ev(EventType.SELF_INFO, self._apres)

    async def get_self_telemetry(self):
        return Ev(EventType.TELEMETRY_RESPONSE, {"lpp": self._lpp or []})


def test_self_info_relu_donne_la_position_du_gps():
    mc = FauxMeshCore({"adv_lat": 0.0, "adv_lon": 0.0}, {"adv_lat": 43.69, "adv_lon": -0.62})
    assert asyncio.run(bridge.lire_position_compagnon(mc)) == (43.69, -0.62)


def test_a_defaut_la_telemetrie_locale():
    lpp = [{"channel": 1, "type": "gps", "value": {"latitude": 43.7, "longitude": -0.6, "altitude": 90}}]
    mc = FauxMeshCore({}, {"adv_lat": 0.0, "adv_lon": 0.0}, lpp)
    assert asyncio.run(bridge.lire_position_compagnon(mc)) == (43.7, -0.6)


def test_sans_position():
    mc = FauxMeshCore({}, {"adv_lat": 0.0, "adv_lon": 0.0}, [{"type": "voltage", "value": 4.1}])
    assert asyncio.run(bridge.lire_position_compagnon(mc)) == (None, None)
    assert bridge.position_lpp([{"type": "gps", "value": {"latitude": 0.0, "longitude": 0.0}}]) == (None, None)
