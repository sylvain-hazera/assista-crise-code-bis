"""Preuve de détention d'un nœud radio (22/12/2026).

Jusque-là un compte « déclarait » un nœud (numéro Meshtastic, clé publique MeshCore) et la
déclaration suffisait : niveau « opérateur radio », réglage du nœud à distance, relais par le
navigateur. Désormais une déclaration n'ouvre ces droits qu'une fois **prouvée**, et la preuve
se fait depuis l'application du téléphone reliée à la radio :

- **SIGNATURE** (MeshCore) : le serveur donne un nombre tiré au hasard, la radio le signe avec
  sa clé privée (Ed25519, la clé publique EST l'identité du nœud), le serveur vérifie ;
- **CODE_RADIO** (Meshtastic, ou MeshCore sans signature) : une passerelle envoie au nœud, en
  message direct, « AC-PREUVE XXXXXX » ; l'application le lit sur la radio et le renvoie.

Les nœuds déclarés avant cette date sont tenus pour prouvés (méthode ANTERIEURE, migration
0456) : ils étaient peu nombreux et leurs porteurs connus.

Limite connue du code par radio sur Meshtastic : un message direct n'est chiffré pour son seul
destinataire que si la passerelle connaît la clé publique du nœud (firmware 2.5 et suivants).
Sinon il part sous la clé du canal, et quiconque a cette clé peut le lire sur les ondes.
"""
import datetime
import hmac
import logging
import secrets

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone

logger = logging.getLogger(__name__)

MESHCORE, MESHTASTIC = "MESHCORE", "MESHTASTIC"
SIGNATURE, CODE_RADIO, ANTERIEURE, GESTIONNAIRE = "SIGNATURE", "CODE_RADIO", "ANTERIEURE", "GESTIONNAIRE"

#: Durée de vie d'une preuve demandée : un message direct met parfois de longues minutes à
#: traverser le maillage.
VALIDITE = datetime.timedelta(minutes=30)
#: Essais de confirmation par preuve (le code n'a que six caractères).
ESSAIS_MAX = 5
#: Preuves qu'un compte peut demander par heure, et délai entre deux codes émis vers un même
#: nœud : chaque code occupe les ondes, et les alertes passent par les mêmes passerelles.
DEMANDES_PAR_HEURE = 6
ENTRE_DEUX_CODES = datetime.timedelta(minutes=5)
#: Sans O/0 ni I/1 : le code se lit sur un petit écran et se recopie parfois à la main.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PREFIXE = "AC-PREUVE "


class Refus(Exception):
    """La demande ou la confirmation est refusée : `message` pour l'utilisateur, `statut` HTTP."""

    def __init__(self, message, statut=400):
        super().__init__(message)
        self.message, self.statut = message, statut


def _identite(protocole, pubkey_hex, node_num):
    """L'identité radio, nettoyée : (pubkey_hex, None) ou (None, node_num)."""
    if protocole == MESHCORE:
        cle = (pubkey_hex or "").strip().lower()
        if len(cle) != 64 or any(c not in "0123456789abcdef" for c in cle):
            raise Refus("La clé publique du nœud est attendue : 64 caractères hexadécimaux.")
        return cle, None
    if protocole == MESHTASTIC:
        try:
            numero = int(node_num)
        except (TypeError, ValueError):
            raise Refus("Le numéro du nœud est attendu.") from None
        if not 0 < numero < 2 ** 32 - 1:
            raise Refus("Numéro de nœud hors limites.")
        return None, numero
    raise Refus("Protocole inconnu : MESHCORE ou MESHTASTIC.")


def _modele(protocole):
    from .models import NoeudMeshUtilisateur, NoeudUtilisateurMeshtastic

    return NoeudMeshUtilisateur if protocole == MESHCORE else NoeudUtilisateurMeshtastic


def _noeud(protocole, pubkey_hex, node_num):
    if protocole == MESHCORE:
        return _modele(protocole).objects.filter(pubkey_hex__iexact=pubkey_hex).first()
    return _modele(protocole).objects.filter(node_num=node_num).first()


def _envoyer_le_code(preuve, utilisateur) -> bool:
    """Dépose le message direct « AC-PREUVE XXXXXX » dans la file d'une passerelle. Rend faux
    s'il n'y a pas de passerelle, ou si un code vient déjà de partir vers ce nœud."""
    from .models import (
        CompagnonMeshCore, CompagnonMeshtastic, DirectionMessageMesh, MessageMeshLog, MessageMeshtasticLog,
        StatutMessageMesh,
    )

    identite = preuve.pubkey_hex or str(preuve.node_num)
    if not cache.add(f"preuve-noeud:code:{identite}", 1, int(ENTRE_DEUX_CODES.total_seconds())):
        return False
    texte = PREFIXE + preuve.code
    modele = CompagnonMeshCore if preuve.protocole == MESHCORE else CompagnonMeshtastic
    passerelles = modele.objects.filter(actif=True, environment=preuve.environment)
    passerelle = passerelles.filter(principal=True).first() or passerelles.first()
    if passerelle is None:
        cache.delete(f"preuve-noeud:code:{identite}")
        return False
    if preuve.protocole == MESHCORE:
        MessageMeshLog.objects.create(
            compagnon=passerelle, direction=DirectionMessageMesh.SORTANT, contact_pubkey_hex=preuve.pubkey_hex,
            expediteur=utilisateur, contenu=texte, statut=StatutMessageMesh.EN_ATTENTE,
            environment=preuve.environment)
    else:
        MessageMeshtasticLog.objects.create(
            compagnon=passerelle, canal=None, direction=DirectionMessageMesh.SORTANT,
            contact_node_num=preuve.node_num, expediteur=utilisateur, contenu=texte,
            statut=StatutMessageMesh.EN_ATTENTE, environment=preuve.environment)
    return True


def demander(utilisateur, protocole, pubkey_hex=None, node_num=None, environment=None):
    """Ouvre une preuve pour ce nœud (et le déclare pour le compte s'il ne l'était pas).
    Rend (preuve, créée). Lève Refus."""
    from .acces_radio import refus_de_reclamer
    from .models import Environment, PreuveNoeud

    protocole = (protocole or "").strip().upper()
    pubkey_hex, node_num = _identite(protocole, pubkey_hex, node_num)
    environment = environment or Environment.PROD
    maintenant = timezone.now()

    noeud = _noeud(protocole, pubkey_hex, node_num)
    if noeud is not None and noeud.utilisateur_id != utilisateur.id:
        raise Refus("Ce nœud est déjà déclaré par un autre compte.", 409)

    miennes = PreuveNoeud.objects.filter(utilisateur=utilisateur, protocole=protocole,
                                         pubkey_hex=pubkey_hex or "", node_num=node_num)
    if noeud is not None and noeud.prouve_le:
        faite = miennes.filter(prouve_le__isnull=False).order_by("-cree_le").first()
        if faite is not None:
            return faite, False
    en_cours = miennes.filter(prouve_le__isnull=True, expire_le__gt=maintenant,
                              essais__lt=ESSAIS_MAX).order_by("-cree_le").first()
    if en_cours is not None:
        return en_cours, False
    if PreuveNoeud.objects.filter(utilisateur=utilisateur,
                                  cree_le__gte=maintenant - datetime.timedelta(hours=1)).count() >= DEMANDES_PAR_HEURE:
        raise Refus("Trop de demandes de preuve. Réessayez dans une heure.", 429)

    if noeud is None:
        refus = refus_de_reclamer(utilisateur, node_num=node_num, pubkey_hex=pubkey_hex)
        if refus:
            raise Refus(refus, 403)
    with transaction.atomic():
        if noeud is None:
            identite = {"pubkey_hex": pubkey_hex} if protocole == MESHCORE else {"node_num": node_num}
            noeud = _modele(protocole).objects.create(utilisateur=utilisateur, environment=environment, **identite)
        elif not noeud.actif:
            noeud.actif = True
            noeud.save(update_fields=["actif"])
        preuve = PreuveNoeud.objects.create(
            utilisateur=utilisateur, protocole=protocole, pubkey_hex=pubkey_hex or "", node_num=node_num,
            nonce_hex=secrets.token_hex(32), code="".join(secrets.choice(ALPHABET) for _ in range(6)),
            expire_le=maintenant + VALIDITE, environment=environment)
    try:
        if _envoyer_le_code(preuve, utilisateur):
            preuve.code_par_radio = True
            preuve.save(update_fields=["code_par_radio"])
    except Exception:
        logger.exception("Preuve de nœud %s : code non déposé pour la radio.", preuve.pk)
    return preuve, True


def _signature_valable(pubkey_hex, nonce_hex, signature_hex) -> bool:
    """La signature Ed25519 du nombre tiré, par la clé du nœud. Trois écritures du même nombre
    sont admises (octets bruts, texte hexadécimal, condensé SHA-256) : selon sa version, le
    firmware signe ce qu'on lui donne ou son condensé, et aucune des trois ne se devine sans la
    clé privée."""
    import hashlib

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        cle = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pubkey_hex))
        signature = bytes.fromhex((signature_hex or "").strip())
        brut = bytes.fromhex(nonce_hex)
    except ValueError:
        return False
    if len(signature) != 64:
        return False
    for message in (brut, nonce_hex.encode(), hashlib.sha256(brut).digest()):
        try:
            cle.verify(signature, message)
            return True
        except InvalidSignature:
            continue
    return False


def _marquer_prouve(preuve, methode, maintenant):
    with transaction.atomic():
        preuve.prouve_le, preuve.methode = maintenant, methode
        preuve.save(update_fields=["prouve_le", "methode"])
        noeuds = _modele(preuve.protocole).objects.filter(utilisateur_id=preuve.utilisateur_id)
        noeuds = (noeuds.filter(pubkey_hex__iexact=preuve.pubkey_hex) if preuve.protocole == MESHCORE
                  else noeuds.filter(node_num=preuve.node_num))
        noeuds.update(prouve_le=maintenant, methode_preuve=methode, actif=True)


def confirmer(utilisateur, preuve_id, signature_hex=None, code=None) -> str:
    """Vérifie la signature ou le code. Rend la méthode retenue. Lève Refus."""
    from .models import PreuveNoeud

    preuve = PreuveNoeud.objects.filter(pk=preuve_id, utilisateur=utilisateur).first()
    if preuve is None:
        raise Refus("Preuve inconnue.", 404)
    if preuve.prouve_le:
        return preuve.methode
    maintenant = timezone.now()
    if preuve.expire_le <= maintenant:
        raise Refus("Cette preuve a expiré : demandez-en une nouvelle.")
    if not signature_hex and not code:
        raise Refus("La signature du nœud ou le code reçu par radio est attendu.")
    # L'essai est compté AVANT d'être vérifié : deux confirmations lancées ensemble n'en font
    # pas un seul.
    if not PreuveNoeud.objects.filter(pk=preuve.pk, essais__lt=ESSAIS_MAX).update(essais=F("essais") + 1):
        raise Refus("Trop d'essais sur cette preuve : demandez-en une nouvelle.", 429)
    if signature_hex:
        if preuve.protocole != MESHCORE:
            raise Refus("Ce nœud se prouve par le code reçu par radio.")
        if not _signature_valable(preuve.pubkey_hex, preuve.nonce_hex, signature_hex):
            raise Refus("Signature refusée : elle ne vient pas de ce nœud.")
        methode = SIGNATURE
    else:
        recu = "".join(str(code).split()).upper()
        if recu.startswith(PREFIXE.strip()):
            recu = recu[len(PREFIXE.strip()):]
        if not hmac.compare_digest(recu.encode(), preuve.code.encode()):
            raise Refus("Code inexact.")
        methode = CODE_RADIO
    _marquer_prouve(preuve, methode, maintenant)
    return methode


def valider_par_gestionnaire(preuve, par) -> str:
    """L'administrateur de la plateforme tient la preuve pour faite (il a vu le matériel)."""
    if not preuve.prouve_le:
        _marquer_prouve(preuve, GESTIONNAIRE, timezone.now())
    return preuve.methode


def en_clair(preuve) -> dict:
    return {
        "id": str(preuve.pk), "protocole": preuve.protocole,
        "pubkey_hex": preuve.pubkey_hex or None, "node_num": preuve.node_num,
        "prouve": bool(preuve.prouve_le), "methode": preuve.methode or None,
        "expire_le": preuve.expire_le.isoformat(), "code_par_radio": preuve.code_par_radio,
    }


def du_compte(utilisateur) -> list:
    """Où en est chaque nœud du compte : la dernière preuve de chacun, et les nœuds tenus pour
    prouvés sans preuve enregistrée (déclarés avant le 22/12/2026)."""
    from .models import NoeudMeshUtilisateur, NoeudUtilisateurMeshtastic, PreuveNoeud

    vus, lignes = set(), []
    for preuve in PreuveNoeud.objects.filter(utilisateur=utilisateur).order_by(
            F("prouve_le").desc(nulls_last=True), "-cree_le"):
        cle = (preuve.protocole, preuve.pubkey_hex or preuve.node_num)
        if cle in vus:
            continue
        vus.add(cle)
        lignes.append(en_clair(preuve))
    for protocole, modele, champ in ((MESHCORE, NoeudMeshUtilisateur, "pubkey_hex"),
                                     (MESHTASTIC, NoeudUtilisateurMeshtastic, "node_num")):
        for noeud in modele.objects.filter(utilisateur=utilisateur, actif=True):
            identite = getattr(noeud, champ)
            if (protocole, identite) in vus:
                continue
            lignes.append({
                "id": str(noeud.pk), "protocole": protocole,
                "pubkey_hex": identite if protocole == MESHCORE else None,
                "node_num": identite if protocole == MESHTASTIC else None,
                "prouve": bool(noeud.prouve_le), "methode": noeud.methode_preuve or None,
                "expire_le": None, "code_par_radio": False,
            })
    return lignes
