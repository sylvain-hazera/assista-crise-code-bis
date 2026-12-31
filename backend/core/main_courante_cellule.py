"""Écrire à la main courante d'une cellule de crise (29/11/2026).

La main courante (`JournalCollectivite`) est le fil chronologique de la cellule : le guide PCS
2024 (annexe 8) demande qu'elle enregistre les informations reçues ET les décisions et actions,
chaque entrée avec au minimum son heure et son origine ; l'instruction de gestion de crise du
ministère de la Justice (annexe 4) y ajoute un numéro, une catégorie, une priorité, un statut et
une échéance. Toute écriture -- saisie à la main ou faite par l'application quand la cellule
décide, change de posture, reçoit une alerte… -- passe par `ecrire`, qui numérote sans trou ni
doublon par crise et par institution.

Le contenu est chiffré. La trace d'audit qui accompagne une écriture ne le recopie jamais (voir
serializers.commentaire_de_main_courante) : `AuditLog.commentaire` n'est pas chiffré.
"""
import re

from django.db import IntegrityError, transaction
from django.db.models import Max, Q

CATEGORIES = ("INFORMATION", "DECISION", "ACTION", "POINT")
IMPORTANCES = ("NORMALE", "IMPORTANTE", "CRITIQUE")


#: Ce qu'une tablette Pilotage recopiait hors connexion d'un canal entendu (origine « radio »).
_ENTENDU_SUR_CANAL = re.compile(r"^Reçu par radio sur « ?(.*?) ?»")
#: Canaux par défaut de Meshtastic : tout le monde y est.
_CANAUX_PAR_DEFAUT = {"", "longfast", "longslow", "longmoderate", "longturbo", "mediumfast", "mediumslow",
                      "shortfast", "shortslow", "shortturbo"}
#: Étiquette des messages de l'application, et appel au secours.
MARQUES_OPERATIONNELLES = ("⚑", "🆘", "SOS")
_CANAUX_ANNONCES = {"ac-crises", "fr_emcom", "accrises"}


def _nom_canal(nom) -> str:
    return (nom or "").strip().removeprefix("#").strip().lower()


def est_canal_ouvert(nom) -> bool:
    """Canal que n'importe qui peut lire : « # » (clé tirée du nom), Public, Gaulix, canaux par défaut.
    Voir core/tri_radio_tablette.py, qui range ce que les tablettes remontent."""
    n = _nom_canal(nom)
    if n in _CANAUX_ANNONCES or n.startswith("ac-"):
        return False
    return (nom or "").strip().startswith("#") or n.startswith(("public", "fr_")) or n in _CANAUX_PAR_DEFAUT


class CanauxOperationnels:
    """Les canaux rattachés à une crise ou à une équipe, lus une fois par réponse."""

    def __init__(self):
        self._noms = None

    def __contains__(self, nom):
        if self._noms is None:
            from .models import CanalMeshCore, CanalMeshtastic
            rattache = Q(crise__isnull=False) | Q(equipe__isnull=False)
            self._noms = {_nom_canal(n) for modele in (CanalMeshCore, CanalMeshtastic)
                          for n in modele.objects.filter(rattache).values_list("nom", flat=True)}
        return _nom_canal(nom) in self._noms


def est_radio_publique(entree, canaux) -> bool:
    """31/12/2026 : 228 entrées sur 231 venaient de canaux ouverts (#test, Public…) et noyaient le
    travail de la cellule. Elles restent consultables, à part ; direct, équipe et crise restent au fil."""
    if entree.origine != "radio":
        return False
    contenu = entree.contenu or ""
    if any(marque in contenu for marque in MARQUES_OPERATIONNELLES):
        return False   # faute de mieux, un message de crise part parfois sur un canal public
    trouve = _ENTENDU_SUR_CANAL.match(contenu)
    return bool(trouve and est_canal_ouvert(trouve.group(1)) and trouve.group(1) not in canaux)


def prochain_numero(crise, institution) -> int:
    from .models import JournalCollectivite
    dernier = (JournalCollectivite.objects.filter(crise=crise, institution=institution)
               .aggregate(m=Max("numero"))["m"])
    return (dernier or 0) + 1


def ecrire(institution, crise, auteur, contenu, *, categorie="INFORMATION", importance="NORMALE",
           origine="", lien=None, environment=None, automatique=True, date_evenement=None,
           cle_client=None):
    """Ajoute une entrée numérotée. `lien` : l'objet de la cellule qui l'a produite (instance de
    modèle) ou un couple (type, id). Deux écritures simultanées ne prennent jamais le même
    numéro : la contrainte d'unicité refuse la seconde, qui reprend le numéro suivant."""
    from .models import JournalCollectivite

    if categorie not in CATEGORIES:
        categorie = "INFORMATION"
    if importance not in IMPORTANCES:
        importance = "NORMALE"
    lien_type, lien_id = "", ""
    if isinstance(lien, tuple):
        lien_type, lien_id = lien[0], str(lien[1])
    elif lien is not None:
        lien_type, lien_id = type(lien).__name__, str(lien.pk)
    for _essai in range(5):
        try:
            with transaction.atomic():
                return JournalCollectivite.objects.create(
                    institution=institution, crise=crise, auteur=auteur, contenu=(contenu or "")[:4000],
                    numero=prochain_numero(crise, institution), categorie=categorie, importance=importance,
                    origine=(origine or "")[:300], lien_type=lien_type[:40], lien_id=lien_id[:64],
                    automatique=automatique, environment=environment or getattr(crise, "environment", None),
                    date_evenement=date_evenement, cle_client=cle_client or None,
                )
        except IntegrityError:
            # Une entrée hors connexion déjà reçue (même clé) : on la rend, sans doublon.
            if cle_client:
                deja = JournalCollectivite.objects.filter(institution=institution, cle_client=cle_client).first()
                if deja is not None:
                    return deja
            continue
    raise IntegrityError("Numérotation de la main courante impossible après 5 essais.")
