"""L'accord d'une institution sur une crise, **commune par commune** (17/11/2026).

Sur une crise qui touche plusieurs communes, une association agréée — ou la réserve communale
d'une autre commune venue en renfort — n'intervient chez un maire qu'avec son accord. Jusqu'ici
la déclaration n'avait qu'UN statut : la première mairie qui répondait la faisait passer à
« validée », et les autres ne pouvaient plus ni accepter chez elles, ni refuser.

L'état tient en deux listes sur `ImplicationInstitution`, sans second modèle :

- `communes` : où l'institution est acceptée. Avec le statut VALIDEE, une liste vide veut dire
  « toute la crise » — c'est le cas des institutions publiques, acceptées d'office, et d'une
  acceptation donnée par qui couvre la crise entière (un conseil départemental).
- `communes_refusees` : où une mairie a dit non.

Une commune de la crise absente des deux attend encore. Le statut se déduit : VALIDEE dès
qu'une commune est accordée, REFUSEE quand toutes ont refusé, EN_ATTENTE sinon. Les droits de
lecture, eux, ne changent pas de source : `zone_scoping.communes_accordees` lit `communes`.

Qui a accordé quoi est tracé en main courante par la vue, pas ici.
"""
from .models import StatutImplication, TypeImplication


def communes_de_la_crise(crise) -> list:
    return [c for c in (crise.zone_communes or []) if c]


def soumise_a_accord(implication) -> bool:
    """Cette déclaration dépend-elle de l'accord des communes ?

    Oui pour un acteur privé (association, entreprise), et pour une collectivité venue en
    renfort hors de chez elle. Non pour une institution publique sur son propre terrain : elle
    est acceptée d'office, et aucune mairie ne peut la récuser."""
    if implication.type_implication != TypeImplication.ACTEUR:
        return False
    if implication.renfort:
        return True
    from .views import _institution_est_publique
    return not _institution_est_publique(implication.institution)


def toute_la_crise(implication) -> bool:
    return implication.statut == StatutImplication.VALIDEE and not implication.communes


def etat(implication) -> dict:
    """Où en est la déclaration, commune par commune."""
    de_la_crise = communes_de_la_crise(implication.crise)
    if toute_la_crise(implication):
        return {"toute_la_crise": True, "acceptees": de_la_crise, "refusees": [], "en_attente": []}
    acceptees = [c for c in de_la_crise if c in set(implication.communes or [])]
    refusees = [c for c in de_la_crise if c in set(implication.communes_refusees or [])
                and c not in acceptees]
    decidees = set(acceptees) | set(refusees)
    return {
        "toute_la_crise": False,
        "acceptees": acceptees,
        "refusees": refusees,
        "en_attente": [c for c in de_la_crise if c not in decidees],
    }


def decider(implication, acceptees=(), refusees=(), tout=False) -> dict:
    """Enregistre la décision d'UNE collectivité. Rend ce qui a réellement changé.

    `tout` : l'appelant couvre la crise entière et l'accorde en bloc — on range alors une liste
    vide, qui reste juste si la crise s'étend ensuite à d'autres communes.

    Ne vérifie pas le droit de décider : c'est à l'appelant de n'apporter que des communes sur
    lesquelles le décideur a autorité (voir `zone_scoping.communes_delegables`)."""
    avant = etat(implication)
    etait_tout = avant["toute_la_crise"]

    if tout:
        implication.communes = []
        implication.communes_refusees = []
        implication.statut = StatutImplication.VALIDEE
        implication.save(update_fields=["communes", "communes_refusees", "statut"])
        return {
            "acceptees": sorted(set(avant["refusees"]) | set(avant["en_attente"])),
            "retirees": [], "tout": True,
        }

    acceptees, refusees = set(acceptees), set(refusees) - set(acceptees)
    # « Toute la crise » se déplie en liste dès qu'une commune s'en retire : on ne peut pas
    # dire « partout sauf ici » avec une liste vide.
    accordees = set(avant["acceptees"]) if etait_tout else set(implication.communes or [])
    non = set(implication.communes_refusees or [])

    ajoutees = sorted(acceptees - accordees)
    retirees = sorted(refusees & accordees)
    nouveaux_refus = sorted(refusees - non - accordees)

    accordees = (accordees | acceptees) - refusees
    non = (non | refusees) - acceptees

    if etait_tout and not retirees:
        # Rien ne s'est retiré : l'accord global reste global.
        return {"acceptees": [], "retirees": [], "refus": [], "tout": True}

    implication.communes = sorted(accordees)
    implication.communes_refusees = sorted(non)
    if accordees:
        implication.statut = StatutImplication.VALIDEE
    else:
        restantes = [c for c in communes_de_la_crise(implication.crise) if c not in non]
        # Une crise déclarée au département ne nomme aucune commune : un refus y est entier.
        implication.statut = (
            StatutImplication.EN_ATTENTE if restantes else StatutImplication.REFUSEE
        )
    implication.save(update_fields=["communes", "communes_refusees", "statut"])
    return {"acceptees": ajoutees, "retirees": retirees, "refus": nouveaux_refus, "tout": False}


def a_decider_par(request, implication) -> dict:
    """Ce que l'appelant peut encore décider sur cette déclaration : ses communes, triées
    selon ce qu'il en est. Vide s'il n'a autorité sur aucune commune de la crise."""
    from .zone_scoping import _memo, communes_delegables

    siennes = _memo(
        request, f"delegables:{implication.crise_id}",
        lambda: communes_delegables(request, implication.crise),
    )
    codes = [c["code"] for c in siennes]
    actuel = etat(implication)
    return {
        "communes": siennes,
        "en_attente": [c for c in codes if c in actuel["en_attente"]],
        "acceptees": [c for c in codes if c in actuel["acceptees"]],
        "refusees": [c for c in codes if c in actuel["refusees"]],
    }


# ── Réglages de chaque mairie : thèmes, mode, secteur (15/12/2026) ──
#
# « Un AASC se propose, une commune accepte : elle doit pouvoir modifier les thèmes à
# l'écoute. » Décisions de Sylvain du 15/12/2026 :
# - la mairie RESTREINT les thèmes, commune par commune. Un thème que l'association ajoute
#   ensuite reste en attente chez elle jusqu'à son accord ;
# - à l'acceptation, les dossiers en attente sont rebrassés en SUGGESTION, et la mairie affecte ;
# - la mairie choisit le mode : elle régule (AFFECTATION), ou elle confie la gestion du secteur
#   à l'association (GESTION), qui affecte alors elle-même les dossiers de ses thèmes. La
#   mairie voit tout et reprend la main en repassant en AFFECTATION.
# - le secteur est une zone nommée de la mairie (Zone), ou toute la commune.

AFFECTATION = "AFFECTATION"
GESTION = "GESTION"
MODES = (AFFECTATION, GESTION)


def ids_themes(implication) -> set:
    return {str(i) for i in implication.themes.values_list("id", flat=True)}


def reglage(implication, commune):
    accords = implication.accords or {}
    return accords.get(commune) or accords.get("*")


def commune_acceptee(implication, commune) -> bool:
    if implication.statut != StatutImplication.VALIDEE or not implication.actif:
        return False
    return toute_la_crise(implication) or commune in set(implication.communes or [])


def themes_acceptes(implication, commune):
    """Les thèmes acceptés dans cette commune (parmi ceux que l'association propose encore), ou
    None quand l'acceptation ne les a pas réglés (avant le 15/12/2026, ou institution publique) :
    valent alors tous ses thèmes."""
    r = reglage(implication, commune)
    if r is None or "themes" not in r:
        return None
    return {str(t) for t in r["themes"]} & ids_themes(implication)


def themes_en_attente(implication, commune) -> list:
    """Les thèmes proposés après l'acceptation, sur lesquels la mairie n'a pas encore dit oui
    ni non."""
    r = reglage(implication, commune)
    if r is None or "themes" not in r:
        return []
    decides = {str(t) for t in r.get("themes", [])} | {str(t) for t in r.get("themes_refuses", [])}
    return sorted(ids_themes(implication) - decides)


def mode(implication, commune) -> str:
    return (reglage(implication, commune) or {}).get("mode") or AFFECTATION


def zone(implication, commune):
    from .models import Zone
    ident = (reglage(implication, commune) or {}).get("zone")
    return Zone.objects.filter(pk=ident).first() if ident else None


def couvre(implication, commune, besoin_id=None, point=None) -> bool:
    """L'association est-elle acceptée pour ce lieu et ce besoin ? Commune acceptée, thème
    accepté, et point dans le secteur s'il y en a un."""
    if not commune or not commune_acceptee(implication, commune):
        return False
    if besoin_id:
        acceptes = themes_acceptes(implication, commune)
        if acceptes is None:
            acceptes = ids_themes(implication) or None  # pas de thème déclaré : pas de restriction
        if acceptes is not None and str(besoin_id) not in acceptes:
            return False
    secteur = zone(implication, commune)
    if secteur is not None:
        if secteur.communes and commune not in secteur.communes:
            return False
        if secteur.zone_precise and point is not None and not secteur.zone_precise.contains(point):
            return False
    return True


_INCHANGE = object()


def regler(implication, communes, themes=None, mode_choisi=None, zone_id=_INCHANGE, par=None,
           themes_refuses=None) -> None:
    """Pose les réglages d'une mairie pour ses communes acceptées. `themes` : les thèmes
    acceptés (None = tous ceux proposés aujourd'hui). Ne vérifie pas le droit de décider."""
    from django.utils import timezone

    proposes = ids_themes(implication)
    accords = dict(implication.accords or {})
    for code in communes:
        avant = accords.get(code) or {}
        if themes is None:
            # Rien de précisé : on garde ce qui était décidé, et une première acceptation prend
            # tous les thèmes proposés.
            acceptes = ({str(t) for t in avant["themes"]} & proposes) if "themes" in avant else proposes
            refuses = {str(t) for t in avant.get("themes_refuses", [])}
        else:
            acceptes = {str(t) for t in themes} & proposes
            refuses = proposes - acceptes
        if themes_refuses is not None:
            refuses |= {str(t) for t in themes_refuses}
        accords[code] = {
            "themes": sorted(acceptes),
            "themes_refuses": sorted(refuses - acceptes),
            "mode": mode_choisi if mode_choisi in MODES else (avant.get("mode") or AFFECTATION),
            "zone": avant.get("zone") if zone_id is _INCHANGE else (str(zone_id) if zone_id else None),
            "par": str(par.pk) if par is not None else avant.get("par"),
            "le": timezone.now().isoformat(),
        }
    implication.accords = accords
    implication.save(update_fields=["accords"])


def figer_themes(implication) -> None:
    """Avant que l'association change ses thèmes : les communes dont l'accord ne les précisait pas
    ont accepté ceux d'aujourd'hui, pas ceux qui viendront. Sans thème déclaré, rien à figer."""
    actuels = sorted(ids_themes(implication))
    if not actuels:
        return
    accords = dict(implication.accords or {})
    codes = ["*"] if toute_la_crise(implication) else list(implication.communes or [])
    for code in codes:
        if "themes" not in (reglage(implication, code) or {}):
            accords[code] = {**(reglage(implication, code) or {}), "themes": actuels, "themes_refuses": []}
    if accords != (implication.accords or {}):
        implication.accords = accords
        implication.save(update_fields=["accords"])


def oublier(implication, communes) -> None:
    """Retire les réglages des communes qui ne l'acceptent plus."""
    accords = {k: v for k, v in (implication.accords or {}).items() if k not in set(communes)}
    if accords != (implication.accords or {}):
        implication.accords = accords
        implication.save(update_fields=["accords"])


def lisible(implication) -> list:
    """Les réglages pour l'écran : une ligne par commune réglée."""
    from .models import Besoin, Zone
    accords = implication.accords or {}
    noms = {str(b.id): b.nom for b in Besoin.objects.filter(
        id__in={t for r in accords.values() for t in r.get("themes", []) + r.get("themes_refuses", [])}
        | ids_themes(implication))}
    zones = {str(z.id): z.nom for z in Zone.objects.filter(
        id__in=[r.get("zone") for r in accords.values() if r.get("zone")])}
    from .zone_scoping import _nommer
    communes = {c["code"]: c["nom"] for c in _nommer(set(accords) - {"*"})}
    lignes = []
    for code, r in sorted(accords.items()):
        lignes.append({
            "commune": code,
            "commune_nom": "Toute la crise" if code == "*" else communes.get(code, code),
            "themes": [{"id": t, "nom": noms.get(t, "")} for t in sorted(themes_acceptes(implication, code) or [])],
            "themes_en_attente": [{"id": t, "nom": noms.get(t, "")} for t in themes_en_attente(implication, code)],
            "mode": r.get("mode") or AFFECTATION,
            "zone": {"id": r["zone"], "nom": zones.get(r["zone"], "")} if r.get("zone") else None,
            "le": r.get("le"),
        })
    return lignes
