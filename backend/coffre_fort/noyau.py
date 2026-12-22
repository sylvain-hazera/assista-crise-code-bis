"""Le coffre : enveloppes, plafonds et journal (05/12/2026).

Après l'attaque de Gironde Numérique (un webshell, puis 374 Go sortis en plusieurs jours), une
question : qu'obtient quelqu'un qui prend la main sur le backend ? Jusqu'ici, tout : le backend
détenait les clés de chiffrement des colonnes, il pouvait tout relire, d'un coup.

Désormais les données les plus sensibles sont scellées pour le coffre :

- **Sceller** (n'importe qui, avec la clé publique) : la valeur est chiffrée (AES-256-GCM) par
  une clé de données tirée au hasard, et cette clé est elle-même scellée pour le coffre
  (X25519 éphémère + HKDF-SHA256 + AES-256-GCM). Le backend écrit donc sans jamais pouvoir
  relire ce qu'il a écrit.
- **Ouvrir** (le coffre seul, avec la clé privée) : le backend envoie les enveloppes des clés
  de données -- jamais les données -- avec le compte demandeur et le motif. Le coffre compte
  les fiches, refuse au-delà des plafonds, inscrit tout dans son propre journal, puis rend les
  clés de données ; le backend déchiffre sur place.

Les plafonds ne s'appuient pas sur l'honnêteté du backend : un intrus qui le contrôle peut
prétendre être n'importe quel compte, d'où le **plafond global**, qui borne ce qui peut sortir
par heure quel que soit le nombre de comptes invoqués. Vider un registre de 10 000 fiches prend
alors des heures, sous les alertes, au lieu d'une requête.

Format d'une valeur scellée : ``cf1:`` + base64url(enveloppe(92) || nonce(12) || chiffré).
Enveloppe : clé publique éphémère(32) || nonce(12) || clé de données chiffrée(32 + 16).
Un fichier scellé : ``CF1\\n`` + enveloppe(92) || nonce(12) || chiffré.
Les données authentifiées (AAD) lient chaque valeur à son usage (« PersonneVulnerable.nom ») :
une valeur recopiée dans un autre champ ne s'ouvre pas.
"""
import base64
import json
import os
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIXE_TEXTE = "cf1:"
PREFIXE_FICHIER = b"CF1\n"
TAILLE_ENVELOPPE = 32 + 12 + 32 + 16
_INFO = b"assista-coffre-v1"


# ── Clés ───────────────────────────────────────────────────────────────────────────────────

def nouvelle_paire():
    """(clé privée, clé publique), en base64 brut (32 octets chacune)."""
    privee = X25519PrivateKey.generate()
    return (_b64(privee.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                      serialization.NoEncryption())),
            _b64(privee.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)))


def cle_publique(texte: str) -> X25519PublicKey:
    return X25519PublicKey.from_public_bytes(_d64(texte))


def cle_privee(texte: str) -> X25519PrivateKey:
    return X25519PrivateKey.from_private_bytes(_d64(texte))


def _cle_d_enveloppe(partage: bytes, ephemere: bytes, destinataire: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=ephemere + destinataire, info=_INFO).derive(partage)


# ── Sceller (clé publique) ─────────────────────────────────────────────────────────────────

def _sceller_cle(cle_donnees: bytes, publique: X25519PublicKey, aad: bytes) -> bytes:
    ephemere = X25519PrivateKey.generate()
    eph_pub = ephemere.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    dest = publique.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    kek = _cle_d_enveloppe(ephemere.exchange(publique), eph_pub, dest)
    nonce = os.urandom(12)
    return eph_pub + nonce + AESGCM(kek).encrypt(nonce, cle_donnees, aad)


def sceller_octets(clair: bytes, publique: X25519PublicKey, usage: str) -> bytes:
    aad = usage.encode()
    cle_donnees = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    return _sceller_cle(cle_donnees, publique, aad) + nonce + AESGCM(cle_donnees).encrypt(nonce, clair, aad)


def sceller_texte(clair: str, publique: X25519PublicKey, usage: str) -> str:
    return PREFIXE_TEXTE + base64.urlsafe_b64encode(sceller_octets(clair.encode(), publique, usage)).decode()


def sceller_fichier(clair: bytes, publique: X25519PublicKey, usage: str) -> bytes:
    return PREFIXE_FICHIER + sceller_octets(clair, publique, usage)


def est_scelle(valeur) -> bool:
    if isinstance(valeur, str):
        return valeur.startswith(PREFIXE_TEXTE)
    if isinstance(valeur, (bytes, bytearray)):
        return bytes(valeur[:4]) == PREFIXE_FICHIER
    return False


def decouper(scelle) -> tuple[bytes, bytes]:
    """(enveloppe de la clé de données, reste : nonce || chiffré)."""
    brut = (base64.urlsafe_b64decode(scelle[len(PREFIXE_TEXTE):]) if isinstance(scelle, str)
            else bytes(scelle[len(PREFIXE_FICHIER):]))
    if len(brut) < TAILLE_ENVELOPPE + 12 + 16:
        raise ValueError("valeur scellée tronquée")
    return brut[:TAILLE_ENVELOPPE], brut[TAILLE_ENVELOPPE:]


def dechiffrer(reste: bytes, cle_donnees: bytes, usage: str) -> bytes:
    """Ce que fait le backend une fois la clé de données rendue par le coffre."""
    return AESGCM(cle_donnees).decrypt(reste[:12], reste[12:], usage.encode())


# ── Ouvrir (clé privée : le coffre seul) ───────────────────────────────────────────────────

def ouvrir_enveloppe(enveloppe: bytes, privee: X25519PrivateKey, usage: str) -> bytes:
    eph_pub, nonce, chiffre = enveloppe[:32], enveloppe[32:44], enveloppe[44:]
    dest = privee.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    kek = _cle_d_enveloppe(privee.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub, dest)
    return AESGCM(kek).decrypt(nonce, chiffre, usage.encode())


# ── Plafonds ───────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Plafonds:
    """Fiches ouvrables par heure glissante. Une fiche = un objet distinct dans une demande
    (les sept champs d'une personne comptent pour une). Réglables par l'environnement du
    conteneur, sans rien redéployer d'autre."""
    par_compte: int = 3000
    global_: int = 10000
    fichiers_par_compte: int = 20
    fichiers_global: int = 100

    @classmethod
    def depuis_environnement(cls, env=os.environ):
        def entier(nom, defaut):
            try:
                return max(0, int(env.get(nom, defaut)))
            except ValueError:
                return defaut
        return cls(entier("COFFRE_PLAFOND_COMPTE", cls.par_compte),
                   entier("COFFRE_PLAFOND_GLOBAL", cls.global_),
                   entier("COFFRE_PLAFOND_FICHIERS_COMPTE", cls.fichiers_par_compte),
                   entier("COFFRE_PLAFOND_FICHIERS_GLOBAL", cls.fichiers_global))


class Compteur:
    """Fenêtre glissante d'une heure, en mémoire. Un redémarrage du coffre la remet à zéro :
    seul quelqu'un qui tient déjà la machine peut le provoquer."""
    FENETRE = 3600

    def __init__(self):
        self._evenements = {}   # clé -> deque[(instant, nombre)]
        self._verrou = threading.Lock()

    def _total(self, cle, maintenant):
        file = self._evenements.setdefault(cle, deque())
        while file and file[0][0] <= maintenant - self.FENETRE:
            file.popleft()
        return sum(n for _t, n in file), file

    def accorder(self, demandes: dict, nombre: int, maintenant=None) -> tuple[bool, str | None, int]:
        """`demandes` : {clé de compteur: plafond}. Tout ou rien : la demande passe si chaque
        compteur reste sous son plafond, et elle compte alors partout. Rend (accordé, compteur
        dépassé, secondes avant de pouvoir réessayer)."""
        maintenant = time.time() if maintenant is None else maintenant
        with self._verrou:
            files = {}
            for cle, plafond in demandes.items():
                total, file = self._total(cle, maintenant)
                if total + nombre > plafond:
                    attente = int(file[0][0] + self.FENETRE - maintenant) + 1 if file else self.FENETRE
                    return False, cle, max(attente, 1)
                files[cle] = file
            for file in files.values():
                file.append((maintenant, nombre))
            return True, None, 0

    def utilise(self, cle, maintenant=None) -> int:
        maintenant = time.time() if maintenant is None else maintenant
        with self._verrou:
            return self._total(cle, maintenant)[0]


# ── Le coffre ──────────────────────────────────────────────────────────────────────────────

class Refus(Exception):
    def __init__(self, message, attente=0, code="plafond"):
        super().__init__(message)
        self.attente, self.code = attente, code


class Coffre:
    """Ce que fait le conteneur ac_coffre ; utilisé tel quel, en mémoire, par les tests et les
    postes de développement (core/coffre.py, mode local)."""

    def __init__(self, cle_privee_b64: str, plafonds: Plafonds = None, journal=None):
        self._privee = cle_privee(cle_privee_b64)
        self.plafonds = plafonds or Plafonds()
        self.compteur = Compteur()
        self.journal = journal or (lambda ligne: None)
        self.ouvertes = 0
        self.refus = 0
        self._verrou = threading.Lock()

    def ouvrir(self, demande: dict) -> dict:
        """`demande` : {"utilisateur", "motif", "objet_type", "fichier": bool,
        "elements": [{"objet_id", "usage", "enveloppe" (base64)}]}. Rend {"cles": [...]} dans
        l'ordre des éléments (null pour une enveloppe illisible), ou lève Refus."""
        utilisateur = str(demande.get("utilisateur") or "").strip()
        motif = str(demande.get("motif") or "").strip()[:200]
        objet_type = str(demande.get("objet_type") or "").strip()[:60]
        elements = demande.get("elements") or []
        fichier = bool(demande.get("fichier"))
        if not utilisateur or not motif or not objet_type:
            raise Refus("Compte, motif et type d'objet sont obligatoires.", code="incomplet")
        if not isinstance(elements, list) or len(elements) > 100000:
            raise Refus("Demande mal formée.", code="incomplet")
        fiches = sorted({str(e.get("objet_id")) for e in elements if isinstance(e, dict)})
        # L'identifiant de fiche et le drapeau « fichier » sont déclarés par le backend, celui-là
        # même dont on se protège : répéter le même identifiant sortait tout le registre pour une
        # fiche comptée (22/12/2026). L'usage, lui, est authentifié dans l'enveloppe, et une fiche
        # n'a qu'une enveloppe par usage : autant d'enveloppes du même usage, autant de fiches.
        usages = Counter(str(e.get("usage")) for e in elements if isinstance(e, dict))
        nombre = max(len(fiches), max(usages.values(), default=0))
        fichier = fichier or any(u.endswith(".fichier") for u in usages)
        ligne = {"instant": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "utilisateur": utilisateur,
                 "motif": motif, "objet_type": objet_type, "fiches": nombre, "fichier": fichier,
                 "objets": fiches[:200]}
        if nombre:
            if fichier:
                demandes = {f"f:{utilisateur}": self.plafonds.fichiers_par_compte,
                            "f:*": self.plafonds.fichiers_global}
            else:
                demandes = {f"c:{utilisateur}": self.plafonds.par_compte, "c:*": self.plafonds.global_}
            accorde, depasse, attente = self.compteur.accorder(demandes, nombre)
            if not accorde:
                with self._verrou:
                    self.refus += 1
                self.journal({**ligne, "resultat": "refuse", "plafond": depasse.split(":", 1)[1]})
                qui = "tous comptes confondus" if depasse.endswith("*") else "pour ce compte"
                raise Refus(f"Plafond de lecture atteint {qui} ({nombre} fiche(s) demandée(s)). "
                            f"Réessayez dans {attente // 60 + 1} min.", attente=attente)
        cles = []
        for element in elements:
            try:
                cle = ouvrir_enveloppe(_d64(element["enveloppe"]), self._privee, str(element["usage"]))
                cles.append(_b64(cle))
            except Exception:
                cles.append(None)
        with self._verrou:
            self.ouvertes += nombre
        self.journal({**ligne, "resultat": "ouvert"})
        return {"cles": cles}


class Journal:
    """Journal à ajout seul, une ligne JSON par demande, dans le volume du coffre. Le backend
    n'y a aucun accès : un intrus qui le contrôle ne peut pas effacer ses traces ici."""

    def __init__(self, chemin):
        self.chemin = chemin
        self._verrou = threading.Lock()

    def __call__(self, ligne: dict):
        with self._verrou, open(self.chemin, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def _b64(octets: bytes) -> str:
    return base64.b64encode(octets).decode()


def _d64(texte: str) -> bytes:
    return base64.b64decode(texte)
