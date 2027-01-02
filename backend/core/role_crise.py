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
    ids += [c.id for c in collectivites_deleguees(user) if c.id not in ids]
    return _sans_institutions_de_formation(request, ids)


def _sans_institutions_de_formation(request, ids: list) -> list:
    """Une institution de la zone de formation n'existe pas en production (22/12/2026) : on
    n'agit en son nom que dans la zone de formation. Les vraies institutions, elles, restent
    utilisables des deux côtés."""
    from .models import Environment, Institution
    from .permissions import get_active_environment

    if not ids or (hasattr(request, "META") and get_active_environment(request) == Environment.DEMO):
        return ids
    fictives = set(Institution.objects.filter(pk__in=ids, environment=Environment.DEMO)
                   .values_list("pk", flat=True))
    return [i for i in ids if i not in fictives] if fictives else ids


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

    from .permissions import get_active_environment

    user = request.user
    if not (user and user.is_authenticated):
        return AUCUN
    # Une crise n'existe que dans sa zone (22/12/2026) : un rôle de démonstration ne donne rien
    # sur une vraie crise, ni l'inverse.
    if crise.environment != get_active_environment(request):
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
    from .delegation_gestion import en_mode_export_seul
    publiques = [i for i in Institution.objects.filter(pk__in=miennes).select_related("type")
                 if _publique(i) and not en_mode_export_seul(i)]
    if publiques:
        from .zone_scoping import communes_delegables
        try:
            if communes_delegables(request, crise):
                return GESTIONNAIRE
            for i in publiques:
                if not _crise_chez(crise, i):
                    continue
                # Déclarée par département : la préfecture, le SDIS ou le département pilotent.
                # Une mairie y intervient (cellule, terrain) sans pouvoir la clôturer ; elle se
                # déclare si elle doit piloter.
                if crise.zone_departements and (i.secteur_niveau_effectif or "commune") in ("commune", "epci"):
                    meilleur = ACTEUR
                else:
                    return GESTIONNAIRE
        except Exception:  # noqa: BLE001 -- un périmètre illisible ne donne aucun droit
            pass
    return meilleur


def commune_du_point_de(crise):
    """(commune, exacte) du point d'une crise qui ne dit rien d'autre de son territoire. Lue en base
    seulement, jamais sur le réseau : le rôle se calcule à chaque requête. Exacte si le point a
    déjà été géocodé ; sinon la commune au centre le plus proche, bonne pour un département mais
    pas pour désigner LA mairie."""
    from .models import Commune, PointCommune

    if crise.zone_communes or crise.zone_departements or crise.location is None:
        return None, False
    lat, lon = crise.location.y, crise.location.x
    connu = PointCommune.objects.filter(lat=round(lat, 4), lon=round(lon, 4)).select_related("commune").first()
    if connu is not None and connu.commune_id:
        return connu.commune, True
    marge = 0.2
    proches = Commune.objects.filter(centre_latitude__range=(lat - marge, lat + marge),
                                     centre_longitude__range=(lon - marge, lon + marge))
    proches = list(proches)
    if len({c.departement_code for c in proches}) > 1:
        return None, False   # en limite de département, ne pas deviner
    return min(proches, key=lambda c: (c.centre_latitude - lat) ** 2 + (c.centre_longitude - lon) ** 2,
               default=None), False


def _crise_chez(crise, institution) -> bool:
    """La crise touche le territoire de cette institution, quand elle ne nomme pas ses communes une
    par une : déclarée par département, ou connue par son seul point (activation d'un plan,
    tablette). `communes_delegables` ne rend rien dans ces cas (22/12/2026)."""
    from .models import Commune

    niveau = institution.secteur_niveau_effectif or "commune"
    if niveau == "national":
        return True
    departements = [d for d in (crise.zone_departements or []) if d]
    if departements:
        if niveau == "region":
            return bool(institution.region_code) and Commune.objects.filter(
                region_code=institution.region_code, departement_code__in=departements).exists()
        return institution.departement_code in departements
    commune, exacte = commune_du_point_de(crise)
    if commune is None or (niveau == "commune" and not exacte):
        return False
    champ = {"commune": "commune_code", "epci": "epci_code", "departement": "departement_code",
             "region": "region_code"}.get(niveau)
    code = getattr(institution, champ, None) if champ else None
    return bool(code) and code == (commune.code if champ == "commune_code" else getattr(commune, champ))


def crises_suivies(request, crises) -> list:
    """Parmi ces identifiants de crise, celles du territoire de responsabilité de l'appelant, ou
    où il est engagé (décision de Sylvain du 31/12/2026 : positions des intervenants et fiches de
    personnes recherchées ne se voient plus dans toute la France)."""
    from .models import Crisis

    # Crise départementale ou plus (02/01/2027) : à qui en couvre tout le territoire. Les autres n'y
    # reçoivent que ce qui est chez eux (`crises_etendues`), pas les positions de tout un pays.
    return [c.pk for c in Crisis.objects.filter(pk__in=crises) if est_membre(request, c) and not deborde(request, c)]


def deborde(request, crise) -> bool:
    """Crise départementale ou plus, dont l'appelant ne couvre pas tout le territoire."""
    if not crise.zone_departements:
        return False
    from .territoire_crise import couvre_toute_la_crise
    return not couvre_toute_la_crise(request, crise)


def crises_etendues(request, crises) -> list:
    """Celles où l'appelant intervient sans en couvrir le territoire : seulement ce qui est chez lui."""
    from .models import Crisis

    return [c.pk for c in Crisis.objects.filter(pk__in=crises).exclude(zone_departements=[])
            if est_membre(request, c) and deborde(request, c)]


def releve_d_une_autre(request, crise, commune) -> bool:
    """Cette commune de la crise a-t-elle quelqu'un d'autre que l'appelant pour la suivre ?

    « Le détail chez soi, la synthèse chez les voisines » (12/12/2026) tenait pour les listes, pas
    pour un dossier ouvert ou affecté par son identifiant : toute mairie qui pilotait une crise
    commune le pouvait chez sa voisine (02/01/2027). Une commune que personne n'a engagée reste
    suivie par celles qui pilotent ; sauf sur une crise départementale ou plus, où elle revient aux
    autorités qui la couvrent."""
    from . import accords_communes
    from .habitations import _institution_couvre_commune
    from .models import Institution

    if not commune or crise is None or _est_administrateur(request):
        return False
    declarees = list(ImplicationInstitution.objects.filter(
        crise=crise, actif=True, statut=StatutImplication.VALIDEE).select_related("institution__type"))
    siennes = set(institutions_de(request))
    miennes = [i for i in declarees if i.institution_id in siennes or i.responsable_id == request.user.pk]
    mes_institutions = {i.institution_id: i.institution for i in miennes}
    mes_institutions.update({i.pk: i for i in Institution.objects.filter(pk__in=siennes - set(mes_institutions))})
    if any(_institution_couvre_commune(i, commune) for i in mes_institutions.values()):
        return False
    if any(accords_communes.soumise_a_accord(i) and accords_communes.commune_acceptee(i, commune) for i in miennes):
        return False
    if deborde(request, crise):
        return True
    return any(i.institution.commune_code == commune and not i.renfort and i.institution_id not in mes_institutions
               and (i.institution.secteur_niveau_effectif or "commune") == "commune" and _publique(i.institution)
               for i in declarees)


def suit_le_point(request, point) -> bool:
    """Les noms relevés dans un centre (personnes accueillies) : les membres de sa crise ; sur une
    crise départementale ou plus, pour les centres de leur territoire seulement."""
    if not (point.crise_id and est_membre(request, point.crise)):
        return False
    tenant = point.equipe.institution if point.equipe_id else None
    return not (deborde(request, point.crise) and releve_d_une_autre(
        request, point.crise, tenant.commune_code if tenant is not None else None))


def peut_modifier_la_crise(request, crise) -> bool:
    """Son nom, son étendue, sa zone : qui la pilote ; d'une crise départementale ou plus, qui en
    couvre le territoire, ou l'a ouverte."""
    return est_gestionnaire(request, crise) and (crise.author_id == request.user.pk or not deborde(request, crise))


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
        "modifier": gestionnaire and peut_modifier_la_crise(request, crise),
        "cloturer": gestionnaire,
        "exporter": gestionnaire,
        "zone": gestionnaire and peut_modifier_la_crise(request, crise),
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


def departements_de(crise) -> set:
    """Les départements que touche une crise, par ce qu'elle dit de son territoire."""
    from .habitations import _departement_code

    departements = {d for d in (crise.zone_departements or []) if d}
    departements |= {_departement_code(c) for c in (crise.zone_communes or []) if c}
    if not departements:
        commune, _exacte = commune_du_point_de(crise)
        if commune is not None and commune.departement_code:
            departements.add(commune.departement_code)
    return {d for d in departements if d}


def _departement_de(institution):
    from .habitations import _departement_code

    return institution.departement_code or (
        _departement_code(institution.commune_code) if institution.commune_code else None)


def loin_de_la_crise(crise, institution) -> bool:
    """Cette collectivité est-elle sans rapport de territoire avec la crise : ni chez elle, ni
    dans son département, ni dans un département voisin ?

    22/12/2026. Une collectivité publique se déclarait sur n'importe quelle crise du pays et en
    devenait pilote sans l'accord de personne. La déclaration d'office reste acquise à qui est
    sur place ou voisin (c'est ainsi qu'une crise s'étend à la commune d'à côté) ; au-delà, on
    vient en renfort, et les communes concernées donnent leur accord. Dans le doute (territoire
    inconnu d'un côté ou de l'autre), la réponse est non : on ne freine pas sur une donnée absente."""
    from .models import Departement

    niveau = institution.secteur_niveau_effectif or "commune"
    if niveau == "national":
        return False
    touches = departements_de(crise)
    if not touches:
        return False
    if niveau == "region":
        from .models import Commune
        if not institution.region_code:
            return False
        siens = set(Commune.objects.filter(region_code=institution.region_code)
                    .values_list("departement_code", flat=True).distinct())
    else:
        sien = _departement_de(institution)
        if not sien:
            return False
        siens = {sien}
    if siens & touches:
        return False
    voisins = set(Departement.objects.filter(limitrophes__code__in=siens).values_list("code", flat=True))
    return not (voisins & touches)


def institution_regule(institution, dossier) -> bool:
    """Les régulateurs de cette institution sont-ils concernés par ce dossier ?

    22/12/2026. Un régulateur d'un thème l'était pour toute la France et les deux zones : il
    recevait, lisait et pouvait clore les dossiers de n'importe quelle commune. Sont concernés :
    l'institution dont le territoire contient la commune du dossier ; l'institution privée
    acceptée sur sa crise ; et, quand le dossier ne dit pas sa commune, les institutions
    déclarées sur la crise ou les autorités publiques chez qui elle se trouve."""
    from .habitations import _institution_couvre_commune

    commune, _point = _commune_et_point(dossier)
    if commune and _institution_couvre_commune(institution, commune):
        return True
    crise = dossier.crise
    if crise is None:
        return not commune
    impliquee = ImplicationInstitution.objects.filter(
        crise=crise, institution=institution, actif=True, statut=StatutImplication.VALIDEE).exists()
    if commune:
        return impliquee and not _publique(institution)
    if impliquee:
        return True
    return _publique(institution) and (
        _crise_chez(crise, institution)
        or any(_institution_couvre_commune(institution, c) for c in (crise.zone_communes or []) if c))


def regulateurs_de(dossier, equipe=None):
    """Les régulateurs réellement concernés par ce dossier : ceux du thème du dossier dans les
    institutions qui le régulent (voir `institution_regule`), dans sa zone ; à défaut de thème,
    les régulateurs parmi les membres de l'équipe affectée."""
    from .models import AffectationRoleOperationnel, User

    affectations = AffectationRoleOperationnel.objects.filter(
        role__code="REGULATEUR", actif=True, environment=dossier.environment)
    if dossier.competence_id:
        memo = {}
        retenus = []
        for affectation in affectations.filter(competence_id=dossier.competence_id).select_related(
                "institution__type"):
            institution = affectation.institution
            if institution is None:
                continue
            if institution.pk not in memo:
                memo[institution.pk] = institution_regule(institution, dossier)
            if memo[institution.pk]:
                retenus.append(affectation.utilisateur_id)
        return User.objects.filter(pk__in=retenus).distinct()
    if equipe:
        affectations = affectations.filter(utilisateur_id__in=equipe.members.values_list("id", flat=True))
        competences = list(equipe.competences.values_list("id", flat=True))
        if competences:
            affectations = affectations.filter(competence_id__in=competences)
        return User.objects.filter(pk__in=affectations.values_list("utilisateur_id", flat=True)).distinct()
    return User.objects.none()


def responsables_de(dossier):
    """Les responsables des collectivités qui pilotent la crise de ce dossier : prévenus quand
    aucun régulateur ne suit son thème, pour qu'un dépôt n'arrive jamais sans que personne le
    sache. D'abord les collectivités dont relève le dossier ; à défaut, toutes celles qui pilotent."""
    from .models import User

    if not dossier.crise_id:
        return User.objects.none()
    implications = [i for i in ImplicationInstitution.objects.filter(
                        crise_id=dossier.crise_id, actif=True, statut=StatutImplication.VALIDEE,
                        type_implication=TypeImplication.ACTEUR, renfort=False,
                        responsable__isnull=False, responsable__is_active=True,
                    ).select_related("institution__type") if _publique(i.institution)]
    proches = [i for i in implications if institution_regule(i.institution, dossier)]
    return User.objects.filter(pk__in=[i.responsable_id for i in (proches or implications)]).distinct()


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
    if est_gestionnaire(request, dossier.crise) and not releve_d_une_autre(
            request, dossier.crise, _commune_et_point(dossier)[0]):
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
    miennes = set(institutions_de(request))
    # Équipe rentrée de mission : le bureau de l'association garde ses dossiers, l'équipe non.
    from .mobilisations import equipe_rentree, est_bureau
    if not equipe_rentree(dossier) or est_bureau(user, dossier.equipe.institution):
        if dossier.equipe_id and (dossier.equipe.leader_id == user.id or dossier.equipe.regulateur_id == user.id):
            return True
        if dossier.equipe_id and {dossier.equipe.institution_id, dossier.equipe.institution_delegataire_id} & miennes:
            return True
    if dossier.crise_id:
        commune, _ = _commune_et_point(dossier)
        ailleurs = releve_d_une_autre(request, dossier.crise, commune)
        if est_gestionnaire(request, dossier.crise) and not ailleurs:
            return True
        if commune and not ailleurs and any(accords_communes.commune_acceptee(impl, commune) for impl in
                           ImplicationInstitution.objects.filter(crise_id=dossier.crise_id, institution_id__in=miennes)
                           .exclude(mobilisation__statut__in=["DEMOBILISEE", "ANNULEE"])):
            return True
    return dans_ma_zone()


def peut_modifier_mission(request, mission) -> bool:
    """Sa structure, l'une de ses équipes, ou la crise qu'elle pilote : la règle d'écriture des
    missions (MissionViewSet), dite aussi à l'écran par le champ `modifiable` pour qu'il ne
    propose pas un bouton que le serveur refusera."""
    from .models import UserRole
    from .permissions import get_effective_role

    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return True
    miennes = set(institutions_de(request))
    equipes = list(mission.equipes.all())
    if mission.institution_id is None and not equipes and mission.crise_id is None:
        return True
    if mission.institution_id in miennes:
        return True
    moi = getattr(request.user, "pk", None)
    for equipe in equipes:
        if (equipe.institution_id in miennes or getattr(equipe, "institution_delegataire_id", None) in miennes
                or moi in (equipe.regulateur_id, equipe.leader_id)):
            return True
    return bool(mission.crise_id and est_gestionnaire(request, mission.crise))


def peut_lire_mission(request, mission) -> bool:
    """Qui ouvre la fiche d'une mission, et son rapport (22/12/2026) : qui peut la modifier, et
    les structures qui interviennent sur sa crise. Avant, tout compte institutionnel qui en
    connaissait l'identifiant, d'où qu'il soit."""
    if peut_modifier_mission(request, mission):
        return True
    return bool(mission.crise_id and est_membre(request, mission.crise))
