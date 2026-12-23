"""Proxy TCP pour companion MeshCore partagé entre plusieurs consommateurs (ex: Home Assistant
+ assista-crise) — le companion n'accepte qu'UNE seule connexion TCP longue à la fois (constaté
en pratique, pas juste documenté). Ce proxy garde l'unique connexion réelle vers le companion, et
expose un port local sur lequel plusieurs clients peuvent se connecter en même temps.

Format de trame — lu directement dans le code source de la lib `meshcore` (tcp_cx.py), PAS
deviné depuis de la documentation :
  - trame envoyée par un client   : 0x3C + longueur (2 octets, little-endian) + payload
  - trame envoyée par le companion : 0x3E + longueur (2 octets, little-endian) + payload
  - le premier octet du payload est un code (`PacketType` dans meshcore/packets.py) :
    < 0x80  = réponse directe à une commande (ex: SELF_INFO, MSG_SENT, CONTACT_MSG_RECV...)
    >= 0x80 = notification push, non sollicitée (ADVERTISEMENT, MESSAGES_WAITING, ACK...)

Routage :
  - trame d'un client -> companion : sérialisée via un verrou global — une seule commande en
    vol vers le companion réel à la fois, tout client confondu. Envoyer la commande d'un 2e
    client avant la réponse au 1er déroute un appareil embarqué qui ne traite qu'une commande
    à la fois (constaté : ça cassait la connexion réelle en pratique, pas juste en théorie).
  - trame du companion -> clients :
      - code < 0x80  : livrée uniquement au client dont la commande est actuellement en vol —
        SAUF CONTACT_MSG_RECV/CHANNEL_MSG_RECV (0x07/0x08, et 0x10/0x11 en v3, voir CODES_MESSAGE_RECU) : un message
        reçu n'est délivré par le companion qu'UNE fois, au premier qui le demande après un
        MESSAGES_WAITING ; sans diffusion à tous, seul le client "gagnant" de la course
        (ex: Home Assistant) le verrait, jamais l'autre (ex: assista-crise).
      - code >= 0x80 : diffusée à TOUS les clients connectés (personne n'a demandé, tout le
        monde doit voir).

IMPORTANT : Home Assistant doit être reconfiguré pour se connecter à CE proxy (host/port de ce
service) plutôt que directement au companion — sinon il continue de prendre la seconde connexion
directe que le companion n'accepte pas, et rien n'est résolu.
"""

import asyncio
import hashlib
import ipaddress
import logging
import os
import socket

from meshcore.packets import CommandType, BinaryReqType

try:
    from zeroconf import ServiceInfo
    from zeroconf.asyncio import AsyncZeroconf
except ImportError:
    ServiceInfo = None
    AsyncZeroconf = None

try:
    import serial_asyncio_fast
except ImportError:
    serial_asyncio_fast = None

logger = logging.getLogger("meshcore-proxy")

_NOMS_COMMANDES = {c.value: c.name for c in CommandType}
_NOMS_REQ_BINAIRES = {r.value: r.name for r in BinaryReqType}


def _decrire_commande(payload: bytes) -> str:
    """Résumé lisible d'une commande cliente pour le log — code CommandType, et pour un
    BINARY_REQ (50, ex: req_status_sync/req_telemetry_sync — voir meshcore/commands/base.py
    send_binary_req) la pubkey destinataire complète (payload[1:33]) et le type de requête
    binaire (payload[33]), seule façon de savoir QUI un client interroge sans dupliquer tout
    le parsing de la lib meshcore ici."""
    if not payload:
        return "(payload vide)"
    code = payload[0]
    nom = _NOMS_COMMANDES.get(code, f"code={code}")
    if code == CommandType.BINARY_REQ.value and len(payload) >= 34:
        dst_pubkey = payload[1:33].hex()
        type_req = _NOMS_REQ_BINAIRES.get(payload[33], f"type={payload[33]}")
        return f"{nom} dst={dst_pubkey} req_type={type_req}"
    return f"{nom} ({len(payload)} octet(s))"

# CONNEXION_TYPE : TCP (compagnon distant sur le LAN, historique) ou SERIE (compagnon branché
# en USB directement sur l'hôte du proxy — cas d'un satellite Raspberry Pi, voir satellite/
# docker-compose.yml). Pas de BLE ici : contrairement à bridge.py, ce proxy tourne sans
# interaction humaine pour l'appairage, et BLE n'apporte rien qu'USB ne fasse déjà en local.
CONNEXION_TYPE = os.environ.get("MESHCORE_CONNEXION_TYPE", "TCP").upper()
UPSTREAM_HOST = os.environ.get("MESHCORE_TCP_HOST")
UPSTREAM_PORT = int(os.environ.get("MESHCORE_TCP_PORT", "5000"))
SERIE_DEVICE = os.environ.get("MESHCORE_SERIE_DEVICE")
SERIE_BAUDRATE = int(os.environ.get("MESHCORE_SERIE_BAUDRATE", "115200"))

if CONNEXION_TYPE == "TCP" and not UPSTREAM_HOST:
    raise RuntimeError("MESHCORE_TCP_HOST est requis pour une connexion TCP (MESHCORE_CONNEXION_TYPE=TCP).")
if CONNEXION_TYPE == "SERIE" and not SERIE_DEVICE:
    raise RuntimeError("MESHCORE_SERIE_DEVICE est requis pour une connexion série (ex: /dev/ttyUSB0).")
if CONNEXION_TYPE not in ("TCP", "SERIE"):
    raise RuntimeError(f"MESHCORE_CONNEXION_TYPE inconnu : {CONNEXION_TYPE!r} (attendu TCP ou SERIE).")
LISTEN_HOST = os.environ.get("PROXY_LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("PROXY_LISTEN_PORT", "5050"))
RECONNECT_DELAY_SECONDS = int(os.environ.get("RECONNECT_DELAY_SECONDS", "5"))

# Clé privée de la radio (19/11/2026) : EXPORT_PRIVATE_KEY la livre en clair, IMPORT_PRIVATE_KEY
# la remplace -- c'est l'identité de la radio sur le réseau (qui l'a se fait passer pour elle et
# lit ses messages directs). Le proxy écoute tout le réseau local : seuls les appareils listés ici
# y ont droit. Home Assistant (intégration meshcore-ha) en a besoin pour signer ses envois vers la
# carte MeshCore et vers mqtt.meshmapper.net. Assista-Crise, lui, ne l'utilise jamais. Liste vide
# (défaut) : refusé à tous. Un refus répond DISABLED, ce que répond une radio dont le firmware
# interdit l'export -- les clients savent le traiter.
CODES_CLE_PRIVEE = {CommandType.EXPORT_PRIVATE_KEY.value, CommandType.IMPORT_PRIVATE_KEY.value}
AUTORISES_CLE_PRIVEE = frozenset(
    ip.strip() for ip in os.environ.get("PROXY_CLE_PRIVEE_AUTORISES", "").split(",") if ip.strip())
CODE_DISABLED = 15   # meshcore.packets.PacketType.DISABLED


def cle_privee_refusee(payload: bytes, ip: str | None, autorises=None) -> bool:
    """Vrai si cette commande touche la clé privée et que l'appareil n'est pas autorisé."""
    autorises = AUTORISES_CLE_PRIVEE if autorises is None else autorises
    return bool(payload) and payload[0] in CODES_CLE_PRIVEE and (ip or "") not in autorises


# Région imposée (01/12/2026) : rien ne sort de la radio en inondation SANS région ; ce qui
# partirait sans région (notamment sur le Public Channel) part avec celle-ci (ex. « fr » -> #fr).
# Une région précise choisie par un client (#fr-33...) est conservée. Le firmware (companion v1.16,
# examples/companion_radio/MyMesh.cpp, sendFloodScoped) prend la région de session si un client
# en a posé une (SET_FLOOD_SCOPE 54), sinon la région par défaut (SET_DEFAULT_FLOOD_SCOPE 63) ; et
# SET_FLOOD_SCOPE [54, 1] force l'envoi SANS région jusqu'au redémarrage de la radio, pour TOUS
# les clients du proxy. Le proxy étant le seul chemin vers la radio, il réécrit donc les
# commandes qui feraient partir sans région (la radio répond OK comme d'habitude), et à chaque
# connexion pose la région par défaut si la radio n'en a pas. Vide (défaut) : aucune intervention.
REGION_IMPOSEE = os.environ.get("PROXY_REGION_IMPOSEE", "").strip().lstrip("#").lower()
CODE_SET_SCOPE = CommandType.SET_FLOOD_SCOPE.value               # 54
CODE_SET_SCOPE_DEFAUT = CommandType.SET_DEFAULT_FLOOD_SCOPE.value  # 63
CODE_GET_SCOPE_DEFAUT = CommandType.GET_DEFAULT_FLOOD_SCOPE.value  # 64
CODE_REP_SCOPE_DEFAUT = 28   # PacketType.DEFAULT_FLOOD_SCOPE


def cle_region(nom: str) -> bytes:
    """Clé de transport d'une région : 16 premiers octets du SHA-256 de « #nom » (firmware
    TransportKeyStore::getAutoKeyFor, et meshcore/commands/messaging.py set_flood_scope)."""
    return hashlib.sha256(("#" + nom.lstrip("#")).encode("utf-8")).digest()[:16]


def trame_scope_defaut(nom: str) -> bytes:
    """SET_DEFAULT_FLOOD_SCOPE : code, nom sur 31 octets (sans #, terminé par des zéros), clé."""
    return bytes([CODE_SET_SCOPE_DEFAUT]) + nom.encode("utf-8")[:30].ljust(31, b"\0") + cle_region(nom)


def imposer_region(payload: bytes, region: str | None = None) -> bytes:
    """Rend la commande à envoyer à la radio : inchangée, sauf si elle ferait partir les messages
    SANS région. Une région précise choisie par un client (#fr-33, #eu...) est conservée.
      - SET_FLOOD_SCOPE [54, 1] (forcer l'envoi sans région) devient [54, 0] : retour à la
        région par défaut, qui est la région imposée ;
      - SET_DEFAULT_FLOOD_SCOPE sans nom (effacement de la région par défaut) pose la région
        imposée à la place."""
    region = REGION_IMPOSEE if region is None else region
    if not region or not payload:
        return payload
    if payload[0] == CODE_SET_SCOPE and len(payload) >= 2 and payload[1] == 1:
        return bytes([CODE_SET_SCOPE, 0])
    if payload[0] == CODE_SET_SCOPE_DEFAUT and len(payload) < 1 + 31 + 16:
        return trame_scope_defaut(region)
    return payload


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


PUSH_THRESHOLD = 0x80
# CONTACT_MSG_RECV, CHANNEL_MSG_RECV (meshcore/packets.py) : un message reçu par le companion
# n'est délivré qu'UNE fois, au premier client qui appelle get_msg() après le push
# MESSAGES_WAITING — sans ce traitement spécial, seul le client "gagnant" de la course voit le
# contenu (constaté : avec Home Assistant ET assista-crise connectés, l'autre ne reçoit jamais
# rien). On diffuse donc ces deux codes à tous les clients, pas seulement au demandeur.
# Les mêmes messages au format v3 (CONTACT_MSG_RECV_V3 / CHANNEL_MSG_RECV_V3, 16 et 17, avec le SNR) :
# c'est ce que la radio envoie dès qu'un client s'annonce en version 3 (APP_START), soit toutes les
# applications actuelles. Oubliés jusqu'au 03/12/2026 : chaque message n'allait qu'au client le plus
# rapide (souvent le pont du serveur), la tablette et Home Assistant ne le voyaient jamais.
CODES_MESSAGE_RECU = {0x07, 0x08, 0x10, 0x11}
# 0.3s à l'origine : trop court sous charge réelle (plusieurs clients partageant la même
# connexion companion, dont un qui sonde la batterie toutes les 5s) — une rafale multi-trames
# (ex: CHANNEL_INFO, une par canal) qui dépasse ce délai de silence se fait couper en cours de
# route : le proxy livre ce qu'il a déjà reçu et referme la fenêtre, puis les trames arrivant
# après sont journalisées "reçue sans commande en attente, ignorée" et jetées — jamais
# transmises à personne. Constaté en direct le 2026-09-16 (CHANNEL_INFO perdu 20s après la
# connexion d'un client, pendant qu'un autre pollait GET_BATT_AND_STORAGE toutes les 5s).
SILENCE_FIN_REPONSE = 0.9  # secondes de silence avant de considérer une réponse (mono ou multi-trames) terminée
TIMEOUT_MAX_REPONSE = 8.0  # garde-fou si le companion ne répond jamais du tout

# Annonce mDNS : ce proxy expose un port TCP local partagé, exactement comme le ferait un vrai
# nœud MeshCore sur le LAN — utile pour que satellite/decouverte_lan.py (ou tout autre outil de
# découverte) le trouve automatiquement sans IP codée en dur. Nom de service choisi ici même
# (pas deviné depuis un firmware réel, contrairement aux nœuds physiques — voir la note du
# cadrage "Chantier B" sur SERVICE_TYPES_MDNS) : "role"=proxy dans les properties permet de le
# distinguer d'un vrai nœud si jamais les deux finissaient par partager le même type de service.
MDNS_SERVICE_TYPE = "_meshcore._tcp.local."
MDNS_ACTIF = os.environ.get("PROXY_MDNS_ANNONCE", "true").strip().lower() not in ("0", "false", "non")
MDNS_NOM_INSTANCE = os.environ.get("PROXY_MDNS_NOM", socket.gethostname())


def _lire_trames(tampon: bytearray, marqueur: int):
    """Extrait toutes les trames complètes disponibles dans `tampon` (mutable, vidé au fur et à
    mesure), selon le format marqueur + longueur (2 octets LE) + payload. Ignore tout octet
    parasite avant un marqueur, comme le fait tcp_cx.py côté lib officielle."""
    trames = []
    while True:
        idx = tampon.find(bytes([marqueur]))
        if idx < 0:
            tampon.clear()
            break
        if idx > 0:
            del tampon[:idx]
        if len(tampon) < 3:
            break
        taille = int.from_bytes(tampon[1:3], "little", signed=False)
        if taille > 300:
            del tampon[:1]  # marqueur invalide, on avance d'un octet et on réessaie
            continue
        if len(tampon) < 3 + taille:
            break
        payload = bytes(tampon[3:3 + taille])
        del tampon[:3 + taille]
        trames.append(payload)
    return trames


def _ip_locale_annoncable() -> str | None:
    """IP à annoncer en mDNS : celle configurée explicitement si PROXY_LISTEN_HOST n'est pas un
    joker, sinon devinée via une connexion UDP factice (aucun paquet réellement envoyé) — même
    technique que satellite/decouverte_lan.reseau_local_cidr."""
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


class ProxyMeshCore:
    def __init__(self):
        self.upstream_writer: asyncio.StreamWriter | None = None
        self._mdns_zeroconf: "AsyncZeroconf | None" = None
        self._mdns_info: "ServiceInfo | None" = None
        self.clients: set[asyncio.StreamWriter] = set()
        # Un companion embarqué ne traite qu'une commande à la fois — envoyer la commande d'un
        # 2e client avant d'avoir reçu la réponse de la 1re (ce que faisait la version
        # précédente, purement FIFO sans attente) déroute l'appareil réel et casse la
        # connexion. Ce verrou sérialise : une seule commande en vol à la fois, tout le
        # système confondu, quel que soit le client d'origine.
        self.verrou_commande = asyncio.Lock()
        # Certaines commandes (ex: GET_CONTACTS) ne renvoient pas une seule trame de réponse
        # mais une rafale (CONTACT_START, puis N x CONTACT, puis CONTACT_END) — constaté en
        # pratique : livrer seulement la 1re trame et relâcher le verrou en jette des dizaines
        # d'autres, cassant la synchro côté client (ex: Home Assistant). On collecte donc
        # toutes les trames de réponse jusqu'à un silence de `SILENCE_FIN_REPONSE`, plutôt que
        # de supposer une seule trame.
        self.collecte_active = False
        self.frames_reponse: list[bytes] = []
        self.evenement_fin_reponse: asyncio.Event | None = None
        self.minuteur_silence: asyncio.TimerHandle | None = None
        # Client dont la commande est actuellement en vol — voir CODES_MESSAGE_RECU ci-dessous.
        self.client_en_vol: asyncio.StreamWriter | None = None

    async def demarrer(self):
        asyncio.create_task(self._boucle_upstream())
        await self._annoncer_mdns()
        if CLIENTS_AUTORISES is None:
            logger.warning("PROXY_CLIENTS_AUTORISES est vide : toute machine du réseau qui joint %s:%s "
                           "peut piloter la radio.", LISTEN_HOST, LISTEN_PORT)
        else:
            logger.info("Clients admis : cette machine et %s.", ", ".join(str(r) for r in CLIENTS_AUTORISES) or "aucun autre")
        serveur = await asyncio.start_server(self._gerer_client, LISTEN_HOST, LISTEN_PORT)
        libelle_upstream = SERIE_DEVICE if CONNEXION_TYPE == "SERIE" else f"{UPSTREAM_HOST}:{UPSTREAM_PORT}"
        logger.info("Proxy en écoute sur %s:%s (companion réel, %s : %s)", LISTEN_HOST, LISTEN_PORT, CONNEXION_TYPE, libelle_upstream)
        try:
            async with serveur:
                await serveur.serve_forever()
        finally:
            await self._retirer_annonce_mdns()

    async def _annoncer_mdns(self):
        """Annonce ce proxy en mDNS, comme le ferait un vrai nœud MeshCore sur le LAN —
        best-effort : zeroconf absent, réseau sans multicast, ou IP non déterminable ->
        le proxy continue de fonctionner normalement, juste non découvrable automatiquement
        (PROXY_MDNS_ANNONCE=false pour désactiver explicitement)."""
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
            properties={"role": "proxy", "protocole": "meshcore"},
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

    async def _ouvrir_connexion_upstream(self):
        if CONNEXION_TYPE == "SERIE":
            if serial_asyncio_fast is None:
                raise RuntimeError("pyserial-asyncio-fast non installé — requis pour MESHCORE_CONNEXION_TYPE=SERIE.")
            return await serial_asyncio_fast.open_serial_connection(url=SERIE_DEVICE, baudrate=SERIE_BAUDRATE)
        return await asyncio.open_connection(UPSTREAM_HOST, UPSTREAM_PORT)

    async def _boucle_upstream(self):
        libelle = SERIE_DEVICE if CONNEXION_TYPE == "SERIE" else f"{UPSTREAM_HOST}:{UPSTREAM_PORT}"
        while True:
            try:
                logger.info("Connexion au companion réel (%s) : %s...", CONNEXION_TYPE, libelle)
                reader, writer = await self._ouvrir_connexion_upstream()
                self.upstream_writer = writer
                logger.info("Connecté au companion réel.")
                if REGION_IMPOSEE:
                    asyncio.get_event_loop().create_task(self._imposer_region_a_la_connexion())
                tampon = bytearray()
                while True:
                    data = await reader.read(4096)
                    if not data:
                        raise ConnectionError("companion réel déconnecté")
                    tampon.extend(data)
                    for payload in _lire_trames(tampon, 0x3E):
                        await self._router_depuis_upstream(payload)
            except Exception:
                logger.exception("Connexion au companion réel perdue, nouvelle tentative dans %ds.", RECONNECT_DELAY_SECONDS)
                self.upstream_writer = None
                if self.evenement_fin_reponse is not None and not self.evenement_fin_reponse.is_set():
                    self.evenement_fin_reponse.set()
                await asyncio.sleep(RECONNECT_DELAY_SECONDS)

    async def _router_depuis_upstream(self, payload: bytes):
        code = payload[0] if payload else 0
        trame = b"\x3e" + len(payload).to_bytes(2, "little") + payload
        if code < PUSH_THRESHOLD:
            if code in CODES_MESSAGE_RECU:
                for client in list(self.clients):
                    if client is not self.client_en_vol:
                        await self._envoyer(client, trame)
            if self.collecte_active:
                self.frames_reponse.append(trame)
                self._reprogrammer_silence()
            else:
                logger.debug("Réponse (code=%d) reçue sans commande en attente, ignorée.", code)
        else:
            logger.debug("Push (code=0x%02x) diffusé à %d client(s).", code, len(self.clients))
            for client in list(self.clients):
                await self._envoyer(client, trame)

    async def _gerer_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        pair = writer.get_extra_info("peername")
        if not client_autorise((pair or (None,))[0], CLIENTS_AUTORISES):
            logger.warning("Client REFUSÉ : %s (adresse absente de PROXY_CLIENTS_AUTORISES).", pair)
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
                for payload in _lire_trames(tampon, 0x3C):
                    await self._envoyer_commande(writer, payload)
        except Exception:
            logger.exception("Erreur avec le client %s.", pair)
        finally:
            logger.info("Client déconnecté : %s", pair)
            self.clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass

    def _reprogrammer_silence(self):
        """Repousse la fin de collecte tant que de nouvelles trames de réponse arrivent —
        c'est ce qui permet de capturer une rafale complète (ex: liste de contacts) plutôt
        qu'une seule trame."""
        if self.minuteur_silence is not None:
            self.minuteur_silence.cancel()
        loop = asyncio.get_event_loop()

        def _fin():
            if self.evenement_fin_reponse is not None:
                self.evenement_fin_reponse.set()

        self.minuteur_silence = loop.call_later(SILENCE_FIN_REPONSE, _fin)

    async def _envoyer_commande(self, writer: asyncio.StreamWriter, payload: bytes):
        """Sérialise l'envoi : une seule commande en vol vers le companion réel à la fois,
        quel que soit le client d'origine — voir le commentaire sur `verrou_commande`. Collecte
        TOUTES les trames de réponse jusqu'à un silence, pas juste la première (voir
        `_reprogrammer_silence` — une commande comme GET_CONTACTS répond en rafale)."""
        if self.upstream_writer is None:
            logger.warning("Trame cliente reçue mais companion réel non connecté, ignorée.")
            return
        pair = writer.get_extra_info("peername") or (None,)
        if cle_privee_refusee(payload, pair[0]):
            logger.warning("REFUSÉ à %s : %s (clé privée de la radio, appareil non autorisé ; "
                           "voir PROXY_CLE_PRIVEE_AUTORISES).", pair, _decrire_commande(payload))
            await self._envoyer(writer, b"\x3e" + (1).to_bytes(2, "little") + bytes([CODE_DISABLED]))
            return
        envoye = imposer_region(payload)
        if envoye != payload:
            logger.warning("Région imposée (#%s) : %s de %s réécrite.", REGION_IMPOSEE, _decrire_commande(payload), pair)
        logger.info("Commande de %s : %s", pair, _decrire_commande(envoye))
        for reponse in await self._transmettre(envoye, writer):
            await self._envoyer(writer, reponse)

    async def _imposer_region_a_la_connexion(self):
        """Garantit qu'aucun envoi ne part sans région : région par défaut posée si la radio
        n'en a pas, et retrait d'un « sans région » forcé avant ce démarrage."""
        try:
            await asyncio.sleep(1)
            rep = await self._transmettre(bytes([CODE_GET_SCOPE_DEFAUT]), None)
            actuelle = next((r[3:] for r in rep if len(r) > 3 and r[3] == CODE_REP_SCOPE_DEFAUT), b"")
            if len(actuelle) < 1 + 31 + 16:
                logger.warning("La radio n'a pas de région par défaut : #%s posée.", REGION_IMPOSEE)
                await self._transmettre(trame_scope_defaut(REGION_IMPOSEE), None)
            else:
                logger.info("Région par défaut de la radio : #%s.", actuelle[1:32].split(b"\0", 1)[0].decode("utf-8", "ignore"))
            # Retire un « sans région » forcé avant ce démarrage ; un client qui veut une région
            # précise la reposera en se reconnectant.
            await self._transmettre(bytes([CODE_SET_SCOPE, 0]), None)
        except Exception:
            logger.exception("Impossible d'imposer la région #%s à la connexion.", REGION_IMPOSEE)

    async def _transmettre(self, payload: bytes, writer) -> list:
        """Envoie une commande à la radio et rend toutes ses trames de réponse (writer=None :
        commande du proxy lui-même, réponse livrée à personne)."""
        async with self.verrou_commande:
            if self.upstream_writer is None:
                logger.warning("Companion réel déconnecté juste avant l'envoi, commande abandonnée.")
                return []
            trame = b"\x3c" + len(payload).to_bytes(2, "little") + payload
            self.frames_reponse = []
            self.evenement_fin_reponse = asyncio.Event()
            self.collecte_active = True
            self.client_en_vol = writer
            self._reprogrammer_silence()
            self.upstream_writer.write(trame)
            await self.upstream_writer.drain()
            try:
                await asyncio.wait_for(self.evenement_fin_reponse.wait(), timeout=TIMEOUT_MAX_REPONSE)
            except asyncio.TimeoutError:
                logger.warning("Pas de réponse du companion réel dans le délai — %d trame(s) tout de même livrée(s).", len(self.frames_reponse))
            finally:
                self.collecte_active = False
                self.client_en_vol = None
                if self.minuteur_silence is not None:
                    self.minuteur_silence.cancel()
                    self.minuteur_silence = None
                self.evenement_fin_reponse = None
            logger.debug("Réponse complète : %d trame(s).", len(self.frames_reponse))
            return list(self.frames_reponse)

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

    def _couper_client(self, writer: asyncio.StreamWriter):
        """Retire un client et coupe sa connexion sans attendre que son tampon se vide."""
        self.clients.discard(writer)
        try:
            writer.transport.abort()
        except Exception:
            logger.debug("Coupure d'un client.", exc_info=True)


async def main():
    proxy = ProxyMeshCore()
    await proxy.demarrer()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(main())
