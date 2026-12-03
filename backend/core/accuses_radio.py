"""Le bouton « Reçu » des canaux radio MeshCore (03/12/2026, décision de Sylvain : « bouton reçu
discret mais efficace »).

Un message de canal a une identité que tout récepteur sait calculer : l'horodatage posé par
l'émetteur et l'empreinte du texte tel qu'il passe sur l'air (« Expéditeur: texte ») ; c'est la
`cle_radio` du pont (meshcore-bridge/bridge.py) et celle des clients MeshCore. Sa **référence**
est faite des 4 premiers caractères hexadécimaux de cette empreinte : « a3f2 ».

Accuser réception, c'est écrire sur le même canal `✓ R-a3f2` (une dizaine d'octets). Le serveur
reconnaît ce format dans les messages entendus, le rattache au message d'origine (« reçu par
SH1, CUVES-3 ») et ne l'affiche pas comme un message à part. Une seule mention par personne.

Pas de nom de personne : l'accusé porte le nom radio de l'émetteur, déjà en clair sur l'air.
"""
import hashlib
import re

from django.utils import timezone

#: « ✓ R-a3f2 », seul ou précédé du nom radio de l'émetteur (« SH1: ✓ R-a3f2 »).
FORMAT_ACCUSE = re.compile(r"^\s*(?:(?P<nom>[^:\n]{1,32}):\s*)?✓\s*R-(?P<ref>[0-9a-fA-F]{4})\s*$")
#: On ne rattache un accusé qu'à un message des dernières heures.
FENETRE_H = 12
ACCUSES_MAX = 50


def reference(horodatage, ligne):
    """La référence d'une trame : horodatage de l'émetteur (secondes) et texte complet sur l'air."""
    try:
        ts = int(horodatage)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(ts.to_bytes(4, "little", signed=False) + (ligne or "").encode("utf-8")).hexdigest()[:4]


def reference_de_cle_radio(cle_radio):
    """« 1796295233:a3f2b1c0 » (bridge.cle_radio) → « a3f2 »."""
    if not cle_radio or ":" not in str(cle_radio):
        return None
    empreinte = str(cle_radio).split(":", 1)[1]
    return empreinte[:4].lower() if re.fullmatch(r"[0-9a-fA-F]{4,}", empreinte) else None


def texte_accuse(ref):
    return f"✓ R-{ref}"


def lire(contenu):
    """(nom radio ou None, référence) si le message est un accusé, sinon None."""
    m = FORMAT_ACCUSE.match(contenu or "")
    if not m:
        return None
    return (m.group("nom") or "").strip() or None, m.group("ref").lower()


def rattacher(canal, contenu, nom_par_defaut=""):
    """Si `contenu` est un accusé, l'ajoute au message d'origine de ce canal et le rend ;
    sinon None. Un accusé qui ne correspond à rien est quand même absorbé (rendu sans message) :
    il n'a rien à faire dans le fil."""
    from .models import MessageCanalMeshCore

    lu = lire(contenu)
    if lu is None:
        return None
    nom, ref = lu
    nom = nom or nom_par_defaut or "?"
    depuis = timezone.now() - timezone.timedelta(hours=FENETRE_H)
    candidats = MessageCanalMeshCore.objects.filter(canal=canal, date_creation__gte=depuis) \
        .exclude(references_radio=[]).order_by("-date_creation").only("id", "references_radio", "accuses")
    for message in candidats:
        if ref in (message.references_radio or []):
            accuses = list(message.accuses or [])
            if all(a.get("nom") != nom for a in accuses) and len(accuses) < ACCUSES_MAX:
                accuses.append({"nom": nom, "le": timezone.now().isoformat()})
                MessageCanalMeshCore.objects.filter(pk=message.pk).update(accuses=accuses)
            return message
    return False
