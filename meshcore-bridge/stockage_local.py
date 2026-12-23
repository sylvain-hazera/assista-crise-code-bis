"""Ce que le pont garde sur son disque : la file des messages radio entendus, tant que le
serveur ne les a pas acceptés, et son signe de vie.

Règle : un message entendu sur la radio n'est jamais abandonné parce que le serveur ne répond
pas (redéploiement, coupure réseau, jeton refusé). Il est écrit dans un fichier AVANT le premier
essai de remise, rejoué jusqu'à ce que le serveur l'accepte, et retrouvé au redémarrage du pont.
Celui qui a parlé sur la radio n'a aucun moyen de savoir que personne ne l'a lu.

Le même fichier existe dans `meshcore-bridge/` et `meshtastic-bridge/` (deux images séparées) :
toute modification se reporte dans l'autre.

Fichier : un journal JSON, une ligne par dépôt et une ligne par retrait, réécrit quand il ne
contient plus que des retraits. Il porte le texte des messages en clair, le temps qu'ils
attendent : dossier réservé au compte du pont (0700), fichier en 0600, vidé dès la remise.

Réglages (variables d'environnement, toutes facultatives) :
  - PONT_DOSSIER_LOCAL : dossier du journal et du signe de vie. Par défaut un sous-dossier du
    dossier temporaire. Pour que la file survive à la RECRÉATION du conteneur (redéploiement du
    pont lui-même), y monter un volume ;
  - PONT_FILE_PLAFOND : nombre de messages gardés au plus (5000) ; au-delà les plus anciens tombent ;
  - PONT_FILE_AGE_MAX_S : âge au-delà duquel un message jamais accepté est abandonné (7 jours ;
    0 = jamais).
"""

import asyncio
import datetime
import json
import logging
import os
import re
import tempfile
import threading
import time
import uuid

import httpx

logger = logging.getLogger("pont-stockage")

DOSSIER = os.environ.get("PONT_DOSSIER_LOCAL") or os.path.join(tempfile.gettempdir(), "assista-crise-pont")
PLAFOND = int(os.environ.get("PONT_FILE_PLAFOND", "5000"))
AGE_MAX_S = int(os.environ.get("PONT_FILE_AGE_MAX_S", str(7 * 24 * 3600)))
#: Retraits tolérés dans le journal avant de le réécrire sans eux.
RETRAITS_AVANT_REECRITURE = 500


def nom_de_fichier(nom):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(nom or "").strip()).strip("-") or "pont"


def chemin_local(nom, dossier=None):
    return os.path.join(dossier or DOSSIER, nom)


def _ouvrir_dossier(dossier):
    os.makedirs(dossier, mode=0o700, exist_ok=True)


class FileEntrants:
    """Les messages entendus qui attendent le serveur, dans l'ordre d'arrivée.

    Sûre entre fils d'exécution : le dépôt se fait depuis le fil de la radio (MQTT, bibliothèque
    Meshtastic), le retrait depuis la boucle asyncio. Si le fichier ne peut pas être écrit
    (disque plein, dossier en lecture seule), la file continue en mémoire et le dit."""

    def __init__(self, chemin=None, plafond=None, age_max_s=None, horloge=time.time):
        self.chemin = chemin
        self.plafond = PLAFOND if plafond is None else plafond
        self.age_max_s = AGE_MAX_S if age_max_s is None else age_max_s
        self.horloge = horloge
        self._verrou = threading.Lock()
        self._entrees = {}              # id -> entrée, dans l'ordre de dépôt
        self._cles = set()              # clés radio des messages en attente
        self._retraits_ecrits = 0
        self._fichier_muet = False      # l'échec d'écriture n'est journalisé qu'une fois
        if chemin:
            self._charger()

    # ── lecture ────────────────────────────────────────────────────────────────────────────
    def __len__(self):
        return len(self._entrees)

    def en_attente(self):
        with self._verrou:
            return list(self._entrees.values())

    def attend(self, cle):
        """Vrai si un message de cette identité radio attend déjà sa remise."""
        return bool(cle) and cle in self._cles

    # ── écriture ───────────────────────────────────────────────────────────────────────────
    def deposer(self, chemin_api, corps, cle=None):
        """Garde un message entendu. Rend l'entrée, ou None si un message de même identité
        radio (`cle`) attend déjà : c'est sa copie par un autre relais."""
        with self._verrou:
            if cle and cle in self._cles:
                return None
            entree = {"id": uuid.uuid4().hex, "chemin": chemin_api, "corps": corps,
                      "cle": cle or None, "recu_a": self.horloge()}
            self._entrees[entree["id"]] = entree
            if cle:
                self._cles.add(cle)
            self._ecrire_ligne(entree, durable=True)
            self._borner()
            return entree

    def retirer(self, entree_id):
        with self._verrou:
            self._oublier(entree_id)

    def perimees(self):
        """Retire et rend les entrées trop anciennes pour être encore remises."""
        if not self.age_max_s:
            return []
        limite = self.horloge() - self.age_max_s
        with self._verrou:
            vieilles = [e for e in self._entrees.values() if e["recu_a"] < limite]
            for entree in vieilles:
                self._oublier(entree["id"])
        return vieilles

    # ── interne (verrou tenu) ──────────────────────────────────────────────────────────────
    def _oublier(self, entree_id):
        entree = self._entrees.pop(entree_id, None)
        if entree is None:
            return
        if entree.get("cle"):
            self._cles.discard(entree["cle"])
        if not self._entrees:
            self._reecrire()            # file vide : plus aucun texte ne reste sur le disque
            return
        self._ecrire_ligne({"retire": entree_id})
        self._retraits_ecrits += 1
        if self._retraits_ecrits >= RETRAITS_AVANT_REECRITURE:
            self._reecrire()

    def _borner(self):
        while self.plafond and len(self._entrees) > self.plafond:
            plus_ancienne = next(iter(self._entrees))
            logger.error("File des messages entendus pleine (%d) : le plus ancien, entendu il y a "
                         "%d s, est abandonné.", self.plafond,
                         self.horloge() - self._entrees[plus_ancienne]["recu_a"])
            self._oublier(plus_ancienne)

    def _ecrire_ligne(self, objet, durable=False):
        if not self.chemin:
            return
        try:
            _ouvrir_dossier(os.path.dirname(self.chemin))
            descripteur = os.open(self.chemin, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(descripteur, (json.dumps(objet, ensure_ascii=False) + "\n").encode("utf-8"))
                if durable:
                    os.fsync(descripteur)
            finally:
                os.close(descripteur)
            self._fichier_muet = False
        except OSError as erreur:
            self._signaler_fichier(erreur)

    def _reecrire(self):
        """Remplace le journal par les seules entrées en attente (fichier vide s'il n'y en a pas)."""
        self._retraits_ecrits = 0
        if not self.chemin:
            return
        provisoire = self.chemin + ".tmp"
        try:
            _ouvrir_dossier(os.path.dirname(self.chemin))
            descripteur = os.open(provisoire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                for entree in self._entrees.values():
                    os.write(descripteur, (json.dumps(entree, ensure_ascii=False) + "\n").encode("utf-8"))
                os.fsync(descripteur)
            finally:
                os.close(descripteur)
            os.replace(provisoire, self.chemin)
            self._fichier_muet = False
        except OSError as erreur:
            self._signaler_fichier(erreur)

    def _signaler_fichier(self, erreur):
        if not self._fichier_muet:
            logger.error("Journal des messages entendus non écrit (%s : %s) : la file continue en "
                         "mémoire, elle ne survivrait pas à un arrêt du pont.", self.chemin, erreur)
        self._fichier_muet = True

    def _charger(self):
        try:
            with open(self.chemin, encoding="utf-8") as journal:
                lignes = journal.readlines()
        except FileNotFoundError:
            return
        except OSError as erreur:
            self._signaler_fichier(erreur)
            return
        for ligne in lignes:
            try:
                objet = json.loads(ligne)
            except ValueError:
                continue                # dernière ligne coupée par un arrêt brutal
            if not isinstance(objet, dict):
                continue
            if "retire" in objet:
                self._entrees.pop(objet["retire"], None)
            elif objet.get("id") and objet.get("chemin") and isinstance(objet.get("corps"), dict):
                objet.setdefault("recu_a", self.horloge())
                self._entrees[objet["id"]] = objet
        self._cles = {e["cle"] for e in self._entrees.values() if e.get("cle")}
        with self._verrou:
            self._reecrire()
        if self._entrees:
            logger.warning("%d message(s) radio entendu(s) avant l'arrêt du pont attendent encore le "
                           "serveur : ils vont lui être remis.", len(self._entrees))


#: Issues d'un essai de remise.
REMIS, ABANDONNE, GARDE, INJOIGNABLE = "remis", "abandonne", "garde", "injoignable"

#: Le serveur a lu le message et n'en veut pas : le renvoyer tel quel donnerait la même réponse.
#: Ni 404 ni 405 : c'est ce que peut répondre un frontal mal aiguillé pendant un redéploiement.
STATUTS_REFUS = frozenset({400, 409, 410, 413, 415, 422})
#: Le serveur (ou ce qui est devant lui) n'est pas en état de répondre : inutile d'essayer la
#: suite de la file maintenant.
STATUTS_INDISPONIBLE = frozenset({401, 408, 425, 429, 502, 503, 504})

DELAI_REJEU_MIN_S = 5
DELAI_REJEU_MAX_S = 60
#: Un message que le serveur n'accepte pas sans le refuser (403, 500...) est représenté après une
#: minute, puis de plus en plus rarement : il ne retient pas ceux qui le suivent.
DELAI_REPRESENTATION_MIN_S = 60
DELAI_REPRESENTATION_MAX_S = 900
#: Autant de messages de suite non acceptés : c'est le serveur (ou le compte du pont) qui ne va
#: pas, pas les messages ; le passage s'arrête là.
NON_ACCEPTES_DE_SUITE = 3


def date_iso(instant):
    return datetime.datetime.fromtimestamp(instant, datetime.timezone.utc).isoformat(timespec="seconds")


class Remise:
    """Remet au serveur les messages de la file, dans l'ordre, et recommence tant qu'il en reste.

    `poster(chemin, corps)` : coroutine qui envoie un message et lève en cas d'échec (erreurs
    httpx). `est_central()` : faux quand le pont d'un satellite parle à sa base locale ; un refus
    de celle-ci n'abandonne pas le message, le central peut l'accepter au retour du réseau.

    Chaque envoi porte deux champs de plus que le message : `cle_pont` (la même à chaque nouvel
    essai, pour que le serveur reconnaisse un message déjà enregistré dont la réponse s'est
    perdue) et `entendu_le` (l'heure où la radio l'a entendu, qui n'est pas celle de la remise)."""

    def __init__(self, file, poster, est_central=lambda: True, horloge=time.monotonic):
        self.file = file
        self.poster = poster
        self.est_central = est_central
        self.horloge = horloge
        self.delai = DELAI_REJEU_MIN_S
        self._pas_avant = 0.0           # après un échec : pas de nouvel essai avant cet instant
        self._reports = {}              # id -> (essais, instant) des messages à représenter plus tard
        self._verrou = None             # créé dans la boucle asyncio, au premier vidage

    def confier(self, chemin_api, corps, cle=None):
        """Garde le message (tout de suite, quel que soit le fil appelant) et rend la coroutine
        du premier essai de remise, à attendre ou à planifier dans la boucle asyncio. Cette
        coroutine ne lève pas : un échec laisse le message dans la file, que `boucle` rejoue."""
        self.file.deposer(chemin_api, corps, cle)
        return self.vider(des_que_possible=True)

    def attend(self, cle):
        return self.file.attend(cle)

    async def vider(self, des_que_possible=False):
        """Un passage sur la file. Vrai si elle a pu être parcourue, faux si le serveur ne répond
        pas (ou si un autre passage est en cours, qui prendra aussi les derniers arrivés)."""
        if self._verrou is None:
            self._verrou = asyncio.Lock()
        if self._verrou.locked():
            return False
        if des_que_possible and self.horloge() < self._pas_avant:
            return False                # serveur en panne à l'instant : la boucle de rejeu s'en charge
        async with self._verrou:
            for perimee in self.file.perimees():
                logger.error("Message radio entendu le %s jamais accepté par le serveur : abandonné "
                             "(trop ancien).", date_iso(perimee["recu_a"]))
            essayes, non_acceptes = set(), 0
            while True:
                lot = [e for e in self.file.en_attente() if e["id"] not in essayes]
                if not lot:
                    break
                for entree in lot:
                    essayes.add(entree["id"])
                    if self.horloge() < self._reports.get(entree["id"], (0, 0.0))[1]:
                        continue        # déjà présenté il y a peu, sans succès
                    issue = await self._remettre(entree)
                    if issue == GARDE:
                        essais = self._reports.get(entree["id"], (0, 0.0))[0] + 1
                        attente = min(DELAI_REPRESENTATION_MIN_S * essais, DELAI_REPRESENTATION_MAX_S)
                        self._reports[entree["id"]] = (essais, self.horloge() + attente)
                        non_acceptes += 1
                    else:
                        self._reports.pop(entree["id"], None)
                        non_acceptes = 0
                    if issue == INJOIGNABLE or non_acceptes >= NON_ACCEPTES_DE_SUITE:
                        self._pas_avant = self.horloge() + self.delai
                        self.delai = min(self.delai * 2, DELAI_REJEU_MAX_S)
                        return False
            self.delai = DELAI_REJEU_MIN_S
            self._pas_avant = 0.0
            if not len(self.file):
                self._reports.clear()
            return True

    async def _remettre(self, entree):
        corps = dict(entree["corps"])
        corps["cle_pont"] = entree.get("cle") or entree["id"]
        corps["entendu_le"] = date_iso(entree["recu_a"])
        central = self.est_central()
        try:
            await self.poster(entree["chemin"], corps)
        except httpx.HTTPStatusError as erreur:
            statut = erreur.response.status_code
            a_l_ouverture_de_session = erreur.request.url.path.rstrip("/").endswith("/token")
            if a_l_ouverture_de_session or statut in STATUTS_INDISPONIBLE:
                logger.warning("Serveur indisponible (HTTP %s) : %d message(s) radio gardé(s), "
                               "nouvel essai dans %d s.", statut, len(self.file), self.delai)
                return INJOIGNABLE
            if statut in STATUTS_REFUS and central:
                logger.error("Message radio refusé par le serveur (HTTP %s, %s, %d caractères) : "
                             "abandonné.", statut, entree["chemin"], len(str(corps.get("contenu") or "")))
                self.file.retirer(entree["id"])
                return ABANDONNE
            logger.warning("Message radio non accepté (HTTP %s, %s) : gardé, il sera représenté.",
                           statut, entree["chemin"])
            return GARDE
        except httpx.HTTPError as erreur:
            logger.warning("Serveur injoignable (%s) : %d message(s) radio gardé(s), nouvel essai "
                           "dans %d s.", type(erreur).__name__, len(self.file), self.delai)
            return INJOIGNABLE
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Remise d'un message radio (%s) : erreur inattendue, il est gardé.",
                             entree["chemin"])
            return GARDE
        self.file.retirer(entree["id"])
        return REMIS

    async def boucle(self):
        """Rejoue la file tant qu'elle n'est pas vide : toutes les 5 s, puis de plus en plus
        rarement (60 s au plus) tant que le serveur ne répond pas. À lancer une fois par pont,
        pour toute sa durée de vie (pas par session radio)."""
        while True:
            await asyncio.sleep(max(DELAI_REJEU_MIN_S, self._pas_avant - self.horloge()))
            if len(self.file):
                try:
                    await self.vider()
                except Exception:
                    logger.exception("Rejeu des messages radio en attente.")


# ── Marquages dus ──────────────────────────────────────────────────────────────────────────

class MarquagesDus:
    """Les messages sortants déjà émis sur la radio dont le serveur n'a pas reçu le marquage
    (« envoyé » ou « échec »). Tant qu'il ne le sait pas, il les ressert : le pont rend alors
    le marquage dû au lieu d'émettre une seconde fois. En mémoire seulement, et pour dix minutes :
    passé ce délai, un message resservi est de nouveau émis (un envoi relancé à la main sous le
    même identifiant ne doit pas être pris pour une redite).

    Un message long est servi en plusieurs morceaux sous le même identifiant : le repère porte
    aussi le texte, pour ne confondre aucun morceau avec un autre."""

    def __init__(self, duree_s=600, plafond=1000, horloge=time.monotonic):
        self.duree_s, self.plafond, self.horloge = duree_s, plafond, horloge
        self._dus = {}

    @staticmethod
    def _repere(genre, message):
        texte = message.get("paquet_hex") or message.get("contenu") or ""
        return (genre, str(message.get("id")), hash(texte))

    def noter(self, genre, message, statut, erreur=None):
        self._dus[self._repere(genre, message)] = (statut, erreur, self.horloge())
        while len(self._dus) > self.plafond:
            self._dus.pop(next(iter(self._dus)))

    def du(self, genre, message):
        """(statut, erreur) à rendre au serveur pour ce message déjà émis, ou None."""
        repere = self._repere(genre, message)
        connu = self._dus.get(repere)
        if connu is None:
            return None
        if self.horloge() - connu[2] > self.duree_s:
            del self._dus[repere]
            return None
        return connu[0], connu[1]

    def solder(self, genre, message):
        self._dus.pop(self._repere(genre, message), None)


async def rendre_marquage(marquer, dus, genre, message, statut, erreur=None):
    """Rend au serveur le statut d'un message sortant (`marquer(id, statut, erreur=...)`). S'il
    ne répond pas, le marquage est retenu comme dû. Vrai si le serveur l'a reçu."""
    try:
        await marquer(message["id"], statut, erreur=erreur)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        dus.noter(genre, message, statut, erreur)
        logger.warning("Message %s : statut %s non rendu au serveur (%s) ; il le sera au prochain "
                       "cycle, sans nouvelle émission.", message.get("id"), statut, type(exc).__name__)
        return False
    dus.solder(genre, message)
    return True


# ── Signe de vie ───────────────────────────────────────────────────────────────────────────

SIGNE_DE_VIE_INTERVALLE_S = int(os.environ.get("PONT_SIGNE_DE_VIE_INTERVALLE_S", "30"))


def chemin_signe_de_vie(nom, dossier=None):
    return chemin_local(f"vivant-{nom_de_fichier(nom)}", dossier)


def toucher(chemin):
    try:
        _ouvrir_dossier(os.path.dirname(chemin))
        with open(chemin, "a", encoding="utf-8"):
            pass
        os.utime(chemin, None)
    except OSError:
        logger.debug("Signe de vie non écrit (%s).", chemin, exc_info=True)


def retirer_signe_de_vie(nom, dossier=None):
    try:
        os.remove(chemin_signe_de_vie(nom, dossier))
    except OSError:
        pass


async def boucle_signe_de_vie(nom, dossier=None):
    """Touche un fichier toutes les 30 s depuis la boucle asyncio du pont : un pont figé (boucle
    bloquée) cesse de le toucher, ce qu'une sonde de conteneur peut voir à l'âge du fichier."""
    chemin = chemin_signe_de_vie(nom, dossier)
    while True:
        toucher(chemin)
        await asyncio.sleep(SIGNE_DE_VIE_INTERVALLE_S)


def signes_de_vie_anciens(age_max_s, dossier=None, maintenant=None):
    """Noms des signes de vie plus vieux que `age_max_s` ; None s'il n'y en a aucun (pont pas
    encore démarré, ou dossier vide)."""
    dossier = dossier or DOSSIER
    maintenant = time.time() if maintenant is None else maintenant
    try:
        noms = [n for n in os.listdir(dossier) if n.startswith("vivant-")]
    except OSError:
        return None
    if not noms:
        return None
    return sorted(n for n in noms if maintenant - os.path.getmtime(os.path.join(dossier, n)) > age_max_s)


if __name__ == "__main__":
    # Sonde de conteneur : `python stockage_local.py --verifier [âge en secondes]` sort en 1 si
    # un pont du dossier n'a plus donné signe de vie depuis cet âge (180 s par défaut).
    import sys

    if "--verifier" in sys.argv:
        suite = sys.argv[sys.argv.index("--verifier") + 1:]
        anciens = signes_de_vie_anciens(int(suite[0]) if suite else 180)
        if anciens is None:
            sys.exit("aucun signe de vie")
        if anciens:
            sys.exit("sans signe de vie : " + ", ".join(anciens))
        print("ponts vivants")
