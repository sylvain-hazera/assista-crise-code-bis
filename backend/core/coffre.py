"""Le coffre, côté backend (05/12/2026). Voir coffre_fort/noyau.py pour le principe.

- `ScelleTextField` : une colonne scellée pour le coffre. À l'écriture, le backend scelle avec
  la clé publique. À la lecture, la base rend un `Scelle` opaque, pas le texte : il faut
  l'**ouvrir** explicitement, avec le compte demandeur et un motif.
- `ouvrir(objets, request, motif)` : une seule demande au coffre pour toutes les valeurs
  scellées des objets donnés, qui reçoivent ensuite leur texte en clair. Au-delà des plafonds
  du coffre : `CoffreRefus` (429) ; coffre injoignable : `CoffreIndisponible` (503). Les deux
  sont des erreurs d'API : une vue n'a rien à rattraper.
- `CoffreFileSystemStorage` : fichiers scellés (pièces d'identité). Les lire exige un contexte
  (`with contexte(request, motif, objet_id):`), sans quoi le stockage refuse.

Un `Scelle` qu'on oublie d'ouvrir ne fuit rien : en service il vaut une chaîne vide (et une
trace au journal), sous pytest il lève une erreur, pour que les tests trouvent l'oubli. Il se
réécrit tel quel en base : enregistrer une fiche sans l'avoir ouverte n'efface rien.

Valeurs écrites avant le coffre (Fernet) : relues comme avant, sans le coffre, puis scellées à
la prochaine écriture (et par la migration 0416 en production).
"""
import base64
import contextvars
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from rest_framework.exceptions import APIException

from coffre_fort import noyau

from .crypto_fields import EncryptedTextField, _signaler

log = logging.getLogger("core.coffre")
DELAI_S = 10


class CoffreRefus(APIException):
    status_code = 429
    default_code = "coffre_plafond"
    default_detail = "Plafond de lecture des données protégées atteint."

    def __init__(self, detail=None, attente=0):
        super().__init__(detail)
        self.attente = attente


class CoffreIndisponible(APIException):
    status_code = 503
    default_code = "coffre_indisponible"
    default_detail = ("Le coffre des données protégées ne répond pas : les noms et adresses du "
                      "registre ne peuvent pas être affichés pour l'instant. Le PDF imprimé du "
                      "registre reste la copie de secours.")


class NonOuvert(Exception):
    """Une valeur scellée lue sans être ouverte (sous pytest seulement)."""


# ── Configuration ──────────────────────────────────────────────────────────────────────────

_publique = None
_local = None


def actif() -> bool:
    """Le coffre est configuré : les nouvelles valeurs sont scellées."""
    return bool(settings.COFFRE_CLE_PUBLIQUE)


def _cle_publique():
    global _publique
    if _publique is None or _publique[0] != settings.COFFRE_CLE_PUBLIQUE:
        _publique = (settings.COFFRE_CLE_PUBLIQUE, noyau.cle_publique(settings.COFFRE_CLE_PUBLIQUE))
    return _publique[1]


def _coffre_local():
    """Hors production (tests, postes de développement) : le coffre en mémoire."""
    global _local
    if _local is None or _local[0] != settings.COFFRE_CLE_PRIVEE:
        coffre = noyau.Coffre(settings.COFFRE_CLE_PRIVEE,
                              journal=lambda ligne: log.info("coffre local : %s", ligne))
        _local = (settings.COFFRE_CLE_PRIVEE, coffre)
    return _local[1]


def _demander(demande: dict) -> list:
    """Les clés de données, dans l'ordre des éléments."""
    if settings.COFFRE_URL:
        corps = json.dumps(demande).encode()
        requete = urllib.request.Request(
            settings.COFFRE_URL.rstrip("/") + "/ouvrir", data=corps, method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.COFFRE_JETON}"})
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_S) as reponse:
                return json.loads(reponse.read())["cles"]
        except urllib.error.HTTPError as erreur:
            try:
                contenu = json.loads(erreur.read())
            except ValueError:
                contenu = {}
            if erreur.code == 429:
                raise CoffreRefus(contenu.get("message"), attente=contenu.get("attente", 0))
            log.error("Le coffre a répondu %s : %s", erreur.code, contenu)
            raise CoffreIndisponible()
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            log.exception("Coffre injoignable")
            raise CoffreIndisponible()
    if settings.COFFRE_CLE_PRIVEE:
        try:
            return _coffre_local().ouvrir(demande)["cles"]
        except noyau.Refus as refus:
            raise CoffreRefus(str(refus), attente=refus.attente)
    log.error("Valeur scellée rencontrée sans coffre configuré (COFFRE_URL ou COFFRE_CLE_PRIVEE)")
    raise CoffreIndisponible()


def _compte(request=None, utilisateur=None) -> str:
    user = utilisateur if utilisateur is not None else getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return "systeme"
    return str(user.pk)


# ── La valeur scellée ──────────────────────────────────────────────────────────────────────

class Scelle:
    __slots__ = ("brut", "usage")

    def __init__(self, brut: str, usage: str):
        self.brut, self.usage = brut, usage

    def _oubli(self):
        _signaler_non_ouvert(self.usage)
        return ""

    def __str__(self):
        return self._oubli()

    def __format__(self, spec):
        return format(self._oubli(), spec)

    def __bool__(self):
        return True

    def __eq__(self, autre):
        return isinstance(autre, Scelle) and autre.brut == self.brut

    def __hash__(self):
        return hash(self.brut)

    def __repr__(self):
        return f"<Scelle {self.usage}>"

    def __getattr__(self, nom):
        # strip(), lower()... : le comportement d'une chaîne vide, après signalement. Les noms
        # spéciaux (copie, sérialisation) restent absents, comme sur un objet ordinaire.
        # Seules les méthodes de chaîne comptent comme une lecture : Django sonde d'autres noms
        # (resolve_expression à l'enregistrement...), qui doivent rester simplement absents.
        if nom.startswith("__") or not hasattr(str, nom):
            raise AttributeError(nom)
        return getattr(self._oubli(), nom)


def _signaler_non_ouvert(usage):
    import sys
    if "pytest" in sys.modules:
        raise NonOuvert(f"{usage} lu sans passer par coffre.ouvrir()")
    log.error("%s lu sans passer par coffre.ouvrir() : rendu vide", usage)


class ScelleTextField(EncryptedTextField):
    """Colonne TEXT scellée pour le coffre (voir le module). Hérite des gardes de
    EncryptedTextField : aucune recherche ni aucun tri SQL possible sur la colonne."""

    def contribute_to_class(self, cls, name, *args, **kwargs):
        super().contribute_to_class(cls, name, *args, **kwargs)
        self.usage = f"{cls.__name__}.{name}"

    def from_db_value(self, value, expression, connection):
        if isinstance(value, str) and noyau.est_scelle(value):
            return Scelle(value, self.usage)
        return super().from_db_value(value, expression, connection)

    def to_python(self, value):
        if isinstance(value, Scelle):
            return value
        if isinstance(value, str) and noyau.est_scelle(value):
            return Scelle(value, self.usage)
        return super().to_python(value)

    def get_prep_value(self, value):
        if isinstance(value, Scelle):
            return value.brut
        if value is None or value == "":
            return value
        if actif():
            return noyau.sceller_texte(str(value), _cle_publique(), self.usage)
        return super().get_prep_value(value)

    def value_to_string(self, obj):
        valeur = self.value_from_object(obj)
        return valeur.brut if isinstance(valeur, Scelle) else super().value_to_string(obj)


def champs_scelles(modele) -> list[str]:
    return [f.name for f in modele._meta.get_fields() if isinstance(f, ScelleTextField)]


def ouvrir(objets, request=None, motif="", utilisateur=None, champs=None) -> int:
    """Ouvre en une demande toutes les valeurs scellées des objets (ou des seuls `champs`).
    Rend le nombre de fiches ouvertes. Les objets déjà ouverts ne coûtent rien."""
    objets = [o for o in (objets if isinstance(objets, (list, tuple, set)) else list(objets)) if o is not None]
    if not objets:
        return 0
    a_ouvrir = []   # (objet, champ, scellé, reste)
    elements = []
    for objet in objets:
        for champ in (champs or champs_scelles(type(objet))):
            valeur = objet.__dict__.get(champ)
            if not isinstance(valeur, Scelle):
                continue
            enveloppe, reste = noyau.decouper(valeur.brut)
            a_ouvrir.append((objet, champ, valeur, reste))
            elements.append({"objet_id": str(objet.pk), "usage": valeur.usage,
                             "enveloppe": base64.b64encode(enveloppe).decode()})
    if not elements:
        return 0
    cles = _demander({"utilisateur": _compte(request, utilisateur), "motif": motif or "non précisé",
                      "objet_type": type(objets[0]).__name__, "elements": elements})
    for (objet, champ, valeur, reste), cle in zip(a_ouvrir, cles):
        if cle is None:
            log.error("Enveloppe illisible : %s de %s", valeur.usage, objet.pk)
            texte = ""
        else:
            texte = noyau.dechiffrer(reste, base64.b64decode(cle), valeur.usage).decode()
        objet.__dict__[champ] = texte
    return len({e["objet_id"] for e in elements})


# ── Fichiers scellés ───────────────────────────────────────────────────────────────────────

_contexte = contextvars.ContextVar("contexte_coffre", default=None)


class contexte:
    """`with contexte(request, motif, objet_id):` autour de la lecture d'un fichier scellé."""

    def __init__(self, request, motif, objet_id, utilisateur=None):
        self.valeur = {"utilisateur": _compte(request, utilisateur), "motif": motif, "objet_id": str(objet_id)}

    def __enter__(self):
        self._jeton = _contexte.set(self.valeur)
        return self

    def __exit__(self, *exc):
        _contexte.reset(self._jeton)


class CoffreFileSystemStorage(FileSystemStorage):
    """Comme core/file_crypto.EncryptedFileSystemStorage (dont il relit les anciens fichiers),
    mais scellé pour le coffre : seul le coffre rend la clé du fichier, sous plafond, et
    seulement dans un `contexte`. Usage fixe : un fichier recopié ailleurs reste lié à sa nature."""
    usage = "PieceIdentiteReserve.fichier"

    def _save(self, name, content):
        content.seek(0)
        clair = content.read()
        if actif():
            donnees = noyau.sceller_fichier(clair, _cle_publique(), self.usage)
        else:
            from .file_crypto import _fernet
            donnees = _fernet().encrypt(clair)
        return super()._save(name, ContentFile(donnees))

    def _open(self, name, mode="rb"):
        fichier = super()._open(name, mode)
        try:
            brut = fichier.read()
        finally:
            fichier.close()
        if not noyau.est_scelle(brut):
            from .file_crypto import _fernet
            return ContentFile(_fernet().decrypt(brut), name=name)
        ctx = _contexte.get()
        if ctx is None:
            raise CoffreRefus("Lecture d'un fichier protégé hors contexte (compte et motif).")
        enveloppe, reste = noyau.decouper(brut)
        cles = _demander({"utilisateur": ctx["utilisateur"], "motif": ctx["motif"],
                          "objet_type": "PieceIdentiteReserve", "fichier": True,
                          "elements": [{"objet_id": ctx["objet_id"], "usage": self.usage,
                                        "enveloppe": base64.b64encode(enveloppe).decode()}]})
        if not cles or cles[0] is None:
            raise CoffreIndisponible()
        return ContentFile(noyau.dechiffrer(reste, base64.b64decode(cles[0]), self.usage), name=name)


_storage = None


def get_coffre_file_storage():
    """Callable passé à FileField(storage=...), comme file_crypto.get_encrypted_file_storage."""
    global _storage
    if _storage is None:
        _storage = CoffreFileSystemStorage()
    return _storage
