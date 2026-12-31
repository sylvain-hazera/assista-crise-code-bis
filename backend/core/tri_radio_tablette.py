"""Trier ce qu'une tablette Pilotage a entendu hors connexion (31/12/2026).

Consigne de Sylvain : la tablette remonte tout ce qu'elle entend ; c'est au serveur de savoir quoi
va où, et d'éviter les doublons. Ces messages arrivent par le dépôt de la main courante (origine
« radio »), au retour du réseau, avec leur heure d'écoute :

- **canal ouvert à tous** (#test, Public, Gaulix…) : au journal radio du canal, là où les passerelles
  rangent déjà les leurs, et une seule fois. Rien dans la main courante de la cellule ;
- **canal que la plateforme ne connaît pas**, ou écoute en formation : gardé dans la main courante,
  à part du fil (`main_courante_cellule.est_radio_publique`) : jamais perdu ;
- **direct, équipe, crise, ⚑ ou SOS** : au fil de la cellule, une seule fois même si deux tablettes
  l'ont entendu.
"""
import datetime
import re
from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from .conversations import normaliser
from .main_courante_cellule import CanauxOperationnels, _nom_canal, est_radio_publique

_MESSAGE = re.compile(r"^Reçu par radio sur « ?(?P<canal>.*?) ?»(?: de (?P<de>.{1,60}?))? : (?P<texte>.*)$", re.DOTALL)
_NOEUD_MESHTASTIC = re.compile(r"^!([0-9a-fA-F]{8})$")
#: Une passerelle et une tablette datent la même écoute à quelques minutes près.
FENETRE_CANAL = datetime.timedelta(minutes=10)
#: Au fil de la cellule on fond moins : deux « bien reçu » à cinq minutes sont deux messages.
FENETRE_FIL = datetime.timedelta(minutes=2)


def _cle_canal(nom) -> str:
    # « Public Channel » (application) et « Public » (serveur) : le même canal.
    n = _nom_canal(nom)
    return "public" if n.startswith("public") else n


def _canaux_generaux(nom):
    """Les canaux de ce nom qui ne sont à personne en particulier : [(canal, modèle de message, protocole)]."""
    from .models import CanalMeshCore, CanalMeshtastic, MessageCanalMeshCore, MessageCanalMeshtastic
    libre = Q(actif=True, crise__isnull=True, equipe__isnull=True, institution__isnull=True)
    return [(canal, messages, protocole)
            for modele, messages, protocole in ((CanalMeshCore, MessageCanalMeshCore, "MESHCORE"),
                                                (CanalMeshtastic, MessageCanalMeshtastic, "MESHTASTIC"))
            for canal in modele.objects.filter(libre) if _cle_canal(canal.nom) == _cle_canal(nom)]


def _deja_au_journal_radio(modele, canal, textes, entendu) -> bool:
    from .models import DirectionMessageMesh
    voisins = modele.objects.filter(canal=canal, direction=DirectionMessageMesh.ENTRANT,
                                    date_creation__range=(entendu - FENETRE_CANAL, entendu + FENETRE_CANAL))
    return any(normaliser(m.contenu) in textes for m in voisins)


def ranger_canal_ouvert(contenu, entendu, environment) -> bool:
    """Vrai si ce message d'un canal ouvert est désormais au journal radio (déjà connu, ou ajouté) ;
    faux s'il doit rester dans la main courante, à part. À appeler dans une transaction."""
    from .doublons_radio import verrouiller
    from .models import DirectionMessageMesh, StatutMessageMesh

    lu = _MESSAGE.match(contenu)
    if lu is None:
        return False
    de, texte = (lu["de"] or "").strip(), lu["texte"].strip()
    signe = f"{de}: {texte}" if de else texte
    textes = {normaliser(texte), normaliser(signe)}
    # MeshCore écrit l'auteur dans le texte ; Meshtastic le donne à part.
    trouves = sorted(_canaux_generaux(lu["canal"]), key=lambda t: (t[2] == "MESHTASTIC") != bool(de))
    for canal, modele, protocole in trouves:
        verrouiller(protocole, canal)
        if _deja_au_journal_radio(modele, canal, textes, entendu):
            return True
    # Une écoute faite en formation n'écrit pas dans le journal réel.
    trouves = [t for t in trouves if t[0].environment == environment]
    if not trouves:
        return False
    canal, modele, protocole = trouves[0]
    champs = {}
    noeud = _NOEUD_MESHTASTIC.match(de)
    if protocole == "MESHTASTIC" and noeud:
        champs["contact_node_num"], signe = int(noeud.group(1), 16), texte
    message = modele.objects.create(canal=canal, direction=DirectionMessageMesh.ENTRANT, contenu=signe,
                                    statut=StatutMessageMesh.RECU, environment=canal.environment, **champs)
    modele.objects.filter(pk=message.pk).update(date_creation=entendu)
    return True


def trier(institution, crise, contenu, entendu, environment):
    """Où va cette entrée : `("CANAL", None)` rangée au journal radio, `("DOUBLON", entrée)` déjà au
    fil, `("FIL", None)` à écrire dans la main courante. À appeler dans une transaction."""
    from .doublons_radio import verrouiller
    from .models import JournalCollectivite

    contenu, entendu = (contenu or "").strip(), min(entendu or timezone.now(), timezone.now())
    if est_radio_publique(SimpleNamespace(origine="radio", contenu=contenu), CanauxOperationnels()):
        if ranger_canal_ouvert(contenu, entendu, environment):
            return "CANAL", None
    verrouiller("MAIN-COURANTE", crise)
    cible = normaliser(contenu)
    for entree in JournalCollectivite.objects.filter(
            institution=institution, crise=crise,
            date_evenement__range=(entendu - FENETRE_FIL, entendu + FENETRE_FIL)):
        # Origine et contenu sont chiffrés : comparés ici, jamais en SQL.
        if entree.origine == "radio" and normaliser(entree.contenu) == cible:
            return "DOUBLON", entree
    return "FIL", None
