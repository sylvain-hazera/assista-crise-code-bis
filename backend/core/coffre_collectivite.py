"""Le coffre de la collectivité : ce que l'APK pilotage garde hors ligne (04/12/2026).

Demande de Sylvain du 04/12/2026 : que la tablette de pilotage puisse décider sans réseau, avec
les données de **sa** collectivité, chiffrées et protégées en cas de vol.

**Contenu** : le plan communal tel que le PDF du PCS le rassemble (`document_pcs.rassembler` :
annuaire de crise, fonctions et fiches réflexes, moyens d'alerte, astreintes, lieux d'accueil,
sites sensibles, équipes, intervenants, stocks et matériels, risques, plans). Même source, donc
même diffusion restreinte, et les téléphones ne sortent qu'en zone réelle.

**Registre des personnes vulnérables** : jamais nominatif sur la tablette (décision du
04/12/2026). Seulement des comptes par quartier et par catégorie, sur les inscrits actifs, et
seulement pour qui a le droit de lire le registre (`filter_personnes_vulnerables_queryset`). Une
case de moins de `SEUIL_COMPTE` personnes s'affiche « moins de 3 » : un compte de 1 dans un petit
quartier désignerait quelqu'un.

**Péremption** : `DUREE_VIE` (90 jours, décision du 04/12/2026) sans contact avec le serveur, la
tablette efface son coffre d'elle-même. Chaque contact (même « inchangé ») repousse l'échéance.

**Tablette perdue** : `AppareilMobile.perdu_le`. Le serveur répond alors `effacer` à la tablette,
ici comme à sa présentation (`mon-appareil/`).
"""
import datetime
import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

DUREE_VIE = datetime.timedelta(days=90)
SEUIL_COMPTE = 3
SANS_QUARTIER = "Sans quartier"
SANS_CATEGORIE = "Sans catégorie"
PARTIES_PCS = ("commune", "dossier", "fonctions", "moyens_alerte", "astreintes", "organisation", "annuaire",
               "ressources", "enjeux", "points", "equipes", "stock_reel", "appareils", "risques", "dispositifs", "zones")


def comptes_vulnerables(request, institution):
    """[{quartier, categorie, nombre, moins_de}] : `nombre` vaut None et `moins_de` SEUIL_COMPTE
    quand la case compte moins de SEUIL_COMPTE personnes. Aucun nom, aucune adresse. None si
    l'appelant n'a pas le droit de lire le registre."""
    from .models import PersonneVulnerable
    from .vulnerabilites import filter_personnes_vulnerables_queryset

    qs = filter_personnes_vulnerables_queryset(
        request, PersonneVulnerable.objects.filter(institution_declarante=institution, actif=True))
    cases: dict[tuple[str, str], int] = {}
    lisible = False
    # Les clés étrangères seulement (zone, catégories) : jamais une colonne chiffrée.
    for quartier, categorie in qs.values_list("zone__nom", "categories__nom"):
        lisible = True
        cle = (quartier or SANS_QUARTIER, categorie or SANS_CATEGORIE)
        cases[cle] = cases.get(cle, 0) + 1
    if not lisible and not _peut_lire_registre(request, institution):
        return None
    return [
        {"quartier": q, "categorie": c, "nombre": n if n >= SEUIL_COMPTE else None,
         "moins_de": None if n >= SEUIL_COMPTE else SEUIL_COMPTE}
        for (q, c), n in sorted(cases.items(), key=lambda e: (e[0][0] == SANS_QUARTIER, e[0][0].casefold(), e[0][1].casefold()))
    ]


def _peut_lire_registre(request, institution):
    """Registre vide : liste vide si l'appelant aurait le droit de le lire, None sinon (mêmes
    conditions que la branche mairie de `filter_personnes_vulnerables_queryset`)."""
    from .models import UserRole
    from .permissions import get_active_environment, get_effective_role
    from .vulnerabilites import detient_le_registre, engagement_secret_signe, habilitation_active

    user = request.user
    if not engagement_secret_signe(user):
        return False
    role = get_effective_role(request)
    if role == UserRole.ADMINISTRATOR:
        return True
    return bool(role == UserRole.LOCAL_AUTHORITY and detient_le_registre(institution)
                and getattr(user, "institution_id", None) == institution.id
                and habilitation_active(user, institution, get_active_environment(request)) is not None)


def _iso(valeur):
    return json.loads(json.dumps(valeur, cls=DjangoJSONEncoder))


def contenu(request, institution, environment, nommer):
    """Le coffre complet, prêt à servir. `version` ne dépend que du contenu : la même version
    répondue deux fois veut dire « rien n'a changé »."""
    from . import document_pcs
    from .models import Commune

    commune = Commune.objects.filter(code=institution.commune_code).first() if institution.commune_code else None
    tout = document_pcs.rassembler(institution, environment, nommer)
    # Ce qui sert à décider en crise, rien de plus (minimisation) : pas les révisions, les
    # exercices, les manques ni les cartes (la tablette a ses propres cartes hors ligne).
    pcs = {cle: tout.get(cle) for cle in PARTIES_PCS}
    corps = {
        "institution": {"nom": institution.nom, "commune": commune.nom if commune else "",
                        "commune_code": institution.commune_code or "",
                        "departement": institution.departement_code or (commune.departement_code if commune else "") or ""},
        "pcs": _iso(pcs),
        "vulnerables": comptes_vulnerables(request, institution),
    }
    version = hashlib.sha256(json.dumps(corps, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {**corps, "version": version}


def echeance(maintenant=None):
    return (maintenant or timezone.now()) + DUREE_VIE
