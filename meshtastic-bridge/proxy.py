"""Proxy TCP pour un nœud Meshtastic WiFi partagé entre plusieurs consommateurs (téléphone,
Home Assistant, assista-crise) — pendant de meshcore-bridge/proxy.py, mais PAS pour la même
raison : contrairement à un companion MeshCore série (qui n'accepte qu'UNE seule connexion à la
fois, constaté en pratique), un vrai nœud Meshtastic WiFi accepte déjà nativement plusieurs
connexions TCP simultanées sur son API (port 4403 par défaut) — ce proxy n'est donc PAS
nécessaire pour "débloquer" un partage impossible autrement. Il sert à autre chose, demandé
explicitement : donner à tous les clients UNE seule adresse stable à connaître (celle du proxy,
pas celle du vrai nœud, potentiellement amenée à changer), et amortir une coupure/reconnexion
réseau au nœud réel sans que chaque client ait à ré-implémenter sa propre logique de retry.

Format de trame — lu directement dans le code source de la lib officielle `meshtastic`
(stream_interface.py : START1=0x94, START2=0xC3, HEADER_LEN=4), PAS deviné depuis de la
documentation :
  trame = 0x94 + 0xC3 + longueur (2 octets, BIG-endian — contrairement à MeshCore qui est en
  little-endian, voir meshcore-bridge/proxy.py) + payload protobuf.
  - payload envoyé par un client    : `ToRadio` (meshtastic.protobuf.mesh_pb2.ToRadio)
  - payload envoyé par le nœud réel : `FromRadio` (meshtastic.protobuf.mesh_pb2.FromRadio)

Routage :
  - trame d'un client -> nœud réel : transmise telle quelle, sans verrou ni file d'attente
    (contrairement à MeshCore) — un nœud Meshtastic gère nativement plusieurs commandes en vol,
    c'est justement ce que fait déjà son firmware pour ses propres clients TCP multiples.
  - trame du nœud réel -> clients : la quasi-totalité du trafic (paquets mesh, télémétrie,
    NodeInfo, position...) est diffusée à TOUS les clients connectés — exactement ce qu'un vrai
    nœud ferait lui-même en multi-client.
    SEULE EXCEPTION, la rafale de configuration initiale qu'un client demande à la connexion
    (`ToRadio.want_config_id`, entier aléatoire tiré par CE client) : le nœud y répond par une
    rafale de trames (MyInfo, un NodeInfo par nœud connu, Channel, Config...) qui ne porte cet
    identifiant que sur sa toute DERNIÈRE trame (`FromRadio.config_complete_id`, voir
    mesh_interface.py:_startConfig dans la lib vendue). Comme une seule connexion réelle est
    partagée ici, le proxy intercepte les `want_config_id`, sérialise les rafales concurrentes
    (verrou — une seule à la fois), et ne livre la rafale collectée qu'au client qui l'a
    demandée : sans ça, CHAQUE client recevrait le nodedb complet à chaque connexion d'un AUTRE
    client, et pourrait confondre sa configId avec celle d'un tiers.
    Le trafic "vivant" arrivant PENDANT cette rafale est quand même rediffusé aux autres clients
    déjà connectés (voir `_router_depuis_upstream`) — seul le client en cours de configuration
    ne le reçoit pas séparément : il se retrouvera mêlé à sa propre rafale, sans perte ni
    confusion de protocole possible (les trames restent des `FromRadio` bien formés, le client
    les traite selon leur propre type, peu importe l'ordre exact de réception).

⚠️ NON TESTÉ CONTRE UN VRAI NŒUD WIFI À CE JOUR — écrit à partir du protocole documenté dans le
code source de la lib `meshtastic` (déjà vendue dans ce projet, voir bridge.py et son mode TCP,
validé le 13/09 — voir README.md), en miroir du proxy MeshCore déjà en prod. Mais aucun nœud
WiFi Meshtastic n'est actuellement configuré dans cet environnement pour vérifier bout en bout
la logique de rafale de configuration ci-dessus (`want_config_id`/`config_complete_id`) : à
valider avec un vrai appareil avant un usage en cellule de crise réelle.

IMPORTANT : chaque client (app officielle, intégration Home Assistant, assista-crise) doit être
reconfiguré pour se connecter à CE proxy (host/port de ce service) plutôt que directement au
nœud réel — sinon rien n'est mutualisé.
"""

import asyncio
import ipaddress
import logging
import os
import socket

from meshtastic.mesh_interface import NODELESS_WANT_CONFIG_ID
from meshtastic.protobuf import mesh_pb2, portnums_pb2, telemetry_pb2

try:
    from zeroconf import ServiceInfo
    from zeroconf.asyncio import AsyncZeroconf
except ImportError:
    ServiceInfo = None
    AsyncZeroconf = None

logger = logging.getLogger("meshtastic-proxy")

START1 = 0x94
START2 = 0xC3

UPSTREAM_HOST = os.environ.get("MESHTASTIC_TCP_HOST")
UPSTREAM_PORT = int(os.environ.get("MESHTASTIC_TCP_PORT", "4403"))
if not UPSTREAM_HOST:
    raise RuntimeError("MESHTASTIC_TCP_HOST est requis (adresse IP du vrai nœud Meshtastic WiFi).")
LISTEN_HOST = os.environ.get("PROXY_LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("PROXY_LISTEN_PORT", "4403"))
RECONNECT_DELAY_SECONDS = int(os.environ.get("RECONNECT_DELAY_SECONDS", "5"))
# Garde-fou si le nœud réel ne renvoie jamais le config_complete_id attendu (déconnexion en plein
# milieu de la rafale, par ex.) — le client reçoit tout de même ce qui a déjà été collecté.
TIMEOUT_CONFIG_SECONDS = float(os.environ.get("TIMEOUT_CONFIG_SECONDS", "15"))
# Intervalle du heartbeat périodique une fois la connexion établie — 250s, sous les 300s par
# défaut de la lib officielle (mesh_interface.py:_startHeartbeat), marge de sécurité. Ce qui
# compte le plus n'est PAS cette valeur mais l'envoi d'un PREMIER heartbeat immédiatement après
# la fin de la toute première rafale de config (voir _demarrer_handshake_propre) : constaté en
# pratique le 2026-09-26, le nœud réel referme la connexion en moins de 3-5s si rien n'arrive
# juste après cette rafale — la lib officielle y échappe car elle envoie son 1er heartbeat dans
# le même tick que la détection de fin de rafale (_connected() -> _startHeartbeat() -> callback()
# immédiat), pas seulement au bout du 1er intervalle.
HEARTBEAT_INTERVAL_SECONDS = float(os.environ.get("HEARTBEAT_INTERVAL_SECONDS", "250"))

# Base des nœuds servie par le proxy (01/12/2026). Le nœud réel (ESP32 sans PSRAM, ~17 Ko de
# tas libre sur 186 Ko, lu sur /json/report) redémarre quand on lui demande sa base de nœuds :
# demande « nœuds seulement » (want_config_id 69421, firmware 2.7 ; ce que font l'application
# officielle et l'APK après 69420) ou rafale complète (id aléatoire : Home Assistant, anciennes
# applis). Constaté le 01/12 : 69421 sans réponse, puis connexion coupée et nœud redémarré
# (reboot_counter 20649). Le proxy ne transmet donc plus ces demandes : il répond lui-même avec
# les nœuds qu'il a entendus passer (NodeInfo, position, télémétrie), et pour une rafale complète
# il demande au nœud réel la configuration sans nœuds (69420) puis ajoute les siens.
NONCE_NOEUDS_SEULS = 69421
MAX_NOEUDS = int(os.environ.get("PROXY_MAX_NOEUDS", "300"))


# Clients admis (22/12/2026). Qui se connecte au proxy parle à la radio comme s'il la tenait :
# il émet sur ses canaux avec son identité, lit leurs clés, la reconfigure. PROXY_CLIENTS_AUTORISES
# liste les adresses ou réseaux admis (« 172.16.1.124, 172.18.0.0/16 ») ; la machine du proxy
# elle-même (127.0.0.1) l'est toujours. Variable vide : tout le réseau local, comme avant — le
# proxy le rappelle à son démarrage.
def lire_clients_autorises(texte):
    """None si rien n'est demandé (pas de filtre) ; sinon la liste des réseaux admis, vide si
    aucune entrée n'est lisible (seule la machine du proxy est alors admise)."""
    if not (texte or "").strip():
        return None
    reseaux = []
    for morceau in texte.split(","):
        morceau = morceau.strip()
        if not morceau:
            continue
        try:
            reseaux.append(ipaddress.ip_network(morceau, strict=False))
        except ValueError:
            logger.error("PROXY_CLIENTS_AUTORISES : « %s » n'est ni une adresse ni un réseau, ignoré.", morceau)
    return reseaux


CLIENTS_AUTORISES = lire_clients_autorises(os.environ.get("PROXY_CLIENTS_AUTORISES", ""))


def client_autorise(ip, reseaux=CLIENTS_AUTORISES) -> bool:
    if reseaux is None:
        return True
    try:
        adresse = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    adresse = getattr(adresse, "ipv4_mapped", None) or adresse
    return adresse.is_loopback or any(adresse in reseau for reseau in reseaux)


# Un client dont la connexion reste ouverte mais qui ne lit plus (téléphone en veille) remplit
# son tampon : sans limite, l'écriture vers lui ne rend plus la main et la lecture de la radio
# s'arrête pour tous les autres. Au-delà de ce délai il est déconnecté ; il se reconnectera.
DELAI_ECRITURE_CLIENT_S = float(os.environ.get("PROXY_DELAI_ECRITURE_CLIENT_S", "2"))


class BaseNoeuds:
    """Les nœuds entendus, au format `NodeInfo` d'une rafale de configuration."""

    def __init__(self, maximum: int = MAX_NOEUDS):
        self.noeuds: dict[int, mesh_pb2.NodeInfo] = {}
        self.maximum = maximum

    def _noeud(self, num: int) -> mesh_pb2.NodeInfo:
        n = self.noeuds.get(num)
        if n is None:
            n = mesh_pb2.NodeInfo(num=num)
            self.noeuds[num] = n
        return n

    def _borner(self, garder: int):
        while len(self.noeuds) > self.maximum:
            plus_ancien = min((x for x in self.noeuds.values() if x.num != garder), key=lambda x: x.last_heard)
            del self.noeuds[plus_ancien.num]

    def noter(self, from_radio: mesh_pb2.FromRadio):
        variante = from_radio.WhichOneof("payload_variant")
        if variante == "node_info":
            self._noeud(from_radio.node_info.num).MergeFrom(from_radio.node_info)
            self._borner(from_radio.node_info.num)
            return
        if variante != "packet":
            return
        paquet = from_radio.packet
        if paquet.WhichOneof("payload_variant") != "decoded" or not getattr(paquet, "from"):
            return
        num = getattr(paquet, "from")
        d = paquet.decoded
        try:
            if d.portnum == portnums_pb2.NODEINFO_APP:
                u = mesh_pb2.User(); u.ParseFromString(d.payload)
                n = self._noeud(num); n.user.CopyFrom(u)
            elif d.portnum == portnums_pb2.POSITION_APP:
                pos = mesh_pb2.Position(); pos.ParseFromString(d.payload)
                if pos.latitude_i or pos.longitude_i:
                    self._noeud(num).position.CopyFrom(pos)
            elif d.portnum == portnums_pb2.TELEMETRY_APP:
                te = telemetry_pb2.Telemetry(); te.ParseFromString(d.payload)
                if te.WhichOneof("variant") == "device_metrics":
                    self._noeud(num).device_metrics.CopyFrom(te.device_metrics)
            elif num not in self.noeuds:
                return
        except Exception:
            return
        n = self.noeuds.get(num)
        if n is None:
            return
        if paquet.rx_time:
            n.last_heard = paquet.rx_time
        if paquet.rx_snr:
            n.snr = paquet.rx_snr
        if paquet.hop_start:
            n.hops_away = max(0, paquet.hop_start - paquet.hop_limit)
        self._borner(num)

    def trames(self, sauf: int | None = None) -> list[bytes]:
        """Une trame FromRadio(node_info) par nœud connu, les plus récents d'abord."""
        out = []
        for n in sorted(self.noeuds.values(), key=lambda x: x.last_heard, reverse=True):
            if n.num == sauf:
                continue
            fr = mesh_pb2.FromRadio(); fr.node_info.CopyFrom(n)
            out.append(_encadrer(fr.SerializeToString()))
        return out


def completer_rafale(trames: list[bytes], noeuds: list[bytes], demande: int) -> list[bytes]:
    """Rafale sans nœuds du nœud réel -> rafale complète pour le client : nos nœuds juste avant la
    fin, et la fin portant l'identifiant que le client a demandé (sinon il ne la reconnaît pas)."""
    fin = trame_fin_config(NODELESS_WANT_CONFIG_ID)
    sans_fin = [x for x in trames if x != fin]
    return sans_fin + noeuds + [trame_fin_config(demande)]


def trame_fin_config(config_id: int) -> bytes:
    fr = mesh_pb2.FromRadio(); fr.config_complete_id = config_id
    return _encadrer(fr.SerializeToString())


# Marqueur non-writer utilisé comme "client" fictif pour la poignée de main que le proxy fait
# lui-même à la connexion (voir _demarrer_handshake_propre) — jamais présent dans self.clients,
# donc jamais confondu avec un vrai client par _router_depuis_upstream/_envoyer.
_SENTINEL_PROPRE = object()

# Annonce mDNS : le firmware Meshtastic officiel (nœuds WiFi) s'annonce lui-même en
# "_meshtastic._tcp.local." pour la découverte réseau de l'app — ce proxy fait pareil, avec
# "role"=proxy dans les properties pour se distinguer d'un vrai nœud si besoin. Même logique
# best-effort que meshcore-bridge/proxy.py (zeroconf absent ou réseau sans multicast -> le proxy
# continue sans, juste non découvrable automatiquement).
MDNS_SERVICE_TYPE = "_meshtastic._tcp.local."
MDNS_ACTIF = os.environ.get("PROXY_MDNS_ANNONCE", "true").strip().lower() not in ("0", "false", "non")
MDNS_NOM_INSTANCE = os.environ.get("PROXY_MDNS_NOM", socket.gethostname())


def _lire_trames(tampon: bytearray):
    """Extrait toutes les trames FromRadio/ToRadio complètes disponibles dans `tampon` (mutable,
    vidé au fur et à mesure) — même principe que meshcore-bridge/proxy.py:_lire_trames, mais
    marqueur sur 2 octets (0x94 0xC3, pas 1) et longueur BIG-endian (voir stream_interface.py de
    la lib officielle). Ignore tout octet parasite avant un marqueur, en préservant un éventuel
    dernier octet 0x94 pouvant être le début d'un marqueur coupé entre deux lectures réseau."""
    trames = []
    while True:
        idx = tampon.find(bytes([START1, START2]))
        if idx < 0:
            if len(tampon) > 1:
                del tampon[:-1]
            break
        if idx > 0:
            del tampon[:idx]
        if len(tampon) < 4:
            break
        taille = int.from_bytes(tampon[2:4], "big", signed=False)
        if len(tampon) < 4 + taille:
            break
        payload = bytes(tampon[4:4 + taille])
        del tampon[:4 + taille]
        trames.append(payload)
    return trames


def _encadrer(payload: bytes) -> bytes:
    return bytes([START1, START2]) + len(payload).to_bytes(2, "big") + payload


def _ip_locale_annoncable() -> str | None:
    """Voir meshcore-bridge/proxy.py, même fonction et même technique (aucun paquet réellement
    envoyé, juste une connexion UDP factice pour lire l'IP source choisie par le noyau)."""
    if LISTEN_HOST not in ("0.0.0.0", "::", ""):
        return LISTEN_HOST
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


class ProxyMeshtastic:
    def __init__(self):
        self.upstream_writer: asyncio.StreamWriter | None = None
        self._mdns_zeroconf: "AsyncZeroconf | None" = None
        self._mdns_info: "ServiceInfo | None" = None
        self.clients: set[asyncio.StreamWriter] = set()
        # Une seule rafale de configuration collectée à la fois — un 2e client demandant sa
        # config pendant qu'on en collecte déjà une attend simplement son tour (verrou), pour ne
        # jamais mélanger deux rafales dans le même tampon de collecte.
        self.verrou_config = asyncio.Lock()
        self.config_id_en_cours: int | None = None
        self.client_en_config: asyncio.StreamWriter | None = None
        self.frames_config: list[bytes] = []
        self.evenement_config_terminee: asyncio.Event | None = None
        self._tache_heartbeat: asyncio.Task | None = None
        self.base = BaseNoeuds()
        self.mon_num: int | None = None
        # Connexions refusées depuis que le nœud réel est absent (une seule ligne de journal).
        self._refus_sans_radio = 0

    async def demarrer(self):
        asyncio.create_task(self._boucle_upstream())
        await self._annoncer_mdns()
        if CLIENTS_AUTORISES is None:
            logger.warning("PROXY_CLIENTS_AUTORISES est vide : toute machine du réseau qui joint %s:%s "
                           "peut piloter la radio.", LISTEN_HOST, LISTEN_PORT)
        else:
            logger.info("Clients admis : cette machine et %s.", ", ".join(str(r) for r in CLIENTS_AUTORISES) or "aucun autre")
        serveur = await asyncio.start_server(self._gerer_client, LISTEN_HOST, LISTEN_PORT)
        logger.info("Proxy en écoute sur %s:%s (nœud réel : %s:%s).", LISTEN_HOST, LISTEN_PORT, UPSTREAM_HOST, UPSTREAM_PORT)
        try:
            async with serveur:
                await serveur.serve_forever()
        finally:
            await self._retirer_annonce_mdns()

    async def _annoncer_mdns(self):
        if AsyncZeroconf is None:
            logger.warning("zeroconf non installé — annonce mDNS désactivée.")
            return
        if not MDNS_ACTIF:
            logger.info("Annonce mDNS désactivée (PROXY_MDNS_ANNONCE=false).")
            return
        ip = _ip_locale_annoncable()
        if ip is None:
            logger.warning("Impossible de déterminer une IP locale à annoncer — mDNS désactivé.")
            return
        nom_service = f"{MDNS_NOM_INSTANCE}.{MDNS_SERVICE_TYPE}"
        info = ServiceInfo(
            MDNS_SERVICE_TYPE, nom_service,
            addresses=[socket.inet_aton(ip)], port=LISTEN_PORT,
            server=f"{MDNS_NOM_INSTANCE}.local.",
            properties={"role": "proxy", "protocole": "meshtastic"},
        )
        zc = AsyncZeroconf()
        try:
            await zc.async_register_service(info)
        except Exception:
            logger.exception("Échec de l'annonce mDNS — le proxy continue sans.")
            await zc.async_close()
            return
        self._mdns_zeroconf = zc
        self._mdns_info = info
        logger.info("Annoncé en mDNS : %s (%s:%s)", nom_service, ip, LISTEN_PORT)

    async def _retirer_annonce_mdns(self):
        if self._mdns_zeroconf is None:
            return
        try:
            await self._mdns_zeroconf.async_unregister_service(self._mdns_info)
        except Exception:
            logger.exception("Échec du retrait de l'annonce mDNS.")
        finally:
            await self._mdns_zeroconf.async_close()
            self._mdns_zeroconf = None

    async def _boucle_upstream(self):
        while True:
            tache_lecture = None
            try:
                logger.info("Connexion au nœud réel %s:%s...", UPSTREAM_HOST, UPSTREAM_PORT)
                reader, writer = await asyncio.open_connection(UPSTREAM_HOST, UPSTREAM_PORT)
                self.upstream_writer = writer
                # Désactive l'algorithme de Nagle : sans ça, un petit paquet (ex: notre
                # heartbeat de 6 octets encadrés) peut rester quelques ms en attente côté OS
                # avant émission réelle — marge qu'on ne peut pas se permettre de perdre vu le
                # délai très court observé entre fin de rafale et fermeture par le nœud réel
                # (constaté le 2026-09-26, souvent < 20ms).
                sock = writer.get_extra_info("socket")
                if sock is not None:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # Préambule de réveil envoyé par tout vrai client avant d'attendre quoi que ce
                # soit (voir stream_interface.py:connect() de la lib officielle — 32 octets
                # START2, PAS START1+START2, exactement comme le fait la lib) : sans lui, le
                # nœud réel referme la connexion presque aussitôt (constaté en pratique le
                # 2026-09-26 — connexion acceptée puis coupée sans réponse dans la seconde).
                writer.write(bytes([START2] * 32))
                await writer.drain()
                await asyncio.sleep(0.1)
                logger.info("Connecté au nœud réel.")

                # La boucle de lecture doit déjà tourner AVANT la poignée de main ci-dessous
                # (elle attend une réponse du nœud réel, reçue par cette même boucle) — d'où la
                # tâche séparée plutôt qu'un simple `await` bloquant.
                tache_lecture = asyncio.create_task(self._boucle_lecture_upstream(reader))
                await self._demarrer_handshake_propre()
                self._tache_heartbeat = asyncio.create_task(self._boucle_heartbeat())
                if self._refus_sans_radio:
                    logger.info("Nœud réel rejoint : %d connexion(s) refusée(s) pendant son absence.",
                                self._refus_sans_radio)
                    self._refus_sans_radio = 0
                await tache_lecture
            except Exception:
                logger.exception("Connexion au nœud réel perdue, nouvelle tentative dans %ds.", RECONNECT_DELAY_SECONDS)
                self.upstream_writer = None
                # Sans la radio, ce qu'un client envoie ne part nulle part. Lui laisser croire
                # que la liaison tient lui ferait dire « envoyé » à des messages perdus : sa
                # connexion est coupée (et les nouvelles refusées, voir _gerer_client), il voit
                # la panne et réessaie.
                self._couper_tous("nœud réel perdu")
                if self.evenement_config_terminee is not None and not self.evenement_config_terminee.is_set():
                    self.evenement_config_terminee.set()
                if self._tache_heartbeat is not None:
                    self._tache_heartbeat.cancel()
                    self._tache_heartbeat = None
                if tache_lecture is not None:
                    tache_lecture.cancel()
                await asyncio.sleep(RECONNECT_DELAY_SECONDS)

    async def _boucle_lecture_upstream(self, reader: asyncio.StreamReader):
        tampon = bytearray()
        while True:
            data = await reader.read(4096)
            if not data:
                raise ConnectionError("nœud réel déconnecté")
            tampon.extend(data)
            for payload in _lire_trames(tampon):
                await self._router_depuis_upstream(payload)

    async def _demarrer_handshake_propre(self):
        """Le proxy se comporte lui-même comme un client dès la connexion établie — demande sa
        propre rafale de configuration (`want_config_id` fictif, via `_SENTINEL_PROPRE`, jamais
        livrée à un vrai client) puis envoie IMMÉDIATEMENT un heartbeat dès la fin de cette
        rafale. Voir le commentaire de HEARTBEAT_INTERVAL_SECONDS : c'est cette immédiateté,
        pas la fréquence des heartbeats suivants, qui évite au nœud réel de refermer la
        connexion juste après avoir fini de l'envoyer.

        Utilise NODELESS_WANT_CONFIG_ID (valeur spéciale demandant au nœud de NE PAS envoyer sa
        base de nœuds connus, voir mesh_interface.py de la lib officielle) plutôt qu'un id
        aléatoire : constaté en direct le 2026-09-26 via l'interface web de diagnostic du nœud
        (http://<IP>/json/report) que son heap_free ne représente qu'environ 8% de son
        heap_total — la rafale COMPLÈTE (avec nodedb, ~15 Ko/153 trames observées) épuise cette
        mémoire déjà rare et le nœud referme alors la connexion, quel que soit le délai de
        réponse du client (testé : heartbeat immédiat et TCP_NODELAY n'ont rien changé). Le
        proxy n'a de toute façon pas besoin de cette base pour lui-même — un vrai client
        (téléphone, Home Assistant) qui la demande via son PROPRE want_config_id la reçoit
        normalement, sans changement de comportement pour lui."""
        mon_config_id = NODELESS_WANT_CONFIG_ID
        async with self.verrou_config:
            self.config_id_en_cours = mon_config_id
            self.client_en_config = _SENTINEL_PROPRE
            self.frames_config = []
            self.evenement_config_terminee = asyncio.Event()

            to_radio = mesh_pb2.ToRadio()
            to_radio.want_config_id = mon_config_id
            self.upstream_writer.write(_encadrer(to_radio.SerializeToString()))
            await self.upstream_writer.drain()

            try:
                await asyncio.wait_for(self.evenement_config_terminee.wait(), timeout=TIMEOUT_CONFIG_SECONDS)
                logger.info("Poignée de main initiale avec le nœud réel terminée (%d trame(s)).", len(self.frames_config))
            except asyncio.TimeoutError:
                logger.warning("Pas de config_complete_id reçu pour la poignée de main initiale — on continue quand même.")
            finally:
                self.client_en_config = None
                self.config_id_en_cours = None
                self.evenement_config_terminee = None
        await self._envoyer_heartbeat()

    async def _boucle_heartbeat(self):
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
            await self._envoyer_heartbeat()

    async def _envoyer_heartbeat(self):
        if self.upstream_writer is None:
            return
        try:
            hb = mesh_pb2.ToRadio()
            hb.heartbeat.CopyFrom(mesh_pb2.Heartbeat())
            self.upstream_writer.write(_encadrer(hb.SerializeToString()))
            await self.upstream_writer.drain()
            logger.debug("Heartbeat envoyé au nœud réel.")
        except Exception:
            logger.exception("Échec d'envoi du heartbeat au nœud réel.")

    async def _router_depuis_upstream(self, payload: bytes):
        trame = _encadrer(payload)
        try:
            fr = mesh_pb2.FromRadio()
            fr.ParseFromString(payload)
            if fr.WhichOneof("payload_variant") == "my_info":
                self.mon_num = fr.my_info.my_node_num
            self.base.noter(fr)
        except Exception:
            pass

        if self.client_en_config is not None:
            self.frames_config.append(trame)
            fin_rafale = False
            try:
                from_radio = mesh_pb2.FromRadio()
                from_radio.ParseFromString(payload)
                fin_rafale = (
                    from_radio.WhichOneof("payload_variant") == "config_complete_id"
                    and from_radio.config_complete_id == self.config_id_en_cours
                )
            except Exception:
                logger.debug("Trame FromRadio illisible pendant une rafale de config, ignorée pour la détection de fin.")
            # Trafic vivant potentiellement mêlé à la rafale : rediffusé aux AUTRES clients déjà
            # connectés (voir docstring du module) — seul celui en cours de configuration ne le
            # reçoit pas séparément, il l'a déjà dans sa propre rafale collectée.
            for client in list(self.clients):
                if client is not self.client_en_config:
                    await self._envoyer(client, trame)
            if fin_rafale and self.evenement_config_terminee is not None:
                self.evenement_config_terminee.set()
            return

        for client in list(self.clients):
            await self._envoyer(client, trame)

    async def _gerer_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        pair = writer.get_extra_info("peername")
        if not client_autorise((pair or (None,))[0], CLIENTS_AUTORISES):
            logger.warning("Client REFUSÉ : %s (adresse absente de PROXY_CLIENTS_AUTORISES).", pair)
            writer.close()
            return
        if self.upstream_writer is None:
            # Une ligne par panne, pas par essai : un client se représente chaque seconde.
            if not self._refus_sans_radio:
                logger.warning("Client %s refusé : nœud réel non connecté (les suivants le seront "
                               "aussi, sans autre ligne, jusqu'à son retour).", pair)
            self._refus_sans_radio += 1
            writer.close()
            return
        logger.info("Client connecté : %s", pair)
        self.clients.add(writer)
        tampon = bytearray()
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                tampon.extend(data)
                for payload in _lire_trames(tampon):
                    await self._traiter_trame_client(writer, payload)
        except Exception:
            logger.exception("Erreur avec le client %s.", pair)
        finally:
            logger.info("Client déconnecté : %s", pair)
            self.clients.discard(writer)
            if self.client_en_config is writer and self.evenement_config_terminee is not None:
                self.evenement_config_terminee.set()
            try:
                writer.close()
            except Exception:
                pass

    async def _traiter_trame_client(self, writer: asyncio.StreamWriter, payload: bytes):
        if self.upstream_writer is None:
            logger.warning("Trame cliente reçue mais nœud réel non connecté : client déconnecté.")
            self._couper_client(writer)
            return
        try:
            to_radio = mesh_pb2.ToRadio()
            to_radio.ParseFromString(payload)
            est_want_config = to_radio.WhichOneof("payload_variant") == "want_config_id"
        except Exception:
            est_want_config = False

        if not est_want_config:
            self.upstream_writer.write(_encadrer(payload))
            await self.upstream_writer.drain()
            return

        demande = to_radio.want_config_id
        pair = writer.get_extra_info("peername")
        if demande == NONCE_NOEUDS_SEULS:
            # Servie par le proxy : jamais transmise au nœud réel (voir BaseNoeuds).
            trames = self.base.trames(sauf=None)
            logger.info("Base des nœuds demandée par %s : %d nœud(s) servi(s) par le proxy.", pair, len(trames))
            for trame_noeud in trames:
                await self._envoyer(writer, trame_noeud)
            await self._envoyer(writer, trame_fin_config(demande))
            return
        # Rafale complète (id aléatoire) : configuration sans nœuds au nœud réel, nos nœuds ensuite.
        complete = demande != NODELESS_WANT_CONFIG_ID
        if complete:
            to_radio.want_config_id = NODELESS_WANT_CONFIG_ID
            payload = to_radio.SerializeToString()

        async with self.verrou_config:
            if self.upstream_writer is None:
                logger.warning("Nœud réel déconnecté juste avant l'envoi, want_config_id abandonné.")
                return
            logger.info("Rafale de configuration demandée par %s (id=%d%s).", pair, demande,
                        ", sans nœuds au nœud réel" if complete else "")
            self.config_id_en_cours = to_radio.want_config_id
            self.client_en_config = writer
            self.frames_config = []
            self.evenement_config_terminee = asyncio.Event()

            self.upstream_writer.write(_encadrer(payload))
            await self.upstream_writer.drain()

            try:
                await asyncio.wait_for(self.evenement_config_terminee.wait(), timeout=TIMEOUT_CONFIG_SECONDS)
            except asyncio.TimeoutError:
                logger.warning("Pas de config_complete_id reçu dans le délai — %d trame(s) tout de même livrée(s).", len(self.frames_config))
            finally:
                self.client_en_config = None
                self.config_id_en_cours = None
                self.evenement_config_terminee = None

            trames = self.frames_config
            if complete:
                trames = completer_rafale(trames, self.base.trames(sauf=self.mon_num), demande)
            logger.debug("Rafale de configuration complète : %d trame(s) pour ce client.", len(trames))
            for trame_config in trames:
                await self._envoyer(writer, trame_config)

    async def _envoyer(self, writer: asyncio.StreamWriter, trame: bytes):
        try:
            writer.write(trame)
            await asyncio.wait_for(writer.drain(), DELAI_ECRITURE_CLIENT_S)
        except asyncio.TimeoutError:
            logger.warning("Client %s : ne lit plus depuis %s s, déconnecté pour ne pas retenir les autres.",
                           writer.get_extra_info("peername"), DELAI_ECRITURE_CLIENT_S)
            self._couper_client(writer)
        except Exception:
            logger.exception("Échec d'envoi vers un client, retiré.")
            self.clients.discard(writer)

    def _couper_tous(self, motif: str):
        clients = list(self.clients)
        if clients:
            logger.warning("%d client(s) déconnecté(s) : %s.", len(clients), motif)
        for client in clients:
            self._couper_client(client)

    def _couper_client(self, writer: asyncio.StreamWriter):
        """Retire un client et coupe sa connexion sans attendre que son tampon se vide."""
        self.clients.discard(writer)
        try:
            writer.transport.abort()
        except Exception:
            logger.debug("Coupure d'un client.", exc_info=True)


async def main():
    proxy = ProxyMeshtastic()
    await proxy.demarrer()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(main())
