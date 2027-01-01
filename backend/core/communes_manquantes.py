"""Reprise des fiches enregistrées sans commune (31/12/2026).

La commune d'une fiche se déduit de sa position à l'enregistrement, par un service extérieur.
S'il ne répond pas à ce moment-là, la fiche reste sans commune : aucune mairie ne la voit, et
rien ne le disait. Cette reprise la retente à chaque passage de `relever_sources_ouvertes`
(toutes les dix minutes), avec un nombre d'appels plafonné ; un même point n'est redemandé
qu'après six heures (core/geo_lookup.py). Une fiche encore sans commune au bout d'un jour est
signalée une fois à son auteur et aux administrateurs, à condition d'avoir vraiment été cherchée :
le 01/01/2027, 98 fiches fictives en attente de leur tour ont été annoncées introuvables alors
que la recherche les a toutes trouvées ensuite. Les fiches de DEMO n'alertent pas les
administrateurs."""
import logging
from collections import Counter, defaultdict, namedtuple

from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

#: Appels au service de géocodage, au plus, par passage.
APPELS_PAR_PASSAGE = 20
#: Fiches relues par modèle et par passage, les plus récentes d'abord.
FICHES_PAR_MODELE = 500
DELAI_SIGNALEMENT = timezone.timedelta(days=1)
#: Au-delà, l'auteur n'est plus dérangé : l'administrateur seul est prévenu.
AUTEUR_PREVENU_JUSQU_A = timezone.timedelta(days=30)
SIGNALE_UNE_FOIS_S = 180 * 24 * 3600

Suivi = namedtuple("Suivi", "modele libelle date auteur crise filtre")

SUIVIS = (
    Suivi("LotAnimaux", "animaux d'élevage", "date_creation", "cree_par", "crise", {"actif": True}),
    Suivi("AccueilAnimaux", "lieu d'accueil d'animaux", "date_creation", "cree_par", "crise", {"actif": True}),
    Suivi("SignalementAnimaux", "signalement d'animaux", "date_signalement", "signale_par", "crise", {}),
    Suivi("Request", "demande d'aide", "created_at", "author", "crisis", {"actif": True}),
    Suivi("Offer", "offre d'aide", "created_at", "author", "crisis", {"actif": True}),
    Suivi("Information", "signalement", "created_at", "author", "crisis", {"actif": True}),
    Suivi("DeclarationSecurite", "déclaration « en sécurité »", "date_declaration", None, "crise", {}),
    Suivi("PointageTerrain", "pointage de terrain", "date_creation", "auteur", "crise", {}),
    Suivi("Habitation", "habitation", "date_creation", None, "crise", {"fusionne_dans": None}),
    Suivi("SignalementPEI", "signalement de point d'eau", "cree_le", "auteur", "crise", {"statut": "A_VALIDER"}),
)


def _a_reprendre(suivi):
    from . import models

    return (getattr(models, suivi.modele).objects
            .filter(Q(commune_code__isnull=True) | Q(commune_code=""), location__isnull=False, **suivi.filtre)
            .filter(Q(**{f"{suivi.crise}__isnull": True}) | Q(**{f"{suivi.crise}__end_date__isnull": True}))
            .order_by(f"-{suivi.date}"))


def _completer_fiche(fiche, suivi) -> bool:
    from .geo_lookup import commune_code_from_point, commune_secteur_codes

    code = commune_code_from_point(fiche.location)
    if not code:
        return False
    champs = {f.name for f in fiche._meta.concrete_fields}
    valeurs = {"commune_code": code}
    valeurs.update({c: v for c, v in (commune_secteur_codes(code) or {}).items() if c in champs and v})
    if suivi.modele == "SignalementAnimaux" and fiche.crise_id is None:
        from .elevage import crise_de_la_commune
        crise = crise_de_la_commune(code, fiche.environment)
        if crise is not None:
            valeurs["crise"] = crise
    for champ, valeur in valeurs.items():
        setattr(fiche, champ, valeur)
    fiche.save(update_fields=list(valeurs))
    if suivi.modele == "LotAnimaux":
        from .elevage import avertir_lot_hors_ordre
        avertir_lot_hors_ordre(fiche)
    return True


def _cherchee(fiche, maintenant) -> bool:
    """La position a-t-elle été cherchée depuis deux jours ? Sinon elle attend son tour (plafond
    d'appels par passage) : rien ne permet encore de la dire introuvable."""
    from .models import PointCommune

    return PointCommune.objects.filter(
        lat=round(fiche.location.y, 4), lon=round(fiche.location.x, 4), commune__isnull=True,
        derniere_tentative__gte=maintenant - 2 * DELAI_SIGNALEMENT).exists()


def completer(appels=APPELS_PAR_PASSAGE, maintenant=None) -> dict:
    """Un passage : complète ce qui peut l'être, puis signale ce qui reste. Rend le compte."""
    from . import geo_lookup

    maintenant = maintenant or timezone.now()
    trouvees, restantes = defaultdict(Counter), []
    completees = 0
    geo_lookup.reset_resolution_budget(appels)
    try:
        for suivi in SUIVIS:
            for fiche in _a_reprendre(suivi)[:FICHES_PAR_MODELE]:
                try:
                    if _completer_fiche(fiche, suivi):
                        completees += 1
                        crise = getattr(fiche, suivi.crise, None)
                        essai = bool(crise is not None and crise.essai)
                        trouvees[(fiche.commune_code, fiche.environment, essai)][suivi.libelle] += 1
                        continue
                except Exception:  # noqa: BLE001 - une fiche en échec n'arrête pas les autres
                    logger.exception("Commune non complétée : %s %s", suivi.modele, fiche.pk)
                if maintenant - getattr(fiche, suivi.date) >= DELAI_SIGNALEMENT and _cherchee(fiche, maintenant):
                    restantes.append((suivi, fiche))
    finally:
        geo_lookup._budget.remaining = None   # sans limite hors requête, comme avant
    for (commune, environment, essai), comptes in trouvees.items():
        _prevenir_la_mairie(commune, environment, essai, comptes)
    return {"completees": completees, "sans_commune": len(restantes), "signalees": _signaler(restantes)}


def _liste(comptes) -> str:
    return ", ".join(f"{libelle} ({n})" for libelle, n in sorted(comptes.items()))


def _prevenir_la_mairie(commune, environment, essai, comptes):
    """À l'enregistrement, personne n'a pu être prévenu : la commune n'était pas connue."""
    from .circuit_eau import MARQUE_ESSAI
    from .contacts_mairie import contacts_de_la_mairie
    from .notifications_application import prevenir

    try:
        for utilisateur, mairie in contacts_de_la_mairie(commune, environment):
            prevenir(utilisateur, f"{MARQUE_ESSAI + ' ' if essai else ''}Fiches rattachées à votre commune",
                     f"Enregistrées plus tôt sans commune, elles vous sont maintenant visibles : {_liste(comptes)}.",
                     lien="/admin/dashboard", institution=mairie, environment=environment)
    except Exception:  # noqa: BLE001
        logger.exception("Mairie %s non prévenue des fiches complétées", commune)


def _signaler(restantes) -> int:
    from .notifications_application import prevenir, prevenir_administrateurs
    from .une_fois import premiere_fois

    comptes = defaultdict(Counter)
    for suivi, fiche in restantes:
        if not premiere_fois(f"sans-commune:{suivi.modele}:{fiche.pk}", SIGNALE_UNE_FOIS_S):
            continue
        comptes[fiche.environment][suivi.libelle] += 1
        recente = timezone.now() - getattr(fiche, suivi.date) <= AUTEUR_PREVENU_JUSQU_A
        auteur = getattr(fiche, suivi.auteur, None) if suivi.auteur and recente else None
        if auteur is not None:
            prevenir(auteur, "Position à vérifier",
                     f"La commune de votre fiche ({suivi.libelle}) n'a pas pu être trouvée d'après sa position : "
                     "aucune mairie ne la voit pour l'instant. Vérifiez l'emplacement indiqué sur la carte.",
                     environment=fiche.environment)
    for environment, par_type in comptes.items():
        if environment != "PROD":
            continue
        prevenir_administrateurs("Fiches sans commune",
                                 f"Depuis plus d'un jour, aucune mairie ne voit ces fiches : {_liste(par_type)}. "
                                 "Leur position ne correspond à aucune commune connue.",
                                 lien="/admin/dashboard", environment=environment)
    return sum(sum(c.values()) for c in comptes.values())
