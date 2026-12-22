"""Photos remontées d'un satellite au central (lot F, 20/11/2026).

Les fichiers ne passent pas par la file d'événements (core/sync_outbox.py, du JSON) : une photo
d'un bien (évaluation des dégâts) ou d'un dossier, déposée sur le satellite pendant une coupure,
part ensuite par `POST /api/satellites/<id>/pieces/`, une par une, avec son empreinte SHA-256.
Le central recalcule l'empreinte des octets reçus et refuse la pièce si elle diffère : la photo
scellée au moment du constat arrive telle quelle, ou pas du tout.

Une pièce dont le bien ou le dossier n'est pas encore connu du central (son événement n'est pas
encore passé) est simplement retentée au passage suivant. Une pièce acceptée est notée
(`PieceEnvoyee`) et n'est jamais renvoyée.
"""
import hashlib
import json
import logging

logger = logging.getLogger(__name__)

PIECES_PAR_PASSAGE = 20


# ── Côté satellite ──

def a_envoyer():
    """Les photos de biens et de dossiers déposées ici et pas encore acceptées par le central."""
    from django.db.models import Q

    from .models import Document, PieceEnvoyee

    deja = PieceEnvoyee.objects.values_list("document_id", flat=True)
    return (Document.objects.filter(Q(habitation__isnull=False) | Q(dossier__isnull=False))
            .exclude(id__in=deja).order_by("date_upload")[:PIECES_PAR_PASSAGE])


def envoyer(poster):
    """Envoie les photos en attente. `poster(donnees, fichiers)` rend (code HTTP, corps JSON).
    Rend {"envoyees", "en_attente"}."""
    from .models import PieceEnvoyee

    envoyees = en_attente = 0
    for document in a_envoyer():
        try:
            with document.fichier.open("rb") as flux:
                octets = flux.read()
        except (OSError, ValueError):
            logger.warning("Photo %s illisible sur le satellite : non envoyée.", document.id)
            en_attente += 1
            continue
        donnees = {
            "id": str(document.id), "sha256": document.sha256 or hashlib.sha256(octets).hexdigest(),
            "habitation": str(document.habitation_id or ""), "dossier": str(document.dossier_id or ""),
            "auteur": str(document.auteur_id or ""), "commentaire": document.commentaire or "",
            "date_upload": document.date_upload.isoformat() if document.date_upload else "",
            "metadata_publiques": json.dumps(document.metadata_publiques or {}),
            "metadata_privees": json.dumps(document.metadata_privees or {}),
        }
        code, _corps = poster(donnees, {"fichier": (document.fichier.name.rsplit("/", 1)[-1], octets)})
        if code in (200, 201):
            PieceEnvoyee.objects.get_or_create(document_id=document.id)
            envoyees += 1
        else:
            en_attente += 1
    return {"envoyees": envoyees, "en_attente": en_attente}


# ── Côté central ──

class PieceRefusee(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def situation(objet) -> dict:
    """À qui et où est cet objet : crise, commune, institution, zone PROD/DEMO."""
    commune = getattr(objet, "commune_code", None)
    institution = getattr(objet, "institution_id", None)
    if type(objet).__name__ == "Dossier":
        origine = objet.demande or objet.information
        commune = getattr(origine, "commune_code", None)
        institution = objet.equipe.institution_id if objet.equipe_id else None
    elif type(objet).__name__ == "Mission":
        institution = [institution, *objet.equipes.values_list("institution_id", flat=True)]
    return {"crise": getattr(objet, "crise_id", None), "commune": commune, "institution": institution,
            "environment": getattr(objet, "environment", None)}


def dans_le_perimetre(satellite, crise=None, commune=None, institution=None) -> bool:
    """Un satellite n'écrit que chez son institution : une crise ou une commune de son secteur, une
    crise où elle intervient, ou ce qui lui appartient. Rien d'indiqué : rien à refuser. Les crises
    sont mémorisées sur le satellite, un lot en vise peu."""
    from .models import Commune, Crisis, ImplicationInstitution
    from .zone_scoping import _zones_par_convention

    if not (crise or commune or institution):
        return True
    if isinstance(institution, list):
        institution = next((i for i in institution if str(i) == str(satellite.institution_id)), next(filter(None, institution), None))
        if not (crise or commune or institution):
            return True
    if institution and str(institution) == str(satellite.institution_id):
        return True
    sienne = satellite.institution
    niveau = sienne.secteur_niveau_effectif or "commune"
    champ = {"commune": "commune_code", "epci": "epci_code", "departement": "departement_code",
             "region": "region_code"}.get(niveau)
    code = getattr(sienne, champ, None) if champ else None

    def commune_a_nous(codes):
        codes = [c for c in codes if c]
        if niveau == "national":
            return True
        if not codes:
            return False
        # Ce qu'une convention lui a confié descend chez lui : il peut donc le remonter.
        conventions = satellite.__dict__.setdefault("_conventions", _zones_par_convention(sienne))
        if any(("commune", c) in conventions for c in codes) or (
                departements := [c for n, c in conventions if n == "departement"]) and Commune.objects.filter(
                    code__in=codes, departement_code__in=departements).exists():
            return True
        if not code:
            return False
        return code in codes if niveau == "commune" else Commune.objects.filter(
            code__in=codes, **{champ: code}).exists()

    if commune and commune_a_nous([commune]):
        return True
    if not crise:
        return False
    memo = satellite.__dict__.setdefault("_crises_du_perimetre", {})
    if str(crise) not in memo:
        from .role_crise import _crise_chez, commune_du_point_de
        objet = Crisis.objects.filter(pk=crise).first()
        # Crise inconnue ici : la clé étrangère refusera d'elle-même. Crise que rien ne situe : on
        # ne bloque pas la remontée du satellite, qui la retenterait sans fin.
        muette = objet is not None and not (objet.zone_communes or objet.zone_departements) \
            and commune_du_point_de(objet)[0] is None
        # En exercice, un SDIS travaille sur tout le pays (zone_scoping._sdis_en_demo).
        sdis_en_demo = objet is not None and objet.environment == "DEMO" \
            and (sienne.type.code or "").upper() == "SDIS"
        memo[str(crise)] = objet is None or muette or sdis_en_demo or commune_a_nous(objet.zone_communes or []) or _crise_chez(objet, sienne) \
            or ImplicationInstitution.objects.filter(crise=objet, institution=sienne, actif=True).exists()
    return memo[str(crise)]


def recevoir(satellite, donnees, fichier):
    """Enregistre une photo envoyée par un satellite. Rend (document, créé). Lève PieceRefusee."""
    import uuid

    from django.utils.dateparse import parse_datetime

    from .models import Document, Dossier, Habitation, User

    try:
        identifiant = uuid.UUID(str(donnees.get("id")))
    except (TypeError, ValueError):
        raise PieceRefusee("id : identifiant de la pièce attendu")
    if fichier is None:
        raise PieceRefusee("fichier manquant")
    octets = fichier.read()
    empreinte = hashlib.sha256(octets).hexdigest()
    if (donnees.get("sha256") or "").lower() != empreinte:
        raise PieceRefusee("l'empreinte du fichier reçu ne correspond pas à celle du satellite")
    existant = Document.objects.filter(pk=identifiant).first()
    if existant is not None:
        if existant.sha256 != empreinte:
            raise PieceRefusee("une autre pièce porte déjà cet identifiant", code=409)
        return existant, False

    environnement = satellite.environment
    habitation = dossier = None
    if donnees.get("habitation"):
        habitation = Habitation.objects.filter(pk=donnees["habitation"]).first()
        if habitation is None:
            raise PieceRefusee("bien inconnu du central (pas encore synchronisé)", code=404)
    if donnees.get("dossier"):
        dossier = Dossier.objects.filter(pk=donnees["dossier"]).first()
        if dossier is None:
            raise PieceRefusee("dossier inconnu du central (pas encore synchronisé)", code=404)
    if habitation is None and dossier is None:
        raise PieceRefusee("une pièce se rattache à un bien ou à un dossier")
    # La zone du bien ou du dossier (22/12/2026) : une photo d'exercice, cherchée en production,
    # était refusée sans fin et bloquait les suivantes.
    for objet in (habitation, dossier):
        if objet is not None:
            lieu = situation(objet)
            environnement = lieu.pop("environment") or environnement
            if not dans_le_perimetre(satellite, **lieu):
                raise PieceRefusee("ce bien ou ce dossier n'est pas dans le périmètre du satellite", code=403)

    def _json(texte):
        try:
            valeur = json.loads(texte or "{}")
        except ValueError:
            return {}
        return valeur if isinstance(valeur, dict) else {}

    from django.core.files.base import ContentFile

    auteur = User.objects.filter(pk=donnees.get("auteur") or None).first() if donnees.get("auteur") else None
    document = Document(id=identifiant, auteur=auteur, commentaire=donnees.get("commentaire") or "", sha256=empreinte,
                        metadata_publiques=_json(donnees.get("metadata_publiques")),
                        metadata_privees=_json(donnees.get("metadata_privees")),
                        habitation=habitation, dossier=dossier, environment=environnement)
    document.fichier.save(getattr(fichier, "name", None) or f"{identifiant}.jpg", ContentFile(octets), save=False)
    document.save()
    date = parse_datetime(donnees.get("date_upload") or "")
    if date is not None:
        Document.objects.filter(pk=document.pk).update(date_upload=date)
    return document, True
