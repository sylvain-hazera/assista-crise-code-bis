"""Le rôle de l'appelant sur une crise, en un seul endroit (15/12/2026).

Constat de Sylvain : « une AASC non membre de la crise peut voir le détail de la crise. Elle ne
devrait pas tout voir et pas avoir tous les pouvoirs. » Chaque action décidait jusqu'ici avec sa
propre règle. Certaines comptaient le responsable d'une déclaration encore en attente, voire
refusée. D'autres acceptaient n'importe quelle implication, ou ne vérifiaient rien. Une
association pouvait se désigner responsable, puis modifier, clôturer ou exporter la crise.

Quatre rôles, du plus fort au plus faible :

- **GESTIONNAIRE** : la collectivité qui pilote, ou l'administrateur. Ce sont :
  - l'auteur de la crise ;
  - un membre d'une institution publique (mairie, EPCI, département, préfecture, SDIS…) dont
    l'implication est validée, hors renfort ;
  - une autorité publique qui a un territoire dans la zone de la crise ;
  - une association qui agit pour une collectivité par délégation de gestion permanente
    (core/delegation_gestion.py) : elle tient alors les droits de cette collectivité.
- **ACTEUR** : institution acceptée pour intervenir (association, ou commune en renfort). Elle
  agit sur ses communes acceptées et ses thèmes (core/accords_communes.py).
- **EN_ATTENTE** : sa proposition attend la réponse des mairies.
- **AUCUN** : le public. Il voit le résumé de la crise, « À qui s'adresser » et peut proposer
  son aide.

Être nommé responsable d'une déclaration ne donne plus rien par soi-même : seul compte le
statut validé de l'implication.
"""
from .models import ImplicationInstitution, StatutImplication, TypeImplication, UserRole

GESTIONNAIRE = "GESTIONNAIRE"
ACTEUR = "ACTEUR"
EN_ATTENTE = "EN_ATTENTE"
AUCUN = "AUCUN"
ORDRE = {AUCUN: 0, EN_ATTENTE: 1, ACTEUR: 2, GESTIONNAIRE: 3}


def institutions_de(request) -> list:
    """Les institutions au nom desquelles l'appelant agit : ses rattachements actifs et les
    collectivités qui lui ont délégué leur gestion."""
    from .models import ContactInstitution
    from .delegation_gestion import collectivites_deleguees

    user = request.user
    if not (user and user.is_authenticated):
        return []
    ids = list(ContactInstitution.objects.filter(utilisateur=user, actif=True)
               .values_list("institution_id", flat=True))
    # Le rattachement porté par le compte lui-même, que le reste du site lit aussi comme une
    # appartenance (comptes créés avant les fiches de rattachement).
    if getattr(user, "institution_id", None) and user.institution_id not in ids:
        ids.append(user.institution_id)
    return ids + [c.id for c in collectivites_deleguees(user) if c.id not in ids]


def _est_administrateur(request) -> bool:
    from .permissions import effective_role_or_none
    return effective_role_or_none(request) == UserRole.ADMINISTRATOR


def _publique(institution) -> bool:
    from .views import _institution_est_publique
    return _institution_est_publique(institution)


def role(request, crise) -> str:
    """GESTIONNAIRE, ACTEUR, EN_ATTENTE ou AUCUN. Mémorisé sur la requête."""
    cache = getattr(request, "_roles_crise", None)
    if cache is None:
        cache = {}
        try:
            request._roles_crise = cache
        except AttributeError:
            pass
    if crise.pk in cache:
        return cache[crise.pk]
    cache[crise.pk] = resultat = _calculer(request, crise)
    return resultat


def _calculer(request, crise) -> str:
    from .models import Institution

    user = request.user
    if not (user and user.is_authenticated):
        return AUCUN
    if _est_administrateur(request):
        return GESTIONNAIRE
    if crise.author_id and crise.author_id == user.id:
        return GESTIONNAIRE
    from django.db.models import Q

    miennes = institutions_de(request)
    meilleur = AUCUN
    # Ses institutions, et les déclarations dont il est le responsable désigné : un
    # responsable n'est nommé que sur une déclaration acquise (perform_create), et l'invité
    # par mail n'a pas forcément de rattachement à l'institution.
    implications = (ImplicationInstitution.objects
                    .filter(Q(institution_id__in=miennes) | Q(responsable=user), crise=crise, actif=True)
                    .select_related("institution__type"))
    for implication in implications:
        if implication.statut == StatutImplication.VALIDEE:
            if _publique(implication.institution) and not implication.renfort:
                return GESTIONNAIRE
            # Une institution privée acceptée (ou « impliquée » d'avant le 15/12/2026) agit
            # sur la crise sans la piloter.
            meilleur = ACTEUR
        elif implication.statut == StatutImplication.EN_ATTENTE and ORDRE[meilleur] < ORDRE[EN_ATTENTE]:
            meilleur = EN_ATTENTE
    if not miennes:
        return meilleur
    # Une autorité publique dont le territoire est dans la zone pilote chez elle, même sans
    # s'être déclarée (une mairie touchée n'a pas à se déclarer pour agir).
    publiques = [i for i in Institution.objects.filter(pk__in=miennes).select_related("type") if _publique(i)]
    if publiques:
        from .zone_scoping import communes_delegables
        try:
            if communes_delegables(request, crise):
                return GESTIONNAIRE
        except Exception:  # noqa: BLE001 -- un périmètre illisible ne donne aucun droit
            pass
    return meilleur


def est_gestionnaire(request, crise) -> bool:
    return role(request, crise) == GESTIONNAIRE


def est_membre(request, crise) -> bool:
    """Gestionnaire ou acteur accepté : voit le détail opérationnel."""
    return ORDRE[role(request, crise)] >= ORDRE[ACTEUR]


def pouvoirs(request, crise) -> dict:
    """Ce que l'écran doit montrer : le rôle et ce qu'il permet."""
    r = role(request, crise)
    gestionnaire = r == GESTIONNAIRE
    return {
        "role": r,
        "modifier": gestionnaire,
        "cloturer": gestionnaire,
        "exporter": gestionnaire,
        "zone": gestionnaire,
        "demarrage": gestionnaire,
        "voir_acteurs": ORDRE[r] >= ORDRE[ACTEUR],
        "points": ORDRE[r] >= ORDRE[ACTEUR],
        "proposer_aide": r in (AUCUN, EN_ATTENTE),
    }


# ── Dossiers : qui les ouvre, qui les affecte (15/12/2026) ──

def _commune_et_point(dossier):
    objet = dossier.demande or dossier.information
    if objet is None:
        return None, None
    return (getattr(objet, "commune_code", None) or "").strip() or None, getattr(objet, "location", None)


def _besoin_id(dossier):
    if dossier.besoin_id:
        return dossier.besoin_id
    from .views import resolve_besoin_for_information, resolve_besoin_for_request
    if dossier.demande_id:
        b = resolve_besoin_for_request(dossier.demande)
    elif dossier.information_id:
        b = resolve_besoin_for_information(dossier.information)
    else:
        b = None
    return b.id if b else None


def implications_en_gestion(request, dossier) -> list:
    """Les implications de l'appelant à qui une mairie a confié la gestion du secteur de ce
    dossier (mode GESTION, commune, thème et secteur couverts)."""
    from . import accords_communes
    if not dossier.crise_id:
        return []
    commune, point = _commune_et_point(dossier)
    if not commune:
        return []
    besoin = _besoin_id(dossier)
    return [impl for impl in ImplicationInstitution.objects.filter(
                crise_id=dossier.crise_id, institution_id__in=institutions_de(request), actif=True,
                statut=StatutImplication.VALIDEE, type_implication=TypeImplication.ACTEUR)
            if accords_communes.mode(impl, commune) == accords_communes.GESTION
            and accords_communes.couvre(impl, commune, besoin, point)]


def peut_reguler(request, dossier, equipe=None) -> bool:
    """Affecter, réaffecter, transmettre, requalifier un dossier.

    - l'administrateur et la collectivité qui pilote la crise : oui ;
    - une association à qui la mairie a confié la gestion du secteur du dossier : oui, vers ses
      propres équipes seulement ;
    - personne d'autre (avant, tout compte institutionnel affectait n'importe quel dossier).
    Un dossier hors crise garde l'ancienne règle : compte institutionnel d'une collectivité."""
    if _est_administrateur(request):
        return True
    if dossier.crise_id is None:
        from .models import Institution
        return any(_publique(i) for i in Institution.objects.filter(
            pk__in=institutions_de(request)).select_related("type"))
    if est_gestionnaire(request, dossier.crise):
        return True
    gestions = implications_en_gestion(request, dossier)
    if not gestions:
        return False
    if equipe is None:
        return True
    siennes = {impl.institution_id for impl in gestions}
    return bool({equipe.institution_id, equipe.institution_delegataire_id} & siennes)


def peut_voir_dossier(request, dossier, dans_ma_zone) -> bool:
    """Ouvrir un dossier par son identifiant (la liste, elle, est déjà filtrée par zone) :
    participant, équipe de son institution, dans sa zone (`dans_ma_zone()`), ou membre de la
    crise (gestionnaire, ou acteur accepté sur la commune du dossier)."""
    from . import accords_communes
    if _est_administrateur(request):
        return True
    user = request.user
    if dossier.participants.filter(utilisateur=user).exists():
        return True
    if dossier.equipe_id and (dossier.equipe.leader_id == user.id or dossier.equipe.regulateur_id == user.id):
        return True
    miennes = set(institutions_de(request))
    if dossier.equipe_id and {dossier.equipe.institution_id, dossier.equipe.institution_delegataire_id} & miennes:
        return True
    if dossier.crise_id:
        if est_gestionnaire(request, dossier.crise):
            return True
        commune, _ = _commune_et_point(dossier)
        if commune and any(accords_communes.commune_acceptee(impl, commune) for impl in
                           ImplicationInstitution.objects.filter(crise_id=dossier.crise_id, institution_id__in=miennes)):
            return True
    return dans_ma_zone()
