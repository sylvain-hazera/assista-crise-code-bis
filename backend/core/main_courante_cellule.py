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
from django.db import IntegrityError, transaction
from django.db.models import Max

CATEGORIES = ("INFORMATION", "DECISION", "ACTION", "POINT")
IMPORTANCES = ("NORMALE", "IMPORTANTE", "CRITIQUE")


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
