"""Superviseur des ponts MeshCore (01/12/2026) : un pont par compagnon déclaré sur la page
« Compagnons MeshCore », sans toucher au déploiement.

Toutes les PONTS_INTERVALLE secondes, il relit les fiches. Pour chaque fiche active de la zone
réelle (PROD) dont le type de connexion est géré ici (TCP par défaut : un nœud joint par le
réseau ; un nœud en série ou en Bluetooth est branché sur une autre machine, un satellite, qui a
son propre pont), il fait tourner `bridge.py` dans un processus à part, avec COMPAGNON_ID et
COMPAGNON_NOM de la fiche. Le pont lit lui-même son adresse sur la fiche à chaque connexion.

  - fiche ajoutée ou réactivée  : pont lancé ;
  - fiche supprimée ou désactivée : pont arrêté ;
  - pont arrêté de lui-même      : relancé, après un délai qui double à chaque échec rapproché.

Si la liste des fiches est illisible (site injoignable), rien ne change : les ponts en cours
continuent.

Observateur MQTT (carte communautaire) : si un fichier `<dossier>/<nom de la fiche>.env` existe
(PONTS_DOSSIER_OBSERVATEURS), ses variables OBSERVATEUR_MQTT_* sont données à ce pont seulement.
Les identifiants restent dans ces fichiers, montés depuis les secrets, jamais dans le dépôt.
"""

import asyncio
import hashlib
import logging
import os
import re
import signal
import sys
import time

import httpx

import stockage_local

logger = logging.getLogger("meshcore-ponts")

API = os.environ.get("DJANGO_API_URL", "").rstrip("/")
EMAIL = os.environ.get("DJANGO_BRIDGE_EMAIL", "")
MOT_DE_PASSE = os.environ.get("DJANGO_BRIDGE_PASSWORD", "")
INTERVALLE = int(os.environ.get("PONTS_INTERVALLE", "60"))
TYPES = {t.strip().upper() for t in os.environ.get("PONTS_TYPES", "TCP").split(",") if t.strip()}
DOSSIER_OBSERVATEURS = os.environ.get("PONTS_DOSSIER_OBSERVATEURS", "/run/observateurs")
DELAI_MIN, DELAI_MAX, TENUE_OK = 10, 300, 600
LIGNE_MAX = 4000

# Ce qui décrit UN pont : jamais transmis tel quel aux ponts lancés (chacun reçoit le sien).
PREFIXES_PROPRES = ("COMPAGNON_", "MESHCORE_", "OBSERVATEUR_MQTT_", "PONTS_")


def fiches_a_servir(fiches, types=None):
    """Les fiches dont ce superviseur fait tourner le pont, par identifiant."""
    types = TYPES if types is None else types
    voulues = {}
    for f in fiches:
        if not f.get("actif", True) or (f.get("environment") or "PROD") != "PROD":
            continue
        type_cx = (f.get("connexion_type") or "").upper()
        if type_cx not in types:
            continue
        if type_cx == "TCP" and not f.get("tcp_host"):
            continue
        # Tenue par un satellite vivant (18/12/2026) : un nœud TCP n'accepte qu'un client, c'est
        # le satellite du site qui s'y connecte. S'il se tait, le central la reprend.
        if f.get("satellite") and f.get("satellite_actif"):
            continue
        voulues[str(f["id"])] = f
    return voulues


def nom_de_fichier(nom):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", (nom or "").strip()).strip("-")


def lire_fichier_env(chemin):
    variables = {}
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, valeur = ligne.split("=", 1)
            valeur = valeur.strip()
            if len(valeur) >= 2 and valeur[0] == valeur[-1] and valeur[0] in "\"'":
                valeur = valeur[1:-1]
            variables[cle.strip()] = valeur
    return variables


def env_du_pont(base, fiche, dossier=None):
    """L'environnement du pont d'une fiche : le commun (compte de service, réglages), son
    identité, et son observateur MQTT s'il en a un."""
    dossier = DOSSIER_OBSERVATEURS if dossier is None else dossier
    env = {k: v for k, v in base.items() if not k.startswith(PREFIXES_PROPRES)}
    env["COMPAGNON_ID"] = str(fiche["id"])
    env["COMPAGNON_NOM"] = fiche.get("nom") or ""
    for nom in dict.fromkeys([fiche.get("nom") or "", nom_de_fichier(fiche.get("nom"))]):
        chemin = os.path.join(dossier, f"{nom}.env") if nom else ""
        if chemin and os.path.isfile(chemin):
            env.update({k: v for k, v in lire_fichier_env(chemin).items() if k.startswith("OBSERVATEUR_MQTT_")})
            break
    return env


class ClientFiches:
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=15)
        self.jeton = None

    async def _jeton(self):
        # Même identifiant d'appareil que les ponts (bridge.jeton_appareil) : le serveur
        # reconnaît un appareil connu du compte et lui tient son propre compteur d'essais.
        appareil = hashlib.sha256(f"pont-radio|{EMAIL}|{MOT_DE_PASSE}".encode("utf-8")).hexdigest()
        r = await self.client.post(f"{API}/token/", json={"email": EMAIL, "password": MOT_DE_PASSE,
                                                          "appareil": appareil})
        r.raise_for_status()
        self.jeton = r.json()["access"]

    async def fiches(self):
        if self.jeton is None:
            await self._jeton()
        r = await self.client.get(f"{API}/compagnons-meshcore/", headers={"Authorization": f"Bearer {self.jeton}"})
        if r.status_code == 401:
            await self._jeton()
            r = await self.client.get(f"{API}/compagnons-meshcore/", headers={"Authorization": f"Bearer {self.jeton}"})
        r.raise_for_status()
        d = r.json()
        return d.get("results", []) if isinstance(d, dict) else d


class Pont:
    def __init__(self, fiche):
        self.fiche = fiche
        self.processus: asyncio.subprocess.Process | None = None
        self.lance_a = 0.0
        self.delai = DELAI_MIN
        self.relance_a = 0.0

    @property
    def nom(self):
        return self.fiche.get("nom") or str(self.fiche["id"])

    @property
    def tourne(self):
        return self.processus is not None and self.processus.returncode is None

    async def lancer(self):
        self.processus = await asyncio.create_subprocess_exec(
            sys.executable, "-u", "bridge.py", env=env_du_pont(dict(os.environ), self.fiche),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self.lance_a = time.monotonic()
        logger.info("Pont « %s » lancé (fiche %s, processus %s).", self.nom, self.fiche["id"], self.processus.pid)
        asyncio.create_task(self._relayer(self.processus))

    async def _relayer(self, processus):
        """Recopie les journaux du pont, préfixés de son nom. Lit par blocs, jamais par ligne :
        une ligne trop longue (liste de contacts en DEBUG, plus de 64 Ko) faisait échouer
        readline(), le relais s'arrêtait et le pont se bloquait dès son tuyau plein (01/12/2026).
        Une ligne est coupée à LIGNE_MAX caractères ; le relais ne s'arrête qu'avec le pont."""
        prefixe = f"[{self.nom}] "
        reste = b""
        coupee = False          # fin d'une ligne trop longue, déjà écrite tronquée : à jeter
        while True:
            try:
                bloc = await processus.stdout.read(65536)
            except Exception:                       # noqa: BLE001 — continuer à vider le tuyau
                logger.exception("Lecture des journaux du pont « %s ».", self.nom)
                continue
            if not bloc:
                break
            reste += bloc
            *lignes, reste = reste.split(b"\n")
            if coupee and lignes:
                lignes.pop(0)
                coupee = False
            sortie = []
            for ligne in lignes:
                texte = ligne.decode("utf-8", "replace")
                sortie.append(texte if len(texte) <= LIGNE_MAX else texte[:LIGNE_MAX] + " […] (ligne coupée)")
            if not coupee and len(reste) > LIGNE_MAX:
                sortie.append(reste.decode("utf-8", "replace")[:LIGNE_MAX] + " […] (ligne coupée)")
                coupee = True
            if coupee:
                reste = b""
            for texte in sortie:
                sys.stdout.write(prefixe + texte + "\n")
            sys.stdout.flush()
        if reste:
            sys.stdout.write(prefixe + reste.decode("utf-8", "replace")[:LIGNE_MAX] + "\n")
            sys.stdout.flush()

    async def arreter(self):
        # Arrêt voulu : son signe de vie ne doit pas rester à vieillir (sonde du conteneur).
        stockage_local.retirer_signe_de_vie(f"meshcore-{stockage_local.nom_de_fichier(self.fiche['id'])}")
        if not self.tourne:
            return
        self.processus.terminate()
        try:
            await asyncio.wait_for(self.processus.wait(), 10)
        except asyncio.TimeoutError:
            self.processus.kill()
            await self.processus.wait()
        logger.info("Pont « %s » arrêté.", self.nom)

    def noter_fin(self):
        """Le pont s'est arrêté de lui-même : quand le relancer."""
        tenue = time.monotonic() - self.lance_a
        self.delai = DELAI_MIN if tenue > TENUE_OK else min(self.delai * 2, DELAI_MAX)
        self.relance_a = time.monotonic() + self.delai
        logger.warning("Pont « %s » arrêté (code %s) après %d s : relance dans %d s.",
                       self.nom, self.processus.returncode, tenue, self.delai)
        self.processus = None


async def surveiller(ponts):
    """Relance les ponts arrêtés d'eux-mêmes, une fois leur délai écoulé."""
    for pont in ponts.values():
        if pont.processus is not None and not pont.tourne:
            pont.noter_fin()
        if pont.processus is None and time.monotonic() >= pont.relance_a:
            try:
                await pont.lancer()
            except Exception:
                logger.exception("Lancement du pont « %s » impossible.", pont.nom)
                pont.relance_a = time.monotonic() + DELAI_MAX


async def accorder(ponts, voulues):
    """Met les ponts en accord avec les fiches : arrête ceux qui n'ont plus de fiche, prépare
    ceux des nouvelles (lancés par `surveiller`)."""
    for i in [i for i in ponts if i not in voulues]:
        logger.info("Fiche « %s » supprimée ou désactivée.", ponts[i].nom)
        await ponts.pop(i).arreter()
    for i, fiche in voulues.items():
        if i in ponts:
            ponts[i].fiche = fiche
        else:
            ponts[i] = Pont(fiche)


async def superviser():
    client = ClientFiches()
    ponts: dict[str, Pont] = {}
    arret = asyncio.Event()
    boucle = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        boucle.add_signal_handler(sig, arret.set)
    logger.info("Superviseur des ponts MeshCore : fiches %s actives, relues toutes les %d s.", "/".join(sorted(TYPES)), INTERVALLE)
    derniere_lecture = None
    while not arret.is_set():
        if derniere_lecture is None or time.monotonic() - derniere_lecture >= INTERVALLE:
            derniere_lecture = time.monotonic()
            try:
                await accorder(ponts, fiches_a_servir(await client.fiches()))
            except Exception as exc:                # noqa: BLE001 — on garde les ponts en cours
                logger.warning("Fiches illisibles (%s) : ponts inchangés.", exc)
        await surveiller(ponts)
        stockage_local.toucher(stockage_local.chemin_signe_de_vie("superviseur"))
        try:
            await asyncio.wait_for(arret.wait(), timeout=DELAI_MIN)
        except asyncio.TimeoutError:
            pass
    logger.info("Arrêt du superviseur : arrêt des ponts.")
    await asyncio.gather(*(p.arreter() for p in ponts.values()))


if __name__ == "__main__":
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not API or not EMAIL or not MOT_DE_PASSE:
        sys.exit("DJANGO_API_URL, DJANGO_BRIDGE_EMAIL et DJANGO_BRIDGE_PASSWORD sont requis.")
    asyncio.run(superviser())
