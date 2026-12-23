"""Service-pont Meshtastic <-> assista-crise (voir doc de conception « Maillage Terrain » et
meshcore-bridge/ pour le pont équivalent MeshCore).

Contrairement à meshcore-bridge, il n'y a ici NI matériel radio NI connexion série/BLE : ce
service se connecte en tant que CLIENT MQTT à un ou plusieurs brokers tiers (ex: Gaulix,
mqtt.gaulix.fr — réseau communautaire Meshtastic français) et se comporte comme autant de nœuds
Meshtastic purement logiciels — UNE connexion MQTT par CompagnonMeshtastic actif, toutes en
parallèle (demande explicite du 14/09 : plusieurs brokers utilisables en même temps, pas un
seul à la fois). La lib officielle `meshtastic` (PyPI) ne sert ici QUE pour ses définitions
protobuf (meshtastic.protobuf.*) — elle ne pilote aucun appareil, et surtout ne chiffre/
déchiffre jamais elle-même (c'est le firmware qui fait ça normalement) : voir crypto.py, qui
réimplémente cette partie à partir du firmware officiel open-source.

Chiffrement testé en aller-retour localement mais jamais confirmé reçu par un vrai appareil
(voir README.md) — chaque companion a son propre drapeau `chiffrement_supporte` (par défaut
Faux, fail-closed) qui force le pont à envoyer en clair tant que ce n'est pas explicitement
validé pour SON broker.

Autonome : boucle_reconciliation_compagnons repolle périodiquement la liste des companions
actifs (COMPAGNONS_REFRESH_INTERVAL_SECONDS, 30s par défaut) et ouvre/ferme les connexions MQTT
en conséquence — ajouter/modifier/désactiver un broker depuis l'admin est pris en compte tout
seul, sans redémarrage du service (demande explicite du 14/09).
"""

import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import socket
import threading
import time
import weakref

import httpx
import paho.mqtt.client as mqtt
from google.protobuf.message import DecodeError
from meshtastic.protobuf import mesh_pb2, mqtt_pb2, portnums_pb2, telemetry_pb2

import admin_meshtastic
import crypto
import stockage_local

logger = logging.getLogger("meshtastic-bridge")

DJANGO_API_URL = os.environ["DJANGO_API_URL"]
DJANGO_EMAIL = os.environ["DJANGO_BRIDGE_EMAIL"]
DJANGO_PASSWORD = os.environ["DJANGO_BRIDGE_PASSWORD"]

# Bascule vers l'assista-crise LOCAL si le central devient injoignable — même mécanisme que
# meshcore-bridge/bridge.py:DjangoClient (voir son docstring pour le détail et la limite
# connue sur la réconciliation UUID). Tous optionnels : absents = comportement historique.
LOCAL_API_URL = os.environ.get("LOCAL_API_URL")
# Port publié du backend local du satellite : 8010 (8000 est très souvent déjà pris sur un
# PC), décalé par installer.sh si lui aussi est occupé
PORT_BACKEND_LOCAL = int(os.environ.get("BACKEND_PORT") or 8010)
LOCAL_BRIDGE_EMAIL = os.environ.get("LOCAL_BRIDGE_EMAIL")
LOCAL_BRIDGE_PASSWORD = os.environ.get("LOCAL_BRIDGE_PASSWORD")
FICHIER_ETAT_CONNECTIVITE = os.environ.get("FICHIER_ETAT_CONNECTIVITE", "/var/run/satellite/etat_connectivite.json")

POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "15"))
CANAUX_REFRESH_INTERVAL_SECONDS = int(os.environ.get("CANAUX_REFRESH_INTERVAL_SECONDS", "60"))
# Détection d'un broker ajouté/modifié/retiré depuis l'admin — voir boucle_reconciliation_compagnons.
COMPAGNONS_REFRESH_INTERVAL_SECONDS = int(os.environ.get("COMPAGNONS_REFRESH_INTERVAL_SECONDS", "30"))
# Fenêtre du bilan de réception. Dix minutes : assez long pour qu'un réseau calme ne crie pas
# à chaque minute, assez court pour qu'on voie l'effet d'un changement de configuration sans
# attendre.
STATISTIQUES_RECEPTION_INTERVALLE_S = int(os.environ.get("STATISTIQUES_RECEPTION_INTERVALLE_S", "600"))
CONTACTS_FLUSH_INTERVAL_SECONDS = int(os.environ.get("CONTACTS_FLUSH_INTERVAL_SECONDS", "30"))
# Liaisons radio observees : meme logique de lot que les contacts. 60 s plutot que 30 : une
# liaison est une agregation, elle ne perime pas vite.
LIAISONS_FLUSH_INTERVAL_SECONDS = int(os.environ.get("LIAISONS_FLUSH_INTERVAL_SECONDS", "60"))
RECONNECT_DELAY_SECONDS = int(os.environ.get("RECONNECT_DELAY_SECONDS", "10"))
# Battement (22/12/2026) : tant que sa liaison tient (broker MQTT ou appareil), chaque companion
# redit « CONNECTE » au serveur à cet intervalle ; une radio injoignable est redite en ERREUR au
# même rythme. `derniere_connexion` est ainsi l'heure du dernier signe de vie.
BATTEMENT_INTERVALLE_S = int(os.environ.get("BATTEMENT_INTERVALLE_S", "300"))
# Liaison directe (TCP, série, Bluetooth) : la bibliothèque rouvre seule une liaison coupée, sans
# le dire. Si l'appareil n'a pas rendu sa configuration au bout de ce délai, la liaison est
# tenue pour perdue et le companion relancé.
LIAISON_SANS_CONFIG_MAX_S = int(os.environ.get("LIAISON_SANS_CONFIG_MAX_S", "45"))
LIAISON_VERIFICATION_S = 5
# Taille d'un texte que la radio accepte en un paquet. Le firmware refuse au-delà de 233 octets
# (Constants.DATA_PAYLOAD_LEN) ; le serveur découpe les messages de canal à 200, même valeur ici
# pour les messages directs, qu'il sert entiers.
TEXTE_MAX_OCTETS = int(os.environ.get("TEXTE_MAX_OCTETS", "200"))

# Tâches d'administration à distance (admin_meshtastic.py) : relevées plus souvent que les
# messages, parce qu'un exploitant qui clique attend une réponse, et moins souvent que la radio
# ne le supporterait -- une opération d'administration n'est jamais massive.
TACHES_ADMIN_POLL_INTERVAL_SECONDS = int(os.environ.get("TACHES_ADMIN_POLL_INTERVAL_SECONDS", "20"))

# Annonce périodique de notre propre position (Position_APP) — voir boucle_annonce_position.
# Hypothèse à vérifier : Gaulix semble router les BROADCASTS (diffusion à tout un canal) vers
# une "bulle" locale déterminée par la position/département connus de l'ÉMETTEUR (voir leur
# doc "Logique de routage MQTT"), contrairement aux messages adressés à un node_num précis qui
# sont bien arrivés sans qu'on ait jamais annoncé de position — un companion logiciel sans GPS
# n'a jusqu'ici jamais donné à Gaulix de quoi nous placer géographiquement.
POSITION_ANNONCE_INTERVAL_SECONDS = int(os.environ.get("POSITION_ANNONCE_INTERVAL_SECONDS", "900"))
POSITION_ANNONCE_LATITUDE = float(os.environ.get("POSITION_ANNONCE_LATITUDE", "0")) or None
POSITION_ANNONCE_LONGITUDE = float(os.environ.get("POSITION_ANNONCE_LONGITUDE", "0")) or None
POSITION_ANNONCE_CANAL = os.environ.get("POSITION_ANNONCE_CANAL", "Fr_Tech")

# Annonce de notre propre identité (NodeInfo : long_name/short_name/clé publique) sur TOUS les
# canaux connus — sans ça, aucun appareil réel ne nous a jamais "rencontrés" et peut ignorer nos
# paquets comme venant d'un nœud jamais annoncé (voir doc de conception, remarque explicite :
# un vrai client Meshtastic diffuse systématiquement son NodeInfo, jamais juste des messages).
#
# Trente minutes, et non plus cinq (17/11/2026). Essai sur un vrai nœud par Gaulix : les messages
# du pont arrivaient tous, ses annonces d'identité une fois sur trois ou quatre — une toutes les
# cinq minutes sur chacun des dix-sept canaux, c'est dix-sept annonces d'un coup, là où un
# appareil en émet une toutes les trois heures. L'hypothèse (non prouvée) est que le broker en
# limite la fréquence par nœud. Les correspondants reçoivent de toute façon une présentation
# adressée (EchangeCles), et le pont répond à qui lui demande son identité.
NODEINFO_ANNONCE_INTERVAL_SECONDS = int(os.environ.get("NODEINFO_ANNONCE_INTERVAL_SECONDS", "1800"))

# ── Échange des clés publiques (17/11/2026) ────────────────────────────────────────────────
# Annoncer sa clé ne suffit pas à l'ÉCHANGER. Un appareil qui entend un nœud inconnu lui envoie
# son identité en demandant la sienne (MeshService.cpp : « Heard new node, send NodeInfo and ask
# for response ») ; le pont ne répondait à aucune de ces demandes et n'en émettait aucune. Il ne
# connaissait donc la clé d'un nœud qu'en surprenant son annonce périodique (trois heures par
# défaut), et perdait tout à chaque redémarrage.
#
# Les valeurs sont celles du firmware quand il en a une : il ne répond pas deux fois au même
# demandeur en moins de douze heures (NodeInfoModule.cpp), redemander plus tôt ne sert à rien.
CLES_ANNUAIRE_INTERVALLE_S = int(os.environ.get("CLES_ANNUAIRE_INTERVALLE_S", "600"))
CLES_DEMANDE_CADENCE_S = int(os.environ.get("CLES_DEMANDE_CADENCE_S", "30"))
# Relais radio de la position (30/11/2026) : liste demandée au serveur chaque minute.
RELAIS_POSITIONS_INTERVALLE_S = int(os.environ.get("RELAIS_POSITIONS_INTERVALLE_S", "60"))
CLES_DEMANDE_PAR_NOEUD_S = int(os.environ.get("CLES_DEMANDE_PAR_NOEUD_S", str(12 * 3600)))
CLES_REPONSE_PAR_NOEUD_S = int(os.environ.get("CLES_REPONSE_PAR_NOEUD_S", "600"))
# Data.bitfield, tel que le firmware le pose sur tout paquet qu'il émet (Router.h).
BITFIELD_OK_TO_MQTT = 1
BITFIELD_WANT_RESPONSE = 2

# Désactivé par défaut (13/09) : voir le commentaire détaillé dans boucle_envoi_dm. Un DM
# chiffré par clé publique envoyé par nous n'a jamais été confirmé reçu en conditions réelles,
# contrairement à un DM chiffré par PSK de canal, testé et confirmé à deux reprises vers deux
# destinataires différents. Repasser à "1" pour ré-expérimenter une fois la cause identifiée.
ENVOI_PKI_ACTIF = os.environ.get("ENVOI_PKI_ACTIF", "0") == "1"

BROADCAST_NUM = 0xFFFFFFFF

# Miroir de HardwareModel (meshtastic.protobuf.mesh_pb2) -> texte lisible, best-effort.
def _nom_hardware(valeur: int) -> str | None:
    try:
        return mesh_pb2.HardwareModel.Name(valeur)
    except ValueError:
        return None


def _nom_portnum(valeur: int) -> str:
    """Nom du type de paquet ; un numéro que la bibliothèque ne connaît pas (firmware plus
    récent, module privé) garde son numéro au lieu de faire échouer le traitement du paquet."""
    try:
        return portnums_pb2.PortNum.Name(valeur)
    except ValueError:
        return f"PORT_{valeur}"


# Ce que le serveur range pour un nœud (ContactMeshtastic) : au-delà, le lot de contacts entier
# pourrait être refusé.
NOM_LONG_MAX = 40
NOM_COURT_MAX = 4
MODELE_MAX = 40


async def _tester_localhost_backend(port=None, timeout=2.0):
    port = port or PORT_BACKEND_LOCAL
    """Voir meshcore-bridge/bridge.py, même fonction : cas le plus courant, ce pont et le
    backend local sur le MÊME Pi (profil Full)."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout=timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


async def _decouvrir_backend_local_mdns(duree_s=5.0):
    """Voir meshcore-bridge/bridge.py, même fonction : satellite à 2 Pi, backend local
    annoncé par satellite/annoncer_backend_local.py (_ac-local._tcp.local.)."""
    try:
        from zeroconf import Zeroconf, ServiceBrowser
    except ImportError:
        return None

    trouve = {}

    class _Listener:
        def add_service(self, zc, type_, name):
            info = zc.get_service_info(type_, name)
            if info and info.addresses:
                trouve["ip"] = socket.inet_ntoa(info.addresses[0])
                trouve["port"] = info.port

        def remove_service(self, zc, type_, name):
            pass

        def update_service(self, zc, type_, name):
            pass

    zc = Zeroconf()
    try:
        ServiceBrowser(zc, "_ac-local._tcp.local.", _Listener())
        await asyncio.sleep(duree_s)
    finally:
        zc.close()

    if trouve:
        return f"http://{trouve['ip']}:{trouve['port']}/api"
    return None


async def resoudre_url_locale():
    """Voir meshcore-bridge/bridge.py, même fonction et même ordre de résolution (manuel ->
    localhost -> mDNS -> aucun repli), résolu une seule fois au démarrage."""
    if LOCAL_API_URL:
        logger.info("URL locale configurée manuellement : %s", LOCAL_API_URL)
        return LOCAL_API_URL
    if await _tester_localhost_backend():
        logger.info("Backend local détecté sur localhost:%s (même machine).", PORT_BACKEND_LOCAL)
        return f"http://localhost:{PORT_BACKEND_LOCAL}/api"
    url_mdns = await _decouvrir_backend_local_mdns()
    if url_mdns:
        logger.info("Backend local découvert en mDNS : %s", url_mdns)
        return url_mdns
    logger.info("Aucun assista-crise local détecté au démarrage — central uniquement.")
    return None


def jeton_appareil(email, password):
    """Identifiant d'appareil présenté à l'ouverture de session — voir meshcore-bridge/bridge.py,
    même fonction : le même à chaque fois pour un compte donné, pour que le serveur tienne au
    pont son propre compteur d'essais au lieu de celui des appareils inconnus."""
    return hashlib.sha256(f"pont-radio|{email}|{password}".encode("utf-8")).hexdigest()


class _CibleAuth:
    """Une cible (central OU local) avec son propre token — voir meshcore-bridge/bridge.py,
    même classe."""

    def __init__(self, base_url, email, password):
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.password = password
        self.access_token = None
        self.appareil = jeton_appareil(email, password)


class CentralInjoignable(Exception):
    """Le central est signalé hors ligne : une MESURE ne part pas vers la base locale du
    satellite, que la synchronisation ne remonte pas -- elle attend dans le tampon du pont."""


class DjangoClient:
    """Même patron que meshcore-bridge/bridge.py:DjangoClient (JWT, ré-authentification
    automatique sur 401, bascule vers une cible LOCALE si le central est signalé hors-ligne —
    voir son docstring pour le détail complet et la limite connue sur la réconciliation UUID)."""

    def __init__(self, central_url, central_email, central_password,
                 local_url=None, local_email=None, local_password=None,
                 fichier_etat_connectivite=None, fichier_entrants=None):
        self._central = _CibleAuth(central_url, central_email, central_password)
        self._local = _CibleAuth(local_url, local_email, local_password) if local_url else None
        self._fichier_etat_connectivite = fichier_etat_connectivite or FICHIER_ETAT_CONNECTIVITE
        self._cible_precedente = None
        self._client = httpx.AsyncClient(timeout=15)
        # Messages entendus sur la radio : gardés sur le disque jusqu'à ce que le serveur les
        # accepte (voir stockage_local.py). `fichier_entrants` absent : file en mémoire seulement.
        self.entrants = stockage_local.Remise(
            stockage_local.FileEntrants(fichier_entrants), self._poster_entrant,
            est_central=lambda: self._cible_actuelle() is self._central)

    async def _poster_entrant(self, chemin, corps):
        await self._request("POST", chemin, json=corps)

    def _cible_actuelle(self):
        cible = self._central
        if self._local is not None:
            try:
                with open(self._fichier_etat_connectivite, encoding="utf-8") as f:
                    etat = json.load(f)
                if etat.get("en_ligne") is False:
                    cible = self._local
            except (OSError, ValueError):
                pass
        if cible is not self._cible_precedente:
            logger.info("Cible API : %s (%s).", cible.base_url, "local" if cible is self._local else "central")
            self._cible_precedente = cible
        return cible

    async def _authenticate(self, cible):
        response = await self._client.post(
            f"{cible.base_url}/token/",
            json={"email": cible.email, "password": cible.password, "appareil": cible.appareil},
        )
        response.raise_for_status()
        cible.access_token = response.json()["access"]
        logger.info("Authentifié auprès de %s.", cible.base_url)

    async def _request_central(self, method, path, **kwargs):
        """Pour les mesures (télémétrie, compteurs, trames observées, 19/11/2026) : le central
        ou rien. Écrites sur un satellite coupé, elles y resteraient : la synchronisation ne
        remonte que les données saisies. L'appelant les garde et réessaie au retour du réseau."""
        if self._cible_actuelle() is not self._central:
            raise CentralInjoignable()
        return await self._request(method, path, **kwargs)

    async def _request(self, method, path, **kwargs):
        cible = self._cible_actuelle()
        if cible.access_token is None:
            await self._authenticate(cible)
        headers = {"Authorization": f"Bearer {cible.access_token}"}
        response = await self._client.request(method, f"{cible.base_url}{path}", headers=headers, **kwargs)
        if response.status_code == 401:
            await self._authenticate(cible)
            headers = {"Authorization": f"Bearer {cible.access_token}"}
            response = await self._client.request(method, f"{cible.base_url}{path}", headers=headers, **kwargs)
        response.raise_for_status()
        return response

    async def rapporter_etat(self, compagnon_id, etat, erreur=None):
        payload = {"etat": etat}
        if erreur:
            payload["erreur"] = erreur
        await self._request("POST", f"/compagnons-meshtastic/{compagnon_id}/rapporter-etat/", json=payload)

    async def compagnons_actifs(self):
        """Config complète (mqtt_password, x25519_private_key_hex inclus) de tous les
        companions actifs — remplace l'ancien COMPAGNON_ID unique : une connexion MQTT est
        ouverte pour CHACUN, en parallèle (voir demarrer_pour_compagnon)."""
        response = await self._request("GET", "/compagnons-meshtastic/actifs-avec-identifiants/")
        return response.json()

    async def synchroniser_contacts(self, compagnon_id, contacts):
        if not contacts:
            return
        await self._request("POST", f"/compagnons-meshtastic/{compagnon_id}/synchroniser-contacts/", json={"contacts": contacts})

    async def positions_a_demander(self, compagnon_id):
        """Nœuds personnels d'intervenants sans contact data depuis 5 min (30/11/2026,
        CompagnonMeshtasticViewSet.positions_a_demander, backend core/relais_radio.py)."""
        response = await self._request("GET", f"/compagnons-meshtastic/{compagnon_id}/positions-a-demander/")
        return response.json().get("noeuds", [])

    async def annuaire_cles(self, compagnon_id):
        """Clés déjà connues et nœuds à qui la demander (CompagnonMeshtasticViewSet.annuaire_cles)."""
        response = await self._request("GET", f"/compagnons-meshtastic/{compagnon_id}/annuaire-cles/")
        return response.json()

    async def rapporter_telemetrie(self, compagnon_id, mesures, compteurs):
        """Mesures de télémétrie et compteurs de paquets par type (19/11/2026)."""
        if not mesures and not compteurs:
            return
        await self._request_central("POST", f"/compagnons-meshtastic/{compagnon_id}/rapporter-telemetrie/",
                            json={"mesures": mesures, "compteurs": compteurs})

    async def rapporter_liaisons(self, compagnon_id, liaisons):
        if not liaisons:
            return
        await self._request("POST", f"/compagnons-meshtastic/{compagnon_id}/rapporter-liaisons/", json={"liaisons": liaisons})

    async def taches_admin_a_prendre(self, compagnon_id):
        """Réclame et verrouille les tâches d'administration de CETTE passerelle (voir
        TacheAdminMeshtasticViewSet.prendre : le compteur de tentatives s'incrémente ici, pas au
        rapport, pour qu'un pont qui meurt en pleine opération ne la reprenne pas sans fin)."""
        response = await self._request("POST", "/taches-admin-meshtastic/prendre/", json={"compagnon": compagnon_id})
        return response.json()

    async def rapporter_tache_admin(self, tache_id, succes, reponse=None, configuration=None, erreur=None):
        charge = {"succes": bool(succes)}
        if reponse is not None:
            charge["reponse"] = reponse
        if configuration:
            charge["configuration"] = configuration
        if erreur:
            charge["erreur"] = str(erreur)[:2000]
        await self._request("POST", f"/taches-admin-meshtastic/{tache_id}/rapporter/", json=charge)

    async def rapporter_cle_publique_appareil(self, compagnon_id, cle_publique_hex):
        """Clé publique de l'appareil physique, à autoriser dans security.admin_key des nœuds à
        administrer. Sans elle la page d'administration ne peut rien afficher d'utile."""
        await self._request(
            "POST", f"/compagnons-meshtastic/{compagnon_id}/rapporter-cle-publique/",
            json={"cle_publique_hex": cle_publique_hex},
        )

    async def canaux_avec_cle(self, compagnon_id):
        """Filtré par companion : les noms de canal (ex: "Fr_Balise" chez Gaulix, "LongFast"
        ailleurs) sont propres à chaque broker, pas un référentiel global (voir
        CanalMeshtasticViewSet.avec_cle côté Django)."""
        response = await self._request("GET", "/canaux-meshtastic/avec-cle/", params={"compagnon": compagnon_id})
        return response.json()

    async def dm_a_envoyer(self, compagnon_id):
        response = await self._request("GET", "/messages-meshtastic/a-envoyer/", params={"compagnon": compagnon_id})
        return response.json()

    async def marquer_dm(self, message_id, statut, erreur=None):
        payload = {"statut": statut}
        if erreur:
            payload["erreur"] = erreur
        await self._request("PATCH", f"/messages-meshtastic/{message_id}/", json=payload)

    def logger_dm_entrant(self, compagnon_id, canal_id, contact_node_num, contenu, cle=None, reception=None):
        """Garde le message reçu (tout de suite, depuis le fil de la radio) et rend la coroutine
        de sa remise au serveur, à planifier dans la boucle asyncio. Un serveur qui ne répond pas
        ne fait pas lever : le message reste dans la file, rejouée jusqu'à l'acceptation
        (stockage_local.Remise).

        `cle` : identité radio du paquet (émetteur et identifiant), la même pour toutes ses
        copies. `reception` : comment il est arrivé — « CLAIR » (lisible par tous, émetteur non
        prouvé), « PSK » (clé du canal), « PKI » (clé publique de l'émetteur) ou « APPAREIL »
        (déchiffré par la radio elle-même)."""
        corps = {
            "compagnon": compagnon_id, "canal": canal_id, "direction": "ENTRANT",
            "contact_node_num": contact_node_num, "contenu": contenu,
        }
        if reception:
            corps["reception"] = reception
        return self.entrants.confier("/messages-meshtastic/", corps, cle=f"dm:{compagnon_id}:{cle}" if cle else None)

    async def canal_a_envoyer(self, canal_id, compagnon_id=None):
        """`compagnon_id` (demande utilisateur du 10/10) : ne renvoie que les messages NON
        ciblés (visibles de tous) + ceux ciblés précisément sur CE companion -- indispensable
        quand plusieurs companions actifs servent le même canal "partagé" en parallèle (ex: un
        companion TCP local ET le pont MQTT Gaulix), sinon les deux se disputeraient les mêmes
        lignes EN_ATTENTE (voir MessageCanalMeshtastic.compagnon côté Django)."""
        params = {"canal": canal_id}
        if compagnon_id:
            params["compagnon"] = compagnon_id
        response = await self._request("GET", "/messages-canal-meshtastic/a-envoyer/", params=params)
        return response.json()

    # 30 identifiants par appel (30/11/2026) : avec les canaux d'équipe créés d'office, un
    # companion en portait ~150 ; l'adresse dépassait la limite du serveur (414, 4 094 octets
    # pour la ligne de requête de gunicorn) et AUCUN message de canal ne partait plus.
    CANAUX_PAR_APPEL = 30

    async def canaux_a_envoyer(self, canal_ids, compagnon_id):
        """Les messages de tous ces canaux, par lots (19/11/2026) ; chacun porte son `canal`."""
        canal_ids = [str(c) for c in canal_ids]
        messages = []
        for i in range(0, len(canal_ids), self.CANAUX_PAR_APPEL):
            response = await self._request("GET", "/messages-canal-meshtastic/a-envoyer/", params={
                "canaux": ",".join(canal_ids[i:i + self.CANAUX_PAR_APPEL]), "compagnon": compagnon_id})
            messages.extend(response.json())
        return messages

    async def marquer_message_canal(self, message_id, statut, erreur=None):
        payload = {"statut": statut}
        if erreur:
            payload["erreur"] = erreur
        await self._request("PATCH", f"/messages-canal-meshtastic/{message_id}/", json=payload)

    def logger_canal_entrant(self, canal_id, contact_node_num, contenu, cle=None, reception=None):
        """Comme `logger_dm_entrant`. La copie d'un message qui attend déjà sa remise (même
        canal, même paquet) n'est pas gardée une seconde fois."""
        corps = {
            "canal": canal_id, "direction": "ENTRANT",
            "contact_node_num": contact_node_num, "contenu": contenu,
        }
        if reception:
            corps["reception"] = reception
        return self.entrants.confier("/messages-canal-meshtastic/", corps,
                                     cle=f"canal:{canal_id}:{cle}" if cle else None)


class RegistreCanaux:
    """Cache local des canaux actifs (nom -> {id, psk_hex en octets, clé résolue}) — rafraîchi
    périodiquement depuis Django (voir boucle_rafraichissement_canaux). Le nom du canal EST la
    clé de recherche : c'est lui qui identifie le canal dans le topic MQTT
    (`<topic_racine>/2/e/<nom>/<node_id>`), pas un index local comme pour MeshCore."""

    def __init__(self):
        self._par_nom = {}

    def mettre_a_jour(self, canaux_json):
        nouveau = {}
        for c in canaux_json:
            psk_hex = c.get("psk_hex") or ""
            try:
                psk = bytes.fromhex(psk_hex) if psk_hex else b""
            except ValueError:
                logger.warning("PSK invalide (hex) pour le canal %s, ignoré.", c["nom"])
                continue
            nouveau[c["nom"]] = {"id": c["id"], "psk": psk, "principal": bool(c.get("principal"))}
        self._par_nom = nouveau

    def get(self, nom):
        return self._par_nom.get(nom)

    def tous(self):
        return dict(self._par_nom)

    def nom_par_id(self, canal_id):
        for nom, infos in self._par_nom.items():
            if infos["id"] == canal_id:
                return nom
        return None

    def nom_principal(self):
        """Canal utilisé par défaut pour le nommage du topic MQTT d'un DM chiffré par clé
        publique (PKI) — dans ce mode le canal ne sert à rien pour le chiffrement ni la
        conversation, juste une contrainte technique du protocole (voir docstring du modèle
        Django CanalMeshtastic.principal). Retombe sur le premier canal connu si aucun n'est
        marqué principal, plutôt que de bloquer un DM PKI pour un simple oubli de configuration."""
        for nom, infos in self._par_nom.items():
            if infos["principal"]:
                return nom
        return next(iter(self._par_nom), None)


async def boucle_rafraichissement_canaux(django, registre, compagnon_id):
    while True:
        try:
            registre.mettre_a_jour(await django.canaux_avec_cle(compagnon_id))
        except Exception:
            logger.exception("Échec du rafraîchissement des canaux.")
        await asyncio.sleep(CANAUX_REFRESH_INTERVAL_SECONDS)


class TamponLiaisons:
    """Accumule les liaisons radio observées, flush périodique par lot — même raison que
    TamponContacts : un POST par paquet noierait l'API sur un relais actif.

    Une liaison est ORIENTÉE : « ce récepteur a entendu cet émetteur ». On garde le meilleur SNR
    vu dans la fenêtre, le reste est agrégé côté Django."""

    def __init__(self):
        self._par_sens = {}

    def observer(self, emetteur, recepteur, source, snr=None, rssi=None):
        if emetteur == recepteur:
            return
        cle = (emetteur, recepteur, source)
        entree = self._par_sens.get(cle)
        if entree is None:
            self._par_sens[cle] = {
                "emetteur": emetteur, "recepteur": recepteur, "source": source,
                "snr": snr, "rssi": rssi,
            }
            return
        if snr is not None and (entree["snr"] is None or snr > entree["snr"]):
            entree["snr"], entree["rssi"] = snr, rssi

    def extraire(self):
        liaisons = list(self._par_sens.values())
        self._par_sens.clear()
        return liaisons


async def boucle_flush_liaisons(django, compagnon_id, tampon, nom_compagnon="?"):
    """Le NOM du companion est journalisé, pas seulement son identifiant : avec plusieurs
    brokers (métropole et La Réunion), « qui produit quoi » n'était pas lisible dans les
    journaux, et il fallait recouper des UUID à la main pour répondre à « est-ce que je vois
    passer des nœuds sur ce broker-là ? ». Demandé le 10/11/2026."""
    while True:
        await asyncio.sleep(LIAISONS_FLUSH_INTERVAL_SECONDS)
        liaisons = tampon.extraire()
        if not liaisons:
            continue
        try:
            await django.rapporter_liaisons(compagnon_id, liaisons)
            logger.info("[%s] Liaisons radio rapportées : %d.", nom_compagnon, len(liaisons))
        except Exception:
            logger.exception("Échec du rapport de liaisons radio (%s).", nom_compagnon)


def _node_num_depuis_gateway_id(gateway_id):
    """`gateway_id` d'un ServiceEnvelope est de la forme « !aabbccdd » (hexadécimal). Renvoie None
    sur toute autre forme plutôt que de deviner : une passerelle mal identifiée fabriquerait des
    liaisons fausses."""
    texte = (gateway_id or "").strip()
    if not texte.startswith("!") or len(texte) != 9:
        return None
    try:
        return int(texte[1:], 16)
    except ValueError:
        return None


def _observer_liaison_rf(tampon, enveloppe, paquet, node_num):
    """Enregistre « la passerelle a entendu cet émetteur » — mais SEULEMENT si elle l'a entendu
    DIRECTEMENT.

    C'est la précaution décisive : `rx_snr` est mesuré par la passerelle sur le DERNIER saut. Si
    le paquet a été relayé, ce SNR ne dit rien de la liaison entre l'émetteur d'origine et la
    passerelle, et l'enregistrer fabriquerait une liaison directe qui n'existe pas. Meshtastic
    donne `hop_start` (posé par l'émetteur) et `hop_limit` (décrémenté à chaque saut) : réception
    directe quand les deux sont égaux. Sans `hop_start` (firmwares anciens), on ne peut pas
    conclure — on s'abstient.

    Enregistré même quand on ne sait pas déchiffrer le paquet : l'enveloppe suffit à savoir qui a
    émis et qui a entendu. C'est précieux, ça cartographie aussi les canaux dont on n'a pas la clé.

    **Ne jamais appeler `HasField` sur `hop_start`.** C'est un scalaire proto3 sans présence
    (vérifié sur la lib déployée : `MeshPacket.DESCRIPTOR.fields_by_name['hop_start']
    .has_presence is False`), donc `HasField` lève `ValueError` -- et comme cette fonction est
    appelée en TÊTE de `on_message`, l'exception faisait abandonner le paquet ENTIER : ni
    message, ni position, ni contact, ni liaison. Observé en production le 10/11/2026, 1 201
    fois. Seuls les paquets dont la passerelle est l'émetteur lui-même y échappaient, parce
    qu'ils sortent à la garde précédente -- ce qui explique que le pont paraissait fonctionner.
    Le défaut absent valait déjà 0 : la valeur par défaut d'un scalaire proto3 dit exactement
    « firmware qui ne renseigne pas ce champ », qui est le cas qu'on voulait détecter."""
    passerelle = _node_num_depuis_gateway_id(enveloppe.gateway_id)
    if passerelle is None or passerelle == node_num:
        return
    if not paquet.hop_start:
        return      # firmware ancien : on ne peut pas savoir si la réception est directe
    if paquet.hop_start != paquet.hop_limit:
        return      # paquet relayé : le SNR est celui du dernier saut, pas de l'émetteur
    snr = paquet.rx_snr if paquet.rx_snr else None
    rssi = paquet.rx_rssi if paquet.rx_rssi else None
    tampon.observer(node_num, passerelle, "RF", snr=snr, rssi=rssi)


def mesure_telemetrie(node_num, telemetrie):
    """Une ligne de mesure à partir d'un `Telemetry` (DeviceMetrics et/ou LocalStats), ou None.

    DeviceMetrics : ce que tout nœud publie de lui-même (batterie, tension, occupation du canal,
    temps d'antenne). LocalStats : ce qu'une passerelle compte de son côté (paquets émis et reçus,
    nœuds en ligne, bruit de fond). Un nœud alimenté sur secteur rapporte 101 % de batterie."""
    mesure = {"node_num": node_num,
              "horodatage": telemetrie.time or int(time.time())}
    if telemetrie.HasField("device_metrics"):
        d = telemetrie.device_metrics
        mesure.update({
            "batterie": d.battery_level if d.HasField("battery_level") else None,
            "tension": round(d.voltage, 3) if d.HasField("voltage") else None,
            "occupation_canal": round(d.channel_utilization, 2) if d.HasField("channel_utilization") else None,
            "temps_antenne_tx": round(d.air_util_tx, 2) if d.HasField("air_util_tx") else None,
            "uptime_s": d.uptime_seconds if d.HasField("uptime_seconds") else None,
        })
    elif telemetrie.HasField("local_stats"):
        s = telemetrie.local_stats
        mesure.update({
            "occupation_canal": round(s.channel_utilization, 2), "temps_antenne_tx": round(s.air_util_tx, 2),
            "uptime_s": s.uptime_seconds, "paquets_tx": s.num_packets_tx, "paquets_rx": s.num_packets_rx,
            "noeuds_en_ligne": s.num_online_nodes, "bruit_dbm": s.noise_floor or None,
        })
    else:
        return None
    return mesure


class TamponTelemetrie:
    """Mesures de télémétrie et compteurs de paquets par type et par heure, vidés chaque minute.
    C'est ce qui nourrit le tableau radio : occupation du canal, temps d'antenne, batterie,
    paquets émis/reçus, répartition des paquets par type."""

    def __init__(self):
        self.mesures = []
        self.compteurs = {}

    def mesurer(self, mesure):
        if mesure is not None and len(self.mesures) < 5000:
            self.mesures.append(mesure)

    def compter(self, type_paquet):
        heure = int(time.time()) // 3600 * 3600
        cle = (heure, type_paquet)
        self.compteurs[cle] = self.compteurs.get(cle, 0) + 1

    def extraire(self):
        mesures, self.mesures = self.mesures, []
        compteurs = [{"heure": h, "type": t, "nombre": n} for (h, t), n in self.compteurs.items()]
        self.compteurs = {}
        return mesures, compteurs

    def remettre(self, mesures, compteurs):
        """Un rapport qui n'est pas parti revient en tête du tampon, dans la limite du plafond :
        en cas de longue coupure, ce sont les plus anciennes mesures qui tombent."""
        self.mesures = (mesures + self.mesures)[-5000:]
        for c in compteurs:
            cle = (c["heure"], c["type"])
            self.compteurs[cle] = self.compteurs.get(cle, 0) + c["nombre"]


async def boucle_flush_telemetrie(django, compagnon_id, tampon, nom_compagnon="?"):
    while True:
        await asyncio.sleep(CONTACTS_FLUSH_INTERVAL_SECONDS)
        mesures, compteurs = tampon.extraire()
        try:
            await django.rapporter_telemetrie(compagnon_id, mesures, compteurs)
        except CentralInjoignable:
            tampon.remettre(mesures, compteurs)
        except Exception:
            logger.exception("Échec du rapport de télémétrie (%s), gardé pour le prochain essai.", nom_compagnon)
            tampon.remettre(mesures, compteurs)


class TamponContacts:
    """Accumule les nœuds découverts (NodeInfo/Position) en mémoire, flush périodique vers
    Django par lot — évite un POST HTTP par paquet MQTT reçu, potentiellement très fréquent sur
    un relais régional actif."""

    PLAFOND = 5000

    def __init__(self):
        self._par_node_num = {}

    def maj_identite(self, node_num, long_name=None, short_name=None, hardware_model=None, public_key_hex=None):
        entree = self._par_node_num.setdefault(node_num, {"node_num": node_num})
        if long_name is not None:
            entree["long_name"] = long_name
        if short_name is not None:
            entree["short_name"] = short_name
        if hardware_model is not None:
            entree["hardware_model"] = hardware_model
        if public_key_hex:
            entree["public_key_hex"] = public_key_hex

    def maj_reception(self, node_num, sauts):
        """Nombre de sauts du dernier paquet entendu de ce nœud (hop_start - hop_limit)."""
        entree = self._par_node_num.setdefault(node_num, {"node_num": node_num})
        if sauts is not None and sauts >= 0:
            entree["sauts"] = sauts
        entree["dernier_entendu"] = time.time()

    def maj_position(self, node_num, latitude, longitude):
        entree = self._par_node_num.setdefault(node_num, {"node_num": node_num})
        entree["latitude"] = latitude
        entree["longitude"] = longitude
        entree["dernier_advert"] = time.time()

    def extraire(self):
        contacts = list(self._par_node_num.values())
        self._par_node_num.clear()
        return contacts

    def remettre(self, contacts):
        """Un lot qui n'est pas parti (serveur injoignable) revient dans le tampon ; ce qui a été
        entendu depuis sur un même nœud l'emporte. Borné : au-delà de PLAFOND nœuds, les plus
        anciens du lot ne sont pas repris."""
        for contact in contacts[-self.PLAFOND:]:
            if len(self._par_node_num) >= self.PLAFOND and contact["node_num"] not in self._par_node_num:
                continue
            self._par_node_num[contact["node_num"]] = {**contact, **self._par_node_num.get(contact["node_num"], {})}


def serveur_indisponible(erreur):
    """Vrai si l'échec vient de l'état du serveur (injoignable, en redémarrage, session refusée)
    et non de ce qu'on lui a envoyé : ce qui n'est pas parti mérite alors d'être gardé."""
    if isinstance(erreur, CentralInjoignable):
        return True
    if isinstance(erreur, httpx.HTTPStatusError):
        return (erreur.response.status_code in stockage_local.STATUTS_INDISPONIBLE
                or erreur.request.url.path.rstrip("/").endswith("/token"))
    return isinstance(erreur, httpx.HTTPError)


async def boucle_flush_contacts(django, compagnon_id, tampon, nom_compagnon="?"):
    """Voir boucle_flush_liaisons pour le nom. Le décompte des nœuds POSITIONNÉS est séparé
    parce que c'est une question distincte et souvent posée : un nœud peut être vu sans jamais
    annoncer sa position (NodeInfo sans Position), et il ne sera alors sur aucune carte."""
    while True:
        await asyncio.sleep(CONTACTS_FLUSH_INTERVAL_SECONDS)
        contacts = tampon.extraire()
        if not contacts:
            continue
        positionnes = sum(1 for c in contacts if c.get("latitude") is not None)
        try:
            await django.synchroniser_contacts(compagnon_id, contacts)
            logger.info(
                "[%s] Contacts Meshtastic synchronisés : %d, dont %d positionné(s).",
                nom_compagnon, len(contacts), positionnes,
            )
        except Exception as erreur:
            if serveur_indisponible(erreur):
                # Les positions des équipes ne se perdent pas pour une minute de redémarrage.
                tampon.remettre(contacts)
                logger.warning("Contacts non synchronisés (%s, serveur indisponible) : gardés pour "
                               "le prochain essai.", nom_compagnon)
            else:
                logger.exception("Échec de synchronisation des contacts (%s).", nom_compagnon)


class DejaVus:
    """Les derniers paquets traités, par (émetteur, identifiant).

    Un même paquet arrive autant de fois que de passerelles l'ont entendu : le même message
    était journalisé deux ou trois fois, et une demande d'identité aurait reçu autant de
    réponses. C'est la déduplication que fait le firmware avant tout traitement."""

    def __init__(self, taille=2000):
        self._taille = taille
        self._vus = {}

    def deja_vu(self, node_num, packet_id):
        if not packet_id:
            return False          # pas d'identifiant : rien pour reconnaître un doublon
        cle = (node_num, packet_id)
        if cle in self._vus:
            return True
        self._vus[cle] = None
        if len(self._vus) > self._taille:
            self._vus.pop(next(iter(self._vus)))
        return False

    def oublier(self, node_num, packet_id):
        """Un paquet qu'on n'a pas su lire doit pouvoir être retenté quand il sera réémis."""
        self._vus.pop((node_num, packet_id), None)


class AnnuaireCles:
    """Les clés publiques connues de ce companion, et à qui demander celles qui manquent.

    On ne demande qu'aux nœuds « prioritaires » (ceux à qui l'institution parle, voir le
    serveur) : chaque demande descend sur la radio par les passerelles, et un broker régional
    voit passer des centaines de nœuds."""

    def __init__(self, horloge=time.time):
        self._horloge = horloge
        self._cles = {}
        self._prioritaires = set()
        self._canaux = {}
        self._demandes = {}
        self._reponses = {}
        # Nœuds qui nous ont adressé leur identité : ils nous connaissent donc, plus besoin
        # de se présenter à eux.
        self._confirmes = set()

    def confirmer(self, node_num):
        self._confirmes.add(node_num)

    def charger(self, annuaire):
        for ligne in annuaire.get("cles") or []:
            cle = (ligne.get("public_key_hex") or "").lower()
            if len(cle) == 64:
                # Ce qu'on a entendu en direct est plus récent que ce que le serveur a rangé.
                self._cles.setdefault(int(ligne["node_num"]), cle)
        self._prioritaires |= {int(n) for n in annuaire.get("prioritaires") or []}

    def apprendre(self, node_num, cle_hex):
        """« nouvelle », « changee » ou None si on la connaissait déjà."""
        cle_hex = (cle_hex or "").lower()
        if len(cle_hex) != 64:
            return None
        ancienne = self._cles.get(node_num)
        if ancienne == cle_hex:
            return None
        self._cles[node_num] = cle_hex
        return "changee" if ancienne else "nouvelle"

    def cle(self, node_num):
        return self._cles.get(node_num)

    def entendu(self, node_num, canal_nom):
        self._canaux[node_num] = canal_nom

    def canal_de(self, node_num):
        return self._canaux.get(node_num)

    def reclamer(self, node_num):
        """Ce nœud vient de nous écrire et sa clé nous manque : à demander au prochain tour."""
        self._prioritaires.add(node_num)
        self._demandes.pop(node_num, None)

    def prochain_a_demander(self, seulement_sans_cle=False):
        """Le prochain correspondant à qui se présenter en lui demandant son identité.

        Avoir SA clé ne suffit pas : c'est la nôtre qui peut lui manquer. Sur un broker qui
        ne route une annonce « à tous » que s'il sait où se trouve l'émetteur (constaté sur
        Gaulix le 17/11/2026 : après vingt minutes d'annonces, un nœud abonné ne nous
        connaissait toujours pas), seul un envoi adressé lui parvient. On s'arrête quand il
        nous a répondu. `seulement_sans_cle` : pour un appareil réel, qui se présente déjà
        tout seul sur la radio."""
        maintenant = self._horloge()
        for node_num in sorted(self._prioritaires):
            if node_num in self._cles and (seulement_sans_cle or node_num in self._confirmes):
                continue
            derniere = self._demandes.get(node_num)
            if derniere is not None and maintenant - derniere < CLES_DEMANDE_PAR_NOEUD_S:
                continue
            self._demandes[node_num] = maintenant
            return node_num
        return None

    def peut_repondre(self, node_num):
        maintenant = self._horloge()
        derniere = self._reponses.get(node_num)
        if derniere is not None and maintenant - derniere < CLES_REPONSE_PAR_NOEUD_S:
            return False
        self._reponses[node_num] = maintenant
        return True


def _poser_charge(paquet, data, canal_nom, canal, compagnon):
    """Chiffre `data` dans `paquet` selon la règle du companion.

    `chiffrement_supporte` décoché = tout part en clair (voir le modèle côté serveur). Jusqu'au
    17/11/2026 l'identité et la position étaient chiffrées quand même : sur un broker qui ne
    relaie de façon fiable que le clair, nos messages arrivaient et notre clé publique jamais."""
    psk = canal["psk"] if canal else b""
    paquet.channel = crypto.hash_canal(canal_nom, psk)
    chiffre = (
        crypto.chiffrer(psk, paquet.id, getattr(paquet, "from"), data.SerializeToString())
        if compagnon.get("chiffrement_supporte") else None
    )
    if chiffre is None:
        paquet.decoded.CopyFrom(data)
    else:
        paquet.encrypted = chiffre


def construire_demande_position(compagnon, canal_nom, canal, destinataire):
    """Demande sa position à un nœud (30/11/2026) : un paquet POSITION_APP adressé, sans
    position, avec demande de réponse -- ce que font l'application officielle et la
    bibliothèque Python (sendPosition(..., wantResponse=True)). Le module de position du
    firmware y répond par la sienne, qui revient par le chemin habituel (POSITION_APP reçu)."""
    data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.POSITION_APP, payload=mesh_pb2.Position().SerializeToString())
    data.want_response = True
    data.bitfield = BITFIELD_OK_TO_MQTT | BITFIELD_WANT_RESPONSE
    paquet = mesh_pb2.MeshPacket()
    setattr(paquet, "from", compagnon["node_num"])
    paquet.to = destinataire
    paquet.id = random.randint(1, 0xFFFFFFFF)
    paquet.hop_limit = 7
    paquet.hop_start = 7
    paquet.want_ack = False
    _poser_charge(paquet, data, canal_nom, canal, compagnon)
    return paquet


def construire_identite(compagnon, canal_nom, canal, cle_publique_hex, destinataire=None,
                        demander_reponse=False, en_reponse_a=0):
    """Notre NodeInfo : diffusé à tous, adressé à un nœud en lui demandant le sien
    (`demander_reponse`), ou renvoyé en réponse à sa demande (`en_reponse_a`)."""
    user = mesh_pb2.User(
        id=f"!{compagnon['node_num']:08x}",
        long_name=compagnon.get("long_name") or compagnon["nom"],
        short_name=(compagnon.get("short_name") or compagnon["nom"])[:4],
        hw_model=mesh_pb2.HardwareModel.PRIVATE_HW,
        public_key=bytes.fromhex(cle_publique_hex),
    )
    data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.NODEINFO_APP, payload=user.SerializeToString())
    # Le firmware lit la demande de réponse dans le champ ET dans le bitfield (Router.cpp,
    # perhapsDecode) ; il pose les deux, nous aussi.
    data.want_response = bool(demander_reponse)
    data.bitfield = BITFIELD_OK_TO_MQTT | (BITFIELD_WANT_RESPONSE if demander_reponse else 0)
    if en_reponse_a:
        data.request_id = en_reponse_a
    paquet = mesh_pb2.MeshPacket()
    setattr(paquet, "from", compagnon["node_num"])
    paquet.to = BROADCAST_NUM if destinataire is None else destinataire
    paquet.id = random.randint(1, 0xFFFFFFFF)
    paquet.hop_limit = 7
    paquet.hop_start = 7
    _poser_charge(paquet, data, canal_nom, canal, compagnon)
    return paquet


class EchangeCles:
    """Tient l'annuaire à jour, répond aux demandes d'identité et demande les clés manquantes."""

    def __init__(self, compagnon, registre, cle_publique_hex, annuaire=None, publier=None):
        self.compagnon = compagnon
        self.registre = registre
        self.cle_publique_hex = cle_publique_hex
        self.annuaire = annuaire or AnnuaireCles()
        self.publier = publier          # posé une fois le client MQTT ouvert

    @property
    def _nom(self):
        return self.compagnon.get("nom", "?")

    def identite_recue(self, node_num, to_node, canal_nom, user, data, packet_id):
        """Range la clé annoncée. Rend la coroutine de réponse si on nous demande la nôtre."""
        if node_num == self.compagnon["node_num"]:
            return None             # notre propre annonce, revenue par le broker
        if len(user.public_key) == 32:
            effet = self.annuaire.apprendre(node_num, bytes(user.public_key).hex())
            if effet == "nouvelle":
                logger.info("[%s] Clé publique de %08x reçue.", self._nom, node_num)
            elif effet == "changee":
                # Un appareil refuserait cette identité (NodeDB::updateUser, « Public Key
                # mismatch »). On l'accepte -- un nœud réinitialisé change de clé, et s'y
                # refuser le rendrait muet pour nous à jamais -- mais on le dit.
                logger.warning(
                    "[%s] %08x annonce une AUTRE clé publique que celle connue : appareil "
                    "réinitialisé, ou usurpation.", self._nom, node_num,
                )
        if to_node == self.compagnon["node_num"]:
            # Il nous écrit nommément : il nous connaît.
            self.annuaire.confirmer(node_num)
        demandee = data.want_response or bool(data.bitfield & BITFIELD_WANT_RESPONSE)
        if not demandee or to_node != self.compagnon["node_num"]:
            return None
        if self.registre.get(canal_nom) is None or not self.annuaire.peut_repondre(node_num):
            return None
        return self.repondre(node_num, canal_nom, packet_id)

    async def repondre(self, node_num, canal_nom, packet_id):
        paquet = construire_identite(
            self.compagnon, canal_nom, self.registre.get(canal_nom), self.cle_publique_hex,
            destinataire=node_num, en_reponse_a=packet_id,
        )
        await asyncio.to_thread(self.publier, canal_nom, paquet)
        logger.info("[%s] Identité envoyée à %08x, qui la demandait (canal '%s').",
                    self._nom, node_num, canal_nom)

    async def demander(self, node_num):
        canal_nom = self.annuaire.canal_de(node_num)
        if canal_nom is None or self.registre.get(canal_nom) is None:
            canal_nom = self.registre.nom_principal()
        if canal_nom is None:
            return False
        paquet = construire_identite(
            self.compagnon, canal_nom, self.registre.get(canal_nom), self.cle_publique_hex,
            destinataire=node_num, demander_reponse=True,
        )
        await asyncio.to_thread(self.publier, canal_nom, paquet)
        logger.info("[%s] Identité présentée à %08x, la sienne demandée (canal '%s').",
                    self._nom, node_num, canal_nom)
        return True

    async def demander_position(self, node_num):
        """Sur le canal où ce nœud a été entendu, sinon le canal principal."""
        canal_nom = self.annuaire.canal_de(node_num)
        if canal_nom is None or self.registre.get(canal_nom) is None:
            canal_nom = self.registre.nom_principal()
        if canal_nom is None or self.publier is None:
            return False
        paquet = construire_demande_position(self.compagnon, canal_nom, self.registre.get(canal_nom), node_num)
        await asyncio.to_thread(self.publier, canal_nom, paquet)
        logger.info("[%s] Position demandée à %08x par radio (canal '%s') : contact data perdu.",
                    self._nom, node_num, canal_nom)
        return True

    async def boucle_relais_positions(self, django):
        """Relais radio de la position (30/11/2026) : chaque minute, le serveur dit à quels nœuds
        personnels demander leur position -- intervenants engagés sans contact data depuis
        5 min ; lui-même n'en rend chacun qu'une fois toutes les 5 min."""
        while True:
            try:
                for node_num in await django.positions_a_demander(self.compagnon["id"]):
                    await self.demander_position(int(node_num))
            except Exception:
                logger.exception("[%s] Échec du cycle de relais radio des positions.", self._nom)
            await asyncio.sleep(RELAIS_POSITIONS_INTERVALLE_S)

    async def boucle(self, django):
        """Recharge l'annuaire toutes les dix minutes ; une demande au plus par tour, pour ne
        pas occuper la radio des passerelles qui redescendent nos paquets."""
        prochain_chargement = 0
        while True:
            try:
                if time.time() >= prochain_chargement:
                    self.annuaire.charger(await django.annuaire_cles(self.compagnon["id"]))
                    prochain_chargement = time.time() + CLES_ANNUAIRE_INTERVALLE_S
                node_num = self.annuaire.prochain_a_demander()
                if node_num is not None and self.publier is not None:
                    await self.demander(node_num)
            except Exception:
                logger.exception("[%s] Échec du cycle d'échange des clés.", self._nom)
            await asyncio.sleep(CLES_DEMANDE_CADENCE_S)


def _traiter_paquet_dechiffre(payload, node_num, to_node, canal_id, canal_nom, tampon, tampon_liaisons, django, compagnon_id, boucle,
                              echange=None, packet_id=0, tampon_telemetrie=None, reception=None):
    """Décodage du Data protobuf déjà déchiffré — dispatch par portnum. Retourne une coroutine
    à planifier si un appel réseau est nécessaire (log message entrant), sinon None.

    `reception` : comment le paquet est arrivé (« CLAIR », « PSK », « PKI »), transmis au serveur
    avec le message."""
    data = mesh_pb2.Data()
    data.ParseFromString(payload)
    if echange is not None and canal_id is not None:
        echange.annuaire.entendu(node_num, canal_nom)
    if tampon_telemetrie is not None:
        tampon_telemetrie.compter(_nom_portnum(data.portnum))
    # Identité radio du message et mode de réception : seulement s'ils sont connus.
    en_plus = {}
    if packet_id:
        en_plus["cle"] = f"{node_num:08x}:{packet_id:08x}"
    if reception:
        en_plus["reception"] = reception

    if data.portnum == portnums_pb2.PortNum.TELEMETRY_APP:
        if tampon_telemetrie is not None:
            tampon_telemetrie.mesurer(mesure_telemetrie(node_num, telemetry_pb2.Telemetry.FromString(data.payload)))
        return None

    if data.portnum == portnums_pb2.PortNum.TEXT_MESSAGE_APP:
        contenu = data.payload.decode("utf-8", errors="replace")
        if to_node == compagnon_id["node_num"]:
            # La longueur, pas le texte : ce journal part dans la supervision et dans les
            # fichiers qu'un utilisateur de la passerelle Windows transmet en cas de panne.
            logger.info("[%s] DM Meshtastic reçu de %08x (%d caractères).",
                        compagnon_id.get("nom", "?"), node_num, len(contenu))
            return django.logger_dm_entrant(compagnon_id["id"], canal_id, node_num, contenu, **en_plus)
        if to_node == BROADCAST_NUM:
            if canal_id is None:
                # Paquet arrivé EN CLAIR sur un canal qu'on ne connaît pas : il est lisible,
                # mais il n'appartient à aucun canal de chez nous. Le journaliser revenait à
                # POSTer `canal: null`, que l'API refuse -- 14 erreurs 400 avec trace en
                # production le 10/11/2026. La branche chiffrée avait déjà cette garde
                # (« canal qu'on ne connaît pas : rien à faire pour nous »), la branche en clair
                # ne l'avait pas.
                logger.debug(
                    "Message de canal '%s' ignoré : canal inconnu de ce companion.", canal_nom,
                )
                return None
            logger.info("[%s] Message de canal '%s' reçu de %08x (%d caractères).",
                        compagnon_id.get("nom", "?"), canal_nom, node_num, len(contenu))
            return django.logger_canal_entrant(canal_id, node_num, contenu, **en_plus)
        # Adressé à un AUTRE nœud que nous, sur un canal dont on a la clé : on peut le
        # déchiffrer mais ce n'est pas notre conversation — on ne le journalise pas (on
        # n'agrège pas indiscriminément les DM d'autrui).
        return None

    if data.portnum == portnums_pb2.PortNum.NEIGHBORINFO_APP:
        # Un nœud publie la liste de ce qu'il entend. Source distincte de RF : elle prouve que ce
        # nœud RAPPORTE ce qu'il entend, ce dont l'analyse a besoin pour conclure à une liaison à
        # sens unique (voir core/analyse_liaisons.py). Attention au sens : `neighbors` sont les
        # nœuds que l'émetteur ENTEND, donc l'émetteur est le RÉCEPTEUR de chaque liaison.
        voisinage = mesh_pb2.NeighborInfo()
        voisinage.ParseFromString(data.payload)
        for voisin in voisinage.neighbors:
            tampon_liaisons.observer(
                voisin.node_id, voisinage.node_id or node_num, "VOISINAGE",
                snr=voisin.snr if voisin.snr else None,
            )
        return None

    if data.portnum == portnums_pb2.PortNum.NODEINFO_APP:
        user = mesh_pb2.User()
        user.ParseFromString(data.payload)
        # Longueurs venues de l'air : une clé X25519 fait 32 octets, toute autre taille est
        # écartée (comme pour l'annuaire, EchangeCles.identite_recue) ; les noms sont bornés.
        tampon.maj_identite(
            node_num, long_name=user.long_name[:NOM_LONG_MAX], short_name=user.short_name[:NOM_COURT_MAX],
            hardware_model=(_nom_hardware(user.hw_model) or "")[:MODELE_MAX] or None,
            public_key_hex=bytes(user.public_key).hex() if len(user.public_key) == 32 else None,
        )
        if echange is not None:
            return echange.identite_recue(node_num, to_node, canal_nom, user, data, packet_id)
        return None

    if data.portnum == portnums_pb2.PortNum.POSITION_APP:
        position = mesh_pb2.Position()
        position.ParseFromString(data.payload)
        if position.latitude_i and position.longitude_i:
            tampon.maj_position(node_num, position.latitude_i * 1e-7, position.longitude_i * 1e-7)
        return None

    return None


class CompteursReception:
    """Ce que ce companion a RÉELLEMENT reçu sur MQTT, et ce qu'il en a fait.

    Dernier angle mort de la famille des silences (10/11/2026) : avec un abonnement accepté sur
    le bon topic, l'absence de contacts et de liaisons ne prouvait toujours pas qu'aucun paquet
    n'arrivait. Un contact exige de savoir déchiffrer ; une liaison exige que le paquet ait été
    relayé par une passerelle autre que son émetteur. Un réseau réel mais fermé à nos clés, et
    un réseau vide, produisaient donc les mêmes journaux : rien.

    Ce compteur distingue les deux, et c'est la seule chose qui permette de répondre à « est-ce
    que je vois passer des nœuds sur ce broker ? » sans ouvrir un client MQTT à la main."""

    def __init__(self):
        self.recus = 0
        self.canal_inconnu = 0
        self.illisibles = 0
        self.erreurs = 0
        # Messages chiffrés par clé publique qui nous étaient adressés et qu'on n'a pas pu
        # lire faute de connaître la clé de l'expéditeur. Hors du bilan périodique : chacun
        # est journalisé sur le moment.
        self.cle_inconnue = 0

    def extraire(self):
        valeurs = (self.recus, self.canal_inconnu, self.illisibles, self.erreurs)
        self.recus = self.canal_inconnu = self.illisibles = self.erreurs = 0
        return valeurs


async def boucle_statistiques_reception(compteurs, nom_compagnon, topic):
    """Une ligne par fenêtre, **même à zéro** : c'est le zéro qui est l'information.

    Journalisée en avertissement quand rien n'arrive, parce qu'un companion connecté, abonné et
    muet est un symptôme — mauvaise racine de topic, ACL qui laisse passer l'abonnement mais pas
    le trafic, ou réseau réellement sans passerelle qui publie."""
    while True:
        await asyncio.sleep(STATISTIQUES_RECEPTION_INTERVALLE_S)
        recus, canal_inconnu, illisibles, erreurs = compteurs.extraire()
        minutes = STATISTIQUES_RECEPTION_INTERVALLE_S // 60
        if recus == 0:
            logger.warning(
                "[%s] AUCUN paquet reçu en %d min sur %s. Vérifier la racine de topic du "
                "companion et le droit du compte MQTT.", nom_compagnon, minutes, topic,
            )
        else:
            logger.info(
                "[%s] %d paquets reçus en %d min sur %s : %d sur un canal inconnu, "
                "%d indéchiffrables, %d en erreur.",
                nom_compagnon, recus, minutes, topic, canal_inconnu, illisibles, erreurs,
            )


def echec_abonnement(codes):
    """Message d'échec si le broker a REFUSÉ l'abonnement, sinon None.

    Pourquoi cette fonction existe (10/11/2026) : le pont n'avait aucun `on_subscribe`, donc un
    abonnement refusé était **totalement silencieux**. On journalisait « Connecté au broker », on
    rapportait l'état CONNECTE, et plus rien n'arrivait jamais -- indiscernable d'un réseau
    calme. Or un refus d'ACL est le cas NORMAL sur un broker communautaire : le compte n'a
    souvent le droit de lire qu'un préfixe précis. Constaté sur le broker de La Réunion, qui
    répond « All subscription requests were denied » à un abonnement sur `#`.

    Extraite plutôt qu'écrite dans le rappel pour être testable : les rappels paho sont des
    fonctions imbriquées, inatteignables depuis un test."""
    refuses = [code for code in (codes or []) if getattr(code, "is_failure", False)]
    if not refuses:
        return None
    return ", ".join(str(code) for code in refuses)


def _dechiffrer_message_pki(paquet, node_num, packet_id, cle_privee_hex, annuaire):
    """Clair d'un message chiffré par clé publique, ou None.

    La clé de l'expéditeur vient d'abord de NOTRE annuaire : un appareil ne la met pas dans le
    paquet (Router.cpp, perhapsEncode), il compte que le destinataire la connaisse. Exiger
    `paquet.public_key`, comme avant le 17/11/2026, revenait à ne lire aucun message venu d'un
    vrai appareil."""
    candidates = []
    if annuaire is not None and annuaire.cle(node_num):
        candidates.append(annuaire.cle(node_num))
    if len(paquet.public_key) == 32 and bytes(paquet.public_key).hex() not in candidates:
        candidates.append(bytes(paquet.public_key).hex())
    for cle in candidates:
        try:
            return crypto.dechiffrer_pkc(cle_privee_hex, cle, packet_id, node_num, bytes(paquet.encrypted))
        except Exception:
            continue
    return None


def demarrer_mqtt(compagnon, registre, tampon, tampon_liaisons, django, boucle, file_a_planifier, cle_privee_hex,
                  echange=None, tampon_telemetrie=None, connecter=True):
    """paho-mqtt tourne dans son propre thread (loop_start) — chaque callback poste les
    coroutines réseau à exécuter dans la boucle asyncio principale via
    call_soon_threadsafe, jamais d'appel réseau direct depuis le thread MQTT.

    `connecter=False` : le client est rendu prêt, sans connexion. L'appelant la fait hors de la
    boucle asyncio (`connecter_mqtt`) : elle est bloquante, et un broker qui ne répond pas
    gèlerait tous les autres companions du pont."""

    # mid -> topic : le rappel d'abonnement ne reçoit qu'un identifiant de message.
    topics_par_mid = {}
    compteurs = CompteursReception()

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            # Le topic est journalisé parce que c'est la SEULE chose qui permette de vérifier un
            # paramétrage de passerelle sans lire la base : une racine de topic fausse donne une
            # connexion parfaitement réussie et zéro paquet, ce qui est indiscernable d'un réseau
            # calme. Demandé le 10/11/2026 (« est-ce que je suis bien paramétré ? »).
            topic = f"{compagnon['topic_racine']}/2/e/#"
            logger.info(
                "Connecté au broker MQTT %s:%s pour '%s' — abonnement à %s.",
                compagnon["broker_host"], compagnon["broker_port"], compagnon.get("nom", "?"),
                topic,
            )
            _, mid = client.subscribe(topic)
            topics_par_mid[mid] = topic
            boucle.call_soon_threadsafe(
                file_a_planifier.put_nowait, django.rapporter_etat(compagnon["id"], "CONNECTE"),
            )
        else:
            logger.error("Échec de connexion MQTT : %s", reason_code)
            boucle.call_soon_threadsafe(
                file_a_planifier.put_nowait,
                django.rapporter_etat(compagnon["id"], "ERREUR", erreur=str(reason_code)),
            )

    def on_subscribe(client, userdata, mid, reason_code_list, properties=None):
        topic = topics_par_mid.pop(mid, "?")
        raison = echec_abonnement(reason_code_list)
        if raison is None:
            logger.info("Abonnement accepté : %s.", topic)
            return
        # Rapporté comme une ERREUR de companion, pas seulement journalisé : un pont connecté
        # mais sans abonnement ne recevra jamais rien, et l'interface doit le dire au lieu
        # d'afficher « connecté ».
        logger.error(
            "Abonnement REFUSÉ par le broker pour '%s' sur %s : %s. Vérifier le droit du compte "
            "MQTT et la racine de topic du companion.",
            compagnon.get("nom", "?"), topic, raison,
        )
        boucle.call_soon_threadsafe(
            file_a_planifier.put_nowait,
            django.rapporter_etat(
                compagnon["id"], "ERREUR",
                erreur=f"Abonnement refusé sur {topic} ({raison})",
            ),
        )

    def on_disconnect(client, userdata, flags, reason_code, properties=None):
        logger.warning("Déconnecté du broker MQTT : %s", reason_code)
        boucle.call_soon_threadsafe(
            file_a_planifier.put_nowait, django.rapporter_etat(compagnon["id"], "DECONNECTE"),
        )

    deja_vus = DejaVus()
    annuaire = echange.annuaire if echange is not None else None
    # Canaux à clé sur lesquels un paquet en clair a déjà été signalé (une ligne par canal).
    clairs_signales = set()

    def on_message(client, userdata, msg):
        compteurs.recus += 1
        node_num = packet_id = None
        try:
            enveloppe = mqtt_pb2.ServiceEnvelope()
            enveloppe.ParseFromString(msg.payload)
            paquet = enveloppe.packet
            canal_nom = enveloppe.channel_id
            canal = registre.get(canal_nom)

            node_num = getattr(paquet, "from")
            to_node = paquet.to
            packet_id = paquet.id
            canal_id = canal["id"] if canal else None

            # Avant toute tentative de déchiffrement : l'enveloppe dit déjà qui a émis et qui a
            # entendu. Un canal dont on n'a pas la clé reste ainsi cartographié.
            _observer_liaison_rf(tampon_liaisons, enveloppe, paquet, node_num)

            # Après la liaison (chaque passerelle qui a entendu compte), avant tout le reste.
            if deja_vus.deja_vu(node_num, packet_id):
                return
            # Sauts parcourus par ce paquet (pas de hop_start : firmware ancien, on ne sait pas).
            tampon.maj_reception(node_num, (paquet.hop_start - paquet.hop_limit) if paquet.hop_start else None)

            if paquet.HasField("decoded"):
                # Paquet en clair : lisible, mais rien ne prouve ni son canal ni son émetteur
                # (quiconque publie sur le broker peut l'avoir écrit). Il est transmis comme les
                # autres — une passerelle réglée sans chiffrement MQTT publie ainsi — avec la
                # mention « CLAIR », et signalé une fois quand le canal a pourtant une clé.
                payload = paquet.decoded.SerializeToString()
                reception = "CLAIR"
                if canal is not None and len(canal["psk"]) in (16, 32) and canal_nom not in clairs_signales:
                    clairs_signales.add(canal_nom)
                    logger.warning(
                        "[%s] Paquet reçu EN CLAIR sur le canal '%s', qui a une clé : passerelle sans "
                        "chiffrement MQTT, ou paquet déposé sur le broker par un tiers.",
                        compagnon.get("nom", "?"), canal_nom)
            elif paquet.pki_encrypted or canal_nom == "PKI":
                reception = "PKI"
                # DM chiffré par clé publique (PKI, firmware 2.5+) — indépendant de tout canal,
                # voir crypto.py. On ne peut de toute façon déchiffrer que ce qui nous est
                # adressé (il faudrait NOTRE clé privée, jamais celle d'un tiers).
                if to_node != compagnon["node_num"] or not paquet.encrypted:
                    return
                payload = _dechiffrer_message_pki(paquet, node_num, packet_id, cle_privee_hex, annuaire)
                if payload is None:
                    deja_vus.oublier(node_num, packet_id)
                    compteurs.cle_inconnue += 1
                    if annuaire is not None:
                        annuaire.reclamer(node_num)
                    logger.warning(
                        "[%s] Message chiffré de %08x illisible : sa clé publique nous manque "
                        "ou a changé. Elle lui est redemandée.", compagnon.get("nom", "?"), node_num,
                    )
                    return
            elif canal is not None and paquet.HasField("encrypted") and paquet.encrypted:
                reception = "PSK"
                try:
                    payload = crypto.dechiffrer(canal["psk"], packet_id, node_num, bytes(paquet.encrypted))
                except crypto.PskInvalidePourDechiffrement as erreur:
                    # Clé de canal de longueur invalide : une ligne par paquet, sans trace.
                    compteurs.illisibles += 1
                    logger.debug("Canal '%s' : clé inutilisable (%s).", canal_nom, erreur)
                    return
            else:
                # Canal qu'on ne connaît pas (pas la clé) : rien à faire pour nous -- mais le
                # paquet EST arrivé, et c'est ce que le bilan de réception doit distinguer d'un
                # réseau vide.
                compteurs.canal_inconnu += 1
                if tampon_telemetrie is not None:
                    tampon_telemetrie.compter("CHIFFRE_CANAL_INCONNU")
                return

            coro = _traiter_paquet_dechiffre(
                payload, node_num, to_node, canal_id, canal_nom, tampon, tampon_liaisons, django,
                {"id": compagnon["id"], "node_num": compagnon["node_num"], "nom": compagnon.get("nom", "?")}, boucle,
                echange=echange, packet_id=packet_id, tampon_telemetrie=tampon_telemetrie,
                reception=reception,
            )
            if coro is not None:
                boucle.call_soon_threadsafe(file_a_planifier.put_nowait, coro)
        except DecodeError:
            compteurs.illisibles += 1
            # Déchiffré avec NOTRE PSK, mais le résultat n'est pas un `Data` : quelqu'un
            # d'autre utilise le même NOM de canal avec une autre clé. C'est du bruit normal
            # sur un broker partagé (149 fois en production le 10/11/2026), pas une erreur de
            # chez nous -- et une trace complète par paquet enterrait les vraies erreurs.
            logger.debug("Paquet indéchiffrable sur le canal '%s' (autre clé).", canal_nom)
        except Exception:
            compteurs.erreurs += 1
            # Ni traité ni gardé : sa copie par une autre passerelle doit pouvoir être retentée.
            if node_num is not None and packet_id:
                deja_vus.oublier(node_num, packet_id)
            logger.exception("Échec de traitement d'un message MQTT entrant.")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    if compagnon.get("mqtt_username"):
        client.username_pw_set(compagnon["mqtt_username"], compagnon.get("mqtt_password") or None)
    if compagnon.get("mqtt_use_tls"):
        client.tls_set()
    if connecter:
        connecter_mqtt(client, compagnon)
    return client, compteurs


def connecter_mqtt(client, compagnon):
    """Connexion au broker puis démarrage du fil MQTT. Bloquant : hors de la boucle asyncio."""
    client.connect(compagnon["broker_host"], compagnon["broker_port"], keepalive=60)
    client.loop_start()


async def boucle_execution_planifiee(file_a_planifier):
    """Exécute, dans la boucle asyncio principale, les coroutines postées depuis le thread
    MQTT (paho-mqtt) — jamais d'appel réseau httpx directement depuis ce thread."""
    while True:
        coro = await file_a_planifier.get()
        try:
            await coro
        except Exception:
            logger.exception("Échec d'une tâche planifiée depuis le thread MQTT.")


class EnvoiDiffere(Exception):
    """L'émission n'a pas pu être confirmée (broker ou radio injoignable) : le message reste en
    attente côté serveur et sera représenté au cycle suivant."""


class MessageInemettable(Exception):
    """Ce message ne peut pas partir tel qu'il est (aucun canal, destinataire absent) : il est
    marqué en échec, avec ce motif, et ne retient pas ceux qui le suivent."""


def erreur_de_liaison(erreur):
    """Vrai si l'échec d'une émission tient à la liaison (broker, appareil) et non au message."""
    return (isinstance(erreur, (EnvoiDiffere, OSError))
            or "Timed out waiting for connection" in str(erreur))


def decouper_texte(texte, max_octets=None):
    """Découpe un texte trop long pour un paquet radio en morceaux « … (i/N) », sans couper un
    caractère ni, si possible, un mot — la même règle que le serveur pour les messages de canal
    (core/views.py, _decouper_message_mesh). Un texte qui tient en un paquet est rendu tel quel.
    Rien n'est retiré du message : il part en entier, en plusieurs paquets."""
    max_octets = TEXTE_MAX_OCTETS if max_octets is None else max_octets
    texte = texte or ""
    if len(texte.encode("utf-8")) <= max_octets:
        return [texte]
    texte = texte.strip()
    morceaux, reste = [], texte
    budget = max_octets - 10            # place du suffixe « (i/N) »
    while reste:
        morceau = reste
        while len(morceau.encode("utf-8")) > budget:
            morceau = morceau[:-1]
        if len(morceau) < len(reste):
            coupe = morceau.rfind(" ")
            if coupe > 0:
                morceau = morceau[:coupe]
        morceaux.append(morceau)
        reste = reste[len(morceau):].lstrip()
    return [f"{m} ({i}/{len(morceaux)})" for i, m in enumerate(morceaux, start=1)]


def identifiant_paquet(message_id, texte):
    """Identifiant radio d'un paquet sortant, tiré du message et de son texte : le même si le
    message est représenté (statut non rendu au serveur, publication non confirmée). Les radios
    reconnaissent alors la redite et ne la rediffusent pas, ce qu'un identifiant tiré au hasard à
    chaque essai ne permettait pas. Jamais 0, que le firmware réserve."""
    empreinte = hashlib.sha256(f"{message_id}|{texte}".encode("utf-8")).digest()
    return int.from_bytes(empreinte[:4], "big") or 1


#: Messages déjà émis dont le serveur n'a pas reçu le statut : voir stockage_local.MarquagesDus.
MARQUAGES_DUS = stockage_local.MarquagesDus()


async def emettre_et_marquer(emettre, marquer, genre, message, marquages=None):
    """Un message sortant : l'émettre (`await emettre(message)`), puis rendre son statut au
    serveur (`marquer(id, statut, erreur=...)`).

    Chaque message est traité pour lui-même. Celui qui ne peut pas partir (trop long, sans
    destinataire, clé invalide) est marqué en échec et ne retient pas les suivants ; avant le
    22/12/2026 il restait premier de la file et la bloquait pour toujours. Rend False quand
    c'est la liaison qui manque : le cycle s'arrête là, les messages restent en attente."""
    marquages = MARQUAGES_DUS if marquages is None else marquages
    du = marquages.du(genre, message)
    if du is not None:
        # Déjà émis à un cycle précédent : seul son statut restait à rendre.
        await stockage_local.rendre_marquage(marquer, marquages, genre, message, *du)
        return True
    try:
        await emettre(message)
    except Exception as erreur:
        if erreur_de_liaison(erreur):
            logger.warning("Message %s non émis, liaison indisponible (%s) : il reste en attente.",
                           message.get("id"), erreur)
            return False
        if isinstance(erreur, MessageInemettable):
            logger.warning("Message %s inémettable : %s", message.get("id"), erreur)
        else:
            logger.exception("Échec d'émission du message %s.", message.get("id"))
        try:
            await marquer(message["id"], "ECHEC", erreur=str(erreur)[:500])
        except Exception as erreur_statut:
            logger.warning("Message %s : échec non rendu au serveur (%s).", message.get("id"), type(erreur_statut).__name__)
        return True
    await stockage_local.rendre_marquage(marquer, marquages, genre, message, "ENVOYE")
    return True


def construire_paquets_dm(message, compagnon, registre, cle_privee_hex):
    """Les paquets d'un message direct sortant : liste de (canal MQTT, paquet, mode). Un texte
    trop long pour un paquet part en plusieurs (decouper_texte). Lève MessageInemettable si
    aucun canal ne peut le porter."""
    canal_id = message.get("canal")
    canal_nom = registre.nom_par_id(canal_id) if canal_id else None
    destinataire_pubkey_hex = message.get("contact_public_key_hex")
    if message.get("contact_node_num") is None:
        raise MessageInemettable("Destinataire inconnu (pas de numéro de nœud).")
    paquets = []
    for texte in decouper_texte(message["contenu"]):
        packet_id = identifiant_paquet(message["id"], texte)
        data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.TEXT_MESSAGE_APP, payload=texte.encode("utf-8"))
        paquet = mesh_pb2.MeshPacket()
        setattr(paquet, "from", compagnon["node_num"])
        paquet.to = message["contact_node_num"]
        paquet.id = packet_id
        paquet.hop_limit = 7
        paquet.hop_start = 7
        paquet.want_ack = True

        if not compagnon.get("chiffrement_supporte"):
            # CompagnonMeshtastic.chiffrement_supporte décoché (cas Gaulix, jamais
            # confirmé relayer un paquet chiffré PSK ou PKI) : on force le clair pour CE
            # broker quoi qu'il arrive, sans même tenter PKI/PSK — voir modèle Django.
            if canal_nom is None:
                canal_nom = registre.nom_principal()
            if canal_nom is None:
                raise MessageInemettable("Aucun canal disponible pour ce DM.")
            canal = registre.get(canal_nom)
            paquet.channel = crypto.hash_canal(canal_nom, canal["psk"]) if canal else 0
            paquet.decoded.CopyFrom(data)
            canal_id_mqtt = canal_nom
            mode = "clair (forcé, chiffrement non supporté par ce broker)"
        # Un vrai DM 1-à-1 chiffré DOIT passer par PKI : le firmware officiel rejette
        # délibérément un texte adressé (`to=`) déchiffré via la PSK *partagée* d'un
        # canal ("Rejecting legacy DM", Router.cpp::perhapsDecode) — seul un broadcast
        # ou un message non adressé peut utiliser la PSK de canal. Trouvé le 13/09 en
        # lisant le firmware officiel (github.com/meshtastic/firmware), après un test
        # comparatif contrôlé qui avait montré un DM PSK canal confirmé reçu (test3)
        # contre un DM PKI jamais confirmé (test5) envoyés dans les mêmes conditions.
        elif ENVOI_PKI_ACTIF and destinataire_pubkey_hex:
            # Deuxième bug trouvé le même jour : le firmware ne tente le déchiffrement
            # PKI que si `packet.channel == 0` (Router.cpp::perhapsDecode) et publie/
            # attend le topic/channel_id MQTT littéral "PKI", pas un nom de canal
            # (MQTT.cpp::onSend) — avant ce correctif on laissait le hash du canal
            # classique dans `channel`, donc aucun destinataire ne tentait jamais le
            # déchiffrement PKI de nos paquets.
            paquet.channel = 0
            paquet.pki_encrypted = True
            paquet.public_key = bytes.fromhex(crypto.cle_publique_depuis_privee_hex(cle_privee_hex))
            paquet.encrypted = crypto.chiffrer_pkc(
                cle_privee_hex, destinataire_pubkey_hex, packet_id, compagnon["node_num"], data.SerializeToString(),
            )
            canal_id_mqtt = "PKI"
            mode = "PKI"
        else:
            if canal_nom is None:
                canal_nom = registre.nom_principal()
            canal = registre.get(canal_nom) if canal_nom is not None else None
            if canal is None:
                raise MessageInemettable("Aucun canal disponible pour ce DM.")
            paquet.channel = crypto.hash_canal(canal_nom, canal["psk"])
            chiffre = crypto.chiffrer(canal["psk"], packet_id, compagnon["node_num"], data.SerializeToString())
            if chiffre is None:
                paquet.decoded.CopyFrom(data)
            else:
                paquet.encrypted = chiffre
            canal_id_mqtt = canal_nom
            mode = "PSK canal"
        paquets.append((canal_id_mqtt, paquet, mode))
    return paquets


async def boucle_envoi_dm(mqtt_client, compagnon, registre, django, cle_privee_hex):
    # Compagnon jamais rafraîchi après le démarrage (comme broker_host/topic_racine) : la valeur
    # de chiffrement_supporte est donc figée pour la durée du process, un redémarrage du pont
    # suffit à prendre en compte un changement fait en admin.
    async def emettre(message):
        for canal_id_mqtt, paquet, mode in construire_paquets_dm(message, compagnon, registre, cle_privee_hex):
            # Hors de la boucle asyncio : la publication attend le broker jusqu'à dix secondes.
            await asyncio.to_thread(_publier, mqtt_client, compagnon, canal_id_mqtt, paquet)
            logger.info("DM Meshtastic (%s) publié vers %08x sur '%s'.", mode, message["contact_node_num"], canal_id_mqtt)

    while True:
        try:
            for message in await django.dm_a_envoyer(compagnon["id"]):
                if not await emettre_et_marquer(emettre, django.marquer_dm, "dm", message):
                    break
        except Exception:
            logger.exception("Échec du cycle d'envoi des DM.")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def construire_paquet_canal(message, compagnon, canal_nom, canal):
    """Le paquet d'un message de canal sortant (déjà découpé par le serveur)."""
    packet_id = identifiant_paquet(message["id"], message["contenu"])
    data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.TEXT_MESSAGE_APP, payload=message["contenu"].encode("utf-8"))
    paquet = mesh_pb2.MeshPacket()
    setattr(paquet, "from", compagnon["node_num"])
    paquet.to = BROADCAST_NUM
    paquet.id = packet_id
    paquet.channel = crypto.hash_canal(canal_nom, canal["psk"])
    paquet.hop_limit = 7
    paquet.hop_start = 7

    # chiffrement_supporte décoché : on ne tente même pas crypto.chiffrer, même
    # logique de fail-closed que boucle_envoi_dm (voir modèle Django).
    chiffre = (
        crypto.chiffrer(canal["psk"], packet_id, compagnon["node_num"], data.SerializeToString())
        if compagnon.get("chiffrement_supporte") else None
    )
    if chiffre is None:
        paquet.decoded.CopyFrom(data)
    else:
        paquet.encrypted = chiffre
    return paquet


async def boucle_envoi_canaux(mqtt_client, compagnon, registre, django):
    while True:
        try:
            par_id = {str(c["id"]): (nom, c) for nom, c in registre.tous().items()}

            async def emettre(message):
                canal_nom, canal = par_id[message["canal"]]
                paquet = construire_paquet_canal(message, compagnon, canal_nom, canal)
                await asyncio.to_thread(_publier, mqtt_client, compagnon, canal_nom, paquet)
                logger.info("Message de canal '%s' publié.", canal_nom)

            for message in await django.canaux_a_envoyer(list(par_id), compagnon["id"]):
                if message.get("canal") not in par_id:
                    continue
                if not await emettre_et_marquer(emettre, django.marquer_message_canal, "canal", message):
                    break
        except Exception:
            logger.exception("Échec du cycle d'envoi des messages de canal.")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def racines_d_emission(compagnon):
    """Les racines sur lesquelles publier : celle qu'on écoute, puis celle d'émission si le
    companion en a une autre.

    Les deux, et pas seulement la seconde : le même paquet publié deux fois porte le même
    identifiant, un appareil qui le recevrait par les deux chemins n'en traite qu'un. On ne
    retire donc rien à ce qui marchait en ajoutant la racine que les appareils écoutent."""
    racines = [compagnon["topic_racine"]]
    emission = (compagnon.get("topic_racine_emission") or "").strip().strip("/")
    if emission and emission not in racines:
        racines.append(emission)
    return racines


PUBLICATION_DELAI_S = 10


def _publier(mqtt_client, compagnon, canal_id_mqtt, paquet):
    """Publie un paquet sous `canal_id_mqtt` (un nom de canal, ou « PKI »), sur chaque racine
    d'émission du companion."""
    enveloppe = mqtt_pb2.ServiceEnvelope(
        packet=paquet, channel_id=canal_id_mqtt, gateway_id=f"!{compagnon['node_num']:08x}",
    ).SerializeToString()
    for racine in racines_d_emission(compagnon):
        info = mqtt_client.publish(f"{racine}/2/e/{canal_id_mqtt}/!{compagnon['node_num']:08x}", enveloppe)
        # Au bout du délai, `wait_for_publish` rend la main sans rien dire si le broker ne
        # répond plus : seul `is_published` dit que le paquet est parti. Sinon l'appelant ne doit
        # pas dire « envoyé » — le message serait perdu au prochain arrêt du pont.
        try:
            info.wait_for_publish(timeout=PUBLICATION_DELAI_S)
            parti = info.is_published()
        except (RuntimeError, ValueError) as erreur:
            raise EnvoiDiffere(f"publication MQTT refusée ({erreur})") from erreur
        if not parti:
            raise EnvoiDiffere(f"broker MQTT sans réponse depuis {PUBLICATION_DELAI_S} s")


def _publier_paquet(mqtt_client, compagnon, canal_nom, canal, paquet):
    _publier(mqtt_client, compagnon, canal_nom, paquet)


async def boucle_annonce_position(mqtt_client, compagnon, registre):
    """Annonce périodiquement notre position sur POSITION_ANNONCE_CANAL — voir le commentaire
    de POSITION_ANNONCE_INTERVAL_SECONDS : hypothèse que Gaulix a besoin de nous savoir
    localisés pour router correctement nos BROADCASTS vers la bonne bulle locale (les messages
    adressés à un node_num précis, eux, sont déjà arrivés sans cette annonce)."""
    if POSITION_ANNONCE_LATITUDE is None or POSITION_ANNONCE_LONGITUDE is None:
        logger.info("Annonce de position désactivée (POSITION_ANNONCE_LATITUDE/LONGITUDE non renseignées).")
        return
    while True:
        try:
            canal = registre.get(POSITION_ANNONCE_CANAL)
            if canal is None:
                logger.warning("Canal d'annonce de position '%s' inconnu, annonce ignorée.", POSITION_ANNONCE_CANAL)
            else:
                packet_id = random.randint(1, 0xFFFFFFFF)
                position = mesh_pb2.Position(
                    latitude_i=int(POSITION_ANNONCE_LATITUDE * 1e7),
                    longitude_i=int(POSITION_ANNONCE_LONGITUDE * 1e7),
                )
                data = mesh_pb2.Data(portnum=portnums_pb2.PortNum.POSITION_APP, payload=position.SerializeToString())
                paquet = mesh_pb2.MeshPacket()
                setattr(paquet, "from", compagnon["node_num"])
                paquet.to = BROADCAST_NUM
                paquet.id = packet_id
                paquet.hop_limit = 7
                paquet.hop_start = 7
                _poser_charge(paquet, data, POSITION_ANNONCE_CANAL, canal, compagnon)

                await asyncio.to_thread(_publier_paquet, mqtt_client, compagnon, POSITION_ANNONCE_CANAL, canal, paquet)
                logger.info(
                    "Position annoncée (%.4f, %.4f) sur '%s'.",
                    POSITION_ANNONCE_LATITUDE, POSITION_ANNONCE_LONGITUDE, POSITION_ANNONCE_CANAL,
                )
        except EnvoiDiffere as differe:
            logger.warning("Annonce de position non partie (%s).", differe)
        except Exception:
            logger.exception("Échec de l'annonce de position.")
        await asyncio.sleep(POSITION_ANNONCE_INTERVAL_SECONDS)


async def boucle_annonce_identite(mqtt_client, compagnon, registre, cle_publique_hex):
    """Diffuse notre NodeInfo (long_name/short_name/clé publique) sur TOUS les canaux connus,
    périodiquement — voir le commentaire de NODEINFO_ANNONCE_INTERVAL_SECONDS."""
    while True:
        try:
            for canal_nom, canal in registre.tous().items():
                paquet = construire_identite(compagnon, canal_nom, canal, cle_publique_hex)
                await asyncio.to_thread(_publier_paquet, mqtt_client, compagnon, canal_nom, canal, paquet)
                logger.info("NodeInfo annoncé sur '%s'.", canal_nom)
        except EnvoiDiffere as differe:
            logger.warning("Annonce NodeInfo non partie (%s).", differe)
        except Exception:
            logger.exception("Échec de l'annonce NodeInfo.")
        await asyncio.sleep(NODEINFO_ANNONCE_INTERVAL_SECONDS)


async def demarrer_pour_compagnon(django, compagnon):
    """Boucle de surveillance d'UN companion : relance l'exécution indéfiniment en cas
    d'échec (broker/appareil injoignable, déconnexion...) SANS jamais laisser une exception
    remonter jusqu'au asyncio.gather() de main() — sinon un seul companion en panne ferait
    planter tout le pont, y compris les autres qui fonctionnent (demande explicite du 14/09 :
    plusieurs companions actifs en parallèle, donc isolés les uns des autres). Trois modes
    possibles (voir CompagnonMeshtastic.connexion_type côté Django) : MQTT (broker tiers, ex:
    Gaulix, chiffrement fait maison), TCP ou SERIE (connexion locale directe à un vrai
    appareil, lib officielle `meshtastic`, pensé pour l'usage offline sans internet — SERIE
    pour un satellite avec le nœud branché en USB)."""
    executeurs_locaux = {"TCP": _executer_compagnon_tcp, "SERIE": _executer_compagnon_serie,
                         "BLE": _executer_compagnon_ble}
    executer = executeurs_locaux.get(compagnon.get("connexion_type"), _executer_compagnon_mqtt)
    dernier_rapport = None              # (motif, instant) du dernier état ERREUR rapporté
    while True:
        try:
            await executer(django, compagnon)
        except Exception as erreur:
            logger.exception("Échec du companion '%s' — nouvelle tentative dans %ds.", compagnon["nom"], RECONNECT_DELAY_SECONDS)
            # Le serveur doit savoir que la radio ou le broker est injoignable : sans ce rapport
            # la fiche restait sur son dernier état connu, « connectée » pendant toute la panne.
            # Redit quand le motif change, et sinon au rythme du battement.
            motif = motif_d_echec(erreur)
            if (dernier_rapport is None or dernier_rapport[0] != motif
                    or time.monotonic() - dernier_rapport[1] >= BATTEMENT_INTERVALLE_S):
                try:
                    await django.rapporter_etat(compagnon["id"], "ERREUR", erreur=motif)
                    dernier_rapport = (motif, time.monotonic())
                except Exception as erreur_rapport:
                    logger.warning("État ERREUR de '%s' non rapporté au serveur (%s).",
                                   compagnon["nom"], type(erreur_rapport).__name__)
        await asyncio.sleep(RECONNECT_DELAY_SECONDS)


def motif_d_echec(erreur):
    """Le motif lisible d'un échec de companion (les erreurs d'un groupe de tâches sont dépliées)."""
    while isinstance(erreur, BaseExceptionGroup) and erreur.exceptions:
        erreur = erreur.exceptions[0]
    return (str(erreur) or type(erreur).__name__)[:500]


async def boucle_battement_mqtt(django, compagnon, mqtt_client):
    """Tant que le broker est joint, redit « CONNECTE » au serveur à chaque intervalle : sans
    cela l'état n'était rapporté qu'aux changements, et rien ne distinguait un pont vivant d'un
    pont figé."""
    while True:
        await asyncio.sleep(BATTEMENT_INTERVALLE_S)
        try:
            if mqtt_client.is_connected():
                await django.rapporter_etat(compagnon["id"], "CONNECTE")
        except Exception as erreur:
            logger.warning("Battement de '%s' non rapporté au serveur (%s).", compagnon.get("nom", "?"), type(erreur).__name__)


def _cle_publique_appareil_hex(iface):
    """Clé publique de l'APPAREIL, en hexadécimal, ou None.

    La lib la restitue telle qu'elle sort de `MessageToDict` : une chaîne base64, pas des
    octets. C'est cette clé — celle de l'appareil qui émet sur la radio, pas l'identité
    logicielle X25519 du companion — que les nœuds à administrer doivent porter dans
    `security.admin_key` (voir admin_meshtastic.py)."""
    try:
        brute = iface.getPublicKey()
    except Exception:
        logger.debug("Clé publique de l'appareil illisible.", exc_info=True)
        return None
    if not brute:
        return None
    if isinstance(brute, (bytes, bytearray)):
        octets = bytes(brute)
    else:
        try:
            octets = base64.b64decode(brute, validate=True)
        except Exception:
            logger.warning("Clé publique de l'appareil non décodable (%r).", brute)
            return None
    # Une clé X25519 fait 32 octets. Un appareil sans PKI (firmware ancien) n'en a pas du tout :
    # on ne rapporte rien plutôt qu'une valeur que l'exploitant recopierait pour rien.
    return octets.hex() if len(octets) == 32 else None


def _cle_base64_en_hex(valeur):
    """La lib rend les clés en base64 (sortie de MessageToDict). None si ce n'en est pas une."""
    if not valeur:
        return None
    try:
        octets = bytes(valeur) if isinstance(valeur, (bytes, bytearray)) else base64.b64decode(valeur, validate=True)
    except Exception:
        return None
    return octets.hex() if len(octets) == 32 else None


def contacts_depuis_appareil(iface, node_num_propre):
    """Le répertoire de l'APPAREIL, au format de synchroniser-contacts.

    En TCP, série et Bluetooth c'est l'appareil qui échange les clés, et il le fait bien ; mais
    jusqu'au 17/11/2026 le pont ne lisait jamais son répertoire. Le serveur ne connaissait donc
    ni les nœuds entendus par une radio locale, ni leurs clés, ni leurs positions."""
    contacts = []
    # Copie d'abord : la lib met ce dictionnaire à jour depuis son propre fil d'exécution.
    for noeud in list((getattr(iface, "nodes", None) or {}).values()):
        node_num = noeud.get("num")
        if not node_num or node_num == node_num_propre:
            continue
        user = noeud.get("user") or {}
        contact = {"node_num": node_num}
        if user.get("longName"):
            contact["long_name"] = user["longName"]
        if user.get("shortName"):
            contact["short_name"] = user["shortName"]
        if user.get("hwModel"):
            contact["hardware_model"] = str(user["hwModel"])[:40]
        cle = _cle_base64_en_hex(user.get("publicKey"))
        if cle:
            contact["public_key_hex"] = cle
        position = noeud.get("position") or {}
        if position.get("latitude") and position.get("longitude"):
            contact["latitude"] = position["latitude"]
            contact["longitude"] = position["longitude"]
            if noeud.get("lastHeard"):
                contact["dernier_advert"] = noeud["lastHeard"]
        contacts.append(contact)
    return contacts


def demander_identite_locale(iface, node_num):
    """Fait demander par l'appareil l'identité d'un nœud : notre NodeInfo, avec demande de
    réponse — ce que fait l'application officielle par « échanger les informations »."""
    moi = iface.getMyUser() or {}
    user = mesh_pb2.User(
        id=moi.get("id") or "", long_name=moi.get("longName") or "", short_name=moi.get("shortName") or "",
        is_licensed=bool(moi.get("isLicensed")),
    )
    # Recopiés tels quels : le destinataire remplace ce qu'il sait de nous par ce paquet, un
    # champ omis redeviendrait sa valeur par défaut chez lui.
    try:
        if moi.get("hwModel"):
            user.hw_model = mesh_pb2.HardwareModel.Value(moi["hwModel"])
        if moi.get("role"):
            roles = mesh_pb2.User.DESCRIPTOR.fields_by_name["role"].enum_type
            user.role = roles.values_by_name[moi["role"]].number
    except (ValueError, KeyError):
        logger.debug("Modèle ou rôle de l'appareil non repris (%r).", moi)
    cle = _cle_publique_appareil_hex(iface)
    if cle and not user.is_licensed:
        # Sans notre clé, un nœud qui la connaît déjà refuserait le paquet entier
        # (NodeDB::updateUser, « Public Key mismatch »).
        user.public_key = bytes.fromhex(cle)
    iface.sendData(
        user, destinationId=node_num, portNum=portnums_pb2.PortNum.NODEINFO_APP, wantResponse=True,
    )


async def boucle_cles_locale(django, compagnon, iface, node_num, libelle_connexion):
    """Remonte le répertoire de l'appareil au serveur, et fait demander les clés manquantes.

    Seules les fiches qui ont changé depuis le dernier envoi partent : un appareil connaît
    jusqu'à quelques centaines de nœuds, les réécrire tous à chaque tour ne servirait à rien."""
    annuaire = AnnuaireCles()
    envoyes = {}
    prochain_releve = 0
    while True:
        await asyncio.sleep(CLES_DEMANDE_CADENCE_S)
        try:
            if time.time() >= prochain_releve:
                prochain_releve = time.time() + CLES_ANNUAIRE_INTERVALLE_S
                contacts = contacts_depuis_appareil(iface, node_num["valeur"])
                changes = [c for c in contacts if envoyes.get(c["node_num"]) != c]
                if changes:
                    await django.synchroniser_contacts(compagnon["id"], changes)
                    envoyes.update({c["node_num"]: c for c in changes})
                    logger.info(
                        "[%s] Répertoire de l'appareil remonté : %d nœud(s), dont %d avec clé publique.",
                        compagnon["nom"], len(changes), sum(1 for c in changes if c.get("public_key_hex")),
                    )
                for contact in contacts:
                    annuaire.apprendre(contact["node_num"], contact.get("public_key_hex"))
                annuaire.charger(await django.annuaire_cles(compagnon["id"]))
            cible = annuaire.prochain_a_demander(seulement_sans_cle=True)
            if cible is not None:
                await asyncio.to_thread(demander_identite_locale, iface, cible)
                logger.info("[%s] Clé publique demandée à %08x par l'appareil (%s).",
                            compagnon["nom"], cible, libelle_connexion)
        except Exception:
            logger.exception("Échec du cycle d'échange des clés (%s, %s).", libelle_connexion, compagnon["nom"])


# Les événements de la bibliothèque Meshtastic (pubsub) sont communs à tout le processus : avec
# deux appareils dans le même pont (passerelle Windows, satellite à deux radios), chaque
# companion reçoit aussi ceux de l'autre. Chacun ne retient donc que ceux de SON interface.
# Pendant qu'une interface se construit, personne ne la connaît encore : les constructions se
# font une à la fois (verrou), et un événement venu d'une interface que nul ne s'est attribuée
# revient au companion en cours de construction. Une interface reste attribuée après sa
# fermeture, tant qu'elle existe : ses derniers événements (« liaison perdue ») arrivent en
# différé et ne doivent pas être pris pour ceux de la radio qu'un autre companion ouvre.
_VERROU_CONSTRUCTION = threading.Lock()
_INTERFACES_ATTRIBUEES = set()


def _attribuer_interface(interface):
    repere = id(interface)
    _INTERFACES_ATTRIBUEES.add(repere)
    try:
        weakref.finalize(interface, _INTERFACES_ATTRIBUEES.discard, repere)
    except TypeError:                   # objet sans référence faible : gardé attribué
        pass


def liaison_prete(iface):
    """Faux quand l'appareil n'est pas en état de recevoir un envoi : liaison signalée perdue, ou
    en cours de réouverture par la bibliothèque (qui avale alors ce qu'on lui confie)."""
    connectee = getattr(iface, "isConnected", None)
    if connectee is not None and not connectee.is_set():
        return False
    if getattr(iface, "socket", True) is None:      # TCP : entre la coupure et la réouverture
        return False
    return getattr(iface, "myInfo", True) is not None


async def _executer_compagnon_interface_locale(django, compagnon, construire_interface, libelle_connexion):
    """Factorise TCP et SERIE (voir les deux wrappers ci-dessous) : dans les deux cas un VRAI
    appareil est joint directement via la lib officielle `meshtastic` (TCPInterface ou
    SerialInterface, seule la construction diffère) — le firmware gère lui-même le PSK/PKI,
    comme le fait l'appli officielle en WiFi local ou en USB : aucun chiffrement fait maison
    ici, contrairement au mode MQTT.

    Envoi sur canal (demande utilisateur du 10/10, ex: diffuser une alerte sismique sur
    "Fr_EMCOM" aussi via ce companion local, pas seulement via le pont MQTT Gaulix) : voir
    boucle_envoi_canaux_locale ci-dessous -- limité aux canaux Django dont le NOM correspond à
    un canal DÉJÀ configuré en dur sur CET appareil physique (PSK posée manuellement via
    l'appli Meshtastic officielle, jamais par ce pont, contrairement au mode MQTT où
    CanalMeshtastic EST la source de vérité) : ce pont ne fait ici que retrouver l'index local
    du canal par son nom (iface.localNode.getChannelByName) pour y envoyer, jamais créer/
    reconfigurer un canal sur l'appareil lui-même."""
    from pubsub import pub

    boucle = asyncio.get_running_loop()
    file_a_planifier = asyncio.Queue()
    node_num = {"valeur": compagnon["node_num"]}
    # Nom (minuscules) -> identifiant des canaux Django que cet appareil sert, tenu à jour par
    # boucle_envoi_canaux_locale. Sert à rattacher un message de canal REÇU : jusqu'au
    # 15/11/2026 il était envoyé avec `canal: None`, que le serveur refuse (400) — tous les
    # messages de canal entendus par un appareil TCP ou série étaient perdus en silence.
    canaux_par_nom = {}
    # 19/11/2026 : jusqu'ici, un appareil branché en direct ne rapportait QUE les messages texte.
    # Sa télémétrie (et celle des nœuds qu'il entend), les sauts et les types de paquets nourrissent
    # désormais le tableau radio, comme pour une passerelle MQTT.
    tampon_telemetrie = TamponTelemetrie()
    tampon_contacts = TamponContacts()

    def _observer(packet):
        decoded = packet.get("decoded") or {}
        portnum = decoded.get("portnum") or "CHIFFRE_CANAL_INCONNU"
        tampon_telemetrie.compter(portnum)
        expediteur = packet.get("from")
        if expediteur:
            debut, reste = packet.get("hopStart"), packet.get("hopLimit")
            tampon_contacts.maj_reception(expediteur, (debut - reste) if debut and reste is not None else None)
        if portnum == "TELEMETRY_APP" and isinstance(decoded.get("payload"), (bytes, bytearray)):
            tampon_telemetrie.mesurer(mesure_telemetrie(
                expediteur, telemetry_pb2.Telemetry.FromString(bytes(decoded["payload"]))))

    def _canal_django_du_paquet(packet, interface):
        try:
            canal_local = interface.localNode.getChannelByChannelIndex(packet.get("channel", 0) or 0)
            nom = (canal_local.settings.name or "") if canal_local is not None else ""
        except Exception:
            nom = ""
        return canaux_par_nom.get(nom.lower()) if nom else None

    # 04/12/2026 : une liaison perdue (radio redemarree, proxy relance) n'etait jamais rouverte --
    # les boucles continuaient sur l'interface morte (« Timed out waiting for connection
    # completion » toutes les 45 s, toute la matinee). Desormais la perte arrete ce companion,
    # et la supervision (_executer_compagnon) le relance avec une interface neuve.
    liaison_perdue = asyncio.Event()
    courante = {"iface": None, "en_construction": False}

    def est_la_mienne(interface):
        """Vrai si l'événement vient de l'appareil de CE companion (pubsub est global)."""
        if courante["iface"] is not None:
            return interface is courante["iface"]
        return courante["en_construction"] and id(interface) not in _INTERFACES_ATTRIBUEES

    def on_receive(packet, interface):
        if not est_la_mienne(interface):
            return
        try:
            try:
                _observer(packet)
            except Exception:
                logger.debug("Paquet non mesuré (%s).", compagnon["nom"], exc_info=True)
            decoded = packet.get("decoded") or {}
            if decoded.get("portnum") != "TEXT_MESSAGE_APP":
                return
            texte = decoded.get("text")
            if texte is None:
                return
            expediteur = packet.get("from")
            destinataire = packet.get("to", BROADCAST_NUM)
            # Identité radio du paquet : gardée avec le message tant qu'il attend le serveur.
            en_plus = {"reception": "APPAREIL"}
            if expediteur and packet.get("id"):
                en_plus["cle"] = f"{expediteur:08x}:{packet['id']:08x}"
            if destinataire == node_num["valeur"]:
                coro = django.logger_dm_entrant(compagnon["id"], None, expediteur, texte, **en_plus)
            elif destinataire == BROADCAST_NUM:
                canal_id = _canal_django_du_paquet(packet, interface)
                if canal_id is None:
                    # Canal inconnu d'Assista-Crise (ou canal primaire sans nom) : rien à
                    # enregistrer, et surtout pas un POST voué au refus.
                    logger.debug("Message de canal ignoré : canal local inconnu du central.")
                    return
                coro = django.logger_canal_entrant(canal_id, expediteur, texte, **en_plus)
            else:
                return
            boucle.call_soon_threadsafe(file_a_planifier.put_nowait, coro)
        except Exception:
            logger.exception("Échec de traitement d'un paquet %s entrant (%s).", libelle_connexion, compagnon["nom"])

    def on_connection(interface, topic=None):
        if not est_la_mienne(interface):
            return
        if interface.myInfo is not None:
            node_num["valeur"] = interface.myInfo.my_node_num
        boucle.call_soon_threadsafe(file_a_planifier.put_nowait, django.rapporter_etat(compagnon["id"], "CONNECTE"))
        # Rapportée à chaque connexion, pas une seule fois : l'appareil branché sur ce companion
        # peut être remplacé (panne, échange de matériel), et une clé périmée affichée sur la
        # page d'administration enverrait l'exploitant autoriser la mauvaise clé sur ses nœuds.
        cle = _cle_publique_appareil_hex(interface)
        if cle:
            boucle.call_soon_threadsafe(
                file_a_planifier.put_nowait,
                django.rapporter_cle_publique_appareil(compagnon["id"], cle),
            )

    def on_lost(interface):
        if not est_la_mienne(interface):
            return                                     # autre companion (pubsub est global)
        # L'état DECONNECTE est rapporté à la sortie de cette fonction, une fois les boucles
        # arrêtées : déposé ici dans la file, il était annulé avec elles avant d'être parti.
        boucle.call_soon_threadsafe(liaison_perdue.set)

    def construire():
        """Ouvre la liaison ; hors de la boucle asyncio, la bibliothèque attend l'appareil
        jusqu'à trente secondes. Une construction à la fois dans le processus."""
        with _VERROU_CONSTRUCTION:
            courante["en_construction"] = True
            try:
                nouvelle = construire_interface()
                _attribuer_interface(nouvelle)
                courante["iface"] = nouvelle
                return nouvelle
            finally:
                courante["en_construction"] = False

    def fermer(interface):
        try:
            interface.close()
        except Exception:
            logger.debug("Fermeture de l'interface %s (%s).", libelle_connexion, compagnon["nom"], exc_info=True)

    def desabonner():
        pub.unsubscribe(on_receive, "meshtastic.receive")
        pub.unsubscribe(on_connection, "meshtastic.connection.established")
        pub.unsubscribe(on_lost, "meshtastic.connection.lost")

    pub.subscribe(on_receive, "meshtastic.receive")
    pub.subscribe(on_connection, "meshtastic.connection.established")
    pub.subscribe(on_lost, "meshtastic.connection.lost")

    construction = asyncio.ensure_future(asyncio.to_thread(construire))
    try:
        iface = await asyncio.shield(construction)
    except asyncio.CancelledError:
        # Companion arrêté pendant l'ouverture : l'interface, si elle finit par s'ouvrir, est
        # refermée aussitôt — sinon elle garderait la radio pour elle.
        construction.add_done_callback(
            lambda fut: fermer(fut.result()) if not fut.cancelled() and fut.exception() is None else None)
        desabonner()
        raise
    except BaseException:
        desabonner()
        raise

    async def surveiller_liaison():
        """Arrête ce companion quand la liaison est perdue : signalée par la bibliothèque, ou
        rouverte par elle sans que l'appareil ait rendu sa configuration (elle ne le dit pas)."""
        sans_config_depuis = None
        while not liaison_perdue.is_set():
            try:
                await asyncio.wait_for(liaison_perdue.wait(), timeout=LIAISON_VERIFICATION_S)
            except asyncio.TimeoutError:
                pass
            if liaison_prete(iface):
                sans_config_depuis = None
                continue
            sans_config_depuis = sans_config_depuis or time.monotonic()
            if time.monotonic() - sans_config_depuis >= LIAISON_SANS_CONFIG_MAX_S:
                break
        raise ConnectionError(f"Liaison {libelle_connexion} perdue avec {compagnon['nom']}.")

    async def boucle_battement():
        while True:
            await asyncio.sleep(BATTEMENT_INTERVALLE_S)
            try:
                if liaison_prete(iface):
                    await django.rapporter_etat(compagnon["id"], "CONNECTE")
            except Exception as erreur:
                logger.warning("Battement de '%s' non rapporté au serveur (%s).", compagnon["nom"], type(erreur).__name__)

    def envoyer_texte(texte, **destination):
        """Confie un texte à l'appareil ; hors de la boucle asyncio (appel bloquant)."""
        if liaison_perdue.is_set() or not liaison_prete(iface):
            raise EnvoiDiffere(f"liaison {libelle_connexion} en cours de réouverture")
        iface.sendText(texte, **destination)

    async def boucle_envoi_dm():
        async def emettre(message):
            if message.get("contact_node_num") is None:
                raise MessageInemettable("Destinataire inconnu (pas de numéro de nœud).")
            # Un texte trop long pour un paquet part en plusieurs : la radio le refuserait entier.
            for texte in decouper_texte(message["contenu"]):
                await asyncio.to_thread(envoyer_texte, texte, destinationId=message["contact_node_num"])

        while True:
            try:
                for message in await django.dm_a_envoyer(compagnon["id"]):
                    if not await emettre_et_marquer(emettre, django.marquer_dm, "dm", message):
                        break
            except Exception:
                logger.exception("Échec du cycle d'envoi des DM (%s, %s).", libelle_connexion, compagnon["nom"])
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

    async def boucle_envoi_canaux_locale():
        """Un canal Django sans correspondance locale (getChannelByName renvoie None) est
        silencieusement ignoré à chaque passage -- pas une erreur, juste un canal que CET
        appareil ne sert pas physiquement (ex: Fr_Tech/Fr_BlaBla, réservés au mode MQTT chez
        Gaulix, jamais configurés sur ce companion local)."""
        while True:
            try:
                canaux_distants = await django.canaux_avec_cle(compagnon["id"])
                canaux_par_nom.clear()
                canaux_par_nom.update({c["nom"].lower(): c["id"] for c in canaux_distants})
                # Seulement les canaux que CET appareil sert : une passerelle isolée note la
                # diffusion dès la prise, demander un canal qu'on ne peut pas émettre le perdrait.
                servis = {}
                for canal in canaux_distants:
                    canal_local = iface.localNode.getChannelByName(canal["nom"])
                    if canal_local is not None:
                        servis[str(canal["id"])] = (canal, canal_local)
                async def emettre(message):
                    canal, canal_local = servis[message["canal"]]
                    await asyncio.to_thread(envoyer_texte, message["contenu"], channelIndex=canal_local.index)
                    logger.info(
                        "Message de canal '%s' envoyé en %s (index local %d, %s).",
                        canal["nom"], libelle_connexion, canal_local.index, compagnon["nom"],
                    )

                for message in await django.canaux_a_envoyer(list(servis), compagnon["id"]):
                    if message.get("canal") not in servis:
                        continue
                    if not await emettre_et_marquer(emettre, django.marquer_message_canal, "canal", message):
                        break
            except Exception:
                logger.exception("Échec du cycle d'envoi de canal (%s, %s).", libelle_connexion, compagnon["nom"])
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

    async def boucle_taches_admin():
        """Administration à distance (voir admin_meshtastic.py).

        Les tâches sont exécutées UNE PAR UNE, et dans un thread : la lib officielle est
        bloquante, et une opération d'administration attend une réponse radio qui met plusieurs
        secondes à plusieurs minutes. La lancer dans la boucle asyncio gèlerait l'envoi des
        messages pendant tout ce temps.

        Un échec est rapporté puis oublié : c'est Django qui décide de réessayer ou d'abandonner
        (TacheAdminMeshtasticViewSet.rapporter), parce que lui seul compte les tentatives."""
        while True:
            try:
                for tache in await django.taches_admin_a_prendre(compagnon["id"]):
                    try:
                        reponse, configuration = await asyncio.to_thread(
                            admin_meshtastic.executer, iface, tache,
                        )
                    except admin_meshtastic.ErreurAdmin as erreur:
                        # Échec attendu et explicable (nœud injoignable, clé non autorisée...) :
                        # le message part tel quel vers l'interface, il est fait pour être lu.
                        logger.warning(
                            "Tâche d'administration %s (%s) en échec : %s",
                            tache["id"], tache["type_tache"], erreur,
                        )
                        await django.rapporter_tache_admin(tache["id"], False, erreur=str(erreur))
                    except Exception as erreur:
                        logger.exception("Tâche d'administration %s : erreur interne.", tache["id"])
                        await django.rapporter_tache_admin(
                            tache["id"], False, erreur=f"Erreur interne du pont : {erreur}",
                        )
                    else:
                        await django.rapporter_tache_admin(
                            tache["id"], True, reponse=reponse, configuration=configuration,
                        )
                        logger.info(
                            "Tâche d'administration %s (%s) terminée.", tache["id"], tache["type_tache"],
                        )
            except Exception:
                logger.exception(
                    "Échec du cycle des tâches d'administration (%s, %s).", libelle_connexion, compagnon["nom"],
                )
            await asyncio.sleep(TACHES_ADMIN_POLL_INTERVAL_SECONDS)

    try:
        # TaskGroup et non gather : si la liaison tombe, toutes les boucles s'arretent ensemble
        # (gather laisserait les autres tourner sur l'interface fermee).
        async with asyncio.TaskGroup() as groupe:
            for coro in (
                surveiller_liaison(),
                boucle_battement(),
                boucle_execution_planifiee(file_a_planifier),
                boucle_envoi_dm(),
                boucle_envoi_canaux_locale(),
                boucle_taches_admin(),
                boucle_cles_locale(django, compagnon, iface, node_num, libelle_connexion),
                boucle_flush_telemetrie(django, compagnon["id"], tampon_telemetrie, compagnon.get("nom", "?")),
                boucle_flush_contacts(django, compagnon["id"], tampon_contacts, compagnon.get("nom", "?")),
            ):
                groupe.create_task(coro)
    finally:
        desabonner()
        fermer(iface)
        # Après l'arrêt des boucles, pour que le rapport parte vraiment. Le motif précis de
        # l'arrêt est redit en ERREUR par demarrer_pour_compagnon.
        try:
            await asyncio.wait_for(django.rapporter_etat(compagnon["id"], "DECONNECTE"), 20)
        except Exception as erreur:
            logger.warning("État DECONNECTE de '%s' non rapporté au serveur (%s).", compagnon["nom"], type(erreur).__name__)


async def _executer_compagnon_tcp(django, compagnon):
    from meshtastic.tcp_interface import TCPInterface

    logger.info("Companion Meshtastic '%s' — connexion TCP locale à %s:%s...", compagnon["nom"], compagnon["tcp_host"], compagnon["tcp_port"])
    await _executer_compagnon_interface_locale(
        django, compagnon,
        construire_interface=lambda: TCPInterface(hostname=compagnon["tcp_host"], portNumber=compagnon["tcp_port"]),
        libelle_connexion="TCP",
    )


async def _executer_compagnon_serie(django, compagnon):
    """Appareil branché en USB directement sur l'hôte du pont — cas d'un satellite Raspberry
    Pi (voir satellite/docker-compose.yml). Même principe que TCP, voir
    _executer_compagnon_interface_locale."""
    from meshtastic.serial_interface import SerialInterface

    logger.info("Companion Meshtastic '%s' — connexion série locale à %s...", compagnon["nom"], compagnon["serie_device"])
    await _executer_compagnon_interface_locale(
        django, compagnon,
        construire_interface=lambda: SerialInterface(devPath=compagnon["serie_device"]),
        libelle_connexion="série",
    )


async def _executer_compagnon_ble(django, compagnon):
    """Appareil joint en Bluetooth par la machine du pont — cas de la passerelle Windows
    (15/11/2026). Même principe que TCP et série : la lib officielle parle à un vrai appareil,
    qui chiffre lui-même."""
    from meshtastic.ble_interface import BLEInterface

    logger.info("Companion Meshtastic '%s' — connexion Bluetooth à %s...", compagnon["nom"], compagnon.get("ble_adresse"))
    await _executer_compagnon_interface_locale(
        django, compagnon,
        construire_interface=lambda: BLEInterface(address=compagnon.get("ble_adresse")),
        libelle_connexion="Bluetooth",
    )


async def _executer_compagnon_mqtt(django, compagnon):
    cle_privee_hex = compagnon["x25519_private_key_hex"]
    logger.info(
        "Companion Meshtastic '%s' (node_num=%08x, broker %s:%s, clé publique X25519 %s...).",
        compagnon["nom"], compagnon["node_num"], compagnon["broker_host"], compagnon["broker_port"],
        compagnon["x25519_public_key_hex"][:12],
    )

    registre = RegistreCanaux()
    registre.mettre_a_jour(await django.canaux_avec_cle(compagnon["id"]))
    tampon = TamponContacts()
    tampon_liaisons = TamponLiaisons()
    tampon_telemetrie = TamponTelemetrie()

    boucle = asyncio.get_running_loop()
    file_a_planifier = asyncio.Queue()

    echange = EchangeCles(compagnon, registre, compagnon["x25519_public_key_hex"])
    mqtt_client, compteurs = demarrer_mqtt(
        compagnon, registre, tampon, tampon_liaisons, django, boucle, file_a_planifier, cle_privee_hex,
        echange=echange, tampon_telemetrie=tampon_telemetrie, connecter=False,
    )
    echange.publier = lambda canal_nom, paquet: _publier_paquet(
        mqtt_client, compagnon, canal_nom, registre.get(canal_nom), paquet,
    )

    try:
        # Hors de la boucle asyncio : la connexion est bloquante, et un broker qui ne répond pas
        # ne doit pas geler les autres companions du pont.
        await asyncio.to_thread(connecter_mqtt, mqtt_client, compagnon)
        await asyncio.gather(
            boucle_battement_mqtt(django, compagnon, mqtt_client),
            boucle_execution_planifiee(file_a_planifier),
            boucle_rafraichissement_canaux(django, registre, compagnon["id"]),
            boucle_flush_contacts(django, compagnon["id"], tampon, compagnon.get("nom", "?")),
            boucle_flush_liaisons(django, compagnon["id"], tampon_liaisons, compagnon.get("nom", "?")),
            boucle_flush_telemetrie(django, compagnon["id"], tampon_telemetrie, compagnon.get("nom", "?")),
            boucle_statistiques_reception(
                compteurs, compagnon.get("nom", "?"),
                f"{compagnon['topic_racine']}/2/e/#",
            ),
            boucle_envoi_dm(mqtt_client, compagnon, registre, django, cle_privee_hex),
            boucle_envoi_canaux(mqtt_client, compagnon, registre, django),
            boucle_annonce_position(mqtt_client, compagnon, registre),
            boucle_annonce_identite(mqtt_client, compagnon, registre, compagnon["x25519_public_key_hex"]),
            echange.boucle(django),
            echange.boucle_relais_positions(django),
        )
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()


async def boucle_reconciliation_compagnons(django, taches):
    """Repolle périodiquement /compagnons-meshtastic/actifs-avec-identifiants/ et
    démarre/arrête une tâche par broker en fonction des changements faits en admin (ajout,
    suppression, désactivation, modification broker/canal/PSK/mot de passe) — sans jamais
    toucher aux brokers non concernés par le changement (demande explicite du 14/09 : ajouter
    un broker doit se connecter tout seul, pas nécessiter de redémarrage manuel du pont).

    `taches` : dict compagnon_id -> (asyncio.Task, config au moment du dernier (re)démarrage) —
    permet de détecter une modification (la config actuelle diffère de celle en cours
    d'exécution) sans dépendre d'un état "modifié le" côté Django."""
    while True:
        try:
            compagnons = await django.compagnons_actifs()
            actifs_par_id = {c["id"]: c for c in compagnons}

            for compagnon_id in list(taches):
                if compagnon_id not in actifs_par_id:
                    logger.info("Companion %s désactivé/supprimé — arrêt de sa connexion MQTT.", compagnon_id)
                    tache, _ = taches.pop(compagnon_id)
                    tache.cancel()

            for compagnon_id, compagnon in actifs_par_id.items():
                tache_existante = taches.get(compagnon_id)
                if tache_existante is not None:
                    if tache_existante[1] == compagnon:
                        continue  # Rien n'a changé depuis le dernier (re)démarrage.
                    logger.info("Companion '%s' modifié — reconnexion.", compagnon["nom"])
                    tache_existante[0].cancel()
                    try:
                        await tache_existante[0]
                    except asyncio.CancelledError:
                        pass
                else:
                    logger.info("Nouveau companion actif détecté : '%s'.", compagnon["nom"])
                taches[compagnon_id] = (asyncio.create_task(demarrer_pour_compagnon(django, compagnon)), compagnon)
        except Exception:
            logger.exception("Échec de la reconciliation des companions actifs.")
        await asyncio.sleep(COMPAGNONS_REFRESH_INTERVAL_SECONDS)


async def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

    url_locale = await resoudre_url_locale()
    django = DjangoClient(
        DJANGO_API_URL, DJANGO_EMAIL, DJANGO_PASSWORD,
        local_url=url_locale, local_email=LOCAL_BRIDGE_EMAIL, local_password=LOCAL_BRIDGE_PASSWORD,
        fichier_entrants=stockage_local.chemin_local("entrants-meshtastic.jsonl"),
    )
    # Pour toute la vie du pont, pas par companion : un message entendu juste avant la coupure
    # d'un broker ou d'un appareil doit encore pouvoir être remis au serveur.
    taches_de_fond = [
        asyncio.create_task(django.entrants.boucle()),
        asyncio.create_task(stockage_local.boucle_signe_de_vie("meshtastic")),
    ]
    try:
        await boucle_reconciliation_compagnons(django, {})
    finally:
        for tache in taches_de_fond:
            tache.cancel()


if __name__ == "__main__":
    asyncio.run(main())
