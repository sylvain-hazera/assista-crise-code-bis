"""Émission brute d'un message de canal MeshCore (03/12/2026).

Une passerelle n'a plus besoin d'installer un canal dans un emplacement de sa radio pour y
parler : le serveur construit le paquet tel qu'il passe sur l'air, et la radio l'émet tel quel par
`CMD_SEND_RAW_PACKET` (code 65, firmware compagnon v1.16 et plus ; wadamesh aussi). La réception,
elle, se fait déjà sans emplacement : le pont déchiffre le journal brut (décodage logiciel).

Vérifié le 03/12/2026 sur les radios de Sylvain : un paquet construit ici, sur un canal installé
sur aucune radio, est relayé par le répéteur SH2 et déchiffré par le T-Deck ; le code de région
calculé ici est celui que pose le firmware (`9e83` pour la même charge), et un paquet émis par le
firmware est reproduit à l'octet près (voir les tests).

C'est l'opération inverse de `decodeur_meshcore.dechiffrer_canal`, avec les mêmes détails :
AES-128 **ECB**, texte complété par des zéros ; MAC = 2 premiers octets du HMAC-SHA256 dont le
secret est la clé suivie de 16 octets nuls ; un octet de hash du canal (SHA-256 de la clé) en tête.

**Région** (firmware `TransportKeyStore::calcTransportCode`) : code = 2 premiers octets du
HMAC-SHA256, clé de région (16 premiers octets du SHA-256 de « #fr »), sur le type de charge puis
la charge ; 0000 et FFFF sont réservés. Le second code reste à zéro, comme dans le firmware
(« REVISIT: set to 'home' Region »).
"""
import hashlib
import hmac
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .decodeur_meshcore import hash_canal

TYPE_GRP_TXT = 0x05
ROUTE_INONDATION_TRANSPORT = 0x00
ROUTE_INONDATION = 0x01
#: Octet de chemin d'un paquet qui part : aucun saut, hash de relais sur deux octets (mode du
#: réseau observé le 03/12/2026 : les répéteurs y ajoutent leur préfixe de deux octets).
CHEMIN_VIDE = 0x40
#: Charge d'un paquet (firmware MeshCore.h, MAX_PACKET_PAYLOAD).
CHARGE_MAX = 184
#: Octets d'empreinte d'un paquet (firmware MAX_HASH_SIZE).
OCTETS_EMPREINTE = 8


class MessageTropLong(ValueError):
    """Le texte chiffré ne tient pas dans un paquet : il faut le découper avant."""


def cle_region(nom):
    """Clé de transport d'une région : 16 premiers octets du SHA-256 de « #nom »."""
    return hashlib.sha256(("#" + (nom or "").lstrip("#").lower()).encode("utf-8")).digest()[:16]


#: Les régions radio des régions françaises (19/12/2026), par canal régional : un message sur
#: « #fr-naq » part dans la région fr-naq, pas dans la région par défaut (« fr ») — un répéteur ne
#: relaie que les régions qu'il déclare. Noms sans « # », codes ISO 3166-2 en minuscules
#: (règles de nommage Gaulix, gaulix.fr, 12/12/2026) : la Corse est « fr-20r », pas « fr-cor ».
#: Le firmware ignore un « # » en tête du nom ; la clé est toujours celle de « #nom ».
REGION_DES_CANAUX_REGIONAUX = {
    "fr-ara": "fr-ara", "fr-bfc": "fr-bfc", "fr-bre": "fr-bre", "fr-cvl": "fr-cvl", "fr-cor": "fr-20r",
    "fr-20r": "fr-20r", "fr-ges": "fr-ges", "fr-hdf": "fr-hdf", "fr-idf": "fr-idf", "fr-nor": "fr-nor",
    "fr-naq": "fr-naq", "fr-occ": "fr-occ", "fr-pdl": "fr-pdl", "fr-pac": "fr-pac",
}


def normaliser_region(texte):
    """« #FR-33 » -> « fr-33 » ; vide -> « ». ValueError si ce n'est pas un nom de région radio
    (minuscules, chiffres, tirets ; 30 caractères au plus). Le « # » est ôté : le firmware
    l'ignore dans un nom de région. Les régions privées (« $nom ») ne sont pas prises en charge."""
    import re

    nom = (texte or "").strip().lstrip("#").strip().lower()
    if nom and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,29}", nom):
        raise ValueError("Une région radio : lettres, chiffres et tirets, par exemple « fr-33 ».")
    return nom


def region_par_defaut_du_canal(nom_canal, departement_code=""):
    """La région proposée pour un canal d'alerte : celle qu'il nomme (#fr-naq), sinon celle de son
    département (fr-33), sinon aucune (région par défaut de l'émission)."""
    nommee = region_du_canal(nom_canal, None)
    if nommee:
        return nommee
    from .territoires import TERRITOIRES
    if departement_code in TERRITOIRES:   # Nouvelle-Calédonie : « nc » (19/12/2026)
        return TERRITOIRES[departement_code].region_meshcore
    return f"fr-{departement_code.lower()}" if departement_code else ""


def region_du_canal(nom_canal, defaut):
    """La région radio où émettre sur ce canal : celle qu'il nomme (#fr-naq -> fr-naq), sinon
    `defaut`."""
    nom = (nom_canal or "").strip().lower().lstrip("#")
    return REGION_DES_CANAUX_REGIONAUX.get(nom, defaut)


def code_region(cle, type_charge, charge):
    code = int.from_bytes(hmac.new(cle, bytes([type_charge]) + charge, hashlib.sha256).digest()[:2], "little")
    if code == 0:
        code = 1
    elif code == 0xFFFF:
        code = 0xFFFE
    return code.to_bytes(2, "little")


def charge_canal(cle, expediteur, texte, horodatage):
    """La charge GRP_TXT : hash du canal, MAC, puis « horodatage (4 LE) + drapeaux (0) +
    "expéditeur: texte" » chiffré. `cle` : 16 octets."""
    if len(cle) != 16:
        raise ValueError("Une clé de canal MeshCore fait 16 octets.")
    corps = f"{expediteur}: {texte}" if expediteur else texte
    clair = struct.pack("<I", int(horodatage) & 0xFFFFFFFF) + b"\x00" + corps.encode("utf-8")
    clair += b"\x00" * (-len(clair) % 16)
    chiffreur = Cipher(algorithms.AES(cle), modes.ECB()).encryptor()
    chiffre = chiffreur.update(clair) + chiffreur.finalize()
    mac = hmac.new(cle + b"\x00" * 16, chiffre, hashlib.sha256).digest()[:2]
    charge = bytes([hash_canal(cle)]) + mac + chiffre
    if len(charge) > CHARGE_MAX:
        raise MessageTropLong(f"{len(charge)} octets chiffrés, au plus {CHARGE_MAX} par paquet.")
    return charge


def paquet_canal(cle, expediteur, texte, horodatage, region="fr"):
    """Le paquet complet, tel qu'il passe sur l'air et tel que `CMD_SEND_RAW_PACKET` le prend.
    Avec une région : inondation à codes de transport ; sans : inondation simple."""
    charge = charge_canal(cle, expediteur, texte, horodatage)
    if region:
        entete = bytes([TYPE_GRP_TXT << 2 | ROUTE_INONDATION_TRANSPORT])
        return entete + code_region(cle_region(region), TYPE_GRP_TXT, charge) + b"\x00\x00" + bytes([CHEMIN_VIDE]) + charge
    return bytes([TYPE_GRP_TXT << 2 | ROUTE_INONDATION, CHEMIN_VIDE]) + charge


def empreinte_charge(type_charge, charge):
    """L'empreinte d'un paquet (firmware `Packet::calculatePacketHash`) : SHA-256 du type puis de
    la charge, 8 octets. Les relais ne la changent pas : c'est par elle qu'on reconnaît l'écho de
    nos propres paquets entendus par les passerelles et les observateurs."""
    return hashlib.sha256(bytes([type_charge]) + charge).digest()[:OCTETS_EMPREINTE].hex()


def empreinte_paquet(paquet):
    """Empreinte d'un paquet complet (en-tête, codes, chemin, charge)."""
    entete = paquet[0]
    position = 1 + (4 if entete & 0x03 in (0x00, 0x03) else 0)
    octet_chemin = paquet[position]
    position += 1 + (octet_chemin & 0x3F) * ((octet_chemin >> 6) + 1)
    return empreinte_charge((entete >> 2) & 0x0F, paquet[position:])
